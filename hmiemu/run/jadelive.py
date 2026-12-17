#!/usr/bin/env python3
"""jadelive.py <lists.bin> <vram.bin> <vram base hex> <frames dir> <display>=<buffer hex>[/<buffer hex>][+<layer hex>][:<rows>] ...: pictures of a running QEMU
board minijade (boards/qemu/minijade.c) while it runs, for `run` (hmiemu/run_cmd.py FrJadeRun).

The board does not draw: it logs the display lists the software hands the graphics controller (JADE_GDCLOG, records of u32 virtual time in
microseconds, u32 address, u32 count, the words) and writes the graphics memory out every JADE_DUMP_MS of virtual time (JADE_DUMP, with the
dump's virtual time in microseconds in <vram.bin>.at). gdc.py draws the lists into a copy of that memory. Here one copy is kept for the whole
run: each new dump is laid into it except where the lists have drawn (the memory the board holds there was never drawn; the software's own
data, such as glyphs and pictures it writes, comes from the dump), then the lists up to the dump's time are carried out, and each display's
buffer is written as <frames dir>/<display>_<n>.png. A display with two buffers (double buffering) shows the one drawn last.

+<layer hex>: a second layer (16 bits a pixel) laid over the display, its lit pixels in front (the BMW 6WA HUD's picture layer).
<rows>: only that many rows of the buffer are written. Runs until SIGTERM."""
import os
import signal
import struct
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from gdc import Gdc, png  # noqa: E402


def parse_display(s):
    name, _, r = s.partition('='); bufs, _, rows = r.partition(':'); bufs, _, over = bufs.partition('+')
    return name, [int(b, 16) for b in bufs.split('/')], int(rows) if rows else None, int(over, 16) if over else None


class Live:
    def __init__(self, lists, vram, vbase, out, displays):
        self.lists, self.vram, self.vbase, self.out, self.disp = lists, vram, vbase, out, displays
        self.mem = None; self.g = None; self.off = 0; self.pending = None; self.dump_mtime = None; self.at = -1
        self.last = {}; self.k = 0; self.n = 0; self.written = {}

    def _note(self, fb, stride, bpp, y0, y1):                 # which buffer was drawn last
        Gdc.note(self.g, fb, stride, bpp, y0, y1); self.last[fb] = self.k

    def load_dump(self):
        """a new dump (and its time): True when one was taken"""
        try:
            st = os.stat(self.vram); at = int(open(self.vram + '.at').read().split()[0])
        except (OSError, ValueError, IndexError): return False
        if self.dump_mtime == st.st_mtime_ns and at == self.at: return False
        try: d = open(self.vram, 'rb').read()
        except OSError: return False
        if self.mem is None:
            self.mem = bytearray(self.vbase + len(d)); self.mem[self.vbase:] = d       # (the zero pages below the base are never touched)
            self.g = Gdc(self.mem, 0); self.g.vbase = self.vbase; self.g.note = self._note
        else:
            keep = sorted((fb, fb + (y1 + 1) * st_ * bpp) for fb, (st_, bpp, _y0, y1) in self.g.frames.items())
            pos = self.vbase
            for a, b in keep + [(self.vbase + len(d), self.vbase + len(d))]:
                if a > pos: self.mem[pos:a] = d[pos - self.vbase:a - self.vbase]
                pos = max(pos, b)
        self.dump_mtime = st.st_mtime_ns; self.at = at
        return True

    def run_lists(self):
        """the lists logged up to the dump's time: True when any was carried out"""
        try: f = open(self.lists, 'rb')
        except OSError: return False
        did = False
        with f:
            f.seek(self.off)
            while True:
                if self.pending is None:
                    h = f.read(12)
                    if len(h) < 12: break
                    t, a, cnt = struct.unpack('<3I', h); w = f.read(4 * cnt)
                    if len(w) < 4 * cnt: break
                    self.pending = (t, struct.unpack('<%dI' % cnt, w), 12 + 4 * cnt)
                t, words, size = self.pending
                if t > self.at: break
                self.k += 1; self.g.run(words); self.off += size; self.pending = None; did = True
                f.seek(self.off)
        return did

    def image(self, fb, stride, bpp, height):
        return self.g.image(fb, stride, bpp, height)

    def write(self):
        self.n += 1
        for name, bufs, rows, over in self.disp:
            fb = max(bufs, key=lambda b: self.last.get(b, -1))
            if fb not in self.g.frames: continue
            st, bpp, _y0, y1 = self.g.frames[fb]
            h = rows or (y1 + 1)
            w, h, rgb = self.image(fb, st, bpp, h)
            if over is not None and over in self.g.frames:        # a picture layer laid over the display (BMW 6WA HUD): its lit pixels win
                ost, obpp = self.g.frames[over][:2]; ow, _oh, orgb = self.g.image(over, ost, obpp, h)
                if ow == w:
                    out = bytearray(rgb)
                    for i in range(0, len(orgb), 3):
                        if max(orgb[i], orgb[i + 1], orgb[i + 2]) > 24: out[i:i + 3] = orgb[i:i + 3]
                    rgb = bytes(out)
            key = (fb, hash(rgb))
            if self.written.get(name) == key: continue
            self.written[name] = key
            p = os.path.join(self.out, '%s_%06d.png' % (name, self.n))
            png(p + '.tmp', w, h, rgb); os.replace(p + '.tmp', p)


def main(argv, renderer=Live):
    if len(argv) < 5: sys.exit(__doc__)
    lv = renderer(argv[0], argv[1], int(argv[2], 16), argv[3], [parse_display(x) for x in argv[4:]])
    stop = []
    signal.signal(signal.SIGTERM, lambda *a: stop.append(1))
    while not stop:
        if lv.load_dump() and (lv.run_lists() or lv.n == 0): lv.write()
        time.sleep(0.2)


if __name__ == '__main__':
    main(sys.argv[1:])
