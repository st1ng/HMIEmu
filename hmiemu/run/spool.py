#!/usr/bin/env python3
"""spool.py <named pipe> <spool dir>: drains the GPU command stream that the "minidig" board writes into a named pipe
(MINIDIG_GPUTRACE) as fast as it comes, so that the emulator never waits for the renderer, and hands it on in pieces:
<spool dir>/<number>.chk, numbered from 1, each complete when it appears (written as .part, then renamed). A piece is closed at
8 MB or 0.2 s after its first byte, whichever comes first. The renderer (liverender.py) reads the pieces in order and deletes them.
Ends at the end of the stream (the emulator closed the pipe) or on SIGTERM."""
import os
import select
import signal
import sys
import time

CHUNK = 8 << 20
AGE = 0.2


def main():
    pipe, d = sys.argv[1], sys.argv[2]
    os.makedirs(d, exist_ok=True)
    signal.signal(signal.SIGTERM, lambda *a: sys.exit(0))
    fd = os.open(pipe, os.O_RDONLY)                 # waits for the writer
    n = 0; out = None; size = 0; t0 = 0.0

    def close():
        nonlocal out, size
        if out is None: return
        out.close(); os.replace(os.path.join(d, '%08d.part' % n), os.path.join(d, '%08d.chk' % n)); out = None; size = 0

    try:
        while True:
            r = select.select([fd], [], [], AGE)[0]
            if r:
                b = os.read(fd, 1 << 20)
                if not b: break
                if out is None:
                    n += 1; out = open(os.path.join(d, '%08d.part' % n), 'wb'); t0 = time.time()
                out.write(b); size += len(b)
            if out is not None and (size >= CHUNK or time.time() - t0 >= AGE): close()
    finally:
        close()
        open(os.path.join(d, 'end'), 'w').close()


if __name__ == '__main__':
    main()
