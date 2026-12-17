# What the ports carry, per family

[INTERFACE.md](INTERFACE.md) defines the ports (power, CAN, MOST, SOME/IP, video) and the byte layouts of their datagrams. This document says what each family
does with them: which CAN identifiers matter and what is in them, which MOST messages the HUD terminal takes, which SOME/IP services answer, and what the video port
must carry. The family documents give the firmware-side detail. "lab" means the way the firmware was fed while it was being
analysed (some inputs were then held by hand and are marked so).

Terms: **CAN identifier** is written in hexadecimal without prefix (for example 1A1); frames use the standard 11-bit form. **Alive counter**: a 4-bit counter in a
message that must change from frame to frame, otherwise the firmware ignores or drops the frame. **CRC-8 with a data identifier**: the first byte of the message is a
checksum, polynomial 0x1D, no final inversion, started with the message's data identifier (two bytes, low byte first) and run over the remaining bytes; the identifiers
are in the tables. The lab's frame feeder (`hmiemu/ports/can_feed.py`) implements it; the exact start value of the register was not written down apart from that tool, so senders should reuse it. **Terminal** is BMW's name for the supply and ignition states (terminal 30 permanent
supply, terminal 15 ignition).

## 1. Ports per family

| family | power | can | most | someip | video |
|---|---|---|---|---|---|
| `mini-f5x-basic` | lab run only (`run_fr.sh`); no `run` | CAN controller modelled in the FR runner (C_CAN layout); not reached by the firmware yet | no | no | no |
| `bmw-nsi-basic` | lab run only (`run_fr.sh`); no `run` | CAN controller modelled in the FR runner (C_CAN layout, vector 48); the firmware sets 30 objects up and reads frames once the wake line is set and sends frames | no | no | no |
| `mini-f5x-hud` | yes | yes (one bus, K-CAN, to the FR side) | HUD terminal (FBlock 0x82), live; calls are carried out, the terminal's answers (MOST High) do not come back | no | no |
| `bmw-f3x-6wa` | yes | yes (to the FR side) | MOST over MediaLB (family document sections 10 and 11) | no | no |
| `bmw-6wb` (both unit sets) | yes | yes (both processors read the same bus) | HUD terminal, two name sets, live through the stand-in interface chip | no | no |
| `mini-digital` | yes | planned: only when the function processor's own firmware runs against the graphics unit | HUD terminal (FBlock 0x82, instance 0) and the network (master, registry), live through the stand-in interface chip (the board carries the MediaLB); the terminal takes the calls and answers with errors / processing acknowledgements (bitmap calls with format byte 0x83 get their result), no picture reacts: the HMI has no consumer for them, its HUD navigation is a picture from the head unit ([mini-digital.md](families/mini-digital.md) sections 7.2 and 8) | no | not modelled (video unit) |
| `bmw-jci-basic` | lab run only (`run_fr.sh`); no `run` | CAN controller modelled in the FR runner (C_CAN at 0xC000, vector 48): 30 receive objects, one transmit object, frames go in and out | no | no | no |
| `g30-mid` | yes | yes | no | yes (guidance, discovery) | picture-in-picture request accepted; no picture yet |
| `g30-high` | yes | yes | no | yes | yes |
| `rr-bo` | yes | yes (as `g30-high`; speed drawn, the left dial is not the rev counter) | no | same stack as `g30-high`, not tried | video input as `g30-high`, not tried |
| `supra-mid` | yes | yes (as `g30-high`; speed drawn, the rev counter shows READY) | no | yes (guidance drawn in the instrument display; the display sink asks for 460 x 237) | yes (picture-in-picture in the instrument display) |
| `g-basis-g45` | yes | planned: when the function processor runs (its MCU is not modelled yet) | no | planned (the graphics unit has the stack) | no |
| `hud-03` | yes | yes (the unit's one C_CAN controller; its transmit frames come back on the port) | no | no | no (the cluster sends the picture to it by a link that this unit's firmware does not configure, see [families/hud-03.md](families/hud-03.md)) |
| `bmw-i8` | none yet (support `none`; the board has no run command) | planned (the function processor, unit 2375, is not run yet; a CAN controller pair is at 3E100000 / 3E110000 in the graphics unit) | planned (the unit has MOST / INIC strings) | no | no |
| `ct-halo` | no (no `run`) | developer only (FlexCAN at 0x400BC000, text-file frames on the board; no wake-up / communication request found) | no | no | no |

