/*
 * SPDX-License-Identifier: GPL-2.0-or-later
 * "minihalo": the "Halo" single-chip clusters (KOMBI-CT_M_RD1, KOMBI-CT_B_RD1, IC_BASIS-CT, docs/families/ct-halo.md): an
 * NXP / Freescale MAC57D5xx-class chip with a Cortex-M4 (function side, AUTOSAR-style) and a Cortex-A5 (INTEGRITY 11.4 graphics
 * side, Vivante GC355 OpenVG core, DCU display controllers, QuadSPI flash) on one bus.
 *
 * The chip's reference manual is behind a registration wall at NXP and was not available (spec first was not possible). What is
 * modelled comes from the public Vybrid / Kinetis / MPC56xx documents of the same IP blocks (named at each place) and from what
 * the firmware does; each such place says "assumed" where a manual would have to confirm it.
 *
 * Address map found in the firmware (both cores see the same peripherals):
 *   QuadSPI windows 18000000.. and 20000000.. (M4's view); the A5 sees the same flash 40000000 higher (58000000.., 60000000..),
 *   and the A5's own page tables also show it at the M4's addresses; unprogrammed flash reads as all ones
 *   system SRAM 3E000000..  (alias 7E000000.. for the A5), DRAM 80000000.., M4 code-bus SRAM 1E000000..
 *   peripherals 40000000..4FFFFFFF: A5 private block (SCU, interrupt controller, global and private timers) at 40002000, eDMA at
 *   40090000, software watchdog at 40089000, mode entry (MC_ME) at 400D8000, clock generation at 400D4000..400D4FFF
 *   Everything else in the peripheral window is kept as written (a register file), with polls and logging below.
 *
 * Environment:
 *   HALO_FLASH="<hex addr>:<file> ..."   read-only windows holding the files; one in 40000000..7FFFFFFF also appears 40000000 lower
 *   HALO_RAM="<hex addr>:<hex size> ..."  RAM (default: 1E000000 1 MB, 3E000000 32 MB, 80000000 256 MB);  HALO_ALIAS="<new>:<existing>:<size> ..."  a second view of memory (default 7E000000 = 3E000000)
 *   HALO_M4=<hex address of the M4's vector table>  creates the Cortex-M4 (needs -smp 2); a copy of the table appears at 0
 *   HALO_A5=0|1|2|4   A5 never starts | starts at reset | starts when the M4 requests mode 13 | is started by the M4 through the mode
 *                     entry unit's core control (default 1)
 *   HALO_ENTRY=<hex>  start address of the A5 (default 590C0000)
 *   HALO_WAKE=1       a request for mode 13 (standby) wakes the M4 at once at the address in 400D81E0
 *   HALO_HOLD="<hex addr>=<value>/<mask> ..."  bits of a register that always read as given
 *   HALO_POLL=<n> (3000), HALO_INVERT=1       a register read n times in a row is reported ("polls"); with INVERT its value is inverted
 *                     from then on, so that an unknown status wait passes
 *   HALO_CAL=0        no answer to the M4's double-rate read calibration (default: a data eye, HALO_CAL_EYE, HALO_CAL_PS; see tap_read)
 *   HALO_LOG=1|2      log every / the first access to registers (core, address, size, value, program counter)
 */
#include "qemu/osdep.h"
#include "qapi/error.h"
#include "hw/arm/machines-qom.h"
#include "hw/core/boards.h"
#include "hw/core/cpu.h"
#include "hw/core/qdev.h"
#include "qemu/error-report.h"
#include "qemu/log.h"
#include "system/address-spaces.h"
#include "system/system.h"
#include "system/reset.h"
#include "system/runstate.h"
#include "target/arm/cpu.h"
#include "hw/arm/armv7m.h"
#include "hw/cpu/a9mpcore.h"
#include "hw/core/clock.h"
#include "hw/core/qdev-properties.h"
#include "hw/core/qdev-clock.h"
#include "hw/core/sysbus.h"
#include "qemu/timer.h"
#include "hw/core/irq.h"

typedef struct MiniHalo {
    MachineState parent;
    ARMCPU *cpu, *m4; DeviceState *mpcore;
    int a5on; uint32_t wake; uint8_t qsr1, qcr1, qtx[64], dlp; int qtxn;
    MemoryRegion io;
    GHashTable *regs, *seen;
    int log, poll, invert; uint32_t last, count, lastacc;
    struct { uint32_t a, v, m; } hold[64]; int nhold; GHashTable *inv;
    uint32_t entry; uint16_t adc[96]; uint32_t lrlo, lrhi;
    struct { uint32_t rx[16]; int nrx, cs; } spi[6];
    struct { FILE *in, *out; long pos; QEMUTimer *t; int irq, nrx, ntx, ncy; struct { uint32_t id, per, crc; int len, alive; uint8_t d[8]; int64_t due; } cy[32]; } can;
    DeviceState *m4dev; QEMUTimer *pcs; int64_t pcs_ns;
    struct { QEMUTimer *t, *rr; uint64_t frames; } dcu[2];
    struct { uint32_t r[0x400], pc, pending, ret[8]; uint32_t st[0x10000]; int running, nret; QEMUTimer *t; uint64_t ncmd, nstate, nevent; FILE *trace; } vg;
    struct { uint8_t *mem; uint32_t size; int bus, pcs, st, abytes; uint32_t addr; uint8_t cmd, sr; const char *file; } ee;
} MiniHalo;
#define SARADC0 0x400be000u

#define TYPE_MINIHALO MACHINE_TYPE_NAME("minihalo")
static MiniHalo *halo_global_get(void);
OBJECT_DECLARE_SIMPLE_TYPE(MiniHalo, MINIHALO)

static uint32_t halo_pc(MiniHalo *s)
{
    return current_cpu ? ARM_CPU(current_cpu)->env.regs[15] : 0;
}
static const char *halo_who(MiniHalo *s) { return current_cpu == CPU(s->m4) ? "M4" : "A5"; }

static uint32_t rawget(MiniHalo *s, uint32_t k)
{
    gpointer p; return g_hash_table_lookup_extended(s->regs, GUINT_TO_POINTER(k), NULL, &p) ? GPOINTER_TO_UINT(p) : 0;
}
static void rawset(MiniHalo *s, uint32_t k, uint32_t v) { g_hash_table_insert(s->regs, GUINT_TO_POINTER(k), GUINT_TO_POINTER(v)); }
static uint16_t raw16(MiniHalo *s, uint32_t a) { return rawget(s, a & ~3) >> ((a & 2) * 8); }
static void set16(MiniHalo *s, uint32_t a, uint16_t v)
{
    uint32_t o = rawget(s, a & ~3), sh = (a & 2) * 8; rawset(s, a & ~3, (o & ~(0xffffu << sh)) | ((uint32_t)v << sh));
}

/* ---- eDMA (Freescale / NXP enhanced DMA, as in the Vybrid and Kinetis reference manuals; the Linux driver fsl-edma.c
 * documents the same layout): control block 40090000, transfer control descriptors (TCD, 32 bytes each) from 40091000.
 * Only software-started transfers are carried out here (CSR bit 0 START), with the minor loop as plain NBYTES (no minor-loop
 * offsets), source / destination size from ATTR, major loop of CITER minor loops, SLAST / DLASTSGA added at the end. ---- */
#define EDMA_BASE 0x40090000u
static void edma_start(MiniHalo *s, uint32_t tcd)
{
    uint32_t src = rawget(s, tcd), nbytes = rawget(s, tcd + 8) & 0x3fffffffu, slast = rawget(s, tcd + 0xc), dst = rawget(s, tcd + 0x10), dlast = rawget(s, tcd + 0x18);
    int16_t soff = raw16(s, tcd + 4), doff = raw16(s, tcd + 0x14); uint16_t attr = raw16(s, tcd + 6), citer = raw16(s, tcd + 0x16) & 0x7fff;
    static const int sz[8] = { 1, 2, 4, 8, 0, 32, 0, 0 };
    int ss = sz[(attr >> 8) & 7] ?: 4, ds = sz[attr & 7] ?: 4;
    uint8_t buf[32]; uint32_t src0 = src, dst0 = dst;
    if (!citer) { citer = 1; }
    for (uint32_t c = 0; c < citer; c++) {
        for (uint32_t n = 0; n < nbytes; n += ss) {
            address_space_read(&address_space_memory, src, MEMTXATTRS_UNSPECIFIED, buf, ss);
            address_space_write(&address_space_memory, dst, MEMTXATTRS_UNSPECIFIED, buf, MIN(ss, ds) < ss ? ds : ss);
            src += soff; dst += doff;
        }
    }
    src += slast; dst += dlast;
    rawset(s, tcd, src); rawset(s, tcd + 0x10, dst);
    set16(s, tcd + 0x16, raw16(s, tcd + 0x1e));
    set16(s, tcd + 0x1c, (raw16(s, tcd + 0x1c) & ~0x41) | 0x80);          /* DONE, START and ACTIVE cleared */
    if (s->log) { qemu_log("halo: eDMA TCD %x: %u x %u bytes %08x -> %08x (steps %d, %d) done\n", tcd, citer, nbytes, src0, dst0, soff, doff); }
}
/* the second eDMA (the A5's, control 40092000, descriptors from 40093000; done interrupt 64 = shared 32, from the A5's driver set-up): software starts
 * (CSR START or SSRT +1D), the done interrupt when CSR bit 1 (INTMAJOR) is set: INT +24 (write one to clear, CINT +1F clears one channel) */
