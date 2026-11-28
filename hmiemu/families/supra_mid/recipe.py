"""Family supra-mid: set-up steps and run recipe (docs/families/supra-mid.md).

IC_MID-BO_G4 is the instrument cluster of the Toyota GR Supra (BMW's code J29, KIS series S18T): the platform of the G-series "IC High"
cluster (hmiemu/families/g30_high/recipe.py) with another application, set up the way the Rolls-Royce one is (hmiemu/families/rr_bo/recipe.py):
units 5ffb (function processor), 5ffc (graphics processor: application and kernel), 5ffd (asset libraries in NOR) and 5ffe (the NAND
content). The coding block and the kernel patches are found by shape; kept here are the unit numbers, the places of the three routines
of the application the NAND tool borrows, the display sizes and the head-up display: this unit's driver for the projector works for
head-up display type 2 only (the default coding block says 4, the G30 one), and reads other data from the projector than the G30's, so
the set-up codes type 2 and makes its own stand-in memory (hmiemu/setup/supra_hud_mem.py)."""
from hmiemu.families.g30_high import recipe as base
from hmiemu.families.g30_high.recipe import (kss_argv, gss_env, gss_argv, state_files, PORTS)  # noqa: F401  (the run recipe is g30-high's)
from hmiemu.families.rr_bo import recipe as rr

FAMILY = 'supra-mid'
UNITS = ('5ffb', '5ffc', '5ffd', '5ffe')
# the instrument display (the display driver's 1280 x 480 mode) and the head-up display's picture
DISPLAYS = {(1280, 480): 'cluster', (480, 240): 'hud'}
# unit version -> addresses of the application's Hamming, BCH and CRC routines (the NAND tool runs them in an emulator)
NAND_VERSIONS = {'006_001_002': '3AE688,3AE63E,3B1968'}
# the tail of the NAND unit that lies in the NOR chip: offset in its image (flash address DC360000 - D9820000), physical address
NAND_UNIT_TAIL = (0x2B40000, 0x08360000)
# the unit versions the addresses above belong to
VERIFIED = {u: '006_001_002' for u in UNITS}
VERIFIED_NOTE = 'docs/families/supra-mid.md'


HUD_TYPE = 2                               # head-up display type in the coding data (area 1 byte 1Fh, top four bits)


def setup_steps(ctx):
    return rr.variant_steps(ctx, FAMILY, UNITS, NAND_VERSIONS, NAND_UNIT_TAIL, hud_mem='supra_hud_mem.py', hud_type=HUD_TYPE)


kss_env = base.kss_env
OUTPUTS = base.OUTPUTS
