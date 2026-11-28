#!/usr/bin/env python3
"""Display list executor for the Fujitsu MB86290-family graphics controller (the MINI cluster's MB86R0x "Jade").

The cluster's ARM software hands the controller display lists (armrun.py --gdc ... --gdc-log <file>); this draws them into a copy of
the graphics memory and writes frame buffers out as PNG. Command and register layout: MB86295S "Coral-LP" specification, chapter 8.9
(the type and command code tables) and the drawing registers; only what the cluster's lists use is implemented:

    F1 SetRegister (count in the command byte, register index = offset / 4 in the low half)
    F0 Draw (flush), FD Interrupt, FC Sync, FF Nop
    09/41 DrawRectP BltFill           y x | h w
    0B/42 DrawBitmapP BltDraw         y x | h w | pixels, packed (the count includes the two parameter words)      0B/43 Bitmap: 1 bit a pixel
    0D/44 BltCopyP                    sy sx | dy dx | h w
    0F/44 BltCopyAlternateP           source address, stride | sy sx | destination address, stride | dy dx | h w
    70/E0, 70, 06 ... F0/E1           a polygon: vertices X, Y (16.16), filled at the end      72, 03: a line strip (its outline)
    1F    BltCopyAltAlphaBlendP       source address, stride | sy sx | alpha stride | ay ax | dy dx | h w      (alpha map at ABR)
    05/60 /61 DrawTrap right / left   Ys Xs dXdy XUs dXUdy XLs dXLdy USN LSN (16.16), texture from registers 030.. when MDR2 TT = 2

    gdc.py <lists.bin> <vram.bin> <vram base hex> <out prefix> [--upto <n>] [--only <n>] [--swap8]

Colour: 16 bits a pixel = 1-5-5-5 (bit 15 alpha), 8 bits a pixel = an index (written out grey).
"""
import struct, sys, zlib

R_MDR0, R_MDR2, R_MDR3, R_MDR4 = 0x108, 0x10A, 0x10B, 0x10C
R_FBR, R_XRES, R_TBR = 0x110, 0x111, 0x113
R_CXMIN, R_CXMAX, R_CYMIN, R_CYMAX, R_TXS, R_ABR = 0x115, 0x116, 0x117, 0x118, 0x119, 0x11D
R_FC, R_BC, R_ALF, R_TBC = 0x120, 0x121, 0x122, 0x125


def s32(v): return v - (1 << 32) if v & 0x80000000 else v


