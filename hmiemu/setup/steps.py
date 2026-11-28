"""Set-up steps with up-to-date checks, and finding a unit in the user's PSdZ folder.

A step has inputs (files), outputs (files or folders in the family's work folder), parameters and a function. It is skipped when its
outputs exist and its stamp (<family dir>/.setup/<step>.json: the inputs' sizes and times, the parameters and the version of the
step's code) is unchanged. Nothing is downloaded or built here."""
import glob
import hashlib
import json
import os
import re


class SetupError(Exception):
    pass


def psdz_root(folder):
    """the 'psdzdata' folder: the folder given, or its psdzdata subfolder"""
    for d in (folder, os.path.join(folder, 'psdzdata')):
        if os.path.isdir(os.path.join(d, 'swe')): return d
    raise SetupError('%s is not a PSdZ data folder (no swe folder in it)' % folder)


def unit_folders(folder, kind):
    """where units of <kind> are looked for: <psdzdata>/swe/<kind>; a folder without that tree (a few units copied out of a
    PSdZ folder) is searched itself"""
    try: return [os.path.join(psdz_root(folder), 'swe', kind)]
    except SetupError:
        if not os.path.isdir(folder): raise
        return [folder] + sorted(os.path.join(folder, d) for d in os.listdir(folder) if os.path.isdir(os.path.join(folder, d)))


def _ver(v):
    return tuple(int(x) for x in re.findall(r'\d+', v))


def find_unit(psdz, unit, kind='swfl', version=None):
    """(binary file, its .xml description, version) of unit <unit> (hex number, e.g. '3313') in <psdz>/swe/<kind>; the newest
    version unless one is given; None when the folder has no such unit"""
    name = '%s_%08x' % (kind, int(unit, 16))
    found = []
    for d in unit_folders(psdz, kind):
        for f in glob.glob(os.path.join(d, name + '.bin.*')) + glob.glob(os.path.join(d, name.upper() + '.bin.*')):
            v = f.rsplit('.bin.', 1)[1]
            x = f.replace('.bin.', '.xml.')
            if os.path.exists(x): found.append((f, x, v))
    if version: found = [t for t in found if t[2] == version]
    if not found: return None
    return max(found, key=lambda t: _ver(t[2]))


def _stamp_of(inputs, params, code):
    h = hashlib.sha256()
    for f in inputs:
        st = os.stat(f); h.update(('%s %d %d\n' % (os.path.abspath(f), st.st_size, int(st.st_mtime))).encode())
    h.update(json.dumps(params, sort_keys=True, default=str).encode()); h.update(code.encode())
    return h.hexdigest()


class Runner:
    """runs the steps of one family's set-up and reports them as progress events"""

    def __init__(self, events, fam_dir, steps):
        self.ev = events; self.dir = fam_dir; self.steps = steps

    def run(self):
        os.makedirs(os.path.join(self.dir, '.setup'), exist_ok=True)
        n = len(self.steps)
        for i, s in enumerate(self.steps, 1):
            inputs = [p if os.path.isabs(p) else os.path.join(self.dir, p) for p in s['inputs']]
            outputs = [p if os.path.isabs(p) else os.path.join(self.dir, p) for p in s['outputs']]
            for f in inputs:
                if not os.path.exists(f): raise SetupError('step "%s": input %s is missing' % (s['text'], f))
            stamp = _stamp_of(inputs, s.get('params', {}), s.get('code', '1'))
            sf = os.path.join(self.dir, '.setup', s['id'] + '.json')
            old = json.load(open(sf)).get('stamp') if os.path.exists(sf) else None
            if old == stamp and all(os.path.exists(o) for o in outputs):
                self.ev.progress(i, n, s['text'] + ' (up to date)'); continue
            self.ev.progress(i, n, s['text'])
            if os.path.exists(sf): os.unlink(sf)
            info = s['fn']() or {}
            for o in outputs:
                if not os.path.exists(o): raise SetupError('step "%s" did not make %s' % (s['text'], o))
            json.dump(dict(stamp=stamp, info=info), open(sf, 'w'), indent=1)
        return True


def write_atomic(path, data):
    t = path + '.tmp'
    with open(t, 'wb') as f: f.write(data)
    os.replace(t, path)
