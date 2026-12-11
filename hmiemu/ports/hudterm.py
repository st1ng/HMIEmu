#!/usr/bin/env python3
"""hudterm.py [--start <blocks>] [--gap <blocks>] [--source <hex>] [--names cic|nbt] [--inst <hex>] [--dialect 6wb|f54] [--no-net] [--mhp] [--mhp-seg <bytes>] <step>...
Prints a MIPS_INIC_AT string for mipsrun.py's INIC stand-in (MIPS_INIC=1): the MOST network comes up and a head unit plays calls
to the 6WB cluster's HUD terminal (FBlock 82, instance 0; --inst 2 is the second terminal: with the second name set instance 0
draws on the cluster's display and instance 2 on the HUD), every call as StartResultAck (operation 6). Block numbers count from
the firmware's attach ("+<blocks>"). --mhp: the calls go as the head unit's packetizer batches over MOST High ("transmission type 4": 'h' entries for
the stand-in's MOST High end, MIPS_INIC_MHP=1, hmiemu/run/mhp_peer.py; calls between two waits are packed into batches of at most MHP_BATCH bytes);
ImageAddBitmap is refused in a batch, so its segments (MHP_SEG bytes of picture each) go as single MOST High messages of their own ('g' entries). --mhp-seg <bytes> sets that size (default 2002).

Steps:
  setup            what the navigation does at start: 203, CreateInstance for every name, FrameAddItem, line width, fill colour,
                   fill mode, bargraph type and range (handles as this firmware gives them out, see NAMES)
  create:<name>    one CreateInstance (creation index counts up)
  show:<h>[,<h>..] SetVisibility 1          hide:<h>[,..]  SetVisibility 0
  text:<h>:<text>  TextareaSetText
  bar:<h>:<value>  PotentiometerSetValue
  step:[<frame>:]<n>  AnimationSetGuidingStep (sender handle 0, the frame, the step: the firmware reads the step from the fifth byte)
  poly:<h>[/<kind>]:<x,y x,y ...>   ImageAddPolygon (handle, two bytes, kind, number of points, x and y of each as 16 bits;
                   kind 2 = filled polygon (default), 3 = the third kind, anything else = lines)
  bitmap:<h>:<x>,<y>:<w>x<h>:<frame|solid|ramp|ruler|grid|file=<path>>[:<format>]   ImageAddBitmap (format byte 0x81 or as given) with a test picture or a file of w * h * 4 bytes R G B A
                   (ruler: a red 1 px ring on the edge and a green one 4 px in, for reading where a picture is cut; grid: 2 px vertical lines every 64 px,
                   red, green, blue, yellow, magenta, cyan, orange, white from the left, and grey lines every 32 rows, to read an offset)
                   (run-length coded, 4 bytes a pixel)
  size:<h>         ImageGetSize
  clear:<h>        ImageRemoveAllItems (0x220)
  raw:<fkt hex>:<hex data>
  wait:<blocks>
"""
import sys

# name -> handle, as HmiNaviFormat's CreateInstance compares them (8017AA58): the "CIC" set and the "NBT" set
CIC = ['TopFrame', 'TopFrame2', 'TopFrame3', '1.GuidingIcon', '2.GuidingIcon', '1.GuidingIcon2', '2.GuidingIcon2',
       '1.DecreasingArrow', '2.DecreasingArrow', '1.LaneGuidance', '2.LaneGuidance', 'ComingStreet', 'Distance', 'Distance2',
       'Distance3', 'Unit', 'Unit2', 'Unit3', 'Bargraph', 'Bargraph3', '1.JunctionView', '2.JunctionView']
