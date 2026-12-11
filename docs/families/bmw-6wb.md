# Family `bmw-6wb`: BMW 6WB full digital cluster

Both processors run the real firmware, joined by an emulated version of their link, and draw the
1280 x 480 cluster display and the 484 x 240 head-up display (HUD) frame. Speed, engine speed, gear and driving mode follow CAN.
Navigation texts, bars, pictures and polygons are drawn in both displays from head-unit calls, delivered through a stand-in MOST
interface chip. The coding of the unit is not set; a few values are held by hand (section 9). This is the F2x / F3x unit set; the F10 / F25 set (section 12) runs the same way, the F01 / F10 era set
(`KOMBI-L6BO`, section 13) and the Rolls-Royce set (`KOMBI-RRBO01`, section 14) are the same program family for another graphics chip (MIPS chip id 2D48); they draw their 960 x 160 display.

Terms: **FR** is the Fujitsu FR family of 32-bit microcontrollers (big-endian), the function processor here; the **graphics
unit** is a MIPS processor; **VxWorks** is the operating system of the graphics unit; the **GA** is its graphics accelerator;
**HUD terminal** is MOST function block 0x82, the head unit's way into the HUD; **INIC** is the MOST interface chip; **LUN** is the
logical unit number of a link channel; **ASIL** is the safety class the gear indicator's path is built to (strings of the firmware).

## 1. What the unit is

Logistic names `KOMBI-FPK_BO03` (F2x / F3x, Bosch; option 6WB; one hardware variant "with HUD") and `KOMBI-FPK_BO` (F10 / F25; the HUD of
that car is a separate control unit, `HUD-03`, see [hud-03.md](hud-03.md)). Fully digital: the whole instrument display is a 1280 x 480
panel drawn by the graphics unit; the HUD is drawn by the graphics unit too (its software carries a HUD driver, strings "HUDCom"
and "HUD-Driver not supported on CapricornM").

| processor | architecture | units (F2x/F3x `BO03`) | units (F10 `BO`) |
|---|---|---|---|
| function processor | Fujitsu FR, image at 0x40000 (640 KB) | `swfl_00003e5a` (application), `swfl_00003e5e` (configuration data at 0x120000) | `swfl_000016e5`, `16e7`, `16e9` |
| graphics unit | Toshiba "Capricorn" TX4961 / TX4966, MIPS, 64-bit core, little-endian; VxWorks 5.5 (Tornado 2.2); flash at 0xBF400000 | `swfl_00003e5b` (application, 0xBF400000), `3e5c` (CC data, 0xBEC00000), `3e5d` (graphics data, 0xBC000000) | `swfl_000016e6`, `16e8` |

The graphics unit reports its three software units 3E5B / 3E5C / 3E5D at version 004.000.002 and a flash layout 0xBC000000..
0xBFCFFFFF in 512 KB sectors. A fourth region (0xBFD80000) is read by the firmware but is no unit.
No MINI 6WB cluster exists in the data.

## 2. Files and unpacking

The FR flat image = 3e5a at 0x40000 + 3e5e at 0x120000. The three graphics units are unpacked separately and loaded at their own
addresses. The VxWorks image carries its standalone symbol table (17,244 names); a symbol file is made from it at set-up (the
table starts about 0x1500 into the file and the load address is 0x80001000) and names call logs and stack scans.

## 3. Graphics unit: memory map and devices (MIPS)

Start-up: the unit starts with a table of branches; entry 0xBF400000 leads to 0xBF4004B0. It sets the system-control registers,
copies 5.9 MB from 0x9F401500 to RAM at 0x80001000, continues there (VxWorks 5.5), clears 10 MB of bss, then programs the chip's
registers at 0xFF1Fxxxx. RAM: 128 MB at 0x80000000. Graphics memory 0x10000000..0x17FFFFFF (outside RAM, touched only by the GA);
mapped in one piece in the runner.

**What had to be modelled**, each found from the code:

- **Processor id.** The routine at 0x800011C8 (sysPridGet) reads PRId; the board support knows 0x2D30 and 0x2D48 ("CapricornM") and
  silently skips all hardware set-up for anything else. The runner returns 0x2D30.
- **Chip registers** at 0xFF1Fxxxx and 0xFF0Fxxxx are reached through the processor's TLB, which the firmware clears at 0x80001220
  and expects to work anyway. The runner writes one fixed entry (0xFF000000..0xFFFFFFFF, one 16 MB page, identity) with a few
  instructions of its own, again after every clear (hook at 0x8000124C).
- **Interrupts.** The emulator has no interrupt input for MIPS and gives no access to Cause or EPC. The runner enters an
  interrupt with a stub at 0x9B000000 (sets EPC and Status.EXL, jumps to 0x80000180) and redirects the kernel's five `mfc0 rt, Cause`
  (at 0x80005720, 0x8000A2F0, 0x8000CD44, 0x8000D024, 0x8000D584) to a cell it owns. The interrupt controller: level bytes at
  0xFF1FD400 + 8 * (n >> 2) + (n & 3), 0xFF1FD500 = source being served shifted left by 2, 0xFF1FD518 / 0xFF1FD508 / 0xFF1FD510 =
  hold, clear edge, end. VxWorks vector = source + 0x48. Do not look for interrupts at a block that starts a page (section 11).
- **Clocks.** The system clock is the processor's own timer (IP7), set to 60 Hz. The auxiliary clock is the timer at 0xFF1FCD80
  (source 5), set to 1000 Hz; it drives the 10 ms alarms of the MOST stack, the link task, the supervisor and the application tasks.
  Delays are busy loops on the Count register (0x800011BC). A free-running counter at 0xFF1FCB78 is modelled.
- **Serial ports** 0xFF1FE900 and 0xFF1FEA00 (sources 0x3C.. and 0x3F..; the first of each three is transmit, the second receive):
  port 0 is the console with the VxWorks shell, port 1 says "WDB READY".
- **Graphics accelerator** at 0xFF1FC000 (the GA, not a NAND controller): `i32GA_Reset` (0x801DC1E0) sets bit 0 and waits for it to
  clear (else a fatal error in gal_graphics_accelerator.c); a wait for status 0xFF1FC018 bit 3 with interrupt source 17 (vector 0x164,
  handler 0x800D5788). A list is started by writing its address to 0xFF1FC008 after +0x10 = 0. **A list must take time**: the model
  keeps status bit 3 clear for a number of blocks (default 2000) and then raises the interrupt (source 17, enabled by +0x28 bit 3,
  acknowledged at +0x20). If it says "finished" at once, the task GA_Task never sleeps and with some timings reads a record that is
  still being written ("unknown command", then the task watch resets the unit).
- **Media processor** ("MeP", Toshiba's media processor core inside the Capricorn) at 0xFF006000: rings at 0x03800080 / 0x03804000
  written to +0x80 / +0x88, status +0x78 bit 12, an event enabled with +0x70 = 4, interrupt source 121 (vector 0x304, handler
  0x800D1A20, acknowledge +0x40 = 1). It runs its own code ("tgl", loaded at 0x03800000) to fill polygons; the runner does not run
  that code but carries out the lists (section 6.4).
- **Display controllers**, one per block: 0xFF1F0000 (cluster, frame address 0x12C52A80, 1280 x 480) and 0xFF0F0000 (HUD, frame address
  0x12977630, 480 x 240, stride 484). Registers: +0x10 address, +0x68 stride, +0x90 position (porches 0x72 / 0x48), +0xB8 size. Vertical
  sync: byte +0x140, bit 2 = interrupt enabled, bit 6 = happened (written 1 = taken), sources 15 and 122 (vectors 57 and 0xC2); the draw
  loop waits for it. A second window of controller 0 at +0x30 (address 0x129E8D58), +0x70 stride 0xC6, +0x98 position (0x41A, 0x1BD),
  +0xC0 size 198 x 46 is the gear indicator's own layer (section 7.4). A check unit ("APC") at 0xFF1F0303: bit 7 on, +0x308..
  rectangle, +0x310 a 22-bit result, +0x144 bit 0 interrupt on, bit 4 measured; interrupt source 6, vector 138.
- **DMA controller** at 0xFF1FD000 + 0x40 * (8 * unit + channel): +0x08 source, +0x10 destination, +0x18 count (26 bits, bytes), +0x31
  bit 0 start, +0x38 bit 5 done; source number 0x22 + 4 * unit + channel. The bitmap cache loader (gal_run_cache_load) copies each
  bitmap from the graphics flash into RAM with it and waits for the interrupt.
- **CAN controller** at 0xFF1FD800 (driver `can_Driver*`; interrupt source 49): the graphics unit receives 3FD (mailbox 29,
  `can_Driver_DT_DISP_GRDT`) and 0F3 (mailbox 30, `can_Driver_DISP_RPM_PT`) itself, for the gear indicator's safety path. A message goes
  to the mailbox the firmware set up for its identifier: 16 bits at mailbox + 2 = identifier shifted left by 2, +8 length, +0x10 and
  +0x18 data, +0x430 pending, +0x488 receive flags.
- **MediaLB controller** at 0xFF1FEC00 (section 8.1).
- Link hardware (section 4).

**Long branch-free runs.** `ArhHw_FillConfiguration` has 752 instructions without a branch; the emulator dies translating it (a null
pointer inside its code generator). The runner carries out such runs itself: a block ending at a page boundary with 300 or more
branch-free instructions behind it, up to the first branch.

**Task watch.** `errhdl_alive` (three slots) resets the unit when the draw loop does not report within 60 ticks ("Task Alive Counter
Timed Out - GSS Reset is requested"): the sign that one of the devices above is missing.

State reached after start-up: tasks tRootTask, tExcTask, tLogTask, tShell, tWdbTask, ipcProt, ipcCtrl, tKeepAlive, tErrWriter,
tTaskWatch, tCANcheck, ASIL_CRC, tPrfSend, LogTask, tAdvLogTask, tIdle; then, with the GA and MeP answered, about 50 tasks: GA_Task,
MeP_Task, Font_Task, Cache_Task, Alloc_Task, DrawCtrl, tWarRTE, war_01, Fontswitch, L4C_transmit / receive / tHandler, tHreTrigDrv
(HUD driver), tNetSupV, tMSrvProt, tMSrvHigh, tMostProt, tMostHigh, tMost, tMostIpc, tMostTrc, tFblock1..3, tFBlockE, tComDiag,
tRBDMng, MostNS, tCsmTask, tDcmTimer, tDcmState, tSncStarter, GSS_MGR, IPC_task, MAC_Task, APPLTASK1..3.

## 4. Function processor and the link

### 4.1 FR side (3e5a + 3e5e)

Entry 0x40400, timer vector 34 at first. Needed:

- **Boot ROM stand-in** (as the other FR families).
- **Free-running timer 0**: count at 0x1F0, overflow flag bit 6 of 0x1F3, vector 40. All its delays are measured on it.
- **Two SPI memories on USART 50** (clocked master, receive interrupt vector 58), chip selects from the pin table at 0x12BE78..: port 0x00
  bit 2 and port 0x16 bit 5. Without them the start-up sits in a synchronous "wait for the memory job" loop (0x58B3E to 0x75728). They
  behave as 25-series EEPROMs (a write stores the byte as given and drops the write-enable latch; several devices may share a
  channel). With them it reads and initialises both; the kernel schedules tasks (tick = vector 67, dispatcher = vector 66); CAN
  transmission starts: 1B3, 2C5, 2CA, 2F7, 2F8, 328, 330, 393, 439, 5E0, 7DE.
- A 56 % hot spot: a counted delay loop in RAM at 0x30004 (`ADD2 #-1,R4; CMP #0,R4; BEQ; BRA`), found by its bytes and carried out at
  once, up to the next device poll (every 256 ticks).
- CAN receive objects: 0A5 0D7 0D9 0F3 12F 163 199 19A 1A1 1EE 289 297 2A7 2BB 30B 30C 30D 31C 327 329 33B 34D 36E 36F 3AD 3FD, and
  four that take everything.
- Kernel tick is vector 67 (0xC8322) and vector 66 (0xC82C8) is the dispatcher, not a serial port.

### 4.2 The link's hardware

Two one-way clocked serial lines between the processors, with two handshake lines. The graphics unit is the **master**.

- **FR end**: USART 50 as clocked master (SMR 83; also used for the SPI memories), USART 68 as clocked slave with FIFO and DMA channel 2
  (SMR B1). The select line from the graphics unit is **external interrupt 13** (vector 29, port 0x16 bit 2, both edges, callback
  0x965DA, state machine 0x961B8, state byte 0x37D84, table 0x12BD3C). On select it resets the FIFO of USART 68, writes its 16-byte
  block to 0x6B and pulses **port 0x17 bit 5 = the request line**. The other side's block arrives in the same FIFO; the driver wants the
  receive interrupt on vector 68, then calls 0x96602 (reads 16 bytes with 0x9CB64; count at 0x6E). It loads a chunk before the edge
  that announces it (0x966D6 / 0x96602: FIFO first, then port 17).
- **Graphics end**: `ipcControlTask` (0x800D96F8) and `ipcProtectionTask`. Serial block at 0xFF1FE800 (+0x10, +0x28, +0x30; the 16-byte
  block goes to 0xFF1FE830 and the answer is read from the same register; level at +0x40, status 0xFF1FE828 bit 19; a second block at
  0xFF1FE880). Request line read: port 0xFF1FF83A, bit 5 = bit 21 of the word at 0xFF1FF838 (edge source 4 handled by `ipcHdsIsr`).
  Select line driven: 0xFF1FF842 bit 3 = bit 19 of the word at 0xFF1FF840. Transfer clock from a one-shot timer at 0xFF1FCA00..
  (period 0xFF1FCA18, start 0xFF1FCA00 = 0x0D, count 0xFF1FCA38, source 21 to `ipcClkIsr`).

### 4.3 Transfer rule

A transfer: the graphics unit raises select, starts the clock timer, waits for the request line, then writes its 16-byte block and
reads the answer. In detail, after watching the bytes:

- A chunk of up to 16 bytes (the FIFO depth) crosses in each direction at **every edge** of the request line, rising and falling; four
  chunks make a **64-byte block** whose last byte is a check byte (0x3D for the idle block); then each side sends a one-byte
  acknowledgement: **D0 = block taken**, **E1 = check byte wrong** (checksum over 63 bytes, complemented); then the select line drops.
  The edge after the acknowledge carries no chunk.
- With data waiting, the FR side loads chunk 1 and raises the request **before** it is selected; that chunk stays. A chunk is dropped
  only when the request is taken back while the select is released (a cycle given up).
- The graphics unit's request-line interrupt (source 4) is **edge selective**: the level byte at 0xFF1FD408 holds 0x65 = rising or 0x45 =
  falling, and `ipcHdsIsr` swaps them at every interrupt (event 4 / 5). An edge of the other polarity is no interrupt. Firing on every
  edge throws the state machine out of step.
- The bridge reports the select line only when it changes, and at connect sends the line as it stands, not its history.
- The graphics unit's transfer clock timer is stretched (factor 3) because the bridge steps once a millisecond, slower than the real
  handshake. Timing: the graphics unit boots too slowly for the other side's patience (it must report "started" within 700 counts of
  5 per cycle), so the bridge starts at the unit's first use of the select line, the unit runs 8 times faster against its timers, the
  step is an eighth of a millisecond (6250 FR ticks per 150 times 8 graphics blocks), and the Count register advances by 500 a read
  instead of 20000 (the protection task measures with it). Running one step apart ("lag") breaks the link; a coarser step breaks it too
  (1/4 ms: 145 blocks; 1/2 ms: 1691 blocks and no gain).

### 4.4 Block contents

Block byte 0 = number of payload bytes (0 = idle; the idle block is `00` then `FF` fill), then packets: length, **LUN**, CID with bit 7 =
last packet of a message, data. `ipcParseRecBuf` (0x800D88B0) parses; receivers are registered per LUN (`ipcRegisterLun`,
`ipcRegisterCid`: `ipcCsmLunCB`, `ipcDiagLunCB`, the L4C layer, `GSSManager_ipcCallback`).

FR channel table at 0x12BABC (entries of 12 bytes: LUN, number of CIDs, handler, CID table):

| LUN | CIDs | what |
|---|---|---|
| 01 | 37 | |
| 05 | 2 | diagnosis: the graphics unit reports its three software units and its flash layout |
| 07 | 17 | the unit manager |
| 0A | 3 | |
| 11 | 2 x 236 bytes | frames `BA BE 00 <len> <id> <data>`, the bulk of the traffic both ways |
| 04 | | the graphics unit's "GSSreq": no receiver on the FR side |

**Manager handshake on LUN 07** (graphics unit: `GSSManager_Send...`; FR: handler 0x93F66, sender 0x94172(lun, cid, last, length,
data)): unit message 01 (started) -> FR 0B (repeated) -> unit 14 + 4 bytes (RTE version) -> FR 15 01 -> unit 16 (RTE ready) -> FR 0A
-> unit 00 03 E8 (ready, alive period 1000) and 04 -> FR 12; from then the unit sends 02 (alive) about every 0.1 s. The FR side
re-arms a counter of 8 cycles at every finished block (0x795C4) and gives the unit up when it runs out (0x793D4 to 0x796BA).

**Link item tables** (FR 0x133344, graphics 0x80263F30 minus 0x10; 20 bytes a message: number, length, flag, pack, handler) name every
message through the graphics unit's symbols. Items on the FR side: read by `86220(item, element, buffer)`; the table at 0x12C908 has 8
bytes an item (pointer to its elements of 12 bytes, number of its first status bit); the answer's bits come from three bit fields (0x36BB4:
1 = never received, 0x36B6E: 2, 0x36B28: 4). Generated stubs (0xB29EC..) pass each signal to the graphics unit as well
(`7E83E(item, value)`), which is why the graphics unit's digital values work by themselves. Tool: a decoder of the FR runner's
log prints the packets.

