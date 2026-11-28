#!/usr/bin/env python3
"""g30high_nand.py <dir> [--start BLOCK]: puts the G30 "IC High" cluster's NAND assets (unit 3316, "GSS_HMI_NAND") into a NAND
image the firmware's own file system (ENBD) accepts. <dir> holds 3316.bin and boot/49800000.bin (the graphics unit's
application, from norboot_unpack.py). Written: <dir>/nand.img (65536 pages of 2048 data + 64 spare bytes, as the minidig
board keeps it) and <dir>/flt.bin (the file table; families/g30_high/run_qemu.sh lays it into the NOR image at DC4A0000 and DC4C0000).

What the firmware expects (found in its reader, 001AEE4E / 001B0770 / 001B0A00 / 001AF4FA):
  file table, 2C20h bytes: 55555555, first block, last block, AAAAAAAA, a flag byte, the file count, two bytes (the second is
    the version, 29h), CRC-32 of these 14h bytes, 8 bytes BCH over the first 18h; then entries of 58h bytes: first block, end
    block, size, ..., id at +44h, direction at +45h (0Fh = upwards), compressed size at +48h (0 = stored as it is), CRC-32
    of the first 4Ch at +4Ch, BCH over the first 50h at +50h. Two copies in the NOR chip (sectors 37 and 38 of the flash
    device, DC4A0000 / DC4C0000), a master copy in NAND near the end (not written here).
  file 40h is unit 3316 from D9820000 on, 128 KB per NAND block: the five asset libraries each start on a block boundary
    (the application has their places and sizes built in); they are found here by their header (first word 000051CE, size
    in the second word), and the file ends with the last of them.
  each page's 64 spare bytes: FF FF FF FF, CRC-32 of the block's data (read from the first three pages), 8 x 3 bytes Hamming
    code (one per 256 data bytes) from +8, 4 x 8 bytes BCH (one per 512 data bytes) from +20h.
The CRC is the common CRC-32; the two error correcting codes are computed by the firmware's own routines (001B1FB8,
001B1F6E), run here in an emulator (the unicorn package), so nothing about them has to be known."""
import sys, struct, zlib
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_HOOK_MEM_UNMAPPED
from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_SP, UC_ARM_REG_LR

def opt(name, default):
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default
d = sys.argv[1]; START = int(opt('--start', 64))
# other variants of the unit (docs/families/rr-bo.md): --assets <file name of the asset unit>, --libs <number of libraries it holds>,
# --routines <hex addresses of the Hamming, BCH and CRC routines in the application>
ASSETS = opt('--assets', '3316.bin'); NLIBS = int(opt('--libs', 5))
app = open(d + '/boot/49800000.bin', 'rb').read(); OFF = 0x10000     # linked at file offset + 10000h
HAMMING, BCH, CRC = [int(x, 16) for x in opt('--routines', '1B1FB8,1B1F6E,1B5054').split(',')]
PAGE, OOB, PPB, NPAGES = 2048, 64, 64, 65536

mu = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
mu.mem_map(0, (OFF + len(app) + 0xFFFF) & ~0xFFFF); mu.mem_write(OFF, app)
STACK, BUF, RET = 0x70000000, 0x71000000, 0x72000000
mu.mem_map(STACK, 0x100000); mu.mem_map(BUF, 0x100000); mu.mem_map(RET, 0x1000)
missing = []
mu.hook_add(UC_HOOK_MEM_UNMAPPED, lambda u, t, a, s, v, x: missing.append(a) or False)

def call(fn, r0, r1, r2=0, r3=0):
    mu.reg_write(UC_ARM_REG_R0, r0); mu.reg_write(UC_ARM_REG_R1, r1); mu.reg_write(UC_ARM_REG_R2, r2); mu.reg_write(UC_ARM_REG_R3, r3)
    mu.reg_write(UC_ARM_REG_SP, STACK + 0xF0000); mu.reg_write(UC_ARM_REG_LR, RET | 1)
    try: mu.emu_start(fn | 1, RET)
    except Exception as e: sys.exit('emulation of %06X failed: %s, addresses %s' % (fn, e, [hex(a) for a in missing[:4]]))
    return mu.reg_read(UC_ARM_REG_R0)

