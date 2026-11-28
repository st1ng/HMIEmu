"""Tests of `bridge idemu`: the client of IDEmu's web interface, the mapping of its answer to telemetry and navigation, and the whole command against
a stand-in of the web interface (GET /api/cluster, shapes as IDEmu's docs/API.md gives them) and a stand-in of the run's CAN port. No IDEmu,
PSdZ data, firmware or emulator is needed."""
import json
import os
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from hmiemu import cli  # noqa: E402
from hmiemu.ports import idemu_core  # noqa: E402
from hmiemu.ports.endpoints import pack_most, unpack_most  # noqa: E402
from test_livi_bridge import CanSink, controls, speed_of  # noqa: E402
from test_livi_guidance import FakeService, wait_for  # noqa: E402


def doc(speed=0.0, rpm=800.0, gear=3, terminal=69, kombi=None, turn=None, gps=True):
    d = dict(signals=dict(vehicle_speed=speed, engine_rpm=rpm, gear_position=gear, terminal_state=terminal, fuel_level=50),
             gps=dict(fix=True, speed_kmh=speed, heading=0, route=None, turn=turn) if gps else None)
    if kombi is not None: d['eth_kombi'] = kombi
    return d


class FakeIdemu:
    """A web server that answers GET /api/cluster with `doc` (409 while `running` is false), like IDEmu's."""

    def __init__(self):
        self.doc = doc(); self.running = True; self.posts = []; self.tap = []; self.can_port = None; me = self

        class H(BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path.startswith('/api/most/tap') and me.running:
                    since = int(self.path.partition('since=')[2].partition('&')[0] or 0)
                    msgs = [m for m in me.tap if m['seq'] > since]
                    b = json.dumps(dict(seq=msgs[-1]['seq'] if msgs else len(me.tap), messages=msgs)).encode()
                    self.send_response(200); self.send_header('Content-Length', str(len(b))); self.end_headers(); self.wfile.write(b); return
                if self.path == '/api/run/status' and me.running:
                    b = json.dumps(dict(state='running', ports=dict(can=me.can_port))).encode()
                    self.send_response(200); self.send_header('Content-Length', str(len(b))); self.end_headers(); self.wfile.write(b); return
                if self.path != '/api/cluster' or not me.running:
                    self.send_response(409 if self.path == '/api/cluster' else 404); self.end_headers(); return
                b = json.dumps(me.doc).encode()
                self.send_response(200); self.send_header('Content-Type', 'application/json'); self.send_header('Content-Length', str(len(b))); self.end_headers()
                self.wfile.write(b)

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers.get('Content-Length') or 0)) or b'{}')
                if self.path != '/api/cluster/upstream' or not me.running:
                    self.send_response(409 if self.path == '/api/cluster/upstream' else 404); self.end_headers(); return
                me.posts.append(body.get('port'))
                b = json.dumps(dict(ok=True, upstream=body.get('port'))).encode()
                self.send_response(200); self.send_header('Content-Type', 'application/json'); self.send_header('Content-Length', str(len(b))); self.end_headers()
                self.wfile.write(b)

            def log_message(self, *a): pass

        self.srv = ThreadingHTTPServer(('127.0.0.1', 0), H)
        self.url = 'http://127.0.0.1:%d' % self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def close(self): self.srv.shutdown(); self.srv.server_close()


# ---- the mapping

def test_telemetry_of():
    t = idemu_core.telemetry_of(doc(speed=73.5, rpm=2500, gear=1, terminal=0))
    assert t == dict(speedKph=73.5, rpm=2500.0, gear='R', ignition='off')
    assert idemu_core.telemetry_of(doc(terminal=69))['ignition'] == 'on' and idemu_core.telemetry_of(doc(terminal=85))['ignition'] == 'on'
    assert idemu_core.telemetry_of(doc(terminal=65))['ignition'] == 'off'                   # terminal R (accessories)
    assert 'gear' not in idemu_core.telemetry_of(doc(gear=9))                              # not a gear IDEmu has
    assert idemu_core.telemetry_of(dict(signals=dict(vehicle_speed=True, engine_rpm='x'))) == {}   # not numbers
    assert idemu_core.telemetry_of({}) == {}


