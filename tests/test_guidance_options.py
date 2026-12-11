"""A typed manoeuvre for `probe <family> guidance` (--direction, --street, --distance) over MOST and over SOME/IP (hmiemu/someip_guidance.py)."""
import json
import os
import socket
import stat
import sys
import time

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from hmiemu import most_guidance, probe, someip_guidance  # noqa: E402
from hmiemu.ports import hudterm  # noqa: E402


def test_split_distance():
    assert most_guidance.split_distance('1.4km') == ('1.4', 'km')
    assert most_guidance.split_distance(' 1,4 km ') == ('1.4', 'km')
    assert most_guidance.split_distance('300') == ('300', 'm')
    assert most_guidance.split_distance('soon') is None and most_guidance.split_distance('') is None
    assert most_guidance.metres_of_text('1.4km') == 1400 and most_guidance.metres_of_text('2 mi') == 3219


def steps_of(sess):
    """the terminal calls of the first leg: texts by handle"""
    texts = {}
    for fb, inst, fkt, op, data in sess.q:
        if fkt == 0x210: texts[data[1]] = data[3:].rstrip(b'\0').decode('latin-1')
    return texts


def test_most_session_shows_the_typed_manoeuvre_and_keeps_it():
    g = probe.load_controls('bmw-6wb')['guidance']
    route, shown = most_guidance.fixed_leg('Sample street', 'right', '1.4km')
    s = most_guidance.Session(g, route, shown)
    s._start(0.0)
    h = s.h
    t = steps_of(s)
    assert any(c[2] == 0x21D for c in s.q)                           # the arrow is drawn as a filled polygon
    assert t[h['street']] == 'Sample street' and t[h['distance']] == '1.4' and t[h['unit']] == 'km'
    # it stands still: a minute later the same manoeuvre, no new leg
    for k in range(1, 60):
        s.q.clear(); s.step(float(k * 2))
    assert s.leg == 0 and s.left == 1400.0 and s.shown == ('1.4', 'km')


def test_most_session_without_options_is_the_demonstration():
    g = probe.load_controls('bmw-6wb')['guidance']
    s = most_guidance.Session(g)
    assert s.route is most_guidance.ROUTE and s.shown is None
    s._start(0.0); s.next_upd = 0.0; s.step(5.0)
    assert s.left < most_guidance.ROUTE[0][2]                        # it counts down


def test_most_street_only_keeps_the_countdown():
    route, shown = most_guidance.fixed_leg('Only street', None, None)
    assert route[0][0] == 'Only street' and route[0][1] == most_guidance.ROUTE[0][1] and shown is None


def test_someip_route_fixed_and_demo():
    r = someip_guidance.Route(('Sample street', 'right', '1.4km'))
    nav, note = r.nav(10.0)
    assert nav == dict(active=True, maneuverType=2, turnAngle=90, maneuverDistanceText='1.4km', afterRoadName='Sample street') and note is None
    nav, note = r.nav(500.0)
    assert nav['maneuverDistanceText'] == '1.4km'                      # it does not count down
    d = someip_guidance.Route(None)
    n1, _ = d.nav(0.0); n2, _ = d.nav(4.0)
    assert n1['afterRoadName'] == 'Main Street' and n1['maneuverType'] == 2 and n2['maneuverDistanceText'] != n1['maneuverDistanceText']
    left = someip_guidance.nav_for('X', 'left', '50 m')
    assert left['maneuverType'] == 1 and left['turnAngle'] == -90 and someip_guidance.nav_for('X', 'straight', '5 m')['maneuverType'] == 3


def test_someip_manoeuvre_goes_to_the_writer_as_the_phone_gives_it():
    from hmiemu import guidance
    nav = someip_guidance.nav_for('Sample street', 'right', '1.4km')
    line, metres = guidance.man_line(nav)
    assert line == 'man 2 90 0 1400 2 1.4km|Sample street|' and metres == 1400


def test_someip_probe_says_what_is_missing(tmp_path):
    class Ev:
        def __init__(self): self.out = []
        def emit(self, name, **kw): self.out.append((name, kw))
        def log(self, t): self.out.append(('log', t))
    class A: pass
    a = A(); a.work = str(tmp_path)
    err = someip_guidance.run(Ev(), a, 'g30-high', [], None)
    assert 'no running instance' in err
    # a run that announces its ports but no writer built
    rd = tmp_path / 'g30-high' / 'run'; rd.mkdir(parents=True)
    (rd / 'ports.json').write_text(json.dumps(dict(pid=os.getpid(), someip=dict(ports={'30502': 40000}))))
    err = someip_guidance.run(Ev(), a, 'g30-high', [], None)
    assert 'no guidance writer' in err and 'HMIEMU_KOMBI_HOST' in err


def test_g30_families_offer_guidance_over_someip():
    for fam in ('g30-high', 'g30-mid', 'rr-bo'):
        g = probe.load_controls(fam)['guidance']
        assert g['transport'] == 'someip' and g['service'] == 'B006'


