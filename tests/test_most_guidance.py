"""Tests of route guidance over MOST (hmiemu/most_guidance.py, `probe <family> guidance`) and the HUD terminal call library
(hmiemu/ports/hudterm.py). No firmware is needed: a UDP socket plays the run's MOST port and the cluster's questions."""
import json
import os
import socket
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from hmiemu import most_guidance, probe  # noqa: E402
from hmiemu.ports import endpoints, hudterm  # noqa: E402

UNIT = 0x100                    # the cluster's questions name the master's address as the target


def g6wb():
    return probe.load_controls('bmw-6wb')['guidance']


def test_hudterm_calls_and_handles():
    c = hudterm.calls(['show:0x16', 'bar:0x16:128', 'clear:5', 'text:2:Ab', 'step:1', 'wait:5', 'poly:5:1,2 3,4'])
    assert c[0] == (0x204, bytes([0, 0x16, 1])) and c[1] == (0x227, bytes([0, 0x16, 128])) and c[2] == (0x220, bytes([0, 5]))
    assert c[3] == (0x210, bytes([0, 2, 1]) + b'Ab\0') and c[4] == (0xC07, bytes([0, 0, 0, 1, 1])) and c[5] == ('wait', 5)
    assert c[6] == (0x21D, bytes([0, 5, 0, 0, 2, 2, 0, 1, 0, 2, 0, 3, 0, 4]))
    s = [f for f, _ in hudterm.calls(['setup'])]
    assert s[0] == 0x203 and s.count(0x200) == len(hudterm.CIC)


def test_hudterm_bitmap_segments_and_format_byte():
    """C05: handle, x, y, format byte, segment number, segment count, 0, then the run-length data; the 6WB takes 0x81, the MINI digital cluster answers
    ResultAck only to 0x83 (docs/families/mini-digital.md section 7.2)"""
    for step, fmt in (('bitmap:0x13:5,6:16x16:frame', 0x81), ('bitmap:0x13:5,6:16x16:frame:0x83', 0x83)):
        c = hudterm.calls([step])
        assert len(c) > 1 and all(f == 0xC05 for f, _ in c)
        for i, (_, d) in enumerate(c):
            assert d[:7] == bytes([0, 0x13, 0, 5, 0, 6, fmt]) and d[7:10] == bytes([i + 1, len(c), 0]) and len(d) <= 10 + 200
        assert b''.join(d[10:] for _, d in c)[:4] == bytes([0, 16, 0, 16])                       # width and height lead the data
    one = hudterm.calls(['bitmap:0x14:0,0:100x60:solid:0x83'])                                   # one colour: a few bytes of runs, two segments
    assert len(one) == 2 and b''.join(d[10:] for _, d in one)[4:9] == bytes([0x80 | 100, 255, 0, 200, 255])


def test_session_plays_master_and_navigation():
    s = most_guidance.Session(g6wb())
    out, ev = s.step(0.0)
    assert out == [(2, 0, 0xA00, 0xC, b'\x01')] and not ev                                   # configuration OK, repeated until asked
    a, ev = s.on_message((UNIT, 2, 0, 0xA01, 1, bytes([0x52, 0])), 0.1)
    assert a == [(2, 0, 0xA01, 0xC, bytes([1, 0, 0x52, 0]))] and ev[0][0] == 'network'         # navigation in the registry
    a, _ = s.on_message((UNIT, 2, 0, 0xA01, 1, bytes([0xCA, 0])), 0.1)
    assert a == []                                                                            # what the family does not list stays unanswered
    a, ev = s.on_message((UNIT, 0x52, 0, 0xCFF, 2, bytes.fromhex('01009800cf03')), 0.2)
    assert a == [(0x52, 0, 0xCFF, 0xC, b'\x00')] and ev[0][0] == 'session'
    sent = []; t = 0.2
    while s.q and t < 100: t += 0.1; out, _ = s.step(t); sent += out
    calls = [(f, d) for fb, inst, f, op, d in sent if fb == 0x82]
    assert all(op == 6 for fb, inst, f, op, d in sent if fb == 0x82)
    assert (0x204, bytes([0, 0x16, 1])) in calls and any(f == 0x227 and d[:2] == bytes([0, 0x16]) for f, d in calls)   # the bar is handle 0x16
    assert any(f == 0x210 and d[:2] == bytes([0, 2]) and b'Hauptstrasse' in d for f, d in calls)
    assert any(f == 0x21D and d[:2] == bytes([0, 5]) for f, d in calls)
    hide = s.stop_calls()
    assert {d[:2] for _, _, f, _, d in hide if f == 0x204} == {bytes([0, int(v, 16)]) for v in g6wb()['handles'].values()}


def test_f54_status_answers():
    g = probe.load_controls('mini-f5x-hud')['guidance']
    s = most_guidance.Session(g)
    a, ev = s.on_message((UNIT, 0x52, 0, 0x001, 0, bytes.fromhex('0276')), 1.0)              # the unit subscribes to a property of the navigation
    assert a == [(0x52, 0, 0x276, 0xC, bytes.fromhex(g['status']['276']))] and ev[0][0] == 'network' and '276' in ev[0][1]
    a, ev = s.on_message((UNIT, 0x52, 0, 0x001, 0, bytes.fromhex('0d10')), 1.1)
    assert a and a[0][2] == 0xD10 and len(a[0][4]) == len(bytes.fromhex(g['status']['d10']))
    a, ev = s.on_message((UNIT, 0x52, 0, 0x001, 0, bytes.fromhex('0276')), 4.0)              # asked again (it repeats): answered again, said once
    assert len(a) == 1 and not ev
    a, _ = s.on_message((UNIT, 0x52, 0, 0x001, 0, bytes.fromhex('0abc')), 4.1)
    assert a == []                                                                            # what the family does not list stays unanswered
    t = most_guidance.Session(g6wb())
    a, _ = t.on_message((UNIT, 0x52, 0, 0x001, 0, bytes.fromhex('0276')), 1.0)
    assert a == []                                                                            # a family without a status list answers nothing


