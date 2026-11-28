/*
 * SPDX-License-Identifier: GPL-2.0-or-later
 * "minijade": the ARM side of the Fujitsu MB86R0x ("Jade") clusters with a Fujitsu FR function processor: MINI F5x with HUD (units
 * 23c8 / 23cc / 23ca) and BMW F2x/F3x 6WA (110c / 1118). The same pieces as hmiemu/run/armrun.py --jade, on QEMU's ARM926 with the
 * instruction count as the clock (run it with -icount shift=<n>,align=off,sleep=off), so that a run is repeatable and fast.
 *
 * Memory: RAM regions JADE_RAM="<hex base>:<hex size>,..." (default 40000000:8000000,1000000:100000); the first megabyte of the RAM at
 * JADE_LOW (default 40000000) is also seen at address 0 (the chip's remap: the exception vectors). Flash regions JADE_FLASH="<hex base>:<hex
 * size>,..." read FF where nothing is loaded; the units are merged into one image and put there with -device loader.
 * Everything else is a register space: kept as written, devices below act on their registers, and a register outside a modelled device
 * that is read JADE_POLL (default 3000) times in a row without being written gets its value inverted (status waits pass), as armrun.py does.
 *
 * Devices (environment):
 *   JADE_IRC0=<hex>          the first interrupt controller (MINI FFFE8000, F3x FFFFFE00); the second and third at FFFB0000 / FFFB1000
 *                            feed sources 6 and 5 of the first. Registers: IRQF +00, ILM +08, ICRMN +0C, TBR +1C, VCT +20, levels from +30.
 *   JADE_TIMER=<source>:<hz> the dual timer at FFFE0000 (Load, Value, Control, IntClr, RIS, MIS; the second counter at +24 runs freely)
 *   JADE_UART=<hex base>:<controller>:<source>[:link]   16550-style ports (registers 4 apart); "link" = the port the link bytes arrive on
 *   JADE_UARTTX=<hex base>:<controller>:<source>,...    ports the software sends on; the first one's bytes go over the link (no DMA)
 *   JADE_LINK=<tcp port>     run in step with HudRun (HUD_LINK_SOCK) by the millisecond of virtual time: 'D' u16 length + bytes, 'T' u32 ms
 *   JADE_DMA=<hex base>:<first source>:<hex port>,...   the DMA controller moving whole blocks to and from those serial ports (BMW F3x link:
 *                            a block goes over the link as a record: port index, length, last byte written to the port's data register, block)
 *   JADE_DMATMO=<hex register>:<controller>:<source>,... one per DMA port: its receive time-out, asked JADE_DMATMO_US (default 1900, as armrun.py's 8000 blocks) after a block
 *                            came in, withdrawn by a write to the register
 *   JADE_GDC=<hex base>:<controller>:<source>[:<hex IST bit>]   the graphics controller: display lists to JADE_GDCLOG (u32 time in
 *                            microseconds, u32 address, u32 count, the words; the format of armrun.py --gdc-log), vertical sync every 16.7 ms
 *   JADE_I2C=<hex base>:<controller>:<source>,...       I2C masters whose every byte is acknowledged
 *   JADE_DUMP=<hex address>:<hex length>:<file>,...     memory written out at the end (and every JADE_DUMP_MS of virtual time if set; then
 *                            <file>.at holds each dump's virtual time in microseconds, for hmiemu/run/jadelive.py)
 *   JADE_STOP_MS=<ms>        end the run at that virtual time
 *   JADE_LOG=1               log device events (qemu_log)
 *   JADE_MLB=<hex base>:<controller>:<source>[:<hex bits cleared>:<hex bits set>]   the MediaLB device interface (MINI: FFF60000:2:6): DCCR +00
 *                            (read: the set bits, default 04000000 = locked), +24 / +28 high halves of the buffer addresses, CICR +30, four channels
 *                            at +40 + 16 n (CECR: bit 31 on, bit 30 transmit; CSCR +4: bit 2 buffer done, written back to clear, bit 16 hands over the
 *                            next buffer; CNBCR +C: the next buffer's offset in the high half). One port message a buffer.
 *   JADE_MLB_ISR=<hex>       the application's MediaLB interrupt routine, called directly when a channel has something done (the interrupt does not
 *                            reach the application's interrupt task; armrun.py --mlb-isr): when the processor is in user mode in 100000..5FFFFF, its
 *                            registers are kept, a "b ." is put below its stack as the return address, and they are put back when it gets there.
 *   JADE_INIC=<tcp port>     the MOST interface chip stand-in (hmiemu/ports/inic_server.py serving hmiemu/ports/inic.py) answering the port messages
 */
#include "qemu/osdep.h"
#include "qapi/error.h"
#include "hw/arm/boot.h"
#include "hw/arm/machines-qom.h"
#include "hw/core/boards.h"
#include "qemu/error-report.h"
#include "qemu/log.h"
#include "qemu/timer.h"
#include "qemu/main-loop.h"
#include "system/address-spaces.h"
#include "system/system.h"
#include "system/runstate.h"
#include "hw/core/irq.h"
#include "target/arm/cpu.h"
#include "target/arm/cpregs.h"
#include <sys/socket.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <arpa/inet.h>

#define TYPE_MINIJADE MACHINE_TYPE_NAME("minijade")
OBJECT_DECLARE_SIMPLE_TYPE(MiniJade, MINIJADE)

#define TMR 0xFFFE0000u
#define NUART 6
#define NRAM 6

typedef struct Uart {
    uint32_t base; int k, src, link; uint8_t ier, lcr, thre, last; GByteArray *rx, *tx; uint64_t got;
} Uart;

