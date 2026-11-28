#!/bin/zsh
# run_kss_qemu.sh <directory in the work folder> <seconds> [qgdb.py commands...]: the G-series "IC High" cluster's function processor
# (IC_HIGH-BO unit 3313, flash 01000000, the same Traveo-class MCU as the Mid's) on the minikss QEMU board, through
# g30_mid/run_kss_qemu.sh. The directory holds 3313.bin (swfl_unpack.py). What differs from the Mid, and why:
#  - warm start (reset cause B0600384 = 100): on a cold start the firmware drops its only wake-up reason and goes to standby
#    at once; COLD=1 gives the cold start (then the boot loader's watchdog set-up is held, which the firmware checks).
#  - held: DMA channels 2 and 3 "done", clock ready bit 3, clock profile read-back B06001AC = 001F0B0B.
#  - the wake-up line is external interrupt 9 (interrupt 78): WAKE=9:78; CAN is the controller at B0808400, interrupt 62.
#  - EEPROM on serial unit 2, video chip ("Indigo", id 86520910) on unit 1 with two status bits it waits for, the link to the
#    graphics unit on unit 0; serial transfers take time (MINIKSS_SPIDELAY); A/D converter with interrupt 31, every channel
#    reads 200h (11.7 V on the supply input: raw x 2.29 = volts x 100; another input must stay below 575).
#  - the link: request line = port 3 pin 29 (REQ), ready line = external interrupt 28 and port pin 3.30, "graphics unit
#    started" = port pin 3.20 (PINMAP gives the graphics unit's pins 1.3 and 1.17), bytes as they are (MINIKSS_LINKRAW).
#  - KPATCH 1060382: the firmware allows 10 ms for a 64-byte packet on the link (movw r0, #2710h); the emulated graphics unit
#    needs about 12 ms, so the constant is raised to 60 ms. An accommodation of the emulation, not a fix of the firmware.
#  - the remote display behind the APIX link (read through the MCU's remote handler): its status word 050000 reads AAAA00AA
#    ("alive" bytes the firmware checks and then acknowledges by clearing the low one) - ARHREG / ARHHOLD; the rest of that
#    then its colour table (see below) and the status word at 300000 (top byte AA = alive; the firmware answers 11).
# Coding. The firmware keeps 58Bh bytes of coding data (12 areas, table of offsets at 0112A528) and, while its storage is
# blank, uses the default block in its own image (0112A554). The last 7 bytes are a stamp: FF x 7 = never coded (state 1 in
# RAM 3440: the head-up display and other functions stay off); anything else is compared with the 7 characters of the vehicle
# number from CAN message 380 (equal: state 2, coded). VIN=<7 characters> writes that stamp into the default block (the
# caller sends the same characters on CAN); HUD=1 sets "head-up display installed" in it (area 0, byte 59h, bit 2). With it goes "navigation
# drawn by the cluster in the HUD" (area 0, byte 31h, bit 2; HUDNAV= leaves it off: no navigation in the HUD, and the head unit's
# picture-in-picture video goes to the instrument display instead of the HUD, see run_guidance.sh PIP=1). Both
# change the unit's image in memory, not its storage: an accommodation until the storage format is known.
# LINKSUB=<pattern>[+<skip>]:<count>:<fill> (MINIKSS_LINKSUB) replaces bytes in the signal data sent to the graphics unit;
# LINKCAP=<file> records what is sent (hmiemu/dev/g30high_linkdump.py lists the signal records); ARHLOG=1 logs every
# write to the remote handler's registers.
# TRACE=1 (developers only) patches the trace hook in (hmiemu/dev/g30high_tracepatch.py): every trace line of the firmware appears in the board log.
# UART=b0728000:153 logs the firmware's serial trace output (hmiemu/dev/g30high_trace.py shows every trace call instead).
ROOT=${HMIEMU_ROOT:-$(cd "$(dirname "$0")/../../.." && pwd)}; W=${HMIEMU_WORK:-$HOME/.hmiemu}; KD=$1; shift
WD="B0600384=100/ffffffff"
# the two remote devices' memory, stand-ins with the checksums the firmware wants (the real content is not known; the checksums
# are computed by the set-up scripts):
# - the display module, 17F3000..17FA000 (ARHMEM, hmiemu/setup/g30high_remote_mem.py): parameter blocks at 17F4000 / 17F6000
#   and the 256-entry colour table at 17F9000, which the firmware loads into the module's two table registers (30C000, 30C400);
# - the head-up display, 0A2000.. (ARHMEM2, hmiemu/setup/g30high_hud_mem.py): its four identification / calibration blocks,
#   with the values the firmware would take for an old projector read from the user's 3313.bin.
#   Its alive word 050000 starts as AAAA00AA; the firmware clears the low byte as acknowledge and that has to stay
#   (ARHHOLD=50000 would give the never-acknowledged module of before: the HUD driver then never starts).
#   ARHPAT=15000:20:4: bit 5 of its status register 015000 is the backlight's feedback - the driver's light test wants it
#   set while the light is on and clear after; here it simply reads set four times, clear four times, and so on.
[ -f $W/$KD/dfe_17f3000.bin ] || python3 $ROOT/hmiemu/setup/g30high_remote_mem.py $W/$KD/dfe_17f3000.bin || exit 1
python3$ROOT/hmiemu/setup/g30high_hud_mem.py $W/$KD/3313.bin $W/$KD/hud_a2000.bin || exit 1
[ -n "$COLD" ] && WD="B0608020=10000/ffffffff B060802c=55/ffffffff B0608030=aa/ffffffff B0608034=1b9/ffffffff B0608038=30d4/ffffffff B060803c=0/ffffffff B0608040=30d4/ffffffff B0608048=1000109/ffffffff"
env ${LINK:+MINIKSS_LINKU=0} ${LINKSUB:+MINIKSS_LINKSUB=$LINKSUB} ${LINKCAP:+MINIKSS_LINKCAP=$LINKCAP} ${ARHLOG:+MINIKSS_ARHLOG=1} MINIKSS_GDCU=1 MINIKSS_GDCREG=${GDCREG:-047204=01000000,044044=1} MINIKSS_ADC=31 MINIKSS_ADCVAL=${ADCVAL:-200} \
 ${UART:+MINIKSS_UART=$UART} MINIKSS_PINMAP=${PINMAP-1.3=3.30,1.17=3.20} MINIKSS_RDYBIT=28 MINIKSS_LINKRAW=1 MINIKSS_LINKFAST=1 \
 MINIKSS_EEPU=2 MINIKSS_SPIDELAY=1 MINIKSS_CANBASE=808400 MINIKSS_CANIRQ=62 \
 ARHREG=${ARHREG-50000=aaaa00aa,300000=aa000000} ARHHOLD=${ARHHOLD-} ARHMEM=${ARHMEM-17f3000:dfe_17f3000.bin} ARHMEM2=${ARHMEM2-a2000:hud_a2000.bin} ARHPAT=${ARHPAT-15000:20:4} CAN=${CAN-can} EEP=${EEP:-eep.bin} WAKE=${WAKE-9:78} RDY=${RDY:-1.3} REQ=${REQ:-3.29} KDIR=$KD IMG=3313.bin BASE=1000000 U2=none \
 KPATCH="${KPATCH-1060382:4ef66020} ${VIN:+112aad8:$(printf '%s' "$VIN" | xxd -p | cut -c1-14)} ${HUD:+112a5ad:06} ${HUD:+${HUDNAV-112a585:06}} ${TRACE:+$(python3 $ROOT/hmiemu/dev/g30high_tracepatch.py)}" KLOG=${KLOG:-3} \
 HOLD0="B0600610=80/C0 B0600614=80/C0 B0600618=80/C0 B060061c=80/C0 B0600620=80/C0 B0600624=80/C0 B0600628=80/C0 B060062c=80/C0 B0600284=500/10500 B0C00004=80000000/80000000 B0A00248=100/100 B0600180=70000/70000 B0C00044=80000000/80000000 B0B40004=10000/10000 B0B40014=10000/10000" \
 HOLD="B0C000C4=80000000/80000000 B0C00084=80000000/80000000 B0600180=F0000/F0000 $WD B06001ac=1f0b0b/ffffffff $HOLD" \
 zsh $ROOT/hmiemu/families/g30_mid/run_kss_qemu.sh "$@"
