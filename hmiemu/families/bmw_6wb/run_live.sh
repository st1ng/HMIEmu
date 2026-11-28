#!/bin/sh
# run_live.sh <can file> <tag> [fr ticks] [mips blocks]: both processors of the BMW 6WB cluster (KOMBI-FPK_BO03) in step over their link;
# outputs in $HMIEMU_WORK/bmw-6wb/live/<tag>/. A run is stopped after LIMIT seconds (default 300). The family folder holds fr_flat.bin
# (3e5a at 40000 + 3e5e at 120000), 3e5b.bin 3e5c.bin 3e5d.bin (swfl_unpack.py), mips/syms.json (vxsyms.py). The FR side needs its
# two SPI memories (EEPROM behaviour), its free-running timer and the kernel tick on vector 67; the select line arrives on port 16
# bit 2 (vector 29). CAN files: fpk_can_*.txt next to this script.
# LIVE=1: the bus as it comes instead of (or besides) the CAN file: the run's CAN and MOST ports are opened (hmiemu/ports/live_ports.py, announced
# in $HMIEMU_WORK/bmw-6wb/run/ports.json for probe, bridge livi and the app); CAN goes to both processors (HUD_CAN_LIVE, MIPS_CAN_LIVE), MOST to the
# interface chip stand-in (MIPS_INIC=1, MIPS_INIC_LIVE; the chip's network-on is MIPS_INIC_AT, by default locked, on and configured; the network
# master and the navigation are the port's sender, e.g. probe bmw-6wb guidance; docs/families/bmw-6wb.md section 8). Give "-" as the CAN file to send nothing from a file.
ROOT=${HMIEMU_ROOT:-$(cd "$(dirname "$0")/../../.." && pwd)}; W=${HMIEMU_WORK:-$HOME/.hmiemu}; PYX=${HMIEMU_PYTHON:-python3}
FREMU=${HMIEMU_FREMU:-$W/tools/fr-emulator}; HUDRUN=${HMIEMU_HUDRUN:-$W/tools/hudrun}; F=$W/bmw-6wb; D=$HUDRUN
L="$FREMU/nikon-firmware-tools/Java/Emulator/lib/*"
# FR=c: the function processor on the C runner hmiemu/run/fr/frrun (frrun.c + frcore.c; HMIEMU_FRRUN, else $HMIEMU_WORK/tools/frrun/frrun) instead of
# HudRun on the Java core; same arguments and HUD_* settings, about 20 times faster
fr_run() { if [ "$FR" = c ]; then ${HMIEMU_FRRUN:-$W/tools/frrun/frrun} "$@"; else java -cp ".:$FREMU/out:$L" HudRun "$@"; fi; }
O=$F/live/$2; mkdir -p $O; PORT=$((20000 + $$ % 20000))
CANF=; [ "$1" = - ] || CANF=$1
if [ -n "$LIVE" ]; then
  rm -f $O/can.in $O/can.out $O/most.in $O/most.out
  ( cd $ROOT; exec $PYX -m hmiemu.ports.live_ports bmw-6wb $O --work $W --parent $$ > $O/ports.txt 2>&1 ) & LP=$!
  export HUD_CAN_LIVE=$O/can MIPS_CAN_LIVE=$O/can MIPS_INIC_LIVE=$O/most MIPS_INIC=${MIPS_INIC:-1}
  # the interface chip's network-on unless MIPS_INIC_AT is given (the master's and navigation's messages come from the port: probe guidance)
  export MIPS_INIC_AT="${MIPS_INIC_AT-+1000000:506=01;+1000001:503=03;+3000000:50A=01010002}"
fi
( cd $D; [ -n "$CANF" ] && export HUD_CAN_FILE=$CANF; HUD_IPC_LAG=${LAG-0} HUD_IPC=$PORT:${FROM_FR:-10000000}:${STEP_FR:-6250} HUD_PIN=16:2:29:0 HUD_SPI_EEPROM=1 HUD_SPI=50:0:04::2,50:16:20::2 HUD_FRT=1f0:40:16 HUD_ROM=bf00-c000 HUD_ENTRY=40400 HUD_IRQ_START=1000000 fr_run $F/fr_flat.bin 40000 ${3:-700000000} 67 50000 34 20000 > $O/fr.txt 2>&1 ) &
J=$!
cd $F
MIPS_IPC_LAG=${LAG-0} MIPS_FAST=${FAST-1} $PYX $PYWRAP $ROOT/hmiemu/run/mipsrun.py ${4:-12000000} 3e5b.bin@BF400000 3e5c.bin@BEC00000 3e5d.bin@BC000000 --ram 80000000:8000000 --io FF1F0000:10000 --io FF0F0000:10000 --io FF000000:10000 --ret 800011C8=2D30 --count 800011BC --log-io 0 --capricorn --tlb-after 8000124C --fake-cause 80005720,8000A2F0,8000CD44,8000D024,8000D584 --syms mips/syms.json --speed ${GSPEED:-8} --aux ${AUX:-1200} --count-bump ${BUMP:-500} --ipc-sock $PORT:$(( ${STEP_GSS:-150} * ${GSPEED:-8} )):${FROM_GSS:-select} --ipc-clk-scale ${CLK:-3} --ga-log $O/ga.bin --mep ${MEP:-801990C8:80FC88C4} $EXTRA > $O/mips.txt 2>&1 &
# Watchdog: both runners are stopped after LIMIT seconds (default 300), and the function processor's runner FRWAIT seconds (default 90) after the
# graphics unit's has ended (it waits for ever when the other side never connected).
M=$!; T=0
while kill -0 $M 2>/dev/null; do
  sleep 2; T=$((T + 2))
  if [ $T -ge ${LIMIT:-300} ]; then echo "watchdog: stopped after $T s" | tee -a $O/mips.txt; kill $M 2>/dev/null; break; fi
done
T=0; while kill -0 $J 2>/dev/null && [ $T -lt ${FRWAIT:-90} ]; do sleep 1; T=$((T + 1)); done      # (it runs on to its own tick limit and only then writes its log)
kill -0 $J 2>/dev/null && { pkill -P $J 2>/dev/null; kill $J 2>/dev/null; echo "watchdog: function processor's runner stopped"; }
[ -n "$LP" ] && kill $LP 2>/dev/null
wait 2>/dev/null
grep -n "^link to\|^stopped\|^graphics acc" $O/mips.txt | cut -c1-200
grep -n "^ipc:\|^CAN:\|^stopped" $O/fr.txt | cut -c1-200
