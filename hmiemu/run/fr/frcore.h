/* frcore.h: an instruction interpreter for the Fujitsu FR CPU family (FR60 class, as in the MB91460 series).
 *
 * The behavioural reference is the FR core of the "Nikon firmware tools" emulator (Java), which the cluster runners used
 * before this core: the same instructions, the same cycle count per instruction, the same handling of delay slots and the
 * same interrupt entry, including the places where that core differs from the chip (they are marked in frcore.c).
 *
 * Memory: bytes 0 .. flat_size-1 of the address space are the big-endian array "flat" and are read and written directly.
 * Every other address, and every address for which is_io() answers nonzero, goes through read() and write(), once per
 * access of the instruction (a 32-bit load is one read() call of size 4). Instruction fetches inside flat read the array
 * directly (also at is_io addresses: the Java core fetches without its data listeners); fetches outside flat use read()
 * with size 2. A write that goes through write() is not also stored into flat: the host does that if it wants to.
 * The core does not align addresses (the Java core does not either): a 32-bit access at an odd address touches the four
 * bytes from that address on, and a jump to an odd address fetches from it.
 */
#ifndef FRCORE_H
#define FRCORE_H

#include <stdint.h>

typedef struct FrCore {
    uint32_t r[16];            /* general registers; r[15] is the stack pointer in use (SSP when S is 0, USP when S is 1) */
    uint32_t pc, ps, tbr, rp, ssp, usp, mdh, mdl;
    uint64_t cycles;           /* cycles executed so far (the Java emulator's total cycle count) */

    void *opaque;              /* passed to the callbacks */
    uint8_t *flat; uint32_t flat_size;
    int (*is_io)(void *opaque, uint32_t addr);
    uint32_t (*read)(void *opaque, uint32_t addr, int size);
    void (*write)(void *opaque, uint32_t addr, uint32_t value, int size);

    /* Added fields. */
    uint32_t io_lo, io_hi;     /* is_io() is asked only for addresses in [io_lo, io_hi); io_hi == 0 means: ask for every address */
    uint32_t xr[16];           /* Rs 6 (BP) and 7 (FCR) are kept in xr[6], xr[7]; the other entries are unused */
    uint32_t fpr[16];          /* FR0..FR15, single-precision bit patterns (FR81S FPU) */
    uint32_t fault_op;         /* the instruction word when fr_step met an instruction the Java core does not implement */

    /* Delay slot state (the Java emulator's context.nextPc / nextReturnAddress / delaySlotDone). Private. */
    uint32_t next_pc, next_ra;
    uint8_t has_next, has_ra, slot_done;
    uint8_t no_irq;            /* the last step was a delayed branch or its delay slot: the Java core looks at no interrupt then */
} FrCore;

/* Puts the processor registers in the state the Java core's reset gives (FrCPUState.reset() followed by pc = entry):
 * all registers 0, ILM 15, flags 0, S 0. tbr is set as given (the Java core itself sets 0x000FFC00).
 * Clears the delay slot state and fault_op. Leaves cycles, flat, the callbacks and the I/O window alone.
 * (The Java emulator keeps its delay slot state over FrCPUState.reset(), so a reset made in the middle of a delayed branch,
 * as HudRun's reset after a jump out of the image could be, continues differently there.) */
void fr_reset(FrCore *c, uint32_t entry, uint32_t tbr);

/* Executes one instruction, with the delay slot handling of the Java emulator: after a delayed branch the next step runs
 * the slot instruction and then goes to the target. Returns the cycles the instruction took (>= 1), also added to cycles.
 * Returns -1 without changing any state when the instruction is one the Java core does not implement (it throws there);
 * the instruction word is in fault_op. */
int fr_step(FrCore *c);

/* Nonzero when the Java emulator would not look at interrupts after the step just made: the step was a delayed branch
 * whose slot comes next, or the slot itself (also the step that then moves to the branch target). The host must not take
 * an interrupt then. */
int fr_in_delay_slot(FrCore *c);

/* The Java core's acceptance test for a maskable request: the I flag is set and icr is below ILM. (The Java core also
 * accepts a non-maskable request whenever ILM is above 15; HudRun makes none, and this test does not cover them.) */
int fr_accepts(FrCore *c, int icr);

/* Takes interrupt `vector` with level `icr`: PS and then PC are pushed on the system stack, S is cleared, PC is loaded from
 * TBR + 0x3FC - 4 * vector, and ILM becomes icr. Costs no cycles (the Java core adds none). */
void fr_interrupt(FrCore *c, int vector, int icr);

/* Writes PS. With from_program nonzero it follows the rule of MOV Ri,PS and LD @R15+,PS: while ILM bit 4 is 1 it stays 1.
 * With from_program 0 (as RETI) all five ILM bits are written. Keeps r[15] on the stack pointer the new S selects.
 * The host must use this instead of writing c->ps when S may change. */
void fr_set_ps(FrCore *c, uint32_t ps, int from_program);

#endif
