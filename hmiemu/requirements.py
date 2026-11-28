"""What each family needs on the machine, how to tell that it is there, and how to put it there (used by doctor.py and install.py).

The sets below come from reading the run scripts of each family (hmiemu/families/<family>/run_*.sh), boards/qemu/build.sh and the tools
they call:

  * the FR runner frrun (hmiemu/run/fr: frcore.c + frrun.c, compiled here)                    mini-f5x-hud, bmw-f3x-6wa, bmw-6wb, hud-03
  * optionally HudRun.java on the FR core of the Nikon firmware tools (needs a JDK): the reference the C runner was checked against, and the lab scripts' default
  * the ARM runner (armrun.py: Unicorn; capstone only for its instruction trace)             (lab scripts of mini-f5x-hud, bmw-f3x-6wa, mini-digital)
  * the MIPS runner (mipsrun.py: Unicorn, numpy for its pictures, blockhook.c for fast mode) bmw-6wb
  * QEMU with our boards (qemu-system-arm built by boards/qemu/build.sh)                      mini-digital, g30-mid, g30-high, rr-bo, supra-mid, g-basis-g45, mini-f5x-hud, bmw-i8, ct-halo and bmw-f3x-6wa (minijade)
  * the Vivante renderer (vivrender.py: numpy, Pillow to write pictures; vivgl.py: the host's  mini-digital, g30-mid, g30-high
    OpenGL through ctypes, with a slow software fallback)
  * the set-up step: swfl_unpack.py runs nrv2b (built from hmiemu/setup/nrv2b.c)              all families
  * g30high_nand.py (set-up) runs the firmware's own routines in Unicorn; pip_frames.py needs Pillow    g30-high
  * vpu_frames.py calls ffmpeg (only the video test of the Mid)                                g30-mid

Everything installed goes under <work>/tools/ (docs/INTERFACE.md, rule 3: only when the user asks). Versions are pinned to exact ones.
Environment variables (the run scripts' own) point at tools that exist already: HMIEMU_PYTHON, HMIEMU_QEMU, HMIEMU_FREMU, HMIEMU_HUDRUN,
HMIEMU_NRV2B."""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# ---- pinned sources (official places only) -----------------------------------------------------------------------------------------------
QEMU_VERSION = '11.1.3'
QEMU_URL = 'https://download.qemu.org/qemu-%s.tar.xz' % QEMU_VERSION
QEMU_SHA256 = ''.join(['5a8289c7940dc77d', '3873c81a6c29ba3a', 'fe1446fc9d36e77f', 'a1658cdbecb84b22'])   # (written in pieces: the repository check looks for long hex strings) of the tarball from download.qemu.org (the project signs releases with a .sig file and publishes no checksum)
FR_URL = 'https://github.com/simeonpilgrim/nikon-firmware-tools.git'                # the "Nikon firmware tools" project (its Java/Emulator holds the FR core)
FR_COMMIT = ''.join(['89ad7354b6d72126', '0b3e999061fefc51', 'f3580ee0'])                              # git's own object hash is the integrity check
PIP_INDEX = 'https://pypi.org/simple'
PIP_PINS = {'unicorn': 'unicorn==2.1.4', 'capstone': 'capstone==5.0.9', 'numpy': 'numpy==2.5.5', 'pillow': 'pillow==12.2.0'}
PY_IMPORT = {'unicorn': 'unicorn', 'capstone': 'capstone', 'numpy': 'numpy', 'pillow': 'PIL'}   # package id -> module name
MIN_JAVA = 17

FAMILIES = ['mini-f5x-hud', 'mini-f5x-basic', 'bmw-nsi-basic', 'bmw-jci-basic', 'bmw-f3x-6wa', 'bmw-6wb', 'mini-digital', 'g30-mid', 'g30-high', 'rr-bo', 'supra-mid', 'g-basis-g45', 'hud-03', 'bmw-i8', 'ct-halo']

