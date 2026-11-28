#!/usr/bin/env python3
# someip_peer.py <seconds> [<service hex>:<method hex>[:<payload hex>] | b006:create ...]: a stand-in head unit on the cluster's Ethernet.
# The cluster's QEMU runs with NET=socket,udp=127.0.0.1:5601,localaddr=127.0.0.1:5602 (frames as UDP datagrams); this program
# is the other end: station 160.48.199.99 (the head unit's address) on the cluster's VLAN, which answers ARP, listens to the
# cluster's SOME/IP service discovery and, once a service is offered, sends the given requests to its UDP endpoint and prints
# the answers. Options by environment: VLAN (default 73), IP (default 160.48.199.99), PORT / QPORT (5601 / 5602).
# SUBSCRIBE=<service hex>:<event group hex>[,...]: subscribes to those event groups (events come to UDP port 30500 and are printed
# like answers; the cluster's acknowledgement or refusal is printed too).
# GATE=<service hex>:<tcp port>[,...]: also a gateway - a program that speaks SOME/IP over TCP (a guidance sender's kombi.h built for
# the host, the head unit emulator) connects to 127.0.0.1:<tcp port>; each of its messages goes to the cluster's UDP endpoint of
# that service and the cluster's answers go back down the connection.
# SINK=1 (or SINK=quiet): the head unit's part of the picture-in-picture hand-over (service B009 "DisplaySink"; as the car does
# it, after NBT-AAD's pull request 232, src/cluster/video/native/control.hpp): a TCP connection to the cluster's port 30503 (a
# small TCP of its own here, the link is loss-free), a subscription to event group 1 naming that connection's port, and for
# each notification 8001 "new display sink" (scale as a double, width, height, selection: 1 = instrument display 620 x 313,
# 0 = head-up display 277 x 160) the request-without-answer 0001 "sink switch complete" with that selection. quiet: no completion.
import os, select, socket, struct, sys, time
VLAN = int(os.environ.get('VLAN', '73')); IP = bytes(map(int, os.environ.get('IP', '160.48.199.99').split('.')))
MAC = bytes.fromhex('020000000099'); SPORT = 30490
k = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); k.bind(('127.0.0.1', int(os.environ.get('PORT', '5601'))))
Q = ('127.0.0.1', int(os.environ.get('QPORT', '5602'))); k.setblocking(True)
todo = []
def ric_string(t): b = b'\xfe\xff' + t.encode('utf-16-be') + b'\0\0'; return struct.pack('>I', len(b)) + b
for a in sys.argv[2:]:
    p = a.split(':')
    if p[1] == 'create':                                  # b006:create = what the head unit's navigation sends: ric_create, then ric_initialize
        todo.append((int(p[0], 16), 1, ric_string('BMW.IC.Guidance') + ric_string('ICGuidanceControl') + ric_string('') + struct.pack('>III', 3, 3, 1)))
        todo.append((int(p[0], 16), 4, struct.pack('>I', 0xC8)))
    else: todo.append((int(p[0], 16), int(p[1], 16), bytes.fromhex(p[2]) if len(p) > 2 else b''))
