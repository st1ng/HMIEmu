#!/usr/bin/env python3
"""qgdb.py: a small client for QEMU's debugger port (started with -gdb tcp::PORT), for ARM guests.

  qgdb.py PORT command [command ...]

Commands, done in order:
  regs                 print r0..r15 and cpsr
  run:SECONDS          let the guest run for that long, then stop it
  step:N               N single steps, printing pc
  mem:ADDR:LEN         hex dump (ADDR as the guest's current mapping sees it)
  str:ADDR             the text at ADDR
  set:ADDR:HEX         write bytes
  reg:N:HEX            set register N
  bp:ADDR / del:ADDR   set / remove a breakpoint
  cont:SECONDS         run until a breakpoint or for at most SECONDS; prints where it stopped
  log:ADDR:COUNT:SECONDS  breakpoint at ADDR; each time it is hit, print r0..r3, lr and the text at r0; at most COUNT hits
  pcs:COUNT:MS         sample pc COUNT times, MS apart (where does it spend its time)
  calls:DEPTH:STEPS    single-step from here until the current function returns (or STEPS steps), printing calls down to DEPTH
                       with r0..r3 and what each returned
  kill                 end QEMU
"""
import socket, sys, time, select, struct


class G:
    def __init__(s, port):
        s.k = socket.create_connection(('127.0.0.1', port)); s.k.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        s.buf = b''; s.bps = set(); s.cmd('qSupported'); s.cmd('?')

    def send(s, p):
        b = p.encode() if isinstance(p, str) else p
        s.k.sendall(b'$' + b + b'#' + b'%02x' % (sum(b) & 255))

    def recv(s, wait=None):
        end = None if wait is None else time.time() + wait
        while True:
            a = s.buf.find(b'$'); h = s.buf.find(b'#', a + 1) if a >= 0 else -1
            if a >= 0 and h >= 0 and len(s.buf) >= h + 3:
                p = s.buf[a + 1:h]; s.buf = s.buf[h + 3:]; s.k.sendall(b'+'); return p
            t = None if end is None else max(0, end - time.time())
            if not select.select([s.k], [], [], t)[0]: return None
            d = s.k.recv(65536)
            if not d: raise SystemExit('QEMU closed the connection')
            s.buf += d

    def cmd(s, p):
        s.send(p); return s.recv()

    def regs(s):
        r = s.cmd('g'); v = [struct.unpack('<I', bytes.fromhex(r[i * 8:i * 8 + 8].decode()))[0] for i in range(16)]
        c = s.cmd('p19')
        try: v.append(struct.unpack('<I', bytes.fromhex(c.decode()))[0])
        except Exception: v.append(0)
        return v

    def mem(s, a, n):
        out = b''
        while n:
            m = min(n, 0x800); r = s.cmd('m%x,%x' % (a, m))
            if r.startswith(b'E'): break
            out += bytes.fromhex(r.decode()); a += m; n -= m
        return out

    def text(s, a, n=200):
        d = s.mem(a, n); z = d.find(b'\0')
        return (d if z < 0 else d[:z]).decode('latin1')

    def stop(s):
        s.k.sendall(b'\x03'); return s.recv()

    def go(s, secs):
        if s.bps:                                         # QEMU does not step over a breakpoint at pc by itself
            pc = s.regs()[15]
            if pc in s.bps: s.cmd('z1,%x,4' % pc); s.cmd('s'); s.cmd('Z1,%x,4' % pc)
        s.send('c'); r = s.recv(secs)
        return (r, True) if r is not None else (s.stop(), False)


def show(v):
    print(' '.join('r%d=%08x' % (i, v[i]) for i in range(8))); print(' '.join('r%d=%08x' % (i, v[i]) for i in range(8, 13)), 'sp=%08x lr=%08x pc=%08x cpsr=%08x' % tuple(v[13:17]))


