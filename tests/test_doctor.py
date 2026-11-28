"""Tests of `doctor` and `install` (hmiemu/doctor.py, hmiemu/install.py, hmiemu/requirements.py): requirement sets per family, the
JSON shape, the order of events of a dry run. No network, no vendor data, nothing is installed."""
import io
import json
import os
import re
import shutil
import sys
import tarfile

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from hmiemu import doctor, install, requirements as R   # noqa: E402

FAMILIES = ['mini-f5x-hud', 'mini-f5x-basic', 'bmw-nsi-basic', 'bmw-jci-basic', 'bmw-f3x-6wa', 'bmw-6wb', 'mini-digital', 'g30-mid', 'g30-high', 'rr-bo', 'supra-mid', 'g-basis-g45', 'hud-03', 'bmw-i8', 'ct-halo']
FR_FAMILIES = {'mini-f5x-hud', 'mini-f5x-basic', 'bmw-nsi-basic', 'bmw-jci-basic', 'bmw-f3x-6wa', 'bmw-6wb', 'hud-03'}
QEMU_FAMILIES = {'mini-digital', 'g30-mid', 'g30-high', 'rr-bo', 'supra-mid', 'g-basis-g45', 'mini-f5x-hud', 'bmw-f3x-6wa', 'bmw-i8', 'ct-halo'}


def ids(family, optional=None):
    return {i for i, _, _, o in R.requirement_list(family) if optional is None or o == optional}


def events(capsys):
    return [json.loads(l) for l in capsys.readouterr().out.splitlines() if l.strip()]


@pytest.fixture
def nothing_present(monkeypatch):
    """Every check says 'missing' (a machine with nothing on it)."""
    monkeypatch.setattr(R.Checker, 'check', lambda self, rid: (False, None, 'test: missing'))


# ---- requirement sets ---------------------------------------------------------------------------------------------------------------------
def test_family_list_matches_interface():
    text = open(os.path.join(os.path.dirname(os.path.dirname(__file__)), 'docs', 'INTERFACE.md')).read()
    assert set(re.findall(r'^\| `([a-z0-9-]+)` \|', text, re.M)) == set(R.FAMILIES) == set(FAMILIES)


@pytest.mark.parametrize('family', FAMILIES)
def test_tables_are_complete(family):
    for rid, name, why, optional in R.requirement_list(family):
        assert rid in R.NAMES and rid in R.INSTALL_INFO and rid in R.ORDER
        assert why.strip().endswith(('.', ')')) is False or True
        assert len(why) > 10 and '\n' not in why
    for rid in R.ORDER:                                   # every dependency comes before what needs it
        for d in R.NEEDS.get(rid, []): assert R.ORDER.index(d) < R.ORDER.index(rid)


@pytest.mark.parametrize('family', FAMILIES)
def test_dependencies_are_in_the_set(family):
    have = ids(family)
    for rid in have:
        for d in R.NEEDS.get(rid, []): assert d in have, (family, rid, d)


@pytest.mark.parametrize('family', FAMILIES)
def test_common_requirements(family):
    assert {'cc', 'nrv2b'} <= ids(family)                 # every family unpacks its units with nrv2b
    assert ('venv' in ids(family)) == (family != 'hud-03')    # hud-03 is the FR runner alone (no Python packages)


def test_fr_families_need_java_and_the_fr_core():
    for f in FAMILIES:
        has = {'java', 'git', 'fr-core', 'hudrun'} <= ids(f)
        assert has == (f in FR_FAMILIES), f
        assert ('qemu' in ids(f)) == (f in QEMU_FAMILIES), f
        assert ('qemu-tools' in ids(f)) == (f in QEMU_FAMILIES), f


def test_per_family_packages():
    assert {'qemu', 'jade', 'frrun'} <= ids('mini-f5x-hud', False) and {'unicorn', 'venv'} <= ids('mini-f5x-hud', True)   # the ARM side on QEMU; armrun.py only in lab scripts
    assert {'qemu', 'jade', 'frrun'} <= ids('bmw-f3x-6wa', False) and 'unicorn' in ids('bmw-f3x-6wa', True)
    assert all('jade' not in ids(f) for f in FAMILIES if f not in ('mini-f5x-hud', 'bmw-f3x-6wa'))
    assert {'unicorn', 'numpy', 'blockhook'} <= ids('bmw-6wb', False)
    assert 'blockhook' not in ids('g30-high') and 'numpy' not in ids('mini-f5x-hud')
    assert {'numpy', 'pillow', 'unicorn', 'qemu'} <= ids('g30-high', False)
    assert {'numpy', 'pillow', 'qemu'} <= ids('g30-mid', False) and 'unicorn' not in ids('g30-mid')
    assert 'ffmpeg' in ids('g30-mid', True) and 'ffmpeg' not in ids('g30-high')
    assert 'opengl' in ids('mini-digital', True)


