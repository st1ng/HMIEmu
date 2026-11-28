"""Family bmw-6wb: set-up steps and the run settings (docs/families/bmw-6wb.md).

Set-up (into <work>/bmw-6wb): units 3e5a and 3e5e (function processor) and 3e5b, 3e5c, 3e5d (graphics unit) from the PSdZ folder; the function
processor's flat image fr_flat.bin = 3e5a at 0x40000, then 3e5e at 0x120000 (the gap FF); the graphics unit's symbol file mips/syms.json
(vxsyms.py: the VxWorks image 3e5b carries its standalone symbol table, code from 0x1500 in the file, loaded at 0x80001000).

Two unit sets (docs/families/bmw-6wb.md, section 12): the F2x / F3x cluster `KOMBI-FPK_BO03` (default) and the F10 / F25 cluster `KOMBI-FPK_BO` (units 16e5, 16e6, 16e7, 16e8, 16e9; variant
"f10": the function processor's image fr_flat_f10.bin = 16e5 at 0x40000 and 16e9 at 0x144000, the graphics unit's 16e6, 16e7, 16e8, the symbol file mips/syms_f10.json). The set chosen at set-up is
written to <work>/bmw-6wb/variant.txt; `for_work` returns the settings of that set.

Third unit set (docs/families/bmw-6wb.md section 13): the F01 / F10 era cluster `KOMBI-L6BO` (variant "l6": function processor 03c1 at 0x40000 and 0413 at 0x100000, graphics unit 03c2 at 0xBF000000, 03c4 at 0xBF400000, 03c3 at 0xBFD80000; chip id 2D48;
its own link start and strap stand-ins). It draws the 960 x 160 display (HUD content missing).

Fourth unit set (section 14): the Rolls-Royce cluster `KOMBI-RRBO01` (variant "rr": function processor 071c at 0x40000 and 071a at 0x100000, graphics unit 071d at 0xBF000000, 071b at 0xBF400000, 0719 at 0xBFD80000; the L6 settings with this build's addresses and its own link step).

Run (hmiemu/run_cmd.py FrMipsRun): the function processor on the C runner frrun (hmiemu/run/fr) and the graphics unit on the MIPS runner
mipsrun.py, joined by their link socket (the function processor's runner listens, HUD_IPC / --ipc-sock), with the settings of run_live.sh."""
import os
import re
import types

from hmiemu.setup import steps
from hmiemu.families.g30_high.recipe import py

FAMILY = 'bmw-6wb'
UNITS = ('3e5a', '3e5b', '3e5c', '3e5d', '3e5e')
OUTPUTS = ('fr_flat.bin', '3e5b.bin', '3e5c.bin', '3e5d.bin', 'mips/syms.json')
PORTS = ('power', 'can', 'most')
DISPLAYS = {'cluster': 'cluster_a', 'hud': 'hud'}          # the run's display -> the MIPS runner's picture name (frames <name>_<n>.png)

# the function processor (frrun): image, base, ticks, periodic interrupts, settings (docs/families/bmw-6wb.md section 4 and 11)
FR_ARGS = ['40000', '67', '50000', '34', '20000']
FR_ENV = {'HUD_PIN': '16:2:29:0', 'HUD_SPI_EEPROM': '1', 'HUD_SPI': '50:0:04::2,50:16:20::2', 'HUD_FRT': '1f0:40:16', 'HUD_ROM': 'bf00-c000',
          'HUD_ENTRY': '40400', 'HUD_IRQ_START': '1000000', 'HUD_IPC_LAG': '0',
          # held from start-up (section 9): the tachometer stays on READY with blank memories (RAM 0x31F84 = 0); the gear display type
          # (block 0x2837C byte 1 = 7D, byte 0x0E = 30: type 0, an automatic gearbox, the lever position of 3FD drawn as P R N D; blank, the unit
          # shows a manual gearbox's shift recommendation)
          'HUD_POKE': '@6000000,31f84=00,2837d=7d,2838a=30',
          # the gear indicator's safety loop: only the upper half of the check unit's value is compared (section 7.4: its rule for the lower half is not known)
          'HUD_HASH_HALF': 'AFE54'}
FR_IPC_FROM, FR_IPC_STEP = 10000000, 6250
# the graphics unit (mipsrun.py)
MIPS_FILES = ['3e5b.bin@BF400000', '3e5c.bin@BEC00000', '3e5d.bin@BC000000']
MIPS_OPTS = ['--ram', '80000000:8000000', '--io', 'FF1F0000:10000', '--io', 'FF0F0000:10000', '--io', 'FF000000:10000', '--ret', '800011C8=2D30',
             '--count', '800011BC', '--log-io', '0', '--capricorn', '--tlb-after', '8000124C', '--fake-cause', ','.join(('80005720', '8000A2F0', '8000CD44', '8000D024', '8000D584')),
             '--syms', 'mips/syms.json', '--speed', '8', '--aux', '1200', '--count-bump', '500', '--ipc-clk-scale', '3', '--mep', '801990C8:80FC88C4']
