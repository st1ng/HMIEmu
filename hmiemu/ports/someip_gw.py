"""The SOME/IP port of a run: the cluster's own IP stack (the graphics unit's Ethernet, QEMU -nic socket: one Ethernet frame per
UDP datagram) made reachable as plain UDP end points on 127.0.0.1.

The gateway is a station on the cluster's network, 160.48.199.99 on VLAN 73 (the head unit's address in the car; the cluster
answers only on its VLAN-tagged address, docs/SOMEIP.md). It answers ARP and translates:

- service discovery: the local port sd_port <-> the cluster's 30490. Offers and other discovery messages of the cluster go to every
  local program that has sent something to sd_port; the endpoint options in them are rewritten so that they name the local end points
  (127.0.0.1 and the local port of each of the cluster's UDP ports). Endpoint options in a local program's messages (its own address and
  port, e.g. in a subscription) are rewritten to a port of the gateway's station, so that the cluster's events find their way back.
- a SOME/IP service: the local port of each of the cluster's UDP ports <-> that port; requests from a local program go out from a
  station port of its own, answers and events come back to it through the local port of the service.

- a TCP service (known_tcp_ports): a local listening port per cluster TCP port. A program that connects to it gets a TCP connection of its own
  from the station to that cluster port (the stack here is minimal: a client with in-order delivery, no retransmission and no window handling,
  which suits the loss-free link of the emulated network) and the bytes go both ways. The cluster's endpoint options that name its TCP
  ports are rewritten to the local listening ports; a local program's TCP endpoint option (127.0.0.1 and the local port of its connection)
  is rewritten to the station's end point of that connection, so that events the cluster sends over the connection (a subscription naming it)
  come back on it."""
import socket
import struct

from hmiemu.ports.endpoints import udp_socket

TCP_FIRST_PORT = 41000       # the station's own TCP ports for its connections to the cluster
VLAN = 73
OWN_IP = bytes((160, 48, 199, 99))
CLUSTER_IP = bytes((160, 48, 199, 96))
OWN_MAC = bytes.fromhex('020000000099')
SD_PORT = 30490
LOCAL = bytes((127, 0, 0, 1))


