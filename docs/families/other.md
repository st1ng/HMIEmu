# Units seen in the data that HMIEmu does not run yet

This file lists every cluster or head-up display (HUD) unit family that was looked at but is not a family of HMIEmu (no folder under `hmiemu/families/`,
`scan` reports `"id":null,"support":"none"` for them), with what is known. Unit ids are the software-flash container numbers
(`swfl_0000xxxx`) as found in the PSdZ data; see [../PSDZ.md](../PSDZ.md). "KSS" and "GSS" are the unit descriptions' names for the
function-processor and graphics-processor software.

## Overview

| logistic name | cars | processors | units | what was done |
|---|---|---|---|---|
| `KOMBI-L6BO` ("IK High") | F01 / F10 era | FR plus MIPS / VxWorks, like the 6WB | `03c1`, `0413` / `03c2`, `03c4`, `03c3` | moved to the family `bmw-6wb`, variant "l6" ([bmw-6wb.md](bmw-6wb.md) section 13): draws the 960 x 160 display; `KOMBI-RRBO01` (units 071c, 071a, 071d, 071b, 0719) also moved to `bmw-6wb`, variant "rr" ([bmw-6wb.md](bmw-6wb.md) section 14) |
| `HUD-03` | F07, F10, F11, F12, F13, F25 (separate HUD control unit) | Fujitsu FR only | `swfl_00000705` (version 179_073_000) | family `hud-03` ([hud-03.md](hud-03.md)) |
| `KOMBI-CT_B_01` (F2x/F3x basic) | F2x, F3x | one Fujitsu FR (MB91460 class), external flash | `12e6`..`12e9` / `12eb`..`12ee` | FR runs, CAN alive; display path not found (section 8) |
| `KOMBI-MINI_B` | MINI F54..F60 basic cluster | one FR81S-class processor | `23c0` .. `23c4`, boot loader `23bf` | now a family: [mini-f5x-basic.md](mini-f5x-basic.md) |
| `KOMBI-NSI_B_01` | I01 (BMW i3) basic cluster, Nippon Seiki | one MB91460-class FR processor, external flash | `23b0` / `23b1`, `23b2`, `23b3` / `23b4`, boot loader `237a` | now a family: [bmw-nsi-basic.md](bmw-nsi-basic.md) |
| `KOMBI-CT_M_RD1` ("Mid Redesign") | 2018 | Cortex-M4 and Cortex-A5 on one chip | `3c4c`..`3c50` | family `ct-halo`: [ct-halo.md](ct-halo.md) |
| UKL redesign cluster (`KOMBI-CT_B_RD1`) | UKL cars | the same "Halo" chip | `3c43`..`3c47` | family `ct-halo`: [ct-halo.md](ct-halo.md) |
| `IC_BASIS-CT` ("I-Kombi Gen4 Basis") | G-series basic cluster | the same "Halo" chip | `410b`..`410f` | family `ct-halo`: [ct-halo.md](ct-halo.md) (SOME/IP ids in section 4) |
| `KOMBI-JCI_B_01` | F25 (X3) / F2x basic cluster of Johnson Controls | one MB91460-class FR processor | `0e4e` .. `0e52`, JP: `10b3` .. `10b5` | now a family: [bmw-jci-basic.md](bmw-jci-basic.md) |
| `IC_HIGH-BO_G4_1` ("Kombi High 12,3\"") | G-series 2019 on | Traveo-class MCU and Intel Atom (Broxton) | `5c5a`, `5c58`, `5c57`, `5c59`, `5ea5`, `5c56` | unpacked and triaged (section 5) |
| `IC_G5-BOX` ("IC Box HIGH with HUD") | G20 and others | | `84ec`, `a1b4`, `a1ff`, `a200` | named only |
| E-series clusters | E-series | | | not in the data (section 7) |

## 1. `HUD-03`

Now the family `hud-03`: see [hud-03.md](hud-03.md).

## 2. `KOMBI-CT_M_RD1` and the UKL redesign cluster

Now the family `ct-halo`: see [ct-halo.md](ct-halo.md) (units, chip, what starts, what is open). `KOMBI-CT_B_RD1` (units `3c43`..`3c47`, the UKL redesign cluster) is the same code
layout on the same chip.

## 4. `IC_BASIS-CT` ("I-Kombi Gen4 Basis")

