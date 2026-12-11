/*
 * SPDX-License-Identifier: GPL-2.0-or-later
 * MINI digital cluster (IC_MID-G3_5) graphics unit: an i.MX6 board for QEMU.
 * Built into QEMU by boards/qemu/build.sh (copied to hw/arm/minidig.c).
 * Based on QEMU's hw/arm/sabrelite.c (GPL-2.0-or-later).
 *
 * Beyond QEMU's i.MX6 SoC: NOR flash at 08000000 (RAM-backed, filled with -device loader), a NAND chip behind the GPMI
 * controller (PIO mode), the SDMA taking channel 0 commands as done, and logging stand-ins for APBH DMA and BCH.
 * Environment: MINIDIG_NAND = NAND image file, made if missing and written to (65536 pages of 2048 data + 64 spare bytes; the 12
 * metadata bytes of the BCH layout are the first spare bytes). The kernel's driver swaps data byte 1997 with metadata byte 0
 * (the bad block mark's place in the raw page), so in the file these two are swapped, MINIDIG_LOG = 1 to log NAND operations.
 */
#include "qemu/osdep.h"
#include <zlib.h>
#include "qapi/error.h"
#include "hw/block/flash.h"
#include "hw/arm/fsl-imx6.h"
#include "hw/arm/boot.h"
#include "hw/arm/machines-qom.h"
#include "hw/core/boards.h"
#include "hw/core/qdev-properties.h"
#include "qemu/error-report.h"
#include "qemu/log.h"
#include "system/address-spaces.h"
#include "system/system.h"
#include "system/qtest.h"
#include "hw/misc/unimp.h"
#include "qemu/timer.h"
#include "qemu/main-loop.h"
#include "system/reset.h"
#include "hw/core/irq.h"
#include <sys/socket.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <arpa/inet.h>

#define PAGE 2048
#define OOB 64
#define PPB 64
#define NPAGES (0x08000000 / PAGE)          /* 128 MB */

typedef struct MiniDig MiniDig;
typedef struct GpuCore {
    MiniDig *s; const char *name; uint32_t model, rev, feat[6]; uint32_t r[0x400]; MemoryRegion mr;
    QEMUTimer *timer; qemu_irq irq; int running; uint32_t pc, pending, ret[8]; int nret;
    uint64_t ncmd, nstate, ndraw;
    uint32_t *st;                            /* the states as loaded by the command stream (index = address / 4) */
    FILE *trace; struct { uint32_t a, n, crc; } seen[8192];
} GpuCore;

struct MiniDig {
    MachineState parent;
    FslIMX6State soc;
    MemoryRegion nor, gpmi, apbh, bch, sdma;
    GpuCore gpu[3];
    MemoryRegion mlb; uint32_t mlb_r[0x400];
    struct Mlb { uint32_t ctr[0x90][4], acsr0, acmr0; int page[64], fd; FILE *in; GQueue *rxq[2]; QEMUTimer *t; qemu_irq irq; uint64_t ntx, nrx; int burst; int64_t lasttick, lastgic, tick_ns; } mx;
    struct Ipu { MiniDig *s; const char *name; uint32_t *r; MemoryRegion mr; qemu_irq irq; QEMUTimer *timer; uint64_t frames;
        uint8_t *cap; size_t capn, caplast; uint64_t capframes; uint32_t caphold, capeba; char *capfile; uint64_t capino; int caplive; } ipu[2];
    QEMUTimer *kick, *boot; int kick_level; qemu_irq req;
    struct Vpu { MiniDig *s; uint32_t r[0x1000]; MemoryRegion mr; qemu_irq irq; int log, pending, nfb, lastfb;
        uint32_t bb, bbsize, w, h, stride, fb[32][3], npic, missing, nstore; uint8_t *store; } vpu;
    struct Spi { MiniDig *s; int n; uint32_t r[16]; MemoryRegion mr; qemu_irq irq; uint32_t tx[64], rx[64]; int ntx, nrx; } spi[5];
    QEMUTimer *link; FILE *link_in, *link_out; long link_pos;
    /* GPMI + NAND */
    uint32_t g[0x40];
    uint32_t left;                           /* bytes left in the running transfer */
    int mode, ale_cle;
    uint8_t *nand;                           /* NPAGES * (PAGE + OOB) */
    uint8_t cmd, addr[8]; int naddr;
    uint8_t out[PAGE + OOB + 16]; uint32_t outlen, outpos;
    uint8_t in[PAGE + OOB + 16]; uint32_t inlen;
    uint32_t row;                            /* page in the output buffer; reading past its end goes on with the next page */
    uint8_t status;
    int log;
    /* SDMA */
    uint32_t sd[0x100];
    qemu_irq sdma_irq, apbh_irq, bch_irq;
    int cmp_fail;
    uint32_t apbh_r[0x200], bch_r[0x80];
};

#define TYPE_MINIDIG MACHINE_TYPE_NAME("minidig")
OBJECT_DECLARE_SIMPLE_TYPE(MiniDig, MINIDIG)

#define LOG(s, ...) do { if ((s)->log) { qemu_log(__VA_ARGS__); } } while (0)

/* ---- NAND chip ---- */
static uint32_t nand_row(MiniDig *s, int from) { return s->addr[from] | s->addr[from + 1] << 8 | s->addr[from + 2] << 16; }

static void nand_load(MiniDig *s, uint32_t row, uint32_t col)
{
    s->row = row % NPAGES; memcpy(s->out, s->nand + (size_t)s->row * (PAGE + OOB), PAGE + OOB);
    s->outlen = PAGE + OOB; s->outpos = MIN(col, PAGE + OOB);
}
static uint8_t nand_out(MiniDig *s)
{
    uint8_t b = s->outpos < s->outlen ? s->out[s->outpos++] : 0xFF;
    if (s->outlen == PAGE + OOB && s->outpos > PAGE && !getenv("MINIDIG_NANDID")) { b = 0xFF; }   /* raw spare bytes: no bad block marks (the MINI's spare bytes kept here are the BCH metadata); with MINIDIG_NANDID (G30 High: its file system keeps checksums and error correction codes there) they are read as they are */
    if (s->outlen == PAGE + OOB && s->outpos == s->outlen && (s->cmd == 0x30 || s->cmd == 0x31)) { nand_load(s, s->row + 1, 0); }
    return b;
}

static void nand_command(MiniDig *s, uint8_t c)
{
    static uint8_t id[8] = { 0xC2, 0xF1, 0x80, 0x95, 0x02, 0, 0, 0 };   /* Macronix MX30LF1G: the only chip the MINI's kernel knows; 128 MB, 2K page, 64 OOB */
    static int idset;
    if (!idset) { const char *e = getenv("MINIDIG_NANDID"); unsigned b;   /* MINIDIG_NANDID=<hex bytes>: another chip's id (G30 High: Spansion, 01 F1 00 1D) */
        idset = 1; for (int i = 0; e && i < 8 && sscanf(e + 2 * i, "%2x", &b) == 1; i++) { id[i] = b; } }
    uint32_t row, col;
    switch (c) {
    case 0xFF: s->status = 0xE0; s->outlen = 0; LOG(s, "nand: reset\n"); break;
    case 0x90: case 0x00: case 0x80: case 0x60: case 0xEC: case 0xEE: case 0xEF: case 0x05: case 0x85:
        if (c == 0x80) { s->inlen = 0; }
        s->naddr = 0; memset(s->addr, 0, sizeof(s->addr)); break;
    case 0x70: s->out[0] = s->status; s->outlen = 1; s->outpos = 0; break;
    case 0x30: case 0x31:                     /* 31: the kernel's driver reads a whole block after it, page by page, and ends with 34 */
        col = s->addr[0] | s->addr[1] << 8; row = nand_row(s, 2) % NPAGES; nand_load(s, row, col);
        LOG(s, "nand: read page %x (block %x) col %x\n", row, row / PPB, col); break;
    case 0x34: s->outlen = 0; return;
    case 0xE0:
        s->outpos = MIN((uint32_t)(s->addr[0] | s->addr[1] << 8), PAGE + OOB); break;
    case 0x10:
        col = s->addr[0] | s->addr[1] << 8; row = nand_row(s, 2) % NPAGES;
        for (uint32_t i = 0; i < s->inlen && col + i < PAGE + OOB; i++) { s->nand[(size_t)row * (PAGE + OOB) + col + i] &= s->in[i]; }
        LOG(s, "nand: program page %x col %x len %x\n", row, col, s->inlen); s->status = 0xE0; break;
    case 0xD0:
        row = nand_row(s, 0) % NPAGES; row -= row % PPB;
        memset(s->nand + (size_t)row * (PAGE + OOB), 0xFF, (size_t)PPB * (PAGE + OOB));
        LOG(s, "nand: erase block %x\n", row / PPB); s->status = 0xE0; break;
    default: LOG(s, "nand: command %02x ?\n", c);
    }
    if (c == 0x90 || c == 0xEC) { memset(s->out, 0, 256); if (c == 0x90) { memcpy(s->out, id, 8); } s->outlen = c == 0x90 ? 8 : 256; s->outpos = 0; }
    s->cmd = c;
}

static void nand_address(MiniDig *s, uint8_t a)
{
    if (s->naddr < 8) { s->addr[s->naddr++] = a; }
    if (s->cmd == 0x90) {
        LOG(s, "nand: read id %02x\n", a);
        if (a == 0x20) { memcpy(s->out, "ONFI", 4); s->outlen = 4; }
        s->outpos = 0;
    }
}

static void gpmi_byte_out(MiniDig *s, uint8_t b)
{
    if (s->ale_cle == 1) { nand_command(s, b); }
    else if (s->ale_cle == 2) { nand_address(s, b); }
    else if (s->inlen < sizeof(s->in)) { s->in[s->inlen++] = b; }
}

static uint64_t gpmi_read(void *o, hwaddr a, unsigned size)
{
    MiniDig *s = o; uint32_t v = 0;
    switch (a & ~3) {
    case 0x00: v = s->g[0]; break;
    case 0xA0:
        for (int i = 0; i < 4 && s->left; i++, s->left--) { v |= (uint32_t)nand_out(s) << (8 * i); }
        if (!s->left) { s->g[0] &= ~0x20000000; }
        break;
    case 0xB0: v = s->mode == 1 && s->left ? 0xFF000001 : 0xFF000005; break;   /* all ready, present; FIFO empty (bit 2) unless a read has bytes waiting - the G30 High's kernel reads by polling */
    case 0xD0: v = 0x05020000; break;
    case 0xF0: v = (s->left - MIN(4u, s->left)) << 16; break;
    default: v = s->g[(a >> 4) & 0x3F];
    }
    return v >> (8 * (a & 3));
}

static void gpmi_write(void *o, hwaddr a, uint64_t v, unsigned size)
{
    MiniDig *s = o; int r = (a >> 4) & 0x3F;
    if ((a & ~3) == 0xA0) {
        for (unsigned i = 0; i < size && s->left; i++, s->left--) { gpmi_byte_out(s, v >> (8 * i)); }
        if (!s->left) { s->g[0] &= ~0x20000000; }
        return;
    }
    switch (a & 0xC) { case 0: s->g[r] = v; break; case 4: s->g[r] |= v; break; case 8: s->g[r] &= ~v; break; default: s->g[r] ^= v; }
    if (r == 0) {
        if (s->g[0] & 0x80000000) { s->g[0] |= 0x40000000; }
        if ((s->g[0] & 0x20000000) && (a & 0xC) != 8) {
            s->mode = (s->g[0] >> 24) & 3; s->ale_cle = (s->g[0] >> 17) & 3; s->left = s->g[0] & 0xFFFF;
            if (s->mode == 3 || !s->left) { s->left = 0; s->g[0] &= ~0x20000000; }
        }
    }
}

