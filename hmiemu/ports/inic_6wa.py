"""The MOST interface chip stand-in for the BMW F2x/F3x 6WA cluster's ARM side (family bmw-f3x-6wa, docs/families/bmw-f3x-6wa.md section 10): the MINI
digital one (inic_minidig.py: the F-series stand-in inic.py plus the C0 synchronise, the reports repeated once a second after EHCIState 01 02, memory reads)
with what this unit's NetServices asks for besides. Served by inic_server.py to the QEMU board minijade (JADE_MLB FFF60000:1:29, JADE_INIC=<tcp port>);
channel numbers as in inic.py.

- The start-up's second stage has nine ready bits (halfword at 0x43D622F8 of the ARM side's memory, all of them, 0x1FF, before the unit sets EHCIState to
  02 = attached; the setter is at offset 0x73AF8 of arm.bin). Without a report of 50F the bits 0x10, 0x40 and 0x80 stay clear and the unit starts over every 3 s
  (synchronise C0 again); with it the unit attaches about 1 s after the first synchronise.
- The unit polls the chip's memory at 0x1000004E (FktID E00 Get, one byte) every 0.4 s; bit 5 of the answer makes it write 0x23 to 0x100000EF once a second
  (the check at offset 0x78C92 of arm.bin). INIC_MEM (hex, default 00) is the byte answered; neither value stops the attach.
INIC_LOG=1 prints every message of the unit and every answer."""
import os
_HERE = os.path.dirname(os.path.abspath(__file__))
exec(open(os.path.join(_HERE, 'inic_minidig.py')).read(), globals())
report.append((0x50F, b'\0'))
