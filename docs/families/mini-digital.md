# Family `mini-digital`: MINI digital cluster (IC Mid, generation 3.5)

The graphics unit runs the real firmware on a QEMU board, starts all of its address spaces, completes the
link protocol with a **scripted** stand-in for the function processor, renders its Candera user interface on the host and shows
a live speed. The function processor's own firmware is not run against it. Only the centre instrument display is drawn.

Terms: **KSS** and **GSS** are the names the unit descriptions use for the function-processor and graphics-processor software.
**INTEGRITY** is the Green Hills real-time operating system; its **address spaces** (virtual address spaces, VAS) hold the
application, a safety display layer and a GPU driver. **Candera** (CGI Studio) is the user-interface framework of the HMI.
**Vivante** is the GPU of the i.MX6; **galcore** its kernel driver. **IPU** is the i.MX6 display unit. **NOR** and **NAND** are
the two flash chips.

## 1. What the unit is

Logistic name `IC_MID-G3_5` ("Instrumentenkombination Gen 3.5 Mini"): the MINI F5x / F60 digital cluster (2020 on), with and
without HUD. It belongs with the G-series clusters ([g30-mid.md](g30-mid.md), [g30-high.md](g30-high.md)): same two chips, the
same three address spaces and task names. A sibling G-series basic cluster, `IC_B-G4_5`, is the family `g-basis-g45`, [g-basis-g45.md](g-basis-g45.md).

| processor | what | units |
|---|---|---|
| function processor | a Cortex-R5 microcontroller of the Cypress / Fujitsu FCR4 family with an AUTOSAR-style operating system | `swfl_0000668e` (KSS application, flash 0x01A48000..0x01BAFFFF), `668f` (at 0x01BB0000), boot loader `668a` (ARM vectors, same range) |
| graphics processor | NXP i.MX6 (Cortex-A9), INTEGRITY 11.4.4, Vivante GPU, Candera HMI | `swfl_00006690` (GSS application, NOR at 0x08180000, 19 MB), `6691` (asset library, NOR), `6694` (check-control database), `6692` and `6696` (two variants of the NAND content), `6693`, `6695`, `6697`, `6698` (assets, not looked at) |

The unit texts mention NOR and NAND for the graphics processor and, earlier in the lab record, "HUD assets" in `6696` and `6697`; later work
showed `6692` and `6696` to be two variants of the same NAND container, so that early label is superseded. The two flash chips are the
i.MX6's parallel NOR window (0x08000000..0x0FFFFFFF) and a raw NAND chip behind the GPMI controller.

The files are in the full PSdZ data only (see [../PSDZ.md](../PSDZ.md)); a one-pass extraction from a solid archive takes about an hour.

## 2. Files and unpacking

- All units are unpacked with their own description file.
- **6690** starts with a small header (+0x2C: 0x40310000 link address, 0x403D1360 end of text, 0x403D5510 data base, 0x403B9000 entry) and holds
  the kernel first, other content after it. The kernel is linked at virtual 0x40310000 and runs from RAM at **physical 0x10310000** (the i.MX6's RAM
  starts at 0x10000000; the start code is position independent, builds its page table, maps virtual 0x40000000.. onto physical 0x10000000.., and jumps
  up). **A boot loader has to put the sections where the kernel's own section list** (at 0x403D0BC4: name, address, size per entry, 60 entries from
  `.secinfo` to the frame buffers) says: in the file `.text`, `.rodata` and `.data` follow each other without gaps (`.rodata` from file offset 0xC139C,
  `.data` from 0xC5504), in memory `.rodata` is at 0x403D13A0 and `.data` at 0x403D5520. Loaded flat, pointers into the data are 4 and 28 bytes off.
  The image tool lays all of 6690 in RAM that way. The list goes on in the application part: address spaces **Application_VAS** (code 8.2 MB at kernel
  virtual address 0x44430000 = user 0x00010000), **Safety_HMI** (2 MB at 0x47200000) and **Vivante_galcore** (0.2 MB at 0x463A0000), a `.boottable`,
  and memory regions for frame buffers (three of 0x2EE000 bytes), a rotation buffer and "JCIVideoMemory".
- **6691** is a Candera asset library: magic bytes CE 51, a table at 0x80 of 26 sections, each {type, index offset, data offset, size}. Section 0007 has
  672 items (scene data); 2301 four items (3.9 MB; the East Asian fonts); 2302 three items (the MINI typefaces for cluster "ki" and HUD "hud");
  there are animations, 3D content by name (the cluster's and the HUD's 3D scenes, shader programs for the speed band and the HUD navigation) and
  1598 2D import names. It holds no bitmap data: the pictures are in the NAND units. Mapped in the kernel at 0xDD420000 together with 6694 (region
  `.mr_rwe_resources`).
