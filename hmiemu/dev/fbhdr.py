"""FBlock registration headers {n u16, fblock u8, inst u8} (LE) in a cluster image: places where a 0x82 header has a 0xE0 one within
96 bytes. Prints every plausible header in that neighbourhood.  fbhdr.py <file>..."""
import sys, struct
for p in sys.argv[1:]:
    d = open(p, 'rb').read(); print('==', p)
    def hdr(o):
        n, fb, inst = struct.unpack_from('<HBB', d, o); return n, fb, inst
    seen = set()
    for o in range(0, len(d) - 4, 4):
        n, fb, inst = hdr(o)
        if fb != 0x82 or not 0 < n < 64 or inst > 0x10: continue
        near = [q for q in range(max(0, o - 96), min(len(d) - 4, o + 100), 4) if hdr(q)[1] == 0xE0 and 0 < hdr(q)[0] < 80 and hdr(q)[2] < 0x10]
        if not near: continue
        for q in range(max(0, o - 160), min(len(d) - 4, o + 164), 4):
            n2, fb2, i2 = hdr(q)
            if q not in seen and fb2 in (0x82, 0xE0, 0xE1, 0x06, 0x52, 0xCA, 0xCD) and 0 < n2 < 80 and (i2 < 0x10 or fb2 == 6):
                seen.add(q); print('   %06x  FBlock %02X inst %02X  n=%d' % (q, fb2, i2, n2))
