#!/usr/bin/env python3
"""liverender.py <spool dir> <out dir> --display <width>x<height>=<name> ... [--flip] [--flip-display <name> ...] [--gpu] [--interval S] [--raw] [--png-interval S]: the live form of
vivrender.py. It carries out the GPU command stream while the emulator records it (pieces written by spool.py), and keeps the
newest picture of each named display size in <out dir>/<name>.png (written to a temporary name, then renamed, so a reader never
sees half a file), at most once per --interval seconds per display (default 0.02: 50 a second) and only while one of the writing threads is free (the unit
itself finishes 15 to 33 frames a second while it animates). The encoding and writing of the files runs in two threads of their own,
newest picture first; the drawing never waits for them. --raw also writes
<out dir>/<display>.rgb for a viewer that draws the pictures itself (see Writer); the PNGs then follow every --png-interval seconds (default 0.25).

Standard output: one JSON object per line, {"display": name, "n": count, "width": w, "height": h, "path": png file[, "raw": rgb file]} for every picture
written, and {"log": text} for notes. Needs numpy and PIL (Pillow); --gpu draws on this computer's graphics processor (vivgl.py,
macOS OpenGL) and falls back to the software renderer when no OpenGL context can be made."""
import glob
import json
import os
import struct
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import numpy as np  # noqa: E402
import vivrender  # noqa: E402


_say_lock = threading.Lock()
KEEP = os.environ.get('HMIEMU_DEV_KEEPSPOOL')       # developers: a folder to move the spool pieces to instead of deleting them (to replay a run offline)


def say(**o):
    with _say_lock:
        sys.stdout.write(json.dumps(o, separators=(',', ':')) + '\n'); sys.stdout.flush()


RAW_MAGIC = b'HMRG'


class Writer:
    """encodes and writes the pictures in threads (THREADS of them: one PNG takes about 30 ms, the encoder lets go of the interpreter's lock):
    put() keeps the newest picture of a display that has not been taken yet; close() writes what is left. Each file is written to a temporary
    name and renamed, and an older picture never replaces a newer one that another thread finished first.

    With raw=True each picture is also written as <name>.rgb (a header of 16 bytes: 'HMRG', width, height and picture number as 32-bit little
    endian numbers; then width x height x 3 bytes, R G B, top row first) for a viewer that draws it itself (the app's WebGL canvas); the PNG is
    then written at most every png_interval seconds, for the tools that read it."""
    THREADS = 2

    def __init__(self, out, threads=THREADS, raw=False, png_interval=0.25):
        from PIL import Image
        self.Image = Image; self.out = out; self.slot = {}; self.stop = False; self.seconds = 0.0; self.cv = threading.Condition()
        self.wlock = threading.Lock(); self.last = {}; self.busy = 0; self.raw = raw; self.png_interval = png_interval; self.png_at = {}
        self.ts = [threading.Thread(target=self.run, args=(k,), daemon=True) for k in range(threads)]
        for t in self.ts: t.start()

    def put(self, name, rgb, w, h, n):
        with self.cv: self.slot[name] = (rgb, w, h, n); self.cv.notify()

    def ready(self):
        """True when a picture would be taken at once (a thread is free and nothing waits): reading one back from the graphics processor is worth it"""
        return not self.slot and self.busy < len(self.ts)

    def encode(self, rgb, path):
        self.Image.fromarray(np.ascontiguousarray(rgb), 'RGB').save(path, 'PNG', compress_level=1)

    def encode_raw(self, rgb, w, h, n, path):
        with open(path, 'wb') as f:
            f.write(struct.pack('<4sIII', RAW_MAGIC, w, h, n & 0xFFFFFFFF)); f.write(np.ascontiguousarray(rgb))

    def commit(self, kind, name, n, tmp, final):
        """renames tmp to final unless a newer picture of this kind was committed meanwhile; True when it was"""
        with self.wlock:
            if n <= self.last.get((kind, name), 0): fresh = False
            else: os.replace(tmp, final); self.last[(kind, name)] = n; fresh = True
        if not fresh:
            try: os.unlink(tmp)
            except OSError: pass
        return fresh

    def run(self, k):
        while True:
            with self.cv:
                while not self.slot and not self.stop: self.cv.wait()
                if not self.slot: return
                name = next(iter(self.slot)); rgb, w, h, n = self.slot.pop(name); self.busy += 1
            t0 = time.perf_counter(); png = os.path.join(self.out, name + '.png'); rawp = os.path.join(self.out, name + '.rgb'); fresh = False; ev = dict(display=name, n=n, width=w, height=h, path=png)
            try:
                if self.raw:
                    t = '%s.%d.tmp' % (rawp, k); self.encode_raw(rgb, w, h, n, t)
                    if self.commit('raw', name, n, t, rawp): fresh = True; ev['raw'] = rawp
                if not self.raw or time.time() - self.png_at.get(name, 0) >= self.png_interval:
                    t = '%s.%d.tmp' % (png, k); self.encode(rgb, t)
                    if self.commit('png', name, n, t, png): fresh = True; self.png_at[name] = time.time()
            except Exception as e:                                        # a full disk must not end the thread: the next picture may go through
                say(log='picture %s %d not written: %s' % (name, n, e))
            self.seconds += time.perf_counter() - t0
            with self.cv: self.busy -= 1
            if fresh: say(**ev)

    def close(self):
        with self.cv: self.stop = True; self.cv.notify_all()
        for t in self.ts: t.join()