## 5. Storage and coding

The two SPI memories (section 4.1) hold the unit's storage; blank, the firmware's defaults apply. Coding: the unit "comes up with the
hybrid dial READY / OFF" and several functions need values from coding or production data that PSdZ does not contain. Known
dependencies on stored state:

- **Tachometer enable**: bit 0 of RAM 0x31F84 is set by 0x6A9AC whenever 0x424CA() is not 2. 0x424CA returns the state at 0x37614 of a
  core state machine (0x42240..0x42440, 0x428BA: it reads a 7-byte field of the data block at 0x282C0 and waits for 0x37618 = 2). With
  blank memories it goes 0 to 1 and stays: the needle stays on READY. What moves it to 2 (coding or production data, probably) is
  open; **holding 0x31F84 = 0** is the stand-in used in every run.
- **Gear display type**: three bits in the block at 0x2837C that [0x31F78] points to: byte 1 bits 7..6 (to record byte 6), byte 0x0E bit 7
  (to byte 7) and bit 6 (to byte 8). The unit has 0x3D and 0x70 there blank: type 2 = shift recommendation, graphics unit mode 3. With byte
  1 = 0x7D and byte 0x0E = 0x30 the type is 0 (mode 2) and the lever position of CAN 3FD is drawn. With byte 1 = 0x7D alone (type 1, mode 4)
  the shift recommendation stays. Which coding option these bits are was not looked up: they are held in RAM, not coded.
- **Navigation names**: byte 15 of coding block 3000, read by `HMI_Navi_C_CDBus_Blk3000` (1 = NBT head unit; 0 in the emulated unit)
  decides the name set (section 8.3).

## 6. How the picture is made

### 6.1 The graphics accelerator's lists

A list is 8-byte entries: u32 value, u16 register, u16 operation. Operation 0x0101 = set register `rr` (0101 00rr), 0x01FF = end. Names
are those of the unit's driver (`vBlit_...`, `vRotate...`, `vTransf_...`).

| operation | routine | seen |
|---|---|---|
| 1100 / 1101 | OverwriteCLUT / BlendCLUT | |
| 1102, 1104 / 1103, 1107 | OverwriteRGB / BlendRGB (surface to surface) | 1104 value 9 or D; 1107 value 25 |
| 1106 / 1105, 1108, 110A / 110B, 110C / 110D | Overwrite / Blend RLEI24, RLEI8, RLEI16, RLEI32 | 110D unpacks the HUD terminal's bitmaps |
| 110E / 110F | OverwriteRLEI24A / BlendRLEI24A (run-length bitmap) | value D / 25, 761 |
| 1110, 1112, 1114 / 1113, 1117 | OverwriteFill CLUT, RGB / BlendFill RGB, RGBA | 1114 value 0 or 4; 1117 = a fill laid over what is there (bargraph level) |
| 3100 / 3101 | RotateBlend / Rotate | value 3 |
| 4100 / 4101 | Transf (warp through a table) | value 1 |
| 0102, 0103, 0104, 0105 | SyncList, SetUserInt, ConfigureGDC0, ConfigureGDC1 | |

Registers: 0 = destination address again; 1 / 2 = width and height actually written (clip window, from the top left); 3 / 4 / 5 destination
format, address, stride (pixels); 6 / 7 width and height of the picture; 8 / 9 / A source format, address, stride; D / F source and
destination alpha; E / 10 source and destination transparency; 11 fill colour (32 bit); 12 (16 bit); 13 index; 14 fading; 15 blend set-up.
Surfaces (format 0) are 32 bits a pixel, R G B A from the top byte down. **Rotation**: 2 = clip (w-1, h-1), 5 = (height, stride) of the
destination, C..F = the matrix from destination to source, 22 bits signed with 16 of fraction (u = C dx + D dy, v = F dx + E dy), 10..13 = the
four corners of the destination quad in 12.4. **Warp**: D / E / F = table address, width, height; one u32 per destination pixel = source x and
y in 12.4 (x in the top half), 0xFFFFFFFF = nothing. **The warp (4101) works on parts**: registers 1 and 2 are the part done, E and F the table's
width and height; the HUD has two pages in turn and the firmware copies what changed from one to the other (1104 with a part); the runner
warps only the part. The HUD plane (484 x 240) goes through it into the frame the HUD's display controller shows (0xFF0F0010, +0x68 stride,
+0xB8 size).

**Bitmaps ("RLEI24A")** are run-length coded with three bytes a pixel: a count byte with bit 7 set = that many times the next pixel, without = that
many pixels follow, 00 = end. The 24 bits are 6 each of red, green, blue and alpha, alpha lowest (read as alpha + RGB565 the dial gradients come
out as colour noise and the scale digits teal). A needle is one bitmap 105 x 335 (tip, shaft, black hub with its ring, short tail), drawn as two
rotated quads.

**Blending is done with 6 bits a channel.** The accelerator mixes at 6 bits (alpha 16 of 63 on 5, 6, 6 gives 19, 20, 20) and writes the result
widened to 8 bits by repeating the top bits. A renderer that mixes at 8 bits gives a different anti-aliased edge pixel (77, 81, 81 against 80, 83,
83), and that matters: the gear indicator's checksum (section 7.4) depends on exact pixels.

### 6.2 Surfaces and displays

Surfaces cleared at start-up: 1280 x 480 four times (the display's two buffer pairs), 640 and 488 wide ones, and about a hundred small
ones (the widget caches); destinations in graphics memory. Display 0: the plane 1280 x 480 at 0x12C52A80 (and a second at 0x129FAA58) plus the second
window; display 1: the HUD frame 484 x 240 (stride 0x1E4) at 0x12977630, its source plane before the warp ("flat") at 0x140415F0. The renderer
writes both pages of the plane, the HUD frame, the HUD plane before the warp, and the second window as separate frames, and blends the second window
over the cluster picture.

### 6.3 Rotating needles, tachometer, speedometer

At 120 km/h the needle goes to 120 and the numbers 100, 120 and 140 are enlarged, with "120 km/h" shown. With the engine speed fed, the tachometer
shows it. The firmware shows "51 km/h" for a speed of 51 from CAN 1A1.

### 6.4 Polygons

A filled polygon (HUD terminal kind 2) goes to the media processor: a list of words from the drawing library (`DLBStart`..`DLBFlush`): `16000000,
address, width << 16 | height, format` (the target), `14000000, 0, size` (clip), `..., 00010101, colour` (alpha, red, green, blue), one `09000000, x1,
y1, x2, y2` per edge in sixteenths of a pixel (the closing edge is left out), `02010101` (end). The runner carries such lists out itself at
`DLBFlush` (even-odd fill at pixel centres, no smoothing, 32-bit pixels). The media processor's own code is not run.

## 7. Vehicle signals (CAN)

The CAN layer on the FR side stores each signal in a buffer (0F3's group at 0x3643E, 0A5's at 0x36436..0x36443); components read them through
`86220(component, port, destination)` and thin wrappers (0x9B010 for component 0x7F port 4).

### 7.1 Speed

CAN **1A1**: bytes 2..3 little endian = km/h times 64 (for 120 km/h: 0x1E00). It goes through the FR side to the graphics unit. A drive file for
120 km/h puts the needle on 120.

### 7.2 Engine speed

CAN **0F3**, bits 12..23 (the high four bits of byte 1 and byte 2), 10 per minute a count, 0xFFF = not valid; byte 0 is the CRC (data
identifier A6) and the low four bits of byte 1 the alive counter, as in the MINI firmware. 0A5 is received too, but its engine speed (bytes 5-6)
is not taken: the unit keeps a 16-bit value from bits 12..27 and six bits of byte 0 and 1. The **tachometer component** is at 0xB7B4C: it runs
only when 0x8A7BC() = 1 (a state word) **and bit 0 of 0x31F84 is clear**; then value shifted right by 4 is the engine speed (0x8A6B6), written
with 0x9A14C(0xAF, ...) and sent to the graphics unit as the needle angle (`HmiTachoMeter_SetTachoAngle`; SetRpm is not used). An example
value: engine speed 2500 per minute gives 0x0FA.

### 7.3 Gear and driving mode: CAN 3FD, 0F3, 3A7

- **3FD** (data identifier 39, alive counter in byte 1): byte 2 = lever position: 0x20 P, 0x40 R, 0x60 N, 0x80 D, 0x81 DS. The graphics
  unit takes byte 1 >> 4, byte 2 >> 5 and byte 2 & 7 from it for its cross-check.
- **0F3** gear fields: (byte 3 >> 4) & 3, byte 3 & 0x0F, byte 5 & 0x3F.
- **3A7** byte 4, low four bits = **driving mode**: 0 and 3 comfort design; 2 a small change in the lower middle; **4 SPORT** (red design, large
  digital speed, the label under the tachometer); **5 SPORT+**; 6 the sport design with "DSC OFF"; **7 ECO PRO+** (blue design; the tachometer
  becomes a CHARGE / POWER dial). No coding was touched. On the graphics unit the value arrives as link message 0x6D (SU_SW_DRDY, two 4-bit
  fields and a 2 + 6 bit byte) in `HMI_FES_C_Can_DrDy`. Item 82 on the FR side is the chassis unit's group (elements go to the graphics unit as
  link messages 0x68..0x77: V_VEH .. DISP_CC_PMA); element 5 = the driving-mode switch (SU_SW_DRDY) from CAN 3A7. Without 3A7 on the bus the
  read answers "never received" and the gear key falls back to 0.

### 7.4 The gear indicator's safety loop

The gear indicator is a window of its own (second window of display controller 0, 198 x 46; with nothing engaged one box 58 x 28 of colour
0x040404 at 1006, 381 inside the tachometer, above the consumption scale). The display's check unit is set to exactly that rectangle (0xFF1F0308 =
0x1C5 line, +0x30A = 0x460 column, +0x30C = 0x1C high, +0x30E = 0x3A wide, porches included; the HUD's unit 0xFF0F0308.. = 0x50, 0x100, 0x255
x 0x127). Chain:

1. The check unit measures the rectangle (result 22 bits at +0x310); its interrupt handler (0x80097890) adds a CRC-16 over `ASIL_Gear_SetNbrPixels`
   (2) pixels of the gear layer's visible page (table of offsets at 0x805C0B88) in the top half, and a task sends the 32 bits ("IndigoHashValue",
   0xFAB4, a counter) to the FR side as link message 0x86.
2. On the FR side the value is item A1; 0xAF84C counts its arrivals, 0xAFB76 puts it into the input record (+0x14, bit 7 of +0x18) and
   0xAFE0C looks it up in a table at 0x131488: 311 entries of 20 bytes sorted by a key (the gear picture: frame, number, position, program),
   each with four allowed values (the four colour schemes). Key 0 = nothing drawn; key 1 = the empty box the graphics unit shows by itself at start.
3. The FR state machine (object at [0x12A440] = 0x2E8FC, state in byte 0x1D, jump table 0x12A468: 1 = output 0xFFFFFFFF, 2 = 0xEEEEEEEE, 3 and 6 =
   flag cleared, 4 = the real computation 0x7A72A which sets the flag, 5 = 0x7AC1C) leaves state 1 only when the lookup agrees. The item
   "GearData" (link message 0xE0, 10 bytes) is written at 0xAF7EA every 8 ms, only when bit 5 of the output record's byte 0x16 is set.
4. The two pixels the firmware takes are (86, 29) and (110, 30) of the gear layer (offsets 0x5B10 and 0x5E88 into the layer's page; CRC-16
   with the table at 0x8027F278 over bytes 1..3 of each). The second is an anti-aliased edge of a digit: the car's table needs 77, 81, 81
   there; 8-bit mixing gives 80, 83, 83.
