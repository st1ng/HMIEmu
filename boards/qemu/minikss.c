/*
 * SPDX-License-Identifier: GPL-2.0-or-later
 * "minikss": the function processor (KSS) of the BMW / MINI clusters with an i.MX6 graphics unit: a Traveo-class Cortex-R5
 * microcontroller (G30 "IC MID Evo" unit 3317 at 01080000, MINI digital cluster unit 668E at 01A48000).
 *
 * Memory: flash 01000000..01FFFFFF (the units are put there with -device loader), RAM at 00000000 (512 KB), 02000000 (8 MB),
 * 0E800000 (1 MB) and, MINIKSS_RAM=<hex base>:<hex size>, one more (G30 Mid: 1A00000:200000, which lies inside the flash range).
 * The chip's boot ROM keeps the exception vectors at FFFF0000 and sends each exception through a table in RAM at FFFEFF80 that
 * the firmware fills: the ROM here does exactly that.
 *
 * Registers (B0000000..B0FFFFFF and the page FFFEF000): kept as written. What is known is modelled below; for the rest:
 *   MINIKSS_HOLD="<hex address>=<hex value>/<hex mask> ..."   bits that always read as given
 *   a register read MINIKSS_POLL (default 3000) times in a row with nothing else touched is logged ("polls"); with
 *   MINIKSS_INVERT=1 its value is inverted from then on, so that an unknown status wait passes
 *   MINIKSS_LOG=1 logs every register access with the program counter, 2 only the first access to each register
 */
#include "qemu/osdep.h"
#include <zlib.h>
#include "qapi/error.h"
#include "hw/arm/boot.h"
#include "hw/arm/machines-qom.h"
#include "hw/core/boards.h"
#include "hw/core/qdev-properties.h"
#include "qemu/error-report.h"
#include "qemu/log.h"
#include "system/address-spaces.h"
#include "system/system.h"
#include "qemu/timer.h"
#include "qemu/main-loop.h"
#include "system/reset.h"
#include "hw/core/irq.h"
#include "target/arm/cpu.h"
#include "target/arm/cpregs.h"

#define IO_BASE 0xB0000000u
#define IO_SIZE 0x01000000u
#define NHOLD 64

typedef struct MiniKss {
    MachineState parent;
    ARMCPU *cpu;
    MemoryRegion flash, ram0, ram2, rame, ramx, rom, io, hi;
    uint8_t *reg, *seen, hireg[0x1000], *inv;
    struct { uint32_t a, v, m; } hold[NHOLD]; int nhold;
    int log, poll; uint32_t last, count;
    struct Spi { uint32_t rx[64]; int nrx, ntx, on, n, cmd, left, len0, rxnew, stepping, u; uint32_t addr, stat, stata, tx[16]; int64_t rdy; QEMUTimer *t, *xt; struct MiniKss *s; } spi[3];
    uint8_t pend[256], held[256]; int ilm, ilm_on; qemu_irq cpuirq; MemoryRegion vec; QEMUTimer *tick, *adct; uint64_t nirq[256];
    struct { uint32_t r[1024][2], addr, val; int count, n, open; uint8_t cmd; } gdc;
    struct { FILE *in, *out; char *fin; long pos; QEMUTimer *t; int wait, n, nk, k[16], req, reqport, reqbit, rdy, rdylv; int64_t wait0; uint8_t tx[64]; } link;
    struct { uint32_t r[2048][2], ev[64][2]; int count, nev, busy; QEMUTimer *t; char *evs; int64_t evt; uint8_t *mem, *mem2; uint32_t membase, memsize, mem2base, mem2size, next[16]; int dma, burst, bw[16]; } arh;
    struct Can { struct { uint16_t msk1, msk2, arb1, arb2, mctr; uint8_t d[8]; } o[129]; uint16_t stat; int statint, woke; FILE *in, *out; long pos; QEMUTimer *t; uint64_t ntx, nrx; } can;
    uint8_t *eep; uint32_t eepsize; int eepab, wel, eepu; FILE *eepf;
    struct { uint8_t *m; uint32_t size, sect; int st; FILE *f; } wf;   /* MINIKSS_WFLASH: the work flash */
} MiniKss;

#define TYPE_MINIKSS MACHINE_TYPE_NAME("minikss")
OBJECT_DECLARE_SIMPLE_TYPE(MiniKss, MINIKSS)

static uint32_t kss_pc(MiniKss *s) { return s->cpu->env.regs[15]; }

static uint32_t reg32(MiniKss *s, uint32_t a) { return ldl_le_p(s->reg + (a - IO_BASE)); }
/* ---- interrupt controller at B0400000 as the firmware uses it: handler addresses at +090 + 4 n (n = 0..255), level bytes at
 * +8B0 + n (0 = most urgent), +C98 bit 0 = interrupts on, +C48 = "hold clear": the handler writes its interrupt's number there
 * when done. The processor takes the handler address from the controller (here: the boot ROM's interrupt vector loads it
 * from FFFF0100); from then on the interrupt is held and only more urgent ones get through. ---- */
static int irc_best(MiniKss *s)
{
    int best = -1, lim = 256;
    /* +C90 is the current level: a handler that writes it gives the levels below that value free again and its own hold with
     * them (the G30 High's firmware leaves its tick handler that way, into the scheduler, and never writes +C48 for it) */
    if (s->ilm_on) { lim = s->ilm; }
    for (int n = 0; n < 256; n++) { if (s->held[n]) { lim = MIN(lim, s->reg[0x4008B0 + n]); } }
    for (int n = 0; n < 256; n++) {
        if (s->pend[n] && !s->held[n] && s->reg[0x4008B0 + n] < lim && (best < 0 || s->reg[0x4008B0 + n] < s->reg[0x4008B0 + best])) { best = n; }
    }
    return best;
}
static void irc_update(MiniKss *s)
{
    int b = irc_best(s), lv = (reg32(s, 0xB0400C98u) & 1) && b >= 0; static int was = -1, wb = -2;
    if (getenv("MINIKSS_IRCLOG") && (lv != was || b != wb)) {
        int h = -1; for (int n = 0; n < 256; n++) { if (s->held[n]) { h = n; } }
        qemu_log("kss: irc line %d best %d held %d\n", lv, b, h); was = lv; wb = b;
    }
    qemu_set_irq(s->cpuirq, lv);
}
static void irc_set(MiniKss *s, int n, int level) { if (s->pend[n] != !!level) { s->pend[n] = !!level; irc_update(s); } }
extern uint32_t (*arm_vic_vector)(void);
static MiniKss *the_kss;
static uint64_t vec_read(void *o, hwaddr a, unsigned z)
{
    MiniKss *s = o; int n = irc_best(s);
    if (n < 0) { qemu_log("kss: interrupt taken with none waiting\n"); return reg32(s, 0xB0400090u); }
    s->held[n] = 1; s->nirq[n]++; irc_update(s);
    if (s->log == 3 || s->log == 1) { qemu_log("kss: interrupt %d\n", n); }
    return reg32(s, 0xB0400090u + 4 * n);
}
static uint32_t vic_vector(void) { return vec_read(the_kss, 0, 4); }
static void vec_write(void *o, hwaddr a, uint64_t v, unsigned z) { }
static const MemoryRegionOps vec_ops = { .read = vec_read, .write = vec_write, .endianness = DEVICE_LITTLE_ENDIAN,
    .valid = { .min_access_size = 4, .max_access_size = 4 } };
/* the operating system's timer, B0A12400: +08 control (bit 16 = period over, cleared by writing bit 17), interrupt 187, taken as 1 ms */
static int kss_slow = 1;
static void tick_step(void *o)
{
    MiniKss *s = o;
    if (reg32(s, 0xB0A12408u) & 0xFFFF) { stl_le_p(s->reg + 0xA12408, reg32(s, 0xB0A12408u) | 0x10000); irc_set(s, 187, 1); }
    /* the G30 High's firmware uses the first timer of that row for it: B0A10000, interrupt 178, started with +08 bit 24 */
    if (reg32(s, 0xB0A10008u) & 0x1000000) { stl_le_p(s->reg + 0xA10008, reg32(s, 0xB0A10008u) | 0x10000); irc_set(s, 178, 1); }
    timer_mod(s->tick, qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL) + 1000000 * (int64_t)kss_slow);   /* MINIKSS_SLOW=<n>: the firmware's time runs n times slower
                                                                                                  * (its link timeouts against an emulated graphics unit) */
}
static int kss_gdcu;          /* MINIKSS_GDCU: the display / video chip's serial unit (0; G30 High: 1) */
static int kss_linku = 2;      /* MINIKSS_LINKU: the serial unit of the link to the graphics unit */
static uint32_t kss_uart; static int kss_uartirq, kss_adcirq; static uint16_t kss_adcv[256];
static int kss_linkword;   /* MINIKSS_LINKWORD=<ns per word on the link's serial unit> */
static int link_wfd = -1, link_rfd = -1;                /* wake-up pipes next to the link files (<prefix>.kw out, <prefix>.gw in), if they exist:
                                                         * a line written by one QEMU is handled by the other at once, not at its next poll */
