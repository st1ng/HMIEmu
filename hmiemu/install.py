"""The 'install' command (docs/INTERFACE.md): installs what `doctor` reports missing, only because the user asked for it.

    python -m hmiemu install <family> [--only id,id] [--dry-run] [--json] [--work DIR]

Events: {"event":"progress","step":i,"of":n,"text":...}, {"event":"log","text":...}, then {"event":"done","ok":true} or
{"event":"done","ok":false,"error":...}. Everything is installed under <work>/tools/: a private Python environment (tools/venv, the system
Python is never touched: pip runs with --require-virtualenv), the QEMU source and build, the FR core, compiled helpers. Each step is
idempotent (a finished step is skipped) and has a time limit; the output of commands is passed on as log events. Downloads come only from
the projects' official places at pinned versions (requirements.py), with a checksum where the project publishes one (QEMU) or git's own
commit hash (the FR core). Things the operating system has to provide (a C compiler, a JDK, git, ninja and glib for QEMU, ffmpeg) are not
installed here: install stops before it starts and tells the user what to run.

--dry-run prints the events and the commands that would run, and runs nothing (it also changes nothing). The environment variable
HMIEMU_DRY_RUN=1 does the same (for callers that cannot pass the option)."""
import argparse
import hashlib
import json
import os
import queue
import shutil
import signal
import ssl
import subprocess
import sys
import tarfile
import threading
import time
import urllib.parse
import urllib.request

from . import requirements as R

ALLOWED_DOWNLOAD_HOSTS = {'download.qemu.org'}

# Where a CA bundle may be when the Python in use has none (the python.org installers for macOS ship without root certificates until
# "Install Certificates.command" is run). The certificate check is never switched off.
CA_BUNDLES = ('/etc/ssl/cert.pem', '/etc/ssl/certs/ca-certificates.crt', '/etc/pki/tls/certs/ca-bundle.crt',
              '/opt/homebrew/etc/ca-certificates/cert.pem', '/usr/local/etc/ca-certificates/cert.pem', '/opt/homebrew/etc/openssl@3/cert.pem')


class Fail(Exception):
    pass


class Out:
    """Writes events: JSON lines on standard output with --json, plain lines otherwise."""

    def __init__(self, as_json): self.json = as_json

    def event(self, **ev):
        if self.json: print(json.dumps(ev, separators=(',', ':')), flush=True)
        elif ev['event'] == 'progress': print('[%d/%d] %s' % (ev['step'], ev['of'], ev['text']), flush=True)
        elif ev['event'] == 'log': print('    ' + ev['text'], flush=True)
        elif ev['event'] == 'done': print('done' if ev['ok'] else 'FAILED: %s' % ev.get('error'), flush=True)

    def log(self, text):
        for line in str(text).splitlines():
            if line.strip(): self.event(event='log', text=line.rstrip()[:2000])


def run_command(out, argv, timeout, cwd=None, env=None):
    """Runs a command, passes its output on as log events, kills it (with its children) after `timeout` seconds. Raises Fail."""
    e = dict(os.environ); e.update(env or {})
    out.log('$ ' + ' '.join(R._q(a) for a in argv))
    try:
        pr = subprocess.Popen(argv, cwd=cwd, env=e, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, text=True,
                              errors='replace', start_new_session=True)
    except FileNotFoundError: raise Fail('cannot run %s: not found' % argv[0])
    except OSError as ex: raise Fail('cannot run %s: %s' % (argv[0], ex))
    q = queue.Queue()
    threading.Thread(target=lambda: ([q.put(l) for l in pr.stdout], q.put(None)), daemon=True).start()
    end = time.time() + timeout; tail = []; eof = False

    def kill():
        try: os.killpg(pr.pid, signal.SIGKILL)
        except OSError: pass
    try:
        while not eof:
            try: line = q.get(timeout=0.5)
            except queue.Empty:
                if time.time() > end: kill(); raise Fail('%s took longer than %d s and was stopped' % (os.path.basename(argv[0]), timeout))
                continue
            if line is None: eof = True; break
            out.log(line); tail.append(line.strip()); tail[:] = tail[-6:]
            if time.time() > end: kill(); raise Fail('%s took longer than %d s and was stopped' % (os.path.basename(argv[0]), timeout))
        rc = pr.wait(timeout=30)
    except BaseException:
        kill(); raise
    if rc != 0: raise Fail('%s failed (exit code %d)%s' % (os.path.basename(argv[0]), rc, ': ' + ' | '.join(t for t in tail[-3:] if t) if tail else ''))


