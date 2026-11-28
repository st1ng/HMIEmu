"""Tests of `bridge livi --guidance`: the conversion of LIVI's navigation into the writer's commands, the guidance session and the TCP gate on the
SOME/IP port, and the whole command against stand-ins of LIVI, of the cluster's guidance service and of the guidance writer. No LIVI, PSdZ
data, firmware or emulator is needed. With HMIEMU_KOMBI_HOST set, the whole-command test also runs with the real writer's host build."""
import json
import os
import socket
import stat
import struct
import subprocess
import sys
import tempfile
import threading
import time

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from hmiemu import guidance  # noqa: E402
from hmiemu.ports import livi_core, someip_gate  # noqa: E402
from test_livi_bridge import CanSink, FakeCore, set_op  # noqa: E402


# ---- conversion

def test_metres_of_and_clean():
    m = guidance.metres_of
    assert [m(x) for x in ('450 m', '1.2 km', '0,5 km', '2 mi', '800 ft', '300', '', None, 'soon')] == [450, 1200, 500, 3219, 244, 300, 0, 0, 0]
    assert guidance.clean('Main | Street\n2') == 'Main   Street 2' and guidance.clean(None) == '' and len(guidance.clean('x' * 300)) == 100


def test_lane_spec_picks_the_current_lane_guidance():
    nav = dict(laneGuidanceIndex=2, laneGuidance=[
        dict(index=1, lanes=[dict(status=1, angles=[0])]),
        dict(index=2, lanes=[dict(status=0, angles=[-90], highlightAngle=None), dict(status=2, angles=[0, 90], highlightAngle=90), dict(status=7, angles=[])])])
    assert guidance.lane_spec(nav) == '0/1000/-90;2/90/0,90;0/1000/'
    assert guidance.lane_spec(dict(nav, laneGuidanceShown=False)) == '' and guidance.lane_spec({}) == ''


def test_man_line_needs_an_active_maneuver():
    nav = dict(active=True, maneuverType=2, turnAngle=None, afterRoadName='Main Street', roadName='High Road', maneuverDistanceText='300 m')
    assert guidance.man_line(nav) == ('man 2 0 0 300 2 300 m|Main Street|', 300)
    assert guidance.man_line(dict(nav, afterRoadName=None, turnAngle=-30), left_hand=True) == ('man 2 -30 1 300 2 300 m|High Road|', 300)
    assert guidance.man_line(dict(nav, active=False)) is None and guidance.man_line(dict(nav, maneuverType=None)) is None
    assert guidance.man_line(None) is None


def test_tick_line_from_the_writers_answer():
    assert guidance.tick_line('MAN 7 3 [300] [Main Street] 0', 300) == 'tick 1 7 3 300 Main Street|300|'
    assert guidance.tick_line('MAN 6 3 [1.2] [A [B]] 2 1:6 2:1', 1200) == 'tick 1 6 3 1200 A [B]|1.2|1:6,2:1'
    assert guidance.tick_line('LOG nothing', 1) is None


def test_find_sender_reports_what_to_do_when_it_is_missing():
    w = tempfile.mkdtemp(prefix='lvg')
    path, err = guidance.find_sender(w, {})
    assert path is None and 'HMIEMU_KOMBI_HOST' in err and os.path.join(w, 'tools', 'kombi_host', 'kombi_host') in err
    p = os.path.join(w, 'x'); open(p, 'w').write('#!/bin/sh\n'); os.chmod(p, 0o755)
    assert guidance.find_sender(w, {'HMIEMU_KOMBI_HOST': p}) == (p, None)


# ---- the session and the gate