Pictures that `frame` events carry (see the family documents):

| family | `cluster` | `hud` |
|---|---|---|
| `mini-f5x-hud` | 320 x 120 | 480 x 240 (warped, mirrored) |
| `bmw-f3x-6wa` | 640 x 160 (mask plus content) | 512 x 240 on variants with HUD |
| `bmw-6wb` | 1280 x 480 (and a gear indicator window 198 x 46 blended into it) | 484 x 240 |
| `mini-digital` | 368 x 480 centre display and the 480 x 240 `hud` ([mini-digital.md](families/mini-digital.md) section 8) | none |
| `g30-mid` | 1280 x 480 | 800 x 480 (stays black) |
| `g30-high` | 1920 x 720 | 800 x 480 |
| `rr-bo` | 1920 x 720 | 800 x 480 |
| `supra-mid` | 1280 x 480 | 480 x 240 |
| `g-basis-g45` | 368 x 480 centre display | 800 x 480 (stays black) |
| `hud-03` | none | none (the unit draws nothing; `outputs` events, INTERFACE.md) |
| `bmw-i8` | none yet (the display size is not known) | none |
| `ct-halo` | none yet (no display controller or GPU model) | none |

## 2. Power

One text datagram `on` or `off`: the permanent supply. Ignition is **not** here: every family learns the terminal state from the bus (CAN), as in the car. In the lab, "power
on" was the start of the emulators; nothing was done with `off` in the notes except that the MINI FR side powers itself down after about 430 million ticks if nothing keeps it awake
(a firmware behaviour, see [families/mini-f5x-hud.md](families/mini-f5x-hud.md)).

## 3. CAN

16-byte `can_frame` datagrams. Frames the unit sends go to the sender of the last datagram received on the port. One port per bus; every family listed has the one bus the
lab used.

### 3.1 What wakes the unit and keeps it awake

| family | what is needed |
|---|---|
| `mini-f5x-hud` | terminal status 12F with a status that gives a vehicle state of at least 4 (byte 2 low nibble = 10); the body controller's network-management frame 510 helped the unit stay awake (it powers down after about 430 M ticks otherwise). The FR side starts the display only after the ARM side has spoken |
| `bmw-f3x-6wa` | terminal status 12F and speed 1A1 as for the MINI; network management as for the MINI (same for variant `ct-m-02`; its FR listens on the same 29 identifiers; keep 12F flowing for the whole run) |
| `bmw-6wb` | the frames of the MINI drive file (12F, 1A1, 510); engine and gear messages as below |
| `g30-mid`, `g30-high` | **vehicle state 03C and the body controller's network-management frame 510**, both periodic. Without 510 the receive groups stay switched off and every other message is dropped. Examples used in the lab: 03C every 100 ms with state 10 (driving) and an incrementing counter; 510 every 200 ms with control byte 0x50 (partial-network bit plus active wake-up), node 0x10, all partial-network bits set |

Network management ids are 0x500 plus the node address. The cluster's own frames: MINI 560; Mid and High 560 (control byte 0x40, node 0x60, partial-network bits zero; about every 1.5 s);
the separate HUD unit of the F10 and F25 sends 53D (its address 0x3D); it wakes on a frame in the 0x500 range (see [families/other.md](families/other.md)).

### 3.2 Messages the families take

