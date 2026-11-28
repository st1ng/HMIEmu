#!/bin/sh
# run_live.sh <can file> <tag> [fr ticks] [arm blocks]: both processors of the MINI F5x cluster with HUD in step; outputs in
# $HMIEMU_WORK/mini-f5x-hud/live/<tag>/. The family folder holds arm/23c8.bin 23cc.bin 23ca.bin and fr/23cb_flat.bin (made at
# set-up from the user's units). HMIEMU_PYTHON: a Python with unicorn; HMIEMU_FREMU: the FR core (out/ and
# nikon-firmware-tools/); HMIEMU_HUDRUN: the folder with HudRun.class. HUD_POKE and EXTRA (more armrun.py options) are passed on.
# CAN files: f54_can_*.txt next to this script.
# LIVE=1: the bus as it comes instead of (or besides) the CAN file: the run's CAN and MOST ports are opened (hmiemu/ports/live_ports.py, announced
# in $HMIEMU_WORK/mini-f5x-hud/run/ports.json for probe, bridge livi and the app) and handed to the runners (HUD_CAN_LIVE, and the MOST interface chip
# stand-in over MediaLB with INIC_LIVE; the network comes up when the firmware attaches, the master and navigation are the port's sender, e.g. probe
# mini-f5x-hud guidance); give "-" as the CAN file to send nothing from a file. MLB replaces the MediaLB options.
# ARM=qemu: the ARM side on the QEMU board minijade (boards/qemu/minijade.c; HMIEMU_QEMU, else $HMIEMU_WORK/tools/qemu/build/qemu-system-arm) instead of
# armrun.py; [arm blocks] is then the ARM side's virtual time in milliseconds (default 12000). With LIVE=1 the MOST interface chip stand-in runs in
# hmiemu/ports/inic_server.py for the board's MediaLB (MLB=" " leaves MediaLB out).
ROOT=${HMIEMU_ROOT:-$(cd "$(dirname "$0")/../../.." && pwd)}; W=${HMIEMU_WORK:-$HOME/.hmiemu}; PYX=${HMIEMU_PYTHON:-python3}
FREMU=${HMIEMU_FREMU:-$W/tools/fr-emulator}; HUDRUN=${HMIEMU_HUDRUN:-$W/tools/hudrun}; F=$W/mini-f5x-hud
L="$FREMU/nikon-firmware-tools/Java/Emulator/lib/*"
# FR=c: the function processor on the C runner hmiemu/run/fr/frrun (frrun.c + frcore.c; HMIEMU_FRRUN, else $HMIEMU_WORK/tools/frrun/frrun) instead of
# HudRun on the Java core; same arguments and HUD_* settings, about 20 times faster
fr_run() { if [ "$FR" = c ]; then ${HMIEMU_FRRUN:-$W/tools/frrun/frrun} "$@"; else java -cp ".:$FREMU/out:$L" HudRun "$@"; fi; }
O=$F/live/$2; mkdir -p $O; PORT=$((20000 + $$ % 20000))
CANF=; [ "$1" = - ] || CANF=$1
if [ -n "$LIVE" ]; then
  rm -f $O/can.in $O/can.out $O/most.in $O/most.out
  ( cd $ROOT; exec $PYX -m hmiemu.ports.live_ports mini-f5x-hud $O --work $W --parent $$ > $O/ports.txt 2>&1 ) & LP=$!
  export HUD_CAN_LIVE=$O/can INIC_LIVE=$O/most; MLB=${MLB:---mlb FFF60000:2:6 --mlb-isr 4ad390 --inic $ROOT/hmiemu/ports/inic.py}
  # the HUD coding (block 0x32404 = E6, as a car coded with the HUD option) from before the FR side talks, unless HUD_POKE is given: without it the
  # HUD stays dark and its terminal draws nothing (docs/families/mini-f5x-hud.md sections 7 and 8.4)
  export HUD_POKE="${HUD_POKE-@915400000,32404=e6}"