NBT = ['Top_Frame_11', 'Top_Frame_12', 'Top_Frame_14', 'Road_Icon_11_1', 'Road_Icon_11_2', 'Coming_Road_11_1', 'Distance_11_1',
       'Unit_11_1', 'Next_Maneuver_Arrow_11_1', 'Next_Maneuver_Arrow_11_2', 'Guiding_Icon_11_1', 'Guiding_Icon_11_2',
       'Guiding_Arrow_11_1', 'Guiding_Arrow_11_2', 'Lane_Guiding_11_1', 'Lane_Guiding_11_2', 'CCP_11_1', 'Bargraph_11_1',
       'Road_Icon_12_1', 'Road_Icon_12_2', 'Coming_Road_12_1', 'Distance_12_1', 'Unit_12_1', 'Junction_View_12_1',
       'Junction_View_12_2', 'CCP_12_1', 'Bargraph_12_1', 'Micro_Map_14_1', 'Micro_Map_14_2', 'Micro_Map_Arrow_14_1',
       'Micro_Map_Arrow_14_2', 'CCP_14_1', 'Bargraph_14_1']

def h16(v): v = int(v, 0) if isinstance(v, str) else v; return [v >> 8 & 255, v & 255]


def rle32(w, hh, px):
    """the C05 picture data: run-length coded, four bytes a pixel as px(i, j) gives them (alpha, blue, green, red), padded to 8 bytes"""
    d = []
    for j in range(hh):
        row = [px(i, j) for i in range(w)]; i = 0
        while i < w:
            n = 1
            while i + n < w and row[i + n] == row[i] and n < 127: n += 1
            if n >= 2: d += [0x80 | n] + list(row[i]); i += n
            else:
                n = 1
                while i + n < w and n < 127 and (i + n + 1 >= w or row[i + n] != row[i + n + 1]): n += 1
                d += [n] + [b for q in row[i:i + n] for b in q]; i += n
    return d + [0] * (-len(d) % 8)


# How a cluster family wants some calls laid out (dialect): '6wb' as the 6WB firmware reads them; 'f54' as the MINI F54 terminal checks them,
# from the car (nbtevo-carplay-advanced's log of the BMW navigation and its own calls): CreateInstance ends with a u16, the
# bar value (227) is an i32 followed by 02, a filled polygon is kind 3.
DIALECTS = {'6wb': dict(create_tail=b'', bar='u8', poly_kind=2), 'f54': dict(create_tail=b'\0\0', bar='i32', poly_kind=3)}


