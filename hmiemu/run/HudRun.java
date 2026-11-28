import com.nikonhacker.disassembly.OutputOption;
import com.nikonhacker.disassembly.fr.FrCPUState;
import com.nikonhacker.emu.*;
import com.nikonhacker.emu.memory.DebuggableMemory;
import com.nikonhacker.emu.memory.listener.Abstract8BitMemoryActivityListener;
import com.nikonhacker.emu.peripherials.interruptController.fr.FrInterruptController;
import java.io.File;
import java.util.*;

/** Runs a raw Fujitsu FR flash image on the Nikon tools' FR core, with every peripheral register as plain memory.
 *  A register that the code polls without writing it gets its value inverted, so status waits pass; each is reported.
 *  usage: HudRun <image> <base hex> <max steps> */
public class HudRun {
    static FrCPUState cpu;
    static final TreeMap<Integer, int[]> io = new TreeMap<>();          // address -> {reads, writes, first write, last write}
    static final Map<Integer, Integer> streak = new HashMap<>();        // reads of an address since its last write
    static final Set<Integer> forced = new TreeSet<>();
    static final List<String> events = new ArrayList<>();
    static FrInterruptController theIc; static DebuggableMemory theMem; static int delayed;
    static int page63() { return theMem.loadUnsigned8(0x440 + (63 - 16) / 2, null) & 0x1F | 0x10; }
    static final TreeMap<Integer, String> canObjs = new TreeMap<>(); static String canBtr = "";
    static int u16(int a) { return (theMem.loadUnsigned8(a, null) << 8) | theMem.loadUnsigned8(a + 1, null); }
    static boolean adcOn = System.getenv("HUD_ADC") != null, adcBusy; static long adcDue = -1, now; static final Map<Integer, Integer> adcVal = new HashMap<>(), adcCount = new TreeMap<>();
    static void adcDone() {                                       // the conversion ends: result in ADCR, INT set, vector 134 if enabled
        int ch = theMem.loadUnsigned8(0x1AA, null) & 0x1F, v = adcVal.getOrDefault(ch, adcVal.getOrDefault(-1, 0x200)), cs = theMem.loadUnsigned8(0x1A4, null);
        adcCount.merge(ch, 1, Integer::sum); adcBusy = true;
        theMem.store8(0x1A6, (v >> 8) & 3); theMem.store8(0x1A7, v & 0xFF); theMem.store8(0x1A4, (cs & ~0x82) | 0x40); adcBusy = false;
        if ((cs & 0x20) != 0) { int icr = theMem.loadUnsigned8(0x440 + (134 - 16) / 2, null) & 0x1F | 0x10; if (icr != 0x1F) theIc.request(new com.nikonhacker.emu.interrupt.fr.FrInterruptRequest(134, false, icr)); }
    }
    /** HUD_CAN_LIVE=<prefix>: the bus as the run's CAN port gives it (hmiemu/ports/endpoints.py CanFileBridge), the same files as the QEMU board
     *  minikss: <prefix>.in grows by lines "<hex id> <hex data>" that arrive while the unit runs (read from where the last read ended; a line
     *  without its end yet waits), <prefix>.out gets a line "<ms> <hex id> <hex data>" for every frame the unit transmits (ms of wall-clock time
     *  since the start). Frames are taken one at a time, at most one every `gap` ticks (a 500 kbit/s bus carries one every 0.25 ms or more). */
    static class CanLive {
        final java.io.RandomAccessFile in; final java.io.PrintStream out; long pos; final long t0 = System.currentTimeMillis(), gap; long next; final byte[] buf = new byte[4096]; final StringBuilder part = new StringBuilder();
        final ArrayDeque<String> lines = new ArrayDeque<>(); int taken;
        CanLive(String prefix, long gap) throws java.io.IOException {
            File f = new File(prefix + ".in"); if (!f.exists()) f.createNewFile();
            in = new java.io.RandomAccessFile(f, "r"); out = new java.io.PrintStream(new java.io.FileOutputStream(prefix + ".out", true), true); this.gap = gap; }
        /** the next frame that has come, or null: {id, byte 0, byte 1, ...} */
        int[] poll(long ticks) throws java.io.IOException {
            if (ticks < next) return null;
            if (lines.isEmpty() && in.length() > pos) {
                in.seek(pos); int k = in.read(buf); if (k > 0) { pos += k;
                    for (int i = 0; i < k; i++) { char c = (char) (buf[i] & 0xFF); if (c == '\n') { lines.add(part.toString()); part.setLength(0); } else if (c != '\r') part.append(c); } } }
            while (!lines.isEmpty()) {
                String[] p = lines.poll().replaceAll("#.*", "").trim().split("\\s+");
                if (p.length < 1 || p[0].isEmpty()) continue;
                try { String hx = p.length > 1 ? p[1] : ""; int[] f = new int[1 + Math.min(8, hx.length() / 2)]; f[0] = Integer.parseInt(p[0], 16);
                    for (int i = 1; i < f.length; i++) f[i] = Integer.parseInt(hx.substring(2 * i - 2, 2 * i), 16);
                    next = ticks + gap; taken++; return f; }
                catch (NumberFormatException e) { }
            }
            return null;
        }
        void sent(int id, int[] d, int len) { StringBuilder s = new StringBuilder(); for (int i = 0; i < len && i < 8; i++) s.append(String.format("%02x", d[i]));
            out.println((System.currentTimeMillis() - t0) + " " + Integer.toHexString(id) + " " + s); }
    }
    static CanLive canLive;
    static int swId, swHi; static long swPer; static int[] swData; static final TreeMap<Long, Integer> swAt = new TreeMap<>(); static final List<Long> switchTicks = new ArrayList<>();
    static int bsdPending = -1, bsdCount;
    static void bitSearch() {                                      // after a write to a search register: the position, from the top bit, of the first 0, 1 or change
        int reg = bsdPending & ~3; bsdPending = -1;
        int v = theMem.load32(reg), r = 32;
        if (reg == 0x3F0) v = ~v;
        if (reg == 0x3F8) v = v ^ (v << 1 | (v >>> 31 == 1 ? 1 : 0)) ;      // a change between neighbouring bits, from the top
        if (reg == 0x3F8) { int top = theMem.load32(reg) >>> 31; r = 32; for (int i = 1; i < 32; i++) if (((theMem.load32(reg) >>> (31 - i)) & 1) != top) { r = i; break; } }
        else if (v != 0) r = Integer.numberOfLeadingZeros(v);
        theMem.store32(0x3FC, r); bsdCount++;
    }
    static boolean spiDirty; static int spiBytes; static final int[] bgr = new int[4];   // the serial channels' reload counters (0x80..0x87), used as delay timers
    static boolean late; static final TreeMap<Integer, int[]> lateIo = new TreeMap<>(); static final StringBuilder lateW = new StringBuilder();
    static final List<int[]> traceW = new ArrayList<>(); static final StringBuilder traceWOut = new StringBuilder(); static long traceWFrom = 0;
    static { if (System.getenv("HUD_TRACEW") != null) for (String r : System.getenv("HUD_TRACEW").split(",")) { String[] ab = r.split("-"); if (ab[0].startsWith("@")) { traceWFrom = Long.parseLong(ab[0].substring(1)); continue; }
        traceW.add(new int[]{Integer.parseInt(ab[0], 16), Integer.parseInt(ab[ab.length - 1], 16)}); } }
    static final int traceAddr = System.getenv("HUD_TRACE") != null ? Integer.parseInt(System.getenv("HUD_TRACE"), 16) : -1;
    static final StringBuilder trace = new StringBuilder();
    static int imgLo, imgHi;                                     // the loaded image: memory, not registers
    static boolean isIo(int a) { if (a >= imgLo && a < imgHi) return false; return (a >= 0 && a < 0x8000) || (a >= 0xC000 && a < 0x10000) || a >= 0xC0000 || a < 0; }

