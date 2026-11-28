#!/usr/bin/env python3
# supra_hud_mem.py [out file]: a stand-in for the memory the Toyota GR Supra cluster's function processor (IC_MID-BO_G4, unit 5ffb)
# reads from the head-up display's projector at the far end of its second video link (remote memory from 0A2000 on; minikss:
# MINIKSS_ARHMEM2=a2000:<file>). The firmware's driver for this projector (head-up display type 2 in the coding data) fetches
# checksummed blocks and records and reports the projector as ready only when all passed. The real content (identification and
# calibration of the projector) is not known: everything is zero here except what the firmware checks or needs, as noted.
# The checksum is the firmware's block CRC (fwcodec.py: CRC-32, polynomial 04C11DB7, high bit first, start AA55AA55, no final
# inversion). Values are stored high byte first. See docs/families/supra-mid.md, section 5.
import os, struct, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fwcodec import crc32_msb as crc
BASE = 0xA2000
# blocks with the CRC over the rest in their first word: address, size, bytes set
BLOCKS = (
    # block 1: bytes 4..13h have to lie within the firmware's limits (0..1, 0..1, 0..1, 0..3, 0..3, 0..2, 0..4, 0, 0..3, 3..10, 0..2, 1, 0,
    # 0, 0, 0; tables at 01144E54 / 01144E64 in version 006_001_002), else fault bit 40h and the start begins again: byte 0Dh, a format
    # number, is 3 here (below 5 the other blocks lie at the firmware's own addresses, below 4 a further block is not read) and byte
    # 0Fh is 1; the word at 14h is the projector's version (40); the words at 2Eh..39h are limits (FFFF: the firmware's defaults), of
    # them 32h / 34h the picture height's travel each way from the centre (400)
    # The bytes 22h..26h drive the mirror's stepper (routine 010A8618): start speed, the distance run at it, acceleration, top speed
    # and deceleration, as indexes into the firmware's step tables (01145354: braking distance, 01145458: steps per tick). All zero
    # would mean a motor that never moves, and the driver waits for its first move for ever; values that do not fit the braking
    # table (deceleration 2, for one) stop the motor short of its target for ever. 3, 0, 4, 128, 4 here: with these every distance
    # from 1 to 2000 ends (the routine was run in a model for that), and the mirror's way of 1500 steps takes about 260 ticks.
    (0xA2000, 0x10C, ((0x0D, 3), (0x0F, 1), (0x15, 40), (0x22, 3), (0x23, 0), (0x24, 4), (0x25, 128), (0x26, 4)) + tuple((o, 0xFF) for o in range(0x2E, 0x3A)) + ((0x32, 1), (0x33, 0x90), (0x34, 1), (0x35, 0x90))),
    # block 2: the word at 0Ch has to be 10, else fault bit 40h
    (0xA4000, 0x40, ((0x0D, 10),)),
    # block 3: the 32-bit word at 4 is the mirror's centre position (1500)
    (0xA6000, 0x60, ((6, 5), (7, 0xDC))),
    # two more addresses of the firmware's table, not read in the runs (sizes by the order of its size table; unverified)
    (0xA3000, 0x304, ()),
    (0xA2200, 0xC8, ()),
)
# records with a length in their first two bytes and the CRC over all before it in the last four counted bytes:
# address, size, bytes at the end that are not counted
RECORDS = ((0xB8000, 0x40, 0), (0xB8040, 0x20, 0), (0xB8060, 0xC8, 2)) + tuple((0xB8128 + 0xB0 * n, 0xB0, 1) for n in range(23))


def image():
    d = bytearray(0xB9100 - BASE)
    for at, size, fill in BLOCKS:
        o = at - BASE
        for k, v in fill: d[o + k] = v
        d[o:o + 4] = struct.pack('>I', crc(d[o + 4:o + size]))
    for at, size, tail in RECORDS:
        o = at - BASE; n = size - tail
        d[o:o + 2] = struct.pack('>H', n)
        d[o + n - 4:o + n] = struct.pack('>I', crc(d[o:o + n - 4]))
    return bytes(d)


if __name__ == '__main__':
    open(sys.argv[1] if len(sys.argv) > 1 else 'hud_a2000.bin', 'wb').write(image())
