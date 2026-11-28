# Architecture

How HMIEmu is put together and how one run is assembled. The contract between the parts (layout, commands, events, ports) is [INTERFACE.md](INTERFACE.md);
this document does not repeat it. Family knowledge is in [families/](families/); what the ports carry is in [PORTS.md](PORTS.md).

Module names below are the names of the lab tools they came from (for example `armrun`, `mipsrun`, `gdc`, `vivrender`); the folder is the one INTERFACE.md assigns. The
family's folder `hmiemu/families/<id with underscores>/` (its run recipes `run_*.sh`, its example CAN files, and the family module) is the authority for which pieces a family uses and with which settings; if a file name here and the tree differ, the tree wins.

Terms: an **emulator** here is a program that executes the firmware of one processor (QEMU, Unicorn, or a Java core); a **board model** is the set of device models around a
processor (interrupt controllers, timers, serial ports, flash, GPU...); a **runner** is the program that drives an emulator and holds the board model; a **link bridge** joins
the emulators of the two processors of one cluster; a **renderer** turns what the graphics processor was told to draw into pictures.

## 1. The parts

| part | where | what |
|---|---|---|
| core | `hmiemu/` (Python) | command line, family modules, reading PSdZ data, set-up, starting and supervising a run, the ports, events |
| set-up | `hmiemu/setup/` | unpackers (SWFL, NORboot, NAND images, file tables), image builders (memory images, NAND and NOR images, stand-in boot blocks, stand-in memories) |
| runners | `hmiemu/run/` | FR runner, ARM runner, MIPS runner, QEMU launchers, link bridges, renderers |
| ports | `hmiemu/ports/` | UDP end points for power, CAN, MOST, SOME/IP, video; translation between the port's datagrams and each runner's own input; the feeders and stand-ins that speak to them (CAN frame feeder `can_feed`, HUD terminal script writer `hudterm` and `hudseq`, interface-chip stand-in `inic`, video frame writer `pip_frames`) |
| board models | `boards/qemu/` | two QEMU boards in C (`minidig`: i.MX6 graphics unit, `minikss`: Cortex-R5F function processor) and the script that builds QEMU with them |
| developer tools | `hmiemu/dev/` (and the debugger client in `hmiemu/run/`) | analysis helpers: link decoders, tracing, record patching, id extraction, triage; never used by the app |
| app | `app/` (Electron) | walks scan, doctor, install, setup, run; shows frames; bus panels talk to the announced ports only |

Everything the firmware needs from the vendor is read from the user's PSdZ folder at set-up time and lives in the work folder (`~/.hmiemu/<family>/`); the repository holds only code and our
own written facts (rule 1 of INTERFACE.md).

### Families and the emulators they use

| family | function processor | graphics processor | link | renderer |
|---|---|---|---|---|
| `mini-f5x-hud` | FR runner (MB91460 core, Java) | ARM runner (ARM926, "Jade" board) | serial byte stream, lock-step socket | Coral display-list executor (`gdc`) |
| `bmw-f3x-6wa` | FR runner | ARM runner (ARM926, DMA link) | two serial pairs, 50-byte DMA blocks, lock-step socket | `gdc` |
| `bmw-6wb` | FR runner | MIPS runner (64-bit MIPS, VxWorks) | clocked serial with two handshake lines, 64-byte blocks, lock-step socket | accelerator-list executor inside the MIPS runner |
| `mini-digital` | ARM runner (Cortex-R5), **not yet joined** | QEMU board `minidig` | SPI link; the function processor is played by a script | Vivante command-stream renderer (`vivrender`, `vivgl`) |
| `g30-mid` | QEMU board `minikss` | QEMU board `minidig` | SPI link through files and named pipes | `vivrender` |
| `g30-high` | QEMU board `minikss` | QEMU board `minidig` | SPI link through files and named pipes | `vivrender` |

## 2. How a run is put together

`run <family>` does, in this order:

