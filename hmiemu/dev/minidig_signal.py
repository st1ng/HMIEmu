#!/usr/bin/env python3
"""minidig_signal.py [--port N] [--wait S] [--trace ADDR ...] <id> <hex byte>: calls one of the MINI digital cluster's HMI-to-application signals by hand (developers).

The graphics unit's HMI wrapper (task Tsk_HmiWrpPrio2, 3 ms loop, 0x0041E182) gets its requests from the HMI as numbered signals and hands them to the application's
services. This tool stops the unit in the wrapper's loop (the call at 0x0041E308), calls the signal handler (0x0041F8BA: id 0x13A with a one byte payload = switch the
video capture port on (1) or off (0) -> 0x004071F8; id 0x13B = open the port with a list of u16 parameters -> 0x00407146, which the HMI sends at its start with the list 0001)
and lets the unit go on. Start the run with QEMU's debugger port: HMIEMU_DEV_GDB=<port> hmiemu run mini-digital (default port here 1337); more QEMU options: HMIEMU_DEV_QEMU_ARGS.
--trace lists addresses (hex) that are logged with r0..r2 and lr for 12 s after the call (a breakpoint each, stepped over).
Seen with `13a 01`: the capture task starts its port (state 0, port flag [0xB25758] stays 0, the service's own "running" byte 0xB256E6 = 1, four buffers handed to the pool),
but no IPU1 channel 0 / CSI register is written and no picture reaches the PiP texture (docs/families/mini-digital.md section 7.3)."""
import argparse
import os
import struct
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'run'))
import qgdb  # noqa: E402

LOOP = 0x41E308                # in the wrapper's loop: bl 0x42342A
HANDLER = 0x41F8BA             # the signal dispatcher: r0 = signal id, r1 = pointer to the payload


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('id'); ap.add_argument('byte')
    ap.add_argument('--port', type=int, default=1337); ap.add_argument('--wait', type=float, default=25.0)
    ap.add_argument('--trace', nargs='*', default=[])
    a = ap.parse_args()
    sid, byte = int(a.id, 16), int(a.byte, 16)
    g = qgdb.G(a.port)
    g.send('c'); time.sleep(a.wait); g.k.sendall(b'\x03'); g.recv(5)           # let the unit boot, then stop it
    g.cmd('Z1,%x,2' % LOOP); g.bps.add(LOOP)
    for _ in range(40):                                                          # until it is in the wrapper's loop in Thumb state
        r, hit = g.go(10)
        if not hit: raise SystemExit('the unit did not reach the wrapper loop (pc=%08x)' % g.regs()[15])
        v = g.regs()
        if v[15] & ~1 == LOOP and v[16] & 0x20: break
    buf = v[13] - 0x80                                                           # a byte below the stack pointer holds the payload (the handler reads it first)
    g.cmd('M%x,1:%02x' % (buf, byte))
    for n, val in ((0, sid), (1, buf), (14, LOOP | 1), (15, HANDLER)):
        g.cmd('P%x=%s' % (n, struct.pack('<I', val).hex()))                     # r0, r1, lr (back into the loop), pc
    g.cmd('z1,%x,2' % LOOP); g.bps.discard(LOOP)
    extra = [int(x, 16) for x in a.trace]
    for x in extra: g.cmd('Z1,%x,2' % x); g.bps.add(x)
    t0 = time.time(); g.send('c')
    while extra and time.time() - t0 < 12:
        r = g.recv(max(0.1, 12 - (time.time() - t0)))
        if r is None: break
        v = g.regs(); print('%5.2fs pc=%08x r0=%08x r1=%08x r2=%08x lr=%08x' % (time.time() - t0, v[15], v[0], v[1], v[2], v[14]), flush=True)
        pc = v[15] & ~1
        g.cmd('z1,%x,2' % pc); g.cmd('s'); g.cmd('Z1,%x,2' % pc); g.send('c')
    for x in extra: g.cmd('z1,%x,2' % x)
    g.send('c'); print('signal %x %02x called' % (sid, byte))


if __name__ == '__main__':
    main()
