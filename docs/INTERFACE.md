# HMIEmu interface contract

HMIEmu runs real instrument cluster and head-up display firmware, taken from the user's own PSdZ data folder, and shows what
it draws. This file is the contract between the three parts: the core (Python package `hmiemu`), the board models
(`boards/`), and the desktop app (`app/`, Electron). Change this file first, then the code.

## Rules

1. **No vendor data in the repository.** No firmware bytes, tables, strings, pictures, coding data, keys, VINs, logs or lists
   copied or extracted from vendor files. Everything of that kind is read from the user's PSdZ folder at set-up time and kept
   in the work folder (outside the repository). What the repository may hold: our own code, and facts we found written in our
   own words (an address, a message id, a signal's position). Rendered pictures of a cluster are vendor artwork: not in the
   repository.
2. **Black box.** A running family is reached only through what the real unit has on its connector: power, CAN, MOST,
   Ethernet (SOME/IP), video in. Nothing in the app or in the public commands writes memory, sets breakpoints or forces a
   state. Debug switches may exist for developers (`--dev-*`), never used by the app.
3. **Nothing is installed without the user's say.** `doctor` only reports and proposes; `install` does it when the user asks.
4. **No personal data and no dates in the repository.** No names, e-mail addresses or user names of people, no paths or names of the machines the work was done on, no calendar dates:
   a document says what is known now, not when it was found. `tests/test_no_vendor_data.py` checks it.
5. **License.** PolyForm Noncommercial 1.0.0 (`LICENSE`, `NOTICE`); the QEMU board models in `boards/qemu/` are GPL-2.0-or-later because they are built into QEMU. Anything taken from another
   project is listed in `NOTICE` with its license first.

## Layout

    hmiemu/            Python package (the core)
      cli.py           command line, one function per command below
      families/        one module per family: detection, requirements, set-up steps, run recipe, ports
      psdz.py          reading a PSdZ folder (KIS database, SWFL containers)
      setup/           unpackers and image builders (run at set-up, write only to the work folder)
      run/             runners (CPU emulators' drivers), link bridges, renderers
      ports/           CAN, MOST, SOME/IP, video end points
    boards/qemu/       QEMU board models (C) and their build script
    app/               Electron app
    docs/              INTERFACE.md, ARCHITECTURE.md, PORTS.md, PSDZ.md, families/<family>.md
    tests/

Work folder: `~/.hmiemu/` by default (`--work DIR` or `HMIEMU_WORK`). Per family: `<work>/<family>/`.

## Families

| id | what |
|---|---|
| `mini-f5x-hud` | MINI F5x cluster with HUD (two processors: FR and ARM) |
| `mini-f5x-basic` | MINI F5x basic cluster (one FR81S-class processor; no run yet) |
| `bmw-nsi-basic` | BMW i3 basic cluster, Nippon Seiki (one MB91460-class FR processor; no run yet) |
| `bmw-jci-basic` | BMW F25 (X3) / F2x basic cluster of Johnson Controls (one FR processor of the MB91460 class; no run yet; the firmware restarts itself every 0.8 s in the lab script) |
| `bmw-f3x-6wa` | BMW F2x/F3x cluster, option 6WA, with or without HUD |
| `bmw-6wb` | BMW 6WB full digital cluster (FR and MIPS / VxWorks) |
| `mini-digital` | MINI digital cluster (IC Mid G3.5; the graphics unit on QEMU, the function processor a stand-in; power and MOST ports) |
| `g30-mid` | G-series "IC Mid Evo" |
| `g30-high` | G-series "IC High" with HUD |
| `rr-bo` | Rolls-Royce G-series cluster `IC_RR-BO` (the IC High platform) |
| `supra-mid` | Toyota GR Supra cluster `IC_MID-BO_G4` (the IC High platform; chassis J29, series S18T) |
| `g-basis-g45` | G-series basic cluster `IC_B-G4_5` ("GEN4.5 Basis"; series S15A and S18A) |
| `hud-03` | the separate head-up display control unit `HUD-03` of the F07, F10, F11, F12, F13 and F25 (one FR processor; it draws no picture) |
| `bmw-i8` | BMW i8 full digital cluster `KOMBI-FPK_BO02` (Fujitsu Emerald graphics SoC; not running a picture yet, support `none`) |
| `ct-halo` | "Halo" single-chip clusters (`KOMBI-CT_M_RD1`, `KOMBI-CT_B_RD1`, `IC_BASIS-CT`); set-up only, no `run` yet |

## Commands

All commands: `python -m hmiemu <command> ... --json`. With `--json`, standard output carries only JSON lines (one object per
line); anything else goes to standard error. Exit code 0 on success.

### `scan <psdz folder>`

    {"event":"scan","psdz":"<folder>","families":[
      {"id":"g30-high","name":"G-series IC High","displays":["cluster","hud"],"ports":["power","can","someip","video"],
       "support":"full|partial|none","how":"...","note":"...","variants":[
         {"name":"<logistic name as found>","units":[{"kind":"swfl","id":"0000xxxx","version":"1.2.3","file":"<path>","present":true}]}]}]}

Units found in the database but with no file in the folder have `"present":false`. Clusters and HUDs that match no family are
listed with `"id":null,"support":"none"` (and no `how`).

`support` says what `run` does with the family: `full` = every processor of the unit runs the real firmware, every display it has is drawn, and the inputs and the head unit's content work;
`partial` = `run` exists and draws or reports something, with known gaps; `none` = no `run` yet (set-up or developer scripts only; the app offers no Choose button). `how` is one or two sentences on how the family
runs (which processors run the real firmware, on which emulator, what is played by a stand-in, which ports); `note` is "Works: ... Missing: ..." in the words of the family document's state section. The app shows
the supported families first (`full`, then `partial`), then the others.

Each family also has `"cars":[{"chassis":"G30","name":"5 Series Sedan"}, ...]` (the chassis codes of the cars its parts are built into, as far as the database says: [PSDZ.md](PSDZ.md)
section 7; `name` is null for a code HMIEmu has no name for; the list can be empty), and each variant `"cars":["G30", ...]` (only the codes; left out when empty).

### `doctor <family>`

    {"event":"doctor","family":"g30-high","ok":false,"requirements":[
      {"id":"qemu","name":"QEMU 9 with the HMIEmu boards","why":"runs the graphics processor","present":false,
       "version":null,"install":{"how":"build","commands":["..."],"size":"about 300 MB","time":"10 min"}}]}

### `install <family> [--only id,id]`

Runs the install steps of missing requirements. Progress lines `{"event":"progress","step":2,"of":5,"text":"..."}`, log lines
`{"event":"log","text":"..."}`, then `{"event":"done","ok":true}` or `{"event":"done","ok":false,"error":"..."}`.

Downloads come only from the pinned official host over https, with the certificate checked and the file's checksum compared to the pinned one. A Python without root certificates (the python.org
installers for macOS ship without them) is handled without switching the check off: the download is tried with the Python's own roots, then with `certifi` or the system's CA file, then with `curl`,
which uses the operating system's certificates. If none works the error says to run `Install Certificates.command` or install `certifi`.

Python packages (unicorn, numpy, Pillow, capstone) go only into the private environment `<work>/tools/venv`, never into the Python that started HMIEmu. So `setup`, `run`, `probe` and `bridge` run
again under that Python when it exists (or under `HMIEMU_PYTHON`, the one `doctor` checks), with the same arguments; `scan`, `doctor`, `install` and `controls` stay in the Python that started them.

### `setup <family> --psdz <folder> [--variant name]`

Unpacks the family's units from the PSdZ folder into the work folder and builds what the run needs (memory images, file
systems, coding). Where a family has more than one unit set, `--variant` (a logistic name as `scan` lists it) picks the set; `bmw-6wb` sets up the F10 / F25 units for
`KOMBI-FPK_BO...` and the F2x / F3x units otherwise, writes the choice to `<work>/bmw-6wb/variant.txt`, and `run` uses the set that was set up last. Same progress/log/done events as `install`. Running it again when nothing changed is quick.