static void link_wake(void) { if (link_wfd >= 0) { char c = 'k'; if (write(link_wfd, &c, 1) < 0) { } } }
static int kss_arhlog;
static int kss_spidelay;
static void link_reqline(MiniKss *s);   /* MINIKSS_SPIDELAY=1 */
static void spi_irq(MiniKss *s, int u)
{
    uint32_t en = reg32(s, 0xB0B38018u + 0x400 * u), f = s->spi[u].stat & en;
    uint32_t fa = s->spi[u].stata & ~1u;
    /* received frames count once their time on the wire is over (20 us a frame): the G30 High's firmware starts a transfer with
     * interrupts open and cannot take the receive interrupt in the same instant */
    if (s->spi[u].nrx > (int)(reg32(s, 0xB0B3804Cu + 0x400 * u) & 15) && (!kss_spidelay || (s->spi[u].rxnew && qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL) >= s->spi[u].rdy))) { fa |= 1; }     /* receive FIFO holds more than its threshold */
    s->spi[u].stata = fa;
    irc_set(s, 49 + 3 * u, (fa & reg32(s, 0xB0B38024u + 0x400 * u)) != 0); irc_set(s, 50 + 3 * u, f != 0);
}
static uint32_t kss_get(MiniKss *s, uint32_t a, unsigned z)
{
    uint8_t *p = a < 0xFFFE0000u ? s->reg + (a - IO_BASE) : s->hireg + (a & 0xFFF); uint32_t v = 0;
    for (unsigned k = 0; k < z; k++) { v |= (uint32_t)p[k] << 8 * k; }
    for (int k = 0; k < s->nhold; k++) {                      /* the hold is on a 32-bit register; the access may be part of it */
        uint32_t ha = s->hold[k].a;
        if (a + z > ha && a < ha + 4) {
            for (unsigned b = 0; b < z; b++) {
                int sh = ((int)(a + b) - (int)ha) * 8;
                if (sh >= 0 && sh < 32) {
                    uint32_t m = s->hold[k].m >> sh & 0xFF, hv = s->hold[k].v >> sh & 0xFF;
                    v = (v & ~(m << 8 * b)) | ((hv & m) << 8 * b);
                }
            }
        }
    }
    return v;
}
static uint64_t kss_read(MiniKss *s, uint32_t a, unsigned z)
{
    uint32_t v = kss_get(s, a, z), i = a < 0xFFFE0000u ? a - IO_BASE : IO_SIZE + (a & 0xFFF);
    if (kss_adcirq && a >= 0xB0700018u && a < 0xB0700218u) {          /* A/D data registers, 16 bits a channel: MINIKSS_ADCVAL (hex, default 250 =
                                                                       * 13.5 V on the G30 High's supply input), MINIKSS_ADCCH=<channel>=<hex>,... for single ones */
        v = 0;
        for (unsigned k = 0; k < z; k++) { uint32_t ch = (a + k - 0xB0700018u) >> 1; v |= (uint32_t)((kss_adcv[ch] >> 8 * ((a + k) & 1)) & 0xFF) << 8 * k; }
    }
    if (a == 0xB0A10414u && (reg32(s, 0xB0A10410u) == 0xFFFFFFFFu || reg32(s, 0xB0A10410u) == 0xFFFFFFFEu)) {  /* reload FFFFFFFF (G30 High) or FFFFFFFE (i8 unit 2375); same value as before for FFFFFFFF */   /* free-running down counter (reload FFFFFFFF at +10): the G30 High's
                                                                          * time base for waits; taken as 1 us a count (the divider is not known) */
        v = reg32(s, 0xB0A10410u) - (uint32_t)(qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL) / 1000 / kss_slow);
    }
    if (s->last == a) {
        int held = 0;
        for (int k = 0; k < s->nhold; k++) { held |= (s->hold[k].a & ~3u) == (a & ~3u); }
        if (++s->count == s->poll && !s->inv[i] && !held) {
            if (getenv("MINIKSS_INVERT")) { s->inv[i] = 1; }
            qemu_log("kss: pc %08x polls %08x (value %x)%s\n", kss_pc(s), a, v, s->inv[i] ? ": inverted from here" : "");
        }
    } else { s->last = a; s->count = 0; }
    if (s->inv[i]) { v = ~v & (z == 4 ? 0xFFFFFFFFu : (1u << 8 * z) - 1); }
    if (s->log == 1 || (s->log == 2 && !(s->seen[i] & 1))) { qemu_log("kss r%u %08x = %x @%08x\n", z, a, v, kss_pc(s)); }
    s->seen[i] |= 1;
    return v;
}
static void kss_write(MiniKss *s, uint32_t a, uint64_t v, unsigned z)
{
    uint8_t *p = a < 0xFFFE0000u ? s->reg + (a - IO_BASE) : s->hireg + (a & 0xFFF); uint32_t i = a < 0xFFFE0000u ? a - IO_BASE : IO_SIZE + (a & 0xFFF);
    for (unsigned k = 0; k < z; k++) { p[k] = v >> 8 * k; }
    s->last = 0;
    if (s->log == 1 || (s->log == 2 && !(s->seen[i] & 2))) { qemu_log("kss w%u %08x = %x @%08x\n", z, a, (unsigned)v, kss_pc(s)); }
    s->seen[i] |= 2;
    if (a >= 0xB0A08000u && a < 0xB0A08300u && !(a & 0x10) && z >= 4) {   /* port pins: +00 sets, +08 clears output bits (64 per port, a
                                                                       * port every 0x20); the pin levels read at B0A08300 + 8 * port follow */
        for (unsigned h = 0; h < z; h += 4) {
            uint32_t b = a + h, x = v >> 8 * h, o = 0xA08300 + ((b - 0xB0A08000u) >> 5) * 8 + (b & 4), w = ldl_le_p(s->reg + o), n = b & 8 ? w & ~x : w | x;
            if (s->log && n != w) { qemu_log("kss: port %u pins %u..%u: %08x -> %08x\n", (b - 0xB0A08000u) >> 5, b & 4 ? 63 : 31, b & 4 ? 32 : 0, w, n); }
            stl_le_p(s->reg + o, n);
        }
        if (link_wfd >= 0) { link_reqline(s); }       /* with wake-up pipes the request line goes over as the firmware writes it */
    }
    if (kss_uart && (a & ~0x3Fu) == kss_uart) {                       /* MINIKSS_UART=<hex address>:<interrupt>: a UART the firmware logs to - "transmit
                                                                       * interrupt on" (+15 bit 7) raises the interrupt, bytes written to +06 are logged */
        static int txdone = 1;   /* "transmit FIFO drained" event: set by a byte sent or by switching the interrupt on, taken back by
                                  * writing bit 7 to +17 (i8 unit 2375's driver does that when it has nothing more to send) */
        if ((a & 0x3F) == 0x06) { qemu_log("kss: uart %02x %c\n", (unsigned)(v & 0xFF), (v & 0xFF) >= 32 && (v & 0xFF) < 127 ? (int)(v & 0xFF) : '.'); txdone = 1; }
        if ((a & 0x3F) == 0x15 && (v & 0x80)) { txdone = 1; }
        if ((a & 0x3F) == 0x17 && (v & 0x80)) { txdone = 0; }
        irc_set(s, kss_uartirq, (s->reg[kss_uart - IO_BASE + 0x15] & 0x80) != 0 && (txdone || !getenv("MINIKSS_UARTDONE")));   /* MINIKSS_UARTDONE=1 (i8): the event */
    }
    if (kss_adcirq && (a & ~0x3FFu) == 0xB0700000u) {                 /* MINIKSS_ADC=<interrupt> (G30 High: 31): the A/D converter at B0700000 - a start
                                                                       * (+09 bit 1 or +0D bit 0) is finished 50 us later: status +07 bit 1 and the
                                                                       * interrupt, until the firmware writes ones to +0B. The data registers
                                                                       * (+18 + 2 n) are given with HOLD. */
        uint32_t o = a & 0x3FF;
        for (unsigned k = 0; k < z; k++) {
            uint32_t ob = o + k; uint8_t vb = v >> 8 * k;
            if ((ob == 0x0D && (vb & 1)) || (ob == 0x09 && (vb & 2))) { timer_mod(s->adct, qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL) + 50000); }
            if (ob == 0x0B) { s->reg[0x700007] &= ~vb; s->reg[0x70000B] = 0; irc_set(s, kss_adcirq, (s->reg[0x700007] & 2) != 0); }
        }
    }
    if ((a & ~3u) == 0xB0618000u) { stl_le_p(s->reg + 0x618004, (reg32(s, 0xB0618004u) & ~1u) | (reg32(s, 0xB0618000u) & 1)); }   /* +04 bit 0 ("running") follows +00 bit 0 */
    if (a == 0xB07FF008u && z == 4) {                                  /* trace hook (hmiemu/dev/g30high_tracepatch.py puts a jump into the
                                                                       * firmware's trace function): +00 module, +04 level, +0C stack pointer,
                                                                       * +08 format string address - written last, logs the line */
        char f[160]; uint32_t arg[4] = { 0 }, sp = reg32(s, 0xB07FF00Cu) + 4; unsigned n;
        address_space_read(&address_space_memory, (uint32_t)v, MEMTXATTRS_UNSPECIFIED, f, sizeof f - 1); f[sizeof f - 1] = 0;
        for (n = 0; f[n]; n++) { if (f[n] == '\n' || f[n] == '\r') { f[n] = ' '; } }
        address_space_read(&address_space_memory, sp + 0x8C, MEMTXATTRS_UNSPECIFIED, arg, sizeof arg);
        qemu_log("kss: trace %u/%u: %s | %x %x %x %x\n", reg32(s, 0xB07FF000u), reg32(s, 0xB07FF004u), f,
                 le32_to_cpu(arg[0]), le32_to_cpu(arg[1]), le32_to_cpu(arg[2]), le32_to_cpu(arg[3]));
    }
    if (a == 0xB0610000u && z == 4) {                                 /* work flash write lock: key DECCB10C opens (+04 bit 9 reads 1), ACC5DECC closes */
        if (v == 0xDECCB10Cu) { stl_le_p(s->reg + 0x610004, reg32(s, 0xB0610004u) | 0x200); }
        if (v == 0xACC5DECCu) { stl_le_p(s->reg + 0x610004, reg32(s, 0xB0610004u) & ~0x200u); }
    }
    if (a == 0xB0D0000Cu) {                                           /* the same kind of lock at B0D00000 (keys at +0C), used on a cold start */
        if (v == 0x5ECC551Fu) { s->reg[0xD00001] &= ~1; } else if (v == 0x551FB10Cu) { s->reg[0xD00001] |= 1; }
    }
    if (a == 0xB0600380u && (v & 0x00FF00FFu)) {                      /* the firmware asks for a reset (0xA5 in bits 23..16 or 0x5A in bits 7..0; not carried out here) */
        static int said; if (!said) { said = 1; qemu_log("kss: the firmware asks for a reset (reset control = %08x)\n", (uint32_t)v); }
    }
    if (a == 0xB0410008u) {                                           /* lock of the block at B0410000: its state reads back in +00 bit 8 */
        if (v == 0xACC55ECCu) { s->reg[0x410001] &= ~1; } else if (v == 0x5ECCB10Cu) { s->reg[0x410001] |= 1; }
    }
    if (a == 0xFFFEFF58u) { s->hireg[0xF60] |= 1; }                 /* the boot ROM's vector table set-up: key written, "done" reads back */
    if ((a & 0xFFFFF000u) == 0xB0400000u) {
        if ((a & ~3u) == 0xB0400C48u) { s->held[v & 0xFF] = 0; }
        if ((a & ~3u) == 0xB0400C90u) { memset(s->held, 0, sizeof s->held); s->ilm = v & 0xFF; s->ilm_on = 1; }
        irc_update(s);
    }
    if ((a & ~3u) == 0xB0620010u || (a & ~3u) == 0xB062000Cu) {       /* external interrupts: flags +0C, taken as cleared by writing ones to +10 */
        if ((a & ~3u) == 0xB0620010u) { stl_le_p(s->reg + 0x62000C, reg32(s, 0xB062000Cu) & ~(uint32_t)v); }
        for (int b = 0; b < 32; b++) { irc_set(s, 69 + b, reg32(s, 0xB062000Cu) >> b & 1); }   /* flag n = interrupt 69 + n (seen: 5, 8, 9, 10) */
    }
    if ((a & ~3u) == 0xB0A12408u && (v & 0x20000)) { stl_le_p(s->reg + 0xA12408, reg32(s, 0xB0A12408u) & ~0x30000u); irc_set(s, 187, 0); }
    if ((a & ~3u) == 0xB0A10008u && (v & 0x20000)) { stl_le_p(s->reg + 0xA10008, reg32(s, 0xB0A10008u) & ~0x30000u); irc_set(s, 178, 0); }
}
/* ---- serial units at B0B38000, B0B38400, B0B38800 (interrupts 49/50, 52/53, 55/56): Cypress "HS-SPI" as the firmware uses it.
 * +00 bit 0 enable (bit 4 reads back "enabled"), +14/+18/+1C transmit flags / enable / clear (bit 1 = transmit FIFO empty, bit 6 =
 * select released), +20/+24/+28 the same for receive (bit 0 = more entries than the threshold in +4C bits 3..0: this is what
 * ends a transfer for the firmware; bit 6), +38 bit 0 start, +39 bit 0 stop,
 * +3C frames in the transfer, +40 status (bits 12..8 receive FIFO entries, 20..16 transmit), +4C bits 11/12 flush, +50 transmit
 * FIFO, +90 receive FIFO; an entry holds up to four 8-bit frames, the first in the highest used byte. On unit 1: a 25-series SPI
 * EEPROM (05 status, 06 / 04 write enable / disable, 03 read, 02 write; MINIKSS_EEPROM=<file>[:<size hex>[:<address bytes>]],
 * default 64 KB with 2 address bytes, blank FF) ---- */
static uint8_t eep_byte(MiniKss *s, struct Spi *p, uint8_t b)
{
    uint8_t r = 0xFF; int k = p->n++;
    if (k == 0) { p->cmd = b; p->addr = 0; if (b == 6) { s->wel = 1; } if (b == 4) { s->wel = 0; } return r; }
    switch (p->cmd) {
    case 5: r = (s->wel ? 2 : 0) | (getenv("MINIKSS_EEPST") ? strtoul(getenv("MINIKSS_EEPST"), NULL, 16) : 0); break;
    case 3: case 2:
        if (k <= s->eepab) { p->addr = p->addr << 8 | b; if (k == s->eepab) { qemu_log("kss: eeprom %s at %x\n", p->cmd == 3 ? "read" : "write", p->addr); } break; }
        if (p->cmd == 3) { r = s->eep[p->addr++ % s->eepsize]; }
        else if (s->wel) {
            s->eep[p->addr % s->eepsize] = b;
            if (s->eepf) { fseek(s->eepf, p->addr % s->eepsize, SEEK_SET); fwrite(&b, 1, 1, s->eepf); fflush(s->eepf); }
            p->addr++;
        }
        break;
    }
    return r;
}
/* The chip on serial unit 0: 8-byte transfers, [command: 12 write, 92 read][register address, 3 bytes, low first][value, 4 bytes,
 * low first]; a read's value comes back in bytes 4..7. Registers are kept as written. Register 044010 reads non-zero ("locked")
 * until the key C0CAC01A is written to 04400C. Probably Fujitsu's MB88F33x "Indigo2" display controller - not confirmed. */
