"""Reading a PSdZ data folder (docs/PSDZ.md): where the folder's levels are, the KIS database (read raw, without the Java driver) and the
files of the software units under swe/.

The KIS database of a vehicle series is the text file kiswb/<series>/KIS.data of an HSQLDB database (cached tables). Three tables matter; their
rows are recognised by their byte structure (every column value is introduced by 0x01, a null by 0x00; integers are 4 bytes big-endian,
strings a 4-byte length and the characters):

  TECHNISCHEEINHEIT       id, SGBM id (8 bytes), kind code (wert), SGBM number (8 hex characters), major, minor, patch   -> a unit version
  LOGISTISCHEVERWENDUNG   id, [BNTN id], ISTUFE id, LT id, NAME                                                         -> a logistic part (cluster, HUD)
  TECHNISCHEVERWENDUNG    id, TE id, LV id, BNTN id, ISTUFE id                                                          -> which unit versions a part uses

Three more tables say which cars a part is built into (docs/PSDZ.md, section 7):

  LOGISTISCHEVERWENDUNG   ... NAME, BESCHREIBUNG, TEILCHARAKTER, three flags, EINSATZBEDINGUNG id                       -> the part's usage condition
  EINSATZBEDINGUNG        id, BEDINGUNG                                                                                 -> option codes (S610) and vehicle type keys (T7A01) combined with + / - ( )
  FAHRZEUGTYP             id, NAME (the type key), EBR id, [BESCHREIBUNG], TYPMERKMALE "KEY=value;..."                  -> the type key's chassis code (EBR=G30)

The file is large (up to several GB for a series), so the scans anchor on fixed byte strings instead of trying a pattern at every byte, the
series are read in parallel, and the result is cached by the caller (see hmiemu/scan.py).  No file here is ever written inside the folder.
"""
import collections
import multiprocessing
import os
import re
import struct
import zlib

# Part names that are instrument clusters or head-up displays: KOMBI-*, DKOMBI*, HUD-*, IC_* (IC_MID, IC_HIGH, IC_BASIS, ...).
NAME_START = rb'(?:D?KOMBI|HUD|IC_)[-_0-9A-Z]'
# the fixed strings to search for (the first one can also have a D in front); a name is accepted when NAME_START matches at its start
NAME_LITERALS = (b'KOMBI', b'HUD', b'IC_')

# Kind codes of TECHNISCHEEINHEIT.WERT (the SGBM identifier types) and the folder/prefix of their files under swe/.
KINDS = {1: 'hwel', 2: 'hwap', 3: 'hwfr', 4: 'gwtb', 5: 'cafd', 6: 'btld', 7: 'flsl', 8: 'swfl', 9: 'swfk'}
# kinds that are files (the others are hardware identifiers, 255_255_255 or hardware numbers)
FILE_KINDS = ('swfl', 'btld', 'flsl', 'swfk', 'cafd', 'gwtb')

_TE = re.compile(rb'\x01\x00\x00\x00\x08([0-9A-Fa-f]{8})\x01(.{4})\x01(.{4})\x01(.{4})', re.S)
# a usage condition row: [1 id] [1 length (under 64 KB)] then text that starts with a bracket and an option, a type key or a minus
_COND = re.compile(rb'\x01(.{4})\x01\x00\x00(.{2})(?=\([(ST\-])', re.S)
# a vehicle type row: ... [1 4-character type key] [1 EBR id] [0 null description] [1 length] KEY=value;...
_TYP = re.compile(rb'\x01\x00\x00\x00\x04([0-9A-Z]{4})\x01(.{4})\x00\x01(.{4})([A-Z_]+=)', re.S)
_EBR = re.compile(r'(?:^|;)EBR=([^;]+)')
_MARKE = re.compile(r'(?:^|;)MARKE=([^;]+)')
# a type key in a condition text: T and four characters, not part of a longer code (options are S and three characters)
_TOKEN = re.compile(r'(?<![A-Z0-9])T([0-9A-Z]{4})(?![0-9A-Z])')


