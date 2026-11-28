# hud-03: the separate head-up display control unit of the F07, F10, F11, F12, F13 and F25

**The picture in the app.** The unit's own firmware has no picture input (section 7), so the app shows what the unit shows in the car: its cluster's HUD content. `setup hud-03` also sets up the
companion family `bmw-f3x-6wa` (the 6WA cluster, default variant, `recipe.COMPANION`), and `run hud-03` starts that cluster as a second run beside the unit (`<work>/hud-03/run/cluster.txt` is its
error output), hands every CAN frame it receives on to it, and emits the cluster's HUD pictures as its own `hud` frames (512 x 128). That cluster has no MOST interface, so this family has no guidance
(a family whose companion has a MOST port announces it as its own: `Hud03Run.poll_companion`).

The unit has **one processor, a Fujitsu FR (MB91460 class)**, and **draws no picture itself**: in the car the cluster renders the head-up display (HUD) picture and sends it
to this unit, which shows it and looks after brightness, mirror position and diagnosis (inferred from the two images; section 7 says what the firmware does and does not configure for
the picture). The family is run on the C FR runner (`hmiemu/run/fr/frrun.c`) alone; there is no second processor and no `frame` event. What can be seen of the unit is **what its outputs
do** (section 5) and **what it sends and answers on the CAN bus** (sections 4 and 6). Vocabulary: a *half step* is one change of a stepper motor's four coil lines to the next pattern
of the eight-pattern ring; *PPG* is the MB91460's programmable pulse generator (a pulse-width output); the *data flash* is the part of the processor's flash memory that holds data, not code.

## 1. Units and variants

| logistic name | cars | units |
|---|---|---|
| `HUD-03-HUD-F07_LL` | F07 | application `swfl_00000705`, boot loader `btld_00000704` |
| `HUD-03-HUD-F12_F13_LL_FC` (also `_RL_FC`) | F12, F13 | the same |
| `HUD-03-HUD-F25_LL` (also `_RL`) | F25 | the same |

All variants use the same software units: the newest version in the PSdZ data is `179_073_000` (older ones, `172_065_000` and `172_070_000`, are listed but not in the folder). The
variants (left- or right-hand drive, the car) therefore differ in coding and stored data, not in code; the coding description (CAFD) of the unit was not found and not read (section 3).
The unit's diagnostic address is 0x3D. The unit text names the supplier of the application as "Nippon Seiki"; its software signature is RSA with MD5 over two segments.

Unit 0705 unpacks (`swfl_unpack.py`) to one raw image of 512 KB, **big-endian FR code loaded at 0x40000** (0x40000 to 0xBFFFF): 256 vectors in the first 0x400 bytes (the reset vector
is the last one), code from 0x40400, so the entry is 0x40400. The set-up step does just that (`0705.bin`). Unit 0704 (the boot loader) was not looked at and is not needed to run the application.

## 2. Memory map and devices (as the firmware uses them)

