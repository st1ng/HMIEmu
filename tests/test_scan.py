"""Tests of the scan command and of reading a PSdZ folder.  The folder is made up here: a KIS.data built from rows of the structure
described in hmiemu/psdz.py (invented ids and names, no vendor data) and empty unit files."""
import argparse
import json
import os
import struct

import pytest

from hmiemu import psdz, scan
from hmiemu.families import registry

REAL = '/Volumes/External/PSdZ_4.59.40/psdzdata'


def _i(n):
    return struct.pack('>i', n)


class Db:
    """Builds the bytes of a made-up KIS.data: rows of the three tables between filler."""

    def __init__(self):
        self.out = bytearray(b'\xff' * 64)
        self.n = 0x2d000100
        self.te = {}

    def _id(self):
        self.n += 1
        return self.n

    def _row(self, b):
        self.out += b + b'\xff' * 7

    def unit(self, wert, number, version):
        """A unit version (TECHNISCHEEINHEIT row); returns its id."""
        key = (wert, number, version)
        if key in self.te: return self.te[key]
        i = self._id()
        a, b, c = (int(x) for x in version.split('_'))
        self._row(b'\x01' + _i(i) + b'\x01' + b'SGBMSGBM' + b'\x01' + _i(wert) + b'\x01\x00\x00\x00\x08' + number.encode()
                  + b'\x01' + _i(a) + b'\x01' + _i(b) + b'\x01' + _i(c))
        self.te[key] = i
        return i

    def condition(self, text):
        """A usage condition (EINSATZBEDINGUNG row); returns its id."""
        i = self._id()
        t = text.encode()
        self._row(b'\x01' + _i(i) + b'\x01' + _i(len(t)) + t)
        return i

    def vehicle_type(self, key, ebr, marke='BM'):
        """A vehicle type (FAHRZEUGTYP row): the 4-character type key and its chassis code."""
        t = ('MLAGE=LEB;MARKE=%s;EBR=%s;LENK=LL' % (marke, ebr)).encode()
        self._row(b'\x01' + _i(self._id()) + b'\x01\x00\x00\x00\x04' + key.encode() + b'\x01' + _i(self._id()) + b'\x00' + b'\x01' + _i(len(t)) + t)

    def part(self, name, units, bntn_null=False, cond=None):
        """A logistic part (LOGISTISCHEVERWENDUNG row) and its usage rows (TECHNISCHEVERWENDUNG).  units: [(wert, number, version)].  cond: the id
        of its usage condition; the row then goes on after the name as the real ones do (description, three flags, condition)."""
        lv, bntn, ist, lt = self._id(), self._id(), self._id(), self._id()
        nm = name.encode()
        tail = b''
        if cond is not None:
            tail = (b'\x01\x00\x00\x00\x03BVI' + b'\x01\x00\x00\x00\x01Y' * 3 + b'\x01' + _i(cond)) if cond else b''
            tail = b'\x01\x00\x00\x00\x04Text' + tail
        if bntn_null:
            self._row(b'\x01' + _i(lv) + b'\x00' + b'\x01' + _i(ist) + b'\x01' + _i(lt) + b'\x01\x00\x00\x00' + bytes([len(nm)]) + nm + tail)
        else:
            self._row(b'\x01' + _i(lv) + b'\x01' + _i(bntn) + b'\x01' + _i(ist) + b'\x01' + _i(lt) + b'\x01\x00\x00\x00' + bytes([len(nm)]) + nm + tail)
        for u in units:
            te = self.unit(*u)
            self._row(b'\x01' + _i(self._id()) + b'\x01' + _i(te) + b'\x01' + _i(lv) + b'\x01' + _i(bntn) + b'\x01' + _i(ist))

    def write(self, path):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'wb') as f: f.write(bytes(self.out))