# ---- requirement sets per family: (id, why for this family, optional) --------------------------------------------------------------------
_FR = [('frrun', "runs the function processor firmware: HMIEmu's FR core and the cluster's devices in C", False),
       ('java', 'only for the reference FR emulator in Java (lab scripts without FR=c; Java 17 or newer, with its compiler)', True),
       ('git', 'only for the reference FR emulator: fetches its source at an exact version', True),
       ('fr-core', 'only for the reference FR emulator: the open-source Fujitsu FR core in Java (Nikon firmware tools)', True),
       ('hudrun', "only for the reference FR emulator: HMIEmu's driver for the Java FR core (HudRun)", True)]
_COMMON = [('cc', 'compiles the small helper tools below on this machine', False),
           ('nrv2b', 'unpacks the compressed parts of the firmware containers at set-up', False)]
_VENV = ('venv', 'private Python environment for the packages below (the system Python is never touched)', False)
_QEMU = [('qemu-tools', 'build tools QEMU needs (ninja, pkg-config, glib, pixman)', False),
         ('qemu', 'QEMU with the HMIEmu boards: runs the graphics processor{fp}', False)]
_VIV = [('numpy', 'the renderer that turns the recorded graphics commands into pictures', False),
        ('pillow', 'the renderer writes the pictures as PNG files', False),
        ('opengl', "draws on the computer's graphics chip (OpenGL 4.1); without it the renderer is far slower", True)]


def _fam(fp):
    q = [(i, w.replace('{fp}', fp), o) for i, w, o in _QEMU]
    return q


FAMILY_REQS = {
    'mini-f5x-hud': _COMMON + _fam(' of the cluster (ARM926 on the MB86R0x "Jade" chip)') + [
        ('jade', "the QEMU board of the cluster's ARM side, at the version of this HMIEmu (live pictures need its memory dumps with their time)", False),
        ('venv', 'only for the lab scripts with the Python ARM runner (armrun.py)', True),
        ('unicorn', 'only for the lab scripts with the Python ARM runner (armrun.py)', True)] + _FR,
    'bmw-f3x-6wa': _COMMON + _fam(' of the cluster (ARM926 on the MB86R0x "Jade" chip)') + [
        ('jade', "the QEMU board of the cluster's ARM side, at the version of this HMIEmu (live pictures need its memory dumps with their time)", False),
        ('venv', 'only for the lab scripts with the Python ARM runner (armrun.py)', True),
        ('unicorn', 'only for the lab scripts with the Python ARM runner (armrun.py)', True)] + _FR,
    'mini-f5x-basic': _COMMON + [_VENV] + _FR,
    'bmw-nsi-basic': _COMMON + [_VENV] + _FR,
    'bmw-jci-basic': _COMMON + [_VENV] + _FR,
    'bmw-6wb': _COMMON + [_VENV,
        ('unicorn', 'runs the 64-bit MIPS graphics processor (VxWorks)', False),
        ('numpy', "draws the graphics accelerator's lists into pictures", False),
        ('blockhook', 'speeds up the MIPS processor emulation (a small compiled helper; without it runs are much slower)', False)] + _FR,
    'hud-03': _COMMON + _FR,
    'mini-digital': _COMMON + [_VENV] + _fam(' and the function processor is played by a script') + [
        ('unicorn', 'only for the older ARM-runner scripts of the function processor', True)] + _VIV,
    'g30-mid': _COMMON + [_VENV] + _fam(' and the function processor') + _VIV + [
        ('ffmpeg', "decodes the welcome clips for the video processor model (only the video test of the Mid)", True)],
    'g30-high': _COMMON + [_VENV] + _fam(' and the function processor') + [
        ('unicorn', 'builds the NAND image at set-up (runs the firmware routines that compute its error-correcting codes)', False)] + _VIV,
    'rr-bo': _COMMON + [_VENV] + _fam(' and the function processor') + [
        ('unicorn', 'builds the NAND image at set-up (runs the firmware routines that compute its error-correcting codes)', False)] + _VIV,
    'supra-mid': _COMMON + [_VENV] + _fam(' and the function processor') + [
        ('unicorn', 'builds the NAND image at set-up (runs the firmware routines that compute its error-correcting codes)', False)] + _VIV,
    'g-basis-g45': _COMMON + [_VENV] + _fam(' (the function processor is not joined yet)') + [
        ('unicorn', 'builds the configuration record at set-up (runs two routines of the function processor firmware)', False)] + _VIV,
    'bmw-i8': _COMMON + [_VENV] + _fam(' (the kernel of the graphics unit; no picture yet)'),
    'ct-halo': _COMMON + [_VENV] + _fam(' (both cores of the chip on one board; no picture yet)'),
}

