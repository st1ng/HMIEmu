/* frcore.c: an instruction interpreter for the Fujitsu FR CPU family (FR60 class, MB91460 series). See frcore.h.
 *
 * Build (object file, or a shared library for a host that loads it):
 *     cc -O2 -std=gnu11 -Wall -c frcore.c -o frcore.o
 * (gnu11 for the case ranges of the opcode switch; clang and gcc both accept them.)
 *     cc -O2 -std=gnu11 -Wall -shared -fPIC frcore.c -o libfrcore.dylib        (libfrcore.so on Linux)
 *
 * Reference: the FR core of the "Nikon firmware tools" emulator (instruction semantics, cycle counts, delay slots,
 * interrupt entry), checked instruction by instruction against it with hmiemu/dev/frcompare. Where that core differs from
 * the chip, this file follows the Java core, so that a run is the same run, and says so in a comment marked "Java core:".
 *
 * Layout of PS as kept in c->ps (the same bits the Java core returns for PS; every other bit reads 0):
 *     bits 20..16 ILM, bit 10 D1, bit 9 D0, bit 8 T, bit 5 S, bit 4 I, bit 3 N, bit 2 Z, bit 1 V, bit 0 C.
 */
#include "frcore.h"
#include <string.h>
#include <math.h>

#define PS_C 0x01u
#define PS_V 0x02u
#define PS_Z 0x04u
#define PS_N 0x08u
#define PS_I 0x10u
#define PS_S 0x20u
#define PS_T 0x100u
#define PS_D0 0x200u
#define PS_D1 0x400u
#define PS_ILM_SHIFT 16
#define PS_ILM_MASK (0x1Fu << PS_ILM_SHIFT)

#define LIKELY(x) __builtin_expect(!!(x), 1)
#define UNLIKELY(x) __builtin_expect(!!(x), 0)

/* ---- memory ------------------------------------------------------------------------------------------------------ */
/* Java core: addresses are used as they are; the chip ignores the low bits of a 16- or 32-bit access (and bit 0 of a
 * jump target), this core does not. */

static inline int is_io(FrCore *c, uint32_t a)
{
    if (LIKELY(c->is_io == 0)) return 0;
    if (c->io_hi != 0 && (a - c->io_lo) >= (c->io_hi - c->io_lo)) return 0;
    return c->is_io(c->opaque, a);
}

/* True when an access of n bytes at a can use the flat array. */
static inline int direct(FrCore *c, uint32_t a, unsigned n)
{
    return (uint64_t)a + n <= c->flat_size && !is_io(c, a);
}

static inline uint32_t ld8(FrCore *c, uint32_t a)
{
    if (LIKELY(direct(c, a, 1))) return c->flat[a];
    return c->read(c->opaque, a, 1) & 0xFFu;
}

static inline uint32_t ld16(FrCore *c, uint32_t a)
{
    a &= ~1u;                                           /* the chip ignores the low address bit of a halfword access and the low two bits of a word access */
    if (LIKELY(direct(c, a, 2))) return ((uint32_t)c->flat[a] << 8) | c->flat[a + 1];
    return c->read(c->opaque, a, 2) & 0xFFFFu;
}

static inline uint32_t ld32(FrCore *c, uint32_t a)
{
    a &= ~3u;
    if (LIKELY(direct(c, a, 4))) {
        uint32_t v;
        memcpy(&v, c->flat + a, 4);
        return __builtin_bswap32(v);
    }
    return c->read(c->opaque, a, 4);
}

static inline void st8(FrCore *c, uint32_t a, uint32_t v)
{
    if (LIKELY(direct(c, a, 1))) { c->flat[a] = (uint8_t)v; return; }
    c->write(c->opaque, a, v & 0xFFu, 1);
}

static inline void st16(FrCore *c, uint32_t a, uint32_t v)
{
    a &= ~1u;
    if (LIKELY(direct(c, a, 2))) { c->flat[a] = (uint8_t)(v >> 8); c->flat[a + 1] = (uint8_t)v; return; }
    c->write(c->opaque, a, v & 0xFFFFu, 2);
}

static inline void st32(FrCore *c, uint32_t a, uint32_t v)
{
    a &= ~3u;
    if (LIKELY(direct(c, a, 4))) { v = __builtin_bswap32(v); memcpy(c->flat + a, &v, 4); return; }
    c->write(c->opaque, a, v, 4);
}

/* Instruction fetch: the flat array without the I/O test (see frcore.h). */
static inline uint32_t fetch16(FrCore *c, uint32_t a)
{
    if (LIKELY((uint64_t)a + 2 <= c->flat_size)) return ((uint32_t)c->flat[a] << 8) | c->flat[a + 1];
    return c->read(c->opaque, a, 2) & 0xFFFFu;
}

/* ---- registers --------------------------------------------------------------------------------------------------- */

/* r[15] always holds the stack pointer S selects, and that stack pointer always equals r[15]: a write to either goes to
 * both (in the Java core the two are one object). */
static inline void set_r15(FrCore *c, uint32_t v)
{
    c->r[15] = v;
    if (c->ps & PS_S) c->usp = v; else c->ssp = v;
}

static inline void set_r(FrCore *c, unsigned i, uint32_t v)
{
    c->r[i] = v;
    if (i == 15) { if (c->ps & PS_S) c->usp = v; else c->ssp = v; }
}

static inline void set_ssp(FrCore *c, uint32_t v)
{
    c->ssp = v;
    if (!(c->ps & PS_S)) c->r[15] = v;
}

static inline void set_usp(FrCore *c, uint32_t v)
{
    c->usp = v;
    if (c->ps & PS_S) c->r[15] = v;
}

