"""Route guidance over MOST: `probe <family> guidance` for the F-series clusters whose HUD terminal (FBlock 0x82) takes a head unit's calls
(docs/PORTS.md section 4, docs/CONTROLS.md section 2). The probe plays the two devices the cluster talks to on the ring:

- the network master (FBlock 02): Configuration.Status OK (function A00) until the cluster asks the central registry (A01), and the
  registry's answers for the FBlocks the family's controls list (the navigation, 52/00);
- the navigation (FBlock 52) and its head unit: the answer to the picture-format request 52/CFF (first byte 0), then the terminal's
  start (ReleaseInstance, CreateInstance for every name, the frame set-up) and a demonstration route: street, distance with unit,
  the distance bar and an arrow, the distance counting down and the next manoeuvre following.

Every message goes to the run's MOST port (hmiemu/ports/endpoints.py pack_most) with the master's address as the source; what the cluster
sends to other devices comes back on the same socket. The terminal's own answers go by MOST High over the packet channel, which the
emulation does not carry: whether a call was drawn is seen only in the pictures.

The family's controls file has a section `guidance` (docs/CONTROLS.md): transport "most", source (hex), fblock and instance of the terminal,
names ("cic" or "nbt", hmiemu/ports/hudterm.py), registry ("<fblock>.<instance>", ...), and the handles of street, distance, unit, bar,
arrow and frame, with the arrow's box (width, height)."""
import time

from hmiemu.ports import hudterm
from hmiemu.ports.endpoints import pack_most, unpack_most

ROUTE = [('Hauptstrasse', 'right', 900), ('Ringstrasse', 'left', 600), ('Lindenallee', 'straight', 700), ('Am Markt', 'left', 400)]
SPEED_MS = 25.0                 # metres a second the demonstration route is driven at (90 km/h)
LATE_S = 5.0                    # seconds of registry questions without a picture-format request before the session starts anyway


def arrow(kind, w, h, x0=0, y0=0):
    """a filled arrow polygon for the box w x h at (x0, y0): 'straight', 'right' or 'left' (points as 'x,y x,y ...')"""
    sx, sy = w / 126.0, h / 77.0
    if kind == 'straight': pts = [(43, 40), (63, 8), (83, 40), (69, 40), (69, 72), (57, 72), (57, 40)]
    else:
        pts = [(52, 72), (52, 30), (82, 30), (82, 16), (106, 36), (82, 56), (82, 42), (64, 42), (64, 72)]
        if kind == 'left': pts = [(126 - x, y) for x, y in pts]
    return ' '.join('%d,%d' % (x0 + round(x * sx), y0 + round(y * sy)) for x, y in pts)


