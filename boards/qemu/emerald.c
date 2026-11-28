/*
 * SPDX-License-Identifier: GPL-2.0-or-later
 * Fujitsu "Emerald" graphics SoC (MB86R11 "Emerald-L" / MB86R12 "Emerald-P": ARM Cortex-A9 with Fujitsu's own OpenGL ES 2.0
 * graphics core) as used in BMW clusters whose graphics unit runs an INTEGRITY kernel linked at 80000000 (KOMBI-FPK_BO02, probably
 * KOMBI-JCI01). Built into QEMU by boards/qemu/build.sh (copied to hw/arm/emerald.c).
 *
 * Memory map as far as the firmware's own region tables say (see docs/families/bmw-emerald.md): RAM at 80000000, NOR flash at
 * E0000000, peripherals between 28000000 and 3FFFFFFF. No manual of the chip is public; every peripheral is therefore a model
 * built from what the firmware does, and marked as such in the family document.
 *
 * Environment:
 *   EMERALD_ENTRY = hex address where the first processor starts (default E01A0000: the INTEGRITY kernel image's reset vector)
 *   EMERALD_CBAR  = hex base of the Cortex-A9 private peripherals (GIC, timers); default FFFFA000: the kernel enables the interrupt controller at FFFFB000 and the CPU interface at FFFFA100 (physical addresses)
 *   EMERALD_LOG   = 1 logs the first accesses to each otherwise unmodelled register
 *   EMERALD_CAN   = <prefix>: CAN frames the firmware sends go to <prefix>.<n>.out, frames appended to <prefix>.<n>.in are received (n = controller 0 / 1)
 *   EMERALD_NOVSYNC = 1: no 60 Hz frame-sync interrupts
 *   (the board sets EMERALD_LOADCLR for the patched A9 private timer, see build.sh)
 */
#include "qemu/osdep.h"
#include "qapi/error.h"
#include "hw/arm/boot.h"
#include "hw/arm/machines-qom.h"
#include "hw/core/boards.h"
#include "hw/core/qdev-properties.h"
#include "hw/core/sysbus.h"
#include "hw/cpu/a9mpcore.h"
#include "hw/core/cpu.h"
#include "target/arm/cpu.h"
#include "qemu/error-report.h"
#include "qemu/log.h"
#include "system/address-spaces.h"
#include "system/system.h"
#include "system/qtest.h"
#include "system/reset.h"
#include "qemu/timer.h"
#include "hw/core/irq.h"
#include "hw/char/serial-mm.h"
#include "hw/block/flash.h"
#include "hw/core/qdev-clock.h"

struct Can;
typedef struct Emerald {
    MachineState parent;
    ARMCPU cpu;
    A9MPPrivState mpcore;
    MemoryRegion flash, catchall;
    QEMUTimer *vsync, *pulse_t; int pulse_state; MemoryRegion gpio, spi, eint, cs;
    struct Can *can[2];
    int log;
    GHashTable *seen;
} Emerald;

#define TYPE_EMERALD MACHINE_TYPE_NAME("emerald")
OBJECT_DECLARE_SIMPLE_TYPE(Emerald, EMERALD)

static uint32_t entry_pc = 0xE01A0000; static hwaddr emerald_cbar = 0xFFFFA000;

/* ---- catch-all: every address nobody models. Reads give 0; the first accesses to each address are logged ---- */
/* registers whose value the firmware needs; chip id: the BSP's clock code tells 0x865212F1..F3 (three revisions) from 0x20100000 */
static struct { hwaddr a; uint32_t v; } regs[] = {
    { 0x3D100000, 0x865212F3 },
    /* clock set-up as the kernel's clock code reads it (code at 8002EB60): word 3D100600 bits 7..2 = PLL multiplier (16: 33.33 MHz crystal * 16 = 533 MHz),
       bit 0 = 0 selects the clock register at 3B500000 (bits 11..8 = 0: divide by 2); domain dividers (value + 1) are bytes at +0x100, +0x140, +0x190, +0x1B0 - values are plausible, not verified */
    { 0x3A000718, 1 },     /* APIX receiver 0: bit 0 polled after the driver enables the receiver (link / PLL lock; meaning unverified) */
    { 0x3D100600, 0x40 }, { 0x3B500000, 0 }, { 0x3B500100, 0 }, { 0x3B500140, 1 }, { 0x3B500190, 1 }, { 0x3B5001B0, 3 },
};
static hwaddr logall_lo, logall_hi;     /* EMERALD_LOGALL=<hex lo>:<hex hi>: every access in the range is logged */
/* the graphics / display block ("GDC", D0800000..D086FFFF) and region D (D1000000..D11FFFFF): registers kept as written, so that the driver reads back
 * what it set (their meaning is being worked out from the driver; see docs/families/bmw-i8.md) */
static uint8_t gdc_mem[0x70000], gdd_mem[0x200000];
static uint8_t *gdc_at(hwaddr a) { return a >= 0xD0800000 && a < 0xD0870000 ? gdc_mem + (a - 0xD0800000) : a >= 0xD1000000 && a < 0xD1200000 ? gdd_mem + (a - 0xD1000000) : NULL; }
static uint64_t catch_read(void *opaque, hwaddr a, unsigned sz)
{
    Emerald *s = opaque;
    if (a >= logall_lo && a < logall_hi) { qemu_log("emerald: R %08x/%u pc=%08x\n", (unsigned)a, sz, (unsigned)s->cpu.env.regs[15]); }
    for (int i = 0; i < ARRAY_SIZE(regs); i++) { if (regs[i].a == (a & ~3ull)) { return regs[i].v >> (8 * (a & 3)); } }
    if (gdc_at(a)) { uint8_t *p = gdc_at(a); return sz == 4 ? ldl_le_p(p) : sz == 2 ? lduw_le_p(p) : *p; }
    if (s->log) {
        guint k = (guint)(a & ~3u);
        int n = GPOINTER_TO_INT(g_hash_table_lookup(s->seen, GUINT_TO_POINTER(k | 1)));
        if (n < 3) { g_hash_table_insert(s->seen, GUINT_TO_POINTER(k | 1), GINT_TO_POINTER(n + 1));
            qemu_log("emerald: read  %08x/%u pc=%08x\n", (unsigned)a, sz, (unsigned)s->cpu.env.regs[15]); }
    }
    return 0;
}
static void catch_write(void *opaque, hwaddr a, uint64_t v, unsigned sz)
{
    Emerald *s = opaque;
    if (a >= logall_lo && a < logall_hi) { qemu_log("emerald: W %08x/%u = %08x pc=%08x\n", (unsigned)a, sz, (unsigned)v, (unsigned)s->cpu.env.regs[15]); }
    if (a == 0xD080000C || a == 0xD081000C) {  /* display 0 / 1 interrupt status: write 1 to clear; bit 0 = frame sync (interrupt id 33 / 37) */
        uint32_t o = a - 0xD0800000;
        stl_le_p(gdc_mem + o, ldl_le_p(gdc_mem + o) & ~(uint32_t)v);
        qemu_set_irq(qdev_get_gpio_in(DEVICE(&s->mpcore), (o ? 37 : 33) - 32), ldl_le_p(gdc_mem + o) & 1); return;
    }
    if (gdc_at(a)) { uint8_t *p = gdc_at(a); if (sz == 4) { stl_le_p(p, v); } else if (sz == 2) { stw_le_p(p, v); } else { *p = v; } }
    if (s->log) {
        guint k = (guint)(a & ~3u);
        int n = GPOINTER_TO_INT(g_hash_table_lookup(s->seen, GUINT_TO_POINTER(k | 2)));
        if (n < 3) { g_hash_table_insert(s->seen, GUINT_TO_POINTER(k | 2), GINT_TO_POINTER(n + 1));
            qemu_log("emerald: write %08x/%u = %08x pc=%08x\n", (unsigned)a, sz, (unsigned)v, (unsigned)s->cpu.env.regs[15]); }
    }
}
static const MemoryRegionOps catch_ops = { .read = catch_read, .write = catch_write, .endianness = DEVICE_LITTLE_ENDIAN,
    .valid = { .min_access_size = 1, .max_access_size = 4 } };