| address | what | modelled in `frrun.c` |
|---|---|---|
| 0x28000..0x2CFFF and on | RAM (the application's variables are at 0x28000..0x2BFFF) | plain memory |
| 0x0..0x1D | port data registers (port 0x0F is the EEPROM, 0x19 the stepper motor, 0x1A, 0x09, 0x17, 0x0E, 0x12 are read as inputs) | plain memory; writes logged |
| 0x30..0x38 | external interrupt request registers, the delayed-interrupt register DICR (0x38; a 1 requests vector 63, the kernel's task switch) | delayed interrupt modelled |
| 0x100..0x14F | PPG (pulse-width) registers; three channels are used (section 5.1) | plain memory; writes logged |
| 0x180..0x1AB | A/D converter: ADCS1 0x1A4 (bit 1 start, bit 5 end-interrupt enable, bit 6 end flag), ADCR 0x1A6/0x1A7, channel byte 0x1AA; end interrupt vector 134 | modelled (`HUD_ADC`) |
| 0x1B0..0x1D7 | reload timers (their interrupts come at fixed periods in the runner: vectors 32, 34, 35) | periods only |
| 0x440..0x47B | interrupt level registers, one for two vectors (0x440 + (vector - 16) / 2) | as the FR core's controller |
| 0x480..0x4C7 | clock and watchdog | plain memory |
| 0x7000 | flash control (written near 0x7002..0x7005 at start-up) | plain memory |
| 0xC000 | Bosch C_CAN, vector 48 (found by its handler touching 0xC000), 32 message objects | modelled (as in the other FR families) |
| 0xD40..0xF3F | port function registers | plain memory |
| 0x148000..0x14FFFF | **data flash** (section 3.2): read by the diagnosis and by the variant logic; blank is 0xFF | memory, blank (0xFF) unless `dataflash.bin` exists |

An unmodelled register reads back what was written. The runner's rule that a byte polled 3000 times without a write is inverted for the next 3000 reads (a way past unknown status waits)
does not apply to the data flash (it would flip coding bytes).

The reload timers' registers are not modelled, so the kernel tick is the runner's periodic interrupt (vectors 32, 34, 35 at 20000, 50000 and 70000 ticks, from tick 6 million, after the
firmware has set itself up). **Unit time** in the events is the tick count divided by 16000 (a 16 MHz clock is assumed; the real clock was not determined, so milliseconds are
approximate). The unit runs at a fraction of real time on the host (roughly 0.15 to 0.4 of real time on a loaded machine).

## 3. Storage and coding

### 3.1 The serial EEPROM (Microwire 93Cxx)

A bit-banged **Microwire EEPROM on port register 0x0F**: bit 0 chip select (high = selected), bit 1 clock, bit 2 data to the chip, bit 3 data from it. The commands use **10 address
bits and 16-bit words** (1024 words, a 93C86-class chip; the opcodes and the self-timed write follow the 93Cxx data sheets, which are described in the comment of the model in
`frrun.c`). The driver is at 0x509xx to 0x50BFF: it writes every word as write-enable, write, write-disable, and reads every record twice.

The model (`HUD_EE_PORT=f`, `HUD_EE_ABITS=10`, `HUD_EE_WBITS=16`, `HUD_EEPROM=<file>`): a start bit, two opcode bits and the address; READ answers a dummy 0 and then the words from that address on,
most significant bit first; WRITE takes one word, ERASE sets one to all ones, EWEN / EWDS / ERAL / WRAL are the opcode 00 forms; a write or erase is only done while write-enabled; its
self-timed cycle starts when the select line falls, and with the select line high again the data line reads 0 (busy) until it has ended (80000 ticks, `HUD_EE_BUSY`), then 1. The
contents are the file, 2 bytes per word, big-endian, **rewritten after every completed write**; blank is 0xFFFF. `setup` creates the file blank when it does not exist and never overwrites it.

What the firmware does with the chip (facts from runs; word numbers are addresses on the chip):

* **Start with a blank chip**: it reads words 1 to 4 and word 0, finds them blank, writes a header of five words (words 0 to 4; some words are written twice, as a write-ahead scheme: nine writes), then reads
  the 20 block start addresses (words 0x06A, 0x093, 0x0B3, 0x0D7, 0x0DC, 0x0F0, 0x0F7, 0x10F, 0x112, 0x18E, 0x1AB, 0x2C3, 0x31D, 0x338, 0x33D, 0x35C, 0x36E, 0x3CF, 0x3FF in this order), then
  25 records of 14 words each from word 0x1AB (stride 14, last at 0x2FB; read twice each; a log of some kind, unverified), then writes **a block of defaults of 24 words at word 0x346** (to 0x35D; the
  last words are probably a checksum) and goes on reading records. In a normal start that is 33 words written, 139 reads, 213 commands.
* A chip that holds this header and block starts without writing; what each block means is **not decoded** (open).
* The block at 0x346 is the only default the firmware writes into an otherwise blank chip. The firmware does not need other coding in the EEPROM to run its network management and diagnosis (section 6).

### 3.2 The data flash (0x148000..)

The code treats the region at 0x148000 as a flash memory with **blank = 0xFF**: a four-byte word at 0x148010 is tested for blank before the program writes it; the programming goes through a routine that is copied
from the image at 0xBFCC4 (0x170 bytes) into RAM at 0x31204 and called from there (the usual way to program flash that the code runs from); that routine and the flash command sequences are **not modelled**, so
diagnostic writes to the data flash are not carried out (open). What the application reads from it:

* **three 8-byte records at 0x148700, 0x148710 and 0x148720**: a diagnostic service copies one of them into its answer (the record is chosen by a request byte 1, 2, 3). The first byte of the record at 0x148720
  is also read in many places as a **variant selector**: its low two bits equal to 1 set bit 0 and its next two bits equal to 1 set bit 1 of a flag word in RAM (0x299DC), which selects one of four 20-byte rows of a table at
  0x71048 (pulse-width and ramp parameters); with bits 1:0 equal to 1 the fourth lamp channel is forced to zero. These are the unit's **coding / variant records** (which of F07, F12/F13, F25, LL/RL they carry was not
  determined: the CAFD is not in the data).
* the mirror stepper's **travel** depends on the same area: blank (0xFF) gives a travel of about 1990 half steps, a byte value of 0x00, 0x01, 0x04 or 0x05 in the whole area gives 1460 (section 5.2). The default of
  the model is therefore the blank state (0xFF, a unit never coded); `HUD_FILL=148000-14ffff=ff` is set in the recipe.
* identification records for the diagnosis: 8 bytes at 0x148660, 8 bytes at 0x148680 + 23 * n (n counts records), 10 bytes at 0x1486AE and 3 bytes at 0x1486B8.

A file `dataflash.bin` in `<work>/hud-03/` is loaded at 0x148000 at every start (`HUD_LOAD`), for a user who wants to try other contents. Nothing writes it.

**Coding, honestly:** a blank data flash and a blank EEPROM are a unit that was never coded; the unit runs in that state (all runs here). All-0xFF is what the model uses. The real coding (CAFD) and the
meaning of each byte of the three records are open; findings so far are the variant effects above.

## 4. Inputs

**CAN**: one Bosch C_CAN controller. 32 message objects: **receive objects for the identifiers** 12F, 1A1, 1B3, 202, 23A, 28B, 295, 296, 314, 328, 330, 380, 393, 3A0, 3AC, 3F9, 402, 403, 406 and 408
(one identifier each; by the usual F-series numbering 12F is the terminal status, 1A1 the vehicle speed, 202 the dimming, 328 the time, 330 the range, 380 the vehicle number and 3F9 engine data, from memory, not
checked against a table), **two objects that take every identifier from 0x400 up** (network management and diagnosis), and one transmit object. The checksums of these messages are **not checked** (the
terminal status takes all 256 values of its first byte alike).

* **What wakes the unit** is another node's network-management frame: any identifier in 0x500..0x5FF (0x500, 0x510, 0x560 and the unit's own 0x53D were tried; 0x4xx, 0x5FF, 0x6xx, 0x7xx do nothing). Terminal status
  and dimming alone do not.
