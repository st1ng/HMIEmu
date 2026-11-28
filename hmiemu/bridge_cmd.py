"""The 'bridge' command (docs/INTERFACE.md): `bridge livi <family>` makes LIVI, the open-source CarPlay and Android Auto head unit, the
source of the vehicle signals of a running family. It reads LIVI's telemetry from LIVI's core socket (hmiemu/ports/livi_core.py) and
sends the family's CAN messages for the signals LIVI has values for, like `probe` does and only to the announced CAN port
(docs/CONTROLS.md, section 3 has the mapping). `bridge idemu <family>` does the same with IDEmu, the emulator of the BMW iDrive 5 / 6 head
unit (NBT Evo): its virtual car's signals and its guidance come from IDEmu's web interface (hmiemu/ports/idemu_core.py).

options: --socket PATH (LIVI's core socket), --url URL (IDEmu's web interface), --raw-can / --raw-most (idemu: IDEmu's own CAN frames and its MOST messages to the
cluster, unchanged), --most-network (idemu --raw-most: also play the MOST network master and the registry the cluster needs), --can-tcp PORT (IDEmu's CAN text server), --follow-ignition (idemu: the ignition signal follows
IDEmu's terminal state), --forward (idemu: the head unit's own SOME/IP guidance frames go to the cluster unchanged), --ignition (also hold ignition on), --guidance (also draw the source's navigation on the cluster:
docs/INTERFACE.md; needs the guidance writer of hmiemu/guidance.py), --left-hand-traffic, --for SECONDS, --port N (the CAN port;
default: from the ports the run announced), --json."""
import select
import signal
import socket
import struct
import time

from hmiemu import guidance, probe
from hmiemu.ports import aa_tap, display_sink, idemu_core, livi_core, most_net, pip_picture, someip_gate
from hmiemu.ports.endpoints import unpack_most
from hmiemu.run.events import Events

RETRY_S = 2.0           # LIVI not there yet: try again this often
EVENT_GAP_S = 0.5       # at most this often a 'signal' or 'navigation' event per name (values come at the pusher's rate)
NAV_KEYS = ('active', 'roadName', 'afterRoadName', 'maneuverText', 'maneuverDistanceText', 'maneuverType', 'turnSide', 'junctionType', 'etaText',
            'destinationName')
PROVIDED = ('speed', 'rpm', 'gear')


# ---- LIVI's values -> signals of the controls file (docs/CONTROLS.md, section 3)

def _num(v):
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def gear_state(gear, reverse, states):
    """the state name of the family's gear signal for LIVI's gear value, or None"""
    if reverse is True: want = 'R'
    elif isinstance(gear, bool) or gear is None: return None
    elif isinstance(gear, (int, float)):
        want = 'R' if gear < 0 else 'N' if gear == 0 else 'D'
    elif isinstance(gear, str):
        g = gear.strip().upper()
        want = g if g in ('P', 'R', 'N', 'D') else 'DS' if g == 'S' and 'DS' in states else 'D' if g == 'S' or (g[:1] == 'M' and g[1:].isdigit()) else None
    else: return None
    return want if want in states else None


def signals_from_telemetry(tel, controls):
    """{signal: (value, source field, clamped)} for the signals LIVI has a value for and the family has; second result: the names
    LIVI has a value for but the family has no signal for"""
    sigs = {s['name']: s for s in controls.get('signals', [])}
    want = {}
    for name, field in (('speed', 'speedKph'), ('rpm', 'rpm')):
        v = _num(tel.get(field))
        if v is not None: want[name] = (v, field)
    gear, rev = tel.get('gear'), tel.get('reverse')
    if gear is not None or rev is True: want['gear'] = ((gear, rev), 'reverse' if rev is True else 'gear')
    out = {}; missing = []
    for name, (v, field) in want.items():
        s = sigs.get(name)
        if s is None: missing.append(name); continue
        if name == 'gear':
            st = gear_state(v[0], v[1], s.get('states', {})) if s['kind'] == 'enum' else None
            if st is not None: out[name] = (st, field, False)
            continue
        if s['kind'] != 'number': continue
        lo, hi = s.get('min', v), s.get('max', v); c = min(max(v, lo), hi)
        out[name] = (c, field, c != v)
    return out, missing


