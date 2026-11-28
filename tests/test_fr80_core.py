"""The FR80 / FR81 class extensions of the C FR core (hmiemu/run/fr/frcore.c): CALL and CALL:D with a 20-bit offset, push and pop of the extension
registers, and the extra dedicated registers 6 and 7. The program bytes are made up here; the test builds a small host program with the system C
compiler and is skipped without one."""
import os, shutil, subprocess, sys, tempfile
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FR = os.path.join(ROOT, 'hmiemu', 'run', 'fr')

HOST = r'''
#include "frcore.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
static int no_io(void *o, uint32_t a) { (void)o; (void)a; return 0; }
static uint32_t rd(void *o, uint32_t a, int s) { (void)o; (void)a; (void)s; return 0; }
static void wr(void *o, uint32_t a, uint32_t v, int s) { (void)o; (void)a; (void)v; (void)s; }
/* argv: hex program bytes at 0x1000, number of steps; prints pc, rp, r0, r1, r15 */
int main(int argc, char **argv)
{
    static uint8_t mem[0x10000]; FrCore c; int n = atoi(argv[2]);
    for (size_t i = 0; argv[1][i] && argv[1][i + 1]; i += 2) { unsigned b; sscanf(argv[1] + i, "%2x", &b); mem[0x1000 + i / 2] = b; }
    memset(&c, 0, sizeof c); c.flat = mem; c.flat_size = sizeof mem; c.is_io = no_io; c.read = rd; c.write = wr;
    fr_reset(&c, 0x1000, 0xFFC00); c.r[15] = 0x8000; c.ps &= ~0x10u;
    for (int i = 0; i < n; i++) { if (fr_step(&c) < 0) { printf("fault %04X\n", c.fault_op); return 1; } }
    printf("%X %X %X %X %X\n", c.pc, c.rp, c.r[0], c.r[1], c.r[15]);
    return 0;
}
'''

@pytest.fixture(scope='module')
def host():
    cc = shutil.which('cc') or shutil.which('gcc') or shutil.which('clang')
    if not cc: pytest.skip('no C compiler')
    d = tempfile.mkdtemp()
    src = os.path.join(d, 'host.c'); open(src, 'w').write(HOST)
    exe = os.path.join(d, 'host')
    subprocess.run([cc, '-O1', '-I', FR, '-o', exe, src, os.path.join(FR, 'frcore.c'), '-lm'], check=True)
    yield exe
    shutil.rmtree(d)

def run(exe, prog, steps):
    out = subprocess.run([exe, prog, str(steps)], capture_output=True, text=True).stdout.split()
    return [int(x, 16) for x in out]

def test_call_label20_forward(host):
    # at 0x1000: CALL +0x10 words (target = 0x1004 + 0x20 = 0x1024); the callee at 0x1024: LDI:8 5,R0
    prog = '0720' + '0010' + '00' * 0x20 + 'c050'
    pc, rp, r0, r1, sp = run(host, prog, 2)
    assert rp == 0x1004 and pc == 0x1026 and r0 == 5

def test_call_label20_backward(host):
    # LDI:8 5,R0 at 0x1000, then CALL at 0x1002 with offset -3 words: target 0x1006 - 6 = 0x1000, return address 0x1006
    pc, rp, r0, r1, sp = run(host, 'c050' + '072f' + 'fffd', 3)
    assert rp == 0x1006 and pc == 0x1002 and r0 == 5

def test_call_delayed_runs_its_slot(host):
    # CALL:D +2 words (target 0x1008) with LDI:8 3,R1 in the slot at 0x1004, return address = 0x1006; the third step runs the first callee instruction
    prog = '172000' + '02' + 'c031' + '0000' + 'c050'
    pc, rp, r0, r1, sp = run(host, prog, 3)
    assert r1 == 3 and rp == 0x1006 and pc == 0x100A

def test_push_pop_extension_registers(host):
    # push the eight extension registers selected by 0xFF00, pop them with 0x00FF: the stack pointer returns
    prog = '17dcff00' + '07dc00ff'
    pc, rp, r0, r1, sp = run(host, prog, 2)
    assert sp == 0x8000 and pc == 0x1008

def test_push_extension_registers_moves_the_stack(host):
    pc, rp, r0, r1, sp = run(host, '17dcff00', 1)
    assert sp == 0x8000 - 8 * 4

def test_dedicated_registers_6_and_7(host):
    # MOV R0,Rs7 (B3 07 would be MOV Ri,Rs with Rs = 7); R15 push/pop of Rs7: 1787 / 0787 leave the stack pointer alone
    pc, rp, r0, r1, sp = run(host, '17870787', 2)
    assert sp == 0x8000

def test_fpu_integer_add_through_float_registers(host):
    # R0 = 3, R1 = 4; MOV R0,FR1; MOV R1,FR2; FiTOs FR1,FR3; FiTOs FR2,FR4; FADDs FR3,FR4,FR5; FsTOi FR5,FR6; MOV FR6,R0: R0 = 7
    prog = 'c030c041' + '07300001' + '07310002' + '07a80013' + '07a80024' + '07a00345' + '07a90056' + '17300006'
    pc, rp, r0, r1, sp = run(host, prog, 9)
    assert r0 == 7 and pc == 0x1020

def test_fpu_compare_and_branch(host):
    # FCMPs FR1,FR2 with 3.0 < 4.0 sets the L flag; FBL +1 skips the LDI:8 0xF,R0; the next LDI:8 9,R1 runs
    prog = 'c030c041' + '07300001' + '07310002' + '07a80011' + '07a80022' + '07a40120' + '07f40001' + 'c0f0' + 'c091'
    pc, rp, r0, r1, sp = run(host, prog, 9)
    assert r0 == 3 and r1 == 9 and pc == 0x1020

def test_fpu_store_and_load_through_the_stack(host):
    # FST FR1,@-R15 then FLD @R15+,FR2: R15 returns; FsTOi / MOV bring FR2 (= 3.0) back to R0
    prog = 'c030' + '07300001' + '07a80011' + '17d80001' + '07d80002' + '07a90022' + '17300002'
    pc, rp, r0, r1, sp = run(host, prog, 7)
    assert r0 == 3 and sp == 0x8000
