#!/usr/bin/env python3
"""g30high_tracepatch.py [trace function hex, default 1074c92] [free flash hex, default 117f000]: prints the KPATCH value that makes
the G30 High function processor (unit 3313, 005_010_007) hand every call of its trace function to the minikss board, which logs
it as "kss: trace <module>/<level>: <format string> | <four arguments>" without stopping the processor (unlike
g30high_trace.py). The patch replaces "movw ip, #0xd268; movt ip, #0" at function + 0Ch by a jump to a 34-byte piece in unused
flash that stores module, level, stack pointer and format address to B07FF000.. and comes back. Emulation only."""
import struct, sys
F = int(sys.argv[1], 16) if len(sys.argv) > 1 else 0x1074C92; T = int(sys.argv[2], 16) if len(sys.argv) > 2 else 0x117F000
def mov(op, rd, imm): return struct.pack('<HH', op | ((imm >> 11) & 1) << 10 | imm >> 12, ((imm >> 8) & 7) << 12 | rd << 8 | (imm & 0xFF))
def bw(frm, to):
    off = to - (frm + 4); S = (off >> 24) & 1; I1 = (off >> 23) & 1; I2 = (off >> 22) & 1
    return struct.pack('<HH', 0xF000 | S << 10 | (off >> 12) & 0x3FF, 0x9000 | ((~(I1 ^ S)) & 1) << 13 | ((~(I2 ^ S)) & 1) << 11 | (off >> 1) & 0x7FF)
c = bytes.fromhex('40b4') + mov(0xF240, 6, 0xF000) + mov(0xF2C0, 6, 0xB07F) + bytes.fromhex('3060' '7160' '6846' 'f060' 'b260' '40bc') + mov(0xF240, 12, 0xD268) + mov(0xF2C0, 12, 0)
c += bw(T + len(c), F + 0x14)
print('%x:%s %x:%s' % (F + 0xC, (bw(F + 0xC, T) + bytes.fromhex('00bf00bf')).hex(), T, c.hex()))