struct MiniJade {
    MachineState parent;
    ARMCPU *cpu; qemu_irq irq;
    MemoryRegion ram[NRAM], flash[NRAM], low, any;
    uint32_t ramb[NRAM], rams[NRAM]; int nram, nflash;
    GHashTable *pages;                    /* page number -> struct Page */
    int poll, log;
    uint32_t irc[3]; uint32_t pend[3]; int irqline;
    struct { int src; uint64_t hz; int64_t deadline; QEMUTimer *t; uint64_t fired; uint32_t firstload; } tmr;
    Uart u[NUART]; int nu, linktx;
    struct { int fd; uint32_t port; int64_t ms, peer; QEMUTimer *t; uint32_t sent; GByteArray *out, *in; uint64_t bin, bout; } link;
    struct { uint32_t base; int src; uint32_t ports[4]; int np; uint32_t tmo[4]; int tmok[4], tmos[4]; int64_t tmoat[4]; QEMUTimer *t;
             uint64_t sent, taken, done; } dma;
    struct { uint32_t base, bit; int k, src; uint32_t ist; FILE *log; uint64_t lists, frames; QEMUTimer *vs; } gdc;
    struct { uint32_t base; int k, src; uint64_t bytes; } i2c[4]; int ni2c;
    struct { uint32_t a, n; char *file; } dump[4]; int ndump; QEMUTimer *dumpt; int64_t dump_ms;
    QEMUTimer *stop;
    struct { uint32_t base, clr, set, isr; int k, src; uint32_t cecr[4], cnb[4], csr[4]; int64_t ready[4]; int want, fd, active, done;
             GQueue *rxq[4]; QEMUTimer *t; uint32_t saved[17], stub; int64_t lasttick; uint64_t ntx, nrx, calls; FILE *in; } mlb;
    Notifier exit;
};

typedef struct Page { uint8_t b[4096]; uint16_t streak[1024]; uint8_t modelled; } Page;

static MiniJade *the_jade;

/* ---------- the register space ---------- */
static int modelled_page(MiniJade *s, uint32_t a)
{
    uint32_t p = a & ~0xFFFu;
    if (p == (s->irc[0] & ~0xFFFu) || p == 0xFFFB0000u || p == 0xFFFB1000u || p == TMR) { return 1; }
    for (int i = 0; i < s->nu; i++) { if (p == (s->u[i].base & ~0xFFFu)) { return 1; } }
    if (s->dma.base && p == s->dma.base) { return 1; }
    if (s->gdc.base && (p == s->gdc.base || p == s->gdc.base + 0x10000 || p == s->gdc.base + 0x12000)) { return 1; }
    for (int i = 0; i < s->ni2c; i++) { if (p == (s->i2c[i].base & ~0xFFFu)) { return 1; } }
    if (s->mlb.base && p == (s->mlb.base & ~0xFFFu)) { return 1; }
    return 0;
}
static Page *page(MiniJade *s, uint32_t a)
{
    uint32_t pn = a >> 12; Page *p = g_hash_table_lookup(s->pages, GUINT_TO_POINTER(pn));
    if (!p) { p = g_new0(Page, 1); p->modelled = modelled_page(s, a); g_hash_table_insert(s->pages, GUINT_TO_POINTER(pn), p); }
    return p;
}
static uint32_t rd32(MiniJade *s, uint32_t a) { return ldl_le_p(page(s, a)->b + (a & 0xFFC)); }
static void wr32(MiniJade *s, uint32_t a, uint32_t v) { stl_le_p(page(s, a)->b + (a & 0xFFC), v); }

/* ---------- interrupt controllers ---------- */
static void irc_update(MiniJade *s)
{
    int any = 0;
    static const int order[3] = {1, 2, 0};
    for (int i = 0; i < 3; i++) {
        int k = order[i]; uint32_t b = s->irc[k], ilm = rd32(s, b + 8) & 0xF; int best = -1, bl = 16;
        for (int src = 0; src < 32; src++) {
            if (s->pend[k] >> src & 1) { int lv = rd32(s, b + 0x30 + 4 * src) & 0xF; if (lv < (int)ilm && lv < bl) { bl = lv; best = src; } }
        }
        if (best >= 0) {
            wr32(s, b, 1); wr32(s, b + 0x0C, bl);
            wr32(s, b + 0x20, (s->irc[0] != 0xFFFE8000u ? (rd32(s, b + 0x1C) & ~3u) : 0x20u) + 4 * best);   /* the kernel takes (VCT - 0x20) / 4 (MINI) */
        } else { wr32(s, b, 0); }
        if (k) { int casc = 7 - k; if (best >= 0) { s->pend[0] |= 1u << casc; } else { s->pend[0] &= ~(1u << casc); } }
        else { any = best >= 0; }
    }
    if (any != s->irqline) { s->irqline = any; qemu_set_irq(s->irq, any); }
}
static void req(MiniJade *s, int k, int src, int on)
{
    uint32_t was = s->pend[k];
    if (on) { s->pend[k] |= 1u << src; } else { s->pend[k] &= ~(1u << src); }
    if (s->pend[k] != was) { irc_update(s); }
}

/* ---------- dual timer ---------- */
static uint64_t now_counts(MiniJade *s) { return muldiv64(qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL), s->tmr.hz, NANOSECONDS_PER_SECOND); }
static void tmr_arm(MiniJade *s)
{
    if (s->tmr.deadline < 0) { timer_del(s->tmr.t); return; }
    timer_mod(s->tmr.t, muldiv64(s->tmr.deadline, NANOSECONDS_PER_SECOND, s->tmr.hz) + 1);
}
static void tmr_fire(void *o)
{
    MiniJade *s = o; uint32_t ctl = rd32(s, TMR + 8);
    if (s->tmr.deadline < 0 || (int64_t)now_counts(s) < s->tmr.deadline) { tmr_arm(s); return; }
    s->tmr.deadline = (ctl & 0x40) && !(ctl & 1) ? (int64_t)now_counts(s) + MAX(rd32(s, TMR), 1) : -1;
    wr32(s, TMR + 0x10, 1);
    if (ctl & 0x20) { wr32(s, TMR + 0x14, 1); s->tmr.fired++; req(s, 0, s->tmr.src, 1); }
    tmr_arm(s);
}

