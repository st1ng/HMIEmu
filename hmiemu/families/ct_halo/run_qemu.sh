#!/bin/zsh
# run_qemu.sh <seconds limit> [log file]: developer run of the "Halo" chip on the QEMU board minihalo (docs/families/ct-halo.md, section 8):
# the Cortex-M4 (function side) and the Cortex-A5 (INTEGRITY graphics side). There is no `run` command for this family yet.
# The M4 starts the A5 through the mode entry unit (HALO_A5=4; 2 = the round-1 shortcut: released at the M4's standby request); every status wait that is read 3000 times in a row is made to
# pass by inverting the register (HALO_INVERT, "polls" lines in the log say which ones). Needs $HMIEMU_WORK/ct-halo from `setup` and the
# QEMU built by boards/qemu/build.sh. The M4's vector table is found by its shape in the unit's first segment (recipe.m4_vector_table; HALO_M4 overrides).
ROOT=${HMIEMU_ROOT:-$(cd "$(dirname "$0")/../../.." && pwd)}; W=${HMIEMU_WORK:-$HOME/.hmiemu}; D=$W/ct-halo
Q=${HMIEMU_QEMU:-$W/tools/qemu/build/qemu-system-arm}; LIMIT=${1:-60}; LOG=${2:-$W/ct-halo/halo_log.txt}
export HALO_FLASH=$(python3 -c "import sys; sys.path.insert(0, '$ROOT'); from hmiemu.families.ct_halo import recipe; print(recipe.flash_env('$D'))") || exit 1
export HALO_M4=${HALO_M4:-$(python3 -c "import sys; sys.path.insert(0, '$ROOT'); from hmiemu.families.ct_halo import recipe; print('%X' % recipe.m4_vector_table('$D')[0])")} HALO_A5=${HALO_A5:-4} HALO_INVERT=${HALO_INVERT:-1} HALO_LOG=${HALO_LOG:-2}
# both cores' timers run at a sixteenth of the real rates: the emulated A5 is much slower than the real one, and at full rate the M4's power state machine
# and the A5's own supervisor give up before the A5's applications are up (docs/families/ct-halo.md section 9)
export MINIDIG_GTIMER_HZ=${MINIDIG_GTIMER_HZ:-10000000} HALO_M4_HZ=${HALO_M4_HZ:-10000000} MINIDIG_PTIMER_NS=${MINIDIG_PTIMER_NS:-160}
# the serial EEPROM image from set-up (the M4's NvM; written back at the end of the run); CAN: HALO_CAN=<prefix> with <prefix>.in fed by hmiemu/ports/can_feed.py
[ -f $D/eeprom.bin ] && export HALO_EEPROM=${HALO_EEPROM:-$D/eeprom.bin}
export HALO_CAN_IRQ=${HALO_CAN_IRQ:-58}
# repeatable runs: instruction counting (2 ns of virtual time per instruction, no host sleeping; HALO_ICOUNT=none for free-running TCG) and, instead of a
# feeder, the board's own cyclic frames on the virtual clock: HALO_CAN_CYCLE (periods 16 times the real ones, as the timers)
ICOUNT=${HALO_ICOUNT:-shift=1,sleep=off}; [ "$ICOUNT" = none ] && ICOUNT= || ICOUNT="-icount $ICOUNT"
[ -z "$HALO_CAN" ] && export HALO_CAN_CYCLE=${HALO_CAN_CYCLE-"510:5010ffffffffffff@1600 12f:00808ADDF1013006@1600/44 1a1:00C0800C91@320/a9"}
( sleep $LIMIT; echo "info registers -a"; [ -n "$HALO_MONITOR" ] && echo "$HALO_MONITOR" | tr ";" "\n"; sleep 1; echo quit ) | $Q -M minihalo -smp 2 -accel tcg,thread=${HALO_TCG_THREAD:-single} -display none -serial none -monitor stdio \
    -d guest_errors,unimp -D $LOG ${=ICOUNT} ${=HALO_QEMU_ARGS} 2>&1 | grep -a -E "^R|PSR|CPU#|^[0-9a-f]{8}:" | head -${HALO_MONLINES:-40}
