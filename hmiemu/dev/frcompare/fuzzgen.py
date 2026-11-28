"""Developer tool: writes a made-up FR test image of random instructions for compare.sh (no firmware involved).

usage: python3 fuzzgen.py <seed> <output file>

The image is loaded at 0x40000 and entered at 0x40010 (the arguments for compare.sh are "40000 40010"). It holds:
  0x40000  RETI, the handler of every vector;
  0x40010  starting values for the registers, then random code, then a block that puts the stack pointers and the base
           registers back and jumps to the random code again (so it runs over and over on the values it leaves behind);
  0xFFC00  the vector table (TBR keeps the reset value 0x000FFC00), every entry pointing at 0x40000.
The code is random but kept on known ground so that both cores stay in a small part of memory:
  - R13 and R14 are base registers (0x90000 and 0xA0000) and R15 is the stack; random results go to R0..R12 only;
  - a load or store through Ri or Rj gets its address from an LDI just before it (low I/O space, the image's data area at
    0x80000..0xBFFFF, or 0x500000..0x5FFFFF), at any alignment;
  - branches go forward to the start of a later unit; calls go to small subroutines that return; ENTER is paired with LEAVE;
  - SSP, USP and TBR are never written with random values (RP, MDH and MDL are).
Every FR instruction the Java core implements appears, the coprocessor ones and the undefined words excepted.
"""
import random
import struct
import sys

BASE = 0x40000
START = 0x40010
CODE_LIMIT = 0x60000
TBR = 0xFFC00
END = 0x100000
SSP0, USP0, R13B, R14B = 0x5F0000, 0x5E0000, 0x90000, 0xA0000

rnd = random.Random()


def w(*words):
    return list(words)


def ldi32(v, ri):
    return [0x9F80 | ri, (v >> 16) & 0xFFFF, v & 0xFFFF]


def ldi20(v, ri):
    return [0x9B00 | ((v >> 16) & 0xF) << 4 | ri, v & 0xFFFF]


def rv():
    return rnd.choice([0, 1, 0xFFFFFFFF, 0x80000000, 0x7FFFFFFF, 0xFFFF, 0x8000, 0xFF, 0x80, rnd.getrandbits(32),
                       rnd.getrandbits(32), rnd.getrandbits(16), rnd.getrandbits(5), rnd.getrandbits(32) | 0x80000000])


def dst():
    return rnd.randrange(13)


def src():
    return rnd.randrange(16)


A_OPS = [0x82, 0x8B, 0x92, 0x9A, 0xA2, 0xA6, 0xA7, 0xAA, 0xAB, 0xAC, 0xAD, 0xAE, 0xAF, 0xB2, 0xB6, 0xBA, 0xBB, 0xBF]
C_OPS = [0xA0, 0xA1, 0xA4, 0xA5, 0xA8, 0xA9, 0xB0, 0xB1, 0xB4, 0xB5, 0xB8, 0xB9]
E_OPS = [0x974, 0x975, 0x976, 0x977, 0x978, 0x979, 0x97A, 0x97B, 0x97C, 0x97D, 0x97E]


def alu():
    """One plain instruction word that changes only R0..R12, MDH/MDL and flags."""
    k = rnd.randrange(10)
    if k < 4:
        return w(rnd.choice(A_OPS) << 8 | src() << 4 | dst())
    if k < 7:
        return w(rnd.choice(C_OPS) << 8 | rnd.randrange(16) << 4 | dst())
    if k < 8:
        return w(rnd.choice(E_OPS) << 4 | dst())
    if k < 9:
        return w(0xC000 | rnd.randrange(256) << 4 | dst())
    return w(rnd.choice([0x9F60, 0x9F70, 0x9FA0]))


def slot():
    """An instruction for a delay slot."""
    k = rnd.randrange(6)
    if k == 0:
        return w(0x1700 | src())                    # ST Ri,@-R15
    if k == 1:
        return w(0x0700 | dst())                    # LD @R15+,Ri
    return alu()


def address():
    k = rnd.randrange(3)
    if k == 0:
        return rnd.randrange(0x8000)
    if k == 1:
        return 0x80000 + rnd.randrange(0x40000)
    return 0x500000 + rnd.randrange(0x100000)


