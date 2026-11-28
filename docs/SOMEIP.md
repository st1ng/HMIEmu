# SOME/IP in the newer BMW clusters

What the G-series and later clusters say and do on Ethernet. The families that use it are `g30-mid` and `g30-high` (run; see
[families/g30-mid.md](families/g30-mid.md) and [families/g30-high.md](families/g30-high.md)); `mini-digital` has no SOME/IP at all; the G-series
Basis ([families/other.md](families/other.md)) and the basic cluster `IC_B-G4_5` (`g-basis-g45`, [families/g-basis-g45.md](families/g-basis-g45.md); its graphics unit boots, without a SOME/IP port yet) have it in their images. Findings come from the strings and
code of the graphics-processor images, from probing the running firmware, and from two external sources named below. Anything not checked against a car
is said so.

Terms: **SOME/IP** is "Scalable service-Oriented MiddlewarE over IP", a request and notification protocol over UDP or TCP. **SOME/IP-SD** is its service
discovery, by which a server **offers** a service and a client **subscribes** to an event group. A **service** has an id (16 bits), **methods** and
**events** (method ids from 0x8000 up are events), an **instance** id and a major and minor interface version. **RIC** is the Remote Instrument Cluster
interface by which the head unit (HU) draws navigation in the cluster and the HUD. **FIBEX** is the XML description from which BMW generates the interface
code. **AVB** is Audio Video Bridging (stream-based video over Ethernet). **VLAN** is a tagged virtual network on the same wire.

## 1. Where it runs, and which images have it

On the **graphics side** (i.MX6 or Cortex-A5, INTEGRITY), not on the function processor. BMW's own stack ("SomeIP::Acceptor / Connection / ListenerSingleThread /
MulticastReceiver", "SomeIP-SD message extractor") lives in an address space of its own (`SomeIP_VAS`, task `SomeIP_Work`). The HMI talks to it through named local
channels (`fibex4services.<PACKAGE>.<Service>`, "Hmi SomeIP Interface", "SomeIP Integrator", "SomeIP Manager"). The interface code is generated from the FIBEX 4 description
(`FIBEX4_Ethernet_Export::BMW::...` in the 2018 images, `FBX_35UP::BMW::...` later). The function processor only knows of it by the name "Hmi SomeIP Interface".

| image | SOME/IP | services (stub = the cluster offers it, client = it uses the head unit's) |
|---|---|---|
| G-series Mid `3318` (2018) | yes | stubs: KombiInterface, KombiInterface_2, ConsumptionHistory, RICServiceGuidance, RICServiceList, DisplaySink; EnhancedTestabilityService |
| G-series Basis `410c` (2018) | yes | stubs: KombiInterface_2, ConsumptionHistory, RICServiceGuidance, RICServiceList |
| G-series High `3314` (2018) | yes (names only partly readable: the unit is packed in places) | "SomeIP::StubsBase", "SomeIPRic..", "SomeIP.ETS"; run: answers B006 |
| IC_B-G4_5 `5d44` | yes: "BMW Instrument Cluster SomeIP" | the above plus RICService2018, DisplaySink (client and stub), ConsumptionHistory2 and 3, ResetLogic and ResetLogic2, BcPersonal, DisplayDataServer (client), Showroom (client), StartupSync, TracingTriggerService, ResourceConsumer / ResourceProvider (distributed rendering), EthernetTestability |
| MINI digital `6690` | none: only the INTEGRITY TCP/IP stack | |

## 2. Network

- **Cluster address**: 160.48.199.96, netmask 255.255.255.128. In the runs of the 2018 images (Mid, High) the cluster also has an untagged address 160.48.198.96 (the High's kernel
  logs "init VLAN with tag 0x49 for IP 0xa030c760", i.e. VLAN 73) and answers SOME/IP **only on its tagged address**: a TCP connection to the untagged address gets no answer.
  The default MAC address the 2018 firmware uses is 00:10:8D:22:33:44.
- **VLAN**: the captures of the 2018 Mid and High images show **VLAN 73**; the strings of the newer image (`5d44`) name `vlan65` on `et0`, VLAN 65. (An early reading that
  all of them used 65 was based on strings only; behaviour wins.)
- **Service discovery**: multicast group 239.192.255.251, UDP port 30490. The cluster joins the group and, with its function processor running and the bus awake, sends offers once a second
  (ttl 3). With the graphics unit alone there is no SOME/IP traffic at all.
- The newer image also names the head unit 160.48.199.99 ("MGU_HU") and the telematics unit 160.48.199.97 ("ATM02"), and AVB stream addresses 03:01:A9:EE:10:8A to 8D with an H.264 depacketiser:
  in that generation the map / picture-in-picture video comes as an AVB stream, switched with the DisplaySink service ("PiP DisplaySink change (during AVB video play)"). The 2018 Mid unit has
  no AVB, RTP or H.264 code: its picture-in-picture video comes over a video link into the camera interface (see section 7).
- **IPsec (newer generation only)**: `5d44` carries a policy table: traffic between the cluster and the head unit (160.48.199.99) and the telematics unit (160.48.199.97) is `POLICY: DISCARD`
  unless authenticated: IKEv2, RSA certificates ("IPsec-internal"), AES-CBC 256, SHA2-384, EC384, AH with AES-CMAC, transport mode; the logging port 3490 is closed. Messages "IPsec started /
  stopped" and "Blocked: FSC (0x01A3|0001) is activated" go with a series-data unit named "IC_B-G4_5 Disable IPsec to Headunit": an enabling code switches it off. The 2018 images (3318,
  410c) have no IPsec strings at all. So on an NBT Evo-era G-series another device on the VLAN can talk to the cluster's services directly; on the MGU-era cluster it cannot without that
  code or the certificates.

