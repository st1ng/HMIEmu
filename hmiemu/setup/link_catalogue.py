#!/usr/bin/env python3
"""link_catalogue.py <family> <image as in RAM> <out.json>: the message catalogue of the link between the two processors, read
from the user's own graphics unit image (made at set-up by minidig_image.py / integrity_image.py), written into the work folder.

The link library of the MINI digital cluster and the G30 "IC MID Evo" keeps its messages in two-level tables (application
addresses below; file offset in the image = address + APP):
  group bases   13 u16 (one group per second hex digit of the message id, 0..C) and the total count after them;
  kinds         one {kind u16, buffer index u16} per message, at group base + the id's low byte;
  buffers       {largest length u32, address u32} per buffer index.
Written: {"<last three hex digits of the id>": [largest length, kind, buffer address]} for every catalogue entry. Whether a
message is received or sent, its handler, and whether it goes in the plain (1xxx) or the variable-length form (2xxx) are
decided by the library's receive switch (MINI 0040D2C0, G30 Mid 00018B30), which this script does not read yet."""
import json, struct, sys

FAMILIES = {  # family: (APP, group bases, kinds, buffers)
    'mini-digital': (0x4110000, 0x7AF850, 0x7B0504, 0x7AFA0C),
    'g30-mid': (0x398F000, 0x54B0A8, 0x54BB74, 0x54B23C),
}


def catalogue(img, app, groups, kinds, bufs):
    gb = struct.unpack_from('<14H', img, app + groups)
    if gb[0] != 0 or any(b < a for a, b in zip(gb, gb[1:])): raise SystemExit('link_catalogue.py: no group table at %08X' % groups)
    out = {}
    for g in range(13):
        for k in range(gb[g + 1] - gb[g]):
            kind, ix = struct.unpack_from('<HH', img, app + kinds + 4 * (gb[g] + k))
            ln, ad = struct.unpack_from('<II', img, app + bufs + 8 * ix)
            out['%X%02x' % (g, k)] = [ln, kind, '%08x' % ad]
    return out


def main():
    if len(sys.argv) != 4 or sys.argv[1] not in FAMILIES: raise SystemExit(__doc__)
    img = open(sys.argv[2], 'rb').read(); c = catalogue(img, *FAMILIES[sys.argv[1]])
    json.dump(c, open(sys.argv[3], 'w'), indent=0, sort_keys=True)
    print('%d messages in the catalogue -> %s' % (len(c), sys.argv[3]))


if __name__ == '__main__':
    main()
