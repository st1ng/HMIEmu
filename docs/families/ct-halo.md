# Family `ct-halo`: the "Halo" single-chip clusters (`KOMBI-CT_M_RD1`, `KOMBI-CT_B_RD1`, `IC_BASIS-CT`)

State: work paused (section 12 has what works, what does not and what comes next; earlier rounds in sections 9-11; summary from the second round follows): **both cores run their operating systems on QEMU** (board `minihalo`): the Cortex-M4 passes its double-rate flash
calibration, runs its AUTOSAR start-up and OS, reads and writes its NvM in a serial EEPROM, receives CAN (FlexCAN model, frames from a text file) and **starts the
Cortex-A5 itself** through the mode entry unit; the A5 boots INTEGRITY and its applications. With the right CAN frames (terminal status 12F with checksum, network management 510 with
partial-network bits) and slowed timers the M4 stays awake and **the inter-core link runs**. **No picture yet**: the A5's supervisor resets the chip every few seconds
and the A5 never starts its GPU (section 9). No display controller or GPU model, no `run` command. Set-up (`setup ct-halo`) unpacks the units and writes a blank EEPROM image.

## 1. What the unit is

Three part families share one chip and one code layout (every one has a Cortex-M4 "function side" unit pair and a Cortex-A5 "graphics side" unit, loaded to the same addresses):

| part (logistic name) | what | units (newest version in PSdZData 4.59.40) |
|---|---|---|
| `KOMBI-CT_M_RD1` ("Mid Redesign", 2018; variants `KOMBI-F24_LL_B`, `_B_U`, `_B_U_H` with HUD) | Continental, F2x / F3x LCI era | without HUD: boot loader `3c4b`, M4 `3c4c`, A5 `3c4d`, sound data `3c4e`, assets `3c4f`, `3c50`; with HUD: `3c51` (boot loader), `3c52`..`3c56`; version 004_066_000 |
| `KOMBI-CT_B_RD1` (UKL redesign cluster) | | boot loader `3c42`, M4 `3c43`, A5 `3c44`, `3c45` (0x20000000..0x2007FFFF), assets `3c46` (0x20080000..0x207FFFFF) and `3c47` (0x20800000..0x20FFFFFF); version 004_023_000 |
| `IC_BASIS-CT` ("I-Kombi Gen4 Basis", G-series) | | boot loader `410a`, M4 `410b`, A5 `410c`, `410d` (0x20000000..0x2003FFFF), `410e` (0x20040000..0x2073FFFF), `410f` (0x20740000..0x20FFFFFF); version 003_033_xxx |

Only `KOMBI-CT_M_RD1` without HUD has been run. The others have the same segments for the processor units; their asset units are split differently (above).
The HUD variant of `KOMBI-CT_M_RD1` (`3c52`..`3c56`) has the same segment addresses as the one without; nothing was compared byte for byte.

**The chip** is an NXP (Freescale) **MAC57D5xx-class** instrument-cluster microcontroller: the NXP fact sheet and the technical-forum slides list a Cortex-A5 at up to 320 MHz,
a Cortex-M4, a Cortex-M0+, a Vivante GC355 2D / OpenVG 1.1 core, the 2D animation engine, two display controllers (DCU), two QuadSPI flash interfaces, 2.3 MB of internal SRAM and
DDR2 / SDR DRAM interfaces; the "Halo_Mid" and "Halo_High" members are named in the family table. The firmware agrees: board names "Halo-Gen3.1 Mid", "Halo-Gen3.1 Mid HUD",
"Halo-Gen4 Basis" and others; a GC355 interrupt service; devices named DCU0, DCU1, OpenVG, ICC (an inter-core communication interrupt controller), FEC (Ethernet); linker
sections named after the QuadSPI window and the display controller registers. **The reference manual is not public** (NXP serves it only to registered users: the document for the
sister part SAC57D54H is behind a login) and was not available. Spec first was therefore not possible: every register below was found from the firmware's use of it, the blocks that
are the same IP as the Vybrid / Kinetis / MPC56xx parts (eDMA, interrupt controller, software watchdog, mode entry) were modelled to the public documents of those parts where
the layout is public knowledge, and the rest is marked unverified.

## 2. Files and unpacking

Each unit is unpacked by `swfl_unpack.py --parts` into `<work>/ct-halo/<unit>/<load address>.bin` (set-up step), and `flash.json` records which file belongs to which role.

