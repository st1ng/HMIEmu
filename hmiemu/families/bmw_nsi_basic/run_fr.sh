#!/bin/sh
# run_fr.sh [max ticks] [tag]: the one processor of the BMW i3 basic cluster (KOMBI-NSI_B_01, Nippon Seiki, Fujitsu MB91460-class FR) from its application unit in the lab runner.
# Lab recipe, not the run command: the unit starts, reads its two serial memories, sets the CAN controller up, takes the wake line and runs its application, receives and
# transmits CAN; no display is drawn (docs/families/bmw-nsi-basic.md).
# Needs HMIEMU_PSDZ (the psdzdata folder), HMIEMU_WORK (work folder), the FR runner (HMIEMU_FRRUN, else $HMIEMU_WORK/tools/frrun/frrun, built from hmiemu/run/fr
# with: cc -O2 -o frrun frrun.c frcore.c) and a Python 3. VARIANT=asia (default; units 23b0, 23b2, 23b4) or us (units 23b1, 23b2, 23b3; also the ECE build).
# UNIT_VERSION, TEXT_VERSION, GFX_VERSION pick other unit versions. LIMIT is the watchdog in seconds (default 120; never more than 300 without the user's say).
# CAN is the schedule file (default: the F-series terminal 15 / speed schedule of mini-f5x-hud). Output: $HMIEMU_WORK/bmw-nsi-basic/<tag>/fr.txt
ROOT=${HMIEMU_ROOT:-$(cd "$(dirname "$0")/../../.." && pwd)}; W=${HMIEMU_WORK:-$HOME/.hmiemu}; PY=${HMIEMU_PYTHON:-python3}
F=$W/bmw-nsi-basic; T=${2:-run}; O=$F/$T; V=${VARIANT:-asia}; mkdir -p $O $F/unit
FRRUN=${HMIEMU_FRRUN:-$W/tools/frrun/frrun}
case $V in
  asia) APP=23b0; APPV=${UNIT_VERSION:-003_019_000}; GFX=23b4; GFXV=${GFX_VERSION:-003_013_000} ;;
  us|ece) APP=23b1; APPV=${UNIT_VERSION:-003_019_000}; GFX=23b3; GFXV=${GFX_VERSION:-003_013_000} ;;
  *) echo "VARIANT is asia or us" >&2; exit 1 ;;
esac
TXTV=${TEXT_VERSION:-003_010_000}
for u in $APP:$APPV 23b2:$TXTV $GFX:$GFXV; do
  n=${u%%:*}; v=${u##*:}
  [ -f $F/unit_$n.txt ] || $PY $ROOT/hmiemu/setup/swfl_unpack.py $HMIEMU_PSDZ/swe/swfl/swfl_0000$n.bin.$v $F/unit/$n --parts > $F/unit_$n.txt || exit 1
done
if [ ! -f $F/flat_$V.bin ]; then
  $PY - $F $APP <<'P'
import sys
f, app = sys.argv[1], sys.argv[2]; B = 0x40000
img = bytearray(b'\xff' * (0x140000 - B))                       # flash 0x40000 .. 0x13FFFF: the application (vector table at 0x100000, set by the firmware) in two parts
for a, name in ((0x40000, '%s/00040000' % app), (0x100000, '%s/00100000' % app)):
    d = open('%s/unit/%s.bin' % (f, name), 'rb').read(); img[a - B:a - B + len(d)] = d
open('%s/flat_%s.bin' % (f, 'asia' if app == '23b0' else 'us'), 'wb').write(img)
P
fi
# the settings are the findings of the family document: entry 0x40000; the delayed interrupt (task switch) at DICR 0x38; the operating-system tick on vector 39 (1 ms = 50000 ticks);
# external flash: texts at 0x01000000 (it holds code too), graphics data at 0x01100000; serial memory 1 on the USART at 0x50 (chip select PDR 0x10 bit 6, 2 address bytes),
# serial memory 2 on the USART at 0x68 with receive FIFO (chip select PDR 0x12 bit 0, receive vector 68); the transmit interrupt of the USARTs is an unexpected-interrupt stub;
# pin: the wake line (external interrupt 8 request flag, 0x34 bit 0) held active (needs the core's aligned word accesses, hmiemu/run/fr/frcore.c)
export HUD_ENTRY=40000 HUD_EXT=1000000:$F/unit/23b2/01000000.bin,1100000:$F/unit/$GFX/01100000.bin
export HUD_SPI=50:10:40::2,68:12:01::2::68:f HUD_SPI_TX=1 HUD_SPI_NOTXINT=1 HUD_SPI_EXACT=1
export HUD_POKE=${POKE:-34=01} HUD_CAN_FILE=${CAN:-$ROOT/hmiemu/families/mini_f5x_hud/f54_can_drive.txt} HUD_CAN_OBJECTS=1
export HUD_PROFILE=${HUD_PROFILE:-1} HUD_COVER=$O/cover.txt HUD_IOHIST=1
$FRRUN $F/flat_$V.bin 40000 ${1:-1500000000} 39 50000 > $O/fr.txt 2>&1 &
P=$!; ( sleep ${LIMIT:-120}; kill $P 2>/dev/null ) & K=$!
wait $P; kill $K 2>/dev/null
head -2 $O/fr.txt | cut -c1-200; grep -E "^CAN" $O/fr.txt; grep -E "^profile" $O/fr.txt | head -3
