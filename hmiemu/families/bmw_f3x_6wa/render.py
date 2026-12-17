"""No-HUD 6WA. The picture and the text have independent pairs of buffers."""
from pathlib import Path
import sys

if __name__ == '__main__':
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from hmiemu.run import jadelive

PICTURES = (0x50132000, 0x50164000)


def composite(text, picture):
    """Combine the intensity plane and opaque RGB555 pixels. The cleared colour is 0x8001."""
    if len(picture) * 3 != len(text) * 2: return text  # incomplete layer
    rgb = bytearray(text)
    for i, (lo, hi) in enumerate(zip(picture[::2], picture[1::2])):
        if hi < 128 or (hi == 128 and lo == 1): continue
        p = (hi << 8) | lo
        rgb[3*i:3*i+3] = bytes(((p >> 10 & 31) * 255 // 31, (p >> 5 & 31) * 255 // 31, (p & 31) * 255 // 31))
    return bytes(rgb)


class Cluster(jadelive.Live):
    def image(self, fb, stride, bpp, height):
        w, h, text = super().image(fb, stride, bpp, height)
        addr = max(PICTURES, key=lambda a: self.last.get(a, -1))
        if self.g.frames.get(addr, ())[:2] != (w, 2): return w, h, text
        return w, h, composite(text, self.mem[addr:addr + w*h*2])


if __name__ == '__main__':
    jadelive.main(sys.argv[1:], Cluster)
