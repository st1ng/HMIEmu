#!/bin/zsh
# run_gss_armrun.sh <steps> <out file> [more armrun.py options]: the MINI digital cluster's graphics unit (IC_MID-G3_5: i.MX6, INTEGRITY 11.4.4) on
# armrun.py; stopped after LIMIT seconds (150). $HMIEMU_WORK/mini-digital holds 6690.bin 6691.bin 6694.bin (swfl_unpack.py, flash
# 08180000 / 09420000 / 09BA0000) and two files this script makes: 6690_ram.bin (the kernel as a boot loader puts it into RAM: the file's first
# part, with .rodata at 403D13A0 and .data at 403D5520, which follow each other without gaps in the file) and atags.bin (the boot loader's
# memory tags: 512 MB from 10000000). The kernel is linked at 40310000 and loaded at 10310000 (RAM starts at 10000000; it maps itself).
# Pokes: three checks of processor registers Unicorn's Cortex-A9 answers differently (cache level register, coprocessor access register twice)
# and the private peripheral base register (must be 00A00000). Stand-ins: chip id (i.MX6 Solo/DualLite), L2 cache controller id and its
# operations done at once, the global timer as a running counter, the clock generators locked, the SDMA taking channel 0 commands as done.
ROOT=${HMIEMU_ROOT:-$(cd "$(dirname "$0")/../../.." && pwd)}; W=${HMIEMU_WORK:-$HOME/.hmiemu}; PYX=${HMIEMU_PYTHON:-python3}
cd $W/mini-digital || exit 1
[ -f 6690_ram.bin ] || python3 -c "
import struct
d=open('6690.bin','rb').read(); r=bytearray(0xCB8C0)
r[0:0xC139C]=d[0:0xC139C]; r[0xC13A0:0xC13A0+0x4168]=d[0xC139C:0xC139C+0x4168]; r[0xC5520:0xC5520+0x63A0]=d[0xC5504:0xC5504+0x63A0]
open('6690_ram.bin','wb').write(r)
open('atags.bin','wb').write(struct.pack('<5I',5,0x54410001,0,0x1000,0)+struct.pack('<4I',4,0x54410002,0x20000000,0x10000000)+struct.pack('<2I',0,0))"
$PYX $ROOT/hmiemu/run/armrun.py $1 6690.bin@8180000 6691.bin@9420000 6694.bin@9BA0000 --entry 10310000 --cpu a9 --ram 10000000:40000000 --ram 900000:40000 --load 6690_ram.bin@10310000 --load atags.bin@10000100 --reg 0=0 --reg 1=0 --reg 2=10000100 --poke 103B97D8=020000EA --poke 103B99C8=030000EA --poke 103B99E8=030000EA --poke 1031633A=04E0 --hold 20C8260=00610002 --hold A02000=410000C8 --hold A0277C=0 --hold A027BC=0 --hold A027FC=0 --hold A02730=0 --counter A00200:4 --hold 20C8000=80000000/80000000 --hold 20C8010=80000000/80000000 --hold 20C8020=80000000/80000000 --hold 20C8030=80000000/80000000 --hold 20C8070=80000000/80000000 --hold 20C80A0=80000000/80000000 --hold 20C80E0=80000000/80000000 --sdma 20EC000 "${@:3}" > $2 2>&1 &
P=$!; n=0; while kill -0 $P 2>/dev/null && [ $n -lt ${LIMIT:-150} ]; do /bin/sleep 1; n=$((n+1)); done; kill $P 2>/dev/null
grep -n "^stopped\|polls\|could not\|Traceback\|Error\|^exceptions\|abort at\|SDMA" $2 | sed 's/blocks before.*//' | cut -c1-220 | tail -25