def nav_summary(nav):
    return {k: nav[k] for k in NAV_KEYS if isinstance(nav, dict) and nav.get(k) is not None}


# ---- the cyclic sender

class Cyclic:
    """Keeps the messages of the active signals going at their cycle times (counter and checksum as in probe.Message). Signals that
    use the same message are merged into one frame; a changed value goes out at once, the counter goes on."""

    def __init__(self, controls, send):
        self.c = controls; self.send = send; self.sig = {}; self.msg = {}; self.count = {}

    def set(self, name, rest):
        """a signal's value (rest as `probe` takes it); returns an error text or None"""
        jobs, err = probe.plan(self.c, name, rest)
        if err: return err
        self.sig[name] = jobs; self._rebuild(); return None

    def clear(self, name):
        if self.sig.pop(name, None) is not None: self._rebuild()

    def _rebuild(self):
        want = {}
        for jobs in self.sig.values():
            for m, vals in jobs: want.setdefault(m['name'], (m, {}))[1].update(vals)
        now = time.time(); new = {}
        for name, (m, vals) in want.items():
            old = self.msg.get(name); msg = probe.Message(self.c, m, vals)
            if old and old['vals'] == vals: new[name] = old; continue
            if old: msg.n = old['msg'].n
            new[name] = dict(msg=msg, vals=vals, per=m.get('cycle_ms', 0) / 1000.0, due=now)
        self.msg = new

    def tick(self, now):
        """sends what is due; returns the time of the next one (None: nothing cyclic)"""
        nxt = None
        for name, e in self.msg.items():
            if e['due'] is not None and now >= e['due']:
                self.send(e['msg'].m, e['msg'].next()); self.count[name] = self.count.get(name, 0) + 1
                if e['per']:
                    e['due'] += e['per']
                    if e['due'] < now - 1: e['due'] = now + e['per']
                else: e['due'] = None
            if e['due'] is not None: nxt = e['due'] if nxt is None else min(nxt, e['due'])
        return nxt


# ---- the command

def start_guidance(args, fam, ev):
    """(gate, session, error text): the TCP gate and the guidance session on the run's SOME/IP port, after the checks that need no
    LIVI; the writer itself is started when the session is open"""
    p, err = probe.announced(args, fam)
    if err: return None, None, err
    someip = p.get('someip')
    if not someip: return None, None, '%s announces no SOME/IP port: no guidance for this family' % fam
    udp = someip.get('ports', {}).get('30502')
    if not udp: return None, None, '%s does not announce the local port of the guidance service (30502)' % fam
    args.video_ports = None
    if getattr(args, 'forward', False): args.sender_path = None                      # the head unit's software is the writer
    else:
        path, err = guidance.find_sender(args.work, pip=args.video)
        if err: return None, None, err
        args.sender_path = path
    if args.video:
        tcp = someip.get('tcp', {}).get('30503'); vp = p.get('video', {}).get('port')
        if not someip.get('sd_port') or not tcp: return None, None, '%s does not announce the local TCP port of the display sink (30503): the run is too old for --video' % fam
        if not vp: return None, None, '%s announces no video port' % fam
        args.video_ports = (someip['sd_port'], tcp, vp)
    return someip_gate.TcpGate(udp), someip_gate.RicSession(udp), None


