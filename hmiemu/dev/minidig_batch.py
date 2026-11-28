#!/usr/bin/env python3
"""minidig_batch.py [--dialect f54|6wb] [--limit N] <hudterm step>...: prints the arguments for minidig_hud.py that play HUD terminal steps into the MINI digital cluster's HMI (developers).

This unit's MOST wrapper answers every drawing call of the HUD terminal (FBlock 82, instance 0) with the error 0x41, but its function 0x300 (Set) takes a *batch* of calls: records {FktID << 4 | OpType u16, length u16, data}
that the wrapper hands to the HMI's own terminal handlers (docs/families/mini-digital-guidance.md). The control channel of the board holds 64 bytes a message, so one Set carries at most 50 bytes of records (the port message header
takes the rest). This tool packs the calls of hudterm steps (see hmiemu/ports/hudterm.py: setup, create:<name>, show:<h>, text:<h>:<text>, poly:<h>:<x,y ...>, ...) as StartResult records (OpType 6) into as few Sets as fit, and prints
them as `set:300:<hex>` arguments:

    python3 hmiemu/dev/minidig_hud.py --work <work folder> --dialect f54 --gap 1.2 --settle 26 $(python3 hmiemu/dev/minidig_batch.py setup show:1,2,3,4,5,6 'poly:5:40,66 60,6 80,66 60,48') wait:60000

A call whose record is longer than the limit is left out (and listed on standard error)."""
import argparse
import os
import struct
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..'))
from hmiemu.ports import hudterm  # noqa: E402

LIMIT = 50                                      # data bytes of one Set: a 64 byte page minus the port message header (14)
OP_STARTRESULT = 6


def record(fkt, data, op=OP_STARTRESULT):
    return struct.pack('>HH', fkt << 4 | op, len(data)) + bytes(data)


def batches(steps, dialect='f54', limit=LIMIT):
    """([Set data, ...], [calls left out]) for the steps"""
    sets, cur, skipped = [], b'', []
    for c in hudterm.calls(steps, dialect=dialect):
        r = record(c[0], c[1])
        if len(r) > limit: skipped.append(c[0]); continue
        if len(cur) + len(r) > limit: sets.append(cur); cur = b''
        cur += r
    if cur: sets.append(cur)
    return sets, skipped


def records(data):
    """the records {fkt, op, data} of a Set's data (what the unit's batch parser reads)"""
    out, o = [], 0
    while o + 4 <= len(data):
        h, n = struct.unpack_from('>HH', data, o); out.append((h >> 4, h & 15, data[o + 4:o + 4 + n])); o += 4 + n
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('step', nargs='+'); ap.add_argument('--dialect', default='f54'); ap.add_argument('--limit', type=int, default=LIMIT)
    a = ap.parse_args()
    sets, skipped = batches(a.step, a.dialect, a.limit)
    if skipped: print('left out (record too long): %s' % ' '.join('%03X' % f for f in skipped), file=sys.stderr)
    print(' '.join('set:300:' + s.hex() for s in sets))


if __name__ == '__main__':
    main()