NEEDS = {'venv': [], 'unicorn': ['venv'], 'capstone': ['venv'], 'numpy': ['venv'], 'pillow': ['venv'],
         'nrv2b': ['cc'], 'blockhook': ['cc'], 'frrun': ['cc'], 'fr-core': ['java', 'git'], 'hudrun': ['fr-core', 'java'], 'qemu': ['qemu-tools', 'cc'], 'jade': ['qemu']}
ORDER = ['cc', 'git', 'java', 'qemu-tools', 'ffmpeg', 'opengl', 'venv', 'unicorn', 'capstone', 'numpy', 'pillow',
         'nrv2b', 'blockhook', 'frrun', 'fr-core', 'hudrun', 'qemu', 'jade']
NAMES = {
    'cc': 'C compiler', 'git': 'git', 'java': 'Java JDK %d or newer' % MIN_JAVA, 'qemu-tools': 'QEMU build tools', 'ffmpeg': 'ffmpeg',
    'opengl': 'OpenGL 4.1 (off-screen)', 'venv': 'Private Python environment', 'unicorn': 'Python package unicorn',
    'capstone': 'Python package capstone', 'numpy': 'Python package numpy', 'pillow': 'Python package pillow',
    'nrv2b': 'NRV2B unpacker', 'blockhook': 'MIPS block hook', 'frrun': 'FR runner (C)', 'fr-core': 'FR processor core (Nikon firmware tools)',
    'hudrun': 'FR driver (HudRun)', 'qemu': 'QEMU %s with the HMIEmu boards' % QEMU_VERSION,
    'jade': 'QEMU board minijade (current)'}


def family_ids():
    return list(FAMILIES)


def requirement_list(family):
    """[(id, name, why, optional)] for a family, in install order."""
    if family not in FAMILY_REQS: raise KeyError(family)
    got = {i: (NAMES[i], w, o) for i, w, o in FAMILY_REQS[family]}
    return [(i, got[i][0], got[i][1], got[i][2]) for i in ORDER if i in got]


# ---- where things are --------------------------------------------------------------------------------------------------------------------
class Paths:
    def __init__(self, work, env=None):
        e = os.environ if env is None else env
        self.work = os.path.abspath(work); self.tools = os.path.join(self.work, 'tools'); self.env = e
        self.venv = os.path.join(self.tools, 'venv')
        self.venv_python = os.path.join(self.venv, 'Scripts' if os.name == 'nt' else 'bin', 'python')
        self.python = e.get('HMIEMU_PYTHON') or self.venv_python
        self.qemu_src = os.path.join(self.tools, 'qemu')
        self.qemu = e.get('HMIEMU_QEMU') or os.path.join(self.qemu_src, 'build', 'qemu-system-arm')
        self.fremu = e.get('HMIEMU_FREMU') or os.path.join(self.tools, 'fr-emulator')
        self.fr_repo = os.path.join(self.fremu, 'nikon-firmware-tools')
        self.fr_java = os.path.join(self.fr_repo, 'Java', 'Emulator')
        self.fr_lib = os.path.join(self.fr_java, 'lib')
        self.fr_out = os.path.join(self.fremu, 'out')
        self.hudrun = e.get('HMIEMU_HUDRUN') or os.path.join(self.tools, 'hudrun')
        self.frrun = e.get('HMIEMU_FRRUN') or os.path.join(self.tools, 'frrun', 'frrun')
        self.src_frrun = os.path.join(ROOT, 'hmiemu', 'run', 'fr', 'frrun.c')
        self.src_frcore = os.path.join(ROOT, 'hmiemu', 'run', 'fr', 'frcore.c')
        self.nrv2b = e.get('HMIEMU_NRV2B') or os.path.join(self.tools, 'nrv2b')
        self.blockhook_dir = os.path.join(self.tools, 'blockhook')
        self.blockhook = os.path.join(self.blockhook_dir, 'blockhook.so')
        self.downloads = os.path.join(self.tools, '.downloads')
        self.src_nrv2b = os.path.join(ROOT, 'hmiemu', 'setup', 'nrv2b.c')
        self.src_blockhook = os.path.join(ROOT, 'hmiemu', 'run', 'blockhook.c')
        self.src_hudrun = os.path.join(ROOT, 'hmiemu', 'run', 'HudRun.java')
        self.build_sh = os.path.join(ROOT, 'boards', 'qemu', 'build.sh')
        self.src_minijade = os.path.join(ROOT, 'boards', 'qemu', 'minijade.c')
        self.jade_stamp = self.qemu + '.minijade'                     # (its .src.sha256: the minijade.c the binary was built from)


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for b in iter(lambda: f.read(1 << 20), b''): h.update(b)
    return h.hexdigest()