static uint32_t *gdc_reg(MiniKss *s, uint32_t a, int make)
{
    for (int k = 0; k < s->gdc.count; k++) { if (s->gdc.r[k][0] == a) { return &s->gdc.r[k][1]; } }
    if (!make || s->gdc.count == 1024) { return NULL; }
    s->gdc.r[s->gdc.count][0] = a; s->gdc.r[s->gdc.count][1] = 0; return &s->gdc.r[s->gdc.count++][1];
}
static uint8_t gdc_byte(MiniKss *s, uint8_t b)
{
    int n = s->gdc.n++; uint8_t x = 0xFF;
    if (n == 0) { s->gdc.cmd = b; s->gdc.addr = 0; s->gdc.val = 0; }
    else if (n < 4) {
        s->gdc.addr |= (uint32_t)b << 8 * (n - 1);
        if (n == 3 && (s->gdc.cmd & 0x80)) {
            uint32_t *r = gdc_reg(s, s->gdc.addr, 0);
            /* status the driver waits for (010CC9D0, 010CC950): both links up - x214 bits 22 and 6, 04A20C bits 18..16 */
            s->gdc.val = s->gdc.addr == 0x044000 ? 0x86520910u /* chip id: the G30 High's firmware checks it in its init step 2 */ : s->gdc.addr == 0x044010 ? !s->gdc.open : (s->gdc.addr == 0x04A214 || s->gdc.addr == 0x04C214) ? 0x00400040 :
                         s->gdc.addr == 0x04A20C ? 0x00070000 : s->gdc.addr == 0x04A308 ? 0x100 /* 010CD280 waits for bit 8 */ : r ? *r : 0;
            if (getenv("MINIKSS_GDCREG")) {           /* MINIKSS_GDCREG=<hex address>=<hex value>,...: what these registers read as */
                const char *q = getenv("MINIKSS_GDCREG"); unsigned ra, rv; int n;
                while (sscanf(q, "%x=%x%n", &ra, &rv, &n) == 2) { if (ra == s->gdc.addr) { s->gdc.val = rv; } q += n; if (*q == ',') { q++; } }
            }
            if (s->log) { qemu_log("kss: display chip read %06x = %x\n", s->gdc.addr, s->gdc.val); }
        }
    } else if (n < 8) {
        if (s->gdc.cmd & 0x80) { x = s->gdc.val >> 8 * (n - 4); }
        else {
            s->gdc.val |= (uint32_t)b << 8 * (n - 4);
            if (n == 7) {
                uint32_t *r = gdc_reg(s, s->gdc.addr, 1);
                if (r) { *r = s->gdc.val; }
                if (s->gdc.addr == 0x04400C) { s->gdc.open = s->gdc.val == 0xC0CAC01Au; }
                if (s->log) { qemu_log("kss: display chip write %06x = %x\n", s->gdc.addr, s->gdc.val); }
            }
        }
    }
    return x;
}
static void adc_done(void *o) { MiniKss *s = o; s->reg[0x700007] |= 2; irc_set(s, kss_adcirq, 1); }
static void spi_done(void *o)                          /* the frames are out: the select line is released */
{
    struct Spi *p = o;
    if (p->left == 0 && p->on && (kss_spidelay || !(p->s->reg[0xB38034 + 0x400 * p->u] & 2))) { p->on = 0; p->stat |= 0x40; p->stata |= 0x40; if (kss_spidelay && p->u == kss_gdcu) { p->s->gdc.n = 0; } }   /* +34 bit 1: the select line stays until "stop" */
    spi_irq(p->s, p->u);
}
static void spi_finish(MiniKss *s, struct Spi *p, int sent)
{
    if (p->ntx == 0) { p->stat |= 2; }                 /* transmit FIFO empty */
    if (p->left == 0 && p->u == kss_gdcu) { s->gdc.n = 0; }
    if (p->left == 0) {                                /* the EEPROM's select line (a port pin) stays through a command's transfers: command (and address), then data */
        if (p->cmd == 6 || p->cmd == 4 || p->n > (p->cmd == 5 ? 1 : 1 + s->eepab)) { p->n = 0; }
        if (!kss_spidelay) { timer_mod(p->t, qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL) + 20000 * sent); }
    }
    if (kss_spidelay) { p->rdy = qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL) + 20000 * sent; timer_mod(p->t, p->rdy); }
    spi_irq(s, p->u);
}
static uint8_t bitrev(uint8_t b) { if (getenv("MINIKSS_LINKRAW")) { return b; }   /* G30 High: bytes as they are */
    b = (b & 0xF0) >> 4 | (b & 0x0F) << 4; b = (b & 0xCC) >> 2 | (b & 0x33) << 2; return (b & 0xAA) >> 1 | (b & 0x55) << 1; }
/* MINIKSS_LINKSUB=<hex pattern>[+<skip>]:<count>:<hex fill>: in the signal data the function processor sends over the link (G30 High), the
 * <count> bytes that follow <pattern> are replaced by <fill>, and the packet's checksum is made good again. The pattern is a record's
 * head as it stands in the stream (BA BE, four times the data length, id); with +<skip> that many bytes after it are left as they
 * are first. Example: BABE04141E00+49:1:06 sets byte 30h of the HMI's coding record (1E00h, one leading byte and 260 of coding) to 06. A packet is 64 bytes in four transfers of 16, each 4-byte group in reverse order: 00, length,
 * sequence number, then messages (flags, length, channel, id, data; channel 14h = signal data) and a CRC-32 over the first 60 bytes. */
static struct { uint8_t pat[16], fill, win[16]; int np, count, skip, wait, left, pos, plen, mh, mlen, mchan, seq, mod; uint32_t crc;
                struct { uint8_t win[16]; int left, wait; } save; } lsub = { .seq = -1 };
static FILE *kss_linkcap;                              /* MINIKSS_LINKCAP=<file>: every transfer sent over the link, as hex text (for g30high_linkdump.py) */
static void link_sub(uint8_t *tx, int n)
{
    if (n != 16) { lsub.pos = 0; return; }             /* the acknowledge byte: the next transfer starts a packet */
    for (int r = 0; r < 16; r++) {
        int l = (r & ~3) | (3 - (r & 3)), idx = lsub.pos + r; uint8_t b = bitrev(tx[l]), o = b;
        if (idx == 0) { lsub.crc = crc32(0, NULL, 0); lsub.mod = 0; lsub.mh = 0; lsub.mlen = 0; }
        else if (idx == 1) { lsub.plen = b; }
        else if (idx == 2) {
            if (b == lsub.seq) { memcpy(lsub.win, lsub.save.win, 16); lsub.left = lsub.save.left; lsub.wait = lsub.save.wait; }   /* sent again: the stream as it was before */
            else { memcpy(lsub.save.win, lsub.win, 16); lsub.save.left = lsub.left; lsub.save.wait = lsub.wait; lsub.seq = b; }
        } else if (idx < 60 && idx < 3 + lsub.plen) {
            if (lsub.mh < 4) { if (lsub.mh == 1) { lsub.mlen = b; } if (lsub.mh == 2) { lsub.mchan = b; } if (++lsub.mh == 4 && !lsub.mlen) { lsub.mh = 0; } }
            else {
                if (lsub.mchan == 0x14) {
                    if (lsub.wait > 0) { if (--lsub.wait == 0) { lsub.left = lsub.count; } }
                    else if (lsub.left > 0) { b = lsub.fill; lsub.left--; }
                    memmove(lsub.win, lsub.win + 1, 15); lsub.win[15] = b;
                    if (!lsub.left && !lsub.wait && !memcmp(lsub.win + 16 - lsub.np, lsub.pat, lsub.np)) { if (lsub.skip) { lsub.wait = lsub.skip; } else { lsub.left = lsub.count; } }
                }
                if (--lsub.mlen == 0) { lsub.mh = 0; }
            }
        } else if (idx >= 60 && lsub.mod) { b = lsub.crc >> 8 * (63 - idx); }
        if (b != o) { lsub.mod = 1; tx[l] = bitrev(b); }
        if (idx < 60) { lsub.crc = crc32(lsub.crc, &b, 1); }
    }
    lsub.pos = (lsub.pos + 16) & 63;
}
static void spi_run(MiniKss *s, struct Spi *p)         /* send what is in the transmit FIFO, as far as the transfer's count goes */
{
    int sent = 0;
    if (p->u == kss_linku && s->link.out) {                    /* the link to the graphics unit: the other QEMU answers, the transfer ends then */
        if (s->link.wait) { return; }
        while (p->on && p->left > 0 && p->ntx > 0 && s->link.nk < 16) {
            int k = MIN(p->left, 4); uint32_t w = p->tx[0];
            memmove(p->tx, p->tx + 1, 4 * --p->ntx);
            for (int j = 0; j < k; j++) { s->link.tx[s->link.n++] = w >> 8 * (getenv("MINIKSS_LINKMSB") ? k - 1 - j : j); }   /* low bit first: the entry's low byte leads
                                                                       * (MINIKSS_LINKMSB=1, i8: the highest used byte leads, as on the other units) */
            s->link.k[s->link.nk++] = k; p->left -= k;
        }
        if (!s->link.n) { return; }
        if (p->left > 0) { if (p->ntx == 0) { p->stat |= 2; spi_irq(s, kss_linku); } return; }   /* the whole transfer goes over in one piece */
        if (s->link.reqbit < 0 && !s->link.req) { s->link.req = 1; fprintf(s->link.out, "g 1\nw 1\n"); }   /* no pin known: up from the first part .. */
        if (lsub.np) { link_sub(s->link.tx, s->link.n); }
        fprintf(s->link.out, "x");
        for (int i = 0; i < s->link.n; i++) { fprintf(s->link.out, " %02x", bitrev(s->link.tx[i])); }
        fprintf(s->link.out, "\n"); fflush(s->link.out); link_wake();
        if (kss_linkcap) { for (int i = 0; i < s->link.n; i++) { fprintf(kss_linkcap, "%02x", bitrev(s->link.tx[i])); } fprintf(kss_linkcap, "\n"); fflush(kss_linkcap); }
        if (s->log) { qemu_log("kss: link sends %d bytes: %02x %02x %02x %02x ..\n", s->link.n, s->link.tx[0], s->link.tx[1], s->link.tx[2], s->link.tx[3]); }
        s->link.wait = 1; return;
    }
    if (kss_spidelay && !p->stepping) {                /* G30 High: a word at a time, 80 us each (spi_step), so that the firmware's
                                                        * FIFO handling sees the levels it expects */
        if (p->on && p->left > 0 && p->ntx > 0 && !timer_pending(p->xt)) { timer_mod(p->xt, qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL) + (p->u == kss_linku && kss_linkword ? kss_linkword : 80000)); }   /* MINIKSS_LINKWORD=<ns>: the link's unit is faster */
        return;
    }
    while (p->on && p->left > 0 && p->ntx > 0 && !(kss_spidelay && (sent || p->nrx >= 16))) {
        int k = MIN(p->left, 4); uint32_t w = p->tx[0], r = 0;
        memmove(p->tx, p->tx + 1, 4 * --p->ntx);
        for (int j = k - 1; j >= 0; j--) { uint8_t b = w >> 8 * j, x = p->u == s->eepu ? eep_byte(s, p, b) : p->u == kss_gdcu && kss_gdcu && p->len0 == 2 ? 0x00 /* G30 High: a second chip on the video chip's unit, asked for a 2-byte status ("power on init code"): 0 = good */ : p->u == kss_gdcu && kss_linku != kss_gdcu ? gdc_byte(s, b) : 0xFF; r = r << 8 | x; }
        p->left -= k; sent += k;
        if (p->nrx < (kss_spidelay ? 16 : 64)) { p->rx[p->nrx++] = r; }   /* the FIFO holds 16 entries (its level is a 5-bit field); the Mid's firmware never gets near */
        p->rxnew = 1;
        if (s->log) { qemu_log("kss: serial %d sends %x (%d frames), gets %x, %d left\n", p->u, w, k, r, p->left); }
    }
    if (!sent) { return; }
    spi_finish(s, p, sent);
}
static void spi_step(void *o)
{
    struct Spi *p = o;
    p->stepping = 1; spi_run(p->s, p); p->stepping = 0;
    if (p->on && p->left > 0 && p->ntx > 0) { timer_mod(p->xt, qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL) + 80000); }
}
/* MINIKSS_LINK=<prefix>: the link to the graphics unit, through the files of the other QEMU's MINIDIG_LINK=<prefix> (minidig.c):
 * transfers of serial unit 2 are appended to <prefix>.in as "x <bytes>" (every byte bit-reversed: the unit sends the low bit
 * first) and end when the answer appears in <prefix>.out; the graphics unit's ready line ("p 1.0 <level>" there) is the edge
 * input B062000C bit 5 (interrupt 74); the request line (a port pin, MINIKSS_REQ=<port>.<bit>) goes out as "g <level>". */
