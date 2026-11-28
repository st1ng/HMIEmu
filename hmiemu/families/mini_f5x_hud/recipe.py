"""Family mini-f5x-hud: set-up steps and the run settings (docs/families/mini-f5x-hud.md).

Set-up (into <work>/mini-f5x-hud): units 23c8 (ARM program), 23cc (texts), 23ca (resources) and 23cb (FR) from the PSdZ folder, unpacked with
swfl_unpack.py (23cb segment by segment, as its description file says) to arm/23c8.bin, arm/23cc.bin, arm/23ca.bin and fr/23cb_flat.bin; then the
ARM side's flash for the QEMU board, jade/flash.<n>.bin and jade/flash.txt (hmiemu/run/jade_flash.py: the three files merged, with the stand-in for
the factory boot block that no unit carries: the table at 0x1011EB44 and eight empty records at 0x1011EC00, section 2 of the family document).

Run (hmiemu/run_cmd.py FrJadeRun): the FR side on the C runner frrun and the ARM side on the QEMU board minijade, joined by their link socket (the
FR runner's HUD_LINK_SOCK, the board's JADE_LINK), the MOST interface chip stand-in (hmiemu/ports/inic_server.py serving inic.py) for the board's
MediaLB, and the live renderer hmiemu/run/jadelive.py for the pictures, with the settings of run_live.sh (FR=c ARM=qemu LIVE=1)."""
import os
import struct

from hmiemu.setup import steps
from hmiemu.families.g30_high.recipe import py

FAMILY = 'mini-f5x-hud'
UNITS = (('23c8', 'arm/23c8.bin'), ('23cc', 'arm/23cc.bin'), ('23ca', 'arm/23ca.bin'), ('23cb', 'fr/23cb_flat.bin'))
ARM_FILES = (('arm/23c8.bin', 0x10120000), ('arm/23cc.bin', 0x101E0000), ('arm/23ca.bin', 0x10820000))
OUTPUTS = tuple(o for _, o in UNITS) + ('jade/flash.txt',)
FR_IMAGE = 'fr/23cb_flat.bin'
PORTS = ('power', 'can', 'most')
MOST = True                                               # the MOST interface chip stand-in for the board's MediaLB
DISPLAYS = {'cluster': 'cluster', 'hud': 'hud'}          # the run's display -> the renderer's picture name (frames <name>_<n>.png)
# what each display is in the graphics memory (jadelive.py): the cluster's screen is a pair of 320 x 320 buffers (the one drawn last is shown); for the
# HUD the content texture (512 x 128) is shown, the picture before the warp for the windscreen optics (the HUD's own frames are mirrored)
JADE_DISPLAYS = ['cluster=03000000/03012C00', 'hud=036BA000']

# What depends on the unit versions (docs/families/mini-f5x-hud.md sections 7.4, 8.2 and 9): the FR unit 23cb keeps its coding in RAM blocks (the HUD fitted bit is byte 2 of the
# third block, the poke below sets it); the ARM unit 23c8's MediaLB driver registers an interrupt routine that the board calls directly (JADE_MLB_ISR, the wrapper function that calls
# the driver's interrupt handler, virtual address = file offset - 0xB0000). Another version of a unit moves them; the set-up records the versions (setup.json) and the run takes the matching places.
FR_VERSIONS = {'010_003_000': dict(hud_coding=0x32404), '010_006_001': dict(hud_coding=0x32498)}          # 23cb: RAM address of the HUD coding byte (the block list moved up by 0x94)
ARM_VERSIONS = {'010_002_000': dict(mlb_isr='4ad390'), '010_005_001': dict(mlb_isr='4ada78')}             # 23c8: the MediaLB interrupt routine's wrapper
# the versions of each unit the set-up accepts without a warning
VERIFIED = {'23cb': tuple(FR_VERSIONS), '23c8': tuple(ARM_VERSIONS), '23cc': ('010_002_000', '010_005_000'), '23ca': ('010_000_003', '010_003_000')}
KNOWN_LIMITS = {('23c8', '010_005_001'): "the cluster and the HUD speed run and the MOST network comes up, but route guidance is not drawn in the HUD (the HUD's own state machine was rebuilt in this version: "
                                        "docs/families/mini-f5x-hud-versions.md section 6). It is drawn with the ARM application 010_002_000 (23c8) and the other units of the older set "
                                        "(23cb 010_003_000, 23cc 010_002_000, 23ca 010_000_003): set up with a PSdZ data folder that has them"}
VERIFIED_NOTE = "the MOST stack's interrupt routine (JADE_MLB_ISR) and the coding place belong to the versions in recipe.FR_VERSIONS / ARM_VERSIONS: with others the run keeps the default addresses, which are those of the first version"

# the FR side (frrun): image, base, ticks, periodic interrupts; the link opens at tick 880,000,000 (the ARM side waits for it)
FR_ARGS = ['40000', '34', '20000', '39', '50000']
FR_LINK_FROM, FR_LINK_STEP = 880000000, 50000
FR_ENV = {'HUD_LINK': '70:78:71:72', 'HUD_SPI': '50:18:04::2,58:17:08::2', 'HUD_ENTRY': '40000', 'HUD_IRQ_START': '1000000',
          # held from before the FR side talks: the HUD coding (block 0x32404 = E6, as a car coded with the HUD option; section 7)
          'HUD_POKE': '@915400000,32404=e6'}


