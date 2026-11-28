#!/bin/zsh
# run_picture.sh <out dir> [seconds] [messages...]: the MINI digital cluster's graphics unit on QEMU with the function
# processor played by minidig_link.py; the GPU command stream is recorded and carried out by vivrender.py, the pictures of the
# instrument display (368 x 480) go to <out dir> (last.png = the last frame). The script sends the configuration (message 2301,
# 110 bytes, all zero unless CFG=<file with hex text>) and the two "ready" messages (1720, 1723) itself; further messages
# follow as IDID:DATA, for example  +2000 1937:5800  = after 2 s the speed 88 km/h (16 bit, low byte first).
# Needs: boards/qemu/build.sh done, $HMIEMU_WORK/mini-digital prepared as run_qemu.sh says, numpy and PIL for the renderer.
ROOT=${HMIEMU_ROOT:-$(cd "$(dirname "$0")/../../.." && pwd)}; W=${HMIEMU_WORK:-$HOME/.hmiemu}; F=$W/mini-digital; O=$1; L=${2:-9}; shift; shift 2>/dev/null
C=${CFG:-$F/cfg0.txt}; [ -f $C ] || python3 -c "print('00'*110)" > $C
cat > $F/wait.py <<PY
import sys, time
exec(open('$ROOT/hmiemu/run/qgdb.py').read().replace("if __name__ == '__main__':", 'if 0:'))
G(1234).go($L - 2)
PY
(python3 $ROOT/hmiemu/run/minidig_link.py $F/link $L 2301:@$C +300 1720:01 1723:01 "$@" > $F/link_log.txt 2>&1 &)
NAND=nand_q.img LINK=link GPUTRACE=gt PY=$F/wait.py $ROOT/hmiemu/families/mini_digital/run_qemu.sh $((L + 2)) > /dev/null 2>&1
python3 $ROOT/hmiemu/run/vivrender.py $F/gt.gpu3d $O --every ${EVERY:-100000} ${GPU---gpu}
