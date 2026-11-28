#!/usr/bin/env python3
"""g30high_link.py <dir with link.in / link.out> [-a]: the packets on the G30 High's link between its two processors, from the
emulators' link files. A packet is 64 bytes in four 16-byte bursts (the last four bytes a checksum), followed by a one-byte
acknowledge. Prints, in order of each file, the packets that carry something (all with -a): K> = function processor to graphics
unit (link.in), G> = graphics unit to function processor (link.out, with its time in ms)."""
import sys
d = sys.argv[1]; alls = '-a' in sys.argv
def packets(f, ts):
    cur = []; out = []
    for l in open(f):
        p = l.split()
        if ts: t, p = p[0], p[1:]
        else: t = ''
        if not p or p[0] != 'x': continue
        b = bytes(int(x, 16) for x in p[1:])
        if len(b) != 16: cur = []; continue
        if not cur and b[0] != 0xFF and b[:2] != b'\xff\xff': pass
        cur.append(b)
        if len(cur) == 4: out.append((t, b''.join(cur))); cur = []
    return out
for tag, f, ts in (('K>', d + '/link.in', 0), ('G>', d + '/link.out', 1)):
    last = None
    for t, p in packets(f, ts):
        body = p[4:60]
        if not alls and body.strip(b'\xff') == b'': continue
        if body == last: continue
        last = body
        print(tag, t, 'hdr', p[:4].hex(' '), '|', body.rstrip(b'\xff').hex(' '))
