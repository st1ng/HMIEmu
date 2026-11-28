# Family `mini-f5x-basic`: MINI F5x basic cluster

State after round 8 (FPU instructions and address alignment; several earlier conclusions are corrected at the end of section 6). One processor. The real firmware starts on the lab's FR runner and, with the two serial memories and the whole flash image present, runs
through its start-up into normal operation: clock, operating-system tick, both EEPROMs (it also writes them), CAN controller, stepper motors and PWM outputs
are driven. The display is a Yamaha YGV641 sprite controller on the external bus (section 6); its programming manual was not found, so nothing is drawn. Every statement below was found
by reading or running the firmware unless it is marked "unverified". No vendor data is quoted; addresses and structure only.

Terms: **FR81S** is Cypress / Fujitsu's FR family core of the MB91 / CY91 series (big-endian, 16-bit instructions, FR60 instruction set plus
extensions). **OS tick**: the 1 ms interrupt of the operating system. **DICR**: the delayed-interrupt register (task switch request).

## 1. What the unit is

Logistic name `KOMBI-MINI_B` (MINI F54, F55, F56, F57, F60; variants `-ASIA_BENZIN_RD` (also `-ASIA_DIESEL_RD`, `-ASIA_BEN_JCW_RD`), `-BAS_AS_B5_JCW`,
`-BAS_EC_B5_JCW`). Project name in the unit descriptions: "F56 Base VA". This is **not** a variant of `mini-f5x-hud`: there is no ARM processor,
no graphics chip in the units and no HUD (the 6WA cluster of that family has an FR plus a Fujitsu MB86 graphics ARM; this one has one FR81S-class
microcontroller). The "S6J" string in the graphics unit that suggested a Traveo graphics MCU is a chance byte sequence in compressed data.