/* Dedicated registers by the number the instructions use: 0 TBR, 1 RP, 2 SSP, 3 USP, 4 MDH, 5 MDL. */
static inline uint32_t get_dedicated(FrCore *c, unsigned n)
{
    switch (n) {
    case 0: return c->tbr;
    case 1: return c->rp;
    case 2: return c->ssp;
    case 3: return c->usp;
    case 4: return c->mdh;
    case 6: case 7: return c->xr[n];     /* Rs 6 and 7 of the FR80/FR81 class: plain storage */
    default: return c->mdl;
    }
}

static inline void set_dedicated(FrCore *c, unsigned n, uint32_t v)
{
    switch (n) {
    case 0: c->tbr = v; break;
    case 1: c->rp = v; break;
    case 2: set_ssp(c, v); break;
    case 3: set_usp(c, v); break;
    case 4: c->mdh = v; break;
    case 6: case 7: c->xr[n] = v; break;
    default: c->mdl = v; break;
    }
}

/* The condition code part (S I N Z V C); a change of S switches r[15] to the other stack pointer. */
static inline void set_ccr(FrCore *c, uint32_t ccr)
{
    c->ps = (c->ps & ~0x3Fu) | (ccr & 0x3Fu);
    c->r[15] = (c->ps & PS_S) ? c->usp : c->ssp;
}

/* ILM. From a program (STILM, MOV Ri,PS, LD @R15+,PS) bit 4 cannot be cleared once it is set; RETI and interrupt entry
 * write all five bits. */
static inline void set_ilm(FrCore *c, uint32_t ilm, int from_program)
{
    uint32_t old = (c->ps >> PS_ILM_SHIFT) & 0x1Fu;
    uint32_t hi = (!(old & 0x10u) || !from_program) ? (ilm & 0x10u) : 0x10u;
    c->ps = (c->ps & ~PS_ILM_MASK) | ((hi | (ilm & 0x0Fu)) << PS_ILM_SHIFT);
}

void fr_set_ps(FrCore *c, uint32_t v, int from_program)
{
    set_ilm(c, (v >> 16) & 0xFFu, from_program);
    c->ps = (c->ps & ~0x700u) | (v & 0x700u);
    set_ccr(c, v & 0xFFu);
}

static inline void set_nz(FrCore *c, uint32_t n, uint32_t z)
{
    c->ps = (c->ps & ~(PS_N | PS_Z)) | (n << 3) | (z << 2);
}

static inline void set_nzvc(FrCore *c, uint32_t n, uint32_t z, uint32_t v, uint32_t cy)
{
    c->ps = (c->ps & ~0x0Fu) | (n << 3) | (z << 2) | (v << 1) | cy;
}

/* Addition a + b + carry_in with the Java core's flags. Z comes from the 32-bit result, except for ADDC, where the Java
 * core tests the whole 33-bit sum (Java core: so ADDC with a carry out and a zero result clears Z). */
static inline uint32_t add_flags(FrCore *c, uint32_t a, uint32_t b, uint32_t cin, int z_wide)
{
    uint64_t s = (uint64_t)a + b + cin;
    uint32_t r = (uint32_t)s;
    uint32_t s1 = a >> 31, s2 = b >> 31, sr = r >> 31;
    uint32_t z = z_wide ? (s == 0) : (r == 0);
    set_nzvc(c, sr, z, (~(s1 ^ s2)) & (s1 ^ sr) & 1u, (uint32_t)(s >> 32) & 1u);
    return r;
}

/* Subtraction a - b - borrow_in. Z is set only when the exact difference is 0 (for SUBC that is not the same as a zero
 * 32-bit result: Java core). C is bit 32 of the 64-bit two's complement difference, i.e. a borrow. */
static inline uint32_t sub_flags(FrCore *c, uint32_t a, uint32_t b, uint32_t cin)
{
    int64_t d = (int64_t)a - (int64_t)b - (int64_t)cin;
    uint32_t r = (uint32_t)d;
    uint32_t s1 = a >> 31, s2 = b >> 31, sr = r >> 31;
    set_nzvc(c, sr, d == 0, (s1 ^ s2) & (s1 ^ sr), (uint32_t)((uint64_t)d >> 32) & 1u);
    return r;
}

/* Position of the first bit that is 1, counted from bit 31 (bit 31 is position 0); 32 when there is none.
 * Java core: a word whose only 1 is bit 0 also gives 32, not 31. */
static inline uint32_t search_one(uint32_t v)
{
    if (v == 0) return 32;
    uint32_t n = (uint32_t)__builtin_clz(v);
    return n == 31 ? 32 : n;
}

static inline int32_t sext8(uint32_t v) { return (int32_t)(int8_t)(uint8_t)v; }

static inline int32_t sext11(uint32_t v) { return ((int32_t)(v << 21)) >> 21; }

/* PS and the return address go on the system stack; S becomes 0. */
static void push_frame(FrCore *c, uint32_t ret)
{
    set_ssp(c, c->ssp - 4);
    st32(c, c->ssp, c->ps);
    set_ssp(c, c->ssp - 4);
    st32(c, c->ssp, ret);
    set_ccr(c, c->ps & ~PS_S);
}

/* ---- public ------------------------------------------------------------------------------------------------------ */

void fr_reset(FrCore *c, uint32_t entry, uint32_t tbr)
{
    memset(c->r, 0, sizeof c->r);
    c->rp = c->ssp = c->usp = c->mdh = c->mdl = 0;
    c->ps = 0x0Fu << PS_ILM_SHIFT;
    c->tbr = tbr;
    c->pc = entry;
    c->has_next = c->has_ra = c->slot_done = c->no_irq = 0;
    c->next_pc = c->next_ra = 0;
    c->fault_op = 0;
}

int fr_in_delay_slot(FrCore *c) { return c->no_irq; }