MIPS_SPEED, MIPS_STEP = 8, 150
# the interface chip's own state once the firmware has attached (blocks counted from then): locked (506), network on (503), configured with
# the network master at 0x100 (50A); the master's and the navigation's messages come from the MOST port's sender (probe guidance, section 8)
MIPS_NET_ON = '+1000000:506=01;+1000001:503=03;+3000000:50A=01010002'
MIPS_ENV = {'MIPS_IPC_LAG': '0', 'MIPS_FAST': '1', 'MIPS_INIC': '1', 'MIPS_INIC_AT': MIPS_NET_ON}


# ---- the F10 / F25 unit set (KOMBI-FPK_BO): what differs from the F2x / F3x one (docs/families/bmw-6wb.md section 12) ----
F10_UNITS = ('16e5', '16e6', '16e7', '16e8', '16e9')
# the held values of section 9, found again in this image (the code is the F3x code moved; the RAM block of the gear display type is at the same addresses): the tachometer
# flag is 0x31ECC (F3x: 0x31F84), the safety loop's compare is at 0xAD794 (F3x: 0xAFE54)
F10_FR_ENV = dict(FR_ENV, HUD_POKE='@6000000,31ecc=00,2837d=7d,2838a=30', HUD_HASH_HALF='AD794')
F10_MIPS_OPTS = list(MIPS_OPTS)
F10_MIPS_OPTS[F10_MIPS_OPTS.index('--fake-cause') + 1] = ','.join(('80009A60', '8000C4B4', '8000C794', '8000CCF4'))     # the four `mfc0 rt, Cause` of this kernel
F10_MIPS_OPTS[F10_MIPS_OPTS.index('--syms') + 1] = 'mips/syms_f10.json'
F10_MIPS_OPTS[F10_MIPS_OPTS.index('--mep') + 1] = '8018F2B8:80FEAC84'                                                       # DLBFlush and the drawing library's pointer cell

# ---- the F01 / F10 era cluster (KOMBI-L6BO): chip id 2D48, other link pins, other interrupt sources (docs/families/bmw-6wb.md section 13) ----
L6_UNITS = ('03c1', '03c2', '03c3', '03c4', '0413')
L6_FR_ENV = {k: v for k, v in FR_ENV.items() if k not in ('HUD_FRT', 'HUD_POKE', 'HUD_HASH_HALF')}
# The supply voltage monitor (0x79216..) converts the A/D results held in a RAM array (0x2D450.., one 16-bit word a channel, filled by something not modelled here: the converter's result register is never read by the code; unverified how the unit fills it); without it the
# array keeps its start values (about 5.7 V), the monitor calls that under-voltage and the controller puts the CAN controller to sleep after 3 s. 0x278 = about 12 V; held by HUD_POKE (section 13)
L6_FR_ENV.update(HUD_PIN_EXACT='1', HUD_ROM='bf00-c000', HUD_POKE=','.join('%X=%s' % (a + k, v) for a in range(0x2D450, 0x2D460, 2) for k, v in ((0, '2'), (1, '78'))))      # the two memories' chip selects are the F3x ones (port 0 bit 2 and port 0x16 bit 5; the WP pins are port 0 bit 3 and port 0x17 bit 4; section 13)
# MIPS: the chip answers its id as 2D48; the integrity check over the flash and the memory test are left out (they take minutes of run time and only store
# results); the strap that says "no HUD option" (FF1FF468 bit 5) reads 0: the HUD option is present (its page is cleared periodically; content comes with the head unit's HUD terminal / driving data, none yet); the strap bit 26 of FF1FF898 (read by PDT_SetTestMode) is set: that selects the start-up path that
# creates the application's tasks and starts the link (section 13); --intc-m, --exits: the second interrupt controller bank and long branch-free runs (mipsrun.py)
L6_MIPS_OPTS = ['--ram', '80000000:8000000', '--io', 'FF1F0000:10000', '--io', 'FF0F0000:10000', '--io', 'FF000000:10000', '--ret', '800011C8=2D48', '--ret', '8005FC38=0',
                '--ret', '80060788=0', '--count', '800011BC', '--log-io', '0', '--capricorn', '--intc-m', '--exits', '--tlb-after', '8000124C', '--fake-cause',
                ','.join(('800099A0', '8000C3F4', '8000C6D4', '8000CC34')), '--syms', 'mips/syms_l6.json', '--speed', '8', '--aux', '1200', '--count-bump', '500',
                '--ipc-clk-scale', '3', '--mep', '801652B8:805D2F44', '--reg', 'FF1FF468=0', '--reg', 'FF1FF898=4000000']

