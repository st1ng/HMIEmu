#!/usr/bin/env python3
"""minidig_link.py <prefix> [seconds]: plays the function processor on the MINI digital cluster's link for QEMU's minidig board
(MINIDIG_LINK=<prefix>, files <prefix>.in / <prefix>.out, see boards/qemu/minidig.c). Start it before QEMU.

The link as the graphics unit's application handles it (Application_VAS 0040F000..00411000):
- the cluster changes the level of its ready line (GPIO1 pin 0) every time it has armed its SPI port; the master holds its own
  request line (GPIO5 pin 14) up during a transaction (raising it while the link is idle asks the cluster for one); the master then clocks a 64-byte frame in four
  16-byte parts, both directions at once, and after that one acknowledge byte (55 = your frame was good, 0F = bad check sum,
  F0 = nothing received);
- frame: byte 0 = payload length (bit 7 has a meaning of its own, not used here), payload, filler, and in the last two bytes the
  check sum = inverted 16-bit sum of the big-endian words of the first 62 bytes;
- payload = segments one after another: message id (2 bytes), length, data; long messages start their data with ISO-TP-like
  bytes (1L LL = first frame with total length, 2N = consecutive frame).
--live=<file>: the run's CAN bridge writes the values the user sets (the app's controls, `probe`) there, one line "<hex id> <hex data>" each; every line is a link message (the id is the
link message's, 1720 terminal state, 1937 speed) that is sent when its data changed and again once a second.
Arguments after the time limit: messages to send, as IDID:DATA in hex (for example 170d:01); they go out in the frames exchanged
when the cluster asks for a transaction, or in one this script asks for itself (request line up) when the link is idle; ids 2xxx are
sent in the variable-length form. +MS between messages is a pause (cluster time); ?IDID[:DATA] holds the messages after it back until the cluster has sent that message
(DATA = its first bytes in hex; the HMI's ignition / HUD handling only takes a change that comes after its start, a fixed time is not enough); the messages after *MS are sent every MS ms. Every frame the cluster sends is
printed; -v prints the raw events too; -m: the master may ask for the very first transaction too;
-r: every byte goes over the line bit-reversed (G30 Mid).
Wake pipes: when <prefix>.kw and <prefix>.gw exist (named pipes the run makes), the script wakes the board through .kw after each command
and waits on .gw instead of polling, so it answers within a fraction of a millisecond.
-R MS: when the cluster stops in the middle of a frame for MS milliseconds (it cancels a transfer on a request-line edge it takes for a
stray one), drop the request line and start over; -A MS: ask for a transaction after MS milliseconds of idle link (default 500).
--g45-safety=<table file>: also send, with every periodic batch, the IC_B-G4_5 cluster's safety messages (docs/families/g-basis-g45.md, section 3.5): gear data
220B (all fields, a counter in its last byte, CRC-8 with start value 23h over the nine field bytes in the order the receiver stores them) and
check-control data 2209 (its counter byte and CRC, start value 42h over the 65 stored bytes); <table file> holds the 256-byte CRC table, which the
set-up takes out of the unit's image."""
import sys, time, os, select

def csum(b):
    s = 0
    for i in range(0, len(b), 2): s += b[i] << 8 | b[i + 1]
    return ~s & 0xFFFF

def frame(payload=b'', fill=0xFF):
    b = bytes([len(payload)]) + payload; b += bytes([fill]) * (62 - len(b)); c = csum(b)
    return b + bytes([c >> 8, c & 255])

def segments(p):
    out = []
    while len(p) >= 3 and p[2] and len(p) >= 3 + p[2]:
        out.append('%02x%02x:%s' % (p[0], p[1], p[3:3 + p[2]].hex())); p = p[3 + p[2]:]
    return ' '.join(out)

def opt(name, default=None):
    for a in sys.argv:
        if a.startswith(name): return a[len(name):]
    return default

