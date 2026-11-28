"""Family ct-halo: set-up steps and the developer run (docs/families/ct-halo.md).

The "Halo" single-chip clusters (KOMBI-CT_M_RD1, KOMBI-CT_B_RD1, IC_BASIS-CT): one NXP / Freescale MAC57D5xx-class chip with a Cortex-M4
and a Cortex-A5. Set-up (into <work>/ct-halo): the units of one variant unpacked into one file per run of adjoining flash segments
(<unit>/<load address>.bin), and flash.json: where each file lies in the flash windows, by role. There is no `run` yet (docs/families/ct-halo.md,
section 8); run_qemu.sh starts the two cores on the board minihalo for development.

The unit sets are by the layout of the units' load addresses; only the KOMBI-CT_M_RD1 set has been run (the others have the same code layout)."""
import json
import os
import subprocess
import sys

from hmiemu.setup import steps
from hmiemu.families.g30_high.recipe import py, ROOT  # noqa: F401  (same helpers)

FAMILY = 'ct-halo'
DISPLAYS = {}
PORTS = ('power', 'can')
# role -> unit ids, per part family (and the variant with a head-up display); the load address of each unit is in the unit's own description.
# m4: the function side (Cortex-M4; flash 0x1880C000.. and 0x18FE0000..); a5: the graphics side (Cortex-A5, INTEGRITY; 0x190C0000..);
# sound: sound data for the M4 (0x20000000..); assets: texts, bitmaps and layout data for the graphics side (0x20080000.. and later)
UNIT_SETS = {
    'KOMBI-CT_M_RD1': dict(m4='3c4c', a5='3c4d', sound='3c4e', assets=('3c4f', '3c50')),
    'KOMBI-CT_M_RD1_H': dict(m4='3c52', a5='3c53', sound='3c54', assets=('3c55', '3c56')),
    'KOMBI-CT_B_RD1': dict(m4='3c43', a5='3c44', sound='3c45', assets=('3c46', '3c47')),
    'IC_BASIS-CT': dict(m4='410b', a5='410c', sound='410d', assets=('410e', '410f')),
}
# the A5 sees the quad-SPI flash windows 0x40000000 above the M4's addresses
A5_OFFSET = 0x40000000


def unit_set(variant):
    """the unit set for a variant name (KOMBI-CT_M_RD1-KOMBI-F24_LL_B_U_H, IC_BASIS-CT-..., ...); the default is KOMBI-CT_M_RD1"""
    v = variant or 'KOMBI-CT_M_RD1'
    for part in ('KOMBI-CT_B_RD1', 'IC_BASIS-CT', 'KOMBI-CT_M_RD1'):
        if v.startswith(part):
            if part == 'KOMBI-CT_M_RD1' and v.endswith('_H'): return 'KOMBI-CT_M_RD1_H'
            return part
    return 'KOMBI-CT_M_RD1'


def setup_steps(ctx):
    D = ctx.dir; name = unit_set(getattr(ctx, 'variant', None)); u = UNIT_SETS[name]
    ids = [u['m4'], u['a5'], u['sound']] + list(u['assets'])
    found = {}
    for i in ids:
        f = steps.find_unit(ctx.psdz, i)
        if not f: raise steps.SetupError('unit swfl_%08x is not in %s (the ct-halo set %s needs units %s)' % (int(i, 16), ctx.psdz, name, ', '.join(ids)))
        found[i] = f
    S = []
    for i in ids:
        def unpack(i=i):
            os.makedirs(os.path.join(D, i), exist_ok=True)
            py('swfl_unpack.py', found[i][0], os.path.join(D, i), '--parts')
            return dict(unit=i, version=found[i][2], source=found[i][0], files=sorted(os.listdir(os.path.join(D, i))))
        S.append(dict(id='unit_' + i, text='unpack unit %s version %s' % (i, found[i][2]), inputs=[found[i][0], found[i][1]], outputs=[i], fn=unpack))

    def manifest():
        flash = []
        for role in ('m4', 'a5', 'sound', 'assets'):
            for i in ([u[role]] if isinstance(u[role], str) else u[role]):
                for f in sorted(os.listdir(os.path.join(D, i))):
                    flash.append(dict(role=role, unit=i, addr=int(f.split('.')[0], 16), file=os.path.join(i, f)))
        steps.write_atomic(os.path.join(D, 'flash.json'), json.dumps(dict(set=name, flash=flash, a5_offset=A5_OFFSET), indent=1).encode())
        return dict(set=name, files=len(flash))
    S.append(dict(id='flash', text='flash map', inputs=[], outputs=['flash.json'], fn=manifest))

    S.append(dict(id='eeprom', text='serial EEPROM image (blank)', inputs=[], outputs=['eeprom.bin'], fn=lambda: blank_eeprom(D)))
    return S


OUTPUTS = ('flash.json', 'eeprom.bin')
# the serial EEPROM's size: reads up to 0x3D5C were seen, 64-byte pages, two address bytes; 32 KB is the smallest such part that holds them (assumed)
EEPROM_SIZE = 0x8000


def blank_eeprom(d):
    """the M4's serial EEPROM (on DSPI 5; its AUTOSAR NvM keeps coding and stored data there): a blank device of EEPROM_SIZE bytes, all ones,
    as a new unit has it; the M4 writes its default blocks into it on the first run (the board writes the file back at the end of a run).
    An existing file is kept, so that what the firmware stored survives a new set-up."""
    f = os.path.join(d, 'eeprom.bin')
    if not os.path.exists(f): steps.write_atomic(f, b'\xff' * EEPROM_SIZE)
    return dict(file='eeprom.bin', size=os.path.getsize(f))


def flash_env(d):
    """HALO_FLASH for the board minihalo: the A5's view of every file (flash.json); the board also shows each file at the M4's address"""
    m = json.load(open(os.path.join(d, 'flash.json')))
    parts = []
    for f in m['flash']:
        a = f['addr']
        parts.append('%X:%s' % (a + A5_OFFSET if a < A5_OFFSET else a, os.path.join(d, f['file'])))
    return ' '.join(parts)


def m4_vector_table(d):
    """the M4's vector table in the work folder's flash map: found by its shape (a stack pointer in the SRAM at 0x3Exxxxxx / 0x3Fxxxxxx, then the reset
    vector = the start of the unit's code segment with the Thumb bit); (address, code start) or None"""
    import struct
    m = json.load(open(os.path.join(d, 'flash.json')))
    segs = sorted((f for f in m['flash'] if f['role'] == 'm4'), key=lambda f: f['addr'])
    if len(segs) < 2: return None
    code = segs[1]['addr']
    data = open(os.path.join(d, segs[0]['file']), 'rb').read()
    for o in range(0, len(data) - 8, 4):
        sp, rv = struct.unpack_from('<II', data, o)
        if rv == code | 1 and 0x3E000000 <= sp < 0x40000000: return segs[0]['addr'] + o, code
    return None
