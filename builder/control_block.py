"""Python view of payload/include/control_block.h (keep the two in step)."""
from __future__ import annotations

import struct

SWITCHER_BASE = 0x807F0000
SWITCHER_STACK_TOP = 0x807FDFF0
CONTROL_BLOCK_ADDR = 0x807FE000
TEMPLATE_OFFSET = 0x20          # offset of the template inside switcher.bin
SIZE = 0x80

MAGIC = 0x534D4631              # "SMF1"
VERSION = 1

ENGINE_S1 = 1
ENGINE_S2 = 2

BUILD_DEV_96MB = 0x00000001

_FIXED = struct.Struct(">IHH3I3IIIII")   # 0x00..0x2F
assert _FIXED.size == 0x30


def template(boot_rom_s1: int, boot_rom_s2: int, rom_base_s1: int = 0,
             rom_base_s2: int = 0, extent_table_rom: int = 0, extent_count: int = 0,
             build_flags: int = 0) -> bytes:
    """Control block image with the builder-owned fields set and the rest zero."""
    head = _FIXED.pack(MAGIC, VERSION, SIZE,
                       0, boot_rom_s1, boot_rom_s2,
                       0, rom_base_s1, rom_base_s2,
                       extent_table_rom, extent_count, build_flags, 0)
    return head + bytes(SIZE - len(head))


def checksum(block: bytes) -> int:
    """Same function as cb_checksum() in the header: words 0x30..0x7B."""
    total = 0x5AFEC0DE
    for (word,) in struct.iter_unpack(">I", block[0x30:0x7C]):
        total = (((total << 1) | (total >> 31)) & 0xFFFFFFFF) ^ word
    return total
