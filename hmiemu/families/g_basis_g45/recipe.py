"""Family g-basis-g45: set-up steps and the run recipe (docs/families/g-basis-g45.md).

The unit is IC_B-G4_5 ("GEN4.5 Basis"), a G-series basic cluster listed in the S15A and S18A series data. Its layout follows
the g30-high family: a function processor (unit 5d42, flash 01A50000) and a graphics unit (unit 5d44, NOR 08180000, i.MX6 with
INTEGRITY 11.4.4) joined by their link. What runs today is the graphics unit alone, with its asset library (5d45), the NOR units 5d47,
5d48, 5d49 and the NAND image made from container 5d46.

Set-up (into <work>/g-basis-g45): units 5d42 and 5d44 from the PSdZ folder; the graphics unit's image as its boot loader leaves it in RAM
(integrity_image.py, kernel at physical 10810000) with the two emulator patches found by pattern; the boot loader's table of software
units (blank), the boot stub and the boot tags; the NAND image (minidig_nand.py, container 5d46).

Run: the graphics unit on the QEMU board minidig. The function processor's firmware does not start on the minikss board (it waits for
a status register of a peripheral the board does not model, docs section 5), so the run has a stand-in on the link (hmiemu/run/minidig_link.py)
that sends the configuration record (2401, made at set-up from the unit's default coding) and the ready message (1A04); no CAN port."""
import os
import re
import struct
import sys

from hmiemu.setup import steps
from hmiemu.families.g30_high.recipe import py

FAMILY = 'g-basis-g45'
UNITS = ('5d42', '5d43', '5d44', '5d45', '5d46', '5d47', '5d48', '5d49')
# where the graphics unit's NOR pieces lie (their own load addresses); 5d46 is the NAND container, 5d42 / 5d43 are the function processor's
NOR = (('nor_816.bin', 0x08160000), ('5d44.bin', 0x08180000), ('5d45.bin', 0x09380000), ('5d48.bin', 0x099E0000), ('5d49.bin', 0x09F80000), ('5d47.bin', 0x09FA0000))
DISPLAYS = {(368, 480): 'cluster', (800, 480): 'hud'}
PORTS = ('power',)
GSS_DELAY = 1.0
FLIP = False
WAKE_ON_CAN = False
RUNNING_TEXT = 'running; the function processor is a stand-in (coding, ready, vehicle state "driving", safety messages): no vehicle inputs yet'
ENTRY = 0x10810000
GSS = '5d44'
CRC_TABLE = 0x00A625F0   # user address in Application_VAS (006_120_000)
KSS = '5d42'
# the two patches as for the other i.MX6 clusters, found by their shape in the kernel part (the first 1 MB):
#  - the cache level check: 'ubfx r0, rX, #21, #3; cmp r0, #1; beq' -> the branch made unconditional (QEMU's Cortex-A9 reports the level
#    of unification differently)
#  - the temperature sensor wait: 'ldr r2, [r3]; dmb; lsls r2, r2, #29; bpl <back>' -> the branch made a no-op
# and one accommodation of the emulation (docs section 3.1): the kernel's start task waits up to 10 s for the network stack's connection
# ('cbnz r0; movs r0, #10; bl <wait>', Thumb) before it registers the system error handler; the network stack does not come up in the
# emulation, and the application's start-up gives up after about 10 s of asking for that handler -> the wait is made 0 s
# Each entry: pattern, offset of the changed bytes from the match's start, new bytes.
PATCHES = ((rb'.\x0a\xe2\xe7\x01\x00\x50\xe3...\x0a', 11, b'\xea'),
           (rb'\x1a\x68\xbf\xf3\x5f\x8f\x52\x07.\xd5', 8, b'\x00\xbf'),
           (rb'\x20\xb9\x0a\x20.[\xf0-\xf7].[\xf8-\xff]', 2, b'\x00'))


