#!/bin/sh
# run_boot.sh [fr|arm]: the BMW F3x "Mid with HUD" cluster (KOMBI-CT_M_01, option 6WA + HUD) on the two runners, each processor on its own
# (their link is not connected yet). $HMIEMU_WORK/bmw-f3x-6wa holds the units unpacked by swfl_unpack.py:
#   110f.bin (KSS HUD, FR, 40000) 1115.bin (ConfigData, 140000) 1112.bin (CC_Data, 144000) -> cat into fr_flat.bin
#   110c.bin (GSS HUD, ARM, 10040000) 1118.bin (GraphicData, 10240000)
# HMIEMU_PYTHON: a Python with unicorn; HMIEMU_FREMU: the FR core; HMIEMU_HUDRUN: the folder with HudRun.class.
ROOT=${HMIEMU_ROOT:-$(cd "$(dirname "$0")/../../.." && pwd)}; W=${HMIEMU_WORK:-$HOME/.hmiemu}; PYX=${HMIEMU_PYTHON:-python3}
FREMU=${HMIEMU_FREMU:-$W/tools/fr-emulator}; HUDRUN=${HMIEMU_HUDRUN:-$W/tools/hudrun}; F=$W/bmw-f3x-6wa${VARIANT:+/$VARIANT}
# the ARM files: arm.bin / gfx.bin as set-up writes them (<work>/bmw-f3x-6wa/<variant>/), else the first variant's unpacked names
ARMBIN=arm.bin; GFXBIN=gfx.bin; [ -f $F/arm.bin ] || { ARMBIN=110c.bin; GFXBIN=1118.bin; }
O=$F/run; mkdir -p $O
if [ "${1:-fr}" = fr ]; then
  [ -f $F/fr_flat.bin ] || cat $F/110f.bin $F/1115.bin $F/1112.bin > $F/fr_flat.bin
  L="$FREMU/nikon-firmware-tools/Java/Emulator/lib/*"
  # HUD_ROM: the image calls the chip's boot ROM at BF60 once; the timers are vectors 32 and 36 here (34 and 39 on the MINI)
  ( cd $HUDRUN; HUD_ROM=bf00-c000 HUD_CAN_FILE=$ROOT/hmiemu/families/mini_f5x_hud/f54_can_drive.txt HUD_IRQ_START=1000000 java -cp ".:$FREMU/out:$L" HudRun $F/fr_flat.bin 40000 ${2:-600000000} 32 20000 36 50000 > $O/fr.txt 2>&1 )
  grep "^stopped\|^CAN:\|boot ROM" $O/fr.txt | cut -c1-200
else
  cd $F
  # --irc0: this chip (MB86R01) has its first interrupt controller at FFFFFE00; --low: the image writes its exception vectors into the
  # chip's own RAM at 1000000, which shows at 0; RAM at 2000000 is the TCM the start-up code sets up; graphics memory = SDRAM + 10000000
  $PYX $ROOT/hmiemu/run/armrun.py ${2:-800000000} $ARMBIN@10040000 $GFXBIN@10240000 --entry 10040004 --jade --irc0 FFFFFE00 --low 1000000 --timer-irq 14 --tick 2 --fast --ram 40000000:8000000 --ram 2000000:100000 --ram 1000000:100000 --gdc F1FC0000:1:0 --gdc-log $O/lists.bin --dump 40000000:4000000:$O/vram.bin > $O/arm.txt 2>&1
  grep "display lists\|^stopped\|^interrupts" $O/arm.txt | cut -c1-200
  $PYX $ROOT/hmiemu/run/gdc.py $O/lists.bin $O/vram.bin 50000000 $O/r > $O/gdc.txt 2>&1; grep -c "^frame buffer" $O/gdc.txt
fi
