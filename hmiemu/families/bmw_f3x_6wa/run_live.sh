#!/bin/sh
# VARIANT=<id> (ct-m-01, ct-m-02) selects <work>/bmw-f3x-6wa/<id>/ (set-up output); without it the folder <work>/bmw-f3x-6wa itself.
# run_live.sh <can file> <tag> [fr ticks] [arm steps]: both processors of the BMW F3x "Mid with HUD" cluster in step; outputs in
# $HMIEMU_WORK/bmw-f3x-6wa/live/<tag>/ (stopped after LIMIT seconds, default 300)
# The link: two serial pairs (FR USART 70 and 78, ARM UART FFF43000 and FFF44000), 50-byte blocks moved by DMA on both sides
# (HudRun HUD_DMA, armrun.py --dma; the ARM side also wants each port's transmitter-empty interrupt after a block, hence --uart-tx); on the socket each block is a record: port index, length, bytes. See run_boot.sh for the files.
# The speed shown is scaled by a six-point table in data flash (x at 14D4F8, y at 14D504, km/h x 10), an area no software unit fills: blank, every
# speed becomes 0. CAL holds a 1:1 table there (0, 60 .. 300 km/h; composed here) as a stand-in for the car's own; NOCAL=1 leaves it blank, HUD_POKE replaces it.
CAL=14d4f8=00,14d4f9=00,14d4fa=02,14d4fb=58,14d4fc=04,14d4fd=b0,14d4fe=07,14d4ff=08,14d500=09,14d501=60,14d502=0b,14d503=b8,14d504=00,14d505=00,14d506=02,14d507=58,14d508=04,14d509=b0,14d50a=07,14d50b=08,14d50c=09,14d50d=60,14d50e=0b,14d50f=b8
[ -n "$NOCAL" ] || export HUD_POKE=${HUD_POKE:-$CAL}
# LIVE=1: the bus as it comes instead of (or besides) the CAN file: the run's CAN port is opened (hmiemu/ports/live_ports.py, announced in
# $HMIEMU_WORK/bmw-f3x-6wa/run/ports.json for probe, bridge livi and the app) and handed to the function processor's runner (HUD_CAN_LIVE);
# give "-" as the CAN file to send nothing from a file.
# ARM=qemu: the ARM side on the QEMU board minijade (boards/qemu/minijade.c; HMIEMU_QEMU, else $HMIEMU_WORK/tools/qemu/build/qemu-system-arm) instead of
# armrun.py; [arm steps] is then the ARM side's virtual time in milliseconds (default 12000).
ROOT=${HMIEMU_ROOT:-$(cd "$(dirname "$0")/../../.." && pwd)}; W=${HMIEMU_WORK:-$HOME/.hmiemu}; PYX=${HMIEMU_PYTHON:-python3}
FREMU=${HMIEMU_FREMU:-$W/tools/fr-emulator}; HUDRUN=${HMIEMU_HUDRUN:-$W/tools/hudrun}; F=$W/bmw-f3x-6wa${VARIANT:+/$VARIANT}
# the ARM files: arm.bin / gfx.bin as set-up writes them (<work>/bmw-f3x-6wa/<variant>/), else the first variant's unpacked names
ARMBIN=arm.bin; GFXBIN=gfx.bin; [ -f $F/arm.bin ] || { ARMBIN=110c.bin; GFXBIN=1118.bin; }
L="$FREMU/nikon-firmware-tools/Java/Emulator/lib/*"
# FR=c: the function processor on the C runner hmiemu/run/fr/frrun (frrun.c + frcore.c; HMIEMU_FRRUN, else $HMIEMU_WORK/tools/frrun/frrun) instead of
# HudRun on the Java core; same arguments and HUD_* settings, about 20 times faster
fr_run() { if [ "$FR" = c ]; then ${HMIEMU_FRRUN:-$W/tools/frrun/frrun} "$@"; else java -cp ".:$FREMU/out:$L" HudRun "$@"; fi; }
O=$F/live/$2; mkdir -p $O; PORT=$((20000 + $$ % 20000))
CANF=; [ "$1" = - ] || CANF=$1
if [ -n "$LIVE" ]; then
  rm -f $O/can.in $O/can.out $O/most.in $O/most.out
  ( cd $ROOT; exec $PYX -m hmiemu.ports.live_ports bmw-f3x-6wa $O --work $W --parent $$ > $O/ports.txt 2>&1 ) & LP=$!
  export HUD_CAN_LIVE=$O/can
