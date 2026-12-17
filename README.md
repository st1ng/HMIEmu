# HMIEmu

HMIEmu runs the **real firmware of BMW and MINI instrument clusters and head-up displays** on emulators and shows the pictures they draw. The firmware is not
part of this project: it is read at set-up time from your own PSdZ data folder. HMIEmu gives the units what their connector gives them in the car (power, CAN,
MOST, Ethernet with SOME/IP, video in) and shows what comes out.

The use cases: seeing what a cluster or HUD does with a given vehicle signal, a navigation message or a picture-in-picture video, and developing head-unit software against a
cluster without a car.

> **Disclaimer.** HMIEmu is for **educational and research purposes only**. It runs on your computer and does not touch a car. Use it only with PSdZ data and
> firmware you are entitled to use, and in line with the law where you live. It comes with no warranty of any kind (see [LICENSE](LICENSE)).

## What it needs

- **Your own PSdZ data.** The cluster and HUD units exist only in a full PSdZ data set (not in reduced subsets); see [docs/PSDZ.md](docs/PSDZ.md). **Nothing from the vendor
  ships with HMIEmu** and nothing from it is copied into the repository: every image, memory, coding block and picture is built in the work folder (`~/.hmiemu/` by default; `--work DIR`
  or `HMIEMU_WORK` to change it).
- A Mac or a PC that can build and run emulators. The work so far was done on macOS (Apple silicon). Per family, `doctor` lists what is missing and how to get it: Python 3 with `unicorn`
  and `numpy`, a C compiler, Java 17 and the open-source FR core (the three families with a Fujitsu FR processor), QEMU built from source with HMIEmu's two boards (the three families
  with an i.MX6 graphics unit), `ffmpeg` (one family), and an off-screen OpenGL 4.1 context for the fast renderer. **Nothing is installed without your say**: `doctor` only reports and
  proposes, `install` runs when you ask.
- Time: every run is a full cold boot of one or two processors and takes **2 to 4 minutes** to a first picture.

## The families

"Both" means both processors of the unit run the real firmware, joined by their link. Details and findings: [docs/families/](docs/families/).

