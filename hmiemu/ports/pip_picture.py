"""The picture a head unit sends to a G-series cluster's picture-in-picture input, drawn here with Pillow (docs/INTERFACE.md, `bridge livi --video`).

A frame for the `video` port is 864 x 480 pixels of 4 bytes (blue, green, red, alpha; the cluster blends it over its own drawing, so what is
transparent shows the cluster's picture, and in the head-up display black is nothing). The first 28 bytes of the frame (row 0) are a header
that the cluster's software reads (docs/PORTS.md, section 6; facts as in hmiemu/ports/pip_frames.py):
  0..1   frame number, high byte first: a frame counts as new only if it differs from the last one's
  4      display: 0 = head-up display, 1 = instrument display (a frame for the other one is not shown)
  5      day / night (1 in the head-up display's frames, 0 in the others)
  7      content type 1
  18..19 0F A1 (head-up display) or 0F A2 (instrument display)
  all other bytes 0 (checksums are not checked by this version of the cluster's software)
The picture starts at row 1, top left: 277 x 160 for the head-up display, 620 x 313 for the instrument display (the sizes the IC High asks for; the picture is drawn at the size a cluster names in its request).

The picture is a manoeuvre pictogram (the cluster's direction vocabulary of hmiemu/guidance.py's writer: 1 straight, 2 half left, 3 half right,
4 tight left, 5 tight right, 6 left, 7 right, 8 and 9 U-turn, 10 destination, 14 and 15 roundabout, 25 to 33 ramps and lane changes), the distance
with its unit and the road: our own drawing, no vendor artwork. In the head-up display only the pictogram is drawn (the cluster's own widgets draw the road
and the distance there, and a changing text would be seen on top of its older states: the head-up display's picture is not cleared between frames in
the emulation)."""
import struct

W, H = 864, 480
SIZES = {0: (277, 160), 1: (620, 313)}
UNIT_TEXT = {0: 'km', 1: 'mi', 3: 'm', 4: 'yd', 5: 'ft'}


def header(n, plane):
    return struct.pack('>HBBBBBB', n & 0xFFFF, 0, 0, plane, 1 - plane, 0, 1) + bytes(10) + bytes([0x0F, 0xA1 + plane]) + bytes(8)