/* ---------- serial ports ---------- */
static Uart *uart_at(MiniJade *s, uint32_t a) { for (int i = 0; i < s->nu; i++) { if (a >= s->u[i].base && a < s->u[i].base + 0x20) { return &s->u[i]; } } return NULL; }
static void uart_update(MiniJade *s, Uart *u)
{
    int has = u->rx->len > 0, want = has && (u->ier & 1), txw = u->thre && (u->ier & 2);
    wr32(s, u->base + 0x14, 0x60 | (has ? 1 : 0));
    wr32(s, u->base + 0x08, want ? 0xC4 : txw ? 0xC2 : 0xC1);
    req(s, u->k, u->src, want || txw);
}

/* ---------- the link to HudRun ---------- */
static int sock_full(int fd, void *b, size_t n, int wr)
{
    uint8_t *p = b;
    while (n) { ssize_t k = wr ? write(fd, p, n) : read(fd, p, n); if (k <= 0) { if (k < 0 && errno == EINTR) { continue; } return -1; } p += k; n -= k; }
    return 0;
}
static void link_gone(MiniJade *s, const char *why)
{
    if (s->link.fd >= 0) { close(s->link.fd); s->link.fd = -1; }
    s->link.peer = INT64_MAX; fprintf(stderr, "jade: link: the other runner is gone (%s)\n", why);
}
static void link_step(void *o)
{
    MiniJade *s = o; int64_t ms = qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL) / 1000000;
    timer_mod(s->link.t, (ms + 1) * 1000000);
    if (s->link.peer == INT64_MAX) { return; }
    if (s->link.fd < 0) {
        struct sockaddr_in sa = { .sin_family = AF_INET, .sin_port = htons(s->link.port), .sin_addr.s_addr = htonl(INADDR_LOOPBACK) };
        for (int i = 0; i < 3000 && s->link.fd < 0; i++) {
            int fd = socket(AF_INET, SOCK_STREAM, 0), one = 1;
            if (connect(fd, (struct sockaddr *)&sa, sizeof sa) == 0) { setsockopt(fd, IPPROTO_TCP, TCP_NODELAY, &one, sizeof one); s->link.fd = fd; break; }
            close(fd); g_usleep(200000);
        }
        if (s->link.fd < 0) { link_gone(s, "no connection"); return; }
        fprintf(stderr, "jade: link: connected at %" PRId64 " ms\n", ms);
    }
    if (ms == s->link.ms) { return; }
    s->link.ms = ms;
    {   GByteArray *tx = s->link.out; GByteArray *msg = g_byte_array_new(); uint8_t h[5];
        if (tx->len > s->link.sent) {
            uint32_t n = tx->len - s->link.sent; h[0] = 'D'; h[1] = n >> 8; h[2] = n;
            g_byte_array_append(msg, h, 3); g_byte_array_append(msg, tx->data + s->link.sent, n); s->link.sent = tx->len; s->link.bout += n;
        }
        h[0] = 'T'; h[1] = ms >> 24; h[2] = ms >> 16; h[3] = ms >> 8; h[4] = ms;
        g_byte_array_append(msg, h, 5);
        if (sock_full(s->link.fd, msg->data, msg->len, 1)) { g_byte_array_free(msg, TRUE); link_gone(s, "write"); return; }
        g_byte_array_free(msg, TRUE);
    }
    while (s->link.peer < ms) {
        uint8_t t, b[4];
        if (sock_full(s->link.fd, &t, 1, 0)) { link_gone(s, "closed"); return; }
        if (t == 'T') { if (sock_full(s->link.fd, b, 4, 0)) { link_gone(s, "closed"); return; } s->link.peer = (int64_t)ldl_be_p(b); }
        else {
            uint8_t *d; uint32_t n;
            if (sock_full(s->link.fd, b, 2, 0)) { link_gone(s, "closed"); return; }
            n = lduw_be_p(b); d = g_malloc(n ? n : 1);
            if (sock_full(s->link.fd, d, n, 0)) { g_free(d); link_gone(s, "closed"); return; }
            g_byte_array_append(s->link.in, d, n); s->link.bin += n; g_free(d);
        }
    }
    if (!s->dma.base) {                   /* a byte link: what came goes to the receiving port */
        for (int i = 0; i < s->nu; i++) {
            if (s->u[i].link && s->link.in->len) { g_byte_array_append(s->u[i].rx, s->link.in->data, s->link.in->len); g_byte_array_set_size(s->link.in, 0); uart_update(s, &s->u[i]); }
        }
    }
}

/* ---------- DMA (BMW F3x link) ---------- */
static void dma_poll(void *o)
{
    MiniJade *s = o; uint32_t b = s->dma.base; int64_t now = qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL);
    timer_mod(s->dma.t, now + 20000);
    for (int t = 0; t < s->dma.np; t++) { if (s->dma.tmoat[t] >= 0 && now >= s->dma.tmoat[t]) { s->dma.tmoat[t] = -1; req(s, s->dma.tmok[t], s->dma.tmos[t], 1); } }
    for (int c = 0; c < 8; c++) {
        uint32_t r = b + 0x10 + 0x10 * c, ca = rd32(s, r), cb = rd32(s, r + 4), sa, da, cnt; int k = -1;
        if (!(cb & 0x70000)) { req(s, 0, s->dma.src + c, 0); }
        if (!(ca & 0x80000000u)) { continue; }
        sa = rd32(s, r + 8); da = rd32(s, r + 12); cnt = (ca & 0xFFFF) + 1;
        for (int p = 0; p < s->dma.np; p++) { if (da == s->dma.ports[p]) { k = p; } }
        if (k >= 0) {                         /* to a port: a record goes over the link */
            uint8_t *blk = g_malloc(cnt + 1); Uart *u = uart_at(s, da); uint8_t h[2];
            blk[0] = u ? u->last : (rd32(s, da) & 0xFF);
            address_space_read(&address_space_memory, sa, MEMTXATTRS_UNSPECIFIED, blk + 1, cnt);
            h[0] = k; h[1] = (cnt + 1) & 0xFF;
            g_byte_array_append(s->link.out, h, 2); g_byte_array_append(s->link.out, blk, cnt + 1); g_free(blk); s->dma.sent++;
        } else {
            uint32_t i = 0; int got = 0;
            for (int p = 0; p < s->dma.np; p++) { if (sa == s->dma.ports[p]) { k = p; } }
            if (k < 0) { continue; }
            while (i + 2 <= s->link.in->len && i + 2 + s->link.in->data[i + 1] <= s->link.in->len) {
                uint32_t ln = s->link.in->data[i + 1];
                if (s->link.in->data[i] == k) {
                    address_space_write(&address_space_memory, da, MEMTXATTRS_UNSPECIFIED, s->link.in->data + i + 2, MIN(ln, cnt));
                    g_byte_array_remove_range(s->link.in, i, 2 + ln); got = 1; break;
                }
                i += 2 + ln;
            }
            if (!got) { continue; }
            if (k < s->dma.np && s->dma.tmo[k]) { s->dma.tmoat[k] = now + (getenv("JADE_DMATMO_US") ? atoi(getenv("JADE_DMATMO_US")) : 1900) * 1000; }
            s->dma.taken++;
        }
        wr32(s, r, ca & 0x7FFF0000u); wr32(s, r + 4, (cb & ~0x70000u) | 0x50000u); s->dma.done++;
        if (cb & 0x80000) { req(s, 0, s->dma.src + c, 1); }
    }
}