def distance_text(m):
    """(number text, unit text) as a navigation shows it"""
    if m >= 1000: return ('%.1f' % (m / 1000.0)), 'km'
    if m >= 100: return '%d' % (int(m) // 50 * 50), 'm'
    return '%d' % (int(m) // 10 * 10), 'm'


class Session:
    """One guidance session towards the running unit. step(now) returns the messages due as [(fblock, instance, function, operation, data)]
    and events [(state, text)]; on_message(msg) takes what the unit sent (unpack_most) and returns answers and events the same way."""

    def __init__(self, g):
        self.g = g; self.src = int(g.get('source', '100'), 16); self.fb = int(g.get('fblock', '82'), 16); self.inst = int(g.get('instance', '0'), 16)
        self.names = hudterm.NBT if g.get('names') == 'nbt' else hudterm.CIC; self.dialect = g.get('dialect', '6wb')
        self.reg = {tuple(int(x, 16) for x in e.split('.')) for e in g.get('registry', ['52.0'])}
        self.h = {k: int(str(v), 16) for k, v in g['handles'].items()}
        a = g.get('arrow_area') or [0, 0] + list(g.get('arrow_box', [126, 77])); self.box = (a[2] - a[0], a[3] - a[1], a[0], a[1]); self.gap = g.get('gap_ms', 100) / 1000.0; self.tick = g.get('update_ms', 1000) / 1000.0
        self.state = 'waiting'; self.next_cfg = 0.0; self.asked = False; self.asked_at = None; self.q = []; self.next_send = 0.0; self.next_upd = None
        self.leg = 0; self.left = float(ROUTE[0][2]); self.last = None; self.idx = [0]; self.t_last = None; self.sent = 0

    def _terminal(self, steps):
        for fkt, data in hudterm.calls(steps, self.names, self.idx, self.dialect):
            if fkt != 'wait': self.q.append((self.fb, self.inst, fkt, 6, data))      # operation 6: StartResultAck

    def _start(self, now, why='the cluster asked for the navigation'):
        h = self.h; self.state = 'session'
        self._terminal(['setup'] + ['raw:%s' % r for r in self.g.get('setup_raw', [])])
        self._show_leg(force=True)
        self._terminal(['show:' + ','.join('0x%X' % h[k] for k in ('frame', 'street', 'distance', 'unit', 'bar', 'arrow') if k in h), 'step:0x%X:1' % h.get('frame', 1)])
        self.next_upd = now + self.tick
        return [('session', why + '; terminal set-up and guidance sent')]

    def _show_leg(self, force=False):
        h = self.h; street, kind, _ = ROUTE[self.leg]; num, unit = distance_text(self.left)
        bar = int(round(min(self.left, 300.0) / 300.0 * 255))
        cur = (street, kind, num, unit, bar); old = self.last or (None,) * 5; steps = []
        if force or cur[0] != old[0]: steps.append('text:0x%X:%s' % (h['street'], street))
        if force or cur[1] != old[1]: steps += ['clear:0x%X' % h['arrow'], 'poly:0x%X:%s' % (h['arrow'], arrow(kind, *self.box))]
        if force or cur[2] != old[2]: steps.append('text:0x%X:%s' % (h['distance'], num))
        if force or cur[3] != old[3]: steps.append('text:0x%X:%s' % (h['unit'], unit))
        if 'bar' in h and (force or cur[4] != old[4]): steps.append('bar:0x%X:%d' % (h['bar'], bar))
        self.last = cur; self._terminal(steps)
        return cur

    def on_message(self, m, now):
        dev, fb, inst, fkt, op, data = m; out = []; ev = []
        if fb == 2 and fkt == 0xA01 and op == 1 and len(data) >= 2:                  # a question to the central registry
            if not self.asked: self.asked = True; self.asked_at = now; ev.append(('network', 'the cluster is configured and asks the registry'))
            if (data[0], data[1]) in self.reg: out.append((2, 0, 0xA01, 0xC, bytes([self.src >> 8, self.src & 255, data[0], data[1]])))
        elif fb == 0x52 and fkt == 0xCFF and op == 2:                                # the picture format the cluster wants: answered, first byte 0
            out.append((0x52, inst, 0xCFF, 0xC, b'\x00'))
            if self.state == 'waiting': ev += self._start(now)
        return out, ev

    def step(self, now):
        out = []; ev = []
        if not self.asked and now >= self.next_cfg:                                   # the network master: configuration OK
            out.append((2, 0, 0xA00, 0xC, b'\x01')); self.next_cfg = now + 2.0
        if self.state == 'waiting' and self.asked and now - self.asked_at > LATE_S:     # it asks 52/CFF once a run: a probe started later goes on without
            ev += self._start(now, 'the cluster asks the registry but not for the picture format (asked once a run, earlier)')
        if self.next_upd is not None and now >= self.next_upd:
            dt = now - (self.t_last or now); self.t_last = now; self.next_upd = now + self.tick
            self.left -= SPEED_MS * max(dt, self.tick)
            if self.left <= 0:
                self.leg = (self.leg + 1) % len(ROUTE); self.left = float(ROUTE[self.leg][2])
                ev.append(('manoeuvre', 'next: %s, %s in %d m' % (ROUTE[self.leg][1], ROUTE[self.leg][0], self.left)))
            if not self.q: self._show_leg()
        if self.q and now >= self.next_send:
            out.append(self.q.pop(0)); self.next_send = now + self.gap
        return out, ev

    def stop_calls(self):
        """what a navigation sends when the guidance ends: everything it showed hidden"""
        if self.state != 'session': return []
        return [(self.fb, self.inst, fkt, 6, data) for fkt, data in hudterm.calls(['hide:' + ','.join('0x%X' % v for v in self.h.values())], self.names, dialect=self.dialect)]

    def pack(self, msg):
        fb, inst, fkt, op, data = msg; self.sent += 1
        return pack_most(self.src, fb, inst, fkt, op, data)


def run(ev, controls, port, sock, stop, end=None):
    """the session's loop on the given UDP socket until stop (a list that becomes non-empty) or end (a time.time())"""
    import select
    s = Session(controls['guidance']); dest = ('127.0.0.1', port); got = 0
    ev.emit('guidance', state='waiting', text='waiting for the cluster to attach to the network and ask for the navigation')
    while not stop:
        now = time.time()
        if end and now >= end: break
        out, evs = s.step(now)
        r, _, _ = select.select([sock], [], [], 0.02)
        if r:
            while True:
                try: d, _a = sock.recvfrom(4096)
                except (BlockingIOError, OSError): break
                m = unpack_most(d)
                if m is None: continue
                got += 1; a, e2 = s.on_message(m, now); out += a; evs += e2
        for msg in out:
            try: sock.sendto(s.pack(msg), dest)
            except OSError: pass
        for st, text in evs: ev.emit('guidance', state=st, text=text)
    for msg in s.stop_calls():
        try: sock.sendto(s.pack(msg), dest); time.sleep(s.gap)
        except OSError: pass
    ev.emit('probe', what='guidance', sent=s.sent, received=got, state=s.state)
    return s