def patch_image(img):
    """applies PATCHES to the RAM image (bytearray); each pattern must be found exactly once in the kernel part"""
    places = []
    for pat, off, new in PATCHES:
        hits = list(re.finditer(pat, bytes(img[:0x100000]), re.S))
        if len(hits) != 1: raise steps.SetupError('5d44: patch pattern found %d times, not once (another software version?)' % len(hits))
        a = hits[0].start() + off; img[a:a + len(new)] = new; places.append('%08X' % (ENTRY + a))
    return places


def setup_steps(ctx):
    D = ctx.dir; found = {}
    for u in UNITS:
        f = steps.find_unit(ctx.psdz, u)
        if not f: raise steps.SetupError('unit swfl_%08x is not in %s (the g-basis-g45 family needs units %s)' % (int(u, 16), ctx.psdz, ', '.join(UNITS)))
        found[u] = f
    S = []
    for u in UNITS:
        def unpack(u=u):
            py('swfl_unpack.py', found[u][0], os.path.join(D, u + '.bin'))
            return dict(unit=u, version=found[u][2], source=found[u][0])
        S.append(dict(id='unit_' + u, text='unpack unit %s version %s' % (u, found[u][2]), inputs=[found[u][0], found[u][1]], outputs=[u + '.bin'], fn=unpack))

    def image():
        out = py('integrity_image.py', GSS + '.bin', GSS + '_full.bin', cwd=D)
        if 'entry (physical) %08x' % ENTRY not in out: raise steps.SetupError('5d44: the kernel does not start at %08X: %s' % (ENTRY, out.strip()[-200:]))
        img = bytearray(open(os.path.join(D, GSS + '_full.bin'), 'rb').read())
        places = patch_image(img)
        steps.write_atomic(os.path.join(D, 'q_image.bin'), img)
        return dict(patches=places)
    S.append(dict(id='image', text='graphics unit: image as in RAM, three patches', inputs=[GSS + '.bin'], outputs=[GSS + '_full.bin', 'q_image.bin'], fn=image, code='2'))

    def small():
        steps.write_atomic(os.path.join(D, 'nor_816.bin'), bytes(0x1000))       # the boot loader's table of software units, empty
        code = [0xE3A00000, 0xE3A01000, 0xE59F2000, 0xE59FF000, 0x10000100, ENTRY]   # r0 = r1 = 0, r2 = boot tags, jump to the kernel
        steps.write_atomic(os.path.join(D, 'qstub.bin'), struct.pack('<%dI' % len(code), *code))
        steps.write_atomic(os.path.join(D, 'atags.bin'), struct.pack('<5I', 5, 0x54410001, 0, 0x1000, 0) + struct.pack('<4I', 4, 0x54410002, 0x20000000, 0x10000000) + struct.pack('<2I', 0, 0))
    def nand():
        py('minidig_nand.py', '5d46.bin', 'nand_q.img', cwd=D)
    S.append(dict(id='nand', text='graphics unit: NAND image from container 5d46', inputs=['5d46.bin'], outputs=['nand_q.img'], fn=nand))

    def coding():
        from hmiemu.run import tools
        py('g45_coding.py', KSS + '.bin', 'cfg.txt', exe=tools.python_with('unicorn'), cwd=D)
    S.append(dict(id='coding', text='function processor: configuration record (message 2401) from its default coding (runs two firmware routines in unicorn)',
                  inputs=[KSS + '.bin'], outputs=['cfg.txt'], fn=coding))

    def crc():
        # the CRC-8 table of the link's safety messages (Application_VAS user 00A625F0, version 006_120_000), checked to be a CRC table
        img = open(os.path.join(D, 'q_image.bin'), 'rb').read(); o = CRC_TABLE + 0x458A0000 - 0x40810000
        t = img[o:o + 256]
        if len(t) != 256 or t[0] != 0 or sorted(t) != list(range(256)):
            raise steps.SetupError('5d44: no CRC table at user %08X (another software version?)' % CRC_TABLE)
        steps.write_atomic(os.path.join(D, 'crc8.bin'), t)
    S.append(dict(id='crc', text='graphics unit: CRC table of the link\'s safety messages', inputs=['q_image.bin'], outputs=['crc8.bin'], fn=crc))

    S.append(dict(id='small', text='boot loader table, boot stub, boot tags', inputs=[], outputs=['nor_816.bin', 'qstub.bin', 'atags.bin'], fn=small, code='1'))
    return S