def _csum(b):
    if len(b) & 1: b += b'\0'
    s = sum(struct.unpack('>%dH' % (len(b) // 2), b)); s = (s & 0xFFFF) + (s >> 16); s = (s & 0xFFFF) + (s >> 16)
    return ~s & 0xFFFF


class Gateway:
    def __init__(self, known_ports=(), events=None, known_tcp_ports=()):
        self.ev = events
        self.tcp_listen = {}                         # local listening socket -> cluster TCP port
        self.flows = {}                              # local connection socket -> flow
        self.flow_by_pc = {}; self.flow_by_lport = {}; self.next_tport = TCP_FIRST_PORT
        for p in known_tcp_ports:
            ls = socket.socket(); ls.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1); ls.bind(('127.0.0.1', 0)); ls.listen(4); ls.setblocking(False)
            self.tcp_listen[ls] = p
        self.eth = udp_socket()                      # QEMU sends its frames here
        self.qemu_port = None                        # ... and receives ours here (its localaddr)
        self.sd = udp_socket(); self.sd_clients = []
        self.svc = {}                                # cluster UDP port -> local socket
        self.by_sock = {}
        for p in known_ports: self._svc(p)
        self.vport = {}; self.client_of = {}; self.next_vport = 40000
        self.cluster_mac = None; self.ident = 1; self.offers = set()

    # -- sockets
    def sockets(self):
        return [self.eth, self.sd] + list(self.svc.values()) + list(self.tcp_listen) + list(self.flows)

    def ports(self):
        return dict(sd_port=self.sd.getsockname()[1], ports={str(k): v.getsockname()[1] for k, v in sorted(self.svc.items())},
                    tcp={str(v): k.getsockname()[1] for k, v in sorted(self.tcp_listen.items(), key=lambda kv: kv[1])})

    def _tcp_local_port(self, cport):
        for ls, p in self.tcp_listen.items():
            if p == cport: return ls.getsockname()[1]
        return 0

    def _svc(self, p):
        if p not in self.svc:
            s = udp_socket(); self.svc[p] = s; self.by_sock[s] = p
        return self.svc[p]

    def _vport(self, addr):
        if addr not in self.vport:
            self.vport[addr] = self.next_vport; self.client_of[self.next_vport] = addr; self.next_vport += 1
        return self.vport[addr]

    # -- frames to the cluster
    def _frame(self, et, payload):
        dst = self.cluster_mac or b'\xff' * 6
        return dst + OWN_MAC + struct.pack('>HHH', 0x8100, VLAN, et) + payload

    def _send_udp(self, sport, dport, data):
        if self.qemu_port is None: return
        u = struct.pack('>HHHH', sport, dport, 8 + len(data), 0) + data
        h = struct.pack('>BBHHHBBH', 0x45, 0, 20 + len(u), self.ident & 0xFFFF, 0, 64, 17, 0) + OWN_IP + CLUSTER_IP
        self.ident += 1
        h = h[:10] + struct.pack('>H', _csum(h)) + h[12:]
        self.eth.sendto(self._frame(0x0800, h + u), ('127.0.0.1', self.qemu_port))

    # -- discovery rewriting
    def _rewrite_sd(self, m, inbound, client=None):
        """m: a whole SOME/IP-SD message. inbound: from the cluster (cluster endpoints -> local ones); else from a local program
        (its endpoints -> station ports)."""
        m = bytearray(m)
        if len(m) < 28: return bytes(m)
        le, = struct.unpack_from('>I', m, 20); o = 24 + le
        if o + 4 > len(m): return bytes(m)
        lo, = struct.unpack_from('>I', m, o); o += 4; end = min(len(m), o + lo)
        while o + 4 <= end:
            ol, ot = struct.unpack_from('>HB', m, o)
            if ot in (0x04, 0x14) and ol == 9:          # IPv4 endpoint (unicast) / multicast: 4 address, 1 reserved, 1 protocol, 2 port
                ip = bytes(m[o + 4:o + 8]); proto = m[o + 9]; port, = struct.unpack_from('>H', m, o + 10)
                if inbound and ot == 0x04 and ip == CLUSTER_IP:
                    if proto == 17: lp = self._svc(port).getsockname()[1]
                    else: lp = self._tcp_local_port(port)
                    m[o + 4:o + 8] = LOCAL; struct.pack_into('>H', m, o + 10, lp)
                    if proto == 17 and port not in self.offers:
                        self.offers.add(port)
                        if self.ev: self.ev.log('SOME/IP: the cluster offers a service at UDP port %d (local port %d)' % (port, lp))
                elif not inbound and ot == 0x04:
                    who = (socket.inet_ntoa(ip) if ip != b'\0\0\0\0' else client[0], port)
                    if proto == 6:                          # a TCP end point of a local program: the station's end point of that connection
                        fl = self.flow_by_lport.get(port)
                        m[o + 4:o + 8] = OWN_IP; struct.pack_into('>H', m, o + 10, fl['pc'] if fl else 0)
                    else:
                        m[o + 4:o + 8] = OWN_IP; struct.pack_into('>H', m, o + 10, self._vport(who))
            o += 3 + ol
        return bytes(m)

    # -- input
    def on_readable(self, s):
        if s in self.tcp_listen: return self._tcp_accept(s)
        if s in self.flows: return self._tcp_local(s)
        while True:
            try: d, a = s.recvfrom(65536)
            except BlockingIOError: return
            if s is self.eth: self._from_cluster(d)
            elif s is self.sd:
                if a not in self.sd_clients: self.sd_clients.append(a)
                self._send_udp(SD_PORT, SD_PORT, self._rewrite_sd(d, False, a))
            else:
                p = self.by_sock.get(s)
                if p is not None: self._send_udp(self._vport(a), p, d)

    def _from_cluster(self, f):
        if len(f) < 18: return
        et, = struct.unpack_from('>H', f, 12); p = f[14:]
        if et != 0x8100: return
        if struct.unpack_from('>H', p, 0)[0] & 0xFFF != VLAN: return
        et, = struct.unpack_from('>H', p, 2); p = p[4:]
        if et == 0x0806 and len(p) >= 28 and p[6:8] == b'\0\1' and p[24:28] == OWN_IP:          # ARP request for the station
            self.cluster_mac = f[6:12]
            if self.qemu_port is not None:
                self.eth.sendto(f[6:12] + OWN_MAC + struct.pack('>HHH', 0x8100, VLAN, 0x0806) + p[:6] + b'\0\2' + OWN_MAC + OWN_IP + p[8:18],
                                ('127.0.0.1', self.qemu_port))
            return
        if et == 0x0800 and len(p) >= 40 and p[9] == 6 and p[12:16] == CLUSTER_IP: self.cluster_mac = f[6:12]; return self._tcp_in(p)
        if et != 0x0800 or len(p) < 28 or p[9] != 17: return
        if p[12:16] == CLUSTER_IP: self.cluster_mac = f[6:12]
        ihl = (p[0] & 15) * 4; tl, = struct.unpack_from('>H', p, 2); u = p[ihl:tl]
        if len(u) < 8: return
        sp, dp = struct.unpack_from('>HH', u, 0); data = u[8:]
        dst = p[16:20]
        if dp == SD_PORT and sp == SD_PORT:
            m = self._rewrite_sd(data, True)
            for c in self.sd_clients:
                try: self.sd.sendto(m, c)
                except OSError: pass
            return
        if dst != OWN_IP: return
        c = self.client_of.get(dp)
        if c is None: return
        try: self._svc(sp).sendto(data, c)
        except OSError: pass

    # -- TCP towards the cluster (a minimal client: the link is loss-free, no retransmission)
    def _tcp_send(self, fl, flags, data=b''):
        if self.qemu_port is None: return
        t = struct.pack('>HHIIBBHHH', fl['pc'], fl['cport'], fl['seq'], fl['ack'], 0x50, flags, 8192, 0, 0) + data
        t = t[:16] + struct.pack('>H', _csum(OWN_IP + CLUSTER_IP + struct.pack('>HH', 6, len(t)) + t)) + t[18:]
        h = struct.pack('>BBHHHBBH', 0x45, 0, 20 + len(t), self.ident & 0xFFFF, 0, 64, 6, 0) + OWN_IP + CLUSTER_IP
        self.ident += 1
        h = h[:10] + struct.pack('>H', _csum(h)) + h[12:]
        self.eth.sendto(self._frame(0x0800, h + t), ('127.0.0.1', self.qemu_port))
        fl['seq'] = (fl['seq'] + len(data) + (1 if flags & 3 else 0)) & 0xFFFFFFFF

    def _tcp_accept(self, ls):
        try: c, a = ls.accept()
        except BlockingIOError: return
        c.settimeout(2.0)
        fl = dict(sock=c, cport=self.tcp_listen[ls], pc=self.next_tport, lport=a[1], state='syn', seq=0x1000 + 0x111 * (self.next_tport & 15), ack=0, out=b'')
        self.next_tport += 1
        self.flows[c] = fl; self.flow_by_pc[fl['pc']] = fl; self.flow_by_lport[fl['lport']] = fl
        self._tcp_send(fl, 0x02)
        if self.ev: self.ev.log('SOME/IP: TCP connection to the cluster port %d (station port %d)' % (fl['cport'], fl['pc']))

    def _tcp_close(self, fl, why=''):
        self.flows.pop(fl['sock'], None); self.flow_by_pc.pop(fl['pc'], None)
        if self.flow_by_lport.get(fl['lport']) is fl: del self.flow_by_lport[fl['lport']]
        try: fl['sock'].close()
        except OSError: pass
        fl['state'] = 'closed'
        if self.ev and why: self.ev.log('SOME/IP: TCP connection to the cluster port %d closed (%s)' % (fl['cport'], why))

    def _tcp_local(self, s):
        fl = self.flows[s]
        try: d = s.recv(65536)
        except (BlockingIOError, socket.timeout): return
        except OSError: d = b''
        if not d:
            if fl['state'] == 'open': self._tcp_send(fl, 0x11)
            self._tcp_close(fl, 'by the local program'); return
        if fl['state'] == 'syn': fl['out'] += d; return
        self._tcp_data(fl, d)

    def _tcp_data(self, fl, d):
        for i in range(0, len(d), 1000): self._tcp_send(fl, 0x18, d[i:i + 1000])

    def _tcp_in(self, p):
        ihl = (p[0] & 15) * 4; tl, = struct.unpack_from('>H', p, 2)
        if p[16:20] != OWN_IP or len(p) < ihl + 20: return
        t = p[ihl:tl]; sp, dp, sq, ak, off, fl_ = struct.unpack_from('>HHIIBB', t, 0)
        fl = self.flow_by_pc.get(dp)
        if fl is None or sp != fl['cport']: return
        d = t[(off >> 4) * 4:]
        if fl_ & 4: self._tcp_close(fl, 'reset by the cluster'); return
        if fl['state'] == 'syn':
            if fl_ & 0x12 != 0x12: return
            fl['ack'] = (sq + 1) & 0xFFFFFFFF; fl['state'] = 'open'; self._tcp_send(fl, 0x10)
            if fl['out']: self._tcp_data(fl, fl['out']); fl['out'] = b''
            return
        if fl['state'] != 'open': return
        if d:
            if sq != fl['ack']: self._tcp_send(fl, 0x10); return                   # not the next bytes: say where we are
            fl['ack'] = (sq + len(d)) & 0xFFFFFFFF
            try: fl['sock'].sendall(d)
            except OSError: self._tcp_send(fl, 0x14); self._tcp_close(fl, 'local end gone'); return
            self._tcp_send(fl, 0x10)
        if fl_ & 1:
            fl['ack'] = (fl['ack'] + 1) & 0xFFFFFFFF; self._tcp_send(fl, 0x11); self._tcp_close(fl, 'by the cluster')
