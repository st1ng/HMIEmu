#!/bin/zsh
# run_both.sh <seconds> [can_feed.py frames...]: the G30 "IC High" cluster with both processors - graphics unit
# (run_qemu.sh) and function processor (run_kss_qemu.sh) - joined by their link (files <dir>/link.in / link.out), CAN
# frames fed to the function processor (default: vehicle state "driving", the body controller's network management frame and
# a speed message). DIR (default g30-high, in the work folder) holds 3313.bin .. 3316.bin. The graphics unit's GPU command stream is recorded
# (<dir>/gt.gpu3d). Consoles: <dir>/q_ser0.txt (graphics unit), <dir>/k_log.txt (function processor board log).
# KPY / GPY: debugger scripts for the two sides (default: just run), e.g. KPY=$ROOT/hmiemu/dev/g30high_trace.py (developers only).
ROOT=${HMIEMU_ROOT:-$(cd "$(dirname "$0")/../../.." && pwd)}; W=${HMIEMU_WORK:-$HOME/.hmiemu}; DIR=${DIR:-g30-high}; D=$W/$DIR; T=$1; shift
[ $# -eq 0 ] && set -- '3c:0000000000010a00@100/c5' '510:5010ffffffffffff@200' '1a1:0000001901@20/a'
# coded by default (see run_kss_qemu.sh): the stamp in the coding data and the vehicle number on CAN (message 380) are
# the same 7 characters (a made-up placeholder, not a real vehicle's), and the head-up display counts as installed. VIN= (empty)
# runs the unit as never coded, HUD= without HUD.
export VIN=${VIN-G123456} HUD=${HUD-1}; [ -n "$VIN" ] && set -- "$@" "380:$(printf '%s' "$VIN" | xxd -p | cut -c1-14)@500"
[ -f $D/kwait.py ] || printf "import os\nexec(open('$ROOT/hmiemu/run/qgdb.py').read().replace(\"if __name__ == '__main__':\", 'if 0:'))\nG(1235).go(float(os.environ.get('GO', '20')))\n" > $D/kwait.py
[ -f $D/gwait.py ] || printf "import os\nexec(open('$ROOT/hmiemu/run/qgdb.py').read().replace(\"if __name__ == '__main__':\", 'if 0:'))\nG(1234).go(float(os.environ.get('GO', '20')))\n" > $D/gwait.py
L=$D/link; : > $L.in; rm -f $L.out; : > $D/can.in; : > $D/can.out
# wake-up pipes: each emulator handles the other's link lines at once (a timer poll costs a millisecond or more on this host,
# which made the link ten times slower than the real one and filled the function processor's send queue)
rm -f $L.kw $L.gw; mkfifo $L.kw $L.gw
# GDELAY (default 4): the graphics unit starts that many seconds after the function processor, which in the car powers it up
# once its own start-up is through; started together, the graphics unit's first requests go out before the link is up.
(/bin/sleep ${GDELAY-4}; GO=$((T+2)) MINIDIG_PINS=1 MINIDIG_LINKSPI=5 MINIDIG_LINKLE=1 MINIDIG_LINKFAST=1 MINIDIG_LINKGAP=${LINKGAP-1.3:200000} LINK=link REQ=1.4 GPUTRACE=gt PY=${GPY:-$D/gwait.py} zsh $ROOT/hmiemu/families/g30_high/run_qemu.sh $DIR $((T+4)) > $D/dig_run.txt 2>&1 &)
(python3 $ROOT/hmiemu/ports/can_feed.py $D/can.in $((T+4)) "$@" > /dev/null 2>&1 &)
GO=$T PY=${KPY:-$D/kwait.py} LINK=$L zsh $ROOT/hmiemu/families/g30_high/run_kss_qemu.sh $DIR $((T+2)) > $D/kss_run.txt 2>&1
/bin/sleep 4
