#!/usr/bin/env python3
"""minidig_nand.py <container.bin> <nand image> [-l]: puts a MINI digital cluster NAND container (SWFL 6692 or 6696, unpacked: 32 MB
that the boot loader takes into RAM and writes to the chip) into a NAND image for QEMU's minidig board, the way the application's
storage module (Application_VAS, 0042A3A4 and around) wants to find it. -l only lists the container.

Container: 01 01 03 03, count, then count entries {id u16, blocks u16, size u32, 0 u32} big-endian (G30 Mid, unit 331a:
01 00 02 03 and the id is one byte); the files' data follows from the
second 128 KB block on, each file starting on a block boundary, in the entries' order.

Chip: 1024 blocks of 64 pages of 2048 + 64 bytes. Blocks 0..4 belong to another module (left alone here); the storage partition is
blocks 5..1023 (1019 blocks). Its super block (big-endian) lies at the start of one of the partition's first 5 blocks:
  seq u32 (not 0 or FFFFFFFF), version u8 = 1, u8, u8, u32, super block count u32 = 5, map count u32 = 1019, map 1019 x u16
  (logical -> partition block, each block once), record count u8, records, seq u32 again.
Record: state u8 (1 = area, 2 = file), size u32, u32, first u16 and blocks u16 (indexes into the map), id u16, area id u8.
Rules the reader checks: ids unique; exactly one record with id 1 and one with id 2 (both state 2); at least one area; files (other
ids, state 2) lie inside the area named by their area id; 5 + blocks of ids 1, 2 and of the areas = 1019; size <= blocks x 128 KB
(or FFFFFFFF for state 2). The reader looks for area 0F and adds files 0100 and 0101 (one block each) to it by itself.
In the image a page is 2048 data + 64 spare bytes, the first 12 spare bytes being the BCH metadata; the kernel's NAND driver swaps
data byte 1997 (where the bad block mark falls in the raw page) with metadata byte 0, so they are stored swapped.
The sizes of records 1 and 2 (taken as spare / reserved blocks) are this script's choice."""
import struct, sys

BS, PAGE, OOB, PPB, PART, NPART = 0x20000, 2048, 64, 64, 5, 1019

def container(d):
    assert d[0] == 1 and d[3] == 3 and d[4] < 64, 'not a container'   # MINI: 01 01 03 03, G30 Mid: 01 00 02 03
    out, blk = [], 1
    for i in range(d[4]):
        if d[1]: idn, n, size, z = struct.unpack('>HHII', d[5 + 12 * i:17 + 12 * i])
        else: idn, n, size, z = struct.unpack('>BHII', d[5 + 11 * i:16 + 11 * i])   # G30 Mid: one-byte ids
        out.append((idn, n, size, blk)); blk += n
    return out

def main():
    d = open(sys.argv[1], 'rb').read(); files = container(d)
    for idn, n, size, blk in files: print('file %04x: %3d blocks from container block %3d, %8d bytes, starts %s' % (idn, n, blk, size, d[blk * BS:blk * BS + 8].hex()))
    if '-l' in sys.argv: return
    n2, n1 = 4, 10; nf = NPART - 5 - n2 - n1; area = 5 + n2 + n1
    recs = [(2, 0xFFFFFFFF, 0, 5, n2, 2, 0), (2, 0xFFFFFFFF, 0, 5 + n2, n1, 1, 0), (1, nf * BS, 0, area, nf, 0xF, 0)]
    blocks, off = {}, 0
    for idn, n, size, blk in files:
        recs.append((2, size, 0, area + off, n, idn, 0xF))
        for j in range(n): blocks[area + off + j] = d[(blk + j) * BS:(blk + j + 1) * BS]
        off += n
    sb = struct.pack('>IBBBIII', 1, 1, 0, 0, 0, 5, NPART) + b''.join(struct.pack('>H', i) for i in range(NPART)) + bytes([len(recs)])
    sb += b''.join(struct.pack('>BIIHHHB', *r) for r in recs) + struct.pack('>I', 1)
    blocks[0] = sb + b'\xff' * (BS - len(sb))
    try: img = bytearray(open(sys.argv[2], 'rb').read())
    except FileNotFoundError: img = bytearray()
    full = 1024 * PPB * (PAGE + OOB); img += b'\xff' * (full - len(img))
    for b in range(PART, 1024):                                     # the partition is written anew, blocks 0..4 stay
        o = b * PPB * (PAGE + OOB); img[o:o + PPB * (PAGE + OOB)] = b'\xff' * (PPB * (PAGE + OOB))
    for pb, data in blocks.items():
        for p in range(PPB):
            o = ((PART + pb) * PPB + p) * (PAGE + OOB); img[o:o + PAGE] = data[p * PAGE:(p + 1) * PAGE]
            img[o + PAGE] = img[o + 1997]; img[o + 1997] = 0xFF     # the driver's swap of data byte 1997 and metadata byte 0
    open(sys.argv[2], 'wb').write(img)
    print('super block %d bytes, %d records, %d data blocks -> %s' % (len(sb), len(recs), len(blocks) - 1, sys.argv[2]))

main()
