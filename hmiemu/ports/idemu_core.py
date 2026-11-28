"""Client of IDEmu's web interface (docs/INTERFACE.md, `bridge idemu`).

IDEmu, an emulator of the head unit of a BMW iDrive 5 or 6 (NBT Evo), runs that head unit's software. Its virtual car holds the vehicle
signals (speed, rpm, gear, terminal state, ...), its virtual GPS the route, and a virtual Ethernet cluster (`eth_kombi`) takes the route guidance
the head unit's software sends to a G-series cluster. One request shows all of it: `GET /api/cluster` (IDEmu's docs/API.md):

  {"signals":{"vehicle_speed":0.0,"engine_rpm":800.0,"gear_position":3,"terminal_state":69,...},
   "gps":{"fix":true,"speed_kmh":0,"heading":0,"route":...,"remaining_m":n,"turn":{"dist_m":980,"angle":90,"dir":"left|right|uturn"}|null}|null,
   "eth_kombi":{"active":true,"direction":6,"direction_name":"left","distance":"450","unit":"m","road":"...",...}}

with the answer 409 while no iDrive 5 or 6 environment runs. This client polls it from a thread and presents what it finds the way the LIVI client
(hmiemu/ports/livi_core.py) presents LIVI's state, so that one command loop serves both: a select-able `sock`, `read()` giving (events, changed
sections), and a mirror `state` with the sections

  telemetry   speedKph, rpm, gear ('P', 'R', 'N', 'D'), ignition ('on', 'off'; from the terminal state)
  navigation  what the head unit's guidance says (`eth_kombi` while it is active), else the virtual GPS route's next turn; the fields are LIVI's
              (active, maneuverType, maneuverDistanceText, roadName, turnAngle). The cluster's direction numbers of `eth_kombi` (idemu/kombi.py
              DIRECTIONS: 6 left, 7 right, ...) are turned back into the iAP2 manoeuvre types the guidance writer takes (1 left, 2 right, ...: the
              inverse of the writer's own conversion; LIVI hands over the same numbers)

Checked against a stand-in of the web interface (tests/test_idemu_bridge.py) and the shapes in IDEmu's documents; not against a running IDEmu."""
import json
import os
import socket
import threading
import time
import urllib.error
import urllib.request

DEFAULT_URL = 'http://127.0.0.1:8765'
POLL_S = 0.25
FAILS = 12                                      # polls in a row that fail before the connection counts as lost (3 s)
GEARS = {0: 'P', 1: 'R', 2: 'N', 3: 'D'}        # IDEmu's gear_position (idemu/data/can_signals.json)
TERMINAL_ON = (69, 85)                          # terminal 15 and 50; 0 is terminal 30 (off), 65 terminal R (accessories)
GPS_TURNS = {'left': 1, 'right': 2, 'uturn': 4}  # the iAP2 manoeuvre types of a left turn, a right turn and a U-turn
# the cluster's direction (idemu/kombi.py DIRECTIONS) -> (iAP2 manoeuvre type, exit angle: positive = right, 0 = none); the writer's direction() maps
# back to the direction. A U-turn and a roundabout of either side give one type: the writer takes the side from the driving side.
IAP2_OF_DIRECTION = {1: (3, 0), 2: (13, 0), 3: (14, 0), 4: (47, 0), 5: (48, 0), 6: (1, 0), 7: (2, 0), 8: (4, 0), 9: (4, 0), 10: (12, 0),
                     14: (6, 0), 15: (6, 0), 25: (9, -30), 26: (9, 30), 28: (8, -30), 29: (8, 30), 32: (52, 0), 33: (53, 0), 37: (13, 0), 38: (14, 0)}


def default_url(environ=None):
    env = os.environ if environ is None else environ
    return (env.get('IDEMU_URL') or DEFAULT_URL).rstrip('/')


def _num(v):
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def telemetry_of(doc):
    """LIVI-shaped telemetry from the answer's `signals`"""
    sig = doc.get('signals') if isinstance(doc.get('signals'), dict) else {}
    out = {}
    v = _num(sig.get('vehicle_speed'))
    if v is not None: out['speedKph'] = v
    v = _num(sig.get('engine_rpm'))
    if v is not None: out['rpm'] = v
    g = _num(sig.get('gear_position'))
    if g is not None and int(g) in GEARS: out['gear'] = GEARS[int(g)]
    t = _num(sig.get('terminal_state'))
    if t is not None: out['ignition'] = 'on' if int(t) in TERMINAL_ON else 'off'
    return out


