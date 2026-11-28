"""Family bmw-i8 (KOMBI-FPK_BO02): registry entry, flash image layout. No firmware needed."""
from hmiemu.families import registry
from hmiemu.setup import emerald_flash


def test_registry_matches_part_and_not_neighbours():
    f = registry.match('KOMBI-FPK_BO02-KOMBI-IK_FPK')
    assert f and f['id'] == 'bmw-i8' and f['support'] == 'none'
    assert registry.match('KOMBI-FPK_BO03-KOMBI-X')['id'] == 'bmw-6wb'
    assert registry.match('KOMBI-FPK_BO-KOMBI-X')['id'] == 'bmw-6wb'      # the F10 / F25 variant of the 6WB family (set up from its own units)
    assert registry.match('X', ['00002375', '00002376'])['id'] == 'bmw-i8'


def test_flash_image_layout():
    img = emerald_flash.build([(b'\x01\x02', 0xE0000010), (b'\x03', 0xE0000020)], 0xE0000000)
    assert len(img) == 0x21 and img[0x10:0x12] == b'\x01\x02' and img[0x20] == 3 and img[0] == 0xFF and img[0x12] == 0xFF


def test_link_frame_format():
    """the stand-in function processor's frames: 64 bytes, byte 0 = payload length, filler FF, last byte = inverted 8-bit sum of the first 63"""
    import importlib.util, os, sys
    p = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'hmiemu', 'run', 'emerald_link.py')
    src = open(p).read().replace('\nmain()\n', '\n')       # the file runs main() when imported as a script
    ns = {}; exec(compile(src, p, 'exec'), ns)
    f = ns['frame'](bytes([1, 1, 0x81, 1]))
    assert len(f) == 64 and f[0] == 4 and f[5] == 0xFF
    assert f[63] == (~sum(f[:63])) & 0xFF
    assert ns['frame']()[0] == 0 and sum(ns['frame']()) & 0xFF == 0xFF
