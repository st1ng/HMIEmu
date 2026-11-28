"""bmw-f3x-6wa variants: registry matching and set-up of both unit sets from generated (made-up) units."""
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


@pytest.mark.parametrize('vid', ['ct-m-01', 'ct-m-02'])
def test_setup_builds_images(tmp_path, vid):
    psdz = tmp_path / 'psdz'; swfl = psdz / 'swe' / 'swfl'; swfl.mkdir(parents=True)
    v = recipe.VARIANTS[vid]
    _unit(str(swfl), v['fr_app'], '001_000_001', 0x40000, bytes([1]) * 0x100)
    _unit(str(swfl), v['fr_cfg'], '001_000_001', 0x140000, bytes([2]) * 0x40)
    _unit(str(swfl), v['fr_cc'], '001_000_001', 0x144000, bytes([3]) * 0x40)
    _unit(str(swfl), v['arm'], '001_000_001', 0x10040000, bytes([4]) * 0x80)
    _unit(str(swfl), v['gfx'], '001_000_001', 0x10240000, bytes([5]) * 0x80)

    class C: pass
    c = C(); c.dir = str(tmp_path / 'w'); c.psdz = str(psdz); c.variant = vid
    os.makedirs(c.dir)
    steps.Runner(_Ev(), c.dir, recipe.setup_steps(c)).run()
    img = open(os.path.join(c.dir, vid, 'fr_flat.bin'), 'rb').read()
    assert len(img) == recipe.FR_SIZE
    assert img[0] == 1 and img[0x100] == 0xFF and img[0x100000] == 2 and img[0x104000] == 3
    assert open(os.path.join(c.dir, vid, 'arm.bin'), 'rb').read() == bytes([4]) * 0x80
    assert open(os.path.join(c.dir, vid, 'gfx.bin'), 'rb').read() == bytes([5]) * 0x80


def test_setup_reports_missing_unit(tmp_path):
    (tmp_path / 'swe' / 'swfl').mkdir(parents=True)

    class C: pass
    c = C(); c.dir = str(tmp_path / 'w'); c.psdz = str(tmp_path); c.variant = 'ct-m-02'
    with pytest.raises(steps.SetupError): recipe.setup_steps(c)