static const MemoryRegionOps gpmi_ops = { .read = gpmi_read, .write = gpmi_write, .endianness = DEVICE_LITTLE_ENDIAN,
    .valid = { .min_access_size = 1, .max_access_size = 4 }, .impl = { .min_access_size = 1, .max_access_size = 4 } };

/* ---- logging stand-ins: registers with SET/CLR/TOG, soft reset answers clock gate ---- */
static void reg_write(MiniDig *s, const char *n, uint32_t *r, hwaddr a, uint64_t v)
{
    int i = a >> 4;
    switch (a & 0xC) { case 0: r[i] = v; break; case 4: r[i] |= v; break; case 8: r[i] &= ~v; break; default: r[i] ^= v; }
    LOG(s, "%s: write %03x = %08x\n", n, (unsigned)a, (unsigned)v);
}
static void mem_r(hwaddr a, void *b, int n) { address_space_read(&address_space_memory, a, MEMTXATTRS_UNSPECIFIED, b, n); }
/* ---- BCH: completion flag and interrupt; the page layout registers are only kept ---- */
static void bch_irq_update(MiniDig *s) { qemu_set_irq(s->bch_irq, (s->bch_r[0] & 1) && (s->bch_r[0] & 0x100)); }
static uint64_t bch_read(void *o, hwaddr a, unsigned z) { MiniDig *s = o; return s->bch_r[a >> 4]; }
static void bch_write(void *o, hwaddr a, uint64_t v, unsigned z)
{
    MiniDig *s = o; reg_write(s, "bch", s->bch_r, a, v);
    if ((a >> 4) == 0) { if (s->bch_r[0] & 0x80000000) { s->bch_r[0] |= 0x40000000; } bch_irq_update(s); }
}

/* ---- APBH DMA, channel 0 = GPMI: command chains are run at once ---- */
static void mem_w(hwaddr a, const void *b, int n) { address_space_write(&address_space_memory, a, MEMTXATTRS_UNSPECIFIED, b, n); }
static void apbh_irq_update(MiniDig *s) { qemu_set_irq(s->apbh_irq, (s->apbh_r[1] & 0xF) & (s->apbh_r[1] >> 16)); }

static void apbh_run(MiniDig *s)
{
    uint32_t addr = s->apbh_r[0x11], c[3], pio[8]; int guard = 0;
    while (addr && guard++ < 64) {
        uint32_t cmd, n, xfer, ctrl0, mode, count, meta = (s->bch_r[8] >> 16) & 0xFF; int ecc;
        mem_r(addr, c, 12); cmd = c[1]; n = (cmd >> 12) & 0xF; xfer = cmd >> 16;
        if (n > 8) { n = 8; }
        mem_r(addr + 12, pio, 4 * n);
        for (uint32_t i = 0; i < n && i < 6; i++) { s->g[i] = pio[i]; }
        s->apbh_r[0x10] = addr; s->apbh_r[0x12] = cmd; s->apbh_r[0x13] = c[2];
        ctrl0 = s->g[0]; mode = (ctrl0 >> 24) & 3; count = ctrl0 & 0xFFFF; ecc = (s->g[2] >> 12) & 1;
        LOG(s, "apbh: %08x cmd %08x buf %08x pio %d ctrl0 %08x ecc %08x\n", addr, cmd, c[2], n, n ? ctrl0 : 0, n > 2 ? s->g[2] : 0);
        if ((cmd & 3) == 3) {                                  /* sense: branch when the last compare failed */
            if (s->cmp_fail) { addr = c[2]; s->cmp_fail = 0; continue; }
        } else if (n) {
            if (mode == 0) {
                if (ecc && ((s->g[2] >> 13) & 3) == 1) {      /* encode: page from the payload buffer, metadata from the auxiliary one */
                    mem_r(s->g[4], s->in, PAGE); mem_r(s->g[5], s->in + PAGE, meta); s->inlen = PAGE + meta;
                    s->bch_r[1] = (s->g[2] >> 16) << 20; s->bch_r[0] |= 1; bch_irq_update(s);
                } else {
                    uint8_t b[PAGE + OOB + 16]; uint32_t m = MIN(xfer, (uint32_t)sizeof(b));
                    mem_r(c[2], b, m);
                    for (uint32_t i = 0; i < m; i++) {
                        s->ale_cle = (ctrl0 >> 17) & 3;
                        if (s->ale_cle == 1 && (ctrl0 & 0x10000) && i) { s->ale_cle = 2; }
                        gpmi_byte_out(s, b[i]);
                    }
                }
            } else if (mode == 1) {
                if (ecc) {                                     /* decode: page to the payload buffer, metadata and block states to the auxiliary */
                    uint8_t st[8]; int erased = 1, nb = ((s->bch_r[8] >> 24) & 0xFF) + 1;
                    for (int i = 0; i < PAGE + meta; i++) { if (s->out[i] != 0xFF) { erased = 0; break; } }
                    mem_w(s->g[4], s->out, PAGE); mem_w(s->g[5], s->out + PAGE, meta);
                    memset(st, erased ? 0xFF : 0, 8); mem_w(s->g[5] + ((meta + 3) & ~3), st, MIN(nb, 8));
                    s->bch_r[1] = (erased ? 0xFF10 : 0) | (s->g[2] >> 16) << 20; s->bch_r[0] |= 1; bch_irq_update(s);
                    if (s->outlen == PAGE + OOB) { nand_load(s, s->row + 1, 0); }
                } else {
                    uint8_t b[PAGE + OOB + 16]; uint32_t m = MIN(MAX(xfer, count), (uint32_t)sizeof(b));
                    for (uint32_t i = 0; i < m; i++) { b[i] = nand_out(s); }
                    if ((cmd & 3) == 1) { mem_w(c[2], b, m); }
                }
            } else if (mode == 2) {
                uint8_t b = nand_out(s);
                s->cmp_fail = ((b ^ s->g[1]) & (s->g[1] >> 16) & 0xFF) != 0;
            }
        }
        if (cmd & 8) { s->apbh_r[1] |= 1; }
        if (cmd & 0x40) { if (s->apbh_r[0x14] & 0xFF0000) { s->apbh_r[0x14] -= 0x10000; } }
        if (!(cmd & 4)) { break; }
        addr = c[0];
    }
    s->apbh_r[0x11] = 0; apbh_irq_update(s);
}

static uint64_t apbh_read(void *o, hwaddr a, unsigned z) { MiniDig *s = o; return s->apbh_r[a >> 4]; }
static void apbh_write(void *o, hwaddr a, uint64_t v, unsigned z)
{
    MiniDig *s = o; int r = a >> 4;
    if (r == 0x14) { s->apbh_r[r] = (s->apbh_r[r] & ~0xFFu) | ((v & 0xFF) << 16); LOG(s, "apbh: start %08x\n", s->apbh_r[0x11]); apbh_run(s); return; }
    reg_write(s, "apbh", s->apbh_r, a, v);
    if (r == 0 && (s->apbh_r[0] & 0x80000000)) { s->apbh_r[0] |= 0x40000000; }
    if (r == 3) { s->apbh_r[3] &= 0xFFFF; }                    /* channel resets are done at once */
    if (r == 1) { apbh_irq_update(s); }
}
static const MemoryRegionOps apbh_ops = { .read = apbh_read, .write = apbh_write, .endianness = DEVICE_LITTLE_ENDIAN,
    .impl = { .min_access_size = 4, .max_access_size = 4 } };
static const MemoryRegionOps bch_ops = { .read = bch_read, .write = bch_write, .endianness = DEVICE_LITTLE_ENDIAN,
    .impl = { .min_access_size = 4, .max_access_size = 4 } };

/* ---- SDMA: channel 0 commands are taken as done ---- */
static uint64_t sdma_read(void *o, hwaddr a, unsigned z) { MiniDig *s = o; return s->sd[(a >> 2) & 0xFF]; }
static void sdma_write(void *o, hwaddr a, uint64_t v, unsigned z)
{
    MiniDig *s = o; int r = (a >> 2) & 0xFF;
    if (a != 0x04 && a != 0x0C) { LOG(s, "sdma: write %03x = %08x\n", (unsigned)a, (unsigned)v); }
    else if (a == 0x0C && (v & ~1u)) { LOG(s, "sdma: start channels %08x\n", (unsigned)v); }
    switch (a) {
    case 0x04: s->sd[1] &= ~v; if (!s->sd[1]) { qemu_irq_lower(s->sdma_irq); } break;       /* INTR, write 1 to clear */
    case 0x0C:                                                                             /* HSTART */
        if (v & 1) {
            uint32_t ccb = s->sd[0], bd, w;
            address_space_read(&address_space_memory, ccb + 4, MEMTXATTRS_UNSPECIFIED, &bd, 4);
            address_space_read(&address_space_memory, bd, MEMTXATTRS_UNSPECIFIED, &w, 4);
            w &= ~0x10000; address_space_write(&address_space_memory, bd, MEMTXATTRS_UNSPECIFIED, &w, 4);
            LOG(s, "sdma: channel 0 command %02x count %x\n", w >> 24, w & 0xFFFF);
            s->sd[1] |= 1; qemu_irq_raise(s->sdma_irq);
        }
        break;
    default: s->sd[r] = v;
    }
}
static const MemoryRegionOps sdma_ops = { .read = sdma_read, .write = sdma_write, .endianness = DEVICE_LITTLE_ENDIAN,
    .impl = { .min_access_size = 4, .max_access_size = 4 } };

/* ---- Vivante 3D and 2D cores, first step: identity and "idle", everything else is kept and logged ---- */
/* GPU address -> CPU physical: below 80000000 the memory base (register 041C) is added (not on cores with the newer memory
 * controller, minor feature bit 22: the driver gives those physical addresses); above, the page table (register 0400,
 * one word per 4 KB page) is used */
static void mem_r(hwaddr a, void *b, int n);
static hwaddr gpu_phys(GpuCore *g, uint32_t a)
{
    uint32_t e;
    if (!(a & 0x80000000)) { return (hwaddr)a + ((g->feat[1] & 0x00400000) ? 0 : g->r[0x41C >> 2]); }   /* "MC20" cores take physical addresses */
    mem_r((hwaddr)g->r[0x400 >> 2] + ((a & 0x7FFFFFFF) >> 12) * 4, &e, 4);
    return (hwaddr)(e & ~0xFFFu) + (a & 0xFFF);
}
static void gpu_irq_update(GpuCore *g) { qemu_set_irq(g->irq, (g->pending & g->r[0x014 >> 2]) != 0); }

/* ---- trace for an off-line renderer (MINIDIG_GPUTRACE=<prefix>, files <prefix>.gpu3d / .gpu2d; hmiemu/run/vivrender.py) ----
 * records: 'S' address/4, count (bit 31: the values are 16.16 fixed point), values (LOAD_STATE) | 'D' address, word count, the draw command's words |
 * 'M' GPU address, length, bytes: memory the draw reads (vertex and index streams, level 0 of the bound textures), written
 * before the 'D' record and only when it differs from what was written for that address before */
