#!/bin/sh
# run_fr.sh [max ticks] [tag]: the one processor of the MINI F5x basic cluster (FR81S class) from its application unit 23c0 in the lab runner.
# Lab recipe, not the run command: the unit runs its application and talks to a stand-in of its display controller, but draws nothing yet (docs/families/mini-f5x-basic.md).
# Needs HMIEMU_PSDZ (the psdzdata folder), HMIEMU_WORK (work folder), the FR runner (HMIEMU_FRRUN, else $HMIEMU_WORK/tools/frrun/frrun, built from
# hmiemu/run/fr with: cc -O2 -o frrun frrun.c frcore.c -lm) and a Python 3. UNIT_VERSION picks the unit version (default 010_014_000, the 2-region build
# is 002_014_001). LIMIT is the watchdog in seconds (default 240; never more than 300 without the user's say). Output: $HMIEMU_WORK/mini-f5x-basic/<tag>/fr.txt
ROOT=${HMIEMU_ROOT:-$(cd "$(dirname "$0")/../../.." && pwd)}; W=${HMIEMU_WORK:-$HOME/.hmiemu}; PY=${HMIEMU_PYTHON:-python3}
F=$W/mini-f5x-basic; T=${2:-run}; O=$F/$T; V=${UNIT_VERSION:-010_014_000}; mkdir -p $O $F/unit
FRRUN=${HMIEMU_FRRUN:-$W/tools/frrun/frrun}
if [ ! -f $F/flat.bin ]; then
  for u in 23c0:$V 23c2:${V2:-010_011_000} 23c3:${V3:-010_007_000}; do
    n=${u%%:*}; v=${u##*:}; $PY $ROOT/hmiemu/setup/swfl_unpack.py $HMIEMU_PSDZ/swe/swfl/swfl_0000$n.bin.$v $F/unit/$n --parts > $F/unit_$n.txt || exit 1
  done
  $PY - $F <<'P'
import sys
f = sys.argv[1]; B = 0x78000
img = bytearray(b'\xff' * (0x340000 - B))                       # flash 0x78000 .. 0x33FFFF (application, texts, graphics directory)
for a, name in ((0x78000, '23c0/00078000'), (0x100000, '23c0/00100000'), (0x1A0000, '23c2/001A0000'), (0x330000, '23c2/00330000'), (0x240000, '23c3/00240000')):
    d = open('%s/unit/%s.bin' % (f, name), 'rb').read(); img[a - B:a - B + len(d)] = d
open(f + '/flat.bin', 'wb').write(img)
P
fi
# the settings are the findings of the family document: entry 0x100000, interrupt control registers one byte per vector, delayed interrupt at 0x44,
# status bytes of the clock block counted up while polled, the two serial EEPROMs: LIN-UART 2 (chip select bit 3 of port data register 13) and LIN-UART 4 (bit 4 of port data register 11), 2 address
# bytes each; the CAN controller at 0x2100 with vector 35; the operating-system tick is reload timer 0 (vector 18, one ms = 40000 ticks here)
export HUD_ENTRY=100000 HUD_IRQ_START=1000000 HUD_ICR1=1 HUD_DICR=44 HUD_SWEEP=52d,511 HUD_SPI=d0:d:8::2,e0:b:10::2 HUD_CAN_MODEL=1 HUD_CAN_BASE=2100 HUD_CAN_VEC=35
# A/D converter answered at once (registers at 0xA4, no end interrupt): supply channel 23 inside its window, the rest mid-scale (values in hexadecimal: 200 = 512, 280 = 640; without it the unit stays in a start / stop cycle of
# its communication), CAN feed from the HUD family's drive file (terminals, speed) unless HUD_CAN_FILE is set; ADC=<value list> overrides the converter, ADC=off leaves it out
[ "${ADC:-}" = off ] || export HUD_ADC_BASE=a4 HUD_ADC_VEC=-1 HUD_ADC_TICKS=0 HUD_ADC=${ADC:-200,23=280}
[ -n "$HUD_CAN_FILE" ] || export HUD_CAN_FILE=$ROOT/hmiemu/families/mini_f5x_hud/f54_can_drive.txt
export HUD_EXTDEV_FRAME=${HUD_EXTDEV_FRAME:-800000}      # the display stand-in raises its frame flag (status 6, bit 1) every 20 ms: the driver draws only after it
export HUD_SPI_TXINT=1 HUD_DMAC=1 HUD_EXTDEV=1 HUD_PROFILE=${HUD_PROFILE:-1} HUD_COVER=$O/cover.txt HUD_IOHIST=1
$FRRUN $F/flat.bin 78000 ${1:-1500000000} 18 40000 > $O/fr.txt 2>&1 &
P=$!; ( sleep ${LIMIT:-240}; kill $P 2>/dev/null ) & K=$!
wait $P; kill $K 2>/dev/null
head -3 $O/fr.txt | cut -c1-200; grep -E "^profile" $O/fr.txt | head -5
