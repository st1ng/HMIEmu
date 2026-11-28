"""Tests of `bridge livi`: LIVI's core socket client, the mapping of LIVI's telemetry to the controls files' signals, the cyclic sender, and
the whole command against a stand-in of LIVI's core socket and a stand-in of the run's CAN port. No LIVI, PSdZ data, firmware or emulator
is needed: every message here is made up by the test from the protocol as hmiemu/ports/livi_core.py describes it."""
import json
import os
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from hmiemu import bridge_cmd, cli, probe  # noqa: E402
from hmiemu.ports import livi_core  # noqa: E402


def crc8_reference(data_id, body):
    c = 0
    for x in bytes([data_id & 0xFF, data_id >> 8]) + body:
        c ^= x
        for _ in range(8): c = ((c << 1) ^ 0x1D) & 0xFF if c & 0x80 else (c << 1) & 0xFF
    return c


def set_op(path, value): return dict(op='set', path=path, value=value)
def remove_op(path): return dict(op='remove', path=path)


# ---- the client

def test_decoder_cuts_messages_skips_junk_and_refuses_huge_ones():
    a = livi_core.encode(dict(type='patch', rev=1, ops=[])); b = livi_core.encode(dict(type='reply', id=3))
    junk = struct.pack('<I', 5) + b'not j'
    d = livi_core.Decoder(); out = []
    stream = a + junk + b
    for i in range(0, len(stream), 7): out += d.push(stream[i:i + 7])              # split anywhere
    assert [m['type'] for m in out] == ['patch', 'reply']
    try: livi_core.Decoder().push(struct.pack('<I', livi_core.MAX_FRAME + 1))
    except ValueError: pass
    else: raise AssertionError('an oversize length must raise')


def test_frame_layout_is_little_endian_length_then_json():
    e = livi_core.encode(dict(type='hello', protocol=11, client='hmiemu'))
    n, = struct.unpack('<I', e[:4])
    assert n == len(e) - 4 and json.loads(e[4:]) == dict(type='hello', protocol=11, client='hmiemu')


def test_patch_ops():
    doc = dict(telemetry=dict(speedKph=10), navigation=dict(active=False))
    assert livi_core.apply_op(doc, set_op(['telemetry', 'rpm'], 900)) == 'telemetry' and doc['telemetry'] == dict(speedKph=10, rpm=900)
    assert livi_core.apply_op(doc, remove_op(['telemetry', 'speedKph'])) == 'telemetry' and doc['telemetry'] == dict(rpm=900)
    assert livi_core.apply_op(doc, remove_op(['telemetry', 'speedKph'])) is None            # nothing there
    assert livi_core.apply_op(doc, set_op(['gps', 'lat'], 1)) is None                         # no parent
    assert livi_core.apply_op(doc, set_op(['navigation', 'active'], True)) == 'navigation' and doc['navigation']['active'] is True
    assert livi_core.apply_op(doc, set_op([], dict(telemetry={}))) == '' and doc == dict(telemetry={})
    assert livi_core.apply_op(doc, remove_op([])) is None


def test_client_mirror_follows_welcome_and_patches():
    c = livi_core.Client()
    ev, ch = c.feed(livi_core.encode(dict(type='patch', rev=1, ops=[set_op(['telemetry', 'rpm'], 1)])))
    assert ev == [] and ch == set() and c.state == {}                       # a patch before the welcome is not applied
    ev, ch = c.feed(livi_core.encode(dict(type='welcome', protocol=11, version='1.2.3', rev=5, state=dict(telemetry={}, navigation={}))))
    assert ev == [('welcome', '1.2.3')] and {'telemetry', 'navigation', ''} <= ch
    ev, ch = c.feed(livi_core.encode(dict(type='patch', rev=6, ops=[set_op(['telemetry', 'speedKph'], 73)])))
    assert ch == {'telemetry'} and c.state['telemetry'] == dict(speedKph=73)
    ev, ch = c.feed(livi_core.encode(dict(type='refused', reason='protocol')))
    assert ev == [('refused', 'protocol')]


def test_socket_path_follows_livis_order():
    assert livi_core.socket_path(dict(LIVI_CORE_SOCKET='/a/b.sock', XDG_RUNTIME_DIR='/run/user/1')) == '/a/b.sock'
    assert livi_core.socket_path(dict(XDG_RUNTIME_DIR='/run/user/1')) == '/run/user/1/livi/core.sock'
    assert livi_core.socket_path(dict(TMPDIR='/var/t'), uid=501) == '/var/t/livi-501/core.sock'


# ---- the mapping

def controls(family='g30-high'): return probe.load_controls(family)


