"""The head unit's part of the display-sink hand-over of a G-series cluster (docs/INTERFACE.md, `bridge livi --video`; docs/SOMEIP.md, section 6).

The cluster offers service B009 "DisplaySink" and asks through it for a picture: event 8001 "new display sink" (scale as a double, width,
height, selection: 0 = head-up display 277 x 160, 1 = instrument display 620 x 313), which the head unit answers with the request-without-answer
0001 "sink switch complete" carrying the selection. Events are sent over TCP only, over the connection that the subscription names.

This class does it through the run's SOME/IP port (sd_port, and the local TCP port that reaches the cluster's 30503), driven by the caller's select
loop (sockets(), on_readable(sock), tick(now)):
  waiting      a discovery message to sd_port (every 2 s) until the cluster's offer of B009 comes back
  subscribed   a TCP connection to the local port, a subscription to event group 1 naming that connection (renewed every 10 s, 30 s to live)
Events returned: ('offered',), ('subscribed',), ('request', selection, width, height, scale), ('lost', reason)."""
import socket
import struct

SERVICE = 0xB009
EVENT = 0x8001
FIND_EVERY_S = 2.0
RENEW_EVERY_S = 10.0


def sd_message(entries, options=b'', session=1):
    body = b'\xc0\0\0\0' + struct.pack('>I', len(entries)) + entries + struct.pack('>I', len(options)) + options
    return struct.pack('>HHIHHBBBB', 0xFFFF, 0x8100, 8 + len(body), 0, session, 1, 1, 2, 0) + body


def find_message(session):
    """FindService for any instance of B009"""
    return sd_message(struct.pack('>BBBBHHB', 0, 0, 0, 0, SERVICE, 0xFFFF, 0xFF) + b'\xff\xff\xff' + struct.pack('>I', 0xFFFFFFFF), session=session)


def subscribe_message(tcp_port, session):
    """SubscribeEventgroup 1 of B009, 30 s to live, naming the TCP end point of our connection (the gateway translates it)"""
    entry = struct.pack('>BBBBHHB', 6, 0, 0, 0x10, SERVICE, 1, 1) + b'\0\0\x1e' + struct.pack('>HH', 0, 1)
    option = struct.pack('>HBB', 9, 4, 0) + bytes((127, 0, 0, 1)) + struct.pack('>BBH', 0, 6, tcp_port)
    return sd_message(entry, option, session)


def complete_message(selection):
    """the request without answer 0001 "sink switch complete" with the selection (message type 1: request no return)"""
    return struct.pack('>IIHHBBBB', (SERVICE << 16) | 1, 10, 1, 0, 1, 1, 1, 0) + bytes([selection, 0])


def sd_entries(m):
    """[(type, service, ttl)] of a SOME/IP-SD message"""
    out = []
    if len(m) < 28: return out
    le, = struct.unpack_from('>I', m, 20); ent = m[24:24 + le]
    for i in range(0, len(ent) - 15, 16):
        e = ent[i:i + 16]; out.append((e[0], struct.unpack_from('>H', e, 4)[0], int.from_bytes(e[9:12], 'big')))
    return out


class DisplaySink:
    def __init__(self, sd_port, tcp_port):
        self.sd_port = sd_port; self.tcp_port = tcp_port; self.state = 'waiting'; self.sd = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sd.setblocking(False); self.tcp = None; self.buf = b''; self.find_at = 0.0; self.sub_at = 0.0; self.session = 0

    def sockets(self): return [self.sd] + ([self.tcp] if self.tcp else [])

    def _sd_send(self, m): self.sd.sendto(m, ('127.0.0.1', self.sd_port))

    def _next(self): self.session = self.session % 0xFFFE + 1; return self.session

    def tick(self, now):
        if self.state == 'waiting' and self.tcp is None and now - self.find_at >= FIND_EVERY_S:
            self.find_at = now; self._sd_send(find_message(self._next()))
        elif self.state == 'subscribed' and now - self.sub_at >= RENEW_EVERY_S:
            self.sub_at = now; self._sd_send(subscribe_message(self.tcp.getsockname()[1], self._next()))

    def _connect(self, now):
        s = socket.socket(); s.settimeout(2.0)
        try: s.connect(('127.0.0.1', self.tcp_port))
        except OSError: s.close(); return False
        s.setblocking(False); self.tcp = s; self.buf = b''; self.sub_at = now
        self._sd_send(subscribe_message(s.getsockname()[1], self._next())); return True

    def _lose(self, why):
        if self.tcp: self.tcp.close()
        self.tcp = None; self.state = 'waiting'; self.find_at = 0.0
        return [('lost', why)]

    def on_readable(self, s, now):
        ev = []
        if s is self.sd:
            while True:
                try: d, _ = self.sd.recvfrom(65536)
                except BlockingIOError: break
                for t, svc, ttl in sd_entries(d):
                    if t == 1 and svc == SERVICE and ttl and self.tcp is None and self.state == 'waiting':
                        ev.append(('offered',))
                        if self._connect(now): self.state = 'connecting'
                    elif t == 7 and svc == SERVICE and self.state == 'connecting':
                        if ttl: self.state = 'subscribed'; ev.append(('subscribed',))
                        else: ev += self._lose('the subscription was refused')
            return ev
        if s is self.tcp:
            try: d = s.recv(65536)
            except BlockingIOError: return ev
            except OSError: d = b''
            if not d: return self._lose('the connection to the cluster ended')
            self.buf += d
            while len(self.buf) >= 8:
                n = 8 + struct.unpack_from('>I', self.buf, 4)[0]
                if n < 16 or n > 65000: return self._lose('not SOME/IP on the connection')
                if len(self.buf) < n: break
                m, self.buf = self.buf[:n], self.buf[n:]
                if m[:4] == struct.pack('>HH', SERVICE, EVENT) and len(m) >= 29:
                    scale, w, h, sel = struct.unpack_from('>dHHB', m, 16)
                    try: s.sendall(complete_message(sel))
                    except OSError: return self._lose('the connection to the cluster ended')
                    if self.state == 'connecting': self.state = 'subscribed'; ev.append(('subscribed',))      # events came: the subscription holds
                    ev.append(('request', sel, w, h, scale))
        return ev

    def close(self):
        if self.tcp: self.tcp.close()
        self.sd.close()