For `bmw-f3x-6wa`, pass `--variant ct-m-01-no-hud` to both setup and run for the cluster without a head-up display.
It shares the CT_M_01 logistic name with the default HUD version. The explicit id selects a separate work directory
for each variant. The desktop app warns if the scan did not find unit 110b. Changing the 6WA variant requires a successful setup before running again.

### `run <family>`

For `bmw-f3x-6wa`, use the same `--variant` as for setup. The desktop app does this automatically.
Power-on clears both cluster and HUD pictures from the shared output directory. The no-HUD variant produces only the
640 by 160 cluster picture, combining text and colour buffers that can swap independently.

Starts the family and stays in the foreground until end of input or SIGTERM. Events on standard output:

    {"event":"ports","power":{"kind":"udp","port":47000},
       "can":[{"bus":"k-can","kind":"udp","port":47001}],
       "most":{"kind":"udp","port":47002},
       "someip":{"kind":"ip","address":"127.0.0.1","sd_port":30490,"ports":{"30502":47010},"note":"..."},
       "video":{"kind":"udp","port":47003,"width":864,"height":480}}
    {"event":"state","state":"booting|running|stopped","text":"..."}
    {"event":"frame","display":"cluster","n":12,"width":1920,"height":720,"path":"<work>/<family>/out/cluster.png"}
    {"event":"can","bus":"k-can","id":"1A1","data":"0011223344","dir":"tx"}     (frames the unit sends)
    {"event":"log","text":"..."}

