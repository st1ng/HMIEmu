# Family `g30-mid`: G-series "IC Mid Evo" cluster

Both processors run the real firmware on two QEMU boards, joined by their link, with CAN into the function
processor, SOME/IP on the graphics unit's Ethernet and a host renderer for the GPU. The 1280 x 480 instrument display is drawn,
speed and engine speed follow CAN, and turn-by-turn guidance sent over SOME/IP is drawn by the firmware. The 800 x 480 head-up display
picture stays black. The picture-in-picture request is accepted but no video window opens.

Terms: **KSS** and **GSS** are the names the unit descriptions use for the function-processor and graphics-processor software.
**INTEGRITY** is the Green Hills operating system; **address spaces** (VAS) are its protected application areas. **Candera** is the
user-interface framework; **Vivante** and **galcore** are the GPU and its kernel driver. **VPU** is the i.MX6's video decoder. **PiP**
is picture-in-picture, the head unit's video shown inside the cluster. **C_CAN** is Bosch's CAN controller design. **RIC** is the
Remote Instrument Cluster SOME/IP interface (see [../SOMEIP.md](../SOMEIP.md)).

## 1. What the unit is

Logistic name `IC_MID-JCI` ("IC MID Evo"), the mid-range cluster of the G11 / G12 / G30 / G31 / G32 / G38 (series S15A in the PSdZ database, 48 variants).
It uses the same system as the MINI digital cluster ([mini-digital.md](mini-digital.md)): i.MX6, INTEGRITY, the same three address spaces and task
names, Vivante driver, Candera HMI. The link's message catalogue is not the same one.

| processor | what | units (2018 data) |
|---|---|---|
| function processor | Cortex-R5 microcontroller of the Cypress / Fujitsu **FCR4 "Titan"** family | `swfl_00003317` (flash 0x01080000, ends 0x01200000), `swfl_0000331b` (version 005_012_000, 32 KB of code at 0x017E8000..0x017EFFFF) |
| graphics processor | i.MX6 Dual/Quad, INTEGRITY 11.0.4, Candera, Vivante | `swfl_00003318` (kernel and application, NOR 0x08220000, 12 MB), `swfl_00003319` (resources, NOR 0x08E00000, mapped at 0xDCE00000), `swfl_0000331a` (32 MB, "at 0x40100000": the NAND contents) |

Unit 331B is the function processor's second unit: during start-up 0x01163400 calls 0x017E8000 (`mov r1, #0x3E8000; add r1, r1, #0x1400000; bx r1`,
the argument a structure at 0x01A027E8); the data it refers to at 0x017F0000..0x017FFFFF is not part of the unit (taken to be written by the firmware
itself). Without 331B the processor runs into empty flash.

## 2. The graphics unit on QEMU (board `minidig`)

Same board as for the MINI digital cluster; what differs for this unit:

- **Image**: the 3318 unit laid out as in RAM (kernel at 0x40011000 = physical 0x10011000), by the same scheme as the MINI: section lists in the kernel's
  and the application's `.secinfo`, contents packed in list order, gaps left out after the kernel's `.secinfo` (`.intercall` has contents although flagged
  without). Address spaces: **Application_VAS** (`.RO` at 0x439B0000, 7.7 MB), **Safety_HMI** (0x480E0000) and **SomeIP_VAS** (0x47E90000). **GALcore 4.6.9 is a
  kernel boot module here**, not an address space. Frame buffers in the section list: 1280 x 480 x 2 and 800 x 480 x 2.
- Kernel console: INTEGRITY v11.0.4, "Freescale i.MX 6Dual/6Quad SABRE Automotive @ 792 MHz", IP address 160.48.198.96, 512 MB, 108 initial objects, "Boot
  Initialization Completed". Then Application_VAS, Safety_HMI and SomeIP_VAS run.
- **Kernel landmarks**: vectors 0x400CA040 (svc 0x400CA048), console text 0x400AA298, assertion 0x400AB16A and 0x400AB068 (file, line), boot modules listed at
  0x400DF37C (NAND IODevice, Resource Manager, Dynamic Loader, TCP/IP, GALcore, OSA Helper, System Resources, I/O Termination Tasks, Late KernelRange Clear),
  initial tasks started by 0x400B4F38, idle 0x400D3D78.
- **Patches and board changes**: the cache level check (0x100CB588) and the temperature sensor wait (0x10028D72) are patched in the image; the **global timer
  counts at 396 MHz from reset** (a change to QEMU's `a9gtimer.c`, made by the board build): the kernel's tick code (0x4002216C) compares the counter with a
  deadline taken from the time since reset and stops in an assertion otherwise, which with QEMU's timer (100 MHz, started by the guest) happened or not
  depending on host speed; QEMU's translator treats `strex r0, r0, [r1]` (status register = value register, 0x400CDC4A, on a rarely taken path) as undefined,
  and the kernel then stopped with fatal error 0x259 a few seconds in at random: the board build takes that check out of QEMU's ARM translator (a Cortex-A9
  carries the instruction out).