| unit | what it is | where |
|---|---|---|
| `23c0` (versions 002_014_001, 010_014_000; `23c1` is the other region's build) | the application, 2.6 MB image: vector table and data from 0x78000, code from 0x100000 to 0x19FFFF (descriptions say segments 0x78000..0xDFFFF, 0x100000..0x19FFFF) | internal flash |
| `23c2` (CCDB, version 010_011_000) | texts (check-control and service messages in many languages, "SBMV" header) | 0x1A0000..0x23FFFF internal, 0x90000000 part (128 KB) |
| `23c3` (graphics, Asian build) / `23c4` (Latin build) | picture and glyph data; a directory of small bitmaps with screen positions at 0x240000..0x27FFFF, and in `23c3` a 16 MB part at 0x90020000 (looks like Asian character glyphs; the Latin build has no such part) | internal flash plus external memory |
| `23bf` (boot loader update) | boot loader, code from 0x80000 to about 0xA9000 | internal flash |

There is no `flsl` unit for this part. The flash region 0x40000..0x77FFF and 0xE0000..0xFFFFF (reset vector area of the chip, the boot block) is in no
unit: the application's own vector table at 0x78000 is activated by the firmware itself (it sets TBR to 0x78000); the chip's first start-up code is
not available. The "0x90000000" address in the unit descriptions is a tool convention for the external serial memory on the chip's HS_SPI interface
(the chip maps it at 0x10000000, unverified for the exact device).

## 2. The processor

Identified by registers, not by a part number in the units: the firmware's register map matches the **FR81S family of the CY91570 / MB91590 hardware
manuals** (Infineon / Cypress document 002-05574, public): delayed interrupt DICR at 0x44, reload timers at 0x48..0x64 and 0x100..0x114 (TMCSR0 at
0x66), watchdog at 0x3C..0x3F, multi-function and LIN-UARTs at 0xB0.. and 0xD0.. (UART2 at 0xD0, UART4 at 0xE0), CAN controllers at 0x2000, 0x2100,
0x2200 (Bosch C_CAN register layout), interrupt control registers one byte per vector from 0x440, reset cause at 0x480, clock control at 0x510.., port
function registers EPFR from 0xE60. The exact chip is one of the larger devices of the 59x series (more flash than the CY91F57x, which has 1.1 MB; the
firmware needs 2.5 MB, and the unit descriptions use an external HS_SPI memory); the MB91590 supplement names HS_SPI. The 59x series also has a
graphics display controller (GDC, base 0x400000); the firmware has **no reference to it**, so this basic cluster does not use a graphics controller.
How the display is driven is open (section 6).

**Instruction set.** The firmware uses instructions of the FR80 / FR81 class that the FR core of HMIEmu (`hmiemu/run/fr/frcore.c`, FR60 class) did
not have. Found from the code and made to run:

| encoding | meaning |
|---|---|
| `07 2n` + 16-bit word | CALL with a 20-bit signed offset (n = bits 19..16, offset in words, relative to the instruction after the 4-byte instruction); return address is the next instruction |
| `17 2n` + 16-bit word | the delayed form (CALL:D): one delay slot, return address after the slot |
| `17 DC` + mask word, `07 DC` + mask word | push / pop of 8 extension registers (the interrupt entries and exits use masks 0xFF00 and 0x00FF; what the registers are, for example a floating-point bank, is not known; the core keeps them as plain words) |
| `17 87`, `07 87`, `17 86` .. | push / pop of dedicated registers 6 and 7 |

Evidence for the CALL form: of about 14,000 such instructions, with the offset taken from the instruction after the four bytes, more than half
land on a function entry (a push of the return register, or a frame set-up), and with the offset taken two bytes earlier 78 percent land on a return
instruction, that is on the last word of the previous function. The delayed form is confirmed by the instruction after it, which is an ordinary
one-word instruction that uses the argument registers of the call. Both forms are run by the core; with them the start-up goes through.

## 3. Memory and start-up

- Flash 0x78000 .. 0x19FFFF is loaded as one image with 0xFF in the gaps (base 0x78000); RAM from 0x10000 (the firmware clears 0x104E0.., sets the stack
  from a table word near 0x7855C, copies initial data from 0x785AC to 0x1E130, 7.2 KB). Peripheral registers are below 0x10000.
- Entry: the reset vector word at 0x78000 + 0x3FC points to 0x100000 (C start-up: stack, clear, copy, main at 0x19AB16). main calls five start-up
  functions in turn; the last starts the operating system: a stack-pattern fill, a start-up test, then a request of the delayed interrupt (DICR = 1)
  and a wait for the task-switch handler (vector 63).
- Interrupt vectors the firmware uses (control register values are written early): 18 (reload timers 0/1/4/5: **the OS tick**, reload timer 0 with
  reload value 7999 and its compare register written by the handler: 1 ms on an 8 MHz time base), 24 and 28 (LIN-UART2 and LIN-UART4 reception), 35
  (CAN2 / up-down counters), 47, 62, 63 (delayed interrupt), 16 and 17 (external interrupts; their handlers only disable themselves: wake-up pins).
  All other vectors point to one shared unexpected-interrupt stub.
- The clock start-up waits on status bytes at 0x511 (bit 1) and 0x52D (bits 7..6, once 10 then 00); the runner counts these bytes up while they are
  polled (`HUD_SWEEP`), which satisfies every pattern.
- The firmware reads the reset cause (0x480, 0x51A, 0x56D, 0x585, 0x586, 0x590) and maps it to an AUTOSAR-style reset reason; the start-up test
  does not reset the chip (an early guess was wrong: the write of 1 to 0x44 is the delayed-interrupt request, answered by the vector 63 handler).
- Delays: the firmware uses the baud-rate generator register of a LIN-UART as a down counter (write 0xFFFF into 0xD6, poll); the runner's polling
  rule ends these waits (about 20,000 reads at most).
- Watchdog: a write of 0xA5 to 0x3F (clear sequence) from a one-line function at 0x198D12; the loops call it.

## 4. Devices in the runner (`hmiemu/run/fr/frrun.c`)

Settings used by the recipe `hmiemu/families/mini_f5x_basic/run_fr.sh` (all are `HUD_*` environment settings of frrun; descriptions in the file header):

| setting | what it is for this unit |
|---|---|
| `HUD_ENTRY=100000` | start address (the real start-up code is not in the units) |
| `HUD_ICR1=1`, `HUD_DICR=44` | one interrupt control byte per vector from 0x440 (FR81S layout; the FR60 core of the earlier families has one per two vectors); delayed interrupt register at 0x44 |
| `HUD_SWEEP=52d,511` | clock status bytes |
| `18 40000` (arguments) | vector 18 every 40,000 ticks: the OS tick (the real period is 1 ms; the tick-to-time ratio is arbitrary) |
| `HUD_SPI=d0:d:8::2,e0:b:10::2` | the serial EEPROMs: LIN-UART2 and LIN-UART4 used as clock-synchronous masters (SMR = 0x87, mode 2, SCR = 0x17), chip selects bit 3 of port data register 13 and bit 4 of port data register 11 (low = selected), two address bytes. The firmware sends 0x9F (reads a 3-byte or longer ID and polls), 0x05 (status), then 0x03 reads of 1 byte at about 21 addresses spread over 0x0000..0x07FF; with a blank (all 0xFF) memory it never writes (no 0x06 / 0x02) |
| `HUD_CAN_MODEL=1 HUD_CAN_BASE=2100 HUD_CAN_VEC=35` | the C_CAN-layout model of the runner at the controller the firmware uses |

## 5. What happens, and the gates found

The first version of this work stopped in a start-up state; the cause was in the runner set-up, not in the firmware:

1. **Two serial memories.** LIN-UART2 (chip select bit 3 of port data register 13) and LIN-UART4 (chip select bit 4 of port data register 11) both
   carry EEPROM-style memories (commands 9F, 05, 03, 02, 06, 04; two address bytes). Without a partner on UART4 the application waited for its answer
   and never armed its operating-system alarms. With both, the start-up passes (coverage grows from 6,000 to over 60,000 instruction addresses). Blank
   (0xFF) or zero memories both work; the firmware uses defaults and writes (about 230 write commands in 1.5 G ticks).
2. **The flash image must contain the other units' internal parts**: the application jumps into 0x1A0000 and further (the CCDB unit `23c2`) and uses
   `23c3`'s directory at 0x240000. Without them the unit left the image at about 12 M ticks and the runner restarted it 20 times. The recipe loads
   `23c0`, `23c2` (0x1A0000 and 0x330000) and `23c3` (0x240000).
3. **CAN**: the controller used is the one at **0x2100** with interrupt **vector 35** (the handler of vector 34 is the unexpected-interrupt stub; the firmware
   sets the level of 35 only). The runner's C_CAN model works there.

## 6. The display: a Yamaha YGV641 graphics controller on the external bus

Found through the periodic two-byte read of the external bus area (0x80000000..0x80000007, eight byte registers; chip-select timing set by a bus-mode
function that also writes 0x489 and 0x840..): the firmware's driver sources are named in its assertion strings (`LcdDrv\V1nDrv`, type names `Y641_...`: pattern
memory `PMEM`, colour palette `PLTI` with 8, 6, 4 and 1 bits per pixel, sprite layers with position / size / alpha / magnification, macro layers, scenes). The
part is Yamaha's **YGV641** (a WQVGA sprite graphics controller, "AVDP3E" in some listings). Its programmer's manual was not found (the public datasheet page
is behind a bot check and is only two pages); nothing below comes from a manual.