def unit_versions(vdir):
    """{'23cb': '010_006_001', ...} as the set-up recorded them (setup.json in the set-up's folder or its parent)"""
    import json
    for d in (vdir, os.path.dirname(vdir)):
        try: steps_ = json.load(open(os.path.join(d, 'setup.json'))).get('steps', {})
        except (OSError, ValueError): continue
        out = {v['unit']: v['version'] for v in steps_.values() if isinstance(v, dict) and 'unit' in v and 'version' in v}
        if out: return out
    return {}


def adapt_env(vdir, fr_env, jade_env):
    """the FR and ARM environments with the addresses of the unit versions that were set up (unknown versions keep the defaults)"""
    v = unit_versions(vdir); fr_env = dict(fr_env); jade_env = dict(jade_env)
    fr = FR_VERSIONS.get(v.get('23cb'))
    if fr and 'HUD_POKE' in fr_env:
        head, _, rest = fr_env['HUD_POKE'].partition(',')                     # '@915400000,<address>=e6'
        fr_env['HUD_POKE'] = '%s,%x=%s' % (head, fr['hud_coding'], rest.partition('=')[2])
    arm = ARM_VERSIONS.get(v.get('23c8'))
    if arm: jade_env['JADE_MLB_ISR'] = arm['mlb_isr']
    return fr_env, jade_env


# the ARM side (QEMU board minijade)
JADE_ENV = {'JADE_TIMER': '14:444444400', 'JADE_GDC': 'F1FC0000:1:0', 'JADE_UART': 'FFF50000:1:15:link', 'JADE_UARTTX': 'FFFE2000:0:25',
            'JADE_I2C': 'FFF56000:1:11,FFF57000:1:12', 'JADE_MLB': 'FFF60000:2:6', 'JADE_MLB_ISR': '4ad390'}
JADE_DUMP = '43000000:1000000'                            # the graphics memory, written out every JADE_DUMP_MS of virtual time for the renderer
JADE_VBASE = 0x03000000                                   # where the graphics controller sees it
JADE_DUMP_MS = 500
JADE_SHIFT = 4                                            # icount shift: the firmware never idles, a finer clock is too slow
ARM_ENTRY = 0x10120000


def boot_block_pokes():
    """the stand-in for the factory boot block: (address, bytes) for jade_flash.py --poke"""
    table = bytes(8) + b''.join(struct.pack('<I', 0x1011EC00 + i * 0x100) for i in range(8))
    return [(0x1011EB44, table), (0x1011EC00, bytes(0x800))]


def setup_steps(ctx):
    D = ctx.dir; found = {}
    for u, _ in UNITS:
        f = steps.find_unit(ctx.psdz, u)
        if not f: raise steps.SetupError('unit swfl_%08x is not in %s (the mini-f5x-hud family needs units %s)' % (int(u, 16), ctx.psdz, ', '.join(x for x, _ in UNITS)))
        found[u] = f
    S = []
    for u, out in UNITS:
        def unpack(u=u, out=out):
            os.makedirs(os.path.dirname(os.path.join(D, out)), exist_ok=True)
            py('swfl_unpack.py', found[u][0], os.path.join(D, out))
            return dict(unit=u, version=found[u][2], source=found[u][0])
        S.append(dict(id='unit_' + u, text='unpack unit %s version %s' % (u, found[u][2]), inputs=[found[u][0], found[u][1]], outputs=[out], fn=unpack))

    def flash():
        os.makedirs(os.path.join(D, 'jade'), exist_ok=True)
        args = [os.path.join('jade', 'flash')] + ['%s@%X' % (f, a) for f, a in ARM_FILES]
        for a, b in boot_block_pokes(): args += ['--poke', '%X=%s' % (a, b.hex())]
        out = py(os.path.join('..', 'run', 'jade_flash.py'), *args, cwd=D)
        steps.write_atomic(os.path.join(D, 'jade', 'flash.txt'), out.encode())
    S.append(dict(id='jade_flash', text="ARM side: the QEMU board's flash (the three files and the boot block stand-in)",
                  inputs=[f for f, _ in ARM_FILES], outputs=['jade/flash.txt'], fn=flash, code='1'))
    return S


def flash_loaders(d):
    """the board's JADE_FLASH ranges and its -device loader options, from <d>/jade/flash.txt (paths taken from the folder, not the file)"""
    ranges = open(os.path.join(d, 'jade', 'flash.txt')).read().split('\n')[0].strip()
    loads = []
    for k, r in enumerate(ranges.split(',')):
        lo = int(r.split(':')[0], 16)
        loads += ['-device', 'loader,file=%s,addr=0x%X,force-raw=on' % (os.path.join(d, 'jade', 'flash.%d.bin' % k), lo)]
    return ranges, loads
