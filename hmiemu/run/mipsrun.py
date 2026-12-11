#!/usr/bin/env python3
"""First-look runner for a 64-bit MIPS (little-endian) cluster graphics image: the BMW 6WB "Capricorn" (Toshiba TX4961/66, VxWorks).

    mipsrun.py <blocks> <file>@<hex address> [...] [--entry <hex>] [--ram <hex base>:<hex size>]... [--io <hex base>:<hex size>]...
               [--poll <n>] [--log-io <n>] [--capricorn [--fake-cause <hex>,<hex>...] [--tick <blocks>] [--sio-tx 0|1|2]
               [--sio-in <port>:<block>:<text>]...]
               [--syms <json>] [--stack <hex sp>]... [--ret <hex address>=<hex value>]... [--count <hex address>] [--log-call <hex address>[:s]]...

Addresses are the 32-bit ones the program uses: 80000000..BFFFFFFF (kseg0/kseg1) is physical address = low 29 bits. The TX49's own
registers sit at FF1F0000 and FF0F0000, a mapped segment: with --capricorn the runner writes a fixed TLB entry for FF000000..FFFFFFFF (registers and its cause cell). Files and RAM are mapped at their physical address. --io ranges (default FF1F0000:10000 and FF0F0000:10000) are register space:
every access is counted, a register read --poll times in a row without a write gets its value inverted (status waits pass).
An access to memory nobody mapped is mapped as plain memory and reported.

Unicorn notes (2.1), 64-bit MIPS: a global memory read hook breaks 64-bit loads and an instruction count limit ends in a spurious
"unmapped read", so neither is used (registers are an mmio region, the run is stopped from the block hook). The "virtual TLB" mode
(UC_TLB_VIRTUAL) must not be used either: after a translation miss it runs the block again from its start with the registers as the
first attempt left them, so an "addiu sp, sp, -N" at the head of a routine is done twice.
Prints where it stopped, the register pages touched, the first accesses and where the time went."""
import collections, os, struct, sys
from unicorn import *
from unicorn.mips_const import *