def test_navigation_prefers_the_head_units_guidance_over_the_gps_turn():
    kombi = dict(active=True, direction=6, direction_name='left', distance='450', unit='m', road='Main Street', lanes=[])
    turn = dict(dist_m=980, angle=90, dir='right')
    n = idemu_core.navigation_of(doc(kombi=kombi, turn=turn))
    assert n == dict(active=True, maneuverType=1, maneuverDistanceText='450 m', roadName='Main Street', turnAngle=0, source='eth_kombi')   # the cluster's 6 is iAP2 1
    n = idemu_core.navigation_of(doc(kombi=dict(active=False, direction=6), turn=turn))      # the cluster holds no guidance: the route's turn
    assert n == dict(active=True, maneuverType=2, maneuverDistanceText='980 m', roadName='', turnAngle=90, source='gps')
    assert idemu_core.navigation_of(doc(turn=dict(dist_m=100, angle=170, dir='uturn')))['maneuverType'] == 4
    assert idemu_core.navigation_of(doc()) == dict(active=False) and idemu_core.navigation_of(doc(gps=False)) == dict(active=False)
    assert idemu_core.navigation_of(doc(turn=dict(dist_m=100, angle=10, dir='sideways'))) == dict(active=False)


def writer_direction(type_, angle, left_hand):
    """The guidance writer's own conversion of an iAP2 manoeuvre type to the cluster's direction (a port of direction() in the head unit software's
    kombi.h, which hmiemu/guidance.py's writer is built from), to check that the mapping here goes back to the direction the cluster sent."""
    uturn = 9 if left_hand else 8; roundabout = 14 if left_hand else 15; ramp_left = angle < 0 if angle else left_hand
    if type_ in (1, 20): return 6
    if type_ in (2, 21): return 7
    if type_ in (4, 18, 26): return uturn
    if type_ in (6, 7, 19): return roundabout
    if type_ == 8: return 28 if ramp_left else 29
    if type_ == 9: return 25 if ramp_left else 26
    if type_ in (10, 12, 24, 25, 27): return 10
    if type_ in (13, 49): return 2
    if type_ in (14, 50): return 3
    if type_ == 22: return 28
    if type_ == 23: return 29
    if type_ == 47: return 4
    if type_ == 48: return 5
    if type_ == 52: return 32
    if type_ == 53: return 33
    return roundabout if 28 <= type_ <= 46 else 1


def test_every_cluster_direction_goes_back_to_itself_through_the_writer():
    for direction, (mt, angle) in idemu_core.IAP2_OF_DIRECTION.items():
        got = {writer_direction(mt, angle, lht) for lht in (False, True)}
        want = {direction}
        if direction in (8, 9): want = {8, 9}                      # a U-turn: the side comes from the driving side
        if direction in (14, 15): want = {14, 15}
        if direction in (37, 38): want = {2, 3}                    # forks are shown as the half turns
        assert direction in got or got == want or got <= want, (direction, mt, angle, got)
    n = idemu_core.navigation_of(doc(kombi=dict(active=True, direction=29, distance='1', unit='km', road='')))
    assert (n['maneuverType'], n['turnAngle'], n['maneuverDistanceText']) == (8, 30, '1 km')   # an exit to the right: type 8 with a positive angle


def test_default_url():
    assert idemu_core.default_url({}) == 'http://127.0.0.1:8765' and idemu_core.default_url({'IDEMU_URL': 'http://h:1/'}) == 'http://h:1'


# ---- the client

def test_connect_fails_without_idemu_or_without_a_running_environment():
    fake = FakeIdemu(); fake.running = False
    try:
        with pytest.raises(OSError, match='no iDrive 5 or 6 environment'): idemu_core.Client().connect(fake.url)
    finally: fake.close()
    with pytest.raises(OSError): idemu_core.Client().connect('http://127.0.0.1:1')


def test_client_reports_welcome_changes_and_the_end(monkeypatch):
    monkeypatch.setattr(idemu_core, 'FAILS', 3)
    fake = FakeIdemu(); c = idemu_core.Client(poll_s=0.05)
    try:
        c.connect(fake.url)
        got = None
        for _ in range(40):
            time.sleep(0.05); r = c.read()
            if r and r[0]: got = r; break
        assert got and got[0] == [('welcome', 'web interface')] and {'telemetry', 'navigation', ''} <= got[1]
        assert c.state['telemetry']['speedKph'] == 0.0
        assert c.read() == ([], set())                                                       # nothing changed
        fake.doc = doc(speed=50.0, turn=dict(dist_m=300, angle=-80, dir='left'))
        for _ in range(40):
            time.sleep(0.05); r = c.read()
            if r and r[1]: break
        assert r == ([], {'telemetry', 'navigation'}) and c.state['navigation']['maneuverType'] == 1
        fake.close()                                                                         # IDEmu ends: the stream ends after a few failed polls
        end = None
        for _ in range(60):
            time.sleep(0.05)
            r = c.read()
            if r is None: end = True; break
        assert end, 'the end of IDEmu was not seen'
    finally:
        c.close()
        try: fake.close()
        except Exception: pass


