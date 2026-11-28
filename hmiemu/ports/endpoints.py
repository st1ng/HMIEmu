"""The local UDP end points of a run (docs/INTERFACE.md, "Ports") and their bridges to the board models' inputs.

- power: text datagrams "on" / "off".
- CAN: 16-byte Linux can_frame datagrams <-> the minikss board's CAN files (<prefix>.in: lines "<hex id> <hex data>" that the
  board receives; <prefix>.out: lines "<ms> <hex id> <hex data>" that the unit sent). Sent frames go to the sender of the last
  datagram received on the port, and are reported as 'can' events (at most one event per identifier and second).
- MOST: control messages (device u16, FBlock, instance, function u16, operation, length u16, data; big endian) <-> the runners' MOST files
  (hmiemu/run/livefile.py: <prefix>.in lines "<source> <fblock> <instance> <function> <operation> [<data>]" in hexadecimal that the interface
  chip stand-in delivers; <prefix>.out lines "<ms> <target> ..." that the unit sent to other devices). Sent messages go to the sender of the last
  datagram received, with the device field set to the target address.
- video: picture-in-picture frames in pieces (INTERFACE.md), put together and written whole to the file the minidig board's
  live video input reads (MINIDIG_CAPTURE with MINIDIG_CAPLIVE)."""
import os
import socket
import struct
import time


def udp_socket(port=0):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4 << 20)
    s.bind(('127.0.0.1', port)); s.setblocking(False)
    return s


def free_udp_port():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.bind(('127.0.0.1', 0)); p = s.getsockname()[1]; s.close()
    return p


def port_of(s):
    return s.getsockname()[1]


def pack_can(ident, data, ext=False):
    return struct.pack('<IB3x8s', ident | (0x80000000 if ext else 0), len(data), bytes(data).ljust(8, b'\0'))


def unpack_can(b):
    if len(b) != 16: return None
    i, n = struct.unpack_from('<IB', b, 0); n = min(n, 8)
    return i & 0x1FFFFFFF, bool(i & 0x80000000), b[8:8 + n]


class PowerPort:
    def __init__(self):
        self.sock = udp_socket()

    def read(self):
        """'on', 'off' or None for each datagram waiting"""
        out = []
        while True:
            try: d, _ = self.sock.recvfrom(64)
            except BlockingIOError: return out
            t = d.decode('ascii', 'replace').strip().lower()
            out.append(t if t in ('on', 'off') else None)


class CanFileBridge:
    def __init__(self, bus, events):
        self.bus = bus; self.ev = events; self.sock = udp_socket(); self.peer = None
        self.fin = None; self.fout_name = None; self.fout = None; self.pos = 0; self.last_ev = {}; self.rx = 0; self.tx = 0; self.pending = None
        self.ids_tx = set()
        self.forward = None                  # called with every datagram that arrives (a run that hands the bus on to another run: hud-03 and its cluster)

    def attach_pending(self):
        """the unit sleeps: frames are kept until attach() and counted (the first one wakes the unit)"""
        self.pending = []; self.rx = 0; self.fin = None

    def attach(self, prefix, keep_pending=False):
        """new run of the board: files <prefix>.in (written here) and <prefix>.out (read here)"""
        self.fin = open(prefix + '.in', 'a'); self.fout_name = prefix + '.out'; self.fout = None; self.pos = 0
        self.ids_tx = set()
        if keep_pending:
            for line in self.pending or []: self.fin.write(line)         # (None when the unit did not sleep: no wake-up frame was kept)
            self.fin.flush()
        self.pending = []

    def detach(self):
        if self.fin: self.fin.close()
        if self.fout: self.fout.close()
        self.fin = None; self.fout = None; self.pending = None

    def on_datagrams(self):
        while True:
            try: d, a = self.sock.recvfrom(64)
            except BlockingIOError: return
            self.peer = a; f = unpack_can(d)
            if f is None: continue
            if self.forward: self.forward(d)
            ident, ext, data = f; line = '%x %s\n' % (ident, data.hex())
            if self.fin is None:
                if self.pending is not None: self.pending = (self.pending + [line])[-64:]; self.rx += 1
                continue
            self.fin.write(line); self.rx += 1
            self.fin.flush()

    def poll(self):
        if self.fout is None:
            if not self.fout_name or not os.path.exists(self.fout_name): return
            self.fout = open(self.fout_name, 'r')
        self.fout.seek(self.pos)
        now = time.time()
        while True:
            line = self.fout.readline()
            if not line or not line.endswith('\n'): break
            self.pos = self.fout.tell()
            p = line.split()
            if len(p) < 2: continue
            ident = int(p[1], 16); data = bytes.fromhex(p[2]) if len(p) > 2 else b''
            self.tx += 1; self.ids_tx.add(ident)
            if self.peer:
                try: self.sock.sendto(pack_can(ident, data, ident > 0x7FF), self.peer)
                except OSError: pass
            if now - self.last_ev.get(ident, 0) >= 1.0:
                self.last_ev[ident] = now
                self.ev.emit('can', bus=self.bus, id='%X' % ident, data=data.hex().upper(), dir='tx')


