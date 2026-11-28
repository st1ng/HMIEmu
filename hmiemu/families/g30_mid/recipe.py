"""Family g30-mid: set-up steps and the run recipe (docs/families/g30-mid.md).

Set-up (into <work>/g30-mid): units 3317 and 331B (function processor), 3318, 3319 and 331A (graphics unit) from the PSdZ folder; the
graphics unit's image as in RAM (integrity_image.py) with two patches; its storage: the NAND image with area 3 (unit 331A), the record on
blocks 0..4 and the directory for the NOR flash (g30mid_storage.py); the boot loader's table (blank, all zero); the boot stub; the link
catalogue (link_catalogue.py, for developers); the function processor's image and the stand-in memory of the remote display module.

Run: both processors started together (as in the lab), joined by their link; the same ports as g30-high without video."""
import os
import struct
import subprocess
import sys

from hmiemu.setup import steps
from hmiemu.families.g30_high.recipe import py, ROOT  # noqa: F401  (same helpers)

FAMILY = 'g30-mid'
UNITS_GSS = ('3318', '3319', '331a')
UNITS_KSS = ('3317', '331b')
DISPLAYS = {(1280, 480): 'cluster', (800, 480): 'hud'}
PORTS = ('power', 'can', 'someip')
GSS_DELAY = 0.0
KSS_BASE = 0x01080000
# the graphics unit's two patches (as for the MINI), found by their shape in the kernel part (the first 2 MB), so that every version
# works (005_012_002: 0x100CB58B and 0x10028D72; 006_016_000: 0x100CE58B and 0x100294A2): the kernel's cache level check
# ('ubfx r0, rX, #21, #3; cmp r0, #1; beq' -> the branch made unconditional) and its wait for the temperature sensor's "finished" bit
# ('ldr r2, [r3]; dmb; lsls r2, r2, #29; bpl <back>' -> the branch made a no-op). Each: pattern, offset from the match, new bytes.
GSS_PATCHES = ((rb'.\x0a\xe2\xe7\x01\x00\x50\xe3...\x0a', 11, b'\xea'),
               (rb'\x1a\x68\xbf\xf3\x5f\x8f\x52\x07.\xd5', 8, b'\x00\xbf'))
GSS_ENTRY = 0x10011000


def setup_steps(ctx):
    D = ctx.dir; found = {}
    for u in UNITS_GSS + UNITS_KSS:
        f = steps.find_unit(ctx.psdz, u)
        if not f and u != '331b':
            raise steps.SetupError('unit swfl_%08x is not in %s (the g30-mid family needs units %s)' % (int(u, 16), ctx.psdz, ', '.join(UNITS_GSS + UNITS_KSS)))
        if f: found[u] = f
    S = []
    for u in sorted(found):
        def unpack(u=u):
            py('swfl_unpack.py', found[u][0], os.path.join(D, u + '.bin'))
            return dict(unit=u, version=found[u][2], source=found[u][0])
        S.append(dict(id='unit_' + u, text='unpack unit %s version %s' % (u, found[u][2]), inputs=[found[u][0], found[u][1]], outputs=[u + '.bin'], fn=unpack))

    def image():
        py('integrity_image.py', '3318.bin', '3318_full.bin', cwd=D)
        d = bytearray(open(os.path.join(D, '3318_full.bin'), 'rb').read())
        import re
        places = []
        for pat, off, new in GSS_PATCHES:
            hits = list(re.finditer(pat, bytes(d[:0x200000]), re.S))
            if len(hits) != 1: raise steps.SetupError('3318: patch pattern found %d times, not once (another software version?)' % len(hits))
            a = hits[0].start() + off; d[a:a + len(new)] = new; places.append('%08X' % (GSS_ENTRY + a))
        steps.write_atomic(os.path.join(D, 'q_image.bin'), d)
        return dict(patches=places)
    S.append(dict(id='image', text='graphics unit: image as in RAM, two patches', inputs=['3318.bin'], outputs=['3318_full.bin', 'q_image.bin'], fn=image, code='2'))

    def storage():
        py('g30mid_storage.py', '331a.bin', 'nand_q.img', 'dir.bin', '3318_full.bin', cwd=D)
        steps.write_atomic(os.path.join(D, 'nor_820.bin'), bytes(0x1000))
    S.append(dict(id='storage', text='graphics unit: NAND image (area 3 = unit 331A, record), NOR directory, boot loader table',
                  inputs=['331a.bin', '3318_full.bin'], outputs=['nand_q.img', 'dir.bin', 'nor_820.bin'], fn=storage))

    def stub():
        code = [0xE3A00000, 0xE3A01000, 0xE59F2000, 0xE59FF000, 0x10000100, GSS_ENTRY]
        steps.write_atomic(os.path.join(D, 'qstub.bin'), struct.pack('<%dI' % len(code), *code))
        steps.write_atomic(os.path.join(D, 'atags.bin'), struct.pack('<5I', 5, 0x54410001, 0, 0x1000, 0) + struct.pack('<4I', 4, 0x54410002, 0x20000000, 0x10000000) + struct.pack('<2I', 0, 0))
    S.append(dict(id='stub', text='graphics unit: boot stub and boot tags', inputs=[], outputs=['qstub.bin', 'atags.bin'], fn=stub, code='1'))

    def catalogue():
        # developers only; the table addresses in link_catalogue.py are those of 3318 version 005_012_002: other versions get a note instead
        try: py('link_catalogue.py', 'g30-mid', '3318_full.bin', 'link_catalogue.json', cwd=D)
        except steps.SetupError as e:
            import json
            json.dump({'note': 'catalogue tables not known for this version of 3318: %s' % e}, open(os.path.join(D, 'link_catalogue.json'), 'w'))
            return dict(catalogue='not known for this version')
    S.append(dict(id='catalogue', text='link catalogue (developers)', inputs=['3318_full.bin'], outputs=['link_catalogue.json'], fn=catalogue))

    def kss():
        d = open(os.path.join(D, '3317.bin'), 'rb').read()
        steps.write_atomic(os.path.join(D, 'k_image.bin'), d)
        if not os.path.exists(os.path.join(D, '331b.bin')):   # the second unit's stand-in: every entry returns at once (mov r0, #0; bx lr)
            steps.write_atomic(os.path.join(D, '331b_stub.bin'), struct.pack('<2I', 0xE3A00000, 0xE12FFF1E) * 4096)
        py('g30_remote_mem.py', os.path.join(D, 'arhmem.bin'))
    S.append(dict(id='kss', text='function processor: image and the stand-in memory of the remote module', inputs=['3317.bin'],
                  outputs=['k_image.bin', 'arhmem.bin'], fn=kss, code='1'))
    return S