/* ---------- graphics controller ---------- */
static int in_ram(MiniJade *s, uint32_t a, uint32_t n)
{
    for (int i = 0; i < s->nram; i++) { if (a >= s->ramb[i] && (uint64_t)a + n <= (uint64_t)s->ramb[i] + s->rams[i]) { return 1; } }
    return 0;
}
static void gdc_update(MiniJade *s)
{
    wr32(s, s->gdc.base + 0x20, s->gdc.ist);
    req(s, s->gdc.k, s->gdc.src, (s->gdc.ist & rd32(s, s->gdc.base + 0x24)) != 0);
}
static void gdc_vsync(void *o)
{
    MiniJade *s = o; int64_t now = qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL);
    timer_mod(s->gdc.vs, now + 16666667);
    if (rd32(s, s->gdc.base + 0x10100) & 0x80000000u) { s->gdc.ist |= 4; s->gdc.frames++; }
    if (rd32(s, s->gdc.base + 0x12100) & 0x80000000u) { s->gdc.ist |= 0x40; s->gdc.frames++; }
    gdc_update(s);
}
static void gdc_list(MiniJade *s)
{
    uint32_t lsa = rd32(s, s->gdc.base + 0x40), lco = rd32(s, s->gdc.base + 0x44), at = 0; int ok = 0;
    static const int64_t off[3] = {0x40000000, 0, -0x10000000};
    for (int i = 0; i < 3 && !ok; i++) { at = (uint32_t)(lsa + off[i]); ok = lco && lco < 0x400000 && in_ram(s, at, lco * 4); }
    s->gdc.lists++;
    if (ok && s->gdc.log) {
        uint32_t h[3] = { cpu_to_le32((uint32_t)(qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL) / 1000)), cpu_to_le32(lsa), cpu_to_le32(lco) };
        uint8_t *w = g_malloc(lco * 4);
        address_space_read(&address_space_memory, at, MEMTXATTRS_UNSPECIFIED, w, lco * 4);
        fwrite(h, 4, 3, s->gdc.log); fwrite(w, 4, lco, s->gdc.log); fflush(s->gdc.log); g_free(w);
    }
    s->gdc.ist |= s->gdc.bit; wr32(s, s->gdc.base + 0x48, 0); gdc_update(s);
}

