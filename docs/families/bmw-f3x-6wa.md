# Family `bmw-f3x-6wa`: BMW F2x/F3x cluster, option 6WA

On variants with HUD both processors run the real firmware, joined by their link, and draw the
cluster display and the head-up display (HUD). Speed from CAN reaches both, with a stand-in for one calibration table. Most
other contents show their "no data" forms because coding and the unit's data block are blank. The ARM side carries a MOST stack
and the HUD terminal (FBlock 0x82): it attaches to the emulated MOST network and serves the registry (section 10); see section 10 for HUD routing and section 11 for the variant without HUD.

Terms: **FR** is the Fujitsu FR family of 32-bit microcontrollers (big-endian); **ARM side** the ARM926 graphics processor
(Fujitsu MB86R01 "Jade" family); a **display list** is a buffer of command words the graphics controller draws from; **HUD**
is the head-up display; the **link** is the connection between the two processors. See
[mini-f5x-hud.md](mini-f5x-hud.md) for the same architecture in its more advanced form.

## 1. What the unit is

Logistic name `KOMBI-CT_M_01` (Continental), the "Mid" cluster with option 6WA on F2x and F3x. With a HUD, the HUD has no control
unit of its own (F10 and F25 have one, `HUD-03`; see [hud-03.md](hud-03.md)): it hangs on the cluster as in the MINI. The hardware
variant decides which software set is used (variant 000009C4 without HUD, 00000B05 with HUD).

Same two-processor design as the MINI cluster, an older software generation: the ARM side has **no INTEGRITY**, it is a small
kernel that copies itself to RAM at 0x42300000.

| unit | what | target address |
|---|---|---|
| `swfl_0000110f` | Application "KSS" for the HUD variant: FR processor, NRV-packed | 0x40000..0xDFFFF and 0x120000..0x13FFFF |
| `swfl_00001115` | ConfigData | 0x140000 (a 16 KB block of blank bytes) |
| `swfl_00001112` | CC data (the FR code calls into it) | 0x144000 |
| `swfl_0000110c` | Application "GSS": ARM926 graphics processor | 0x10040000 (2 MB) |
| `swfl_00001118` | graphic data | 0x10240000 (14 MB) |
| `btld_00001106` | boot loader (FR) | not run |

(KSS and GSS are the names in the unit descriptions for the function-processor and graphics-processor software.) The sets for
the F8x M are `swfl_000025a5..25a9` (variant `ct-m-02`, section 9); the 2018 redesign (`KOMBI-CT_M_RD1`, `swfl_00003c4c..3c50`) is a different chip, see
[other.md](other.md).

Unpack: the three FR units into one flat image; the ARM units separately; each follows its own description file.

**Which cars, which set (PSdZ 4.59.40 KIS, series F020).** The HUD parts (`_H_` in the name: `KOMBI-F3X_LL_B5_H_U`, `..._US_B5_LM_H_U`, `..._RL_D6_H_U`,
the LCI `KOMBI-F3XCLL_B5_LM_H_U` with hardware 00001454/00001455) all take `110c 110f 1112 1115 1118`. Parts without HUD take `110b 110e 1111 1114 1117`,
the "F" (black panel) parts `110d 1110 1113 1116 1119`. Chassis: F20-F23, F30-F36 (and F80/F87, F45/F46, F48/F49, F52 in other series). F30 and F34
LCI cars use the same part family (`F3XCLL`); there is no separate "MCI" part family in the data (a text search of KIS finds no part name with MCI).
The 2018 F2x redesign cluster `KOMBI-CT_M_RD1` (F20-F23 and F87 only, no `_H_` part) is another chip (family `ct-halo`); its unit `3c4d` also names
a MOST driver and an FBlock registry (`IOD_MLB`, `MOST DIM Kernel Driver`, `NHI internal fblock registry`), which fits the F20 2018 black-panel
cluster of issue #63 showing directions without HUD (unverified which part that car has). The F25 X3 (issue #9) has no `KOMBI-CT_M_01` part
(its clusters are `KOMBI-JCI_B_01`, `KOMBI-L6BO`, `KOMBI-FPK_BO` with a HUD-03 unit), and its terminal's surfaces differ (0x15/0x16 at 286 x 150).

**The HUD terminal is in this cluster's ARM unit** (evidence, ARM unit 110c 002_120_012, offsets in `arm.bin`):
- the FBlock 0x82 function list at 0xE667C (entries `fid, 0x423D0180`): 200 201 203 204 205 20E 210 211 215 218 219 21B 21C 21D 21E 21F 220 226 227 229
  22B 247 300 C01..C09, end FFFF, after an entry with FBlock id 0x82 at 0xE6628; a second copy of the list at 0x7AD38. The non-HUD unit 110b and the
  black-panel unit 110d (002_120_012) have the same list (0xD70C8), so the terminal exists without HUD too;
- the widget table at 0x8DE00..0x8E570 holds the sizes the plugin's hud-probe read with ImageGetSize (C04) from `82/00 at 0101` in the F30 of
  issue #36: 250 x 27, 120 x 72 (six times), 250 x 116, 62 x 20;
- the MediaLB driver (Thumb code near 0xF3700, registers 0xFFF61004.., the block at 0xFFF60000) and SMSC NetServices (start-up ready bits,
  setter at 0x73AF8, accepted chip versions OS81050 / OS81060 at 0xE7340);
- in the emulator (section 10) the unit announces NetBlock FBlockIDs `06/60 82/00 E0/00` and asks the registry for 05, 06/F0, 52, CA, CD/01, D1/02, DF/01.
The earlier statement here that no unit names a MediaLB driver or FBlock was wrong: the code has no such strings, only the numbers.

## 2. FR side

