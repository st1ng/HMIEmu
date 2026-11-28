/*
 * frrun: runs a Fujitsu FR (MB91460-class) flash image on the C core frcore.c with the cluster devices of hmiemu/run/HudRun.java, much faster.
 * Same command line and the same HUD_* settings as HudRun for what the families' run_live.sh use; HudRun stays the reference and developer tool.
 *
 *   frrun <image> <base hex> <max ticks> [<vector> <period in ticks>]...
 *
 * A tick is a CPU cycle, as in HudRun (an instruction of n cycles takes n ticks). Settings (see HudRun.java for each in full):
 *   HUD_ENTRY, HUD_IRQ_START, HUD_ROM=<lo>-<hi>, HUD_POKE=[@<tick>,]<a>=<b>,..., HUD_POKE_ONCE=@<tick>,<a>=<b>,...
 *   HUD_CAN, HUD_CAN_FILE (schedule "<id>=<hex>/<period>[+<offset>][!a<byte>][!k<data id>]"), HUD_CAN_LIVE=<prefix>, HUD_CAN_GAP
 *   HUD_LINK=<tx base>:<rx base>[:<tx vector>:<rx vector>], HUD_LINK_SOCK=<port>:<from tick>:<ticks a ms>, HUD_LINK_OUT=<file>, HUD_LINK_INLOG=<file> (developer: the bytes received from the other side), HUD_DMA=<vector>
 *   HUD_SPI=<channel>:<cs port>:<mask>[:<id>[:<address bytes>[:<image>[:<receive vector>[:f]]]]],..., HUD_SPI_EEPROM=1, HUD_SPI_IMAGE
 *   HUD_FRT=<count register>:<vector>[:<ticks a count>], HUD_PIN=<port>:<bit>:<vector>:<period>[:<from>], HUD_IPC=<port>:<from>:<ticks a ms>, HUD_IPC_LAG
 *   HUD_HASH_HALF=<pc>, HUD_NO_DELAY_SKIP=1, HUD_CAN_OBJECTS=1 (developer: list the message objects set up, at the end),
 *   HUD_DUMP=<hex address>:<hex length>[,...] (developer: memory printed at the end)
 *   HUD_EE_PORT=<port address hex> (+ HUD_EE_ABITS, HUD_EE_WBITS, HUD_EEPROM=<file>, HUD_EE_BUSY, HUD_EE_LOG): a Microwire 93Cxx EEPROM on a port register, file-backed
 *   HUD_ADC=<hex value>[,<channel>=<hex>...] (+ HUD_ADC_TICKS): the A/D converter;  HUD_FILL=<lo>-<hi>=<byte>, HUD_LOAD=<file>@<address>: memory outside the image
 *   HUD_OUT=<file>, HUD_OUT_RANGES=<lo>-<hi>,...: log of every change of a register byte in the ranges ("<ms> <address> <value>"; HUD_TICKS_MS ticks a millisecond)
 *   developer: HUD_CALLLOG=<pc>,... (registers at those addresses), HUD_CALLDUMP=1, HUD_PCHIST=<from tick>, HUD_DUMP=<lo>-<hi> with HUD_DUMP_FILE (or <lo>-<hi>:<file>)
 *   HUD_EXT=<addr hex>:<file>[,..] (contents of external memory, read-only data), HUD_SPI_TX=1 (transmit interrupt = channel vector + 1 while TIE is set, ECCR bit 1 set: for drivers that send by interrupt)
 *   developer only: HUD_IOLOG=<lo>-<hi> (print writes), HUD_DUMP=<lo>-<hi>:<file>, HUD_PCSAMPLE=1, HUD_RAMDIFF=1, HUD_IOHIST=1 (register access histogram)
 * Not carried over (use HudRun): HUD_CAN_SWEEP, HUD_LINK_RX, the tracing and watching switches.
 * FR81S class (MINI basic cluster, docs/families/mini-f5x-basic.md): HUD_DMAC=1 (software-requested DMA transfers), HUD_DMAC_SAVE=<prefix>, HUD_EXTDEV=1 (stand-in of the display controller at 0x80000000), HUD_EXTLOG=<file>, HUD_PORTLOG=<file>, HUD_ICR1=1 (one interrupt control byte per vector), HUD_DICR=<addr> (delayed-interrupt register), HUD_SWEEP=<addr>,... (status bytes that count up while
 * they are polled), HUD_CAN_BASE / HUD_CAN_VEC (C_CAN-layout controller elsewhere than 0xC000), the LIN-UARTs at 0xD0.. as SPI channels in HUD_SPI; developer: HUD_STOPAT=<pc> (HUD_STOPAT_FROM=<step>), HUD_PROFILE=1, HUD_RAMWATCH=<lo>-<hi>,
 * HUD_SPI_LOG=<n>, HUD_SRST=<addr>, HUD_SPI_TX=1 (bus-idle flags ECCR bits 0 and 1 set in every serial channel of HUD_SPI, and the transmit interrupt, vector + 1, while TIE is set), HUD_SPI_TXINT=1 (the transmit interrupt without the flags), HUD_SPI_EXACT=1 (channel registers exempt from the polling heuristic, error bits of the status register never set), HUD_SPI_NOTXINT=1 (no transmit interrupt, vector + 1: the MB91460-class unit NSI has an unexpected-interrupt stub there). The core also runs the FR80 / FR81 instructions CALL / CALL:D with a 20-bit offset (07 2n, 17 2n), push / pop of the extension registers (17 DC, 07 DC) and Rs 6, 7.
 * MB91460-class basic cluster (BMW i3, docs/families/bmw-nsi-basic.md): HUD_SPI fields 7 (receive vector, for a channel whose vector is not 54 + 2 * (base - 0x40) / 8) and 8 ('f': the channel has a receive
 * FIFO: count in base + 6, threshold in the high nibble of base + 7; a write of the data register is a byte exchange, a read takes the next received byte), HUD_SPI_EXACT=1, HUD_SPI_NOTXINT=1, HUD_SPI_TX=1;
 * code in the HUD_EXT area runs (the A/D converter is HUD_ADC above: HUD_ADC_TICKS=0 converts at once); developer: HUD_PROFILE_N=<lines>, HUD_RAMWATCH_N=<lines>, HUD_STOPAT_FROM=<tick>, HUD_PORTLOG covers the port registers 0..0x1F and 0x13C..0x153.
 * Developer switches of the FR81S / MB91460 analysis that share their names with others: HUD_CALLARGS=<pc> (+ HUD_CALLARGS_N, default 40: R4..R7 and 8 bytes at R4 at each of the first arrivals), HUD_COVER=<file> ("<pc> <first tick>" of
 * every address reached; the executed-halfword byte map is HUD_COVER_MAP=<file>), HUD_IOFIRST=<n> (the first access of each register byte, n lines), HUD_IOWATCH=<hex address>,... (every access, HUD_IOWATCH_FROM / _MAX).
 *   HUD_ADC_BASE=<hex> (the A/D converter's ADCS register: default 1A4, the FR81S class has it at A4), HUD_ADC_VEC=<n> (its end interrupt: default 134, -1 none), HUD_ADC_TICKS=<n> (ticks from the start to the end of a conversion, default 400, 0 = at once)
 *   HUD_SRST_LOW=<addr>:<mask> (a write that clears a bit of the mask is a software reset request: STCR 0x481:10 of the MB91460 family)
 *   HUD_PIN_IN=<addr>:<mask>:<value>[,..] (input pins of a port data register: reads give those bits as the outside holds them)
 * JCI basic cluster: HUD_U72_ECHO=<hex ram address>: a write of 4 to device word 0x2A05C is answered by events 0x5F / 0x60 / 0x61 with the three words found at that RAM address.
 * JCI basic cluster (docs/families/bmw-jci-basic.md): HUD_U72=1 (stand-in of the 16-channel job unit at 0x7200..0x73FF: a job started by writing the channel number to 0x7200 completes at once; the device
 *   behind it is a byte-addressed 32-bit space, unwritten bytes read HUD_U72_RES (hex, default 0), from 0xA0000 up 0xFF), HUD_U72_MAP=<addr>=<val>,.. (initial words), HUD_U72_AUTOCLR=<addr>,.. (start bits that
 *   read back 0), HUD_U72_LOG=<n> (print the first n jobs), HUD_U72_EVT=<id>:<ctl>:<data>:<period ticks> (device event message every period: FIFO at 0x72F8 / 0x72FC, count 0x72F2,
 *   vector HUD_U72_VEC, default 76, withdrawn when the FIFO is empty).
 * Developer switches of the 6WB L6 bring-up: HUD_CALLARGS_FROM=<tick> (no HUD_CALLARGS output before it), HUD_WORDWATCH=<hex address>[,..] (at most 4: each change of the 32-bit word with the instruction address), HUD_SPI_STATE=1 (the
 * serial memories' selection state at the end), HUD_PIN_EXACT=1 (the select-pin request goes when the firmware clears the flag, not up to 256 ticks later).
 *
 * Build: cc -O2 -o frrun frrun.c frcore.c
 */
#include "frcore.h"
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <unistd.h>
#include <errno.h>
#include <time.h>
#include <sys/time.h>
#include <sys/stat.h>
#include <sys/socket.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <arpa/inet.h>

#define FLAT (16u << 20)
#define MAXV 16

static FrCore cpu;
static uint8_t *mem;                       /* 0 .. FLAT-1 */
static uint32_t img_lo, img_hi;
static uint64_t now;                       /* the tick being run */
static uint32_t calllog[8]; static int ncall; static uint32_t *pchist; static uint64_t pc_from;     /* HUD_PCHIST=<from tick>: where the time goes (developer switch) */
static uint64_t envu(const char *n, uint64_t d) { const char *e = getenv(n); return e ? strtoull(e, NULL, 0) : d; }
static uint64_t *cover; static uint32_t calllog_pc; static int calllog_n;                       /* HUD_COVER / HUD_CALLARGS (developer) */
static uint32_t rw_addr[4], rw_prev[4]; static int rw_n, rw_left = 400; static uint64_t calllog_from;      /* HUD_WORDWATCH, HUD_CALLARGS_FROM (developer) */

/* ---------- memory outside FLAT: 4K pages on demand ---------- */
typedef struct HiPage { uint32_t pn; uint8_t b[4096]; struct HiPage *next; } HiPage;
static HiPage *hi_pages[1024];
static uint8_t *hi_byte(uint32_t a)
{
    uint32_t pn = a >> 12; HiPage *p = hi_pages[pn & 1023];
    for (; p; p = p->next) { if (p->pn == pn) { return &p->b[a & 0xFFF]; } }
    p = calloc(1, sizeof *p); p->pn = pn; p->next = hi_pages[pn & 1023]; hi_pages[pn & 1023] = p; return &p->b[a & 0xFFF];
}
static inline uint8_t *byte_at(uint32_t a) { return a < FLAT ? &mem[a] : hi_byte(a); }
/* As in HudRun's Java memory: the devices read their registers without the register rules (loadUnsigned8(a, null)), but their writes go through
   them (store8 / store32 call the listener), so put8 and the wider writes take the register path; lr32 is a read through the rules (load32). */
static int is_io(void *o, uint32_t a);
/* ---------- the display controller on the external bus (HUD_EXTDEV=1): a stand-in with what the firmware's driver was seen to use ----------
   Registers 0..7 at 0x80000000: 4 = index of a register file, 5 = its data (the driver writes about 100 entries), 2 = status (bit 5 set = ready),
   7 = command register (write 2; reads with the busy bit 1 clear). Nothing else is known; HUD_EXTDEV_ST2 sets the value read at 2. */
static int extdev; static uint8_t ext_idx, ext_regs[256], ext_st2 = 0x20, ext_r7, ext_st6; static uint64_t ext_frame, ext_next;   /* HUD_EXTDEV_FRAME=<ticks>: status 6 bit 1 (frame flag, unverified name) is set once per period and cleared by writing a 1 to it */
static uint32_t extdev_read(uint32_t r) { switch (r) { case 2: return ext_st2; case 5: return ext_regs[ext_idx]; case 4: return ext_idx; case 6: if (ext_frame && now >= ext_next) { ext_st6 |= 2; ext_next = now + ext_frame; } return ext_st6; case 7: return ext_r7 & ~2u; default: return 0; } }
static void extdev_write(uint32_t r, uint32_t v) { switch (r) { case 4: ext_idx = (uint8_t)v; break; case 5: ext_regs[ext_idx] = (uint8_t)v; break; case 7: ext_r7 = (uint8_t)v; break; case 6: ext_st6 &= (uint8_t)~v; break; default: break; } }
static int dmalog = 100000; static const char *dmasave; static int dmasave_n;    /* HUD_DMAC_SAVE=<prefix>: the source bytes of every transfer in a file (developer; only incrementing sources) */
static int dmac; static void dmac_run(uint32_t ch);
static uint32_t sweep[16]; static int nsweep; static uint32_t stopat; static uint64_t stopat_from; static uint32_t *prof; static int srst_addr = -1, srst_req, srstl_addr = -1; static uint32_t srstl_mask;
static uint32_t io_read8(uint32_t a);
static void io_write8(uint32_t a, uint32_t v);
static inline uint32_t raw8(uint32_t a) { return *byte_at(a); }
static inline void put8(uint32_t a, uint32_t v) { if (is_io(NULL, a)) { io_write8(a, v); } else { *byte_at(a) = (uint8_t)v; } }
static uint32_t raw16(uint32_t a) { return raw8(a) << 8 | raw8(a + 1); }
static uint32_t raw32(uint32_t a) { return raw8(a) << 24 | raw8(a + 1) << 16 | raw8(a + 2) << 8 | raw8(a + 3); }
static void put32(uint32_t a, uint32_t v) { put8(a, v >> 24); put8(a + 1, v >> 16); put8(a + 2, v >> 8); put8(a + 3, v); }
static void put16(uint32_t a, uint32_t v) { put8(a, v >> 8); put8(a + 1, v); }

static int is_io(void *o, uint32_t a)
{
    (void)o;
    if (a >= img_lo && a < img_hi) { return 0; }
    return a < 0x8000 || (a >= 0xC000 && a < 0x10000) || a >= 0xC0000;
}

