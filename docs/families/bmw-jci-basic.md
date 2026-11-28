# Family `bmw-jci-basic`: BMW F25 (X3) / F2x basic cluster of Johnson Controls

State after round 2. One processor. The real firmware starts on the lab's FR runner, builds its CAN objects, runs its operating system, reaches the awake power
state, starts its storage / device drivers and talks to the device behind the 0x7200 job unit (section 6, a stand-in answers it), but the unit restarts itself every 0.8 s and
**nothing is drawn; the display is not yet identified** (candidate: the device behind the job unit). Round 2 started from a bug fix in the shared FR core (unaligned accesses,
section 8), which did not change the gates below but removed fake activity. Everything below was read from the firmware or seen in runs unless it is marked "unverified". No
vendor data is quoted; addresses and structure only.

Terms: **FR** is Fujitsu's 32-bit big-endian microcontroller family (MB91460 class here). **OS tick**: the 1 ms interrupt of the operating system. **ICR**: an interrupt
control register. **PDR**: a port data register.

## 1. What the unit is

Logistic name `KOMBI-JCI_B_01` (variants `-KOMBI-F25_LL_B5`, `-KOMBI-F25_US_D6_U`, `-KOMBI-F2X_JP_B5_F`). The unit descriptions were made by the same generator as the other
FR clusters ("MB91 / template_can" in the SWE header).

| unit | what it is | where |
|---|---|---|
| `0e4f` (007_071_010) | the FR application: vector table and code | 0x40000..0xDFFFF (640 KB) and 0x100000..0x13FFFF (256 KB); description table at 0x13FE44 |
| `0e50` (007_071_000) | more FR code (the HMI layer, executed from the external flash) and the texts of many languages (check-control and service messages) | external window 0x10010000, 1.5 MB |
| `0e51` (007_071_000) | data flash content, 16 KB, mostly zero, read by the application | 0x14C000..0x14FFFF |
| `0e52` (007_071_000) | HMI tables: big-endian records with event and state names of the HMI state machines (trip computer, service list, welcome, display timers) | external window 0x10190000, 1.4 MB |
| `0e4e` | flash loader (same two address ranges as `0e4f`, mostly blank) | not used |
| JP: `10b3` / `10b4` / `10b5` | the Japanese build of the same three parts (10b3: 0x40000 and 0x100000 as `0e4f`, with a 16 KB part at 0x14C000; 10b4: 0x10040000.., 1.8 MB; 10b5: 14 MB, probably the Asian fonts) | not tried |

The flash range 0xE0000..0xFFFFF is in no unit (the chip's boot block / loader area; the same gap as in the other FR clusters). The external flash is parallel flash on chip
select area 1 at 0x10000000 (4 MB; its last sectors at 0x103F0000 hold run-time flags the firmware reads and writes).

## 2. The processor

One FR of the **MB91460 family** (register layout as in `hud-03` and `CT_B_01`, not the FR81S of `mini-f5x-basic`): vector table of 256 entries at 0x40000 with the reset vector
last (0x40400), delayed interrupt 63 (DICR at 0x38), interrupt control registers 0x440 + (vector - 16) / 2 (one byte for two vectors), a C_CAN at 0xC000 (vector 48),
reload timers from 0x1B0, stepper-motor controllers from 0x200, the A/D converter at 0x1A0..0x1AB, three USART channels at 0x50, 0x70 and 0x78, port data registers 0x00..0x1F,
pin function registers 0xD40.., clock and reset block 0x480..0x4CF (reset cause 0x484; STCR 0x481: clearing bit 4 is the software reset), free-run / PWM style block 0x7200..0x73FF.

**Hardware variant**: the low nibble of port 15's data register (0x0F) is read after the pins are made inputs and indexes a table: 10 and 11 are the two valid values (any
other value leaves the pin and A/D tables unset and the first storage access fails). The runner gives 10 (`HUD_PIN_IN=0f:0f:0a`).

