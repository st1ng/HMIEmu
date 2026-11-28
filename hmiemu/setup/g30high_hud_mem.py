#!/usr/bin/env python3
# g30high_hud_mem.py <3313.bin> [out file] [--at <hex address>]: a stand-in for the data blocks the G30 "IC High" function processor
# (unit 3313) reads from the head-up display at the far end of its second video link (remote memory from 0A2000 on; minikss:
# MINIKSS_ARHMEM2=a2000:<file>). The firmware's HUD driver (around 0109E000) fetches the blocks one after the other and checks
# each: the first word is a CRC-32 (polynomial 04C11DB7, start value AA55AA55, high bit first, no final inversion; fwcodec.py)
# over the rest; a wrong one sets fault bit 1000h and the driver never reports the HUD as ready. The real content
# (identification and calibration of the projector) is not known: the blocks are zero here except where noted. Two things are
# read from the user's own 3313.bin (flash 01000000): the firmware's own values for the words 54h..5Dh of block 3 and its record
# of kind 0 (see below); nothing of the firmware is kept in this file.
import os, struct, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fwcodec import crc32_msb as crc, mov_w, movw_movt, strh_w
a = sys.argv[1:]; AT = 0x109F164
if '--at' in a: i = a.index('--at'); AT = int(a[i + 1], 16); del a[i:i + 2]
img = open(a[0], 'rb').read(); out = a[1] if len(a) > 1 else 'hud_a2000.bin'; FLASH = 0x1000000
ROUTINE = [AT]
def _scan(at):
    got = {}; o = at - FLASH
    while o < at - FLASH + 0x40:
        m = movw_movt(img, o); w = mov_w(img, o); s_ = strh_w(img, o + 4)
        rd, v = (m[1], m[2]) if m and m[0] == 'movw' else (w if w else (None, None))
        if v is not None and s_ and s_[0] == rd: got[s_[2]] = v; o += 8
        else: o += 2
    return got
def find_routine():
    # other versions: the routine is found by its shape (five 'mov; strh.w' pairs storing to offsets 1A0h .. 1A8h)
    hits = []
    for o in range(0, len(img) - 0x48, 2):
        s_ = strh_w(img, o + 4)
        if not s_ or s_[2] != 0x1A0: continue
        for st in range(max(0, o - 0x30), o + 2, 2):
            if sorted(_scan(st + FLASH)) == [0x1A0, 0x1A2, 0x1A4, 0x1A6, 0x1A8]: hits.append(st + FLASH); break
    return hits
def old_projector_values(at):
    # In unit 3313 version 005_010_007 the routine that patches an old projector's block (from 0109F164) stores five constants
    # into the driver's copy of block 3: 'mov r2, #c; strh.w r2, [r1, #o]' for o = 1A0h .. 1A8h (= block 3 bytes 54h .. 5Dh).
    # They are read here from the instructions, so they always match the user's unit; --at gives the routine for another version.
    got = {}; o = at - FLASH
    while o < at - FLASH + 0x40:
        m = movw_movt(img, o); w = mov_w(img, o); s_ = strh_w(img, o + 4)
        rd, v = (m[1], m[2]) if m and m[0] == 'movw' else (w if w else (None, None))
        if v is not None and s_ and s_[0] == rd: got[s_[2]] = v; o += 8
        else: o += 2
    if sorted(got) != [0x1A0, 0x1A2, 0x1A4, 0x1A6, 0x1A8] and '--at' not in sys.argv:
        h = find_routine()
        if len(h) == 1: got = _scan(h[0]); ROUTINE[0] = h[0]
    if sorted(got) != [0x1A0, 0x1A2, 0x1A4, 0x1A6, 0x1A8]:
        sys.exit('g30high_hud_mem.py: the projector values are not at %08X in this unit (found %s): give --at' % (at, sorted(map(hex, got))))
    return b''.join(struct.pack('>H', got[k]) for k in (0x1A0, 0x1A2, 0x1A4, 0x1A6, 0x1A8))
