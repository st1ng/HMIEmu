"""Family mini-digital: set-up steps and the run recipe (docs/families/mini-digital.md).

Set-up (into <work>/mini-digital): units 6690, 6691, 6694 (graphics unit, NOR) and 6692 (NAND container) from the PSdZ folder; the kernel
part as the boot loader places it in RAM (6690_ram.bin) and the whole image as in RAM (minidig_image.py) with two patches; the NAND image
(minidig_nand.py); the boot loader's table of software units (blank, all zero); the boot stub; the link catalogue (developers); the
configuration message's content for the stand-in function processor (all zero).

Run: the graphics unit on the QEMU board minidig. The function processor's own firmware is not joined yet: a stand-in
(hmiemu/run/minidig_link.py) plays it on the link and sends only the configuration (message 2301, all zero) and the two "ready"
messages (1720, 1723), so the unit has no CAN port; the ports are power and MOST. MOST: the unit's MediaLB (MLB150: channel tables, DMA pages and
interrupt in the board) is served by the MOST interface chip stand-in hmiemu/ports/inic_minidig.py (docs/families/mini-digital.md section 7.2)."""
import os
import struct

from hmiemu.setup import steps
from hmiemu.families.g30_high.recipe import py

FAMILY = 'mini-digital'
UNITS = ('6690', '6691', '6694', '6692')
DISPLAYS = {(368, 480): 'cluster', (480, 240): 'hud'}      # the centre display and the 480 x 240 HUD (HudFbServer_480x240; the unit's other HUD mode, 800 x 480, is not drawn): the unit is run coded for the HUD (HMIEMU_MINI_HUD=0 for one without)
PORTS = ('power', 'most', 'can')
CAN_BUS = 'link'                                            # the "CAN" port carries the link's messages: the stand-in for the function processor takes the id as the link message's (controls.json)
GSS_DELAY = 1.0
FLIP = False
FLIP_DISPLAYS = ('hud',)                     # the unit draws its HUD for the windscreen optics, upside down against the instrument display: the picture is turned over so that it reads (docs section 8)
WAKE_ON_CAN = False
RUNNING_TEXT = 'running; the function processor is a stand-in that plays the configuration, the terminal state, the HUD status and what the controls set (ignition, speed) as link messages'
ENTRY = 0x10310000
VERSION = '008_000_000'
# the kernel's part of 6690 as the boot loader places it (sections .text, .rodata, .data; docs section 2), for version 008_000_000
RAM_PARTS = ((0, 0, 0xC139C), (0xC13A0, 0xC139C, 0x4168), (0xC5520, 0xC5504, 0x63A0))
RAM_SIZE = 0xCB8C0
# two patches as for the other i.MX6 clusters: the cache level check (conditional branch made unconditional) and the temperature
# sensor wait (a backward conditional branch made a no-op)
PATCHES = ((0x103B97DB, 0x0A, b'\xea'), (0x10318E77, 0xD5, b'\x00\xbf'))