static void gpu_mem(GpuCore *g, uint32_t a, uint8_t *b, uint32_t n)
{
    while (n) { uint32_t k = MIN(n, 0x1000 - (a & 0xFFF)); mem_r(gpu_phys(g, a), b, k); a += k; b += k; n -= k; }
}
static void trace_mem(GpuCore *g, uint32_t a, uint32_t n)
{
    if (!a || !n || n > (64u << 20)) { return; }
    g_autofree uint8_t *b = g_malloc(n); gpu_mem(g, a, b, n);
    uint32_t c = crc32(0, b, n), h = ((a >> 6) ^ (a >> 19)) & 8191;
    if (g->seen[h].a == a && g->seen[h].n == n && g->seen[h].crc == c) { return; }
    g->seen[h].a = a; g->seen[h].n = n; g->seen[h].crc = c;
    uint32_t hd[2] = { a, n }; fputc('M', g->trace); fwrite(hd, 4, 2, g->trace); fwrite(b, 1, n, g->trace);
}
static void trace_draw(GpuCore *g, const uint32_t *w, int nw)
{
    uint32_t op = w[0] >> 27, type, start, count, nv, maxv = 0, idx = 0, off = 0;
    if (op == 0xC) { type = (w[0] >> 16) & 0xF; idx = (w[0] >> 20) & 1; nv = w[1] & 0xFFFFFF; start = w[2]; }
    else { type = w[1] & 0xF; start = w[2]; count = w[3]; idx = op == 6; off = op == 6 ? w[4] : 0;
           nv = type == 4 ? count * 3 : type == 5 || type == 6 ? count + 2 : type == 2 ? count * 2 : type == 3 ? count + 1 : count; }
    if (idx) {                                 /* index stream: base 0644, control 0648 (type in bits 1:0) */
        uint32_t z = 1u << (g->st[0x192] & 3), base = g->st[0x191] + start * z; if (z > 4) { z = 4; }
        if (nv && nv < (1u << 22)) {
            g_autofree uint8_t *b = g_malloc(nv * z); gpu_mem(g, base, b, nv * z);
            for (uint32_t i = 0; i < nv; i++) { uint32_t v = z == 1 ? b[i] : z == 2 ? b[2 * i] | b[2 * i + 1] << 8 : ldl_le_p(b + 4 * i);
                if (v != 0xFFFFFFFF && v != 0xFFFF + 0u * z && v > maxv) { maxv = v; } }
            trace_mem(g, base, nv * z);
        }
        maxv += off;
    } else { maxv = start + nv; }
    if (maxv < (1u << 22)) {
        uint32_t one = g->st[0x194] & 0xFF; if (g->st[0x193] && one) { trace_mem(g, g->st[0x193], (maxv + 1) * one); }
        for (int i = 0; i < 8; i++) { uint32_t stride = g->st[0x1A8 + i] & 0xFF; if (g->st[0x1A0 + i] && stride) { trace_mem(g, g->st[0x1A0 + i], (maxv + 1) * stride); } }
    }
    for (int i = 0; i < 12; i++) {             /* samplers: config 2000, size 2040, level addresses 2400 */
        uint32_t cfg = g->st[0x800 + i], sz = g->st[0x810 + i], tw = sz & 0xFFFF, th = sz >> 16;
        tw = (tw + 15) & ~15u; th = (th + 3) & ~3u;                                  /* stored in 4 x 4 tiles, rows of 16 pixels' multiple */
        if ((cfg & 7) && tw && th) { trace_mem(g, g->st[0x900 + i], tw * th * 4 * ((cfg & 7) == 5 ? 6 : 1)); }
    }
    uint32_t hd[2] = { g->pc, nw }; fputc('D', g->trace); fwrite(hd, 4, 2, g->trace); fwrite(w, 4, nw, g->trace);
}

/* the command processor (front end): runs the stream until a WAIT or END; events (state 0E01) become interrupts */
/* The resolve engine's "YUV 4:2:0 tiler" (states 1678 enable, 167C height << 16 | width, 1680 / 1688 / 1690 the Y, U and V planes with
 * their strides at 1684 / 168C / 1694, 1698 the destination, 169C its stride): a planar video picture (the video decoder's frame
 * buffer) becomes a packed Y U Y V texture when the resolve is started. The MINI digital cluster's clip player uses it for every picture. */
static void mem_w(hwaddr a, const void *b, int n);
static void gpu_tile420(GpuCore *g)
{
    uint32_t w = g->st[0x59F] & 0xFFFF, h = g->st[0x59F] >> 16, ys = g->st[0x5A1], us = g->st[0x5A3], vs = g->st[0x5A5], ds = g->st[0x5A7];
    if (!w || !h || w > 4096 || h > 4096 || ds < 2 * w) { return; }
    g_autofree uint8_t *y = g_malloc(w), *u = g_malloc(w), *v = g_malloc(w), *o = g_malloc0(ds);
    if (getenv("MINIDIG_TILELOG")) { uint8_t t[4]; gpu_mem(g, g->st[0x5A0] + (h / 2) * ys + w / 2, t, 4); LOG(g->s, "%s: tiler %u x %u, Y %08x -> %08x (physical %08x -> %08x), middle %02x %02x %02x %02x\n", g->name, w, h, g->st[0x5A0], g->st[0x5A6], (unsigned)gpu_phys(g, g->st[0x5A0]), (unsigned)gpu_phys(g, g->st[0x5A6]), t[0], t[1], t[2], t[3]); }
    for (uint32_t r = 0; r < h; r++) {
        gpu_mem(g, g->st[0x5A0] + r * ys, y, w); gpu_mem(g, g->st[0x5A2] + (r / 2) * us, u, (w + 1) / 2); gpu_mem(g, g->st[0x5A4] + (r / 2) * vs, v, (w + 1) / 2);
        for (uint32_t x = 0; x < w; x++) { o[2 * x] = y[x]; o[2 * x + 1] = (x & 1) ? v[x / 2] : u[x / 2]; }
        for (uint32_t k = 0; k < ds; ) { uint32_t a = g->st[0x5A6] + r * ds + k, n = MIN(ds - k, 0x1000 - (a & 0xFFF)); mem_w(gpu_phys(g, a), o + k, n); k += n; }
    }
}
static void gpu_step(void *o)
{
    GpuCore *g = o; MiniDig *s = g->s; int budget = 20000;
    while (g->running && budget-- > 0) {
        uint32_t w[2], op, n; hwaddr p = gpu_phys(g, g->pc);
        mem_r(p, w, 8); op = w[0] >> 27; g->ncmd++;
        if (op == 1) {
            uint32_t st = w[0] & 0xFFFF, v; n = (w[0] >> 16) & 0x3FF; if (!n) { n = 1024; }
            for (uint32_t i = 0; i < n; i++) {
                mem_r(gpu_phys(g, g->pc + 4 + 4 * i), &v, 4); g->nstate++; g->st[(st + i) & 0xFFFF] = v;
                if (g->trace) { if (!i) { uint32_t hd[2] = { st, n | (w[0] & 0x04000000) << 5 }; fputc('S', g->trace); fwrite(hd, 4, 2, g->trace); } fwrite(&v, 4, 1, g->trace); }
                if (st + i == 0x0580 && v == 0xBADABEEB && (g->st[0x59E] & 1)) { gpu_tile420(g); }
                if (st + i == 0x0E01) { g->pending |= 1u << (v & 0x1F); LOG(s, "%s: event %d\n", g->name, v & 0x1F); }
            }
            g->pc += 4 * ((n + 2) & ~1u);
        } else if (op == 2) { g->running = 0; LOG(s, "%s: END at %08x\n", g->name, g->pc); g->pc += 8;
        } else if (op == 7) { g->pc += 8; break;
        } else if (op == 8) { if (w[1] != g->pc - 8) { LOG(s, "%s: link %08x -> %08x\n", g->name, g->pc, w[1]); } g->pc = w[1];
        } else if (op == 0xA) { if (g->nret < 8) { g->ret[g->nret++] = g->pc + 8; } g->pc = w[1];
        } else if (op == 0xB) { g->pc = g->nret ? g->ret[--g->nret] : g->pc + 8;
        } else if (op == 5 || op == 6 || op == 0xC) {        /* draw, draw indexed (6 words), draw instanced */
            uint32_t d[6]; int nw = op == 6 ? 6 : 4; gpu_mem(g, g->pc, (uint8_t *)d, 4 * nw); g->ndraw++;
            if (g->trace) { trace_draw(g, d, nw); }
            LOG(s, "%s: draw %08x %08x %08x %08x at %08x\n", g->name, d[0], d[1], d[2], d[3], g->pc); g->pc += 4 * nw;
        } else if (op == 4) { n = (w[0] >> 8) & 0xFF; g->ndraw++; LOG(s, "%s: 2D draw, %d rectangles at %08x\n", g->name, n, g->pc);
            if (g->trace) { uint32_t nw = 2 + 2 * n + (((w[0] >> 16) & 0x7FF) + 1 & ~1u), hd[2] = { g->pc, nw };
                g_autofree uint8_t *b = g_malloc(4 * nw); gpu_mem(g, g->pc, b, 4 * nw); fputc('D', g->trace); fwrite(hd, 4, 2, g->trace); fwrite(b, 4, nw, g->trace); }
            g->pc += 8 + 8 * n + 4 * (((w[0] >> 16) & 0x7FF) + 1 & ~1u);
        } else if (op == 3 || op == 9 || op == 0xD) { g->pc += 8;
        } else { LOG(s, "%s: command %08x %08x at %08x ? (stream stopped)\n", g->name, w[0], w[1], g->pc); g->running = 0; }
    }
    gpu_irq_update(g);
    if (g->trace) { fflush(g->trace); }
    if (g->running) { timer_mod(g->timer, qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL) + 200000); }
}

static uint64_t gpu_read(void *o, hwaddr a, unsigned z)
{
    GpuCore *g = o; MiniDig *s = g->s; uint32_t v = g->r[a >> 2];
    switch (a) {
    case 0x000: v |= 0x30000; break;           /* clock control: 3D and 2D idle */
    case 0x004: v = 0x7FFFFFFF; break;         /* all modules idle */
    case 0x020: v = g->model; break;
    case 0x024: v = g->rev; break;
    case 0x01C: v = g->feat[0]; break;         /* features, minor features 0..3, specs: see the board's init */
    case 0x034: v = g->feat[1]; break;
    case 0x074: v = g->feat[2]; break;
    case 0x084: v = g->feat[3]; break;
    case 0x088: v = g->feat[4]; break;
    case 0x048: v = g->feat[5]; break;
    case 0x010: v = g->pending; g->pending = 0; gpu_irq_update(g); break;
    case 0x664: v = g->pc; break;
    }
    if ((a != 0x004 && a != 0x000 && a != 0x664 && a != 0x010) || g->model == 0x355) { LOG(s, "%s: read %03x = %08x\n", g->name, (unsigned)a, v); }
    return v;
}
static void gpu_write(void *o, hwaddr a, uint64_t v, unsigned z)
{
    GpuCore *g = o; MiniDig *s = g->s; g->r[a >> 2] = v;
    if ((a != 0x000 && a != 0x104 && a != 0x10C) || g->model == 0x355) { LOG(s, "%s: write %03x = %08x\n", g->name, (unsigned)a, (unsigned)v); }
    if (a == 0x658 && (v & 0x10000)) { g->running = 1; g->pc = g->r[0x654 >> 2]; g->nret = 0; timer_mod(g->timer, qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL) + 200000); }
    if (a == 0x014) { gpu_irq_update(g); }
}
static const MemoryRegionOps gpu_ops = { .read = gpu_read, .write = gpu_write, .endianness = DEVICE_LITTLE_ENDIAN,
    .impl = { .min_access_size = 4, .max_access_size = 4 } };

