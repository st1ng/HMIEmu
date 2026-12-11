# Family `mini-f5x-hud`: MINI F5x cluster with head-up display

Both processors run the real firmware, joined by their link, and draw the cluster's own screen and the
head-up display (HUD) picture. Vehicle data comes from CAN. Navigation content for the HUD is delivered by calling the
firmware's HUD terminal directly; the MOST transport that carries it in the car is only partly modelled. Every statement
below was found by running or reading the firmware unless it is marked "unverified".

Terms used in this document:

- **FR**: the Fujitsu FR family of 32-bit microcontrollers (this cluster's function processor is of the MB91460 family, found by its
  register layout). Big-endian.
- **ARM side**: an ARM926 processor on a Fujitsu MB86 graphics chip (register map of the "Jade" MB86R0x family), running the
  INTEGRITY operating system (Green Hills). It runs the application that draws.
- **Display list**: a buffer of 32-bit command words that the application hands to the graphics controller, which draws from it.
- **HUD terminal**: the MOST function block 0x82 (named HUDTerminal), the interface by which a head unit puts text, bars and
  pictures into a cluster's HUD and cluster areas.
- **Display model**: the cyclic link frame (id 0x46, 672 bytes) in which the FR side tells the ARM side everything to draw.

## 1. What the unit is

Logistic name `KOMBI-MINI_M` (MINI F54 to F60, option 6WA). The head-up display has no control unit of its own: it is a
second display of the cluster. Two processors:

| processor | role | software units |
|---|---|---|
| FR (MB91460 family) | vehicle signals, CAN, coding, diagnosis, decides what is shown | `swfl_000023cb` (version 010_003_000), a full 1 MB image |
| ARM926 on MB86 graphics chip | draws both displays, runs the MOST stack and the HUD terminal | `swfl_000023c8` (program, 010_002_000), `swfl_000023cc` (texts, 010_002_000), `swfl_000023ca` (data and resources, 010_000_003) |

The three ARM units lie interleaved in one flash region. The `flsl` unit of this cluster is an ARM loader at 0x10120000; the
`btld` unit belongs to the FR side. The other MINI cluster generations are different families (`mini-digital`; the 2018
redesign is in [other.md](other.md)).

## 2. Files and unpacking

Units are found through the KIS database (see [../PSDZ.md](../PSDZ.md)): look for part family `KOMBI-MINI_M`.

Unpacking follows each unit's own description file. `swfl_000023cb` is a trap: raw and compressed (NRV2B) segments alternate in
it, so it must be unpacked segment by segment; treating the whole file as one compressed stream gives garbage.

| unit | place in the unpacked image | note |
|---|---|---|
| 23cb | target 0x40000..0x13FFFF | entry 0x40000; the firmware itself later sets its vector base to 0x100000 |
| 23c8 | 0x10120000 | ARM program |
| 23cc | 0x101E0000 | texts |
| 23ca | 0x10820000 | resource image (glyphs, bitmaps, fonts) |

**The ARM boot block is not in any unit.** The kernel reads a table at 0x1011EB44, below the application's first segment, and
later 0x1001F000. No PSdZ unit covers 0x10000000..0x1011FFFF on this chip; that block is programmed at the factory. The table
is 0x28 bytes: eight pointers starting at offset 8, each to a 0x30-byte record. With blank flash there, the kernel takes
0xFFFFFFFF as a pointer and faults in its copy routine. The set-up step therefore builds a stand-in: the eight pointers refer to
eight zero-filled records (spaced 0x100 apart, from 0x1011EC00). With that the kernel runs on. What the zeroed records make it
skip or misconfigure is not known.

## 3. FR side: memory map and devices

- Flash image 0x40000..0x13FFFF. RAM from 0x28000 (state used by the firmware lies in 0x28000..0x2FFFF; the coding blocks are
  reached through pointers at 0x29980..0x299F8).
- Core: the FR core of the Nikon firmware tools (an open-source emulator), driven by the FR runner. Every peripheral register is
  plain memory unless listed below.
- Start-up status waits that must read "ready" (the runner forces them): flash control 0x7002, clock registers 0x482 and 0x490,
  and 0x84.
- **Reload timers.** Timer 7 (reload 0x270F, vector 39) is the 1 ms tick; vector 34 is a one-shot delay timer. In the lock-step
  with the ARM side, 50,000 FR ticks equal 1 ms. (An earlier figure of 20,000 was wrong.)
- **Bit-search module** (data registers 0x3F0, 0x3F4, 0x3F8, result 0x3FC): the OSEK-style scheduler picks the next task with it.
  Without a model every search returns 0 and the dispatcher jumps to address 0.
- **Two serial memories**, EEPROM style, 2-byte addresses (03 read, 02 write, 06 write enable, 04 write disable, 05 status; the first
  also answers 9F with 20 identification bytes). First on serial channel 2 (registers from 0x50), chip select port 0x18 bit 2.
  Second on serial channel 3 (registers from 0x58), chip select port 0x17 **bit 3** (bit 2 of that port is something else and
  stays high). The firmware also uses the channels' reload counters (0x80..0x87) as delay timers: it writes 0xFFFF and polls.
  The firmware waits for the second memory's answer on channel 3 before it goes on; without it the unit sits in an idle loop.
- **CAN controller**: a Bosch C_CAN at 0xC000 (32 message objects behind two interface register sets), interrupt vector 48.
- **Link ports**: serial channel 6 (0x70, transmit interrupt vector 71) and serial channel 7 (0x78, receive interrupt vector 72,
  FIFO count at 0x7E; routine 0x90984). The vectors are not the numbers the addresses suggest.
- Other interrupt sources, by what each handler touches: external interrupts 19, 20, 22, 23, 24, 26, 31; serial channels 58, 60
  (leads into a restart), 71, 72; a peripheral at 0x7200 (76, 80); clock block 0x480 (132). Raising them once starts nothing new.
- **Boot ROM**: the firmware calls 0x00BFF8 (the processor's boot ROM, not in any file) from its shutdown hook (0xBDDC6: restart or
  sleep), after masking interrupts and setting the vector base to 0x0FFC00. A jump out of the image is taken as a reset: back to
  the entry with the memories kept.
- **Restarts with blank memories.** With empty (all 0xFF) serial memories the firmware writes its defaults and restarts itself three
  times; from the fourth start it is in normal operation (CAN objects set up, cluster messages transmitted). It powers down again
  after about 430 million ticks if nothing keeps it awake.

## 4. ARM side: memory map and devices

The ARM starts in flash, runs a small routine from the on-chip RAM at 0x01000000 to set up the memory controller, and moves to
SDRAM at 0x40000000, where the kernel is linked. RAM exists at 0x40000000, 0x01000000 and 0. The kernel runs with the MMU on and
its exception vectors at 0xFFFF0000. The processor is an ARM926 (the start-up writes cache-lockdown registers that later cores do
not have).