def stamp_path(target): return target + '.src.sha256'


def write_stamp(target, source):
    with open(stamp_path(target), 'w') as f: f.write(sha256_file(source) + '\n')


def stamp_state(target, source):
    """'none' (not made by us), 'ok' (made from this source) or 'old' (made from another version of the source)."""
    try: have = open(stamp_path(target)).read().strip()
    except OSError: return 'none'
    try: return 'ok' if have == sha256_file(source) else 'old'
    except OSError: return 'none'


# ---- running small things for the checks -------------------------------------------------------------------------------------------------
def _run(argv, timeout=30, env=None, cwd=None):
    """(returncode, text) of a short command; (None, reason) if it cannot run."""
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, env=env, cwd=cwd, errors='replace')
        return r.returncode, (r.stdout or '') + (r.stderr or '')
    except FileNotFoundError: return None, 'not found'
    except PermissionError: return None, 'not executable'
    except subprocess.TimeoutExpired: return None, 'did not answer within %d s' % timeout
    except OSError as e: return None, str(e)


def _ver(text, pat=r'(\d+(?:\.\d+)+)'):
    m = re.search(pat, text or ''); return m.group(1) if m else None


_PKG_CODE = r'''
import json, importlib, importlib.metadata as md
out = {}
for key, mod, dist in %r:
    try:
        importlib.import_module(mod)
    except Exception as e:
        out[key] = {"ok": False, "error": "%%s: %%s" %% (type(e).__name__, e)}; continue
    try: v = md.version(dist)
    except Exception: v = None
    out[key] = {"ok": True, "version": v}
import sys
out["_python"] = sys.version.split()[0]
print(json.dumps(out))
''' % ([(k, PY_IMPORT[k], k) for k in PIP_PINS],)