| id | unit | what runs today | pictures | document |
|---|---|---|---|---|
| `mini-f5x-hud` | MINI F5x cluster with HUD (FR and ARM) | both processors; CAN: terminal status, speed, speed limit, cruise arch, collision warning; route guidance in the HUD from the MOST port (`probe guidance`); `run` with the ARM side on QEMU | cluster 320 x 320, HUD content 512 x 128 | [mini-f5x-hud.md](docs/families/mini-f5x-hud.md) |
| `mini-f5x-basic` | MINI F5x basic cluster (one FR81S-class processor) | the real firmware runs its application (OS, two EEPROMs, CAN in and out, FPU code, stepper outputs); display is a Yamaha YGV641 sprite controller on the external bus (not modelled), nothing drawn yet | none yet | [mini-f5x-basic.md](docs/families/mini-f5x-basic.md) |
| `bmw-nsi-basic` | BMW i3 basic cluster, Nippon Seiki (one MB91460-class FR processor, external flash) | the real firmware starts, reads two serial memories, sets CAN up (30 objects) and runs with CAN in and out (2,300 frames sent in 60 s); display interface not found, graphics unit never read | none yet | [bmw-nsi-basic.md](docs/families/bmw-nsi-basic.md) |
| `bmw-f3x-6wa` | BMW F2x/F3x 6WA without HUD (`ct-m-01-no-hud`) or with HUD (`ct-m-01`, `ct-m-02` for F8x M) | Both processors run, ARM on QEMU. Speed comes from CAN with a stand-in calibration table. MOST guidance draws arrows and text on the no-HUD cluster. HUD routing still requires a debugger. C05 pictures are accepted but do not appear. Uncoded readings show placeholders. | cluster 640 x 160, optional HUD content 512 x 128 | [bmw-f3x-6wa.md](docs/families/bmw-f3x-6wa.md) |
| `bmw-6wb` | BMW 6WB full digital cluster (FR and MIPS / VxWorks); F2x / F3x (`KOMBI-FPK_BO03`) and F10 / F25 (`KOMBI-FPK_BO`, `setup --variant KOMBI-FPK_BO-KOMBI-BENZIN`); F01 / F10 era `KOMBI-L6BO` (`--variant KOMBI-L6BO-KOMBI-IK_HIGH_LL_B`, cluster 960 x 160 drawn: dials with scales, texts, car outline and service message; needles, HUD content not yet); Rolls-Royce `KOMBI-RRBO01` (`--variant KOMBI-RRBO01-KOMBI-IK_RR_LL_HUD`, cluster 960 x 160 drawn: car picture, service message, range, temperature; HUD content not yet) | both; speed, engine speed, gear, driving modes from CAN; HUD terminal calls (text, bars, bitmaps, polygons) through a stand-in MOST chip | cluster 1280 x 480, HUD 484 x 240 | [bmw-6wb.md](docs/families/bmw-6wb.md) |
| `mini-digital` | MINI digital cluster (IC Mid G3.5) | graphics unit on QEMU with a **scripted** function processor (power, MOST and a `link` port that carries ignition and speed as link messages); live speed; head-unit guidance (street, distance, arrow) drawn from MOST calls; function processor's firmware not yet joined | centre display 368 x 480 and the 480 x 240 HUD | [mini-digital.md](docs/families/mini-digital.md) |
| `bmw-jci-basic` | BMW F25 / F2x basic cluster of Johnson Controls (one MB91460-class FR processor) | the real firmware starts, builds its CAN objects, runs its operating system, reaches its awake power state, starts its storage drivers and talks to the device behind its 0x7200 job unit (a stand-in answers); it then restarts itself every 0.8 s and the display is not identified; no picture | none yet | [bmw-jci-basic.md](docs/families/bmw-jci-basic.md) |
| `g30-mid` | G-series "IC Mid Evo" | both on QEMU; speed and rpm from CAN; SOME/IP guidance drawn; HUD picture black; picture-in-picture request accepted, no window yet | 1280 x 480 | [g30-mid.md](docs/families/g30-mid.md) |
| `g30-high` | G-series "IC High" with HUD | both on QEMU; coded unit; HUD switches itself on and draws; guidance over SOME/IP in the HUD; picture-in-picture video in the cluster and in the HUD | cluster 1920 x 720, HUD 800 x 480 | [g30-high.md](docs/families/g30-high.md) |
| `rr-bo` | Rolls-Royce G-series cluster `IC_RR-BO` (the IC High platform) | both on QEMU, as `g30-high`; coded unit; speed needle and HUD speed follow CAN; guidance and picture-in-picture not tried | cluster 1920 x 720, HUD 800 x 480 | [rr-bo.md](docs/families/rr-bo.md) |
| `supra-mid` | Toyota GR Supra cluster `IC_MID-BO_G4` (the IC High platform) | both on QEMU, as `g30-high`; coded unit; digital speed follows CAN; guidance over SOME/IP and picture-in-picture video drawn in the instrument display; the HUD switches itself on and draws the speed | cluster 1280 x 480, HUD 480 x 240 | [supra-mid.md](docs/families/supra-mid.md) |
| `g-basis-g45` | G-series basic cluster `IC_B-G4_5` (GEN4.5 Basis) | graphics unit on QEMU against a **scripted** function processor (coding, vehicle state, safety messages); centre display drawn; no vehicle inputs yet | cluster 368 x 480, HUD 800 x 480 (black) | [g-basis-g45.md](docs/families/g-basis-g45.md) |
| `hud-03` | the separate head-up display control unit `HUD-03` (F07, F10, F11, F12, F13, F25; one FR processor) | the FR firmware from power-on: EEPROM, CAN wake-up and diagnosis, mirror stepper motor driven, backlight pulse-width outputs read back; the unit has no picture input: its cluster (the 6WA, set up and run beside it) draws the HUD picture, which is what the app shows; the backlight stays off with every input tried | the cluster's HUD content 512 x 128, and `outputs` events | [hud-03.md](docs/families/hud-03.md) |
| `bmw-i8` | BMW i8 full digital cluster (`KOMBI-FPK_BO02`; Fujitsu Emerald SoC, INTEGRITY) | both processors run joined by the real link; the HMI opens both displays and feeds its graphics core every frame; graphics core not emulated yet, no picture (support `none`) | none yet | [bmw-i8.md](docs/families/bmw-i8.md) |
| `ct-halo` | "Halo" single-chip clusters `KOMBI-CT_M_RD1` (2018 Mid Redesign), `KOMBI-CT_B_RD1`, `IC_BASIS-CT` | set-up and developer script; on one QEMU board the M4 runs its OS (calibration, EEPROM NvM, CAN), starts the A5 (INTEGRITY), the inter-core link runs and the HMI task cycles (one error patched as an experiment); the GPU gets no commands, no picture; no `run` | none | [ct-halo.md](docs/families/ct-halo.md) |