## 3. What runs (how to reproduce)

    HMIEMU_PSDZ=<psdzdata> HMIEMU_WORK=<work folder> CAN_FILE=<schedule> LIMIT=100 sh hmiemu/families/bmw_jci_basic/run_fr.sh 300000000 tag

(builds the flat image `image.py` from `0e4f` and `0e51` plus the stand-in block table of section 4; the external flash parts `0e50` and `0e52` are loaded with `HUD_EXT`; needs
the FR runner built in `hmiemu/run/fr`. A run of 300 million ticks is about 6 seconds of wall time.) Result files in `$HMIEMU_WORK/bmw-jci-basic/<tag>/`.

Settings of the runner that this unit needed (all in `hmiemu/run/fr/frrun.c`, listed in its header): `HUD_ENTRY` not needed (the reset vector is used); the OS tick as vector 32
(period 50000 ticks = 1 ms); `HUD_SPI=50:14:20::2,50:13:20::2` (two serial EEPROMs on channel 0x50, section 5) with `HUD_SPI_EEPROM=1`; `HUD_PIN_IN=0f:0f:0a` (hardware variant);
`HUD_SRST_LOW=481:10` (software reset); `HUD_EXT` (external flash contents; code may now run from the external window); `HUD_ADC_BASE` / `HUD_ADC_VEC` (A/D converter address
and end interrupt for MB91460-class chips; not needed in the end); `HUD_PIN_IN=0f:0f:0a,720a:20:20` (variant strap and wake flag, both still needed after the core fix: without
the strap the run hangs, without the flag the power state stays 0); `HUD_U72=1` with `HUD_U72_RES=1 HUD_U72_AUTOCLR=47010 HUD_U72_MAP=47010=0` (job-unit stand-in, section 6). The
earlier hold of the retry counter (`HUD_POKE_ONCE`) is gone: with the stand-in the storage check no longer fails, so the counter never matters.

Reached: the start-up code clears and initialises its RAM; the operating system (13 tasks, kernel tick and a delayed-interrupt task switch) runs; the task supervision, the
supply-voltage evaluation and the CAN driver start; the CAN controller gets 30 receive objects (identifiers 0D7, 0F3, 12F, 1A0, 1A1, 23A, 289, 297, 2A7, 2BB, 2C4, 2E4, 2FC, 30B, 33B,
34B, 34D, 36E, 36F, 3A0, 3A7, 3AC, 3CB, 3F9, 3FD, 402, 403, 406, 408, 510 (network management) and two take-all objects) and one transmit object; with a feed of terminal
status, speed and a network-management frame the unit reads every frame and transmits (2C5 among others).

## 4. Gates found on the way (each one stops the run in a way that looks like a hang)

1. **Hardware variant** (section 2): without 10 / 11 on port 15 the pin table pointer stays 0 and the first chip select reads from address 0.
2. **Chip selects of the two serial EEPROMs** come from a device table (3 devices, entries of 20 bytes at 0xBA41C; select pin number at +8, write-protect pin at +0xC) and two
   pin tables (pin number -> {polarity, kind, port index}, 3 bytes per pin; port index -> {register, bit}, 24 bytes per entry). Devices 0 and 1 are partitions of one memory
   (select = PDR 0x14 bit 5), device 2 is the second memory (PDR 0x13 bit 5); select is a low level; both on USART channel 0x50, command set 25xx (05 status, 06 write enable,
   01 status write, 02 write, 03 read, two address bytes). A blank memory is accepted: the firmware writes defaults (first about 1.5 KB on the first, 40 bytes on the second).
3. **Supply voltage**: the firmware reads the A/D converter only through a RAM array of results (0x2EAB6.., 16 bit per channel, one flag at 0x2EAD6 "values valid"; the array is
   filled by DMA from the converter and averaged over three scans). The supply is channel index 2 (RAM 0x2EAB8). A value of zero is taken as under-voltage and the CAN driver
   puts the controller into its sleep mode (test mode with dominant transmit, CNTL = 0x80). The runner holds the array at a normal reading (about 0x1C0; the monitor's
   states: normal for a scaled reading between 421 and 631, low below 391, off below 150). Without it the CAN interrupts are never enabled and frames are overwritten unread.