def make_folder(tmp_path, present=('swfl_0000a001.bin.001_002_003', 'swfl_0000a002.bin.001_002_003', 'swfl_0000a001.xml.001_002_003',
                                   'swfl_0000b001.bin.004_005_006')):
    root = tmp_path / 'data' / 'psdzdata'
    db = Db()
    swfl, btld = 8, 6
    # a family part with two names that use the same units, one that adds a bootloader, a MINI part, and a part of no family
    db.part('IC_HIGH-BO-IC-HIGH_A', [(swfl, '0000a001', '001_002_003'), (swfl, '0000a001', '001_002_002'), (swfl, '0000a002', '001_002_003'),
                                     (1, '00001234', '255_255_255')])
    db.part('IC_HIGH-BO-IC-HIGH_B', [(swfl, '0000a001', '001_002_003'), (swfl, '0000a001', '001_002_002'), (swfl, '0000a002', '001_002_003'),
                                     (1, '00001234', '255_255_255')], bntn_null=True)
    db.part('IC_HIGH-BO-IC-HIGH_C', [(swfl, '0000a001', '001_002_003'), (btld, '0000a003', '001_000_001')])
    db.part('KOMBI-MINI_M-KOMBI-V1', [(swfl, '0000b001', '004_005_006'), (swfl, '0000b001', '004_005_005'), (swfl, '0000b001', '004_005_004'),
                                      (swfl, '0000b001', '004_005_003'), (swfl, '0000b001', '004_005_002')])
    db.part('HUD-HX_SLP3D-HUD', [(swfl, '0000c001', '002_000_000')])
    db.write(str(root / 'kiswb' / 'S99' / 'KIS.data'))
    (root / 'swe' / 'swfl').mkdir(parents=True)
    for fn in present: (root / 'swe' / 'swfl' / fn).write_bytes(b'x')
    return tmp_path / 'data', root


def families(ev):
    return {f['id']: f for f in ev['families'] if f['id']}


def test_levels_of_the_folder(tmp_path):
    outer, root = make_folder(tmp_path)
    assert psdz.find_root(str(outer)) == str(root)
    assert psdz.find_root(str(root)) == str(root)
    assert psdz.find_root(str(tmp_path)) == str(root)        # one level above: <folder>/data/psdzdata
    flat = tmp_path / 'flat'
    (flat / 'swe').mkdir(parents=True)
    (flat / 'kiswb').mkdir()
    assert psdz.find_root(str(flat)) == str(flat)


def test_event_of_a_made_up_folder(tmp_path):
    outer, root = make_folder(tmp_path)
    ev = scan.scan(str(outer), str(tmp_path / 'work'))
    assert ev['event'] == 'scan' and ev['psdz'] == str(root)
    fams = families(ev)
    assert set(fams) == {'g30-high', 'mini-f5x-hud'} and 'hud-03' not in fams
    high = fams['g30-high']
    assert high['displays'] == ['cluster', 'hud'] and high['support'] in ('full', 'partial', 'none') and high['note']
    # A and B use the same units: one variant with an alias; C has its own
    assert [v['name'] for v in high['variants']] == ['IC_HIGH-BO-IC-HIGH_A', 'IC_HIGH-BO-IC-HIGH_C']
    a = high['variants'][0]
    assert a['aliases'] == ['IC_HIGH-BO-IC-HIGH_B']
    got = [(u['kind'], u['id'], u['version'], u['present']) for u in a['units']]
    # hardware ids are not units with files; versions newest first
    assert got == [('swfl', '0000a001', '001_002_003', True), ('swfl', '0000a001', '001_002_002', False), ('swfl', '0000a002', '001_002_003', True)]
    assert a['units'][0]['file'] == str(root / 'swe' / 'swfl' / 'swfl_0000a001.bin.001_002_003')
    assert a['units'][1]['file'] is None
    c = high['variants'][1]
    assert [(u['kind'], u['id'], u['present']) for u in c['units']] == [('swfl', '0000a001', True), ('btld', '0000a003', False)]


