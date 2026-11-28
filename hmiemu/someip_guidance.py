"""Route guidance over SOME/IP: `probe <family> guidance` for the G-series clusters (the controls file's `guidance` section has transport "someip";
docs/CONTROLS.md section 2, docs/SOMEIP.md sections 4 and 5).

The probe plays the head unit's navigation towards the running cluster, the way `bridge livi --guidance` does but with a route of its own in
place of LIVI's:

- a guidance session on the run's announced SOME/IP port of service B006 (hmiemu.ports.someip_gate.RicSession: ric_create, ric_initialize),
- the guidance writer (hmiemu.guidance.Sender, the host build of the head unit software's own writer, which is not part of HMIEmu) behind a
  local TCP gate; it is driven with a manoeuvre as the phone would give it: the iAP2 manoeuvre type, the exit angle, the distance text and the road.

The route is either one fixed manoeuvre the user typed (direction, street, distance text: it stands still) or a short demonstration route (a
right turn into Main Street and a left turn into Oak Avenue, each counted down from 300 m at 90 km/h). On the end of the probe the writer is
stepped with "no guidance" until the cluster reports the guidance removed.

Events (`guidance`): waiting, session (the session is open), shown (the cluster takes the guidance), manoeuvre (the next leg of the demonstration),
failed, cleared; the writer's own log lines go to the log."""
import select
import time

from hmiemu import guidance
from hmiemu.ports import someip_gate

# the phone's manoeuvre types of the iAP2 list the writer takes (docs/CONTROLS.md section 3): 1 turn left, 2 turn right, 3 straight ahead
KINDS = {'left': (1, -90), 'right': (2, 90), 'straight': (3, 0)}
DEMO = [('Main Street', 'right', 300), ('Oak Avenue', 'left', 300)]
SPEED_MS = 25.0                 # metres a second the demonstration is driven at (90 km/h)
CLEARS = 10                     # at most this many "no guidance" steps at the end


def nav_for(street, direction, text):
    """the phone's navigation fields (as hmiemu.guidance.man_line reads them) for one manoeuvre"""
    kind, angle = KINDS.get(direction or 'right', KINDS['right'])
    return dict(active=True, maneuverType=kind, turnAngle=angle, maneuverDistanceText=text, afterRoadName=street)


class Route:
    """what to show now: nav(now) -> (navigation fields, text of the event when the leg changed or None)"""

    def __init__(self, leg=None):
        self.fixed = bool(leg and (leg[0] or leg[1] or leg[2]))
        if self.fixed:
            street, direction, distance = leg
            self.legs = [(street or 'Main Street', direction or 'right', distance or '300 m')]
        else:
            self.legs = [(s, d, '%d m' % m) for s, d, m in DEMO]
        self.i = 0; self.metres = float(DEMO[0][2]); self.t = None

    def nav(self, now):
        street, direction, text = self.legs[self.i]
        note = None
        if not self.fixed:
            dt = 0.0 if self.t is None else now - self.t
            self.t = now; self.metres -= SPEED_MS * dt
            if self.metres <= 0:
                self.i = (self.i + 1) % len(self.legs); self.metres = float(DEMO[self.i][2]); street, direction, _ = self.legs[self.i]
                note = 'next: %s into %s' % (direction, street)
            text = '%d m' % max(10, int(self.metres) // 10 * 10)
        return nav_for(street, direction, text), note


def run(ev, args, fam, stop, end=None, leg=None):
    """the session's loop until stop (a list that becomes non-empty) or end (a time.time()). Returns None, or the text of an error that
    stopped it before it started."""
    from hmiemu import probe
    p, err = probe.announced(args, fam)
    if err: return err
    someip = p.get('someip')
    if not someip: return '%s announces no SOME/IP port: no guidance for this family' % fam
    udp = someip.get('ports', {}).get('30502')
    if not udp: return '%s does not announce the local port of the guidance service (30502)' % fam
    path, err = guidance.find_sender(args.work)
    if err: return err
    gate, ric, sender = someip_gate.TcpGate(udp), someip_gate.RicSession(udp), None
    route = Route(leg); nxt = 0.0; last_note = None
    ev.emit('guidance', state='waiting', text='waiting for the cluster to answer the guidance session (ric_create); the cluster needs about 40 seconds after its start')
    try:
        while not stop:
            now = time.time()
            if end and now >= end: break
            ric.tick(now)
            socks = gate.sockets() + ric.sockets() + ([sender] if sender else [])
            r, _, _ = select.select(socks, [], [], 0.05)
            for s in r:
                if s in gate.sockets(): gate.on_readable(s)
                elif s is ric.sock:
                    if ric.on_readable() == 'open':
                        ev.emit('guidance', state='session', text='guidance session open (handle 0xC8)')
                        sender = guidance.Sender(path, gate.port)
                elif sender is not None and s is sender:
                    for st, text in sender.on_readable(time.time()):
                        if st == 'log': ev.log(text)
                        else: ev.emit('guidance', state=st, text=text)
            if sender is not None:
                if sender.proc.poll() is not None and not sender.failed:
                    sender.failed = True; ev.emit('guidance', state='failed', text='the guidance writer ended (exit code %s)' % sender.proc.returncode)
                if now >= nxt:
                    nav, note = route.nav(now); nxt = now + guidance.TICK_S
                    sender.update(nav, now)
                    if note and note != last_note: last_note = note; ev.emit('guidance', state='manoeuvre', text=note)
        if sender is not None and sender.proc.poll() is None:            # the cluster is told that the guidance has ended
            for _ in range(CLEARS):
                now = time.time(); sender.update(None, now)
                t_end = now + guidance.TICK_S + 0.1
                while time.time() < t_end:
                    r, _, _ = select.select([sender] + gate.sockets(), [], [], 0.05)
                    for s in r:
                        if s is sender:
                            for st, text in sender.on_readable(time.time()):
                                if st == 'log': ev.log(text)
                                else: ev.emit('guidance', state=st, text=text)
                        else: gate.on_readable(s)
                if not sender.shown and not sender.guiding: break
        ev.emit('probe', what='guidance', family=fam, session=ric.state, forwarded=gate.forwarded, answered=gate.answered)
    finally:
        if sender is not None: sender.close()
        gate.close()
    return None