* With the terminal status (12F) the unit sends two more messages (section 6).
* **Dimming (202)**: byte 0 is stored (RAM 0x2990C) and turned into a derived value (RAM 0x29947: 0x20 gives 0x32, 0x80 gives 0x82, 0xFD gives 0xEA). It did not change any output (section 5.1).
* **Diagnosis**: UDS over ISO-TP on the K-CAN with BMW addressing. The tester sends on **0x6F1** with the ECU address 0x3D as the first byte; the unit answers on **0x63D** with 0xF1 (the tester) as the first byte. Seen in runs:
  `10 01` (start diagnostic session) is answered positively (`50 01` and four timing bytes); `22 F1 90` (read the vehicle-number identifier) is answered by a multi-frame message (first frame announces 20 bytes: `62 F1 90`
  and 17 characters, which are `0` in the blank unit; the tester must send a flow-control frame for the rest); services 0x10, 0x11, 0x14, 0x19, 0x27, 0x28, 0x2F, 0x31 and 0x85 are known to the unit (they answer with negative
  responses "incorrect length", "sub-function not supported", "request out of range" or "service not supported in this session" to a made-up request); **0x1A and 0x21 are not supported** (negative response 0x11). A sweep
  with a made-up one-byte argument lost a quarter of the requests (the receive object is overwritten when requests come faster than the task takes them); a sender should wait for each answer. `0x2F` (input/output
  control) is the service that could drive the outputs of section 5; no identifier of it was tried.