int fr_accepts(FrCore *c, int icr)
{
    return (c->ps & PS_I) && (uint32_t)icr < ((c->ps >> PS_ILM_SHIFT) & 0x1Fu);
}

/* Java core: taking an interrupt costs no cycles here (the chip needs several); the I flag is left set. */
void fr_interrupt(FrCore *c, int vector, int icr)
{
    push_frame(c, c->pc);
    c->pc = ld32(c, c->tbr + 0x3FCu - (uint32_t)vector * 4u);
    set_ilm(c, (uint32_t)icr, 0);
}


/* ---- FR81 FPU (single precision; FR Family FR81 Programming Manual, chapter 7). First word 0x07xx (load class) or 0x17xx (store class), second word the registers.
 * Not modelled: exceptions and the exception flags (FCR.ECF/CEF), rounding modes other than nearest. FCC lives in FCR bits 31..28 (E L G U). ---- */
static inline float fr_f(FrCore *c, unsigned n) { float f; memcpy(&f, &c->fpr[n & 15], 4); return f; }
static inline void fr_setf(FrCore *c, unsigned n, float f) { memcpy(&c->fpr[n & 15], &f, 4); }

/* returns 1 when op is an FPU instruction (executed; *npc and *cyc set), 0 when it is not one */
static int fpu_exec(FrCore *c, uint32_t pc, uint32_t op, uint32_t *npc, int *cyc)
{
    const uint32_t hi = op >> 8, lo = op & 0xFFu; uint32_t w2, a; unsigned rj = op & 15u;
    if (hi != 0x07 && hi != 0x17) return 0;
    if (hi == 0x07 && (lo >> 4) == 0xA) {                         /* calculation */
        unsigned k, j, i; float x, y;
        w2 = fetch16(c, pc + 2); k = (w2 >> 8) & 15; j = (w2 >> 4) & 15; i = w2 & 15; *npc = pc + 4;
        switch (lo & 15) {
        case 0x0: fr_setf(c, i, fr_f(c, k) + fr_f(c, j)); break;
        case 0x2: fr_setf(c, i, fr_f(c, k) - fr_f(c, j)); break;
        case 0x4: x = fr_f(c, k); y = fr_f(c, j);
            c->xr[7] = (c->xr[7] & 0x0FFFFFFFu) | ((x != x || y != y) ? 0x10000000u : x == y ? 0x80000000u : x < y ? 0x40000000u : 0x20000000u); break;
        case 0x5: fr_setf(c, i, fr_f(c, k) * fr_f(c, j) + fr_f(c, i)); break;
        case 0x6: fr_setf(c, i, fr_f(c, k) * fr_f(c, j) - fr_f(c, i)); break;
        case 0x7: fr_setf(c, i, fr_f(c, k) * fr_f(c, j)); break;
        case 0x8: fr_setf(c, i, (float)(int32_t)c->fpr[j]); break;
        case 0x9: x = fr_f(c, j); c->fpr[i] = x != x ? 0u : x >= 2147483648.0f ? 0x7FFFFFFFu : x <= -2147483648.0f ? 0x80000000u : (uint32_t)(int32_t)nearbyintf(x); break;
        case 0xA: fr_setf(c, i, fr_f(c, k) / fr_f(c, j)); break;
        case 0xB: fr_setf(c, i, sqrtf(fr_f(c, j))); break;
        case 0xC: c->fpr[i] = c->fpr[j] & 0x7FFFFFFFu; break;
        case 0xE: c->fpr[i] = c->fpr[j]; break;
        case 0xF: c->fpr[i] = c->fpr[j] ^ 0x80000000u; break;
        default: return 0;
        }
        *cyc = 1; return 1;
    }
    if (lo >> 4 == 0x3 && (hi == 0x07 || hi == 0x17)) {           /* MOV Rj,FRi / MOV FRi,Rj */
        w2 = fetch16(c, pc + 2); *npc = pc + 4; *cyc = 1;
        if (hi == 0x07) { c->fpr[w2 & 15] = c->r[rj]; } else { set_r(c, rj, c->fpr[w2 & 15]); }
        return 1;
    }
    if ((lo >> 4) >= 0xC) {
        unsigned i;
        w2 = fetch16(c, pc + 2); i = w2 & 15; *npc = pc + 4; *cyc = 1;
        if (lo >= 0xF0) {                                         /* FBcc / FBcc:D */
            int32_t off = (int16_t)w2; unsigned cc = lo & 15, fcc = c->xr[7] >> 28; int take = cc == 0xF || (cc & fcc) != 0;
            if (hi == 0x07) { if (take) { *npc = pc + 4 + (uint32_t)(off * 2); *cyc = 2; } }
            else if (take) { c->next_pc = pc + 4 + (uint32_t)(off * 2); c->has_next = 1; c->slot_done = 0; }
            return 1;
        }
        if (lo >= 0xC0 && lo <= 0xCF) a = c->r[rj];
        else if (lo >= 0xE0 && lo <= 0xEF) a = c->r[13] + c->r[rj];
        else if (lo >= 0xD0 && lo <= 0xD7) {
            int32_t o = (int32_t)((((uint32_t)(lo & 3) << 12) | (w2 >> 4)) << 18) >> 18;       /* o14 signed, times 4 */
            uint32_t u = ((uint32_t)(lo & 3) << 12) | (w2 >> 4);
            a = (lo & 4) ? c->r[15] + u * 4u : c->r[14] + (uint32_t)(o * 4);
        }
        else if (lo >= 0xD8 && lo <= 0xDB) {                       /* FLD @R15+ / FST @-R15 */
            if (hi == 0x07) { c->fpr[i] = ld32(c, c->r[15]); set_r15(c, c->r[15] + 4); }
            else { set_r15(c, c->r[15] - 4); st32(c, c->r[15], c->fpr[i]); }
            *cyc = 2; return 1;
        }
        else if (lo >= 0xDC && lo <= 0xDF) {                       /* FLDM / FSTM */
            if (hi == 0x07) { for (int q = 15; q >= 0; q--) { if (w2 >> q & 1) { c->fpr[q] = ld32(c, c->r[15]); set_r15(c, c->r[15] + 4); } } }
            else { for (int p = 15; p >= 0; p--) { if (w2 >> p & 1) { set_r15(c, c->r[15] - 4); st32(c, c->r[15], c->fpr[15 - p]); } } }
            *cyc = 2; return 1;
        }
        else return 0;
        if (hi == 0x07) { c->fpr[i] = ld32(c, a); } else { st32(c, a, c->fpr[i]); }
        *cyc = 2; return 1;
    }
    return 0;
}

