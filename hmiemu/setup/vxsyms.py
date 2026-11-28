#!/usr/bin/env python3
"""VxWorks symbol table out of a RAM-loaded image: vxsyms.py <image> <hex file offset of the code> <hex address it runs at> <out.json>

The standalone symbol table is an array of 16-byte records (name pointer, value, type << 16, 0). Writes {"<hex value>": "<name>"}.
For the BMW 6WB graphics unit: vxsyms.py 3e5b.bin 1500 80001000 syms.json  (17244 symbols)."""
import json, struct, sys
d = open(sys.argv[1], 'rb').read(); off = int(sys.argv[2], 16); base = int(sys.argv[3], 16); code = d[off:]
def s_at(a):
    o = a - base
    if 0 <= o < len(code):
        e = code.find(b'\0', o); s = code[o:e]
        if 2 <= len(s) < 120 and all(33 <= c < 127 for c in s): return s.decode()
syms = {}
for o in range(0, len(code) - 16, 4):
    nm, val, typ, z = struct.unpack_from('<4I', code, o)
    if base <= nm < base + len(code) and base <= val < base + 0x2000000 and typ & 0xFFFF == 0 and 0 < typ >> 16 < 0x20:
        n = s_at(nm)
        if n: syms.setdefault(val, n)
json.dump({'%08X' % k: v for k, v in sorted(syms.items())}, open(sys.argv[4], 'w'))
print(len(syms), 'symbols')
