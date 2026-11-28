"""Tests of the hud-03 family that need no firmware: the decoder of the FR runner's output log, the frame descriptions, the registry entry and the
recipe. The lines of the log are generated here."""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from hmiemu.run import hud03                                   # noqa: E402
from hmiemu.run.hud03 import OutputDecoder, describe_can, PPG_GROUPS, STEPPER_PORT, STEPPER_RING   # noqa: E402
from hmiemu.families import registry                           # noqa: E402
from hmiemu.families.hud_03 import recipe                      # noqa: E402


def line(t, a, v):
    return '%d %x %02x' % (t, a, v)


def feed(dec, lines):
    return [dec.feed(l) for l in lines]


def test_blank_state():
    d = OutputDecoder()
    assert d.view() == {'backlight': {'0': 0.0, '1': 0.0, '3': 0.0}, 'mirror': {'steps': 0, 'moving': False}}


def test_stepper_counts_both_directions():
    d = OutputDecoder(); t = 0
    for n in range(10):                                   # ten half steps one way (the ring in its order)
        t += 3; d.feed(line(t, STEPPER_PORT, STEPPER_RING[n % 8] | 0x30))
    assert d.steps == 9 and d.coils != 0 and d.view()['mirror']['moving'] is True    # the first pattern only sets the start
    for n in range(4):                                    # four back
        t += 3; d.feed(line(t, STEPPER_PORT, STEPPER_RING[(9 - 1 - n) % 8]))
    assert d.steps == 5
    d.feed(line(t + 3, STEPPER_PORT, 0x00))
    assert d.view()['mirror'] == {'steps': 5, 'moving': False}                          # coils off: stopped, position kept
    assert d.t_ms == t + 3 and d.skipped == 0


def test_stepper_ignores_the_upper_nibble_and_counts_skips():
    d = OutputDecoder()
    d.feed(line(1, STEPPER_PORT, 0xF0 | STEPPER_RING[0])); d.feed(line(2, STEPPER_PORT, 0x00 | STEPPER_RING[1]))
    assert d.steps == 1
    d.feed(line(3, STEPPER_PORT, STEPPER_RING[4]))        # three patterns ahead: not one step
    assert d.steps == 1 and d.skipped == 1


def write_group(dec, ch, cycle, duty, ctl0, ctl1, t=0):
    b = PPG_GROUPS[ch]
    for i, v in enumerate((cycle >> 8, cycle & 255, duty >> 8, duty & 255, ctl0, ctl1)):
        dec.feed(line(t, b + i, v))


def test_backlight_duty_from_the_register_group():
    d = OutputDecoder()
    write_group(d, 0, 0x70CF, 0, 0x86, 0x00)              # stopped: duty 0 whatever the duty register
    assert d.duty(0) == 0.0
    write_group(d, 0, 0x70CF, 0x3867, 0x94, 0x40)         # running at half of the period (duty register + 1 over period)
    assert abs(d.duty(0) - 0x3868 / 0x70D0) < 1e-9
    assert d.view()['backlight']['0'] == round(0x3868 / 0x70D0, 4)
    write_group(d, 3, 0x1B81, 0x1B81, 0x94, 0x40)         # the duty may not exceed 1.0
    assert d.duty(3) == 1.0
    write_group(d, 1, 0x1B81, 0x10, 0x84, 0x00)           # control byte without the running bit: stopped
    assert d.duty(1) == 0.0


def test_feed_reports_changes_and_ignores_junk():
    d = OutputDecoder()
    assert d.feed('') is False and d.feed('x y z') is False and d.feed('1 2') is False
    assert d.feed(line(5, STEPPER_PORT, STEPPER_RING[0])) is True         # coils on: 'moving' changes
    assert d.feed(line(6, 0x300, 1)) is False                              # an address that is not an output
    assert d.feed(line(7, STEPPER_PORT, STEPPER_RING[1])) is True and d.steps == 1


def test_describe_can():
    assert 'network management' in describe_can(0x53D, bytes(8))
    assert describe_can(0x213, bytes([0x57, 0, 0, 0xFC])) == 'status message, alive counter 7'
    assert describe_can(0x5BD, bytes(8)) == '' and describe_can(0x213, bytes(8)) == ''