Also family `ct-halo` (units `410b`..`410f`, the same chip and code layout; see [ct-halo.md](ct-halo.md)). What is recorded here is only what the family document does not repeat: its
unit `410c` (version 003_021_008 in the triage; 003_033_004 is the newest) has no Candera in its strings and 583 named HMI events. SOME/IP: stubs for KombiInterface_2,
ConsumptionHistory, RICServiceGuidance and RICServiceList; only the ids stored into message headers the cluster builds itself were found (older generator): B006 (header id 0002), B00A
(0001..0006), B00E (0002), B011 (0001..0003). No IPsec strings.

## 5. `IC_HIGH-BO_G4_1` ("Kombi High 12,3\"", 2019 on)

Version 160_002_002, 322 MB unpacked. The units' segments span gigabytes of address space; the unpacker must be run in parts mode (each run of adjoining segments as its own
file; without it the tool refuses above 512 MB):

| unit | segments | what it is |
|---|---|---|
| `5c5a` (and boot loader `5ea5`) | 0x01A00000..0x01BFFFFF | function processor: the Traveo-class MCU again (the same flash range as the MINI digital cluster's), strings "GSS: IF_SR_ZBOSCH_..." |
| `5c58` (and `5c56`) | 0x00040000..0x0005FFFF, 0xD2000000..0xD5FFFFFF (64 MB) | graphics unit system: container "ipk.", INTEGRITY 11 **for Intel Broxton** (`OSIntegrity11_IntelBroxton`, build tree `bosch-35up-gen41`) |
| `5c57` | 0x00060000..0x0007FFFF, 0xDA000000..0xE5B0FFFF (187 MB) | graphics unit application and assets: GLSL shaders, `[RamsesVersion:19.0.0]` (the RAMSES renderer) |
| `5c59` | 0x00080000..0x0009FFFF, 0xEA000000..0xEA01FFFF | a 64-bit ELF |

This generation's graphics processor is an **x86-64 Intel Atom (Apollo Lake / Broxton)**, not an i.MX6: none of the `minidig` board applies to it. Its function processor could run on the
`minikss` board. Nothing of it has been run.

## 6. `IC_B-G4_5` ("GEN4.5 Basis")

Now the family `g-basis-g45`: see [g-basis-g45.md](g-basis-g45.md) (units, image layout, what boots). Its SOME/IP services and IPsec policy are in
[../SOMEIP.md](../SOMEIP.md).

## 7. `KOMBI-JCI01`

IK Mid JCI: graphics unit 0766 (ARM, INTEGRITY, load address 0x281E0000) starts with the same bytes as unit 2376 of `bmw-i8`, so it is probably the same kernel family on the Emerald SoC; the `emerald` QEMU board ([bmw-i8.md](bmw-i8.md), section 5) is written to be reused for it. Not run.

## 8. Not in the data

- **E-series**: PSdZ data covers F, G and I series only. E-series flash data is the older SP-Daten (files of type `.0PA` and `.0DA` per ECU family), which is part of neither
  ISTA_Standalone 4.39.20 nor either PSdZData set that was available.
- **MINI 6WB**: no MINI cluster with the 6WB hardware is in either data set (the F056 series lists MINI_B, MINI_M and the Continental / JCI units).
- **IC_G5-BOX**: listed in the S15A database for other cars; no files were taken out. (`IC_RR-BO` runs: see [rr-bo.md](rr-bo.md); the Supra's `IC_MID-BO_G4`: [supra-mid.md](supra-mid.md).)

## 8. `KOMBI-CT_B_01`: the F2x/F3x basic cluster (round 2)

Variants `KOMBI-F3X_LL_B5` (units `12e5`..`12e9`) and `KOMBI-F3XCLL_B5_F_U` (`12ea`..`12ee`; the extra data is probably Asian fonts and texts: same 195 image names,
14 MB instead of 2 MB). One processor only: a Fujitsu FR of the MB91460 family (SWE generator target "MB91460", the same register layout, boot ROM call at 0xBF60, CAN at
0xC000 vector 48, delayed interrupt 63 by DICR 0x38 - not an FR81S). No ARM and no graphics unit among the units. The image names (day/night "mask" and "black" layers, blue / grey / yellow
variants) say the display shows coloured graphics; the chip that drives it is not identified.

| unit | role | address |
|---|---|---|
| `12e6` / `12eb` | FR application and tables | 0x40000..0xDFFFF, 0x120000..0x13FFFF (0x120000.. holds tables read by the code) |
| `12e8` / `12ed` | check-control text functions | 0x140000 (16 KB; only 0x143800..0x143C9D is code, the rest is a fill byte) |
| `12e7` / `12ec` | texts of many languages | 0x01000000 (2 MB) |
| `12e9` / `12ee` | HMI resources: image names (195 images), fonts, blit modes, widget records, event tables | 0x01200000 (2 MB / 14 MB) |

**External memory.** The firmware sets chip-select area 0 (ASR0 = 0x0100) over the whole flash window: ACR0 size code 6 (4 MB) in the LL_B5 build, 8 (16 MB) in the CLL
build. Units 12e7/12e9 are parallel flash on the FR's external bus, read by the CPU. Nothing is ever written to the window.

**Run** (C runner `frrun`; recipe kept in the lab, not yet a family): `HUD_EXT=1000000:<12e7 file>,1200000:<12e9 file>`, `HUD_ROM=bf00-c000`, `HUD_DMA=142`,
`HUD_SPI=58:14:04:202015:2`, `HUD_SPI_TX=1`, `HUD_ADC=0=200`, CAN feed with 510, 12F, 1A1. 1.5 billion ticks take about 20 s.

**Findings of round 2 (all in frrun, switches below):**
- The frcore alignment fix (low address bits dropped) changed nothing here: no unaligned access in this firmware.
- **Serial-memory gate = our status bit.** The driver of USART channel 3 (registers from 0x58) waits after its last byte for the bus-idle flag in ECCR. `BTSTL #1` / `BANDL` take a
  MASK, not a bit number: the test is mask 1 = bit 0 (TBI, transmit bus idle), not bit 1. With only bit 1 set every transfer ended with error 0x10 after 1000 polls and the
  read data phase never started. frrun HUD_SPI_TX now sets ECCR bits 0 and 1. Result: reads return data, the write sequence (WREN 06, write 02, status 05 = 02) runs. (Other
  families' notes that say "ECCR bit 1" probably mean the same trap; l6bo's polled driver tests bit 0.)
- **A/D converter**: ADCS 0x1A4 (STRT bit 1, INTE bit 5, INT bit 6), start channel 0x1AA, result 0x1A6/7. The unit uses it twice: a polled routine (0x40908) and an
  interrupt routine (vector 134, handler calls 0x4085E) that fills the raw array 0x289A8. Without a model the polled wait timed out (supply = 0). frrun HUD_ADC=<ch>=<hex>,..
  answers at once and raises vector 134 when INTE is set. The supply value does not change anything else seen so far (checked 8 combinations).
- **Power-mode engine (0x4D900..0x4E400)**: 19 components (bit per component in the word at 0x28F34 = requested, 0x28F38/3C/40 derived, dependencies 0x121848/0x121894, start
  sequences as 4 tables of 19 pointers at 0x121718, 0x121764, 0x1217B0, 0x1217FC, task ids 0x10 + component at 0x1216CC). 28 request ids (function 0x4D9A2, map
  0x12192C) select the component. Components that come up: 2, 11, 12, 13, 15, 16, 17. **Component 4 (display on: sequence 0x4E6F2 sets the device-enable flag 0x2A760 and calls
  the device layer) is never requested**; its requesters are request ids 8 and 9 (sites 0x431B0 in the cyclic task 0x430D8, which the task table 0x121394.. only enables once
  components 2, 3, 4, 12, 16 are up, and 0xC3426 in the task at 0xC33EA). Forcing the request (poke bit 4 into 0x28F34) runs the display-on sequence and the device layer
  (0xCE8DC job layer, 0xCEA38, 0xCEE00, 0xCEF5C), 2100 new halfwords of code.
- **0x7200..0x73FF is the job unit of the JCI note** (channel c: status 0x7220+2c, mode 0x7250+2c, tag 0x7251+2c, address 0x7270+4c, data 0x72B0+4c, start = channel number
  written to 0x7200; event FIFO 0x72F2/0x72F8/0x72FC on vector 76). ct-b-01 uses it from the device layer at 0xCE000..0xD0F00. Stand-in `HUD_U72*` (ported from the JCI branch)
  is in frrun. No job is ever started: the job layer (0xCE8DC) needs the channel state word 0x2F72C[ch] = 2 (device ready); init leaves it at 1 and the event handler 0xD0964
  (called per event, reads 0x7209 bit 0 and the word 0x7208) is what sets 2. With HUD_U72_EVT=30:0:1:500000 the handler runs but the state stays 1: what 0x7208/0x7209
  must show (a device "ready" handshake) is the open question - same place the JCI branch is working on.
- The 3000-read inversion heuristic is switched off for the data flash 0x14D000..0x14DFFF (it flipped data read there) and for the 0x7200 block when HUD_U72 is set.

**Round 3 (display-on chain and the job unit):**
- **Second FR trap: `LSL2 #n` / `LSR2 #n` shift by n + 16** (the compiler's sign tests read `lsl2 2,r0` + `bp`: bit 13, not bit 29).
- The OS: task table at 0x122434 (three pointers per task id; the middle one is the event handler, called with an event code; the display power sequencer 0x4F9B0 is the
  handler of task 0x14 = component 4 and it runs, stepping the supply-enable ports 0xE / 0xF). Events are queued by 0x978AA (codes 0x80..0xFF) and are all posted by the HMI
  layer (code 0x83000..0xA7000) - not one posting site is ever reached. The handler at 0xC33EA (which would request component 4, request id 9) waits for event 0x8A, whose only
  poster is a module at 0x8D7A2..0x8DEFF that nothing references (dead in this variant or entered through a table not found). So the honest request chain for the display
  could not be traced to a CAN signal or a port; the engine's own requests that do run (ids 1, 3, 5, 6, 7, 14..18, 22, 25, 26) never include 8 or 9.
- Component request word 0x28F34 is persistent; poking bit 4 each tick (`HUD_POKE=@20000000,28f37=14`, dev only) starts the display-on sequence 0x4E6F2 and the device layer.
- **Job unit handshake found.** The unit's event handler (0xD0964, per event on vector 76) turns the channel state 1 into 2 when the word at 0x7208 has its bit 13 set (the byte
  0x720A bit 5; 0x7209 bit 0 is the other, "link request" path) - `HUD_U72_B29=1` (name historic) models it. The job end is an interrupt too: vector 80 (ISR 0xC58DA calls
  0xCF7EE) reads the pending word 0x7240 (bit 31 - channel), clears the channel's done bits in 0x7220+2c and copies read data from 0x72B0+4c to the caller; `HUD_U72_IRQ=1`
  sets the bit and raises vector 80 for every finished job. With HUD_ADC, HUD_U72, _IRQ, _B29, _RES=1, _AUTOCLR=47010,11004, _MAP=47010=0,11004=0, _EVT=30:0:1:500000 and the
  component poke, the device layer runs jobs: status word 0x11004 (reads 0), 0xA4000, 0x15000 (reads 1), write 0x2A058 = 5, then 0x60000, 0x10000 (read 1), then a poll of 0xA0050
  every 10 ms. With 0xFF in the device storage space (0xA0000 and up) the poll goes on to 0xA7FF8 and stops; with 0 there it polls 0xA0050 for ever; with 1 it reads
  0xA7FF8 and stops. This is the device's own stored-data check (the same shape as the JCI branch's data-flash block check); what the device holds there is unknown. No frame
  or layer data has been written to the device yet, so no picture can be reconstructed.
- Open: contents of the device storage the driver checks (0xA0050 / 0xA7FF8: signature words?), the source of component 4's request, the display controller identity.

**Run switches added (frrun, developer):** HUD_ADC, HUD_U72 (+_RES, _MAP, _AUTOCLR, _LOG, _EVT, _VEC), HUD_WATCH=<addr>,.. (prints changes of those words, HUD_WATCH_EVERY=<ticks>),
HUD_COVER_MAP=<file> (executed halfwords, one byte each; HUD_COVER=<file> is the text form with the first tick of each address), HUD_SPILOG=1 (every byte of the serial memory), HUD_CAN_OBJECTS=1 (list of the CAN message objects at the end), HUD_U72_IRQ, HUD_U72_B29, HUD_U72_HI=<hex> (device words from 0xA0000 up, default FFFFFFFF).

**Still open:** the real source of the display requests 8 / 9 (a component-4 request cannot start from the task that is enabled only after it); the device-ready handshake
of the job unit; the identity of the display controller; the 12e9 record format. Without the display-on path no draw call was reached, so there is no picture and no
needle drive yet (the output registers of the PWM / stepper block do not change with speed).
