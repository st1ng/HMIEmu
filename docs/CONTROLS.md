# Controls: how an outside sender drives a family

Each family that has a vehicle bus has a file `hmiemu/families/<family>/controls.json`. It says, in our own words and as data, how a sender
on the bus produces the states a driver would produce: ignition (terminal state), vehicle speed, engine speed, gear or selector display. The app
builds its bus panel from it, and the `probe` command (an outside sender, like a test bench) uses the same file. `python -m hmiemu controls
<family> --json` prints it.

The file holds facts written in our own words (identifiers, positions, factors, the description of a checksum); no firmware bytes. It is
checked against the code and the family documents; a signal is marked `"verified": true` only after its effect was seen in a picture of a run.

Terms: a **message** is one CAN frame kind (identifier and layout); a **field** is a group of bits in it; a **signal** is what a panel offers
(ignition, speed...) and names the messages and field values that produce it. Bit numbers count from bit 0 of byte 0 upwards (bit 8 is bit 0 of
byte 1).

## 1. The file

```
{
  "family": "<family id>",
  "schema": 1,
  "buses":     [ {"name": "k-can", "port": "can", "bitrate": 500000, "note": "..."} ],
  "checksums": { "<algorithm name>": { ... } },
  "messages":  [ <message>, ... ],
  "signals":   [ <signal>, ... ],
  "guidance":  { <guidance> },
  "not_available": { "<signal name>": "why there is none for this family" }
}
```

- `buses[].name` is the bus name of the `run` command's `ports` event (`can[].bus`); `port` is the kind of port (`can`).
- `not_available` lists signals of the usual set (ignition, speed, rpm, gear, guidance) that the family does not offer, with the reason; a panel
  shows them disabled, `probe` answers with the reason.
