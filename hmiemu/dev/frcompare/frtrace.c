/* Developer tool: runs a raw FR image on frcore.c and prints the same trace as FrTrace.java prints for the Java core.
 * Arguments and output are the same as FrTrace's; see README.txt in this folder.
 *
 * Build (from this folder):
 *     cc -O2 -std=gnu11 -Wall -I../../run/fr ../../run/fr/frcore.c frtrace.c -o frtrace
 *
 * Memory is plain RAM at every address, 0 where the image does not cover it: one anonymous 4 GiB mapping (the system
 * gives pages only as they are touched). flat covers all of it but the last byte; the read and write callbacks serve the
 * rest so that they are exercised too.
 *
 * The interrupt mode imitates FrInterruptController's request queue: one entry per vector, ordered by (icr << 8) + vector,
 * a new request for a queued vector replaces it only with a lower icr, the first entry is the only one offered, and a
 * request stays queued after it was taken until the tracer withdraws it when the handler's first instruction is next
 * (the way HudRun withdraws them).
 */
#include "frcore.h"
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <time.h>

#define FNV_PRIME 0x100000001B3ull

static uint8_t *ram;   /* 4 GiB */
static uint64_t hash = 0xCBF29CE484222325ull;

static inline void mix(uint64_t v) { hash = (hash ^ v) * FNV_PRIME; }

static uint32_t mem_read(void *o, uint32_t a, int size)
{
    (void)o;
    uint32_t v = 0;
    for (int i = 0; i < size; i++) v = (v << 8) | ram[(uint32_t)(a + (uint32_t)i)];
    return v;
}

static void mem_write(void *o, uint32_t a, uint32_t v, int size)
{
    (void)o;
    for (int i = size - 1; i >= 0; i--, v >>= 8) ram[(uint32_t)(a + (uint32_t)i)] = (uint8_t)v;
}

static uint32_t rd32(uint32_t a) { return mem_read(0, a, 4); }

/* --poll: HudRun's rule for a register polled without being written (see FrTrace.java), on HudRun's I/O ranges. The reads
 * since the last write are counted per byte in an open-addressing table; a byte that reached 3000 stays "forced". */
static uint32_t img_lo, img_hi;
typedef struct { uint32_t addr; int32_t count; uint8_t used, forced; } Streak;
static Streak *tab;
static uint32_t tab_size, tab_used;

static int poll_io(void *o, uint32_t a)
{
    (void)o;
    if (a >= img_lo && a < img_hi) return 0;
    return a < 0x8000u || (a >= 0xC000u && a < 0x10000u) || a >= 0xC0000u;
}

static Streak *streak(uint32_t a)
{
    if (tab_used * 2 >= tab_size) {
        Streak *old = tab;
        uint32_t n = tab_size;
        tab_size = n ? n * 2 : 1u << 16;
        tab = calloc(tab_size, sizeof *tab);
        tab_used = 0;
        for (uint32_t i = 0; i < n; i++)
            if (old[i].used) { Streak *e = streak(old[i].addr); *e = old[i]; }
        free(old);
    }
    uint32_t i = (a * 2654435761u) & (tab_size - 1);
    while (tab[i].used && tab[i].addr != a) i = (i + 1) & (tab_size - 1);
    if (!tab[i].used) { tab[i].used = 1; tab[i].addr = a; tab[i].count = 0; tab[i].forced = 0; tab_used++; }
    return &tab[i];
}

static uint64_t io_bytes[2];   /* bytes read and written through the I/O rule */

static uint32_t poll_read(void *o, uint32_t a, int size)
{
    (void)o;
    io_bytes[0] += (uint64_t)size;
    uint32_t v = 0;
    for (int i = 0; i < size; i++) {
        uint32_t b = (uint32_t)(a + (uint32_t)i);
        Streak *e = streak(b);
        int n = ++e->count;
        if (n == 3000) e->forced = 1;
        uint8_t x = ram[b];
        if (e->forced && (n / 3000) % 2 == 1) x = (uint8_t)~x;
        v = (v << 8) | x;
    }
    return v;
}

