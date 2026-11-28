# Family `bmw-i8`: BMW i8 full digital cluster (KOMBI-FPK_BO02, Fujitsu "Emerald" graphics SoC)

Status (work paused): **both processors run and talk: the graphics unit's INTEGRITY kernel and HMI application on our QEMU board `emerald`, the real function processor (unit 2375) on `minikss`, joined by the real link; the function processor is coded and sends the HMI coding; the HMI opens both displays, programs the display controller, sends its graphics core ("Arges") a command stream every frame and flips the head-up display's three buffers. No picture yet: the graphics core is a stub (its commands are only logged), so the buffers hold nothing drawn.** Support level in the registry: `none`. Section 8 says what works, what does not, and what comes next.
processor (unit 2375) is not run yet. This document records what is known; section 8 says exactly where the work stopped and what comes next.

Terms: **Emerald** is Fujitsu's automotive graphics SoC family (MB86R11 "Emerald-L", MB86R12 "Emerald-P"): an ARM Cortex-A9 with a Fujitsu graphics core. **INTEGRITY** is the Green Hills
real-time operating system. **Candera** is the HMI framework of the application (it appears here with an "Emerald" back end). **KSS** is the name the lab uses for the Cortex-R function processor of the G-series clusters.
A **region table** is a list of {start, end, name} records in the kernel's configuration. **CBAR** is the Cortex-A9 register that holds the base address of the processor's private peripherals.

## 1. The unit

| item | value |
|---|---|
| logistic name, variant | `KOMBI-FPK_BO02`, variant `KOMBI-FPK_BO02-KOMBI-IK_FPK` |
| cars | BMW i8 only (I12 coupe, I15 roadster), by the KIS data; the application's own build path names "BMW_I12_GSS" (the graphics sub system of the I12) |
| unit 2375 (`swfl_00002375`, 002_018_200) | 1.8 MB at 0x01000000: ARM code whose first 16 bytes equal those of the G30 function processor (KSS, QEMU board `minikss`). **Not run yet; the kinship is by the start only** |
| unit 2376 (002_018_200) | 16 MB at 0xE01A0000..0xE119FFFF: the INTEGRITY kernel (ARM, ARM state) and the HMI application, one address space |
| unit 2377 (002_018_130) | 48 MB at 0xE11A0000..0xE41A0000: assets (the unit is the "other half" of the NOR flash; format not examined) |
| related | `KOMBI-JCI01`'s graphics unit 0766 starts with the same bytes as unit 2376 (same kernel family); the QEMU board is written to be shared |

Units are unpacked with `swfl_unpack.py` (flat image from the lowest to the highest target address; 2376 and 2377 are single segments).

## 2. The graphics SoC

Identified from the kernel's own start-up banner (kept in its debug buffer, see section 5): **Emerald-P-EVB, revision "P-ES3"**; the kernel's table also knows Emerald-L-EVB revisions ES1..ES4 and Emerald-P revisions ES1..ES3. The firmware has APIX
register regions (one receiver, three transmitters), which is the Emerald-P's feature (APIX2 ports; the Emerald-L has none).

Public information found (no register-level manual of either chip is public any more; Fujitsu's document links redirect to the company's home page):
- Emerald-L (MB86R11): Cortex-A9 at 400 MHz, a Fujitsu proprietary graphics core with OpenGL ES 2.0, three display controllers, four video capture inputs, DDR2/3 up to 1 GB, 544-ball package.
- Emerald-P (MB86R12): Cortex-A9 at 533 MHz, 266 MHz graphics core, four APIX2 ports (three out, one in).
- One Fujitsu paper is said to name an Imagination "SGX543-MP1" for the Emerald series; the other sources call the core proprietary. **Which one it is: unverified.** It decides the work needed for a picture (section 8).

How the firmware draws: Candera's back end for the SoC is built on EGL / OpenGL ES (class names `EmeraldWindowSurface...`, `EmeraldGdu2D3D...`, `Emerald2DContextProvider`) with two display unit kinds ("simplified" layer and colour layer),
properties `EmeraldLayerOrder`, `EmeraldLayerBlendMode`, `EmeraldMainDisplay`, `EmeraldSimplifiedDisplay`. Three display frame-sync interrupt handlers exist ("Display0/1/2 FSYNC"). Nothing about the display controller's registers is known yet.