# ---- the command

def test_bridge_end_to_end_against_stand_ins():
    fake = FakeIdemu(); fake.running = False; sink = CanSink(); sink.start()
    p = subprocess.Popen([sys.executable, '-m', 'hmiemu', 'bridge', 'idemu', 'g30-high', '--url', fake.url, '--port', str(sink.port),
                          '--follow-ignition', '--json', '--for', '30'], cwd=ROOT, stdout=subprocess.PIPE, text=True)
    try:
        time.sleep(0.5)
        assert sink.of(0x1A1) == []                                                          # IDEmu has no environment running yet: waiting
        fake.running = True; fake.doc = doc(speed=73.0, rpm=2500, terminal=69)
        deadline = time.time() + 15
        while time.time() < deadline and not sink.of(0x1A1): time.sleep(0.1)
        sp = sink.of(0x1A1)
        assert sp and {speed_of(d) for _, d in sp[-3:]} == {73.0}
        assert sink.of(0x0F3) and sink.of(0x03C), 'rpm, and the ignition from the terminal state (15: on)'
        fake.doc = doc(speed=0.0, rpm=0, terminal=0); time.sleep(1.2)                          # terminal 30: the ignition goes off
        fake.doc = doc(speed=12.0, rpm=1200, terminal=69, turn=dict(dist_m=300, angle=-80, dir='left')); time.sleep(1.0)
        assert speed_of(sink.of(0x1A1)[-1][1]) == 12.0
        fake.running = False                                                                 # the environment is stopped
        gone_at = time.time() + 4.0; time.sleep(4.4)
        assert sink.of(0x1A1, since=gone_at) == []
    finally:
        p.terminate()
        out, _ = p.communicate(timeout=10); sink.stop = True; fake.close()
    ev = [json.loads(x) for x in out.splitlines()]
    assert ev[-1] == dict(event='done', ok=True) and ev[-2]['event'] == 'bridge' and ev[-2]['kind'] == 'idemu' and ev[-2]['sent']['speed_1A1'] > 5
    states = [e['state'] for e in ev if e['event'] == 'idemu']
    assert states[:2] == ['waiting', 'connected'] and 'gone' in states, states
    assert [e for e in ev if e['event'] == 'idemu' and e['state'] == 'connected'][0]['text'] == 'IDEmu web interface'
    assert not [e for e in ev if e['event'] == 'livi']
    ign = [e['value'] for e in ev if e['event'] == 'signal' and e.get('name') == 'ignition']
    assert ign[:3] == ['on', 'off', 'on'], ign
    nav = [e for e in ev if e['event'] == 'navigation']                                      # the virtual GPS route's next turn, in LIVI's words
    assert nav and nav[-1]['active'] is True and nav[-1]['maneuverType'] == 1 and nav[-1]['maneuverDistanceText'] == '300 m'
    speeds = [e['value'] for e in ev if e['event'] == 'signal' and e.get('name') == 'speed']
    assert speeds[0] == 73.0 and 12.0 in speeds and speeds[-1] is None


def test_bridge_options_of_idemu():
    a = cli.parser().parse_args(['bridge', 'idemu', 'g30-high', '--url', 'http://h:1', '--follow-ignition'])
    assert a.kind == 'idemu' and a.url == 'http://h:1' and a.follow_ignition is True
    work = tempfile.mkdtemp(prefix='idw')
    out = subprocess.run([sys.executable, '-m', 'hmiemu', 'bridge', 'idemu', 'g30-high', '--work', work, '--json'], cwd=ROOT, capture_output=True, text=True)
    last = json.loads(out.stdout.splitlines()[-1])
    assert out.returncode == 1 and last['ok'] is False and 'no running instance' in last['error'], last
    out = subprocess.run([sys.executable, '-m', 'hmiemu', 'bridge', 'idemu', 'g30-high', '--video-source', 'aa-cluster', '--work', work, '--json'],
                         cwd=ROOT, capture_output=True, text=True)
    assert 'needs LIVI' in json.loads(out.stdout.splitlines()[-1])['error']


