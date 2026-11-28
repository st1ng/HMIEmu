#!/usr/bin/env python3
"""vivrender.py <trace> <out dir> [options]: carries out a recorded Vivante GPU command stream in software and saves what
the GPU would have put into the display buffers as PNG files.

The trace comes from QEMU's "minidig" board (boards/qemu/minidig.c, MINIDIG_GPUTRACE=<prefix>, file <prefix>.gpu3d):
the states the driver loads, the draw commands, and the memory each draw reads (vertex and index streams, textures).
This program keeps the states, runs the vertex and fragment shaders (Vivante's own instruction set, on numpy arrays),
rasterises the triangles, blends into its own copy of the render targets and performs the "resolve" copies; every resolve
into a linear buffer that is at least --min-height rows high is a picture for the display.

Options:
  --dis            list every shader pair once (disassembly) and what each draw uses
  --every N        save only every Nth display picture (the last one is always saved)
  --min-height H   resolves lower than this are not saved (default 100)
  --linear-tex     textures are stored row by row (default: in 4 x 4 pixel tiles, rows padded to 16 pixels)
  --nocull         ignore the face culling state
  --rot            also save a copy turned by 90 degrees (name ends in r)
  --tail N         draw only the last N display pictures (fast; right when every picture is drawn anew)
  --flip           save the pictures upside down (the G30 Mid's displays are scanned that way)
  --limit N        stop after N draws
  --gpu            draw on this computer's graphics processor (vivgl.py: the shaders are turned into GLSL; macOS only)

With --gpu the whole G30 trace (13,471 draws) takes about 2 s instead of minutes.

Known limits: no depth or stencil test (reported when a draw asks for one), no mip levels (level 0 is used), no anti-
aliasing, loops in shaders are not supported (subroutines are: `call` and `ret`), compressed textures are shown as grey.
"""
import struct, sys, os, zlib
import numpy as np

OPS = {0: 'nop', 1: 'add', 2: 'mad', 3: 'mul', 4: 'dst', 5: 'dp3', 6: 'dp4', 7: 'dsx', 8: 'dsy', 9: 'mov', 0xA: 'movar', 0xB: 'movaf',
       0xC: 'rcp', 0xD: 'rsq', 0xE: 'litp', 0xF: 'select', 0x10: 'set', 0x11: 'exp', 0x12: 'log', 0x13: 'frc', 0x14: 'call', 0x15: 'ret',
       0x16: 'branch', 0x17: 'texkill', 0x18: 'texld', 0x19: 'texldb', 0x1A: 'texldd', 0x1B: 'texldl', 0x1C: 'texldpcf', 0x21: 'sqrt',
       0x22: 'sin', 0x23: 'cos', 0x25: 'floor', 0x26: 'ceil', 0x27: 'sign', 0x29: 'atan?', 0x2A: 'acos?', 0x2B: 'asin?'}
CONDS = ['', '.gt', '.lt', '.ge', '.le', '.eq', '.ne', '.and', '.or', '.xor', '.not', '.nz', '.gez', '.gz', '.lez', '.lz']


def decode(w):
    """one 128-bit instruction -> dict"""
    w0, w1, w2, w3 = w
    i = dict(op=(w0 & 0x3F) | ((w2 >> 16) & 1) << 6, cond=(w0 >> 6) & 0x1F, sat=(w0 >> 11) & 1, dst_use=(w0 >> 12) & 1,
             dst_amode=(w0 >> 13) & 7, dst=(w0 >> 16) & 0x7F, mask=(w0 >> 23) & 0xF, tex=(w0 >> 27) & 0x1F,
             tex_swiz=(w1 >> 3) & 0xFF, imm=(w3 >> 7) & 0x3FFF, src=[])
    i['src'].append(dict(use=(w1 >> 11) & 1, reg=(w1 >> 12) & 0x1FF, swiz=(w1 >> 22) & 0xFF, neg=(w1 >> 30) & 1, abs=(w1 >> 31) & 1,
                         amode=w2 & 7, rg=(w2 >> 3) & 7))
    i['src'].append(dict(use=(w2 >> 6) & 1, reg=(w2 >> 7) & 0x1FF, swiz=(w2 >> 17) & 0xFF, neg=(w2 >> 25) & 1, abs=(w2 >> 26) & 1,
                         amode=(w2 >> 27) & 7, rg=w3 & 7))
    i['src'].append(dict(use=(w3 >> 3) & 1, reg=(w3 >> 4) & 0x1FF, swiz=(w3 >> 14) & 0xFF, neg=(w3 >> 22) & 1, abs=(w3 >> 23) & 1,
                         amode=(w3 >> 25) & 7, rg=(w3 >> 28) & 7))
    return i


def swz(s): return ''.join('xyzw'[(s >> 2 * k) & 3] for k in range(4))


