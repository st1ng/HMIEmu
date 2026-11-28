#!/usr/bin/env python3
"""Decode the 6WB link log of HudRun (HUD_IPC): 64-byte blocks -> packets.

usage: ipcdec.py <fr.txt> [--all]
A block is 4 chunks of 16 bytes: byte 0 = payload length, payload = packets [len][LUN][CID, bit 7 = last part] data..., filler FF,
last byte = ones-complement checksum.  Idle blocks (length 0) are counted, not printed.
"""
import sys, re
def main():
    cur = {'in': bytearray(), 'out': bytearray()}; t0 = {}; idle = {'in': 0, 'out': 0}; bad = {'in': 0, 'out': 0}; n = {'in': 0, 'out': 0}
    asm = {}
    for line in open(sys.argv[1]):
        m = re.match(r'\s+(\d+) (select|request|in:|out:)\s*(.*)', line)
        if not m: continue
        t, k, rest = int(m.group(1)), m.group(2), m.group(3)
        if k == 'select':
            if rest.strip() == '0': cur['in'].clear(); cur['out'].clear()      # a chunk may be loaded ahead of the next select: the cycle ends where the select is released
            continue
        if k == 'request': continue
        d = k[:-1]; b = bytes.fromhex(rest)
        if not cur[d]: t0[d] = t
        cur[d] += b
        while len(cur[d]) >= 64:
            blk = bytes(cur[d][:64]); del cur[d][:64]; n[d] += 1
            if (sum(blk) & 0xFF) != 0xFF and (sum(blk[:63]) + blk[63]) & 0xFF != 0xFF: bad[d] += 1
            ln = blk[0]
            if ln == 0: idle[d] += 1; continue
            p = blk[1:1 + ln]; i = 0; out = []
            while i < len(p):
                l = p[i]; lun = p[i + 1] if i + 1 < len(p) else -1; cid = p[i + 2] if i + 2 < len(p) else -1; data = p[i + 3:i + 1 + l + 2] if False else p[i + 3:i + 3 + max(l - 0, 0)]
                out.append('[lun %02X cid %02X%s] %s' % (lun, cid & 0x7F, '' if cid & 0x80 else '+', data.hex(' '))); i += 3 + l
            print('%d %s %s' % (t0[d], 'GSS>FR' if d == 'in' else 'FR>GSS', '  '.join(out)))
    print('blocks: GSS>FR %d (%d idle, %d bad sum), FR>GSS %d (%d idle, %d bad sum)' % (n['in'], idle['in'], bad['in'], n['out'], idle['out'], bad['out']))
main()
