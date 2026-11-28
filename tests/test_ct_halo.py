"""Family ct-halo: part names, the unit sets and the flash map the set-up writes (no firmware: the files are made up here)."""
import json
import os

import pytest

from hmiemu.families import registry
from hmiemu.families.ct_halo import recipe


@pytest.mark.parametrize('name', ['KOMBI-CT_M_RD1', 'KOMBI-CT_M_RD1-KOMBI-F24_LL_B_U_H', 'KOMBI-CT_B_RD1-KOMBI-X', 'IC_BASIS-CT-IC-X'])
def test_part_names_belong_to_the_family(name):
    assert registry.match(name)['id'] == 'ct-halo'


def test_other_parts_do_not():
    assert registry.match('KOMBI-CT_M_01-KOMBI-X')['id'] == 'bmw-f3x-6wa'
    assert registry.match('IC_B-G4_5-IC-X')['id'] == 'g-basis-g45'
    assert registry.other_note('KOMBI-CT_M_RD1') == ''


def test_unit_sets_by_variant():
    assert recipe.unit_set(None) == 'KOMBI-CT_M_RD1'
    assert recipe.unit_set('KOMBI-CT_M_RD1-KOMBI-F24_LL_B_U') == 'KOMBI-CT_M_RD1'
    assert recipe.unit_set('KOMBI-CT_M_RD1-KOMBI-F24_LL_B_U_H') == 'KOMBI-CT_M_RD1_H'
    assert recipe.unit_set('KOMBI-CT_B_RD1-KOMBI-X') == 'KOMBI-CT_B_RD1'
    assert recipe.unit_set('IC_BASIS-CT-IC-X') == 'IC_BASIS-CT'
    for s in recipe.UNIT_SETS.values():                    # every unit id is a registered unit of the family
        ids = [s['m4'], s['a5'], s['sound']] + list(s['assets'])
        assert all('0000' + i in registry.by_id('ct-halo')['units'] for i in ids)


def test_flash_environment_puts_the_a5_view_first(tmp_path):
    d = str(tmp_path)
    json.dump(dict(set='x', a5_offset=recipe.A5_OFFSET, flash=[dict(role='m4', unit='aaaa', addr=0x1880C000, file='aaaa/1880C000.bin'),
                                                               dict(role='a5', unit='bbbb', addr=0x190C0000, file='bbbb/190C0000.bin')]), open(os.path.join(d, 'flash.json'), 'w'))
    env = recipe.flash_env(d).split()
    assert env[0].startswith('5880C000:') and env[1].startswith('590C0000:') and env[1].endswith('bbbb/190C0000.bin')


def test_vector_table_found_by_shape(tmp_path):
    import struct
    d = str(tmp_path); os.makedirs(os.path.join(d, 'u1'))
    data = bytearray(0x1000); struct.pack_into('<II', data, 0x200, 0x3EF19800, 0x18FE0001)
    open(os.path.join(d, 'u1', 'a.bin'), 'wb').write(data)
    json.dump(dict(flash=[dict(role='m4', unit='u1', addr=0x1880C000, file='u1/a.bin'), dict(role='m4', unit='u1', addr=0x18FE0000, file='u1/b.bin')]), open(os.path.join(d, 'flash.json'), 'w'))
    assert recipe.m4_vector_table(d) == (0x1880C200, 0x18FE0000)


def test_blank_eeprom_is_all_ones_and_kept(tmp_path):
    d = str(tmp_path)
    assert recipe.blank_eeprom(d)['size'] == recipe.EEPROM_SIZE
    data = open(os.path.join(d, 'eeprom.bin'), 'rb').read()
    assert set(data) == {0xFF}
    open(os.path.join(d, 'eeprom.bin'), 'wb').write(b'\x01' * recipe.EEPROM_SIZE)   # what the firmware stored survives
    recipe.blank_eeprom(d)
    assert open(os.path.join(d, 'eeprom.bin'), 'rb').read(1) == b'\x01'