/* ---- display unit (IPUv3), the part from the control module on (IPU base + 200000): registers are kept; every 16.7 ms a
 * frame ends: enabled IDMAC channels (8004 / 8008) get their end-of-frame bits (interrupt status 1 / 2 at 200 / 204, new-frame
 * acknowledge 208 / 20C), double-buffered channels (150 / 154) switch to the other buffer if it was marked ready (268.. /
 * 270..; current buffer at 23C / 240), and the "sync" interrupt is raised for what control 1..15 (03C..) enables ---- */
static unsigned cur_pc(void);
static void ipu_irq(struct Ipu *u)
{
    int on = 0;
    for (int i = 0; i < 15; i++) { on |= (u->r[(0x200 + 4 * i) >> 2] & u->r[(0x03C + 4 * i) >> 2]) != 0; }
    qemu_set_irq(u->irq, on);
}
/* Video input (MINIDIG_CAPTURE=<file>[:<hold>], IPU1): while the first camera port is on (configuration bit 0) and IDMAC channel 0
 * (camera port -> memory) is enabled, a picture from the file is laid into the channel's buffer before each end of frame. The
 * file holds raw pictures as the sender puts them on the link, one after the other, each as large as the channel's buffer
 * (lines + 1 times the stride from the channel's parameter memory at 100000: G30 High 480 x 3456 bytes, 1152 x 480 pixels of
 * 3 bytes); each is shown for <hold> frames (default 6, 10 pictures a second) and the file starts over at its end.
 * MINIDIG_CAPLIVE=1: the file is the live input instead (the run's video port writes the newest picture into it by writing a new
 * file and renaming it): it may be missing at start, and it is read again whenever it has been replaced (a new file number). */
static void ipu_capture(struct Ipu *u)
{
    uint32_t *c = &u->r[0x100000 >> 2]; uint32_t lines = ((c[4] >> 10) & 0xFFF) + 1, stride = ((c[11] >> 6) & 0x3FFF) + 1;
    uint32_t eba = (c[8] & 0x1FFFFFFF) << 3; size_t z, n;
    if (u->caplive) {
        struct stat st; gchar *d; gsize len;
        if (!stat(u->capfile, &st) && (uint64_t)st.st_ino != u->capino && g_file_get_contents(u->capfile, &d, &len, NULL)) {
            g_free(u->cap); u->cap = (uint8_t *)d; u->capn = len; u->capino = st.st_ino; u->caplast = (size_t)-1; u->capframes = 0;
        }
    }
    z = (size_t)lines * stride; n = z ? u->capn / z : 0;
    if (!n || !eba) { return; }
    size_t k = (u->capframes++ / u->caphold) % n;
    if (k != u->caplast || eba != u->capeba) { mem_w(eba, u->cap + k * z, z); u->caplast = k; u->capeba = eba; }
}
static void ipu_frame(void *o)
{
    struct Ipu *u = o; uint32_t *r = u->r;
    for (int w = 0; w < 2; w++) {
        uint32_t en = r[(0x8004 + 4 * w) >> 2], db = r[(0x150 + 4 * w) >> 2] & en;
        uint32_t *cur = &r[(0x23C + 4 * w) >> 2], *r0 = &r[(0x268 + 4 * w) >> 2], *r1 = &r[(0x270 + 4 * w) >> 2];
        uint32_t to1 = db & ~*cur & *r1, to0 = db & *cur & *r0;
        *cur = (*cur | to1) & ~to0; *r1 &= ~to1; *r0 &= ~to0;
        r[(0x200 + 4 * w) >> 2] |= en; r[(0x208 + 4 * w) >> 2] |= en;
    }
    r[0x238 >> 2] |= r[0x074 >> 2]; u->frames++;
    if ((u->cap || u->caplive) && (r[0] & 1) && (r[0x8004 >> 2] & 1)) { ipu_capture(u); }
    ipu_irq(u); timer_mod(u->timer, qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL) + 16666667);
}
static uint64_t ipu_read(void *o, hwaddr a, unsigned z)
{
    struct Ipu *u = o; uint32_t v = u->r[a >> 2];
    if (a < 0x200 || a >= 0x23C) { LOG(u->s, "%s: read %06x = %08x (pc %08x)\n", u->name, (unsigned)a, v, cur_pc()); }
    return v;
}
static void ipu_write(void *o, hwaddr a, uint64_t v, unsigned z)
{
    struct Ipu *u = o;
    LOG(u->s, "%s: write %06x = %08x (pc %08x)\n", u->name, (unsigned)a, (unsigned)v, cur_pc());
    if (a >= 0x200 && a < 0x23C) { u->r[a >> 2] &= ~v; ipu_irq(u); return; }          /* interrupt status: write 1 to clear */
    if (a >= 0x23C && a < 0x268) { return; }
    if (a >= 0x268 && a < 0x288) { u->r[a >> 2] |= v; return; }                          /* buffer ready: write 1 to set */
    if (a == 0x0DC) { v &= 0x7FFFFFFF; }                                                 /* memory reset: finished at once */
    u->r[a >> 2] = v;
    if (a >= 0x03C && a < 0x078) { ipu_irq(u); }
}
static const MemoryRegionOps ipu_ops = { .read = ipu_read, .write = ipu_write, .endianness = DEVICE_LITTLE_ENDIAN,
    .impl = { .min_access_size = 4, .max_access_size = 4 } };

/* ---- MediaLB (MLB150) ----
 * The registers are kept. The indirect access (MADR / MCTL / MDAT / MDWE) reaches the channel tables, which are real: CDT 00..3F, ADT 40..7F (one entry
 * per logical channel: word 1 has the two pages' flags, BD in bits 10:0, PS 12, ERR 13, DNE 14, RDY 15, the second page in bits 31:16; words 2 and 3 their
 * buffer addresses), CAT of the MLB side 80..87 and of the host side 88..8F (16 bits a channel: CL 7:0, CT 10:8, CE 11, RNW 12; the host side's RNW is 1 on a
 * receive channel). With MINIDIG_INIC=<tcp port> the buffers the driver hands over are the MOST interface chip stand-in's port messages (hmiemu/ports/inic_server.py,
 * the protocol of boards/qemu/minijade.c): a ready page of a transmit channel is read and sent, the stand-in's answers fill the ready pages of the receive
 * channels (the stand-in is asked for its own messages every MINIDIG_INIC_TICK_MS, 1000), a finished page has DNE set and RDY cleared and sets the channel's bit in ACSR0, which with ACMR0 is interrupt MINIDIG_MLB_IRQ (default SPI 117, the AHB0 interrupt).
 * Without the stand-in the pages stay ready, as before. MINIDIG_MLBLOG=1 logs every access with the program counter. */