def main():
    auxb = 0; ga_time = 2000
    a = sys.argv[1:]; steps = int(a[0]); files, rams, ios, entry, poll, nlog = [], [], [], None, 3000, 300; i = 1; rets = {}; calls = {}; clog = []; cap = False; fake = []; tickb = 20000; siotx = 0; siorx = 1; sio_in = []; dumps = []; wf = {}; tlb_after = set(); ga_file = [None]; galog = []; symtab = []; stacks = []; ipc_auto = False; icoff = 0; use_exits = False; reginit = {}; callat = {}; callat_done = set(); isock = None; clk_scale = 0.5; speed = 1; bump = 20000; clog_from = 0; mep_at = None; pokes = {}; frames_dir = None; frames_every = 0; frames_ms = 0; frames_only = None; fsave = {'k': 0, 't': 0.0, 'n': 0}
    while i < len(a):
        if a[i] == '--entry': entry = int(a[i + 1], 16); i += 2
        elif a[i] == '--ram': b, s = a[i + 1].split(':'); rams.append((int(b, 16), int(s, 16))); i += 2
        elif a[i] == '--io': b, s = a[i + 1].split(':'); ios.append((int(b, 16), int(s, 16))); i += 2
        elif a[i] == '--poll': poll = int(a[i + 1]); i += 2
        elif a[i] == '--log-io': nlog = int(a[i + 1]); i += 2
        elif a[i] == '--call-at': k_, v_ = a[i + 1].split(':'); callat[int(k_, 16)] = int(v_, 16); i += 2     # developer: <hex pc>:<hex function>: the first time the block at pc starts, the function is called (no arguments) and returns to pc (the caller has nothing live in $ra there)
        elif a[i] == '--reg': k_, v_ = a[i + 1].split('='); reginit[int(k_, 16)] = int(v_, 16); i += 2     # <hex register address>=<hex value>: what a register reads before anything is written (straps and the like)
        elif a[i] == '--exits': use_exits = True; i += 1                # long branch-free runs end their translation block at an exit address (docs/families/bmw-6wb.md section 13)
        elif a[i] == '--intc-m': icoff = 0x80; i += 1                  # the interrupt controller's second register bank (chip id 2D48, docs/families/bmw-6wb.md section 13): the registers 500..518 sit at 580..598
        elif a[i] == '--capricorn': cap = True; i += 1                 # the Toshiba Capricorn's interrupt controller, system timer and serial ports (see below)
        elif a[i] == '--fake-cause': fake = [int(x, 16) for x in a[i + 1].split(',')]; i += 2   # addresses of "mfc0 rt, Cause" to redirect to the runner's cause cell
        elif a[i] == '--tick': tickb = int(a[i + 1]); i += 2          # blocks between system timer interrupts (default 20000)
        elif a[i] == '--sio-in':                                      # <port 0|1>:<block>:<text, \n allowed>: typed into a serial port from that block on, a byte every 2000 blocks
            q = a[i + 1].split(':', 2); sio_in.append([int(q[0]), int(q[1]), bytearray(q[2].encode().decode('unicode_escape').encode('latin1'))]); i += 2
        elif a[i] == '--sio-rx': siorx = int(a[i + 1]); i += 2        # which source is "receive" (default 1)
        elif a[i] == '--sio-tx': siotx = int(a[i + 1]); i += 2        # which of a port's three interrupt sources is "transmit" (0..2, default 0)
        elif a[i] == '--ret': k, v = a[i + 1].split('='); rets[int(k, 16)] = int(v, 16); i += 2          # <hex address>=<hex value>: a routine that returns this at once (e.g. the processor id read)
        elif a[i] == '--dump': q = a[i + 1].split(':'); dumps.append((int(q[0], 16), int(q[1], 16), q[2])); i += 2     # <hex address>:<hex length>:<file>, written at the end
        elif a[i] == '--watch-frame': q = a[i + 1].split(':'); wf[int(q[0], 16)] = int(q[1], 16); i += 2   # <hex routine>:<hex size>: when it is entered, note every write to the <size> bytes below its stack pointer (its frame)
        elif a[i] == '--tlb-after': tlb_after.add(int(a[i + 1], 16)); i += 2     # <hex block address>: write the runner's two TLB entries again when this is reached (after the program's own routine that clears the TLB)
        elif a[i] == '--ga-log': ga_file[0] = open(a[i + 1], 'wb'); i += 2          # <file>: every list address given to the graphics accelerator: block u32, address u32, length u32, the memory from there up to the list's end (in steps of 1 KB)
        elif a[i] == '--syms': import json, bisect; symtab = sorted((int(k, 16), v) for k, v in json.load(open(a[i + 1])).items()); i += 2    # <json from vxsyms.py>: names in the output
        elif a[i] == '--stack': stacks.append(int(a[i + 1], 16)); i += 2     # <hex stack pointer>: at the end, the code addresses in the 1.5 KB above it (a pended task's call chain; needs --syms to be readable)
        elif a[i] == '--ipc-clk-scale': clk_scale = float(a[i + 1]); i += 2      # blocks per count of the link's clock timer (default 0.5); larger = more patient time-outs, for the millisecond-stepped bridge
        elif a[i] == '--ipc-auto-srq': ipc_auto = True; i += 1
        elif a[i] == '--ipc-sock': q = a[i + 1].split(':'); isock = {'port': int(q[0]), 'bpm': int(q[1]), 'ms': -1, 'peer': -1, 'q': bytearray(), 'from': (None if q[2] == 'select' else int(q[2])) if len(q) > 2 else 0}; i += 2   # <tcp port>:<blocks a step>[:<first block>|select] (a head start, 'select' = up to the first use of the select line: this unit boots slower here than the other side allows): the link runs against HudRun (HUD_IPC), in step by the millisecond
        elif a[i] == '--count-bump': bump = int(a[i + 1]); i += 2     # <n>: what each read of the Count register adds on top of the blocks run (default 20000; small when the link's time-outs matter)
        elif a[i] == '--log-call-from': clog_from = int(a[i + 1]); i += 2      # <block>: --log-call starts here
        elif a[i] == '--frames': frames_dir = a[i + 1]; i += 2           # <directory>: carry out the graphics accelerator's lists on the emulated video memory (needs numpy) and save the display buffers there as PNG at the end and every --frames-every lists
        elif a[i] == '--frames-every': frames_every = int(a[i + 1]); i += 2
        elif a[i] == '--frames-ms': frames_ms = int(a[i + 1]); i += 2          # <ms>: (with --frames) the display buffers saved every <ms> of wall-clock time too, numbered by a counter of their own (<name>_<counter>.png): a live picture whatever draws
        elif a[i] == '--frames-only': frames_only = set(a[i + 1].split(',')); i += 2      # <name>,...: only these pictures (cluster_a, cluster_b, hud, hud_flat; window2 = the cluster's second window, chip 2D48)
        elif a[i] == '--mep': q = a[i + 1].split(':'); mep_at = (int(q[0], 16), int(q[1], 16)); i += 2      # <hex address of DLBFlush>:<hex address of the drawing library's pointer cell>: carry out the polygon lists given to the chip's second processor
        elif a[i] == '--poke-at': q, v = a[i + 1].split('='); pokes.setdefault(int(q.split(':')[0], 16), []).append((int(q.split(':')[1], 16), bytes.fromhex(v))); i += 2     # <hex pc>:<hex address>=<hex bytes>: each time that block starts, write those bytes (a value as the firmware reads it, such as a coding byte)
        elif a[i] == '--aux': auxb = int(a[i + 1]); i += 2             # <blocks>: period of the timer at FF1FCD80 (VxWorks' auxiliary clock; default = --tick). The 6WB sets the system clock to 60 Hz and this one to 1000 Hz: 1200 with --tick 20000
        elif a[i] == '--ga-time': ga_time = int(a[i + 1]); i += 2      # <blocks>: how long the graphics accelerator takes for a list (default 2000; 0 = finished at once, which lets the firmware's drawing task overtake the tasks that feed it)
        elif a[i] == '--speed': speed = int(a[i + 1]); i += 2          # <n>: the processor does n times the work per unit of time (timer periods and link clock in blocks are multiplied, counters divided)
        elif a[i] == '--count': rets[int(a[i + 1], 16)] = 'count'; i += 2      # <hex address>: the routine that reads the processor's Count register: returns a value that advances with every call and with the blocks run
        elif a[i] == '--log-call': q = a[i + 1].split(':'); calls[int(q[0], 16)] = q[1] if len(q) > 1 else ''; i += 2   # <hex address>[:s|:x]: note each call with a0..a3 (s: a0 as a string; x: the bytes of a length / pointer pair in the fifth and sixth argument)
        else: f, ad = a[i].split('@'); files.append((f, int(ad, 16))); i += 1
    if not ios: ios = [(0xFF1F0000, 0x10000), (0xFF0F0000, 0x10000)]
    uc = Uc(UC_ARCH_MIPS, UC_MODE_MIPS64 | UC_MODE_LITTLE_ENDIAN)        # the TX49 core is 64-bit (MIPS III); compatibility addresses are sign-extended
    CELL = 0xFFFFFFF0                                          # the cause cell: virtual FFFFFFF0, same physical address
    def phys(v):                                               # the runner's own view, for reading and writing memory
        v &= 0xFFFFFFFF
        return v & 0x1FFFFFFF if 0x80000000 <= v < 0xC0000000 else v
    uc.mem_map(0x1B000000, 0x2000)                             # the runner's own page pair (kseg0 9B000000): entry stub, cause cell
    for f, ad in files:
        d = open(f, 'rb').read(); uc.mem_map(phys(ad), (len(d) + 0xFFF) & ~0xFFF); uc.mem_write(phys(ad), d)
    for b, s in rams: uc.mem_map(phys(b), s)
    pc32 = lambda: uc.reg_read(UC_MIPS_REG_PC) & 0xFFFFFFFF
    def sym(a_):
        if not symtab: return ''
        import bisect
        k_ = bisect.bisect_right(symtab, (a_, '\x7f')) - 1
        return ' <%s+%X>' % (symtab[k_][1], a_ - symtab[k_][0]) if k_ >= 0 and a_ - symtab[k_][0] < 0x4000 else ''
    tickb *= speed; clk_scale *= speed; auxb = auxb * speed if auxb else tickb
    if frames_dir or mep_at:
        global np
        import numpy as np
    if frames_dir:
        os.makedirs(frames_dir, exist_ok=True)
        uc.mem_map(0x10000000, 0x08000000)                     # the video memory, whole (page by page as it is touched makes Unicorn crawl)
    regs = dict(reginit); pages = collections.OrderedDict(); first = []; streak = collections.Counter(); events = []; hot = collections.Counter(); n = [0]
    gab = [None]; idle = [0, 0, 0, 0, 0]; idle_skip = not os.environ.get('MIPS_NO_IDLE_SKIP')
    idle_not = {int(x_, 16) for x_ in os.environ.get('MIPS_IDLE_NOT', '').split(',') if x_}; idle_len = int(os.environ.get('MIPS_IDLE_LOOP', '8')); idle_ok = set(); idle_reg = [None]; IDLE_REGS = list(range(UC_MIPS_REG_0, UC_MIPS_REG_0 + 32))
    def io_read(uc, off, size, base):
        idle[1] = -1000000                                        # a loop that reads a register is waiting for hardware, not idle: no skipping
        ad = base + off; p = pages.setdefault(ad & ~0xFFF, [0, 0]); p[0] += 1; v = regs.get(ad, 0)
        streak[ad] += 1
        if streak[ad] % poll == 0 and not 0xFF006080 <= ad < 0xFF006090:      # (the media processor's window register is read once a word by the copy loops: never a status)
            v ^= (1 << 8 * size) - 1; regs[ad] = v
            if len(events) < 60: events.append('pc %08X polls %08X: inverted to %X' % (pc32(), ad, v))
        if len(first) < nlog: first.append('r %08X @%08X' % (ad, pc32()))
        return v & ((1 << 8 * size) - 1)
    def io_write(uc, off, size, value, base):
        ad = base + off; p = pages.setdefault(ad & ~0xFFF, [0, 0]); p[1] += 1; regs[ad] = value; streak[ad] = 0
        if len(first) < nlog: first.append('W %08X=%X @%08X' % (ad, value, pc32()))
    # --capricorn: what the VxWorks BSP of the BMW 6WB graphics unit uses of the chip (found from its code, chip id 2D30):
    #   interrupt controller  FF1FD400 + 8*(n>>2) + (n&3): a level byte for source n (0 = off, bit 6 = edge); FF1FD500 read = n << 2 of the
    #     source being served (0 = none), FF1FD518 written before that read, FF1FD508 = clear an edge request, FF1FD510 = end of interrupt;
    #     VxWorks numbers the sources n + 0x48
    #   graphics accelerator  FF1FC000 control (bit 0 reset, self-clearing), +08 list address, +10 start, +18 status (bit 3 finished),
    #     +20 interrupt mask, source 17: nothing is drawn; each list address written is noted with the memory behind it (--ga-log)
    #   drawing engine        FF006000.. (+78 status, +80/+88 ring addresses, +70 interrupt enables, +40 acknowledge; source 121 = vector 0x304 / 4 - 0x48):
    #     the event enabled by +70 bit 2 comes at once
    #   link to the function processor ("ipc"): serial block FF1FE800 (+28 status, +30 data both ways, +40 receive level), select line
    #     out FF1FF842 bit 3, request line in FF1FF83A bit 5 (edges = source 4), transfer clock timer FF1FCA00 (+18 period, +38 count,
    #     source 21). With nobody on the other end every byte sent brings FF back
    #   free-running counter  FF1FCB78 (counts with the blocks run)
    #   system timer          FF1FCD80 = period, bit 31 = run; source 5 (vector 0x4D); FF1FCD88 written = request taken
    #   serial ports          FF1FE900 and FF1FEA00 (registers 8 apart: +08 interrupt enables, bit 13 = transmit; +10 status, bit 8 =
    #     transmit FIFO has room; +38 transmit FIFO); sources 0x3C..0x3E and 0x3F..0x41; what is sent is collected as text
    #   the one interrupt line into the processor is taken to be IP2; the processor's own timer (IP7, every --tick blocks while its mask
    #   bit is set) is the system clock. Unicorn gives no access to Cause or EPC, so an interrupt is entered
    #   by a few instructions the runner writes at 9B000000 (EPC, Status.EXL, jump to 80000180), and the kernel's reads of Cause
    #   (--fake-cause) are replaced by a load from a cell the runner owns (address FFFFFFF0).
    mchip = bool(icoff); RQSRC = 2 if mchip else 4; RQLVL = 0xFF1FD400 + 8 * (RQSRC >> 2) + (RQSRC & 3); SELBIT = 21 if mchip else 19; SRQREG, SRQBIT = (0xFF1FF8A8, 6) if mchip else (0xFF1FF838, 21)      # the link's request and select lines and the request line's interrupt source: chip id 2D48 has them elsewhere (docs/families/bmw-6wb.md section 13)
    irq = {'pend': set(), 'serving': None, 'taken': collections.Counter(), 'next_tick': None, 'sio_at': {}}
    sio_out = {0xFF1FE900: bytearray(), 0xFF1FEA00: bytearray(), 0xFF1FE800: bytearray(), 0xFF1FE880: bytearray()}
    def level(nsrc): return regs.get(0xFF1FD400 + 8 * (nsrc >> 2) + (nsrc & 3), 0)
    # The graphics accelerator's work (--frames). A list is 8-byte entries: u32 value, u16 register, u16 operation (0101 = set register).
    # Surfaces are 32 bits a pixel, R G B A from the top byte down, strides in pixels; bitmaps come run-length coded, three bytes a
    # pixel (6 bits each of red, green, blue, alpha from the top): a count byte with bit 7 = that many times the next pixel, without = that many pixels follow.
    # Registers: 3/4/5 destination format/address/stride, 6/7 width/height, 8/9/A source format/address/stride, 11 fill colour,
    # 14 fading; rotation: 2 = clip (w-1, h-1), 5 = (height, stride) of the destination, A source stride, C..F = the matrix from
    # destination to source (22 bits signed, 16 of them fraction: u = C dx + D dy, v = F dx + E dy), 10..13 the four corners (12.4);
    # warp (the head-up display's picture, bent for the windscreen): D/E/F = table address, width, height.
    ga_watch = int(os.environ.get('MIPS_GA_WATCH', '0'), 16)     # MIPS_GA_WATCH=<hex address>: note the accelerator's operations with a register pointing into the megabyte from there
    ga = {'n': 0, 'ops': collections.Counter(), 'mapped': set(), 'bad': collections.Counter(), 'saved': 0, 'rotlog': 0}
    def vm_map(ad_, ln_):
        if 0x10000000 <= ad_ and ad_ + ln_ <= 0x18000000: return
        for pg_ in range(ad_ & ~0xFFF, ad_ + ln_, 0x1000):
            if pg_ not in ga['mapped']:
                ga['mapped'].add(pg_)
                try: uc.mem_map(pg_, 0x1000)
                except UcError: pass
    def vm_get(ad_, stride_, w_, h_):
        ad_ &= 0x1FFFFFFF; ln_ = ((h_ - 1) * stride_ + w_) * 4; vm_map(ad_, ln_)
        b_ = np.frombuffer(bytes(uc.mem_read(ad_, ln_)) + bytes((stride_ - w_) * 4), dtype='<u4').reshape(h_, stride_)
        return b_[:, :w_].copy()
    def vm_put(ad_, stride_, px_):
        ad_ &= 0x1FFFFFFF; h_, w_ = px_.shape; vm_map(ad_, ((h_ - 1) * stride_ + w_) * 4)
        if stride_ == w_: uc.mem_write(ad_, px_.astype('<u4').tobytes()); return
        full_ = np.frombuffer(bytes(uc.mem_read(ad_, ((h_ - 1) * stride_ + w_) * 4)) + bytes((stride_ - w_) * 4), dtype='<u4').reshape(h_, stride_).copy()
        full_[:, :w_] = px_; uc.mem_write(ad_, full_.tobytes()[:((h_ - 1) * stride_ + w_) * 4])
    def rle24a(ad_, npx_):
        ad_ &= 0x1FFFFFFF; out_ = np.zeros(npx_, dtype='<u4'); k_ = 0; o_ = 0; vm_map(ad_, npx_ * 4 + 16); d_ = bytes(uc.mem_read(ad_, npx_ * 4 + 16))
        while k_ < npx_ and o_ < len(d_) - 3:
            c_ = d_[o_]; o_ += 1
            if c_ & 0x80:
                m_ = min(c_ & 0x7F, npx_ - k_); out_[k_:k_ + m_] = d_[o_] | d_[o_ + 1] << 8 | d_[o_ + 2] << 16; k_ += m_; o_ += 3
            elif c_:
                m_ = min(c_, npx_ - k_); t_ = np.frombuffer(d_[o_:o_ + 3 * m_], dtype=np.uint8).reshape(-1, 3).astype('<u4'); m_ = len(t_)
                out_[k_:k_ + m_] = t_[:, 0] | t_[:, 1] << 8 | t_[:, 2] << 16; k_ += m_; o_ += 3 * c_
            else: break
        e_ = lambda x_: (x_ & 63) << 2 | (x_ & 63) >> 4               # 24 bits = 6 each of red, green, blue, alpha (alpha lowest)
        return ((e_(out_ >> 18) << 24) | (e_(out_ >> 12) << 16) | (e_(out_ >> 6) << 8) | e_(out_)).astype('<u4')
    def rle32(ad_, npx_):                                         # the same packing with four bytes a pixel (alpha, blue, green, red): the pictures a head unit sends (HUD terminal C05)
        ad_ &= 0x1FFFFFFF; out_ = np.zeros(npx_, dtype='<u4'); k_ = 0; o_ = 0; d_ = bytes(uc.mem_read(ad_, npx_ * 5 + 16))
        while k_ < npx_ and o_ < len(d_) - 4:
            c_ = d_[o_]; o_ += 1
            if c_ & 0x80: m_ = min(c_ & 0x7F, npx_ - k_); out_[k_:k_ + m_] = struct.unpack_from('<I', d_, o_)[0]; k_ += m_; o_ += 4
            elif c_: m_ = min(c_, npx_ - k_); out_[k_:k_ + m_] = np.frombuffer(d_[o_:o_ + 4 * m_], dtype='<u4'); k_ += m_; o_ += 4 * c_
            else: break
        return out_
    def blend(dst_, src_, fade_=255):
        # The accelerator mixes with 6 bits a channel and writes the result widened to 8 by repeating the top bits: an anti-aliased edge
        # of white (alpha 16 of 63) on 20, 24, 24 gives 77, 81, 81, the pixel the function processor's gear checksum table expects
        # (8-bit mixing gives 80, 83, 83). MIPS_BLEND8=1 brings the old 8-bit mixing back.
        sa_ = ((src_ & 0xFF) * fade_ + 127) // 255; out_ = np.zeros_like(dst_)
        if blend8:
            ia_ = 255 - sa_
            for sh_ in (24, 16, 8): out_ |= ((((src_ >> sh_) & 0xFF) * sa_ + ((dst_ >> sh_) & 0xFF) * ia_ + 127) // 255) << sh_
            return (out_ | (sa_ + ((dst_ & 0xFF) * ia_ + 127) // 255)).astype('<u4')
        a6_ = (sa_ >> 2).astype(np.int64); i6_ = 63 - a6_
        for sh_ in (24, 16, 8):
            v_ = ((((src_ >> sh_) & 0xFF) >> 2).astype(np.int64) * a6_ + (((dst_ >> sh_) & 0xFF) >> 2).astype(np.int64) * i6_) // 63
            out_ |= ((v_ << 2) | (v_ >> 4)).astype(dst_.dtype) << sh_
        v_ = np.minimum(63, a6_ + (((dst_ & 0xFF) >> 2).astype(np.int64) * i6_) // 63)
        return (out_ | ((v_ << 2) | (v_ >> 4)).astype(dst_.dtype)).astype('<u4')
    blend8 = bool(os.environ.get('MIPS_BLEND8'))
    def ga_run(la_):
        r = {}; ga['n'] += 1
        for k_ in range(0x20000):
            try: val, reg, op = struct.unpack('<IHH', bytes(uc.mem_read(la_ + 8 * k_, 8)))
            except UcError: break
            if op == 0x0101: r[reg] = val; continue
            if op == 0x01FF: break
            ga['ops'][op] += 1
            if os.environ.get('MIPS_GA_DST') and op != 0x3100 and int(os.environ.get('MIPS_GA_LISTS', '0-999999999').split('-')[0]) <= ga['n'] <= int(os.environ.get('MIPS_GA_LISTS', '0-999999999').split('-')[1]) and ga.setdefault('dstn', 0) < 80 and int(os.environ['MIPS_GA_DST'].split('-')[0], 16) <= (r.get(4, 0) & 0x1FFFFFFF) < int(os.environ['MIPS_GA_DST'].split('-')[1], 16) and not ga.__setitem__('dstn', ga['dstn'] + 1): events.append('list %d op %04X: %s' % (ga['n'], op, ' '.join('%X=%X' % kv_ for kv_ in sorted(r.items()) if kv_[0] in (1, 2, 3, 4, 5, 6, 7, 8, 9, 0xA, 0x11, 0x14))))
            if os.environ.get('MIPS_GA_OPS') and (ga['n'] in [int(x_) for x_ in os.environ['MIPS_GA_OPS'].split(',') if x_.isdigit()] or (op == 0x110C and 'c' in os.environ['MIPS_GA_OPS'].split(',') and ga.setdefault('c110', 0) < 12 and not ga.__setitem__('c110', ga['c110'] + 1))): events.append('list %d op %04X: %s' % (ga['n'], op, ' '.join('%X=%X' % kv_ for kv_ in sorted(r.items()) if kv_[0] in (1, 2, 3, 4, 5, 6, 7, 8, 9, 0xA, 0x11, 0x14))))
            if ga_watch == 1 and 0x12900000 <= (r.get(4, 0) & 0x1FFFFFFF) < 0x129F0000: ga.setdefault('wlog', collections.deque(maxlen=60)).append('list %d: %04X to %X, %d x %d (part %d x %d), source %X, colour %X' % (ga['n'], op, r.get(4, 0), r.get(6, 0), r.get(7, 0), r.get(1, 0), r.get(2, 0), r.get(9, 0), r.get(0x11, 0)))
            if ga_watch > 1 and mep['n'] and any(0 <= (v_ & 0x0FFFFFFF) - (ga_watch & 0x0FFFFFFF) < 0x100000 for v_ in r.values()) and ga.setdefault('wn', 0) < 30 and not ga.__setitem__('wn', ga['wn'] + 1): events.append('accelerator list %d: operation %04X with source %X; registers %s' % (ga['n'], op, r.get(9, 0), ' '.join('%X=%X' % kv_ for kv_ in sorted(r.items()))))
            try:
                w_, h_ = r.get(6, 0), r.get(7, 0); fade_ = r.get(0x14, 255) & 0xFF
                cw_, ch_ = min(r.get(1, w_), w_), min(r.get(2, h_), h_)       # registers 1, 2: the part of the picture that is written (from its top left corner)
                if op in (0x1112, 0x1114):
                    if w_ and h_: vm_put(r[4], r[5], np.full((h_, w_), r.get(0x11, 0), dtype='<u4'))     # (a fill sets no clip window)
                elif op == 0x1117:                                            # a fill laid over what is there (the bargraph's level)
                    if w_ and h_: vm_put(r[4], r[5], blend(vm_get(r[4], r[5], w_, h_), np.full((h_, w_), r.get(0x11, 0), dtype='<u4'), fade_))
                elif op in (0x1102, 0x1104): vm_put(r[4], r[5], vm_get(r[9], r[10], cw_, ch_))
                elif op in (0x1103, 0x1107): vm_put(r[4], r[5], blend(vm_get(r[4], r[5], cw_, ch_), vm_get(r[9], r[10], cw_, ch_), fade_))
                elif op == 0x110D: vm_put(r[4], r[5], blend(vm_get(r[4], r[5], cw_, ch_), rle32(r[9], w_ * h_).reshape(h_, w_)[:ch_, :cw_], fade_))
                elif op == 0x110C: vm_put(r[4], r[5], rle32(r[9], w_ * h_).reshape(h_, w_)[:ch_, :cw_])
                elif op == 0x110E: vm_put(r[4], r[5], rle24a(r[9], w_ * h_).reshape(h_, w_)[:ch_, :cw_])
                elif op == 0x110F: vm_put(r[4], r[5], blend(vm_get(r[4], r[5], cw_, ch_), rle24a(r[9], w_ * h_).reshape(h_, w_)[:ch_, :cw_], fade_))
                elif op in (0x3100, 0x3101):
                    if os.environ.get('MIPS_GA_ROT') and r.get(9) and ga['rotlog'] < int(os.environ['MIPS_GA_ROT']) and ga['n'] > int(os.environ.get('MIPS_GA_ROT_FROM', '0')): ga['rotlog'] += 1; events.append('list %d rotate %04X: %s' % (ga['n'], op, ' '.join('%X=%X' % kv_ for kv_ in sorted(r.items()))))
                    dh_, ds_ = r[5] >> 16, r[5] & 0xFFFF; cw_, ch_ = (r[2] >> 16) + 1, (r[2] & 0xFFFF) + 1
                    q_ = [((r[x_] >> 16) / 16.0, (r[x_] & 0xFFFF) / 16.0) for x_ in (0x10, 0x11, 0x12, 0x13)]
                    m_ = [(v_ - (1 << 22) if v_ & (1 << 21) else v_) / 65536.0 for v_ in (r[0xC] & 0x3FFFFF, r[0xD] & 0x3FFFFF, r[0xF] & 0x3FFFFF, r[0xE] & 0x3FFFFF)]
                    uv_ = [(m_[0] * (x_ - q_[0][0]) + m_[1] * (y_ - q_[0][1]), m_[2] * (x_ - q_[0][0]) + m_[3] * (y_ - q_[0][1])) for x_, y_ in q_]
                    u0_ = min(u_ for u_, _ in uv_); v0_ = min(v_ for _, v_ in uv_); sw_ = int(round(max(u_ for u_, _ in uv_) - u0_)); sh_ = int(round(max(v_ for _, v_ in uv_) - v0_))
                    x0_ = max(int(min(x_ for x_, _ in q_)), 0); x1_ = min(int(max(x_ for x_, _ in q_)) + 2, cw_); y0_ = max(int(min(y_ for _, y_ in q_)), 0); y1_ = min(int(max(y_ for _, y_ in q_)) + 2, ch_, dh_)
                    if sw_ > 0 and sh_ > 0 and x1_ > x0_ and y1_ > y0_:
                        src_ = vm_get(r[9], r[10], min(sw_, r[10]), sh_)
                        yy_, xx_ = np.mgrid[y0_:y1_, x0_:x1_]; fx_ = xx_ + 0.5 - q_[0][0]; fy_ = yy_ + 0.5 - q_[0][1]
                        u_ = np.floor(m_[0] * fx_ + m_[1] * fy_ - u0_).astype(int); v_ = np.floor(m_[2] * fx_ + m_[3] * fy_ - v0_).astype(int)
                        ok_ = (u_ >= 0) & (u_ < src_.shape[1]) & (v_ >= 0) & (v_ < sh_)
                        tex_ = np.where(ok_, src_[np.clip(v_, 0, sh_ - 1), np.clip(u_, 0, src_.shape[1] - 1)], 0).astype('<u4')
                        da_ = (r[4] & 0x1FFFFFFF) + (y0_ * ds_ + x0_) * 4; old_ = vm_get(da_, ds_, x1_ - x0_, y1_ - y0_)
                        vm_put(da_, ds_, blend(old_, tex_) if op == 0x3100 else np.where(ok_, tex_, old_).astype('<u4'))
                elif op in (0x4100, 0x4101):                                 # warp through a table: one entry a destination pixel, source x and y (12.4 each, x in the top half), FFFFFFFF = nothing
                    ts_, sh_ = r[0xE] & 0xFFF, r[0xF] & 0x3FF; tw_, th_ = min(cw_ or ts_, ts_), min(ch_ or sh_, sh_)       # E, F: the table's (and the picture's) width and height; 1, 2: the part that is done now
                    lut_ = vm_get(r[0xD], ts_, tw_, th_); src_ = vm_get(r[9], r[10], r[10], sh_)
                    sx_ = np.clip(((lut_ >> 16) + 8) >> 4, 0, src_.shape[1] - 1).astype(int); sy_ = np.clip(((lut_ & 0xFFFF) + 8) >> 4, 0, sh_ - 1).astype(int)
                    tex_ = np.where(lut_ == 0xFFFFFFFF, 0, src_[sy_, sx_]).astype('<u4')
                    vm_put(r[4], r[5], blend(vm_get(r[4], r[5], tw_, th_), tex_) if op == 0x4100 else tex_)
                    ga['warp'] = (r[9] & 0x1FFFFFFF, r[10], r[10], sh_)
                    if ga_watch: ga.setdefault('wlog', collections.deque(maxlen=60)).append('list %d: warp %04X to %X, %d x %d of %d x %d, table %X, source %X' % (ga['n'], op, r[4], tw_, th_, ts_, sh_, r[0xD], r[9]))
                else:
                    ga['bad'][op] += 1
                    if len(events) < 40: events.append('accelerator list %d: operation %04X not known; registers %s' % (ga['n'], op, ' '.join('%X=%X' % kv_ for kv_ in sorted(r.items()))))
            except (UcError, KeyError, ValueError) as e_: ga['bad'][(op, type(e_).__name__)] += 1
        if frames_every and ga['n'] % frames_every == 0: ga_save('%05d' % ga['n'])
    # The chip's second processor (a MeP core with its own code, "tgl") rasterises vectors from a list of words the drawing library
    # collects and hands over in DLBFlush. A stand-in for what the HUD terminal's polygons need: 16 = target (address, width << 16 |
    # height, format), the word after 00010101 = colour (alpha, red, green, blue), 09 = an edge (x1, y1, x2, y2 in sixteenths of a
    # pixel), 02 = end: the edges since the last end are filled (even-odd, pixel centres, no smoothing) as 32-bit pixels, alpha lowest.
    mep = {'t': None, 'c': 0xFFFFFFFF, 'e': [], 'n': 0, 'px': 0, 'log': 0}
    def mep_flush():
        try: mep_flush_()
        except Exception as e_:                          # a list with a target outside the memory (other builds' lists): dropped
            mep['bad'] = mep.get('bad', 0) + 1
            if mep['bad'] <= 3 and len(events) < 40: events.append('block %d: polygon list dropped (%s)' % (n[0], e_))
    def mep_flush_():
        try:
            rd_ = lambda ad_: struct.unpack('<I', bytes(uc.mem_read(phys(ad_), 4)))[0]
            p_ = rd_(mep_at[1]); base_ = rd_(p_ + 4); n_ = rd_(rd_(rd_(p_ + 0x18) + 0x781C) + 0x34)
            if not 0 < n_ < 0x4000: return
            w = struct.unpack('<%dI' % n_, bytes(uc.mem_read(phys(base_), 4 * n_)))
        except (UcError, struct.error): return
        if os.environ.get('MIPS_MEP_LOG') and mep['log'] < int(os.environ['MIPS_MEP_LOG']): mep['log'] += 1; print('block %d: polygon list: %s' % (n[0], ' '.join('%X' % x_ for x_ in w[:400])))
        k_ = 0
        while k_ < n_:
            c_ = w[k_] >> 24
            if c_ == 0x16 and k_ + 3 < n_: mep['t'] = (w[k_ + 1] & 0x1FFFFFFF, w[k_ + 2] >> 16, w[k_ + 2] & 0xFFFF); k_ += 4
            elif w[k_] == 0x00010101 and k_ + 1 < n_: mep['c'] = w[k_ + 1]; k_ += 2
            elif c_ == 0x09 and k_ + 4 < n_: mep['e'].append([v_ / 16.0 for v_ in w[k_ + 1:k_ + 5]]); k_ += 5
            elif c_ == 0x0A and k_ + 5 < n_: k_ += 6        # a smoothed edge line (x1, y1, x2, y2 in sixteenths, width): the outline of a kind-3 polygon, not drawn here
            elif c_ == 0x0D and k_ + 2 * (w[k_] & 0xFFFF) < n_ and mep['t']:      # 0D 01 nnnn: n vertices in whole pixels, every three a filled triangle (kind-3 polygons, their own colour)
                cnt_ = w[k_] & 0xFFFF; v_ = [(w[k_ + 1 + 2 * i_], w[k_ + 2 + 2 * i_]) for i_ in range(cnt_)]; k_ += 1 + 2 * cnt_
                mep['e'] = []   # a triangle-filled polygon comes as its 0A outline lines, one 09 (the closing edge), then 0D: that 09 is no polygon of its own (filled even-odd at 02 with the other polygons' closing edges, it striped the pictures)
                ad_, tw_, th_ = mep['t']; px_ = vm_get(ad_, tw_, tw_, th_).copy(); col_ = ((mep['c'] & 0xFFFFFF) << 8 | mep['c'] >> 24) & 0xFFFFFFFF
                for t_ in range(0, cnt_ - 2, 3):
                    (x0_, y0_), (x1_, y1_), (x2_, y2_) = v_[t_:t_ + 3]
                    ar_ = (x1_ - x0_) * (y2_ - y0_) - (x2_ - x0_) * (y1_ - y0_)
                    if not ar_: continue
                    yy_, xx_ = np.mgrid[max(0, min(y0_, y1_, y2_)):min(th_, max(y0_, y1_, y2_) + 1), max(0, min(x0_, x1_, x2_)):min(tw_, max(x0_, x1_, x2_) + 1)]
                    if not yy_.size: continue
                    xc_, yc_ = xx_ + 0.5, yy_ + 0.5
                    e0_ = (x1_ - x0_) * (yc_ - y0_) - (y1_ - y0_) * (xc_ - x0_); e1_ = (x2_ - x1_) * (yc_ - y1_) - (y2_ - y1_) * (xc_ - x1_); e2_ = (x0_ - x2_) * (yc_ - y2_) - (y0_ - y2_) * (xc_ - x2_)
                    in_ = ((e0_ >= 0) & (e1_ >= 0) & (e2_ >= 0)) if ar_ > 0 else ((e0_ <= 0) & (e1_ <= 0) & (e2_ <= 0))
                    px_[yy_[in_], xx_[in_]] = col_; mep['px'] += int(in_.sum())
                vm_put(ad_, tw_, px_); mep['n'] += 1
            elif c_ == 0x02:
                if mep['e'] and mep['t']:
                    ad_, tw_, th_ = mep['t']; e_ = mep['e']
                    if e_[-1][2:] != e_[0][:2]: e_.append(e_[-1][2:] + e_[0][:2])       # (the closing edge is not sent)
                    px_ = vm_get(ad_, tw_, tw_, th_).copy(); col_ = ((mep['c'] & 0xFFFFFF) << 8 | mep['c'] >> 24) & 0xFFFFFFFF
                    for y_ in range(th_):
                        yc_ = y_ + 0.5; xs_ = sorted(x1_ + (yc_ - y1_) * (x2_ - x1_) / (y2_ - y1_) for x1_, y1_, x2_, y2_ in e_ if (y1_ <= yc_) != (y2_ <= yc_))
                        for j_ in range(0, len(xs_) - 1, 2):
                            a_, b_ = max(0, int(np.ceil(xs_[j_] - 0.5))), min(tw_, int(np.floor(xs_[j_ + 1] - 0.5)) + 1)
                            if b_ > a_: px_[y_, a_:b_] = col_; mep['px'] += b_ - a_
                    vm_put(ad_, tw_, px_); mep['n'] += 1
                    if len(events) < 40: events.append('block %d: polygon of %d edges into %X (%d x %d), colour %08X; list: %s' % (n[0], len(e_), ad_, tw_, th_, mep['c'], ' '.join('%X' % x_ for x_ in w[:40])))
                mep['e'] = []; k_ += 1
            else: k_ += 1
    def png(path_, px_):
        import zlib
        h_, w_ = px_.shape; rgb_ = np.zeros((h_, w_ * 3 + 1), dtype=np.uint8)
        for k_, sh_ in enumerate((24, 16, 8)): rgb_[:, 1 + k_::3] = (px_ >> sh_) & 0xFF
        def ch(t_, d_): return struct.pack('>I', len(d_)) + t_ + d_ + struct.pack('>I', zlib.crc32(t_ + d_) & 0xFFFFFFFF)
        open(path_, 'wb').write(b'\x89PNG\r\n\x1a\n' + ch(b'IHDR', struct.pack('>IIBBBBB', w_, h_, 8, 2, 0, 0, 0)) + ch(b'IDAT', zlib.compress(rgb_.tobytes(), int(os.environ.get('MIPS_PNG_LEVEL', '6')))) + ch(b'IEND', b''))
    def ga_save(tag_):
        cl_ = (('cluster_a', regs[0xFF1F0010] & 0x1FFFFFFF, regs.get(0xFF1F0068, 0x3C0), regs.get(0xFF1F00B8, 0x3C000A0) >> 16, regs.get(0xFF1F00B8, 0x3C000A0) & 0xFFFF),) if mchip and regs.get(0xFF1F0010) else (('cluster_a', 0x12C52A80, 0x500, 1280, 480), ('cluster_b', 0x129FAA58, 0x500, 1280, 480))     # chip id 2D48: the display controller says where the cluster's page is
        for nm_, ad_, st_, w_, h_ in [x_ for x_ in cl_ + (('hud',) + ((regs[0xFF0F0010] & 0x1FFFFFFF, regs.get(0xFF0F0068, 0x1E4), regs.get(0xFF0F00B8, 0x1E000F0) >> 16, regs.get(0xFF0F00B8, 0x1E000F0) & 0xFFFF) if regs.get(0xFF0F0010) else (0x12977630, 0x1E4, 484, 240)), ('hud_flat',) + ga.get('warp', (0x140415F0, 0x1E4, 484, 240))) if frames_only is None or x_[0] in frames_only or (x_[0].startswith('cluster') and 'window2' in frames_only)]:      # hud: the page the HUD's display controller shows (FF0F0010, +68 stride, +B8 size); hud_flat: what the last warp read
            try:
                px_ = vm_get(ad_, st_, w_, h_)
                if nm_.startswith('cluster') and regs.get(0xFF1F0030):     # display controller 0's second window: +30 address, +70 stride, +98 position, +C0 size (first: +10, +68, +90, +B8)
                    p1_, p2_, s2_ = regs.get(0xFF1F0090, 0), regs.get(0xFF1F0098, 0), regs.get(0xFF1F00C0, 0)
                    x_, y_, w2_, h2_ = (p2_ >> 16) - (p1_ >> 16), (p2_ & 0xFFFF) - (p1_ & 0xFFFF), s2_ >> 16, s2_ & 0xFFFF
                    if 0 <= x_ <= w_ - w2_ and 0 <= y_ <= h_ - h2_ and w2_ and h2_:
                        win_ = vm_get(regs[0xFF1F0030], regs.get(0xFF1F0070, w2_), w2_, h2_)
                        if win_.any(): png('%s/window2_%s.png' % (frames_dir, tag_), win_); px_ = px_.copy(); px_[y_:y_ + h2_, x_:x_ + w2_] = blend(px_[y_:y_ + h2_, x_:x_ + w2_], win_)
                if px_.any() and (frames_only is None or nm_ in frames_only): png('%s/%s_%s.png' % (frames_dir, nm_, tag_), px_); ga['saved'] += 1
            except UcError: pass
    # MediaLB controller FF1FEC00 (to the MOST network controller, INIC): +00 control (bit 26 = locked), +60 pending per channel, +08 taken;
    # four channels of 20h from +80: control receive, control transmit, packet receive, packet transmit. Per channel +00 set-up (bit 19 =
    # message complete, transmit), +08 status (receive: bit 31 = nothing there, bit 9 = first word of a message; transmit: bit 30 = full),
    # +10 receive data, +18 transmit data; words are little-endian, a message starts with its length (two bytes, high first, not counting itself)
    mlb = {'rx': {0xFF1FEC80: [], 0xFF1FECC0: []}, 'tx': {0xFF1FECA0: [], 0xFF1FECE0: []}, 'log': [], 'inic': None}
    def mlb_put(ch_, msg_):
        msg_ = bytes(msg_); mlb['log'].append((n[0], 'in ', ch_, msg_)); msg_ += bytes(-len(msg_) % 4)
        mlb['rx'][ch_] += [(struct.unpack_from('<I', msg_, k_)[0], k_ == 0) for k_ in range(0, len(msg_), 4)]
    def mlb_sent(ch_):
        w_ = mlb['tx'][ch_]
        if not w_: return
        b_ = b''.join(struct.pack('<I', x_) for x_ in w_); del w_[:]
        while len(b_) >= 2:
            ln_ = (b_[0] << 8 | b_[1]) + 2; msg_ = b_[:ln_]; b_ = b_[(ln_ + 3) & ~3:]
            mlb['log'].append((n[0], 'out', ch_, msg_))
            if mlb['inic']: mlb['inic'](ch_, msg_)
    iq = {'q': [], 'out': 0, 'at': 0, 'ntf': False}              # the stand-in's messages go a few at a time (MIPS_INIC_WIN, default 1), the next when the firmware has acknowledged one: a burst overruns its buffers
    win_ = int(os.environ.get('MIPS_INIC_WIN', '1'))
    def inic_send(m_=None, first_=False):
        if m_ is not None: iq['q'].insert(0, m_) if first_ else iq['q'].append(m_)
        if iq['out'] and n[0] - iq['at'] > 4000000: iq['out'] = 0
        while iq['q'] and iq['out'] < win_: iq['out'] += 1; iq['at'] = n[0]; mlb_put(0xFF1FEC80, iq['q'].pop(0))
    def inic_emit(k_, v_):                                       # '<function>' = a property of the INIC; 'm<source>.<fblock>.<instance>.<function>.<operation>' = a MOST control message
        if k_ == 'p':                                            # 'p' = a whole port message (length, header, body) put on the packet receive channel as it is (developer probe of the asynchronous channel)
            mlb_put(0xFF1FECC0, v_); return
        if k_ in ('h', 'H'):                                     # 'h' = a batch of the head unit's packetizer (records, hmiemu/run/mhp_peer.py) sent over MOST High (MIPS_INIC_MHP); 'H': the connection ended (EndTx) after it
            if mhp: mhp.send_batch(v_, end=(k_ == 'H'))
            return
        if k_[0] == 'g':                                         # 'g<fblock>.<instance>.<function>.<operation>[.e][.p]' = one message over MOST High on a connection of its own (MIPS_INIC_MHP; .e: EndTx after it; .p: as one packet over several blocks; frames of MIPS_INIC_MHP_FS bytes, default 1006, priority MIPS_INIC_MHP_PRIO, default 2: above the batches' 1)
            q_ = k_[1:].split('.')
            if mhp: mhp.send_message(tuple(int(x_, 16) for x_ in q_[:4]), v_, end='e' in q_[4:], frame_size=int(os.environ.get('MIPS_INIC_MHP_FS', '1006')), prio=int(os.environ.get('MIPS_INIC_MHP_PRIO', '2')), packet='p' in q_[4:])
            return
        if k_[0] == 'm':
            src_, fb_, inst_, f_, op_ = [int(x_, 16) for x_ in k_[1:].split('.')]
            inic_send(bytes([(12 + len(v_)) >> 8, (12 + len(v_)) & 255, 7, 0x05, 0x01, 0x50, src_ >> 8, src_ & 255, fb_, inst_, f_ >> 4, (f_ & 15) << 4 | op_, len(v_) >> 8, len(v_) & 255]) + v_)
        else:
            f_ = int(k_, 16); INIC[f_] = v_
            inic_send(bytes([0, 6 + len(v_), 1, 0x15, f_ >> 4, (f_ & 15) << 4 | 0xC, len(v_) >> 8, len(v_) & 255]) + v_)
    NB = {3: b'\x0F\xFF', 4: b'\x00', 5: b'\x00', 7: b'\x00\x00'}
    NTF = '200=;503=00;502=00;506=00;50A=00FFFF00;30B=00;50E=00;50F=00;40E=000C0F0000;407=00;40F=00;m1.1.0.3.C=0FFF;m1.1.0.4.C=00;m1.1.0.5.C=00;m1.1.0.7.C=0000'   # what the INIC reports by itself once the application has left "protected" (the firmware waits for all of them before it attaches)
    INIC = {0x300: b'\x00', 0x200: bytes.fromhex('0000081050 0F03 01 011007 000000 000000 000000'), 0x30A: bytes(5), 0x510: bytes(2), 0x512: bytes(2), 0x304: b'\x00\x00\x01'}     # function: answer to "get". 300 = state towards the application (0 protected, 1 half, 2 attached); 200 = version (OS81050, firmware 1.16.7: the firmware's list of accepted ones is at 802F1A10)
    for kv_ in os.environ.get('MIPS_INIC_SET', '').split(','):
        if '=' in kv_: INIC[int(kv_.split('=')[0], 16)] = bytes.fromhex(kv_.split('=')[1])
    def inic(ch_, m_):                                           # a stand-in for the INIC behind the MediaLB link (MIPS_INIC=1)
        fph_ = m_[3]; fifo_, typ_ = (fph_ >> 3) & 7, (fph_ >> 1) & 3; rx_ = 0xFF1FEC80 if ch_ == 0xFF1FECA0 else 0xFF1FECC0
        if typ_ == 0: mlb_put(rx_, bytes([0, 3, 2, fifo_ << 3 | 2, int(os.environ.get('MIPS_INIC_SYNC', 'D0'), 16) if m_[4] & 0x80 else 0x40])); return      # command: C0 = synchronise (status: bit 7 + 10h), 02 = say the status again; bit 6 = room for a message
        if typ_ == 1: iq['out'] = 0; inic_send(); return          # the firmware's acknowledge: the next one may go
        if typ_ != 2: return
        mlb_put(rx_, bytes([0, 3, 2, fifo_ << 3 | 2, int(os.environ.get('MIPS_INIC_ACK', '44'), 16)]))                           # data: taken
        b_ = m_[3 + m_[2]:]
        if mhp and fifo_ == 1: mhp.on_out(bytes(m_))
        if most_live is not None and fifo_ == 0 and len(m_) >= 12 and m_[2] == 5 and m_[6] != 1:     # to another device (target, FBlock, instance, function, operation, data)
            most_live.sent('%x' % (m_[4] << 8 | m_[5]), '%x' % m_[6], '%x' % m_[7], '%x' % (m_[8] << 4 | m_[9] >> 4), '%x' % (m_[9] & 15), m_[12:12 + (m_[10] << 8 | m_[11])].hex())
        if fifo_ == 2 and len(b_) >= 4:                               # INIC control message: function (12 bits), operation (4), length (2 bytes), data
            fid_, op_ = b_[0] << 4 | b_[1] >> 4, b_[1] & 15; d_ = b_[4:]
            ans_ = INIC.get(fid_, b'\x00') if op_ == 1 else (d_ if op_ in (0, 2) else None)
            if op_ in (0, 2): INIC[fid_] = d_
            if op_ == 0 and not d_: return                              # a trigger (309 = the watchdog's)
            if fid_ == 0x202 and op_ == 2 and len(d_) == 2:              # the INIC's timer: its result after that many milliseconds (a millisecond = one system clock period here); a new one replaces the old
                iq['timer'] = (n[0] + max(1, d_[0] << 8 | d_[1]) * tickb, bytes([0, 8, 1, 0x15, 0x20, 0x2C, 0, 2]) + d_); return
            if fid_ == 0x300 and op_ == 0 and d_[:1] == b'\x02' and inic_rel:
                inic_at.extend((n[0] + b2_, k2_, v2_) for b2_, k2_, v2_ in inic_rel); inic_at.sort(key=lambda e_: e_[0]); del inic_rel[:]
            if fid_ == 0x300 and op_ == 0 and not iq['ntf']:            # the application leaves "protected": the notified properties follow
                iq['ntf'] = True
                for e_ in os.environ.get('MIPS_INIC_NTF', NTF).split(';'):
                    k_, v_ = e_.split('='); inic_emit(k_, bytes.fromhex(v_) if v_ else INIC[int(k_, 16)])
            if ans_ is None: mlb['log'].append((n[0], 'no answer for function %03X operation %X' % (fid_, op_), ch_, b''))
            if ans_ is not None: inic_send(bytes([0, 6 + len(ans_), 1, 0x15, fid_ >> 4, (fid_ & 15) << 4 | 0xC, len(ans_) >> 8, len(ans_) & 255]) + ans_)
        elif fifo_ == 0 and len(m_) >= 14 and m_[2] == 5 and m_[6] == 2 and m_[8] == 0xA0 and m_[9] == 0x11 and (m_[12], m_[13]) in inic_reg:     # a question to the network master's central registry (A01 get, FBlock and instance): MIPS_INIC_REG=<fblock>.<instance>[,...] lists what the asked device has
            inic_emit('m%X.2.0.A01.C' % (m_[4] << 8 | m_[5]), bytes([m_[4], m_[5], m_[12], m_[13]]))
        elif fifo_ == 0 and len(m_) >= 12 and m_[2] == 5 and (m_[6], m_[8] << 4 | m_[9] >> 4, m_[9] & 15) in inic_ans:     # MIPS_INIC_ANS=<fblock>.<function>.<operation>=<operation>:<hex>[,...]: what the asked device answers to a call
            op_, d_ = inic_ans[(m_[6], m_[8] << 4 | m_[9] >> 4, m_[9] & 15)]
            inic_emit('m%X.%X.%X.%X.%X' % (m_[4] << 8 | m_[5], m_[6], m_[7], m_[8] << 4 | m_[9] >> 4, op_), d_)
        elif fifo_ == 0 and len(m_) >= 12 and m_[4] == 1 and m_[5] == 0x10:      # a control message without a target: to the INIC's own NetBlock (3 node address, 4 group address, 5 able to wake, 7 retry parameters)
            fb_, inst_, fid_, op_ = m_[6], m_[7], m_[8] << 4 | m_[9] >> 4, m_[9] & 15
            if fb_ == 1 and op_ == 1: inic_emit('m1.1.%X.%X.C' % (inst_, fid_), NB.get(fid_, b'\x00'))
    inic_reg = {tuple(int(x_, 16) for x_ in e_.split('.')) for e_ in os.environ.get('MIPS_INIC_REG', '').split(',') if '.' in e_}
    inic_ans = {}
    for e_ in os.environ.get('MIPS_INIC_ANS', '').split(','):
        if '=' in e_: k_, v_ = e_.split('='); inic_ans[tuple(int(x_, 16) for x_ in k_.split('.'))] = (int(v_.split(':')[0], 16), bytes.fromhex(v_.split(':')[1]))
    if os.environ.get('MIPS_INIC'): mlb['inic'] = inic
    # MIPS_INIC_MHP=1: the stand-in is also the head unit's end of MOST High at 0x100 (hmiemu/run/mhp_peer.py, docs/families/bmw-6wb.md section 8.8): it opens
    # 82.00.300.0 to the cluster's packetizer for the 'h' batches of MIPS_INIC_AT, answers the cluster's back connection and acknowledges its blocks;
    # every MHP command and every record that comes back is noted in the MediaLB log (developer stand-in)
    mhp = None
    if os.environ.get('MIPS_INIC_MHP'):
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); import mhp_peer
        def mhp_emit(pm_): inic_at.append((n[0] + 20000, 'p', pm_)); inic_at.sort(key=lambda e_: e_[0])
        mhp = mhp_peer.MhpPeer(mhp_emit, lambda t_: mlb['log'].append((n[0], t_, 0xFF1FECC0, b'')), frame_size=int(os.environ.get('MIPS_INIC_MHP_BFS', '200')))     # MIPS_INIC_MHP_BFS: the batches' frame size
    # MIPS_INIC_AT=<block>:<function>=<hex>[;...]: the stand-in reports a property at that block (503=03 network on, 506=01 locked ...);
    # <block>:m<source>.<fblock>.<instance>.<function>.<operation>=<hex> delivers a MOST control message from the network
    inic_at = []; inic_rel = []
    for e_ in os.environ.get('MIPS_INIC_AT', '').split(';'):
        if ':' in e_: b_, r_ = e_.split(':', 1); k_, v_ = r_.split('='); (inic_rel if b_[0] == '+' else inic_at).append((int(b_), k_, bytes.fromhex(v_)))      # +<blocks>: counted from the moment the firmware attaches (300 set to 2)
    inic_at.sort(key=lambda e_: e_[0])
    # MIPS_INIC_LIVE=<prefix>: the run's MOST port (hmiemu/run/livefile.py): control messages from the network, delivered once the firmware has
    # attached (INIC function 300 = 2), one at a time through the stand-in's window; the firmware's own control messages to other devices go out
    most_live = None
    if os.environ.get('MIPS_INIC_LIVE'):
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); import livefile
        most_live = livefile.LiveFile(os.environ['MIPS_INIC_LIVE'], 64)
    def most_live_poll():
        if INIC.get(0x300, b'')[:1] != b'\x02' or iq['q']: return
        w_ = most_live.next()
        m_ = livefile.most_msg(w_) if w_ else None
        if m_: inic_emit('m%X.%X.%X.%X.%X' % m_[:5], m_[5])
    def inic_poll():
        while inic_at and n[0] >= inic_at[0][0]:
            _b, k_, v_ = inic_at.pop(0)
            inic_emit(k_, v_)
    dma = []                                                   # DMA controller FF1FD000 + 40h * (8 * unit + channel): +08 source, +10 destination, +18 count (bytes, 26 bits), +31 bit 0 start, +38 bit 5 done; source 22h + 4 * unit + channel
    VS = {0xFF1F0140: 15, 0xFF0F0140: 122}; vs = {}             # the two display controllers' vertical sync: register, interrupt source (vectors 57, C2)
    def best():
        c = [x for x in irq['pend'] if level(x) & 7]
        return max(c, key=lambda x: (level(x) & 7, -x)) if c else None
    # Display controller 0's check unit ("APC", the gear indicator's safety check): +303 bit 7 = enabled, +308.. its rectangle, +310 the
    # result (22 bits), +144 bit 0 = interrupt enabled, bit 4 = measured (written 1 = taken); interrupt source 6 (vector 138), once a frame.
    # The result's rule is not known: 0 is given while the gear layer (the controller's second window) is empty and 1D8 otherwise, the two
    # values the function processor's table has for "nothing" and for the empty box; MIPS_APC=<hex> fixes it.
    apc = [False, 0, None, set()]
    def cap_read(ad, size):
        if ad == 0xFF1F0144: return (regs.get(ad, 0) & ~0x10) | (0x10 if apc[0] else 0)
        if ad == 0xFF1F0310:
            if 'MIPS_APC' in os.environ: return int(os.environ['MIPS_APC'], 16)
            try:
                s2_ = regs.get(0xFF1F00C0, 0); px_ = vm_get(regs[0xFF1F0030], regs.get(0xFF1F0070, s2_ >> 16), s2_ >> 16, s2_ & 0xFFFF)
                k_ = hash(px_.tobytes())
                if frames_dir and px_.any() and k_ not in apc[3] and len(apc[3]) < 8:      # each new picture of the gear layer is kept
                    apc[3].add(k_)
                    try: png('%s/gearlayer_%d.png' % (frames_dir, len(apc[3])), px_)
                    except Exception as e_: events.append('gear layer picture not saved: %r' % (e_,))
                apc[2] = px_; return 0x1D8 if (px_ & 0xFFFFFF00).any() else 0
            except (UcError, KeyError, ValueError): return 0
        if 0xFF1FD800 <= ad < 0xFF1FDCA0 and (can['msgs'] or can_live is not None):
            v_ = can_read(ad)
            if v_ is not None: return v_
        if ad == 0xFF1FD500 + icoff: irq['serving'] = best(); return (irq['serving'] or 0) << 2
        if ad in VS: return (regs.get(ad, 0) & ~0x40) | (0x40 if vs.get(ad) else 0)     # display controller: +140 bit 2 = vertical sync interrupt enabled, bit 6 = it happened (written 1 = taken)
        if ad == 0xFF1FC018: return 0 if gab[0] is not None else 0x08         # graphics accelerator: status, bit 3 = list finished (a list takes --ga-time blocks; +28 bit 3 enables its interrupt, source 17, +20 acknowledges)
        if ad == 0xFF1FC000: return regs.get(ad, 0) & ~1                   # graphics accelerator control: the reset bit clears itself
        if ad & 0xFF0FFFFF == 0xFF0F0300: return regs.get(ad, 0) | 0x80           # graphics block (one per FFxF0000): +300 bit 7 = "done" after the start bit at +303
        if ad == 0xFF1FE828: return 0x80000                                # link serial block: ready
        if ad == 0xFF1FE840: return len(ipc['rx']) & 0x1F                  # ... bytes in its receive FIFO
        if ad == 0xFF1FE830: return ipc['rx'].pop(0) if ipc['rx'] else 0   # ... data
        if ad == 0xFF1FCA38: return regs.get(0xFF1FCA18, 0) if ipc['clk_done'] else 0      # link clock timer: count
        if ad == SRQREG: return (regs.get(ad, 0) & ~(1 << SRQBIT)) | ((1 << SRQBIT) if ipc['srq'] else 0)   # request line from the function processor (FF1FF83A bit 5)
        if ad == 0xFF1FCB78: return (n[0] * 16 // speed) & 0xFFFFFFFF              # a free-running counter the application measures time with
        if 0xFF1FEC00 <= ad < 0xFF1FED00:
            if ad == 0xFF1FEC00: return regs.get(ad, 0) | 0x4000000
            if ad == 0xFF1FEC60: return 0
            if ad - 8 in mlb['rx']: q_ = mlb['rx'][ad - 8]; return (0x200 if q_[0][1] else 0) if q_ else 0x80000000
            if ad - 0x10 in mlb['rx']: q_ = mlb['rx'][ad - 0x10]; return q_.pop(0)[0] if q_ else 0
            if ad - 8 in mlb['tx']: return 0
        for b_ in sio_out:
            if ad == b_ + 0x10:                                           # status: bit 8 room in the transmit FIFO, bit 14 nothing received, bit 7 + count: received
                v_ = 0x100 if (b_, 'room') not in irq['sio_at'] else 0
                return v_ | (0x81 if rxq.get(b_) else 0x4000)
            if ad == b_ + 0x40:                                           # receive FIFO
                v_ = rxq[b_].pop(0) if rxq.get(b_) else 0; sio_update(b_); return v_
            if ad == b_ + 0x18: return 0x06                                                  # line status: transmitter ready
        return None
    def cap_write(ad, size, value):
        if ad == 0xFF1F0144 and value & 0x10: apc[0] = False; irq['pend'].discard(6)
        if ad == 0xFF1FDC30: can['rmp'] &= ~value
        if ad == 0xFF1FDC88 and can['flags']:
            can['flags'] &= ~value
            if not can['flags']: irq['pend'].discard(49)
        if ad - 0x18 in mlb['tx']: mlb['tx'][ad - 0x18].append(value & 0xFFFFFFFF)
        elif ad in mlb['tx'] and value & 0x80000: mlb_sent(ad)
        if ad == 0xFF1FD508 + icoff and (value >> 2) in irq['pend']: irq['pend'].discard(value >> 2)
        if ad in VS and value & 0x40: vs[ad] = False; irq['pend'].discard(VS[ad])
        if 0xFF1FD000 <= ad < 0xFF1FD400 and ad & 0x3F == 0x31 and size == 1 and value & 1:      # DMA controller: a channel started
            b_ = ad - 0x31; ix_ = (b_ - 0xFF1FD000) >> 6; sa_ = regs.get(b_ + 8, 0) & 0x1FFFFFFF; da_ = regs.get(b_ + 0x10, 0) & 0x1FFFFFFF; ln_ = regs.get(b_ + 0x18, 0) & 0x3FFFFFF
            try:
                d_ = bytes(uc.mem_read(sa_, ln_))
                for pg_ in range(da_ & ~0xFFF, da_ + ln_, 0x1000):
                    try: uc.mem_map(pg_, 0x1000)
                    except UcError: pass
                uc.mem_write(da_, d_); ok_ = ''
            except UcError as e_: ok_ = ' (failed: %s)' % e_
            dma.append((n[0], sa_, da_, ln_, ok_)); regs[b_ + 0x38] = regs.get(b_ + 0x38, 0) | 0x20; regs[ad] = value & ~1
            irq['pend'].add(0x22 + (ix_ >> 3) * 4 + (ix_ & 7))
        elif ad == 0xFF1FCD88: irq['pend'].discard(5)
        if ad in (RQLVL, 0xFF1FD508 + icoff) : irq['pend'].discard(RQSRC)       # the request line's edge is taken when its level byte is rewritten or the edge cleared
        if ad == 0xFF1FE830:                                           # link serial block: a byte goes out, one comes back (full duplex)
            ipc['tx'].append(value & 0xFF); ipc['rx'].append(ipc['miso'].pop(0) if ipc['miso'] else 0xFF)
            if not ipc['blk'] or ipc['blk'][-1][0] != ipc['scs_n']: ipc['blk'].append([ipc['scs_n'], n[0], bytearray(), bytearray()])
            ipc['blk'][-1][2].append(value & 0xFF); ipc['blk'][-1][3].append(ipc['rx'][-1])
            if not ipc['bursts'] or n[0] - ipc['bursts'][-1][1] > 40: ipc['bursts'].append([n[0], n[0], bytearray()])
            ipc['bursts'][-1][1] = n[0]; ipc['bursts'][-1][2].append(value & 0xFF)
            if isock is not None: isock['out'] = isock.get('out', bytearray()); isock['out'].append(value & 0xFF)
        elif ad == 0xFF1FF840:                                         # select line to the function processor (FF1FF842 bit 3)
            v_ = bool(value & (1 << SELBIT))
            if v_ != ipc['scs']:
                ipc['scs'] = v_; ipc['scs_n'] += 1; ipc['ev'].append((n[0], 'select %d' % v_))
                if isock is not None:
                    if isock['from'] is None: isock['from'] = n[0]
                    if isock.get('out'): isock['q'] += b'D' + struct.pack('>H', len(isock['out'])) + bytes(isock['out']); del isock['out'][:]   # keep the order: bytes written before the line changed go first
                    isock['q'] += b'L' + bytes([1 if v_ else 0])
                if ipc_auto: ipc['srq_at'] = (n[0] + 200, v_)             # --ipc-auto-srq: a stand-in for the other side answers each change of the select line on the request line
        elif ad == 0xFF1FCA00:                                         # link clock timer: started (one shot, source 21) or stopped
            if value: ipc['clk_at'] = n[0] + max(int(regs.get(0xFF1FCA18, 0) * clk_scale), 50); ipc['clk_done'] = False
            else: ipc['clk_at'] = None; irq['pend'].discard(21)
        if ad == 0xFF006070:                                          # drawing engine: interrupt enables; bit 2 = the event its routine at 80198A68 waits for
            if value & 4: irq['pend'].add(121)
            else: irq['pend'].discard(121)
        elif ad == 0xFF006040: irq['pend'].discard(121)              # ... acknowledged
        if ad == 0xFF1FC020: irq['pend'].discard(17)
        if ad == 0xFF1FC008 and ga_time: gab[0] = n[0] + ga_time; idle[3] = 0
        if ad == 0xFF1FC008 or ad == 0xFF1FC010:
            galog.append((n[0], ad & 0xFF, value & 0xFFFFFFFF))
            if ad == 0xFF1FC008 and frames_dir: ga_run(phys(value | 0x80000000) if value < 0x20000000 else phys(value))
            if ad == 0xFF1FC008 and ga_file[0] is not None:
                la_ = phys(value | 0x80000000) if value < 0x20000000 else phys(value); mem_ = b''
                try:
                    while len(mem_) < 0x100000:                           # the whole list: 8-byte entries from address + 4, up to the end entry (operation 01FF)
                        c_ = bytes(uc.mem_read(la_ + len(mem_), 0x400)); mem_ += c_
                        if any(c_[o_ + 2:o_ + 4] == b'\xff\x01' for o_ in range(4 if len(mem_) == 0x400 else (4 - (len(mem_) - 0x400)) % 8, 0x400 - 3, 8)): break
                except UcError: pass
                ga_file[0].write(struct.pack('<3I', n[0] & 0xFFFFFFFF, value & 0xFFFFFFFF, len(mem_)) + mem_); ga_file[0].flush()
        for k_, b_ in enumerate(sio_out):
            if ad == b_ + 0x38: sio_out[b_].append(value & 0xFF)
            if ad == b_ + 0x10 and not value & 0x100: irq['sio_at'][(b_, 'room')] = n[0] + 300     # the routine took "room": it comes back a little later
            if b_ <= ad < b_ + 0x48: sio_update(b_)
    SIO_SRC = {0xFF1FE900: 0x3C, 0xFF1FEA00: 0x3F}
    ipc = {'tx': bytearray(), 'rx': [], 'miso': [], 'blk': [], 'scs': False, 'scs_n': 0, 'srq': False, 'clk_at': None, 'clk_done': False, 'ev': [], 'bursts': [], 'edges': [], 'srq_seen': False, 'edge_at': 0}
    rxq = {}
    def sio_update(b_):
        if b_ not in SIO_SRC: return
        src = SIO_SRC[b_] + siotx
        if regs.get(b_ + 0x08, 0) & 0x2000 and (b_, 'room') not in irq['sio_at']: irq['pend'].add(src)
        else: irq['pend'].discard(src)
        if rxq.get(b_) and regs.get(b_ + 0x08, 0) & 0x1000: irq['pend'].add(SIO_SRC[b_] + siorx)
        else: irq['pend'].discard(SIO_SRC[b_] + siorx)
    ipc_lag = int(os.environ.get('MIPS_IPC_LAG', '0'))
    def ipc_sync():
        if 'c' not in isock:
            import socket, time
            for _ in range(3000):
                try: isock['c'] = socket.create_connection(('127.0.0.1', isock['port'])); break
                except OSError: time.sleep(0.2)
            isock['c'].setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1); isock['f'] = isock['c'].makefile('rb'); isock['n0'] = n[0]
        ms = (n[0] - isock['n0']) // isock['bpm']
        if ms == isock['ms']: return
        isock['ms'] = ms
        try:
            if isock.get('out'): isock['q'] += b'D' + struct.pack('>H', len(isock['out'])) + bytes(isock['out']); del isock['out'][:]      # what was written since the last step, as one chunk
            isock['c'].sendall(bytes(isock['q']) + b'T' + struct.pack('>I', ms)); del isock['q'][:]
            while isock['peer'] < ms - ipc_lag:                      # MIPS_IPC_LAG steps of slack: what the other side did in its step s is taken here at step s + lag, so neither waits for the other at every step
                t = isock['f'].read(1)
                if not t: raise OSError('closed')
                if t == b'T': isock['peer'] = struct.unpack('>I', isock['f'].read(4))[0]
                elif t == b'L':
                    lv = isock['f'].read(1)[0] != 0
                    if lv != ipc['srq_seen']: ipc['srq_seen'] = lv; ipc['edges'].append((lv, n[0]))      # held until the chunk it stands for is here (see cap_poll)
                    if not lv and not ipc['scs'] and ipc['miso']: ipc['ev'].append((n[0], 'dropped %d stale bytes' % len(ipc['miso']))); del ipc['miso'][:]   # the request taken back after a cycle was given up: its chunk is gone from the other side's FIFO too (a chunk loaded ahead of the select, with the request up, stays)
                else:
                    d_ = isock['f'].read(struct.unpack('>H', isock['f'].read(2))[0]); ipc['miso'] += list(d_); ipc['in'] = ipc.get('in', 0) + 1
                    if len(ipc['ev']) < 20000: ipc['ev'].append((n[0], 'block in ' + d_.hex(' ')))
        except OSError: isock['peer'] = 1 << 40
    # CAN controller FF1FD800 (the chip's own, used by the graphics unit for the gear message and the engine speed, apart from the function
    # processor's CAN): 32 mailboxes of 20h (+00 identifier, standard id in bits 18..28, written as 16 bits at +02; +08 length; +0A time stamp; +10 / +18 data),
    # +430 message pending and +488 receive interrupt flags (a 1 written clears), source 49 (vector 1E4).
    # MIPS_CAN_FILE=<file>: lines "<id>=<hex data>/<period>[+<offset>][!a<byte>][!k<hex data id>]" as HudRun takes them (times in the
    # function processor's ticks, 5 of them a block); a message goes to the mailbox the firmware set up with that identifier
    can = {'msgs': [], 'mb': {}, 'flags': 0, 'rmp': 0, 'n': collections.Counter(), 'none': set()}
    CANB = 0xFF1FD800; crc_t = []
    for i_ in range(256):
        c_ = i_
        for _ in range(8): c_ = ((c_ << 1) ^ 0x1D) & 0xFF if c_ & 0x80 else (c_ << 1) & 0xFF
        crc_t.append(c_)
    if os.environ.get('MIPS_CAN_FILE'):
        for ln_ in open(os.environ['MIPS_CAN_FILE']):
            ln_ = ln_.split('#')[0].strip()
            if '=' not in ln_ or '/' not in ln_: continue
            id_, r_ = ln_.split('=', 1); q_ = r_.split('!'); d_, t_ = q_[0].split('/'); per_, _, off_ = t_.partition('+')
            m_ = {'id': int(id_, 16), 'd': bytearray.fromhex(d_), 'per': max(1, int(per_) // 5), 'at': int(off_ or 0) // 5, 'a': None, 'k': None, 'cnt': 0}
            for o_ in q_[1:]:
                if o_[0] == 'a': m_['a'] = int(o_[1:])
                elif o_[0] == 'k': m_['k'] = int(o_[1:], 16)
            can['msgs'].append(m_)
    def can_poll():
        for m_ in can['msgs']:
            if n[0] < m_['at'] or not regs.get(CANB + 0x490): continue          # (not before the driver has enabled its mailbox interrupts)
            m_['at'] = max(m_['at'] + m_['per'], n[0] + m_['per'] // 2)
            box_ = next((b_ for b_ in range(31, -1, -1) if regs.get(CANB + 0x20 * b_ + 2, 0) and (regs.get(CANB + 0x20 * b_ + 2, 0) >> 2) & 0x7FF == m_['id'] and regs.get(CANB + 0x400, 0) >> b_ & 1), None)
            if box_ is None: can['none'].add(m_['id']); continue
            d_ = bytearray(m_['d'])
            if m_['a'] is not None: d_[m_['a']] = (d_[m_['a']] & 0xF0) | m_['cnt']; m_['cnt'] = (m_['cnt'] + 1) % 15
            if m_['k'] is not None:
                c_ = crc_t[crc_t[m_['k'] & 0xFF] ^ (m_['k'] >> 8)]
                for x_ in d_[1:]: c_ = crc_t[c_ ^ x_]
                d_[0] = c_
            can['mb'][box_] = (m_['id'], bytes(d_)); can['flags'] |= 1 << box_; can['rmp'] |= 1 << box_; can['n'][m_['id']] += 1; irq['pend'].add(49)
    # MIPS_CAN_LIVE=<prefix>: the run's CAN port (hmiemu/run/livefile.py): frames as they come, one at a time; those for which the firmware set
    # up no mailbox are for the function processor (both read the same bus) and are dropped here
    can_live = None
    if os.environ.get('MIPS_CAN_LIVE'):
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); import livefile
        can_live = livefile.LiveFile(os.environ['MIPS_CAN_LIVE'], 64)
    def can_live_poll():
        if not regs.get(CANB + 0x490): can_live.lines(); return          # (frames before the driver has enabled its mailbox interrupts are lost, as on the bus)
        w_ = can_live.next()
        f_ = livefile.can_frame(w_) if w_ else None
        if not f_: return
        id_, d_ = f_
        box_ = next((b_ for b_ in range(31, -1, -1) if regs.get(CANB + 0x20 * b_ + 2, 0) and (regs.get(CANB + 0x20 * b_ + 2, 0) >> 2) & 0x7FF == id_ and regs.get(CANB + 0x400, 0) >> b_ & 1), None)
        if box_ is None: return
        can['mb'][box_] = (id_, d_); can['flags'] |= 1 << box_; can['rmp'] |= 1 << box_; can['n'][id_] += 1; irq['pend'].add(49)
    def can_read(ad):
        o_ = ad - CANB
        if o_ == 0x488: return can['flags']
        if o_ == 0x430: return can['rmp']
        if o_ < 0x400 and (o_ >> 5) in can['mb']:
            id_, d_ = can['mb'][o_ >> 5]; f_ = o_ & 0x1F; d8_ = d_ + bytes(8 - len(d_))
            if f_ == 0: return id_ << 18
            if f_ == 2: return (id_ << 2) & 0xFFFF
            if f_ == 8: return len(d_)
            if f_ == 0x10: return int.from_bytes(d8_[:4], os.environ.get('MIPS_CAN_ORDER', 'little'))
            if f_ == 0x18: return int.from_bytes(d8_[4:], os.environ.get('MIPS_CAN_ORDER', 'little'))
        return None
    def cap_poll():
        if frames_ms and frames_dir:                                # --frames-ms: a picture by the clock
            fsave['k'] += 1
            if not fsave['k'] & 255:
                import time as time_
                if time_.time() - fsave['t'] >= frames_ms / 1000.0: fsave['t'] = time_.time(); fsave['n'] += 1; ga_save('%06d' % fsave['n'])
        if gab[0] is not None and n[0] >= gab[0]:
            gab[0] = None
            if regs.get(0xFF1FC028, 0) & 8: irq['pend'].add(17)
        if inic_at: inic_poll()
        if can['msgs']: can_poll()
        if can_live is not None: can_live_poll()
        if most_live is not None: most_live_poll()
        if iq.get('timer') and n[0] >= iq['timer'][0]: inic_send(iq['timer'][1]); iq['timer'] = None
        if iq['q']: inic_send()
        if isock is not None and isock['from'] is not None and n[0] >= isock['from']: ipc_sync()
        # edges of the request line, one at a time and in the order sent: the other side loads a chunk before the edge that announces
        # it, and the bridge keeps that order, so the chunk is already here when its edge is; the edge after the acknowledge has none.
        if ipc['edges'] and RQSRC not in irq['pend'] and n[0] - ipc['edge_at'] > 300 * speed :
            lv_, _t = ipc['edges'].pop(0); ipc['srq'] = lv_; ipc['edge_at'] = n[0]
            md_ = regs.get(RQLVL, 0) & 0x60                          # the source's detection mode: 60 = rising edge, 40 = falling edge (the routine swaps them at every interrupt)
            hit_ = md_ == (0x60 if lv_ else 0x40)
            if hit_: irq['pend'].add(RQSRC)
            if len(ipc['ev']) < 20000: ipc['ev'].append((n[0], 'request %d%s (%d bytes waiting)' % (lv_, '' if hit_ else ', not the edge waited for', len(ipc['miso']))))
        if ipc.get('srq_at') and n[0] >= ipc['srq_at'][0]: ipc['srq'] = ipc['srq_at'][1]; ipc['srq_at'] = None; irq['pend'].add(RQSRC); ipc['ev'].append((n[0], 'request %d' % ipc['srq']))
        if ipc['clk_at'] is not None and n[0] >= ipc['clk_at']: ipc['clk_at'] = None; ipc['clk_done'] = True; irq['pend'].add(21)
        for q_ in sio_in:
            if q_[2] and n[0] >= q_[1]:
                b_ = list(SIO_SRC)[q_[0]]; rxq.setdefault(b_, []).append(q_[2].pop(0)); q_[1] = n[0] + 2000; sio_update(b_)
        if n[0] >= irq.get('vs_at', 0):                                # a frame of the two displays (60 a second, like the system timer here)
            irq['vs_at'] = n[0] + tickb
            for ad_, src_ in VS.items():
                if regs.get(ad_, 0) & 4: vs[ad_] = True; irq['pend'].add(src_); irq['vsyncs'] = irq.get('vsyncs', 0) + 1
                if ad_ == 0xFF1F0140 and regs.get(0xFF1F0303, 0) & 0x80 and regs.get(0xFF1F0144, 0) & 1 and not os.environ.get('MIPS_NO_APC'): apc[0] = True; apc[1] += 1; irq['pend'].add(6)     # the check unit has measured its area
        ctl = regs.get(0xFF1FCD80, 0)
        if ctl & 0x80000000:
            if irq['next_tick'] is None: irq['next_tick'] = n[0] + auxb
            elif n[0] >= irq['next_tick']: irq['next_tick'] = max(n[0], irq['next_tick'] + auxb - 64); irq['pend'].add(5)
        else: irq['next_tick'] = None
        for key in [k_ for k_, at in irq['sio_at'].items() if n[0] >= at]: del irq['sio_at'][key]; sio_update(key[0])
        return best() is not None
    if cap:
        _r, _w = io_read, io_write
        def io_read(uc, off, size, base):
            v = cap_read(base + off, size)
            if v is None: return _r(uc, off, size, base)
            p_ = pages.setdefault((base + off) & ~0xFFF, [0, 0]); p_[0] += 1; return v
        def io_write(uc, off, size, value, base):
            _w(uc, off, size, value, base); cap_write(base + off, size, value)
        pass
    for b, s in ios: uc.mmio_map(b, s, io_read, b, io_write, b)
    uc.mem_map(0xFFFFF000, 0x1000)                             # the cause cell's page
    def on_invalid(uc, access, addr, size, value, _):
        if len(events) < 60: events.append('unmapped access type %d at %X (size %d), pc %08X: mapped as memory' % (access, addr, size, pc32()))
        try: uc.mem_map(addr & ~0xFFF, 0x1000)
        except UcError as e: events.append('could not map %X: %s' % (addr, e)); return False
        return True
    uc.hook_add(UC_HOOK_MEM_INVALID, on_invalid)
    ring = collections.deque(maxlen=64)
    longs = {}; todo = []; patched = [0]; cnt = [0]; skip = [0]; wdone = set(); inj = collections.deque(maxlen=6)
    def rd_str(va):
        try: b = bytes(uc.mem_read(phys(va), 48)); return b.split(b'\0')[0].decode('latin1')
        except UcError: return '?'
    def rd_mem(q_):                                             # --log-call <address>:m<hex address>,<hex length>[,v1|a0|a1]: those bytes of memory (with a register: the address is added to it)
        try:
            q_ = q_.split(','); ad_ = int(q_[0], 16) + (uc.reg_read({'v1': UC_MIPS_REG_V1, 'a0': UC_MIPS_REG_A0, 'a1': UC_MIPS_REG_A1}[q_[2]]) & 0xFFFFFFFF if len(q_) > 2 else 0)
            return bytes(uc.mem_read(phys(ad_ & 0xFFFFFFFF), int(q_[1], 16))).hex(' ', 4)
        except UcError: return '?'
    def rd_arg6(sp_):                                           # --log-call <address>:x: the bytes a fifth and sixth argument (length at sp + 20h, pointer at sp + 28h) point to
        try:
            ln_, p_ = struct.unpack('<I', bytes(uc.mem_read(phys(sp_ + 0x20), 4)))[0], struct.unpack('<I', bytes(uc.mem_read(phys(sp_ + 0x28), 4)))[0]
            return bytes(uc.mem_read(phys(p_), min(ln_, 40))).hex()
        except (UcError, struct.error): return '?'
    prog = int(os.environ.get('MIPS_PROGRESS', '0')); prog_fine = int(os.environ.get('MIPS_PROGRESS_FROM', str(1 << 62)))   # MIPS_PROGRESS=<n>: a line on stderr every n blocks (and every block from MIPS_PROGRESS_FROM): what was running when the emulator itself dies
    def special(uc, a32, late=None):                             # what single addresses ask for; late: None = all of it, False = the notes only, True = the stops only
        if late is not True:
            if a32 in wf and a32 not in wdone:
                wdone.add(a32); sp_ = phys(uc.reg_read(UC_MIPS_REG_SP))
                def on_w(uc, access, addr, size, value, _):
                    if len(clog) < 400: clog.append('block %d: write %X (size %d) = %X at pc %08X (blocks %s)' % (n[0], addr, size, value & 0xFFFFFFFFFFFFFFFF, pc32(), ' '.join('%08X' % x for x in list(ring)[-3:])))
                uc.hook_add(UC_HOOK_MEM_WRITE, on_w, begin=sp_ - wf[a32], end=sp_ - 1)
                clog.append('block %d: watching %X..%X (frame of %08X)' % (n[0], sp_ - wf[a32], sp_ - 1, a32))
            if mep_at and a32 == mep_at[0]: mep_flush()
            for ad_, v_ in pokes.get(a32, ()): uc.mem_write(phys(ad_), v_)
            if a32 in calls and len(clog) < int(os.environ.get('MIPS_CLOG', '400')) and n[0] >= clog_from:
                r = [uc.reg_read(x) & 0xFFFFFFFF for x in (UC_MIPS_REG_A0, UC_MIPS_REG_A1, UC_MIPS_REG_A2, UC_MIPS_REG_A3)]
                clog.append('block %d: %08X%s(%s) from %08X' % (n[0], a32, sym(a32), ('"%s", ' % rd_str(r[0]) if calls[a32] == 's' else '') + ', '.join('%X' % x for x in r) + (': ' + rd_arg6(uc.reg_read(UC_MIPS_REG_SP) & 0xFFFFFFFF) if calls[a32] == 'x' else '') + (' [%s]' % rd_mem(calls[a32][1:]) if calls[a32][:1] == 'm' else ''), uc.reg_read(UC_MIPS_REG_RA) & 0xFFFFFFFF) + ' v0 %X v1 %X' % (uc.reg_read(UC_MIPS_REG_V0) & 0xFFFFFFFF, uc.reg_read(UC_MIPS_REG_V1) & 0xFFFFFFFF) + ' sp %08X; blocks before: ' % (uc.reg_read(UC_MIPS_REG_SP) & 0xFFFFFFFF) + ' '.join('%08X' % x for x in list(ring)[-5:-1]))
        if late is False: return False
        if a32 in tlb_after and cap:
            if skip[0]: skip[0] = 0                               # back from the stub: go on
            else: skip[0] = 1; todo.append(('tlb', 0)); uc.emu_stop(); return True
        if a32 in callat and a32 not in callat_done and not late is False: callat_done.add(a32); todo.append(('call', callat[a32])); uc.emu_stop(); return True
        if a32 in rets: todo.append(('ret', rets[a32])); uc.emu_stop(); return True
        return False
    def on_block(uc, addr, size, _):
        n[0] += 1; a32 = addr & 0xFFFFFFFF; hot[a32 & 0xFFFFF000] += 1; ring.append(a32)
        # Idle skipping: a short loop (up to 8 blocks) that comes back to the same block with every register as it was is waiting for an
        # interrupt (a task spinning on a counter, the kernel with nothing to run): nothing happens until the next event, so go there.
        if a32 == idle[0]:
            if n[0] - idle[4] <= idle_len:
                idle[1] += 1
                if idle[1] == 16 or (idle[1] > 16 and a32 not in idle_ok):
                    r_ = [uc.reg_read(x_) for x_ in IDLE_REGS]
                    if idle[1] > 16 and r_ == idle_reg[0] and a32 not in idle_not: idle_ok.add(a32)
                    elif idle[1] > 17: idle[1] = -1000000
                    idle_reg[0] = r_
                if idle[1] >= 17 and idle_skip and cap and a32 in idle_ok:
                    t_ = min(irq.get('cpu_tick') or n[0], irq['next_tick'] or n[0], irq.get('vs_at') or n[0], (isock['n0'] + (isock['ms'] + 1) * isock['bpm']) if isock is not None and 'n0' in isock else n[0] + 100000)
                    if ipc['clk_at'] is not None: t_ = min(t_, ipc['clk_at'])
                    if gab[0] is not None: t_ = min(t_, gab[0])
                    if t_ > n[0] + 8: idle[2] += t_ - n[0] - 1; hot[0] += t_ - n[0] - 1; n[0] = t_ - 1; idle[3] = 0
            else: idle[1] = 0
            idle[4] = n[0]
        elif n[0] - idle[4] > idle_len: idle[0] = a32; idle[1] = 0; idle[4] = n[0]
        if not (a32 + size) & 0xFFF and size >= 64 and long_run(a32): todo.append(('interp', 0)); uc.emu_stop(); return
        if prog and (n[0] % prog == 0 or n[0] >= prog_fine): sys.stderr.write('block %d at %08X size %d\n' % (n[0], a32, size)); sys.stderr.flush()
        special(uc, a32, False)
        if cap and n[0] >= idle[3] and a32 & 0xFFF:              # (not at the first word of a page, see on_block_fast)
            idle[3] = n[0] + 64
            if fake and not patched[0] and a32 >= 0x80001000 and a32 < 0x9B000000: todo.append(('patch', 0)); uc.emu_stop(); return
            dev = cap_poll(); st_ = uc.reg_read(UC_MIPS_REG_CP0_STATUS)
            if irq.get('cell_until') is not None and n[0] >= irq['cell_until']: irq['cell_until'] = None; uc.mem_write(CELL, b'\0\0\0\0')
            if st_ & 1 and not st_ & 6 and a32 not in rets:
                bits = (0x400 if dev and st_ & 0x400 else 0)
                if st_ & 0x8000 and n[0] >= irq.get('cpu_tick', 0): bits |= 0x8000; irq['cpu_tick'] = n[0] + tickb     # the processor's own timer (IP7): the VxWorks system clock here
                if bits: todo.append(('irq', bits)); uc.emu_stop(); return
        if special(uc, a32, True): return
        if n[0] >= steps: todo.append(('end', 0)); uc.emu_stop()
    # Long branch-free runs. Unicorn dies (a null pointer in its translator) on a run of several hundred instructions without a branch
    # (the 6WB's ArhHw_FillConfiguration has 752: constants built with lui/ori/dsll). A block that ends at a page boundary and belongs
    # to such a run is carried out here instead, instruction by instruction, up to the first branch; anything not known here ends it.
    BR = {1, 2, 3, 4, 5, 6, 7, 16, 17, 18, 19, 20, 21, 22, 23}
    def run_len(a_):
        k_ = 0
        try:
            while k_ < 2000:
                w_ = struct.unpack('<I', bytes(uc.mem_read(phys(a_ + 4 * k_), 4)))[0]
                if (w_ >> 26) in BR or (w_ >> 26 == 0 and (w_ & 0x3F) in (8, 9, 12, 13)): break
                k_ += 1
        except UcError: pass
        return k_
    def long_run(a_):
        if a_ not in longs: longs[a_] = run_len(a_) >= 300 and any(uc.mem_read(phys(a_ + 4 * x_), 4) != b'\0\0\0\0' for x_ in range(0, 300, 7))
        return longs[a_]
    M64 = 0xFFFFFFFFFFFFFFFF
    def s32(v_): v_ &= 0xFFFFFFFF; return v_ | 0xFFFFFFFF00000000 if v_ & 0x80000000 else v_
    def sg(v_, b_): return v_ - (1 << b_) if v_ >> (b_ - 1) & 1 else v_
    def interp(pc_):
        g = [uc.reg_read(UC_MIPS_REG_0 + i_) & M64 for i_ in range(32)]; a_ = pc_ & 0xFFFFFFFF; k_ = 0
        def mem(ad_, n_):
            ad_ &= 0xFFFFFFFF
            if ad_ >= 0xFF000000 and use_exits: return ad_                         # the chip's registers (mmio regions of the runner): reads and writes reach its device models
            if ad_ >= 0xFF000000 or ad_ < 0x80000000: raise KeyError
            return phys(ad_)
        try:
            while k_ < 3000:                                         # (bounded: a wild jump into empty memory is one endless run of no-operations)
                w_ = struct.unpack('<I', bytes(uc.mem_read(phys(a_), 4)))[0]; op = w_ >> 26; rs = w_ >> 21 & 31; rt = w_ >> 16 & 31; rd = w_ >> 11 & 31; sa = w_ >> 6 & 31; fn = w_ & 63
                im = w_ & 0xFFFF; si = sg(im, 16); r = None; dst = rt
                if op == 0:
                    dst = rd; x, y = g[rs], g[rt]
                    if fn == 0: r = s32(y << sa)
                    elif fn == 2 and rs == 0: r = s32((y & 0xFFFFFFFF) >> sa)
                    elif fn == 3: r = s32(sg(y & 0xFFFFFFFF, 32) >> sa)
                    elif fn == 0x21: r = s32(x + y)
                    elif fn == 0x23: r = s32(x - y)
                    elif fn == 0x24: r = x & y
                    elif fn == 0x25: r = x | y
                    elif fn == 0x26: r = x ^ y
                    elif fn == 0x27: r = ~(x | y)
                    elif fn == 0x2A: r = int(sg(x, 64) < sg(y, 64))
                    elif fn == 0x2B: r = int(x < y)
                    elif fn == 0x2D: r = x + y
                    elif fn == 0x2F: r = x - y
                    elif fn == 0x38: r = y << sa
                    elif fn == 0x3A and rs == 0: r = y >> sa
                    elif fn == 0x3B: r = sg(y, 64) >> sa
                    elif fn == 0x3C: r = y << (sa + 32)
                    elif fn == 0x3E and rs == 0: r = y >> (sa + 32)
                    elif fn == 0x3F: r = sg(y, 64) >> (sa + 32)
                    else: break
                elif op == 9: r = s32(g[rs] + si)
                elif op == 0x19: r = g[rs] + si
                elif op == 0x0A: r = int(sg(g[rs], 64) < si)
                elif op == 0x0B: r = int(g[rs] < (si & M64))
                elif op == 0x0C: r = g[rs] & im
                elif op == 0x0D: r = g[rs] | im
                elif op == 0x0E: r = g[rs] ^ im
                elif op == 0x0F: r = s32(im << 16)
                elif op in (0x20, 0x21, 0x23, 0x24, 0x25, 0x27, 0x37):
                    n_ = {0x20: 1, 0x24: 1, 0x21: 2, 0x25: 2, 0x23: 4, 0x27: 4, 0x37: 8}[op]; v_ = int.from_bytes(bytes(uc.mem_read(mem(g[rs] + si, n_), n_)), 'little')
                    r = sg(v_, 8 * n_) if op in (0x20, 0x21, 0x23) else v_
                elif op in (0x28, 0x29, 0x2B, 0x3F):
                    n_ = {0x28: 1, 0x29: 2, 0x2B: 4, 0x3F: 8}[op]; uc.mem_write(mem(g[rs] + si, n_), (g[rt] & ((1 << 8 * n_) - 1)).to_bytes(n_, 'little')); dst = 0
                else: break
                if dst and r is not None: g[dst] = r & M64
                a_ += 4; k_ += 1
        except (KeyError, UcError): pass
        for i_ in range(1, 32): uc.reg_write(UC_MIPS_REG_0 + i_, g[i_])
        if len(events) < 60: events.append('%d instructions from %08X carried out by the runner itself (a long branch-free run), back at %08X' % (k_, pc_ & 0xFFFFFFFF, a_))
        n[0] += k_ // 5
        return sx(a_)
    # Fast mode (MIPS_FAST=1): the call per block only counts; devices, interrupts and idle skipping are looked at every 64 blocks,
    # and the few addresses that need attention (--ret, --count, --log-call, --tlb-after, --watch-frame, long branch-free runs) get
    # their own hooks. (Running a number of instructions at a time instead, emu_start's count, costs 4 ms a call: Unicorn drops its
    # translated code each time.)
    fast = bool(os.environ.get('MIPS_FAST')); CH = 0; stopped = [False]; fidle = [None, None, 0]
    def on_addr(uc, addr, size, _):
        a32 = addr & 0xFFFFFFFF
        if a32 in longs_at: todo.append(('interp', 0)); uc.emu_stop(); return
        special(uc, a32)
    longs_at = set(); exit_set = set()
    def hook_addr(a_): uc.hook_add(UC_HOOK_CODE, on_addr, begin=sx(a_), end=sx(a_))
    def scan_long_runs():                                        # after the kernel is in RAM: the runs of 300 and more instructions without a branch
        lo_, hi_ = 0x80001000, 0x80001000 + max(os.path.getsize(f_) for f_, _a in files)
        try: d_ = bytes(uc.mem_read(phys(lo_), hi_ - lo_))
        except UcError: return
        k_ = 0; st_ = 0; nw_ = len(d_) // 4; ws_ = struct.unpack('<%dI' % nw_, d_[:nw_ * 4])
        for k_ in range(nw_ + 1):
            w_ = ws_[k_] if k_ < nw_ else 0x08000000
            if (w_ >> 26) in BR or (w_ >> 26 == 0 and (w_ & 0x3F) in (8, 9, 12, 13)):
                if k_ - st_ >= 300 and sum(1 for x_ in ws_[st_:k_] if x_) >= 300:
                    for a_ in [lo_ + 4 * (st_ + 1)] + list(range((lo_ + 4 * st_ + 0x1000) & ~0xFFF, lo_ + 4 * (k_ - 299), 0x1000)):
                        if a_ not in longs_at: longs_at.add(a_); hook_addr(a_)
                    if use_exits: exit_set.add(sx(lo_ + 4 * (st_ + 1)))
                st_ = k_ + 1
        if use_exits and exit_set:
            try: uc.ctl_exits_enabled(True); uc.ctl_set_exits(sorted(exit_set))
            except Exception as e_: events.append('exits not set: %r' % (e_,))
    IDLE_FEW = [UC_MIPS_REG_SP, UC_MIPS_REG_RA, UC_MIPS_REG_A0, UC_MIPS_REG_S0]
    def regs_now(a_):                                            # every register for a place not yet known as idle, a few for one that is
        return [uc.reg_read(x_) for x_ in (IDLE_FEW if a_ in idle_ok else IDLE_REGS)]
    def next_event():
        t_ = min(irq.get('cpu_tick') or n[0], irq['next_tick'] or n[0], irq.get('vs_at') or n[0], (isock['n0'] + (isock['ms'] + 1) * isock['bpm']) if isock is not None and 'n0' in isock else n[0] + 100000)
        if ipc['clk_at'] is not None: t_ = min(t_, ipc['clk_at'])
        if gab[0] is not None: t_ = min(t_, gab[0])
        return t_
    idle_few = {}; idle_last = {}; flush = [False]
    def chunk_end(pc_, at_idle=False):
        a32 = pc_ & 0xFFFFFFFF; skipped_ = False; hot[a32 & 0xFFFFF000] += 64; ring.append(a32)
        if a32 in idle_few and idle[1] >= 0 and idle_skip:          # a loop already known as idle: a few registers decide
            r_ = [uc.reg_read(x_) for x_ in IDLE_FEW]
            if r_ == idle_few[a32] or r_ == idle_last.get(a32):
                idle_few[a32] = r_; t_ = next_event()
                if t_ > n[0]: idle[2] += t_ - n[0]; hot[0] += t_ - n[0]; n[0] = t_; skipped_ = True
            else: idle_last[a32] = r_
        if prog and n[0] % prog < 64: sys.stderr.write('block %d at %08X\n' % (n[0], a32)); sys.stderr.flush()
        if at_idle: pass
        elif idle[1] < 0: idle[1] = 0; fidle[0] = None               # a device register was read: not idle
        elif idle_skip and a32 not in idle_few:
            if a32 != fidle[0]: fidle[0] = a32; fidle[1] = None; fidle[2] = 0
            else:
                fidle[2] += 1
                if fidle[2] >= 3 or (fidle[2] >= 0 and a32 in idle_ok):   # the same place several looks in a row: compare the registers
                    r_ = regs_now(a32)
                    if r_ == fidle[1] or (fidle[1] is not None and len(r_) < len(fidle[1]) and r_ == [fidle[1][x_ - UC_MIPS_REG_0] for x_ in IDLE_FEW]):
                        t_ = next_event()
                        if t_ > n[0]: idle[2] += t_ - n[0]; hot[0] += t_ - n[0]; n[0] = t_; skipped_ = True
                        if a32 not in idle_ok: idle_ok.add(a32); idle_few[a32] = [uc.reg_read(x_) for x_ in IDLE_FEW]
                    else:
                        if fidle[1] is not None and a32 not in idle_ok: fidle[2] = -256     # a working loop: leave it alone for a while
                        fidle[1] = r_
        if n[0] >= steps: return ('end', 0)
        if not cap: return ('none', 0)
        if fake and not patched[0] and a32 >= 0x80001000 and a32 < 0x9B000000: return ('patch', 0)
        dev = cap_poll(); st_ = uc.reg_read(UC_MIPS_REG_CP0_STATUS)
        if irq.get('cell_until') is not None and n[0] >= irq['cell_until']: irq['cell_until'] = None; uc.mem_write(CELL, b'\0\0\0\0')
        while True:
            if st_ & 1 and not st_ & 6 and a32 not in rets:
                bits = (0x400 if dev and st_ & 0x400 else 0)
                if st_ & 0x8000 and n[0] >= irq.get('cpu_tick', 0): bits |= 0x8000; irq['cpu_tick'] = n[0] + tickb
                if bits: return ('irq', bits)
            if flush[0]: flush[0] = False; return ('flush', 0)      # a hook was added: the code translated before it does not call it
            if not skipped_: return ('none', 0)
            t_ = next_event()                                     # still idle and nothing to deliver: on to the event after this one
            if t_ <= n[0]: return ('none', 0)
            idle[2] += t_ - n[0]; hot[0] += t_ - n[0]; n[0] = t_
            if n[0] >= steps: return ('end', 0)
            dev = cap_poll()
            if irq.get('cell_until') is not None and n[0] >= irq['cell_until']: irq['cell_until'] = None; uc.mem_write(CELL, b'\0\0\0\0')
    trace = [int(x_) for x_ in os.environ['MIPS_TRACE'].split(':')] if os.environ.get('MIPS_TRACE') else None; trlog = []   # MIPS_TRACE=<from>:<to>: in fast mode, every block in that window with v0, v1, sp (a second hook that only watches)
    tr_regs = [(nm_, globals()['UC_MIPS_REG_' + nm_.upper()]) for nm_ in 'a0 a1 a2 a3 t0 t1 t2 t3 t4 t5 t6 t7 t8 t9 s0 s1 s2 s3 s4 s5 s6 s7'.split()] if os.environ.get('MIPS_TRACE_REGS') else []   # MIPS_TRACE_REGS=1: the trace also gives these registers
    def on_trace(uc, addr, size, _):
        if trace[0] <= n[0] < trace[1] and tr_regs: trlog.append('%d %08X%s %s' % (n[0], addr & 0xFFFFFFFF, sym(addr & 0xFFFFFFFF), ' '.join('%s %X' % (nm_, uc.reg_read(r_) & 0xFFFFFFFF) for nm_, r_ in tr_regs + [('v0', UC_MIPS_REG_V0), ('v1', UC_MIPS_REG_V1)])))
        elif trace[0] <= n[0] < trace[1]: trlog.append('%d %08X%s v0 %X v1 %X sp %08X ra %08X k0 %X status %X' % (n[0], addr & 0xFFFFFFFF, sym(addr & 0xFFFFFFFF), uc.reg_read(UC_MIPS_REG_V0) & 0xFFFFFFFF, uc.reg_read(UC_MIPS_REG_V1) & 0xFFFFFFFF, uc.reg_read(UC_MIPS_REG_SP) & 0xFFFFFFFF, uc.reg_read(UC_MIPS_REG_RA) & 0xFFFFFFFF, uc.reg_read(UC_MIPS_REG_K0) & 0xFFFFFFFF, uc.reg_read(UC_MIPS_REG_CP0_STATUS) & 0xFFFFFFFF))
    # A block that starts at the first word of a page may be the delay slot of a jump that ended the page before (the emulator cuts
    # its blocks at page borders and carries the pending jump over). Going somewhere else from there, as entering an interrupt does,
    # lets that jump fire one instruction into the new place: the interrupt is lost and code runs twice. So no look at such a block;
    # the next one will do. (This was the "unknown command" of the drawing queue and very likely the two wild jumps before it.)
    def on_block_fast(uc, addr, size, _):
        n[0] += 1
        if n[0] >= idle[3] and addr & 0xFFF:
            r_ = chunk_end(addr); idle[3] = n[0] + 64            # (the idle skip moves the count: the next look is 64 blocks after it)
            if r_[0] != 'none': todo.append(r_); uc.emu_stop()
    shim = None
    if fast and not os.environ.get('MIPS_NO_SHIM'):              # the block hook in C (blockhook.c), built here if a compiler is at hand
        try:
            import ctypes, subprocess, tempfile
            from unicorn.unicorn_py3 import unicorn as ucpy
            src_ = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'blockhook.c'); lib_ = os.path.join(tempfile.gettempdir(), 'mipsrun_blockhook_%d.so' % os.getuid())
            if not os.path.exists(lib_) or os.path.getmtime(lib_) < os.path.getmtime(src_): subprocess.check_call(['cc', '-O2', '-shared', '-fPIC', '-o', lib_, src_])
            shim = ctypes.CDLL(lib_); c_n = ctypes.c_uint64.in_dll(shim, 'bh_n'); c_next = ctypes.c_uint64.in_dll(shim, 'bh_next')
            class Count:                                         # n[0] is the C counter from here on
                def __getitem__(self, i_): return c_n.value
                def __setitem__(self, i_, v_): c_n.value = v_
            class Idle(list):                                    # idle[3], the block of the next look, is kept in C too
                def __setitem__(self, i_, v_):
                    list.__setitem__(self, i_, v_)
                    if i_ == 3: c_next.value = max(0, v_)
            c_ring = (ctypes.c_uint32 * 1024).in_dll(shim, 'bh_ring')
            c_n.value = n[0]; n = Count(); idle = Idle(idle); c_next.value = max(0, idle[3])
            def on_due(addr):
                if not addr & 0xFFF: return                       # (see on_block_fast; the C hook calls again at the next block)
                r_ = chunk_end(addr); idle[3] = n[0] + 64
                if r_[0] != 'none': todo.append(r_); uc.emu_stop()
            due_c = ctypes.CFUNCTYPE(None, ctypes.c_uint64)(on_due); shim.bh_set(due_c); shim_h = ctypes.c_size_t()
            st_ = ucpy.uclib.uc_hook_add(uc._uch, ctypes.byref(shim_h), UC_HOOK_BLOCK, ctypes.cast(shim.bh_hook, ctypes.c_void_p), None, 1, 0)
            if st_: raise OSError('uc_hook_add %s' % st_)
        except Exception as e_: shim = None; events.append('the C block hook is not used (%s): one Python call per block' % e_)
    if shim is None: uc.hook_add(UC_HOOK_BLOCK, on_block_fast if fast else on_block)
    if trace: uc.hook_add(UC_HOOK_BLOCK, on_trace)               # from the start, so that nothing shifts when the window begins
    excs = collections.Counter()
    def on_intr(uc, no, _):
        excs[no] += 1
        if len(events) < 12: events.append('exception %d after blocks %s; s0 %X a0 %X v0 %X sp %X ra %X' % (no, ' '.join('%08X' % x for x in list(ring)[-(60 if excs[no] == 1 else 4):]), uc.reg_read(UC_MIPS_REG_S0) & 0xFFFFFFFF, uc.reg_read(UC_MIPS_REG_A0) & 0xFFFFFFFF, uc.reg_read(UC_MIPS_REG_V0) & 0xFFFFFFFF, uc.reg_read(UC_MIPS_REG_SP) & 0xFFFFFFFF, uc.reg_read(UC_MIPS_REG_RA) & 0xFFFFFFFF))
        if excs[no] == 1 and len(events) < 14: events.append('  at block %d; last interrupt entries (block, EPC, cause, sp, Status): %s' % (n[0], '  '.join('%d %08X %X %08X %X' % x for x in inj)))
        if not no in (8,) and excs[no] >= 3: stopped[0] = True; uc.emu_stop()
        if excs[no] > 50: stopped[0] = True; uc.emu_stop()
    uc.hook_add(UC_HOOK_INTR, on_intr)
    sx = lambda v: v | 0xFFFFFFFF00000000 if v & 0x80000000 else v
    if fast:
        for a_ in set(rets) | set(tlb_after) | set(calls) | set(wf) | ({mep_at[0]} if mep_at else set()) | set(pokes) | set(callat): hook_addr(a_)
    UNTIL = sx(0x9B001FF8)                                      # an address that is mapped and never run: Unicorn reads there when it stops, and an unmapped one turns every stop into an error
    stops = collections.deque(maxlen=int(os.environ.get('MIPS_STOPS', '0')) or 1)     # MIPS_STOPS=<n>: the last n stops of the emulator (block, reason, where it goes on, PC, Status)
    stubs = [0, 0]
    why = 'block limit'; pc = sx(entry if entry is not None else files[0][1])
    tr_from = int(os.environ.get('MIPS_TRACE_FROM', '0')); tr = collections.deque(maxlen=48); tr_on = [False]       # developer: MIPS_TRACE_FROM=1 (with MIPS_TRACE_RANGE=<lo>-<hi> hex): the last 48 instructions run in the range are printed at the end
    while True:
        if tr_from and not tr_on[0]: tr_on[0] = True; lo_, hi_ = [int(x_, 16) for x_ in os.environ.get('MIPS_TRACE_RANGE', '80000000-9FFFFFFF').split('-')]; uc.hook_add(UC_HOOK_CODE, lambda uc_, a_, sz_, u_: tr.append(a_ & 0xFFFFFFFF), begin=sx(lo_), end=sx(hi_))
        try: uc.emu_start(pc, UNTIL)
        except UcError as e: why = str(e); break
        if not todo and use_exits and exit_set and uc.reg_read(UC_MIPS_REG_PC) in exit_set: todo.append(('interp', 0))     # stopped at the start of a long run: carried out by the runner
        if not todo: why = 'stopped (exceptions)'; break
        what, val = todo.pop(0); del todo[:]
        if what == 'end': break
        if what == 'ret':
            if val == 'count': cnt[0] += bump; val = (cnt[0] + n[0] * 50 // speed) & 0xFFFFFFFF
            uc.reg_write(UC_MIPS_REG_V0, sx(val)); pc = uc.reg_read(UC_MIPS_REG_RA)
        else: pc = uc.reg_read(UC_MIPS_REG_PC)
        stops.append((n[0], what, pc & 0xFFFFFFFF, uc.reg_read(UC_MIPS_REG_PC) & 0xFFFFFFFF, uc.reg_read(UC_MIPS_REG_CP0_STATUS) & 0xFFFFFFFF))
        if what == 'call': uc.reg_write(UC_MIPS_REG_RA, pc); pc = sx(val)
        if what == 'interp':
            pc0 = pc; pc = interp(pc)
            if use_exits and pc == pc0 and pc in exit_set:               # nothing of it could be carried out: let the emulator have it
                exit_set.discard(pc); uc.ctl_set_exits(sorted(exit_set)) if exit_set else uc.ctl_exits_enabled(False)
        if what == 'flush':
            try: uc.ctl_flush_tb()
            except Exception: pass
        if what == 'patch':
            for ad in fake:
                w_ = struct.unpack('<I', bytes(uc.mem_read(phys(ad), 4)))[0]
                if w_ & 0xFFE0FFFF != 0x40006800: break                # not there yet (the kernel is still being copied)
            else:
                for ad in fake:
                    w_ = struct.unpack('<I', bytes(uc.mem_read(phys(ad), 4)))[0]
                    uc.mem_write(phys(ad), struct.pack('<I', 0x8C00FFF0 | (w_ & 0x001F0000)))      # lw rt, -0x10($zero)
                patched[0] = 1
                if fast: scan_long_runs()
                what = 'tlb'
                try: uc.ctl_flush_tb()
                except Exception: pass
        if what == 'tlb':
            # one fixed translation, written with the processor's own TLB instructions: FF000000..FFFFFFFF (a 16 MB page) to the same
            # physical addresses: the chip's registers (FF0Fxxxx, FF1Fxxxx) and the cause cell. Entry 47 of the R4000 model's 48.
            def li(v_): return [0x3C1A0000 | ((v_ >> 16) & 0xFFFF), 0x375A0000 | (v_ & 0xFFFF)]
            def ent(idx, hi, mask, lo0, lo1):
                return li(hi) + [0x40BA5000] + li(mask) + [0x409A2800] + li(lo0) + [0x409A1000] + li(lo1) + [0x409A1800] + li(idx) + [0x409A0000, 0x42000002]
            # (The stubs are written once and never change: where to go back to is read from a cell, 9B000800. Stubs rewritten for
            # every use need their translated code dropped each time, and that went wrong once in some hundred thousand interrupts.)
            if not stubs[0]:
                stub = ent(47, 0xFE000000, 0x01FFE000, 0x01, ((0xFF000000 >> 12) << 6) | 0x17) + \
                       li(0) + [0x40BA5000, 0x3C1A9B00, 0x8F5A0800, 0x03400008, 0]          # ... lui k0, 9B00; lw k0, 800(k0); jr k0
                uc.mem_write(0x1B000000, struct.pack('<%dI' % len(stub), *stub)); stubs[0] = 1
            uc.mem_write(0x1B000800, struct.pack('<I', pc & 0xFFFFFFFF)); pc = sx(0x9B000000)
        if what == 'irq':
            if val & 0x400: irq['taken'][best()] += 1
            if val & 0x8000: irq['taken']['cpu timer'] += 1
            uc.mem_write(CELL, struct.pack('<I', val)); irq['cell_until'] = n[0] + 128
            epc = pc & 0xFFFFFFFF
            inj.append((n[0], epc, val, uc.reg_read(UC_MIPS_REG_SP) & 0xFFFFFFFF, uc.reg_read(UC_MIPS_REG_CP0_STATUS)))
            if trace and trace[0] <= n[0] < trace[1]: trlog.append('%d interrupt %X, EPC %08X' % (n[0], val, epc))
            if not stubs[1]:                                      # lui k0, 9B00; lw k0, 800(k0); mtc0 k0, EPC; Status |= EXL; jump to 80000180
                stub = [0x3C1A9B00, 0x8F5A0800, 0x40BA7000, 0x401A6000, 0x375A0002, 0x409A6000, 0x3C1A8000, 0x375A0180, 0x03400008, 0x00000000]
                uc.mem_write(0x1B000400, struct.pack('<%dI' % len(stub), *stub)); stubs[1] = 1
            uc.mem_write(0x1B000800, struct.pack('<I', epc))
            pc = sx(0x9B000400)
    for sp_ in stacks:
        st_ = bytes(uc.mem_read(phys(sp_), 0x600)); out_ = []
        for o_ in range(0, len(st_) - 4, 4):
            v_ = int.from_bytes(st_[o_:o_ + 4], 'little')
            if 0x80001000 <= v_ < 0x80480000 and not v_ & 3: out_.append('%08X%s' % (v_, sym(v_)))
        print('stack at %08X: %s' % (sp_, '  '.join(out_)))
    if tr: print('last instructions: ' + ' '.join('%08X' % x_ for x_ in tr)); print('registers t0-t3 a0-a3 v0 v1: ' + ' '.join('%X' % uc.reg_read(r_) for r_ in (UC_MIPS_REG_T0, UC_MIPS_REG_T1, UC_MIPS_REG_T2, UC_MIPS_REG_T3, UC_MIPS_REG_A0, UC_MIPS_REG_A1, UC_MIPS_REG_A2, UC_MIPS_REG_A3, UC_MIPS_REG_V0, UC_MIPS_REG_V1)))
    for ad_, ln_, f_ in dumps: open(f_, 'wb').write(bytes(uc.mem_read(phys(ad_), ln_)))
    print('stopped at pc %08X%s (%s); sp %08X ra %08X; %d blocks' % (pc32(), sym(pc32()), why, uc.reg_read(UC_MIPS_REG_SP) & 0xFFFFFFFF, uc.reg_read(UC_MIPS_REG_RA) & 0xFFFFFFFF, n[0]))
    print('a0-a3 %s  v0 %X v1 %X' % (' '.join('%X' % uc.reg_read(r_) for r_ in (UC_MIPS_REG_A0, UC_MIPS_REG_A1, UC_MIPS_REG_A2, UC_MIPS_REG_A3)), uc.reg_read(UC_MIPS_REG_V0), uc.reg_read(UC_MIPS_REG_V1)))
    if frames_dir and os.environ.get('MIPS_GDC'): print('display controller registers: ' + ' '.join('%08X=%X' % (k_, regs[k_]) for k_ in sorted(regs) if k_ & 0xFF0FFE00 == 0xFF0F0000))
    if frames_dir: ga_save('end'); print('graphics accelerator lists carried out: %d; operations %s; not done %s; pictures saved %d' % (ga['n'], ' '.join('%04X x%d' % x for x in sorted(ga['ops'].items())), dict(ga['bad']), ga['saved']))
    if dma: print('DMA transfers: %d, %d bytes; first (block, source, destination, bytes): %s' % (len(dma), sum(x[3] for x in dma), '  '.join('%d %08X>%08X %d%s' % x for x in dma[:40])))
    if cap and (ipc['blk'] or ipc['ev']):
        print('link to the function processor: %d bytes sent in %d blocks, select line changes %d' % (len(ipc['tx']), len(ipc['blk']), ipc['scs_n']))
        for sn_, bl_, by_, rx_ in ipc['blk'][:int(os.environ.get('MIPS_LINK_LOG', '40'))]: print('  block %d (select count %d): %s' % (bl_, sn_, bytes(by_).hex(' ')) + ((' || answer: %s' % bytes(rx_).hex(' ')) if os.environ.get('MIPS_LINK_RX') else ''))
        print('  bursts (block, bytes): ' + '  '.join('%d: %s' % (b_[0], bytes(b_[2]).hex(' ')) for b_ in ipc['bursts'][:24]))
        print('  events:\n' + '\n'.join('    %d %s' % e_ for e_ in ipc['ev'][:4000]))
    if cap and galog: print('graphics accelerator: %d writes to +08/+10; first: %s' % (len(galog), '  '.join('%d:+%02X=%X' % x for x in galog[:24])))
    if cap:
        print('interrupts entered by source: %s; standing: %s' % (dict(irq['taken']), sorted(irq['pend'])))
        for b_, t_ in sio_out.items():
            if t_: print('serial port %08X sent %d bytes:\n%s' % (b_, len(t_), t_.decode('latin1')))
    for l_ in clog: print('  ' + l_)
    if shim is not None and os.environ.get('MIPS_RING'):          # MIPS_RING=<n>: the last n block addresses (the C hook keeps 1024)
        k_ = ctypes.c_uint64.in_dll(shim, 'bh_k').value; print('last blocks: ' + ' '.join('%08X' % c_ring[(k_ - 1 - j_) & 1023] for j_ in range(min(1024, int(os.environ['MIPS_RING'])) - 1, -1, -1)))
    if os.environ.get('MIPS_STOPS'): print('last stops: ' + '; '.join('%d %s %08X pc %08X status %X' % x_ for x_ in stops))
    for x_ in ga.get('wlog', ()): print(x_)
    if mep_at: print('polygon lists of the second processor carried out: %d polygons, %d pixels' % (mep['n'], mep['px']))
    if trace: print('blocks traced: %d' % len(trlog)); print('\n'.join('  ' + x_ for x_ in trlog))
    if mlb['log']:
        if apc[1]: print('check unit of display controller 0: %d measurements reported' % apc[1])
        if can['msgs'] or can_live is not None: print('CAN (graphics unit): delivered %s; no mailbox for %s' % (' '.join('%X x%d' % kv_ for kv_ in sorted(can['n'].items())) or 'nothing', ' '.join('%X' % x_ for x_ in sorted(can['none'])) or 'none')); print('  its registers: ' + ' '.join('%X=%X' % (k_ - CANB, v_) for k_, v_ in sorted(regs.items()) if CANB <= k_ < CANB + 0x4A0 and v_))
        print('MediaLB messages: %d' % len(mlb['log']))
        for b_, d_, ch_, m_ in mlb['log'][:int(os.environ.get('MIPS_MLB_LOG', '400'))]: print('  block %d %s %s %s' % (b_, d_, 'ctrl' if ch_ < 0xFF1FECC0 else 'pkt ', m_.hex()))
    try:
        sp_ = uc.reg_read(UC_MIPS_REG_SP) & 0xFFFFFFFF; st_ = bytes(uc.mem_read(phys(sp_), 0x600)); ras = []
        for o_ in range(0, len(st_) - 8, 8):
            v_ = int.from_bytes(st_[o_:o_ + 8], 'little')
            if v_ >> 32 == 0xFFFFFFFF and 0x80001000 <= v_ & 0xFFFFFFFF < 0x80600000 and not v_ & 3: ras.append('%08X%s' % (v_ & 0xFFFFFFFF, sym(v_ & 0xFFFFFFFF)))
        print('code addresses on the stack: ' + ' '.join(ras[:40]))
    except UcError: pass
    print('last blocks: ' + ' '.join('%08X' % x for x in list(ring)[-12:]))
    if excs: print('exceptions: %s' % dict(excs))
    for e in events: print('  ' + e)
    print('register pages touched: ' + '  '.join('%08X r%d w%d' % (p, v[0], v[1]) for p, v in pages.items()))
    print('registers written (last value): ' + '  '.join('%08X=%X' % kv for kv in sorted(regs.items())[:400]))
    print('first accesses: ' + '  '.join(first))
    print('blocks skipped while idle: %d; loops taken as idle: %s' % (idle[2], ' '.join('%08X%s' % (x_, sym(x_)) for x_ in sorted(idle_ok))))
    print('where the time went: ' + ' '.join('%08X:%d' % kv for kv in hot.most_common(10)))


if __name__ == '__main__': main()