def test_gear_state():
    st = {'P': {}, 'R': {}, 'N': {}, 'D': {}, 'DS': {}}; st2 = {'P': {}, 'R': {}, 'N': {}, 'D': {}}
    g = bridge_cmd.gear_state
    assert [g(x, None, st) for x in (-1, 0, 1, 6, 'P', 'r', 'N', 'D', 'M3')] == ['R', 'N', 'D', 'D', 'P', 'R', 'N', 'D', 'D']
    assert g('S', None, st) == 'DS' and g('S', None, st2) == 'D'
    assert g('D', True, st) == 'R'                                           # reverse wins
    assert g(None, None, st) is None and g('X', None, st) is None and g(True, None, st) is None
    assert g('DS', None, {'D': {}}) is None                                  # a state the family does not have is not sent


def test_signals_from_telemetry_clamps_and_reports_what_the_family_lacks():
    c = controls()
    want, missing = bridge_cmd.signals_from_telemetry(dict(speedKph=73, rpm=2500.5, gear='D', other=1), c)
    assert want == dict(speed=(73.0, 'speedKph', False), rpm=(2500.5, 'rpm', False)) and missing == ['gear']      # g30-high has no gear signal
    want, _ = bridge_cmd.signals_from_telemetry(dict(speedKph=999, rpm=-5), c)
    assert want['speed'] == (260.0, 'speedKph', True) and want['rpm'] == (0.0, 'rpm', True)
    want, missing = bridge_cmd.signals_from_telemetry(dict(speedKph='fast', rpm=True), c)
    assert want == {} and missing == []                                    # not numbers: nothing
    gear_family = dict(signals=[dict(name='gear', kind='enum', states={'P': {}, 'R': {}, 'N': {}, 'D': {}}, verified=False)])
    want, _ = bridge_cmd.signals_from_telemetry(dict(gear=3, reverse=True), gear_family)
    assert want == dict(gear=('R', 'reverse', False))


def test_nav_summary_keeps_known_fields_only():
    assert bridge_cmd.nav_summary(dict(active=True, roadName='Main Street', maneuverDistanceText='300 m', maneuvers=[1], imagePng='x', etaText=None)) \
        == dict(active=True, roadName='Main Street', maneuverDistanceText='300 m')
    assert bridge_cmd.nav_summary(None) == {}


# ---- the cyclic sender

def test_cyclic_counter_goes_on_when_a_value_changes_and_checksum_is_kept():
    sent = []
    cy = bridge_cmd.Cyclic(controls(), lambda m, d: sent.append((m['id'], d)))
    assert cy.set('rpm', ['2500']) is None
    cy.tick(time.time())
    assert sent[0][0] == '0F3' and sent[0][1][0] == crc8_reference(0xA6, sent[0][1][1:])
    first = sent[0][1]
    cy.set('rpm', ['3000'])                                                  # new value: sent at once, counter goes on
    cy.tick(time.time())
    second = sent[1][1]
    assert (second[1] & 15) == (first[1] & 15) + 1 and second[0] == crc8_reference(0xA6, second[1:])
    raw = (second[1] >> 4) | second[2] << 4
    assert raw == 300                                                       # 12 bits from bit 12, 10 per minute a count
    cy.clear('rpm'); n = len(sent); cy.tick(time.time() + 1)
    assert len(sent) == n and cy.tick(time.time()) is None                   # nothing more once the signal is cleared
    assert cy.set('gear', ['D']) is not None                                 # not available for this family: the reason comes back


# ---- the whole command

class FakeCore(threading.Thread):
    """A stand-in of LIVI's core socket: accepts one connection, notes the hello, answers with a welcome."""

    def __init__(self, path):
        super().__init__(daemon=True)
        self.path = path; self.hello = None; self.conn = None; self.connected = threading.Event(); self.srv = None
        self.srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)

    def listen(self):
        self.srv.bind(self.path); self.srv.listen(1); self.start()

    def run(self):
        self.conn, _ = self.srv.accept(); d = livi_core.Decoder(); self.conn.settimeout(5)
        while self.hello is None:
            m = d.push(self.conn.recv(4096))
            if m: self.hello = m[0]
        self.send(dict(type='welcome', protocol=11, version='9.9.9', rev=1, state=dict(telemetry={}, navigation=dict(active=False), sessions={})))
        self.connected.set()

    def send(self, msg): self.conn.sendall(livi_core.encode(msg))
    def patch(self, *ops): self.send(dict(type='patch', rev=2, ops=list(ops)))

    def close(self):
        if self.conn: self.conn.close()
        self.srv.close()


class CanSink(threading.Thread):
    """A stand-in of the run's CAN port: records the frames that arrive, with their arrival times."""

    def __init__(self):
        super().__init__(daemon=True)
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); self.sock.bind(('127.0.0.1', 0)); self.sock.settimeout(0.2)
        self.port = self.sock.getsockname()[1]; self.frames = []; self.stop = False

    def run(self):
        while not self.stop:
            try: d, _ = self.sock.recvfrom(64)
            except socket.timeout: continue
            i, n = struct.unpack_from('<IB', d, 0); self.frames.append((time.time(), i & 0x1FFFFFFF, d[8:8 + n]))

    def of(self, ident, since=0): return [(t, d) for t, i, d in self.frames if i == ident and t >= since]


