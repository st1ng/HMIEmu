"""Family rr-bo (docs/families/rr-bo.md): detection, the coding block search on bytes made here, and the shader branch targets. No firmware needed."""
import os
import struct
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'hmiemu', 'run'))

import pytest  # noqa: E402

from hmiemu.families import registry  # noqa: E402
from hmiemu.families.rr_bo import recipe  # noqa: E402
from hmiemu.setup import steps  # noqa: E402


def test_registry_matches_the_names_and_units():
    for n in ('IC_RR-BO-IC-IC_RR11_LL', 'IC_RR-BO-IC-IC_RR11_LL_T', 'IC_RR-BO'):
        assert registry.match(n)['id'] == 'rr-bo'
    assert registry.match('IC_HIGH-BO-IC-X')['id'] == 'g30-high'
    assert registry.match('nothing', ['000051d6', '000051d7'])['id'] == 'rr-bo'
    assert registry.other_note('IC_RR-BO') == ''


def made_up_image(size=0x100, offs=(0, 0x90, 0x18C, 0x20C, 0x25C, 0x324, 0x3A4, 0x3D4, 0x414, 0x494, 0x534, 0x53B), coded=0x5CC):
    """an image with the shape find_coding looks for: stamp constant, sizes, area offsets, default block, and the link time-out code"""
    d = bytearray(b'\x11' * 0x2000)
    at = 0x400
    d[at:at + 20] = b'\xff' * 7 + b'\x00\x00\x00' + struct.pack('<HH', coded, coded + 0x10) + b'\x00' * 6
    d[at + 20:at + 44] = struct.pack('<12H', *offs)
    # 'movw r0, #10000' (Thumb-2) followed by 'movs r1, #8'
    imm = 10000
    h1 = 0xF240 | ((imm >> 11) & 1) << 10 | (imm >> 12) & 0xF; h2 = ((imm >> 8) & 7) << 12 | 0 << 8 | imm & 0xFF
    d[0x1000:0x1006] = struct.pack('<HHH', h1, h2, 0x2108)
    return bytes(d), at


def test_find_coding_on_a_made_up_image():
    d, at = made_up_image()
    c = recipe.find_coding(d)
    assert c['table'] == recipe.FLASH + at + 20 and c['block'] == c['table'] + 0x2C and c['size'] == 0x5CC
    assert c['link_timeout'] == recipe.FLASH + 0x1000


def test_find_coding_refuses_two_candidates_and_none():
    d, at = made_up_image()
    with pytest.raises(steps.SetupError): recipe.find_coding(b'\x11' * 0x2000)
    two = bytearray(d); two[0x800:0x800 + 44] = d[at:at + 44]
    with pytest.raises(steps.SetupError): recipe.find_coding(bytes(two))


def test_branch_target_counts_from_the_program_start():
    from vivrender import target
    assert target(23, 484) == 507          # a pixel program at 484 branching to 23
    assert target(500, 484) == 500         # already absolute
    assert target(4, 0) == 4               # a vertex program starts at 0
