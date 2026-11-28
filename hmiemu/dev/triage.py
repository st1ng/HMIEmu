"""Triage of firmware blobs: size, entropy, magic, a few long strings, and hits of the HUDTerminal FktID set as u16 tables."""
import sys, math, re, collections, struct

FKT = [0x200, 0x201, 0x202, 0x203, 0x204, 0x205, 0x206, 0x20E, 0x20F, 0x210, 0x211, 0x212, 0x215, 0x216, 0x218, 0x219, 0x21A, 0x21B, 0x21C, 0x21D,
       0x21E, 0x21F, 0x220, 0x221, 0x226, 0x227, 0x228, 0x229, 0x22A, 0x22B, 0x22C, 0x247, 0x248, 0xC01, 0xC02, 0xC03, 0xC04, 0xC05, 0xC06, 0xC07,
       0xC08, 0xC09, 0xC0A]

def entropy(b):
    if not b: return 0
    c = collections.Counter(b); n = len(b)
    return -sum(v / n * math.log2(v / n) for v in c.values())

def tables(d, fmt):
    """Runs of >= 6 ascending u16 values from FKT at a fixed stride (2..64 bytes)."""
    out = []
    want = set(FKT)
    for stride in range(2, 66, 2):
        for ph in range(0, stride, 2):
            run, start = [], None
            for o in range(ph, len(d) - 1, stride):
                v = struct.unpack_from(fmt, d, o)[0]
                if v in want and (not run or v > run[-1]):
                    if not run: start = o
                    run.append(v)
                else:
                    if len(run) >= 6: out.append((start, stride, run))
                    run, start = ([v], o) if v in want else ([], None)
            if len(run) >= 6: out.append((start, stride, run))
    return out

for p in sys.argv[1:]:
    d = open(p, 'rb').read()
    print('== %s  %d bytes  entropy %.2f  head %s' % (p.split('/')[-1], len(d), entropy(d[:1 << 20]), d[:16].hex()))
    ss = re.findall(rb'[ -~]{8,}', d)
    print('   strings>=8: %d; sample: %s' % (len(ss), [s.decode()[:40] for s in ss[:6]]))
    if len(d) < 40 << 20:
        for fmt in ('>H', '<H'):
            for start, stride, run in tables(d, fmt)[:8]:
                print('   FktID table %s at 0x%x stride %d: %s' % (fmt, start, stride, ' '.join('%03X' % v for v in run)))