| address | device | notes |
|---|---|---|
| FFFE8000, FFFB0000, FFFB1000 | three interrupt controllers | flag at +00, level mask at +08, vector register at +20, one level register per source from +30. The kernel sets the mask to 0xB, writes 0xA to the sources it uses and 0xB to the rest; on an interrupt it reads the vector register and takes `(value - 0x20) / 4` as the source. Second controller = source 6 of the first, third = source 5 |
| FFFE0000 | two dual timers | the second runs free as the clock source; the first is loaded for each next deadline (a tickless kernel) and is source 14 of the first controller |
| FFFE1000, FFFE2000, FFF50000, FFF51000, FFF43000, FFF44000 | six 16550-style serial ports | FFFE2000 transmits the link (source 25 of the first controller), FFF50000 receives it (source 15 of the second controller) |
| FFF52000, FFF53000 | two serial-type devices | sources 8 and 9 of the first, 6 and 7 of the third controller; not modelled; raised blindly they storm |
| FFFD0000 | port block, eight external interrupt lines | sources 16..23 of the first controller |
| FFF56000, FFF57000 | two I2C bus controllers | second controller sources 11 and 12; data register +10, control +04 (0x52 = start, interrupt on); every byte is acknowledged |
| FFF60000 | MediaLB controller | the MOST interface; see section 8 |
| F1FC0000 | graphics controller host block | second controller source 0; see section 6 |
| F1FD0000, F1FD2000 | two display controllers | the first is the cluster's screen, the second the HUD |
| F1FD8000, F1FDA000, F1FF0000, FFEE1000, FFFE9000 | further blocks the application writes | F1FF0000 is the drawing engine, never touched in the runs; FFFE9000 bit 6 is toggled by the ARM side |
| FFFC0000, F3000000, FFF42000 | external memory controller, SDRAM controller, clocks and resets | |

Kernel interrupt numbers: first controller = source + 6, second = source + 38, third = source + 61. The transmit port is number
31 (source 25 of the first controller), the receive port number 53, the graphics chip 38.

The application's code lies at low virtual addresses around 0x004E0000 (file offset = address + 0xB0000). The kernel offers 517
system calls to user-mode tasks in the first runs.

**The I2C wait.** The graphics server (kernel resource "gdcenv server") initialises the graphics chip and then writes register 8 =
0x37 (and later 0x0C = 0x89) to two SiI164 DVI transmitters (I2C addresses 0x38 and 0x39) through the bus controllers, and waits for
the transfer interrupt. Without an I2C model it waits for ever, never registers its connection, and the whole application stands
still.

**Two display syncs.** A buffer swap is queued by the server and applied in the vertical-sync interrupt of its display, which then
sets the event the caller waits on. The first swap never returns unless **both** displays' syncs are raised.

## 5. The link between the processors

A byte-stream link over serial ports (FR channels 6 and 7; ARM FFFE2000 transmit, FFF50000 receive). Frame format:

    AA 55 | id (1 byte) | length (2 bytes, big endian) | payload | 4 bytes sum        (length + 9 bytes in all)

The 4 trailing bytes are the 32-bit sum of all bytes before them (the two sync bytes, the id, the length and the payload), high
byte first. The receiver passes the id through a 256-entry table to one of 98 channels, each with its own buffer and largest
length; an unknown id or an over-long frame is dropped. Examples of limits: id 02 up to 0x400, id 03 up to 0x64, id 46 up to
0x2A0, id 72 up to 0x242. Each frame is acknowledged with a frame whose id is the original plus 0x80 and one byte 03. The FR sender scans 98
transmit channels (8 bytes of state each, from 0x2BDF8); channels in state 4 or 5 wait for an answer and are repeated (0x90516).
The receiver keeps 0x18 bytes of state per channel from 0x2B3F0.

**Who speaks first.** The ARM side. The FR side's "display wanted" byte (0x2A5EB) is set by the routine at 0x74B34 when its power
sequencer for the graphics processor is up **and** link channel 6 (id 0x0C, up to 4 bytes) has received a message from the ARM side.
The ARM side sends through a different serial port than it receives on, which is why a runner that only models the receive port
never sees it talk. Alone, the ARM side then sends a cycle of five frames: ids 07, 0C, 65, 66, 6E (0C carries four bytes; the
request mask lies in the first byte: bit 3 and bit 2 are raised by themselves, bit 0 is raised only once the MOST side is up).
After the FR side's acknowledgements it adds 60, 64, 67, 68 and 08.

**Power sequencer.** Gate 1 on the FR side (0x73AFC, byte 0x2A3DD = 1): a sequencer for the graphics processor's power (request
0x2A3CC: 2 = on; twelve steps in the table at 0x10BCF4, state 3 going up, 1 up, 2 going down). In normal operation it reaches 1 by
itself after about 880 million FR ticks.

**FR to ARM frames.** After its start-up tables the FR side sends only cyclic frames. Ids seen: 46 (the display model), 0D (8 bytes,
the system state; byte 1 = vehicle state), 50, 0A, 0B, 10, 12 to 17 (seven or nine byte tables), 18, 19, 1B to 1E, 20, 22, 23, 27,
28, 2A, 2E to 31, 33 and 72 (check-control messages). Frames 11 to 34 together are 36 "widget" records (table at 0x114F44: channel,
buffer, length): 161 byte and 106 word attributes grouped into records; a record is sent when one of its attributes changes
(widget 9 is the date, widget 14 the time of day in tenths of a second). **Frame 0D** byte 1 is the vehicle state (RAM 0x2A5FF).

**Lock-step.** In HMIEmu the two runners exchange bytes and their time in milliseconds over a local socket and wait for each other
(FR: 50,000 ticks per millisecond from tick 880 million, when the graphics processor is powered; ARM: kernel ticks of 10 ms). Run
as separate processes joined by files, each side's acknowledgements arrive one run late and the FR side repeats itself.

## 6. How the picture is made