## 3. Service ids and what they are

Read from the generated code of `5d44` (service ids are constants in it; the 2018 Basis image `410c` builds headers for exactly B006, B00A, B00E and B011, so those four did not change between the
generations). Names are the text of the client routine that sends each call; one method per service reads "mailbox is full, fail to send method" instead of its name; methods without a text
are unnamed. Ids from 0x8000 are events. Not checked against a car, except where marked.

| id | service | endpoint seen in the Mid run | instance, version |
|---|---|---|---|
| B006 | RICServiceGuidance (`fibex4services.REMOTEINSTRUMENTCLUSTER`) | 160.48.199.96:30502 TCP and UDP | 1, 1.4 |
| B00E | RICServiceList | :30502 | 1, 1.0 |
| B00A | ConsumptionHistory (`INFOTAINMENT`) | :30504 | 1, 1.0 |
| B011 | KombiInterface_2 | :30501 | 1, 2.0 |
| B009 | **DisplaySink** (name by the head unit's client; methods in section 6) | :30503 (TCP) | 1, 1.0 |
| 0101 | EnhancedTestabilityService | :30599 | instance 0060, 1.0 |
| B02B | StartupSync (by method name) | | |
| B03B | BcPersonal | | |
| B048 | ResetLogic (`RESETLOGIC`) | | |
| B04D | ResetLogic2 | | |
| B05B | ResourceConsumer (`DISTRIBUTEDRENDERING`) | | |
| B05C | one unnamed method | | |
| B064 | ConsumptionHistory2 | | |
| B067 | Showroom | | |
| B068 | RICService2018 | | |
| B06C | DisplayDataServer | | |
| B07A | ConsumptionHistory3 | | |

Other port constants in the image: 30496..30528 and 32500..32508 appear; the port per service in the newer image is not read (the Mid's are in the table).

Methods, as named in `5d44`:

- **B006 RICServiceGuidance**: 0001 ric_create, 0002 (mailbox is full), 0003 ric_setResource, 0004 ric_initialize, 0007 ric_dispose, 0008, 0009 ric_setManeuverCtrlData, 000A, 000B ric_setGuidingData,
  000C ric_setManeuverListData, 000D ric_setNaviInfoEventData, 000E ric_setRoadData, 000F, 0010 ric_setLaneGuidingData; event 8002. (The interface also has ric_setProperty, ric_checkResource,
  ric_disposeResource, ric_setManeuverData, ric_setRouteProfileData; 0002 is **ric_checkResource**, see section 5.)
- **B00E RICServiceList**: 0001 ric_create, 0002, 0003, 0004 ric_initialize, 0005 ric_setProperty, 0007 ric_dispose, 0008, 0009 ric_setListCtrlData, 000A ric_updateListElements, 000B ric_setListData; event 8002.
- **B00A ConsumptionHistory**: 0001 getscalingDistance, 0002 getunitDistance, 0003 getcounterDistanceCoasting, 0004 getcounterDistanceEDrive, 0005 getcounterMSA, 0006 getconsumptionHistoryFull,
  0007 (mailbox is full), 0008 getConsumptionHistory, 0011 setscalingDistance; events 8001..8006. **B064 ConsumptionHistory2** and **B07A ConsumptionHistory3**: 0001 getcounterDistance, 0002 getunitDistance,
  0003 getcounterDistanceCoasting, 0004 getcounterDistanceEDrive, 0005 getconsumptionHistoryFull, 0006 (mailbox is full), 0007 getresetOption; events 8001..8005 and 8007.
- **B011 KombiInterface_2**: 0001 (mailbox is full), 0002 requestCBSServiceHint, 0006 getnewCCMessage, 0007 getccList, 0008 getcbsDataServiceList, 0009 getcbsDataSBA, 000E, 000F requestDefaultSymbols;
  events 8001..8004. (The interface also has requestCCMessage and receiptRequestInstrument by name.)
- **B02B StartupSync**: 0001 getstartupSyncState, 0002 (mailbox is full); events 8001, 8002. (clientReady / startupSyncState.)
- **B03B BcPersonal**: 0001 getdriveSegment, 0002 getdriveSegmentStatus, 0003 getbcState, 0004 (mailbox is full), 0008 getfubiVersion; events 8001, 8002, 8003, 8007.
- **B048 ResetLogic** and **B04D ResetLogic2**: 0001 getbcDataAll, 0002 (mailbox is full), 0003 manualReset, 0004 getrangeWarning; ResetLogic2 also 0006 getgwsz and 0008 getstatusCoastingIgr; events 8001, 8004 (ResetLogic2 also 8006, 8008).
- **B067 Showroom**: 0002 getautomaticShowroomMode, 0004 getrequestedKombiAnimation, 0005 getcurrentKombiAnimation, 0006 (mailbox is full), 0007 deactivateMesseMode, 0008 interactionDetectedByHMI,
  0009 getnaviForecastSimulation, 0022 setautomaticShowroomMode, 0023 sethudSimulation, 0024 setrequestedKombiAnimation, 0025 setcurrentKombiAnimation, 0029 setnaviForecastSimulation.
- **B06C DisplayDataServer**: 0001 (mailbox is full), 0002 getcodingData; event 8001.
- **B009**: 0001 (mailbox is full): `SinkSwitchCompleted` by the head unit's client; event 8001 `RequestSinkSwitch`. **B05C**: 0001 (mailbox is full).
- Other roles: ConsumptionHistory and ResetLogic carry the on-board computer data and resets (getbcDataAll, getgwsz, getrangeWarning, manualReset, resetIndividual); BcPersonal journey segments;
  Showroom (client) kombi animation, HUD simulation and "Messe" mode; DisplayDataServer (client) coding data and the function library; KombiInterface_2 check-control and service data for the head unit
  (getccList, getnewCCMessage, requestCCMessage, requestCBSServiceHint, getcbsDataServiceList, getcbsDataSBA, requestDefaultSymbols, receiptRequestInstrument).

## 4. RIC: how the head unit draws in the cluster and the HUD

RIC is the successor of the MOST HUD terminal ([families/bmw-6wb.md](families/bmw-6wb.md), [families/mini-f5x-hud.md](families/mini-f5x-hud.md)). The data is semantic, not pixels.

- **Methods** (callback names): `ric_initialize`, `ric_create`, `ric_dispose`, `ric_setProperty`, `ric_setResource`, `ric_checkResource`, `ric_disposeResource`, `ric_setGuidingData`,
  `ric_setLaneGuidingData`, `ric_setManeuverData`, `ric_setManeuverCtrlData`, `ric_setManeuverListData`, `ric_setRoadData`, `ric_setRouteProfileData`, `ric_setNaviInfoEventData`, `ric_setListData`,
  `ric_setListCtrlData`, `ric_updateListElements` (and `ric_setPadData` in a log text). DisplaySink: `requestDisplaySink`, `sinkSwitchCompleted`. The head unit creates **models** by id, commits them and
  fills them ("Model not commited. id:", "did not receive a ric_create-command").
- **Model kinds**: ManeuverLow / High (Branch, Intersection, Roundabout, Tunnel, DestReached elements), LaneGuidingModel with lane and lane-marker descriptors, ManeuverDistance, RoadListModel (current
  and coming road), RouteProfileModel, NaviInfoEvent / TrafficInfoEvent / WarningInfoEvent, POI descriptions, and generic lists (entertainment, calls, notifications, radio tune, speech results, carousel).
- **Pictures** go as resources: Bitmap, CompositeBitmap, Svg, Text, CompositeText, with pre-installed image and text ids ("HighGuidingImageInfoStruct").
- **Display targets with ids**: 0x108A Kombi HighGuiding, 0x108B HUD HighGuiding, 0x108C Kombi JunctionView, 0x108D HUD JunctionView. The HMI side names are `HmiWiCo_NaviHighGuidingDisplaySinkRequestCluster`
  and `...RequestHud`, with HUD widgets fed from it (NaviLaneGuidingHud2D, CurrentSpeedHud2D, SliHud, VsaHud).
- The data model is the semantic form of what the MOST HUD terminal gets as texts and polygons (maneuver, lane, distance structures).

## 5. What the real firmware accepts: guidance sessions

Probed on the emulated G30 Mid and High clusters with argument lengths; error codes in answers: **09 malformed, 21 unknown handle, 22 refused, 01 not ok, 08 wrong interface version**
(an application error code, not a SOME/IP one for 21 and 22). From the head unit's own client (the NBT Evo software's `NavNBTEvoController`, class `CSomeIPRICServiceGuidanceClientBase`,
sender `sendCreateICRequest`) and the open source writer that sends CarPlay directions to G-series clusters.

- **A guidance session must be opened first.** A bare maneuver message gets error 0x21 (no such instance).
- **`ric_create` (0001)**: three strings and three 32-bit numbers, no length word around them. A string is `u32 length | FEFF | UTF-16BE | 0000` (the length counts the byte-order mark and the
  terminator). The head unit sends "BMW.IC.Guidance", "ICGuidanceControl", "" and the numbers 3, 3, 1 ("ICGuidanceController" is accepted as well; 1, 3, 3 or a length word before the numbers gives error 22).
  **Answer: handle 0x000000C8** (the handle in the frames recorded in cars) and 488 bytes listing the models the cluster supports.
- The list returned by `ric_create` has one entry per model the cluster supports: `u32 length | u32 kind | u8 kind | model id (type, 3 bytes index) | u8 how many | model id | parameters`. Among them:
  type 03 (text) x 10 with 40 characters, type 01 x 10 with 150 x 36, type 02 x 5 with 320 x 320, **type 0B x 2 with 460 x 237**, type 0E x 5.
- **`ric_initialize` (0004)** and **`ric_dispose` (0007)**: the handle, 4 bytes. Method 0002 takes at least 9 bytes.
- After create and initialize the firmware answers every message of the writer (0009, 0002, 0003, 000E, 000A, 000C, 0004) with OK and **draws it**: road name, turn arrow, distance counting down. In the
  Mid: in the cluster's lower right; in the High: in the HUD when HUD navigation is coded, otherwise in the instrument display.
- **`ric_setResource` (0003)**: `handle | model id | type | u32 length | u32 choice | member`. Choice 4 is the text (id, type, u16 language, string). Choice 3 is the picture-in-picture
  element: `id | type | u16 width | u16 height | u8 | u8` (the head unit's log names the fields resourceID, dimension, colorDepth, packagingType). **Wrong forms are rejected with error 09** (all
  model types 00..31, the advertised slot sizes and zero-filled members were tried).
- **The picture-in-picture resource request the cluster accepts** (all answered 00; from an NBT-AAD pull request, car-tested on NBT Evo 007.039.008): `ric_checkResource` (0002) `handle | 02000000 | 02`,
  then `ric_setResource` (0003) `handle | 02000000 | 02 | u32 11 | u32 3 | 02000000 | 02 | u16 800 | u16 480 | u8 colour depth 0 | u8 packaging 1`, then `ric_initialize`. The resource is model type
  02 index 0 with the backing size 800 x 480. Then the guidance graph is sent; the detailed manoeuvre (method 000B, type 07) names the resource 02000000 as its high-guidance picture (bytes 35..38), and the
  stage-3 distance threshold (method 000A, type 0x22, a double at byte 38) must be above the distance to the turn. The guiding step follows from the route position against the thresholds in model 0x22
  (10000, 3000, 180, 70 m in the template give steps 0, 1, 2, 31, 32). Step 3 switches the video input on.
- Number formats: the distance is sent as a number and a unit separately; sending the number with its unit text shows the unit twice.

## 6. DisplaySink (B009) and the video

- The picture goes over the **head unit's second display output** (800 x 480, a video link into the cluster's camera interface), not over the network; SOME/IP only sets it up (for the 2018
  images; an AVB stream for the newer one). The video path runs head unit to cluster to HUD: the cluster passes the picture on. With the HUD's navigation view on the cluster asks for sink selection 0
  (277 x 160) and the same 800 x 480 backing carries the HUD picture; with it off the map is back in the cluster (selection 1). The map appeared only with the engine running (car tests).