def kind0_table():
    """the firmware's own table for records of kind 0: the routines that fill an old projector's records load the address of a
    group of tables (twice) and of the kind-0 table 12Ch after it (once) with movw / movt pairs, close together; found by that shape
    (005_010_007: 01146E7C)"""
    refs = {}
    for o in range(0, len(img) - 8, 2):
        m = movw_movt(img, o)
        if not m or m[0] != 'movw': continue
        for k in (4, 6, 8):
            n = movw_movt(img, o + k)
            if n and n[0] == 'movt' and n[1] == m[1]:
                c = n[2] << 16 | m[2]
                if FLASH <= c < FLASH + len(img): refs.setdefault(c, []).append(o)
                break
    # the three loads lie within 0xC00 bytes of code of each other
    cand = [y + 0x12C for y, at in refs.items() if len(at) == 2 and len(refs.get(y + 0x12C, ())) == 1
            and max(at + refs[y + 0x12C]) - min(at + refs[y + 0x12C]) < 0xC00]
    # ... in the head-up display's driver: the code next to the old-projector routine (within 32 KB)
    cand = [c for c in cand if all(abs(x + FLASH - ROUTINE[0]) < 0x8000 for x in refs[c] + refs[c - 0x12C])]
    if len(cand) != 1: sys.exit('g30high_hud_mem.py: the kind-0 record table was not found in this unit (%d candidates)' % len(cand))
    return cand[0]
d = bytearray(0x2000)
def block(at, size, fill=()):
    for o, v in fill: d[at + o] = v
    d[at:at + 4] = struct.pack('>I', crc(d[at + 4:at + size]))
# block 1 (0x10C bytes at 0A2000): byte 8 has to be 4; byte 0Dh is a format number - from 5 on the other blocks' addresses
# come from this block (words at 16h..1Ch, times 16), from 4 on a fifth block is read; 0 here. The words at 2Eh..39h are
# limits: FFFF (as in an erased memory) makes the firmware take its own defaults, zero would mean "no light". Of these the words
# 32h / 34h are the picture height's travel: the mirror's stepper position for height level 1..21 is centre - [34h] ..
# centre .. centre + [32h] (routine 010A0794), centre = the 32-bit word at 4 of block 3. It has to lie in 41Dh..7D0h (or in the
# limits of block 4, words 12h / 14h, if they are set), else the height is refused and the driver stays at "start-up":
# centre 1500 and 400 each way here. Values are stored high byte first.
# block 2 (0x40 at 0A2400): after the firmware has reordered the fields of bytes 0Ch..13h, byte 11h has to be 47h ("G"), else
# fault bit 40h; 00 47 00 00 00 47 00 00 there passes. Blocks 3 (0x60 at 0A2600) and 4 (0xC8 at 0A2200): nothing checked.
BLOCKS = ((0x000, 0x10C, ((8, 4),) + tuple((o, 0xFF) for o in range(0x2E, 0x3A)) + ((0x32, 1), (0x33, 0x90), (0x34, 1), (0x35, 0x90), (0x15, 40))),
          (0x400, 0x40, ((0x0D, 0x47), (0x11, 0x47))), (0x600, 0x60, ((6, 5), (7, 0xDC)) + tuple(zip(range(0x54, 0x5E), old_projector_values(AT)))), (0x200, 0xC8, ()))
for b in BLOCKS: block(*b)
# The word at 14h of block 1 is the projector's version (its last three decimal digits count): below 40 the firmware patches
# single values, below 30 / 20 it takes its own numbers for the words 54h..5Dh of block 3 (they are written into block 3
# above), below 10 it does not read the records below at all but fills them from a table of its own (010A2646) - and then
# never frees the read locks in order, so that the driver's start-up hangs in one run of four. 40 here.
# Records at 0A2800 on (reader 010A23DE, check 010A276E): kind 0 at +0 (40h bytes), kind 1 at +40h (20h), kind 2 at +60h
# (D0h, the last 0Ah not counted), kind 3 at +130h + B0h * n for the picture height level n (B0h, the last one not counted).
# Each: bytes 0 / 1 give the counted length (byte 0 * 16 | byte 1), a CRC as above over all before it sits in the last four
# counted bytes. Content: what the firmware's own table has for kind 0 (01146E7C, read from the user's 3313.bin), counting
# bytes for the others, as it fills them itself for an old projector.
def record(at, total, head, body):
    n = total - head; d[at:at + n - 4] = body[:n - 4]; d[at] = n >> 4; d[at + 1] = n & 15
    d[at + n - 4:at + n] = struct.pack('>I', crc(d[at:at + n - 4]))
count = bytes(range(256))
K0 = kind0_table(); record(0x800, 0x40, 0, img[K0 - FLASH:K0 - FLASH + 0x40]); record(0x840, 0x20, 0, count); record(0x860, 0xD0, 0xA, count)
for n in range(22): record(0x930 + 0xB0 * n, 0xB0, 1, count)
open(out, 'wb').write(d)