class PsdzError(Exception):
    pass


def _i(b):
    return struct.unpack('>i', b)[0]


def type_keys(condition):
    """The vehicle type keys (4 characters, the characters 4 to 7 of a VIN) a usage condition names, sorted (not looking at 'and', 'or', 'not')."""
    return sorted(set(_TOKEN.findall(condition)))


_ATOM = re.compile(r'[^()+/\-\s]+')


def condition_chassis(condition, types, universe=(), brands=None):
    """The chassis codes a usage condition admits: a set, or None when it does not limit the chassis (it names no type key or chassis).

    The text is a boolean expression: `/` or, `+` and (binds tighter), `-` not, brackets.  The atoms: a type key `T7A01` stands for the chassis
    of that key (`types`: {key: chassis code}; an unknown key for none), `TYP_ENTW_BEZ=G30` for that chassis, `TYP_MARKE=MI` for the chassis of
    that brand (`brands`: {brand code: set of chassis codes}; without it the atom does not limit), `FALSE` for none, every other atom (an
    option `S610`, `TYP_LAND=ECE`, ...) does not limit the chassis.  `universe`: all chassis codes, for 'not'.  Raises ValueError on a text that
    is not an expression."""
    toks = re.findall(r'[()+/\-]|[^()+/\-\s]+', condition)
    pos = [0]
    allc = set(universe)

    def peek():
        return toks[pos[0]] if pos[0] < len(toks) else None

    def take():
        pos[0] += 1
        return toks[pos[0] - 1]

    def meet(a, b):
        return b if a is None else a if b is None else a & b

    def join(a, b):
        return None if a is None or b is None else a | b

    def expr():
        v = andx()
        while peek() == '/':
            take(); v = join(v, andx())
        return v

    def andx():
        v = unary()
        while peek() == '+':
            take(); v = meet(v, unary())
        return v

    def unary():
        t = peek()
        if t is None: raise ValueError('condition ends early')
        if t == '-':
            take(); v = unary()
            return None if v is None else allc - v
        if t == '(':
            take(); v = expr()
            if peek() != ')': raise ValueError('bracket not closed')
            take(); return v
        if _ATOM.fullmatch(t) is None: raise ValueError('unexpected %r' % t)
        take()
        if t == 'FALSE': return set()
        if _TOKEN.fullmatch(t): return {types[t[1:]]} if t[1:] in types else set()
        if t.startswith('TYP_ENTW_BEZ='): allc.add(t[13:]); return {t[13:]}
        if t.startswith('TYP_MARKE=') and brands is not None: return set(brands.get(t[10:], ()))
        return None

    v = expr()
    if pos[0] != len(toks): raise ValueError('text after the expression')
    return v


def _skip_column(buf, p):
    """The offset after a string column at p (null: 0x00, else 0x01 and a 4-byte length), or None when it is none."""
    if buf[p] == 0: return p + 1
    if buf[p] != 1: return None
    n = _i(buf[p + 1:p + 5])
    return p + 5 + n if 0 <= n < 4096 else None


def _lv_condition(buf, p):
    """The EINSATZBEDINGUNG id of a LOGISTISCHEVERWENDUNG row whose name column ends at p, or None (null or not readable).  After the name:
    BESCHREIBUNG (may be null), TEILCHARAKTER, BESTELLBAR_SERVICE, BESTELLBAR_WERK, HO_UPDATE, EINSATZBEDINGUNG id (may be null)."""
    try:
        p = _skip_column(buf, p)
        for _ in range(4):
            if p is None or buf[p] != 1: return None
            p = _skip_column(buf, p)
        if p is not None and buf[p] == 1: return _i(buf[p + 1:p + 5])
    except (IndexError, struct.error):
        pass
    return None


