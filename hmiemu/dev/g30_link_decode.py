#!/usr/bin/env python3
"""g30_link_decode.py [frames to print] [dir]: decodes the link traffic of a families/g30_mid/run_both.sh run (<dir>/link.in = what the
function processor clocked out, <dir>/link.out = the graphics unit's answers; default: the current directory, e.g. $HMIEMU_WORK/g30-mid/gss): the messages
of each 64-byte frame, the acknowledge bytes, and a count per message id for both sides."""
import os
import sys
rev=lambda b: bytes(int('{:08b}'.format(x)[::-1],2) for x in b)
def csum(b):
    s=0
    for i in range(0,len(b),2): s+=b[i]<<8|b[i+1]
    return ~s&0xffff
def segs(p):
    out=[]
    while len(p)>=3 and p[2] and len(p)>=3+p[2]:
        out.append('%02x%02x:%s'%(p[0],p[1],p[3:3+p[2]].hex())); p=p[3+p[2]:]
    return ' '.join(out)
D=(sys.argv[2] if len(sys.argv)>2 else '.')+'/'
m=[rev(bytes.fromhex(l[1:].replace(' ',''))) for l in open(D+'link.in') if l.startswith('x')]
o=[rev(bytes.fromhex(''.join(l.split()[2:]))) for l in open(D+'link.out') if ' x ' in l]
cm=b'';co=b'';n=0;import collections;K=collections.Counter();G=collections.Counter();acks=collections.Counter()
for a,b in zip(m,o):
    if len(a)==1:
        acks[(a.hex(),b[:1].hex())]+=1
        for x in segs(cm[1:1+(cm[0]&0x7f)]).split(): K[x[:4]]+=1
        for x in segs(co[1:1+(co[0]&0x7f)]).split(): G[x[:4]]+=1
        if n<int(sys.argv[1]) if len(sys.argv)>1 else 4:
            print('kss:',segs(cm[1:1+(cm[0]&0x7f)])[:300]); print('dig:',segs(co[1:1+(co[0]&0x7f)])[:300])
        n+=1; cm=b'';co=b''
    else: cm+=a; co+=b
print(n,'frames, acks (kss,dig):',dict(acks)); print('kss ids:',dict(K)); print('dig ids:',dict(G))
