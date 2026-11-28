#!/usr/bin/env python3
"""f30patch.py <in.rec> <out.rec> <find hex>=<replace hex> ...   patch messages in a record of the BMW F3x cluster's link
(families/bmw_f3x_6wa/run_live.sh's link.rec: lines "<ms> <hex>", each a block: port, length, 50 bytes). Blocks: 01 + 16-bit length starts a message,
02, 03.. continue it, on the two ports in turn; a message is a sequence byte, the content and a CRC-8 (polynomial 07, start 0)
over both. Every message whose content holds <find> gets <replace> there (same length) and a new check byte."""
import sys
def crc8(d):
    c = 0
    for b in d:
        c ^= b
        for _ in range(8): c = ((c << 1) ^ 7) & 255 if c & 128 else (c << 1) & 255
    return c
lines = [l.split() for l in open(sys.argv[1]) if l.strip()]
blocks = [[int(a), bytearray.fromhex(b)] for a, b in lines]
pats = [tuple(bytes.fromhex(x) for x in a.split('=')) for a in sys.argv[3:]]
msgs = []; cur = None                                    # a message: list of (block index, offset in block) per byte
for bi, (ms, b) in enumerate(blocks):
    pos = 0
    while pos + 2 <= len(b):                             # a line may hold more than one block
        n = b[pos + 1]; body = range(pos + 2, pos + 2 + n); pos += 2 + n
        if not n: continue
        if b[body[0]] == 1:
            cur = [b[body[1]] << 8 | b[body[2]], []]; msgs.append(cur); take = body[3:]
        else: take = body[1:]
        if cur is not None:
            for o in take:
                if len(cur[1]) < cur[0]: cur[1].append((bi, o))
hits = 0
for ln, where in msgs:
    if len(where) < ln or ln < 4: continue
    m = bytearray(blocks[bi][1][o] for bi, o in where)
    if crc8(m[:-1]) != m[-1]: continue
    done = False
    for f, r in pats:
        i = m.find(f, 1)
        if i >= 0: m[i:i + len(r)] = r; done = True
    if done:
        m[-1] = crc8(m[:-1]); hits += 1
        for (bi, o), v in zip(where, m): blocks[bi][1][o] = v
open(sys.argv[2], 'w').write(''.join('%d %s\n' % (ms, b.hex()) for ms, b in blocks))
print('messages: %d, patched: %d' % (len(msgs), hits))