def find_root(path):
    """The folder with kiswb/ and swe/ (the 'psdzdata' folder), from the folder the user gave: the folder that contains `psdzdata`, `psdzdata`
    itself, or one that has `swe` and/or `kiswb`.  Raises PsdzError."""
    p = os.path.abspath(os.path.expanduser(path))
    if not os.path.exists(p): raise PsdzError('folder not found: %s' % path)
    if not os.path.isdir(p): raise PsdzError('not a folder: %s' % path)
    try:
        os.listdir(p)
    except OSError as e:
        raise PsdzError('cannot read folder %s: %s' % (path, e.strerror or e))
    cands = [p, os.path.join(p, 'psdzdata')]
    try:   # one more level: <folder>/<PSdZ_x.y.z>/psdzdata
        for d in sorted(os.listdir(p)):
            if os.path.isdir(os.path.join(p, d, 'psdzdata')): cands.append(os.path.join(p, d, 'psdzdata'))
    except OSError:
        pass
    for c in cands:
        if os.path.isdir(os.path.join(c, 'kiswb')) or os.path.isdir(os.path.join(c, 'swe')): return c
    raise PsdzError('no PSdZ data in %s (expected a folder "psdzdata" with "kiswb" and "swe")' % path)


def kis_files(root):
    """[(series, path of KIS.data)] of the folder, sorted by series."""
    out = []
    base = os.path.join(root, 'kiswb')
    try:
        names = sorted(os.listdir(base))
    except OSError:
        return out
    for s in names:
        f = os.path.join(base, s, 'KIS.data')
        if os.path.isfile(f): out.append((s, f))
    return out


# The databases are read in chunks (64 MB, each with a little of its neighbours) so that several processes can work on one file; a row belongs to
# the chunk its first byte (the byte that a search string hits) lies in.
CHUNK = 64 << 20
PAD = 128 + (1 << 17)       # a condition text (up to 128 KB by the column's size, 16 KB in the 4.59.40 data) reaches past the end of its chunk

_STATE = {}     # per file: what the second pass needs (set before the worker processes are forked)


def _chunk(path, off, n):
    """(bytes, offset of the first byte, start and end of the chunk's own range inside the bytes)."""
    lo = max(0, off - PAD)
    want = (off - lo) + n + PAD
    fd = os.open(path, os.O_RDONLY)
    try:
        parts = []
        got = 0
        while got < want:
            b = os.pread(fd, want - got, lo + got)
            if not b: break
            parts.append(b)
            got += len(b)
    finally:
        os.close(fd)
    buf = b''.join(parts)
    return buf, off - lo, min(off - lo + n, len(buf))


