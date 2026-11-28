"""Family bmw-i8 (KOMBI-FPK_BO02, the BMW i8 cluster; graphics unit on the Fujitsu Emerald SoC): set-up steps (docs/families/bmw-i8.md).

Set-up (into <work>/bmw-i8): units 2375 (function processor image, load address 01000000), 2376 (INTEGRITY kernel and the HMI application,
E01A0000) and 2377 (assets, E11A0000) unpacked flat; flash.bin = 2376 and 2377 at their addresses in a NOR flash image that starts at
E0000000.

Function processor (unit 2375, QEMU board `minikss`): k_image.bin = 2375 with two changes, both found by their shape (docs/families/bmw-i8.md, section 6):
- coding stand-in: the default coding block (the NvM block that holds the coding data identifiers 3000..37FE; its ROM default is in the image)
  gets our own seven characters in its last data identifier 37FE, the "stamp" (all FF = never coded); a sender makes the unit "coded" by
  sending the same characters as the vehicle number on CAN 380;
- the link's packet time-out (movw r0, #10000 followed by movs r1, #8: 10 ms for a 64-byte frame) is raised to about 1 s, an accommodation for the
  emulated graphics unit, which needs far longer for some parts.

Run: run_qemu.sh starts the graphics unit on QEMU board `emerald` (boards/qemu/emerald.c); run_both.sh both processors joined by their link."""
import os
import struct
import subprocess
import sys

from hmiemu.setup import steps

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
SETUP = os.path.join(ROOT, 'hmiemu', 'setup')

FAMILY = 'bmw-i8'
UNITS = ('2375', '2376', '2377')
FLASH_BASE = 0xE0000000
LOAD = {'2375': 0x01000000, '2376': 0xE01A0000, '2377': 0xE11A0000}
PORTS = ('power', 'can')


STAMP = 'HMIEMU7'          # our own seven characters (no vehicle's number); the same go on CAN 380
TIMEOUT_US = 0x3D0000        # link packet time-out (us) for the emulation: mov.w r0, #0x3D0000 (about 4 s of the function processor's time,
                             # 12 s with MINIKSS_SLOW=3; the emulated graphics unit can take seconds between two parts while its HMI loads, and
                             # a shorter time-out restarts the frame half-way, a longer one delays the first contact)
WDGM_SHAPE = '0410a0e30300a0e303008de8'
# ldrb r0, [r6, #0x54]; cmp r0, #0; bne +0x20 words; cmp r5, #20; bls +0x10 words (ARM encodings, little-endian)
CODWAIT_SHAPE = struct.pack('<5I', 0xE5D60054, 0xE3500000, 0x1A000020, 0xE3550014, 0x9A000010).hex()


def thumb_mov_timeout(rd):
    """Thumb-2 'mov.w rd, #0x3D0000' (a modified immediate: 0xF4 rotated right by 18)"""
    return struct.pack('<HH', 0xF44F, 0x1000 | rd << 8 | 0x74)


def thumb_movw(rd, imm):
    """the 32-bit Thumb-2 'movw rd, #imm' as bytes (little-endian half words)"""
    h1 = 0xF240 | ((imm >> 11) & 1) << 10 | (imm >> 12) & 0xF
    h2 = ((imm >> 8) & 7) << 12 | rd << 8 | imm & 0xFF
    return struct.pack('<HH', h1, h2)


def find_coding(d, base=0x01000000):
    """the coding data identifier table ({u16 identifier, u16 offset, u16 length} from 3000 at offset 0, ascending, ending with 37FE) and the
    NvM block descriptor (24 bytes: RAM address, ROM default address, ..., length << 16 | block base, flags) whose length is the table's
    total: returns the ROM default block's address, its length and the stamp's offset (identifier 37FE)"""
    i = -1
    while True:
        i = d.find(struct.pack('<3H', 0x3000, 0, 0)[:4], i + 1)
        if i < 0: raise steps.SetupError('2375: the coding data identifier table was not found')
        recs = []; o = i
        while o + 6 <= len(d):
            did, off, ln = struct.unpack_from('<3H', d, o)
            if not 0x3000 <= did <= 0x37FF or (recs and (did <= recs[-1][0] or off != recs[-1][1] + recs[-1][2])): break
            recs.append((did, off, ln)); o += 6
        if len(recs) >= 8 and recs[-1][0] == 0x37FE and recs[-1][2] == 7: break
    total = recs[-1][1] + recs[-1][2]
    for j in range(0, len(d) - 24, 4):
        w = struct.unpack_from('<6I', d, j)
        if w[4] >> 16 == total and base <= w[1] < base + len(d) and w[0] < 0x80000:
            return dict(table=base + i, block=w[1], size=total, stamp=recs[-1][1])
    raise steps.SetupError('2375: no NvM block of %X bytes (the coding) found' % total)


