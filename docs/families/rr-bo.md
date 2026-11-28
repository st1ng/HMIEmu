# Family `rr-bo`: Rolls-Royce G-series cluster (IC_RR-BO), the IC High platform

This unit is the same hardware platform as [g30-high.md](g30-high.md) with another instrument-cluster application. Both
processors run the real firmware on the same two QEMU boards, joined by the same link, and the firmware draws the 1920 x 720 instrument
display (three dials) and the 800 x 480 head-up display (HUD) picture. Read g30-high.md first for everything that is not different; this
document records only the differences and what was seen. Terms are explained there.

## 1. What the unit is

Logistic name `IC_RR-BO` (Bosch; cars RR11, RR12, RR21, RR22, RR31). Variants in the PSdZ data: `IC_RR11_LL` (aliases of the same units: `RR11_RL`) and
`IC_RR11_LL_T` (`RR11_RL_T`). The units are the same four numbers in both, in different versions:

| role | unit | versions | what it corresponds to in g30-high |
|---|---|---|---|
| function processor (flash 0x01000000, 1.5 MB) | `swfl_000051d6` | 008_000_000, 007_003_001, 006_004_000 | `3313`: same size, same layout of the start |
| graphics processor: application and kernel (NOR from flash 0xDC320000, boot container at 0xDC580000) | `51d7` | same | `3314` |
| asset libraries in NOR (0xDC340000 and 0xDC500000) | `51d8` | same | `3315` |
| the NAND content (flash 0xD9820000 on, "GSS_HMI_NAND"; tail 0xDC360000 in NOR) | `51d9` | same | `3316` |
| boot loaders | `51d4`, `51d5` | 004_000_000 and older | `161b`, `1975` |

The database also names versions 007_003_001 (and 006_004_000 for the `_T` variant) and the boot loaders `51d4` and `51d5`, but **only version 008_000_000 of 51d6..51d9 is present as files in
PSdZData 4.59.40**; that one was set up and run. The set-up refuses other versions (the NAND tool needs the places of three routines of the application, section 3).

## 2. Same platform as g30-high: what was compared

- **Function processor**: Cortex-R5 FCR4-class microcontroller, flash at 0x01000000, same start layout, the same peripherals as the `minikss` board needs;
  it starts and sends its CAN messages unchanged on the board (cluster messages 19D, 373, 416, 35C, 35E, 360, 560, 5E0, **and in addition 1C0, 2F8, 364, 371**).
  The link time-out constant (a 10 ms packet time-out set to 60 ms for the emulation) is found by the same shape.
- **Graphics processor**: i.MX6, INTEGRITY, Vivante GPU. The boot container (magic "NORboot", 16 sections, the kernel at 0x40800000 and address spaces at 0x49480000 ..
  0x4A5E0000) unpacks with the g30-high tool, and **both patches are found by pattern** (cache level check, second "PNOR-Flash" region). The kernel console and
  the boot modules are the same ("RawNAND", "GALcore 4.6.9", TCP/IP with VLAN tag 0x49 and 160.48.199.96).
- **NOR and NAND layout**: the NOR chip base is 0xDC000000 = physical 0x08000000 here too; 51d7 is 30,277,632 bytes like 3314 and its tail (the asset library
  at 0xDD480000) lies at the same place. The NAND is the Spansion chip of g30-high; the file system (ENBD) accepts the file table written by the same tool.
- **Link**: SPI 4 / ECSPI5, the same pins and handshakes: "Sending IPC_COM_READY" repeats until the function processor answers, then "KSS status received".
- **HMI**: Candera 2.9.5.0, **HMI version 5.6.6** (g30-high: 4.11.10). Display set-up for 1920 x 720 and 800 x 480 as in g30-high.

Differences:

| | g30-high | rr-bo |
|---|---|---|
| NAND content | five libraries (15, 6.7, 6.3, 4.1, 6.1 MB), 302 blocks | **one** library of 6.4 MB (50 blocks, ENBD lists "Id:0x40, Size:6553600"); the rest of the unit is erased |
| asset library at the end of the NOR | | present, 6.1 MB |
| coding block | 0x58B bytes in 12 areas, area table at 0x0112A528 | **0x5D3 bytes in 12 areas** (offsets 0, 0x90, 0x18C, 0x20C, 0x25C, 0x324, 0x3A4, 0x3D4, 0x414, 0x494, 0x534, 0x53B), area table at **0x0112D880**, default block at 0x0112D8AC |
| coding stamp | at block + 0x584 | at block + **0x5CC** (the "size of the coded part" word that precedes the table gives it: 0x584 / 0x5CC) |
| "HUD installed", "HUD navigation in the HUD" | area 0 byte 0x59 / 0x31, bit 2 | the same bytes and bits (area 0 is longer, at its end) |
| routines the NAND tool borrows from the application (Hamming, BCH, CRC) | 0x1B1FB8, 0x1B1F6E, 0x1B5054 | **0x1B23B0, 0x1B2366, 0x1B544C** (linked at file offset + 0x10000 as before) |
| tail of the NAND unit in NOR | flash 0xDC370000 (image offset 0x2B50000) | flash **0xDC360000** (image offset 0x2B40000) |
| picture | one dial and a driver display | three dials (see section 5) |

