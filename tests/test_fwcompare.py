"""hmiemu/dev/fwcompare.py: matching two versions of a unit (no firmware needed: synthetic functions and a tiny ARM image)."""
import os
import struct
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from hmiemu.dev import fwcompare as fw  # noqa: E402


def func(addr, *body):
    return dict(addr=addr, body=list(body))


BODY_A = ['mov ip, sp', 'push {fp}', 'ldr r0, [pc, #X]', 'bl #X', 'add r0, r0, #4', 'cmp r0, #1', 'bne #X', 'ldmdb fp, {fp, sp, pc}']
BODY_B = ['mov ip, sp', 'push {r4, fp}', 'ldrb r1, [r5, #9]', 'cmp r1, #0', 'beq #X', 'mov r0, #1', 'strb r0, [r5, #0xd]', 'ldr r2, [r5, #4]', 'add r2, r2, #1', 'str r2, [r5, #4]',
          'ldr r3, [r6]', 'orr r3, r3, #2', 'str r3, [r6]', 'bl #X', 'mov r0, #0', 'ldmdb fp, {r4, fp, sp, pc}']
BODY_C = ['mov ip, sp', 'push {fp}', 'bl #X', 'bl #X', 'mov r0, #0', 'ldmdb fp, {fp, sp, pc}']


def test_numbers_of_three_hex_digits_are_masked_but_small_offsets_are_not():
    assert fw.norm('ldr r0, [pc, #0x424] ; 0x4ae37c') == 'ldr r0, [pc, #X]'
    assert fw.norm('bl 0x4adf44') == 'bl X' and fw.norm('ldrb r0, [r5, #9]') == 'ldrb r0, [r5, #9]' and fw.norm('ldrb r0, [r5, #0xc]') == 'ldrb r0, [r5, #0xc]'
    assert fw.norm('ldi:32 #0x3232c,r0') == 'ldi:32 #X,r0'


def test_identical_shifted_changed_removed_added():
    old = [func(0x100, *BODY_A), func(0x200, *BODY_B), func(0x300, *BODY_C), func(0x400, 'x1', 'x2', 'x3', 'x4', 'x5')]
    changed_b = BODY_B[:2] + ['ldrb r1, [r5, #0xc]'] + BODY_B[3:6] + ['strb r0, [r5, #0xa]'] + BODY_B[7:]      # two structure offsets moved
    new = [func(0x180, *BODY_A), func(0x280, *changed_b), func(0x380, *BODY_C), func(0x500, 'y1', 'y2', 'y3', 'y4', 'y5')]
    m = fw.match(old, new)
    assert (0, 0) in m['chain'] and (2, 2) in m['chain']                                   # identical bodies at other addresses
    assert [(i, j) for i, j, _ in m['mod']] == [(1, 1)]                                    # the structure offsets changed: the same instruction sequence
    assert m['removed'] == [3] and m['added'] == [3]
    c, edits = fw.classify(old, new, m)
    assert list(c) == ['operands only (the same instructions: data addresses and structure offsets moved)']


def test_lookup_gives_the_address_in_the_new_image():
    old = [func(0x100, *BODY_A), func(0x200, *BODY_B), func(0x300, *BODY_C)]
    new = [func(0x180, *BODY_A), func(0x280, *BODY_B), func(0x380, *BODY_C)]
    m = fw.match(old, new)
    st, na, fo, fn = fw.lookup(old, new, m, 0x208)
    assert st == 'identical' and na == 0x288 and fo['addr'] == 0x200 and fn['addr'] == 0x280


def arm_image(path, bodies, base=0):
    """an ARM-mode image: each function = mov ip, sp; stmdb sp!, {fp, ip, lr, pc}; its instructions; ldmdb fp, {fp, sp, pc}"""
    words = []
    for k, body in enumerate(bodies):
        words += [0xE1A0C00D, 0xE92DD800] + body + [0xE91BA800]
    open(path, 'wb').write(b'\0' * base + struct.pack('<%dI' % len(words), *words))


def test_arm_functions_are_found_by_their_prologue(tmp_path):
    pytest.importorskip('capstone')
    nop = 0xE1A00000                                                                      # mov r0, r0
    arm_image(str(tmp_path / 'o.bin'), [[nop] * 6, [0xE3A00001] * 7], base=0x40)
    f = fw.arm_functions(str(tmp_path / 'o.bin'), base=0x40)
    assert [x['addr'] for x in f] == [0, 4 * 9] and f[0]['body'][0] == 'mov ip, sp' and f[0]['body'][-1].startswith('ldm')
    arm_image(str(tmp_path / 'n.bin'), [[0xE3A00002] * 3, [nop] * 6, [0xE3A00001] * 7], base=0x40)
    old, new = f, fw.arm_functions(str(tmp_path / 'n.bin'), base=0x40)
    m = fw.match(old, new)
    assert len(m['chain']) == 2 and len(m['added']) == 1                                  # both old functions found again, shifted, one function added in front
    assert fw.lookup(old, new, m, 4 * 9 + 8)[1] == new[2]['addr'] + 8
