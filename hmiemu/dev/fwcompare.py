#!/usr/bin/env python3
"""fwcompare.py arm|fr <old image> <new image> [--lookup <hex address>[=name] ...] [--strings] [--list-changed]: compares two versions of one firmware unit (developers).

What changed between two versions of a unit matters when a recipe holds addresses of the old one (docs/families/mini-f5x-hud.md section 9). The tool finds the functions
of both images, matches them and says what became of each one:

  arm   an ARM-mode image of the F-series cluster's graphics unit (23c8; capstone is needed): functions start at the APCS prologue `mov ip, sp; stmdb sp!, {..., fp, ip, lr, pc}`;
        application addresses are file offsets minus 0xB0000 (--base to change it).
  fr    a flat FR image (23cb, loaded at 0x40000; the GNU binutils objdump with the fr30 target is needed: OBJDUMP, else /opt/homebrew/opt/binutils/bin/objdump): functions end at `ret`.

Matching: every instruction is reduced to its mnemonic and operands with every number of three or more hex digits masked (addresses, branch targets, large constants),
a function is its list of these; functions whose lists are identical (and unique) are anchors, the longest in-order chain of anchors is kept, and between two anchors the
unmatched functions are paired by the similarity of their instruction triples (Jaccard, at least 0.35). Output: counts (identical / changed / removed / added), the common address
shifts, how the changed ones differ (operands only, i.e. data addresses and structure offsets moved; a few instructions; rewritten) and the largest changes.

--lookup <addr>[=name]  where an address of the old image is in the new one (identical / changed / not matched) and the address of the same place
--strings               text strings (6 or more printable characters) that were added and removed
--list-changed          every function whose instructions (not only operands) changed
Developer tool: nothing in the app uses it."""
import argparse
import bisect
import collections
import hashlib
import os
import re
import shutil
import struct
import subprocess
import sys

HEX = re.compile(r'0x[0-9a-fA-F]{3,}')
NUM = re.compile(r'#(-?\d{3,})')


def norm(text):
    return NUM.sub('#N', HEX.sub('X', text.split(';')[0].strip()))


# ---- the two instruction sets ---------------------------------------------------------------------------------------------------------------