#define EDMA1 0x40092000u
static void edma_irq(MiniHalo *s) { qemu_set_irq(qdev_get_gpio_in(s->mpcore, 32), rawget(s, EDMA1 + 0x24) != 0); }
static void edma_done(MiniHalo *s, uint32_t base, uint32_t tcd)
{
    if (base == EDMA1 && (raw16(s, tcd + 0x1c) & 2)) { rawset(s, EDMA1 + 0x24, rawget(s, EDMA1 + 0x24) | 1u << (((tcd - base - 0x1000) >> 5) & 31)); edma_irq(s); }
}
static void edma_wrote(MiniHalo *s, uint32_t a, unsigned size)
{
    uint32_t base = a >= EDMA1 ? EDMA1 : EDMA_BASE, o = a - base;
    if (o >= 0x1000 && ((o & 0x1f) == 0x1c || (o & 0x1f) == 0x1d) && (raw16(s, (a & ~1u)) & 1)) { edma_start(s, (base + (o & ~0x1fu))); edma_done(s, base, base + (o & ~0x1fu)); }
    if (o == 0x1d && size == 1) { uint32_t ch = (rawget(s, base + 0x1c) >> 8) & 0x1f; uint32_t t = base + 0x1000 + 32 * ch; edma_start(s, t); edma_done(s, base, t); }   /* SSRT */
    if (base == EDMA1 && o == 0x1f && size == 1) { uint32_t v = (rawget(s, base + 0x1c) >> 24) & 0x7f; rawset(s, EDMA1 + 0x24, v & 0x40 ? 0 : rawget(s, EDMA1 + 0x24) & ~(1u << (v & 31))); edma_irq(s); }  /* CINT */
}

/* ---- QuadSPI controller 0 (IP block as in the Vybrid / Kinetis QuadSPI: Linux driver spi-fsl-qspi.c, "fsl-quadspi": MCR 0, IPCR 8 (sequence
 * number in bits 27..24, data size in 15..0), address register 100, receive buffer status 10C, transmit buffer data 154, status 15C (bit 0 = busy),
 * flag register 160 (write one to clear), receive data 200.., look-up table key 300, lock 304 and the look-up table from 310: four words per
 * sequence, two 16-bit instructions per word, each opcode(15..10) pad(9..8) operand(7..0)). Only the IP-command path is modelled: the
 * sequence is read from the table the firmware wrote and run at once against a serial NOR flash behind it. The flash is taken to be a
 * Cypress / Spansion S25FL-S type (the firmware's table uses its commands: 06 write enable, 05 / 35 read status / configuration register 1,
 * 01 write registers, 30 clear status, 0C / 6C / 0E / EE reads with four address bytes): unverified, it is what the commands imply. ---- */
#define QSPI0 0x40020000u
static void qspi_ip(MiniHalo *s, uint32_t b)
{
    uint32_t ipcr = rawget(s, b + 8), lut[4]; int seq = (ipcr >> 24) & 15; uint32_t size = ipcr & 0xffff;
    uint8_t cmd = 0, rx[64] = { 0 }; int have = 0, nrx = 0, ntx = 0;
    for (int i = 0; i < 4; i++) { lut[i] = rawget(s, b + 0x310 + 16 * seq + 4 * i); }
    for (int i = 0; i < 8; i++) {
        uint16_t ins = lut[i / 2] >> ((i & 1) * 16); int op = ins >> 10, oprnd = ins & 0xff;
        if (op == 0) { break; }
        if (op == 1 && !have) { cmd = oprnd; have = 1; }
        if (op == 7 || op == 0xc) { nrx = oprnd ? oprnd : size; }
        if (op == 8) { ntx = oprnd ? oprnd : size; }
    }
    switch (cmd) {
    case 0x06: s->qsr1 |= 2; break;
    case 0x04: s->qsr1 &= ~2; break;
    case 0x05: rx[0] = s->qsr1 & ~1; break;                                /* the write-in-progress bit is never set */
    case 0x35: rx[0] = s->qcr1; break;
    case 0x9f: rx[0] = 0x01; rx[1] = 0x02; rx[2] = 0x19; break;
    case 0x30: s->qsr1 &= ~0x60; break;
    case 0x4a: if (ntx > 0) { s->dlp = s->qtx[0]; } break;                     /* data learning pattern (volatile register) */
    case 0x01: if (s->qsr1 & 2) { if (ntx > 0) { s->qsr1 = (s->qtx[0] & 0x9c); } if (ntx > 1) { s->qcr1 = s->qtx[1]; } s->qsr1 &= ~2; } break;
    default: if (s->qsr1 & 2 && ntx + nrx == ntx) { s->qsr1 &= ~2; } break;       /* any other command that follows a write enable ends it at once, unchanged */
    }
    if (nrx > 64) { nrx = 64; }
    for (int w = 0; w * 4 < nrx; w++) { rawset(s, b + 0x200 + 4 * w, ldl_le_p(rx + 4 * w)); }
    rawset(s, b + 0x10c, ((nrx + 3) / 4) << 8);
    rawset(s, b + 0x160, rawget(s, b + 0x160) | 1);
    s->qtxn = 0;
    if (s->log) { qemu_log("halo: QuadSPI sequence %d: command %02x, %d bytes read, %d written (sr1 %02x cr1 %02x) pc %08x lr %08x\n", seq, cmd, nrx, ntx, s->qsr1, s->qcr1, halo_pc(s), current_cpu ? ARM_CPU(current_cpu)->env.regs[14] : 0); }
}

/* ---- DSPI (Freescale / NXP DSPI as in the Vybrid and MPC57xx reference manuals and the Linux driver spi-fsl-dspi.c): six blocks at
 * 400B2000 + n * 1000 (found from the firmware's use: PUSHR +34, POPR +38, SR +2C). Status: TCF (31), TFFF (25) always, RFDF (17) while the
 * receive FIFO holds frames, RXCTR (7..4). A frame pushed with PCS bits (21..16) goes to the device on that select; CONT (31) keeps the
 * select asserted, a frame without it ends the transfer. The only device: a serial EEPROM of the 25xxx / 95xxx kind (commands 06, 04, 05,
 * 01, 03, 02; 64-byte pages; two address bytes for up to 64 KB) on HALO_EE_BUS (DSPI number, default 5) select HALO_EE_PCS (0); contents
 * from HALO_EEPROM=<file> (default blank, all ones; HALO_EE_SIZE hex, default 8000), written back to the file at the end of the run. ---- */
#define DSPI0 0x400b2000u
static uint8_t ee_byte(MiniHalo *s, uint8_t b, int first)
{
    uint8_t r = 0xff;
    if (first) { s->ee.cmd = b; s->ee.st = 1; s->ee.addr = 0;
        if (b == 0x06) { s->ee.sr |= 2; } else if (b == 0x04) { s->ee.sr &= ~2; }
        return 0xff; }
    switch (s->ee.cmd) {
    case 0x05: r = s->ee.sr; break;
    case 0x01: if (s->ee.st == 1 && (s->ee.sr & 2)) { s->ee.sr = (s->ee.sr & 3) | (b & 0x8c); } s->ee.st++; break;
    case 0x03: case 0x02:
        if (s->ee.st <= s->ee.abytes) { s->ee.addr = (s->ee.addr << 8) | b; s->ee.st++; break; }
        s->ee.addr %= s->ee.size;
        if (s->ee.cmd == 0x03) { r = s->ee.mem[s->ee.addr]; s->ee.addr = (s->ee.addr + 1) % s->ee.size; }
        else if (s->ee.sr & 2) { s->ee.mem[s->ee.addr] = b; s->ee.addr = (s->ee.addr & ~63u) | ((s->ee.addr + 1) & 63); }
        break;
    }
    return r;
}
static void dspi_push(MiniHalo *s, int n, uint32_t v)
{
    int pcs = (v >> 16) & 0x3f, cont = v >> 31, first = 0; uint32_t r = 0xffff;
    if (n == s->ee.bus && (pcs >> s->ee.pcs & 1)) {
        if (!s->spi[n].cs) { first = 1; s->spi[n].cs = 1; }
        r = ee_byte(s, v & 0xff, first);
        if (!cont) { s->spi[n].cs = 0; if (s->ee.cmd == 0x02 || s->ee.cmd == 0x01) { s->ee.sr &= ~2; } }
    } else if (!cont) { s->spi[n].cs = 0; }
    if (s->spi[n].nrx < 16) { s->spi[n].rx[s->spi[n].nrx++] = r; }
    if (s->log > 2) { qemu_log("halo: DSPI%d push %08x -> %04x\n", n, v, r); }
}

/* ---- FlexCAN (Freescale / NXP FlexCAN as in the Vybrid reference manual and the Linux driver flexcan.c): the M4's CAN controller at
 * 400BC000 (found from the firmware: MCR +0, CTRL1 +4, TIMER +8, RXMGMASK +10, ESR1 +20, IMASK2/1 +24/+28, IFLAG2/1 +2C/+30 (write one
 * to clear), CTRL2 +34, message buffers of 16 bytes from +80 (C/S word: code 27..24, IDE 21, DLC 19..16, time stamp 15..0; ID word: standard
 * identifier in 28..18; data bytes big-endian in the next two words), individual masks RXIMR from +880 (MCR bit 16 IRMQ)). Modelled: the
 * freeze / disable acknowledge bits, transmit (code C = send: the frame goes out, code 8 and the buffer's flag), receive into the first empty
 * (code 4) or full (2, then overrun 6) buffer whose identifier matches under its mask (code 2, flag). Frames come from and go to text files
 * (HALO_CAN=<base>: <base>.in lines "<hex id> <hex data>", read as they are appended, one frame per 0.25 ms at most; <base>.out lines
 * "<ms> <hex id> <hex data>"). The firmware polls (no message-buffer interrupt is wired); HALO_CAN_IRQ=<n> raises M4 interrupt n while a
 * flag is set under its mask. ---- */