What the driver does (read from the code, then confirmed with the stand-in):

- The start-up is a step table at 0x903B4 (12 entries of function and wait count, state byte at 0x18031, wait counter at 0x18032, error flag at 0x18035). Step 3
  reads the status register 2 and flags an error unless **bit 5 is set**; with the flag the whole sequence starts again after 14 M ticks. With bit 5 set it
  proceeds (the recipe's stand-in does that).
- Register map as used: 4 = index of a register file of about 0x7F entries, 5 = its data (the driver writes the file in one block of about 100 entries: timing
  values at 0x00..0x1C, then 0x1F..0x66 mostly zero with 0xFF at 0x49 and 0x4B..0x4E, 0x7E); 7 = command register (the driver writes 2 and polls status 2 and register 7;
  **bit 1 of register 7 is the busy flag**); 2 / 3 = a second, command-and-data pair (writes of 0x10, 0x00, 0x90 to 2 with data at 3, and reads of 3 after 0x90);
  6 = read port (seen 220 times).
- Commands are packets in register file entries 0x55..0x5B (a command number or length, parameters), started by W7 = 02: for example 0x56 = 18, 1B, 03, 81;
  0x55 changes from 02 to 22 once the controller is up.
- After start-up the driver reads and writes entries 0x27..0x2F (a pattern memory address and data window: 0x2C..0x2F written with 0, reads through 5).
- **The restart was the missing DMA controller.** The driver writes blocks to the chip by DMA: channel 1 of the on-chip DMAC (DCCR 0x00010303 = software request, burst, byte items, 4-byte
  blocks, source counted up, destination fixed; DTCR counts blocks; DSAR = RAM buffer; DDAR = 0x80000000 + n) and then polls DCSR bit 0 (normal completion). With plain memory for the
  DMAC registers the poll timed out, the driver flagged a bus error (RAM byte 0x1300C), the state machine at 0x18030 went from "running" (2) to "stopping" (3) and restarted every 14 M ticks.
  The runner now has a DMAC model (`HUD_DMAC=1`: a write of DCCR with CE set runs the transfer at once, clears CE and DTC, sets DCSR.NC). With it and the stand-in the driver reaches state 2 and stays
  there (no restart).
- The DMAs seen during start-up (in order; `HUD_DMAC_SAVE=<prefix>` writes their source bytes to files): 4096 bytes from RAM 0x15010 to register 0 (twice, the second is a repeat or verify),
  3520 bytes from RAM 0x13010 to register 1 (twice). The first block is mostly zero with one 0x10 byte every 12 bytes (a table of 12-byte entries, 342 of them: unverified: layer or
  sprite attribute records); the second starts with four zero words and then 16-bit pairs that increase (0x100C, 0x2014, 0x2C1C, 0x3C28 ...: unverified: an address table). Register 0 is therefore a data port
  (probably attribute memory) and register 1 a second data port (probably the pattern memory or a table); which is which is a guess.
- After start-up the driver is idle in state 2: no further traffic to the chip in 2.5 G ticks, with or without the CAN feed. Why (read from the code, all addresses in the application image):
  - The driver takes commands through a one-slot queue (pending function pointer at 0x18020, filled by the function at 0x16AD0E; executed by 0x16ACAA from the main loop). The slot is never filled.
  - The only callers of that function are in the HMI layer: a **screen dispatcher** (0x12B478: screen id in 0x116B4, state in 0x116B5, handler table of 174 entries at 0x7D1EC) and its request function (0x12B526, 7 callers in 0x12A4D8..0x12AA40).
    The dispatcher is idle (state 0, screen id 0xAE = none) and no request ever arrives: the callers are reached from a table of 16-byte event records (handler pointers such as 0x114142, 0x114B86, 0x114428, 0x109CD2 around 0xC09E0) that the run never dispatches.
  - So the display waits for an HMI event that the test inputs do not produce (candidates: the ignition / power-state message in a form the firmware accepts, a coding-dependent mode, or an internal state such as "welcome"). Not yet found.

**A/D converter and supply (checked in round 6).** The firmware scans 40 channels (channel number into ADSCH / ADECH at 0xAA / 0xAB, start by writing 0x82 to ADCS1 at 0xA4, wait for **INT = bit 6**
of ADCS1 for up to 15 polls, read the 10-bit result at 0xA6, store it in a table at 0x1180C). The runner can answer: `HUD_ADC_BASE=a4 HUD_ADC_VEC=-1 HUD_ADC_TICKS=0 HUD_ADC=<default>[,<ch>=<value>...]` (10-bit values in hexadecimal, as everywhere in the merged runner; the findings below were
made with decimal values, so 600 is 258 here and 700 is 2BC; an answered conversion sets INT and clears BUSY at once). Without it the conversions never complete (the table stays 0) and the firmware behaves as in all earlier sections.
- Channel **23** is the one that decides about the communication stack in the experiment: with all other channels 0, channel 23 at 600..700 lets the CAN driver run (some object reads), at 512 and below or at
  750 and above it does not (window about 560..720: the supply voltage divider, unverified which pin). Channel 6 is an NTC-type temperature input (polynomial conversion at 0x130E3A..).
- With the converter answered, the CAN driver is initialised over and over (four times in 1.5 G ticks, 190 object set-ups against 32) and the receive objects are barely read (12..38 reads of 3,500 frames), and
  without the converter model it runs and transmits (3,221 frames in 4 G ticks). So a measured supply value sends the unit through a start / stop cycle of its communication that the unmeasured case does not.
  Why is not yet known (a power-state or bus-off recovery loop are the candidates). The screen dispatcher still gets no request in either case (screen id stays 0xAE).
- The display driver keeps re-uploading its 3520-byte table every 2 M ticks and rewrites the same register file (timing entries) each frame period; no layer / sprite content has been sent.

**Round 7: network management and the supply (checked; not resolved).**
- With the converter answered (channel 23 = 640, others 512) the CAN controller (CAN1 at 0x2100, vector 35) is initialised at 8.7 M ticks, again at 215 M and 606 M (stopped at 401 M and 799 M by the
  driver's stop call at 0x11C2AE) and finally at 995 M ticks, after which it stays up to 6 G ticks (no bus-off: STATR shows TXOK and RXOK, LEC 0). The first receive interrupt of the driver
  (0x104978) arrives only at 995 M ticks in that run; with the wake flags poked (EIRR0 bit 6, EIRR1 bits 2 and 3) the first one is at 12 M ticks, 104 interrupts then stop at 39 M.
  Frames received 3,487 / 8,387 (2.5 / 6 G ticks), object reads 36..104, frames sent 30..66: the application does not run its periodic comm tasks in that mode.
- Without the converter model the comm tasks run (about 7,400 object reads and 3,200 frames sent in 4 G ticks) but the screen dispatcher stays idle as well.
- No single channel changes this: groups of 10 channels at 0 or at 1000 with channel 23 at 640 give reads between 10 and 52. A start / stop of the comm is a power-mode decision that depends on something
  other than the 40 channel values (or on a combination).
- The dispatcher's input is a table of 15 event records at 0xC0980 (16 bytes: handler pointer in the last word, event id 0x11, 0x27, 0x28, 0x3E, 0x85, 0x86, 0x22, 0x2E, 0x14, 0x19, 0x31, 0x23, 0x3D, 0x2F and
  one more); no code reference to the table start was found by constant search (it is probably reached through a pointer table or a computed address). None of its handlers is executed.

**Round 8: three runner faults that explain the "idle" findings above (corrects the statements marked "never" in this section).**
1. **Unaligned accesses.** The FR core of HMIEmu did not drop the low address bits of halfword and word accesses (the chip ignores them). Fixed in `frcore.c`. With it the run behaves as before in the first 1,000 M ticks.
2. **The unit has a floating-point unit, and the core did not know it.** FR81S has single-precision FPU instructions (16 registers FR0..FR15, FCR with the condition code in bits 31..28);
   the instruction formats are in the public "FR81 Family Programming Manual" (Fujitsu CM71-00105-1E, chapter 7; the text is kept in the work folder, not in the repository). They are 32-bit
   instructions: first word `07xx` (loads, calculations, MOV Rj,FRi, FBcc) or `17xx` (stores, MOV FRi,Rj, FBcc:D), second word the register fields. Until the first one was met
   (about tick 1,000 M, code at 0x16B7BC) the runner stopped on an undefined instruction, **burned the remaining ticks at one pc and showed no activity: every "nothing happens after
   1 G ticks" observation of the earlier rounds (no CAN reads, no display traffic, "stays up to 6 G") is the dead processor, not the firmware.** `frcore.c` now runs FLD (all five forms), FST, FLDM / FSTM,
   FADDs, FSUBs, FMULs, FDIVs, FMADDs, FMSUBs, FSQRTs, FABSs, FNEGs, FMOVs, FiTOs, FsTOi, FCMPs, FBcc and FBcc:D and MOV between R and FR (exceptions and flags other than the condition code are not modelled; rounding is to nearest).
   The extension-register push / pop `17DC` / `07DC` of the interrupt entries is FSTM / FLDM of FR0..FR7 (frlist bit order as in the manual). Unit tests in `tests/test_fr80_core.py`.
   Result: the CAN driver works for good after the last start-up (object reads 5,700 and 2,900 frames sent in 3 G ticks, 75,000 operating-system ticks), the HMI code runs (30..50 percent of the code blocks of 0x100000..0x19FFFF are executed).
3. **Start-up sequence of the power-state manager** (read from the code: state byte 0x1D2CB, request counters 0x1D2C5 / 0x1D2C6, a 5 s timer 0x1D2B8): after a power-on the unit waits 5 s for a run request, goes to "sleep" and restarts at 0x100692 (reset reason 6) twice
   (401 M and 799 M ticks) until the communication manager asks for full communication at about 995 M ticks (40,000 ticks per millisecond; the CAN controller is started only then, which is why the first 995 M ticks show no receive traffic).
   The wake flags (0x550 bit 6, 0x554 bits 2 and 3) are polled only in that sleep loop; poking them early does nothing.

What the unit still does not do, now with a working processor: the display driver sends only the register file refresh (about every 20 ms) and the identical 3,520-byte table every 50 ms (900 uploads compared: all equal); no pattern, palette or layer data.
Reading the code again (all unverified, from code and call graph):
- The 15-record table at 0xC0980 (ids 0x11, 0x27, 0x28, 0x3E, 0x85, 0x86, 0x22, 0x2E, 0x14, 0x19, 0x31, 0x23, 0x3D, 0x2F) is almost certainly **the diagnostic service table** (the ids are the UDS service numbers: session, reset, security access, read / write data, routine control, IO control, tester present ...), so "never dispatched" only means that no tester talked to the unit.
- The "screen dispatcher" at 0x12B478 with 174 handlers (table 0x7D1EC) and the driver command queue (0x16AD0E) are used only by diagnostic routines (the request sites 0x12A4D8, 0x12A624, 0x12A710 are handlers of the services 0x23, 0x3D, 0x2F; a table at 0xBE8A0 has IO-control handlers, one of which, 0x192CBC, sends display commands). They are **not** the normal drawing path, which has not been found yet.
- The HMI message queue (0x1DD70, filler 0x116C4E) only accepts messages when a stored mode record (0x1DD96, copy of an NvM block at 0x1DD9A whose default is all zero) has type 1; with the blank EEPROM it never does. Poking the record makes the queue run (it feeds internal diagnostic requests such as the read of identifier 0x1704), but nothing is drawn either. Whether a populated EEPROM (factory data) turns the display on is open.
- An experiment with all 29 receive identifiers fed (zero data, 20 ms) executed 2,000 more code addresses and changed nothing at the display.

**Round 9: the gate of the drawing path was the display stand-in (status register 6), not the vehicle state.**
Found statically (call graph of the only DMA user, 0x16561A, and of the driver's frame task 0x16B0E4), then confirmed by running:
- The driver's frame task reads the chip's status registers 6 and 7 directly (byte reads at 0x80000006 / 7; function 0x166768 splits them into flags: bit 1 of status 6 = "render pending", bit 4 and bit 3 of status 6 and bit 2 of status 7 = three other flags that set bytes 0x1802A / 0x1802B).
  Only when bit 1 of status 6 is set does it call the draw dispatcher 0x1653D2 (five handlers 0x16A816, 0x16A8C4, 0x16A96E, 0x16AA18, 0x16AAC2 = the data uploads), and it then writes the same bit back (a write of 0x02 to register 6: write-one-to-clear).
  The stand-in returned 0 for register 6, so nothing was ever drawn. (Bit meaning is a guess from the behaviour: a frame / vertical-sync flag.) The earlier "mode record" and "diagnostic" gates (round 8) are not the cause; no poke is needed.
- Stand-in change: `HUD_EXTDEV_FRAME=<ticks>` sets bit 1 of status 6 once per period (recipe: 800,000 ticks = 20 ms) and clears bits written as 1. `HUD_EXTDEV_ST6=<hex>` is a fixed value for experiments.
- With it the driver uploads in the display's idle window protocol (all unverified, from the traffic): register-file entry 0x27 = window select (0 idle, 1 = second memory, 2 = first memory), entries 0x28 / 0x29 = byte address in the first memory (high, low) or 0x2A / 0x2B in the second,
  then a DMA of the RAM shadow bytes to register 0 (first memory) or register 1 (second memory), then entry 0x27 = 0. Per frame in which something changed: shadow chunks from 0x15010 (sizes 12..144 bytes, at addresses 0x1000, 0x1090, 0x1FA0 ...) to the first memory, and the 3,520-byte table from 0x13010 to the second memory.
  The 4,096-byte shadow at 0x15010 is the first memory's picture description: scene / layer records (12 bytes: type 0xE0, 0x20, 0x00, 0xC0 ...; 0x10 = unused), glyph lists (16-bit pairs of glyph code and advance width: text lines), and at the end (0xF9C..) a table of 8-byte pattern descriptors
  (a 24-bit pattern address with a flag byte 0x40, then four bytes that look like x, y, width, height). The pattern addresses (e.g. 0x8470F6) fall inside the 16 MB graphics part of unit `23c3`; the pattern data itself is **not** sent by the processor: the chip reads it from its own flash (the unit descriptions put `23c2` / `23c3` at 0x90000000 / 0x90020000).
  The bytes found there are high-entropy with 0xFF runs, so the patterns look compressed; the format is not known and there is no manual: the renderer is NOT written. Dump of the shadow at the end of a run: `HUD_DUMP=15010:1000,13010:dc0`.

**Round 10: fallback decode of the patterns (no manual; everything unverified; nothing decoded, no picture).**
- The unit's segment list (COMPRESSION-STATUS) shows that the pattern flash part of `23c3` (0x90020000..0x90C1FFFF, 11.9 MB; the last three segments are packed but only hold 0xFF fill) is stored **uncompressed** in the unit, so `swfl_unpack` has not left anything packed. Only 0x260000..0x27FFFF of the directory part is NRV-packed (already unpacked).
- Statistics of the pattern part: 7.5..7.6 bits of entropy per byte over the whole 11.9 MB, bit balance 49.4 percent ones, no byte-lag correlation, very frequent 0xFF runs of 8+ bytes; the most frequent byte values (12, 200, 50, 100, 6, 228, 24, 134, 25, 108, 216) are shifts of a few short bit patterns (11001, 110, 1101100), which points to a **bit-packed variable-length code** (or a scrambled stream), not to raw 1/2/4/8 bpp bitmaps.
- Descriptor test: with the descriptor address taken as a byte offset into the part (file offset = address - 0x90000000 - 0x20000 does not fit the range, address = file offset does) the distance between neighbouring descriptor addresses (e.g. 0x807E7F -> 0x807EE7, 104 bytes for 9 x 12 pixels; 0x813A1A -> 0x813AD9, 191 bytes for 10 x 12) matches no w*h*bpp for 1, 2, 4 or 8 bpp and no header word was found at the starts; the neighbouring descriptors are not necessarily adjacent patterns, so the test is weak.
  The addresses are not found as 3-byte values in the directory part at 0x240000 either.
- The 3,520-byte second-memory table is **colour ramps**: 55 tables of 16 four-byte entries (00 RR GG BB), many of them grey ramps (00 14 20 30 44 58 68 7C 90 A4 B8 C8 D8 E4 F0 FC) or coloured gradients; the other tables are 16-entry offset lists. This suggests 4 bits per pixel (16 levels) for glyphs and icons, applied through these ramps.
- Not tried: a Huffman / LZ decoder search, or recovering the code table by matching the glyph shapes of a known text. The starting points for a future attempt: the glyph lists (code, advance width) in the shadow at 0x15010, descriptor sizes (digits are 9 x 12), and the ramps above.

So the way to a picture is: (1) the chip's programmer's manual (register file, command packets, pattern memory port, palette, layer tables), or reverse
engineering the driver code (it is sizable, about 0x1660xx..0x16A7xx, with named parameters) far enough to recognise the command packets; (2) a renderer for the
layers (sprites with 1/4/6/8-bit palettes, alpha, position) on a 256 x 96 or the display's size; the graphics unit `23c3` is the pattern data.

Also seen and not display: the port data register 7 square wave (a frequency output), the stepper-motor controllers (needle drive, see below) and the PWM generators.

**Needles**: with the CAN feed of `mini-f5x-hud` the stepper controllers (0x200..0x22F) show a start-up sweep (values 1022 / 256 / 512 / 766) and then a settled pair
826 / 98 on the second motor; the first motor's pair varies (800 / 100 to 400). `hmiemu/dev/mini_basic_needles.py` draws four small dials from a `HUD_PORTLOG` log (our
own drawing, quadrant not decoded).

**CAN objects** (receive, standard identifiers): 03C, 0C0, 0D9, 199, 19A, 19B, 1EE, 1F6, 2A5, 2B8, 2FA, 39E, 3CB, 3E9, 43A, 6F0..6FD, two mask objects (000; 12F and 1A1
are among what they take) and one transmit object: the same set as `mini-f5x-hud`. With the feed the unit received 4,187 frames and transmitted 2,120 in 3 G ticks.

## 7. Reproduce

    HMIEMU_PSDZ=<psdzdata> HMIEMU_WORK=<work folder> LIMIT=120 sh hmiemu/families/mini_f5x_basic/run_fr.sh 1500000000 tag

(builds the image from `23c0`, `23c2`, `23c3` at the first call; needs the FR runner built with `cc -O2 -o frrun frrun.c frcore.c -lm` in `hmiemu/run/fr`; output
`<work>/mini-f5x-basic/<tag>/fr.txt` with a profile and the register histogram, and `cover.txt`). Developer settings: HUD_SPI_TXINT=1 (transmit interrupt of the serial channels without HUD_SPI_TX; the merged runner raises it only with HUD_SPI_TX or this), HUD_DMAC=1 (DMA controller), HUD_DMAC_SAVE=<prefix>, HUD_EXTDEV=1 (display controller stand-in), HUD_EXTDEV_FRAME=<ticks> (its frame flag; needed to see any drawing), HUD_EXTLOG=<file>, HUD_PORTLOG=<file>, HUD_IRQDBG=<tick> (pc, PS, pending interrupt requests every 20 M ticks), HUD_CALLARGS=<pc> (arguments, RP, code addresses on the stack; called HUD_CALLLOG in the findings below, which is another switch in the merged runner), HUD_CAN_OBJECTS=2 (object control words), the end-of-run line 'interrupts taken', HUD_CAN_FILE=<schedule>, HUD_CAN_OBJECTS=1, HUD_DUMP=200:30.

## 8. Open items

1. The display: the processor now sends the scene / layer records and glyph lists (section 6, round 9). Missing: the format of the compressed pattern data in the graphics unit and of the scene records, i.e. the YGV641 programming manual, to render a picture.
2. Needle values versus CAN signals (speed 1A1, engine speed 0F3): calibrate against the drive values.
3. HS_SPI external memory and the glyph part: not modelled.
