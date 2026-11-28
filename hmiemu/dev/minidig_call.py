#!/usr/bin/env python3
"""minidig_call.py [--port N] [--wait S] [--thumb|--arm] <address hex> [<r0> [<r1> [<r2> [<r3>]]]] [--mem ADDR:LEN ...] [--poke ADDR:HEX ...]: calls a function of the MINI digital cluster's application by hand and prints r0 on return (developers).

The unit is stopped in the HMI wrapper's loop (the call at 0x0041E308, as minidig_signal.py), the registers are set (arguments in r0..r3 as hex numbers, lr = back into the loop), the function runs, and the unit stops again when it is back in the loop:
r0 / r1 are printed and the memory ranges asked for with --mem (hex address:length) are dumped. Start the run with QEMU's debugger port: HMIEMU_DEV_GDB=<port> hmiemu run mini-digital (default port here 1337).
Example (the VPU register read of the decoder layer, offset 0x160 = the busy flag): minidig_call.py 405c1e 160 --mem b2561c:4"""
import argparse
import os
import struct
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'run'))
import qgdb  # noqa: E402

LOOP = 0x41E308


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('addr'); ap.add_argument('args', nargs='*')
    ap.add_argument('--port', type=int, default=1337); ap.add_argument('--wait', type=float, default=25.0)
    ap.add_argument('--arm', action='store_true', help='the function is ARM code')
    ap.add_argument('--mem', action='append', default=[])
    ap.add_argument('--poke', action='append', default=[], help='ADDR:HEXBYTES written before the call (a buffer for an argument, e.g. a string)')
    a = ap.parse_args()
    fn = int(a.addr, 16); regs = list(a.args)
    g = qgdb.G(a.port)
    g.send('c'); time.sleep(a.wait); g.k.sendall(b'\x03'); g.recv(5)
    g.cmd('Z1,%x,2' % LOOP); g.bps.add(LOOP)
    for _ in range(40):
        r, hit = g.go(10)
        if not hit: raise SystemExit('the unit did not reach the wrapper loop (pc=%08x)' % g.regs()[15])
        v = g.regs()
        if v[15] & ~1 == LOOP and v[16] & 0x20: break
    sp = v[13]
    num = lambda x: sp - int(x[3:], 16) if x.startswith('sp-') else int(x, 16)           # 'sp-200' = an address 0x200 below the stack pointer (a scratch buffer)
    regs = [num(x) for x in regs]
    for pk in a.poke:
        ad, hx = pk.split(':'); g.cmd('M%x,%x:%s' % (num(ad), len(hx) // 2, hx))
    for n, x in list(enumerate(regs[:4])) + [(14, LOOP | 1), (15, fn & ~1)]:
        g.cmd('P%x=%s' % (n, struct.pack('<I', x).hex()))
    if a.arm:                                                              # not supported by the stub's PC write (it keeps the Thumb bit)
        raise SystemExit('--arm: call a Thumb function that calls it')
    r, hit = g.go(10)
    v = g.regs()
    print('back in the loop: pc=%08x r0=%08x r1=%08x' % (v[15], v[0], v[1]))
    for m in a.mem:
        ad, n = m.split(':'); d = g.mem(int(ad, 16), int(n, 16))
        print('%s: %s' % (ad, d.hex(' ')))
    g.cmd('z1,%x,2' % LOOP); g.bps.discard(LOOP); g.send('c')


if __name__ == '__main__':
    main()