def _is_cert_error(ex):
    reason = getattr(ex, 'reason', ex)
    return isinstance(reason, ssl.SSLCertVerificationError) or 'CERTIFICATE_VERIFY_FAILED' in str(ex)


def _ca_files():
    """CA bundles to try after the Python's own: certifi when installed, then the operating system's file."""
    found = []
    try:
        import certifi
        found.append(certifi.where())
    except ImportError: pass
    return [f for f in found + list(CA_BUNDLES) if os.path.isfile(f)]


def open_https(out, req):
    """Opens the request with certificate checking on: first with the Python's own roots, and when they are missing (CERTIFICATE_VERIFY_FAILED)
    with certifi or the system's CA file. Raises the last error when none verifies."""
    try: return urllib.request.urlopen(req, timeout=60)
    except (OSError, ValueError) as ex:
        if not _is_cert_error(ex): raise
        first = ex
    for f in _ca_files():
        try:
            r = urllib.request.urlopen(req, timeout=60, context=ssl.create_default_context(cafile=f))
            out.log("this Python has no root certificates; the certificate was checked with %s" % f)
            return r
        except (OSError, ValueError) as ex:
            if not _is_cert_error(ex): raise
    raise first


def download_with_curl(out, url, part, timeout):
    """The last resort when no CA file works for Python: curl checks the certificate with the operating system's own store (https only, TLS 1.2 or newer)."""
    curl = shutil.which('curl')
    if not curl: raise Fail('no root certificates for Python and curl is not installed')
    out.log("Python cannot verify the server's certificate; trying curl, which uses the operating system's certificates")
    run_command(out, [curl, '--fail', '--location', '--silent', '--show-error', '--proto', '=https', '--tlsv1.2', '--max-time', str(timeout),
                      '--user-agent', 'hmiemu-install', '--output', part, url], timeout + 30)