def speed_of(d): return (d[2] | d[3] << 8) / 64.0


def test_bridge_end_to_end_against_stand_ins():
    tmp = tempfile.mkdtemp(prefix='lvb'); path = os.path.join(tmp, 'core.sock')
    core = FakeCore(path); sink = CanSink(); sink.start()
    p = subprocess.Popen([sys.executable, '-m', 'hmiemu', 'bridge', 'livi', 'g30-high', '--socket', path, '--port', str(sink.port),
                          '--ignition', '--json', '--for', '30'], cwd=ROOT, stdout=subprocess.PIPE, text=True)
    try:
        time.sleep(0.4); core.listen()                                       # LIVI starts after the bridge: the bridge waits and tries again
        assert core.connected.wait(10), 'the bridge did not connect'
        assert core.hello == dict(type='hello', protocol=11, client='hmiemu')
        time.sleep(0.3)
        assert sink.of(0x1A1) == [] and sink.of(0x0F3) == []                 # nothing to send for values LIVI does not have
        assert sink.of(0x03C) and sink.of(0x510) and sink.of(0x380)         # ignition is held: vehicle state 03C, network management 510, number 380
        core.patch(set_op(['telemetry', 'speedKph'], 73), set_op(['telemetry', 'rpm'], 2500), set_op(['telemetry', 'gear'], 'D'),
                   set_op(['navigation', 'active'], True), set_op(['navigation', 'roadName'], 'Main Street'),
                   set_op(['navigation', 'maneuverDistanceText'], '300 m'), set_op(['navigation', 'maneuvers'], [1, 2]))
        time.sleep(0.6)
        sp = sink.of(0x1A1); assert len(sp) >= 5 and {speed_of(d) for _, d in sp} == {73.0}
        assert len({d[1] & 15 for _, d in sp}) > 1, 'the alive counter must move'
        assert all(d[0] == crc8_reference(0xA6, d[1:]) for _, d in sink.of(0x0F3)) and sink.of(0x0F3)
        core.patch(remove_op(['telemetry', 'speedKph']))                    # the field is gone: its messages stop
        time.sleep(0.2); gone_at = time.time(); time.sleep(0.4)
        assert sink.of(0x1A1, since=gone_at) == []
        core.patch(set_op(['telemetry', 'speedKph'], 400))                  # more than the cluster takes: limited to 260
        time.sleep(0.6)
        assert speed_of(sink.of(0x1A1, since=gone_at)[-1][1]) == 260.0
        core.close()                                                        # LIVI ends: every value stops, the ignition stays
        time.sleep(0.8); end_at = time.time(); time.sleep(0.4)
        assert sink.of(0x1A1, since=end_at) == [] and sink.of(0x0F3, since=end_at) == [] and sink.of(0x03C, since=end_at)
    finally:
        p.terminate()
        out, _ = p.communicate(timeout=10); sink.stop = True
    ev = [json.loads(x) for x in out.splitlines()]
    assert ev[-1] == dict(event='done', ok=True) and ev[-2]['event'] == 'bridge' and ev[-2]['family'] == 'g30-high'
    assert ev[-2]['sent']['speed_1A1'] > 5 and ev[-2]['sent']['network_management_510'] > 1
    states = [e['state'] for e in ev if e['event'] == 'livi']
    assert states[:3] == ['waiting', 'connected', 'gone'], states          # then 'waiting' again, if the 2 s retry came before the end
    assert [e for e in ev if e['event'] == 'livi'][1]['version'] == '9.9.9'
    sig = [e for e in ev if e['event'] == 'signal']
    assert dict(event='signal', name='gear', unavailable=controls().get('not_available', {})['gear']) in sig
    speeds = [e for e in sig if e.get('name') == 'speed']
    assert speeds[0]['value'] == 73.0 and speeds[0]['source'] == 'speedKph' and speeds[0]['clamped'] is False
    assert any(e['value'] is None for e in speeds) and any(e['value'] == 260.0 and e['clamped'] for e in speeds)
    nav = [e for e in ev if e['event'] == 'navigation']
    assert nav and nav[-1]['roadName'] == 'Main Street' and nav[-1]['maneuverDistanceText'] == '300 m' and 'maneuvers' not in nav[-1]


def test_bridge_fails_without_a_running_instance_or_controls():
    work = tempfile.mkdtemp(prefix='lvw')
    for fam, why in (('g30-high', 'no running instance'), ('no-such-family', 'no controls')):
        out = subprocess.run([sys.executable, '-m', 'hmiemu', 'bridge', 'livi', fam, '--work', work, '--json'], cwd=ROOT, capture_output=True, text=True)
        last = json.loads(out.stdout.splitlines()[-1])
        assert out.returncode == 1 and last['event'] == 'done' and last['ok'] is False and why in last['error'], last
    assert cli.parser().parse_args(['bridge', 'livi', 'g30-high', '--ignition']).ignition is True