def test_versions_are_collapsed(tmp_path):
    outer, root = make_folder(tmp_path)
    mini = families(scan.scan(str(outer), None))['mini-f5x-hud']
    units = mini['variants'][0]['units']
    # five versions: the newest two, and `more` on the last one shown
    assert [u['version'] for u in units] == ['004_005_006', '004_005_005']
    assert units[-1]['more'] == 3 and 'more' not in units[0]
    assert units[0]['present'] and not units[1]['present']


def test_older_present_version_is_kept(tmp_path):
    outer, root = make_folder(tmp_path, present=('swfl_0000b001.bin.004_005_002',))
    units = families(scan.scan(str(outer), None))['mini-f5x-hud']['variants'][0]['units']
    assert [u['version'] for u in units] == ['004_005_006', '004_005_005', '004_005_002']
    assert [u['present'] for u in units] == [False, False, True] and units[-1]['more'] == 2


def test_parts_of_no_family(tmp_path):
    outer, root = make_folder(tmp_path)
    ev = scan.scan(str(outer), None)
    other = [f for f in ev['families'] if f['id'] is None]
    assert [f['name'] for f in other] == ['HUD-HX_SLP3D'] and other[0]['support'] == 'none'
    assert other[0]['displays'] == ['hud'] and other[0]['variants'][0]['name'] == 'HUD-HX_SLP3D-HUD'


def test_registry_rules():
    assert registry.match('IC_HIGH-BO_M-IC-X')['id'] == 'g30-high'
    assert registry.match('IC_HIGH-BO_G4_1-IC-X') is None
    assert registry.match('KOMBI-FPK_BO03-KOMBI-X')['id'] == 'bmw-6wb'
    assert registry.match('KOMBI-FPK_BO-KOMBI-X')['id'] == 'bmw-6wb'
    assert registry.match('KOMBI-FPK_BO02-KOMBI-X')['id'] == 'bmw-i8'
    assert registry.match('KOMBI-CT_M_RD1-KOMBI-X')['id'] == 'ct-halo' and registry.match('KOMBI-CT_M_01-KOMBI-X')['id'] == 'bmw-f3x-6wa'
    assert registry.match('IC_MID-JCI-IC-X')['id'] == 'g30-mid' and registry.match('IC_MID-G3_5-IC-X')['id'] == 'mini-digital'
    assert registry.match('IC_B-G4_5-IC-X')['id'] == 'g-basis-g45'
    assert registry.match('HUD-03-HUD-F07_LL')['id'] == 'hud-03' and registry.match('HUD-HX_SLP3D-HUD') is None
    assert registry.match('ODD-NAME', ['00000705', '00000704']) is None          # one unit of the family is not enough (the boot loader is 704)
    assert registry.match('KOMBI-NSI_B_01-KOMBI-US')['id'] == 'bmw-nsi-basic' and registry.match('KOMBI-NSI_B_01-KOMBI-KI_MCV_ASIA')['id'] == 'bmw-nsi-basic'
    assert registry.match('ODD-NAME', ['000023b0', '000023b2'])['id'] == 'bmw-nsi-basic' and registry.match('ODD-NAME', ['000023b2']) is None
    # no name match: two of the family's own units decide
    assert registry.match('ODD-NAME', ['00003313', '00003314'])['id'] == 'g30-high'
    assert registry.match('ODD-NAME', ['00003313']) is None
    for f in registry.FAMILIES:
        assert f['support'] in ('full', 'partial', 'none') and (f['displays'] or f['id'] == 'hud-03') and 'power' in f['ports']


def test_json_output_is_one_line(tmp_path, capsys):
    outer, root = make_folder(tmp_path)
    args = argparse.Namespace(psdz=str(outer), json=True, work=str(tmp_path / 'work'))
    assert scan.main(args) == 0
    out = capsys.readouterr().out.splitlines()
    assert len(out) == 1 and json.loads(out[0])['event'] == 'scan'


def test_table_output(tmp_path, capsys):
    outer, root = make_folder(tmp_path)
    assert scan.main(argparse.Namespace(psdz=str(outer), json=False, work=None)) == 0
    out = capsys.readouterr().out
    assert 'g30-high' in out and 'mini-f5x-hud' in out and 'HUD-HX_SLP3D' in out