static unsigned cur_pc(void) { return current_cpu ? (unsigned)current_cpu->cc->get_pc(current_cpu) : 0; }
static int mlb_sock_full(int fd, void *b, size_t n, int wr)
{
    uint8_t *p = b;
    while (n) { ssize_t k = wr ? write(fd, p, n) : read(fd, p, n); if (k <= 0) { if (k < 0 && errno == EINTR) { continue; } return -1; } p += k; n -= k; }
    return 0;
}
static void mlb_irq(MiniDig *s) { if (s->mx.irq) { qemu_set_irq(s->mx.irq, (s->mx.acsr0 & s->mx.acmr0) != 0); } }
static int mlb_cat(MiniDig *s, int ch) { return (s->mx.ctr[0x88 + (ch >> 3)][(ch & 7) >> 1] >> (16 * (ch & 1))) & 0xFFFF; }
static int mlb_dir(MiniDig *s, int ch) { int c = mlb_cat(s, ch); return !(c & 0x800) ? 0 : (c & 0x1000) ? 2 : 1; }      /* 0 off, 1 transmit, 2 receive */
static int mlb_type(MiniDig *s, int ch) { return (mlb_cat(s, ch) >> 8) & 7; }                                            /* 1 control, 2 asynchronous */
static void inic_ask(MiniDig *s, const char *line)
{
    char buf[8192]; int n;
    if (s->mx.fd < 0) { return; }
    if (mlb_sock_full(s->mx.fd, (void *)line, strlen(line), 1) || !fgets(buf, sizeof buf, s->mx.in)) {
        close(s->mx.fd); s->mx.fd = -1; fprintf(stderr, "minidig: INIC stand-in gone\n"); return;
    }
    n = atoi(buf);
    for (int i = 0; i < n && fgets(buf, sizeof buf, s->mx.in); i++) {
        int ch = 0; char hx[8000] = ""; GByteArray *m;
        if (sscanf(buf, "%d %7999s", &ch, hx) < 2 || (ch != 0 && ch != 2)) { continue; }
        m = g_byte_array_new();
        for (int k = 0; hx[2 * k] && hx[2 * k + 1]; k++) { unsigned b; sscanf(hx + 2 * k, "%2x", &b); uint8_t c = b; g_byte_array_append(m, &c, 1); }
        g_queue_push_tail(s->mx.rxq[ch >> 1], m);
    }
}
static void mlb_rx_pump(MiniDig *s)
{
    for (int ch = 1; ch < 64; ch++) {
        int q = mlb_type(s, ch) - 1; uint32_t *adt = s->mx.ctr[0x40 + ch];
        if (mlb_dir(s, ch) != 2 || q < 0 || q > 1) { continue; }
        while (!g_queue_is_empty(s->mx.rxq[q])) {
            int p = s->mx.page[ch]; uint32_t rdy = p ? 0x80000000u : 0x8000u, bd, len; GByteArray *m;
            if (!(adt[1] & rdy)) { break; }
            /* asynchronous channel: a page completes only when the other one is no longer waiting for the driver (its DNE cleared by the
             * re-arm). On the bus a packet takes its time, so the driver has taken the last page before the next one is done; filled in one
             * go, both pages are done at once and the driver takes page 0 first even when page 1 holds the earlier packet - a MOST High
             * block header in page 1 and its frame in page 0 came out frame first, the frame was dropped and the cluster acknowledged
             * 0 frames ("frames of 700 never acknowledged", docs/families/mini-digital-guidance.md section 13). MINIDIG_MLB_BURST=1: as before. */
            if (q == 1 && !s->mx.burst && (adt[1] & (p ? 0x4000u : 0x40000000u))) { break; }
            m = g_queue_pop_head(s->mx.rxq[q]); bd = ((adt[1] >> (16 * p)) & 0x7FF) + 1; len = MIN(m->len, bd);     /* a message longer than the page (64 bytes on the control channel) is cut: the driver takes only the first two pages of a longer one (tried with continuation pages), so long calls must be sent as several short messages */
            address_space_write(&address_space_memory, adt[2 + p], MEMTXATTRS_UNSPECIFIED, m->data, len);
            adt[1] = (adt[1] & ~rdy) | (p ? 0x40000000u : 0x4000u);
            s->mx.page[ch] ^= 1; s->mx.acsr0 |= 1u << ch; s->mx.nrx++;
            if (s->log) { char hx[100] = ""; for (uint32_t i = 0; i < MIN(len, 40); i++) { sprintf(hx + 2 * i, "%02x", m->data[i]); }
                LOG(s, "mlb: channel %d receives %u bytes into page %d at %08x (of %u; adt %08x %08x %08x): %s\n", ch, len, p, adt[2 + p], m->len, adt[1], adt[2], adt[3], hx); }
            g_byte_array_free(m, TRUE);
        }
    }
    mlb_irq(s);
}
static void mlb_tx(MiniDig *s, int ch)
{
    uint32_t *adt = s->mx.ctr[0x40 + ch]; int t = mlb_type(s, ch);
    for (int guard = 0; guard < 4; guard++) {
        int p = s->mx.page[ch]; uint32_t rdy = p ? 0x80000000u : 0x8000u, ba = adt[2 + p], bd = ((adt[1] >> (16 * p)) & 0x7FF) + 1, len; uint8_t h[2], *d; GString *line;
        if (!(adt[1] & rdy)) { break; }
        address_space_read(&address_space_memory, ba, MEMTXATTRS_UNSPECIFIED, h, 2);
        len = MIN(((uint32_t)h[0] << 8 | h[1]) + 2, bd); d = g_malloc(len);
        address_space_read(&address_space_memory, ba, MEMTXATTRS_UNSPECIFIED, d, len);
        if (s->log) { char hx[100] = ""; for (uint32_t i = 0; i < MIN(len, 40); i++) { sprintf(hx + 2 * i, "%02x", d[i]); }
            LOG(s, "mlb: channel %d sends %u bytes from page %d at %08x: %s\n", ch, len, p, ba, hx); }
        if (s->mx.fd >= 0 && (t == 1 || t == 2)) {
            line = g_string_new(NULL); g_string_append_printf(line, "s %d %" PRId64 " ", t == 1 ? 1 : 3, qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL) / 1000);
            for (uint32_t i = 0; i < len; i++) { g_string_append_printf(line, "%02x", d[i]); }
            g_string_append_c(line, '\n'); inic_ask(s, line->str); g_string_free(line, TRUE);
        }
        g_free(d); s->mx.ntx++;
        adt[1] = (adt[1] & ~rdy) | (p ? 0x40000000u : 0x4000u); s->mx.page[ch] ^= 1; s->mx.acsr0 |= 1u << ch;
    }
    mlb_irq(s);
}
static void mlb_adt_written(MiniDig *s, int ch)
{
    uint32_t *adt = s->mx.ctr[0x40 + ch];
    if (!(adt[1] & 0xC000C000u)) { s->mx.page[ch] = 0; }      /* neither page ready nor done: the channel starts over with page 1 */
    if (s->mx.fd < 0) { return; }
    if (mlb_dir(s, ch) == 1) { mlb_tx(s, ch); } else if (mlb_dir(s, ch) == 2) { mlb_rx_pump(s); }
}
static void mlb_poll(void *o)
{
    MiniDig *s = o; int64_t now = qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL);
    timer_mod(s->mx.t, now + 2000000);
    if (getenv("MINIDIG_GICLOG") && now - s->mx.lastgic >= 5000000000LL) {       /* developers: which interrupts has the kernel enabled */
        char b[1200] = ""; GICState *g = &s->soc.a9mpcore.gic; s->mx.lastgic = now;
        for (int i = 32; i < 200 && strlen(b) < 1100; i++) { if (g->irq_state[i].enabled) { sprintf(b + strlen(b), " %d", i - 32); } }
        LOG(s, "gic: enabled SPIs:%s\n", b);
    }
    if (s->mx.fd < 0) { return; }
    if (now - s->mx.lasttick >= s->mx.tick_ns) { char l[64]; s->mx.lasttick = now; snprintf(l, sizeof l, "t %" PRId64 "\n", now / 1000); inic_ask(s, l); }
    mlb_rx_pump(s);
}
static uint64_t mlb_read(void *o, hwaddr a, unsigned z)
{
    MiniDig *s = o; uint32_t v = s->mlb_r[(a >> 2) & 0x3FF];
    if (a == 0xE0) { v |= 1; }
    else if (a == 0x3D0) { v = s->mx.acsr0; if (!(s->mlb_r[0x3C0 >> 2] & 1)) { s->mx.acsr0 = 0; mlb_irq(s); } }                 /* ACTL.SCE = 0: cleared by reading it */
    else if (a == 0x0 && (v & 1) && s->mx.fd >= 0) { v |= 0x80; }                                                               /* MLBC0.MLBLK: the clock is locked once the chip is there */
    if (a != 0xE0 || getenv("MINIDIG_MLBLOG")) { LOG(s, "mlb: read %03x = %08x (pc %08x)\n", (unsigned)a, v, cur_pc()); }
    return v;
}
static void mlb_write(void *o, hwaddr a, uint64_t v, unsigned z)
{
    MiniDig *s = o; uint32_t r = (a >> 2) & 0x3FF;
    if (getenv("MINIDIG_MLBLOG") || a < 0xC0 || a > 0xE4) { LOG(s, "mlb: write %03x = %08x (pc %08x)\n", (unsigned)a, (unsigned)v, cur_pc()); }
    if (a == 0xE4) {                                                                    /* MADR: an access to the tables (bit 31 = write; bit 30 = the data buffer RAM) */
        uint32_t ad = v & 0xFF;
        s->mlb_r[r] = v;
        if (v & 0x40000000u) { return; }
        if (ad >= 0x90) { return; }
        if (v & 0x80000000u) {
            for (int i = 0; i < 4; i++) { uint32_t we = s->mlb_r[(0xD0 >> 2) + i]; s->mx.ctr[ad][i] = (s->mx.ctr[ad][i] & ~we) | (s->mlb_r[(0xC0 >> 2) + i] & we); }
            if (ad >= 0x40 && ad < 0x80) { mlb_adt_written(s, ad - 0x40); }
        } else {
            for (int i = 0; i < 4; i++) { s->mlb_r[(0xC0 >> 2) + i] = s->mx.ctr[ad][i]; }
        }
        return;
    }
    s->mlb_r[r] = v;
    if (a == 0x3D0) { s->mx.acsr0 &= ~(uint32_t)v; mlb_irq(s); }                         /* ACSR0: write 1 to clear */
    else if (a == 0x3D8) { s->mx.acmr0 = v; mlb_irq(s); }
}
static const MemoryRegionOps mlb_ops = { .read = mlb_read, .write = mlb_write, .endianness = DEVICE_LITTLE_ENDIAN,
    .impl = { .min_access_size = 4, .max_access_size = 4 } };

/* ---- ECSPI ports as slaves with FIFOs (they take the place of QEMU's master-only model) ---- */
static uint32_t spi_stat(struct Spi *p)
{
    uint32_t thr = (p->r[5] >> 16) & 0x3F, tthr = p->r[5] & 0x3F;
    return (p->ntx == 0 ? 1 : 0) | (p->ntx <= tthr ? 2 : 0) | (p->ntx == 64 ? 4 : 0) | (p->nrx ? 8 : 0) | (p->nrx > thr ? 0x10 : 0) |
           (p->nrx == 64 ? 0x20 : 0) | (p->r[6] & 0xC0);
}
static void spi_irq(struct Spi *p) { qemu_set_irq(p->irq, (spi_stat(p) & p->r[4]) != 0); }
static uint64_t spi_read(void *o, hwaddr a, unsigned z)
{
    struct Spi *p = o; MiniDig *s = p->s; uint32_t v = p->r[(a >> 2) & 15];
    if (a == 0x18) { v = spi_stat(p); }
    if (a == 0x20) { return (p->r[8] & ~0x7F7Fu) | (p->nrx << 8) | p->ntx; }      /* test register: FIFO counters */
    if (a == 0x00) {
        v = 0;
        if (p->nrx) { v = p->rx[0]; memmove(p->rx, p->rx + 1, 4 * --p->nrx); spi_irq(p); }
    } else if (a != 0x18) { LOG(s, "spi%d: read %02x = %08x\n", p->n, (unsigned)a, v); }
    return v;
}
/* The port as master (G30 High: ECSPI5, the function processor is the slave): what is in the transmit FIFO goes out on
 * channel ch; the answer comes from MINIDIG_MLINK (see below) or is all zero. */
static void spi_master(struct Spi *p, int ch);
static void spi_write(void *o, hwaddr a, uint64_t v, unsigned z)
{
    struct Spi *p = o; MiniDig *s = p->s;
    if (a == 0x18) { p->r[6] &= ~(v & 0xC0); spi_irq(p); return; }
    p->r[(a >> 2) & 15] = v;
    if (a == 0x04) { if (p->ntx < 64) { p->tx[p->ntx++] = v; } if (getenv("MINIDIG_SPITX")) { LOG(s, "spi%d: tx %08x (control %08x)\n", p->n, (unsigned)v, p->r[2]); } }
    else { LOG(s, "spi%d: write %02x = %08x (pc %08x)\n", p->n, (unsigned)a, (unsigned)v, current_cpu ? (unsigned)current_cpu->cc->get_pc(current_cpu) : 0); }
    if (a == 0x08) {
        int ch = (v >> 18) & 3, master = (v >> (4 + ch)) & 1, go = (v & 4) || (v & 8);
        p->r[2] &= ~4u; if (!(v & 1)) { p->ntx = p->nrx = 0; }
        if ((v & 1) && master && go && p->ntx) { spi_master(p, ch); }
    } else if (a == 0x04 && (p->r[2] & 1) && (p->r[2] & 8) && ((p->r[2] >> (4 + ((p->r[2] >> 18) & 3))) & 1)) {
        spi_master(p, (p->r[2] >> 18) & 3);            /* "start on write" mode */
    }
    spi_irq(p);
}
static void spi_master(struct Spi *p, int ch)
{
    MiniDig *s = p->s; int bits = ((p->r[2] >> 20) & 0xFFF) + 1, n = p->ntx; char line[1024]; int o = 0;
    o += snprintf(line + o, sizeof line - o, "spi%d: master ch %d, %d bits:", p->n, ch, bits);
    for (int i = 0; i < n && o < 900; i++) { o += snprintf(line + o, sizeof line - o, " %08x", p->tx[i]); }
    LOG(s, "%s\n", line);
    for (int i = 0; i < n; i++) { if (p->nrx < 64) { p->rx[p->nrx++] = 0; } }
    p->ntx = 0; p->r[6] |= 0x80; spi_irq(p);
}
/* the master (function processor) clocks n bytes: the slave's bytes come back in out */
static void spi_exchange(struct Spi *p, const uint8_t *in, uint8_t *out, int n)
{
    if (((p->r[2] >> 20) & 0xFFF) < 8 && n == 1) {             /* a burst of up to 8 bits: one byte, right-aligned in the word */
        uint32_t t = 0;
        if (p->ntx) { t = p->tx[0]; memmove(p->tx, p->tx + 1, 4 * --p->ntx); }
        out[0] = t; out[1] = out[2] = out[3] = 0;
        if (p->nrx < 64) { p->rx[p->nrx++] = in[0]; }
        p->r[6] |= 0x80; spi_irq(p); return;
    }
    for (int i = 0; i < n; i += 4) {
        uint32_t t = 0, r = 0;
        if (p->ntx) { t = p->tx[0]; memmove(p->tx, p->tx + 1, 4 * --p->ntx); }
        if (getenv("MINIDIG_LINKLE")) {                          /* G30 High: the software packs its bytes low byte first into the words */
            for (int k = 0; k < 4; k++) { out[i + k] = t >> (8 * k); r |= (uint32_t)(i + k < n ? in[i + k] : 0) << (8 * k); }
        } else
        for (int k = 0; k < 4; k++) { out[i + k] = t >> (24 - 8 * k); r |= (uint32_t)(i + k < n ? in[i + k] : 0) << (24 - 8 * k); }
        if (p->nrx < 64) { p->rx[p->nrx++] = r; } else { p->r[6] |= 0x40; }
    }
    p->r[6] |= 0x80; spi_irq(p);
}

