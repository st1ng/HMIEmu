"""Where a firmware image refers to its widget-name strings: ptrs.py <file> <regex> <segments: fileoff:addr,...>
Prints, in file order, each u32 LE that equals the address of a matching string."""
import sys, re, struct
d = open(sys.argv[1], 'rb').read()
segs = [tuple(int(x, 0) for x in s.split(':')) for s in sys.argv[3].split(',')]
def addr(off):
    best = None
    for fo, a in segs:
        if off >= fo: best = a + off - fo
    return best
names = {}
for m in re.finditer(rb'(?<=\x00)(' + sys.argv[2].encode() + rb')\x00', d):
    names[addr(m.start(1))] = m.group(1).decode()
hits = []
for a, n in names.items():
    pat = struct.pack('<I', a); i = d.find(pat)
    while i >= 0:
        if i % 4 == 0: hits.append((i, n))
        i = d.find(pat, i + 1)
hits.sort()
prev = None
for i, n in hits:
    gap = '' if prev is None else '  (+%d)' % (i - prev)
    print('%06x  %s%s' % (i, n, gap)); prev = i
print('# %d names, %d references' % (len(names), len(hits)))