static void link_reqline(MiniKss *s)
{
    int lv = s->link.reqbit >= 0 ? (ldl_le_p(s->reg + 0xA08300 + 8 * s->link.reqport + 4 * (s->link.reqbit >> 5)) >> (s->link.reqbit & 31) & 1) : s->link.req;
    if (lv != s->link.req && s->link.out) { s->link.req = lv; fprintf(s->link.out, "g %d\n", lv); fflush(s->link.out); link_wake(); if (s->log) { qemu_log("kss: link request line %d\n", lv); } }
}
static void link_poll(void *o);
static void link_woken(void *o) { char b[256]; while (read(link_rfd, b, sizeof(b)) > 0) { } link_poll(o); }
static void link_poll(void *o)
{
    MiniKss *s = o; char line[512]; struct Spi *p = &s->spi[kss_linku];
    if (!s->link.in) { s->link.in = fopen(s->link.fin, "r"); }
    /* nothing from the graphics unit before the firmware's applications run (MINIKSS_LINKWAIT ms, default 4000): a ready edge
     * that comes earlier is answered before they have queued their first messages, and those are then never sent */
    if (s->link.in && qemu_clock_get_ms(QEMU_CLOCK_VIRTUAL) >= s->link.wait0) {
        clearerr(s->link.in); fseek(s->link.in, s->link.pos, SEEK_SET);
        while (fgets(line, sizeof line, s->link.in)) {
            long ms; char c; int n = 0; long before = s->link.pos;
            if (!strchr(line, '\n')) { break; }
            s->link.pos = ftell(s->link.in);
            if (sscanf(line, "%ld %c%n", &ms, &c, &n) < 2) { continue; }
            if (c == 'p') {
                int port, pin, lv;
                if (sscanf(line + n, " %d.%d %d", &port, &pin, &lv) == 3) {
                    if (s->log) { qemu_log("kss: link pin %d.%d = %d\n", port, pin, lv); }
                    if (getenv("MINIKSS_PINMAP")) {       /* MINIKSS_PINMAP=<graphics unit port.pin>=<own port.pin>[!],...: these pins of the graphics
                                                         * unit drive those input pins here (! = inverted) */
                        const char *q = getenv("MINIKSS_PINMAP"); int gp, gb, kp, kb, n;
                        while (sscanf(q, "%d.%d=%d.%d%n", &gp, &gb, &kp, &kb, &n) == 4) {
                            int inv = q[n] == '!'; q += n + inv; if (*q == ',') { q++; }
                            if (gp == port && gb == pin) {
                                uint32_t o = 0xA08300 + 8 * kp + 4 * (kb >> 5), w = ldl_le_p(s->reg + o); int x = lv ^ inv;
                                stl_le_p(s->reg + o, x ? w | 1u << (kb & 31) : w & ~(1u << (kb & 31)));
                                if (s->log) { qemu_log("kss: input pin %d.%d = %d\n", kp, kb, x); }
                            }
                        }
                    }
                    if (getenv("MINIKSS_RDYPIN") && port * 256 + pin == s->link.rdy) {   /* the ready line is also (G30 High: only) a port pin the firmware polls: MINIKSS_RDYPIN=<port>.<pin> */
                        int pp = 0, pb = 0; sscanf(getenv("MINIKSS_RDYPIN"), "%d.%d", &pp, &pb);
                        uint32_t o = 0xA08300 + 8 * pp + 4 * (pb >> 5), w = ldl_le_p(s->reg + o);
                        int x = lv ^ (getenv("MINIKSS_RDYINV") != NULL);   /* MINIKSS_RDYINV=1: the pin reads the inverted level */
                        stl_le_p(s->reg + o, x ? w | 1u << (pb & 31) : w & ~(1u << (pb & 31)));
                    }
                    if (port * 256 + pin == s->link.rdy && lv != s->link.rdylv && getenv("MINIKSS_LINKEDGE") && getenv("MINIKSS_LINKHOLD")
                        && (reg32(s, 0xB062000Cu) >> (getenv("MINIKSS_RDYBIT") ? atoi(getenv("MINIKSS_RDYBIT")) : 5) & 1)) {
                        s->link.pos = before; break;   /* MINIKSS_LINKHOLD=1 (i8): the next ready edge waits until the firmware has taken the last one (two
                                                        * edges in one flag were one edge for the firmware, and the link stopped half-way through a frame) */
                    }
                    if (port * 256 + pin == s->link.rdy && lv != s->link.rdylv) { int rb = getenv("MINIKSS_RDYBIT") ? atoi(getenv("MINIKSS_RDYBIT")) : 5;   /* external interrupt flag of the ready line: 5; G30 High: 28 */
                        s->link.rdylv = lv; stl_le_p(s->reg + 0x62000C, reg32(s, 0xB062000Cu) | 1u << rb); irc_set(s, 69 + rb, 1);
                        if (getenv("MINIKSS_LINKEDGE")) { break; } }   /* MINIKSS_LINKEDGE=1 (i8): one edge per poll, so that the firmware sees each level */
                }
            } else if (c == 'x' && s->link.wait) {
                const char *q = line + n; unsigned b; uint8_t rx[64]; int m = 0, at = 0;
                while (m < 64 && sscanf(q, " %2x", &b) == 1) { rx[m++] = bitrev(b); q += strspn(q, " "); q += 2; }
                for (int i = 0; i < s->link.nk; i++) {
                    uint32_t r = 0;
                    for (int j = 0; j < s->link.k[i]; j++) { r |= (uint32_t)(at < m ? rx[at] : 0xFF) << 8 * (getenv("MINIKSS_LINKMSB") ? s->link.k[i] - 1 - j : j); at++; }
                    if (p->nrx < 64) { p->rx[p->nrx++] = r; }
                }
                if (s->log) { qemu_log("kss: link gets %d bytes: %02x %02x %02x %02x ..\n", m, rx[0], rx[1], rx[2], rx[3]); }
                if (s->link.reqbit < 0 && s->link.n == 1) { s->link.req = 0; fprintf(s->link.out, "g 0\n"); fflush(s->link.out); link_wake(); }   /* .. to the acknowledge byte */
                { int sent = s->link.n; s->link.wait = 0; s->link.n = s->link.nk = 0; spi_finish(s, p, sent); spi_run(s, p); }
                break;
            }
        }
    }
    {   /* the request line */
        int lv = s->link.reqbit >= 0 ? (ldl_le_p(s->reg + 0xA08300 + 8 * s->link.reqport + 4 * (s->link.reqbit >> 5)) >> (s->link.reqbit & 31) & 1) : s->link.req;
        if (lv != s->link.req && s->link.out) { s->link.req = lv; fprintf(s->link.out, "g %d\n", lv); fflush(s->link.out); link_wake(); if (s->log) { qemu_log("kss: link request line %d\n", lv); } }
    }
    timer_mod(s->link.t, qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL) + (getenv("MINIKSS_LINKFAST") ? 50000 : 200000));
}
static int spi_access(MiniKss *s, uint32_t a, uint64_t *v, unsigned z, int wr)
{
    int u; uint32_t o; struct Spi *p;
    if (a < 0xB0B38000u || a >= 0xB0B38C00u) { return 0; }
    u = (a - 0xB0B38000u) >> 10; o = a & 0x3FF; p = &s->spi[u];
    if (wr) {
        if (o == 0x3C) { p->left = p->len0 = *v & 0xFFFF; return 0; }
        if (o == 0x38 && (*v & 1) && kss_spidelay && p->on && p->left == 0 && p->ntx == 0) {            /* G30 High: with "select stays" (+34 bit 1) the
                                                                                                         * firmware ends a transfer by writing "start" again */
            p->on = 0; p->stat |= 0x40; p->stata |= 0x40; if (p->u == kss_gdcu) { s->gdc.n = 0; } spi_irq(s, u); return 0;
        }
        if (o == 0x38 && (*v & 1) && kss_spidelay && !p->on) { p->nrx = 0; }                            /* G30 High: a new transfer starts with an empty receive FIFO */
        if (o == 0x38 && (*v & 1)) { p->on = 1; spi_run(s, p); return 0; }                              /* start */
        if (o == 0x39 && (*v & 1)) { if (p->on) { p->on = 0; p->stat |= 0x40; p->stata |= 0x40; } p->left = 0; timer_del(p->t); spi_irq(s, u); return 0; }
        if (o == 0x4C) { if (*v & 0x800) { p->nrx = 0; } if (*v & 0x1000) { p->ntx = 0; } *v &= ~0x1800ull; kss_write(s, a, *v, z); spi_irq(s, u); return 1; }
        if (o >= 0x50 && o < 0x90) { if (p->ntx < 16) { p->tx[p->ntx++] = *v; } p->stat &= ~2u; spi_run(s, p); return 1; }
        if (o == 0x1C) { p->stat &= ~(uint32_t)*v; spi_irq(s, u); return 1; }
        if (o == 0x28) { if (*v & 1) { p->rxnew = 0; }   /* with MINIKSS_SPIDELAY the "received" flag is an event: the G30 High's firmware clears it without
                                                           * taking the data when it only writes */
                         p->stata &= ~(uint32_t)*v; spi_irq(s, u); return 1; }
        if (o == 0x18 || o == 0x24) { kss_write(s, a, *v, z); spi_irq(s, u); return 1; }
        return 0;
    }
    if (o == 0x00) { *v = (reg32(s, a) & ~0x10u) | ((reg32(s, a) & 1) << 4); return 1; }                /* "enabled" follows "enable" */
    if (o == 0x14) { *v = p->stat; return 1; }
    if (o == 0x20) { spi_irq(s, u); *v = p->stata; return 1; }
    if (o == 0x1C) { p->stat &= ~0x40u; spi_irq(s, u); *v = 0; return 1; }       /* both handlers end by reading their clear register: taken to */
    if (o == 0x28) { p->stata &= ~0x40u; spi_irq(s, u); *v = 0; return 1; }      /* acknowledge "select released" (a guess that makes the firmware run) */
    if (o == 0x40) { *v = p->nrx << 8 | p->ntx << 16 | (p->on ? 3 : 0); return 1; }
    if (o >= 0x90 && o < 0xD0) { *v = p->nrx ? p->rx[0] : 0; if (p->nrx) { p->nrx--; memmove(p->rx, p->rx + 1, 4 * p->nrx); } spi_irq(s, u); if (kss_spidelay) { spi_run(s, p); } return 1; }
    return 0;
}
/* ---- CAN controller: Bosch C_CAN at B0808800, interrupt 63 (16-bit registers: +00 control, +02 status, +06 bit timing, +08
 * interrupt, +10.. / +40.. the two message interfaces: command request, command mask, mask 1/2, arbitration 1/2, message control,
 * data; +80 transmit requests, +90 new data, +A0 interrupt pending, +B0 message valid; up to 128 message objects).
 * MINIKSS_CAN=<prefix>: frames the firmware sends are appended to <prefix>.out ("<ms> <hex id> <hex data>"), lines appended to
 * <prefix>.in ("<hex id> <hex data>") are received (looked at every millisecond). ---- */
