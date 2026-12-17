"""The 'run' command (docs/INTERFACE.md): starts a family's emulators, link bridge and renderer, opens the family's ports and
reports events until end of input or SIGTERM.

The unit starts as on a bench with only the supply connected: nothing is fed to it. Power on (the default at start) starts the
emulators; power off ends them (the state is 'stopped' with the text "supply off") and power on starts them again from the unit's
stored state. A child that ends by itself stops the run's emulators ('stopped' with the reason). Developer switch (never used by the
app): HMIEMU_RUN_LIMIT=<seconds> ends the run after that time."""
import importlib
import json
import os
import select
import shlex
import signal
import subprocess
import sys
import time

from hmiemu.ports.endpoints import CanFileBridge, MostFileBridge, PowerPort, VideoPort, free_udp_port
from hmiemu.ports.someip_gw import Gateway
from hmiemu.run import tools
from hmiemu.run.events import Events
from hmiemu.run.proc import Children, describe_exit

READY = {'g30-high', 'rr-bo', 'supra-mid', 'g30-mid', 'mini-digital', 'g-basis-g45', 'bmw-6wb', 'mini-f5x-hud', 'bmw-f3x-6wa', 'hud-03'}
NOT_READY = {
    'mini-f5x-basic': 'run for mini-f5x-basic is not implemented yet: the unit runs its application in the lab recipe (families/mini_f5x_basic/run_fr.sh) but its display, a Yamaha YGV641 sprite controller, is not modelled',
    'bmw-nsi-basic': 'run for bmw-nsi-basic is not implemented yet: the unit runs its application in the lab recipe (families/bmw_nsi_basic/run_fr.sh) but the display interface is not identified yet',
    'bmw-i8': 'run for bmw-i8 is not implemented: the graphics unit only boots its kernel on the emerald board (hmiemu/families/bmw_i8/run_qemu.sh, docs/families/bmw-i8.md)',
    'ct-halo': 'run for ct-halo is not implemented: both cores of the chip start on the QEMU board minihalo (hmiemu/families/ct_halo/run_qemu.sh, a developer run), but the graphics side shuts the system down before it draws and the graphics core is not modelled (docs/families/ct-halo.md)',
    'bmw-jci-basic': 'run for bmw-jci-basic is not implemented yet: the unit runs its operating system and storage drivers in the lab recipe (families/bmw_jci_basic/run_fr.sh) but restarts itself every 0.8 s and its display is not identified',
}
RUN_DIR = os.path.dirname(os.path.abspath(__file__))


def recipe(family):
    return importlib.import_module('hmiemu.families.%s.recipe' % family.replace('-', '_'))