/* ---------- interrupt requests (the Java controller: level requests kept in priority order (ICR, then vector); the best one is offered) ---------- */
static struct { int vec, icr; } rq[64]; static int nrq; static uint64_t irq_taken[64], irqdbg;     /* interrupts taken per vector (developer, printed at the end) */
static int request(int vec, int icr)
{
    for (int i = 0; i < nrq; i++) {
        if (rq[i].vec == vec) { if (icr < rq[i].icr) { rq[i].icr = icr; goto sort; } return 0; }
    }
    if (nrq < 64) { rq[nrq].vec = vec; rq[nrq].icr = icr; nrq++; }
sort:
    for (int i = 1; i < nrq; i++) {
        for (int j = i; j > 0 && (rq[j].icr << 8) + rq[j].vec < (rq[j - 1].icr << 8) + rq[j - 1].vec; j--) { int v = rq[j].vec, c = rq[j].icr; rq[j] = rq[j - 1]; rq[j - 1].vec = v; rq[j - 1].icr = c; }
    }
    return 1;
}
static void unrequest(int vec) { for (int i = 0; i < nrq; i++) { if (rq[i].vec == vec) { memmove(&rq[i], &rq[i + 1], (nrq - i - 1) * sizeof rq[0]); nrq--; return; } } }
static uint32_t rwatch_lo, rwatch_hi; static int rwatch_n, rwatch_left = 300; static uint8_t rwatch_prev[4096];   /* HUD_RAMWATCH=<lo>-<hi>: every write into the range (developer) */
static FILE *extlog; static uint32_t extlo = 0x80000000; static int extlog_n;      /* HUD_EXTLOG=<file>[:<lowest hex address>]: accesses of the external bus area (developer) */
static FILE *portlog; static int portlog_n;      /* HUD_PORTLOG=<file>: every write to the port registers 0..0x1F and to the stepper-motor controllers 0x200..0x22F as "tick address value" (developer) */
static int spi_log;       /* HUD_SPI_LOG=<n>: the first n bytes exchanged with selected SPI memories are printed (developer) */
static int icr_one, dicr_addr = 0x38;                              /* HUD_ICR1=1: one ICR byte per vector (FR81S class), else one per two vectors; HUD_DICR: the delayed-interrupt register */
static int icr_of(int vec) { return (raw8(0x440 + (icr_one ? vec - 16 : (vec - 16) / 2)) & 0x1F) | 0x10; }
static void ask(int vec) { int icr = icr_of(vec); if (icr != 0x1F) { request(vec, icr); } }

/* ---------- inverted status waits (HudRun's rule: a byte read 3000 times since its last write is inverted for the next 3000 reads, and so on) ---------- */
typedef struct { uint32_t a; uint32_t n; uint8_t forced, used; } Streak;
static Streak *st; static uint32_t st_cap = 1 << 16, st_used;
static Streak *streak(uint32_t a)
{
    uint32_t h = (a * 2654435761u) & (st_cap - 1);
    while (st[h].used && st[h].a != a) { h = (h + 1) & (st_cap - 1); }
    if (!st[h].used) {
        if (++st_used > st_cap / 2) {               /* grow */
            Streak *o = st; uint32_t oc = st_cap; st_cap *= 2; st = calloc(st_cap, sizeof *st); st_used = 0;
            for (uint32_t i = 0; i < oc; i++) { if (o[i].used) { Streak *s = streak(o[i].a); *s = o[i]; } }
            free(o); return streak(a);
        }
        st[h].used = 1; st[h].a = a;
    }
    return &st[h];
}
static char events[30][160]; static int nevents;
static void event(const char *m) { if (nevents < 30) { snprintf(events[nevents++], 160, "%s", m); } }

/* ---------- C_CAN (Bosch, as in the MB91460) ---------- */
typedef struct { uint32_t base; int vec; uint16_t arb2[33], arb1[33], msk2[33], msk1[33], mctr[33]; uint8_t data[33][8];
                 int busy; uint64_t rx, rxlost, rxnoobj, ifreads, txcount; int on; } CCan;
static CCan can; static uint32_t can_watch; static int can_watch_n;
static uint32_t can_r16(int o) { return raw16(can.base + o); }
static void can_w16(int o, uint32_t v) { can.busy = 1; put16(can.base + o, v); can.busy = 0; }
static void can_update(void)
{
    int intr = 0; uint32_t nd = 0, ip = 0, mv = 0;
    for (int n = 32; n >= 1; n--) {
        if (can.mctr[n] & 0x2000) { intr = n; ip |= 1u << (n - 1); }
        if (can.mctr[n] & 0x8000) { nd |= 1u << (n - 1); }
        if (can.arb2[n] & 0x8000) { mv |= 1u << (n - 1); }
    }
    can_w16(0x08, intr); can_w16(0x90, nd >> 16); can_w16(0x92, nd & 0xFFFF); can_w16(0xA0, ip >> 16); can_w16(0xA2, ip & 0xFFFF); can_w16(0xB0, mv >> 16); can_w16(0xB2, mv & 0xFFFF);
    if (intr && (can_r16(0) & 0x02)) { ask(can.vec); } else { unrequest(can.vec); }
}
static FILE *can_out; static struct timeval t0;
static void can_sent(int id, uint8_t *d, int len)
{
    struct timeval t; gettimeofday(&t, NULL);
    if (!can_out) { return; }
    fprintf(can_out, "%ld %x ", (long)((t.tv_sec - t0.tv_sec) * 1000 + (t.tv_usec - t0.tv_usec) / 1000), id);
    for (int i = 0; i < len && i < 8; i++) { fprintf(can_out, "%02x", d[i]); }
    fprintf(can_out, "\n"); fflush(can_out);
}
static void can_transfer(int f, int n)
{
    uint32_t cmsk = can_r16(f + 2);
    if (cmsk & 0x80) {                                     /* interface -> object */
        if (cmsk & 0x40) { can.msk2[n] = can_r16(f + 4); can.msk1[n] = can_r16(f + 6); }
        if (cmsk & 0x20) { can.arb2[n] = can_r16(f + 8); can.arb1[n] = can_r16(f + 10); }
        if (cmsk & 0x10) { can.mctr[n] = can_r16(f + 12); }
        if (cmsk & 0x02) { for (int i = 0; i < 4; i++) { can.data[n][i] = raw8(can.base + f + 0x10 + i); } }
        if (cmsk & 0x01) { for (int i = 4; i < 8; i++) { can.data[n][i] = raw8(can.base + f + 0x10 + i); } }
        if (cmsk & 0x04) { can.mctr[n] |= 0x0100; }
        if ((can.mctr[n] & 0x0100) && (can.arb2[n] & 0xA000) == 0xA000) {     /* a transmit request on a valid transmit object: sent at once */
            if (can_watch == 0xFFF && can_watch_n > 0) { can_watch_n--; printf("can send id %03X pc %06X rp %06X tick %llu\n", (can.arb2[n] >> 2) & 0x7FF, cpu.pc, cpu.rp, (unsigned long long)now); }
            can_sent((can.arb2[n] >> 2) & 0x7FF, can.data[n], can.mctr[n] & 15);
            can.txcount++; can.mctr[n] &= ~0x0100; if (can.mctr[n] & 0x0800) { can.mctr[n] |= 0x2000; }
            can_w16(2, (can_r16(2) & ~7u) | 0x08);
        }
    } else {                                               /* object -> interface */
        can.ifreads++;
        if (can_watch && ((can.arb2[n] >> 2) & 0x7FF) == can_watch && can_watch_n > 0) { can_watch_n--; printf("can read id %03X object %d pc %06X rp %06X tick %llu data", can_watch, n, cpu.pc, cpu.rp, (unsigned long long)now); for (int q = 0; q < 8; q++) { printf(" %02X", can.data[n][q]); } printf("\n"); }
        if (cmsk & 0x40) { can_w16(f + 4, can.msk2[n]); can_w16(f + 6, can.msk1[n]); }
        if (cmsk & 0x20) { can_w16(f + 8, can.arb2[n]); can_w16(f + 10, can.arb1[n]); }
        if (cmsk & 0x10) { can_w16(f + 12, can.mctr[n]); }
        if (cmsk & 0x02) { for (int i = 0; i < 4; i++) { put8(can.base + f + 0x10 + i, can.data[n][i]); } }
        if (cmsk & 0x01) { for (int i = 4; i < 8; i++) { put8(can.base + f + 0x10 + i, can.data[n][i]); } }
        if (cmsk & 0x08) { can.mctr[n] &= ~0x2000; }
        if (cmsk & 0x04) { can.mctr[n] &= ~0x8000; }
    }
    can_update();
}
static void can_receive(int id, const uint8_t *d, int len)
{
    for (int n = 1; n <= 32; n++) {
        int oid, mask;
        if ((can.arb2[n] & 0xE000) != 0x8000) { continue; }
        oid = (can.arb2[n] >> 2) & 0x7FF; mask = (can.mctr[n] & 0x1000) ? (can.msk2[n] >> 2) & 0x7FF : 0x7FF;
        if ((id & mask) != (oid & mask)) { continue; }
        if (can.mctr[n] & 0x8000) { can.rxlost++; }
        for (int i = 0; i < 8; i++) { can.data[n][i] = i < len ? d[i] : 0; }
        if (can.mctr[n] & 0x1000) { can.arb2[n] = (can.arb2[n] & 0xE003) | (id << 2); }
        can.mctr[n] = (can.mctr[n] & ~0x000F) | len | 0x8000 | ((can.mctr[n] & 0x0400) ? 0x2000 : 0);
        can_w16(2, (can_r16(2) & ~7u) | 0x10);
        can.rx++; can_update(); return;
    }
    can.rxnoobj++;
}

/* ---------- live CAN input (HUD_CAN_LIVE) ---------- */
static struct { FILE *in; long pos; char part[256]; int plen; uint64_t gap, next, taken; } live;
static int live_poll(int *id, uint8_t *d)
{
    char line[256]; struct stat sb;
    if (!live.in || now < live.next) { return -1; }
    if (fstat(fileno(live.in), &sb) || sb.st_size <= live.pos) { return -1; }
    fseek(live.in, live.pos, SEEK_SET);
    while (fgets(line, sizeof line, live.in)) {
        char *h; unsigned v; int n = 0;
        if (!strchr(line, '\n')) { break; }                 /* a line without its end waits */
        live.pos = ftell(live.in);
        if ((h = strchr(line, '#'))) { *h = 0; }
        if (sscanf(line, "%x", &v) != 1) { continue; }
        *id = v; h = line; while (*h == ' ' || *h == '\t') { h++; } while (*h && *h != ' ' && *h != '\t') { h++; } while (*h == ' ' || *h == '\t') { h++; }
        for (; n < 8 && h[0] && h[1] && h[0] != '\n' && h[0] != '\r'; n++, h += 2) { unsigned b; if (sscanf(h, "%2x", &b) != 1) { break; } d[n] = b; }
        live.next = now + live.gap; live.taken++; return n;
    }
    clearerr(live.in); return -1;
}

/* ---------- the CAN schedule (HUD_CAN, HUD_CAN_FILE) ---------- */
typedef struct { int id, len, alive, key, cnt; uint8_t d[8]; uint64_t per, next; } Sched;
static Sched *sch; static int nsch; static uint8_t crct[256];

/* ---------- SPI memories ---------- */
typedef struct { uint8_t *mem; int sel, wen, cmd, n, ab; uint32_t addr; uint8_t id[3]; } SpiDev;
typedef struct { SpiDev dev; uint32_t base, cs, mask; int rdr, rdrf, vec, fifo, thr, fn, fr; uint8_t fb[64]; uint64_t bytes; } SpiChan;      /* fifo: receive FIFO of the MB91460 USART (count in base+6, threshold in the high nibble of base+7), HUD_SPI 8th field 'f' */
static int spi_sr = -1; static SpiChan spi[4]; static int nspi, spi_eeprom, spi_dirty, spi_tx, spi_txint, spi_notxint, spi_exact;      /* HUD_SPI_EXACT=1: the registers of the HUD_SPI channels are modelled (no polling heuristic, status error bits 7..5 read 0) */      /* HUD_SPI_TX=1: bus-idle flag (ECCR bit 1) of the serial channel, for drivers that send by transmit interrupt */
static void spi_select(SpiDev *s, int on)
{
    if (on == s->sel) { return; }
    s->sel = on;
    if (!on && spi_eeprom && (s->cmd == 0x02 || s->cmd == 0x01)) { s->wen = 0; }
    s->cmd = -1; s->n = 0;
}
static int spilog_on, spilog_left = 20000; static uint64_t spilog_now;    /* developer: HUD_SPILOG=1 prints every serial-memory byte */
static int spi_xfer_in(SpiDev *s, int out);
static int spi_xfer(SpiDev *s, int out)
{
    int r = spi_xfer_in(s, out);
    if (spilog_on && spilog_left > 0) { spilog_left--; printf("spi tick %llu sel %d out %02X in %02X\n", (unsigned long long)now, s->sel, out & 0xFF, r & 0xFF); }
    return r;
}
static int spi_xfer_in(SpiDev *s, int out)
{
    if (!s->sel) { return 0xFF; }
    if (s->cmd < 0) {
        s->cmd = out; s->n = 0; s->addr = 0;
        if (out == 0x06) { s->wen = 1; } if (out == 0x04) { s->wen = 0; } if (out == 0xC7 && s->wen) { memset(s->mem, 0xFF, 1 << 24); }
        return 0xFF;
    }
    s->n++;
    switch (s->cmd) {
    case 0x05: return spi_sr >= 0 ? spi_sr : (s->wen ? 0x02 : 0x00);
    case 0x9F: return s->id[s->n - 1 < 2 ? s->n - 1 : 2];
    case 0x03: case 0x0B: case 0x02: case 0x20: case 0xD8:
        if (s->n <= s->ab) {
            s->addr = (s->addr << 8) | out;
            if (s->n == s->ab && s->wen && (s->cmd == 0x20 || s->cmd == 0xD8)) { uint32_t z = s->cmd == 0x20 ? 0x1000 : 0x10000; memset(s->mem + (s->addr & ~(z - 1) & 0xFFFFFF), 0xFF, z); }
            return 0xFF;
        }
        if (s->cmd == 0x0B && s->n == s->ab + 1) { return 0xFF; }
        if (s->cmd == 0x02) { if (s->wen) { if (spi_eeprom) { s->mem[s->addr & 0xFFFFFF] = out; } else { s->mem[s->addr & 0xFFFFFF] &= out; } } s->addr++; return 0xFF; }
        return s->mem[s->addr++ & 0xFFFFFF];
    default: return 0xFF;
    }
}
static int spi_reg(uint32_t a) { for (int i = 0; i < nspi; i++) { if (a >= spi[i].base && a < spi[i].base + 8) { return 1; } } return 0; }
static void spi_flags(void)
{
    for (int i = 0; i < nspi; i++) {
        SpiChan *c = &spi[i]; uint32_t ssr = raw8(c->base + 2), want = (ssr & (spi_exact ? ~0xF8u : ~0x18u)) | 0x08 | (c->rdrf ? 0x10 : 0); int icr;
        if (want != ssr) { put8(c->base + 2, want); }
        if (spi_tx) { *byte_at(c->base + 5) |= 0x03; }                                      /* ECCR bit 0 (TBI, transmit bus idle) and bit 1 (RBI, receive bus idle): read only; the data is shifted out at once. (BTSTL / BANDL take a MASK, not a bit number) */
        icr = icr_of(c->vec);
        if (c->rdrf && (ssr & 0x02) && icr != 0x1F) { request(c->vec, icr); } else { unrequest(c->vec); }
        icr = icr_of(c->vec + 1);                                            /* transmit interrupt: the data register is always empty again, so TIE alone raises it (HUD_SPI_TX or HUD_SPI_TXINT; not with HUD_SPI_NOTXINT) */
        if ((spi_tx || spi_txint) && !spi_notxint && (ssr & 0x01) && icr != 0x1F) { request(c->vec + 1, icr); } else { unrequest(c->vec + 1); }
    }
}