- Reset vector at 0x403FC leads to 0x40400; the vector table is at 0x40000.
- **Boot ROM**: calls into 0xBF00..0xBFFF return at once (the image calls 0xBF60 once); the runner treats that range as ROM.
- Timers: first runs raised vectors 32 and 36. Later found: vectors 36 and 37 are reload timers 4 and 5 used as **receive time-outs**
  for the two link ports (handlers 0x55FAE and 0x55FC2, then 0x55C50(port)), not periodic timers.
- CAN: the controller is set up with 30 receive objects (0A5, 12F, 163, 173, 1A1, 21F, 23A, 297, 2C3, 2C4, and more). The cluster
  transmits 1B3, 2C5, 2CA, 2F7, 2F8, 328, 330, 373, 439, 560 (network management) and 5E0.
- EEPROM and coding: not modelled yet; blank.
- Speed: the FR side takes it from CAN 1A1 (RAM 0x31EB0; RAM 0x36068 = km/h times 10; the stepper values change with it).

## 3. ARM side

- The kernel runs after four runner options that differ from the MINI: the TCM region registers (p15 c9) written by the start-up
  code are skipped; the first interrupt controller sits at **0xFFFFFE00** (the top page is mapped up front, because mapping it from
  inside the unmapped-access hook fails in the emulator); the vector register must return the table base plus 4 times the source
  (the image jumps through `ldr pc, [0xFFFFFE20]` into a table of branches at 0x432C0220); and the exception vectors are written into
  the chip's RAM at 0x01000000, which shows at address 0.
- **Graphics memory** is the SDRAM seen 0x10000000 higher: list addresses are 0x50xxxxxx.
- It sets up a MediaLB block at 0xFFF60000 (two channels, 0xE000E000 and 0xE200E200 at +4C and +6C), 0xFFF61000 (+0C = 0x9FF, +10 =
  0x440, +14 = 8) and 0xFFFD0000. It switches its three 16550 ports off (0xFFFE1000, 0xFFF43000, 0xFFF44000: interrupt enable 0) in
  the first pass; the link then uses two of them (below).
- The kernel hands the graphics controller 409 display lists in the first 800 million ticks (clears of surfaces: 640 wide, 512 x 512
  work surfaces, small 128 x 77 and 192 x 17 ones).

## 4. The link: two serial pairs, 50-byte blocks by DMA

Corrects an early reading in which the link looked like a synchronous serial channel on the FR side (the data goes out as 16-bit
writes to port 72 there; that was a driver's set-up and the DMA model does the rest).

**FR side.** USART 70 and USART 78 are plain asynchronous ports; the data never passes the CPU. Four DMA channels (DMACA / DMACB at
0x208.., addresses at 0x1008..): channel 1 reads port 70's data register into RAM 0x28D9C, channel 2 reads port 78's into 0x28D38,
channels 3 and 4 write 50 bytes from 0x28C64 to port 70 and port 78 in turn, about 8 ms apart. Vector 142 is the DMA interrupt
(handler 0x6D3F2; end status = bits 17:16 of DMACB both set).

**ARM side.** The DMA controller is at 0xFFFD0000 (channel n at +0x10 + 0x10 n, interrupt sources 16..23 of the first controller):
channels 0 and 2 read 50 bytes from UART 0xFFF43000 and 0xFFF44000 into 0x010014C8 and 0x01001590; channels 1 and 3 send 49 bytes
from 0x01001091 to the same two ports after the program has written the first byte itself; channel 6 reads 8-byte blocks from UART
0xFFFE1000 (not looked at).

**Timing rules that make it work** (all of them timing of "a block has arrived"):

- FR: a full 50-byte block ends the DMA channel (vector 142; the driver only marks "data there" and stops the channel). The port's
  time-out timer (vector 36 or 37) must run out **after** that: its handler re-arms the channel and calls the receive callback
  (0x5550A / 0x55514, then 0x556D4). Both at once, time-out first, leaves reception off. The runner asks the timer 2 ms later. The
  runner's "polled register without change" aid must not flip the DMA and port registers, and reads of the data register by the
  CPU must not consume link bytes.
- ARM: after a sent block it wants the 16550's transmitter-empty interrupt **exactly once**: its handler treats an interrupt with
  nothing pending as a line error and closes the port, so the model withdraws the request at the read of the identification
  register. After a received block it wants the port's time-out timer: the PWM-block timers 0xFFF41000 (UART 0xFFF43000, second
  controller source 13) and 0xFFF41100 (UART 0xFFF44000, source 14), acknowledged at +0x1C.

**Frame format.** Block of 50 bytes. Byte 0 = 1 starts a message, bytes 1 and 2 are its length, the rest payload; a message
continues in frames of type 2, 3, and so on. The first message each way is the two bytes 10 70 (the idle/keep-alive message,
sent on each port in turn when there is nothing else; 67 of them in a 9 s run). Acknowledgements are 02 0E and 03 09.