class QemuPairRun:
    """G-series families: function processor on QEMU board minikss, graphics unit on minidig, joined by their link files and wake-up
    pipes; GPU command stream -> spool.py -> liverender.py."""

    GSS_DELAY = 4.0          # the graphics unit starts this long after the function processor (in the car the latter powers it up)

    def __init__(self, args, rec, ev):
        self.args = args; self.rec = rec; self.ev = ev; self.fam = rec.FAMILY
        self.dir = os.path.join(args.work, self.fam); self.rd = os.path.join(self.dir, 'run'); self.state = os.path.join(self.dir, 'state')
        self.out = os.path.join(self.dir, 'out')
        self.qemu = tools.qemu(args.work)
        self.kids = Children(); self.on = False; self.asleep = False; self.t_on = 0; self.gss = None; self.render = None; self.rbuf = b''
        self.frames = {}; self.cur_state = None; self.video_file = None; self.net = None
        self.power = PowerPort(); self.can = CanFileBridge(getattr(rec, 'CAN_BUS', 'k-can'), ev) if 'can' in rec.PORTS else None
        self.video = VideoPort(864, 480) if 'video' in rec.PORTS else None
        self.most = MostFileBridge() if 'most' in rec.PORTS else None; self.inic_port = None
        self.gw = Gateway(known_ports=(30501, 30502, 30503, 30504, 30599), events=ev, known_tcp_ports=(30502, 30503)) if 'someip' in rec.PORTS else None

    def announce(self):
        p = dict(power=dict(kind='udp', port=self.power.sock.getsockname()[1]))
        if self.can: p['can'] = [dict(bus=self.can.bus, kind='udp', port=self.can.sock.getsockname()[1])]
        if self.gw:
            s = self.gw.ports()
            p['someip'] = dict(kind='ip', address='127.0.0.1', sd_port=s['sd_port'], ports=s['ports'], tcp=s['tcp'],
                               note='the cluster is 160.48.199.96 on VLAN 73 behind a gateway station 160.48.199.99; '
                                    'send to sd_port first to receive the offers (their endpoints are rewritten to the local ports); '
                                    'tcp: local TCP ports that connect to the cluster\'s TCP ports (no retransmission)')
        if self.video: p['video'] = dict(kind='udp', port=self.video.sock.getsockname()[1], width=864, height=480)
        if self.most: p['most'] = dict(kind='udp', port=self.most.sock.getsockname()[1])
        self.ev.emit('ports', **p)
        os.makedirs(self.rd, exist_ok=True)                          # for outside senders (probe): the same announcement as a file
        with open(os.path.join(self.rd, 'ports.json.tmp'), 'w') as f: json.dump(dict(p, pid=os.getpid()), f)
        os.replace(os.path.join(self.rd, 'ports.json.tmp'), os.path.join(self.rd, 'ports.json'))

    def set_state(self, st, text):
        if (st, text) != self.cur_state:
            self.cur_state = (st, text); self.ev.state(st, text)

    # ---- supply
    def power_on(self):
        """supply on: the unit sleeps until the bus wakes it (start_unit). The emulated function processor cannot be woken from its
        standby by the bus (not modelled), so it is started at the first CAN frame, as after a wake-up by CAN (warm start)."""
        if self.on or self.asleep: return
        self.clear_pictures()
        if not self.can or not getattr(self.rec, 'WAKE_ON_CAN', True): return self.start_unit()
        self.asleep = True; self.can.attach_pending()
        self.set_state('booting', 'supply on; the unit sleeps until bus wake-up (no CAN received yet)')

    def clear_pictures(self):
        for n in self.rec.DISPLAYS.values():                          # no picture of an earlier start is shown as this one's
            try: os.unlink(os.path.join(self.out, n + '.png'))
            except FileNotFoundError: pass

    def start_unit(self):
        self.asleep = False
        os.makedirs(self.rd, exist_ok=True); os.makedirs(self.out, exist_ok=True)
        for f in ('link.in', 'link.out', 'link.kw', 'link.gw', 'can.in', 'can.out', 'most.in', 'most.out', 'inic.txt', 'gt.gpu3d', 'gt.gpu2d', 'gt.gpuvg', 'k_log.txt', 'q_log.txt', 'render_notes.txt',
                  'q_ser0.txt', 'q_ser1.txt', 'video.raw', 'kss.txt', 'gss.txt', 'render.txt', 'spool.txt'):
            try: os.unlink(os.path.join(self.rd, f))
            except FileNotFoundError: pass
        self.clear_pictures()
        sp = os.path.join(self.rd, 'spool')
        if os.path.isdir(sp):
            for f in os.listdir(sp): os.unlink(os.path.join(sp, f))
        open(os.path.join(self.rd, 'link.in'), 'w').close(); open(os.path.join(self.rd, 'can.in'), 'w').close()
        os.mkfifo(os.path.join(self.rd, 'link.kw')); os.mkfifo(os.path.join(self.rd, 'link.gw')); os.mkfifo(os.path.join(self.rd, 'gt.gpu3d'))
        self.rec.state_files(self)
        self.video_file = os.path.join(self.rd, 'video.raw') if self.video else None
        if self.video: self.video.attach(self.video_file)
        if self.gw:
            self.net = (self.gw.eth.getsockname()[1], free_udp_port()); self.gw.qemu_port = self.net[1]
        if self.can: self.can.attach(os.path.join(self.rd, 'can'), keep_pending=True)
        py = sys.executable
        if self.most:
            self.most.attach(os.path.join(self.rd, 'most')); self.inic_port = free_tcp_port(); inic_log = os.path.join(self.rd, 'inic.txt')
            self.kids.start('MOST interface chip', [py, os.path.join(RUN_DIR, 'ports', 'inic_server.py'), str(self.inic_port), os.path.join(RUN_DIR, 'ports', 'inic_minidig.py')],
                            env=dict(INIC_LIVE=os.path.join(self.rd, 'most')), cwd=self.dir, log=inic_log)
            t = time.time()
            while time.time() - t < 10:                           # it serves one connection: the board must not connect before it listens
                try:
                    if 'waiting for the board' in open(inic_log).read(): break
                except OSError: pass
                time.sleep(0.05)
        self.kids.start('spool', [py, os.path.join(RUN_DIR, 'run', 'spool.py'), os.path.join(self.rd, 'gt.gpu3d'), sp], log=os.path.join(self.rd, 'spool.txt'))
        disp = []
        for (w, h), n in self.rec.DISPLAYS.items(): disp += ['--display', '%dx%d=%s' % (w, h, n)]
        self.render = self.kids.start('renderer', [py, os.path.join(RUN_DIR, 'run', 'liverender.py'), sp, self.out] + disp + (['--flip'] if getattr(self.rec, 'FLIP', True) else []) + sum((['--flip-display', n] for n in getattr(self.rec, 'FLIP_DISPLAYS', ())), []) + ['--gpu'] + (['--raw'] if getattr(self.args, 'raw_pictures', False) else []),
                                      stdout=subprocess.PIPE, log=os.path.join(self.rd, 'render.txt'))
        os.set_blocking(self.render.p.stdout.fileno(), False); self.rbuf = b''
        self.kids.start('function processor', self.rec.kss_argv(self), env=self.rec.kss_env(self), cwd=self.rd, log=os.path.join(self.rd, 'kss.txt'))
        self.on = True; self.t_on = time.time(); self.gss = None
        self.set_state('booting', 'bus wake-up; function processor starting' if self.can else 'supply on; starting')

    def power_off(self, why='supply off'):
        if self.on or self.kids.all:
            self.kids.stop_all(); self.render = None
        if self.can: self.can.detach()
        if self.most: self.most.detach()
        self.on = False; self.asleep = False; self.gss = None
        self.set_state('stopped', why)

    # ---- running
    def tick(self):
        if self.asleep and self.can and self.can.rx: self.start_unit()
        if not self.on: return
        if self.gss is None and time.time() - self.t_on >= getattr(self.rec, 'GSS_DELAY', self.GSS_DELAY):
            self.gss = self.kids.start('graphics unit', self.rec.gss_argv(self), env=self.rec.gss_env(self), cwd=self.rd, log=os.path.join(self.rd, 'gss.txt'))
            self.set_state('booting', 'graphics unit starting')
        if self.can: self.can.poll()
        if self.most: self.most.poll()
        c = self.kids.crashed()
        if c:
            why = '%s %s' % (c.name, describe_exit(c))
            self.power_off('stopped: ' + why); return
        if self.frames:
            if not self.can or not getattr(self.rec, 'WAKE_ON_CAN', True): t = getattr(self.rec, 'RUNNING_TEXT', 'running')       # (no wake-up by CAN: the stand-in plays the bus)
            elif 0x560 in self.can.ids_tx: t = 'running; bus awake (the unit sends its network management 560)'
            elif self.can.rx == 0: t = 'running; waiting for bus wake-up (no CAN received: vehicle state 03C and network management 510)'
            else: t = 'running; CAN received, the unit has not joined the network yet'
            self.set_state('running', t)

    def on_render_output(self):
        try: d = os.read(self.render.p.stdout.fileno(), 65536)
        except BlockingIOError: return
        if not d: return
        self.rbuf += d
        while b'\n' in self.rbuf:
            line, self.rbuf = self.rbuf.split(b'\n', 1)
            try: o = json.loads(line)
            except ValueError:                                       # the renderer's notes (unsupported formats and the like)
                with open(os.path.join(self.rd, 'render_notes.txt'), 'ab') as nf: nf.write(line + b'\n')
                continue
            if 'display' in o:
                self.frames[o['display']] = self.frames.get(o['display'], 0) + 1
                extra = dict(raw=os.path.abspath(o['raw'])) if o.get('raw') else {}
                self.ev.emit('frame', display=o['display'], n=o['n'], width=o['width'], height=o['height'], path=os.path.abspath(o['path']), **extra)
            elif 'log' in o: self.ev.log(o['log'])

    def loop(self):
        stop = []
        signal.signal(signal.SIGTERM, lambda *a: stop.append('SIGTERM'))
        signal.signal(signal.SIGINT, lambda *a: stop.append('SIGINT'))
        limit = float(os.environ.get('HMIEMU_RUN_LIMIT', '0') or 0); t0 = time.time()
        self.announce(); self.power_on()
        stdin_ok = True
        try:
            while not stop:
                rs = [self.power.sock] + ([self.can.sock] if self.can else []) + ([self.video.sock] if self.video else []) + ([self.most.sock] if self.most else []) + (self.gw.sockets() if self.gw else [])
                if stdin_ok: rs.append(sys.stdin.fileno())
                if self.render is not None and self.render.p.stdout: rs.append(self.render.p.stdout.fileno())
                try: r = select.select(rs, [], [], 0.05)[0]
                except InterruptedError: r = []
                for x in r:
                    if x == sys.stdin.fileno():
                        if not os.read(0, 4096): stdin_ok = False; stop.append('end of input')
                    elif x is self.power.sock:
                        for t in self.power.read():
                            if t == 'on': self.power_on()
                            elif t == 'off': self.power_off()
                    elif self.can and x is self.can.sock: self.can.on_datagrams()
                    elif self.video and x is self.video.sock: self.video.on_datagrams()
                    elif self.most and x is self.most.sock: self.most.on_datagrams()
                    elif self.render is not None and self.render.p.stdout and x == self.render.p.stdout.fileno(): self.on_render_output()
                    elif self.gw: self.gw.on_readable(x)
                self.tick()
                if limit and time.time() - t0 > limit: stop.append('time limit (HMIEMU_RUN_LIMIT)')
        finally:
            self.kids.stop_all()
            if self.can: self.can.detach()
            if self.most: self.most.detach()
            el = time.time() - t0
            self.ev.log('frames written: %s in %.0f s%s' % (', '.join('%s %d' % kv for kv in sorted(self.frames.items())) or 'none', el,
                        '; CAN frames received %d, sent by the unit %d' % (self.can.rx, self.can.tx) if self.can else ''))
            self.set_state('stopped', 'ended (%s)' % (stop[0] if stop else 'error'))
        return 0


