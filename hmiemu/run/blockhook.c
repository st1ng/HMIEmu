/* The block hook of mipsrun.py's fast mode: count the blocks, call back when a look is due; keep the last 1024 block addresses. */
#include <stdint.h>
uint64_t bh_n, bh_next, bh_k;
uint32_t bh_ring[1024];
void (*bh_due)(uint64_t address);
void bh_hook(void *uc, uint64_t address, uint32_t size, void *user) { bh_ring[bh_k++ & 1023] = (uint32_t)address; if (++bh_n >= bh_next) bh_due(address); }
void bh_set(void (*due)(uint64_t)) { bh_due = due; }
