#!/bin/sh
# run_play.sh <link.rec> <tag> [arm steps]: the BMW F3x cluster's graphics processor alone, fed a link record of run_live.sh (as recorded, or
# changed with hmiemu/dev/f30patch.py); outputs in $HMIEMU_WORK/bmw-f3x-6wa/live/<tag>/. Stopped after LIMIT seconds (default 300).
ROOT=${HMIEMU_ROOT:-$(cd "$(dirname "$0")/../../.." && pwd)}; W=${HMIEMU_WORK:-$HOME/.hmiemu}; PYX=${HMIEMU_PYTHON:-python3}; F=$W/bmw-f3x-6wa${VARIANT:+/$VARIANT}
# the ARM files: arm.bin / gfx.bin as set-up writes them (<work>/bmw-f3x-6wa/<variant>/), else the first variant's unpacked names
ARMBIN=arm.bin; GFXBIN=gfx.bin; [ -f $F/arm.bin ] || { ARMBIN=110c.bin; GFXBIN=1118.bin; }
O=$F/live/$2; mkdir -p $O
cd $F
$PYX $ROOT/hmiemu/run/armrun.py ${3:-165000000} $ARMBIN@10040000 $GFXBIN@10240000 --entry 10040004 --jade --irc0 FFFFFE00 --low 1000000 --timer-irq 14 --tick 2 --tick-ms 1 --fast --ram 40000000:8000000 --ram 2000000:100000 --ram 1000000:100000 --gdc F1FC0000:1:0 --gdc-log $O/lists.bin --uart-tx FFF43000:1:17 --uart-tx FFF44000:1:18 --dma FFFD0000:16:${PORTS:-FFF43000,FFF44000} --dma-timeout FFF4101C:1:13 --dma-timeout FFF4111C:1:14 --link-play $1:4000 $EXTRA --dump 40000000:4000000:$O/vram.bin > $O/arm.txt 2>&1 &
M=$!; T=0
while kill -0 $M 2>/dev/null; do
  sleep 2; T=$((T + 2))
  if [ $T -ge ${LIMIT:-300} ]; then echo "watchdog: stopped after $T s" | tee -a $O/arm.txt; kill $M 2>/dev/null; break; fi
done
grep -n "Traceback\|Error\|display lists\|^stopped\|^DMA" $O/arm.txt | cut -c1-200
$PYX $ROOT/hmiemu/run/gdc.py $O/lists.bin $O/vram.bin 50000000 $O/r > $O/gdc.txt 2>&1; grep -c "^frame buffer" $O/gdc.txt