#define CAN0 0x400bc000u
static uint32_t c32(MiniHalo *s, uint32_t o) { return rawget(s, CAN0 + o); }
static void can_irq(MiniHalo *s)
{
    if (s->can.irq >= 0 && s->m4dev) {
        int on = (c32(s, 0x30) & c32(s, 0x28)) || (c32(s, 0x2c) & c32(s, 0x24));
        qemu_set_irq(qdev_get_gpio_in(s->m4dev, s->can.irq), on);
    }
}
static void can_flag(MiniHalo *s, int n) { uint32_t f = n < 32 ? 0x30 : 0x2c; rawset(s, CAN0 + f, c32(s, f) | 1u << (n & 31)); can_irq(s); }
static int can_nmb(MiniHalo *s) { return MIN((c32(s, 0) & 0x7f) + 1, 64); }
static void can_tx(MiniHalo *s, int n)
{
    uint32_t mb = 0x80 + 16 * n, cs = c32(s, mb), idw = c32(s, mb + 4), id = cs & (1u << 21) ? idw & 0x1fffffff : (idw >> 18) & 0x7ff;
    int dlc = MIN((cs >> 16) & 15, 8); uint8_t d[8];
    for (int k = 0; k < 8; k++) { d[k] = c32(s, mb + 8 + (k & 4)) >> (8 * (3 - (k & 3))); }
    if (s->can.out) {
        fprintf(s->can.out, "%" PRId64 " %x ", qemu_clock_get_ms(QEMU_CLOCK_VIRTUAL), id);
        for (int k = 0; k < dlc; k++) { fprintf(s->can.out, "%02x", d[k]); }
        fprintf(s->can.out, "\n"); fflush(s->can.out);
    }
    s->can.ntx++;
    rawset(s, CAN0 + mb, (cs & ~0x0f00ffffu) | (8u << 24) | (qemu_clock_get_us(QEMU_CLOCK_VIRTUAL) & 0xffff));
    can_flag(s, n);
}
static void can_rx(MiniHalo *s, uint32_t id, const uint8_t *d, int len)
{
    uint32_t mcr = c32(s, 0); int ext = id > 0x7ff;
    if (mcr & ((1u << 31) | (1u << 28))) { return; }                          /* disabled or halted */
    for (int pass = 0; pass < 2; pass++) {
        for (int n = 0; n < can_nmb(s); n++) {
            uint32_t mb = 0x80 + 16 * n, cs = c32(s, mb), code = (cs >> 24) & 15, idw = c32(s, mb + 4), mask, mid, fid;
            if (code != 4 && !(pass && (code == 2 || code == 6))) { continue; }
            if (!!(cs & (1u << 21)) != ext) { continue; }
            mask = (mcr & (1u << 16)) ? c32(s, 0x880 + 4 * n) : n == 14 ? c32(s, 0x14) : n == 15 ? c32(s, 0x18) : c32(s, 0x10);
            mid = ext ? idw & 0x1fffffff : idw & (0x7ffu << 18); fid = ext ? id : id << 18;
            if ((mid ^ fid) & mask & 0x1fffffff) { continue; }
            uint32_t w0 = 0, w1 = 0;
            for (int k = 0; k < len && k < 8; k++) { if (k < 4) { w0 |= (uint32_t)d[k] << (8 * (3 - k)); } else { w1 |= (uint32_t)d[k] << (8 * (7 - k)); } }
            rawset(s, CAN0 + mb + 4, (idw & 0xe0000000u) | fid); rawset(s, CAN0 + mb + 8, w0); rawset(s, CAN0 + mb + 12, w1);
            rawset(s, CAN0 + mb, (cs & 0xf0000000u) | ((code == 4 ? 2u : 6u) << 24) | (cs & (1u << 21)) | ((uint32_t)len << 16) | (qemu_clock_get_us(QEMU_CLOCK_VIRTUAL) & 0xffff));
            s->can.nrx++; can_flag(s, n);
            if (s->log > 2) { qemu_log("halo: CAN receives %x into buffer %d\n", id, n); }
            return;
        }
    }
    if (s->log > 2) { qemu_log("halo: CAN frame %x fits no buffer\n", id); }
}
/* HALO_CAN_CYCLE="<hex id>:<hex data>@<period ms>[/<hex data id>|/a] ...": frames sent by the board itself every period of the virtual clock (repeatable
 * runs; no feeder needed). "/<data id>": byte 1's low nibble counts 0..14 and byte 0 is the BMW checksum (CRC-8, polynomial 1D, over the data id's two
 * bytes and data bytes 1..n-1), as in hmiemu/ports/can_feed.py; "/a" only counts. */
static uint8_t crc8_1d(uint8_t c, uint8_t x) { c ^= x; for (int i = 0; i < 8; i++) { c = c & 0x80 ? (uint8_t)((c << 1) ^ 0x1d) : (uint8_t)(c << 1); } return c; }
static void can_cycle_parse(MiniHalo *s, const char *e)
{
    gchar **v = g_strsplit_set(e, " ,", 0);
    for (int i = 0; v[i] && s->can.ncy < 32; i++) {
        unsigned id, per = 100; char hx[40] = "", *p; if (sscanf(v[i], "%x:%39[0-9a-fA-F]", &id, hx) < 2) { continue; }
        typeof(s->can.cy[0]) *c = &s->can.cy[s->can.ncy++]; memset(c, 0, sizeof *c); c->id = id; c->crc = 0xffffffffu;
        for (; c->len < 8 && hx[2 * c->len] && hx[2 * c->len + 1]; c->len++) { unsigned b; sscanf(hx + 2 * c->len, "%2x", &b); c->d[c->len] = b; }
        if ((p = strchr(v[i], '@'))) { per = strtoul(p + 1, NULL, 10); } c->per = per ? per : 100;
        if ((p = strchr(v[i], '/'))) { c->crc = p[1] == 'a' ? 0x10000u : strtoul(p + 1, NULL, 16); }
        c->due = 10000000LL + 1000000LL * i;
    }
    g_strfreev(v);
}
static int can_cycle(MiniHalo *s)
{
    int64_t now = qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL);
    for (int i = 0; i < s->can.ncy; i++) {
        typeof(s->can.cy[0]) *c = &s->can.cy[i]; uint8_t d[8];
        if (now < c->due) { continue; }
        c->due += 1000000LL * c->per; if (c->due < now) { c->due = now + 1000000LL * c->per; }
        memcpy(d, c->d, 8);
        if (c->crc != 0xffffffffu && c->len > 1) {
            d[1] = (d[1] & 0xf0) | c->alive; c->alive = (c->alive + 1) % 15;
            if (c->crc < 0x10000u) { uint8_t k = crc8_1d(crc8_1d(0, c->crc & 0xff), c->crc >> 8); for (int j = 1; j < c->len; j++) { k = crc8_1d(k, d[j]); } d[0] = k; }
        }
        can_rx(s, c->id, d, c->len); return 1;
    }
    return 0;
}
static void can_poll(void *o)
{
    MiniHalo *s = o; char line[128]; int got = can_cycle(s);
    if (!got && s->can.in) {
        clearerr(s->can.in); fseek(s->can.in, s->can.pos, SEEK_SET);
        while (fgets(line, sizeof line, s->can.in)) {
            unsigned id; char hx[64] = ""; uint8_t d[8]; int n = 0;
            if (!strchr(line, '\n')) { break; }
            s->can.pos = ftell(s->can.in);
            if (sscanf(line, "%x %63s", &id, hx) < 1) { continue; }
            for (; n < 8 && hx[2 * n] && hx[2 * n + 1]; n++) { unsigned b; sscanf(hx + 2 * n, "%2x", &b); d[n] = b; }
            can_rx(s, id, d, n); got = 1; break;
        }
    }
    timer_mod(s->can.t, qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL) + (got ? 250000 : 1000000));
}
static void can_written(MiniHalo *s, uint32_t a, uint32_t prev)
{
    uint32_t o = a - CAN0, k = o & ~3u;
    if (k == 0) { uint32_t v = c32(s, 0) & ~((1u << 27) | (1u << 24) | (1u << 20) | (1u << 25));   /* acknowledge bits follow the request bits */
        if (v & (1u << 31)) { v |= (1u << 20) | (1u << 27); } else if ((v & (1u << 30)) && (v & (1u << 28))) { v |= (1u << 24) | (1u << 27); }
        rawset(s, CAN0, v); }
    if (k == 0x30 || k == 0x2c || k == 0x20) { rawset(s, CAN0 + k, prev & ~c32(s, k)); can_irq(s); }   /* flags (IFLAG, ESR1): write one to clear */
    if (k >= 0x80 && k < 0x80 + 16 * 64 && ((k - 0x80) & 15) == 0 && ((c32(s, k) >> 24) & 15) == 0xc && !(c32(s, 0) & (1u << 28))) { can_tx(s, (k - 0x80) / 16); }
}

/* ---- inter-core interrupts (MSCM as in the Vybrid reference manual, base 40085000 here): IRCPnIR at +800 + 4n (n = 0 the M4, 2 the A5,
 * found from the firmware: each core clears its own bits there, write one to clear), IRCPGIR at +820 (target list 23..16, filter 25..24:
 * 0 the list, 1 all others, 2 only the writer; interrupt number 1..0). Interrupt i of the M4 is its interrupt i (the M4's handler for
 * interrupt 1 clears bit 1); interrupt i of the A5 is shared peripheral interrupt i (identifier 32 + i). ---- */
#define MSCM 0x40085000u
static void mscm_update(MiniHalo *s)
{
    uint32_t m4 = rawget(s, MSCM + 0x800), a5 = rawget(s, MSCM + 0x808);
    for (int i = 0; i < 4; i++) {
        if (s->m4dev) { qemu_set_irq(qdev_get_gpio_in(s->m4dev, i), m4 >> i & 1); }
        qemu_set_irq(qdev_get_gpio_in(s->mpcore, i), a5 >> i & 1);
    }
}
static void mscm_generate(MiniHalo *s, uint32_t v)
{
    int me = current_cpu == CPU(s->m4) ? 0 : 2, tlf = (v >> 24) & 3; uint32_t list = (v >> 16) & 0xff;
    if (tlf == 1) { list = 0xffu & ~(1u << me); } else if (tlf == 2) { list = 1u << me; }
    for (int c = 0; c < 4; c++) { if (list >> c & 1) { rawset(s, MSCM + 0x800 + 4 * c, rawget(s, MSCM + 0x800 + 4 * c) | 1u << (v & 3)); } }
    if (s->log > 1) { qemu_log("halo: %s inter-core interrupt %u to cores %02x at %" PRId64 " ms\n", halo_who(s), v & 3, list, qemu_clock_get_ms(QEMU_CLOCK_VIRTUAL)); }
    mscm_update(s);
}

/* ---- OpenVG core (Vivante GC355) at 4004C000, interrupt 79 (shared interrupt 47): found from the A5's memory-region table (".mr_rwvu_OpenVGregs")
 * and its interrupt service. A stand-in as for the i.MX6's cores in minidig.c: identity 355 / 1215 (as the G30's GC355), all modules idle (004 =
 * 7FFFFFFF), interrupt acknowledge 010 (read clears), mask 014, the command processor (start address 654, control 658 bit 16): the stream is run
 * through, LOAD_STATE values are kept (state 0E01 = an event: becomes an interrupt bit), WAIT / LINK / CALL / RETURN / END followed; nothing is drawn.
 * GPU addresses are taken as physical. HALO_GPUTRACE=<file>: the stream's states and commands are written there for an off-line renderer
 * (records as minidig.c: 'S' state address, count, values | 'C' address, the two command words). ---- */
