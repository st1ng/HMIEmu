"""Route guidance from LIVI's navigation to a G-series cluster (docs/INTERFACE.md, `bridge livi --guidance`).

The guidance writer is not part of HMIEmu: it is the host build of the head unit software's own writer (the one run_guidance.sh of the g30
families uses; its route template is captured vendor data and stays outside the repository). Here it is a child process driven through
its standard input, one command a line (the commands that matter here; answers on standard output):

  man <type> <angle> <side> <metres> <units> <distance text>|<road>|<lanes>   ->  MAN <dir> <unit> [<distance>] [<road>] <n lanes> <kind:arrow> ...
        converts a phone's manoeuvre (iAP2 manoeuvre type, exit angle with positive = right, driving side with 1 = left-hand traffic,
        metres to it, iAP2 unit of the text: 0 km, 1 mi, 2 m, 3 yd, 4 ft, the phone's text such as "450 m", the road, lanes as
        "<status 0/1/2>/<highlighted angle, 1000 = none>/<angle>,<angle>;...") into the cluster's vocabulary with the writer's own tables
  now <ms>                                                                      the writer's clock
  tick <have> <dir> <unit> <metres> <road>|<distance>|<kind:arrow,...>       one step of the output; have 0 = no guidance
                                                                              ->  STATE shown=<0/1> failed=<0/1> inplace=<0/1>
  LOG <text>                                                                 lines the writer prints on its own

and speaks SOME/IP over TCP to the port given as its only argument (hmiemu/ports/someip_gate.py makes that reach the cluster).
LIVI's navigation fields are those of the phone's route guidance (state section `navigation`, docs/CONTROLS.md, section 3). What is
unverified: that LIVI's `maneuverType` and `turnAngle` carry the iAP2 values the writer expects for both CarPlay and Android Auto sessions;
`turnSide` is not used (its meaning in LIVI is not confirmed; the driving side is the option --left-hand-traffic)."""
import os
import re
import subprocess
import time

MAN_RE = re.compile(r'^MAN (-?\d+) (-?\d+) \[(.*)\] \[(.*)\] (\d+)((?: \S+)*)$')
STATE_RE = re.compile(r'^STATE shown=(\d) failed=(\d)')
UNIT_METRES = {'m': 1.0, 'km': 1000.0, 'mi': 1609.344, 'yd': 0.9144, 'ft': 0.3048}
BUILD_HINT = ('mkdir -p %(dir)s && c++ -std=c++11 -w -DKOMBI_HOST -I $HMIEMU_KOMBI_SRC -o %(path)s $HMIEMU_KOMBI_HARNESS '
              '(HMIEMU_KOMBI_SRC: the folder with the writer\'s kombi.h and kombitemplate.h, HMIEMU_KOMBI_HARNESS: its host harness; '
              'see hmiemu/families/g30_high/run_guidance.sh)')
TICK_S = 0.5            # the writer is meant to be stepped about this often (its lane row waits for two equal steps)


def find_sender(work, environ=None, pip=False):
    """(path, None) or (None, error text); pip: the build that names the picture-in-picture resource in its route"""
    env = os.environ if environ is None else environ
    var, name = ('HMIEMU_KOMBI_HOST_PIP', 'kombi_host_pip') if pip else ('HMIEMU_KOMBI_HOST', 'kombi_host')
    path = env.get(var) or os.path.join(work, 'tools', 'kombi_host', name)
    if os.path.isfile(path) and os.access(path, os.X_OK): return path, None
    return None, 'no guidance writer%s at %s: set %s to its host build, or build it with %s' % (
        ' with the picture-in-picture route' if pip else '', path, var, BUILD_HINT % dict(dir=os.path.dirname(path), path=path))


def clean(text, cap=100):
    """one line without the characters the commands use as separators"""
    if not isinstance(text, str): return ''
    return re.sub(r'[|\x00-\x1f\x7f]', ' ', text).strip()[:cap]


def metres_of(text):
    """whole metres from a distance text such as "450 m", "1.2 km", "0,5 mi"; 0 when it has none"""
    m = re.match(r'\s*(\d+(?:[.,]\d+)?)\s*([A-Za-z]*)', text or '')
    if not m: return 0
    return int(round(float(m.group(1).replace(',', '.')) * UNIT_METRES.get(m.group(2).lower(), 1.0)))