class FakeService(threading.Thread):
    """The cluster's guidance service as a UDP end point: records requests, answers each one OK (the create with the handle 0xC8)."""

    def __init__(self, ignore=0):
        super().__init__(daemon=True)
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); self.sock.bind(('127.0.0.1', 0)); self.sock.settimeout(0.2)
        self.port = self.sock.getsockname()[1]; self.requests = []; self.stop = False; self.ignore = ignore; self.start()

    def run(self):
        while not self.stop:
            try: d, a = self.sock.recvfrom(65536)
            except socket.timeout: continue
            self.requests.append(d)
            if self.ignore: self.ignore -= 1; continue
            r = bytearray(d[:16]); r[14] = 0x80; r[15] = 0
            pl = struct.pack('>I', someip_gate.HANDLE) + bytes(8) if d[2:4] == b'\x00\x01' else b''
            r[4:8] = struct.pack('>I', 8 + len(pl)); self.sock.sendto(bytes(r) + pl, a)

    def methods(self): return [struct.unpack('>H', d[2:4])[0] for d in self.requests]


def wait_for(cond, timeout=10.0):
    end = time.time() + timeout
    while time.time() < end:
        if cond(): return True
        time.sleep(0.02)
    return False


def test_session_requests_are_the_heads_units_and_repeat_until_answered(monkeypatch):
    monkeypatch.setattr(someip_gate, 'RETRY_S', 0.1)
    svc = FakeService(ignore=2); ric = someip_gate.RicSession(svc.port)
    try:
        states = []
        end = time.time() + 5
        while ric.state != 'open' and time.time() < end:
            ric.tick(time.time()); time.sleep(0.02)
            ch = ric.on_readable()
            if ch: states.append(ch)
        assert states == ['initialize', 'open'] and svc.methods()[:3] == [1, 1, 1] and svc.methods()[-1] == 4   # two lost, then create, initialize
        create = svc.requests[0]
        s = lambda t: struct.pack('>I', 2 * len(t) + 4) + b'\xfe\xff' + t.encode('utf-16-be') + b'\0\0'
        body = s('BMW.IC.Guidance') + s('ICGuidanceControl') + s('') + struct.pack('>III', 3, 3, 1)
        assert create[:4] == b'\xb0\x06\x00\x01' and struct.unpack('>I', create[4:8])[0] == 8 + len(body) and create[16:] == body
        assert create[12:16] == bytes([1, 1, 0, 0]) and svc.requests[-1][16:] == struct.pack('>I', 0xC8)
    finally: svc.stop = True


def test_tcp_gate_carries_messages_both_ways_and_skips_cookies():
    svc = FakeService(); gate = someip_gate.TcpGate(svc.port)
    try:
        c = socket.create_connection(('127.0.0.1', gate.port)); c.settimeout(5)
        req = struct.pack('>HHIHHBBBB', 0xB006, 9, 8 + 3, 0x7E01, 5, 1, 1, 0, 0) + b'abc'
        cookie = struct.pack('>HHIHHBBBB', 0xFFFF, 0x8000, 8, 0, 0, 1, 1, 2, 0)           # the SOME/IP magic cookie
        c.sendall(cookie + req[:10]); time.sleep(0.05); c.sendall(req[10:])               # the message split anywhere
        for _ in range(50):
            for s in gate.sockets():
                if select_one(s): gate.on_readable(s)
            if svc.requests and gate.answered: break
            time.sleep(0.02)
        assert svc.requests == [req]                                         # the cookie did not go on
        got = c.recv(4096)
        assert got[:4] == b'\xb0\x06\x00\x09' and got[8:12] == b'\x7e\x01\x00\x05' and got[14] == 0x80
    finally:
        svc.stop = True; gate.close()