# ---- the Rolls-Royce cluster (KOMBI-RRBO01): the same generation as L6, units 071a, 071b, 071c, 071d, 0719 (docs/families/bmw-6wb.md section 14) ----
RR_UNITS = ('071c', '071d', '0719', '071b', '071a')
# the same two settings as L6 in a build with other addresses (section 14): the A/D result array of the supply voltage monitor is at 0x2CD5C (channel n at 0x2CD5C + 2 * (n - 0x17); read by the converter driver 0x6764e through the channel table at 0xC7540, entry = {pointer to the result word, ...}); the chip selects are the L6 ones (same device and pin tables)
RR_FR_ENV = dict(L6_FR_ENV, HUD_POKE=','.join('%X=%s' % (a + k, v) for a in range(0x2CD5C, 0x2CD6C, 2) for k, v in ((0, '2'), (1, '78'))))
RR_MIPS_OPTS = list(L6_MIPS_OPTS)
for _o, _v in (('--syms', 'mips/syms_rr.json'), ('--mep', '80126D48:8044AC4C')): RR_MIPS_OPTS[RR_MIPS_OPTS.index(_o) + 1] = _v
RR_MIPS_OPTS[RR_MIPS_OPTS.index('8005FC38=0')] = '8005F4E8=0'; RR_MIPS_OPTS[RR_MIPS_OPTS.index('80060788=0')] = '80060038=0'      # the CRC over the flash and the memory test of PDT_Init

VARIANTS = {
    'f3x': dict(name='F2x / F3x (KOMBI-FPK_BO03)', units=UNITS, fr_image='fr_flat.bin', mips_files=MIPS_FILES, syms='mips/syms.json', syms_args=('3e5b.bin', '1500', '80001000'),
                fr_parts=(('3e5a', 0x40000, 0xE0000), ('3e5e', 0x120000, None)), fr_env=FR_ENV, mips_opts=MIPS_OPTS),
    'f10': dict(name='F10 / F25 (KOMBI-FPK_BO)', units=F10_UNITS, fr_image='fr_flat_f10.bin', mips_files=['16e6.bin@BF400000', '16e7.bin@BEC00000', '16e8.bin@BC000000'],
                syms='mips/syms_f10.json', syms_args=('16e6.bin', '1500', '80001000'), fr_parts=(('16e5', 0x40000, 0xE0000), ('16e9', 0x144000, None)),
                fr_env=F10_FR_ENV, mips_opts=F10_MIPS_OPTS),
    'l6': dict(name='F01 / F10 era (KOMBI-L6BO)', units=L6_UNITS, fr_image='fr_flat_l6.bin', mips_files=['03c2.bin@BF000000', '03c4.bin@BF400000', '03c3.bin@BFD80000'],
               syms='mips/syms_l6.json', syms_args=('03c2.bin', '1590', '80001000'), fr_parts=(('03c1', 0x40000, 0xC0000), ('0413', 0x100000, None)),
               fr_env=L6_FR_ENV, mips_opts=L6_MIPS_OPTS, fr_args=['40000', '32', '50000'], ipc_from='3000000',
               versions={'03c3': '006_041_000'}, displays={'cluster': 'window2', 'hud': 'hud'}),   # the cluster picture is the second window (the first, the ambient light layer, is not composed right yet)           # 03c3 exists in many versions (the newest, 011_041_000, is the other cluster's ARM unit); this part's is the one of its application 03c2
    'rr': dict(name='Rolls-Royce (KOMBI-RRBO01)', units=RR_UNITS, fr_image='fr_flat_rr.bin', mips_files=['071d.bin@BF000000', '071b.bin@BF400000', '0719.bin@BFD80000'],
               syms='mips/syms_rr.json', syms_args=('071d.bin', '1590', '80001000'), fr_parts=(('071c', 0x40000, 0xC0000), ('071a', 0x100000, None)),
               fr_env=RR_FR_ENV, mips_opts=RR_MIPS_OPTS, fr_args=['40000', '32', '50000'], ipc_from='3000000', ipc_step=3000,
               displays={'cluster': 'window2', 'hud': 'hud'}),
}