OUTPUTS = ('k_image.bin', 'q_image.bin', 'nand_q.img', 'dir.bin', 'nor_820.bin', '3318.bin', '3319.bin', 'qstub.bin', 'atags.bin', 'arhmem.bin')


def kss_env(r):
    hold0 = ('B0600610=80/C0 B0600614=80/C0 B0600618=80/C0 B060061c=80/C0 B0600620=80/C0 B0600624=80/C0 B0600628=80/C0 B060062c=80/C0 '
             'B0600284=500/10500 B0C00004=80000000/80000000 B0A00248=100/100 B0600180=70000/70000 B0618004=1/1 B0600384=2000000/2000000 '
             'B0C00044=80000000/80000000 B0B40004=10000/10000 B0B40014=10000/10000')
    return dict(MINIKSS_RAM='1A00000:200000', MINIKSS_EEPROM=os.path.join(r.state, 'eep.bin'), MINIKSS_CAN=os.path.join(r.rd, 'can'),
                MINIKSS_LINK=os.path.join(r.rd, 'link'), MINIKSS_ARHREG='300000=11000000', MINIKSS_ARHMEM='17f2000:' + os.path.join(r.dir, 'arhmem.bin'),
                MINIKSS_HOLD=hold0, MINIKSS_LOG='3')


def kss_argv(r):
    u2 = os.path.join(r.dir, '331b.bin')
    if not os.path.exists(u2): u2 = os.path.join(r.dir, '331b_stub.bin')
    return [r.qemu, '-M', 'minikss', '-display', 'none', '-monitor', 'none', '-serial', 'none',
            '-device', 'loader,file=%s,addr=0x%X,force-raw=on' % (os.path.join(r.dir, 'k_image.bin'), KSS_BASE),
            '-device', 'loader,file=%s,addr=0x017E8000,force-raw=on' % u2,
            '-device', 'loader,addr=0x%X,cpu-num=0' % KSS_BASE, '-d', 'unimp', '-D', os.path.join(r.rd, 'k_log.txt')]


def gss_env(r):
    return dict(MINIDIG_LOG='1', MINIDIG_NAND=os.path.join(r.state, 'nand_q.img'), MINIDIG_LINK=os.path.join(r.rd, 'link'),
                MINIDIG_GPUTRACE=os.path.join(r.rd, 'gt'), MINIDIG_GTIMER_HZ='396000000', MINIDIG_REQ='5.30')


def gss_argv(r):
    D = r.dir
    a = [r.qemu, '-M', 'minidig', '-smp', '1', '-m', '1G', '-display', 'none', '-monitor', 'none',
         '-serial', 'file:' + os.path.join(r.rd, 'q_ser0.txt'), '-serial', 'file:' + os.path.join(r.rd, 'q_ser1.txt'),
         '-device', 'loader,file=%s,addr=0x%X,force-raw=on' % (os.path.join(D, 'q_image.bin'), GSS_ENTRY),
         '-device', 'loader,file=%s,addr=0x10000100,force-raw=on' % os.path.join(D, 'atags.bin')]
    for f, at in (('nor_820.bin', 0x08200000), ('3318.bin', 0x08220000), ('3319.bin', 0x08E00000), ('dir.bin', 0x09FC0000), ('dir.bin', 0x09FE0000)):
        a += ['-device', 'loader,file=%s,addr=0x%X,force-raw=on' % (os.path.join(D, f), at)]
    a += ['-device', 'loader,file=%s,addr=0x10000000,force-raw=on' % os.path.join(D, 'qstub.bin'), '-device', 'loader,addr=0x10000000,cpu-num=0']
    if r.net: a += ['-nic', 'socket,udp=127.0.0.1:%d,localaddr=127.0.0.1:%d' % r.net]
    a += ['-action', 'watchdog=none', '-d', 'unimp,guest_errors', '-D', os.path.join(r.rd, 'q_log.txt')]
    return a


def state_files(r):
    import shutil
    os.makedirs(r.state, exist_ok=True)
    n = os.path.join(r.state, 'nand_q.img'); src = os.path.join(r.dir, 'nand_q.img')
    if not os.path.exists(n) or os.path.getmtime(n) < os.path.getmtime(src):
        subprocess.run(['cp', '-c', src, n], capture_output=True)
        if not os.path.exists(n): shutil.copyfile(src, n)
