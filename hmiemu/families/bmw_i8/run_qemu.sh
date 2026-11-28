#!/bin/zsh
# run_qemu.sh <seconds limit> [extra qemu arguments]: the i8 cluster's graphics unit (KOMBI-FPK_BO02: Fujitsu Emerald SoC, INTEGRITY) on the
# `emerald` QEMU board (boards/qemu/emerald.c, built by boards/qemu/build.sh). Reads <work>/bmw-i8/flash.bin (written by the set-up).
# The kernel's console banner is in its debug buffer, not on a serial line (docs/families/bmw-i8.md, section 8); serial lines go to ser0.log / ser1.log.
# The run is killed after the limit (5 minutes at most). Environment: HMIEMU_WORK, HMIEMU_QEMU, EMERALD_LOG=1 (log first accesses of unmodelled
# registers to qemu.log), GDB_PORT (open a debugger port).
W=${HMIEMU_WORK:-$HOME/.hmiemu}; Q=${HMIEMU_QEMU:-$W/tools/qemu/build/qemu-system-arm}; L=${1:-60}; shift
[ $L -le 300 ] || L=300
cd $W/bmw-i8 || exit 1
G=(); [ -n "$GDB_PORT" ] && G=(-gdb tcp::$GDB_PORT)
$Q -M emerald -device loader,file=flash.bin,addr=0xE0000000 -display none -monitor none -serial file:ser0.log -serial file:ser1.log -d guest_errors -D qemu.log $G "$@" &
P=$!; ( sleep $L; kill $P 2>/dev/null ) & K=$!; wait $P 2>/dev/null; kill $K 2>/dev/null