class FrMipsRun:
    """bmw-6wb: the function processor on the C FR runner (hmiemu/run/fr/frrun) and the graphics unit on the MIPS runner (mipsrun.py), joined by
    their link socket (frrun listens: HUD_IPC; mipsrun connects: --ipc-sock); CAN to both (one bus), MOST to the graphics unit's interface chip
    stand-in (hmiemu/run/livefile.py files); pictures from the MIPS runner's graphics accelerator (--frames), the newest of each display copied
    to <work>/bmw-6wb/out/<display>.png. The unit sleeps until bus wake-up, as with the G-series."""

    FRAMES_MS = 300                   # a picture of each display every 300 ms of wall-clock time (the firmware also draws without the accelerator)

    def __init__(self, args, rec, ev):
        from hmiemu import requirements
        self.args = args; self.rec = rec; self.ev = ev; self.fam = rec.FAMILY
        self.dir = os.path.join(args.work, self.fam); self.rd = os.path.join(self.dir, 'run'); self.out = os.path.join(self.dir, 'out')
        self.fd = os.path.join(self.rd, 'frames')
        p = requirements.Paths(args.work)
        self.frrun = p.frrun; self.python = p.python
        if not os.path.isfile(self.frrun): raise tools.Missing('the FR runner is not built (%s): install it (requirement frrun)' % self.frrun)
        if not os.path.exists(self.python): raise tools.Missing('no Python environment with unicorn and numpy at %s: install it (requirement venv)' % self.python)
        self.kids = Children(); self.on = False; self.asleep = False; self.cur_state = None; self.frames = {}; self.seen = {}
        self.power = PowerPort(); self.can = CanFileBridge('k-can', ev); self.most = MostFileBridge()

    def announce(self):
        p = dict(power=dict(kind='udp', port=self.power.sock.getsockname()[1]),
                 can=[dict(bus=self.can.bus, kind='udp', port=self.can.sock.getsockname()[1])],
                 most=dict(kind='udp', port=self.most.sock.getsockname()[1]))
        self.ev.emit('ports', **p)
        os.makedirs(self.rd, exist_ok=True)
        with open(os.path.join(self.rd, 'ports.json.tmp'), 'w') as f: json.dump(dict(p, pid=os.getpid()), f)
        os.replace(os.path.join(self.rd, 'ports.json.tmp'), os.path.join(self.rd, 'ports.json'))

    def set_state(self, st, text):
        if (st, text) != self.cur_state:
            self.cur_state = (st, text); self.ev.state(st, text)

    def clear_pictures(self):
        for n in getattr(self.rec, 'CLEAR_DISPLAYS', self.rec.DISPLAYS):
            try: os.unlink(os.path.join(self.out, n + '.png'))
            except FileNotFoundError: pass

    def power_on(self):
        if self.on or self.asleep: return
        self.clear_pictures(); self.asleep = True; self.can.attach_pending()
        self.set_state('booting', 'supply on; the unit sleeps until bus wake-up (no CAN received yet)')

    def start_unit(self):
        self.asleep = False
        os.makedirs(self.rd, exist_ok=True); os.makedirs(self.out, exist_ok=True); os.makedirs(self.fd, exist_ok=True)
        for f in ('can.in', 'can.out', 'most.in', 'most.out', 'fr.txt', 'mips.txt'):
            try: os.unlink(os.path.join(self.rd, f))
            except FileNotFoundError: pass
        for f in os.listdir(self.fd): os.unlink(os.path.join(self.fd, f))
        self.seen = {}
        self.can.attach(os.path.join(self.rd, 'can'), keep_pending=True); self.most.attach(os.path.join(self.rd, 'most'))
        r = self.rec; port = free_tcp_port()
        env = dict(r.FR_ENV, HUD_IPC='%d:%d:%d' % (port, r.FR_IPC_FROM, r.FR_IPC_STEP), HUD_CAN_LIVE=os.path.join(self.rd, 'can'))
        self.kids.start('function processor', [self.frrun, os.path.join(self.dir, r.FR_IMAGE), r.FR_ARGS[0], str(10 ** 15)] + r.FR_ARGS[1:],
                        env=env, cwd=self.dir, log=os.path.join(self.rd, 'fr.txt'))
        menv = dict(r.MIPS_ENV, MIPS_PNG_LEVEL='1', MIPS_CAN_LIVE=os.path.join(self.rd, 'can'), MIPS_INIC_LIVE=os.path.join(self.rd, 'most'))
        self.kids.start('graphics unit', [self.python, os.path.join(RUN_DIR, 'run', 'mipsrun.py'), str(10 ** 13)] + r.MIPS_FILES + r.MIPS_OPTS +
                        ['--ipc-sock', '%d:%d:%s' % (port, r.MIPS_STEP * r.MIPS_SPEED, getattr(r, 'MIPS_IPC_FROM', 'select')), '--frames', self.fd, '--frames-ms', str(self.FRAMES_MS),
                         '--frames-only', ','.join(r.DISPLAYS.values())],
                        env=menv, cwd=self.dir, log=os.path.join(self.rd, 'mips.txt'))
        self.on = True
        self.set_state('booting', 'bus wake-up; function processor and graphics unit starting')

    def power_off(self, why='supply off'):
        if self.on or self.kids.all: self.kids.stop_all()
        self.can.detach(); self.most.detach()
        self.on = False; self.asleep = False
        self.set_state('stopped', why)

    def pictures(self):
        """the MIPS runner writes <name>_<n>.png every FRAMES_MS: the newest complete one of each display goes to out/<display>.png (older ones are removed)"""
        try: names = os.listdir(self.fd)
        except FileNotFoundError: return
        for disp, pre in self.rec.DISPLAYS.items():
            best = None
            for f in names:
                if f.startswith(pre + '_') and f.endswith('.png') and f[len(pre) + 1:-4].isdigit():
                    n = int(f[len(pre) + 1:-4])
                    if best is None or n > best[0]: best = (n, f)
            if best is None or self.seen.get(disp) == best[0]: continue
            src = os.path.join(self.fd, best[1]); dst = os.path.join(self.out, disp + '.png')
            try:
                d = open(src, 'rb').read()
                if len(d) < 45 or d[-8:-4] != b'IEND': continue          # still being written (the runner writes in place): next round
                w, h = int.from_bytes(d[16:20], 'big'), int.from_bytes(d[20:24], 'big')
                with open(dst + '.tmp', 'wb') as f: f.write(d)
                os.replace(dst + '.tmp', dst)
            except OSError: continue
            self.seen[disp] = best[0]; self.frames[disp] = self.frames.get(disp, 0) + 1
            for f in names:                                    # the pictures before it are not needed any more
                if f.startswith(pre + '_') and f != best[1] and f[len(pre) + 1:-4].isdigit() and int(f[len(pre) + 1:-4]) < best[0]:
                    try: os.unlink(os.path.join(self.fd, f))
                    except OSError: pass
            self.ev.emit('frame', display=disp, n=self.frames[disp], width=w, height=h, path=os.path.abspath(dst))

    def tick(self):
        if self.asleep and self.can.rx: self.start_unit()
        if not self.on: return
        self.can.poll(); self.most.poll()
        c = self.kids.crashed()
        if c: self.power_off('stopped: %s %s' % (c.name, describe_exit(c))); return
        self.pictures()
        if self.frames:
            self.set_state('running', 'running; bus awake (the unit sends its network management)' if self.can.tx else 'running; CAN received, nothing sent by the unit yet')

    def loop(self):
        stop = []
        signal.signal(signal.SIGTERM, lambda *a: stop.append('SIGTERM'))
        signal.signal(signal.SIGINT, lambda *a: stop.append('SIGINT'))
        limit = float(os.environ.get('HMIEMU_RUN_LIMIT', '0') or 0); t0 = time.time(); last_pic = 0
        self.announce(); self.power_on()
        stdin_ok = True
        try:
            while not stop:
                rs = [self.power.sock, self.can.sock, self.most.sock] + ([sys.stdin.fileno()] if stdin_ok else [])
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
                    elif x is self.most.sock: self.most.on_datagrams()
                if time.time() - last_pic > 0.1: last_pic = time.time(); self.tick()
                else:
                    if self.asleep and self.can.rx: self.start_unit()
                    if self.on: self.can.poll(); self.most.poll()
                if limit and time.time() - t0 > limit: stop.append('time limit (HMIEMU_RUN_LIMIT)')
        finally:
            self.kids.stop_all(); self.can.detach(); self.most.detach()
            self.ev.log('frames written: %s in %.0f s; CAN frames received %d, sent by the unit %d' % (', '.join('%s %d' % kv for kv in sorted(self.frames.items())) or 'none',
                        time.time() - t0, self.can.rx, self.can.tx))
            self.set_state('stopped', 'ended (%s)' % (stop[0] if stop else 'error'))
        return 0


