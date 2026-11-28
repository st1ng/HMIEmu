#!/usr/bin/env python3
"""pip_frames.py <out file> [<picture> ...] [--plane hud|cluster] [--full] [--count N] [--order bgra|rgba]:
the head unit's picture-in-picture video for a G30 "IC High" cluster as raw pictures for the board model's video input
(MINIDIG_CAPTURE=<out file>, boards/qemu/minidig.c). The link carries 1152 x 480 pixels of 3 bytes; the cluster's
software takes each line's 3456 bytes as 864 pixels of 4 bytes (blue, green, red, alpha - the picture is blended over
the cluster's own drawing) and uses the capture buffer as a texture of 864 x 480. Of that it shows the top left part: 620 x 313
in the instrument display (in place of the right dial), 277 x 160 in the head-up display (the sizes the cluster names in its
"new display sink" notification). A given picture is scaled to that part (--full: to the whole 864 x 480).
The first pixels of every frame carry what the cluster's software reads from the buffer's start (graphics unit,
HmiAppletRicDisplaySinkMetaData_Cbk at 0042AD06 and the compare task at 001B4D2C; the values of bytes 5, 7, 18, 19 are the
car's own, from NBT-AAD's pull request 232, src/cluster/profiles/g30.hpp):
  0..1   frame number, high byte first: the cluster takes a frame as new only if it differs from the last one's
  2      animation state      3  mode changed
  4      display plane: 0 = head-up display, 1 = instrument display; a frame for the other one is not shown
  5      day / night (the car: 1 in the head-up display's frames, 0 in the others)
  6      FDS mode             7  content type (the car: 1)
  8..15  the "predicted mode": frame number, reserved, mode changed, display plane, day / night switch, FDS mode, content type
  16..23 reserved (the car: 0F A1 at 18 for the head-up display's map, 0F A2 for the instrument display's)
  24..25 CRC, 26..27 check sum (the cluster's software only prints them; left 0 here)
With no picture a test card is made (a grid every 64 pixels with its coordinates, a half transparent patch), --count of
them (default 4) so that the frame number moves."""
import sys, struct
from PIL import Image, ImageDraw
a = sys.argv[1:]
def opt(n, d):
    if n in a: i = a.index(n); v = a[i + 1]; del a[i:i + 2]; return v
    return d
plane = {'hud': 0, 'cluster': 1}[opt('--plane', 'cluster')]; W, H = 864, 480; PW, PH = ((277, 160), (620, 313))[plane]
full = '--full' in a
if full: a.remove('--full')
count = int(opt('--count', '4')); order = opt('--order', 'bgra'); out = a[0]; pics = a[1:]
def card(k):
    im = Image.new('RGBA', (W, H)); d = ImageDraw.Draw(im)
    for x in range(0, W, 8):
        d.rectangle([x, 0, x + 7, H], fill=(40 + 150 * x // W, 60, 190 - 150 * x // W, 255))
    for x in range(0, W, 64):
        d.line([x, 0, x, H], fill=(255, 255, 255))
        for y in range(0, H, 64): d.text((x + 3, y + 3), '%d,%d' % (x, y), fill=(255, 255, 0))
    for y in range(0, H, 64): d.line([0, y, W, y], fill=(255, 255, 255))
    d.rectangle([0, H - 24, 95, H - 1], fill=(255, 0, 0)); d.rectangle([96, H - 24, 191, H - 1], fill=(0, 255, 0)); d.rectangle([192, H - 24, 287, H - 1], fill=(0, 0, 255))
    d.text((300, H - 20), 'red green blue   picture %d' % k, fill=(255, 255, 255))
    d.rectangle([W - 200, 80, W - 40, 200], fill=(255, 255, 255, 96)); d.text((W - 190, 90), 'alpha 96', fill=(0, 0, 0, 255))
    return im
def fit(p):
    im = Image.open(p).convert('RGBA')
    if full: return im.resize((W, H))
    o = Image.new('RGBA', (W, H), (0, 0, 0, 0)); o.paste(im.resize((PW, PH)), (0, 0)); return o
ims = [fit(p) for p in pics] or [card(k) for k in range(count)]
with open(out, 'wb') as f:
    for k, im in enumerate(ims):
        if order == 'bgra': r, g, b, al = im.split(); im = Image.merge('RGBA', (b, g, r, al))
        raw = bytearray(im.tobytes()); n = k + 1
        raw[:28] = struct.pack('>HBBBBBB', n, 0, 0, plane, 1 - plane, 0, 1) + bytes(10) + bytes([0x0F, 0xA1 + plane]) + bytes(8)
        f.write(raw)
print('%d pictures of %d x %d for the %s in %s' % (len(ims), W, H, 'head-up display' if plane == 0 else 'instrument display', out))
