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
import re
import struct
import time

from hmiemu.ports import hudterm
from hmiemu.ports.endpoints import pack_most, unpack_most

ROUTE = [('Hauptstrasse', 'right', 900), ('Ringstrasse', 'left', 600), ('Lindenallee', 'straight', 700), ('Am Markt', 'left', 400)]
SPEED_MS = 25.0                 # metres a second the demonstration route is driven at (90 km/h)
BATCH_LIMIT = 50                # data bytes of a 0x300 Set: the board's control channel holds a 64 byte page minus the port message header (docs/families/mini-digital-guidance.md section 4)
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


def split_distance(text):
    """(number text, unit text) of a distance typed as "1.4km", "1,4 km" or "300 m" (the unit defaults to m); None when it is no distance"""
    m = re.match(r'^\s*(\d+(?:[.,]\d+)?)\s*([A-Za-z]*)\s*$', text or '')
    if not m: return None
    return m.group(1).replace(',', '.'), (m.group(2) or 'm')


def metres_of_text(text):
    """metres of such a distance text (for the bar and the countdown); 0 when it is none"""
    d = split_distance(text)
    if not d: return 0
    return int(round(float(d[0]) * {'km': 1000.0, 'mi': 1609.344, 'yd': 0.9144, 'ft': 0.3048}.get(d[1].lower(), 1.0)))


def fixed_leg(street, direction, distance):
    """a route of one fixed manoeuvre: (street, direction, distance text) as the user typed them (the demonstration route's defaults for what is empty);
    the distance does not count down. Returns (route, shown distance (number, unit) or None)"""
    d = split_distance(distance) if distance else None
    metres = metres_of_text(distance) if d else ROUTE[0][2]
    return [(street or ROUTE[0][0], direction or ROUTE[0][1], metres)], d