5. **Only half the checksum is checked in the emulation.** The "result" half (e.g. 0x01D8 for the empty box; 0x44EF, 0x537A, 0x55F6 for
   three pictures) is the check unit's own measure; no sum over any rectangle of the layer gives the table's values, so its rule is not known.
   The emulator's check unit answers 0 while the layer is empty and 0x1D8 otherwise, and the FR side compares only the upper 16 bits
   (hook at 0xAFE54). The CRC half alone does not pick a table entry (93 of 145 CRC values belong to several entries). The CRC half is right
   for 0F3 byte 5 = 05, 06, 07 (0x88AA, 0x8D36, 0xC103) and for P R N D (0x7282); for byte 5 = 09 it is 0x8721 where the table has 0x4DA2, so one
   edge pixel is still not exact.
6. **This only works when the pictures are really drawn**: without pictures the runner skips the drawing, the firmware's CRC of the layer is 0
   and the loop stays open. Gear runs need pictures on.

The graphics unit's CAN cross-check (task at 0x800DAE80, mode from `ASIL_Gear_GetGearMode` at 0x804D0058): the CAN callbacks pass 3FD on in
modes 2 and 4 and 0F3 in modes 0, 1, 3, 4. In mode 3 only 0F3 is looked at and the three values must be one of: 0 / 0 / (0..13 but not 3);
(1 or 2) / (1..9) / (5..13); 0 / 0x0E / (0 or 4). Anything else: DTC 47 and `ASIL_Gear_Blackout`. 0F3 with byte 3 = 0x13 and byte 5 = 0x05 passes.

**The picture's key** (FR 0x79EEC): 0x79CE0 takes the display type from bytes 6..8 of the input record; the type 2 builder 0x79DAC makes key =
0x01000000 | (byte 0x11 & 0x0F) << 20 | (byte 0x10 & 3) << 18 | (byte 0x0C & 0x3F) << 12 from the three gear fields of 0F3, but only when validity
bits 6 and 4 of byte 0x12 are set. Bit 4 needs three items read without error (0xAFCCC): 0x7F (the 0F3 fields), 0x10A, and 82 element 5 from 3A7.
With 3A7 present (all zeros), 0F3 byte 3 = 0x13 and byte 5 = 0x05, the key is 0x01345000 and the graphics unit draws the shift recommendation
"1 > 3" under the tachometer.

## 8. MOST and the HUD terminal

### 8.1 The stack and the INIC stand-in

The graphics unit carries the MOST stack (MOST NetServices over an INIC; K2L's application layer: `tMost`, `MAC_*`, `NHI_*`, `NWS_*`).
"MOST Abstraction Code: Input is passive for at least 50ms!" only means tMost's event queue is empty; the stack had stopped at "cannot lock MLB".

**MediaLB controller** at 0xFF1FEC00: +00 control (bit 26 = locked, waited for), +0x18 enables, +0x60 pending per channel (left 0, so the driver
polls from tMost's 10 ms alarm), +0x08 taken. Four channels of 0x20 bytes from +0x80 (set up through +0xE00..+0xE18): control receive (+0x80),
control transmit (+0xA0), packet receive (+0xC0), packet transmit (+0xE0). Per channel +00 set-up (transmit: bit 19 cleared at the start of a
message, set when complete), +08 status (receive: bit 31 = nothing there, bit 9 = first word of a message, bit 8 = error; transmit: bit 30 =
full), +0x10 receive data, +0x18 transmit data. Words are little-endian, four message bytes each, the first byte lowest.

**Port messages**: `length u16 (high byte first, without itself)`, `header length u8`, `FPH`, header, body. FPH = FIFO << 3 | type << 1 | bit
0; FIFO 0 = MOST control messages, 1 = packet data, 2 = INIC control, 3 = all; type 0 = command (0xC0 = synchronise, 0x02 = say the status
again), 1 = status, 2 = data. Status byte: bit 7 = synchronised, bit 6 = room for a message, bits 5..2 a code (04 taken; D0 answers the synchronise
command, 44 acknowledges a data message; the firmware acknowledges each of the INIC's data messages with 44 too, about one per 10 ms alarm).

- **INIC control message** (FIFO 2, header length 1): body = `function << 4 | operation` (u16), `length u16`, data. Operations 0 set, 1 get, 2 set and
  get, 0xC status, 0xF error. Functions (table 0x802F4020 with the handlers): 200 version, 202 timer, 300 state towards the application (0
  protected, 1 half, 2 attached), 303 304 306 308 30A 30B, 400..415 sockets and bandwidth (40E), 500 start-up, 501 shutdown, 502 device mode, 503
  network state (3 = on), 506 lock, 508, 509, 50A (configuration state: state, an address u16, a byte), 50C, 50D, 50E, 50F, 510, 511, 512, E00
  memory, E10, E13, E14.
- **MOST control message** (FIFO 0): FPH bit 0 = a byte SCF0 follows; SCF0 bit 0 = a byte SCF1 follows, bit 7 = 4 more bytes, bit 6 = 1 more; SCF1
  bit 7 = a type byte, bit 6 = an address u16 (received: the source; default 1 = the INIC itself), bit 4 = FBlock and instance. Body =
  `function << 4 | operation`, `length u16` (top 4 bits a telegram id), data. The firmware sends with header `04, target u16, fblock, instance` (length
  5), or `05 01 10 fblock instance` to the INIC's own NetBlock (functions 3 node address, 4 group address, 5 able to wake, 7 retry parameters).

**What the firmware wants from the INIC before it attaches.** After the synchronise it gets 300, sets it to 1, checks the version (accepted: OS81050,
hardware 03 or 04, firmware 1.16.7 or 1.16.8; a version status of 20 bytes), sets memory, retries, segmentation, and waits until all of these have
been reported (mask 0x8064235C against 0x8064238C = 0x7DFFFF): 200, 30A, 304, 30B, 306, 303, 502, 503, 506, 508, 50A, 50E, 50F, 510, 40E (five bytes,
the second = the boundary, 0 is refused later), 407, 40F, and NetBlock 3, 4, 5, 7. Then it sets 300 to 2. Sent as a burst they overrun its buffers (the
last ones are lost), so the stand-in sends one and waits for the acknowledge. The firmware keeps the INIC's timer (202, set-and-get with milliseconds;
the result is due after that time) and asks 50D (coding errors).

**Network on.** With 300 = 2: 506 = 01 and 503 = 03 give `Com_project_OnNetOn`, `NHI_OnNetOn`, `MAC_OnNetOn`; 50A = 01 plus an address makes it send
NetBlock.FBlockIDs.Status there; the network master's Configuration.Status(OK) (FBlock 02, function A00, data 01) gives `MAC_OnConfigOk`, after
which it asks the master's central registry (A01, every 0.5 s) for FBlocks 05, 52, CA, CD/01, D1/02, DF/01, E1. A FktIDs get on the kombi HUD terminal
(82/02) from 0x0100 is answered with the function list: 000 003 200 202 203 206 20E 20F 210 212 215 216 218 21A 21B 221 226 228 229 22A 22B 22C 247
248 300 301 C03 C0A (82/00's list has C01 where 82/02's has C03). So messages from a stand-in head unit reach the application and are answered.

### 8.2 The HUD terminal calls

MOST messages for FBlock 82 reach `HudTerminal_ProcessMostMessage`; the generated `CHUD_Terminal_*` stubs put them into the HMI's queue
(`HmiMostIf_SetData`) and `HmiNaviInput_SetMOSTData` / `HmiNaviFormat_FormatMostInput` (0x80179EF8) handle them by function: 200, 201, 203, 204, 20E,
210, 218, 219, 21B, 21C, 21D, 21E, 220, 226, 227, 229, 22B, C04..C09, and 52/CFF and 52/276 of the navigation. By the stubs' order **200 is
CreateInstance, 201 GetInstanceID, and 203 ReleaseInstance** (the navigation's first call, 203 with `0000`, releases everything). First calls from
0x0100 to 82/02 and 82/00 once the network is configured: 247 get gives error 05; 300 get error 04; C0A get and 202 error 03; 203 with operation 2
error 04.

**Answers go by the packet channel.** Every result (operation D) is sent with `HMIMostWrapper_MOSTAsyncChannelSendMessage`: MOST High over the
asynchronous channel, through the packetizer, to the device whose call came last (0x804E63B8). Without a packet connection `PacketSendMsg` finds no
connection and the answer is dropped; the call itself is carried out (it looks like "no answer"). A real head unit sends its calls over MOST High as
well, and the cluster opens the connection back (`PacketRxTryOpenBackCon`). The INIC stand-in completes that route with `MIPS_INIC_MHP=1` (section 8.8);
without it the answers can be read at the call (0x80256478, developer switch `--log-call 80256478:x`).

**Layouts found in the handlers.**

- CreateInstance: `index u16, u8, u8, string`; the string starts with its coding byte (01 = 8 bit, otherwise 16 bit) and ends with 0; the answer is
  `index u16, 00, handle`. The handle is fixed by the name (0x8017AA58): TopFrame 01, ComingStreet 02, Distance 03, Unit 04, 1./2.GuidingIcon 05 06,
  1./2.DecreasingArrow 07 08, 1./2.LaneGuidance 09 0A, TopFrame2 0B, Distance2 0C, Unit2 0D, 1./2.GuidingIcon2 0E 0F, TopFrame3 10, Distance3 11, Unit3
  12, 1./2.JunctionView 13 14, Bargraph3 15, Bargraph 16 (the same numbers the MINI F54 gives). A second name set is used when the byte at 0x80A39714
  is not 0 (section 8.3).
- AnimationSetGuidingStep (C07): `u16, u16, step` (the step is the fifth byte).
- ImageAddPolygon (21D): `handle u16, two bytes, kind, number of points, then x and y of each as 16 bits`. **The fifth byte is the kind, not an
  item index**: 2 = filled polygon (stored as draw mode 1), 3 = a third kind (mode 2), anything else = lines, stored as mode 0, which the drawing
  refuses ("unknown item type 0"). Lane guidance (09 0A) is moved up by 116 lines, 0x23 0x24 by 72.
- ImageAddBitmap (C05): `handle u16, x u16, y u16, format, segment number, number of segments, one byte`, then the data (0x8017E268). Format 0x81:
  the first segment's data starts with `width u16, height u16`; format 01: the picture has the surface's own size. Segment 1 starts the picture over,
  every segment is appended (up to 135,540 bytes), and the picture is drawn when the segment number reaches the number of segments. Only handles with
  a bitmap slot take it: 13, 14 (junction view; where and how large the picture may be is section 8.7), 18, 19, 27, 28, 2C, 2D; others are ignored. Each segment is answered
  on the **control** channel: `handle, 00, segment number` (an unknown format: error 06 04). The data is run-length coded, four bytes a pixel (alpha,
  blue, green, red; alpha 0 = nothing): a count byte with bit 7 = that many times the next pixel, without = that many pixels follow, 0 = end; the GA
  unpacks it itself (operation 110D). **The MOST stack takes control messages of 258 bytes and not of 1732**, so a picture is cut into C05 segments of
  200 bytes.
- ImageGetSize (C04, `handle` with or without a following `01`: both forms give the same answer) answers `handle u16, width u16, height u16`; every size of the first name set is in section 8.7.
- ImageSetFillColor (21B) and ImageSetLineColor (218) take an index 0..11 (larger = 10); a table at 0x803B7C50 (three colour tables by a configuration
  value, day and night) turns it into one of 16 colours at 0x8033EA90: 0 black, 1 6894FC, 2 5874AC, 3 70788C, 4 C0C0C0, 5 9C9C9C, 6 2C2C2C, 7 BCBCBC,
  8 B8FC00, 9 and C FC4400, A C43800, B FC0000, D 481400, E nothing, F FCFCFC. `HmiGraph_SetFillColor` stores the pair with the item and
  `HmiGraph_DrawPolygon` copies it to the polygon (+0x1A0 / +0x1A4). **Which colour a polygon is drawn in depends on its kind** (run, cluster's display):
  a kind-2 polygon (draw mode 1) goes to `gal_drawPolygon` with a fixed 0xFF9C9C9C (colour 5, what `HmiNavi_Init` sets; `vGRL_SetColor` is called only with it),
  so it is always grey; a **kind-3 polygon (draw mode 2) is drawn in the item's own fill colour**: the drawing list reads it with
  `HmiGraphDraw_NaviItemPool_GetItemFillColor` (day +0x1A0, night +0x1A4) and hands it on (index 8 gave colour D 0x481400, index 0xB colour 9 0xFC4400 by
  day). A kind-3 polygon reaches the media processor as a list of smoothed edge lines (`0A`: x1, y1, x2, y2 in sixteenths of a pixel, width) and a
  triangle list (`0D 01 nnnn`: n vertices in whole pixels, three a triangle) in its colour; `mipsrun.py` fills the triangles (the edge lines are not drawn).
  The closing edge of the outline comes as one plain `09` edge before the triangles; `mipsrun.py` drops it at the `0D` (when it was kept, the closing
  edges of all the list's polygons were filled even-odd at the `02` as one shape, which striped every picture of several polygons: U-turns, forks, roundabouts).
  So coloured shapes on the cluster's display, the micro map (30 / 31, 412 x 329) included, are kind-3 polygons.
  With the emulated unit's configuration the twelve fill indices give only a few colours on the cluster's display (twelve kind-3 rectangles into the micro
  map, run): mostly orange (FC4400), dark brown (481400) for some, white (FCFCFC) for one, black or nothing for others; the palette's blues and greens are not
  reached through this configuration's table. A picture in the micro map is therefore a vector drawing in these few colours, at most about 3000 polygons a
  surface (`HmiGraph_DrawPolygon` refuses more), not a bitmap: C05 to 30 / 31 is ignored, and Road_Icon_11 (18 / 19) clips to its own 305 x 44.

**Function 300 (the batch of the head unit's packetizer, "transmission type 4").** 82/00 lists function 300. A 300 call on the control channel is refused: Set
(operation 0) gets error 41, SetGet (2) and StartResultAck (6) get error 04, and none of its records is carried out. The batch arrives only over MOST High on the
packet channel (section 8.8). The ordinary calls on the control channel need no batch here: the 6WB carries them out and answers them (by the packet channel).

**What the firmware needs before it draws.**

1. The navigation must be in the network master's registry: the firmware asks A01 for FBlock 52 and, answered, sets "navigation connected"
   (`nav_UpdateFBlockState`, RTE message 0x89, config byte 8 of `HmiNaviInput`).
2. `HmiNaviFormat_SelectDisplay` asks the navigation for the picture format with 52/CFF (operation 2) every 100 timer units until an answer comes
   whose first byte is 0; only then are the events raised that show the navigation planes. The request carries the wanted size as two 16-bit values
   between a leading and a trailing byte: 152 x 207 for the HUD (first name set), 160 x 226 for the cluster display (second name set). The
   stand-in answers with a first byte of 0.
3. HUD navigation on, HUD on and the selection 0x4010: these were already set by the function processor's coding.

### 8.3 The two name sets

First name set (the one above, handles 01..16): used for the first HUD runs; which instance carried the calls is not recorded. **Second name set (NBT head unit)**: which names CreateInstance knows is coding: byte 15 of coding block 3000 (1 = NBT; the emulated unit has
0). `HmiNaviFormat_FormatNbtEnable` then switches the navigation planes (PlaneNaviNbt / PlaneHudNaviNbt instead of ...Cic) and sets 0x80A39714. The
runner writes that byte each time the block is received. In this mode the two terminals are two displays: **calls to 82/00 draw on the cluster's
display, between the dials, and calls to 82/02 draw on the HUD** (the instance goes with every message into the model, 0x8017D478).

| name | handle | name | handle | name | handle |
|---|---|---|---|---|---|
| Top_Frame_11 | 17 | Top_Frame_12 | 26 | Top_Frame_14 | 2F |
| Road_Icon_11_1 / 2 | 18 19 | Road_Icon_12_1 / 2 | 27 28 | Micro_Map_14_1 / 2 | 30 31 |
| Coming_Road_11_1 | 1A | Coming_Road_12_1 | 29 | Micro_Map_Arrow_14_1 / 2 | 32 33 |
| Distance_11_1 | 1B | Distance_12_1 | 2A | CCP_14_1 | 34 |
| Unit_11_1 | 1C | Unit_12_1 | 2B | Bargraph_14_1 | 37 |
| Next_Maneuver_Arrow_11_1 / 2 | 1D 1E | Junction_View_12_1 / 2 | 2C 2D | | |
| Guiding_Icon_11_1 / 2 | 1F 20 | CCP_12_1 | 2E | | |
| Guiding_Arrow_11_1 / 2 | 21 22 | Bargraph_12_1 | 36 | | |
| Lane_Guiding_11_1 / 2 | 23 24 | | | | |
| CCP_11_1 | 25 | | | | |
| Bargraph_11_1 | 35 | | | | |

Handles 0x18 0x19 0x27 0x28 0x2C 0x2D are the ones with a bitmap slot (0x35 is the bargraph handle of the older NBT head units). Sizes by ImageGetSize,
cluster display / HUD: Top_Frame_11 309 x 330 / 250 x 116, Road_Icon_11 305 x 44 / 250 x 27, Next_Maneuver_Arrow 145 x 44, Guiding_Icon, Guiding_Arrow
and CCP 221 x 158 / 120 x 72, Lane_Guiding 283 x 40 / 184 x 17, Bargraph 28 x 113 / 14 x 54; texts answer 0 x 0. Shown without any FrameAddItem: a
bitmap in Road_Icon_11_1, the street name, distance and unit, the bargraph and a polygon in Guiding_Icon_11_1, on either display. The set-up the
stand-in sends before showing (raw calls 0x226 and 0x229 with a handle and a short fixed body) enables the frame.

**Frames 12 and 14.** The firmware's drawing lists say where each frame lives: PlaneHudNaviNbt has TF11 and TF12, PlaneNaviNbt (the cluster's display)
has TF11 and TF14. **Frame 12 (junction view) exists on the HUD only; frame 14 (micro map) on the cluster's display only.** Frame 12 sent to 82/00
answers every ImageGetSize with 0 x 0 and draws nothing. Sizes: Top_Frame_12 256 x 116, Road_Icon_12 250 x 31, Junction_View_12 184 x 89, CCP_12 120 x 72
(HUD); Top_Frame_14, Micro_Map_14, Micro_Map_Arrow_14 and CCP_14 412 x 329, Bargraph_14 28 x 113 (cluster). The micro map and its arrow are each a 412 x
329 surface of their own that the polygon processor fills and the GA then blends onto the display (operation 1107). CCP_14 (0x34) took a polygon
without an error, but nothing of it was seen. The micro map (30 31) has no bitmap slot: polygons only.

**Every bitmap place** draws when a picture of the place's full size is sent to it: first set 1./2.JunctionView (13 14, 250 x 116, HUD); second set
Road_Icon_11_1 / 2 (18 19, 305 x 44 on the cluster's display, 250 x 27 on the HUD), Road_Icon_12_1 / 2 (27 28, 250 x 31, HUD), Junction_View_12_1 / 2
(2C 2D, 184 x 89, HUD). The two of a pair lie in the same place.

**The cluster's display by MOST High (run, second name set, 82/00).** The whole start as one packetizer batch (section 8.8: ReleaseInstance, CreateInstance of
every NBT name with the handles above, SetVisibility of 17, 18, 1A, 1B, 1C, 1F, line width, fill colour and mode of 1F, the three texts) and an
AddPolygon into Guiding_Icon_11_1 (1F) in a second batch are all answered (ResultAck) and drawn: the distance and unit and a grey arrow between the dials (the
street text in 1A was not seen; not checked why). A C05 into Road_Icon_11_1 (18) as MOST High messages (305 x 44 of a map, 16 colours, 7 segments) is
drawn at the top of the navigation area (display x about 489..794, y about 89..133). **The slot clips to its own 305 x 44**: a 400 x 300 picture at 0, 0
(43 segments, all answered) shows only its top-left 305 x 44; nothing is written beside or below it, unlike the HUD's junction view (section 8.7). So
on the cluster's display a picture is at most a 305 x 44 strip; a larger map there would have to be polygons (micro map 30 / 31, 412 x 329).

What an NBT navigation really sends at its start (FrameAddItem and so on) is not known: there is no trace of one.

### 8.4 Live input

`LIVE=1 run_live.sh - <tag>` (or a CAN file instead of `-`, which is sent besides) opens the family's CAN and MOST ports (announced in
`<work>/bmw-6wb/run/ports.json`). CAN goes to both processors: the FR side (`HUD_CAN_LIVE`) and the graphics unit's own CAN controller (`MIPS_CAN_LIVE`; it keeps the
frames for which the firmware has set up a mailbox, 3FD and 0F3, and drops the rest; frames before its driver has enabled the mailbox interrupts are lost, as on a bus).
MOST goes to the INIC stand-in (`MIPS_INIC=1`, `MIPS_INIC_LIVE`): messages are held until the firmware has attached (300 = 2) and then go one at a time through the
stand-in's window; the firmware's control messages to other devices (for example 52/CFF and the registry questions) come back through the port. The network's own start-up
(8.1: 503, 506, 50A) comes from the stand-in's settings (`MIPS_INIC_AT`, by default locked, on and configured with the master at 0x100); the network master's
Configuration.Status, the registry and the navigation's answer to 52/CFF come from the sender (section 8.6), or from `MIPS_INIC_REG` and `MIPS_INIC_ANS` as in the lab. `controls.json`
gives ignition, speed, engine speed (needs the tachometer poke of 7.2) and gear (3FD with 3A7, unverified) for `probe`, `bridge livi` and the app.
Checked: `LIVE=1 run_live.sh - <tag> "" 30000000` with `--frames` (about 5 minutes) and `probe` ignition on, speed 120, rpm 2500: the needles and the digital
speed show 120 and 2500, the HUD 120 km/h; the graphics unit took the live 0F3 frames. With the C runner on the FR side (`FR=c`) the same check takes 12 seconds instead of about 5 minutes (needles and digital speed at 120 and 2500).

### 8.5 Set-up and run

`setup bmw-6wb --psdz <folder>` unpacks units 3e5a..3e5e (swfl_unpack.py), builds `fr_flat.bin` (3e5a, FF up to 0xE0000, then 3e5e) and the
symbol file `mips/syms.json` (vxsyms.py); the results are identical to the lab's files. `run bmw-6wb` (hmiemu/run_cmd.py `FrMipsRun`, settings in
hmiemu/families/bmw_6wb/recipe.py) starts the function processor on the C runner and the graphics unit on the MIPS runner when the first CAN frame
arrives (bus wake-up), with the power, CAN and MOST ports; the MIPS runner draws its graphics accelerator's lists and writes a picture of each
display every 300 ms (wall-clock time, `--frames-ms`), and the newest is copied whole to `out/cluster.png` and `out/hud.png`. Checked:
`probe` ignition on, speed 120, rpm 2500 give the needles and digital speed at 120 and 2500 within about 25 seconds; when the messages stop, the needles
fall back to 0; changed values show within about a second. Gear: `run` holds the gear display type for an automatic gearbox (block 0x2837C byte 1 = 7D, byte 0x0E = 30, section 5) and
the check unit's stand-in (`HUD_HASH_HALF`, section 7.4); `probe gear D` (3FD lever position with 3A7) then shows **D** in the window under the
tachometer, and R after switching (checked). Without the held type the unit is a manual gearbox and shows the shift recommendation from the 0F3 gear
fields. Requirements: `frrun` (compiled here) instead of the Java FR core, which is optional.

### 8.6 Route guidance from a sender (`probe bmw-6wb guidance`, the app's guidance probe)

The probe (hmiemu/most_guidance.py, settings in `controls.json` section `guidance`) is the network master and the navigation at 0x100: it sends
Configuration.Status OK every 2 seconds until the cluster asks the central registry, answers the registry for 52/00 (only), answers 52/CFF with
first byte 0, and then sends the terminal's start as `hudterm.py setup` does (ReleaseInstance, CreateInstance for the first name set, FrameAddItem,
line width, fill colour and mode, bargraph type and range), shows TopFrame, ComingStreet, Distance, Unit, Bargraph and 1.GuidingIcon, and drives
a made-up route: street, distance (in steps of 50 m, km from 1000 m) and unit, the bar (the last 300 m) and a filled arrow (right, left or
straight in the 126 x 77 guiding icon), one call every 100 ms, a route step every second. A new arrow is ImageRemoveAllItems (0x220, `handle`)
and ImageAddPolygon. The cluster asks 52/CFF once a run, so a probe started again later goes on five seconds after the first registry question.
On SIGTERM everything shown is hidden.

Checked (`run bmw-6wb`, `probe` ignition on, speed 80 and guidance): the cluster asked the registry within seconds of the probe's start and the
format about 20 seconds later; the HUD then showed street, distance, unit, bar and arrow next to "80 km/h", the arrow changed from right to
left to straight with the legs (the old one removed), a probe started again in the same run drew again, and stopping it left only the speed.
Not checked: the bar's fill level against the distance (it looked the same at 150 m and 600 m); the cluster's display (the first name set draws
on the HUD only; the second set needs the NBT coding of section 8.3).

### 8.7 Drawing surface sizes and where a bitmap lands (first name set, 82/00)

The sizes below are the answers of ImageGetSize (C04) after the navigation's start (`hudterm.py setup`: ReleaseInstance, CreateInstance of every first-set name,
FrameAddItem), read at `HMIMostWrapper_MOSTAsyncChannelSendMessage`. CreateInstance gives the same handles as the MINI F54: TopFrame 01, TopFrame2 0B,
TopFrame3 10, 1./2.GuidingIcon 05 06, 1./2.JunctionView 13 14 (the rest as in section 8.2). FrameAddItem puts 05..0A, 02, 03, 04 and the bargraph 16 into frame 01,
0E, 0F, 0D, 0C into frame 0B, and 12, 11, the bargraph 15, 13 and 14 into frame 10.

