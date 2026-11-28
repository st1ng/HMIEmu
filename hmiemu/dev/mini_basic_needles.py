#!/usr/bin/env python3
"""Developer tool for the family mini-f5x-basic: reads the log of a frrun run made with HUD_PORTLOG=<file> (the writes to the stepper-motor controllers
0x200..0x22F) and draws the last drive values of the four coil pairs as small dials: the angle of each dial is atan2(PWC1x, PWC2x) of the two coil
compare values (10-bit), which is the needle's position inside one quadrant (the quadrant bits were not decoded). Our own drawing, no vendor artwork.
Usage: mini_basic_needles.py <portlog> <out.png>"""
import math, sys
from PIL import Image, ImageDraw

def last_values(path):
    st = {}
    for l in open(path):
        t, a, v = l.split(); a = int(a, 16)
        if 0x200 <= a < 0x230: st[a] = int(v, 16)
    return st

def main():
    st = last_values(sys.argv[1]); w16 = lambda a: st.get(a, 0) << 8 | st.get(a + 1, 0)
    img = Image.new('RGB', (4 * 150, 190), (20, 20, 24)); d = ImageDraw.Draw(img)
    for i in range(4):
        base = 0x200 + 8 * i; c2, c1 = w16(base), w16(base + 2)
        cx, cy = 75 + 150 * i, 100; ang = math.atan2(c1, c2)
        d.arc((cx - 60, cy - 60, cx + 60, cy + 60), 270, 360, fill=(90, 90, 100))
        d.line((cx, cy, cx + 55 * math.cos(ang), cy - 55 * math.sin(ang)), fill=(255, 140, 0), width=3)
        d.text((cx - 55, 20), 'motor %d' % i, fill=(220, 220, 220)); d.text((cx - 55, 160), 'coil %d / %d' % (c2, c1), fill=(220, 220, 220))
    img.save(sys.argv[2])

if __name__ == '__main__': main()
