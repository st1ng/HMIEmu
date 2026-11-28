#!/usr/bin/env python3
"""Runs a cluster's ARM flash image on Unicorn with memory placed freely and every unknown address logged.

    armrun.py <steps> <file>@<hex address> [<file>@<hex address> ...] [--entry <hex>] [--ram <hex base>:<hex size>]...
              [--cpu 926|1176|a7|a9|r5] [--trace] [--stop-at <hex>] [--poll <n>] [--log-page <hex>]...
              [--poke <hex address>=<hex bytes>]... [--stop-on-abort] [--max-irq <n>]
              [--pulse <controller>:<source>:<period>[:<hex address>:<hex value>]]... [--pulse-from <block>]
              [--fast] [--gdc <hex host base>:<controller>:<source>] [--dump <hex address>:<hex length>:<file>]...
              [--i2c <hex base>:<controller>:<source>]... [--trace-range <lo>:<hi>:<from block>:<to block>] [--uart-trace <n>]
              [--uart <hex base>:<controller>:<source> [--uart-rx <block>:<hex bytes>]...]
              [--jade [--timer-irq <source>] [--tick <timer counts per instruction>]]
              [--irc0 <hex>] [--low <hex RAM base shown at address 0>]

Flash files (unpacked with swfl_unpack.py) are loaded at their addresses; RAM is mapped where --ram says (default
40000000:8000000, 1000000:100000 and 0:100000: the Fujitsu MB86R0x layout; the processor defaults to its ARM926). An access to memory nobody mapped is taken to be a peripheral register: its 4K page is mapped as
plain memory, the access is counted, and execution goes on. A register that is read --poll times in a row without being written
gets its value inverted (status waits pass); each such place is reported. At the end: where it stopped, the register pages touched
with read and write counts, the first accesses in order, and where the time went.
Needs unicorn (and capstone for --trace)."""
import collections, os, struct, sys
from unicorn import *
from unicorn.arm_const import *