def test_session_and_gate_through_the_runs_own_gateway():
    """the same two clients against hmiemu.ports.someip_gw.Gateway, the cluster's side played by the test as in tests/test_run_ports.py"""
    from hmiemu.ports import someip_gw
    from test_run_ports import _eth_udp
    g = someip_gw.Gateway(known_ports=(30502,)); q = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); q.bind(('127.0.0.1', 0)); q.settimeout(2)
    g.qemu_port = q.getsockname()[1]; local = g.ports()['ports']['30502']

    def cluster_turn():
        """the cluster receives one request from the gateway and answers it OK (the create with the handle 0xC8)"""
        time.sleep(0.05); g.on_readable(g.svc[30502])
        f = q.recv(2048); ip = f[18:]; sport, dport = struct.unpack('>HH', ip[20:24]); req = ip[28:]
        assert dport == 30502 and ip[12:16] == someip_gw.OWN_IP
        pl = struct.pack('>I', someip_gate.HANDLE) + bytes(8) if req[2:4] == b'\x00\x01' else b''
        r = bytearray(req[:16]); r[14] = 0x80; r[15] = 0; r[4:8] = struct.pack('>I', 8 + len(pl))
        g._from_cluster(_eth_udp(30502, sport, bytes(r) + pl, someip_gw.OWN_IP)); time.sleep(0.05)
        return req
    ric = someip_gate.RicSession(local); gate = someip_gate.TcpGate(local)
    try:
        ric.tick(time.time()); assert cluster_turn()[2:4] == b'\x00\x01' and ric.on_readable() == 'initialize'
        ric.tick(time.time()); assert cluster_turn()[2:4] == b'\x00\x04' and ric.on_readable() == 'open'
        c = socket.create_connection(('127.0.0.1', gate.port)); c.settimeout(5)
        c.sendall(struct.pack('>HHIHHBBBB', 0xB006, 9, 8, 0x7E01, 7, 1, 1, 0, 0))
        for _ in range(50):
            for sk in gate.sockets():
                if select_one(sk): gate.on_readable(sk)
            if gate.forwarded: break
            time.sleep(0.02)
        assert cluster_turn()[2:4] == b'\x00\x09'
        for _ in range(50):
            for sk in gate.sockets():
                if select_one(sk): gate.on_readable(sk)
            if gate.answered: break
            time.sleep(0.02)
        got = c.recv(4096)
        assert got[2:4] == b'\x00\x09' and got[8:12] == b'\x7e\x01\x00\x07' and got[14] == 0x80
    finally: gate.close()


def select_one(s):
    import select
    return bool(select.select([s], [], [], 0)[0])


# ---- the whole command

FAKE_WRITER = '''#!%(py)s
import os, socket, struct, sys
log = open(os.environ['FAKE_WRITER_LOG'], 'a')
def note(x): log.write(x + '\\n'); log.flush()
c = None; n = 0
for line in sys.stdin:
    line = line.rstrip('\\n'); note(line)
    if line.startswith('man '): print('MAN 7 3 [300] [Main Street] 0', flush=True)
    elif line.startswith('tick '):
        if line.startswith('tick 0'): print('STATE shown=0 failed=0 inplace=1', flush=True); continue
        if c is None: c = socket.create_connection(('127.0.0.1', int(sys.argv[1])))
        n += 1; c.sendall(struct.pack('>HHIHHBBBB', 0xB006, 9, 8, 0x7E01, n, 1, 1, 0, 0)); c.recv(4096)
        print('STATE shown=1 failed=0 inplace=1', flush=True)
'''


def writers():
    out = ['fake']
    if os.environ.get('HMIEMU_KOMBI_HOST'): out.append('real')
    return out


