#!/usr/bin/env python3
"""The flat FR image of the JCI basic cluster (docs/families/bmw-jci-basic.md): image.py <unit folder> <out file>

The folder holds the unpacked parts of the units (hmiemu/setup/swfl_unpack.py --parts, one sub folder a unit: 0e4f, 0e51 ...). The result runs from 0x40000 to
0x14FFFF, gaps 0xFF: the application's two parts (0x40000..0xDFFFF and 0x100000..0x13FFFF) and the data flash (0x14C000..0x14FFFF).  The flash loader's range
0xE0000..0xFFFFF is in no unit; the application reads a table of block records there at start-up (are the program blocks valid, which is the newest), so
`stand_in_block_table` writes a table of our own with one valid block."""
import os, struct, sys

BASE, END = 0x40000, 0x150000
PARTS = [('0e4f', 0x40000), ('0e4f', 0x100000), ('0e51', 0x14C000)]          # (unit, load address of its part)
TABLE = 0xE0750                                                            # block table the start-up check reads
BLOCK = 0xE0800                                                            # our one block record


def stand_in_block_table(img):
    """The table at 0xE0750: byte 4 first entry, byte 5 end of the entries, from +8 one pointer per entry; a block record has 0x5A5A at +0x10, its state byte at +0x20
    (1 = valid) followed by a big-endian counter at +0x21 that must be neither 0 nor all ones."""
    def put(a, b): img[a - BASE:a - BASE + len(b)] = b
    put(TABLE + 4, bytes([0, 1]))
    put(TABLE + 8, struct.pack('>I', BLOCK))
    put(BLOCK + 0x10, b'\x5a\x5a')
    put(BLOCK + 0x20, bytes([1, 0, 0, 0, 1]))


def build(parts):
    """parts: {load address: bytes}; returns the image (bytearray from BASE to END)."""
    img = bytearray(b'\xff' * (END - BASE))
    for a, d in parts.items():
        img[a - BASE:a - BASE + len(d)] = d
    stand_in_block_table(img)
    return img


def main():
    folder, out = sys.argv[1], sys.argv[2]
    parts = {}
    for unit, a in PARTS:
        p = os.path.join(folder, unit, '%08X.bin' % a)
        if not os.path.exists(p): p = os.path.join(folder, unit, '%06X.bin' % a)
        parts[a] = open(p, 'rb').read()
    open(out, 'wb').write(build(parts))


if __name__ == '__main__':
    main()