def test_set_upstream_posts_the_port_and_says_whether_idemu_took_it():
    fake = FakeIdemu()
    try:
        assert idemu_core.set_upstream(fake.url, 4321) is True and idemu_core.set_upstream(fake.url, None) is True and fake.posts == [4321, None]
        fake.running = False
        assert idemu_core.set_upstream(fake.url, 1) is False                                  # 409: no environment
    finally: fake.close()
    assert idemu_core.set_upstream('http://127.0.0.1:1', 1) is False


def test_forward_mode_hands_the_head_units_frames_to_the_cluster_unchanged():
    """--forward: no writer; once the guidance session is open the bridge tells IDEmu the port of its gate; what comes in there reaches the cluster's
    service as it is and the answer goes back; at the end IDEmu is told to stop."""
    fake = FakeIdemu(); fake.doc = doc(speed=40.0); sink = CanSink(); sink.start(); svc = FakeService()
    work = tempfile.mkdtemp(prefix='idf')
    os.makedirs(os.path.join(work, 'g30-high', 'run'))
    json.dump(dict(pid=os.getpid(), can=[dict(bus='k-can', kind='udp', port=sink.port)],
                   someip=dict(kind='ip', address='127.0.0.1', sd_port=1, ports={'30502': svc.port})), open(os.path.join(work, 'g30-high', 'run', 'ports.json'), 'w'))
    env = {k: v for k, v in os.environ.items() if not k.startswith('HMIEMU_KOMBI')}                  # no writer anywhere
    p = subprocess.Popen([sys.executable, '-m', 'hmiemu', 'bridge', 'idemu', 'g30-high', '--url', fake.url, '--work', work, '--forward', '--json', '--for', '60'],
                         cwd=ROOT, stdout=subprocess.PIPE, text=True, env=env)
    try:
        assert wait_for(lambda: svc.methods()[:2] == [1, 4], 15), 'the session was not opened: %s' % svc.methods()
        assert wait_for(lambda: fake.posts, 10), 'IDEmu was not told the gate port'
        port = fake.posts[0]
        assert isinstance(port, int) and port > 0
        guest = socket.create_connection(('127.0.0.1', port), timeout=5)                           # what IDEmu's virtual cluster does for the head unit
        frame = struct.pack('>HHIHHBBBB', 0xB006, 0x000A, 8 + 12, 0x7E01, 9, 1, 1, 0, 0) + bytes(range(12))
        guest.sendall(frame)
        assert wait_for(lambda: frame in svc.requests, 5), 'the frame did not reach the cluster unchanged'
        a = guest.recv(64)
        assert a[:4] == frame[:4] and a[8:12] == frame[8:12] and a[14:16] == b'\x80\x00'           # the cluster's answer came back through the gate
        guest.close()
        assert wait_for(lambda: sink.of(0x1A1), 5)                                                 # the signals still go
    finally:
        p.terminate()
        out, _ = p.communicate(timeout=15); sink.stop = True; svc.stop = True; fake.close()
    assert fake.posts[-1] is None                                                                   # told to stop at the end
    ev = [json.loads(x) for x in out.splitlines()]
    g = [e['state'] for e in ev if e['event'] == 'guidance']
    assert g[:3] == ['waiting', 'session', 'forwarding'] and 'shown' not in g, g
    assert ev[-1] == dict(event='done', ok=True)


def test_forward_is_for_idemu_and_not_with_video():
    work = tempfile.mkdtemp(prefix='idv')
    for args, why in ((['bridge', 'livi', 'g30-high', '--forward'], 'bridge idemu'), (['bridge', 'idemu', 'g30-high', '--forward', '--video'], 'do not go together')):
        out = subprocess.run([sys.executable, '-m', 'hmiemu'] + args + ['--work', work, '--json'], cwd=ROOT, capture_output=True, text=True)
        assert why in json.loads(out.stdout.splitlines()[-1])['error'], out.stdout


