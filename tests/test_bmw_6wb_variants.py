"""bmw-6wb has two unit sets (F2x / F3x and F10 / F25, docs/families/bmw-6wb.md section 12): the choice, the settings of each and the set-up steps (fake unit files)."""
import argparse
import os

import pytest

from hmiemu.families import registry
from hmiemu.families.bmw_6wb import recipe
from hmiemu.setup import steps


def test_variant_choice():
    assert recipe.variant_id('KOMBI-FPK_BO-KOMBI-BENZIN') == 'f10'
    assert recipe.variant_id('KOMBI-FPK_BO-KOMBI-XNF_HUD') == 'f10'
    assert recipe.variant_id('KOMBI-FPK_BO03-KOMBI-HUD') == 'f3x'
    assert recipe.variant_id(None) == 'f3x' and recipe.variant_id('f10') == 'f10'
    with pytest.raises(steps.SetupError): recipe.variant_id('KOMBI-FPK_BO02-KOMBI-IK_FPK')


def test_registry_has_both_sets():
    f = registry.by_id('bmw-6wb')
    assert {'000016e5', '000016e6', '000016e7', '000016e8', '000016e9'} <= set(f['units'])
    assert registry.match('KOMBI-FPK_BO-KOMBI-BENZIN')['id'] == 'bmw-6wb'
    assert registry.match('KOMBI-FPK_BO02-KOMBI-IK_FPK')['id'] == 'bmw-i8'      # the i8 cluster is its own family (not a 6WB variant)


def test_settings_follow_the_set_up_variant(tmp_path):
    f3 = recipe.for_work(str(tmp_path))                              # nothing written: F2x / F3x
    assert f3.VARIANT == 'f3x' and f3.FR_IMAGE == 'fr_flat.bin' and f3.MIPS_FILES[0].startswith('3e5b.bin@')
    (tmp_path / 'variant.txt').write_text('f10\n')
    f10 = recipe.for_work(str(tmp_path))
    assert f10.VARIANT == 'f10' and f10.FR_IMAGE != f3.FR_IMAGE
    assert [x.split('@')[0] for x in f10.MIPS_FILES] == ['16e6.bin', '16e7.bin', '16e8.bin']
    assert set(f10.OUTPUTS) == {f10.FR_IMAGE, '16e6.bin', '16e7.bin', '16e8.bin', 'mips/syms_f10.json'}
    o = f10.MIPS_OPTS
    assert len(o[o.index('--fake-cause') + 1].split(',')) == 4 and o[o.index('--syms') + 1] == 'mips/syms_f10.json'
    assert o[o.index('--mep') + 1] != f3.MIPS_OPTS[f3.MIPS_OPTS.index('--mep') + 1]
    assert f10.FR_ENV['HUD_HASH_HALF'] != f3.FR_ENV['HUD_HASH_HALF'] and f3.FR_ENV['HUD_HASH_HALF'] == 'AFE54'
    (tmp_path / 'variant.txt').write_text('nonsense')
    assert recipe.for_work(str(tmp_path)).VARIANT == 'f3x'


def fake_psdz(root, units):
    d = root / 'psdzdata' / 'swe' / 'swfl'; d.mkdir(parents=True)
    for u in units:
        (d / ('swfl_%08x.bin.007_000_001' % int(u, 16))).write_bytes(b'x')
        (d / ('swfl_%08x.xml.007_000_001' % int(u, 16))).write_bytes(b'x')


def ctx(tmp_path, variant, psdz):
    return argparse.Namespace(dir=str(tmp_path / 'w'), psdz=str(psdz), variant=variant)