def lane_spec(nav):
    """the lanes of the current lane guidance as "<status>/<highlight>/<angles>;..." or ''"""
    if nav.get('laneGuidanceShown') is False: return ''
    cur = nav.get('laneGuidanceIndex')
    for g in nav.get('laneGuidance') or []:
        if isinstance(g, dict) and (cur is None or g.get('index') == cur):
            out = []
            for ln in g.get('lanes') or []:
                if not isinstance(ln, dict): continue
                hl = ln.get('highlightAngle'); st = ln.get('status')
                out.append('%d/%d/%s' % (st if st in (0, 1, 2) else 0, hl if isinstance(hl, int) else 1000,
                                         ','.join(str(a) for a in ln.get('angles') or [] if isinstance(a, int))))
            return ';'.join(out[:8])
    return ''


def man_line(nav, left_hand=False):
    """(command line, metres) for the sender's `man`, or None when LIVI is not guiding"""
    if not isinstance(nav, dict) or nav.get('active') is not True or not isinstance(nav.get('maneuverType'), int): return None
    text = clean(nav.get('maneuverDistanceText')); metres = metres_of(text)
    angle = nav.get('turnAngle') if isinstance(nav.get('turnAngle'), int) else 0
    road = clean(nav.get('afterRoadName')) or clean(nav.get('roadName'))
    lanes = lane_spec(nav)
    return 'man %d %d %d %d 2 %s|%s|%s' % (nav['maneuverType'], angle, 1 if left_hand else 0, metres, text, road, lanes), metres


def tick_line(man_reply, metres):
    """the `tick` for the converted manoeuvre (the sender's MAN answer), or None"""
    m = MAN_RE.match(man_reply)
    if not m: return None
    d, unit, dist, road, _, lanes = m.groups()
    return 'tick 1 %s %s %d %s|%s|%s' % (d, unit, metres, road, dist, ','.join(lanes.split()))


class Sender:
    """The writer as a child process plus the rhythm of its steps. update() is called from the caller's loop with LIVI's navigation (None
    when LIVI is gone), on_readable() when fileno() is readable; both return events: [(state, text)]."""

    def __init__(self, path, gate_port, left_hand=False):
        self.proc = subprocess.Popen([path, str(gate_port)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1)
        self.left = left_hand; self.pending = None; self.next_at = 0.0; self.t0 = time.monotonic()
        self.guiding = False; self.shown = False; self.failed = False; self.clears = 0; self.state = None; self.buf = ''
        self.man = None                       # the writer's last conversion: dict(dir, unit, dist, road); None while not guiding

    def fileno(self): return self.proc.stdout.fileno()

    def _write(self, line):
        try: self.proc.stdin.write(line + '\n'); self.proc.stdin.flush()
        except (OSError, ValueError): pass

    def _tick(self, line, now):
        self._write('now %d' % ((now - self.t0) * 1000 + 1000)); self._write(line)

    def update(self, nav, now):
        if now < self.next_at or self.proc.poll() is not None: return []
        ml = man_line(nav, self.left)
        if ml:
            if self.pending and now - self.pending[1] < 5.0: return []
            self._write(ml[0]); self.pending = (ml[1], now); self.guiding = True; self.clears = 0
        elif self.guiding or (self.shown and self.clears < 10):
            self.guiding = False; self.pending = None; self.man = None; self.clears += 1; self._tick('tick 0 1 3 0 |0|', now)
        self.next_at = now + TICK_S
        return []

    def on_readable(self, now):
        ev = []
        try: d = os.read(self.fileno(), 4096).decode('utf-8', 'replace')
        except (BlockingIOError, OSError): d = ''
        if not d:
            if self.proc.poll() is not None: return [('failed', 'the guidance writer ended (exit code %s)' % self.proc.returncode)]
            return ev
        self.buf += d
        while '\n' in self.buf:
            line, self.buf = self.buf.split('\n', 1); line = line.rstrip('\r')
            if line.startswith('MAN '):
                mm = MAN_RE.match(line)
                if mm and self.guiding: self.man = dict(dir=int(mm.group(1)), unit=int(mm.group(2)), dist=mm.group(3), road=mm.group(4))
                if self.pending:
                    t = tick_line(line, self.pending[0]); self.pending = None
                    if t: self._tick(t, now)
            elif line.startswith('STATE '):
                m = STATE_RE.match(line)
                if m:
                    shown, failed = m.group(1) == '1', m.group(2) == '1'
                    if failed and not self.failed: ev.append(('failed', 'the cluster did not take the guidance'))
                    elif shown and not failed and not self.shown: ev.append(('shown', 'guidance drawn'))
                    elif not shown and self.shown: ev.append(('cleared', 'guidance removed'))
                    self.shown, self.failed = shown, failed
            elif line.startswith('LOG '): ev.append(('log', 'guidance writer: ' + line[4:]))
        return ev

    def close(self):
        try: self.proc.stdin.close()
        except (OSError, ValueError): pass
        try: self.proc.terminate(); self.proc.wait(timeout=3)
        except (OSError, subprocess.TimeoutExpired): self.proc.kill()