#define VG0 0x4004c000u
#define VG_IRQ 47
static void vg_irq(MiniHalo *s) { qemu_set_irq(qdev_get_gpio_in(s->mpcore, VG_IRQ), (s->vg.pending & s->vg.r[0x014 >> 2]) != 0); }
static void vg_step(void *o)
{
    MiniHalo *s = o; int budget = 20000;
    while (s->vg.running && budget-- > 0) {
        uint32_t w[2], op, n;
        address_space_read(&address_space_memory, s->vg.pc, MEMTXATTRS_UNSPECIFIED, w, 8); op = w[0] >> 27; s->vg.ncmd++;
        if (op == 1) {
            uint32_t st = w[0] & 0xffff, v; n = (w[0] >> 16) & 0x3ff; if (!n) { n = 1024; }
            if (s->vg.trace) { uint32_t hd[2] = { st, n | (w[0] & 0x04000000) << 5 }; fputc('S', s->vg.trace); fwrite(hd, 4, 2, s->vg.trace); }
            for (uint32_t i = 0; i < n; i++) {
                address_space_read(&address_space_memory, s->vg.pc + 4 + 4 * i, MEMTXATTRS_UNSPECIFIED, &v, 4); s->vg.nstate++; s->vg.st[(st + i) & 0xffff] = v;
                if (s->vg.trace) { fwrite(&v, 4, 1, s->vg.trace); }
                if (st + i == 0x0e01) { s->vg.pending |= 1u << (v & 0x1f); s->vg.nevent++; if (s->log > 1) { qemu_log("halo: GC355 event %u\n", v & 0x1f); } }
            }
            s->vg.pc += 4 * ((n + 2) & ~1u);
        } else {
            if (s->vg.trace) { uint32_t hd[3] = { s->vg.pc, w[0], w[1] }; fputc('C', s->vg.trace); fwrite(hd, 4, 3, s->vg.trace); }
            if (op == 2) { s->vg.running = 0; s->vg.pc += 8; if (s->log > 1) { qemu_log("halo: GC355 END\n"); } }
            else if (op == 7) { s->vg.pc += 8; break; }
            else if (op == 8) { s->vg.pc = w[1]; }
            else if (op == 0xa) { if (s->vg.nret < 8) { s->vg.ret[s->vg.nret++] = s->vg.pc + 8; } s->vg.pc = w[1]; }
            else if (op == 0xb) { s->vg.pc = s->vg.nret ? s->vg.ret[--s->vg.nret] : s->vg.pc + 8; }
            else if (op == 3 || op == 9 || op == 0xd) { s->vg.pc += 8; }
            else { if (s->log) { qemu_log("halo: GC355 command %08x %08x at %08x ? (stream stopped)\n", w[0], w[1], s->vg.pc); } s->vg.running = 0; }
        }
    }
    vg_irq(s);
    if (s->vg.trace) { fflush(s->vg.trace); }
    if (s->vg.running) { timer_mod(s->vg.t, qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL) + 200000); }
}
static uint32_t vg_read(MiniHalo *s, uint32_t o)
{
    uint32_t v = s->vg.r[(o & 0xfff) >> 2];
    switch (o & 0xffc) {
    case 0x000: v |= 0x30000; break;
    case 0x004: v = 0x7fffffff; break;
    case 0x020: v = 0x355; break;
    case 0x024: v = 0x1215; break;
    case 0x01c: v = getenv("HALO_VG_FEATURES") ? strtoul(getenv("HALO_VG_FEATURES"), NULL, 16) : 0x10000000; break;   /* developer: chip features (bit 26 = VG pipe) */
    case 0x034: v = 0x00042000; break;
    case 0x074: case 0x084: case 0x088: case 0x048: v = 0; break;
    case 0x010: v = s->vg.pending; s->vg.pending = 0; vg_irq(s); break;
    case 0x664: v = s->vg.pc; break;
    }
    return v;
}
static void vg_write(MiniHalo *s, uint32_t o, uint32_t v)
{
    o &= 0xffc; s->vg.r[o >> 2] = v;
    if (o == 0x658 && (v & 0x10000)) { s->vg.running = 1; s->vg.pc = s->vg.r[0x654 >> 2]; s->vg.nret = 0; timer_mod(s->vg.t, qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL) + 200000);
        if (s->log > 1) { qemu_log("halo: GC355 starts at %08x\n", s->vg.pc); } }
    if (o == 0x014) { vg_irq(s); }
}

/* ---- display controllers DCU0 / DCU1 (2D-ACE, the Vybrid DCU's relative) at 40028000 / 40038000, interrupts 74 / 75 (shared 42 / 43), from the
 * A5's memory-region table and its interrupt service (which reads the status +2C, bit 11 = an error, and masks everything with ones in +30, +80, +90).
 * Vybrid layout assumed: status +2C (write one to clear), mask +30 (one = masked). Modelled: a frame every 16.7 ms of the A5's time while the controller
 * runs (mode, +10 bits 1..0, not 0): status bits 0, 2, 3 (vertical sync, before vertical sync, blanking) and 12 (layer transfer finished); the interrupt line is on while status and not
 * mask; the register-transfer request (update mode +CC bit 30) is cleared at the frame. ---- */
static const uint32_t dcu_base[2] = { 0x40028000u, 0x40038000u };
/* "read registers" request (UPDATE_MODE +CC bit 30, as READREG in the Linux fsl-dcu driver): the shadow registers are taken over and the bit clears
 * itself. The real controller does it at the next vertical blank; the model does it after 100 us of the virtual clock, because the firmware waits for
 * it with a loop counter, which runs out before the next frame when the timers are slowed (run_qemu.sh). Status bits 10 (programming done) and 12 (layer
 * transfer finished) are set with it. */
static void dcu_irq(MiniHalo *s, int n);
static void dcu_readreg(void *o)
{
    MiniHalo *s = halo_global_get(); int n = (intptr_t)o; uint32_t b = dcu_base[n];
    rawset(s, b + 0xcc, rawget(s, b + 0xcc) & ~(1u << 30)); rawset(s, b + 0x2c, rawget(s, b + 0x2c) | (1u << 10) | (1u << 12)); dcu_irq(s, n);
}
static int64_t dcu_period(void)      /* 60 frames a second of the A5's time: scaled when its timer is slowed (MINIDIG_GTIMER_HZ below 160 MHz) */
{
    double hz = getenv("MINIDIG_GTIMER_HZ") ? strtod(getenv("MINIDIG_GTIMER_HZ"), NULL) : 160e6; return (int64_t)(16666667.0 * 160e6 / (hz > 0 ? hz : 160e6));
}
static void dcu_irq(MiniHalo *s, int n) { qemu_set_irq(qdev_get_gpio_in(s->mpcore, 42 + n), (rawget(s, dcu_base[n] + 0x2c) & ~rawget(s, dcu_base[n] + 0x30)) != 0); }
/* HALO_DCU_PPM=<prefix>: every HALO_DCU_EVERY frames (default 60) the running controller's layers are composed into <prefix><n>.ppm (n = 0 / 1), Vybrid
 * layer descriptors assumed (16 words from +200 per layer: 1 height 26..16 / width 10..0, 2 position y / x, 3 address, 4 enable 31, alpha 27..20,
 * format 19..16, blend mode 1..0; formats 4 RGB565, 5 RGB888, 6 ARGB8888, 11 ARGB1555, 12 ARGB4444, 3 / 8 eight-bit through the colour table at +2000);
 * the picture size is the largest layer extent. Layer 0 is drawn last (on top). For developers until a renderer in the core reads the frames. */