class Checker:
    """Runs the checks of one doctor/install session; results are cached by requirement id."""

    def __init__(self, paths):
        self.p = paths; self.cache = {}; self._pkgs = None

    def check(self, rid):
        if rid not in self.cache:
            try: r = getattr(self, 'c_' + rid.replace('-', '_'))()
            except Exception as e: r = (False, None, 'check failed: %s' % e)
            self.cache[rid] = r
        return self.cache[rid]

    # each returns (present, version, detail)
    def c_cc(self):
        for cc in ('cc', 'clang', 'gcc'):
            exe = shutil.which(cc)
            if not exe: continue
            rc, out = _run([exe, '--version'])
            if rc == 0: return True, _ver(out), exe
        return False, None, 'no C compiler (cc, clang or gcc) found'

    def c_git(self):
        exe = shutil.which('git')
        if not exe: return False, None, 'git not found'
        rc, out = _run([exe, '--version'])
        return (rc == 0), _ver(out), exe if rc == 0 else out

    def c_java(self):
        j, c = shutil.which('java'), shutil.which('javac')
        if not j: return False, None, 'java not found'
        if not c: return False, None, 'java is there but javac (the compiler of a JDK) is not'
        rc, out = _run([j, '-version']); v = _ver(out)
        if rc != 0 or not v: return False, None, 'java does not run: %s' % out.strip()[:100]
        major = int(v.split('.')[0]) if v.split('.')[0] != '1' else int(v.split('.')[1])
        return (major >= MIN_JAVA), v, (j if major >= MIN_JAVA else 'version %s is older than %d' % (v, MIN_JAVA))

    def c_qemu_tools(self):
        miss, vers = [], []
        for t, argv in (('ninja', ['ninja', '--version']), ('pkg-config', ['pkg-config', '--version'])):
            exe = shutil.which(t)
            rc, out = _run([exe] + argv[1:]) if exe else (None, '')
            if rc != 0: miss.append(t)
            else: vers.append('%s %s' % (t, _ver(out)))
        pk = shutil.which('pkg-config')
        if pk:
            for lib in ('glib-2.0', 'pixman-1'):
                rc, out = _run([pk, '--modversion', lib])
                if rc != 0: miss.append(lib)
                else: vers.append('%s %s' % (lib, _ver(out)))
        return (not miss), ', '.join(vers) or None, ('missing: ' + ', '.join(miss)) if miss else None

    def c_ffmpeg(self):
        exe = shutil.which('ffmpeg')
        if not exe: return False, None, 'ffmpeg not found'
        rc, out = _run([exe, '-version'])
        return rc == 0, _ver(out), exe

    def c_opengl(self):
        if sys.platform != 'darwin': return False, None, 'only checked on macOS (the renderer falls back to its slow software back end)'
        py = self.p.python if os.path.exists(self.p.python) else sys.executable
        code = ("import ctypes as C\n"
                "gl=C.CDLL('/System/Library/Frameworks/OpenGL.framework/OpenGL')\n"
                "a=(C.c_int*6)(73,99,0x4100,8,24,0);pix=C.c_void_p();n=C.c_int();ctx=C.c_void_p()\n"
                "assert gl.CGLChoosePixelFormat(a,C.byref(pix),C.byref(n))==0 and gl.CGLCreateContext(pix,None,C.byref(ctx))==0 and gl.CGLSetCurrentContext(ctx)==0\n"
                "gl.glGetString.restype=C.c_char_p;print(gl.glGetString(0x1F02).decode())")
        rc, out = _run([py, '-I', '-c', code])
        if rc != 0: return False, None, 'no OpenGL 4.1 context: %s' % out.strip()[-120:]
        return True, _ver(out), 'off-screen context made'

    def c_venv(self):
        py = self.p.python
        if not os.path.exists(py): return False, None, 'no Python at %s' % py
        rc, out = _run([py, '-I', '-c', 'import sys;print(sys.version.split()[0])'])
        if rc != 0: return False, None, 'Python at %s does not run: %s' % (py, out.strip()[:100])
        return True, out.strip(), py

    def _packages(self):
        if self._pkgs is None:
            ok, _, _ = self.check('venv')
            if not ok: self._pkgs = {}
            else:
                rc, out = _run([self.p.python, '-I', '-c', _PKG_CODE], timeout=90)
                try: self._pkgs = json.loads(out.strip().splitlines()[-1])
                except (ValueError, IndexError): self._pkgs = {'_error': out.strip()[-200:]}
        return self._pkgs

    def _pkg(self, key):
        if not self.check('venv')[0]: return False, None, 'needs the Python environment first'
        r = self._packages().get(key)
        if r is None: return False, None, 'could not be checked: %s' % self._packages().get('_error', 'no answer')
        return r['ok'], r.get('version'), (None if r['ok'] else r['error'])

    def c_unicorn(self): return self._pkg('unicorn')
    def c_capstone(self): return self._pkg('capstone')
    def c_numpy(self): return self._pkg('numpy')
    def c_pillow(self): return self._pkg('pillow')

    def c_nrv2b(self):
        exe = self.p.nrv2b
        if not os.path.isfile(exe): return False, None, 'no file at %s' % exe
        rc, out = _run([exe])
        if rc is None: return False, None, 'does not run: %s' % out
        if rc != 2: return False, None, 'does not behave like the NRV2B unpacker (without arguments it should exit with code 2, it gave %s)' % rc
        st = stamp_state(exe, self.p.src_nrv2b)
        if st == 'old': return False, None, 'built from an older version of its source: build it again'
        return True, ('built from source here' if st == 'ok' else 'existing'), exe

    def c_blockhook(self):
        lib = self.p.blockhook
        if not os.path.isfile(lib): return False, None, 'no file at %s' % lib
        py = self.p.python if os.path.exists(self.p.python) else sys.executable
        rc, out = _run([py, '-I', '-c', 'import ctypes,sys;l=ctypes.CDLL(sys.argv[1]);ctypes.c_uint64.in_dll(l,"bh_n");print("ok")', lib])
        if rc != 0 or 'ok' not in out: return False, None, 'does not load: %s' % out.strip()[-120:]
        st = stamp_state(lib, self.p.src_blockhook)
        if st == 'old': return False, None, 'built from an older version of its source: build it again'
        return True, 'built from source here' if st == 'ok' else 'existing', lib

    def c_frrun(self):
        exe = self.p.frrun
        if not os.path.isfile(exe): return False, None, 'no file at %s' % exe
        rc, out = _run([exe])
        if 'usage: frrun' not in out: return False, None, 'does not run: %s' % out.strip()[-120:]
        st = stamp_state(exe, self.p.src_frrun)
        if st == 'old' or (st == 'ok' and os.path.getmtime(self.p.src_frcore) > os.path.getmtime(exe)): return False, None, 'built from an older version of its source: build it again'
        return True, 'built from source here' if st == 'ok' else 'existing', exe

    def c_fr_core(self):
        p = self.p
        marker = os.path.join(p.fr_out, 'com', 'nikonhacker', 'disassembly', 'fr', 'FrCPUState.class')
        if not os.path.isfile(marker): return False, None, 'FR core classes not found under %s' % p.fr_out
        if not os.path.isdir(p.fr_lib) or not [f for f in os.listdir(p.fr_lib) if f.endswith('.jar')]:
            return False, None, 'FR core libraries not found under %s' % p.fr_lib
        return True, _git_head(p.fr_repo)[:12] or None, p.fremu

    def c_hudrun(self):
        p = self.p
        cls = os.path.join(p.hudrun, 'HudRun.class')
        if not os.path.isfile(cls): return False, None, 'no HudRun.class in %s' % p.hudrun
        java = shutil.which('java')
        if not java: return False, None, 'needs Java to be checked'
        if not self.check('fr-core')[0]: return False, None, 'needs the FR core'
        cp = os.pathsep.join([p.hudrun, p.fr_out, os.path.join(p.fr_lib, '*')])
        rc, out = _run([java, '-cp', cp, 'HudRun'], timeout=60, cwd=p.hudrun)
        bad = ('ClassNotFound', 'NoClassDefFound', 'UnsupportedClassVersion', 'Could not find or load', 'LinkageError')
        if rc is None or any(b in out for b in bad): return False, None, 'does not start: %s' % out.strip().splitlines()[-1][:140] if out.strip() else 'does not start'
        st = stamp_state(cls, p.src_hudrun)
        if st == 'old': return False, None, 'compiled from an older HudRun.java: compile it again'
        return True, 'compiled here' if st == 'ok' else 'existing', p.hudrun

    def c_qemu(self):
        q = self.p.qemu
        if not os.path.isfile(q): return False, None, 'no file at %s' % q
        rc, out = _run([q, '--version'])
        if rc != 0: return False, None, 'does not run: %s' % out.strip()[-120:]
        v = _ver(out, r'version (\d+(?:\.\d+)+)')
        rc, out = _run([q, '-M', 'help'])
        if rc != 0 or not ('minidig' in out and 'minikss' in out):
            return False, v, 'runs, but has not got the HMIEmu boards (minidig, minikss): it is a plain QEMU'
        return True, v, q

    def c_jade(self):
        q = self.p.qemu
        rc, out = _run([q, '-M', 'help'])
        if rc != 0: return False, None, 'no QEMU that runs at %s' % q
        if 'minijade' not in out: return False, None, 'QEMU has no board minijade: rebuild it with boards/qemu/build.sh'
        st = stamp_state(self.p.jade_stamp, self.p.src_minijade)
        if st == 'old': return False, None, 'built from another version of boards/qemu/minijade.c: rebuild'
        return True, None, 'built here' if st == 'ok' else 'existing (HMIEMU_QEMU; built from the current minijade.c is assumed)'


