# Family `supra-mid`: Toyota GR Supra cluster (IC_MID-BO_G4), the IC High platform

This unit is the same hardware platform as [g30-high.md](g30-high.md) with another instrument-cluster application. Both processors run the real firmware on the
same two QEMU boards, joined by the same link, and the firmware draws the 1280 x 480 instrument display, with route guidance over SOME/IP and the head unit's
picture-in-picture video in it, and the 480 x 240 head-up display (HUD) picture: the function processor's projector driver switches the HUD on by itself. Read
g30-high.md first for everything that is not different, and [rr-bo.md](rr-bo.md) for the other variant of the platform that is set up the same way; this document
records only the differences and what was seen. Terms are explained there.

## 1. What the unit is

Logistic name `IC_MID-BO_G4` (Bosch), the instrument cluster of the Toyota GR Supra: BMW's development code J29, KIS series S18T. The series is not in BMW's PSdZ data
set; it comes with Toyota's edition of the service software ([PSDZ.md](../PSDZ.md), section 8). Variants in the database: `IC_MID-BO_G4-IC-APIX_HUD`,
`IC_MID-BO_G4-IC-APIX_NO_HUD` and `IC_MID-BO_G4-IC-OABR_NO_HUD` (two kinds of video link to the display, with and without head-up display). All three use the same
units, and all three carry the usage condition of chassis J29.

| role | unit | what it corresponds to in g30-high |
|---|---|---|
| function processor (flash 0x01000000, 1.5 MB) | `swfl_00005ffb` | `3313`: same size, same layout of the start |
| graphics processor: application and kernel (NOR from flash 0xDC320000, boot container at 0xDC580000) | `5ffc` | `3314`: same size (30,277,632 bytes), boot container at the same place |
| asset libraries in NOR (0xDC340000 and 0xDC500000) | `5ffd` | `3315` |
| the NAND content (flash 0xD9820000 on; tail 0xDC360000 in NOR, as in rr-bo) | `5ffe` | `3316` |
| boot loader, flash loader | `btld_00005ab0`, `flsl_00005ffa` | `161b`, `1975`; not needed |

The database names ten versions of each software unit (001_012_000 to 006_001_002); **only 006_001_002 is present as files** (boot loader and flash loader: 006_000_001). That
one was set up and run; the set-up refuses other versions (the NAND tool needs the places of three routines of the application, section 3).

The Supra's cluster is often taken to be the "GEN4.5 Basis" cluster of the Z4 (`IC_B-G4_5`, [g-basis-g45.md](g-basis-g45.md)). The data says it is not: none of that part's units
is in the Supra's data, and the only cluster part of series S18T is this one.

## 2. Same platform as g30-high: what was compared

- **Function processor**: flash at 0x01000000, the same start layout, the same peripherals as the `minikss` board needs. It starts on the board unchanged, takes the bus wake-up
  and sends its CAN messages (19D, 373, 416, 35C, 35E, 360, 560, 5E0 as g30-high, and among others 1B3, 1C0, 2CA, 2F7, 2F8, 362, 366, 371, 379, 3AE, 40D). The link time-out constant
  (a 10 ms packet time-out set to 60 ms for the emulation) is found by the same shape.
- **Graphics processor**: i.MX6, INTEGRITY, Vivante GPU. The boot container (magic "NORboot", 16 sections, the kernel at 0x40800000, the application at 0x49800000) unpacks with the
  g30-high tool, and **both patches are found by pattern** (cache level check, second flash region name). The kernel console and the boot modules are those of g30-high (the same
  NAND driver and GPU kernel driver, TCP/IP with VLAN tag 0x49 and 160.48.199.96).
- **NOR and NAND layout**: the NOR chip base is 0xDC000000 = physical 0x08000000 here too. The NAND file system accepts the file table written by the g30-high tool: one file,
  number 0x40, 70 blocks.
- **Link**: the same serial port, pins and handshakes; the graphics unit reports the function processor's status as received after a few retries, then asks for the coding data
  (260 bytes, as rr-bo) and starts the HMI.
- **HMI**: Candera 2.9.5.0, **HMI version 5.2.6** (g30-high: 4.11.10; rr-bo: 5.6.6).

Differences:

| | g30-high | supra-mid |
|---|---|---|
| instrument display | 1920 x 720 | **1280 x 480** (two-channel LVDS, 24 bit, 60 Hz) |
| head-up display picture | 800 x 480 | **480 x 240** (18 bit, with warping) |
| NAND content | five libraries | **one** library of 9.1 MB (70 blocks), as rr-bo has one |
| coding block | 0x58B bytes in 12 areas | 0x5D3 bytes in 12 areas with rr-bo's area offsets; coded part 0x5CC; area table at **0x0112D8DC**, default block at **0x0112D908** (found by shape, `rr_bo.find_coding`) |
| link time-out instruction | 0x01060382 | **0x0106073A** (found by shape) |
| routines the NAND tool borrows from the application (Hamming, BCH, CRC) | 0x1B1FB8, 0x1B1F6E, 0x1B5054 | **0x3AE688, 0x3AE63E, 0x3B1968** (the Hamming and CRC routines begin with the same 64 bytes as g30-high's and were found by that; the BCH routine lies 0x4A before the Hamming routine in both) |
| tail of the NAND unit in NOR | flash 0xDC370000 | flash **0xDC360000** (image offset 0x2B40000), as rr-bo |
| head-up display | projector driver for HUD type 4 (the coding default); four data blocks from the projector (remote memory from 0x0A2000) | projector driver for **HUD type 2** only, a later version of the same driver; other blocks and addresses (section 5) |
| shaders | no subroutines | vertex programs with **subroutines** (section 4) |

## 3. Set-up

`python3 -m hmiemu setup supra-mid --psdz <folder>` (recipe in `hmiemu/families/supra_mid/recipe.py`, which calls the rr-bo recipe's steps with this unit's numbers). It makes in
`<work>/supra-mid`: the four unit images, the boot RAM image with the two patches, the NAND image with unit 5ffe as the firmware's file 0x40 and its file table, the NOR image, the
boot stub (clock values, hardware layout 2), the function processor's image with the coding stand-in and the link time-out, the display module's stand-in memory and the stand-in
memory of this unit's HUD projector (`hmiemu/setup/supra_hud_mem.py`, section 5).

Coding as in rr-bo, section 3: the default block holds an all-0xFF stamp (never coded); the set-up writes seven characters of its own into it and sets bit 2 of area 0 bytes
0x59 and 0x31 ("HUD installed" and "navigation in the HUD" on g30-high and rr-bo; both bytes read 0x02 in this unit's default block; **what the bits mean on this unit is
unverified**), and **writes HUD type 2 into area 1 byte 0x1F** (top four bits; the default block has 4, the G30 projector's type, with which this unit's driver does nothing: section 5). A sender makes the unit "coded" with the same characters in CAN message 380 (the `vehicle_number_380` control). The unit's real storage is not known.

## 4. Shader subroutines

This HMI's vertex programs use the GPU's `call` and `ret` instructions: the program's own range ends before its subroutines, which lie after its last instruction and end with
`ret` (one program of 29 instructions calls a subroutine at instruction 30 five times). The renderers carry them out: `vivrender.py` with a call stack, `vivgl.py` by writing the
subroutine's statements out at each call. A translated program is recognised by the instructions of its range and of the subroutines it reaches. Loops (backward branches) are
still refused.

## 5. The head-up display

The graphics unit sets its second display up (480 x 240, warping on) and draws into it only when the function processor reports the HUD's status "display on" (as on g30-high,
section 8 there). The function processor carries the same HUD driver as g30-high's in a later version (top level 0x010A1484 with state at RAM 0xD44C, cyclic routine 0x010A1A94 with state
0xD46C, status setter 0x01029698 to RAM 0x4CE3; g30-high: 0x010A3CE8, 0x010A42F8, 0x010299BE), and under it a projector driver at 0x010A3A00..0x010AA400.