static void dcu_dump(MiniHalo *s, int n)
{
    const char *pre = getenv("HALO_DCU_PPM"); uint32_t b = dcu_base[n]; int W = 0, H = 0;
    if (!pre) { return; }
    for (int l = 0; l < 16; l++) { uint32_t *d = NULL, d1 = rawget(s, b + 0x200 + 0x40 * l), d2 = rawget(s, b + 0x204 + 0x40 * l), d4 = rawget(s, b + 0x20c + 0x40 * l); (void)d;
        if (!(d4 >> 31)) { continue; } int w = d1 & 0x7ff, h = (d1 >> 16) & 0x7ff, x = d2 & 0xfff, y = (d2 >> 16) & 0xfff; if (x + w > W) { W = x + w; } if (y + h > H) { H = y + h; } }
    if (W <= 0 || H <= 0 || W > 4096 || H > 4096) { return; }
    uint8_t *img = g_malloc0((size_t)W * H * 3);
    for (int l = 15; l >= 0; l--) {
        uint32_t d1 = rawget(s, b + 0x200 + 0x40 * l), d2 = rawget(s, b + 0x204 + 0x40 * l), ad = rawget(s, b + 0x208 + 0x40 * l), d4 = rawget(s, b + 0x20c + 0x40 * l);
        if (!(d4 >> 31)) { continue; }
        if (s->log) { qemu_log("halo: DCU%d layer %d: %08x %08x %08x %08x %08x %08x %08x\n", n, l, d1, d2, ad, d4, rawget(s, b + 0x210 + 0x40 * l), rawget(s, b + 0x214 + 0x40 * l), rawget(s, b + 0x218 + 0x40 * l)); }
        int w = d1 & 0x7ff, h = (d1 >> 16) & 0x7ff, x0 = d2 & 0xfff, y0 = (d2 >> 16) & 0xfff, fmt = (d4 >> 16) & 15, bpp = fmt == 6 ? 4 : fmt == 5 ? 3 : (fmt == 4 || fmt == 11 || fmt == 12) ? 2 : 1;
        int ab = d4 & 3; uint32_t ga = (d4 >> 20) & 0xff;
        uint8_t *line = g_malloc((size_t)w * bpp);
        for (int y = 0; y < h; y++) {
            address_space_read(&address_space_memory, ad + (hwaddr)y * w * bpp, MEMTXATTRS_UNSPECIFIED, line, (size_t)w * bpp);
            for (int x = 0; x < w; x++) {
                uint32_t r, g, bl, a = 255, v; uint8_t *p = line + x * bpp;
                switch (fmt) {
                case 6: v = ldl_le_p(p); a = v >> 24; r = (v >> 16) & 255; g = (v >> 8) & 255; bl = v & 255; break;
                case 5: bl = p[0]; g = p[1]; r = p[2]; break;
                case 4: v = lduw_le_p(p); r = (v >> 11) * 255 / 31; g = ((v >> 5) & 63) * 255 / 63; bl = (v & 31) * 255 / 31; break;
                case 11: v = lduw_le_p(p); a = v & 0x8000 ? 255 : 0; r = ((v >> 10) & 31) * 255 / 31; g = ((v >> 5) & 31) * 255 / 31; bl = (v & 31) * 255 / 31; break;
                case 12: v = lduw_le_p(p); a = (v >> 12) * 17; r = ((v >> 8) & 15) * 17; g = ((v >> 4) & 15) * 17; bl = (v & 15) * 17; break;
                default: v = rawget(s, b + 0x2000 + 4 * p[0]); a = v >> 24; r = (v >> 16) & 255; g = (v >> 8) & 255; bl = v & 255; if (!ab) { a = 255; } break;
                }
                if (ab == 0) { a = 255; } else if (ab == 1) { a = ga; } else if (ab == 3) { a = a * ga / 255; }
                int X = x0 + x, Y = y0 + y; if (X >= W || Y >= H) { continue; }
                uint8_t *q = img + ((size_t)Y * W + X) * 3;
                q[0] = (r * a + q[0] * (255 - a)) / 255; q[1] = (g * a + q[1] * (255 - a)) / 255; q[2] = (bl * a + q[2] * (255 - a)) / 255;
            }
        }
        g_free(line);
    }
    g_autofree char *f = g_strdup_printf("%s%d.ppm", pre, n), *t = g_strdup_printf("%s%d.ppm.tmp", pre, n);
    FILE *o = fopen(t, "wb"); if (o) { fprintf(o, "P6\n%d %d\n255\n", W, H); fwrite(img, 1, (size_t)W * H * 3, o); fclose(o); rename(t, f); }
    g_free(img);
}
static void dcu_frame(void *o)
{
    MiniHalo *s = halo_global_get(); int n = (intptr_t)o; uint32_t b = dcu_base[n];
    if (rawget(s, b + 0x10) & 3) {
        rawset(s, b + 0x2c, rawget(s, b + 0x2c) | 0x100d); s->dcu[n].frames++;      /* bit 12: the layer registers were taken over (the HMI waits for it) */
        rawset(s, b + 0xcc, rawget(s, b + 0xcc) & ~(1u << 30));
        { static int every = -1; if (every < 0) { every = getenv("HALO_DCU_EVERY") ? atoi(getenv("HALO_DCU_EVERY")) : 60; } if (every > 0 && s->dcu[n].frames % every == 0) { dcu_dump(s, n); } }
        dcu_irq(s, n);
    }
    timer_mod(s->dcu[n].t, qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL) + dcu_period());
}

static uint64_t io_read(void *opaque, hwaddr a, unsigned size)
{
    MiniHalo *s = opaque; uint32_t v = 0; gpointer p;
    /* developer: a debugger's read (no current processor) of 400FFFF8 gives the virtual time in microseconds (gdb physical memory mode) */
    if (!current_cpu && (a & ~3) == 0x400ffff8u) { return (uint32_t)qemu_clock_get_us(QEMU_CLOCK_VIRTUAL); }
    if (g_hash_table_lookup_extended(s->regs, GUINT_TO_POINTER((uint32_t)(a & ~3)), NULL, &p)) { v = GPOINTER_TO_UINT(p); }
    if (a >= DSPI0 && a < DSPI0 + 0x6000) {
        int n = (a - DSPI0) >> 12; uint32_t o = a & 0xffc;
        if (o == 0x2c) { v = (1u << 31) | (1u << 25) | (s->spi[n].nrx ? 1u << 17 : 0) | (MIN(s->spi[n].nrx, 15) << 4); }
        if (o == 0x38) { v = s->spi[n].nrx ? s->spi[n].rx[0] : 0; if (s->spi[n].nrx) { memmove(s->spi[n].rx, s->spi[n].rx + 1, --s->spi[n].nrx * 4); } }
    }
    if ((a & ~0xfffu) == VG0) {                       /* a modelled device: no poll inversion */
        v = vg_read(s, (uint32_t)a) >> ((a & 3) * 8);
        if (s->log && (s->log == 1 || !g_hash_table_contains(s->seen, GUINT_TO_POINTER((uint32_t)a)))) { qemu_log("halo: %s R %08x/%u = %08x pc %08x\n", halo_who(s), (uint32_t)a, size, v, halo_pc(s)); }
        g_hash_table_add(s->seen, GUINT_TO_POINTER((uint32_t)a));
        return size == 4 ? v : v & ((1u << (size * 8)) - 1);
    }
    if ((a & ~3u) == CAN0 + 8) { v = qemu_clock_get_us(QEMU_CLOCK_VIRTUAL) & 0xffff; }   /* free-running timer (1 MHz assumed) */
    if ((a & ~0xfffu) == SARADC0) {                                      /* successive-approximation A/D converter (MPC57xx SARADC layout) */
        uint32_t o = (a & 0xffc);
        if (o == 4) { v = rawget(s, SARADC0) & 1; }                        /* MSR: status 1 = powered down (MCR bit 0), 0 = idle */
        if (o >= 0x100 && o < 0x200) { int ch = (o - 0x100) / 4; v = 0x80000u | (ch < 96 ? s->adc[ch] : 0); }   /* CDR: valid (bit 19) and the result */
    }
    for (int i = 0; i < s->nhold; i++) { if (s->hold[i].a == (a & ~3)) { v = (v & ~s->hold[i].m) | (s->hold[i].v & s->hold[i].m); } }
    if (a == s->last) { s->count++; } else { s->last = a; s->count = 0; }
    int modelled = (a >= 0x40028000 && a < 0x40040000) || (a & ~0xfffu) == VG0 || (a & ~0xfffu) == CAN0 || (a >= DSPI0 && a < DSPI0 + 0x6000)
                || (a & ~0xfffu) == SARADC0 || (a & ~0xfffu) == MSCM;    /* devices with a model: their status is never inverted */
    if (s->count == s->poll && !modelled) {
        qemu_log("halo: %s polls %08x (value %08x) pc %08x\n", halo_who(s), (uint32_t)a, v, halo_pc(s));
        if (s->invert) { g_hash_table_add(s->inv, GUINT_TO_POINTER((uint32_t)(a & ~3))); }
    }
    if (g_hash_table_contains(s->inv, GUINT_TO_POINTER((uint32_t)(a & ~3)))) { v = ~v; }
    v >>= (a & 3) * 8;
    if (s->log && (s->log == 1 || (a >= s->lrlo && a < s->lrhi) || !g_hash_table_contains(s->seen, GUINT_TO_POINTER((uint32_t)a)))) {
        qemu_log("halo: %s R %08x/%u = %08x pc %08x\n", halo_who(s), (uint32_t)a, size, v, halo_pc(s));
    }
    g_hash_table_add(s->seen, GUINT_TO_POINTER((uint32_t)a));
    return size == 4 ? v : v & ((1u << (size * 8)) - 1);
}