/* ---------- MediaLB and the MOST interface chip stand-in ---------- */
static void inic_ask(MiniJade *s, const char *line)
{
    char buf[8192]; int n = 0;
    if (s->mlb.fd < 0) { return; }
    if (sock_full(s->mlb.fd, (void *)line, strlen(line), 1) || !fgets(buf, sizeof buf, s->mlb.in)) { close(s->mlb.fd); s->mlb.fd = -1; fprintf(stderr, "jade: INIC stand-in gone\n"); return; }
    n = atoi(buf);
    for (int i = 0; i < n && fgets(buf, sizeof buf, s->mlb.in); i++) {
        int ch = 0; char hx[8000] = ""; GByteArray *m;
        if (sscanf(buf, "%d %7999s", &ch, hx) < 2 || ch < 0 || ch > 3) { continue; }
        m = g_byte_array_new();
        for (int k = 0; hx[2 * k] && hx[2 * k + 1]; k++) { unsigned b; sscanf(hx + 2 * k, "%2x", &b); uint8_t c = b; g_byte_array_append(m, &c, 1); }
        g_queue_push_tail(s->mlb.rxq[ch], m);
    }
}
static void mlb_update(MiniJade *s)
{
    uint32_t b = s->mlb.base, ci = 0;
    for (int n = 0; n < 4; n++) { wr32(s, b + 0x44 + 16 * n, s->mlb.csr[n]); if (s->mlb.csr[n] & 4) { ci |= 1u << n; } }
    wr32(s, b + 0x30, ci);
    if (s->mlb.isr) { s->mlb.want = ci != 0; } else { req(s, s->mlb.k, s->mlb.src, ci != 0); }
}
static void mlb_written(MiniJade *s, uint32_t off, uint32_t v)
{
    int n; uint32_t r;
    if (off < 0x40 || off >= 0x80) { return; }
    n = (off - 0x40) >> 4; r = off & 0xF;
    if (r == 0) { s->mlb.cecr[n] = v; }
    else if (r == 0xC) { s->mlb.cnb[n] = v; }
    else if (r == 4) {
        s->mlb.csr[n] &= ~(v & 0xFFFF);
        if (v & 0x10000) {
            uint32_t a = ((rd32(s, s->mlb.base + 0x28) >> 16) << 16) | (s->mlb.cnb[n] >> 16);
            if (s->mlb.cecr[n] & 0x40000000u) {             /* a transmit buffer: one port message, its length in the first two bytes */
                uint8_t h[2], *d; uint32_t len; GString *line;
                address_space_read(&address_space_memory, a, MEMTXATTRS_UNSPECIFIED, h, 2);
                len = MIN(((uint32_t)h[0] << 8 | h[1]) + 2, 0x400); d = g_malloc(len);
                address_space_read(&address_space_memory, a, MEMTXATTRS_UNSPECIFIED, d, len);
                line = g_string_new(NULL); g_string_append_printf(line, "s %d %" PRId64 " ", n, qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL) / 1000);
                for (uint32_t i = 0; i < len; i++) { g_string_append_printf(line, "%02x", d[i]); }
                g_string_append_c(line, '\n'); inic_ask(s, line->str); g_string_free(line, TRUE); g_free(d);
                s->mlb.done |= 1 << n; s->mlb.ntx++;
            } else { s->mlb.ready[n] = a; }
        }
    }
    mlb_update(s);
}
typedef struct { MiniJade *s; } MlbCall;
static void mlb_call_on_cpu(CPUState *cs, run_on_cpu_data d)
{
    MiniJade *s = d.host_ptr; CPUARMState *env = &s->cpu->env; uint32_t pc = env->regs[15];
    if (s->mlb.active) {                                     /* back at the stub: the routine has returned */
        if (pc != s->mlb.stub) { return; }
        for (int i = 0; i < 16; i++) { env->regs[i] = s->mlb.saved[i]; }
        cpsr_write(env, s->mlb.saved[16], CPSR_NZCV | CPSR_Q | CPSR_GE, CPSRWriteRaw); s->mlb.active = 0; return;
    }
    if (!s->mlb.want || (env->uncached_cpsr & 0x1F) != 0x10 || env->thumb || pc < 0x100000 || pc >= 0x600000) { return; }
    {   uint32_t sp = env->regs[13], base = (sp - 0x1000) & ~7u, stub = base + 0x60, b = cpu_to_le32(0xEAFFFFFEu); uint8_t z[0x80] = {0};
        if (cpu_memory_rw_debug(cs, base, z, sizeof z, true) || cpu_memory_rw_debug(cs, stub, &b, 4, true)) { return; }
        for (int i = 0; i < 16; i++) { s->mlb.saved[i] = env->regs[i]; } s->mlb.saved[16] = cpsr_read(env);
        env->regs[14] = stub; env->regs[13] = base - 0x40; env->regs[15] = s->mlb.isr; s->mlb.stub = stub; s->mlb.active = 1; s->mlb.want = 0; s->mlb.calls++;
    }
}
static void mlb_poll(void *o)
{
    MiniJade *s = o; int64_t now = qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL); int ch = 0;
    timer_mod(s->mlb.t, now + 100000);
    if (now - s->mlb.lasttick >= 1000000) { char l[64]; s->mlb.lasttick = now; snprintf(l, sizeof l, "t %" PRId64 "\n", now / 1000); inic_ask(s, l); }
    for (int n = 0; n < 4; n++) { if (s->mlb.done >> n & 1) { s->mlb.csr[n] |= 4; ch = 1; } } s->mlb.done = 0;
    for (int n = 0; n < 4; n += 2) {
        if (!g_queue_is_empty(s->mlb.rxq[n]) && s->mlb.ready[n] >= 0 && !(s->mlb.csr[n] & 4)) {
            GByteArray *m = g_queue_pop_head(s->mlb.rxq[n]);
            address_space_write(&address_space_memory, s->mlb.ready[n], MEMTXATTRS_UNSPECIFIED, m->data, m->len);
            g_byte_array_free(m, TRUE); s->mlb.ready[n] = -1; s->mlb.csr[n] |= 4; s->mlb.nrx++; ch = 1;
        }
    }
    if (ch) { mlb_update(s); }
    if (s->mlb.isr && (s->mlb.want || s->mlb.active)) { async_run_on_cpu(CPU(s->cpu), mlb_call_on_cpu, RUN_ON_CPU_HOST_PTR(s)); }
}

/* ---------- memory dumps ---------- */
static void do_dumps(MiniJade *s)
{
    for (int i = 0; i < s->ndump; i++) {
        uint8_t *b = g_malloc(s->dump[i].n); g_autofree char *tmp = g_strdup_printf("%s.tmp", s->dump[i].file); FILE *f;
        address_space_read(&address_space_memory, s->dump[i].a, MEMTXATTRS_UNSPECIFIED, b, s->dump[i].n);
        if ((f = fopen(tmp, "wb"))) { fwrite(b, 1, s->dump[i].n, f); fclose(f); rename(tmp, s->dump[i].file); }
        g_free(b);
        if (s->dump_ms) {                                   /* the dump's virtual time in microseconds, in <file>.at (written after the dump) */
            g_autofree char *at = g_strdup_printf("%s.at", s->dump[i].file), *att = g_strdup_printf("%s.at.tmp", s->dump[i].file);
            if ((f = fopen(att, "w"))) { fprintf(f, "%" PRIu64 "\n", (uint64_t)(qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL) / 1000)); fclose(f); rename(att, at); }
        }
    }
}
static void dump_step(void *o) { MiniJade *s = o; do_dumps(s); timer_mod(s->dumpt, qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL) + s->dump_ms * 1000000); }
static void stop_now(void *o) { qemu_system_shutdown_request(SHUTDOWN_CAUSE_HOST_SIGNAL); }

