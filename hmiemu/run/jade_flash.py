#!/usr/bin/env python3
"""jade_flash.py <out prefix> <file>@<hex address> ... [--poke <hex address>=<hex bytes>]...: the flash files of one cluster's ARM side merged as armrun.py loads them, for the QEMU board
minijade (boards/qemu/minijade.c). The files of one unit interleave: each file's flat image has FF where another file's segments lie, so of each
file only the 4K pages that are not all FF are taken. Files less than 16 MB apart share one range (gaps read FF). Writes <out prefix>.<n>.bin per
range (--poke: bytes put into the image, as armrun.py --poke puts them into memory before the start) and prints JADE_FLASH (the ranges, for the board) and the -device loader options, one line each."""
import sys


def main(argv):
    out, files, pokes, i = argv[0], [], [], 1
    while i < len(argv):
        if argv[i] == '--poke': ad, hx = argv[i + 1].split('='); pokes.append((int(ad, 16), bytes.fromhex(hx))); i += 2; continue
        f, ad = argv[i].rsplit('@', 1); files.append((f, int(ad, 16))); i += 1
    groups = []
    for f, ad in sorted(files, key=lambda x: x[1]):
        hi = ad + len(open(f, 'rb').read())
        if groups and ad - groups[-1][1] < 0x1000000: groups[-1][1] = max(groups[-1][1], hi)
        else: groups.append([ad & ~0xFFFFF, hi])
    ranges, loads = [], []
    for k, (lo, hi) in enumerate(groups):
        size = (hi - lo + 0xFFFFF) & ~0xFFFFF; img = bytearray(b'\xff' * size)
        for f, ad in files:
            if not lo <= ad < lo + size: continue
            d = open(f, 'rb').read()
            for o in range(0, len(d), 0x1000):
                pg = d[o:o + 0x1000]
                if pg.count(0xFF) != len(pg): img[ad - lo + o:ad - lo + o + len(pg)] = pg
        for ad, by in pokes:
            if lo <= ad and ad + len(by) <= lo + size: img[ad - lo:ad - lo + len(by)] = by
        name = '%s.%d.bin' % (out, k); open(name, 'wb').write(img)
        ranges.append('%X:%X' % (lo, size)); loads.append('-device loader,file=%s,addr=0x%X,force-raw=on' % (name, lo))
    print(','.join(ranges)); print(' '.join(loads))


if __name__ == '__main__':
    main(sys.argv[1:])
