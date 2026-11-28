"""NRV2B decompression (UCL, 8-bit bit buffer) in Python: the same algorithm as nrv2b.c, used when the built program is not
there. The payload may be a row of independently compressed blocks; after a block's end marker decoding starts again at the
next byte. Slower than the C program (a few MB per second), with the same result."""


def decompress(src):
    n = len(src); i = 0; dst = bytearray()
    while i < n:
        base = len(dst); last = 1; bb = 0; ok = True

        def bit():
            nonlocal bb, i
            if bb & 0x7F: bb <<= 1
            else:
                if i >= n: raise EOFError
                bb = src[i] * 2 + 1; i += 1
            return (bb >> 8) & 1
        try:
            while True:
                while bit():
                    if i >= n: raise EOFError
                    dst.append(src[i]); i += 1
                off = 1
                while True:
                    off = off * 2 + bit()
                    if bit(): break
                if off == 2: off = last
                else:
                    if i >= n: raise EOFError
                    off = (off - 3) * 256 + src[i]; i += 1
                    if (off & 0xFFFFFFFF) == 0xFFFFFFFF: break                    # end of the block
                    off += 1; last = off
                ln = bit(); ln = ln * 2 + bit()
                if ln == 0:
                    ln = 1
                    while True:
                        ln = ln * 2 + bit()
                        if bit(): break
                    ln += 2
                ln += off > 0xD00
                if off > len(dst) - base: raise EOFError
                p = len(dst) - off
                if off > ln: dst += dst[p:p + ln + 1]
                else:
                    for k in range(ln + 1): dst.append(dst[p + k])
        except EOFError:
            ok = False
        if not ok: break
    return bytes(dst)
