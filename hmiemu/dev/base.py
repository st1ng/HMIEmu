"""Guess the load address of the part of an image that holds strings matching <regex>: the delta (address - file offset) for which
most of those strings are referred to by an aligned u32 (LE or BE) somewhere in the image.  base.py <file> <regex>"""
import sys, re, struct, collections
d = open(sys.argv[1], 'rb').read()
offs = [m.start(1) for m in re.finditer(rb'(?<=\x00)(' + sys.argv[2].encode() + rb')\x00', d)]
n = len(d) // 4
for fmt in ('<', '>'):
    vals = set(struct.unpack('%s%dI' % (fmt, n), d[:n * 4]))
    cnt = collections.Counter()
    for v in vals:
        delta = v - offs[0]
        if delta < 0 or delta & 0xFFF: continue
        cnt[delta] = sum(1 for o in offs[1:] if o + delta in vals)
    print(fmt, len(offs), 'strings;', [('%#x' % dl, c) for dl, c in cnt.most_common(3)])