- **Method 0001** `SinkSwitchCompleted`: request without answer, at least 2 bytes `selection | 00`; answers "not ok" while no switch is pending. **Event group 1**, event **8001** `RequestSinkSwitch`:
  `double scale | u16 width | u16 height | u8 selection` (620 x 313 selection 1 = cluster, 277 x 160 selection 0 = HUD). In the car the subscription names a TCP endpoint (TCP port 30503 here);
  **events over UDP are not sent**. Subscription of B009 group 1 is acknowledged, groups 2..4 are refused; subscription to B006 group 1 and B00E group 1 is acknowledged too.
- The first row of each frame is data, not picture (header fields in [families/g30-high.md](families/g30-high.md), section 7.3).
- The `ResourceConsumer` / `ResourceProvider` services of the newer image (distributed rendering) were not examined.

## 7. Behaviour observed on the emulated clusters

- Service discovery offers (Mid): B006 1.4, B00E 1.0, B00A 1.0, B011 2.0, B009 1.0, 0101 1.0, once a second, ttl 3, to 239.192.255.251:30490.
- Empty requests (Mid): B00A method 1 gives a response with payload 01; 0101 method 1 an empty response; B006 method 4, B00E method 1 and B009 method 1 give error 09 (they want arguments); B011 method 1 gives
  error 08 (the request said interface version 1, the service is 2).