def arm_functions(path, base=0xB0000):
    from capstone import Cs, CS_ARCH_ARM, CS_MODE_ARM
    md = Cs(CS_ARCH_ARM, CS_MODE_ARM)
    d = open(path, 'rb').read(); n = len(d) // 4
    ws = struct.unpack('<%dI' % n, d[:n * 4])
    starts = [i for i in range(base // 4, n - 2) if ws[i] == 0xE1A0C00D and (ws[i + 1] >> 16) == 0xE92D and (ws[i + 1] & 0xD800) == 0xD800]
    out = []
    for k, s in enumerate(starts):
        e = min(starts[k + 1] if k + 1 < len(starts) else n, s + 20000)
        out.append(dict(addr=s * 4 - base, body=[norm(i.mnemonic + ' ' + i.op_str) for i in md.disasm(d[s * 4:e * 4], s * 4 - base)]))
    return out


FR_LINE = re.compile(r'^\s*([0-9a-f]+):\t([0-9a-f ]+?)\s*\t(.*)$')


def fr_functions(path, base=0x40000):
    objdump = os.environ.get('OBJDUMP') or ('/opt/homebrew/opt/binutils/bin/objdump' if os.path.exists('/opt/homebrew/opt/binutils/bin/objdump') else shutil.which('objdump'))
    if not objdump: raise SystemExit('the GNU binutils objdump with the fr30 target is needed (set OBJDUMP)')
    p = subprocess.run([objdump, '-D', '-b', 'binary', '-m', 'fr30', '-EB', '--adjust-vma=0x%X' % base, path], capture_output=True, text=True, errors='replace')
    if p.returncode or 'fr30' in p.stderr.lower() and 'unknown' in p.stderr.lower(): raise SystemExit('objdump cannot disassemble for fr30: %s' % p.stderr[:200])
    out = []; cur = []; pending = 0
    for ln in p.stdout.splitlines():
        m = FR_LINE.match(ln)
        if not m or not m.group(3).strip(): continue
        a, txt = int(m.group(1), 16), m.group(3).strip(); mn = txt.split()[0]
        cur.append((a, norm(txt)))
        if pending:
            pending -= 1
            if not pending: out.append(cur); cur = []
        elif mn in ('ret', 'ret:d'):
            if mn == 'ret:d': pending = 1
            else: out.append(cur); cur = []
    if cur: out.append(cur)
    return [dict(addr=f[0][0], body=[t for _, t in f]) for f in out]


# ---- matching --------------------------------------------------------------------------------------------------------------------------------

def _tri(body):
    return set(zip(body, body[1:], body[2:])) if len(body) > 2 else set(body)


def _jac(a, b):
    return 1.0 if not a and not b else len(a & b) / max(1, len(a | b))


def match(old, new, min_similarity=0.35, window=10):
    """{'chain': [(i, j)] identical bodies in order, 'mod': [(i, j, similarity)], 'removed': [i], 'added': [j]}"""
    for f in old + new: f['h'] = hashlib.md5('\n'.join(f['body']).encode()).hexdigest()
    co = collections.Counter(f['h'] for f in old); cn = collections.Counter(f['h'] for f in new)
    pos = collections.defaultdict(list)
    for j, f in enumerate(new): pos[f['h']].append(j)
    pairs = sorted((i, pos[f['h']][0]) for i, f in enumerate(old) if len(f['body']) >= 4 and co[f['h']] == 1 and cn[f['h']] == 1)
    tails, idx, prev = [], [], [-1] * len(pairs)                 # the longest increasing run of new indices: the anchors in order
    for k, (_, j) in enumerate(pairs):
        p = bisect.bisect_left(tails, j)
        if p == len(tails): tails.append(j); idx.append(k)
        else: tails[p] = j; idx[p] = k
        prev[k] = idx[p - 1] if p else -1
    chain = []; k = idx[-1] if idx else -1
    while k != -1: chain.append(pairs[k]); k = prev[k]
    chain.reverse()
    used_o = {i for i, _ in chain}; used_n = {j for _, j in chain}; mod = []
    anchors = [(-1, -1)] + chain + [(len(old), len(new))]
    for (i0, j0), (i1, j1) in zip(anchors, anchors[1:]):
        N = list(range(j0 + 1, j1)); nj = 0
        for i in range(i0 + 1, i1):
            if not N: break
            to = _tri(old[i]['body']); best = None
            for j in N[nj:nj + window]:
                if j in used_n: continue
                if 't' not in new[j]: new[j]['t'] = _tri(new[j]['body'])
                r = _jac(to, new[j]['t'])
                if best is None or r > best[0]: best = (r, j)
            if best and best[0] >= min_similarity:
                mod.append((i, best[1], best[0])); used_n.add(best[1]); used_o.add(i); nj = N.index(best[1]) + 1
    return dict(chain=chain, mod=mod, removed=[i for i in range(len(old)) if i not in used_o], added=[j for j in range(len(new)) if j not in used_n])


def _mnemonics(body):
    return [x.split()[0] for x in body]


def classify(old, new, m):
    c = collections.Counter(); edits = []
    import difflib
    for i, j, _ in m['mod']:
        a, b = old[i]['body'], new[j]['body']
        if _mnemonics(a) == _mnemonics(b): c['operands only (the same instructions: data addresses and structure offsets moved)'] += 1; continue
        ch = sum(max(a2 - a1, b2 - b1) for t, a1, a2, b1, b2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes() if t != 'equal') if len(a) < 1500 else 10 ** 6
        c['a few instructions (up to 4)' if ch <= 4 else 'edited (5 to 20)' if ch <= 20 else 'rewritten (more than 20)'] += 1
        edits.append((ch, i, j))
    return c, sorted(edits, reverse=True)


def lookup(old, new, m, addr):
    """(status, new address, old function, new function) of an address of the old image"""
    oa = [f['addr'] for f in old]
    i = bisect.bisect_right(oa, addr) - 1
    if i < 0: return 'before the first function', None, None, None
    chain = dict(m['chain']); mod = {i_: j for i_, j, _ in m['mod']}; off = addr - old[i]['addr']
    if i in chain: j = chain[i]; return 'identical', new[j]['addr'] + off, old[i], new[j]
    if i in mod: j = mod[i]; return 'changed', new[j]['addr'] + off, old[i], new[j]
    return 'not matched', None, old[i], None


def strings(path, minlen=6):
    return set(x.group().decode('latin-1') for x in re.finditer(rb'[\x20-\x7e]{%d,}' % minlen, open(path, 'rb').read()))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('kind', choices=['arm', 'fr']); ap.add_argument('old'); ap.add_argument('new')
    ap.add_argument('--lookup', nargs='*', default=[], metavar='ADDR[=NAME]'); ap.add_argument('--strings', action='store_true'); ap.add_argument('--list-changed', action='store_true')
    ap.add_argument('--base', type=lambda x: int(x, 16), default=None, help='arm: file offset - address (default B0000); fr: load address (default 40000)')
    a = ap.parse_args(argv)
    load = arm_functions if a.kind == 'arm' else fr_functions
    kw = {} if a.base is None else dict(base=a.base)
    old, new = load(a.old, **kw), load(a.new, **kw)
    m = match(old, new)
    same = sum(1 for i, j in m['chain'] if old[i]['addr'] == new[j]['addr'])
    print('%s: %d functions in the old image, %d in the new' % (a.kind, len(old), len(new)))
    print('identical %d (at the same address: %d), changed %d, removed %d, added %d' % (len(m['chain']), same, len(m['mod']), len(m['removed']), len(m['added'])))
    sh = collections.Counter(new[j]['addr'] - old[i]['addr'] for i, j in m['chain'])
    print('common shifts of identical functions: ' + ', '.join('%s0x%x (%d)' % ('+' if k >= 0 else '-', abs(k), v) for k, v in sh.most_common(8)))
    c, edits = classify(old, new, m)
    print('how the changed functions differ:'); [print('  %5d  %s' % (v, k)) for k, v in c.most_common()]
    print('largest edits (old -> new address, instructions):', ', '.join('%x -> %x (%d -> %d)' % (old[i]['addr'], new[j]['addr'], len(old[i]['body']), len(new[j]['body'])) for ch, i, j in edits[:8] if ch < 10 ** 6))
    for spec in a.lookup:
        addr, _, name = spec.partition('=')
        st, na, fo, fn = lookup(old, new, m, int(addr, 16))
        print('%-10s %-14s %-12s -> %s' % (addr, name, st, ('%x' % na) if na is not None else '-'))
    if a.list_changed:
        for ch, i, j in edits: print('  %x -> %x  %d -> %d instructions' % (old[i]['addr'], new[j]['addr'], len(old[i]['body']), len(new[j]['body'])))
    if a.strings:
        so, sn = strings(a.old), strings(a.new)
        for lab, L in (('added', sn - so), ('removed', so - sn)):
            print('%s strings: %d' % (lab, len(L)))
            for s in sorted(L)[:200]: print('  ' + s[:120])
    return 0


if __name__ == '__main__':
    sys.exit(main())
