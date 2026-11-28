#!/usr/bin/env python3
"""g45_coding.py <5d42.bin> <out.txt>: the configuration record (link message 2401, 113 bytes) that the IC_B-G4_5 cluster's function processor
sends to its graphics unit, built from the default coding block in the function processor's own image, by the firmware's own routines
run in unicorn (docs/families/g-basis-g45.md, section 3.3). Writes the record as one line of hex text (the form minidig_link.py takes with @file).

The function processor keeps its coding in RAM at 0200EC54 (15 areas; the table of their offsets in the image is followed by the 15 area
ids and then by the default block, which it uses while its storage is blank). Its routine at 01AD1934 sets the 15 area pointers; the routine
at 01AD1A4E copies the 109 coding bytes of the record from those areas; the sender (01AFE0AA) appends four bytes: 0, 1, a status byte from
RAM (taken as 0 here; its meaning is not known) and 2. Addresses are those of version 006_120_000; the checks below refuse another layout."""
import struct
import sys

from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB
from unicorn.arm_const import UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2

BASE = 0x01A50000       # flash address of the unit
TABLE = 0x01B7B8DC      # 15 area offsets (u16), 0000, 15 area ids (u16), 0000, then the default block
RAM = 0x0200EC54        # the coding in RAM
SIZE = 0x63B            # bytes the firmware copies between RAM and its storage
SETUP = 0x01AD1934      # sets the area pointers
BUILD = 0x01AD1A4E      # copies the record's coding bytes
COUNT = 0x0E804ADC      # the builder's position
N = 0x6D                # coding bytes in the record
TAIL = bytes([0, 1, 0, 2])
END = 0x00F00000


def main(src, out):
    d = open(src, 'rb').read()
    at = lambda a: a - BASE
    offs = struct.unpack_from('<15H', d, at(TABLE))
    ids = struct.unpack_from('<15H', d, at(TABLE) + 0x20)
    if offs[0] != 0 or list(offs) != sorted(offs) or ids[0] != 0x3000 or d[at(SETUP):at(SETUP) + 4] != b'\x4e\xf6\x54\x40':
        sys.exit('5d42: the coding table or routines are not where version 006_120_000 has them (another software version?)')
    blk = TABLE + 0x40
    if d[at(blk) + 0x5B9:at(blk) + 0x5C0] != b'\xff' * 7:
        sys.exit('5d42: the default coding block does not end in the never-coded stamp')
    mu = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    mu.mem_map(0x01000000, 0x01000000); mu.mem_write(BASE, d)
    mu.mem_map(0x02000000, 0x00800000); mu.mem_map(0x0E800000, 0x00100000); mu.mem_map(END, 0x00100000)
    mu.mem_write(RAM, d[at(blk):at(blk) + SIZE])
    mu.reg_write(UC_ARM_REG_SP, 0x00FF0000); mu.reg_write(UC_ARM_REG_LR, END | 1)
    mu.emu_start(SETUP | 1, END, count=2000)
    buf = 0x00F80000
    mu.mem_write(COUNT, struct.pack('<I', 0))
    mu.reg_write(UC_ARM_REG_R0, N); mu.reg_write(UC_ARM_REG_R1, buf); mu.reg_write(UC_ARM_REG_R2, buf + 0x200)
    mu.reg_write(UC_ARM_REG_SP, 0x00FF0000); mu.reg_write(UC_ARM_REG_LR, END | 1)
    mu.emu_start(BUILD | 1, END, count=200000)
    n = struct.unpack('<I', mu.mem_read(buf + 0x200, 4))[0]
    if n != N: sys.exit('5d42: the record builder wrote %d bytes, not %d' % (n, N))
    rec = bytes(mu.mem_read(buf, N)) + TAIL
    open(out, 'w').write(rec.hex() + '\n')
    print('configuration record: %d bytes' % len(rec))


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2])