def test_session_starts_late_without_the_format_request():
    s = most_guidance.Session(g6wb())
    s.on_message((UNIT, 2, 0, 0xA01, 1, bytes([0x52, 0])), 1.0)
    _, ev = s.step(1.0 + most_guidance.LATE_S / 2)
    assert s.state == 'waiting'
    _, ev = s.step(1.0 + most_guidance.LATE_S + 0.1)
    assert s.state == 'session' and ev[0][0] == 'session'


def test_route_distances_and_arrows():
    assert most_guidance.distance_text(1234) == ('1.2', 'km') and most_guidance.distance_text(260) == ('250', 'm') and most_guidance.distance_text(64) == ('60', 'm')
    r = [tuple(map(int, p.split(','))) for p in most_guidance.arrow('right', 126, 77).split()]
    l = [tuple(map(int, p.split(','))) for p in most_guidance.arrow('left', 126, 77).split()]
    assert [126 - x for x, _ in r] == [x for x, _ in l] and all(0 <= x <= 126 and 0 <= y <= 77 for x, y in r)


def test_guidance_per_family():
    g6 = probe.load_controls('bmw-f3x-6wa'); assert g6['guidance']['dialect'] == 'f54' and 'guidance' not in g6.get('not_available', {})  # the 6WA's MOST HUDTerminal
    g = probe.load_controls('mini-f5x-hud')['guidance']
    assert g['dialect'] == 'f54' and 'guidance' not in probe.load_controls('mini-f5x-hud')['not_available']
    s = most_guidance.Session(g)
    for x, y in (tuple(map(int, p.split(','))) for p in most_guidance.arrow('right', *s.box).split()):
        assert 35 <= x <= 85 and 15 <= y <= 65                                                # the F54's picture box


def test_f54_dialect():
    c = dict(hudterm.calls(['bar:0x16:200', 'poly:5:1,2 3,4'], dialect='f54'))
    assert c[0x227] == bytes([0, 0x16, 0, 0, 0, 200, 2])                                     # as the BMW navigation sends it to an F54 (car log)
    assert c[0x21D][4] == 3                                                                   # filled polygon on the F54
    assert hudterm.calls(['create:TopFrame'], dialect='f54')[0][1].endswith(b'TopFrame\0\0\0')
    assert dict(hudterm.calls(['bar:0x16:200']))[0x227] == bytes([0, 0x16, 200])            # the 6WB's form


def test_inic_stand_in_decodes_the_short_header():
    with tempfile.TemporaryDirectory() as d:
        os.environ['INIC_LIVE'] = os.path.join(d, 'most')
        try:
            ns = {'__file__': os.path.join(ROOT, 'hmiemu', 'ports', 'inic.py')}; exec(open(ns['__file__']).read(), ns)
        finally: del os.environ['INIC_LIVE']
        # the MINI's registry question: PML, PMHL 5, FPH 04 (no SCF bytes), target 0100, FBlock 02, instance 00, A01 Get, length 2, 52 00
        ns['sent'](1, bytes([0, 0x0C, 5, 4, 1, 0, 2, 0, 0xA0, 0x11, 0, 2, 0x52, 0]), 0)
        w = open(os.path.join(d, 'most.out')).read().split()
        assert w[1:] == ['100', '2', '0', 'a01', '1', '5200']


def test_probe_guidance_end_to_end_over_a_port():
    port = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); port.bind(('127.0.0.1', 0)); port.settimeout(5)
    p = subprocess.Popen([sys.executable, '-m', 'hmiemu', 'probe', 'bmw-6wb', 'guidance', '--port', str(port.getsockname()[1]), '--for', '20', '--json'],
                         cwd=ROOT, stdout=subprocess.PIPE, text=True)
    try:
        d, peer = port.recvfrom(4096)
        assert endpoints.unpack_most(d)[1:5] == (2, 0, 0xA00, 0xC)
        port.sendto(endpoints.pack_most(UNIT, 2, 0, 0xA01, 1, bytes([0x52, 0])), peer)
        port.sendto(endpoints.pack_most(UNIT, 0x52, 0, 0xCFF, 2, bytes.fromhex('01009800cf03')), peer)
        got = []; end = time.time() + 15
        while time.time() < end and not any(m[1] == 0x82 and m[3] == 0x21D for m in got):
            got.append(endpoints.unpack_most(port.recvfrom(4096)[0]))
        assert (0x100, 2, 0, 0xA01, 0xC, bytes([1, 0, 0x52, 0])) in got and (0x100, 0x52, 0, 0xCFF, 0xC, b'\x00') in got
        assert any(m[1] == 0x82 and m[3] == 0x200 for m in got) and any(m[1] == 0x82 and m[3] == 0x21D for m in got)
    finally:
        p.terminate(); out = p.communicate(timeout=20)[0]; port.close()
    ev = [json.loads(x) for x in out.splitlines()]
    assert [e['state'] for e in ev if e['event'] == 'guidance'][:3] == ['waiting', 'network', 'session'] and ev[-1] == dict(event='done', ok=True)