def _hash_file(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for b in iter(lambda: f.read(1 << 20), b''): h.update(b)
    return h.hexdigest()


CERT_HELP = (" Python has no root certificates: with a python.org install on macOS run 'Install Certificates.command' (in /Applications/Python 3.x/), "
             "or install certifi into the Python that runs HMIEmu.")


def download(out, url, dest, sha256, timeout):
    host = urllib.parse.urlparse(url)
    if host.scheme != 'https' or host.hostname not in ALLOWED_DOWNLOAD_HOSTS: raise Fail('refusing to download from %s' % url)
    if os.path.isfile(dest) and R.sha256_file(dest) == sha256:
        out.log('already downloaded: %s' % dest); return
    os.makedirs(os.path.dirname(dest), exist_ok=True); part = dest + '.part'
    req = urllib.request.Request(url, headers={'User-Agent': 'hmiemu-install'}); h = hashlib.sha256(); got = 0; t0 = time.time(); shown = -1
    try:
        with open_https(out, req) as r, open(part, 'wb') as f:
            total = int(r.headers.get('Content-Length') or 0)
            while True:
                b = r.read(1 << 20)
                if not b: break
                f.write(b); h.update(b); got += len(b)
                if time.time() - t0 > timeout: raise Fail('download took longer than %d s and was stopped' % timeout)
                pct = got * 10 // total if total else -1
                if pct != shown and total: shown = pct; out.log('downloaded %d%% (%d MB of %d MB)' % (pct * 10, got >> 20, total >> 20))
    except Fail: raise
    except (OSError, ValueError) as ex:
        if not _is_cert_error(ex): raise Fail('download of %s failed: %s' % (url, ex))
        try: download_with_curl(out, url, part, timeout)
        except Fail as cx: raise Fail('download of %s failed: %s; %s.%s' % (url, ex, cx, CERT_HELP))
        h = None
    digest = h.hexdigest() if h else _hash_file(part)
    if digest != sha256:
        os.remove(part); raise Fail('the downloaded file does not match the pinned checksum (got %s); it was deleted' % digest)
    os.replace(part, dest)


def extract(out, archive, dest, version, timeout):
    """Unpacks a source tarball into dest without its top folder (made as dest.partial first, then renamed)."""
    if os.path.exists(dest):
        try:
            if open(os.path.join(dest, 'VERSION')).read().strip() == version: out.log('already unpacked'); return
        except OSError: pass
        raise Fail('%s exists and is not QEMU %s that this tool put there: move it away or use another work folder' % (dest, version))
    part = dest + '.partial'; shutil.rmtree(part, ignore_errors=True); os.makedirs(part)
    t0 = time.time(); n = 0; skipped = []
    try:
        with tarfile.open(archive, 'r:xz') as tf:
            for m in tf:
                parts = [x for x in m.name.split('/') if x not in ('', '.')]
                if len(parts) < 2: continue
                if '..' in parts or os.path.isabs(m.name): raise Fail('unsafe path in the archive: %s' % m.name)
                m.name = '/'.join(parts[1:])
                if m.issym() or m.islnk():
                    tgt = os.path.normpath(os.path.join(os.path.dirname(m.name), m.linkname)) if m.issym() else os.path.normpath(m.linkname.split('/', 1)[-1])
                    if tgt.startswith('..') or os.path.isabs(tgt):
                        skipped.append('%s -> %s' % (m.name, m.linkname)); continue      # a link that leaves the tree is never created (QEMU's sources have one into /opt/X11, in a firmware tree nothing here builds)
                if m.isdev(): continue
                if sys.version_info >= (3, 12): tf.extract(m, part, filter='data')
                else: tf.extract(m, part)
                n += 1
                if n % 5000 == 0:
                    out.log('unpacked %d files' % n)
                    if time.time() - t0 > timeout: raise Fail('unpacking took longer than %d s and was stopped' % timeout)
    except (tarfile.TarError, OSError, EOFError) as ex:
        raise Fail('could not unpack %s: %s' % (archive, ex))
    if open(os.path.join(part, 'VERSION')).read().strip() != version: raise Fail('the archive is not QEMU %s' % version)
    os.rename(part, dest); out.log('unpacked %d files' % n)
    if skipped: out.log('left out %d link(s) that point outside the source tree: %s' % (len(skipped), '; '.join(skipped[:5])))


def git_checkout(out, s, timeout):
    d, sha, url = s.kw['dir'], s.kw['sha'], s.kw['url']
    if R._git_head(d) == sha: out.log('already at %s' % sha[:12]); return
    os.makedirs(d, exist_ok=True)
    git = lambda *a: run_command(out, ['git', '-C', d] + list(a), timeout)
    if not os.path.isdir(os.path.join(d, '.git')): git('init', '-q')
    try: git('remote', 'add', 'origin', url)
    except Fail: git('remote', 'set-url', 'origin', url)
    git('fetch', '--depth', '1', 'origin', sha)
    git('checkout', '-q', '--detach', 'FETCH_HEAD')
    if R._git_head(d) != sha: raise Fail('the checkout is not at the pinned commit %s' % sha)


def javac_core(out, s, tmp_dir, timeout):
    java, lib, dest = s.kw['java'], s.kw['lib'], s.kw['out']
    srcs = []
    for sub in ('src/main', 'src/template'):
        for dp, _, fs in os.walk(os.path.join(java, sub)):
            srcs += [os.path.join(dp, f) for f in fs if f.endswith('.java')]
    if not srcs: raise Fail('no FR core sources under %s' % java)
    srcs.sort(); os.makedirs(tmp_dir, exist_ok=True); lst = os.path.join(tmp_dir, 'fr-core-sources.txt')
    with open(lst, 'w') as f: f.write('\n'.join(srcs) + '\n')
    part = dest + '.partial'; shutil.rmtree(part, ignore_errors=True); os.makedirs(part)
    run_command(out, ['javac', '-nowarn', '-encoding', 'UTF-8', '-cp', os.path.join(lib, '*'), '-d', part, '@' + lst], timeout)
    shutil.rmtree(dest, ignore_errors=True); os.rename(part, dest)


def execute(out, s, p, dry):
    """Carries out one step (or, with dry, only says what it would do)."""
    done = False
    try: done = bool(s.skip and s.skip())
    except Exception: done = False
    if dry:
        if done: out.log('[dry-run] already done, would be skipped')
        for c in s.commands(): out.log('[dry-run]   ' + c)
        return
    if done: out.log('already done, skipped'); return
    k = s.kw
    if s.kind == 'run':
        if k.get('prepare'): os.makedirs(k['prepare'], exist_ok=True)
        run_command(out, s.argv, s.timeout, cwd=s.cwd, env=s.env)
        if s.stamp: R.write_stamp(*s.stamp)
    elif s.kind == 'download': download(out, k['url'], k['dest'], k['sha256'], s.timeout)
    elif s.kind == 'extract': extract(out, k['archive'], k['dest'], k['version'], s.timeout)
    elif s.kind == 'git': git_checkout(out, s, s.timeout)
    elif s.kind == 'javac_core': javac_core(out, s, os.path.join(p.tools, '.build'), s.timeout)
    else: raise Fail('unknown step kind %s' % s.kind)


def select(family, only, chk):
    """Requirement ids to install, in order, and the ones that only the user can provide. Raises Fail for a bad --only."""
    rl = {i: (n, o) for i, n, w, o in R.requirement_list(family)}
    if only:
        bad = [i for i in only if i not in rl]
        if bad: raise Fail('not a requirement of %s: %s (they are: %s)' % (family, ', '.join(bad), ', '.join(rl)))
        want = list(only)
    else:   # what is missing and not optional, plus optional packages (small; the family runs without them, but they are useful)
        want = [i for i in rl if not chk.check(i)[0] and (not rl[i][1] or R.INSTALL_INFO[i][0] == 'pip')]
    ids = set()

    def add(i):
        if i in ids or chk.check(i)[0]: return
        for d in R.NEEDS.get(i, []): add(d)
        ids.add(i)
    for i in want: add(i)
    ordered = [i for i in R.ORDER if i in ids]
    return ordered, [i for i in ordered if not R.can_install(i)]


def install(family, work, only=None, dry=False, as_json=True, env=None):
    out = Out(as_json)
    try:
        p = R.Paths(work, env); chk = R.Checker(p)
        ids, manual = select(family, only, chk)
        if not ids:
            out.log('nothing to install: everything %s needs is there' % family); out.event(event='done', ok=True); return 0
        if manual and not dry:
            for i in manual:
                out.log('%s is missing and has to come from you:' % R.NAMES[i])
                for c in R.manual_commands(i) or ['(nothing can be done here; see docs/ARCHITECTURE.md, section 10)']: out.log('  ' + c)
            raise Fail('%s must be installed first (by you, with the commands above); then run install again' % ', '.join(R.NAMES[i] for i in manual))
        plans = []
        for i in ids:
            plans.append((i, [R.Step('manual', 'Needs you: %s (%s)' % (R.NAMES[i], '; '.join(R.manual_commands(i)) or 'no action possible'))] if i in manual else R.plan(i, p)))
        total = sum(len(s) for _, s in plans); n = 0
        os.makedirs(p.tools, exist_ok=True) if not dry else None
        for rid, steps in plans:
            for s in steps:
                n += 1; out.event(event='progress', step=n, of=total, text=s.text)
                if s.kind == 'manual': out.log('[dry-run] ' + s.text); continue
                try: execute(out, s, p, dry)
                except Fail as ex: raise Fail('%s: %s' % (s.text, ex))
                except OSError as ex: raise Fail('%s: %s' % (s.text, ex))
            if not dry:
                chk = R.Checker(p); ok, _, detail = chk.check(rid)
                if not ok: raise Fail('%s was installed but is still not usable: %s' % (R.NAMES[rid], detail))
        out.event(event='done', ok=True, **({'dry_run': True} if dry else {})); return 0
    except Fail as ex:
        out.event(event='done', ok=False, error=str(ex)); return 1
    except KeyboardInterrupt:
        out.event(event='done', ok=False, error='stopped'); return 1


def main(args):
    family = args.family
    as_json = bool(getattr(args, 'json', False))
    if family not in R.FAMILIES:
        msg = 'unknown family %r (known: %s)' % (family, ', '.join(R.FAMILIES))
        if as_json: print(json.dumps({'event': 'done', 'ok': False, 'error': msg}, separators=(',', ':')), flush=True)
        else: print(msg, file=sys.stderr)
        return 2
    if threading.current_thread() is threading.main_thread():
        signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(KeyboardInterrupt()))
    dry = bool(getattr(args, 'dry_run', False)) or os.environ.get('HMIEMU_DRY_RUN') not in (None, '', '0')
    return install(family, args.work, getattr(args, 'only', None), dry, as_json)


if __name__ == '__main__':
    ap = argparse.ArgumentParser(prog='python -m hmiemu.install')
    ap.add_argument('family'); ap.add_argument('--only', default=''); ap.add_argument('--dry-run', action='store_true')
    ap.add_argument('--json', action='store_true'); ap.add_argument('--work', default=os.environ.get('HMIEMU_WORK') or '~/.hmiemu')
    a = ap.parse_args(); a.only = [x for x in a.only.split(',') if x]; a.work = os.path.abspath(os.path.expanduser(a.work))
    sys.exit(main(a))
