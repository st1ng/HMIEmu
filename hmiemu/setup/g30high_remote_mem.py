#!/usr/bin/env python3
# g30high_remote_mem.py [out file]: a stand-in for the memory 17F3000..17FA000 of the display module at the far end of the
# G30 "IC High" function processor's remote handler (minikss: MINIKSS_ARHMEM=17f3000:<file>), the same kind of module as on
# the Mid (g30_remote_mem.py). The firmware (unit 3313, driver around 01090000) fetches two checksummed parameter blocks from
# it - A: 0x658 bytes at 17F4000, B: 0x114 bytes at 17F6000, each with its checksum in the first word - and a 256-entry colour
# table at 17F9000 (10 bits each of R, G, B per word; a straight ramp here). Until the blocks pass, the module's driver stays
# in its fault state and the head-up display's status never leaves "start-up". The real content of the blocks is not known:
# everything is zero except what the firmware checks (bytes 4..19 of block A; our own choice within its limits). The checksums
# (the firmware's block CRC, fwcodec.py) are computed here. See docs/families/.
import os, struct, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fwcodec import crc32_msb
out = sys.argv[1] if len(sys.argv) > 1 else 'dfe_17f3000.bin'
d = bytearray(0x7000); A, B = 0x1000, 0x3000
d[A + 4] = 2                                # bytes 4..9 have to be FF or within 2..2, 0..1, 0..2, 0..5, 0..1, 0..2
d[A + 10:A + 20] = b'\xff' * 10             # bytes 10..19 have to be FF
d[A:A + 4] = struct.pack('>I', crc32_msb(d[A + 4:A + 0x658])); d[B:B + 4] = struct.pack('>I', crc32_msb(d[B + 4:B + 0x114]))
for i in range(256): struct.pack_into('>I', d, 0x6000 + 4 * i, (i << 22) | (i << 12) | (i << 2))
open(out, 'wb').write(d)
