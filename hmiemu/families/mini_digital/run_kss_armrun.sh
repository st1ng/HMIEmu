#!/bin/zsh
# run_kss_armrun.sh <steps> <out file> [more armrun.py options]: the MINI digital cluster's function processor (IC_MID-G3_5, a Traveo-class
# Cortex-R5 microcontroller) on armrun.py; stopped after 150 s. $HMIEMU_WORK/mini-digital holds 668e.bin (flash 01A48000) and
# 668f.bin (01BB0000), unpacked with swfl_unpack.py. --hold: the system controller's clock states read as "ready" (bits 7..6 = 10);
# --vectors: exceptions go through the table at the start of the image, as the chip's boot ROM sends them.
ROOT=${HMIEMU_ROOT:-$(cd "$(dirname "$0")/../../.." && pwd)}; W=${HMIEMU_WORK:-$HOME/.hmiemu}; PYX=${HMIEMU_PYTHON:-python3}
cd $W/mini-digital || exit 1
$PYX $ROOT/hmiemu/run/armrun.py $1 668e.bin@1A48000 668f.bin@1BB0000 --entry 1A48000 --cpu r5 --ram 2000000:800000 --ram 0:80000 --ram E800000:100000 --vectors 1A48000 --hold B0600610=80/C0 --hold B0600614=80/C0 --hold B0600618=80/C0 --hold B060061c=80/C0 --hold B0600620=80/C0 --hold B0600624=80/C0 --hold B0600628=80/C0 --hold B060062c=80/C0 "${@:3}" > $2 2>&1 &
P=$!; n=0; while kill -0 $P 2>/dev/null && [ $n -lt ${LIMIT:-150} ]; do /bin/sleep 1; n=$((n+1)); done; kill $P 2>/dev/null
grep -n "^stopped\|polls\|could not\|Traceback\|Error\|^exceptions\|abort at\|stale IT" $2 | cut -c1-200 | tail -25