/* ---------- Microwire EEPROM (93C46/56/66/76/86 class), HUD_EE_PORT ----------
 * After the data sheets of the 93Cxx family (Microchip 93C46/56/66/86): the chip has CS (high = selected), CLK, DI and DO. A command is a start bit (DI = 1 at a clock
 * rising edge with CS high), two opcode bits and the address bits; READ (10) answers a dummy 0 and then the word at the address, most significant bit first, and goes
 * on with the next address while the clock runs; WRITE (01) takes one word, ERASE (11) sets a word to all ones; opcode 00 with the two top address bits: 11 EWEN
 * (write enable), 00 EWDS (write disable), 10 ERAL, 01 WRAL. A write or erase starts its self-timed cycle when CS falls after the last bit: with CS high again DO is
 * 0 while the cycle runs (busy) and 1 when it has ended (ready); with CS low DO is high impedance (read as 1 here). The words are written to the file HUD_EEPROM after
 * each completed write (big-endian 16-bit words, or bytes with HUD_EE_WBITS=8); blank is all ones. The chip is on a port register (HUD_EE_PORT=<address hex>):
 * bit 0 CS, bit 1 CLK, bit 2 DI, bit 3 DO (the pin level read back). */
static struct { int on; uint32_t port; int abits, wbits; uint32_t *mem; uint32_t size; const char *file;
                int cs, clk, started, reading, wen, op, nbits, dinbits, dout; uint32_t bits, addr, outpos, din; uint64_t busy_until; int pending_write;
                uint64_t reads, writes, erases, cmds; int log; } ee;
static void ee_save(void)
{
    FILE *g; uint32_t i;
    if (!ee.file || !(g = fopen(ee.file, "wb"))) { return; }
    for (i = 0; i < ee.size; i++) { if (ee.wbits == 16) { fputc(ee.mem[i] >> 8, g); } fputc(ee.mem[i] & 0xFF, g); }
    fclose(g);
}
static void ee_rising(int di)
{
    uint32_t wmask = (1u << ee.wbits) - 1;
    if (ee.reading) { uint32_t a = (ee.addr + ee.outpos / ee.wbits) & (ee.size - 1); ee.dout = (ee.mem[a] >> (ee.wbits - 1 - ee.outpos % ee.wbits)) & 1; ee.outpos++; return; }
    if (ee.op == 1) {
        ee.din = (ee.din << 1) | di;
        if (++ee.dinbits == ee.wbits) { if (ee.log) { fprintf(stderr, "ee %llu: write %03x = %04x%s pc %06X rp %06X\n", (unsigned long long)now, ee.addr, ee.din & wmask, ee.wen ? "" : " (not enabled)", cpu.pc, cpu.rp); } if (ee.wen) { ee.mem[ee.addr] = ee.din & wmask; ee.pending_write = 1; } ee.writes++; ee.op = -1; ee.started = 0; ee.nbits = 0; ee.bits = 0; }
        return;
    }
    if (!ee.started) { if (di) { ee.started = 1; } return; }
    ee.bits = (ee.bits << 1) | di;
    if (++ee.nbits < 2 + ee.abits) { return; }
    ee.op = ee.bits >> ee.abits; ee.addr = ee.bits & ((1u << ee.abits) - 1); ee.cmds++;
    if (ee.log && ee.op != 1) { fprintf(stderr, "ee %llu: op %d addr %03x wen %d pc %06X rp %06X\n", (unsigned long long)now, ee.op, ee.addr, ee.wen, cpu.pc, cpu.rp); }
    if (ee.op == 2) { ee.reading = 1; ee.outpos = 0; ee.dout = 0; ee.reads++; }
    else if (ee.op == 1) { ee.din = 0; ee.dinbits = 0; }
    else if (ee.op == 3) { if (ee.wen) { ee.mem[ee.addr] = wmask; ee.pending_write = 1; } ee.erases++; }
    else {
        int sub = ee.addr >> (ee.abits - 2);
        if (sub == 3) { ee.wen = 1; } else if (sub == 0) { ee.wen = 0; }
        else if (sub == 2) { if (ee.wen) { for (uint32_t i = 0; i < ee.size; i++) { ee.mem[i] = wmask; } ee.pending_write = 1; } }
        else if (ee.wen) { for (uint32_t i = 0; i < ee.size; i++) { ee.mem[i] = 0; } ee.pending_write = 1; }      /* WRAL: the word that follows (not modelled further) */
    }
    if (ee.op != 1 && ee.op != 2) { ee.started = 0; ee.nbits = 0; ee.bits = 0; }
}
static void ee_write(uint32_t v)
{
    int ncs = v & 1, nclk = (v >> 1) & 1, di = (v >> 2) & 1;
    if (!ncs) {
        if (ee.cs && ee.pending_write) { ee.pending_write = 0; ee.busy_until = now + envu("HUD_EE_BUSY", 80000); ee_save(); }      /* the self-timed cycle starts at CS falling (about 5 ms) */
        ee.cs = 0; ee.clk = nclk; ee.reading = 0; ee.dout = 1; return;
    }
    if (!ee.cs) { ee.cs = 1; ee.started = 0; ee.reading = 0; ee.bits = ee.nbits = 0; ee.op = -1; ee.dinbits = 0; ee.dout = now < ee.busy_until ? 0 : 1; }
    if (nclk && !ee.clk) { ee_rising(di); }
    ee.clk = nclk;
}

/* ---------- the A/D converter (HUD_ADC=<hex value>[,<channel>=<hex>...]) and the output log (HUD_OUT=<file>, HUD_OUT_RANGES=<lo>-<hi>,... in hex) ----------
 * ADCS1 0x1A4: STRT (bit 1) starts a conversion, INT (bit 6) is its end, INTE (bit 5) enables the end interrupt (vector 134); ADCR 0x1A6/0x1A7 the 10-bit result,
 * the channel in the byte at 0x1AA (as the firmware uses them; the MB91460 hardware manual's chapter on the A/D converter).  The output log records every change of a
 * byte in the listed ranges as a line "<ms> <address hex> <value hex>", ms of the unit's own time (ticks / HUD_TICKS_MS, default 16000: a 16 MHz bus clock). */
static int adc_on, adc_val[32]; static int adc_def = 0x200, adc_vec = 134; static uint32_t adc_base = 0x1A4; static int64_t adc_due = -1; static uint64_t adc_count[32];      /* HUD_ADC_BASE (ADCS; the FR81S class has it at A4), HUD_ADC_VEC (-1: no end interrupt) */
static void adc_done(void)
{
    int ch = raw8(adc_base + 6) & 0x1F, v = adc_val[ch] >= 0 ? adc_val[ch] : adc_def, cs = raw8(adc_base);
    adc_count[ch]++;
    put8(adc_base + 2, (v >> 8) & 3); put8(adc_base + 3, v & 0xFF); put8(adc_base, (cs & ~0x82) | 0x40);
    if ((cs & 0x20) && adc_vec >= 0) { ask(adc_vec); }
}
static FILE *outlog; static struct { uint32_t lo, hi; } outr[16]; static int nout; static uint64_t ticks_ms = 16000; static uint16_t *outlast;
static void out_note(uint32_t a, uint32_t v)
{
    for (int i = 0; i < nout; i++) {
        if (a >= outr[i].lo && a <= outr[i].hi) {
            if (outlast[a & 0xFFFFFF] != (uint16_t)((v & 0xFF) | 0x100)) { outlast[a & 0xFFFFFF] = (v & 0xFF) | 0x100; fprintf(outlog, "%llu %x %02x\n", (unsigned long long)(now / ticks_ms), a, v & 0xFF); fflush(outlog); }
            return;
        }
    }
}

/* ---------- the link to the other processor (HUD_LINK, HUD_LINK_SOCK, HUD_DMA) ---------- */
static int link_tx = -1, link_rx = -1, link_txv, link_rxv, link_avail, dma_vec = -1;
static uint8_t *ltx; static uint32_t ltx_n, ltx_cap, ltx_sent; static uint64_t link_sent, link_taken, dma_blocks;
static uint8_t *lin; static uint32_t lin_r, lin_w, lin_cap = 1 << 20;            /* bytes that came from the other side */
static void ltx_put(uint8_t v) { if (ltx_n == ltx_cap) { ltx_cap = ltx_cap ? ltx_cap * 2 : 65536; ltx = realloc(ltx, ltx_cap); } ltx[ltx_n++] = v; }
static uint32_t lin_count(void) { return lin_w - lin_r; }
static volatile sig_atomic_t term_req;                                               /* SIGTERM: the run ends with its summary (and the HUD_DUMP) instead of being killed */
static void on_term(int sig) { (void)sig; term_req = 1; }
static FILE *lin_log;                                                              /* HUD_LINK_INLOG=<file>: every byte that came from the other side (developer) */
static void lin_put(uint8_t v) { if (lin_log) { fputc(v, lin_log); } if (lin_w - lin_r < lin_cap) { lin[lin_w++ & (lin_cap - 1)] = v; } }
static int lin_peek(uint32_t i) { return lin[(lin_r + i) & (lin_cap - 1)]; }
static int lin_get(void) { return lin_r == lin_w ? -1 : lin[lin_r++ & (lin_cap - 1)]; }
static int sock_port = -1, sock_fd = -1; static uint64_t sock_from, sock_per; static int64_t sock_ms = -1, peer_ms = -1;
static int full(int fd, void *b, size_t n, int wr)
{
    uint8_t *p = b;
    while (n) { ssize_t k = wr ? write(fd, p, n) : read(fd, p, n); if (k <= 0) { if (k < 0 && errno == EINTR) { if (term_req) { return -1; } continue; } return -1; } p += k; n -= k; }
    return 0;
}
static int listen_on(int port, const char *what)
{
    int s = socket(AF_INET, SOCK_STREAM, 0), one = 1, c; struct sockaddr_in a = { .sin_family = AF_INET, .sin_port = htons(port), .sin_addr.s_addr = htonl(INADDR_LOOPBACK) };
    setsockopt(s, SOL_SOCKET, SO_REUSEADDR, &one, sizeof one);
    if (bind(s, (struct sockaddr *)&a, sizeof a) || listen(s, 1)) { fprintf(stderr, "%s: cannot listen on port %d\n", what, port); close(s); return -1; }
    fprintf(stderr, "%s: waiting for the other runner on port %d at tick %llu\n", what, port, (unsigned long long)now);
    c = accept(s, NULL, NULL); close(s); setsockopt(c, IPPROTO_TCP, TCP_NODELAY, &one, sizeof one); return c;
}
static void link_sync(void)
{
    int64_t ms; uint8_t h[5];
    if (sock_port < 0 || now < sock_from) { return; }
    if (sock_fd < 0) { sock_fd = listen_on(sock_port, "link"); if (sock_fd < 0) { sock_port = -1; return; } }
    ms = (int64_t)((now - sock_from) / sock_per); if (ms == sock_ms) { return; } sock_ms = ms;
    if (ltx_n > ltx_sent) {
        uint32_t n = ltx_n - ltx_sent; h[0] = 'D'; h[1] = n >> 8; h[2] = n;
        if (full(sock_fd, h, 3, 1) || full(sock_fd, ltx + ltx_sent, n, 1)) { goto gone; } ltx_sent = ltx_n;
    }
    h[0] = 'T'; h[1] = ms >> 24; h[2] = ms >> 16; h[3] = ms >> 8; h[4] = ms; if (full(sock_fd, h, 5, 1)) { goto gone; }
    while (peer_ms < ms) {
        uint8_t t, b[4]; uint8_t buf[65536]; uint32_t n;
        if (full(sock_fd, &t, 1, 0)) { goto gone; }
        if (t == 'T') { if (full(sock_fd, b, 4, 0)) { goto gone; } peer_ms = (int64_t)(int32_t)(b[0] << 24 | b[1] << 16 | b[2] << 8 | b[3]); }
        else { if (full(sock_fd, b, 2, 0)) { goto gone; } n = b[0] << 8 | b[1]; if (full(sock_fd, buf, n, 0)) { goto gone; } for (uint32_t i = 0; i < n; i++) { lin_put(buf[i]); } }
    }
    return;
gone:
    fprintf(stderr, "link: the other runner is gone (%s)\n", strerror(errno)); close(sock_fd); sock_fd = -1; sock_port = -1;
}
static void link_poll(void)
{
    uint32_t ssr;
    link_sync();
    if (raw8(link_tx + 2) & 0x01) { ask(link_txv); } else { unrequest(link_txv); }
    if (link_avail == 0 && lin_count()) { link_avail = lin_count() < 16 ? lin_count() : 16; put8(link_rx + 6, link_avail); }
    ssr = raw8(link_rx + 2);
    if (link_avail > 0) { if (!(ssr & 0x10)) { put8(link_rx + 2, ssr | 0x10); } if (ssr & 0x02) { ask(link_rxv); } }
    else { if (ssr & 0x10) { put8(link_rx + 2, ssr & ~0x10u); } unrequest(link_rxv); }
}
static int64_t tmo_at[2] = {-1, -1};
static void dma_poll(void)
{
    int any = 0;
    link_sync();
    if (!(raw8(0x240) & 0x80)) { return; }
    for (int c = 0; c < 5; c++) { any |= (raw32(0x204 + 8 * c) & 0x30000) != 0; } if (!any) { unrequest(dma_vec); }
    for (int p = 0; p < 2; p++) {
        if (tmo_at[p] >= 0 && (int64_t)now >= tmo_at[p]) { int tv = 36 + p; uint32_t csr = 0x1B7 + 8 * (tv - 32); tmo_at[p] = -1; put8(csr, raw8(csr) | 0x04); ask(tv); }
    }
    for (int tv = 36; tv <= 37; tv++) { if (!(raw8(0x1B7 + 8 * (tv - 32)) & 0x04)) { unrequest(tv); } }
    for (int c = 0; c < 5; c++) {
        uint32_t ca = raw32(0x200 + 8 * c), cb = raw32(0x204 + 8 * c), sa, da, dtc, n = 0; int to_port, from_port;
        if (!(ca & 0x80000000u)) { continue; }
        sa = raw32(0x1000 + 8 * c); da = raw32(0x1004 + 8 * c); dtc = ca & 0xFFFF; if (!dtc) { dtc = 0x10000; }
        to_port = da < 0x100 && (da & 7) == 3; from_port = sa < 0x100 && (sa & 7) == 3;
        if (to_port) {
            int port = (int)da == link_tx + 3 ? 0 : (int)da == link_rx + 3 ? 1 : -1; n = dtc;
            if (port >= 0) { ltx_put(port); ltx_put(n); }
            for (uint32_t i = 0; i < n; i++) { uint32_t v = raw8(sa + i); if (port >= 0) { link_sent++; ltx_put(v); } }
            sa += n;
        } else if (from_port) {
            int port = (int)sa == link_tx + 3 ? 0 : (int)sa == link_rx + 3 ? 1 : -1; uint32_t len;
            if (port < 0 || lin_count() < 2 || lin_peek(0) != port || lin_count() < 2 + (uint32_t)lin_peek(1)) { continue; }
            len = lin_peek(1); n = dtc < len ? dtc : len; lin_get(); lin_get();
            for (uint32_t i = 0; i < len; i++) { int v = lin_get(); if (i < n) { put8(da + i, v); link_taken++; } }
            tmo_at[port] = now + 100000; da += n;
        } else { continue; }
        dtc -= n; put32(0x1000 + 8 * c, sa); put32(0x1004 + 8 * c, da);
        if (dtc > 0) { put32(0x200 + 8 * c, (ca & 0xFFFF0000u) | (dtc & 0xFFFF)); continue; }
        put32(0x200 + 8 * c, ca & 0x7FFF0000u); put32(0x204 + 8 * c, (cb & ~0x70000u) | 0x30000u); dma_blocks++;
        if (cb & 0x80000) { ask(dma_vec); }
    }
}