def test_registry_entry():
    f = registry.by_id('hud-03')
    assert f['displays'] == ['hud'] and f['ports'] == ['power', 'can'] and f['support'] == 'partial'      # the HUD picture is the companion cluster's
    for n in ('HUD-03-HUD-F07_LL', 'HUD-03-HUD-F12_F13_LL_FC', 'HUD-03-HUD-F25_LL'):
        assert registry.match(n)['id'] == 'hud-03'
    assert registry.match('HUD-HX_SLP3D-HUD') is None and registry.other_note('HUD-03-X') == ''


def test_recipe_facts():
    assert recipe.FAMILY == 'hud-03' and recipe.BASE == '40000' and recipe.IMAGE == '0705.bin'
    assert set(recipe.OUTPUTS) == {'0705.bin', 'eeprom.bin'} and recipe.DISPLAYS == {(512, 128): 'hud'}
    assert recipe.COMPANION['family'] == 'bmw-f3x-6wa'
    assert recipe.FR_ENV['HUD_EE_PORT'] == 'f' and recipe.FR_ENV['HUD_EE_ABITS'] == '10' and recipe.FR_ENV['HUD_EE_WBITS'] == '16'
    assert hud03.WATCHED.split(',')[0] == '19-19'


def test_setup_creates_a_blank_eeprom_and_keeps_an_existing_one(tmp_path):
    class Ctx: pass
    c = Ctx(); c.dir = str(tmp_path); c.psdz = str(tmp_path / 'psdz')
    # a made-up PSdZ folder with an empty unit 705 (the unpacker is not run here)
    swfl = tmp_path / 'psdz' / 'swe' / 'swfl'; swfl.mkdir(parents=True)
    (swfl / 'swfl_00000705.bin.001_002_003').write_bytes(b'x'); (swfl / 'swfl_00000705.xml.001_002_003').write_text('<x/>')
    S = recipe.setup_steps(c)
    assert [s['id'] for s in S] == ['unit_0705', 'eeprom']
    S[1]['fn']()
    p = tmp_path / 'eeprom.bin'
    assert p.read_bytes() == b'\xff' * 2048
    p.write_bytes(b'\x00' * 2048); S[1]['fn']()
    assert p.read_bytes() == b'\x00' * 2048                                # never overwritten


def test_controls_file_is_ours_and_valid():
    j = json.load(open(os.path.join(os.path.dirname(recipe.__file__), 'controls.json')))
    assert j['family'] == 'hud-03' and {m['name'] for m in j['messages']} >= {'network_management_510', 'terminal_12F', 'dimming_202'}
    assert {'rpm', 'gear', 'guidance'} <= set(j['not_available']) and 'guidance' not in j      # the 6WA cluster beside it has no MOST and all(s['verified'] is False for s in j['signals'])


def test_companion_frames_become_the_huds_pictures_and_its_most_port_is_announced(tmp_path):
    """hud-03 shows its cluster's HUD pictures as its own and announces the cluster's MOST port for the guidance probe"""
    import io, json as _json, os as _os
    from hmiemu.run.hud03 import Hud03Run

    class Ev:
        def __init__(self): self.out = []
        def emit(self, name, **kw): self.out.append((name, kw))
        def log(self, t): self.out.append(('log', t))
        def state(self, *a): pass

    r = Hud03Run.__new__(Hud03Run)
    r.ev = Ev(); r.frames = 0; r.extra_ports = {}; r.rd = str(tmp_path); r.fam = 'hud-03'
    import socket
    class P:
        def __init__(self, fd): self.stdout = type('S', (), {'fileno': lambda s: fd})()
    rfd, wfd = _os.pipe(); _os.set_blocking(rfd, False)
    r.comp = dict(p=P(rfd), buf=b'', port=None, sock=socket.socket(socket.AF_INET, socket.SOCK_DGRAM), fam='bmw-6wb')
    announced = []
    r.announce = lambda: announced.append(dict(r.extra_ports))
    _os.write(wfd, (_json.dumps(dict(event='ports', can=[dict(bus='k-can', port=5555)], most=dict(kind='udp', port=6666))) + '\n' +
                    _json.dumps(dict(event='frame', display='cluster', n=1, width=1280, height=480, path='/x/c.png')) + '\n' +
                    _json.dumps(dict(event='frame', display='hud', n=7, width=480, height=240, path='/x/h.png')) + '\n').encode())
    r.poll_companion()
    assert r.comp['port'] == 5555 and announced == [dict(most=dict(kind='udp', port=6666))]
    frames = [kw for n, kw in r.ev.out if n == 'frame']
    assert frames == [dict(display='hud', n=1, width=480, height=240, path='/x/h.png')]            # only the HUD, numbered by this run
    r.comp['sock'].close()
