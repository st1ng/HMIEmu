#!/usr/bin/env python3
"""emerald_flash.py <out.bin> <flash base hex> <unit.bin>:<load address hex> ...: lays flat unit images (as swfl_unpack.py writes them) into one
NOR flash image, 0xFF where nothing is placed, the way the flash chip holds them (docs/families/bmw-i8.md, section 3).
The image starts at the flash base (E0000000 for the Emerald board) and ends at the end of the last unit."""
import sys


def build(units, base):
    end = max(addr + len(d) for d, addr in units)
    img = bytearray(b'\xff' * (end - base))
    for d, addr in units:
        if addr < base: raise SystemExit('unit at %08x lies below the flash base %08x' % (addr, base))
        img[addr - base:addr - base + len(d)] = d
    return bytes(img)


if __name__ == '__main__':
    base = int(sys.argv[2], 16); units = []
    for a in sys.argv[3:]:
        f, ad = a.rsplit(':', 1); units.append((open(f, 'rb').read(), int(ad, 16)))
    open(sys.argv[1], 'wb').write(build(units, base))