fi
( cd $HUDRUN; [ -n "$CANF" ] && export HUD_CAN_FILE=$CANF; HUD_LINK_OUT=$O/link_fr.bin HUD_LINK_SOCK=$PORT:880000000:50000 HUD_LINK=70:78:71:72 HUD_SPI=50:18:04::2,58:17:08::2 HUD_ENTRY=40000 HUD_IRQ_START=1000000 fr_run $F/fr/23cb_flat.bin 40000 ${3:-1700000000} 34 20000 39 50000 > $O/fr.txt 2>&1 ) &
J=$!
cd $F/arm
P=$(python3 -c "import struct;print((bytes(8)+b''.join(struct.pack('<I',0x1011EC00+i*0x100) for i in range(8))).hex())"); Z=$(python3 -c "print('00'*0x800)")
if [ "$ARM" = qemu ]; then
  $PYX $ROOT/hmiemu/run/jade_flash.py $O/flash 23c8.bin@10120000 23cc.bin@101E0000 23ca.bin@10820000 --poke 1011EB44=$P --poke 1011EC00=$Z > $O/flash.txt
  MLBV=; IP=$((PORT + 1))
  if [ -n "$LIVE" ] && [ "$MLB" != " " ]; then
    ( cd $ROOT; exec $PYX $ROOT/hmiemu/ports/inic_server.py $IP > $O/inic.txt 2>&1 ) & IS=$!; sleep 1
    MLBV="JADE_MLB=FFF60000:2:6 JADE_MLB_ISR=4ad390 JADE_INIC=$IP"
  fi
  env $MLBV JADE_FLASH=$(sed -n 1p $O/flash.txt) JADE_TIMER=14:444444400 JADE_LINK=$PORT JADE_GDC=F1FC0000:1:0 JADE_GDCLOG=$O/lists.bin JADE_UART=FFF50000:1:15:link \
    JADE_UARTTX=FFFE2000:0:25 JADE_I2C=FFF56000:1:11,FFF57000:1:12 JADE_DUMP=43000000:1000000:$O/vram.bin JADE_STOP_MS=${4:-12000} \
    ${HMIEMU_QEMU:-$W/tools/qemu/build/qemu-system-arm} -M minijade -display none -monitor none -serial none -icount shift=${SHIFT:-4},align=off,sleep=off \
    $(sed -n 2p $O/flash.txt) -device loader,addr=0x10120000,cpu-num=0 > $O/arm.txt 2>&1
  [ -n "$IS" ] && kill $IS 2>/dev/null
else
$PYX $ROOT/hmiemu/run/armrun.py ${4:-1400000000} 23c8.bin@10120000 23cc.bin@101E0000 23ca.bin@10820000 --jade --timer-irq 14 --tick 2 --max-irq 5000000 --poke 1011EB44=$P --poke 1011EC00=$Z --i2c FFF56000:1:11 --i2c FFF57000:1:12 --gdc F1FC0000:1:0 --gdc-log $O/lists.bin --uart FFF50000:1:15 --uart-tx FFFE2000:0:25:$O/link_arm.bin --link-sock $PORT:90000:$O/link.rec --fast $MLB $EXTRA --dump 43000000:1000000:$O/vram.bin > $O/arm.txt 2>&1
fi
wait $J 2>/dev/null; [ -n "$LP" ] && kill $LP 2>/dev/null
wait
grep -n "serial port\|Traceback\|Error\|display lists\|^jade" $O/arm.txt | cut -c1-200
grep -n "^CAN:\|^link" $O/fr.txt | cut -c1-200
$PYX $ROOT/hmiemu/run/gdc.py $O/lists.bin $O/vram.bin 3000000 $O/r > $O/gdc.txt 2>&1; grep "^list" $O/gdc.txt | sed 's/.*, //; s/ words)//' | tr '\n' ' '; echo
