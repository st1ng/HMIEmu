# mini-f5x-hud: what changed between the unit versions

The family was worked out with one set of unit versions and is now also run with the newer one that PSdZ 4.59.40 carries ([mini-f5x-hud.md](mini-f5x-hud.md) section 9). This page says
what differs in the two firmware images, found by disassembling both and matching their functions (`hmiemu/dev/fwcompare.py`, tested without firmware in `tests/test_fwcompare.py`).
The statements are read from the images; what they mean for the run is marked as such.

| unit | what | old version | new version |
|---|---|---|---|
| 23cb | FR function processor, 1 MB flat image loaded at 0x40000 | 010_003_000 | 010_006_001 |
| 23c8 | ARM graphics processor: kernel and application (7.2 MB) | 010_002_000 | 010_005_001 |
| 23cc | texts | 010_002_000 | 010_005_000 |
| 23ca | data and resources | 010_000_003 | 010_003_000 |

The software baseline names itself: the old data carries `SBMV057_D_230300`, the new `SBMV057_D_270000` (strings of 23ca).

## 1. Method

- **ARM**: functions start at the APCS prologue (`mov ip, sp; stmdb sp!, {..., fp, ip, lr, pc}`); instructions come from capstone. Application addresses are file offsets minus 0xB0000.
- **FR**: GNU binutils `objdump -D -b binary -m fr30 -EB --adjust-vma=0x40000`; a function ends at `ret`.
- Every instruction is reduced to its text with every number of three or more hex digits masked (addresses, call targets, large constants), so that code which only moved compares equal.
  Functions with identical (and unique) lists are anchors; the longest in-order chain of anchors is kept; between two anchors the remaining functions are paired by the similarity of their
  instruction triples. A pair whose instruction sequence is the same and whose operands differ is "operands only": a data address, a structure offset or a small constant moved.

## 2. The two processors in numbers

| | ARM 23c8 | FR 23cb |
|---|---|---|
| functions found (old / new) | 8903 / 8930 | 7997 / 8037 |
| identical after masking | 4587 | 4761 |
| changed | 3771 | 3128 |
| of which operands only | 3376 | 3047 |
| of which a few instructions (up to 4) | 195 | 40 |
| of which edited (5 to 20) | 175 | 24 |
| of which rewritten (more than 20; for the FR this includes two data tables read as code) | 25 | 17 |
| removed / added | 545 / 572 | 108 / 148 |
| instructions (old / new) | 307349 / 308933 | 436735 / 436259 |
| common shifts of the identical functions (new - old) | +0x6E8 (2534 functions), +0x6A8 (685), +0x690, +0x750 | +0xDE0, +0xE10, +0xA8A, +0x438 |

- **The ARM kernel part is the same**: below file offset 0xB0000 15 bytes of 720,896 differ (three 4 KB blocks). All the change is in the application (and its data).
- **Most of the change is movement.** Code was inserted in front of everything else, so addresses shifted (by 0x400 to 0xE00 in the FR image, by 0x500 to 0x950 in the ARM application), and the
  fields of data structures moved. 395 ARM and 81 FR functions have different instructions (not only different operands).
