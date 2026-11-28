"""FktID lists (u16 LE ascending, starting 000 001) in an image, with the 20 bytes before each: lists.py <file>..."""
import sys, struct
for p in sys.argv[1:]:
    d = open(p, 'rb').read(); print('==', p)
    o = d.find(b'\x00\x00\x01\x00')
    while o >= 0:
        vals = [0]; q = o + 2
        while q + 2 <= len(d):
            v = struct.unpack_from('<H', d, q)[0]
            if v <= vals[-1] or v > 0xFFF: break
            vals.append(v); q += 2
        if len(vals) >= 6 and o % 2 == 0:
            print('  %06x  before: %s | %d ids: %s%s' % (o, d[o - 20:o].hex(' '), len(vals), ' '.join('%03X' % v for v in vals[:14]), ' ...' if len(vals) > 14 else ''))
            o = d.find(b'\x00\x00\x01\x00', q)
        else: o = d.find(b'\x00\x00\x01\x00', o + 1)