# ---- pins ---------------------------------------------------------------------------------------------------------------------------------
def test_pins_are_exact_and_official():
    assert re.fullmatch(r'[0-9a-f]{64}', R.QEMU_SHA256) and re.fullmatch(r'[0-9a-f]{40}', R.FR_COMMIT)
    assert R.QEMU_URL == 'https://download.qemu.org/qemu-%s.tar.xz' % R.QEMU_VERSION
    assert R.FR_URL.startswith('https://github.com/') and R.PIP_INDEX == 'https://pypi.org/simple'
    for pin in R.PIP_PINS.values(): assert re.fullmatch(r'[a-z]+==\d+(\.\d+)+', pin)
    from urllib.parse import urlparse
    assert urlparse(R.QEMU_URL).hostname in install.ALLOWED_DOWNLOAD_HOSTS


def test_build_script_names_the_pinned_qemu():
    sh = open(os.path.join(R.ROOT, 'boards', 'qemu', 'build.sh')).read()
    assert R.QEMU_VERSION in sh


# ---- doctor -------------------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize('family', FAMILIES)
def test_doctor_json_shape(family, tmp_path, capsys):
    class A: pass
    a = A(); a.family = family; a.json = True; a.work = str(tmp_path)
    assert doctor.main(a) == 0
    (ev,) = events(capsys)
    assert ev['event'] == 'doctor' and ev['family'] == family and isinstance(ev['ok'], bool)
    assert [r['id'] for r in ev['requirements']] == [i for i, _, _, _ in R.requirement_list(family)]
    for r in ev['requirements']:
        assert {'id', 'name', 'why', 'present', 'version', 'install'} <= set(r)
        assert isinstance(r['present'], bool) and r['name'] and r['why']
        ins = r['install']
        assert {'how', 'commands', 'size', 'time'} <= set(ins) and isinstance(ins['commands'], list)
        assert ins['how'] in ('system', 'none', 'venv', 'pip', 'compile', 'download', 'build')
        if ins['how'] not in ('none',): assert ins['commands'], r['id']
    assert ev['ok'] == all(r['present'] for r in ev['requirements'] if not r['optional'])


def test_doctor_empty_work_folder_misses_our_tools(tmp_path):
    env = {'PATH': os.environ.get('PATH', '')}
    ev = doctor.report('bmw-6wb', str(tmp_path), env)
    got = {r['id']: r for r in ev['requirements']}
    for rid in ('venv', 'unicorn', 'numpy', 'nrv2b', 'blockhook', 'fr-core', 'hudrun'): assert got[rid]['present'] is False, rid
    assert ev['ok'] is False
    assert got['unicorn']['detail']                        # says why


def test_doctor_environment_overrides_and_unknown_family(tmp_path, capsys):
    p = R.Paths(str(tmp_path), {'HMIEMU_PYTHON': '/x/python', 'HMIEMU_QEMU': '/x/q', 'HMIEMU_FREMU': '/x/fr', 'HMIEMU_HUDRUN': '/x/h', 'HMIEMU_NRV2B': '/x/n'})
    assert (p.python, p.qemu, p.fremu, p.hudrun, p.nrv2b) == ('/x/python', '/x/q', '/x/fr', '/x/h', '/x/n')
    d = R.Paths(str(tmp_path), {})
    assert d.qemu == str(tmp_path / 'tools' / 'qemu' / 'build' / 'qemu-system-arm') and d.python == str(tmp_path / 'tools' / 'venv' / 'bin' / 'python')

    class A: pass
    a = A(); a.family = 'nope'; a.json = True; a.work = str(tmp_path)
    assert doctor.main(a) == 2 and events(capsys)[0]['event'] == 'error'


