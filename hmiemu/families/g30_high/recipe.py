"""Family g30-high: set-up steps and the run recipe (docs/families/g30-high.md).

Set-up (into <work>/g30-high): units 3313..3316 from the PSdZ folder; the graphics unit's boot container unpacked into its RAM image
with the two patches found by pattern; the NAND image with unit 3316 as the firmware's file 0x40 and the file table; the NOR image
(3314, 3315, the tail of 3316, the file table in sectors 37 and 38); the boot stub with the boot loader's register settings; the
function processor's image with the coding stand-in and the link timing accommodation; the stand-in memories of the display module
and of the head-up display's projector.

Run: the function processor (QEMU board minikss) and, 4 s later, the graphics unit (board minidig) joined by their link; the GPU
command stream goes through spool.py to liverender.py; the ports of docs/INTERFACE.md are bridged to the boards' inputs."""
import os
import shutil
import struct
import subprocess
import sys

from hmiemu.setup import steps
from hmiemu.setup.fwcodec import movw_movt

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
SETUP = os.path.join(ROOT, 'hmiemu', 'setup')

FAMILY = 'g30-high'
UNITS = ('3313', '3314', '3315', '3316')
DISPLAYS = {(1920, 720): 'cluster', (800, 480): 'hud'}
PORTS = ('power', 'can', 'someip', 'video')

# The function processor's coding (docs/families/g30-high.md, section 7.5): the default coding block in the image (found by
# find_coding), the stamp at +584 (7 bytes; all FF = never coded), "HUD installed" = area 0 byte 59 bit 2, "navigation drawn by the
# cluster in the HUD" = area 0 byte 31 bit 2.
AREA_OFFSETS = (0, 0x80, 0x17C, 0x1FC, 0x23C, 0x2FC, 0x37C, 0x3AC, 0x3EC, 0x46C, 0x4EC, 0x4F3)
FLASH = 0x01000000
# The stamp the set-up writes into the coding block (our own seven characters, no vehicle's number); a sender makes the unit "coded"
# by sending the same characters in CAN message 380 (controls.json, signal vin).
STAMP = 'HMIEMU7'
# g30high_nand.py runs the application's own checksum routines at addresses known for this version of unit 3314
NAND_VERSIONS = ('005_010_007',)


def find_coding(d):
    """the places the kss step changes, found by their shape (005_010_007: table 0112A528, block 0112A554, time-out 01060382):
    the coding area table (the twelve area offsets as 16-bit words; the default block follows 2Ch bytes after it) and the link's
    packet time-out ('movw r0, #10000' followed by 'movs r1, #8')"""
    t = struct.pack('<12H', *AREA_OFFSETS); i = d.find(t)
    if i < 0 or d.find(t, i + 1) >= 0: raise steps.SetupError('3313: the coding area table was not found once (another software version?)')
    hits = [o for o in range(0, len(d) - 6, 2) if movw_movt(d, o) == ('movw', 0, 10000) and d[o + 4:o + 6] == struct.pack('<H', 0x2108)]
    if len(hits) != 1: raise steps.SetupError('3313: the link time-out was not found once (%d places)' % len(hits))
    return dict(table=FLASH + i, block=FLASH + i + 0x2C, link_timeout=FLASH + hits[0])


def py(script, *args, exe=None, cwd=None):
    r = subprocess.run([exe or sys.executable, os.path.join(SETUP, script)] + list(args), cwd=cwd, capture_output=True, text=True)
    if r.returncode != 0: raise steps.SetupError('%s failed: %s' % (script, (r.stderr or r.stdout).strip()[-400:]))
    return r.stdout


def thumb_movw(rd, imm):
    """the 32-bit Thumb-2 'movw rd, #imm' as bytes (little-endian half words)"""
    h1 = 0xF240 | ((imm >> 11) & 1) << 10 | (imm >> 12) & 0xF
    h2 = ((imm >> 8) & 7) << 12 | rd << 8 | imm & 0xFF
    return struct.pack('<HH', h1, h2)