class FakeCanTcp(threading.Thread):
    """IDEmu's CAN text server: sends the lines given to it (`ID#DATA`) to the connected client and records the lines the client sends."""

    def __init__(self):
        super().__init__(daemon=True)
        self.srv = socket.socket(); self.srv.bind(('127.0.0.1', 0)); self.srv.listen(2); self.port = self.srv.getsockname()[1]
        self.conn = None; self.got = []; self.up = threading.Event(); self.start()

    def run(self):
        self.conn, _ = self.srv.accept(); self.up.set(); buf = b''
        while True:
            try: d = self.conn.recv(4096)
            except OSError: return
            if not d: return
            buf += d
            while b'\n' in buf:
                line, buf = buf.split(b'\n', 1); self.got.append(line.decode())

    def say(self, *lines): self.conn.sendall(''.join(l + '\n' for l in lines).encode())
    def close(self):
        for s in (self.conn, self.srv):
            try: s.close()
            except (OSError, AttributeError): pass


class UnitPorts(threading.Thread):
    """The cluster family's CAN and MOST ports: records the datagrams and can send frames back to whoever sent last."""

    def __init__(self):
        super().__init__(daemon=True)
        self.can = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); self.can.bind(('127.0.0.1', 0)); self.can.settimeout(0.2)
        self.most = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); self.most.bind(('127.0.0.1', 0)); self.most.settimeout(0.2)
        self.frames = []; self.messages = []; self.times = []; self.last = {}; self.stop = False
        threading.Thread(target=self.run_most, daemon=True).start(); self.start()

    def run(self):
        while not self.stop:
            try: d, a = self.can.recvfrom(64)
            except socket.timeout: continue
            self.last['can'] = a; i, n = struct.unpack_from('<IB', d, 0); self.frames.append((i, bytes(d[8:8 + n])))

    def run_most(self):
        while not self.stop:
            try: d, a = self.most.recvfrom(65535)
            except socket.timeout: continue
            self.last['most'] = a; self.messages.append(d); self.times.append(time.time())


def test_raw_can_and_most_go_to_the_ports_unchanged_and_the_units_frames_back():
    fake = FakeIdemu(); can = FakeCanTcp(); unit = UnitPorts(); fake.can_port = can.port
    fake.doc = doc(speed=0.0)
    fake.tap = [dict(seq=1, t=1.0, dst=0x201F, src=0x2001, fblock=0x82, inst=0, func=0x200, op=6, data='0001010154455354' + '00')]          # said before the bridge came
    work = tempfile.mkdtemp(prefix='idr')
    os.makedirs(os.path.join(work, 'mini-f5x-hud', 'run'))
    json.dump(dict(pid=os.getpid(), can=[dict(bus='k-can', kind='udp', port=unit.can.getsockname()[1])], most=dict(kind='udp', port=unit.most.getsockname()[1])),
              open(os.path.join(work, 'mini-f5x-hud', 'run', 'ports.json'), 'w'))
    p = subprocess.Popen([sys.executable, '-m', 'hmiemu', 'bridge', 'idemu', 'mini-f5x-hud', '--url', fake.url, '--work', work, '--raw-can', '--raw-most', '--json', '--for', '60'],
                         cwd=ROOT, stdout=subprocess.PIPE, text=True)
    try:
        assert can.up.wait(15), 'the bridge did not connect to the CAN bus'
        can.say('12F#0002A0FF', '1A1#00001E0000', '000000AA#0102030405060708')                   # frames of IDEmu's virtual car (an extended id too)
        assert wait_for(lambda: len(unit.frames) >= 3, 10), unit.frames
        assert unit.frames == [(0x12F, bytes.fromhex('0002A0FF')), (0x1A1, bytes.fromhex('00001E0000')), (0x800000AA, bytes.fromhex('0102030405060708'))]
        assert wait_for(lambda: len(unit.messages) >= 1, 10)                                     # the earlier MOST message was replayed
        assert unit.messages[0] == struct.pack('>HBBHBH', 0x2001, 0x82, 0, 0x200, 6, 9) + bytes.fromhex('0001010154455354' + '00')
        fake.tap.append(dict(seq=2, t=2.0, dst=0x201F, src=0x2001, fblock=0x82, inst=0, func=0x204, op=6, data='000101'))
        assert wait_for(lambda: len(unit.messages) >= 2, 10)
        assert unit.messages[1] == struct.pack('>HBBHBH', 0x2001, 0x82, 0, 0x204, 6, 3) + bytes.fromhex('000101')
        unit.can.sendto(struct.pack('<IB3x8s', 0x560, 8, bytes.fromhex('4060000000000000')), unit.last['can'])      # the cluster's own frame
        assert wait_for(lambda: any(l.startswith('560#') for l in can.got), 10), can.got
        assert '560#4060000000000000' in can.got
        time.sleep(0.5)
    finally:
        p.terminate()
        out, _ = p.communicate(timeout=15); unit.stop = True; can.close(); fake.close()
    ev = [json.loads(x) for x in out.splitlines()]
    assert ev[-1] == dict(event='done', ok=True)
    r = [e for e in ev if e['event'] == 'bridge'][0]['raw']
    assert (r['can_to_cluster'], r['can_from_cluster'], r['most_to_cluster']) == (3, 1, 2), r
    assert r['can_ids_to_cluster'] == ['000000AA', '12F', '1A1'] and r['can_ids_from_cluster'] == ['560']
    assert [e['bus'] for e in ev if e['event'] == 'raw'][:2] == ['can', 'most']
    assert not [e for e in ev if e['event'] == 'signal' and e.get('name') in ('speed', 'rpm')], 'raw mode sends no signals of its own'


