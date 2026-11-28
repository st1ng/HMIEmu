#!/bin/zsh
# run_guidance.sh <out dir> [seconds, default 110]: turn-by-turn guidance over SOME/IP on the emulated G30 "IC High"
# cluster, as g30_mid/run_guidance.sh does it on the Mid one: both processors run (run_picture.sh, speed 100 km/h from CAN),
# someip_peer.py is the head unit, a host build of a guidance sender sends a right turn into "Main Street" counting
# down from 300 m (from second START, default 60, when the head-up display is on). Pictures of every frame in <out dir>
# (1920 x 720 the cluster, 800 x 480 the head-up display).
# The guidance sender is not part of HMIEmu: HMIEMU_KOMBI_HOST = its host build, or HMIEMU_KOMBI_SRC (folder with its kombi.h and
# kombitemplate.h) and HMIEMU_KOMBI_HARNESS (the C++ host harness) to build it as $HMIEMU_WORK/tools/kombi_host/kombi_host (the command is printed when it is missing).
# PIP=1: with the head unit's picture-in-picture video (the junction view of the car's navigation; an Android Auto or CarPlay
# map would come the same way). The route template then names the video resource (hmiemu/ports/pip_template.py, needs
# HMIEMU_KOMBI_SRC and HMIEMU_KOMBI_HARNESS), the stand-in head unit does the display sink hand-over (someip_peer.py SINK=1) and
# the board model's video input plays PIPSRC (raw pictures from hmiemu/ports/pip_frames.py; default: its test card). The video
# goes to the head-up display when the cluster is coded for navigation there (the default here), with HUDNAV= to the
# instrument display in place of the right dial.
ROOT=${HMIEMU_ROOT:-$(cd "$(dirname "$0")/../../.." && pwd)}; W=${HMIEMU_WORK:-$HOME/.hmiemu}; O=$1; T=${2:-110}; D=$W/${DIR:-g30-high}
KH=${HMIEMU_KOMBI_HOST:-$W/tools/kombi_host/kombi_host}
# (nothing is built here: a missing sender is reported with the command that builds it)
[ -x $KH ] || { echo "no guidance sender at $KH: set HMIEMU_KOMBI_HOST, or build it with" >&2
  echo "  mkdir -p $(dirname $KH) && c++ -std=c++11 -w -DKOMBI_HOST -I \$HMIEMU_KOMBI_SRC -o $KH \$HMIEMU_KOMBI_HARNESS" >&2; exit 1; }
if [ -n "$PIP" ]; then
  [ -n "$HMIEMU_KOMBI_SRC" ] && [ -f "$HMIEMU_KOMBI_HARNESS" ] || { echo "PIP=1 needs HMIEMU_KOMBI_SRC and HMIEMU_KOMBI_HARNESS" >&2; exit 1; }
  python3 $ROOT/hmiemu/ports/pip_template.py $HMIEMU_KOMBI_SRC $D/pipsrc > /dev/null && c++ -std=c++11 -w -DKOMBI_HOST -I $D/pipsrc -o $D/kombi_host_pip $HMIEMU_KOMBI_HARNESS || exit 1
  KH=$D/kombi_host_pip; export SINK=${SINK:-1}
  [ -n "$PIPSRC" ] || { PIPSRC=$D/pip_card.raw; PL=hud; [ -n "${HUDNAV+x}" ] && PL=cluster; python3 $ROOT/hmiemu/ports/pip_frames.py $PIPSRC --plane $PL > /dev/null; }
  export MINIDIG_CAPTURE=$PIPSRC
fi
# The head-up display stays dark in about one run of four (its driver's start-up on the function processor depends on the
# timing between the two emulators): such a run (fewer than 50 HUD frames) is repeated, TRIES times at most (default 3).
for try in $(seq ${TRIES:-3}); do
find $O -name 'frame*.png' -delete 2>/dev/null
(GATE=b006:30502 python3 $ROOT/hmiemu/ports/someip_peer.py $((T+6)) b006:create ${=PEERREQ} > $D/peer.txt 2>&1 &)
( /bin/sleep ${START:-60}; ( echo "now 1000"; echo "tick 1 7 3 300 Main Street|300|"; n=2000
  for i in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20 21 22 23 24 25; do /bin/sleep 1; echo "now $n"; echo "tick 1 7 3 $((300-i*10)) Main Street|$((300-i*10))|"; n=$((n+1000)); done ) | $KH 30502 > $D/rg.txt 2>&1 ) &
NET=socket,udp=127.0.0.1:5601,localaddr=127.0.0.1:5602 NETCAP=net.pcap EVERY=${EVERY:-1} zsh $ROOT/hmiemu/families/g30_high/run_picture.sh $O $T
[ $(ls $O | grep -c .) -gt 0 ] && H=$(python3 -c "
import glob,sys
from PIL import Image
print(sum(1 for f in glob.glob(sys.argv[1]+'/frame*.png') if Image.open(f).size==(800,480)))" $O)
echo "SOME/IP calls answered ok: $(grep -c 'return code 00' $D/peer.txt)"; tail -1 $D/rg.txt
[ ${H:-0} -ge 50 ] && break; echo "head-up display dark (${H:-0} frames), again"; /bin/sleep 3
done
