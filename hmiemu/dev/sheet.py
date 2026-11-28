import sys,zlib,struct
# sheet.py <out.png> <rows per image> <png>... : stack the top rows of several PNGs (same width) into one
def rd(p):
    d=open(p,'rb').read();i=8;idat=b''
    while i<len(d):
        n,t=struct.unpack('>I4s',d[i:i+8])
        if t==b'IHDR': w,h,bd,ct=struct.unpack('>IIBB',d[i+8:i+18])
        if t==b'IDAT': idat+=d[i+8:i+8+n]
        i+=12+n
    raw=zlib.decompress(idat);bpp={2:3,6:4}[ct];rows=[];prev=bytearray(w*bpp);o=0
    for y in range(h):
        f=raw[o];line=bytearray(raw[o+1:o+1+w*bpp]);o+=1+w*bpp
        for x in range(len(line)):
            a=line[x-bpp] if x>=bpp else 0;b=prev[x];c=prev[x-bpp] if x>=bpp else 0
            if f==1: line[x]=(line[x]+a)&255
            elif f==2: line[x]=(line[x]+b)&255
            elif f==3: line[x]=(line[x]+(a+b)//2)&255
            elif f==4:
                p=a+b-c;pa=abs(p-a);pb=abs(p-b);pc=abs(p-c)
                line[x]=(line[x]+(a if pa<=pb and pa<=pc else b if pb<=pc else c))&255
        rows.append(b''.join(bytes(line[i:i+3]) for i in range(0,len(line),bpp)));prev=line
    return w,h,rows
out=[];n=int(sys.argv[2])
for p in sys.argv[3:]:
    w,h,rows=rd(p); out+=rows[:n]+[b'\x50\x50\x50'*w]*2
raw=b''.join(b'\0'+r for r in out)
def ch(t,d): return struct.pack('>I',len(d))+t+d+struct.pack('>I',zlib.crc32(t+d))
open(sys.argv[1],'wb').write(b'\x89PNG\r\n\x1a\n'+ch(b'IHDR',struct.pack('>IIBBBBB',w,len(out),8,2,0,0,0))+ch(b'IDAT',zlib.compress(raw))+ch(b'IEND',b''))
