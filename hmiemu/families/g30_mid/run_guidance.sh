#!/bin/zsh
# run_guidance.sh [seconds]: turn-by-turn guidance over SOME/IP on the emulated G30 "IC MID Evo" cluster. Both processors run
# (run_both.sh, speed 100 km/h from CAN); someip_peer.py is the head unit: it opens a guidance session (ric_create,
# ric_initialize) and passes on what a host build of a guidance sender sends - a right turn into "Main Street", counting down
# from 300 m. Picture: python3 hmiemu/run/vivrender.py $HMIEMU_WORK/g30-mid/gss/gt.gpu3d <dir> --every 100000 --flip --gpu --tail 2
# The guidance sender is not part of HMIEmu: HMIEMU_KOMBI_HOST = its host build (a program that reads "now <ms>" / "tick ..." lines
# and speaks SOME/IP over TCP to the port given), or HMIEMU_KOMBI_SRC (folder with its kombi.h) and HMIEMU_KOMBI_HARNESS (the
# C++ host harness) to build it as $HMIEMU_WORK/tools/kombi_host/kombi_host (the command is printed when it is missing).
ROOT=${HMIEMU_ROOT:-$(cd "$(dirname "$0")/../../.." && pwd)}; W=${HMIEMU_WORK:-$HOME/.hmiemu}; G=$W/g30-mid/gss; T=${1:-70}
KH=${HMIEMU_KOMBI_HOST:-$W/tools/kombi_host/kombi_host}
# (nothing is built here: a missing sender is reported with the command that builds it)
[ -x $KH ] || { echo "no guidance sender at $KH: set HMIEMU_KOMBI_HOST, or build it with" >&2
  echo "  mkdir -p $(dirname $KH) && c++ -std=c++11 -w -DKOMBI_HOST -I \$HMIEMU_KOMBI_SRC -o $KH \$HMIEMU_KOMBI_HARNESS" >&2; exit 1; }
(GATE=b006:30502 python3 $ROOT/hmiemu/ports/someip_peer.py $((T+6)) b006:create > $G/peer.txt 2>&1 &)
( /bin/sleep 44; ( echo "now 1000"; echo "tick 1 7 3 300 Main Street|300|"; n=2000
  for i in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20; do /bin/sleep 1; echo "now $n"; echo "tick 1 7 3 $((300-i*10)) Main Street|$((300-i*10))|"; n=$((n+1000)); done ) | $KH 30502 > $G/rg.txt 2>&1 ) &
NET=socket,udp=127.0.0.1:5601,localaddr=127.0.0.1:5602 NETCAP=net.pcap zsh $ROOT/hmiemu/families/g30_mid/run_both.sh $T '3c:0000000000010a00@100/c5' '510:5010ffffffffffff@200' '1a1:0000001901@20/a' > /dev/null 2>&1
grep -c "return code 00" $G/peer.txt; tail -1 $G/rg.txt