def test_raw_modes_are_refused_in_the_wrong_places():
    work = tempfile.mkdtemp(prefix='idz')
    os.makedirs(os.path.join(work, 'g30-high', 'run'))
    json.dump(dict(pid=os.getpid(), can=[dict(bus='k-can', kind='udp', port=1)]), open(os.path.join(work, 'g30-high', 'run', 'ports.json'), 'w'))
    for args, why in ((['bridge', 'livi', 'g30-high', '--raw-can'], 'bridge idemu'), (['bridge', 'idemu', 'g30-high', '--raw-can', '--ignition'], 'frames only'),
                      (['bridge', 'idemu', 'g30-high', '--raw-most'], 'no MOST port')):
        out = subprocess.run([sys.executable, '-m', 'hmiemu'] + args + ['--work', work, '--json'], cwd=ROOT, capture_output=True, text=True)
        assert why in json.loads(out.stdout.splitlines()[-1])['error'], out.stdout


def test_most_network_is_played_and_the_relay_waits_for_it_and_is_paced():
    """--most-network: the bridge is the network master and registry the cluster asks for; the head unit's calls are held until the cluster has asked for
    the navigation (52/CFF) and then go one every `gap_ms` of the family's guidance settings."""
    fake = FakeIdemu(); can = FakeCanTcp(); unit = UnitPorts(); fake.can_port = can.port; fake.doc = doc()
    calls = [dict(seq=i + 1, t=1.0 + i, dst=0x2001, src=0x2000, fblock=0x82, inst=0, func=0x204, op=6, data='%04x01' % (i + 1)) for i in range(3)]
    fake.tap = list(calls)
    gap = (controls('mini-f5x-hud')['guidance'].get('gap_ms') or 100) / 1000.0
    work = tempfile.mkdtemp(prefix='idn')
    os.makedirs(os.path.join(work, 'mini-f5x-hud', 'run'))
    json.dump(dict(pid=os.getpid(), can=[dict(bus='k-can', kind='udp', port=unit.can.getsockname()[1])], most=dict(kind='udp', port=unit.most.getsockname()[1])),
              open(os.path.join(work, 'mini-f5x-hud', 'run', 'ports.json'), 'w'))
    p = subprocess.Popen([sys.executable, '-m', 'hmiemu', 'bridge', 'idemu', 'mini-f5x-hud', '--url', fake.url, '--work', work, '--raw-can', '--raw-most', '--most-network', '--json', '--for', '60'],
                         cwd=ROOT, stdout=subprocess.PIPE, text=True)
    def parsed(): return [unpack_most(d) for d in unit.messages]
    try:
        assert wait_for(lambda: any(m and m[1] == 2 and m[3] == 0xA00 for m in parsed()), 10), 'the master did not announce the configuration'
        time.sleep(0.8)
        assert not [m for m in parsed() if m and m[1] == 0x82], 'the head unit\'s calls must wait for the network'
        addr = unit.last['most']
        unit.most.sendto(pack_most(0x100, 2, 0, 0xA01, 1, bytes([0x52, 0x00])), addr)                       # the cluster asks the central registry for the navigation
        assert wait_for(lambda: any(m and m[1] == 2 and m[3] == 0xA01 and m[4] == 0xC and m[5][2:] == b'\x52\x00' for m in parsed()), 5), 'no registry answer'
        time.sleep(0.5)
        assert not [m for m in parsed() if m and m[1] == 0x82]                                              # asked the registry, not yet for the picture format
        unit.most.sendto(pack_most(0x100, 0x52, 0, 0xCFF, 2, b''), addr)                                    # the picture format request
        assert wait_for(lambda: any(m and m[1] == 0x52 and m[3] == 0xCFF and m[4] == 0xC and m[5] == b'\x00' for m in parsed()), 5), 'no picture-format answer'
        assert wait_for(lambda: len([m for m in parsed() if m and m[1] == 0x82]) == 3, 10), 'the three calls did not come'
        got = [(t, unpack_most(d)) for t, d in zip(unit.times, unit.messages)]
        got = [(t, m) for t, m in got if m and m[1] == 0x82]
        assert [m[5] for _, m in got] == [bytes.fromhex(c['data']) for c in calls] and all(m[0] == 0x2000 and m[3] == 0x204 and m[4] == 6 for _, m in got)
        assert all(b - a >= gap * 0.7 for (a, _), (b, _) in zip(got, got[1:])), [round(b - a, 3) for (a, _), (b, _) in zip(got, got[1:])]
    finally:
        p.terminate()
        out, _ = p.communicate(timeout=15); unit.stop = True; can.close(); fake.close()
    ev = [json.loads(x) for x in out.splitlines()]
    assert [e['state'] for e in ev if e['event'] == 'most'] == ['waiting', 'network', 'session']
    r = [e for e in ev if e['event'] == 'bridge'][0]['raw']
    assert r['network'] == 'session' and r['most_to_cluster'] == 3


