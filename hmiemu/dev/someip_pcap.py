#!/usr/bin/env python3
# someip_pcap.py <pcap> [--all]: SOME/IP in a capture of the cluster's Ethernet (families/mini_digital/run_qemu.sh NETCAP=...): service discovery
# messages decoded (entries with their endpoints; identical ones are counted, not repeated), other SOME/IP messages one line each.
import struct, sys, collections
d = open(sys.argv[1], 'rb').read(); o = 24; seen = collections.OrderedDict(); other = collections.Counter()
ET = {0: 'find', 1: 'offer', 6: 'subscribe', 7: 'subscribe ack'}
def sd(src, p):
    flags = p[0]; le, = struct.unpack('>I', p[4:8]); ent = p[8:8 + le]; lo, = struct.unpack('>I', p[8 + le:12 + le]); opt = p[12 + le:12 + le + lo]
    opts = []; q = 0
    while q + 4 <= len(opt):
        ol, ot = struct.unpack('>HB', opt[q:q + 3]); b = opt[q + 4:q + 3 + ol]
        if ot in (0x04, 0x14, 0x24): opts.append('%s:%d/%s' % ('.'.join(map(str, b[:4])), struct.unpack('>H', b[6:8])[0], {6: 'tcp', 17: 'udp'}.get(b[5], b[5])) + (' (multicast)' if ot == 0x14 else ''))
        else: opts.append('option %02x %s' % (ot, b.hex()))
        q += 3 + ol
    out = []
    for k in range(0, len(ent), 16):
        e = ent[k:k + 16]; t, i1, i2, n = e[0], e[1], e[2], e[3]; svc, inst = struct.unpack('>HH', e[4:8]); major = e[8]; ttl = int.from_bytes(e[9:12], 'big')
        tail = 'minor %d' % struct.unpack('>I', e[12:16])[0] if t < 2 else 'event group %04x' % struct.unpack('>H', e[14:16])[0]
        name = ET.get(t, 'type %02x' % t) + (' (stop)' if ttl == 0 else '')
        eps = [opts[j] for j in list(range(i1, i1 + (n >> 4))) + list(range(i2, i2 + (n & 15))) if j < len(opts)]
        out.append('%s  %-14s service %04x instance %04x v%d %s ttl %d  %s' % (src, name, svc, inst, major, tail, ttl, ', '.join(eps)))
    return out
while o + 16 <= len(d):
    ts, us, cl, ol = struct.unpack('<IIII', d[o:o + 16]); f = d[o + 16:o + 16 + cl]; o += 16 + cl
    et, = struct.unpack('>H', f[12:14]); p = f[14:]
    if et == 0x8100: et, = struct.unpack('>H', p[2:4]); p = p[4:]
    if et != 0x0800 or p[9] not in (6, 17): continue
    ihl = (p[0] & 15) * 4; src = '.'.join(map(str, p[12:16])); dst = '.'.join(map(str, p[16:20])); u = p[ihl:]
    if p[9] == 17: sp, dp = struct.unpack('>HH', u[:4]); m = u[8:]
    else: sp, dp = struct.unpack('>HH', u[:4]); m = u[(u[12] >> 4) * 4:]
    while len(m) >= 16:
        svc, meth, ln, cli, ses, pv, iv, mt, rc = struct.unpack('>HHIHHBBBB', m[:16])
        if pv != 1 or ln < 8 or ln > 65535: break
        body = m[16:8 + ln]; m = m[8 + ln:]
        if svc == 0xFFFF and meth == 0x8100:
            for line in sd(src, body): seen[line] = seen.get(line, 0) + 1
        else:
            line = '%s:%d > %s:%d  service %04x method %04x type %02x rc %02x len %d  %s' % (src, sp, dst, dp, svc, meth, mt, rc, len(body), body[:24].hex())
            if '--all' in sys.argv: print(line)
            else: other['%s:%d > %s:%d  service %04x method %04x type %02x' % (src, sp, dst, dp, svc, meth, mt)] += 1
for line, n in seen.items(): print('%4dx %s' % (n, line))
for line, n in other.items(): print('%4dx %s' % (n, line))
