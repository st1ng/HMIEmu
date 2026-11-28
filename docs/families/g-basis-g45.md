# Family `g-basis-g45`: the G-series basic cluster `IC_B-G4_5`

State: **the graphics unit runs on QEMU and draws its centre display** (368 x 480) against a stand-in for the function processor. The function processor's own firmware is not joined.

## 1. What the unit is

Logistic name `IC_B-G4_5` ("GEN4.5 Basis"; variants such as "BASIS 4 HUD NAV" and "Design 2-Augen ZR"; 29 variants in the S15A database), a G-series
basic cluster: the KIS databases of series S15A and S18A list it, F010 does not. With its default coding the HMI draws the model badge "M550i". It has the unit
structure of the MINI digital cluster ([mini-digital.md](mini-digital.md): SWE1 function-processor software (KSS) .. SWE8) and the two-processor layout
of the G-series clusters ([g30-high.md](g30-high.md)); the family is modelled on `g30-high` (function processor and graphics unit joined by their link),
with only the graphics unit running so far.

**The Supra.** The Toyota GR Supra (A90, BMW's code J29, KIS series **S18T**) is often named as the car of this cluster, but the PSdZ data we have has no S18T and no J29 chassis at all (4.59.40,
subset and full archive: 21 series, S18A but no S18T; no `EBR=J29` type, no usage condition that names it; the only J codes, J01, J03 and J05 in series J001, are others). What the database says is [PSDZ.md](../PSDZ.md)
section 7: `IC_B-G4_5` is built into **G29 (the Z4, which the Supra is built next to and shares its platform with)**, F40 (1 Series), F44 (2 Series Gran Coupe) and, with other
variants, many later G chassis. Its variant "FSC IC BASIS GEN4.5" belongs to exactly F40, F44 and G29, the variants "2_KMH_B", "2_MPH_B" and "2_US_B" to G29 (series S18A). So the Supra
cluster being this one is an inference from the platform, not a fact of the data; no unit text names the Supra either.

| processor | what | units |
|---|---|---|
| function processor | an FCR4-type MCU (Cortex-R class, AUTOSAR-style operating system), flash from 0x01A50000; runs the HUD's function blocks | `5d42` (application, flash 0x01A50000), `5d43` (second unit, 32 KB at 0x01BF8000, starts with code), boot loader `btld_5d40` |
| graphics processor | NXP i.MX6 Dual / Quad (the kernel's board name), INTEGRITY 11.4.4, Vivante GPU, Candera HMI | `5d44` (application, NOR 0x08180000, 18 MB), `5d45` (Candera asset library, magic `CE 51`, NOR 0x09380000, 6.4 MB), `5d48` (NOR 0x099E0000, 5.5 MB, starts with code; not looked at further), `5d49` and `5d47` (128 KB each at NOR 0x09F80000 and 0x09FA0000, mostly zero), `5d46` (NAND container, 32 MB, load address 0x40100000) |

Versions seen: 006_050_000 and 006_120_000 of each unit (PSdZData 4.59.40). The set-up takes the newest. Load addresses are the units' own
(their unpacked base). `5d45` fills the graphics unit's asset region (`.mr_rwe_resources`, NOR 0x09380000 .. 0x09FDFFFF, which also holds `5d48`,
`5d49` and `5d47`).
- **5d46** is a NAND container in the MINI's format (`01 01 03 03`, 19 entries with 16-bit ids): files 0010..0017 are Candera asset libraries
  (0.9 to 2.6 MB each; 0015 is blank, 2 MB), 0018..001D small media files (8 to 23 KB), 001E..0022 storage areas without contents (size FFFFFFFF).
  `minidig_nand.py` builds the NAND image from it unchanged.

## 2. Files and unpacking

- All units are unpacked by `swfl_unpack.py` with their own description file (`5d42`: 1.7 MB from 0x01A50000; `5d44`: 18 MB from 0x08180000).
- **5d44** has the MINI's header form: word 0x28 is a branch, and the words from 0x2C are the link address 0x40810000, the end of text 0x40899450,
  the data base 0x4089EC90 and the entry 0x40880000. `integrity_image.py` lays it out as its boot loader leaves it in RAM (it takes the address from
  0x2C when 0x28 holds a branch): kernel at virtual 0x40810000 = **physical 0x10810000**, 227 MB in all. `.text` and `.rodata` follow each other in
  the file without the gap there is in memory, as in the other images.
