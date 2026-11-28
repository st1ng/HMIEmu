# Family `bmw-nsi-basic`: BMW i3 basic cluster (Nippon Seiki)

One processor. The real firmware starts on the lab's FR runner, reads both of its serial memories, sets the CAN controller up (30 message
objects), takes the wake line, runs its application cooperatively for the whole run (60 s of unit time tested), receives and transmits CAN frames and writes settings to
its first serial memory. **Nothing is drawn: the display interface is not found and the graphics unit is never read.** Every statement below was found by reading or running the firmware unless it is marked
"unverified". No vendor data is quoted; addresses and structure only.

Terms: **FR** is Fujitsu's 32-bit RISC core (big-endian, 16-bit instructions); **MB91460** is the FR family whose register map this unit uses. **USART** is the
serial channel with a clock-synchronous mode (used as an SPI master here). **ICR** is the interrupt control register of a vector. **DICR** is the delayed-interrupt
register (task switch request). **EIRR / ENIR** are the request flags and enable bits of the external interrupts. **Det** is the AUTOSAR development error tracer,
**NvM** the non-volatile memory manager, **MemIf** the memory abstraction, **EcuM** the ECU state manager (AUTOSAR names; the firmware is an AUTOSAR-style image,
unverified in detail).

## 1. What the unit is

Logistic name `KOMBI-NSI_B_01` (Nippon Seiki). Variants: `-KOMBI-KI_MCV_ASIA` and `-KOMBI-US` (alias `-KOMBI-ECE`). The vehicle database names one chassis for it: **I01
(BMW i3)**. The units are in the PSdZ 4.59.40 data:

| unit | version | content | where |
|---|---|---|---|
| `23b0` (ASIA) / `23b1` (US, ECE) | 003_019_000 | the application: FR code | flash 0x40000..0xDFFFF (640 KB) and 0x100000..0x13FFFF (256 KB; the vector table and code) |
| `23b2` | 003_010_000 | texts of many languages (header string "SBMV..."); **also holds code** (the text functions) from 0x010001D0 | external flash 0x01000000 (1 MB) |
| `23b3` (US) / `23b4` (ASIA) | 003_013_000 | graphics data (7 MB / 15 MB) | external flash 0x01100000 |
| `237a` | 005_000_004 | boot loader (not used by the lab recipe) | |

There is no function-processor, graphics or HUD unit: one FR processor with external flash is all the data holds. The display of the car is therefore driven from this
processor (how is open, section 7).

## 2. The processor

An **MB91460-class FR**, not the FR81S of `mini-f5x-basic`: the delayed interrupt is DICR at 0x38 (vector 63), the interrupt control registers start at 0x440 with
**one register per two vectors** (vector 39 is ICR 0x44B, the delayed interrupt 0x457), the clock and reset registers are at 0x480..0x4CE, the port data registers
at 0x00..0x1D and the port function registers at 0xD40..0xF1D, the external interrupt block at 0x30..0x37, an A/D converter at 0x1A0.., and the CAN controller is a
Bosch C_CAN layout at 0xC000 with vector 48. The same platform as the F2x/F3x basic cluster `KOMBI-CT_B_01` (not a family yet).

**Image layout.** The code at 0x40000 is *not* a vector table: it is the start-up code (the first instructions set the stack from a word in the 0x100000 part,
copy initial data, call the main function at 0xC0844). The vector table is at **0x100000** (the firmware writes TBR = 0x100000 itself, at 0x136926); the reset vector
word (the last entry) is 0x40000. Every vector but a few points to its own 0x28-byte stub; the stubs of the vectors nothing uses report an OS error and shut the
operating system down (so the runner must not raise an interrupt the firmware has no handler for: section 5, item 3). The real handlers: vectors 22, 23, 24 (external
interrupts; the handlers only disable themselves), 34 (timer channel 4), **39 (the operating-system tick)**, 48 (CAN), 58 (USART at 0x50, receive), **63 (delayed
interrupt, task switch)**, 68 (USART at 0x68, receive), 76.

**Instruction set.** FR60 class; every instruction is in the existing core (`hmiemu/run/fr/frcore.c`): no FR80 extension is used.

