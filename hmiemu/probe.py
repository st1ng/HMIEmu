"""The 'probe' command: an outside sender, like a test bench, that talks to a running instance only through its announced ports.

    probe <family> ignition on|off
    probe <family> speed <km/h>
    probe <family> rpm <n>
    probe <family> gear <P|R|N|D|...>
    probe <family> can <hex id> <hex data> [--period MS]
    probe <family> guidance
options: --for SECONDS (default: until SIGTERM / Ctrl-C; a single 'can' frame without --period is sent once), --port N (the CAN port, for guidance the MOST port;
default: from the ports the run announced, <work>/<family>/run/ports.json), --json (one line per message sent, and a summary).

The signals and their encodings come from hmiemu/families/<family>/controls.json (docs/CONTROLS.md). Cyclic messages are repeated at
their cycle time with their alive counter and checksum."""
import json
import os
import signal
import socket
import struct
import sys
import time

from hmiemu.run.events import Events

FAM_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'families')


def load_controls(family):
    p = os.path.join(FAM_DIR, family.replace('-', '_'), 'controls.json')
    if not os.path.exists(p): return None
    return json.load(open(p))


# ---- encoding (docs/CONTROLS.md)

def crc8_table(poly):
    t = []
    for i in range(256):
        c = i
        for _ in range(8): c = ((c << 1) ^ poly) & 0xFF if c & 0x80 else (c << 1) & 0xFF
        t.append(c)
    return t