static hwaddr halo_v2p(CPUState *cs, uint32_t va) { TranslateForDebugResult t; return cpu_translate_for_debug(cs, va, &t) ? t.physaddr : (hwaddr)-1; }
static void io_write(void *opaque, hwaddr a, uint64_t v, unsigned size)
{
    MiniHalo *s = opaque; uint32_t old = 0; gpointer p; uint32_t k = a & ~3, sh = (a & 3) * 8;
    if (g_hash_table_lookup_extended(s->regs, GUINT_TO_POINTER(k), NULL, &p)) { old = GPOINTER_TO_UINT(p); }
    uint32_t m = size == 4 ? 0xffffffffu : ((1u << (size * 8)) - 1) << sh, prev = old;
    old = (old & ~m) | (((uint32_t)v << sh) & m);
    if ((a & ~3) == QSPI0 + 0x160) { old = prev & ~(uint32_t)(v << sh); }       /* flags: write one to clear */
    g_hash_table_insert(s->regs, GUINT_TO_POINTER(k), GUINT_TO_POINTER(old));
    if (a >= CAN0 && a < CAN0 + 0x1000) { if (k == CAN0 + 0x30 || k == CAN0 + 0x2c || k == CAN0 + 0x20) { rawset(s, k, (uint32_t)(v << sh) & m); } can_written(s, a, prev); }
    if (s->log && (s->log == 1 || (a >= 0x400d8000 && a < 0x400d8400) || (a >= s->lrlo && a < s->lrhi) || !g_hash_table_contains(s->seen, (gpointer)((1ull << 32) | (uint32_t)a)))) {
        qemu_log("halo: %s W %08x/%u = %08x pc %08x\n", halo_who(s), (uint32_t)a, size, (uint32_t)v, halo_pc(s));
    }
    g_hash_table_add(s->seen, (gpointer)((1ull << 32) | (uint32_t)a));
    /* the key pair for a mode change: the target mode (31..28) is recorded as the current mode in the status word at +0 */
    if (a == 0x400d8004 && (v & 0xffff) == 0xa50f) {
        unsigned m = (uint32_t)v >> 28; rawset(s, 0x400d8000, (rawget(s, 0x400d8000) & 0x0fffffff) | (m << 28));
        /* core start (as the MPC57xx MC_ME: CCTLn = modes in which core n runs, CADDRn = start address, bit 0 = reset on the next mode
         * change): the A5 is core 1 (CCTL 400D81C4, CADDR 400D81E4), the M0+ core 2 (400D81CA, 400D81E8; not modelled); core status
         * 400D81C0 bit 1 = A5 running. A start address in the M4's flash view (below 40000000) is the A5's view 40000000 higher. */
        if (s->a5on == 4 && CPU(s->cpu)->halted && (rawget(s, 0x400d81e4) & 1) && (raw16(s, 0x400d81c4) >> m & 1)) {
            uint32_t at = rawget(s, 0x400d81e4) & ~1u; if (at >= 0x18000000 && at < 0x20000000) { at += 0x40000000; }
            qemu_log("halo: the M4 starts the A5 at %08x (mode %u) at %" PRId64 " ms\n", at, m, qemu_clock_get_ms(QEMU_CLOCK_VIRTUAL));
            cpu_reset(CPU(s->cpu)); s->cpu->env.regs[15] = at; CPU(s->cpu)->halted = 0; qemu_cpu_kick(CPU(s->cpu));
            rawset(s, 0x400d81c0, rawget(s, 0x400d81c0) | 2); s->a5on = 5;
        }
        if (m == 0xd && getenv("HALO_WAKE")) {   /* standby: the unit is woken at once; the M4 starts again at the address in 400D81E0 */
            qemu_log("halo: standby requested: wake-up at %08x\n", rawget(s, 0x400d81e0)); s->wake = rawget(s, 0x400d81e0);
            rawset(s, 0x400c5014, 2); qemu_system_reset_request(SHUTDOWN_CAUSE_GUEST_RESET);
        } else if (m == 0xd && s->a5on == 2 && CPU(s->cpu)->halted) {
            qemu_log("halo: the M4 enters mode 13: the A5 is released\n"); CPU(s->cpu)->halted = 0; qemu_cpu_kick(CPU(s->cpu)); s->a5on = 3;
        }
    }
    if (a >= QSPI0 && a < QSPI0 + 0x1000) {
        if ((a & ~3) == QSPI0 + 0x154 && s->qtxn < 60) { stl_le_p(s->qtx + s->qtxn, (uint32_t)v); s->qtxn += 4; }
        if ((a & ~3) == QSPI0 + 8) { qspi_ip(s, QSPI0); }
        if ((a & ~3) == QSPI0 + 0x16c) { rawset(s, QSPI0 + 0x10c, 0); }
    }
    if (a >= DSPI0 && a < DSPI0 + 0x6000 && (a & 0xfff) == 0x34 && size == 4) { dspi_push(s, (a - DSPI0) >> 12, (uint32_t)v); }
    if ((a & ~0xfffu) == VG0 && size == 4) { vg_write(s, (uint32_t)a, (uint32_t)v); }
    for (int n = 0; n < 2; n++) {
        if ((a & ~3u) == dcu_base[n] + 0x2c) { rawset(s, a & ~3u, prev & ~(uint32_t)(v << sh)); }        /* status: write one to clear */
        if ((a & ~3u) == dcu_base[n] + 0xcc && (rawget(s, a & ~3u) & (1u << 30))) { timer_mod(s->dcu[n].rr, qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL) + 100000); }
        if ((a & ~0xfffu) == dcu_base[n]) { dcu_irq(s, n); }
    }
    if ((a & ~3u) >= MSCM + 0x800 && (a & ~3u) < MSCM + 0x810) { rawset(s, a & ~3u, prev & ~(uint32_t)(v << sh)); mscm_update(s); }
    if ((a & ~3u) == MSCM + 0x820) { mscm_generate(s, (uint32_t)v); }
    if (a == 0x400c5014) { rawset(s, 0x400c5014, prev & ~(uint32_t)(v << sh)); }   /* wake-up unit (WKPU as on the MPC57xx: status WISR +14, write one to clear) */
    if (a >= EDMA_BASE && a < EDMA_BASE + 0x4000) { edma_wrote(s, a, size); }
    if (a == EDMA1 + 0x24) { rawset(s, a, prev & ~(uint32_t)v); edma_irq(s); }
    /* mode control at 400D8004: a mode change is requested with the key 5AF0 and then the inverted key A50F in the low half;
     * the target mode is in bits 31..28 (0 = reset). Unverified against a manual: the reset is what the firmware waits for. */
    int a5off = (a == 0x400d81c4 && current_cpu == CPU(s->cpu) && (v & 0xffff) == 0)      /* the A5 switches itself off */
             || (a == 0x40054000 && current_cpu == CPU(s->cpu));                              /* or runs its device shut-down (before a halt or a reset) */
    if ((a == 0x400d8004 && (v & 0xffff) == 0xa50f && (rawget(s, 0x400d8004) >> 28) == 0) || a5off) {
        if (a5off) { qemu_log("halo: the A5 %s pc %08x at %" PRId64 " ms\n", a == 0x40054000 ? "shuts its devices down" : "switches itself off (core control 0)", halo_pc(s), qemu_clock_get_ms(QEMU_CLOCK_VIRTUAL)); }
        else { qemu_log("halo: %s requests a reset (mode 0) pc %08x at %" PRId64 " ms\n", halo_who(s), halo_pc(s), qemu_clock_get_ms(QEMU_CLOCK_VIRTUAL)); }
        if (current_cpu && s->log) {     /* the requester's registers and the code addresses on its stack (who asked for the reset) */
            CPUARMState *e = &ARM_CPU(current_cpu)->env; uint32_t st[256];
            qemu_log("halo:   r0..r15"); for (int i = 0; i < 16; i++) { qemu_log(" %08x", e->regs[i]); }
            if (current_cpu == CPU(s->m4)) { uint32_t f[5] = { 0 }; cpu_memory_rw_debug(current_cpu, 0xe000ed28, f, sizeof f, 0);
                qemu_log(" CFSR %08x HFSR %08x MMFAR %08x BFAR %08x", f[0], f[1], f[3], f[4]);
                uint32_t psp = e->v7m.other_sp, fr[8] = { 0 }; cpu_memory_rw_debug(current_cpu, psp, fr, sizeof fr, 0);
                qemu_log(" psp %08x frame r0 %08x lr %08x pc %08x xpsr %08x", psp, fr[0], fr[5], fr[6], fr[7]); }
            if (current_cpu == CPU(s->cpu)) { uint32_t l = e->banked_r14[0]; hwaddr ph = halo_v2p(current_cpu, l);
                qemu_log(" usr sp %08x lr %08x (physical %08" PRIx64 ")", e->banked_r13[0], l, ph); }
            qemu_log("\n");
            if (cpu_memory_rw_debug(current_cpu, e->regs[13], st, sizeof st, 0) == 0) {
                qemu_log("halo:   stack:"); for (int i = 0; i < 256; i++) { uint32_t w = st[i]; if ((w >= 0x18f00000 && w < 0x19400000) || (w >= 0x59000000 && w < 0x59400000) || (current_cpu == CPU(s->cpu) && w >= 0x10000 && w < 0x4000000)) { qemu_log(" +%x:%08x", 4 * i, w); if (w < 0x4000000) { hwaddr ph = halo_v2p(current_cpu, w); if (ph != (hwaddr)-1) { qemu_log("=%08" PRIx64, ph); } } } } qemu_log("\n");
            }
        }
        if (current_cpu == CPU(s->cpu) && s->log) {      /* the A5's user stack too (the request comes through a kernel call) */
            CPUARMState *e = &ARM_CPU(current_cpu)->env; uint32_t st[256];
            int nst = 0; while (nst < 256 && cpu_memory_rw_debug(current_cpu, e->banked_r13[0] + 4 * nst, &st[nst], 4, 0) == 0) { nst++; }
            if (nst) {
                qemu_log("halo:   user stack:"); for (int i = 0; i < nst; i++) { uint32_t w = st[i]; if ((w >= 0x10000 && w < 0x4000000) && (w & 1)) { hwaddr ph = halo_v2p(current_cpu, w); if (ph >= 0x19000000 && ph < 0x19400000) { qemu_log(" +%x:%08x=%08" PRIx64, 4 * i, w, ph); } } } qemu_log("\n");
            }
        }
        if (current_cpu && getenv("HALO_DUMPVA")) {       /* developer: "<hex va>:<hex len>" of the requester's view, dumped at the request */
            unsigned va = 0, n = 0; uint32_t w[256]; sscanf(getenv("HALO_DUMPVA"), "%x:%x", &va, &n); n = MIN(n, sizeof w);
            if (cpu_memory_rw_debug(current_cpu, va, w, n, 0) == 0) { qemu_log("halo:   %08x:", va); for (unsigned i = 0; i < n / 4; i++) { qemu_log(" %08x", w[i]); } qemu_log("\n"); }
        }
        /* HALO_NORESET (developer): 1 = the A5's reset requests are only logged, 2 = also the M4's (to see how far the start gets without its supervisors),
         * 3 = the A5's and, once the M4 has started the A5, the M4's (the M4's first reset of a cold start still happens) */
        int keep = getenv("HALO_NORESET") ? atoi(getenv("HALO_NORESET")) : 0;
        int keepm4 = keep == 2 || (keep == 3 && s->a5on == 5);
        if (!a5off && !(keep >= 1 && current_cpu == CPU(s->cpu)) && !(keepm4 && current_cpu == CPU(s->m4))) { qemu_system_reset_request(SHUTDOWN_CAUSE_GUEST_RESET); }
    }
}

/* HALO_PCSAMPLE=<us> (developer): every <us> of virtual time the A5's pc (and its physical address), mode and the M4's pc are logged ("pcs" lines) */
static void pc_sample(void *o)
{
    MiniHalo *s = o; CPUARMState *e = &s->cpu->env; uint32_t pc = e->regs[15];
    qemu_log("pcs %" PRId64 " %08x %08" PRIx64 " %02x %08x\n", qemu_clock_get_us(QEMU_CLOCK_VIRTUAL), pc, (uint64_t)halo_v2p(CPU(s->cpu), pc), cpsr_read(e) & 0x1f, s->m4 ? s->m4->env.regs[15] : 0);
    timer_mod(s->pcs, qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL) + s->pcs_ns);
}
static const MemoryRegionOps io_ops = { .read = io_read, .write = io_write, .endianness = DEVICE_LITTLE_ENDIAN,
    .valid = { .min_access_size = 1, .max_access_size = 4 }, .impl = { .min_access_size = 1, .max_access_size = 4 } };

