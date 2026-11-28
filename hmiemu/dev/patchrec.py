#!/usr/bin/env python3
"""patchrec.py <in.rec> <out.rec> <id hex>:<offset hex>=<hex bytes> ...   patch link frames' payloads in a --link-sock record
   (lines "<ms> <hex>"), sums recomputed, each byte keeps its arrival time. Special: <id>:z<lo>-<hi>=<byte>: every zero byte in
   that offset range becomes <byte>."""
import sys
rec=[(int(l.split()[0]),bytes.fromhex(l.split()[1])) for l in open(sys.argv[1]) if l.strip()]
data=bytearray(); ts=[]
for ms,b in rec: data+=b; ts+=[ms]*len(b)
pats=[]
for a in sys.argv[3:]:
    k,v=a.split('='); i,o=k.split(':'); rng=(0,1<<30)
    if '@' in o: o,r_=o.split('@'); rng=tuple(int(x) for x in r_.split('-'))      # <offset>@<first>-<last>: only those frames of the id
    pats.append((int(i,16),o,bytes.fromhex(v),rng))
i=0; n=0; cnt={}
while i+5<=len(data):
    if data[i:i+2]!=b'\xaa\x55': i+=1; continue
    ln=int.from_bytes(data[i+3:i+5],'big'); fid=data[i+2]; hit=False
    cnt[fid]=cnt.get(fid,0)+1
    for pid,o,v,rng in pats:
        if pid!=fid or not rng[0]<=cnt[fid]<=rng[1]: continue
        if o.startswith('z'):
            lo,hi=[int(x,16) for x in o[1:].split('-')]
            for j in range(lo,min(hi,ln)):
                if data[i+5+j]==0: data[i+5+j]=v[0]; hit=True
        else:
            o=int(o,16)
            if o+len(v)<=ln: data[i+5+o:i+5+o+len(v)]=v; hit=True
    if hit:
        s=sum(data[i:i+5+ln])&0xFFFFFFFF; data[i+5+ln:i+9+ln]=s.to_bytes(4,'big'); n+=1
    i+=ln+9
out=open(sys.argv[2],'w'); j=0
while j<len(data):
    k=j
    while k<len(data) and ts[k]==ts[j]: k+=1
    out.write('%d %s\n'%(ts[j],data[j:k].hex())); j=k
print('patched',n,'frames')