static void at_exit(Notifier *n, void *d)
{
    MiniJade *s = container_of(n, MiniJade, exit);
    do_dumps(s);
    for (int i = 0; i < s->nu; i++) {
        fprintf(stderr, "jade: serial port %08X: %" PRIu64 " bytes taken by the software, %u sent by it\n", s->u[i].base, s->u[i].got, s->u[i].tx->len);
    }
    fprintf(stderr, "jade: timer fired %" PRIu64 " (first load %u, %" PRIu64 " counts a second); link: %" PRIu64 " bytes sent, %" PRIu64 " taken\n",
            s->tmr.fired, s->tmr.firstload, s->tmr.hz, s->link.bout, s->link.bin);
    if (s->dma.base) { fprintf(stderr, "jade: DMA blocks moved: %" PRIu64 " (%" PRIu64 " sent, %" PRIu64 " taken)\n", s->dma.done, s->dma.sent, s->dma.taken); }
    if (s->mlb.base) { fprintf(stderr, "jade: MediaLB: %" PRIu64 " messages sent by the firmware, %" PRIu64 " delivered to it, interrupt routine called %" PRIu64 " times\n", s->mlb.ntx, s->mlb.nrx, s->mlb.calls); }
    if (s->gdc.base) { fprintf(stderr, "jade: display lists: %" PRIu64 ", frames signalled: %" PRIu64 "\n", s->gdc.lists, s->gdc.frames); }
    fprintf(stderr, "jade: stopped at %" PRId64 " ms of virtual time\n", qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL) / 1000000);
}

/* ---------- register access ---------- */
static void pre_read(MiniJade *s, uint32_t a)
{
    Uart *u = uart_at(s, a & ~3u);
    if (u && !(u->lcr & 0x80) && (a & ~3u) == u->base) {        /* the receive register */
        if (u->rx->len) { wr32(s, u->base, u->rx->data[0]); g_byte_array_remove_index(u->rx, 0); u->got++; uart_update(s, u); } else { wr32(s, u->base, 0); }
    }
    if (u && (a & ~3u) == u->base + 8) {                          /* identification: "transmit register empty" is withdrawn by reading it */
        if (u->rx->len && (u->ier & 1)) { wr32(s, a & ~3u, 0xC4); }
        else if (u->thre && (u->ier & 2)) { u->thre = 0; uart_update(s, u); wr32(s, a & ~3u, 0xC2); }
        else { wr32(s, a & ~3u, 0xC1); }
    }
    if (s->mlb.base && (a & ~3u) == s->mlb.base) { wr32(s, s->mlb.base, (rd32(s, s->mlb.base) & ~s->mlb.clr) | s->mlb.set); }   /* DCCR: self-clearing bits gone, status (lock) set */
    if ((a & ~3u) == TMR + 0x24) { wr32(s, TMR + 0x24, (uint32_t)(0xFFFFFFFFu - (uint32_t)now_counts(s))); }
    else if ((a & ~3u) == TMR + 0x04) { int64_t left = s->tmr.deadline >= 0 ? s->tmr.deadline - (int64_t)now_counts(s) : 0; wr32(s, TMR + 4, MAX(left, 0)); }
}
static void post_write(MiniJade *s, uint32_t a, uint32_t v)
{
    Uart *u; uint32_t w = a & ~3u;
    if (w == TMR || w == TMR + 8) {
        uint32_t ctl = rd32(s, TMR + 8), load = rd32(s, TMR);
        if (w == TMR && load && !s->tmr.firstload) { s->tmr.firstload = load; if (s->log) { qemu_log("jade: timer load %u\n", load); } }
        s->tmr.deadline = (ctl & 0x80) && load ? (int64_t)now_counts(s) + load : -1; tmr_arm(s);
    } else if (w == TMR + 0x0C) { wr32(s, TMR + 0x10, 0); wr32(s, TMR + 0x14, 0); req(s, 0, s->tmr.src, 0); }
    for (int t = 0; t < s->dma.np; t++) { if (s->dma.tmo[t] && w == s->dma.tmo[t]) { req(s, s->dma.tmok[t], s->dma.tmos[t], 0); } }
    if (s->gdc.base && w == s->gdc.base + 0x20) { s->gdc.ist &= v; gdc_update(s); }
    else if (s->gdc.base && w == s->gdc.base + 0x24) { gdc_update(s); }
    else if (s->gdc.base && w == s->gdc.base + 0x48 && (v & 1)) { gdc_list(s); }
    for (int i = 0; i < s->ni2c; i++) {
        if (w == s->i2c[i].base + 4) {
            uint32_t b = s->i2c[i].base;
            if ((v & 0x10) && !(v & 1)) { s->i2c[i].bytes++; v |= 1; wr32(s, b + 4, v); wr32(s, b, 0x88); }
            else if (!(v & 0x10)) { wr32(s, b, 0); }
            req(s, s->i2c[i].k, s->i2c[i].src, (v & 1) && (v & 2));
        }
    }
    if (s->mlb.base && w >= s->mlb.base && w < s->mlb.base + 0x400) { mlb_written(s, w - s->mlb.base, v); }
    if ((u = uart_at(s, w))) {
        uint32_t o = w - u->base;
        if (o == 0x0C) { u->lcr = v; }
        else if (o == 0x04 && !(u->lcr & 0x80)) { if ((v & 2) && !(u->ier & 2)) { u->thre = 1; } u->ier = v; }
        else if (o == 0x00 && !(u->lcr & 0x80)) {
            uint8_t c = v; u->last = c; g_byte_array_append(u->tx, &c, 1); u->thre = 1;
            if (!s->dma.base && s->linktx >= 0 && u == &s->u[s->linktx]) { g_byte_array_append(s->link.out, &c, 1); }
        }
        uart_update(s, u);
    }
    for (int k = 0; k < 3; k++) { if (w >= s->irc[k] && w < s->irc[k] + 0x100) { irc_update(s); break; } }
}
static uint64_t any_read(void *o, hwaddr a, unsigned z)
{
    MiniJade *s = o; Page *p = page(s, a); uint32_t off = a & 0xFFF; uint64_t v;
    pre_read(s, a);
    v = z == 4 ? ldl_le_p(p->b + off) : z == 2 ? lduw_le_p(p->b + off) : p->b[off];
    if (!p->modelled) {
        uint16_t *st = &p->streak[off >> 2];
        if (++*st % s->poll == 0) {
            uint64_t m = z == 4 ? 0xFFFFFFFFu : z == 2 ? 0xFFFF : 0xFF; v ^= m;
            if (z == 4) { stl_le_p(p->b + off, v); } else if (z == 2) { stw_le_p(p->b + off, v); } else { p->b[off] = v; }
            if (*st == s->poll && s->log) { qemu_log("jade: pc %08x polls %08x: inverted from here\n", (unsigned)s->cpu->env.regs[15], (unsigned)a); }
            if (*st >= 60000) { *st = 0; }
        }
    }
    return v;
}
static void any_write(void *o, hwaddr a, uint64_t v, unsigned z)
{
    MiniJade *s = o; Page *p = page(s, a); uint32_t off = a & 0xFFF;
    if (z == 4) { stl_le_p(p->b + off, v); } else if (z == 2) { stw_le_p(p->b + off, v); } else { p->b[off] = v; }
    p->streak[off >> 2] = 0;
    post_write(s, a, v);
}
static const MemoryRegionOps any_ops = { .read = any_read, .write = any_write, .endianness = DEVICE_LITTLE_ENDIAN,
    .valid = { .min_access_size = 1, .max_access_size = 4, .unaligned = true }, .impl = { .min_access_size = 1, .max_access_size = 4 } };

