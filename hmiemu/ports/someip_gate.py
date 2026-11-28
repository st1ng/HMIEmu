"""A head unit's route-guidance session on the announced SOME/IP port of a G-series cluster (docs/INTERFACE.md, `bridge livi --guidance`).

Two parts, both clients of the run's SOME/IP port only (the local UDP end point it announces for the cluster's UDP port 30502, where the
cluster offers service B006, RICServiceGuidance; docs/SOMEIP.md, sections 3 to 5):

- RicSession: opens the guidance session the way the head unit's navigation does: `ric_create` (method 1) with the strings "BMW.IC.Guidance"
  and "ICGuidanceControl", an empty string and the numbers 3, 3, 1 (answer: handle 0xC8), then `ric_initialize` (method 4) with that handle.
  It repeats each step every few seconds until the cluster answers it, because the cluster does not answer before its own start-up is done.
- TcpGate: the guidance writers of head unit software speak SOME/IP over TCP, the run's port is UDP. The gate listens on a local TCP port,
  hands every message that arrives (the magic cookie 0xFFFF8000 skipped) to the B006 UDP end point from a UDP socket of its own per
  connection, and writes what the cluster answers back down that connection (one answer per request: a second copy is dropped).

Both are driven by the caller's select loop: sockets() lists what to wait for, on_readable(sock) handles one."""
import os
import socket
import struct

SERVICE = 0xB006
CLIENT_ID = 0x00B1            # ours (the writer of the guidance uses its own, the cluster does not care)
HANDLE = 0xC8
RETRY_S = 3.0


def ric_string(text):
    """u32 length | FEFF | UTF-16BE | 0000 (the length counts the byte-order mark and the terminator)"""
    b = b'\xfe\xff' + text.encode('utf-16-be') + b'\0\0'
    return struct.pack('>I', len(b)) + b


def request(method, payload, session):
    return struct.pack('>HHIHHBBBB', SERVICE, method, 8 + len(payload), CLIENT_ID, session, 1, 1, 0, 0) + payload


def create_request(session):
    return request(1, ric_string('BMW.IC.Guidance') + ric_string('ICGuidanceControl') + ric_string('') + struct.pack('>III', 3, 3, 1), session)


def initialize_request(session):
    return request(4, struct.pack('>I', HANDLE), session)


def answer_of(m):
    """(method, session, return code, payload) of a SOME/IP response of service B006 from our client, else None"""
    if len(m) < 16: return None
    svc, meth, ln, cli, sess, _, _, mtype, rc = struct.unpack('>HHIHHBBBB', m[:16])
    if svc != SERVICE or cli != CLIENT_ID or mtype != 0x80: return None
    return meth, sess, rc, m[16:8 + ln]


class RicSession:
    """state: 'create' (waiting for the answer to ric_create), 'initialize', 'open'"""

    def __init__(self, udp_port):
        self.port = udp_port; self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); self.sock.setblocking(False)
        self.state = 'create'; self.session = 0; self.sent_at = 0.0

    def sockets(self): return [self.sock]

    def tick(self, now):
        """sends the step that is due"""
        if self.state == 'open' or now - self.sent_at < RETRY_S: return
        self.session = self.session % 0xFFFE + 1; self.sent_at = now
        self.sock.sendto(create_request(self.session) if self.state == 'create' else initialize_request(self.session), ('127.0.0.1', self.port))

    def on_readable(self):
        """reads the answers; returns the new state when it changed"""
        changed = None
        while True:
            try: d, _ = self.sock.recvfrom(65536)
            except BlockingIOError: return changed
            a = answer_of(d)
            if a is None: continue
            meth, sess, rc, pl = a
            if self.state == 'create' and meth == 1 and rc == 0 and pl[:4] == struct.pack('>I', HANDLE):
                self.state = 'initialize'; self.sent_at = 0.0; changed = self.state
            elif self.state == 'initialize' and meth == 4 and rc == 0:
                self.state = 'open'; changed = self.state


def _dev_log(direction, m):
    """developers only: HMIEMU_DEV_SOMEIPLOG=<file> gets a line for every message the gate passes (method, session, type, return code, the bytes)"""
    f = os.environ.get('HMIEMU_DEV_SOMEIPLOG')
    if not f or len(m) < 16: return
    with open(f, 'a') as o: o.write('%s method %04X session %04X type %02X rc %02X len %d %s\n' % (direction, *struct.unpack('>H', m[2:4]), *struct.unpack('>H', m[10:12]), m[14], m[15], len(m) - 16, m[16:].hex()))


class TcpGate:
    def __init__(self, udp_port):
        self.udp_port = udp_port; self.listen = socket.socket(); self.listen.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.listen.bind(('127.0.0.1', 0)); self.listen.listen(4); self.listen.setblocking(False)
        self.port = self.listen.getsockname()[1]; self.conns = {}; self.by_udp = {}; self.forwarded = 0; self.answered = 0

    def sockets(self): return [self.listen] + list(self.conns) + list(self.by_udp)

    def _drop(self, tcp):
        e = self.conns.pop(tcp, None)
        if e: self.by_udp.pop(e['udp'], None); e['udp'].close()
        tcp.close()

    def on_readable(self, s):
        if s is self.listen:
            try: c, _ = self.listen.accept()
            except BlockingIOError: return
            c.settimeout(1.0); u = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); u.setblocking(False)
            self.conns[c] = dict(udp=u, buf=b'', waiting=set()); self.by_udp[u] = c
        elif s in self.conns:
            e = self.conns[s]
            try: d = s.recv(65536)
            except (BlockingIOError, socket.timeout): return
            except OSError: d = b''
            if not d: self._drop(s); return
            e['buf'] += d
            while len(e['buf']) >= 8:
                n = 8 + struct.unpack('>I', e['buf'][4:8])[0]
                if n < 16 or n > 65000: self._drop(s); return                # not SOME/IP: drop the connection
                if len(e['buf']) < n: break
                m, e['buf'] = e['buf'][:n], e['buf'][n:]
                if m[:4] == b'\xff\xff\x80\x00': continue                    # magic cookie
                _dev_log('>', m); e['waiting'].add((m[2:4], m[8:12])); e['udp'].sendto(m, ('127.0.0.1', self.udp_port)); self.forwarded += 1
        elif s in self.by_udp:
            tcp = self.by_udp[s]
            try: d, _ = s.recvfrom(65536)
            except BlockingIOError: return
            _dev_log('<', d)
            # one answer per request: a cluster may answer a request twice (seen on supra-mid), and a writer that waits for the answer to its
            # next request would take the second copy for a wrong one
            if len(d) >= 16 and d[14] in (0x80, 0x81):
                key = (d[2:4], d[8:12]); w = self.conns[tcp]['waiting']
                if key not in w: return
                w.discard(key)
            try: tcp.sendall(d); self.answered += 1
            except OSError: self._drop(tcp)

    def close(self):
        for c in list(self.conns): self._drop(c)
        self.listen.close()
