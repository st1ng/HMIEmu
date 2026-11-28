#!/usr/bin/env python3
"""SOME/IP service and method ids from a cluster's graphics image (Thumb-2 code generated from the FIBEX description).

    someip_ids.py <image> <hex load address>

Three things are read from the code, no table exists in readable form:
  names    'movw r1, #0xB0xx' followed by 'adr r3, <text>' = a service registered under its local name (fibex4services.<..>)
  calls    the routine most often called right after 'movw r1, #0xB0xx' takes (message, service id, method id): every call with
           both as constants, and the first text the code refers to after it ("fail to send <Service>::<method>."; one method per
           service shows the neighbouring "mailbox is full" text instead)
  headers  (older generator, e.g. the 2018 G-series Basis image) 'movw r, #0xB0xx; strh r, [rb]' with 'strh rm, [rb, #2]': the id
           pair stored into a message header
Method ids 8xxx are events."""
import struct, sys, re, collections
from capstone import *

d = open(sys.argv[1], 'rb').read(); BASE = int(sys.argv[2], 16)
md = Cs(CS_ARCH_ARM, CS_MODE_THUMB); md.skipdata = True

def cstr(va):
    o = va - BASE
    for oo in (o, o + 1, o + 2, o + 3):
        if 0 <= oo < len(d):
            e = d.find(b'\0', oo); s = d[oo:e]
            if 6 <= len(s) < 140 and all(32 <= c < 127 for c in s): return s.decode()
    return None

def movw(o):
    h1, h2 = struct.unpack_from('<HH', d, o)
    if (h1 & 0xFBF0) == 0xF240 and not h2 & 0x8000:
        return ((h1 & 0xF) << 12) | (((h1 >> 10) & 1) << 11) | (((h2 >> 12) & 7) << 8) | (h2 & 0xFF)
    return None

def bl_target(o):
    h1, h2 = struct.unpack_from('<HH', d, o)
    if (h1 & 0xF800) == 0xF000 and (h2 & 0xD000) == 0xD000:
        s = (h1 >> 10) & 1; i1 = 1 - (((h2 >> 13) & 1) ^ s); i2 = 1 - (((h2 >> 11) & 1) ^ s)
        off = (s << 24) | (i1 << 23) | (i2 << 22) | ((h1 & 0x3FF) << 12) | ((h2 & 0x7FF) << 1)
        return BASE + o + 4 + (off - (1 << 25) if s else off)
    return None

sites = [(o, movw(o)) for o in range(0, len(d) - 4, 2) if movw(o) is not None and 0xB000 <= movw(o) <= 0xB0FF]
names = collections.defaultdict(set); after = collections.Counter(); headers = collections.defaultdict(set)
for o, sid in sites:
    ins = list(md.disasm(d[o:o + 0x60], BASE + o))
    if not ins: continue
    sreg = ins[0].op_str.split(',')[0]; reg = {}; base = None
    for k, i in enumerate(ins[1:], 1):
        if sreg == 'r1' and k < 8:
            if i.mnemonic in ('adr', 'adr.w') and i.op_str.startswith('r3'):
                m = re.search(r'#(0x[0-9a-f]+|\d+)', i.op_str); t = cstr(((i.address + 4) & ~3) + int(m.group(1), 0)) if m else None
                if t: names[sid].add(t)
            if i.mnemonic == 'bl': after[int(i.op_str[1:], 16)] += 1; sreg = None
        m = re.match(r'(r\d+), #(0x[0-9a-f]+|\d+)$', i.op_str)
        if i.mnemonic in ('movs', 'mov', 'movw', 'mov.w') and m: reg[m.group(1)] = int(m.group(2), 0)
        a = re.match(r'(r\d+), \[(r\d+|sp)(?:, #(0x[0-9a-f]+|\d+))?\]', i.op_str) if i.mnemonic == 'strh' else None
        if a:
            off = int(a.group(3), 0) if a.group(3) else 0
            if a.group(1) == ins[0].op_str.split(',')[0] and off == 0 and base is None: base = a.group(2)
            elif base is not None and a.group(2) == base and off == 2 and a.group(1) in reg: headers[sid].add(reg[a.group(1)])
calls = collections.defaultdict(dict)
if after and after.most_common(1)[0][1] >= 10:
    target = after.most_common(1)[0][0]
    for o in range(0, len(d) - 4, 2):
        if bl_target(o) != target: continue
        r1 = r2 = None
        for i in md.disasm(d[o - 44:o], BASE + o - 44):
            m = re.match(r'(r1|r2), #(0x[0-9a-f]+|\d+)$', i.op_str)
            if i.mnemonic in ('movw', 'movs', 'mov', 'mov.w') and m:
                if m.group(1) == 'r1': r1 = int(m.group(2), 0)
                else: r2 = int(m.group(2), 0)
        if r1 is None or not 0xB000 <= r1 <= 0xB0FF or r2 is None: continue
        txt = None
        for i in md.disasm(d[o + 4:o + 4 + 0x140], BASE + o + 4):
            if i.mnemonic in ('adr', 'adr.w'):
                m = re.search(r'#(0x[0-9a-f]+|\d+)', i.op_str); t = cstr(((i.address + 4) & ~3) + int(m.group(1), 0)) if m else None
                if t and ('::' in t or 'fail' in t): txt = t; break
            if i.mnemonic in ('pop', 'pop.w') and 'pc' in i.op_str: break
        calls[r1].setdefault(r2, set()).add(txt)
for sid in sorted(set(names) | set(calls) | set(headers)):
    print('service %04X  %s' % (sid, ' / '.join(sorted(names.get(sid, [])))))
    for m_ in sorted(calls.get(sid, {})):
        t = ' / '.join(sorted(x for x in calls[sid][m_] if x))
        print('   %04X  %s' % (m_, re.sub(r'^F?fail to send |\.$', '', t)))
    if sid in headers and sid not in calls: print('   in message headers: ' + ' '.join('%04X' % x for x in sorted(headers[sid])))