def main():
    a = sys.argv[1:]
    steps = int(a[0]); files, rams, entry, trace, stop_at, poll = [], [], None, False, None, 3000; cpu = '926'; holds = {}; counters = {}; sdma = None; vect = None; ring = []; loads = []; regs0 = {}; logp = set(); plog = []; jade = False; tirq = 5; tick = 0.25; latch = False; trace_irq = 0; trace_after = 0; max_irq = 100000; stop_abort = False; pokes = []; pulses = []; pulse_from = 0; fast = 0; step = [1]; gdc = {'base': None, 'ist': 0, 'lists': [], 'todo': []}; dumps = []; i2cs = []; trng = None; tlog = []; uart = {'base': None, 'feeds': [], 'rx': bytearray(), 'tx': bytearray(), 'got': 0, 'lcr': 0, 'ier': 0}; xu = []; lsock = None; injects = []; watch_va = None; log_calls = []; log_msgs = []; log_dump = {}; peeks = []; mlb = None
    irc0 = 0xFFFE8000; low = 0x40000000; dma = None; tick_ms = 10
    i = 1
    while i < len(a):
        if a[i] == '--entry': entry = int(a[i + 1], 16); i += 2
        elif a[i] == '--irc0': irc0 = int(a[i + 1], 16); i += 2
        elif a[i] == '--low': low = int(a[i + 1], 16); i += 2
        elif a[i] == '--dma':                                    # <hex base>:<first source on controller 0>:<hex port>[,<hex port>...]: the chip's DMA controller moving blocks
            q = a[i + 1].split(':'); dma = {'base': int(q[0], 16), 'src': int(q[1]), 'ports': [int(x, 16) for x in q[2].split(',')], 'out': bytearray(), 'in': bytearray(), 'log': [], 'done': 0, 'tmo': []}; i += 2
        elif a[i] == '--dma-timeout':                            # <hex acknowledge register>:<controller>:<source>, one per --dma port in order: the port's receive time-out timer,
            q = a[i + 1].split(':'); dma['tmo'].append({'reg': int(q[0], 16), 'k': int(q[1]), 'src': int(q[2]), 'at': None}); i += 2   # asked 8000 blocks after a block came in, withdrawn by a write to the register
        elif a[i] == '--tick-ms': tick_ms = int(a[i + 1]); i += 2      # milliseconds a timer interrupt stands for in --link-sock time (default 10)
        elif a[i] == '--ram': b, s = a[i + 1].split(':'); rams.append((int(b, 16), int(s, 16))); i += 2
        elif a[i] == '--cpu': cpu = a[i + 1]; i += 2
        elif a[i] == '--poke': ad_, hx_ = a[i + 1].split('='); pokes.append((int(ad_, 16), bytes.fromhex(hx_))); i += 2
        elif a[i] == '--pulse':                                  # <controller 0-2>:<source>:<period in blocks>[:<hex address>:<hex value>]
            q = a[i + 1].split(':'); pulses.append([int(q[0]), int(q[1]), int(q[2]), int(q[3], 16) if len(q) > 3 else None, int(q[4], 16) if len(q) > 4 else 0, 0]); i += 2
        elif a[i] == '--uart':                                   # <hex base>:<controller>:<source>: a 16550-style port (registers 4 apart)
            q = a[i + 1].split(':'); uart.update(base=int(q[0], 16), k=int(q[1]), src=int(q[2])); i += 2
        elif a[i] == '--uart-tx':                                # <hex base>:<controller>:<source>[:<file>]: a second port the software sends on
            q = a[i + 1].split(':'); xu.append({'base': int(q[0], 16), 'k': int(q[1]), 'src': int(q[2]), 'out': q[3] if len(q) > 3 else None, 'feeds': [], 'rx': bytearray(), 'tx': bytearray(), 'got': 0, 'lcr': 0, 'ier': 0}); i += 2
        elif a[i] == '--link-sock':                              # <port>:<blocks a millisecond>: run in step with HudRun (HUD_LINK_SOCK): the --uart port
            q = a[i + 1].split(':'); lsock = {'port': int(q[0]), 'bpm': int(q[1]), 'ms': -1, 'peer': -1, 'sent': 0, 'feed': [0, bytearray()]}; uart['feeds'].append(lsock['feed']); i += 2   # receives, the first --uart-tx port sends
            if len(q) > 2: lsock['rec'] = open(q[2], 'w')        # [:<file>]: what arrived and when, a line "<ms> <hex>" each, for --link-play
        elif a[i] == '--link-play':                              # <file>:<blocks a millisecond>: that record played back at the same times, no other runner
            q = a[i + 1].rsplit(':', 1); lsock = {'port': None, 'bpm': int(q[1]), 'ms': -1, 'peer': -1, 'sent': 0, 'feed': [0, bytearray()]}; uart['feeds'].append(lsock['feed']); i += 2
            lsock['play'] = [(int(l.split()[0]), bytes.fromhex(l.split()[1])) for l in open(q[0]) if l.strip()]
        elif a[i] == '--inject':                                 # <block>:<hex function>:<hex words r0 struct>: from that block on, when the processor is
            q = a[i + 1].split(':'); injects.append({'at': int(q[0]), 'fn': int(q[1], 16), 'inst': int(q[2], 16), 'fkt': int(q[3], 16), 'op': int(q[4], 16), 'data': bytes.fromhex(q[5]) if len(q) > 5 else b''}); i += 2
        elif a[i] == '--log-msg':                                # <hex address>: a send routine (id in r0, length in r1, data at r2): print each call with its data
            log_msgs.append(int(a[i + 1], 16)); i += 2
        elif a[i] == '--log-call':                               # <hex address>[:<n>]: each time the application gets there: r0-r3, two stack words, bytes at the second
            q = a[i + 1].split(':'); log_calls.append(int(q[0], 16)); i += 2
            if len(q) > 1: log_dump[int(q[0], 16)] = int(q[1], 16)             # :<n hex>: also n bytes at r0
        elif a[i] == '--peek-va':                                # <hex address>:<hex length>: that application memory printed at the end and after each --inject
            q = a[i + 1].split(':'); peeks.append((int(q[0], 16), int(q[1], 16))); i += 2
        elif a[i] == '--watch-va':                               # <hex address>:<hex length>: after the first --inject, who reads that application memory
            q = a[i + 1].split(':'); watch_va = (int(q[0], 16), int(q[1], 16)); i += 2
        elif a[i] == '--uart-rx':                                # <block>:<hex bytes>: bytes that arrive on it from that block on
            q = a[i + 1].split(':'); uart['feeds'].append([int(q[0]), bytearray.fromhex(q[1])]); i += 2
        elif a[i] == '--uart-rx-file':                           # <block>:<file>: the file's bytes arrive from that block on
            q = a[i + 1].split(':', 1); uart['feeds'].append([int(q[0]), bytearray(open(q[1], 'rb').read())]); i += 2
        elif a[i] == '--uart-trace': uart['trace'] = int(a[i + 1]); i += 2      # the first-seen block addresses after the first byte taken
        elif a[i] == '--trace-range':                            # <hex lo>:<hex hi>:<from block>:<to block>: the blocks run in that address range, in order
            q = a[i + 1].split(':'); trng = (int(q[0], 16), int(q[1], 16), int(q[2]), int(q[3])); i += 2
        elif a[i] == '--mlb':                                    # <hex base>:<controller>:<source>: the MediaLB device interface (DCCR +00, SSCR +04, SMCR +0C,
            q = a[i + 1].split(':'); mlb = {'base': int(q[0], 16), 'k': int(q[1]), 'src': int(q[2]), 'log': [], 'clr': int(q[3], 16) if len(q) > 3 else 0, 'set': int(q[4], 16) if len(q) > 4 else 0x04000000,
                   'w': [], 'cecr': [0] * 4, 'cnb': [0] * 4, 'csr': [0] * 4, 'ready': [None] * 4, 'done': [], 'rxq': {0: [], 2: []}, 'tx': [], 'inic': None}; i += 2
        elif a[i] == '--mlb-isr': mlb['isr'] = int(a[i + 1], 16); i += 2      # <hex address>: the application's interrupt routine, called instead of raising the interrupt
        elif a[i] == '--inic':                                   # <python file>: defines sent(channel, data bytes, block) -> list of (channel, bytes) to deliver
            ns_ = {'__file__': os.path.abspath(a[i + 1])}; exec(open(a[i + 1]).read(), ns_); mlb['inic'] = ns_; i += 2   # base addresses +20.., channels +40 + 16 n)
        elif a[i] == '--i2c':                                    # <hex base>:<controller>:<source>: a Fujitsu I2C master whose every byte is acknowledged
            q = a[i + 1].split(':'); i2cs.append({'base': int(q[0], 16), 'k': int(q[1]), 'src': int(q[2]), 'bytes': [], 'todo': None}); i += 2
        elif a[i] == '--dump':                                   # <hex address>:<hex length>:<file>: that memory, written out at the end
            q = a[i + 1].split(':', 2); dumps.append((int(q[0], 16), int(q[1], 16), q[2])); i += 2
        elif a[i] == '--gdc':                                    # <hex host base>:<controller>:<source>[:<hex IST bit>]: the graphics controller takes display lists
            q = a[i + 1].split(':'); gdc.update(base=int(q[0], 16), k=int(q[1]), src=int(q[2]), bit=int(q[3], 16) if len(q) > 3 else 2); i += 2
        elif a[i] == '--fast': fast = 1000; i += 1                 # no call per block: slices of 1000 instructions, devices looked at between them
        elif a[i] == '--gdc-log': gdc['log'] = open(a[i + 1], 'wb'); i += 2     # every display list: block u32, address u32, count u32, the words
        elif a[i] == '--stop-on-abort': stop_abort = True; i += 1
        elif a[i] == '--pulse-from': pulse_from = int(a[i + 1]); i += 2
        elif a[i] == '--max-irq': max_irq = int(a[i + 1]); i += 2
        elif a[i] == '--jade': jade = True; i += 1
        elif a[i] == '--irc-latch': latch = True; i += 1
        elif a[i] == '--trace-irq': trace_irq = int(a[i + 1]); i += 2
        elif a[i] == '--trace-irq-after': trace_after = int(a[i + 1]); i += 2
        elif a[i] == '--timer-irq': tirq = int(a[i + 1]); i += 2
        elif a[i] == '--tick': tick = float(a[i + 1]); i += 2
        elif a[i] == '--log-page': logp.add(int(a[i + 1], 16) & ~0xFFF); i += 2
        elif a[i] == '--trace': trace = True; i += 1
        elif a[i] == '--stop-at': stop_at = int(a[i + 1], 16); i += 2
        elif a[i] == '--poll': poll = int(a[i + 1]); i += 2
        elif a[i] == '--sdma': sdma = {'base': int(a[i + 1], 16), 'intr': 0, 'n': 0}; i += 2      # <hex base>: an i.MX SDMA stand-in: a started channel 0 command is taken as done (its buffer descriptor's DONE bit cleared, the channel's interrupt bit set); no script runs
        elif a[i] == '--counter': ad_, rt_ = a[i + 1].split(':'); counters[int(ad_, 16)] = float(rt_); i += 2   # <hex address>:<counts a block>: a free-running 64-bit counter there (low word, high word at +4), e.g. the Cortex-A9 global timer
        elif a[i] == '--load': f_, ad_ = a[i + 1].split('@'); loads.append((f_, int(ad_, 16))); i += 2      # <file>@<hex address>: written into RAM that --ram mapped (an image a boot loader would have put there)
        elif a[i] == '--reg': r_, v_ = a[i + 1].split('='); regs0[int(r_)] = int(v_, 16); i += 2           # <n>=<hex value>: register n at the entry (what a boot loader hands over)
        elif a[i] == '--vectors': vect = int(a[i + 1], 16); i += 2      # <hex table>: exceptions are taken, through a table of handler addresses (word 1 reset, 3 undefined, 4 system call, 5 and 6 aborts: the Traveo's layout), as a boot ROM's vectors do
        elif a[i] == '--hold':                                   # <hex address>=<hex value>[/<hex mask>]: every read of that register gives the value (in the mask's bits)
            ad_, v_ = a[i + 1].split('='); v_, _, m_ = v_.partition('/'); holds[int(ad_, 16)] = (int(v_, 16), int(m_, 16) if m_ else 0xFFFFFFFF); i += 2
        else: f, ad = a[i].rsplit('@', 1); files.append((f, int(ad, 16))); i += 1
    if not rams: rams = [(0x40000000, 0x8000000), (0x01000000, 0x100000), (0, 0x100000)]
    uc = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    uc.ctl_set_cpu_model({'926': UC_CPU_ARM_926, 'a7': UC_CPU_ARM_CORTEX_A7, 'a9': UC_CPU_ARM_CORTEX_A9, '1176': UC_CPU_ARM_1176, 'r5': UC_CPU_ARM_CORTEX_R5}[cpu])
    mapped = []                                              # (lo, hi, kind)
    iohook = [None]; iolate = []
    keep = []
    def do_map(lo, size, kind):
        lo &= ~0xFFF; size = (size + 0xFFF) & ~0xFFF
        uc.mem_map(lo, size); mapped.append((lo, lo + size, kind))
        if kind == 'io':                                     # only register pages call back into Python
            if iohook[0]: uc.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, iohook[0], begin=lo, end=lo + size - 1)
            else: iolate.append((lo, size))
    # --jade: address 0 shows the start of the SDRAM (the kernel is linked at 40000000 and begins with its exception vectors; the
    # chip's remap puts them at 0, where an ARM926 takes its exceptions): one host buffer mapped at both places
    if jade:
        import ctypes
        asz = 0x100000; buf = ctypes.create_string_buffer(asz); keep.append(buf)
        rams = [(b, s) for b, s in rams if b != 0]
        for b, s in rams:
            if b == low:                                     # --low <hex RAM base>: which RAM shows at address 0 (default 40000000; the BMW F3x image puts its vectors in the chip's own RAM at 1000000)
                uc.mem_map_ptr(b, asz, UC_PROT_ALL, ctypes.addressof(buf)); mapped.append((b, b + asz, 'ram'))
                uc.mem_map_ptr(0, asz, UC_PROT_ALL, ctypes.addressof(buf)); mapped.append((0, asz, 'ram'))
                if s > asz: do_map(b + asz, s - asz, 'ram')
            else: do_map(b, s, 'ram')
    else:
        for b, s in rams: do_map(b, s, 'ram')
    # the flash files of one ECU interleave (each file's flat image has FF where another file's segments lie): one flash region
    # covering them all, and of each file only the 4K pages that are not all FF are written
    groups = []                                               # files less than 16 MB apart share one mapped range (gaps read FF), others get their own
    for f, ad in sorted(files, key=lambda x: x[1]):
        hi_ = ad + len(open(f, 'rb').read())
        if groups and ad - groups[-1][1] < 0x1000000: groups[-1][1] = max(groups[-1][1], hi_)
        else: groups.append([ad & ~0xFFFFF, hi_])
    for flo, fhi in groups: do_map(flo, fhi - flo, 'flash'); uc.mem_write(flo, b'\xff' * (((fhi - flo) + 0xFFF) & ~0xFFF))
    flo, fhi = groups[0][0], groups[-1][1]
    for f, ad in files:
        d = open(f, 'rb').read()
        for o in range(0, len(d), 0x1000):
            pg = d[o:o + 0x1000]
            if pg.count(0xFF) != len(pg): uc.mem_write(ad + o, pg)
    for f_, ad_ in loads: uc.mem_write(ad_, open(f_, 'rb').read())
    for ad_, by_ in pokes: uc.mem_write(ad_, by_)             # --poke <hex address>=<hex bytes>: bytes put into memory before the start
    if entry is None: entry = files[0][1]

    io = collections.OrderedDict()                           # address -> [reads, writes, first value written, last]
    pages = collections.OrderedDict(); first = []; streak = collections.Counter(); forced = {}; events = []
    def note(addr, size, value, write, pc):
        e = io.setdefault(addr, [0, 0, None, None]); p = pages.setdefault(addr & ~0xFFF, [0, 0])
        if write:
            e[1] += 1; p[1] += 1; e[3] = value; streak[addr] = 0
            if e[2] is None: e[2] = value
        else: e[0] += 1; p[0] += 1
        if len(first) < 400 and (e[0] + e[1]) <= 2: first.append('%s %08X%s @%08X' % ('W' if write else 'r', addr, '=%X' % value if write else '', pc))

    def on_unmapped(uc, access, addr, size, value, _):
        try: do_map(addr, 0x1000, 'io')
        except UcError as e_: events.append('could not map %08X (access size %d, pc %08X): %s' % (addr, size, uc.reg_read(UC_ARM_REG_PC), e_)); return False
        return True
    modelled = set()
    def ports(): return ([uart] if uart['base'] is not None else []) + xu
    def on_access(uc, access, addr, size, value, _):
        st['hooked'] = True
        pc = uc.reg_read(UC_ARM_REG_PC); w = access == UC_MEM_WRITE
        if jade:
            if w:
                jade_write(addr, value & 0xFFFFFFFF)
                if dma:
                    for t_ in dma['tmo']:
                        if addr == t_['reg']: st['pend'][t_['k']] &= ~(1 << t_['src']); st['recalc'] = True
                if gdc['base'] is not None and addr in (gdc['base'] + 0x20, gdc['base'] + 0x24, gdc['base'] + 0x48): gdc['todo'].append((addr - gdc['base'], value & 0xFFFFFFFF))
                if mlb and mlb['base'] <= addr < mlb['base'] + 0x400:
                    mlb['w'].append((addr - mlb['base'], value & 0xFFFFFFFF))
                    if len(mlb['log']) < 4000: mlb['log'].append('W%03X=%08X' % (addr - mlb['base'], value & 0xFFFFFFFF))
                for c_ in i2cs:                                  # the bus control register: start or continue = one byte goes out, MSS off = stop
                    if addr == c_['base'] + 4: c_['todo'] = value & 0xFF
                for u_ in ports():
                    if u_['base'] <= addr < u_['base'] + 0x20:
                        o_ = addr - u_['base']
                        if o_ == 0x0C: u_['lcr'] = value & 0xFF
                        elif o_ == 0x04 and not u_['lcr'] & 0x80:
                            if value & 2 and not u_['ier'] & 2: u_['thre'] = True      # transmit interrupt switched on: the register is empty
                            u_['ier'] = value & 0xFF
                        elif o_ == 0x00 and not u_['lcr'] & 0x80: u_['tx'].append(value & 0xFF); u_['thre'] = True
                        st['uart_dirty'] = True
                for q in pulses:
                    if q[3] is not None and addr == q[3]: st['pend'][q[0]] &= ~(1 << q[1]); st['recalc'] = True
                for k_, b_ in enumerate(IRCS):
                    if addr == b_ and not value & 1 and latch: irc_ack(k_)   # IRQF written 0: this request is taken (--irc-latch)
                    if b_ <= addr < b_ + 0x100: st['recalc'] = True
            else: jade_pre_read(addr)
        note(addr, size, value & ((1 << (8 * size)) - 1), w, pc)
        if jade and st.get('tracing'): print('      %s %08X %s' % ('WRITE' if w else 'read ', addr, '= %X' % (value & 0xFFFFFFFF) if w else '-> %X' % int.from_bytes(uc.mem_read(addr, size), 'little')))
        if (addr & ~0xFFF) in logp and len(plog) < 60000: plog.append('%s %08X%s @%08X' % ('W' if w else 'r', addr, '=%X' % (value & ((1 << (8 * size)) - 1)) if w else '', pc))
        if sdma and sdma['base'] <= addr < sdma['base'] + 0x1000:
            o_ = addr - sdma['base']
            if w and o_ == 0x0C and value & 1:               # HSTART, channel 0: MC0PTR -> channel control block -> base buffer descriptor
                try:
                    ccb_ = struct.unpack('<I', uc.mem_read(sdma['base'], 4))[0]; bd_ = struct.unpack('<I', uc.mem_read(ccb_ + 4, 4))[0]
                    w0_ = struct.unpack('<I', uc.mem_read(bd_, 4))[0]; uc.mem_write(bd_, struct.pack('<I', w0_ & ~0x10000)); sdma['n'] += 1
                    if sdma['n'] <= 8: events.append('SDMA: channel 0 command %08X (descriptor at %08X) taken as done' % (w0_, bd_))
                except Exception as x_: events.append('SDMA: descriptor not readable (%s)' % x_)
                sdma['intr'] |= 1
            elif w and o_ == 0x04: sdma['intr'] &= ~value
            elif not w and o_ == 0x04: uc.mem_write(addr & ~3, struct.pack('<I', sdma['intr']))
            if not w: return
        if not w and counters:
            for ca_, rt_ in counters.items():
                if ca_ <= addr < ca_ + 8: uc.mem_write(ca_, struct.pack('<Q', int(n[0] * rt_) & 0xFFFFFFFFFFFFFFFF)); return
        if not w and holds:
            for ha_, (hv_, hm_) in holds.items():
                if addr <= ha_ < addr + size or ha_ <= addr < ha_ + 4:
                    cur = int.from_bytes(uc.mem_read(ha_, 4), 'little'); uc.mem_write(ha_, ((cur & ~hm_) | (hv_ & hm_)).to_bytes(4, 'little')); return
        if not w and (addr & ~0xFFF) not in modelled:           # (a modelled device's registers are never flipped)
            streak[addr] += 1
            if streak[addr] % poll == 0:                     # a status wait: flip what it reads
                cur = int.from_bytes(uc.mem_read(addr, size), 'little'); new = cur ^ ((1 << (8 * size)) - 1)
                uc.mem_write(addr, new.to_bytes(size, 'little'))
                if addr not in forced: forced[addr] = pc; events.append('pc %08X polls %08X (value %X): inverted from here' % (pc, addr, cur))
    uc.hook_add(UC_HOOK_MEM_READ_UNMAPPED | UC_HOOK_MEM_WRITE_UNMAPPED | UC_HOOK_MEM_FETCH_UNMAPPED, on_unmapped)
    iohook[0] = on_access
    for lo_, sz_ in iolate: uc.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, on_access, begin=lo_, end=lo_ + sz_ - 1)

    # ---- Fujitsu MB86R0x ("Jade") pieces, with --jade ------------------------------------------------------------------------
    # Interrupt controllers (IRC0 FFFE8000, IRC1 FFFB0000, IRC2 FFFB1000): IRQF +00 (bit 0: a request stands), IRQM +04, ILM +08,
    # ICRMN +0C, TBR +1C, VCT +20, one level register per source from +30. A source is let through while its level is below ILM
    # (the kernel writes A to the ones it uses and B, = ILM, to the rest).
    # Timers at FFFE0000, two of the ARM dual-timer kind: Load +00, Value +04, Control +08 (80 on, 40 periodic, 20 interrupt,
    # 01 one shot), IntClr +0C, RIS +10, MIS +14; the second at +20. Time = blocks run x 5 x --tick timer counts.
    IRCS = (irc0, 0xFFFB0000, 0xFFFB1000); TMR = 0xFFFE0000         # --irc0 FFFFFE00: the MB86R01's first controller (BMW F3x cluster); the MINI's chip has it at FFFE8000
    if jade:
        modelled.update(b_ & ~0xFFF for b_ in IRCS); modelled.add(TMR)
        if dma: modelled.add(dma['base'])
        for u_ in ports(): modelled.add(u_['base'] & ~0xFFF)
        if gdc['base'] is not None: modelled.update((gdc['base'], gdc['base'] + 0x10000, gdc['base'] + 0x12000))
        for c_ in i2cs: modelled.add(c_['base'] & ~0xFFF)
        if mlb: modelled.add(mlb['base'] & ~0xFFF)
    st = {'pend': [0, 0, 0], 'irq': False, 'taken': 0, 'deadline': None, 't2base': 0, 'fired': 0, 'now': 0}
    def rd32(ad): return int.from_bytes(uc.mem_read(ad, 4), 'little')
    def wr32(ad, v): uc.mem_write(ad, (v & 0xFFFFFFFF).to_bytes(4, 'little'))
    acked = [0, 0, 0]                                        # sources whose request the software has taken (IRQF written 0)
    cur = [None, None, None]
    def irc_ack(k):
        if cur[k] is not None: acked[k] |= 1 << cur[k]; cur[k] = None
    def irc_update():
        any_ = False
        for k, b in ((1, IRCS[1]), (2, IRCS[2]), (0, IRCS[0])):  # the second and third controllers feed sources 6 and 5 of the first
            ilm = rd32(b + 8) & 0xF; best = None
            acked[k] &= st['pend'][k]                        # a source that went away may ask again
            for src in range(32):
                if (st['pend'][k] & ~acked[k]) >> src & 1:
                    lv = rd32(b + 0x30 + 4 * src) & 0xF
                    if lv < ilm and (best is None or lv < best[0]): best = (lv, src)
            if best:
                wr32(b, 1); wr32(b + 0x0C, best[0]); wr32(b + 0x20, ((rd32(b + 0x1C) & ~3) if irc0 != 0xFFFE8000 else 0x20) + 4 * best[1]); any_ = True; cur[k] = best[1]   # VCT: the kernel takes (VCT - 0x20) / 4 as the source
            else: wr32(b, 0); cur[k] = None
            if k:
                casc = 7 - k                                 # the second controller (FFFB0000) is source 6, the third (FFFB1000) source 5:
                if best: st['pend'][0] |= 1 << casc          # on source 6 the kernel goes on to read FFFB0020
                else: st['pend'][0] &= ~(1 << casc)
            else: any_ = best is not None
        st['irq'] = any_
    def jade_now(): return int(n[0] * 5 * tick)
    def uart_update(uart=None):                              # line status, interrupt identification and the request line
        if uart is None:
            for u_ in ports(): uart_update(u_)
            return
        b = uart['base']; has = len(uart['rx']) > 0
        wr32(b + 0x14, 0x60 | (1 if has else 0))
        want = has and uart['ier'] & 1; txw = uart.get('thre') and uart['ier'] & 2
        wr32(b + 0x08, 0xC4 if want else 0xC2 if txw else 0xC1)
        if want or txw: st['pend'][uart['k']] |= 1 << uart['src']
        else: st['pend'][uart['k']] &= ~(1 << uart['src'])
        st['recalc'] = True
    # --dma: Fujitsu DMAC, channel n at base + 10 + 10 n: A (bit 31 enable, low half count - 1), B (bit 25/24 fixed source/destination, bit 19
    # completion interrupt, bits 18:16 end status), source, destination. Only blocks to or from the listed serial ports are moved, whole:
    # a block to a port goes out on the link as a record (port index, length, the byte last written to the port's data register by the
    # program, then the block); a record that came in is put where the channel reading that port points. End: enable off, status 101.
    def dma_poll():
        b = dma['base']
        for t_ in dma['tmo']:
            if t_['at'] is not None and n[0] >= t_['at']: t_['at'] = None; st['pend'][t_['k']] |= 1 << t_['src']; st['recalc'] = True
        for c in range(8):
            r = b + 0x10 + 0x10 * c; ca, cb = rd32(r), rd32(r + 4)
            if not cb & 0x70000: st['pend'][0] &= ~(1 << (dma['src'] + c))
            if not ca & 0x80000000: continue
            sa, da, cnt = rd32(r + 8), rd32(r + 12), (ca & 0xFFFF) + 1
            if da in dma['ports']:
                blk = bytes([rd32(da) & 0xFF]) + bytes(uc.mem_read(sa, cnt))
                dma['out'] += bytes([dma['ports'].index(da), len(blk)]) + blk
                dma['sent'] = dma.get('sent', 0) + 1
                if dma['sent'] <= 12: dma['log'].append('block %d: channel %d sends %d bytes to %08X: %s' % (n[0], c, len(blk), da, blk.hex()))
            elif sa in dma['ports']:
                k = dma['ports'].index(sa); i_ = 0; got = None
                while i_ + 2 <= len(dma['in']) and i_ + 2 + dma['in'][i_ + 1] <= len(dma['in']):
                    ln = dma['in'][i_ + 1]
                    if dma['in'][i_] == k: got = bytes(dma['in'][i_ + 2:i_ + 2 + ln]); del dma['in'][i_:i_ + 2 + ln]; break
                    i_ += 2 + ln
                if got is None: continue
                uc.mem_write(da, got[:cnt])
                if k < len(dma['tmo']): dma['tmo'][k]['at'] = n[0] + 8000
                dma['taken'] = dma.get('taken', 0) + 1
                if dma['taken'] <= 40: dma['log'].append('block %d: channel %d takes %d bytes from %08X to %08X: %s' % (n[0], c, len(got), sa, da, got.hex()))
            else: continue
            wr32(r, ca & 0x7FFF0000); wr32(r + 4, (cb & ~0x70000) | 0x50000); dma['done'] += 1
            if cb & 0x80000: st['pend'][0] |= 1 << (dma['src'] + c)
            st['recalc'] = True
    marks = []
    def link_sync():                                         # time = kernel ticks of 10 ms, the blocks since the last one for the milliseconds between
        if 'play' in lsock:
            if st['fired'] != lsock.get('fired'): lsock['fired'] = st['fired']; lsock['n0'] = n[0]
            ms = st['fired'] * tick_ms + min(tick_ms - 1, (n[0] - lsock['n0']) // lsock['bpm'])
            while lsock['play'] and lsock['play'][0][0] <= ms:
                d_ = lsock['play'].pop(0)[1]
                if dma: dma['in'] += d_                      # (the DMA link takes its records from here)
                else: lsock['feed'][1] += d_
            return
        if 'c' not in lsock:
            import socket, time
            for _ in range(3000):
                try: lsock['c'] = socket.create_connection(('127.0.0.1', lsock['port'])); break
                except OSError: time.sleep(0.2)
            lsock['c'].setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1); lsock['f'] = lsock['c'].makefile('rb')
        if st['fired'] != lsock.get('fired'): lsock['fired'] = st['fired']; lsock['n0'] = n[0]
        ms = st['fired'] * tick_ms + min(tick_ms - 1, (n[0] - lsock['n0']) // lsock['bpm'])
        if ms == lsock['ms']: return
        lsock['ms'] = ms; tx = dma['out'] if dma else xu[0]['tx']; out = b''
        if len(tx) > lsock['sent']: out = b'D' + struct.pack('>H', len(tx) - lsock['sent']) + bytes(tx[lsock['sent']:]); lsock['sent'] = len(tx)
        try:
            lsock['c'].sendall(out + b'T' + struct.pack('>I', ms))
            while lsock['peer'] < ms:
                t = lsock['f'].read(1)
                if not t: raise OSError('closed')
                if t == b'T': lsock['peer'] = struct.unpack('>I', lsock['f'].read(4))[0]
                else:
                    d_ = lsock['f'].read(struct.unpack('>H', lsock['f'].read(2))[0])
                    if dma: dma['in'] += d_
                    else: lsock['feed'][1] += d_
                    if 'rec' in lsock: lsock['rec'].write('%d %s\n' % (ms, d_.hex())); lsock['rec'].flush()
        except OSError: lsock['peer'] = 1 << 40                  # the other runner has ended: go on alone
    # MediaLB channels (as the cluster's driver uses them): CECRn +40+16n (bit 31 on, bit 30 transmit), CSCRn +44 (bit 2 = buffer done, cleared
    # by writing it back; writing bit 16 hands over the next buffer), CNBCRn +4C (the next buffer: start in the high half, an offset in
    # the 64 K block whose high half is in +24 / +28), CICR +30 (a bit a channel with something done). One port message a buffer: a
    # transmit buffer is read (length = its first two bytes + 2) and given to the INIC model, whose answers go into armed receive buffers.
    def mlb_apply():
        b_ = mlb['base']
        for off, v in mlb['w']:
            if 0x40 <= off < 0x80:
                n_, r_ = (off - 0x40) >> 4, off & 0xF
                if r_ == 0: mlb['cecr'][n_] = v
                elif r_ == 0xC: mlb['cnb'][n_] = v
                elif r_ == 4:
                    mlb['csr'][n_] &= ~(v & 0xFFFF)
                    if v & 0x10000:
                        a_ = ((rd32(b_ + 0x28) >> 16) << 16) | (mlb['cnb'][n_] >> 16)
                        if mlb['cecr'][n_] & 0x40000000:
                            ln_ = struct.unpack('>H', bytes(uc.mem_read(a_, 2)))[0] + 2; d_ = bytes(uc.mem_read(a_, min(ln_, 0x400)))
                            mlb['tx'].append((n[0], n_, d_)); mlb['done'].append(n_)
                            if mlb['inic']:
                                for ch_, m_ in mlb['inic']['sent'](n_, d_, n[0]) or []: mlb['rxq'][ch_].append(bytes(m_))
                        else: mlb['ready'][n_] = a_
        mlb['w'] = []
        ci_ = 0
        for n_ in range(4):
            wr32(b_ + 0x44 + 16 * n_, mlb['csr'][n_])
            if mlb['csr'][n_] & 4: ci_ |= 1 << n_
        wr32(b_ + 0x30, ci_)
        if mlb.get('isr'): mlb['want'] = bool(ci_)                # no interrupt request: the routine is called when the processor is in the application
        else:
            if ci_: st['pend'][mlb['k']] |= 1 << mlb['src']
            else: st['pend'][mlb['k']] &= ~(1 << mlb['src'])
            st['recalc'] = True
    def mlb_poll():
        if mlb['inic'] and 'tick' in mlb['inic']:
            for ch_, m_ in mlb['inic']['tick'](n[0]) or []: mlb['rxq'][ch_].append(bytes(m_))
        ch = False
        for n_ in mlb['done']: mlb['csr'][n_] |= 4; ch = True
        mlb['done'] = []
        for n_ in (0, 2):
            if mlb['rxq'][n_] and mlb['ready'][n_] is not None and not mlb['csr'][n_] & 4:
                m_ = mlb['rxq'][n_].pop(0); uc.mem_write(mlb['ready'][n_], m_); mlb['ready'][n_] = None; mlb['csr'][n_] |= 4; ch = True
                mlb['tx'].append((n[0], n_, m_))
        if ch or mlb['w']: mlb_apply()
    def jade_pre_read(addr):
        if mlb and mlb['base'] <= addr < mlb['base'] + 0x400:
            mlb_apply()
            if addr == mlb['base']: wr32(addr, rd32(addr) & ~mlb['clr'] | mlb['set'])      # DCCR: self-clearing bits gone, status bits (lock) set
            if len(mlb['log']) < 4000: mlb['log'].append('r%03X' % (addr - mlb['base']))
            if 'svc' in st and len(mlb.setdefault('who', {})) < 40: mlb['who'][st['svc'][:2]] = mlb['who'].get(st['svc'][:2], 0) + 1
        if uart['base'] is not None and addr == uart['base'] and not uart['lcr'] & 0x80:      # the receive register
            if uart['rx']:
                wr32(addr, uart['rx'].pop(0)); uart['got'] += 1
                if fast: uart_update(uart)                       # the status registers at once: the routine reads them again in the same slice
                else: st['uart_dirty'] = True
            else: wr32(addr, 0)
        for u_ in ports():
            if addr == u_['base'] + 8:                           # the identification register
                if u_['rx'] and u_['ier'] & 1: wr32(addr, 0xC4)
                elif u_.get('thre') and u_['ier'] & 2:           # "transmit register empty" is withdrawn by reading it
                    wr32(addr, 0xC2); u_['thre'] = False
                    if fast: uart_update(u_); wr32(addr, 0xC2)   # the request goes at once (a second entry would read "nothing pending"); this read still sees it
                    else: st['uart_dirty'] = True
                else: wr32(addr, 0xC1)
            elif u_ is not uart and addr == u_['base'] and not u_['lcr'] & 0x80: wr32(addr, 0)
        for q in pulses:                                         # a source without a status register: withdrawn once the kernel has
            if q[3] is None and addr == IRCS[q[0]] + 0x20 and cur[q[0]] == q[1] and len(q) > 6:      # read its vector twice
                q[6] += 1
                if q[6] >= 2: st['pend'][q[0]] &= ~(1 << q[1]); st['recalc'] = True
        if addr == TMR + 0x24: wr32(addr, (0xFFFFFFFF - jade_now()) & 0xFFFFFFFF)
        elif addr == TMR + 0x04:
            left = st['deadline'] - jade_now() if st['deadline'] is not None else 0
            wr32(addr, max(left, 0))
    def jade_write(addr, value):
        if addr == TMR + 0x00 or addr == TMR + 0x08:                 # Load or Control: (re)start the count
            ctl = value if addr == TMR + 0x08 else rd32(TMR + 0x08); load = value if addr == TMR else rd32(TMR)
            st['deadline'] = jade_now() + load if ctl & 0x80 and load else None     # a zero load does not count (the kernel enables the timer before it loads it)
        elif addr == TMR + 0x0C:                                     # IntClr
            st['clear'] = True
    def jade_tick():
        if st.get('clear'):
            st['clear'] = False; wr32(TMR + 0x10, 0); wr32(TMR + 0x14, 0); st['pend'][0] &= ~(1 << tirq); irc_update()
        if st['deadline'] is not None and jade_now() >= st['deadline']:
            ctl = rd32(TMR + 0x08)
            st['deadline'] = jade_now() + max(rd32(TMR), 1) if ctl & 0x40 and not ctl & 1 else None
            wr32(TMR + 0x10, 1)
            if ctl & 0x20: wr32(TMR + 0x14, 1); st['pend'][0] |= 1 << tirq; st['fired'] += 1; irc_update()

    if jade:
        for b_ in IRCS + (TMR,) + tuple(u_['base'] for u_ in ports()): do_map(b_, 0x1000, 'io')
        if dma:
            for b_ in [dma['base']] + dma['ports']:
                if not any(lo_ <= b_ < hi_ for lo_, hi_, _k in mapped): do_map(b_, 0x1000, 'io')
    hot = collections.Counter(); n = [0]; last = [entry]
    def on_block(uc, addr, size, _):
        n[0] += step[0]; last[0] = addr
        if cpu == 'a9':
            if addr < 0x100000 and ring and ring[-1] >= 0x40000000 and 'stray' not in st:      # the first jump into low memory: where from
                st['stray'] = 'block %d: jump to %X; blocks before: %s; r0-r3 %s lr %X' % (n[0], addr, ' '.join('%X' % x for x in ring[-24:]), ' '.join('%X' % uc.reg_read(r_) for r_ in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3)), uc.reg_read(UC_ARM_REG_LR))
            ring.append(addr); ring[:-48] = []
        if vect is not None:
            ring.append(addr); ring[:-48] = []
            if st.get('hooked'):                             # Unicorn 2.1: a hooked register access inside a Thumb IT block leaves that block's condition
                st['hooked'] = False                         # state standing, and the next block skips instructions by it (seen: a pop {.., pc} not carried
                if uc.reg_read(UC_ARM_REG_CPSR) & 0x0600FC00: st['itclr'] = True; uc.emu_stop(); return      # out). Cleared between two runs of the emulator; inside a hook the write does not hold.
        if trng and trng[2] <= n[0] < trng[3] and trng[0] <= addr < trng[1] and len(tlog) < 200000: tlog.append(addr)
        if uart.get('trace') and uart['got']:
            uart['trace'] -= 1
            if addr not in uart.setdefault('seen', {}): uart['seen'][addr] = len(uart['seen'])
        if n[0] & 0xFF == 0: hot[addr & ~0xFFF] += 1
        if jade:
            if st.get('recalc'): st['recalc'] = False; irc_update()
            if fast or n[0] & 0x3F == 0 or st.get('clear'): jade_tick()
            if gdc['base'] is not None and n[0] >= gdc.get('next', 0):     # a frame: the vertical sync flag while the display is on
                gdc['next'] = n[0] + gdc.get('frame', 400000)
                for o_, bit_ in ((0x10100, 4), (0x12100, 0x40)):  # the two display controllers: mode register bit 31 = on
                    try: on_ = rd32(gdc['base'] + o_) & 0x80000000
                    except Exception: on_ = 0
                    if on_: gdc['ist'] |= bit_; gdc['frames'] = gdc.get('frames', 0) + 1; gdc['todo'].append((0, 0))
            if gdc['todo']:
                g_ = gdc['base']
                for o_, v_ in gdc['todo']:
                    if o_ == 0x20: gdc['ist'] &= v_              # the status register: writing 0 clears a bit
                    elif o_ == 0x48 and v_ & 1:                  # list request: source address, word count
                        lsa_, lco_ = rd32(g_ + 0x40), rd32(g_ + 0x44); words_ = None
                        for b2_ in (0x40000000, 0, -0x10000000):          # the controller's address: offset into the SDRAM (MINI), plain, or 50000000-based (BMW F3x: SDRAM seen 10000000 higher)
                            try: words_ = struct.unpack('<%dI' % lco_, bytes(uc.mem_read(b2_ + lsa_, 4 * lco_))); break
                            except Exception: pass
                        gdc['lists'].append((n[0], lsa_, lco_, words_ if len(gdc['lists']) < 40 else None)); gdc['ist'] |= gdc['bit']; wr32(g_ + 0x48, 0)
                        if gdc.get('log') and words_ is not None: gdc['log'].write(struct.pack('<3I', n[0] & 0xFFFFFFFF, lsa_, lco_) + struct.pack('<%dI' % lco_, *words_)); gdc['log'].flush()
                gdc['todo'] = []
                wr32(g_ + 0x20, gdc['ist'])
                if gdc['ist'] & rd32(g_ + 0x24): st['pend'][gdc['k']] |= 1 << gdc['src']
                else: st['pend'][gdc['k']] &= ~(1 << gdc['src'])
                st['recalc'] = True
            for c_ in i2cs:
                if c_['todo'] is not None:
                    v_ = c_['todo']; c_['todo'] = None; b_ = c_['base']
                    if v_ & 0x10 and not v_ & 1:                 # master, the interrupt flag cleared: the byte in the data register is sent
                        c_['bytes'].append(rd32(b_ + 0x10) & 0xFF); c_['busy'] = True
                        v_ |= 1; wr32(b_ + 4, v_); wr32(b_, 0x88)  # done: INT; the bus busy, transmitting, the byte acknowledged
                    elif not v_ & 0x10:                          # MSS off: stop
                        if c_.get('busy'): c_['bytes'].append(-1)
                        c_['busy'] = False; wr32(b_, 0)
                    if v_ & 1 and v_ & 2: st['pend'][c_['k']] |= 1 << c_['src']     # the request line: INT and INTE
                    else: st['pend'][c_['k']] &= ~(1 << c_['src'])
                    st['recalc'] = True
            if lsock: link_sync()
            if dma: dma_poll()
            if mlb: mlb_poll()
            if uart['base'] is not None:
                for f_ in uart['feeds']:
                    if f_[1] and n[0] >= f_[0] and not uart['rx']: uart['rx'].append(f_[1].pop(0)); st['uart_dirty'] = True
            if st.pop('uart_dirty', False): uart_update()
            for q in pulses:                                    # a device that asks periodically: its status register gets the value,
                if n[0] >= pulse_from and n[0] % q[2] == 0:     # its source stands until the software writes that register
                    if q[3] is not None: wr32(q[3], rd32(q[3]) | q[4])
                    st['pend'][q[0]] |= 1 << q[1]; q[5] += 1; st['recalc'] = True
                    q.append(0) if len(q) < 7 else q.__setitem__(6, 0)
                    marks.append(('%d:%d' % (q[0], q[1]), {p_: tuple(v_) for p_, v_ in pages.items()}))
            if st['irq'] and not uc.reg_read(UC_ARM_REG_CPSR) & 0x80:
                st['enter'] = True
                if not fast: uc.emu_stop()
    if trng or uart.get('trace') or trace or trace_irq: fast = 0   # these need every block
    if not fast: uc.hook_add(UC_HOOK_BLOCK, on_block)
    vectors = 0
    intr = []
    excs = collections.Counter(); aborts = []; svcs = []
    def on_intr(uc, no, _):
        # with --jade the exception is taken as the processor would (below); otherwise only noted
        excs[no] += 1
        if len(intr) < 50: intr.append((no, uc.reg_read(UC_ARM_REG_PC)))
        if no == 2:                                              # system calls: the last ones, with the call's arguments
            pc_ = uc.reg_read(UC_ARM_REG_PC)
            try: op_ = int.from_bytes(uc.mem_read(pc_ - 4, 4), 'little') & 0xFFFFFF
            except Exception: op_ = -1
            svcs.append('%d: svc %X @%08X lr %08X r0-r3 %s' % (n[0], op_, pc_, uc.reg_read(UC_ARM_REG_LR), ' '.join('%X' % uc.reg_read(r_) for r_ in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3)) + (' r4 %X' % uc.reg_read(UC_ARM_REG_R4) if vect is not None else '')))
            del svcs[:-40]
        if (jade or vect is not None or cpu == 'a9') and no in (1, 2, 3, 4): st['exc'] = no; uc.emu_stop()
        elif len(intr) >= 50: uc.emu_stop()
    uc.hook_add(UC_HOOK_INTR, on_intr)
    if trace:
        from capstone import Cs, CS_ARCH_ARM, CS_MODE_ARM, CS_MODE_THUMB
        ma, mt = Cs(CS_ARCH_ARM, CS_MODE_ARM), Cs(CS_ARCH_ARM, CS_MODE_THUMB); shown = [0]
        def on_code(uc, addr, size, _):
            if shown[0] > 3000: return
            shown[0] += 1; th = uc.reg_read(UC_ARM_REG_CPSR) & 0x20
            for ins in (mt if th else ma).disasm(bytes(uc.mem_read(addr, size)), addr): print('  %08x  %-7s %s' % (ins.address, ins.mnemonic, ins.op_str))
        uc.hook_add(UC_HOOK_CODE, on_code)

    # --inject <block>:<hex dispatcher>:<inst>:<fkt>:<op>:<hex payload>: a MOST message handed to an FBlock dispatcher of the application as
    # if it had arrived (no MOST interface is modelled). When the processor is in user mode in the application's code after that block, its
    # registers are kept, a message structure (+0 source u16, +2 FBlock 82, +3 instance, +4 function u16, +8 operation, +18 length, +28
    # data pointer) and a "b ." are put below its stack, and the dispatcher is called with the return address on that loop; the registers
    # are put back when the loop is reached. One at a time, in order.
    inj = {'saved': None, 'log': []}
    REGS = [UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_R6, UC_ARM_REG_R7, UC_ARM_REG_R8, UC_ARM_REG_R9,
            UC_ARM_REG_R10, UC_ARM_REG_R11, UC_ARM_REG_R12, UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_CPSR]
    def va2pa(va):
        def cp(crn, crm, op2): return uc.reg_read(UC_ARM_REG_CP_REG, (15, 0, 0, crn, crm, 0, op2))
        if va < 0x2000000: va += cp(13, 0, 0) & 0xFE000000   # the fast context switch extension's process identifier
        l1 = struct.unpack('<I', uc.mem_read((cp(2, 0, 0) & ~0x3FFF) + (va >> 20) * 4, 4))[0]
        if l1 & 3 == 2: return (l1 & 0xFFF00000) | (va & 0xFFFFF)
        if l1 & 3 == 1:
            l2 = struct.unpack('<I', uc.mem_read((l1 & ~0x3FF) + ((va >> 12) & 0xFF) * 4, 4))[0]
            if l2 & 3 == 2: return (l2 & ~0xFFF) | (va & 0xFFF)
            if l2 & 3 == 1: return (l2 & ~0xFFFF) | (va & 0xFFFF)
        if l1 & 3 == 3:
            l2 = struct.unpack('<I', uc.mem_read((l1 & ~0xFFF) + ((va >> 10) & 0x3FF) * 4, 4))[0]
            if l2 & 3 == 3: return (l2 & ~0x3FF) | (va & 0x3FF)
        raise ValueError('no mapping for %08X' % va)
    def vwrite(va, data):
        for k in range(len(data)): uc.mem_write(va2pa(va + k), bytes(data[k:k + 1]))
    def inject_poll(pc):
        cpsr = uc.reg_read(UC_ARM_REG_CPSR)
        if cpsr & 0x3F != 0x10: return pc                        # user mode, ARM state only
        if inj['saved'] is not None:
            if pc != inj['stub']: return pc
            for r_, v_ in zip(REGS, inj['saved'][1:]): uc.reg_write(r_, v_)
            if not inj['what'].startswith('MediaLB'): inj['log'].append('block %d: back from %s' % (n[0], inj['what']))
            pc = inj['saved'][0]; inj['saved'] = None
            for va_, ln_ in peeks:
                try: inj['log'].append('  %08X: %s' % (va_, b''.join(bytes(uc.mem_read(va2pa(va_ + k), 1)) for k in range(ln_)).hex()))
                except Exception as e: inj['log'].append('  %08X: %s' % (va_, e))
            return pc
        if mlb and mlb.get('isr') and mlb.get('want') and 0x100000 <= pc < 0x600000:      # the application's MediaLB interrupt routine, called directly
            sp = uc.reg_read(UC_ARM_REG_SP)
            try: base = (sp - 0x1000) & ~7; stub = base + 0x60; vwrite(base, bytes(0x80)); vwrite(stub, struct.pack('<I', 0xEAFFFFFE))
            except Exception: return pc
            mlb['want'] = False; inj['saved'] = [pc] + [uc.reg_read(r_) for r_ in REGS]; inj['stub'] = stub; inj['what'] = 'MediaLB interrupt routine'
            uc.reg_write(UC_ARM_REG_LR, stub); uc.reg_write(UC_ARM_REG_SP, base - 0x40)
            return mlb['isr']
        if not injects or n[0] < injects[0]['at'] or not 0x100000 <= pc < 0x600000: return pc
        j = injects[0]; sp = uc.reg_read(UC_ARM_REG_SP)
        try:
            base = (sp - 0x1000) & ~7; msg = base; dat = base + 0x80; stub = base + 0x60
            vwrite(base, bytes(0x80 + len(j['data']) + 8))
            m = bytearray(0x60); struct.pack_into('<HBBH', m, 0, 0x0101, 0x82, j['inst'], j['fkt']); struct.pack_into('<I', m, 8, j['op'])
            struct.pack_into('<I', m, 0x18, len(j['data'])); struct.pack_into('<I', m, 0x28, dat)
            vwrite(msg, bytes(m)); vwrite(stub, struct.pack('<I', 0xEAFFFFFE)); vwrite(dat, j['data'])
        except Exception as e:
            inj['log'].append('block %d: not here (%s)' % (n[0], e)); return pc
        if watch_va and 'w' not in inj:
            try:
                pa = va2pa(watch_va[0]); inj['w'] = {}
                def on_w(uc_, access, addr, size, value, _):
                    k_ = (uc_.reg_read(UC_ARM_REG_PC), addr - pa, 'w=%X' % (value & 0xFFFFFFFF) if access == UC_MEM_WRITE else 'r')
                    if len(inj['w']) < 400: inj['w'][k_] = inj['w'].get(k_, 0) + 1
                uc.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, on_w, begin=pa, end=pa + watch_va[1] - 1)
            except Exception as e: inj['log'].append('watch: %s' % e)
        injects.pop(0); inj['saved'] = [pc] + [uc.reg_read(r_) for r_ in REGS]; inj['stub'] = stub
        inj['what'] = '%02X.%03X.%X %s' % (j['inst'], j['fkt'], j['op'], j['data'].hex())
        uc.reg_write(UC_ARM_REG_R0, msg); uc.reg_write(UC_ARM_REG_LR, stub); uc.reg_write(UC_ARM_REG_SP, base - 0x40)
        inj['log'].append('block %d: %s called at %08X from pc %08X sp %08X' % (n[0], inj['what'], j['fn'], pc, sp))
        return j['fn']

    calls = []
    def on_call(uc_, addr, size, _):
        if len(calls) > 3000 or (cpu not in ('r5', 'a9') and uc_.reg_read(UC_ARM_REG_CPSR) & 0x1F != 0x10): return      # (application code only; an MCU image has no such split)
        sp_ = uc_.reg_read(UC_ARM_REG_SP); r_ = [uc_.reg_read(x) for x in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3)]
        try:
            w_ = struct.unpack('<II', bytes(uc_.mem_read(va2pa(sp_), 4)) + bytes(uc_.mem_read(va2pa(sp_ + 4), 4)))
            dat_ = b''.join(bytes(uc_.mem_read(va2pa(w_[1] + k), 1)) for k in range(min(w_[0], 24))) if 0 < w_[0] < 0x1000 else b''
        except Exception: w_ = (0, 0); dat_ = b''
        if addr in log_dump:
            try: dat_ = dat_ + b' ' * 0 + bytes(uc_.mem_read(va2pa(r_[0]), log_dump[addr]))
            except Exception: pass
        if cpu == 'a9':                                          # ARMv7 short descriptors: the stack and the bytes at r0 through the page table
            def rdv_(va_, n_):
                out_ = b''
                for k_ in range(n_):
                    v_ = va_ + k_; tt_ = uc_.reg_read(UC_ARM_REG_CP_REG, (15, 0, 0, 2, 0, 0, 0)) & ~0x3FFF
                    if uc_.reg_read(UC_ARM_REG_CP_REG, (15, 0, 0, 1, 0, 0, 0)) & 1:
                        l1_ = struct.unpack('<I', uc_.mem_read(tt_ + (v_ >> 20) * 4, 4))[0]
                        if l1_ & 3 == 2: v_ = ((l1_ & 0xFF000000) | (v_ & 0xFFFFFF)) if l1_ & 0x40000 else ((l1_ & 0xFFF00000) | (v_ & 0xFFFFF))
                        elif l1_ & 3 == 1:
                            l2_ = struct.unpack('<I', uc_.mem_read((l1_ & ~0x3FF) + ((v_ >> 12) & 0xFF) * 4, 4))[0]; v_ = (l2_ & ~0xFFF) | (v_ & 0xFFF)
                    out_ += bytes(uc_.mem_read(v_, 1))
                return out_
            try: stk_ = ' sp %X: %s' % (sp_, ' '.join('%X' % x for x in struct.unpack('<8I', rdv_(sp_, 32))))
            except Exception: stk_ = ''
            try: dmp_ = ' [r0]: ' + rdv_(r_[0], log_dump[addr]).hex() if addr in log_dump else ''
            except Exception: dmp_ = ''
            calls.append('block %d %08X(%s) lr %X%s%s' % (n[0], addr, ', '.join('%X' % x for x in r_), uc_.reg_read(UC_ARM_REG_LR), stk_, dmp_)); return
        if cpu in ('r5', 'a9'):                                  # (the stack as it is, by the address the processor uses)
            try: dat_ = b''; w_ = (0, 0); stk_ = ' sp %X: %s' % (sp_, ' '.join('%X' % x for x in struct.unpack('<8I', bytes(uc_.mem_read(sp_, 32)))))
            except Exception: stk_ = ''
            calls.append('block %d %08X(%s) lr %X%s r4-r7 %s' % (n[0], addr, ', '.join('%X' % x for x in r_), uc_.reg_read(UC_ARM_REG_LR), stk_, ' '.join('%X' % uc_.reg_read(x) for x in (UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_R6, UC_ARM_REG_R7, UC_ARM_REG_R8, UC_ARM_REG_R9, UC_ARM_REG_R10, UC_ARM_REG_R11)))); return
        calls.append('block %d %08X(%s; %X, %X) lr %X %s' % (n[0], addr, ', '.join('%X' % x for x in r_), w_[0], w_[1], uc_.reg_read(UC_ARM_REG_LR), dat_.hex()))
    def on_msg(uc_, addr, size, _):
        r_ = [uc_.reg_read(x) for x in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_LR)]
        try: d_ = bytes(uc_.mem_read(r_[2], min(r_[1], 96))).hex()
        except Exception: d_ = '?'
        print('msg %04x len %d data %s lr=%X insn %d' % (r_[0] & 0xFFFF, r_[1], d_, r_[3], st['n'] if 'n' in st else 0), flush=True)
    for c_ in log_msgs: uc.hook_add(UC_HOOK_CODE, on_msg, begin=c_, end=c_)
    for c_ in log_calls: uc.hook_add(UC_HOOK_CODE, on_call, begin=c_, end=c_)

    for r_, v_ in regs0.items(): uc.reg_write(UC_ARM_REG_R0 + r_, v_)
    def v2p7(va):                                            # ARMv7 short descriptors: a virtual address as the page table has it (as it is with the MMU off)
        try:
            if not uc.reg_read(UC_ARM_REG_CP_REG, (15, 0, 0, 1, 0, 0, 0)) & 1: return va
            l1_ = struct.unpack('<I', uc.mem_read((uc.reg_read(UC_ARM_REG_CP_REG, (15, 0, 0, 2, 0, 0, 0)) & ~0x3FFF) + (va >> 20) * 4, 4))[0]
            if l1_ & 3 == 2: return ((l1_ & 0xFF000000) | (va & 0xFFFFFF)) if l1_ & 0x40000 else ((l1_ & 0xFFF00000) | (va & 0xFFFFF))
            if l1_ & 3 == 1: return (struct.unpack('<I', uc.mem_read((l1_ & ~0x3FF) + ((va >> 12) & 0xFF) * 4, 4))[0] & ~0xFFF) | (va & 0xFFF)
        except Exception: pass
        return va
    why = 'step limit'; pc = entry; budget = steps
    skipped = {}
    while True:
        before = n[0]
        cnt = (64 if st['irq'] else fast) if fast else 0          # a request standing: short slices until the processor can take it
        try: uc.emu_start(pc | (1 if uc.reg_read(UC_ARM_REG_CPSR) & 0x20 else 0), stop_at if stop_at is not None else 0xFFFFFFFE, count=min(budget, cnt) if fast else budget)
        except UcError as e:
            pc = uc.reg_read(UC_ARM_REG_PC)                      # a system-control (p15) access this processor model lacks, e.g. the ARM926 TCM region registers: skipped, a read gives 0
            try: w_ = int.from_bytes(uc.mem_read(v2p7(pc) if cpu == 'a9' else pc, 4), 'little')
            except UcError: w_ = 0
            if e.errno == UC_ERR_INSN_INVALID and not uc.reg_read(UC_ARM_REG_CPSR) & 0x20 and w_ & 0x0F000F10 == 0x0E000F10:
                if w_ & 0x00100000: uc.reg_write(UC_ARM_REG_R0 + (w_ >> 12 & 15), 0)
                skipped[w_ & 0x0FFF0FFF] = skipped.get(w_ & 0x0FFF0FFF, 0) + 1; pc += 4; budget -= 1; continue
            why = str(e); break
        pc = uc.reg_read(UC_ARM_REG_PC)
        if st.pop('itclr', False):
            uc.reg_write(UC_ARM_REG_CPSR, uc.reg_read(UC_ARM_REG_CPSR) & ~0x0600FC00); st['itfix'] = st.get('itfix', 0) + 1; budget -= max((n[0] - before) * 5, 1)
            if budget > 0: continue
        budget -= max((n[0] - before) * 5, 1)
        if fast:                                                 # time by instructions run: a full slice, or a short one a register write ended
            early = bool(st.get('exc'))                          # an exception ended the slice early
            budget -= (cnt // 2 if early else cnt) - 1           # (how far an early slice got is not known: half, as an estimate)
            step[0] = max(cnt // 10 if early else cnt // 5, 1)
            on_block(uc, pc, 0, None)
            if (injects or inj['saved'] is not None or (mlb and mlb.get('want'))) and not st.get('exc'): pc = inject_poll(pc)
            if early: st.pop('enter', None)                      # the exception first; the request stands and is taken at a later slice end
            if budget <= 0: break
            if not st.get('exc') and not st.get('enter'): continue
        if st.get('exc') and budget > 0:                        # undefined instruction, system call, prefetch abort, data abort
            no = st.pop('exc'); cpsr = uc.reg_read(UC_ARM_REG_CPSR); thumb = cpsr & 0x20
            if no == 2 and mlb is not None:                      # who asked: the return addresses up the caller's frames (fp -> saved pc, lr, sp, fp)
                fr_ = [uc.reg_read(UC_ARM_REG_LR)]; fp_ = uc.reg_read(UC_ARM_REG_R11)
                try:
                    for _ in range(7):
                        fr_.append(struct.unpack('<I', b''.join(bytes(uc.mem_read(va2pa(fp_ - 4 + k), 1)) for k in range(4)))[0])
                        fp_ = struct.unpack('<I', b''.join(bytes(uc.mem_read(va2pa(fp_ - 12 + k), 1)) for k in range(4)))[0]
                except Exception: pass
                st['svc'] = (pc, tuple(fr_))
            if no in (3, 4) and len(aborts) < 8:
                def cp(crn, crm, op2):
                    try: return uc.reg_read(UC_ARM_REG_CP_REG, (15, 0, 0, crn, crm, 0, op2))
                    except Exception: return 0
                aborts.append('%s abort at pc %08X (mode %02X): address %08X, status %X; r0-r3 %s lr %08X' % ('data' if no == 4 else 'prefetch', pc, cpsr & 0x1F,
                              cp(6, 0, 0 if no == 4 else 2), cp(5, 0, 0 if no == 4 else 1), ' '.join('%08X' % uc.reg_read(r) for r in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3)), uc.reg_read(UC_ARM_REG_LR)) + ('; blocks before: ' + ' '.join('%X' % x for x in ring) if ring else ''))
                if cpu == 'a9':                                  # the first-level entries (ARMv7 short descriptors) of the fault address and of r0-r3
                    try:
                        tt_ = uc.reg_read(UC_ARM_REG_CP_REG, (15, 0, 0, 2, 0, 0, 0)) & ~0x3FFF; e_ = []
                        for v_ in [cp(6, 0, 0 if no == 4 else 2)] + [uc.reg_read(r) for r in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3)]:
                            l1_ = struct.unpack('<I', uc.mem_read(tt_ + (v_ >> 20) * 4, 4))[0]; x_ = '%08X: L1 %08X' % (v_, l1_)
                            if l1_ & 3 == 1: x_ += ' L2 %08X' % struct.unpack('<I', uc.mem_read((l1_ & ~0x3FF) + ((v_ >> 12) & 0xFF) * 4, 4))[0]
                            e_.append(x_)
                        aborts[-1] += '; table %08X: %s' % (tt_, ', '.join(e_))
                        t_ = struct.unpack('<4096I', bytes(uc.mem_read(tt_, 0x4000))); runs_ = []; i_ = 0
                        while i_ < 4096:                         # what the table maps: runs of sections (virtual megabyte, first entry, count)
                            if t_[i_] == 0: i_ += 1; continue
                            j_ = i_
                            while j_ + 1 < 4096 and t_[j_ + 1] != 0 and (t_[j_ + 1] & 0xFFFFF) == (t_[i_] & 0xFFFFF) and (t_[j_ + 1] >> 20) - (t_[i_] >> 20) in (j_ + 1 - i_, 0): j_ += 1
                            runs_.append('%03X+%d=%08X' % (i_, j_ - i_ + 1, t_[i_])); i_ = j_ + 1
                        aborts[-1] += '; mapped: ' + ' '.join(runs_[:60])
                    except Exception as x_: aborts[-1] += '; (table not readable: %s)' % x_
                if stop_abort: why = 'abort'; break
            mode, vec, lr = {1: (0x1B, 0x04, pc + (2 if thumb else 4)), 2: (0x13, 0x08, pc), 3: (0x17, 0x0C, pc + 4), 4: (0x17, 0x10, pc + 8)}[no]
            try: sctlr = uc.reg_read(UC_ARM_REG_CP_REG, (15, 0, 0, 1, 0, 0, 0))
            except Exception: sctlr = 0
            vectors = 0xFFFF0000 if sctlr & 0x2000 else 0
            if cpu == 'a9' and not sctlr & 0x2000:               # ARMv7: the vector base register
                try: vectors = uc.reg_read(UC_ARM_REG_CP_REG, (15, 0, 0, 12, 0, 0, 0))
                except Exception: pass
            uc.reg_write(UC_ARM_REG_CPSR, (cpsr & ~0x3F) | 0x80 | mode)
            uc.reg_write(UC_ARM_REG_SPSR, cpsr); uc.reg_write(UC_ARM_REG_LR, lr & 0xFFFFFFFF)
            pc = vectors + vec
            if vect is not None: pc = int.from_bytes(uc.mem_read(vect + vec + 8, 4), 'little')
            continue
        if st.pop('enter', False) and budget > 0:               # take the IRQ exception: the return address, the saved status, IRQ mode
            cpsr = uc.reg_read(UC_ARM_REG_CPSR)
            uc.reg_write(UC_ARM_REG_CPSR, (cpsr & ~0x3F) | 0x92)
            uc.reg_write(UC_ARM_REG_SPSR, cpsr); uc.reg_write(UC_ARM_REG_LR, (pc + 4) & 0xFFFFFFFF)
            try: sctlr = uc.reg_read(UC_ARM_REG_CP_REG, (15, 0, 0, 1, 0, 0, 0))
            except Exception: sctlr = 0
            vectors = 0xFFFF0000 if sctlr & 0x2000 else 0          # the V bit: exception vectors at the top of memory
            st['sctlr'] = sctlr
            pc = vectors + 0x18; st['taken'] += 1
            if st['taken'] > max_irq: why = 'more than %d interrupts taken' % max_irq; break
            if trace_irq and not st.get('traced') and n[0] >= trace_after:   # the first interrupt (after --trace-irq-after blocks): what the kernel does with it
                st['traced'] = True; st['tracing'] = trace_irq
                from capstone import Cs, CS_ARCH_ARM, CS_MODE_ARM
                md_ = Cs(CS_ARCH_ARM, CS_MODE_ARM); left = [trace_irq]
                def on_code_irq(uc, addr, size, _):
                    if left[0] <= 0: st['tracing'] = 0; return
                    left[0] -= 1
                    try: code = bytes(uc.mem_read(addr, size))       # physical memory: a virtual-only address (the vectors) has no bytes here
                    except UcError: print('  %08x  (not readable as a physical address)' % addr); return
                    for ins in md_.disasm(code, addr): print('  %08x  %-7s %s' % (ins.address, ins.mnemonic, ins.op_str))
                uc.hook_add(UC_HOOK_CODE, on_code_irq)
            continue
        break
    pc = uc.reg_read(UC_ARM_REG_PC)
    if uart['base'] is not None: print('serial port %08X: %d bytes taken by the software, %d sent by it: %s' % (uart['base'], uart['got'], len(uart['tx']), bytes(uart['tx'][:96]).hex(' ')))
    if mlb:
        out_ = []
        for x_ in mlb['log']:
            if out_ and out_[-1][0] == x_: out_[-1][1] += 1
            else: out_.append([x_, 1])
        print('MediaLB: ' + ' '.join(x_ if c_ == 1 else '%s x%d' % (x_, c_) for x_, c_ in out_[:600]))
    if mlb:
        for bl_, n_, d_ in mlb['tx'][:400]: print('MediaLB %s channel %d at block %d: %s' % ('sent on' if mlb['cecr'][n_] & 0x40000000 else 'received on', n_, bl_, d_[:64].hex(' ')))
    if mlb and mlb.get('who'): print('MediaLB reads after system calls (pc, lr x count): ' + '  '.join('%s x%d' % ('<'.join('%X' % x for x in k_[1]), v_) for k_, v_ in mlb['who'].items()))
    for l_ in [x for x in inj['log'] if 'not here' not in x][:200]: print('inject ' + l_)
    for l_ in calls: print('call ' + l_)
    if inj.get('w') is not None: print('watched reads (pc:offset x count): ' + ' '.join('%08X:%X:%s x%d' % (k_[0], k_[1], k_[2], v_) for k_, v_ in sorted(inj['w'].items())))
    for u_ in xu:
        print('serial port %08X: %d bytes sent by the software: %s' % (u_['base'], len(u_['tx']), bytes(u_['tx'][:96]).hex(' ')))
        if u_['out']: open(u_['out'], 'wb').write(bytes(u_['tx']))
    if uart.get('seen'): print('blocks after the first byte, in order of first run: ' + ' '.join('%08X' % x for x in uart['seen']))
    if tlog: print('blocks in the traced range: ' + ' '.join('%08X' % x for x in tlog))
    for c_ in i2cs: print('I2C %08X: %s' % (c_['base'], ' '.join('P' if x < 0 else '%02X' % x for x in c_['bytes'][:400])))
    for ad_, ln_, fn_ in dumps:
        out_ = bytearray()
        for o_ in range(0, ln_, 0x1000):
            try: out_ += uc.mem_read(ad_ + o_, min(0x1000, ln_ - o_))
            except Exception: out_ += bytes(min(0x1000, ln_ - o_))
        open(fn_, 'wb').write(out_); print('dumped %08X..%08X to %s' % (ad_, ad_ + ln_, fn_))
    if gdc['base'] is not None:
        print('display lists: %d, frames signalled: %d' % (len(gdc['lists']), gdc.get('frames', 0)))
        for bl_, lsa_, lco_, w_ in gdc['lists'][:200]: print('  block %d list at %08X, %d words: %s' % (bl_, lsa_, lco_, ' '.join('%08X' % x for x in (w_ or ())[:64])))
    if pulses: print('pulsed sources (controller, source, times): %s' % [(q[0], q[1], q[5]) for q in pulses])
    for i_, (lab, snap) in enumerate(marks):                     # what each pulse was followed by, up to the next one
        nxt = marks[i_ + 1][1] if i_ + 1 < len(marks) else {p_: tuple(v_) for p_, v_ in pages.items()}
        d_ = ['%08X r%d w%d' % (p_, v_[0] - snap.get(p_, (0, 0))[0], v_[1] - snap.get(p_, (0, 0))[1]) for p_, v_ in nxt.items()
              if v_ != snap.get(p_, (0, 0)) and p_ not in IRCS and p_ != TMR]
        print('after pulse %s: %s' % (lab, '  '.join(d_) or 'no device page touched'))
    if jade:
        for k_, b_ in enumerate(IRCS): print('controller %08X: ILM %X, flag %X, sources below ILM: %s' % (b_, rd32(b_ + 8) & 0xF, rd32(b_), [s_ for s_ in range(32) if (rd32(b_ + 0x30 + 4 * s_) & 0xF) < (rd32(b_ + 8) & 0xF)]))
    if jade: print('interrupts: timer fired %d, taken by the processor %d (control register %08X, vectors at %08X); controller requests standing %s' % (st['fired'], st['taken'], st.get('sctlr', 0), vectors, ['%08X' % p for p in st['pend']]))
    if dma and lsock and 'rec' in lsock: open(lsock['rec'].name + '.out', 'wb').write(bytes(dma['out']))      # what this side sent, as records (next to the --link-sock record)
    if dma: print('DMA blocks moved: %d (%d sent, %d taken; %d bytes of records not taken)' % (dma['done'], dma.get('sent', 0), dma.get('taken', 0), len(dma['in']))); [print('  ' + l_) for l_ in dma['log']]
    if skipped: print('system-control instructions skipped: ' + ', '.join('%08X x%d' % kv for kv in sorted(skipped.items())))
    print('stopped at pc %08X (%s); sp %08X lr %08X cpsr %08X; %d blocks' % (pc, why, uc.reg_read(UC_ARM_REG_SP), uc.reg_read(UC_ARM_REG_LR), uc.reg_read(UC_ARM_REG_CPSR), n[0]))
    for a_ in aborts: print(a_)
    if svcs: print('last system calls:\n  ' + '\n  '.join(svcs))
    if intr: print('exceptions (1 undefined, 2 system call, 3 prefetch abort, 4 data abort): %s; first: %s' % (dict(excs), ' '.join('%d@%08X' % x for x in intr[:10])))
    for e in events[:30]: print('  ' + e)
    print('register pages touched: ' + '  '.join('%08X r%d w%d' % (p, v[0], v[1]) for p, v in pages.items()))
    print('first accesses: ' + '  '.join(first[:120]))
    if plog: print('logged pages: ' + '  '.join(plog))
    if st.get('stray'): print(st['stray'])
    if ring: print('last blocks: ' + ' '.join('%X' % x for x in ring))
    if st.get('itfix'): print('stale IT state cleared %d times' % st['itfix'])
    print('where the time went: ' + ' '.join('%08X:%d' % x for x in hot.most_common(8)))

if __name__ == '__main__':
    main()