static uint32_t kss_canb = 0x808800u; static int kss_canirq = 63;   /* MINIKSS_CANBASE=<hex offset from B0000000>, MINIKSS_CANIRQ (G30 High: 808400, 62) */
#define CANB kss_canb
static uint16_t can_r16(MiniKss *s, uint32_t o) { return lduw_le_p(s->reg + CANB + o); }
static void can_w16(MiniKss *s, uint32_t o, uint16_t v) { stw_le_p(s->reg + CANB + o, v); }
static uint32_t can_bits(MiniKss *s, int what, int from)   /* 0 transmit request, 1 new data, 2 interrupt pending, 3 valid: 32 objects from "from" */
{
    uint32_t r = 0;
    for (int n = from; n < from + 32; n++) {
        uint16_t m = s->can.o[n].mctr, b = what == 0 ? m & 0x100 : what == 1 ? m & 0x8000 : what == 2 ? m & 0x2000 : s->can.o[n].arb2 & 0x8000;
        if (b) { r |= 1u << (n - from); }
    }
    return r;
}
static uint16_t can_intr(MiniKss *s)
{
    if (s->can.statint) { return 0x8000; }
    for (int n = 1; n <= 128; n++) { if (s->can.o[n].mctr & 0x2000) { return n; } }
    return 0;
}
static void can_irq(MiniKss *s) { irc_set(s, kss_canirq, (can_r16(s, 0) & 2) && can_intr(s) != 0); }
static void can_status(MiniKss *s, uint16_t bits)
{
    s->can.stat = (s->can.stat & ~7) | bits;          /* a good transfer also clears the last error code */
    if (can_r16(s, 0) & 4) { s->can.statint = 1; }
}
static void can_command(MiniKss *s, uint32_t f)      /* f = 0x10 or 0x40: the interface whose command request was written */
{
    int n = can_r16(s, f) & 0xFF; uint16_t cm = can_r16(s, f + 2);
    if (n < 1 || n > 128) { return; }
    if (cm & 0x80) {                                  /* interface -> message object */
        if (cm & 0x40) { s->can.o[n].msk1 = can_r16(s, f + 4); s->can.o[n].msk2 = can_r16(s, f + 6); }
        if (cm & 0x20) { s->can.o[n].arb1 = can_r16(s, f + 8); s->can.o[n].arb2 = can_r16(s, f + 10); }
        if (cm & 0x10) { s->can.o[n].mctr = can_r16(s, f + 12); }
        if (cm & 2) { memcpy(s->can.o[n].d, s->reg + CANB + f + 0x10, 4); }
        if (cm & 1) { memcpy(s->can.o[n].d + 4, s->reg + CANB + f + 0x14, 4); }
        if (cm & 4) { s->can.o[n].mctr |= 0x100; }
    } else {                                          /* message object -> interface */
        if (cm & 0x40) { can_w16(s, f + 4, s->can.o[n].msk1); can_w16(s, f + 6, s->can.o[n].msk2); }
        if (cm & 0x20) { can_w16(s, f + 8, s->can.o[n].arb1); can_w16(s, f + 10, s->can.o[n].arb2); }
        if (cm & 0x10) { can_w16(s, f + 12, s->can.o[n].mctr); }
        if (cm & 2) { memcpy(s->reg + CANB + f + 0x10, s->can.o[n].d, 4); }
        if (cm & 1) { memcpy(s->reg + CANB + f + 0x14, s->can.o[n].d + 4, 4); }
        if (cm & 8) { s->can.o[n].mctr &= ~0x2000; }
        if (cm & 4) { s->can.o[n].mctr &= ~0x8000; }
    }
    can_w16(s, f, n);                                 /* not busy */
    can_irq(s);
}
static void can_send(MiniKss *s)                      /* pending transmit requests go out, lowest object first (not while Init) */
{
    if (can_r16(s, 0) & 1) { return; }
    for (int n = 1; n <= 128; n++) {
        if ((s->can.o[n].mctr & 0x100) && (s->can.o[n].arb2 & 0x8000) && (s->can.o[n].arb2 & 0x2000)) {
            uint32_t id = s->can.o[n].arb2 & 0x4000 ? ((s->can.o[n].arb2 & 0x1FFF) << 16 | s->can.o[n].arb1) : (s->can.o[n].arb2 >> 2 & 0x7FF);
            int dlc = MIN(s->can.o[n].mctr & 15, 8);
            if (s->can.out) {
                fprintf(s->can.out, "%" PRId64 " %x ", qemu_clock_get_ms(QEMU_CLOCK_VIRTUAL), id);
                for (int k = 0; k < dlc; k++) { fprintf(s->can.out, "%02x", s->can.o[n].d[k]); }
                fprintf(s->can.out, "\n"); fflush(s->can.out);
            }
            if (s->log) { qemu_log("kss: can sends %x, %d bytes (object %d)\n", id, dlc, n); }
            s->can.ntx++; s->can.o[n].mctr &= ~0x8100;
            if (s->can.o[n].mctr & 0x800) { s->can.o[n].mctr |= 0x2000; }
            can_status(s, 8);
        }
    }
    can_irq(s);
}
static void can_receive(MiniKss *s, uint32_t id, const uint8_t *d, int len)
{
    int ext = id > 0x7FF;
    if ((can_r16(s, 0) & 1) || !s->can.woke) {        /* controller stopped, or first traffic since reset: the transceiver's wake-up
                                                       * line (an external interrupt) */
        static int bit = -1, irq;
        int stopped = can_r16(s, 0) & 1;
        s->can.woke = 1;
        if (bit < 0) { bit = 0; if (getenv("MINIKSS_WAKE")) { sscanf(getenv("MINIKSS_WAKE"), "%d:%d", &bit, &irq); } }
        if (bit && !(reg32(s, 0xB062000Cu) & (1u << bit))) {
            stl_le_p(s->reg + 0x62000C, reg32(s, 0xB062000Cu) | 1u << bit); irc_set(s, irq, 1);
            if (s->log) { qemu_log("kss: wake-up line (external interrupt bit %d, interrupt %d)\n", bit, irq); }
        }
        if (stopped) { return; }
    }
    can_status(s, 0x10);                              /* RxOk: whatever the acceptance filtering says */
    for (int n = 1; n <= 128; n++) {
        uint16_t a2 = s->can.o[n].arb2, mc = s->can.o[n].mctr; uint32_t oid, mask;
        if (!(a2 & 0x8000) || (a2 & 0x2000) || !!(a2 & 0x4000) != ext) { continue; }
        oid = ext ? ((a2 & 0x1FFF) << 16 | s->can.o[n].arb1) : (a2 >> 2 & 0x7FF);
        mask = !(mc & 0x1000) ? 0x1FFFFFFF : ext ? ((s->can.o[n].msk2 & 0x1FFF) << 16 | s->can.o[n].msk1) : (s->can.o[n].msk2 >> 2 & 0x7FF);
        if ((oid ^ id) & mask) { continue; }
        if ((mc & 0x8000) && !(mc & 0x80)) { continue; }   /* FIFO buffer: a full object that is not the last one is skipped */
        memset(s->can.o[n].d, 0, 8); memcpy(s->can.o[n].d, d, len);
        if (ext) { s->can.o[n].arb1 = id; s->can.o[n].arb2 = (a2 & 0xE000) | (id >> 16 & 0x1FFF); } else { s->can.o[n].arb2 = (a2 & 0xE003) | id << 2; }
        s->can.o[n].mctr = (mc & ~0x10F) | len | 0x8000 | (mc & 0x8000 ? 0x4000 : 0) | (mc & 0x400 ? 0x2000 : 0);
        s->can.nrx++;
        if (s->log) { qemu_log("kss: can receives %x, %d bytes (object %d)\n", id, len, n); }
        can_irq(s); return;
    }
    if (s->log) { qemu_log("kss: can frame %x fits no message object\n", id); }
    can_irq(s);
}
static void can_poll(void *o)
{
    MiniKss *s = o; char line[128]; int got = 0;
    if (s->can.in) {
        clearerr(s->can.in); fseek(s->can.in, s->can.pos, SEEK_SET);
        while (fgets(line, sizeof line, s->can.in)) {
            unsigned id; char hx[64] = ""; uint8_t d[8]; int n = 0;
            if (!strchr(line, '\n')) { break; }
            s->can.pos = ftell(s->can.in);
            if (sscanf(line, "%x %63s", &id, hx) < 1) { continue; }
            for (; n < 8 && hx[2 * n] && hx[2 * n + 1]; n++) { unsigned b; sscanf(hx + 2 * n, "%2x", &b); d[n] = b; }
            can_receive(s, id, d, n); got = 1; break;          /* one frame at a time: on a 500 kbit/s bus they are at least 0.25 ms apart */
        }
    }
    can_send(s);
    timer_mod(s->can.t, qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL) + (got ? 250000 : 1000000));
}
static int can_read(MiniKss *s, uint32_t a, uint64_t *v, unsigned z)
{
    uint32_t o = a - (IO_BASE + CANB), w, x;
    if (a < IO_BASE + CANB || o >= 0x100) { return 0; }
    w = o & ~1u;
    if (w == 0x02) { x = s->can.stat; s->can.statint = 0; can_irq(s); }
    else if (w == 0x08) { x = can_intr(s); }
    else if (w >= 0x80 && w < 0xC0) { x = can_bits(s, (w - 0x80) >> 4, 1 + 32 * ((w & 0xC) >> 2)) >> (w & 2 ? 16 : 0) & 0xFFFF; }
    else { return 0; }
    *v = (z == 4 ? x : x >> 8 * (o & 1)) & (z == 1 ? 0xFF : z == 2 ? 0xFFFF : 0xFFFFFFFF);
    return 1;
}
static void can_written(MiniKss *s, uint32_t a, unsigned z)
{
    uint32_t o = a - (IO_BASE + CANB);
    if (a < IO_BASE + CANB || o >= 0x100) { return; }
    if (o <= 0x10 && o + z > 0x10) { can_command(s, 0x10); }
    if (o <= 0x40 && o + z > 0x40) { can_command(s, 0x40); }
    if (o < 2) { can_irq(s); }
    if (o <= 2 && o + z > 2) { s->can.stat = (s->can.stat & ~0x1F) | (can_r16(s, 2) & 0x1F); }   /* the CPU resets RxOk, TxOk, error code */
}
/* 16-bit timers B0708000 / 400 / 800 / C00 and B0818400: +00 the count, which the firmware reads to measure time, +02 period,
 * +08 bits 11..8 clock divider (2^n). Taken as always running: with a period, down from it (the firmware takes period - count as
 * the time gone); without one (timer 0), up through all 16 bits. Clock before the divider: MINIKSS_TIMER_HZ (default 32 MHz, a guess) */
