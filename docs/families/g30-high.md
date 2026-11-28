# Family `g30-high`: G-series "IC High" cluster with head-up display

This is the furthest developed of the newer families. Both processors run the real firmware on two QEMU boards,
joined by their link. The 1920 x 720 instrument display and the 800 x 480 head-up display (HUD) picture are drawn by the firmware, the
HUD switches itself on, turn-by-turn guidance sent over SOME/IP is drawn in the HUD (and, with a developer switch, in the instrument display's own
guidance panel as well, section 7.6), and the head unit's picture-in-picture video appears in the instrument display or in the HUD. The remaining weaknesses are timing-dependent starts and several stand-in memory contents.

Terms: **KSS** and **GSS** are the unit descriptions' names for the function-processor and graphics-processor software. **INTEGRITY** is
the Green Hills operating system and **address spaces** (VAS) its protected application areas. **Candera** is the user-interface
framework of the HMI (the human-machine interface software). **Vivante** and **galcore** are the i.MX6's GPU and its kernel driver.
**APIX** is the automotive video link to the display; **DFE** the display-side module behind it (the firmware's own name). **PiP** is
picture-in-picture. **C_CAN**, **ARH0** and the **FCR4** microcontroller family are explained in [g30-mid.md](g30-mid.md). **PSdZ**: see
[../PSDZ.md](../PSDZ.md).

## 1. What the unit is

Logistic name `IC_HIGH-BO` ("IC High Evo mit / ohne HUD", Bosch), the 12.3" cluster of the G1x / G3x (2015 to 2019); series S15A lists six variants plus
`IC_HIGH-BO_M`. The 2019-on 12.3" variant `IC_HIGH-BO_G4_1` is a different family (see [other.md](other.md)).

| processor | what | units |
|---|---|---|
| function processor | Cortex-R5 microcontroller of the Cypress / Fujitsu FCR4 family, Thumb-2 code, flash at 0x01000000; drives the display module and the HUD itself | `swfl_00003313` |
| graphics processor | i.MX6 Dual/Quad, INTEGRITY 11.0.4, Vivante GPU, Candera HMI (version 4.11.10 on Candera 2.9.5) | `swfl_00003314` (application and kernel), `3315` (asset libraries in NOR), `3316` (the NAND content, "GSS_HMI_NAND") |
| boot loaders | | `161b`, `1975` (version 005_006_002) |

Versions available: 004_039_004 (the first one worked out), 004_040_011, and **005_010_007 (the latest)**. The latest boots exactly like the 2018 one; it adds
"SomeIPInitilisation". The patches described below are found by pattern, not by address, so they work on both.

## 2. Files and unpacking

PSdZ flash addresses in the unit descriptions are 0xD9820000..0xDDFFFFFF. **Physical NOR address = flash address - 0xD4000000** (the NOR chip starts at flash
address 0xDC000000 = physical 0x08000000; an earlier subtraction of 0xD0000000 was wrong). So 3314 and 3315 lie at physical 0x08320000 and 0x08340000 (flash
0xDC320000 and 0xDC340000; 3315 also at 0xDC500000), and of 3316 only the last 64 KB (flash 0xDC370000: its description table) is in NOR.

**3316 is not NOR content.** It is the "GSS_HMI_NAND" unit: five Candera asset libraries (15.0, 6.7, 6.3, 4.1 and 6.1 MB, at flash 0xD9820000, 0xDA680000,
0xDAD40000, 0xDB3A0000, 0xDB7C0000) that the flash loader stores as files in the NAND chip (the unit is stored as the firmware's file 0x40, section 3.4).

**The boot container** in 3314 at flash 0xDC580000: magic "NORboot", then 24-byte records {offset, load address, packed size, size, size in memory, flags}; each
section is one raw LZ4 block. It holds the kernel at 0x40800000 (INTEGRITY 11.0.4, "Freescale i.MX 6Dual/6Quad SABRE Automotive", board tag M12C_P13) and three
address spaces at 0x49480000, 0x49700000 and 0x497E0000 (16 MB, the application). Physical address = load address - 0x30000000, as on the Mid. A tool unpacks it.

**Two patches** (found by pattern): the cache level register check (as on the other clusters) and **the registration of the second "PNOR-Flash" memory region**.
The kernel's region table has PNOR-Flash 0xDC000000..0xDD47FFFF, "Asset" 0xDD480000..0xDDFFFFFF and PNOR-Flash again 0xDE000000..0xDFFFFFFF; registering the second
one's name fails with error 0x79, and then "System Resources", the GPU driver and TCP/IP all refuse to start. Why this does not happen in the car is open (most likely
the real flash set-up differs from the one-chip guess); whether the corrected flash base (above) removes the need for this patch was not re-tested.

## 3. Graphics unit on QEMU (board `minidig`)

The same board as for [mini-digital.md](mini-digital.md) and [g30-mid.md](g30-mid.md). Needed beyond the Mid's set-up:

### 3.1 Flash and clocks

- **A CFI flash chip** on the board (`base:size`, QEMU's AMD-command-set model, 128 MB, 128 KB sectors; the ids are an S29GL-class guess, the real part is not
  known): the kernel's flash driver asks the chip for its type and nothing starts without it.
- **Clock presets**: the kernel checks the clock tree the boot loader left: "Changing ccm->cscdr3 from 0x00014841 to 0x00010841 not allowed!" and the same for
  cbcmr (0x00222324). When that happens it never creates its display devices (IPUDev1 / IPUDev2) and every display driver fails ("Could not initialize device i.MX61
  Dual Port LVDS (60Hz) on IPU1"). The boot stub of the board can make such register writes; the two values are set.
- **Temperature sensor**: a few seconds after start the kernel measures the chip temperature (PMU TEMPSENSE0, 0x020C8180) and waits for the "finished" bit with no
  time limit, interrupts off; the whole unit stood still at 0x4081042E. That was the "link breaks after some seconds" and the unanswered system-mode request of earlier
  runs. The board now answers "finished" with a count for about 40 degrees C.
- **Hardware layout number**: the boot loader's data table at 0x00922000 in the on-chip RAM (first word), read through the kernel's `BoardIdDev`. The capture service
  (section 7.3) needs **2 or more**; with 0 it logs "Cannot init capture for the hardware layout". The board writes 2 there. 2 is the smallest accepted value; what a real
  board has is not known.

### 3.2 NAND

The kernel takes only a Spansion chip (maker 0x01, device 0xF1, 0xDA or 0xDC; the default id in the run set-up is `01 F1 00 1D`) and reads it by polling the controller
(status bit 2 must go off while a read has bytes waiting). The file system on it (ENBD) starts: "Init succesfully done", zero files until the image of section 3.4 is
written. When the NAND id is set, the board hands out the spare bytes as they are (for the MINI's chip it keeps hiding them).

### 3.3 What the HMI does at start

Console: the clock table, every boot module (RawNAND needs the NAND model), the GPU driver (GALcore 4.6.9), TCP/IP ("init VLAN with tag 0x49 for IP 0xa030c760" = VLAN 73,
160.48.199.96, as on the Mid), then the application's HAL: trace, asset preloading, GSS manager, datapool, IPC. It waits for the function processor on SPI interface 4:
"Sending IPC_COM_READY" and "KSS status not received, retry" repeat every 5 s until the link works. Then "KSS status received, IPC_COM_READY", display set-up for 1920 x 720 (cluster)
and 800 x 480 (HUD), "Opening Video Capture", "Coding received from KSS", "HMI initialization done", the start-up time table up to "VAS_HMI_APP_RENDER".

### 3.4 The NAND file system and the assets

The HMI's initialisation failed with "AssetLoader could not load file": its asset list has three parts: two memory libraries from the NOR copy and one read as a file from the NAND file
system (file index 4 of 5). Without it "Render with 124 FPS" loops on a render method that returns at once. An image tool writes unit 3316 into a NAND image as the firmware's file 0x40 and
writes the matching **file table**:

- file table: 0x2C20 bytes; magic 0x55555555 at 0 and 0xAAAAAAAA at 0x0C; first and last block at +4 and +8; file count at +0x11; checksum at +0x14; entries of 0x58 bytes from +0x20,
  block at +0 and size at +8; kept in **two blocks (37 and 38)** with a master copy near the end (block 1019); files are read in 128 KB pieces. The run lays the table into the NOR image at
  flash 0xDC4A0000 and 0xDC4C0000 (the flash device's sectors 37 and 38);
- checksums are the plain CRC-32; the two error-correcting codes in the spare bytes and in the table (a Hamming code per 256 bytes, an 8-byte BCH code per 512 bytes or per record) are
  computed by the firmware's own routines (0x001B1FB8 and 0x001B1F6E in the application) run in an emulator; the tool checks them against the table the firmware makes for an empty chip;
- the firmware then lists "Id:0x40, Size:39583744, CSize:0, BlckCnt:302 <64,366)" and loads the libraries.

## 4. Function processor on QEMU (board `minikss`)

3313 runs on the `minikss` board described in [g30-mid.md](g30-mid.md), section 4.1. Needed in the order the firmware asked for it:

- start-up: two more DMA channels reported "done", a clock ready bit, the boot loader's watchdog configuration (cold start only), a free-running counter (0xB0A10414) and the operating
  system tick on the first timer of the row (0xB0A10000, interrupt 178);
- the interrupt controller's **current level register** (+0xC90): this firmware leaves its tick handler into the scheduler by writing the level, never the "hold clear" register;
- serial transfers must take time, and the FIFOs hold 16 entries (levels are 5-bit fields, receive at bits 12..8, transmit at 20..16): the firmware fills the transmit FIFO to 16
  and drains the receive FIFO from the interrupt;
- **why it went to standby at once**: on a cold start (0xB0600384 without a reset cause) the lifecycle clears its only wake-up event; a warm start (as after a wake-up by CAN) keeps it.
  The wake-up line is external interrupt 9;
- its own trace: a UART at 0xB0728000 (interrupt 153) carries only a banner at the default levels; a **trace patch** puts a jump into the firmware's trace routine so every trace line
  lands in the board log without stopping the processor (a debugger stop shifts the link's timing and changes the outcome);
- **power manager**: supply voltage from the A/D converter (0xB0700000, interrupt 31; result = raw times 2.29 in 10 mV units, window 6.00 to 19.00 V, a second input must read below
  35.00 on its own scale), then a power-up sequence of eight steps that switches supplies on and waits for **port pin 3.20 = "graphics unit started"**. The supply and temperature monitor
  (0x0109D056, values at RAM 0xD764 / 0xD766, limits 7.0 / 7.5 V and 16.5 / 17.0 V) is switched off on the board (RAM 0x1CDEC and 0x1CDED = 1);
- **video chip "Indigo"** on serial unit 1 (the same register protocol as the Mid's display chip; 8-byte commands, also many in one transfer): chip id register 0x044000 reads
  0x86520910, status bits 0x047204 bit 24 and 0x044044 bit 0, a second chip on the same unit answers a 2-byte status request with 0. Then: "Init V8.0 done", the two APIX links
  "CONNECTED", "APIX_LINK_OK", monitoring active (the Mid model's values for 0x04A214, 0x04C214, 0x04A20C, 0x04A308 serve here too);
- CAN: the cluster sends 19D, 373, 416, 35C, 35E, 360, its network management 560 and 5E0.

## 5. The link between the two processors

The Mid's scheme: the function processor is the **SPI master** (serial unit 0), the graphics unit the slave (ECSPI5, channel 0). Lines: request = function processor port 3 pin 29
to graphics unit GPIO1.4; ready = graphics unit GPIO1.3 to function processor external interrupt 28 (and port pin 3.30); "started" = GPIO1.17 to port pin 3.20.

- A packet is **64 bytes in four 16-byte bursts** (each started by a ready edge), the last four bytes a checksum, then a one-byte acknowledge exchange (0xD0 good, 0xE1 bad).
- On the wire every 4-byte group is in reverse order; the graphics unit packs its bytes low byte first into the 32-bit words. Packet layout: 00, length, sequence number, then messages
  (flags, length, channel, id, data) and a **CRC-32** (the common one) over the first 60 bytes. **Channel 0x14 carries the signal records**: each `BA BE`, a 16-bit length that is four times
  the number of data bytes, a 16-bit id, the data, one more byte, 0xFF fill up to a multiple of four; big-endian. (An earlier note's "id 0x1640 = 260 bytes of coding" was a misreading:
  that record has 65 bytes.) Control messages: function processor to graphics unit 0x83 = mode request, 0x8B = cyclic data request; graphics unit to function processor 0x81 = status,
  0x84 = mode acknowledge, 0x8C = cyclic data response.
- **Speed of the link**. The function processor allows 10 ms for a packet; the emulated graphics unit needs about 3 ms a burst, so that constant is patched to 60 ms in the emulation.
  A timer-polled bridge made the link ten times too slow (a packet took 22 ms; the send queue filled and the system-mode request never went out): now each side wakes the other through
  a pair of named pipes, the request line goes over when the firmware writes the port, an exchange waits 200 microseconds after the ready edge, and nothing more is fed to the graphics
  unit until it has answered an exchange on its ready line. About 100 packets a second.
- **Start**: the function processor powers the graphics unit in the car; the graphics unit starts 4 s after the function processor. It retries its first message every 5 s, so "KSS status
  received" comes after one to six retries; give a run **80 s or more**. The request "LAM ReqSysM: 0 0 1" must be answered within the supervision time (four retries, then "MsgSup
  shutdown caused by: 3").
- Result: function processor trace "IPC Running", "LAM GSSStatus: IPC_COM_READY", mode requests acknowledged, "HMI Running", "IPC Fully Running".

## 6. How the picture is made

The HMI renders with Candera through the Vivante driver (OpenGL ES). The board's GPU model records the command stream and a renderer carries it out; the renderer is shared with
[mini-digital.md](mini-digital.md) and [g30-mid.md](g30-mid.md) (two back ends: software, and the host GPU through an off-screen OpenGL 4.1 context). Specifics:

- **Display set-up**: 1920 x 720 (cluster) and 800 x 480 (HUD). A 20 s G30 trace is 13,000 draws; the High's 90 s run gives about 10,000 draws and 190 display pictures. The runner can save every picture, not only the last of each size: the 800 x 480 ones are the HUD's.
- **Fast clear, the renderer fault.** The firmware clears a frame through the Vivante "fast clear": it clears the small tile status buffer (a resolve with the clear bits set, value
  0x55555555), and the colour buffer then counts as cleared to the value in register 0x1660. The renderer matched the cleared buffer against the tile status register 0x1658, but the
  i.MX6 driver names it by another address there (0x14135280 in the resolve, 0x24135280 in the register), so no clear was ever seen: needles left trails, the lamps of the start-up test and
  a main-menu screen stayed on top. **A clear of a buffer that is not a known render target is remembered and settled at the next draw, by the low 28 bits of the address.** The Mid had
  the same fault; its pictures are clean with the rule, the MINI's hardly change.
- **HUD pipeline**: per HUD frame the graphics unit clears a render target (0x14140000, 832 x 256 per pixel pipe), resolves it into an 800 x 480 texture and draws that as one quad onto the HUD
  frame buffer (0x13E11280). The HMI renders a target only when something in it changed (a list at 0x02C9B3A8, entries of 0x18 bytes, flag at +0x14; render routine 0x001C7C2C): 8 HUD
  frames at start, then none while the scene has nothing visible.
- **Textures from the capture buffer** (section 7.3): sampler addressing mode 3 (bits 20..21 of the sampler configuration) means a texture stored line by line; both renderers read such
  textures that way.
- The picture: speedometer to 260, rev counter with "READY", fuel and temperature gauges, clock, outside temperature, and the check-control line ("Range --- km. Please refuel." once the
  unit counts as coded; "Instrument cluster." before). With the speed message on CAN (1A1, as for the Mid) the needle and the digital speed follow.

## 7. Inputs

### 7.1 CAN

The function processor takes CAN as the Mid does (1A1 speed, 0F3 engine, 03C vehicle state, 510 network management); see [g30-mid.md](g30-mid.md), sections 4.2, 4.3 and 5, and
[../PORTS.md](../PORTS.md). Additional here: **CAN 380 carries the vehicle number as 7 characters** (see section 7.5). The cluster sends 19D, 373, 416, 35C, 35E, 360, 560, 5E0.

### 7.2 SOME/IP

The graphics unit answers the same SOME/IP services as the Mid (B006 and others, see [../SOMEIP.md](../SOMEIP.md)); 124 B006 calls are answered "ok" in the guidance scenario.
The cluster is 160.48.199.96 on VLAN 73 (tag 0x49) in this 2018 image.

**Guidance and the HUD.** A route sent over the guidance service (a right turn into a street from 300 m down, with the distance's number sent apart from its unit; sending "300 m" as
text with the unit byte beside it showed "300 m m") is drawn in the HUD: street name and distance (counting down), no manoeuvre arrow in the runs of the `bridge livi` stand-in (not with right, left, half left, half right, tight left, U-turn, roundabout, ramp, destination and straight as the manoeuvre, at 150 m), but
an arrow left of the distance in the runs of the app's guidance probe (a fixed right turn into one street at 1.4 km; why the two differ is not known). **Coding decides who draws navigation in the HUD**: the HMI's signal 0x1FD (set at
0x0042F180 from the coding block the graphics unit keeps at 0x010392E8: byte 0x20 bit 2, and the HUD type nibble in byte 0x48) enables the widgets NaviParentHUD, CR (street), DTM
(distance) and TDA (the HMI's NaviTargetDirectionArrow: one rotating arrow node, the direction to the target, not the manoeuvre pictogram; its own input signal, which the guidance sender does not feed). With the bit clear they get "Disable" and only `evNaviHgPIP_HUD_Enable` comes. The bit is **byte 0x31 bit 2 of the function processor's coding area 0** (image
0x0112A585), set with HUD navigation coded. With it set the cluster's own guidance panel on the right stays empty (guidance in the HUD only): the HMI's statechart allows the HUD's navigation and that panel only one at a
time, section 7.6; the rev counter's scale also differed from earlier pictures (not looked into). (An earlier reading, that the HMI then expects the PiP video in the HUD, was wrong; see section 7.3.)

How the HMI's events are wired (for finding the next widget): it registers (signal, event, value) triples with 0x001BEB7E in one long routine (0x00354xxx..0x00355xxx; event numbers are the
positions in the name list at 0x009B507B plus one); events are queued by 0x00356426 and taken out by 0x0035621E.

### 7.3 Picture-in-picture video

This is the path the car's navigation uses for its junction view, and the one the NBT-AAD project's pull request 232 ("Android Auto map PiP for G30 instrument clusters") uses on a real
G30; its car-verified protocol and what the firmware does here agree. What the cluster needs, in the order it happens:

1. **Guidance names a video resource** (service B006). Before the route: method 2 "check resource" and method 3 "set resource" for resource 0x02000000 (type 2: width, height, colour
   depth 0, packaging 1). Each detailed manoeuvre (method 0x000B, model type 7) carries it as its "high guidance" resource (bytes 35..38; 0xFFFFFFFF in a plain template). The HMI
   (`HmiAggrNaviState`, 0x00431E72 / 0x00431EBA) then has "HG available"; without it the guiding step never passes 2 ("no HG is available; fall back to GS 2"). The guiding step itself comes
   from the route position against the thresholds in model 0x22 (10000, 3000, 180, 70 m in the template gives guiding steps 0, 1, 2, 31, 32; 0x004317C6).
2. **Guiding step 3 switches the video input on.** HMI signal 0x121 "PiP_Control" = 1 makes the graphics unit's capture service (0x001B4DBC to 0x0010E7EA, task 0x0010EE34) start IDMAC channel 0 of
   IPU1 from the first camera port: 1152 x 480, 24 bit, one buffer; then PiP_Status (signal 0x11C) = 1 and the buffer's addresses go to the HMI (0x119 and 0x11B). The service needs
   **hardware layout 2 or more** (section 3.1).
3. **The display sink hand-over** (service B009 "DisplaySink", TCP port 30503). The head unit connects and subscribes to event group 1 naming its TCP port; the cluster sends notification 0x8001
   (scale as a double, width, height, selection) and waits for the request without answer 0x0001 with the same selection. Seen: 620 x 313 selection 1 (instrument display) at start, and 277 x 160
   selection 0 (HUD) when the cluster is coded for navigation in the HUD (area 0 byte 0x31 bit 2); in the car the iDrive setting "HUD navigation" moves it, says the pull request. Events over
   UDP are not sent. Until the completion comes the HMI keeps the old sink (its signal 0x354).
4. **The frames.** A line's 3456 bytes are 864 pixels of blue, green, red, alpha for the firmware: it uses the capture buffer as a texture of 864 x 480 stored line by line and blends it, so the
   head unit's picture can be transparent. Shown is the top left part of the sink's size. The first bytes of each frame are a header the capture service polls (0x001B4D2C) and hands to the HMI
   (0x0042AD06): a frame number (must change for a frame to be taken), the display plane (byte 4: 0 HUD, 1 instrument display; a frame for the other one is ignored: "DisplaySelection not as
   expected"), day / night, content type, a second "predicted" set, a CRC and a check sum that the HMI only prints (left 0; the firmware version here does not check them). From the same
   project (on the G30 Mid): the header row is 84 bytes: big-endian 16-bit picture counter, byte 4 the plane (1 cluster, 0 HUD), byte 7 = 1, bytes 18..19 = 0x0FA2 (map) or 0x0FA1 (HUD map), or byte
   16 = 0x0F for a manoeuvre picture; the map content (620 x 313) starts from row 1. The board model's video input lays a picture into the channel's buffer before each end of frame.

In the emulation a test card (a coloured grid) played into the video input shows in the right dial of the instrument display, and in the HUD when the HUD navigation bit is set.

### 7.4 MOST

None on this unit (the Candera HMI has no MOST stack; see [../PORTS.md](../PORTS.md)).

### 7.5 Coding state and the vehicle number

The HMI keeps its inputs in a table of 0x368 signals (pointers at 0x00885F5C, sizes at 0x00886CFC; read 0x001BEB3C, write 0x001BEB30, subscribe 0x001BEB72). Signal 1 is its coding data, 260
bytes; `HmiAggrFrameHUD` (0x00420638) passes byte 0x30 bit 2 on as "HUD installed" (signal 0x1AF) and does nothing while it is clear. That coding data comes from the function processor in signal record
**0x1E00** (one leading byte, then the 260 bytes).

The function processor builds record 0x1E00 from its own coding data: **0x58B bytes in 12 areas** (offsets 0, 0x80, 0x17C, 0x1FC, 0x23C, 0x2FC, 0x37C, 0x3AC, 0x3EC, 0x46C, 0x4EC, 0x4F3; table at
0x0112A528; pointers in RAM 0xF144..), kept in RAM at 0xB0639FF8. With blank storage it is the default block in the image, 0x0112A554. "HUD installed" is area 0, byte 0x59, bit 2 (0x0112A5AD:
0x02 becomes 0x06).

Setting that bit alone changes nothing, because of the **coding state** (RAM 0x3440; set through a small queue, routine 0x010327E4): the last 7 bytes of the coding data (+0x584) are a **stamp**.
Equal to the constant at 0x0112A514 (0xFF seven times) means never coded: **state 1** (0x01049630 to 0x010495EE). Otherwise state 4, and the stamp is compared with 7 bytes at RAM 0x1C8AC, the
vehicle number from **CAN message 380** (7 characters): equal gives **state 2, coded** (0x0104957C). State 3 is "coding being copied". The sequence seen is 5, 3, 5, 4, 5, 2.

The HUD manager on the function processor (trace module 13, cyclic routine 0x010843B8, state at RAM 0x1CCC4) switches the HUD on only when, among others, the coding state is not 1 (RAM 0xF140 bit 0 is
"state == 1"), the top four bits of area 1 byte 0x1F are not zero, and a request (RAM 0x1CCC8) is 1. The set-up writes the stamp (seven characters of our own; the same ones must come on CAN 380) and the HUD bits into the default coding block of the
function processor's image (`k_image.bin`); the unit's real storage is an EEPROM on serial unit 2 whose **format is not known yet**, so coding does not
come from a storage image. With the stamp
and HUD bits: "HUD switched on, AIC pins on", "HUD PowerMode -> 0x04", the HMI gets byte 0x30 = 0x06, the start-up lamp test is gone and the check-control line reads "Range --- km. Please refuel.".
Without them: never-coded unit.

### 7.6 The HMI's statechart: the navigation switch between the head-up display and the instrument display

**Which widget shows when** is the HMI's statechart logic, stored as tables in the graphics unit's RAM image: the same engine and table layout as the MINI digital's
(see [mini-digital-guidance.md](mini-digital-guidance.md), sections 6 and 12). `hmiemu/families/g30_high/statechart.py` finds the tables by their shape and decodes the
transitions (the same code finds them in the `rr-bo` image: 8,886 transitions, 2,458 states, 5,936 events there; 16,593, 3,835 and 10,236 here). The layout:

- **Event names**: NUL-terminated, first `SE_RESET` (the initial transitions), `SE_NOACTION`, then the external events (2,359 with the two); an event number is the position in
  this list. Numbers from the end of the list on are internal events that transitions raise (and that the HMI log does not name).
- **Event table**: right before the names; one 16-bit word per event number plus one; entry e is the number of the first transition of event e and entry e+1 ends it.
- **Transition index**: right before the event table; one 32-bit word per transition, the start of its record as a count of 16-bit words into the record area. The values are all
  different and the records lie in another order than the index, without gaps; the area ends where the index starts.
- **Record**: three header words {required states | forbidden states << 8, guards | targets << 8, actions | raised events << 8}, then the lists in the order required, forbidden,
  guards, targets, raised events, actions. A transition fires on its event when every required state is active and no forbidden one; it enters its targets.
- **State names**: NUL-terminated strings "chart.region.state" in the order of the state numbers (the list starts with the three states of the charge-wait chart; starting it at the
  fourth name shifts every state number by three, which makes the initial transitions look right and everything else wrong). Event number 0's records are the initial
  configuration.
- **Which signal raises which event**: the registration routine of section 7.2 (the calls of 0x001BEB7E in 0x00354xxx..0x00356xxx: signal, event, a pointer to the value that
  means "this event"; the table at 0x00887DC4 holds the values 1, 0, ... as bytes). The signals are read and written with 0x001BEB3C and 0x001BEB30 (signal number in r1).

**The same KombiSelection and HUD selection logic as on the MINI digital, plus a switch that makes them exclusive.** The cluster side: region `Navi` of the chart `TS_KombiSelection`
(`KS_Navi_Disable` / `KS_Navi_Enable`, events `evKS_NaviDisable` / `evKS_NaviEnable`) follows signal 0x214; signal 0x214 is **bit 1 of signal 5**, the 16-bit "Kombi selection"
word that comes from the function processor (it read 0x1667 in the lab run). The HUD side: the chart `TS_HudControl` has a region `HudSelection` with the states `Navi.Off` and `Navi.On`
(events `evHc_HS_NaviOff` / `evHc_HS_NaviOn`) that follows **signal 0x1BF** (1 = navigation is selected for the HUD; the car's iDrive setting "HUD navigation"), and a region `Selection`
(`evHc_HudSelectionOff` / `evHc_HudSelectionOn`) that follows signal 0x1BD. The availability of the HUD's navigation widgets (`WS_NaviParentHUD`, and with it `WS_NaviCR_HUD` for the street,
`WS_NaviDTM_HUD` for the distance, `WS_NaviTDA_HUD`) is signal 0x1FD. The function at 0x0042F180 computes signals from the coding data (signal 1) and the Kombi selection (signal 5)
whenever one of them changes: **0x1FD = coding byte 0x20 bit 2 and (HUD type nibble in byte 0x48 not 0)**, 0x214 = signal 5 bit 1, 0x20E = coding byte 0x13 and 7 equal to 1 (from it 0x30A, the
cluster navigation's availability), 0x21E = byte 0x25 bit 7 (warnings' availability), 0x215 = byte 0x25 bit 6 (lane guidance's availability).

**`TS_Navi_Switch` (states `KI` = instrument display, `HUD`)** is the switch. It starts in KI and moves to HUD when any of its four triggering events comes while all of these hold:
the HUD navigation is available (0x1FD = 1), `HudSelection` is `Navi.On` (0x1BF = 1) and the HUD's scene manager is in its normal design or its welcome screen. The triggers are the events of
0x1FD turning on, of 0x1BF turning to 1 and of the HUD scene entering its normal design or welcome screen, so no order of the inputs avoids it. It moves back to KI when 0x1FD turns off, when 0x1BF
turns to 0, and when the HUD scene goes black. What the move does: it raises an internal event that **(a) turns the cluster's own guidance logic (`Logic_Navi`: street name, distance and arrow
in the right dial, and the head unit's picture-in-picture beside it) off**, (b) is one of the triggers of the HUD's navigation logic (`Logic_NaviParentHUD`; the events of 0x1FD, 0x219 and
0x1BF are its others) and (c) turns on the navigation frame of the HUD (`NaviBracketOn`, which the HUD's guiding-level animations and its picture-in-picture request need). The cluster's logic comes on only with the switch at KI, its availability 0x30A, its
"on" signal 0x219, `KS_Navi_Enable` (0x214) and the vehicle state driving; the HUD's parent comes on only with 0x1FD, 0x219, `Navi.On` and the same vehicle state; `Navi.Off` turns it
off again. **So the HMI draws the guidance in the HUD or in the cluster's own panel, never in both**, whatever the coding, the Kombi selection and the head unit send: this is why the guidance
was in the HUD only while the coding had HUD navigation. (The other cluster navigation widgets, the distance bar and bargraph, the target arrow, the lane guidance and the warnings, have
availability and "on" signals of their own and do not depend on the switch.)

Read in a run with the coding as the set-up writes it and guidance shown (developer tool `hmiemu/dev/g30high_signals.py --get`; stops the unit, use it late): signal 5 = 0x1667, 0x1BF = 1,
0x1BD = 1, 0x1FD = 1, 0x214 = 1, 0x30A = 1, 0x219 = 1, 0x304 (HUD enabled) = 1, 0x211 (guiding step) = 0x0C, 0xE0 (HUD status) = 3, the vehicle state 0x60 = 10, 0x206 and 0x20C (distance
bargraph and distance on) = 1. Every condition of the cluster's panel holds except the switch. A write watchpoint on signal 5, 0x1BD, 0x1BF and 0x214 (`g30high_signals.py --watch`, `--all`) saw no write, not even one that left the value as it was, from 50 s to 170 s into a run: they are
written once while the units start and stay as the function processor gave them. Which record of the link carries them, and which CAN message of the head unit's iDrive setting makes the function
processor change 0x1BF, is not known (a watchpoint set before the HMI is up ended the board's process).

**Both at once (developer switch `HMIEMU_DEV_NAVI_BOTH=1`, never used by the app).** No input does it, so the statechart's tables are changed in a copy of the RAM image for the run
(`statechart.navi_both_patches`, used by `recipe.dev_gpatch`; the set-up's image is not touched): the four transitions that move the switch to HUD require the state HUD, which never holds, and the three
records that ask for HUD (the frame and its animation requests) accept KI. Seven 16-bit words; the code finds them by the tables' shape. The switch then stays at KI, the cluster's panel and the
HUD's navigation come on together. `HMIEMU_DEV_GPATCH="<hex HMI virtual address>:<hex bytes> ..."` writes any bytes into the copy (the HMI's virtual address is the offset in the image minus 0x8FF0000).
Seen with the app, ignition first, revs 1500, speed 79 changed once to 80 after the guidance had settled (end of section 8.3), guidance right into "Sample street" at 1.4 km: the cluster shows the panel
(street name, distance, arrow) in the right dial's lower part and the HUD the street, the arrow and the distance. Not tried with the head unit's picture-in-picture video; with both on, the
HMI would ask for both display planes. **`rr-bo`**: the image has the same table layout, but its HMI has no guidance panel of the instrument display at all (no `Logic_Navi` and no `KS_Navi...`: only the
HUD's navigation widgets), so there is nothing to switch on; `HMIEMU_DEV_NAVI_BOTH` is refused there with a message and the run goes on unchanged (the run with the switch set drew the guidance in the HUD only).

## 8. The head-up display

The HUD content (`hud_2d_high`; widgets CurrentSpeedHUD, SliHUD, Navi...) is drawn by the graphics unit as an 800 x 480 picture and sent to the projector through the display link. The graphics unit only shows
HUD content when the function processor's HUD driver reports "display on".

### 8.1 What the HMI does with the HUD status

HUD status signal 0xE0: 0 off, 1 start-up, 2 ready to display, 3 display on, 4 ready to switch off, 5 and 6 communication failure; 0xE1 is its fading (0 unknown, 1 in, 2 out, 0xFF none). Table at 0x00887DDF:
value to event `evHC_Status_*` / `evHC_StatusFading_*` (event number = position in the name list at 0x009B507B plus one). With "display on" the state machine `TS_HudControl` lets the HUD widgets show
(`HmiCSpdHUD_ReqShow`, bracket, check control); with "start-up" it only asks for the backlight (`HmiHudControl_ReqHudBacklightFadeIn`, signal 0xDF) and waits. 0xE0 and 0xE1 arrive over the link from the
function processor (interface 0x46, items 0 and 1); there the status is RAM 0x4D87, written only by its HUD driver (setter 0x010299BE). The HMI's own log is function 0x0013E4A6 (level in r1, typed
arguments); it logs every signal it sets ("SetSignal ID:"), 37,000 lines in 90 s.

### 8.2 The function processor's HUD driver

Unit 3313, 0x0109C000..0x010A8000; top level 0x010A3CE8 with state at RAM 0xDE0C, cyclic routine 0x010A42F8 with state 0xDE2C, flag word 0xDC70, fault word 0xDC74, fault summary 0xE174. It only runs for
HUD type 4 (the top four bits of coding area 1 byte 0x1F, as coded by default). The projector is reached through the ARH0 remote handler (see [g30-mid.md](g30-mid.md), section 4.4). Steps, each of them the
stop before:

1. **The alive word at remote 0x050000** (bytes AA AA 00 AA at start): the low byte AA means "just started", the firmware clears it as acknowledge and takes the cleared byte as "running" (flag
   0x800). Holding the register made the driver restart for ever; it must not be held.
2. **Four data blocks read from the projector** (addresses in RAM 0xDB58): 0x0A2000 (0x10C bytes), 0x0A2400 (0x40), 0x0A2600 (0x60), 0x0A2200 (0xC8). The first word of each is a **CRC-32 over
   the rest** (table at 0x01146208, start value 0xAA55AA55, high bit first, no final inversion; routine 0x0109F264); a wrong one is fault 0x1000. Checked content: block 1 byte 8 = 4; block 2, after
   the firmware has reordered some fields, byte 0x11 = 0x47 ("G"), else fault 0x40. Block 1 byte 0x0D is a format number (from 5 on, the other blocks' addresses come from block 1). Words 0x2E..0x39
   of block 1 are brightness limits: 0xFFFF means "take the default" (100, 2525, 500), zero means no light. **The real content is not known**; a stand-in memory is zero except for these.
3. **The projector's version**: block 1's word at 0x14 is the projector's version (last three decimal digits). The first stand-in had 0, and below 10 the firmware does not read the projector's small
   records at all but fills them from a table of its own (0x010A2646, "old projector"); in that mode the reader never frees its locks (table at RAM 0xDB78..), so the next request was refused or
   not depending on when another routine cleared all locks: the HUD stayed dark in one run of four. The stand-in now says version 40 and has the records at 0x0A2800 (kinds 0..3, lengths
   0x40 / 0x20 / 0xD0 / 0xB0 per picture height level, a length in the first two bytes, a CRC in the last four counted bytes; content as the firmware's own table).
4. **The display module's parameter blocks** (0x17F4000, 0x658 bytes, and 0x17F6000): same scheme as on the Mid; the firmware computes the same checksum for the same stand-in (0x36AE0B4B and
   0x1BBF80AB), after which the module's driver (state at 0x01A02980) leaves its fault state.
5. **The backlight's feedback**: on a mode request (0x010A055E, mode 9) a sequencer (0x010A0928, state at RAM 0xDBDC, transitions in the table at 0x011469C4) reads the projector's status register 0x015000
   and wants bit 5 set (light on) and then clear (light off) before it reports the mode as taken (flags 0x20080). The board model makes that bit read set four times, then clear four times, and so on:
   a stand-in, not the projector's behaviour.
6. **The mirror's stepper**: the "ramp" machine (0x010A107A, state at RAM 0xDBF7) moves a stepper: target position at RAM 0xDBEC, current one at 0xDBF0, a coil pattern of 20 bytes per step
   written to the remote address 0x0121C0 (tables at 0x01146A34, 0x01146AD4, 0x01146B74; call 0x011103F0 = write through channel 0x25), then two bytes to 0x012000. The first of these writes never
   came back: it is a run of words with control bit 29 of the remote handler's buffer set, and the board model only knew such runs with bit 30 (the display's tables). The buffer stayed "in use",
   every later step was refused with error 2 (RAM 0xDC14) and the position stayed 0. Both bits are handled alike now; the stepper reaches its park position (100) and the mode sequencer sets
   its flags 0x20080.
7. **The picture height**: on entering "start-up" (0x010A4E16) the driver turns the height level 1..21 (RAM 0x1CECA) into a mirror position (0x010A0794): centre minus word [0x34] to centre to centre
   plus word [0x32], with the two words from the projector's block 1 and the centre from the 32-bit word at 4 of block 3. The position has to lie in 0x41D..0x7D0 (or in the limits of block 4, words
   0x12 and 0x14, if set). A stand-in with 0xFFFF in the two words gave 0xFFFF, the request was refused, and the driver called "start-up" again every cycle. The stand-in now gives centre 1500 and
   400 each way (stored high byte first); the mirror moves to 1500.

With these, the status goes 1, 2, 3 ("display on"), the HMI gets `evHC_Status_DisplayOn` and draws the HUD content **with nothing forced**. Remote channels 0x23..0x26 (stepper, light) belong to the
second link (device 1 of the table at 0x01154FCC), buffer 11. Earlier runs forced the HMI to take the HUD's "start-up" status for "display on"; that is no longer used.

**The display module (DFE) behind the APIX link.** It is reached through the same remote handler. Status word at remote 0x050000 must read AA..AA (alive bytes; the firmware clears the low one as
acknowledge). The firmware then goes on to 0x034204, 0x0001A4 (polled constantly, bit 15 = ready), 0x015008, 0x0A2404 / 0x0A20F4 / 0x0A20C0, a block at 0x17F9000 and a heartbeat write to 0x047030.
It reads a 256-entry colour table from the display's memory (0x17F9000; a blank one is replaced by a ramp), packs it and writes it to the display's two table registers (0x30C000 and 0x30C400) as
runs of words (control bit 30: every value written goes out at once); only then does it issue the "display on" request (requested state 4). The display's status word at 0x300000 must have 0xAA in
its top byte (the firmware answers 0x11). The display state machine (state 0x01A02980, status 0x01A029A8) has every input for "on" except the **requested state** (0x01A02984.., read by 0x0109289A);
the graphics unit prints "Notify KSS to turn the display on..." while its link is still in the retry phase, so that request is probably lost in the first retries. The picture in the lab does not depend
on the module's fault state: it is taken from the GPU.

### 8.3 Timing dependence

- Any stop of the function processor by a debugger in the first ~50 s changes the outcome (the link and the driver's block reads are timing dependent): init then stops at another step each time.
  Sample once at the end, or set breakpoints only late.
- The HUD stays dark in some runs (the run script repeats those): with the HMI log hook on, nearly always; the HMI's backlight fade-in request (signal 0xDF) then does not reach the driver (the request
  word at RAM 0xDDA8 stays 4) and the status stops at "ready". Guidance runs with the network on were dark twice in seven.
- About a minute after the guidance appears the HMI stops producing pictures, so the HUD's text can be caught half faded. A change of the speed on CAN lets it go on and finishes the fade; take
  the pictures after one change (not looked into). A second change a few seconds after the first was not drawn in two runs (the pictures stayed at the first change's value).

### 8.4 The HMI's events and the power-on welcome

**Looking into the HMI.** `HMIEMU_DEV_GDB=<port> hmiemu run g30-high` opens QEMU's debugger port on the graphics unit (the unit keeps running until a client stops it); `HMIEMU_DEV_KGDB=<port>` does the same for the function processor.
`hmiemu/dev/g30high_events.py` attaches and lists every event the HMI posts. Facts it rests on: the HMI's virtual address = offset in `full.bin` minus 0x8FF0000; the events are
16-bit numbers in a ring of 1000 at 0x02FE2290 (state at 0x02FE2A60), posted by 0x00356426 (r0 = number, lr = the caller) and taken by the pump at 0x00356248 (the Thumb function
0x0035621E; the first post of a quiet queue wakes it through a semaphore, so **writing into the ring by hand stalls the HMI**: the tool injects by calling the post function from
the stopped unit). Number = position in the name list at virtual 0x009B507B counted from `SE_RESET` = 0, `SE_NOACTION` = 1, `evBel_DataInvalid` = 2 (checked: the HMI logs
"Event: <name>" through its log function 0x0013E4A6; the id/name pairs agree). The signal-to-event table walk is at 0x001BEE80 (caller 0x001BEEB8 in the traces).
`hmiemu/dev/g30high_signals.py` (same debugger port) prints the values of HMI signals (`--get`) or stops at every write to them (`--watch`, with the writer's pc and caller), section 7.6;
`HMIEMU_DEV_GPATCH` and `HMIEMU_DEV_NAVI_BOTH` (section 7.6) change a copy of the RAM image for a run.

**CAN 03C becomes `evPWF_*`**: vehicle state 1 = `ParkenBN_NinO`, 2 = `ParkenBN_inO`, 3 = `Stand`, 5 = `Wohnen`, 7 = `Pruefen`, 8 = `FahrB_Start`, 10 = `Fahren` (4 and 6 gave no event).
The cluster shows the state: 1..4 black with the odometer, 5..6 "Set time and date", 7..8 the car picture and the lamp check (rev counter "OFF"), 10 the dials.

**What the welcome does in the emulation**: at the HMI's start (8.2 s after the run's start, 4 s after the graphics unit) a batch of initial events goes out (`evWelcomeHUD_Enable`,
`evWlc_Enable`, `evGoodbye_Disable/Off`, `evWlc_VideoEnd`, `evWlc_DebugMode_Off`), 0.2 s later `evWlc_TextureInstFadeIn` and `evWlc_StartWelcomeAnimation_Init`; the gauges then
sweep and fade in (the needle sweep seen in the first second of the picture is the welcome animation `Animation_Welcome` / the `evPwf_Animation_*_W_F` events). At `evPWF_Pruefen` the
HUD's welcome timers run (`evWelcomeHUD_LogoDelayElapsed` ... `AnimationCbk`, about 3.5 s) but **no logo or animation shows in the HUD picture** (only the speed bracket fades in; not
looked into). `evWlc_On` is never posted, and injected `evWlc_Off`/`evWlc_On`/`evVideoCtrl_WelcomeStart` change nothing.

**The welcome video does not start.** `TS_VideoControl` (states Ctrl.Init, VideoStart_Waiting, VideoStart_Received; Playlist Welcome, WelcomePHEV, GoodbyeNight, GoodbyeDay,
GoodbyePHEV) only writes the playlist (console: "Video_Playlist: 1", "[VPU] Playlist pos: 0 with value 1"); the local signal `If_LclSig_LocalSignals_Video_Control` is never
written, so the VPU, the clip and the `PiPWelcome` texture (the video plane of the scene `ki_3d_PiPWelcome`) are never reached. What starts it is not known. **The clip data is not
in the units we have either**: the "DKIF"/"VP80" strings in 3314 are the VPU test code's literals, unit 3316 is five Candera asset libraries with no video container, and 3313..3316
are the only units (PSdZ 4.59.40 has only the empty `.bsw` markers for 3317..3319). The G30 Mid keeps its five VP8 clips in an extra unit (331A, NAND area 3).

## 9. Set-up, run and state today

**Set-up** (`python -m hmiemu setup g30-high --psdz <folder>`, `hmiemu/families/g30_high/recipe.py`) writes into `<work>/g30-high`: the units 3313..3316
(newest version in the folder), the graphics unit's RAM image with the two patches (`full.bin`), the NAND image and file table (`nand.img`, `flt.bin`;
needs a Python with unicorn: the private environment that `install` makes, or `HMIEMU_PYTHON`), the NOR image (`nor.bin`), the boot stub and tags, the function processor's image `k_image.bin` and the two
stand-in remote memories. Checked: for 005_010_007 every output is byte for byte what the lab's scripts made (`k_image.bin` differs only in the stamp
characters and the HUD navigation bit, see below). The coding places (area table, default block, the link's packet time-out `movw r0, #10000` followed by
`movs r1, #8`) and the projector stand-in's two firmware values (the old-projector routine, the kind-0 record table) are found by their shape, so the
function processor's steps also work on 004_039_004. **The NAND step needs 005_010_007**: `g30high_nand.py` calls the application's checksum routines at
the addresses of that version; with 004_039_004 (the version in the 2018 PSdZ data) set-up stops there with that reason.

**Coding stand-in, kept in the set-up's image** (the EEPROM format on serial unit 2 is not known): the stamp `HMIEMU7` (our own seven characters) in the
default block's last 7 bytes, "HUD installed" (area 0 byte 0x59 bit 2) and "navigation in the HUD" (area 0 byte 0x31 bit 2). A sender makes the unit
"coded" by sending the same seven characters in CAN 380 (the `ignition on` signal of `controls.json` does). It is not a control.

**Run** (`python -m hmiemu run g30-high`): with the supply on the unit **sleeps until the bus wakes it**. The emulated function processor, started without
CAN traffic, goes to its standby and is not woken by later CAN frames (the board does not model the wake-up from standby), so the run starts both emulators
at the first CAN frame received, as after a wake-up by CAN (warm start; the frames that came meanwhile are passed on). Then the function processor, 4 s
later the graphics unit; the GPU stream goes through a named pipe to `spool.py` and `liverender.py` (host OpenGL), pictures to `<work>/g30-high/out/
cluster.png` and `hud.png`. Ports: power, CAN (the function processor's CAN controller), SOME/IP (a gateway station 160.48.199.99 on VLAN 73, UDP only;
the cluster's discovery offers for 30501..30504 and 30599 arrive through it), video (the board's live video input, `MINIDIG_CAPLIVE`).

Seen in runs of the run command: no CAN = no picture and no CAN sent; `probe ignition on` (510, 03C state 10, 380) wakes the unit: it sends
its CAN messages within a second, the first picture comes about 14 s after the wake-up, the cluster offers its SOME/IP services 25 s after; the
instrument display shows the dials with "Range --- km. Please refuel." (coded). `probe speed 100` and `probe speed 60` gave needle and digital speed
100 / 101 km/h and 60 / 61 km/h. The HMI draws only when something changes: 30 to 40 instrument-display pictures in the first two minutes, about one a
second while values move, none while nothing changes (those counts were made with the old limit of four saved pictures a second; now a needle that moves shows 19 to 22 pictures a second, the emulated graphics unit finishing 15 to 33 frames a second at 100 % of its core: docs/ARCHITECTURE.md, section 9). With the boards' logs off (developer switch `HMIEMU_DEV_BOARDLOG=0`) the first picture
came 10 s after the wake-up and the HUD showed "51 km/h" with `probe speed 50`. Through the SOME/IP port a local program received the cluster's offers
(B006, B009, B00A, B00E, B011, 0101) with rewritten endpoints, B00A method 1 was answered (payload 01) and `ric_create` on B006 was answered with handle 0xC8.

Works: both processors boot and talk; coded unit; instrument display with live speed from the CAN port; HUD status reaches "display on" by itself in
some runs; guidance (SOME/IP) and PiP video were drawn in the lab with the stand-in head unit (not yet through the run's ports).

Open:

- **Solved: "the link between the processors does not last"** (the picture froze after 20 to 150 s). It was not the link: the function processor's
  firmware reset itself. Its watchdog manager (task-rate supervision, 0x010EED1C / 0x010EF1EC, report 0x01053CC8 with error entry 0x103D) asked for
  a reset with reason 6 (0x0111B652; routine 0x0105558C writes 0xA5 into bits 23..16 of the reset control 0xB0600380 with interrupts off and waits);
  in other runs the kernel took a data abort in a task switch first and ended in the same routine. The board does not carry the reset out, so the
  unit stood still: no link packets, no CAN. Cause: the board's time came from the host's clock, and the emulated processor was held up now and then;
  the 1 ms system tick (timer 0xB0A10000, reload 30000, interrupt 178) then came every 1.2 to 1.6 ms on average while the free-running counter
  (0xB0A10414) ran true. Now the function processor runs with QEMU's instruction counter (`-icount shift=2,sleep=on`: 4 ns an instruction), so its
  time stands still when it does. Checked: four runs of 3 to 5 minutes without a reset, the graphics unit's "gh_SPI_Wait" lines down from about 500
  to 10..20 a run. Making up late ticks in bursts instead made it worse (reset within 10 s). Left: in one of two 5-minute runs the firmware wrote the
  same reset request once during start-up and went on running (the board logs "the firmware asks for a reset"); not looked into. The function
  processor's trace also repeats "DFE power not turned on -> ready to sleep" (the display module's "on" request is probably the one lost in the
  link's first retries, section 8.2).
- The HUD showed its content (speed from the CAN port) in one of the five run-command runs (the one with the boards' logs off,
  `HMIEMU_DEV_BOARDLOG=0`); dark in the others, see 8.3.
- Waking from standby by CAN (the board), so that a sleeping unit is woken by the bus rather than started at the first frame; going to sleep when the bus
  goes quiet (`ignition off` is not observed).
- `rpm` (0F3) was not seen to change the rev counter (it shows READY).
- Guidance and picture through the SOME/IP and video ports: `bridge livi --guidance --video` (INTERFACE.md) opens the session (`ric_create`, `ric_initialize`) on the
  announced local port of B006, drives the external guidance writer (the build with the picture-in-picture route) through a local TCP gate, does the head unit's
  display-sink hand-over (the gateway now carries TCP to the cluster's 30503) and sends its own manoeuvre picture to the video port. Seen on the emulated cluster
  with a stand-in of LIVI (docs/CONTROLS.md, section 3): the session opens within about 40 seconds of the run's start; the cluster subscribes and asks for a head-up
  display picture (selection 0, 277 x 160); street name, distance counting down and speed are drawn natively; **the manoeuvre arrow is the bridge's own picture**
  (the HMI's native widgets draw none: no arrow with ten manoeuvre types without the picture; with it the picture appears at the right of the street name).
  With `--video-source aa-cluster` the picture is **Android Auto's own cluster map** (Google Maps with the route banner, from a real phone through LIVI's video tap):
  seen in the head-up display at 277 x 160, a little rough but readable. The HUD's **own text ghosts when it changes** (the street name above the picture
  showed several states over each other when the phone's road text alternated between "toward X" and "X"), so this is the HUD's, not the picture's.
  A picture whose text changes **ghosts**: older states stay under newer ones (the head-up display's picture is not cleared between frames in the emulation, or
  the cluster's blend keeps it; not looked into), so the head-up display's picture is the pictogram alone. **Seen in the instrument display instead of the HUD:** with the HUD navigation bit of the coding cleared (developer switch `HMIEMU_DEV_KPATCH=112a585:02` for one run; the set-up codes it set) the
  cluster asks for selection 1 (620 x 313) and draws the picture in place of the right dial: the phone's cluster map with its route banner, next to the cluster's own street
  name and distance, a good picture (the HUD then gets nothing: section 7.6). The phone sends a key frame rarely, so the decoder keeps the last configuration and the frames since the last key frame and
  starts a restarted ffmpeg with them. Not seen: whether the guiding step passes 2 (the HUD showed no step-3 change), and the real head unit's high-guidance bitmap. The yellow fuel-pump symbol is the check control "Please refuel" (fuel signals not fed), present before any guidance. A red
  telltale (people symbol) left of the speedometer appeared in the runs with video; not looked into. The route-guidance messages' layouts after `ric_initialize`
  are still not described in our documents (the writer owns them), so `probe guidance` answers "not available".
- The projector's and the display module's real block contents (stand-ins), the light feedback pattern (stand-in), the EEPROM format on serial unit 2
  (coding is a stand-in in the image), the CFI chip's real identity; the NAND builder for versions other than 005_010_007.
- The path by which the iDrive setting "HUD navigation" reaches the cluster in the car (here the coding bit gives the HUD's navigation its availability and the function processor's HUD
  selection, signal 0x1BF, stays 1): which link record carries signal 5, 0x1BD and 0x1BF, and what changes them (section 7.6).
- Guidance in the HUD and in the cluster's own panel at once works only with the developer switch `HMIEMU_DEV_NAVI_BOTH=1`: the HMI's statechart keeps the two apart (section 7.6). Whether a real
  G30 with HUD navigation shows the panel as well is not known; this software does not. With both on, the head unit's picture-in-picture (two display planes) was not looked into; `rr-bo` was not run with the switch.
- The rev counter's scale differed once (a run with the HUD's navigation on).
