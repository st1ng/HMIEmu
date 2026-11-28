#!/usr/bin/env python3
"""emerald_link.py <prefix> [seconds] [-v] [-s MS] [IDID:DATA | +MS | *MS ...]: plays the function processor on the link of the `emerald` QEMU board
(EMERALD_LINK=<prefix>, files <prefix>.in / <prefix>.out; boards/qemu/emerald.c, docs/families/bmw-i8.md section 6). Start it before QEMU.

The protocol is the one the MINI digital cluster's graphics unit uses (docs/families/mini-digital.md): the graphics unit arms its SPI-USART port with a 16-byte
part and changes the level of its ready line (GPIO pin 33; "p 1.0 <level>" in <prefix>.out); the function processor then clocks 16 bytes in both
directions ("x <hex>" in .in; the unit's bytes come back as "x <hex>" in .out) - four parts make a 64-byte frame - and one acknowledge byte
(55 = the frame was good, 0F = bad check sum, F0 = nothing received). Frame: byte 0 = payload length, payload, filler FF, last two bytes = check sum
(here: the inverted 8-bit sum of the first 63 bytes in the last byte - found from the unit's own frames). Payload = segments: message id (2 bytes), length, data.
The unit has to be asked for a transaction by raising the request line ("g 1"; it goes down again after the frame): this script asks every second while
the link is idle and it has something to send or -a is given (always ask).
Messages are given as sSS.MM:DATA (the i8 unit's own segment format: length, service, message with bit 7 = last segment, data; all hex)
or as IDID:DATA (the MINI digital cluster's format, kept for comparison); +MS = pause, *MS = what follows is repeated every MS ms. -s MS: do not start before that much unit time.
Every frame the unit sends is printed."""
import sys, time, os


def csum(b):
    return ~sum(b) & 0xFF                                            # inverted 8-bit sum of the first 63 bytes (the unit's frames: checked on its own frames)


def frame(payload=b'', fill=0xFF):
    b = bytes([len(payload)]) + payload; b += bytes([fill]) * (63 - len(b))
    return b + bytes([csum(b)])


def segments(p):
    out = []
    while len(p) >= 3 and p[2] and len(p) >= 3 + p[2]:
        out.append('%02x%02x:%s' % (p[0], p[1], p[3:3 + p[2]].hex())); p = p[3 + p[2]:]
    return ' '.join(out)


def main():
    pre = sys.argv[1]; limit = float(sys.argv[2]) if len(sys.argv) > 2 else 120
    queue = []; cyc = []; period = 0; due = 0; always = '-a' in sys.argv; log = '-v' in sys.argv; start_ms = 0
    args = sys.argv[3:]
    for k, a in enumerate(args):
        if a == '-s': start_ms = int(args[k + 1])
    for a in args:
        if a[0] == '+' and a[1:].isdigit(): queue.append(int(a[1:])); continue
        if a[0] == '*': period = int(a[1:]); queue, first = cyc, queue; continue
        if a[0] == 's' and ':' in a:                                # sSS.MM:DATA = service SS (hex), message MM (hex), final segment (bit 7 set)
            ids, d = a[1:].split(':'); sv, mg = ids.split('.'); d = bytes.fromhex(d)
            queue.append(bytes([len(d), int(sv, 16), int(mg, 16) | 0x80]) + d); continue
        if ':' not in a or len(a) < 5: continue
        i, d = bytes.fromhex(a[:4]), a[5:]
        d = bytes.fromhex(open(d[1:]).read() if d.startswith('@') else d)
        if i[0] >> 4 == 2:                                         # variable length: first part 1L LL, further parts 2N
            parts = [bytes([0x10 | len(d) >> 8, len(d) & 255]) + d[:55]]; d = d[55:]; k = 1
            while d: parts.append(bytes([0x20 | k]) + d[:56]); d = d[56:]; k = (k + 1) & 15
        else: parts = [d]
        queue += [i + bytes([len(x)]) + x for x in parts]
    if period: queue = first
    if os.path.exists(pre + '.out'): os.remove(pre + '.out')
    open(pre + '.in', 'w').close(); cmd = open(pre + '.in', 'a')
    while not os.path.exists(pre + '.out'): time.sleep(0.05)
    out = open(pre + '.out'); end = time.time() + limit; rx = b''; step = -1; n = 0; f = frame(); level = None
    def send(x): cmd.write(x); cmd.flush()
    last_ask = time.time(); unit_ms = 0; asked = False
    while time.time() < end:
        line = out.readline()
        if not line or not line.endswith('\n'):
            time.sleep(0.005)
            if step < 0 and time.time() - last_ask > 1.0 and unit_ms >= start_ms and (always or queue or period):
                last_ask = time.time()
                if asked: send('g 0\n'); time.sleep(0.05)      # no answer: release the request line and ask again
                asked = True; send('g 1\n')
            continue
        t, kind, *rest = line.split(); unit_ms = int(t)
        if log: print(line.strip(), flush=True)
        if kind == 'p' and rest[0] == '1.0':
            if rest[1] == level: continue
            level = rest[1]
            if step < 0 and not asked: continue                  # the unit's own changes (start-up) are not an answer to a request
            if step < 0:
                pay = b''; now = int(t)
                if queue and isinstance(queue[0], int): queue[0:1] = [(now + queue[0],)]
                if queue and isinstance(queue[0], tuple) and now >= queue[0][0]: queue.pop(0)
                if not queue and period and now >= due: queue += cyc; due = now + period
                while queue and isinstance(queue[0], bytes) and len(pay) + len(queue[0]) <= 60: pay += queue.pop(0)
                step = 0; rx = b''; f = frame(pay)
                if not asked: send('g 1\n')
                if pay: print('%s ms sending %s' % (t, segments(pay)), flush=True)
            if 0 <= step < 4: send('x %s\n' % f[step * 16:step * 16 + 16].hex(' ')); step += 1
            elif step == 4: send('x 55\n'); step = 5
        elif kind == 'x':
            b = bytes.fromhex(''.join(rest))
            if step <= 4: rx += b
            if step == 5:
                n += 1; ok = len(rx) >= 64 and csum(rx[:63]) == rx[63]
                print('%s ms frame %d: len %02x %s | %s | ack from unit %02x' % (t, n, rx[0], 'ok' if ok else 'BAD SUM', segments(rx[1:1 + (rx[0] & 0x7F)]), b[0]), flush=True)
                send('g 0\n'); step = -1; asked = False; last_ask = 0 if queue else time.time()
    print('%d frames' % n)


main()
