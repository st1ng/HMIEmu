#!/usr/bin/env python3
"""g30high_signals.py [--port N] [--work DIR] [--for S] [--get ID ...] [--watch ID ...] [--set ID=HEX ...]: the HMI's signals of the G30 High (developers only).

The graphics unit must run with QEMU's debugger port: HMIEMU_DEV_GDB=<port> hmiemu run g30-high (default port here 1334). The HMI (docs/families/g30-high.md,
sections 7.5 and 8.4) keeps its inputs as numbered signals: the value buffer of signal N is the address in the pointer table at virtual 0x885F5C (4 bytes each), its
size in the table at 0x886CFC (2 bytes each); the HMI's virtual address = offset in the unit's RAM image (`full.bin`) minus 0x8FF0000. The buffers are fixed addresses,
so they read right whenever the processor runs the HMI's address space; the tool waits for that (the HMI's event pump breakpoint, as g30high_events.py).

  --get 1bf 1fd          print the values of these signals once, `--for` seconds after attaching, and let the unit go on
  --watch 1bf 214        stop at every write to these signals (a write watchpoint on the buffer) and print time, new value, pc, caller and the code addresses on the
                         stack; with `--for` the tool ends after that many seconds
  --set 1bf=01           write the bytes into the signal's buffer at the first stop (an experiment, not a way the unit takes input: the HMI's events come from its
                         signal writes, so this changes the value without the event; use the events tool's --inject to post the event too)

Stopping the unit changes the timing of the link (section 8.3 of the family document): attach late (after the first picture) and keep the watch short."""
import argparse
import os
import struct
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'run'))
import qgdb  # noqa: E402

VA_OFFSET = 0x8FF0000
PTRS, SIZES = 0x885F5C, 0x886CFC
PUMP = 0x356248


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--port', type=int, default=1334); ap.add_argument('--work', default=os.environ.get('HMIEMU_WORK') or '~/.hmiemu')
    ap.add_argument('--for', dest='secs', type=float, default=30); ap.add_argument('--after', type=float, default=0, help='seconds to wait before the watchpoints are set'); ap.add_argument('--all', action='store_true', help='also show writes that leave the values as they were'); ap.add_argument('--count', type=int, default=0, help='end after that many stops')
    ap.add_argument('--get', nargs='*', default=[]); ap.add_argument('--watch', nargs='*', default=[]); ap.add_argument('--set', nargs='*', default=[])
    a = ap.parse_args()
    image = open(os.path.join(os.path.expanduser(a.work), 'g30-high', 'full.bin'), 'rb').read()

    def buf(n):
        return (struct.unpack_from('<I', image, PTRS + 4 * n + VA_OFFSET)[0], struct.unpack_from('<H', image, SIZES + 2 * n + VA_OFFSET)[0])

    t0 = time.time()
    while True:
        try: g = qgdb.G(a.port); break
        except OSError:
            if time.time() - t0 > 40: raise SystemExit('no debugger port %d (start the run with HMIEMU_DEV_GDB=%d)' % (a.port, a.port))
            time.sleep(0.2)
    if a.get or a.set or a.after: g.send('c')                          # QEMU holds the guest while a client is connected and has not said `continue`

    def halt():                                                        # stop the guest and drop the stop replies that are still on the way
        g.stop()
        while g.recv(0.3) is not None: pass

    def in_hmi():                                                      # run until the processor is in the HMI's address space (its event pump)
        for _ in range(60):
            r, hit = g.go(5)
            if hit and g.regs()[15] & ~1 == PUMP: return True
        return False

    if a.get or a.set:
        time.sleep(a.secs); halt(); g.cmd('Z1,%x,4' % PUMP); g.bps.add(PUMP)
        if not in_hmi(): raise SystemExit('the processor did not reach the HMI')
        for s in a.set:
            n, v = s.split('='); p, z = buf(int(n, 16)); g.cmd('M%x,%x:%s' % (p, len(v) // 2, v)); print('set %s' % s)
        for s in a.get:
            n = int(s, 16); p, z = buf(n); print('signal %03x: size %3d at %08x: %s' % (n, z, p, g.mem(p, z).hex(' ') if p and z else '-'))
        g.cmd('z1,%x,4' % PUMP); g.bps.discard(PUMP); g.send('c')
        return
    watch = {}
    if a.after: time.sleep(a.after); halt()
    for s in a.watch:
        n = int(s, 16); p, z = buf(n); g.cmd('Z2,%x,%x' % (p, max(1, z))); watch[n] = (p, z)
    end = time.time() + a.secs; g.send('c'); last = {}
    while time.time() < end:
        r = g.recv(max(0.1, end - time.time()))
        if r is None: break
        v = g.regs(); t = time.time() - t0
        st = struct.unpack('<48I', g.mem(v[13], 192)); code = ['%x' % (w & ~1) for w in st if (w & 1) and 0x10000 <= w < 0x600000][:6]
        vals = ' '.join('%03x=%s' % (n, g.mem(p, z).hex()) for n, (p, z) in watch.items())
        if vals == last.get('v') and not a.all: g.send('c'); continue                  # a write of the same value (memory clearing, cyclic writes): not shown
        last['v'] = vals
        print('%7.2f pc=%x lr=%x %s stack=%s' % (t, v[15], v[14] & ~1, vals, ','.join(code)), flush=True)
        last['n'] = last.get('n', 0) + 1
        if a.count and last['n'] >= a.count: break
        g.send('c')
    g.stop()
    for p, z in watch.values(): g.cmd('z2,%x,%x' % (p, max(1, z)))
    g.send('c')


if __name__ == '__main__':
    main()