class FrJadeRun(FrMipsRun):
    """mini-f5x-hud and bmw-f3x-6wa: the FR side on the C FR runner and the ARM side on the QEMU board minijade (boards/qemu/minijade.c), joined by
    their link socket (frrun's HUD_LINK_SOCK listens, the board's JADE_LINK connects; the board waits for it until the FR side has started its link:
    MINI tick 880,000,000, F3x 25,000,000); CAN to the FR side (HUD_CAN_LIVE); on the MINI MOST to the interface chip stand-in that the board's
    MediaLB asks (hmiemu/ports/inic_server.py serving inic.py with INIC_LIVE), on the F3x the same with its own chip model (recipe INIC_MODEL, inic_6wa.py). Settings in the families' recipe.py. The board logs display lists and writes the graphics memory out every half second of virtual time; the live
    renderer hmiemu/run/jadelive.py draws them into <name>_<n>.png, and the newest of each display goes to <work>/mini-f5x-hud/out/<display>.png.
    The unit sleeps until bus wake-up."""

    def __init__(self, args, rec, ev):
        from hmiemu import requirements
        self.args = args; self.rec = rec; self.ev = ev; self.fam = rec.FAMILY
        self.dir = os.path.join(args.work, self.fam); self.rd = os.path.join(self.dir, 'run'); self.out = os.path.join(self.dir, 'out')
        self.fd = os.path.join(self.rd, 'frames')
        self.vdir = rec.variant_dir(self.dir, args) if hasattr(rec, 'variant_dir') else self.dir      # the set-up's folder (a variant's, where the family has variants)
        p = requirements.Paths(args.work)
        self.frrun = p.frrun; self.qemu = p.qemu
        if not os.path.isfile(self.frrun): raise tools.Missing('the FR runner is not built (%s): install it (requirement frrun)' % self.frrun)
        ok, _v, why = requirements.Checker(p).c_jade()
        if not ok: raise tools.Missing('QEMU with the current minijade board is needed (%s): %s; install it (requirement jade)' % (self.qemu, why))
        self.kids = Children(); self.on = False; self.asleep = False; self.cur_state = None; self.frames = {}; self.seen = {}
        self.power = PowerPort(); self.can = CanFileBridge('k-can', ev); self.most = MostFileBridge()

    def announce(self):
        if self.rec.MOST: return FrMipsRun.announce(self)
        p = dict(power=dict(kind='udp', port=self.power.sock.getsockname()[1]), can=[dict(bus=self.can.bus, kind='udp', port=self.can.sock.getsockname()[1])])
        self.ev.emit('ports', **p)
        os.makedirs(self.rd, exist_ok=True)
        with open(os.path.join(self.rd, 'ports.json.tmp'), 'w') as f: json.dump(dict(p, pid=os.getpid()), f)
        os.replace(os.path.join(self.rd, 'ports.json.tmp'), os.path.join(self.rd, 'ports.json'))

    def start_unit(self):
        self.asleep = False
        os.makedirs(self.rd, exist_ok=True); os.makedirs(self.out, exist_ok=True); os.makedirs(self.fd, exist_ok=True)
        for f in ('can.in', 'can.out', 'most.in', 'most.out', 'fr.txt', 'arm.txt', 'inic.txt', 'render.txt', 'lists.bin', 'vram.bin', 'vram.bin.at'):
            try: os.unlink(os.path.join(self.rd, f))
            except FileNotFoundError: pass
        for f in os.listdir(self.fd): os.unlink(os.path.join(self.fd, f))
        self.seen = {}
        self.can.attach(os.path.join(self.rd, 'can'), keep_pending=True); self.most.attach(os.path.join(self.rd, 'most'))
        r = self.rec; link = free_tcp_port(); ip = free_tcp_port()
        fr_env, jade_env = r.adapt_env(self.vdir, r.FR_ENV, r.JADE_ENV) if hasattr(r, 'adapt_env') else (r.FR_ENV, r.JADE_ENV)      # the addresses of the unit versions that were set up
        env = dict(fr_env, HUD_LINK_SOCK='%d:%d:%d' % (link, r.FR_LINK_FROM, r.FR_LINK_STEP), HUD_CAN_LIVE=os.path.join(self.rd, 'can'))
        self.kids.start('function processor', [self.frrun, os.path.join(self.vdir, r.FR_IMAGE), r.FR_ARGS[0], str(10 ** 15)] + r.FR_ARGS[1:],
                        env=env, cwd=self.dir, log=os.path.join(self.rd, 'fr.txt'))
        jenv = dict(jade_env, JADE_LINK=str(link), JADE_GDCLOG=os.path.join(self.rd, 'lists.bin'),
                    JADE_DUMP='%s:%s' % (r.JADE_DUMP, os.path.join(self.rd, 'vram.bin')), JADE_DUMP_MS=str(r.JADE_DUMP_MS))
        if r.MOST:
            inic_log = os.path.join(self.rd, 'inic.txt')
            self.kids.start('MOST interface chip', [sys.executable, os.path.join(RUN_DIR, 'ports', 'inic_server.py'), str(ip)]
                            + ([os.path.join(RUN_DIR, 'ports', r.INIC_MODEL)] if getattr(r, 'INIC_MODEL', None) else []),      # a family's own chip model (bmw-f3x-6wa)
                            env=dict(getattr(r, 'INIC_ENV', {}), INIC_LIVE=os.path.join(self.rd, 'most')), cwd=self.dir, log=inic_log)
            t = time.time()
            while time.time() - t < 10:                       # it serves one connection: the board must not connect before it listens
                try:
                    if 'waiting for the board' in open(inic_log).read(): break
                except OSError: pass
                time.sleep(0.05)
            jenv['JADE_INIC'] = str(ip)
        ranges, loads = r.flash_loaders(self.vdir)
        jenv['JADE_FLASH'] = ranges
        self.kids.start('ARM side', [self.qemu, '-M', 'minijade', '-display', 'none', '-monitor', 'none', '-serial', 'none',
                                     '-icount', 'shift=%d,align=off,sleep=off' % r.JADE_SHIFT] + loads + ['-device', 'loader,addr=0x%X,cpu-num=0' % r.ARM_ENTRY]
                                    + (shlex.split(os.environ['HMIEMU_DEV_QEMU_ARGS']) if os.environ.get('HMIEMU_DEV_QEMU_ARGS') else []),      # developers: more QEMU options (tracing, the debugger port)
                        env=jenv, cwd=self.dir, log=os.path.join(self.rd, 'arm.txt'))
        renderer = getattr(r, 'JADE_RENDERER', os.path.join(RUN_DIR, 'run', 'jadelive.py'))
        self.kids.start('renderer', [sys.executable, renderer, os.path.join(self.rd, 'lists.bin'),
                                     os.path.join(self.rd, 'vram.bin'), '%X' % r.JADE_VBASE, self.fd] + r.JADE_DISPLAYS,
                        cwd=self.dir, log=os.path.join(self.rd, 'render.txt'))
        self.on = True
        self.set_state('booting', 'bus wake-up; function processor starting (the ARM side follows when the link opens)')