Everything that is drawn is drawn by the ARM side, with display lists for the MB86295S "Coral-LP" graphics controller (the lists'
commands are documented in that chip's public specification, chapter 8.9). The FR side and the head unit only supply data.

**Graphics controller registers.** The application writes the list's address (SDRAM address plus 0x40000000) to F1FC0040, the
word count to F1FC0044 and 1 to F1FC0048. Interrupt status F1FC0020, mask F1FC0024 (a bit is cleared by writing 0): bit 1 = list
done; **bit 2 = first display's vertical sync, bit 6 = second display's**; bits 0, 4 and 8 are errors; bits 3, 7, 10, 11 further
per-display events. The application sets the mask to 0x20000113: command error, command end and three others on, vertical sync
off; it is not waiting for a frame interrupt. The display controllers (F1FD0000 and F1FD2000, Fujitsu MB8629x layout) get
identical set-up: 640 x 480 at VGA timing (horizontal total 0x31F, display period 0x27F; vertical total 0x20C, display period
0x1DF), six layers each with a 640 x 480 window. The display-on bit is bit 31 of the display mode register (+0x100). The real
displays are smaller (below), the set-up is the chip's generic one.

**List commands used** (type code: command): 09 DrawRectP, 0B DrawBitmapP, 0D BltCopyP, 0F BltCopyAlternateP, 1F
BltCopyAltAlphaBlendP, 05 DrawTrap, F1 SetRegister, F0 Draw, FD Interrupt. Drawing registers by index: MDR0 108, FBR 110, XRES
111, TBR 113, clip 115..118, TXS 119, ABR 11D, FC 120, texture coordinates 030..038 (for trapezoids). Polygon primitives:
`70/E0 X Y` begins a polygon, `70/FF` and `06/63` add vertices (16.16 fixed point, the sent points plus 1.5), `F0/E1` ends and fills
in the foreground colour; `72 X Y` and `03 X Y` are an outline as a line strip. The first four lists after start-up are buffer
clears (set register 0x108 to 0x8000 for 16-bit colour, fill a rectangle, flush, flush, end).

**Surfaces.**

| what | size | where (graphics memory) | notes |
|---|---|---|---|
| cluster screen | 320 x 120, 16 bit, 1-5-5-5 | frame buffer 03000000 / 03012C00 (320 x 320 buffers) | glyphs are 8-bit alpha maps, pixels packed lowest byte first, blended through the alpha map |
| HUD content texture | 512 x 128 | 036BA000 | every HUD widget draws here: speed, signs, check control, the HUD terminal's frame; glyph and bitmap blits from the resource image (unit 23ca) |
| HUD picture surfaces | 128 x 74, two | 03BB7E00, 03BBED00 (alpha maps after them) | what the head unit draws with the terminal's picture calls; swapped by SwitchVisibility; copied into the texture at x 255, y 26 (122 x 74) |
| HUD frames | 480 x 240, two | 03025800, 0305DC00 (480 x 480 buffers) | the texture warped for the windscreen optics; this is what goes to the HUD |

**The HUD warp.** About 400 textured trapezoids (DrawTrap left and right) form a fixed mesh over x 47..434, y 57..179 that maps the
512 x 128 texture onto the 480 x 240 frame, clipped to 480 x 240. The result is **mirrored**, as the optics want it. Rendering rule
found the hard way: in trapezoid texturing the start values and the per-line (d/dy) steps run along the start edge, and d/dx counts
pixels away from it. The texture must hold the content as the processor left it: rendered against empty graphics memory the HUD
frame is black, rightly.

**Renderer.** The renderer executes the logged display lists against a copy of the graphics memory and writes the cluster and
HUD frames. Display lists logged at run time are the only interface between the ARM emulation and the renderer.

## 7. Vehicle signals (CAN) and the display model

### 7.1 How CAN reaches the picture

Receive path on the FR side: CAN object, then the communication buffer (0x328DE + offset; PDU table 0x11C650 of length and offset;
signal table 0x11C8A2, 10 bytes a signal: bit length, bit position, PDU), first-stage words (0x289xx; 0xC1E78 reads a signal),
a per-message unpack function (table 0x101BC4, 98 messages in ascending identifier order below 0x500: flag, notification, unpack),
second-stage words (0x28Axx), for driver-assistance signals a gateway (0xBB5xx..0xBCB00: range check, signal qualifier at 0x6D828)
into 0x31528..0x3153C, then the compute functions (0x4BFAA(message index) = "received and not timed out"). The compute
functions fill the display model.

**Checked messages.** Thirteen messages carry a CRC-8 (polynomial 0x1D, no final inversion, started with the two bytes of a data
identifier; checked at 0xAE6B2). The identifier in brackets: 36E (93), 36F (94), 329 (E1), 30D (D7), 2A7 (92), 1A0 (F1), 289 (48),
33B (6B), 0F3 (A6), 3FD (39), 2BB (60), 297 (89), 30B (8C). **12F and 1A1 are taken unchecked.** Messages with an alive counter
have it in the low four bits of the byte named below. The firmware's list of identifiers it receives (150 of them) starts at
0x117336; at start-up it first sets up 32 CAN objects: receive 03C, 0C0, 0D9, 19B, 1EE, 1F6, 202, 2A5, 2B8, 2FA, 39E, 3CB, 3E9,
43A, 6F0..6FD and two mask objects.

**Transmitted by the cluster** (once in normal operation): 1B3, 2C5, 2CA, 2F7, 2F8, 312, 328, 330, 356, 364, 367, 373, 393, the
network management frame 560, 5E0 and pairs of 7BD / 7BE (diagnosis).

### 7.2 Signals

| message | what | layout |
|---|---|---|
| 12F | terminal status (ignition) | byte 1 low nibble = alive counter; byte 2 low four bits = terminal status, mapped by table 0x10BE92 to the vehicle state (0x2A5FF): status 6, 7 -> 2; 8, 9 -> 3; **10 -> 4**; 11..13 -> 5; else 1. A frame with byte 2 = 0x8A (status 10) gives state 4. Not checksum-checked |
| 1A1 | vehicle speed | bytes 2..3 little endian, km/h times 64; unchecked. The shown value follows the firmware's speedometer lead (50 km/h on the bus is shown as 51) |
| 3D8 | driving mode | the last byte of the driving-mode list (section 0x19A) is the mode |
| 3FD | gear (data identifier 39) | feeds sections 0x1BA (gear for the HUD) and 0x1C0 (gear) |
| 0F3 | engine data (A6) | engine speed in bits 12..23 (TachoHud, section 0x257); also shift-light and gear data |
| 287 | speed limit and no-passing | see below |
| 289 | cruise control / distance (checked, 48) | see below |
| 33B | collision warning (checked, 6B) | see below |
| 31C | read by the cruise module (0x79368) | not followed |
| 510 | the body controller's network management frame | wakes the unit in tests together with 12F; the frame's other contents were not needed |

**Speed limit info = CAN 287**, 5 bytes, no checksum, message index 0x1D:

| bits | signal | goes to | meaning |
|---|---|---|---|
| byte 0 bits 1:0 | E5 | VzeHud value [2] | 1 in every run that drew a limit; with this and value [3] both 0 the limit shows "---" |
| byte 0 bits 5:2 | F4 | value [0] | no-passing: 0 nothing, 1 no passing, 2 end of no passing / "pass with care", 3 "---" |
| byte 1 | E4 | value [4] | limit divided by 5 (1..30 = 5..150 km/h), 0xFE allowed, 0xFF invalid; other values are dropped |
| byte 3 bits 3:0 | 35 | value [1] | 0 = round sign, km/h; 2 = rectangular "mph" sign (US); 1, 3 and up give "---" |
| byte 4 bits 1:0 | 163 | value [3] | 1 in every run that drew a limit (not separated from [2]) |

(Byte 0 bits 7:6, byte 2, byte 3 bits 6:4 and byte 4 bits 4:2 are other signals of the message, used elsewhere.) The HUD sign widget
is section 0x28B (`VzeHud`: two words, six flag bytes, values [0..4]). The six flag bytes are coding (section 7.4); with default
coding the HUD draws no sign. A test feed of this message every 200 ms gives the no-passing sign, a speed-limit sign, the speed
and the navigation arrow together.

**Cruise control and distance = CAN 289** (8 bytes, alive counter in byte 1, data identifier 48): display mode = byte 6 bits 1:0
times 2 plus byte 5 bit 7 (1..7, jump table at 0x10C148); byte 5 bits 6:0, byte 4 bits 1:0 and 7:2, bytes 2 and 3; a 12-bit value
from byte 6 bits 7:4 and byte 7 (at most 300, taken times 10). **Only modes 3 and 4 draw the orange arch** over the speed (they put
0x81 into section 0x1D6); modes 1, 2, 5, 6 and 7 leave the HUD with speed and signs. What the remaining fields (set speed, distance
bars) change is open. The cruise module (0x76000..0x7B000, main function 0x798FC) does nothing while bit 0 of the byte at 0x299FC is
set; that is the "coding not valid" mark that blank memories leave. Its display is chosen by the cruise type in byte 1 of the coding
block (bits 1:0).

**Collision warning = CAN 33B** (6 bytes, checked): byte 2 bits 5:0 is the warning code (0x7AC2C): 08 and 09 give state 1, 0A and 0B
state 2, 0x3F is invalid; needs bit 2 of byte 3 of the coding block. State 1 puts 3 into section 0x1CF; state 2 alternates 1 and 2
with the period from 0x3232C byte 8. The ARM side draws it only with section 0x1CF's flag 0x10 (bit 4 of byte 4 of the coding
block). Code 08 gives the large red car in the HUD. With code 0A the end of a run showed only the speed (the flashing phase and
the other content are taken away); which phase shows what needs a run that keeps several frames.

