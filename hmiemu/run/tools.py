"""Where the external programs a set-up or a run needs are found. Nothing is built or installed here (docs/INTERFACE.md, rule 3):
a missing program is reported with the environment variable that names it.

  HMIEMU_QEMU    qemu-system-arm built with the boards of boards/qemu (default <work>/tools/qemu/build/qemu-system-arm)
  HMIEMU_PYTHON  a Python with the unicorn, numpy and Pillow packages (default: the private environment <work>/tools/venv that `install` makes;
                 setup, run, probe and bridge run under it, see cli.switch_python)
  HMIEMU_NRV2B   the NRV2B decompressor built from hmiemu/setup/nrv2b.c (optional: a slower built-in decoder is used without it)
  HMIEMU_FREMU   the FR core (default <work>/tools/fr-emulator), HMIEMU_HUDRUN its HudRun classes (default <work>/tools/hudrun)
"""
import os
import subprocess
import sys


class Missing(Exception):
    pass


def qemu(work):
    p = os.environ.get('HMIEMU_QEMU') or os.path.join(work, 'tools', 'qemu', 'build', 'qemu-system-arm')
    if not os.access(p, os.X_OK):
        raise Missing('QEMU with the HMIEmu boards not found at %s (set HMIEMU_QEMU; boards/qemu/build.sh builds it)' % p)
    return p


def python_with(module):
    """a Python interpreter that can import module: HMIEMU_PYTHON, else this one"""
    for exe in filter(None, (os.environ.get('HMIEMU_PYTHON'), sys.executable)):
        try:
            if subprocess.run([exe, '-c', 'import ' + module], capture_output=True, timeout=60).returncode == 0: return exe
        except (OSError, subprocess.TimeoutExpired):
            pass
    raise Missing('no Python with the %s package: install the family\'s requirements first (the app\'s Requirements step, or `install`), which puts it into '
                  'the private environment <work>/tools/venv; or set HMIEMU_PYTHON to a Python that has it' % module)


def this_python_has(*modules):
    missing = []
    for m in modules:
        try: __import__(m)
        except ImportError: missing.append(m)
    return missing