/* ---- the link to the function processor, driven from outside through two files (MINIDIG_LINK=<prefix>):
 * <prefix>.in holds commands, one per line, read as they are appended: "x <hex bytes>" = the master clocks these bytes on ECSPI2,
 * "g <0|1>" = level of the request line (GPIO5 pin 14), "w <ms>" = wait; <prefix>.out gets "<ms> x <hex>" with the slave's bytes
 * of each exchange and "<ms> p <port>.<pin> <level>" for the cluster's output pins towards the function processor. ---- */
static int64_t link_x_ns; static int link_waitrdy;
static int64_t link_rdy_ns, link_gap; static int link_rdypin = -1;   /* MINIDIG_LINKGAP=<port>.<pin>:<ns>: an exchange waits until the ready pin has been steady that long */
static int link_wfd = -1, link_rfd = -1;                /* wake-up pipes next to the link files (<prefix>.gw out, <prefix>.kw in), if they exist */
static void link_wake(void) { if (link_wfd >= 0) { char c = 'g'; if (write(link_wfd, &c, 1) < 0) { } } }
static void link_step(void *o);
static void link_woken(void *o) { char b[256]; while (read(link_rfd, b, sizeof(b)) > 0) { } link_step(o); }
static void link_pin(void *o, int n, int level)
{
    MiniDig *s = o;
    if (n == link_rdypin) { link_rdy_ns = qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL); if (link_waitrdy) { link_waitrdy = 0; timer_mod_ns(s->link, link_rdy_ns + link_gap); } }
    if (s->link_out) { fprintf(s->link_out, "%" PRId64 " p %d.%d %d\n", qemu_clock_get_ms(QEMU_CLOCK_VIRTUAL), n >> 8, n & 0xFF, level); fflush(s->link_out); link_wake(); }
}
static void link_step(void *o)
{
    MiniDig *s = o; char line[4200]; int64_t now = qemu_clock_get_ms(QEMU_CLOCK_VIRTUAL), next = now + 1; int fast = getenv("MINIDIG_LINKFAST") != NULL; int hold = 0;   /* poll every 50 us (G30 High: its link has tight timeouts) */
    if (s->link_in) {
        clearerr(s->link_in); fseek(s->link_in, s->link_pos, SEEK_SET);
        while (fgets(line, sizeof(line), s->link_in)) {
            if (!strchr(line, '\n')) { break; }
            if (link_gap && link_waitrdy && qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL) - link_x_ns < 5000000) { hold = 1; break; }   /* after an exchange nothing more
                                                             * (not the next request pulse either) until the firmware has answered on its ready line */
            if (line[0] == 'x' && link_gap && qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL) - link_rdy_ns < link_gap) { hold = 1; break; }   /* not yet: the firmware
                                                             * has only just raised its ready line and is still setting the transfer up */
            s->link_pos = ftell(s->link_in);
            if (line[0] == 'g') { qemu_set_irq(s->req, atoi(line + 1)); if (fast) { int c = fgetc(s->link_in); if (c != EOF) { hold = 1; break; } } }   /* each level of the request line stays for 300 us: a pulse must not collapse when this poll runs late */
            else if (line[0] == 'w') { next = now + atoi(line + 1); break; }
            else if (line[0] == 'x') {
                uint8_t in[2048], out[2048]; int n = 0; unsigned b; const char *q = line + 1;
                while (n < 2048 && sscanf(q, " %2x", &b) == 1) { in[n++] = b; q += strspn(q, " "); q += 2; }
                link_waitrdy = 1; link_x_ns = qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL);
                spi_exchange(&s->spi[getenv("MINIDIG_LINKSPI") ? atoi(getenv("MINIDIG_LINKSPI")) - 1 : 1], in, out, n);   /* MINIDIG_LINKSPI: the port (2; G30 High: 5) */
                if (s->link_out) {
                    fprintf(s->link_out, "%" PRId64 " x", now);
                    for (int i = 0; i < ((n + 3) & ~3); i++) { fprintf(s->link_out, " %02x", out[i]); }
                    fprintf(s->link_out, "\n"); fflush(s->link_out); link_wake();
                }
            }
        }
    }
    if (fast && next == now + 1) { timer_mod_ns(s->link, qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL) + (hold ? 300000 : 50000)); } else { timer_mod(s->link, next); }
}

static const MemoryRegionOps spi_ops = { .read = spi_read, .write = spi_write, .endianness = DEVICE_LITTLE_ENDIAN,
    .impl = { .min_access_size = 4, .max_access_size = 4 } };

/* ---- the video unit (VPU, CODA960 at 02040000, interrupt SPI 12), as the Freescale library in the firmware drives it:
 * program download and start, "get version", and for one VP8 decoder: sequence start (reads the IVF header from the
 * bitstream buffer), frame buffer registration, picture run. The pictures are not decoded here: MINIDIG_VPUFRAMES=<store>
 * (made by hmiemu/setup/vpu_frames.py) holds them, found by the checksum of the frame's data. MINIDIG_VPULOG=1 lists the
 * accesses (2 = also the program download). ---- */
#include <zlib.h>
static void vpu_done(struct Vpu *v, int cmd)
{
    v->r[0x160 >> 2] = 0; v->r[0x174 >> 2] |= 1u << cmd; v->pending = 0;
    if (v->r[0x170 >> 2] & (1u << cmd)) { qemu_set_irq(v->irq, 1); }
}
static void vpu_bs(struct Vpu *v, uint32_t pos, uint8_t *b, uint32_t n)      /* from the bitstream ring */
{
    for (uint32_t k = 0; k < n; ) {
        uint32_t o = (pos - v->bb + k) % v->bbsize, part = MIN(n - k, v->bbsize - o);
        mem_r(v->bb + o, b + k, part); k += part;
    }
}
static int vpu_picture(struct Vpu *v)                                        /* 1 = done, 0 = more stream needed */
{
    uint32_t rd = v->r[0x120 >> 2], wr = v->r[0x124 >> 2], have = (wr - rd + v->bbsize) % v->bbsize, size, idx = 0xFFFFFFFF;
    uint8_t h[32]; int end = v->r[0x114 >> 2] & 4;
    if (have >= 4) { vpu_bs(v, rd, h, 4); if (!memcmp(h, "DKIF", 4) && have >= 32) { rd += 32; have -= 32; } }
    size = 0xFFFFFFFF;
    if (have >= 12) { vpu_bs(v, rd, h, 12); size = ldl_le_p(h); }
    if (have < 12 || size > 0x400000 || have < 12 + (uint64_t)size) {
        if (!end) { return 0; }
        v->r[0x1C4 >> 2] = 0xFFFFFFFF; v->r[0x1DC >> 2] = 0xFFFFFFFF; v->r[0x1D8 >> 2] = 1;   /* end of the stream */
        if (v->log) { qemu_log("vpu: end of stream\n"); }
        return 1;
    }
    {
        g_autofree uint8_t *f = g_malloc(size); uint32_t crc, dis = v->r[0x150 >> 2]; const uint8_t *pic = NULL;
        vpu_bs(v, rd + 12, f, size); crc = crc32(0, f, size);
        for (uint32_t k = 0; k < v->nstore; k++) {
            if (ldl_le_p(v->store + 8 + 16 * k) == crc) { pic = v->store + ldq_le_p(v->store + 16 + 16 * k); break; }
        }
        for (int k = 0; k < v->nfb; k++) { int c = (v->lastfb + 1 + k) % v->nfb; if (!(dis >> c & 1)) { idx = c; break; } }
        if (idx == 0xFFFFFFFF) { v->r[0x1C4 >> 2] = 0xFFFFFFFD; v->r[0x1DC >> 2] = 0xFFFFFFFF; v->r[0x1D8 >> 2] = 1; return 1; }  /* no free buffer */
        {
            uint32_t w = v->w, hh = v->h, st = v->stride ? v->stride : w; g_autofree uint8_t *grey = NULL;
            g_autofree gchar *in = NULL; gsize inlen = 0, fz = (gsize)w * hh * 3 / 2;
            /* MINIDIG_VPUINPUT=<file> (developers): pictures from outside instead of the clip's own - raw planar Y, Cb, Cr (4:2:0) pictures of the clip's
             * size one after the other, read anew for every picture the firmware asks for (so another program may replace the file while it plays);
             * picture n of the clip gets picture n of the file, starting over at its end */
            if (getenv("MINIDIG_VPUINPUT") && g_file_get_contents(getenv("MINIDIG_VPUINPUT"), &in, &inlen, NULL) && inlen >= fz) { pic = (const uint8_t *)in + (v->npic % (inlen / fz)) * fz; }
            if (!pic) { grey = g_malloc(w * hh * 3 / 2); memset(grey, 0x80, w * hh * 3 / 2); pic = grey; v->missing++; }
            for (uint32_t y = 0; y < hh; y++) { mem_w(v->fb[idx][0] + y * st, pic + y * w, w); }
            for (uint32_t y = 0; y < hh / 2; y++) {
                mem_w(v->fb[idx][1] + y * (st / 2), pic + w * hh + y * (w / 2), w / 2);
                mem_w(v->fb[idx][2] + y * (st / 2), pic + w * hh + (w / 2) * (hh / 2) + y * (w / 2), w / 2);
            }
        }
        v->lastfb = idx; v->r[0x150 >> 2] = dis | 1u << idx; v->npic++;
        v->r[0x120 >> 2] = v->bb + (rd + 12 + size - v->bb) % v->bbsize;
        v->r[0x1BC >> 2] = v->w << 16 | v->h; v->r[0x1C0 >> 2] = v->npic; v->r[0x1C4 >> 2] = idx; v->r[0x1C8 >> 2] = 0;
        v->r[0x1CC >> 2] = f[0] & 1; v->r[0x1D0 >> 2] = 0; v->r[0x1D4 >> 2] = 0; v->r[0x1D8 >> 2] = 1; v->r[0x1DC >> 2] = idx;
        v->r[0x1E0 >> 2] = 0; v->r[0x1E4 >> 2] = 0; v->r[0x1E8 >> 2] = 0; v->r[0x1F0 >> 2] = 0;
        if (v->log) { qemu_log("vpu: picture %u (%u bytes, crc %08x%s) into buffer %u\n", v->npic, size, crc, pic ? "" : ", not in the store", idx); }
    }
    return 1;
}
static void vpu_command(struct Vpu *v, int cmd)
{
    uint32_t *r = v->r;
    if (v->log) { qemu_log("vpu: command %d, index %u, standard %u\n", cmd, r[0x168 >> 2], r[0x16C >> 2]); }
    switch (cmd) {
    case 1: {                                 /* sequence start */
        uint8_t h[32]; uint32_t rd, have;
        v->bb = r[0x180 >> 2]; v->bbsize = r[0x184 >> 2] * 1024; rd = r[0x120 >> 2]; v->npic = 0; v->lastfb = -1;
        if (!v->bbsize) { v->bbsize = 1024; }
        have = (r[0x124 >> 2] - rd + v->bbsize) % v->bbsize;
        if (have < 32) { r[0x1C0 >> 2] = 0; r[0x1E0 >> 2] = 1; break; }
        vpu_bs(v, rd, h, 32); v->w = lduw_le_p(h + 12); v->h = lduw_le_p(h + 14);
        r[0x1C0 >> 2] = 1; r[0x1C4 >> 2] = v->w << 16 | v->h; r[0x1C8 >> 2] = 0; r[0x1CC >> 2] = 4; r[0x1D0 >> 2] = 0; r[0x1D4 >> 2] = 0;
        r[0x1D8 >> 2] = 0; r[0x1DC >> 2] = 0; r[0x1E0 >> 2] = 0; r[0x1E4 >> 2] = 30; r[0x1E8 >> 2] = 1; r[0x1EC >> 2] = 0; r[0x1B0 >> 2] = 0; r[0x1B4 >> 2] = 0;
        if (v->log) { qemu_log("vpu: sequence %u x %u, stream buffer %08x + %x\n", v->w, v->h, v->bb, v->bbsize); }
        break; }
    case 4: {                                 /* frame buffers: their addresses are in the parameter buffer, pairs of words swapped */
        uint32_t n = r[0x180 >> 2], pa = r[0x108 >> 2]; v->stride = r[0x184 >> 2]; v->nfb = MIN(n, 32);
        for (int k = 0; k < v->nfb; k++) {
            static const int at[2][3] = { { 1, 0, 3 }, { 2, 5, 4 } };          /* where Y, Cb, Cr of an even / odd buffer are */
            for (int c = 0; c < 3; c++) { uint8_t b[4]; mem_r(pa + 4 * ((k & ~1) * 3 + at[k & 1][c]), b, 4); v->fb[k][c] = ldl_le_p(b); }
            if (v->log) { qemu_log("vpu: frame buffer %d: %08x %08x %08x\n", k, v->fb[k][0], v->fb[k][1], v->fb[k][2]); }
        }
        r[0x1C0 >> 2] = 1; break; }
    case 3: if (!vpu_picture(v)) { v->pending = 1; return; } break;
    case 15: r[0x1C0 >> 2] = 0xF0203101; r[0x1C4 >> 2] = 46072; break;       /* product CODA960, program 3.1.1 */
    default: break;
    }
    vpu_done(v, cmd);
}
static uint64_t vpu_read(void *o, hwaddr a, unsigned z)
{
    struct Vpu *v = o; uint32_t x = a < 0x4000 ? v->r[a >> 2] : 0;
    if (v->log && !(a == 0x160 && x)) { qemu_log("vpu r %03x = %08x\n", (unsigned)a, x); }
    return x;
}
static void vpu_write(void *o, hwaddr a, uint64_t x, unsigned z)
{
    struct Vpu *v = o;
    if (v->log && (a != 0x004 || v->log > 1)) { qemu_log("vpu w %03x = %08x\n", (unsigned)a, (unsigned)x); }
    if (a >= 0x4000) { return; }
    v->r[a >> 2] = x;
    switch (a) {
    case 0x000: if (x & 1) { v->r[0x018 >> 2] = 0x1000; v->r[0x160 >> 2] = 0; } break;      /* program started */
    case 0x00C: if (x & 1) { qemu_set_irq(v->irq, 0); } break;
    case 0x164: vpu_command(v, x & 0xFF); break;
    case 0x124: case 0x114: if (v->pending && vpu_picture(v)) { vpu_done(v, 3); } break;
    }
}
/* The temperature sensor (PMU TEMPSENSE0, 020C8180): a measurement is always finished (bit 2) and reads 1423 counts, about 40 C
 * with the default calibration - the G30 High's kernel waits for "finished" with no time limit, and with it the whole unit. */