def test_setup_steps_per_set(tmp_path):
    fake_psdz(tmp_path / 'p', recipe.F10_UNITS + recipe.UNITS)
    a = recipe.setup_steps(ctx(tmp_path, 'KOMBI-FPK_BO-KOMBI-BENZIN', tmp_path / 'p'))
    ids = [s['id'] for s in a]
    assert ids[:5] == ['unit_16e5', 'unit_16e6', 'unit_16e7', 'unit_16e8', 'unit_16e9'] and 'fr_flat_f10' in ids and 'syms_f10' in ids and ids[-1] == 'variant'
    b = recipe.setup_steps(ctx(tmp_path, None, tmp_path / 'p'))
    assert [s['id'] for s in b][:5] == ['unit_3e5a', 'unit_3e5b', 'unit_3e5c', 'unit_3e5d', 'unit_3e5e'] and 'fr_flat' in [s['id'] for s in b]


def test_only_f10_units_chooses_f10(tmp_path):
    fake_psdz(tmp_path / 'p', recipe.F10_UNITS)
    assert recipe.variant_id(None, str(tmp_path / 'p')) == 'f10'


def test_missing_unit_is_named(tmp_path):
    fake_psdz(tmp_path / 'p', recipe.F10_UNITS[:3])
    with pytest.raises(steps.SetupError) as e: recipe.setup_steps(ctx(tmp_path, 'f10', tmp_path / 'p'))
    assert '16e8' in str(e.value) or '000016e8' in str(e.value)


# ---- the third set: KOMBI-L6BO (docs/families/bmw-6wb.md section 13) ----
def test_l6_choice_and_registry(tmp_path):
    assert recipe.variant_id('KOMBI-L6BO-KOMBI-IK_HIGH_LL_B') == 'l6' and recipe.variant_id('KOMBI-L6BO') == 'l6' and recipe.variant_id('l6') == 'l6'
    assert registry.match('KOMBI-L6BO-KOMBI-IK_HIGH_LL_D')['id'] == 'bmw-6wb'
    assert {'000003c1', '000003c2', '000003c3', '000003c4', '00000413'} <= set(registry.by_id('bmw-6wb')['units'])
    fake_psdz(tmp_path / 'p', recipe.L6_UNITS)
    assert recipe.variant_id(None, str(tmp_path / 'p')) == 'l6'


def test_l6_settings(tmp_path):
    (tmp_path / 'variant.txt').write_text('l6\n')
    l6 = recipe.for_work(str(tmp_path)); f3 = recipe.settings('f3x')
    assert [x.split('@')[0] for x in l6.MIPS_FILES] == ['03c2.bin', '03c4.bin', '03c3.bin'] and l6.MIPS_FILES[2].endswith('@BFD80000')
    assert l6.FR_IMAGE == 'fr_flat_l6.bin' and l6.FR_ARGS == ['40000', '32', '50000'] and f3.FR_ARGS[1] == '67'
    o = l6.MIPS_OPTS
    assert '--intc-m' in o and '--exits' in o and 'ret' not in o[:1] and o[o.index('--syms') + 1] == 'mips/syms_l6.json'
    assert any(o[i] == '--ret' and o[i + 1].startswith('800011C8=2D48') for i in range(len(o) - 1))        # the chip id of this unit
    assert l6.MIPS_IPC_FROM.isdigit() and f3.MIPS_IPC_FROM == 'select'                                 # the link starts at a block count, not at the first use of the select line
    assert '--call-at' not in o and 'FF1FF898=4000000' in o and l6.FR_ENV['HUD_SPI'] == f3.FR_ENV['HUD_SPI']
    assert l6.FR_ENV.get('HUD_PIN_EXACT') == '1' and 'HUD_PIN_EXACT' not in f3.FR_ENV
    assert 'HUD_FRT' not in l6.FR_ENV and l6.FR_ENV['HUD_POKE'].startswith('2D450=2,2D451=78')


