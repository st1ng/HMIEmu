"""The repository must hold no vendor data (docs/INTERFACE.md, rule 1) and no personal data. This test looks for what such data usually
looks like: binary files, pictures and data files, long hex or byte blobs in one literal, vehicle-number-like strings, paths or names of
the machines the work was done on, names and e-mail addresses of people, and calendar dates of the work (a document says what is known,
not when it was found). Run with pytest, or as a plain script: python3 tests/test_no_vendor_data.py

A finding that is not vendor data goes into ALLOW with the reason. Keep that list short: if in doubt, leave the data out."""
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKIP_DIRS = {'.git', 'node_modules', '__pycache__', '.pytest_cache', '.idea', '.vscode', '.claude', 'build', 'dist', 'work', '.venv', 'venv'}
SELF = os.path.relpath(os.path.abspath(__file__), ROOT)

# Files that are not ours to judge line by line: package manager lock files (hashes of the packages, not vendor data).
NOT_SCANNED = {'app/package-lock.json': 'npm lock file: checksums of npm packages'}

# Extensions of files that are binary or data by nature: firmware images, memory images, pictures, captures, archives.
BAD_EXT = {'.bin', '.img', '.raw', '.rom', '.hex', '.srec', '.s19', '.pcap', '.pcapng', '.gpu2d', '.gpu3d', '.gpuvg', '.ivf', '.lz4',
           '.png', '.jpg', '.jpeg', '.gif', '.bmp', '.ico', '.webp', '.tga', '.mp4', '.avi', '.ttf', '.otf',
           '.zip', '.7z', '.gz', '.tgz', '.xz', '.bz2', '.tar', '.so', '.dylib', '.o', '.a', '.class', '.jar', '.data', '.db'}
# JSON files allowed (configuration of our own); any other JSON is taken for an extracted list or table.
JSON_OK = {'app/package.json': 'the app\'s own npm manifest', 'app/package-lock.json': 'npm lock file'}
# the families' controls (docs/CONTROLS.md): our own description of how a sender drives the bus, checked by tests/test_run_ports.py
JSON_OK.update({'hmiemu/families/%s/controls.json' % f: 'controls of the family, our own facts (docs/CONTROLS.md)'
                for f in ('g30_high', 'g30_mid', 'mini_digital', 'mini_f5x_hud', 'bmw_f3x_6wa', 'bmw_6wb', 'g_basis_g45', 'hud_03', 'rr_bo', 'supra_mid')})

MAX_HEX = 24                                   # hex digits one literal may hold
# (path, regular expression found on the line, reason)
ALLOW = [
    ('hmiemu/ports/inic.py', r"0000081050 0f0402 011007", 'composed reply of the stand-in INIC: a part number (OS81050) and a version, our guesses'),
    ('hmiemu/run/mipsrun.py', r"0000081050 0F03 01 011007", 'composed reply of the stand-in INIC: a part number (OS81050) and a version, our guesses'),
    ('app/mock/hmiemu_mock.js', r"'[01]{5}( [01]{5}){6}'", "invented 5 x 7 digit bitmaps of the app's mock (bits, not hex)"),
]

_P = lambda *parts: ''.join(parts)            # (so that this file does not contain the words it looks for)
WORDS = [_P('/Us', 'ers/'), _P('MINI', 'HU'), _P('cache', '/cluster'), _P('scratch', 'pad'), _P('/private', '/tmp'),
         _P('claude', '-501'), _P('st1', 'ng'), _P('rx_', 'messages.json'), _P('galim', 'z'), _P('manag', 'inglife'), _P('vikt', 'ori')]
WORDS_RE = re.compile('|'.join(re.escape(w) for w in WORDS), re.I)
EMAIL_RE = re.compile(r'[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}')
DATE_RE = re.compile(r'(?<![0-9])(?:19|20)[0-9]{2}-[01][0-9]-[0-3][0-9](?![0-9])')

