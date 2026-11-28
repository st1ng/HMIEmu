#!/bin/zsh
# run_qemu.sh <seconds limit> <qgdb.py commands...>: the MINI digital cluster's graphics unit (IC_MID-G3_5: i.MX6, INTEGRITY 11.4.4)
# on QEMU's "minidig" board (boards/qemu/build.sh builds it), stopped at reset with the debugger port 1234 open; the commands
# are given to hmiemu/run/qgdb.py (for example: run:30  or  log:403898E8:80:12 for the kernel's console lines), QEMU is ended after
# the limit. Make the NAND image first: hmiemu/setup/minidig_nand.py nand/6692.bin nand_q.img (in the family folder). The watchdog's
# action is off by default (QOPT): the kernel arms it with 1.5 s and nothing serves it yet. $HMIEMU_WORK/mini-digital holds 6690.bin
# 6691.bin 6694.bin, 6690_ram.bin and atags.bin (run_gss_armrun.sh makes the last two). NAND=<file> keeps the NAND chip in the family
# folder (made if missing). QD=,cpu_reset adds QEMU log items. HMIEMU_QEMU: the qemu-system-arm with the boards.
# LINK=<prefix>: the link to the function processor is driven through <prefix>.in / <prefix>.out (see minidig.c).
# GPUTRACE=<prefix> records the GPU command streams for hmiemu/run/vivrender.py (files <prefix>.gpu3d / .gpu2d in the folder).
# NET=<-nic argument> connects the SoC's Ethernet (FEC), e.g. NET=socket,udp=127.0.0.1:5601,localaddr=127.0.0.1:5602 (frames as UDP datagrams) or
# NET=user; NETCAP=<file> also writes every frame to a pcap file.
# PY=<script> runs that script instead of qgdb.py (it connects to port 1234 itself).
# Patches to the image (PATCH, phys address:hex): the kernel's check of the cache level register (QEMU's Cortex-A9 says the
# "level of unification, uniprocessor" is 0) and its wait for the temperature sensor's "finished" bit.
ROOT=${HMIEMU_ROOT:-$(cd "$(dirname "$0")/../../.." && pwd)}; W=${HMIEMU_WORK:-$HOME/.hmiemu}; Q=${HMIEMU_QEMU:-$W/tools/qemu/build/qemu-system-arm}
# Another cluster of the same family: DIR=<directory in the work folder>, FULL=<image as in RAM, made by integrity_image.py>, ENTRY=<its
# physical start>, NORS="file@address ..." (what is in NOR flash), PATCH="address:hex ..." (none by default then).
DIR=${DIR:-mini-digital}; cd $W/$DIR || exit 1; L=$1; shift
if [ $DIR = mini-digital ]; then
  [ -f 6690_full.bin ] || python3 $ROOT/hmiemu/setup/minidig_image.py
  FULL=6690_full.bin; ENTRY=10310000; PATCH=${PATCH-103B97D8:020000EA 10318E76:00BF}
  [ -f nor_816.bin ] || python3 -c "open('nor_816.bin','wb').write(bytes(0x1000))"   # the boot loader's table of software units, empty
  NORS="nor_816.bin@08160000 6690.bin@08180000 6691.bin@09420000 6694.bin@09BA0000"
fi
[ -f atags.bin ] || python3 -c "
import struct
open('atags.bin','wb').write(struct.pack('<5I',5,0x54410001,0,0x1000,0)+struct.pack('<4I',4,0x54410002,0x20000000,0x10000000)+struct.pack('<2I',0,0))"
python3 -c "
import struct,sys
w=[x.split('=') for x in sys.argv[2:]]        # STUBW=\"<hex address>=<hex value> ...\": register writes the boot loader would have made
n=3*len(w)
lit=[]
for a,v in w: lit+=[int(a,16),int(v,16)]
code=[]
for i in range(len(w)):
    off3=(n+4+2+2*i)-(3*i+2); off4=(n+4+2+2*i+1)-(3*i+1+2)
    code+=[0xE59F3000|(off3*4), 0xE59F4000|(off4*4), 0xE5834000]
code+=[0xE3A00000,0xE3A01000,0xE59F2000,0xE59FF000,0x10000100,int(sys.argv[1],16)]+lit
open('qstub.bin','wb').write(struct.pack('<%dI'%len(code),*code))" $ENTRY ${=STUBW}   # (register writes,) r0=r1=0, r2=boot tags, jump
python3 -c "
import sys
d=bytearray(open(sys.argv[1],'rb').read()); e=int(sys.argv[2],16)
for l in sys.argv[3:]:
    a,h=l.split(':'); a=int(a,16)-e; b=bytes.fromhex(h); d[a:a+len(b)]=b
open('q_image.bin','wb').write(d)" $FULL $ENTRY ${=PATCH}
LOADS=(); for n in ${=NORS}; do LOADS+=(-device loader,file=${n%@*},addr=0x${n#*@},force-raw=on); done
pkill -f 'qemu-system-arm -M minidig' 2>/dev/null
[ -n "$NETCAP" ] && NET="$NET,id=n0 -object filter-dump,id=fd0,netdev=n0,file=$NETCAP"
env MINIDIG_LOG=1 ${NAND:+MINIDIG_NAND=$NAND} ${NANDID:+MINIDIG_NANDID=$NANDID} ${KICK:+MINIDIG_KICK=$KICK} ${LINK:+MINIDIG_LINK=$LINK} ${GPUTRACE:+MINIDIG_GPUTRACE=$GPUTRACE} ${GTHZ:+MINIDIG_GTIMER_HZ=$GTHZ} ${REQ:+MINIDIG_REQ=$REQ} $Q -M minidig -smp 1 -m 1G -display none -monitor none -serial file:q_ser0.txt -serial file:q_ser1.txt \
 -device loader,file=q_image.bin,addr=0x$ENTRY,force-raw=on -device loader,file=atags.bin,addr=0x10000100,force-raw=on $LOADS \
 -device loader,file=qstub.bin,addr=0x10000000,force-raw=on -device loader,addr=0x10000000,cpu-num=0 \
 ${NET:+-nic} ${=NET} ${=QOPT--action watchdog=none} -d unimp,guest_errors${QD} -D q_log.txt -S -gdb tcp::1234 &
P=$!
( n=0; while kill -0 $P 2>/dev/null && [ $n -lt $L ]; do /bin/sleep 1; n=$((n+1)); done; kill $P 2>/dev/null ) &
/bin/sleep 3
if [ -n "$PY" ]; then python3 $PY; else python3 $ROOT/hmiemu/run/qgdb.py 1234 "$@"; fi
kill $P 2>/dev/null
echo "--- log (q_log.txt), most frequent lines"; grep -v "^nand: read page\|^apbh\|^bch\|^gpu3d" q_log.txt | sort | uniq -c | sort -rn | head -${LOGN:-25}