| handle | name | ImageGetSize | confirmed by drawing |
|---|---|---|---|
| 00, FF | (the terminal, no item) | 0 x 0 | - |
| 01 | TopFrame | 252 x 116 | no (C05 is ignored; frames take no bitmap) |
| 02 | ComingStreet | 250 x 27 | no (text) |
| 03 / 11 | Distance / Distance3 | 65 x 23 | no (text) |
| 04 / 0D / 12 | Unit / Unit2 / Unit3 | 33 x 24 | no (text) |
| 05 06 / 0E 0F | 1./2.GuidingIcon, 1./2.GuidingIcon2 | 126 x 77 | no (polygons, section 8.6) |
| 07 08 | 1./2.DecreasingArrow | 120 x 77 | no |
| 09 0A | 1./2.LaneGuidance | 184 x 17 | no |
| 0B | TopFrame2 | 146 x 77 | no |
| 0C | Distance2 | 62 x 20 | no (text) |
| 10 | TopFrame3 | 252 x 116 | no (C05 is ignored) |
| 13 14 | 1./2.JunctionView | 250 x 116 | yes, but it is **not a limit**: see below |
| 15 16 | Bargraph3 / Bargraph | 14 x 54 | no |
| 17 / 18 19 | (second-set Top_Frame_11 / Road_Icon_11) | 250 x 116 / 250 x 27 | no (answered with the first set too) |

**Where a junction-view picture lands.** The HUD is drawn into a plane of 484 x 240 pixels (section 6.2), which the warp then bends into the HUD's
frame. A C05 picture at `x, y` in handle 13 is written at plane `(196 + x, 62 + y)`: the junction view's origin is plane (196, 62). Checked with a
ruler picture (a 1 px ring on the edge and one 4 px in):

- 250 x 116 at 0, 0: whole, ring at plane x 196..445, y 62..177.
- 254 x 120 at 0, 0 (4 px larger): **whole as well**, ring at x 196..449, y 62..181. The reported size does not clip.
- The firmware clips only to the plane's right and bottom edges: the blit (operation 110D) gets the plane as its target and `min(width, 484 - 196 - x)`
  by `min(height, 240 - 62 - y)` as the area written. 512 x 128 at x = 0 shows its first 288 columns; at **x = -158** (as on the F54) it starts at plane x 38 and
  its first 446 columns are drawn, to the plane's right edge.
- **484 x 240 at x = -196, y = -62 covers the whole plane**, ring at x 0..483, y 0..239.
- **Negative x and y work down to -196 and -62**, and no further. Beyond the left or top edge the firmware does not clip: the destination address
  moves before the plane's start, so columns left of the plane wrap into the previous row's right end and rows above the plane are written into the memory
  before it (300 x 200 at x = -250, y = -100: the picture's left ring appears at plane x 430, its top rows outside the plane). Keep `x >= -196` and `y >= -62`.
- The speed is drawn over the picture.

**What reaches the HUD.** The warp's table (484 x 240 entries, one per pixel of the HUD frame, operation 4101) maps the plane's x 2..483 and, bending
like an arc, y from about 0 at the sides and 13 in the middle down to about 223 at the sides and 236 in the middle (read from the table to about 2 pixels).
The largest plane rectangle that reaches the frame whole is about x 2..483, y 13..223 (482 x 211), that is C05 at x = -194, y = -49. The plane's outer ring is
not projected. What the HUD's optics show of the frame is not known.

**A whole-area picture (run).** A 482 x 211 map picture at x = -194, y = -49 (reduced to 8 colours: 41,524 bytes of run-length data, 21 C05 segments
of 2002 bytes, each one MOST High message, section 8.8) is answered segment by segment and drawn over the whole visible area. Limits and traps:
- The picture's data must fit the slot's buffer of 135,540 bytes: the same map in full colour is 160,716 bytes; 64 colours 114,332, 32 colours 89,804,
  full colour at 400 x 175 114,540. On the control channel (about 200 bytes a segment) the segment number byte allows at most 255 segments (about 51 KB).
- Calls sent while the terminal's set-up is still being taken (a C05 queued right behind the set-up batches) are answered but not drawn.
- The firmware manages only the slot's own 250 x 116 box: what a picture paints outside it is written into the plane and left there. A second picture into
  the same slot without more is drawn everywhere except the box (rounded out to plane x 192..447, y 56..183), which keeps the first picture; into the other
  slot (14) and shown with SwitchVisibility 13 -> 14, its transparent pixels leave the first picture standing outside the box. **RemoveAll (220) on the
  slot before the next picture** clears it: the next opaque picture is then drawn exactly, pixel for pixel over the whole 482 x 211 (run: the map in
  4 colours, 31,868 bytes, 16 segments, and in 16 colours, 62,212 bytes, 32 segments).
- An opaque picture covers the speed digits.

**More than one bitmap and removing items.**

- A second C05 in handle 13 **replaces** the first, with or without ImageRemoveAllItems (220) before it: the page is drawn again with the newest picture
  only (one 110D a page). The bitmap slot holds one picture.
- ImageRemoveItem (21F, tried as `handle, 0000`, `handle, 0001`, `handle, 0002` and `handle, 01`) reaches the unit and gets neither an answer nor an error,
  and removes nothing: the navigation's input handler has no case for 21F (section 8.2's list).