static void poll_write(void *o, uint32_t a, uint32_t v, int size)
{
    io_bytes[1] += (uint64_t)size;
    for (int i = 0; i < size; i++) streak((uint32_t)(a + (uint32_t)i))->count = 0;
    mem_write(o, a, v, size);
}

typedef struct { int vec, icr; } Req;
static Req queue[64];
static int qn;

static int prio(const Req *r) { return (r->icr << 8) + r->vec; }

static void request(int vec, int icr)
{
    for (int i = 0; i < qn; i++)
        if (queue[i].vec == vec) {
            if (icr >= queue[i].icr) return;
            memmove(queue + i, queue + i + 1, (size_t)(qn - i - 1) * sizeof *queue);
            qn--;
            break;
        }
    Req r = {vec, icr};
    int i = qn;
    while (i > 0 && prio(queue + i - 1) > prio(&r)) { queue[i] = queue[i - 1]; i--; }
    queue[i] = r;
    qn++;
}

static void withdraw(int vec)
{
    for (int i = 0; i < qn; i++)
        if (queue[i].vec == vec) {
            memmove(queue + i, queue + i + 1, (size_t)(qn - i - 1) * sizeof *queue);
            qn--;
            return;
        }
}

int main(int argc, char **argv)
{
    if (argc < 5) {
        fprintf(stderr, "usage: frtrace <image> <base hex> <entry hex|vec> <instructions> [--hash N] [--trace FROM COUNT]"
                        " [--irq vector:icr:period[:first],...] [--tbr hex] [--mem lo-hi,...] [--rom lo-hi] [--poll] [--coverage] [--bench]\n");
        return 2;
    }
    uint32_t base = (uint32_t)strtoul(argv[2], 0, 16);
    long long count = atoll(argv[4]), hash_every = 1000000, trace_from = -1, trace_count = 0;
    int have_tbr = 0, nirq = 0, nmem = 0, bench = 0, poll = 0, coverage = 0;
    long long rom_lo = -1, rom_hi = -1;
    uint32_t tbr = 0;
    int irq_vec[8], irq_icr[8];
    long long irq_per[8], irq_next[8];
    uint64_t mem_lo[8], mem_hi[8];
    for (int i = 5; i < argc; i++) {
        if (!strcmp(argv[i], "--bench")) bench = 1;
        else if (!strcmp(argv[i], "--poll")) poll = 1;
        else if (!strcmp(argv[i], "--coverage")) coverage = 1;
        else if (!strcmp(argv[i], "--rom")) {
            unsigned long long lo, hi;
            if (sscanf(argv[++i], "%llx-%llx", &lo, &hi) != 2) { fprintf(stderr, "bad --rom\n"); return 2; }
            rom_lo = (long long)lo; rom_hi = (long long)hi;
        }
        else if (!strcmp(argv[i], "--hash")) hash_every = atoll(argv[++i]);
        else if (!strcmp(argv[i], "--trace")) { trace_from = atoll(argv[++i]); trace_count = atoll(argv[++i]); }
        else if (!strcmp(argv[i], "--tbr")) { tbr = (uint32_t)strtoul(argv[++i], 0, 16); have_tbr = 1; }
        else if (!strcmp(argv[i], "--irq")) {
            char *s = argv[++i];
            for (char *tok = strtok(s, ","); tok && nirq < 8; tok = strtok(0, ",")) {
                long long v, icr, per, first = -1;
                if (sscanf(tok, "%lld:%lli:%lld:%lld", &v, &icr, &per, &first) < 3) { fprintf(stderr, "bad --irq\n"); return 2; }
                irq_vec[nirq] = (int)v; irq_icr[nirq] = (int)icr; irq_per[nirq] = per;
                irq_next[nirq] = first >= 0 ? first : per;
                nirq++;
            }
        } else if (!strcmp(argv[i], "--mem")) {
            char *s = argv[++i];
            for (char *tok = strtok(s, ","); tok && nmem < 8; tok = strtok(0, ",")) {
                unsigned long long lo, hi;
                if (sscanf(tok, "%llx-%llx", &lo, &hi) != 2) { fprintf(stderr, "bad --mem\n"); return 2; }
                mem_lo[nmem] = lo; mem_hi[nmem] = hi; nmem++;
            }
        } else { fprintf(stderr, "unknown option %s\n", argv[i]); return 2; }
    }

    ram = mmap(0, 1ull << 32, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANON, -1, 0);
    if (ram == MAP_FAILED) { perror("mmap"); return 1; }
    FILE *f = fopen(argv[1], "rb");
    if (!f) { perror(argv[1]); return 1; }
    size_t len = fread(ram + base, 1, (1ull << 32) - base, f);
    fclose(f);
    if (nmem == 0) { mem_lo[0] = 0; mem_hi[0] = (uint64_t)base + len; nmem = 1; }

    static FrCore core;
    FrCore *c = &core;
    c->flat = ram; c->flat_size = 0xFFFFFFFFu;
    c->read = mem_read; c->write = mem_write;
    img_lo = base; img_hi = base + (uint32_t)len;
    if (poll) { c->is_io = poll_io; c->read = poll_read; c->write = poll_write; }
    uint32_t entry = !strcmp(argv[3], "vec") ? rd32(base + 0x3FC) : (uint32_t)strtoul(argv[3], 0, 16);
    fr_reset(c, entry, have_tbr ? tbr : 0x000FFC00u);   /* the Java core's reset puts TBR at 0x000FFC00 */
    printf("START entry=%08X tbr=%08X\n", entry, c->tbr);

    if (bench) {   /* speed only: the bare step loop */
        struct timespec b0, b1;
        clock_gettime(CLOCK_MONOTONIC, &b0);
        long long k = 0;
        for (; k < count; k++) {
            if (rom_lo >= 0 && c->pc >= rom_lo && c->pc < rom_hi) c->pc = c->rp;
            if (fr_step(c) < 0) break;
        }
        clock_gettime(CLOCK_MONOTONIC, &b1);
        double s = (double)(b1.tv_sec - b0.tv_sec) + (double)(b1.tv_nsec - b0.tv_nsec) / 1e9;
        printf("BENCH n=%lld cycles=%llu pc=%08X in %.2f s: %.1f M instructions/s, %.1f M cycles/s\n", k,
               (unsigned long long)c->cycles, c->pc, s, (double)k / s / 1e6, (double)c->cycles / s / 1e6);
        return 0;
    }

    /* --coverage: distinct instruction addresses, and executions per instruction kind (the first byte of the word, with
     * bits 7..4 added for the 0x07, 0x17, 0x97 and 0x9F groups whose second byte selects the instruction). */
    uint8_t *seen = 0;
    static uint64_t kinds[256 * 16];
    uint64_t distinct = 0;
    if (coverage) {
        seen = mmap(0, 1ull << 28, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANON, -1, 0);
        if (seen == MAP_FAILED) { perror("mmap"); return 1; }
    }

    long long n = 0, entries = 0;
    const char *stop = "count";
    struct timespec t0, t1;
    clock_gettime(CLOCK_MONOTONIC, &t0);
    while (n < count) {
        if (rom_lo >= 0 && c->pc >= rom_lo && c->pc < rom_hi) c->pc = c->rp;   /* HudRun's HUD_ROM */
        if (nirq) {
            long long now = (long long)c->cycles;
            for (int k = 0; k < nirq; k++)
                while (now >= irq_next[k]) { irq_next[k] += irq_per[k]; request(irq_vec[k], irq_icr[k]); }
            for (int k = 0; k < nirq; k++)
                if (c->pc == rd32(c->tbr + 0x3FCu - 4u * (uint32_t)irq_vec[k])) withdraw(irq_vec[k]);
        }
        if (ram[c->pc] == 0x1F) entries++;   /* an INT instruction: the Java side counts these too */
        if (coverage) {
            uint32_t w = (uint32_t)(ram[c->pc] << 8 | ram[(uint32_t)(c->pc + 1)]), k = w >> 8;
            uint32_t sub = (k == 0x07 || k == 0x17 || k == 0x97 || k == 0x9F) ? (w >> 4) & 0xFu : 0;
            kinds[k * 16 + sub]++;
            uint32_t bit = c->pc >> 1;
            if (!(seen[bit >> 3] & (1u << (bit & 7)))) { seen[bit >> 3] |= (uint8_t)(1u << (bit & 7)); distinct++; }
        }
        if (fr_step(c) < 0) { stop = "undefined"; break; }
        if (nirq && !fr_in_delay_slot(c) && qn > 0 && fr_accepts(c, queue[0].icr)) {
            fr_interrupt(c, queue[0].vec, queue[0].icr);
            entries++;
        }
        n++;
        mix(c->pc); mix(c->cycles);
        for (int r = 0; r < 16; r++) mix(c->r[r]);
        mix(c->ps); mix(c->rp); mix(c->tbr); mix(c->mdh); mix(c->mdl); mix(c->ssp); mix(c->usp);
        if (n % hash_every == 0) printf("H %lld %llu %08X %016llX\n", n, (unsigned long long)c->cycles, c->pc, (unsigned long long)hash);
        if (trace_from >= 0 && n >= trace_from && n < trace_from + trace_count) {
            printf("T %lld pc=%08X cyc=%llu", n, c->pc, (unsigned long long)c->cycles);
            for (int r = 0; r < 16; r++) printf(" r%d=%08X", r, c->r[r]);
            printf(" ps=%08X rp=%08X tbr=%08X mdh=%08X mdl=%08X ssp=%08X usp=%08X\n", c->ps, c->rp, c->tbr, c->mdh, c->mdl,
                   c->ssp, c->usp);
        }
    }
    clock_gettime(CLOCK_MONOTONIC, &t1);
    double secs = (double)(t1.tv_sec - t0.tv_sec) + (double)(t1.tv_nsec - t0.tv_nsec) / 1e9;
    uint64_t mh = 0xCBF29CE484222325ull;
    for (int k = 0; k < nmem; k++)
        for (uint64_t a = mem_lo[k]; a < mem_hi[k]; a++) mh = (mh ^ ram[(uint32_t)a]) * FNV_PRIME;
    printf("END n=%lld cycles=%llu pc=%08X hash=%016llX mem=%016llX entries=%lld io=%llu/%llu stop=%s\n", n,
           (unsigned long long)c->cycles, c->pc, (unsigned long long)hash, (unsigned long long)mh, entries,
           (unsigned long long)io_bytes[0], (unsigned long long)io_bytes[1], stop);
    fprintf(stderr, "c: %lld instructions, %llu cycles in %.2f s: %.1f M cycles/s\n", n, (unsigned long long)c->cycles, secs,
            (double)c->cycles / secs / 1e6);
    if (coverage) {
        fprintf(stderr, "coverage: %llu distinct instruction addresses; kinds never executed:", (unsigned long long)distinct);
        for (uint32_t k = 0; k < 256; k++) {
            int grouped = k == 0x07 || k == 0x17 || k == 0x97 || k == 0x9F;
            for (uint32_t sub = 0; sub < (grouped ? 16u : 1u); sub++)
                if (!kinds[k * 16 + sub]) { if (grouped) fprintf(stderr, " %02X%X_", k, sub); else fprintf(stderr, " %02X__", k); }
        }
        fprintf(stderr, "\n");
    }
    if (!strcmp(stop, "undefined")) fprintf(stderr, "undefined instruction %04X at %08X\n", c->fault_op, c->pc);
    return 0;
}