def pack_most(device, fblock, inst, fkt, op, data=b''):
    return struct.pack('>HBBHBH', device, fblock, inst, fkt, op, len(data)) + bytes(data)


def unpack_most(b):
    """(device, fblock, instance, function, operation, data) or None"""
    if len(b) < 9: return None
    dev, fb, inst, fkt, op, n = struct.unpack_from('>HBBHBH', b, 0)
    if fkt > 0xFFF or op > 0xF or len(b) < 9 + n: return None
    return dev, fb, inst, fkt, op, b[9:9 + n]


class MostFileBridge:
    """The MOST port: like CanFileBridge, without the wake-up (the interface chip stand-ins hold messages until the unit has attached)."""

    def __init__(self):
        self.sock = udp_socket(); self.peer = None; self.fin = None; self.fout_name = None; self.fout = None; self.pos = 0; self.rx = 0; self.tx = 0
        self.pending = []

    def attach(self, prefix):
        self.fin = open(prefix + '.in', 'a'); self.fout_name = prefix + '.out'; self.fout = None; self.pos = 0
        for line in self.pending: self.fin.write(line)
        self.fin.flush(); self.pending = []

    def detach(self):
        if self.fin: self.fin.close()
        if self.fout: self.fout.close()
        self.fin = None; self.fout = None

    def on_datagrams(self):
        while True:
            try: d, a = self.sock.recvfrom(2048)
            except BlockingIOError: return
            self.peer = a; m = unpack_most(d)
            if m is None: continue
            line = '%x %x %x %x %x %s\n' % (m[:5] + (m[5].hex(),)); self.rx += 1
            if self.fin is None: self.pending = (self.pending + [line])[-256:]; continue
            self.fin.write(line); self.fin.flush()

    def poll(self):
        if self.fout is None:
            if not self.fout_name or not os.path.exists(self.fout_name): return
            self.fout = open(self.fout_name, 'r')
        self.fout.seek(self.pos)
        while True:
            line = self.fout.readline()
            if not line or not line.endswith('\n'): break
            self.pos = self.fout.tell(); p = line.split()
            if len(p) < 6: continue
            try: dev, fb, inst, fkt, op = (int(x, 16) for x in p[1:6]); data = bytes.fromhex(p[6]) if len(p) > 6 else b''
            except ValueError: continue
            self.tx += 1
            if self.peer:
                try: self.sock.sendto(pack_most(dev, fb, inst, fkt, op, data), self.peer)
                except OSError: pass


class VideoPort:
    """Pieces: u32 width, u32 height, u32 frame number, u32 byte offset of the piece in the frame's pixel data, then the bytes;
    big endian. A frame is taken when all width x height x 4 bytes of one frame number have come; the newest complete frame is
    laid into a picture of the input's size (top left, rest transparent black) and written to the board's video file."""

    def __init__(self, width, height):
        self.sock = udp_socket(); self.W = width; self.H = height; self.file = None
        self.cur = None; self.buf = None; self.got = 0; self.frames = 0

    def attach(self, path):
        self.file = path

    def on_datagrams(self):
        while True:
            try: d, _ = self.sock.recvfrom(65536)
            except BlockingIOError: return
            if len(d) < 16: continue
            w, h, n, off = struct.unpack_from('>IIII', d, 0); body = d[16:]
            if not (0 < w <= 4096 and 0 < h <= 4096): continue
            if self.cur != (w, h, n): self.cur = (w, h, n); self.buf = bytearray(w * h * 4); self.got = 0
            if off + len(body) > len(self.buf): continue
            self.buf[off:off + len(body)] = body; self.got += len(body)
            if self.got >= len(self.buf): self.write(w, h, bytes(self.buf)); self.cur = None

    def write(self, w, h, px):
        if not self.file: return
        out = bytearray(self.W * self.H * 4); cw = min(w, self.W) * 4
        for y in range(min(h, self.H)):
            out[y * self.W * 4:y * self.W * 4 + cw] = px[y * w * 4:y * w * 4 + cw]
        t = self.file + '.tmp'
        with open(t, 'wb') as f: f.write(out)
        os.replace(t, self.file); self.frames += 1
