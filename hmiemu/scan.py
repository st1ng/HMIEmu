"""The 'scan' command (docs/INTERFACE.md): find every instrument cluster and head-up display in a PSdZ folder and say which family runs it.

    python -m hmiemu scan <psdz folder> [--json] [--work DIR]

With --json standard output carries exactly one line, the `scan` event (or, on failure, `{"event":"done","ok":false,"error":"..."}` and exit
code 1).  Without it a short table is printed.  The folder is read, never written; the work folder only holds a cache of the database read
(keyed by the size and modification time of each KIS.data), because reading the databases takes tens of seconds.

Output shape beyond INTERFACE.md (additive, for keeping the event small):
  * unit versions are written as in the file names (005_010_007);
  * logistic names whose software units are identical are one variant: `name` is the shortest of them, `aliases` the others;
  * per unit id the versions are listed newest first, at most two (plus the newest present one when none of them is present); `more` on
    the last entry is the number of versions left out;
  * an entry of no family (`"id":null`) is one part family (for example KOMBI-MINI_B); it lists at most three variants, `more_variants`
    counts the others.
"""
import hashlib
import json
import os
import sys
import time

from hmiemu import psdz
from hmiemu.families import registry, vehicles

CACHE_VERSION = 2
MAX_VERSIONS = 2
MAX_OTHER_VARIANTS = 3


def _emit(obj):
    print(json.dumps(obj, separators=(',', ':')), flush=True)


def _vkey(v):
    return tuple(int(x) for x in v.split('_'))


# ---- cache ----------------------------------------------------------------------------------------------------------------------------------

def _cache_file(work, path):
    h = hashlib.sha1(os.path.abspath(path).encode()).hexdigest()[:16]
    return os.path.join(work, 'scan', 'kis-%s.json' % h)


def _cache_load(work, path):
    try:
        st = os.stat(path)
        with open(_cache_file(work, path)) as f:
            c = json.load(f)
        if c.get('version') == CACHE_VERSION and c.get('size') == st.st_size and c.get('mtime_ns') == st.st_mtime_ns:
            return c['parts'], c['cars']
    except (OSError, ValueError, KeyError):
        pass
    return None


def _cache_store(work, path, parts, cars):
    try:
        st = os.stat(path)
        cf = _cache_file(work, path)
        os.makedirs(os.path.dirname(cf), exist_ok=True)
        tmp = cf + '.tmp%d' % os.getpid()
        with open(tmp, 'w') as f:
            json.dump({'version': CACHE_VERSION, 'size': st.st_size, 'mtime_ns': st.st_mtime_ns, 'path': os.path.abspath(path), 'parts': parts, 'cars': cars}, f)
        os.replace(tmp, cf)
    except OSError:
        pass


def read_parts(root, work, log=None):
    """({logistic name: set of (kind, number, version)}, {logistic name: set of chassis codes}) over all series of the folder (cluster and HUD parts,
    file kinds only; the chassis codes are those of the cars the part is built into, docs/PSDZ.md section 7)."""
    files = psdz.kis_files(root)
    if not files: raise psdz.PsdzError('no KIS database in %s (kiswb/<series>/KIS.data)' % root)
    per_series = {}
    todo = []
    for series, path in files:
        c = _cache_load(work, path) if work else None
        if c is None: todo.append((series, path))
        else: per_series[series] = c
    if todo:
        if log: log('reading %d KIS database(s), %.1f GB; the result is cached' % (len(todo), sum(os.path.getsize(p) for _, p in todo) / 1e9))
        try:
            got, got_cars = psdz.read_all(todo, cars=True)
        except OSError as e:
            raise psdz.PsdzError('cannot read the KIS database: %s' % (e.strerror or e))
        for series, path in todo:
            per_series[series] = (got[series], got_cars[series])
            if work: _cache_store(work, path, got[series], got_cars[series])
    parts = {}
    cars = {}
    for series in sorted(per_series):
        units_of, chassis_of = per_series[series]
        for name, units in units_of.items():
            s = parts.setdefault(name, set())
            for w, nr, ver in units:
                kind = psdz.KINDS.get(w)
                if kind in psdz.FILE_KINDS: s.add((kind, nr, ver))
        for name, codes in chassis_of.items(): cars.setdefault(name, set()).update(codes)
    parts = {n: u for n, u in parts.items() if u}
    return parts, {n: c for n, c in cars.items() if n in parts}


# ---- building the event -----------------------------------------------------------------------------------------------------------------------

def _unit_entries(units, index):
    """[{kind,id,version,file,present}] for a set of (kind, number, version): per unit newest first, a few versions, `more` for the rest."""
    by = {}
    for kind, nr, ver in units: by.setdefault((kind, nr), []).append(ver)
    out = []
    for (kind, nr) in sorted(by, key=lambda k: (psdz.FILE_KINDS.index(k[0]), k[1])):
        vers = sorted(by[(kind, nr)], key=_vkey, reverse=True)
        paths = {v: index.find(kind, nr, v) for v in vers}
        keep = vers[:MAX_VERSIONS]
        if not any(paths[v] for v in keep):
            first = next((v for v in vers if paths[v]), None)
            if first: keep = keep + [first]
        for i, v in enumerate(keep):
            e = {'kind': kind, 'id': nr, 'version': v, 'file': paths[v], 'present': paths[v] is not None}
            if i == len(keep) - 1 and len(vers) > len(keep): e['more'] = len(vers) - len(keep)
            out.append(e)
    return out