1. The family module reads `<work>/<family>/` (images, memory contents, coding), checks the requirements `doctor` lists, and builds the command lines of the emulators.
2. The **ports** are opened on 127.0.0.1 and announced in the `ports` event (only those the family has).
3. The **emulators** are started as child processes: one per processor. Each has a **time limit** (a watchdog that kills it; see section 9) and writes a log that the core tails.
4. The **link bridge** between the two processors is started (a socket pair, files with named pipes, or the runner's own thread, by family). Bridges keep the processors in step in simulated
   time: each side sends the bytes it transmitted together with its time in milliseconds and waits until the other side's time has caught up. The step size is part of the family's
   recipe (the 6WB needs an eighth of a millisecond; a coarser step breaks the link).
5. CAN datagrams from the port are written into the CAN controller model of the processor that has the controller (a file of frames, a growing input file, or a socket), at the pace the
   bus would have (one frame per 0.25 ms on the G30 boards; the FR runner schedules frames by due time). Frames the cluster sends are read back and become `can` events.
6. The **renderer** consumes what the graphics processor emits (display lists, accelerator lists or the recorded Vivante command stream) and writes a picture file per display; a `frame`
   event follows each time a file is complete (written under a temporary name and renamed).
7. `state` events report `booting`, `running`, `stopped`; a family's time to the first picture is minutes (section 9).

What is the family's responsibility: the **recipes** (which images at which addresses, which device models, which stand-ins, which timing), kept in the family module and in the family
document. What is the core's: starting, supervising, translating ports, events.

**Developer switches.** The lab tools were controlled by environment variables and options (`HUD_*`, `MIPS_*`, `MINIDIG_*`, `MINIKSS_*`, `--poke`, `--inject`, `--link-play`). In
HMIEmu they are `--dev-*` options of `run` and never used by the app. They include writes to memory (to set a coding bit by hand), forced register values, injection of messages
to a dispatcher, record and replay of a link. **Setting coding by hand through memory is a lab technique**: HMIEmu's set-up step is meant to put coding into the unit's storage images where
the format is known (see section 8).

## 3. FR runner (function processors of the Fujitsu FR family)

Used by `mini-f5x-hud`, `bmw-f3x-6wa`, `bmw-6wb`. A Java program on the FR core of the Nikon firmware tools (an open-source emulator with a decoder for the FR instruction set;
Java 17 is enough). It loads a raw image at an address, starts at its reset vector (or a given entry), treats every peripheral register as memory unless a device model is switched on, and
reports registers touched and where time went. Device models, each found by a firmware that needed it:

- **Interrupts**: periodic interrupt sources by vector and period from a start tick (`<vector> <period>` pairs); the MB91460 interrupt levels (one register at 0x440 + (vector - 16) / 2
  for two vectors); the delayed interrupt (a 1 written to DICR requests vector 63, the kernel's task switch); setting a timer's underflow flag and an external interrupt's request flag
  with the request; handlers found through the live vector base.
- **CAN**: a Bosch C_CAN with 32 message objects behind two interface register sets; frames from a file with periods and offsets (an alive counter and a CRC byte can be generated per
  message), or live from the run's CAN port (`HUD_CAN_LIVE=<prefix>`: `<prefix>.in` read as it grows, frames the unit transmits written to `<prefix>.out`; the line format is that of
  the minikss board, `hmiemu/run/livefile.py`). A decoder of the objects written at 0xC000.
- **A/D converter** (start bit and result registers, end interrupt); **EEPROM**: Microwire 93Cxx on a port, or serial memories on clocked serial channels (chip selects on port bits;
  25-series behaviour with 2-byte addresses, status, write enable); contents from a file, saved back to a file.
- **Bit-search module** (the OSEK scheduler's data and result registers); **boot ROM stand-in**: a jump out of the image is a reset (back to the entry, memories kept) or, for a configured
  address range, a call that returns at once; **free-running timer** with its overflow flag.
- **Link ports**: serial channels with FIFO (transmit and receive interrupts), DMA channels (`HUD_DMA`), the MINI's byte-stream link with its 32-bit sum, the 6WB's clocked slave USART with a
  select line as external interrupt and a request line as a port bit. Bytes sent are written to a file or sent over the lock-step socket.
- **Speed aids**: a counted delay loop in RAM is found by its bytes and carried out at once; periodic interrupts and CAN frames are scheduled by due time; 60 million steps take about 3 s.
- Timing: the FR clock is counted in ticks; 50,000 ticks = 1 ms on the MINI.

**The C runner (`hmiemu/run/fr/`, `FR=c` in the families' `run_live.sh`).** `frcore.c` is an FR instruction interpreter written for speed (a switch over the
instruction words, direct access to a flat memory, a callback for register addresses); it reproduces the Java core instruction for instruction, including
each instruction's cycle count, its delay slots and its interrupt entry (checked with `hmiemu/dev/frcompare/`: per-instruction state compared over 100 to
200 million instructions on the three FR images and on generated random-instruction images, with and without interrupts; the Java core's own deviations
from the chip are kept and marked "Java core:" in the source). `frrun.c` is HudRun's host part in C: the same command line, the same `HUD_*` settings for what
the families' scripts use (the link ports and socket, DMA, the C_CAN, the SPI memories, the 6WB's link and select pin, the free-running timer, the reload
counters, bit search, the delayed interrupt, the boot-ROM stand-in, the delay-loop shortcut, the schedule and live CAN, pokes) and HudRun's tick loop in the
same order, so a run ends in the same state as HudRun's (checked: 200 million ticks MINI, 100 million F3x and 6WB, identical end state, CAN, DMA and task-switch
counts). The Microwire EEPROM, the A/D converter, the CAN sweep, scripted link bytes and the tracing switches stay in HudRun. Build: `cc -O2 -std=gnu11 -o frrun
frrun.c frcore.c` (`HMIEMU_FRRUN`, else `$HMIEMU_WORK/tools/frrun/frrun`). Speed: about 50 million ticks a second with the devices (the bare core about 270
million), against about 3 million for HudRun.

