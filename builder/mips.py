"""Minimal MIPS III instruction encoder for writing hooks.

Only what the builder needs: enough to overwrite a call site with a jump into
payload code and to emit small trampolines.  All values are 32-bit big-endian
instruction words.
"""

from __future__ import annotations

import struct

REG = {
    name: i
    for i, name in enumerate(
        [
            "zero",
            "at",
            "v0",
            "v1",
            "a0",
            "a1",
            "a2",
            "a3",
            "t0",
            "t1",
            "t2",
            "t3",
            "t4",
            "t5",
            "t6",
            "t7",
            "s0",
            "s1",
            "s2",
            "s3",
            "s4",
            "s5",
            "s6",
            "s7",
            "t8",
            "t9",
            "k0",
            "k1",
            "gp",
            "sp",
            "fp",
            "ra",
        ]
    )
}
REG["s8"] = 30


def _r(reg) -> int:
    if isinstance(reg, str):
        return REG[reg.lstrip("$")]
    if not 0 <= reg < 32:
        raise ValueError("bad register %r" % (reg,))
    return reg


def _imm16(value: int, signed: bool) -> int:
    if signed:
        if not -0x8000 <= value <= 0x7FFF:
            raise ValueError("immediate %d does not fit in signed 16 bits" % value)
    elif not 0 <= value <= 0xFFFF:
        raise ValueError("immediate %d does not fit in unsigned 16 bits" % value)
    return value & 0xFFFF


def _itype(op: int, rs, rt, imm: int) -> int:
    return (op << 26) | (_r(rs) << 21) | (_r(rt) << 16) | imm


def _rtype(rs, rt, rd, sa: int, funct: int) -> int:
    return (_r(rs) << 21) | (_r(rt) << 16) | (_r(rd) << 11) | (sa << 6) | funct


def nop() -> int:
    return 0


def _jtarget(target: int, pc: int | None) -> int:
    if target & 3:
        raise ValueError("jump target 0x%08X is not word aligned" % target)
    if pc is not None and ((pc + 4) & 0xF0000000) != (target & 0xF0000000):
        raise ValueError("jump from 0x%08X cannot reach 0x%08X" % (pc, target))
    return (target >> 2) & 0x03FFFFFF


def j(target: int, pc: int | None = None) -> int:
    return (2 << 26) | _jtarget(target, pc)


def jal(target: int, pc: int | None = None) -> int:
    return (3 << 26) | _jtarget(target, pc)


def jr(rs) -> int:
    return _rtype(rs, 0, 0, 0, 0x08)


def jalr(rs, rd="ra") -> int:
    return _rtype(rs, 0, rd, 0, 0x09)


def lui(rt, imm: int) -> int:
    return _itype(0x0F, 0, rt, _imm16(imm, False))


def ori(rt, rs, imm: int) -> int:
    return _itype(0x0D, rs, rt, _imm16(imm, False))


def addiu(rt, rs, imm: int) -> int:
    return _itype(0x09, rs, rt, _imm16(imm, True))


def lw(rt, offset: int, base) -> int:
    return _itype(0x23, base, rt, _imm16(offset, True))


def sw(rt, offset: int, base) -> int:
    return _itype(0x2B, base, rt, _imm16(offset, True))


def beq(rs, rt, offset_words: int) -> int:
    return _itype(0x04, rs, rt, _imm16(offset_words, True))


def bne(rs, rt, offset_words: int) -> int:
    return _itype(0x05, rs, rt, _imm16(offset_words, True))


def or_(rd, rs, rt) -> int:
    return _rtype(rs, rt, rd, 0, 0x25)


def move(rd, rs) -> int:
    return or_(rd, rs, "zero")


def li32(rt, value: int) -> list[int]:
    """Load any 32-bit constant in exactly two instructions (lui + ori)."""
    value &= 0xFFFFFFFF
    return [lui(rt, value >> 16), ori(rt, rt, value & 0xFFFF)]


def decode_jump_target(word: int, pc: int) -> int | None:
    """Target of a j/jal instruction located at `pc`, or None for other words."""
    if (word >> 26) not in (2, 3):
        return None
    return ((pc + 4) & 0xF0000000) | ((word & 0x03FFFFFF) << 2)


def is_jal(word: int) -> bool:
    return (word >> 26) == 3


def far_jump(target: int, scratch="t9") -> list[int]:
    """Position-independent jump to any address: lui/ori/jr/nop (4 words)."""
    return li32(scratch, target) + [jr(scratch), nop()]


def call_stub(target: int, return_to: int, pc: int) -> list[int]:
    """Stub placed at `pc`: call `target`, then continue at `return_to`.

    Used when a hook must run extra code and then resume the original flow.
    """
    return [jal(target, pc), nop(), j(return_to, pc + 8), nop()]


def words_to_bytes(words) -> bytes:
    words = list(words)
    return struct.pack(">%dI" % len(words), *[w & 0xFFFFFFFF for w in words])


def bytes_to_words(data: bytes) -> list[int]:
    if len(data) % 4:
        raise ValueError("length is not a multiple of 4")
    return list(struct.unpack(">%dI" % (len(data) // 4), data))