def dis(i):
    t = OPS.get(i['op'], 'op%02x' % i['op']) + CONDS[i['cond'] & 15] + ('.sat' if i['sat'] else '')
    a = []
    if i['dst_use']: a.append('t%d.%s' % (i['dst'], ''.join(c for k, c in enumerate('xyzw') if i['mask'] >> k & 1)))
    if i['op'] in (0x18, 0x19, 0x1A, 0x1B, 0x1C): a.append('tex%d.%s' % (i['tex'], swz(i['tex_swiz'])))
    for s in i['src']:
        if s['use']:
            n = ('t%d' if s['rg'] == 0 else 'u%d' if s['rg'] in (2, 3) else 'g%d_' % s['rg'] + '%d') % s['reg']
            n += '.' + swz(s['swiz'])
            if s['abs']: n = '|%s|' % n
            if s['neg']: n = '-' + n
            if s['amode']: n += '[a%d]' % s['amode']
            a.append(n)
    if i['op'] in (0x14, 0x16): a.append('-> %d' % i['imm'])
    return '%-12s %s' % (t, ', '.join(a))


def cond(c, a, b):
    c &= 15
    if c == 0: return np.ones(a.shape, bool)
    if c == 1: return a > b
    if c == 2: return a < b
    if c == 3: return a >= b
    if c == 4: return a <= b
    if c == 5: return a == b
    if c == 6: return a != b
    if c == 0xB: return a != 0
    if c == 0xC: return a >= 0
    if c == 0xD: return a > 0
    if c == 0xE: return a <= 0
    if c == 0xF: return a < 0
    if c == 0xA: return a == 0
    raise SystemExit('condition %x not supported' % c)


def target(imm, start):
    """the instruction a branch goes to: the number in the instruction counts from the start of the program when it is smaller than the
    start (a pixel program placed at instruction 484 branches to 4, 23, ...); a vertex program starts at 0, where the two readings agree"""
    return imm + start if imm < start else imm


DONE = 1 << 30            # a `skip` value past every instruction: the rest of the program (or of a subroutine) is not carried out
MAX_SUB = 512             # a subroutine without a `ret` within this many instructions is refused


class Code:
    """the decoded instructions by their number, read when asked for: a program's own range is start..end, but a `call` leaves it (the
    subroutines lie after the last instruction of the program)"""
    def __init__(s, get): s.get = get; s.d = {}
    def __getitem__(s, pc):
        if pc not in s.d: s.d[pc] = s.get(pc)
        return s.d[pc]


def sub_end(code, first):
    """the last instruction of the subroutine that starts at `first`: its last `ret` that no forward branch of the subroutine jumps over"""
    far = first
    for pc in range(first, first + MAX_SUB):
        i = code[pc]
        if i['op'] == 0x16: far = max(far, target(i['imm'], 0))
        if i['op'] == 0x15 and pc >= far: return pc
    raise SystemExit('subroutine at %d has no end within %d instructions' % (first, MAX_SUB))


def reach(code, start, end, seen=None):
    """every instruction number a program start..end can carry out, the subroutines it calls included, sorted (what a cache of
    translated programs has to compare)"""
    base = start if seen is None else 0          # the targets of the program's own range count from its start, a subroutine's are absolute
    seen = set() if seen is None else seen
    for pc in range(start, end + 1):
        if pc in seen: continue
        seen.add(pc); i = code[pc]
        if i['op'] == 0x14:
            t = target(i['imm'], base)
            if t not in seen: reach(code, t, sub_end(code, t), seen)
    return sorted(seen)