/* ---------- the BMW 6WB's link (HUD_IPC) with its select pin (HUD_PIN) ---------- */
static int pin_port = -1, pin_bit, pin_vec, pin_level, pin_exact; static uint64_t pin_per, pin_from; static int64_t pin_next = -1; static uint64_t pin_changes;
static int ipc_port = -1, ipc_fd = -1, ipc_srq; static uint64_t ipc_from, ipc_per; static int64_t ipc_ms = -1, ipc_peer = -1, ipc_lag;
static uint8_t ipc_tx[4096]; static uint32_t ipc_txn; static uint8_t *ipc_q; static uint32_t ipc_qn, ipc_qcap; static uint8_t ipc_rx[65536]; static uint32_t ipc_rr, ipc_rw;
static uint64_t ipc_out_blocks, ipc_in_blocks, ipc_sel;
static void ipcq(uint8_t v) { if (ipc_qn == ipc_qcap) { ipc_qcap = ipc_qcap ? ipc_qcap * 2 : 4096; ipc_q = realloc(ipc_q, ipc_qcap); } ipc_q[ipc_qn++] = v; }
static void pin_set(int level)
{
    uint32_t v = raw8(pin_port), eirr = pin_vec < 24 ? 0x30 : 0x34;
    pin_level = level; pin_changes++; put8(pin_port, level ? v | (1u << pin_bit) : v & ~(1u << pin_bit));
    put8(eirr, raw8(eirr) | (1u << ((pin_vec - 16) & 7))); ask(pin_vec);
}
static void ipc_store(uint32_t a, uint32_t v)
{
    if (a == 0x6B && ipc_txn < sizeof ipc_tx) { ipc_tx[ipc_txn++] = v; }
    if (a == 0x17) {
        int lv = (v & 0x20) != 0;
        if (lv != ipc_srq) {
            ipc_srq = lv;
            if (ipc_txn) { ipcq('D'); ipcq(ipc_txn >> 8); ipcq(ipc_txn); for (uint32_t i = 0; i < ipc_txn; i++) { ipcq(ipc_tx[i]); } ipc_txn = 0; ipc_out_blocks++; }
            ipcq('L'); ipcq(lv);
        }
    }
}
static void ipc_poll(void)
{
    uint32_t ssr; int64_t ms;
    if (now < ipc_from) { return; }
    if (ipc_fd < 0) { ipc_fd = listen_on(ipc_port, "ipc"); if (ipc_fd < 0) { ipc_port = -1; return; } ipc_qn = 0; ipcq('L'); ipcq(ipc_srq); }
    put8(0x6E, ipc_rw - ipc_rr < 16 ? ipc_rw - ipc_rr : 16); ssr = raw8(0x6A); put8(0x6A, ipc_rw == ipc_rr ? ssr & ~0x10u : ssr | 0x10);
    if (ipc_rw != ipc_rr && (ssr & 0x02)) { ask(68); } else { unrequest(68); }
    { uint32_t eirr = pin_vec < 24 ? 0x30 : 0x34; if (pin_port >= 0 && !(raw8(eirr) & (1u << ((pin_vec - 16) & 7)))) { unrequest(pin_vec); } }
    ms = (int64_t)((now - ipc_from) / ipc_per); if (ms == ipc_ms) { return; } ipc_ms = ms;
    if (ipc_txn) { ipcq('D'); ipcq(ipc_txn >> 8); ipcq(ipc_txn); for (uint32_t i = 0; i < ipc_txn; i++) { ipcq(ipc_tx[i]); } ipc_txn = 0; ipc_out_blocks++; }
    ipcq('T'); ipcq(ms >> 24); ipcq(ms >> 16); ipcq(ms >> 8); ipcq(ms);
    if (full(ipc_fd, ipc_q, ipc_qn, 1)) { goto gone; } ipc_qn = 0;
    while (ipc_peer < ms - ipc_lag) {
        uint8_t t, b[4], buf[65536]; uint32_t n;
        if (full(ipc_fd, &t, 1, 0)) { goto gone; }
        if (t == 'T') { if (full(ipc_fd, b, 4, 0)) { goto gone; } ipc_peer = (int64_t)(int32_t)(b[0] << 24 | b[1] << 16 | b[2] << 8 | b[3]); }
        else if (t == 'L') { if (full(ipc_fd, b, 1, 0)) { goto gone; } ipc_sel++; pin_set(b[0] != 0); }
        else { if (full(ipc_fd, b, 2, 0)) { goto gone; } n = b[0] << 8 | b[1]; if (full(ipc_fd, buf, n, 0)) { goto gone; } ipc_in_blocks++; for (uint32_t i = 0; i < n; i++) { ipc_rx[ipc_rw++ & 0xFFFF] = buf[i]; } }
    }
    return;
gone:
    fprintf(stderr, "ipc: the other runner is gone (%s)\n", strerror(errno)); close(ipc_fd); ipc_fd = -1; ipc_port = -1;
}
static void pin_poll(void)
{
    uint32_t eirr;
    if (now < pin_from) { return; }
    if (pin_next < 0) { pin_next = now + pin_per; }
    if ((int64_t)now >= pin_next) { pin_next = now + pin_per; pin_set(!pin_level); }
    eirr = pin_vec < 24 ? 0x30 : 0x34; if (!(raw8(eirr) & (1u << ((pin_vec - 16) & 7)))) { unrequest(pin_vec); }
}

/* ---------- free-running timer (HUD_FRT), reload counters, bit search, delayed interrupt ---------- */
static int frt_addr = -1, frt_vec; static uint64_t frt_per = 16, frt_wraps;
static void frt_poll(void)
{
    uint64_t w = now / frt_per >> 16; uint32_t csr = frt_addr + 3, v = raw8(csr);
    if (w != frt_wraps) { frt_wraps = w; put8(csr, v | 0x40); ask(frt_vec); }
    else if (!(v & 0x40)) { unrequest(frt_vec); }
}
static uint32_t bgr[4]; static int bsd_pending = -1, bsd_stale; static uint64_t delayed;
static uint32_t lr32(uint32_t a) { uint32_t b0, b1, b2, b3; if (!is_io(NULL, a)) { return raw32(a); } b0 = io_read8(a); b1 = io_read8(a + 1); b2 = io_read8(a + 2); b3 = io_read8(a + 3); return b0 << 24 | b1 << 16 | b2 << 8 | b3; }
static void bit_search(void)
{
    uint32_t reg = bsd_pending & ~3u, v = lr32(reg), r = 32;
    bsd_pending = -1;
    if (reg == 0x3F0) { v = ~v; }
    if (reg == 0x3F8) { uint32_t top = lr32(reg) >> 31; for (int i = 1; i < 32; i++) { if (((lr32(reg) >> (31 - i)) & 1) != top) { r = i; break; } } }
    else if (v) { r = __builtin_clz(v); }
    put32(0x3FC, r);
}

/* ---------- register reads and writes (HudRun's I/O listener, byte by byte) ---------- */
static uint32_t ext_lo = 0xFFFFFFFF, ext_hi;      /* external memory loaded by HUD_EXT: contents, not status registers */
static int u72_log; static uint32_t u72_res, u72_hi = 0xFFFFFFFFu;
/* The bus bridge of the JCI basic cluster: a 32-bit address space behind the 0x7200 unit, kept as bytes in 4K pages with a written-mask (unwritten bytes read the default:
   erased 0xFF from 0xA0000 up (storage), else HUD_U72_RES); words are stored big-endian (unverified). */
typedef struct U72Page { uint32_t pn; uint8_t b[4096], w[4096]; struct U72Page *next; } U72Page;
static U72Page *u72_pg[256];
static U72Page *u72_page(uint32_t ad, int make)
{
    uint32_t pn = ad >> 12; U72Page *p;
    for (p = u72_pg[pn & 255]; p; p = p->next) { if (p->pn == pn) { return p; } }
    if (!make) { return NULL; }
    p = calloc(1, sizeof *p); p->pn = pn; p->next = u72_pg[pn & 255]; u72_pg[pn & 255] = p; return p;
}
static uint32_t u72_get(uint32_t ad, int n)
{
    uint32_t d = ad >= 0xA0000 ? u72_hi : u72_res, v = 0;
    for (int i = 0; i < n; i++) {
        uint32_t x = ad + i; U72Page *p = u72_page(x, 0); uint32_t by = (d >> (8 * (n - 1 - i))) & 0xFF;
        if (p && p->w[x & 0xFFF]) { by = p->b[x & 0xFFF]; }
        v = v << 8 | by;
    }
    return v;
}
static void u72_set(uint32_t ad, uint32_t v, int n)
{
    for (int i = 0; i < n; i++) { uint32_t x = ad + i; U72Page *p = u72_page(x, 1); p->b[x & 0xFFF] = (uint8_t)(v >> (8 * (n - 1 - i))); p->w[x & 0xFFF] = 1; }
}
/* events coming back from the device: a FIFO of messages {word at 0x72F8 = id << 16 | controller << 8, data at 0x72FC}; count at 0x72F2; vector 76 while not empty
   (the routine at 0xD1822 reads 72F8 / 72FC for each message; the head is dropped when the last byte of 72FC is read) */