A family without a display (`hud-03`) writes no `frame` events; it reports what its outputs do with the `outputs` event below.

    {"event":"outputs","t_ms":5528,"awake":true,"backlight":{"0":0.0,"1":0.0,"3":0.0},"mirror":{"steps":1460,"moving":false}}
    (hud-03 only; sent when a value changed, at most ten times a second, and once at the start of the run)

`t_ms` is the unit's own time in milliseconds (its instruction count at an assumed 16 MHz, not wall-clock time). `awake` is true from the moment the unit has sent its
own network-management frame. `backlight` has one number for each pulse-width output the firmware drives (channel numbers as the firmware counts them), the
duty as a fraction 0.0 to 1.0 of the output's period; an output that is stopped is 0.0. `mirror` is the stepper motor that moves the mirror (the head-up display's
position): `steps` is the net number of half steps since power-on (positive = the direction the unit drives first), `moving` is true while steps follow each other.
The same values are written whole (write to a temporary name, then rename) to `<work>/hud-03/out/outputs.json` with the `can` frames sent last. A `can` event of
this family may carry `"text"`, a short description of the frame (only for frames whose meaning is known).

Only ports the family really has are listed. A frame file is written whole (write to a temporary name, then rename). With `--raw-pictures` (QEMU families) every picture is also
written as `<work>/<family>/out/<display>.rgb` and the frame event carries `"raw":"<that file>"`: 16 bytes (`HMRG`, width, height, picture number; 32-bit little endian)
and width x height x 3 bytes, R G B, top row first, for a viewer that draws the picture itself (the app does, with WebGL); the file always holds the newest picture, so a
reader may find a newer one than the event's `n`. The PNG then follows four times a second instead of with every picture (a tool that reads the PNG sees an older picture). The same
`ports` object (plus `"pid"` of the run) is written to `<work>/<family>/run/ports.json` for outside senders such as `probe`.

`hud-03` is started by `run` (power and CAN ports; one FR processor on the FR runner; its EEPROM is the file `<work>/hud-03/eeprom.bin`, kept between runs; the unit boots
at power-on and goes quiet until another node's network-management frame arrives).

`bmw-6wb` is started by `run` (power, CAN and MOST ports; the pictures of the MIPS runner's graphics accelerator, the newest of each display,
written whole to `out/cluster.png` and `out/hud.png`). `mini-f5x-hud` is started by `run` too (power, CAN and MOST ports; the ARM side on the QEMU board
minijade, pictures from the live renderer `hmiemu/run/jadelive.py`: `out/cluster.png` 320 x 320 and `out/hud.png`, the HUD's 512 x 128 content before the
windscreen warp), and so is `bmw-f3x-6wa` (power, CAN and MOST ports; `out/cluster.png` 640 x 160, optional `out/hud.png` 512 x 128). The lab recipe (`hmiemu/families/<family>/run_live.sh` with `LIVE=1`; also usable for `bmw-6wb`) opens
their `can` port and, where the family has one, their `most` port with the same datagrams as `run`, emits the same `ports` event and writes the same
`ports.json`, with `"pid"` of the port process and `"lab":true`; outside senders treat it as a running instance. The file is removed when the lab run ends.

The unit starts as on a bench with only the supply connected: `run` feeds nothing (no CAN, no ignition, no speed). The `state`
text says what the unit is waiting for (for example "waiting for bus wake-up"). A power `off` ends the emulators (`state`
`stopped`, text "supply off"); `on` starts them again. A child process that ends by itself gives `state` `stopped` with the reason.
Developer switch, never used by the app: `HMIEMU_RUN_LIMIT=<seconds>` ends a run after that time.
Developer switch of the guidance gate (`probe ... guidance`, `bridge ... --guidance`): `HMIEMU_DEV_SOMEIPLOG=<file>` gets a line for every SOME/IP message the gate passes. Developer switches of `g30-high`, `rr-bo` and `supra-mid`, never used by the app: `HMIEMU_DEV_KGDB=<port>` opens QEMU's debugger port on the function processor (as `HMIEMU_DEV_GDB` does on the graphics unit), `HMIEMU_DEV_GPATCH="<hex HMI virtual address>:<hex bytes> ..."` changes a copy of the graphics unit's RAM image for the run, and
`HMIEMU_DEV_NAVI_BOTH=1` changes the HMI's statechart tables in that copy so that the head-up display's navigation and the instrument display's own guidance panel are on together (the HMI
keeps them apart otherwise; docs/families/g30-high.md, section 7.6).

### `controls <family>`