**The HUD type decides.** Every entry of the projector driver is guarded by the HUD type of the coding data (top four bits of area 1 byte 0x1F): g30-high's unit compares it with 4,
**this unit with 2** (for example the flag word's reader 0x0109FDAC returns 0 for any other type). The default coding block has 0x43 there, type 4, as g30-high's: with it the top
level started (status 1, "start-up"), waited for a flag that never came and no remote access to the projector was made at all; the picture stayed black. With type 2 coded the driver talks
to the projector on the second link (remote buffers 11 to 14). What it wants, each of them the stop before:

1. **Data blocks with a CRC-32 in the first word** (the firmware's block CRC; reader state machine 0x010A72C4, state at RAM 0xDCE0; addresses in the RAM table 0x1D100): block 1 at
   0x0A2000 (0x10C bytes), block 2 at 0x0A4000 (0x40), block 3 at 0x0A6000 (0x60). Before them single words are read: 0x0A200C (its second byte is block 1's format number: below 5 the second
   block is taken at 0x0A4000, else at the address in the word at 0x0A20D4), 0x0A4004, 0x0A400C (**the 16-bit word there has to be 10**, else fault bit 0x40) and 0x0A2014 (the projector's
   version). A wrong CRC is fault bit 0x1000 and the whole start begins again (about three times a second in the emulation, for ever).
2. **Records with a length in the first two bytes and a CRC in the last four counted bytes**: 0x0B8000 (0x40 bytes), 0x0B8040 (0x20), 0x0B8060 (0xC8 in three reads, the last two bytes
   not counted) and one of 0xB0 bytes per picture height level from 0x0B8128 on (the last byte not counted; level 11 was read, at 0x0B88B8). A length above the record's size is fault
   bit 0x8000.
3. **Limits of block 1's bytes 4..0x13** (check 0x010A9752, tables 0x01144E54 / 0x01144E64): 0..1, 0..1, 0..1, 0..3, 0..3, 0..2, 0..4, 0, 0..3, 3..10, 0..2, 1, 0, 0, 0, 0. Outside them:
   fault bit 0x40 and the start begins again. (g30-high's stand-in has 4 in byte 8 and 0 in the format number, both outside.) With format number 3 a further block (0xC8 bytes, at an
   address from block 1) is not read.
4. **The mirror's stepper** (machine 0x010A8DF8, state at RAM 0xDE70; position 0xD8C4, target 0xE138; step routine 0x010A8618): block 1's bytes 0x22..0x26 are the motor's start speed, the
   distance run at it, acceleration, top speed and deceleration, indexes into the firmware's tables of steps per tick (0x01145458) and braking distance (0x01145354). All zero is a motor
   that never moves: the driver then waits for its first move (to position 0x100) for ever. Values that do not fit the braking table (8, 8, 2, 64, 2 were tried) stop the motor two steps
   short of the target for ever. With 3, 4, 1, 64, 1 it moved, but about 1.4 steps a second in the emulation (the driver's cycle takes about 0.2 s there because every remote access
   is waited for). The stand-in has 3, 0, 4, 128, 4: a model of the routine ends every move of 1 to 2000 steps with them and the way to the mirror's centre takes about 260 ticks.
5. After the first move the mode sequencer (0x010A905E, state at RAM 0xDE6C) sets flag 0x80, the top level asks for the picture height (centre 1500 from block 3, as on g30-high), the
   mirror runs there, and the status goes to 3, "display on". Meanwhile the driver polls an A/D converter on the projector (channel select written to 0x0001AA, start to 0x0001A4, result
   read from 0x0001A6; channels 4, 5 and 6) and the registers 0x010800, 0x04700C and 0x050000; all results read 0 and nothing objects.

**The stand-in** (`hmiemu/setup/supra_hud_mem.py`, the board's second remote memory from 0x0A2000): everything is zero except the checksums, the lengths, block 1's format number 3, its
byte 0x0F = 1, version 40, the height travel (400 each way, as g30-high's stand-in), the motor values, block 2's word 10 and block 3's centre 1500. **The real content of the projector's
memory is not known**; brightness, warping and calibration run on these placeholder values. Blocks at 0x0A3000 and 0x0A2200 are in the firmware's address table and in the stand-in (as 0x304 and 0xC8 bytes, the remaining sizes
of the firmware's size table; unverified), but were not read in the runs.

With it and type 2 coded, nothing is forced: flag word 0xDE48 reads 0x001EF9F3, fault word 0xD7B4 reads 0, the mirror stands at 1500, the HUD status is 3 and the graphics unit draws the HUD
picture. In the lab run it was on 150 s after the start (not yet looked at earlier than that).

**An earlier reading in this document was wrong**: the accesses to 0x098005, 0x033474, 0x036814 and 0x0A8300..0x0A830C are not the HUD. They are the steady dialogue with the display module
on the first link that g30-mid and g30-high have too ([g30-mid.md](g30-mid.md), section 4.4); here they are repeated for the whole run (more than 3000 times; four times on g30-high).
Why they repeat is not looked into; the instrument display's picture does not depend on it. The reads of 0x021118, 0x02113C and 0x021140 (a third device) are not looked into either.

## 6. Run

`python3 -m hmiemu run supra-mid` (the work folder's `supra-mid/out/cluster.png` and `hud.png` are the pictures), then feed CAN with `probe`: `ignition on` (03C, 510 and the vehicle
number 380), `speed`, `rpm`; `guidance` for a route (section 8). Same ports as g30-high (power, CAN, SOME/IP, video). The unit sleeps until the first CAN frame; about 50 seconds later the first picture is there.

## 7. What was seen

- Console: boot, the NAND file system with one file, the function processor's status after several retries, both display set-ups, the request to turn the display on, coding data
  size 260, the HMI's start, then a steady report of about 120 rendered frames a second (guest time). The SOME/IP daemon starts and the cluster offers its services at UDP ports 30501,
  30502, 30503, 30504 and 30599.
- **Instrument display** (ignition on, 80 km/h on CAN 1A1): the rev counter ring in the middle with an orange outline and a red zone, its needle at rest and "READY" below it (the
  engine speed on CAN 0F3 does not move it; the same is seen on g30-high), the speed as large digits on the left ("81" for 80) and again in the lower left field, a clock "--:--",
  the outside temperature, and the check-control line: first "Set time and date.", then a fuel symbol with "Range --- km. Please refuel.". The rev counter's scale has no numbers
  (not looked into; on a never-coded unit several contents are left out).
- **HUD picture** (80 km/h on CAN): the speed as digits with "km/h" in a field with an orange outline ("81"), an orange band above it and the yellow fuel symbol of the check-control
  message on the right. No text beside the symbol.

## 8. Route guidance and picture-in-picture

Both go the way they do on g30-high ([g30-high.md](g30-high.md), sections 7.2 and 7.3; [../SOMEIP.md](../SOMEIP.md), sections 5 and 6), with the same external guidance writer;
its route is the one recorded in a car of this type. This HMI has the instrument display's own guidance logic and no switch between it and the head-up display (its statechart has
no `TS_Navi_Switch`; the g30-high tool that reads the statechart does not find its state list here, so `HMIEMU_DEV_NAVI_BOTH` is refused), so the guidance is drawn in the instrument
display although the set-up codes "navigation in the HUD". **With the HUD on, the guidance still shows in the instrument display only**; the HUD picture keeps its speed and symbol (one run).

- **Session**: `ric_create` is answered with handle 0xC8 about 40 seconds after the start, as on g30-high.
- **The cluster answers every guidance request twice** (two identical answers, same session number). A writer that sends its next request and then reads the second copy
  takes it for a wrong answer and gives up ("rejected") after the first message. The gate between the writer and the SOME/IP port therefore passes one answer per request
  (`hmiemu/ports/someip_gate.py`). Why there are two is not known (not seen on g30-high; this HMI knows two kinds of link to the head unit, which may each answer).
- **Guidance** (`probe supra-mid guidance --direction right --street "Sample street" --distance 1.4km`): all messages (methods 0002, 0003, 0004, 0009, 000A, 000B, 000C,
  000E, 0010) are answered OK and a panel appears right of the rev counter: the street, a right-turn arrow and the distance. The distance read "1.4 m" for 1.4 km (the unit
  is wrong; the number is right; not looked into).
- **Picture-in-picture** (`bridge livi supra-mid --guidance --video` against a stand-in of the navigation source: a right turn into one street at 100 m): the cluster
  offers the display sink, **asks for a picture of 460 x 237 for the instrument display** (selection 1; g30-high asks for 620 x 313), switches its video input on when the
  guidance reaches the step with the picture (the console reports the control signal, the start of the capture and the display plane 1) and shows the video in the panel, between
  its own street line above and distance line below. The bridge now draws its picture at the size the cluster names (it drew 620 x 313 before, which this cluster cut off at the
  right and bottom).
- Not tried: a picture for the head-up display (selection 0), the phone's map as the picture (`--video-source aa-cluster`), lanes.

## 9. Open

1. The HUD: guidance and picture-in-picture in it (whether this HMI has them, and what turns them on); the real content of the projector's memory; how long after the start the HUD comes on;
   the repeated dialogue with the display module (section 5).
2. The rev counter's needle and the missing numbers of its scale; fuel level, gear and the other contents (no CAN messages tried beyond ignition, speed and engine speed).
3. The distance unit in the guidance panel (section 8); why the cluster answers twice; the meaning of the two coding bits on this unit.
4. Older versions of the units (the database names nine; none is in the data).