- Address spaces in the section list: **Application_VAS** (code 10.6 MB at kernel virtual address 0x458B0000), **Safety_HMI** (code at 0x4D400000),
  **Vivante_galcore** (code at 0x4BDB0000) and **GHNet_VAS** (the network stack and IPsec, code at 0x4E000000); a `.boottable`; frame buffers
  (two of 0x159000 bytes and one of 0x2EE000 bytes); `.mr_rwe_resources` (0xC60000 bytes at kernel 0xDD380000, the asset region) and
  `.mr_r_RDA_Storage` (0x20000 bytes at 0xDDFE0000).

## 3. Graphics processor on QEMU

Board `minidig` (the MINI digital and G30 boards), one core, 1 GB, watchdog action off.

- **Hand-over**: boot stub at 0x10000000 (r0 = r1 = 0, r2 = boot tags at 0x10000100, jump to 0x10810000); tags ATAG_CORE, ATAG_MEM (512 MB from
  0x10000000).
- **Patches** (found by their shape in the kernel part): the cache level check (`cmp r0, #1; beq` after `ubfx r0, rX, #21, #3`, made an unconditional
  branch; 006_120_000: 0x108807DB), the temperature sensor wait (`lsls r2, r2, #29; bpl`, made a no-op; 006_120_000: 0x10819186), and the network
  wait of the start task (section 3.1; an accommodation of the emulation, not a fix of the firmware; 006_120_000: 0x10828444).
- **GPIO**: all 32 pins of GPIO1 are wired to the link (`MINIDIG_PINS`). Without that the application stays before its storage start; which input
  pin it reads there is not known (the request line, `MINIDIG_REQ`, may stay at the default GPIO5 pin 14 or be GPIO1 pin 4: no difference seen).