No signal that carries a distance in metres for the HUD was found: the distance display of this cluster is these states (and the
cruise control's bars in sections 0x1D6 and 0x1DC), not a number. The HUD widgets for it are `LdmInfoHud` (bars, an orange and a
red car, side bars), `LdmSpeed` and `IBrakeHud` (a large car).

### 7.3 The display model (frame 0x46)

672 bytes, written by 56 writers called in order from 0xA2FF0. Each section is a generated chain: compute function, glue, wrapper,
setter, RAM copy (0x2FBEC..0x2FF10), writer. Message index to CAN identifier: the 98 messages are the receive list below 0x500 in
ascending order (index 0 = 03C, 24 = 2B8, 39 = 33B, 58 = 3FD; checked against the PDU of 287, 289, 31C, 329, 33B, 3FD, 0DF, 0F3).
Stubs are a module of constant-returning functions (0xBD8E2..0xBDD1A) for sections of functions this car line does not have.

| offset | bytes | compute function(s) | CAN | what |
|---|---|---|---|---|
| 000 | 2 | | | header |
| 002 | 8 | | | |
| 00A | 4 | | | outside temperature, tenths of a degree (e.g. 0x01F4 = 50.0 degrees when blank) |
| 00E | 70 | | | base list |
| 054 | 71 | | | on-board computer; odometer at 06C (0x0F423F = 999,999 km blank) |
| 09B | 1 | | | |
| 09C | 2 | A7504 | | |
| 09E | 13 | AAA6A, AAB2A | | |
| 0AB | 52 | A7590, A75F4 | | check control |
| 0DF | 73 | A779C, A7894 | | check control for the HUD |
| 128 | 1 | A7A9A | | |
| 129, 12B, 132, 141, 172, 174, 1B6, 225, 286 | 2, 7, 15, 10, 2, 5, 4, 10, 5 | stubs | | functions not in this car line |
| 14B | 7 | A7AD2 | | CurrentSpeedBig: style, unit, two bytes, km/h x10, mph x10 |
| 152 | 5 | A7BCA, A7C46 | | **CurrentSpeedHud**: unit, position (0 none, 2 coded), style, km/h x10 |
| 157 | 6 | A7CAA, A7CF6 | | CurrentSpeedSmall |
| 15D | 10 | A7D86, A7E00 | 3D8 | |
| 167 | 2 | AACB6, AACF2 | 3A7 | |
| 169 | 9 | AE09C, AE150 | | |
| 179 | 24 | A7E5A, A7F54 | 0A5, 2C3 | |
| 191 | 2 | B3092, B30CA | 2C3 | |
| 19A | 16 | AAD38, AAEBC | 3D8 | driving mode list; the last byte is the mode |
| 1AA | 12 | AAF02, AB03A | 3D8 | |
| 1BA | 6 | BD304, BD3AA | 3FD | gear for the HUD |
| 1C0 | 6 | A7FF2, A807A | 3FD | gear |
| 1C6 | 9 | A815C, A8224 | 28B, 342 | |
| 1CF | 3 | AE186, AE1E0 | | collision warning state (IBrakeHud, LdmInfoHud) |
| 1D2 | 4 | B533E | | cruise coding only |
| 1D6 | 6 | AE20A, AE26E | | cruise / LdmSpeed state (0x81 draws the arch) |
| 1DC | 23 | A948A, A9590 | | LdmSpeed values: five words (0x2A4CE..) and four state bytes |
| 1F3 | 1 | A9660 | | |
| 1F4 | 3 | AB0A8, AB100 | | |
| **1F7** | 9 | AB154 | | **navigation: the HUD terminal's gate** (section 7.5) |
| 200 | 26 | AE2A4, AE35E | 21F | |
| 21A | 11 | A96A8, A9720 | | |
| 22F | 4 | A9D32, A9D6E | 297 | |
| 233 | 2 | A9E04 | | |
| 235 | 4 | BD466, BD4C2 | 0DF | |
| 239 | 8 | BCC0E | | |
| 23C | | | | one byte, the navigation texts' enable (section 7.5) |
| 241 | 11 | BD544, BD68C | 0F3 | shift lights and gear data |
| 24C | 11 | A9E58, A9F84 | 0F3, 3FD | |
| 257 | 5 | BD7EA, BD892 | 0F3 | TachoHud: engine speed in bits 12..23 |
| 25C | 28 | B53A0, B5424 | | test menu |
| 278 | 5 | AA108 | | time |
| 27D | 9 | AA23C, AA26E | 2FC, 3F9 | VzaHud |
| **28B** | 15 | AA3DE, AA4E6 | 287 | **VzeHud** (speed limit and no-passing) |
| 29A | 4 | AA5DC | | Welcome: byte 3 = active |
| 29E | 2 | ABB72 | | WelcomeHud; setting it makes the ARM side draw the MINI logo into the HUD texture |

### 7.4 Coding

The firmware keeps its coding in RAM blocks (pointers at 0x29980..0x299F8: 0x3232C, 0x32382, 0x32402, 0x3242D, 0x32455, 0x324B1,
0x324B8, 0x324D8, 0x324E8, 0x32508, 0x3250F, 0x3257B, 0x325C1), filled with built-in defaults when the serial memories are
blank. Named bits of the block at **0x32402** (byte n is at 0x32402 + n):

| byte, bit | meaning |
|---|---|
| 1, bits 1:0 | cruise type (default 0); the cruise module picks its display by it |
| 2, bit 1 | **head-up display fitted.** Refused-without: the diagnostic routine that shows the HUD test picture (0x68158), the HUD speed section (0xA7C06, takes its position from it), and the HUD display's switch-on logic (0x91A94: wants vehicle state at least 4 and this bit). Default 0. A byte value 0xE6 at 0x32404 sets it |
| 3, bit 2 | needed by the 33B collision warning |
| 4, bit 1 | one of the inputs of the navigation gate (section 7.5) |
| 4, bit 4 | section 0x1CF's flag 0x10: the ARM side draws the collision warning only with it (0x32406 = 0x3E) |
| 5, bits 5, 0, 1, 7, 3 | flags of the VzeHud section (bit 5 -> 0x20, 0 -> 0x08, 1 -> 0x10, 7 -> 0x01, 3 -> 0x08), and bit 0 of 0x3232C. 0x32407 = 0xAB switches them on |

Also bit 0 of 0x299FC = "coding not valid" (blank memories leave it set; cruise stays off until it is cleared).

**Trap: the HUD coding must be there from the first link frame.** If the HUD bit is set after the FR side has started to talk, the
ARM side has already evaluated its HUD layout (below) and never evaluates it again. In HMIEmu the set-up step is meant to carry
coding in the unit's serial memory images so that the firmware sees it from its first read; where in the serial memory each
block lies was **not looked up** (only the RAM addresses are known). In the lab runs the values were written to RAM instead.

### 7.5 What blank serial memories look like