**Message content**, put together across both ports in time order (a message is spread over the two ports' blocks in turn): a
sequence byte, the content, and a CRC-8 (polynomial 0x07, start 0) over both. Three kinds of content:

1. `00 <len16> <record>`: records. `0C <id> ..` is the status of a property (ids A0, A2, A3, AF, B1, B7, C1, C3, C5, C8, 57, 58 seen);
   `06` and `07` are registrations.
2. `0E <n> <len16> ..`: blocks of configuration.
3. **Tagged items**: a one-byte id followed by the item's fixed number of bytes, ids 07..48, sent at start and on change. Item 08 is
   three trip values; items 1D, 22, 34, 35, 37 and 3D are "not valid" values (0xFFFD or 0xFD) in the runs.
   **Item 0x16 is the speed for the HUD and the display: two 16-bit values, km/h times 10 and mph times 10.**

FR to ARM carries a periodic 79-byte message that is identical at 50 and 100 km/h. The first display data from the FR side are
messages starting 00 0E, 01 0E, 00 06 and 01 05, up to 209 bytes.

## 5. Speed and the calibration table

The HUD stayed at "0 km/h" while the FR side took the speed from CAN. Cause:

- On the FR side item 0x16 is filled by the routine at 0x862DC from RAM 0x31E78 (the shown speed). That value comes from a filter
  object at 0x36188 (routine 0x815EC: input 0x360D6 = the CAN speed times 10, a low-pass at +2, the shown value at +4, refreshed
  every fifth call).
- The shown value passes a **six-point table**: x values at the address held in [0x1290F8] = 0x14D4F8 and y values at the address held
  in [0x1290FC] = 0x14D504 (routines 0xCDCFE and 0xCDD9C, linear between points): the speedometer's characteristic.
- 0x14D000..0x14D688 is **data flash that no software unit fills**. The units end at 0x147FFF; "ConfigData" is a 16 KB block of blank
  bytes; 255 different addresses in 0x148000..0x15FFFF are referenced by the code, most in 0x14D000..0x14D688, a parameter block.
  Blank, the table gives 0 for every speed.
- Stand-in: a 1:1 table (0, 60, ... 300 km/h) is written there. **The car's own table, with the speedometer's lead, is not in the
  data.** The rest of that block is blank, which is the likely cause of the other "no data" forms (clock, temperature, trip values).

With it the HUD and the display show 50 and 100 km/h correctly.

## 6. How the pictures are made

The frames were drawn all along; the renderer had missed them. In this software's lists the copy commands (0F, 1F) give source and
destination **without the graphics memory's base** (base values 0x01A3B5C0 and 0x00119000) while the frame-buffer register carries
it (0x50119000); the renderer adds the base to any address below it.

| what | size | where | notes |
|---|---|---|---|
| cluster display | 640 x 160, 8 bit | two buffer pairs: 0x50100000 / 0x50119000 and 0x502C2000 / 0x502DB000 | in each pair one buffer is the mask, the other the content |
| HUD content | 512 x 128 | 0x509C0000 and 0x50A00000 | |
| HUD frames | 512 x 240, 8 bit | 0x50312000, 0x503C6000 | the content warped by about 2600 textured trapezoids |
| HUD frames | 512 x 240, 16 bit | 0x50330000, 0x5036C000 | |

The HUD is on **without any coding poke** here, unlike the MINI. Content seen: display mask and content ("+50.0" outside
temperature, "--:--" clock, "----", odometer 999999, trip 000.0, the check-control text "Instrument cluster"), the second
buffer pair, the HUD content mask and content ("0 km/h", later the real speed), and the warped HUD frames. Drawing commands are as
for the MINI (see [mini-f5x-hud.md](mini-f5x-hud.md), section 6): the renderer prints a summary of the commands by type and frame
buffer.

## 7. Inputs

CAN is the only input explored. It is taken from a file (`run_live.sh <file>`) or live from the CAN port (`LIVE=1 run_live.sh - <tag>`: the port is announced in
`<work>/bmw-f3x-6wa/run/ports.json`; `probe bmw-f3x-6wa ignition on`, `probe bmw-f3x-6wa speed 50` and the app's panel use `controls.json`). Live frames reach the FR side one at a
time, at most one every 12,500 ticks (`HUD_CAN_GAP`), from the moment its interrupts start. Checked: `LIVE=1 run_live.sh - <tag> 350000000` (about 2 minutes)
with `probe` ignition on and speed 100: the FR side took every frame, sent 498 (560 among them) and the HUD content showed "100 km/h".

The ARM side also runs on QEMU (`ARM=qemu`, board `minijade`, see ARCHITECTURE.md): checked with `ARM=qemu LIVE=1 run_live.sh - <tag> 175000000 3000` and `probe`
ignition on and speed 100: link blocks both ways, the HUD content shows "100 km/h" (the speed glyphs are copied into the HUD content buffers 509C0000 / 50A00000
at the same points of the list sequence as with the ARM runner). The DMA receive time-out must be about 1.9 ms of virtual time: at 40 microseconds the firmware
stops drawing after the start-up. With the C runner on the FR side as well (`FR=c ARM=qemu`) 12 s of virtual time take 24 s and the HUD shows "100 km/h". With the MINI's drive file: 1A1 gives the speed (after the calibration stand-in). 287 (speed
limit), 289 (cruise) and 33B (warning) are received by the FR side (60 frames each in a run) and the HUD does not change: as on the
MINI these contents need their coding, and here nothing is coded. A network-management / terminal-status feed like the MINI's
(12F, 510) is used.

## 7.1 Set-up and run

`setup bmw-f3x-6wa --psdz <folder>` unpacks units 110f, 1115, 1112 (FR side, put one after the other into `fr_flat.bin`: 0x40000, 0x140000, 0x144000), 110c
and 1118 (ARM side) and builds the QEMU board's flash (`jade/flash.<n>.bin`, `jade/flash.txt`); all identical to the lab's files. `run bmw-f3x-6wa`
(hmiemu/run_cmd.py `FrJadeRun`, settings in hmiemu/families/bmw_f3x_6wa/recipe.py) starts, at the first CAN frame, the FR side on the C runner with the
speed table stand-in of section 5 and the ARM side on the QEMU board (`-icount shift=1`, DMA link with its 1.9 ms receive time-out, SDRAM written out every
second of virtual time) and the live renderer hmiemu/run/jadelive.py; it opens power and CAN ports (no MOST). The cluster display is the 640 x 160 content
buffer pair 502C2000 / 502DB000, the HUD picture its content buffer 50A00000 (512 x 128, before the warp), both 8 bits a pixel shown grey.

Checked (`run` in a work folder set up from the PSdZ data, `probe` ignition on and speed 100): the first pictures within a few seconds; the HUD showed
"100 km/h", and "50 km/h" about 20 seconds after `probe` switched to 50; the cluster display "+50.0", "--:--", "----", "999999", "000.0" and "Instrument
cluster". 120 seconds of run gave 18 cluster and 4 HUD pictures (a picture is written only when it changed); the run stopped with all its processes on end
of input.

## 8. State today

Works: FR side and ARM side both run, the link carries 947 blocks FR to ARM and 391 back in a 6-minute run, 88 display lists draw;
the cluster display and HUD show their own content; speed from CAN (with the stand-in table).

Open:

- Coding data and EEPROM: not modelled; the "no data" forms for clock, outside temperature and trip values.
- The calibration block 0x14D000..0x14D688 beyond the stand-in speed table.
- Other CAN contents (the link's tagged items 07..48 were found, only item 0x16 was identified).
- MOST: the network comes up (section 10), but the HUD terminal's calls (probe guidance: ReleaseInstance, CreateInstance, the frame set-up,
  texts, polygons) get **no answer at all**: nothing on the packet channel (MediaLB channel 3 stays silent), no error on the control channel, and
  nothing drawn in the HUD or cluster buffers. Not found yet: what makes the terminal take calls (an HMI state, the navigation's 276/D10 status,
  MOST High on the packet channel as on the MINI F54, the answer to 52/CFF that the unit sends with `01 00 5E 00 B8 03`). C05 pictures were
  therefore not drawn. The cars of issue #36 (terminal answers `op d`, nothing shows) may share this cause; unverified.
- HUD contents with coding: 287, 289 and 33B received but not drawn without coding.
- A run takes about 2.5 minutes for 350 million FR ticks and 165 million ARM blocks.

## 9. Variant `ct-m-02`: KOMBI-CT_M_02, F8x M cluster (with HUD)

Logistic names `KOMBI-CT_M_02-KOMBI-F8X_{LL,RL,US}_B9_M_H_U` (the data has this one software set only; "H" marks the HUD
variant, as in the F3x names). Hardware codes of the part: 00000B05 (the HUD hardware of section 1) and 00001F8F.

**Units** (same roles at the same addresses as section 1; newest versions 002_117_045 for the FR units, 002_117_055 for the ARM units):

| unit | role | target address |
|---|---|---|
| `swfl_000025a5` | FR application | 0x40000..0xDFFFF and 0x120000..0x13FFFF |
| `swfl_000025a9` | FR configuration block | 0x140000 (16 KB; **not blank here**, unlike `1115`) |
| `swfl_000025a7` | FR check-control data | 0x144000 (16 KB) |
| `swfl_000025a6` | ARM application | 0x10040000 (2 MB) |
| `swfl_000025a8` | graphic data | 0x10240000 (14 MB) |
| `btld_000025a4`, `flsl_000025aa` | boot loader and flash loader | not run |

Set-up (`setup bmw-f3x-6wa --variant KOMBI-CT_M_02-...`, recipe `hmiemu/families/bmw_f3x_6wa/recipe.py`) unpacks them into
`<work>/bmw-f3x-6wa/ct-m-02/` and writes `fr_flat.bin` (the three FR units from 0x40000, gaps FF, 0x108000 bytes), `arm.bin` and `gfx.bin`. The run
scripts take `VARIANT=ct-m-02`. The scan registry assigns both part families (`KOMBI-CT_M_01`, `KOMBI-CT_M_02`) and the five new unit numbers to this family.

**What is the same as `ct-m-01`** (checked by running it, with the unchanged `run_live.sh` and the MINI's drive file):
the FR reset vector and vector table; the boot ROM stand-in range; the timer vectors; the CAN controller (same C_CAN, 30 receive objects; the receive
identifiers are the same set: 0A5, 12F, 163, 173, 1A1, 21F, 23A, 297, 2C3, 2C4, 2E4, 2FC, 30B, 30F, 314, 327, 342, 34D, 34F, 368, 36A, 380, 3A0, 3A7, 3B0,
402, 403, 406, 408; the cluster sends 1B3 first); the two serial pairs with 50-byte DMA blocks on both sides (FR USART 70 and 78, ARM UART 0xFFF43000 and
0xFFF44000, same DMA controller and time-out timers, the same `--dma`, `--uart-tx`, `--dma-timeout` options work); the ARM kernel (RAM copy now at
0x42400000 instead of 0x42300000, so the machine code is a different build, but the same start-up, the same first interrupt controller at 0xFFFFFE00 and the
same interrupt levels; the same MB86R01 graphics controller, with lists at 0x50xxxxxx); the frame layout (cluster display 640 x 160 in two buffer pairs
0x50100000 / 0x50119000 and 0x502C2000 / 0x502DB000; HUD content 512 x 128 at 0x509C0000 / 0x50A00000; HUD frames 512 x 240 at 0x50312000, 0x503C6000,
0x50330000, 0x5036C000); the link frame format and its message kinds (send CRC-8 as in section 4); the **speed calibration table at 0x14D4F8 / 0x14D504**
(the same two addresses, pointer words at other places) so the `CAL` stand-in applies unchanged.

**What differs:**
- The tagged items of the link are numbered differently and fewer (ids 07..2F here, 07..48 on `ct-m-01`); the speed item (two 16-bit values, km/h x 10 and
  mph x 10) is **item 0x14** here (0x16 on `ct-m-01`): at 50 km/h from CAN 1A1 the link carries 500 and 311, so the CAN speed reaches the ARM side.
  Item ids shift by build; find an item again by its size and position in the sequence.
- The table blocks (warp data for the HUD) go in tagged items 0x0C (blocks 0..7) here, 0x0E on `ct-m-01`.
- The ARM software is the M variant: a welcome animation for the cluster (about 4.4 s of virtual time, 20 lists of about 1300 words at 25 pictures a second),
  and state machines for an M HUD (tachometer, shift lights, gear, current speed, night vision, brake, ...; names `TS_HudControlGen`, `Logic_*Hud`,
  `RM_*Hud`: the HUD control has availability (coding), selection and terminal states and an A-G / M design choice).
- The link needs longer to come up: the function processor restarts its start-up exchange three times (at about 0.1, 0.55 and 3.9 s of virtual time;
  the ARM side is busy with the welcome animation) before the tables are through (4.3 s); on `ct-m-01` it is through after 2.1 s.

**What runs today:** both processors run the real firmware and are joined by their link (about 660 blocks in a 10 s run); the cluster display is
drawn (outside temperature, clock, odometer, trip, check-control text in their "no data" forms: the same content as `ct-m-01`); CAN speed reaches the ARM
as above. Run: `VARIANT=ct-m-02 FR=c LIMIT=200 run_live.sh <can file> <tag> 500000000 250000000` (about 1 minute; the ARM runner is the limit).

**Open: the HUD stays dark** (no warped frames; the HUD content buffers hold no text). Findings so far:
- Not a missing link item: in a replay of the recorded link into the ARM side alone, no single tagged item set to zero changes anything on the working
  `ct-m-01` (its HUD frames come from the init exchange and the table blocks alone). The HUD decision is in the **coding block** that the function processor
  sends in its first message (the 62-byte block starting at the function processor's RAM address 0x28739; the other bytes are not coding). With the
  block as the function processor builds it, the ARM side stays without HUD frames after its welcome animation. Replaying the link with **either of two
  bytes of that block changed** (offset 16 and offset 55 from the block start, in the ARM-side struct and in the link; changing either byte to many other
  values, including all-zero and all-FF) the ARM side draws HUD frames (about 1400 warp commands in a 6 s replay); some changes (a few single bits) leave it off.
  So the HUD is switched off by the exact combination the function processor derives from its stored configuration with blank storage; coding must supply
  the HUD bits (not found yet which bits mean HUD: the values map onto equality tests, not onto one flag).
- The same two bytes written inside the function processor (`HUD_POKE=@31000000,28749=<v>`) do not give the same result in the live pair: the HUD pipeline then
  cycles (its four frame surfaces are cleared every 0.4 s) and the welcome animation is gone, but no warp commands follow. Open: which state of the
  function processor the ARM side waits for in the live pair (EEPROM / data-flash defaults: reading the blank data flash as 0x00 or as 0xFF changes the block
  slightly, one byte, and not those two).
- Where the two bytes come from: written by the function processor's serializer (routine 0x58EFE and the byte store at 0x58F80, tick about 30.8 million after start)
  from getters; the source variables are not identified.
- Replay tools used (dev only, not in the repository): messages assembled across both ports, CRC-8 repaired after a change (`hmiemu/dev/f30patch.py` does
  the same for named byte strings).

## 10. MOST over MediaLB

The run has a MOST port. The board's MediaLB model (`JADE_MLB=FFF60000:1:29`) is the MINI's block; on this kernel its interrupt is **source 29
of the second controller** (FFFB0000), found from the controllers' level registers (enabled there: sources 0, 13, 14, 17, 18, 29); with the
MINI's source (third controller, 6) or none the ARM side stalls after its first MediaLB message and draws nothing. No JADE_MLB_ISR (no INTEGRITY).

The chip stand-in is `hmiemu/ports/inic_6wa.py` (recipe `INIC_MODEL`, run_cmd passes it to inic_server.py): the MINI digital one plus a report
of **50F**. The NetServices here speak like the MINI digital unit's (synchronise `C0`, EHCIState 01 02, the chip's reports, watchdog 309 every 0.4 s,
memory reads of 0x1000004E). Without 50F the second-stage ready bits (halfword 0x43D622F8) stay at 0x12F and the unit starts over every 3 s;
with it they reach 0x1FF and the unit sets EHCIState 02 (attached) about 1 s after its first synchronise.

Then, with `probe bmw-f3x-6wa guidance` (controls.json `guidance`, the MINI F54 layout): the unit announces `82/00` in its FBlockIDs, asks the
master's registry, subscribes to 52/276 and 52/D10 and asks 52/CFF; the probe's session starts and sends the terminal calls. They are not
answered (section 8). Checked with a 80 s run (`hmiemu run` + `probe ignition on` + `probe guidance`); the speed display keeps working.

### 10.1 Where the terminal's calls go (traced)

ARM addresses are run-time addresses: **run time = offset in `arm.bin` + 0x422E9B40** (found by matching the RAM image against the file).

- The FBlock table entry at 0x423D0168 (file 0xE6628: FBlock 0x82, instance 0) points to the function list 0x423D01BC (file 0xE667C). Every function
  shares one operation list, 0x423D0180 (file 0xE6640): operations 6, 8, 0 and 1, all with the same handler 0x42317809 (Thumb). That handler calls the
  generic message routine 0x4231747E, which hands any FBlock other than the INIC's to 0x42309340 and from there to 0x4230C234. 0x4230C234 copies the
  message into a fresh buffer and posts it (0x42310AC0) to the message port held at 0x43D653C4 (value 0x004F0203 in the runs; the port's state bytes
  at 0x43D653C0 are 01 03 = open). Only this module (0x4230BF00..0x4230C860) refers to that port, so the receiver is reached through the OS's
  message passing, not by a direct call. Which task (or the function processor, over the link) owns the port is not found yet.
- **The calls arrive there in the emulator.** With the QEMU debugger port (`HMIEMU_DEV_QEMU_ARGS="-gdb tcp::<port>"`, lldb with arch armv7), a breakpoint
  at 0x4230C234 was hit for each of the probe's CreateInstance calls (source 0100, FktID 200, FBlock 82, instance 0, operation 6) and for E0/00 messages.
  The buffers are freed again soon afterwards, so the receiver takes them. Calls sent as single MOST High messages (`INIC_MHP`, 82.00.C04.6 and
  82.00.200.6) are taken too: the unit starts the connection (F2 `41 02 02 03EE 0FA0`) and acknowledges the block.
- **No answer comes back on either channel.** On the MINI F54 the answers come on a MOST High connection that the cluster opens to the sender.
  Here no such connection is opened and the unit sends no packet at all. So the stop is behind the message port: the receiver takes the call and
  neither answers nor draws.
- Not tried yet: other answers to the unit's 52/CFF SetGet (`01 00 5E 00 B8 03`; the probe answers `00`) and other values of 52/276 and 52/D10.
  Issue #36's hud-probe trace shows that in a car the terminal does answer ImageGetSize (C04) for the handles 2..0x16 with the sizes of section 1.
- **The terminal answers on the control channel in some cases.** With control-channel calls from the stand-in's script (`INIC_SCRIPT`):
  HUDSelection C01 Set `FFFF` gives Status `7C79` (the value stays 7C79), C01 Get gives `7C79`, and KombiSelection E0/00 702 Set `FFFF` gives
  Error `06 01` (parameter 1 wrong). A CreateInstance (200, sent as a MOST High message) with the made-up name "Test" got ErrorAck `00 01 02 01`
  on the control channel about 5 s later. The probe's CreateInstance calls with the CIC names got **no error**, so they may have been accepted
  with their results waiting for a MOST High answer connection that the unit never opens. Unverified.
- `probe guidance` sends the vector arrow (AddPolygon on handle 5, texts on 2/3/4, the MINI F54 layout). No arrow or text appeared in any
  HUD or cluster buffer (`out/hud.png`, the 512 x 240 warped frames 0x50312000 / 0x503C6000, the cluster pairs).
- `controls.json` `guidance.cff_answer` (new; `echo` answers the cluster's 52/CFF request with its own data) did not change this.
- The function processor is unlikely to host the terminal: its image has no table of the terminal's function IDs. Whether the message port at
  0x43D653C4 leads over the link to the FR side was not checked (`HUD_LINK_INLOG` wrote nothing with the installed frrun).

### 10.2 Where the terminal calls go (debugger)

Addresses are 110c run-time addresses (arm.bin file offset + 0x422E9B40).

- 0x4233b26a takes every 82 and 52 call, copies it to 0x432d34a0 and runs the dispatcher at 0x4233aef2.
  The calls are handled inside the ARM side and never cross the link to the function processor.
- CreateInstance finds all 21 "cic" names with the handles that hudterm.py uses (1.GuidingIcon = 5, ComingStreet = 2,
  Distance = 3, Unit = 4, Bargraph = 22). Every call in `probe bmw-f3x-6wa guidance` (200, 22B, 219, 21B, 21C, 226, 229,
  210, 220, 21D on handle 5, 227, 204, C07) gets result 0 from 0x42319e40. No error answer is sent.
  Each call is posted through 0x42311d88 / 0x42310ac0 to the queue at 0x432d6778.
- 52/CFF goes to 0x4233ae7e. That function branches on a state byte at 0x43562d74 (it handles 0, 1, 3 and 4; the run
  holds 5) and on the word at 0x43562d4e (0 in the run), then raises HMI events 0x2B4/0x2B5/0x475/0x476.
  A quick test forced the state byte to 1, 3 and 4 (and the word to 1) with lldb: the HUD picture stayed speed-only.
  The real source of these values has not been found, and no coding byte has been matched yet.
- Open: the reader of queue 0x432d6778 (the drawing side), and the coding values that HUD navigation needs, matched by
  meaning to the MINI / 6WB HUD parameters.

### 10.3 HUD routing state and its source (debugger)

- Queue 0x432d6778 is not the drawing path. 0x42319e40 builds the MOST Result answer to the head unit
  (0x42311d88(0x82, ...)) and posts it to the sender queue at 0x432d6778.
- Drawing calls carry a target byte (call record +9) that 0x4233abb0 sets. Local items (204, 20E, 210, 216..21C, 220,
  227, 229) get 2. All other calls get the state byte at 0x43562d74.
- 21D (handler 0x4233ad82): handle, item, type, count, points, as our plugin sends it (the plugin's src/hud.h polygon(): no extra
  byte). The handler's status 2 is the normal route on to drawing. Status 4 is a special case for a count of 1.
- The state byte is set by 0x4233a62c from three values:
  - 0x43562d88 and 0x43562d89 must both be 1, otherwise the state is 5 ("not available").
  - The word at 0x43562d4a picks state 1; if it is 0, bit 0x400 of 0x43562d8a picks state 0, otherwise the code
    raises events 0x2B4/0x475.
  - All three are copied by 0x4233b1fc from a 16-byte record at 0x43562e6e, which 0x4234ed42 receives from the
    function-processor side (buffers at 0x020067xx and 0x020069xx).
  - In the run the record is `797c ff3f 06 96 01 00 00 40 33 30 ...`. Byte 7 is mostly 0 (now and then 1), so the
    state is 5.
- Forced in the run: holding record bytes 6 and 7 at 1 gives state 0. Holding the state at 1 or 3 on every routing
  read did not change the HUD picture (3 frames in 110 s; the HUD frame writer writes on change).
- Open: what record byte 7 means on the function-processor side (a HUD-projector or HUD-navigation status from CAN,
  or coding) and where the FR fills it; the word at 0x43562d4a; why the routed calls still leave no mark in the HUD
  layer.
- Two consumers read each call record after the dispatcher. 0x42339fc8 (object 0x43553f90, the cluster's own display)
  takes target 0 or 2. 0x4234c5e4 (object 0x43566a48, enable bit at +0x38) takes target 1 or 2. So the state byte reads
  0 = cluster display only, 1 = HUD only, 2 = both, 5 = not available. With the record forced (state 0) the arrow went
  to the cluster display, not the HUD.
- In the guidance run only the local items (texts on handle 3 and so on, target 2) reached the HUD consumer. Holding the
  state at 2 from a breakpoint slowed the unit so much that only 5 calls reached it, and the HUD layer stayed unchanged
  (3 HUD frames in 200 s). This is not yet proof that the HUD layer drops them.
- Source of the HUD switch: 0x4233a62c needs the word 0x43562d4a = 1. It is set (0x4233a694/0x4233a3ec) when
  0x43562d48 = 1, 0x43562d84 bit 2, 0x43562d85 bit 1 and 0x43562d86 & 0x4010 = 0x4010. In the run all of these hold
  (record bytes 0/1 = 797c, 4 = 06, 5 = 96). It also needs record bytes 6 and 7 = 1. 0x423505c0 fills them from the
  bytes 0x432d7656 and 0x432d7657 (getters 0x4231f4ec and 0x4231f568). Those sit in a block at 0x432d7650 that
  0x42320cxx fills with 0x42356904. That looks like signals that arrive from the function-processor side. A CPU write
  watchpoint does not fire on them. At the end of the run, 7656 = 00 and 7657 = 01, so byte 6 or 7 is 0 at the time
  of the check.
- Test: with record bytes 6 and 7 held at 1 (one breakpoint on 0x4233b486, which is rare, so the unit
  runs at normal speed), the state is 1 (HUD). The probe's ComingStreet and Distance then show in the HUD picture.
  The arrow on handle 5 shows only as a small mark: this is not a full arrow yet.
- Next run (record bytes held at 1, arrow_area set to the plugin's 6WA box (70,20)-(170,120) per the plugin's hud.h kBox6wa,
  setup_raw 20E 0006 0005):
  - The HUD shows street, distance and the bargraph. The white bar left of the distance is the bargraph (it shrinks
    with the distance), not the arrow. No arrow.
  - The HUD consumer 0x4234c5e4 gets the arrow calls on handle 5: 21D (status 2, to the handler at 0x4234b8a2), 220,
    the visibility calls and 20E. So the arrow reaches the HUD side, but nothing shows in the HUD picture.
  - Open: what 0x4234b8a2 does with the polygon (store, surface, colour), and whether the picture item for handle 5 is
    in the HUD layer's draw list.
- clusterhud's own calls (most_trace built with the real drawing code, profile bmw-6wa, over the run's MOST UDP port,
  INIC_SEGMENT=45, after the probe's set-up, record bytes held at 1):
  - The HUD shows clusterhud's "Ringstrasse" and "250 m".
  - Its arrow sequence went out: 220, 219 line width 0, 21B colour 4, one 21D of 27 points (114 bytes), then 20E
    0006 0005 and 220 on handle 6. No arrow in the picture.
  - C04 (ImageGetSize) on handle 5 is refused with error 05.
  - The HUD handler for 21D is 0x4234b8a2. It reads the points as 16-bit pairs and moves the points of handles 9/10
    (lane guidance) by an offset. Where the items go after that is not traced yet.
- Tests (record bytes held at 1, guidance gap_ms 150 so that the set-up finishes early; with the old 1500 ms a
  110 s run never reached the first polygon):
  - INIC_LOG shows each 21D delivered whole: a 4-point square, the probe's 7- and 9-point arrows.
  - None of them draws: square in fill colour 2 or 4, at (70,20)-(170,120) or (10,10)-(100,60). So it is not
    segmentation or size; colours 3 and 9 are untested.
  - 0x4234b8a2 hands the points to 0x423327f6 with the item from the table at *0x43566a48 (0x432d3998), by handle.
    Handle 5 is the ROM item 0x42377790: a 120 x 77 picture (0x78 x 0x4D), as on the MINI and the 6WB. So the
    plugin's 6WA box (70,20)-(170,120) lies mostly outside it. arrow_area is now (35,15)-(85,65).
  - 0x423327f6 skips the item when byte 5 of its style record (the widget at 0x432c092c[index]+0x28) is 2. For
    handle 5 that byte is 0, so the item is not skipped there.
- Likely plugin bug for 6WA cars: the plugin's 6WA box (70,20)-(170,120) lies mostly outside picture 5 (120 x 77).
  On a 6WA car ImageGetSize is refused, so the plugin keeps that box. This matches issue #15 (F32 6WA with HUD:
  arrows "clipped, drawn too low and too far left") and #36 (handle 6 is 120 x 72). The plugin is not changed here.
- 0x423327f6 is called for every polygon on item 0x42377790 (handle 5) and runs to its normal end. Points arrive as
  sent (4-point square, 7- and 9-point arrows).
- Byte 6 of the item's state block (0x432c8844 for handle 5, 0x432c8874 for handle 6) changes with 20E. It flips
  between the pair 5/6. With 204 alone, handle 5 ends at 0 and handle 6 at 1. Holding 5 at 1 and 6 at 0 after every
  polygon drew nothing either. render.txt stays empty in these runs.
- Colours tested: 2 and 4. Not tested: 3 and 9.
- Open: compare handle 5's item, style record and surface with mini-f5x-hud (where the same polygons draw), and find
  the display-list writer for picture items.
- The arrow is drawn. `hmiemu/run/gdc.py lists.bin vram.bin 50000000 <prefix>` (base 0x50000000 =
  JADE_VBASE, not 0x40000000) shows 5 polygons (70/E0 ... F0/E1) and 5 line strips (72) drawn into a picture surface
  of 256 x 154, 16 bits a pixel, at 0x51A6C340. That surface holds the probe's turn arrow (white, right turn). render.txt
  is only the live renderer's error log, so it is normally empty.
- Open: nothing in the run's display lists reads 0x51A6C340 back. No copy or texture with that address appears, and
  it is never the source of the HUD composition. So the HUD frame never shows the picture. Next: find which list,
  register (TBR or the source of a 0F/1F copy) or layer of the display controller would bring that surface into the
  HUD, and what is different on mini-f5x-hud.
- Solved: the HUD has two layers. 0x50A00000 / 0x509C0000 (8 bits a pixel) hold texts, bar and speed. 0x509E0000
  (16 bits a pixel) is the picture layer. The chain is: picture 5 is drawn at 0x51A6C340 (256 x 154), then scaled
  into 0x51B8D980 (128 x 77, textured trapezoids 05/60), then copied into 0x509E0000 (0F). The run only showed
  0x50A00000, so the arrow was there all the time and the emulator did not show it. JADE_DISPLAYS now also writes
  `hudpic=509E0000:128`; that layer lies over `hud`. With record bytes 6/7 held at 1, the probe's arrow is on the HUD
  (live frames hudpic_*). The live renderer does not yet lay hudpic over hud; for now that is done after the
  run.
- The live renderer now lays the picture layer over the HUD: the display spec takes `+<layer>`
  (`hud=50A00000+509E0000:128`, hmiemu/run/jadelive.py). Pixels of the layer brighter than 24 win. hud_*.png then
  shows text, bar, speed and arrow together.
- Where the HUD record bytes 6/7 come from:
  - Record bytes 6/7 are read from 0x432d7656/57 (block 0x432d7620 + 0x36/0x37).
  - Setters 0x4231f4a8 (7656) and 0x4231f506 (7657) are reached only through the wrappers 0x423526da / 0x423526ec.
  - Those are called from the FBlock E0 / 82 handler at 0x42319240ff. In its switch on byte 2 of an internal message:
    - case 0xE7 (0x42319660) sets 7657 = 1 when byte 7 of the context is 1; case 0x42319672 sets 7657 = 0.
    - 0x42319d2a / 0x42319db2 set 7656 to 1 / 0 next to events 0xE8 / 0xE9.
    - 0x4231a1ee / 0x4231a1fc set both from bytes 0x0B / 0x0C of a block.
  - In a guidance run the switch sees C1, A2, A3, F0, A0, E0, B1, C5 and B7, never E7. Which MOST message (likely a
    head-unit or HUD-terminal state of FBlock E0 or 82) brings E7 is still open. Until then the run needs the lldb hold.
- Event E7 (the one that sets 0x432d7657): the constants next to the switch (0xC95/0xC96/0xC97) are trace codes, not
  function IDs. Of the code that loads 0xE7 (0x42323ca6, 0x42324d72/7a, 0x423539e0, 0x423541ea, 0x423543f6) none is
  confirmed as the poster yet. Which head-unit message produces it is still open.
- C05 (record bytes held, INIC_SEGMENT=45, a 100 x 60 test picture on handle 5 in 27 segments):
  - Format 0x81 (the 6WB's) gets ErrorAck `0005 06 04` on every segment.
  - Format 0x83 (as on the MINI digital cluster) gets ResultAck `0005 00 nn` for each segment nn.
  - Nothing of the picture shows: no bitmap command draws into the picture surface 0x51A6C340, and the end-of-run memory
    dump of that surface is empty. Where the decoded C05 picture goes is open.

## 11. Variant `ct-m-01-no-hud` (hardware 000009C4)

Use the explicit id because the logistic name alone also covers hardware with HUD.
To reproduce a particular version, point setup at a folder with just its five binary and XML pairs.
The normal setup rule chooses the newest available version per unit.

    python3 -m hmiemu setup bmw-f3x-6wa --variant ct-m-01-no-hud --psdz <folder>
    python3 -m hmiemu run bmw-f3x-6wa --variant ct-m-01-no-hud

In another terminal, wake the virtual cluster with `python3 -m hmiemu probe bmw-f3x-6wa ignition on`.
The run emits cluster frames only. The output is `<work>/bmw-f3x-6wa/out/cluster.png`.

On version 002.109.086 the FR units 110e, 1114 and 1111 occupy the same respective ranges as 110f, 1115 and 1112.
ARM application 110b occupies 0x10040000 through 0x101BFFFF. Graphics unit 1117 follows at 0x101C0000 through 0x107FFFFF.
The two processors exchange serial data and the original display lists give a 640 by 160 picture with placeholder
instrument readings.

### Experimental guidance without HUD

Start the emulator, then keep the ignition probe running in another terminal. Start guidance in a third terminal with the developer switch for the cluster picture area.

    python3 -m hmiemu run bmw-f3x-6wa --variant ct-m-01-no-hud
    python3 -m hmiemu probe bmw-f3x-6wa ignition on
    HMIEMU_DEV_6WA_MOST=1 python3 -m hmiemu probe bmw-f3x-6wa guidance --direction left --distance "50 m" --street "Turn left"

On 002.109.086 the firmware draws the arrow, distance, unit and instruction. Check the picture after startup.
The session event only confirms transmission. The renderer combines the latest intensity plane (0x502C2000 or
0x502DB000) and RGB555 plane (0x50132000 or 0x50164000). They swap independently. Colour 0x8001 clears a pixel.
Palette entries and horizontal placement can differ from a configured cluster. No coding data is simulated here.

The MediaLB block at 0xFFF60000 uses interrupt controller 1, source 29. The firmware acknowledges transmit
completion by writing 4 at offset 0x54. The simulated controller answers the initial all-FIFO command (0xC0)
and adds a one-byte 0x50F report. Zero is a stand-in. This sets startup bit 0x40000, completing the mask
0x7DFFFF and allowing attachment. Set INIC_LOG=1 locally to inspect the exchange in the work directory.

This variant uses the same inic_6wa.py as the HUD variants. Its controller process alone receives
`INIC_AGAIN=0` to keep the initial report and skip the repeats. With the default six repeats the
probe entered the session but the cluster stayed on the instrument view. Repeating just the chip
status reports reproduced this. Repeating just the network address reports allowed guidance to render.
The individual status responsible is unknown.
