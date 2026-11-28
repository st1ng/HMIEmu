#!/usr/bin/env python3
"""g30high_events.py [--port N] [--work DIR] [--for S] [--out FILE] [--inject NAME@S ...]: the events of the G30 High's HMI (developers only).

The graphics unit must run with QEMU's debugger port: HMIEMU_DEV_GDB=<port> hmiemu run g30-high (default port here 1334). The HMI (Candera state machines,
docs/families/g30-high.md section 8.4) keeps its events in a ring of 1000 16-bit numbers; its address space is the unit's RAM image (full.bin) at
virtual = file offset - 0x8FF0000. This tool stops the unit at the HMI's event post function (0x356426: r0 = event number, the caller is lr) and writes one line for each
post: time, number, name, caller and the code addresses on the stack. Event number = position in the HMI's name list (full.bin 0x99A5087 = virtual 0x9B5087; the two names
before it, SE_RESET and SE_NOACTION, are 0 and 1), checked by pairing the numbers with the names the HMI logs ("Event: <name>").

  --inject evWlc_On@25   at 25 s into the trace the event is posted by calling the HMI's own post function from the stopped unit (writing the number
                         into the ring by hand does not wake the event pump: the HMI stops handling events)
Lines "POP" show the events the pump takes after an injection.

Stopping the unit changes the timing of the link (section 8.3 of the family document): a long stop can end in the function processor's watchdog reset."""
import argparse
import os
import struct
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'run'))
import qgdb  # noqa: E402

VA_OFFSET = 0x8FF0000
NAME_LIST = 0x99A5087
POST, PUMP, TRAMPOLINE = 0x356426, 0x356248, 0x356420


def event_names(image):
    names = []; p = NAME_LIST
    while True:
        e = image.index(b'\0', p); s = image[p:e]
        if not s.startswith(b'ev'): return names
        names.append(s.decode()); p = e + 1


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--port', type=int, default=1334); ap.add_argument('--work', default=os.environ.get('HMIEMU_WORK') or '~/.hmiemu')
    ap.add_argument('--for', dest='secs', type=float, default=60); ap.add_argument('--out', default='-'); ap.add_argument('--inject', nargs='*', default=[])
    a = ap.parse_args()
    image = open(os.path.join(os.path.expanduser(a.work), 'g30-high', 'full.bin'), 'rb').read(); names = event_names(image)
    nm = lambda i: 'SE_RESET' if i == 0 else 'SE_NOACTION' if i == 1 else names[i - 2] if 0 <= i - 2 < len(names) else '?%d' % i
    inj = sorted((float(x.split('@')[1]), x.split('@')[0]) for x in a.inject)
    out = sys.stdout if a.out == '-' else open(a.out, 'w'); t0 = time.time()
    while True:
        try: g = qgdb.G(a.port); break
        except OSError:
            if time.time() - t0 > 40: raise SystemExit('no debugger port %d (start the run with HMIEMU_DEV_GDB=%d)' % (a.port, a.port))
            time.sleep(0.2)
    for x in (POST, PUMP): g.cmd('Z1,%x,4' % x); g.bps.add(x)
    after = 0
    while time.time() - t0 < a.secs:
        r, hit = g.go(max(0.1, a.secs - (time.time() - t0)))
        if not hit: break
        v = g.regs(); t = time.time() - t0
        if v[15] & ~1 == PUMP:
            if after > 0: out.write('%7.2f POP  %5d %s\n' % (t, v[1], nm(v[1]))); after -= 1
            continue
        while inj and t >= inj[0][0]:                       # a nested call of the post function: back to a trampoline with a breakpoint, then the registers are restored
            _, name = inj.pop(0); ev = int(name) if name.isdigit() else names.index(name) + 2; saved = list(v)
            g.cmd('Z1,%x,4' % TRAMPOLINE); g.bps.add(TRAMPOLINE)
            for reg, val in ((0, ev), (14, TRAMPOLINE | 1), (15, POST | 1)): g.cmd('P%x=%s' % (reg, struct.pack('<I', val).hex()))
            g.go(5); g.cmd('z1,%x,4' % TRAMPOLINE); g.bps.discard(TRAMPOLINE)
            for reg in (0, 1, 2, 3, 12, 14, 15, 16): g.cmd('P%x=%s' % (0x19 if reg == 16 else reg, struct.pack('<I', saved[reg]).hex()))
            out.write('%7.2f ---- injected %s (%d)\n' % (t, name, ev)); after = 6
        st = struct.unpack('<48I', g.mem(v[13], 192)); code = ['%x' % (w & ~1) for w in st if (w & 1) and 0x10000 <= w < 0x600000][:6]
        out.write('%7.2f post %5d %-40s lr=%x stack=%s\n' % (t, v[0] & 0xFFFF, nm(v[0] & 0xFFFF), v[14] & ~1, ','.join(code))); out.flush()
    for x in (POST, PUMP): g.cmd('z1,%x,4' % x)


if __name__ == '__main__':
    main()