def bch(data):
    mu.mem_write(BUF, bytes(data)); call(BCH, BUF, len(data), BUF + 0x8000); return bytes(mu.mem_read(BUF + 0x8000, 8))
def hamming(data):
    mu.mem_write(BUF, bytes(data)); call(HAMMING, BUF, 0x100, BUF + 0x8000); return bytes(mu.mem_read(BUF + 0x8000, 3))
def crc(data, prev=0):
    mu.mem_write(BUF, bytes(data)); return call(CRC, BUF, len(data), prev)

# a check of the three routines' use, on a header of our own (the layout of the file table below, no files): the firmware's
# CRC routine has to agree with the common CRC-32, and its BCH routine has to give a code that depends on the data
ref = struct.pack('<IIIIBBBB', 0x55555555, 2, 0x3FF, 0xAAAAAAAA, 0, 0, 0, 0x29)
assert crc(ref) == zlib.crc32(ref), 'CRC routine not as expected (another version of the application?)'
c1 = bch(ref + struct.pack('<I', zlib.crc32(ref))); c2 = bch(ref + struct.pack('<I', zlib.crc32(ref) ^ 1))
assert len(c1) == 8 and c1 != c2 and c1 == bch(ref + struct.pack('<I', zlib.crc32(ref))), 'BCH routine not as expected'

f = open(d + '/' + ASSETS, 'rb').read()
LIBS = [(b, struct.unpack_from('<I', f, b * 0x20000 + 4)[0]) for b in range(len(f) // 0x20000) if f[b * 0x20000:b * 0x20000 + 4] == struct.pack('<I', 0x51CE)]
assert len(LIBS) == NLIBS, 'expected %d asset libraries in %s, found %d' % (NLIBS, ASSETS, len(LIBS))
nblk = LIBS[-1][0] + (LIBS[-1][1] + 0x1FFFF) // 0x20000
size = nblk * 0x20000

# file table
flt = bytearray(0x2C20)
struct.pack_into('<IIIIBBBB', flt, 0, 0x55555555, 2, 0x3FF, 0xAAAAAAAA, 0, 1, 0, 0x29)
struct.pack_into('<I', flt, 0x14, zlib.crc32(flt[:0x14])); flt[0x18:0x20] = bch(flt[:0x18])
e = bytearray(0x58); struct.pack_into('<III', e, 0, START, START + nblk, size); e[0x44] = 0x40; e[0x45] = 0x0F
struct.pack_into('<I', e, 0x4C, zlib.crc32(e[:0x4C])); e[0x50:0x58] = bch(e[:0x50])
flt[0x20:0x78] = e
open(d + '/flt.bin', 'wb').write(flt)

# NAND image
img = bytearray(b'\xff' * (NPAGES * (PAGE + OOB)))
for b in range(nblk):
    blk = f[b * 0x20000:(b + 1) * 0x20000].ljust(0x20000, b'\xff'); c = struct.pack('<I', zlib.crc32(blk))
    for p in range(PPB):
        pg = blk[p * PAGE:(p + 1) * PAGE]; oob = bytearray(b'\xff' * OOB); oob[4:8] = c
        for s in range(4):
            for h in range(2): oob[8 + 6 * s + 3 * h:11 + 6 * s + 3 * h] = hamming(pg[512 * s + 256 * h:512 * s + 256 * h + 256])
            oob[0x20 + 8 * s:0x28 + 8 * s] = bch(pg[512 * s:512 * s + 512])
        at = ((START + b) * PPB + p) * (PAGE + OOB); img[at:at + PAGE] = pg; img[at + PAGE:at + PAGE + OOB] = oob
    if b % 32 == 0: print('block %d of %d' % (b, nblk), flush=True)
open(d + '/nand.img', 'wb').write(img)
print('file 40h: %d blocks from block %d, %d bytes; flt.bin and nand.img written' % (nblk, START, size))