def setup_steps(ctx):
    D = ctx.dir; psdz = ctx.psdz; found = {}
    for u in UNITS:
        f = steps.find_unit(psdz, u)
        if not f: raise steps.SetupError('unit swfl_%08x is not in %s (the g30-high family needs units %s)' % (int(u, 16), psdz, ', '.join(UNITS)))
        found[u] = f
    S = []

    for u in UNITS:
        def unpack(u=u):
            py('swfl_unpack.py', found[u][0], os.path.join(D, u + '.bin'))
            return dict(unit=u, version=found[u][2], source=found[u][0])
        S.append(dict(id='unit_' + u, text='unpack unit %s version %s' % (u, found[u][2]), inputs=[found[u][0], found[u][1]], outputs=[u + '.bin'], fn=unpack))

    def boot():
        if os.path.isdir(os.path.join(D, 'boot')): shutil.rmtree(os.path.join(D, 'boot'))
        out = py('norboot_unpack.py', '3314.bin', 'boot', '--full', 'full.bin', '--patch', cwd=D)
        if out.count('patch:') != 2: raise steps.SetupError('norboot_unpack.py did not find both patches: %s' % out[-300:])
    S.append(dict(id='boot', text='graphics unit: boot container to RAM image (two patches)', inputs=['3314.bin'], outputs=['full.bin'], fn=boot, code='2'))

    def nand():
        if not os.path.exists(os.path.join(D, 'boot', '49800000.bin')) or found['3314'][2] not in NAND_VERSIONS:
            raise steps.SetupError('graphics unit 3314 version %s: the NAND image builder knows the places of the firmware\'s checksum '
                                   'routines in version %s only; a PSdZ folder with that version of units 3313..3316 is needed'
                                   % (found['3314'][2], ', '.join(NAND_VERSIONS)))
        from hmiemu.run import tools
        exe = tools.python_with('unicorn')
        py('g30high_nand.py', D, exe=exe)
    S.append(dict(id='nand', text='graphics unit: NAND image with unit 3316 and its file table (runs two firmware routines in unicorn)',
                  inputs=['3316.bin', 'full.bin'], outputs=['nand.img', 'flt.bin'], fn=nand))

    def nor():
        # pieces laid over each other the way flash programming does it (a bit once 0 stays 0): erased = FF
        import numpy as np
        B = 0x08320000; E = 0x0A000000; img = np.full(E - B, 0xFF, np.uint8)
        for f, a, o in (('3314.bin', 0x08320000, 0), ('3315.bin', 0x08340000, 0), ('3316.bin', 0x08370000, 0x2B50000), ('flt.bin', 0x084A0000, 0), ('flt.bin', 0x084C0000, 0)):
            d = np.frombuffer(open(os.path.join(D, f), 'rb').read()[o:], np.uint8)[:E - a]
            img[a - B:a - B + len(d)] &= d
        steps.write_atomic(os.path.join(D, 'nor.bin'), img.tobytes())
    S.append(dict(id='nor', text='graphics unit: NOR image (3314, 3315, the description table of 3316, the file table)',
                  inputs=['3314.bin', '3315.bin', '3316.bin', 'flt.bin'], outputs=['nor.bin'], fn=nor))

    def stub():
        # register writes the boot loader would have made: the clock tree values the kernel insists on (CCM CSCDR3, CBCMR) and the
        # hardware layout number 2 in the boot loader's data table (00922000); then r0 = r1 = 0, r2 = boot tags, jump to the kernel
        w = ((0x020C403C, 0x00010841), (0x020C4018, 0x00222324), (0x00922000, 2)); n = 3 * len(w); lit = []
        for a, v in w: lit += [a, v]
        code = []
        for i in range(len(w)):
            off3 = (n + 4 + 2 + 2 * i) - (3 * i + 2); off4 = (n + 4 + 2 + 2 * i + 1) - (3 * i + 1 + 2)
            code += [0xE59F3000 | (off3 * 4), 0xE59F4000 | (off4 * 4), 0xE5834000]
        code += [0xE3A00000, 0xE3A01000, 0xE59F2000, 0xE59FF000, 0x10000100, 0x10800000] + lit
        steps.write_atomic(os.path.join(D, 'qstub.bin'), struct.pack('<%dI' % len(code), *code))
        steps.write_atomic(os.path.join(D, 'atags.bin'), struct.pack('<5I', 5, 0x54410001, 0, 0x1000, 0) + struct.pack('<4I', 4, 0x54410002, 0x20000000, 0x10000000) + struct.pack('<2I', 0, 0))
    S.append(dict(id='stub', text='graphics unit: boot stub and boot tags', inputs=[], outputs=['qstub.bin', 'atags.bin'], fn=stub, code='1'))

    def kss():
        d = bytearray(open(os.path.join(D, '3313.bin'), 'rb').read())
        at = lambda a: a - FLASH
        C = find_coding(d)
        blk = C['block']; stamp = d[at(blk + 0x584):at(blk + 0x584) + 7]
        if stamp != b'\xff' * 7: raise steps.SetupError('3313: the default coding block at %08X is not the never-coded one' % blk)
        m = movw_movt(d, at(C['link_timeout']))
        if m != ('movw', 0, 10000): raise steps.SetupError('3313: the link time-out (movw r0, #10000) is not at %08X' % C['link_timeout'])
        # an accommodation of the emulation: 60 ms instead of 10 ms for a link packet (the emulated graphics unit is slower)
        d[at(C['link_timeout']):at(C['link_timeout']) + 4] = thumb_movw(0, 60000)
        # coding stand-in (the unit's EEPROM format is not known): the stamp, "HUD installed", "navigation in the HUD"
        d[at(blk + 0x584):at(blk + 0x584) + 7] = STAMP.encode()
        d[at(blk + 0x59)] |= 0x04
        d[at(blk + 0x31)] |= 0x04
        steps.write_atomic(os.path.join(D, 'k_image.bin'), d)
        return dict(stamp=STAMP, coding_block='%08X' % blk, link_timeout='%08X' % C['link_timeout'])
    S.append(dict(id='kss', text='function processor: image with the coding stand-in (stamp, HUD installed, HUD navigation) and the link time-out',
                  inputs=['3313.bin'], outputs=['k_image.bin'], fn=kss, params=dict(stamp=STAMP), code='2'))

    def remote():
        py('g30high_remote_mem.py', os.path.join(D, 'dfe_17f3000.bin'))
        py('g30high_hud_mem.py', os.path.join(D, '3313.bin'), os.path.join(D, 'hud_a2000.bin'))
    S.append(dict(id='remote', text='function processor: stand-in memories of the display module and the head-up display',
                  inputs=['3313.bin'], outputs=['dfe_17f3000.bin', 'hud_a2000.bin'], fn=remote))
    return S


