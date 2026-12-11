#!/usr/bin/env python3
"""minidig_hud.py [--work DIR] [--port N] [--source HEX] [--gap S] [--settle S] [--for S] [--inst N] <step>...: plays a head unit towards the MINI digital
cluster's HUD terminal (developers).

The unit must be running (`hmiemu run mini-digital`, started AT ONCE before this tool: the unit asks the registry only while it starts). The tool is the MOST
network master (A00 configuration OK, the registry's answers for the FBlocks the controls name, 52/CFF) and then sends the steps as calls to FBlock 82, instance
--inst (default 0), operation StartResult... as hudterm.py writes them (hmiemu/ports/hudterm.py: bitmap:, raw:, size:, ...). Every message the unit sends is
listed (repeats of the same message are counted, not printed) with the call that was sent last. Extra step:
  scan:<first>-<last>[:<w>x<h>[:<x>,<y>[:<format>[:<picture>]]]]   one C05 bitmap call (a small test picture) for every handle first..last (hex), one gap apart: which handles the
                                           terminal takes (ProcessingAck 0xA = taken, ErrorAck 0xF code 0x41 = no such handle, 0x40 = duplicate)
  stat:<fb hex>.<inst hex>:<fkt hex>:<data hex>   a Status message from another FBlock (the navigation 52/0: stat:52.0:276:01 = guidance active)
  set:<fkt hex>:<data hex>   a property call, operation Set (setget: = SetGet), e.g. set:c01:783c = HUDSelection
Hand-written steps take a pause with wait:<ms>. The port: from <work>/mini-digital/run/ports.json (the run's announced ports) unless --port is given."""
import argparse
import json
import os
import select
import socket
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..'))
from hmiemu.ports import hudterm  # noqa: E402
from hmiemu.ports.endpoints import pack_most, unpack_most  # noqa: E402

OPS = {0: 'Set', 1: 'Get', 2: 'SetGet', 3: 'Increment', 4: 'Decrement', 5: 'GetInterface', 6: 'StartResult', 7: 'Abort', 8: 'StartResultAck', 9: 'AbortAck',
       0xA: 'ProcessingAck', 0xB: 'Processing', 0xC: 'Status', 0xD: 'ResultAck', 0xE: 'Interface', 0xF: 'ErrorAck'}