def calls(steps, names=None, idx=None, dialect='6wb', seg=200):
    """the terminal calls of <step>... as [(function, data bytes)] (the module text lists the steps); idx: [creation index], counted on;
    dialect: a key of DIALECTS; seg: picture bytes per C05 segment"""
    names = CIC if names is None else names; idx = [0] if idx is None else idx; out = []; dl = DIALECTS[dialect]
    def call(fkt, data): out.append((fkt, bytes(data)))
    def create(name):
        idx[0] += 1; call(0x200, h16(idx[0]) + [1, 1, 1] + list(name.encode('latin1')) + [0] + list(dl['create_tail']))
    for s in steps:
        k, _, r = s.partition(':')
        if k == 'setup':
            call(0x203, [0, 0])
            for nm in names: create(nm)
            if names is CIC:                                     # the rest as a BMW navigation sends it (seen in an F54, same handles)
                for fr, it, b3, kind in [(1, 5, 1, 4), (1, 6, 1, 4), (1, 7, 1, 4), (1, 8, 1, 4), (1, 9, 1, 4), (1, 10, 1, 4), (1, 2, 1, 3), (1, 4, 1, 2),
                                         (1, 3, 1, 5), (1, 0x16, 15, 6), (11, 14, 1, 4), (11, 15, 1, 4), (11, 13, 1, 2), (11, 12, 1, 5),
                                         (16, 0x12, 1, 2), (16, 0x11, 1, 5), (16, 0x15, 15, 6), (16, 0x13, 1, 4), (16, 0x14, 1, 4)]:
                    call(0x22B, h16(fr) + h16(it) + [b3] + h16(kind))
                for h in (5, 6, 7, 8, 14, 15): call(0x219, h16(h) + [1])
                for h in (5, 6, 7, 8, 9, 10, 14, 15): call(0x21B, h16(h) + [5 if h in (9, 10) else 4])
                for h in (5, 6, 7, 8, 9, 10, 14, 15): call(0x21C, h16(h) + [3])
                for h in (0x16, 0x15): call(0x226, h16(h) + [3, 0])
                for h in (0x16, 0x15): call(0x229, h16(h) + [1, 0, 0, 0, 0, 0, 0, 0, 0, 255, 2, 0, 0, 0, 0, 0])
        elif k == 'create': create(r)
        elif k in ('show', 'hide'):
            for h in r.split(','): call(0x204, h16(h) + [1 if k == 'show' else 0])
        elif k == 'text': h, _, txt = r.partition(':'); call(0x210, h16(h) + [1] + list(txt.encode('latin1', 'replace')) + [0])
        elif k == 'bar':
            h, v = r.split(':'); v = int(v, 0)
            call(0x227, h16(h) + ([v] if dl['bar'] == 'u8' else list(v.to_bytes(4, 'big')) + [2]))
        elif k == 'step': fr, st = (r.split(':') + ['1'])[:2] if ':' in r else ('1', r); call(0xC07, h16(0) + h16(fr) + [int(st, 0)])
        elif k == 'clear': call(0x220, h16(r))                  # ImageRemoveAllItems (the stubs' order puts it at 220)
        elif k == 'poly':
            h, _, pts = r.partition(':'); h, _, mode = h.partition('/'); p = [[int(c) for c in q.split(',')] for q in pts.split()]
            call(0x21D, h16(h) + [0, 0, int(mode or str(dl['poly_kind'])), len(p)] + [b for x, y in p for b in h16(x & 0xFFFF) + h16(y & 0xFFFF)])
        elif k == 'bitmap':                                      # C05: handle, x, y, 81 (a size follows), segment number, segments, 0; then width, height and the pixels
            h, pos, size, pat, *fm = r.split(':'); x, y = [int(v) for v in pos.split(',')]; w, hh = [int(v) for v in size.split('x')]
            fmt = int(fm[0], 0) if fm else 0x81                  # the format byte: 0x81 on the 6WB; the MINI digital cluster answers a ResultAck only to 0x83 (and 0x03)
            raw = open(pat[5:], 'rb').read() if pat.startswith('file=') else None     # file=<path>: w * h * 4 bytes R G B A
            def px(i, j):                                        # test pictures: A B G R per pixel, alpha 0 = nothing
                if raw: q = raw[4 * (j * w + i):4 * (j * w + i) + 4]; return (q[3], q[2], q[1], q[0]) if q[3] else (0, 0, 0, 0)
                if pat == 'solid': return (255, 0, 200, 255)           # one colour (orange): a few bytes of run-length data
                if pat == 'frame': return (255, 0, 200, 255) if i in (0, w - 1) or j in (0, hh - 1) or i == j * w // hh or w - 1 - i == j * w // hh else (255, 90, 40, 0) if (i // 8 + j // 8) % 2 else (0, 0, 0, 0)
                if pat == 'ruler':
                    if i in (0, w - 1) or j in (0, hh - 1): return (255, 0, 0, 255)
                    return (255, 0, 255, 0) if (i in (4, w - 5) and 4 <= j <= hh - 5) or (j in (4, hh - 5) and 4 <= i <= w - 5) else (0, 0, 0, 0)
                if pat == 'grid':
                    if i % 64 < 2: return [(255, 0, 0, 255), (255, 0, 255, 0), (255, 255, 80, 0), (255, 0, 255, 255), (255, 255, 0, 255), (255, 255, 255, 0), (255, 0, 128, 255), (255, 255, 255, 255)][i // 64 % 8]
                    return (255, 160, 160, 160) if j % 32 == 0 or j == hh - 1 or i == w - 1 else (0, 0, 0, 0)
                return (255, 255 * i // w, 255 * j // hh, 255 - 255 * i // w)
            d = h16(w) + h16(hh) + rle32(w, hh, px); segs = [d[i:i + seg] for i in range(0, len(d), seg)]      # (the firmware's stack takes some hundred bytes a message; C05 has its own segments)
            for i, sg in enumerate(segs): call(0xC05, h16(h) + h16(x) + h16(y) + [fmt, i + 1, len(segs), 0] + sg)
        elif k == 'size': call(0xC04, h16(r) + [1])
        elif k == 'raw': f, d = r.split(':'); call(int(f, 16), bytes.fromhex(d))
        elif k == 'wait': out.append(('wait', int(r)))
        else: raise ValueError('unknown step ' + s)
    return out


MHP_SEG = 2002                                                   # picture bytes a C05 call over MOST High (--mhp-seg): one message is one block, and the 6WB grants
                                                                 # 59 frames of 1006 bytes a block for C05 (F2 byte 1; byte 2, read before, was a misreading)
MHP_BATCH = 390                                                  # the stand-in asks for frames of 200 bytes and the 6WB allows two a block; the block carries a length of 2 bytes


def batches(cs, limit=MHP_BATCH):
    """[(function, data) or ('wait', n)] -> [(records bytes) or ('wait', n)]: calls packed into packetizer batches of at most `limit` bytes"""
    try: from hmiemu.run.mhp_peer import records
    except ImportError:                                          # run as a script from the repository
        import os; sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..')); from hmiemu.run.mhp_peer import records
    out = []; cur = b''
    for c in cs:
        if c[0] == 'wait':
            if cur: out.append(cur); cur = b''
            out.append(c); continue
        r = records([c])
        if cur and len(cur) + len(r) > limit: out.append(cur); cur = b''
        cur += r
    if cur: out.append(cur)
    return out


def main():
    a = sys.argv[1:]; start, gap, src, names, net, inst, dialect, mhp, mseg = 5000000, 200000, 0x100, CIC, True, 0, '6wb', False, MHP_SEG; steps = []
    while a:
        x = a.pop(0)
        if x == '--start': start = int(a.pop(0))
        elif x == '--gap': gap = int(a.pop(0))
        elif x == '--source': src = int(a.pop(0), 16)
        elif x == '--names': names = NBT if a.pop(0) == 'nbt' else CIC
        elif x == '--no-net': net = False
        elif x == '--inst': inst = int(a.pop(0), 16)
        elif x == '--dialect': dialect = a.pop(0)
        elif x == '--mhp': mhp = True
        elif x == '--mhp-seg': mseg = int(a.pop(0))
        else: steps.append(x)
    out = ['+1000000:506=01', '+1000001:503=03', '+3000000:50A=01010002', '+4000000:m%X.2.0.A00.C=01' % src] if net else []
    t = start
    try: cs = calls(steps, names, dialect=dialect, seg=mseg if mhp else 200)     # MOST High: a picture of more than 255 control-channel segments still fits
    except ValueError as e: sys.exit(str(e))
    if mhp:
        run = []
        for c in cs + [('wait', 0)]:
            if c[0] == 0xC05 or c[0] == 'wait':
                for b in batches(run):
                    out.append('+%d:h=%s' % (t, b.hex())); t += gap
                run = []
                if c[0] == 0xC05: out.append('+%d:g82.%X.C05.6=%s' % (t, inst, c[1].hex())); t += 1          # the stand-in sends them one after the other
                else: t += c[1]
            else: run.append(c)
        print(';'.join(out)); return
    for fkt, data in cs:
        if fkt == 'wait': t += data; continue
        out.append('+%d:m%X.82.%X.%X.6=%s' % (t, src, inst, fkt, data.hex())); t += gap
    print(';'.join(out))


if __name__ == '__main__':
    main()