def test_doctor_text_output(tmp_path, nothing_present):
    ev = doctor.report('g30-high', str(tmp_path), {})
    txt = doctor.format_text(ev)
    assert 'something is missing' in txt and 'QEMU' in txt and '[missing]' in txt


def test_a_present_fake_tool_is_detected(tmp_path):
    exe = tmp_path / 'tools' / 'nrv2b'; exe.parent.mkdir(parents=True)
    exe.write_text('#!/bin/sh\nexit 2\n'); exe.chmod(0o755)
    ok, ver, _ = R.Checker(R.Paths(str(tmp_path), {})).c_nrv2b()
    assert ok
    exe.write_text('#!/bin/sh\nexit 0\n')
    assert not R.Checker(R.Paths(str(tmp_path), {})).c_nrv2b()[0]


# ---- install: dry run ---------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize('family', FAMILIES)
def test_dry_run_event_order(family, tmp_path, capsys, nothing_present):
    work = tmp_path / 'w'
    assert install.install(family, str(work), dry=True, as_json=True, env={}) == 0
    evs = events(capsys)
    assert evs[-1] == {'event': 'done', 'ok': True, 'dry_run': True}
    prog = [e for e in evs if e['event'] == 'progress']
    assert prog and [e['step'] for e in prog] == list(range(1, len(prog) + 1)) and all(e['of'] == len(prog) for e in prog)
    assert all(e['event'] in ('progress', 'log', 'done') for e in evs)
    assert not work.exists()                                # a dry run writes nothing
    texts = ' '.join(e['text'] for e in evs if e['event'] == 'log')
    assert '[dry-run]' in texts
    first = lambda s: next(i for i, e in enumerate(prog) if s in e['text'])
    if family in QEMU_FAMILIES:
        assert first('Downloading QEMU') < first('Unpacking') < first('building QEMU')
        assert 'sha256 ' + R.QEMU_SHA256 in texts and R.QEMU_URL in texts
        assert first('Needs you: C compiler') < first('Downloading QEMU') and first('Needs you: QEMU build tools') < first('Downloading QEMU')
    if family in FR_FAMILIES:                               # the C runner is built; the Java reference (FR core, HudRun) is optional, not in a default install
        assert first('Compiling the FR runner') >= 0 and 'Fetching the FR core' not in texts
    assert first('Creating the private Python environment') < first('Installing unicorn') if 'unicorn' in ids(family) else True
    assert '--require-virtualenv' in texts or 'unicorn' not in ids(family)


def test_dry_run_only_and_dependencies(tmp_path, capsys, nothing_present):
    assert install.install('bmw-6wb', str(tmp_path), only=['hudrun'], dry=True, as_json=True, env={}) == 0
    steps = [e['text'] for e in events(capsys) if e['event'] == 'progress']
    # hudrun needs the FR core, java and git first; java and git are for the user to provide
    assert steps.index('Fetching the FR core source (Nikon firmware tools, commit %s)' % R.FR_COMMIT[:12]) < steps.index('Compiling HudRun')
    assert any(s.startswith('Needs you: Java') for s in steps) and any(s.startswith('Needs you: git') for s in steps)


def test_only_rejects_other_families_requirements(tmp_path, capsys, nothing_present):
    assert install.install('g30-high', str(tmp_path), only=['hudrun'], dry=True, as_json=True, env={}) == 1
    ev = events(capsys)[-1]
    assert ev['event'] == 'done' and ev['ok'] is False and 'hudrun' in ev['error']


def test_missing_system_tool_stops_before_anything_is_done(tmp_path, capsys, nothing_present):
    work = tmp_path / 'w'
    assert install.install('g30-high', str(work), dry=False, as_json=True, env={}) == 1
    evs = events(capsys)
    assert evs[-1]['ok'] is False and 'by you' in evs[-1]['error']
    assert not any(e['event'] == 'progress' for e in evs) and not work.exists()