* **A/D converter**: the application converts channels 0 to 4 and 7 in turn (the order is a table at 0x71338), keeps the top eight bits of each result and a moving average over four samples (RAM 0x2A759.., averages
  0x2A771..). What the six values are is not known (a supply voltage or a temperature is likely; the application's checks of them were not found). `HUD_ADC=200` (mid scale on every channel) is the default; 0, 0x100, 0x300
  and 0x3FF on all channels, and each channel alone at 0 or 0x3FF with the others at mid scale, were tried without a change of any lamp level (an under-voltage gate is therefore not the reason for the dark backlight, unless it needs a scaling not tried).
* Five port lines (port data registers 0x1A, 0x09, 0x17, 0x0E, 0x12 with polarity masks) are read, debounced over several samples and kept as a bit field (RAM 0x2A73C/0x2A73E); the use is not known.

## 5. Outputs (what `run` reports)

The runner logs every change of a register byte in the watched ranges (`HUD_OUT=<file>`, `HUD_OUT_RANGES`: 0x19, 0x100..0x14F, 0x148000..0x14FFFF) as `<unit ms> <address> <value>`; `OutputDecoder`
(`hmiemu/run/hud03.py`) turns the log into the `outputs` event of INTERFACE.md.

### 5.1 Backlight: three pulse-width outputs

The firmware sets one output with a routine at 0x4E780 whose first argument is the **lamp channel** 0 to 3 and the second the level (0 = off); channel 2 has no pulse-width output. Each channel's registers are a
group of six bytes written whole: the cycle (2 bytes), the duty (2 bytes) and a control pair; channel 0 at **0x132**, channel 1 at **0x13A**, channel 3 at **0x14A**; the cycle registers hold 28879 (channel 0) and 7041
(channels 1 and 3); register 0x107 gets the channel's bit (0x01, 0x02, 0x08). A level above 0 writes duty = level - 1 and the control pair 0x94 0x40; level 0 writes duty 0 and the pair 0x86 0x00. The decoder reports the
duty as (duty + 1) / (cycle + 1) while the first control byte has bit 0x10 set (**unverified**: no run has reached a level above 0). The level for channel 0 is computed from a 16-bit brightness as brightness * 0x70D0 / 0xFFFF.
A ramp routine (0x4E9D0) eases changes. The pulse frequency is not known (the counter clock was not determined).

**The backlight stays off (level 0 on all channels) in every run**: after power-on, with network management, with terminal status, with dimming 0x20, 0x80, 0xFD and 0xFF, with all 20 receive identifiers
carrying 0x00, 0x01, 0x80 or 0xFF in every byte, with the A/D values from 0 to 0x3FF, with a blank and with other data flash contents. What was found: the four lamp channels are served by one state machine whose
state byte (+0x1B of a structure at 0x2B3AE) holds the channel in its low two bits and a mode in the bits above; only mode 0 (stored level out, which is 0) is ever reached. The condition that starts a mode
(a "HUD on" request) is **not found**; likely sources are a message from the head unit or the instrument cluster that is not among the 20 receive identifiers with the right content, or a stored user setting in the EEPROM.
This is the main open item.

### 5.2 Mirror stepper motor (port register 0x19)

The low nibble of port register 0x19 holds four coil lines; the firmware writes **one pattern of an eight-pattern half-step ring** (in the order 9, 8, C, 4, 6, 2, 3, 1; the upper nibble is not part of it) every
3.1 ms of unit time, and 0 when it stops (coils off). It **starts 953 ms after power-on and runs a fixed travel**: about 1990 half steps with the blank data flash, 1460 with some other contents (section 3.2); it then
switches the coils off and **makes no further move in any run** (with or without CAN input, 150 million ticks). The decoder counts steps, +1 for each move in the ring order above (the direction the unit drives first,
which is the one the travel runs in; its meaning as "up" or "down" is not known), and reports `moving` while any coil line is on. This start-up travel is most likely the unit's reference run to an end stop; the messages that
set a mirror position (HUD height) were **not found**.

### 5.3 CAN frames the unit sends

Seen in runs; unit time at an assumed 16 MHz; contents in `can` events with `text` where understood:

| identifier | when | length | contents |
|---|---|---|---|
| 0x53D | after a network-management frame arrived, every 12.8 million ticks (0.8 s) | 8 | the unit's network management: 0x500 + its diagnostic address 0x3D; the last byte is 0x3D |
| 0x213 | with terminal status, every 4 million ticks (0.25 s) | 4 | `5n 00 00 FC` with a counter n counting up from 0 (status message with an alive counter) |
| 0x5BD | with terminal status, five times | 8 | 0x580 + 0x3D; meaning not known |
| 0x63D | answers of the diagnosis | up to 8 | section 4 |

## 6. Running it

    python3 -m hmiemu setup hud-03 --psdz <psdz folder>
    python3 -m hmiemu run hud-03 --json            # then: probe hud-03 ignition on (a network-management frame and the terminal status)
    HMIEMU_RUN_LIMIT=200 python3 -m hmiemu run hud-03 --json     # a run that ends by itself

The requirements are the C compiler, `nrv2b` and the FR runner (`doctor hud-03`; no Python packages, no QEMU). The unit boots at once and runs at a fraction of real time; the stepper's start-up travel (about 7 s of unit time)
is what the first `outputs` events show, the network management follows after the unit has had a network-management frame **and the start-up work has finished** (unit time of the order of 10 seconds in a loaded run; not measured exactly). `state` says `awake` when 0x53D has been seen. `<work>/hud-03/out/outputs.json` holds the last `outputs` event with the count of CAN frames. Developer tools of the runner (`HUD_CALLLOG`, `HUD_PCHIST`,
`HUD_DUMP`): see the head of `frrun.c`; they are for analysis only.

## 7. The picture input: is a deserializer configured?

The question was whether this unit programs a video input chip (an APIX or LVDS deserializer) over a serial bus. **Nothing of the kind was seen**: in the runs of section 5 (boot, network wake-up, terminal status, dimming,
diagnosis) the firmware writes **no register of the serial interfaces** (the USART/CSIO channels at 0x40..0x7F, the I2C channels) and sets up **no DMA transfer**; the only registers it touches are the ports, the PPG
outputs, the A/D converter, the timers, the C_CAN, the clock and flash control, and one external area, the data flash at 0x148xxx (read only). The only external bus device is that data flash. The picture path is
therefore not configured by this firmware (it is probably fixed hardware between a cable from the cluster and the projector's display driver); whether the cluster side sets the link up was not examined (the
cluster firmware of the F10 is `KOMBI-FPK_BO`, not run). **Unverified**: a path that starts later than the 200 million ticks run, for example only when the HUD is on (which never happens in the model, section 5.1), would
not have been seen. The code has no strings and no register constants for APIX or LVDS.

## 8. What is modelled, what is not, and what is open

Modelled: the FR core with the runner's devices (C_CAN, delayed interrupt, periodic kernel interrupts), the Microwire EEPROM, the A/D converter (constant values), the blank data flash. Not modelled: the reload timers'
registers (only periodic interrupts), the external interrupt 16, the PPG hardware itself (the outputs are read back from its registers), the stepper's mechanics, the data flash programming routine, the flash
control registers.

Open, in the order of their value:

1. **What turns the backlight on** (section 5.1); with it the real duty values and the control bit of the PPG channels can be checked.
2. **What sets the mirror position** after the start-up travel (a CAN message from the head unit or the cluster, or a diagnostic input/output control).
3. The meaning of the three coding records (0x148700..0x14872F) and the EEPROM blocks, and the CAFD; whether `HUD-03-HUD-F07_LL` and its siblings differ in them.
4. Diagnostic writes to the data flash (the programming routine at 0xBFCC4 to be modelled); `0x2F` input/output control tests.
5. The picture link (the cluster side) and the A/D channels' purpose.