def test_batch_inlet_packs_calls_into_0x300_sets():
    """the MINI digital cluster takes the terminal's calls only as records inside a 0x300 Set (at most 50 data bytes), the arrow in a double buffer"""
    import struct
    g = probe.load_controls('mini-digital')['guidance']
    assert g['inlet'] == 'batch'
    s = most_guidance.Session(g, *most_guidance.fixed_leg('Sample street', 'right', '1.4km'))
    s._start_setup(0.0); s._start_draw(30.0)
    assert s.q and all(m[2] == 0x300 and m[3] == 0 and len(m[4]) <= 50 for m in s.q)           # Set messages to function 0x300, none too long
    records = []
    for m in s.q:
        d, o = m[4], 0
        while o < len(d):
            h, n = struct.unpack_from('>HH', d, o); records.append((h >> 4, h & 15, d[o + 4:o + 4 + n])); o += 4 + n
    assert all(op == 6 for _, op, _ in records)                                                 # StartResult records
    fk = [f for f, _, _ in records]
    assert fk.index(0x204) > fk.index(0x200) and fk.index(0x21D) > fk.index(0x204)               # created, shown, then drawn
    assert (0x20E, 6, bytes.fromhex('00050006')) in records                                    # the arrow goes into buffer 6, then 5 is hidden and 6 shown
    texts = [d for f, _, d in records if f == 0x210]
    assert any(b'Sample street' in t for t in texts) and any(t[3:].startswith(b'1.4') for t in texts)
    # the end: everything hidden, also in Sets
    stop = s.stop_calls()
    assert stop and all(m[2] == 0x300 for m in stop)
    # a second manoeuvre draws into the other buffer
    s.leg = 0; s.last = None
    s.q.clear(); s.route = [('Next street', 'left', 500)]; s.shown = ('500', 'm'); s._show_leg(force=True)
    rec2 = []
    for m in s.q:
        d, o = m[4], 0
        while o < len(d):
            h, n = struct.unpack_from('>HH', d, o); rec2.append((h >> 4, d[o + 4:o + 4 + n])); o += 4 + n
    assert (0x20E, bytes.fromhex('00060005')) in rec2


def test_batch_inlet_waits_for_the_registry_then_sets_up_then_draws():
    g = probe.load_controls('mini-digital')['guidance']
    s = most_guidance.Session(g, *most_guidance.fixed_leg('Sample street', 'right', '1.4km'))
    out, ev = s.step(0.0)
    assert any(m[2] == 0xA00 for m in out) and s.state == 'waiting'                           # the network master says: configuration OK
    s.on_message((0x100, 2, 0, 0xA01, 1, bytes([0x52, 0x00])), 1.0)                           # the unit asks the registry
    s.step(2.0); assert s.state == 'waiting'                                                    # not yet: the unit gets its time
    out, ev = s.step(1.0 + s.settle + 0.1)
    assert s.state == 'setup' and ev and s.q                                                    # set-up Sets first
    n_setup = len(s.q)
    # the picture-format request is answered; the drawing waits until the set-up Sets are out, then goes at once
    out, ev = s.on_message((0x100, 0x52, 0, 0xCFF, 2, b''), 5.0)
    assert out and out[0][2] == 0xCFF and s.state == 'setup'
    t = 1.0 + s.settle + 0.2; sent = 0
    while s.q and sent < n_setup:
        t += s.gap + 0.01; out, ev = s.step(t); sent += len(out)
    assert s.state == 'setup' and not s.q                                                       # all set-up Sets sent, the drawing not yet queued
    out, ev = s.step(t + 0.01)
    assert s.state == 'session' and s.q and t < 1.0 + s.settle + s.draw_after                  # drawn right after the set-up, long before draw_after


def test_batch_inlet_draws_after_draw_after_without_the_format_request():
    g = probe.load_controls('mini-digital')['guidance']
    s = most_guidance.Session(g, *most_guidance.fixed_leg('Sample street', 'right', '1.4km'))
    s.on_message((0x100, 2, 0, 0xA01, 1, bytes([0x52, 0x00])), 1.0)
    s.step(1.0 + s.settle + 0.1); assert s.state == 'setup'
    s.q.clear()
    s.step(1.0 + s.settle + s.draw_after - 1); assert s.state == 'setup'                     # no picture-format request: the drawing waits for draw_after
    s.step(1.0 + s.settle + s.draw_after + 0.2); assert s.state == 'session'


def test_batch_family_switches_the_kombi_selection_on_when_the_network_is_up():
    """link_on: the stand-in's link message 1A1D = 0x0400 (navigation) goes out once the cluster has asked the registry, not at the start"""
    g = probe.load_controls('mini-digital')['guidance']
    assert g['link_on'] == ['1a1d:0004'] and g['link_off'] == ['1a1d:0000']
    s = most_guidance.Session(g)
    out, ev = s.step(0.0); assert not any(st == 'link' for st, _ in ev)
    out, ev = s.on_message((0x100, 2, 0, 0xA01, 1, bytes([0x52, 0x00])), 1.0)
    assert [t for st, t in ev if st == 'link'] == ['1a1d:0004']
    out, ev = s.on_message((0x100, 2, 0, 0xA01, 1, bytes([0x52, 0x00])), 2.0)
    assert not any(st == 'link' for st, _ in ev)                                                # only once