fi
( cd $HUDRUN; [ -n "$CANF" ] && export HUD_CAN_FILE=$CANF; HUD_DMA=142 HUD_LINK=70:78 HUD_LINK_OUT=$O/link_fr.bin HUD_LINK_SOCK=$PORT:25000000:50000 HUD_ROM=bf00-c000 HUD_IRQ_START=1000000 fr_run $F/fr_flat.bin 40000 ${3:-500000000} 32 20000 > $O/fr.txt 2>&1 ) &
J=$!
cd $F
if [ "$ARM" = qemu ]; then
  $PYX $ROOT/hmiemu/run/jade_flash.py $O/flash $ARMBIN@10040000 $GFXBIN@10240000 > $O/flash.txt
  JADE_FLASH=$(sed -n 1p $O/flash.txt) JADE_IRC0=FFFFFE00 JADE_LOW=1000000 JADE_RAM=40000000:8000000,2000000:100000,1000000:100000 JADE_TIMER=14:39842000 JADE_LINK=$PORT \
  JADE_GDC=F1FC0000:1:0 JADE_GDCLOG=$O/lists.bin JADE_UARTTX=FFF43000:1:17,FFF44000:1:18 JADE_DMA=FFFD0000:16:${PORTS:-FFF43000,FFF44000} JADE_DMATMO=FFF4101C:1:13,FFF4111C:1:14 \
  JADE_DUMP=40000000:4000000:$O/vram.bin JADE_STOP_MS=${4:-12000} ${HMIEMU_QEMU:-$W/tools/qemu/build/qemu-system-arm} -M minijade -display none -monitor none -serial none \
    -icount shift=${SHIFT:-1},align=off,sleep=off $(sed -n 2p $O/flash.txt) -device loader,addr=0x10040004,cpu-num=0 > $O/arm.txt 2>&1 &
else
$PYX $ROOT/hmiemu/run/armrun.py ${4:-250000000} $ARMBIN@10040000 $GFXBIN@10240000 --entry 10040004 --jade --irc0 FFFFFE00 --low 1000000 --timer-irq 14 --tick 2 --tick-ms 1 --fast --ram 40000000:8000000 --ram 2000000:100000 --ram 1000000:100000 --gdc F1FC0000:1:0 --gdc-log $O/lists.bin --uart-tx FFF43000:1:17 --uart-tx FFF44000:1:18 --dma FFFD0000:16:${PORTS:-FFF43000,FFF44000} --dma-timeout FFF4101C:1:13 --dma-timeout FFF4111C:1:14 --link-sock $PORT:4000:$O/link.rec $EXTRA --dump 40000000:4000000:$O/vram.bin > $O/arm.txt 2>&1 &
fi
# Watchdog: both runners are stopped after LIMIT seconds (default 300); the function processor's runner FRWAIT seconds (default 90) after the other has ended
M=$!; T=0
while kill -0 $M 2>/dev/null; do
  sleep 2; T=$((T + 2))
  if [ $T -ge ${LIMIT:-300} ]; then echo "watchdog: stopped after $T s" | tee -a $O/arm.txt; kill $M 2>/dev/null; break; fi
done
T=0; while kill -0 $J 2>/dev/null && [ $T -lt ${FRWAIT:-90} ]; do sleep 1; T=$((T + 1)); done
kill -0 $J 2>/dev/null && { pkill -P $J 2>/dev/null; kill $J 2>/dev/null; echo "watchdog: function processor's runner stopped"; }
[ -n "$LP" ] && kill $LP 2>/dev/null
wait 2>/dev/null
grep -n "Traceback\|Error\|display lists\|^stopped\|^DMA\|^jade" $O/arm.txt | cut -c1-200
grep -n "^CAN:\|^link\|^stopped\|^DMA" $O/fr.txt | cut -c1-200
$PYX $ROOT/hmiemu/run/gdc.py $O/lists.bin $O/vram.bin 50000000 $O/r > $O/gdc.txt 2>&1; grep -c "^frame buffer" $O/gdc.txt