- **6692 / 6696** (32 MB unpacked, load address 0x40100000 = the boot loader's RAM buffer) is a container that the boot loader writes to NAND: bytes
  `01 01 03 03`, a count, then entries {id u16, blocks u16, size u32, 0 u32} big-endian, data from the second 128 KB block on. 6692 holds 7 files: ids
  0010, 0011, 0013, 0014, 0015 and 0016 are **IVF files with VP8 video** (336 x 144; 25 to 65 KB each, one block) and 0012 is a Candera asset library
  (3.0 MB, 24 blocks).

## 3. Graphics processor on QEMU

QEMU's i.MX6 model brings the interrupt controller, timers, clock module and a Cortex-A9 with the right registers, and is fast enough for the
application. The `minidig` board adds what the unit needs.

### 3.1 How the image is started

- **Hand-over**: Linux-style tags with the pointer in r2 (the kernel's `atags.c`): ATAG_CORE, ATAG_MEM (start 0x10000000; 512 MB declared) and end. The
  list has to lie below the kernel (0x10000100 works; its page is taken out of the kernel's memory).
- The kernel prints: INTEGRITY v11.4.4, "Freescale i.MX 6Solo/6DualLite SABRE Automotive @ 792 MHz", RAM 512 MB, Active Cores 1, 108 initial objects,
  "Boot Initialization Completed".
- **Chip choice is an assumption** (Solo / DualLite): the firmware accepts both families and nothing in the data names the part. Chip id register
  0x020C8260 reads 0x0061xxxx (Solo / DualLite); 0x0063xxxx (Dual / Quad) is also accepted.
- **Processor registers the emulated Cortex-A9 answers differently**: the cache level register must name a unified level-1 hierarchy as a real
  Cortex-A9 does (patched in the image); the coprocessor access register reads back 0 though floating point works; the private peripheral base
  register must be 0x00A00000; system-control reads the model lacks (SCR, NSACR) are skipped. Kernel messages that led to these: "CheckSuccess failed
  during kernel initialization" (atags.c, error 210: with the data section misplaced the initial memory range read as starting at 0), "Assertion failed"
  in the board support (peripheral base), imx6-cpu.c (chip id), highrestimer.c (timer frequency 0 while the clock generator never locked: it is 396 MHz
  once it does), then the SDMA wait.
- **Clock state after the boot loader**: PLLs running and locked and PFDs at their usual values, written right after each reset. The kernel derives all
  clocks from the PLL registers; QEMU's reset values gave 24 MHz and the display driver could not set its clock. The global timer at 0x00A00200 counts
  at 396 MHz; clock generators' lock bits at 0x020C8000.. bit 31; the L2 cache controller at 0x00A02000 reads 0x410000C8 and its operations complete
  at once; SDMA channel 0 commands are taken as done.
- Other devices the kernel touches and that are plain memory: IOMUX, CCM, SRC, GPIO, EIM / NOR flash, OCOTP fuses, EPIT, interrupt controller
  (0x00A01000), both GPU cores' identification registers (0x00130000, 0x00134000), IPU (0x02600000), CAAM, ECSPI, HDMI, WEIM.
- The temperature sensor wait is patched in the image (the kernel waits for the "finished" bit with interrupts off).

### 3.2 Memory and storage devices

- **NOR flash** at 0x08000000 (the kernel maps it at 0xDC000000; `.mr_rwe_resources` at 0xDD420000 = units 6691 and 6694; `.mr_r_RDA_Storage` at
  0xDDFE0000 = NOR 0x09FE0000).
- **NAND**: GPMI in PIO mode and through APBH DMA chains with the BCH error-correction unit, and the chip behind it. The kernel knows one chip only:
  maker 0xC2, device 0xF1 (Macronix 1 Gbit: 2048 + 64 byte pages, 64 pages per block, 1024 blocks). BCH layout: 12 metadata bytes, 4 times 512 data
  bytes. The driver reads a block with command 00, address, 31, then 64 page reads in a row, then 34; so the model goes on with the next page when a
  page has been read to its end. Erased pages are reported as erased. Two quirks of the kernel's driver: it swaps data byte 1997 of each page with
  metadata byte 0 (the place of the bad-block mark in the raw page); and raw reads of the spare area (the bad-block scan) must see 0xFF.
- **Boot loader's table of software units** at NOR 0x08160000 (0x354 bytes; count at +5, pointers from +0x20 to blocks of 0x20C bytes). No unit
  fills it; blank flash made the kernel fault in its DiagIoDev read, so the stand-in loads zeros (count 0).
- **Watchdog**: the kernel arms WDOG1 with 1.5 s (WCR = 0x0234) and nothing serves it in the emulation, so it expires every 1.5 s; the emulation
  switches the watchdog action off. Who serves it on the real unit is not known (Safety_HMI has a `WDMTask`). QEMU's own files are changed: the
  configuration base register (CBAR) is set for one core too; the watchdog resets when the software reset bit alone is cleared (the kernel's reset
  request).
- SDMA, MediaLB (the MLB150 registers are kept; indirect access completes at once) and **SPI ports** are the board's own stand-ins (QEMU's SPI model
  is master only; the cluster's ECSPI2 is a slave). The request line from the function processor is GPIO5 pin 14.

### 3.3 The NAND partition

The storage format is written down in the image tool that builds the partition from a 6692 / 6696 container. In short (the module lies around
0x00429340..0x0042AB30 of Application_VAS; API table 0x007C36C4: mount 0x0042A3A4, find file 0x0042A4AC, read block 0x0042A526, write block
0x0042A586, commit 0x0042A4D6): the partition is chip blocks 5..1023; a big-endian super block in one of its first 5 blocks with a sequence number, a
logical-to-physical block map (1019 u16) and records {state, size, first block, blocks, id, area id}: one record with id 1, one with id 2, an area 0F
and the files inside it. The reader adds files 0100 and 0101 itself. Chip blocks 0..4 belong to another module, which formats them itself. With
an empty chip the firmware formats blocks 0..4, resets, finds nothing valid in blocks 5..9 and asks for a reset again; with the built partition the
mount succeeds, the firmware rewrites its super blocks (sequence number up) and the unit stays up.

## 4. GPU and display

The application draws with Candera through EGL and OpenGL ES 2 on the Vivante driver that is part of the image. HMIEmu does not run a GPU: the board's
GPU model answers the driver's registers and **records the command stream**; a host renderer carries the stream out.

- **Identity.** With all feature words zero the GL driver refuses to make a context (`gcoHAL_IsFeatureAvailable` says no to everything),
  `LoadRenderTarget` fails silently, no scene loads and the first state action runs into a null node. The board reports a 3D core "GC2000 revision
  5108" and a 2D core "GC320 revision 5007" (the first attempt was GC880 5106) with feature words **as published by the etnaviv project, written from
  memory and not read from a chip**. The 3D core's minor features 0 must not have bit 22. The driver gives base-relative addresses to the 3D core and
  physical addresses to the 2D core. Both cores answer "idle" (0004 = 0x7FFFFFFF, clock control bits 16 and 17); the driver's start of the command
  processors (0x0654 = address, 0x0658 = 0x00010002) is followed by a command processor model for both cores: LOAD_STATE, LINK, WAIT, END, CALL /
  RETURN; draw commands are only counted by the board; event states (0x0E01) become interrupts.
- **Display unit.** Safety_HMI's display driver uses IDMAC channel 23 (368 x 480, 32 bit, double buffered) and waits for its end-of-frame interrupt;
  the application's `eglSwapBuffers` waits for a per-buffer semaphore that the driver releases after the flip (`gcoOS_GetDisplayBackbuffer`,
  0x004E4750). The board has a small IPU model: 60 frames a second, buffer switch, interrupt. The picture drawn is the 368 x 480 centre display only.
- **Renderer.** The renderer follows the command stream: state tracking; the shaders (Vivante instruction set; operands are the used source slots in
  order, ranges 0x085C and 0x101C are first and last instruction, code at 0xC000, uniforms 0x5000 and 0x7000, an address register for indexed
  temporaries); triangles; blending; clear through the tile status; resolve into the display buffer (two pixel pipes, 240 rows each). Textures are
  4 x 4 tiled with rows padded to 16 pixels. A frame is about 8 draws. No draw asks for a depth test (depth configuration 0x700). Two backends exist: a
  software one (slow, minutes for a trace) and one on the host's own GPU: every pair of Vivante shaders is turned into GLSL once, render targets are
  OpenGL textures, the recorded blend, cull, scissor and colour-mask states are set per draw; an OpenGL 4.1 context is made off screen through ctypes
  (macOS); a 20 s trace of 13,000 draws takes about 2 s. A renderer **fast-clear** rule matters: see [g30-high.md](g30-high.md), section 6.

## 5. The link to the function processor

Physical: ECSPI2 of the i.MX6 as **slave**, 16-byte exchanges (kernel driver `SpiUsartDev1`, 0x403702BE: loads four words into the transmit FIFO, sets the
receive threshold, takes the 16 received bytes in its interrupt); handshake lines through `GPIODev`: the cluster's "ready" output and the function
processor's request line GPIO5 pin 14, read as register 22 bit 14. The kernel's driver checks the FIFO counters in the test register, so the SPI model has
to keep them.

**Transaction** (state machine 0x0040FF60, state handlers at 0x007B0EB8, frame size 64 at 0x007B0ED0, four parts at 0x007B0ECC): the cluster arms its
port and **changes** its ready line for every armed part (five changes per transaction, so the next transaction starts at the other level); the function
processor answers with an edge on its line and clocks 16 bytes; after the fourth part one acknowledge byte is exchanged: **0x55 good, 0x0F bad check sum,
0xF0 nothing received**. The master holds its request line up during a transaction; raising it while idle asks for one (state 0, event 1, 0x004107E2 wants
the line high). With that the link runs continuously, about 13 frames a second.

**Frame**: length byte, payload, filler, check sum (0x0041048C builds it, 0x004108FE is the sum: inverted 16-bit sum of big-endian words). Optional AES-like
encryption of each 16-byte block (0x00454DE2 and 0x00454EE4, key from a 0x53-byte file) is off at start: the first frame goes out in clear. On top
of it are segments {message id u16, length, ISO-TP-like first and consecutive frame bytes}.

**Messages**: id = type nibble (1 = fixed, 2 = variable length, 3 = unknown), group nibble (0..0xC), index byte. The group table (first global index
per group: 0, 2, 7, 20, 28, 34, 35, 49, 101, 105, 251, 377, 464; 466 messages) is at 0x007AF850 and **the same table is in the function processor's image
(0x01B3D6B8)**: both sides are generated from one catalogue. Send routines: cluster 0x0040CE5A(id, length, data); function processor 0x01A50CDE (334 call
sites; ids 2102, 2103, 1104, 1201 ...) and 0x01A6E480 (message 1001). Receive: the receive switch 0x0040D2C0 was read out for all ids (347 received messages,
id to largest length and handler); the two-level tables: id to global index (group bases at 0x007AF850), to 0x007B0504 {kind, index}, to buffers at 0x007AFA0C
{largest length, address}. Variable-length messages (type 2): every one starts with `1L LL` (total length) and continues with `2N` (N = 1, 2 ... F, 0).

Traffic from the cluster at start: alive counter 1001, state 1300 (values 1, 2, 3), 1401, 1402, 1500, and the software unit list 2101 (51 bytes, first
five bytes not understood).

**Start gates.** `Tsk_HmiWrpPrio2` (0x0041E182, 3 ms cycle) initialises the HMI when message **2301** arrives (110 bytes of configuration; task 0x0041C6F6 to
0x00423366 to event; all zeros are accepted; the byte read at 0x004233FC decides whether a second display (the HUD) is made), and starts drawing when
the "ready" bits are set by messages **1720** and **1723** (handlers 0x0041CADA and 0x0041CB46; ignored before the initialisation is finished). An early
note naming 170D and 1710 was wrong (the index in 0x004110BA.. is not the id).

**Vehicle data.** Speed is message **1937**: 16 bits, low byte first, km/h; the display stops at 360. Found by sending all two-byte messages of group 9 and
halving. About 340 other received messages are unexplored.

In the car these messages come from the function processor's CAN handling. HMIEmu currently plays the function processor with a script (frame and
transaction logic as above); the real firmware of unit 668e is not attached.

## 6. The function processor on its own

Unit 668e runs on the ARM runner with Cortex-R5 settings: it starts, sets up its clocks, starts its operating system and runs its tasks (50,000 system
calls in 6 million blocks, no shutdown). The operating system takes services by `svc 0` with the number in r4 (0x46 of them, table at 0x01B3C784).
What it needed from the runner:

- **Clock state registers** (system controller 0xB0600610..0xB060062C) must read "ready" (bits 7..6 = 10); flipping a polled register, the runner's usual
  answer, never gives that, so they are held.
- **Exceptions through the vector table at the start of the image** (word 1 reset, 3 undefined instruction, 4 system call, 5 and 6 aborts), as the chip's boot
  ROM sends them. Before, a system call was only noted and the program ran on behind it, which the operating system took as a fatal error (its shutdown hook at
  0x01A95296 writes 0xDEAD plus a code to 0x0E802240 and asks for a reset).
- RAM: 0..0x7FFFF (stacks and the code it copies there), 0x02000000, 0x0E800000.
- **An emulator fault**: in Unicorn 2.1.4 a hooked memory access inside a Thumb IT block leaves that block's condition state in the processor state; the next block
  then skips instructions by it (seen: `pop {r4, r5, pc}` not carried out after a driver wrote a timer register inside `ite eq`). The state can only be
  cleared between two runs of the emulator; the runner stops at the next block and clears it (with exception vectors on; it prints "stale IT state cleared n
  times"). Any Thumb image with register hooks can be hit by this.

It then loops in its tasks polling 0xB060C048, 0xB0308048 and 0xB0412028 (not looked at). No interrupt controller, timer, CAN controller or link port is modelled
for this unit; the board written for the same MCU family on [g30-mid.md](g30-mid.md) is the way to give it those (untried here).

## 7. Inputs

| input | state |
|---|---|
| CAN | arrives at the function processor (not run); the graphics unit takes values as link messages (terminal state 1720, speed 1937): the run's **`link` port** (a `can` port whose frame identifier is the link message's, `controls.json`) feeds them to the stand-in, which sends the newest value of each message when it changes and once a second; ignition and speed are controls of the app; the engine speed and the gear have no link message known (the real rev counter is a needle driven by the function processor) |
| SOME/IP | none: no SOME/IP strings at all; the image has the INTEGRITY TCP/IP stack only |
| MOST | the graphics unit has NetServices with FBlocks over MediaLB (tasks `Tsk_MOST_Processing`, `Tsk_HmiMostWrp`); the board models the MediaLB (MLB150) and a chip stand-in serves it: the run's **MOST port** (section 7.2) |
| video | VP8 welcome / goodbye clips are in the NAND content; the i.MX6 video unit is not modelled |

### 7.1 Where the head unit's navigation data goes (found, read from the image and from the head unit's side; nothing run)

**What the cluster expects.** Its HMI draws navigation itself, from data, in both displays: the widgets `ki_2d_Navi` (instrument display) and `hud_2d_Navi` (HUD) have the parts of the HUD terminal's name set
(`topframe1_comingstreet_1`, `_distance_1`, `_laneguidingmask_1`, `_bargraph_1`, `topframe2_distance_2` / `unit_2`, `tf3_junctionview1` / `2`), the animations `Animation_Navi_GS0 / GS1 / GS2 / GS31 / GS32` and
`Animation_HUD_Navi_GS0_GS1_GS2_GS3` (the guiding steps: the head unit's HUD terminal call `AnimationSetGuidingStep`, 0xC07), the state machines `TS_HudControl` (`HudSelection`: `HUDSelection` 0xC01 of the terminal)
and `TS_KombiSelection` (`KS_Navi_Enable`: the Kombi interface's `KombiSelection`, E0 0x702), and the events `evNaviGuidance_Active / Calculating / Cancelled / Deviate / Not_Active / Offroad / RNC / Update`
(the navigation's guidance state) and `evNavi_GS_0 / 1 / 2 / 31 / 32`. High guidance as a picture-in-picture is requested with `HmiNaviHg_DisplaySink_RequestCluster` / `RequestHUD` and `evNaviPiP_*`, `evNavi_APIX` (the
video comes over APIX, as on the G30). No SOME/IP in the image, so the navigation is not an Ethernet service here: it arrives over **MOST** (the graphics unit has the stack: SMSC NetServices, tasks `Tsk_MOST_Processing`
and `Tsk_HmiMostWrp`, `MediaLB_LLD_Task`) and the picture over APIX. That the terminal is FBlock 82, with an instance for the HUD and one for the instrument display, is inferred from the widget and function names (the image has
no `CHUD_Terminal_*` handler names as the 6WB's has); the instance that feeds the instrument display's navigation is what `hud_probe.sh` can try with `@2` calls once MOST reaches the unit.

**What the head unit outputs** (IDEmu's MOST map from its HMI, `idemu/data/hmi_most_map.json`; nbtevo-carplay-advanced docs): the BMW navigation (`NavNBTEvoController`) publishes **FBlock 52/00 route-guidance properties**, `CRG_GuidanceActive` 0x276,
`CRG_DistanceToNextManeuver` 0x27A, `CRG_CurrentPositionInfo` 0x27B, `CRG_TurnToInfo` 0x27C, `CRG_GuidanceMode` 0x477, `CRG_GuidedRoute` 0x478, `CRG_GuidanceStatus` 0x479, `CRG_NextTurnToInfo` 0x47D,
`CRG_NextManeuverTrigger` 0x47E, `CRG_NextManeuverDescriptor` 0x47F, `..Ex` 0xD7E and **`CRG_NextManeuverDescriptorKombiDisplay` 0xE7E** (the one named for the instrument display), and draws the maneuver pictures through the HUD terminal
(`CreateInstance`, `ImageAddPolygon`, `TextareaSetText`, `AnimationSetGuidingStep` ...); `KombiInterface` E0 has `CCalculatedNaviKI` 0x517 and `CHUDSelection2` 0xCA6, `HUDInterface` E1 `CControlHUD2` 0x410. IDEmu's head unit has
no navigation engine, so nothing of 52/00's guidance properties is published; what it does produce is the CarPlay plugin's HUD terminal calls (and `/var/iap/pps/routeguidance` inside the head unit, the phone's guidance as the plugin reads it).

**Why the probe could not reach this cluster before.** MOST was the only way in and the board did not carry it. Section 7.2 is what it took.

### 7.2 The MOST path: MediaLB in the board, the chip stand-in, the run's MOST port (done; what it reaches and what it does not)

**The earlier note was wrong in one thing**: the unit's MediaLB driver does set up channels. It only looked as if it did not, because the board returned nothing for the indirect
table reads (MADR / MDAT) and the first answers of the chip were missing. What the driver does (seen in the register log, `MINIDIG_MLBLOG=1`): MLBC0 = 0, clears CDT / ADT / CAT
(MADR 0x80000000 + n), MLBC0 = 5, HCTL = 0x8000, ACTL = 5 (DMA mode, status cleared by writing 1), then four logical channels with 64 byte (control) and 1536 byte (asynchronous)
buffers: **1 = control receive, 2 = control transmit, 3 = asynchronous receive, 4 = asynchronous transmit** (CAT of the MLB side at table 0x80 and of the host side at 0x88, 16 bits a
channel: CL 7:0, CT 10:8 (1 control, 2 asynchronous), CE bit 11, RNW bit 12 = 1 on the host side of a receive channel; ADT at 0x40 + channel: word 1 the flags of the two
pages (BD 10:0, PS 12, ERR 13, DNE 14, RDY 15, the second page in 31:16), words 2 and 3 the buffer addresses; the receive pages are armed at start, the transmit pages are made ready one
by one). ACMR0 = 0x1E enables the four channels; the interrupt is **GIC SPI 117** (the AHB0 interrupt; 53 is the protocol interrupt and is not enabled). The kernel's driver (`MediaLBIoDev`,
`0x40371xxx`) is only the register access and the interrupt routine (it reads ACSR0, writes it back, sets a flag per channel, wakes the user-space task `MediaLB_LLD_Task`, entry
0x4411F4); the channel set-up is the user-space code at `0x440xxx` (`0x440bca` write register, `0x440ba8` read, `0x440678` table write, `0x440334` channel open).

**The board** (`boards/qemu/minidig.c`): the tables are real; the MDWE masks work as the driver uses them. A transmit page made ready is read (the first two bytes are the port message's length), sent
to the chip stand-in and completed (DNE set, RDY cleared, the channel's bit in ACSR0, interrupt); the stand-in's answers fill the ready receive pages. `MINIDIG_INIC=<tcp port>` connects the stand-in
(`hmiemu/ports/inic_server.py`, the line protocol of `boards/qemu/minijade.c`); `MINIDIG_INIC_TICK_MS` is how often it is asked for its own messages (the board's default 1000; the recipe sets 250, which the unit's registry start-up needs: [mini-digital-guidance.md](mini-digital-guidance.md) section 13.1); `MINIDIG_MLB_IRQ` (117);
`MINIDIG_GICLOG=1` logs the enabled interrupts. Without the stand-in the pages stay ready, as before.
On the asynchronous (packet) channel a page is completed only while the other page is not waiting for the driver (its DONE cleared by the re-arm): the
driver takes page 0 before page 1 when both are done, so two packets completed at once came out in the wrong order whenever the earlier one sat in page 1
(a MOST High frame before its block header: dropped, the cluster's "frames of 700 refused" of [mini-digital-guidance.md](mini-digital-guidance.md) section 13;
fixed). `MINIDIG_MLB_BURST=1` fills every ready page at once, as before. With `MINIDIG_LOG` each received message is logged with its full length
and the channel's ADT words.

**The chip stand-in** (`hmiemu/ports/inic_minidig.py`, the F-series one in `inic.py` with what this unit's NetServices asks for; same stack, the function names are those of the 6WB's and the Jade's):
- the unit's first message is the command `C0` (the F-series' sync is `80`): answered with the status `1A C0`;
- the unit then sets EHCIState to `01 02` (semi-protected): the chip reports its state (version, device mode, lock, node address ...) and the network comes up (NIState NetOn);
- **the reports are taken only while a layer waits for them**: the NetServices' start-up has nine ready bits (word at 0xB48BB4, all of them, 0x1FF, before the unit sets EHCIState to 02 = attached; the stage before it is 0x1DC at 0xB48BB6),
  which different layers set when the chip's status they asked for arrives. Sent once, the reports came too early for three of them (0x10, 0x40, 0x80) and after 12 s the unit started over (EHCIState 00, again and again).
  The stand-in repeats the reports once a second, six times: all nine bits, the unit attaches (EHCIState 02) at 2 s;
- the unit polls the chip's memory (FktID E00, Get, address 0x1000004E, length 1: the workaround "2202") every 400 ms: answered with address, length and a zero byte (bit 5 would start the workaround's fix-up);
- the unit's other messages (watchdog triggers 309, the settings 303 / 403 / E00 / E01) are acknowledged by the F-series answers. On the asynchronous (packet) channel the unit sends the HMI's answers to
  HUD terminal calls (ResultAck frames, [mini-digital-guidance.md](mini-digital-guidance.md) section 13.2); they come by MOST High on a connection 82.00.203.D; with `INIC_MHP` the stand-in takes and logs them, it does not pass them on.

**The run's MOST port** (`ports.json` / the `ports` event: `most`, UDP, the datagram of `hmiemu/ports/endpoints.py pack_most`): the family's `PORTS` has `most`; `run_cmd.QemuPairRun` starts the chip stand-in before the board
(`INIC_LIVE=<run>/most`), the stand-in delivers the port's messages once the unit has attached (one every `MINIDIG_INIC_TICK_MS`) and writes what the unit sends to other devices to `<run>/most.out`.
The family's controls file has the `guidance` section (the MOST network: master 0x100, registry 52/00) for `bridge idemu mini-digital --raw-most --most-network`, which also runs without a CAN port now.

**What was seen** (IDEmu's MINI head unit, `mini-f54-1703`, the plugin option "CarPlay directions in HUD" on, `tools/hud_probe.sh` of nbtevo-carplay-advanced pushed into the guest):
- the head unit's MOST messages reach the unit unchanged (E0 notification subscriptions, the HUD terminal 82/0 calls); the unit asks the network master and the registry (`A01`) as the F-series clusters do and the bridge's network session reaches "session";
  **start the bridge or the probe at once when the run starts**: the unit asks for the registry only while it is starting; a master that comes 70 s late gets no questions any more;
- **the unit has the HUD terminal at 82/0 and answers**: a test call with a wrong length got the error `0x05` (invalid length) from FBlock 82, instance 0, function C01; the probe's `sizes` (C04 for the handles 1..24) got ErrorAck `0x41`
  (and `0x40` later) for all of them, then ProcessingAck (`op A`) again and again every four seconds; HMIEmu's own `probe mini-digital guidance` (ReleaseInstance, CreateInstance for every name, frame set-up) got
  ProcessingAck for every CreateInstance and ErrorAck `0x41` for every call that names a handle: **no CreateInstance result ever came back**, so no handle exists. The same with the HUD coded (`HMIEMU_MINI_HUD=1`: configuration byte 42 bit 1, the byte the unit reads at 0x4233FC);
- more calls by hand (the port accepts any sender; the head unit's address 0x2000): HUDSelection `C01` Set with 0..5 bytes and `E0/0 702` (KombiSelection) Set with 0..4 bytes are all answered with the error `05` (invalid length), so both take longer parameters
  than that; `C01` StartResult without data got ErrorAck `01 00 04 06`; **FBlock 82 has no instance 2** (`C04` and `200` to 82/2: ErrorAck `00 01 02` = instance not available), so the instrument display's navigation is not a second terminal instance;
- the centre display's picture did not change in any of it; the HUD is not drawn in this family (one display, 368 x 480).

**Why the terminal's calls never finish (found, read from the image).** The MOST wrapper has a table of the functions of each FBlock it serves (FBlock table at 0x7C93EC, the 82 entry points to the
function table 0x7CAE20: pairs FktID / descriptor, a descriptor = triples `d0<op>`, handler, 0). For the HUD terminal 82/0 only these are real handlers: **C01 HUDSelection** (Set and SetGet, exactly 2 bytes = u16 selection, posted to the HMI as a message),
**C02 AdjustHUD** (Set, 3 bytes), **300** (Set), and **C05** (StartResult, at least 10 bytes: handle u16, x u16, y u16, 0x81, segment number, segment count, 0, then the RLE32 picture in segments of up to ~200 bytes; it is handed to the HMI's
terminal queue 0x140864 and the HMI callback 0x130EF2 assembles the segments and posts HMI event 0x258, or 0x257 for handle 0x13). **Every other method (200 CreateInstance, 204, 210, 219, 21B, 21D, 220, 22B, C03, C04, C06, C07, C09 ...) is a stub that answers ErrorAck 0x41**
(StartResult and StartResultAck handlers: 13 instructions, `movs r1,#0x41`). So this cluster's terminal is a **bitmap terminal** (as the 6WB's older one), not the drawing terminal of the MINI F5x HUD. The calls we saw accepted (ProcessingAck, op A, repeated every ~4 s) are queued by the wrapper
(40 entries at 0xBB60EC, 500 ms timer, resend of the acknowledgement) and wait for the HMI's answer, which comes from the HMI side through 0x44EB06 (C05 ResultAck): it never came for C05 (the HMI takes the call, posts its event, nothing answers); a duplicate gets ErrorAck 0x40, a call whose
handle is unknown 0x41. HMIEmu's `probe mini-digital guidance` and the head unit's `hud_probe.sh` speak the drawing terminal's calls and so cannot draw here; the bitmap call (`hudterm.py` step `bitmap:`) is the one that is accepted.
**C05's format byte (found, read from the image, then run).** The HMI callback (0x130EF2; segment assembler 0x130FC8; answer 0x131084) keeps the first ten data bytes of every C05 call (handle u16, x u16, y u16, **format byte**, segment number, segment count, 0)
and answers at once: **a ResultAck `[handle u16][00][01]` only when the format byte is 0x83 (or 0x03); every other format, 0x81 as on the 6WB included, gets `AbortAck [handle][06][04]` (wrong parameter)**. The assembler (one buffer 0x8C4FC8, a second at 0x8B6558 for handle 0x13) puts a
0x83 picture's width and height (two u16) first in the data, any other format gets a fixed 250 x 116; it posts HMI event 0x258 (0x257 for handle 0x13) when the last segment is in. So the earlier "the HMI never answers" was our format byte, not the HMI. With 0x83: ResultAck for every segment sequence, one call a second
(the wrapper's task rate; the queue holds 40 entries, calls over that get only the AbortAck); function 0x220 (RemoveAll) is also handed to the HMI for handles 0x13 and 0x14 (events 0x257 / 0x258; the HMI registers its own handlers for 82/203 and 82/210 at 0x131110). Tool: `hmiemu/dev/minidig_hud.py` (a head unit stand-in: MOST master, registry, then
`scan:<first>-<last>:<w>x<h>:<x>,<y>:<format>:<picture>` C05 calls, answers listed); hudterm.py's `bitmap:` step takes the format as a last field (default 0x81). The HUD display exists with the HUD coded (`HMIEMU_MINI_HUD=1`): the unit draws a 480 x 240 picture (`hud` in the recipe's DISPLAYS), black until something is shown.
Earlier notes of this section that said error 05 for HUDSelection Set were wrong in the cause: the length must be exactly 2 bytes (accepted, posted to the HMI) and CKombiSelection (E0 0x702 Set) likewise 2 bytes.

**What the unit asks the network for** (its start, after the registry answers): it is a MOST client of the head unit. Questions to the central registry A01: FBlocks **05/0, 52/0, CD/1, D1/2** (the bridge's controls now answer all four, `guidance.registry`), then Notification subscriptions
(device 0x0160 is the cluster's own address): 05/0 **21F** (CTerminalStatus), D1/2 **430**, 52/0 **276** (CRG_GuidanceActive, status of 1 byte) and **D10** (CDTI_DistanceArrivalTimeToDestination, status of exactly 9 bytes: u32 + 5 bytes); the table of remote FBlocks also lists
CD/1 201 and 203, E1 411 (CStatusHUD2), CA/0 C01 C02 C03. The unit's own FBlock 0xE0 (KombiInterface) takes Set calls for 200, 203, 302, 501, 503, 505, 506, 508, 517 (CCalculatedNaviKI: 4 bytes, hour 0..23, minute 0..59, format 0..2, valid 1 or 2: the arrival time), 701, 702, 723, C37, C3D, C3E, C99.
There is no turn-by-turn property in this list; where the manoeuvre pictures come from (the HMI has the guiding-step animations) is not found.
Tried: all of the above with correct lengths, plus KombiSelection with 17 different values and guidance active: accepted without errors, **the centre display did not change** (it shows the speed dial; the navigation view is probably chosen by the cluster's own mode, which comes from the function processor's link messages, not over MOST).

**Open**: the HUD navigation is a picture from the head unit (section 8: the HUD itself draws now, the C05 bitmaps are acknowledged but have no consumer in the HMI; its capture path is section 7.3), where the guiding steps and the junction view come from, what chooses the navigation view in the centre display, and drawing the HUD display. Developer switches in the recipe: `HMIEMU_DEV_GDB=<port>` (QEMU's debugger port; `HMIEMU_DEV_PAUSE=1` starts stopped), `HMIEMU_DEV_QEMU_ARGS` (more QEMU options), `HMIEMU_MINI_HUD=1`, `HMIEMU_MINI_CFG=<index>:<hex>,...` (configuration bytes; `all:FF`).
Reverse-engineering notes: the task table of the application (`Tsk_*` names at 0x1ECF2xx, the entry points in the entries before the names: `EB_NS_Task` 0x43F840 with a message loop over the codes 4..14 and 1000 (a tick every 400 ms),
`Tsk_MOST_Processing` 0x44F5FE, `Tsk_HmiMostWrp` 0x44DCEE); the NetServices' start-up layer 0x42D14A (sets a ready bit: type 1 stage 1, type 2 stage 2) and 0x42D1EA (checks them). The HMI is in the same address space at the low addresses (0x10000..0x3FFFFF, file offset = address + 0x4110000 like the rest).

**Which unit set this is.** The images used are the non-HUD set (6692 NAND container with 6693 and 6695). The 16 IC_MID-G3_5 variants (BENZIN, DIESEL, BEV, PHEV, JCW, each with `_HUD` and `_US` forms) all use the same graphics application 6690 and asset library 6691 (version 008_000_000); the HUD variants name 6696 and 6697 instead of 6692 and 6695,
and those differ from them only in the last 257 bytes (identifier and signature). The variant is therefore not in the images used here; it is in the function processor's coding and the configuration message.

### 7.3 Picture-in-picture video: is it possible here? (looked at, not opened)

**Present.** The HMI has the same PiP parts as the G30 High's: the widgets `PiP` and `PiPWelcome` (scene `ki_3d_PiPWelcome`), the scene nodes `pip_buffers`, `pip_navi`, `pip_navi_gs3`, `pip_position`, `hud_3d_pos_navi_HG_gs3`, `ki_3d_dzm_navi_HG_position`,
the state machine `TS_Navi_GuidingLevel` with `PiPTimer` and `PiPStatus` (OK / Error) and `IKE.HU_LinkType.r.APIX_Link`, the events `evNaviPiPStatus_*`, `evNaviPiP_MetaData_HUD / Kombi / NotSet`, `evNaviPiP_StartDelayExpired`, `evNavi_APIX`, the welcome requests
`HmiWelcome_PiPVideoReqShow / Hide`, and the requests to the head unit `HmiNaviHg_DisplaySink_RequestCluster / RequestHUD`. The application address space has the video capture task `Tsk_Video_CsiCapture` (entry 0x425B2A; it runs and waits for commands, a message loop
over the codes 1, 4, 5 = start at 0x42594C, stop at 0x4258E2). The board's video input (`MINIDIG_CAPTURE`, IPU1 channel 0, section 3 of g30-high.md) is the same board model, and `hmiemu/ports/pip_frames.py` makes the frames.

**What the control path is (found).** The HMI wrapper (task `Tsk_HmiWrpPrio2`, 3 ms loop) takes the HMI's requests as numbered signals; the dispatcher is at 0x0041F8BA. Two of them drive the capture task: **0x13B** (open port 0 with a list of u16
parameters, 0x00407146; the HMI sends it once at start with the list `0001`, which fills the port's parameter slot: 1 = the table at 0x771516) and **0x13A** (a byte: 1 = switch port 0 on, 0 = off, 0x004071F8). The HMI never sends 0x13A in any run here: its PiP request is off
(the wrapper also calls `0x425CA8(0 / 1)` every 120 ms; that is the service's own pulse, not the request). The two bytes at 0xB25758 / 0xB25759 are the capture module's "port open" flags (read by 0x4070B6), not enables: they are 0 because nothing has been started.

**Tried: the signal by hand** (`hmiemu/dev/minidig_signal.py 13a 01`, with `HMIEMU_DEV_GDB=1337` on the run; it calls the handler from the wrapper's loop): the service takes it (`0x4071F8` sets the port's "enabled" byte and posts the start to the capture task; the task's start path 0x42599A -> 0x406F9C -> 0x40608C
runs through its set-up, hands four buffers to the pool (physical 0x116FFC40, 0x1180BC40, 0x11917C40, 0x11A23C40) and ends with the port's running byte 0xB256E6 = 1 and the task's state 0 = running). **But nothing reaches the hardware**: no IPU1 CSI or channel 0 register is written (IPU_CONF only ever gets the
display bits, no CPMEM write at 0x100000..0x10003F), no other unimplemented device is touched, and the cluster's picture does not change. So in this unit the capture service as the HMI drives it never programs the camera path; with the board's video input (`MINIDIG_CAPTURE`) there is nothing to feed.
The board id / hardware layout word of the G30 High (0x00922000) does not exist in this image (no BoardId strings; the layout accessor 0x4233E2 returns the constant 3), writing 2 there changes nothing.

**What is missing for a picture.** (1) The HMI's request: the navigation input that reaches guiding step 3 / the HG state; on the G30 High it came from the guidance over SOME/IP, here it would come over MOST, and the HUD terminal never finishes a call (section 7.2). The HMI has the guiding-step events 0, 1, 2, 31, 32 but no `evNavi_GS_3` by name (the scene has `*_gs3` nodes and `HgCcp_GS3`); the requests
`HmiNaviHg_DisplaySink_Request*` are the cluster's side of the sink hand-over (service B009 on the G30), over MOST here; the unit has sent none. (2) The video path itself: where the capture hardware is programmed (not found: the code that runs after the signal does not do it; the hardware init functions 0x4073E2 / 0x407672 allocate the buffer
pool), and the head unit's frames (APIX video, 1152 x 480 on the G30; the format of this unit's PiP is not known).

**So**: not opened. The unit has the PiP parts and the control signals are known and can be called, but the video input stays dark and the request that would start it comes from navigation data this unit cannot get yet. Next: find where the capture path programs the IPU (or whether
this unit's PiP picture comes by another way, e.g. the buffers filled by the video decoder or from the head unit over MOST), and the navigation input behind guiding step 3.

**Correction: the "capture" service is the VPU video decoder.** The module the signals 0x13A / 0x13B drive (0x00405000..0x0040A000 of the application, with the task `Tsk_Video_CsiCapture`) is built from `Z:\GSS\Application\Main\Source\Graphics\VideoDecoder\`: `vpu_lib.c`, `vpu_util.c`, `vpu_io_vp8.c`, `dec_vp8.c`, i.e. Freescale's VPU library with **a VP8 decoder** ("VPU reset will be performed and current video will be stopped", "Video may have cropping and it not supported yet", "Unable to open vpu shared memory file",
"VPU firmware binary file is wrong or corrupted", `vpu_WaitForIdle()`). It never was a camera (CSI) path: that is why no IPU1 CSI or channel 0 register is ever written, and why the earlier trace through the layers ended in buffer-pool code. The unit's own video (welcome / goodbye clips, `TS_VideoControl`, `evVideoCtrl_*`) and the head unit's navigation picture go through this decoder; the library reaches the VPU through an
INTEGRITY IO device (`VpuIODevice`, system calls ReadIODeviceRegister / WriteIODeviceRegister on object 0x3B: "receive failed on myIODevice", a VPU shared memory file, `IOSystemInit()`), not through registers in the application. **The board does have the video unit** (a CODA960 model at 0x02040000, SPI 12, written for the G30 Mid's welcome clips, [g30-mid.md](g30-mid.md) section 7: program download, get version, VP8 sequence start from the IVF header in the bitstream buffer, frame buffer registration, picture run; pictures are looked up by the checksum of the frame's data in a store made with ffmpeg, `MINIDIG_VPUFRAMES`; `MINIDIG_VPULOG=1` lists the accesses). (An earlier note here said that after `13a 01` nothing reaches it; that came from a tool that had not injected the signal: see the update below.)
(Traced with `HMIEMU_DEV_QEMU_ARGS='-dfilter 0x405000..0x42a000 -d exec,unimp,guest_errors'` and `hmiemu/dev/minidig_signal.py 13a 01`; `hmiemu/dev/minidig_call.py` calls any function of the application by hand; the board's IPU log lines now carry the program counter of the access.)
So a picture-in-picture here needs (1) the HMI's request (guidance, section 8), (2) something that makes the decoder run (a bitstream source: the head unit's VP8 frames over MOST, or a test stream) and the existing VPU model deliver pictures into the decoder's frame buffers (four, physical 0x116FFC40 ...) and (3) what the application then publishes to the HMI (the state at 0x0080F0AC, signals 0x12D..0x137).
The navigation asks for the instrument display's picture with `52/0 CFF [0 = instrument display]` (HUD: `[1]`, 94 x 184, format 3); the working assumption is that the PiP belongs to the instrument display ("cluster"), as on the G30 High.

**Update: the decoder runs, with the unit's own clips; what reaches the HMI.**
- **The clips.** Container 6692 (the NAND image's file system, `nand_q.img` at 0x318000 ...) holds six VP8 clips (IVF, "DKIF", at 0x20000, 0x40000, 0x360000, 0x380000, 0x3A0000, 0x3C0000 of `6692.bin`), 336 x 144, 30 pictures a second, 99 or 74 pictures: the **MINI logo animation** (wings, ring, "MINI" lettering; fade in, and out), i.e. the welcome / goodbye video of the `PiPWelcome` widget (`ki_3d_PiPWelcome`, events `evVideoCtrl_WelcomeStart` ...). 413 different pictures in all.
- **Starting it.** `minidig_sigset.py 13a=01` (run with `HMIEMU_DEV_GDB=1337`; `--wait 75` on a loaded computer) sets the HMI's capture request by hand: the application's port control (0x4071F8, kind 0) starts the decoder; the VPU library reads a clip from the file system into the stream buffer (0x11C15000 + 0x20000), the board's VPU model sees command 15 (version), 1 (sequence start: 336 x 144, the IVF header), 4 (four frame buffers: Y planes 0x116F1000, 0x117FD000, 0x11909000, 0x11A15000, stride 336) and then one command 3 (picture run) for every picture (99 for the first clip) up to "end of stream". `MINIDIG_VPUFRAMES=<store>` makes the pictures real (without it they are grey: the "not in the store" note of the VPU log never prints, it is tested after the grey fallback was put in): `hmiemu/setup/vpu_frames.py 6692.bin <store>` (needs ffmpeg), and **`HMIEMU_MINI_VIDEO=1` makes the run recipe do both** (store in the work folder as `vpu_store.bin`, about 28 MB).
- **What the application tells the HMI** (`minidig_sigset.py --log SECONDS 14579a 142668` lists every signal set and event post; `minidig_sigget.py` reads signals): at start-up the buffer sets, 0x136 = the decoder's four frame buffers (20 bytes: four addresses, then zero) and 0x135 = four capture buffers at 0x02F00000 + n x 0x10C000 (1152 x 480 x 2 bytes each; a CSI path with 16-bit pixels, never started here), 0x134 = 2; when the decoder starts **0x137 = 1** (event `evVideoCtrl_WelcomeStart`), **0x134 once per decoded picture** (99 times; the frame index) and at the end **0x137 = 0** (`evWlc_VideoEnd`). Port control 0x4071F8 with kind 1 (the second port, the CSI one) answers **0x137 = 0xFF** (`evWlc_VideoError`) unless the hardware layout (0x4233E2: a constant 3 here) is 4, 5 or 6: this variant has no video input, the decoder is its only video source. The signals 0x12D, 0x12F, 0x131 (the 150 byte header) stay zero, 0x133 (navigation PiP status) too.
- **Nothing is drawn yet.** The cluster picture stays the speedometer: the HMI is not in its welcome state (the picture is the speedometer from the first frame; `evWlc_Enable` comes at start, no start of the welcome animation follows with the stand-in's messages, also not with ignition and HUD set-up, and not with the debug-mode signal 0x1FC), and it never asks for the video itself (0x13A is only set by hand). Navigation state set by hand (signals 0x3A4 = 1, 0x283 = 1, 0x24C = 1, 0x27B = 2 guidance active, 0x27C = 0x0D guiding step 31) posts `evNavi_Enable / On / LG_On`, `evNaviGuidance_Active`, `evNavi_GS_31` and nothing else: no `evNaviPiP_*`, no request. The other two capture commands go the other way: 0x139 and 0x13C are forwarded by the callbacks 0x41CE47 / 0x41CDED to an object at 0x7C315C (a send; nothing came of 0x139 = 1).
- **A side find:** the link's buffer 0 (receive message 0x?000, 500 bytes) is a mailbox read by 0x413980 (id, type, data) and dispatched by 0x413198: ids 0x66 .. 0x77 are **pixel-plane commands from the function processor** (fill with a colour 0x422994, set a pixel 0x422A5E, a rectangle 0x422AC8, answered by `2101` messages [id 0C status]) for planes whose sizes are in a table at 0x80F060: **360 x 480, 480 x 240, 219 x 437** and 15 x 15 (the plane memory pointer at 0xB35808 is empty and the enable byte 0xB35864 is 0 in our runs: not allocated). 219 x 437 is the size of a half-round part (radius 219, diameter 437): a lead for the two side parts of section 8.1 (not followed up). The plane engine is a pair of GL layers (0x0042280A allocates 0x21FC00 bytes and creates them, 0x00422848 frees them) that only runs while the state word 0x0080F0D4 (+0x28 of the state at 0x0080F0AC) is not zero, which the messages 0x6A / 0x6D set. **In every run so far none of that code ran** (traced with `-dfilter 0x413000..0x413C00,0x422200..0x423800 -d exec` in a normal run, with HUD and ignition: only the start-up setters at 0x4236FA / 0x423702 and an empty handler at 0x41397E, called four times from the link's receive loop 0x40B0D6; the pictures `cluster.png` and `hud.png` never changed); candidate mailbox messages sent from the stand-in as 0x2100 .. 0x2104 and 0x1000 / 0x1001 with `6A 00 01 02 03` / `6D 00 01` got no acknowledgement (`2101` with the id and 0C): which link message feeds the mailbox 0x00413980 is not known.
- **Evidence from a real car (issue nbtevo-carplay-advanced#41, a MINI F56 with NBT Evo ID6, factory digital cluster, no windshield HUD):** the factory navigation draws its guidance on the instrument display through the MOST HUD terminal 82/00 (device 0x0101) with the drawing calls: SetVisibility 0x204, AddPolygon 0x21D (167 in 60 s), SwitchVisibility 0x20E, PotentiometerSetValue 0x227, all ResultAck, handles 1 to 8 and 0x16, the manoeuvre on 5, 6 and 7; and the plugin's CarPlay guidance (arrow, distance) shows on that cluster once the head unit's DSI uses transmissionType 4 (type 0: nothing, ImageGetSize C04 answered ErrorAck 0x41 for every handle, as in our runs; C04 still fails with type 4). So **on a cluster without HUD the guidance is terminal drawing, not a PiP picture**. Our image does not have that terminal (its wrapper's 0x200 / 0x204 / 0x210 / 0x21D handlers answer 0x41, above and section 7.2), so the car's cluster is another software generation than `6690` 008_000_000 (that car's head unit is an NBT Evo; which head units this unit is built for is not known), or the terminal is reached some other way here: not decided. Read in the wrapper's table for 82 (0x007CAE20, every function with the triples `d006` StartResult, `d008` StartResultAck, `d00d` ResultAck): **for every drawing function the StartResult and StartResultAck handlers are the 13-instruction error stubs and only the ResultAck handler (21 to 30 instructions; for 0x200 it reads [index u16][handle u16]) is real code**, and the HMI registers callbacks for the incoming 82/0x200, 0x201, 0x203, 0x218 .. 0x21E, 0x220, 0x22B, 0xC07 .. 0xC09 messages at 0x0013ADAE (function 0x0014065C, one callback 0x0013AEF4): **this reading was wrong (corrected the same night, see the next paragraph): the HMI's callbacks are the terminal's server side.** Which cluster the reporter has: he calls it "6WB"; no MINI cluster with the 6WB hardware is in our data sets (docs/families/other.md section 7; the F056 series lists `KOMBI-MINI_B`, `KOMBI-MINI_M` and the Continental / JCI units), so it is most likely a unit we do not have; `KOMBI-MINI_M` (family `mini-f5x-hud`, 6WA, MINI F54 to F60) is the one whose firmware serves the drawing terminal (and draws it in the emulation). Only version 008_000_000 of the digital cluster's units is in the local data (the folder of the set-up's unit files); the PSdZ media folder at `~/PSdZ` holds head unit units only and the external drive was not mounted.
- **The drawing terminal is in the HMI; only the control-channel route to it is closed.** Issue #176 of a public iDrive 6 Android Auto project for the Toyota Supra (a MINI F60, NBT Evo ID6, 6WB digital cluster, HMI ID5_2111-540-2142A): with the DSI transmission type 0 every drawing call gets ErrorAck 0x41 (as ours), but **the factory navigation sends with transmission type 4 and the cluster answers it with ResultAck (also to a second client), and a probe sent with type 4 got its ImageGetSize answer (handle 6 = 120 x 72, slowly)**; the plugin of that car's owner draws only with type 4 (issue nbtevo-carplay-advanced#41). The type is a field of the head unit's DSI message (`i32 client, i32 transmissionType, i32 variantTag = 1 TXControl, i32 variantValue = 0, dst, src, FBlock, inst, fkt, op ...`, plugin `src/hud.h send()`); what it changes on the MOST wire is not known. In our image the two routes are visible: the wrapper's table for 82/0 (0x007CAE20, one handler per op: all StartResult / StartResultAck are 0x41 stubs except C01, C02, 300, C05) answers the control channel; **the HMI registers 33 callbacks for 82/0 and 52/0 messages (table at 0x00A2B4A0: count, then {callback, FktID, FBlock}: 0x226 / 0x227 / 0x229, 0xC04 .. 0xC06, 0x203, 0x204, 0x20E, 0x210, 0x220 each with their own handler, and 0x200, 0x201, 0x203, 0x218 .. 0x21E, 0x220, 0x22B, 0xC07 .. 0xC09 with 0x0013AEF5) that the HMI's queue dispatcher (0x00140958, woken by signal 0x249) calls for every message the wrapper pushes with 0x00140864**, and what the wrapper pushes there is only the C05 bitmap and the **batch of the function 0x300 Set**: its handler 0x0044D216 passes the data to 0x0044E802, which reads records {FktID << 4 | OpType u16, length u16, data} (at most 1000 bytes, the sender is remembered at 0x0080F668 as the address the HMI's answers go to) and pushes each one. **Sent so (`hudterm` calls wrapped as records with op 6 in a `set:300:<hex>` of `minidig_hud.py`), the HMI's CreateInstance handler (0x0013B07E -> 0x0013BB22) ran for each record** (breakpoint log: callback 0x0013AEF4 with 0x82 / 0 / 0x200 / 6, three times for three records). The name lookup (0x0013B766) works: the data is {index u16, 01, 01, encoding byte, name}: encoding 1 = single byte characters (ASCII, what the F54 layout of `hudterm` sends), anything else = UTF-16BE; the names are compared as UTF-16 with strings in the image and give **fixed handle numbers (`TopFrame` 1 .. , checked by hand: 1)**; called by hand (`minidig_call.py 13bb22 sp-400 0 --poke ...`) with an ASCII TopFrame record it returns 1. Not seen yet: the ResultAck of a successful creation (the wrapper's send queue answers about 30 s late under load, 0x0044DC2A addresses the stored sender), any change of `cluster.png` / `hud.png` after the whole set-up, frame additions, visibility, text and a polygon as batches, and of course what the real tx 4 does on the wire: the MediaLB port message of the control channel (`inic.py mcm()` sends FPH 05, SCF0 01, SCF1 ...) has a flags byte nobody has varied, and there is the packet channel (FIFO 1) the unit's NetServices also reads; the first of them was tried: the control channel's flags byte SCF0 of the messages for FBlock 0x82 set to 0 .. 7 in turn (`INIC_SCF0=0,1,2,3,4,5,6,7`, new developer switch of `inic.py`; eight CreateInstance calls, `minidig_hud.py create:`): every answer was still the wrapper's 0x41 / 0x40, none came from the HMI, so SCF0 is not the transmission type; SCF1 and the packet channel are untried.

- **The calls do reach the HMI's tables.** Why a long batch only ever ran its first four records: the board's MediaLB engine cuts every message to the receiving channel's page (**64 bytes on the control channel**: pages at 0x120A1000 / 0x120A1040; `boards/qemu/minidig.c` `mlb_rx_pump`, `len = MIN(m->len, bd)`), so a 0x300 Set can carry at most **50 data bytes** (the port message header takes 14). Spreading a longer message over the following pages was tried: the driver took only the first two pages of it, so the 0x300 Sets must be short. With the plugin's whole set-up (22 CreateInstance, FrameAddItem, pen width, fill colour, show, texts and a four point polygon) as **27 Sets of at most 50 bytes** (`hudterm.calls(...)` packed as records {FktID << 4 | 6, length, data}, sent one a second with `minidig_hud.py set:300:<hex>`), **the HMI's AddPolygon handler (0x0013B204) ran and stored the polygon**: the instrument display's item table (0x008E0418, 24 bytes per handle, signal 0x267 = 0 selects it; HUD table 0x008E0958; the shadow tables 0x008E1030 / 0x008E1570 stay empty while signal 0xD2 = 0) shows item counts 1 for the handles 5, 6 and 7, and the last record kept at 0x008E0E98 is the arrow `1D 02 06 .. 00 05 00 00 03 04 | 0028 0042 003C 0006 0050 0042 003C 0030` = our points (40,66) (60,6) (80,66) (60,48). **Not drawn yet:** the cluster picture does not change. The instrument display's navigation widget (init 0x000B9838 registers the callbacks of the signals 0x26F, 0x5A and 0x253 on its object at 0x00840AC0; its draw function 0x000B98D8 reads the records 15 times through 0x0013AED0) is created but the draw function never ran in the traced runs; navigation state set by hand (27A, 3A4, 283, 24C = 1, 27B = 2, 27C = 0x0C) did not make it run. The answers (ResultAck) leave through the batch route's counterpart and are not seen on the control channel.
- **What two reviews found (read from the images):** (1) transmission type 4 is the head unit's *packetizer* (head unit library `libimp_sys_most_base_nbt...`: control messages are types 0 and 4, asynchronous 1..3; `sendPacketizerFlush`): bundled records {FktID << 4 | op, length, data} flushed by a timer; on the cluster the bundle arrives at 0x0043E390, which hands FBlock 0x82 / function 0x300 to 0x0044D252 and the batch parser 0x0044E802, the same parser the control-channel 0x300 Set (0x0044D216) feeds; the HMI's answers go back through the packetizer (0x0044DC2A fills the one buffer at 0x0082C580, 0x0044DA74 retries 8 times with 2 s sleeps, 3 s flush timer, a TelID 9 frame at 0x00430352), which is why they are slow and why only AbortAck (ordinary allocator 0x00433AAA) came back on the control channel. So the missing transport for the real car is the packet channel (MOST High); our 0x300 Sets are an equivalent inlet. (2) The PiP hunt: the welcome video is requested by the HMI itself (signal 0x13A set by statechart action 783, 0x13C by action 404) once the HMI sees the bus wake-up (link message `171d:01` -> signal 0x123) and the driver door (`1a02:01` -> signal 0x90 -> evVs_FatOpen) with the terminal at T30B only (HMIEMU_MINI_HUD's T15 breaks it): `HMIEMU_MINI_LINK='?1910,+3000,171d:01,+3000,1a02:01'` makes the decoder run all 100 pictures by itself (a stopped unit stalls it after command 4), 0x137 = 1 .. 0 as before, but the HMI draws no video (TS_CS.TransitionAnim is already CS_Still; the PiPWelcome node is not used; the renderer has no YUV texture support). The navigation PiP is not possible on this variant: the HMI's request is signal 0x138 = 1 (action 1383) which the application never subscribes to, and the layout constant 3 means no video input; this matches the issues (navigation is terminal drawing).

So what is missing for the PiP in the instrument display is **what makes the HMI ask for the video** (guidance with a high-guidance resource, the PiP timer `TS_Navi_GuidingLevel.r.GL.PiPTimer`, `evNaviPiP_StartDelayExpired`) and the head unit's **bitstream** (the stream buffer is filled by the application from a file for the clips; for the navigation picture the source is not found).

## 8. HUD

The image carries a HUD scene (`hud_gen35_3d`, with its own shaders) and the safety layer has frame-buffer servers for the instrument display and for the HUD (`IcFbServer`, `HudFbServer_800x480`,
`HudFbServer_480x240`). **The unit now draws its HUD in the emulation**: `hmiemu run mini-digital` (the HUD is part of the run; `HMIEMU_MINI_HUD=0` runs the unit coded without it; the renderer turns the HUD picture over, top to bottom, `recipe.FLIP_DISPLAYS`, because the unit draws it for the windscreen optics) writes `<work>/mini-digital/out/hud.png`, 480 x 240, the speed and its unit
(mirrored, as it is made for the windscreen's reflection; the renderer's 800 x 480 size is registered as `hud`, nothing came in it). The chain, found by reading the HMI (event names = position in the HMI's name
list at 0x00647E84 of the application address space, file offset 0x4757E84 of the RAM image, first name SE_RESET; the HMI's signals are bytes at the pointer table 0x00605AF8, sizes at 0x00606B24, set by the application with 0x0014579A, posted as
events by the registration table at 0x00ACD500 (signal, event, value; read from the running unit), event post 0x00142668):

| what | link message / configuration | HMI signal -> events |
|---|---|---|
| HUD installed | configuration (2301) byte 42 bit 1 | 0x203; the unit makes the HUD display (0x004233FC) |
| HUD frame coded | configuration byte 60 bit 0, byte 59 = timing x 100 ms | 0x1EE -> `evFrameHUD_Enable`, 0x1F0 -> `evFrameHUD_CodeTiming` (function 0x00129416) |
| terminal state | **1720** (1 byte: bit 0 T30B, 2 TR, 3 T15, 4 T50; also the "ready" message) | 0x122 -> `evVs_T15On` ...; **the HUD stays dark until T15 comes on after the start** |
| display status | 1803 (0 off, 1 start-up, 2 ready, 3 display on, 4 ready to switch off, 5 diag flash, 6 failure) | 0x57 -> `evDisplay_DFE*` |
| HUD status | 1985 (the same values) | 0xF4 -> `evHC_Status_*` (handler 0x0041C356) |
| HUD position | 1A67, 1A68 (1 byte each) | 0x12, 0x13 -> 0x1EF -> `evFrameHUD_On` |
| HUD content selection | MOST 82/0 C01 (u16, default 0x7FFF; bit 4 = navigation) | 0x04 -> 0x1FF `evHc_HudSelectionOn`, 0x200 `evHc_HS_NaviOn` (function 0x0012951C) |
| HUD backlight requests | sent by the unit: 1986 (1 byte, 01 after the HUD status), 1988 | signals 0xF3 / 0xD7 (callbacks 0x0041F56F / 0x0041F5FF) |

The recipe plays this by default (configuration bytes 40 bit 0 and 44 bit 2 for the whole instrument display, 42, 59, 60 for the HUD; 1720:01 and 1723:01 at the start, then, **once the HMI has sent its first output request (message 1910, the stand-in's `?1910` wait), T15 (1720:1d)**, display and HUD status start-up, ready, display on, and the HUD position). The wait matters: with fixed times the HUD stayed dark in about one run of three, the HMI only takes a terminal change that comes after its own start (three runs with the wait: all drew). `HMIEMU_MINI_LINK=<messages>` adds more link messages (`+MS` pause, `IDID:DATA`; speed is 1937, 2 bytes little endian: `+3000,1937:5800` is 88 km/h) and `HMIEMU_MINI_CFG=<index>:<hex>` more
configuration bytes. Developers: `hmiemu/dev/minidig_sigset.py` sets HMI signals by hand through the debugger port; `-dfilter 0x142668..0x14266a -d exec,cpu` in `HMIEMU_DEV_QEMU_ARGS` logs every event post (only the translation blocks QEMU
enters unchained: not all) and the debugger's stops of a running unit are safe only when it was stopped first (setting breakpoints or watchpoints on a running unit killed QEMU).

**The head unit's navigation does not draw on it by the terminal.** With the HUD on, the C05 bitmaps are acknowledged (section 7.2) and nothing changes in the picture: the HMI has **no consumer for the C05 signals 0x257 / 0x258** (no subscriber, no code reads
their buffers), the instance names of the drawing terminal's frames 1 to 3 ARE in the image (UTF-16 at 0x00603E6A..0x0060408F: `4CCP`, `1.GuidingIcon`, `2.GuidingIcon`, `1.DecreasingArrow`, `Potentiometer`, `TopFrame2/3`, `Distance2/3`, `Unit2/3`, `Bargraph3`, `TopFrame`, `ComingStreet`, `Distance`, `Unit`, `1.LaneGuidance`, `Bargraph`, `1.GuidingIcon2`, `1.JunctionView` ... the set the plugin's `hudhandles.h` calls "frames 1-3"; found, evening; an earlier note here that none was in the image was wrong), but the MOST wrapper never lets a CreateInstance reach them: its handlers for the StartResult and StartResultAck of 0x200 (0x0044C2F4, 0x0044C312) always answer the error 0x41 (so CreateInstance ends in `AbortAck [index] 41`, also with the HUD coded, the selection bits and configuration bytes 40 / 44 set and the MINI F54 call layouts: run), and what the HMI does register for 82/0 (CreateInstance ... AddPolygon,
FrameAddItem, C07 .. C09 at 0x0013ADAE: one callback, 0x0013AEF4) does not draw anything here. **What the HUD's navigation is (found later).** Not terminal drawing and not guidance data over MOST or the link: it is a **picture from the head unit** (the HMI has `HmiNaviHUD_Waiting_ReqShow`, `HmiNaviHg_DisplaySink_RequestHUD`, `evNaviPiP_*`; the same video path as the PiP of section 7.3).
The chain, each step read in the HMI and, where marked, run:
1. The unit must have the navigation FBlock 52/0 *available*: the registry answer for 52/0 (the unit asks at its start, section 7.2) makes the wrapper's registry handler (0x0044FFC0..) subscribe 52/0 276 and D10 (the Notification Set messages the bridge sees at about 42 s) and call 0x00450878,
   which stores the navigation's device address (0x0080F668) and sets the HMI signals 0xBE and 0xBF to 1 (0x0041CBEA). (Run: both 1.) The unit's start-up registry work is timing dependent: now and then it stops after two or three FBlocks and the navigation never becomes available; start the run again.
2. The HMI's HUD navigation evaluator (function 0x0013BCE8, a subscriber of the selection signals; state at 0x008E03FC) needs: **HUD selection** (signal 4, u16, from link message **1A0F**, default 0x7FFF) with bits 0x4010, configuration byte 42 bit 1 and byte **44 bit 2**; for the instrument display
   **KombiSelection** (signal 5, u16, link message **1A1D**; 0x0400 = navigation) with configuration byte **40 bit 0**. Dev: `HMIEMU_MINI_CFG='40:01,44:04'`, `HMIEMU_MINI_LINK='+3000,1a0f:ff7f,1a1d:0004'` (little endian). (Run: the evaluator state at 0x008E03FC then shows 4010 and 0400.)
3. It then asks the navigation for the picture format: **MOST 52/0 CFF SetGet `[target 1 = HUD (0 = instrument display)] 00 5E 00 B8 03`** (width 0x5E = 94, height 0xB8 = 184, format 3), at once after the subscriptions. The reply is a Status CFF with one byte, 00 = accepted: the answer handler 0x0013C166 sets the HMI signals 0x260
   (`evNaviParentHUD_Enable`) = 1 for the HUD or 0x27A = 1 for the instrument display. (Run with the stand-in's answer 00: 0x260 = 1.) `minidig_hud.py` answers it and prints the request.
4. The navigation content then waits for the **picture**: the PiP input signals 0x12D..0x137 (state at 0x0080F0AC, published by 0x00423468 and 0x004236BE..0x00423732: 0x133 PiP status ok / off / error, 0x131 a 150 byte block that is probably the frame's metadata, 0x137 video control), the capture commands the HMI gives the application
   (0x138..0x13C, section 7.3) and the guidance signals 0x27A..0x27E (flag class "HMI internal"; no code sets them by number; the HMI's state machines most likely derive them from this picture input, guiding steps and `evNavi_GS_*` included: not run). The MOST statuses 52/0 276 and D10 are taken by the wrapper (0x004506F4, 0x004507A2) and handed to the HMI's callback 0x0013AEF4, which ignores them for FBlock 52 (it only handles CFF).
So **HUD navigation on this unit needs the picture input of section 7.3** (capture into the unit, with a frame header the HMI reads): that is the next step, not more terminal calls. The other HUD contents (speed, the instrument display's own contents) need none of this.

### 8.1 What displays the unit drives (checked, because two half-round side parts were mentioned)

- **Two display pipelines, no more.** The display unit IPU1 has both display interfaces set up by the safety layer's driver: **DI0 with 368 x 480 active** (registers 0x040148 / 0x04014C / 0x040150 written 0x170 and 0x1E0) and **DI1 with 480 x 240** (0x048150 = 0x1E0, 0x04814C = 0xF0), the display controller and DMFC beside them; IPU2 is only reset (two register writes, also with every coding byte set to FF). The GPU stream ends in exactly two picture sizes: **368 x 480** (the instrument display) and **480 x 240**
  (the second display; the recipe's `hud`, file `hud.png`; even with the renderer's minimum height lowered to 8 lines (`HMIEMU_RENDER_MINH=8`) no other size is finished). The 480 x 240 picture is drawn from the `hud_2d_*` scene (speed digits and unit, `hud_2d_SHIFTLIGHTS_Left_Bg / _Right_Bg`, `hud_2d_gear_L`, a frame with all coding set), its content is upside down against the instrument display and it exists only when configuration byte 42 bit 1 is set.
  If the two half-round side screens are physically driven by this unit, they are inside one of these two pictures (the instrument display's visible area is 330 of its 368 columns: dial, clock and temperature row, odometer row) or are not drawn by it at all.
- **The HMI has no side-screen scene.** Its scene prefixes are only `ki_2d`, `ki_3d` (the dial, rev counter `dzm`, `ki_3d_dzm_navi_HG_position` / `ki_3d_dzm_pip_position` = where the navigation picture goes: in the rev counter's dial), `hud_2d`, `hud_3d`; left/right appear as `rail_left/right`, `ACC_Rail_Left/Right`, `QfaRails_Left/Right` (lane assist rails beside the dial), `roundabout_left/right`, `BC_*_Left_Middle_Right` (on-board computer in three places), `Blink_left/right`.
- **The unit sends no pictures to the function processor.** All messages it sends on the link (the catalogue of send routines at 0x00410D00..0x00412200: 0x1001..0x1500, 0x1606, 0x1900..0x191C, 0x1968..0x198C, 0x1B04..0x1B56, the 0x2xxx variable ones) carry 0 to 15 bytes; the 0x1900 group are the HMI's output requests (HUD backlight 1986 / 1988 ...), the 0x1B group three bytes each (state, colour ... of about sixty indicators): lamp-like data, no bulk. So side displays driven by the function processor would get indicator states, not pictures.
- The terminal's instance names `TopFrame`, `TopFrame2`, `TopFrame3`, `ComingStreet`, `Distance`, `Distance2`, `Distance3`, `Unit`, `Unit2`, `Unit3`, `Bargraph`, `Bargraph3`, `1.GuidingIcon`, `2.GuidingIcon`, `1.GuidingIcon2`, `1.DecreasingArrow`, `1.LaneGuidance`, `1.JunctionView` ... are in the image (UTF-16 at 0x00603E78..), three frames as in the F54 car log (frames 1, 11, 16), but every method of the terminal that creates or draws something is refused by the wrapper (StartResult and StartResultAck handlers answer 0x41, section 7.2) except C01, C02, 300 and the bitmap call C05.

**The real cluster (photo of a MINI JCW with this cluster).** One stadium shaped glass, about 1.9 : 1: in the middle a column with the clock and temperature row on top, the speed circle (red ring in SPORT) and the odometer / consumption row at the bottom, left a half-round rev counter (scale 1..7, RPM x1000, needle, READY / OFF) and right a half-round fuel gauge (1, 1/2, 0, pump).
**The middle column is our 368 x 480 picture** (same rows and the same circle; the picture's own content is 330 columns wide, the circle 250 across; the photo's column against the whole glass gives a glass of about 910 x 480 pixels at that scale, so each side part would be about 290 x 480).
**Nothing in the unit is that size**: the safety layer's display table (0x01DEA0C0, copy 0x06F10B24) holds exactly three modes, 800 x 480 (HUD, `HudFbServer_800x480`), 480 x 240 (HUD, `HudFbServer_480x240`, the one that appears with byte 42 bit 1) and 368 x 480 (instrument, `imx6x_lvds_ipu1_di0`); the GPU finishes only these sizes (resolve windows 368 x 480 of a 384 x 480 surface and 480 x 240 of a 512 x 240 one:
`HMIEMU_RENDER_DEBUG=1` prints them). So the two half-round parts are **not pictures this graphics unit makes**; the photo shows a physical needle in the rev counter and printed numerals, which fits backlit dials with a needle and light arcs driven by the function processor (the HMI sends it widget requests, `HmiFsr_*_ReqShow`, `HmiFuelTube_*_ReqShow`, and the 3-byte indicator messages 0x1B04..0x1B56). The HMI does have 3D scenes for them (`ki_3d_dzm_ICE / _PHEV / _ALPINA`, `ki_3d_fsr_*`, fuel tube animations), which do not show in the 368 x 480 picture with the coding used so far (zero configuration; also not with every byte FF): which coding makes them appear, and where, is open.
Vehicle data messages sent in batches (rev counter, fuel candidates: the 2 byte messages of groups 0x17 / 0x19 / 0x1A with 3000 and 80, 1 byte ones with 0x40) changed neither picture.

## 9. State today

Works: kernel and all three address spaces start; NAND storage mounted; MediaLB set up and served (section 7.2: the NetServices attach, the head unit's MOST messages arrive); the HMI initialises, loads scenes, renders ("Start of first
Render"); the GPU stream is recorded and rendered; a picture at 0 km/h and at 88 km/h; the link runs at about 13 frames a second against a script. The HMI
has 2124 named events and signals (welcome and goodbye videos, speed, gear, HUD widgets, range, check control).

Open:

- The function processor's own firmware on the other end of the link (CAN in, coding); a CAN controller, timers, interrupt controller and link port for it.
- The other 340 received messages; the real content of the configuration message (110 bytes; zeros are accepted).
- Depth and stencil in the renderer, the 2D core, the HUD displays, the video unit.
- The real watchdog service; whether chip Solo / DualLite is right.
- HUD terminal batches by MOST High (82.00.300.0, one batch a connection) draw polygons of more than 10 points (stand-in `INIC_MHP`, [mini-digital-guidance.md](mini-digital-guidance.md) section 13.2);
  not yet joined: the run's MOST port and the bridge carry no packets, so a real head unit's transmission type 4 does not reach the unit.
- A filled polygon whose first point lies inside an upward vertical edge of a clockwise ring stops the HMI for good (section 13.3 there); which task waits for what is not known.

### 9.1 Set-up and run commands

`setup mini-digital` (`hmiemu/families/mini_digital/recipe.py`) unpacks 6690, 6691, 6694 and the NAND container 6692 (version 008_000_000; the section places of
6690 and the two patches are checked for that version), lays 6690 into RAM (`6690_ram.bin`, `6690_full.bin`, `q_image.bin` with the patches), builds the NAND image
(`nand_q.img`), the blank boot loader table, the boot stub, the link catalogue, and the all-zero configuration for the stand-in. The outputs equal the lab's byte for
byte except the NAND image, whose blocks 0, 1 and 6 the firmware rewrites in a run. The units are not in the PSdZ data folders used so far (the 2018 set has none of
6690..6698); the set-up then stops with the missing unit named.

`run mini-digital` has **the power port, the MOST port and the `link` port**: the function processor's firmware is not joined, so the run plays it with the stand-in `minidig_link.py` (the
configuration 2301 with the coded parts of section 9's recipe, then 1720 and 1723, terminal 15 and the Kombi selection once the HMI is up, the HUD status). What the controls set (ignition: 1720, speed: 1937) comes through
the `link` port (section 7) and is sent on as link messages. There is no CAN. The pictures are the 368 x 480 centre display (`<work>/mini-digital/out/cluster.png`) and the 480 x 240 HUD (`hud.png`). The MOST interface chip stand-in runs beside (section 7.2).

## 10. Traps in short

1. The kernel's boot loader hand-over: sections in the order of its own list, not flat.
2. NAND chip identity and the byte swap in the driver; empty NAND makes the application reset.
3. All feature words zero in the GPU stand-in: no GL context, no scene.
4. The ready line is toggled, not raised.
5. Messages are ignored before 2301 and the ready bits 1720 / 1723.
