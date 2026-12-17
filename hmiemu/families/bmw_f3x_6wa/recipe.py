"""Family bmw-f3x-6wa: set-up steps for its variants and the run settings (docs/families/bmw-f3x-6wa.md).

Three variants share the design (a Fujitsu FR function processor and an ARM926 graphics processor joined by two serial pairs):

  ct-m-01  KOMBI-CT_M_01, F2x/F3x "Mid" cluster with option 6WA, with HUD     units 110f 1115 1112 / 110c 1118
  ct-m-01-no-hud  KOMBI-CT_M_01 without HUD                                    units 110e 1114 1111 / 110b 1117
  ct-m-02  KOMBI-CT_M_02, F8x M cluster (Continental, with HUD)               units 25a5 25a9 25a7 / 25a6 25a8

The variants with HUD share a layout: an application unit for the FR processor (0x40000..0xDFFFF and
0x120000..0x13FFFF), a configuration block (0x140000, 16 KB), a block of check-control data (0x144000, 16 KB), the ARM application (0x10040000, 2 MB)
and the graphics data (0x10240000, 14 MB). Without HUD the ARM image is 1.5 MB and graphics start at 0x101C0000.
Set-up (into <work>/bmw-f3x-6wa/<variant>/): the units unpacked by swfl_unpack.py, the function
processor's flat image fr_flat.bin (the three FR units in one file from 0x40000, gaps FF), the ARM files arm.bin (loaded at 0x10040000) and
gfx.bin (at the variant’s graphics address), and the ARM side's flash for the QEMU board, jade/flash.<n>.bin and jade/flash.txt (hmiemu/run/jade_flash.py). The run
scripts (run_live.sh, run_play.sh, run_boot.sh) take VARIANT=<id> to use that folder; `hmiemu run bmw-f3x-6wa` takes --variant.

Run (hmiemu/run_cmd.py FrJadeRun): the FR side on the C runner frrun and the ARM side on the QEMU board minijade, joined by their link socket (two
serial pairs moved by DMA on both sides), and the live renderer hmiemu/run/jadelive.py, with the settings of run_live.sh (FR=c ARM=qemu LIVE=1).
The run has power, CAN and MOST ports: the ARM side carries the MOST stack and the HUD terminal (FBlock 0x82) on MediaLB (docs section 10).

Nothing about the vehicle's own coding or data flash is made here (docs section 5: the calibration block 0x14D000.. is a stand-in in the run script)."""
import os
import re

from hmiemu.setup import steps
from hmiemu.families.g30_high.recipe import py

FAMILY = 'bmw-f3x-6wa'
DEFAULT_VARIANT = 'ct-m-01'
FR_BASE = 0x40000
FR_SIZE = 0x108000                                   # 0x40000 .. 0x147FFF: application, configuration block, check-control data

# per variant: the logistic-name pattern, and the unit of each role with the address its image starts at
VARIANTS = {
    'ct-m-01': dict(name=r'^KOMBI-CT_M_01(?:-|$)', fr_app='110f', fr_cfg='1115', fr_cc='1112', arm='110c', gfx='1118'),
    'ct-m-01-no-hud': dict(name=None, fr_app='110e', fr_cfg='1114', fr_cc='1111', arm='110b', gfx='1117', gfx_base=0x101C0000),
    'ct-m-02': dict(name=r'^KOMBI-CT_M_02(?:-|$)', fr_app='25a5', fr_cfg='25a9', fr_cc='25a7', arm='25a6', gfx='25a8'),
}
ROLE_BASE = dict(fr_app=0x40000, fr_cfg=0x140000, fr_cc=0x144000, arm=0x10040000, gfx=0x10240000)
FR_PARTS = tuple((ROLE_BASE[r], r, n) for r, n in (('fr_app', 0x100000), ('fr_cfg', 0x4000), ('fr_cc', 0x4000)))      # (address, role, size) of the function processor's image parts
FR_IMAGE = 'fr_flat.bin'
OUTPUTS = ('fr_flat.bin', 'arm.bin', 'gfx.bin', 'jade/flash.txt')