static uint64_t temp_read(void *o, hwaddr a, unsigned z) { return a < 4 ? (0x58Fu << 8 | 4) >> 8 * a : 0; }
static void temp_write(void *o, hwaddr a, uint64_t v, unsigned z) { }
static const MemoryRegionOps temp_ops = { .read = temp_read, .write = temp_write, .endianness = DEVICE_LITTLE_ENDIAN, .valid.min_access_size = 1, .valid.max_access_size = 4 };
static MemoryRegion temp_mr;
static const MemoryRegionOps vpu_ops = { .read = vpu_read, .write = vpu_write, .endianness = DEVICE_LITTLE_ENDIAN,
    .valid = { .min_access_size = 4, .max_access_size = 4 } };

/* MINIDIG_KICK=<ms>: from that time on the request line from the function processor (GPIO5 pin 14) changes level every 100 ms */
static void kick_step(void *o)
{
    MiniDig *s = o; s->kick_level ^= 1; qemu_set_irq(s->req, s->kick_level); LOG(s, "link: request line %d\n", s->kick_level);
    timer_mod(s->kick, qemu_clock_get_ms(QEMU_CLOCK_VIRTUAL) + 100);
}

/* What the boot loader leaves behind: the clock generators running and locked (the kernel only reads them and derives its
 * clocks; with QEMU's reset values it sees 24 MHz and cannot set the display clock). Done right after each reset. */
static void boot_state(void *o)
{
    static const uint32_t v[][2] = { { 0x020C8000, 0x80002042 }, { 0x020C8030, 0x80002001 }, { 0x020C8010, 0x80003000 },
        { 0x020C8020, 0x80003000 }, { 0x020C80A0, 0x8000201B }, { 0x020C80E0, 0x80002003 }, { 0x020C8100, 0x1018101B },
        { 0x020C80F0, 0x1311100C } };
    for (int i = 0; i < ARRAY_SIZE(v); i++) { mem_w(v[i][0], &v[i][1], 4); }
}
static void minidig_reset(void *o) { MiniDig *s = o; timer_mod(s->boot, qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL)); }

static struct arm_boot_info minidig_binfo = { .loader_start = FSL_IMX6_MMDC_ADDR, .board_id = -1 };
static void no_secondary(ARMCPU *cpu, const struct arm_boot_info *info) { }