def variant_id(name, psdz=None):
    """The unit set for a logistic name or a variant id: 'f10' for KOMBI-FPK_BO(-...), 'l6' for KOMBI-L6BO(-...), 'rr' for KOMBI-RRBO01(-...), 'f3x' for KOMBI-FPK_BO03(-...) and without a name
    (when the PSdZ folder holds only the F10 or only the L6 units, that set)."""
    if name:
        if name in VARIANTS: return name
        if re.match(r'^KOMBI-FPK_BO(?:-|$)', name): return 'f10'
        if re.match(r'^KOMBI-FPK_BO03(?:-|$)', name): return 'f3x'
        if re.match(r'^KOMBI-L6BO(?:-|$)', name): return 'l6'
        if re.match(r'^KOMBI-RRBO01(?:-|$)', name): return 'rr'
        raise steps.SetupError('variant %r is not one of the bmw-6wb family (KOMBI-FPK_BO03, KOMBI-FPK_BO, KOMBI-L6BO or KOMBI-RRBO01)' % name)
    if psdz and not steps.find_unit(psdz, UNITS[0]):
        if steps.find_unit(psdz, F10_UNITS[0]): return 'f10'
        if steps.find_unit(psdz, L6_UNITS[0]): return 'l6'
        if steps.find_unit(psdz, RR_UNITS[0]): return 'rr'
    return 'f3x'


def for_work(dirname):
    """The settings of the unit set that was set up in <work>/bmw-6wb (variant.txt; the F2x / F3x one when nothing is written): this module's constants,
    with the set's files and addresses."""
    try: v = open(os.path.join(dirname, 'variant.txt')).read().strip()
    except OSError: v = 'f3x'
    return settings(v if v in VARIANTS else 'f3x')


def settings(v):
    d = VARIANTS[v]
    outs = (d['fr_image'],) + tuple(f.split('@')[0] for f in d['mips_files']) + (d['syms'],)
    return types.SimpleNamespace(FAMILY=FAMILY, VARIANT=v, UNITS=d['units'], OUTPUTS=outs, PORTS=PORTS, DISPLAYS=d.get('displays', DISPLAYS), FR_IMAGE=d['fr_image'], FR_ARGS=d.get('fr_args', FR_ARGS), FR_ENV=d['fr_env'],
                                 FR_IPC_FROM=FR_IPC_FROM, FR_IPC_STEP=d.get('ipc_step', FR_IPC_STEP), MIPS_IPC_FROM=d.get('ipc_from', 'select'), MIPS_FILES=d['mips_files'], MIPS_OPTS=d['mips_opts'], MIPS_SPEED=MIPS_SPEED, MIPS_STEP=MIPS_STEP,
                                 MIPS_ENV=MIPS_ENV)


def setup_steps(ctx):
    D = ctx.dir; v = variant_id(getattr(ctx, 'variant', None), ctx.psdz); V = VARIANTS[v]; found = {}; sfx = '' if v == 'f3x' else '_' + v
    for u in V['units']:
        f = steps.find_unit(ctx.psdz, u, version=V.get('versions', {}).get(u))
        if not f: raise steps.SetupError('unit swfl_%08x is not in %s (the bmw-6wb family, %s, needs units %s)' % (int(u, 16), ctx.psdz, V['name'], ', '.join(V['units'])))
        found[u] = f
    S = []
    for u in V['units']:
        def unpack(u=u):
            py('swfl_unpack.py', found[u][0], os.path.join(D, u + '.bin'))
            return dict(unit=u, version=found[u][2], source=found[u][0])
        S.append(dict(id='unit_' + u, text='unpack unit %s version %s' % (u, found[u][2]), inputs=[found[u][0], found[u][1]], outputs=[u + '.bin'], fn=unpack))

    (ua, base_a, size_a), (ub, base_b, _) = V['fr_parts']

    def flat():
        a = open(os.path.join(D, ua + '.bin'), 'rb').read(); e = open(os.path.join(D, ub + '.bin'), 'rb').read()
        if len(a) > base_b - base_a: raise steps.SetupError('unit %s is larger than expected (%X bytes): it would overlap %s' % (ua, len(a), ub))
        # unit a at base_a, then (the gap FF) unit b at its own address; the F10 set has no data between the two (see the family document, section 12)
        steps.write_atomic(os.path.join(D, V['fr_image']), a + b'\xff' * (base_b - base_a - len(a)) + e)
    S.append(dict(id='fr_flat' + sfx, text='function processor: one image of %s (0x%X) and %s (0x%X)' % (ua, base_a, ub, base_b), inputs=[ua + '.bin', ub + '.bin'], outputs=[V['fr_image']], fn=flat, code='1'))

    def syms():
        os.makedirs(os.path.join(D, 'mips'), exist_ok=True)
        py('vxsyms.py', V['syms_args'][0], V['syms_args'][1], V['syms_args'][2], V['syms'], cwd=D)
    S.append(dict(id='syms' + sfx, text='graphics unit: symbol file from the VxWorks image', inputs=[V['syms_args'][0]], outputs=[V['syms']], fn=syms, code='1'))

    def mark():
        steps.write_atomic(os.path.join(D, 'variant.txt'), (v + '\n').encode())
    S.append(dict(id='variant', text='unit set: %s' % V['name'], inputs=[], outputs=['variant.txt'], fn=mark, code='1' + v))
    return S