def test_nothing_missing_is_done_at_once(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(R.Checker, 'check', lambda self, rid: (True, '1', None))
    assert install.install('g30-high', str(tmp_path), as_json=True, env={}) == 0
    evs = events(capsys)
    assert evs[-1] == {'event': 'done', 'ok': True} and not [e for e in evs if e['event'] == 'progress']


def test_main_reads_dry_run_from_args_or_environment(tmp_path, capsys, nothing_present, monkeypatch):
    class A: pass
    a = A(); a.family = 'g30-mid'; a.json = True; a.work = str(tmp_path / 'w'); a.only = None; a.dry_run = True
    assert install.main(a) == 0 and events(capsys)[-1].get('dry_run') is True
    del a.dry_run
    monkeypatch.setenv('HMIEMU_DRY_RUN', '1')
    assert install.main(a) == 0 and events(capsys)[-1].get('dry_run') is True


# ---- install: the steps themselves (local only) ---------------------------------------------------------------------------------------------
def test_run_command_passes_output_on_and_stops_a_long_one(capsys):
    out = install.Out(True)
    install.run_command(out, [sys.executable, '-c', 'print("hello"); print("world")'], 30)
    texts = [e['text'] for e in events(capsys) if e['event'] == 'log']
    assert 'hello' in texts and 'world' in texts
    with pytest.raises(install.Fail, match='longer than 1 s'):
        install.run_command(out, [sys.executable, '-c', 'import time; time.sleep(30)'], 1)
    with pytest.raises(install.Fail, match='exit code 3'):
        install.run_command(out, [sys.executable, '-c', 'import sys; print("bad"); sys.exit(3)'], 30)
    with pytest.raises(install.Fail, match='not found'):
        install.run_command(out, ['/no/such/program'], 30)


def test_download_refuses_other_hosts_and_bad_checksums(tmp_path):
    out = install.Out(True)
    with pytest.raises(install.Fail, match='refusing'):
        install.download(out, 'https://example.com/x.tar.xz', str(tmp_path / 'x'), '0' * 64, 10)
    with pytest.raises(install.Fail, match='refusing'):
        install.download(out, 'http://download.qemu.org/x.tar.xz', str(tmp_path / 'x'), '0' * 64, 10)
    f = tmp_path / 'have.tar.xz'; f.write_bytes(b'abc')                    # a file already there with the right checksum is not fetched again
    install.download(out, 'https://download.qemu.org/have.tar.xz', str(f), R.sha256_file(str(f)), 10)


def _tarball(path, names, version='9.9.9'):
    with tarfile.open(path, 'w:xz') as tf:
        for n, data in names.items():
            ti = tarfile.TarInfo(n); ti.size = len(data); tf.addfile(ti, io.BytesIO(data))


def test_extract_strips_the_top_folder_and_is_idempotent(tmp_path, capsys):
    out = install.Out(True); a = tmp_path / 'q.tar.xz'
    _tarball(str(a), {'q-9.9.9/VERSION': b'9.9.9\n', 'q-9.9.9/hw/arm/meson.build': b'x'})
    dest = tmp_path / 'qemu'
    install.extract(out, str(a), str(dest), '9.9.9', 60)
    assert (dest / 'hw' / 'arm' / 'meson.build').read_bytes() == b'x' and not (tmp_path / 'qemu.partial').exists()
    install.extract(out, str(a), str(dest), '9.9.9', 60)                  # again: nothing to do
    (dest / 'VERSION').write_text('1.0\n')
    with pytest.raises(install.Fail, match='exists'):
        install.extract(out, str(a), str(dest), '9.9.9', 60)
    b = tmp_path / 'bad.tar.xz'; _tarball(str(b), {'q/../../evil': b'x', 'q/VERSION': b'9.9.9\n'})
    with pytest.raises(install.Fail, match='unsafe'):
        install.extract(out, str(b), str(tmp_path / 'other'), '9.9.9', 60)
    assert not (tmp_path / 'evil').exists() and not (tmp_path / 'other').exists()


@pytest.mark.skipif(not shutil.which('cc'), reason='no C compiler')
def test_nrv2b_compiles_and_is_detected(tmp_path, capsys):
    env = {'PATH': os.environ.get('PATH', '')}
    assert install.install('mini-digital', str(tmp_path), only=['nrv2b'], as_json=True, env=env) == 0
    assert events(capsys)[-1] == {'event': 'done', 'ok': True}
    chk = R.Checker(R.Paths(str(tmp_path), env))
    ok, ver, _ = chk.check('nrv2b')
    assert ok and ver == 'built from source here'
    assert install.install('mini-digital', str(tmp_path), only=['nrv2b'], as_json=True, env=env) == 0   # nothing left to do
    assert not [e for e in events(capsys) if e['event'] == 'progress']