/* ---- Bosch C_CAN (the "DevCAN0/1" blocks at 3E100000 / 3E110000; Bosch C_CAN User's Manual rev 1.2). The registers of the manual's 16-bit map lie
 * 4 bytes apart here (the firmware writes the bit timing at +0C, the second message interface at +80 = 2 * 0x40, the status registers of the objects
 * at +100, +120, +140, +160), found from the kernel's driver; 32 message objects are modelled. Frames: EMERALD_CAN=<prefix>: what the firmware
 * sends is appended to <prefix>.<n>.out ("<ms> <hex id> <hex data>"); lines appended to <prefix>.<n>.in ("<hex id> <hex data>") are received. ---- */
typedef struct CanObj { uint16_t msk1, msk2, arb1, arb2, mctr; uint8_t d[8]; } CanObj;
typedef struct Can {
    Emerald *s; int n; MemoryRegion mr; uint16_t ctrl, stat, btr, brpe, test, intr_dummy; uint16_t f[2][12];   /* interface registers by slot (0 request, 1 mask, 2 msk1, 3 msk2, 4 arb1, 5 arb2, 6 mctr, 7..10 data) */
    CanObj o[33]; int statint; qemu_irq irq; QEMUTimer *t; FILE *in, *out; long pos;
} Can;
static uint32_t can_bits(Can *c, int what)
{
    uint32_t r = 0;
    for (int n = 1; n <= 32; n++) {
        uint16_t m = c->o[n].mctr, b = what == 0 ? m & 0x100 : what == 1 ? m & 0x8000 : what == 2 ? m & 0x2000 : c->o[n].arb2 & 0x8000;
        if (b) { r |= 1u << (n - 1); }
    }
    return r;
}
static uint16_t can_intr(Can *c)
{
    if (c->statint) { return 0x8000; }
    for (int n = 1; n <= 32; n++) { if (c->o[n].mctr & 0x2000) { return n; } }
    return 0;
}
static void can_irq(Can *c) { if (c->irq) { qemu_set_irq(c->irq, (c->ctrl & 2) && can_intr(c) != 0); } }
static void can_command(Can *c, int i)
{
    uint16_t *f = c->f[i]; int n = f[0] & 0xFF; uint16_t cm = f[1];
    if (n < 1 || n > 32) { return; }
    CanObj *o = &c->o[n];
    if (cm & 0x80) {                                   /* interface -> message object */
        if (cm & 0x40) { o->msk1 = f[2]; o->msk2 = f[3]; }
        if (cm & 0x20) { o->arb1 = f[4]; o->arb2 = f[5]; }
        if (cm & 0x10) { o->mctr = f[6]; }
        if (cm & 2) { for (int k = 0; k < 4; k++) { o->d[k] = f[7 + k / 2] >> (8 * (k & 1)); } }
        if (cm & 1) { for (int k = 0; k < 4; k++) { o->d[4 + k] = f[9 + k / 2] >> (8 * (k & 1)); } }
        if (cm & 4) { o->mctr |= 0x100; }
    } else {                                           /* message object -> interface */
        if (cm & 0x40) { f[2] = o->msk1; f[3] = o->msk2; }
        if (cm & 0x20) { f[4] = o->arb1; f[5] = o->arb2; }
        if (cm & 0x10) { f[6] = o->mctr; }
        if (cm & 2) { for (int k = 0; k < 2; k++) { f[7 + k] = o->d[2 * k] | o->d[2 * k + 1] << 8; } }
        if (cm & 1) { for (int k = 0; k < 2; k++) { f[9 + k] = o->d[4 + 2 * k] | o->d[5 + 2 * k] << 8; } }
        if (cm & 8) { o->mctr &= ~0x2000; }
        if (cm & 4) { o->mctr &= ~0x8000; }
    }
    f[0] = n; can_irq(c);
}
static void can_status(Can *c, uint16_t bits) { c->stat = (c->stat & ~7) | bits; if (c->ctrl & 4) { c->statint = 1; } }
static void can_send(Can *c)
{
    if (c->ctrl & 1) { return; }
    for (int n = 1; n <= 32; n++) {
        CanObj *o = &c->o[n];
        if ((o->mctr & 0x100) && (o->arb2 & 0x8000) && (o->arb2 & 0x2000)) {
            uint32_t id = o->arb2 & 0x4000 ? ((o->arb2 & 0x1FFF) << 16 | o->arb1) : (o->arb2 >> 2 & 0x7FF); int dlc = MIN(o->mctr & 15, 8);
            if (c->out) {
                fprintf(c->out, "%" PRId64 " %x ", qemu_clock_get_ms(QEMU_CLOCK_VIRTUAL), id);
                for (int k = 0; k < dlc; k++) { fprintf(c->out, "%02x", o->d[k]); }
                fprintf(c->out, "\n"); fflush(c->out);
            }
            o->mctr &= ~0x8100; if (o->mctr & 0x800) { o->mctr |= 0x2000; }
            can_status(c, 8);
        }
    }
    can_irq(c);
}
static void can_receive(Can *c, uint32_t id, const uint8_t *d, int len)
{
    int ext = id > 0x7FF;
    if (c->ctrl & 1) { return; }
    can_status(c, 0x10);
    for (int n = 1; n <= 32; n++) {
        CanObj *o = &c->o[n]; uint16_t a2 = o->arb2, mc = o->mctr; uint32_t oid, mask;
        if (!(a2 & 0x8000) || (a2 & 0x2000) || !!(a2 & 0x4000) != ext) { continue; }
        oid = ext ? ((a2 & 0x1FFF) << 16 | o->arb1) : (a2 >> 2 & 0x7FF);
        mask = !(mc & 0x1000) ? 0x1FFFFFFF : ext ? ((o->msk2 & 0x1FFF) << 16 | o->msk1) : (o->msk2 >> 2 & 0x7FF);
        if ((oid ^ id) & mask) { continue; }
        if ((mc & 0x8000) && !(mc & 0x80)) { continue; }
        memset(o->d, 0, 8); memcpy(o->d, d, len);
        if (ext) { o->arb1 = id; o->arb2 = (a2 & 0xE000) | (id >> 16 & 0x1FFF); } else { o->arb2 = (a2 & 0xE003) | id << 2; }
        o->mctr = (mc & ~0x10F) | len | 0x8000 | (mc & 0x8000 ? 0x4000 : 0) | (mc & 0x400 ? 0x2000 : 0);
        can_irq(c); return;
    }
    can_irq(c);
}
static void can_poll(void *opaque)
{
    Can *c = opaque; char line[128]; int got = 0;
    if (c->in) {
        clearerr(c->in); fseek(c->in, c->pos, SEEK_SET);
        while (fgets(line, sizeof line, c->in)) {
            unsigned id; char hx[64] = ""; uint8_t d[8]; int n = 0;
            if (!strchr(line, '\n')) { break; }
            c->pos = ftell(c->in);
            if (sscanf(line, "%x %63s", &id, hx) < 1) { continue; }
            for (; n < 8 && hx[2 * n] && hx[2 * n + 1]; n++) { unsigned b; sscanf(hx + 2 * n, "%2x", &b); d[n] = b; }
            can_receive(c, id, d, n); got = 1; break;
        }
    }
    can_send(c);
    timer_mod(c->t, qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL) + (got ? 250000 : 1000000));
}
static uint64_t can_mm_read(void *opaque, hwaddr a, unsigned sz)
{
    Can *c = opaque; uint32_t x = 0;
    if (a == 0) { x = c->ctrl; } else if (a == 4) { x = c->stat; c->statint = 0; can_irq(c); } else if (a == 0xC) { x = c->btr; }
    else if (a == 0x10) { x = can_intr(c); } else if (a == 0x14) { x = c->test; } else if (a == 0x18) { x = c->brpe; }
    else if (a >= 0x20 && a < 0x20 + 12 * 4) { x = c->f[0][(a - 0x20) / 4]; }
    else if (a >= 0x80 && a < 0x80 + 12 * 4) { x = c->f[1][(a - 0x80) / 4]; }
    else if (a >= 0x100 && a < 0x180 && !(a & 3)) {
        uint32_t w = can_bits(c, (a - 0x100) >> 5), hi = (a >> 2) & 1; x = (w >> (hi ? 16 : 0)) & 0xFFFF;
    }
    return x;
}
static void can_mm_write(void *opaque, hwaddr a, uint64_t v, unsigned sz)
{
    Can *c = opaque;
    if (a == 0) { c->ctrl = v; can_irq(c); } else if (a == 4) { c->stat = (c->stat & ~0x1F) | (v & 0x1F); } else if (a == 0xC) { c->btr = v; }
    else if (a == 0x14) { c->test = v; } else if (a == 0x18) { c->brpe = v; }
    else if (a >= 0x20 && a < 0x20 + 12 * 4) { int k = (a - 0x20) / 4; c->f[0][k] = v; if (k == 0) { can_command(c, 0); } }
    else if (a >= 0x80 && a < 0x80 + 12 * 4) { int k = (a - 0x80) / 4; c->f[1][k] = v; if (k == 0) { can_command(c, 1); } }
}
static const MemoryRegionOps can_ops = { .read = can_mm_read, .write = can_mm_write, .endianness = DEVICE_LITTLE_ENDIAN,
    .valid = { .min_access_size = 1, .max_access_size = 4 }, .impl = { .min_access_size = 4, .max_access_size = 4 } };

