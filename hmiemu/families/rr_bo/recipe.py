"""Family rr-bo: set-up steps and run recipe (docs/families/rr-bo.md).

IC_RR-BO is the Rolls-Royce version of the G-series "IC High" cluster: the same two processors, boards, link and run as g30-high
(hmiemu/families/g30_high/recipe.py), made from the units 51d6 (function processor), 51d7 (graphics processor: application and kernel),
51d8 (asset libraries in NOR) and 51d9 (the NAND content). What differs from g30-high is found at set-up by shape or kept here: the
unit numbers, the coding block's size and place, the three routines of the application the NAND tool borrows, one asset library
(not five), the tail of the NAND unit in NOR."""
import os
import re
import shutil
import struct

from hmiemu.setup import steps
from hmiemu.setup.fwcodec import movw_movt
from hmiemu.families.g30_high import recipe as base
from hmiemu.families.g30_high.recipe import (py, thumb_movw, kss_env, kss_argv, gss_env, gss_argv, state_files, DISPLAYS, PORTS, FLASH, STAMP)

FAMILY = 'rr-bo'
UNITS = ('51d6', '51d7', '51d8', '51d9')
# unit version -> addresses of the application's Hamming, BCH and CRC routines (the NAND tool runs them in an emulator)
NAND_VERSIONS = {'008_000_000': '1B23B0,1B2366,1B544C'}
# the tail of the NAND unit that lies in the NOR chip: offset in its image (flash address DC360000 - D9820000), physical address
NAND_UNIT_TAIL = (0x2B40000, 0x08360000)


def find_coding(d, unit=UNITS[0]):
    """the places the function processor step changes, found by their shape: the coding data's description (a stamp constant of seven
    FF, three zero bytes, the size of the coded part, a second size, six zero bytes, then twelve ascending 16-bit area offsets
    starting at 0); the default block follows 2Ch bytes after the offsets, its stamp (seven FF) at the offset given by the first size;
    and the link's packet time-out ('movw r0, #10000' followed by 'movs r1, #8')"""
    hits = []
    for m in re.finditer(rb'\xff{7}\x00\x00\x00(..)(..)\x00{6}', d, re.S):
        p = m.end(); offs = struct.unpack('<12H', d[p:p + 24]); size = struct.unpack('<H', m.group(1))[0]
        if offs[0] == 0 and all(offs[i] < offs[i + 1] for i in range(11)) and offs[-1] < size: hits.append((p, size))
    if len(hits) != 1: raise steps.SetupError('%s: the coding area table was not found once (another software version?)' % unit)
    t, size = hits[0]
    t_hits = [o for o in range(0, len(d) - 6, 2) if movw_movt(d, o) == ('movw', 0, 10000) and d[o + 4:o + 6] == struct.pack('<H', 0x2108)]
    if len(t_hits) != 1: raise steps.SetupError('%s: the link time-out was not found once (%d places)' % (unit, len(t_hits)))
    return dict(table=FLASH + t, block=FLASH + t + 0x2C, size=size, link_timeout=FLASH + t_hits[0])


def setup_steps(ctx):
    return variant_steps(ctx, FAMILY, UNITS, NAND_VERSIONS, NAND_UNIT_TAIL)