Odometer 999,999 km with the red manipulation dot, clock "--:--", outside temperature +50.0 degrees, trip 000.0 km, and a
check-control message "Instrument cluster". These are the default displays, not errors.

## 8. The HUD and MOST: how a head unit draws into it

### 8.1 The ARM side's HUD terminal

The ARM application has the MOST stack (SMSC NetServices with port messages, expecting an INIC over MediaLB at FFF60000 and I2C)
and the Elektrobit function-block code for FBlocks 0x82 (HUDTerminal) instances 0 and 2, 0xE0 (KombiInterface), 0xCA, 0x52, 0xCD,
0xDF. A received message goes through a router (0x3B7120: FBlock 0x82 instance 0 to dispatcher 0x3C8150, instance 2 to 0x3CDBF8,
instance 0xFF to both). A dispatcher takes a pointer to the message: +0 source address (u16), +2 FBlock, +3 instance, +4 function
(u16), +8 operation, +0x18 length, +0x28 data pointer. It checks operation and length (errors 3 function, 4 operation, 5 length
through 0x4C8F7C), calls a generated handler whose application hook is an empty stub, and forwards the raw message (queue at
0x3F5584: 1000 entries, 2 MB of data). Function 0x300 is a container of packed messages.

The terminal itself implements functions 0x200, 0x201, 0x203, 0x204, 0x20E, 0x210, 0x218, 0x219, 0x21B, 0x21C, 0x21D, 0x21E,
0x220, 0x226, 0x227, 0x229, 0x22B and 0xC04..0xC07, and answers every call with ResultAck.

| function | name | layout |
|---|---|---|
| 0x200 | CreateInstance | `index u16, u8, u8, encoding (00 = UTF-16BE, 01 = 8-bit), name, 0`; the first word is the navigation's index, the answer carries the cluster's handle: `handle, element number` |
| 0x204 | SetVisibility | handles to show |
| 0x20E | SwitchVisibility | `hide u16, show u16`, no leading handle |
| 0x210 | SetText | |
| 0x21D | AddPolygon | a point count of 1 selects a predefined picture number (table at 0x3F391C); any other count is a polygon (event type 2, 0x3F4A14) |
| 0x22B | FrameAddItem | acknowledged and ignored by this cluster |
| 0x219, 0x21B, 0x220 | picture calls | |

Element names accepted by CreateInstance (UTF-16 table at 0x531FDC), with the handle roles of the F54: `TopFrame` (1), `ComingStreet`
(2, the street), `Distance` (3), `Unit` (4), `1.GuidingIcon`, `2.GuidingIcon` (5, 6: the two picture buffers), `1.DecreasingArrow`,
`2.DecreasingArrow`, `Bargraph`, `Potentiometer` (the distance bar), `CCP`, `1.LaneGuidance`, `2.LaneGuidance`, `TopFrame2`,
`Distance2`, `Unit2`, `1.GuidingIcon2`, `2.GuidingIcon2`, `TopFrame3`, `Distance3`, `Unit3`, `Bargraph3`, `1.JunctionView`,
`2.JunctionView`. The Bargraph element number is 0x16.

**The gate.** The terminal passes drawing calls on only while its layout (0x66C72C: 1 = TopFrame, 5 = none) is 1 or 2; text calls
are exempt. The layout is chosen at 0x3F33D4 from flags copied out of display-model section 0x1F7 (0x3F0D38), and only when one of
them changes:

- flag [2] HUD coded, [3] the coding bit, **[4] (offset 0x1FB) must be 1**, [5], [6], [7];
- [4] comes from bit 0 of the first byte of the ARM side's own link message 0x0C (FR routine 0xAB1D6 -> 0x2A5EC). The ARM builds that
  word at 0x3D77D8 from a system status (0x4E7A78, not identified; the state of the MOST network is the likely source); the request
  mask is kept at 0x3D7ADC and bit 0 is raised at 0x3D6D68, in the routine that sends a block of connection data, which only
  happens once the MOST side is up;
- the navigation texts were enabled in the lab runs by the byte at section offset **0x23C** = 1 (in the MOST runs of 8.5 and 9 the byte stays 0 in every frame while the texts are drawn: it is not an input of that flow). It is computed on the FR side at 0xBCC6C from stored
  setting word 1 (0x2AD5E, bits 1, 3 and 0x4000), coding (block 0x32402 byte 4 bit 1 and the HUD bit), the status byte 0x2A530 and a
  **manoeuvre distance with unit** (0x29700 value 1..9999, 0x29702 unit 0..8; setter 0x5CE16, reached through 0x5A8C2 and 0x55A78)
  whose change starts a display time. Where that distance comes from on the car (a link frame from the ARM side fed by the MOST
  KombiInterface, most likely) is not found.

Result: with the HUD coded from the first frame, 0x1FB = 1, 0x23C = 1, a text-and-arrow sequence shows the speed from CAN, the
street, the distance and the arrow in the HUD texture, and keeps them after check-control messages have come and gone.

**Limits seen.** Text goes only into the predefined fields (position, font and colour belong to the cluster). A picture is at most
128 x 74. A 7-point polygon is drawn; a 10-point one was not (why not is not checked). There is no way to send arbitrary pixels
for the whole HUD; AddPolygon with count 1 selects a predefined picture.

### 8.2 The INIC stand-in over MediaLB

The MOST interface chip (INIC) is modelled in the runner. MediaLB controller at FFF60000 (kernel device "MLBIODev", interrupt 0x43;
the kernel only offers register read / write and buffer calls; the driver is in the application at 0x4AD000..0x4AE8FF):

- +00 control (written 0x928000CC; the driver waits up to 500 polls for **bit 26 = locked**), +0C mask, +24 and +28 the high halves
  of the buffer addresses, +30 a bit per channel with something done, four channels at +40 + 16 n: +0 entry (bit 31 on, bit 30
  transmit; B0FB0001 control receive, F0FB0002 control transmit, A0FB0003 and E0FB0004 packet data), +4 status (bit 2 = buffer done,
  written back to clear; writing bit 16 hands over the next buffer), +C next buffer (start offset in the high half). One port
  message per buffer; a transmit buffer's length is in its first two bytes.
- The interrupt is not delivered to the application's interrupt task (entry 0x4AEB7C never runs): the runner calls the application's
  interrupt routine (0x4ADF44; set up at 0x4AD54C, next buffer 0x4AE460) directly whenever a channel has something done.
- **Port messages**: `PML u16 | PMHL | FPH | ...`. FPH bits 5:3 = FIFO (0 MCM = MOST control messages, 1 MDP = data packets, 2
  ICM = INIC control, 3 all), bits 2:1 = type (0 command, 1 status, 2 data), bit 0 = a longer header. Start: the firmware sends a
  synchronise command and takes the sync status as the answer. Every data message wants a status (FIFO and type in the first byte, 0x20 =
  sent; codes decoded at 0x4C2C54). A message to the INIC is `FktID << 4 | OpType (u16), length u16, data`.