- **Global timer** at 396 MHz (`MINIDIG_GTIMER_HZ`), as for the G30 kernels.
- NOR: the boot loader's table of software units at 0x08160000 (blank, as for the MINI), `5d44`, `5d45`, `5d48`, `5d49`, `5d47` at their addresses.
- NAND: the image from `5d46` (MINI chip, 1024 blocks).
- **What happens**: the kernel prints its banner (INTEGRITY v11.4.4, "i.MX 6Dual/6Quad SABRE Automotive @ 792 MHz", RAM 512 MB, one active core,
  119 initial objects, "Boot Initialization Completed"; the kernel's print routine is at 0x408504D8, version 006_120_000), probes the NAND, sets up
  both GPU cores and the display controller (IPU1), and runs its address spaces. With the network wait patched and the GPIO1 pins wired, every task of
  Application_VAS starts, the application reads the NAND (about 2000 page reads) and, at about 31 s of guest time, opens the link (section 3.2). Nothing is
  drawn yet.

### 3.1 The start-up gate: the system error handler

- The application's run-time start (before `main`, user 0x0021647C: constructors, memory pool) ends with a request on the connection named
  `__SystemErrorConnection` (user 0x00600230 -> kernel call 0x98). The connection variable (user 0x04CFD9E4) is 0 at start, so it looks the name up
  through the resource manager, about every 120 ms, 80 times; then it gives up with error 138 (`ResourceNotAvailable`; the kernel's error name table at
  0x4089B3AC holds {number, name} pairs) and the start check (`CheckSuccess`, user 0x00613FFC) stops the task. No other task of Application_VAS ever runs.
- The name is registered by the **kernel's start task** (0x40810422: it registers `SystemErrorHandler` at 0x40810436). Before that it calls 0x40828252,
  which looks up `__ghs_TCPIPClientConnection` (offered by the network stack, GHNet_VAS) for up to 10 s. The network stack does not offer it in the
  emulation (with or without an Ethernet back end), so the handler appears at 16 s, after the application has given up at 10.6 s. On the unit the
  network stack is up at once.
- Accommodation: the 10 s argument (`movs r0, #10` before the call at 0x40828446) is made 0; the handler is then registered at 0.2 s and all of the
  application's start checks pass. Why GHNet_VAS does not offer its connection is open (it may wait for the Ethernet controller or a PHY).

### 3.2 The link to the function processor

- Physical: ECSPI2 as slave, as for the MINI; the kernel's SPI driver is the MINI's code (`SpiUsartDev1`, here from 0x408371A0). The application's
  link state machine is the MINI's too: dispatcher at user 0x0059FAA8 (MINI 0x0040FF60), state block at 0x04C8C378, configuration table at 0x00A61C94
  (with the callbacks that send events 2 and 1, user 0x005A0748 and 0x005A074E; event 3 is sent by 0x005A0742, which nothing in the image refers to directly).
- **Lines**: the cluster's ready output is **GPIO1 pin 0** (it writes 0 at the start, then changes the level once for every armed 16-byte part, as the
  MINI's does); the function processor's **request line is GPIO5 pin 30** (the only GPIO input with its interrupt enabled, both edges; the MINI's is
  GPIO5 pin 14). All GPIO1 pins must be wired (`MINIDIG_PINS`), and the run sets `MINIDIG_REQ=5.30`. With these, `minidig_link.py` runs the link
  unchanged: frames of 64 bytes with the MINI's check sum, acknowledge 55. The link opens at about 26.7 s of guest time.
- **Traffic from the cluster** (message ids as the MINI's: type, group, index): alive counter 1001 (counting up), software unit list 2101 (variable length),
  1104, 1206, 1207, 1400 (value 01, almost every frame), 1502, 1800. This unit's message catalogue is **not** the MINI's (the MINI's group table is not in the
  image), so the MINI's start messages (2301 configuration, 1720 / 1723 ready) are accepted on the line but have no visible effect: the GPU gets no
  commands. Which messages the function processor has to send to start the HMI is open.
- **The link stops after about 138 frames** (about 5 s, at about 32 s guest time; see section 3.4) while the guest runs on: frame 139 has bit 7 set in its length
  byte (in the frame builder, user 0x0059FFC0 = MINI 0x0041048C, that bit marks a frame taken as it is), the next part is all zero and the cluster
  stops arming parts; the last acknowledges before read 00. Sending the alive counter 1001 or 1400 from the stand-in every 100 ms changes nothing. With the
  debugger slowing the unit the link lasted longer (frame 149 at 36.8 s), so it depends on the frame count or timing, not on the time since start.
- The link state machine: dispatcher at user 0x0059FAA8 (MINI 0x0040FF60), state block at 0x04C8C36C / 0x04C8C378, configuration table at
  0x00A61C94. Events: 0 = start of a transaction, 1 = edge on the request line (callback 0x005A074E, from 0x005A1CEB), 2 = 16-byte part received
  (callback 0x005A0748, called by the SPI completion handler 0x0059F496), 3 = sent by 0x005A0742 (no direct reference).

### 3.3 Start messages and the coding record

- **Message catalogue.** The receive switch (user 0x0059CDA8; the MINI's 0x0040D2C0) was run in unicorn for every 16-bit id: 328 ids have a handler
  (from 0105 to 2D00; the MINI's top id is 220A). The HMI task (`Tsk_HmiWrpPrio2`, user 0x005B1CD0) is the MINI's code with its state block at
  0x04C92C78 (one byte later in layout than the MINI's 0x00B356D0) and four activity objects at 0x00A74F34 / 3C / 44 / 54. Its event 2 runs the HMI
  start-up (0x005B1F38), which ends by setting byte +4 of the block.
- **Configuration: message 2401, 113 bytes** (the MINI's 2301, 110 bytes). Its handler (0x005AE55A, case 0x0059D494) stores the record (0x005B7282:
  compare, copy 0x71 bytes to 0x04C92E38) and posts event 2 through 0x00A74F3C. **Ready: message 1A04** (the only handler with the shape of the MINI's
  1720 / 1723 handlers; one message where the MINI has two). With 2401 and then 1A04 the HMI starts: the GPU is set up and given command streams, and
  the cluster's state message 1400 changes from 01 to 03.
- **The record is coding**, sent by the function processor (sender 0x01AFE0AA in `5d42`): 109 bytes taken byte by byte (builder 0x01AD1A4E, a jump
  table of 109 cases) from the coding areas, then 0, 1, a status byte from RAM (meaning not known; 0 is sent) and 2. The coding is kept in RAM at
  0x0200EC54 (0x63B bytes, 15 areas); the table at 0x01B7B8DC holds the 15 area offsets (0, 0xA0, 0x19C, 0x21C, 0x26C, 0x368, 0x3E8, 0x428, 0x468,
  0x4E8, 0x588, 0x58F, 0x5A3, 0x5A8, 0x5B0), then the 15 area ids (0x3000, 0x3001, 0x3003 .. 0x37F1), then the **default block** (from 0x01B7B91C),
  which ends in 05 and seven FF bytes, the never-coded stamp as on the G30 High. The record bytes come from areas 0, 1, 2 and 4. The set-up builds the
  record from the default block with the firmware's own two routines in unicorn (`hmiemu/setup/g45_coding.py`, into `cfg.txt` in the work folder),
  and the run's stand-in sends it, then 1A04. All-zero records were used in early tests only.

### 3.4 What stopped the link after about 5 s

The link ran for a few seconds and then stood still with both sides waiting. The cause, found with the board's SPI and line logs: the cluster's
state machine **cancels a running transfer when it sees a request-line edge in states 2 or 3** (event 1; user 0x0059FC3E / 0x0059FC90: back to
state 0, the driver's cancel entry 0x00837242 resets the port and empties the FIFO). Such an edge came from timing: the stand-in answered from a
polled file (5 ms) and dropped the request line right after the acknowledge. After a cancel the cluster stays idle while the request line is still
up, and the stand-in waits for the next part: deadlock. What makes it work (all in the run now):
- the board's fast link mode and the gap after a ready change (`MINIDIG_LINKFAST`, `MINIDIG_LINKGAP=1.0:200000`), as for the G30 High;
- the stand-in uses the run's wake pipes (`link.kw`, `link.gw`) instead of polling;
- the stand-in **recovers**: when the cluster stops in the middle of a frame for 30 ms it drops the request line and starts over (`-R30`), and it
  asks for the next transaction after 50 ms of idle link (`-A50`). About one frame in seven is recovered this way; the link then runs for the whole run.

### 3.5 Safety messages: gear data and check-control data

Safety_HMI supervises two inputs from the function processor and reports failures to the application (link message 0067, failure word: bits 0x07
check-control data, 0x38 gear data; logged as "SAFETY_HMI FailureCbk: ... FAILURE"). Its gear check (Safety_HMI user 0x0002DA02) clears bit 0x20 when
data arrives, bit 0x08 when the CRC is right, bit 0x10 when the counter has changed.
- **Gear data, message 220B**: presence byte, then (in bit order) three 16-bit fields (0x01, 0x02, 0x04), three byte fields (0x08, 0x10, 0x20; the
  last is the **counter**) and the CRC (0x40). The application stores them at block +0xDC .. +0xE5 (the 16-bit fields with their bytes swapped) and
  checks the CRC: CRC-8 by table (Application_VAS 0x00A625F0, Safety_HMI 0x00033AB0), start value 0x23, over the nine stored field bytes.
- **Check-control data, message 2209**: presence byte; 0x01 one 16-bit field, 0x02 seven 16-bit fields, 0x04 a block of five 8-byte entries,
  0x08 / 0x10 / 0x20 one byte each (0x20 is taken as the counter), 0x40 the CRC: start value 0x42 over the 65 stored bytes (+0xEC .. +0x12C).
  Fields not sent stay zero and are still covered.
- Message 2208 (check-control messages) also carries a CRC ("Invalid CCM Data received (Wrong CRC)"); it is not sent by the stand-in.
- The stand-in sends 220B (all fields zero, counter running) and 2209 (counter and CRC) every 100 ms (`--g45-safety=crc8.bin`; the set-up takes the
  CRC table out of the image). The field meanings (which value is which gear) are not known; all zero shows no gear failure.

### 3.6 Vehicle state and the draw gate

- The HMI task draws only while bits 2 and 3 of the byte at 0x04C92EC0 are both set (0x005B7660): **1A04** sets bit 3, **1B6C** sets bit 2
  (2401 sets bit 0). 1B6C is also the **vehicle state** (data pool signal 0x52, the BMW "PWF" state): with 01 the HMI starts but the screen stays
  black; with **0A ("Fahren", driving)** it draws. The debug coding flag `ForceFahren` (byte +0x1C bit 4 of the debug coding flags) would write the
  same value (0x005B4CCC). Signal ids: message handlers write to the data pool through 0x001EA2A8 (signal id in r1); 1C00 .. 1C07 and 1915 feed
  further vehicle-state signals (0x73 .. 0x7B, 0xDD), unused so far.

## 4. GPU and display

The application draws with the same Vivante path as the MINI digital cluster; `vivrender.py` / `liverender.py` render the recorded stream. Two
display pictures are resolved: **368 x 480** (the centre display: model badge from the coding, battery lamp, consumption bar 0..15 l/100 km, range,
clock, outside temperature) and **800 x 480** (taken to be the HUD; black so far). About 390 draws in 70 s: the scene changes only on input. The
display controller uses IDMAC channels 23, 27 and 28 on both display interfaces (DI0, DI1).

## 5. The function processor

`5d42` on the `minikss` board (loaded at 0x01A50000, the G30 High's held registers): it runs a few hundred instructions and then waits at 0x01A521DC
for the byte at 0xB1180008 to read non-zero, after writing the key 0x5ECCB10C to 0xB0410008 (just before, it waited for the same byte to leave 1). The `minikss` board models the G30
clusters' Traveo-class MCU (peripherals at 0xB06xxxxx); the FCR4-type MCU of this unit (and of the MINI digital cluster) has a different peripheral
map, which the board does not have. **Next**: identify the MCU from its register map, read its manual, model the clock / system controller block
at 0xB0410000 and 0xB1180000 first.

## 6. Inputs

None in the run: no CAN (the function processor is not joined), no SOME/IP port yet (the graphics unit has the stack, VLAN 65 and an IPsec policy;
see [../SOMEIP.md](../SOMEIP.md)), no video.

## 7. HUD

The function processor has the HUD's function blocks and the graphics unit has HUD widgets by name; the run declares no HUD display.

## 8. State today and set-up

- `setup g-basis-g45 --psdz <folder>`: unpack `5d42`, `5d43`, `5d44`..`5d49`, lay out the RAM image with the three patches, the NAND image from `5d46`,
  the configuration record from the default coding (needs unicorn), boot loader table, boot stub, boot tags (12 steps).
- `setup` also takes the CRC table of the safety messages out of the image (`crc8.bin`; 13 steps in all).
- `run g-basis-g45`: the graphics unit on `minidig` (all GPIO1 pins wired, request line GPIO5 pin 30, fast link mode with the ready-pin gap) and the link
  stand-in in the function processor's place: coding record 2401, ready 1A04, vehicle state 1B6C = 0A, the safety messages every 100 ms, frame
  recovery. Pictures: `cluster` 368 x 480 and `hud` 800 x 480 (black).

## 9. Open

1. Vehicle inputs: speed, revs, fuel, gear and the other signals are link messages from the function processor (groups 19, 1B, 1C); their
   formats are not decoded, so the run has no CAN or signal port yet. The gear data fields' meanings (section 3.5).
2. The HUD picture (800 x 480) stays black.
3. Why the network stack (GHNet_VAS) does not offer `__ghs_TCPIPClientConnection` (section 3.1); then the network-wait patch can go.
4. The function processor's MCU model (section 5); with it the stand-in, the coding from the default block and the recovery could go.
5. Coding: the record is built from the never-coded default block; a coded unit (the stamp, as on the G30 High) is not tried.