- Item numbers: no answer names an item. ImageAddPolygon's answer repeats the call (`handle, the two bytes after it, kind, points...`), C05's answer is
  `handle, 00, segment number`. Whether the two bytes after the handle of 21D are an item number chosen by the sender is not known.
- A filled polygon in handle 13 (alone or next to a bitmap) is accepted and answered but not drawn.

**Run** (developer switches, for analysis only: `--log-call` reads the answers at the call because they leave by the packet channel, section 8.2; with
`MIPS_INIC_MHP=1` and `hudterm.py --mhp` they come back over MOST High instead, section 8.8; the control-channel answers are in the MediaLB log of `mips.txt`). A cold boot with these settings takes about 15 seconds with the C runner on the function
processor's side (`FR=c`) and 60 million blocks; the set-up's calls are done at about 40 million.

    AT=$(python3 hmiemu/ports/hudterm.py --start 12000000 --gap 100000 setup show:0x10,0x13 wait:2000000 size:0x13 raw:C04:0013 \
         clear:0x13 bitmap:0x13:-158,0:512x128:grid wait:3000000)
    FR=c LIMIT=280 MIPS_INIC=1 MIPS_INIC_REG=52.0 MIPS_INIC_ANS=52.CFF.2=C:00 MIPS_INIC_AT="$AT" MIPS_MLB_LOG=5000 \
      EXTRA="--frames <dir> --frames-only hud,hud_flat --log-call 80256478:x" \
      sh hmiemu/families/bmw_6wb/run_live.sh $PWD/hmiemu/families/bmw_6wb/fpk_can_120.txt <tag> 400000000 60000000

