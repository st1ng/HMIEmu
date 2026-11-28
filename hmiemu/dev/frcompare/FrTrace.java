// Developer tool: runs a raw FR image on the Java FR core of the Nikon firmware tools and prints a trace that frtrace.c
// (the same run on frcore.c) prints identically when the two cores agree. See README.txt in this folder.
//
// The class sits in the emulator's package so that it can see the emulator's step context (the count of cycles left of the
// current instruction), which tells the clock ticks on which an instruction is executed from those that only wait.
package com.nikonhacker.emu;

import com.nikonhacker.disassembly.OutputOption;
import com.nikonhacker.disassembly.StatementContext;
import com.nikonhacker.disassembly.fr.FrCPUState;
import com.nikonhacker.emu.interrupt.fr.FrInterruptRequest;
import com.nikonhacker.emu.memory.DebuggableMemory;
import com.nikonhacker.emu.memory.listener.Abstract8BitMemoryActivityListener;
import com.nikonhacker.emu.peripherials.interruptController.fr.FrInterruptController;

import java.io.File;
import java.util.ArrayList;
import java.util.EnumSet;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;

public class FrTrace {
    static final long FNV_PRIME = 0x100000001B3L;
    static long hash = 0xCBF29CE484222325L;

    static final long[] ioBytes = {0, 0};   // --poll: bytes read and written through the I/O rule

    static void mix(long v) { hash = (hash ^ v) * FNV_PRIME; }

    static long u(int v) { return v & 0xFFFFFFFFL; }

    /** HudRun's I/O ranges (outside the image): below 0x8000, 0xC000 to 0xFFFF, and from 0xC0000 to the top. */
    static boolean pollIo(int a, long imgLo, long imgHi) {
        long x = u(a);
        if (x >= imgLo && x < imgHi) return false;
        return x < 0x8000 || (x >= 0xC000 && x < 0x10000) || x >= 0xC0000;
    }

