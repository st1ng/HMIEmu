#!/bin/zsh
# run_picture.sh <out dir> [seconds, default 80] [can_feed.py frames...]: the G30 "IC High" instrument display (1920 x 720)
# drawn by the real firmware - both processors run (run_both.sh), the graphics unit's GPU command stream is recorded
# and carried out by vivrender.py; <out dir>/last_1920x720.png is the last picture (last_800x480.png the head-up display's).
# Needs once: the units 3313 .. 3316 in $HMIEMU_WORK/g30-high (swfl_unpack.py) and the NAND image with the assets of 3316
# (made here by g30high_nand.py if flt.bin is missing). EVERY=<n> also saves every nth picture. The unit runs coded
# with a head-up display (VIN / HUD, see run_both.sh); VIN= HUD= gives the never-coded one. The HUD driver on the
# function processor reaches "display on" by itself (stand-in projector memories, see run_kss_qemu.sh); the HUD content
# fades in late and the very last frame can catch a change, so EVERY=1 and the 800 x 480 frames are the way to look at it.
# HUDFORCE=1 (developers only: the HMI takes the HUD's status "start-up" for "display on", hmiemu/dev/g30high_hud_force.py) is
# the older experiment, no longer needed. HMIEMU_PYTHON: a Python with unicorn (for g30high_nand.py).
ROOT=${HMIEMU_ROOT:-$(cd "$(dirname "$0")/../../.." && pwd)}; W=${HMIEMU_WORK:-$HOME/.hmiemu}; DIR=${DIR:-g30-high}; O=$1; T=${2:-80}; shift; [ $# -gt 0 ] && shift
PYX=${HMIEMU_PYTHON:-python3}
[ -f $W/$DIR/full.bin ] || (cd $W/$DIR && python3 $ROOT/hmiemu/setup/norboot_unpack.py 3314.bin boot --full full.bin --patch) || exit 1
[ -f $W/$DIR/flt.bin ] || $PYX $ROOT/hmiemu/setup/g30high_nand.py $W/$DIR || exit 1
[ -n "$HUDFORCE" ] && export GPY=$ROOT/hmiemu/dev/g30high_hud_force.py
DIR=$DIR zsh $ROOT/hmiemu/families/g30_high/run_both.sh $T "$@" > /dev/null 2>&1
mkdir -p $O; python3 $ROOT/hmiemu/run/vivrender.py $W/$DIR/gt.gpu3d $O --every ${EVERY:-100000} --flip ${GPU---gpu} --tail ${TAIL:-0}