def test_errors(tmp_path, capsys):
    for folder in (tmp_path / 'missing', tmp_path):      # not there; there but no PSdZ data
        assert scan.main(argparse.Namespace(psdz=str(folder), json=True, work=None)) == 1
        ev = json.loads(capsys.readouterr().out)
        assert ev['event'] == 'done' and ev['ok'] is False and ev['error']
    (tmp_path / 'p' / 'swe').mkdir(parents=True)          # swe but no database
    assert scan.main(argparse.Namespace(psdz=str(tmp_path / 'p'), json=True, work=None)) == 1
    assert 'KIS' in json.loads(capsys.readouterr().out)['error']
    (tmp_path / 'f.txt').write_text('x')
    assert scan.main(argparse.Namespace(psdz=str(tmp_path / 'f.txt'), json=False, work=None)) == 1
    assert capsys.readouterr().out == ''


def test_cache_is_used_and_follows_the_file(tmp_path, monkeypatch):
    outer, root = make_folder(tmp_path)
    work = str(tmp_path / 'work')
    first = scan.scan(str(outer), work)
    assert os.listdir(os.path.join(work, 'scan'))

    def boom(files, workers=None, **kw): raise AssertionError('database read again')
    monkeypatch.setattr(psdz, 'read_all', boom)
    assert scan.scan(str(outer), work) == first
    # a changed database is read again
    kis = root / 'kiswb' / 'S99' / 'KIS.data'
    kis.write_bytes(kis.read_bytes() + b'\xff' * 16)
    with pytest.raises(AssertionError): scan.scan(str(outer), work)


def test_folder_is_not_written(tmp_path):
    outer, root = make_folder(tmp_path)
    before = sorted((p, p.stat().st_mtime_ns) for p in root.rglob('*'))
    scan.scan(str(outer), str(tmp_path / 'work'))
    assert before == sorted((p, p.stat().st_mtime_ns) for p in root.rglob('*'))


@pytest.mark.skipif(not os.path.isdir(os.path.join(REAL, 'kiswb', 'F056')), reason='no real PSdZ folder')
def test_real_database_of_one_series():
    """The MINI F5x series: the units of docs/families/mini-f5x-hud.md are among the units of the KOMBI-MINI_M parts."""
    parts = psdz.read_kis(os.path.join(REAL, 'kiswb', 'F056', 'KIS.data'))
    mini = [u for n, us in parts.items() if n.startswith('KOMBI-MINI_M-') for u in us]
    swfl = {nr for w, nr, ver in mini if w == 8}
    assert {'000023c8', '000023ca', '000023cb', '000023cc'} <= swfl
    assert {nr for n, us in parts.items() if n.startswith('KOMBI-CT_M_01-') for w, nr, ver in us if w == 8} >= {'0000110c', '0000110f'}


# ---- which cars a part is built into (docs/PSDZ.md, section 7) ---------------------------------------------------------------------------------

TYPES = {'7A01': 'G30', '7A02': 'G30', '7B01': 'G31', '7C01': 'G11', '7D01': 'G12', '9X01': 'F54', '9X02': 'F56'}