The HUD display module's and the projector's stand-in memories are made by the same tools (they find the routines they read by shape) and pass the firmware's checks:
the HUD switches on and draws.

## 3. Set-up

`python3 -m hmiemu setup rr-bo --psdz <folder>` (recipe in `hmiemu/families/rr_bo/recipe.py`). It makes in `<work>/rr-bo`: the four unit images, the boot RAM image, the NAND image with
unit 51d9 as the firmware's file 0x40 and its file table, the NOR image, the boot stub (clock values, hardware layout 2) and the function processor's image with the coding stand-in and
the link time-out. It reuses the g30-high tools: `g30high_nand.py` takes `--assets`, `--libs` and `--routines` for this variant. The coding block, its size and the stamp are found by shape
(`find_coding`): the stamp constant of seven 0xFF, three zero bytes, the size of the coded part, a second size, six zero bytes and then the twelve ascending area offsets starting at 0.

Coding as in g30-high section 7.5: the default block holds an all-0xFF stamp (never coded); the set-up writes seven characters of its own into it and sets "HUD installed" and
"navigation in the HUD"; a sender makes the unit "coded" with the same characters in CAN message 380 (the `vehicle_number_380` control). The unit's real storage is not known.
Without the stamp the check-control line reads the "Instrument cluster." text of a never-coded unit (g30-high doc); with it, "Range --- km. Please refuel." (seen), later
"Service indicator not available." was seen in one run at start-up (state of the HMI's own start, not investigated).

## 4. Run

`HMIEMU_QEMU=<qemu with the boards> python3 -m hmiemu run rr-bo` (the work folder's `rr-bo/out/cluster.png` and `hud.png` are the pictures), then feed CAN with `probe`: ignition (03C and 510),
`speed`, `rpm`, and the vehicle number. Same ports as g30-high (power, CAN, SOME/IP, video). About 50 seconds after the first CAN frame the first picture is there.
The QEMU binary must be built from the current `boards/qemu` (the live video input of the board, `MINIDIG_CAPLIVE`, is needed: the older binary stops with "cannot read the video input file").

## 5. What was seen

- Console: boot, ENBD with one file, "KSS status received" after several retries, the three display sets (cluster, HUD), "PROC - Notify KSS to turn the display on", coding data size 260.
- **Cluster picture**: three dials of the RR design: a left dial 0..100 with "READY" (a power reserve meter, not a rev counter: the engine speed sent on CAN 0F3 did not move it; unverified),
  the speedometer 0..260 km/h with a needle that follows CAN 1A1 (60 and 100 km/h tried), a right dial with F / H and E / C (fuel level and temperature, needles at the end positions without
  values), trip and total distance (the total "999999" is the placeholder), outside temperature, a clock "--:--". Check-control line as above.
- **HUD picture**: speed with unit ("101 km/h" for 100 on CAN), a fuel warning symbol and the text "Range --- km. Please refuel.".
- SOME/IP guidance (`probe rr-bo guidance`, a right turn into one street at 1.4 km): the HUD draws the street, an arrow and the distance. The instrument display draws none: this HMI's statechart has
  no guidance panel of the instrument display (g30-high.md, section 7.6; the switch `HMIEMU_DEV_NAVI_BOTH` is refused here). Not tried: picture-in-picture video (same services as g30-high expected; the HMI version differs), driving the other dials, the warning lamps.

## 6. Renderer: two faults found here

Both are in the shared renderer (`vivrender.py`, `vivgl.py`) and apply to every family:

- **Branch targets of the pixel shader are relative to its start.** A pixel program placed at instruction 484 branches to 4, 23 and so on; reading these as absolute numbers looked like a
  backward branch (a loop) and the renderer stopped ("backward branch at 484 (loop) not supported"), so no picture was drawn. A target smaller than the program's start now counts from the start
  (a vertex program starts at 0, where the two readings agree). Rolls-Royce uses such a pixel program for its first (background) draw.
- **Depth clamping.** The host GPU path clipped the dial meshes at the near and far planes of the clip volume, so only the flat text and icon quads were visible (needles, rings and
  the central badge missing); the software renderer, which does not clip depth, drew them. The host path now enables depth clamping.

Developer helpers (never used by the app): `HMIEMU_DEV_KEEPSPOOL=<folder>` moves the recorded GPU stream's pieces there instead of deleting them (concatenated, they replay offline with
`vivrender.py <file> <out> --gpu --flip`, two seconds); `HMIEMU_DEV_DRAWLOG=<file>` writes a line per draw (target, primitive, shader range, textures); the renderer's notes go to `run/render_notes.txt`.

## 7. Open

- Older versions (007_003_001, and 006_004_000 of the `_T` variant) are not in the folder, so the `_T` variant cannot be set up from it; their NAND routines' places and coding block shape are unchecked.
- The other dials and lamps; the power reserve signal; the clock; guidance and picture-in-picture; whether the one NAND library is all the HMI wants (no "AssetLoader" error was seen on the console, the dial art is drawn).
- The unit's real storage (coding EEPROM) is not known, as for g30-high.