/* ---- the "Arges" graphics core's command port (D1000000): words arrive from the sequencers' 14 / 0A packets; logged with EMERALD_ARGESLOG=1 ---- */
static void arges_word(Emerald *s, uint32_t w)
{
    if (getenv("EMERALD_ARGESLOG")) { qemu_log("emerald: arges %08x\n", w); }
}

/* ---- the two command sequencers ("CmdSeq", 38E00000 and 38F00000; kernel GDC driver 0x800E8528): a write port at +0 that takes a stream of 32-bit
 * words, a status word at +0x100 whose low byte is the number of free entries (the driver waits for at least 2). Words, as the driver uses them
 * (meaning taken from the driver's code; no manual): 00000000 no operation; 14xxxxxx n = low 16 bits: the next word is an address, n words to
 * write there follow (memory, or the graphics core's registers at D1000000 - e.g. the fence counter the driver polls); 0Cxxxxxx: the next word is
 * the address of a command list in memory, executed with the same rules up to 10000000 (end of list); 20000000 takes two more words (not
 * understood yet). Unknown words are counted and logged (EMERALD_CSLOG=1 logs every word). When a sequencer has taken its words it raises its
 * "FIFO empty" interrupt (ids 73, 249). ---- */
typedef struct CmdSeq { int n, state, cnt, skip; uint32_t addr, op, src; uint64_t words, unknown; } CmdSeq;
static CmdSeq cseq[2]; static GHashTable *cs_unknown;
static void arges_word(Emerald *s, uint32_t w);
/* 08 n src dst: copy n words from memory to memory; 0A n src port: n words from memory into one register (the "Arges" command port D1000000) */
static void cs_copy(Emerald *s, CmdSeq *c, uint32_t src, uint32_t dst, int n, int inc, int depth)
{
    for (int i = 0; i < n; i++) {
        uint32_t w; address_space_read(&address_space_memory, src + 4 * i, MEMTXATTRS_UNSPECIFIED, &w, 4);
        if (inc) { address_space_write(&address_space_memory, dst + 4 * i, MEMTXATTRS_UNSPECIFIED, &w, 4); continue; }
        w = le32_to_cpu(w);
        if (dst == 0xD1000000) { arges_word(s, w); } else { uint32_t x = cpu_to_le32(w); address_space_write(&address_space_memory, dst, MEMTXATTRS_UNSPECIFIED, &x, 4); }
    }
}
static void cs_word(Emerald *s, CmdSeq *c, uint32_t w, int depth);
static void cs_list(Emerald *s, CmdSeq *c, uint32_t a, int depth)
{
    CmdSeq sub = { .n = c->n };
    if (depth > 4) { return; }
    for (int i = 0; i < 0x100000; i++) {
        uint32_t w; address_space_read(&address_space_memory, a + 4 * i, MEMTXATTRS_UNSPECIFIED, &w, 4); w = le32_to_cpu(w);
        if (sub.state == 0 && w == 0x10000000u) { break; }
        cs_word(s, &sub, w, depth + 1);
    }
    c->words += sub.words; c->unknown += sub.unknown;
}
static void cs_word(Emerald *s, CmdSeq *c, uint32_t w, int depth)
{
    c->words++;
    if (getenv("EMERALD_CSLOG") && (w || c->state)) { qemu_log("emerald: cmdseq%d%s %08x\n", c->n, depth ? " list" : "", w); }
    switch (c->state) {
    case 1: c->addr = w; c->state = c->cnt ? 2 : 0; return;                     /* 14: address */
    case 2: if (c->addr == 0xD1000000) { arges_word(s, w); if (--c->cnt == 0) { c->state = 0; } return; }   /* the command port: no increment */
            { uint32_t x = cpu_to_le32(w); address_space_write(&address_space_memory, c->addr, MEMTXATTRS_UNSPECIFIED, &x, 4); c->addr += 4; if (--c->cnt == 0) { c->state = 0; } return; }
    case 3: c->state = 0; cs_list(s, c, w, depth); return;                      /* 0C: list address */
    case 4: if (--c->skip == 0) { c->state = 0; } return;
    case 5: c->src = w; c->state = 6; return;                                   /* 08 / 0A: source address */
    case 6: c->state = 0; cs_copy(s, c, c->src, w, c->cnt, c->op == 0x08, depth); return;
    }
    switch (w >> 24) {
    case 0x00: return;
    case 0x14: case 0x16: c->cnt = w & 0xFFFF; c->state = 1; return;           /* 16: the same as 14 (the HMI's lists use it for words in memory) */
    case 0x08: case 0x0A: c->cnt = w & 0xFFFF; c->op = w >> 24; c->state = 5; return;
    case 0x0C: c->state = 3; return;
    case 0x20: c->skip = 2; c->state = 4; return;
    default:
        c->unknown++;
        if (!cs_unknown) { cs_unknown = g_hash_table_new(NULL, NULL); }
        if (!g_hash_table_contains(cs_unknown, GUINT_TO_POINTER(w >> 24))) { g_hash_table_add(cs_unknown, GUINT_TO_POINTER(w >> 24)); qemu_log("emerald: cmdseq%d: unknown word %08x\n", c->n, w); }
    }
}
static QEMUTimer *cs_t[2]; static Emerald *cs_s;
static int cs_up[2];
static void cs_irq_end(void *o)
{
    int n = (intptr_t)o;
    if (cs_up[n] == 1) { cs_up[n] = 2; qemu_set_irq(qdev_get_gpio_in(DEVICE(&cs_s->mpcore), (n ? 249 : 73) - 32), 1); timer_mod(cs_t[n], qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL) + 20000); return; }
    cs_up[n] = 0; qemu_set_irq(qdev_get_gpio_in(DEVICE(&cs_s->mpcore), (n ? 249 : 73) - 32), 0);
}
static uint64_t cs_read(void *opaque, hwaddr a, unsigned sz) { return (a & 0xFFF) == 0x100 ? 0xFF : 0; }
static void cs_write(void *opaque, hwaddr a, uint64_t v, unsigned sz)
{
    Emerald *s = opaque; int n = (a >> 20) & 1;
    if ((a & 0xFFF) != 0) { if (s->log) { qemu_log("emerald: cmdseq%d +%03x = %08x\n", n, (unsigned)(a & 0xFFF), (unsigned)v); } return; }
    cs_word(s, &cseq[n], v, 0);
    /* taken: the FIFO is empty again. The kernel configures ids 73 / 249 edge-triggered and its callback writes a no-operation word to get the next
     * "empty" event while it waits for a list to finish, often within the previous pulse: every write makes a fresh edge (low now, high after
     * EMERALD_CSDELAY us, default 200 - an immediate edge made that wait a busy loop of interrupts that starved the other threads, the link's among them) */
    if (cs_up[n] != 1) {
        static int64_t delay = -1; if (delay < 0) { delay = getenv("EMERALD_CSDELAY") ? atoi(getenv("EMERALD_CSDELAY")) : 200; }
        qemu_set_irq(qdev_get_gpio_in(DEVICE(&s->mpcore), (n ? 249 : 73) - 32), 0);
        cs_up[n] = 1; timer_mod(cs_t[n], qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL) + delay * 1000);
    }
}
static const MemoryRegionOps cs_ops = { .read = cs_read, .write = cs_write, .endianness = DEVICE_LITTLE_ENDIAN, .valid = { .min_access_size = 4, .max_access_size = 4 } };