def free_tcp_port():
    import socket
    if os.environ.get('HMIEMU_LINK_PORT'): return int(os.environ['HMIEMU_LINK_PORT'])        # developer: a fixed port for the link between the two processors (several runs side by side)
    s = socket.socket(); s.bind(('127.0.0.1', 0)); p = s.getsockname()[1]; s.close()
    return p


def main(args):
    ev = Events(args.json); fam = args.family
    if fam not in READY:
        return ev.done(False, NOT_READY.get(fam, 'unknown family %r' % fam))
    rec = recipe(fam); d = os.path.join(args.work, fam)
    if hasattr(rec, 'for_work'): rec = rec.for_work(d)          # a family with more than one unit set: the one that was set up
    if hasattr(rec, 'for_variant'):
        from hmiemu.setup.steps import SetupError
        try: rec = rec.for_variant(getattr(args, 'variant', None))
        except SetupError as e: return ev.done(False, str(e))
    vd = rec.variant_dir(d, args) if hasattr(rec, 'variant_dir') else d          # a family with variants (bmw-f3x-6wa) sets each one up in its own folder
    missing = [f for f in rec.OUTPUTS if not os.path.exists(os.path.join(vd, f))]
    if missing: return ev.done(False, 'not set up: %s missing in %s (run setup first)' % (', '.join(missing), vd))
    if fam == 'hud-03':
        from hmiemu.run.hud03 import Hud03Run
        try: r = Hud03Run(args, rec, ev)
        except tools.Missing as e: return ev.done(False, str(e))
        return r.loop()
    if fam in ('bmw-6wb', 'mini-f5x-hud', 'bmw-f3x-6wa'):
        try: r = (FrMipsRun if fam == 'bmw-6wb' else FrJadeRun)(args, rec, ev)
        except tools.Missing as e: return ev.done(False, str(e))
        return r.loop()
    lack = tools.this_python_has('numpy', 'PIL')
    if lack: return ev.done(False, 'the renderer needs the Python packages %s in %s' % (', '.join(lack), sys.executable))
    try: r = QemuPairRun(args, rec, ev)
    except tools.Missing as e: return ev.done(False, str(e))
    return r.loop()