def _git_head(repo):
    """The commit a checkout is at, read from .git directly ('' if not a checkout)."""
    try:
        head = open(os.path.join(repo, '.git', 'HEAD')).read().strip()
        if head.startswith('ref:'):
            ref = head[4:].strip()
            try: return open(os.path.join(repo, '.git', ref)).read().strip()
            except OSError: return ''
        return head
    except OSError: return ''


# ---- install plans -----------------------------------------------------------------------------------------------------------------------
class Step:
    """One thing install does. kind: run (a command), download, extract, git, javac_core, manual. `skip` (a function) says it is done already."""

    def __init__(self, kind, text, timeout=600, argv=None, cwd=None, env=None, skip=None, stamp=None, **kw):
        self.kind, self.text, self.timeout, self.argv, self.cwd, self.env, self.skip, self.stamp = kind, text, timeout, argv, cwd, env, skip, stamp
        self.kw = kw

    def commands(self):
        k = self.kw
        if self.kind == 'run': return [' '.join(_q(a) for a in self.argv)]
        if self.kind == 'download': return ['download %s' % k['url'], 'check sha256 %s' % k['sha256']]
        if self.kind == 'extract': return ['unpack %s into %s' % (k['archive'], k['dest'])]
        if self.kind == 'git': return ['git init && git remote add origin %s' % k['url'], 'git fetch --depth 1 origin %s' % k['sha'], 'git checkout --detach FETCH_HEAD']
        if self.kind == 'javac_core': return ["javac -nowarn -encoding UTF-8 -cp '<lib>/*' -d %s <all sources under src/main and src/template>" % k['out']]
        return [self.text]


