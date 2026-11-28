#!/usr/bin/env python3
"""f46.py <link_fr.bin> [<lo hex> <hi hex>]: the last frame 46 (display model) in a recorded FR->ARM link; prints bytes lo..hi"""
import sys
d=open(sys.argv[1],'rb').read(); lo=int(sys.argv[2],16) if len(sys.argv)>2 else 0; hi=int(sys.argv[3],16) if len(sys.argv)>3 else 0x2A0
i=0; last=None; n=0
while i+5<=len(d):
    if d[i:i+2]!=b'\xaa\x55': i+=1; continue
    ln=int.from_bytes(d[i+3:i+5],'big')
    if d[i+2]==0x46 and i+5+ln<=len(d): last=d[i+5:i+5+ln]; n+=1
    i+=5+ln
print(n, last[lo:hi].hex(' ') if last else None)