class G45Safety:
    """the IC_B-G4_5 cluster's periodic safety messages; fields are zero except the counters"""
    def __init__(self, table):
        self.t = open(table, 'rb').read(); self.n = 0
    def crc(self, seed, data):
        c = self.t[self.t[seed & 0xFF] ^ (seed >> 8)]
        for b in data: c = self.t[b ^ c]
        return c
    def messages(self):
        k = self.n & 0xFF; self.n += 1; out = []
        w = bytes(8) + bytes([k])                                      # 220B: 3 x u16, 3 x u8 (the last is the counter); stored with the u16 bytes swapped
        mem = bytes([w[1], w[0], w[3], w[2], w[5], w[4], w[6], w[7], w[8]])
        d = bytes([0x7F]) + w + bytes([self.crc(0x23, mem)]); out.append(bytes([0x22, 0x0B, len(d) + 2, 0x10, len(d)]) + d)
        mem = bytes(64) + bytes([k])                                   # 2209: only the byte of presence bit 20h (the counter) and the CRC (bit 40h)
        d = bytes([0x60, k, self.crc(0x42, mem)]); out.append(bytes([0x22, 0x09, len(d) + 2, 0x10, len(d)]) + d)
        return out

class Live:
    """values that arrive while the link runs (hmiemu/ports/endpoints.py CanFileBridge writes "<hex id> <hex data>" lines): the newest per id, sent as link messages"""
    REPEAT = 1.0

    def __init__(self, path):
        self.path = path; self.f = None; self.pos = 0; self.last = {}

    def poll(self, queue, now):
        if not self.path: return
        if self.f is None:
            if not os.path.exists(self.path): return
            self.f = open(self.path, 'r')
        self.f.seek(self.pos)
        while True:
            line = self.f.readline()
            if not line or not line.endswith('\n'): break
            self.pos = self.f.tell()
            w = line.split()
            try: i = int(w[0], 16); d = bytes.fromhex(w[1]) if len(w) > 1 else b''
            except (ValueError, IndexError): continue
            if not 0 <= i <= 0xFFFF or i >> 12 == 2 or len(d) > 55: continue          # 2xxx: the variable length form is not live
            self.last[i] = [d, 0.0]
        for i, e in self.last.items():
            if now - e[1] >= self.REPEAT:
                e[1] = now; queue.append(bytes([i >> 8, i & 255, len(e[0])]) + e[0])