/* ---- frame sync: the kernel's display driver installs handlers for "Display0/1/2 FSYNC" (interrupt ids 33, 37, 41) and "Capture0..3 VSYNC"
 * (44..47); the display controllers' registers are not modelled yet, so the interrupts are pulsed at 60 Hz (1 ms long) ---- */
static const int vsync_ids[] = { 33, 37, 41, 44, 45, 46, 47 };
/* developer option EMERALD_PPM=<prefix>: every 60 frames the visible layer of display 0 / 1 is written to <prefix>.<n>.ppm. Layer record as far as
 * the HMI and the kernel's frame-sync handler use it: header word "a0 SSS LLL" (stride in 64-byte units, lines - 1) at +0x158 (display 0) /
 * +0x48 (display 1), the buffer address 0x38 bytes after it (the kernel writes the new buffer there at frame sync); 32 bits per pixel, read as
 * B, G, R, A bytes (not verified). Picture size = the display's active area (+0x1C: lines - 1 << 16 | pixels - 1) */
static void scan_out(int d)
{
    static const uint32_t hdr_off[2] = { 0x158, 0x48 };
    const char *pfx = getenv("EMERALD_PPM"); uint8_t *g = gdc_mem + d * 0x10000;
    uint32_t hdr = ldl_le_p(g + hdr_off[d]), base = ldl_le_p(g + hdr_off[d] + 0x38), act = ldl_le_p(g + 0x1C);
    int w = (act & 0xFFF) + 1, h = ((act >> 16) & 0xFFF) + 1, stride = ((hdr >> 16) & 0xFFF) * 64;
    if (!pfx || base < 0x80000000u || base >= 0x90000000u || stride < w * 4) { return; }
    char fn[512]; snprintf(fn, sizeof fn, "%s.%d.ppm", pfx, d);
    FILE *f = fopen(fn, "wb"); if (!f) { return; }
    fprintf(f, "P6\n%d %d\n255\n", w, h);
    uint8_t *line = g_malloc(stride), *rgb = g_malloc(w * 3);
    for (int y = 0; y < h; y++) {
        address_space_read(&address_space_memory, base + (hwaddr)y * stride, MEMTXATTRS_UNSPECIFIED, line, stride);
        for (int x = 0; x < w; x++) { rgb[3 * x] = line[4 * x + 2]; rgb[3 * x + 1] = line[4 * x + 1]; rgb[3 * x + 2] = line[4 * x]; }
        fwrite(rgb, 1, w * 3, f);
    }
    g_free(line); g_free(rgb); fclose(f);
}
static void vsync_tick(void *opaque)
{
    static int frames;
    if (++frames % 60 == 0 && getenv("EMERALD_PPM")) { scan_out(0); scan_out(1); }
    Emerald *s = opaque; static int up;
    if (!getenv("EMERALD_VSYNCALL")) {         /* display 0's frame sync as a status flag (D080000C bit 0, cleared by the handler's write of 1), held until
                                                * cleared; the other ids are left alone (their pulses made the kernel's interrupt loop spin while the line was up) */
        /* every frame a fresh edge (the kernel configures the ids edge-triggered; with the line left high by a status nobody cleared, the frame
         * syncs stopped and so did the kernel's frame counter, sync 0, that the HMI's later frames wait for) */
        /* display 0 and display 1 (head-up display) take turns, half a frame apart: the kernel's frame-sync handlers share one event that holds
         * one interrupt id, so two syncs at the same instant were one (display 1's frames were never counted and its flips never done) */
        static int half; int d = half; half = !half;
        stl_le_p(gdc_mem + 0x10000 * d + 0xC, ldl_le_p(gdc_mem + 0x10000 * d + 0xC) | 1);
        qemu_set_irq(qdev_get_gpio_in(DEVICE(&s->mpcore), (d ? 37 : 33) - 32), 0); qemu_set_irq(qdev_get_gpio_in(DEVICE(&s->mpcore), (d ? 37 : 33) - 32), 1);
        if (d == 0) { frames--; }                /* count frames once per pair */
        timer_mod(s->vsync, qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL) + 8333333); return;
    }
    up = !up;
    for (int i = 0; i < ARRAY_SIZE(vsync_ids); i++) { qemu_set_irq(qdev_get_gpio_in(DEVICE(&s->mpcore), vsync_ids[i] - 32), up); }
    timer_mod(s->vsync, qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL) + (up ? 1000000 : 15666667));
}