def csum(b):
    s = sum(struct.unpack('>%dH' % (len(b) // 2), b)); s = (s & 0xffff) + (s >> 16); s = (s & 0xffff) + (s >> 16); return ~s & 0xffff
def frame(dst, et, p): return dst + MAC + struct.pack('>HHH', 0x8100, VLAN, et) + p
def udp(dmac, dip, sp, dp, data):
    u = struct.pack('>HHHH', sp, dp, 8 + len(data), 0) + data
    h = struct.pack('>BBHHHBBH', 0x45, 0, 20 + len(u), 1, 0, 64, 17, 0) + IP + dip
    h = h[:10] + struct.pack('>H', csum(h)) + h[12:]
    k.sendto(frame(dmac, 0x0800, h + u), Q)
def tcp(flags, data=b''):
    t = struct.pack('>HHIIBBHHH', TP, 30503, tc['seq'], tc['ack'], 0x50, flags, 8192, 0, 0) + data
    ps = IP + peer[1] + struct.pack('>HH', 6, len(t)) + t + (b'\0' if len(t) & 1 else b'')
    t = t[:16] + struct.pack('>H', csum(ps)) + t[18:]
    h = struct.pack('>BBHHHBBH', 0x45, 0, 20 + len(t), 1, 0, 64, 6, 0) + IP + peer[1]
    h = h[:10] + struct.pack('>H', csum(h)) + h[12:]
    k.sendto(frame(peer[0], 0x0800, h + t), Q); tc['seq'] = (tc['seq'] + len(data) + (1 if flags & 3 else 0)) & 0xffffffff
def sink_subscribe():
    global ses
    ses += 1; entry = struct.pack('>BBBBHHB', 6, 0, 0, 0x10, 0xb009, 1, 1) + b'\0\0\x1e' + struct.pack('>HH', 0, 1)
    opt = struct.pack('>HBB', 9, 4, 0) + IP + struct.pack('>BBH', 0, 6, TP)
    body2 = b'\xc0\0\0\0' + struct.pack('>I', 16) + entry + struct.pack('>I', len(opt)) + opt
    udp(peer[0], peer[1], 30490, 30490, struct.pack('>HHIHHBBBB', 0xFFFF, 0x8100, 8 + len(body2), 0, ses, 1, 1, 2, 0) + body2)
    tc['sub'] = time.time(); print('display sink: subscribed to event group 1 over the TCP connection', flush=True)
def sink_in(p, ihl):
    t = p[ihl:]; sp, dp, sq, ak, off, fl = struct.unpack('>HHIIBB', t[:14]); d = t[(off >> 4) * 4:struct.unpack('>H', p[2:4])[0] - ihl]
    if sp != 30503 or dp != TP or not tc: return
    if fl & 4: print('display sink: connection reset by the cluster', flush=True); tc['state'] = 'closed'; return
    if tc['state'] == 'syn' and fl & 0x12 == 0x12: tc['ack'] = (sq + 1) & 0xffffffff; tc['state'] = 'open'; tcp(0x10); print('display sink: TCP connection to port 30503', flush=True); sink_subscribe(); return
    if tc['state'] != 'open': return
    if d and sq == tc['ack']: tc['ack'] = (sq + len(d)) & 0xffffffff; tc['buf'] += d
    if fl & 1: tc['ack'] = (tc['ack'] + 1) & 0xffffffff; tcp(0x11); tc['state'] = 'closed'; print('display sink: closed by the cluster', flush=True); return
    if d: tcp(0x10)
    while len(tc['buf']) >= 8:
        n = 8 + struct.unpack('>I', tc['buf'][4:8])[0]
        if len(tc['buf']) < n: break
        m, tc['buf'] = tc['buf'][:n], tc['buf'][n:]
        if m[:4] == b'\xb0\x09\x80\x01' and len(m) >= 29:
            sc, w, h, sel = struct.unpack('>dHHB', m[16:29])
            print('display sink: the cluster asks for %d x %d, selection %d (%s), scale %g' % (w, h, sel, 'head-up display' if sel == 0 else 'instrument display', sc), flush=True)
            if os.environ.get('SINK') != 'quiet':
                tcp(0x18, struct.pack('>IIHHBBBB', 0xb0090001, 10, 1, 0, 1, 1, 1, 0) + bytes([sel, 0])); print('display sink: sink switch complete sent, selection %d' % sel, flush=True)
        elif m[:2] != b'\xff\xff': print('display sink: message %s' % m.hex(), flush=True)
tc = {}; TP = 40973
eps = {}; peer = None; sent = set(); ses = 1; end = time.time() + float(sys.argv[1]); said = set()
last = 0.0
subs = [tuple(int(x, 16) for x in g.split(':')) for g in filter(None, os.environ.get('SUBSCRIBE', '').split(','))]; subbed = set()
gates = {}; conns = {}; wait = []                         # listening socket -> service; connection -> [service, buffer]; (service, message) not sent yet
for g in filter(None, os.environ.get('GATE', '').split(',')):
    l = socket.socket(); l.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1); l.bind(('127.0.0.1', int(g.split(':')[1]))); l.listen(4); gates[l] = int(g.split(':')[0], 16)
def gate_out():
    global wait
    rest = []
    for s, m in wait:
        if s in eps and peer: udp(peer[0], peer[1], 30500, eps[s], m); print('gateway: to cluster service %04x method %04x, %d bytes' % (s, struct.unpack('>H', m[2:4])[0], len(m)), flush=True)
        else: rest.append((s, m))
    wait = rest
while time.time() < end:
    r = select.select([k] + list(gates) + list(conns), [], [], 0.03)[0]
    for x in r:
        if x in gates: c, _ = x.accept(); conns[c] = [gates[x], b'']; print('gateway: connection for service %04x' % gates[x], flush=True)
        elif x in conns:
            try: d = x.recv(65536)
            except OSError: d = b''
            if not d: del conns[x]; x.close(); continue
            conns[x][1] += d
            while len(conns[x][1]) >= 8:
                n = 8 + struct.unpack('>I', conns[x][1][4:8])[0]
                if len(conns[x][1]) < n: break
                m, conns[x][1] = conns[x][1][:n], conns[x][1][n:]
                if m[:2] != b'\xff\xff': wait.append((conns[x][0], m))            # magic cookies stay here
    gate_out()
    if os.environ.get('SINK') and peer and 0xb009 in eps:
        if not tc: tc.update(state='syn', seq=0x1000, ack=0, buf=b'', sub=0); tcp(0x02)
        elif tc['state'] == 'open' and time.time() - tc['sub'] > 10: sink_subscribe()      # renewed every 10 s (30 s to live)
    if todo and peer and todo[0][0] in eps and time.time() - last > 0.03:          # one request at a time, 30 ms apart
        t = todo.pop(0); ses += 1; last = time.time()
        udp(peer[0], peer[1], 30500, eps[t[0]], struct.pack('>HHIHHBBBB', t[0], t[1], 8 + len(t[2]), 0x0099, ses, 1, 1, 0, 0) + t[2])
        print('request: service %04x method %04x payload %s' % (t[0], t[1], t[2].hex()), flush=True)
    if k not in r: continue
    f = k.recv(4096)
    et, = struct.unpack('>H', f[12:14]); p = f[14:]
    if et == 0x8100:
        if struct.unpack('>H', p[:2])[0] & 0xfff != VLAN: continue
        et, = struct.unpack('>H', p[2:4]); p = p[4:]
    else: continue
    if et == 0x0806 and p[6:8] == b'\0\1' and p[24:28] == IP:                     # ARP request for us
        k.sendto(frame(f[6:12], 0x0806, p[:6] + b'\0\2' + MAC + IP + p[8:18]), Q); print('arp: answered', '.'.join(map(str, p[14:18])), flush=True)
    if et == 0x0800 and p[9] == 6 and p[16:20] == IP: sink_in(p, (p[0] & 15) * 4); continue
    if et != 0x0800 or p[9] != 17: continue
    ihl = (p[0] & 15) * 4; sip = p[12:16]; u = p[ihl:]; sp, dp = struct.unpack('>HH', u[:4]); m = u[8:]
    if len(m) < 16: continue
    svc, meth, ln, cli, sn, pv, iv, mt, rc = struct.unpack('>HHIHHBBBB', m[:16]); body = m[16:8 + ln]
    if svc == 0xFFFF and meth == 0x8100:                                           # service discovery: remember UDP endpoints
        peer = (f[6:12], sip); le, = struct.unpack('>I', body[4:8]); ent = body[8:8 + le]; opt = body[12 + le:]; opts = []; q = 0
        while q + 4 <= len(opt):
            ol, ot = struct.unpack('>HB', opt[q:q + 3]); b = opt[q + 4:q + 3 + ol]; opts.append((ot, b)); q += 3 + ol
        for i in range(0, len(ent), 16):
            e = ent[i:i + 16]; s, = struct.unpack('>H', e[4:6])
            for j in list(range(e[1], e[1] + (e[3] >> 4))) + list(range(e[2], e[2] + (e[3] & 15))):
                if j < len(opts) and opts[j][0] == 4 and opts[j][1][5] == 17 and e[0] == 1: eps[s] = struct.unpack('>H', opts[j][1][6:8])[0]
        for i in range(0, len(ent), 16):
            e = ent[i:i + 16]
            if e[0] == 7: print('subscribe %s: service %04x event group %04x' % ('acknowledged' if int.from_bytes(e[9:12], 'big') else 'REFUSED', struct.unpack('>H', e[4:6])[0], struct.unpack('>H', e[14:16])[0]), flush=True)
        for g in subs:
            sv, eg = g
            if sv in eps and g not in subbed:
                subbed.add(g); ses += 1
                entry = struct.pack('>BBBBHHB', 6, 0, 0, 0x10, sv, 1, 1) + b'\xff\xff\xff' + struct.pack('>HH', 0, eg)
                opt = struct.pack('>HBB', 9, 4, 0) + IP + struct.pack('>BBH', 0, 17, 30500)
                body2 = b'\xc0\0\0\0' + struct.pack('>I', 16) + entry + struct.pack('>I', len(opt)) + opt
                udp(peer[0], peer[1], 30490, 30490, struct.pack('>HHIHHBBBB', 0xFFFF, 0x8100, 8 + len(body2), 0, ses, 1, 1, 2, 0) + body2)
                print('subscribe: service %04x event group %04x' % g, flush=True)
        for s in eps:
            if s not in said: said.add(s); print('offered: service %04x at udp port %d' % (s, eps[s]), flush=True)
    else:
        for c in list(conns):
            if conns[c][0] == svc:
                try: c.sendall(m[:8 + ln])
                except OSError: pass
        print('from %s:%d: service %04x method %04x type %02x return code %02x session %04x payload %s' % ('.'.join(map(str, sip)), sp, svc, meth, mt, rc, sn, body.hex()), flush=True)
