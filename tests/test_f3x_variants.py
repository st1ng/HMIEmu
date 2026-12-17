"""bmw-f3x-6wa variants: registry matching and set-up of all unit sets from generated (made-up) units."""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from hmiemu.families import registry
from hmiemu.families.bmw_f3x_6wa import recipe
from hmiemu.setup import steps


def test_registry_matches_both_variants():
    for name in ('KOMBI-CT_M_01-KOMBI-F3X_LL_B5_H_U', 'KOMBI-CT_M_02-KOMBI-F8X_LL_B9_M_H_U'):
        assert registry.match(name)['id'] == 'bmw-f3x-6wa'
    assert registry.match('x', ['000025a5', '000025a6'])['id'] == 'bmw-f3x-6wa'
    assert registry.match('KOMBI-CT_M_RD1-x')['id'] == 'ct-halo'


def test_variant_of():
    assert recipe.variant_of(None) == 'ct-m-01'
    assert recipe.variant_of('KOMBI-CT_M_02-KOMBI-F8X_RL_B9_M_H_U') == 'ct-m-02'
    with pytest.raises(steps.SetupError): recipe.variant_of('KOMBI-MINI_M-x')


def _unit(folder, unit, version, base, data):
    n = 'swfl_%08x' % int(unit, 16)
    open(os.path.join(folder, '%s.bin.%s' % (n, version)), 'wb').write(data)
    xml = ('<FLASH-SEGMENT COMPRESSION-STATUS="UNCOMPRESSED"><SOURCE-START-ADDRESS>0</SOURCE-START-ADDRESS><SOURCE-END-ADDRESS>%X</SOURCE-END-ADDRESS>'
           '<TARGET-START-ADDRESS>%X</TARGET-START-ADDRESS><TARGET-END-ADDRESS>%X</TARGET-END-ADDRESS></FLASH-SEGMENT>' % (len(data) - 1, base, base + len(data) - 1))
    open(os.path.join(folder, '%s.xml.%s' % (n, version)), 'w').write(xml)


class _Ev:
    def progress(self, i, n, t): pass
    def log(self, t): pass


@pytest.mark.parametrize('vid', ['ct-m-01', 'ct-m-02', 'ct-m-01-no-hud'])
def test_setup_builds_images(tmp_path, vid):
    psdz = tmp_path / 'psdz'; swfl = psdz / 'swe' / 'swfl'; swfl.mkdir(parents=True)
    v = recipe.VARIANTS[vid]
    _unit(str(swfl), v['fr_app'], '001_000_001', 0x40000, bytes([1]) * 0x100)
    _unit(str(swfl), v['fr_cfg'], '001_000_001', 0x140000, bytes([2]) * 0x40)
    _unit(str(swfl), v['fr_cc'], '001_000_001', 0x144000, bytes([3]) * 0x40)
    _unit(str(swfl), v['arm'], '001_000_001', 0x10040000, bytes([4]) * 0x80)
    base = 0x101C0000 if vid == 'ct-m-01-no-hud' else 0x10240000
    _unit(str(swfl), v['gfx'], '001_000_001', base, bytes([5]) * 0x80)

    class C: pass
    c = C(); c.dir = str(tmp_path / 'w'); c.psdz = str(psdz); c.variant = vid
    os.makedirs(c.dir)
    steps.Runner(_Ev(), c.dir, recipe.setup_steps(c)).run()
    img = open(os.path.join(c.dir, vid, 'fr_flat.bin'), 'rb').read()
    flash = (tmp_path / 'w' / vid / 'jade' / 'flash.0.bin').read_bytes()
    assert flash[base - 0x10000000:base - 0x10000000 + 128] == bytes([5]) * 128
    assert len(img) == recipe.FR_SIZE
    assert img[0] == 1 and img[0x100] == 0xFF and img[0x100000] == 2 and img[0x104000] == 3
    assert open(os.path.join(c.dir, vid, 'arm.bin'), 'rb').read() == bytes([4]) * 0x80
    assert open(os.path.join(c.dir, vid, 'gfx.bin'), 'rb').read() == bytes([5]) * 0x80


def test_setup_reports_missing_unit(tmp_path):
    (tmp_path / 'swe' / 'swfl').mkdir(parents=True)

    class C: pass
    c = C(); c.dir = str(tmp_path / 'w'); c.psdz = str(tmp_path); c.variant = 'ct-m-02'
    with pytest.raises(steps.SetupError): recipe.setup_steps(c)