- **What the firmware asks and waits for**: EHCIState Get -> status 0; EHCIState Set 01 02 (semi-protected) -> status 1; WatchdogMode Get
  -> status of 5 bytes (mode, timeout u16, u16); then a Watchdog trigger about once a second. Its start-up layer (struct 0x94D9D4:
  ready bits at +0x0C, mask 0x003DFFFF at +0x34) then waits for status messages the chip sends by itself, with a bit per message:
  0x40E Bandwidth 1, 0x407 MuteMode 2, 0x40F NodeDelay 4, NetBlock 003 NodeAddress 8, NetBlock 004 GroupAddress 0x10, 0x503 NIState
  0x20, 0x502 DeviceMode 0x40, 0x506 LockState 0x80, 0x50A NCState 0x100, 0x200 VersionInfo 0x200, 0x304 Priority 0x400, 0x30B
  RetryOptions 0x800, NetBlock 007 0x1000, 0x306 AbilityToSegment 0x2000, NetBlock 005 0x4000, 0x50E PMIState 0x8000, 0x30A
  WatchdogMode 0x10000, 0x303 MidLevelRetry 0x80000, 0x508 RBDOptions 0x100000, 0x510 LockTimer 0x200000 (bit 0x40000 was not found).
  A 20-byte all-zero VersionInfo is not accepted.
- **Why messages were lost**: the receive callback queues a message (0x4B2050 -> 0x4B8988) and hands it on (0x4B89EC) only while the
  "message service on" byte at 0x94EF18 + 4 is set. That byte is written by 0x4B9088, called from the EHCIState handler (0x4B00C8,
  state 2 and NIState NetOn) and the NIState handler (0x4BF3FC), and only if the byte at 0x94EF48 + 0x19 is neither 0xEE nor 0. That
  byte is the second data byte of the Bandwidth status (0x40E, stored by 0x4BAB30). A stand-in that sends five zero bytes switches the
  service off; a five-byte status with a non-zero second byte (the one used was 0A 0A 0F 00 00) lets every scripted message through:
  router 0x3B70EC, dispatcher 0x3C8150, terminal 0x3F110C, the same arguments and data as direct injections (25 of 25, in order).
  The router is a task loop: it is entered once, so a log breakpoint at 0x3B710C sees messages.

**What still does not work over MOST.** The firmware answers the first call (FBlock 0x82, function 0x200) on the **packet channel**
(MOST High protocol; a control-channel status does not stop its repeats), to the sender's address, and repeats the packet every few
seconds. Answers therefore need the MOST High receiver in the INIC stand-in (developer switch `INIC_MHP`, section 8.7). In that state none of a scripted sequence is drawn when sent over the transport (the terminal takes calls about
1.5 million blocks apart; sent 0.3 million apart most get an error); the direct hand-over is what works (8.3). Not reached: the
attached state with the network on, the FBlocks' own start-up, and HUD terminal messages arriving this way in the picture.

### 8.3 Direct hand-over (what the runs use)

The runner hands a prepared HUD terminal message to the dispatcher as if it had arrived: when the processor is in user mode in the
application, its registers are kept, the message and a branch-to-self are put below the stack, the dispatcher is called, and the
registers are restored when it returns. The MOST transport is bypassed and the answers go nowhere. This is a developer facility
(`--dev-*`), not part of the black-box port surface. Sequence used: CreateInstance for the seven elements, text (0x210) and
visibility (0x204) calls, then a polygon. On the car the CarPlay menu plugin's MOST messages do the same job.

### 8.4 Live input

