#!/usr/bin/env python3
"""vpu_frames.py <file> <store>: decodes every VP8 clip (IVF stream, "DKIF") found in <file> with ffmpeg and writes the
pictures to <store> for the video unit of QEMU's "minidig" board (MINIDIG_VPUFRAMES=<store>).

The board's video unit (boards/qemu/minidig.c) does not decode VP8 itself: when the firmware hands it a frame of the
stream, it looks up that frame's checksum in the store and puts the picture into the firmware's frame buffer.

Store: "VPUF", count u32, then count entries {crc32 of the frame's data u32, width u16, height u16, file offset u64}, then
the pictures as planar Y, Cb, Cr (4:2:0). Needs ffmpeg on the path.
"""
import struct, subprocess, sys, zlib, os, tempfile


def main():
    if len(sys.argv) != 3: raise SystemExit(__doc__)
    d = open(sys.argv[1], 'rb').read(); ent = {}; data = []; pos = 0; o = 0; clips = 0
    while True:
        o = d.find(b'DKIF', o)
        if o < 0: break
        ver, hl, fcc, w, h = struct.unpack_from('<HH4sHH', d, o + 4)
        if hl != 32 or fcc != b'VP80': o += 4; continue
        p = o + hl; crcs = []
        while p + 12 < len(d):
            sz, pts = struct.unpack_from('<IQ', d, p)
            if sz == 0 or sz > 4000000 or pts > 10 ** 8: break
            crcs.append(zlib.crc32(d[p + 12:p + 12 + sz])); p += 12 + sz
        with tempfile.TemporaryDirectory() as t:
            ivf = os.path.join(t, 'a.ivf'); yuv = os.path.join(t, 'a.yuv')
            open(ivf, 'wb').write(d[o:o + 24] + struct.pack('<II', len(crcs), 0) + d[o + 32:p])
            subprocess.run(['ffmpeg', '-v', 'error', '-i', ivf, '-f', 'rawvideo', '-pix_fmt', 'yuv420p', '-vsync', '0', yuv], check=True)
            y = open(yuv, 'rb').read()
        fs = w * h * 3 // 2; n = len(y) // fs; new = 0
        for k, c in enumerate(crcs[:n]):
            if c not in ent: ent[c] = (w, h, pos); data.append(y[k * fs:(k + 1) * fs]); pos += fs; new += 1
        print('clip at %08x: %d x %d, %d frames in the stream, %d decoded, %d new' % (o, w, h, len(crcs), n, new)); clips += 1; o = p
    head = 8 + 16 * len(ent)
    with open(sys.argv[2], 'wb') as f:
        f.write(b'VPUF' + struct.pack('<I', len(ent)))
        for c, (w, h, off) in ent.items(): f.write(struct.pack('<IHHQ', c, w, h, head + off))
        for b in data: f.write(b)
    print('%d clips, %d pictures, %d MB in %s' % (clips, len(ent), (head + pos) >> 20, sys.argv[2]))


if __name__ == '__main__':
    main()