static struct { uint32_t w, d; } u72_q[32]; static int u72_qn, u72_vec = 76; static uint64_t u72_evper, u72_evnext; static uint32_t u72_evw, u72_evd;
static void u72_head(void) { put32(0x72F8, u72_qn ? u72_q[0].w : 0); put32(0x72FC, u72_qn ? u72_q[0].d : 0); *byte_at(0x72F2) = (uint8_t)u72_qn; }
static void u72_push(uint32_t w, uint32_t d) { if (u72_qn < 32) { u72_q[u72_qn].w = w; u72_q[u72_qn].d = d; u72_qn++; } u72_head(); ask(u72_vec); if (u72_log > 0) { u72_log--; printf("u72 EVT %08X %08X tick %llu\n", w, d, (unsigned long long)now); } }
static void u72_pop(void) { if (u72_qn) { memmove(&u72_q[0], &u72_q[1], (u72_qn - 1) * sizeof u72_q[0]); u72_qn--; } u72_head(); if (!u72_qn) { unrequest(u72_vec); } }
static uint32_t u72_ac[16]; static int u72_nac;      /* HUD_U72_AUTOCLR=<a>,..: registers whose written value reads back as 0 (start bits that clear themselves) */
static int u72_irq, u72_vec2 = 80;   /* HUD_U72_IRQ=1: a finished job sets its bit (MSB = channel 0) in the pending word 0x7240 and raises vector 80 (the buffer / job-end interrupt, routine 0xCF7EE) */
static int u72_echo = -1;   /* HUD_U72_ECHO=<hex ram address>: a write of 4 to device word 0x2A05C (the firmware's block-read trigger) is answered by events 0x5F, 0x60, 0x61 carrying the three words the firmware expects at that RAM address (stand-in of the stored block) */
static void u72_push(uint32_t w, uint32_t d);
static void u72_go(uint32_t c)
{
    uint8_t *ctl = byte_at(0x7221 + 2 * c); uint32_t mode = raw8(0x7250 + 2 * c); if (!(*ctl & 0x90) && !(mode & 1)) { return; }
    int n = (mode & 8) ? 4 : (mode & 4) ? 2 : 1; uint32_t ad = raw32(0x7270 + 4 * c), v;
    if (mode & 1) { v = raw32(0x72B0 + 4 * c); int ac = 0; for (int i = 0; i < u72_nac; i++) { if (u72_ac[i] == ad) { ac = 1; } } u72_set(ad, ac ? 0 : v, n);
        if (u72_echo >= 0 && ad == 0x2A05C && v == 4) { for (int k = 0; k < 3; k++) { u72_push((0x5F + k) << 16, raw32(u72_echo + 4 * k)); } }
        if (u72_log > 0) { u72_log--; printf("u72 W %08X = %08X (width %d) tick %llu pc %06X\n", ad, v, n, (unsigned long long)now, cpu.pc); } }
    else { v = u72_get(ad, n); for (int k = 0; k < 4; k++) { *byte_at(0x72B0 + 4 * c + k) = (uint8_t)(v >> (24 - 8 * k)); }
        if (u72_log > 0) { u72_log--; printf("u72 R %08X -> %08X (width %d) tick %llu pc %06X\n", ad, v, n, (unsigned long long)now, cpu.pc); } }
    *ctl |= 1;
    if (u72_irq) { put32(0x7240, raw32(0x7240) | (0x80000000u >> c)); ask(u72_vec2); }
}
static int u72_b29;      /* HUD_U72_B29=1: bit 13 of the word at 0x7208 (bit 5 of the byte 0x720A) reads 1 (the event handler 0xD0964 acts on it) */
static int u72;          /* HUD_U72=1: the 16-channel job unit at 0x7200..0x73FF (docs/families/bmw-jci-basic.md): a job started by writing the channel number to 0x7200 is done at once */
static int modelled_no_streak(uint32_t a)
{
    if (a >= 0x148000 && a < 0x150000) { return 1; }                  /* the data flash (HUD_FILL / HUD_LOAD): contents, not a status register */
    return (u72 && a >= 0x7200 && a < 0x7400) || (adc_on && a >= adc_base && a < adc_base + 4) || (a >= 0x14D000 && a < 0x14E000) || (a >= ext_lo && a < ext_hi) || (spi_exact && spi_reg(a)) || (ipc_port >= 0 && a >= 0x68 && a < 0x70) || (dma_vec >= 0 && ((a >= 0x200 && a < 0x248) || (a >= 0x1000 && a < 0x1028) || (a >= 0x70 && a < 0x80)));
}
/* developer: HUD_IOFIRST=<max lines> logs the first access of each I/O byte (pc, read or write, value) */
/* HUD_IOWATCH=<hex address>[,...] logs every access of those bytes (at most 400 lines) */
static int iolog_max; static uint8_t iolog_seen[2][0x10000]; static uint32_t iow_a[16]; static int niow, iow_left = 400; static uint64_t iow_from;
static void iolog(uint32_t a, int w, uint32_t v)
{
    for (int i = 0; i < niow; i++) { if (iow_a[i] == a && iow_left > 0 && now >= iow_from) { iow_left--; printf("w %c %05X = %02X  pc %06X rp %06X tick %llu\n", w ? 0x57 : 0x52, a, v & 0xFF, cpu.pc, cpu.rp, (unsigned long long)now); } }
    if (iolog_max > 0 && a < 0x10000 && !iolog_seen[w][a]) { iolog_seen[w][a] = 1; iolog_max--; printf("io %c %05X = %02X  pc %06X tick %llu\n", w ? 'W' : 'R', a, v & 0xFF, cpu.pc, (unsigned long long)now); }
}
/* HUD_PIN_IN=<addr>:<mask>:<value>[,...]: input pins of a port data register - a read gives the bits of the mask as the outside world holds them (hardware variant straps and the like) */
static struct { uint32_t a, mask, val; } pin_in[16]; static int npin_in;
static uint32_t io_read8(uint32_t a)
{
    if (u72 && a == 0x72FF) { u72_pop(); }
    if (u72_b29 && a == 0x720A) { return *byte_at(a) | 0x20; }
    uint32_t v = *byte_at(a), n = 0; Streak *s = NULL; int x = -1;
    for (int i = 0; i < npin_in; i++) { if (pin_in[i].a == a) { return (v & ~pin_in[i].mask) | (pin_in[i].val & pin_in[i].mask); } }
    if (extdev && a >= 0x80000000u && a < 0x80000008u) { return extdev_read(a - 0x80000000u); }
    iolog(a, 0, v);
    if (u72 && a == 0x72FF) { u72_pop(); }
    for (int i = 0; i < nsweep; i++) { if (sweep[i] == a) { Streak *q = streak(a); q->n++; return (q->n / 8) & 0xFF; } }   /* HUD_SWEEP: a polled status byte counts up while it is read, so every wait for a pattern ends */
    if (a >= 0x80 && a <= 0x87) { int c = (a - 0x80) >> 1; if (!(a & 1)) { bgr[c] = bgr[c] > 0x800 ? bgr[c] - 0x800 : 0; } return (a & 1) ? bgr[c] & 0xFF : (bgr[c] >> 8) & 0xFF; }
    if (frt_addr >= 0 && (a == (uint32_t)frt_addr || a == (uint32_t)frt_addr + 1)) { uint32_t cnt = (now / frt_per) & 0xFFFF; return a == (uint32_t)frt_addr ? cnt >> 8 : cnt & 0xFF; }
    if (ee.on && a == ee.port) { return (v & ~8u) | (ee.dout << 3); }
    if (!modelled_no_streak(a)) { s = streak(a); n = ++s->n; if (n == 3000 && !s->forced) { char m[160]; s->forced = 1; snprintf(m, sizeof m, "pc %06X polls %05X (value %02X): inverted from here", cpu.pc, a, v); event(m); } }
    if (link_rx >= 0 && dma_vec < 0 && a == (uint32_t)link_rx + 3) { int b = lin_get(); if (link_avail > 0) { link_avail--; link_taken++; put8(link_rx + 6, link_avail); } return b < 0 ? 0 : b; }
    if (ipc_port >= 0 && a == 0x6B) { return ipc_rr == ipc_rw ? 0 : ipc_rx[ipc_rr++ & 0xFFFF]; }
    for (int i = 0; i < nspi; i++) {
        if (a == spi[i].base + 3) {
            if (spi[i].fifo) { int b = spi[i].fn > 0 ? spi[i].fb[spi[i].fr++ & 63] : 0xFF; if (spi[i].fn > 0) { spi[i].fn--; } *byte_at(spi[i].base + 6) = (uint8_t)spi[i].fn; spi[i].rdrf = spi[i].fn >= (spi[i].thr ? spi[i].thr : 1); spi_dirty = 1; x = b; }
            else { spi[i].rdrf = 0; spi_dirty = 1; x = x < 0 ? spi[i].rdr : x & spi[i].rdr; }
        }
    }
    if (x >= 0) { return x & 0xFF; }
    return s && s->forced && (n / 3000) % 2 == 1 ? (~v) & 0xFF : v;
}
static void io_write8(uint32_t a, uint32_t v)
{
    if (dmac && a >= 0xC00 && a < 0xD00 && (a & 15) == 3) { *byte_at(a) = (uint8_t)v; dmac_run((a - 0xC00) >> 4); return; }
    if (extdev && a >= 0x80000000u && a < 0x80000008u) { extdev_write(a - 0x80000000u, v); return; }
    if (portlog && (a <= 0x1F || (a >= 0x13C && a < 0x154) || (a >= 0x200 && a < 0x230) || (a >= 0xC00 && a < 0xD00)) && portlog_n < 6000000) { portlog_n++; fprintf(portlog, "%llu %X %02X\n", (unsigned long long)now, a, v & 0xFF); }
    iolog(a, 1, v);
    *byte_at(a) = (uint8_t)v;
    if (u72 && a == 0x7200) { u72_go(v & 15); }
    if (u72_irq && a >= 0x7220 && a < 0x7240) { uint32_t c = (a - 0x7220) >> 1, p = raw32(0x7240) & ~(0x80000000u >> c); put32(0x7240, p); if (!p) { unrequest(u72_vec2); } }
    { Streak *s = streak(a); s->n = 0; }
    if (nout) { out_note(a, v); }
    if (ee.on && a == ee.port) { ee_write(v); }
    if (adc_on && a == adc_base && (v & 0x02) && adc_due < 0) { uint64_t tk = envu("HUD_ADC_TICKS", 400); if (tk) { adc_due = now + tk; } else { adc_done(); } }
    if (can.on && a >= can.base && a < can.base + 0x100 && !can.busy) { uint32_t o = a - can.base; if ((o == 0x11 || o == 0x41) && v >= 1 && v <= 32) { can_transfer(o - 0x11 + 0x10, v); } }
    if (a >= 0x3F0 && a <= 0x3FB) { bsd_pending = a; }
    if (a >= 0x80 && a <= 0x87) { int c = (a - 0x80) >> 1; bgr[c] = (a & 1) ? (bgr[c] & 0xFF00) | v : (bgr[c] & 0xFF) | (v << 8); }
    if (ipc_port >= 0 && (a == 0x6B || a == 0x17 || a == 0x6F)) { ipc_store(a, v); }
    if (link_tx >= 0 && a == (uint32_t)link_tx + 3) { link_sent++; ltx_put(v); }
    for (int i = 0; i < nspi; i++) {
        if (a == spi[i].cs) { spi_select(&spi[i].dev, (v & spi[i].mask) == 0); }
        if (a == spi[i].base + 3) { spi[i].rdr = spi_xfer(&spi[i].dev, v); spi[i].rdrf = 1; spi[i].bytes++; spi_dirty = 1; if (spi[i].fifo) { spi[i].fb[(spi[i].fr + spi[i].fn) & 63] = (uint8_t)spi[i].rdr; if (spi[i].fn < 16) { spi[i].fn++; } *byte_at(spi[i].base + 6) = (uint8_t)spi[i].fn; spi[i].rdrf = spi[i].fn >= (spi[i].thr ? spi[i].thr : 1); } if (spi_log > 0 && spi[i].dev.sel) { spi_log--; printf("spi%d out %02X in %02X pc %06X tick %llu\n", i, v & 0xFF, spi[i].rdr, cpu.pc, (unsigned long long)now); } }
        if (a == spi[i].base + 2) { spi_dirty = 1; }
        if (spi[i].fifo && a == spi[i].base + 7) { spi[i].thr = (v >> 4) & 15; spi[i].rdrf = spi[i].fn >= (spi[i].thr ? spi[i].thr : 1); spi_dirty = 1; }
    }
    if (pin_exact && pin_port >= 0 && a == (uint32_t)(pin_vec < 24 ? 0x30 : 0x34) && !(v & (1u << ((pin_vec - 16) & 7)))) { unrequest(pin_vec); }      /* HUD_PIN_EXACT: the request goes when the firmware clears the flag, not up to 256 ticks later (the handler would run twice) */
    if (srst_addr >= 0 && a == (uint32_t)srst_addr && (v & 1)) { srst_req = 1; }
    if (srstl_addr >= 0 && a == (uint32_t)srstl_addr && !(v & srstl_mask)) { srst_req = 1; }       /* HUD_SRST_LOW: a write with the bit clear (STCR bit 4 of the MB91460 family) is the reset request */
    if (a == (uint32_t)dicr_addr) { if (v & 1) { int icr = icr_of(63); if (icr != 0x1F && request(63, icr)) { delayed++; } } else { unrequest(63); } }
}
/* ---------- the DMA controller of the FR81S class (software-requested transfers only), HUD_DMAC=1 ----------
   Channel n at 0xC00 + 16 n: DCCR (32 bit), DCSR (16 bit, +4), DTCR (16 bit, +6), DSAR (+8), DDAR (+0xC). A write that makes DCCR.CE 1 with software request runs the whole
   transfer at once: DTC blocks of BLK + 1 items of TS size, addresses counted as SAC / DAC say; then CE is 0, DTC is 0 and DCSR.NC is 1. */
static void dmac_run(uint32_t ch)
{
    uint32_t b = 0xC00 + 16 * ch, cc = raw32(b), n = raw16(b + 6), src = raw32(b + 8), dst = raw32(b + 12);
    uint32_t sz = 1u << ((cc >> 4) & 3), blk = (cc & 15) + 1, sac = (cc >> 12) & 3, dac = (cc >> 8) & 3;
    if (!(cc & 0x80000000u) || ((cc >> 20) & 3) || ((cc >> 4) & 3) == 3) { return; }
    if (dmalog > 0) { dmalog--; printf("dma ch%u: %08X -> %08X, %u x %u items of %u bytes (sac %u dac %u) tick %llu pc %06X\n", ch, src, dst, n, blk, sz, sac, dac, (unsigned long long)now, cpu.pc); }
    if (dmasave) { char nm[300]; snprintf(nm, sizeof nm, "%s%d_%08X.bin", dmasave, dmasave_n++, dst); FILE *g = fopen(nm, "wb"); if (g) { for (uint32_t i = 0; i < n * blk * sz; i++) { fputc(raw8(src + i), g); } fclose(g); } }
    for (uint32_t i = 0; i < n * blk; i++) {
        uint32_t v = 0;
        for (uint32_t k = 0; k < sz; k++) { v = v << 8 | raw8(src + k); }
        for (uint32_t k = 0; k < sz; k++) { put8(dst + k, v >> (8 * (sz - 1 - k))); }
        if (sac == 0) { src += sz; } else if (sac == 1) { src -= sz; }
        if (dac == 0) { dst += sz; } else if (dac == 1) { dst -= sz; }
    }
    put8(b + 6, 0); put8(b + 7, 0);
    *byte_at(b) &= 0x7F;                                    /* CE cleared (raw: no re-trigger) */
    *byte_at(b + 4) = 0; *byte_at(b + 5) = 1;               /* DCSR: normal completion */
    *byte_at(b + 8) = src >> 24; *byte_at(b + 9) = src >> 16; *byte_at(b + 10) = src >> 8; *byte_at(b + 11) = src;
}
/* developer switch HUD_IOHIST=1: how often each register / external address is read and written (printed at the end) */
static int iohist_on; static uint32_t *ioh_r, *ioh_w, *ioh_rpc, *ioh_wpc;
#define IOH_IDX(a) ((a) < 0x10000 ? (a) : 0x10000 + ((((a) - 0x10000) >> 8) & 0xFFFF))
static int nwatch, watch_left = 3000; static uint32_t watch_a[16], watch_v[16], watch_every = 200;   /* developer: HUD_WATCH=<hex address>,... prints changes of the words (sampled every HUD_WATCH_EVERY ticks, default 200) */
static uint8_t *cov; static const char *cov_file;      /* developer: HUD_COVER_MAP=<file> writes the executed addresses (one byte per halfword from 0, 1 = executed) at the end (HUD_COVER: with the first tick) */
static int pcs_on; static uint32_t *pcs;
static int rdiff_on; static uint32_t rdiff_lo = 0x28000, rdiff_hi = 0x38000, rdiff_every = 200000; static uint8_t *rdiff_prev; static uint32_t *rdiff_cnt;
static void rdiff_poll(void)
{
    uint32_t n = rdiff_hi - rdiff_lo;
    for (uint32_t b = 0; b < n; b += 256) {
        if (memcmp(rdiff_prev + b, mem + rdiff_lo + b, 256)) { rdiff_cnt[b >> 8]++; memcpy(rdiff_prev + b, mem + rdiff_lo + b, 256); }
    }
}
static uint32_t iolog_lo, iolog_hi; static int iolog_left = 1000000;
static uint32_t cb_read(void *o, uint32_t a, int size)
{
    (void)o;
    if (extlog && a >= extlo && extlog_n < 200000) { extlog_n++; fprintf(extlog, "%llu R %08X %d pc %06X\n", (unsigned long long)now, a, size, cpu.pc); }
    if (iohist_on && is_io(NULL, a)) { ioh_r[IOH_IDX(a)]++; ioh_rpc[IOH_IDX(a)] = cpu.pc; }
    if (!is_io(NULL, a)) { return size == 4 ? raw32(a) : size == 2 ? raw16(a) : raw8(a); }
    if (size == 1) { return io_read8(a); }
    if (size == 2) { uint32_t h = io_read8(a); return h << 8 | io_read8(a + 1); }
    { uint32_t b0 = io_read8(a), b1 = io_read8(a + 1), b2 = io_read8(a + 2), b3 = io_read8(a + 3); return b0 << 24 | b1 << 16 | b2 << 8 | b3; }
}
static void cb_write(void *o, uint32_t a, uint32_t v, int size)
{
    (void)o;
    if (extlog && a >= extlo && extlog_n < 200000) { extlog_n++; fprintf(extlog, "%llu W %08X %d %0*X pc %06X\n", (unsigned long long)now, a, size, size * 2, v, cpu.pc); }
    if (iolog_hi && a >= iolog_lo && a < iolog_hi && iolog_left > 0) { iolog_left--; printf("w %08X <- %0*X pc %06X rp %06X tick %llu\n", a, size * 2, v, cpu.pc, cpu.rp, (unsigned long long)now); }
    if (iohist_on && is_io(NULL, a)) { ioh_w[IOH_IDX(a)]++; ioh_wpc[IOH_IDX(a)] = cpu.pc; }
    if (!is_io(NULL, a)) { if (size == 4) { put32(a, v); } else if (size == 2) { put16(a, v); } else { put8(a, v); } return; }
    if (size == 4) { io_write8(a, v >> 24); io_write8(a + 1, (v >> 16) & 0xFF); io_write8(a + 2, (v >> 8) & 0xFF); io_write8(a + 3, v & 0xFF); }
    else if (size == 2) { io_write8(a, (v >> 8) & 0xFF); io_write8(a + 1, v & 0xFF); }
    else { io_write8(a, v & 0xFF); }
}

/* ---------- settings ---------- */
typedef struct { uint32_t a; uint8_t v; } Poke;
static Poke *pokes, *once; static int npoke, nonce; static uint64_t poke_from, once_at;
static void parse_pokes(const char *e, Poke **out, int *n, uint64_t *at)
{
    char *s = strdup(e), *t, *save = NULL;
    for (t = strtok_r(s, ",", &save); t; t = strtok_r(NULL, ",", &save)) {
        unsigned a, v;
        if (t[0] == '@') { *at = strtoull(t + 1, NULL, 10); continue; }
        if (sscanf(t, "%x=%x", &a, &v) == 2) { *out = realloc(*out, (*n + 1) * sizeof **out); (*out)[*n].a = a; (*out)[*n].v = v; (*n)++; }
    }
    free(s);
}
static void parse_sched(const char *line)
{
    char buf[256], *bang, *p; unsigned id; Sched s = {0};
    snprintf(buf, sizeof buf, "%s", line); if ((p = strchr(buf, '#'))) { *p = 0; }
    s.alive = -1; s.key = -1;
    for (p = buf; *p == ' ' || *p == '\t'; p++) { }
    if (!*p || *p == '\n' || *p == '\r') { return; }
    bang = strchr(p, '!');
    while (bang) { char *nx = strchr(bang + 1, '!'); if (bang[1] == 'a') { s.alive = atoi(bang + 2); } else if (bang[1] == 'k') { s.key = strtol(bang + 2, NULL, 16); } *bang = 0; bang = nx; }
    { char hx[64] = ""; unsigned long long per = 0, off = 0; char *slash;
      if (sscanf(p, "%x=%63[0-9a-fA-F]", &id, hx) < 2) { return; }
      slash = strchr(p, '/'); if (!slash) { return; } per = strtoull(slash + 1, NULL, 10); { char *plus = strchr(slash, '+'); if (plus) { off = strtoull(plus + 1, NULL, 10); } }
      s.id = id; s.len = strlen(hx) / 2 > 8 ? 8 : strlen(hx) / 2; for (int i = 0; i < s.len; i++) { unsigned b; sscanf(hx + 2 * i, "%2x", &b); s.d[i] = b; }
      s.per = per; s.next = off; }
    sch = realloc(sch, (nsch + 1) * sizeof *sch); sch[nsch++] = s;
}