`LIVE=1 run_live.sh - <tag>` (or a CAN file instead of `-`, which is sent besides) opens the family's CAN and MOST ports (announced in
`<work>/mini-f5x-hud/run/ports.json`) and hands them to the runners: CAN to the FR side (`HUD_CAN_LIVE`; one frame at a time, at most one every 12,500 ticks,
`HUD_CAN_GAP`), MOST to the INIC stand-in over MediaLB (`INIC_LIVE`, with `--mlb FFF60000:2:6 --mlb-isr 4ad390 --inic hmiemu/ports/inic.py`, the options of the
lab's first MediaLB stage; `MLB` replaces them). MOST messages are delivered one per runner block once the host is attached, which is faster than the terminal's task
rate (8.2): a sender has to space them itself. The answers do not come back (8.2). `controls.json` gives ignition (12F + 510), speed (1A1) and engine speed (0F3,
unverified) for `probe`, `bridge livi` and the app; `probe mini-f5x-hud guidance` sends route guidance over the MOST port (8.5). With `LIVE=1` the script holds the HUD coding
(`HUD_POKE=@915400000,32404=e6`) unless `HUD_POKE` is given. A live run takes longer than five minutes: the FR side runs alone until tick 880,000,000, where the link
socket opens (about 5 minutes; 200 million ticks take 69 s with or without the live input), and only then does the ARM side start. A 10-minute run (FR 1.3 billion ticks, ARM 900 million steps, `probe` ignition on and speed 80) linked after about 5 minutes; the FR side then took the live frames and sent its own (560, 393, 373, 5E0, 7BD / 7BE), but the ARM side had not reached its step limit when the run was stopped, so no picture was written (the ARM runner writes display lists and video memory only at its end). With the ARM runner the speed in the picture was not reached within ten minutes. With the ARM side on QEMU (`ARM=qemu LIVE=1 run_live.sh - <tag> 1700000000 16500`, about 9.5 minutes: 5 FR-only, 4.5 linked for 16.5 s of virtual time) and `probe` ignition on and speed 80, the HUD shows "81 km/h" (the speedometer lead) and the cluster display the check-control message "Instrument cluster" and "Service / Not available"; MediaLB carried 293 messages from the firmware and 180 from the interface chip stand-in, and the MediaLB interrupt routine was called 169 times. Without CAN (no ignition) the HUD stays dark and the cluster display shows the blank-memory defaults (section 7.5). With the C runner on the FR side as well (`FR=c ARM=qemu LIVE=1 run_live.sh - <tag> 1700000000 16500`) the same run, with the same pictures and the HUD at "81 km/h", takes 51 seconds. Giving the FR side fewer ticks per millisecond (as the 6WB's runs do) does not work here: with a quarter (12,500 ticks a millisecond, timers, link and start tick scaled alike) the FR firmware never transmitted on the link, never read a CAN object and sent no CAN. While linked, the ARM runner is the bottleneck (the FR runner waits about 90 % of the time).

### 8.5 Route guidance over the MOST port (`probe mini-f5x-hud guidance`)

What kept the transport from working (8.2) was the form of the messages, not the transport:

- **The firmware's own control messages use the short header**: FPH 04 without SCF bytes, then target address, FBlock and instance (the
  6WB's form too). The interface chip stand-in decoded only the long header, so the cluster's questions to the network master (registry,
  A01 for 52/00, CA/00, CD/01) and to the navigation (52/CFF, and a call of function 001 on 52/00) left the port as "device 0, FBlock 0"
  and nobody answered them. Decoded right, the MINI asks exactly what the 6WB asks: once the probe answers the registry with the navigation
  at 0x100 and 52/CFF with a first byte 0, the terminal's calls are carried out.
- **The calls as the F54 checks them** (dialect `f54` of hmiemu/ports/hudterm.py, from the car: nbtevo-carplay-advanced's log of the BMW
  navigation and of its own calls): CreateInstance ends with a u16 (`index u16, 01, 01, 01, name, 0, 0000`), the bar value (227) is
  `handle, i32 value, 02`, a filled polygon is kind 3. The 6WB's shorter forms are refused by this terminal's length checks.

The probe sends the first name set's start (ReleaseInstance, CreateInstance for the 22 names, FrameAddItem, line width, fill colour and
mode, bargraph type and range), shows TopFrame, street, distance, unit, Bargraph (0x16) and 1.GuidingIcon, and drives the made-up route of
the 6WB's probe with the arrow in the F54's picture box (35,15)-(85,65).

**The two FR-side stand-ins of 8.1 are no longer needed**: with the network up and the navigation answered, request bit 0 of link message
0x0C comes by itself (the text field at 0x23C stays 0 and is not needed). Only the HUD coding is held. Checked (`FR=c ARM=qemu LIVE=1 run_live.sh - <tag>
1700000000 <ms>`, `probe` ignition on, speed 80, guidance; the HUD content texture 036BA000 at the end): with the lab's three pokes
"Ringstrasse 250 m", left arrow, bar; with the coding only "Hauptstrasse 60 m", right arrow, the bar nearly empty; with the script's
defaults and 25 s of virtual time "Ringstrasse 60 m", left arrow, bar. One run of 16.5 s with the defaults ended with only the speed in the
HUD (the calls were all delivered; why nothing showed was not found).

The terminal's answers go by MOST High on the packet channel; the stand-in takes them only with the developer switch `INIC_MHP` (section 8.7); otherwise
the firmware resends its first answers (to 203 and 200) over and over and a sender sees none of them. The picture is written only at the end of a run.

### 8.6 Set-up and run

`setup mini-f5x-hud --psdz <folder>` unpacks units 23c8, 23cc, 23ca (ARM side, to `arm/`) and 23cb (FR side, `fr/23cb_flat.bin`) with swfl_unpack.py and
builds the QEMU board's flash (`jade/flash.<n>.bin`, `jade/flash.txt`: hmiemu/run/jade_flash.py with the boot block stand-in of section 2); all of it is
identical to the lab's files. `run mini-f5x-hud` (hmiemu/run_cmd.py `FrJadeRun`, settings in hmiemu/families/mini_f5x_hud/recipe.py) starts, at the first CAN
frame (bus wake-up), the FR side on the C runner with the HUD coding held (section 7), the MOST interface chip stand-in (inic_server.py with `INIC_LIVE`),
the ARM side on the QEMU board (`-icount shift=4`, the MediaLB and its direct interrupt routine call, graphics memory written every 500 ms of virtual time)
and the live renderer hmiemu/run/jadelive.py; it opens the power, CAN and MOST ports. The cluster display is the 320 x 320 buffer pair at 03000000 /
03012C00, the HUD picture the content texture at 036BA000 (512 x 128, before the warp; the HUD's frames are mirrored for the windscreen). Requirements:
`frrun`, `qemu` and `jade` (the board at the current version).

Checked (`run` in a work folder set up from the PSdZ data, `probe` ignition on, speed 80 and guidance): the FR side runs alone for about 20 seconds
until its link opens, then the first pictures come; the HUD showed "81" with "Ringstrasse 500 m", left arrow and bar, later "Lindenallee 300 m" and the
straight arrow; the cluster display the check-control messages of blank memories. 170 seconds of the run gave 30 s of virtual time (other emulators were
running on the machine), 9 cluster and 28 HUD pictures; the run stopped with all its processes on end of input. The guidance probe paces the MINI at one
call every 200 ms and a route step every 2 s (its calls still wait in the stand-in when the run is slower than real time).

### 8.7 MOST High: answers, and calls as single MOST High messages

The ARM side speaks MOST High (the MOST High Protocol, MHP) on the MediaLB packet channels exactly as the BMW 6WB does ([bmw-6wb.md](bmw-6wb.md) section 8.8: the
port-message form of MOST Data Packets, telegrams laid out as control messages, TelID 9 commands CA RequestConnection, F2 StartConnection, FD ReadyForData, FA
Acknowledge, F1 HoldTx, F3 EndTx, TelID 8 data frames `frame number, frames in the block, payload`). With `INIC_MHP=<file>` the INIC stand-in (hmiemu/ports/inic.py)
is the head unit's end at 0x100 (hmiemu/run/mhp_peer.py): it starts the connections the firmware opens to it, acknowledges their blocks and logs what comes back,
and it sends the file's entries as MOST High messages.

**Answers.** The terminal's answers come in the packetizer's blocks (`length of the records u16`, then records `FktID << 4 | OpType, length u16, data`) on **one
connection the cluster opens to the sender, named after its first answer** (82.00.203.D in these runs: the answer to ReleaseInstance; CA `01 03EE 02`, as the 6WB).
Several answers share a block. The answers to calls that arrived on the control channel come this way too.

**Calls as single MOST High messages.** A call sent as one MOST High message on a connection of its own, named after the call (82.00.<FktID>.6 from 0x100, priority 2,
frames of 1006 bytes, ended with EndTx after the message), is taken and carried out: the cluster starts it with F2 `06 02 02 03EE 03E8` (`3B 02 02 03EE 03E8` for
C05), acknowledges the block, and the answer comes on the answer connection above. Checked with ImageGetSize (`0013`, the handle alone: `C04.D 0013 00FA 0074`,
250 x 116), SetVisibility (204) and SwitchVisibility (20E), and ImageAddBitmap. A connection left open holds the next one of the same priority (HoldRx `0081`);
ending each message's connection avoids that.

**Correction: one call can be about 60 KB.** StartConnection is `F2, frames a block, 2, priority, frame size u16, ...`: the receiver grants
as many frames a block as its buffer takes (MhpRxTrigger 0x800FD4D0: min(buffer / frame size, 0xFFFF / frame size, 255)). The stand-in took the constant
byte 2 for the frame count, so it cut every message into blocks of 2 frames, and the receiver handed each block on as a call of its own. With byte 1
(`hmiemu/run/mhp_peer.py`, `INIC_MHP_FPB` caps it for tests) a whole C05 goes as one block: the 6WB grants 65 frames of 1006 bytes for C05 and drew a
57.6 KB picture from one call; the MINI F54 HUD grants 59 and drew a 33 KB full-HUD map from one call; the MINI digital cluster grants 61 and drew 4 to
56 KB from one call each (60 KB, 62 frames, needs a second block and is not drawn). `hudterm.py --mhp-seg <bytes>` sets the C05 size of `--mhp`.
The text below about 2002 bytes a call describes the old stand-in.

**ImageAddBitmap (C05) over MOST High.** One MOST High message (one block of 2 frames) is one C05 call, so a segment can carry 2002 bytes of picture instead of
the control channel's few dozen. A longer call does not go: sent as one packet over three blocks (the request's last byte 1, blocks marked first, middle, last, as in
[bmw-6wb.md](bmw-6wb.md) section 8.8), all three blocks were acknowledged but only the first became a C05 call (one answer; the picture stopped at row 45). The car's form was used: format 0x83, 16-bit run-length pixels (nbtevo-carplay-advanced `tools/hud_c05.py --f54`), handle
0x13 (1.JunctionView) after SetVisibility 1 off, 0x10 and 0x13 on, SwitchVisibility 0x14 -> 0x13. A 248 x 116 ruler picture (5140 bytes of picture data):

| route | calls | from the first call to the last answer (board time) | drawn |
|---|---|---|---|
| MOST High, one message a segment | 3 segments of up to 2002 bytes | 111 ms | yes: texture x 158..405, y 0..115 (the box at x = 0 starts at texture x 158) |
| control channel, segmented telegrams (INIC_SEGMENT=45) | 44 segments of 118 bytes (3 telegrams each), sent 50 ms apart | 2.18 s; each answered about 20 ms after it was sent | yes, the same |
| control channel, unsegmented telegrams | 26 segments of 200 bytes | no answer | no |

The answers to C05 come on the control channel (`handle, 00, segment number`) on both routes. Faster pacing of the control-channel segments was not tried, so the
control channel's best time is not known (on the car each call took about 100 ms). The texture offset matches the car, where x = -158 filled the HUD.
Not known: whether the car's head unit can open a MOST High connection named after a call (82.00.C05.6) for an application; what it puts into the fields of CA and
F2 itself.

**Polygons outside the picture (AddPolygon 0x21D, filled, kind 3, as single MOST High messages into 1.GuidingIcon, handle 5).** The picture lies at texture x 256, y 27 (a square
sent at x 5..25, y 55..70 is drawn exactly there). Every polygon is answered (21D.D with the data) and is clipped, none stops the terminal:

| sent (picture coordinates) | drawn |
|---|---|
| x -20..15, y -15..10 (over the left and top edges) | x -1..15, y -1..10 |
| x 110..150, y 60..95 (over the right and bottom edges) | x 110..120, y 60..72 |
| x 135..160, y 20..40 (right of the picture) | nothing |
| x 40..60, y 85..100 (below it) | nothing |
| a thin triangle from x 90 to x 30000 | x 90..120, no wrap |
| a thin triangle from x 30 to x -30000 | x -1..30, no wrap |

So the clip rectangle of this picture is x -1..120, y -1..72, not the 126 x 77 that ImageGetSize gives for the icons; points are 16-bit signed. Polygons into the junction view (handle 0x13, a
bitmap picture shown with SwitchVisibility 0x14 -> 0x13) are answered but not drawn, as on the 6WB. The probe's own show and text calls had not been carried out within 45 s of board time
(it sends a call every 1.5 s), so the run sent SetVisibility for handles 1 to 5 and the texts by MOST High before the polygons.

Run (developer switches; `INIC_LOG=1` prints the MOST High commands and records; the probe guidance plays the network master and the navigation and sends the
start-up on the control channel):

    # one line per entry: <board time us> g <fblock>.<instance>.<fkt>.<op> <hex>   (h <records hex> for a packetizer batch)
    INIC_LOG=1 INIC_MHP=<file> FR=c ARM=qemu LIVE=1 sh hmiemu/families/mini_f5x_hud/run_live.sh - <tag> 1700000000 45000
    python3 -m hmiemu probe mini-f5x-hud ignition on; python3 -m hmiemu probe mini-f5x-hud speed 80; python3 -m hmiemu probe mini-f5x-hud guidance

The run takes about 3 minutes; the HUD texture is `r_036BA000.png` in the run's folder. Checked with the units of section 1 (23c8 010_002_000).

## 9. State today

**Unit versions.** Two addresses of the run depend on the versions of the units, `recipe.FR_VERSIONS` / `ARM_VERSIONS` (the run takes those of the versions the set-up recorded in `setup.json`, `adapt_env`):

| unit | version | what | address |
|---|---|---|---|
| 23cb (FR) | 010_003_000 | HUD coding byte (byte 2 of the third coding block), `HUD_POKE` | 0x32404 |
| 23cb (FR) | 010_006_001 | the same: the coding blocks moved up by 0x94 (pointer table entries 0x323C0, 0x32416, 0x32496, ...; read from RAM after the start-up) | 0x32498 |
| 23c8 (ARM) | 010_002_000 | MediaLB interrupt routine's wrapper (calls the driver's handler 0x4ADF44) | 0x4AD390 |
| 23c8 (ARM) | 010_005_001 | the same wrapper (found by the shape of the handler and of the wrapper, file offset - 0xB0000) | 0x4ADA78 |

