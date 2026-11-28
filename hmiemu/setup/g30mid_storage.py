#!/usr/bin/env python3
"""g30mid_storage.py <331a.bin> <nand image> <directory.bin> <3318_full.bin>: storage of the G30 "IC MID Evo" cluster (IC_MID-JCI)
for QEMU's minidig board, as its application (Application_VAS 00271000..00275400) wants to find it. <3318_full.bin> is the
user's graphics unit as integrity_image.py lays it out (the record's magic is read from its code, see MAGIC_AT).

Three places:
- NOR flash 09FC0000 and 09FE0000 (128 KB each): two copies of the directory (the one with the higher sequence number wins;
  09FA0000 is a third block of the same kind, not read at start). Load <directory.bin> at both addresses.
  Big-endian: seq u32 (not 0 or FFFFFFFF), version u8 = 1, u8, u8, u32, map count u32 = 1019, map 1019 x u16 (logical ->
  partition block, each once), record count u8, records, seq u32 again.
  Record: state u8 (1 = area, 2 = file), size u32, u32, first u16 and blocks u16 (indexes into the map), id u8, area id u8.
  Rules (002738..00273B84): ids unique; exactly one record with id 1 and one with id 2; at least one area; areas and ids 1, 2
  together cover all 1019 blocks; (blocks - 1) x 128 KB <= size <= blocks x 128 KB except for ids 1, 2; a file lies inside the
  area named by its area id; areas + files + 2 = record count.
- NAND chip, blocks 0..4: a record kept by a separate module (a 16-byte magic and 12 bytes at the start of the block; 0x20C
  bytes of data at page 5: two 256-byte fields and three u32). The application only reads it; the mount
  needs the second u32 = 0 and the third >= the directory's seq. Written here into block 0 with third = seq = 1.
- NAND chip from block 5 on = the partition. The mount wants an area with id 3; the area's first block is a table of the files in
  it: version 01 xx xx, area id u8, count u8, then {id u8, blocks u16, size u32, u32}; the files follow from the area's second
  block on, in the table's order. Unit 331a (unpacked, 32 MB) is exactly that: its first block is the table (area 3, 9 files:
  VP8 clips "DKIF", Candera assets), so it is copied to the start of area 3 as it is.
Chip geometry and page layout as in minidig_nand.py (1024 blocks x 64 pages x (2048 + 64); data byte 1997 swapped with the first
spare byte). The sizes of the records with ids 1 and 2 are this script's choice."""
import os, struct, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fwcodec import const32, mov_w, movs_imm8

BS, PAGE, OOB, PPB, PART, NPART = 0x20000, 2048, 64, 64, 5, 1019
# Where the application's code has the record's header (unit 3318 version as used so far; application addresses, file offset in
# <3318_full.bin> = address + APP): the reader compares the four magic words, each built by movw / movt, 16 bytes apart from
# MAGIC_AT on; the writer (WRITER_AT) stores 'mov.w r0, #<word 4>' and then 'movs r0, #<word 5>' after them, word 6 stays 0.
# Version 005_012_002 has them at MAGIC_AT / WRITER_AT; other versions are searched by the code's shape (find_header): four movw / movt
# pairs 16 bytes apart and, WRITER_DIST bytes on, 'mov.w r0, #..' with 'movs r0, #..' 8 bytes after it (006_016_000: 002EA232 / 002EA69A).
APP, MAGIC_AT, WRITER_AT = 0x398F000, 0x271472, 0x2718DA
WRITER_DIST = WRITER_AT - MAGIC_AT

def header_at(full, m):
    """the 28-byte header if the reader's four constants are at file offset m and the writer's two values WRITER_DIST after it, else None"""
    try: words = [const32(full, m + 16 * k) for k in range(4)]
    except (ValueError, struct.error): return None
    if len(set(w >> 16 for w in words)) == 1: return None            # four addresses into one region (a table set-up), not a magic
    w4 = mov_w(full, m + WRITER_DIST); w5 = movs_imm8(full, m + WRITER_DIST + 8)
    if not w4 or not w5 or w4[0] != 0 or w5[0] != 0: return None
    return struct.pack('<4I', *words) + struct.pack('<III', w4[1], w5[1], 0)

def find_header(full):
    """search the application's code (file offsets APP + 0x10000 .. APP + 0x800000) for the header's code, by shape"""
    hits = []
    for m in range(APP + 0x10000, min(len(full) - 0x500, APP + 0x800000), 2):
        if full[m + 1] & 0xFB == 0xF2 and full[m + 3] & 0x80 == 0:       # quick test: a 32-bit movw / movt first half
            h = header_at(full, m)
            if h: hits.append((m, h))
    return hits

def magic(full):
    h = header_at(full, APP + MAGIC_AT)
    if h: return h
    hits = find_header(full)
    if len(hits) != 1: sys.exit('g30mid_storage.py: the record header code was found %d times, not once (another software version?)' % len(hits))
    print('record header code at application %08X' % (hits[0][0] - APP))
    return hits[0][1]

def main():
    if len(sys.argv) < 5: raise SystemExit(__doc__)
    d = open(sys.argv[1], 'rb').read(); MAGIC = magic(open(sys.argv[4], 'rb').read())
    assert d[0] == 1 and d[3] == 3, 'not the table of area 3'
    used, blk = 1, 1
    for i in range(d[4]):
        idn, n, size, z = struct.unpack('>BHII', d[5 + 11 * i:16 + 11 * i])
        print('file %02x: %3d blocks from area block %3d, %8d bytes, starts %s' % (idn, n, blk, size, d[blk * BS:blk * BS + 8].hex())); blk += n
    used = blk
    n2, n1 = 4, 10; na = NPART - n2 - n1; seq = 1
    recs = [(2, 0xFFFFFFFF, 0, 0, n2, 2, 0), (2, 0xFFFFFFFF, 0, n2, n1, 1, 0), (1, na * BS, 0, n2 + n1, na, 3, 0)]
    sb = struct.pack('>IBBBII', seq, 1, 0, 0, 0, NPART) + b''.join(struct.pack('>H', i) for i in range(NPART)) + bytes([len(recs)])
    sb += b''.join(struct.pack('>BIIHHBB', *r) for r in recs) + struct.pack('>I', seq)
    open(sys.argv[3], 'wb').write(sb + b'\xff' * (BS - len(sb)))
    full = 1024 * PPB * (PAGE + OOB); img = bytearray(b'\xff' * full)
    def put(chip_block, data):
        for p in range(len(data) // PAGE):
            o = (chip_block * PPB + p) * (PAGE + OOB); img[o:o + PAGE] = data[p * PAGE:(p + 1) * PAGE]
            img[o + PAGE] = img[o + 1997]; img[o + 1997] = 0xFF
    b0 = bytearray(b'\xff' * BS); b0[:len(MAGIC)] = MAGIC; b0[5 * PAGE + 0x200:5 * PAGE + 0x20C] = struct.pack('>III', 1, 0, seq)
    put(0, bytes(b0))
    for j in range(used): put(PART + n2 + n1 + j, d[j * BS:(j + 1) * BS])
    open(sys.argv[2], 'wb').write(img)
    print('directory %d bytes -> %s (load at 09FC0000 and 09FE0000); area 3: %d blocks used of %d -> %s' % (len(sb), sys.argv[3], used, na, sys.argv[2]))

main()
