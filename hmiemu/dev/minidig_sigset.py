#!/usr/bin/env python3
"""minidig_sigset.py [--port N] [--wait S] <id>=<hex bytes> ...: sets signals of the MINI digital cluster's HMI by hand (developers).

The graphics unit's HMI keeps its inputs as numbered signals (value buffers at the pointer table 0x00605AF8, sizes at 0x00606B24); the application sets one with
the function 0x0014579A (r0 = pointer to the new value, r1 = signal number), which posts the change to the HMI's subscribers and to its state machines (the events
registered by the table at 0x00142C00..0x00143E80: for example signal 0xF4 = HUD status, 0 off, 1 start-up, 2 ready, 3 display on; 0x39B = HUD enabled; 0x1FF = HUD
selection on; 0x200 = HUD navigation selected). This tool stops the unit in the HMI wrapper's loop (the call at 0x0041E308, as minidig_signal.py), calls the setter for each
pair (one pass of the loop each) and lets the unit go on. Start the run with QEMU's debugger port: HMIEMU_DEV_GDB=<port> hmiemu run mini-digital (default port here 1337)."""
import argparse
import os
import struct
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'run'))
import qgdb  # noqa: E402

LOOP = 0x41E308                # in the wrapper's loop: bl 0x42342A
SETTER = 0x14579A              # SetSignal(value pointer, signal number)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('pair', nargs='+', help='<signal number hex>=<value bytes hex>')
    ap.add_argument('--port', type=int, default=1337); ap.add_argument('--wait', type=float, default=25.0)
    ap.add_argument('--log', nargs='+', metavar=('SECONDS', 'ADDR'), help='after the signals: log every hit of the code addresses (hex) for SECONDS (pc, r0..r3, lr; with 14579a the signal number is r1)')
    a = ap.parse_args()
    pairs = [(int(p.split('=')[0], 16), bytes.fromhex(p.split('=')[1])) for p in a.pair]
    g = qgdb.G(a.port)
    g.send('c'); time.sleep(a.wait); g.k.sendall(b'\x03'); g.recv(5)             # let the unit boot, then stop it
    g.cmd('Z1,%x,2' % LOOP); g.bps.add(LOOP)
    for sid, val in pairs:
        for _ in range(40):                                                      # until it is in the wrapper's loop in Thumb state (a slow start: it may take a while)
            r, hit = g.go(10)
            if not hit: continue
            v = g.regs()
            if v[15] & ~1 == LOOP and v[16] & 0x20: break
        else: raise SystemExit('the unit did not reach the wrapper loop (pc=%08x)' % g.regs()[15])
        buf = v[13] - 0x80
        g.cmd('M%x,%x:%s' % (buf, len(val), val.hex()))
        for n, x in ((0, buf), (1, sid), (14, LOOP | 1), (15, SETTER)):
            g.cmd('P%x=%s' % (n, struct.pack('<I', x).hex()))                    # r0, r1, lr (back into the loop), pc
        print('signal %x = %s' % (sid, val.hex()), flush=True)
    r, hit = g.go(10)                                                            # the last call returns to the loop
    g.cmd('z1,%x,2' % LOOP); g.bps.discard(LOOP)
    if a.log:
        secs = float(a.log[0]); addrs = [int(x, 16) for x in a.log[1:]]
        for ad in addrs: g.cmd('Z1,%x,2' % ad); g.bps.add(ad)
        t0 = time.time(); g.send('c')
        while time.time() - t0 < secs:
            r = g.recv(max(0.1, secs - (time.time() - t0)))
            if r is None: break
            v = g.regs(); pc = v[15] & ~1
            print('%6.2fs pc=%08x r0=%08x r1=%08x r2=%08x r3=%08x lr=%08x' % (time.time() - t0, pc, v[0], v[1], v[2], v[3], v[14]), flush=True)
            g.cmd('z1,%x,2' % pc); g.cmd('s'); g.cmd('Z1,%x,2' % pc); g.send('c')
        for ad in addrs: g.cmd('z1,%x,2' % ad)
    g.send('c'); print('done')


if __name__ == '__main__':
    main()
