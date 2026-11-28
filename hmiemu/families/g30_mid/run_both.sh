#!/bin/zsh
# run_both.sh <seconds> <can_feed.py frames...>: the G30 "IC MID Evo" cluster with both processors - the graphics unit
# (run_qemu.sh, QEMU board minidig, folder gss/) and the function processor (run_kss_qemu.sh, board minikss, folder kss/) - joined by
# their link (files gss/link.in / link.out), and CAN frames fed to the function processor (kss/can.in; what it sends: kss/can.out),
# all in $HMIEMU_WORK/g30-mid.
# Example: run_both.sh 30 '3c:0000000000010a00@100/c5' '510:5010ffffffffffff@200'  (vehicle state "driving" and the body
# controller's network management frame with all partial networks requested - without those the cluster keeps its bus quiet).
# The GPU command stream of the graphics unit is recorded (gss/gt.gpu3d, for vivrender.py). KPY / KGO: debugger script and
# run time for the function processor (default kss/wait.py); KPY=$ROOT/hmiemu/dev/g30kss_flag.py (developers only) sets the
# "configuration ready" flag FT seconds (default 14; not before the link is up) after start. Logs: kss/k_log.txt (KLOG, default 3), gss/dig_run.txt.
# The remote module's "ready" status and a stand-in for its data blocks (hmiemu/setup/g30_remote_mem.py) are given by default
# (ARHREG / ARHMEM, see run_kss_qemu.sh), so the firmware sets the flag itself and KPY=...g30kss_flag.py is not needed.
ROOT=${HMIEMU_ROOT:-$(cd "$(dirname "$0")/../../.." && pwd)}; W=${HMIEMU_WORK:-$HOME/.hmiemu}; cd $W/g30-mid || exit 1; T=$1; shift
[ -f kss/arhmem.bin ] || python3 $ROOT/hmiemu/setup/g30_remote_mem.py kss/arhmem.bin
export ARHREG=${ARHREG-300000=11000000} ARHMEM=${ARHMEM-17f2000:arhmem.bin}
[ -f kss/wait.py ] || printf "import os\nexec(open('$ROOT/hmiemu/run/qgdb.py').read().replace(\"if __name__ == '__main__':\", 'if 0:'))\nG(1235).go(float(os.environ.get('GO', '20')))\n" > kss/wait.py
[ -f gss/wait2.py ] || printf "import os\nexec(open('$ROOT/hmiemu/run/qgdb.py').read().replace(\"if __name__ == '__main__':\", 'if 0:'))\nG(1234).go(float(os.environ.get('GO', '20')))\n" > gss/wait2.py
L=$PWD/gss/link; : > $L.in; rm -f $L.out; : > kss/can.in; : > kss/can.out
(GO=$((T+2)) LINK=link GPUTRACE=gt PY=$PWD/gss/wait2.py $ROOT/hmiemu/families/g30_mid/run_qemu.sh $((T+4)) > gss/dig_run.txt 2>&1 &)
(python3 $ROOT/hmiemu/ports/can_feed.py kss/can.in $((T+4)) "$@" > /dev/null 2>&1 &)
cd kss && GO=${KGO:-$T} PY=${KPY:-wait.py} LINK=$L CAN=can EEP=${EEP:-eep.bin} KLOG=${KLOG:-3} zsh $ROOT/hmiemu/families/g30_mid/run_kss_qemu.sh $((T+2)) > kss_run.txt 2>&1
/bin/sleep 4