## 3. Software structure (read from the code)

- **Start-up** (main at 0xC0844): OS initialisation (0x1368E6), the controller's reset state (0x7DC1A sets the CAN controller's init bit), then the ECU manager's start
  list (0xD9A60): clock and port set-up, timers, A/D, input capture channels, **Gpt** (0xD3B8C), the two serial memories and the NvM / MemIf stack, state charts.
- **State charts**: three generated state machines with table-driven transitions (states of 0x12 bytes with three transitions of two conditions, two actions and a target
  each, condition and action function tables at 0x11C5B0 / 0x11C510 (power / storage chart), 0x11C460 / 0x11C438 (storage driver chart), 0x11ED24 / 0x124BA0
  (NvM job chart, states of 0x48 bytes)). Their code is run by the cooperative main loop, not by OS tasks.
- **Main loop** (0xC0724, called with a wait parameter): runs NvM's main function (0xCE812), the Icu / Spi step (0xCBA72), the Gpt poll (0xD3E3E), the charts (0xC8BF4,
  0xC7B0E, 0xC73B2) and the watchdog clear (a write of 0x11 to 0x4C7, function 0xD4D80), until an RTE-style "port" value (RAM array at 0x31B60, 3 bytes a port,
  status in the second byte) leaves the value 2 ("pending"). The start list waits for the NvM block statuses in this loop. After the loop the real main loop
  (0xD368A with numbered steps 1..68 reported through 0xBC706) runs.
- **Operating system**: OSEK-like. Tick = compare match on vector 39; counters and alarms; the delayed interrupt (a 1 written to DICR) is the dispatcher. In the runs the
  alarm queue stays empty; nearly all work is done by the cooperative loop, the dispatcher runs only about ten times.
- **Det**: errors are reported through 0xD9EA4 with a module id (0x50 CAN, 0x53 Gpt, 0x5A the serial memory driver ...). A fatal OS error ends in the loop at 0x136838
  (ASIA build; 0x137786 in the US build): "the unit has shut down".

## 4. Memory and runner settings (`hmiemu/run/fr/frrun.c`)

Settings used by the recipe `hmiemu/families/bmw_nsi_basic/run_fr.sh`:

| setting | what it is for this unit |
|---|---|
| image base 0x40000, 0xFF in the gaps; `HUD_ENTRY=40000` | the flash image of 23b0/23b1: the 640 KB part at 0x40000 and the 256 KB part at 0x100000 |
| `HUD_EXT=1000000:<23b2>,1100000:<23b3 or 23b4>` | the external flash. Code in it runs (the runner treats the area as part of the image) |
| `39 50000` (arguments) | vector 39 every 50,000 ticks: the 1 ms tick of the lab's CAN schedule files (1 ms = 50,000 ticks) |
| `HUD_SPI=50:10:40::2,68:12:01::2::68:f` | the two serial memories: USART at 0x50 (chip select: port data register 0x10 bit 6, low = selected, two address bytes), USART at 0x68 (chip select: port 0x12 bit 0, two address bytes, **receive vector 68**, **receive FIFO**) |
| `HUD_SPI_TX=1` | the bus-idle flags of the USARTs (ECCR bits 0 and 1) read set, and the transmit interrupt (vector + 1) is raised while TIE is set |
| `HUD_SPI_NOTXINT=1` | no transmit interrupt: the vector after each receive vector is an unexpected-interrupt stub that shuts the OS down |
| `HUD_SPI_EXACT=1` | the channel registers are modelled: exempt from the runner's polling heuristic, and the error bits of the status register (7..5) read 0. Without it the status register is inverted after 3000 reads, the receive handler takes its error path and loops for ever |
| `HUD_POKE=34=01` | the wake line: the request flag of external interrupt 8 (section 5, item 6) |
| `HUD_CAN_FILE`, `HUD_CAN_OBJECTS=1` | CAN feed (default: the terminal 15 / speed schedule of `mini-f5x-hud`); the controller model at 0xC000, vector 48 is the runner's default |