The answers are the `HMIMostWrapper_MOSTAsyncChannelSendMessage(82, 0, C04, D: <handle><width><height>)` lines of `mips.txt`; `hud_flat_end.png` is the
plane, `hud_end.png` the warped frame. The other checks are the same command with other steps: `bitmap:0x13:0,0:250x116:ruler`, `bitmap:0x13:0,0:254x120:ruler`,
`bitmap:0x13:-196,-62:484x240:ruler`, two bitmaps in a row, `raw:21F:00130001`, `poly:0x13:...`. The warp table is read with `--dump 834E9AA0:71700:<file>`
(the table's address is register D of the 4101 lists, `hmiemu/dev/galist.py`). Checked with the F2x / F3x units 004.000.002; the first name set; instance 0.

### 8.8 MOST High and the packetizer ("transmission type 4")

A head unit's "transmission type 4" is its packetizer: calls are bundled into one block and sent over MOST High (the MOST High Protocol, MHP) on the
asynchronous packet channel. The 6WB carries Microchip's MHP layer (`Mhp*`) with K2L's packetizer (`Packet*`) above it. What follows was read from those
routines and their tables, and checked by running the INIC stand-in as the head unit's end (`MIPS_INIC_MHP=1`, `hmiemu/run/mhp_peer.py`). The MHP specification
itself is not public. Microchip's user guide of its MHP service describes only the programming interface.

**Port messages.** As in the OS81050 data sheet (section 4.4.3, MOST Data Packets): from the INIC to the host `PML u16, 05, 0C, TgtDevType, SrcDevID u16, filler,
length u16, data`; from the host to the INIC `PML u16, 05, 0C, priority, TgtDevID u16, filler, length u16, data`, on the MediaLB packet channels (+0xC0 receive,
+0xE0 transmit). The firmware passes a packet on to MHP when the high nibble of data byte 4 is 8 or 9; other packets are freed (no application takes raw packets).

**Telegram.** The data are laid out as a control message: `FBlockID, InstID, FktID << 4 | OpType (2 bytes), TelID << 12 | TelLen (2 bytes), TelLen bytes`. A
connection is named by FBlockID.InstID.FktID.OpType and the two addresses. TelID 9 is a command, its first data byte the command code (the firmware's dispatch
table); TelID 8 is a data frame.

| code | command (the firmware's routine) | data after the code |
|---|---|---|
| CA | RequestConnection (sender to receiver) | priority (signed; negative is taken as 127; it must be higher than the receiver's current one: 1 works, 0 does not), frame size u16, one byte |
| F2 | StartConnection (receiver to sender) | a byte that must not be 0 (0 = refused), frames per block, priority, frame size u16 (the request's, echoed), a rate u16 (the cluster sends 9C40) |
| FD | ReadyForData (sender to receiver, after F2) | none |
| FA | Acknowledge (receiver to sender) | last frame number, frames, block sequence; `00 00 <next sequence>` when idle |
| F1 / F3 | HoldTx / EndTx (sender) | the cluster sends `F1 00 83` after each of its blocks |
| FB, FC, FE, FF, F0 | Request, EndRx, HoldRx, RequestMulti, AdjustRate | not used here |

**Data frames** (this firmware uses the form with separate bytes): `frame number, frames in the block, payload`. Frame 0 is the block's header: `00, N, 00, acknowledge
mode (1 = per block), block sequence`. The sequence starts at 0 after ReadyForData and counts up by one a block. Frames 1..N carry up to the frame size each. The
receiver acknowledges after frame N. The 6WB allows 2 frames a block.

**Who takes a connection.** The receiver looks up a buffer for the connection's FBlockID.InstID.FktID.OpType: first the packetizer's filter table (one entry: FBlock
82, any instance, function 300, OpType 0), then a diagnosis path (FBlock 0F, functions 400..405), then MOST High messages for the application. Without a taker the
connection is freed after StartConnection.

**The packetizer.** A block is `length of the records u16`, then records `FktID << 4 | OpType (2 bytes), length u16 (at most 400), data`. Each record is passed to the
ordinary message interpreter as a message for 82 / the connection's instance (the same records as the MINI digital cluster's batch,
[mini-digital-guidance.md](mini-digital-guidance.md)). When the packetizer accepts a connection it opens its own back connection to the sender for the answers,
82.00.300.C (CA with priority 1, frame size 0x3EE, 02), and it decodes the block only once that connection is started. The answers (ResultAck, operation D) come
back batched in its blocks. **C05 in a batch is refused** with an ErrorAck (`C05`, operation 9, `handle, 03`) on the control channel.
**How large a batch may be (run).** The packetizer's connection is started with a frame size of at most 1000 (asked for 1006, F2 gives `03E8`), and its
blocks hold at most about 1000 bytes: a batch of 902 bytes (one frame) was carried out, one of 1,202 bytes (two frames of 1000 and 202) was never
acknowledged (FA `00 00 01` over and over) and held every later batch on that connection; blocks of two 200-byte frames work. So a batch carries at most
about 1000 bytes; nothing near 2 KB. Ending the batch connection after a batch (EndTx) does not work here: the cluster then sends no answers on its back
connection and starts no new connection while that one is open.

**Correction: one call can be about 60 KB.** StartConnection is `F2, frames a block, 2, priority, frame size u16, ...`: the receiver grants
as many frames a block as its buffer takes (MhpRxTrigger 0x800FD4D0: min(buffer / frame size, 0xFFFF / frame size, 255)). The stand-in took the constant
byte 2 for the frame count, so it cut every message into blocks of 2 frames, and the receiver handed each block on as a call of its own. With byte 1
(`hmiemu/run/mhp_peer.py`, `INIC_MHP_FPB` caps it for tests) a whole C05 goes as one block: the 6WB grants 65 frames of 1006 bytes for C05 and drew a
57.6 KB picture from one call; the MINI F54 HUD grants 59 and drew a 33 KB full-HUD map from one call; the MINI digital cluster grants 61 and drew 4 to
56 KB from one call each (60 KB, 62 frames, needs a second block and is not drawn). `hudterm.py --mhp-seg <bytes>` sets the C05 size of `--mhp`.
The text below about 2002 bytes a call describes the old stand-in.

**Other connections: one block = one message.** A connection that is not the packetizer's (nor diagnosis) goes to the MOST High message path (`NHIMH_*`,
`NHID_OnMHRxMostMessage`), which hands **every block** to the function block as one message of that block's length: a connection 82.00.C05.6 delivers each block
to `HudTerminal_ImageAddBitmap_ProcessStartResultAck`. Blocks are not joined into a longer message, also not as a multi-block packet: the request's last byte 1 (kept at +14 of the receiver's connection) and the
headers' third byte marking first, middle and last block (1, 2, 3; 0 = a single block, kept at +37) only drive block counters; the receiver still completes every
block into a new buffer of up to 0xFFDC bytes and hands it on (checked: the 512 x 128 picture as one C05 over 6 such blocks arrived as 6 calls of 0x7DC bytes,
and only the first one's rows were drawn). So **2012 bytes a block is the limit of one call**. A larger frame is not granted: asked for frames of 2000 bytes, the cluster's StartConnection gives 1006 (`03EE`), so a 3,990-byte C05 went as two blocks, the second one read as a call of its own (ErrorAck `06 04` or a stray handle) and the picture came out incomplete (run). So **ImageAddBitmap goes over MOST High as C05 segments of up to
one block each** (2 frames of 1006 bytes = 2012 bytes: the 10-byte C05 header `handle, x, y, format, segment k, of n, 0` and 2002 bytes of picture), instead of the
control channel's 200-byte segments. Each segment is answered on the control channel as usual (`handle, 00, segment number`). Checked: the 512 x 128 grid at x = -158
(10.9 KB of run-length data) as **6 segments** drew the same picture as 55 control-channel segments; from the connection request to the last segment's answer took
about 0.7 million blocks against about 5.6 million for the 55 control messages sent one at a time (emulator blocks, not real time). A second picture on the open
connection (3 segments) replaced the first. **Priority**: the receiver serves one connection at a time and holds the others (`HoldRx 0081`) while one of the same or a
higher priority is open; the batch connection stays open, so the bitmap connection needs a higher priority (2 against the batches' 1), or the batch connection must
be ended first. The cluster's StartConnection for this connection carries 41 as its second byte.

**Sequence that works** (head unit at 0x100; a1 = the stand-in, c = the cluster):

1. a1: `82.00.300.0` CA `01 00C8 00`. c: F2 `05 02 01 00C8 9C40`. c: `82.00.300.C` CA `01 03EE 02`.
2. a1: F2 `01 02 01 03EE 9C40` on 300.C. c: FD, then its first block (header `00 01 00 01 00`, frame `01 01 0002 FF01`). a1: FA `01 01 00`. c: F1 `00 83`.
3. a1: FD on 300.0, then a block (header `00 N 00 01 <sequence>`, frames). c: FA `<N> <N> <sequence>`. The records are carried out; the answers come back as blocks on
   300.C, each acknowledged by a1.

Checked: the whole start-up of the first name set, SetVisibility and ImageGetSize sent as batches (`hudterm.py --mhp`) got every answer back over MOST High (CreateInstance
`index, 00, handle` for all 22 names, ImageGetSize `0013 00FA 0074`, `0001 00FC 0074`, `0010 00FC 0074`); bitmaps sent as MOST High segments (above) or on the control
channel drew as in section 8.7. Not known: what the real head unit sends in the fields marked above (its priority, frame size, the F2 byte, the rate) and its timing; the meaning of the
last byte of CA and of the rate; whether the real cluster's INIC uses the same port-message form (it is the OS81050's).

**Run** (developer switches: `MIPS_INIC_MHP` makes the INIC stand-in the head unit's MOST High end; an `h=<records>` entry of `MIPS_INIC_AT` is one batch, a
`g<FBlock>.<Inst>.<Fkt>.<Op>=<data>` entry one message on a connection of its own (priority `MIPS_INIC_MHP_PRIO`, default 2; frames of `MIPS_INIC_MHP_FS` bytes,
default 1006); `hudterm.py --mhp` puts the calls into batches and every C05 segment of 2002 bytes into a `g` entry; the `mhp out` / `mhp in` lines of the MediaLB log in
`mips.txt` are the commands and the decoded records):

    AT=$(python3 hmiemu/ports/hudterm.py --mhp --start 12000000 --gap 1000000 setup show:0x10,0x13 size:0x13 size:0x01 size:0x10 \
         bitmap:0x13:-158,0:512x128:grid wait:3000000 bitmap:0x13:0,0:250x116:ruler wait:3000000)
    FR=c LIMIT=280 MIPS_INIC=1 MIPS_INIC_MHP=1 MIPS_INIC_REG=52.0 MIPS_INIC_ANS=52.CFF.2=C:00 MIPS_INIC_AT="$AT" MIPS_MLB_LOG=20000 \
      EXTRA="--frames <dir> --frames-only hud,hud_flat" \
      sh hmiemu/families/bmw_6wb/run_live.sh $PWD/hmiemu/families/bmw_6wb/fpk_can_120.txt <tag> 400000000 50000000

The run's MOST port still carries control messages only; packets from outside (the app, a bridge) do not reach the stand-in.

## 9. What is held by hand (stand-ins) and why

| held value | why |
|---|---|
| RAM 0x31F84 = 0 | the tachometer would stay on READY otherwise (section 5) |
| link and GA timing factors | emulation speed (section 11) |
| the check unit's result half | its rule is not known; only the pixel CRC half is checked |
| bytes 0x2837D and 0x2838A for gear letters | coding option not identified |
| the INIC | the chip's network-on (`MIPS_INIC_AT`); the network master and navigation are the MOST port's sender |

All of these belong to the coding or hardware of a real car and should move into the unit's storage images at set-up as they become
understood.

## 10. State today

Works: both processors start, the link runs without timeouts (1961 blocks in 14 simulated seconds), the cluster display and the HUD are drawn: dials
with needles, digital speed, READY / OFF, the check-control line cycling through its messages; speed, engine speed, gear (shift recommendation and
P R N D), and driving modes from CAN; navigation text, bars, bitmaps and filled polygons from stand-in head-unit calls on both displays, in both name
sets; route guidance on the HUD from the MOST port (`probe bmw-6wb guidance`, section 8.6).

Open:

- Circles and lines on the cluster's display; the smoothed edge lines of kind-3 polygons (not drawn by `mipsrun.py`); how many polygons a surface holds (the item pool's limits).
- Both terminals in one run; MOST High from the run's MOST port (the stand-in speaks it, section 8.8, but the port carries control messages only); the cluster display's own navigation area for the second name set.
- The check unit's measuring rule; one more edge pixel in the checksum for 0F3 byte 5 = 09.
- The "HUD mirror drive" (`_HUDHre_handleSeeSaw: Stage 1 has Timed Out`) was not looked at.
- Check-control texts for units nothing on the bus answers.
- The tachometer needs RAM 0x31F84 bit 0 clear; what clears it on a real unit is unknown.
- "RTE->HMI:Navi:NaviColorTable value is unknown: 0" is logged in every run and is harmless.

## 11. Runner facts that matter for this family

- A run of 14 simulated seconds takes about 2 minutes with pictures, 40 to 50 seconds without on a free Apple M1 Pro; with the C block hook and
  idle skipping about 30 s at best. Each lock-step exchange is a socket round trip (116,000 exchanges for 14 s).
- Idle skipping: a loop of up to 8 blocks that comes back with every register unchanged and reads no device register is waiting for an interrupt; the
  block count jumps to the next event. In fast mode the call per block only counts; every 64 blocks the runner looks at devices, interrupts and
  idleness.
- **Lost interrupt at a page border**: the emulator cuts its blocks at page borders and carries a pending branch over, so an interrupt entered at the
  first word of a page (the delay slot of a `jr ra`) fires one instruction into the runner's stub: no interrupt, and a function ran twice,
  turning a cache-loader record into a GA_Task record ("unknown command"). No look for interrupts happens at a block that starts a page.
- Emulator traps in 64-bit MIPS mode: its CPU model raises a TLB exception for 0xFF1Fxxxx (the runner translates itself); a global memory-read hook
  makes 64-bit loads fail ("unmapped read"); an instruction count limit and any stop at an unmapped address end in the same spurious error; a
  block restarted after a translation miss repeats instructions whose registers already changed (an `addiu sp, sp, -N` done twice looks like a
  firmware bug). The runner avoids all four.
- With driving modes 1 and 4 one emulator version ended in a segmentation fault between block 33 and 34 million every time (the SPORT picture was taken
  from a run stopped at 33 million); one run with pictures ended in one more fault and was not repeated in twenty more.
- A wild jump into empty memory is one long run of no-operations; the long-run interpreter gives up after 3000 instructions.

## 12. The F10 / F25 unit set (`KOMBI-FPK_BO`, variant "f10")

The same two processors, the same chips and the same link: the F10 software is another build of the same
program (the application reports version 007.000.001), with the code moved. It starts, the link runs, and the
cluster display and the HUD frame are drawn from the firmware (`run bmw-6wb` after `setup bmw-6wb --variant KOMBI-FPK_BO-KOMBI-BENZIN`); speed
follows CAN 1A1, engine speed follows 0F3 (3000 per minute: needle on 3) and the lever position of 3FD is drawn (D) with the held values of the table below; trip and total distance, the
belt warning and the efficiency scale are drawn too.

**Units** (version 007.000.001; an older 006.150.002 exists and is not used). Both variants in the data, `KOMBI-FPK_BO-KOMBI-BENZIN` (with the alias
`..-BENZIN_HUD`) and `KOMBI-FPK_BO-KOMBI-XNF_HUD`, name the same units; they differ in coding only, which is not set.

| unit | content | load address | F2x / F3x counterpart |
|---|---|---|---|
| `16e5` | function processor application, 640 KB | 0x40000 | `3e5a` |
| `16e9` | 16 KB, the last page of the configuration area | 0x144000 | the end of `3e5e` (which is 160 KB from 0x120000) |
| `16e6` | VxWorks application of the graphics unit, 8 MB | 0xBF400000 | `3e5b` |
| `16e7` | the unit's CC data, 8 MB | 0xBEC00000 | `3e5c` |
| `16e8` | graphics data, 44 MB | 0xBC000000 | `3e5d` |
| `16e4` (boot loader, `btld`), `16ea` (flash loader, `flsl`) | not needed | | |

`docs/families/other.md` had listed 16e7 as a function-processor unit; it is the graphics unit's CC data.

**What PSdZ does not hold:** the function processor's flash from 0x120000 to 0x143FFF. The F3x unit has it in `3e5e` (tables of the link, the pin table, the item
tables); the F10 firmware refers to 79 addresses in that range, but no unit of the F10 data carries it. It is left blank (0xFF). Starting the F10 function
processor with the F3x contents of that range gave byte for byte the same run (same tick of the same stop, same number of link blocks), so this firmware does not read
it in the phase examined, and F3x data is not used. What the unit needs from that area beyond this point (coding, production data) is unknown.

**Function processor** (everything of section 4 holds unchanged: the boot ROM stand-in, the free-running timer, the two SPI memories on USART 50, the
kernel tick on vector 67, the select line on external interrupt 13, the counted delay loop at 0x30004, the link rules and the settings of `FR_ARGS` / `FR_ENV`).
The same RAM variables sit at nearly the same addresses; the code is the F3x code with other addresses. The CAN message objects set up are the F3x list, one
identifier more (0x26A, receive); the unit transmits the identifiers of section 4.1 and two more (0x336 and 0x560).

| thing | F2x / F3x | F10 / F25 |
|---|---|---|
| tachometer flag (bit 0 stays set with blank memories, section 5) | RAM 0x31F84 | RAM 0x31ECC |
| the state read by the tachometer enable (0x424CA in F3x) | 0x37614 | 0x375C8 (the function is at 0x424C4) |
| safety loop compare (section 7.4) | pc 0xAFE54 | pc 0xAD794 |
| gear display type block (section 5) | 0x2837C, bytes 1 and 0x0E | the same block and offsets (byte 0x0E is 0x00 blank here, 0x70 in F3x; the bit meaning is assumed to be the same) |
| engine speed buffer (0F3: 16-bit value from bits 12..27), speed buffer (1A1) | 0x3643E, 0x36436 | the same addresses |
| external interrupt 13 callback / state machine | 0x965DA / 0x961B8 | found by byte comparison at 0xC3C8C / 0xC386A (not checked; the link works with the settings unchanged) |

How the addresses were found (a method for the other FR + MIPS units): the old and the new image are compared in 64-byte windows with at least 55 of 64 equal
bytes; the FR's `ldi:32` constants (opcode 9F80 followed by the 32-bit value) are the only bytes that differ in a matching window, which names the new RAM address
directly. `frrun` has two developer settings for this: `HUD_CAN_OBJECTS=1` lists the message objects the firmware set up, `HUD_DUMP=<addr>:<len>,...` prints memory at the end.

**Graphics unit.** The memory map, the devices, the start-up and every model of section 3 are valid unchanged (processor id, TLB entry, interrupts, clocks,
serial ports, the graphics accelerator, the media processor, the display controllers, DMA, CAN, MediaLB, link). The standalone symbol table starts at the same place of
the file (0x1500, loaded at 0x80001000) and has 16,959 names (F3x 17,244). What moved, all rediscovered:

| thing | F2x / F3x | F10 / F25 |
|---|---|---|
| the five (F10: four) `mfc0 rt, Cause` redirected with `--fake-cause` | 0x80005720, 0x8000A2F0, 0x8000CD44, 0x8000D024, 0x8000D584 | 0x80009A60, 0x8000C4B4, 0x8000C794, 0x8000CCF4 |
| `DLBFlush` (`--mep` first number) | 0x801990C8 | 0x8018F2B8 |
| the drawing library's pointer cell (`--mep` second number) | 0x80FC88C4 | 0x80FEAC84 |
| `sysPridGet`, `sysCountGet`, the TLB hook 0x8000124C | 0x800011C8, 0x800011BC, 0x8000124C | the same |
| `ipcControlTask`, `ipcParseRecBuf`, `i32GA_Reset`, `ipcHdsIsr` | 0x800D96F8, 0x800D88B0, 0x801DC1E0, 0x800DA018 | 0x800D1D98, 0x800D0F50, 0x801CFB60, 0x800D26B8 |

The `mfc0` addresses are found by scanning the loaded code for the instruction word with register field 13 (mask 0xFFE0FFFF, value 0x40006800); the two cells of
`DLBFlush` are in its first two instructions (a `lui` and a `lw` that load the cell's address).

**Differences in behaviour.** The F10 display is a conventional dial pair (speedometer, tachometer with a red zone from 7000), no hybrid READY / OFF dial; the
centre shows a car picture and a "Service indicator not available" text, later check-control messages. The HUD frame (484 x 240, drawn by this unit although the F10's HUD is the
separate control unit `HUD-03`) shows the digital speed. Link: the unit's version exchange on the diagnosis channel names the three units 16E6, 16E7, 16E8 (the
version bytes 07 00 01) and its flash layout; the manager handshake, the frame channel and the alive messages are as in section 4.4; frame message numbers differ
slightly (the FR sends number 13 on channel 1 where F3x sends 14).

**Reproduce** (about 2 minutes to the first picture):

    python -m hmiemu setup bmw-6wb --psdz <PSdZ folder> --variant KOMBI-FPK_BO-KOMBI-BENZIN
    python -m hmiemu run bmw-6wb --json                       # keep standard input open
    python -m hmiemu probe bmw-6wb ignition on --for 280 &    # the terminal status must keep coming, as in a car
    python -m hmiemu probe bmw-6wb speed 120 --for 280 &

`setup` writes `<work>/bmw-6wb/variant.txt` (`f10`); `run` uses the unit set set up last. The F10 files are named after their units (`16e5.bin`, ...,
`fr_flat_f10.bin`, `mips/syms_f10.json`) and live beside the F3x files.

**Traps found on the way**

- With a short run (40 million graphics blocks) and the graphics accelerator's lists carried out (`--frames`), a run of this unit set sometimes stopped with a
  black display and only 120 accelerator lists; the same unit without pictures reached 346 lists in 30 million blocks, and the real `run` draws within two
  minutes. The difference between runs of equal settings was not explained (wall-clock dependent); judge a run by the pictures of `run`, not by a block count.
- The terminal status 12F must keep arriving (probe `ignition` repeated for the whole run); a single burst of 2 s leaves the unit without valid terminal status
  after it, and signals such as engine speed stay invalid.

Open:

- The bit meaning of the held gear-type bytes in this unit set (the effect is right: D is drawn); shift recommendation and driving modes (3A7) were not tried.
- What the blank configuration area 0x120000..0x143FFF would change; coding (the variants BENZIN and XNF_HUD differ there).
- Navigation / HUD terminal behaviour (section 8) was not tried.


## 13. The F01 / F10 era unit set (`KOMBI-L6BO`, variant "l6")

State: **runs to pictures through `hmiemu run` (out/cluster.png: the dials with their scales, texts): the graphics unit draws the cluster's 960 x 160 display from the function processor's commands (widgets, texts, a car picture); the HUD page, the needles and the dial backgrounds are not yet there.** Both processors start from the real images, the function processor wakes up on bus traffic, the link between them comes up, the two sides exchange the manager handshake and the function processor then keeps sending (about 5,800 accelerator lists in a 70-million-block run with the HUD option on).
Reproduce: `setup bmw-6wb --variant KOMBI-L6BO-KOMBI-IK_HIGH_LL_B`, `run bmw-6wb --json` with standard input open, `probe bmw-6wb ignition on --for 150` (the function processor transmits
five identifiers after about a minute). There is no run script for this set beside `run`; the logistic names `KOMBI-L6BO-KOMBI-IK_HIGH_LL_B`, `..._LL_B_P` and `..._LL_D` name the same units.

**Units.** All of them are in the PSdZ 4.59.40 data; the version used is the one of the application unit.

| unit | version | content | load address | counterpart in the F3x set |
|---|---|---|---|---|
| `03c1` | 006.040.000 | function processor application, 640 KB (FR) | 0x40000 | `3e5a` |
| `0413` | 006.040.000 | function processor, a second code and table area, 256 KB | 0x100000 | none (the F3x `3e5e` at 0x120000 is configuration data) |
| `03c2` | 006.041.000 | VxWorks application of the graphics unit, 4 MB | 0xBF000000 | `3e5b` (at 0xBF400000) |
| `03c4` | 006.041.000 | graphics data, 8 MB | 0xBF400000 | `3e5d` (at 0xBC000000) |
| `03c3` | 006.041.000 | the unit's last flash region, 2.5 MB (at its start the media processor's firmware, 0x32000 bytes, its size in the first four bytes) | 0xBFD80000 | none; the graphics unit's start-up refuses to go on without it |

`03c3` exists in seven versions; the newest (011.041.000, 7 MB for an ARM address 0x285E0000) belongs to another cluster, the unit of this part is 006.041.000 (`versions` in the recipe;
`setup` pins it). The graphics unit checks the flash in four regions (0xBF000000 4 MB, 0xBF400000 8 MB, 0xBFC20000 and 0xBFD80000); the region at 0xBFC20000 is not a unit.

**It is the same program family as the 6WB**, built for a different graphics chip. The function processor's code is another build (only 222 of 10,229 64-byte windows are found in the F3x image; the
vector table, the interrupt controller layout and the peripherals are the same MB91460-class chip, the operating system is not the F3x one: its kernel tick is the reload timer on vector 32, not
vector 67). The graphics unit boots through the same table of branches (entry 0xBF0004B0), copies its VxWorks image (from file offset 0x1590, 4.2 MB) to 0x80001000 and runs the same application
(source file names, tasks, link, MOST stack, drawing library); its standalone symbol table has 7,121 names (`mips/syms_l6.json`).

**What differs in the graphics unit** (everything not listed is as in section 3):

- **The chip is the second Capricorn.** `sysPridGet` must answer **0x2D48**. With 0x2D30 (the F3x answer) the start-up writes a marker into the flash, prints a message that the chip is not
  supported for the actual variant and restarts; all of the firmware's chip-dependent code has a branch for each id. Everything below is the 0x2D48 side.
- **Interrupt controller**: the same level bytes at 0xFF1FD400 (source n at +8 * (n >> 2) + (n & 3)), but the served source is read from **0xFF1FD580** (10 bits, the source shifted left by 2), the
  hold, clear and end registers are 0xFF1FD598, 0xFF1FD588, 0xFF1FD590 (F3x: 500 / 518 / 508 / 510). mipsrun.py `--intc-m`.
- **Link pins**: the select line is bit 21 of the word at 0xFF1FF840 (byte FF1FF842 bit 5; F3x bit 19), the request line is bit 6 of the word at **0xFF1FF8A8** (F3x: FF1FF838 bit 21), and its
  interrupt is **source 2** (level byte FF1FD402, bits 6..5 = detection mode: 60 rising, 40 falling; F3x source 4 at FF1FD408). The serial block (0xFF1FE800..), the transfer clock timer (0xFF1FCA00..,
  source 21) and the 64-byte block protocol of section 4 are unchanged. The transfer clock's set-up also sets bit 0 of FF1FF410.
- **Straps**: `sysGetHUDoption` (0x80006650) reads 0xFF1FF468 bit 5 (clear = the HUD option is present: the start-up then leaves the link request out); the run sets the bit (`--reg`).
- **Graphics accelerator**: the register interface is as in section 6.1 (list address to 0xFF1FC008, start by 0xFF1FC010), and the carried-out list operations are the known ones (1102, 1104, 1107,
  1112, 1114, 3100). `gaExecuteCmdList` has a 508-instruction branch-free run for this chip that programs registers directly; Unicorn dies translating a block of more than about 360 instructions
  (checked with a test program: 350 run, 370 end in a segmentation fault; a code hook does not split the block, a page border does not either unless the run is cut by it). `mipsrun.py --exits`
  sets the starts of such runs as Unicorn exit addresses (the translator ends a block there) and carries the run out itself, now also with stores to the chip's registers.
- **Display controllers**: 0xFF1F0000 is the cluster display with the registers of section 3 but **960 x 160** (size word at +0xB8 = 0x03C000A0, stride +0x68 = 0x3C0, a second window at +0x30, +0x70, +0x98,
  +0xC0 of the same size) and its page address at +0x10 in main memory (in the run: 0x02769F58 and 0x0263DE58), not in graphics memory; 0xFF0F0000 is the 480 x 240 head-up display (stride 484)
  as before. `mipsrun.py --frames` takes the cluster's page from these registers when `--intc-m` is given. (The 960 x 160 size is read from the registers; nothing has been drawn into the page yet to
  confirm it.)
- **Media processor**: the 6WB's registers at 0xFF006000 are not used; the code of this build programs registers at 0xFF0FFA40.., 0xFF0FFC00.. and 0xFF0FC0F0.. (not modelled; the first draw
  after the link will show what it needs). Its firmware is the start of `03c3`.
- **Integrity check and memory test**: `PDT_Init` computes a bitwise CRC over the four flash regions (about 16 MB, minutes of run time) and the function at 0x80060788 tests all free memory with a written and read-back
  pattern (tens of millions of instructions); both only store their results. The run returns at once from both (`--ret 8005FC38=0`, `--ret 80060788=0`).
- **Start-up path**: `PDT_SetTestMode` (0x8005FFF8) reads, for chip 2D48, bit 26 of the word at **0xFF1FF898** (gpioGetBit; the pin is configured through 0xFF1FFA92) and stores the result in the byte 0x804035D0; `gss_startup` branches on it
  (`PDT_GetTestMode`). With the bit clear (what an unmodelled register reads as) the start-up takes a path that creates fewer tasks (no `tWarCom`, `war_01`, `tIdle`) and never calls `ipcStart`, so the link's state machine
  waits in its first state for ever; with the bit set it creates the whole application (tIdle is an endless jump, the end state seen in runs, not a fault), calls `ipcStart` and the link starts at once. The run sets the bit (`--reg FF1FF898=4000000`),
  which makes the earlier `ipcStart` injection unnecessary. This is a strap, not a flag in storage; which level is the car's is judged only from what runs (the full application).

**Function processor** (everything of section 4 that concerns the chip holds: the FR core, the SPI memories on USART 50, the link on USART 68 and external interrupt 13):

- Entry 0x40400, as F3x. Interrupt sources: **reload timer 0 (vector 32, registers 0x1B0..0x1B7, reload 249) is the kernel tick** (assumed 1 ms = 50000 ticks as for the F3x tick; the timer's clock divider was not worked out), reload timer 7 (vector 39, registers 0x1E8..0x1EF)
  a second tick, the CAN controller at 0xC000 is vector 48, the delayed interrupt (task switch) vector 63 through register 0x38, external interrupt 13 vector 29 (select line: the port 0x16 bit 2 pin;
  the driver reads the edge from bit 10 of register 0x36 and flips it on every interrupt, so every edge must arrive). There is no free-running timer at 0x1F0 (no `HUD_FRT`).
- Run settings: `frrun <image> 40000 <ticks> 32 50000`, `HUD_PIN=16:2:29:0`, the CAN controller on (live or file). The operating system idles at 0x42874 between interrupts.
- **CAN receive objects** (set up at wake-up): 1A1 1EE 1F6 202 213 21A 21F 23A 2C4 2E4 2FC 314 327 349 34B 34D 380 3A0 3AC 3B0 3BE 3CB 3F9 3FD 402 403 406 408, **12F** (set up once bus traffic is seen) and one
  catch-all object; one transmit object (the unit sends 1B3, 2C5, 2F7, 330, 373 after wake-up). The F3x terminal status 12F (with alive counter and CRC key) is accepted as sent by `probe ignition on`.
- **The unit sleeps until CAN traffic**: without any frame the link driver is never started (the function processor's initialisation of USART 68, the FIFO and the interrupt enable happens about 3
  simulated seconds after the first terminal status, at 0x8B15C; the request line pin is port 0x17 bit 5 as in the F3x family).
- **Memory chip selects and pin table.** The storage service (job state machine 0x5EE20..0x5F5EA, byte transfer 0x7AC90, polled serial channel 50: wait for transmit-register empty, receive-register full and the bus-idle bit 0 of ECCR) addresses its memories through a device table (RAM pointer 0x29FE0, copy at 0xC6D8C, entries of 20 bytes: first and last item address, select pin number at +8, write-protect pin number at +12 of the entry's pointer words) and a pin table of **12-byte entries at 0xC749C** (pointer to the port data register, pointer to the direction register, type, bit, polarity 1 = active low; pin number n is entry n). Devices: items 0x000..0x7FF use pin 0x27 = **port 0x16 bit 5** (write protect pin 0x26 = port 0x17 bit 4), items 0x800..0x17FF use pin 0x16 = **port 0 bit 2** (write protect pin 0x17 = port 0 bit 3). So the selects are the F3x ones (`HUD_SPI=50:0:04::2,50:16:20::2`, 25-series command set, two address bytes); an earlier version of this document took the write-protect pins (port 0x16 bit 5 / port 0x17 bit 4) for the second memory's select and so left the storage service polling a never-selected memory (status read FF = write in progress) for ever: that was our error, not a gate of the firmware. The command stream seen: WREN 06 and WRSR 01 10, a header written twice (address 0x40: 00 28, 0x42: AA B8 65, the same at 0x45 / 0x47), reads of 3 bytes at 0x42 and 0x47, 2 at 0x40, 1 at 0x60, 0x90, 0x9B, 0x191, 0x196, 3 at 0x327 and 0x344 (all blank, 0xFF); the storage service entry 0x5FF84 is reached at tick 155.9M. `HUD_SPI_SAVE=<prefix>` (frrun, developer) saves the memories at the end; they load again with the image field of `HUD_SPI`. **Open**: whether blank items (FF) make the unit report "not coded"; the real defaults are not known (no default coding table was looked for in the image yet).

**The link.** The link layer is as in section 4.3; observed with the settings of the run: the idle blocks (first byte 00, then FF) become the manager's request (first byte 3E: the text `GSSreq` twice,
followed by a list of function blocks) about 35 simulated seconds after the start; the function processor answers with `GSSack` (block 09 06 04 80 followed by the text). The
handshake repeats about once every 0.7 million graphics blocks; the unit did not go on to frame traffic in the longest run (60 million graphics blocks, 2 billion function processor ticks; about 30 s wall clock).
Both configurations show the same link-layer picture: the graphics unit answers every function-processor block with the acknowledge E1 ("check byte wrong", 0xD0 would be good) although the first block's check byte (the complement of the sum of 63 bytes) is right, and the function processor's blocks drift against the graphics unit's block boundaries by one to two bytes a block (the F3x family shows neither). Not explained: the next step is to compare the chunk timing (request line edges, FIFO loading) with the F3x run. Open: what keeps the function processor from going on (candidates: the stored configuration, the CAN content that the unit expects in this chassis family (the F3x terminal status was used), a MOST
side the graphics unit is waiting for).

**Link layer: the cause of the E1 acknowledgements.** The function processor's select-line handler (vector 29) clears the pending flag (bit 5 of register 0x34) at its end, after a delay loop of about 250 ticks, then returns. The runner's request for that vector was withdrawn
only at its next look at the pins (every 256 ticks), so the handler often ran a second time at once: a second, false select edge (the edge it waits for is flipped on every interrupt), which made the unit see select rise then select fall within a few thousand ticks,
pulse its request line with no read in between and pair chunks with edges one position late; the graphics unit's receive buffer filled shifted by one chunk and its check failed (E1). The fix is in frrun: `HUD_PIN_EXACT=1` withdraws the request at the moment
the firmware writes the flag clear (as the interrupt controller does). With it every block of a 70-million-block run is acknowledged D0 (473 blocks), the manager handshake runs to its end, and the graphics unit starts drawing: 122 accelerator lists (the 39 + 71 fills
include the 960 x 160 cluster page and 484 x 240 HUD pages), operations 110C (bitmap) appear and one HUD picture was saved. The F3x and F10 sets do not set it. (The unit's receive check, the transfer states and the 64-byte block rule are as in section 4;
the function processor's state machine for the exchange is at 0x8AF54, its check at 0x8AFD0.) `HUD_IPC_LAG` and `MIPS_IPC_LAG` have no influence.

**Developer settings added for this set** (mipsrun.py; none is used by the app except through the recipe): `--intc-m`, `--exits`, `--reg <addr>=<value>` (a register's initial value: straps), `--call-at <pc>:<function>`
(a call injected once), `MIPS_CLOG=<n>` (call log length), `MIPS_LINK_RX=1` with `MIPS_LINK_LOG=<n>` (the answers in the link log); frrun: `HUD_IOFIRST=<n>` (first access of each register, with the
instruction address and tick) and `HUD_IOWATCH=<addr>,...` (every access of those register bytes, with `HUD_IOWATCH_FROM=<tick>`, `HUD_IOWATCH_MAX=<lines>`; the instruction and return addresses are printed), `HUD_COVER=<file>`, `HUD_SPI_SR=<hex>`, `HUD_CALLARGS=<pc>` (registers, return address and 8 bytes at R4 at the first arrivals, from `HUD_CALLLOG_FROM=<tick>`), `HUD_PCSAMPLE=1` (where the time goes), `HUD_SPI_STATE=1`, `HUD_SPI_TX=1`, `HUD_ADC=<hex>`, `HUD_RAMWATCH=<addr>,..` (changes of a RAM word with the instruction address), `HUD_CAN_WATCH=<id>` (the first reads of that identifier's message object with the instruction address), `HUD_FIND=<hex bytes>` (where they are in memory at the end), `HUD_SPI_SAVE`, `HUD_PIN_EXACT`.

**Findings for the same generation**: the Rolls-Royce part `KOMBI-RRBO01` is the second set of this generation and is set up as the variant "rr" (section 14); its settings differ from this section's only by addresses, the memory-selecting pin table, the A/D result array and the link step.
second interrupt controller bank, the pin differences above, and the 0xBFD80000 region as a unit (here `03c3`); the Rolls-Royce part adds the HUD hardware option strap in the same register.

What the unit does after the handshake (the F3x terminal status 12F frame and speed 1A1 of `probe`, both with the F3x checksum keys): the graphics unit's block traffic goes on (manager handshake on its LUNs, status items, the alive block about once a second) and it carries out 122 accelerator lists in all, the last before the link is up; after that no further drawing commands arrive from the function processor. The function processor's CRC routine (0x6E3BA, table at 0xC8438) is used for its own transmit frames with start value 0 in the arrivals seen; the receive check of 12F and the key it needs were not found, so it is unknown whether the terminal status is accepted as valid (the next thing to try: find the receive-side check, or hold the terminal state valid).

Tried without effect on the drawing (before the pin mistake was found, so with the memories effectively never selected): the memories filled with 00 or FF (64 KB), network-management frames 0x500..0x7DF every 200 ms besides 510. 12F is received by the catch-all message object (object 31, which takes over the identifier) and read by the CAN driver at 0x9F914 (called from 0x9F1B0); the bytes are not kept raw below 1 MB, so the decoding of the terminal state happens in a later layer that was not found.

**The gate that kept the unit asleep: the supply voltage** (found by following the CAN controller's last control write, `HUD_WORDWATCH=<address>` (the runner's word watch; the merged runner calls it so because `HUD_RAMWATCH` is the byte-range watch of the FR81S work), `HUD_CALLARGS`; the earlier "storage gate" and every symptom below it were secondary). With the memories right (above) the unit sent a burst of frames (5E0, 2F7, 7BE, 7BD, 2C5, 1B3, 373, 330) at 161.6M to 163.7M ticks and then wrote the CAN controller's "off" state (control register 0x80, 0xC00A = 0x18; function 0x9FEE6, caller the network mode switch 0x50AA6): the two inputs of the mode switch are the states of a supply voltage monitor (RAM table 0x2E374, update 0x7927C, thresholds table 0xC86C0 in millivolts from 6.0 to 16.0 V, two A/D channels 0x1D and 0x1B). The monitor starts in state 7 (nominal) and, after its first evaluation about 3.2 s after the start, went to state 0 (below 6 V) because the A/D results it reads from the RAM array at 0x2D450 (one 16-bit word a channel, channel n at 0x2D450 + 2 * (n - 0x17)) keep their start values (300 = about 5.7 V through the table's scaling: mV = result * 3882 * 5000 / 1000 / 1023). The converter (ADCS1 0x1A4: start 0x22, end flag 0x40, polled; no interrupt vector of this program is used for it) completes in the model, but the result register is never read by the code; whatever fills the array in the real unit is not modelled, so **the recipe holds the array at 0x278 (about 12 V)** with `HUD_POKE` (`HUD_ADC=<hex>` models the converter's registers, as HudRun's, for other units). With under-voltage, the unit manager state (0x2E38C / 0x2E390) went 7 to 0, the function processor put the CAN controller to sleep and gave the graphics unit up (state 0x2CCD4 back to 0); with 12 V it stays up: all 979 stimulus frames are read, about 90 frames are sent in 700M ticks (cyclic ones: 2CA, 3CA, 2F8, 336, 439, 5E0, 330, 373, ...), the link goes on to frame traffic and the graphics unit draws.
Facts about the handshake that were found on the way: the function processor's strings `GSSack`, `KSSreq` (0x8C4BE sends it, only when the state record at 0x2CCD0 has +4 = 2 and +8 = 1, the unit having reported itself) and `KSSack`, `GSSreq` are the two directions of the handshake on LUN 04; the graphics unit's frame messages arrive on LUN 02 (CIDs 0x83, 0x85, 0x88, 0x8A, 0x90), the item status messages of the function processor on LUN 01 / 05.

**Pictures** (`mipsrun.py --frames <dir> --frames-every 500`, 70M graphics blocks, 700M function processor ticks, CAN file with 510, 12F, 1A1): with the HUD option strap cleared (`--reg FF1FF468=0`) 5,786 accelerator lists are carried out; the cluster's second window (`window2_*.png`, 960 x 160) shows the dial's texts (km, Time, Temp, the scale numbers) and, later, a screen with the car's outline and "Service indicator not available"; the first window (`cluster_a_*.png`) shows the same blended on a background that is wrong (a renderer or blending gap, not looked at). With the strap set (no HUD option) 3,037 lists and the text widgets only. No HUD picture was saved (the page is empty: the HUD content comes through the polygon-list path `--mep`, which carried out 10 polygons and no pixels; the list format of this build was not checked). Needles and dial graphics are missing too. Pictures of the first run are in the work folder `r2/pic/`.
**Later in the same session**: the operation 110C (OverwriteRLEI32) was missing in the accelerator stand-in (94 lists in the first 70M blocks, 631 in 140M) and is now carried out; with 140M graphics blocks (about 10 minutes of the unit's time at the run's pace, 295 s wall) the second window shows two dials (a 0..300 km one on the left, a 0..20 l/100km one on the right) with their ticks and the clock / temperature texts, the car outline and "Service indicator not available" coming and going; `hmiemu run bmw-6wb` + `probe bmw-6wb ignition on` writes `out/cluster.png` within 290 s (`frames written: cluster 887`). The picture is the **second window** (`window2`, recipe `displays`); the first window is the ambient-light layer: an orange full-surface fill (colour FC4000FF, list 240, surface 0x1661F40) blended through a mask surface (0x17A23A0) that is cleared at list 241 and filled later, so with the mask wrong the blended window 1 shows orange ray patterns (the needle sweeps of rotate operations 3101 into the scratch 218 x 322 and cyan blocks of unknown source); it is left out of the picture. The accelerator list ends carry an empty "3100" entry (all registers zero), ignored. The HUD page (484 x 240 at FF0F0010) is only cleared (fill, every ~300 lists) in these runs: its content (speed, guidance) did not come; the recipe now clears the "no HUD option" strap (FF1FF468 = 0). Developer settings of the accelerator stand-in: `MIPS_GA_OPS=<list>,..|c` (the operations of those lists, `c` = the first 12 of 110C), `MIPS_GA_DST=<lo>-<hi>` with `MIPS_GA_LISTS=<lo>-<hi>` (operations writing into an address range), `MIPS_GA_ROT=<n>` / `MIPS_GA_ROT_FROM`. Not looked at: speed and engine speed from CAN (the shown dials are fuel consumption and range-like gauges; the main dials of this part are physical, the 960 x 160 display is the aux display - unverified), gear.

**Bringing up a sibling of L6 (done for KOMBI-RRBO01, section 14; the recipe below is what was followed)**: (1) units 071c FR @0x40000 (+ the second code area), 071d MIPS @BF000000, 0719 @BFD80000, 071b @BF400000: copy the `l6` entry of `recipe.py` and change the files; the FR image has other addresses, so find the two fixed things by pattern, not by number: the pin table (12-byte entries, find the device table that holds the memory item ranges 0..0x7FF / 0x800..0x17FF and take the select pin numbers from it, section 13 pin table) and the supply-voltage monitor (a table of millivolt thresholds 6000..16000 and two A/D channel numbers; the array it reads from is the RAM array to hold at about 12 V with `HUD_POKE`, 0x278 for the L6 scaling: value * (word at monitor + 0xA) * (word at +0x14) / 1000 / 1023 mV); (2) MIPS: the chip id answer 2D48 (`--ret` at sysPridGet), the strap bits (FF1FF898 bit 26, FF1FF468 bit 5), the integrity check and memory test returns (symbol names, `--ret ...=0`), the interrupt controller bank (`--intc-m`), the link pins, `--exits`, the `--mep` cell (DLBFlush's lui/lw); (3) bring up in this order and check each with the counters: link blocks acked D0 (`HUD_PIN_EXACT=1`), FR `CAN:` line (reads = received, transmitted > 9: if the unit sleeps look at the CAN controller's control writes with `HUD_IOWATCH=C000,C001`), accelerator lists beyond a few thousand, then `--frames`.

**mipsrun.py facts for this set**: the heuristic that inverts a register read 3,000 times in a row (a status wait) corrupted the media processor's window register FF006088 (read once per word by the copy loops of `0x8015AA08`, which store through it): the next store went to an unmapped address and the run died inside `DLBFlush`; the register range FF006080..8F is now exempt. A polygon list that cannot be read is dropped. Developer: `MIPS_TRACE_FROM=1` with `MIPS_TRACE_RANGE=<lo>-<hi>` prints the last instructions run in a range and some registers at a stop.

Open: the needles, dial backgrounds and the HUD page (see Pictures above); the blended first window; what fills the A/D result array in the real unit; the memories' content (blank); the media processor registers of this chip; the gear indicator's own CAN (3FD / 0F3) path was not looked at.


## 14. The Rolls-Royce unit set (`KOMBI-RRBO01`, variant "rr")

State: **runs to pictures through `hmiemu run` (out/cluster.png, 960 x 160: the car picture with "Service indicator not available", the range with the fuel symbol, the outside temperature); the HUD page stays empty (no head-unit HUD terminal data), the main dials are not part of this picture.** The unit is the same program family as the L6 set (section 13) in another build for the same chip generation (MIPS chip id 2D48): almost every setting of section 13 holds with other addresses.
Reproduce: `setup bmw-6wb --variant KOMBI-RRBO01-KOMBI-IK_RR_LL_HUD` (the variants `..._RR5_LL_HUD` and `..._RR6_LL_HUD` name the same units), `run bmw-6wb --json` with standard input open, `probe bmw-6wb ignition on --for 220`; the first picture comes after about 2 to 4 minutes (runs of 240 to 280 s wrote 750 to 880 pictures; a run that shared the machine with other runs wrote none in 240 s). Cars: the Rolls-Royce models of the Ghost, Wraith and Dawn period (the picture shows a Ghost).

**Units** (the newest versions in the data; older versions of 071a to 071d exist and are not used). `0718` (flash loader) and `082f` (boot loader) are not needed.

| unit | version | content | load address | counterpart in the L6 set |
|---|---|---|---|---|
| `071c` | 001_094_006 | function processor application, 640 KB (FR) | 0x40000 | `03c1` |
| `071a` | 001_094_006 | function processor, second code and table area, 256 KB | 0x100000 | `0413` |
| `071d` | 001_094_000 | VxWorks application of the graphics unit, 4 MB | 0xBF000000 | `03c2` |
| `071b` | 001_094_000 | graphics data, 8 MB | 0xBF400000 | `03c4` |
| `0719` | 001_094_000 | the unit's last flash region, 2.5 MB (media processor firmware first) | 0xBFD80000 | `03c3` |

The symbol file (`mips/syms_rr.json`, 5,920 names) is built from `071d` as for L6 (code from file offset 0x1590, loaded at 0x80001000).

**Graphics unit: what is the same and what moved.** Boot code, chip-dependent code and the link layer are the L6 ones. Same addresses as in section 13: `sysPridGet` 0x800011C8 (answer 2D48), `sysCountGet` 0x800011BC, the TLB clearing branch 0x8000124C, the four `mfc0 rt, Cause` sites (0x800099A0, 0x8000C3F4, 0x8000C6D4, 0x8000CC34), `sysGetHUDoption` 0x80006650 (bit 5 of FF1FF468), `PDT_SetTestMode` (logic as L6: bit 26 of FF1FF898; it stores the flag at 0x8030A810, not 0x804035D0), the link pins (select bit 21 of FF1FF840, request line source 2 level byte FF1FD402), the second interrupt controller bank. Moved:

- integrity check (`PDT_CalculateCRC32`) 0x8005F4E8, memory test (called from `PDT_Init`) 0x80060038: both returned at once (`--ret ...=0`);
- `DLBFlush` 0x80126D48 with the drawing library's pointer cell at 0x8044AC4C (`--mep`); `gaExecuteCmdList` 0x800E3E28, its 508-instruction branch-free run starts at 0x800E3ECC (found by `--exits` automatically);
- link functions: `ipcStart` 0x800AB208, `ipcControlTask` 0x800AB860, `ipcHdsActivateSCS` / `ipcHdsDeactivateSCS` / `ipcHdsIsr` 0x800AC0C8 / 0x800AC130 / 0x800AC208, `ipcClkStart` / `ipcClkStop` / `ipcClkIsr` 0x800AB740 / 0x800AB7C0 / 0x800AB800.

The Rolls-Royce part's HUD option is present (strap FF1FF468 bit 5 clear, as the recipe sets it for L6).

**Function processor: what is the same and what moved.** The driver code is the L6 code moved by a few hundred bytes (the first two numbers of each pair below are this build's address, the L6 one in brackets). Same: kernel tick (vector 32), select line (external interrupt 13, port 0x16 bit 2) and request line (port 0x17 bit 5), the receive objects (1A1 1EE 1F6 202 213 21A 21F 23A 2C4 2E4 2FC 314 327 349 34B 34D 380 3A0 3AC 3B0 3BE 3CB 3F9 3FD 402 403 406 408, 12F and one catch-all) and the transmitted identifiers (1B3, 2C5, 2F7, 330, 373, then cyclic ones), the memory device table (copy at 0xC6F8C (0xC6D8C), the select pins 0x27 and 0x16) and the pin table of 12-byte entries (0xC7650 (0xC749C); pin 0x27 = port 0x16 bit 5, pin 0x16 = port 0 bit 2). So `HUD_SPI=50:0:04::2,50:16:20::2`, `HUD_PIN=16:2:29:0`, `HUD_PIN_EXACT=1` and the arguments `40000 32 50000` are the L6 values. Moved:

- **Supply voltage monitor** (section 13, "the gate that kept the unit asleep"): thresholds table of 20-byte entries at 0xC8808 (0xC86C0), monitor record in RAM at 0x2DC90, update 0x7990A, the two channels 0x1D and 0x1B (table at 0xC87E4), scaling words 0xF2A and 0x1388 (as L6). The converter driver (0x66962 calls 0x6764E) takes the result from a RAM word through the channel table at 0xC7540 (8-byte entries, first word = address of the result word); the **array of the result words starts at 0x2CD5C** (channel n at 0x2CD5C + 2 * (n - 0x17); L6: 0x2D450). Without a value there (about 5.7 V) the monitor goes to state 0 about 3.2 s after the start (RAM word 0x2DCB0: 7 to 0, tick 163.5 million) and the controller puts the CAN controller to sleep after a burst of 7 frames. The recipe holds the 8 words at 0x278 (about 12 V) with `HUD_POKE`; then about 90 frames are sent per 700 million ticks.
- RAM flag 0x2A059 (converter enabled) is 1 in the run; the mode words at 0x2CC68 + 4 * (n - 0x17) are 0 (direct read path).

**The link: the function processor's step is 3000 ticks per step (`FR_IPC_STEP`; L6 and the others 6250 do not work here).** With the L6 step every handshake block of the graphics unit (the manager request, text `GSSreq`) was answered by the function processor's own first block (five payload bytes) but the graphics unit never wrote its acknowledge byte: 49 blocks in 70 million graphics blocks, no frame traffic, no drawing beyond the start-up lists. Reason found with call logs of the graphics unit (`--log-call` on the link functions): this unit has data ready before the first transfer (the function processor's answer to the graphics unit's diagnosis request), so it loads its first 16-byte chunk and raises the request line **while the select line is still low**. The graphics unit's control task (state 1, polling every 0.8 million blocks) takes the raised request as "the unit wants to talk", raises select (`ipcHdsActivateSCS` from 0x800AB970, clock start 1094) and treats the request falling edge that the unit's select handler produces as "request withdrawn": it drops select (`ipcClkStop`, `ipcHdsDeactivateSCS`, state 2) and starts a short timer (165). The function processor loads the first chunk of its block again right after that. If that happens **before** the timer ends, the request edge of chunk 1 comes before the next select, and the graphics unit then sees only three of the four edges of a block (its edge counter starts at the select), times out and never acknowledges. At the L6 step the emulated function processor was too fast against the graphics unit's stretched timers; at 3000 ticks per 1200 graphics blocks its chunk comes after the select. Verified only by outcome, and the outcome is timing-sensitive (pair runs of 120 million graphics blocks, 1,200 graphics blocks per step; blocks the graphics unit sent, acknowledged D0 / E1 / not at all): step 6250 none acknowledged, 5000 1,327 D0, 4000 611 D0 and 1,765 E1, 3500 11 D0, 3000 848 D0 and no other, 2500 5 D0, 2000 none. The recipe uses 3000, with which every `hmiemu run` so far came up (the live runs add wall-clock timing). The explanation above fits the order of events in the logs but does not explain why 5000 works; real hardware timing was not measured. (An earlier attempt, a FIFO flush message from the function processor's FIFO reset, removed one stale chunk but did not change the outcome and was dropped.)

**What runs** (`hmiemu run`, ignition probe; counters of a pair run of 400 million graphics blocks with the stand-in MOST chip): link blocks acknowledged D0, manager handshake complete, the function processor sends its items (LUN 01), 2,570 accelerator lists with operations 1102, 1104, 1107, 110C, 110D, 1112, 1114 and the empty 3100 entry (no extra operation was needed; `not done {}`); `MIPS_GA_OPS` lists nothing unhandled; no rotate operations 3101 (L6 has 60), so no needle sweeps are drawn. 4,400 CAN frames received, 494 sent in 240 s.

**Pictures.** The cluster display (960 x 160 at the page in main memory, `FF1F0010`) is made of two windows as in L6, but in this build the first window is transparent black (a fill with 0), so the picture is the second window alone. `mipsrun.py` saved the second window only when the first page had content; it is now saved whenever the display controller's second-window registers are set. Screens seen: the car picture with "Service indicator not available" and the outside temperature; the range with the fuel symbol and the temperature (the unit cycles through them). The main dials of the Rolls-Royce cluster are physical (not part of this display), speed and engine speed did not change the picture (unverified: no digital speed on this display).

Checked after these changes (`hmiemu run`, 280 s, ignition probe): the F10 set still writes cluster and HUD pictures (887 and 890) and the L6 set its cluster pictures (871, one HUD picture); the changes to shared code are the `mipsrun.py` window rule above and the per-set link step (`FR_IPC_STEP`).

Open: the HUD page (484 x 240 at FF0F0010): cleared only; `probe guidance` (the MOST stand-in sent the terminal set-up and a manoeuvre, state "manoeuvre") together with speed 120 produced no HUD picture in a 280 s run (the unit's HUD terminal function block, section 8, was not examined for this build); the real timing of the link; the blank memories' content (as L6); which of the variants `RR`, `RR5`, `RR6` differ in coding (the units are the same); the first window's alpha handling if a later screen uses it.