    /** A Microwire serial EEPROM (93Cxx) on a port: bit 0 chip select (high = selected), bit 1 clock, bit 2 data to the chip, bit 3 data
     *  from it. Commands: a start bit 1, two opcode bits, ABITS address bits; READ (10) answers a 0 and then the words from that address
     *  on, most significant bit first; WRITE (01) takes one word; ERASE (11); 00 with the top two address bits: 11 write enable,
     *  00 write disable, 10 erase all, 01 write all. The contents start as HUD_EEPROM (a file) or all FF. */
    static class Eeprom93 {
        final int abits = Integer.parseInt(System.getenv().getOrDefault("HUD_EE_ABITS", "9")), wbits = Integer.parseInt(System.getenv().getOrDefault("HUD_EE_WBITS", "8"));
        final int[] mem = new int[1 << abits];
        boolean cs, clk, started, reading, wen; int bits, nbits, op = -1, addr, outPos, dout = 1, din, dinBits, readClocks;
        final List<String> log = new ArrayList<>(); final Map<String, Integer> counts = new TreeMap<>();
        Eeprom93() throws Exception {
            Arrays.fill(mem, (1 << wbits) - 1);
            String f = System.getenv("HUD_EEPROM");
            if (f != null) { byte[] b = java.nio.file.Files.readAllBytes(new File(f).toPath());
                for (int i = 0; i < mem.length && (i + 1) * (wbits / 8) <= b.length; i++) mem[i] = wbits == 8 ? b[i] & 0xFF : ((b[2 * i] & 0xFF) << 8) | (b[2 * i + 1] & 0xFF); }
        }
        void note(String m) { counts.merge(m.split(" ")[0], 1, Integer::sum); if (log.size() < 60) log.add(m); }
        void end() { if (reading) note(String.format("READ %03X: %d bits", addr, readClocks)); reading = false; }
        void write(int v) {
            boolean ncs = (v & 1) != 0, nclk = (v & 2) != 0; int di = (v >> 2) & 1;
            if (!ncs) { if (cs) end(); cs = false; clk = nclk; dout = 1; return; }
            if (!cs) { cs = true; started = false; reading = false; bits = nbits = 0; op = -1; dinBits = 0; dout = 1; }   // ready
            if (nclk && !clk) rising(di);
            clk = nclk;
        }
        void rising(int di) {
            if (reading) { int a = (addr + outPos / wbits) & (mem.length - 1); dout = (mem[a] >> (wbits - 1 - outPos % wbits)) & 1; outPos++; readClocks++; return; }
            if (op == 1) { din = (din << 1) | di; if (++dinBits == wbits) { if (wen) mem[addr] = din; note(String.format("WRITE %03X = %X%s", addr, din, wen ? "" : " (not enabled)")); op = -1; started = false; nbits = bits = 0; } return; }
            if (!started) { if (di == 1) started = true; return; }
            bits = (bits << 1) | di;
            if (++nbits < 2 + abits) return;
            op = bits >> abits; addr = bits & ((1 << abits) - 1);
            if (op == 2) { reading = true; outPos = 0; readClocks = 0; dout = 0; }
            else if (op == 1) { din = 0; dinBits = 0; }
            else if (op == 3) { if (wen) mem[addr] = (1 << wbits) - 1; note(String.format("ERASE %03X", addr)); }
            else { int sub = addr >> (abits - 2);
                if (sub == 3) { wen = true; note("EWEN"); } else if (sub == 0) { wen = false; note("EWDS"); }
                else if (sub == 2) { if (wen) Arrays.fill(mem, (1 << wbits) - 1); note("ERAL"); } else note("WRAL"); }
            if (op != 1 && op != 2) { started = false; nbits = bits = 0; }
        }
    }
    /** A Bosch C_CAN controller as in the MB91460 (16-bit big-endian registers from `base`): 32 message objects reached through the
     *  two interface register sets (IF1 at +0x10, IF2 at +0x40: CREQ, CMSK, MSK2, MSK1, ARB2, ARB1, MCTR, eight data bytes at +0x10),
     *  INTR at +0x08, NEWDT at +0x90, INTPND at +0xA0, MSGVAL at +0xB0. Frames given to receive() go into the first valid receive
     *  object that matches; a pending object raises the controller's interrupt (vector `vec`) while CTRLR has IE set. */
    static class CCan {
        final int base, vec; final int[] arb2 = new int[33], arb1 = new int[33], msk2 = new int[33], msk1 = new int[33], mctr = new int[33]; final int[][] data = new int[33][8];
        boolean busy; int rx, rxLost, rxNoObj, ifReads; final List<String> tx = new ArrayList<>(); final Map<Integer, Integer> rxById = new TreeMap<>();
        CCan(int base, int vec) { this.base = base; this.vec = vec; }
        int r16(int o) { return (theMem.loadUnsigned8(base + o, null) << 8) | theMem.loadUnsigned8(base + o + 1, null); }
        void w16(int o, int v) { busy = true; theMem.store8(base + o, (v >> 8) & 0xFF); theMem.store8(base + o + 1, v & 0xFF); busy = false; }
        void w8(int o, int v) { busy = true; theMem.store8(base + o, v & 0xFF); busy = false; }
        void store(int a, int v) {
            if (busy) return;
            int o = a - base;
            if ((o == 0x11 || o == 0x41) && v >= 1 && v <= 32) transfer(o - 0x11 + 0x10, v);
        }
        void transfer(int f, int n) {                              // f: the interface's CREQ offset
            int cmsk = r16(f + 2);
            if ((cmsk & 0x80) != 0) {                              // interface -> object
                if ((cmsk & 0x40) != 0) { msk2[n] = r16(f + 4); msk1[n] = r16(f + 6); }
                if ((cmsk & 0x20) != 0) { arb2[n] = r16(f + 8); arb1[n] = r16(f + 10); }
                if ((cmsk & 0x10) != 0) mctr[n] = r16(f + 12);
                if ((cmsk & 0x02) != 0) for (int i = 0; i < 4; i++) data[n][i] = theMem.loadUnsigned8(base + f + 0x10 + i, null);
                if ((cmsk & 0x01) != 0) for (int i = 4; i < 8; i++) data[n][i] = theMem.loadUnsigned8(base + f + 0x10 + i, null);
                if ((cmsk & 0x04) != 0) mctr[n] |= 0x0100;
                if ((mctr[n] & 0x0100) != 0 && (arb2[n] & 0xA000) == 0xA000) {     // a transmit request on a valid transmit object: sent at once
                    StringBuilder d = new StringBuilder(); for (int i = 0; i < (mctr[n] & 15) && i < 8; i++) d.append(String.format("%02X", data[n][i]));
                    if (tx.size() < 40) tx.add(String.format("tick %d: %03X %s (object %d)", ticks, (arb2[n] >> 2) & 0x7FF, d, n));
                    if (canLive != null) canLive.sent((arb2[n] >> 2) & 0x7FF, data[n], mctr[n] & 15);
                    txCount++; mctr[n] &= ~0x0100; if ((mctr[n] & 0x0800) != 0) mctr[n] |= 0x2000;
                    w16(2, (r16(2) & ~7) | 0x08);                    // STATR: TxOK
                }
            } else {                                               // object -> interface
                ifReads++;
                if ((cmsk & 0x40) != 0) { w16(f + 4, msk2[n]); w16(f + 6, msk1[n]); }
                if ((cmsk & 0x20) != 0) { w16(f + 8, arb2[n]); w16(f + 10, arb1[n]); }
                if ((cmsk & 0x10) != 0) w16(f + 12, mctr[n]);
                if ((cmsk & 0x02) != 0) for (int i = 0; i < 4; i++) w8(f + 0x10 + i, data[n][i]);
                if ((cmsk & 0x01) != 0) for (int i = 4; i < 8; i++) w8(f + 0x10 + i, data[n][i]);
                if ((cmsk & 0x08) != 0) mctr[n] &= ~0x2000;
                if ((cmsk & 0x04) != 0) mctr[n] &= ~0x8000;
            }
            update();
        }
        int txCount; long ticks;
        void update() {
            int intr = 0; long nd = 0, ip = 0, mv = 0;
            for (int n = 32; n >= 1; n--) { if ((mctr[n] & 0x2000) != 0) { intr = n; ip |= 1L << (n - 1); } if ((mctr[n] & 0x8000) != 0) nd |= 1L << (n - 1); if ((arb2[n] & 0x8000) != 0) mv |= 1L << (n - 1); }
            w16(0x08, intr); w16(0x90, (int) (nd >> 16) & 0xFFFF); w16(0x92, (int) nd & 0xFFFF); w16(0xA0, (int) (ip >> 16) & 0xFFFF); w16(0xA2, (int) ip & 0xFFFF);
            w16(0xB0, (int) (mv >> 16) & 0xFFFF); w16(0xB2, (int) mv & 0xFFFF);
            if (intr != 0 && (r16(0) & 0x02) != 0) { int icr = theMem.loadUnsigned8(0x440 + (vec - 16) / 2, null) & 0x1F | 0x10;
                if (icr != 0x1F) theIc.request(new com.nikonhacker.emu.interrupt.fr.FrInterruptRequest(vec, false, icr)); }
            else theIc.removeRequest(vec);
        }
        void receive(int id, int[] d) {
            for (int n = 1; n <= 32; n++) {
                if ((arb2[n] & 0xE000) != 0x8000) continue;        // valid, standard, receive
                int oid = (arb2[n] >> 2) & 0x7FF, mask = (mctr[n] & 0x1000) != 0 ? (msk2[n] >> 2) & 0x7FF : 0x7FF;
                if ((id & mask) != (oid & mask)) continue;
                if ((mctr[n] & 0x8000) != 0) rxLost++;
                for (int i = 0; i < 8; i++) data[n][i] = i < d.length ? d[i] : 0;
                if ((mctr[n] & 0x1000) != 0) arb2[n] = (arb2[n] & 0xE003) | (id << 2);
                mctr[n] = (mctr[n] & ~0x000F) | d.length | 0x8000 | ((mctr[n] & 0x0400) != 0 ? 0x2000 : 0);
                w16(2, (r16(2) & ~7) | 0x10);                        // STATR: RxOK
                rx++; rxById.merge(id, 1, Integer::sum); update(); return;
            }
            rxNoObj++;
        }
    }
    /** A 25-series SPI flash behind a synchronous serial channel (HUD_SPI=<channel base hex>:<chip-select port hex>:<mask hex>[:<id hex>]):
     *  selected while the chip-select port's masked bits are 0. Commands: 05 status, 9F identification, 03 read (24-bit address),
     *  0B fast read, 06 / 04 write enable / disable, 02 program, 20 / D8 erase 4K / 64K, C7 chip erase, 01 write status, AB, B9.
     *  Contents: HUD_SPI_IMAGE (a file) or all FF. Each completed command is logged. */
    static class SpiFlash {
        byte[] mem = new byte[1 << 24]; boolean sel, wen; int cmd = -1, n, addr, ab = 3; int[] id = {0x20, 0x20, 0x15}; final List<String> log = new ArrayList<>(); final Map<String, Integer> counts = new TreeMap<>();
        StringBuilder cur = new StringBuilder(); int dataBytes;
        static final boolean EEPROM = System.getenv("HUD_SPI_EEPROM") != null;        // HUD_SPI_EEPROM=1: the device is an EEPROM (a write stores the byte as given; a flash can only clear bits)
        SpiFlash() throws Exception { Arrays.fill(mem, (byte) 0xFF); String f = System.getenv("HUD_SPI_IMAGE");
            if (f != null) { byte[] b = java.nio.file.Files.readAllBytes(new File(f).toPath()); System.arraycopy(b, 0, mem, 0, Math.min(b.length, mem.length)); } }
        void select(boolean on) {
            if (on == sel) return;
            sel = on;
            if (!on && EEPROM && (cmd == 0x02 || cmd == 0x01)) wen = false;                    // a 25-series EEPROM drops its write-enable latch after each write
            if (!on && cmd >= 0) { String name = String.format("%02X", cmd); counts.merge(name, 1, Integer::sum);
                if (log.size() < 80 || log.size() < 400 && cmd != 0x03) log.add(String.format("%s%s", cur, dataBytes > 0 ? " +" + dataBytes + " data" : "")); }
            cmd = -1; n = 0; cur.setLength(0); dataBytes = 0;
        }
        int xfer(int out) {
            if (!sel) return 0xFF;
            if (cmd < 0) { cmd = out; n = 0; addr = 0; cur.append(String.format("%02X", out)); if (cmd == 0x06) wen = true; if (cmd == 0x04) wen = false; if (cmd == 0xC7 && wen) Arrays.fill(mem, (byte) 0xFF); return 0xFF; }
            n++;
            switch (cmd) {
                case 0x05: return wen ? 0x02 : 0x00;
                case 0x9F: return id[Math.min(n - 1, id.length - 1)];
                case 0x03: case 0x0B: case 0x02: case 0x20: case 0xD8:
                    if (n <= ab) { addr = (addr << 8) | out; cur.append(String.format(" %02X", out));
                        if (n == ab && wen && (cmd == 0x20 || cmd == 0xD8)) { int sz = cmd == 0x20 ? 0x1000 : 0x10000; Arrays.fill(mem, addr & ~(sz - 1) & 0xFFFFFF, (addr & ~(sz - 1) & 0xFFFFFF) + sz, (byte) 0xFF); }
                        return 0xFF; }
                    if (cmd == 0x0B && n == ab + 1) return 0xFF;
                    dataBytes++;
                    if (cmd == 0x02) { if (wen) { if (EEPROM) mem[addr & 0xFFFFFF] = (byte) out; else mem[addr & 0xFFFFFF] &= (byte) out; } addr++; return 0xFF; }
                    return mem[addr++ & 0xFFFFFF] & 0xFF;
                default: if (n <= 4) cur.append(String.format(" %02X", out)); return 0xFF;
            }
        }
    }
    static class SpiChan { SpiFlash dev; int base, csPort, csMask, rdr = 0xFF, vec, bytes; boolean rdrf; }
    static final List<SpiChan> spis = new ArrayList<>();
    static void spiFlags() {                                       // keep RDRF and TDRE in the status register as the model has them
        for (SpiChan c : spis) {
            int ssr = theMem.loadUnsigned8(c.base + 2, null), want = (ssr & ~0x18) | 0x08 | (c.rdrf ? 0x10 : 0);
            if (want != ssr) theMem.store8(c.base + 2, want);
            int icr = theMem.loadUnsigned8(0x440 + (c.vec - 16) / 2, null) & 0x1F | 0x10;
            if (c.rdrf && (ssr & 0x02) != 0 && icr != 0x1F) theIc.request(new com.nikonhacker.emu.interrupt.fr.FrInterruptRequest(c.vec, false, icr)); else theIc.removeRequest(c.vec);
        }
    }
    // the link to the other processor (HUD_LINK=<tx channel base>:<rx channel base>, the MINI cluster: 70:78): the transmit interrupt
    // stands while TIE is on, bytes written to the transmit register are kept; bytes of HUD_LINK_RX=<tick>:<hex>,... arrive in the
    // receive FIFO (count at +6) with the receive interrupt
    static final java.io.ByteArrayOutputStream linkBytes = new java.io.ByteArrayOutputStream();
    static int linkTx = -1, linkRx = -1, linkAvail, linkTxVec, linkRxVec; static final StringBuilder linkOut = new StringBuilder(); static int linkSent, linkTaken;
    static final ArrayDeque<Integer> linkIn = new ArrayDeque<>(); static final List<long[]> linkFeedAt = new ArrayList<>(); static final List<byte[]> linkFeed = new ArrayList<>();
    static int icrOf(int vec) { return theMem.loadUnsigned8(0x440 + (vec - 16) / 2, null) & 0x1F | 0x10; }
    // HUD_LINK_SOCK=<port>:<from tick>:<ticks a millisecond>: the other processor's runner (armrun.py --link-sock) connects; from that
    // tick on the two run in step: each sends the bytes it transmitted ('D' u16 length, bytes) and its time ('T' u32 ms) and waits
    // until the other's time has caught up
    static java.io.DataInputStream sockIn; static java.io.DataOutputStream sockOut; static int sockPort = -1, sockSent; static long sockFrom, sockPerMs, sockMs = -1, peerMs = -1;
    static void linkSync(long steps) throws java.io.IOException {
        if (steps < sockFrom) return;
        if (sockIn == null) { java.net.ServerSocket ss = new java.net.ServerSocket(sockPort, 1, java.net.InetAddress.getLoopbackAddress());
            System.err.println("link: waiting for the other runner on port " + sockPort + " at tick " + steps); java.net.Socket c = ss.accept(); c.setTcpNoDelay(true);
            sockIn = new java.io.DataInputStream(new java.io.BufferedInputStream(c.getInputStream())); sockOut = new java.io.DataOutputStream(new java.io.BufferedOutputStream(c.getOutputStream())); }
        long ms = (steps - sockFrom) / sockPerMs; if (ms == sockMs) return; sockMs = ms;
        byte[] all = linkBytes.toByteArray(); if (all.length > sockSent) { sockOut.writeByte('D'); sockOut.writeShort(all.length - sockSent); sockOut.write(all, sockSent, all.length - sockSent); sockSent = all.length; }
        sockOut.writeByte('T'); sockOut.writeInt((int) ms); sockOut.flush();
        while (peerMs < ms) { int t = sockIn.readUnsignedByte();
            if (t == 'T') peerMs = sockIn.readInt(); else { int n = sockIn.readUnsignedShort(); for (int i = 0; i < n; i++) linkIn.add(sockIn.readUnsignedByte()); } }
    }
    // HUD_DMA=<vector>: the FR's DMA controller (DMACA/DMACB at 200 + 8n, source/destination at 1000 + 8n, five channels) for transfers to
    // and from a serial port's data register (address below 100, low three bits 3), which the BMW F3x image uses for its link instead of
    // byte interrupts. A channel writing to the link's transmit register sends its whole block at once; one reading the link's receive
    // register takes what has arrived; other ports' blocks are only noted. End of block: DENB off, end status 011, the vector if EDIE.
    static int dmaVec = System.getenv("HUD_DMA") != null ? Integer.parseInt(System.getenv("HUD_DMA")) : -1; static final StringBuilder dmaLog = new StringBuilder(); static int dmaBlocks;
    static final long[] tmoAt = {-1, -1};
    // HUD_PIN=<hex port>:<bit>:<vector>:<period>[:<from tick>]: an input pin on an external-interrupt line that changes level every <period>
    // ticks (the 6WB's select line from the graphics unit: port 18 bit 3, vector 19); the vector is asked at each change
    static int pinPort = -1, pinBit, pinVec; static long pinPer, pinFrom, pinNext = -1; static boolean pinLevel; static int pinChanges;
    static { if (System.getenv("HUD_PIN") != null) { String[] q = System.getenv("HUD_PIN").split(":"); pinPort = Integer.parseInt(q[0], 16); pinBit = Integer.parseInt(q[1]); pinVec = Integer.parseInt(q[2]); pinPer = Long.parseLong(q[3]); pinFrom = q.length > 4 ? Long.parseLong(q[4]) : 0; } }
    static void pinSet(boolean level) {
        pinLevel = level; pinChanges++; int v = theMem.loadUnsigned8(pinPort, null); theMem.store8(pinPort, level ? v | (1 << pinBit) : v & ~(1 << pinBit));
        int eirr = pinVec < 24 ? 0x30 : 0x34; theMem.store8(eirr, theMem.loadUnsigned8(eirr, null) | (1 << ((pinVec - 16) & 7)));
        int icr = icrOf(pinVec); if (icr != 0x1F) theIc.request(new com.nikonhacker.emu.interrupt.fr.FrInterruptRequest(pinVec, false, icr));
    }
    // HUD_IPC=<tcp port>:<from tick>:<ticks a millisecond>: the BMW 6WB's link to its graphics unit (mipsrun.py --ipc-sock), run in step by
    // the millisecond. Lines and data as the firmware uses them: select in = the HUD_PIN pin (port 16 bit 2, vector 29); request out =
    // port 17 bit 5; data = the clocked serial port at 68 (what the firmware writes to 6B is its block for the next transfer, sent
    // across at the next edge of the request line (a chunk of up to 16 bytes goes at every edge, rising or falling); the other side's block is read back from 6B, count at 6E, status 6A bit 4, receive
    // interrupt = vector 68).
    // On the socket: 'L' level, 'D' u16 length + bytes, 'T' u32 milliseconds.
    static int ipcPort = -1; static long ipcFrom, ipcPerMs, ipcMs = -1, ipcPeer = -1; static java.io.DataInputStream ipcIn; static java.io.DataOutputStream ipcOut;
    static final java.io.ByteArrayOutputStream ipcTx = new java.io.ByteArrayOutputStream(), ipcQ = new java.io.ByteArrayOutputStream(); static final ArrayDeque<Integer> ipcRx = new ArrayDeque<>();
    static final boolean watchR = System.getenv("HUD_WATCHR") != null; static final java.util.HashSet<Integer> watchRPcs = new java.util.HashSet<>(); static int watchWN; static final StringBuilder watchWOut = new StringBuilder(); static long ipcNow; static boolean ipcSrq; static int ipcBlocksOut, ipcBlocksIn, ipcSel; static final StringBuilder ipcLog = new StringBuilder();
    static { if (System.getenv("HUD_IPC") != null) { String[] q = System.getenv("HUD_IPC").split(":"); ipcPort = Integer.parseInt(q[0]); ipcFrom = Long.parseLong(q[1]); ipcPerMs = Long.parseLong(q[2]); } }
    static void ipcStore(int a, int v) {
        if (a == 0x6B) ipcTx.write(v);
        if (a == 0x17) { boolean lv = (v & 0x20) != 0;
            if (lv != ipcSrq) { ipcSrq = lv;
                if (ipcTx.size() > 0) { byte[] b = ipcTx.toByteArray(); ipcTx.reset(); ipcQ.write('D'); ipcQ.write(b.length >> 8); ipcQ.write(b.length); ipcQ.write(b, 0, b.length); ipcBlocksOut++;
                    if (ipcLog.length() < 6000000) { ipcLog.append("  " + ipcNow + " out:"); for (byte x : b) ipcLog.append(String.format(" %02X", x)); ipcLog.append('\n'); } }
                if (ipcLog.length() < 6000000) ipcLog.append("  " + ipcNow + " request " + (lv ? 1 : 0) + "\n");
                ipcQ.write('L'); ipcQ.write(lv ? 1 : 0); } }
    }
    static final long ipcLag = System.getenv("HUD_IPC_LAG") != null ? Long.parseLong(System.getenv("HUD_IPC_LAG")) : 0;   // steps of slack against the other runner (see mipsrun.py MIPS_IPC_LAG)
    static void ipcPoll(long steps) throws java.io.IOException {
        if (steps < ipcFrom) return;
        ipcNow = steps;
        if (ipcIn == null) { java.net.ServerSocket ss = new java.net.ServerSocket(ipcPort, 1, java.net.InetAddress.getLoopbackAddress());
            System.err.println("ipc: waiting for the graphics unit's runner on port " + ipcPort + " at tick " + steps); java.net.Socket c = ss.accept(); c.setTcpNoDelay(true);
            ipcIn = new java.io.DataInputStream(new java.io.BufferedInputStream(c.getInputStream())); ipcOut = new java.io.DataOutputStream(new java.io.BufferedOutputStream(c.getOutputStream()));
            ipcQ.reset(); ipcQ.write('L'); ipcQ.write(ipcSrq ? 1 : 0); }     // the other side starts from the line as it stands now, not from its history (a chunk loaded ahead stays in ipcTx and goes first)
        theMem.store8(0x6E, Math.min(ipcRx.size(), 16)); int ssr = theMem.loadUnsigned8(0x6A, null); theMem.store8(0x6A, ipcRx.isEmpty() ? ssr & ~0x10 : ssr | 0x10);
        if (!ipcRx.isEmpty() && (ssr & 0x02) != 0) { int icr = icrOf(68); if (icr != 0x1F) theIc.request(new com.nikonhacker.emu.interrupt.fr.FrInterruptRequest(68, false, icr)); } else theIc.removeRequest(68);   // the port's receive interrupt (vector 68 on this chip) while a block waits
        { int eirr = pinVec < 24 ? 0x30 : 0x34; if (pinPort >= 0 && (theMem.loadUnsigned8(eirr, null) & (1 << ((pinVec - 16) & 7))) == 0) theIc.removeRequest(pinVec); }
        long ms = (steps - ipcFrom) / ipcPerMs; if (ms == ipcMs) return; ipcMs = ms;
        if (ipcTx.size() > 0) { byte[] b = ipcTx.toByteArray(); ipcTx.reset(); ipcQ.write('D'); ipcQ.write(b.length >> 8); ipcQ.write(b.length); ipcQ.write(b, 0, b.length); ipcBlocksOut++;   // a chunk loaded without a line change (the second of a block)
            if (ipcLog.length() < 6000000) { ipcLog.append("  " + ipcNow + " out:"); for (byte x : b) ipcLog.append(String.format(" %02X", x)); ipcLog.append('\n'); } }
        ipcOut.write(ipcQ.toByteArray()); ipcQ.reset(); ipcOut.writeByte('T'); ipcOut.writeInt((int) ms); ipcOut.flush();
        while (ipcPeer < ms - ipcLag) { int t = ipcIn.readUnsignedByte();
            if (t == 'T') ipcPeer = ipcIn.readInt();
            else if (t == 'L') { boolean lv = ipcIn.readUnsignedByte() != 0; ipcSel++; pinSet(lv); if (ipcLog.length() < 6000000) ipcLog.append("  " + steps + " select " + (lv ? 1 : 0) + "\n"); }
            else { int n = ipcIn.readUnsignedShort(); ipcBlocksIn++; if (ipcLog.length() < 6000000) ipcLog.append("  " + steps + " in: ");
                for (int i = 0; i < n; i++) { int v = ipcIn.readUnsignedByte(); ipcRx.add(v); if (ipcLog.length() < 6000000) ipcLog.append(String.format(" %02X", v)); } if (ipcLog.length() < 6000000) ipcLog.append('\n'); } }
    }
    static void pinPoll(long steps) {
        if (steps < pinFrom) return;
        if (pinNext < 0) pinNext = steps + pinPer;
        if (steps >= pinNext) { pinNext = steps + pinPer; pinSet(!pinLevel); }
        int eirr = pinVec < 24 ? 0x30 : 0x34; if ((theMem.loadUnsigned8(eirr, null) & (1 << ((pinVec - 16) & 7))) == 0) theIc.removeRequest(pinVec);
    }
    // HUD_FRT=<hex count register>:<vector>:<ticks a count>: a 16-bit free-running timer that counts with the run's ticks (the BMW 6WB image
    // measures all its delays on timer 0 at 1F0); at each wrap the overflow flag (bit 6 of the register 3 bytes on) is set and the vector asked
    static int frtAddr = -1, frtVec; static long frtPer = 16, frtWraps;
    static { if (System.getenv("HUD_FRT") != null) { String[] q = System.getenv("HUD_FRT").split(":"); frtAddr = Integer.parseInt(q[0], 16); frtVec = Integer.parseInt(q[1]); if (q.length > 2) frtPer = Long.parseLong(q[2]); } }
    static void frtPoll(long steps) {
        long w = steps / frtPer >> 16; int csr = frtAddr + 3, v = theMem.loadUnsigned8(csr, null);
        if (w != frtWraps) { frtWraps = w; theMem.store8(csr, v | 0x40); int icr = icrOf(frtVec); if (icr != 0x1F) theIc.request(new com.nikonhacker.emu.interrupt.fr.FrInterruptRequest(frtVec, false, icr)); }
        else if ((v & 0x40) == 0) theIc.removeRequest(frtVec);
    }
    static void dmaPoll(long steps) {
        if (sockPort >= 0) try { linkSync(steps); } catch (java.io.IOException e) { System.err.println("link: the other runner is gone (" + e + ")"); sockPort = -1; }
        for (int k = 0; k < linkFeed.size(); k++) if (linkFeedAt.get(k)[0] >= 0 && steps >= linkFeedAt.get(k)[0]) { linkFeedAt.get(k)[0] = linkFeedAt.get(k)[1] > 0 ? steps + linkFeedAt.get(k)[1] : -1; for (byte b : linkFeed.get(k)) linkIn.add(b & 0xFF); }
        if ((theMem.loadUnsigned8(0x240, null) & 0x80) == 0) return;
        { boolean any = false; for (int c = 0; c < 5; c++) any |= (theMem.load32(0x204 + 8 * c) & 0x30000) != 0; if (!any) theIc.removeRequest(dmaVec); }
        for (int p = 0; p < 2; p++) if (tmoAt[p] >= 0 && steps >= tmoAt[p]) { tmoAt[p] = -1; int tv = 36 + p, icr = icrOf(tv), csr = 0x1B7 + 8 * (tv - 32); theMem.store8(csr, theMem.loadUnsigned8(csr, null) | 0x04);
            if (icr != 0x1F) theIc.request(new com.nikonhacker.emu.interrupt.fr.FrInterruptRequest(tv, false, icr)); }
        for (int tv = 36; tv <= 37; tv++) if ((theMem.loadUnsigned8(0x1B7 + 8 * (tv - 32), null) & 0x04) == 0) theIc.removeRequest(tv);   // the timeout timers' requests go when their flag is cleared
        for (int c = 0; c < 5; c++) {
            int ca = theMem.load32(0x200 + 8 * c), cb = theMem.load32(0x204 + 8 * c); if (ca >= 0) continue;                 // DENB
            int sa = theMem.load32(0x1000 + 8 * c), da = theMem.load32(0x1004 + 8 * c), dtc = ca & 0xFFFF; if (dtc == 0) dtc = 0x10000;
            boolean toPort = da >= 0 && da < 0x100 && (da & 7) == 3, fromPort = sa >= 0 && sa < 0x100 && (sa & 7) == 3; int n = 0;
            if (toPort) { n = dtc; StringBuilder b = new StringBuilder(); int port = da == linkTx + 3 ? 0 : da == linkRx + 3 ? 1 : -1;      // on the link: a record (port index, length, bytes)
                if (port >= 0) { linkBytes.write(port); linkBytes.write(n); }
                for (int i = 0; i < n; i++) { int v = theMem.loadUnsigned8(sa + i, null); if (port >= 0) { linkSent++; linkBytes.write(v); } if (i < 64) b.append(String.format("%02X", v)); }
                if (dmaLog.length() < 6000) dmaLog.append(String.format("  tick %d: channel %d sends %d bytes from %06X to %02X: %s\n", steps, c, n, sa, da, b)); sa += n; }
            else if (fromPort) { int port = sa == linkTx + 3 ? 0 : sa == linkRx + 3 ? 1 : -1; if (port < 0 || linkIn.size() < 2) continue;
                Integer[] q = linkIn.toArray(new Integer[0]); if (q[0] != port || q.length < 2 + q[1]) continue;                // the next whole record, if it is for this port
                n = Math.min(dtc, q[1]); linkIn.poll(); linkIn.poll();
                for (int i = 0; i < q[1]; i++) { int v = linkIn.poll(); if (i < n) { theMem.store8(da + i, v); linkTaken++; } }
                tmoAt[port] = steps + 100000;                               // the port's receive-timeout timer (reload timer 4 or 5) runs out 2 ms after the last byte: the driver hands the block on from there
                if (dmaLog.length() < 6000) dmaLog.append(String.format("  tick %d: channel %d takes %d bytes from %02X to %06X\n", steps, c, n, sa, da)); da += n; }
            else continue;
            dtc -= n; theMem.store32(0x1000 + 8 * c, sa); theMem.store32(0x1004 + 8 * c, da);
            if (dtc > 0) { theMem.store32(0x200 + 8 * c, (ca & 0xFFFF0000) | (dtc & 0xFFFF)); continue; }
            theMem.store32(0x200 + 8 * c, ca & 0x7FFF0000); theMem.store32(0x204 + 8 * c, (cb & ~0x70000) | 0x30000); dmaBlocks++;
            if ((cb & 0x80000) != 0) { int icr = icrOf(dmaVec); if (icr != 0x1F) theIc.request(new com.nikonhacker.emu.interrupt.fr.FrInterruptRequest(dmaVec, false, icr)); }
        }
    }
    static void linkPoll(long steps) {
        if (sockPort >= 0) try { linkSync(steps); } catch (java.io.IOException e) { System.err.println("link: the other runner is gone (" + e + ")"); sockPort = -1; }
        for (int k = 0; k < linkFeed.size(); k++) if (linkFeedAt.get(k)[0] >= 0 && steps >= linkFeedAt.get(k)[0]) { linkFeedAt.get(k)[0] = linkFeedAt.get(k)[1] > 0 ? steps + linkFeedAt.get(k)[1] : -1; for (byte b : linkFeed.get(k)) linkIn.add(b & 0xFF); }
        int txv = linkTxVec, rxv = linkRxVec;
        if ((theMem.loadUnsigned8(linkTx + 2, null) & 0x01) != 0) { int icr = icrOf(txv); if (icr != 0x1F) theIc.request(new com.nikonhacker.emu.interrupt.fr.FrInterruptRequest(txv, false, icr)); } else theIc.removeRequest(txv);
        if (linkAvail == 0 && !linkIn.isEmpty()) { linkAvail = Math.min(linkIn.size(), 16); theMem.store8(linkRx + 6, linkAvail); }
        int ssr = theMem.loadUnsigned8(linkRx + 2, null);
        if (linkAvail > 0) { if ((ssr & 0x10) == 0) theMem.store8(linkRx + 2, ssr | 0x10); int icr = icrOf(rxv); if ((ssr & 0x02) != 0 && icr != 0x1F) theIc.request(new com.nikonhacker.emu.interrupt.fr.FrInterruptRequest(rxv, false, icr)); }
        else { if ((ssr & 0x10) != 0) theMem.store8(linkRx + 2, ssr & ~0x10); theIc.removeRequest(rxv); }
    }
    static CCan can;
    static Eeprom93 eeprom;
    static final int eePort = System.getenv("HUD_EE_PORT") != null ? Integer.parseInt(System.getenv("HUD_EE_PORT"), 16) : -1;

