#!/usr/bin/env python3
"""can_feed.py <file> <seconds> <id>:<hex data>[@<period ms>] ...: appends CAN frames to <file> in real time, each line
"<hex id> <hex data>", for the "minikss" board's CAN controller (MINIKSS_CAN=<prefix>, file <prefix>.in). A frame without a
period is sent once at the start; the default period for "@" without a number is 100 ms.

"/<hex number>" after a frame makes it a BMW checked frame: byte 1's low nibble counts 0..14 and byte 0 is the checksum
(CRC-8 with polynomial 1D over the number's two bytes and the bytes after byte 0), e.g. 3c:0000000000010a00@100/c5 for
the vehicle state message of the G30 (state "driving" = 0A in byte 6).
"/a" only counts in byte 1 (no checksum). "~<from>-<to>" at the very end limits a frame to that time window in seconds (for trying several contents in one run)."""
import sys, time

T = []
for i in range(256):
    c = i
    for _ in range(8): c = ((c << 1) ^ 0x1D) & 0xFF if c & 0x80 else (c << 1) & 0xFF
    T.append(c)


def checked(d, num, alive):
    b = bytearray.fromhex(d); b[1] = (b[1] & 0xF0) | alive
    if num < 0: return b.hex()                                    # "/a": only the counter
    c = T[T[num & 0xFF] ^ (num >> 8)]
    for x in b[1:]: c = T[c ^ x]
    b[0] = c
    return b.hex()


def main():
    if len(sys.argv) < 4: raise SystemExit(__doc__)
    f = open(sys.argv[1], 'a'); end = time.time() + float(sys.argv[2]); jobs = []
    for a in sys.argv[3:]:
        a, _, win = a.partition('~'); a, _, chk = a.partition('/'); fr, _, per = a.partition('@'); i, _, d = fr.partition(':')
        w0, _, w1 = win.partition('-')
        jobs.append([int(i, 16), d, (float(per or 100) / 1000.0) if '@' in a else None, float(w0 or 0), (-1 if chk == 'a' else int(chk, 16)) if chk else None, 0, float(w1) if w1 else 1e9])
    t0 = time.time()
    while time.time() < end:
        now = time.time() - t0
        for j in jobs:
            if j[3] is not None and now >= j[3] and now < j[6]:
                d = j[1]
                if j[4] is not None: d = checked(d, j[4], j[5]); j[5] = (j[5] + 1) % 15
                f.write('%x %s\n' % (j[0], d)); j[3] = j[3] + j[2] if j[2] else None
        f.flush(); time.sleep(0.002)


if __name__ == '__main__':
    main()