def run(g, cmds):
    for c in cmds:
        p = c.split(':'); k = p[0]
        if k == 'regs': show(g.regs())
        elif k == 'run': g.go(float(p[1])); show(g.regs())
        elif k == 'step':
            for _ in range(int(p[1])): g.cmd('s'); print('pc=%08x' % g.regs()[15])
        elif k == 'mem':
            a = int(p[1], 16); d = g.mem(a, int(p[2], 16))
            for i in range(0, len(d), 16): print('%08x  %s' % (a + i, d[i:i + 16].hex(' ')))
            if not d: print('%08x: not readable' % a)
        elif k == 'str': print(repr(g.text(int(p[1], 16))))
        elif k == 'set': print(g.cmd('M%x,%x:%s' % (int(p[1], 16), len(p[2]) // 2, p[2])).decode())
        elif k == 'reg': print(g.cmd('P%x=%s' % (int(p[1]), struct.pack('<I', int(p[2], 16)).hex())).decode())
        elif k == 'bp': g.bps.add(int(p[1], 16)); print(g.cmd('Z1,%x,4' % int(p[1], 16)).decode())
        elif k == 'del': g.bps.discard(int(p[1], 16)); print(g.cmd('z1,%x,4' % int(p[1], 16)).decode())
        elif k == 'cont':
            r, hit = g.go(float(p[1])); print('breakpoint' if hit else 'time over', r.decode()[:40]); show(g.regs())
        elif k == 'log':
            a = int(p[1], 16); g.cmd('Z1,%x,4' % a); g.bps.add(a); end = time.time() + float(p[3]); n = 0
            while n < int(p[2]) and time.time() < end:
                r, hit = g.go(max(0.1, end - time.time()))
                if not hit: break
                v = g.regs(); n += 1
                print('%08x(%08x %08x %08x %08x) lr=%08x %r' % (a, v[0], v[1], v[2], v[3], v[14], g.text(v[0], 120)), flush=True)
            g.cmd('z1,%x,4' % a); g.bps.discard(a); print('%d hits' % n)
        elif k == 'pcs':
            seen = {}
            for _ in range(int(p[1])):
                g.go(int(p[2]) / 1000); pc = g.regs()[15]; seen[pc] = seen.get(pc, 0) + 1
            for pc, n in sorted(seen.items(), key=lambda x: -x[1])[:30]: print('%08x %d' % (pc, n))
        elif k == 'calls':
            md, left = int(p[1]), int(p[2]); v = g.regs(); stack = [v[14] & ~1]; skip = None
            while left > 0 and stack:
                if skip is not None:                      # deeper than wanted: run to the return address
                    g.cmd('Z1,%x,2' % skip); g.send('c'); r = g.recv(20)
                    if r is None: g.stop(); print('  no return within 20 s, pc=%08x' % g.regs()[15]); g.cmd('z1,%x,2' % skip); break
                    g.cmd('z1,%x,2' % skip); skip = None; v = g.regs()
                    if stack and v[15] == stack[-1]: stack.pop(); print('%s= %08x' % ('  ' * len(stack), v[0]), flush=True)
                    continue
                old = v; g.cmd('s'); left -= 1; v = g.regs()
                if v[15] == stack[-1]: stack.pop(); print('%s= %08x' % ('  ' * len(stack), v[0]), flush=True); continue
                if v[14] != old[14] and (v[14] & ~1) in (old[15] + 2, old[15] + 4) and abs(v[15] - old[15]) > 4 or (v[13] < 0x40000000) != (old[13] < 0x40000000):
                    print('%s%08x: %08x(%08x %08x %08x %08x)' % ('  ' * len(stack), old[15], v[15], v[0], v[1], v[2], v[3]), flush=True)
                    stack.append(v[14] & ~1 if v[13] < 0x40000000 or old[13] >= 0x40000000 else old[15] + 4)
                    if len(stack) > md: skip = stack[-1]
            print('stopped at pc=%08x, %d steps left' % (v[15], left))
        elif k == 'stk':
            v = g.regs(); d = g.mem(v[13], 4 * int(p[1])); lo, hi = int(p[2], 16), int(p[3], 16)
            w = struct.unpack('<%dI' % (len(d) // 4), d)
            print('pc=%08x lr=%08x stack: %s' % (v[15], v[14], ' '.join('%08x' % x for x in w if lo <= x < hi)))
        elif k == 'phys': print(g.cmd('Qqemu.PhyMemMode:' + p[1]).decode())
        elif k == 'kill':
            g.send('k'); return
        elif k == 'img':                                  # img:FILE:BASE: go on until the code at pc is that of FILE loaded at BASE
            d = open(p[1], 'rb').read(); b = int(p[2], 16)
            while True:
                pc = g.regs()[15] & ~3
                if g.mem(pc, 8) == d[pc - b:pc - b + 8]: break
                r, hit = g.go(float(p[3]) if len(p) > 3 else 60)
                if not hit: print('time over'); break
        else: raise SystemExit('unknown command ' + c)


if __name__ == '__main__':
    run(G(int(sys.argv[1])), sys.argv[2:])