| id | meaning | layout | check | families |
|---|---|---|---|---|
| 03C | vehicle state, wake-up | byte 0 CRC-8 (id C5); byte 1 low nibble counter 0..14, high nibble not F; bytes 2..5 not all FF; byte 6 low nibble = state: 7 testing / diagnosis, 8 establishing readiness to drive, **10 driving**, 12 ending it (only these keep full communication) | CRC-8, C5 | `g30-mid`, `g30-high` |
| 12F | terminal status | byte 1 low nibble alive counter; byte 2 low nibble = status (6, 7 = state 2; 8, 9 = 3; **10 = 4**; 11..13 = 5; others 1; a frame with byte 2 = 0x8A gives state 4) | none | `mini-f5x-hud`, `bmw-f3x-6wa`, `bmw-6wb` (all received) |
| 510 | the body controller's network management | see 3.1 | | all |
| 1A1 | vehicle speed | MINI and 6WB: bytes 2..3 little endian = km/h times 64 (for 120 km/h: 0x1E00). G30: five bytes, byte 1 low nibble running counter, bytes 2..3 speed in 1/64 km/h low byte first, byte 4 = 01. A frame whose counter stands still is ignored on G30 | none | all (`mini-digital` takes speed as link message 1937 for now) |
| 0F3 | engine data | byte 0 CRC (A6); byte 1 low nibble alive counter, high nibble and byte 2 hold the engine speed: 6WB and MINI: bits 12..23, 10 per minute a count, 0xFFF invalid; G30 Mid: rpm / 10 = byte 2 << 4 \| byte 1 >> 4, valid up to 0x4B0. Gear fields: (byte 3 >> 4) & 3, byte 3 & 0x0F, byte 5 & 0x3F. Engine state: byte 3 bits 5..4 (2 = running), byte 3 low nibble, byte 4 low nibble, byte 5 & 0x3F. G30 second value: byte 6 \| (byte 7 & 0x0F) << 8 up to 4000 | CRC-8, A6 | `mini-f5x-hud`, `bmw-6wb`, `g30-mid`, `g30-high` |
| 3FD | gear lever (data id 39, 4 bytes) | byte 1 alive counter; byte 2: 0x20 P, 0x40 R, 0x60 N, 0x80 D, 0x81 DS | CRC-8, 39 | `bmw-6wb`, `mini-f5x-hud` |
| 3A7 | driving-mode switch | byte 4 low nibble: 0 and 3 comfort, 2 small change, 4 SPORT, 5 SPORT+, 6 sport with DSC OFF, 7 ECO PRO+. Must be present on the 6WB or the gear display falls back to nothing | none | `bmw-6wb` |
| 3D8 | driving mode (MINI) | the last byte of the driving-mode list is the mode | | `mini-f5x-hud` |
| 287 | speed limit and no-passing | five bytes; see below | none | `mini-f5x-hud` (HUD signs; needs coding), received by `bmw-f3x-6wa` without effect |
| 289 | cruise control and distance | eight bytes, CRC-8 (48), alive counter in byte 1; display mode = byte 6 bits 1:0 times 2 + byte 5 bit 7; modes 3 and 4 draw the arch | CRC-8, 48 | `mini-f5x-hud` |
| 33B | collision warning | six bytes; byte 2 bits 5:0 = code: 08 / 09 state 1 (large red car), 0A / 0B state 2 (flashing), 3F invalid | CRC-8, 6B | `mini-f5x-hud` |
| 380 | vehicle number | 7 characters; must equal the stamp in the coding data for the unit to count as coded | none | `g30-high` |
| 2BB, 297, 30B, 36E, 36F, 329, 30D, 2A7, 1A0, 1C3, 203, 319, 3A8 | others the firmware checks | identifiers: 2BB 60, 297 89, 30B 8C, 36E 93, 36F 94, 329 E1, 30D D7, 2A7 92, 1A0 F1, 1C3 31, 203 4C, 319 1B, 3A8 33 | CRC-8 | contents not explored |

Speed-limit message 287 (MINI): byte 0 bits 1:0 and byte 4 bits 1:0 are 1 whenever a limit is drawn; byte 0 bits 5:2 = no-passing (0 nothing, 1 no passing, 2 end of no passing, 3
"---"); byte 1 = limit divided by 5 (1..30 = 5..150 km/h, 0xFE allowed, 0xFF invalid); byte 3 bits 3:0 = sign kind (0 round km/h, 2 rectangular mph, others "---").