def setup_steps(ctx):
    D = ctx.dir; found = {}
    for u in UNITS:
        f = steps.find_unit(ctx.psdz, u)
        if not f: raise steps.SetupError('unit swfl_%08x is not in %s (the mini-digital family needs units %s)' % (int(u, 16), ctx.psdz, ', '.join(UNITS)))
        found[u] = f
    if found['6690'][2] != VERSION:
        raise steps.SetupError('graphics unit 6690 version %s: the section places and patches are known only for %s' % (found['6690'][2], VERSION))
    S = []
    for u in UNITS:
        def unpack(u=u):
            py('swfl_unpack.py', found[u][0], os.path.join(D, u + '.bin'))
            return dict(unit=u, version=found[u][2], source=found[u][0])
        S.append(dict(id='unit_' + u, text='unpack unit %s version %s' % (u, found[u][2]), inputs=[found[u][0], found[u][1]], outputs=[u + '.bin'], fn=unpack))

    def image():
        d = open(os.path.join(D, '6690.bin'), 'rb').read(); r = bytearray(RAM_SIZE)
        for dst, src, n in RAM_PARTS: r[dst:dst + n] = d[src:src + n]
        steps.write_atomic(os.path.join(D, '6690_ram.bin'), r)
        py('minidig_image.py', cwd=D)
        img = bytearray(open(os.path.join(D, '6690_full.bin'), 'rb').read())
        for a, want, new in PATCHES:
            o = a - ENTRY
            if img[o] != want: raise steps.SetupError('6690: unexpected byte at %08X (another software version?)' % a)
            o0 = o if len(new) == 1 else o - 1
            img[o0:o0 + len(new)] = new
        steps.write_atomic(os.path.join(D, 'q_image.bin'), img)
    S.append(dict(id='image', text='graphics unit: image as in RAM, two patches', inputs=['6690.bin'], outputs=['6690_ram.bin', '6690_full.bin', 'q_image.bin'], fn=image, code='1'))

    def nand():
        py('minidig_nand.py', '6692.bin', 'nand_q.img', cwd=D)
    S.append(dict(id='nand', text='graphics unit: NAND image from container 6692', inputs=['6692.bin'], outputs=['nand_q.img'], fn=nand))

    def small():
        steps.write_atomic(os.path.join(D, 'nor_816.bin'), bytes(0x1000))       # the boot loader's table of software units, empty
        code = [0xE3A00000, 0xE3A01000, 0xE59F2000, 0xE59FF000, 0x10000100, ENTRY]
        steps.write_atomic(os.path.join(D, 'qstub.bin'), struct.pack('<%dI' % len(code), *code))
        steps.write_atomic(os.path.join(D, 'atags.bin'), struct.pack('<5I', 5, 0x54410001, 0, 0x1000, 0) + struct.pack('<4I', 4, 0x54410002, 0x20000000, 0x10000000) + struct.pack('<2I', 0, 0))
        steps.write_atomic(os.path.join(D, 'cfg0.txt'), ('00' * 110 + '\n').encode())
    S.append(dict(id='small', text='boot loader table, boot stub, boot tags, configuration for the stand-in', inputs=[], outputs=['nor_816.bin', 'qstub.bin', 'atags.bin', 'cfg0.txt'], fn=small, code='1'))

    def catalogue():
        py('link_catalogue.py', 'mini-digital', '6690_full.bin', 'link_catalogue.json', cwd=D)
    S.append(dict(id='catalogue', text='link catalogue (developers)', inputs=['6690_full.bin'], outputs=['link_catalogue.json'], fn=catalogue))
    return S


OUTPUTS = ('q_image.bin', 'nand_q.img', 'nor_816.bin', '6690.bin', '6691.bin', '6694.bin', 'qstub.bin', 'atags.bin', 'cfg0.txt')


def hud_on():
    """the unit is coded for the HUD and its HUD status is played (docs/families/mini-digital.md section 8) unless HMIEMU_MINI_HUD is 0"""
    return os.environ.get('HMIEMU_MINI_HUD', '1') not in ('', '0')


def kss_env(r):
    return {}


def kss_argv(r):
    """the stand-in for the function processor (not the unit's own firmware): configuration, then the two ready messages"""
    import sys
    # The configuration the unit is run with: the set-up's all-zero record with the coded parts the HMI needs for its whole picture (docs/families/mini-digital.md section 9,
    # mini-digital-guidance.md section 6): byte 40 bit 0 and byte 44 bit 2 (the Kombi selection may show navigation in the instrument display; the top and bottom bars of its
    # picture come with it), and for the HUD byte 42 bit 1 (HUD installed, signal 0x203, read by the unit at 0x4233FC), byte 60 bit 0 (the HUD frame, signal 0x1EE) and byte 59 (its
    # timing x 100, signal 0x1F0). Developers: HMIEMU_MINI_CFG=<index>:<hex byte>[,...] sets other configuration bytes after these (110 in all; 'all:FF' = every byte).
    b = bytearray(bytes.fromhex(open(os.path.join(r.dir, 'cfg0.txt')).read().strip()))
    b[40] |= 1; b[44] |= 4
    if hud_on():
        b[42] |= 2; b[60] |= 1
        if not b[59]: b[59] = 10
    for part in filter(None, os.environ.get('HMIEMU_MINI_CFG', '').split(',')):
        k, _, v = part.partition(':')
        if k == 'all': b = bytearray([int(v, 16)] * len(b))
        else: b[int(k)] = int(v, 16)
    cfg = os.path.join(r.rd, 'cfg_dev.txt'); open(cfg, 'w').write(b.hex() + '\n')
    hud = hud_on()
    # with the HUD (the default): what the HMI needs to draw its HUD (docs/families/mini-digital.md section 8): terminal 15 switched on once the HMI is up (the wait ?1910: its first output request to the function processor; message 1720 is the terminal state, bit 0 T30B, 2 TR, 3 T15, 4 T50: the
    # HUD stays dark without the T15 change), the display and HUD status messages 1803 / 1985 through start-up, ready, display on (signals 0x57 / 0xF4 -> evHC_Status_*), the HUD position 1A67 / 1A68 (-> evFrameHUD_On)
    ready = ['?1910', '+1500', '1720:1d']          # terminal 15 on once the HMI has started (the Kombi selection 'navigation', link message 1A1D = 0x0400, comes with the head unit's guidance: controls.json, guidance link_on)
    hud_msgs = ready + (['1803:01', '1985:01', '+2000', '1803:02', '1985:02', '+2000', '1803:03', '1985:03', '+2000', '1a67:05', '1a68:05'] if hud else [])
    extra = [x for x in os.environ.get('HMIEMU_MINI_LINK', '').split(',') if x]      # developers: more link messages after the ready ones ('+MS' pause, 'IDID:DATA', '*MS' cyclic), e.g. +2000,1937:5800 (88 km/h)
    return [sys.executable, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 'run', 'minidig_link.py'),
            os.path.join(r.rd, 'link'), '100000000', '2301:@' + cfg, '+300', '1720:01', '1723:01'] + hud_msgs + extra + ['--live=' + os.path.join(r.rd, 'can.in')]


