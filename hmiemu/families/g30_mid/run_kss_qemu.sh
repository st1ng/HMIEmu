#!/bin/zsh
# run_kss_qemu.sh <seconds> [qgdb.py commands...]: the G30 "IC MID Evo" cluster's function processor (unit 3317, flash 01080000) on
# QEMU's "minikss" board (boards/qemu/build.sh builds it), debugger port 1235. $HMIEMU_WORK/g30-mid/kss holds 3317.bin.
# HOLD="addr=value/mask ..." adds held register bits, KLOG=1|2 logs register accesses (2: first access to each), QD=,int adds QEMU log items.
# U2=<file> is the second unit (331B, flash 017E8000), which the main unit calls at start; without it a stub that only returns is loaded
# (331b_stub.bin in the folder: mov r0, #0; bx lr).
# KPATCH="<hex address>:<hex bytes> ..." patches the main unit (the run uses the copy k_image.bin) (not needed any more for the halt at 01109B0C: that was a missing cold-start flag, B0600384 bit 25, now held).
# WAKE=<bit>:<interrupt>: bus traffic while the controller is stopped (and the first traffic after reset) raises that external interrupt.
# LINK=<prefix>: the link to the graphics unit through the files of the other QEMU's MINIDIG_LINK=<prefix> (REQ=<port>.<bit>: the
# request line's port pin, RDY=<port>.<pin>: the graphics unit's ready pin, default 1.0).
# ARHEV="<ms>:<controller>:<id hex>:<value hex>,...": events from the remote devices behind the MCU's remote handler (see minikss.c).
# ARHREG="<hex address>=<hex value>,...": registers of the remote devices at start; ARHMEM=<hex address>:<file>: a piece of their memory.
# CAN=<prefix>: CAN frames sent go to <prefix>.out, lines "<hex id> <hex data>" appended to <prefix>.in are received.
# EEP=<file> keeps the SPI EEPROM's content in <file> in the folder (made blank if missing).
# Another cluster's function processor: KDIR=<directory in the work folder> (default g30-mid/kss), IMG=<unit> (3317.bin), BASE=<hex flash
# address> (1080000), U2=none for no second unit, HOLD0=<replacement for the built-in held bits>.
# The log is k_log.txt in the folder. HMIEMU_QEMU: the qemu-system-arm with the boards.
ROOT=${HMIEMU_ROOT:-$(cd "$(dirname "$0")/../../.." && pwd)}; W=${HMIEMU_WORK:-$HOME/.hmiemu}; Q=${HMIEMU_QEMU:-$W/tools/qemu/build/qemu-system-arm}
cd $W/${KDIR:-g30-mid/kss} || exit 1; L=$1; shift; IMG=${IMG:-3317.bin}; BASE=${BASE:-1080000}
H="${HOLD0-B0600610=80/C0 B0600614=80/C0 B0600618=80/C0 B060061c=80/C0 B0600620=80/C0 B0600624=80/C0 B0600628=80/C0 B060062c=80/C0 B0600284=500/10500 B0C00004=80000000/80000000 B0A00248=100/100 B0600180=70000/70000 B0618004=1/1 B0600384=2000000/2000000 B0C00044=80000000/80000000 B0B40004=10000/10000 B0B40014=10000/10000} $HOLD"
pkill -f 'qemu-system-arm -M minikss' 2>/dev/null
python3 -c "
import sys
d=bytearray(open(sys.argv[1],'rb').read()); B=int(sys.argv[2],16)
for q in sys.argv[3:]:
    a,h=q.split(':'); a=int(a,16)-B; b=bytes.fromhex(h); d[a:a+len(b)]=b
open('k_image.bin','wb').write(d)" $IMG $BASE ${=KPATCH}
# the stand-in for the second unit, composed here: "mov r0, #0; bx lr" over 32 KB, so that every entry point returns at once
[ "$U2" = none ] || [ -f 331b.bin ] || [ -f 331b_stub.bin ] || python3 -c "import struct; open('331b_stub.bin','wb').write(struct.pack('<2I', 0xE3A00000, 0xE12FFF1E) * 4096)"
[ "$U2" = none ] || U2L="-device loader,file=${U2:-$([ -f 331b.bin ] && echo 331b.bin || echo 331b_stub.bin)},addr=0x017E8000,force-raw=on"
env MINIKSS_RAM=1A00000:200000 ${EEP:+MINIKSS_EEPROM=$EEP} ${CAN:+MINIKSS_CAN=$CAN} ${WAKE:+MINIKSS_WAKE=$WAKE} ${LINK:+MINIKSS_LINK=$LINK} ${ARHEV:+MINIKSS_ARHEV=$ARHEV} ${ARHREG:+MINIKSS_ARHREG=$ARHREG} ${ARHHOLD:+MINIKSS_ARHHOLD=$ARHHOLD} ${ARHMEM:+MINIKSS_ARHMEM=$ARHMEM} ${ARHMEM2:+MINIKSS_ARHMEM2=$ARHMEM2} ${ARHPAT:+MINIKSS_ARHPAT=$ARHPAT} ${DMALOG:+MINIKSS_DMALOG=1} ${REQ:+MINIKSS_REQ=$REQ} ${RDY:+MINIKSS_RDY=$RDY} MINIKSS_HOLD="$H" ${KLOG:+MINIKSS_LOG=$KLOG} $Q -M minikss -display none -monitor none -serial none \
 -device loader,file=k_image.bin,addr=0x$BASE,force-raw=on ${=U2L} -device loader,addr=0x$BASE,cpu-num=0 \
 -d unimp${QD} -D k_log.txt -S -gdb tcp::1235 &
P=$!
( n=0; while kill -0 $P 2>/dev/null && [ $n -lt $L ]; do /bin/sleep 1; n=$((n+1)); done; kill $P 2>/dev/null ) &
/bin/sleep 2
if [ -n "$PY" ]; then python3 $PY; else python3 $ROOT/hmiemu/run/qgdb.py 1235 "$@"; fi
kill $P 2>/dev/null