**The USARTs** (MB91460 USART with 16-byte FIFOs, base at 0x50 and 0x68): base + 0 control (SCR), +1 mode (SMR; the firmware sets clock-synchronous master, 0x87), +2
status (SSR: bit 4 receive full, bit 3 transmit empty, bit 1 receive interrupt enable, bit 0 transmit interrupt enable), +3 data, +4/+5 extended control (ECCR bit 1 =
bus idle), **+6 receive FIFO count (low 5 bits), +7 FIFO control (high nibble = receive threshold, low nibble flags)**; the baud rate generator registers are at 0x84
(for 0x50) and 0x8A (for 0x68), and the firmware uses them as a down counter for short delays (the runner counts them down). The runner's channel model, with `f` for the
second channel: a write of the data register is one byte exchange with the memory; the exchanged byte is appended to the receive FIFO; the receive interrupt is raised
while the FIFO count is at least the threshold. MB91460 hardware manual: Fujitsu, "MB91460 series hardware manual" (public; the register offsets above were read from the
firmware, not copied from it; the FIFO details are unverified against the manual).

## 5. What happens, and the gates found (in the order they were met)

1. **Interrupt layout.** One ICR per two vectors, DICR at 0x38, the CAN controller at 0xC000 vector 48: the runner's defaults. The FR81S settings of `mini-f5x-basic`
   (`HUD_ICR1=1`) make the OS fail at its first tick (stack and canary checks). The OS tick is vector 39; interrupts for vectors the firmware does not handle shut it down.
2. **Chip select of the first memory.** The USART at 0x50 has its chip select on port data register 0x10 bit 6 (found by logging the port writes). With a constant select
   the commands of consecutive transactions run into each other (a 0x9F after a 0x05 is taken as data).
3. **No transmit interrupt.** The firmware never enables the transmit interrupt as a source it handles: the vector after each receive vector is a stub. Raising it (the
   FR81S model of the runner does when the enable bit is set) ends in "OS error, shutdown" at the first byte of a transaction on channel 0.
4. **The NvM start waits for the second memory.** After 21 one-byte status reads on the first memory (block list at 0x11DD60, 0x18 bytes a block; blank memory: every block
   "invalidated"; any other byte: "integrity failed", the format of valid blocks is not known) the NvM job chart sits in the state "wait for the memory status to be
   IDLE", because the second serial memory's driver reports BUSY: its job (a status poll with command 0x05 on the USART at 0x68, six bytes a burst) never completes
   when the channel is modelled as a one-byte data register. With the FIFO model (item above) the polls complete, the memory is read (commands 0x05, 0x03 with 2 address
   bytes; about 2,200 bytes in the start-up), and the start list leaves its first wait loop (return to 0xD9B1A), calls the CAN driver (30 message objects: the same
   identifier set as `mini-f5x-hud`: 03C, 0C0, 0D9, 19B, 1A1 (mask), 1EE, 1F6, 202, 2A5, 2B8, 2FA, 39E, 3CB, 3E9, 43A, 6F0..6FD, a mask object for all remaining
   identifiers, one transmit object).
5. **Code in the external flash.** The text unit 23b2 holds functions (the first at 0x010001D0, after a header string). A jump into them looked like a wild jump to the
   runner (restart every 5.7 M ticks) until the external area was allowed to run (`HUD_EXT`).
6. **Wake and ignition pins.** The ECU manager's wake check (function 0x785F6) tests the **external interrupt 8 request flag (0x34 bit 0)** before it starts the CAN
   controller: without it the controller stays in its init state and no frame is read ("CAN: object reads 0"). The recipe sets the flag (the unit's wake line, which
   on the car comes from the CAN transceiver). The Dio read function (0x131998) polls channel 0x82 (port 0x17 input 0xD17 bit 2) a few times in start-up and channel
   0x8F (port 0x18 input 0xD18 bit 7) every 10 ms from 0.4 s on; an ignition-like level on it makes things worse (section 5a). What the pin is on the car is unverified.
7. **Sleep.** Earlier versions of this document reported a sleep after 0.7 s or 4.2 s and a long chase for its cause; it was the core bug of section 5a (fixed).

### 5a. The sleep was a core bug: unaligned word stores

