#!/usr/bin/env python3
"""integrity_image.py <unit.bin> <out.bin> [-l]: lays an INTEGRITY image of a BMW cluster's graphics unit (as unpacked from its
software unit, for example IC_MID-JCI 3318) out the way its boot loader leaves it in RAM, starting at the kernel's first address
(word at file offset 28h, or 2Ch where 28h holds a branch; physical = that - 30000000h). The unit holds the sections' contents one after another in the order of
the section lists (kernel's .secinfo, continued in the application part's own .secinfo): entries {next, name, address, size,
flags, 0}; flags bit 2 = no contents (.intercall has contents all the same). Up to the kernel's .secinfo the file follows the
addresses; from there on the alignment gaps are left out. -l lists the sections. (minidig_image.py is the same thing for the
MINI digital cluster, written first and with that image's numbers in it.)"""
import struct, sys
d = open(sys.argv[1], 'rb').read(); B = struct.unpack_from('<I', d, 0x28)[0]; LIST = '-l' in sys.argv
if B >> 24 == 0xEA: B = struct.unpack_from('<I', d, 0x2C)[0]   # images whose word 28h is a branch (MINI digital, IC_B-G4_5 5d44): the address is at 2Ch
o = 0                                                                   # the kernel's list: first entry is {.., base, 0, c, 0}
while True:
    o = d.index(struct.pack('<III', B, 0, 0xC), o + 4)
    nx = struct.unpack_from('<I', d, o - 8)[0]
    if nx - B == o - 8 + 0x24 or nx - B == o - 8 + 0x18 or 0 < nx - B - (o - 8) < 0x40: break
a = B + o - 8; secs = []; kernel = True
def name(p, delta): q = p - delta; return d[q:d.index(b'\0', q)].decode('latin1')
while a:
    nx, nm, ad, sz, fl, z = struct.unpack_from('<6I', d, a - B); secs.append((name(nm, B), ad, sz, fl)); a = nx
    if not B <= a < B + len(d): break
V = a; X = None                                                         # the application part's list
if V:
    X = d.index(struct.pack('<I', V + 0x18)) - 4; a = V
    while a:
        nx, nm, ad, sz, fl, z = struct.unpack_from('<6I', d, a - V + X); secs.append((name(nm, V - X), ad, sz, fl)); a = nx
img = bytearray(max(ad + sz for n, ad, sz, fl in secs if sz and not fl & 4 and ad >= B and ad < B + 0x10000000) - B); pos = 0; packed = False
order = [s for s in secs if s[0] != '.secinfo' or s[1] < (V or 1 << 32)] + [s for s in secs if s[0] == '.secinfo' and V and s[1] >= V]
for n, ad, sz, fl in order:
    has = sz and (not fl & 4 or n == '.intercall')
    if has:
        if not packed: pos = ad - B
        img[ad - B:ad - B + sz] = d[pos:pos + sz]
    if LIST: print('%-48s %08x %8x %x %s' % (n, ad, sz, fl, 'file %x' % pos if has else ''))
    if has: pos += sz
    if n == '.secinfo': packed = True
if X is not None and LIST: print('application list at file %x (expected %x)' % (X, pos - [s for s in secs if s[0] == '.secinfo'][-1][2]))
open(sys.argv[2], 'wb').write(img); print('base %08x, %d bytes, entry (physical) %08x' % (B, len(img), B - 0x30000000))
