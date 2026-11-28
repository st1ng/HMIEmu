"""mini-f5x-hud: the run takes the addresses of the unit versions that were set up (recipe.adapt_env): the FR coding byte and the MediaLB interrupt routine."""
import json
import os

from hmiemu import setup_cmd
from hmiemu.families.mini_f5x_hud import recipe


def make(tmp_path, v23cb, v23c8):
    d = tmp_path / 'mini-f5x-hud'; d.mkdir()
    (d / 'setup.json').write_text(json.dumps(dict(family='mini-f5x-hud', steps={
        'unit_23c8': dict(unit='23c8', version=v23c8), 'unit_23cb': dict(unit='23cb', version=v23cb), 'jade_flash': {}})))
    return str(d)


def test_versions_of_the_lab_keep_the_default_places(tmp_path):
    fr, jade = recipe.adapt_env(make(tmp_path, '010_003_000', '010_002_000'), recipe.FR_ENV, recipe.JADE_ENV)
    assert fr['HUD_POKE'] == '@915400000,32404=e6' and jade['JADE_MLB_ISR'] == '4ad390'


def test_newer_versions_take_their_own_places(tmp_path):
    """FR 010_006_001: the coding blocks moved up by 0x94 (the third block 0x32402 -> 0x32496, its byte 2 at 0x32498); ARM 010_005_001: the wrapper is at 0x4ADA78"""
    fr, jade = recipe.adapt_env(make(tmp_path, '010_006_001', '010_005_001'), recipe.FR_ENV, recipe.JADE_ENV)
    assert fr['HUD_POKE'] == '@915400000,32498=e6' and jade['JADE_MLB_ISR'] == '4ada78'
    assert recipe.FR_ENV['HUD_POKE'] == '@915400000,32404=e6' and recipe.JADE_ENV['JADE_MLB_ISR'] == '4ad390'      # the module's own settings stay as they were


def test_unknown_versions_keep_the_defaults_and_set_up_warns(tmp_path):
    d = make(tmp_path, '010_099_000', '010_099_000')
    fr, jade = recipe.adapt_env(d, recipe.FR_ENV, recipe.JADE_ENV)
    assert fr == recipe.FR_ENV and jade == recipe.JADE_ENV
    infos = json.load(open(os.path.join(d, 'setup.json')))['steps']
    w = setup_cmd.version_warnings(recipe, infos)
    assert len(w) == 2 and all('WARNING' in x for x in w)


def test_both_known_version_sets_are_accepted_without_a_warning(tmp_path):
    for v in (('010_003_000', '010_002_000'), ('010_006_001', '010_005_001')):
        d = make(tmp_path, *v)
        infos = json.load(open(os.path.join(d, 'setup.json')))['steps']
        assert setup_cmd.version_warnings(recipe, infos) == []
        os.remove(os.path.join(d, 'setup.json')); os.rmdir(d)


def test_without_a_record_nothing_changes(tmp_path):
    d = tmp_path / 'mini-f5x-hud'; d.mkdir()
    assert recipe.adapt_env(str(d), recipe.FR_ENV, recipe.JADE_ENV) == (recipe.FR_ENV, recipe.JADE_ENV)


def test_the_newer_arm_application_is_noted_as_without_hud_guidance(tmp_path):
    d = make(tmp_path, '010_006_001', '010_005_001')
    infos = json.load(open(os.path.join(d, 'setup.json')))['steps']
    n = setup_cmd.version_notes(recipe, infos)
    assert len(n) == 1 and n[0].startswith('NOTE: unit 23c8 version 010_005_001') and 'guidance' in n[0]
    os.remove(os.path.join(d, 'setup.json')); os.rmdir(d)
    d2 = make(tmp_path, '010_003_000', '010_002_000')
    assert setup_cmd.version_notes(recipe, json.load(open(os.path.join(d2, 'setup.json')))['steps']) == []
    assert setup_cmd.version_notes(object(), infos) == []