def flip_displays(a):
    """the names after --flip-display in the arguments"""
    return {a[i + 1] for i, x in enumerate(a) if x == '--flip-display' and i + 1 < len(a)}


def main():
    a = sys.argv[1:]; spool, out = a[0], a[1]; displays = {}; flip = '--flip' in a; gpu = '--gpu' in a; interval = 0.02; raw = '--raw' in a; png_interval = 0.25
    flip_names = flip_displays(a)                                      # these displays only: the picture is turned over (top to bottom)
    for i, x in enumerate(a):
        if x == '--display':
            wh, name = a[i + 1].split('='); w, h = wh.split('x'); displays[(int(w), int(h))] = name
        if x == '--interval': interval = float(a[i + 1])
        if x == '--png-interval': png_interval = float(a[i + 1])
    os.makedirs(out, exist_ok=True)
    opt = dict(dis=False, every=10 ** 9, min_height=int(os.environ.get('HMIEMU_RENDER_MINH', '100')), linear_tex=False, nocull=False, rot=False, flip=flip, limit=0, tail=0, gpu=gpu, out=out)
    g = None
    if gpu:
        try:
            import vivgl
            g = vivgl.GlGpu(opt)
        except (SystemExit, Exception) as e:  # no OpenGL context: software
            say(log='no OpenGL context (%s): software renderer' % e)
    if g is None: g = vivrender.Gpu(opt)
    writer = Writer(out, raw=raw, png_interval=png_interval)
    seen = {}; count = {}; last_save = {}
    buf = bytearray(); o = 0; nchunk = 1; t_stat = time.time()
    stats = bool(os.environ.get('HMIEMU_RENDER_STATS'))                   # developer: where the renderer's time goes, in a log line every 10 s
    tm = dict(read=0.0, state=0.0, mem=0.0, draw=0.0, save=0.0); nrec = dict(S=0, M=0, D=0); mark = [time.time(), 0, 0, 0]; pc = time.perf_counter

    class Counting(dict):                                                 # how many pictures of each size the unit finished
        sets = {}

        def __setitem__(self, k, v): self.sets[k] = self.sets.get(k, 0) + 1; super().__setitem__(k, v)
    if stats: g.lastby = Counting(g.lastby)

    def report():
        pend = len(glob.glob(os.path.join(spool, '*.chk'))); dt = time.time() - mark[0]
        say(log='renderer stats: %.1f s: %d draws (%.0f/s), %d frames the unit finished (%.1f/s), %d pictures saved (%.1f/s), waiting pieces %d; seconds in read %.2f state %.2f memory %.2f draw %.2f read-back %.2f, files (in their thread) %.2f; records S %d M %d D %d' % (
            dt, g.ndraw - mark[1], (g.ndraw - mark[1]) / dt, g.nframe - mark[3], (g.nframe - mark[3]) / dt, sum(count.values()) - mark[2], (sum(count.values()) - mark[2]) / dt,
            pend, tm['read'], tm['state'], tm['mem'], tm['draw'], tm['save'], writer.seconds, nrec['S'], nrec['M'], nrec['D']))
        if stats: say(log='renderer stats: pictures the unit finished by size in this run so far: %s' % ', '.join('%dx%d %d' % (k + (v,)) for k, v in sorted(Counting.sets.items())))
        mark[:] = [time.time(), g.ndraw, sum(count.values()), g.nframe]
        for k in tm: tm[k] = 0.0
        writer.seconds = 0.0
        for k in nrec: nrec[k] = 0

    def save_due(force=False):
        t0 = pc()
        try: save_all(force)
        finally: tm['save'] += pc() - t0

    def save_all(force):
        now = time.time()
        for wh, name in displays.items():
            v = g.lastby.get(wh)
            if v is None or v is seen.get(wh): continue
            if not force and (now - last_save.get(wh, 0) < interval or not writer.ready()): continue
            if isinstance(v, tuple):                                  # GL: (target, w, h) still on the graphics processor
                f = g.tg[v[0]]; px = np.zeros((v[2], v[1], 4), np.uint8); gl = g.gl
                gl.glBindFramebuffer(0x8CA8, f['fbo']); gl.glReadPixels(0, 0, v[1], v[2], 0x1908, 0x1401, px.ctypes.data)
                rgb = px[..., :3]
            else:
                rgb = (np.clip(v[..., :3], 0, 1) * 255 + 0.5).astype(np.uint8)
            if flip or name in flip_names: rgb = rgb[::-1]
            seen[wh] = v; last_save[wh] = now; count[wh] = count.get(wh, 0) + 1
            writer.put(name, rgb, wh[0], wh[1], count[wh])

    while True:
        f = os.path.join(spool, '%08d.chk' % nchunk)
        if os.path.exists(f):
            t0 = pc(); buf = buf[o:] + open(f, 'rb').read(); o = 0; (os.rename(f, os.path.join(KEEP, os.path.basename(f))) if KEEP else os.unlink(f)); nchunk += 1; tm['read'] += pc() - t0
            n = len(buf)
            while o + 9 <= n:
                k = buf[o]; x, m = struct.unpack_from('<II', buf, o + 1); t0 = pc()
                if k == 0x53:                                             # 'S' states
                    fixp = m >> 31; m &= 0x7FFFFFFF
                    if o + 9 + 4 * m > n: break
                    g.load(x, struct.unpack_from('<%dI' % m, buf, o + 9), bool(fixp)); o += 9 + 4 * m; tm['state'] += pc() - t0; nrec['S'] += 1
                elif k == 0x4D:                                           # 'M' memory a draw reads
                    if o + 9 + m > n: break
                    g.mem[x] = bytes(buf[o + 9:o + 9 + m]); o += 9 + m; tm['mem'] += pc() - t0; nrec['M'] += 1
                elif k == 0x44:                                           # 'D' a draw
                    if o + 9 + 4 * m > n: break
                    try: g.draw(struct.unpack_from('<%dI' % m, buf, o + 9))
                    except Exception as e: say(log='draw %d failed: %s' % (g.ndraw, e))
                    o += 9 + 4 * m; tm['draw'] += pc() - t0; nrec['D'] += 1
                else:
                    say(log='bad record at offset %d of the stream: stopped' % o); writer.close(); return 1
                save_due()
            if stats and time.time() - mark[0] > 10: report()
            continue
        if os.path.exists(os.path.join(spool, 'end')) and not glob.glob(os.path.join(spool, '*.chk')):
            save_due(True); writer.close(); return 0
        save_due()
        if stats and time.time() - mark[0] > 10: report()
        if time.time() - t_stat > 30:
            t_stat = time.time(); say(log='renderer: %d draws, %d display pictures' % (g.ndraw, g.nframe))
        time.sleep(0.02)


if __name__ == '__main__':
    sys.exit(main())