/* the ARM926's tightly coupled memory region registers (c9, c1): the firmware sets them; nothing is behind them here */
static uint64_t tcm_read(CPUARMState *env, const ARMCPRegInfo *ri) { return 0; }
static void tcm_write(CPUARMState *env, const ARMCPRegInfo *ri, uint64_t v) { }
static const ARMCPRegInfo tcm_regs[] = {
    { .name = "JADE_TCM", .cp = 15, .crn = 9, .crm = 1, .opc1 = 0, .opc2 = CP_ANY, .access = PL1_RW, .type = ARM_CP_NO_RAW,
      .readfn = tcm_read, .writefn = tcm_write },
};

static GPtrArray *split(const char *e) { GPtrArray *r = g_ptr_array_new(); if (e && *e) { char **v = g_strsplit(e, ",", -1); for (int i = 0; v[i]; i++) { if (*v[i]) { g_ptr_array_add(r, g_strdup(v[i])); } } g_strfreev(v); } return r; }

static void minijade_init(MachineState *machine)
{
    MiniJade *s = MINIJADE(machine); MemoryRegion *sys = get_system_memory(); Object *cpu; const char *e; GPtrArray *l;
    uint32_t low = getenv("JADE_LOW") ? strtoul(getenv("JADE_LOW"), NULL, 16) : 0x40000000u;
    the_jade = s; s->pages = g_hash_table_new(NULL, NULL);
    s->poll = getenv("JADE_POLL") ? atoi(getenv("JADE_POLL")) : 3000; s->log = getenv("JADE_LOG") ? atoi(getenv("JADE_LOG")) : 0;
    s->irc[0] = getenv("JADE_IRC0") ? strtoul(getenv("JADE_IRC0"), NULL, 16) : 0xFFFE8000u; s->irc[1] = 0xFFFB0000u; s->irc[2] = 0xFFFB1000u;

    cpu = object_new(ARM_CPU_TYPE_NAME("arm926"));
    qdev_realize(DEVICE(cpu), NULL, &error_fatal); s->cpu = ARM_CPU(cpu);
    define_arm_cp_regs(s->cpu, tcm_regs);
    s->irq = qdev_get_gpio_in(DEVICE(cpu), ARM_CPU_IRQ);

    {   g_autofree char *def = g_strdup_printf("%x:%x,%x:%x", 0x40000000u, 0x8000000u, 0x1000000u, 0x100000u);   /* SDRAM, the chip's own RAM */
        l = split(getenv("JADE_RAM") ? getenv("JADE_RAM") : def); }
    for (guint i = 0; i < l->len && s->nram < NRAM; i++) {
        unsigned b, z; g_autofree char *nm = g_strdup_printf("jade.ram%d", s->nram);
        if (sscanf(l->pdata[i], "%x:%x", &b, &z) != 2) { continue; }
        memory_region_init_ram(&s->ram[s->nram], NULL, nm, z, &error_fatal); memory_region_add_subregion(sys, b, &s->ram[s->nram]);
        if (b == low) { memory_region_init_alias(&s->low, NULL, "jade.low", &s->ram[s->nram], 0, MIN(z, 0x100000)); memory_region_add_subregion_overlap(sys, 0, &s->low, 1); }
        s->ramb[s->nram] = b; s->rams[s->nram] = z; s->nram++;
    }
    l = split(getenv("JADE_FLASH"));
    for (guint i = 0; i < l->len && s->nflash < NRAM; i++) {
        unsigned b, z; g_autofree char *nm = g_strdup_printf("jade.flash%d", s->nflash);
        if (sscanf(l->pdata[i], "%x:%x", &b, &z) != 2) { continue; }
        memory_region_init_ram(&s->flash[s->nflash], NULL, nm, z, &error_fatal); memory_region_add_subregion(sys, b, &s->flash[s->nflash]);
        memset(memory_region_get_ram_ptr(&s->flash[s->nflash]), 0xFF, z); s->nflash++;
    }
    memory_region_init_io(&s->any, NULL, &any_ops, s, "jade.registers", 0x100000000ull);
    memory_region_add_subregion_overlap(sys, 0, &s->any, -1000);

    s->tmr.src = 14; s->tmr.hz = 41500000; s->tmr.deadline = -1;
    if ((e = getenv("JADE_TIMER"))) { unsigned long long hz = 0; sscanf(e, "%d:%llu", &s->tmr.src, &hz); if (hz) { s->tmr.hz = hz; } }
    s->tmr.t = timer_new_ns(QEMU_CLOCK_VIRTUAL, tmr_fire, s);

    s->link.out = g_byte_array_new(); s->link.in = g_byte_array_new(); s->link.fd = -1; s->link.ms = -1; s->link.peer = -1;
    l = split(getenv("JADE_UART"));
    for (guint i = 0; i < l->len && s->nu < NUART; i++) {
        Uart *u = &s->u[s->nu]; char role[16] = "";
        if (sscanf(l->pdata[i], "%x:%d:%d:%15s", &u->base, &u->k, &u->src, role) < 3) { continue; }
        u->link = !strcmp(role, "link"); u->rx = g_byte_array_new(); u->tx = g_byte_array_new(); s->nu++;
    }
    s->linktx = -1; l = split(getenv("JADE_UARTTX"));
    for (guint i = 0; i < l->len && s->nu < NUART; i++) {
        Uart *u = &s->u[s->nu];
        if (sscanf(l->pdata[i], "%x:%d:%d", &u->base, &u->k, &u->src) < 3) { continue; }
        u->rx = g_byte_array_new(); u->tx = g_byte_array_new(); if (s->linktx < 0) { s->linktx = s->nu; } s->nu++;
    }
    if ((e = getenv("JADE_DMA"))) {
        char ports[256] = ""; sscanf(e, "%x:%d:%255s", &s->dma.base, &s->dma.src, ports);
        l = split(ports); for (guint i = 0; i < l->len && s->dma.np < 4; i++) { s->dma.ports[s->dma.np] = strtoul(l->pdata[i], NULL, 16); s->dma.tmoat[s->dma.np] = -1; s->dma.np++; }
        l = split(getenv("JADE_DMATMO")); for (guint i = 0; i < l->len && i < 4; i++) { sscanf(l->pdata[i], "%x:%d:%d", &s->dma.tmo[i], &s->dma.tmok[i], &s->dma.tmos[i]); }
        s->dma.t = timer_new_ns(QEMU_CLOCK_VIRTUAL, dma_poll, s); timer_mod(s->dma.t, 20000);
    }
    if ((e = getenv("JADE_LINK"))) { s->link.port = atoi(e); s->link.t = timer_new_ns(QEMU_CLOCK_VIRTUAL, link_step, s); timer_mod(s->link.t, 1000000); }
    if ((e = getenv("JADE_GDC"))) {
        s->gdc.bit = 2; sscanf(e, "%x:%d:%d:%x", &s->gdc.base, &s->gdc.k, &s->gdc.src, &s->gdc.bit);
        if (getenv("JADE_GDCLOG")) { s->gdc.log = fopen(getenv("JADE_GDCLOG"), "wb"); }
        s->gdc.vs = timer_new_ns(QEMU_CLOCK_VIRTUAL, gdc_vsync, s); timer_mod(s->gdc.vs, 16666667);
    }
    l = split(getenv("JADE_I2C"));
    for (guint i = 0; i < l->len && s->ni2c < 4; i++) { if (sscanf(l->pdata[i], "%x:%d:%d", &s->i2c[s->ni2c].base, &s->i2c[s->ni2c].k, &s->i2c[s->ni2c].src) == 3) { s->ni2c++; } }
    l = split(getenv("JADE_DUMP"));
    for (guint i = 0; i < l->len && s->ndump < 4; i++) {
        unsigned a, n; char f[512];
        if (sscanf(l->pdata[i], "%x:%x:%511s", &a, &n, f) == 3) { s->dump[s->ndump].a = a; s->dump[s->ndump].n = n; s->dump[s->ndump].file = g_strdup(f); s->ndump++; }
    }
    if ((e = getenv("JADE_DUMP_MS")) && s->ndump) { s->dump_ms = atoll(e); s->dumpt = timer_new_ns(QEMU_CLOCK_VIRTUAL, dump_step, s); timer_mod(s->dumpt, s->dump_ms * 1000000); }
    s->mlb.fd = -1;
    if ((e = getenv("JADE_MLB"))) {
        s->mlb.set = 0x04000000u; sscanf(e, "%x:%d:%d:%x:%x", &s->mlb.base, &s->mlb.k, &s->mlb.src, &s->mlb.clr, &s->mlb.set);
        if (getenv("JADE_MLB_ISR")) { s->mlb.isr = strtoul(getenv("JADE_MLB_ISR"), NULL, 16); }
        for (int n = 0; n < 4; n++) { s->mlb.rxq[n] = g_queue_new(); s->mlb.ready[n] = -1; }
        if ((e = getenv("JADE_INIC"))) {
            struct sockaddr_in sa = { .sin_family = AF_INET, .sin_port = htons(atoi(e)), .sin_addr.s_addr = htonl(INADDR_LOOPBACK) };
            for (int i = 0; i < 100 && s->mlb.fd < 0; i++) {
                int fd = socket(AF_INET, SOCK_STREAM, 0), one = 1;
                if (connect(fd, (struct sockaddr *)&sa, sizeof sa) == 0) { setsockopt(fd, IPPROTO_TCP, TCP_NODELAY, &one, sizeof one); s->mlb.fd = fd; s->mlb.in = fdopen(dup(fd), "r"); break; }
                close(fd); g_usleep(100000);
            }
            if (s->mlb.fd < 0) { fprintf(stderr, "jade: no INIC stand-in on port %s\n", e); }
        }
        s->mlb.t = timer_new_ns(QEMU_CLOCK_VIRTUAL, mlb_poll, s); timer_mod(s->mlb.t, 100000);
    }
    if ((e = getenv("JADE_STOP_MS"))) { s->stop = timer_new_ns(QEMU_CLOCK_VIRTUAL, stop_now, s); timer_mod(s->stop, atoll(e) * 1000000); }
    s->exit.notify = at_exit; qemu_add_exit_notifier(&s->exit);
    for (int k = 0; k < 3; k++) { page(s, s->irc[k]); }
}

static void minijade_class_init(ObjectClass *oc, const void *data)
{
    MachineClass *mc = MACHINE_CLASS(oc);
    mc->desc = "Fujitsu MB86R0x (Jade) cluster ARM side, MINI F5x / BMW F3x (ARM926)";
    mc->init = minijade_init; mc->max_cpus = 1; mc->ignore_memory_transaction_failures = true; mc->no_parallel = 1; mc->no_floppy = 1; mc->no_cdrom = 1;
}
static const TypeInfo minijade_typeinfo = { .name = TYPE_MINIJADE, .parent = TYPE_MACHINE, .class_init = minijade_class_init,
    .instance_size = sizeof(MiniJade), .interfaces = arm_machine_interfaces };
static void minijade_register(void) { type_register_static(&minijade_typeinfo); }
type_init(minijade_register)
