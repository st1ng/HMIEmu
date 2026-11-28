"""setup, run, probe and bridge run under the private Python environment that `install` makes (unicorn, numpy and Pillow live only there)."""
import os
import sys
import types

import pytest

from hmiemu import cli


def make_args(tmp_path, command='setup'):
    return types.SimpleNamespace(command=command, work=str(tmp_path))


def fake_venv(tmp_path, name='python'):
    d = tmp_path / 'tools' / 'venv' / 'bin'
    d.mkdir(parents=True)
    exe = d / name
    exe.write_text('#!/bin/sh\n')
    return str(exe)


@pytest.fixture
def calls(monkeypatch):
    seen = []
    monkeypatch.setattr(cli.os, 'execve', lambda exe, cmd, env: seen.append((exe, cmd, env)))
    monkeypatch.delenv('HMIEMU_SAME_PYTHON', raising=False)
    monkeypatch.delenv('HMIEMU_PYTHON', raising=False)
    monkeypatch.delenv('PYTHONPATH', raising=False)
    return seen


@pytest.mark.skipif(os.name == 'nt', reason='the switch is an exec on POSIX')
def test_runs_again_under_the_private_environment(tmp_path, calls):
    exe = fake_venv(tmp_path)
    assert cli.switch_python(make_args(tmp_path), ['setup', 'g30-high', '--psdz', '/x', '--json']) is None     # exec returned (the fake): the caller goes on
    (e, cmd, env), = calls
    assert e == exe and cmd == [exe, '-m', 'hmiemu', 'setup', 'g30-high', '--psdz', '/x', '--json']
    assert env['HMIEMU_SAME_PYTHON'] == '1'
    assert os.path.isfile(os.path.join(env['PYTHONPATH'].split(os.pathsep)[0], 'hmiemu', '__init__.py'))      # the package is found from the new Python


@pytest.mark.skipif(os.name == 'nt', reason='the switch is an exec on POSIX')
@pytest.mark.parametrize('command', ['setup', 'run', 'probe', 'bridge'])
def test_these_commands_switch(tmp_path, calls, command):
    fake_venv(tmp_path)
    cli.switch_python(make_args(tmp_path, command), [command, 'x'])
    assert len(calls) == 1


@pytest.mark.parametrize('command', ['scan', 'doctor', 'install', 'controls'])
def test_the_others_stay(tmp_path, calls, command):
    fake_venv(tmp_path)
    assert cli.switch_python(make_args(tmp_path, command), [command, 'x']) is None and calls == []


def test_no_environment_no_switch(tmp_path, calls):
    assert cli.switch_python(make_args(tmp_path), ['setup', 'g30-high']) is None and calls == []


def test_no_second_switch(tmp_path, calls, monkeypatch):
    fake_venv(tmp_path)
    monkeypatch.setenv('HMIEMU_SAME_PYTHON', '1')
    assert cli.switch_python(make_args(tmp_path), ['setup', 'g30-high']) is None and calls == []


def test_already_in_the_environment(tmp_path, calls, monkeypatch):
    fake_venv(tmp_path)
    monkeypatch.setattr(cli.sys, 'prefix', str(tmp_path / 'tools' / 'venv'))
    assert cli.switch_python(make_args(tmp_path), ['setup', 'g30-high']) is None and calls == []


@pytest.mark.skipif(os.name == 'nt', reason='the switch is an exec on POSIX')
def test_hmiemu_python_wins(tmp_path, calls, monkeypatch):
    fake_venv(tmp_path)
    other = tmp_path / 'mypython'
    other.write_text('#!/bin/sh\n')
    monkeypatch.setenv('HMIEMU_PYTHON', str(other))
    cli.switch_python(make_args(tmp_path), ['run', 'g30-high'])
    assert calls[0][0] == str(other)


def test_exec_failure_carries_on_here(tmp_path, monkeypatch):
    fake_venv(tmp_path)
    monkeypatch.delenv('HMIEMU_SAME_PYTHON', raising=False)
    monkeypatch.delenv('HMIEMU_PYTHON', raising=False)

    def boom(exe, cmd, env): raise OSError('no such interpreter')
    monkeypatch.setattr(cli.os, 'execve', boom)
    monkeypatch.setattr(cli.subprocess, 'call', lambda *a, **k: (_ for _ in ()).throw(OSError('no such interpreter')))
    assert cli.switch_python(make_args(tmp_path), ['setup', 'g30-high']) is None


def test_python_with_message_says_what_to_do(monkeypatch):
    from hmiemu.run import tools
    monkeypatch.delenv('HMIEMU_PYTHON', raising=False)
    with pytest.raises(tools.Missing) as e: tools.python_with('no_such_module_xyz')
    assert 'install' in str(e.value) and 'HMIEMU_PYTHON' in str(e.value)