# a pictogram is a list of strokes in a 100 x 100 box; the last point of a stroke gets an arrow head unless it is a closed shape
def strokes(direction):
    s = 50                                                     # the way in: from the bottom up to the junction
    d = direction
    if d == 1 or d in (28, 29, 25, 26, 32, 33):
        shift = {32: -22, 33: 22}.get(d, 0)
        return [[(50 - shift // 2, 92), (50 - shift // 2, 70), (50 + shift // 2, 30), (50 + shift // 2, 8)]] if shift else [[(50, 92), (50, 8)]]
    turns = {2: (14, 22), 3: (86, 22), 4: (16, 74), 5: (84, 74), 6: (10, 52), 7: (90, 52)}
    if d in turns:
        ex, ey = turns[d]; cy = 56 if d in (6, 7) else 52 if d in (4, 5) else 52
        return [[(50, 92), (50, cy), (ex, ey)]]
    if d in (8, 9):
        left = d == 8
        a, b = (68, 32) if left else (32, 68)
        return [[(a, 92), (a, 40), (50, 14), (b, 40), (b, 72)]]
    if d in (14, 15):
        return [('plain', [(50, 92), (50, 74)]), 'ring', [(64, 34), (80, 12)]]
    return [[(50, 92), (50, 8)]]


def render(direction, dist_text, road, plane, font_path=None, size=None):
    """a PIL RGBA picture of the size the cluster asked for (plane 0 or 1; `size`: the width and height it named, else the plane's usual size)"""
    from PIL import Image, ImageDraw, ImageFont
    pw, ph = size or SIZES[plane]; im = Image.new('RGBA', (pw, ph), (0, 0, 0, 0)); d = ImageDraw.Draw(im)
    white = (255, 255, 255, 255)
    text = plane == 1                                          # the head-up display draws the road and the distance itself: only the pictogram there
    box = int(ph * 0.86); ox, oy = (int(ph * 0.04), int(ph * 0.06)) if text else ((pw - int(ph * 0.86)) // 2, int(ph * 0.06))
    def P(p): return (ox + p[0] * box / 100.0, oy + p[1] * box / 100.0)
    lw = max(4, box // 9)
    if direction == 10:                                        # destination: a chequered flag
        x0, y0, x1, y1 = [int(v) for v in (*P((30, 14)), *P((82, 56)))]; c = max(3, (x1 - x0) // 4)
        for i in range(4):
            for j in range(3):
                if (i + j) % 2 == 0: d.rectangle([x0 + i * c, y0 + j * c, x0 + (i + 1) * c - 1, y0 + (j + 1) * c - 1], fill=white)
        d.line([P((30, 14)), P((30, 92))], fill=white, width=lw // 2 + 1)
    else:
        for st in strokes(direction):
            if st == 'ring':
                cx, cy = P((50, 48)); r = box * 0.26; d.ellipse([cx - r, cy - r, cx + r, cy + r], outline=white, width=lw // 2 + 1)
                continue
            head = not (isinstance(st, tuple) and st[0] == 'plain'); st = st[1] if isinstance(st, tuple) else st
            pts = [P(p) for p in st]; d.line(pts, fill=white, width=lw, joint='curve')
            for p in pts[1:-1]: d.ellipse([p[0] - lw / 2, p[1] - lw / 2, p[0] + lw / 2, p[1] + lw / 2], fill=white)
            if not head: continue
            (x0, y0), (x1, y1) = pts[-2], pts[-1]; dx, dy = x1 - x0, y1 - y0; n = (dx * dx + dy * dy) ** 0.5 or 1.0; ux, uy = dx / n, dy / n
            hl = lw * 2.4; hw = lw * 1.6                       # arrow head: a triangle on the end of the last segment
            bx, by = x1 - ux * hl, y1 - uy * hl
            d.polygon([(x1 + ux * lw * 0.4, y1 + uy * lw * 0.4), (bx - uy * hw, by + ux * hw), (bx + uy * hw, by - ux * hw)], fill=white)
    if not text: return im
    big = ImageFont.load_default(size=max(14, int(ph * 0.24))); small = ImageFont.load_default(size=max(10, int(ph * 0.12)))
    tx = int(ph * 0.94)
    d.text((tx, int(ph * 0.20)), dist_text, font=big, fill=white)
    r = road or ''
    while r and d.textlength(r, font=small) > pw - tx - 4: r = r[:-1]
    d.text((tx, int(ph * 0.58)), r, font=small, fill=white)
    return im


def frame(im, n, plane):
    """the 864 x 480 BGRA frame (bytes): the picture at row 1, top left, the header in row 0"""
    from PIL import Image
    canvas = Image.new('RGBA', (W, H), (0, 0, 0, 0)); canvas.paste(im, (0, 1))
    r, g, b, a = canvas.split(); raw = bytearray(Image.merge('RGBA', (b, g, r, a)).tobytes())
    raw[:28] = header(n, plane)
    return bytes(raw)


def pieces(raw, n, w=W, h=H, size=8192):
    """the datagrams of INTERFACE.md's video port for one frame"""
    for off in range(0, len(raw), size):
        yield struct.pack('>IIII', w, h, n, off) + raw[off:off + size]


class VideoFeed:
    """Sends frames to the run's video port: when the manoeuvre or the display changed, and at least once a second while guiding (a frame
    counts as new only with a new number); one transparent frame when guidance ends. Nothing goes out before the cluster has asked for a
    picture (request())."""

    def __init__(self, port):
        import socket
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); self.port = port
        self.n = 0; self.plane = 0; self.size = SIZES[0]; self.requested = False; self.sig = None; self.at = 0.0; self.frames = 0

    def request(self, selection, width=None, height=None):
        """the cluster asks for a picture for a display (selection) of a size: the size it names is drawn when it fits the frame (the IC High asks
        for 620 x 313 and 277 x 160, the Supra's cluster for 460 x 237), else the display's usual size"""
        self.plane = selection if selection in SIZES else 0; self.requested = True; self.sig = None
        fits = isinstance(width, int) and isinstance(height, int) and 16 <= width <= W and 16 <= height <= H - 1
        self.size = (width, height) if fits else SIZES[self.plane]

    def update(self, man, now):
        """man: the guidance writer's conversion dict(dir, unit, dist, road), or None when not guiding; True when a frame went out"""
        if not self.requested: return False
        sig = None if man is None else (man['dir'], self.plane, self.size) if self.plane == 0 else (man['dir'], man['dist'], man['unit'], man['road'], self.plane, self.size)
        if sig == self.sig and (sig is None or now - self.at < 1.0): return False
        if sig is None and self.sig is None: return False
        self.n = self.n % 0xFFFF + 1
        if man is None:
            from PIL import Image
            im = Image.new('RGBA', self.size, (0, 0, 0, 0))
        else:
            im = render(man['dir'], ('%s %s' % (man['dist'], UNIT_TEXT.get(man['unit'], ''))).strip(), man['road'], self.plane, size=self.size)
        self._emit(frame(im, self.n, self.plane))
        self.sig = sig; self.at = now; self.frames += 1
        return True

    def _emit(self, raw):
        import time
        for i, piece in enumerate(pieces(raw, self.n)):
            self.sock.sendto(piece, ('127.0.0.1', self.port))
            if i % 24 == 23: time.sleep(0.002)                 # a frame is 1.6 MB: do not fill the receiver's buffer in one burst

    def send_picture(self, pic, w, h, now):
        """pic: w x h x 4 bytes BGRA (an opaque picture, for example the phone's cluster map); put at row 1, top left, under the header;
        True when a frame went out (nothing before the cluster has asked)"""
        if not self.requested or len(pic) != w * h * 4 or w > W or h > H - 1: return False
        self.n = self.n % 0xFFFF + 1
        canvas = bytearray(W * H * 4)
        for y in range(h): canvas[(y + 1) * W * 4:(y + 1) * W * 4 + w * 4] = pic[y * w * 4:(y + 1) * w * 4]
        canvas[:28] = header(self.n, self.plane)
        self._emit(bytes(canvas)); self.sig = None; self.at = now; self.frames += 1
        return True