def test_condition_chassis():
    cc = psdz.condition_chassis
    universe = set(TYPES.values())
    assert cc('(S610)+(T7A01/T7B01)', TYPES, universe) == {'G30', 'G31'}                  # options do not limit the chassis
    assert cc('(S610/S6WB)', TYPES, universe) is None
    assert cc('((((S610)+-(S7GY/S6WB))))+(T7A01/T7A02/T7C01)', TYPES, universe) == {'G30', 'G11'}
    assert cc('(T7A01)/(T7C01)', TYPES, universe) == {'G30', 'G11'}
    assert cc('(T7A01/T7B01/T7C01)+-(T7B01)', TYPES, universe) == {'G30', 'G11'}          # not: the other chassis
    assert cc('(TYP_ENTW_BEZ=G02/TYP_ENTW_BEZ=F98)+(TYP_LAND=ECE/TYP_LAND=US)', TYPES, universe) == {'G02', 'F98'}
    assert cc('(TYP_ENTW_BEZ=G30/TYP_ENTW_BEZ=G31)+(TYP_ENTW_BEZ=G31/TYP_ENTW_BEZ=G11)', TYPES, universe) == {'G31'}
    brands = {'MI': {'F54', 'F56'}, 'BM': {'G30', 'G31', 'G11'}}
    assert cc('(TYP_ENTW_BEZ=F54/TYP_ENTW_BEZ=G30/TYP_ENTW_BEZ=F56)+(TYP_MARKE=MI)', TYPES, universe, brands) == {'F54', 'F56'}
    assert cc('(TYP_ENTW_BEZ=F54/TYP_ENTW_BEZ=G30)+(TYP_MARKE=MI)', TYPES, universe) == {'F54', 'G30'}   # without a brand table: no limit
    assert cc('FALSE', TYPES, universe) == set()
    assert cc('(T0000)', TYPES, universe) == set()                                        # a key that is not a vehicle type
    assert cc('(S610)+(T7A01)/(S548)', TYPES, universe) is None                           # or with a part that does not limit: all cars
    for bad in ('(T7A01', 'T7A01)', '(T7A01)+', '', '(T7A01)(T7B01)'):
        with pytest.raises(ValueError): cc(bad, TYPES, universe)
    assert psdz.type_keys('(S610)+(T7A01/T7B01/TYP_ENTW_BEZ=G30)') == ['7A01', '7B01']


def make_cars_folder(tmp_path):
    root = tmp_path / 'data' / 'psdzdata'
    db = Db()
    swfl = 8
    for k, e in TYPES.items(): db.vehicle_type(k, e, 'MI' if e[0] == 'F' else 'BM')
    c1 = db.condition('(((S610)+-(S6WB)))+(T7A01/T7A02/T7B01)')
    c2 = db.condition('(((S610)+(S6WB)))+(T7C01/T7B01)')
    c3 = db.condition('((TYP_ENTW_BEZ=G12/TYP_ENTW_BEZ=G30/TYP_ENTW_BEZ=F54)+(TYP_LAND=ECE/TYP_LAND=US)+(TYP_MARKE=BM))')
    c4 = db.condition('(T9X01/T9X02)')
    db.part('IC_HIGH-BO-IC-HIGH_A', [(swfl, '0000a001', '001_002_003')], cond=c1)
    db.part('IC_HIGH-BO-IC-HIGH_A', [(swfl, '0000a001', '001_002_003')], cond=c2)              # the same part in another I level
    db.part('IC_HIGH-BO-IC-HIGH_B', [(swfl, '0000a001', '001_002_003')], bntn_null=True, cond=c3)   # same units: an alias of A
    db.part('IC_HIGH-BO-IC-HIGH_C', [(swfl, '0000a002', '001_002_003')], cond=0)                    # no condition column value (null)
    db.part('KOMBI-MINI_M-KOMBI-V1', [(swfl, '0000b001', '004_005_006')], cond=c4)
    db.part('HUD-HX_SLP3D-HUD', [(swfl, '0000c001', '002_000_000')])                                      # a row that stops after its name
    db.write(str(root / 'kiswb' / 'S99' / 'KIS.data'))
    (root / 'swe' / 'swfl').mkdir(parents=True)
    return tmp_path / 'data', root


