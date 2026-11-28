#!/usr/bin/env python3
"""g30high_linkdump.py <capture> [id ...]: the signal records the G30 "IC High" function processor sends to its graphics unit, from a
capture made with LINKCAP=<file> (families/g30_high/run_kss_qemu.sh, MINIKSS_LINKCAP). A packet is 64 bytes in four transfers of 16, every 4-byte
group in reverse order: 00, length, sequence number, messages (flags, length, channel, id, data), CRC-32. Channel 14h carries a
stream of records: BA BE, length (16 bit, four times the number of data bytes), id (16 bit), data, one more byte, FF up
to a multiple of four. Without ids: every record id with its length, how often it came and
its last data; with ids (hex): every time the data of those records changed."""
import sys
want = [int(x, 16) for x in sys.argv[2:]]
cur = b''; stream = bytearray(); seq = None
for l in open(sys.argv[1]):
    b = bytes.fromhex(l.strip())
    if len(b) != 16: cur = b''; continue
    cur += b
    if len(cur) < 64: continue
    p = b''.join(cur[i:i + 4][::-1] for i in range(0, 64, 4)); cur = b''
    if p[2] == seq or p[1] > 57: continue                  # sent again, or an idle packet
    seq = p[2]; o = 3; end = 3 + p[1]
    while o + 4 <= end:
        n = p[o + 1]
        if not n: break
        if p[o + 2] == 0x14: stream += p[o + 4:o + 4 + n]
        o += 4 + n
recs = {}; order = []; o = 0; last = {}
while True:
    o = stream.find(b'\xba\xbe', o)
    if o < 0 or o + 6 > len(stream): break
    n = (stream[o + 2] << 8 | stream[o + 3]) // 4; i = stream[o + 4] << 8 | stream[o + 5]; d = bytes(stream[o + 6:o + 6 + n])
    if len(d) < n: break
    if i not in recs: order.append(i)
    c = recs.get(i, (0, b''))[0] + 1; recs[i] = (c, d)
    if i in want and last.get(i) != d: last[i] = d; print('%04x #%d: %s' % (i, c, d.hex()))
    o += (6 + n + 1 + 3) & ~3
if not want:
    for i in order: print('%04x len %3d x%-5d %s' % (i, len(recs[i][1]), recs[i][0], recs[i][1].hex()[:96]))