def put_bits(b, start, length, value, order):
    if order == 'little':
        for k in range(length):
            bit = start + k
            if value >> k & 1: b[bit // 8] |= 1 << (bit % 8)
            else: b[bit // 8] &= ~(1 << (bit % 8)) & 0xFF
    else:                                       # big: byte aligned, most significant byte first
        n = length // 8; o = start // 8
        b[o:o + n] = value.to_bytes(n, 'big')


def encode_field(b, f, value):
    if f.get('kind') == 'ascii':
        t = str(value).encode('ascii')[:f['length'] // 8].ljust(f['length'] // 8, b' ')
        put_bits(b, f['start_bit'], f['length'], int.from_bytes(t, 'big'), 'big'); return
    raw = int(round((float(value) - f.get('offset', 0)) / f.get('factor', 1)))
    raw = max(0, min(raw, (1 << f['length']) - 1))
    put_bits(b, f['start_bit'], f['length'], raw, f.get('byte_order', 'little'))


class Message:
    def __init__(self, controls, m, values):
        self.m = m; self.n = 0; self.cs = None
        self.b = bytearray.fromhex(m.get('init', '00' * m['length'])).ljust(m['length'], b'\0')
        fields = {f['name']: f for f in m.get('fields', [])}
        for f in m.get('fields', []):
            if 'default' in f and f['name'] not in values: encode_field(self.b, f, f['default'])
        for k, v in values.items():
            if k not in fields: raise SystemExit('message %s has no field %s' % (m['name'], k))
            encode_field(self.b, fields[k], v)
        if m.get('checksum'):
            c = controls['checksums'][m['checksum']['algorithm']]
            self.cs = (crc8_table(int(c['polynomial'], 16)), int(m['checksum']['data_id'], 16), m['checksum']['byte'])

    def next(self):
        b = bytearray(self.b); c = self.m.get('counter')
        if c:
            span = c['max'] - c['min'] + 1; put_bits(b, c['start_bit'], c['length'], c['min'] + self.n % span, 'little')
        self.n += 1
        if self.cs:
            t, did, at = self.cs; r = 0
            for x in bytes([did & 0xFF, did >> 8]) + bytes(b[at + 1:]): r = t[r ^ x]
            b[at] = r
        return bytes(b)


def plan(controls, what, rest):
    """the messages to send: [(message dict, field values)]"""
    msgs = {m['name']: m for m in controls.get('messages', [])}
    sigs = {s['name']: s for s in controls.get('signals', [])}
    if what not in sigs:
        why = controls.get('not_available', {}).get(what, 'no signal %r' % what)
        return None, 'not available for this family: %s' % why
    s = sigs[what]
    if s['kind'] == 'enum':
        if not rest or rest[0] not in s['states']: return None, '%s takes one of %s' % (what, ', '.join(s['states']))
        out = [(msgs[x['message']], dict(x.get('fields', {}))) for x in s['states'][rest[0]]['send']]
        return out, None
    if not rest: return None, '%s needs a value' % what
    v = float(rest[0])
    if not (s.get('min', v) <= v <= s.get('max', v)): return None, '%s: %g is outside %g..%g' % (what, v, s['min'], s['max'])
    vals = dict(s.get('with', {})); vals[s['field']] = v
    return [(msgs[s['message']], vals)], None


def announced(args, fam):
    """(ports, None) or (None, error text): what the running instance announced (<work>/<family>/run/ports.json), if its run is alive"""
    pf = os.path.join(args.work, fam, 'run', 'ports.json')
    if not os.path.exists(pf): return None, 'no running instance of %s found (%s missing); give --port' % (fam, pf)
    p = json.load(open(pf))
    try: os.kill(p.get('pid', 0), 0)
    except (OSError, TypeError): return None, 'the run that announced %s is not running' % pf
    return p, None


def can_port(args, fam):
    """(port, None) or (None, error text): the CAN port of the running instance, from --port or from the ports it announced"""
    if args.port: return args.port, None
    p, err = announced(args, fam)
    if err: return None, err
    if not p.get('can'): return None, '%s announces no CAN port' % fam
    return p['can'][0]['port'], None


def guidance(args, ev, fam, controls):
    """route guidance as a head unit would send it, over the transport the family's controls name (hmiemu/most_guidance.py for MOST)"""
    g = controls.get('guidance')
    if not g:
        why = controls.get('not_available', {}).get('guidance', 'this family has no guidance section in its controls')
        return ev.done(False, 'guidance: not available for this family: %s' % why)
    leg = (args.street, args.direction, args.distance) if (args.street or args.direction or args.distance) else None
    if g.get('transport') == 'someip':
        from hmiemu import someip_guidance
        stop = []
        signal.signal(signal.SIGTERM, lambda *a: stop.append(1)); signal.signal(signal.SIGINT, lambda *a: stop.append(1))
        err = someip_guidance.run(ev, args, fam, stop, time.time() + args.for_s if args.for_s else None, leg)
        return ev.done(False, 'guidance: ' + err) if err else ev.done(True)
    if g.get('transport') != 'most': return ev.done(False, 'guidance: transport %r is not supported by probe' % g.get('transport'))
    if args.port: port = args.port
    else:
        p, err = announced(args, fam)
        if err: return ev.done(False, err)
        if not p.get('most'): return ev.done(False, '%s announces no MOST port' % fam)
        port = p['most']['port']
    from hmiemu import most_guidance
    sk = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); sk.bind(('127.0.0.1', 0)); sk.setblocking(False)
    link = None
    if g.get('link_on') or g.get('link_off'):
        cport, err = can_port(args, fam)
        if err: return ev.done(False, err)
        def link(m):
            ident, _, data = m.partition(':'); i = int(ident, 16)
            sk.sendto(struct.pack('<IB3x8s', i | (0x80000000 if i > 0x7FF else 0), len(bytes.fromhex(data)), bytes.fromhex(data).ljust(8, b'\0')), ('127.0.0.1', cport))
    stop = []
    signal.signal(signal.SIGTERM, lambda *a: stop.append(1)); signal.signal(signal.SIGINT, lambda *a: stop.append(1))
    most_guidance.run(ev, controls, port, sk, stop, time.time() + args.for_s if args.for_s else None, leg, link, getattr(args, 'target', None))
    return ev.done(True)


def main(args):
    ev = Events(args.json); fam = args.family; what = args.what; rest = list(args.rest or [])
    controls = load_controls(fam)
    if controls is None: return ev.done(False, 'no controls for family %r' % fam)
    if what == 'guidance':
        if fam == 'bmw-f3x-6wa' and os.getenv('HMIEMU_DEV_6WA_MOST') == '1':
            from hmiemu.families.bmw_f3x_6wa.recipe import GUIDANCE
            controls['guidance'] = GUIDANCE
        return guidance(args, ev, fam, controls)
    if what == 'can':
        if len(rest) < 2: return ev.done(False, 'can <hex id> <hex data> [--period MS]')
        ident = int(rest[0], 16); data = bytes.fromhex(rest[1])
        m = dict(name='can_%X' % ident, bus=controls['buses'][0]['name'], id='%X' % ident, length=len(data), cycle_ms=args.period or 0, init=data.hex())
        jobs = [(m, {})]
    else:
        jobs, err = plan(controls, what, rest)
        if err: return ev.done(False, err)
    port, err = can_port(args, fam)
    if err: return ev.done(False, err)
    sk = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    stop = []
    signal.signal(signal.SIGTERM, lambda *a: stop.append(1)); signal.signal(signal.SIGINT, lambda *a: stop.append(1))
    enc = [Message(controls, m, v) for m, v in jobs]
    cyc = [(e, e.m.get('cycle_ms', 0) / 1000.0) for e in enc]
    for e, per in cyc:
        first = e.next(); e.n = 0
        ev.emit('sent', bus=e.m['bus'], id=e.m['id'].upper(), data=first.hex().upper(), period_ms=int(per * 1000), message=e.m['name'])
    if not jobs:
        return ev.done(True)
    end = time.time() + args.for_s if args.for_s else None
    due = [time.time()] * len(cyc); count = [0] * len(cyc)
    while not stop:
        now = time.time()
        if end and now >= end: break
        for i, (e, per) in enumerate(cyc):
            if due[i] is not None and now >= due[i]:
                d = e.next(); ident = int(e.m['id'], 16)
                sk.sendto(struct.pack('<IB3x8s', ident | (0x80000000 if ident > 0x7FF else 0), len(d), d.ljust(8, b'\0')), ('127.0.0.1', port))
                count[i] += 1
                due[i] = due[i] + per if per else None
                if per and due[i] < now - 1: due[i] = now + per
        if all(x is None for x in due): break
        nxt = [x for x in due if x is not None]
        time.sleep(max(0.001, min(min(nxt) - time.time(), 0.05)) if nxt else 0.01)
    ev.emit('probe', family=fam, what=what, args=rest, sent={e.m['name']: c for (e, _), c in zip(cyc, count)})
    return ev.done(True)
