"""The Android Auto cluster map of LIVI as the picture of the cluster's picture-in-picture input (docs/INTERFACE.md, `bridge livi --video-source aa-cluster`).

Android Auto lets a head unit declare a second display, the instrument cluster; Google Maps then draws a separate map for it (the NBT-AAD project
does this on a real G30). LIVI declares it and receives the stream (H.264). A helper of LIVI that is built with the video tap (LIVI patch
`livi-aa/src/tap.rs`; not part of LIVI's release) copies the phone's video to a local port when it runs with LIVI_VIDEO_TAP=<port>:

  record = u32 LE length of what follows | u8 channel (3 main screen, 19 cluster) | u64 LE timestamp (ns) | H.264 in Annex B form
  a client that connects late first receives each channel's last codec configuration and the frames since its last key frame.

The phone sends the cluster stream only while LIVI shows the cluster content (its Action::Show with screen cluster and front cluster; LIVI core
socket, hmiemu/ports/livi_core.py).

AaTap reads the records. ClusterDecoder runs ffmpeg (found on the PATH or in HMIEMU_FFMPEG; nothing is installed) as a child process that decodes
the cluster channel, scales and crops it to the picture size the cluster asked for and hands raw BGRA pictures back, at most FPS a second."""
import os
import queue
import shutil
import socket
import struct
import subprocess
import threading
import time

CLUSTER_CHANNEL = 19
MAIN_CHANNEL = 3
FPS = 8
RETRY_S = 2.0


def find_ffmpeg(environ=None):
    env = os.environ if environ is None else environ
    path = env.get('HMIEMU_FFMPEG') or shutil.which('ffmpeg')
    if path and os.path.isfile(path) and os.access(path, os.X_OK): return path, None
    return None, 'no ffmpeg: install it (for example brew install ffmpeg) or set HMIEMU_FFMPEG to it'


class AaTap:
    """A client of the video tap. tick() connects (and again after a loss), on_readable() returns [(channel, timestamp, data)]."""

    def __init__(self, port):
        self.port = port; self.sock = None; self.buf = b''; self.next_try = 0.0; self.connected = False

    def sockets(self): return [self.sock] if self.sock else []

    def tick(self, now):
        """True when the connection was made just now"""
        if self.sock or now < self.next_try: return False
        s = socket.socket(); s.settimeout(0.5)
        try: s.connect(('127.0.0.1', self.port))
        except OSError: s.close(); self.next_try = now + RETRY_S; return False
        s.setblocking(False); self.sock = s; self.buf = b''; self.connected = True
        return True

    def _lose(self):
        if self.sock: self.sock.close()
        self.sock = None; self.connected = False; self.next_try = time.time() + RETRY_S

    def on_readable(self):
        out = []
        try: d = self.sock.recv(1 << 20)
        except BlockingIOError: return out
        except OSError: d = b''
        if not d: self._lose(); return out
        self.buf += d
        while len(self.buf) >= 4:
            n, = struct.unpack_from('<I', self.buf, 0)
            if n < 9 or n > 32 << 20: self._lose(); return out                       # not a tap
            if len(self.buf) < 4 + n: break
            rec, self.buf = self.buf[4:4 + n], self.buf[4 + n:]
            out.append((rec[0], struct.unpack_from('<Q', rec, 1)[0], rec[9:]))
        return out

    def close(self):
        if self.sock: self.sock.close()
        self.sock = None


def nal_types(data):
    """the types of the NAL units of an Annex B chunk"""
    out = []; i = data.find(b'\0\0\1')
    while i >= 0 and i + 3 < len(data):
        out.append(data[i + 3] & 31); i = data.find(b'\0\0\1', i + 3)
    return out


class ClusterDecoder:
    """ffmpeg as a child: Annex B H.264 in, BGRA pictures of w x h out. feed() queues the data (the oldest is dropped when the decoder lags),
    take() gives the newest picture not yet taken."""

    def __init__(self, ffmpeg, w, h, fps=FPS):
        self.ffmpeg = ffmpeg; self.fps = fps; self.proc = None; self.w = w; self.h = h
        self.q = queue.Queue(maxsize=400); self.latest = None; self.taken = 0; self.count = 0; self.errors = b''; self.lock = threading.Lock()
        self.cfg = None; self.gop = []; self.gop_bytes = 0          # what a restarted decoder needs: the last configuration and the frames since the last key frame
        self._start()

    def _start(self):
        vf = 'fps=%d,scale=%d:%d:force_original_aspect_ratio=increase,crop=%d:%d,format=bgra' % (self.fps, self.w, self.h, self.w, self.h)
        self.proc = subprocess.Popen([self.ffmpeg, '-hide_banner', '-loglevel', 'error', '-fflags', '+discardcorrupt', '-flags', 'low_delay',
                                      '-probesize', '32', '-analyzeduration', '0', '-f', 'h264', '-i', 'pipe:0', '-an', '-vf', vf, '-f', 'rawvideo', 'pipe:1'],
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=0)
        p = self.proc
        threading.Thread(target=self._write, args=(p,), daemon=True).start()
        threading.Thread(target=self._read, args=(p,), daemon=True).start()
        threading.Thread(target=self._err, args=(p,), daemon=True).start()

    def _write(self, p):
        while p.poll() is None and p is self.proc:
            try: d = self.q.get(timeout=0.5)
            except queue.Empty: continue
            try: p.stdin.write(d)
            except (OSError, ValueError): return

    def _read(self, p):
        n = self.w * self.h * 4
        while p is self.proc:
            b = b''
            while len(b) < n:
                try: c = p.stdout.read(n - len(b))
                except (OSError, ValueError): return
                if not c: return
                b += c
            with self.lock: self.latest = b; self.count += 1

    def _err(self, p):
        try:
            for line in iter(p.stderr.readline, b''): self.errors = (self.errors + line)[-2000:]
        except (OSError, ValueError): pass

    def set_size(self, w, h):
        if (w, h) == (self.w, self.h): return
        self.close_proc(); self.w, self.h = w, h; self.latest = None; self.taken = self.count
        self._restart()

    def _restart(self):
        self.q = queue.Queue(maxsize=400); self._start()
        for d in ([self.cfg] if self.cfg else []) + self.gop: self._put(d)      # the phone sends a key frame rarely: start from the last one

    def _put(self, data):
        try: self.q.put_nowait(data)
        except queue.Full: pass

    def feed(self, data):
        t = nal_types(data)
        if 7 in t or 8 in t: self.cfg = data
        if 5 in t: self.gop = [data]; self.gop_bytes = len(data)
        elif self.gop:
            self.gop.append(data); self.gop_bytes += len(data)
            if self.gop_bytes > 8 << 20: self.gop = []; self.gop_bytes = 0
        if self.proc is None or self.proc.poll() is not None: self._restart()     # the decoder ended (a broken stream): start it again
        try: self.q.put_nowait(data)
        except queue.Full:
            try: self.q.get_nowait()
            except queue.Empty: pass

    def take(self):
        """(bytes of w x h x 4 BGRA) or None"""
        with self.lock:
            if self.latest is None or self.count == self.taken: return None
            self.taken = self.count; return self.latest

    def close_proc(self):
        p, self.proc = self.proc, None
        if p:
            try: p.stdin.close()
            except (OSError, ValueError): pass
            try: p.kill(); p.wait(timeout=2)
            except (OSError, subprocess.TimeoutExpired): pass

    def close(self): self.close_proc()