def unit():
    """A list of items: ints are instruction words; ('br', op, k) a branch to the start of the k-th next unit."""
    k = rnd.randrange(100)
    if k < 30:
        return alu()
    if k < 34:
        return ldi32(rv(), dst())
    if k < 36:
        return ldi20(rnd.getrandbits(20), dst())
    if k < 45:                                      # load or store through a register that an LDI just set
        a = rnd.randrange(13)
        kind = rnd.randrange(8)
        if kind == 0:
            op = rnd.choice([0x04, 0x05, 0x06]) << 8 | a << 4 | dst()              # LD/LDUH/LDUB @Rj,Ri
        elif kind == 1:
            op = rnd.choice([0x14, 0x15, 0x16]) << 8 | a << 4 | src()              # ST/STH/STB Ri,@Rj
        elif kind == 2:
            op = rnd.choice([0x84, 0x85, 0x86, 0x94, 0x95, 0x96, 0x9C, 0x9D, 0x9E]) << 8 | src() << 4 | a
        elif kind == 3:
            op = rnd.choice([0x80, 0x81, 0x88, 0x89, 0x90, 0x91, 0x98, 0x99]) << 8 | rnd.randrange(16) << 4 | a
        elif kind == 4:
            op = 0x8A00 | a << 4 | rnd.choice([a, dst()])                          # XCHB @Rj,Ri (also with Ri = Rj)
        elif kind == 5:
            op = rnd.choice([0x00, 0x01, 0x02]) << 8 | a << 4 | dst()              # LD @(R13,Rj),Ri
            return w(0xC000 | rnd.randrange(256) << 4 | a, op)
        elif kind == 6:
            op = rnd.choice([0x10, 0x11, 0x12]) << 8 | a << 4 | src()
            return w(0xC000 | rnd.randrange(256) << 4 | a, op)
        else:
            op = rnd.choice([0x04, 0x14]) << 8 | a << 4 | dst()                    # LD @Rj,Ri / ST Ri,@Rj
        return ldi20(address(), a) + [op]
    if k < 50:                                      # frame pointer relative
        disp = rnd.randrange(256)
        op = rnd.choice([0x2, 0x3, 0x4, 0x5, 0x6, 0x7])
        r = dst() if op in (0x2, 0x4, 0x6) else src()
        return w(op << 12 | disp << 4 | r)
    if k < 58:                                      # stack
        c = rnd.randrange(16)
        if c == 0: return w(0x1700 | src())
        if c == 1: return w(0x0700 | dst())
        if c == 2: return w(0x1780 | rnd.randrange(6))
        if c == 3: return w(0x0780 | rnd.choice([1, 4, 5]))
        if c == 4: return w(0x1790)
        if c == 5: return w(0x0790)
        if c == 6: return w(0x8C00 | rnd.randrange(256))
        if c == 7: return w(0x8D00 | rnd.randrange(32))
        if c == 8: return w(0x8E00 | rnd.randrange(256))
        if c == 9: return w(0x8F00 | rnd.randrange(256))
        if c == 10: return w(0xA300 | rnd.randrange(256))
        if c == 11: return w(0x0300 | rnd.randrange(16) << 4 | dst())
        if c == 12: return w(0x1300 | rnd.randrange(16) << 4 | src())
        if c == 13: return w(0x0B00 | rnd.randrange(256))
        if c == 14: return w(0x1B00 | rnd.randrange(256))
        return w(0x1700 | 15)
    if k < 62:                                      # direct addressing (R13 is set back after it moves)
        op = rnd.choice([0x08, 0x09, 0x0A, 0x0C, 0x0D, 0x0E, 0x18, 0x19, 0x1A, 0x1C, 0x1D, 0x1E])
        return w(op << 8 | rnd.randrange(256)) + ldi20(R13B, 13)
    if k < 66:                                      # PS, CCR, ILM and dedicated registers
        c = rnd.randrange(7)
        if c == 0: return w(0x8300 | rnd.randrange(256))
        if c == 1: return w(0x9300 | rnd.randrange(256))
        if c == 2: return w(0x8700 | rnd.randrange(256))
        if c == 3: return w(0x1710 | dst())
        if c == 4: return w(0x0710 | src())
        if c == 5: return w(0xB300 | rnd.choice([1, 4, 5]) << 4 | src())
        return w(0xB700 | rnd.randrange(6) << 4 | dst())
    if k < 82:                                      # conditional and unconditional branches, also delayed
        op = rnd.randrange(16) | rnd.choice([0xE0, 0xF0])
        items = [('br', op, rnd.randrange(1, 6))]
        if op & 0x10:
            items += slot()
        return items
    if k < 86:                                      # a call to a small subroutine just after it
        body = sum((alu() for _ in range(rnd.randrange(4))), [])
        delayed_call, delayed_ret = rnd.random() < 0.5, rnd.random() < 0.5
        call_slot = slot() if delayed_call else []
        ret = [0x9F20] + slot() if delayed_ret else [0x9720]
        sub = body + ret
        mode = rnd.randrange(2)
        if mode == 0:                               # CALL label12 / CALL:D label12
            # layout: CALL sub, [slot], BRA over, sub...
            pre = [None] + call_slot + [None]
            off_sub = len(pre) * 2
            call = (0xD800 if delayed_call else 0xD000) | (((off_sub - 2) // 2) & 0x7FF)
            bra = 0xE000 | ((len(sub) * 2 // 2) & 0xFF)
            return [call] + call_slot + [bra] + sub
        reg = dst()                                 # CALL @Ri / CALL:D @Ri, target as an absolute address
        return [('abs_sub', reg, delayed_call, call_slot, sub)]
    if k < 89:                                      # JMP @Ri / JMP:D @Ri forward
        return [('jmp', dst(), rnd.random() < 0.5, rnd.randrange(1, 10))]
    if k < 91:                                      # software interrupts (the handler is RETI)
        return w(0x9F30) if rnd.random() < 0.2 else w(0x1F00 | rnd.randrange(256))
    if k < 93:                                      # ENTER ... LEAVE
        return w(0x0F00 | rnd.randrange(1, 64)) + sum((alu() for _ in range(rnd.randrange(4))), []) + w(0x9F90)
    if k < 95:                                      # a full division
        r = dst()
        seq = w(0xB350 | src()) + w(rnd.choice([0x9740, 0x9750]) | r) + [0x9760 | r] * 32
        return seq + w(0x9770 | r, 0x9F60, 0x9F70)
    return alu()


def layout(units):
    """Returns the code words with branches resolved (start address START)."""
    starts, addr = [], START
    sizes = []
    for u in units:
        starts.append(addr)
        n = 0
        for it in u:
            if isinstance(it, int):
                n += 1
            elif it[0] == 'br':
                n += 1
            elif it[0] == 'abs_sub':
                _, reg, delayed, cslot, sub = it
                n += 3 + 1 + len(cslot) + 1 + len(sub)
            elif it[0] == 'jmp':
                _, reg, delayed, k = it
                n += 3 + 1 + (1 if delayed else 0)
        sizes.append(n)
        addr += 2 * n
    starts.append(addr)
    out = []
    for i, u in enumerate(units):
        pc = starts[i]
        for it in u:
            if isinstance(it, int):
                out.append(it); pc += 2
            elif it[0] == 'br':
                _, op, k = it
                target = starts[min(i + k, len(units) - 1)]
                d = (target - (pc + 2)) // 2
                out.append(op << 8 | (d & 0xFF) if -128 <= d <= 127 else 0x9FA0); pc += 2
            elif it[0] == 'abs_sub':
                _, reg, delayed, cslot, sub = it
                sub_addr = pc + 2 * (3 + 1 + len(cslot) + 1)
                code = ldi32(sub_addr, reg) + [(0x9F10 if delayed else 0x9710) | reg] + cslot
                code += [0xE000 | (len(sub) & 0xFF)] + sub
                out += code; pc += 2 * len(code)
            elif it[0] == 'jmp':
                _, reg, delayed, k = it
                target = starts[min(i + k, len(units) - 1)]
                code = ldi32(target, reg) + [(0x9F00 if delayed else 0x9700) | reg] + (slot()[:1] if delayed else [])
                # a slot of exactly one word keeps the size computed above
                out += code; pc += 2 * len(code)
    return out


def main():
    seed, path = int(sys.argv[1]), sys.argv[2]
    rnd.seed(seed)
    units = [sum((ldi32(rv(), r) for r in range(13)), [])]
    units[0] += ldi32(SSP0, 15) + ldi20(R13B, 13) + ldi20(R14B, 14)
    size = 0
    while size < CODE_LIMIT - START - 0x100:
        u = unit()
        units.append(u)
        size += 2 * sum(1 if isinstance(x, int) or x[0] == 'br' else 8 for x in u) + 64
    # back to the start: S = 0, SSP, then S = 1, USP, then S = 0 again; base registers; jump
    tail = w(0x83DF) + ldi32(SSP0, 15) + w(0x9320) + ldi32(USP0, 15) + w(0x83DF)
    loop = START + 2 * len(units[0])                 # the first unit (the starting values) runs once
    tail += ldi20(R13B, 13) + ldi20(R14B, 14) + ldi32(loop, 0) + w(0x9700)
    units.append(tail)
    code = layout(units)
    img = bytearray(END - BASE)
    img[0:2] = struct.pack('>H', 0x9730)           # RETI
    img[2:4] = struct.pack('>H', 0x9FA0)
    blob = b''.join(struct.pack('>H', x & 0xFFFF) for x in code)
    if START - BASE + len(blob) > 0x80000 - BASE:
        sys.exit('code too long')
    img[START - BASE:START - BASE + len(blob)] = blob
    for v in range(256):
        struct.pack_into('>I', img, TBR - BASE + 4 * v, BASE)
    with open(path, 'wb') as f:
        f.write(img)
    print('%s: %d units, code %X..%X' % (path, len(units), START, START + len(blob)))


if __name__ == '__main__':
    main()