def find_timeout(d, base=0x01000000):
    pat = thumb_movw(0, 10000) + b'\x08\x21'
    hits = [k for k in range(0, len(d) - 6, 2) if d[k:k + 6] == pat]
    if len(hits) != 1: raise steps.SetupError('2375: the link time-out (movw r0, #10000; movs r1, #8) was found %d times' % len(hits))
    return base + hits[0]


def py(script, *args):
    r = subprocess.run([sys.executable, os.path.join(SETUP, script)] + list(args), capture_output=True, text=True)
    if r.returncode != 0: raise steps.SetupError('%s failed: %s' % (script, (r.stderr or r.stdout).strip()[-400:]))
    return r.stdout


def setup_steps(ctx):
    D = ctx.dir; found = {}
    for u in UNITS:
        f = steps.find_unit(ctx.psdz, u)
        if not f: raise steps.SetupError('unit swfl_%08x is not in %s (the bmw-i8 family needs units %s)' % (int(u, 16), ctx.psdz, ', '.join(UNITS)))
        found[u] = f
    S = []
    for u in UNITS:
        def unpack(u=u):
            py('swfl_unpack.py', found[u][0], os.path.join(D, u + '.bin'))
            return dict(unit=u, version=found[u][2], source=found[u][0])
        S.append(dict(id='unit_' + u, text='unpack unit %s version %s' % (u, found[u][2]), inputs=[found[u][0], found[u][1]], outputs=[u + '.bin'], fn=unpack))

    def flash():
        py('emerald_flash.py', os.path.join(D, 'flash.bin'), '%x' % FLASH_BASE,
           *['%s:%x' % (os.path.join(D, u + '.bin'), LOAD[u]) for u in ('2376', '2377')])
        # accommodation (docs/families/bmw-i8.md, section 8): the HMI's watchdog manager allows 4 failed supervision cycles of its main task
        # (the mode set-up 'mov r1, #4; mov r0, #3; stm sp, {r0, r1}'); the emulated graphics unit starts slower than the chip, the task
        # misses its window once at start-up and the manager then stops answering the function processor's keep-alive requests. 255 here.
        f = bytearray(open(os.path.join(D, 'flash.bin'), 'rb').read())
        k = f.find(bytes.fromhex(WDGM_SHAPE))
        if k < 0 or f.find(bytes.fromhex(WDGM_SHAPE), k + 1) >= 0: raise steps.SetupError('2376: the watchdog manager set-up was not found once')
        f[k] = 0xFF
        # accommodation: the HMI waits for the function processor's coding message 21 times ('cmp r5, #20') and then goes on without it; the
        # emulated link can need longer at start-up (the message came after the window in some runs). 200 here.
        c = f.find(bytes.fromhex(CODWAIT_SHAPE))
        if c < 0 or f.find(bytes.fromhex(CODWAIT_SHAPE), c + 1) >= 0: raise steps.SetupError('2376: the HMI coding wait was not found once')
        f[c + 12] = 200
        open(os.path.join(D, 'flash.bin'), 'wb').write(f)
        return dict(wdgm_tolerance='%08X' % (FLASH_BASE + k), coding_wait='%08X' % (FLASH_BASE + c + 12))
    S.append(dict(id='flash', text='graphics unit: NOR flash image (units 2376 and 2377 at their addresses)',
                  inputs=[os.path.join(D, '2376.bin'), os.path.join(D, '2377.bin')], outputs=['flash.bin'], fn=flash))

    def kss():
        d = bytearray(open(os.path.join(D, '2375.bin'), 'rb').read()); B = LOAD['2375']
        C = find_coding(d, B); st = C['block'] - B + C['stamp']
        if d[st:st + 7] != b'\xff' * 7: raise steps.SetupError('2375: the default coding block at %08X is not the never-coded one' % C['block'])
        d[st:st + 7] = STAMP.encode()
        t = find_timeout(d, B); d[t - B:t - B + 4] = thumb_mov_timeout(0)
        open(os.path.join(D, 'k_image.bin'), 'wb').write(d)
        return dict(stamp=STAMP, coding_block='%08X' % C['block'], coding_size='%X' % C['size'], link_timeout='%08X' % t)
    S.append(dict(id='kss', text='function processor: image with the coding stand-in (stamp) and the link time-out', inputs=[os.path.join(D, '2375.bin')],
                  outputs=['k_image.bin'], fn=kss, params=dict(stamp=STAMP), code='3'))
    return S