## 4. ARM runner (ARM926, Cortex-A9 and Cortex-R5)

Used by `mini-f5x-hud` and `bmw-f3x-6wa` (ARM926 with the Fujitsu "Jade" peripheral set), and by the function processor of `mini-digital` (Cortex-R5). A Python driver on Unicorn (the CPU
emulation library). Loads files at addresses, maps RAM, treats any other address as a register page (counted and reported), and inverts a register that is polled many times unchanged (a generic aid
that modelled devices are exempt from). Modes: `--cpu` selects the core; `--vectors` takes exceptions through a table at the start of the image (as the chip's boot ROM does) for Cortex-R5.

- **Device models** (ARM926 / Jade): three interrupt controllers with cascade (flag, level mask, vector register, per-source levels), dual timers (tickless kernel), 16550-style serial ports
  with transmit-empty interrupts, two I2C controllers (every byte acknowledged), the Coral graphics controller (takes display lists, signals "done" and both vertical syncs), a DMA controller with
  transmitter and time-out timers (F3x), MediaLB (MOST) controller with an **INIC stand-in** (port messages, status reports the firmware waits for, the MOST High limit described in the family
  document), and a replay of a recorded link.
- **Interrupt delivery**: the processor's exceptions are taken as the processor does (IRQ, system calls, aborts, undefined instructions) because Unicorn only reports them; the kernel runs with the MMU on.
- **Injection**: when the processor is in user mode in the application, its registers are kept, a message and a branch-to-self are put below the stack, a dispatcher is called, and the registers are
  restored (a developer facility used for the MINI's HUD terminal).
- **Fast mode**: runs in slices of 1000 instructions with devices looked at between slices (64 instructions while an interrupt request stands). 215 million steps take about 10 s instead of 130 s.
  Block-numbered timings (frame signal, timer, link feed) become estimates.
- **Cortex-A9 and R5 particulars** (used for the QEMU-less, early work and for the MINI digital function processor): coprocessor reads Unicorn's model answers differently; a stale Thumb IT-block state
  after a hooked memory access (Unicorn 2.1.4) is cleared between slices. See [families/mini-digital.md](families/mini-digital.md).

## 5. MIPS runner (the 6WB's graphics unit)

A Python driver on Unicorn in 64-bit MIPS mode (little-endian, Toshiba "Capricorn"), with a C block hook compiled with the system's C compiler at first use. It runs the VxWorks 5.5 image through its
start-up, application and tasks. What it holds: the chip's registers at 0xFF1Fxxxx and 0xFF0Fxxxx with a fixed TLB entry; an interrupt entry stub at 0x9B000000; interrupt controller, system and auxiliary
timers; two serial ports (a console with the VxWorks shell and a debug port); the graphics accelerator (executes lists, takes time per list); the media processor's polygon lists; the DMA controller; two
display controllers with vertical sync; a CAN controller; MediaLB with the INIC stand-in; the link block and its two lines, joined to the FR runner over a socket. **Renderer inside**: it carries the
accelerator's lists out on the emulated video memory with numpy and writes pictures (the plane, the HUD frame, the second window, the HUD plane before its warp). Speed: C hook counts blocks and calls
Python only when a look is due; idle skipping; `--speed` runs the unit faster against its timers. A run of 14 simulated seconds takes about 30 to 45 s with link, 2 minutes with pictures on a busy
machine. Traps are in [families/bmw-6wb.md](families/bmw-6wb.md), section 11.

## 6. QEMU boards

QEMU is built from source with two boards of our own (`boards/qemu/`; the build script also applies small changes to QEMU's own files: it sets CBAR for one core, resets on the watchdog's software
reset bit alone, adds a hook for vectored interrupts on Cortex-R (`arm_vic_vector`), lets the A9 global timer count at 396 MHz from reset, and removes the translator's refusal of a `strex` with equal
registers). The version the runs were made with was 11.1.3; the build script pins the version used.

- **`minidig`** (i.MX6 graphics unit): QEMU's i.MX6 model plus NOR flash (units in a CFI chip for the High), NAND (GPMI with APBH DMA chains and BCH, a model of the chip behind it), SDMA, MediaLB,
  SPI slaves, a small IPU (60 frames a second, buffer switch, interrupt), the two Vivante cores' command processors and identity registers (3D, 2D and, for the Mid, a third VG core), a model of the
  VPU, a video input into the IPU's camera channel, GPIO request and ready lines, a link to the other board through files and pipes, a watchdog action switch, a clock state written after reset. The GPU
  model **does not draw**: it records the command stream to a file.
- **`minikss`** (Cortex-R5F function processor of the FCR4 family): memory (flash, RAM regions), the boot ROM exception table, the interrupt controller with vectored delivery, the OS timer and 16-bit
  timers, HS-SPI serial units (EEPROM and display-chip stand-ins, the link port), a Bosch C_CAN controller, GPIO, DMA, CRC, A/D, the remote handler ARH0 with the remote memories, the link to the other board.
- Debugger: QEMU's debug port with a small client (developer tool). A stop of either board changes the timing of the link; see the High's document, section 8.3.

## 7. Renderers

| renderer | for | what it consumes | notes |
|---|---|---|---|
| Coral display-list executor (`gdc`) | MINI F5x, F3x 6WA | the display lists the ARM runner logged and a copy of the graphics memory | written from the public MB86295S "Coral-LP" specification (chapter 8.9). Handles draw, copy and blend commands, polygons, textured trapezoids with the HUD warp. On the F3x it adds the memory base to copy command addresses |
| accelerator-list executor | 6WB | the graphics accelerator's 8-byte entries | inside the MIPS runner: surface-to-surface blends with 6 bits a channel, run-length bitmaps, rotation, warp with a table, fills, polygons from the media processor's lists |
| Vivante command-stream renderer (`vivrender`, `vivgl`) | `mini-digital`, `g30-mid`, `g30-high` | the recorded command stream of the 3D core | state tracking, the Vivante shader instruction set (turned into GLSL once per shader pair), triangles, blending, clear through the tile status ("fast clear", see [families/g30-high.md](families/g30-high.md) section 6), resolve into the display buffer, 4 x 4 tiled textures, line-stored textures (sampler mode 3). A software back end (slow) and a back end on the host's GPU (an off-screen OpenGL 4.1 context made through ctypes on macOS; a 20 s trace in about 2 s) |

## 8. Link bridges, set-up images, stand-ins

- **MINI F5x**: the FR runner and the ARM runner exchange transmitted bytes and their times over a local socket; the ARM side's own link message must come first (section 5 of the family document).
- **F3x 6WA**: the same sockets with block records (port index, length, bytes) instead of bytes; the FR runner and ARM runner both model the DMA link.
- **6WB**: a socket carrying line levels ("L"), 16-byte chunks ("D") and time ("T"); the bridge forwards on every edge of the request line and keeps the order of bytes and line changes.
- **G30 boards**: link files (`.in` and `.out`) with a pair of named pipes per direction so each side wakes the other at once; the Mid's link is bit-reversed per byte; the High's is 64-byte packets
  with CRC-32.
- **`mini-digital`**: a script plays the function processor against the QEMU board (transaction state machine, frame format, messages 1001, 2101, 1937).
- **Set-up images** (all built from the user's PSdZ units, written to the work folder): flat FR images; ARM unit overlays; the MINI's ARM boot-block stand-in; the VxWorks symbol table; NOR images
  with the High's file tables; NAND images for `mini-digital` (partition from the 6692 container), `g30-mid` (area 3 and the directory, 331a), `g30-high` (the ENBD file system, ECC computed by the firmware's own
  routines run in an emulator); Candera libraries are used as found; video clips decoded once (ffmpeg) for the Mid's VPU model; stand-in memories for the remote modules (zero except checked words, with the
  checksums the firmware computes).
- **Stand-ins for a head unit** (developer tools used by the bench): a SOME/IP peer (answers ARP, reads offers, sends requests, subscribes, a TCP gateway, the DisplaySink completion), a frame writer for
  the video input (test card or given pictures), a MOST stand-in script writer, a CAN frame feeder with alive counters and CRC bytes. The app's bus panels replace them at the ports.
- **Coding first**: units do very little without coding data. The set-up step is where coding belongs (storage images). Where the storage format is not known (MINI FR serial memories' coding blocks,
  the High's EEPROM), the lab wrote values into RAM; that is a dev switch, not a product feature.

## 9. Time, speed and limits

- Every emulator run needs a **time limit**: runs take **2 to 4 minutes** and begin with a full cold boot each time; a cluster that never connects its partner waits for ever. Both runners of a pair
  are stopped after a limit (default 300 s in the lab scripts); the function processor's runner is stopped shortly after the graphics unit's has ended.
- Measured on an Apple M1 Pro: FR core 60 M steps in 3 s; ARM926 fast mode 215 M steps in 10 s; F3x pair 2.5 minutes for 350 M FR ticks and 165 M ARM blocks; 6WB pair
  14 simulated seconds in 30 s to 2 minutes; G30 Mid: a 20 s trace of 13,000 draws renders in about 2 s on the host GPU; G30 High 80 s at least before a picture, 90 to 200 s typical.
- The G30 starts need seconds of patience between runs and are timing dependent; see the family documents.
- **What limits the picture rate of the QEMU families** (g30-high, measured on an Apple M1 Pro that was shared with other emulator runs): the renderer is not the limit (1,700 draws a second take about a third of one core; no piece ever waits). The emulated graphics unit is: QEMU runs its one core at 100 % while the HMI animates and finishes 15 to 33 frames a second (the real unit 60); in the idle HMI it finishes none. Earlier the pictures were saved at most four times a second per display (an interval of 0.25 s, encoded in the drawing loop); now 80 to 90 % of the pictures the unit finishes reach the app (19 to 22 a second at the peak, where the unit finishes 21 to 26 cluster pictures a second; the rest are dropped when both writing threads are busy). The boards' logs (`HMIEMU_DEV_BOARDLOG`, default on: 17 MB and 29 MB in 100 s) cost a few per cent of the frames and about 4 s of the first picture.

## 10. Requirements the `doctor` command lists (per family)

| requirement | for | note |
|---|---|---|
| Python 3 with `unicorn` and `numpy` | all except pure QEMU runs | installed into a virtual environment in the work folder |
| a C compiler | the NRV2B unpacker, the MIPS block hook | |
| Java 17 and the FR core source | the three FR families | compiled at install |
| QEMU with the HMIEmu boards | `mini-digital`, `g30-mid`, `g30-high` | built from source; large (minutes to build) |
| `ffmpeg` | `g30-mid` (welcome clips in the VPU model) | |
| an OpenGL 4.1 context off screen | the three Vivante families, for the fast renderer | macOS through ctypes; a software back end is the fallback |
| the user's PSdZ folder with the cluster units | all | see [PSDZ.md](PSDZ.md) |

Nothing is installed without the user's say (rule 3 of INTERFACE.md): `doctor` reports and proposes; `install` runs when the user asks.

## The run command (G-series and MINI digital families)

`hmiemu/run_cmd.py` holds one run: the ports (`hmiemu/ports/endpoints.py`: power, CAN to the minikss board's CAN files, video to the minidig board's live
video input; `hmiemu/ports/someip_gw.py`: the SOME/IP gateway station on the graphics unit's emulated Ethernet), the child processes
(`hmiemu/run/proc.py`, each in its own process group, all ended at the end), and the picture path: the minidig board writes its GPU command stream into a
named pipe, `hmiemu/run/spool.py` drains it into numbered pieces so that the emulator never waits, and `hmiemu/run/liverender.py` (vivrender / vivgl)
carries them out and keeps `<work>/<family>/out/<display>.png` current (written whole, then renamed; every picture the unit finishes while one of two writing threads is free, at most 50 a second per display, encoded in threads of their own so that the drawing never waits for the files; `HMIEMU_RENDER_STATS=1` makes it log where its time goes every 10 s; with `run --raw-pictures` it also writes raw RGB files that the app draws with WebGL in `app/renderer/gl-screen.js`, read in the main process by `app/lib/raw.js`: no PNG to encode or decode on the way to the screen). Per family, `hmiemu/families/<family>/recipe.py`
gives the set-up steps (run by `hmiemu/setup/steps.py`, skipped when up to date) and the emulators' command lines; the shell recipes `run_*.sh` stay as the
lab's developer tools. `hmiemu/probe.py` is an outside sender driven by the family's `controls.json` ([CONTROLS.md](CONTROLS.md)).

## QEMU board for the F-series ARM side (`minijade`)

`boards/qemu/minijade.c` runs the ARM side of `bmw-f3x-6wa` and `mini-f5x-hud` (Fujitsu MB86R0x "Jade", ARM926) on QEMU instead of the ARM runner:
`ARM=qemu` in the families' `run_live.sh` (the ARM runner stays the default). The instruction count is the clock (`-icount shift=<n>,align=off,sleep=off`:
F3x `shift=1`, MINI `shift=4`, whose firmware never idles). The board models what `armrun.py --jade` models: the three interrupt controllers, the dual timer
(F3x 39,842,000 counts a second for its 1 ms tick, MINI 444,444,400 for its 10 ms tick), serial ports, the DMA link blocks (receive time-out 1.9 ms, as the ARM
runner's 8,000 blocks), graphics controller display lists (`--gdc-log` format, read by `gdc.py`), I2C, the MediaLB device interface with the MOST interface
chip stand-in (`hmiemu/ports/inic.py`, served to the board by `hmiemu/ports/inic_server.py`) and the direct call of the MINI's MediaLB interrupt routine, and the
catch-all register space with inverted status waits. It runs in step with HudRun over the same link socket by the millisecond of virtual time.
`hmiemu/run/jade_flash.py` merges a unit's flash files (and the start-up memory values) into one image as the ARM runner loads them.

**Live pictures (`run mini-f5x-hud`, `run bmw-f3x-6wa`).** The board does not draw; `gdc.py` replays display lists on a memory copy, which grows with the run. With
`JADE_DUMP_MS` the board writes the graphics memory every half second of virtual time and the dump's time to `<dump>.at`; `hmiemu/run/jadelive.py`
keeps one memory copy for the whole run, lays each new dump into it except the rows the lists have drawn, carries out the lists up to the dump's
time (so the software's glyphs and pictures are those of that moment) and writes each display's buffer when it changed (of a buffer pair, the one
drawn last). The `jade` requirement checks that the QEMU binary has the board and was built from the current `minijade.c` (stamp next to it).

Speed: on its own the ARM side runs faster than real time. With HudRun on the FR side the FR runner set the pace (about 17 times slower than real time at
50,000 ticks a millisecond); with the C runner (`FR=c`) the F3x runs 12 s of virtual time in 24 s and the MINI's full run (17 s FR alone, then 16.5 s
linked) takes 51 s instead of 9.5 minutes. The 6WB (C runner, graphics unit still on the MIPS runner) runs its check in 12 s instead of about 5 minutes.

## The live bus of the F-series families

`run` starts `bmw-6wb` (C FR runner and MIPS runner), `mini-f5x-hud` and `bmw-f3x-6wa` (C FR runner and the QEMU board minijade with the live renderer
`jadelive.py`, above). The runners take CAN and MOST as
they come, through files that grow (`hmiemu/run/livefile.py`, the same line format as the minikss board's CAN files): HudRun `HUD_CAN_LIVE`, the 6WB's MIPS
runner `MIPS_CAN_LIVE` (the graphics unit's own CAN controller) and `MIPS_INIC_LIVE` (its interface chip stand-in), and the MINI's interface chip stand-in
`hmiemu/ports/inic.py` `INIC_LIVE`. With `LIVE=1` the families' `run_live.sh` start `hmiemu/ports/live_ports.py`, which opens the CAN and MOST UDP ports of
INTERFACE.md, bridges them to those files (`CanFileBridge`, `MostFileBridge`) and announces them in `<work>/<family>/run/ports.json`, so that `probe`,
`bridge livi` and the app's bus panels reach these units as they reach the G-series.