4. **Task supervision**: 13 tasks (the kernel's task table at 0xCF808), each kicked by its own module group; a task not kicked within its deadline resets the unit with the
   reset type 3 and the task number (call at 0x110008, with a marker word in RAM). The deadline counts supervision cycles of 10 OS ticks; with a tick that is too fast or too slow
   task 12 (the HMI group) is reported late. 1 ms = 50000 ticks is right.
5. **Flash loader block table** (0xE0750 in the missing boot block): the start-up check reads a table of block records (valid marker 0x5A5A at +0x10, state byte and counter at
   +0x20) and, when no block is valid, writes a marker and resets. `image.py` writes a table of our own with one valid block (stand-in, not data of the unit).
6. **Storage check after start** (0x62626..0x62800): the firmware reads NV words of its NV address space (0xA4004, 0xA2000, 0xA4000, 0xA4020, 0xA002C) through the job unit of
   section 6, compares them with the software identification and runs a checksum over the flash; on a mismatch or read error it requests a reset up to three times, counted in a
   RAM word that survives the reset (signature 0xAC5A7E5n). In round 1 every read was refused (driver not up) and the counter was held; **in round 2 the reads are answered** (erased
   0xFF) and the hold is not needed. The check then finds a blank image; whether it writes defaults was not seen (no write to the NV space within 150 M ticks).

## 5. Memories and devices

| device | where | how it is modelled |
|---|---|---|
| two serial EEPROMs | USART channel 0x50, selects PDR 0x14 / 0x13 bit 5 | `HUD_SPI` (stored in memory, writes kept: `HUD_SPI_EEPROM=1`); contents: the firmware's own defaults (a first run writes them; `HUD_SPI_SAVE`, `HUD_SPI_IMAGE` keep them) |
| external parallel flash | 0x10000000..0x103FFFFF (code of the HMI layer, texts, tables, run-time flags at 0x103F0000) | `HUD_EXT`: reads only; writes are plain memory |
| data flash | 0x14C000..0x14FFFF | unit `0e51` |
| CAN | C_CAN at 0xC000, vector 48 | `HUD_CAN_MODEL`, schedule `HUD_CAN_FILE` or live `HUD_CAN_LIVE` |
| A/D converter | 0x1A0..0x1AB, results in a RAM array | the array is held (`HUD_POKE`); the converter itself is not needed |

## 6. Power state, the storage driver, and the 0x7200 job unit (round 2 rewrite)

**Power-state machine** (state word 0x2984C, routine at 0x49B3A). State 0 (sleep) -> 1 when the wake-source check passes -> 3 when the communication request on channel 0
(word 0x2C234 = 1) is present and the network layer reports ready. In runs the word stays 3 afterwards (my first reading of the code, that 3 falls back to 0 after one cycle, did not hold). The
test that starts the driver set (0x4C37A, evaluated from the start function at 0x77CB0) is **state == 3 and flag 0x2C63A == 0** (round 1 had the flag condition inverted). The
network layer (state machine 0xD3108) takes the communication request from wake-up flags at 0x7208 / 0x7209 and 0x7300 + 4n; in the runner these are plain memory, so the recipe
holds bit 13 of the word at 0x7208 (`HUD_PIN_IN=720a:20:20`). Without it the state never leaves 0 (re-checked after the core fix: still needed).

**The job unit at 0x7200..0x73FF** (this is what stopped round 1). It is not a timer or DMA: it is a 16-channel request / response unit that moves one 32-bit transaction at a time
to a device with a byte-addressed 32-bit address space (a SPI-like master; unverified which bus; the memory chip selects of section 5 are on USART 0x50, not here). The driver
(0xD1800..0xD3EA0; two entry points: read 0xD3BF6, write 0xD3A5C; both poll with a timeout callback) uses, for channel c (0..11, table 0xB5C5C):
- 0x7220 + 2c (16 bit): control / status. The driver writes 0x10 (read; 0x90 when the request asks for it) or sets bits for a write; **bit 0 = job done**, polled with a timeout (the timeout
  callback at 0x4C476 compares a free-running counter at 0x2F4 with the start value, limit 0x640 counts); bits 12 / 9 set = unit busy / error (the read function then returns "not accepted").
- 0x7250 + 2c: mode byte: bit 0 = write, bits 3..2 = width (0 byte, 4 half word, 8 word); 0x7251 + 2c: a tag byte the driver re-reads (must not change during the wait).
- 0x7270 + 4c: the 32-bit device address; 0x72B0 + 4c: write data in, read result out (read result is taken as a number: the low bytes for narrower widths).
- 0x7200 (byte): channel number written last = start. Bits 0 of 0x7209 / 0x7215 (wake flags) abort a wait.
Without the unit the first read of the driver's start function times out after 5 polls, the driver start is abandoned and retried every 2 ms (this was round 1's blocker; it is
**not** an artefact of the core bug: the stand-in is what lets it pass).