def run_shader(code, start, end, temps, uni, tex=None, kill=None):
    """code: list of decoded instructions (index = pc); temps: (N, 64, 4) float32; uni(reg) -> 4 floats; tex(id, uv) -> (N,4)"""
    n = temps.shape[0]; skip = np.zeros(n, np.int32); pc = start; areg = np.zeros((n, 4), np.int64); rows = np.arange(n)
    stack = []                      # calls under way: (instruction to go on with, the caller's skip, the last instruction of the caller's range)
    with np.errstate(all='ignore'):
        while pc <= end:
            i = code[pc]; op = i['op']; act = skip <= pc
            if op == 0x14:          # call: the rows that are not skipped run the subroutine, the others pass over it
                if act.any():
                    t = target(i['imm'], start if not stack else 0)
                    if len(stack) > 8: raise SystemExit('calls nested too deep at %d' % pc)
                    stack.append((pc + 1, skip, end)); skip = np.where(act, 0, DONE).astype(np.int32); pc = t; end = sub_end(code, t)
                    continue
                pc += 1; continue
            if op == 0x15:          # ret: back to the caller; outside a subroutine the program ends
                skip = np.where(act, DONE, skip).astype(np.int32)
                if stack and (pc == end or (skip == DONE).all()): pc, skip, end = stack.pop(); continue
                pc += 1; continue
            def src(k):
                s = i['src'][k]
                if not s['use']: return np.zeros((n, 4), np.float32)
                if s['amode'] and s['rg'] == 0: v = temps[rows, np.clip(s['reg'] + areg[:, s['amode'] - 1], 0, 63), :]   # t[reg + a0.x/y/z/w]
                elif s['amode']: v = np.stack([uni(int(r)) for r in s['reg'] + areg[:, s['amode'] - 1]])
                else: v = temps[:, s['reg'] & 63, :] if s['rg'] == 0 else np.broadcast_to(uni(s['reg']), (n, 4))
                v = v[:, [(s['swiz'] >> 2 * j) & 3 for j in range(4)]]
                if s['abs']: v = np.abs(v)
                if s['neg']: v = -v
                return v
            r = None
            used = [k for k in range(3) if i['src'][k]['use']]        # the operands are the used source slots, in order
            A = lambda: src(used[0]) if len(used) > 0 else np.zeros((n, 4), np.float32)
            B = lambda: src(used[1]) if len(used) > 1 else np.zeros((n, 4), np.float32)
            C = lambda: src(used[2]) if len(used) > 2 else np.zeros((n, 4), np.float32)
            if op == 0: pass
            elif op == 1: r = A() + B()
            elif op == 2: r = A() * B() + C()
            elif op == 3: r = A() * B()
            elif op == 5: r = np.repeat((A()[:, :3] * B()[:, :3]).sum(1, keepdims=True), 4, 1)
            elif op == 6: r = np.repeat((A() * B()).sum(1, keepdims=True), 4, 1)
            elif op == 9: r = A()
            elif op == 0xA or op == 0xB:                              # to the address register
                a = np.floor(A()).astype(np.int64)
                for j in range(4):
                    if i['mask'] >> j & 1: areg[:, j] = np.where(act, a[:, j], areg[:, j])
            elif op == 0xC: r = 1.0 / A()
            elif op == 0xD: r = 1.0 / np.sqrt(A())
            elif op == 0xF: a = A(); b = B(); r = np.where(cond(i['cond'], a, b), b, C())
            elif op == 0x10: r = cond(i['cond'], A(), B()).astype(np.float32)
            elif op == 0x11: r = np.exp2(A())
            elif op == 0x12: r = np.log2(A())
            elif op == 0x13: a = A(); r = a - np.floor(a)
            elif op == 0x21: r = np.sqrt(A())
            elif op == 0x22: r = np.sin(A())
            elif op == 0x23: r = np.cos(A())
            elif op == 0x25: r = np.floor(A())
            elif op == 0x26: r = np.ceil(A())
            elif op == 0x27: r = np.sign(A())
            elif op == 7 or op == 8: r = np.zeros((n, 4), np.float32)
            elif op == 0x16:
                tgt = target(i['imm'], start if not stack else 0)
                if tgt <= pc: raise SystemExit('backward branch at %d (loop) not supported' % pc)
                c = cond(i['cond'], A(), B())[:, 0] if i['cond'] & 15 else np.ones(n, bool)
                skip = np.where(act & c, tgt, skip)
            elif op == 0x17:
                c = cond(i['cond'], A(), B()).any(1) if i['cond'] & 15 else np.ones(n, bool)
                if kill is not None: kill |= act & c
            elif op in (0x18, 0x19, 0x1B):
                v = tex(i['tex'], A()); r = v[:, [(i['tex_swiz'] >> 2 * j) & 3 for j in range(4)]]
            else: raise SystemExit('instruction not supported: %s' % dis(i))
            if r is not None and i['dst_use']:
                if i['sat']: r = np.clip(r, 0, 1)
                for j in range(4):
                    if i['mask'] >> j & 1:
                        temps[:, i['dst'] & 63, j] = np.where(act, r[:, j], temps[:, i['dst'] & 63, j])
            pc += 1