/* what HudRun looks at on each tick, before the instruction of that tick */
static int nv, vnum[MAXV]; static uint64_t vper[MAXV], vnext[MAXV], vmin, irq_start, sch_min;
static void tick_checks(uint64_t t)
{
    now = t;
    if (u72_evper && t >= u72_evnext) { u72_evnext = t + u72_evper; u72_push(u72_evw, u72_evd); }
    if (t >= vmin) {
        vmin = UINT64_MAX;
        for (int i = 0; i < nv; i++) {
            if (t >= vnext[i]) {
                int n = vnum[i], icr = icr_of(n); vnext[i] += vper[i];
                if (n >= 16 && n <= 31) { uint32_t eirr = n < 24 ? 0x30 : 0xD0; put8(eirr, raw8(eirr) | (1u << ((n - 16) & 7))); }
                if (n >= 32 && n <= 39) { uint32_t csr = 0x1B7 + 8 * (n - 32); put8(csr, raw8(csr) | 0x04); }
                if (icr != 0x1F) { request(n, icr); }
            }
            if (vnext[i] < vmin) { vmin = vnext[i]; }
        }
    }
    if (adc_due >= 0 && (int64_t)t >= adc_due) { adc_due = -1; adc_done(); }
    if (adc_on && (t & 0xF) == 0 && adc_vec >= 0 && !(raw8(adc_base) & 0x40)) { unrequest(adc_vec); }
    if (bsd_pending >= 0 && (bsd_pending & 3) == 3) { bit_search(); } else if (bsd_pending >= 0 && bsd_stale++ > 2) { bsd_stale = 0; bit_search(); }
    if (spi_dirty) { spi_dirty = 0; spi_flags(); }
    if ((t & 0x1FF) == 0) { if (link_tx >= 0 && dma_vec < 0) { link_poll(); } if (dma_vec >= 0) { dma_poll(); } }
    if ((t & 0xFF) == 0) {
        if (frt_addr >= 0) { frt_poll(); }
        if (pin_port >= 0 && pin_per > 0) { pin_poll(); }
        if (ipc_port >= 0) { ipc_poll(); }
        if (npoke && t >= poke_from) { for (int i = 0; i < npoke; i++) { put8(pokes[i].a, pokes[i].v); } }
    }
    if (nonce && t >= once_at) { for (int i = 0; i < nonce; i++) { put8(once[i].a, once[i].v); } nonce = 0; printf("poked once at tick %llu\n", (unsigned long long)t); }
    if (can.on) {
        if (t >= sch_min && nsch) {
            sch_min = UINT64_MAX;
            for (int i = 0; i < nsch; i++) {
                if (t >= sch[i].next) {
                    Sched *s = &sch[i]; s->next += s->per;
                    if (s->alive >= 0) { s->d[s->alive] = (s->d[s->alive] & 0xF0) | s->cnt; s->cnt = (s->cnt + 1) % 15; }
                    if (s->key >= 0) { int c = crct[crct[s->key & 0xFF] ^ (s->key >> 8)]; for (int j = 1; j < s->len; j++) { c = crct[c ^ s->d[j]]; } s->d[0] = c; }
                    can_receive(s->id, s->d, s->len);
                }
                if (sch[i].next < sch_min) { sch_min = sch[i].next; }
            }
        }
        if (live.in && t >= irq_start && (t & 0x3FF) == 0) { int id; uint8_t d[8]; int n = live_poll(&id, d); if (n >= 0) { can_receive(id, d, n); } }
    }
}