def main(args):
    ev = Events(args.json); fam = args.family
    kind = getattr(args, 'kind', 'livi') or 'livi'
    label = 'IDEmu' if kind == 'idemu' else 'LIVI'
    if kind == 'idemu' and getattr(args, 'video_source', 'drawn') == 'aa-cluster': return ev.done(False, "--video-source aa-cluster needs LIVI's Android Auto video, not IDEmu")
    forward = bool(getattr(args, 'forward', False))
    if forward and kind != 'idemu': return ev.done(False, "--forward is for the head unit's own frames: bridge idemu")
    if forward and getattr(args, 'video', False): return ev.done(False, "--forward and --video do not go together: the picture is drawn by the bridge's writer, --forward has none")
    if forward: args.guidance = True
    raw_can = bool(getattr(args, 'raw_can', False)); raw_most = bool(getattr(args, 'raw_most', False))
    if (raw_can or raw_most) and kind != 'idemu': return ev.done(False, '--raw-can and --raw-most are for the head unit of IDEmu: bridge idemu')
    most_net_on = bool(getattr(args, 'most_network', False))
    if most_net_on and not raw_most: return ev.done(False, '--most-network goes with --raw-most')
    if raw_can and (args.ignition or getattr(args, 'follow_ignition', False)): return ev.done(False, "--raw-can sends IDEmu's frames only: the ignition is whatever its bus carries")
    controls = probe.load_controls(fam)
    if controls is None: return ev.done(False, 'no controls for family %r' % fam)
    port, err = probe.can_port(args, fam)
    if err:
        if raw_most and not raw_can and not args.ignition and not getattr(args, 'follow_ignition', False): port = None       # a MOST-only bridge: the family has no CAN port (mini-digital)
        else: return ev.done(False, err)
    most_port = None
    if raw_most:
        pp, err = probe.announced(args, fam)
        if err: return ev.done(False, err)
        most_port = (pp.get('most') or {}).get('port')
        if not most_port: return ev.done(False, '%s announces no MOST port: --raw-most needs a family with one (mini-f5x-hud, bmw-6wb)' % fam)
        if most_net_on and (not controls.get('guidance') or controls['guidance'].get('transport', 'most') != 'most'): return ev.done(False, '%s has no MOST network settings (the guidance section of its controls file)' % fam)
    gate = ric = sender = sink = feed = tap = decoder = None
    if args.video_source == 'aa-cluster': args.video = True
    if args.video: args.guidance = True
    ffmpeg = None
    if args.video_source == 'aa-cluster':
        ffmpeg, err = aa_tap.find_ffmpeg()
        if err: return ev.done(False, err)
    if args.guidance:
        gate, ric, err = start_guidance(args, fam, ev)
        if err: return ev.done(False, err)
    sk = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)

    def send(m, data):
        if port is None: return
        ident = int(m['id'], 16)
        sk.sendto(struct.pack('<IB3x8s', ident | (0x80000000 if ident > 0x7FF else 0), len(data), data.ljust(8, b'\0')), ('127.0.0.1', port))

    def send_raw(ident, ext, data):
        if port is None: return
        sk.sendto(struct.pack('<IB3x8s', ident | (0x80000000 if ext else 0), len(data), bytes(data).ljust(8, b'\0')), ('127.0.0.1', port))

    cyc = Cyclic(controls, send)
    rawcan = None; raw = dict(can_to=0, can_from=0, most_to=0, most_from=0, ids_to=set(), ids_from=set()); msk = None; can_next = 0.0
    if raw_most: msk = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); msk.setblocking(False)
    net = most_net.NetworkOnly(controls['guidance']) if most_net_on else None
    most_q = []; most_next = 0.0                                    # the head unit's messages wait here: one every `gap` (the cluster's stack takes them one by one), and with --most-network not before the network is up
    most_gap = ((controls.get('guidance') or {}).get('gap_ms') or 100) / 1000.0
    if net: ev.emit('most', state='waiting', text='playing the MOST network master and registry: waiting for the cluster to attach and ask')
    if args.ignition:
        err = cyc.set('ignition', ['on'])
        if err:
            if gate: gate.close()
            return ev.done(False, err)
    stop = []
    signal.signal(signal.SIGTERM, lambda *a: stop.append(1)); signal.signal(signal.SIGINT, lambda *a: stop.append(1))
    if kind == 'idemu': path = getattr(args, 'url', None) or idemu_core.default_url(); client = idemu_core.Client(tap=raw_most)
    else: path = args.socket or livi_core.socket_path(); client = livi_core.Client()
    end = time.time() + args.for_s if args.for_s else None
    cur = {}; reported_missing = set(); last_ev = {}; pending = {}; state = None; next_try = 0.0; last_nav = None
    if args.guidance: ev.emit('guidance', state='waiting', text='waiting for the cluster to answer the guidance session (ric_create)')
    if args.video:
        sink = display_sink.DisplaySink(args.video_ports[0], args.video_ports[1]); feed = pip_picture.VideoFeed(args.video_ports[2])
        ev.emit('video', state='waiting', text='waiting for the cluster to offer the display sink (B009)')
    prev_front = None; fwd_ok = False; fwd_next = 0.0
    if args.video_source == 'aa-cluster':
        tap = aa_tap.AaTap(args.aa_tap); decoder = aa_tap.ClusterDecoder(ffmpeg, *pip_picture.SIZES[0])
        ev.emit('video', state='waiting', text="the picture will be LIVI's Android Auto cluster map (video tap on 127.0.0.1:%d)" % args.aa_tap)

    def livi(st, text='', **kw):
        nonlocal state
        if st != state: state = st; ev.emit(kind, state=st, text=text, **kw)

    def signal_event(name, value, source, clamped, now, force=False):
        pending[name] = dict(name=name, value=value, source=source, clamped=clamped)
        if force or now - last_ev.get(name, 0) >= EVENT_GAP_S: flush(name, now)

    def flush(name, now):
        ev.emit('signal', **pending.pop(name)); last_ev[name] = now

    def update(now):
        nonlocal last_nav
        tel = client.state.get('telemetry') if isinstance(client.state.get('telemetry'), dict) else {}
        want, missing = ({}, []) if raw_can else signals_from_telemetry(tel, controls)
        for name in missing:
            if name not in reported_missing:
                reported_missing.add(name)
                ev.emit('signal', name=name, unavailable=controls.get('not_available', {}).get(name, 'no signal %r in the controls file' % name))
        for name in PROVIDED:
            if name in want:
                value, source, clamped = want[name]
                if cur.get(name) != value:
                    err = cyc.set(name, [str(value)])
                    if err: ev.log('%s: %s' % (name, err)); continue
                    cur[name] = value; signal_event(name, value, source, clamped, now)
            elif name in cur:
                del cur[name]; cyc.clear(name); signal_event(name, None, None, False, now, force=True)
        ign = tel.get('ignition')
        if getattr(args, 'follow_ignition', False) and ign in ('on', 'off') and cur.get('ignition') != ign:
            err = cyc.set('ignition', [ign])
            if err: ev.log('ignition: %s' % err)
            else: cur['ignition'] = ign; signal_event('ignition', ign, 'terminal_state', False, now, force=True)
        nav = nav_summary(client.state.get('navigation'))
        if nav != last_nav:
            if nav or last_nav is not None: pending['navigation'] = nav
            last_nav = nav

    def drop_all(now):
        for name in list(cur): del cur[name]; cyc.clear(name); signal_event(name, None, None, False, now, force=True)

    def guidance_events(events):
        for st, text in events:
            if st == 'log': ev.log(text)
            else: ev.emit('guidance', state=st, text=text)

    while not stop:
        now = time.time()
        if end and now >= end: break
        if client.sock is None and now >= next_try:
            try:
                client.connect(path); livi('waiting', 'connected to %s, waiting for the state' % path)
            except OSError as e:
                next_try = now + RETRY_S; livi('waiting', '%s is not reachable at %s (%s)' % (label, path, e.strerror or e))
        if raw_can and rawcan is None and client.sock is not None and now >= can_next:
            try:
                rawcan = idemu_core.CanTcp(getattr(args, 'can_tcp', None) or idemu_core.can_tcp_port(path))
                ev.emit('raw', bus='can', state='connected', text="IDEmu's CAN bus: its frames go to the cluster as they are, the cluster's frames to the bus")
            except (OSError, TypeError, ValueError) as e:
                can_next = now + RETRY_S
                if now - last_ev.get('rawcan-log', 0) > 10: last_ev['rawcan-log'] = now; ev.log("IDEmu's CAN bus is not reachable yet (%s)" % (e,))
        if most_q and now >= most_next and (net is None or net.state == 'session'):
            mm = most_q.pop(0); data = bytes.fromhex(mm['data']); most_next = now + most_gap
            msk.sendto(struct.pack('>HBBHBH', mm['src'] & 0xFFFF, mm['fblock'], mm['inst'], mm['func'], mm['op'], len(data)) + data, ('127.0.0.1', most_port))
            if not raw['most_to']: ev.emit('raw', bus='most', state='sending', text="the head unit's MOST messages to the cluster go to its MOST port as they are, one every %d ms" % (most_gap * 1000))
            raw['most_to'] += 1
        if net:
            out, evs = net.step(now)
            for msg in out:
                try: msk.sendto(net.pack(msg), ('127.0.0.1', most_port))
                except OSError: pass
            for st, text in evs: ev.emit('most', state=st, text=text)
        if ric: ric.tick(now)
        if sink: sink.tick(now)
        nxt = cyc.tick(now)
        gs = gate.sockets() if gate else []
        ks = sink.sockets() if sink else []
        if tap and tap.tick(now): ev.emit('video', state='tap', text="connected to LIVI's video tap")
        ts_ = tap.sockets() if tap else []
        socks = ([rawcan.sock] if rawcan else []) + ([sk] if raw_can else []) + ([msk] if msk else []) + ([client.sock] if client.sock is not None else []) + gs + (ric.sockets() if ric else []) + ks + ts_ + ([sender] if sender else [])
        wait = max(0.0, min(0.05, (nxt - now) if nxt else 0.05))
        if most_q: wait = min(wait, 0.02)
        readable = select.select(socks, [], [], wait)[0] if socks else (time.sleep(max(0.001, wait)) or [])
        for r in readable:
            if rawcan is not None and r is rawcan.sock:
                fr = rawcan.read()
                if fr is None:
                    rawcan.close(); rawcan = None; can_next = time.time() + RETRY_S; ev.emit('raw', bus='can', state='gone', text="the connection to IDEmu's CAN bus ended")
                for ident, ext, data in fr or []:
                    send_raw(ident, ext, data); raw['can_to'] += 1; raw['ids_to'].add((ident, ext))
            elif raw_can and r is sk:
                try: d = sk.recv(64)
                except (BlockingIOError, OSError): d = b''
                if len(d) >= 8 and rawcan is not None:                          # a frame the unit sends: onto IDEmu's bus
                    ident, n = struct.unpack_from('<IB', d, 0)
                    if rawcan.send(ident & 0x1FFFFFFF, bool(ident & 0x80000000), d[8:8 + min(n, 8)]): raw['can_from'] += 1; raw['ids_from'].add((ident & 0x1FFFFFFF, bool(ident & 0x80000000)))
            elif msk is not None and r is msk:
                try: d = msk.recv(65535)
                except (BlockingIOError, OSError): d = b''
                if d: raw['most_from'] += 1                                      # what the cluster sends: the network's questions (answered below) and the terminal's answers (IDEmu's own terminal answers the head unit)
                m_ = unpack_most(d) if net and d else None
                if m_ is not None:
                    out, evs = net.on_message(m_, time.time())
                    for msg in out:
                        try: msk.sendto(net.pack(msg), ('127.0.0.1', most_port))
                        except OSError: pass
                    for st, text in evs: ev.emit('most', state=st, text=text)
            elif client.sock is not None and r is client.sock:
                got = client.read()
                if got is None:
                    client.close(); livi('gone', 'the connection to %s ended' % label); drop_all(time.time()); next_try = time.time() + RETRY_S; fwd_ok = False
                else:
                    events, changed = got
                    for kind_, v in events:
                        if kind_ == 'welcome':
                            fwd_ok = False                                             # a new environment of IDEmu does not have the setting
                            livi('connected', '%s %s' % (label, v), version=v)
                            if tap:                                                    # the phone sends its cluster map only while LIVI shows it
                                if prev_front is None: prev_front = (client.state.get('front') or {}).get('cluster') or 'livi'
                                client.show('cluster', 'cluster')
                        elif kind_ == 'refused': client.close(); livi('gone', '%s refused the connection: %s' % (label, v)); next_try = time.time() + RETRY_S
                    if raw_most and 'most' in changed:
                        most_q += client.take_most()
                    if changed & {'telemetry', 'navigation', ''}: update(time.time())
            elif r in gs: gate.on_readable(r)
            elif ric and r is ric.sock:
                if ric.on_readable() == 'open':
                    ev.emit('guidance', state='session', text='guidance session open (handle 0xC8)')
                    if not forward: sender = guidance.Sender(args.sender_path, gate.port, args.left_hand_traffic)
            elif r in ts_:
                for ch, _, data in tap.on_readable():
                    if ch == aa_tap.CLUSTER_CHANNEL: decoder.feed(data)
            elif r in ks:
                for e in sink.on_readable(r, time.time()):
                    if e[0] == 'subscribed': ev.emit('video', state='subscribed', text='subscribed to the display sink')
                    elif e[0] == 'request':
                        feed.request(e[1], e[2], e[3]); ev.emit('video', state='requested', text='the cluster asks for a picture', selection=e[1], width=e[2], height=e[3])
                        if decoder: decoder.set_size(*feed.size)
                    elif e[0] == 'lost': ev.emit('video', state='waiting', text=e[1])
            elif sender is not None and r is sender: guidance_events(sender.on_readable(time.time()))
        if forward and ric.state == 'open' and not fwd_ok and client.sock is not None and now >= fwd_next:
            if idemu_core.set_upstream(path, gate.port):
                fwd_ok = True; ev.emit('guidance', state='forwarding', text="IDEmu's virtual cluster hands the head unit's frames to port %d, the gate to the cluster" % gate.port)
            else: fwd_next = now + RETRY_S
        if sender is not None:
            nav = client.state.get('navigation') if client.sock is not None else None
            guidance_events(sender.update(nav, time.time()))
            if feed is not None and decoder is None and feed.update(sender.man, time.time()) and feed.frames == 1:
                ev.emit('video', state='sending', text='first picture sent', selection=feed.plane)
            if sender.proc.poll() is not None and not sender.failed:
                sender.failed = True; guidance_events([('failed', 'the guidance writer ended (exit code %s)' % sender.proc.returncode)])
        if decoder is not None and feed.requested:
            pic = decoder.take()
            if pic is not None and feed.send_picture(pic, decoder.w, decoder.h, time.time()) and feed.frames == 1:
                ev.emit('video', state='sending', text="first picture of LIVI's cluster map sent", selection=feed.plane)
        t = time.time()
        for name in list(pending):                                 # values that came faster than the event rate
            if name == 'navigation':
                if t - last_ev.get(name, 0) >= EVENT_GAP_S: ev.emit('navigation', **pending.pop(name)); last_ev[name] = t
            elif t - last_ev.get(name, 0) >= EVENT_GAP_S: flush(name, t)
    if fwd_ok: idemu_core.set_upstream(path, None)                                              # IDEmu's virtual cluster answers by itself again
    if tap and client.sock is not None and prev_front: client.show('cluster', prev_front)        # LIVI's cluster screen as it was
    if tap: tap.close()
    if decoder: decoder.close()
    client.close()
    extra = {}
    if sender is not None: sender.close()
    if sink: sink.close(); extra['video'] = dict(state=sink.state, requested=feed.requested, frames=feed.frames)
    if gate: extra['guidance'] = dict(session=ric.state, forwarded=gate.forwarded, answered=gate.answered); gate.close()
    if raw_can or raw_most:
        extra['raw'] = dict(can_to_cluster=raw['can_to'], can_from_cluster=raw['can_from'], most_to_cluster=raw['most_to'], most_from_cluster=raw['most_from'], network=net.state if net else None,
                            can_ids_to_cluster=sorted(('%08X' if x else '%X') % i for i, x in raw['ids_to']), can_ids_from_cluster=sorted(('%08X' if x else '%X') % i for i, x in raw['ids_from']))
    if rawcan: rawcan.close()
    ev.emit('bridge', family=fam, kind=kind, sent=dict(cyc.count), **extra)
    return ev.done(True)
