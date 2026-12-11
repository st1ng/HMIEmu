# mini-digital: guidance on the instrument display (HUD terminal drawing) and PiP

State of the work (sections 2 to 11 are the story up to the point where nothing drew; section 12 is the result: the guidance draws). The facts are in [mini-digital.md](mini-digital.md) sections 7.2, 7.3 and 8; this page is the
consolidated picture: what was asked, what is established, what was tried (including what failed), where the work stands and what to do next.
Every statement is marked as *run* (seen in a run of the emulation), *image* (read from the firmware image) or *guess*.

## 1. The question

The goal is to show the head unit's navigation guidance (the CarPlay plugin's arrow, distance and street, or the factory navigation's) on the emulated MINI digital
cluster's **instrument display** (368 x 480, `out/cluster.png`), driven from IDEmu (the head unit emulation) through the family's MOST port. Two candidate
mechanisms were followed: the **HUD terminal** (MOST FBlock 0x82, drawing calls: CreateInstance, FrameAddItem, SetVisibility, text, AddPolygon ...) and a **PiP**
(picture-in-picture video of the head unit's navigation).

## 2. Result in short

1. **PiP is not the way for the instrument display on this variant** (image + run): the HMI's navigation PiP request (signal 0x138) is never consumed by the application, the layout
   constant of the video path (function 0x004233E2) is 3 = no video input, and real cars with this cluster take guidance by terminal drawing (section 3). The unit's own
   welcome video (VP8 clips decoded by the VPU model) does play (section 7), but is not drawn.
2. **The terminal drawing is implemented in the HMI**, and calls can reach it. The wrapper's control-channel route answers them with the error 0x41, but a **batch in the function 0x300 Set**
   (sections 4 and 5) pushes records into the HMI's queue, the HMI's handlers run, and a **polygon is stored in the instrument display's item table** (run).
3. **At this point nothing was drawn yet** (the navigation widget was created, its draw function never ran, section 6). **Superseded: the guidance draws since section 12**, from MOST calls alone.
4. The real head unit's "transmission type 4" is the head unit's *packetizer* (image of the head unit library, read by a reviewer); it is not reproduced; our 0x300 Sets are an equivalent
   inlet on the cluster (section 4).

## 3. What real cars show

- Issue 41 of the nbtevo-carplay-advanced repository (a MINI F56, NBT Evo ID6, digital cluster, no windshield HUD): the factory navigation draws on the instrument display through 82/00 (device
  0x0101) with SetVisibility 0x204, AddPolygon 0x21D (167 in 60 s), SwitchVisibility 0x20E, PotentiometerSetValue 0x227, all answered with ResultAck, handles 1 to 8 and 0x16; the plugin's CarPlay
  arrows and distances show once its DSI transmission type is 4; ImageGetSize (C04) is refused with 0x41 for every handle in both cases.
- Issue 176 of a public iDrive 6 Android Auto project for the Toyota Supra (MINI F60, 6WB digital cluster, HMI ID5_2111-540-2142A): with transmission type 0 every drawing call gets ErrorAck 0x41; **the factory navigation sends with
  type 4** and the cluster answers it with ResultAck (also to a second client); a probe sent with type 4 got its ImageGetSize answer (handle 6 = 120 x 72), slowly.
- The head unit's DSI message: `u32 client, u32 transmissionType, u32 variantTag (1 = TXControl), u32 variantValue (0), u16 dst, u16 src, u8 fblock, u8 inst, u16 fkt, u8 op, ...`
  (plugin `src/hud.h`, `send()`; IDEmu `idemu/most.py`, `MostMessage`). IDEmu does not forward the type to HMIEmu.

## 4. How the unit takes terminal calls (image unless marked)

Two routes into the same HMI.

| | control channel (what a plain MOST sender uses) | batch route (function 0x300 Set) |
|---|---|---|
| entry | MOST wrapper's function table for 82/0 at 0x007CAE20 (FBlock table 0x007C93EC) | handler 0x0044D216 -> batch parser 0x0044E802 |
| what happens | every drawing method's StartResult / StartResultAck is a 13-instruction stub that answers ErrorAck 0x41 (0x0044C2F4, 0x0044C312 for 0x200 ...); only C01, C02, 0x300 and C05 have real handlers | the parser reads records `{FktID << 4 \| OpType u16, length u16, data}` (record at most 400 bytes, whole Set at most 1000) and pushes each with 0x00140864 into the HMI queue |
| the HMI | not reached | queue dispatcher 0x00140958 (woken by signal 0x249) calls the callbacks registered in the table at 0x00A2B4A0 (count, then `{callback u32, FktID u16, FBlock u8}`; registration function 0x0014065C): 33 entries for 82/0 and 52/0, e.g. 0x226 / 0x227 / 0x229, 0xC04 .. 0xC06, 0x203, 0x204, 0x20E, 0x210, 0x220 with their own callbacks and 0x200, 0x201, 0x203, 0x218 .. 0x21E, 0x220, 0x22B, 0xC07 .. 0xC09 with 0x0013AEF5 -> 0x0013AF10 |
| answers | the stubs' 0x41 | the HMI's ResultAck / AbortAck go to the sender remembered at 0x0080F668 through the packetizer (0x0044DC2A, 0x0044DA74: 8 tries 2 s apart); AbortAck of a failed CreateInstance uses the ordinary allocator and does appear on the control channel |

- The **packetizer** (reviewer's reading of the head unit's MOST library, `isCtrlMsg` true for types 0 and 4): transmission type 4 bundles calls into records and flushes them by a timer; on the cluster the
  bundle arrives at 0x0043E390, which hands FBlock 0x82 / function 0x300 to 0x0044D252 and the same parser 0x0044E802. So a 0x300 Set on the control channel is an equivalent inlet (guess for the real car's exact framing; run for ours).
  The cluster answers through the packet channel by MOST High (section 13.2); the stand-in takes the answers with `INIC_MHP` and logs them, it does not pass them to the run's MOST port.
- **Message size**: the board's MediaLB engine cuts every message to the channel's page, **64 bytes on the control channel** (`boards/qemu/minidig.c`, `mlb_rx_pump`; pages 0x40 apart), so one Set carries at most
  **50 data bytes** (the port message header is 14). Delivering a longer message over several pages was tried: the driver then took only the first two pages. MOST segments (TelID 1/2/3) are not taken either (section 13.2).
  A long batch must be sent as several short Sets, and a record longer than 46 bytes (an AddPolygon of more than 10 points) cannot be sent on the control channel at all. On the packet channel by MOST High a batch
  of up to 398 bytes goes as one block (section 13.2).
- **CreateInstance** (HMI routine 0x0013B07E -> 0x0013BB22, name lookup 0x0013B766): data `{index u16, 01, 01, encoding byte, name}`, encoding 1 = single byte characters (ASCII, what the F54 layout of
  `hudterm` sends), anything else = UTF-16BE; the name is compared (UTF-16) with the instance names in the image (0x00603E6A .. 0x0060408F: `TopFrame`, `1.GuidingIcon`, `ComingStreet`, `Distance`, `Unit`, `Bargraph`, ...: the
  plugin's "frames 1-3" set) and gives a **fixed handle per name** (`TopFrame` = 1; checked by hand). Handles are at most 0x37.
- **Tables**: 24 bytes per handle, `{handle, count, 12, 12, 2, 1}` initialised; instrument display 0x008E0418, HUD 0x008E0958, "shadow" tables 0x008E1030 / 0x008E1570 used while signal **0xD2 == 1** (a state of the HUD frame
  module, set around 0x00129898; guess: 1 = not drawn). The target display of a call comes from signal **0x267** (0 instrument display, 1 HUD; 0x219, 0x21B, 0x21C and 0x220 go to both) in 0x0013B0F2.
  AddPolygon handler 0x0013B204 (data `{handle u16, item u16, kind, count, x y ...}`, big-endian 16 bit points).
- The HMI keeps the last record it handled at 0x008E0E98 (fblock, instance, FktID, op, length, data from +8).

## 5. The experiment that worked (run)

Unit: `hmiemu run mini-digital` **without** `HMIEMU_MINI_HUD`; `HMIEMU_MINI_CFG='40:01,44:04'`; `HMIEMU_MINI_LINK='?1910,+1500,1720:1d,+1500,1a1d:0004'` (terminal 15 on once the HMI has started, the
KombiSelection = navigation); the head unit stand-in attached at once (`hmiemu/dev/minidig_hud.py`, the unit asks the registry only while it starts). Then the plugin's whole F54 set-up and a polygon as short Sets:

    python3 hmiemu/dev/minidig_hud.py --work <work folder> --dialect f54 --gap 1.2 --settle 26 \
        $(python3 hmiemu/dev/minidig_batch.py setup show:1,2,3,4,5,6 'poly:5:40,66 60,6 80,66 60,48') wait:60000

(27 Sets). Result read from the stopped unit (`hmiemu/dev/minidig_call.py 42352a --mem 8e0418:c0 --mem 8e0e98:40`, with `hmiemu/dev/minidig_sigget.py d2 267`): the instrument display's table shows count 1 for the handles 5, 6 and 7, and the record
at 0x008E0E98 is `FktID 0x21D, op 6, handle 5, kind 3, 4 points (40,66) (60,6) (80,66) (60,48)`: exactly what was sent.

## 6. The missing last mile: the navigation widget does not draw (run + image)

- The instrument display's navigation widget (`Hmi::Widgets::Navi2D` / `NaviBase2D`, scene `ki_2d_Navi`; init 0x000B9838 registers callbacks for the signals 0x26F, 0x5A and 0x253 on its object at 0x00840AC0) is created. Its draw function
  **0x000B98D8** (reads the records fifteen times through the getter 0x0013AED0; the HUD's uses 0x0013AEE2) **never ran** in the traced runs (`-dfilter 0xb9800..0xb9d00 -d exec`).
- What the HMI's statecharts require (decoded by the PiP agent's tools, section 9): `Logic_Navi` goes Off -> On.Invisible when `TS_Navi_Switch` is **KI**, `WS_Navi` has **Navi_Enable** (evNavi_Enable, signal 0x3A4) and **Navi_On** (evNavi_On, signal 0x283) and the vehicle state
  has **terminal 15 on** (`TS_VSGen ... T15`); Invisible -> Visible goes through `Navi_LastShow` (internal event 6583, from `RM_Bottom ... RMBottom_Drive ... RM ... Navi`). Also `TS_KombiSelection ... KS_Navi_Enable` (KombiSelection signal 5 = 0x0400 with coding byte 40 bit 0) and the guidance state
  (signals 0x27A, 0x27B, 0x27C, HMI internal).
- Set by hand (`minidig_sigset.py`: 0x3A4, 0x283, 0x24C, 0x27A = 1, 0x27B = 2, 0x27C = 0x0C) with terminal 15 on and the Sets sent: **no change of the picture**. Not known: which of the chain's conditions was missing (the signals read back right: 0xD2 = 0, 0x267 = 0, signal 5 = 0x0400, 0x27A = 1 when the CFF answer was given).
- **The chain, decoded afterwards by the PiP agent (image, not yet shown by one clean run).** Everything holds at the moment of the trigger; the last condition to arrive fires it:
  - `TS_Navi_Switch` = KI (the initial state; lost only by `evNaviParentHUD_Enable`, signal 0x260 = 1, the HUD target).
  - `WS_Navi` Availability = Navi_Enable (signal 0x3A4) and OnOff = Navi_On (signal 0x283).
  - Terminal state `T_30B_R_15_On ... T15`; the link message `1720:1d` reaches it.
  - Triggers: `evNavi_Enable`, `evNavi_On`, `evKS_NaviEnable` (signal 0x27E = 1) and `evBase_T15TimerExpired` (rescues a late T15). Then `WS_Navi` Activity = Active, and `RM_Bottom` Drive `RM` Idle -> Navi needs **every other Activity region Inactive**
    (ISA, FesL, CbsR, Cc, KIL, Sba, TeM, eDrive menu; with KIL active the list wins). That raises `Navi_LastHide` -> `Navi_LastShow`, `Navi_Invisible` -> `Navi_Visible`, `WS_Navi` Visibility Hide -> Show, action 270 `HmiNavi_ReqShow` (scene `ki_2d_Navi`).
    At the dump with T15 on, no HUD and no terminal commands all those regions were Inactive.
  - 0x3A4, 0x283 and 0x24C are **not fed by link messages**; the HMI derives them: 0x3A4 = (0x27A == 1) and (signal 0x186 >= 2) and (0x146 == 1), computed by 0x00136021 (74 inputs, lags by tens of seconds);
    0x283 = (0x27A == 1) and an item flag [1], [0x0B] or [0x10] of the instrument display's item table 0x008D3BF4 (signal 0x26F), computed by 0x001318FE **only after terminal commands** (SetVisibility 0x0013185A, SwitchVisibility 0x001317A8, init 0x00131AEE), not when 0x27A changes;
    0x24C (0x00131A54) needs 0x27A == 1, flag [1] and flag [9] / [0xA] with items of handle 9 / 10.
  - 0x27A / 0x260 come from the evaluator 0x0013BCE8: cluster target needs signal 5 and 0x8400 == 0x0400 and coding byte 40 bit 0; HUD wins with signal 4 and 0x4010 == 0x4010, byte 42 bit 1 and byte 44 bit 2; the CFF target byte is always 1, the mode is signal 0x267 (0 = instrument display -> 0x27A = 1);
    0xD2 == 1 blocks the CFF request; 0xBE and 0xBF (52/0 available) must be 1.
- **Why setting the signals by hand did nothing (the agent's reading):** 0x283 is recomputed only when SetVisibility(1, 0x0B or 0x10) arrives with 0x27A already 1. If 0x27A turns 1 after the SetVisibility, 0x283 stays 0. Runs: with the Sets sent before the CFF answer the records reached the tables (flags [1], [0x10], [0x39] = 1) but 0x27A stayed 0;
  with 0x27A forced to 1 by hand, 0x3A4 was 1 only after about 68 s and `WS_Navi` stayed OnOff = Off; with the CFF answered and handles set afterwards `cluster.png` changed only at start-up (T15), but no state was read, so this does not show whether the chain fired. No run has shown `Navi_Visible` or `HmiNavi_ReqShow` yet (host load 8 to 13, the 52/0 registry step failed in most attempts).
- **Next test:** after the CFF answer and with T15 on, resend SetVisibility for handles 1, 0x0B and 0x10 (record `20460003000101` = SetVisibility(handle 1, visible 1), as `set:300:20460003000101`), again once signal 0x3A4 reads 1; read `WS_Navi`, `Logic_Navi` and signal 0x283 afterwards (`minidig_sigget.py`), then `cluster.png`.
  The scene draws only if items exist: send the polygon / text Sets of section 5 as well.

## 7. PiP and the video path (run + image)

- The "capture" module is Freescale's **VPU library with a VP8 decoder** (`vpu_lib.c`, `dec_vp8.c`); no CSI camera path (the second port answers signal 0x137 = 0xFF because the layout function returns 3).
  The unit's own VP8 clips (container 6692: six clips, 336 x 144, 99 / 74 pictures, the MINI logo animation) are what it plays: the board's VPU model (`boards/qemu/minidig.c`, store from `MINIDIG_VPUFRAMES`; `HMIEMU_MINI_VIDEO=1` builds the store from the unit's
  clips with ffmpeg) decodes them.
- **The HMI asks for the video itself** when it sees the bus wake-up (link message `171d:01` -> signal 0x123) and the driver's door (`1a02:01` -> signal 0x90 -> `evVs_FatOpen`) with terminal 15 **off**: it sets signals 0x13A and 0x13C (statechart actions 783 and 404). Recipe:
  `HMIEMU_MINI_LINK='?1910,+3000,171d:01,+3000,1a02:01'`, no `HMIEMU_MINI_HUD`. The application then runs the decoder (VPU commands 0, 15, 1, 4, 100 x 3, 2), sets 0x137 = 1, 0x134 once per picture (frame index) and 0x137 = 0 at the end. **Do not stop the unit with a debugger**:
  a pause stalls the decoder after command 4.
- Published at start-up: signal 0x136 = the decoder's four frame buffers (physical 0x116F1000, 0x117FD000, 0x11909000, 0x11A15000, YUV 4:2:0, 336 x 144), 0x135 = four capture buffers at 0x02F00000 + n x 0x10C000 (1152 x 480 x 2).
- Not drawn: `TS_CS.TransitionAnim` is already in `CS_Still` when the video starts, the `PiPWelcome` node is not used, and `vivrender` / `vivgl` have no YUV texture support (they would be needed even when it draws).
- Navigation PiP: HMI request 0x138 = 1 (statechart action 1383) has no consumer; `PIPControl` / `PiPTimer` / `evNaviPiPStatus_*` cannot be driven to a picture on this variant. Not worth more time unless a head unit stream path is found.

## 8. "Other planes" (image)

The function processor can draw into pixel planes of 360 x 480, 480 x 240, 219 x 437 and 15 x 15 (table 0x0080F060; mailbox reader 0x00413980, dispatcher 0x00413198, ids 0x66 .. 0x77: fill 0x00422994, pixel 0x00422A5E, line
0x00422AC8, plane image 0x00422B40; init 0x0042280A; state word 0x0080F0D4). **Never executed in any run**; nothing in the image calls the mailbox reader directly and no link message that feeds it was found (0x2100 .. 0x2104, 0x1000 and 0x1001 with a
test record were tried: no acknowledgement). 219 x 437 is the size of a half-round part: a lead for the two side parts of the real cluster ([mini-digital.md](mini-digital.md) section 8.1), not followed.

## 9. Tools and switches (all developer tools; `HMIEMU_DEV_GDB=<port>` starts QEMU's debugger port)

| tool | use |
|---|---|
| `hmiemu/dev/minidig_hud.py` | head unit stand-in on the MOST port: registry answers, 82/0 calls (`create:`, `set:<fkt>:<hex>`, `scan:`, `stat:`), prints the unit's messages; `set:300:<hex>` plays a batch; `waitcff:<ms>` holds the next steps until the CFF request is answered, `mark:<text>` prints a time mark |
| `hmiemu/dev/minidig_batch.py` | packs `hudterm` steps into Sets of at most 50 bytes, prints the `set:300:` arguments (new) |
| `hmiemu/dev/minidig_batchcall.py` | hands a whole batch (hex records, or `poly:<buffer>:<points>` test polygons) to the wrapper's batch parser from its loop, registers saved, then `--check` whether the unit still runs (section 13.2) |
| `hmiemu/dev/minidig_sigset.py` | sets HMI signals by hand (`--wait` boot time, `--log SECONDS ADDR...` logs hits of code addresses: after an injection it crashes QEMU in about one run of three) |
| `hmiemu/dev/minidig_sigget.py` | reads HMI signals (new; the unit is stopped in the wrapper loop 0x0041E308, only there the application's addresses read right) |
| `hmiemu/dev/minidig_call.py` | calls an application function by hand, `--mem ADDR:LEN`, `--poke ADDR:HEX`, addresses `sp-N` below the stack pointer for a scratch buffer (new) |
| `INIC_SCF0=0,1,2,..` | `hmiemu/ports/inic.py`: the flags byte SCF0 of the messages for FBlock 0x82, one value after the other (tried 0 .. 7: no effect) |
| `HMIEMU_MINI_HUD`, `HMIEMU_MINI_CFG='<i>:<hex>,..'`, `HMIEMU_MINI_LINK='..'`, `HMIEMU_MINI_VIDEO=1`, `HMIEMU_DEV_QEMU_ARGS` | recipe switches (see the module docstring in `hmiemu/families/mini_digital/recipe.py`); `-d exec` needs a **wide** `-dfilter lo..hi` (a few KB), narrow ranges with `cpu` logged nothing |
| statechart decoder (PiP agent) | `sm.py`, `sm2.py` (`python3 sm2.py <action>`; transitions pickled from the image), `nav.py "<state substring>"` (the transitions into and out of a state, used for section 6): HMI statechart engine loop 0x0014CAB0, event table 0x00644364, transitions 0x00638044 and 0x0060A93A, action table 0x0067A1D8, active-state vector 0x00824554, 2901 state names from 0x004761ACE. Not part of the repository |

## 10. Lessons for running the emulation

- The unit's registry start-up needs the stand-in's messages fast enough: `MINIDIG_INIC_TICK_MS` 250 (the recipe's value) makes it reliable, at the board's 1000 it stalled in most runs (section 13.1). Attach the sender at once.
- Never start a run while an earlier harness is still taking snapshots; delete stale fifos of the previous run; `pkill` only your own processes (other agents' emulators run on the same machine; use a pattern with your work folder).
- A stopped unit (debugger) changes timing: the decoder stalls, the link may break. Breakpoint logging crashes QEMU about one run in three.
- Replies from the HMI come late (the packetizer's retry, 8 x 2 s) and a backlog of unanswered calls from the wrapper's own queue (ProcessingAck / 0x41 repeated once a second) hides them: do not mix direct calls (`create:`) and batches in one run.

## 11. Open items, in the order to work on them

1. **Make the navigation widget draw** (section 6): the chain is decoded; run the order "T15, CFF answer, SetVisibility again, polygons" on a quiet machine and read `WS_Navi` / `Logic_Navi` / signal 0x283 after it; verify with `cluster.png`; then check the draw function 0x000B98D8 and visibility (0x204 / 0x20E on the handles).
2. **Pass the answers on** (ResultAck): they arrive by MOST High (section 13.2) but the stand-in only logs them; the plugin's learner expects ImageGetSize (C04) and CreateInstance results.
3. **The real head unit's path**: carry IDEmu's transmission type to HMIEmu (`MostMessage.ttype`), send type 4 messages for FBlock 0x82 as MOST High batches on 82.00.300.0 (section 13.2), run the plugin (or the reporter's fork with `hud_tx` 4) through IDEmu against this unit.
4. Welcome video: `HMIEMU_MINI_WELCOME` switch (the link messages of section 7), then the state `TS_CS` -> `WelPiP_Anim` and a YUV texture path in the renderer. Low priority.
5. The planes (section 8) and the half-round side parts.

## 12. Result (evening): the guidance draws (run)

**Drawn by the unit itself, from MOST alone**: street, distance, unit and the manoeuvre arrow in the lower part of the instrument display (the dial opens at the bottom for it). No signal or event set by hand.

Recipe (one run, about 200 s):

    HMIEMU_MINI_CFG='40:01,44:04' HMIEMU_MINI_LINK='?1910,+1500,1720:1d,+1500,1a1d:0004' hmiemu run mini-digital
    python3 hmiemu/dev/minidig_hud.py --work <work folder> --dialect f54 --gap 1.2 --settle 20 \
        $(python3 hmiemu/dev/minidig_batch.py setup) wait:30000 \
        $(python3 hmiemu/dev/minidig_batch.py show:1,2,3,4,5 text:2:Hauptstrasse text:3:250 text:4:m clear:6 'poly:6:45,62 60,18 75,62 60,50' raw:20e:00050006) wait:150000

What was wrong before (each found in a run):

- **Handles.** This unit's fixed handles are `TopFrame` 1, `ComingStreet` 2, `Distance` 3, `Unit` 4, `1.GuidingIcon` 5, `2.GuidingIcon` 6, the decreasing arrows 7 and 8, lane guidance 9 and 10 (the plugin's 6WA profile; the widget's handle map is the table at 0x005C0D93, read by 0x000B9C92: handles 2, 3, 4 share the text node, 5 .. 10 are picture nodes, 14 and 15 two more).
- **The picture is a double buffer.** Handles 5 and 6 are the guiding icon's two buffers: polygons go into the hidden one, then **SwitchVisibility 0x20E `[hide u16][show u16]`** shows it. SetVisibility on both and a polygon on the visible one drew nothing. Points lie in the box (35,15)-(85,65) (the plugin's MINI box).
- **Polygon kinds** (AddPolygon's fifth byte, 0x0013C298): 2 becomes item type 1, 3 becomes item type 2 (the plugin's filled polygon); every other kind is stored as type 0 and never drawn. (Item types 4 and 5 come from the one-point form, 0x0013C226.)
- **Order.** The Sets of the set-up may come before the unit's CFF request; the visibility, text, polygon and switch Sets must come after the CFF answer (signal 0x27A = 1), because the HMI works out 0x283 only then (section 6). With that order the signals read 0x27A = 1, 0x283 = 1, 0x3A4 = 1 and the statechart is in `Navi_Visible`, `WS_Navi ... Navi_Show`, `RM_Bottom ... RM.Navi` without help.
- The statechart alone can be checked without MOST: the events `evNavi_Enable`, `evNavi_On`, `evKS_NaviEnable` posted by hand (0x00144F74) with terminal 15 on give the same states and the empty navigation scene (the dial opened at the bottom).
- The registry start-up: with the stand-in's messages a quarter of a second apart (the recipe's `MINIDIG_INIC_TICK_MS` 250) the unit subscribes 05/0, D1/2, 52/0 276 and D10, CD/1 and sends the CFF request within about 10 s of its first registry question (section 13.1).

Developer switches added to the host renderer for this (`hmiemu/run/vivgl.py`): the draw log's resolve lines carry source, destination and window; `HMIEMU_DEV_DRAWLOG_BYTES` (how much of a texture the log's "non-zero" figure looks at); `HMIEMU_DEV_DUMPRES=<folder>` (source surface and texture of every resolve into a texture, colour and alpha). A run's GPU stream kept with `HMIEMU_DEV_KEEPSPOOL` replays in under a second: `cat <pieces> > t.gpu3d; python3 hmiemu/run/vivrender.py t.gpu3d <out> --gpu`.

### 12.1 Picture-in-picture: settled, by comparison with the G30 High (image)

| | G30 High (`IC_HIGH-BO`) | MINI digital (`IC_MID-G3_5`, 6690 v008) |
|---|---|---|
| video input service | `Service.VideoCapture\VideoCapture.c` ("Opening Video Capture...", "Cannot init capture for the hardware layout %d!"), programs IPU1 CSI and channel 0 | **absent**: no such strings, no code that writes a CSI or channel 0 register |
| the two "video ports" | - | both are VP8 clip players on the VPU (0x0040608C; clip tables 0x0077151E = 0x10, 0x11, 0x13 .. 0x16 for port 0, 0x00771516 = zeros for port 1). Port 1 is not a camera port; the HMI wrapper only ever passes port 0 (0x0041F8CC, 0x0041F8E2) |
| HMI widgets | `PiP`, `PiPNavi`, `PiPNaviHUD`, `PiPWelcome`; `HmiNavi_GS3_PiP_Show`, `Logic_NaviHgPIP_HUD`, `HmiAppletRicDisplaySink` with the frame header checks | only `PiP` and `PiPWelcome` (the welcome clip); no `PiPNavi*`, no GS3 PiP request, no frame header reader |
| the PiP request in the statechart | driven by guiding step 3 | `TS_Navi_GuidingLevel` is a leftover: action 1383 (signal 0x138 = 1, plus a 3 s timer) hangs on internal event 7400, **which no transition raises** (the engine takes internal events only from transitions' raise lists, 0x0014C99C has no other caller); `evNavi_GS_*` have no transitions at all; nothing in the application subscribes 0x138 |
| hardware layout | data word at 0x00922000, 2 or more | a constant 3 in the code (0x004233F8) |

Forced in a run: layout patched to 2, port 1 opened with parameter 2 and switched on by hand: the unit answers video error (signal 0x137 = 0xFF) and touches no IPU capture register. So there is nothing to enable by coding, ignition state or a forced link: **this software has no head unit video input**. The head unit's pictures for this cluster come over MOST (drawing calls as above; the 52/0 CFF request `[target] 00 5E 00 B8 03` asks for 94 x 184 pictures of format 3, the format of the bitmap call C05).

### 12.2 Open after this

1. IDEmu's plugin through the bridge: carry the transmission type, send type 4 calls for FBlock 0x82 as MOST High batches (item 3 of section 11), so the real plugin draws here.
2. The answers (ResultAck) on the packet channel (taken and logged, not passed on: section 13.2).

### 12.3 The one video path the unit has: the clip player's picture on the display (run)

Asked: can a video layer be forced on instead. There is no second (video link) layer to show; the unit's only video is the VP8 clip player, and **its picture does reach the display**:

- With the welcome recipe (`HMIEMU_MINI_VIDEO=1`, `HMIEMU_MINI_LINK='?1910,+3000,171d:01,+3000,1a02:01'`, no terminal 15) the HMI is in the welcome scene while the clip plays (`Scene_Manager ... Welcome`, `WS_Wlc ... Wlc_Show`, `RM_Wlc ... RM.Welcome`, `TS_VideoControl ... VideoStart_Received`), but `TS_CS ... TransitionAnim` is in `VC_Auto_Still_and_Charge`, and the video animation `WelPiP_Anim` (internal event 2745, action 209) starts only from `TransitionAnim.init`.
- One event posted by hand before the clip starts, `evCurrSpeed_Disp_Kl_0` (puts `TS_CS` back to `init`; link `'?1910,+3000,171d:01,+30000,1a02:01'`, the event at about 22 s), and the HMI **draws the video**: 646 draws of four 336 x 144 textures of format 14 (packed YUV 4:2:2), one per decoder frame buffer, changing with the frame index (signal 0x134), as a 330 x 144 rectangle in the middle of the instrument display (rows 164 to 308). What the stand-in's start sequence should send so that `TS_CS` is in `init` by itself is not found.
- **The pictures reach the textures through the GPU's YUV 4:2:0 tiler** (found by reading the recorded GPU stream): for every decoded picture the driver loads the resolve engine's states 0x1678 = 1 (enable), 0x167C = height << 16 | width (144, 336), 0x1680 / 0x1688 / 0x1690 = the Y, U and V planes of the decoder's frame buffer (strides at 0x1684 / 0x168C / 0x1694), 0x1698 = the texture (stride 0x2A0 at 0x169C) and starts a resolve. The board model had no tiler, so the textures stayed empty; `boards/qemu/minidig.c` now carries it out (`gpu_tile420`, planar 4:2:0 into packed Y U Y V; `MINIDIG_TILELOG=1` logs each job) and both renderers decode texture formats 14 and 15 and leave a tiler job's resolve alone. **Run: the MINI logo animation plays in the instrument display** (641 tiler jobs for the 99 pictures' redraws).
- `PiP` is the HMI's video picture widget class (frame buffer list, frame index signal, size; one texture per buffer); `PiPWelcome` (method table at 0x005CB92C: buffer lists 0x135 / 0x136, frame index 0x134, 336 x 144) is the only widget built on it in this software.
- Building the board: the developer's private QEMU tree must be built in its own `build` folder; a build folder cloned from another tree keeps that tree as its source and compiles its older board file (it happened here: the folder was set aside and the tree built anew).
- **A picture from outside in the widget (run, emulation only).** `MINIDIG_VPUINPUT=<file>` (developers, `boards/qemu/minidig.c`): the video unit model delivers raw planar 4:2:0 pictures of the clip's size from that file instead of the clip's own (picture n of the clip gets picture n of the file; the file is read anew for every picture, so another program may replace it while the clip plays). With 99 pictures made from a head unit screenshot (`ffmpeg -loop 1 -i <picture> -vf scale=336:144,vflip -frames:v 99 -pix_fmt yuv420p -f rawvideo <file>`) the head unit's screen shows in the instrument display's video rectangle. **The widget draws its textures bottom-up** (the unit's own clips are stored upside down), hence the `vflip`. The clip's length still bounds it: 99 pictures, then the video ends.
- What this path can carry: clips stored in the unit's own flash (ids 0x10, 0x11, 0x13 .. 0x16 of container 6692). It has no live source, so it is not a way for a head unit's picture; for that the unit has only the MOST drawing calls.

### 12.4 The app's guidance probe on this family (run)

`probe mini-digital guidance` (the app's "Start guidance probe", also with `--direction`, `--street`, `--distance`) plays what the dev tools of section 9 play: the network master and the registry, then the terminal's
calls as 0x300 Set batches (controls.json `guidance`: `inlet` `batch`, the arrow in the double buffer 5 / 6, one Set every 0.4 s); the Kombi selection (link message 1A1D = 0x0400, `link_on`) goes through the run's
`link` port when the registry has been asked. The set-up Sets go 2 s (`settle_s`) after the unit's first registry question; the drawing goes as soon as they are out and the unit has asked for the picture format
(answered), at the latest `draw_after_s` (30 s) after the set-up.

Run without HUD coding (`HMIEMU_MINI_HUD=0`, the configuration of a car without a windscreen HUD) and the probe started together with the run: the registry question, the CFF request, and the arrow, street and
distance on the instrument display **28 s after the run's start**. With the fixed waits the probe had before (set-up 20 s after the registry question, drawing 30 s later, a Set every 1.2 s) the same run showed
them after 63 s; with the board's one-second delivery of the stand-in's messages (section 13.1) the unit mostly never asked for the picture format. With the HUD coded (the recipe's default) the probe was not
run again: at the one-second delivery the instrument display stayed as it was and `--target hud` drew nothing (signals 4 and 5 still 0x7FFF, 0xBE / 0xBF 0); unverified now.

## 13. Long polygons, a picture that stops the HMI, and drawing at once (run)

The question: the CarPlay plugin's lane pictures (issue 46 of nbtevo-carplay-advanced: a MINI F56 with this digital cluster and no windscreen HUD goes blank and restarts, "COLD" then "OK" after about 1.6 s, on the
first picture with lane arrows; the plugin's release 1.6.2 cured it). Unit 6690 version 008_000_000; the car's version is not known.

### 13.1 Making the start-up reliable

- **The stand-in's delivery rate.** The unit asks the central registry for six FBlocks at once (05.0, D1.2, 52.0, CD.1, E1.0, CA.0) and asks again every second until it has its answers. The stand-in hands the
  messages of the run's MOST port to the unit one per tick; at the board's default of one tick a second (`MINIDIG_INIC_TICK_MS` 1000) the answers came too slowly and the unit kept asking for 05.0 only, never
  subscribing 52/0 nor asking for the picture format (most tries). At 250 ms it subscribed 05/0 021F, D1/2 0430, 52/0 0276 and 0D10, CD/1 0201 and 0203 and asked 52/CFF within about 10 s, in every run since.
  The recipe now sets 250 (`MINIDIG_INIC_TICK_MS` in the environment overrides it).
- **A run that is killed can leave the NAND state half written** (`<work>/mini-digital/state/nand_q.img`): the next boot did not reach the registry within 75 s, in four tries. A fresh copy of the set-up's
  `nand_q.img` fixed it.
- The unit sends each control message three times and each packet frame five times 0.4 s apart: the stand-in's transmit status 0x20 is evidently not taken as success (unverified which code is).

### 13.2 Long messages

- A 0x300 Set on the control channel carries at most 50 data bytes, so an AddPolygon record of more than 10 points (10 + 4 x points bytes with the record header) cannot be sent there. The plugin's pictures
  have polygons of up to 40 points.
- **MOST segments are not taken.** A long Set delivered as segments (TelID 1 first, 2 middle, 3 last, TelCnt in the first data byte; `INIC_SEGMENT=50`, developers) never reached the HMI: after
  AddPolygons of 11, 13, 20 and 40 points the HMI's last-record buffer (0x008E0E98) still held the record before them and the buffer had no item.
- **The real head unit's path** (transmission type 4) ends in the same batch parser as the control channel: the packet path 0x0043E390 (FBlock 0x82, function 0x300) branches to 0x0044D252, which calls
  the parser **0x0044E802(length, data, source)** with the message's data (+0x1E) and source (+0x12); the control path 0x0044D216 calls it with the Set's data. The receive side before it is a transport with a pool
  of 0x408-byte reassembly buffers (0x0082C174), per-message state and timers (0x0043C640, 0x0043CC08); the wrapper also has 0x2F00-byte long-message buffers (0x00B49B6C, flag at +0x2F00). The unit's own packet
  frames are MOST High (the MOST High Protocol, MHP), as on the BMW 6WB and the MINI F54 ([bmw-6wb.md](bmw-6wb.md) section 8.8: port messages `PML, 05, 0C, priority, address u16, filler, length u16`,
  telegrams laid out as control messages, TelID 9 commands, TelID 8 data frames).
- **The inbound transport is MOST High (run).** With the stand-in as the head unit's end at 0x100 (`INIC_MHP=<file>`, hmiemu/run/mhp_peer.py):
  - **Answers:** the unit opens a connection to the sender named after its first answer, 82.00.203.D (CA `01 03EE 02`), and sends the HMI's answers on it as packetizer blocks (`length u16`, records
    `FktID << 4 | OpType, length u16, data`, ResultAck op D). The answers to the probe's control-channel Sets come this way too (CreateInstance 200.D with the handles, 219, 21B, 21C, 22B, 204).
  - **Batches:** a connection 82.00.300.0 from 0x100 (CA priority 1, frame size 200) is started with F2 `05 02 01 00C8 03E8` (two frames of 200 bytes a block); one block holding
    `length u16` and the records is acknowledged (FA `02 02 00`) and handed to the batch parser: its ResultAcks come on 82.00.203.D at once.
  - **One batch a connection.** A second batch on the same open connection (block sequence 1) was answered FA `00 00 01` over and over and never carried out; ending the connection with EndTx
    after each batch (`H` lines of `INIC_MHP`) and opening it again for the next works.
  - Checked with the guidance probe's start-up on the control channel and then two batches (texts, distance, ImageRemoveAll, a filled AddPolygon of **40 points** (star, 211 bytes) and of
    **36 points** (circle, 195 bytes) into the hidden buffer, SwitchVisibility): both pictures and texts showed on the instrument display, each within the ten seconds between two pictures.
  - **How large a batch may be (run).** Batches of 541, 711 and 881 bytes in two frames of 400 or 450 bytes are carried out. With the batch parser's
    limit of 1000 bytes a batch carries at most about 900 to 1000 bytes.
  - **Correction: one call can be about 60 KB.** StartConnection is `F2, frames a block, 2, priority, frame size u16, ...`: the receiver grants
    as many frames a block as its buffer takes (MhpRxTrigger 0x800FD4D0: min(buffer / frame size, 0xFFFF / frame size, 255)). The stand-in took the constant
    byte 2 for the frame count, so it cut every message into blocks of 2 frames, and the receiver handed each block on as a call of its own. With byte 1
    (`hmiemu/run/mhp_peer.py`, `INIC_MHP_FPB` caps it for tests) a whole C05 goes as one block: the 6WB grants 65 frames of 1006 bytes for C05 and drew a
    57.6 KB picture from one call; the MINI F54 HUD grants 59 and drew a 33 KB full-HUD map from one call; the MINI digital cluster grants 61 and drew 4 to
    56 KB from one call each (60 KB, 62 frames, needs a second block and is not drawn). `hudterm.py --mhp-seg <bytes>` sets the C05 size of `--mhp`.
    The text below about 2002 bytes a call describes the old stand-in.
  - **Frame size: no limit of the cluster's (corrected).** Frames of 700 and more looked refused (FA `00 00 00`, then RequestMulti), and
    this was taken for the cluster's limit. It was the board's MediaLB model: it filled both receive pages of the packet channel in one go, so a
    block header (frame 0, 21 bytes) in page 1 and its frame in page 0 were both done at once, the driver took page 0 first, dropped the frame
    without its header and acknowledged 0 frames. Small frames were hit as well, only less often (the "five taken, then nothing" below).
    `boards/qemu/minidig.c` now completes a packet-channel page only when the other one is no longer waiting for the driver (as on the bus,
    where a packet takes its time); `MINIDIG_MLB_BURST=1` restores the old behaviour. Checked: C05 calls as MOST High messages with frames of
    1006 bytes (918-byte port messages, 16 in a row, colour bands and a 240 x 144 map) are all acknowledged (FA `01 01 00`).
  - **C05 as MOST High messages (run).** Connections 82.00.C05.6 are started (F2 `88 02 02 01C2 03E8`: two frames of the 450 bytes asked for) and a block
    of a C05 segment (format 0x83, 890 bytes of picture) is acknowledged; five segments in a row were taken, then the cluster acknowledged nothing more and sent
    RequestMulti (`FF 01`) four times. Cause: the board's MediaLB model, not pacing and not a size limit (see "Frame size" above; fixed).
    Whether the instrument display shows a junction-view picture at all is not known (nothing changed in the cluster picture).
  Run (developer switches; the batch file has a line `<board time us> H <records hex>` per batch, the records as `minidig_batch.py` packs them; about 270 s):

        HMIEMU_MINI_HUD=0 INIC_MHP=<file> INIC_MHP_FS=200 hmiemu run mini-digital
        hmiemu probe mini-digital guidance --street Teststrasse --distance 250

- **Developer inlet: `hmiemu/dev/minidig_batchcall.py`.** It stops the unit in the wrapper's loop (0x0041E308), writes a batch into a long-message buffer, calls the parser with the head unit's address and puts every
  register back: the HMI then takes the records as from any Set. With it the plugin's whole pictures (up to about 1000 bytes, polygons of 40 points) draw correctly. It writes memory, so it is analysis only.
  The batch must be written while the wrapper's address space is the current one (stopped in its loop): written at an arbitrary stop it can land in another process.

### 13.3 The picture that stops the HMI

**A filled polygon (AddPolygon kind 3) stops the HMI for good when its first point lies inside a vertical edge that the ring runs upward (towards smaller y), the ring runs clockwise on the screen (y down),
and the corners at its last point and at its second point are both convex.** Found with own test polygons through the developer inlet, one per picture, the unit checked after each:

| test polygon (instrument display coordinates, picture buffer 5 / 6) | first point | result |
|---|---|---|
| square (40,20) (60,20) (80,20) (80,60) (40,60) | corner; point on a line at index 1 | draws |
| square (40,20) (80,20) (80,60) (40,60) (40,40) | point on a line at the last index | draws |
| square (60,20) (80,20) (80,60) (40,60) (40,20), also the mirror image | inside a horizontal edge | draws |
| diamond (50,30) (60,20) (80,40) (60,60) (40,40) | inside a diagonal edge | draws |
| square (80,40) (80,60) (40,60) (40,20) (80,20); and (40,40) (40,60) (80,60) (80,20) (40,20) | inside a vertical edge run downward | draws |
| square (80,40) (80,20) (40,20) (40,60) (80,60) (counter-clockwise) | inside a vertical edge run upward | draws |
| **square (40,40) (40,20) (80,20) (80,60) (40,60)** (clockwise) | **inside a vertical edge run upward** | **stops** |
| **L shape (40,40) (40,20) (55,20) (55,45) (80,45) (80,60) (40,60)** | **the same** | **stops** |
| the same rings as closed or open outlines (kind 2) | the same | draws |
| up arrow (50,45) (50,30) (45,30) (60,15) (75,30) (70,30) (70,60) (50,60) | inside an upward vertical edge; concave corner at the second point | draws |
| (50,45) (50,20) (80,20) (80,60) (40,60) (40,50) (50,50) | inside an upward vertical edge; concave corner at the last point | draws |
| the plugin's small lane arrows that start this way (concave corner at the second point; four shapes) | the same | draw |

- **What stops:** the picture is never shown, the HMI never draws again (a speed change on the link, shown before, is not shown after), the MOST wrapper's task no longer reaches its loop 0x0041E308 (so no
  further call is taken), the HMI's queue dispatcher 0x00140958 and AddPolygon handler 0x0013B204 are not reached, and the processor is idle (kernel idle loop 0x403168A6 / 0x403C84C0): a task waits for
  ever, nothing spins. No exception of a user task was seen at that moment (`-d int`). Which task holds what is not known.
- **Why the car restarts (not verified):** the kernel arms the watchdog WDOG1 with 1.5 s; in the emulation nothing serves it and its action is off ([mini-digital.md](mini-digital.md) section on the
  watchdog). A stopped HMI on the real unit would let it expire, which fits the restart about 1.6 s after the picture. To verify: find the watchdog's server on the real unit, or run with the watchdog's reset on.
- **The plugin's pictures** (the bench's IMG-1210 .. 1260, every AddPolygon as the plugin's own code sends it, replayed whole through the developer inlet):

| plugin version, mode | polygons with the trigger | first picture with it | run |
|---|---|---|---|
| 1.5.9 (the bench's pictures), MINI and with the 6WB outlines | 16 of 314 (one shape: the turn arrow, in 16 pictures) | IMG-1221 | 1218, 1219, 1220 draw; **1221 stops** (whole picture, and its turn arrow alone); every other polygon of 1210 .. 1260 (612 with the outlines) draws |
| 1.5.0, MINI | 16 of 813 (one shape: its turn arrow) | IMG-1221 | 1218 .. 1220 draw; **1221 stops**, its turn arrow alone too; the other 791 polygons of 1210 .. 1260 draw |
| 1.5.0, its 6WB layout (handles 0x1F / 0x20 on a 6WB; replayed into buffers 5 / 6, in the 6WB plane's coordinates, partly outside this unit's buffer) | 0 | - | all 1628 polygons of 1210 .. 1260 draw |
| 1.6.2, MINI and MINI with the 6WB outlines | 0 | - | all 51 draw, pictures 1.5 s and about 1.1 s apart |
| 1.5.0 with points on a line dropped | 0 | - | all 51 draw |

  1.6.2 removes points that lie on the line of their neighbours; in IMG-1221 that drops exactly the turn arrow's first point, which sat inside its upward left edge. A point on a line elsewhere, or a
  horizontal edge at the start, is harmless, which is why earlier pictures with such points drew. Dropping all points that lie on the line of their neighbours removes the condition whatever the
  corners are, so it is the safe fix on the sender's side.

### 13.4 Drawing at once

What the unit needs before the HUD terminal's pictures show on the instrument display (each found in a run): the navigation's FBlock 52/0 in the central registry (the unit subscribes its 0276 and 0D10), the
Kombi selection "navigation" (link message 1A1D = 0x0400, with coding byte 40 bit 0), the answer to its picture-format request 52/CFF (then 0x27A = 1), and after that a SetVisibility of the frame (0x283 = 1:
the navigation scene opens). Pictures then show within about two seconds of their SwitchVisibility. The app's probe does this in that order (section 12.4) and shows the guidance 28 s after the run's start.
Untested: the same with the HUD coded; the head unit's real path (IDEmu and the plugin through the bridge) for pictures with long polygons, which can now use the MOST High batches of 13.2.