int main(int argc, char **argv)
{
    uint32_t base, reset; uint64_t max, steps = 0; FILE *f; long len; const char *e; char *stop = "step limit";
    uint32_t hpc[MAXV]; uint32_t last_tbr = 0xFFFFFFFF;
    uint32_t rom_lo = 0xFFFFFFFF, rom_hi = 0, dl_pc = 0xFFFFFFFF; int dl_reg = 0, dl_on, resets = 0; uint64_t dl_skipped = 0; int half_pc;
    if (argc < 4) { fprintf(stderr, "usage: frrun <image> <base hex> <max ticks> [<vector> <period>]...\n"); return 2; }
    gettimeofday(&t0, NULL);
    mem = calloc(1, FLAT); st = calloc(st_cap, sizeof *st); lin = malloc(lin_cap);
    { struct sigaction sa; memset(&sa, 0, sizeof sa); sa.sa_handler = on_term; sigemptyset(&sa.sa_mask); sigaction(SIGTERM, &sa, NULL); }
    base = strtoul(argv[2], NULL, 16); max = strtoull(argv[3], NULL, 10);
    if (!(f = fopen(argv[1], "rb"))) { fprintf(stderr, "cannot open %s\n", argv[1]); return 1; }
    fseek(f, 0, SEEK_END); len = ftell(f); fseek(f, 0, SEEK_SET);
    if (base + len > FLAT) { fprintf(stderr, "image too large\n"); return 1; }
    if (fread(mem + base, 1, len, f) != (size_t)len) { return 1; } fclose(f);
    img_lo = base; img_hi = base + len;
    if ((e = getenv("HUD_FILL"))) { unsigned lo, hi, v; if (sscanf(e, "%x-%x=%x", &lo, &hi, &v) == 3 && hi < FLAT && lo <= hi) { memset(mem + lo, v, hi - lo + 1); } }      /* e.g. an erased data flash */
    if ((e = getenv("HUD_LOAD"))) {                                                      /* HUD_LOAD=<file>@<address hex>: bytes into memory outside the image (data flash contents) */
        char *f2 = strdup(e), *at = strchr(f2, '@'); FILE *g;
        if (at) { *at = 0; uint32_t a = strtoul(at + 1, NULL, 16); if ((g = fopen(f2, "rb"))) { size_t r = fread(mem + a, 1, FLAT - a, g); (void)r; fclose(g); } }
        free(f2);
    }
    reset = getenv("HUD_ENTRY") ? strtoul(getenv("HUD_ENTRY"), NULL, 16) : raw32(base + 0x3FC);
    for (int k = 4; k + 1 < argc && nv < MAXV; k += 2, nv++) {
        vnum[nv] = atoi(argv[k]); vper[nv] = strtoull(argv[k + 1], NULL, 10);
    }
    irq_start = envu("HUD_IRQ_START", 0); iolog_max = (int)envu("HUD_IOFIRST", 0);
    if ((e = getenv("HUD_CALLLOG"))) { char *c = strdup(e), *t, *sv = NULL; for (t = strtok_r(c, ",", &sv); t && ncall < 8; t = strtok_r(NULL, ",", &sv)) { calllog[ncall++] = strtoul(t, NULL, 16); } }
    if (getenv("HUD_PCHIST")) { pchist = calloc(1u << 23, sizeof *pchist); pc_from = envu("HUD_PCHIST", 0); }
    if (getenv("HUD_RAMDIFF")) { rdiff_on = 1; rdiff_prev = calloc(1, rdiff_hi - rdiff_lo); rdiff_cnt = calloc((rdiff_hi - rdiff_lo) >> 8, 4); }
    if ((e = getenv("HUD_WATCH"))) { char *x = strdup(e), *t, *sv = NULL; for (t = strtok_r(x, ",", &sv); t && nwatch < 16; t = strtok_r(NULL, ",", &sv)) { watch_a[nwatch++] = (uint32_t)strtoul(t, NULL, 16); } watch_every = (uint32_t)envu("HUD_WATCH_EVERY", 200); }
    if ((cov_file = getenv("HUD_COVER_MAP"))) { cov = calloc(1, 0x100000); }
    if (getenv("HUD_U72")) { u72 = 1; u72_log = (int)envu("HUD_U72_LOG", 0); } if ((e = getenv("HUD_U72_RES"))) { u72_res = strtoul(e, NULL, 16); }
    if ((e = getenv("HUD_U72_AUTOCLR"))) { char *t = strdup(e), *sv = NULL, *q; for (q = strtok_r(t, ",", &sv); q && u72_nac < 16; q = strtok_r(NULL, ",", &sv)) { u72_ac[u72_nac++] = strtoul(q, NULL, 16); } free(t); }
    if ((e = getenv("HUD_U72_EVT"))) { unsigned id, ct, d; unsigned long long per; if (sscanf(e, "%x:%x:%x:%llu", &id, &ct, &d, &per) == 4) { u72_evw = id << 16 | ct << 8; u72_evd = d; u72_evper = per; u72_evnext = per; } }
    u72_b29 = getenv("HUD_U72_B29") != NULL; u72_irq = getenv("HUD_U72_IRQ") != NULL;
    if ((e = getenv("HUD_U72_HI"))) { u72_hi = strtoul(e, NULL, 16); }
    if ((e = getenv("HUD_U72_VEC"))) { u72_vec = atoi(e); }
    if ((e = getenv("HUD_U72_MAP"))) { char *t = strdup(e), *sv = NULL, *q; for (q = strtok_r(t, ",", &sv); q; q = strtok_r(NULL, ",", &sv)) { unsigned a, v; if (sscanf(q, "%x=%x", &a, &v) == 2) { u72_set(a, v, 4); } } free(t); }
    spilog_on = getenv("HUD_SPILOG") != NULL;
    if (getenv("HUD_PCSAMPLE")) { pcs_on = 1; pcs = calloc(0x40000, 4); }
    if ((e = getenv("HUD_CALLARGS"))) { calllog_pc = strtoul(e, NULL, 16); calllog_n = (int)envu("HUD_CALLARGS_N", 40); calllog_from = envu("HUD_CALLARGS_FROM", 0); }   /* developer: HUD_CALLARGS=<hex pc> prints R4..R7 and 8 bytes at R4 at each of the first HUD_CALLARGS_N arrivals */
    if ((e = getenv("HUD_IRQDBG"))) { irqdbg = strtoull(e, NULL, 10); }   /* developer: HUD_IRQDBG=<tick>: every 20 M ticks from then, the pc, PS and the pending interrupt requests */
    if ((e = getenv("HUD_CAN_WATCH"))) { can_watch = strtoul(e, NULL, 16); can_watch_n = 20; }   /* developer: HUD_CAN_WATCH=<id>: the first 20 reads of that identifier's message object (instruction address, data) */
    if ((e = getenv("HUD_PIN_IN"))) {
        char *x = strdup(e), *t, *sv = NULL;
        for (t = strtok_r(x, ",", &sv); t && npin_in < 16; t = strtok_r(NULL, ",", &sv)) { unsigned a, m, v; if (sscanf(t, "%x:%x:%x", &a, &m, &v) == 3) { pin_in[npin_in].a = a; pin_in[npin_in].mask = m; pin_in[npin_in++].val = v; } }
        free(x);
    }
    if (getenv("HUD_U72")) { u72 = 1; u72_log = (int)envu("HUD_U72_LOG", 0); } if ((e = getenv("HUD_U72_RES"))) { u72_res = strtoul(e, NULL, 16); }
    if ((e = getenv("HUD_U72_AUTOCLR"))) { char *t = strdup(e), *sv = NULL, *q; for (q = strtok_r(t, ",", &sv); q && u72_nac < 16; q = strtok_r(NULL, ",", &sv)) { u72_ac[u72_nac++] = strtoul(q, NULL, 16); } free(t); }
    if ((e = getenv("HUD_U72_ECHO"))) { u72_echo = (int)strtoul(e, NULL, 16); }
    if ((e = getenv("HUD_U72_VEC"))) { u72_vec = atoi(e); }
    if ((e = getenv("HUD_U72_MAP"))) { char *t = strdup(e), *sv = NULL, *q; for (q = strtok_r(t, ",", &sv); q; q = strtok_r(NULL, ",", &sv)) { unsigned a, v; if (sscanf(q, "%x=%x", &a, &v) == 2) { u72_set(a, v, 4); } } free(t); }
    if ((e = getenv("HUD_SPI_SR"))) { spi_sr = (int)strtoul(e, NULL, 16); }   /* developer: HUD_SPI_SR=<hex>: the status register value read back (default: bit 1 = write enable) */
    if (getenv("HUD_COVER")) { cover = calloc(0x100000, sizeof *cover); }   /* developer: HUD_COVER=<file>: at the end, "<pc> <first tick>" for every instruction address reached */
    if ((e = getenv("HUD_SRST_LOW"))) { unsigned a, m; if (sscanf(e, "%x:%x", &a, &m) == 2) { srstl_addr = (int)a; srstl_mask = m; } }
    if ((e = getenv("HUD_SRST"))) { srst_addr = (int)strtoul(e, NULL, 16); }   /* developer: HUD_SRST=<hex address>: a write with bit 0 set into it restarts the processor (software reset register) */
    if (getenv("HUD_ICR1")) { icr_one = 1; } if ((e = getenv("HUD_DICR"))) { dicr_addr = (int)strtoul(e, NULL, 16); }
    if (getenv("HUD_PROFILE")) { prof = calloc(0x100000, 4); }
    if ((e = getenv("HUD_RAMWATCH"))) { rwatch_left = (int)envu("HUD_RAMWATCH_N", 300); sscanf(e, "%x-%x", &rwatch_lo, &rwatch_hi); rwatch_hi++; if (rwatch_hi - rwatch_lo > 4096) { rwatch_hi = rwatch_lo + 4096; } rwatch_n = 1; for (uint32_t q = rwatch_lo; q < rwatch_hi; q++) { rwatch_prev[q - rwatch_lo] = raw8(q); } }
    if ((e = getenv("HUD_SPI_LOG"))) { spi_log = atoi(e); }
    if ((e = getenv("HUD_PORTLOG"))) { portlog = fopen(e, "w"); }
    if ((e = getenv("HUD_EXTLOG"))) { char *c = strchr(e, ':'); if (c) { *c = 0; extlo = strtoul(c + 1, NULL, 16); } extlog = fopen(e, "w"); }
    if (getenv("HUD_EXTDEV")) { extdev = 1; } if ((e = getenv("HUD_EXTDEV_ST2"))) { ext_st2 = (uint8_t)strtoul(e, NULL, 16); } if ((e = getenv("HUD_EXTDEV_FRAME"))) { ext_frame = strtoull(e, NULL, 10); } if ((e = getenv("HUD_EXTDEV_ST6"))) { ext_st6 = (uint8_t)strtoul(e, NULL, 16); }
    if (getenv("HUD_DMAC")) { dmac = 1; } dmasave = getenv("HUD_DMAC_SAVE");
    if ((e = getenv("HUD_STOPAT"))) { stopat = strtoul(e, NULL, 16); stopat_from = envu("HUD_STOPAT_FROM", 0); }
    if ((e = getenv("HUD_ADC_BASE"))) { adc_base = strtoul(e, NULL, 16); } if ((e = getenv("HUD_ADC_VEC"))) { adc_vec = atoi(e); }
    if ((e = getenv("HUD_SWEEP"))) { char *t = strdup(e), *sv = NULL, *q; for (q = strtok_r(t, ",", &sv); q && nsweep < 16; q = strtok_r(NULL, ",", &sv)) { sweep[nsweep++] = strtoul(q, NULL, 16); } }   /* developer: HUD_SWEEP=<hex address>[,...] */
    if ((e = getenv("HUD_IOWATCH_FROM"))) { iow_from = strtoull(e, NULL, 10); } if ((e = getenv("HUD_IOWATCH_MAX"))) { iow_left = atoi(e); }
    if ((e = getenv("HUD_IOWATCH"))) { char *t = strdup(e), *sv = NULL, *q; for (q = strtok_r(t, ",", &sv); q && niow < 16; q = strtok_r(NULL, ",", &sv)) { iow_a[niow++] = strtoul(q, NULL, 16); } }
    if ((e = getenv("HUD_WORDWATCH"))) { char *t = strdup(e), *sv = NULL, *q; for (q = strtok_r(t, ",", &sv); q && rw_n < 4; q = strtok_r(NULL, ",", &sv)) { rw_addr[rw_n++] = strtoul(q, NULL, 16); } }   /* developer: HUD_WORDWATCH=<hex address>[,..] (at most 4): each change of the 32-bit word, with the instruction address */
    for (int i = 0; i < nv; i++) { vnext[i] = irq_start / vper[i] * vper[i] + vper[i] - 1; if (vnext[i] < irq_start) { vnext[i] += vper[i]; } }
    for (int i = 0; i < 256; i++) { int c = i; for (int b = 0; b < 8; b++) { c = (c & 0x80) ? ((c << 1) ^ 0x1D) & 0xFF : (c << 1) & 0xFF; } crct[i] = c; }
    if ((e = getenv("HUD_IOLOG"))) { sscanf(e, "%x-%x", &iolog_lo, &iolog_hi); }            /* developer: print the writes into [lo, hi) */
    if (getenv("HUD_IOHIST")) { iohist_on = 1; ioh_r = calloc(0x20000, 4); ioh_w = calloc(0x20000, 4); ioh_rpc = calloc(0x20000, 4); ioh_wpc = calloc(0x20000, 4); }
    if ((e = getenv("HUD_EXT"))) {                       /* HUD_EXT=<addr hex>:<file>[,..]: external memory contents (flash on the bus) */
        char *x = strdup(e), *t, *sv = NULL;
        for (t = strtok_r(x, ",", &sv); t; t = strtok_r(NULL, ",", &sv)) {
            char *c = strchr(t, ':'); FILE *g; uint32_t at; int ch; if (!c) { continue; } *c = 0; at = strtoul(t, NULL, 16);
            if ((g = fopen(c + 1, "rb"))) { uint32_t st0 = at; while ((ch = fgetc(g)) != EOF) { *byte_at(at++) = (uint8_t)ch; } fclose(g); if (st0 < ext_lo) { ext_lo = st0; } if (at > ext_hi) { ext_hi = at; } } else { fprintf(stderr, "HUD_EXT: cannot open %s\n", c + 1); }
        }
        free(x);
    }
    if ((e = getenv("HUD_ROM"))) { sscanf(e, "%x-%x", &rom_lo, &rom_hi); }
    if ((e = getenv("HUD_POKE"))) { parse_pokes(e, &pokes, &npoke, &poke_from); }
    once_at = (uint64_t)-1; if ((e = getenv("HUD_POKE_ONCE"))) { once_at = 0; parse_pokes(e, &once, &nonce, &once_at); }
    half_pc = getenv("HUD_HASH_HALF") ? (int)strtol(getenv("HUD_HASH_HALF"), NULL, 16) : -1;
    dl_on = getenv("HUD_NO_DELAY_SKIP") == NULL;
    spi_eeprom = getenv("HUD_SPI_EEPROM") != NULL; spi_tx = getenv("HUD_SPI_TX") != NULL; spi_txint = getenv("HUD_SPI_TXINT") != NULL; spi_notxint = getenv("HUD_SPI_NOTXINT") != NULL; spi_exact = getenv("HUD_SPI_EXACT") != NULL;
    if ((e = getenv("HUD_SPI"))) {
        char *s = strdup(e), *t, *save = NULL;
        for (t = strtok_r(s, ",", &save); t && nspi < 4; t = strtok_r(NULL, ",", &save)) {
            SpiChan *c = &spi[nspi]; char q[8][256] = {{0}}; int k = 0; char *u = t, *col;
            while (k < 8) { col = strchr(u, ':'); if (col) { *col = 0; } snprintf(q[k++], 256, "%s", u); if (!col) { break; } u = col + 1; }
            c->base = strtoul(q[0], NULL, 16); c->cs = strtoul(q[1], NULL, 16); c->mask = strtoul(q[2], NULL, 16);
            c->dev.mem = malloc(1 << 24); memset(c->dev.mem, 0xFF, 1 << 24); c->dev.cmd = -1; c->dev.ab = 3; c->dev.id[0] = 0x20; c->dev.id[1] = 0x20; c->dev.id[2] = 0x15; c->rdr = 0xFF;
            if (getenv("HUD_SPI_IMAGE")) { FILE *g = fopen(getenv("HUD_SPI_IMAGE"), "rb"); if (g) { size_t r = fread(c->dev.mem, 1, 1 << 24, g); (void)r; fclose(g); } }
            if (strlen(q[3]) == 6) { for (int j = 0; j < 3; j++) { unsigned b; sscanf(q[3] + 2 * j, "%2x", &b); c->dev.id[j] = b; } }
            if (q[4][0]) { c->dev.ab = atoi(q[4]); }
            if (q[5][0]) { FILE *g = fopen(q[5], "rb"); if (g) { size_t r = fread(c->dev.mem, 1, 1 << 24, g); (void)r; fclose(g); } }
            c->vec = c->base >= 0xD0 && c->base < 0x100 ? 24 + 2 * ((c->base - 0xD0) / 8) : 54 + 2 * ((c->base - 0x40) / 8); if (q[6][0]) { c->vec = atoi(q[6]); } if (q[7][0] == 'f') { c->fifo = 1; } nspi++;      /* the LIN-UARTs 2..7 of the FR81S class at 0xD0.. have vectors 24.. */
        }
        free(s);
    }
    if ((e = getenv("HUD_LINK_INLOG"))) { lin_log = fopen(e, "wb"); }
    if ((e = getenv("HUD_LINK"))) {
        int a = -1, b = -1; link_txv = -1; link_rxv = -1; sscanf(e, "%x:%x:%d:%d", &a, &b, &link_txv, &link_rxv); link_tx = a; link_rx = b;
        if (link_txv < 0) { link_txv = 55 + 2 * ((link_tx - 0x40) / 8); } if (link_rxv < 0) { link_rxv = 54 + 2 * ((link_rx - 0x40) / 8); }
        if ((e = getenv("HUD_LINK_SOCK"))) { unsigned long long fr, pm; int p; if (sscanf(e, "%d:%llu:%llu", &p, &fr, &pm) == 3) { sock_port = p; sock_from = fr; sock_per = pm; } }
    }
    if ((e = getenv("HUD_EE_PORT"))) {
        ee.on = 1; ee.log = getenv("HUD_EE_LOG") != NULL; ee.port = strtoul(e, NULL, 16); ee.abits = (int)envu("HUD_EE_ABITS", 10); ee.wbits = (int)envu("HUD_EE_WBITS", 16); ee.size = 1u << ee.abits; ee.dout = 1;
        ee.mem = malloc(ee.size * sizeof *ee.mem); for (uint32_t i = 0; i < ee.size; i++) { ee.mem[i] = (1u << ee.wbits) - 1; }
        if ((ee.file = getenv("HUD_EEPROM"))) {
            FILE *g = fopen(ee.file, "rb");
            if (g) { int c; for (uint32_t i = 0; i < ee.size; i++) { uint32_t w = 0; for (int k = 0; k < ee.wbits / 8; k++) { if ((c = fgetc(g)) == EOF) { goto eedone; } w = w << 8 | c; } ee.mem[i] = w; } eedone: fclose(g); }
        }
    }
    if ((e = getenv("HUD_ADC"))) {
        char *s = strdup(e), *t, *save = NULL; adc_on = 1; for (int i = 0; i < 32; i++) { adc_val[i] = -1; }
        for (t = strtok_r(s, ",", &save); t; t = strtok_r(NULL, ",", &save)) { char *eq = strchr(t, '='); if (eq) { int ch = atoi(t); if (ch >= 0 && ch < 32) { adc_val[ch] = (int)strtol(eq + 1, NULL, 16); } } else { adc_def = (int)strtol(t, NULL, 16); } }
        free(s);
    }
    ticks_ms = envu("HUD_TICKS_MS", 16000);
    if ((e = getenv("HUD_OUT")) && (outlog = fopen(e, "a"))) {
        char *s = strdup(getenv("HUD_OUT_RANGES") ? getenv("HUD_OUT_RANGES") : "100-14f"), *t, *save = NULL; outlast = calloc(1 << 24, sizeof *outlast);
        for (t = strtok_r(s, ",", &save); t && nout < 16; t = strtok_r(NULL, ",", &save)) { unsigned lo, hi; if (sscanf(t, "%x-%x", &lo, &hi) == 2) { outr[nout].lo = lo; outr[nout].hi = hi; nout++; } }
        free(s);
    }
    dma_vec = getenv("HUD_DMA") ? atoi(getenv("HUD_DMA")) : -1;
    if ((e = getenv("HUD_FRT"))) { unsigned long long per = 16; sscanf(e, "%x:%d:%llu", (unsigned *)&frt_addr, &frt_vec, &per); frt_per = per; }
    if ((e = getenv("HUD_PIN"))) { unsigned long long per = 0, fr = 0; sscanf(e, "%x:%d:%d:%llu:%llu", (unsigned *)&pin_port, &pin_bit, &pin_vec, &per, &fr); pin_per = per; pin_from = fr; }
    pin_exact = getenv("HUD_PIN_EXACT") != NULL;
    if ((e = getenv("HUD_IPC"))) { unsigned long long fr, pm; sscanf(e, "%d:%llu:%llu", &ipc_port, &fr, &pm); ipc_from = fr; ipc_per = pm; }
    ipc_lag = (int64_t)envu("HUD_IPC_LAG", 0);
    if ((e = getenv("HUD_CAN"))) { char *s = strdup(e), *t, *save = NULL; for (t = strtok_r(s, ";", &save); t; t = strtok_r(NULL, ";", &save)) { parse_sched(t); } free(s); }
    if ((e = getenv("HUD_CAN_FILE"))) { char line[512]; FILE *g = fopen(e, "r"); if (g) { while (fgets(line, sizeof line, g)) { parse_sched(line); } fclose(g); } }
    for (int k = 0; k < nsch; k++) { sch[k].next += irq_start; }
    if ((e = getenv("HUD_CAN_LIVE"))) {
        char p[1024]; snprintf(p, sizeof p, "%s.in", e); fclose(fopen(p, "a")); live.in = fopen(p, "r");
        snprintf(p, sizeof p, "%s.out", e); can_out = fopen(p, "a"); live.gap = envu("HUD_CAN_GAP", 12500);
    }
    if (getenv("HUD_CAN_MODEL") || nsch || live.in) { can.on = 1; can.base = (e = getenv("HUD_CAN_BASE")) ? strtoul(e, NULL, 16) : 0xC000; can.vec = (e = getenv("HUD_CAN_VEC")) ? atoi(e) : 48; }   /* HUD_CAN_BASE / HUD_CAN_VEC: another C_CAN-layout controller (FR81S class: CAN2 at 2200, vector 35) */

    memset(&cpu, 0, sizeof cpu);
    cpu.flat = mem; cpu.flat_size = FLAT; cpu.is_io = is_io; cpu.read = cb_read; cpu.write = cb_write;
    fr_reset(&cpu, reset, 0x000FFC00);
    printf("reset vector %06X, table base %06X\n", reset, base); fflush(stdout);

    {   uint64_t pend = 0;                                                   /* cycles still owed by the instruction under way (HudRun's cycleIncrement) */
    for (; steps < max && !term_req; steps++) {                                           /* one tick a turn, in HudRun's order */
        now = steps;
        if (srst_req) {                                                      /* HUD_SRST: the firmware's software-reset request is carried out: restart at the entry, memories kept */
            char m[160]; snprintf(m, sizeof m, "tick %llu: software reset requested at pc %06X", (unsigned long long)steps, cpu.pc);
            srst_req = 0; if (resets < 6) { event(m); } if (++resets > 20) { stop = "more than 20 resets"; break; }
            fr_reset(&cpu, reset, 0x000FFC00); nrq = 0; memset(bgr, 0, sizeof bgr); link_avail = 0;
        }
        if (cpu.pc >= rom_lo && cpu.pc < rom_hi) { cpu.pc = cpu.rp; }        /* a call into the boot ROM the files lack: returns at once */
        if (cpu.pc < 0x20000 || (cpu.pc >= img_hi && !(cpu.pc >= ext_lo && cpu.pc < ext_hi))) {      /* code in external memory (HUD_EXT) runs */                          /* out of the image: taken as a reset */
            char m[160]; snprintf(m, sizeof m, "tick %llu: pc %06X outside the image (tbr %06X), taken as a reset", (unsigned long long)steps, cpu.pc, cpu.tbr);
            if (resets < 6) { event(m); }
            if (++resets > 20) { stop = "more than 20 resets"; break; }
            fr_reset(&cpu, reset, 0x000FFC00); nrq = 0; memset(bgr, 0, sizeof bgr); link_avail = 0;
        }
        if (cpu.pc == dl_pc) {                                               /* the counted delay loop: carried out at once up to the next device look */
            uint32_t left = cpu.r[dl_reg] - 1; uint64_t room = ((steps | 0xFF) - steps) / 4, kk = left < room ? left : room;
            if (kk > 0) { cpu.r[dl_reg] -= kk; steps += 4 * kk; dl_skipped += 4 * kk; now = steps; }
        } else if ((steps & 0x3FF) == 0 && dl_on && dl_pc == 0xFFFFFFFF) {
            uint32_t a = cpu.pc & ~1u;
            for (uint32_t q = a - 6; q <= a; q += 2) {
                if (raw8(q) == 0xA5 && (raw8(q + 1) & 0xF0) == 0xF0 && raw8(q + 2) == 0xA8 && raw8(q + 3) == (raw8(q + 1) & 0x0F) && raw8(q + 4) == 0xE2 && raw8(q + 5) == 0x01 && raw8(q + 6) == 0xE0 && raw8(q + 7) == 0xFC) {
                    dl_pc = q; dl_reg = raw8(q + 1) & 0x0F;
                }
            }
        }
        if (calllog_pc && cpu.pc == calllog_pc && calllog_n > 0 && steps >= calllog_from) { calllog_n--; printf("call %06X: r4 %08X r5 %08X r6 %08X r7 %08X rp %06X tick %llu data", cpu.pc, cpu.r[4], cpu.r[5], cpu.r[6], cpu.r[7], cpu.rp, (unsigned long long)steps); for (int q = 0; q < 8; q++) { printf(" %02X", raw8(cpu.r[4] + q)); } printf(" stack"); for (int q = 0; q < 60; q++) { uint32_t w = raw32(cpu.r[15] + 4 * q); if (w >= 0x100000 && w < 0x1A0000 && !(w & 1)) { printf(" %06X", w); } } printf("\n"); }
        if (prof && (steps & 0xFF) == 0) { prof[cpu.pc >> 1 & 0xFFFFF]++; }   /* developer: HUD_PROFILE=1 samples the pc every 256 ticks, the busiest addresses are printed at the end */
        if (rwatch_n && rwatch_left > 0) {                                   /* developer: HUD_RAMWATCH=<lo>-<hi> prints a change of any byte in the range with the pc that follows it */
            for (uint32_t q = rwatch_lo; q < rwatch_hi; q++) { uint8_t cur = raw8(q); if (cur != rwatch_prev[q - rwatch_lo]) { rwatch_left--; printf("ram %06X: %02X -> %02X before pc %06X rp %06X tick %llu\n", q, rwatch_prev[q - rwatch_lo], cur, cpu.pc, cpu.rp, (unsigned long long)steps); rwatch_prev[q - rwatch_lo] = cur; } }
        }
        if (stopat && cpu.pc == stopat && steps >= stopat_from) {                                    /* developer: HUD_STOPAT=<hex pc> stops at the first arrival and prints the registers and the stack */
            printf("stop at %06X tick %llu: rp %06X r15 %08X\n", cpu.pc, (unsigned long long)steps, cpu.rp, cpu.r[15]);
            for (int q = 0; q < 16; q++) { printf(" r%d=%08X", q, cpu.r[q]); } printf("\nstack:");
            for (int q = 0; q < 64; q++) { printf(" %08X", raw32(cpu.r[15] + 4 * q)); } printf("\n"); stop = "HUD_STOPAT"; break;
        }
        if (cover && cpu.pc < 0x200000 && !cover[cpu.pc >> 1]) { cover[cpu.pc >> 1] = steps ? steps : 1; }
        for (int q = 0; q < rw_n; q++) { uint32_t v = raw32(rw_addr[q]); if (v != rw_prev[q] && rw_left > 0) { rw_left--; printf("ram %06X: %08X -> %08X, after pc %06X rp %06X tick %llu\n", rw_addr[q], rw_prev[q], v, cpu.pc, cpu.rp, (unsigned long long)steps); } rw_prev[q] = v; }
        if ((int)cpu.pc == half_pc) { cpu.r[2] = (cpu.r[2] & 0xFFFF0000u) | (cpu.r[9] & 0xFFFF); }
        if (rdiff_on && steps % rdiff_every == 0) { rdiff_poll(); }
        if (nwatch && steps % watch_every == 0) { for (int i = 0; i < nwatch; i++) { uint32_t v = raw32(watch_a[i] & ~3u); if (v != watch_v[i] && watch_left > 0) { watch_left--; printf("watch %06X %08X -> %08X tick %llu pc %06X\n", watch_a[i] & ~3u, watch_v[i], v, (unsigned long long)steps, cpu.pc); watch_v[i] = v; } } }
        if (pcs_on && (steps & 0xFFF) == 0) { pcs[(cpu.pc >> 6) & 0x3FFFF]++; }
        tick_checks(steps);
        for (int i = 0; i < ncall; i++) { if (cpu.pc == calllog[i]) { printf("call %06X at tick %llu: r4 %X r5 %X r6 %X r7 %X rp %06X [r4+1b] %02X\n", cpu.pc, (unsigned long long)steps, cpu.r[4], cpu.r[5], cpu.r[6], cpu.r[7], cpu.rp, cpu.r[4] < 0x100000 ? raw8(cpu.r[4] + 0x1b) : 0); if (getenv("HUD_CALLDUMP") && cpu.r[4] >= 0x28000 && cpu.r[4] < 0x30000) { printf("   dump:"); for (int k = 0; k < 40; k++) { printf(" %02X", raw8(cpu.r[4] + k)); } printf("\n"); } } }
        if (pchist && (steps & 0xFFF) == 0 && steps >= pc_from) { pchist[(cpu.pc & 0xFFFFFF) >> 1]++; }
        if (nv) {                                                            /* the handler runs: its source is served (no timer model keeps the line up) */
            uint32_t tbr = (steps & 0xFF) == 0 || last_tbr == 0xFFFFFFFF ? cpu.tbr : last_tbr;
            if (tbr != last_tbr) { last_tbr = tbr; for (int i = 0; i < nv; i++) { hpc[i] = raw32(tbr + 0x3FC - 4 * vnum[i]); } }
            for (int i = 0; i < nv; i++) { if (hpc[i] == cpu.pc) { unrequest(vnum[i]); } }
        }
        if (irqdbg && steps >= irqdbg) { irqdbg = steps + 20000000; printf("irqdbg tick %llu pc %06X ps %08X pending", (unsigned long long)steps, cpu.pc, cpu.ps); for (int i = 0; i < nrq && i < 6; i++) { printf(" v%d/%02X", rq[i].vec, rq[i].icr); } printf(" delay %d pend %d\n", fr_in_delay_slot(&cpu), (int)pend); }
        if (pend > 1) { pend--; continue; }
        if (cov) { cov[(cpu.pc & 0x1FFFFF) >> 1] = 1; }
        pend = fr_step(&cpu);
        if (!fr_in_delay_slot(&cpu) && nrq && fr_accepts(&cpu, rq[0].icr)) { int icr = rq[0].icr; irq_taken[rq[0].vec & 63]++; fr_interrupt(&cpu, rq[0].vec, icr); }
    } }
    if (term_req) { stop = "terminated"; }
    if (prof) { for (int k = 0; k < (int)envu("HUD_PROFILE_N", 14); k++) { uint32_t best = 0, bi = 0; for (uint32_t q = 0; q < 0x100000; q++) { if (prof[q] > best) { best = prof[q]; bi = q; } } if (!best) { break; } printf("profile %06X %u\n", bi * 2, best); prof[bi] = 0; } }
    now = steps;
    if (pchist) { for (int k = 0; k < 14; k++) { uint32_t best = 0, bi = 0; for (uint32_t i = 0; i < 1u << 23; i++) { if (pchist[i] > best) { best = pchist[i]; bi = i; } } if (!best) { break; } printf("pc %06X: %u samples\n", bi * 2, best); pchist[bi] = 0; } }
    if (cov) { FILE *g = fopen(cov_file, "wb"); if (g) { fwrite(cov, 1, 0x100000, g); fclose(g); } }
    printf("stopped after %llu ticks at pc %06X (%s); tbr %06X sp %06X\n", (unsigned long long)steps, cpu.pc, stop, cpu.tbr, cpu.r[15]);
    printf("interrupts taken:"); for (int i = 0; i < 64; i++) { if (irq_taken[i]) { printf(" v%d=%llu", i, (unsigned long long)irq_taken[i]); } } printf("\n");
    printf("ps %08X (ilm %d); pending requests:", cpu.ps, (cpu.ps >> 16) & 31); for (int i = 0; i < nrq && i < 8; i++) { printf(" v%d/icr%02X", rq[i].vec, rq[i].icr); } printf("\n");
    if (dl_pc != 0xFFFFFFFF) { printf("delay loop at %06X (r%d): %llu ticks carried out at once\n", dl_pc, dl_reg, (unsigned long long)dl_skipped); }
    for (int i = 0; i < nevents; i++) { printf("  %s\n", events[i]); }
    if ((e = getenv("HUD_DUMP")) && getenv("HUD_DUMP_FILE")) { unsigned lo, hi; FILE *g = fopen(getenv("HUD_DUMP_FILE"), "wb"); if (g && sscanf(e, "%x-%x", &lo, &hi) == 2) { fwrite(mem + lo, 1, hi - lo + 1, g); } if (g) { fclose(g); } }
    if (dma_vec >= 0) { printf("DMA blocks finished: %llu; link bytes waiting: %u\n", (unsigned long long)dma_blocks, lin_count()); }
    if (link_tx >= 0) { printf("link: %llu bytes sent, %llu taken\n", (unsigned long long)link_sent, (unsigned long long)link_taken); }
    if (ipc_port >= 0 || ipc_out_blocks) { printf("ipc: %llu blocks out, %llu in, select changes %llu, unread %u\n", (unsigned long long)ipc_out_blocks, (unsigned long long)ipc_in_blocks, (unsigned long long)ipc_sel, ipc_rw - ipc_rr); }
    if (can.on && getenv("HUD_CAN_OBJECTS")) { for (int n = 1; n <= 32; n++) { if (can.arb2[n] & 0x8000) { printf("can object %2d: id %03X %s mask %03X%s\n", n, (can.arb2[n] >> 2) & 0x7FF, (can.arb2[n] & 0x2000) ? "tx" : "rx", (can.msk2[n] >> 2) & 0x7FF, (can.mctr[n] & 0x8000) ? " (data waiting)" : ""); } } }
    if (can.on) {
        printf("CAN: received %llu, overwritten unread %llu, no object %llu, object reads %llu, transmitted %llu%s", (unsigned long long)can.rx, (unsigned long long)can.rxlost,
               (unsigned long long)can.rxnoobj, (unsigned long long)can.ifreads, (unsigned long long)can.txcount, live.in ? "" : "\n");
        if (live.in) { printf(", from the live port %llu\n", (unsigned long long)live.taken); }
        if (getenv("HUD_CAN_OBJECTS")) {          /* developer: the message objects the firmware set up (valid ones; R = receive, T = transmit; standard identifiers) */
            printf("CAN objects:");
            for (int n = 1; n <= 32; n++) { if (can.arb2[n] & 0x8000) { printf(" %c%03X", (can.arb2[n] & 0x2000) ? 'T' : 'R', (can.arb2[n] >> 2) & 0x7FF); if (can.mctr[n] & 0x1000) { printf("/m%03X", (can.msk2[n] >> 2) & 0x7FF); } if (getenv("HUD_CAN_OBJECTS")[0] == '2') { printf("/%04X", can.mctr[n]); } } }
            printf("\nCAN control %04X status %04X\n", can_r16(0), can_r16(2));
        }
    }
    if ((e = getenv("HUD_DUMP"))) {                     /* developer: HUD_DUMP=<lo>-<hi>:<file> writes memory at the end; <hex address>:<hex length>[,...] prints it (with HUD_DUMP_FILE: <lo>-<hi> into that file, above) */
        unsigned lo, hi; char fn[512];
        if (sscanf(e, "%x-%x:%511s", &lo, &hi, fn) == 3) { FILE *g = fopen(fn, "wb"); if (g) { for (uint32_t a = lo; a < hi; a++) { fputc(raw8(a), g); } fclose(g); } }
        else if (!getenv("HUD_DUMP_FILE")) {
            char *t = strdup(e), *save = NULL, *q;
            for (q = strtok_r(t, ",", &save); q; q = strtok_r(NULL, ",", &save)) {
                uint32_t ad = strtoul(q, NULL, 16), n = 16; char *c = strchr(q, ':'); if (c) { n = strtoul(c + 1, NULL, 16); }
                printf("memory %06X:", ad); for (uint32_t i = 0; i < n; i++) { printf(" %02X", raw8(ad + i)); } printf("\n");
            }
        }
    }
    if (ee.on) { printf("EEPROM: %llu commands, %llu reads, %llu words written, %llu erased\n", (unsigned long long)ee.cmds, (unsigned long long)ee.reads, (unsigned long long)ee.writes, (unsigned long long)ee.erases); }
    if (adc_on) { printf("A/D conversions by channel:"); for (int i = 0; i < 32; i++) { if (adc_count[i]) { printf(" %d:%llu", i, (unsigned long long)adc_count[i]); } } printf("\n"); }
    if (rdiff_on) { printf("RAM blocks changed (256 bytes, polls of %u ticks):\n", rdiff_every); for (uint32_t b = 0; b < (rdiff_hi - rdiff_lo) >> 8; b++) { if (rdiff_cnt[b] > 5) { printf("  %06X %u\n", rdiff_lo + (b << 8), rdiff_cnt[b]); } } }
    if (pcs_on) { printf("pc samples (64-byte blocks):\n"); for (uint32_t i = 0; i < 0x40000; i++) { if (pcs[i] > 20) { printf("  %06X %u\n", i << 6, pcs[i]); } } }
    if (cover && (e = getenv("HUD_COVER"))) { FILE *g = fopen(e, "w"); if (g) { for (uint32_t a = 0; a < 0x100000; a++) { if (cover[a]) { fprintf(g, "%X %llu\n", a * 2, (unsigned long long)cover[a]); } } fclose(g); } }
    if (getenv("HUD_SPI_STATE")) { for (int i = 0; i < nspi; i++) { printf("SPI %d: base %02X select %02X mask %02X selected %d, command %02X, write enable %d, %llu bytes\n", i, spi[i].base, spi[i].cs, spi[i].mask, spi[i].dev.sel, spi[i].dev.cmd, spi[i].dev.wen, (unsigned long long)spi[i].bytes); } }   /* developer: HUD_SPI_STATE=1: the memories' selection state at the end */
    if ((e = getenv("HUD_FIND"))) {                    /* developer: HUD_FIND=<hex bytes>: the addresses below 1 MB where they are found at the end */
        uint8_t pat[16]; int pn = 0; unsigned b; for (const char *q = e; pn < 16 && sscanf(q, "%2x", &b) == 1; q += 2) { pat[pn++] = b; }
        printf("found:"); for (uint32_t a = 0; a + pn < 0x100000; a++) { if (memcmp(mem + a, pat, pn) == 0) { printf(" %06X", a); } } printf("\n");
    }
    if (portlog) { fclose(portlog); }
    if (extlog) { fclose(extlog); }
    if ((e = getenv("HUD_SPI_SAVE"))) {                  /* developer: HUD_SPI_SAVE=<prefix>: the first 64 KB of each SPI memory written to <prefix><n>.bin at the end (load them again with the image field of HUD_SPI) */
        for (int i = 0; i < nspi; i++) { char fn[512]; snprintf(fn, sizeof fn, "%s%d.bin", e, i); FILE *g = fopen(fn, "wb"); if (g) { fwrite(spi[i].dev.mem, 1, 1 << 16, g); fclose(g); } }
    }
    if (iohist_on) {
        for (int pass = 0; pass < 2; pass++) {
            printf("%s:\n", pass ? "writes" : "reads");
            for (uint32_t i = 0; i < 0x20000; i++) {
                uint32_t n = pass ? ioh_w[i] : ioh_r[i]; if (!n) { continue; }
                { uint32_t pc = pass ? ioh_wpc[i] : ioh_rpc[i]; if (i < 0x10000) { printf("  %05X %u pc %06X\n", i, n, pc); } else { printf("  %08X.. %u pc %06X\n", ((i - 0x10000) << 8) + 0x10000, n, pc); } }
            }
        }
    }
    if ((e = getenv("HUD_SPI_SAVE"))) {                  /* developer: HUD_SPI_SAVE=<prefix>: the first 64 KB of each SPI memory written to <prefix><n>.bin at the end (load them again with the image field of HUD_SPI) */
        for (int i = 0; i < nspi; i++) { char fn[512]; snprintf(fn, sizeof fn, "%s%d.bin", e, i); FILE *g = fopen(fn, "wb"); if (g) { fwrite(spi[i].dev.mem, 1, 1 << 16, g); fclose(g); } }
    }
    printf("delayed interrupts (task switches) requested: %llu\n", (unsigned long long)delayed);
    if (lin_log) { fclose(lin_log); }
    if ((e = getenv("HUD_LINK_OUT")) && link_tx >= 0) { FILE *g = fopen(e, "wb"); if (g) { fwrite(ltx, 1, ltx_n, g); fclose(g); } }
    return 0;
}
