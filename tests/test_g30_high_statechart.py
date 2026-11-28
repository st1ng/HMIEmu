"""The G30 High HMI's statechart tables (hmiemu/families/g30_high/statechart.py) and the developer switch built on them.

The image is made up here in the layout the module documents: nothing of a unit's data."""
import os
import struct
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from hmiemu.families.g30_high import recipe, statechart  # noqa: E402

STATES = ['TS_Navi_Switch.r.KI', 'TS_Navi_Switch.r.HUD', 'Logic_Navi.r.L.r1.Navi_On', 'Logic_Navi.r.L.r1.Navi_Off', 'Logic_B.r.X', 'Logic_B.r.Y']
EVENTS = ['SE_RESET', 'SE_NOACTION', 'evA', 'evB']
KI, HUD, ON, OFF, X, Y = range(6)

def tr(req=(), forb=(), tgt=(), raised=(), act=()):
    return {'req': list(req), 'forb': list(forb), 'grd': [], 'tgt': list(tgt), 'raise': list(raised), 'act': list(act)}


# transitions by event number; events 4 and 5 are internal ones
TRANSITIONS = {
    0: [tr(tgt=[KI, OFF, X])],
    2: [tr(req=[KI, Y], tgt=[HUD], raised=[5], act=[1]),                                      # the switch moves to HUD
        tr(req=[HUD], tgt=[KI], raised=[5], act=[2])],                                        # and back
    3: [tr(req=[HUD, ON], forb=[X], tgt=[OFF]),                                               # a record that asks for HUD
        tr(req=[ON], tgt=[Y])],
}


def record(t):
    head = struct.pack('<3H', len(t['req']) | len(t['forb']) << 8, len(t['grd']) | len(t['tgt']) << 8, len(t['act']) | len(t['raise']) << 8)
    return head + b''.join(struct.pack('<%dH' % len(t[k]), *t[k]) for k in ('req', 'forb', 'grd', 'tgt', 'raise', 'act'))


def make_image(states=STATES):
    """records (in an order of their own), transition index, event table, event names, state names"""
    flat = [(ev, t) for ev in sorted(TRANSITIONS) for t in TRANSITIONS[ev]]
    recs = [record(t) for _, t in flat]
    order = list(range(len(flat)))[::-1]                      # the records lie in another order than their index
    order = [order[-1]] + order[:-1]                          # transition 0 stays at offset 0
    start = {}; pos = 0
    for k in order:
        start[k] = pos // 2; pos += len(recs[k])
    area = b''.join(recs[k] for k in order)
    index = struct.pack('<%dI' % len(flat), *[start[k] for k in range(len(flat))])
    counts = [len(TRANSITIONS.get(ev, [])) for ev in range(6)]
    table = [0]
    for c in counts: table.append(table[-1] + c)
    names = b''.join(e.encode() + b'\0' for e in EVENTS) + b'\0'
    state_names = b''.join(s.encode() + b'\0' for s in states) + b'\0\0\0\0'
    return b'\0' * 64 + area + index + struct.pack('<%dH' % len(table), *table) + names + b'\0' * 12 + state_names + b'\0' * 64


def test_tables_are_found_and_decoded():
    c = statechart.Chart(make_image())
    assert c.n_trans == 5 and c.n_events == 6 and c.names_states == STATES and c.names_events == EVENTS
    assert c.transition(0)['tgt'] == [KI, OFF, X]
    t = c.transition(1)
    assert (t['req'], t['tgt'], t['raise'], t['act']) == ([KI, Y], [HUD], [5], [1])
    t = c.transition(3)
    assert (t['req'], t['forb'], t['tgt']) == ([HUD, ON], [X], [OFF])


def test_navi_both_patches_keep_the_switch_at_ki():
    image = make_image()
    patches = statechart.navi_both_patches(image)
    assert sorted(w for _, w in patches) == [KI, HUD]         # one record leaves KI never, one asks for KI instead of HUD
    data = bytearray(image)
    for at, word in patches: data[at:at + 2] = struct.pack('<H', word)
    c = statechart.Chart(bytes(data))
    assert c.transition(1)['req'] == [HUD, Y] and c.transition(1)['tgt'] == [HUD]      # unreachable now: nothing leaves KI
    assert c.transition(2)['req'] == [HUD] and c.transition(2)['tgt'] == [KI]          # untouched
    assert c.transition(3)['req'] == [KI, ON]                                           # the frame's record accepts KI
    assert c.transition(4)['req'] == [ON]
    assert statechart.navi_both_patches(bytes(data)) == []                              # nothing left to patch


def test_unknown_layouts_are_refused():
    with pytest.raises(ValueError): statechart.Chart(b'\0' * 4096)
    image = make_image(STATES[:-1])                                                      # one state name too few for the highest state in the records
    with pytest.raises(ValueError): statechart.Chart(image)
    other = make_image(['TS_Other.r.A', 'TS_Other.r.B'] + STATES[2:])                    # a list without the switch
    with pytest.raises(ValueError): statechart.navi_both_patches(other)
    hud_only = make_image(STATES[:2] + ['Logic_NaviCR_HUD.r.L.r1.On', 'Logic_NaviCR_HUD.r.L.r1.Off'] + STATES[4:])    # no guidance panel of the instrument display
    with pytest.raises(ValueError, match='no guidance panel'): statechart.navi_both_patches(hud_only)


class Run:
    def __init__(self, d, rd):
        self.dir, self.rd = d, rd


def test_dev_switches_patch_a_copy(tmp_path, monkeypatch, capsys):
    image = make_image()
    (tmp_path / 'full.bin').write_bytes(image)
    rd = tmp_path / 'run'; rd.mkdir()
    r = Run(str(tmp_path), str(rd)); img = str(tmp_path / 'full.bin')
    monkeypatch.delenv('HMIEMU_DEV_GPATCH', raising=False); monkeypatch.delenv('HMIEMU_DEV_NAVI_BOTH', raising=False)
    assert recipe.dev_gpatch(r, img) == img                                              # no switch: the image itself
    monkeypatch.setattr(recipe, 'HMI_VA_OFFSET', 0x10)
    monkeypatch.setenv('HMIEMU_DEV_GPATCH', '40:abcd 52:01')                             # virtual addresses: image offset minus 0x10
    out = recipe.dev_gpatch(r, img)
    assert out != img and open(img, 'rb').read() == image                                # a copy; the set-up's image stays as it is
    d = open(out, 'rb').read()
    assert d[0x50:0x52] == b'\xab\xcd' and d[0x62] == 1 and d[:0x50] == image[:0x50]
    monkeypatch.delenv('HMIEMU_DEV_GPATCH'); monkeypatch.setenv('HMIEMU_DEV_NAVI_BOTH', '1')
    d = open(recipe.dev_gpatch(r, img), 'rb').read()
    c = statechart.Chart(d)
    assert c.transition(1)['req'] == [HUD, Y] and c.transition(3)['req'] == [KI, ON]
    (tmp_path / 'hud_only.bin').write_bytes(make_image(STATES[:2] + ['Logic_NaviCR_HUD.r.L.r1.On', 'Logic_NaviCR_HUD.r.L.r1.Off'] + STATES[4:]))
    d = open(recipe.dev_gpatch(r, str(tmp_path / 'hud_only.bin')), 'rb').read()               # refused with a message, the image stays as it is
    assert d == open(tmp_path / 'hud_only.bin', 'rb').read()
    assert 'ignored' in capsys.readouterr().err
