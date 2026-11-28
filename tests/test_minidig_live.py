"""The MINI digital link stand-in takes live link messages (hmiemu/run/minidig_link.py Live) and the family's controls describe them."""
import importlib.util
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


def load_live():
    src = open(os.path.join(ROOT, 'hmiemu', 'run', 'minidig_link.py')).read().replace('\nmain()\n', '\n')       # the module runs main() at its end
    ns = {'__name__': 'minidig_link'}; exec(compile(src, 'minidig_link.py', 'exec'), ns)
    return ns['Live']


def test_live_values_become_link_messages(tmp_path):
    Live = load_live(); f = tmp_path / 'can.in'; f.write_text('')
    live = Live(str(f)); q = []
    live.poll(q, 100.0); assert q == []
    f.write_text('1937 5800\n1720 1d\n')
    live.poll(q, 100.0)
    assert q == [bytes.fromhex('1937 02 5800'.replace(' ', '')), bytes.fromhex('1720 01 1d'.replace(' ', ''))]
    q.clear(); live.poll(q, 100.2); assert q == []                                  # not again at once
    live.poll(q, 101.5); assert len(q) == 2                                         # once a second
    q.clear(); f.write_text('1937 5800\n1720 1d\n1937 6400\n')
    live.poll(q, 101.6)
    assert bytes.fromhex('193702' + '6400') in q                                    # a changed value goes out at once


def test_live_ignores_what_cannot_be_a_fixed_link_message(tmp_path):
    Live = load_live(); f = tmp_path / 'can.in'
    f.write_text('2301 00\nzz 00\n1937\n1937 58\n1a1d 0004\n12345 00\n')
    live = Live(str(f)); q = []; live.poll(q, 50.0)
    ids = [x[:2].hex() for x in q]
    assert '2301' not in ids and sorted(ids) == ['1937', '1a1d']          # 2xxx is the variable length form and the others are no messages; the newest value of an id counts
    assert bytes.fromhex('193701' + '58') in q


def test_partial_last_line_waits(tmp_path):
    Live = load_live(); f = tmp_path / 'can.in'; f.write_text('1937 58')
    live = Live(str(f)); q = []; live.poll(q, 1.0); assert q == []
    f.write_text('1937 5800\n'); live.poll(q, 1.1); assert q == [bytes.fromhex('1937025800')]


def test_family_controls_match_the_link():
    c = json.load(open(os.path.join(ROOT, 'hmiemu', 'families', 'mini_digital', 'controls.json')))
    assert [b['name'] for b in c['buses']] == ['link'] and {m['id'] for m in c['messages']} == {'1720', '1937'}
    assert {s['name'] for s in c['signals']} == {'ignition', 'speed'} and set(c['not_available']) == {'rpm', 'gear'}
    from hmiemu.families.mini_digital import recipe
    assert 'can' in recipe.PORTS and recipe.CAN_BUS == c['buses'][0]['name']


def test_can_bridge_attaches_without_a_sleeping_start(tmp_path):
    """a family that starts at once (no wake-up by CAN) never kept frames: attach(keep_pending=True) must not trip over that"""
    from hmiemu.ports.endpoints import CanFileBridge

    class Ev:
        def emit(self, *a, **k): pass
    b = CanFileBridge('link', Ev())
    b.attach(str(tmp_path / 'can'), keep_pending=True)
    assert b.pending == [] and (tmp_path / 'can.in').exists()
    b.detach()


def test_hud_picture_is_turned_over_and_the_cluster_is_not():
    """the MINI digital cluster draws its HUD upside down against the instrument display: the renderer flips that display only"""
    import importlib.util
    spec = importlib.util.spec_from_file_location('liverender', os.path.join(ROOT, 'hmiemu', 'run', 'liverender.py'))
    sys.path.insert(0, os.path.join(ROOT, 'hmiemu', 'run'))
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    assert m.flip_displays(['a', 'b', '--flip-display', 'hud', '--gpu']) == {'hud'} and m.flip_displays(['--flip-display']) == set()
    from hmiemu.families.mini_digital import recipe
    assert recipe.FLIP is False and recipe.FLIP_DISPLAYS == ('hud',)