Receive lists (what each firmware listens to; useful for finding the next signal):

- MINI F5x FR side: 150 identifiers; at start 03C, 0C0, 0D9, 19B, 1EE, 1F6, 202, 2A5, 2B8, 2FA, 39E, 3CB, 3E9, 43A, 6F0..6FD; 12F and 1A1 are in the list.
- F3x 6WA FR side: 0A5, 12F, 163, 173, 1A1, 21F, 23A, 297, 2C3, 2C4 and more (30 objects).
- 6WB FR side: 0A5 0D7 0D9 0F3 12F 163 199 19A 1A1 1EE 289 297 2A7 2BB 30B 30C 30D 31C 327 329 33B 34D 36E 36F 3AD 3FD and four catch-all objects. The graphics unit has its own CAN
  controller and takes **3FD and 0F3** itself (both with alive counter and CRC; identifiers 39 over 4 bytes, A6 over 7).
- 6WB, KOMBI-L6BO set (`l6`) FR side: 1A1 1EE 1F6 202 213 21A 21F 23A 2C4 2E4 2FC 314 327 349 34B 34D 380 3A0 3AC 3B0 3BE 3CB 3F9 3FD 402 403 406 408 and 12F, one catch-all object; transmitted: 1B3, 2C5, 2F7, 330, 373. The unit sleeps until CAN traffic (docs/families/bmw-6wb.md section 13).
- 6WB, KOMBI-RRBO01 set (`rr`) FR side: the same receive objects and transmitted identifiers as the L6 set (docs/families/bmw-6wb.md section 14); the graphics unit's own CAN controller delivers nothing (no mailbox for 12F, 1A1, 510).
- G30 Mid and High FR side: 03C, 08F, 0A5, 0AB, 0C0, 0D9, 0F3, 0FC, 163, 173, 199, 19A, 1A1, 1C3, 1C8, 1EE, 203, 254, 287, 297, 2A5, 2AE, 2BB, 2C4, 2EC, 2F3, 2F4, 2FA, 2FC, 30B, 319, 32B,
  342, 349, 36C, 378, 37F, 3A8, 3AD, 3B4, 3D8, 3E9, 3F9, 3FD, 40C, 6F0..6FD.

### 3.3 What the cluster sends (events `can` with `"dir":"tx"`)

- MINI F5x: 1B3, 2C5, 2CA, 2F7, 2F8, 312, 328, 330, 356, 364, 367, 373, 393, 560, 5E0, and pairs of 7BD / 7BE.
- F3x 6WA: 1B3, 2C5, 2CA, 2F7, 2F8, 328, 330, 373, 439, 560, 5E0.
- 6WB: 1B3, 2C5, 2CA, 2F7, 2F8, 328, 330, 393, 439, 5E0, 7DE.
- G30 Mid: 1B3, 1C0, 2CA, 2F7, 2F8, 312, 320, 328, 330, 332, 336, 35C, 35E, 360, 362, 364, 366, 371, 373, 379, 394, 3AE, 3AF, 3B2, 3CA, 3CF, 3F4, 3F5, 40D, 416, 41A, 42A, 560, 5E0.
- G30 High: 19D, 373, 416, 35C, 35E, 360, 560, 5E0.

Diagnostic messages (6F0 to 6FD, 7xx) were not exercised from a tester.

## 4. MOST

Control messages as INTERFACE.md defines them: device (2 bytes), function block, instance, function id (2 bytes), operation type, length (2 bytes), data. The unit behind the port is
the **cluster's HUD terminal** (FBlock 0x82, "HUDTerminal"): the head unit creates named elements, sets their text, visibility and pictures. The interface chip is modelled inside the
runner; the port is the network side. A message received is delivered from the device it names (the source address) once the unit has attached to the interface chip (INIC function
300 = 2); before that the stand-in keeps it. Control messages the unit sends to other devices come back to the last sender with the target address in the device field; answers that go by
MOST High over the packet channel do not (4.3).