def _chassis_key(code):
    """sort key of chassis codes: by series letters, then the number (F54 before F100)"""
    i = next((k for k, ch in enumerate(code) if ch.isdigit()), len(code))
    return code[:i], int(code[i:]) if code[i:].isdigit() else 0, code


def _variants(names, parts, index, cars):
    """Group the logistic names (of one family) into variants: names with the same software units are one variant.  `cars`: the chassis codes
    of the cars each name is built into; a variant lists those of all its names."""
    groups = {}
    for n in sorted(names, key=lambda n: (len(n), n)):
        groups.setdefault(frozenset(parts[n]), []).append(n)
    out = []
    for units, ns in sorted(groups.items(), key=lambda kv: kv[1][0]):
        v = {'name': ns[0], 'units': _unit_entries(units, index)}
        if len(ns) > 1: v['aliases'] = ns[1:]
        codes = sorted({c for n in ns for c in cars.get(n, ())}, key=_chassis_key)
        if codes: v['cars'] = codes
        out.append(v)
    return out


def _family_cars(variants):
    """The cars a family's variants are built into: [{chassis, name}] (name: the model name, null when not known)"""
    return vehicles.describe(sorted({c for v in variants for c in v.get('cars', ())}, key=_chassis_key))


def _part_family(name):
    return '-'.join(name.split('-')[:2])


def build_event(root, parts, index, cars=None):
    cars = cars or {}
    by_family = {}
    other = {}
    for name in sorted(parts):
        f = registry.match(name, [nr for kind, nr, ver in parts[name] if kind == 'swfl'])
        if f is not None: by_family.setdefault(f['id'], []).append(name)
        else: other.setdefault(_part_family(name), []).append(name)
    fams = []
    for f in registry.FAMILIES:
        names = by_family.get(f['id'])
        if not names: continue
        vs = _variants(names, parts, index, cars)
        fams.append({'id': f['id'], 'name': f['name'], 'displays': list(f['displays']), 'ports': list(f['ports']), 'support': f['support'],
                     'how': f['how'], 'note': f['note'], 'cars': _family_cars(vs), 'variants': vs})
    for pf in sorted(other):
        vs = _variants(other[pf], parts, index, cars)
        e = {'id': None, 'name': pf, 'displays': ['hud'] if pf.startswith('HUD') else ['cluster'], 'ports': [], 'support': 'none',
             'note': registry.other_note(pf) or 'no family runs this part', 'cars': _family_cars(vs), 'variants': vs[:MAX_OTHER_VARIANTS]}
        if len(vs) > MAX_OTHER_VARIANTS: e['more_variants'] = len(vs) - MAX_OTHER_VARIANTS
        fams.append(e)
    return {'event': 'scan', 'psdz': root, 'families': fams}


def scan(folder, work=None, log=None):
    """The scan event for a folder.  Raises psdz.PsdzError."""
    root = psdz.find_root(folder)
    parts, cars = read_parts(root, work, log)
    return build_event(root, parts, psdz.FileIndex(root), cars)


# ---- command ----------------------------------------------------------------------------------------------------------------------------------

def _table(ev):
    lines = []
    for f in ev['families']:
        units = [u for v in f['variants'] for u in v['units']]
        have = sum(1 for u in units if u['present'])
        nvar = sum(1 + len(v.get('aliases', [])) for v in f['variants']) + f.get('more_variants', 0)
        lines.append('%-14s %-8s %3d variants  %3d of %3d unit files present  %s' % (f['id'] or '-', f['support'], nvar, have, len(units), f['name']))
        if f['note']: lines.append('%-14s %s' % ('', f['note']))
        if f.get('cars'): lines.append('%-14s cars: %s' % ('', ' '.join(c['chassis'] for c in f['cars'])))
    return lines


def main(args):
    t0 = time.time()
    use_json = getattr(args, 'json', False)
    work = getattr(args, 'work', None)
    log = lambda s: print(s, file=sys.stderr, flush=True)
    try:
        ev = scan(args.psdz, work, log)
    except psdz.PsdzError as e:
        if use_json: _emit({'event': 'done', 'ok': False, 'error': str(e)})
        else: print('scan: %s' % e, file=sys.stderr)
        return 1
    except Exception as e:   # unreadable data must not end in a traceback
        msg = 'scan failed: %s: %s' % (type(e).__name__, e)
        if use_json: _emit({'event': 'done', 'ok': False, 'error': msg})
        else: print(msg, file=sys.stderr)
        return 1
    if use_json:
        _emit(ev)
    else:
        print('PSdZ data: %s' % ev['psdz'])
        for line in _table(ev): print(line)
        print('(%d entries, %.1f s)' % (len(ev['families']), time.time() - t0))
    return 0