def test_cars_of_a_made_up_folder(tmp_path):
    outer, root = make_cars_folder(tmp_path)
    ev = scan.scan(str(outer), str(tmp_path / 'work'))
    fams = families(ev)
    high = fams['g30-high']
    # the variant of A and B (same units) lists the cars of both names and both I levels, sorted by chassis number
    assert high['variants'][0]['name'] == 'IC_HIGH-BO-IC-HIGH_A' and high['variants'][0]['cars'] == ['G11', 'G12', 'G30', 'G31']
    assert 'cars' not in high['variants'][1]                              # C has none
    assert [c['chassis'] for c in high['cars']] == ['G11', 'G12', 'G30', 'G31']
    assert [c['name'] for c in high['cars']] == ['7 Series', '7 Series long wheelbase', '5 Series Sedan', '5 Series Touring']
    assert [c['chassis'] for c in fams['mini-f5x-hud']['cars']] == ['F54', 'F56']
    other = [f for f in ev['families'] if f['id'] is None][0]
    assert other['name'] == 'HUD-HX_SLP3D' and other['cars'] == []
    json.dumps(ev)


def test_unknown_chassis_has_no_name(tmp_path):
    root = tmp_path / 'data' / 'psdzdata'
    db = Db()
    db.vehicle_type('7Z99', 'X99')
    db.part('IC_HIGH-BO-IC-HIGH_A', [(8, '0000a001', '001_002_003')], cond=db.condition('(T7Z99)'))
    db.write(str(root / 'kiswb' / 'S99' / 'KIS.data'))
    (root / 'swe' / 'swfl').mkdir(parents=True)
    cars = families(scan.scan(str(tmp_path / 'data'), None))['g30-high']['cars']
    assert cars == [{'chassis': 'X99', 'name': None}]


def test_cars_in_the_table_and_the_cache(tmp_path, capsys):
    outer, root = make_cars_folder(tmp_path)
    work = str(tmp_path / 'work')
    first = scan.scan(str(outer), work)
    assert scan.scan(str(outer), work) == first                           # from the cache, with the cars
    assert scan.main(argparse.Namespace(psdz=str(outer), json=False, work=work)) == 0
    assert 'cars: G11 G12 G30 G31' in capsys.readouterr().out


@pytest.mark.skipif(not os.path.isdir(os.path.join(REAL, 'kiswb', 'F056')), reason='no real PSdZ folder')
def test_real_cars_of_the_mini_series():
    """MINI F5x series: the cluster of the MINI F5x is built into the MINI chassis codes only."""
    parts, cars = psdz.read_all([('F056', os.path.join(REAL, 'kiswb', 'F056', 'KIS.data'))], cars=True)
    mini = {c for n, cs in cars['F056'].items() if n.startswith('KOMBI-MINI_M-') for c in cs}
    assert {'F54', 'F55', 'F56', 'F57', 'F60'} <= mini and not any(c.startswith('G') for c in mini)


def test_support_level_matches_run_command():
    """'none' means there is no run command yet (run_cmd.NOT_READY says why); every other level has one.  Every family says how it runs and what works."""
    from hmiemu import run_cmd
    ids = {f['id'] for f in registry.FAMILIES}
    assert ids == run_cmd.READY | set(run_cmd.NOT_READY)
    for f in registry.FAMILIES:
        assert (f['support'] == 'none') == (f['id'] in run_cmd.NOT_READY), f['id']
        assert f['how'].strip(), f['id']
        assert f['note'].startswith('Works: ') and ('Missing:' in f['note'] or 'Not tried:' in f['note']), f['id']


def test_setup_warns_about_other_unit_versions():
    from hmiemu import setup_cmd

    class Rec:
        VERIFIED = {'23c8': '010_002_000', '23cb': '010_003_000'}
        VERIFIED_NOTE = 'note'
    infos = {'unit_23c8': dict(unit='23c8', version='010_005_001', source='x'), 'unit_23cb': dict(unit='23cb', version='010_003_000', source='y'),
             'other': None, 'jade_flash': {}}
    w = setup_cmd.version_warnings(Rec, infos)
    assert len(w) == 1 and '23c8' in w[0] and '010_005_001' in w[0] and '010_002_000' in w[0] and 'note' in w[0]
    assert setup_cmd.version_warnings(object(), infos) == []
    from hmiemu.families.mini_f5x_hud import recipe
    assert '010_002_000' in recipe.VERIFIED['23c8'] and '010_005_001' in recipe.VERIFIED['23c8']
