"""Live bus files of a run, as the QEMU board minikss and HudRun (HUD_CAN_LIVE) use them: the run's port bridge
(hmiemu/ports/endpoints.py) appends a line to <prefix>.in for every message its UDP port receives; the runner reads the file as it
grows and appends a line to <prefix>.out for every message the unit sends.

CAN lines:  in  "<hex id> <hex data>"                                          out "<ms> <hex id> <hex data>"
MOST lines: in  "<hex source> <hex fblock> <hex instance> <hex function> <hex operation> [<hex data>]"
            out "<ms> <hex target> <hex fblock> <hex instance> <hex function> <hex operation> [<hex data>]"
(ms: wall-clock milliseconds since the runner opened the files; '#' starts a comment.)"""
import os
import time


class LiveFile:
    def __init__(self, prefix, check_every=1):
        self.inp = prefix + '.in'
        if not os.path.exists(self.inp): open(self.inp, 'a').close()
        self.f = open(self.inp, 'rb'); self.pos = 0; self.part = b''; self.q = []; self.n = 0; self.every = max(1, check_every)
        self.out = open(prefix + '.out', 'a'); self.t0 = time.time(); self.taken = 0

    def _read(self):
        self.n += 1
        if self.n % self.every: return
        try: size = os.fstat(self.f.fileno()).st_size
        except OSError: return
        if size <= self.pos: return
        self.f.seek(self.pos); d = self.f.read(size - self.pos); self.pos += len(d)
        *done, self.part = (self.part + d).split(b'\n')
        for ln in done:
            w = ln.decode('ascii', 'replace').split('#')[0].split()
            if w: self.q.append(w)

    def lines(self):
        """every complete line that came since the last call, as lists of words (comments and empty lines dropped)"""
        self._read(); out, self.q = self.q, []
        self.taken += len(out); return out

    def next(self):
        """one line at a time (a bus carries one message after the other): the oldest waiting line, or None"""
        if not self.q: self._read()
        if not self.q: return None
        self.taken += 1; return self.q.pop(0)

    def sent(self, *words):
        self.out.write('%d %s\n' % (int((time.time() - self.t0) * 1000), ' '.join(words))); self.out.flush()


def can_frame(w):
    """'<hex id> <hex data>' words -> (id, bytes) or None"""
    try: return int(w[0], 16), bytes.fromhex(w[1] if len(w) > 1 else '')[:8]
    except ValueError: return None


def most_msg(w):
    """'<source> <fblock> <instance> <function> <operation> [<data>]' words -> (source, fblock, instance, function, operation, data) or None"""
    if len(w) < 5: return None
    try: return tuple(int(x, 16) for x in w[:5]) + (bytes.fromhex(w[5]) if len(w) > 5 else b'',)
    except ValueError: return None
