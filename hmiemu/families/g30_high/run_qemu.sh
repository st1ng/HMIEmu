#!/bin/zsh
# run_qemu.sh <directory in the work folder> <seconds limit> <qgdb.py commands...>: the G-series "IC High" cluster's graphics unit
# (IC_HIGH-BO, Bosch: i.MX6, INTEGRITY 11.0.4; units 3314 boot image, 3315, 3316 assets) on the minidig QEMU board.
# The directory (default g30-high; one per software version if several are kept) holds 3314.bin 3315.bin 3316.bin as
# written by swfl_unpack.py. Made here on first use: nor3.bin, boot/ (norboot_unpack.py: the LZ4-packed sections of 3314) and
# full.bin (the sections as in RAM from 10800000, two patches - see norboot_unpack.py).
# Where things are: the NOR chip (one CFI chip, MINIDIG_CFI, because the kernel asks for its type) starts at flash address
# DC000000 = physical 08000000 (the firmware reads its asset region DD480000 at physical 09480000). So 3314 (DC320000) and 3315
# (DC340000) lie at 08320000 / 08340000, and of 3316 only the last 64 KB (DC370000: its description table and signature).
# The rest of 3316 (D9820000..: five asset libraries, "GSS_HMI_NAND") is not in the NOR: the flash loader stores it as files
# in the NAND chip's file system (ENBD). NAND (default nand.img, made blank) is a Spansion chip here (NANDID 01 F1 00 1D: the
# kernel takes only maker 01 with device F1 / DA / DC); with no files in it the HMI's "AssetLoader could not load file".
# hmiemu/setup/g30high_nand.py <dir> writes nand.img with 3316 in it and the file table flt.bin (see run_picture.sh).
# STUBW: the boot loader's clock setting the kernel insists on (CCM CSCDR3 = 00010841, CBCMR = 00222324, else it refuses to change it and never
# creates its display devices IPUDev1 / 2), and the first word of the boot loader's data table in the on-chip RAM (00922000,
# ".bootDataTable", read through the kernel's "BoardIdDev"): the hardware layout 2 - with less the graphics unit's video
# capture service refuses to start ("Cannot init capture for the hardware layout"), and with it the picture-in-picture video.
# The kernel's console is the first serial port: <dir>/q_ser0.txt.
ROOT=${HMIEMU_ROOT:-$(cd "$(dirname "$0")/../../.." && pwd)}; W=${HMIEMU_WORK:-$HOME/.hmiemu}; D=$1; shift
cd $W/$D || exit 1
# nor3.bin: the NOR image without, nor3f.bin with the NAND file table (flt.bin, written by g30high_nand.py together with nand.img)
N=nor3.bin; [ -f flt.bin ] && N=nor3f.bin
[ -f $N ] && [ ! flt.bin -nt $N ] || python3 - $N <<'P'
import sys, os
B = 0x08320000; E = 0x0A000000; n = E - B; acc = (1 << (8 * n)) - 1
L = [('3314.bin', 0x08320000, 0), ('3315.bin', 0x08340000, 0), ('3316.bin', 0x08370000, 0x2B50000)]
if sys.argv[1] == 'nor3f.bin': L += [('flt.bin', 0x084A0000, 0), ('flt.bin', 0x084C0000, 0)]
for f, a, o in L:
    d = open(f, 'rb').read()[o:]; acc &= int.from_bytes(b'\xff' * (a - B) + d + b'\xff' * (E - a - len(d)), 'little')
open(sys.argv[1], 'wb').write(acc.to_bytes(n, 'little'))
P
[ -f full.bin ] || python3 $ROOT/hmiemu/setup/norboot_unpack.py 3314.bin boot --full full.bin --patch || exit 1
STUBW="${STUBW-20c403c=10841 20c4018=222324 922000=2}" MINIDIG_CFI=8000000:8000000 DIR=$D FULL=full.bin ENTRY=10800000 GTHZ=396000000 NAND=${NAND-nand.img} NANDID=${NANDID-01f1001d} NORS="$N@08320000" PATCH="$XP" $ROOT/hmiemu/families/mini_digital/run_qemu.sh "$@"