int fr_step(FrCore *c)
{
    const uint32_t pc = c->pc;
    const uint32_t op = fetch16(c, pc);
    const unsigned ri = op & 0xFu;          /* Ri: bits 3..0 */
    const unsigned rj = (op >> 4) & 0xFu;   /* Rj, or a 4-bit operand: bits 7..4 */
    const uint32_t u8 = op & 0xFFu;         /* 8-bit operand of the one-byte-opcode forms */
    uint32_t npc = pc + 2;
    int cyc = 1;
    uint32_t a, v, t;

    switch (op >> 8) {
    /* ---- loads and stores with register addressing ---- */
    case 0x00: set_r(c, ri, ld32(c, c->r[13] + c->r[rj])); break;
    case 0x01: set_r(c, ri, ld16(c, c->r[13] + c->r[rj])); break;
    case 0x02: set_r(c, ri, ld8(c, c->r[13] + c->r[rj])); break;
    case 0x03: set_r(c, ri, ld32(c, c->r[15] + rj * 4u)); break;
    case 0x04: set_r(c, ri, ld32(c, c->r[rj])); break;
    case 0x05: set_r(c, ri, ld16(c, c->r[rj])); break;
    case 0x06: set_r(c, ri, ld8(c, c->r[rj])); break;
    case 0x07:
        if (fpu_exec(c, pc, op, &npc, &cyc)) { break; }
        if (rj == 0) {                                           /* LD @R15+,Ri */
            v = ld32(c, c->r[15]);
            set_r(c, ri, v);
            set_r15(c, c->r[15] + 4);                            /* Ri = R15 ends as the loaded word + 4 */
        } else if (rj == 1) {                                    /* MOV Ri,PS */
            fr_set_ps(c, c->r[ri], 1);
        } else if (u8 == 0xDC) {                                 /* pop of the extension registers (mask word 0x00FF at the interrupt exits) */
            uint32_t m = fetch16(c, pc + 2); npc = pc + 4;
            for (int q = 0; q < 16; q++) { if (m >> q & 1) { c->xr[15 - q] = ld32(c, c->r[15]); set_r15(c, c->r[15] + 4); } }
        } else if (rj == 2) {                                    /* CALL label20 (4 bytes; the target is relative to the next instruction) */
            uint32_t off = (ri << 16) | fetch16(c, pc + 2);
            if (off & 0x80000u) { off |= 0xFFF00000u; }
            c->rp = pc + 4; npc = pc + 4 + off * 2u; cyc = 2;
        } else if (rj == 8 && ri <= 7) {                         /* LD @R15+,Rs */
            v = ld32(c, c->r[15]);
            set_dedicated(c, ri, v);
            set_r15(c, c->r[15] + 4);
        } else if (u8 == 0x90) {                                 /* LD @R15+,PS */
            v = ld32(c, c->r[15]);
            fr_set_ps(c, v, 1);
            /* Java core: the increment applies to the stack pointer the new S selects. */
            set_r15(c, c->r[15] + 4);
            cyc = 3;
        } else goto undefined;
        break;
    case 0x08: c->r[13] = ld32(c, u8 * 4u); break;
    case 0x09: c->r[13] = ld16(c, u8 * 2u); break;
    case 0x0A: c->r[13] = ld8(c, u8); break;
    case 0x0B:                                                   /* DMOV @dir10,@-R15 */
        set_r15(c, c->r[15] - 4);
        a = c->r[15];
        st32(c, a, ld32(c, u8 * 4u));
        cyc = 2;
        break;
    case 0x0C: v = ld32(c, u8 * 4u); st32(c, c->r[13], v); c->r[13] += 4; cyc = 2; break;
    case 0x0D: v = ld16(c, u8 * 2u); st16(c, c->r[13], v); c->r[13] += 2; cyc = 2; break;
    case 0x0E: v = ld8(c, u8); st8(c, c->r[13], v); c->r[13] += 1; cyc = 2; break;
    case 0x0F:                                                   /* ENTER #u10 */
        st32(c, c->r[15] - 4, c->r[14]);
        c->r[14] = c->r[15] - 4;
        set_r15(c, c->r[15] - u8 * 4u);
        cyc = 2;
        break;
    case 0x10: st32(c, c->r[13] + c->r[rj], c->r[ri]); break;
    case 0x11: st16(c, c->r[13] + c->r[rj], c->r[ri]); break;
    case 0x12: st8(c, c->r[13] + c->r[rj], c->r[ri]); break;
    case 0x13: st32(c, c->r[15] + rj * 4u, c->r[ri]); break;
    case 0x14: st32(c, c->r[rj], c->r[ri]); break;
    case 0x15: st16(c, c->r[rj], c->r[ri]); break;
    case 0x16: st8(c, c->r[rj], c->r[ri]); break;
    case 0x17:
        if (fpu_exec(c, pc, op, &npc, &cyc)) { break; }
        if (rj == 0) {                                           /* ST Ri,@-R15 (R15 itself: its value before the decrement) */
            v = c->r[ri];
            set_r15(c, c->r[15] - 4);
            st32(c, c->r[15], v);
        } else if (rj == 1) {                                    /* MOV PS,Ri */
            set_r(c, ri, c->ps);
        } else if (u8 == 0xDC) {                                 /* push of the extension registers named by the mask word (FR80/FR81 class; the interrupt entries use 0xFF00): kept as plain words, no unit models them */
            uint32_t m = fetch16(c, pc + 2); npc = pc + 4;
            for (int q = 0; q < 16; q++) { if (m >> q & 1) { set_r15(c, c->r[15] - 4); st32(c, c->r[15], c->xr[q]); } }
        } else if (rj == 2) {                                    /* CALL:D label20 (4 bytes; one delay slot after it, return address = the instruction after the slot) */
            uint32_t off = (ri << 16) | fetch16(c, pc + 2);
            if (off & 0x80000u) { off |= 0xFFF00000u; }
            c->next_pc = pc + 4 + off * 2u; c->next_ra = pc + 6;
            c->has_next = c->has_ra = 1; c->slot_done = 0; npc = pc + 4;
        } else if (rj == 8 && ri <= 7) {                         /* ST Rs,@-R15 (SSP or USP in use: the decremented value) */
            set_r15(c, c->r[15] - 4);
            st32(c, c->r[15], get_dedicated(c, ri));
        } else if (u8 == 0x90) {                                 /* ST PS,@-R15 */
            set_r15(c, c->r[15] - 4);
            st32(c, c->r[15], c->ps);
        } else goto undefined;
        break;
    case 0x18: st32(c, u8 * 4u, c->r[13]); break;
    case 0x19: st16(c, u8 * 2u, c->r[13]); break;
    case 0x1A: st8(c, u8, c->r[13]); break;
    case 0x1B:                                                   /* DMOV @R15+,@dir10 */
        st32(c, u8 * 4u, ld32(c, c->r[15]));
        set_r15(c, c->r[15] + 4);
        cyc = 2;
        break;
    case 0x1C: v = ld32(c, c->r[13]); st32(c, u8 * 4u, v); c->r[13] += 4; cyc = 2; break;
    case 0x1D: v = ld16(c, c->r[13]); st16(c, u8 * 2u, v); c->r[13] += 2; cyc = 2; break;
    case 0x1E: v = ld8(c, c->r[13]); st8(c, u8, v); c->r[13] += 1; cyc = 2; break;
    case 0x1F:                                                   /* INT #u8 */
        push_frame(c, pc + 2);
        npc = ld32(c, c->tbr + 0x3FCu - u8 * 4u);
        c->ps &= ~PS_I;
        cyc = 6;
        break;

    /* ---- frame pointer relative: 8-bit signed displacement in bits 11..4 ---- */
    case 0x20 ... 0x2F: set_r(c, ri, ld32(c, c->r[14] + (uint32_t)sext8(op >> 4) * 4u)); break;
    case 0x30 ... 0x3F: st32(c, c->r[14] + (uint32_t)sext8(op >> 4) * 4u, c->r[ri]); break;
    case 0x40 ... 0x4F: set_r(c, ri, ld16(c, c->r[14] + (uint32_t)sext8(op >> 4) * 2u)); break;
    case 0x50 ... 0x5F: st16(c, c->r[14] + (uint32_t)sext8(op >> 4) * 2u, c->r[ri]); break;
    case 0x60 ... 0x6F: set_r(c, ri, ld8(c, c->r[14] + (uint32_t)sext8(op >> 4))); break;
    case 0x70 ... 0x7F: st8(c, c->r[14] + (uint32_t)sext8(op >> 4), c->r[ri]); break;

    /* ---- logic, bit operations, multiple load and store ---- */
    case 0x80: a = c->r[ri]; st8(c, a, ld8(c, a) & (0xF0u | rj)); cyc = 3; break;          /* BANDL */
    case 0x81: a = c->r[ri]; st8(c, a, ld8(c, a) & ((rj << 4) | 0x0Fu)); cyc = 3; break;   /* BANDH */
    case 0x82: v = c->r[ri] & c->r[rj]; set_r(c, ri, v); set_nz(c, v >> 31, v == 0); break;
    case 0x83: set_ccr(c, (c->ps & 0x3Fu) & u8); break;                                     /* ANDCCR */
    case 0x84: a = c->r[ri]; v = ld32(c, a) & c->r[rj]; st32(c, a, v); set_nz(c, v >> 31, v == 0); cyc = 3; break;
    case 0x85: a = c->r[ri]; v = ld16(c, a) & c->r[rj]; st16(c, a, v); set_nz(c, (v >> 15) & 1u, v == 0); cyc = 3; break;
    case 0x86: a = c->r[ri]; v = ld8(c, a) & c->r[rj]; st8(c, a, v); set_nz(c, (v >> 7) & 1u, v == 0); cyc = 3; break;
    case 0x87: set_ilm(c, u8, 1); break;                                                    /* STILM */
    case 0x88: v = ld8(c, c->r[ri]) & rj; set_nz(c, 0, v == 0); cyc = 3; break;             /* BTSTL */
    case 0x89: v = ld8(c, c->r[ri]) & (rj << 4); set_nz(c, v >> 7, v == 0); cyc = 3; break; /* BTSTH */
    case 0x8A:                                                                              /* XCHB @Rj,Ri */
        t = c->r[ri];
        set_r(c, ri, ld8(c, c->r[rj]));
        /* Java core: the store address is read after Ri was written, so with Ri = Rj it is the loaded byte. */
        st8(c, c->r[rj], t);
        cyc = 2;
        break;
    case 0x8B: set_r(c, ri, c->r[rj]); break;                                               /* MOV Rj,Ri */
    case 0x8C: case 0x8D: {                                                                 /* LDM0, LDM1 */
        unsigned base = (op & 0x100u) ? 8 : 0, n = 0;
        for (unsigned b = 0; b < 8; b++)
            if (u8 & (1u << b)) {
                v = ld32(c, c->r[15]);
                set_r(c, base + b, v);
                set_r15(c, c->r[15] + 4);
                n++;
            }
        cyc = (int)n + 1;
        break;
    }
    case 0x8E:                                                                              /* STM0: bit 0 is R7 ... bit 7 is R0 */
        t = 0;
        for (unsigned b = 0; b < 8; b++)
            if (u8 & (1u << b)) { set_r15(c, c->r[15] - 4); st32(c, c->r[15], c->r[7 - b]); t++; }
        cyc = (int)t + 1;
        break;
    case 0x8F:                                                                              /* STM1: bit 0 is R15 ... bit 7 is R8 */
        t = 0;
        if (u8 & 1u) { set_r15(c, c->r[15] - 4); st32(c, c->r[15], c->r[15] + 4); t++; }
        for (unsigned b = 1; b < 8; b++)
            if (u8 & (1u << b)) { set_r15(c, c->r[15] - 4); st32(c, c->r[15], c->r[15 - b]); t++; }
        cyc = (int)t + 1;
        break;
    case 0x90: a = c->r[ri]; st8(c, a, ld8(c, a) | rj); cyc = 3; break;                     /* BORL */
    case 0x91: a = c->r[ri]; st8(c, a, ld8(c, a) | (rj << 4)); cyc = 3; break;              /* BORH */
    case 0x92: v = c->r[ri] | c->r[rj]; set_r(c, ri, v); set_nz(c, v >> 31, v == 0); break;
    case 0x93: set_ccr(c, (c->ps & 0x3Fu) | u8); break;                                     /* ORCCR */
    case 0x94: a = c->r[ri]; v = ld32(c, a) | c->r[rj]; st32(c, a, v); set_nz(c, v >> 31, v == 0); cyc = 3; break;
    /* Java core: for ORH, ORB, EORH and EORB, Z is taken from the full 32-bit result before it is cut to the stored
     * width, so set bits of Rj above that width clear Z. N is the top bit of the stored width. */
    case 0x95: a = c->r[ri]; v = ld16(c, a) | c->r[rj]; st16(c, a, v); set_nz(c, (v >> 15) & 1u, v == 0); cyc = 3; break;
    case 0x96: a = c->r[ri]; v = ld8(c, a) | c->r[rj]; st8(c, a, v); set_nz(c, (v >> 7) & 1u, v == 0); cyc = 3; break;
    case 0x97:
        switch (rj) {
        case 0x0: npc = c->r[ri]; cyc = 2; break;                                           /* JMP @Ri */
        case 0x1: c->rp = pc + 2; npc = c->r[ri]; cyc = 2; break;                           /* CALL @Ri */
        case 0x2:                                                                           /* RET */
            if (ri != 0) goto undefined;
            npc = c->rp; cyc = 2;
            break;
        case 0x3:                                                                           /* RETI */
            if (ri != 0) goto undefined;
            npc = ld32(c, c->r[15]);
            set_r15(c, c->r[15] + 8);
            fr_set_ps(c, ld32(c, c->r[15] - 4), 0);
            cyc = 4;
            break;
        case 0x4:                                                                           /* DIV0S */
            t = c->mdl >> 31;
            c->ps = (c->ps & ~(PS_D0 | PS_D1)) | (t << 9) | ((t ^ (c->r[ri] >> 31)) << 10);
            c->mdh = (uint32_t)((int32_t)c->mdl >> 31);
            break;
        case 0x5: c->ps &= ~(PS_D0 | PS_D1); c->mdh = 0; break;                             /* DIV0U */
        case 0x6: {                                                                         /* DIV1 */
            uint32_t hi = (c->mdh << 1) | (c->mdl >> 31), lo = c->mdl << 1;
            int64_t r64 = (c->ps & PS_D1) ? (int64_t)hi + (int64_t)c->r[ri] : (int64_t)hi - (int64_t)c->r[ri];
            uint32_t r32 = (uint32_t)r64, cy = (uint32_t)((uint64_t)r64 >> 32) & 1u;
            c->ps = (c->ps & ~(PS_Z | PS_C)) | ((uint32_t)(r32 == 0) << 2) | cy;
            if ((((c->ps >> 9) & 1u) ^ ((c->ps >> 10) & 1u) ^ cy) == 0) { hi = r32; lo |= 1u; }
            c->mdh = hi; c->mdl = lo;
            break;
        }
        case 0x7:                                                                           /* DIV2 */
            /* Java core: the sum or difference is formed in 32 bits, so C always ends as 0. */
            v = (c->ps & PS_D1) ? c->mdh + c->r[ri] : c->mdh - c->r[ri];
            c->ps = (c->ps & ~(PS_Z | PS_C)) | ((uint32_t)(v == 0) << 2);
            if (v == 0) c->mdh = 0;
            break;
        case 0x8: set_r(c, ri, (uint32_t)(int32_t)(int8_t)c->r[ri]); break;                 /* EXTSB */
        case 0x9: set_r(c, ri, c->r[ri] & 0xFFu); break;                                    /* EXTUB */
        case 0xA: set_r(c, ri, (uint32_t)(int32_t)(int16_t)c->r[ri]); break;                /* EXTSH */
        case 0xB: set_r(c, ri, c->r[ri] & 0xFFFFu); break;                                  /* EXTUH */
        case 0xC: set_r(c, ri, search_one(~c->r[ri])); break;                               /* SRCH0 */
        case 0xD: set_r(c, ri, search_one(c->r[ri])); break;                                /* SRCH1 */
        case 0xE:                                                                           /* SRCHC */
            v = c->r[ri];
            set_r(c, ri, search_one((v & 0x80000000u) ? ~v : v));
            break;
        default: goto undefined;
        }
        break;
    case 0x98: a = c->r[ri]; st8(c, a, ld8(c, a) ^ rj); cyc = 3; break;                     /* BEORL */
    case 0x99: a = c->r[ri]; st8(c, a, ld8(c, a) ^ (rj << 4)); cyc = 3; break;              /* BEORH */
    case 0x9A: v = c->r[ri] ^ c->r[rj]; set_r(c, ri, v); set_nz(c, v >> 31, v == 0); break;
    case 0x9B:                                                                              /* LDI:20 */
        set_r(c, ri, (rj << 16) | fetch16(c, pc + 2));
        npc = pc + 4; cyc = 2;
        break;
    case 0x9C: a = c->r[ri]; v = ld32(c, a) ^ c->r[rj]; st32(c, a, v); set_nz(c, v >> 31, v == 0); cyc = 3; break;
    case 0x9D: a = c->r[ri]; v = ld16(c, a) ^ c->r[rj]; st16(c, a, v); set_nz(c, (v >> 15) & 1u, v == 0); cyc = 3; break;
    case 0x9E: a = c->r[ri]; v = ld8(c, a) ^ c->r[rj]; st8(c, a, v); set_nz(c, (v >> 7) & 1u, v == 0); cyc = 3; break;
    case 0x9F:
        switch (rj) {
        case 0x0: c->next_pc = c->r[ri]; c->has_next = 1; c->slot_done = 0; break;          /* JMP:D @Ri */
        case 0x1:                                                                           /* CALL:D @Ri */
            c->next_pc = c->r[ri]; c->next_ra = pc + 4; c->has_next = c->has_ra = 1; c->slot_done = 0;
            break;
        case 0x2:                                                                           /* RET:D */
            if (ri != 0) goto undefined;
            c->next_pc = c->rp; c->has_next = 1; c->slot_done = 0;
            break;
        case 0x3:                                                                           /* INTE */
            if (ri != 0) goto undefined;
            push_frame(c, pc + 2);
            set_ilm(c, 4, 0);
            npc = ld32(c, c->tbr + 0x3D8u);
            cyc = 6;
            break;
        case 0x6:                                                                           /* DIV3 */
            if (ri != 0) goto undefined;
            if (c->ps & PS_Z) c->mdl += 1;
            break;
        case 0x7:                                                                           /* DIV4S */
            if (ri != 0) goto undefined;
            if (c->ps & PS_D1) c->mdl = 0u - c->mdl;
            break;
        case 0x8:                                                                           /* LDI:32 */
            v = fetch16(c, pc + 2) << 16;
            v |= fetch16(c, pc + 4);
            set_r(c, ri, v);
            npc = pc + 6; cyc = 3;
            break;
        case 0x9:                                                                           /* LEAVE */
            if (ri != 0) goto undefined;
            set_r15(c, c->r[14] + 4);
            c->r[14] = ld32(c, c->r[15] - 4);
            break;
        case 0xA:                                                                           /* NOP */
            if (ri != 0) goto undefined;
            break;
        default: goto undefined;   /* includes the coprocessor instructions, which the Java core lacks */
        }
        break;

    /* ---- arithmetic ---- */
    case 0xA0: set_r(c, ri, c->r[ri] + rj); break;                                          /* ADDN #i4 */
    case 0xA1: set_r(c, ri, c->r[ri] + (rj | 0xFFFFFFF0u)); break;                          /* ADDN2 #i4 */
    case 0xA2: set_r(c, ri, c->r[ri] + c->r[rj]); break;                                    /* ADDN Rj */
    case 0xA3: set_r15(c, c->r[15] + (uint32_t)sext8(u8) * 4u); break;                      /* ADDSP */
    case 0xA4: set_r(c, ri, add_flags(c, c->r[ri], rj, 0, 0)); break;                       /* ADD #i4 */
    case 0xA5: set_r(c, ri, add_flags(c, c->r[ri], rj | 0xFFFFFFF0u, 0, 0)); break;         /* ADD2 #i4 */
    case 0xA6: set_r(c, ri, add_flags(c, c->r[ri], c->r[rj], 0, 0)); break;                 /* ADD */
    case 0xA7: set_r(c, ri, add_flags(c, c->r[ri], c->r[rj], c->ps & PS_C, 1)); break;      /* ADDC */
    case 0xA8: sub_flags(c, c->r[ri], rj, 0); break;                                        /* CMP #i4 */
    case 0xA9: sub_flags(c, c->r[ri], rj | 0xFFFFFFF0u, 0); break;                          /* CMP2 #i4 */
    case 0xAA: sub_flags(c, c->r[ri], c->r[rj], 0); break;                                  /* CMP */
    case 0xAB: {                                                                            /* MULU */
        uint64_t p = (uint64_t)c->r[ri] * c->r[rj];
        c->mdh = (uint32_t)(p >> 32); c->mdl = (uint32_t)p;
        c->ps = (c->ps & ~(PS_N | PS_Z | PS_V)) | ((uint32_t)(p >> 31) & 1u) << 3 | (uint32_t)(p == 0) << 2
              | ((uint32_t)(p >> 32) & 1u) << 1;
        cyc = 5;
        break;
    }
    case 0xAC: set_r(c, ri, sub_flags(c, c->r[ri], c->r[rj], 0)); break;                   /* SUB */
    case 0xAD: set_r(c, ri, sub_flags(c, c->r[ri], c->r[rj], c->ps & PS_C)); break;        /* SUBC */
    case 0xAE: set_r(c, ri, c->r[ri] - c->r[rj]); break;                                    /* SUBN */
    case 0xAF: {                                                                            /* MUL */
        int64_t p = (int64_t)(int32_t)c->r[rj] * (int64_t)(int32_t)c->r[ri];
        uint64_t q = (uint64_t)p;
        c->mdh = (uint32_t)(q >> 32); c->mdl = (uint32_t)q;
        c->ps = (c->ps & ~(PS_N | PS_Z | PS_V)) | ((uint32_t)(q >> 31) & 1u) << 3 | (uint32_t)(q == 0) << 2
              | ((uint32_t)(q >> 32) & 1u) << 1;
        cyc = 5;
        break;
    }

    /* ---- shifts and dedicated register moves ----
     * Java core: a shift by 0 clears C (the chip leaves C as it was); the LSL forms take Z from the shifted value before it
     * is cut to 32 bits, so 1 bits shifted out past bit 31 clear Z; LSR2 always clears N. V is left as it was. */
    case 0xB0: case 0xB8: case 0xB1: case 0xB9: case 0xB2: case 0xBA: {   /* LSR, ASR (#u4, #u4+16, Rj) */
        uint32_t x = c->r[ri], s;
        unsigned kind = (op >> 8) & 3u;
        s = kind == 2 ? (c->r[rj] & 0x1Fu) : kind == 1 ? rj + 16 : rj;
        int arith = (op & 0x0800u) != 0;
        v = arith ? (uint32_t)((int32_t)x >> s) : x >> s;
        t = s == 0 ? 0 : (x >> (s - 1)) & 1u;
        /* Java core: LSR2 (shift by 16..31) always clears N. */
        set_nzvc(c, (!arith && kind == 1) ? 0 : v >> 31, v == 0, (c->ps >> 1) & 1u, t);
        set_r(c, ri, v);
        break;
    }
    case 0xB4: case 0xB5: case 0xB6: {                                    /* LSL (#u4, #u4+16, Rj) */
        unsigned kind = (op >> 8) & 3u;
        uint32_t s = kind == 2 ? (c->r[rj] & 0x1Fu) : kind == 1 ? rj + 16 : rj;
        uint64_t w = (uint64_t)c->r[ri] << s;
        set_nzvc(c, (uint32_t)(w >> 31) & 1u, w == 0, (c->ps >> 1) & 1u, (uint32_t)(w >> 32) & 1u);
        set_r(c, ri, (uint32_t)w);
        break;
    }
    case 0xB3: if (rj > 7) goto undefined; set_dedicated(c, rj, c->r[ri]); break;          /* MOV Ri,Rs */
    case 0xB7: if (rj > 7) goto undefined; set_r(c, ri, get_dedicated(c, rj)); break;      /* MOV Rs,Ri */
    case 0xBB:                                                                              /* MULUH */
        v = (c->r[rj] & 0xFFFFu) * (c->r[ri] & 0xFFFFu);
        c->mdl = v; set_nz(c, v >> 31, v == 0); cyc = 3;
        break;
    case 0xBF:                                                                              /* MULH */
        v = (uint32_t)((int32_t)(int16_t)c->r[rj] * (int32_t)(int16_t)c->r[ri]);
        c->mdl = v; set_nz(c, v >> 31, v == 0); cyc = 3;
        break;

    /* ---- immediate load, calls and branches ---- */
    case 0xC0 ... 0xCF: set_r(c, ri, (op >> 4) & 0xFFu); break;                             /* LDI:8 */
    case 0xD0 ... 0xD7: c->rp = pc + 2; npc = pc + 2 + (uint32_t)sext11(op) * 2u; cyc = 2; break;
    case 0xD8 ... 0xDF:
        c->next_pc = pc + 2 + (uint32_t)sext11(op) * 2u; c->next_ra = pc + 4;
        c->has_next = c->has_ra = 1; c->slot_done = 0;
        break;
    case 0xE0 ... 0xEF: case 0xF0 ... 0xFF: {
        uint32_t p = c->ps, n = (p >> 3) & 1u, z = (p >> 2) & 1u, vv = (p >> 1) & 1u, cy = p & 1u, take;
        switch ((op >> 8) & 0xFu) {
        case 0x0: take = 1; break;
        case 0x1: take = 0; break;
        case 0x2: take = z; break;
        case 0x3: take = !z; break;
        case 0x4: take = cy; break;
        case 0x5: take = !cy; break;
        case 0x6: take = n; break;
        case 0x7: take = !n; break;
        case 0x8: take = vv; break;
        case 0x9: take = !vv; break;
        case 0xA: take = vv ^ n; break;
        case 0xB: take = !(vv ^ n); break;
        case 0xC: take = (vv ^ n) | z; break;
        case 0xD: take = !((vv ^ n) | z); break;
        case 0xE: take = cy | z; break;
        default: take = !(cy | z); break;
        }
        if (take) {
            uint32_t target = pc + 2 + (uint32_t)sext8(u8) * 2u;
            if (op & 0x1000u) {
                /* Delayed form. Java core: a delayed branch that is not taken has no delay slot at all (the next
                 * instruction is an ordinary one, and an interrupt may come before it). */
                c->next_pc = target; c->has_next = 1; c->slot_done = 0;
            } else {
                npc = target; cyc = 2;
            }
        }
        break;
    }
    default:
        goto undefined;
    }

    c->pc = npc;
    if (c->has_next) {
        if (c->slot_done) {
            c->pc = c->next_pc;
            c->has_next = 0;
            if (c->has_ra) { c->rp = c->next_ra; c->has_ra = 0; }
        } else {
            c->slot_done = 1;
        }
        c->no_irq = 1;
    } else {
        c->no_irq = 0;
    }
    c->cycles += (uint64_t)cyc;
    return cyc;

undefined:
    c->fault_op = op;
    return -1;
}