- UDP and TCP: guidance calls were sent over TCP to :30502 through a gateway on the stand-in head unit because the emulated network cannot tag VLANs; the head unit's role in the car is the client of
  every service above.

## 8. How the ids and names were found

1. **Names**: strings in the unpacked graphics images (service stubs, FIBEX class names, HMI event names). A first pass found names only, because the names are not referenced by absolute address, so the
   usual cross-reference search finds nothing.
2. **Ids**: they are constants in the generated code. A tool reads them out of an image by three code shapes (a registration under the service's name, the headers a stub builds, and the client routine of a
   method with its text). The result is the list above. The older generator (2018 Basis) only yields ids stored into message headers the cluster builds itself.
3. **Check by behaviour**: B006 = RICServiceGuidance agrees with the id and address (160.48.199.96, port 30502, TCP) that an open-source project for cluster arrows on a G30 uses; B009 = DisplaySink was
   confirmed by one method and one event group matching the head unit's client; B00A, B011 and 0101 answered as named.
4. **The head unit's client** (NBT Evo software) and the NBT-AAD pull request supplied argument layouts; the cluster's own deserialiser was not found (no code shape matched).

## 9. Open

- Port per service and instance ids of the newer images; the serialisation of arguments of most methods.
- Real arguments for the list service (B00E), KombiInterface_2, the other newer services, events, TCP proper.
- Event subscriptions over UDP; the DisplaySink event in the Mid emulation (it never arrives there).
- Whether the 2018 High's and Basis's SOME/IP ids equal the Mid's (they answer B006).
- Anything about IPsec (certificates, the enabling code).