OUTPUTS = ('k_image.bin', 'full.bin', 'nor.bin', 'nand.img', 'qstub.bin', 'atags.bin', 'dfe_17f3000.bin', 'hud_a2000.bin')


# ---- run ----

# the boards' logs (register accesses, link lines): developers' switch HMIEMU_DEV_BOARDLOG=0 turns them off
LOG_KSS = '0' if os.environ.get('HMIEMU_DEV_BOARDLOG') == '0' else '3'
LOG_GSS = '0' if os.environ.get('HMIEMU_DEV_BOARDLOG') == '0' else '1'

def kss_env(r):
    hold0 = ('B0600610=80/C0 B0600614=80/C0 B0600618=80/C0 B060061c=80/C0 B0600620=80/C0 B0600624=80/C0 B0600628=80/C0 B060062c=80/C0 '
             'B0600284=500/10500 B0C00004=80000000/80000000 B0A00248=100/100 B0600180=70000/70000 B0C00044=80000000/80000000 '
             'B0B40004=10000/10000 B0B40014=10000/10000')
    # held on top: DMA channels 2 and 3 "done", clock ready bit 3, the reset cause "warm start" (B0600384 = 100: a cold start drops its
    # only wake-up reason and goes to standby at once), the clock profile read-back
    hold = 'B0C000C4=80000000/80000000 B0C00084=80000000/80000000 B0600180=F0000/F0000 B0600384=100/ffffffff B06001ac=1f0b0b/ffffffff'
    return dict(MINIKSS_LINKU='0', MINIKSS_GDCU='1', MINIKSS_GDCREG='047204=01000000,044044=1', MINIKSS_ADC='31', MINIKSS_ADCVAL='200',
                MINIKSS_PINMAP='1.3=3.30,1.17=3.20', MINIKSS_RDYBIT='28', MINIKSS_LINKRAW='1', MINIKSS_LINKFAST='1', MINIKSS_EEPU='2',
                MINIKSS_SPIDELAY='1', MINIKSS_CANBASE='808400', MINIKSS_CANIRQ='62', MINIKSS_RAM='1A00000:200000',
                MINIKSS_EEPROM=os.path.join(r.state, 'eep.bin'), MINIKSS_CAN=os.path.join(r.rd, 'can'), MINIKSS_WAKE='9:78',
                MINIKSS_LINK=os.path.join(r.rd, 'link'), MINIKSS_ARHREG='50000=aaaa00aa,300000=aa000000',
                MINIKSS_ARHMEM='17f3000:' + os.path.join(r.dir, 'dfe_17f3000.bin'), MINIKSS_ARHMEM2='a2000:' + os.path.join(r.dir, 'hud_a2000.bin'),
                MINIKSS_ARHPAT='15000:20:4', MINIKSS_REQ='3.29', MINIKSS_RDY='1.3', MINIKSS_HOLD=hold0 + ' ' + hold, MINIKSS_LOG=LOG_KSS)


