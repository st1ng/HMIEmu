"""Family hud-03: set-up steps and the run settings (docs/families/hud-03.md).

Set-up (into <work>/hud-03): unit 0705 (the application, raw FR code at 0x40000; the unit 0704 is the boot loader and not needed) from the PSdZ
folder, unpacked to 0705.bin; the unit's serial EEPROM as the file eeprom.bin, created blank (all words 0xFFFF) when it does not exist and never
overwritten (it holds what the unit has stored: the firmware writes its own header and defaults into a blank chip).

Run (hmiemu/run/hud03.py Hud03Run): the FR runner frrun with the settings below; the unit's data flash (0x148000..0x14FFFF, which holds three
8-byte records the firmware reads for its diagnosis and its variant) is blank (0xFF) unless the user puts a file dataflash.bin next to eeprom.bin
(loaded at 0x148000)."""
import os

from hmiemu.setup import steps
from hmiemu.families.g30_high.recipe import py

FAMILY = 'hud-03'
UNITS = ('705',)
OUTPUTS = ('0705.bin', 'eeprom.bin')
PORTS = ('power', 'can')
DISPLAYS = {(512, 128): 'hud'}                    # the unit itself draws no picture: the picture is its cluster's HUD content (COMPANION)
COMPANION = dict(family='bmw-f3x-6wa')           # the 6WA cluster that renders the HUD picture and sends it to the unit; set up and run beside it (its default variant)
IMAGE, BASE = '0705.bin', '40000'
EEPROM_WORDS = 1024                                # 93C86-class chip as 1024 words of 16 bits: the firmware sends 10 address bits

# The runner's arguments: the three reload-timer interrupts (vectors 32, 34, 35) and their periods in ticks.
FR_ARGS = ['32', '20000', '34', '50000', '35', '70000']
FR_ENV = {
    'HUD_EE_PORT': 'f', 'HUD_EE_ABITS': '10', 'HUD_EE_WBITS': '16',   # Microwire EEPROM on port register 0x0F (bit 0 select, 1 clock, 2 data in, 3 data out)
    'HUD_IRQ_START': '6000000',                    # the timers start after the firmware has set them up
    'HUD_ADC': '200',                              # the analog inputs read mid scale (no sensor model; their use is not known)
    'HUD_FILL': '148000-14ffff=ff',                # blank data flash
}


def setup_steps(ctx):
    D = ctx.dir
    f = steps.find_unit(ctx.psdz, '705')
    if not f: raise steps.SetupError('unit swfl_00000705 is not in %s (the hud-03 family needs it)' % ctx.psdz)
    S = []

    def unpack():
        py('swfl_unpack.py', f[0], os.path.join(D, IMAGE))
        return dict(unit='0705', version=f[2], source=f[0])
    S.append(dict(id='unit_0705', text='unpack unit 0705 version %s' % f[2], inputs=[f[0], f[1]], outputs=[IMAGE], fn=unpack))

    def eeprom():
        p = os.path.join(D, 'eeprom.bin')
        if not os.path.exists(p): steps.write_atomic(p, b'\xff' * (2 * EEPROM_WORDS))
    S.append(dict(id='eeprom', text='the unit\'s EEPROM (blank, kept if it exists)', inputs=[], outputs=['eeprom.bin'], fn=eeprom, code='1'))
    return S