/* ---- GPIO block at 3B300000: 8-bit registers, one per 32-bit slot (the kernel's driver: index = register number; 0..7 input banks (pin p = bank p / 8,
 * bit p % 8), 0x10.. output banks (the application's pin writes land in 0x10 + p / 8), others configuration). Values written are kept. The graphics
 * unit's request line to the function processor is pin 33 = bit 1 of the output register at +0x50 (found from the transport code at 0x4220C8 of
 * the application, which uses pin 33, SPI-USART channel 0 and the pin-interrupt device 0x15). EMERALD_PULSE=<id>[,<id>...]: interrupt ids pulsed
 * 100 us after every change of that pin (developer switch to find the pin interrupt). ---- */
static FILE *lk_out; static void link_pin_changed(Emerald *s, int level);
static uint32_t gpio_r[0x40]; static int pulse_ids[8], npulse;
static void gpio_pulse_end(void *opaque) { Emerald *s = opaque; for (int i = 0; i < npulse; i++) { qemu_set_irq(qdev_get_gpio_in(DEVICE(&s->mpcore), pulse_ids[i] - 32), 0); } }
static void gpio_pulse(Emerald *s)
{
    if (!npulse) { return; }
    for (int i = 0; i < npulse; i++) { qemu_set_irq(qdev_get_gpio_in(DEVICE(&s->mpcore), pulse_ids[i] - 32), 1); }
    timer_mod(s->pulse_t, qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL) + 1000000);
}
static uint64_t gpio_read(void *opaque, hwaddr a, unsigned sz)
{
    Emerald *s = opaque; if (s->log && getenv("EMERALD_GPIOLOG")) { qemu_log("emerald: gpio read %02x = %02x pc=%08x\n", (unsigned)(a >> 2), (a >> 2) < 0x40 ? gpio_r[a >> 2] : 0, (unsigned)s->cpu.env.regs[15]); }
    return (a >> 2) < 8 ? 0 : (a >> 2) < 0x40 ? gpio_r[a >> 2] : 0;   /* input banks read as the pin levels (all low), the rest as written */
}
static void gpio_write(void *opaque, hwaddr a, uint64_t v, unsigned sz)
{
    Emerald *s = opaque; uint32_t i = a >> 2;
    if (i >= 0x40) { return; }
    if (i == 0x14 && ((gpio_r[i] ^ v) & 2) && s->pulse_t) { timer_mod(s->pulse_t, qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL) + 100000); s->pulse_state = 1; }
    if (i == 4 && ((gpio_r[i] ^ v) & 2)) { link_pin_changed(s, (v >> 1) & 1); }
    gpio_r[i] = v & 0xFF;
    if (s->log) { qemu_log("emerald: gpio reg %02x = %02x pc=%08x\n", i, (unsigned)v & 0xFF, (unsigned)s->cpu.env.regs[15]); }
}
static const MemoryRegionOps gpio_ops = { .read = gpio_read, .write = gpio_write, .endianness = DEVICE_LITTLE_ENDIAN,
    .valid = { .min_access_size = 1, .max_access_size = 4 } };
