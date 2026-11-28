#!/usr/bin/env python3
"""inic_server.py <tcp port> [<inic model file>]: the MOST interface chip stand-in (hmiemu/ports/inic.py, or another file with the same
sent() / tick() functions) served to the QEMU board minijade (JADE_MLB with JADE_INIC=<port>), which carries the MediaLB channels and asks
this process for the chip's answers. One connection; lines in both directions:
    board -> here:  "s <channel> <time> <hex port message>"   a message the firmware transmitted on that MediaLB channel
                    "t <time>"                                 time passes (the stand-in's scripted and live messages)
    here -> board:  "<n>" then n lines "<channel> <hex port message>": what to put into the receive channels
<time> is the board's virtual time in microseconds; the stand-in uses it only to order its script. INIC_LIVE and INIC_SCRIPT work as with armrun.py."""
import os
import socket
import sys


def main(argv):
    port = int(argv[0]); model = argv[1] if len(argv) > 1 else os.path.join(os.path.dirname(os.path.abspath(__file__)), 'inic.py')
    ns = {'__file__': os.path.abspath(model)}; exec(open(model).read(), ns)
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM); srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(('127.0.0.1', port)); srv.listen(1)
    print('inic: waiting for the board on port %d' % port, flush=True)
    c, _ = srv.accept(); f = c.makefile('rwb', buffering=0); sent = taken = 0
    for line in f:
        w = line.split()
        if not w: continue
        out = []
        if w[0] == b's' and len(w) >= 4:
            sent += 1; out = ns['sent'](int(w[1]), bytes.fromhex(w[3].decode()), int(w[2])) or []
        elif w[0] == b't' and 'tick' in ns:
            out = ns['tick'](int(w[1])) or []
        taken += len(out)
        f.write(('%d\n' % len(out)).encode() + b''.join(('%d %s\n' % (ch, bytes(m).hex())).encode() for ch, m in out))
    print('inic: board gone; %d messages from the firmware, %d to it' % (sent, taken), flush=True)


if __name__ == '__main__':
    main(sys.argv[1:])