**Stand-in** (frrun `HUD_U72`): a write of the channel to 0x7200 completes the job at once (bit 0 of the control byte set; reads return the stored device word, writes store it).
Device words: initial value `HUD_U72_RES` (1), erased 0xFF from address 0xA0000 up, register 0x47010 clears itself after a write (start bit; without it the driver polls it forever).
Words are kept big-endian per byte (unverified). With it:
1. The driver's start function reads device words 0x47000 and 0x10000 (bit 0 of the first must be 1, the second is a state value below 3), writes 0x7353CAFE-style marker and mode
   words at 0x11004 / 0x11000, reads 0x51FFC after each write (a handshake word, accepted as 1) and the start function returns OK; the following module starts (0x7899A, 0x77160,
   0x7954E, 0x7D1EE, then the group at 0x77D42..0x77D90 up to "started", [0x2EBD0] = 2).
2. Within the first 50 ms about 1000 further transactions follow: a block of timing-like registers at 0x12104..0x12194 (values with the shape of display geometry), pointers at 0x40018 /
   0x4001C (a descriptor list at 0x51000 in the device's own space), a configuration at 0x20010 / 0x2A0xx, then a status poll (0x47010) and a periodic keep-alive write (0x2A05C every
   10 ms) and a write of a magic word read back (0x11004). **This is the most likely display / graphics-controller interface**; its content is the next thing to capture (HUD_U72_LOG).
3. **Device events (vector 76).** The unit also returns messages: a FIFO read by the interrupt routine at 0xD1822 (vector 76, handler 0x40F9E): 0x72F2 = count, 0x72F8 =
   id << 16 | controller << 8, 0x72FC = data word (the head is dropped when 0x72FF is read); the routine dispatches by id through two tables (0xB5BAC, 22 ids, handlers
   0x4A682 / 0x4A6C8, which only act while the power state is 3). Status registers 0x7210 / 0x7211 / 0x721C / 0x721D (bits 7 / 6 / 3..2 / 1..0) and 0x7209 / 0x7215 bit 0 are also
   looked at. frrun `HUD_U72_EVT=30:0:1:500000` delivers id 0x30 every 10 ms: the module at 0x77740 then gets its answer notification (0x776E2 runs) and event 0x39 stops.
   The command layout (bit 0 = write, bits 3..2 = width, done bit, buffer-with-count, interrupt per event) is the same as the G30 function processor's "remote handler" ARH0
   in docs/CLUSTER_FIRMWARE.md and minikss.c: probably the same IP block with a far-end chip behind it (not confirmed).