static void pulse_cb(void *opaque)
{
    Emerald *s = opaque;
    if (s->pulse_state == 1) { s->pulse_state = 2; gpio_pulse(s); } else if (s->pulse_state == 2) { s->pulse_state = 3; gpio_pulse_end(s); timer_mod(s->pulse_t, qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL) + 500000000); } else { s->pulse_state = 2; gpio_pulse(s); }
}

/* ---- SPI-USART channel 0 (3F000000, interrupt ids 144 = receive complete, 146 = error / reset) and the link to the function processor, from the kernel's driver
 * (code at 0x80049408 .. 0x80049C78): byte registers; +06 transmit FIFO, +08 receive FIFO, +20 (bits 4..0) receive FIFO count; starting a part: +1A = length | 0xC0,
 * +1B = C0, +13 = 40, then the bytes into +06; the receive-complete handler checks that the count equals the length and takes the bytes from +08.
 * The function processor is the SPI master: <prefix>.in lines "x <hex bytes>" (what it clocks in; 16 per part) complete a part: the bytes go to the receive FIFO,
 * interrupt 144, and the bytes the unit had armed go to <prefix>.out as "<ms> x <hex>"; "g <0|1>" = level of the function processor's request line (a
 * pulse of interrupt id 194, the GPIO interrupt), "w <ms>" = wait. <prefix>.out also gets "<ms> p 1.0 <level>" for every change of the unit's own ready line
 * (GPIO pin 33). Same files as the MINI digital link (tools/cluster/minidig_link.py plays the other side). ---- */
typedef struct Spi { int started, ever; uint8_t r[0x40]; uint8_t tx[64]; int ntx; uint8_t rx[64]; int nrx, rpos; } Spi;
static Spi spi0; static FILE *lk_in; static long lk_pos; static QEMUTimer *lk_t, *irq_t, *irq2_t; 
static void irq_pulse_end(void *o) { }
/* ---- external interrupt channels at 3B400000 (channels 0..3, interrupt ids 0xC0..0xC3) and 3B410000 (channels 4..7, ids 0xC4..0xC7), from the
 * kernel's handler 0x8004BDA8: +0 enable bits, +4 request flags (the handler clears its bit by writing it 0), +8 mode. The function processor's
 * request line is channel 2 (id 194): every level change ("g" line of the link) sets its flag; the interrupt stays asserted until the kernel
 * clears the flag (a short pulse is lost when the kernel has interrupts masked, and the application, which counts edges, then has the line
 * the wrong way round). ---- */
static uint32_t eint_r[2][4];
static void eint_update(Emerald *s) { for (int b = 0; b < 2; b++) { for (int n = 0; n < 4; n++) { qemu_set_irq(qdev_get_gpio_in(DEVICE(&s->mpcore), 0xC0 + 4 * b + n - 32), (eint_r[b][1] >> n) & 1); } } }
static uint64_t eint_read(void *opaque, hwaddr a, unsigned sz) { int b = a >= 0x10000; a &= 0xF; return a < 16 ? eint_r[b][a >> 2] : 0; }
static void eint_write(void *opaque, hwaddr a, uint64_t v, unsigned sz)
{
    int b = a >= 0x10000; a &= 0xFFFF;
    if (a < 16) { eint_r[b][a >> 2] = v; eint_update(opaque); }
    if (((Emerald *)opaque)->log) { qemu_log("emerald: eint %d +%02x = %08x\n", b, (unsigned)a, (unsigned)v); }
}
static const MemoryRegionOps eint_ops = { .read = eint_read, .write = eint_write, .endianness = DEVICE_LITTLE_ENDIAN, .valid = { .min_access_size = 4, .max_access_size = 4 } };
static void irq2_end(void *o) { Emerald *s = o; qemu_set_irq(qdev_get_gpio_in(DEVICE(&s->mpcore), 144 - 32), 0); }
static void spi_irq(Emerald *s, int on) { qemu_set_irq(qdev_get_gpio_in(DEVICE(&s->mpcore), 144 - 32), on); }
static uint64_t spi_read(void *opaque, hwaddr a, unsigned sz)
{
    Emerald *s = opaque; uint32_t v = 0;
    if (a >= 0x40) { return 0; }
    if (a == 0x08) { v = spi0.rpos < spi0.nrx ? spi0.rx[spi0.rpos++] : 0; if (spi0.rpos >= spi0.nrx) { spi_irq(s, 0); } }
    else if (a == 0x20) { v = (spi0.nrx - spi0.rpos) & 0x1F; }
    else { v = spi0.r[a]; }
    if (s->log) { qemu_log("emerald: spi read %02x = %02x pc=%08x\n", (unsigned)a, v, (unsigned)s->cpu.env.regs[15]); }
    return v;
}
static void spi_write(void *opaque, hwaddr a, uint64_t v, unsigned sz)
{
    Emerald *s = opaque;
    if (a >= 0x40) { return; }
    if (s->log) { qemu_log("emerald: spi write %02x = %02x pc=%08x\n", (unsigned)a, (unsigned)v & 0xFF, (unsigned)s->cpu.env.regs[15]); }
    if (a == 0x06) { if (spi0.ntx < 64) { spi0.tx[spi0.ntx++] = v; } return; }
    if (a == 0x13 && (v & 0x40)) { spi0.ntx = 0; spi0.nrx = spi0.rpos = 0; spi0.started = spi0.ever = 1; }       /* a part is started: FIFOs empty */
    if (a == 0x05 || (a == 0x13 && !(v & 0x40))) { spi0.ntx = 0; spi0.nrx = spi0.rpos = 0; }
    spi0.r[a] = v;
}
static const MemoryRegionOps spi_ops = { .read = spi_read, .write = spi_write, .endianness = DEVICE_LITTLE_ENDIAN,
    .valid = { .min_access_size = 1, .max_access_size = 4 }, .impl = { .min_access_size = 1, .max_access_size = 1 } };