def navigation_of(doc):
    """LIVI-shaped navigation: the guidance the head unit gave the virtual cluster while it holds one, else the virtual GPS route's next turn"""
    k = doc.get('eth_kombi')
    if isinstance(k, dict) and k.get('active') and isinstance(k.get('direction'), int):
        text = ('%s %s' % (k.get('distance') or '', k.get('unit') or '')).strip()
        mt, angle = IAP2_OF_DIRECTION.get(k['direction'], (3, 0))
        return dict(active=True, maneuverType=mt, maneuverDistanceText=text, roadName=k.get('road') or '', turnAngle=angle, source='eth_kombi')
    g = doc.get('gps')
    t = g.get('turn') if isinstance(g, dict) else None
    if isinstance(t, dict) and t.get('dir') in GPS_TURNS and _num(t.get('dist_m')) is not None:
        return dict(active=True, maneuverType=GPS_TURNS[t['dir']], maneuverDistanceText='%d m' % int(t['dist_m']), roadName='',
                    turnAngle=int(t['angle']) if _num(t.get('angle')) is not None else 0, source='gps')
    return dict(active=False)


def state_of(doc):
    return dict(telemetry=telemetry_of(doc), navigation=navigation_of(doc))


def fetch(url, timeout=2.0):
    """The decoded answer of GET <url>/api/cluster. OSError when IDEmu does not answer or has no iDrive 5 / 6 environment running."""
    try:
        with urllib.request.urlopen(url.rstrip('/') + '/api/cluster', timeout=timeout) as r:
            doc = json.loads(r.read().decode('utf-8', 'replace'))
    except urllib.error.HTTPError as e:
        raise OSError('IDEmu answers %d: %s' % (e.code, 'no iDrive 5 or 6 environment is running' if e.code == 409 else e.reason))
    except urllib.error.URLError as e:
        raise OSError(str(e.reason))
    except ValueError as e:
        raise OSError('not JSON: %s' % e)
    if not isinstance(doc, dict): raise OSError('not an object')
    return doc


def _get_json(url, path, timeout=2.0):
    try:
        with urllib.request.urlopen(url.rstrip('/') + path, timeout=timeout) as r: return json.loads(r.read().decode('utf-8', 'replace'))
    except urllib.error.HTTPError as e: raise OSError('IDEmu answers %d' % e.code)
    except urllib.error.URLError as e: raise OSError(str(e.reason))
    except ValueError as e: raise OSError('not JSON: %s' % e)


def fetch_tap(url, since=0, limit=500):
    """(latest number, [message dicts]) of GET /api/most/tap: what the head unit's software said to the cluster over MOST (IDEmu's idemu/most.py tap).
    A message: seq, t, dst, src, fblock, inst, func, op, data (hex). OSError when IDEmu does not answer or has no V850 (409)."""
    d = _get_json(url, '/api/most/tap?since=%d&limit=%d' % (since, limit))
    if not isinstance(d, dict) or not isinstance(d.get('messages'), list): raise OSError('not a tap answer')
    return int(d.get('seq', 0)), d['messages']


def can_tcp_port(url):
    """the TCP port of IDEmu's CAN bus (its text server, one ID#DATA line a frame) from GET /api/run/status, or None"""
    p = (_get_json(url, '/api/run/status').get('ports') or {}).get('can')
    return int(p) if isinstance(p, int) and p > 0 else None


class CanTcp:
    """A client of IDEmu's CAN bus text server (idemu/canbus.py): every frame IDEmu's virtual car puts on the bus arrives as a line `ID#HEXDATA` (an extended
    id has more than 3 digits); a line sent to it is a frame from another node on the bus (the head unit sees it as received). `sock` is select-able;
    read() returns the frames [(id, extended, data)] or None when the connection ended."""

    def __init__(self, port, host='127.0.0.1'):
        self.sock = socket.create_connection((host, port), timeout=2.0); self.sock.setblocking(False); self.buf = b''

    def read(self):
        try: d = self.sock.recv(65536)
        except BlockingIOError: return []
        except OSError: return None
        if not d: return None
        self.buf += d; out = []
        while b'\n' in self.buf:
            line, self.buf = self.buf.split(b'\n', 1)
            idtxt, _, hx = line.strip().decode('ascii', 'replace').partition('#')
            try: out.append((int(idtxt, 16), len(idtxt) > 3, bytes.fromhex(hx)[:8]))
            except ValueError: continue
        return out

    def send(self, ident, ext, data):
        try: self.sock.sendall(('%0*X#%s\n' % (8 if ext else 3, ident, bytes(data).hex().upper())).encode('ascii')); return True
        except OSError: return False

    def close(self):
        try: self.sock.close()
        except OSError: pass


