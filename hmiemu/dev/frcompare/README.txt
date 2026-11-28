frcompare: proves that the C FR core (hmiemu/run/fr/frcore.c) runs an image exactly as the Java FR core of the Nikon
firmware tools does. Developer tool; nothing in the app uses it.

Files
  FrTrace.java  runs an image on the Java core (FrEmulator, FrCPUState, FrInterruptController), one clock tick at a time
                as HudRun does, and prints the trace below. It is in the emulator's package (com.nikonhacker.emu) so that it
                can see which ticks execute an instruction.
  frtrace.c     the same run on frcore.c, the same arguments, the same output.
  compare.sh    builds both, runs both, compares; on a difference it traces the window where it happened and shows the
                first differing instruction.
  fuzzgen.py    writes a made-up test image of random instructions (no firmware), see its docstring.

Arguments (both tracers):
  <image> <base hex> <entry hex | vec> <instructions> [options]
  vec           the entry is the word at base + 0x3FC (the reset vector), as HudRun takes it.
  --hash N      print "H <instructions> <cycles> <pc> <hash>" every N instructions. The hash is a running FNV-1a hash of the
                state after every instruction: pc, cycle count, R0..R15, PS, RP, TBR, MDH, MDL, SSP, USP.
  --trace F C   print that state in full for instructions F .. F+C-1.
  --irq v:icr:period[:first],...
                request interrupt v with the fixed level icr every period cycles (the first at cycle "first", default
                period). Requests go into FrInterruptController (Java) or an equal queue (C). As in HudRun a request stays
                pending after it was taken and is withdrawn when the handler's first instruction is next.
  --tbr hex     TBR after reset (default: what the Java core's reset gives, 0x000FFC00).
  --mem lo-hi,...  ranges hashed at the end (default 0 to the end of the image).
  --rom lo-hi   HudRun's HUD_ROM: an instruction address in the range returns to RP at once (the chip's boot ROM, which
                the images lack).
  --poll        HudRun's rule for registers polled without being written, on HudRun's I/O ranges: after 3000 reads of a
                byte since its last write, the byte reads inverted for 3000 reads, then as stored for 3000, and so on.
                On the C side these ranges go through is_io and the read/write callbacks, so this mode also checks that
                the C core reads and writes each location as often as the Java core does (the END line counts the bytes).
  --coverage    (C only) distinct instruction addresses and the instruction kinds that never ran.
  --bench       (C only) the bare step loop, for speed.
The END line gives the instruction and cycle counts, the final pc and hash, a hash of the memory ranges, the number of
interrupt entries (taken interrupts and INT instructions) and the I/O byte counts.

Memory is plain RAM at every address, 0 where the image does not cover it. The Java memory creates a 64 KiB page when it is
first used, but only if the next page is free too (it searches for two free pages), so FrTrace creates the pages of the
image and of the --mem ranges at the start, in order; it also creates the page of an instruction address before the first
fetch from it. Neither changes what the core does.

Running (JDK 17; NIKON_TOOLS is the folder with the compiled Java classes in out/ and nikon-firmware-tools/):
  NIKON_TOOLS=... JAVA_HOME=... ./compare.sh <image> 40000 <entry> 200000000 --rom bf00-c000 --poll --irq 63:20:49999,32:18:20000
  python3 fuzzgen.py 1 <scratch>/fuzz1.bin
  NIKON_TOOLS=... JAVA_HOME=... ./compare.sh <scratch>/fuzz1.bin 40000 40010 20000000 --mem 0-100000,500000-600000 --poll --irq 63:20:997,40:17:3001
Each tracer is stopped after FRCOMPARE_LIMIT seconds (default 290). Firmware images stay in the work folder; never copy
them here.
