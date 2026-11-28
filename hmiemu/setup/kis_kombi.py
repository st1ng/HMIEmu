"""Raw reader of a PSdZData KIS.data (HSQLDB cached tables), without the driver: which SWFL/SWFK/BTLD/CAFD units each cluster/HUD
logistic part (LOGISTISCHEVERWENDUNG.NAME ~ KOMBI-*/HUD-*/DKOMBI*) uses.  usage: kis_kombi.py <KIS.data> [name-regex]"""
import mmap, re, struct, sys, collections

path = sys.argv[1]
pat = (sys.argv[2] if len(sys.argv) > 2 else r'(?:D?KOMBI|HUD)[-_0-9A-Z]').encode()
I = lambda b: struct.unpack('>i', b)[0]
with open(path, 'rb') as f:
    m = mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ)
    # TECHNISCHEEINHEIT: ID, SGBMID(8), WERT, SGBM_NR char(8), MAJOR, MINOR, PATCH
    te = {}
    for x in re.finditer(rb'\x01(.{4})\x01(.{8})\x01(.{4})\x01\x00\x00\x00\x08([0-9A-Fa-f]{8})\x01(.{4})\x01(.{4})\x01(.{4})', m, re.S):
        te[I(x.group(1))] = (I(x.group(3)), x.group(4).decode().lower(), I(x.group(5)), I(x.group(6)), I(x.group(7)))
    # LOGISTISCHEVERWENDUNG: ID, BNTN_ID?, ISTUFE_ID, LT_ID, NAME
    lv = {}
    for x in re.finditer(rb'\x01(.{4})(?:\x00|\x01(.{4}))\x01(.{4})\x01(.{4})\x01\x00\x00\x00(.)(' + pat + rb'[ -~]*)', m, re.S):
        n = x.group(5)[0]
        name = x.group(6)[:n]
        if len(name) == n: lv[I(x.group(1))] = (name.decode(), I(x.group(2)) if x.group(2) else None)
    # TECHNISCHEVERWENDUNG: ID, TE_ID, LV_ID, BNTN_ID, ISTUFE_ID
    use = collections.defaultdict(set)
    for x in re.finditer(rb'(?=\x01(.{4})\x01(.{4})\x01(.{4})\x01(.{4})\x01(.{4}))', m, re.S):
        t, l, b = I(x.group(2)), I(x.group(3)), I(x.group(4))
        if l in lv and t in te and (lv[l][1] is None or lv[l][1] == b): use[lv[l][0]].add(te[t])
CLS = {}
print('# TE %d, LV %d, parts with units %d' % (len(te), len(lv), len(use)))
fam = collections.defaultdict(lambda: collections.defaultdict(set))
for name, units in use.items():
    f = '-'.join(name.split('-')[:2])
    for w, nr, a, b, c in units: fam[f][(w, nr)].add('%03d_%03d_%03d' % (a, b, c))
for f in sorted(fam):
    print('== %s  (%d parts)' % (f, sum(1 for n in use if '-'.join(n.split('-')[:2]) == f)))
    for (w, nr), vers in sorted(fam[f].items()):
        v = sorted(vers)
        print('   wert %d  %s  %d versions  %s .. %s' % (w, nr, len(v), v[0], v[-1]))