RUN_RE = re.compile(r'[0-9A-Fa-f]{%d,}' % (MAX_HEX + 1))
STR_RE = re.compile(r"""(['"])([0-9A-Fa-f][0-9A-Fa-f \t:,_-]*)\1""")
ESC_RE = re.compile(r'(?:\\x[0-9A-Fa-f]{2}){%d,}' % (MAX_HEX // 2 + 1))
VIN_RE = re.compile(r'(?<![A-Za-z0-9_])(?=[A-HJ-NPR-Z0-9]{17}(?![A-Za-z0-9_]))(?=(?:[^A-Z]*[A-Z]){2})(?=(?:[^0-9]*[0-9]){2})[A-HJ-NPR-Z0-9]{17}')


def files():
    try:
        out = subprocess.run(['git', '-C', ROOT, 'ls-files', '-co', '--exclude-standard'], capture_output=True, text=True, check=True).stdout
        paths = [p for p in out.splitlines() if p]
    except (OSError, subprocess.CalledProcessError):
        paths = []
        for d, dirs, fs in os.walk(ROOT):
            dirs[:] = [x for x in dirs if x not in SKIP_DIRS]
            paths += [os.path.relpath(os.path.join(d, f), ROOT) for f in fs]
    return sorted(p.replace(os.sep, '/') for p in paths if not set(p.split('/')[:-1]) & SKIP_DIRS and os.path.isfile(os.path.join(ROOT, p)))


def allowed(path, line):
    return any(path == p and re.search(t, line) for p, t, _ in ALLOW)


def check():
    problems = []
    for p in files():
        ext = os.path.splitext(p)[1].lower()
        if ext in BAD_EXT: problems.append('%s: binary, picture or data file' % p); continue
        if ext == '.json' and p not in JSON_OK: problems.append('%s: data file (an extracted list or table belongs in the work folder)' % p); continue
        raw = open(os.path.join(ROOT, p), 'rb').read()
        if b'\0' in raw: problems.append('%s: binary file' % p); continue
        try: text = raw.decode('utf-8')
        except UnicodeDecodeError: problems.append('%s: not UTF-8 text (binary?)' % p); continue
        if p in NOT_SCANNED: continue
        for n, line in enumerate(text.splitlines(), 1):
            where = '%s:%d' % (p, n)
            if p != SELF and WORDS_RE.search(line): problems.append('%s: names a path or name of the work machine: %s' % (where, WORDS_RE.search(line).group(0)))
            if p != SELF and EMAIL_RE.search(line): problems.append('%s: an e-mail address' % where)
            if p != SELF and DATE_RE.search(line): problems.append('%s: a calendar date: %s' % (where, DATE_RE.search(line).group(0)))
            if allowed(p, line) or p == SELF: continue
            if RUN_RE.search(line): problems.append('%s: hex blob of %d digits' % (where, len(RUN_RE.search(line).group(0))))
            for m in STR_RE.finditer(line):
                digits = sum(c in '0123456789abcdefABCDEF' for c in m.group(2))
                if digits > MAX_HEX and re.search(r'[0-9]', m.group(2)): problems.append('%s: hex string of %d digits' % (where, digits))
            if ESC_RE.search(line): problems.append('%s: byte string of more than %d bytes' % (where, MAX_HEX // 2))
            if VIN_RE.search(line): problems.append('%s: looks like a vehicle identification number: %s' % (where, VIN_RE.search(line).group(0)))
    return problems


def test_no_vendor_data():
    problems = check()
    assert not problems, 'vendor data or work-machine references in the tree:\n  ' + '\n  '.join(problems)


def test_allow_list_entries_still_needed():
    for p, t, why in ALLOW:
        assert os.path.exists(os.path.join(ROOT, p)) and re.search(t, open(os.path.join(ROOT, p), encoding='utf-8').read()), \
            'allow-list entry no longer matches: %s %r (%s)' % (p, t, why)


if __name__ == '__main__':
    found = check()
    for x in found: print(x)
    print('%d problem(s)' % len(found))
    sys.exit(1 if found else 0)