- `guidance` (optional) is what `probe <family> guidance` needs to send route guidance as a head unit would. Two transports: `"transport": "someip"` (the G-series
  clusters: `service` B006, hmiemu/someip_guidance.py: a guidance session on the run's SOME/IP port and the external guidance writer, which is not part of HMIEmu) and `"transport": "most"`
  (the F-series HUD terminal, hmiemu/most_guidance.py): `source` (the sender's MOST address, hex), `fblock` and `instance` of the terminal,
  `names` (`cic` or `nbt`, the element name set, hmiemu/ports/hudterm.py), `dialect` (`6wb` or `f54`: how some calls are laid out), `registry` (the `"<fblock>.<instance>"` the sender answers for in the
  central registry), `handles` (hex: `frame`, `street`, `distance`, `unit`, `arrow`, `bar`), `arrow_box` (width and height of the arrow's
  surface) or `arrow_area` (`[x0, y0, x1, y1]`, the part of it that shows), `gap_ms` (between two calls), `update_ms` (between two route steps); with `inlet` `batch` also `settle_s` (from the cluster's first registry question to the set-up Sets) and
  `draw_after_s` (the latest start of the drawing after the set-up; it starts as soon as the set-up is out and the cluster has asked for the picture format).

### 1.1 Message

```
{
  "name": "speed_1A1", "label": "Vehicle speed",
  "bus": "k-can", "id": "1A1", "extended": false, "length": 5, "cycle_ms": 20,
  "init": "0000000001",
  "fields":   [ <field>, ... ],
  "counter":  {"start_bit": 8, "length": 4, "min": 0, "max": 14},
  "checksum": {"algorithm": "bmw-crc8", "byte": 0, "data_id": "0x00C5"},
  "note": "..."
}
```

- `id`: hexadecimal identifier; `extended` (default false) for 29-bit identifiers. `length`: data length in bytes. `cycle_ms`: the repetition
  time a sender should keep (0: sent once).
- `init`: the frame's bytes before any field is set (hexadecimal, `length` bytes). Constant parts of the message (for example a byte that
  must be 01) are in it.
- `counter` (optional): an alive counter. It counts from `min` to `max` and starts again, one step per frame sent; the firmware ignores or
  drops frames whose counter does not change.
- `checksum` (optional): the algorithm (a key of `checksums`), the byte that carries it, and the data identifier the algorithm starts with.
  The checksum is computed last, after the fields and the counter are set.

### 1.2 Field

```
{"name": "speed", "start_bit": 16, "length": 16, "byte_order": "little", "factor": 0.015625, "offset": 0,
 "unit": "km/h", "min": 0, "max": 400, "values": {"2": "running"}, "kind": "ascii", "default": "...", "note": "..."}
```

- Physical value = raw value x `factor` + `offset`; the raw value is an unsigned integer of `length` bits.
- `byte_order` `little`: the field's lowest bit is bit `start_bit`, and higher bits follow in increasing bit numbers (across bytes: low byte
  first). `big`: only for byte-aligned fields: the field fills `length / 8` bytes from byte `start_bit / 8`, most significant byte first.
- `kind` `ascii`: the value is text, one character per byte, padded with spaces (`byte_order` big). `default`: the value used when a sender
  does not set the field.
- `values`: names of raw values (for enumerations); `min` / `max`: the physical range a sender may use.

### 1.3 Signal

```
{"name": "ignition", "label": "Ignition", "kind": "enum",
 "states": {"on":  {"send": [{"message": "network_management_510"}, {"message": "vehicle_state_03C", "fields": {"vehicle_state": 10}}]},
            "off": {"send": []}},
 "verified": false}

{"name": "speed", "label": "Speed", "kind": "number", "unit": "km/h", "min": 0, "max": 260,
 "message": "speed_1A1", "field": "speed", "with": {"other_field": 1},
 "requires": [{"signal": "ignition", "state": "on"}], "verified": true}
```

- `kind` `enum`: each state names the messages to send (cyclically, at their `cycle_ms`) with the field values to set. An empty list means
  "send nothing" (for example ignition off when the unit learns it from the absence of messages).
- `kind` `number`: one field of one message carries the value; `with` sets other fields of the same message to fixed values.
- `requires`: other signal states that must be present for the display to take this one (the sender keeps both going).
- `verified`: true only if the effect was seen in a picture of a run (the family document says what was seen).

### 1.4 Checksums

```
"bmw-crc8": {"kind": "crc8", "polynomial": "0x1D", "reflected": false, "final_xor": "0x00",
             "description": "Start the register at 0, feed the data identifier low byte first, then its high byte, then the message's
                             bytes from byte 1 to the last; the register is the checksum, written into byte 0."}
```

The description is the definition; the other keys are its parameters for a generic implementation. `probe` implements the algorithms named
here (hmiemu/probe.py).

## 2. Using it

A sender (the app's panel, `probe`, any test bench) keeps every message of every active signal going at its cycle time, with the counter
advancing and the checksum recomputed per frame, and sends each frame as a 16-byte `can_frame` datagram to the run's CAN port. The unit
answers on the same port (INTERFACE.md).

`probe` does exactly that:

    python -m hmiemu probe <family> ignition on|off
    python -m hmiemu probe <family> speed <km/h>
    python -m hmiemu probe <family> rpm <n>
    python -m hmiemu probe <family> gear <P|R|N|D|...>
    python -m hmiemu probe <family> can <hex id> <hex data> [--period MS]
    python -m hmiemu probe <family> guidance [--direction right|left|straight] [--street TEXT] [--distance TEXT]

Options: `--for SECONDS` (default: until SIGTERM or Ctrl-C), `--port N` (the CAN port; default: from the ports the run announced, which the
run also writes to `<work>/<family>/run/ports.json`), `--json`. Several probes may run at the same time (for example one holding ignition on and
one sending speed). With `--json` it prints one `{"event":"sent","bus":...,"id":...,"data":<first frame>,"period_ms":...,"message":...}` per
message, then `{"event":"probe",...,"sent":{<message>: <frames sent>}}` and `{"event":"done","ok":true}`; a signal the family does not have gives
`{"event":"done","ok":false,"error":"not available for this family: ..."}`.

`guidance` is the phone-navigation case. With a `guidance` section of transport `most` (`bmw-6wb` and `mini-f5x-hud`, in `run` and the
lab run; `dialect` gives the call layouts the cluster checks, `arrow_area` the arrow's box) the probe sends to the run's MOST
port and plays the network master and the navigation: Configuration.Status OK until the cluster asks the central registry, the registry's
answer for the navigation (52/00), the answer to the cluster's picture-format request (52/CFF), then the HUD terminal's start and a made-up
route that it drives at 90 km/h: street, distance and unit, the distance bar and an arrow (right, left, straight), one leg after the other
(the arrow is cleared with ImageRemoveAllItems, 0x220, and drawn again). The cluster asks for the picture format once a run; a probe started
later begins five seconds after the first registry question. On SIGTERM it hides everything it showed. Events (`--json`):
`{"event":"guidance","state":"waiting|network|session|manoeuvre","text":...}`, then `probe` with the messages sent and received, and `done`.
The terminal's own answers go by MOST High, which the emulation does not carry, so whether a call was drawn is seen only in the pictures.
Families without guidance give the reason from `not_available` (F3x: no MOST).

## 3. Other sources of the values: `bridge livi` and `bridge idemu`

`bridge livi <family>` (INTERFACE.md) is a sender that takes the values from LIVI, the open-source CarPlay and Android Auto head unit, and
sends them like `probe` does: the same controls file, the same messages, counters and checksums, only to the announced CAN port. LIVI keeps a
store of vehicle data ("telemetry") that its own producers fill (a driving simulator, an OBD adapter, a phone, its command `livi-core telemetry
set`); any program that connects to LIVI's core socket receives the store's current content and every change of it.

Source of the knowledge: LIVI's crates `livi-core-proto` (messages and state, protocol number 11) and `livi-core-client` (a reader of the
socket), and its document TELEMETRY.md (field names and units). That the section `telemetry` holds the pushed fields under these names was
confirmed in LIVI's source (its dashboard reads `speedKph` from it, and the core's own test shows a push arriving as a patch of
`["telemetry", <field>]`). What is **unverified**: the whole command has run only against a stand-in of the socket made for the tests, not
against a running LIVI; the first check with a real one is to start LIVI, run `livi-core telemetry set speedKph=73 rpm=2500` and see
`livi` and `signal` events.

The socket carries messages as a 4-byte length (little endian) followed by that many bytes of JSON. The client sends `hello` (`protocol`,
`client`); the core answers `welcome` with the whole state (`state`, one object per section, the section `telemetry` holds the pushed fields
by their LIVI names), then `patch` messages whose `ops` are `set` or `remove` of a path of keys. A `refused` message ends the connection.

| LIVI field (section `telemetry`) | signal of the controls file | conversion |
|---|---|---|
| `speedKph` (number, km/h) | `speed` | none; values outside the signal's `min` and `max` are limited to them |
| `rpm` (number, 1/min) | `rpm` | none; limited likewise |
| `gear` (number: -1 reverse, 0 neutral, 1 to 10 manual gears; or a string: `P`, `R`, `N`, `D`, `S`, `M1` to `M10`) and `reverse` (true wins over `gear`) | `gear`, an `enum` signal | `R`, `N`, `P` stay; `D`, a number from 1 and `M<n>` become `D`; `S` becomes `DS` if the family has that state, else `D`; a state the family does not have is not sent |

LIVI has no field for the terminal state; the ignition signal is held on only when asked (`--ignition`). The other fields of the store (lights,
temperatures, doors, GPS) have no signal in any controls file yet; the `can` fields (a frame by identifier) are not forwarded, because a frame
for a unit with its own alive counters should come from one sender only.

LIVI's section `navigation` (road name, manoeuvre type and text, distances, ETA, lane guidance) is read for `navigation` events. With
`--guidance`, on `g30-mid` and `g30-high` it is also drawn (INTERFACE.md; docs/SOMEIP.md, section 5, has the session). The phone's fields go
to the external guidance writer's own conversion (hmiemu/guidance.py has the command protocol):

| LIVI field (section `navigation`) | writer input |
|---|---|
| `active` true and `maneuverType` (the phone's manoeuvre type, an integer) | guidance on; the manoeuvre's type |
| `turnAngle` | exit angle, positive = right (0 when LIVI has none) |
| `--left-hand-traffic` | driving side 1 (else 0); LIVI's `turnSide` is not used: its meaning is not confirmed |
| `maneuverDistanceText` ("450 m", "1.2 km") | the distance text and, converted, the metres to the manoeuvre |
| `afterRoadName`, else `roadName` | the road shown |
| `laneGuidance` entry with the index `laneGuidanceIndex`, unless `laneGuidanceShown` is false | the lanes (status, highlighted angle, angles) |

Every 500 ms while LIVI guides the writer is stepped; when `active` turns false (or LIVI ends) it is stepped once with "no guidance" and
again every 500 ms, up to ten times, until it reports the guidance as removed. **Seen on the emulated `g30-high`** (a stand-in of LIVI's socket, the
real writer): the session opened within about 40 seconds of the run's start, all 335 guidance messages of a 4-minute run were answered OK, and the HUD drew
the street, the distance counting down from 300 m, and the speed from CAN. **No manoeuvre arrow** was drawn by the cluster itself for any manoeuvre type; with `--video`
the arrow of the bridge's own picture (hmiemu/ports/pip_picture.py: the manoeuvre's pictogram, in the instrument display also the distance and the road) appears
in the HUD through the display-sink hand-over (families/g30-high.md, section 9, has what is known). **Seen with a real Android Auto session** (LIVI v10.5.0, wired USB, a Xiaomi Mi 11 and a TCL 30,
Google Maps): `maneuverType` 11 ("Proceed to the route", the start of a route), 49 ("Slight left") and 1 ("Turn left"), `turnSide` 1, `roadName` set (for the start
"toward <street>"), `afterRoadName` and `turnAngle` empty, `maneuverDistanceText` "47 m"; the writer's conversion drew a half left and a left arrow
(the numbers follow the iAP2 list, so LIVI hands Android Auto's manoeuvres over in that numbering). **Unverified:** the same for CarPlay sessions, and
`turnSide` (not used).

`bridge idemu <family>` (INTERFACE.md) takes the values from IDEmu's virtual car instead (`GET /api/cluster` of its web interface) and presents them as the LIVI fields above, so
the tables apply: `vehicle_speed` is `speedKph`, `engine_rpm` is `rpm`, `gear_position` (0 to 3) is `gear` P, R, N, D, and `terminal_state` is the ignition with `--follow-ignition`
(69 and 85 on, 0 and 65 off). Its navigation is the guidance of the head unit's route-guidance sender as IDEmu's virtual Ethernet cluster decoded it (cluster direction, distance and
unit, road), else the next turn of the virtual GPS route; the cluster's direction numbers are converted back to the iAP2 manoeuvre types (6 left becomes 1, 7 right becomes 2,
8 and 9 U-turn become 4, 14 and 15 roundabout become 6, 28 and 29 exits become 8 with an angle of -30 or 30, ...), because the writer takes those. Seen with an IDEmu MINI F54 environment:
speed and rpm on the emulated `g30-high` cluster and HUD, and a GPS route's left turn counting down in the HUD (INTERFACE.md). With `--forward` the head unit's own frames reach the cluster unchanged
(tested with the host build of the head unit's sender; a real CarPlay session was not run).
