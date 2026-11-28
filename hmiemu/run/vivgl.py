#!/usr/bin/env python3
"""vivgl.py: the graphics-processor back end of vivrender.py (option --gpu).

The recorded Vivante command stream is carried out on this computer's own graphics processor instead of in numpy: every
pair of Vivante shaders is turned into GLSL once, the render targets are OpenGL textures, the draws are OpenGL draws with
the recorded blend, cull, scissor and colour mask states. Needs no extra packages: the OpenGL 4.1 context is made off
screen through ctypes (macOS, OpenGL.framework).

Same limits as the software renderer where the recorded states are not carried out (stencil, mip levels, 2D commands);
the depth test is done when a draw asks for one.
"""
import ctypes as C, os, struct, sys, zlib
import numpy as np
from vivrender import Gpu, tex_rgba, dis, target, Code, sub_end, reach, DONE

FL = C.c_float
GL_TEXTURE_2D, GL_RGBA, GL_RGBA8, GL_UBYTE, GL_FLOAT, GL_FB, GL_RFB, GL_DFB = 0x0DE1, 0x1908, 0x8058, 0x1401, 0x1406, 0x8D40, 0x8CA8, 0x8CA9
GL_COLOR0, GL_DEPTH_ATT, GL_DEPTH24, GL_RB, GL_ARRAY, GL_ELEMENT, GL_STREAM = 0x8CE0, 0x8D00, 0x81A6, 0x8D41, 0x8892, 0x8893, 0x88E0
BLENDF = {0: 0, 1: 1, 2: 0x300, 3: 0x301, 4: 0x302, 5: 0x303, 6: 0x304, 7: 0x305, 8: 0x306, 9: 0x307, 10: 0x308, 13: 0x8001, 14: 0x8002, 15: 0x8003, 16: 0x8004}
BLENDE = {0: 0x8006, 1: 0x800A, 2: 0x800B, 3: 0x8007, 4: 0x8008}
CONDF = {1: 'greaterThan(%s,%s)', 2: 'lessThan(%s,%s)', 3: 'greaterThanEqual(%s,%s)', 4: 'lessThanEqual(%s,%s)', 5: 'equal(%s,%s)', 6: 'notEqual(%s,%s)'}
CONDZ = {0xA: 'equal', 0xB: 'notEqual', 0xC: 'greaterThanEqual', 0xD: 'greaterThan', 0xE: 'lessThanEqual', 0xF: 'lessThan'}


def context():
    gl = C.CDLL('/System/Library/Frameworks/OpenGL.framework/OpenGL')
    a = (C.c_int * 6)(73, 99, 0x4100, 8, 24, 0); pix = C.c_void_p(); n = C.c_int(); ctx = C.c_void_p()
    if gl.CGLChoosePixelFormat(a, C.byref(pix), C.byref(n)) or gl.CGLCreateContext(pix, None, C.byref(ctx)) or gl.CGLSetCurrentContext(ctx):
        raise SystemExit('no OpenGL 4.1 context')
    gl.glGetString.restype = C.c_char_p
    gl.glClearColor.argtypes = [FL] * 4; gl.glBlendColor.argtypes = [FL] * 4; gl.glUniform1f.argtypes = [C.c_int, FL]
    gl.glClearDepth.argtypes = [C.c_double]; gl.glUniform4f.argtypes = [C.c_int] + [FL] * 4
    gl.glBufferData.argtypes = [C.c_uint, C.c_ssize_t, C.c_void_p, C.c_uint]
    gl.glVertexAttribPointer.argtypes = [C.c_uint, C.c_int, C.c_uint, C.c_ubyte, C.c_int, C.c_void_p]
    gl.glDrawElements.argtypes = [C.c_uint, C.c_int, C.c_uint, C.c_void_p]
    gl.glTexImage2D.argtypes = [C.c_uint, C.c_int, C.c_int, C.c_int, C.c_int, C.c_int, C.c_uint, C.c_uint, C.c_void_p]
    gl.glReadPixels.argtypes = [C.c_int, C.c_int, C.c_int, C.c_int, C.c_uint, C.c_uint, C.c_void_p]
    gl.glUniform4fv.argtypes = [C.c_int, C.c_int, C.c_void_p]; gl.glUniform2fv.argtypes = [C.c_int, C.c_int, C.c_void_p]
    return gl


