#!/usr/bin/env python3
"""minidig_image.py [-l]: in the current directory, from 6690.bin (the MINI digital cluster's graphics unit, unpacked) and 6690_ram.bin
(its kernel part as placed in RAM, made by families/mini_digital/run_gss_armrun.sh) make 6690_full.bin: the whole image as the boot loader leaves it
in RAM from 10310000 (kernel VA 40310000). The file holds the sections' contents one after another without gaps, in the order of the
kernel's section list (403D0BC4; entries {next, name, address, size, flags, 0}; flags bit 2 = no contents); the list goes on in the
application part's own .secinfo (4442B000). -l lists the sections after the kernel's. Application addresses: user VA + 44420000
= kernel VA for Application_VAS (its code, .as.RO, is at user 00010000)."""
import struct,sys
LIST='-l' in sys.argv
d=open('6690.bin','rb').read(); r=open('6690_ram.bin','rb').read(); B=0x40310000; D=0x43922E65
def rd(va,n):
    if B<=va<B+len(r): return r[va-B:va-B+n]
    return d[va-D:va-D+n]
def s(p):
    b=rd(p,80); return b[:b.index(b'\0')].decode('latin1')
a=0x403D0BC4; out=[]
while a:
    nx,nm,ad,sz,fl,z=struct.unpack('<6I',rd(a,24)); out.append((s(nm),ad,sz,fl)); a=nx
pos=0xC5504+0x63A0; go=False
for n,ad,sz,fl in out:
    f=''
    if n=='.ramend': go=True
    if go and sz and not fl&4: f='file %x'%pos; pos+=sz
    if go and LIST: print('%-48s %08x %8x %x %s'%(n,ad,sz,fl,f))

img=bytearray(0x47400000-B); img[0:len(r)]=r; pos=0xC5504+0x63A0; go=False
for n,ad,sz,fl in out:
    if n=='.ramend': go=True
    if go and sz and not fl&4: img[ad-B:ad-B+sz]=d[pos:pos+sz]; pos+=sz
open('6690_full.bin','wb').write(img)
