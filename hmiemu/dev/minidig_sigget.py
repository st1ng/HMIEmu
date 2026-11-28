#!/usr/bin/env python3
"""minidig_sigget.py [--port N] [--wait S] <signal hex> [...]: prints the current values of HMI signals of the MINI digital cluster (developers).

The graphics unit's HMI keeps its inputs as numbered signals (value buffers at the pointer table 0x00605AF8, sizes at 0x00606B24; see minidig_sigset.py).
The unit is stopped in the HMI wrapper's loop (the call at 0x0041E308, as minidig_signal.py / minidig_call.py: only there the application's address space is the
one the debugger reads), each buffer is read and the unit goes on. Start the run with QEMU's debugger port: HMIEMU_DEV_GDB=<port> hmiemu run mini-digital (default port here 1337).
Several signals of the video path: 0x133 navigation PiP status, 0x137 welcome video control, 0x13A capture port on / off (the HMI's request to the application)."""
import argparse
import os
import struct
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'run'))
import qgdb  # noqa: E402

LOOP = 0x41E308
PTRS = 0x605AF8
SIZES = 0x606B24


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('sig', nargs='+', help='signal number (hex)')
    ap.add_argument('--port', type=int, default=1337); ap.add_argument('--wait', type=float, default=2.0)
    a = ap.parse_args()
    g = qgdb.G(a.port)
    g.send('c'); time.sleep(a.wait); g.k.sendall(b'\x03'); g.recv(5)
    g.cmd('Z1,%x,2' % LOOP); g.bps.add(LOOP)
    for _ in range(40):
        r, hit = g.go(10)
        if not hit: raise SystemExit('the unit did not reach the wrapper loop (pc=%08x)' % g.regs()[15])
        v = g.regs()
        if v[15] & ~1 == LOOP and v[16] & 0x20: break
    for s in a.sig:
        n = int(s, 16)
        p = struct.unpack('<I', g.mem(PTRS + 4 * n, 4))[0]; z = struct.unpack('<H', g.mem(SIZES + 2 * n, 2))[0]
        print('signal %03x: size %3d at %08x: %s' % (n, z, p, g.mem(p, z).hex(' ') if p and z else '-'))
    g.cmd('z1,%x,2' % LOOP); g.bps.discard(LOOP); g.send('c')


if __name__ == '__main__':
    main()