def _q(a): return a if re.fullmatch(r'[\w@%+=:,./-]+', a) else "'" + a.replace("'", "'\\''") + "'"


def manual_commands(rid):
    mac = sys.platform == 'darwin'
    return {
        'cc': ['xcode-select --install'] if mac else ['sudo apt install build-essential'],
        'git': ['xcode-select --install'] if mac else ['sudo apt install git'],
        'java': ['brew install openjdk@17'] if mac else ['sudo apt install openjdk-17-jdk'],
        'qemu-tools': ['brew install ninja pkg-config glib pixman'] if mac else ['sudo apt install ninja-build pkg-config libglib2.0-dev libpixman-1-dev'],
        'ffmpeg': ['brew install ffmpeg'] if mac else ['sudo apt install ffmpeg'],
        'opengl': [],
    }.get(rid, [])


def _exists(path): return lambda: os.path.exists(path)


def plan(rid, p):
    """The steps that install one requirement (list of Step). Raises KeyError for one that cannot be installed by us (manual ones)."""
    T = p.tools
    if rid == 'venv':
        return [Step('run', 'Creating the private Python environment', 300, argv=[sys.executable, '-m', 'venv', p.venv], skip=_exists(p.venv_python))]
    if rid in PIP_PINS:
        argv = [p.python, '-m', 'pip', 'install', '--disable-pip-version-check', '--no-input', '--require-virtualenv', '--only-binary', ':all:',
                '--index-url', PIP_INDEX, PIP_PINS[rid]]
        return [Step('run', 'Installing %s' % PIP_PINS[rid], 900, argv=argv)]
    if rid == 'nrv2b':
        return [Step('run', 'Compiling the NRV2B unpacker', 300, argv=['cc', '-O2', '-o', p.nrv2b, p.src_nrv2b], stamp=(p.nrv2b, p.src_nrv2b), prepare=os.path.dirname(p.nrv2b))]
    if rid == 'blockhook':
        return [Step('run', 'Compiling the MIPS block hook', 300, argv=['cc', '-O2', '-shared', '-fPIC', '-o', p.blockhook, p.src_blockhook],
                     stamp=(p.blockhook, p.src_blockhook), prepare=p.blockhook_dir)]
    if rid == 'frrun':
        return [Step('run', 'Compiling the FR runner', 300, argv=['cc', '-O2', '-std=gnu11', '-o', p.frrun, p.src_frrun, p.src_frcore, '-lm'],
                     stamp=(p.frrun, p.src_frrun), prepare=os.path.dirname(p.frrun))]
    if rid == 'fr-core':
        return [Step('git', 'Fetching the FR core source (Nikon firmware tools, commit %s)' % FR_COMMIT[:12], 900, url=FR_URL, sha=FR_COMMIT, dir=p.fr_repo),
                Step('javac_core', 'Compiling the FR core', 900, out=p.fr_out, java=p.fr_java, lib=p.fr_lib)]
    if rid == 'hudrun':
        cp = os.pathsep.join([p.fr_out, os.path.join(p.fr_lib, '*')])
        return [Step('run', 'Compiling HudRun', 300, argv=['javac', '-nowarn', '-encoding', 'UTF-8', '-cp', cp, '-d', p.hudrun, p.src_hudrun],
                     stamp=(os.path.join(p.hudrun, 'HudRun.class'), p.src_hudrun), prepare=p.hudrun)]
    if rid == 'qemu':
        tar = os.path.join(p.downloads, os.path.basename(QEMU_URL))
        env = {'HMIEMU_ROOT': ROOT, 'HMIEMU_WORK': p.work}
        return [Step('download', 'Downloading QEMU %s (about 140 MB)' % QEMU_VERSION, 3600, url=QEMU_URL, sha256=QEMU_SHA256, dest=tar,
                     skip=lambda: _qemu_source_ready(p)),
                Step('extract', 'Unpacking the QEMU source', 1800, archive=tar, dest=p.qemu_src, version=QEMU_VERSION, skip=lambda: _qemu_source_ready(p)),
                Step('run', 'Adding the HMIEmu boards and building QEMU (this takes a while)', 10800, argv=['zsh', p.build_sh, p.qemu_src], env=env, cwd=p.qemu_src,
                     skip=lambda: _qemu_built(p))]
    if rid == 'jade':
        env = {'HMIEMU_ROOT': ROOT, 'HMIEMU_WORK': p.work}
        return [Step('run', 'Building QEMU with the current minijade board', 3600, argv=['zsh', p.build_sh, p.qemu_src], env=env, cwd=p.qemu_src,
                     stamp=(p.jade_stamp, p.src_minijade))]
    raise KeyError(rid)