typedef struct { MiniHalo *s; uint32_t base; } FFWin;
static uint64_t ff_read(void *o, hwaddr a, unsigned size)
{
    FFWin *f = o; MiniHalo *s = f->s; uint32_t ad = f->base + (uint32_t)a;
    if (s->log && !g_hash_table_contains(s->seen, (gpointer)((2ull << 32) | (ad & ~0x3fu)))) {     /* first read of each 64-byte line of erased flash */
        g_hash_table_add(s->seen, (gpointer)((2ull << 32) | (ad & ~0x3fu)));
        qemu_log("halo: %s reads erased flash %08x/%u pc %08x\n", halo_who(s), ad, size, halo_pc(s));
    }
    return ~0ull;
}
static void ff_write(void *o, hwaddr a, uint64_t v, unsigned size) { }
static const MemoryRegionOps ff_ops = { .read = ff_read, .write = ff_write, .endianness = DEVICE_LITTLE_ENDIAN };

/* Double-rate read calibration. While the AHB read sequence (BFGENCR, QuadSPI register 20, bits 15..12) is sequence 15, the M4 reads the first
 * 16 KB of the 20000000 window to see the flash's data learning pattern (the byte it wrote with command 4A): in quad double-rate mode each
 * bit of the pattern is one nibble (all four lines high or low), bit 0 in the nibble at bit 24, then 28, 16, 20, 8, 12, 0, 4 (the order the
 * M4's check uses). Whether a read sees the pattern depends on the sample point: the coarse phase (QuadSPI MCR bits 31..29, in quarter clocks;
 * the M4 steps through the codes 0, 3, 2, 5, 4, 7, 6 in that order, taken here as phases 0..6) plus the fine delay (register 24, tap in bits
 * 5..0, HALO_CAL_PS picoseconds per tap, default 70). The clock period comes from the PLL's multiplier (400D4128 bits 7..0, 1.25 MHz per step:
 * the M4 sweeps 45..65 MHz). Inside the data eye HALO_CAL_EYE="<from ps>:<to ps>" (default 2000:9000) the pattern is read, outside it is
 * read inverted. Assumed model (no manual): it is a physical eye that the M4's own algorithm (window per phase and clock, delay per tap from
 * the shift of the window edges with the clock period, centre of the widest window with 1.5 ns margins) accepts. HALO_CAL=0 switches it off. */
typedef struct { MiniHalo *s; uint8_t data[0x4000]; int ps, a, b; } TapWin;
static uint64_t tap_read(void *o, hwaddr a, unsigned size)
{
    TapWin *t = o; MiniHalo *s = t->s; uint32_t v = 0;
    for (unsigned i = 0; i < size; i++) { v |= (uint32_t)t->data[a + i] << (8 * i); }
    if (((rawget(s, QSPI0 + 0x20) >> 12) & 15) == 15) {
        static const int phase_of_code[8] = { 0, -1, 2, 1, 4, 3, 6, 5 };
        static const int nib[8] = { 24, 28, 16, 20, 8, 12, 0, 4 };
        uint32_t mfd = rawget(s, 0x400d4128) & 0xff, pat = 0, tap = rawget(s, QSPI0 + 0x24) & 0x3f;
        int ph = phase_of_code[rawget(s, QSPI0) >> 29]; if (ph < 0) { ph = 0; }
        int64_t period = mfd ? 1000000ll * 4 / (mfd * 5) : 18182;           /* ps */
        int64_t at = ph * period / 4 + (int64_t)tap * t->ps;
        for (int i = 0; i < 8; i++) { if (s->dlp >> i & 1) { pat |= 0xfu << nib[i]; } }
        v = (at >= t->a && at <= t->b) ? pat : ~pat;
        v >>= (a & 3) * 8;
    }
    return size == 4 ? v : v & ((1u << (size * 8)) - 1);
}
static const MemoryRegionOps tap_ops = { .read = tap_read, .endianness = DEVICE_LITTLE_ENDIAN, .valid = { .min_access_size = 1, .max_access_size = 4 } };

static MiniHalo *halo_global;
static MiniHalo *halo_global_get(void) { return halo_global; }
static void halo_save(void) { if (halo_global && halo_global->ee.file) { g_file_set_contents(halo_global->ee.file, (char *)halo_global->ee.mem, halo_global->ee.size, NULL); } }
static void halo_reset(void *opaque)
{
    MiniHalo *s = opaque; CPUARMState *env = &s->cpu->env;
    qemu_log("halo: reset\n");
    if (s->m4) { cpu_reset(CPU(s->m4)); if (s->wake) { s->m4->env.regs[15] = s->wake & ~1u; s->m4->env.thumb = 1; s->wake = 0; } }
    cpu_reset(CPU(s->cpu));
    env->regs[15] = s->entry;
    if (s->a5on == 5) { s->a5on = 4; rawset(s, 0x400d81c0, rawget(s, 0x400d81c0) & ~2u); }
    /* a reset clears the mode entry unit's core control and start-address words (otherwise the M4's first mode change after a reset would start the
     * A5 with the old values, long before its clocks and DRAM are set up) and the inter-core interrupt flags */
    for (uint32_t r = 0x400d81c4; r < 0x400d81f0; r += 4) { rawset(s, r, 0); }
    for (uint32_t r = MSCM + 0x800; r < MSCM + 0x824; r += 4) { rawset(s, r, 0); }
    if (s->a5on != 1) { s->cpu->env.regs[15] = s->entry; CPU(s->cpu)->halted = 1; }
}

