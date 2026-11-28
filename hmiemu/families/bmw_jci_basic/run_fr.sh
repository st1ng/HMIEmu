#!/bin/sh
# run_fr.sh [max ticks] [tag]: the one processor of the BMW F25 / F2x basic cluster of Johnson Controls (MB91460-class FR) in the lab runner.
# Lab recipe, not the run command: the unit starts, sets its CAN controller up, runs its operating system, reaches the awake power state and starts its storage
# and device drivers through a stand-in of the 0x7200 job unit, but restarts itself every 0.8 s and draws nothing (docs/families/bmw-jci-basic.md).  Needs HMIEMU_PSDZ (the psdzdata folder), HMIEMU_WORK (work folder), the FR runner (HMIEMU_FRRUN, else
# $HMIEMU_WORK/tools/frrun/frrun, built from hmiemu/run/fr with: cc -O2 -o frrun frrun.c frcore.c) and a Python 3.  VARIANT=LL (default; units 0e4f / 0e50 / 0e51 /
# 0e52) or JP (10b3 / 10b4 / 10b5: not tried).  LIMIT is the watchdog in seconds (default 120; never more than 300 without the user's say).  CAN_FILE: a frame
# schedule (docs/PORTS.md).  Output: $HMIEMU_WORK/bmw-jci-basic/<tag>/fr.txt
ROOT=${HMIEMU_ROOT:-$(cd "$(dirname "$0")/../../.." && pwd)}; W=${HMIEMU_WORK:-$HOME/.hmiemu}; PY=${HMIEMU_PYTHON:-python3}
F=$W/bmw-jci-basic; T=${2:-run}; O=$F/$T; mkdir -p $O $F/unit
FRRUN=${HMIEMU_FRRUN:-$W/tools/frrun/frrun}; S=$HMIEMU_PSDZ/swe/swfl
if [ ! -f $F/flat.bin ]; then
  for u in ${UNITS:-0e4f:007_071_010 0e51:007_071_000 0e50:007_071_000 0e52:007_071_000}; do
    n=${u%%:*}; v=${u##*:}; $PY $ROOT/hmiemu/setup/swfl_unpack.py $S/swfl_0000$n.bin.$v $F/unit/$n --parts > $F/unit_$n.txt || exit 1
  done
  $PY $ROOT/hmiemu/families/bmw_jci_basic/image.py $F/unit $F/flat.bin || exit 1
fi
EXT=10010000:$F/unit/0e50/10010000.bin,10190000:$F/unit/0e52/10190000.bin
# The settings are the findings of the family document: reset vector at the end of the vector table at 0x40000, interrupt control registers one byte for two
# vectors, the operating-system tick is vector 32 (1 ms = 50000 ticks), serial channel 0x50 is the two EEPROMs (chip selects: port data registers 0x14 and 0x13,
# bit 5), the hardware variant is read from the low nibble of port data register 15, a software reset is a write to 0x481 that clears bit 4, the supply voltage
# comes from a RAM array the A/D converter would fill (held at a normal value), the 16-channel job unit at 0x7200 is a stand-in that completes every job (HUD_U72,
# reads of the device behind it return 1, its erased storage space 0xFF, the start bit at 0x47010 and the marker word 0x11004 clear themselves, HUD_U72_ECHO answers the block-read trigger with the three expected words); HUD_U72_LOG=<n> prints the first n jobs. HUD_U72_EVT=30:0:1:500000 delivers the device event 0x30 every 10 ms on vector 76; the extra pokes
# hold two A/D filter results (supply-monitor channels 0x17 and 0x1E) inside their window. Developer option: HUD_POKE with 7f66c=97,7f66d=20 added turns the reset request into a return.
export HUD_EXT=$EXT HUD_ROM=bf00-c000 HUD_CAN_MODEL=1 HUD_SRST_LOW=481:10 HUD_SPI_EEPROM=1 HUD_SPI=50:14:20::2,50:13:20::2 HUD_PIN_IN=0f:0f:0a,720a:20:20 HUD_IRQ_START=1000000
export HUD_POKE=${HUD_POKE:-@100,2ead6=01,2eab8=01,2eab9=c0,2e94c=02,2e94d=00,2e95a=02,2e95b=30} HUD_U72_EVT=30:0:1:500000 HUD_U72=1 HUD_U72_RES=1 HUD_U72_AUTOCLR=47010,11004 HUD_U72_MAP=47010=0 HUD_U72_ECHO=2f648 HUD_U72_LOG=${HUD_U72_LOG:-0}
[ -n "$CAN_FILE" ] && export HUD_CAN_FILE=$CAN_FILE
export HUD_PROFILE=${HUD_PROFILE:-1} HUD_COVER=$O/cover.txt HUD_CAN_OBJECTS=1
$FRRUN $F/flat.bin 40000 ${1:-400000000} 32 50000 > $O/fr.txt 2>&1 &
P=$!; ( sleep ${LIMIT:-120}; kill $P 2>/dev/null ) & K=$!
wait $P; kill $K 2>/dev/null
head -3 $O/fr.txt | cut -c1-200; grep -E "^CAN|^stopped|software reset" $O/fr.txt | head -8