**Root cause of every "sleep" and of the strange activity seen before.** The FR chip ignores the low address bits of a halfword access (bit 0) and of a word access (bits 1..0).
The firmware's communication-state function (0xD896C) writes an 8-bit result through a pointer to a byte local with a **word store** (`st r0,@r11`, r11 = frame pointer - 1,
odd): on the chip the store lands inside the caller's local area; the runner's core (`frcore.c`) stored at the unaligned address and overwrote the saved frame pointer of the
frame above (the main loop's, 0x35E58 became 0x158). From then on the main loop's own locals (pointers to its step-state bytes) lived at 0x12C..0x15F, in the register area,
and its state tests read and wrote **port 0 and the registers 0x13C..0x153**: the "11-phase scan on port 0" and the "four 32-bit register groups rewritten every
millisecond" reported in the previous version of this section are **artefacts of that corruption**, not a display drive. The sleeps (0.7 s, 4.2 s) were the same corruption
(the step functions ran on garbage state). **Fix in `hmiemu/run/fr/frcore.c`: halfword accesses ignore bit 0, word accesses ignore bits 1..0** (loads, stores, and so on for
every family that uses the C core; `tests/test_fr80_core.py` passes; other families were not re-run and may behave differently - they are more correct now).

With the fix, in the lab recipe (wake line flag only, no other poke):

- the unit runs the full 60 s of unit time (3 G ticks) without sleeping, **transmits CAN frames (2,300 in 60 s; the CAN controller is started)**, reads about 3,100 frames,
  executes about 79,000 code addresses, writes to the first serial memory (commands 0x06, 0x02, 0x04: it stores settings), reads the A/D converter continuously (`HUD_ADC`
  satisfies the poll), and keeps the 1 ms main loop (steps 1..68) running;
- the wake line flag (0x34 bit 0) is still needed: without it the unit transmits less (800 frames) and reads half the frames; a held ignition pin (0xD17 bit 2) makes it **worse**
  (no frames read), so the recipe no longer sets it;
- the run-request count poke and all other pokes of the earlier rounds are unnecessary;
- **no display traffic yet**: nothing reads the graphics unit at 0x01100000.. or runs code from the text unit at 0x01000000, no external-bus write, no third serial channel.
  The HMI that would draw (and read the graphics data) is not started by the state reached. What starts it is the next thing to find: the power state 0x2BE90 stays 0 in
  the lab run (no ComM request is made at all now), the 4-bit terminal signal word at 0x2A32C stays at its initial value, and the class function (0x7817A) keeps the unit in the
  reduced state.

### 5b. Reference: how the power state and the communication manager work (read from the code; useful for the next step)

- **Power-mode selector** (0x782EE): state 0x2BE7E (0 = off, 1.. = communication requested) from the power state 0x2BE90, the reason 0x2BE8E and a 6000-count timer 0x2BE76; it
  calls the communication manager's request function (0xC332E, AUTOSAR module id 0x0C, user request bits at 0x30B88) for users 0, 1, 3, 2 with the modes from a table at 0x107714.
- **Power state** (0x783BE, 0x78564, 0x7844A, 0x7817A): 1 = start-up hold (a 320-pass counter, about 3.4 s), then 2 = awake or 3 = shutdown, from the class 0x2BE92. Reasons:
  1 = debounced digital input bit 0 (raw: input register **0xD18 bit 6**) twice in a row, 3 = the wake-line flag, 4 / 5 = bits of 0x2BE84 set by other modules (a diagnostic job at
  0x8B84E, a timed request with a signal condition at 0x12835A). The class comes from a 4-bit Com signal (word 0x2A32C, bits 21..18, table at 0x107782: 0..5 -> 1, 6..7 -> 2,
  8..9 -> 3, 10 -> 4, 11..13 -> 5, 14..15 -> 1), or is 1 when the monitor of message 5 (0x52F44) reports a timeout. No identifier fed so far writes that word (all identifiers once
  with three payloads; the MINI schedule); a valid alive counter and check byte with this unit's data id are the suspected reason (unverified).
- **ECU manager run requests**: bits in 0x31871 / 0x31872, count 0x3183A; the wake handling (0x785F6) makes a request with a 5000-pass hold (0x3182C reloaded with 0x1388 at 0xCA60A);
  the second start-up function 0xC9C0E (at 9.8 M ticks) clears all requests; the shutdown function is 0xCA962.
- **Com**: six 0x24-byte transmit I-PDU records at 0x32A1C (cycle timers, state byte 4 = not started); 14 raw-buffer identifiers handled in the CAN interface layer (0x52FAC ->
  0x7F652, table 0x107B54), the specific message objects feed the signal RAM through the Com unpacker (about 1,000 RAM bytes change when they are fed).
- The two catch-all CAN objects (0x510 and 0x000, all-pass mask) take every other identifier.
- Debugging method that found the core bug: `HUD_STOPAT` at successive return addresses of the same call chain, watching r14; then `HUD_RAMWATCH` on the saved-frame slot.

## 6. What is not modelled

- **A/D converter** (0x1A0..): modelled only as a conversion that ends a few hundred ticks after its start (`HUD_ADC_TICKS=0`: at once) with fixed per-channel values (`HUD_ADC`, section 5a); the real supply channel and scale are not known.
- **Reload timers / free-running timer**: the OS tick and the Gpt channels are driven by the runner's vector period; the Gpt channels of the firmware use the USART
  baud-rate generator register as a down counter (0x84, 0x8A) and a counter at 0x7002.
- **PWM block 0x7200..0x73FF**: configured by the firmware at start-up (16 channels; illumination or display brightness, unverified), not modelled.
- **Coding / NvM contents**: the memories are blank. The format of a valid block is not known (a status byte with complementary nibbles, eight values in a table at
  0x11C8BC, selects a slot; then data and a check).

## 7. The display (open)

In 60 s of unit time (core bug fixed) there is no write to the external bus beyond the flash window, no third serial channel, no DMA transfer, no read of the graphics
unit and no run of code in the text unit: the HMI that would draw has not been started. What was ruled out as a display drive: the activity on port 0 and 0x13C..0x153
seen with the buggy core (section 5a). Candidates, all unverified: a serial display controller on the second USART (its traffic so far is memory commands), the PWM block 0x7200..0x73FF,
or an HMI start that waits for the terminal state (the 4-bit signal word at 0x2A32C, section 5b) or a diagnosis request. Public descriptions of the i3's cluster (a 5.7 inch TFT
display next to a speed needle and a segment area) are not confirmed by anything in the data.