### 4.1 Terminal functions (both families)

| function | name | content |
|---|---|---|
| 0x200 | CreateInstance | `index u16, u8, u8, coding byte, name, 0`; coding 01 = 8-bit, 00 = UTF-16BE; answer `index u16, 00, handle` (6WB; MINI answers handle and element number) |
| 0x201 | GetInstanceID (6WB) | |
| 0x203 | ReleaseInstance (6WB) | the navigation's first call, 203 with `0000`, releases everything |
| 0x204 | SetVisibility | the handles to show |
| 0x20E | SwitchVisibility | `hide u16, show u16` |
| 0x210 | SetText | |
| 0x218 | SetLineColor, 0x21B SetFillColor | an index 0..11 |
| 0x219, 0x21C, 0x21E, 0x226, 0x227, 0x229 | picture and set-up calls (0x227 PotentiometerSetValue: the distance bar) | see the family documents (0x226 and 0x229 are sent raw with a handle and a short body to enable a frame) |
| 0x220 | ImageRemoveAllItems (6WB) | `handle u16`: the polygons of that surface removed (checked: an arrow is drawn anew after it) |
| 0x21D | AddPolygon | `handle u16, two bytes, kind, number of points, then x and y of each as 16 bits`; kind 2 = filled, 3 = third kind; on the MINI a count of 1 selects a predefined picture |
| 0x22B | FrameAddItem | acknowledged and ignored on the MINI |
| 0xC04 | ImageGetSize | `handle, 01`, answer `handle, width, height` |
| 0xC05 | ImageAddBitmap | `handle u16, x u16, y u16, format, segment number, number of segments, one byte`, then the data; segments of 200 bytes; format 0x81: first segment starts with width and height; data run-length coded, four bytes a pixel (alpha, blue, green, red) |
| 0xC07 | AnimationSetGuidingStep | `u16, u16, step` |
| 52/0xCFF | the navigation's picture-format request (6WB) | request carries the wanted size; the answer's first byte must be 0 |

Element names and handles: MINI F5x and the 6WB first name set share the handle numbers 01 to 16 (TopFrame, ComingStreet, Distance, Unit, GuidingIcons, ... Bargraph 0x16);
the 6WB's second name set (handles 0x17 to 0x37) is selected by coding block 3000 byte 15 and the calls to **instance 0 draw on the cluster display, to instance 2 on the HUD**. Both tables are
in [families/mini-f5x-hud.md](families/mini-f5x-hud.md) section 8 and [families/bmw-6wb.md](families/bmw-6wb.md) section 8.

### 4.2 What the network must provide (6WB)

The firmware asks the network master (FBlock 02) for configuration (Configuration.Status OK, function 0xA00 data 01) and the central registry (function 0xA01, every 0.5 s) for FBlocks
05, 52, CA, CD/01, D1/02, DF/01 and E1; it also needs the navigation (FBlock 52) in the registry and an answer to 52/0xCFF; then the terminal calls are carried out. A FktIDs get on 82/02 or
82/00 is answered with the supported function list. In the lab all of this came from the interface chip stand-in's script; whether `run` supplies it itself or expects it from the port's
sender is decided in the family module: **`run bmw-6wb` (and `run_live.sh` with `LIVE=1`) supply only the interface chip's own state** (the MINI's stand-in brings the network up when the firmware attaches) (locked,
network on, configured with the master at 0x100: `MIPS_INIC_AT`, hmiemu/families/bmw_6wb/recipe.py); the master's and the navigation's messages
come from the port's sender. `probe bmw-6wb guidance` is such a sender (CONTROLS.md, section 2).

### 4.3 Limits that apply to any sender