def _pass1(task):
    """Rows of one chunk: ({lv id: (name, bntn id, condition id)}, {te id: unit}, {condition id: packed condition text}, {type key: (chassis code, brand code)})."""
    path, off, n, name_start, starts = task
    buf, a, b = _chunk(path, off, n)
    name_re = re.compile(name_start + rb'[ -~]*')
    lv = {}
    for lit in starts:
        for x in re.finditer(re.escape(lit), buf):
            st = x.start()
            if lit == b'KOMBI' and st > 0 and buf[st - 1] == 0x44: st -= 1     # DKOMBI
            if st < 21 or not (a <= st < b) or buf[st - 5] != 1 or buf[st - 4:st - 1] != b'\x00\x00\x00': continue
            nlen = buf[st - 1]
            name = buf[st:st + nlen]
            if len(name) != nlen or not name_re.match(name): continue
            s = st - 5      # the 0x01 that introduces the name column
            # columns before the name: [1 id] ([0] | [1 bntn id]) [1 istufe id] [1 lt id]
            for k, bntn_null in ((16, True), (20, False)):
                if s < k: continue
                w = buf[s - k:s]
                if w[0] != 1: continue
                if bntn_null and w[5] == 0 and w[6] == 1 and w[11] == 1:
                    lv.setdefault(_i(w[1:5]), (name.decode('ascii'), None, _lv_condition(buf, st + nlen))); break
                if not bntn_null and w[5] == 1 and w[10] == 1 and w[15] == 1:
                    lv.setdefault(_i(w[1:5]), (name.decode('ascii'), _i(w[6:10]), _lv_condition(buf, st + nlen))); break
    te = {}
    for x in _TE.finditer(buf):
        s = x.start()
        if s < 19 or not (a <= s < b) or buf[s - 5] != 1 or buf[s - 14] != 1 or buf[s - 19] != 1: continue
        te[_i(buf[s - 18:s - 14])] = (_i(buf[s - 4:s]), x.group(1).decode().lower(), _i(x.group(2)), _i(x.group(3)), _i(x.group(4)))
    cond = {}
    for x in _COND.finditer(buf):
        if not (a <= x.start() < b): continue
        n_text = struct.unpack('>H', x.group(2))[0]
        text = buf[x.end():x.end() + n_text]
        if len(text) != n_text or not re.fullmatch(rb'[ -~]+', text): continue
        if b'TYP_ENTW_BEZ=' in text or _TOKEN.search(text.decode('ascii')):      # one that can limit the chassis; kept packed (a series has 10 to 30 thousand)
            cond[_i(x.group(1))] = zlib.compress(text, 1)
    typ = {}
    for x in _TYP.finditer(buf):
        if not (a <= x.start() < b): continue
        n_text = struct.unpack('>I', x.group(3))[0]
        if n_text > 4000: continue
        text = buf[x.end(3):x.end(3) + n_text].decode('utf-8', 'replace')
        m, b_ = _EBR.search(text), _MARKE.search(text)
        if m: typ[x.group(1).decode('ascii')] = (m.group(1), b_.group(1) if b_ else None)
    return path, lv, te, cond, typ


def _pass2(task):
    """Usage rows of one chunk: set of (part name, unit).  The rows are [1 id] [1 te id] [1 lv id] [1 bntn id] [1 istufe id].  Every id column starts
    with the same bytes (one counter numbers the ids of the database), which gives a short string to search for; a hit is a candidate for the part
    column and is checked against the part ids."""
    path, off, n = task
    lvb, teb, col = _STATE[path]
    buf, a, b = _chunk(path, off, n)
    use = set()
    for x in col.finditer(buf):
        s = x.start()
        if not (a <= s < b): continue
        v = lvb.get(x.group()[1:])
        if v is None: continue
        if s < 5 or s + 10 > len(buf) or buf[s - 5] != 1 or buf[s + 5] != 1 or buf[s + 10] != 1: continue
        t = teb.get(buf[s - 4:s])
        if t is not None and (v[1] is None or v[1] == _i(buf[s + 6:s + 10])): use.add((v[0], t))
    return path, use


def _tasks(path, *extra):
    size = os.path.getsize(path)
    return [(path, off, min(CHUNK, size - off)) + extra for off in range(0, size, CHUNK)]


def _map(fn, tasks, workers):
    if workers > 1 and len(tasks) > 1:
        try:
            ctx = multiprocessing.get_context('fork')
            with ctx.Pool(min(workers, len(tasks))) as pool:
                return list(pool.imap_unordered(fn, tasks))
        except (ValueError, ImportError):
            pass
    return [fn(t) for t in tasks]


