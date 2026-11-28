#!/usr/bin/env python3
"""Unpacks a PSdZ SWFL by its own description: swfl_unpack.py <swfl_XXXXXXXX.bin.VVV> <out.bin> [fill byte, default ff]

The .xml next to the .bin lists the flash segments: where each lies in the file (SOURCE-START/END-ADDRESS), where it goes in the
ECU (TARGET-START/END-ADDRESS) and whether it is compressed (COMPRESSION-STATUS, method NRV = NRV2B, hmiemu/setup/nrv2b.c, built
as $HMIEMU_WORK/tools/nrv2b, HMIEMU_NRV2B or next to this script; without it nrv2b.py, the same decoder in Python). Writes one flat image from the lowest target address to the highest, gaps filled, and
prints the segments and the base address to load it at. With --parts as a further argument <out> is a directory and every run of
adjoining segments becomes its own file <start address>.bin (for units whose segments lie gigabytes apart)."""
import os, re, subprocess, sys, tempfile

def segments(xml):
    out = []
    for m in re.finditer(r'<FLASH-SEGMENT COMPRESSION-STATUS="(\w+)">(.*?)</FLASH-SEGMENT>', xml, re.S):
        f = lambda t: int(re.search(r'<%s>([0-9A-Fa-f]+)<' % t, m.group(2)).group(1), 16)
        out.append({'packed': m.group(1) == 'COMPRESSED', 'src': f('SOURCE-START-ADDRESS'), 'src_end': f('SOURCE-END-ADDRESS'),
                    'dst': f('TARGET-START-ADDRESS'), 'dst_end': f('TARGET-END-ADDRESS'),
                    'method': (re.search(r'<COMPRESSION-METHOD>(\w+)<', m.group(2)) or [None, ''])[1]})
    return out

def nrv2b(data):
    # the decompressor built from nrv2b.c: HMIEMU_NRV2B, else <work folder>/tools/nrv2b, else next to this script, else on PATH
    work = os.environ.get('HMIEMU_WORK') or os.path.join(os.path.expanduser('~'), '.hmiemu')
    here = os.path.dirname(os.path.abspath(__file__))
    exe = next((p for p in (os.environ.get('HMIEMU_NRV2B'), os.path.join(work, 'tools', 'nrv2b'), os.path.join(here, 'nrv2b')) if p and os.path.exists(p)), None)
    if exe is None:                               # not built: the Python decoder (same result, slower)
        sys.path.insert(0, here)
        import nrv2b as py_nrv2b
        return py_nrv2b.decompress(data)
    with tempfile.TemporaryDirectory() as t:
        a, b = os.path.join(t, 'a'), os.path.join(t, 'b')
        open(a, 'wb').write(data)
        subprocess.run([exe, a, b], check=True, stdout=subprocess.DEVNULL)
        return open(b, 'rb').read()

def main():
    src, out = sys.argv[1], sys.argv[2]
    fill = int(sys.argv[3], 16) if len(sys.argv) > 3 and sys.argv[3] != '--parts' else 0xFF
    xml = open(src.replace('.bin.', '.xml.'), encoding='utf-8', errors='replace').read()
    raw = open(src, 'rb').read()
    segs = segments(xml)
    if not segs: sys.exit('no FLASH-SEGMENT in the description')
    base, top = min(s['dst'] for s in segs), max(s['dst_end'] for s in segs) + 1
    if '--parts' in sys.argv:                     # one file per run of adjoining segments: <out dir>/<start address>.bin
        os.makedirs(out, exist_ok=True); run = None; runs = []
        for s in sorted(segs, key=lambda s: s['dst']):
            d = raw[s['src']:s['src_end'] + 1]
            if s['packed']: d = nrv2b(d)
            want = s['dst_end'] - s['dst'] + 1; d = d[:want] + bytes([fill]) * (want - len(d))
            if run and run[0] + len(run[1]) == s['dst']: run[1] += d
            else: run = [s['dst'], bytearray(d)]; runs.append(run)
        for a0, d in runs:
            open(os.path.join(out, '%08X.bin' % a0), 'wb').write(d); print('%08X-%08X  %d bytes' % (a0, a0 + len(d) - 1, len(d)))
        return
    if top - base > 0x20000000: sys.exit('the segments span %d MB of addresses: use --parts' % ((top - base) >> 20))
    img = bytearray([fill]) * (top - base)
    for s in segs:
        d = raw[s['src']:s['src_end'] + 1]
        if s['packed']: d = nrv2b(d)
        want = s['dst_end'] - s['dst'] + 1
        note = '' if len(d) == want else '  (%d bytes, %d expected)' % (len(d), want)
        img[s['dst'] - base:s['dst'] - base + min(len(d), want)] = d[:want]
        print('%08X-%08X  %s%s' % (s['dst'], s['dst_end'], 'NRV' if s['packed'] else 'raw', note))
    open(out, 'wb').write(img)
    print('base %X, %d bytes -> %s' % (base, len(img), out))

if __name__ == '__main__':
    main()
