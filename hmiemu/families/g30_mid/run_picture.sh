#!/bin/zsh
# run_picture.sh <out dir> [seconds] [messages...]: the G30 "IC MID Evo" cluster's graphics unit (IC_MID-JCI) on QEMU with the
# function processor played by minidig_link.py (bytes bit-reversed on this cluster's link); the GPU command stream is recorded and
# carried out by vivrender.py, the pictures go to <out dir> (last_1280x480.png = instrument display, last_800x480.png = the second one). The script sends the configuration
# (message 2401, 197 bytes = the cluster's coding data; all FF unless CFG=<file with hex text> - with all zero nothing is drawn) and the three "ready" messages (191B, 1B64, 1A02) itself;
# further messages follow as IDID:DATA. Only the last TAIL (2) display pictures are drawn (TAIL=0: all, takes minutes). Needs what run_qemu.sh needs, and numpy and PIL for the renderer.
ROOT=${HMIEMU_ROOT:-$(cd "$(dirname "$0")/../../.." && pwd)}; W=${HMIEMU_WORK:-$HOME/.hmiemu}; G=$W/g30-mid/gss; O=$1; L=${2:-12}; shift; shift 2>/dev/null
C=${CFG:-$G/cfg_ff.txt}; [ -f $C ] || python3 -c "print('ff'*197)" > $C
cat > $G/wait.py <<PY
import sys, time
exec(open('$ROOT/hmiemu/run/qgdb.py').read().replace("if __name__ == '__main__':", 'if 0:'))
G(1234).go($L - 2)
PY
(python3 $ROOT/hmiemu/run/minidig_link.py $G/link $L -r 2401:@$C +300 191b:01 1b64:01 1a02:01 "$@" > $G/link_log.txt 2>&1 &)
LINK=link GPUTRACE=gt PY=$G/wait.py $ROOT/hmiemu/families/g30_mid/run_qemu.sh $((L + 2)) > /dev/null 2>&1
ls -la $G/gt.gpu3d $G/gt.gpu2d $G/gt.gpuvg
python3 $ROOT/hmiemu/run/vivrender.py $G/gt.gpu3d $O --every ${EVERY:-100000} --flip ${GPU---gpu} --tail ${TAIL:-0} ${=RARGS}