def test_cluster_only():
    vid = 'ct-m-01-no-hud'
    assert recipe.units_of(vid) == ['110e', '1114', '1111', '110b', '1117']
    assert registry.match('x', ['0000110b', '00001117'])['id'] == recipe.FAMILY
    assert recipe.variant_of('KOMBI-CT_M_01') == 'ct-m-01'
    r = recipe.for_variant(vid)
    assert r.MOST and list(r.DISPLAYS) == ['cluster']
    assert r.JADE_DISPLAYS == ['cluster=502C2000/502DB000:160']
    assert r.INIC_MODEL == 'inic_6wa.py'
    assert r.INIC_ENV == {'INIC_AGAIN': '0'}
    assert r.JADE_ENV['JADE_MLB'] == 'FFF60000:1:29'
    for other in (None, 'ct-m-02'):
        hud = recipe.for_variant(other)
        assert hud.INIC_MODEL == 'inic_6wa.py'
        assert 'INIC_AGAIN' not in getattr(hud, 'INIC_ENV', {})
        assert len(hud.JADE_DISPLAYS) == 2
        assert not hasattr(hud, 'JADE_RENDERER')


def test_colour_layer():
    from hmiemu.families.bmw_f3x_6wa.render import composite
    text = bytes([45, 45, 45]) * 4
    pixels = (0x8001, 0x7fff, 0xfc00, 0xffff)
    colour = b''.join(p.to_bytes(2, 'little') for p in pixels)
    assert composite(text, colour) == text[:6] + bytes([255, 0, 0, 255, 255, 255])


def test_no_hud_session_does_not_change_6wb():
    from hmiemu import most_guidance, probe
    from hmiemu.ports import hudterm
    before = probe.load_controls('bmw-6wb')
    dialects = dict(hudterm.DIALECTS)
    s = most_guidance.Session(recipe.GUIDANCE, *most_guidance.fixed_leg('Example', 'left', '5 m'))
    for fkt, value in ((0x276, bytes([1])), (0xD10, bytes(9))):
        answer, _ = s.on_message((0x100, 0x52, 0, 1, 0, fkt.to_bytes(2, 'big')), 0)
        assert answer == [(0x52, 0, fkt, 12, value)]
    s.on_message((0x100, 0x52, 0, 0xCFF, 2, b''), 1)
    assert s.state == 'session'
    # The probe draws on a 126 by 77 grid. Keep the two scales within a pixel.
    w, h, x, y = s.box
    assert abs(w * 77 / 126 - h) < 1
    assert 0 <= x < x + w <= 176 and 0 <= y < y + h <= 126
    bar = [data[2] for _, _, f, _, data in s.q if f == 0x204 and data[:2] == bytes([0, 0x16])]
    assert bar and bar[-1] == 0
    assert any(f == 0x21D and data[4] == 3 for _, _, f, _, data in s.q)
    assert sum(f == 0x210 for _, _, f, _, _ in s.q) == 3
    assert probe.load_controls('bmw-6wb') == before
    assert hudterm.DIALECTS == dialects


def test_no_hud_run_clears_previous_hud(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from hmiemu import run_cmd
    vid = 'ct-m-01-no-hud'
    family = tmp_path / recipe.FAMILY
    for name in recipe.OUTPUTS:
        path = family / vid / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
    out = family / 'out'
    out.mkdir()
    for name in ('cluster.png', 'hud.png', 'other.png'):
        (out / name).touch()

    def init(self, args, rec, ev):
        self.out, self.rec = out, rec
        assert list(rec.DISPLAYS) == ['cluster']

    monkeypatch.setattr(run_cmd.FrJadeRun, '__init__', init)
    monkeypatch.setattr(run_cmd.FrJadeRun, 'loop', run_cmd.FrJadeRun.clear_pictures)
    run_cmd.main(SimpleNamespace(family=recipe.FAMILY, work=str(tmp_path), variant=vid, json=False))
    assert list(out.iterdir()) == [out / 'other.png']


def test_independent_picture_buffers(tmp_path, monkeypatch):
    from hmiemu.families.bmw_f3x_6wa import render
    # Small synthetic VRAM with two intensity pixels and two RGB555 layers.
    monkeypatch.setattr(render, 'PICTURES', (2, 6))
    vram = tmp_path / 'vram.bin'
    vram.write_bytes(bytes([45, 60]) + b''.join(p.to_bytes(2, 'little') for p in (0xfc00, 0x8001, 0x8001, 0xffff)))
    (tmp_path / 'vram.bin.at').write_text('1')
    cluster = render.Cluster(str(tmp_path / 'lists.bin'), str(vram), 0, str(tmp_path), [])
    assert cluster.load_dump()
    text = bytes([45] * 3 + [60] * 3)
    assert cluster.image(0, 2, 1, 1) == (2, 1, text)
    for addr, expected in [(2, bytes([255, 0, 0]) + text[3:]), (6, text[:3] + bytes([255] * 3)), (2, bytes([255, 0, 0]) + text[3:])]:
        cluster.k += 1
        cluster._note(addr, 2, 2, 0, 0)
        assert cluster.image(0, 2, 1, 1) == (2, 1, expected)
    for size in (2, 3, 6):
        assert render.composite(text, bytes([255]) * size) == text