- **Both processors changed, not only the FR.** Section 5 compares the rest of the units; section 6 says what that means for route guidance (ARM data tables, the picture resources, the texts, the FR's tables).
- 23cc (texts): 864 of 1600 blocks of 4 KB are unchanged in place; 1131 strings added, 798 removed (corrected and new texts and languages). 23ca (data and resources): 1184 of 2016 blocks unchanged.

## 3. Where the routines the family depends on went

### ARM 23c8 (virtual address of the old / of the new version)

| routine ([mini-f5x-hud.md](mini-f5x-hud.md) section) | old | new | change |
|---|---|---|---|
| MediaLB interrupt routine's wrapper (`JADE_MLB_ISR`, 8.2) | 0x4AD390 | **0x4ADA78** | same five instructions (calls the handler) |
| MediaLB interrupt handler | 0x4ADF44 | 0x4AE62C | identical |
| MediaLB driver set-up | 0x4AD54C | 0x4ADC34 | identical |
| next buffer | 0x4AE460 | 0x4AEB48 | identical |
| MOST router (task loop) | 0x3B70EC | 0x3B7794 | identical |
| dispatcher | 0x3C8150 | 0x3C87F8 | identical |
| HUD terminal | 0x3F110C | 0x3F1644 | identical |
| flags copied out of display-model section 0x1F7 | 0x3F0D38 | 0x3F1270 | identical |
| **HUD layout chooser** (8.1, the gate) | 0x3F33D4 | 0x3F37E0 | same instructions, **structure offsets moved**: `[r5,#9]` -> `[r5,#0xC]`, `[r5,#0xD]` -> `[r5,#0xA]`, `+0x37` -> `+0x3B` |
| link message 0x0C word, bit 0 (the MOST-up flag) | 0x3D77D8 / 0x3D6D68 | in 0x3D7F28 / 0x3D74B8 | identical |
| message service on (EHCIState / NIState handlers) | 0x4B9088 | 0x4B9770 | identical |
| Bandwidth status store | 0x4BAB30 | 0x4BB218 | identical |
| receive callback, queue, hand-on | 0x4B2050 / 0x4B8988 / 0x4B89EC | 0x4B2738 / 0x4B9070 / 0x4B90D4 | identical |
| status codes decoder | 0x4C2C54 | 0x4C333C | **changed**, 287 -> 220 instructions |

The whole MOST path of section 8 is the same code. That is why finding the interrupt routine was enough to bring the network up.

### FR 23cb

| routine | old | new | change |
|---|---|---|---|
| HUD display switch-on logic | 0x91A94 | 0x9251E | identical |
| HUD test picture (diagnosis) | 0x68158 | 0x687F0 | identical |
| HUD speed section | 0xA7C06 | 0xA88B4 | same instructions |
| link message 0x0C builder | 0xAB1D6 | 0xABF28 | same instructions |
| navigation text enable (0x23C) | 0xBCC6C | 0xBDA4A | identical |
| manoeuvre distance setter | 0x5CE16 | 0x5D48E | identical |
| its callers | 0x5A8C2 / 0x55A78 | 0x5AECA / 0x56080 | identical |

RAM: the pointer table of the coding blocks moved by +0x24 and the blocks themselves by +0x94 (the third block, whose byte 2 is the "HUD fitted" bit, from 0x32402 to 0x32496; the block sizes
are the same), which is the one FR address the run holds (`recipe.FR_VERSIONS`).

## 4. What is really new

### ARM: the HUD got a request layer

The strings of the new application (not in the old one) show a restructured HUD part of the HMI:

- 108 show / hide request functions, one pair per HUD or cluster widget: `HmiNaviHud_ReqShow` / `ReqHide`, and the same for `HmiFrameHud`, `HmiCurrentSpeedHud`, `HmiGearHud`, `HmiTachoHud`, `HmiVzeHud`, `HmiVzaHud`, `HmiSpaHud`,
  `HmiLdmInfoHud`, `HmiLdmSpeedHud`, `HmiNiViHud`, `HmiCcHud`, `HmiKIListHud`, `HmiShiftLightsHud`, `HmiWelcomeHud`, `HmiIBrakeHud`;
- events per widget: `evNaviHud_Enable` / `Disable`, **`evNaviHud_DataValid` / `DataInvalid`**, **`evNaviHud_Validator_Activate` / `Deactivate` / `Show` / `Hide`**, `evNaviHud_GuidingLevel1` to `4`,
  `evNaviHud_DistanceBarActive` / `NotActive`, `evNaviHud_DriveInfoDelayExpired` / `Stopped`, day / night callbacks; **`evHc_HudSelectionOn` / `Off`**, `evHc_HudPositionChangeEnable` / `Disable`,
  `evHc_HudDayNightModeEnabled` / `Disabled`, `evFrameHud_Enable` / `Disable`, `evNavi_On` / `Off`; position changes (`evDesign_HudPositionChangeJump` / `Slide`, `evCSpeed_HudTranslatePos1` / `2`);
- `HmiDesignFormat_GetHudPositionChangeDelay`, `HmiWelcomeHudFormat_GetHudStartUpTime`, `HmiCcFormat_GetHudDisplayTime`, `HmiShiftLightsHudFormat_GetFlashTime`;
- a board computer layer (`evBcRole_*`, about 90 events; `evBcRole_PiaNaviCombo`) and many more events of the other widgets (`evTe*`, `evCc*`, `evVs*`, `evGear*`, `evCharge*`, `evFes*`, `evSpa*`, ...).
  The new image carries **735 event names (`ev...`)**; the old image has none. Either the old HMI had no such events or their names were not built into it, so this list shows what the new
  firmware's HMI is made of, not necessarily what is new in its behaviour.

Removed: the old asset names of the traffic-sign (`HudVzeHud_Pos1Tsm...`, 130), tachometer and shift-light images of the HUD (`HudTacho*`, `hud_tach*`, `hud_sli_*`) and of the cluster list (`ClusterKiList*`); the navigation assets
(`HudNavi_Tf1...`, `HmiGraphDrawList_PlaneNavi_...`, `hud_navi_mask.png`) are in both versions.

The code behind the names is small (section 5: net 1.6 thousand instructions more in the whole ARM application, and the HMI area got smaller), so these are mostly names of what the
generated statechart tables already did. The head unit's HUD selection (function C01 of the HUD terminal, which the MINI digital cluster takes: `controls.json` `guidance.hud_select`) is **not** in this
terminal's function set in either version, so it is not what is missing for the HUD guidance.

### ARM: the graphics driver and fonts

The biggest rewritten functions (0x42686C -> 0x426F54, 297 -> 545 instructions; 0x432F54, 199 -> 322; 0x49556C, 314 -> 147) and the largest added one (0x42A928, 1054 instructions) all reference the source
path `...\hmi_stack\input\code\gfx_drv\src` (error texts `%s(%d) failed (0x%lx)`): the driver that builds the graphics controller's display lists was reworked. A 453-instruction function that parses
a bitmap font (`DEFAULT_CHAR`, `FONT_ASCENT`, `FONT_DESCENT`, `SPACING`) is new. The display lists of the new firmware can therefore differ from the old ones (the renderer was checked with the new data
only for the speed picture, [mini-f5x-hud.md](mini-f5x-hud.md) section 9).

### FR: little

About 100 functions have different instructions. They sit in a few places: 0x44700 to 0x4B23E (ten functions, 20 to 126 instructions changed, among them 0x4A388, 361 -> 374), 0x4D298 to 0x4E3F0,
0x5E454, 0x6255C, 0x6D1B2 to 0x70900 (many with one to four instructions: a table of handlers), 0x7C548 to 0x7E490, **0x8D812 to 0x8F0BC** (next to the HUD switch-on logic: 0x8DB04 about 43
instructions, 0x8E2B2 about 19), **0xA12EA to 0xAB154** (the HUD's sections: 0xA370E 419 -> 451, about 41 changed), **0xBB53A to 0xBD8AC** (next to the navigation text enable: 0xBB53A about 20, 0xBC8A2 14),
0xB4C5E, 0xCE1A2. Whether the FR's link messages to the ARM side differ was not compared; since the two images are a matched pair, the family's own link catalogue (section 5) has to be read again
for the new pair before anything is hand-fed.

## 5. The rest of the units

Section 3 and 4 compared the code. This one compares everything else in the four units (data tables, resources, texts), read from the files; what it means for the run is marked as such.

### 5.1 ARM 23c8 as a whole

Layout of the image: the kernel (INTEGRITY, 0x000000 to 0x0A2000), the application (file offsets 0x460000 to 0x6AF000, addresses 0x3B0000 to 0x5FF000), a 4 KB signature block, the rest 0xFF.

- **The kernel differs in 15 bytes** (three places, one next to the kernel's name string; probably table words). The signature block differs in the software baseline tag and 130 bytes.
- **The application**: 2,420,736 bytes before, 2,408,448 now. A word-level diff finds 82.7 % of the new bytes somewhere else in the old image and 17.3 % (417 KB) nowhere; hardly any byte stays at its old offset.
- **Functions**: 4587 identical after masking, 3771 changed (3376 of them operands only), 545 removed, 572 added. The masking hides constants of three or more hex digits (event ids, sizes), so the 4587
  "identical" ones were compared again word by word: 3362 are byte-identical; the others differ in branch words, literal-pool offsets and addresses, in four structure offsets and in **19 immediates**:
  HMI event ids shifted (0x137 to 0x13B in the HUD layout chooser, 0x154 to 0x158, 0x248 to 0x250, 0x254 to 0x25C, 0x260 to 0x268), four initial values 0x200 to 0x100, and the size of the window onto the
  data unit (0x350000 to 0x290000).
- **395 functions have real instruction changes** (195 of up to 4 instructions, 175 of 5 to 20, 25 rewritten). By area:

| area (old addresses) | real changes | instructions removed / added |
|---|---|---|
| 0x3B0000 to 0x3D0000 MOST router, dispatcher | 31 | 129 / 718 |
| 0x3D0000 to 0x3F0000 HMI signals, events | 88 | 5843 / 5589 |
| 0x3F0000 HUD terminal | 36 | 1224 / 1241 |
| 0x400000 to 0x420000 graphics driver | 71 | 3869 / 3375 |
| 0x420000 to 0x4F0000 stack, libraries | 169 | 709 / 2370 |

  In the terminal's range the 44 removed and 49 added functions come in pairs of equal size (regenerated functions). **The net growth of the application's code is 1.6 thousand instructions (0.5 %)** and
  the HMI area shrank, so the new request layer of section 4 is mostly names.
- **Regions of the application** (new addresses; "found" is the share of the bytes that is somewhere in the old image):

| range | size | what | found |
|---|---|---|---|
| 3B0000 to 420000 | 448 KB | code: HMI, HUD terminal, graphics driver | 80.9 % (several shifts from +0x538 to +0x944) |
| 420000 to 4F5000 | 852 KB | code: MOST stack, MediaLB, libraries | 98.9 % (one shift, +0x6E8) |
| 4F5000 to 4FA000 | 20 KB | records of 44 bytes | 43.8 % |
| 4FA000 to 52F000 | 212 KB | tables of 16-bit values (statechart, events, glyph indices by their shape) | **12.5 %**: rewritten, ids renumbered; not decoded |
| 52F000 to 53D000 | 56 KB | name pools and pointer tables (events, functions, the HUD element names in UTF-16) | 10.9 % |
| 53D000 to 54C000 | 60 KB | ASCII names (pictures, graphic objects) | 84.9 % |
| 554000 to 5CF000 | 492 KB | read-only data of the libraries and the stack | 99.2 % (shift -0xFEC) |
| 5E3000 to 5F3000 | 64 KB | a second code block | 100 % (shift -0x32D8) |

- **What moved, for the routines the family depends on**: the HUD terminal's element names (24, from `TopFrame` to `2.JunctionView`, same order) by +0x32FC, to 0x5352E0 (the name-to-handle code 0x3F4A90 to 0x3F4E94);
  the terminal's function registration list (0x3F0DB8 to 0x3F12F0) is **identical**: FBlock 0x82 functions 0x200, 0x201, 0x203, 0x204, 0x20E, 0x210, 0x218, 0x219, 0x21B to 0x21E, 0x220, 0x226, 0x227, 0x229, 0x22B and 0xC04 to
  0xC09; FBlock 0x52 functions 0xCFF and 0x276. **There is no function C01 (HUD selection) in either version.** The dispatcher is a generated switch with its jump table inside the code, unchanged.
  The terminal's state structure kept its logic and reordered its fields (the layout chooser's flags at +9 and +0xD went to +0xC and +0xA).
  RAM moved: the MOST stack's variables by -0x8260 (the message service byte 0x94EF18 to 0x946CB8, the Bandwidth store 0x94EF48 to 0x946CE8, the start-up structure 0x94D9D4 to 0x945774), the HMI's statics by about -0x624C (the
  terminal's flags 0x60C814 to 0x6065C8, its state 0x66C71C to 0x6664D0, its layout 0x66C72C to 0x6664E0).
- **Graphic objects**: the table of names and ids went from 1703 to 1371 entries (1278 in both, 425 removed, 93 added). Removed: 130 traffic-sign, 72 cluster traffic-sign, 43 cluster list, 37 tachometer, 16 shift-light
  objects and others; added: 47 cluster base list, 29 traffic-sign objects and two brake-info positions. The 66 draw lists of the HMI (`HmiGraphDrawList_*`, among them the navigation planes) are identical.
  **14 HUD navigation content objects are gone** (the guiding icons 1 and 2 of the first and second text frame, the decreasing arrows, the lane guidance, the bargraph graphs and the junction views of the first and third
  frame); their frames, masks (`GuidingMask`, `LaneGuidance*_Mask`), distance, unit, CCP and street objects are still there. The PNG name array shrank from 590 to 469.
- The MediaLB and MOST code is unchanged (section 3); the INIC status decoder lost the cases 0x22, 0x23, 0x28 and 0x3C.
- Not decoded: the 212 KB tables of 16-bit values, the 20 KB records, about 90 KB of name and pointer tables; the kernel was only compared byte by byte.

### 5.2 Resources, 23ca

Everything but the font internals is recognised. A table at the start (a count, then records of seven words: width, height, stride, colour size, colour offset, alpha size, alpha offset) describes the pictures; their names are
in the application (the PNG name array, record i is name i), the last 25 records are unnamed animation frames. Table and data cover the first segment completely: 3.40 MB before, **2.64 MB now (-758,652 bytes)**.
After it: four font blobs (1.47 MB, 345 KB, 333 KB, 657 KB; recognised by their magic only, internal format not decoded) and two TrueType fonts; all of them are identical in both versions.

| | old | new |
|---|---|---|
| records (named + animation frames) | 615 (590 + 25) | 494 (469 + 25) |
| named pictures in both | 446: 279 identical, 139 other size, 28 other pixels | |
| removed / added | 144 (651,840 bytes) / 23 (84,864 bytes) | |
| the 25 animation frames | all identical | |
| `hud_*` pictures | 319 | 243 (240 identical, none changed, 79 removed, 3 added) |
| `cluster_*` pictures | 261 | 216 (29 identical, 139 re-cut, 28 other pixels, 65 removed, 20 added) |

The removed HUD pictures are night variants of the tachometer, the shift lights and the speed-limit pictures; the added ones an ibrake and two speed-limit "invalid" symbols. **All navigation pictures of the HUD are
byte-identical** (the four bargraph pictures, the CCP, the lane mask, the 122 x 74 mask and the four `nivi` pictures).

### 5.3 Texts, 23cc

An ARM module (accessor code, tables, UTF-8 pools; pointers are file offset + 0x10000), not a flat text file. 694 text ids before, 705 now: 12 added (all check-control texts: speed-limit information, cruise control cannot be
activated, high-voltage system, lane-change warning and similar), one removed. 27 distinct languages (34 slots). 197 short and 407 long texts of unchanged ids were reworded across the languages. **There is no navigation or guidance
text in either version.** About 35 % of the unit (short pools, descriptors, flag tables) is only recognised by its shape.

### 5.4 FR 23cb beyond the functions

- **The link catalogue** (98 channels, 20-byte records, 0x111AF4 to 0x111E60): ids and order are the same, all lengths are the same except **frame 0x46, the display model: 672 to 684 bytes**; the RAM buffers moved
  (+0x68, +0x74). The 36 widget records have the same ids and lengths. The ARM side's receive limits were not located.
- **Display model sections** (51 writers, list at 0xA2FF0 to 0xA3AF2): the offsets shift by +5 from 0x09B, +16 / +17 around 0x15D to 0x169, +6 from 0x179, +8 from 0x1D2, +11 from 0x233 and +12 from 0x286. Examples (old to new):
  **the navigation gate 0x1F7 to 0x1FF** (its flag [4], the MOST-up bit, from 0x1FB to 0x203), **the navigation text enable 0x23C to 0x247**, the speed of the HUD 0x152 to 0x157, the tachometer of the HUD 0x257 to 0x262,
  the HUD's traffic signs 0x28B to 0x297, the welcome 0x29E to 0x2AA. Three sections are gone (0x172, 0x174 and 0x1CF, the collision state), three are new (0x162, 0x16F, 0x1D5). The gate's compute function
  (0xAB154 to 0xABE98) keeps its nine flag bytes (byte 3 is bit 0 of the link message 0x0C, from the function at 0xAB1D6 to 0xABF28) and stores three constant zero bytes more; the text enable function is identical.
  A recorded frame of 672 bytes, or a poke at a section offset, is therefore not valid for the new pair.
- **CAN**: the receive list has one more id (0x3C0; 150 to 151), the length and offset table 148 to 150 entries (the first 120 identical), the signal table about 617 to 625 records (569 identical, about 7 new signals for the new
  message). The message handler table (98 entries): of 196 pointers 84 go to the same function, 98 to a changed one.
- Not compared: the transmit list, the coding defaults, calibration values.

**What it means for the run (read, not tried):** the HUD guidance path is the same logic at moved addresses: the same gate flags, the same terminal functions, the same element names, the same MediaLB code, the same navigation
pictures. The drawing side changed most (the graphics driver, the object table, the HUD's night pictures). A missing gate bit is not indicated by the images; if guidance is delivered and not drawn, the display lists of the
navigation planes (guiding icon, decreasing arrow, distance, street) are the first thing to compare with the old run's.

## 6. Route guidance with the newer pair (open)

With the newer units (23c8 010_005_001 and the others of the second column) the MOST network comes up, the HUD shows the speed, and the guidance session is accepted, but **the HUD never draws the
street, the distance or the arrow**; with the older pair the same run draws them. Both pairs were run the same way (ignition, speed 80, the probe's guidance with a fixed manoeuvre; the ARM side on QEMU, traced
with QEMU's `-d exec` / `-d in_asm` / debugger port, the link between the processors recorded with the FR runner's `HUD_LINK_OUT` / `HUD_LINK_INLOG`). What is the same in both:

- **The link traffic.** The same frame ids in both directions with nearly the same counts (ARM to FR: 07, 08, 0C, 64 to 68, 6E and the acknowledgements; FR to ARM: 46, 0A to 33, 50, 72 ...), the same values in
  the 0x0C message (08, 0C, 0D: the MOST-up bit is raised), the same varying bytes in the display model (frame 0x46, 672 bytes before, 684 now): aligned with a sequence diff the two frames differ only by the
  inserted bytes (zeros, and two words 0xFFFF). The navigation gate flags have the same values (section 0x1F7 / 0x1FF: `7C 78 02 04 01 01 00 01 01`).
- **The HUD terminal.** The same number of messages reaches it (86 receive calls, 86 decoder calls), the same handlers run (create, set text 3, set visibility 9, polygon, bar), the layout chooser runs twice
  and opens the gate (layout 1, "layout chosen" flag set, read through the debugger: terminal state 0x6664D0, flag bytes 0x666508 to 0x666510), the picture-format request goes out (52/CFF) and the answer
  reaches the handler of the answer (0x3F4D68 / old 0x3F4964), which raises the HMI event "HUD selection on" (0x13E; old 0x13A). Calls and event numbers shifted by 4 in the new image (0x137 / 0x13A to 0x13B / 0x13E).
- **Not needed here:** the display model's "navigation text enable" byte (0x23C / 0x247) stays 0 in the run that draws the texts with the older pair (781 frames), so it is not an input of this flow.

What differs is **inside the HMI's state machine**: with the older pair the HUD's display lists (the 606-word lists of the HUD picture) grow from 54 s of virtual time (1062, 1033, 1241, 1412 ... words: the
guidance fades in), with the newer pair they stay at 606 words (speed only) until the run ends (112 s tried). In the older run the functions that follow the terminal's set-visibility handling include
a pair of state callbacks (0x3F2F54 / 0x3F2F7C, in a table of enter / exit callbacks at 0x5051D8; new 0x3F348C / 0x3F34B4 in the table at 0x502F34) and then the graphics driver's text and list functions
(0x425F78, 0x41DE5C, 0x41D2D0 and the font functions from 0x4312A8 to 0x488210); in the newer run none of these is reached (the function matching of section 2 fails there, because the generated state
machine code and its u16 tables, 212 KB in the new image with 12 % of the bytes found in the old, were renumbered and regenerated: event numbers moved by 4 to 8).

Tried without effect: the Status answers to the cluster's subscriptions to 52/276 and 52/D10 (the probe answers them), more virtual time, a made-up CAN frame 0x3C0 (the one identifier the newer FR
receives in addition; its twelve signals feed no section of the display model that changed in these runs), and the head unit's HUD selection (function C01 of the terminal: not in either version's terminal).

What is left: decode the new state machine's transition tables (which event leads to the state that shows the navigation widgets; the 735 event names of the new image are in alphabetical pools, not by
number) or compare the order of the HMI events of the two runs (event queue at 0x3E8AB0 / old 0x3E870C: the debugger's `log` on it gives the numbers). Until then the family notes the limit at set-up
(`recipe.KNOWN_LIMITS`: "NOTE: unit 23c8 version 010_005_001: ... route guidance is not drawn ...") and the older units give guidance.

## 7. Reproducing it

```
python3 hmiemu/dev/fwcompare.py arm <old 23c8.bin> <new 23c8.bin> --lookup 4AD390=MLB_isr_wrapper 3F33D4=layout_chooser --strings
python3 hmiemu/dev/fwcompare.py fr  <old 23cb flat> <new 23cb flat> --lookup 91A94=HUD_switch_on --list-changed
```

The ARM mode needs capstone; the FR mode needs the GNU binutils `objdump` with the fr30 target (`OBJDUMP`). The images are the unpacked units in a set-up's `arm/` and `fr/` folders; the older versions
come from a PSdZ data set that has them. `docs/INTERFACE.md` does not list the tool (it is a developer helper like the others in `hmiemu/dev/`).