Other units seen in the data (the 2018 and 2019-on clusters) are listed with what is known in
[docs/families/other.md](docs/families/other.md). E-series clusters are not in PSdZ data.

None of the families is complete: coding data and the units' own storage contents (EEPROMs, calibration blocks) are the main gaps, and several memories are placeholders; each family
document has an "open" list and says honestly what is unverified.

## Quick start with the app

The app is an Electron program in `app/`. It walks through the steps: choose the PSdZ folder, `scan` (the families found are listed with the supported ones first, each with how it runs and what works and what is missing), choose a family, `doctor` (each missing item has an Install button), `setup`, `run`.
While running it shows the cluster and HUD pictures, a power switch and bus panels (CAN, MOST, SOME/IP, video) that talk to the announced ports only.

    ./start.sh

`start.sh` checks for Node.js (18 or newer) and Python 3 (3.9 or newer), installs the app's own packages (Electron) into `app/node_modules` when they are missing or changed, and
starts the app. It installs nothing else: the tools a family needs (QEMU, a compiler, Unicorn, ...) are installed from the app's `doctor` step when you press Install. On Windows run it
from Git Bash or WSL, or do what it does by hand: `cd app`, `npm install`, `npm start`.

`./start.sh --mock` starts the app against a mock core, without any firmware, to look at the interface (the same as `npm run start:mock` in `app/`); `--reinstall` installs the packages
again from scratch; `--help` lists the options.

## Quick start with the command line

All commands are `python -m hmiemu <command> ... --json`; with `--json` standard output carries only JSON lines. The commands and their events are defined in
[docs/INTERFACE.md](docs/INTERFACE.md).

    python3 -m hmiemu scan  <psdz folder> --json
    python3 -m hmiemu doctor g30-high --json
    python3 -m hmiemu install g30-high --json        # only when you want the missing requirements installed
    python3 -m hmiemu setup  g30-high --psdz <psdz folder> --json
    python3 -m hmiemu run    g30-high --json         # stays in the foreground; prints the ports and frame events