def set_upstream(url, port, timeout=1.5):
    """POST <url>/api/cluster/upstream {"port": port}: IDEmu's virtual Ethernet cluster hands the head unit's guidance frames to 127.0.0.1:port and
    gives its answers back (None: no more). True when IDEmu took it; False when it did not (not running, no environment, an older IDEmu)."""
    req = urllib.request.Request(url.rstrip('/') + '/api/cluster/upstream', data=json.dumps({'port': port}).encode(),
                                 headers={'Content-Type': 'application/json'}, method='POST')
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r: return json.loads(r.read().decode('utf-8', 'replace')).get('ok') is True
    except (OSError, ValueError, AttributeError):
        return False


class Client:
    """The same shape as livi_core.Client: connect() raises OSError when IDEmu is not there; `sock` becomes readable when something changed;
    read() returns (events, changed sections) or None when IDEmu is gone; `state` mirrors the sections."""

    def __init__(self, name='hmiemu', poll_s=POLL_S, tap=False):
        self.name = name; self.poll_s = poll_s; self.sock = None; self.state = {}; self.welcomed = False; self.tap = tap
        self._w = None; self._lock = threading.Lock(); self._queue = []; self._dead = False; self._stop = threading.Event(); self._thread = None
        self._most = []; self._tap_seq = 0

    def connect(self, url):
        first = fetch(url)
        a, b = socket.socketpair(); a.setblocking(False)
        self.sock = a; self._w = b; self.state = {}; self.welcomed = False; self._dead = False; self._queue = []; self._stop.clear()
        self._thread = threading.Thread(target=self._poll, args=(url, first), name='idemu-poll', daemon=True); self._thread.start()

    def _wake(self):
        try: self._w.send(b'x')
        except (OSError, AttributeError): pass

    def _poll_tap(self, url):
        try: seq, msgs = fetch_tap(url, self._tap_seq)
        except OSError: return                       # no V850 yet: the next poll
        if seq < self._tap_seq: self._tap_seq = 0; return        # a new environment: its ring starts again
        self._tap_seq = seq
        if msgs:
            with self._lock: self._most += msgs
            self._wake()

    def take_most(self):
        """the MOST messages (dicts as fetch_tap gives them) that came since the last call"""
        with self._lock: out, self._most = self._most, []
        return out

    def _poll(self, url, doc):
        fails = 0; last = None
        while not self._stop.is_set():
            if doc is not None:
                fails = 0; st = state_of(doc)
                if st != last:
                    last = st
                    with self._lock: self._queue.append(st)
                    self._wake()
                if self.tap: self._poll_tap(url)
            self._stop.wait(self.poll_s)
            try: doc = fetch(url)
            except OSError:
                doc = None; fails += 1
                if fails >= FAILS:
                    self._dead = True
                    try: self._w.close()                           # the reading end sees the end of the stream
                    except OSError: pass
                    return

    def close(self):
        self._stop.set()
        for s in (self.sock, self._w):
            try:
                if s: s.close()
            except OSError: pass
        self.sock = None; self._w = None; self.welcomed = False

    def act(self, kind, **fields):
        return False                                # IDEmu has no screens to switch

    def show(self, screen, front):
        return False

    def read(self):
        try:
            d = self.sock.recv(4096)
            if not d and self._dead: return None
        except BlockingIOError:
            pass
        except OSError:
            return None
        with self._lock: queue, self._queue = self._queue, []
        events = []; changed = set()
        if self._most: changed.add('most')
        for st in queue:
            if not self.welcomed:
                self.welcomed = True; events.append(('welcome', 'web interface')); changed.add('')
            for k in set(st) | set(self.state):
                if st.get(k) != self.state.get(k): changed.add(k)
            self.state = st
        if '' in changed: changed |= set(self.state)
        if self._dead and not queue and not changed: return None
        return events, changed