| unit | segments (M4 addresses) | content |
|---|---|---|
| `3c4c` (M4 application) | 0x1880C000..0x1883FFFF (212 992 bytes) and 0x18FE0000..0x190BFFFF (917 504 bytes) | the first segment starts with a configuration block, not code; the **M4's vector table is in it at offset 0xFA00** (0x1881BA00; initial stack pointer in the SRAM at 0x3EF19800, reset vector 0x18FE0001 = the start of the second segment, which is Thumb-2 code) |
| `3c4b` (M4 boot loader) | the same two ranges | a different build (version 004_051_002) of the same area; not looked at |
| `3c4d` (A5) | 0x190C0000..0x1937FFFF; 2.2 MB used, the rest erased | INTEGRITY 11.4.4 (kernel and address spaces in one image); Thumb-2 and ARM code; the A5 enters at its first word, **seen by the A5 at 0x590C0000** |
| `3c4e` | 0x20000000..0x2007FFFF, 128 KB used | sound data for the M4 (the unit's own label says so); high entropy (compressed samples) |
| `3c4f`, `3c50` | 0x20080000..0x20FFFFFF, 0x21000000..0x21FFFFFF | not code: a table of 32-bit words (offsets) and texts in several languages (3c4f); a container with 16-bit-id file entries (3c50) |

## 3. Address map (found from the firmware; both cores use it)

- **Flash**: 0x18000000.. is the chip's **internal flash** (corrected in round 2 from the public start-up note AN5285: the UTEST area with the configuration records at
  0x18400300, the boot-header search in the 16 KB code-flash blocks from 0x18F9C000 and the 256 KB blocks from 0x19000000), 0x20000000.. is the **QuadSPI 0** window
  (serial NOR flash with the sound data and the assets). The M4's own memory-protection table names the regions: 0x18400000 (UTEST), 0x18800000..0x18807FFF and
  0x18808000..0x1880BFFF (two small data blocks), 0x1880C000.. (the unit's first segment), 0x18F9C000.. (code flash). **The A5 sees the flash 0x40000000 higher**
  (0x58000000.., 0x60000000..) and also at the M4's addresses once its page tables are on. Where nothing is programmed the windows read as all ones.
- **Factory block 0x18808000..0x1880BFFF** (not in PSdZ; written in production, assumed): the M4 reads a 32-byte serial-number field at +0x100 (copied to RAM and
  written to EEPROM address 0x1688), a hardware-variant half-word at +0xB0 (0x5555 and 0xFFFF select two built-in tables), pin and DRAM-controller set-ups at
  +0x1448.. and +0x13A0.. with a magic word 0xA5A55A5A at +0x1528 (without it the M4 uses built-in defaults). All-ones (erased) is accepted everywhere seen.
- **SRAM**: the M4 starts with its stack at 0x3E003FD4..0x3E004000 and uses 0x3E000000..0x3E005FFF, a standby-retention area 0x3E400000..0x3E401FFF and the large block from
  0x3EF00000; the A5 sees it at the same addresses and also, 0x40000000 higher, at 0x7E000000.. (the kernel's own data is at 0x7EF3xxxx). The M4 also writes a **progress code word at
  0x1E005534** (6, 9, 0xE, 0x2E ... as it passes its start-up stages), which makes a run observable from outside. DRAM at 0x80000000..: the A5's kernel copies data to 0x81800000..
  (size not known; 256 MB is given to the board).
- **Peripherals** 0x40000000..0x400FFFFF (page numbers as the firmware uses them; names are the likely blocks, unverified unless stated):
  - 0x40002000: the A5's private block as on an MPCore with a base of 0x40002000: snoop control unit (+0), interrupt controller CPU interface (+0x100) and distributor (+0x1000, i.e.
    0x40003000), global timer (+0x200), private timer and watchdog (+0x600). **Verified by the firmware's use**; modelled with QEMU's `a9mpcore_priv`.
  - 0x40058000: display controller 0 (DCU0); read and written by the A5's board start-up code (`0x30300009` written to the first register).
  - 0x40089000: software watchdog (SWT): control (+0), counter (+4), time-out (+8), service register (+0x10) written with the two key pairs A602 / B480 and C520 / D928.
    The kernel's tick code checks that bits 0 and 4 of the control word it wrote read back, and that the time-out reads back.
  - 0x40090000: eDMA control block (SERQ at +0x1B), TCD array from 0x40091000 (32 bytes each, the standard Freescale layout). The M4 uses it to **initialise the SRAM's ECC bits**: a
    software-started transfer with a fixed source (source offset 0) of 8 KB to 0x3E400000, later of 1 MB to 0x3EF00000. Modelled (`edma_start` in `minihalo.c`).
  - 0x40000000, 0x40080000: AIPS peripheral access control (written once at start-up, as in AN5285).
  - **0x40085000: MSCM** (inter-core interrupts, Vybrid layout): IRCPnIR at +0x800 + 4n (n = 0 the M4, 2 the A5; write one to clear), IRCPGIR at +0x820 (target list
    23..16, interrupt 1..0), interrupt routing IRSPRCn at +0x880 (bit 0 M4, bit 2 A5). The M4's handler for its interrupt 1 clears bit 1 of IRCP0IR; the A5 registers
    interrupt 32 (shared interrupt 0) for its "ICCDev0" driver and sends with IRCPGIR = 0x10001; the M4 sends with 0x40000. Neither was seen to send (section 9).
  - **0x400B2000 + n x 0x1000 (n = 0..5): DSPI** (Freescale DSPI: PUSHR +0x34, POPR +0x38, SR +0x2C). DSPI 5, select 0: the **serial EEPROM** (below).
  - **0x400BC000: FlexCAN** (Vybrid / Linux flexcan layout; 64 message buffers, individual masks, interrupt 58 of the M4 for all its sources). 45 receive buffers
    (identifiers 0C1, 163, 0DF, 1EE, 0DE, 0A5, 12F, 1A1, 329, 20B, 26B, 33B, 349, 2BB, 3AC, 21A, 36A, 2FC, 30C, 3BE, 3F9, 406, 200, 368, 3B0, 314, 201, 287, 2F0, 308,
    3A7, 432, 297, 2C4, 2C3, 3C0, 21F, 289, 42E, 37F, 3E6, network management 540 / 5A0 / 5E0 with masks, diagnosis 6F8), 18 transmit buffers.
  - **0x400BE000: SAR A/D converter** (MPC57xx SARADC layout: MCR +0 bit 0 power-down, MSR +4 status, NCMR0 +0xA4, results CDR +0x100.. with the valid bit 19). The
    start-up waits until channel 0 or 1 reads 0x378 or more.
  - **0x400C5000: wake-up unit (WKPU)**, not a reset status as assumed in round 1: WISR +0x14 (write one to clear), IRER +0x18, WRER +0x1C, edge enables +0x28 / +0x2C.
    Zero at power-on; the start-up copies it to 0x3E004444 and goes straight back to standby when only wake-up source 0 is set and no alarm is due.
  - 0x400DC000: SIUL2 (pins: MSCR from +0x240, output bytes GPDO from +0x1300, input bytes GPDI from +0x1500 with the byte order of a big-endian word, external
    interrupt flags +0x10 / enables +0x18 / edges +0x28 / +0x30); 0x400D40A0, 0x400D4120, 0x400D41A0: three PLLs (control +0 with bits 9..8, status +4 with the lock
    bit 2, divider +8, fraction +0xC; the multiplier in bits 7..0 of +8 is 1.25 MHz per step for the QuadSPI clock).
  - **0x40020000: QuadSPI controller 0** (the same IP as the Vybrid / Kinetis QuadSPI, whose public Linux driver `spi-fsl-qspi` documents the registers): command register +8
    (sequence number in bits 27..24), flash address +0x100, receive buffer +0x200.., status +0x15C (bit 0 busy), flags +0x160 (write one to clear), delay register +0x24, look-up table
    key +0x300 / lock +0x304 / table +0x310. The M4 sets it up itself: writes eleven command sequences from a table in its code, switches the flash to four-bit mode and calibrates
    double-rate reads. The commands in the table (06 write enable, 05 / 35 read status and configuration register, 01 write registers, 30 clear status, 0C / 6C / 0E / EE reads with
    four address bytes, 4A write of the volatile data-learning register, FF mode reset) are those of a Cypress / Spansion S25FL-S flash (an inference). Modelled for IP commands only
    (`qspi_ip` in `minihalo.c`): status register without a write in progress, configuration register 1 writable with a write enable first, device ID 01 02 19; reads through the windows
    are plain memory.
  - 0x400B8000, 0x4006C000, 0x40092000: read and written by the A5's start-up (clock / pin set-up; not identified).
  - **0x400D4000..0x400D4FFF**: clock generation (PLLs, selectors, dividers). 0x400D47E4 holds a clock-source selector in bits 27..24; the words from 0x400D47E8 (one per output) have
    bit 31 = enabled and bits 20..16 = divider - 1; PLL blocks are computed from a 0x18 / 0x28 / 0x30 register triple (feedback, divider and fraction fields). **The A5's start-up
    divides by the frequency it computes: if the M4 has not set the clock registers the A5 stops at its first fatal-error trap** (this is why the A5 may start only after the M4's set-up).
  - **0x400D8000: mode entry unit (MC_ME-like)**: status word +0 (bits 31..28 = current mode, bit 27 = a transition is running), mode control +4 (written twice with the key pair
    5AF0 / A50F in the low half; target mode in 31..28: 0 = reset, 3 = DRUN, 0xD = standby, 0xA = stop), per-core control words at 0x400D81C4.. and per-core start-address words at
    0x400D81E0.. (bit 0 = valid). The M4's power-mode function at 0x1901ECB0 follows the usual sequence (request, wait for the status, `wfi` for standby and stop).
  - 0x400DC000, 0x400DD000 (clock gating / module enable, polled for "ready" bits), 0x400F4000 (read by the M4's start-up).

## 4. The M4's start-up (what the model shows)

Start-up is from the vector table above (progress word 0x1E005534: 6, 9, 0xE, then 0xB, 0x11, 0x13 inside the start-up at 0x18FE1ACA and 0x18FE03FC; 0x2E would mean
that the C start at 0x18FE27F4 returned, it never does: the OS runs from progress 0x13 on).

1. The wake-up status (WKPU WISR) is zero at power-on: full start. ECC fill of the RAMs by eDMA, clocks, then the **QuadSPI double-rate calibration** (0x18FE0FFC ->
   0x18FE11B2), now passed:
   - it writes a data-learning pattern byte to the flash (command 0x4A, a volatile register of the S25FL-S type) and switches the AHB read sequence (BFGENCR, register
     0x20 bits 15..12) to sequence 15, a quad double-rate read; each read of 0x20000000 or 0x20002000 must then return the pattern with every bit spread over one nibble
     (bit 0 -> bits 27..24, then 31..28, 23..20, 19..16, 11..8, 15..12, 3..0, 7..4; check at 0x18FE10BC);
   - for five clock settings (PLL multiplier 0x24, 0x28, 0x2C, 0x30, 0x34 in 0x400D4128 = 45..65 MHz) and seven sample phases (MCR bits 31..29 = 0, 3, 2, 5, 4, 7, 6 in that
     order; phase i is i quarter clocks at 55 MHz in its arithmetic) it sweeps the fine delay (register 0x24, taps 0..63 in bits 5..0 and 21..16) and records the first and
     last working tap per phase;
   - from how the window edges move with the clock period it computes the delay of one tap (accepted 35..110 ps; 72 if none), picks the middle of the window at
     55 MHz with 1.5 ns margin on both sides (window at least 3 ns), stores phase and tap at 0x1E004818 / 0x1E004814 and returns 0; then it checks that
     0x20000000 holds the sound data's first word with the normal sequence. Seven failures in a row request a software reset.
   The board answers with a **data eye**: the pattern is read when phase x period / 4 + tap x 70 ps lies in 2000..9000 ps, else its inverse (HALO_CAL_EYE, HALO_CAL_PS);
   with it the routine picks phase 1, tap 13. This is a model the algorithm accepts, not a measurement.
2. PLL lock (three PLLs, control bits 9..8 and lock bit), the A/D converter (channel 0 or 1 at least 0x378: the board gives every channel 0x9C0), then the OS.
3. **NvM in a serial EEPROM**: an AUTOSAR Eep driver (error module id 0x5A) on DSPI 5 with commands 06 / 04 / 05 / 01 / 03 / 02, 64-byte pages, two address bytes
   (reads up to 0x3D5C seen: 32 KB assumed). The NvM block table (14-byte records from 0x18810184: block id, a ROM-default index, length, device 1 / 3 / 5) and the
   diagnostic DID table (16-byte records from 0x1880FA00) are in the unit's first segment; the coding DIDs are 0x3000..0x300C, 0x3110..0x3113 and 0x37FE (record
   lengths 8, 0x50, 0x80, 0x24, 0x2C, 0x79, 7, 0x24, 0x10, 0x20, 7, 0x60, 0x3C, 0x86, 5, 8, 0x84), mapped to NvM block numbers 0..0x10 by the table at 0x18810B78.
   **With a blank (all-ones) EEPROM the M4 writes its default blocks** (thousands of page writes in the first run): this is the default coding of a new unit, and it is
   what `setup` provides (`eeprom.bin`, kept across set-ups; the board writes it back at the end of a run). The CAFD files are encrypted (FINDINGS); no coded data set
   was tried.
4. CAN starts (FlexCAN at 0x400BC000) with the receive buffers listed in section 3. Received frames are processed in the interrupt (58). No frame is ever transmitted:
   the network-management and application messages need a communication request that never comes (section 9).
5. **The A5 is started by the M4** (trusted function 2 of its OS, 0x18FF3302): core control 0x400D81C4 = 8 (run in mode 3), start address 0x400D81E4 = 0x190C0001,
   then a mode change to 3; the core status 0x400D81C0 bit 1 tells it the A5 runs. The M0+ (IOP) would be started the same way (0x400D81CA, 0x400D81E8 = 0x3E400001,
   its vector table is at 0x1881BC00); it is not modelled and was not seen to be started.
6. The M4's own reset requests (mode 0) come from its **power state machine** (0x190291xx, states in 0x1E00047C): in state 0x84 it counts ticks (event 0x7D5) and
   requests a reset after 10 when no request has come from the A5 (flags 0x1E00024C / 0x1E00024D, set by a remote call of the A5 through 0x1907D83C). After that
   reset the wake-up status is still zero and the start repeats (and starts the A5 again).

## 5. The A5's start-up (what the model shows)

- Start: at 0x590C0000 (the M4 writes 0x190C0000; the board starts the A5 at the same flash 0x40000000 higher), ARM state, supervisor mode, MMU off. The board support
  code checks the main ID register (primary part number 0xC05 = A5; r0p0 refused, the board presents r0p1), sets up the interrupt controller, clocks, global timer,
  watchdog, display controller (0x40058000), then starts the INTEGRITY kernel at 0x590E2000. Tasks run in their own address spaces (virtual 0x0001xxxx, 0x01xxxxxx,
  0x03xxxxxx; 0x03000000 is flash 0x19130000).
- A software self-test library runs early in a supervisor task (0x59100xxx): undefined instructions (including divides with SCTLR.DZ: the A5 has no divider), data
  and prefetch aborts at fixed test addresses, interrupt-controller tests; it XORs a signature (results at 0x7EF35EB0 / 0x7EF35EB8). It passes or at least does not
  stop the start.
- **Reset requests of the A5** go through a user-mode error reporter (0x591845xx: error records of 0x14 bytes at virtual 0x032EE19C, reaction table at virtual 0x0312C4B4)
  and a BSP ioctl (code 1, reason | 0x10000). Seen: error 0x1CA from the supervisor component "CRHDL" (its alive check, strings `CRHDL_CheckAlive`, `Task watchdog was
  not refreshed in time`) followed by error 0x1C9 -> reset. The first round's "shutdown with code 1 arg 7" is the same supervisor in a slower run.
- A5 restart after a chip reset in the model: the kernel then takes data aborts in its own exception entry (stack 0x7EF369A0 unusable) and loops; the real chip's
  behaviour after a functional reset (what is cleared) is not known.
- No console text of the kernel (none in RAM either).

## 6. QEMU board `minihalo` (`boards/qemu/minihalo.c`)

One machine with `-smp 2 -accel tcg,thread=single`: the A5 (A9 model with ID 0x410FC051, private block at 0x40002000, 192 interrupt lines; inter-core interrupts on
shared interrupts 0..3) and, with `HALO_M4=<table address>`, the M4 (`armv7m`, Cortex-M4, 240 interrupt lines, 160 MHz). All peripherals share one register file (kept
as written) with these models on top: eDMA software transfers; QuadSPI IP commands and the double-rate calibration answer (section 4); PLL status; SAR A/D converter;
DSPI with the serial EEPROM; FlexCAN; MSCM inter-core interrupts; WKPU status; the mode entry unit's key sequence (mode 0 resets the machine; with `HALO_A5=4` a mode
change starts the A5 when its core control and start address say so; mode 0xD with `HALO_WAKE` or `HALO_A5=2` as in round 1).

Environment (developer): `HALO_FLASH`, `HALO_RAM`, `HALO_ALIAS`, `HALO_M4`, `HALO_A5` (0 never, 1 at reset, 2 at the M4's standby request, **4 started by the M4**),
`HALO_ENTRY`, `HALO_WAKE`, `HALO_HOLD`, `HALO_POLL` / `HALO_INVERT`, `HALO_CAL=0` / `HALO_CAL_EYE` / `HALO_CAL_PS`, `HALO_ADC` / `HALO_ADC_ALL`, `HALO_EEPROM`
(file, written back at exit) / `HALO_EE_SIZE` / `HALO_EE_BUS` / `HALO_EE_PCS`, `HALO_CAN=<prefix>` (`<prefix>.in` lines `<hex id> <hex data>`, read as they are
appended, e.g. by `hmiemu/ports/can_feed.py`; `<prefix>.out` the transmitted frames), `HALO_CAN_IRQ=58`, `HALO_LOG` (1 all, 2 first access, 3 also DSPI and CAN
frames; erased-flash reads are logged per 64-byte line), `HALO_LOGRANGE=<lo>-<hi>` (every access there), `HALO_DUMPVA=<va>:<len>` (memory of the requester at a reset
request; a reset request always logs the requester's registers and the code addresses on its stack).

Run (developer, ~30..60 s): `setup ct-halo`, then `hmiemu/families/ct_halo/run_qemu.sh <seconds>` with `HALO_A5=4 HALO_CAN=<prefix> HALO_CAN_IRQ=58
HALO_EEPROM=$HMIEMU_WORK/ct-halo/eeprom.bin` and a feeder, for example `python3 hmiemu/ports/can_feed.py <prefix>.in 60 510:0000000000000010@100
12f:00808ADDF1013006@100/44 1a1:00C0800C91@20/a9` (the MINI drive frames; whether they are right for this unit is not known).

## 7. Inputs

CAN: FlexCAN as above; the feeder frames are received and processed. The frames change the M4's state flags (section 9) but did not lead to a communication request.
Supply: the A/D converter value. MOST / Ethernet: the A5 has a FEC (Ethernet) driver and SOME/IP stubs (`IC_BASIS-CT`, see [other.md](other.md) section 4).

## 8. Open

1. **Inter-core link** (section 9): what makes the M4 start it, or the A5 send first.
2. The GPU (GC355, never touched so far; base address not found) and the display controllers (DCU0 at 0x40058000; the A5 only writes its enable bits before the
   kernel starts).
3. Coding with a coded data set (the CAFD files are encrypted); the HUD variant, `KOMBI-CT_B_RD1`, `IC_BASIS-CT` (unit sets only, not run).
4. The M0+ I/O processor (started by the M4 with core control 0x400D81CA; not modelled).

## 9. Where the start stops (round 2)

**The inter-core link starts** with these three conditions together (end of round 2):

1. **CAN**: terminal status 12F with terminal 15 (`00808ADDF1013006`, byte 2 low nibble 0xA) **with a valid checksum and alive counter** (BMW CRC-8, data id 0x44:
   `can_feed.py ... 12f:00808ADDF1013006@100/44`), the body controller's network-management frame **`510:5010ffffffffffff`** (control byte 0x50 = partial network +
   active wake-up, node 0x10, all partial-network bits, as found on the G30) and speed 1A1. The MINI frame `510:0000000000000010` does not do it. 12F alone sets the
   display/power state 0x1E004862 to 1; 510 adds bit 6 of byte 2 of the state-flag array 0x3EF016D4 (both needed by the rule at 0x18FF973E that starts the M4's side
   of the link: OS trusted function 0x259 -> 0x19079E96, shared buffer 0x3E006000 with status byte 2 at +0x1000, state 8 at 0x3EF17454).
2. **Timing**: both cores' timers at a quarter of the real rate (`HALO_M4_HZ=40000000`, `MINIDIG_GTIMER_HZ=40000000`, the defaults of `run_qemu.sh`). At the real
   rates the emulated A5 (one host thread shared with the M4) is too slow: the M4's power state machine (state 0x84, 10 ticks without a request of the A5) and the A5's
   own supervisor give up first. `-icount` was tried and left the M4 in its calibration after a reset (not followed up).
3. **Board fix**: a reset clears the mode entry unit's core-control and start-address words; before, the M4's first mode change after a reset started the A5 with the
   old words before clocks and DRAM were up (the A5 then looped in its abort vector).

Then the M4 stays awake (no more resets of its own after the first start), both cores send inter-core interrupts (M4: interrupt 0 to the A5, A5: interrupt 1 to the
M4) and the A5 runs its applications. **Still no picture**: the A5 resets the chip every few seconds, with reasons 0x1C9 (after error 0x1CA of "CRHDL"), 0x1CD and
0x100 in its error records, and once a safety component asserts (`SAF_diagctrl.c` line 934 -> power off with code 7). The A5 never touches the GPU; of the display
controller only the enable bits are written. No CAN frame is transmitted by the M4 (its network management does not start). Next: read the A5's error records for
0x1CD / 0x100 (they are filled with the reporting component's tag, as "CRHD" for 0x1CA), find which task's alive report is missing (probably a task that waits for
a device the board does not model: the GPU, the M0+ I/O processor, the second display controller), and model it.

## 10. Round 3 (devices of the A5's display path)

- **Device bases from the A5's memory-region table** (names `.mr_rwvu_*regs`, virtual 0x80000000 = physical 0x40000000): DCU0 0x40028000 (interrupt 74),
  DCU1 0x40038000 (75), **GC355 OpenVG 0x4004C000** (interrupt 79), TCON0 0x40050000, TCON1 0x40054000, MLB 0x4006C000; the A5's eDMA 0x40092000 (done interrupt
  64, error 65); inter-core (ICCDev0) interrupt 32; QuadSPI 1 0x40064000 (interrupts 107..109).
- Board: GC355 stand-in (identity 355 / 1215 as on the G30, idle, interrupt acknowledge, command processor with events, trace `HALO_GPUTRACE`); DCU frame model
  (Vybrid layout: status +2C write-one-to-clear, mask +30; vertical sync and bit 12 "layer transfer finished", which the HMI polls; frames at 60 Hz of the A5's
  time); scan-out of the enabled layers to PPM (`HALO_DCU_PPM`, developer); second eDMA with its done interrupt; modelled devices are exempt from the poll
  inversion (it had inverted the DCU status and made the A5 panic on an "error" bit); the private timer's tick scaled (`MINIDIG_PTIMER_NS`, patch in build.sh):
  the A5 kernel ticks on it, so slowing only the global timer had not slowed its software timeouts. `run_qemu.sh` now runs both cores' timers at 1/16
  (`MINIDIG_GTIMER_HZ=10000000 HALO_M4_HZ=10000000 MINIDIG_PTIMER_NS=160`); feed CAN 16 times slower too (12F / 510 every 1.6 s, 1A1 every 320 ms).
- **A5 error records** (virtual 0x032EE19C, records of 0x14 bytes {error, component, value, extra, flags}): 0x1CD = the A5 supervisor's watch entity 1
  `WDOG_nENTLIST_HMIW_Task_Start` (table at virtual 0x031A0658, 0x3C bytes per entity, counter 10) - the HMI task did not report its start in time; its first
  inter-core message comes just before. 0x1CA / 0x1C9: "CRHD" alive check. Reset 0x100 and power-off 7 come from remote calls to the A5's power proxy
  (stubs at 0x591075B4 / 0x59107594); one power-off is the assertion `SAF_diagctrl.c` line 934 (a kernel call of the safety diagnosis failing).
- What the A5 now does in the good cycles: programs DCU0 (display timing, mode enabled 0x6A604001, one 56 x 34 layer of 8-bit colour-table pixels at
  0x3F0F1C00 at x 388), identifies the GC355 through galcore; **the layer stays empty (all zero) and no GPU command stream is started**; the A5 resets with 0x1CD
  or switches itself off after a few seconds of its time. Picture file of the empty layer: `<work>/pic*/dcu0.ppm` (black).

## 11. Round 4 (repeatable runs, what kills the A5)

- **Repeatable runs**: `run_qemu.sh` now runs QEMU with instruction counting (`-icount shift=1,sleep=off`: 2 ns of virtual time per instruction of either
  core, `HALO_ICOUNT` overrides, `none` = free-running) and, without a feeder, the board sends the CAN frames itself on the virtual clock
  (`HALO_CAN_CYCLE="<id>:<data>@<ms>[/<data id>|/a] ..."`, same checksum / alive counter rules as `can_feed.py`). Two runs then give the same log for the
  first ~130 000 lines and the same reset sequence (a few stack words still differ). Multi-threaded TCG (`HALO_TCG_THREAD=multi`) gave different
  behaviour from run to run and was not kept.
- **Timer rates**: at the real rates (global timer 160 MHz, M4 160 MHz) with instruction counting the A5 switches itself off 60..120 ms after its start:
  `SAF_diagctrl.c` line 934 asserts because its kernel call RunTask (INTEGRITY call 0x36) on the diagnosis task "Core test #18" returns
  `TaskIsNotStopped` - the previous run of the core test has not finished when the next is due. At 1/4 and 1/16 of the real rates this does not happen.
  QEMU's private timer counts at 100 MHz (`MINIDIG_PTIMER_NS=10`) while the global timer is set to 160 MHz; the two clocks of the real chip come from
  the same peripheral clock. Making them equal (1/16: `MINIDIG_PTIMER_NS=100`) changed nothing visible. Not resolved.
- **INTEGRITY error names**: the A5 image contains the kernel's error-name strings in enum order (from `Success` = 0): 0x7C TaskCanNoLongerBeRun,
  0x7D TaskIsNotStopped, 0x8E MustNotBeNULL, 0x97 IllegalRegisterNumber, 0xD1 OperationAlreadyPerformed, 0xD4 TimeOperationUnderflow.
- **Which errors reset the A5**: the error reporter (component, error, value, extra) looks up a 16-byte reaction record per error number at virtual
  0x0312C4B4 (+ 16 x error); a first word of 0 means "fatal" (reset through the BSP). Fatal among those seen: 0xF5 (component 0x21: a kernel call
  with a time argument on the component's object returns TimeOperationUnderflow / OperationAlreadyPerformed), 0x1CD (watch entity
  `HMIW_Task_Start`), 0x1C9. With 0xF5 made non-fatal (developer patch, below) the first A5 cycle lasts ~6 s of virtual time and ends with 0x1CD.
- **DCU "read registers"**: the A5's DCU driver writes UPDATE_MODE (+0xCC) with bit 30 (READREG as in Linux `fsl-dcu`) and polls it with a loop
  counter; with the slowed timers the counter ran out (12 million reads) before the next modelled frame, and the driver fell back to manual update
  mode. The board now completes the transfer 100 us after the request (bit 30 clears, status bits 10 and 12 set). The DCU interrupt (74) is used on
  demand: the kernel's handler masks every source and passes the event to the user-space driver, which unmasks again only when it waits.
- **M4 MemManage**: an instruction access violation at address 0x24 (stacked PC 0x24, return address in the M4's error-record function 0x1901422A,
  inside an OS "resume all interrupts" call that found its nesting counter at 0 - OS error 0x2C01). QEMU already ignores MPU regions with size field 0
  (the "Rsize 0" messages come from regions 6 / 7 being reprogrammed) and the "misaligned base" messages are the short moment between the base and the
  size writes of region 5; neither is the cause. Not resolved; the M4 keeps running (its resets are the power state machine's, pc 0x1901ED10).
- Board developer options added: `HALO_NORESET` (1 = only log the A5's reset requests, 2 = also the M4's), `HALO_PATCH="<addr>:<hex bytes> ..."`
  (changes the loaded flash images, experiments only; e.g. `5925D404:01000000` makes error 0xF5 non-fatal), reset / A5 start / inter-core log lines
  carry the virtual time, a reset request also logs the A5's user-mode stack.
- **Why the HMI never starts (1/16, 0xF5 non-fatal)**: the HMIW component (registered under the name "HMIW_Task", object vtable at virtual 0x031258C0)
  subscribes to internal messages 0x74, 0x8C, 0x98 and 0xB8 (handler 0x59160BBC); its state machine starts the HMIW task (main loop 0x59141EF2, which
  reports watch entity 1 at once and entity 2 every cycle) only in a later state reached through those messages. In the runs no message ever reaches
  the handler and only the first state's entry (0x5916094C) runs, so entity 1 is never reported -> 0x1CD. Supervision of entity 2 is armed by
  0x59141DB8 (time-out 10). The messages are probably delivered by the "BIF" (bus interface) components from the M4's data; the M4 -> A5 half of the
  shared buffer (0x3E007000..) holds records of signal numbers 0x5F..0xF0 at the end of a run, the A5 -> M4 half (0x3E006000..) the A5's error records.
  Who sends 0x98 is not found yet (the number is also an error id of component 0x1C, which hides it in searches).
- The M4's NVIC already has 4 priority bits (`num-prio-bits` 4); SVC priority / BASEPRI behaviour at the "resume with nesting 0" fault not checked.
- Developer: `HALO_PCSAMPLE=<us>` logs the A5's pc (and physical pc, mode) and the M4's pc every <us> of virtual time; `run_qemu.sh` takes
  `HALO_MONITOR="<monitor command>;..."` (run at the end, e.g. `xp /4096wx 0x3e006000`) and `HALO_MONLINES`.
- **The A5 application's message system is idle** (1/16, 0xF5 non-fatal; gdb breakpoints on the post functions 0x591643AC / 0x591645E8 /
  0x59164496 of the component framework, virtual 0x03xxxxxx = flash 0x19130000 + offset): the only posts are one subscription request (message 0xB7
  to the broker queue) from "MAIN_StartupThread" (0x59167CF6, started once by main 0x59167AD4) for messages 0xBA and 0xBD, and one 0x9B. Components
  then wait: MAIN_StartupThread for 0xBA / 0xBD, HMIW for 0x74 / 0x8C / 0x98 / 0xB8. Component main loop: 0x59184E16 (receive 0x59164130 on the
  queue at +0x6C, then the handler through the vtable). These start messages most likely come from the M4 (system / power state through the
  inter-core link and the A5's "BIF" components); not traced yet. Note for gdb users: continuing from a software breakpoint with a single step can
  re-enter it through an interrupt, so repeated identical stops are not repeated calls.
- **Start-up manager** (component 0x1E, message handler 0x59168030, states in its first word): message 0x0D starts it (state 1 -> 3, a 2000 ms
  timer with event 7), then it waits in state 4 for **message 0xB8 with first data byte 7** (-> posts 0xBA, the message MAIN_StartupThread waits
  for) and for message 0xBB from two sources (byte 0 = source 0/1, value checked against the table at virtual 0x03127484) -> posts 0xBD, state 6;
  0xBC -> state 7/8 and message 0x21. HMIW also subscribes 0xB8. No direct post of 0xB8 / 0xBB with an immediate id was found, so they are
  probably mapped from inter-core (M4) messages by the bus interface: the M4 must report a power / system state 7. Next: find the BIF mapping of
  M4 link messages to internal ids and what the M4 needs to send that state.

## 12. State at the pause

**Works**:
- M4: QuadSPI calibration, AUTOSAR start-up, NvM in the serial EEPROM, FlexCAN, starts the A5, inter-core link (with CAN 12F with checksum and NM 510).
- A5: INTEGRITY and its applications start; repeatable runs (instruction counting, board CAN on the virtual clock; section 11).
- **Correction of section 11**: the A5's user code runs at virtual 0x03xxxxxx (= the A5 address minus 0x56130000). The breakpoints of round 4 on
  0x5916xxxx never hit, so "no start message arrives" was wrong. With only error 0xF5 made non-fatal (`HALO_PATCH=5925D404:01000000`, experiment),
  messages 0xB8 (a timer-expiry message, data = timer id), 0xBB, 0xBC and 0x8C arrive by themselves at about 2.24 s of virtual time, the start-up
  completes and **the HMIW task's main loop (0x59141EF2) runs every 266 ms** (a 60 Hz cycle at 1/16 timer rate). No injection is needed.
- DCU0 gets two layers (56x34 at 0x3F0F1000, white in the scan-out; 324x64 at 0x3F0F2800, black); DCU "read registers" request completed by the board.
- GC355 stand-in at 0x4004C000: identity, idle, interrupt 79, command processor with events, stream trace.

**Does not work / not done**:
- **No picture**: the GC355 never gets a command stream from galcore, even with the HMIW task running. Last lead of the stopped agent (unverified):
  a table of 12-byte records for message 0x3E at virtual 0x0311FD54.
- The A5 still resets at about 8.2 s with error 0x1CD, watch entity 2 (the HMIW task's cycle supervision, armed by 0x59141DB8, time-out 10).
- Error 0xF5 (a timed kernel call returns TimeOperationUnderflow / OperationAlreadyPerformed) is only patched away; probably a result of the slowed
  timers. At real timer rates the core test #18 of `SAF_diagctrl` overruns its period (instruction counting cannot run faster than 1 ns per instruction).
- M4 MemManage fault (instruction fetch at 0x24 in "resume all interrupts" with nesting 0, OS error 0x2C01) not resolved.
- Not started: `KOMBI-CT_B_RD1`, `IC_BASIS-CT`, the HUD variant, the M0+ core. No `run` command (developer script `run_qemu.sh` only).
- Committed as is at the pause, **not verified by a finished run**: developer options `HALO_VG_FEATURES` (GC355 feature word, bit 26 = VG pipe),
  a debugger read of 0x400FFFF8 returning the virtual time in microseconds, `HALO_NORESET=3` (A5 resets and, after the A5 start, the M4's only logged).

**Reproduce**: with the set-up in `$HMIEMU_WORK/ct-halo`: `hmiemu/families/ct_halo/run_qemu.sh 60` (repeatable by default); the furthest run adds
`HALO_PATCH=5925D404:01000000` and `HALO_DCU_PPM=<prefix>` (layer scan-out).

**Next**: (1) find what galcore / the HMI wait for before the first GC355 stream (the 0x3E record table, galcore's open / commit path, the feature
word); (2) why the HMIW cycle misses its supervision at 1/16; (3) model the GC355 command stream and render (offline first); (4) replace the 0xF5 patch
with correct timing; (5) the BIF path from M4 link messages to the A5's internal messages, and CAN frames beyond 12F / 510.