def main():
    pre = sys.argv[1]; limit = float(sys.argv[2]) if len(sys.argv) > 2 else 120
    queue = []; cyc = []; period = 0; due = 0; live = Live(opt('--live='))
    safety = G45Safety(opt('--g45-safety=')) if opt('--g45-safety=') else None
    recover = float(opt('-R', '0') or 0) / 1000; ask = float(opt('-A', '500') or 500) / 1000
    for a in sys.argv[3:]:                                         # IDID:DATA ... (DATA may be @file with hex text)
        if a[0] == '-': continue
        if a[0] == '+': queue.append(int(a[1:])); continue         # +MS: pause
        if a[0] == '?': queue.append(('wait', a[1:5].lower(), a[6:].lower())); continue   # ?IDID[:DATA]: wait for this message from the cluster
        if a[0] == '*': period = int(a[1:]); queue, first = cyc, queue; continue   # *MS: what follows is sent again and again
        if ':' not in a: continue
        i, d = bytes.fromhex(a[:4]), a[5:]
        d = bytes.fromhex(open(d[1:]).read() if d.startswith('@') else d)
        if i[0] >> 4 == 2:                                         # variable length: first part 1L LL, further parts 2N (N = 1, 2 .. F, 0, 1 ..)
            parts = [bytes([0x10 | len(d) >> 8, len(d) & 255]) + d[:55]]; d = d[55:]; k = 1
            while d: parts.append(bytes([0x20 | k]) + d[:56]); d = d[56:]; k = (k + 1) & 15
        else: parts = [d]
        queue += [i + bytes([len(x)]) + x for x in parts]
    if period: queue = first
    if os.path.exists(pre + '.out'): os.remove(pre + '.out')
    open(pre + '.in', 'w').close(); cmd = open(pre + '.in', 'a')
    while not os.path.exists(pre + '.out'): time.sleep(0.05)
    out = open(pre + '.out'); end = time.time() + limit; rx = b''; step = -1; n = 0; f = frame(); log = '-v' in sys.argv
    rev = (lambda b: bytes(int('{:08b}'.format(x)[::-1], 2) for x in b)) if '-r' in sys.argv else (lambda b: b)   # -r: bytes go bit-reversed
    kw = gw = None
    if os.path.exists(pre + '.kw') and os.path.exists(pre + '.gw'):
        kw = os.open(pre + '.kw', os.O_RDWR | os.O_NONBLOCK); gw = os.open(pre + '.gw', os.O_RDWR | os.O_NONBLOCK)
    def send(x):
        cmd.write(x); cmd.flush()
        if kw is not None:
            try: os.write(kw, b'k')
            except BlockingIOError: pass
    idle = time.time(); asked = False; level = '0'; got = set()
    while time.time() < end:
        live.poll(queue, time.time())
        line = out.readline()
        if not line or not line.endswith('\n'):
            if gw is not None:
                if select.select([gw], [], [], 0.005)[0]:
                    try: os.read(gw, 4096)
                    except BlockingIOError: pass
            else: time.sleep(0.005)
            if recover and step >= 0 and time.time() - idle > recover:   # the cluster gave the frame up: start over
                if log: print('recovered at step %d' % step, flush=True)
                send('g 0\n'); step = -1; asked = False; idle = time.time(); continue
            if step < 0 and (queue or period) and (n or '-m' in sys.argv) and not asked and time.time() - idle > ask: asked = True; send('g 1\n')   # ask for a transaction ourselves
            continue
        idle = time.time()
        t, kind, *rest = line.split()
        if log: print(line.strip(), flush=True)
        if kind == 'p' and rest[0] == '1.0':                       # every change of the cluster's line = "next part is armed"
            if rest[1] == level: continue
            level = rest[1]
            if step < 0:
                pay = b''; now = int(t)
                if queue and isinstance(queue[0], int): queue[0:1] = [(now + queue[0],)]
                if queue and isinstance(queue[0], tuple) and queue[0][0] == 'wait':                       # holds the rest back until the cluster has sent it
                    wid, wd = queue[0][1], queue[0][2]
                    if any(i == wid and d.startswith(wd) for i, d in got): queue.pop(0); print('%s ms the cluster has sent %s%s' % (t, wid, ':' + wd if wd else ''), flush=True)
                elif queue and isinstance(queue[0], tuple) and now >= queue[0][0]: queue.pop(0)
                if not queue and period and now >= due: queue += cyc + (safety.messages() if safety else []); due = now + period
                while queue and isinstance(queue[0], bytes) and len(pay) + len(queue[0]) <= 60: pay += queue.pop(0)
                step = 0; rx = b''; f = frame(pay); send('w 1\n' if asked else 'g 1\nw 1\n')
                if pay: print('%s ms sending %s' % (t, segments(pay)), flush=True)
            if 0 <= step < 4: send('x %s\n' % rev(f[step * 16:step * 16 + 16]).hex(' ')); step += 1
            elif step == 4: send('x %s\n' % rev(b'\x55').hex()); step = 5
        elif kind == 'x':
            b = rev(bytes.fromhex(''.join(rest)))
            if step <= 4: rx += b
            if step == 5:
                n += 1; ok = len(rx) >= 64 and csum(rx[:62]) == (rx[62] << 8 | rx[63])
                print('%s ms frame %d: len %02x %s | %s | ack from cluster %02x' % (t, n, rx[0], 'ok' if ok else 'BAD SUM', segments(rx[1:1 + (rx[0] & 0x7F)]), b[0]), flush=True)
                q = rx[1:1 + (rx[0] & 0x7F)]
                while ok and len(q) >= 3 and q[2] and len(q) >= 3 + q[2]: got.add(('%02x%02x' % (q[0], q[1]), q[3:3 + q[2]].hex())); q = q[3 + q[2]:]
                send('g 0\n'); step = -1; asked = False; idle = time.time()
    print('%d frames' % n)

main()