    public static void main(String[] args) throws Exception {
        if (eePort >= 0) eeprom = new Eeprom93();
        if (System.getenv("HUD_SPI") != null) for (String spec : System.getenv("HUD_SPI").split(",")) {   // <channel base>:<cs port>:<mask>[:<id>[:<address bytes>[:<image>]]]
            String[] q = spec.split(":"); SpiChan c = new SpiChan(); c.base = Integer.parseInt(q[0], 16); c.csPort = Integer.parseInt(q[1], 16); c.csMask = Integer.parseInt(q[2], 16);
            c.dev = new SpiFlash(); if (q.length > 3 && q[3].length() == 6) for (int k = 0; k < 3; k++) c.dev.id[k] = Integer.parseInt(q[3].substring(2 * k, 2 * k + 2), 16);
            if (q.length > 4 && !q[4].isEmpty()) c.dev.ab = Integer.parseInt(q[4]);
            if (q.length > 5) { byte[] b = java.nio.file.Files.readAllBytes(new File(q[5]).toPath()); System.arraycopy(b, 0, c.dev.mem, 0, Math.min(b.length, c.dev.mem.length)); }
            c.vec = 54 + 2 * ((c.base - 0x40) / 8); spis.add(c); }
        if (System.getenv("HUD_LINK") != null) { String[] q = System.getenv("HUD_LINK").split(":"); linkTx = Integer.parseInt(q[0], 16); linkRx = Integer.parseInt(q[1], 16);
            linkTxVec = q.length > 2 ? Integer.parseInt(q[2]) : 55 + 2 * ((linkTx - 0x40) / 8); linkRxVec = q.length > 3 ? Integer.parseInt(q[3]) : 54 + 2 * ((linkRx - 0x40) / 8);
            if (System.getenv("HUD_LINK_SOCK") != null) { String[] t = System.getenv("HUD_LINK_SOCK").split(":"); sockPort = Integer.parseInt(t[0]); sockFrom = Long.parseLong(t[1]); sockPerMs = Long.parseLong(t[2]); sockSent = 0; }
            if (System.getenv("HUD_LINK_RX") != null) for (String f : System.getenv("HUD_LINK_RX").split(",")) { String[] t = f.split(":"); String[] tp = t[0].split("\\+"); linkFeedAt.add(new long[]{Long.parseLong(tp[0]), tp.length > 1 ? Long.parseLong(tp[1]) : 0});   // <tick>[+<period>]: repeated
                byte[] b = new byte[t[1].length() / 2]; for (int k = 0; k < b.length; k++) b[k] = (byte) Integer.parseInt(t[1].substring(2 * k, 2 * k + 2), 16); linkFeed.add(b); } }
        int base = Integer.parseInt(args[1], 16); long max = Long.parseLong(args[2]);
        MasterClock clock = new MasterClock(); Platform platform = new Platform(clock);
        DebuggableMemory mem = new DebuggableMemory(false); mem.setLogMemoryMessages(false); platform.setMemory(mem);
        mem.loadFile(new File(args[0]), base, false);
        imgLo = base; imgHi = base + (int) new File(args[0]).length();
        int reset = System.getenv("HUD_ENTRY") != null ? Integer.parseInt(System.getenv("HUD_ENTRY"), 16) : mem.load32(base + 0x3FC);
        cpu = new FrCPUState(reset); platform.setCpuState(cpu);
        FrInterruptController ic = new FrInterruptController(platform); platform.setInterruptController(ic);
        theIc = ic; theMem = mem;
        FrEmulator emu = new FrEmulator(platform);
        emu.setOutputOptions(EnumSet.noneOf(OutputOption.class));
        emu.clearBreakConditions(); emu.setContext(mem, cpu, ic);
        // HUD_WATCHW=<lo>-<hi>,...: every write to these RAM addresses with its tick and pc (the first 600)
        if (System.getenv("HUD_WATCHW") != null) { final List<int[]> ww = new ArrayList<>(); for (String r : System.getenv("HUD_WATCHW").split(",")) { String[] ab = r.split("-"); ww.add(new int[]{Integer.parseInt(ab[0], 16), Integer.parseInt(ab[ab.length - 1], 16)}); }
            mem.addActivityListener(new Abstract8BitMemoryActivityListener() {
                public boolean matches(int a) { for (int[] r : ww) if (a >= r[0] && a <= r[1]) return true; return false; }
                public boolean isReadOnly() { return false; }
                public Byte onLoadData8(byte[] page, int a, byte v, DebuggableMemory.AccessSource s) { if (watchR && watchRPcs.add((cpu.pc << 4) ^ a ^ (cpu.getReg(FrCPUState.RP) << 12) ^ (theMem.load32(cpu.getReg(14) + 4) * 31)) && watchRPcs.size() < 300) watchWOut.append(String.format("  %d pc %05X (return %05X, caller's return %05X, r4 %05X r5 %05X) reads %05X (%02X)\n", now, cpu.pc, cpu.getReg(FrCPUState.RP), theMem.load32(cpu.getReg(14) + 4), cpu.getReg(4), cpu.getReg(5), a, v & 0xFF)); return null; }   // HUD_WATCHR=1: the readers too, once per place
                public void onLoadInstruction8(byte[] p, int a, byte v, DebuggableMemory.AccessSource s) { }
                public void onLoadInstruction16(byte[] p, int a, int v, DebuggableMemory.AccessSource s) { }
                public void onLoadInstruction32(byte[] p, int a, int v, DebuggableMemory.AccessSource s) { }
                public void onStore8(byte[] page, int a, byte v, DebuggableMemory.AccessSource s) { if (watchWN++ < 600) watchWOut.append(String.format("  %d pc %05X (return %05X): %05X=%02X\n", now, cpu.pc, cpu.getReg(FrCPUState.RP), a, v & 0xFF)); }
            }); }
        mem.addActivityListener(new Abstract8BitMemoryActivityListener() {
            public boolean matches(int a) { return isIo(a); }
            public boolean isReadOnly() { return false; }
            public Byte onLoadData8(byte[] page, int a, byte v, DebuggableMemory.AccessSource s) {
                io.computeIfAbsent(a, k -> new int[]{0, 0, -1, -1})[0]++;
                if (late) lateIo.computeIfAbsent(a, k -> new int[2])[0]++;
                if (a == traceAddr && trace.length() < 6000) trace.append(String.format("r%02X ", v & 0xFF));
                if (a >= 0x80 && a <= 0x87) { int c = (a - 0x80) >> 1;         // a reload counter counts down: each read of its high byte is some time later
                    if ((a & 1) == 0) bgr[c] = Math.max(bgr[c] - 0x800, 0);
                    return (byte) ((a & 1) == 0 ? bgr[c] >> 8 : bgr[c]); }
                if (frtAddr >= 0 && (a == frtAddr || a == frtAddr + 1)) { int cnt = (int) (now / frtPer) & 0xFFFF; return (byte) (a == frtAddr ? cnt >> 8 : cnt); }   // HUD_FRT: a free-running timer's count
                int n = ipcPort >= 0 && a >= 0x68 && a < 0x70 || dmaVec >= 0 && (a >= 0x200 && a < 0x248 || a >= 0x1000 && a < 0x1028 || a >= 0x70 && a < 0x80) ? 0 : streak.merge(a, 1, Integer::sum);   // modelled with HUD_DMA: never flipped
                if (n == 3000 && forced.add(a)) events.add(String.format("pc %06X polls %05X (value %02X): inverted from here", cpu.pc, a, v & 0xFF));
                if (a == linkRx + 3 && linkRx >= 0 && dmaVec < 0) { int b = linkIn.isEmpty() ? 0 : linkIn.poll(); if (linkAvail > 0) { linkAvail--; linkTaken++; theMem.store8(linkRx + 6, linkAvail); } return (byte) b; }
                if (ipcPort >= 0 && a == 0x6B) return (byte) (ipcRx.isEmpty() ? 0 : ipcRx.poll());
                { int v_ = -1; for (SpiChan c : spis) if (a == c.base + 3) { c.rdrf = false; spiDirty = true; v_ = v_ < 0 ? c.rdr : v_ & c.rdr; }   // several devices on one channel: the unselected ones give FF
                  if (v_ >= 0) return (byte) v_; }
                if (a == eePort && eeprom != null) return (byte) ((v & ~8) | (eeprom.dout << 3));
                return forced.contains(a) && (n / 3000) % 2 == 1 ? (byte) ~v : null;
            }
            // wider reads go through the byte rule, so that a forced or modelled byte also shows in a 16- or 32-bit load
            public Integer onLoadData16(byte[] page, int a, int v, DebuggableMemory.AccessSource s) {
                Byte h = onLoadData8(page, a, (byte) (v >>> 8), s), l = onLoadData8(page, a + 1, (byte) v, s);
                return h == null && l == null ? null : (((h != null ? h : (byte) (v >>> 8)) & 0xFF) << 8) | ((l != null ? l : (byte) v) & 0xFF);
            }
            public Integer onLoadData32(byte[] page, int a, int v, DebuggableMemory.AccessSource s) {
                Integer h = onLoadData16(page, a, v >>> 16, s), l = onLoadData16(page, a + 2, v & 0xFFFF, s);
                return h == null && l == null ? null : ((h != null ? h : v >>> 16) << 16) | (l != null ? l : v & 0xFFFF);
            }
            public void onLoadInstruction8(byte[] p, int a, byte v, DebuggableMemory.AccessSource s) { }
            public void onLoadInstruction16(byte[] p, int a, int v, DebuggableMemory.AccessSource s) { }
            public void onLoadInstruction32(byte[] p, int a, int v, DebuggableMemory.AccessSource s) { }
            public void onStore8(byte[] page, int a, byte v, DebuggableMemory.AccessSource s) {
                int[] e = io.computeIfAbsent(a, k -> new int[]{0, 0, -1, -1});
                e[1]++; if (e[2] < 0) e[2] = v & 0xFF; e[3] = v & 0xFF; streak.put(a, 0);
                if (late) { int[] t = lateIo.computeIfAbsent(a, k -> new int[2]); t[1]++; if (lateW.length() < 1500 && t[1] <= 3) lateW.append(String.format("%05X=%02X@%05X ", a, v & 0xFF, cpu.pc)); }
                if (a == traceAddr && trace.length() < 6000) trace.append(String.format("W%02X ", v & 0xFF));
                for (int[] r : traceW) if (a >= r[0] && a <= r[1] && now >= traceWFrom && traceWOut.length() < 5000) { traceWOut.append(String.format("%03X=%02X ", a, v & 0xFF)); break; }
                if (a == eePort && eeprom != null) eeprom.write(v & 0xFF);
                if ((a == 0xC011 || a == 0xC051) && v != 0) {                // C_CAN: a message object written through interface 1 or 2
                    int b = a - 0x11, cmsk = u16(b + 0x12), arb2 = u16(b + 0x18), arb1 = u16(b + 0x1A), msk2 = u16(b + 0x14), msk1 = u16(b + 0x16), mctr = u16(b + 0x1C);
                    if ((cmsk & 0x80) != 0 && (cmsk & 0x20) != 0) {            // write, with the arbitration bits
                        boolean val = (arb2 & 0x8000) != 0, xtd = (arb2 & 0x4000) != 0, tx = (arb2 & 0x2000) != 0;
                        int id = xtd ? ((arb2 & 0x1FFF) << 16) | arb1 : (arb2 >> 2) & 0x7FF, mask = xtd ? ((msk2 & 0x1FFF) << 16) | msk1 : (msk2 >> 2) & 0x7FF;
                        canObjs.put(v & 0xFF, String.format("obj %2d %s %s id %03X mask %03X dlc %d%s%s", v & 0xFF, val ? "on " : "off", tx ? "TX" : "RX", id, mask, mctr & 15,
                                (mctr & 0x1000) != 0 ? " umask" : "", (mctr & 0x0400) != 0 ? " rxint" : (mctr & 0x0800) != 0 ? " txint" : ""));
                    }
                }
                if (a == 0xC007) canBtr = String.format("BTR %04X, BRPE %04X, CTRL %04X", u16(0xC006), u16(0xC00C), u16(0xC000));
                if (can != null && a >= can.base && a < can.base + 0x100) can.store(a, v & 0xFF);
                if (a == 0x1A4 && adcOn && !adcBusy) {                        // ADCS1: STRT (bit 1) starts a conversion, INT (bit 6) is its end
                    if ((v & 0x02) != 0) adcDue = now + 400;
                    if ((v & 0x40) == 0) theIc.removeRequest(134);
                }
                if (a >= 0x3F0 && a <= 0x3FB) bsdPending = a;               // the bit search module: BSD0 3F0, BSD1 3F4, BSDC 3F8 -> BSRR 3FC
                if (a >= 0x80 && a <= 0x87) { int c = (a - 0x80) >> 1; bgr[c] = (a & 1) == 0 ? (bgr[c] & 0xFF) | ((v & 0xFF) << 8) : (bgr[c] & 0xFF00) | (v & 0xFF); }
                if (ipcPort >= 0 && (a == 0x6B || a == 0x17 || a == 0x6F)) ipcStore(a, v & 0xFF);
                if (a == linkTx + 3 && linkTx >= 0) { linkSent++; linkBytes.write(v & 0xFF); if (linkOut.length() < 6000) linkOut.append(String.format("%02X ", v & 0xFF)); }
                for (SpiChan c : spis) {
                    if (a == c.csPort) c.dev.select((v & c.csMask) == 0);
                    if (a == c.base + 3) { c.rdr = c.dev.xfer(v & 0xFF); c.rdrf = true; c.bytes++; spiDirty = true; }
                    if (a == c.base + 2) spiDirty = true;
                }
                if (a == 0x38) {                                             // DICR, the delayed interrupt (vector 63): the kernel's task switch
                    if ((v & 1) != 0) { int icr = page63(); if (icr != 0x1F && theIc.request(new com.nikonhacker.emu.interrupt.fr.FrInterruptRequest(63, false, icr))) { delayed++; if (switchTicks.size() < 4000) switchTicks.add(now); } }
                    else theIc.removeRequest(63);
                }
            }
        });
        System.out.printf("reset vector %06X, table base %06X%n", reset, base);
        long irqStart = System.getenv("HUD_IRQ_START") != null ? Long.parseLong(System.getenv("HUD_IRQ_START")) : 0;   // interrupts only once the firmware has set itself up
        if (adcOn) for (String kv : System.getenv("HUD_ADC").split(",")) { if (kv.isEmpty()) continue; String[] x = kv.split("="); adcVal.put(x.length > 1 ? Integer.parseInt(x[0]) : -1, Integer.parseInt(x[x.length - 1], 16)); }
        String[] fr = System.getenv("HUD_CAN") != null ? System.getenv("HUD_CAN").split(";") : new String[0];
        if (System.getenv("HUD_CAN_FILE") != null) {                     // one frame a line, the same form; '#' starts a comment
            List<String> l = new ArrayList<>(java.util.Arrays.asList(fr));
            for (String x : java.nio.file.Files.readAllLines(new File(System.getenv("HUD_CAN_FILE")).toPath())) { x = x.replaceAll("#.*", "").trim(); if (!x.isEmpty()) l.add(x); }
            fr = l.toArray(new String[0]); }
        // "<id>=<hex data>/<period>[+<offset>][!a<byte>][!k<hex data id>]": !a = the low four bits of that byte count 0..14 (alive counter),
        // !k = byte 0 is the CRC-8 (polynomial 1D, started with the data identifier's two bytes) of the bytes after it
        int[] frAlive = new int[fr.length], frKey = new int[fr.length], frCnt = new int[fr.length]; int[] crcT = new int[256];
        for (int i = 0; i < 256; i++) { int c = i; for (int b = 0; b < 8; b++) c = (c & 0x80) != 0 ? ((c << 1) ^ 0x1D) & 0xFF : (c << 1) & 0xFF; crcT[i] = c; }
        for (int k = 0; k < fr.length; k++) { frAlive[k] = -1; frKey[k] = -1; String[] o = fr[k].split("!"); fr[k] = o[0];
            for (int i = 1; i < o.length; i++) { if (o[i].startsWith("a")) frAlive[k] = Integer.parseInt(o[i].substring(1)); else if (o[i].startsWith("k")) frKey[k] = Integer.parseInt(o[i].substring(1), 16); } }
        int[] frId = new int[fr.length]; long[] frPer = new long[fr.length], frOff = new long[fr.length]; int[][] frData = new int[fr.length][];
        for (int k = 0; k < fr.length; k++) { String[] p1 = fr[k].split("/"), p2 = p1[0].split("="), p3 = p1[1].split("\\+");
            frId[k] = Integer.parseInt(p2[0], 16); frData[k] = new int[p2[1].length() / 2]; for (int i = 0; i < frData[k].length; i++) frData[k][i] = Integer.parseInt(p2[1].substring(2 * i, 2 * i + 2), 16);
            frPer[k] = Long.parseLong(p3[0]); frOff[k] = p3.length > 1 ? Long.parseLong(p3[1]) : 0; }
        if (System.getenv("HUD_CAN_SWEEP") != null) {                    // "<lo>-<hi>=<hex data>/<period>": one frame of each identifier in turn
            String[] p1 = System.getenv("HUD_CAN_SWEEP").split("/"), p2 = p1[0].split("="), p3 = p2[0].split("-");
            swId = Integer.parseInt(p3[0], 16); swHi = Integer.parseInt(p3[1], 16); swPer = Long.parseLong(p1[1]);
            swData = new int[p2[1].length() / 2]; for (int i = 0; i < swData.length; i++) swData[i] = Integer.parseInt(p2[1].substring(2 * i, 2 * i + 2), 16);
        }
        if (System.getenv("HUD_CAN_LIVE") != null) canLive = new CanLive(System.getenv("HUD_CAN_LIVE"), Long.parseLong(System.getenv().getOrDefault("HUD_CAN_GAP", "12500")));
        if (System.getenv("HUD_CAN_MODEL") != null || fr.length > 0 || swPer > 0 || canLive != null) can = new CCan(0xC000, 48);
        int bsdStale = 0;
        int dbgPc = -1, dbgN = 0; long dbgFrom = System.getenv("HUD_DBG_FROM") != null ? Long.parseLong(System.getenv("HUD_DBG_FROM")) : 0; int dbgEvery = System.getenv("HUD_DBG_EVERY") != null ? Integer.parseInt(System.getenv("HUD_DBG_EVERY")) : 1; List<Integer> dbgAddrs = new ArrayList<>();
        int dbgMax = System.getenv("HUD_DBG_MAX") != null ? Integer.parseInt(System.getenv("HUD_DBG_MAX")) : 40, dbgR4 = System.getenv("HUD_DBG_R4") != null ? Integer.parseInt(System.getenv("HUD_DBG_R4"), 16) : -1;   // HUD_DBG_R4=<hex>: only when R4 has that value
        if (System.getenv("HUD_DBG") != null) { String[] q = System.getenv("HUD_DBG").split(","); dbgPc = Integer.parseInt(q[0], 16); for (int i = 1; i < q.length; i++) dbgAddrs.add(Integer.parseInt(q[i], 16)); }
        long pcFrom = -1, pcCount = 0; int pcLast = -1; StringBuilder pcTrace = new StringBuilder();
        if (System.getenv("HUD_PCTRACE") != null) { String[] t = System.getenv("HUD_PCTRACE").split(":"); pcFrom = Long.parseLong(t[0]); pcCount = Long.parseLong(t[1]); }
        Map<Integer, Integer> taken = new TreeMap<>(), asked = new TreeMap<>();
        Map<Integer, Integer> handlers = new HashMap<>();
        List<Integer> vecs = new ArrayList<>(); int lastTbr = -1;
        for (int k = 3; k + 1 < args.length; k += 2) vecs.add(Integer.parseInt(args[k]));
        int[] pokeA = null, pokeV = null; long pokeFrom = 0;
        // HUD_HASH_HALF=<hex pc>: at that compare (R2 = a table value, R9 = the value received) only the upper 16 bits decide. For the 6WB gear
        // indicator's checksum (AFE54): its lower half is the display controller's own measurement, whose rule the graphics unit's runner cannot give
        int halfPc = System.getenv("HUD_HASH_HALF") != null ? Integer.parseInt(System.getenv("HUD_HASH_HALF"), 16) : -1;
        long onceAt = -1; int[] onceA = null, onceV = null;      // HUD_POKE_ONCE=@<tick>,<hex address>=<hex byte>,...: written one time at that tick
        if (System.getenv("HUD_POKE_ONCE") != null) { String[] q = System.getenv("HUD_POKE_ONCE").split(","); List<int[]> l = new ArrayList<>();
            for (String x : q) { if (x.startsWith("@")) { onceAt = Long.parseLong(x.substring(1)); continue; } String[] ab = x.split("="); l.add(new int[]{Integer.parseInt(ab[0], 16), Integer.parseInt(ab[1], 16)}); }
            onceA = new int[l.size()]; onceV = new int[l.size()]; for (int k = 0; k < onceA.length; k++) { onceA[k] = l.get(k)[0]; onceV[k] = l.get(k)[1]; } }
        if (System.getenv("HUD_POKE") != null) { String[] q = System.getenv("HUD_POKE").split(","); List<int[]> l = new ArrayList<>();   // [@<from tick>,]<hex address>=<hex byte>,...
            for (String x : q) { if (x.startsWith("@")) { pokeFrom = Long.parseLong(x.substring(1)); continue; } String[] ab = x.split("="); l.add(new int[]{Integer.parseInt(ab[0], 16), Integer.parseInt(ab[1], 16)}); }
            pokeA = new int[l.size()]; pokeV = new int[l.size()]; for (int k = 0; k < pokeA.length; k++) { pokeA[k] = l.get(k)[0]; pokeV[k] = l.get(k)[1]; } }
        int romLo = -1, romHi = -1; Map<Integer, Integer> romCalls = new TreeMap<>();                    // HUD_ROM=<lo>-<hi>: calls into this range (boot ROM the files lack) return at once
        if (System.getenv("HUD_ROM") != null) { String[] q = System.getenv("HUD_ROM").split("-"); romLo = Integer.parseInt(q[0], 16); romHi = Integer.parseInt(q[1], 16); }
        int[] ring = new int[32]; int ringN = 0, resets = 0;
        int nv = (args.length - 3) / 2; long[] vPer = new long[nv], vNext = new long[nv]; int[] vNum = new int[nv];
        for (int k = 3, vi = 0; k + 1 < args.length; k += 2, vi++) { vNum[vi] = Integer.parseInt(args[k]); vPer[vi] = Long.parseLong(args[k + 1]); vNext[vi] = Math.max(irqStart, 0) / vPer[vi] * vPer[vi] + vPer[vi] - 1; if (vNext[vi] < irqStart) vNext[vi] += vPer[vi]; }
        long[] frNext = new long[fr.length]; for (int k = 0; k < fr.length; k++) frNext[k] = irqStart + frOff[k];
        long vMin = 0, frMin = 0; int[] hPc = new int[vecs.size()];
        long swNext = irqStart; int dlPc = -1, dlReg = 0; long dlSkipped = 0; boolean dlOn = System.getenv("HUD_NO_DELAY_SKIP") == null;
        Map<Integer, Integer> hot = new HashMap<>(); long steps = 0; String stop = "step limit";
        try {
            for (; steps < max; steps++) {
                { int bkt = cpu.pc & ~0xFF; if (bkt != ring[ringN & 31]) ring[++ringN & 31] = bkt; }
                if (romLo >= 0 && cpu.pc >= romLo && cpu.pc < romHi) { romCalls.merge(cpu.pc, 1, Integer::sum); cpu.pc = cpu.getReg(FrCPUState.RP); }   // a call into the chip's boot ROM: returns at once
                if (cpu.pc < 0x20000 || cpu.pc >= imgHi) {                  // out of the image: a jump through the reset vector, whose boot block the files lack
                    StringBuilder q = new StringBuilder(); for (int k = 31; k >= 1; k--) q.append(String.format("%06X ", ring[(ringN - k) & 31]));
                    if (resets < 6) events.add(String.format("tick %d: pc %06X outside the image (tbr %06X), taken as a reset; before it: %s", steps, cpu.pc, cpu.getReg(FrCPUState.TBR), q));
                    if (++resets > 20) { stop = "more than 20 resets"; break; }
                    cpu.reset(); cpu.pc = reset; for (int v = 16; v < 256; v++) ic.removeRequest(v);
                    bgr[0] = bgr[1] = bgr[2] = bgr[3] = 0; linkAvail = 0;
                }
                if (steps >= pcFrom && steps < pcFrom + pcCount) { int bkt = cpu.pc & ~0x3F; if (bkt != pcLast) { pcLast = bkt; pcTrace.append(String.format("%06X ", bkt)); } }
                if (!late && steps >= irqStart && irqStart > 0) late = true;
                if (cpu.pc == dlPc) {                                       // the counted delay loop: carried out at once, as far as the next device poll (every 256 ticks)
                    long left = (cpu.getReg(dlReg) & 0xFFFFFFFFL) - 1, room = ((steps | 0xFF) - steps) / 4, kk = Math.min(left, room);
                    if (kk > 0) { cpu.setReg(dlReg, (int) (cpu.getReg(dlReg) - kk)); steps += 4 * kk; dlSkipped += 4 * kk; }
                } else if ((steps & 0x3FF) == 0 && dlOn && dlPc < 0) {     // found by its bytes: ADD2 #-1,Ri; CMP #0,Ri; BEQ +1; BRA -4
                    int a = cpu.pc & ~1;
                    for (int q = a - 6; q <= a; q += 2) if (mem.loadUnsigned8(q, null) == 0xA5 && (mem.loadUnsigned8(q + 1, null) & 0xF0) == 0xF0 && mem.loadUnsigned8(q + 2, null) == 0xA8 && mem.loadUnsigned8(q + 3, null) == (mem.loadUnsigned8(q + 1, null) & 0x0F)
                        && mem.loadUnsigned8(q + 4, null) == 0xE2 && mem.loadUnsigned8(q + 5, null) == 0x01 && mem.loadUnsigned8(q + 6, null) == 0xE0 && mem.loadUnsigned8(q + 7, null) == 0xFC) { dlPc = q; dlReg = mem.loadUnsigned8(q + 1, null) & 0x0F; }
                }
                if ((steps & 0x3FF) == 0) hot.merge(cpu.pc & ~0xFF, 1, Integer::sum);
                if (steps >= vMin) for (int vi = 0; vi < nv; vi++) {         // "<vector> <period in ticks>" pairs: a periodic interrupt request
                    if (steps >= vNext[vi]) {
                        vNext[vi] += vPer[vi]; vMin = Long.MAX_VALUE; for (long x : vNext) vMin = Math.min(vMin, x);
                        int n = vNum[vi];
                        int icr = mem.loadUnsigned8(0x440 + (n - 16) / 2, null) & 0x1F | 0x10;      // MB91460: one level register for two vectors
                        asked.merge(n, 1, Integer::sum);
                        if (n >= 16 && n <= 31) { int eirr = n < 24 ? 0x30 : 0xD0; mem.store8(eirr, mem.loadUnsigned8(eirr, null) | (1 << ((n - 16) & 7))); }   // an external interrupt: its request flag
                        if (n >= 32 && n <= 39) { int csr = 0x1B7 + 8 * (n - 32); mem.store8(csr, mem.loadUnsigned8(csr, null) | 0x04); }   // a reload timer: its underflow flag
                        if (icr != 0x1F && ic.request(new com.nikonhacker.emu.interrupt.fr.FrInterruptRequest(n, false, icr))) taken.merge(n, 1, Integer::sum);
                    }
                }
                if (cpu.pc == halfPc) cpu.setReg(2, (cpu.getReg(2) & 0xFFFF0000) | (cpu.getReg(9) & 0xFFFF));
                if (dbgPc >= 0 && cpu.pc == dbgPc && steps >= dbgFrom && (dbgR4 < 0 || cpu.getReg(4) == dbgR4) && dbgN++ % dbgEvery == 0 && dbgN < dbgMax * dbgEvery) { StringBuilder q = new StringBuilder(String.format("tick %d at %06X (sp %06X ilm %d) r4-r7 %X %X %X %X rp %06X:", steps, dbgPc, cpu.getReg(15), cpu.getILM(), cpu.getReg(4), cpu.getReg(5), cpu.getReg(6), cpu.getReg(7), cpu.getReg(FrCPUState.RP)));
                    for (int ad : dbgAddrs) q.append(String.format(" %05X=%04X", ad, (mem.loadUnsigned8(ad, null) << 8) | mem.loadUnsigned8(ad + 1, null))); System.out.println(q); }
                if (bsdPending >= 0 && (bsdPending & 3) == 3) bitSearch(); else if (bsdPending >= 0 && bsdStale++ > 2) { bsdStale = 0; bitSearch(); }
                if (spiDirty) { spiDirty = false; spiFlags(); }
                if (linkTx >= 0 && dmaVec < 0 && (steps & 0x1FF) == 0) linkPoll(steps);
                if (dmaVec >= 0 && (steps & 0x1FF) == 0) dmaPoll(steps);
                if (frtAddr >= 0 && (steps & 0xFF) == 0) frtPoll(steps);
                if (pinPort >= 0 && pinPer > 0 && (steps & 0xFF) == 0) pinPoll(steps);
                if (ipcPort >= 0 && (steps & 0xFF) == 0) try { ipcPoll(steps); } catch (java.io.IOException e) { System.err.println("ipc: the other runner is gone (" + e + ")"); ipcPort = -1; }
                if (onceA != null && steps >= onceAt) { for (int k = 0; k < onceA.length; k++) mem.store8(onceA[k], onceV[k]); onceA = null; System.out.println("poked once at tick " + steps); }
                if (pokeA != null && (steps & 0xFF) == 0 && steps >= pokeFrom) for (int k = 0; k < pokeA.length; k++) mem.store8(pokeA[k], pokeV[k]);   // HUD_POKE: bytes held in RAM
                now = steps; if (adcDue >= 0 && steps >= adcDue) { adcDue = -1; adcDone(); }
                if (can != null) { can.ticks = steps;
                    if (steps >= frMin) for (int k = 0; k < frId.length; k++) if (steps >= frNext[k]) { frNext[k] += frPer[k]; frMin = Long.MAX_VALUE; for (long x : frNext) frMin = Math.min(frMin, x);
                        int[] d = frData[k];
                        if (frAlive[k] >= 0) { d[frAlive[k]] = (d[frAlive[k]] & 0xF0) | frCnt[k]; frCnt[k] = (frCnt[k] + 1) % 15; }
                        if (frKey[k] >= 0) { int c = crcT[crcT[frKey[k] & 0xFF] ^ (frKey[k] >> 8)]; for (int i = 1; i < d.length; i++) c = crcT[c ^ d[i]]; d[0] = c; }
                        can.receive(frId[k], d); } }
                if (canLive != null && steps >= irqStart && (steps & 0x3FF) == 0) { int[] f = canLive.poll(steps);       // HUD_CAN_LIVE: what the run's CAN port has received
                    if (f != null) can.receive(f[0], Arrays.copyOfRange(f, 1, f.length)); }
                if (can != null && swPer > 0 && steps >= swNext && swId <= swHi) { swNext += swPer; swAt.put(steps, swId); can.receive(swId++, swData); }
                if (!vecs.isEmpty()) { int tbr = (steps & 0xFF) == 0 ? cpu.getReg(FrCPUState.TBR) : lastTbr;   // the handler runs: its source is served (no timer model keeps the line up); the vector base, which moves only at start-up, is looked at every 256 ticks
                    if (tbr != lastTbr) { lastTbr = tbr; for (int i = 0; i < hPc.length; i++) hPc[i] = mem.load32(tbr + 0x3FC - 4 * vecs.get(i)); }
                    int pcNow = cpu.pc; for (int i = 0; i < hPc.length; i++) if (hPc[i] == pcNow) ic.removeRequest(vecs.get(i)); }
                if (emu.onClockTick() != null) { stop = "break condition"; break; }
            }
        } catch (Throwable t) { stop = t.getClass().getSimpleName() + ": " + t.getMessage(); }
        System.out.printf("stopped after %d ticks at pc %06X (%s); tbr %06X sp %06X%n", steps, cpu.pc, stop, cpu.getReg(FrCPUState.TBR), cpu.getReg(15));
        if (dlPc >= 0) System.out.printf("delay loop at %06X (r%d): %d ticks carried out at once%n", dlPc, dlReg, dlSkipped);
        for (String e : events) System.out.println("  " + e);
        if (traceWOut.length() > 0) System.out.println("writes in order: " + traceWOut);
        if (watchWOut.length() > 0) System.out.print("watched writes (tick, pc, address=value):\n" + watchWOut);
        if (traceAddr >= 0) System.out.println("trace of " + Integer.toHexString(traceAddr) + ": " + trace);
        if (!romCalls.isEmpty()) { StringBuilder rb = new StringBuilder("boot ROM calls:"); for (Map.Entry<Integer, Integer> e : romCalls.entrySet()) rb.append(String.format(" %06X x%d", e.getKey(), e.getValue())); System.out.println(rb); }
        if (linkTx >= 0 && System.getenv("HUD_LINK_OUT") != null) java.nio.file.Files.write(new File(System.getenv("HUD_LINK_OUT")).toPath(), linkBytes.toByteArray());
        if (System.getenv("HUD_IPC") != null) System.out.print("ipc: " + ipcBlocksOut + " blocks out, " + ipcBlocksIn + " in, select changes " + ipcSel + ", unread " + ipcRx.size() + "\n" + ipcLog);
        if (dmaVec >= 0) System.out.print("DMA blocks finished: " + dmaBlocks + "; link bytes waiting: " + linkIn.size() + "; DMA registers: " + String.format("%08X %08X %08X %08X / %08X %08X %08X %08X", theMem.load32(0x208), theMem.load32(0x20C), theMem.load32(0x1008), theMem.load32(0x100C), theMem.load32(0x210), theMem.load32(0x214), theMem.load32(0x1010), theMem.load32(0x1014)) + "\n" + dmaLog);
        if (linkTx >= 0) System.out.println("link: " + linkSent + " bytes sent, " + linkTaken + " taken; sent: " + linkOut);
        for (SpiChan c : spis) { if (c.dev.sel && c.dev.cmd >= 0) System.out.println(String.format("SPI device on %02X in progress: %s, %d data bytes, address now %06X", c.base, c.dev.cur, c.dev.dataBytes, c.dev.addr)); c.dev.select(false); System.out.println(String.format("SPI device on %02X: ", c.base) + c.bytes + " bytes exchanged; commands " + c.dev.counts); for (String l : c.dev.log) System.out.println("  " + l); }
        if (eeprom != null) { System.out.println("EEPROM commands: " + eeprom.counts);
            if (System.getenv("HUD_EE_LOG") != null) for (String l : eeprom.log) System.out.println("  " + l);
            int used = 0; StringBuilder d = new StringBuilder(); for (int i = 0; i < eeprom.mem.length; i++) if (eeprom.mem[i] != (1 << eeprom.wbits) - 1) { used++; if (used <= 24) d.append(String.format("%03X=%04X ", i, eeprom.mem[i])); }
            System.out.println("EEPROM words written: " + used + "  " + d);
            if (System.getenv("HUD_EE_SAVE") != null) { byte[] o = new byte[eeprom.mem.length * 2]; for (int i = 0; i < eeprom.mem.length; i++) { o[2 * i] = (byte) (eeprom.mem[i] >> 8); o[2 * i + 1] = (byte) eeprom.mem[i]; }
                java.nio.file.Files.write(new File(System.getenv("HUD_EE_SAVE")).toPath(), o); } }
        if (!canObjs.isEmpty()) { System.out.println("CAN controller at C000: " + canBtr + "; message objects:"); for (String o : canObjs.values()) System.out.println("  " + o); }
        if (can != null) { System.out.println("CAN: received " + can.rx + " " + can.rxById + ", overwritten unread " + can.rxLost + ", no object " + can.rxNoObj + ", object reads " + can.ifReads + ", transmitted " + can.txCount + (canLive != null ? ", from the live port " + canLive.taken : ""));
            for (String t : can.tx) System.out.println("  TX " + t); }
        if (System.getenv("HUD_WATCH") != null) { StringBuilder w = new StringBuilder(); for (String r : System.getenv("HUD_WATCH").split(",")) { String[] ab = r.split("-"); int lo = Integer.parseInt(ab[0], 16), hi = Integer.parseInt(ab[ab.length - 1], 16);
            for (int x = lo; x <= hi; x++) w.append(String.format("%02X", mem.loadUnsigned8(x, null))); w.append(' '); } System.out.println("watch " + System.getenv("HUD_WATCH") + ": " + w); }
        if (System.getenv("HUD_RAMDUMP") != null) { byte[] o = new byte[0x10000]; for (int i = 0; i < o.length; i++) o[i] = (byte) mem.loadUnsigned8(0x28000 + i, null);
            java.nio.file.Files.write(new File(System.getenv("HUD_RAMDUMP")).toPath(), o); }
        if (swPer > 0) {                                                   // which identifiers were followed by kernel activity or a transmission
            StringBuilder q = new StringBuilder(); int shown = 0;
            for (long t : switchTicks) { if (t < irqStart + swPer) continue; Map.Entry<Long, Integer> e = swAt.floorEntry(t); if (e != null && shown++ < 40) q.append(String.format("%03X@+%d ", e.getValue(), t - e.getKey())); }
            System.out.println("task switches after swept frames (identifier @ ticks later): " + q);
        }
        if (bsdCount > 0) System.out.println("bit searches: " + bsdCount);
        if (adcOn) System.out.println("A/D conversions by channel: " + adcCount);
        if (pcTrace.length() > 0) System.out.println("pc trace (64-byte buckets): " + pcTrace);
        System.out.println("delayed interrupts (task switches) requested: " + delayed);
        System.out.println("interrupt requests made " + asked + ", queued " + taken + "; I flag " + cpu.I + ", ILM " + cpu.getILM() + ", still queued " + ic.getInterruptRequestQueue().size());
        if (!lateIo.isEmpty()) { StringBuilder l = new StringBuilder(); for (Map.Entry<Integer, int[]> e : lateIo.entrySet()) l.append(String.format("%05X r%d w%d  ", e.getKey(), e.getValue()[0], e.getValue()[1]));
            if (System.getenv("HUD_LATE_DETAIL") != null) { System.out.println("after the interrupts start: " + l); System.out.println("first writes then: " + lateW); }
            TreeMap<Integer, int[]> lb = new TreeMap<>();
            for (Map.Entry<Integer, int[]> e : lateIo.entrySet()) { int[] t = lb.computeIfAbsent(e.getKey() & ~0x3F, k -> new int[3]); t[0]++; t[1] += e.getValue()[0]; t[2] += e.getValue()[1]; }
            StringBuilder q = new StringBuilder(); for (Map.Entry<Integer, int[]> e : lb.entrySet()) q.append(String.format("%05X:%dreg r%d w%d  ", e.getKey(), e.getValue()[0], e.getValue()[1], e.getValue()[2]));
            System.out.println("after the interrupts start, by 0x40 block: " + q); }
        System.out.println("registers touched: " + io.size());
        TreeMap<Integer, int[]> blocks = new TreeMap<>();
        for (Map.Entry<Integer, int[]> e : io.entrySet()) { int[] t = blocks.computeIfAbsent(e.getKey() & ~0x3F, k -> new int[3]); t[0]++; t[1] += e.getValue()[0]; t[2] += e.getValue()[1]; }
        StringBuilder sb = new StringBuilder();
        for (Map.Entry<Integer, int[]> e : blocks.entrySet()) sb.append(String.format("%05X:%dreg r%d w%d  ", e.getKey(), e.getValue()[0], e.getValue()[1], e.getValue()[2]));
        System.out.println("by 0x40 block: " + sb);
        if (System.getenv("HUD_DETAIL") != null) { sb = new StringBuilder(); int lo = Integer.parseInt(System.getenv("HUD_DETAIL"), 16);
            for (Map.Entry<Integer, int[]> e : io.subMap(lo, lo + 0x100).entrySet()) { int[] v = e.getValue();
                sb.append(String.format("%05X r%d w%d%s  ", e.getKey(), v[0], v[1], v[1] > 0 ? String.format(" (%02X..%02X)", v[2], v[3]) : "")); }
            System.out.println("detail: " + sb); }
        List<Map.Entry<Integer, Integer>> h = new ArrayList<>(hot.entrySet()); h.sort((a, b) -> b.getValue() - a.getValue());
        System.out.print("where the time went:"); for (int i = 0; i < Math.min(8, h.size()); i++) System.out.printf(" %06X:%d", h.get(i).getKey(), h.get(i).getValue());
        System.out.println();
    }
}