Prints the family's controls (`hmiemu/families/<family>/controls.json`): how an outside sender produces ignition, speed, engine
speed and gear on the family's bus. The schema is [CONTROLS.md](CONTROLS.md). With `--json` one line.

### `probe <family> <what> [values] [--for S] [--port N] [--period MS] [--direction right|left|straight] [--street TEXT] [--distance TEXT] [--target cluster|hud]`

For experimental guidance on the 6WA without HUD, set `HMIEMU_DEV_6WA_MOST=1` on the guidance probe.
The session event confirms transmission only. Default controls stay unchanged.

An outside sender that uses only the announced ports of a running instance: `ignition on|off`, `speed <km/h>`, `rpm <n>`,
`gear <P|R|N|D|...>`, `can <hex id> <hex data>`, `guidance`; held cyclically until SIGTERM or `--for`. With `--json`:
`{"event":"sent",...}` per message, `{"event":"probe",...}` and `done`. `guidance` uses the MOST port where the family's controls have a
`guidance` section of transport `most` (`--port` is then the MOST port), or the SOME/IP port with transport `someip` (`g30-mid`, `g30-high`: a session on service B006 and the
external guidance writer, as `bridge livi --guidance` uses it; without the writer the command ends with `done` `ok` false and says how to get it), and reports
`{"event":"guidance","state":"waiting|network|session|manoeuvre|shown|cleared|failed","text":...}`. Without options it drives a demonstration route that counts down; `--direction`,
`--street` and `--distance` (for example `1.4km` or `300 m`) show one fixed manoeuvre that stands still; `--target hud` (only where the controls' `guidance` has `hud_select`: the MINI digital cluster) first selects the HUD for the navigation (HUDSelection). See [CONTROLS.md](CONTROLS.md), section 2.

### `bridge livi <family> [--socket PATH] [--ignition] [--guidance] [--video] [--video-source drawn|aa-cluster] [--aa-tap PORT] [--for S] [--port N]`

An outside sender like `probe`, whose values come from a head unit's software instead of the command line: **LIVI**, the open-source
CarPlay and Android Auto head unit (github.com/f-io/LIVI). It uses only what `probe` uses: the CAN port the run announced
(`<work>/<family>/run/ports.json`, or `--port`). Nothing else of the run is touched.

The command connects to LIVI's core socket, reads LIVI's telemetry (the values that LIVI's own senders push into it: a driving
simulator, an OBD adapter, a phone, `livi-core telemetry set`) and keeps the family's CAN messages going for every signal of
`controls.json` that LIVI has a value for. The mapping is in [CONTROLS.md](CONTROLS.md), section 3.

- The socket is `--socket`, else the environment variable `LIVI_CORE_SOCKET`, else `$XDG_RUNTIME_DIR/livi/core.sock`, else
  `<temporary folder>/livi-<user id>/core.sock` (LIVI's own order). LIVI does not have to run yet: the command reports `waiting` and
  tries again every 2 seconds, also after LIVI has ended.
- A signal is sent only while LIVI holds a value for it. When the field is removed, or the connection to LIVI ends, the signal's
  messages stop (a cluster then shows what it shows for a missing message). `--ignition` also holds the ignition signal on until the
  command ends; without it the command does not send ignition, so that another sender (the app's panel, `probe ignition on`) can.
  Two senders must not send the same message: their alive counters would disturb each other.
- LIVI's navigation (road, manoeuvre, distance, ETA, lanes) is read and reported as `navigation` events. With `--guidance` it is also
  drawn: on the families with a SOME/IP port (`g30-mid`, `g30-high`) the command opens a route-guidance session on service B006 through
  the announced SOME/IP port (`ric_create`, `ric_initialize`, repeated every 3 seconds until the cluster answers, which can take
  minutes after the run's start), and keeps a guidance sender running that speaks SOME/IP over TCP to a local port of the command, which
  hands each message to the UDP end point of B006 and the answers back (the run's SOME/IP port does not carry TCP). The sender is **not part
  of HMIEmu** (its route template is captured vendor data): it is the host build of the head unit software's guidance writer, found at
  `HMIEMU_KOMBI_HOST`, else `<work>/tools/kombi_host/kombi_host`; if neither exists the command ends with `done` `ok` false and the
  command that builds it, and builds nothing itself (rule 3). The sender is driven through its standard input: `man ...` lines
  convert LIVI's manoeuvre (type, angle, driving side, distance, text, lanes) with the sender's own tables, `tick ...` lines hand over the
  converted guidance every 500 ms while LIVI guides and once with "no guidance" when it stops. A family without a SOME/IP port, or a run
  that announces none, gives `done` `ok` false.
- With `--video` (which implies `--guidance`) LIVI's manoeuvre is also sent as a picture, the way the car's head unit sends its high-guidance
  picture: the command does the head unit's part of the display-sink hand-over (service B009 DisplaySink): it sends a discovery message to
  `sd_port`, waits for the offer of B009, connects to the `tcp` port 30503, subscribes to event group 1 naming that connection, and answers every
  event 8001 (the cluster asks for a picture of a size for a display: selection 0 = head-up display 277 x 160, 1 = instrument display 620 x 313)
  with the request-without-answer 0001 "sink switch complete" carrying that selection; the subscription is renewed every 10 seconds. Then it
  sends frames of 864 x 480 pixels to the `video` port (pieces as above): row 0 holds a header (frame number, display, content type: PORTS.md,
  section 6), the picture (the manoeuvre's pictogram, the distance and the road, drawn by the command itself with Pillow, transparent where
  nothing is drawn) starts at row 1 at the top left, a frame goes out when the picture changed and at least once a second, with a new frame
  number each time. The guidance sender must be the build that names the picture-in-picture resource in its route (`kombi_host_pip`, built
  as run_guidance.sh builds it with PIP=1): `HMIEMU_KOMBI_HOST_PIP`, else `<work>/tools/kombi_host/kombi_host_pip`. A run without `someip` or
  `video` ports gives `done` `ok` false. `--video-source aa-cluster` (implies `--video`) sends **Android Auto's own cluster map** instead of the drawing:
  the phone declares a second display, the instrument cluster, and Google Maps draws a separate map for it (the head unit software NBT-AAD does the same
  on a real G30). LIVI receives it as H.264; a LIVI helper built with the **video tap** (LIVI patch `livi-aa/src/tap.rs`, not in LIVI's releases) copies
  the phone's video to 127.0.0.1:`--aa-tap` (default 47980) when LIVI is started with `LIVI_VIDEO_TAP=<port>`; a record is u32 LE length of the rest, u8 channel
  (3 the main screen, 19 the cluster), u64 LE timestamp, H.264 in Annex B form, and a late client first gets the last codec configuration and the frames since the
  last key frame. The command asks LIVI (core action `show`, screen `cluster`, front `cluster`) to show the cluster content, because the phone sends the stream
  only then, and puts the screen back to what it was at the end. The stream goes through an `ffmpeg` child (on the PATH or `HMIEMU_FFMPEG`; nothing is installed:
  without it the command ends with `done` `ok` false) that decodes it and scales and crops it to the picture size the cluster asked for, at most 8 pictures a second;
  each goes into a frame as above (opaque, row 1, top left). Events: `{"event":"video","state":"tap",...}` when the tap is reached. Events: `{"event":"video","state":"waiting|subscribed|requested|sending","text":"...","selection":0,"width":277,"height":160}`.

Events: `{"event":"livi","state":"waiting|connected|gone","text":"...","version":"<LIVI version when connected>"}`;
`{"event":"signal","name":"speed","value":73.0,"source":"speedKph","clamped":false}` for every change of a signal (`value` null when
the signal stopped); `{"event":"navigation","active":true,"roadName":"...","afterRoadName":"...","maneuverText":"...","maneuverDistanceText":"...","maneuverType":7,
"turnSide":1,"etaText":"..."}` when a field of it changed; a signal the family does not have is reported once as
`{"event":"signal","name":"gear","unavailable":"<the reason from controls.json>"}`; with `--guidance`
`{"event":"guidance","state":"waiting|session|shown|cleared|failed","text":"..."}` (`waiting`: the cluster has not answered the session yet;
`session`: opened; `shown`: the sender reports the guidance as drawn; `cleared`; `failed`: the sender reports a failure or ended). At the end (`--for`, SIGTERM or Ctrl-C):
`{"event":"bridge","family":...,"sent":{<message>: <frames sent>}}` and `done`. A family without a controls file, no running
instance, or a CAN port that is not announced gives `done` with `ok` false.

### `bridge idemu <family> [--url URL] [--follow-ignition] [--ignition] [--guidance | --forward] [--raw-can] [--raw-most] [--most-network] [--can-tcp PORT] [--video] [--left-hand-traffic] [--for S] [--port N]`

The same bridge with **IDEmu** as the source: an emulator of the BMW iDrive 5 / 6 head unit (NBT Evo) that runs the head unit's own software with a virtual car (CAN
signals, GPS route). The cluster family is the car's instrument cluster, the head unit the car's head unit; the two emulators are joined by this command only, through what each
announces (HMIEmu: the run's ports; IDEmu: its web interface, `GET /api/cluster`, answered 409 while no iDrive 5 / 6 environment runs).

- The web interface is `--url`, else the environment variable `IDEMU_URL`, else `http://127.0.0.1:8765`. IDEmu does not have to run yet: the command reports `waiting` and tries again
  every 2 seconds, also after IDEmu or its environment has ended; the events are `{"event":"idemu","state":"waiting|connected|gone","text":"..."}`.
- Values: IDEmu's `vehicle_speed` (km/h) is the family's `speed`, `engine_rpm` is `rpm`, `gear_position` (0 P, 1 R, 2 N, 3 D) is `gear` (reported unavailable where the family has no
  gear signal, as for LIVI) and `terminal_state` is the ignition: with `--follow-ignition` the ignition signal is on for terminal 15 and 50 (value 69, 85) and off for terminal 30
  and R (0, 65); `--ignition` holds it on instead. Everything else of the virtual car has no signal in a controls file yet. Events `signal` and `navigation` as for `bridge livi`
  (`source` of the ignition is `terminal_state`). The values are polled four times a second.
- Navigation (`--guidance` and `--video` work as for LIVI; `--video-source aa-cluster` is LIVI's and refused): the guidance the head unit's software gave IDEmu's **virtual Ethernet
  cluster** (`eth_kombi`: what the head unit's CarPlay route guidance or a test tool sends to the G-series cluster's service B006) while it holds one, else the **next turn of the
  virtual GPS route** (`gps.turn`: left, right or U-turn within 2 km, its distance in metres). Both are handed over in LIVI's words (type, distance text, road) to the same guidance
  writer; the cluster's direction numbers (6 left, 7 right, ...) are turned back into the iAP2 manoeuvre types the writer takes (1 left, 2 right, ...). Lanes are not carried.
- `--forward` (implies `--guidance`, not with `--video`) hands over **the head unit's own frames** instead: no writer is used. Once the guidance session on service B006 is open (as
  above) the command tells IDEmu's virtual Ethernet cluster the port of its TCP gate (`POST /api/cluster/upstream {"port": N}`, IDEmu's docs/API.md); from then on every SOME/IP frame
  the head unit's software sends to its cluster (`librghook-kombi` in the CarPlay process, through the serial relay to the virtual cluster) is also handed, unchanged, to the gate,
  and the emulated cluster's answer goes back to the head unit's software in place of the virtual cluster's own OK. The frames are still decoded in IDEmu (`navigation` events, the
  `eth_kombi` part of `/api/cluster` with `forwarded` and `upstream_errors`). If the gate does not answer, IDEmu answers locally and the connection goes on without it. The setting is
  repeated when IDEmu's environment is restarted (a new `connected` event) and taken back at the end. Only the guidance port is relayed: the display sink (B009, 30503) is not, so
  there is no picture-in-picture from the head unit. Event `{"event":"guidance","state":"forwarding",...}` when IDEmu took the port.
- "Ethernet" for the head unit: IDEmu's head unit has no network card (the software sees a serial port that relays TCP and UDP to the host's loopback, `src/netmux`), so nothing like
  an Ethernet link to the cluster exists inside it. The head unit's route-guidance sender (`librghook-kombi` in its CarPlay process) connects to its own `127.0.0.1:30502`, which the
  relay hands to IDEmu's virtual cluster on the host; this command reads what that cluster received and plays it to the emulated cluster. The head unit's SOME/IP frames themselves do not
  reach the emulated cluster (they are decoded and drawn again by the writer); forwarding them unchanged to the command's TCP gate would need an upstream option in IDEmu's virtual cluster.

- `--raw-can` passes **IDEmu's CAN bus as it is**: IDEmu's CAN text server (`ID#HEXDATA` lines; its TCP port from `GET /api/run/status`, or `--can-tcp`) delivers every frame the virtual car puts on the
  bus, each goes unchanged (id, extended bit, data) to the family's CAN port, and every frame the unit sends comes back to that port's sender and goes onto IDEmu's bus as a received frame. No signal of
  the command's own is sent then (no speed, rpm, ignition; `--ignition` and `--follow-ignition` are refused). The final `bridge` event has `raw`: `can_to_cluster`, `can_from_cluster`,
  `can_ids_to_cluster`, `can_ids_from_cluster` (hexadecimal ids, eight digits when extended), `most_to_cluster`, `most_from_cluster`. Events `{"event":"raw","bus":"can","state":"connected|gone"}`.
- `--raw-most` passes **the head unit's MOST messages to the cluster as they are**: IDEmu keeps the messages its head unit software sends to the cluster's function blocks (HUD terminal 0x82, 0xE0, 0xE1) in a
  ring of the last 4000 (`GET /api/most/tap?since=N`, IDEmu's docs/API.md), the command polls it and sends each message, in order, to the family's MOST port as one datagram (device = the message's source,
  function block, instance, function, operation type, length, data: the contract above); a command that starts late gets what the ring still holds, the set-up the head unit made at start. Answers of the cluster's
  terminal are counted (`most_from_cluster`) but not given back: IDEmu's own virtual terminal still answers the head unit, so that it is not held up. The family needs a MOST port (`mini-f5x-hud`, `bmw-6wb`, `mini-digital`; the last has no CAN port, so `--raw-most` alone works for it: `bridge idemu mini-digital --raw-most --most-network`, started at once with the run); `g30-mid`,
  `g30-high` have none (their guidance goes by SOME/IP: `--forward`).

- `--most-network` (with `--raw-most`; needs the family's `guidance` settings: `mini-f5x-hud`, `bmw-6wb`) plays what a cluster with a HUD terminal needs on the ring before it takes terminal calls, the way
  `probe <family> guidance` does but **without drawing anything** (`hmiemu/ports/most_net.py`): the network master (FBlock 02, source from the settings) says the configuration is OK every 2 seconds until the cluster asks the central
  registry, answers its registry questions for the navigation (52/00) and the picture-format request 52/CFF. The head unit's calls are then relayed **in order, one every `gap_ms`** of the settings (200 ms for the MINI; the cluster's
  stack takes them one by one, which is also why `--raw-most` alone paces them, at 100 ms without settings), and **not before the cluster has asked for the navigation**; what was said earlier is replayed from IDEmu's ring. Events
  `{"event":"most","state":"waiting|network|session","text":"..."}`, and `raw.network` in the final `bridge` event. Two senders must not play the master: not together with `probe ... guidance`.

**Seen with the head unit's HUD probe**: IDEmu's F54 environment (CarPlay Advanced Settings plugin, its option "CarPlay directions in HUD" switched on in the HMI menu: the plugin's MOST client attaches at once, no restart) and
nbtevo-carplay-advanced's `tools/hud_probe.sh` copied into the head unit (`idemu push`), next to a live `mini-f5x-hud` (the lab recipe `run_live.sh` with `LIVE=1`, ARM on QEMU, FR on the C runner) with
`bridge idemu mini-f5x-hud --raw-can --raw-most --most-network`. The cluster woke from IDEmu's own `f5x` CAN frames (11,704 taken from the live port), attached to the network, asked the registry and the navigation, and the probe's
calls (`colours`, `concave mini`: 160 messages of FBlock 82/0, functions 204, 210, 219, 21B, 21D, 220) reached its MOST port unchanged. The HUD picture drawn from them: the probe's filled square in the picture box and the colour index printed as digit
`5` (the run ended at 90 s of the cluster's virtual time, which processes the calls slowly, before the later stages). The probe's own "cluster answers" are IDEmu's virtual terminal's: the emulated cluster's answers do not come back (its terminal
answers go by MOST High over the packet channel, section 4.3 of PORTS.md). **Order matters**: in a first run the bridge was started about 30 seconds after the cluster's run; the function processor then took **no** frame from the live CAN port (0 of
about 900 KB written; the cluster still attached to the network, so the ARM side ran); started at once, when the run announced its ports, it took them all. Not understood; start the bridge as soon as the ports are announced. The pictures of this recipe are written only
when the run ends (`r_*.png`).

**Seen with `--raw-can` and `--raw-most`** (an IDEmu MINI F54 environment): both relays work as a link: 24,827 frames in 60 seconds reached the port of `mini-f5x-hud` byte for byte (its port layer
`hmiemu/ports/live_ports.py`, no emulator behind it), and 14 MOST messages. **What IDEmu's side carried at first did not drive a cluster** (its original CAN profile, kept as `idemu`): its virtual car's frames had the identifiers 0AA, 130, 1B4, 1D0, 2CA, 2F8, 2FC, 349 and 410 to
415 (E-series numbers and IDEmu's own, `idemu/data/can_signals.json`; its head unit does not read the bus, it gets the car's data over MOST and DSI), none of the ones the clusters listen to (12F and 1A1 for the MINI, 03C and 510 for the
G30, docs/PORTS.md section 3). On the emulated `g30-high` the frames started the function processor (the emulation starts at the first frame) and 25 frames of 560 came back, but the cluster stayed black except for the odometer line: no vehicle state
and no network management reached its receive groups. And the head unit sent the cluster nothing but four `Notification` subscriptions of function block E0 (repeated): the HUD terminal calls (0x82) come only from a
route guidance (the BMW navigation, which IDEmu does not have, or a CarPlay route through the CarPlayMenu plugin or `librghook`), which was not running. So the raw link carried what the two sides really said, and what they said was not
meant for each other. **IDEmu now has CAN profiles with the real messages** (its `f5x` and `g30`, chosen by the environment's car; IDEmu's docs/CLUSTER_HUD.md, "Mensagens do CAN virtual"): the messages of docs/PORTS.md section 3.2
with their alive counters and checksums, byte for byte what this project's message builder makes (IDEmu's test compares them frame by frame).
**Seen with them**: IDEmu's F54 environment on the `g30` profile (`IDEMU_CAN_PROFILE=g30`) through `bridge idemu g30-high --raw-can` brought the emulated G30 cluster up complete, with no signal of the bridge's own:
speed and rpm set in IDEmu's CAN tab (87 then 140 km/h, 2600 then 4300 rpm) showed as 88 and 141 km/h and the needles at 2.6 and 4.3. On the `f5x` profile (the F54's own) 7,948 frames reached the port of `mini-f5x-hud` with right checksums and counters
(0 to 14); the MINI cluster itself was not running. Raw MOST needs a head unit that guides.

**Seen with `--forward`**: the same environment and the emulated `g30-high`; the head unit's guidance sender (the host build of its `kombi.h` code, aimed at IDEmu's virtual cluster the
way the relay does it) sent a right turn counting down from 400 m with the road "Ring Road": IDEmu decoded it (right, 168 m, 126 frames, none refused) and handed all 126 to the cluster with no error;
the sender saw the cluster's answers (`guidance drawn`) and the HUD showed the road and 168 m. The relay and the head unit's own process were not in that run (no CarPlay session; the F54 environment
has the sender installed only when its CarPlay set-up is done).

**Seen**: an IDEmu MINI F54 environment (iDrive 5, from its saved state) next to the emulated `g30-high`: speed 87 and rpm 2600 set in IDEmu's CAN tab showed on the cluster (88 km/h,
the rev needle at about 2.7) and in the HUD; a GPS route with a left turn in IDEmu gave `navigation` events counting down from 1100 m, the guidance session opened and the writer reported the
guidance drawn: the HUD showed the distance and the street. The head unit's own guidance (`eth_kombi`) was not seen: no CarPlay session was run, and IDEmu has no G-series environment here (a G30
environment of iDrive 6 needs firmware this machine has not been tried with). Tests: `tests/test_idemu_bridge.py` against a stand-in of the web interface.

