"""bmw-jci-basic: the part is assigned to the family and the image builder places its stand-in block table (no firmware needed)."""
import importlib.util, os, struct, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from hmiemu.families import registry   # noqa: E402

spec = importlib.util.spec_from_file_location('jci_image', os.path.join(ROOT, 'hmiemu', 'families', 'bmw_jci_basic', 'image.py'))
image = importlib.util.module_from_spec(spec); spec.loader.exec_module(image)


def test_registry_names_and_units():
    for name in ('KOMBI-JCI_B_01', 'KOMBI-JCI_B_01-KOMBI-F25_LL_B5', 'KOMBI-JCI_B_01-KOMBI-F2X_JP_B5_F'):
        assert registry.match(name)['id'] == 'bmw-jci-basic'
    assert registry.match('KOMBI-JCI_B_011') is None or registry.match('KOMBI-JCI_B_011')['id'] != 'bmw-jci-basic'
    assert registry.match('x', ['00000e4f', '00000e51'])['id'] == 'bmw-jci-basic'


def test_image_has_parts_and_one_valid_block():
    img = image.build({0x40000: b'\x01\x02', 0x100000: b'\x03', 0x14C000: b'\x04'})
    at = lambda a, n=1: bytes(img[a - image.BASE:a - image.BASE + n])
    assert at(0x40000, 2) == b'\x01\x02' and at(0x100000) == b'\x03' and at(0x14C000) == b'\x04'
    assert len(img) == image.END - image.BASE and at(0x50000) == b'\xff'
    t = image.TABLE
    first, end = at(t + 4, 2)
    assert end - first == 1
    block = struct.unpack('>I', at(t + 8, 4))[0]
    assert at(block + 0x10, 2) == b'\x5a\x5a' and at(block + 0x20) == b'\x01'
    assert struct.unpack('>I', at(block + 0x21, 4))[0] not in (0, 0xFFFFFFFF)