DRAWLOG = open(os.environ['HMIEMU_DEV_DRAWLOG'], 'w') if os.environ.get('HMIEMU_DEV_DRAWLOG') else None   # developers: a line per draw


def glsl(code, start, end, frag, ntemp=64, base=None, depth=0):
    """Vivante instructions start..end -> GLSL statements (the registers are t[], the uniforms u[]), the texture units used and the number of
    uniforms. A `call` is written out in place: the subroutine's statements in a block of their own with a `skip` of their own (`base`: the
    start of the program the branch targets of this range count from; a subroutine's are absolute)."""
    U = 'uf' if frag else 'uv'; base = start if base is None else base
    out = []; units = set(); nu = 1
    # a statement is carried out when no branch (or an early `ret`) has skipped it: needed as soon as the range has one
    branches = any(code[pc]['op'] == 0x16 or (code[pc]['op'] == 0x15 and pc != end) for pc in range(start, end + 1))
    for pc in range(start, end + 1):
        i = code[pc]; op = i['op']
        def src(k):
            nonlocal nu
            s = i['src'][k]; sw = ''.join('xyzw'[(s['swiz'] >> 2 * j) & 3] for j in range(4))
            if s['rg'] == 0:
                v = 't[clamp(%d + a0.%s, 0, %d)]' % (s['reg'], 'xyzw'[s['amode'] - 1], ntemp - 1) if s['amode'] else 't[%d]' % (s['reg'] & 63)
            elif s['amode']: nu = 256; v = U + '[clamp(%d + a0.%s, 0, 255)]' % (s['reg'], 'xyzw'[s['amode'] - 1])
            else: nu = max(nu, s['reg'] + 1); v = U + '[%d]' % s['reg']
            v += '.' + sw
            if s['abs']: v = 'abs(%s)' % v
            if s['neg']: v = '(-%s)' % v
            return v
        used = [k for k in range(3) if i['src'][k]['use']]
        A, B, Cc = [(src(used[k]) if len(used) > k else 'vec4(0.0)') for k in range(3)]
        def cnd():
            c = i['cond'] & 15
            if c == 0: return 'bvec4(true)'
            if c in CONDF: return CONDF[c] % (A, B)
            if c in CONDZ: return '%s(%s,vec4(0.0))' % (CONDZ[c], A)
            raise SystemExit('condition %x not supported' % c)
        r = None; st = None
        if op == 0: pass
        elif op == 1: r = '%s+%s' % (A, B)
        elif op == 2: r = '%s*%s+%s' % (A, B, Cc)
        elif op == 3: r = '%s*%s' % (A, B)
        elif op == 5: r = 'vec4(dot(%s.xyz,%s.xyz))' % (A, B)
        elif op == 6: r = 'vec4(dot(%s,%s))' % (A, B)
        elif op == 9: r = A
        elif op in (0xA, 0xB):
            m = ''.join(c for k, c in enumerate('xyzw') if i['mask'] >> k & 1)
            st = 'a0.%s = ivec4(floor(%s)).%s;' % (m, A, m)
        elif op == 0xC: r = '1.0/%s' % A
        elif op == 0xD: r = 'inversesqrt(%s)' % A
        elif op == 0xF: r = 'mix(%s,%s,vec4(%s))' % (Cc, B, cnd())
        elif op == 0x10: r = 'vec4(%s)' % cnd()
        elif op == 0x11: r = 'exp2(%s)' % A
        elif op == 0x12: r = 'log2(%s)' % A
        elif op == 0x13: r = 'fract(%s)' % A
        elif op == 0x21: r = 'sqrt(%s)' % A
        elif op == 0x22: r = 'sin(%s)' % A
        elif op == 0x23: r = 'cos(%s)' % A
        elif op == 0x25: r = 'floor(%s)' % A
        elif op == 0x26: r = 'ceil(%s)' % A
        elif op == 0x27: r = 'sign(%s)' % A
        elif op in (7, 8): r = ('dFdx(%s)' if op == 7 else 'dFdy(%s)') % A if frag else 'vec4(0.0)'
        elif op == 0x16:
            tgt = target(i['imm'], base)
            if tgt <= pc: raise SystemExit('backward branch at %d (loop) not supported' % pc)
            st = 'if (%s.x) skip = %d;' % (cnd(), tgt)
        elif op == 0x14:
            if depth > 8: raise SystemExit('calls nested too deep at %d' % pc)
            tgt = target(i['imm'], base)
            body, bun, bnu = glsl(code, tgt, sub_end(code, tgt), frag, ntemp, 0, depth + 1)
            units |= set(bun); nu = max(nu, bnu); st = '{ int skip = 0;\n' + body + '\n  }'
        elif op == 0x15:
            if pc != end: st = 'skip = %d;' % DONE
        elif op == 0x17:
            if frag: st = 'if (any(%s)) discard;' % cnd()
        elif op in (0x18, 0x19, 0x1B):
            units.add(i['tex']); sw = ''.join('xyzw'[(i['tex_swiz'] >> 2 * j) & 3] for j in range(4))
            r = ('texture(s%d, %s.xy * ts[%d]).%s' if frag else 'textureLod(s%d, %s.xy * ts[%d], 0.0).%s') % (i['tex'], A, i['tex'], sw)
        else: raise SystemExit('instruction not supported: %s' % dis(i))
        if r is not None and i['dst_use'] and i['mask']:
            m = ''.join(c for k, c in enumerate('xyzw') if i['mask'] >> k & 1)
            st = '{ vec4 r = %s; t[%d].%s = r.%s; }' % ('clamp(%s, 0.0, 1.0)' % r if i['sat'] else r, i['dst'] & 63, m, m)
        if st: out.append(('  if (skip <= %d) ' % pc if branches else '  ') + st)
    return '\n'.join(out), sorted(units), nu