PORTS = ('power', 'can', 'most')
MOST = True                                               # the MOST interface chip stand-in for the ARM side's MediaLB (docs section 10)
INIC_MODEL = 'inic_6wa.py'                                # hmiemu/ports/: what this unit's NetServices needs from the chip (the 50F report)
DISPLAYS = {'cluster': 'cluster', 'hud': 'hud'}
# what each display is in the graphics memory (jadelive.py, controller addresses 0x50xxxxxx, 8 bits a pixel written grey): the cluster's display is
# 640 x 160, content in 502C2000 / 502DB000 (the one drawn last is shown; 50100000 / 50119000 are their masks); the HUD its 512 x 128 content at
# 50A00000 (509C0000 its mask), the picture before the warp for the windscreen optics
JADE_DISPLAYS = ['cluster=502C2000/502DB000:160', 'hud=50A00000+509E0000:128']   # +509E0000: the HUD's 16-bit picture layer (the MOST terminal's pictures: guidance arrow), laid over the text layer; docs/families/bmw-f3x-6wa.md 10.3

# the FR side (frrun): image, base, ticks, periodic interrupt; the link opens at tick 25,000,000
FR_ARGS = ['40000', '32', '20000']
FR_LINK_FROM, FR_LINK_STEP = 25000000, 50000
# the speedometer's characteristic: a six-point table in data flash that no unit fills (x at 14D4F8, y at 14D504, km/h x 10); blank, every speed
# is shown as 0. A 1:1 table (0, 60 .. 300 km/h) is held as a stand-in for the car's own (section 5)
_CAL = bytes.fromhex('0000' '0258' '04b0' '0708' '0960' '0bb8') * 2
FR_ENV = {'HUD_DMA': '142', 'HUD_LINK': '70:78', 'HUD_ROM': 'bf00-c000', 'HUD_IRQ_START': '1000000',
          'HUD_POKE': ','.join('%x=%02x' % (0x14D4F8 + i, b) for i, b in enumerate(_CAL))}
# the ARM side (QEMU board minijade)
JADE_ENV = {'JADE_IRC0': 'FFFFFE00', 'JADE_LOW': '1000000', 'JADE_RAM': ','.join(['40000000:8000000', '2000000:100000', '1000000:100000']),
            'JADE_TIMER': '14:39842000', 'JADE_GDC': 'F1FC0000:1:0', 'JADE_UARTTX': ','.join(['FFF43000:1:17', 'FFF44000:1:18']),
            'JADE_DMA': 'FFFD0000:16:' + ','.join(['FFF43000', 'FFF44000']), 'JADE_DMATMO': ','.join(['FFF4101C:1:13', 'FFF4111C:1:14']),
            # MediaLB at FFF60000 (the MINI's block), its interrupt source 29 of the second controller (the MINI: third controller, 6); the board's normal interrupt
            # reaches the driver here (no JADE_MLB_ISR: there is no INTEGRITY on this ARM side)
            'JADE_MLB': 'FFF60000:1:29'}
JADE_DUMP = '40000000:4000000'                            # the SDRAM, which the graphics controller sees 0x10000000 higher
JADE_VBASE = 0x50000000
JADE_DUMP_MS = 1000
JADE_SHIFT = 1
ARM_ENTRY = 0x10040004


def variant_of(name):
    """the variant id of a logistic name (or of a variant id); the default one when no name is given"""
    if not name: return DEFAULT_VARIANT
    if name in VARIANTS: return name
    for vid, v in VARIANTS.items():
        if v['name'] and re.search(v['name'], name): return vid
    raise steps.SetupError('%r is not a variant of bmw-f3x-6wa (%s)' % (name, ', '.join(VARIANTS)))


def units_of(vid):
    v = VARIANTS[vid]
    return [v[r] for r in ('fr_app', 'fr_cfg', 'fr_cc', 'arm', 'gfx')]


def base_of(out):
    """the load address a swfl_unpack.py run reports ('base <hex>, <n> bytes -> <file>')"""
    m = re.search(r'base ([0-9A-Fa-f]+), (\d+) bytes', out)
    if not m: raise steps.SetupError('swfl_unpack.py gave no base address: %s' % out.strip()[-200:])
    return int(m.group(1), 16), int(m.group(2))