static void link_pin_changed(Emerald *s, int level)
{
    if (lk_out) { fprintf(lk_out, "%" PRId64 " p 1.0 %d\n", qemu_clock_get_ms(QEMU_CLOCK_VIRTUAL), level); fflush(lk_out); }
}
static void link_step(void *o)
{
    Emerald *s = o; char line[4200]; int64_t now = qemu_clock_get_ms(QEMU_CLOCK_VIRTUAL), next = now + 1;
    if (lk_in) {
        clearerr(lk_in); fseek(lk_in, lk_pos, SEEK_SET);
        static int64_t held_since = -1;
        while (fgets(line, sizeof line, lk_in)) {
            long before = lk_pos;
            if (!strchr(line, '\n')) { break; }
            lk_pos = ftell(lk_in);
            /* accommodation: a part clocked before the unit has armed its port is held back (up to 20 s) until it is armed - the emulated
             * graphics unit is often later than the real one, and a dropped part made the two ends lose step (the HMI coding message was lost
             * that way). EMERALD_LINKDROP=1: drop such parts at once, as before */
            if (line[0] == 'x' && !spi0.started && spi0.ever && !getenv("EMERALD_LINKDROP")) {   /* (only once the link runs: the first
                                                                       * part, before the unit has started its link, is lost as on the car) */
                if (held_since < 0) { held_since = now; }
                if (now - held_since < 20000) { lk_pos = before; next = now + 1; break; }
            }
            if (line[0] == 'x') { held_since = -1; }
            if (line[0] == 'g') {
                if (!(gpio_r[0x14] & 2) && !getenv("EMERALD_LINKDROP")) { lk_pos = before; next = now + 1; break; }   /* accommodation: a request edge is
                                                                       * held until the application's link task has set up its ready pin (pin 33 an output:
                                                                       * GPIO register 0x14 bit 1); an earlier edge is taken by the kernel and lost, and the
                                                                       * function processor, its packet time-out raised for the emulation, tries again only
                                                                       * seconds later */
                eint_r[0][1] |= 4; eint_update(s);
                next = now + 2; break;      /* one edge at a time: the application counts edges (it keeps no level), two pulses merged into one would invert its idea of the line */
            } else if (line[0] == 'w') { next = now + atoi(line + 1); break; }
            else if (line[0] == 'x') {
                int n = 0; unsigned b; const char *q = line + 1;
                spi0.nrx = spi0.rpos = 0;
                while (n < 64 && sscanf(q, " %2x", &b) == 1) { spi0.rx[n++] = b; q += strspn(q, " "); q += 2; }
                spi0.nrx = n;
                if (lk_out) {
                    fprintf(lk_out, "%" PRId64 " x", now);
                    for (int i = 0; i < ((n + 3) & ~3); i++) { fprintf(lk_out, " %02x", i < spi0.ntx ? spi0.tx[i] : 0xFF); }
                    fprintf(lk_out, "\n"); fflush(lk_out);
                }
                if (spi0.started && (spi0.r[0x1A] & 0x3F) && n != (spi0.r[0x1A] & 0x3F)) {   /* a part of another length than the one armed (the two ends out of
                                                                       * step): the unit's handler only takes exactly the armed count (else it declines and the
                                                                       * level interrupt never ends), so it gets that many - the frame's check then fails */
                    int len = spi0.r[0x1A] & 0x3F;
                    if (s->log) { qemu_log("emerald: link part of %d bytes, %d armed\n", n, len); }
                    for (int i = n; i < len; i++) { spi0.rx[i] = 0xFF; }
                    spi0.nrx = len;
                }
                if (spi0.started) { spi_irq(s, 1); spi0.started = 0; }   /* the receive interrupt stays until the handler has taken the bytes (a timed pulse got lost while the kernel had interrupts masked) */
                else { spi0.nrx = 0; if (s->log) { qemu_log("emerald: link part clocked while the port is not armed (%d bytes)\n", n); } }   /* receiver off: nothing taken */
                break;
            }
        }
    }
    timer_mod(lk_t, qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL) + 50000 + (next - now - 1) * 1000000);
}

static void emerald_reset(void *opaque)
{
    Emerald *s = opaque;
    cpu_reset(CPU(&s->cpu));
    cpu_set_pc(CPU(&s->cpu), entry_pc);
}

