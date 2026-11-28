"""Family hud-03 (docs/families/hud-03.md): the separate head-up display control unit of the F07 / F10 / F11 / F12 / F13 / F25.

The unit has one processor, a Fujitsu FR (MB91460 class), and draws no picture: the cluster renders the HUD picture. What can be seen of it
is what its outputs do.  This module holds

  OutputDecoder   reads the output log of the FR runner (HUD_OUT: "<ms> <address hex> <value hex>" for every change of a register byte
                  in the watched ranges) and keeps the state of the outputs: the pulse-width (PPG) backlight channels and the mirror
                  stepper motor.  It needs no firmware and is tested with generated lines (tests/test_hud03.py).
  describe_can    a short description of a frame the unit sends
  Hud03Run        the 'run' command for the family (docs/INTERFACE.md): the FR runner as a child process, the power and CAN ports,
                  the 'outputs' event and <work>/hud-03/out/outputs.json.

The picture the unit shows is the cluster's: in the car the cluster renders the HUD content and sends it to the unit (docs/families/hud-03.md section 7). With a companion
(recipe.COMPANION: the cluster family that was set up beside it) the run starts that cluster as a second run, hands every CAN frame it receives on to it, and shows the
cluster's HUD pictures as its own `hud` display.
"""
import json
import os
import select
import signal
import socket
import subprocess
import sys
import time

# ---- the outputs of the unit as the firmware drives them (docs/families/hud-03.md section 5) --------------------------------------------
# Pulse-width channels: the firmware's channel number -> base address of its register group (cycle: 2 bytes, duty: 2 bytes, control: 2 bytes).
# A group is written as a whole, one byte at a time, whenever the channel's level changes; level 0 writes a 'stopped' control byte and duty 0.
PPG_GROUPS = {0: 0x132, 1: 0x13A, 3: 0x14A}
PPG_RUNNING = 0x10          # bit of the first control byte that is set while the channel runs (0x94 running, 0x86 stopped); unverified: no run has reached a level above 0
# The mirror stepper motor: the low nibble of port register 0x19 holds the four coil lines; one step is a change to the next pattern of this
# eight-pattern half-step ring (the order the firmware writes first); an all-zero nibble is "coils off".
STEPPER_PORT = 0x19
STEPPER_RING = (0x9, 0x8, 0xC, 0x4, 0x6, 0x2, 0x3, 0x1)

WATCHED = '19-19,100-14f,148000-14ffff'           # HUD_OUT_RANGES of the FR runner
NM_ID = 0x53D                                      # 0x500 + the unit's diagnostic address 0x3D
TICKS_PER_MS = 16000                               # the unit's clock as the runner assumes it (16 MHz)


class OutputDecoder:
    def __init__(self):
        self.regs = {}                  # address -> last byte seen
        self.steps = 0; self.ring = None; self.coils = 0; self.t_ms = 0
        self.skipped = 0                # pattern changes that were not one step of the ring

    def feed(self, line):
        """one line of the runner's log; returns True when it changed something the 'outputs' event shows"""
        p = line.split()
        if len(p) != 3: return False
        try: t = int(p[0]); a = int(p[1], 16); v = int(p[2], 16)
        except ValueError: return False
        self.t_ms = t
        before = self.view()
        self.regs[a] = v
        if a == STEPPER_PORT: self._step(v & 0xF)
        return self.view() != before

    def _step(self, nib):
        self.coils = nib
        if nib not in STEPPER_RING: return          # coils off (0) or another pattern: no step
        i = STEPPER_RING.index(nib)
        if self.ring is not None:
            d = (i - self.ring) % 8
            if d == 1: self.steps += 1
            elif d == 7: self.steps -= 1
            elif d != 0: self.skipped += 1
        self.ring = i

    def duty(self, ch):
        """the channel's duty as a fraction of its period, 0.0 when it is stopped"""
        b = PPG_GROUPS[ch]
        r = self.regs
        if b + 5 not in r and b + 4 not in r: return 0.0
        cycle = r.get(b, 0) << 8 | r.get(b + 1, 0); duty = r.get(b + 2, 0) << 8 | r.get(b + 3, 0); ctl = r.get(b + 4, 0)
        if not ctl & PPG_RUNNING or cycle == 0: return 0.0
        return min(1.0, (duty + 1) / (cycle + 1))

    def view(self):
        return {'backlight': {str(ch): round(self.duty(ch), 4) for ch in PPG_GROUPS},
                'mirror': {'steps': self.steps, 'moving': self.coils != 0}}


def describe_can(ident, data):
    """a short description of a frame the unit sends, '' when its meaning is not known"""
    if ident == NM_ID: return 'network management of node 0x3D (the head-up display)'
    if ident == 0x213 and len(data) == 4: return 'status message, alive counter %d' % (data[0] & 0xF)
    return ''