OUTPUTS = ('q_image.bin', 'nand_q.img', 'qstub.bin', 'atags.bin', 'cfg.txt', 'crc8.bin') + tuple(f for f, at in NOR)


def kss_env(r):
    return {}


def kss_argv(r):
    """a stand-in for the function processor on the link (its own firmware is not joined yet, docs sections 3.3 to 3.6): the configuration
    record 2401 built at set-up from the unit's default coding, the ready message 1A04, the vehicle state 1B6C = 0A ("driving"), and every
    100 ms the safety messages (gear data 220B, check-control data 2209) with their counters and CRCs; it recovers from frames the cluster
    cancels (-R) and asks for a transaction soon after the link goes idle (-A)"""
    return [sys.executable, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 'run', 'minidig_link.py'),
            os.path.join(r.rd, 'link'), '100000000', '-R30', '-A50', '--g45-safety=' + os.path.join(r.dir, 'crc8.bin'),
            '2401:@' + os.path.join(r.dir, 'cfg.txt'), '+300', '1a04:01', '1b6c:0a', '*100']


def gss_env(r):
    # the link's lines (docs section 3.2): ready output GPIO1 pin 0, request input GPIO5 pin 30 (the MINI's is pin 14)
    # fast link handling and the gap after a ready change, as for the G30 High (docs section 3.2)
    return dict(MINIDIG_LOG='1', MINIDIG_PINS='1', MINIDIG_REQ='5.30', MINIDIG_LINKFAST='1', MINIDIG_LINKGAP='1.0:200000', MINIDIG_NAND=os.path.join(r.state, 'nand_q.img'), MINIDIG_LINK=os.path.join(r.rd, 'link'), MINIDIG_GPUTRACE=os.path.join(r.rd, 'gt'), MINIDIG_GTIMER_HZ='396000000')


def gss_argv(r):
    D = r.dir
    a = [r.qemu, '-M', 'minidig', '-smp', '1', '-m', '1G', '-display', 'none', '-monitor', 'none',
         '-serial', 'file:' + os.path.join(r.rd, 'q_ser0.txt'), '-serial', 'file:' + os.path.join(r.rd, 'q_ser1.txt'),
         '-device', 'loader,file=%s,addr=0x%X,force-raw=on' % (os.path.join(D, 'q_image.bin'), ENTRY),
         '-device', 'loader,file=%s,addr=0x10000100,force-raw=on' % os.path.join(D, 'atags.bin')]
    for f, at in NOR:
        a += ['-device', 'loader,file=%s,addr=0x%X,force-raw=on' % (os.path.join(D, f), at)]
    a += ['-device', 'loader,file=%s,addr=0x10000000,force-raw=on' % os.path.join(D, 'qstub.bin'), '-device', 'loader,addr=0x10000000,cpu-num=0',
          '-action', 'watchdog=none', '-d', 'unimp,guest_errors', '-D', os.path.join(r.rd, 'q_log.txt')]
    return a


def state_files(r):
    """the unit's NAND, kept between runs like a real unit's: made from the set-up's image when missing or older"""
    import shutil, subprocess
    os.makedirs(r.state, exist_ok=True)
    n = os.path.join(r.state, 'nand_q.img'); src = os.path.join(r.dir, 'nand_q.img')
    if not os.path.exists(n) or os.path.getmtime(n) < os.path.getmtime(src):
        subprocess.run(['cp', '-c', src, n], capture_output=True)
        if not os.path.exists(n): shutil.copyfile(src, n)
