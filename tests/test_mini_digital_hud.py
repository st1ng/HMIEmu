"""The MINI digital cluster's HUD set-up (hmiemu/families/mini_digital/recipe.py kss_argv, docs/families/mini-digital.md section 8): what the stand-in function processor
plays so that the unit's HMI draws its HUD, and the head unit stand-in tool for the HUD terminal (hmiemu/dev/minidig_hud.py). No firmware is needed."""
import importlib.util
import os
import sys
import tempfile
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from hmiemu.families.mini_digital import recipe  # noqa: E402


def argv(env):
    d = tempfile.mkdtemp(); open(os.path.join(d, 'cfg0.txt'), 'w').write('00' * 110 + '\n')
    r = types.SimpleNamespace(dir=d, rd=d)
    old = {k: os.environ.pop(k, None) for k in ('HMIEMU_MINI_HUD', 'HMIEMU_MINI_CFG', 'HMIEMU_MINI_LINK')}
    os.environ.update(env)
    try: a = recipe.kss_argv(r)
    finally:
        for k in ('HMIEMU_MINI_HUD', 'HMIEMU_MINI_CFG', 'HMIEMU_MINI_LINK'): os.environ.pop(k, None)
        os.environ.update({k: v for k, v in old.items() if v is not None})
    return a, d


def test_default_run_is_coded_for_the_hud_and_takes_live_values():
    a, d = argv({})
    cfg = bytes.fromhex(open(os.path.join(d, 'cfg_dev.txt')).read().strip())
    assert cfg[42] & 2 and cfg[60] & 1 and cfg[59] == 10                                      # the HUD is part of the run
    assert cfg[40] & 1 and cfg[44] & 4                                                        # the whole picture of the instrument display (bars, navigation allowed)
    m = a[a.index('+300'):]
    assert m[1:3] == ['1720:01', '1723:01'] and '1720:1d' in m and '1a1d:0004' not in m and '1803:01' in m          # the Kombi selection comes with the guidance, not with the start
    assert m[-1] == '--live=' + os.path.join(d, 'can.in')                                     # what the controls set reaches the link


def test_run_without_the_hud_plays_only_the_instrument_display_parts():
    a, d = argv({'HMIEMU_MINI_HUD': '0'})
    cfg = bytes.fromhex(open(os.path.join(d, 'cfg_dev.txt')).read().strip())
    assert not cfg[42] & 2 and not cfg[60] & 1 and cfg[40] & 1
    m = a[a.index('+300'):]
    assert '1803:01' not in m and '1a67:05' not in m and '1720:1d' in m


def test_hud_mode_codes_the_hud_and_plays_ignition_and_hud_status():
    a, d = argv({'HMIEMU_MINI_HUD': '1', 'HMIEMU_MINI_LINK': '+3000,1937:5800'})
    cfg = bytes.fromhex(open(os.path.join(d, 'cfg_dev.txt')).read().strip())
    assert cfg[42] & 2 and cfg[60] & 1 and cfg[59] == 10                                      # HUD installed, HUD frame coded with its timing
    m = a[a.index('+300'):]
    assert m[1:3] == ['1720:01', '1723:01'] and '1720:1d' in m                                # terminal 15 comes on after the start (bit 3 of the terminal state)
    assert m.index('1720:1d') > m.index('?1910') > m.index('1723:01')                         # only once the HMI has sent its first request
    for x in ('1803:01', '1985:01', '1803:02', '1985:02', '1803:03', '1985:03', '1a67:05', '1a68:05'): assert x in m
    assert m.index('1985:03') > m.index('1985:02') > m.index('1985:01')                       # start-up, ready, display on, in this order
    assert m[-3:-1] == ['+3000', '1937:5800']                                                 # developer messages after them (the live file comes last)


def test_configuration_overrides_stay_possible():
    a, d = argv({'HMIEMU_MINI_HUD': '1', 'HMIEMU_MINI_CFG': '59:14'})
    cfg = bytes.fromhex(open(os.path.join(d, 'cfg_dev.txt')).read().strip())
    assert cfg[59] == 0x14 and cfg[60] & 1


def load_tool():
    spec = importlib.util.spec_from_file_location('minidig_hud', os.path.join(ROOT, 'hmiemu', 'dev', 'minidig_hud.py'))
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    return m


def test_head_unit_tool_steps():
    m = load_tool()
    c = m.steps_of(['set:c01:783c', 'stat:52.0:276:01', 'setget:c01:7fff', 'wait:500', 'scan:13-14:8x8:0,0:0x83:solid'])
    assert c[0] == (0xC01, bytes.fromhex('783c'), 0)                                          # a property Set
    assert c[1] == (0x276, b'\x01', 0xC, 0x52, 0)                                             # a Status of the navigation 52/0
    assert c[2] == (0xC01, bytes.fromhex('7fff'), 2) and c[3] == ('wait', 500)
    bm = c[4:]
    assert [x[0] for x in bm] == [0xC05, 0xC05] and all(x[2] == 6 for x in bm)                # one C05 segment per handle, StartResult
    assert bm[0][1][:8] == bytes.fromhex('0013000000008301') and bm[1][1][:2] == b'\x00\x14'  # handle, x, y, format byte 0x83, segment 1 of 1


def test_video_store_only_with_the_developer_switch():
    d = tempfile.mkdtemp(); open(os.path.join(d, 'vpu_store.bin'), 'wb').write(b'VPUF' + bytes(4))        # an existing store is not made again (no ffmpeg needed)
    r = types.SimpleNamespace(dir=d, rd=d, state=d, inic_port=None)
    old = os.environ.pop('HMIEMU_MINI_VIDEO', None)
    try:
        assert 'MINIDIG_VPUFRAMES' not in recipe.gss_env(r)
        os.environ['HMIEMU_MINI_VIDEO'] = '1'
        assert recipe.gss_env(r)['MINIDIG_VPUFRAMES'] == os.path.join(d, 'vpu_store.bin')
    finally:
        os.environ.pop('HMIEMU_MINI_VIDEO', None)
        if old is not None: os.environ['HMIEMU_MINI_VIDEO'] = old


def test_batch_tool_packs_hud_terminal_calls_into_short_sets():
    spec = importlib.util.spec_from_file_location('minidig_batch', os.path.join(ROOT, 'hmiemu', 'dev', 'minidig_batch.py'))
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    sets, skipped = m.batches(['setup', 'show:1,2', 'poly:5:40,66 60,6 80,66 60,48'], 'f54')
    assert sets and not skipped and all(len(x) <= 50 for x in sets)                         # one Set must fit the control channel's 64 byte page
    calls = m.hudterm.calls(['setup', 'show:1,2', 'poly:5:40,66 60,6 80,66 60,48'], dialect='f54')
    got = [r for x in sets for r in m.records(x)]
    assert [(f, op, bytes(d)) for f, op, d in got] == [(c[0], 6, bytes(c[1])) for c in calls]  # every call, in order, as a StartResult record
    assert m.batches(['text:2:' + 'x' * 60], 'f54', 50)[1]                                  # a call that cannot fit is reported, not cut
