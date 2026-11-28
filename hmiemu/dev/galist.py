#!/usr/bin/env python3
"""List what the BMW 6WB graphics unit gave its graphics accelerator (mipsrun.py --ga-log).

usage: galist.py <ga.bin> [--stats] [--from <list>] [--count <n>]
A list is 8-byte entries, value first: u32 value, u16 register, u16 operation.  Operation 0101 = set register; the others act
(names from the unit's own driver routines):
  1100 OverwriteCLUT  1101 BlendCLUT  1102/1104 OverwriteRGB  1103/1107 BlendRGB  1106 OverwriteRLEI24  1105 BlendRLEI24
  1108 OverwriteRLEI8  110A OverwriteRLEI16  110B BlendRLEI16  110C OverwriteRLEI32  110D BlendRLEI32  110E OverwriteRLEI24A
  110F BlendRLEI24A  1110 OverwriteFillCLUT  1112/1114 OverwriteFillRGB  1113 BlendFillRGB  1117 BlendFillRGBA
  3100 RotateBlend  3101 Rotate  4100/4101 Transf (warp)  0102 SyncList  0103 SetUserInt  0104/0105 ConfigureGDC0/1  01FF CloseList
registers: 1,2 clip window  3 destination format  4 destination address  5 destination stride  6 width  7 height  8 source format
  9 source address  A source stride  D source alpha  E source transparency  F destination alpha  10 destination transparency
  11 fill colour (32 bit)  12 fill colour (16 bit)  13 fill index  14 fading  15 blend set-up
"""
import struct, sys, collections
OPS = {0x1100: 'OverwriteCLUT', 0x1101: 'BlendCLUT', 0x1102: 'OverwriteRGB', 0x1104: 'OverwriteRGB', 0x1103: 'BlendRGB', 0x1107: 'BlendRGB',
       0x1106: 'OverwriteRLEI24', 0x1105: 'BlendRLEI24', 0x1108: 'OverwriteRLEI8', 0x110A: 'OverwriteRLEI16', 0x110B: 'BlendRLEI16',
       0x110C: 'OverwriteRLEI32', 0x110D: 'BlendRLEI32', 0x110E: 'OverwriteRLEI24A', 0x110F: 'BlendRLEI24A', 0x1110: 'OverwriteFillCLUT',
       0x1112: 'OverwriteFillRGB', 0x1114: 'OverwriteFillRGB', 0x1113: 'BlendFillRGB', 0x1117: 'BlendFillRGBA', 0x3100: 'RotateBlend',
       0x3101: 'Rotate', 0x4100: 'Transf', 0x4101: 'Transf', 0x0102: 'SyncList', 0x0103: 'SetUserInt', 0x0104: 'ConfigureGDC0',
       0x0105: 'ConfigureGDC1', 0x01FF: 'CloseList'}
def lists(path):
    d = open(path, 'rb').read(); o = 0
    while o < len(d):
        n, ad, ln = struct.unpack_from('<3I', d, o); yield n, ad, d[o + 12:o + 12 + ln]; o += 12 + ln
def acts(m):
    """the acting entries of one list: (operation, value, registers as they stand, registers set since the last one)"""
    cur = {}; new = {}
    for o in range(0, len(m) - 7, 8):
        val, reg, op = struct.unpack_from('<IHH', m, o)
        if op == 0x0101: cur[reg] = val; new[reg] = val
        else:
            yield op, val, dict(cur), new; new = {}
            if op == 0x01FF: return
def main():
    a = sys.argv[1:]; first = int(a[a.index('--from') + 1]) if '--from' in a else 0; count = int(a[a.index('--count') + 1]) if '--count' in a else 1 << 30
    st = collections.Counter(); vals = collections.defaultdict(collections.Counter)
    for k, (n, ad, m) in enumerate(lists(a[0])):
        for op, val, cur, new in acts(m):
            st[(op, val)] += 1
            for r in (3, 8, 0xD, 0xE, 0xF, 0x10, 0x14, 0x15): 
                if r in new: vals[(op, r)][new[r]] += 1
            if '--stats' not in a and first <= k < first + count:
                print('%4d %9d %04X %-17s %-8X %s' % (k, n, op, OPS.get(op, '?'), val, ' '.join('%X=%X' % x for x in sorted(new.items()))))
    if '--stats' in a:
        for (op, val), c in sorted(st.items()): print('%04X %-17s value %-8X x%d' % (op, OPS.get(op, '?'), val, c))
        for (op, r), c in sorted(vals.items()): print('%04X register %X: %s' % (op, r, ' '.join('%X x%d' % x for x in c.most_common(8))))
main()