For a BMW 6WA without a head-up display, pass `--variant ct-m-01-no-hud` to both `setup` and `run` for `bmw-f3x-6wa`.
The HUD and no-HUD versions share the same CT_M_01 name. See the [6WA guidance example](docs/families/bmw-f3x-6wa.md#experimental-guidance-without-hud).

`run` announces its ports (power, CAN, MOST, SOME/IP, video: only those the family has) in its first event; send datagrams there. What each family does with each port, and which CAN
identifiers matter, is in [docs/PORTS.md](docs/PORTS.md).

To let a head unit's software supply the vehicle signals, `bridge livi` takes speed, engine speed and gear from a running
[LIVI](https://github.com/f-io/LIVI) (CarPlay and Android Auto head unit) and sends them to the run's CAN port; start LIVI, then:

    python3 -m hmiemu bridge livi g30-high --ignition --json
    livi-core telemetry set speedKph=73 rpm=2500      # any producer of LIVI's telemetry will do

With `--guidance` LIVI's navigation is drawn on the G-series clusters (`g30-mid`, `g30-high`) through the SOME/IP port. It needs the guidance
writer, which is not part of HMIEmu (`HMIEMU_KOMBI_HOST`, see `hmiemu/families/g30_high/run_guidance.sh`):

    python3 -m hmiemu bridge livi g30-high --ignition --guidance --json
    python3 -m hmiemu bridge livi g30-high --ignition --video --json     # also the manoeuvre picture over the display sink (needs the writer's picture-in-picture build)
    python3 -m hmiemu bridge livi g30-high --ignition --video-source aa-cluster --json   # Android Auto's own cluster map instead (needs LIVI's video tap and ffmpeg)

The same bridge takes the values from an emulated head unit, [IDEmu](https://github.com/herrbimmer/IDEmu) (an iDrive 5 / 6 environment of it running, its web interface on the default address): speed, rpm and gear of its
virtual car, the ignition from its terminal state, and navigation (the head unit's route guidance, else the virtual GPS route's next turn):

    python3 -m hmiemu bridge idemu g30-high --follow-ignition --guidance --json      # --url http://host:port for another address of IDEmu
    python3 -m hmiemu bridge idemu g30-high --follow-ignition --forward --json       # the head unit's own SOME/IP frames go to the cluster unchanged (no writer; needs IDEmu's /api/cluster/upstream)
    python3 -m hmiemu bridge idemu mini-f5x-hud --raw-can --raw-most --json          # IDEmu's own CAN frames and MOST messages to the cluster's ports unchanged (add --most-network: the head unit's HUD calls, e.g. nbtevo-carplay-advanced's hud_probe.sh, then draw on a live MINI) (with IDEmu's `f5x` / `g30` CAN profiles the frames are the ones the clusters take: docs/INTERFACE.md)

See [docs/CONTROLS.md](docs/CONTROLS.md), section 3, for the mapping and what is unverified, and [docs/INTERFACE.md](docs/INTERFACE.md) for both bridges.

## Documentation

| file | content |
|---|---|
| [docs/INTERFACE.md](docs/INTERFACE.md) | the contract: rules, layout, family ids, commands, ports |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | the parts, how a run is put together, one section per runner |
| [docs/PORTS.md](docs/PORTS.md) | what each port carries per family |
| [docs/PSDZ.md](docs/PSDZ.md) | finding and unpacking cluster and HUD units in a PSdZ folder |
| [docs/SOMEIP.md](docs/SOMEIP.md) | SOME/IP services and ids of the newer clusters |
| [docs/families/](docs/families/) | one document per family (what the unit is, memory maps, links, inputs, pictures, HUD, state) and `other.md` |
| [AGENTS.md](AGENTS.md) | rules for coding agents working in this repository |
| [LICENSE](LICENSE), [NOTICE](NOTICE) | the license, the parts under another license, what is not included |

## Credits

HMIEmu works with two other open projects, and its bridges would have nothing to talk to without them:

- **[IDEmu](https://github.com/herrbimmer/IDEmu)** (PolyForm Noncommercial 1.0.0): the BMW iDrive head-unit emulator. HMIEmu's `bridge idemu` takes the virtual car's speed, engine
  speed, gear, ignition and navigation from it, and passes its CAN frames, SOME/IP frames and MOST messages (the head unit's own HUD calls) to the emulated clusters. It is the head unit
  the guidance work in [docs/families/mini-digital-guidance.md](docs/families/mini-digital-guidance.md) was tried against.
- **[LIVI](https://github.com/f-io/LIVI)** (GPL-3.0): the open-source CarPlay and Android Auto head unit. HMIEmu's `bridge livi` reads LIVI's telemetry and navigation state over its core
  socket and drives the clusters' CAN signals and route guidance with them; how that socket's messages look was learned from LIVI's own source ([docs/CONTROLS.md](docs/CONTROLS.md), section 3).

No code of either project is included in HMIEmu (see [NOTICE](NOTICE)). Thanks to their authors and contributors.

## License

[PolyForm Noncommercial 1.0.0](LICENSE): free for personal, hobby, research and educational use, not for commercial use. The exceptions are the QEMU board models in
`boards/qemu/`, which are built into QEMU and are GPL-2.0-or-later like QEMU itself. Details, and the programs HMIEmu uses but does not include, are in [NOTICE](NOTICE).

Not affiliated with BMW, MINI or any other company named here. BMW, MINI, iDrive and the other product names are trademarks of their owners.

## Legal and scope

HMIEmu does not contain or distribute vendor software, data, pictures or keys. The pictures a run produces are the vendor's artwork and stay in your work folder. HMIEmu is a research and
development tool; it does not replace a car and makes no claim about the behaviour of real units beyond what the family documents say was observed.