## 3. Memory map (from the firmware's own tables)

The kernel's configuration holds region tables in its read-only data (file offsets 0x136DB0..0x137600 and 0x13D760..0x13D900 of the unpacked unit 2376; each record: start, end, flags, name pointer). The virtual addresses the firmware uses
for devices are equal to the physical ones, except for the flash.

| range | what | basis |
|---|---|---|
| 0x01000000.. | function processor image (unit 2375) | the unit's own load address; not part of this SoC's map |
| 0x04D00000 | DMA controller (channels 16 bytes apart from 0x04D00010; the kernel sets bit 31 of the first word) | access pattern |
| 0x28000000..0x3AFFFFFF, 0x3B000000..0x3FFFFFFF | peripheral space of the kernel's region table | table |
| 0x28000000..0x2800FFFF | "MemoryRegion_G" | table |
| 0x38200000..0x3822FFFF, 0x38A00000..0x38FFFFFF | application memory regions F, A | table |
| 0x3A000000, 0x3A010000, 0x3A020000, 0x3A030000 | APIX receiver 0 and transmitters 0..2 (64 KB each) | table |
| 0x3AF00000..0x3AF1FFFF | region B | table |
| 0x3B000000 | an ARM SP804 dual timer (ARM DDI 0271): the kernel's clock is its second timer (0x3B000020 load, 0x24 value, 0x28 control; load 0xFFFFFFFF, control 0x82 = enabled, 32 bit, free running) | access pattern; **modelled** |
| 0x3B300000 | GPIO: pairs of registers 0x40 apart (a latched copy), read-modify-written by the kernel's pin set-up; the application reads 8 coding pins (pin numbers 46..53, bit 7 = pin 53) and prints them as "Hardware Identification (Kodierung)" - only a diagnostic print; the pins read 0 | access pattern, application code; not modelled |
| 0x3B400000, 0x3B410000 (channels 0..3 and 4..8; interrupt ids 216..219 are probably theirs) | an interrupt-channel block: +0 a bit per channel set by the enable function, +4 a bit cleared by the disable function, +8 mode bits | kernel code at 0x8004BD00; not modelled |
| 0x3B500000 | clock controller: word 0 and bytes at +0x100, +0x140, +0x190, +0x1B0 (dividers) are read to compute the bus clocks | code; reads give 0 ("0 MHz" in the banner) |
| 0x3C200000, 0x3C210000, 0x3C220000 | PWM 0..2 (4 KB each) | table |
| 0x3D100000 | chip registers: word 0 = chip identity, word 0x600 = a clock/strap word (bit 0 selects which clock register is read, bits 8..13 a multiplier) | code |
| 0x3D100000..0x3D24FFFF | "MemoryRegion_E" (the application maps this whole range) | table |
| 0x3D200000..0x3D240000 (5 blocks, interrupts 176..180) | blocks with a status word at +0x1C and registers at +8, +0x14 | access pattern; not modelled |
| 0x3E000000..0x3E050000 (6 blocks, interrupts 168..173) | serial ports: 0x3E020000 is a 16550-compatible UART with registers 4 bytes apart | access pattern + driver table; **modelled** (one) |
| 0x3E100000, 0x3E110000 | Bosch C_CAN controllers ("DevCAN0" / "DevCAN1"; interrupt ids 84, 85). Registers of the manual's 16-bit map 4 bytes apart (control +0, status +4, bit timing +0C, interrupt +10, bit-rate prescaler extension +18, message interface 1 at +20, interface 2 at +80, transmit requests +100, new data +120, interrupts pending +140, message valid +160); 32 objects | kernel driver code; **modelled** (frames through `EMERALD_CAN=<prefix>`: `<prefix>.<n>.in` / `.out`, as `MINIKSS_CAN`) |
| 0x3F000000..0x3F050000 (6 blocks, interrupts 144, 147, 152, 155, 160, 163) | byte-register serial blocks (baud reload as a 24-bit value at +0x28..+0x2A) | code; not modelled |
| 0x80000000..0x8FFFFFFF | RAM; the kernel image is linked at 0x80000000 and uses 256 MB (banner "RAM 256 MB"); video RAM 0x85A00000.. ("VRAM_Memory"); "RESOURCE_RAM" 0x85000000..0x859FFFFF | table |
| 0xD0800000..0xD086FFFF | the graphics / display block ("GDC"): the kernel's table lists four unit bases 0xD0830000, 0xD0840000, 0xD0850000, 0xD0860000; the kernel writes a constant to 0xD0810010 on every tick | table, code; not modelled |
| 0xD1000000..0xD11FFFFF | region D (not identified) | table |
| 0xE0000000.. | NOR flash, **physical**. The kernel maps it at virtual 0x20000000 (section entries of its page table), where its region table has the flash chip (0x20000000..0x27FFFFFF, 128 MB) | table, page table |
| 0xFFFFA000..0xFFFFBFFF | Cortex-A9 private peripherals: CBAR = 0xFFFFA000 (SCU at +0, CPU interface +0x100, global timer +0x200, private timer +0x600, interrupt distributor +0x1000) | kernel's accesses; **modelled** |