## 8. Reproduce

    HMIEMU_PSDZ=<psdzdata> HMIEMU_WORK=<work folder> LIMIT=120 sh hmiemu/families/bmw_nsi_basic/run_fr.sh 1500000000 tag

(`VARIANT=us` for the US / ECE units 23b1 + 23b3; builds the image from the units at the first call; needs the FR runner built with `cc -O2 -o frrun frrun.c frcore.c` in
`hmiemu/run/fr`; about 20 s; output `<work>/bmw-nsi-basic/<tag>/fr.txt` with the CAN object list, a profile and the register histogram, `cover.txt` with the first
tick of each executed address.) Developer settings used in the analysis: `HUD_CALLARGS=<pc>` (`HUD_CALLARGS_N`), `HUD_STOPAT=<pc>` (`HUD_STOPAT_FROM=<tick>`), `HUD_RAMWATCH=<lo>-<hi>`
(`HUD_RAMWATCH_N`), `HUD_PORTLOG=<file>` (ports 0..0x1F), `HUD_SPI_LOG=<n>`, `HUD_PROFILE=1` (`HUD_PROFILE_N`), `HUD_DUMP=<addr>:<len>`.

## 9. Open items

1. What starts the HMI: the terminal-state signal (section 5b: the message that writes the word at 0x2A32C, with its alive counter and check byte), the power state 0x2BE90 (stays 0
   in the lab run), the ignition pin's meaning, the NvM contents.
2. The display interface (section 7); look at what the unit does after item 1 is solved.
3. NvM block format of the first memory (a valid image would also give the car's real settings).
4. Which frames the unit transmits (identifiers and cycle times); a transmit log in the runner would show them.