def test_most_network_needs_raw_most_and_a_family_with_a_network():
    work = tempfile.mkdtemp(prefix='idq')
    os.makedirs(os.path.join(work, 'g30-high', 'run'))
    json.dump(dict(pid=os.getpid(), can=[dict(bus='k-can', kind='udp', port=1)], most=dict(kind='udp', port=2)), open(os.path.join(work, 'g30-high', 'run', 'ports.json'), 'w'))
    for args, why in ((['bridge', 'idemu', 'g30-high', '--most-network'], 'goes with --raw-most'), (['bridge', 'idemu', 'g30-high', '--raw-most', '--most-network'], 'no MOST network settings')):
        out = subprocess.run([sys.executable, '-m', 'hmiemu'] + args + ['--work', work, '--json'], cwd=ROOT, capture_output=True, text=True)
        assert why in json.loads(out.stdout.splitlines()[-1])['error'], out.stdout


def test_most_only_bridge_for_a_family_without_a_can_port():
    """mini-digital has no CAN port (the function processor is a stand-in): `--raw-most --most-network` runs on the MOST port alone"""
    fake = FakeIdemu(); unit = UnitPorts()
    fake.doc = doc(speed=0.0)
    fake.tap = [dict(seq=1, t=1.0, dst=0x201F, src=0x2001, fblock=0x82, inst=0, func=0x204, op=6, data='000101')]
    work = tempfile.mkdtemp(prefix='idm')
    os.makedirs(os.path.join(work, 'mini-digital', 'run'))
    json.dump(dict(pid=os.getpid(), most=dict(kind='udp', port=unit.most.getsockname()[1])), open(os.path.join(work, 'mini-digital', 'run', 'ports.json'), 'w'))
    p = subprocess.Popen([sys.executable, '-m', 'hmiemu', 'bridge', 'idemu', 'mini-digital', '--url', fake.url, '--work', work, '--raw-most', '--json', '--for', '60'],
                         cwd=ROOT, stdout=subprocess.PIPE, text=True)
    try:
        assert wait_for(lambda: len(unit.messages) >= 1, 15), 'the head unit message did not reach the MOST port'
        assert unit.messages[0] == struct.pack('>HBBHBH', 0x2001, 0x82, 0, 0x204, 6, 3) + bytes.fromhex('000101')
        time.sleep(0.5)
    finally:
        p.terminate()
        out, _ = p.communicate(timeout=15); unit.stop = True; fake.close()
    ev = [json.loads(x) for x in out.splitlines()]
    assert ev[-1] == dict(event='done', ok=True)
    r = [e for e in ev if e['event'] == 'bridge'][0]['raw']
    assert (r['can_to_cluster'], r['most_to_cluster']) == (0, 1), r