def setup_steps(ctx):
    vid = variant_of(getattr(ctx, 'variant', None)); v = VARIANTS[vid]
    D = os.path.join(ctx.dir, vid); os.makedirs(D, exist_ok=True)
    bases = dict(ROLE_BASE, gfx=v.get('gfx_base', ROLE_BASE['gfx']))
    arm_files = [('arm.bin', bases['arm']), ('gfx.bin', bases['gfx'])]
    found = {}
    for role in ROLE_BASE:
        f = steps.find_unit(ctx.psdz, v[role])
        if not f: raise steps.SetupError('unit swfl_%08x is not in %s (variant %s needs units %s)' % (int(v[role], 16), ctx.psdz, vid, ', '.join(units_of(vid))))
        found[role] = f
    S = []
    for role in ROLE_BASE:
        u = v[role]
        def unpack(role=role, u=u):
            out = py('swfl_unpack.py', found[role][0], os.path.join(D, u + '.bin'))
            base, size = base_of(out)
            if base != bases[role]:
                raise steps.SetupError('unit %s loads at %X, the %s role is at %X (another software set?)' % (u, base, role, bases[role]))
            return dict(unit=u, version=found[role][2], source=found[role][0], base='%X' % base, size=size)
        S.append(dict(id='unit_' + u, text='unpack unit %s (%s) version %s' % (u, role, found[role][2]), inputs=[found[role][0], found[role][1]],
                      outputs=[os.path.join(vid, u + '.bin')], fn=unpack))

    def compose():
        img = bytearray(b'\xff' * FR_SIZE)
        for role in ('fr_app', 'fr_cfg', 'fr_cc'):
            data = open(os.path.join(D, v[role] + '.bin'), 'rb').read()
            at = ROLE_BASE[role] - FR_BASE
            if at < 0 or at + len(data) > FR_SIZE: raise steps.SetupError('unit %s does not fit the function processor image' % v[role])
            img[at:at + len(data)] = data
        steps.write_atomic(os.path.join(D, 'fr_flat.bin'), bytes(img))
        for role, name in (('arm', 'arm.bin'), ('gfx', 'gfx.bin')):
            steps.write_atomic(os.path.join(D, name), open(os.path.join(D, v[role] + '.bin'), 'rb').read())
        return dict(variant=vid)
    S.append(dict(id='compose_' + vid, text='function processor image (three units from 0x40000), ARM files', inputs=[os.path.join(vid, v[r] + '.bin') for r in ROLE_BASE],
                  outputs=[os.path.join(vid, o) for o in OUTPUTS[:3]], fn=compose, params=dict(variant=vid)))

    def flash():
        os.makedirs(os.path.join(D, 'jade'), exist_ok=True)
        out = py(os.path.join('..', 'run', 'jade_flash.py'), os.path.join('jade', 'flash'), *['%s@%X' % (f, a) for f, a in arm_files], cwd=D)
        steps.write_atomic(os.path.join(D, 'jade', 'flash.txt'), out.encode())
    S.append(dict(id='jade_flash_' + vid, text="ARM side: the QEMU board's flash", inputs=[os.path.join(vid, f) for f, _ in arm_files], outputs=[os.path.join(vid, 'jade', 'flash.txt')],
                  fn=flash, code='1', params=dict(variant=vid)))
    return S


def for_variant(name):
    """Per-run settings, keeping the default and the HUD companion unchanged."""
    from types import SimpleNamespace
    vid = variant_of(name)
    settings = SimpleNamespace(**{k: v for k, v in globals().items() if not k.startswith('_')})
    if vid == 'ct-m-01-no-hud':
        # Repeating the initial chip reports suppresses guidance on 110b (section 11).
        settings.INIC_ENV = dict(INIC_AGAIN='0')
        settings.CLEAR_DISPLAYS = DISPLAYS  # all variants share out/
        settings.DISPLAYS = {'cluster': 'cluster'}
        settings.JADE_DISPLAYS = JADE_DISPLAYS[:1]
        settings.JADE_RENDERER = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'render.py')
    return settings


def variant_dir(family_dir, args):
    """the folder of the variant a run (or set-up) is asked for: <work>/bmw-f3x-6wa/<variant>"""
    return os.path.join(family_dir, variant_of(getattr(args, 'variant', None)))


def flash_loaders(d):
    from hmiemu.families.mini_f5x_hud.recipe import flash_loaders as fl
    return fl(d)

# Developer probe only. The cluster subscribes to both properties before asking
# for the picture format. D10 is a placeholder. Preserve the 126:77 probe's aspect
# ratio and hide the unused distance bar (handle 0x16) during setup.
GUIDANCE = dict(transport='most', source='100', fblock='82', instance='0',
                names='cic', dialect='f54', registry=['52.0'],
                handles=dict(frame='01', street='02', distance='03', unit='04', arrow='05'),
                arrow_area=[0, 7, 172, 112], gap_ms=80, update_ms=1000,
                setup_raw=['219:000500', '204:001600'], status={'276': '01', 'd10': '00' * 9})