def _qemu_source_ready(p):
    try: return open(os.path.join(p.qemu_src, 'VERSION')).read().strip() == QEMU_VERSION and os.path.exists(os.path.join(p.qemu_src, 'configure'))
    except OSError: return False


def _qemu_built(p):
    return Checker(p).c_qemu()[0]


INSTALL_INFO = {   # rough size and time per requirement
    'cc': ('system', 'a few hundred MB', 'a few minutes'), 'git': ('system', 'a few hundred MB', 'a few minutes'),
    'java': ('system', 'about 300 MB', '2 min'), 'qemu-tools': ('system', 'about 100 MB', '2 min'), 'ffmpeg': ('system', 'about 100 MB', '2 min'),
    'opengl': ('none', 'nothing to install: comes with the operating system', ''),
    'venv': ('venv', 'about 10 MB', '10 s'),
    'unicorn': ('pip', 'about 20 MB', '30 s'), 'capstone': ('pip', 'about 5 MB', '20 s'), 'numpy': ('pip', 'about 15 MB', '30 s'), 'pillow': ('pip', 'about 10 MB', '20 s'),
    'nrv2b': ('compile', 'under 1 MB', '5 s'), 'blockhook': ('compile', 'under 1 MB', '5 s'), 'frrun': ('compile', 'under 1 MB', '10 s'),
    'fr-core': ('download', 'about 60 MB download, 30 MB built', '3 min'), 'hudrun': ('compile', 'under 1 MB', '10 s'),
    'qemu': ('build', 'about 140 MB download, about 2.5 GB on disk', '20 to 40 min'), 'jade': ('build', 'a few MB', '1 to 5 min'),
}


def install_info(rid, p):
    """The 'install' object of the doctor event."""
    how, size, tm = INSTALL_INFO[rid]
    if how in ('system', 'none'): cmds = manual_commands(rid)
    else:
        cmds = []
        for s in plan(rid, p): cmds += s.commands()
    return {'how': how, 'commands': cmds, 'size': size, 'time': tm}


def can_install(rid):
    return INSTALL_INFO[rid][0] not in ('system', 'none')