@pytest.mark.parametrize('which', writers())
def test_guidance_end_to_end(which):
    tmp = tempfile.mkdtemp(prefix='lvg'); path = os.path.join(tmp, 'core.sock'); work = os.path.join(tmp, 'w')
    core = FakeCore(path); sink = CanSink(); sink.start(); svc = FakeService(); wlog = os.path.join(tmp, 'writer.log')
    os.makedirs(os.path.join(work, 'g30-high', 'run'))
    json.dump(dict(pid=os.getpid(), can=[dict(bus='k-can', kind='udp', port=sink.port)],
                   someip=dict(kind='ip', address='127.0.0.1', sd_port=1, ports={'30502': svc.port})), open(os.path.join(work, 'g30-high', 'run', 'ports.json'), 'w'))
    env = dict(os.environ, FAKE_WRITER_LOG=wlog)
    if which == 'fake':
        w = os.path.join(tmp, 'fake_writer'); open(w, 'w').write(FAKE_WRITER % dict(py=sys.executable)); os.chmod(w, 0o755 | stat.S_IXUSR); env['HMIEMU_KOMBI_HOST'] = w
    core.listen()
    p = subprocess.Popen([sys.executable, '-m', 'hmiemu', 'bridge', 'livi', 'g30-high', '--socket', path, '--work', work, '--guidance', '--json', '--for', '60'],
                         cwd=ROOT, stdout=subprocess.PIPE, text=True, env=env)
    try:
        assert core.connected.wait(10)
        assert wait_for(lambda: svc.methods()[:2] == [1, 4]), 'the session was not opened: %s' % svc.methods()
        core.patch(set_op(['navigation', 'active'], True), set_op(['navigation', 'maneuverType'], 2), set_op(['navigation', 'afterRoadName'], 'Main Street'),
                   set_op(['navigation', 'maneuverDistanceText'], '300 m'))
        assert wait_for(lambda: len(svc.methods()) > 6, 15), 'no guidance reached the cluster: %s' % svc.methods()
        if which == 'fake': assert wait_for(lambda: os.path.exists(wlog) and 'tick 1 7 3 300 Main Street|300|' in open(wlog).read())
        else: assert 0x0003 in svc.methods() and 0x000A in svc.methods()            # the real writer's route graph
        core.patch(set_op(['navigation', 'active'], False))
        if which == 'fake': assert wait_for(lambda: 'tick 0 1 3 0 |0|' in open(wlog).read())
        time.sleep(1.0)
    finally:
        p.terminate()
        out, _ = p.communicate(timeout=15); sink.stop = True; svc.stop = True
    ev = [json.loads(x) for x in out.splitlines()]
    g = [(e['state']) for e in ev if e['event'] == 'guidance']
    assert g[:3] == ['waiting', 'session', 'shown'], g
    if which == 'fake':
        assert 'cleared' in g and 'man 2 0 0 300 2 300 m|Main Street|' in open(wlog).read()
    assert [e for e in ev if e['event'] == 'bridge'][0]['guidance']['session'] == 'open' and ev[-1] == dict(event='done', ok=True)
    assert svc.methods()[:2] == [1, 4]
    if which == 'fake': assert 9 in svc.methods()


def test_guidance_refuses_without_someip_port_or_writer():
    tmp = tempfile.mkdtemp(prefix='lvg'); work = os.path.join(tmp, 'w'); os.makedirs(os.path.join(work, 'g30-high', 'run'))
    pf = os.path.join(work, 'g30-high', 'run', 'ports.json')
    cases = [(dict(pid=os.getpid(), can=[dict(bus='k-can', kind='udp', port=1)]), {}, 'announces no SOME/IP port'),
             (dict(pid=os.getpid(), can=[dict(bus='k-can', kind='udp', port=1)], someip=dict(ports={})), {}, '30502'),
             (dict(pid=os.getpid(), can=[dict(bus='k-can', kind='udp', port=1)], someip=dict(ports={'30502': 5})), {'HMIEMU_KOMBI_HOST': os.path.join(tmp, 'none')}, 'no guidance writer')]
    for ports, env, why in cases:
        json.dump(ports, open(pf, 'w'))
        out = subprocess.run([sys.executable, '-m', 'hmiemu', 'bridge', 'livi', 'g30-high', '--work', work, '--guidance', '--json'], cwd=ROOT,
                             capture_output=True, text=True, env=dict(os.environ, **env))
        last = json.loads(out.stdout.splitlines()[-1])
        assert out.returncode == 1 and last['ok'] is False and why in last['error'], (why, last)
