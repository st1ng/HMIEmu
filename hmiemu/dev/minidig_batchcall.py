#!/usr/bin/env python3
"""minidig_batchcall.py [--port N] [--src HEX] [--check S] <batch>...: hands HUD terminal batches to the MINI digital cluster's MOST wrapper as a head unit's
long bundle would arrive, then checks that the unit still runs (developers only: it stops the unit with the debugger and calls a function by hand).

Why: a 0x300 Set on the control channel carries at most 50 data bytes (the board's MediaLB page), MOST segments (TelID 1/2/3) are not taken by the unit, and the
packet-channel transport of a real head unit (transmission type 4) is not reproduced (docs/families/mini-digital-guidance.md section 13). Both inlets end in the same batch
parser 0x0044E802(length, data, source); the packet path (0x0044D252) passes the message's data and source. This tool stops the unit in the wrapper's loop
(0x0041E308, where the wrapper's address space is the current one), writes the batch into one of the wrapper's long-message buffers (0x00B49B6C), calls the parser
with the source address, waits until it returns to the loop and puts every register back. The HMI then takes the records from its queue as from any Set.

A batch is either hex records ({FktID << 4 | OpType u16, length u16, data}, as minidig_batch.py packs them) or a picture of test polygons:
  poly:<buffer>:<x,y x,y ...>[|<x,y ...>]   RemoveAll, line width 0, fill colour 4, the filled polygons, SwitchVisibility to that buffer (5 or 6)
--check S: after each batch, wait S seconds and try to reach the wrapper's loop again (10 s): 'alive' or 'blocked'. Start the run with HMIEMU_DEV_GDB=<port>."""
import argparse
import os
import re
import struct
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'run'))
import qgdb  # noqa: E402

LOOP = 0x41E308
PARSER = 0x44E802
BUF = 0xB49B6C
_hex = re.compile(rb'^[0-9a-fA-Fx]+$')


def cmdx(g, p, ok, tries=6):
    """a command and the first reply that fits (a stopped unit can leave a stop reply or an 'OK' in the way)"""
    g.send(p)
    for _ in range(tries):
        r = g.recv(3)
        if r is None: g.send(p); continue
        if ok(r): return r
    raise RuntimeError('no proper reply to %s' % p)


def regs(g):
    r = cmdx(g, 'g', lambda r: len(r) >= 136 and bool(_hex.match(r)))
    v = [struct.unpack('<I', bytes.fromhex(r[i * 8:i * 8 + 8].decode().replace('x', '0')))[0] for i in range(16)]
    c = cmdx(g, 'p19', lambda r: (len(r) == 8 and bool(_hex.match(r))) or r.startswith(b'E'))
    return v + [struct.unpack('<I', bytes.fromhex(c.decode()))[0] if len(c) == 8 else 0]


def ok_cmd(g, p): return cmdx(g, p, lambda r: r == b'OK' or r.startswith(b'E'))


def go(g, secs):
    g.send('c'); r = g.recv(secs)
    while r is not None and r[:1] not in b'TS': r = g.recv(secs)
    if r is None: g.k.sendall(b'\x03'); g.recv(5); return False
    return True


def to_loop(g, secs=10):
    ok_cmd(g, 'Z1,%x,2' % LOOP)
    end = time.time() + secs
    while time.time() < end:
        if not go(g, max(0.5, end - time.time())): break
        v = regs(g)
        if v[15] & ~1 == LOOP: return v
    raise RuntimeError('the wrapper loop was not reached in %d s' % secs)


def connect(port):
    g = qgdb.G(port)
    while g.recv(0.3) is not None: pass
    return g


def leave(g):
    try: ok_cmd(g, 'z1,%x,2' % LOOP)
    except Exception: pass
    g.send('c'); time.sleep(0.2); g.k.close()


def call_parser(g, data, src):
    v = to_loop(g)
    if cmdx(g, 'M%x,%x:%s' % (BUF, len(data), data.hex()), lambda r: r == b'OK' or r.startswith(b'E')) != b'OK': raise RuntimeError('batch not written')
    for n, x in ((0, len(data)), (1, BUF), (2, src), (14, LOOP | 1), (15, PARSER)): ok_cmd(g, 'P%x=%s' % (n, struct.pack('<I', x).hex()))
    while True:                                                    # only the wrapper's task runs its loop: back there = the parser returned
        if not go(g, 20): raise RuntimeError('the parser did not return in 20 s')
        w = regs(g)
        if w[15] & ~1 == LOOP: break
    for n in range(16): ok_cmd(g, 'P%x=%s' % (n, struct.pack('<I', v[n]).hex()))
    ok_cmd(g, 'P19=%s' % struct.pack('<I', v[16]).hex())
    return w[0]


def rec(fkt, data): return struct.pack('>HH', fkt << 4 | 6, len(data)) + bytes(data)


def batch_of(arg):
    if not arg.startswith('poly:'): return bytes.fromhex(arg)
    _, buf, polys = arg.split(':', 2); buf = int(buf, 0)
    out = rec(0x220, struct.pack('>H', buf)) + rec(0x219, struct.pack('>HB', buf, 0)) + rec(0x21B, struct.pack('>HB', buf, 4))
    for k, pl in enumerate(polys.split('|')):
        pts = [tuple(int(v) for v in p.split(',')) for p in pl.split()]
        out += rec(0x21D, struct.pack('>HHBB', buf, k, 3, len(pts)) + b''.join(struct.pack('>HH', x, y) for x, y in pts))
    return out + rec(0x20E, struct.pack('>HH', 11 - buf, buf))


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('batch', nargs='+'); ap.add_argument('--port', type=int, default=1337); ap.add_argument('--src', default='100')
    ap.add_argument('--check', type=float, default=0.0)
    a = ap.parse_args()
    for b in a.batch:
        data = batch_of(b)
        if len(data) > 1000: raise SystemExit('a batch holds at most 1000 bytes (the parser\'s limit), this one %d' % len(data))
        g = connect(a.port)
        try: print('batch of %d bytes: parser returned %x' % (len(data), call_parser(g, data, int(a.src, 16))), flush=True)
        finally: leave(g)
        if a.check:
            time.sleep(a.check); g = connect(a.port)
            try: to_loop(g); print('alive: the wrapper loop runs', flush=True)
            except RuntimeError as e: print('blocked: %s' % e, flush=True); leave(g); return 1
            leave(g)
    return 0


if __name__ == '__main__':
    sys.exit(main())
