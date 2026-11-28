#!/usr/bin/env python3
# g30_remote_mem.py [out file]: a stand-in for the memory 17F2000..17FA000 of the module at the far end of the G30 "IC MID Evo"
# function processor's remote handler (minikss: MINIKSS_ARHMEM=17f2000:<file>, with MINIKSS_ARHREG=300000=11000000 for the
# module's "ready" status). The firmware (unit 3317) fetches two checksummed blocks from it - A: 0x658 bytes at 17F4000,
# B: 0x114 bytes at 17F6000, each with its checksum in the first word - and sets its "configuration ready" flag only after they
# passed. The real content (it looks like the display assembly's calibration data) is not known: everything is zero here except
# what the firmware checks (our own choice of values within its limits). The checksum is the firmware's block CRC (fwcodec.py:
# CRC-32, polynomial 04C11DB7, high bit first, start AA55AA55, no final inversion) over each block after its first word,
# computed here. See docs/families/.
import os, struct, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fwcodec import crc32_msb
out = sys.argv[1] if len(sys.argv) > 1 else 'arhmem.bin'
d = bytearray(0x8000); A, B = 0x2000, 0x4000
d[A + 4] = 2                                # bytes 4..9 have to be FF or within 2..2, 0..1, 0..2, 0..5, 0..1, 0..2
d[A + 10:A + 20] = b'\xff' * 10             # bytes 10..19 have to be FF
d[B + 4:B + 8] = bytes([0, 0, 0, 2])        # differs from the firmware's own stored copy, so the blocks are fetched
d[A:A + 4] = struct.pack('>I', crc32_msb(d[A + 4:A + 0x658])); d[B:B + 4] = struct.pack('>I', crc32_msb(d[B + 4:B + 0x114]))
open(out, 'wb').write(d)
