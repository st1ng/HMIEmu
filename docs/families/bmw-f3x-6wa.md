# Family `bmw-f3x-6wa`: BMW F2x/F3x cluster with HUD, option 6WA

Both processors run the real firmware, joined by their link, and draw the
cluster display and the head-up display (HUD). Speed from CAN reaches both, with a stand-in for one calibration table. Most
other contents show their "no data" forms because coding and the unit's data block are blank. Navigation (MOST) is not
explored on this family.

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
- MOST and navigation in the HUD: not tried on this family. None of its software units (FR, ARM 110c, 1112, 1115, 1118) names a MediaLB
  driver, MOST NetServices or an FBlock, which the MINI's ARM unit does; so this cluster very likely has no MOST interface and the run has no
  MOST port. How navigation reaches its HUD is open (unverified; CAN is the likely path). `probe bmw-f3x-6wa guidance` is therefore not available.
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
