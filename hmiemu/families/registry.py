"""The families HMIEmu knows (docs/INTERFACE.md, docs/families/<family>.md) and how a cluster / HUD part found in a PSdZ folder is assigned to one.

Every entry states facts from the family documents:

  id, name        the family id of INTERFACE.md and its name
  displays        the pictures the family produces ('cluster', 'hud')
  ports           the ports its run has (docs/PORTS.md section 1)
  support         'full' (every processor of the unit runs the real firmware, every display it has is drawn, the inputs and the head unit's content work),
                  'partial' (a run command exists and draws or reports something, with known gaps), 'none' (no run command yet: set-up or lab scripts only;
                  run_cmd.NOT_READY says why; a test keeps the two lists equal)
  how             how it runs: which processors run the real firmware and on which emulator, which stand-ins, the ports
  note            "Works: ...  Missing: ..." in the words of the family document's state section
  names           regular expressions for the logistic names (docs/PSDZ.md section 3); a part belongs to the family when its name matches one.
                  The names found in a database are part family names followed by a variant, for example KOMBI-MINI_M-KOMBI-<variant>.
  units           software unit ids (SWFL numbers) that belong to this family alone; used when no name pattern matches
"""
import re

FAMILIES = [
    {'id': 'mini-f5x-hud', 'name': 'MINI F5x cluster with HUD (6WA)', 'displays': ['cluster', 'hud'], 'ports': ['power', 'can', 'most'],
     'support': 'partial', 'how': 'Both processors run the real firmware, joined by their link: the FR side on the C FR runner, the ARM side on QEMU (board minijade). Ports: power, CAN, MOST.',
     'note': "Works: the cluster screen and the HUD picture; speed, speed-limit and no-passing signs, cruise arch and collision warning from CAN (given the right coding bits); the MOST network and the guidance session over the MOST port (with the units of PSdZ 4.59.40 as well as the older ones). Route guidance in the HUD (street, distance, arrow, bar over the MOST port) is drawn with the older units (23c8 010_002_000 and its set), not with those of PSdZ 4.59.40, where the HUD stays on the speed (the HUD's state machine was rebuilt: docs/families/mini-f5x-hud-versions.md section 6). Missing: the head unit terminal's answers over MOST High, the HUD coding from the serial memory images (set by hand), a 10-point polygon.",
     'names': [r'^KOMBI-MINI_M(?:-|$)'], 'units': ['000023c8', '000023ca', '000023cb', '000023cc']},
    {'id': 'mini-f5x-basic', 'name': 'MINI F5x basic cluster (one FR81S processor)', 'displays': ['cluster'], 'ports': ['power', 'can'],
     'support': 'none', 'how': 'One FR81S-class processor: the real firmware runs in a lab script on the FR runner with its two serial memories. No run command yet; port in the lab: CAN.',
     'note': 'Works: start-up into normal operation (clock, operating-system tick, both EEPROMs, CAN, stepper motors, PWM outputs). Missing: the display, a Yamaha YGV641 sprite controller on the external bus (its programming manual was not found), so nothing is drawn.',
     'names': [r'^KOMBI-MINI_B(?:-|$)'], 'units': ['000023bf', '000023c0', '000023c1', '000023c2', '000023c3', '000023c4']},
    {'id': 'bmw-nsi-basic', 'name': 'BMW i3 basic cluster (Nippon Seiki, one MB91460-class FR processor)', 'displays': ['cluster'], 'ports': ['power', 'can'],
     'support': 'none', 'how': 'One MB91460-class FR processor: the real firmware runs in a lab script on the FR runner with its two serial memories. No run command yet; port in the lab: CAN.',
     'note': 'Works: start-up, 30 CAN objects, CAN in and out, settings written to the first serial memory. Missing: the display interface is not found and the graphics unit is never read, so nothing is drawn.',
     'names': [r'^KOMBI-NSI_B_01(?:-|$)'], 'units': ['000023b0', '000023b1', '000023b2', '000023b3', '000023b4']},
    {'id': 'bmw-jci-basic', 'name': 'BMW F25 / F2x basic cluster (JCI, one FR processor)', 'displays': ['cluster'], 'ports': ['power', 'can'],
     'support': 'none', 'how': 'One MB91460-class FR processor: the real firmware runs in a lab script on the FR runner. No run command yet; port in the lab: CAN.',
     'note': 'Works: start-up, CAN objects, the operating system reaches its awake power state, starts its storage drivers and talks to the device behind the 0x7200 job unit (answered by a stand-in). Missing: the unit restarts itself every 0.8 s, the display is not identified, nothing is drawn.',
     'names': [r'^KOMBI-JCI_B_01(?:-|$)'], 'units': ['00000e4e', '00000e4f', '00000e50', '00000e51', '00000e52', '000010b3', '000010b4', '000010b5']},
    {'id': 'bmw-f3x-6wa', 'name': 'BMW F2x/F3x cluster (6WA)', 'displays': ['cluster', 'hud'], 'ports': ['power', 'can', 'most'],
     'support': 'partial', 'how': 'Both processors run the real firmware, joined by their link: the FR side on the C FR runner, the ARM side on QEMU (board minijade). Ports: CAN and MOST.',
     'note': 'Works: the cluster display and the HUD draw their own content; speed from CAN (with a stand-in calibration table). Missing: coding and the unit\'s data block (most contents show "no data"), HUD contents that need coding and HUD navigation. Experimental guidance is available without HUD via HMIEMU_DEV_6WA_MOST=1. Select ct-m-01-no-hud explicitly for the cluster without HUD.',
     'names': [r'^KOMBI-CT_M_0[12](?:-|$)'], 'units': ['0000110b', '0000110e', '00001111', '00001114', '00001117', '0000110c', '0000110f', '00001112', '00001115', '00001118', '000025a5', '000025a6', '000025a7', '000025a8', '000025a9']},
    {'id': 'bmw-6wb', 'name': 'BMW 6WB full digital cluster', 'displays': ['cluster', 'hud'], 'ports': ['power', 'can', 'most'],
     'support': 'partial', 'how': 'Both processors run the real firmware, joined by an emulated link: the FR side on the C FR runner, the MIPS (VxWorks) graphics side on the MIPS runner. Ports: power, CAN, MOST. Unit sets: F2x / F3x (KOMBI-FPK_BO03), F10 / F25 (KOMBI-FPK_BO), F01 / F10 era (KOMBI-L6BO), Rolls-Royce (KOMBI-RRBO01).',
     'note': 'Works: the 1280 x 480 cluster display and the 484 x 240 HUD; speed, engine speed, gear and driving mode from CAN; navigation texts, bars, bitmaps and polygons from head-unit calls; route guidance in the HUD from the MOST port. Missing: coding (a few values held by hand), the polygon fill colour on the cluster, answers over MOST High; the L6 and Rolls-Royce sets draw the 960 x 160 display only, without HUD content. See docs/families/bmw-6wb.md.',
     'names': [r'^KOMBI-FPK_BO03(?:-|$)', r'^KOMBI-FPK_BO(?:-|$)', r'^KOMBI-L6BO(?:-|$)', r'^KOMBI-RRBO01(?:-|$)'],
     'units': ['00003e5a', '00003e5b', '00003e5c', '00003e5d', '00003e5e', '000016e5', '000016e6', '000016e7', '000016e8', '000016e9', '000003c1', '000003c2', '000003c3', '000003c4', '00000413', '0000071a', '0000071b', '0000071c', '0000071d', '00000719']},
    {'id': 'mini-digital', 'name': 'MINI digital cluster (IC Mid, generation 3.5)', 'displays': ['cluster', 'hud'], 'ports': ['power', 'most', 'can'],
     'support': 'partial', 'how': 'The graphics processor (i.MX6, INTEGRITY, Candera) runs the real firmware on QEMU; the function processor is played by a stand-in that sends ignition and speed (link messages) as the controls set them. Ports: power, MOST, link (a CAN-style port whose identifiers are the link messages).',
     'note': "Works: the 368 x 480 centre display and the 480 x 240 HUD; ignition and speed from the controls; head-unit guidance (street, distance, manoeuvre arrow) drawn from MOST calls (developer tools; the probe's terminal calls are refused by this unit). Missing: the function processor's own firmware (no CAN; engine speed and gear have no link message known), picture-in-picture (this software has none), IDEmu's own guidance through the bridge.",
     'names': [r'^IC_MID-G3_5(?:-|$)'], 'units': ['0000668e', '0000668f', '00006690', '00006691', '00006692', '00006694', '00006696']},
    {'id': 'g30-mid', 'name': 'G-series IC Mid Evo', 'displays': ['cluster', 'hud'], 'ports': ['power', 'can', 'someip', 'video'],
     'support': 'partial', 'how': 'Both processors run the real firmware on two QEMU boards joined by their link: CAN goes into the function processor, SOME/IP into the graphics unit, a host renderer draws the GPU output. Ports: power, CAN, SOME/IP, video.',
     'note': 'Works: the 1280 x 480 instrument display; speed from CAN; turn-by-turn guidance over SOME/IP drawn by the firmware. Missing: the 800 x 480 HUD picture (black), the picture-in-picture window (the request is accepted, no video window opens), real coding data.',
     'names': [r'^IC_MID-JCI(?:-|$)'], 'units': ['00003317', '00003318', '00003319', '0000331a', '0000331b']},
    {'id': 'g30-high', 'name': 'G-series IC High (with HUD)', 'displays': ['cluster', 'hud'], 'ports': ['power', 'can', 'someip', 'video'],
     'support': 'full', 'how': 'Both processors run the real firmware on two QEMU boards joined by their link: CAN goes into the function processor, SOME/IP and video into the graphics unit, a host renderer draws the GPU output. Ports: power, CAN, SOME/IP, video.',
     'note': "Works: the 1920 x 720 instrument display and the 800 x 480 HUD picture; the HUD switches itself on; turn-by-turn guidance over SOME/IP in the HUD; the head unit's picture-in-picture video in the instrument display or the HUD. Missing: some stand-in memory contents; starts that depend on timing.",
     'names': [r'^IC_HIGH-BO(?:_M)?(?:-|$)'], 'units': ['00003313', '00003314', '00003315', '00003316']},
    {'id': 'rr-bo', 'name': 'Rolls-Royce G-series cluster IC_RR-BO (variant of IC High)', 'displays': ['cluster', 'hud'], 'ports': ['power', 'can', 'someip', 'video'],
     'support': 'partial', 'how': 'The same platform and run as g30-high (both processors on two QEMU boards); only unit version 008_000_000 is set up. Ports: power, CAN, SOME/IP, video.',
     'note': 'Works: the 1920 x 720 instrument display with three dials, the speed needle following CAN; the 800 x 480 HUD with speed and range text. Not tried: SOME/IP guidance, picture-in-picture, the other dials and warning lamps. See docs/families/rr-bo.md.',
     'names': [r'^IC_RR-BO(?:-|$)'], 'units': ['000051d6', '000051d7', '000051d8', '000051d9']},
    {'id': 'supra-mid', 'name': 'Toyota GR Supra cluster IC_MID-BO_G4 (variant of IC High)', 'displays': ['cluster', 'hud'], 'ports': ['power', 'can', 'someip', 'video'],
     'support': 'partial', 'how': 'The same platform and run as g30-high (both processors run the real firmware on two QEMU boards joined by their link); only unit version 006_001_002 is set up. Ports: power, CAN, SOME/IP, video.',
     'note': 'Works: the 1280 x 480 instrument display (rev counter ring, digital speed following CAN, clock, outside temperature, check-control line). Turn-by-turn guidance over SOME/IP (street, arrow, distance) in the panel beside the rev counter; picture-in-picture video from the head unit in the same place. The 480 x 240 HUD picture: the projector driver reports its display on (the set-up codes head-up display type 2 and makes a stand-in for the projector memory) and the HUD draws the speed and the check-control symbol. Missing: the rev counter needle (it shows READY); guidance in the HUD was not seen (it stays in the instrument display). See docs/families/supra-mid.md.',
     'names': [r'^IC_MID-BO_G4(?:-|$)'], 'units': ['00005ffb', '00005ffc', '00005ffd', '00005ffe']},
    {'id': 'g-basis-g45', 'name': 'G-series basic cluster IC_B-G4_5 (GEN4.5 Basis)', 'displays': ['cluster', 'hud'], 'ports': ['power'],
     'support': 'partial', 'how': 'The graphics processor runs the real firmware on QEMU; the function processor is played by a scripted stand-in (coding, vehicle state, safety messages). Port: power only.',
     'note': 'Works: the 368 x 480 centre display. Missing: vehicle inputs (no CAN or SOME/IP port yet), the 800 x 480 HUD picture (black), a coded unit.',
     'names': [r'^IC_B-G4_5(?:-|$)'], 'units': ['00005d42', '00005d43', '00005d44', '00005d45', '00005d46', '00005d48']},
    {'id': 'hud-03', 'name': 'F07/F10/F11/F12/F13/F25 head-up display control unit (HUD-03)', 'displays': ['hud'], 'ports': ['power', 'can'],
     'support': 'partial', 'how': 'One FR processor runs the real firmware on the C FR runner and reports what its outputs do as events. The picture is its cluster\'s: the 6WA cluster (family bmw-f3x-6wa) is set up and run beside it, gets the same CAN frames, and its HUD content is shown as this unit\'s HUD. Ports: power, CAN.',
     'note': 'Works: from power-on through the CAN wake-up, network management and diagnosis; the mirror stepper motor is driven and the backlight outputs are read back. Missing: the backlight stays off with every input tried; the unit itself has no picture input (the picture is the companion cluster\'s HUD content, which is what the unit shows in the car).',
     'names': [r'^HUD-03(?:-|$)'], 'units': ['00000705']},
    {'id': 'bmw-i8', 'name': 'BMW i8 full digital cluster (Fujitsu Emerald graphics SoC)', 'displays': ['cluster'], 'ports': ['power', 'can'],
     'support': 'none', 'how': 'Both processors run the real firmware, joined by the real link: the graphics unit on the QEMU board emerald, the function processor on minikss (developer script). No run command yet.',
     'note': 'Works: the INTEGRITY kernel and the HMI start; the function processor is coded and sends the HMI coding; the HMI opens both displays, programs the display controller and sends its graphics core a command stream every frame. Missing: the graphics core is a stub (its commands are only logged), so nothing is drawn.',
     'names': [r'^KOMBI-FPK_BO02(?:-|$)'], 'units': ['00002375', '00002376', '00002377']},
    {'id': 'ct-halo', 'name': 'Halo single-chip clusters (KOMBI-CT_M_RD1, KOMBI-CT_B_RD1, IC_BASIS-CT)', 'displays': ['cluster'], 'ports': ['power', 'can'],
     'support': 'none', 'how': 'Both cores of the single chip run on one QEMU board (minihalo): the Cortex-M4 and the Cortex-A5 (developer script). Set-up only, no run command yet.',
     'note': "Works: the M4 runs its operating system, reads and writes its EEPROM, receives CAN and starts the A5; with the right CAN frames the inter-core link runs. Missing: the A5's supervisor resets the chip every few seconds and the graphics core is never started (no display controller or GPU model), so nothing is drawn.",
     'names': [r'^KOMBI-CT_M_RD1(?:-|$)', r'^KOMBI-CT_B_RD1(?:-|$)', r'^IC_BASIS-CT(?:-|$)'],
     'units': ['00003c4c', '00003c4d', '00003c4e', '00003c4f', '00003c50', '00003c52', '00003c53', '00003c54', '00003c55', '00003c56',
               '00003c43', '00003c44', '00003c45', '00003c46', '00003c47', '0000410b', '0000410c', '0000410d', '0000410e', '0000410f']},
]

# Parts seen in the data that no family runs (docs/families/other.md); the note is shown for them.
OTHER_NOTES = {
    'IC_HIGH-BO_G4_1': 'G-series 2019-on 12.3 inch cluster; not run',
    'IC_G5-BOX': 'IC Box HIGH with HUD; not run',
}

_COMPILED = [(f, [re.compile(p) for p in f['names']]) for f in FAMILIES]


def by_id(family_id):
    for f in FAMILIES:
        if f['id'] == family_id: return f
    return None


def match(name, unit_ids=()):
    """The family of a part: the entry whose name pattern matches the logistic name; failing that, the one whose own SWFL ids the part uses
    (more than one of them).  None when no family matches."""
    for f, pats in _COMPILED:
        if any(p.search(name) for p in pats): return f
    ids = set(unit_ids)
    for f in FAMILIES:
        if len(ids & set(f['units'])) >= 2: return f
    return None


def other_note(name):
    """The note about a part of no family: the longest known part family name that starts the logistic name."""
    best = ''
    for k in OTHER_NOTES:
        if (name == k or name.startswith(k + '-')) and len(k) > len(best): best = k
    return OTHER_NOTES.get(best, '')