static int timer_read(MiniKss *s, uint32_t a, uint64_t *v)
{
    uint32_t b = a & ~0x3FFu;
    if (!((b >= 0xB0708000u && b <= 0xB0708C00u) || b == 0xB0818400u) || (a & 0x3FF) != 0) { return 0; }
    {
        uint32_t per = lduw_le_p(s->reg + (b - IO_BASE) + 2), div = lduw_le_p(s->reg + (b - IO_BASE) + 8) >> 8 & 15; static uint64_t hz;
        uint64_t n;
        if (!hz) { hz = getenv("MINIKSS_TIMER_HZ") ? strtoull(getenv("MINIKSS_TIMER_HZ"), NULL, 0) : 32000000; }
        n = muldiv64(qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL), hz >> div, 1000000000ull);
        *v = per ? per - n % (per + 1) : n & 0xFFFF;
    }
    return 1;
}
/* ---- "ARH0" at B0B40000 (the Titan / FCR4 data sheet names the block; registers as the firmware's driver uses them): the MCU's
 * remote handler - register transactions with a chip at the far end of a video link, and events coming back from it.
 * 16 buffers: command byte at +6B + 4 * (n / 2) - 2 * (n & 1) (bit 0 = write, bits 3..2 = width: 0 byte, 1 half word, 2 word),
 * address at +88 + 4n, value at +C8 + 4n (a read's result too), control at +24 + 4n (bit 8 = done, bit 16 = interrupt wanted,
 * bit 0 written = done taken back), started by writing n << 24 to +00 (with bit 30: abort); done buffers with the interrupt
 * wanted show as bit (15 - n) of the 16-bit register +66, interrupt 14. Events: count at +109, {controller << 24
 * | id << 16} at +110 and a value at +114 (reading it takes the event), +10C bit 21 = events waiting, interrupt 13 while its bit
 * 29 is set. +04 / +14 bit 16 = the two links are up (held by the run script). The remote registers are kept as written;
 * MINIKSS_ARHREG="<hex address>=<hex value>,..." sets some at start, MINIKSS_ARHMEM="<hex address>:<file>" (and MINIKSS_ARHMEM2) is a piece of the
 * remote device's memory (bytes; words are read from it high byte first). A read of several words (control bit 17) goes
 * through an MCU DMA channel except for its last word.
 * MINIKSS_ARHEV="<ms>:<controller>:<id hex>:<value hex>,..." gives events at those times. ---- */
#define ARHB 0xB40000u
static uint32_t arh_wnext[16];
static uint32_t *arh_reg(MiniKss *s, uint32_t a, int make)
{
    for (int k = 0; k < s->arh.count; k++) { if (s->arh.r[k][0] == a) { return &s->arh.r[k][1]; } }
    if (!make || s->arh.count == 2048) { return NULL; }
    s->arh.r[s->arh.count][0] = a; s->arh.r[s->arh.count][1] = 0; return &s->arh.r[s->arh.count++][1];
}
static uint32_t kss_arhpat_ad, kss_arhpat_mask, kss_arhpat_n, kss_arhpat_cnt;
static uint32_t arh_get(MiniKss *s, uint32_t ad, int w)    /* w bytes; the file-backed memory is big-endian */
{
    uint32_t *r, v = 0;
    if (s->arh.mem && ad >= s->arh.membase && ad + w <= s->arh.membase + s->arh.memsize) {
        for (int k = 0; k < w; k++) { v = v << 8 | s->arh.mem[ad - s->arh.membase + k]; }
        return v;
    }
    if (s->arh.mem2 && ad >= s->arh.mem2base && ad + w <= s->arh.mem2base + s->arh.mem2size) {
        for (int k = 0; k < w; k++) { v = v << 8 | s->arh.mem2[ad - s->arh.mem2base + k]; }
        return v;
    }
    r = arh_reg(s, ad, 0); v = r ? *r : 0;
    if (kss_arhpat_n && ad == kss_arhpat_ad) {        /* MINIKSS_ARHPAT="<hex address>:<hex mask>:<n>": the mask bits read as set
                                                        * for n reads of that register, clear for the next n, and so on */
        if ((kss_arhpat_cnt++ / kss_arhpat_n) % 2 == 0) { v |= kss_arhpat_mask; } else { v &= ~kss_arhpat_mask; }
    }
    return v;
}
static void arh_put(MiniKss *s, uint32_t ad, int w, uint32_t v)
{
    uint32_t *r;
    if (s->arh.mem && ad >= s->arh.membase && ad + w <= s->arh.membase + s->arh.memsize) {
        for (int k = 0; k < w; k++) { s->arh.mem[ad - s->arh.membase + k] = v >> 8 * (w - 1 - k); }
        return;
    }
    if (s->arh.mem2 && ad >= s->arh.mem2base && ad + w <= s->arh.mem2base + s->arh.mem2size) {
        for (int k = 0; k < w; k++) { s->arh.mem2[ad - s->arh.mem2base + k] = v >> 8 * (w - 1 - k); }
        return;
    }
    if (getenv("MINIKSS_ARHHOLD")) {                   /* MINIKSS_ARHHOLD="<hex address>,...": these registers belong to the remote device -
                                                        * what the firmware writes there (acknowledging a flag) does not stay */
        const char *q = getenv("MINIKSS_ARHHOLD"); unsigned ha; int n;
        while (sscanf(q, "%x%n", &ha, &n) == 1) { if (ha == ad) { return; } q += n; if (*q == ',') { q++; } }
    }
    r = arh_reg(s, ad, 1);
    if (r) { *r = w == 1 ? (*r & ~0xFFu) | (v & 0xFF) : w == 2 ? (*r & ~0xFFFFu) | (v & 0xFFFF) : v; }   /* a narrow write changes the low part */
}
static void arh_irq(MiniKss *s)
{
    uint32_t c = ldl_le_p(s->reg + ARHB + 0x10C);
    c = s->arh.nev ? c | 0x200000 : c & ~0x200000u; stl_le_p(s->reg + ARHB + 0x10C, c);
    s->reg[ARHB + 0x109] = s->arh.nev;
    if (s->arh.nev) { stl_le_p(s->reg + ARHB + 0x110, s->arh.ev[0][0]); stl_le_p(s->reg + ARHB + 0x114, s->arh.ev[0][1]); }
    irc_set(s, 13, s->arh.nev && (c & 0x20000000)); irc_set(s, 14, lduw_le_p(s->reg + ARHB + 0x66) != 0);
}
static void arh_event(MiniKss *s, int ctrl, int id, uint32_t v)
{
    if (s->arh.nev < 64) { s->arh.ev[s->arh.nev][0] = (uint32_t)ctrl << 24 | id << 16; s->arh.ev[s->arh.nev++][1] = v; }
    if (s->log) { qemu_log("kss: remote %d event %02x value %08x\n", ctrl, id, v); }
    arh_irq(s);
}
static void arh_step(void *o)
{
    MiniKss *s = o; int64_t now = qemu_clock_get_ms(QEMU_CLOCK_VIRTUAL);
    while (s->arh.evs && *s->arh.evs) {
        long ms; int c; unsigned id, v; int n = 0;
        if (sscanf(s->arh.evs, "%ld:%d:%x:%x%n", &ms, &c, &id, &v, &n) < 4) { s->arh.evs = NULL; break; }
        if (ms > now) { break; }
        arh_event(s, c, id, v); s->arh.evs += n; if (*s->arh.evs == ',') { s->arh.evs++; }
    }
    for (int n = 0; n < 16; n++) {
        if (s->arh.busy >> n & 1) {
            uint32_t c = ldl_le_p(s->reg + ARHB + 0x24 + 4 * n);
            s->arh.busy &= ~(1 << n); stl_le_p(s->reg + ARHB + 0x24 + 4 * n, c | 0x10000);
            stw_le_p(s->reg + ARHB + 0x66, lduw_le_p(s->reg + ARHB + 0x66) | 1 << (15 - n));
        }
    }
    arh_irq(s);
    timer_mod(s->arh.t, qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL) + 500000);
}
static void arh_written(MiniKss *s, uint32_t a, uint64_t v, unsigned z)
{
    uint32_t o = a - (IO_BASE + ARHB);
    if (a < IO_BASE + ARHB || o >= 0x400) { return; }
    if (s->log && kss_arhlog) { qemu_log("kss: remote handler +%03x = %x (%u) @%08x\n", o, (unsigned)v, z, kss_pc(s)); }   /* MINIKSS_ARHLOG=1 */
    if (o == 0 && z == 4 && (v & 0x40000000)) {       /* abort buffer n: nothing is under way here */
        stl_le_p(s->reg + ARHB, v & ~0x40000000u);
    } else if (o == 0 && z == 4) {                    /* start buffer n */
        int n = v >> 24 & 15; uint8_t cmd = s->reg[ARHB + 0x6B + 4 * (n >> 1) - 2 * (n & 1)];
        uint32_t ad = ldl_le_p(s->reg + ARHB + 0x88 + 4 * n), val = ldl_le_p(s->reg + ARHB + 0xC8 + 4 * n);
        uint32_t c0 = ldl_le_p(s->reg + ARHB + 0x24 + 4 * n); int w = 1 << (cmd >> 2 & 3);
        if (!(cmd & 1) && (c0 & 0x20000)) {           /* block read: all words but the last go through the DMA channel whose
                                                       * request source (B0C02800 + 4c) is 0x1C3 + n, then that channel's
                                                       * interrupt (164 + c); the last word comes as a single read's result */
            for (int c = 0; c < 8; c++) {
                uint8_t *q = s->reg + 0xC00000 + 0x40 * c; uint32_t A = ldl_le_p(q), dst = ldl_le_p(q + 12);
                if (ldl_le_p(s->reg + 0xC02800 + 4 * c) != 0x1C3u + n || !(A & 0x80000000u)) { continue; }
                if (dst >= 0x5000000 && dst < 0x5020000) { dst -= 0x5000000; }
                if (s->log) { qemu_log("kss: remote block read %06x, %u + 1 words to %08x (DMA %d)\n", ad, (A & 0xFFFF) + 1, dst, c); }
                for (uint32_t k = 0; k <= (A & 0xFFFF); k++) {
                    uint32_t x = cpu_to_le32(arh_get(s, ad, w)); address_space_write(&address_space_memory, dst, MEMTXATTRS_UNSPECIFIED, &x, 4); ad += w; dst += 4;
                }
                stl_le_p(q, A & ~0x80000000u); stl_le_p(q + 4, ldl_le_p(q + 4) | 0x50000); irc_set(s, 164 + c, 1); s->arh.dma |= 1 << c;
                break;
            }
        }
        if (cmd & 1) { arh_put(s, ad, w, val); }
        else { val = arh_get(s, ad, w); stl_le_p(s->reg + ARHB + 0xC8 + 4 * n, val); }
        /* control bit 29 on a read: a run of words - each time the driver sets bit 16 again the next one is there */
        if (!(cmd & 1) && (c0 & 0x20000000)) { s->arh.burst |= 1 << n; s->arh.next[n] = ad + w; s->arh.bw[n] = w; } else { s->arh.burst &= ~(1 << n); }
        if (s->log) { qemu_log("kss: remote buffer %d command %02x: %s %06x = %08x @%08x\n", n, cmd, cmd & 1 ? "write" : "read", ad, val, kss_pc(s)); }
        if (s->log && !(cmd & 1) && getenv("MINIKSS_DMALOG")) {
            for (int c = 0; c < 8; c++) { uint8_t *q = s->reg + 0xC00000 + 0x40 * c; qemu_log("kss:   dma %d: %08x %08x %08x %08x %08x %08x (buffer %d)\n", c, ldl_le_p(q), ldl_le_p(q + 4), ldl_le_p(q + 8), ldl_le_p(q + 12), ldl_le_p(q + 16), ldl_le_p(q + 20), n); }
            qemu_log("kss:   control %08x\n", ldl_le_p(s->reg + ARHB + 0x24 + 4 * n));
        }
        /* done at once (the polling write routine 011A3Fxx waits for control bit 8 in a counted loop and aborts the buffer
         * after it); the interrupt only for a buffer whose control bit 16 the driver has set */
        uint32_t ctl = ldl_le_p(s->reg + ARHB + 0x24 + 4 * n);
        stl_le_p(s->reg + ARHB + 0x24 + 4 * n, ctl | 0x100);
        if (ctl & 0x10000) { stw_le_p(s->reg + ARHB + 0x66, lduw_le_p(s->reg + ARHB + 0x66) | 1 << (15 - n)); }
    }
    if (o >= 0x88 && o < 0xC8 && z == 4) { arh_wnext[(o - 0x88) >> 2] = v; }
    if (o >= 0xC8 && o < 0x108 && z == 4) {           /* a run of words written (control bit 30, G30 High: the display's tables): every value
                                                       * written goes out to the next address at once, "done" follows, no start through +00 */
        int n = (o - 0xC8) >> 2; uint8_t cmd = s->reg[ARHB + 0x6B + 4 * (n >> 1) - 2 * (n & 1)]; int w = 1 << (cmd >> 2 & 3);
        uint32_t ctl = ldl_le_p(s->reg + ARHB + 0x24 + 4 * n);
        if ((cmd & 1) && (ctl & 0x60000000)) {      /* bit 29 does the same (G30 High: the HUD's stepper patterns, 20 bytes to 0121C0) */
            if (s->log && !(arh_wnext[n] & 0xFF)) { qemu_log("kss: remote buffer %d command %02x: run of writes at %06x = %08x ..\n", n, cmd, arh_wnext[n], (unsigned)v); }
            arh_put(s, arh_wnext[n], w, v); arh_wnext[n] += w;
            ctl |= 0x100; stl_le_p(s->reg + ARHB + 0x24 + 4 * n, ctl);
            if (ctl & 0x10000) { stw_le_p(s->reg + ARHB + 0x66, lduw_le_p(s->reg + ARHB + 0x66) | 1 << (15 - n)); }
        }
    }
    if (o >= 0x24 && o < 0x64) {                      /* buffer control: bit 0 written takes "done" back, bit 16 off the interrupt */
        int n = (o - 0x24) >> 2; uint32_t ctl = ldl_le_p(s->reg + ARHB + 0x24 + 4 * n);
        int was = ctl >> 8 & 1;
        if (ctl & 1) { ctl &= ~0x101u; stl_le_p(s->reg + ARHB + 0x24 + 4 * n, ctl); }
        if (!(ctl & 0x20000000)) { s->arh.burst &= ~(1 << n); }
        if ((s->arh.burst >> n & 1) && !was && (ctl & 0x10000) && !(ctl & 0x100)) {
            stl_le_p(s->reg + ARHB + 0xC8 + 4 * n, arh_get(s, s->arh.next[n], s->arh.bw[n])); s->arh.next[n] += s->arh.bw[n];
            ctl |= 0x100; stl_le_p(s->reg + ARHB + 0x24 + 4 * n, ctl);
        }
        if ((ctl & 0x10000) && (ctl & 0x100)) { stw_le_p(s->reg + ARHB + 0x66, lduw_le_p(s->reg + ARHB + 0x66) | 1 << (15 - n)); }
        if (!(ctl & 0x10000) || !(ctl & 0x100)) { stw_le_p(s->reg + ARHB + 0x66, lduw_le_p(s->reg + ARHB + 0x66) & ~(1 << (15 - n))); }
    }
    arh_irq(s);
}
static int arh_read(MiniKss *s, uint32_t a, unsigned z)
{
    uint32_t o = a - (IO_BASE + ARHB);
    if (a < IO_BASE + ARHB || o >= 0x400) { return 0; }
    if (o >= 0xC8 && o < 0x108 && s->log && getenv("MINIKSS_DMALOG")) { qemu_log("kss:   result of buffer %d taken: %08x (control %08x)\n", (o - 0xC8) >> 2, ldl_le_p(s->reg + ARHB + o), ldl_le_p(s->reg + ARHB + 0x24 + (o - 0xC8))); }
    if (o == 0x114 && s->arh.nev) { return 1; }       /* the caller takes the event after the value is read */
    return 0;
}
/* MINIKSS_WFLASH=<file>[:<size hex>[:<sector hex>]]: the FCR4's work (data) flash, file-backed, erased = FF (i8 unit 2375's flash driver).
 * The same cells appear in three windows, B0440000 (commands, program, blank check), B0480000 and B04C0000 (read), each <size> long
 * (default 40000). Commands are AMD-style byte writes: AA at +AA8, 55 at +554, then A0 at +AA8 = program (the next 32-bit store, ANDed),
 * or 80 / AA / 55 and 30 at the sector = erase that sector (default 2000 bytes), F0 = reset. A finished command sets B0412028 bit 0
 * (the driver's "done"), cleared again by writing bit 8 to B0412024. Erase and program finish at once. */
