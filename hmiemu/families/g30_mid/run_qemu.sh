#!/bin/zsh
# run_qemu.sh <seconds limit> <qgdb.py commands...>: the G30's "IC MID Evo" cluster graphics unit (IC_MID-JCI: i.MX6,
# INTEGRITY 11.0.4, units 3318 at 08220000 and 3319 at 08E00000) on the same QEMU board as the MINI digital cluster
# (mini_digital/run_qemu.sh does the work; its options LINK, GPUTRACE, PY, QOPT apply). $HMIEMU_WORK/g30-mid/gss holds 3318.bin,
# 3319.bin, 331a.bin (swfl_unpack.py); made here on first use: 3318_full.bin (integrity_image.py), dir.bin and nand_q.img
# (g30mid_storage.py). Two patches: the kernel's check of the cache level register
# and its wait for the temperature sensor (both as for the MINI). The global timer runs at 396 MHz from reset (GTHZ): this
# kernel takes its first timer deadline from the time since reset and stops with "Returned hardware timer value is less than
# previous return value" otherwise. Kernel console lines: log:400aa298:40:8; system calls enter at 400CA048.
ROOT=${HMIEMU_ROOT:-$(cd "$(dirname "$0")/../../.." && pwd)}; W=${HMIEMU_WORK:-$HOME/.hmiemu}; G=$W/g30-mid/gss
[ -f $G/3318_full.bin ] || (cd $G && python3 $ROOT/hmiemu/setup/integrity_image.py 3318.bin 3318_full.bin) || exit 1
[ -f $G/dir.bin ] || (cd $G && python3 $ROOT/hmiemu/setup/g30mid_storage.py 331a.bin nand_q.img dir.bin 3318_full.bin) || exit 1
[ -f $G/nor_820.bin ] || python3 -c "open('$G/nor_820.bin','wb').write(bytes(0x1000))"   # the boot loader's table, empty
export NAND=${NAND-nand_q.img}
REQ=${REQ:-5.30} GTHZ=396000000 DIR=g30-mid/gss FULL=3318_full.bin ENTRY=10011000 NORS="nor_820.bin@08200000 3318.bin@08220000 3319.bin@08E00000 dir.bin@09FC0000 dir.bin@09FE0000" PATCH="100CB588:000000EA 10028D72:00BF $XP" $ROOT/hmiemu/families/mini_digital/run_qemu.sh "$@"