- **OpenVG core**: a stand-in for the third Vivante core (GC355 at 0x02204000, identity 355 / 1215): GALcore brings up three cores. Its VG part needs
  feature bit 28 (FE 2.0) and minor-feature bits 13 and 18 (VG 2.0, VG 2.1) in the identity registers (0x40083C36), else `gckVGCOMMAND` construction returns "not
  supported" (-13), the whole driver start fails (0x4007DEAE) and the application waits for ever for the resource "GCSConnection" (0x004952A6). The VG core gets no
  drawing commands in a run; the 2D core none either.
- **Debugger caution**: stopping this kernel early with a debugger makes the timer assertion fire; set breakpoints before the start.
- The SPI register writes are logged with the guest's program counter (the SPI driver is in the kernel here: 0x40015CF0).
- The board's 3D core identity is the same as the MINI's (see [mini-digital.md](mini-digital.md), section 4).

## 3. Storage and coding of the graphics unit

Without the following the application asks the kernel for a reset about 0.5 s after start (IODevice 0x29, command 3; the kernel then loops pulling the
watchdog's line, 0x400121EA); with the watchdog action off that looked like "goes quiet".

- **Directory in NOR flash**, two copies (0x09FC0000 and 0x09FE0000); same layout and rules as the MINI's NAND super block, with one-byte ids and without the
  "5".
- **A record on NAND blocks 0..4**, kept by a separate module: magic E5CCBAFB..., 0x20C data bytes at page 5; the mount wants its second u32 = 0 and its
  third >= the directory's sequence number. The application has no code that writes it: the boot loader or the programming session must.
- **Area 3 on the NAND partition** (chip block 5 on), whose first block is a file table. **Unit 331A is that area as it is**: block 0 = table (bytes `01 00 02 03`,
  9 files), then the files: 5 VP8 clips (IVF, 1280 x 480: welcome and goodbye animations of the BMW and eDrive; 121, 121, 86, 86, 87 frames), one "MX6D"
  file and three Candera asset files.
- Mount code: 0x002744C0 (reads the copies through 0x002733CC, validates with 0x0027442E, parse 0x00273620, rules 0x00273BBA / 0x00273B84, file table
  0x00273D76); the record: 0x002734AE via 0x00272D2C. An image tool builds all of this from the units.
- **Boot loader's table** at NOR 0x08200000 (0x1EC bytes, read through IODevice 0x29, kernel 0x400121B4): must not be blank flash; the application follows a pointer
  from it (0xFFFFFFFF gives a data abort in the kernel's copy, fatal error 0x259). All zero works, as on the MINI.

**Coding data comes first.** Message 2401 (section 5) carries the cluster's coding data: 197 bytes (handler 0x001F8B32 to 0x001F1DF2, event 1). With **all zero** the
HMI draws nothing; with **all 0xFF** it draws at once. The bytes' meaning is not worked out (items: the whole blob = data item 1; bytes 0xC1, 0xC2, 0xC3 = items 55, 56,
0xE1; bytes 0xC4 and 0x12 are kept by the HMI wrapper, 0x001F1E46). Real coding values would be better than all-FF. The function processor builds 2401 from its own
stored values (section 4.5).

## 4. The function processor (3317 + 331B)

### 4.1 The MCU and the board `minikss`

The address map of Cypress / Fujitsu's FCR4 family (data sheets "CY9DF125 Atlas-L" and "CY9EF226 Titan", both public) fits exactly; it is **not** a Traveo S6J3200
(that manual's map does not fit). Base addresses: system controller 0xB0600000, watchdog 0xB0608000, RTC 0xB0618000, external interrupts 0xB0620000 (EIRR +0x0C, EIRCR
+0x10), retention RAM 0xB0638000, ADC 0xB0700000, free-run timer 0xB0708000, PPC 0xB07E8000, sound generator 0xB0800000, CAN0 / CAN1 0xB0808000 / 0xB0808400 (this cluster
uses a third at 0xB0808800), port protection unit 0xB0A00000, GPIO 0xB0A08000, reload timers RLT0..9 from 0xB0A10000 (the OS tick is RLT9 at 0xB0A12400), I2S 0xB0B20000,
CRC unit 0xB0B30000, SPI0..2 0xB0B38000.., **ARH0 0xB0B40000** (Titan only), DMA 0xB0C00000, interrupt controller 0xB0400000, TRCFG 0xB0410000, TCFCFG 0xB0411000,
EEFCFG 0xB0412000, system RAM configuration 0xB0D00000, boot ROM 0xFFFF0000.

Board model (Cortex-R5F), each read from the firmware:

- **Memory**: flash 0x01000000 (3317 at 0x01080000), RAM 0..0x7FFFF, 0x01A00000 (2 MB), 0x02000000, 0x0E800000. Unknown registers (0xB0xxxxxx, 0xFFFEFxxx) are kept
  as written, with held bits for the clock states.
- **Exceptions**: the boot ROM at 0xFFFF0000 sends each through the table at 0xFFFEFF80 that the firmware fills. QEMU has no vectored interrupts for Cortex-R: the board build
  adds a hook (`arm_vic_vector`) the board fills.
- **Interrupt controller** at 0xB0400000: unlock +0xD30 (0x17ACC911 then 0x17B10C11), handler addresses +0x090 + 4 n (copied from the image's table at 0x01080028),
  level bytes +0x8B0 + n, +0xC98 bit 0 = on, +0xC48 = hold clear (the handler writes its number).
- **Operating-system timer**: 0xB0A12400 (+0x10 period 0x752F, +0x08 control, bit 16 = period over, cleared by writing bit 17), interrupt 187, taken as 1 ms.
- **Serial units** are Cypress **HS-SPI** blocks (B0B38000, +0x400, +0x800; interrupts 49/50, 52/53, 55/56): +00 MCTRL, +0x14/+0x18/+0x1C and +0x20/+0x24/+0x28
  transmit / receive flags, enable, clear, +0x34 DMCFG, +0x38 start, +0x39 stop, +0x3C byte count, +0x40 status with the FIFO levels, +0x4C FIFO configuration, +0x50 and
  +0x90 FIFOs with 32-bit entries. A transfer ends for the firmware with the receive interrupt "more entries in the receive FIFO than the threshold" (+0x20 bit 0,
  threshold +0x4C bits 3..0), handler 0x010BE144 to 0x010C00EC. Each handler ends with a read of its clear register, which the model takes as the acknowledge of "select
  released" (a guess that makes it run). Serial transfers finish after a delay (20 microseconds a frame). Unit 1 carries a **25-series SPI EEPROM** (05 status, 03 read with
  a 2-byte address, 06 / 04, 02); the firmware reads 106 blocks (first at 0x0064, 0x006A, 0x00A2, 0x2207) and writes 193 times while filling its defaults.
- **16-bit timers** (0xB0708000 / 400 / 800 / C00, 0xB0818400): +08 bit 0 on, +02 period, +00 a down count the firmware reads to measure time; timer 0 counts up through
  16 bits, the others down from their period; clock before the divider 32 MHz, a guess. The application's delay routine 0x010FC124 uses timer 0.
- **Start-up waits answered exactly** (not by "invert a polled register", which kept 0xB0C00004 inverted for good; its bit 30 made the serial driver abort every job at
  0x010BD7BC): clock ready bits 0xB0600180 bits 16..18 and 0xB0600284, 0xB0C00004 bit 31, 0xB0A00248 bit 8, 0xB0618004 bit 0 (held), the lock of 0xB0410000 (key
  0xACC55ECC then 0x5ECCB10C at +0x08, state in +0x00 bit 8) and the boot ROM's vector set-up flag (0xFFFEFF60 bit 0 after the key at 0xFFFEFF58).
- **Cold start flag**: the C start-up code (0x01082A40, entered through the literal at 0x01081DFC) only runs its section tables (clear list at 0x011ECB10, packed copy list at
  0x011ECB40: {destination, source, size}) when **0xB0600384 bit 25** is set, a "this is a cold start, RAM is not kept" flag of the reset block. With the register reading 0 the
  firmware treated every start as a wake-up with kept RAM and ran with all initialised data zero; that was a "deliberate halt" at 0x01109B0C (the diagnostic application's cyclic
  routine 0x01109AB8 counting a counter down to a branch-to-self, i.e. a reset by watchdog). The cold path also uses a second key lock (0xB0D00000: 0x5ECC551F then 0x551FB10C
  at +0x0C, state in +0x00 bit 8) and waits for 0xB0C00044 bit 31.
- **8-byte accesses**: `strd` / `ldrd` to registers must be allowed (the register region must permit 8 bytes), else every 64-bit port write is lost.
- **GPIO** at 0xB0A08000: per port (0x20 apart) +00 sets and +08 clears output bits (64 per port); pin levels read at 0xB0A08300 + 8 * port. The pin driver (write 0x010AC390,
  read 0x010AC69C) is used by the CAN transceiver driver, which sets two pins (channels 0x30 and 0x2E) and reads them back; without the model its mode request (0x01091228)
  failed and the bus state manager (cyclic function 0x010930E4, state at 0x01A04454 + 4, 100 ms repeat) kept redoing stop and sleep.
- **Interrupt sources by handler**: 1 watchdog (0xB0608000); 13, 14, 164, 168 ARH0 (0xB0B40000, two pairs of lines); 165, 172 CRC (0xB0B30000); 31 the A/D converter (0xB0700000,
  16 channel bytes at +0x70); 49..56 the serial units; 74, 77, 79 external interrupts (0xB0620000; bits 5, 8, 10 of 0xB062000C); 101 the RTC; 104..107 timers; 113 0xB0818400; 176
  0xB0600400; 187 the OS timer; 208, 214 0xB0738000 / 0xB0739800; 63 the CAN controller at 0xB0808800.

### 4.2 CAN

A **Bosch C_CAN at 0xB0808800**, interrupt 63, configured at 0x011D9BB8 (base, 500 kbit/s). The firmware writes control = 0xC1 (init, configuration change, test), bit timing
0x2F81, sets up message object 1 through interface 1 (command mask 0xF3, arbitration 0xA000, message control 0x0880), switches its output on (+0xCE = 1). The model follows Bosch's
public C_CAN User's Manual (revision 1.2): RxOk and TxOk in the status register are only reset by the CPU (not by reading); RxOk is set for every good frame whatever the
acceptance filtering says; reading the status register only takes back the status interrupt (0x8000 in the interrupt register); the interrupt line follows IE alone; the
reset value of the control register has Init = 1; FIFO buffers: an object that still has NewDat and is not the last one (EoB = 0) is skipped and the frame goes to the next matching
object; a received data frame also resets the object's transmit request; a transmit request is carried out a little later (within a millisecond) and waits while Init is set. Both
message interfaces, up to 128 message objects, status and message interrupts, acceptance masks. The model delivers one received frame per 0.25 ms (as on a 500 kbit/s bus); bursts
otherwise overflow one object.

**Receive objects** (2..60, set up by 0x0108F4xx; 61..64 take everything else, 1 is the transmit object): 03C, 08F, 0A5, 0AB, 0C0, 0D9, 0F3, 0FC, 163, 173, 199, 19A, 1A1, 1C3, 1C8,
1EE, 203, 254, 287, 297, 2A5, 2AE, 2BB, 2C4, 2EC, 2F3, 2F4, 2FA, 2FC, 30B, 319, 32B, 342, 349, 36C, 378, 37F, 3A8, 3AD, 3B4, 3D8, 3E9, 3F9, 3FD, 40C and 6F0..6FD.

**Checked messages** (CRC-8, polynomial 0x1D, table at 0x011E4414; started with the message's data identifier, low byte then high byte, then bytes 1..7; the identifier in
brackets; the routine is at 0x0111BEE4): 03C (C5), 0F3 (A6), 1C3 (31), 203 (4C), 297 (89, 6 bytes), 2BB (60), 319 (1B), 3A8 (33), 3FD (39, 4 bytes).
**1A1 is not checked.**

**Transmitted** (once the bus is awake): 1B3, 1C0, 2CA, 2F7, 2F8, 312, 320, 328, 330, 332, 336, 35C, 35E, 360, 362, 364, 366, 371, 373, 379, 394, 3AE, 3AF, 3B2, 3CA, 3CF, 3F4, 3F5, 40D, 416,
41A, 42A, 560 (network management), 5E0.

### 4.3 What keeps the bus awake: network management and the vehicle state

- Received messages are dropped in the communication layer (0x0109925C) while their **message group** is off. The groups are switched by the mode rules at 0x010CA3A4..0x010CB5C0; the
  action lists at 0x010C9EFC.. set one group bit each. The receive groups (0, 4, 5, 7, 11, 13, 17, 21, 23, 25; tables 0x011D520C and 0x011D7878 give each message's groups) go on when
  the matching **partial network** is not "no communication" (bytes at 0x01A04168.., written by 0x0108D8B4, the mode manager's partial-network notification) and diagnostics have not
  disabled communication (0x01A0A1EB not 3).
- Network management ids are 0x500 + node address. The cluster's own frame is **0x560** (control byte 0x40 with the partial-network bit 6, node 0x60, then the partial-network bit vector,
  all zero), sent about every 1.5 s while awake. The cluster only joins on the body controller's frame **0x510** (other ids in 0x500..0x57F do nothing). With 0x510 carrying control byte
  0x50 (partial-network bit plus active wake-up), node 0x10 and all partial-network bits set, every partial network goes to state 2, all receive groups switch on, CAN 03C is taken (vehicle
  state byte 0x01A0E045 = 0x0A) and the cluster sends its own messages. A frame with an id 0x500..0x57F other than 0x510 does not help; the wake-up line's handler (0x010B5BC8) only reports
  while the capture unit is in its sleep mode.
- **Vehicle state**: the application asks for full communication in 0x01136310: thirteen "reason" bytes at 0x01A0D03C.. (filled by 0x011366CC) are combined through the table at
  0x011E88A8 (reasons 1, 3, 4, 11 and 12 count). **Reason 12 is the vehicle state**: 1 when the byte at 0x01A0E045 is 7, 8, 10 or 12 (BMW's vehicle condition: 7 testing / diagnosis, 8
  establishing readiness to drive, 10 driving, 12 ending it). That byte comes from **CAN 03C** (handler 0x011217F8): byte 0 = checksum (CRC-8 as above, number 0xC5), byte 1 low nibble =
  counter (0..14), byte 1 high nibble not F, bytes 2..5 not all FF, byte 6 low nibble = the state. An example frame: byte 6 = 0x0A (state 10, driving), counter incrementing.
- Wake-up source 0x20 is reported by the transceiver driver's init (0x010AE418) when both of its status pins read 0; it needs no validation time and is validated at once (0x010AE538),
  before the communication manager is initialised. `0x0109BC94(0, 1)` is called every 10 ms from 0x010C8518.
- The diagnostic session manager (state block 0x01A0AFB0; sessions 01, 02, 03, 41, 70, 71) is the owner of the halt that was a missing cold start; it is **not** in the way once the cold-start
  flag is held.

### 4.4 The remote handler ARH0 and the display module behind it

ARH0 (0xB0B40000, Titan only) is a remote handler: register transactions with a chip at the far end of a video link, plus events coming back. The data sheets only give its base address;
the model follows the firmware's driver (0x0119xxxx..0x011A4xxx, error hook module 0x1FF). Layout: +00 written with buffer << 24 to trigger; +04 and +14 status and control of two controllers;
+05 / +15 polled; 16 buffers with a command byte at +0x68.., +0x88 + 4n (A) and +0xC8 + 4n (B) words, control at +0x24 + 4n; **a command byte**: bit 0 = write, bit 1 = address at or above
0x100000, bits 3..2 = width (byte, half word, word) (0x88 and 0x8A are word *reads*; an earlier model took them for writes and the firmware never got an answer); addresses at or above 0x100000
are preceded by a write of the top bits to the remote register 0x22014. **Buffer control**: bit 8 = done, bit 16 = interrupt wanted, bit 0 written = done taken back, bit 28 = read, bit
29 = a run of words (each time the driver sets bit 16 again the next word is there), bit 17 = the run goes through a DMA channel (request source 0x1C3 + n in 0xB0C02800 + 4c, the channel's
interrupt is 164 + c; all words but the last); start register +00 with bit 30 = abort. The polling write routine (0x011A3Fxx) waits for bit 8 in a counted loop and aborts after it; the
model used to raise the interrupt for those too, and the handler then stored the written value through the previous read's pointer. Interrupts 13, 14, 164, 168; DMA channels at 0xB0C00000 +
0x40 n (n < 8; error hook module 0x2FF). Two controllers = two remote devices; 51 handles map to (buffer 0..15, controller 0 / 1) in the table at 0x011DAF80. Events are dispatched by id
through the tables at 0x011DAF60 (controller 0: ids 0x12, 0x4D, 0x51 to 0x010D3924; 0xBE to 0x010CF4B0) and 0x011DAF24 (controller 1: id 0x13 to 0x010F6CA4). Event 0x12 carries a word with a
3-bit kind and two values (0x010E85B8), gated by a byte of the stored configuration. The driver is "started" when register 0xB0B40004 (and +0x14) bit 16 reads 1 (set in 0x0119D0C0, array at
0x01A0DE9C).

The manager of this remote device (outer state machine 0x010E0FA8, mode at 0x01A0108C; inner one 0x010E1E10, state at 0x01A010D0, steps 1..7) is what earlier notes called the "coding manager": it
sets the flag **0x01A0C541** that the configuration sender needs. Steps:

1. Reads remote 0x300000 (handle 0x0F, result 0x01A006B4, copied to 0x01A006F8); the top byte has to be 0x11 or 0xAA; then writes 0x11000000 there.
2. (Reader 0x010DE2D4, state 0x01A01004) Reads a layout byte (0x17F4004), header words (0x17F6004, 0x17F6008, 0x17F4016, 0x17F4020) and compares them with its own stored copy (RAM
   0x01A007D0..); if they differ it fetches block A (0x658 bytes at 0x17F4000) and block B (0x114 bytes at 0x17F6000). Words are stored high byte first in the module. Each block's first word is a
   checksum over the rest (0x010E9920); a mismatch ends in the fault state.
3. and 4. (0x010E1C6C) Bytes 4..19 of block A have to be 0xFF or within the limits of the tables 0x011DE1C4 and 0x011DE1D4 (2..2, 0..1, 0..2, 0..5, 0..1, 0..2, then 0xFF only). All-zero content fails here.
5. (not detailed)
6. (0x010E1BD4) Takes bytes 8, 9, 0x67F and 0x680 of the blocks into 0x01A0E080..83 and sets the flag.

**What the module is: most likely the head-up display** (unverified: the function processor's firmware has no names for it). Block A holds 648 16-bit fields (table 0x011DE1F4), mostly 12 rows
of 37 values 0x50 bytes apart (offsets 0x8A..0x3FA): the shape of a picture warping grid (windscreen correction), which a HUD needs and a cluster panel does not; the graphics unit carries a
complete HUD scene (`hud_2d_mid`, `HudFbServer_800x480`) and renders a second 800 x 480 picture; the sensor reads (0x98018..) fit a HUD's brightness and temperature sensors. The flag is set only on
this path; whether the firmware skips the wait when the HUD is coded as not fitted is not checked (blank coding selects "everything fitted").

The model has remote registers at start and a file as remote memory. The module's memory is a **stand-in**: zero except for the checked bytes, with the checksums the firmware computed for that
content. **The real content of the blocks is not known**, so whatever the firmware derives from them (backlight, calibration) runs on placeholder values. With the stand-in, the firmware sets the
flag by itself; no hand-set flag is needed.

A steady dialogue with remote device 0 also exists: block writes to 0x0A8300..0x0A830C, 0x033474, 0x036814, 0x300000 and 0x098005, single writes 0x022014 = 3 and 0x000020 = 1, and a poll of 0x098009 that
always reads 0.

### 4.5 The display chip on serial unit 0

Serial unit 0 (0xB0B38000) repeats 8-byte exchanges to a chip that answers nothing in the emulation. Protocol from the driver (0x010CC4C8..0x010CDA28, a table of {command, value} pairs at 0x011DA250..):
8-byte transfers `[0x12 write / 0x92 read][register address, 3 bytes, low first][value, 4 bytes, low first]`; register 0x044010 is read first and, when not 0, a key is written to 0x04400C; then a long
configuration (blocks 0x0440xx, 0x04A0xx and 0x04C0xx - two alike, with training patterns -, 0x0487xx, 0x04A3xx / 0x04C3xx) and a cyclic status check: 0x04A214 and 0x04C214 need bits 22 and 6, 0x04A20C
bits 18..16, 0x04A308 bit 8. The model keeps registers and returns those values. Probably Fujitsu's MB88F33x "Indigo2" display / video-link controller (APIX); **not confirmed** (its hardware manual
could not be read).

### 4.6 The link to the graphics unit

The link is serial unit 2 (0xB0B38800, interrupts 55 / 56), low bit first (each FIFO entry's low byte leads, and every byte is bit-reversed against the graphics unit's port). The graphics unit's
ready line is the edge input 0xB062000C bit 5 (interrupt 74, handler 0x01087768, link state machine 0x01086AEC; transport 0x01086xxx..0x01089xxx, message stubs 0x01083200..0x01086000, one per message, all
through 0x0108AB14(id, length, data)). In the emulation the request line is taken as up from a frame's first part to its acknowledge byte (the real pin is not identified). Frames of 4 times 16 bytes plus an
acknowledge go both ways, all acknowledged with 0x55 by both firmwares (1209 of 1209 in 30 s).

Protocol and message ids (same code and protocol as the MINI cluster, see [mini-digital.md](mini-digital.md), section 5; the library sits at 0x00016500..0x0001B500, receive switch 0x00018B30) with three differences:

1. **every byte goes over the line bit-reversed**;
2. the master's request line is read on **bit 30** of the same GPIO IODevice (GPIO5 pin 30);
3. the message catalogue: group bases at 0x0054B0A8 (0, 2, 7, 23, 52, 55, 59, 60, 74, 75, 118, 124, 259, 361), kind table 0x0054BB74, buffers 0x0054B23C; 290 received messages (id to
   largest length, handler, kind; the table is a generated resource).

Traffic. Graphics unit to function processor: 1001 (alive counter), 2101 (software units), 1104, 1400 (HMI state: 1, 2, 3; first value 01 until configured), 130D, 1600, 1800, and, after data messages have
arrived, a burst of 1Bxx and 2Bxx. Function processor to graphics unit before it is configured: 130D, 2304, 2305, 2306, 230E, 2317, 2318, 231B, 1319, 131A, 1600, 1800. **After the configuration flag is
set** (section 4.4): 2401 (the configuration, 197 bytes, from the processor's own stored values), 191B, 1B64, 1A02 and all of 1900..192A.

**Start gates of the HMI**: message 2401 (configuration, exactly 197 bytes). 191B, 1B64 and 1A02 (one byte each) set the events 2, 4 and 8 (0x001F2122); after those the HMI initialises and loads the three assets from
NAND. Message 1402 sets a mode byte (0x0109C27C). The HMI's own trace (0x000EA280 / 0x000EA282, same texts as the MINI) reports "Start of Application::Init" to "Start/End of first Render".

**Repeatable start.** A ready edge from the graphics unit that reaches the function processor before its applications run is answered before they have queued their first messages (130D, 23xx), and then nothing
but 2401 ever goes out (seen as "0 draws"). The bridge therefore holds everything from the graphics unit back for the first 4 s and the flag script (when used) waits 14 s. The graphics unit sometimes fails to
start when a run follows the previous one at once; wait a few seconds.

## 5. Vehicle data

Values reach the graphics unit as link messages (the function processor decodes CAN):

| CAN | signal | link message |
|---|---|---|
| 03C | vehicle state (section 4.3) and wake-up | decides everything else |
| **1A1** | speed: 5 bytes, byte 1 low nibble = running counter (a frame whose counter stands still is ignored; **no checksum**), bytes 2..3 = speed in 1/64 km/h, low byte first, byte 4 = 01 | **191D** = speed times 10 as the cluster shows it (62.5 km/h fed gives 635; 100 gives 1010) |
| **0F3** (checked, A6; handler 0x011205B0) | rpm / 10 = byte 2 << 4 \| byte 1 >> 4, valid up to 0x4B0; byte 6 \| (byte 7 & 0x0F) << 8 is a second value (up to 4000) | **191E** = rpm (3000 gives 0x0BB8); **1B1A** the second value |
| 0F3 engine state | byte 3 bits 5..4 (stored at 0x01A0E0CF; 2 = running), byte 3 low nibble (0x01A0E0D0), byte 4 low nibble (0x01A0E0CD, forwarded as 1B19), byte 5 & 0x3F (0x01A0E0CE) | |

The other speed-like link messages (1907, 1908, 190E) stay 0xFFFF (invalid); 1907, 1908, 190E, 191C, 191D, 191F, 1923, 1925, 1926, 1208, 1209 and 120A were the candidates before the CAN path was found.
**Rev counter's dial**: with the all-FF configuration the right dial stays at "READY" although 191E arrives (a matter of configuration and drive state shown, not of the chain). With byte 3 = 0x20 in a frame of the
"plug-in hybrid style" layout, the dial shows the rpm for the first seconds (needle at 3, scale label "0"); later it switches to READY and rests there. Other byte-3 states (0x10, 0x21, 0x2A, 0x3F) put it to
READY at once.

Before the real CAN path, a script sent link messages directly; 191E (2 bytes) was found as engine speed and the firmware does not clear the needle's layer between positions, so a moving needle leaves a fan of
copies (a renderer matter, see the High document's section 6).

## 6. How the picture is made

Same renderer as the MINI digital cluster (host GPU back end; see [mini-digital.md](mini-digital.md), section 4). Specifics for this unit:

- The G30's displays are stored **upside down** against the MINI's: the renderer takes a flip option. The last picture of every display size is kept.
- 1280 x 480 instrument display: both dials with needles, scale ends 220 / 240 / 260 and 0 / 1, "km/h", "1/min x 1000", outside temperature, clock "--:--" (with blank data), a red seat-occupancy symbol, the
  fuel-range symbol, the firmware's own frame counter (about 13) and the 3D floor of the centre view. 13,000 draws and 336 display pictures in 20 s. The 3D floor is drawn over parts of the dials in early
  pictures; no draw asks for a depth test (depth configuration 0x700), so this is not a missing depth test. Older pictures also show a renderer fault (needles left trails, a grey sector, stale lamps), fixed
  by the "fast clear" rule described in [g30-high.md](g30-high.md), section 6.
- The 800 x 480 display (the HUD) stays black.
- Display wiring seen in the device log: IPU1 channels 23 and 28, writes to the MIPI and HDMI blocks.

## 7. Video unit and the welcome clips

The application holds a port of Freescale's VPU library and decoder test (`VideoDecoder\dec.c`, `vpu_lib.c`, `vpu_io.c`); register access goes through the kernel's `VpuIODevice`. The board has a model of the unit
at 0x02040000 (interrupt SPI 12) that follows what the library does: program download and start (busy flag 0x160, program counter 0x018), "get version" (command 15), sequence start (command 1: reads the IVF header in
the bitstream buffer, answers 1280 x 480 and 4 frame buffers), frame buffer registration (command 4: the addresses in the parameter buffer, in swapped pairs; the firmware's buffers are Y, Cr, Cb), picture run
(command 3) with the bitstream ring (read pointer 0x120, write pointer 0x124, end flag 0x114 bit 2), display flags (0x150) and the picture-run interrupt. VP8 is not decoded in QEMU: a tool decodes the clips once
with ffmpeg; the model finds each picture by the checksum of the frame's data. In the application: 0x00012024 sets the playlist (up to five 16-bit clip numbers, zero ends it), 0x00012092 switches the video
on or off (data item 0x11B), 0x00011F22 starts, 0x00011F5C is the step per picture, 0x00010F60 decodes one picture. The start comes from the HMI's welcome state machine (`Logic_Wlc`,
`evVideoCtrl_WelcomeStart`), which does not ask for a clip in this emulation yet; a debugger-driven start plays a whole clip through the model (121 pictures, end of stream, close) but **the clip is not yet in the
display picture**: with the forced start the HMI does not show its video widget (`PiPWelcome`), and no decoded buffer is handed to the display unit or used as a texture.

## 8. SOME/IP

The graphics unit's Ethernet works on the QEMU board as it is (the FEC controller). The service ids, methods and sequences are in [../SOMEIP.md](../SOMEIP.md). Facts for this unit:

- Addresses: 160.48.198.96 untagged and **160.48.199.96 on VLAN 73** (the newer images' strings say VLAN 65); MAC address 00:10:8D:22:33:44 (the firmware's own); it joins 239.192.255.251. The cluster
  listens for TCP on its VLAN address only; a connection to the untagged address gets no answer; QEMU's own user network cannot tag.
- With the graphics unit alone there is no SOME/IP traffic. **With the function processor running** (and the bus awake) it sends service discovery offers once a second (ttl 3) to 239.192.255.251 port 30490.
- Services offered: B006 RICServiceGuidance (instance 1, 1.4, 160.48.199.96:30502), B00E RICServiceList (1, 1.0, :30502), B00A ConsumptionHistory (1, 1.0, :30504), B011 KombiInterface_2 (1, 2.0, :30501), B009
  (1, 1.0, :30503; DisplaySink, confirmed later), 0101 EnhancedTestabilityService (instance 0060, 1.0, :30599).
- A stand-in head unit (160.48.199.99 on that VLAN) answers ARP, reads the offers and sends requests. Empty requests: B00A method 1 answered with payload 01; 0101 method 1 empty response; B006 method 4, B00E
  method 1 and B009 method 1 got error 09 (malformed: they want arguments); B011 method 1 got error 08 (wrong interface version: the request said 1, the service is 2).
- **Guidance** works: after ric_create and ric_initialize, the sender's messages are answered OK and drawn: road name, turn arrow, distance counting down, in the cluster's lower right. A route of a right turn into a
  street from 300 m is the test scenario. The HUD picture (second display) stays black.
- Not done: the list service (B00E), KombiInterface_2, events, TCP proper.

**Picture in picture, state.** No network video exists in this image (the 2018 Mid unit has no AVB, RTP or H.264 code); the video task is `Tsk_Video_CsiCapture`: the picture comes over a **video link from the head unit
into the i.MX6's camera interface**, SOME/IP only sets it up. The resource request that the cluster accepts, taken from an NBT-AAD pull request (car-tested on NBT Evo 007.039.008): `ric_checkResource` (0002), then
`ric_setResource` (0003) with model type 02 index 0 and the backing size 800 x 480, then `ric_initialize`. The whole sequence (102 requests) is answered 00 and the turn is drawn, but **no DisplaySink event 8001 arrives and
no window opens** in the emulation. The HMI names for the missing step: `HmiNavi_GS3_PiP_Show`, `HmiNaviHg_DisplaySink_RequestCluster` / `RequestHUD`, widgets `PiPNavi`, `PiPNaviHUD`, applet `HmiAppletRicDisplaySink`.
Open: the engine-running condition (the rev counter is at 0 in these runs; the map appeared only with the engine running in the car), a TCP endpoint in the subscription, a model of the camera interface to feed
pictures. The same sequence is solved on [g30-high.md](g30-high.md).

## 9. HUD

The second display (800 x 480) is rendered by the graphics unit (`hud_2d_mid`, `HudFbServer_800x480`), through a scene that needs the remote module on the function processor (section 4.4, most likely the HUD
projector) to be configured. Its picture is black in the lab runs: nothing drew into it. The HUD projector's blocks (section 4.4) are stand-ins. In the car the video link runs head unit to cluster to HUD (the cluster
passes the picture on); with the HUD's navigation view on, the cluster asks for sink selection 0 (277 x 160) and the same 800 x 480 backing carries the HUD picture (issue reports of the NBT-AAD project).

## 10. State today

**Set-up and run commands.** `setup g30-mid` (`hmiemu/families/g30_mid/recipe.py`) unpacks 3317, 331B, 3318, 3319, 331A (the 2018 PSdZ data has 005_012_xxx), builds
`3318_full.bin` and `q_image.bin` (the two patches, checked against the expected bytes for 3318 005_012_002), the storage (`nand_q.img`, `dir.bin`, the blank boot
loader table), the boot stub, the link catalogue and the remote module's stand-in memory: every output equals the lab's byte for byte. `run g30-mid` sleeps
until the first CAN frame (as g30-high, see [g30-high.md](g30-high.md) section 9), then starts both processors together. Ports: power, CAN, SOME/IP (the
same gateway; the offers for 30501..30504 and 30599 arrive). Seen in a run: `probe ignition on` (510 and 03C state 10) wakes the unit, the
first picture 7 s later; `probe speed 80` then `probe speed 30` moved needle and digital speed (81 and 31 km/h) in the same run; `probe rpm 3000` left the
rev counter at READY; the link stayed up for the whole 168 s; the check-control line reads "Instrument cluster."; the 800 x 480 picture stays black.


Works: graphics unit with storage, link and HMI; the function processor with timers, serial units, CAN, ARH0 and the remote-module handshake; CAN wakes the unit and speed and rpm reach the dials; SOME/IP offers and
guidance drawing; the VPU model plays the clips (not shown). Open:

- Real coding data for 2401 (all-FF is the default); real content of the remote module's blocks.
- The second display (HUD); the welcome clip in the picture; the PiP window; the engine-running condition.
- The list service (B00E) and KombiInterface_2; joining the SOME/IP network to a head-unit emulator instead of the stand-in.
- Other vehicle data groups (19xx, 1Axx, 1Bxx, 1Cxx, 12xx); the other messages of the receive list.
- The chip behind serial unit 0 (probably an APIX / Indigo2 style controller).
