#!/usr/bin/env python3
"""hudseq.py <first block> <step>: prints --inject arguments for a navigation-style HUD terminal sequence (FBlock 82 instance 0)."""
import sys, struct, os
at, step = int(sys.argv[1]), int(sys.argv[2]); out = []
def m(fkt, payload):
    global at
    out.append('--inject %d:3c8150:0:%x:6:%s' % (at, fkt, payload.hex())); at += step
def create(h, name, a=1, b=0): m(0x200, struct.pack('>HBB', h, a, b) + b'\x01' + name.encode() + b'\0' + b'\0\0')
def text(h, s): m(0x210, struct.pack('>H', h) + b'\x01' + s.encode('latin1') + b'\0')
names = ['TopFrame', 'ComingStreet', 'Distance', 'Unit', '1.GuidingIcon', '2.GuidingIcon', 'Bargraph']
for i, nme in enumerate(names): create(i + 1, nme)
# The navigation's own set-up (nbtevo-carplay-advanced src/hudhandles.h, car log): CreateInstance's first word is the
# navigation's index and the answer gives the cluster's handle (TopFrame 1, ComingStreet 2, Distance 3, Unit 4, the pictures 5 / 6,
# Bargraph 0x16 on this cluster); then every instance is put into the frame with FrameAddItem (22B), pictures first. The answer is
# [frame u16][item u16][u8][kind u16] (4 picture, 3 street, 5 distance, 2 unit, 6 bargraph); the request is sent in the same form
# here, which is NOT checked against the firmware yet.
for item, kind in ((5, 4), (6, 4), (2, 3), (3, 5), (4, 2), (0x16, 6)): m(0x22B, struct.pack('>HHBH', 1, item, 0, kind))
T = os.environ.get('HUD_TEXTS', 'Main Street|250|m').split('|')   # HUD_TEXTS=<street>|<distance>|<unit>
text(2, T[0]); text(3, T[1]); text(4, T[2])
for h in (2, 3, 4): m(0x204, struct.pack('>HB', h, 1))          # SetVisibility: the texts
m(0x204, struct.pack('>HB', 1, 1))                               # the frame
pts = [tuple(int(v) for v in q.split(',')) for q in os.environ['HUD_POLY'].split()] if os.environ.get('HUD_POLY') else [(60, 18), (80, 42), (67, 42), (67, 62), (53, 62), (53, 42), (40, 42)]   # an arrow pointing up, in the MINI picture box (35,15)-(85,65)
m(0x220, struct.pack('>H', 6)); m(0x219, struct.pack('>HB', 6, 0)); m(0x21B, struct.pack('>HB', 6, 4))   # as the plugin: clear, line width, fill
m(0x21D, struct.pack('>HHBB', 6, 0, 3, len(pts)) + b''.join(struct.pack('>hh', x, y) for x, y in pts))
m(0x20E, struct.pack('>HH', 5, 6))                               # SwitchVisibility: hide 5, show 6
if len(sys.argv) > 3 and sys.argv[3] == 'inic':                  # as an INIC_SCRIPT for hmiemu/ports/inic.py: the same calls arriving over MOST from 0x0100
    for o in out:
        q = o.split()[1].split(':'); print(q[0], '0100', '82', q[2], q[3], q[4], q[5] if len(q) > 5 else '')
else: print(' '.join(out))