class _TextEvents:
    """the run's Events with a 'text' added to can events (describe_can)"""
    def __init__(self, ev): self.ev = ev
    def emit(self, event, **f):
        if event == 'can' and f.get('dir') == 'tx':
            try: t = describe_can(int(f['id'], 16), bytes.fromhex(f['data']))
            except ValueError: t = ''
            if t: f['text'] = t
        self.ev.emit(event, **f)
    def __getattr__(self, n): return getattr(self.ev, n)


class Hud03Run:
    """hud-03: the FR runner (hmiemu/run/fr/frrun) as the only child, CAN to its C_CAN model through the live files (hmiemu/run/livefile.py
    style: <run>/can.in, can.out), the EEPROM as the file <work>/hud-03/eeprom.bin (kept between runs; created blank by set-up)."""

    EMIT_MS = 100                                   # at most ten 'outputs' events a second

    def __init__(self, args, rec, ev):
        from hmiemu import requirements
        from hmiemu.ports.endpoints import CanFileBridge, PowerPort
        from hmiemu.run import tools
        from hmiemu.run.proc import Children
        self.args = args; self.rec = rec; self.ev = ev; self.fam = rec.FAMILY
        self.dir = os.path.join(args.work, self.fam); self.rd = os.path.join(self.dir, 'run'); self.out = os.path.join(self.dir, 'out')
        p = requirements.Paths(args.work); self.frrun = p.frrun
        if not os.path.isfile(self.frrun): raise tools.Missing('the FR runner is not built (%s): install it (requirement frrun)' % self.frrun)
        self.kids = Children(); self.on = False; self.cur_state = None
        self.power = PowerPort(); self.can = CanFileBridge('k-can', _TextEvents(ev))
        self.dec = OutputDecoder(); self.logf = None; self.logpos = 0; self.last_view = None; self.last_emit = 0.0; self.awake = False; self.pending = False; self.last_awake = False
        self.comp = None; self.frames = 0; self.extra_ports = {}

    def start_companion(self):
        """the cluster that draws the HUD picture, as a second run (stdin kept open: `run` ends at the end of its input)"""
        c = getattr(self.rec, 'COMPANION', None)
        if not c: return
        fam = c['family']
        if not os.path.exists(os.path.join(self.args.work, fam, 'setup.json')):
            self.ev.log('no picture: the cluster %s that draws the HUD picture is not set up (set up hud-03 again)' % fam); return
        root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        env = dict(os.environ); env['PYTHONPATH'] = root + (os.pathsep + env['PYTHONPATH'] if env.get('PYTHONPATH') else '')
        log = open(os.path.join(self.rd, 'cluster.txt'), 'ab')
        p = subprocess.Popen([sys.executable, '-m', 'hmiemu', 'run', fam, '--json', '--work', self.args.work], cwd=root, env=env, stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, stderr=log, start_new_session=True)
        from hmiemu.run.proc import Child
        self.kids.all.append(Child('cluster ' + fam, p, False))
        os.set_blocking(p.stdout.fileno(), False)
        self.comp = dict(p=p, buf=b'', port=None, sock=socket.socket(socket.AF_INET, socket.SOCK_DGRAM), fam=fam)
        self.can.forward = self.forward_can
        self.ev.log('the cluster %s draws the HUD picture: it runs beside the unit and gets the same CAN frames' % fam)

    def forward_can(self, d):
        c = self.comp
        if c and c['port']:
            try: c['sock'].sendto(d, ('127.0.0.1', c['port']))
            except OSError: pass

    def poll_companion(self):
        c = self.comp
        if not c: return
        try: data = os.read(c['p'].stdout.fileno(), 65536)
        except (BlockingIOError, OSError): data = b''
        c['buf'] += data
        while b'\n' in c['buf']:
            line, c['buf'] = c['buf'].split(b'\n', 1)
            try: o = json.loads(line)
            except ValueError: continue
            e = o.get('event')
            if e == 'ports' and o.get('can'):
                c['port'] = o['can'][0]['port']
                if o.get('most'): self.extra_ports['most'] = o['most']; self.announce()          # the cluster's MOST port is this unit's guidance port
            elif e == 'frame' and o.get('display') == 'hud':
                self.frames += 1
                self.ev.emit('frame', display='hud', n=self.frames, width=o['width'], height=o['height'], path=o['path'])
            elif e == 'done' and not o.get('ok', True): self.ev.log('the cluster ended: %s' % o.get('error'))

    def announce(self):
        p = dict(power=dict(kind='udp', port=self.power.sock.getsockname()[1]),
                 can=[dict(bus=self.can.bus, kind='udp', port=self.can.sock.getsockname()[1])], **self.extra_ports)
        self.ev.emit('ports', **p)
        os.makedirs(self.rd, exist_ok=True)
        with open(os.path.join(self.rd, 'ports.json.tmp'), 'w') as f: json.dump(dict(p, pid=os.getpid()), f)
        os.replace(os.path.join(self.rd, 'ports.json.tmp'), os.path.join(self.rd, 'ports.json'))

    def set_state(self, st, text):
        if (st, text) != self.cur_state:
            self.cur_state = (st, text); self.ev.state(st, text)

    def power_on(self):
        if self.on: return
        os.makedirs(self.rd, exist_ok=True); os.makedirs(self.out, exist_ok=True)
        for f in ('can.in', 'can.out', 'out.log', 'fr.txt'):
            try: os.unlink(os.path.join(self.rd, f))
            except FileNotFoundError: pass
        self.can.attach(os.path.join(self.rd, 'can')); self.can.rx = 0; self.can.tx = 0
        self.dec = OutputDecoder(); self.logf = None; self.logpos = 0; self.last_view = None; self.awake = False; self.pending = False; self.last_awake = False
        r = self.rec
        env = dict(r.FR_ENV, HUD_EEPROM=os.path.join(self.dir, 'eeprom.bin'), HUD_CAN_LIVE=os.path.join(self.rd, 'can'),
                   HUD_OUT=os.path.join(self.rd, 'out.log'), HUD_OUT_RANGES=WATCHED)
        df = os.path.join(self.dir, 'dataflash.bin')
        if os.path.exists(df): env['HUD_LOAD'] = df + '@148000'
        self.kids.start('function processor', [self.frrun, os.path.join(self.dir, r.IMAGE), r.BASE, str(10 ** 15)] + r.FR_ARGS,
                        env=env, cwd=self.dir, log=os.path.join(self.rd, 'fr.txt'))
        self.on = True
        self.start_companion()
        self.set_state('booting', 'supply on; the unit starts and waits for another node\'s network management')

    def power_off(self, why='supply off'):
        if self.on or self.kids.all: self.kids.stop_all()
        self.can.detach(); self.on = False; self.comp = None; self.can.forward = None
        self.set_state('stopped', why)

    def read_log(self):
        name = os.path.join(self.rd, 'out.log')
        if self.logf is None:
            if not os.path.exists(name): return False
            self.logf = open(name, 'r')
        self.logf.seek(self.logpos); changed = False
        while True:
            line = self.logf.readline()
            if not line or not line.endswith('\n'): break
            self.logpos = self.logf.tell(); changed |= self.dec.feed(line)
        return changed

    def write_outputs(self, view):
        os.makedirs(self.out, exist_ok=True)
        d = dict(view, t_ms=self.dec.t_ms, awake=self.awake, can_tx=self.can.tx, can_rx=self.can.rx)
        tmp = os.path.join(self.out, 'outputs.json.tmp')
        with open(tmp, 'w') as f: json.dump(d, f)
        os.replace(tmp, os.path.join(self.out, 'outputs.json'))

    def tick(self, force=False):
        if not self.on: return
        self.poll_companion()
        changed = self.read_log() or self.pending
        if not self.awake and NM_ID in self.can.ids_tx:
            self.awake = True; changed = True
            self.set_state('running', 'awake: the unit sends its network management')
        c = self.kids.crashed()
        if c:
            from hmiemu.run.proc import describe_exit
            self.power_off('stopped: %s %s' % (c.name, describe_exit(c))); return
        now = time.time()
        self.pending = changed
        if (changed or force) and now - self.last_emit >= self.EMIT_MS / 1000.0:
            v = self.dec.view(); self.last_emit = now; self.pending = False
            if v != self.last_view or force or self.awake != self.last_awake:
                self.last_view = v; self.last_awake = self.awake
                self.ev.emit('outputs', t_ms=self.dec.t_ms, awake=self.awake, **v)
                self.write_outputs(v)

    def loop(self):
        stop = []
        signal.signal(signal.SIGTERM, lambda *a: stop.append('SIGTERM'))
        signal.signal(signal.SIGINT, lambda *a: stop.append('SIGINT'))
        limit = float(os.environ.get('HMIEMU_RUN_LIMIT', '0') or 0); t0 = time.time(); stdin_ok = True
        self.announce(); self.power_on(); self.tick(force=True)
        try:
            while not stop:
                rs = [self.power.sock, self.can.sock] + ([sys.stdin.fileno()] if stdin_ok else [])
                try: r = select.select(rs, [], [], 0.05)[0]
                except InterruptedError: r = []
                for x in r:
                    if x == sys.stdin.fileno():
                        if not os.read(0, 4096): stdin_ok = False; stop.append('end of input')
                    elif x is self.power.sock:
                        for t in self.power.read():
                            if t == 'on': self.power_on()
                            elif t == 'off': self.power_off()
                    elif x is self.can.sock: self.can.on_datagrams()
                if self.on: self.can.poll()
                self.tick()
                if limit and time.time() - t0 > limit: stop.append('time limit (HMIEMU_RUN_LIMIT)')
        finally:
            self.kids.stop_all(); self.can.detach()
            self.ev.log('CAN frames received %d, sent by the unit %d; %d half steps of the mirror motor' % (self.can.rx, self.can.tx, self.dec.steps))
            self.set_state('stopped', 'ended (%s)' % (stop[0] if stop else 'error'))
        return 0