    public static void main(String[] args) throws Exception {
        if (args.length < 4) {
            System.err.println("usage: FrTrace <image> <base hex> <entry hex|vec> <instructions> [--hash N] [--trace FROM COUNT]"
                    + " [--irq vector:icr:period[:first],...] [--tbr hex] [--mem lo-hi,...] [--rom lo-hi] [--poll]");
            System.exit(2);
        }
        File image = new File(args[0]);
        int base = (int) Long.parseLong(args[1], 16);
        long count = Long.parseLong(args[3]);
        long hashEvery = 1_000_000, traceFrom = -1, traceCount = 0;
        Integer tbr = null;
        List<int[]> irqs = new ArrayList<>();           // {vector, icr}
        List<long[]> irqTimes = new ArrayList<>();      // {period, next tick}
        List<long[]> memRanges = new ArrayList<>();
        long romLo = -1, romHi = -1;
        boolean poll = false;
        for (int i = 4; i < args.length; i++) {
            switch (args[i]) {
                case "--hash": hashEvery = Long.parseLong(args[++i]); break;
                case "--trace": traceFrom = Long.parseLong(args[++i]); traceCount = Long.parseLong(args[++i]); break;
                case "--tbr": tbr = (int) Long.parseLong(args[++i], 16); break;
                case "--irq":
                    for (String spec : args[++i].split(",")) {
                        String[] q = spec.split(":");
                        long period = Long.parseLong(q[2]);
                        irqs.add(new int[]{Integer.parseInt(q[0]), Integer.decode(q[1])});
                        irqTimes.add(new long[]{period, q.length > 3 ? Long.parseLong(q[3]) : period});
                    }
                    break;
                case "--mem":
                    for (String r : args[++i].split(",")) {
                        String[] q = r.split("-");
                        memRanges.add(new long[]{Long.parseLong(q[0], 16), Long.parseLong(q[1], 16)});
                    }
                    break;
                case "--rom": { String[] q = args[++i].split("-"); romLo = Long.parseLong(q[0], 16); romHi = Long.parseLong(q[1], 16); break; }
                case "--poll": poll = true; break;
                default: throw new IllegalArgumentException("unknown option " + args[i]);
            }
        }
        if (memRanges.isEmpty()) memRanges.add(new long[]{0, base + image.length()});

        // Set-up as HudRun does it: plain memory, the image at its base, the core's own reset state.
        MasterClock clock = new MasterClock();
        Platform platform = new Platform(clock);
        DebuggableMemory mem = new DebuggableMemory(false);
        mem.setLogMemoryMessages(false);
        platform.setMemory(mem);
        mem.loadFile(image, base, false);
        // Plain memory everywhere: the Java memory creates a 64 KiB page on its first use, but only when the page after it is
        // still free as well (its search for free pages wants two), so a page used after its successor would throw. The
        // pages from 0 to the end of the image and those of the --mem ranges are therefore created at the start, in order.
        List<long[]> pre = new ArrayList<>(memRanges);
        pre.add(new long[]{0, (base & 0xFFFFFFFFL) + image.length()});
        pre.sort((x, y) -> Long.compare(x[0], y[0]));
        for (long[] r : pre)
            for (long a = r[0] & ~0xFFFFL; a < r[1]; a += 0x10000) mem.loadUnsigned8((int) a, null);
        int entry = args[2].equals("vec") ? mem.load32(base + 0x3FC) : (int) Long.parseLong(args[2], 16);
        FrCPUState cpu = new FrCPUState(entry);
        if (tbr != null) cpu.setReg(FrCPUState.TBR, tbr);
        platform.setCpuState(cpu);
        final long[] entries = {0};
        FrInterruptController ic = new FrInterruptController(platform) {
            @Override
            public void processInterrupt(int interruptNumber, int pcToStore, StatementContext context) {
                entries[0]++;           // interrupts taken and INT instructions
                super.processInterrupt(interruptNumber, pcToStore, context);
            }
        };
        platform.setInterruptController(ic);
        FrEmulator emu = new FrEmulator(platform);
        emu.setOutputOptions(EnumSet.noneOf(OutputOption.class));
        emu.clearBreakConditions();
        emu.setContext(mem, cpu, ic);
        if (poll) {
            // HudRun's rule for a register polled without being written: after 3000 reads since the last write of the byte its
            // value is inverted for the next 3000 reads, then shown as stored for 3000, and so on. On HudRun's I/O ranges.
            final long imgLo = base & 0xFFFFFFFFL, imgHi = imgLo + image.length();
            final Map<Integer, Integer> streak = new HashMap<>();
            final Set<Integer> forced = new HashSet<>();
            mem.addActivityListener(new Abstract8BitMemoryActivityListener() {
                public boolean matches(int a) { return pollIo(a, imgLo, imgHi); }
                public boolean isReadOnly() { return false; }
                public Byte onLoadData8(byte[] page, int a, byte v, DebuggableMemory.AccessSource s) {
                    ioBytes[0]++;
                    int n = streak.merge(a, 1, Integer::sum);
                    if (n == 3000) forced.add(a);
                    return forced.contains(a) && (n / 3000) % 2 == 1 ? (byte) ~v : null;
                }
                public Integer onLoadData16(byte[] page, int a, int v, DebuggableMemory.AccessSource s) {
                    Byte h = onLoadData8(page, a, (byte) (v >>> 8), s), l = onLoadData8(page, a + 1, (byte) v, s);
                    return h == null && l == null ? null : (((h != null ? h : (byte) (v >>> 8)) & 0xFF) << 8) | ((l != null ? l : (byte) v) & 0xFF);
                }
                public Integer onLoadData32(byte[] page, int a, int v, DebuggableMemory.AccessSource s) {
                    Integer h = onLoadData16(page, a, v >>> 16, s), l = onLoadData16(page, a + 2, v & 0xFFFF, s);
                    return h == null && l == null ? null : ((h != null ? h : v >>> 16) << 16) | (l != null ? l : v & 0xFFFF);
                }
                public void onLoadInstruction8(byte[] p, int a, byte v, DebuggableMemory.AccessSource s) { }
                public void onStore8(byte[] page, int a, byte v, DebuggableMemory.AccessSource s) { ioBytes[1]++; streak.put(a, 0); }
            });
        }

        System.out.printf("START entry=%08X tbr=%08X%n", entry, cpu.getReg(FrCPUState.TBR));
        long n = 0, tick = 0;
        int fetchPage = -1;
        String stop = "count";
        int nIrq = irqs.size();
        long t0 = System.nanoTime();
        try {
            while (n < count) {
                // Interrupt requests due by this tick, then a request whose handler is about to run is withdrawn (HudRun's way).
                for (int k = 0; k < nIrq; k++) {
                    long[] t = irqTimes.get(k);
                    if (tick >= t[1]) {
                        t[1] += t[0];
                        ic.request(new FrInterruptRequest(irqs.get(k)[0], false, irqs.get(k)[1]));
                    }
                }
                for (int k = 0; k < nIrq; k++) {
                    int v = irqs.get(k)[0];
                    if (cpu.pc == mem.load32(cpu.getReg(FrCPUState.TBR) + 0x3FC - 4 * v, null)) ic.removeRequest(v);
                }
                if (romLo >= 0 && u(cpu.pc) >= romLo && u(cpu.pc) < romHi) cpu.pc = cpu.getReg(FrCPUState.RP);   // HudRun's HUD_ROM
                boolean executes = emu.context.cycleIncrement <= 1;
                if (executes && ((cpu.pc >>> 16) != fetchPage || ((cpu.pc + 5) >>> 16) != fetchPage)) {
                    // Plain memory everywhere: the Java memory has no page for code at an address never touched before, so
                    // touch it (a data read without listeners creates the page, 0 filled).
                    fetchPage = cpu.pc >>> 16;
                    mem.loadUnsigned8(cpu.pc, null);
                    mem.loadUnsigned8(cpu.pc + 5, null);
                }
                emu.onClockTick();
                tick++;
                if (!executes) continue;
                n++;
                long cyc = emu.getTotalCycles();
                mix(u(cpu.pc)); mix(cyc);
                for (int r = 0; r < 16; r++) mix(u(cpu.getReg(r)));
                mix(u(cpu.getPS())); mix(u(cpu.getReg(FrCPUState.RP))); mix(u(cpu.getReg(FrCPUState.TBR)));
                mix(u(cpu.getReg(FrCPUState.MDH))); mix(u(cpu.getReg(FrCPUState.MDL)));
                mix(u(cpu.getReg(FrCPUState.SSP))); mix(u(cpu.getReg(FrCPUState.USP)));
                if (n % hashEvery == 0) System.out.printf("H %d %d %08X %016X%n", n, cyc, cpu.pc, hash);
                if (traceFrom >= 0 && n >= traceFrom && n < traceFrom + traceCount) {
                    StringBuilder b = new StringBuilder(String.format("T %d pc=%08X cyc=%d", n, cpu.pc, cyc));
                    for (int r = 0; r < 16; r++) b.append(String.format(" r%d=%08X", r, cpu.getReg(r)));
                    b.append(String.format(" ps=%08X rp=%08X tbr=%08X mdh=%08X mdl=%08X ssp=%08X usp=%08X", cpu.getPS(),
                            cpu.getReg(FrCPUState.RP), cpu.getReg(FrCPUState.TBR), cpu.getReg(FrCPUState.MDH),
                            cpu.getReg(FrCPUState.MDL), cpu.getReg(FrCPUState.SSP), cpu.getReg(FrCPUState.USP)));
                    System.out.println(b);
                }
            }
        } catch (Throwable t) {
            stop = "error " + t.getClass().getSimpleName();
        }
        double secs = (System.nanoTime() - t0) / 1e9;
        long memHash = 0xCBF29CE484222325L;
        for (long[] r : memRanges)
            for (long a = r[0]; a < r[1]; a++) memHash = (memHash ^ mem.loadUnsigned8((int) a, null)) * FNV_PRIME;
        System.out.printf("END n=%d cycles=%d pc=%08X hash=%016X mem=%016X entries=%d io=%d/%d stop=%s%n", n, emu.getTotalCycles(),
                cpu.pc, hash, memHash, entries[0], ioBytes[0], ioBytes[1], stop);
        System.err.printf("java: %d instructions, %d cycles in %.1f s: %.2f M cycles/s%n", n, emu.getTotalCycles(), secs,
                emu.getTotalCycles() / secs / 1e6);
    }
}