Chip identity: the kernel reads word 0 of 0x3D100000 and compares it with ranges; the values 0x865212F1..0x865212F3 select the three Emerald-P revisions (the board returns the last one, "P-ES3"), 0x20100000 selects another chip. Interrupt ids (GIC ids; the board's line = id - 32). Serial / CAN / timer ids from the driver table at file offset 0x12CF40. The graphics driver (installed by the kernel's GDC module, code at 0x800E2AA0) names its handlers: "Arges INTCMD" 80, "Arges INTERR" 81, "CmdSeq FIFOEMPTY" 73, "CmdSeq 1 FIFOEMPTY" 249, "Display0 / 1 / 2 FSYNC" 33 / 37 / 41, "Capture0..3 VSYNC" 44..47. **"Arges" is the name of the graphics core** (a command-sequencer design: two command sequencers with FIFO-empty interrupts and a command / error interrupt pair); nothing public was found under that name.

## 4. Kernel image layout (unit 2376)

- File offset 0 is the exception vector table of the kernel, linked at **virtual 0x80000000**; the kernel's code follows (text 0x80000270..0x8012AFAC) with its read-only data (to 0x80135CB0), data 0x80135CB0..0x8013E49C and a zeroed area (bss) from 0x8013F000.
  Virtual address = 0x80000000 + file offset up to the end of the data; the flash holds the kernel at 0xE01A0000 + offset. The reset vector (word 0) leads to code that compares the link address with the load address and jumps to the physical copy: **the unit can be started at 0xE01A0000 with the MMU off and RAM at 0x80000000**.
- The section list (kernel's `.secinfo` at file offset 0x13E76C, the application's at 0xBFD74C..) names, besides the kernel, one address space "BMW_I12_GSS.VASHMI": text 0xAB6008 bytes at ROM 0xE02DF000 copied to 0x80A0E000; data to 0x814C5000; bss 0x814CC000.. (7.5 MB);
  initial stack 0x81C12000 (4 MB); heap 0x81FFA000 (30 MB); the boot table (6 entries) at ROM 0xE0D9BEE4 copied to 0x83DFA000. The kernel copies these at start (verified: the application is in RAM after the run).
- The kernel's debug buffer (0x802B0400, 64 KB; also event log at 0x802C6400) holds its console text; a debugger can read it. It prints the kernel version (INTEGRITY 10.0.2), the BSP name and chip revision, the debugger agent (INDRT2 1.9.6), RAM size, number of active cores (1) and the count of initial objects (94).
- The flash driver ("FlashDev") asks the chip for its type by CFI commands at the chip base; if there is no chip it writes "Failed to determine flash chip type" into the debug buffer and creates no flash device.

## 5. The QEMU board `emerald` (boards/qemu/emerald.c)

Built into QEMU by `boards/qemu/build.sh` (the same patched source tree as the other boards; a **separate build directory** is recommended while the other boards are in use). It models:

| part | model |
|---|---|
| processor | Cortex-A9 single core, starts at `EMERALD_ENTRY` (default 0xE01A0000) |
| private peripherals | QEMU's A9MPCore at CBAR 0xFFFFA000 (`EMERALD_CBAR`), 224 shared interrupts + 32 internal |
| RAM | 256 MB at 0x80000000 |
| NOR flash | QEMU CFI chip (AMD command set, 16 bit, 128 KB sectors, 128 MB) at 0xE0000000; **the chip type is a guess** (ids of the S29GL01-class chip the G30 High's driver accepts) - the kernel's detection passes with it |
| clock | SP804 at 0x3B000000, 100 MHz; clock registers read as a 533 MHz set-up (see below) |
| CAN | two Bosch C_CAN at 0x3E100000 / 0x3E110000 (see section 3) |
| GPIO | 0x3B300000: 8-bit registers kept as written, input banks (indices 0..7) read as low; a change of bit 1 of register 4 (pin 33, the unit's ready line) goes to the link file |
| SPI-USART 0 | 0x3F000000: FIFOs and count as in section 6a; interrupt id 144 |
| link | `EMERALD_LINK=<prefix>`: files `<prefix>.in` / `.out` (section 6a); the request line pulses interrupt id 194. Developer switch `EMERALD_PULSE=<ids>` pulses interrupt ids periodically from 3 s on (used to find id 194) |
| frame sync | interrupt ids 33, 37, 41, 44..47 pulsed at 60 Hz (no display controller behind them yet) |
| A9 private timer | QEMU's model, patched by `build.sh` (`EMERALD_LOADCLR`): a write to the load register clears the event flag. The kernel never writes the status register; without the patch the interrupt stays asserted for ever |
| serial | 16550 at 0x3E020000 (registers 4 bytes apart) on QEMU's serial 0 |
| chip identity | 0x3D100000 word 0 |
| everything else | a catch-all that returns 0 and logs the first accesses to each address with `EMERALD_LOG=1` (qemu.log) |

Run (`hmiemu/families/bmw_i8/run_qemu.sh`, after set-up wrote `<work>/bmw-i8/flash.bin`, units 2376 and 2377 at their addresses): `-M emerald -device loader,file=flash.bin,addr=0xE0000000`. The kernel prints nothing on a serial line; read its debug buffer through a debugger port (`GDB_PORT`, client `hmiemu/run/qgdb.py`, `mem:802B0400:512`).

Clock values the board gives (plausible, not verified): word 0x3D100600 = 0x40 (PLL multiplier 16 on a 33.33 MHz crystal = 533 MHz), 0x3B500000 = 0, divider bytes at +0x100, +0x140, +0x190, +0x1B0 = 0, 1, 1, 3; the kernel's banner then says 533 MHz.
Two traps: the "FlashDev" driver accesses physical 0xE0000000 although it names 0x20000000; and the timer interrupt storm described above (the kernel acknowledged interrupt 29 hundreds of thousands of times a second).

## 6. Function processor (unit 2375 on the `minikss` board), coding

Unit 2375 is the same kind of controller as the G30 function processor (FCR4-class Cortex-R5, flash at 0x01000000, same boot sequence, AUTOSAR basic software). It runs on the `minikss` board
(boards/qemu/minikss.c) with the G30 High's held register bits (DMA done, clock ready, warm-start reset cause B0600384 = 0x100) plus the items below, each found from the firmware. With them it starts, reaches
the ECU manager's RUN state ("EcuM_WRP_Callout_OnEnterRun" on its serial log), joins the CAN network on NM frame 0x510 and transmits (1B3, 2C5, 2CA, 2F7, 328, 330, 336, 373, 3CA, its NM frame 0x560, 0x5E0
and extended ids 1F798xxx), and talks to the graphics unit over the real link (section 6a).

| item | what the firmware needs | how it is given |
|---|---|---|
| flash configuration word B0412034 | the work-flash driver's init (AUTOSAR Fls, module 0x5C) compares it with its configuration (0x00090200); otherwise it reports a development error (Det 0x5C/0/0/1) and its error hook stops the unit in a wait loop | held (`MINIKSS_HOLD` B0412034=90200) |
| work (data) flash at B0440000 | AMD-style byte commands (AA at +AA8, 55 at +554, then A0 = program the next 32-bit store, or 80 / AA / 55 / 30 = erase a 0x2000-byte sector, F0 = reset); the same cells read through windows B0480000 and B04C0000; "command done" = B0412028 bit 0, taken back by writing bit 8 to B0412024. On a first start (retention flag B06393F8 clear) the firmware erases five sectors and waits up to 5 s for them | `MINIKSS_WFLASH=<file>` (file-backed, erased = FF) |
| free-running counter B0A10414 | reload FFFFFFFE (the G30 High writes FFFFFFFF): the 5 s wait above and other waits use it | counts with either reload |
| CPU register c15/c0/0 (Cortex-R5 secondary auxiliary control) | read and written once at start; QEMU's Cortex-R5 lacks it, the access is undefined and the OS stops in its protection hook | `MINIKSS_R5C15=1` adds it (reads 0) |
| serial log | a multi-function serial UART at B0728000 (interrupt 153, 115200 Bd) carries a short start-up log ("KSS - Serial logging is active", "DriverInitListThree finished (IPC started)", "EcuM_WRP_Callout_OnEnterRun", HUD manager states) | `MINIKSS_UART=b0728000:153`; `MINIKSS_UARTDONE=1`: the "transmit done" event is taken back by writing bit 7 to +17 (without it the interrupt storms) |
| EEPROM on serial unit 2 | a 25-series SPI EEPROM (NvM blocks; read with 2 address bytes; the firmware first reads a JEDEC id with 0x9F and carries on whatever it gets) | `MINIKSS_EEPROM`, `MINIKSS_EEPU=2`; content blank (FF): NvM uses the ROM defaults |
| CAN | C_CAN at B0808400, interrupt 62 (as the G30 High) | `MINIKSS_CANBASE=808400 MINIKSS_CANIRQ=62`; frames 0x510 `5010FFFFFFFFFFFF` and 0x12F as the G30 Mid recipe |
| A/D | interrupt 31, 0x200 on every channel | `MINIKSS_ADC=31 MINIKSS_ADCVAL=200` (as the G30 High) |

**Coding.** The coding data is one NvM block (RAM 0x0000E058, 0x6C9 bytes) whose ROM default is in the image at 0x01109A94; a table at 0x011099F0 lists its coding data identifiers as {identifier, offset, length}:
0x3000..0x300C, 0x3100..0x3106, 0x3110, 0x37F0, 0x37F1 and **0x37FE (7 bytes, the last: the stamp)**. All FF in the stamp = never coded; otherwise the coding manager (0x0107C90E) takes the unit as coded and compares the stamp
with the vehicle number from CAN (routine 0x0107C738; equal = coded for this car). The UDS handlers for 22 / 2E on identifiers 0x3000..0x37FE are at 0x010ACE60 / 0x010AD0A0 (session 0x41 for writing). The 80-byte "HMI coding" the graphics unit gets is built byte by byte
from the coding areas by 0x010A7B44 and sent as signal 0xC2 ("send hmi coding" on the serial log). The set-up writes our own seven characters (`HMIEMU7`) into the stamp of the default block in the image
(`k_image.bin`, recipe step `kss`, found by the identifier table's shape and the NvM descriptor whose length is the table's total); a sender makes the unit coded for "this car" by sending the same characters in CAN 380. The real storage
(the NvM blocks in the EEPROM) is not built: its block layout (Ea addresses, headers, check sums) is not decoded, so the coding is in the image's default block, not in an EEPROM image.

**Link (function processor side).** Serial unit 1 (B0B38400; AUTOSAR Spi sequence 4, one 16-byte job per part, driver 0x0109F9E4 / 0x0109FA90), the function processor is the master. Request line = port 3 pin 29; the graphics unit's ready line = external
interrupt 28 (flag B062000C bit 28, interrupt 97, handler 0x01096114) **and** port pin 3.30 (Dio channel 0xDE), which the handler reads: during a frame any edge starts the next part, during the acknowledge phase only a falling edge
counts, outside a transaction a change is a request of the graphics unit. FIFO entries go out highest byte first (`MINIKSS_LINKMSB=1`). The packet time-out is `movw r0, #10000` (10 ms) at 0x010A0706; the emulated graphics unit
needs far longer for some parts, so the set-up raises it (accommodation, see section 8). Message table: 243 signals at 0x010FFE88 ({id, length, service, message}): signal n is service 0x10 message n-1 (n < 0x80) or service 0x11 message n-0x80.
Services with handlers at 0x010FFDE8 (13: 1, 3..9, 0x12, 0x13, 0x10, 0x11, 0x14), the same set as the graphics unit's. Service 1 is the lifecycle ("LAM"): the function processor sends mode requests (message 3, 18 bytes, first byte = mode 0..3),
the graphics unit answers with message 4; service 8 carries the function processor's time stamp (the HMI prints "KSS_Timestamp").

## 6a. The link to the function processor (graphics unit side, modelled)

The application's IPC transport (set-up at application address 0x4220C8) is the one of the MINI digital cluster in structure; the differences found are listed here.
- **Lines.** The unit's ready line is GPIO pin 33 (level written to bit 1 of GPIO register 4, see section 3's GPIO row; every change means "the next part is armed"). The function processor's request line is the GPIO interrupt, interrupt id **194**
  (found by pulsing the candidates; the application's callback at 0x4222D8 alternates its state on every edge, so a request is a rising and a falling pulse of the line). The application opens the pin-interrupt device 0x15 and the SPI-USART channel 0 ("ipcControlTask").
- **SPI-USART channel 0** (registers 0x3F000000 + byte offsets; kernel driver at 0x80049408..0x80049C78): +06 transmit FIFO, +08 receive FIFO, +20 bits 4..0 receive count; a part is started by +1A = length | 0xC0, +1B = 0xC0, +13 = 0x40, then the bytes into +06. The unit is the **slave**:
  the function processor clocks 16 bytes per part (interrupt id 144 = receive complete; its handler wants the count to equal the armed length, else it declines and the level interrupt storms); id 146 resets the channel.
- **Frame**: 64 bytes in four parts of 16, **last byte = inverted 8-bit sum of the first 63 bytes** (receive check at 0x421D60; the MINI's 16-bit sum is wrong here), filler 0xFF, then one more part with the acknowledge byte: **0xD0 = frame good, 0xE1 = bad check sum** (the function processor sends its acknowledge first
  and the unit answers in the same exchange). Byte 0 = payload length; the payload is **segments** {data length, service, message number (bit 7 = last segment of the message), data}. The unit's own frame after start-up carries one segment: service 1, message 1, one data byte (0x01).
- **Service table** (application 0x713030, 13 services: 1, 3..9, 0x10..0x14; each with a handler and a table of messages {number, size, buffer}): the handler of service 1 (0x270220) takes messages 3, 6, 8, 9, 0x0B into buffers and posts events 1..5 to the dispatcher thread that waits at 0x270748; the other services' handlers are at
  0x425568 (3), 0x475A58 (4), 0x234B38 (5), 0x475A38 (6), 0x424F20 (7), 0x4254F8 (8), 0x425618 (9), 0x425548 (0x12), 0x3A600 (0x13), 0x475838 (0x10), 0x475938 (0x11), 0x2721E8 (0x14).
- **Stand-in function processor**: `hmiemu/run/emerald_link.py` (own code; files `<prefix>.in` / `.out`, board variable `EMERALD_LINK=<prefix>`): asks for a transaction by raising the request line, clocks the four parts and the acknowledge, prints the unit's frames, and sends messages given as `sSS.MM:DATA`.
  The transaction works end to end (frames from the unit are accepted with 0xD0, the unit accepts ours).

## 7. Inputs

None implemented. The graphics unit has two CAN controllers (0x3E100000, 0x3E110000), a MOST / INIC interface (strings `I2C_INIC`, MOST message names), APIX and an Ethernet MAC ("GMAC", PHY initialisation), a NAND controller ("NAND" strings) and SPI / UART configuration tables. The vehicle's signals most probably arrive through the function processor.

## 8. State and open items (where the work stopped)

### 8.0 State at the pause

**Works** (each found from the firmware; options of `boards/qemu/emerald.c` and `minikss.c` named in the commits):
- Function processor 2375 on `minikss`: reaches RUN, CAN on, coded (stamp, section 6), link to the graphics unit (section 6a) with the held-edge options
  `MINIKSS_LINKEDGE`, `MINIKSS_LINKHOLD`, `MINIKSS_LINKMSB`, `MINIKSS_RDYINV`; the HMI coding message (service 0x11 message 0x42) arrives whole.
- Graphics unit: external interrupt channels at 3B400000, private timer interrupt as an edge (QEMU GIC patch `EMERALD_PPIEDGE`), RAM also visible at
  A0000000 (the HMI's video memory; command sequencers see the 8xxxxxxx form).
- **Command sequencers** 38E00000 / 38F00000: write port, free count, packets 14 / 16 = write words, 0C = run a list from memory, 08 = copy words,
  0A = n words into the graphics core's command port D1000000; "FIFO empty" interrupts 73 / 249 as a fresh edge 200 us after a write (`EMERALD_CSDELAY`).
- **Display controller (GDC)**: display 0 at D0800000 programmed 1280x480, display 1 (head-up display) at D0810000 512x240; frame syncs as a fresh edge
  every frame (D080000C / D081000C bit 0, ids 33 / 37). The kernel's frame-sync handler writes the head-up display's buffer address to D0810080 (three
  buffers of 512x240x4 bytes in video memory).
- **Graphics core command stream** (seen with `EMERALD_ARGESLOG=1`, about 4400 words in 3 minutes; meanings inferred from use, **unverified**):
  render target set-up (lines / stride / address), clears (rectangle), viewport (floats), textures (unit, address, size, format), shader upload
  (address, length), draws (primitive, count, first). Shaders are precompiled objects in unit 2377 with attribute / uniform names; their instruction
  set is scalar with 8-byte instructions (not decoded).
- Developer scan-out: `EMERALD_PPM` writes the display layers every 60 frames.

**Does not work / not done**:
- No drawing: the graphics core at D1000000 is a stub. Needed: decode its command words and the shader instruction set, then a renderer (offline from a
  logged stream first, like the Vivante work of the G-series).
- The main display (1280x480) is never flipped: its layer header at D0800158 is written once; the HMI may draw it only after something else (not found).
- Uncommitted at the pause and committed as is, **not verified by a finished run**: display 0 and display 1 frame syncs taking turns half a frame apart
  (the kernel's sync handlers share one event, so two syncs at the same instant counted as one).
- Several waits of the units are widened by the set-up (link time-out of the function processor, HMI coding wait 21 -> 201 tries, HMI watchdog-manager
  tolerance): accommodations for the slow emulation, found by shape; see `recipe.py`.
- No `run` command in HMIEmu yet; the joined run is a developer script (below). Not all options are wired into `run_qemu.sh`.

**Reproduce (developer)**: the joined run used was `~/.hmiemu-agents/fpk-bo02/both.sh <seconds>` (outside the repository): QEMU `-M emerald` with
`EMERALD_LINK=<prefix> EMERALD_CAN=<prefix> EMERALD_LOG=1` and the flash image from the set-up, plus 2375 on `minikss` with
`MINIKSS_UART=b0728000:153 MINIKSS_LINKU=1 MINIKSS_RDYBIT=28 MINIKSS_RDYPIN=3.30 MINIKSS_LINKRAW=1 MINIKSS_LINKFAST=1 MINIKSS_LINKMSB=1`,
request pin 3.29, ready pin 1.0, link files `<prefix>.in` / `.out`, CAN frames 0x510 / 0x12F / 0x380 (vehicle number = stamp).

**Next**: (1) scan out the head-up display's three buffers and the layers to check what the HMI itself writes by processor; (2) log one frame's command
stream and render it offline (clears and plain colour / textured draws first); (3) decode the shader objects; (4) find why the main display is not flipped.

### Earlier notes (before the link and the sequencers were modelled)


Reached: kernel start, flash driver, all boot modules report "Success" (debug, resource manager, flash I/O, I2C, file system, TCP/IP, MOST DIM kernel driver, GDC I/O, ...), a RAM file system is made, the kernel's initial task starts the HMI process ("start proc hmi"), which
initialises the APIX driver (it polls bit 0 of word 0x718 of the receiver block, which the board sets), prints the coding pins, opens its semaphores and the CAN message reader. The application's build path in its messages is the vehicle project's "GSSUtilities" (CANMessageReader.c); its own error output names the
failing file and line (`CheckSuccess`), which is how the missing CAN controller was found.

After that the application's threads keep cycling through the same few system calls, but no new application code is reached and the debug buffer gets no more text. **What it waits for is identified** (by breaking on the kernel's system-call vector and walking the application's frame chain: the return address is at [fp - 4], the caller's frame pointer at [fp - 12]; application virtual address = 0x10000 + file offset - 0x13F000):
- The main thread (entry 0x3BF30, "start proc hmi") finishes its start-up (0x3BE98, 0x37BA0) and then only sleeps (a call at 0x2942C0 in a loop).
- Two periodic threads (functions 0x34A00..0x34B40, entries 0x425A60 / 0x425AA8) run on timed waits: a keep-alive and the "hmi_task" timer.
- Two **IPC dispatcher threads** wait for event bits for ever: one at 0x270748 (mask 0x1FF, nine channels; it dispatches to a callback at 0x270910 whose error text is "KSS_ipc_LUNCallback error" and which prints "KSS_Timestamp ... gss_timestamp", so the peer is the function processor, the "KSS") and one at 0x234808 (mask 0x1F). A third IPC thread (entry 0x4217E0, mask 0xFFF) belongs to the transport.
- The transport (set-up at 0x4220C8, thread loop 0x4218D0 / 0x4219F8, semaphore "IPC_SEM") uses **GPIO pins plus an SPI channel**: it configures pins through the GPIO device and registers an interrupt callback for a pin (the peer's "ready" line). This is the same architecture as the MINI digital cluster's link (a request line raised by the graphics unit, an edge on a line of the function processor, 64-byte frames in four parts of 16 bytes, check sum, acknowledge byte; see [mini-digital.md](mini-digital.md)); whether the frame format and the message catalogue are the same is **unverified**.
So the application waits for the function processor's start-up traffic. Needed to go on: (1) the GPIO block at 0x3B300000 with pin interrupts, (2) the SPI-USART block (byte registers at 0x3F00xxxx; the kernel's driver code is at 0x80049200..0x8004A000, handlers "SPI Int Handler" and "SPI-USART RX Int Handler"; kernel device names "SpiUsartDev0..5", the application's device table also lists "SerialDev0..5" = the 16550 blocks at 0x3E00xxxx, "I2SDev0..3", "I2CDev0..4", "ADC", "GPIODev"), (3) either the real function processor (unit 2375 on `minikss`) joined by a link, or a scripted stand-in that plays the start-up handshake.

Other candidates for what else is missing (not checked): the display controller (frame syncs are pulsed, nothing answers), the interrupt-channel block at 0x3B400000 / 0x3B410000 (ids 216..219).

The link is now modelled (section 6a); what the application still waits for after the first frames is **not known**: sending every message of the service tables with 0xFF data (a sweep) gave no visible change, and the application does not yet touch the display registers.

A way to find the waiting point: a user-mode trace of the last threads (the `-d in_asm` log lists each translation block once; the last new blocks lie around application virtual addresses 0x27B6xx / 0x27Cxxx, a trace / event library), or break at the system call entry and print the call numbers.

For a picture: the application must reach the "mmlGdcSysInitializeDriver" (GDC driver) path and write the display and "Arges" registers; those writes will show in the access log (`EMERALD_LOG=1`) as accesses to 0xD08xxxxx / 0xD1xxxxxx. **No register-level documentation is available**; the registers have to be understood from the driver code (application text, virtual 0x10000 + file offset - 0x13F000; the driver's strings name the units "Arges", "CmdSeq", "Display", "Capture"), the command stream from the same code, as was done for the Vivante cores of the G-series. A plain scan-out of the display layers' base addresses is the first thing to try once the layer registers are written.

Verification used here: the kernel's start-up banner and console text (chip name and revision, boot modules, application messages) read from its debug buffer, the flash device appearing, the interrupt distributor's enable writes (`-trace gic_*`), the application's error report naming the source file.