static void minidig_init(MachineState *machine)
{
    MiniDig *s = MINIDIG(machine); MemoryRegion *sys = get_system_memory();
    const char *f = getenv("MINIDIG_NAND");

    s->log = getenv("MINIDIG_LOG") != NULL;
    s->mx.burst = getenv("MINIDIG_MLB_BURST") && atoi(getenv("MINIDIG_MLB_BURST"));
    object_initialize_child(OBJECT(machine), "soc", &s->soc, TYPE_FSL_IMX6);
    qdev_realize(DEVICE(&s->soc), NULL, &error_fatal);
    memory_region_add_subregion(sys, FSL_IMX6_MMDC_ADDR, machine->ram);

    if (getenv("MINIDIG_CFI")) {              /* G-series High cluster: one 128 MB NOR chip that the kernel's flash driver asks for
                                                 its type (CFI, AMD command set, 16 bits wide, 128 KB sectors: a 1 Gbit S29GL-class
                                                 chip - the ids are that family's, the real part number is not known) */
        /* MINIDIG_CFI=<hex base>:<hex size> (default 8000000:8000000); what lies below the chip is plain memory */
        unsigned long cb = 0x08000000, cz = 0x08000000; sscanf(getenv("MINIDIG_CFI"), "%lx:%lx", &cb, &cz);
        pflash_cfi02_register(cb, "minidig.cfi", cz, NULL, 0x20000, 1, 2,
                              0x0001, 0x227E, cz > 0x02000000 ? 0x2228 : 0x2222, 0x2201, 0x555, 0x2AA, 0);
        if (cb > 0x08000000) {
            memory_region_init_ram(&s->nor, NULL, "minidig.nor", cb - 0x08000000, &error_fatal);
            memset(memory_region_get_ram_ptr(&s->nor), 0xFF, cb - 0x08000000);
            memory_region_add_subregion(sys, 0x08000000, &s->nor);
        }
    } else {
    memory_region_init_ram(&s->nor, NULL, "minidig.nor", 0x02000000, &error_fatal);
    memset(memory_region_get_ram_ptr(&s->nor), 0xFF, 0x02000000);
    memory_region_add_subregion(sys, 0x08000000, &s->nor);
    }

    if (f) {                                  /* kept in the file, so what the firmware writes survives */
        size_t z = (size_t)NPAGES * (PAGE + OOB); int h = open(f, O_RDWR | O_CREAT, 0644); off_t have;
        if (h < 0) { error_report("cannot open %s", f); exit(1); }
        have = lseek(h, 0, SEEK_END);
        if (ftruncate(h, z) < 0) { error_report("cannot size %s", f); exit(1); }
        s->nand = mmap(NULL, z, PROT_READ | PROT_WRITE, MAP_SHARED, h, 0);
        if (s->nand == MAP_FAILED) { error_report("cannot map %s", f); exit(1); }
        if ((size_t)have < z) { memset(s->nand + have, 0xFF, z - have); }
    } else {
        s->nand = g_malloc((size_t)NPAGES * (PAGE + OOB)); memset(s->nand, 0xFF, (size_t)NPAGES * (PAGE + OOB));
    }
    s->status = 0xE0;
    memory_region_init_io(&s->apbh, NULL, &apbh_ops, s, "minidig.apbh", 0x2000); memory_region_add_subregion(sys, 0x00110000, &s->apbh);
    memory_region_init_io(&s->gpmi, NULL, &gpmi_ops, s, "minidig.gpmi", 0x2000); memory_region_add_subregion(sys, 0x00112000, &s->gpmi);
    memory_region_init_io(&s->bch, NULL, &bch_ops, s, "minidig.bch", 0x4000); memory_region_add_subregion(sys, 0x00114000, &s->bch);
    memory_region_init_io(&s->sdma, NULL, &sdma_ops, s, "minidig.sdma", 0x4000); memory_region_add_subregion(sys, 0x020EC000, &s->sdma);
    s->sdma_irq = qdev_get_gpio_in(DEVICE(&s->soc.a9mpcore), 2);
    s->apbh_irq = qdev_get_gpio_in(DEVICE(&s->soc.a9mpcore), 13); s->bch_irq = qdev_get_gpio_in(DEVICE(&s->soc.a9mpcore), 15);

    /* GC2000 and GC320 as in the i.MX6 Dual/Quad. The feature words are the ones published for these cores by the etnaviv
     * project's register dumps, written down from memory and not checked against a chip; the specs word is put together
     * from 8 streams, 64 registers, 1024 threads, vertex cache 16, 4 shader cores, 2 pixel pipes, 1024 output buffer */
    s->gpu[0] = (GpuCore){ .s = s, .name = "gpu3d", .model = 0x2000, .rev = 0x5108,
        .feat = { 0xE0296CAD, 0xC9399EFF, 0x2EFBF2D9, 0, 0, 0xA4410A68 } };
    s->gpu[1] = (GpuCore){ .s = s, .name = "gpu2d", .model = 0x320, .rev = 0x5007,
        .feat = { 0xE02C7ECA, 0xC9799EFF, 0xFE1FB2DB, 0x02FE4080, 0, 0 } };
    if (getenv("MINIDIG_GPU")) {               /* MINIDIG_GPU="model rev features minor0 minor1 minor2 minor3 specs" (hex) for the 3D core */
        GpuCore *g = &s->gpu[0];
        sscanf(getenv("MINIDIG_GPU"), "%x %x %x %x %x %x %x %x", &g->model, &g->rev, &g->feat[0], &g->feat[1], &g->feat[2],
               &g->feat[3], &g->feat[4], &g->feat[5]);
    }
    /* the OpenVG core (GC355, 02204000, interrupt SPI 11): identity, its registers are kept and logged. The G30 Mid's kernel
       driver wants "FE 2.0" (features bit 28), "VG 2.0" and "VG 2.1" (minor features bits 13 and 18), else it does not start */
    s->gpu[2] = (GpuCore){ .s = s, .name = "gpuvg", .model = 0x355, .rev = 0x1215, .feat = { 0x10000000, 0x00042000, 0, 0, 0, 0 } };
    for (int i = 0; i < 3; i++) {
        s->gpu[i].timer = timer_new_ns(QEMU_CLOCK_VIRTUAL, gpu_step, &s->gpu[i]);
        s->gpu[i].st = g_malloc0(4 * 65536);
        if (getenv("MINIDIG_GPUTRACE")) { g_autofree char *f = g_strdup_printf("%s.%s", getenv("MINIDIG_GPUTRACE"), s->gpu[i].name); s->gpu[i].trace = fopen(f, "wb"); }
        s->gpu[i].irq = qdev_get_gpio_in(DEVICE(&s->soc.a9mpcore), 9 + i);
        memory_region_init_io(&s->gpu[i].mr, NULL, &gpu_ops, &s->gpu[i], s->gpu[i].name, 0x1000);
        memory_region_add_subregion(sys, i == 2 ? 0x02204000 : 0x00130000 + i * 0x4000, &s->gpu[i].mr);
    }
    for (int i = 0; i < 2; i++) {              /* IPU1 at 02400000, IPU2 at 02800000; their sync interrupts are SPI 6 and 8 */
        struct Ipu *u = &s->ipu[i]; u->s = s; u->name = i ? "ipu2" : "ipu1"; u->r = g_malloc0(0x200000);
        u->irq = qdev_get_gpio_in(DEVICE(&s->soc.a9mpcore), 6 + 2 * i); u->timer = timer_new_ns(QEMU_CLOCK_VIRTUAL, ipu_frame, u);
        memory_region_init_io(&u->mr, NULL, &ipu_ops, u, u->name, 0x200000);
        memory_region_add_subregion_overlap(sys, 0x02600000 + i * 0x400000, &u->mr, 1);
        timer_mod(u->timer, qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL) + 16666667);
    }
    if (getenv("MINIDIG_CAPTURE")) {
        g_autofree char *f = g_strdup(getenv("MINIDIG_CAPTURE")); char *q = strrchr(f, ':'); gchar *d; gsize n; struct Ipu *u = &s->ipu[0];
        u->caphold = 6; if (q && atoi(q + 1) > 0) { u->caphold = atoi(q + 1); *q = 0; }
        u->capfile = g_strdup(f); u->caplive = getenv("MINIDIG_CAPLIVE") != NULL; u->caplast = (size_t)-1;
        if (!u->caplive) {
            if (!g_file_get_contents(f, &d, &n, NULL)) { error_report("cannot read the video input file %s", f); exit(1); }
            u->cap = (uint8_t *)d; u->capn = n;
        }
    }
    create_unimplemented_device("ipu1-low", 0x02400000, 0x200000); create_unimplemented_device("ipu2-low", 0x02800000, 0x200000);
    memory_region_init_io(&s->mlb, NULL, &mlb_ops, s, "minidig.mlb", 0x1000); memory_region_add_subregion(sys, 0x0218C000, &s->mlb);
    s->mx.fd = -1; s->mx.rxq[0] = g_queue_new(); s->mx.rxq[1] = g_queue_new();
    s->mx.tick_ns = (getenv("MINIDIG_INIC_TICK_MS") ? atoll(getenv("MINIDIG_INIC_TICK_MS")) : 1000) * 1000000LL;      /* how often the chip stand-in is asked for its live messages */
    s->mx.irq = qdev_get_gpio_in(DEVICE(&s->soc.a9mpcore), getenv("MINIDIG_MLB_IRQ") ? atoi(getenv("MINIDIG_MLB_IRQ")) : 117);
    if (getenv("MINIDIG_INIC")) {                          /* the MOST interface chip stand-in (hmiemu/ports/inic_server.py), listening before this starts */
        struct sockaddr_in sa = { .sin_family = AF_INET, .sin_port = htons(atoi(getenv("MINIDIG_INIC"))), .sin_addr.s_addr = htonl(INADDR_LOOPBACK) };
        for (int i = 0; i < 100 && s->mx.fd < 0; i++) {
            int fd = socket(AF_INET, SOCK_STREAM, 0), one = 1;
            if (connect(fd, (struct sockaddr *)&sa, sizeof sa) == 0) { setsockopt(fd, IPPROTO_TCP, TCP_NODELAY, &one, sizeof one); s->mx.fd = fd; s->mx.in = fdopen(dup(fd), "r"); break; }
            close(fd); g_usleep(100000);
        }
        if (s->mx.fd < 0) { fprintf(stderr, "minidig: no INIC stand-in on port %s\n", getenv("MINIDIG_INIC")); }
        s->mx.t = timer_new_ns(QEMU_CLOCK_VIRTUAL, mlb_poll, s); timer_mod(s->mx.t, 2000000);
    }
    create_unimplemented_device("vdoa", 0x021E4000, 0x4000);
    s->vpu.s = s; s->vpu.log = getenv("MINIDIG_VPULOG") ? atoi(getenv("MINIDIG_VPULOG")) : 0;
    if (getenv("MINIDIG_VPUFRAMES")) {
        gsize n = 0; char *d = NULL;
        if (g_file_get_contents(getenv("MINIDIG_VPUFRAMES"), &d, &n, NULL) && n > 8 && !memcmp(d, "VPUF", 4)) { s->vpu.store = (uint8_t *)d; s->vpu.nstore = ldl_le_p(d + 4); }
        else { error_report("cannot read the picture store %s", getenv("MINIDIG_VPUFRAMES")); exit(1); }
    }
    s->vpu.irq = qdev_get_gpio_in(DEVICE(&s->soc.a9mpcore), 12);
    memory_region_init_io(&temp_mr, NULL, &temp_ops, s, "minidig.tempsense", 0x10); memory_region_add_subregion_overlap(sys, 0x020C8180, &temp_mr, 1);
    memory_region_init_io(&s->vpu.mr, NULL, &vpu_ops, &s->vpu, "minidig.vpu", 0x3C000); memory_region_add_subregion_overlap(sys, 0x02040000, &s->vpu.mr, 1);
    create_unimplemented_device("dcic1", 0x020E4000, 0x4000); create_unimplemented_device("dcic2", 0x020E8000, 0x4000);
    create_unimplemented_device("mipi-hsi-csi-dsi", 0x021DC000, 0x8000); create_unimplemented_device("hdmi", 0x00120000, 0x9000);
    create_unimplemented_device("asrc-ssi-esai", 0x02024000, 0x18000); create_unimplemented_device("mmdc", 0x021B0000, 0x8000);
    create_unimplemented_device("weim", 0x021B8000, 0x4000); create_unimplemented_device("ocotp", 0x021BC000, 0x4000);
    create_unimplemented_device("pwm", 0x02080000, 0x10000); create_unimplemented_device("iomuxc", 0x020E0000, 0x4000);
    for (int i = 0; i < 5; i++) {
        static const int irqn[5] = { 31, 32, 33, 34, 35 };
        s->spi[i].s = s; s->spi[i].n = i + 1; s->spi[i].irq = qdev_get_gpio_in(DEVICE(&s->soc.a9mpcore), irqn[i]);
        memory_region_init_io(&s->spi[i].mr, NULL, &spi_ops, &s->spi[i], "minidig.ecspi", 0x4000);
        memory_region_add_subregion_overlap(sys, 0x02008000 + i * 0x4000, &s->spi[i].mr, 1);
    }
    {   /* the master's request line: GPIO5 pin 14 on the MINI; MINIDIG_REQ=port.pin for another cluster (G30 Mid: 5.30) */
        int port = 5, pin = 14;
        if (getenv("MINIDIG_REQ")) { sscanf(getenv("MINIDIG_REQ"), "%d.%d", &port, &pin); }
        s->req = qdev_get_gpio_in(DEVICE(&s->soc.gpio[port - 1]), pin);
    }
    s->kick = timer_new_ms(QEMU_CLOCK_VIRTUAL, kick_step, s);
    if (getenv("MINIDIG_KICK")) { timer_mod(s->kick, atoi(getenv("MINIDIG_KICK"))); }
    if (getenv("MINIDIG_LINK")) {
        g_autofree char *fi = g_strdup_printf("%s.in", getenv("MINIDIG_LINK")), *fo = g_strdup_printf("%s.out", getenv("MINIDIG_LINK"));
        s->link_in = fopen(fi, "r"); s->link_out = fopen(fo, "w");
        if (!s->link_in || !s->link_out) { error_report("cannot open %s / %s", fi, fo); exit(1); }
        s->link = timer_new_ms(QEMU_CLOCK_VIRTUAL, link_step, s); timer_mod(s->link, 1);
        if (getenv("MINIDIG_LINKGAP")) { int pa = 1, pb = 3; long long g = 0; sscanf(getenv("MINIDIG_LINKGAP"), "%d.%d:%lld", &pa, &pb, &g); link_rdypin = pa * 256 + pb; link_gap = g; }
        { g_autofree char *kw = g_strdup_printf("%s.kw", getenv("MINIDIG_LINK")), *gw = g_strdup_printf("%s.gw", getenv("MINIDIG_LINK")); struct stat st;
          if (!stat(kw, &st) && S_ISFIFO(st.st_mode) && !stat(gw, &st) && S_ISFIFO(st.st_mode)) {
              link_wfd = open(gw, O_RDWR | O_NONBLOCK); link_rfd = open(kw, O_RDWR | O_NONBLOCK);
              if (link_rfd >= 0) { qemu_set_fd_handler(link_rfd, link_woken, NULL, s); }
          } }
        qdev_connect_gpio_out(DEVICE(&s->soc.gpio[4]), 4, qemu_allocate_irq(link_pin, s, 0x504));
        for (int i = 0; i < (getenv("MINIDIG_PINS") ? 32 : 4); i++) { qdev_connect_gpio_out(DEVICE(&s->soc.gpio[0]), i, qemu_allocate_irq(link_pin, s, 0x100 + i)); }   /* MINIDIG_PINS: all 32 pins of GPIO1 (G30 High) */
    }
    s->boot = timer_new_ns(QEMU_CLOCK_VIRTUAL, boot_state, s); qemu_register_reset(minidig_reset, s);
    minidig_binfo.ram_size = machine->ram_size; minidig_binfo.secure_boot = true;
    minidig_binfo.write_secondary_boot = no_secondary; minidig_binfo.secondary_cpu_reset_hook = no_secondary;
    if (!qtest_enabled()) { arm_load_kernel(&s->soc.cpu[0], machine, &minidig_binfo); }
}

static void minidig_class_init(ObjectClass *oc, const void *data)
{
    MachineClass *mc = MACHINE_CLASS(oc);
    mc->desc = "MINI digital cluster IC_MID-G3_5 graphics unit (i.MX6, Cortex-A9)";
    mc->init = minidig_init; mc->max_cpus = FSL_IMX6_NUM_CPUS; mc->ignore_memory_transaction_failures = true;
    mc->default_ram_id = "minidig.ram";
}

static const TypeInfo minidig_typeinfo = { .name = TYPE_MINIDIG, .parent = TYPE_MACHINE, .class_init = minidig_class_init,
    .instance_size = sizeof(MiniDig), .interfaces = arm_machine_interfaces };
static void minidig_register(void) { type_register_static(&minidig_typeinfo); }
type_init(minidig_register)