def test_l6_set_up_pins_the_version_of_03c3(tmp_path):
    d = tmp_path / 'p' / 'psdzdata' / 'swe' / 'swfl'; d.mkdir(parents=True)
    for u in recipe.L6_UNITS:
        for v in (['004_021_002', '006_041_000', '011_041_000'] if u == '03c3' else ['006_040_000']):
            (d / ('swfl_%08x.bin.%s' % (int(u, 16), v))).write_bytes(b'x'); (d / ('swfl_%08x.xml.%s' % (int(u, 16), v))).write_bytes(b'x')
    st = recipe.setup_steps(ctx(tmp_path, 'KOMBI-L6BO-KOMBI-IK_HIGH_LL_B', tmp_path / 'p' / 'psdzdata'))
    ids = [s['id'] for s in st]
    assert ids[:5] == ['unit_03c1', 'unit_03c2', 'unit_03c3', 'unit_03c4', 'unit_0413'] and 'fr_flat_l6' in ids and 'syms_l6' in ids and ids[-1] == 'variant'
    assert '006_041_000' in [s for s in st if s['id'] == 'unit_03c3'][0]['text']


# ---- the fourth set: KOMBI-RRBO01 (docs/families/bmw-6wb.md section 14) ----
def test_rr_choice_and_registry(tmp_path):
    assert recipe.variant_id('KOMBI-RRBO01-KOMBI-IK_RR_LL_HUD') == 'rr' and recipe.variant_id('KOMBI-RRBO01') == 'rr' and recipe.variant_id('rr') == 'rr'
    assert recipe.variant_id('KOMBI-RRBO01-KOMBI-IK_RR6_LL_HUD') == 'rr'
    assert registry.match('KOMBI-RRBO01-KOMBI-IK_RR5_LL_HUD')['id'] == 'bmw-6wb'
    assert {'0000071a', '0000071b', '0000071c', '0000071d', '00000719'} <= set(registry.by_id('bmw-6wb')['units'])
    fake_psdz(tmp_path / 'p', recipe.RR_UNITS)
    assert recipe.variant_id(None, str(tmp_path / 'p')) == 'rr'


def test_rr_settings(tmp_path):
    (tmp_path / 'variant.txt').write_text('rr\n')
    rr = recipe.for_work(str(tmp_path)); l6 = recipe.settings('l6')
    assert [x.split('@')[0] for x in rr.MIPS_FILES] == ['071d.bin', '071b.bin', '0719.bin'] and rr.MIPS_FILES[0].endswith('@BF000000') and rr.MIPS_FILES[2].endswith('@BFD80000')
    assert rr.FR_IMAGE == 'fr_flat_rr.bin' and rr.FR_ARGS == l6.FR_ARGS
    o = rr.MIPS_OPTS
    assert o[o.index('--syms') + 1] == 'mips/syms_rr.json' and o[o.index('--mep') + 1] != l6.MIPS_OPTS[l6.MIPS_OPTS.index('--mep') + 1]
    assert any(o[i] == '--ret' and o[i + 1].startswith('800011C8=2D48') for i in range(len(o) - 1)) and '--intc-m' in o and 'FF1FF898=4000000' in o
    assert [o[i + 1] for i in range(len(o) - 1) if o[i] == '--ret'][1:] == ['8005F4E8=0', '80060038=0']          # the integrity check and the memory test of this build
    assert rr.FR_ENV['HUD_POKE'].startswith('2CD5C=2,2CD5D=78') and rr.FR_ENV['HUD_SPI'] == l6.FR_ENV['HUD_SPI'] and rr.FR_ENV['HUD_PIN_EXACT'] == '1'
    assert rr.FR_IPC_STEP < l6.FR_IPC_STEP == 6250          # the function processor answers later in graphics blocks (section 14: a request raised before the select line)


def test_rr_set_up_steps(tmp_path):
    fake_psdz(tmp_path / 'p', recipe.RR_UNITS)
    st = recipe.setup_steps(ctx(tmp_path, 'KOMBI-RRBO01-KOMBI-IK_RR_LL_HUD', tmp_path / 'p' / 'psdzdata'))
    ids = [s['id'] for s in st]
    assert ids[:5] == ['unit_071c', 'unit_071d', 'unit_0719', 'unit_071b', 'unit_071a'] and 'fr_flat_rr' in ids and 'syms_rr' in ids and ids[-1] == 'variant'