The older versions come with PSdZ `data_swi`, the newer with 4.59.40; a set-up with other versions warns. What changed in the two firmware images, function by function, is in [mini-f5x-hud-versions.md](mini-f5x-hud-versions.md). **With 4.59.40's units and these addresses** the MOST stack comes up (a run of 290 s: "MediaLB: 2384 messages
sent by the firmware, 1850 delivered, interrupt routine called 1760 times", before: one message), the HUD is coded and shows the speed, and the probe's guidance session opens (`probe mini-f5x-hud guidance`: the cluster
asks the registry, then the navigation). **The older versions draw the guidance, the newer do not.** `run` with the older units (23cb 010_003_000, 23c8 010_002_000, 23cc 010_002_000, 23ca 010_000_003), `probe` ignition on, speed 80 and `probe guidance --direction right --street Sample --distance 1.4km` (a run of 200 s, 78 s of virtual time) gives the HUD the speed "81", the street "Sample", "1.4 km", the right arrow and the distance bar; the HUD's display lists grow from 54 s of virtual time (the guidance fades in). With the newer units the same run (112 s of virtual time) leaves the HUD at the speed: the link traffic, the display model, the terminal's messages, the layout gate and the "HUD selection on" event are the same in both runs, and the difference is inside the HMI's rebuilt state machine ([mini-f5x-hud-versions.md](mini-f5x-hud-versions.md) section 6). The set-up says so (`recipe.KNOWN_LIMITS`); a PSdZ data folder with the older units gives guidance.

Works:
- FR side runs through its start-up, restarts, and normal operation, with the two serial memories; transmits its cluster messages.
- ARM side runs the kernel and the application with the three interrupt controllers, timers, serial ports, I2C and graphics
  controller models; draws the cluster's normal screen and the HUD picture.
- Both processors in lock-step; cluster screen and HUD frames follow speed (12F, 1A1), speed-limit and no-passing signs (287),
  the cruise arch (289 modes 3 and 4) and the collision warning (33B), given the right coding bits.
- Navigation texts, the distance bar and the arrow in the HUD from HUD terminal calls over the MOST port (8.5), and through the direct hand-over.
- A recorded link can be replayed alone into the ARM side and reproduces the live run's lists exactly (a developer facility used to
  find what each section does).

Open:
- The HUD coding must come from the serial memory images (location of the blocks unknown); the lab runs wrote it to RAM.
- The MOST transport: MOST High receiver and sender in the INIC stand-in (the terminal's answers); which MOST message sets request bit 0
  of link message 0x0C and the manoeuvre distance on the FR side is not pinned down (they come once the network is up and the navigation answered, 8.5).
- The real ARM boot block's contents.
- 289 fields beyond the display mode; 33B flashing phases; 31C.
- A 10-point polygon is not drawn.
- The FR side powers down after about 430 million ticks if nothing keeps it awake in the run.
- Signals from the other CAN messages in the list (about 150 identifiers) are not explored.

## 10. Traps in short

1. `swfl_000023cb` has mixed raw and compressed segments.
2. The ARM boot block is missing; without the stand-in table the kernel faults.
3. The ARM transmits through a different serial port (FFFE2000) than it receives on (FFF50000).
4. No I2C model: the application stands still. Not both display syncs: the first swap never returns.
5. A register polled many times unchanged is "flipped" by a generic runner aid; the modelled interrupt controller's vector
   register must be exempt, or a data abort follows in the kernel's dispatcher.
6. Bandwidth status with a zero second byte switches the MOST message service off.
7. HUD coding must exist before the first link frame.
8. Second serial memory on channel 3: chip select is bit 3, not bit 2, of port 0x17.
9. Trapezoid texture stepping: start values and d/dy along the start edge.