def gss_env(r):
    e = dict(MINIDIG_LOG='1', MINIDIG_NAND=os.path.join(r.state, 'nand_q.img'), MINIDIG_LINK=os.path.join(r.rd, 'link'),
             MINIDIG_GPUTRACE=os.path.join(r.rd, 'gt'))
    if getattr(r, 'inic_port', None): e['MINIDIG_INIC'] = str(r.inic_port)               # the MOST interface chip stand-in (MediaLB channels of the board)
    # the stand-in's messages from the MOST port are delivered one per tick: at the board's default of a second the unit's registry questions (six FBlocks at once,
    # again every second) are answered too slowly and its start-up stalls in most runs; a quarter of a second makes it reliable (mini-digital-guidance.md section 13)
    e['MINIDIG_INIC_TICK_MS'] = os.environ.get('MINIDIG_INIC_TICK_MS', '250')
    if os.environ.get('HMIEMU_MINI_VIDEO'):                                              # developers: the video unit's pictures (the unit's own VP8 clips in container 6692: the MINI logo animations, docs section 7.3)
        store = os.path.join(r.dir, 'vpu_store.bin')                                      # decoded with ffmpeg once (about 28 MB), then kept
        if not os.path.exists(store): py('vpu_frames.py', os.path.join(r.dir, '6692.bin'), store)
        e['MINIDIG_VPUFRAMES'] = store
    return e


def gss_argv(r):
    D = r.dir
    a = [r.qemu, '-M', 'minidig', '-smp', '1', '-m', '1G', '-display', 'none', '-monitor', 'none',
         '-serial', 'file:' + os.path.join(r.rd, 'q_ser0.txt'), '-serial', 'file:' + os.path.join(r.rd, 'q_ser1.txt'),
         '-device', 'loader,file=%s,addr=0x%X,force-raw=on' % (os.path.join(D, 'q_image.bin'), ENTRY),
         '-device', 'loader,file=%s,addr=0x10000100,force-raw=on' % os.path.join(D, 'atags.bin')]
    for f, at in (('nor_816.bin', 0x08160000), ('6690.bin', 0x08180000), ('6691.bin', 0x09420000), ('6694.bin', 0x09BA0000)):
        a += ['-device', 'loader,file=%s,addr=0x%X,force-raw=on' % (os.path.join(D, f), at)]
    a += ['-device', 'loader,file=%s,addr=0x10000000,force-raw=on' % os.path.join(D, 'qstub.bin'), '-device', 'loader,addr=0x10000000,cpu-num=0',
          '-action', 'watchdog=none', '-d', 'unimp,guest_errors', '-D', os.path.join(r.rd, 'q_log.txt')]
    if os.environ.get('HMIEMU_DEV_GDB'):                          # developers: QEMU's debugger port for hmiemu/run/qgdb.py (the guest runs until a client stops it)
        a += ['-gdb', 'tcp::%d' % int(os.environ['HMIEMU_DEV_GDB'])]
        if os.environ.get('HMIEMU_DEV_PAUSE'): a += ['-S']        # and wait there for the debugger's first 'continue' (to catch the very first accesses)
    if os.environ.get('HMIEMU_DEV_QEMU_ARGS'):                    # developers: more QEMU options, e.g. '-dfilter 0x400000..0x7c0000 -d in_asm' (the last -d wins: add unimp,guest_errors)
        import shlex
        a += shlex.split(os.environ['HMIEMU_DEV_QEMU_ARGS'])
    return a


def state_files(r):
    import shutil, subprocess
    os.makedirs(r.state, exist_ok=True)
    n = os.path.join(r.state, 'nand_q.img'); src = os.path.join(r.dir, 'nand_q.img')
    if not os.path.exists(n) or os.path.getmtime(n) < os.path.getmtime(src):
        subprocess.run(['cp', '-c', src, n], capture_output=True)
        if not os.path.exists(n): shutil.copyfile(src, n)