## Ports

Local UDP, one datagram per message, on 127.0.0.1. Port numbers are picked by `run` and announced in the `ports` event.

- **power**: one text datagram: `on` or `off` (permanent supply, terminal 30). Ignition is *not* here: the unit learns the
  terminal state from the bus, as in the car.
- **can**: 16 bytes, the Linux `can_frame` layout: id (32 bit, little endian, bit 31 = extended), length (1 byte), 3 padding
  bytes, 8 data bytes. One port per bus. Frames the unit sends go to the sender of the last datagram received on that port.
- **most**: control messages: device (2 bytes), function block, instance, function id (2 bytes), operation type, length
  (2 bytes), data. Big endian.
- **someip**: plain SOME/IP and SOME/IP-SD over UDP at the announced address, as on the car's Ethernet. `sd_port` is the
  service discovery end point; `ports` maps the unit's own UDP ports to the local ports that reach them. Send to `sd_port` first:
  from then on the unit's discovery messages come to the sender, with their endpoint options rewritten to the local end points.
  Endpoint options a sender puts into its own messages (its address and port) are translated, so events and answers come back to it.
  `tcp` maps the unit's own TCP ports to local TCP ports: a program that connects to one is connected to that port of the unit (the run
  opens a TCP connection of its own on the unit's network and hands the bytes both ways; a unit that refuses the connection closes the
  local one). An endpoint option that names a TCP end point of a local program (127.0.0.1 and the local port of its connection to a `tcp`
  port) is translated to the run's end point of that connection, so that events the unit sends over it come back on it. Only ports the family's unit
  listens on answer; TCP on the unit's network assumes a link without loss (no retransmission).
- **video**: frames for the picture-in-picture input, in pieces (a frame is larger than one UDP datagram): each datagram is
  4 bytes width, 4 bytes height, 4 bytes frame number, 4 bytes byte offset of the piece in the frame's pixel data (big endian),
  then that piece of the BGRA pixels (rows top down, 4 bytes a pixel; at most 8192 bytes a piece keeps below the host's datagram
  limit). A frame is taken when all its width x height x 4 bytes have come; it is laid top left into a picture of the announced
  `width` x `height` (the rest transparent black) and replaces the input until the next frame.

## App

Steps the app walks through: choose PSdZ folder -> `scan` -> choose family -> `doctor` (list what is missing, each with an
Install button -> `install`) -> `setup` -> `run`. While running: the cluster and HUD pictures (from `frame` events), a
power switch, and the bus panels, which talk to the announced ports only.