def variant_steps(ctx, FAMILY, UNITS, NAND_VERSIONS, NAND_UNIT_TAIL, hud_mem='g30high_hud_mem.py', hud_type=None):
    """the set-up steps of a unit of this platform whose application differs from g30-high's the way IC_RR-BO's does (one asset library in NAND,
    the coding block found by shape): the family id, its four units (function processor, graphics unit, NOR assets, NAND content), the checksum
    routines per version of the graphics unit and the place of the NAND unit's tail in the NOR chip; hud_mem names the set-up tool that
    makes the stand-in memory of the head-up display's projector (the G30 one's reads two values from the function processor's unit, any
    other only gets the output file); hud_type, if given, is written into the coding stand-in as the head-up display type (the top four
    bits of coding area 1 byte 1Fh) for a unit whose projector driver wants another type than the default block has"""
    D = ctx.dir; psdz = ctx.psdz; found = {}
    for u in UNITS:
        f = steps.find_unit(psdz, u)
        if not f: raise steps.SetupError('unit swfl_%08x is not in %s (the %s family needs units %s)' % (int(u, 16), psdz, FAMILY, ', '.join(UNITS)))
        found[u] = f
    k, g, a, n = UNITS
    S = []
    for u in UNITS:
        def unpack(u=u):
            py('swfl_unpack.py', found[u][0], os.path.join(D, u + '.bin'))
            return dict(unit=u, version=found[u][2], source=found[u][0])
        S.append(dict(id='unit_' + u, text='unpack unit %s version %s' % (u, found[u][2]), inputs=[found[u][0], found[u][1]], outputs=[u + '.bin'], fn=unpack))

    def boot():
        if os.path.isdir(os.path.join(D, 'boot')): shutil.rmtree(os.path.join(D, 'boot'))
        out = py('norboot_unpack.py', g + '.bin', 'boot', '--full', 'full.bin', '--patch', cwd=D)
        if out.count('patch:') != 2: raise steps.SetupError('norboot_unpack.py did not find both patches: %s' % out[-300:])
    S.append(dict(id='boot', text='graphics unit: boot container to RAM image (two patches)', inputs=[g + '.bin'], outputs=['full.bin'], fn=boot, code='2'))

    def nand():
        ver = found[g][2]
        if ver not in NAND_VERSIONS or not os.path.exists(os.path.join(D, 'boot', '49800000.bin')):
            raise steps.SetupError('graphics unit %s version %s: the NAND image builder knows the places of the firmware\'s checksum routines in '
                                   'version %s only' % (g, ver, ', '.join(NAND_VERSIONS)))
        from hmiemu.run import tools
        py('g30high_nand.py', D, '--assets', n + '.bin', '--libs', '1', '--routines', NAND_VERSIONS[ver], exe=tools.python_with('unicorn'))
    S.append(dict(id='nand', text='graphics unit: NAND image with unit %s and its file table (runs two firmware routines in unicorn)' % n,
                  inputs=[n + '.bin', 'full.bin'], outputs=['nand.img', 'flt.bin'], fn=nand))

    def nor():
        import numpy as np
        B = 0x08320000; E = 0x0A000000; img = np.full(E - B, 0xFF, np.uint8)
        for f, at, o in ((g + '.bin', 0x08320000, 0), (a + '.bin', 0x08340000, 0), (n + '.bin', NAND_UNIT_TAIL[1], NAND_UNIT_TAIL[0]),
                         ('flt.bin', 0x084A0000, 0), ('flt.bin', 0x084C0000, 0)):
            d = np.frombuffer(open(os.path.join(D, f), 'rb').read()[o:], np.uint8)[:E - at]
            img[at - B:at - B + len(d)] &= d
        steps.write_atomic(os.path.join(D, 'nor.bin'), img.tobytes())
    S.append(dict(id='nor', text='graphics unit: NOR image (units %s, %s, the description table of %s, the file table)' % (g, a, n),
                  inputs=[g + '.bin', a + '.bin', n + '.bin', 'flt.bin'], outputs=['nor.bin'], fn=nor))

    def stub():
        # as for g30-high: the clock tree values the kernel insists on, hardware layout 2, boot tags
        w = ((0x020C403C, 0x00010841), (0x020C4018, 0x00222324), (0x00922000, 2)); nn = 3 * len(w); lit = []
        for ad, v in w: lit += [ad, v]
        code = []
        for i in range(len(w)):
            off3 = (nn + 4 + 2 + 2 * i) - (3 * i + 2); off4 = (nn + 4 + 2 + 2 * i + 1) - (3 * i + 1 + 2)
            code += [0xE59F3000 | (off3 * 4), 0xE59F4000 | (off4 * 4), 0xE5834000]
        code += [0xE3A00000, 0xE3A01000, 0xE59F2000, 0xE59FF000, 0x10000100, 0x10800000] + lit
        steps.write_atomic(os.path.join(D, 'qstub.bin'), struct.pack('<%dI' % len(code), *code))
        steps.write_atomic(os.path.join(D, 'atags.bin'), struct.pack('<5I', 5, 0x54410001, 0, 0x1000, 0) + struct.pack('<4I', 4, 0x54410002, 0x20000000, 0x10000000) + struct.pack('<2I', 0, 0))
    S.append(dict(id='stub', text='graphics unit: boot stub and boot tags', inputs=[], outputs=['qstub.bin', 'atags.bin'], fn=stub, code='1'))

    def kss():
        d = bytearray(open(os.path.join(D, k + '.bin'), 'rb').read())
        at = lambda ad: ad - FLASH
        C = find_coding(d, k); blk = C['block']; st = blk + C['size']
        if d[at(st):at(st) + 7] != b'\xff' * 7: raise steps.SetupError('%s: the default coding block at %08X is not the never-coded one' % (k, blk))
        if movw_movt(d, at(C['link_timeout'])) != ('movw', 0, 10000): raise steps.SetupError('%s: the link time-out is not at %08X' % (k, C['link_timeout']))
        d[at(C['link_timeout']):at(C['link_timeout']) + 4] = thumb_movw(0, 60000)
        # coding stand-in (the unit's EEPROM format is not known): the stamp, "HUD installed", "navigation in the HUD"
        d[at(st):at(st) + 7] = STAMP.encode()
        d[at(blk + 0x59)] |= 0x04
        d[at(blk + 0x31)] |= 0x04
        if hud_type is not None:
            a1 = blk + struct.unpack_from('<H', d, at(C['table']) + 2)[0] + 0x1F
            d[at(a1)] = d[at(a1)] & 0x0F | hud_type << 4
        steps.write_atomic(os.path.join(D, 'k_image.bin'), d)
        return dict(stamp=STAMP, coding_block='%08X' % blk, link_timeout='%08X' % C['link_timeout'])
    S.append(dict(id='kss', text='function processor: image with the coding stand-in (stamp, HUD installed, HUD navigation) and the link time-out',
                  inputs=[k + '.bin'], outputs=['k_image.bin'], fn=kss,
                  params=dict(stamp=STAMP, **({} if hud_type is None else dict(hud_type=hud_type))), code='2'))

    def remote():
        py('g30high_remote_mem.py', os.path.join(D, 'dfe_17f3000.bin'))
        if hud_mem == 'g30high_hud_mem.py': py(hud_mem, os.path.join(D, k + '.bin'), os.path.join(D, 'hud_a2000.bin'))
        else: py(hud_mem, os.path.join(D, 'hud_a2000.bin'))
    S.append(dict(id='remote', text='function processor: stand-in memories of the display module and the head-up display',
                  inputs=[k + '.bin'], outputs=['dfe_17f3000.bin', 'hud_a2000.bin'], fn=remote,
                  **({} if hud_mem == 'g30high_hud_mem.py' else dict(params=dict(tool=hud_mem)))))
    return S


OUTPUTS = base.OUTPUTS