class Gdc(object):
    def __init__(self, mem, base, swap8=False):
        self.m, self.base, self.reg, self.swap8 = mem, base, {}, swap8
        self.frames = {}                                      # frame buffer address -> (stride, bytes a pixel, lowest y, highest y drawn)
        self.vbase = 0; self.stats = {}; self.targets = {}                    # commands by type and frame buffer

    # memory: self.m is a bytearray of the graphics memory starting at self.base (controller address 0)
    def r(self, i): return self.reg.get(i, 0)
    def bpp(self): return 2 if (self.r(R_MDR0) >> 15) & 3 else 1
    def note(self, fb, stride, bpp, y0, y1):
        f = self.frames.get(fb)
        self.frames[fb] = (stride, bpp, min(y0, f[2]) if f else y0, max(y1, f[3]) if f else y1)
    def absa(self, a): return a + self.vbase if a < self.vbase else a      # the BMW F3x lists give copy addresses without the memory's base (50000000)
    def get(self, a, bpp):
        return self.m[a] if bpp == 1 else self.m[a] | self.m[a + 1] << 8
    def put(self, a, bpp, v):
        if a < 0 or a + bpp > len(self.m): return
        self.m[a] = v & 0xFF
        if bpp == 2: self.m[a + 1] = (v >> 8) & 0xFF

    def clip(self):
        on = self.r(R_MDR0)
        x0, x1 = (self.r(R_CXMIN), self.r(R_CXMAX)) if on & 0x100 else (0, self.r(R_XRES) - 1)
        y0, y1 = (self.r(R_CYMIN), self.r(R_CYMAX)) if on & 0x200 else (0, 0xFFF)
        return x0, x1, y0, y1

    def run(self, words):
        i = 0; n = len(words)
        while i < n:
            w = words[i]; t, c, lo = w >> 24, (w >> 16) & 0xFF, w & 0xFFFF
            if t != 0xF1 and t < 0xF0: k_ = '%02X to %08X' % (t, self.r(R_FBR)); self.targets[k_] = self.targets.get(k_, 0) + 1
            self.stats['%02X/%02X' % (t, c) if t != 0xF1 else 'F1'] = self.stats.get('%02X/%02X' % (t, c) if t != 0xF1 else 'F1', 0) + 1
            if t == 0xF1:
                for k in range(c): self.reg[lo + k] = words[i + 1 + k]
                i += 1 + c
            elif t == 0xF0 and c == 0xE1:                        # the polygon's end: filled (even-odd) in the foreground colour
                self.polygon(getattr(self, 'poly', [])); self.poly = None; i += 1
            elif t in (0xF0, 0xFD, 0xFC, 0xFF): i += 1
            elif t in (0x70, 0x06):                              # polygon vertices (X, Y in 16.16): 70/E0 begins, the others follow
                if t == 0x70 and c == 0xE0: self.poly = []
                if getattr(self, 'poly', None) is not None: self.poly.append((s32(words[i + 1]) / 65536.0, s32(words[i + 2]) / 65536.0))
                i += 3
            elif t in (0x72, 0x03):                              # a line strip (the polygon's outline): 72 = first point, 03 = line to
                pt = (s32(words[i + 1]) / 65536.0, s32(words[i + 2]) / 65536.0)
                if t == 0x03 and getattr(self, 'pen', None): self.line(self.pen, pt)
                self.pen = pt; i += 3
            elif t == 0x09:
                if c == 0x41: self.fill(words[i + 1], words[i + 2])
                i += 3
            elif t == 0x0B:
                self.bitmap(c, words[i + 1], words[i + 2], words[i + 3:i + 1 + lo]); i += 1 + lo
            elif t == 0x11: i += 1 + lo
            elif t == 0x0D:
                fb, st = self.r(R_FBR), self.r(R_XRES)
                self.copy(fb, st, words[i + 1], fb, st, words[i + 2], words[i + 3], c); i += 4
            elif t == 0x0F:
                p = words[i + 1:i + 8]; self.copy(p[0], p[1], p[2], p[3], p[4], p[5], p[6], c); i += 8
            elif t == 0x1F:
                self.blend(words[i + 1:i + 8]); i += 8
            elif t == 0x13: i += 6
            elif t == 0x05:
                self.trap(c, [s32(x) for x in words[i + 1:i + 10]]); i += 10
            else:
                return 'stopped at word %d: %08X (type %02X)' % (i, w, t)
        return None

    def polygon(self, pts):
        if len(pts) < 3: return
        fb, st, bpp = self.r(R_FBR), self.r(R_XRES), self.bpp(); c = self.r(R_FC)
        cx0, cx1, cy0, cy1 = self.clip()
        ys = [p[1] for p in pts]
        for y in range(max(int(min(ys)), cy0), min(int(max(ys)) + 1, cy1 + 1)):
            yc = y + 0.5; xs = []
            for k in range(len(pts)):
                (xa, ya), (xb, yb) = pts[k], pts[(k + 1) % len(pts)]
                if (ya <= yc) != (yb <= yc): xs.append(xa + (yc - ya) * (xb - xa) / (yb - ya))
            xs.sort()
            for k in range(0, len(xs) - 1, 2):
                for x in range(max(int(xs[k] + 0.5), cx0), min(int(xs[k + 1] + 0.5), cx1 + 1)): self.put(fb + (y * st + x) * bpp, bpp, c)
        self.note(fb, st, bpp, int(min(ys)), int(max(ys)))

    def line(self, a, b):
        fb, st, bpp = self.r(R_FBR), self.r(R_XRES), self.bpp(); c = self.r(R_FC)
        cx0, cx1, cy0, cy1 = self.clip()
        n = int(max(abs(b[0] - a[0]), abs(b[1] - a[1]))) + 1
        for k in range(n + 1):
            x = int(a[0] + (b[0] - a[0]) * k / n); y = int(a[1] + (b[1] - a[1]) * k / n)
            if cx0 <= x <= cx1 and cy0 <= y <= cy1: self.put(fb + (y * st + x) * bpp, bpp, c)

    def fill(self, yx, hw):
        y, x, h, w = yx >> 16, yx & 0xFFFF, hw >> 16, hw & 0xFFFF
        fb, st, bpp = self.r(R_FBR), self.r(R_XRES), self.bpp(); c = self.r(R_FC)
        row = (bytes([c & 0xFF]) if bpp == 1 else bytes([c & 0xFF, (c >> 8) & 0xFF])) * w
        for j in range(h):
            a = fb + ((y + j) * st + x) * bpp
            if 0 <= a and a + len(row) <= len(self.m): self.m[a:a + len(row)] = row
        self.note(fb, st, bpp, y, y + h - 1)

    def bitmap(self, c, yx, hw, pat):
        y, x, h, w = yx >> 16, yx & 0xFFFF, hw >> 16, hw & 0xFFFF
        fb, st, bpp = self.r(R_FBR), self.r(R_XRES), self.bpp()
        if c == 0x43:                                        # one bit a pixel: 1 = foreground colour, 0 left as it is
            wpl = (w + 31) // 32
            for j in range(h):
                for k in range(w):
                    if pat[j * wpl + k // 32] >> (31 - k % 32) & 1: self.put(fb + ((y + j) * st + x + k) * bpp, bpp, self.r(R_FC))
        else:
            per = 4 // bpp                                   # the pixels follow one another without padding between lines
            for j in range(h):
                for k in range(w):
                    n_ = j * w + k
                    if n_ // per >= len(pat): break
                    v = pat[n_ // per]; q = n_ % per
                    if bpp == 1: v = (v >> (8 * (q if not self.swap8 else 3 - q))) & 0xFF
                    else: v = (v >> (16 * q)) & 0xFFFF
                    self.put(fb + ((y + j) * st + x + k) * bpp, bpp, v)
        self.note(fb, st, bpp, y, y + h - 1)

    def copy(self, sa, ss, syx, da, ds, dyx, hw, c):
        sy, sx, dy, dx, h, w = syx >> 16, syx & 0xFFFF, dyx >> 16, dyx & 0xFFFF, hw >> 16, hw & 0xFFFF
        sa, da = self.absa(sa), self.absa(da)
        bpp = self.bpp(); te = self.r(R_MDR4) & 2; key = self.r(R_BC) & (0xFF if bpp == 1 else 0x7FFF)
        rows = [bytes(self.m[sa + ((sy + j) * ss + sx) * bpp:sa + ((sy + j) * ss + sx + w) * bpp]) for j in range(h)]
        for j in range(h):
            a = da + ((dy + j) * ds + dx) * bpp
            if te:
                for k in range(w):
                    v = rows[j][k] if bpp == 1 else rows[j][2 * k] | rows[j][2 * k + 1] << 8
                    if (v & (0xFF if bpp == 1 else 0x7FFF)) != key: self.put(a + k * bpp, bpp, v)
            elif 0 <= a and a + len(rows[j]) <= len(self.m): self.m[a:a + len(rows[j])] = rows[j]
        self.note(da, ds, bpp, dy, dy + h - 1)

    def blend(self, p):
        sa, ss, syx, bs, byx, dyx, hw = p
        sy, sx, by, bx, dy, dx, h, w = syx >> 16, syx & 0xFFFF, byx >> 16, byx & 0xFFFF, dyx >> 16, dyx & 0xFFFF, hw >> 16, hw & 0xFFFF
        fb, st, ab = self.r(R_FBR), self.r(R_XRES), self.r(R_ABR)
        sa, ab = self.absa(sa), self.absa(ab)
        for j in range(h):
            for k in range(w):
                a = self.m[ab + (by + j) * bs + bx + k]
                s = self.get(sa + ((sy + j) * ss + sx + k) * 2, 2); da = fb + ((dy + j) * st + dx + k) * 2
                if a >= 255: self.put(da, 2, s)
                elif a:
                    d = self.get(da, 2); o = 0
                    for sh in (10, 5, 0):
                        o |= ((((s >> sh) & 31) * a + ((d >> sh) & 31) * (255 - a)) // 255) << sh
                    self.put(da, 2, o | (s & 0x8000))
        self.note(fb, st, 2, dy, dy + h - 1)

    def trap(self, c, p):
        ys, xs, dxdy, xus, dxudy, xls, dxldy, usn, lsn = p
        fb, st, bpp = self.r(R_FBR), self.r(R_XRES), self.bpp()
        cx0, cx1, cy0, cy1 = self.clip()
        md2, md3 = self.r(R_MDR2), self.r(R_MDR3)
        tex = (md2 >> 28) & 3 == 2; blendm = (md2 >> 7) & 3 == 1; alf = self.r(R_ALF) & 0xFF
        if tex:
            tb = self.r(R_TBR); txs = self.r(R_TXS); tw, th = txs & 0x1FFF, (txs >> 16) & 0x1FFF
            S = [s32(self.r(0x30 + k)) for k in range(9)]
            wrap_s, wrap_t = (md3 >> 10) & 3, (md3 >> 8) & 3
        y0 = ys >> 16; xe0 = xs
        fc = self.r(R_FC)
        lines = (usn >> 16) + (lsn >> 16)
        for i in range(lines):
            y = y0 + i
            xa = xs + dxdy * i
            xb = xus + dxudy * i if i < (usn >> 16) else xls + dxldy * (i - (usn >> 16))
            lo, hi = (xa, xb) if xa <= xb else (xb, xa)
            x0, x1 = (lo + 0xFFFF) >> 16, (hi + 0xFFFF) >> 16
            if y < cy0 or y > cy1: continue
            x0 = max(x0, cx0); x1 = min(x1, cx1 + 1)
            for x in range(x0, x1):
                if tex:
                    dx_ = abs((x << 16) - xa); dy_ = i         # start values and d/dy run along the start edge, d/dx counts pixels away from it
                    s_ = (S[0] + ((S[1] * dx_) >> 16) + S[2] * dy_) >> 16
                    t_ = (S[3] + ((S[4] * dx_) >> 16) + S[5] * dy_) >> 16
                    if not 0 <= s_ < tw:
                        if wrap_s == 0: s_ %= tw
                        elif wrap_s == 1: s_ = min(max(s_, 0), tw - 1)
                        else: continue
                    if not 0 <= t_ < th:
                        if wrap_t == 0: t_ %= th
                        elif wrap_t == 1: t_ = min(max(t_, 0), th - 1)
                        else: continue
                    v = self.get(tb + (t_ * tw + s_) * 2, 2)
                else: v = fc
                a = fb + (y * st + x) * bpp
                if blendm and bpp == 2 and alf < 255:
                    d = self.get(a, 2); o = 0
                    for sh in (10, 5, 0):
                        o |= ((((v >> sh) & 31) * alf + ((d >> sh) & 31) * (255 - alf)) // 255) << sh
                    v = o
                self.put(a, bpp, v)
        self.note(fb, st, bpp, y0, y0 + lines - 1)

    def image(self, fb, stride, bpp, height):
        """(width, height, RGB bytes) of a frame buffer"""
        out = bytearray()
        for y in range(height):
            row = self.m[fb + y * stride * bpp:fb + (y + 1) * stride * bpp]
            if bpp == 1:
                for b in row: out += bytes((b, b, b))
            else:
                for k in range(0, len(row), 2):
                    p = row[k] | row[k + 1] << 8
                    out += bytes((((p >> 10) & 31) * 255 // 31, ((p >> 5) & 31) * 255 // 31, (p & 31) * 255 // 31))
        return stride, height, bytes(out)


def png(path, w, h, rgb):
    def chunk(t, d): return struct.pack('>I', len(d)) + t + d + struct.pack('>I', zlib.crc32(t + d) & 0xFFFFFFFF)
    raw = b''.join(b'\0' + rgb[y * w * 3:(y + 1) * w * 3] for y in range(h))
    open(path, 'wb').write(b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 2, 0, 0, 0)) + chunk(b'IDAT', zlib.compress(raw, 6)) + chunk(b'IEND', b''))


def read_lists(path):
    d = open(path, 'rb').read(); o = 0
    while o + 12 <= len(d):
        b, a, n = struct.unpack('<3I', d[o:o + 12]); yield b, a, struct.unpack('<%dI' % n, d[o + 12:o + 12 + 4 * n]); o += 12 + 4 * n


if __name__ == '__main__':
    a = sys.argv[1:]
    if len(a) < 4: sys.exit(__doc__)
    upto = int(a[a.index('--upto') + 1]) if '--upto' in a else None
    only = int(a[a.index('--only') + 1]) if '--only' in a else None
    vbase = int(a[2], 16)
    mem = bytearray(vbase) + bytearray(open(a[1], 'rb').read())      # controller address = index
    g = Gdc(mem, 0, swap8='--swap8' in a)
    g.vbase = vbase
    for k, (blk, adr, words) in enumerate(read_lists(a[0])):
        if upto is not None and k > upto: break
        if only is not None and k != only:
            for i_ in (): pass
        err = g.run(words) if only is None or k == only else None
        print('list %d (block %d, %d words)%s' % (k, blk, len(words), ': ' + err if err else ''))
    print('commands:', g.stats)
    print('targets:', ', '.join('%s x%d' % kv for kv in sorted(g.targets.items())))
    for fb, (st, bpp, y0, y1) in sorted(g.frames.items()):
        w, h, rgb = g.image(fb, st, bpp, y1 + 1)
        name = '%s_%08X.png' % (a[3], fb); png(name, w, h, rgb)
        print('frame buffer %08X: %d x %d, %d bits a pixel -> %s' % (fb, w, h, 8 * bpp, name))