def untile(b, w, h, bpp, linear):
    w4 = (w + 15) & ~15; h4 = (h + 3) & ~3                              # the rows are padded to a multiple of 16 pixels
    if linear:
        a = np.frombuffer(b[:w * h * bpp], np.uint8)
        return a.reshape(h, w, bpp) if a.size == w * h * bpp else None
    a = np.frombuffer(b[:w4 * h4 * bpp], np.uint8)
    if a.size != w4 * h4 * bpp: return None
    return a.reshape(h4 // 4, w4 // 4, 4, 4, bpp).transpose(0, 2, 1, 3, 4).reshape(h4, w4, bpp)[:h, :w]


def tex_rgba(b, w, h, fmt, linear):
    """texture memory -> (h, w, 4) float32 r g b a"""
    if fmt in (14, 15):                                             # packed YUV 4:2:2, two bytes a pixel, stored line by line (video pictures): 14 = Y U Y V, 15 = U Y V Y
        if len(b) < w * h * 2 or w & 1: return None
        q = np.frombuffer(b, np.uint8, w * h * 2).reshape(h, w // 2, 4).astype(np.float32)
        y = (q[..., (0, 2)] if fmt == 14 else q[..., (1, 3)]).reshape(h, w) - 16.0
        u = np.repeat(q[..., 1 if fmt == 14 else 0], 2, axis=1) - 128.0; v = np.repeat(q[..., 3 if fmt == 14 else 2], 2, axis=1) - 128.0
        o = np.ones((h, w, 4), np.float32)
        o[..., 0] = 1.164 * y + 1.596 * v; o[..., 1] = 1.164 * y - 0.392 * u - 0.813 * v; o[..., 2] = 1.164 * y + 2.017 * u
        o[..., :3] = np.clip(o[..., :3] / 255.0, 0, 1); return o
    bpp = {1: 1, 2: 1, 3: 1, 4: 2, 5: 2, 6: 2, 7: 4, 8: 4, 9: 4, 10: 4, 11: 2, 12: 2, 13: 2}.get(fmt)
    if bpp is None: return None
    a = untile(b, w, h, bpp, linear)
    if a is None: return None
    o = np.ones((h, w, 4), np.float32)
    if fmt == 1: o[..., :3] = 0; o[..., 3] = a[..., 0] / 255.0
    elif fmt == 2: o[..., :3] = a[..., :1] / 255.0
    elif fmt == 3: o[...] = a[..., :1] / 255.0
    elif fmt == 4: o[..., :3] = a[..., :1] / 255.0; o[..., 3] = a[..., 1] / 255.0
    elif fmt in (7, 8): o[..., 0] = a[..., 2] / 255.0; o[..., 1] = a[..., 1] / 255.0; o[..., 2] = a[..., 0] / 255.0; o[..., 3] = a[..., 3] / 255.0 if fmt == 7 else 1
    elif fmt in (9, 10): o[..., :3] = a[..., :3] / 255.0; o[..., 3] = a[..., 3] / 255.0 if fmt == 9 else 1
    else:
        v = a[..., 0].astype(np.uint32) | a[..., 1].astype(np.uint32) << 8
        if fmt == 11: o[..., 0] = (v >> 11) / 31.0; o[..., 1] = (v >> 5 & 63) / 63.0; o[..., 2] = (v & 31) / 31.0
        elif fmt in (5, 6): o[..., 0] = (v >> 8 & 15) / 15.0; o[..., 1] = (v >> 4 & 15) / 15.0; o[..., 2] = (v & 15) / 15.0; o[..., 3] = (v >> 12) / 15.0 if fmt == 5 else 1
        else: o[..., 0] = (v >> 10 & 31) / 31.0; o[..., 1] = (v >> 5 & 31) / 31.0; o[..., 2] = (v & 31) / 31.0; o[..., 3] = (v >> 15) if fmt == 12 else 1
    return o


def blend_factor(f, s, d, const):
    one = np.ones_like(s)
    if f == 0: return one * 0
    if f == 1: return one
    if f == 2: return s
    if f == 3: return 1 - s
    if f == 4: return s[:, 3:4] * one
    if f == 5: return (1 - s[:, 3:4]) * one
    if f == 6: return d[:, 3:4] * one
    if f == 7: return (1 - d[:, 3:4]) * one
    if f == 8: return d
    if f == 9: return 1 - d
    if f == 10: m = np.minimum(s[:, 3:4], 1 - d[:, 3:4]) * one; m[:, 3] = 1; return m
    if f == 13: return one * const
    if f == 14: return 1 - one * const
    if f == 15: return one * const[3]
    if f == 16: return 1 - one * const[3]
    return one


class Gpu:
    def __init__(s, opt):
        s.st = np.zeros(0x10000, np.uint32); s.fx = np.zeros(0x10000, bool); s.mem = {}; s.surf = {}; s.opt = opt
        s.texcache = {}; s.ndraw = 0; s.nframe = 0; s.seen = set(); s.code = {}; s.codever = 0; s.warn = set(); s.last = None; s.lastby = {}; s.saved = 0; s.skip = False; s.tsclr = set()

    def S(s, a): return int(s.st[a >> 2])

    def F(s, a):
        v = int(s.st[a >> 2])
        if s.fx[a >> 2]: return (v - (1 << 32) if v & 0x80000000 else v) / 65536.0
        return struct.unpack('<f', struct.pack('<I', v))[0]

    def warn1(s, t):
        if t not in s.warn: s.warn.add(t); print('note:', t)

    def read(s, a, n):
        if a in s.mem and len(s.mem[a]) >= n: return s.mem[a][:n]
        for b, d in s.mem.items():
            if b <= a and a + n <= b + len(d): return d[a - b:a - b + n]
        return None

    def surface(s, a, w, h=None):
        """the program's own copy of a render target at GPU address a: (rows, w, 4) float32 r g b a"""
        f = s.surf.get(a)
        if f is None or f.shape[1] != w: f = s.surf[a] = np.zeros((max(h or 0, 64), w, 4), np.float32)
        if h and f.shape[0] < h: f = s.surf[a] = np.concatenate([f, np.zeros((h - f.shape[0], w, 4), np.float32)])
        return f

    # ---- states ----
    def load(s, a, vals, fixp):
        for k, v in enumerate(vals):
            i = (a + k) & 0xFFFF; s.st[i] = v; s.fx[i] = fixp
            if 0x3000 <= i < 0x3800: s.codever += 1
            if i == 0x580 and v == 0xBADABEEB: s.resolve()

    def color_base(s): return s.S(0x1460) or s.S(0x1430)

    def ts_cleared(s):
        """before a draw: tile status buffers cleared since the last one (resolve() could not tell whose they are - the i.MX6
        driver names them there by another address, 10000000h lower, than in the tile status registers) -> (the colour value
        when the colour buffer counts as cleared by that, else None; whether the depth buffer does)"""
        if not s.tsclr: return None, False
        col = None; dep = False; c = s.S(0x1658) & 0x0FFFFFFF; d = s.S(0x1664) & 0x0FFFFFFF
        if c in s.tsclr: s.tsclr.discard(c); col = s.S(0x1660)
        if d in s.tsclr: s.tsclr.discard(d); dep = True
        return col, dep

    def resolve(s):
        if s.S(0x1678) & 1: return                                   # the YUV 4:2:0 tiler's job (a video picture into a texture): done by the board, in the texture's memory
        cfg = s.S(0x1604); clr = s.S(0x163C); win = s.S(0x1620); w = win & 0xFFFF; h = win >> 16
        sst = s.S(0x160C); dstr = s.S(0x1614); multi = sst >> 30 & 1
        src = s.S(0x16C0) or s.S(0x1608); dst = s.S(0x16E0) or s.S(0x1610)
        if clr >> 16 & 3:                                             # clear
            if dst and dst == s.S(0x1658):                            # ... of the tile status: the colour buffer counts as cleared
                v = s.S(0x1660); f = s.surface(s.S(0x165C), max(s.S(0x1434) & 0x3FFFF, 4) // 4)
                f[...] = [(v >> 16 & 255) / 255.0, (v >> 8 & 255) / 255.0, (v & 255) / 255.0, (v >> 24) / 255.0]
            elif dst in s.surf:
                v = s.S(0x1640); s.surf[dst][:h, :w] = [(v >> 16 & 255) / 255.0, (v >> 8 & 255) / 255.0, (v & 255) / 255.0, (v >> 24) / 255.0]
            elif dst: s.tsclr.add(dst & 0x0FFFFFFF)                   # a tile status not known yet, or named by its other address
            return
        if src not in s.surf: return
        if multi and (s.S(0x1704) >> 16): h += s.S(0x1704) >> 16      # two pixel pipes, each does its part of the rows
        f = s.surf[src]; pic = f[:h, :w]
        if pic.shape[0] < h: pic = np.concatenate([pic, np.zeros((h - pic.shape[0], pic.shape[1], 4), np.float32)])
        if cfg >> 14 & 1 or dstr >> 31:                               # into another GPU surface (a texture to be)
            d = s.surface(dst, max((dstr & 0x3FFFF) // 16, w), h); d[:h, :w] = pic; return
        s.surf[dst] = pic.copy(); s.last = pic
        if h >= s.opt['min_height']:
            s.nframe += 1
            s.lastby[(pic.shape[1], pic.shape[0])] = pic
            if s.nframe % s.opt['every'] == 0: s.save(pic, 'frame%04d' % s.nframe)

    def save(s, pic, name):
        from PIL import Image
        a = (np.clip(pic[..., :3], 0, 1) * 255 + 0.5).astype(np.uint8)
        if s.opt['flip']: a = a[::-1]
        im = Image.fromarray(np.ascontiguousarray(a), 'RGB')
        im.save(os.path.join(s.opt['out'], name + '.png')); s.saved += 1
        if s.opt['rot']: im.transpose(Image.ROTATE_90).save(os.path.join(s.opt['out'], name + 'r.png'))

    # ---- shaders ----
    def shader(s, pc):
        key = (s.codever, pc)
        if key not in s.code:
            if len(s.code) > 4096: s.code.clear()
            s.code[key] = decode([int(x) for x in s.st[0x3000 + 4 * pc:0x3004 + 4 * pc]])
        return s.code[key]

    def uni(s, base):
        def f(reg):
            return np.frombuffer(s.st[(base >> 2) + 4 * reg:(base >> 2) + 4 * reg + 4].tobytes(), np.float32)
        return f

    def sample(s, unit, uv):
        cfg = s.S(0x2000 + 4 * unit); size = s.S(0x2040 + 4 * unit); w = size & 0xFFFF; h = size >> 16; addr = s.S(0x2400 + 4 * unit)
        n = uv.shape[0]
        if not (cfg & 7) or not w or not h: return np.zeros((n, 4), np.float32)
        fmt = cfg >> 13 & 0x1F
        if addr in s.surf: t = s.surf[addr][:h, :w]
        else:
            bpp = {1: 1, 2: 1, 3: 1, 4: 2, 5: 2, 6: 2, 11: 2, 12: 2, 13: 2}.get(fmt, 4)
            b = s.read(addr, ((w + 15) & ~15) * ((h + 3) & ~3) * bpp)
            key = (addr, w, h, fmt | cfg >> 20 << 8, zlib.crc32(b) if b else 0); t = s.texcache.get(key)
            if t is None:
                t = tex_rgba(b, w, h, fmt, s.opt['linear_tex'] or cfg >> 20 & 3 == 3) if b else None   # addressing mode 3: stored line by line (the video input's buffer)
                if t is None: s.warn1('texture format %d (%d x %d at %08x) not decoded' % (fmt, w, h, addr)); t = np.full((h, w, 4), 0.5, np.float32)
                if len(s.texcache) > 400: s.texcache.clear()
                s.texcache[key] = t
        if t.shape[0] < h or t.shape[1] < w: return np.zeros((n, 4), np.float32)
        def wrap(c, m, size):
            if m == 0: return np.mod(c, size)
            if m == 1: c = np.mod(c, 2 * size); return np.where(c >= size, 2 * size - 1 - c, c)
            return np.clip(c, 0, size - 1)
        u = np.nan_to_num(uv[:, 0]) * w; v = np.nan_to_num(uv[:, 1]) * h; wu = cfg >> 3 & 3; wv = cfg >> 5 & 3
        if (cfg >> 11 & 3) == 2 or (cfg >> 7 & 3) == 2:               # linear
            u -= 0.5; v -= 0.5; x0 = np.floor(u); y0 = np.floor(v); fx = (u - x0)[:, None]; fy = (v - y0)[:, None]
            x0 = x0.astype(np.int64); y0 = y0.astype(np.int64)
            xa = wrap(x0, wu, w); xb = wrap(x0 + 1, wu, w); ya = wrap(y0, wv, h); yb = wrap(y0 + 1, wv, h)
            return (t[ya, xa] * (1 - fx) + t[ya, xb] * fx) * (1 - fy) + (t[yb, xa] * (1 - fx) + t[yb, xb] * fx) * fy
        return t[wrap(np.floor(v).astype(np.int64), wv, h), wrap(np.floor(u).astype(np.int64), wu, w)]

    # ---- draw ----
    def geometry(s, w):
        """draw command -> (primitive type, vertex numbers, the shader's start registers with the vertex inputs) or None"""
        op = w[0] >> 27
        if op == 4: s.warn1('2D draw commands are not carried out'); return
        if op == 0xC: ptype = w[0] >> 16 & 0xF; indexed = w[0] >> 20 & 1; nv = w[1] & 0xFFFFFF; start = w[2]; off = 0
        else:
            ptype = w[1] & 0xF; start = w[2]; cnt = w[3]; indexed = op == 6; off = w[4] if op == 6 else 0
            nv = cnt * 3 if ptype == 4 else cnt + 2 if ptype in (5, 6) else cnt * 2 if ptype == 2 else cnt + 1 if ptype == 3 else cnt
        if ptype not in (4, 5, 6): s.warn1('primitive type %d not drawn' % ptype); return
        if indexed:
            z = 1 << (s.S(0x648) & 3); b = s.read(s.S(0x644) + start * z, nv * z)
            if b is None: s.warn1('index data missing'); return
            idx = np.frombuffer(b, {1: np.uint8, 2: np.uint16, 4: np.uint32}[z]).astype(np.int64) + off
        else: idx = np.arange(start, start + nv, dtype=np.int64)
        if not len(idx): return
        vmax = int(idx.max()) + 1
        # vertex attributes
        nin = s.S(0x808) & 0xF; temps = np.zeros((vmax, 64, 4), np.float32); temps[:, :, 3] = 0
        for k in range(nin):
            e = s.S(0x600 + 4 * k); typ = e & 0xF; num = (e >> 12 & 3) or 4; stream = e >> 8 & 7; so = e >> 16 & 0xFF; norm = e >> 14 & 3
            base = s.S(0x680 + 4 * stream); stride = s.S(0x6A0 + 4 * stream) & 0xFF
            if not base: base = s.S(0x64C); stride = s.S(0x650) & 0xFF
            reg = s.S(0x820 + 4 * (k >> 2)) >> 8 * (k & 3) & 0x3F
            dt, sz = {8: ('<f4', 4), 0: ('i1', 1), 1: ('u1', 1), 2: ('<i2', 2), 3: ('<u2', 2), 4: ('<i4', 4), 5: ('<u4', 4), 0xB: ('<i4', 4), 9: ('<f2', 2)}.get(typ, (None, 0))
            b = s.read(base, vmax * stride) if stride and dt else None
            v = np.zeros((vmax, 4), np.float32); v[:, 3] = 1
            if b is None: s.warn1('vertex data missing or type %x not known (element %08x)' % (typ, e))
            else:
                raw = np.frombuffer(b, np.uint8).reshape(vmax, stride)[:, so:so + num * sz]
                a = np.ascontiguousarray(raw).view(dt).astype(np.float32).reshape(vmax, num)
                if typ == 0xB: a = a / 65536.0
                elif norm and typ in (0, 1, 2, 3): a = a / {0: 127.0, 1: 255.0, 2: 32767.0, 3: 65535.0}[typ]
                v[:, :num] = a
            temps[:, reg, :] = v
        return ptype, idx, temps

    def draw(s, w):
        s.ndraw += 1
        if s.skip:                                                    # not drawn: only keep a target for the resolve to find
            cb = s.color_base()
            if cb and cb not in s.surf: s.surface(cb, max(s.S(0x1434) & 0x3FFFF, 4) // 4)
            return
        geo = s.geometry(w)
        if geo is None: return
        ptype, idx, temps = geo; vmax = temps.shape[0]
        vr = s.S(0x85C); vstart = vr & 0xFFFF; vend = vr >> 16                # first and last instruction
        pr = s.S(0x101C); pstart = pr & 0xFFFF; pend = pr >> 16
        vcode = Code(s.shader); pcode = Code(s.shader)
        if s.opt['dis']:
            vpcs = reach(vcode, vstart, vend); ppcs = reach(pcode, pstart, pend)
            key = tuple(tuple(int(x) for x in s.st[0x3000 + 4 * pc:0x3004 + 4 * pc]) for pc in vpcs + ppcs)
            if key not in s.seen:
                s.seen.add(key); print('--- shaders first used by draw %d' % s.ndraw)
                for pc in vpcs: print('  vs %3d  %s' % (pc, dis(vcode[pc])))
                for pc in ppcs: print('  ps %3d  %s' % (pc, dis(pcode[pc])))
        run_shader(vcode, vstart, vend, temps, s.uni(0x5000))
        nout = s.S(0x804) & 0xF; outs = [s.S(0x810 + 4 * (k >> 2)) >> 8 * (k & 3) & 0x3F for k in range(max(nout, 1))]
        pos = temps[:, outs[0], :].astype(np.float64); var = temps[:, outs[1:], :] if len(outs) > 1 else np.zeros((vmax, 0, 4), np.float32)
        with np.errstate(all='ignore'):
            rw = 1.0 / pos[:, 3]
            sx = pos[:, 0] * rw * s.F(0xA00) + s.F(0xA0C); sy = pos[:, 1] * rw * s.F(0xA04) + s.F(0xA10)
        # target
        cb = s.color_base(); stride = s.S(0x1434) & 0x3FFFF
        if not cb or not stride: return
        tw = stride // 4; fixs = lambda a: int(round(s.F(a))) if s.fx[a >> 2] else s.S(a) >> 16
        x0c = max(0, fixs(0xC00)); y0c = max(0, fixs(0xC04)); x1c = min(tw, fixs(0xC08)); y1c = fixs(0xC0C)
        if x1c <= x0c or y1c <= y0c or y1c > 8192: x0c = 0; y0c = 0; x1c = tw; y1c = 4096
        fb = s.surface(cb, tw, min(y1c, 4096) if y1c < 4096 else None)
        v = s.ts_cleared()[0]
        if v is not None: fb[...] = [(v >> 16 & 255) / 255.0, (v >> 8 & 255) / 255.0, (v & 255) / 255.0, (v >> 24) / 255.0]
        y1c = min(y1c, fb.shape[0]) if y1c < 4096 else fb.shape[0]
        if (s.S(0x1400) & 3) and (s.S(0x1400) >> 8 & 7) != 7: s.warn1('depth test wanted (config %08x): not done' % s.S(0x1400))
        if s.S(0x141C) & 3: s.warn1('stencil test wanted: not done')
        acfg = s.S(0x1428); aop = s.S(0x1420); bc = s.S(0x1424)
        const = np.array([(bc >> 16 & 255) / 255.0, (bc >> 8 & 255) / 255.0, (bc & 255) / 255.0, (bc >> 24) / 255.0], np.float32)
        cull = 0 if s.opt['nocull'] else s.S(0xA34) >> 8 & 3
        comps = s.S(0x142C) >> 8 & 0xF; outreg = s.S(0x1004) & 0x3F; puni = s.uni(0x7000)
        if ptype == 4: tris = idx[:len(idx) // 3 * 3].reshape(-1, 3)
        elif ptype == 5: tris = np.array([[idx[k], idx[k + 1], idx[k + 2]] if k % 2 == 0 else [idx[k + 1], idx[k], idx[k + 2]] for k in range(len(idx) - 2)], np.int64).reshape(-1, 3)
        else: tris = np.array([[idx[0], idx[k + 1], idx[k + 2]] for k in range(len(idx) - 2)], np.int64).reshape(-1, 3)
        if s.opt['dis']:
            print('draw %d: %d triangles, target %08x %d wide, viewport scale %.1f %.1f offset %.1f %.1f, blend %08x, textures %s, x %.1f..%.1f y %.1f..%.1f' % (
                s.ndraw, len(tris), cb, tw, s.F(0xA00), s.F(0xA04), s.F(0xA0C), s.F(0xA10), acfg,
                ['%d:%dx%d fmt %d' % (u, s.S(0x2040 + 4 * u) & 0xFFFF, s.S(0x2040 + 4 * u) >> 16, s.S(0x2000 + 4 * u) >> 13 & 31) for u in range(12) if s.S(0x2000 + 4 * u) & 7],
                np.nanmin(sx[idx]), np.nanmax(sx[idx]), np.nanmin(sy[idx]), np.nanmax(sy[idx])))
        for a, b, c in tris:
            xs = sx[[a, b, c]]; ys = sy[[a, b, c]]
            if not (np.isfinite(xs).all() and np.isfinite(ys).all()) or (pos[[a, b, c], 3] <= 0).any(): continue
            area = (xs[1] - xs[0]) * (ys[2] - ys[0]) - (xs[2] - xs[0]) * (ys[1] - ys[0])
            if area == 0 or (cull == 1 and area > 0) or (cull == 2 and area < 0): continue
            bx0 = max(x0c, int(np.floor(xs.min()))); bx1 = min(x1c, int(np.ceil(xs.max())) + 1)
            by0 = max(y0c, int(np.floor(ys.min()))); by1 = min(y1c, int(np.ceil(ys.max())) + 1)
            if bx1 <= bx0 or by1 <= by0: continue
            gx, gy = np.meshgrid(np.arange(bx0, bx1) + 0.5, np.arange(by0, by1) + 0.5)
            w0 = ((xs[1] - gx) * (ys[2] - gy) - (xs[2] - gx) * (ys[1] - gy)) / area
            w1 = ((xs[2] - gx) * (ys[0] - gy) - (xs[0] - gx) * (ys[2] - gy)) / area
            w2 = 1 - w0 - w1; inside = (w0 >= 0) & (w1 >= 0) & (w2 >= 0)
            if not inside.any(): continue
            py, px = np.nonzero(inside); l0 = w0[py, px]; l1 = w1[py, px]; l2 = w2[py, px]; n = len(px)
            q = np.stack([l0 * rw[a], l1 * rw[b], l2 * rw[c]], 1); qs = q.sum(1, keepdims=True); q = (q / qs).astype(np.float32)
            t = np.zeros((n, 64, 4), np.float32)
            t[:, 0, 0] = px + bx0 + 0.5; t[:, 0, 1] = py + by0 + 0.5; t[:, 0, 3] = qs[:, 0]
            for k in range(var.shape[1]):
                t[:, 1 + k, :] = q[:, 0:1] * var[a, k] + q[:, 1:2] * var[b, k] + q[:, 2:3] * var[c, k]
            kill = np.zeros(n, bool)
            run_shader(pcode, pstart, pend, t, puni, s.sample, kill)
            col = np.clip(np.nan_to_num(t[:, outreg, :]), 0, 1)
            if aop & 1:                                               # alpha test
                ref = (aop >> 8 & 255) / 255.0; f = aop >> 4 & 7; al = col[:, 3]
                ok = [al < -1, al < ref, al == ref, al <= ref, al > ref, al != ref, al >= ref, al > -1][f]; kill |= ~ok
            Y = py + by0; X = px + bx0; d = fb[Y, X]
            if acfg & 1:
                sf = blend_factor(acfg >> 4 & 15, col, d, const); df = blend_factor(acfg >> 8 & 15, col, d, const)
                if acfg >> 16 & 1:
                    sa = blend_factor(acfg >> 20 & 15, col, d, const); da = blend_factor(acfg >> 24 & 15, col, d, const)
                    sf = np.concatenate([sf[:, :3], sa[:, 3:4]], 1); df = np.concatenate([df[:, :3], da[:, 3:4]], 1)
                eq = acfg >> 12 & 7
                res = col * sf + d * df if eq == 0 else col * sf - d * df if eq == 1 else d * df - col * sf if eq == 2 else np.minimum(col, d) if eq == 3 else np.maximum(col, d)
                res = np.clip(res, 0, 1)
            else: res = col
            if comps != 0xF:
                for j, bit in enumerate((1, 2, 4, 8)):                # colour mask: r g b a
                    if not comps & bit: res[:, j] = d[:, j]
            keep = ~kill; fb[Y[keep], X[keep]] = res[keep]


def main():
    a = sys.argv[1:]; opt = dict(dis=False, every=1, min_height=100, linear_tex=False, nocull=False, rot=False, flip=False, limit=0, tail=0, gpu=False); pos = []
    i = 0
    while i < len(a):
        if a[i] in ('--dis', '--linear-tex', '--nocull', '--rot', '--flip', '--gpu'): opt[a[i][2:].replace('-', '_')] = True; i += 1
        elif a[i] in ('--every', '--min-height', '--limit', '--tail'): opt[a[i][2:].replace('-', '_')] = int(a[i + 1]); i += 2
        else: pos.append(a[i]); i += 1
    if len(pos) < 2: raise SystemExit(__doc__)
    opt['out'] = pos[1]; os.makedirs(pos[1], exist_ok=True)
    d = open(pos[0], 'rb').read()
    make = Gpu
    if opt['gpu']:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import vivgl; make = vivgl.GlGpu
    def play(skip_until):
        o = 0; g = make(opt); g.skip = skip_until != 0
        while o + 9 <= len(d):
            k = d[o:o + 1]; x, n = struct.unpack_from('<II', d, o + 1); o += 9
            if k == b'S':
                fixp = n >> 31; n &= 0x7FFFFFFF
                if o + 4 * n > len(d): break
                g.load(x, struct.unpack_from('<%dI' % n, d, o), bool(fixp)); o += 4 * n
            elif k == b'M':
                if o + n > len(d): break
                g.mem[x] = d[o:o + n]; o += n
            elif k == b'D':
                if o + 4 * n > len(d): break
                g.skip = g.nframe < skip_until; g.draw(struct.unpack_from('<%dI' % n, d, o)); o += 4 * n
                if opt['limit'] and g.ndraw >= opt['limit']: break
            else: raise SystemExit('bad record at %d' % (o - 9))
        return g
    if opt['tail']:                                # first count the display pictures, then draw only the last ones
        every = opt['every']; opt['every'] = 10 ** 9; n = play(10 ** 9).nframe; opt['every'] = every
        g = play(max(0, n - opt['tail']))
    else: g = play(0)
    if hasattr(g, 'finish'): g.finish()
    if g.last is not None: g.save(g.last, 'last')
    for wh, pic in g.lastby.items(): g.save(pic, 'last_%dx%d' % wh)      # the last picture of every display size
    print('%d draws, %d display pictures, %d files saved in %s' % (g.ndraw, g.nframe, g.saved, opt['out']))


if __name__ == '__main__':
    main()