static int wf_access(MiniKss *s, uint32_t a, uint64_t *v, unsigned z, int wr)
{
    uint32_t o;
    if (!s->wf.m || a < 0xB0440000u || a >= 0xB0440000u + 3 * 0x40000u) { return 0; }
    o = (a - 0xB0440000u) % 0x40000u;
    if (o + z > s->wf.size) { if (!wr) { *v = (uint32_t)-1 >> (32 - 8 * z); } return 1; }
    if (!wr) { uint32_t x = 0; for (unsigned k = 0; k < z; k++) { x |= (uint32_t)s->wf.m[o + k] << 8 * k; } *v = x; return 1; }
    if (s->wf.st == 10) {                                        /* the word to program */
        for (unsigned k = 0; k < z; k++) { s->wf.m[o + k] &= *v >> 8 * k; }
        if (s->wf.f) { fseek(s->wf.f, o, SEEK_SET); fwrite(s->wf.m + o, 1, z, s->wf.f); fflush(s->wf.f); }
        s->wf.st = 0; s->reg[0x412028] |= 1;
        if (s->log) { qemu_log("kss: work flash program %05x = %0*x\n", o, 2 * z, (unsigned)*v); }
        return 1;
    }
    {
        uint8_t b = *v; uint32_t c = o & 0xFFF;
        if (b == 0xF0) { s->wf.st = 0; }
        else if (s->wf.st == 0 && c == 0xAA8 && b == 0xAA) { s->wf.st = 1; }
        else if (s->wf.st == 1 && c == 0x554 && b == 0x55) { s->wf.st = 2; }
        else if (s->wf.st == 2 && c == 0xAA8 && b == 0xA0) { s->wf.st = 10; }
        else if (s->wf.st == 2 && c == 0xAA8 && b == 0x80) { s->wf.st = 3; }
        else if (s->wf.st == 3 && c == 0xAA8 && b == 0xAA) { s->wf.st = 4; }
        else if (s->wf.st == 4 && c == 0x554 && b == 0x55) { s->wf.st = 5; }
        else if (s->wf.st == 5 && b == 0x30) {
            uint32_t b0 = o / s->wf.sect * s->wf.sect;
            memset(s->wf.m + b0, 0xFF, s->wf.sect);
            if (s->wf.f) { fseek(s->wf.f, b0, SEEK_SET); fwrite(s->wf.m + b0, 1, s->wf.sect, s->wf.f); fflush(s->wf.f); }
            s->wf.st = 0; s->reg[0x412028] |= 1;
            if (s->log) { qemu_log("kss: work flash erase %05x..%05x\n", b0, b0 + s->wf.sect - 1); }
        }
        else { if (s->log) { qemu_log("kss: work flash write %05x = %x (state %d) not understood\n", o, b, s->wf.st); } s->wf.st = 0; }
    }
    return 1;
}
static uint64_t io_read(void *o, hwaddr a, unsigned z)
{
    MiniKss *s = o; uint64_t v = 0;
    if (wf_access(s, IO_BASE + a, &v, z, 0)) { s->last = 0; return v; }
    if (timer_read(s, IO_BASE + a, &v)) { s->last = 0; return v; }
    if (can_read(s, IO_BASE + a, &v, z)) { s->last = 0; if (s->log == 1) { qemu_log("kss can r %08x = %x\n", (unsigned)(IO_BASE + a), (unsigned)v); } return v; }
    if (spi_access(s, IO_BASE + a, &v, z, 0)) { if (s->log == 1) { qemu_log("kss spi r %08x = %x\n", (unsigned)(IO_BASE + a), (unsigned)v); } s->last = 0; return v; }
    if (arh_read(s, IO_BASE + a, z)) {
        v = kss_read(o, IO_BASE + a, z);
        memmove(s->arh.ev, s->arh.ev + 1, sizeof s->arh.ev[0] * --s->arh.nev); arh_irq(s);
        return v;
    }
    return kss_read(o, IO_BASE + a, z);
}
static void io_write(void *o, hwaddr a, uint64_t v, unsigned z)
{
    MiniKss *s = o;
    if (wf_access(s, IO_BASE + a, &v, z, 1)) { return; }
    if (s->wf.m && a == 0x412024 && (v & 0x100)) { s->reg[0x412028] &= ~1; }   /* work flash: "done" taken back */
    if (spi_access(s, IO_BASE + a, &v, z, 1)) { if (s->log == 1) { qemu_log("kss spi w %08x = %x\n", (unsigned)(IO_BASE + a), (unsigned)v); } return; }
    kss_write(o, IO_BASE + a, v, z); can_written(s, IO_BASE + a, z); arh_written(s, IO_BASE + a, v, z);
    if (s->arh.dma && a >= 0xC00000 && a < 0xC00200 && (a & 0x3F) == 4) {   /* DMA control B written: its interrupt is taken back */
        int c = (a - 0xC00000) >> 6; if (s->arh.dma >> c & 1) { s->arh.dma &= ~(1 << c); irc_set(s, 164 + c, 0); }
    }
}
static uint64_t hi_read(void *o, hwaddr a, unsigned z)
{
    MiniKss *s = o; uint64_t v = kss_read(o, 0xFFFEF000u + a, z);
    if (a == 0xF60 && (v & 1)) { s->hireg[0xF60] &= ~1; }            /* "done" is seen once */
    return v;
}
static void hi_write(void *o, hwaddr a, uint64_t v, unsigned z) { kss_write(o, 0xFFFEF000u + a, v, z); }
static const MemoryRegionOps io_ops = { .read = io_read, .write = io_write, .endianness = DEVICE_LITTLE_ENDIAN,
    .valid = { .min_access_size = 1, .max_access_size = 8 }, .impl = { .min_access_size = 1, .max_access_size = 4 } };   /* 8: strd / ldrd, split in two */
static const MemoryRegionOps hi_ops = { .read = hi_read, .write = hi_write, .endianness = DEVICE_LITTLE_ENDIAN,
    .valid = { .min_access_size = 1, .max_access_size = 8 }, .impl = { .min_access_size = 1, .max_access_size = 4 } };   /* 8: strd / ldrd, split in two */