def dev_kpatch(r, img):
    """developers only (never used by the app): HMIEMU_DEV_KPATCH="<hex address>:<hex bytes> ..." patches a copy of the function
    processor's image for this run (for example the trace hook of hmiemu/dev/g30high_tracepatch.py)"""
    p = os.environ.get('HMIEMU_DEV_KPATCH')
    if not p: return img
    d = bytearray(open(img, 'rb').read())
    for q in p.split():
        a, h = q.split(':'); a = int(a, 16) - FLASH; b = bytes.fromhex(h); d[a:a + len(b)] = b
    out = os.path.join(r.rd, 'k_dev.bin'); open(out, 'wb').write(d)
    return out


HMI_VA_OFFSET = 0x8FF0000                  # the HMI's virtual address = offset in the graphics unit's RAM image (full.bin) minus this


def dev_gpatch(r, img):
    """developers only (never used by the app): patches of a copy of the graphics unit's RAM image for this run.
    HMIEMU_DEV_GPATCH="<hex HMI virtual address>:<hex bytes> ..." writes bytes (the HMI's data tables, for example its statechart);
    HMIEMU_DEV_NAVI_BOTH=1 keeps the statechart's navigation switch at "instrument display" for good, so that the head-up display's navigation and the
    instrument display's own guidance panel are both on (statechart.py; docs/families/g30-high.md, section 7.6). The HMI itself never allows both."""
    p = os.environ.get('HMIEMU_DEV_GPATCH'); both = os.environ.get('HMIEMU_DEV_NAVI_BOTH') == '1'
    if not p and not both: return img
    out = os.path.join(r.rd, 'full_dev.bin')
    if os.path.exists(out): os.remove(out)
    if subprocess.run(['cp', '-c', img, out], capture_output=True).returncode != 0: shutil.copyfile(img, out)
    with open(out, 'r+b') as f:
        for q in (p or '').split():
            a, h = q.split(':'); f.seek(int(a, 16) + HMI_VA_OFFSET); f.write(bytes.fromhex(h))
        if both:
            from . import statechart
            try: patches = statechart.navi_both_patches(open(img, 'rb').read())
            except ValueError as e:
                patches = []; sys.stderr.write('HMIEMU_DEV_NAVI_BOTH ignored: %s\n' % e)
            for at, word in patches: f.seek(at); f.write(struct.pack('<H', word))
    return out