- MINI: text goes only into the predefined fields; a picture is at most 128 x 74; the terminal passes drawing calls on only while its layout is 1 or 2, which needs the HUD coding and the
  network up with the navigation answered (family document 8.5); its length checks want the F54's forms (CreateInstance ending in a u16, 227 as `handle, i32, 02`, filled polygons kind 3); the
  answers to calls go by MOST High over the packet channel, which is **not completed** in the emulation, so a sender sees no answer. The 6WB sends answers
  the same way: without a packet connection the answers are dropped, but the calls are carried out. For the 6WB the runner's INIC stand-in can be the head unit's
  MOST High end (developer switch `MIPS_INIC_MHP`, [families/bmw-6wb.md](families/bmw-6wb.md) section 8.8); the port itself does not carry packets.
- 6WB: control messages up to 258 bytes are taken, not 1732: cut bitmaps into segments of 200 bytes. Send messages one at a time; bursts overrun the stack's buffers.
- Messages sent 0.3 million blocks apart mostly get an error on the MINI; 1.5 million blocks apart they work (the terminal's task rate).

## 5. SOME/IP

Plain SOME/IP and SOME/IP-SD over UDP and TCP at the announced address, as on the car's Ethernet. The firmware side: the graphics unit has the addresses 160.48.199.96 (tagged VLAN 73 in the 2018
images) and 160.48.198.96 untagged; it joins 239.192.255.251 and uses 30490 for discovery. **The cluster answers only on its VLAN-tagged address; the port hides the tagging.** Services and ids are in
[SOMEIP.md](SOMEIP.md). Per family:

- `g30-mid` and `g30-high`: offers once a second; B006 RICServiceGuidance at :30502 (TCP and UDP), B00E at :30502, B00A at :30504, B011 at :30501, B009 DisplaySink at :30503 (TCP), 0101 at :30599.
  A client must `ric_create`, then `ric_initialize` (the handle 0xC8), then send guidance (0009, 0002, 0003, 000E, 000A, 000C, 0004...) and the cluster draws it. For picture-in-picture also the resource
  requests, the sink subscription (TCP) and the request without answer 0001 (`selection | 00`) after each event 8001.
- How the run reaches it: a gateway station 160.48.199.99 on VLAN 73 (the head unit's address) on the graphics unit's emulated Ethernet; the port's
  `sd_port` and `ports` are local UDP end points; discovery messages are rewritten so that endpoints name the local ports. UDP only (no TCP yet): a sender that speaks SOME/IP over TCP (the guidance writer) goes through the local TCP gate of `bridge livi --guidance` (`hmiemu/ports/someip_gate.py`), which hands its messages to the UDP end point of B006.
- Other families: no SOME/IP.

## 6. Video

Frames in pieces (INTERFACE.md: width, height, frame number, byte offset, then BGRA bytes). The run lays each complete frame top left into an
864 x 480 picture and hands it to the board's live video input. What the firmware needs:

- `g30-high` (and in the same way `g30-mid`, once its path works): the input is the camera interface of the graphics unit. The capture service reads **864 x 480** pixels per frame (a line is 3456 bytes
  of blue, green, red, alpha), uses the buffer as a texture stored line by line and blends it, so a transparent picture works. **Row 0 is a header, not picture** (the capture service polls it): a
  big-endian 16-bit picture counter (must change for a frame to be taken), the display plane in byte 4 (0 = HUD, 1 = instrument display; a frame for the other display is ignored), byte 7 = 1,
  bytes 18..19 = 0x0FA2 for a map or 0x0FA1 for a HUD map (byte 16 = 0x0F for a manoeuvre picture), day / night, content type, a "predicted" second set, CRC and check sum (left 0; not checked in this
  firmware version). Map content (620 x 313 for the instrument display, 277 x 160 for the HUD) starts from row 1; shown is the top left part of the sink's size. The video input is only started when guidance
  has reached guiding step 3 with the picture-in-picture resource named (see [SOMEIP.md](SOMEIP.md), section 5) and the sink hand-over has completed. `bridge livi --video` (INTERFACE.md) does the hand-over through the run's `tcp` port 30503 and feeds this port with its own picture: with it the head-up display showed the manoeuvre arrow.
- Other families have no video input in the emulation (`mini-digital`: the unit's video is the welcome clip decoded by the i.MX6 video unit, which is not modelled).