static void minikss_init(MachineState *machine)
{
    MiniKss *s = MINIKSS(machine); MemoryRegion *sys = get_system_memory(); Object *cpu;
    const char *e;
    s->log = getenv("MINIKSS_LOG") ? atoi(getenv("MINIKSS_LOG")) : 0; s->poll = getenv("MINIKSS_POLL") ? atoi(getenv("MINIKSS_POLL")) : 3000;
    s->reg = g_malloc0(IO_SIZE); s->seen = g_malloc0(IO_SIZE + 0x1000); s->inv = g_malloc0(IO_SIZE + 0x1000);
    if ((e = getenv("MINIKSS_HOLD"))) {
        g_auto(GStrv) v = g_strsplit(e, " ", -1);
        for (int k = 0; v[k] && s->nhold < NHOLD; k++) {
            if (sscanf(v[k], "%x=%x/%x", &s->hold[s->nhold].a, &s->hold[s->nhold].v, &s->hold[s->nhold].m) == 3) { s->nhold++; }
        }
    }
    kss_spidelay = getenv("MINIKSS_SPIDELAY") != NULL; kss_arhlog = getenv("MINIKSS_ARHLOG") != NULL;
    if (getenv("MINIKSS_LINKCAP")) { kss_linkcap = fopen(getenv("MINIKSS_LINKCAP"), "w"); }
    if (getenv("MINIKSS_LINKSUB")) { const char *q = getenv("MINIKSS_LINKSUB"); unsigned b, f = 0xFF; int c = 0;
        while (lsub.np < 16 && q[0] != ':' && q[0] != '+' && sscanf(q, "%2x", &b) == 1) { lsub.pat[lsub.np++] = b; q += 2; }
        if (q[0] == '+') { lsub.skip = strtol(q + 1, (char **)&q, 0); }
        if (sscanf(q, ":%d:%2x", &c, &f) >= 1) { lsub.count = c; lsub.fill = f; } } kss_linkword = getenv("MINIKSS_LINKWORD") ? atoi(getenv("MINIKSS_LINKWORD")) : 0;
    if (getenv("MINIKSS_SLOW")) { kss_slow = MAX(1, atoi(getenv("MINIKSS_SLOW"))); }
    if (getenv("MINIKSS_GDCU")) { kss_gdcu = atoi(getenv("MINIKSS_GDCU")); }
    if (getenv("MINIKSS_ADC")) { kss_adcirq = atoi(getenv("MINIKSS_ADC")); }
    for (int k = 0; k < 256; k++) { kss_adcv[k] = getenv("MINIKSS_ADCVAL") ? strtoul(getenv("MINIKSS_ADCVAL"), NULL, 16) : 0x250; }
    if (getenv("MINIKSS_ADCCH")) { const char *q = getenv("MINIKSS_ADCCH"); unsigned c, x; int n; while (sscanf(q, "%u=%x%n", &c, &x, &n) == 2) { kss_adcv[c & 255] = x; q += n; if (*q == ',') { q++; } } }
    s->adct = timer_new_ns(QEMU_CLOCK_VIRTUAL, adc_done, s);
    if (getenv("MINIKSS_UART")) { sscanf(getenv("MINIKSS_UART"), "%x:%d", &kss_uart, &kss_uartirq); }
    if (getenv("MINIKSS_LINKU")) { kss_linku = atoi(getenv("MINIKSS_LINKU")); }
    if (getenv("MINIKSS_CANBASE")) { kss_canb = strtoul(getenv("MINIKSS_CANBASE"), NULL, 16); }
    if (getenv("MINIKSS_CANIRQ")) { kss_canirq = atoi(getenv("MINIKSS_CANIRQ")); }
    s->eepsize = 0x10000; s->eepab = 2; s->eepu = getenv("MINIKSS_EEPU") ? atoi(getenv("MINIKSS_EEPU")) : 1;   /* the EEPROM's serial unit: 1, G30 High: 2 */
    if ((e = getenv("MINIKSS_EEPROM"))) {
        g_auto(GStrv) v = g_strsplit(e, ":", 3);
        if (v[1]) { s->eepsize = strtoul(v[1], NULL, 16); if (v[2]) { s->eepab = atoi(v[2]); } }
        s->eepf = fopen(v[0], "r+b"); if (!s->eepf) { s->eepf = fopen(v[0], "w+b"); }
    }
    s->eep = g_malloc(s->eepsize); memset(s->eep, 0xFF, s->eepsize);
    if ((e = getenv("MINIKSS_WFLASH"))) {
        g_auto(GStrv) v = g_strsplit(e, ":", 3);
        s->wf.size = v[1] ? strtoul(v[1], NULL, 16) : 0x40000; s->wf.sect = v[1] && v[2] ? strtoul(v[2], NULL, 16) : 0x2000;
        if (s->wf.size > 0x40000) { s->wf.size = 0x40000; }
        s->wf.m = g_malloc(s->wf.size); memset(s->wf.m, 0xFF, s->wf.size);
        s->wf.f = fopen(v[0], "r+b"); if (!s->wf.f) { s->wf.f = fopen(v[0], "w+b"); }
        if (s->wf.f) { fseek(s->wf.f, 0, SEEK_SET); if (fread(s->wf.m, 1, s->wf.size, s->wf.f) < s->wf.size) { fseek(s->wf.f, 0, SEEK_SET); fwrite(s->wf.m, 1, s->wf.size, s->wf.f); fflush(s->wf.f); } }
    }
    if (s->eepf) { fseek(s->eepf, 0, SEEK_SET); if (fread(s->eep, 1, s->eepsize, s->eepf) < s->eepsize) { fseek(s->eepf, 0, SEEK_SET); fwrite(s->eep, 1, s->eepsize, s->eepf); fflush(s->eepf); } }
    cpu = object_new(ARM_CPU_TYPE_NAME("cortex-r5f"));
    object_property_set_bool(cpu, "reset-hivecs", true, &error_fatal);
    qdev_realize(DEVICE(cpu), NULL, &error_fatal); s->cpu = ARM_CPU(cpu);
    {   /* the Cortex-R5's implementation-defined register c15, c0, 0 (secondary auxiliary control; QEMU's model lacks it and the
         * i8 unit 2375 reads and writes it at start-up): read as 0, writes ignored */
        static const ARMCPRegInfo c15 = { .name = "R5_SACTLR", .cp = 15, .crn = 15, .crm = 0, .opc1 = 0, .opc2 = 0,
                                          .access = PL1_RW, .type = ARM_CP_CONST, .resetvalue = 0 };
        if (getenv("MINIKSS_R5C15")) { define_one_arm_cp_reg(s->cpu, &c15); }   /* MINIKSS_R5C15=1 (i8) */
    }

    memory_region_init_ram(&s->flash, NULL, "minikss.flash", 0x01000000, &error_fatal); memory_region_add_subregion(sys, 0x01000000, &s->flash);
    memory_region_init_ram(&s->ram0, NULL, "minikss.ram0", 0x00080000, &error_fatal); memory_region_add_subregion(sys, 0, &s->ram0);
    memory_region_init_ram(&s->ram2, NULL, "minikss.ram2", 0x00800000, &error_fatal); memory_region_add_subregion(sys, 0x02000000, &s->ram2);
    memory_region_init_ram(&s->rame, NULL, "minikss.rame", 0x00100000, &error_fatal); memory_region_add_subregion(sys, 0x0E800000, &s->rame);
    if ((e = getenv("MINIKSS_RAM"))) {
        unsigned b = 0, z = 0;
        if (sscanf(e, "%x:%x", &b, &z) == 2 && z) {
            memory_region_init_ram(&s->ramx, NULL, "minikss.ramx", z, &error_fatal); memory_region_add_subregion_overlap(sys, b, &s->ramx, 1);
        }
    }
    memory_region_init_io(&s->io, NULL, &io_ops, s, "minikss.io", IO_SIZE); memory_region_add_subregion(sys, IO_BASE, &s->io);
    memory_region_init_io(&s->hi, NULL, &hi_ops, s, "minikss.hi", 0x1000); memory_region_add_subregion(sys, 0xFFFEF000u, &s->hi);
    memory_region_init_ram(&s->rom, NULL, "minikss.rom", 0x1000, &error_fatal); memory_region_add_subregion(sys, 0xFFFF0000u, &s->rom);
    memory_region_init_io(&s->vec, NULL, &vec_ops, s, "minikss.vec", 0x100); memory_region_add_subregion_overlap(sys, 0xFFFF0100u, &s->vec, 1);
    the_kss = s; arm_vic_vector = vic_vector;
    s->cpuirq = qdev_get_gpio_in(DEVICE(cpu), ARM_CPU_IRQ);
    for (int k = 0; k < 3; k++) { s->spi[k].s = s; s->spi[k].u = k; s->spi[k].t = timer_new_ns(QEMU_CLOCK_VIRTUAL, spi_done, &s->spi[k]); s->spi[k].xt = timer_new_ns(QEMU_CLOCK_VIRTUAL, spi_step, &s->spi[k]); }
    s->arh.evs = getenv("MINIKSS_ARHEV") ? g_strdup(getenv("MINIKSS_ARHEV")) : NULL;
    for (const char *q = getenv("MINIKSS_ARHREG"); q && *q; ) {   /* "<hex address>=<hex value>,...": remote registers at start */
        unsigned ad, v; int n = 0; uint32_t *r;
        if (sscanf(q, "%x=%x%n", &ad, &v, &n) < 2) { break; }
        r = arh_reg(s, ad, 1); if (r) { *r = v; }
        q += n; if (*q == ',') { q++; }
    }
    if (getenv("MINIKSS_ARHMEM")) {                   /* "<hex address>:<file>": the remote device's memory from that address */
        const char *q = getenv("MINIKSS_ARHMEM"), *f = strchr(q, ':'); gsize len = 0; char *d = NULL;
        if (f && g_file_get_contents(f + 1, &d, &len, NULL)) { s->arh.mem = (uint8_t *)d; s->arh.membase = strtoul(q, NULL, 16); s->arh.memsize = len; }
    }
    if (getenv("MINIKSS_ARHPAT")) { sscanf(getenv("MINIKSS_ARHPAT"), "%x:%x:%u", &kss_arhpat_ad, &kss_arhpat_mask, &kss_arhpat_n); }
    if (getenv("MINIKSS_ARHMEM2")) {                  /* a second piece, for a second remote device (the High's head-up display) */
        const char *q = getenv("MINIKSS_ARHMEM2"), *f = strchr(q, ':'); gsize len = 0; char *d = NULL;
        if (f && g_file_get_contents(f + 1, &d, &len, NULL)) { s->arh.mem2 = (uint8_t *)d; s->arh.mem2base = strtoul(q, NULL, 16); s->arh.mem2size = len; }
    }
    s->arh.t = timer_new_ns(QEMU_CLOCK_VIRTUAL, arh_step, s); timer_mod(s->arh.t, 1000000);
    s->link.reqbit = -1; s->link.rdy = 0x100;
    if ((e = getenv("MINIKSS_REQ"))) { sscanf(e, "%d.%d", &s->link.reqport, &s->link.reqbit); }
    if ((e = getenv("MINIKSS_RDY"))) { int a = 1, b = 0; sscanf(e, "%d.%d", &a, &b); s->link.rdy = a * 256 + b; }
    s->link.wait0 = getenv("MINIKSS_LINKWAIT") ? atoi(getenv("MINIKSS_LINKWAIT")) : 4000;
    if ((e = getenv("MINIKSS_LINK"))) {
        g_autofree char *fo = g_strdup_printf("%s.in", e);
        s->link.fin = g_strdup_printf("%s.out", e); s->link.out = fopen(fo, "a");
        s->link.t = timer_new_ns(QEMU_CLOCK_VIRTUAL, link_poll, s); timer_mod(s->link.t, 1000000);
        { g_autofree char *kw = g_strdup_printf("%s.kw", e), *gw = g_strdup_printf("%s.gw", e); struct stat st;
          if (!stat(kw, &st) && S_ISFIFO(st.st_mode) && !stat(gw, &st) && S_ISFIFO(st.st_mode)) {
              link_wfd = open(kw, O_RDWR | O_NONBLOCK); link_rfd = open(gw, O_RDWR | O_NONBLOCK);
              if (link_rfd >= 0) { qemu_set_fd_handler(link_rfd, link_woken, NULL, s); }
          } }
    }
    if ((e = getenv("MINIKSS_CAN"))) {
        g_autofree char *fi = g_strdup_printf("%s.in", e), *fo = g_strdup_printf("%s.out", e);
        s->can.in = fopen(fi, "r"); if (!s->can.in) { fclose(fopen(fi, "w")); s->can.in = fopen(fi, "r"); }
        s->can.out = fopen(fo, "w");
    }
    can_w16(s, 0, 1);                                 /* reset: Init */
    s->can.t = timer_new_ns(QEMU_CLOCK_VIRTUAL, can_poll, s); timer_mod(s->can.t, 1000000);
    s->tick = timer_new_ns(QEMU_CLOCK_VIRTUAL, tick_step, s); timer_mod(s->tick, 1000000);
    {   /* boot ROM: every vector is "ldr pc, [pc, #-0x88]" = through the table at FFFEFF80 */
        uint32_t *p = memory_region_get_ram_ptr(&s->rom);
        for (int k = 0; k < 8; k++) { p[k] = cpu_to_le32(0xE51FF088); }
        p[6] = cpu_to_le32(0xE59FF0E0);         /* interrupt: ldr pc, [pc, #0xE0] = from FFFF0100, the controller's handler address */
    }
}

static void minikss_class_init(ObjectClass *oc, const void *data)
{
    MachineClass *mc = MACHINE_CLASS(oc);
    mc->desc = "BMW / MINI cluster function processor (Traveo-class Cortex-R5)";
    mc->init = minikss_init; mc->max_cpus = 1; mc->ignore_memory_transaction_failures = true; mc->no_parallel = 1; mc->no_floppy = 1; mc->no_cdrom = 1;
}
static const TypeInfo minikss_typeinfo = { .name = TYPE_MINIKSS, .parent = TYPE_MACHINE, .class_init = minikss_class_init,
    .instance_size = sizeof(MiniKss), .interfaces = arm_machine_interfaces };
static void minikss_register(void) { type_register_static(&minikss_typeinfo); }
type_init(minikss_register)