def kss_argv(r):
    return [r.qemu, '-M', 'minikss', '-display', 'none', '-monitor', 'none', '-serial', 'none',
            '-device', 'loader,file=%s,addr=0x1000000,force-raw=on' % dev_kpatch(r, os.path.join(r.dir, 'k_image.bin')),
            '-device', 'loader,addr=0x1000000,cpu-num=0', '-d', 'unimp', '-D', os.path.join(r.rd, 'k_log.txt'),
            # the function processor's time follows the instructions it executes (4 ns each), not the host's clock: when the host
            # holds the emulation up, the firmware's 1 ms tick would else fall behind its free-running counter and its
            # task-rate supervision (watchdog manager) resets the unit - the link then stops and the picture freezes
            '-icount', 'shift=2,sleep=on'] + (
        # developers: QEMU's debugger port of the function processor for hmiemu/run/qgdb.py
        ['-gdb', 'tcp::%d' % int(os.environ['HMIEMU_DEV_KGDB'])] if os.environ.get('HMIEMU_DEV_KGDB') else [])


def gss_env(r):
    e = dict(MINIDIG_PINS='1', MINIDIG_LINKSPI='5', MINIDIG_LINKLE='1', MINIDIG_LINKFAST='1', MINIDIG_LINKGAP='1.3:200000',
             MINIDIG_LINK=os.path.join(r.rd, 'link'), MINIDIG_REQ='1.4', MINIDIG_GPUTRACE=os.path.join(r.rd, 'gt'),
             MINIDIG_CFI='8000000:8000000', MINIDIG_LOG=LOG_GSS, MINIDIG_NAND=os.path.join(r.state, 'nand.img'), MINIDIG_NANDID='01f1001d',
             MINIDIG_GTIMER_HZ='396000000')
    if LOG_GSS == '0': del e['MINIDIG_LOG']                    # the board logs whenever the variable is set
    if r.video_file: e.update(MINIDIG_CAPTURE=r.video_file + ':1', MINIDIG_CAPLIVE='1')
    return e


def gss_argv(r):
    D = r.dir
    a = [r.qemu, '-M', 'minidig', '-smp', '1', '-m', '1G', '-display', 'none', '-monitor', 'none',
         '-serial', 'file:' + os.path.join(r.rd, 'q_ser0.txt'), '-serial', 'file:' + os.path.join(r.rd, 'q_ser1.txt'),
         '-device', 'loader,file=%s,addr=0x10800000,force-raw=on' % dev_gpatch(r, os.path.join(D, 'full.bin')),
         '-device', 'loader,file=%s,addr=0x10000100,force-raw=on' % os.path.join(D, 'atags.bin'),
         '-device', 'loader,file=%s,addr=0x08320000,force-raw=on' % os.path.join(D, 'nor.bin'),
         '-device', 'loader,file=%s,addr=0x10000000,force-raw=on' % os.path.join(D, 'qstub.bin'),
         '-device', 'loader,addr=0x10000000,cpu-num=0']
    if r.net: a += ['-nic', 'socket,udp=127.0.0.1:%d,localaddr=127.0.0.1:%d' % r.net]
    a += ['-action', 'watchdog=none', '-d', 'unimp,guest_errors', '-D', os.path.join(r.rd, 'q_log.txt')]
    if os.environ.get('HMIEMU_DEV_GDB'):                          # developers: QEMU's debugger port for hmiemu/run/qgdb.py (the guest runs until a client stops it)
        a += ['-gdb', 'tcp::%d' % int(os.environ['HMIEMU_DEV_GDB'])]
    return a


def state_files(r):
    """the unit's own storage, kept between runs like a real unit's: made from the set-up's images when missing"""
    os.makedirs(r.state, exist_ok=True)
    n = os.path.join(r.state, 'nand.img')
    if not os.path.exists(n) or os.path.getmtime(n) < os.path.getmtime(os.path.join(r.dir, 'nand.img')):
        subprocess.run(['cp', '-c', os.path.join(r.dir, 'nand.img'), n], capture_output=True)
        if not os.path.exists(n): shutil.copyfile(os.path.join(r.dir, 'nand.img'), n)