static void minihalo_init(MachineState *machine)
{
    MiniHalo *s = MINIHALO(machine); const char *e; int n = 0;
    Object *co = object_new(machine->cpu_type);
    s->cpu = ARM_CPU(co);
    object_property_set_uint(co, "midr", 0x410fc051, &error_fatal);        /* Cortex-A5 r0p1: the kernel refuses r0p0 */
    object_property_set_uint(co, "reset-cbar", 0x40002000, &error_fatal);   /* private peripherals (a guess, as on the Vybrid) */
    qdev_realize(DEVICE(co), NULL, &error_fatal);
    s->regs = g_hash_table_new(g_direct_hash, g_direct_equal); s->seen = g_hash_table_new(g_direct_hash, g_direct_equal);
    s->poll = getenv("HALO_POLL") ? atoi(getenv("HALO_POLL")) : 3000; s->invert = getenv("HALO_INVERT") ? atoi(getenv("HALO_INVERT")) : 0;
    s->inv = g_hash_table_new(g_direct_hash, g_direct_equal);
    if ((e = getenv("HALO_HOLD"))) {              /* "addr=value/mask ..." bits that always read as given */
        gchar **v = g_strsplit_set(e, " ,", 0);
        for (int i = 0; v[i] && s->nhold < 64; i++) { unsigned a, x, m = 0xffffffffu; if (sscanf(v[i], "%x=%x/%x", &a, &x, &m) >= 2) { s->hold[s->nhold].a = a; s->hold[s->nhold].v = x; s->hold[s->nhold++].m = m; } }
        g_strfreev(v);
    }
    /* the three PLLs (blocks at 400D40A0, 400D4120, 400D41A0: control +0, status +4, divider +8, fraction +C, as on the PLLDIG of the MPC57xx):
     * the M4's clock monitor waits until each has bits 9..8 of the control word set and the lock bit (status bit 2). Assumed: they read so
     * from reset (the firmware never writes the control word); the PLLs are not modelled further. */
    for (uint32_t pl = 0x400d40a0; pl <= 0x400d41a0; pl += 0x80) { rawset(s, pl, 0x300); rawset(s, pl + 4, 4); }
    /* A/D results (HALO_ADC="<channel>=<hex value> ...", default for every channel HALO_ADC_ALL, 0x9C0): 12-bit results; the M4's start-up waits
     * for channel 0 or 1 at 0x378 or more (a supply or reference input; scale not known) */
    { int all = getenv("HALO_ADC_ALL") ? strtoul(getenv("HALO_ADC_ALL"), NULL, 16) : 0x9c0; for (int i = 0; i < 96; i++) { s->adc[i] = all; }
      if ((e = getenv("HALO_ADC"))) { gchar **v = g_strsplit_set(e, " ,", 0); for (int i = 0; v[i]; i++) { unsigned c, x; if (sscanf(v[i], "%u=%x", &c, &x) == 2 && c < 96) { s->adc[c] = x; } } g_strfreev(v); } }
    s->ee.size = getenv("HALO_EE_SIZE") ? strtoul(getenv("HALO_EE_SIZE"), NULL, 16) : 0x8000; s->ee.mem = g_malloc(s->ee.size); memset(s->ee.mem, 0xff, s->ee.size);
    s->ee.bus = getenv("HALO_EE_BUS") ? atoi(getenv("HALO_EE_BUS")) : 5; s->ee.pcs = getenv("HALO_EE_PCS") ? atoi(getenv("HALO_EE_PCS")) : 0;
    s->ee.abytes = s->ee.size > 0x10000 ? 3 : 2;
    if ((s->ee.file = getenv("HALO_EEPROM"))) { gchar *d; gsize l; if (g_file_get_contents(s->ee.file, &d, &l, NULL)) { memcpy(s->ee.mem, d, MIN(l, s->ee.size)); g_free(d); } }
    s->log = getenv("HALO_LOG") ? atoi(getenv("HALO_LOG")) : 0;
    if (getenv("HALO_LOGRANGE")) { sscanf(getenv("HALO_LOGRANGE"), "%x-%x", &s->lrlo, &s->lrhi); }     /* every access in this range is logged */
    s->entry = getenv("HALO_ENTRY") ? strtoul(getenv("HALO_ENTRY"), NULL, 16) : 0x590C0000;
    {   /* the Cortex-A5's private peripherals (SCU, interrupt controller, global and private timers) at the base the firmware uses */
        DeviceState *mp = qdev_new(TYPE_A9MPCORE_PRIV);
        qdev_prop_set_uint32(mp, "num-cpu", 1); qdev_prop_set_uint32(mp, "num-irq", 192);
        s->mpcore = mp;
        sysbus_realize_and_unref(SYS_BUS_DEVICE(mp), &error_fatal);
        sysbus_mmio_map(SYS_BUS_DEVICE(mp), 0, 0x40002000);
        sysbus_connect_irq(SYS_BUS_DEVICE(mp), 0, qdev_get_gpio_in(DEVICE(s->cpu), ARM_CPU_IRQ));
        sysbus_connect_irq(SYS_BUS_DEVICE(mp), 1, qdev_get_gpio_in(DEVICE(s->cpu), ARM_CPU_FIQ));
    }
    memory_region_init_io(&s->io, NULL, &io_ops, s, "halo.io", 0x100000000ull);
    memory_region_add_subregion_overlap(get_system_memory(), 0, &s->io, -1000);
    {   /* the serial flash windows read as erased flash (all ones) where nothing is programmed */
        static const uint32_t w[][2] = { { 0x18000000, 0x02000000 }, { 0x20000000, 0x02000000 }, { 0x58000000, 0x02000000 }, { 0x60000000, 0x02000000 } };
        for (int i = 0; i < 4; i++) { MemoryRegion *m = g_new(MemoryRegion, 1); FFWin *f = g_new(FFWin, 1); f->s = s; f->base = w[i][0];
            memory_region_init_io(m, NULL, &ff_ops, f, "halo.erased", w[i][1]);
            memory_region_add_subregion_overlap(get_system_memory(), w[i][0], m, -500); }
    }
    if ((e = getenv("HALO_RAM") ?: "1e000000:100000 " "3e000000:2000000 " "80000000:10000000")) {   /* defaults: M4 SRAM, system SRAM, DRAM */
        gchar **v = g_strsplit_set(e, " ,", 0);
        for (int i = 0; v[i]; i++) { uint32_t a, z; if (sscanf(v[i], "%x:%x", &a, &z) == 2) {
            MemoryRegion *m = g_new(MemoryRegion, 1); g_autofree char *nm = g_strdup_printf("halo.ram%d", n++);
            memory_region_init_ram(m, NULL, nm, z, &error_fatal); memory_region_add_subregion(get_system_memory(), a, m); } }
        g_strfreev(v);
    }
    if ((e = getenv("HALO_ALIAS") ?: "7e000000:3e000000:2000000")) {          /* "<new addr>:<existing addr>:<size>": a second view of memory */
        gchar **v = g_strsplit_set(e, " ,", 0);
        for (int i = 0; v[i]; i++) { uint32_t a, b, z; if (sscanf(v[i], "%x:%x:%x", &a, &b, &z) == 3) {
            MemoryRegion *m = g_new(MemoryRegion, 1); memory_region_init_alias(m, NULL, "halo.alias2", get_system_memory(), b, z);
            memory_region_add_subregion(get_system_memory(), a, m); } }
        g_strfreev(v);
    }
    n = 0;
    if ((e = getenv("HALO_FLASH"))) {
        gchar **v = g_strsplit_set(e, " ,", 0);
        for (int i = 0; v[i]; i++) { uint32_t a; char *f = strchr(v[i], ':'); if (!f) { continue; } a = strtoul(v[i], NULL, 16); f++;
            gchar *data; gsize len; if (!g_file_get_contents(f, &data, &len, NULL)) { error_report("cannot read %s", f); exit(1); }
            MemoryRegion *m = g_new(MemoryRegion, 1); g_autofree char *nm = g_strdup_printf("halo.flash%d", n++);
            memory_region_init_ram(m, NULL, nm, QEMU_ALIGN_UP(len, 4096), &error_fatal);
            memory_region_add_subregion(get_system_memory(), a, m);
            memcpy(memory_region_get_ram_ptr(m), data, len); g_free(data); memory_region_set_readonly(m, true);
            if (a >= 0x40000000 && a < 0x80000000 && !getenv("HALO_NOALIAS")) {   /* the same flash also appears 0x40000000 lower */
                MemoryRegion *al = g_new(MemoryRegion, 1); memory_region_init_alias(al, NULL, "halo.alias", m, 0, QEMU_ALIGN_UP(len, 4096));
                memory_region_add_subregion(get_system_memory(), a - 0x40000000, al); } }
        g_strfreev(v);
    }
    if ((e = getenv("HALO_PATCH"))) {     /* developer: HALO_PATCH="<hex address>:<hex bytes> ..." changes the loaded flash images (experiments only) */
        gchar **v = g_strsplit_set(e, " ,", 0);
        for (int i = 0; v[i]; i++) { unsigned a; char hx[129] = ""; uint8_t b[64]; int nb = 0;
            if (sscanf(v[i], "%x:%128[0-9a-fA-F]", &a, hx) != 2) { continue; }
            for (; nb < 64 && hx[2 * nb] && hx[2 * nb + 1]; nb++) { unsigned x; sscanf(hx + 2 * nb, "%2x", &x); b[nb] = x; }
            address_space_write_rom(&address_space_memory, a, MEMTXATTRS_UNSPECIFIED, b, nb); qemu_log("halo: patch %08x (%d bytes)\n", a, nb); }
        g_strfreev(v);
    }
    s->a5on = getenv("HALO_A5") ? atoi(getenv("HALO_A5")) : 1;
    if (getenv("HALO_M4")) {                                   /* HALO_M4=<hex vector table address> */
        MemoryRegion *bt = g_new(MemoryRegion, 1); uint8_t tbl[0x1000];       /* the first words of the M4's table appear at 0 (a copy) */
        address_space_read(&address_space_memory, strtoul(getenv("HALO_M4"), NULL, 16), MEMTXATTRS_UNSPECIFIED, tbl, sizeof(tbl));
        memory_region_init_ram(bt, NULL, "halo.m4boot", 0x1000, &error_fatal);
        memcpy(memory_region_get_ram_ptr(bt), tbl, sizeof(tbl));
        memory_region_add_subregion_overlap(get_system_memory(), 0, bt, 1);
        DeviceState *d = qdev_new(TYPE_ARMV7M);
        Clock *ck = clock_new(OBJECT(machine), "m4clk");
        clock_set_hz(ck, getenv("HALO_M4_HZ") ? strtoul(getenv("HALO_M4_HZ"), NULL, 0) : 160000000);   /* the M4's clock (SysTick); lower = its time runs slower against the emulated A5 */
        qdev_prop_set_uint32(d, "num-irq", 240);
        qdev_prop_set_uint8(d, "num-prio-bits", 4);
        qdev_prop_set_string(d, "cpu-type", ARM_CPU_TYPE_NAME("cortex-m4"));
                qdev_connect_clock_in(d, "cpuclk", ck);
        qdev_connect_clock_in(d, "refclk", ck);
        object_property_set_link(OBJECT(d), "memory", OBJECT(get_system_memory()), &error_abort);
        object_property_add_child(OBJECT(machine), "m4", OBJECT(d));
        sysbus_realize_and_unref(SYS_BUS_DEVICE(d), &error_fatal); s->m4dev = d;
        s->m4 = ARM_CPU(first_cpu == CPU(s->cpu) ? CPU_NEXT(first_cpu) : first_cpu);
        for (CPUState *c = first_cpu; c; c = CPU_NEXT(c)) { if (c != CPU(s->cpu)) { s->m4 = ARM_CPU(c); } }
    }
    if (!getenv("HALO_CAL") || atoi(getenv("HALO_CAL"))) {   /* the calibration answer over the start of the sound data (loaded already) */
        TapWin *t = g_new0(TapWin, 1); MemoryRegion *m = g_new(MemoryRegion, 1); t->s = s;
        t->ps = getenv("HALO_CAL_PS") ? atoi(getenv("HALO_CAL_PS")) : 70; t->a = 2000; t->b = 9000;
        if (getenv("HALO_CAL_EYE")) { sscanf(getenv("HALO_CAL_EYE"), "%d:%d", &t->a, &t->b); }
        address_space_read(&address_space_memory, 0x20000000, MEMTXATTRS_UNSPECIFIED, t->data, sizeof(t->data));
        memory_region_init_io(m, NULL, &tap_ops, t, "halo.taps", sizeof(t->data));
        memory_region_add_subregion_overlap(get_system_memory(), 0x20000000, m, 10);
    }
    s->can.irq = getenv("HALO_CAN_IRQ") ? atoi(getenv("HALO_CAN_IRQ")) : -1;
    if ((e = getenv("HALO_CAN"))) {
        g_autofree char *fi = g_strdup_printf("%s.in", e), *fo = g_strdup_printf("%s.out", e);
        s->can.in = fopen(fi, "r"); if (!s->can.in) { fclose(fopen(fi, "w")); s->can.in = fopen(fi, "r"); }
        s->can.out = fopen(fo, "w");
    }
    if ((e = getenv("HALO_CAN_CYCLE"))) { can_cycle_parse(s, e); }
    s->can.t = timer_new_ns(QEMU_CLOCK_VIRTUAL, can_poll, s); timer_mod(s->can.t, 1000000);
    s->vg.t = timer_new_ns(QEMU_CLOCK_VIRTUAL, vg_step, s);
    for (intptr_t n = 0; n < 2; n++) { s->dcu[n].t = timer_new_ns(QEMU_CLOCK_VIRTUAL, dcu_frame, (void *)n); s->dcu[n].rr = timer_new_ns(QEMU_CLOCK_VIRTUAL, dcu_readreg, (void *)n); timer_mod(s->dcu[n].t, 16666667); }
    if (getenv("HALO_GPUTRACE")) { s->vg.trace = fopen(getenv("HALO_GPUTRACE"), "wb"); }
    if (getenv("HALO_PCSAMPLE")) { s->pcs_ns = 1000LL * atoi(getenv("HALO_PCSAMPLE")); if (s->pcs_ns > 0) { s->pcs = timer_new_ns(QEMU_CLOCK_VIRTUAL, pc_sample, s); timer_mod(s->pcs, s->pcs_ns); } }
    qemu_register_reset(halo_reset, s); halo_global = s; atexit(halo_save);
}

static void minihalo_class_init(ObjectClass *oc, const void *data)
{
    MachineClass *mc = MACHINE_CLASS(oc);
    mc->desc = "Halo single-chip cluster, Cortex-A5 graphics core (MAC57D5xx class)";
    mc->init = minihalo_init; mc->max_cpus = 2; mc->ignore_memory_transaction_failures = true;
    mc->default_cpu_type = ARM_CPU_TYPE_NAME("cortex-a9"); mc->no_parallel = 1; mc->no_floppy = 1; mc->no_cdrom = 1;
    mc->default_ram_id = "minihalo.ram";
}

static const TypeInfo minihalo_typeinfo = { .name = TYPE_MINIHALO, .parent = TYPE_MACHINE, .class_init = minihalo_class_init,
    .instance_size = sizeof(MiniHalo), .interfaces = arm_machine_interfaces };
static void minihalo_register(void) { type_register_static(&minihalo_typeinfo); }
type_init(minihalo_register)