def read_all(files, workers=None, name_start=NAME_START, starts=NAME_LITERALS, cars=False):
    """Cluster / HUD parts of several (series, KIS.data path): {series: {logistic name: sorted [[kind code, 'SGBM number', 'major_minor_patch']]}}.
    The part names are those matching name_start (a bytes regex) that contain one of the byte strings `starts`.  Chunks of the files are read
    by several processes (workers, default: the number of processors).  With cars=True the result is (that, {series: {logistic name: sorted
    chassis codes}}): the chassis codes (G30, F54 ...) of the vehicle type keys the part's usage conditions name (docs/PSDZ.md, section 7)."""
    workers = workers or os.cpu_count() or 2
    paths = {series: path for series, path in files}
    tasks = [t for series, path in files for t in _tasks(path, name_start, starts)]
    lv = {p: {} for p in paths.values()}
    te = {p: {} for p in paths.values()}
    cond = {p: {} for p in paths.values()}
    typ = {p: {} for p in paths.values()}
    for path, l, t, c, y in _map(_pass1, tasks, workers):
        lv[path].update(l)
        te[path].update(t)
        cond[path].update(c)
        typ[path].update(y)
    tasks2 = []
    for series, path in files:
        if not lv[path] or not te[path]: continue
        lvb = {struct.pack('>i', k): v for k, v in lv[path].items()}
        teb = {struct.pack('>i', k): v for k, v in te[path].items()}
        common = os.path.commonprefix(list(lvb))
        _STATE[path] = (lvb, teb, re.compile(b'\x01' + re.escape(common) + b'.' * (4 - len(common)), re.S))
        tasks2 += _tasks(path)
    use = {p: collections.defaultdict(set) for p in paths.values()}
    try:
        for path, u in _map(_pass2, tasks2, workers):
            for name, unit in u: use[path][name].add(unit)
    finally:
        _STATE.clear()
    out = {}
    for series, path in files:
        out[series] = {name: sorted([w, nr, '%03d_%03d_%03d' % (a, b, c)] for w, nr, a, b, c in units) for name, units in use[path].items()}
    if not cars: return out
    universe = {c for p in paths.values() for c, _ in typ[p].values()}
    brands = collections.defaultdict(set)
    for p in paths.values():
        for c, b_ in typ[p].values():
            if b_: brands[b_].add(c)
    chassis = {}
    for series, path in files:
        by = collections.defaultdict(set)
        done = {}
        for name, _, cid in lv[path].values():
            if cid not in cond[path]: continue
            if cid not in done:
                try: done[cid] = condition_chassis(zlib.decompress(cond[path][cid]).decode('ascii'), {k: c for k, (c, _) in typ[path].items()}, universe, brands)
                except ValueError: done[cid] = None
            if done[cid]: by[name].update(done[cid])
        chassis[series] = {name: sorted(s) for name, s in by.items()}
    return out, chassis


def read_kis(path, name_start=NAME_START, starts=NAME_LITERALS):
    """Cluster / HUD parts of one KIS.data (see read_all), read in this process."""
    return read_all([('x', path)], workers=1, name_start=name_start, starts=starts)['x']


class FileIndex:
    """The unit files under <root>/swe: swe/<dir>/<prefix>_<number>.<ext>.<version> (docs/PSDZ.md section 2).  One directory listing per folder."""
    # which extension is *the* unit file for each file name prefix (the description .xml and the .bsw lie next to it)
    MAIN = ('bin', 'caf', 'fap')

    def __init__(self, root):
        self.root = root
        self.files = {}      # (prefix, number, version) -> path of the main file
        swe = os.path.join(root, 'swe')
        try:
            dirs = sorted(os.listdir(swe))
        except OSError:
            dirs = []
        for d in dirs:
            dp = os.path.join(swe, d)
            try:
                names = os.listdir(dp)
            except OSError:
                continue
            for fn in names:
                mm = re.match(r'^([a-z]+)_([0-9a-f]{8})\.([a-z]+)\.(\d{3}_\d{3}_\d{3})$', fn)
                if not mm or mm.group(3) not in self.MAIN: continue
                self.files[(mm.group(1), mm.group(2), mm.group(4))] = os.path.join(dp, fn)

    def find(self, kind, number, version):
        """Path of the unit's file, or None.  The kind is the file name prefix (swfl, btld, flsl, swfk, cafd, gwtb)."""
        return self.files.get((kind, number.lower(), version))
