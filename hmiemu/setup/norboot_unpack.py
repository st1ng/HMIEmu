#!/usr/bin/env python3
"""norboot_unpack.py <flat unit image> <out dir> [--at <hex file offset of "NORboot">]: unpacks the boot container of the
G-series High cluster's graphics unit (IC_HIGH-BO, unit 3314 after swfl_unpack.py).

The container starts with "NORboot\\0", u32 0x14, u32 0x10 (first record), u32 size of the table; then 24-byte records
{offset from the container's start, load address, packed size, size, size in memory, flags (4 = LZ4 block)}, little-endian.
Each section is one raw LZ4 block. Writes <load address>.bin per section (padded with zeros to its size in memory) and prints
the table. --full <file>: also writes everything as one image the way it lies in RAM (physical = load address - 30000000h),
starting at the lowest section, with two changes for the emulator when --patch is given: the kernel's check of the cache level
register (QEMU's Cortex-A9 differs) and the failed registration of the second "PNOR-Flash" memory region (see the notes)."""
import os, struct, sys
def lz4(s, n):
    o = bytearray(); i = 0
    while i < len(s):
        t = s[i]; i += 1; l = t >> 4
        if l == 15:
            while True:
                b = s[i]; i += 1; l += b
                if b != 255: break
        o += s[i:i + l]; i += l
        if i >= len(s): break
        d = s[i] | s[i + 1] << 8; i += 2; m = t & 15
        if m == 15:
            while True:
                b = s[i]; i += 1; m += b
                if b != 255: break
        m += 4; p = len(o) - d
        if d >= m: o += o[p:p + m]
        else:
            for k in range(m): o.append(o[p + k])
    assert len(o) == n, (len(o), n); return bytes(o)
d = open(sys.argv[1], 'rb').read(); out = sys.argv[2]; os.makedirs(out, exist_ok=True)
at = int(sys.argv[sys.argv.index('--at') + 1], 16) if '--at' in sys.argv else d.find(b'NORboot\0')
h, first, tab = struct.unpack_from('<3I', d, at + 8)
for p in range(at + first, at + tab - 23, 24):
    off, load, packed, size, mem, fl = struct.unpack_from('<6I', d, p)
    if not off or not size or fl & ~4: continue
    s = d[at + off:at + off + packed]; b = lz4(s, size) if fl & 4 else s
    open('%s/%08X.bin' % (out, load), 'wb').write(b + bytes(max(0, mem - size)))
    print('%08X  packed %7X  size %7X  in memory %7X  flags %X' % (load, packed, size, mem, fl))
if '--full' in sys.argv:
    import glob, re
    fs = sorted(glob.glob(out + '/[0-9A-F]*.bin')); lo = int(os.path.basename(fs[0])[:8], 16)
    hi = max(int(os.path.basename(f)[:8], 16) + os.path.getsize(f) for f in fs); img = bytearray(hi - lo)
    for f in fs:
        a = int(os.path.basename(f)[:8], 16) - lo; b = open(f, 'rb').read(); img[a:a + len(b)] = b
    if '--patch' in sys.argv:
        m = re.search(rb'\xd6\x0a\xe2\xe7\x01\x00\x50\xe3(...)\x0a', img, re.S)      # ubfx r0,r6,#21,#3; cmp r0,#1; beq
        img[m.end() - 1] = 0xEA; print('patch: cache level check at %08X' % (lo - 0x30000000 + m.start() + 8))
        m = re.search(rb'\xda\xf8\x18\x10\x01\x98.\xa2....(.)([\xb1\xb3])', img, re.S)   # ldr.w r1,[sl,#18h]; ldr r0,[sp,#4]; adr r2; bl; cbz r0
        o = (m.group(1)[0] >> 3) * 2 + (64 if m.group(2)[0] & 2 else 0); img[m.end() - 2:m.end()] = struct.pack('<H', 0xE000 | o >> 1)
        print('patch: region name registration at %08X' % (lo - 0x30000000 + m.end() - 2))
    open(sys.argv[sys.argv.index('--full') + 1], 'wb').write(img); print('RAM image from %08X (physical %08X), %d bytes' % (lo, lo - 0x30000000, len(img)))
print('trailer:', ' '.join('%08X' % x for x in struct.unpack_from('<6I', d, at + tab - 24)))