class Session:
    """One guidance session towards the running unit. step(now) returns the messages due as [(fblock, instance, function, operation, data)]
    and events [(state, text)]; on_message(msg) takes what the unit sent (unpack_most) and returns answers and events the same way."""

    def __init__(self, g, route=None, shown=None, target=None):
        """route: [(street, direction, metres)], default the demonstration route; shown: (number, unit) kept on the display instead of the
        counting down distance (a fixed manoeuvre typed by the user)"""
        self.route = route or ROUTE; self.shown = shown
        # inlet "batch" (the MINI digital cluster): its wrapper refuses every drawing call but takes a batch of them in the function 0x300 Set (records
        # {fkt << 4 | operation u16, length u16, data}, at most 50 bytes a Set); the arrow is a double buffer (handles arrow, arrow2): drawn in the hidden one,
        # then SwitchVisibility 0x20E [hide][show]. late_s: how long the sender waits for the picture-format request 52/CFF before it starts without it.
        # The set-up Sets go settle_s after the registry question; the drawing goes as soon as they are out and the unit has asked for the picture format (its answer
        # is what makes the HMI take the visibility calls, docs/families/mini-digital-guidance.md section 12), at the latest draw_after_s after the set-up.
        # target "hud": the head unit selects the HUD for its navigation (HUDSelection, function C01, the value the plugin sends); the unit then draws the guidance in the HUD's own
        # navigation widget instead of the instrument display's (the HUD wins when both are selected, docs/families/mini-digital-guidance.md section 6)
        self.hud = target == 'hud' and bool(g.get('hud_select'))
        self.batch = g.get('inlet') == 'batch'; self.late = g.get('late_s', LATE_S); self.vis = None
        self.subscribed = set(); self.cff = False; self.settle = g.get('settle_s', 20.0); self.draw_after = g.get('draw_after_s', 30.0); self.t_setup = None      # batch: the set-up Sets this long after the registry question, the drawing this long after them
        self.g = g; self.src = int(g.get('source', '100'), 16); self.fb = int(g.get('fblock', '82'), 16); self.inst = int(g.get('instance', '0'), 16)
        self.names = hudterm.NBT if g.get('names') == 'nbt' else hudterm.CIC; self.dialect = g.get('dialect', '6wb')
        self.reg = {tuple(int(x, 16) for x in e.split('.')) for e in g.get('registry', ['52.0'])}
        self.h = {k: int(str(v), 16) for k, v in g['handles'].items()}
        a = g.get('arrow_area') or [0, 0] + list(g.get('arrow_box', [126, 77])); self.box = (a[2] - a[0], a[3] - a[1], a[0], a[1]); self.gap = g.get('gap_ms', 100) / 1000.0; self.tick = g.get('update_ms', 1000) / 1000.0
        self.state = 'waiting'; self.next_cfg = 0.0; self.asked = False; self.asked_at = None; self.q = []; self.next_send = 0.0; self.next_upd = None
        self.leg = 0; self.left = float(self.route[0][2]); self.last = None; self.idx = [0]; self.t_last = None; self.sent = 0

    def _pack(self, calls):
        """the messages for terminal calls: one each (operation 6, StartResultAck), or with the batch inlet records packed into 0x300 Sets"""
        if not self.batch: return [(self.fb, self.inst, fkt, 6, data) for fkt, data in calls if fkt != 'wait']
        out = []; cur = b''
        for fkt, data in calls:
            if fkt == 'wait': continue
            r = struct.pack('>HH', fkt << 4 | 6, len(data)) + data
            if len(r) > BATCH_LIMIT: continue                                       # a call that cannot go in a Set is left out
            if len(cur) + len(r) > BATCH_LIMIT: out.append((self.fb, self.inst, 0x300, 0, cur)); cur = b''
            cur += r
        if cur: out.append((self.fb, self.inst, 0x300, 0, cur))
        return out

    def _terminal(self, steps):
        self.q += self._pack(hudterm.calls(steps, self.names, self.idx, self.dialect))

    def _start_setup(self, now):
        """batch inlet, first part: the terminal's set-up (the unit takes it before it has asked for the picture format; it asks after it)"""
        self.state = 'setup'; self.t_setup = now
        if self.hud: self.q.append((self.fb, self.inst, 0xC01, 0, bytes.fromhex(self.g['hud_select'])))      # HUDSelection (a property Set, exactly two bytes)
        self._terminal(['setup'] + ['raw:%s' % r for r in self.g.get('setup_raw', [])])
        return [('network', 'terminal set-up sent; the drawing follows once the cluster has asked for the picture format (at the latest in %d s)' % self.draw_after)]

    def _start_draw(self, now):
        h = self.h; self.state = 'session'
        self._terminal(['show:' + ','.join('0x%X' % h[k] for k in ('frame', 'street', 'distance', 'unit', 'bar', 'arrow') if k in h)])
        self.vis = h['arrow']; self._show_leg(force=True); self.next_upd = now + self.tick
        return [('session', 'guidance sent')]

    def _start(self, now, why='the cluster asked for the navigation'):
        h = self.h; self.state = 'session'
        self._terminal(['setup'] + ['raw:%s' % r for r in self.g.get('setup_raw', [])])
        show = ['show:' + ','.join('0x%X' % h[k] for k in ('frame', 'street', 'distance', 'unit', 'bar', 'arrow') if k in h)]
        if self.batch:                                                              # the handles are shown before they get their contents
            self._terminal(show); self.vis = h['arrow']; self._show_leg(force=True)
        else:
            self._show_leg(force=True); self._terminal(show + ['step:0x%X:1' % h.get('frame', 1)])
        self.next_upd = now + self.tick
        return [('session', why + '; terminal set-up and guidance sent')]

    def _show_leg(self, force=False):
        h = self.h; street, kind, _ = self.route[self.leg]; num, unit = self.shown or distance_text(self.left)
        bar = int(round(min(self.left, 300.0) / 300.0 * 255))      # the bar shows the last 300 m
        cur = (street, kind, num, unit, bar); old = self.last or (None,) * 5; steps = []
        if force or cur[0] != old[0]: steps.append('text:0x%X:%s' % (h['street'], street))
        if force or cur[1] != old[1]:
            if self.batch and 'arrow2' in h:                                        # into the hidden buffer, then the switch
                hid = h['arrow2'] if self.vis == h['arrow'] else h['arrow']
                steps += ['clear:0x%X' % hid, 'poly:0x%X:%s' % (hid, arrow(kind, *self.box)), 'raw:20e:%04x%04x' % (self.vis, hid)]; self.vis = hid
            else: steps += ['clear:0x%X' % h['arrow'], 'poly:0x%X:%s' % (h['arrow'], arrow(kind, *self.box))]
        if force or cur[2] != old[2]: steps.append('text:0x%X:%s' % (h['distance'], num))
        if force or cur[3] != old[3]: steps.append('text:0x%X:%s' % (h['unit'], unit))
        if 'bar' in h and (force or cur[4] != old[4]): steps.append('bar:0x%X:%d' % (h['bar'], bar))
        self.last = cur; self._terminal(steps)
        return cur

    def on_message(self, m, now):
        dev, fb, inst, fkt, op, data = m; out = []; ev = []
        if fb == 2 and fkt == 0xA01 and op == 1 and len(data) >= 2:                  # a question to the central registry
            if not self.asked:
                self.asked = True; self.asked_at = now; ev.append(('network', 'the cluster is configured and asks the registry'))
                for m in ([] if self.hud else self.g.get('link_on', [])): ev.append(('link', m))          # the network is up: now the selection that makes the cluster ask for the navigation
            if (data[0], data[1]) in self.reg: out.append((2, 0, 0xA01, 0xC, bytes([self.src >> 8, self.src & 255, data[0], data[1]])))
        elif fb == 0x52 and fkt == 0x001 and op == 0 and len(data) >= 2 and self.g.get('status'):      # the unit subscribes to a property of the navigation (a list of FktIDs): answered with its Status
            ident = '%x' % int.from_bytes(bytes(data[-2:]), 'big')
            st = self.g['status'].get(ident)
            if st is not None:
                out.append((0x52, inst, int(ident, 16), 0xC, bytes.fromhex(st)))
                if ident not in self.subscribed: self.subscribed.add(ident); ev.append(('network', 'the cluster subscribes to %s of the navigation (answered)' % ident.upper()))
        elif fb == 0x52 and fkt == 0xCFF and op == 2:                                # the picture format the cluster wants: answered, first byte 0
            ans = self.g.get('cff_answer', '00')                                     # controls guidance.cff_answer: hex, or 'echo' (the cluster's own request data)
            out.append((0x52, inst, 0xCFF, 0xC, bytes(data) if ans == 'echo' else bytes.fromhex(ans)))
            if self.batch and not self.cff: self.cff = True; ev.append(('network', 'the cluster asks the navigation for its picture format (answered)'))
            if self.state == 'waiting' and not self.batch: ev += self._start(now)
        return out, ev

    def step(self, now):
        out = []; ev = []
        if not self.asked and now >= self.next_cfg:                                   # the network master: configuration OK
            out.append((2, 0, 0xA00, 0xC, b'\x01')); self.next_cfg = now + 2.0
        if self.batch:
            if self.state == 'waiting' and self.asked and now - self.asked_at >= self.settle: ev += self._start_setup(now)
            elif self.state == 'setup' and ((self.cff and not self.q) or now - self.t_setup >= self.draw_after): ev += self._start_draw(now)      # at once when the set-up is out and the picture format was asked (and answered); else after draw_after
        elif self.state == 'waiting' and self.asked and now - self.asked_at > self.late:     # it asks 52/CFF once a run: a probe started later goes on without
            ev += self._start(now, 'the cluster asks the registry but not for the picture format (asked once a run, earlier)')
        if self.next_upd is not None and now >= self.next_upd:
            dt = now - (self.t_last or now); self.t_last = now; self.next_upd = now + self.tick
            if self.shown is None:                                                    # the demonstration route is driven; a typed manoeuvre stands still
                self.left -= SPEED_MS * max(dt, self.tick)
                if self.left <= 0:
                    self.leg = (self.leg + 1) % len(self.route); self.left = float(self.route[self.leg][2])
                    ev.append(('manoeuvre', 'next: %s, %s in %d m' % (self.route[self.leg][1], self.route[self.leg][0], self.left)))
            if not self.q: self._show_leg()
        if self.q and now >= self.next_send:
            out.append(self.q.pop(0)); self.next_send = now + self.gap
        return out, ev

    def stop_calls(self):
        """what a navigation sends when the guidance ends: everything it showed hidden"""
        if self.state != 'session': return []
        return self._pack(hudterm.calls(['hide:' + ','.join('0x%X' % v for v in self.h.values())], self.names, dialect=self.dialect))

    def pack(self, msg):
        fb, inst, fkt, op, data = msg; self.sent += 1
        return pack_most(self.src, fb, inst, fkt, op, data)


def run(ev, controls, port, sock, stop, end=None, leg=None, link=None, target=None):
    """the session's loop on the given UDP socket until stop (a list that becomes non-empty) or end (a time.time()); leg = (street, direction,
    distance text) for one fixed manoeuvre instead of the demonstration route; link(<"id:data" hex>) sends a message to the stand-in of the function
    processor over the run's CAN-style port (the controls' guidance `link_on` / `link_off`: the MINI digital cluster's Kombi selection)"""
    import select
    s = Session(controls['guidance'], *(fixed_leg(*leg) if leg else (None, None)), target=target); dest = ('127.0.0.1', port); got = 0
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
        for st, text in evs:
            if st == 'link':
                if link: link(text)
            else: ev.emit('guidance', state=st, text=text)
    for m in controls['guidance'].get('link_off', []):
        if link: link(m)
    for msg in s.stop_calls():
        try: sock.sendto(s.pack(msg), dest); time.sleep(s.gap)
        except OSError: pass
    ev.emit('probe', what='guidance', sent=s.sent, received=got, state=s.state)
    return s