4. **Supply-monitor event 0x2F** (module 0x85CF2): reads A/D filter results for channels 0x17 and 0x1E (RAM 0x2E94C and 0x2E95A, written by the scan, here plain memory with start
   values outside the window of 0x29E80) and reports at ~33 M ticks; holding them inside the window (recipe) removes it.
5. **Device status word 0x11004** (round 2b). The start function writes a marker word into it and the module's main function (0x77F4E, state [0x2EBD0] = 2) reads it back about every ms
   (0x785C0): any non-zero value sets a fault bit (0x2EC92 bit 15) and reports event 0x36. So the device is meant to take the marker and leave 0 ("status ok"): the stand-in
   clears it (`HUD_U72_AUTOCLR=47010,11004`). Event 0x36 is gone.
6. **Block read through events** (event 0x2E, data-flash block check 0x7B1B6 / 0x89EE2). The request list 0xBC210 writes device word 0x2A05C = 4 (and a second word); the
   answer is three events, ids 0x5F, 0x60, 0x61 (handlers 0x7BA4C / 0x7BA10 / 0x7B9D4 set bits 0..2 of the state byte 0x2F654 and keep the data words at 0x2F62C / 0x2F630 / 0x2F634); at
   state 7 the three words are compared (12 bytes) with the three the firmware holds at 0x2F648 (read from its own data flash). Stand-in `HUD_U72_ECHO=2f648` answers with exactly
   those words (the real device returns its stored copy; unverified what it holds on a first start). With it event 0x2E no longer fires; the next failing event is 0x2C
   (a debounce check at 0x8EA74; reported by the module near 0x733E4 on a fault flag 0x2E7F8 of the A/D module). Each fix moves the first restart from ~41 M to ~29-33 M ticks because the
   supervision starts earlier, so the list of unanswered jobs is not finished: not yet "no failed event".
7. **Reset shortcut run** (reset function made to return, 300 M ticks): the device dialogue is steady (0x11004 status polls, keep-alive 0x2A05C, 0x15000 block reads of 12 bytes with channel 3
   and a callback at 0x79428 that tests two bits of the result, writes of 0x1A4 = 0xA2036200/01 by routines 0xD2276 / 0xD2A40 inside the unit driver itself). The code in the external
   window is still not entered: no jump into 0x1001xxxx exists in the internal code (the references found there are data pointers), so the HMI group is entered by a mechanism not found
   yet (check the vector table / the module table 0xBDB54 for entries into the external window; unverified that the external window holds code at all).

**Display: not yet identified.** The only candidate is the device behind the job unit (item 2). Search done: no write into the external window, no data on USART channels 0x70 / 0x78,
the 16-channel block 0x7220.. is the job unit itself (not illumination as first assumed), the only periodic port output is PDR 0x17 (written 0 every 2 ms).

## 7. Open items

1. Make the job unit's answers meaningful: find the asynchronous answer path (job-end notification into 0x776E2 / handler table 0xBC000, the vector that should call it) so that events
   0x39 and 0x2F stop; then see whether the HMI group (code in the external window) starts and what it sends through the unit.
2. Capture the device transactions (`HUD_U72_LOG=20000`) after the init: if a frame buffer or descriptor list is written (0x51000, 0x121C0 area), render it.
3. NV image: blank (0xFF) is accepted; check whether the firmware writes its defaults (it did not in 150 M ticks) and what a valid image has to contain.
4. Needle drive (stepper-motor controllers at 0x200..0x22F) and the illumination block: not looked at (the unit never stays up long enough).
5. JP variant (`10b3`..`10b5`): same code with other data, not run.

## 8. The FR core fix (shared)

hmiemu/run/fr/frcore.c now drops the low address bits of halfword and word accesses (the chip ignores them). Before, an unaligned word store (a byte returned through a word
store to an odd stack slot) corrupted saved frame pointers. After the fix this unit shows the same gates; the "polls inverted" events of the 0x7200 block and of 0x2F4 in round 1 were
the 3000-read inversion heuristic acting on job-unit registers (now exempt when `HUD_U72=1`).