class GlGpu(Gpu):
    def __init__(s, opt):
        super().__init__(opt)
        s.gl = gl = context(); s.tg = {}; s.prog = {}; s.gltex = {}; s.depth = {}; s.dbg = set()
        print('graphics processor:', gl.glGetString(0x1F01).decode(), '/', gl.glGetString(0x1F02).decode())
        v = C.c_uint(); gl.glGenVertexArrays(1, C.byref(v)); gl.glBindVertexArray(v)
        b = (C.c_uint * 2)(); gl.glGenBuffers(2, b); s.vbo, s.ibo = b[0], b[1]
        gl.glBindBuffer(GL_ARRAY, s.vbo); gl.glBindBuffer(GL_ELEMENT, s.ibo)
        gl.glPixelStorei(0x0CF5, 1); gl.glPixelStorei(0x0D05, 1)
        gl.glEnable(0x864F)          # depth clamp: the Vivante rasteriser does not clip at the near and far planes (the Rolls-Royce dial meshes lie outside the range)
        s.zero = s.newtex(1, 1, bytes(4))

    # ---- textures and targets ----
    def newtex(s, w, h, data=None):
        gl = s.gl; t = C.c_uint(); gl.glGenTextures(1, C.byref(t)); gl.glBindTexture(GL_TEXTURE_2D, t)
        gl.glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA8, w, h, 0, GL_RGBA, GL_UBYTE, data)
        gl.glTexParameteri(GL_TEXTURE_2D, 0x2801, 0x2600); gl.glTexParameteri(GL_TEXTURE_2D, 0x2800, 0x2600)
        return t.value

    def target(s, a, w, h=None):
        """the render target at GPU address a: dict(tex, fbo, w, h); made, or made higher, when needed"""
        gl = s.gl; f = s.tg.get(a); need = max(h or 0, 64)
        if f is not None and f['w'] == w and f['h'] >= need: return f
        nh = max(need, 1024 if h is None else 0) if f is None or f['w'] != w else max(need, f['h'] * 2)
        n = dict(w=w, h=nh, tex=s.newtex(w, nh)); fb = C.c_uint(); gl.glGenFramebuffers(1, C.byref(fb)); n['fbo'] = fb.value
        gl.glBindFramebuffer(GL_FB, n['fbo']); gl.glFramebufferTexture2D(GL_FB, GL_COLOR0, GL_TEXTURE_2D, n['tex'], 0)
        rb = C.c_uint(); gl.glGenRenderbuffers(1, C.byref(rb)); gl.glBindRenderbuffer(GL_RB, rb)
        gl.glRenderbufferStorage(GL_RB, GL_DEPTH24, w, nh); gl.glFramebufferRenderbuffer(GL_FB, GL_DEPTH_ATT, GL_RB, rb); n['rb'] = rb.value
        s.plain(); gl.glClearColor(0, 0, 0, 0); gl.glClearDepth(1.0); gl.glClear(0x4100)
        if f is not None:
            if f['w'] == w:
                gl.glBindFramebuffer(GL_RFB, f['fbo']); gl.glBlitFramebuffer(0, 0, w, f['h'], 0, 0, w, f['h'], 0x4000, 0x2600)
            t = C.c_uint(f['tex']); gl.glDeleteTextures(1, C.byref(t)); t = C.c_uint(f['fbo']); gl.glDeleteFramebuffers(1, C.byref(t))
            t = C.c_uint(f['rb']); gl.glDeleteRenderbuffers(1, C.byref(t))
        s.tg[a] = n; return n

    def plain(s):
        gl = s.gl; gl.glDisable(0x0C11); gl.glColorMask(1, 1, 1, 1); gl.glDepthMask(1)

    def clear(s, f, v, rect=None):
        gl = s.gl; gl.glBindFramebuffer(GL_FB, f['fbo']); s.plain()
        if rect: gl.glEnable(0x0C11); gl.glScissor(0, 0, rect[0], rect[1])
        gl.glClearColor((v >> 16 & 255) / 255.0, (v >> 8 & 255) / 255.0, (v & 255) / 255.0, (v >> 24) / 255.0); gl.glClear(0x4000)

    def resolve(s):
        if s.S(0x1678) & 1: return                                   # the YUV 4:2:0 tiler's job (a video picture into a texture): done by the board, in the texture's memory
        gl = s.gl; cfg = s.S(0x1604); clr = s.S(0x163C); win = s.S(0x1620); w = win & 0xFFFF; h = win >> 16
        sst = s.S(0x160C); dstr = s.S(0x1614); multi = sst >> 30 & 1
        src = s.S(0x16C0) or s.S(0x1608); dst = s.S(0x16E0) or s.S(0x1610)
        if DRAWLOG: DRAWLOG.write('resolve %08x -> %08x %dx%d cfg %08x clear %08x stride %08x\n' % (src, dst, w, h, cfg, clr, dstr))
        if clr >> 16 & 3:
            if dst and dst == s.S(0x1658): s.clear(s.target(s.S(0x165C), max(s.S(0x1434) & 0x3FFFF, 4) // 4), s.S(0x1660))
            elif dst and dst == s.S(0x1664):                          # tile status of the depth buffer: depth counts as cleared
                s.depth[s.S(0x1668)] = None
            elif dst in s.tg: s.clear(s.tg[dst], s.S(0x1640), (w, h))
            elif dst: s.tsclr.add(dst & 0x0FFFFFFF)
            return
        if src not in s.tg: return
        if multi and (s.S(0x1704) >> 16): h += s.S(0x1704) >> 16
        f = s.tg[src]
        if f['h'] < h: f = s.target(src, f['w'], h)
        gpu = cfg >> 14 & 1 or dstr >> 31
        d = s.target(dst, max((dstr & 0x3FFFF) // 16, w) if gpu else w, h); s.plain()
        gl.glBindFramebuffer(GL_RFB, f['fbo']); gl.glBindFramebuffer(GL_DFB, d['fbo'])
        gl.glBlitFramebuffer(0, 0, w, h, 0, 0, w, h, 0x4000, 0x2600)
        if gpu:
            if os.environ.get('HMIEMU_DEV_DUMPRES'):                      # developers: the source surface and the texture of every resolve into a texture, as pictures
                s.nres = getattr(s, 'nres', 0) + 1; o = s.opt['out']; s.opt['out'] = os.environ['HMIEMU_DEV_DUMPRES']
                for nm, pic in (('src', s.readback(src, f['w'], f['h'])), ('dst', s.readback(dst, d['w'], h))):
                    ys, xs = np.nonzero(pic[..., 3] > 0); print('resolve %d %s: rgb max %.2f, alpha max %.2f, %d pixels with alpha, box %s' % (s.nres, nm, pic[..., :3].max(), pic[..., 3].max(), len(ys), (xs.min(), ys.min(), xs.max(), ys.max()) if len(ys) else None), file=sys.stderr)
                    s.save(np.concatenate([pic[..., 3:4]] * 3, axis=2), 'res%04d_%s_alpha' % (s.nres, nm))
                s.save(s.readback(src, f['w'], f['h']), 'res%04d_src_%08x' % (s.nres, src)); s.save(s.readback(dst, d['w'], h), 'res%04d_dst_%08x' % (s.nres, dst)); s.opt['out'] = o
            return
        s.lastdst = dst
        if os.environ.get('HMIEMU_RENDER_DEBUG'):                         # developers: every picture's source surface against its window (a surface wider than the window = more rendered than shown)
            k = (w, h, f['w'], f['h'])
            if k not in s.dbg: s.dbg.add(k); print('resolve: window %dx%d of a %dx%d surface, source %x -> %x' % (w, h, f['w'], f['h'], src, dst), file=sys.stderr, flush=True)
        if h < s.opt['min_height']: return
        s.nframe += 1; s.lastby[(w, h)] = (dst, w, h)
        if s.nframe % s.opt['every'] == 0: s.save(s.readback(dst, w, h), 'frame%04d' % s.nframe)

    def readback(s, a, w, h):
        gl = s.gl; f = s.tg[a]; buf = np.zeros((h, w, 4), np.uint8); gl.glBindFramebuffer(GL_RFB, f['fbo'])
        gl.glReadPixels(0, 0, w, h, GL_RGBA, GL_UBYTE, buf.ctypes.data); return buf.astype(np.float32) / 255.0

    def finish(s):
        """the pictures kept on the graphics processor -> numpy, for the saving at the end"""
        for k, v in list(s.lastby.items()):
            pic = s.readback(*v); s.lastby[k] = pic
            if v[0] == getattr(s, 'lastdst', None): s.last = pic

    # ---- shaders ----
    def program(s, vstart, vend, pstart, pend, inregs, outs, outreg):
        vcode = Code(s.shader); pcode = Code(s.shader)
        words = lambda pcs: tuple(int(x) for pc in pcs for x in s.st[0x3000 + 4 * pc:0x3004 + 4 * pc])     # with the subroutines the program calls
        key = (words(reach(vcode, vstart, vend)), words(reach(pcode, pstart, pend)), tuple(inregs), tuple(outs), outreg)
        p = s.prog.get(key)
        if p is not None: return p
        gl = s.gl
        vb, vun, vnu = glsl(vcode, vstart, vend, False); pb, pun, pnu = glsl(pcode, pstart, pend, True)
        head = '#version 410 core\n'
        smp = lambda un: ''.join('uniform sampler2D s%d;\n' % k for k in un) + 'uniform vec2 ts[16];\n'
        vs = head + ''.join('layout(location=%d) in vec4 in%d;\n' % (k, k) for k in range(len(inregs))) + 'uniform vec4 uv[%d];\n' % vnu + smp(vun)
        vs += 'uniform vec4 vp; uniform vec4 vq;\n' + ''.join('out vec4 v%d;\n' % k for k in range(1, len(outs)))
        vs += 'void main() {\n  vec4 t[64]; for (int k = 0; k < 64; k++) t[k] = vec4(0.0); ivec4 a0 = ivec4(0); int skip = 0;\n'
        vs += ''.join('  t[%d] = in%d;\n' % (r, k) for k, r in enumerate(inregs)) + vb + '\n'
        vs += '  vec4 p = t[%d]; vec2 sp = p.xy / p.w * vp.xy + vp.zw;\n' % outs[0]
        vs += '  gl_Position = vec4((sp / vq.xy * 2.0 - 1.0) * p.w, (2.0 * (p.z / p.w * vq.z + vq.w) - 1.0) * p.w, p.w);\n'
        vs += ''.join('  v%d = t[%d];\n' % (k, outs[k]) for k in range(1, len(outs))) + '}\n'
        fs = head + ''.join('in vec4 v%d;\n' % k for k in range(1, len(outs))) + 'uniform vec4 uf[%d];\n' % pnu + smp(pun)
        fs += 'uniform int afunc; uniform float aref; out vec4 frag;\n'
        fs += 'void main() {\n  vec4 t[64]; for (int k = 0; k < 64; k++) t[k] = vec4(0.0); ivec4 a0 = ivec4(0); int skip = 0;\n'
        fs += '  t[0] = vec4(gl_FragCoord.xy, 0.0, gl_FragCoord.w);\n' + ''.join('  t[%d] = v%d;\n' % (k, k) for k in range(1, len(outs))) + pb + '\n'
        fs += '  vec4 c = clamp(t[%d], 0.0, 1.0); float al = c.a;\n' % outreg
        fs += '  if (afunc == 0 || (afunc == 1 && !(al < aref)) || (afunc == 2 && al != aref) || (afunc == 3 && !(al <= aref)) || (afunc == 4 && !(al > aref))'
        fs += ' || (afunc == 5 && al == aref) || (afunc == 6 && !(al >= aref))) discard;\n  frag = c;\n}\n'
        pr = gl.glCreateProgram()
        for typ, text in ((0x8B31, vs), (0x8B30, fs)):
            sh = gl.glCreateShader(typ); b = text.encode(); pp = C.c_char_p(b); gl.glShaderSource(sh, 1, C.byref(pp), None); gl.glCompileShader(sh)
            ok = C.c_int(); gl.glGetShaderiv(sh, 0x8B81, C.byref(ok))
            if not ok.value:
                log = C.create_string_buffer(4096); gl.glGetShaderInfoLog(sh, 4096, None, log)
                raise SystemExit('shader does not compile: %s\n%s' % (log.value.decode(), text))
            gl.glAttachShader(pr, sh)
        gl.glLinkProgram(pr); ok = C.c_int(); gl.glGetProgramiv(pr, 0x8B82, C.byref(ok))
        if not ok.value:
            log = C.create_string_buffer(4096); gl.glGetProgramInfoLog(pr, 4096, None, log); raise SystemExit('program does not link: %s' % log.value.decode())
        L = lambda n: gl.glGetUniformLocation(pr, n.encode())
        p = dict(id=pr, vnu=vnu, pnu=pnu, units=sorted(set(vun) | set(pun)), vu=L('uv'), pu=L('uf'), vp=L('vp'), vq=L('vq'), ts=L('ts'), afunc=L('afunc'), aref=L('aref'))
        gl.glUseProgram(pr)
        for k in p['units']: gl.glUniform1i(L('s%d' % k), k)
        s.prog[key] = p; return p

    def bind_texture(s, unit):
        """-> scale of the coordinates (the part of the OpenGL texture that is the Vivante texture)"""
        gl = s.gl; cfg = s.S(0x2000 + 4 * unit); size = s.S(0x2040 + 4 * unit); w = size & 0xFFFF; h = size >> 16; addr = s.S(0x2400 + 4 * unit)
        gl.glActiveTexture(0x84C0 + unit)
        if not (cfg & 7) or not w or not h: gl.glBindTexture(GL_TEXTURE_2D, s.zero); return 1.0, 1.0
        fmt = cfg >> 13 & 0x1F; sc = (1.0, 1.0)
        if addr in s.tg:
            f = s.tg[addr]; gl.glBindTexture(GL_TEXTURE_2D, f['tex']); sc = (w / f['w'], h / f['h'])
        else:
            bpp = {1: 1, 2: 1, 3: 1, 4: 2, 5: 2, 6: 2, 11: 2, 12: 2, 13: 2}.get(fmt, 4)
            b = s.read(addr, ((w + 15) & ~15) * ((h + 3) & ~3) * bpp)
            key = (addr, w, h, fmt | cfg >> 20 << 8, zlib.crc32(b) if b else 0); t = s.gltex.get(key)
            if t is None:
                a = tex_rgba(b, w, h, fmt, s.opt['linear_tex'] or cfg >> 20 & 3 == 3) if b else None   # addressing mode 3: stored line by line (the video input's buffer)
                if a is None: s.warn1('texture format %d (%d x %d at %08x) not decoded' % (fmt, w, h, addr)); a = np.full((h, w, 4), 0.5, np.float32)
                a = np.ascontiguousarray((np.clip(a, 0, 1) * 255 + 0.5).astype(np.uint8))
                if len(s.gltex) > 600:
                    for old in s.gltex.values(): x = C.c_uint(old); gl.glDeleteTextures(1, C.byref(x))
                    s.gltex.clear()
                t = s.gltex[key] = s.newtex(w, h, a.ctypes.data)
            gl.glBindTexture(GL_TEXTURE_2D, t)
        lin = 0x2601 if (cfg >> 11 & 3) == 2 or (cfg >> 7 & 3) == 2 else 0x2600
        gl.glTexParameteri(GL_TEXTURE_2D, 0x2801, lin); gl.glTexParameteri(GL_TEXTURE_2D, 0x2800, lin)
        wr = {0: 0x2901, 1: 0x8370}
        gl.glTexParameteri(GL_TEXTURE_2D, 0x2802, wr.get(cfg >> 3 & 3, 0x812F)); gl.glTexParameteri(GL_TEXTURE_2D, 0x2803, wr.get(cfg >> 5 & 3, 0x812F))
        return sc

    # ---- draw ----
    def draw(s, w):
        s.ndraw += 1; gl = s.gl
        cb = s.color_base(); stride = s.S(0x1434) & 0x3FFFF
        if not cb or not stride: return
        tw = stride // 4
        if s.skip:
            if cb not in s.tg: s.target(cb, tw)
            return
        geo = s.geometry(w)
        if geo is None: return
        ptype, idx, temps = geo; vmax = temps.shape[0]
        nin = s.S(0x808) & 0xF; inregs = [s.S(0x820 + 4 * (k >> 2)) >> 8 * (k & 3) & 0x3F for k in range(nin)]
        vr = s.S(0x85C); pr = s.S(0x101C)
        nout = s.S(0x804) & 0xF; outs = [s.S(0x810 + 4 * (k >> 2)) >> 8 * (k & 3) & 0x3F for k in range(max(nout, 1))]
        p = s.program(vr & 0xFFFF, vr >> 16, pr & 0xFFFF, pr >> 16, inregs, outs, s.S(0x1004) & 0x3F)
        fixs = lambda a: int(round(s.F(a))) if s.fx[a >> 2] else s.S(a) >> 16
        x0c = max(0, fixs(0xC00)); y0c = max(0, fixs(0xC04)); x1c = min(tw, fixs(0xC08)); y1c = fixs(0xC0C)
        if x1c <= x0c or y1c <= y0c or y1c > 8192: x0c = 0; y0c = 0; x1c = tw; y1c = 4096
        f = s.target(cb, tw, min(y1c, 4096) if y1c < 4096 else None); y1c = min(y1c, f['h'])
        v, dep = s.ts_cleared()
        if v is not None: s.clear(f, v)
        if dep: s.depth[s.S(0x1410)] = None
        gl.glBindFramebuffer(GL_FB, f['fbo']); gl.glViewport(0, 0, f['w'], f['h'])
        gl.glEnable(0x0C11); gl.glScissor(x0c, y0c, x1c - x0c, y1c - y0c)
        gl.glUseProgram(p['id'])
        s.uniforms(p)
        ts = np.ones((16, 2), np.float32)
        for u in p['units']:
            if u < 16: ts[u] = s.bind_texture(u)
        gl.glUniform2fv(p['ts'], 16, ts.ctypes.data)
        gl.glUniform4f(p['vp'], s.F(0xA00), s.F(0xA04), s.F(0xA0C), s.F(0xA10)); gl.glUniform4f(p['vq'], f['w'], f['h'], s.F(0xA08), s.F(0xA14))
        aop = s.S(0x1420); gl.glUniform1i(p['afunc'], (aop >> 4 & 7) if aop & 1 else 7); gl.glUniform1f(p['aref'], (aop >> 8 & 255) / 255.0)
        # states
        dc = s.S(0x1400)
        if dc & 3:
            if s.depth.pop(s.S(0x1410), 0) is None: gl.glDepthMask(1); gl.glDisable(0x0C11); gl.glClear(0x100); gl.glEnable(0x0C11)
            gl.glEnable(0x0B71); gl.glDepthFunc(0x200 + (dc >> 8 & 7)); gl.glDepthMask(dc >> 12 & 1)
        else: gl.glDisable(0x0B71)
        if s.S(0x141C) & 3: s.warn1('stencil test wanted: not done')
        cull = 0 if s.opt['nocull'] else s.S(0xA34) >> 8 & 3
        if cull: gl.glEnable(0x0B44); gl.glFrontFace(0x0901); gl.glCullFace(0x0404 if cull == 1 else 0x0405)
        else: gl.glDisable(0x0B44)
        acfg = s.S(0x1428); bc = s.S(0x1424)
        if acfg & 1:
            gl.glEnable(0x0BE2); sf = BLENDF.get(acfg >> 4 & 15, 1); df = BLENDF.get(acfg >> 8 & 15, 1); sa, da = sf, df
            if acfg >> 16 & 1: sa = BLENDF.get(acfg >> 20 & 15, 1); da = BLENDF.get(acfg >> 24 & 15, 1)
            gl.glBlendFuncSeparate(sf, df, sa, da); gl.glBlendEquation(BLENDE.get(acfg >> 12 & 7, 0x8006))
            gl.glBlendColor((bc >> 16 & 255) / 255.0, (bc >> 8 & 255) / 255.0, (bc & 255) / 255.0, (bc >> 24) / 255.0)
        else: gl.glDisable(0x0BE2)
        m = s.S(0x142C) >> 8 & 0xF; gl.glColorMask(m & 1, m >> 1 & 1, m >> 2 & 1, m >> 3 & 1)
        # geometry
        data = np.ascontiguousarray(temps[:, inregs, :]) if nin else np.zeros((vmax, 1, 4), np.float32)
        gl.glBufferData(GL_ARRAY, data.nbytes, data.ctypes.data, GL_STREAM)
        for k in range(16):
            if k < nin: gl.glEnableVertexAttribArray(k); gl.glVertexAttribPointer(k, 4, GL_FLOAT, 0, 16 * max(nin, 1), 16 * k)
            else: gl.glDisableVertexAttribArray(k)
        ix = np.ascontiguousarray(idx.astype(np.uint32)); gl.glBufferData(GL_ELEMENT, ix.nbytes, ix.ctypes.data, GL_STREAM)
        if DRAWLOG:
            nzf = lambda u: (lambda b: 'nz%.2f' % (np.count_nonzero(np.frombuffer(b, np.uint8)) / max(len(b), 1)) if b else 'nomem')(s.read(s.S(0x2400 + 4 * u), min(int(os.environ.get('HMIEMU_DEV_DRAWLOG_BYTES', '4096')), ((s.S(0x2040 + 4 * u) & 0xFFFF) * (s.S(0x2040 + 4 * u) >> 16) * 4))))
            tl = ['%d:%08x %dx%d f%d %s' % (u,  s.S(0x2400 + 4 * u), s.S(0x2040 + 4 * u) & 0xFFFF, s.S(0x2040 + 4 * u) >> 16, s.S(0x2000 + 4 * u) >> 13 & 31, nzf(u)) for u in p['units']]
            DRAWLOG.write('draw %d target %08x %dx%d type %d idx %d prog v%d..%d p%d..%d blend %08x tex %s\n' % (s.ndraw, cb, f['w'], f['h'], ptype, len(ix), vr & 0xFFFF, vr >> 16, pr & 0xFFFF, pr >> 16, acfg, ' '.join(tl))); DRAWLOG.flush()
        gl.glDrawElements(ptype, len(ix), 0x1405, None)

    def uniforms(s, p):
        gl = s.gl
        for loc, n, base in ((p['vu'], p['vnu'], 0x5000), (p['pu'], p['pnu'], 0x7000)):
            if loc >= 0: gl.glUniform4fv(loc, n, np.ascontiguousarray(s.st[base >> 2:(base >> 2) + 4 * n]).ctypes.data)
