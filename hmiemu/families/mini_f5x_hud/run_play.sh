#!/bin/sh
# run_play.sh <rec file> <tag> [blocks]: the ARM side alone, a recorded live link (run_live.sh's link.rec) played back; outputs in
# $HMIEMU_WORK/mini-f5x-hud/play/<tag>/
ROOT=${HMIEMU_ROOT:-$(cd "$(dirname "$0")/../../.." && pwd)}; W=${HMIEMU_WORK:-$HOME/.hmiemu}; PYX=${HMIEMU_PYTHON:-python3}; F=$W/mini-f5x-hud
O=$F/play/$2; mkdir -p $O; cd $F/arm
P=$(python3 -c "import struct;print((bytes(8)+b''.join(struct.pack('<I',0x1011EC00+i*0x100) for i in range(8))).hex())"); Z=$(python3 -c "print('00'*0x800)")
$PYX $ROOT/hmiemu/run/armrun.py ${3:-450000000} 23c8.bin@10120000 23cc.bin@101E0000 23ca.bin@10820000 --jade --timer-irq 14 --tick 2 --max-irq 5000000 --poke 1011EB44=$P --poke 1011EC00=$Z --i2c FFF56000:1:11 --i2c FFF57000:1:12 --gdc F1FC0000:1:0 --gdc-log $O/lists.bin --uart FFF50000:1:15 --uart-tx FFFE2000:0:25:$O/link_arm.bin --link-play $1:90000 --fast $EXTRA --dump 43000000:1000000:$O/vram.bin > $O/arm.txt 2>&1
grep -n "Traceback\|Error\|display lists" $O/arm.txt | cut -c1-120
$PYX $ROOT/hmiemu/run/gdc.py $O/lists.bin $O/vram.bin 3000000 $O/r > $O/gdc.txt 2>&1
echo "$2: $(grep '^list' $O/gdc.txt | sed 's/.*, //; s/ words)//' | tr '\n' ' ')"