static void emerald_init(MachineState *machine)
{
    Emerald *s = EMERALD(machine); MemoryRegion *sys = get_system_memory();
    const char *e = NULL; hwaddr cbar = 0xFFFFA000;

    setenv("EMERALD_LOADCLR", "1", 0);
    setenv("EMERALD_PPIEDGE", "1", 0);   /* interrupt 29 edge-triggered as on the chip (build.sh patch of QEMU's GIC) */   /* patched A9 private timer (build.sh): the load register write clears the event; the kernel never clears it otherwise */
    s->log = getenv("EMERALD_LOG") != NULL;
    if ((e = getenv("EMERALD_LOGALL"))) { sscanf(e, "%" SCNx64 ":%" SCNx64, &logall_lo, &logall_hi); } s->seen = g_hash_table_new(NULL, NULL);
    if ((e = getenv("EMERALD_ENTRY"))) { entry_pc = strtoul(e, NULL, 16); }
    if ((e = getenv("EMERALD_CBAR"))) { cbar = strtoul(e, NULL, 16); } emerald_cbar = cbar;

    memory_region_init_io(&s->catchall, OBJECT(machine), &catch_ops, s, "emerald.unmodelled", 0x100000000ull);
    memory_region_add_subregion_overlap(sys, 0, &s->catchall, -10);

    memory_region_add_subregion(sys, 0x80000000, machine->ram);
    /* the same RAM a second time at A0000000: the kernel's page tables give the HMI process its video memory (VRAM_Memory 85A00000..8FFFFFFF) at
       physical A5A00000.., and the graphics driver converts between the two windows by +/- 0x20000000 (the sequencers get the 8xxxxxxx form) */
    static MemoryRegion ram_alias;
    memory_region_init_alias(&ram_alias, OBJECT(machine), "emerald.ram-a", machine->ram, 0, memory_region_size(machine->ram));
    memory_region_add_subregion(sys, 0xA0000000, &ram_alias);

    /* NOR flash: one CFI chip, 128 MB, physical E0000000 (the kernel maps it at 20000000 virtual, where its region table has the chip). The
       chip type is not known: the ids are those of the Spansion S29GL01-class chip the G30 High's driver accepts (AMD command set, 16 bits
       wide). Contents: -device loader,file=<flash image>,addr=0xE0000000 (the image is the units laid out at their addresses) */
    pflash_cfi02_register(0xE0000000, "emerald.cfi", 0x08000000, NULL, 0x20000, 1, 2, 0x0001, 0x227E, 0x2228, 0x2201, 0x555, 0x2AA, 0);

    object_initialize_child(OBJECT(machine), "cpu", &s->cpu, ARM_CPU_TYPE_NAME("cortex-a9"));
    object_property_set_int(OBJECT(&s->cpu), "reset-cbar", cbar, &error_abort);
    qdev_realize(DEVICE(&s->cpu), NULL, &error_fatal);

    object_initialize_child(OBJECT(machine), "a9mpcore", &s->mpcore, TYPE_A9MPCORE_PRIV);
    object_property_set_int(OBJECT(&s->mpcore), "num-cpu", 1, &error_abort);
    object_property_set_int(OBJECT(&s->mpcore), "num-irq", 256, &error_abort);
    sysbus_realize(SYS_BUS_DEVICE(&s->mpcore), &error_fatal);
    sysbus_mmio_map(SYS_BUS_DEVICE(&s->mpcore), 0, cbar);
    sysbus_connect_irq(SYS_BUS_DEVICE(&s->mpcore), 0, qdev_get_gpio_in(DEVICE(&s->cpu), ARM_CPU_IRQ));
    sysbus_connect_irq(SYS_BUS_DEVICE(&s->mpcore), 1, qdev_get_gpio_in(DEVICE(&s->cpu), ARM_CPU_FIQ));

    serial_mm_init(sys, 0x3E020000, 2, NULL, 115200, serial_hd(0), DEVICE_LITTLE_ENDIAN);   /* 16550-compatible, registers 4 bytes apart (by the firmware's accesses) */
    {   /* ARM SP804 dual timer (ARM DDI 0271); the kernel's clock is timer 2 at 3B000020 (load FFFFFFFF, control 82: enabled, 32 bit, free running, no divider) */
        DeviceState *t = qdev_new("sp804");
        qdev_prop_set_uint32(t, "freq0", 100000000); qdev_prop_set_uint32(t, "freq1", 100000000);
        sysbus_realize_and_unref(SYS_BUS_DEVICE(t), &error_fatal); sysbus_mmio_map(SYS_BUS_DEVICE(t), 0, 0x3B000000);
    }
    {   /* the two CAN controllers (interrupt ids 84 and 85) */
        const char *pre = getenv("EMERALD_CAN");
        for (int i = 0; i < 2; i++) {
            Can *c = g_new0(Can, 1); c->s = s; c->n = i; s->can[i] = (struct Can *)c;
            c->irq = qdev_get_gpio_in(DEVICE(&s->mpcore), 84 + i - 32);
            memory_region_init_io(&c->mr, NULL, &can_ops, c, i ? "emerald.can1" : "emerald.can0", 0x200);
            memory_region_add_subregion(sys, 0x3E100000 + i * 0x10000, &c->mr);
            c->ctrl = 1; c->stat = 0;
            if (pre) {
                g_autofree char *fi = g_strdup_printf("%s.%d.in", pre, i), *fo = g_strdup_printf("%s.%d.out", pre, i);
                c->in = fopen(fi, "r"); if (!c->in) { fclose(fopen(fi, "w")); c->in = fopen(fi, "r"); }
                c->out = fopen(fo, "w");
            }
            c->t = timer_new_ns(QEMU_CLOCK_VIRTUAL, can_poll, c); timer_mod(c->t, 1000000);
        }
    }
    if (!getenv("EMERALD_NOVSYNC")) { s->vsync = timer_new_ns(QEMU_CLOCK_VIRTUAL, vsync_tick, s); timer_mod(s->vsync, 100000000); }
    memory_region_init_io(&s->cs, NULL, &cs_ops, s, "emerald.cmdseq", 0x200000);   /* 38E00000 and 38F00000 */
    memory_region_add_subregion(sys, 0x38E00000, &s->cs);
    cs_s = s; cseq[1].n = 1;
    for (int i = 0; i < 2; i++) { cs_t[i] = timer_new_ns(QEMU_CLOCK_VIRTUAL, cs_irq_end, (void *)(intptr_t)i); }
    memory_region_init_io(&s->eint, NULL, &eint_ops, s, "emerald.eint", 0x20000);
    memory_region_add_subregion(sys, 0x3B400000, &s->eint);
    memory_region_init_io(&s->gpio, NULL, &gpio_ops, s, "emerald.gpio", 0x100);
    memory_region_add_subregion(sys, 0x3B300000, &s->gpio);
    if ((e = getenv("EMERALD_PULSE"))) {
        char *c = g_strdup(e), *t = c, *q; for (q = strtok(t, ","); q && npulse < 8; q = strtok(NULL, ",")) { pulse_ids[npulse++] = atoi(q); }
        g_free(c); s->pulse_t = timer_new_ns(QEMU_CLOCK_VIRTUAL, pulse_cb, s); s->pulse_state = 1; timer_mod(s->pulse_t, 3000000000ll);   /* from 3 s on, every 500 ms */
    }
    memory_region_init_io(&s->spi, NULL, &spi_ops, s, "emerald.spi0", 0x10000);
    memory_region_add_subregion(sys, 0x3F000000, &s->spi);
    if ((e = getenv("EMERALD_LINK"))) {
        g_autofree char *fi = g_strdup_printf("%s.in", e), *fo = g_strdup_printf("%s.out", e);
        lk_in = fopen(fi, "r"); if (!lk_in) { fclose(fopen(fi, "w")); lk_in = fopen(fi, "r"); }
        lk_out = fopen(fo, "w");
        if (!lk_in || !lk_out) { error_report("cannot open %s / %s", fi, fo); exit(1); }
        lk_t = timer_new_ns(QEMU_CLOCK_VIRTUAL, link_step, s); irq_t = timer_new_ns(QEMU_CLOCK_VIRTUAL, irq_pulse_end, s); irq2_t = timer_new_ns(QEMU_CLOCK_VIRTUAL, irq2_end, s);
        timer_mod(lk_t, 1000000);
    }
    qemu_register_reset(emerald_reset, s);
}

static void emerald_class_init(ObjectClass *oc, const void *data)
{
    MachineClass *mc = MACHINE_CLASS(oc);
    mc->desc = "Fujitsu Emerald graphics SoC (MB86R11/R12, Cortex-A9) of BMW clusters with an INTEGRITY graphics unit";
    mc->init = emerald_init; mc->max_cpus = 1; mc->ignore_memory_transaction_failures = true;
    mc->default_ram_id = "emerald.ram"; mc->default_ram_size = 0x10000000;
}

static const TypeInfo emerald_typeinfo = { .name = TYPE_EMERALD, .parent = TYPE_MACHINE, .class_init = emerald_class_init,
    .instance_size = sizeof(Emerald), .interfaces = arm_machine_interfaces };
static void emerald_register(void) { type_register_static(&emerald_typeinfo); }
type_init(emerald_register)