def steps_of(a, dialect='6wb'):
    """the argument steps as [(function, data)] or ('wait', ms)"""
    out = []
    for s in a:
        if s.startswith('scan:'):
            r = s[5:].split(':'); lo, _, hi = r[0].partition('-'); size = r[1] if len(r) > 1 else '8x8'; pos = r[2] if len(r) > 2 else '0,0'; fmt = r[3] if len(r) > 3 else '0x83'; pat = r[4] if len(r) > 4 else 'frame'
            for h in range(int(lo, 16), int(hi or lo, 16) + 1): out += hudterm.calls(['bitmap:0x%X:%s:%s:%s:%s' % (h, pos, size, pat, fmt)], dialect=dialect)
        elif s.startswith('wait:'): out.append(('wait', int(s[5:])))
        elif s.startswith('mark:'): out.append(('mark', s[5:]))                     # mark:<text>: printed with the time when reached (no pause)
        elif s.startswith('waitcff:'): out.append(('waitcff', int(s[8:])))          # waitcff:<ms>: hold the next steps until the unit's 52/0 CFF request has been answered (at most ms)
        elif s[:4] in ('set:', 'get:'):                                              # set:<fkt hex>:<data hex>: a property call (operation Set 0, or SetGet 2 for setget:), e.g. set:c01:783c
            out.append((int(s.split(':')[1], 16), bytes.fromhex((s.split(':') + [''])[2]), 0))
        elif s.startswith('stat:'):                                                   # stat:<fblock hex>.<instance hex>:<fkt hex>:<data hex>: a Status message of another FBlock (the head unit's navigation 52/0 ...), as the cluster subscribed to it
            _, fi, f, *h = s.split(':'); out.append((int(f, 16), bytes.fromhex(h[0] if h else ''), 0xC, int(fi.split('.')[0], 16), int(fi.split('.')[1], 16)))
        elif s.startswith('setget:'): out.append((int(s.split(':')[1], 16), bytes.fromhex((s.split(':') + [''])[2]), 2))
        else: out += hudterm.calls([s], dialect=dialect)
    return [c if len(c) >= 3 or c[0] in ('wait', 'mark', 'waitcff') else (c[0], c[1], 6) for c in out]


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('step', nargs='+'); ap.add_argument('--work', default=os.environ.get('HMIEMU_WORK') or os.path.expanduser('~/.hmiemu'))
    ap.add_argument('--port', type=int); ap.add_argument('--source', default='100'); ap.add_argument('--gap', type=float, default=1.0)
    ap.add_argument('--settle', type=float, default=6.0, help='seconds after the unit first asks the registry before the first call')
    ap.add_argument('--for', dest='for_s', type=float, default=120.0); ap.add_argument('--inst', type=int, default=0)
    ap.add_argument('--dialect', default='6wb', help='hudterm dialect: 6wb or f54 (CreateInstance / bar / polygon layouts)'); ap.add_argument('--registry', default='52.0,5.0,cd.1,d1.2'); ap.add_argument('--tail', type=float, default=8.0, help='seconds to go on listening after the last call')
    a = ap.parse_args()
    port = a.port
    if not port:
        pf = os.path.join(a.work, 'mini-digital', 'run', 'ports.json')
        if not os.path.exists(pf): raise SystemExit('no %s: start `hmiemu run mini-digital` first (or give --port)' % pf)
        port = json.load(open(pf))['most']['port']
    src = int(a.source, 16); reg = {tuple(int(x, 16) for x in e.split('.')) for e in a.registry.split(',')}
    calls = steps_of(a.step, a.dialect)
    sk = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); sk.bind(('127.0.0.1', 0)); sk.setblocking(False); dest = ('127.0.0.1', port)
    t0 = time.time(); asked = None; next_cfg = 0.0; next_call = None; last = '-'; seen = {}; sent = 0; cff = None; hold = None
    print('MOST port %d, %d calls' % (port, sum(1 for c in calls if c[0] not in ('wait', 'mark', 'waitcff'))), flush=True)
    while time.time() - t0 < a.for_s:
        now = time.time()
        if asked is None and now >= next_cfg: sk.sendto(pack_most(src, 2, 0, 0xA00, 0xC, b'\x01'), dest); next_cfg = now + 2.0
        if asked is not None and next_call is None: next_call = asked + a.settle
        if hold is not None and (cff is not None or now >= hold):
            print('%7.2fs === %s' % (now - t0, 'CFF answered, going on' if cff is not None else 'no CFF request; going on'), flush=True); hold = None
        if next_call is not None and calls and now >= next_call and hold is None:
            f, d, *o = calls.pop(0)
            if f == 'wait': next_call = now + d / 1000.0
            elif f == 'mark': print('%7.2fs === %s' % (now - t0, d), flush=True)
            elif f == 'waitcff': hold = now + d / 1000.0
            else:
                op = o[0]; fb, ins = (o[1], o[2]) if len(o) > 2 else (0x82, a.inst); sk.sendto(pack_most(src, fb, ins, f, op, d), dest); sent += 1; next_call = now + a.gap
                last = 'C%03X' % f if f >= 0xC00 else '%03X' % f; last += ' ' + d[:6].hex()
                print('%7.2fs >>> %02X/%d %s %s' % (now - t0, fb, ins, OPS[op], last + (' ...' if len(d) > 6 else '')), flush=True)
        if not calls and next_call is not None and now > next_call + a.tail: break
        if not select.select([sk], [], [], 0.02)[0]: continue
        while True:
            try: b, _ = sk.recvfrom(4096)
            except (BlockingIOError, OSError): break
            m = unpack_most(b)
            if m is None: continue
            dev, fb, inst, fkt, op, data = m
            if fb == 2 and fkt == 0xA01 and op == 1 and len(data) >= 2:
                if asked is None: asked = now; print('%7.2fs the unit asks the registry' % (now - t0), flush=True)
                if (data[0], data[1]) in reg: sk.sendto(pack_most(src, 2, 0, 0xA01, 0xC, bytes([src >> 8, src & 255, data[0], data[1]])), dest)
                continue
            if fb == 0x52 and fkt == 0xCFF and op == 2:                                      # the unit asks the navigation for its picture format (HUD navigation = a picture): answered 00
                print('%7.2fs <<< %04X 52/%d CFF %s %s   (answered 00)' % (now - t0, dev, inst, OPS.get(op, op), bytes(data).hex()), flush=True)
                sk.sendto(pack_most(src, 0x52, inst, 0xCFF, 0xC, b'\x00'), dest); cff = cff or now; continue
            if dev == src and fb in (0x82,) and op in (6,): continue                    # our own call coming back
            key = (dev, fb, inst, fkt, op, bytes(data))
            seen[key] = seen.get(key, 0) + 1
            if seen[key] == 1: print('%7.2fs <<< %04X %02X/%d %03X %s %s   (after %s)' % (now - t0, dev, fb, inst, fkt, OPS.get(op, op), bytes(data).hex(), last), flush=True)
    print('sent %d calls; %d different messages from the unit, %d in all' % (sent, len(seen), sum(seen.values())))


if __name__ == '__main__':
    main()
