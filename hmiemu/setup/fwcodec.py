"""Small helpers for the set-up scripts: a CRC the cluster firmware uses, and decoders for the few Thumb-2 instructions whose
immediates a set-up step reads out of the user's own firmware image (so that no value copied from a firmware is kept in the
repository).

crc32_msb(data, init): CRC-32 with the common polynomial 04C11DB7, high bit first, no reflection, no final inversion; the
G-series function processors check their remote memories' blocks with it (start value AA55AA55). The table is computed here.
"""
import struct

_T = []
for _i in range(256):
    _c = _i << 24
    for _ in range(8): _c = ((_c << 1) ^ 0x04C11DB7) & 0xFFFFFFFF if _c & 0x80000000 else (_c << 1) & 0xFFFFFFFF
    _T.append(_c)


def crc32_msb(data, init=0xAA55AA55):
    c = init
    for x in data: c = _T[(c >> 24) ^ x] ^ (c << 8 & 0xFFFFFFFF)
    return c


def _halves(img, off):
    return struct.unpack_from('<HH', img, off)


def movw_movt(img, off):
    """('movw'|'movt', rd, imm16) for the 32-bit Thumb instruction at file offset off, or None."""
    h1, h2 = _halves(img, off)
    if (h1 & 0xFB70) != 0xF240 or h2 & 0x8000: return None
    imm = ((h1 & 0xF) << 12) | (((h1 >> 10) & 1) << 11) | (((h2 >> 12) & 7) << 8) | (h2 & 0xFF)
    return ('movt' if h1 & 0x80 else 'movw', (h2 >> 8) & 0xF, imm)


def mov_w(img, off):
    """(rd, value) for 'mov.w rd, #const' (T2, modified immediate) at off, or None."""
    h1, h2 = _halves(img, off)
    if (h1 & 0xFBEF) != 0xF04F or h2 & 0x8000: return None
    i12 = (((h1 >> 10) & 1) << 11) | (((h2 >> 12) & 7) << 8) | (h2 & 0xFF)
    if i12 >> 10 == 0:
        b = i12 & 0xFF; v = (b, b << 16 | b, b << 24 | b << 8, b << 24 | b << 16 | b << 8 | b)[(i12 >> 8) & 3]
    else:
        u = 0x80 | (i12 & 0x7F); r = i12 >> 7; v = ((u >> r) | (u << (32 - r))) & 0xFFFFFFFF
    return (h2 >> 8) & 0xF, v


def movs_imm8(img, off):
    """(rd, value) for the 16-bit 'movs rd, #imm8' at off, or None."""
    h, = struct.unpack_from('<H', img, off)
    return ((h >> 8) & 7, h & 0xFF) if h & 0xF800 == 0x2000 else None


def strh_w(img, off):
    """(rt, rn, offset) for 'strh.w rt, [rn, #imm12]' (T2) at off, or None."""
    h1, h2 = _halves(img, off)
    if h1 & 0xFFF0 != 0xF8A0: return None
    return h2 >> 12, h1 & 0xF, h2 & 0xFFF


def const32(img, off):
    """The 32-bit constant built by 'movw rd, #lo' at off and 'movt rd, #hi' at off + 4 (same register)."""
    a, b = movw_movt(img, off), movw_movt(img, off + 4)
    if not a or not b or a[0] != 'movw' or b[0] != 'movt' or a[1] != b[1]:
        raise ValueError('no movw / movt pair at file offset %X' % off)
    return b[2] << 16 | a[2]
