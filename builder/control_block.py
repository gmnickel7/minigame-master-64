"""Python view of payload/include/control_block.h and switcher_state.h
(keep them in step)."""

from __future__ import annotations

import struct

# Resident region (Expansion Pak memory).
SWITCHER_BASE = 0x807F0000
RESIDENT_BASE = SWITCHER_BASE
RESIDENT_S1_BASE = 0x807F3000
RESIDENT_S2_BASE = 0x807F5000
RESIDENT_END = 0x807FC000
RESIDENT_SIZE = RESIDENT_END - RESIDENT_BASE
SWITCHER_INIT = SWITCHER_BASE + 0x18
SWITCHER_STACK_TOP = 0x807FDFF0
CONTROL_BLOCK_ADDR = 0x807FE000
SWITCHER_STATE_ADDR = 0x807FE100
PARK_BASE = 0x80400000
PARK_LIMIT = 0x807A0000
RARE_ARENA = 0x807C1000
RARE_ARENA_END = 0x807E0000
RESIDENT_S1_EXTENTS = 0x807E0000
RESIDENT_S1_EXTENTS_MAX = (RESIDENT_BASE - RESIDENT_S1_EXTENTS - 4) // 12

# Offsets inside switcher.bin.
TEMPLATE_OFFSET = 0x20  # control block template
CONFIG_OFFSET = 0xC0  # EngineConfig[ENGINE_COUNT]
CONFIG_ENGINE_SIZE = 0x20
SIZE = 0x80

MAGIC = 0x534D4631  # "SMF1"
VERSION = 2

ENGINE_S1 = 1
ENGINE_S2 = 2
ENGINE_COUNT = 3

BUILD_DEV_96MB = 0x00000001
BUILD_DEBUG = 0x00000002

# Control block field offsets (request and result).
CB_ROLE = 0x30
CB_HOST_ENGINE = 0x34
CB_TARGET_ENGINE = 0x35
CB_GAME = 0x36
CB_NATIVE_ID = 0x37
CB_PORT = 0x38
CB_DIFFICULTY = 0x3C
CB_STATUS = 0x4C
CB_PLACING = 0x50
CB_NATIVE_RESULT = 0x64
CB_SWITCH_COUNT = 0x68
CB_LAST_ERROR = 0x6C
CB_WINNER = 0x70
CB_RESERVED = 0x74  # switcher_panic: full argument
CB_RETURN_MENU = 0x78  # CB_RETURN_*, with role CB_ROLE_HOST_BOOT
CB_RETURN_REASON = 0x79  # CB_EXIT_*
CB_MODE = 0x3E

CB_ROLE_HOST_BOOT = 0
CB_ROLE_GUEST_CALL = 1
CB_ROLE_GUEST_RETURN = 2
CB_ROLE_MODE_ENTRY = 3
CB_RETURN_TITLE = 0
CB_RETURN_MINIGAME_MASTER = 1
CB_EXIT_BACK = 0
CB_EXIT_QUIT = 1
CB_EXIT_ERROR = 2
CB_S1_MODE_PICK_A_GAME = 0
CB_S1_MODE_WHOS_THE_BEST = 1

# Switcher state field offsets (switcher_state.h); used by the emulator tests.
ST_INSTALLED = 0x000
ST_DEBUG_CMD = 0x004
ST_DEBUG_PORTS = 0x008
ST_DEBUG_DIFF = 0x00C
ST_PARKED = 0x010
ST_PARK_BYTES = 0x014
ST_QUIET_FLAGS = 0x018
ST_QUIET_LOOPS = 0x01C
ST_DEBUG_RESULT = 0x020
ST_CALLS = 0x024
ST_COUNT_CALL = 0x028
ST_COUNT_BOOT = 0x02C
ST_COUNT_RETURN = 0x470
ST_COUNT_RESUME = 0x474
ST_HASH_PARK = 0x478
ST_HASH_RESUME = 0x47C
ST_INSTALLED_MAGIC = 0x53574B21

_FIXED = struct.Struct(">IHH3I3IIIII")  # 0x00..0x2F
assert _FIXED.size == 0x30
_ENGINE = struct.Struct(">8I")
assert _ENGINE.size == CONFIG_ENGINE_SIZE


def template(
    boot_rom_s1: int,
    boot_rom_s2: int,
    rom_base_s1: int = 0,
    rom_base_s2: int = 0,
    extent_table_rom: int = 0,
    extent_count: int = 0,
    build_flags: int = 0,
) -> bytes:
    """Control block image with the builder-owned fields set and the rest zero."""
    head = _FIXED.pack(
        MAGIC,
        VERSION,
        SIZE,
        0,
        boot_rom_s1,
        boot_rom_s2,
        0,
        rom_base_s1,
        rom_base_s2,
        extent_table_rom,
        extent_count,
        build_flags,
        0,
    )
    return head + bytes(SIZE - len(head))


def engine_config(
    boot_rom: int,
    entry: int,
    text_start: int,
    text_end: int,
    mem_top: int = 0x80400000,
    ai_dacrate: int = 0,
    ai_bitrate: int = 0,
    cont_lastcmd: int = 0,
) -> bytes:
    """One EngineConfig record (switcher_state.h)."""
    if not (0x80000000 <= text_start <= text_end <= mem_top <= 0x80400000):
        raise ValueError("engine text range is not inside the low 4 MB")
    if (text_start | text_end | mem_top) & 3:
        raise ValueError("engine ranges must be word aligned")
    parked = (text_start - 0x80000000) + (mem_top - text_end)
    if parked > PARK_LIMIT - PARK_BASE:
        raise ValueError("parked image (0x%X bytes) does not fit" % parked)
    return _ENGINE.pack(
        boot_rom, entry, text_start, text_end, mem_top, ai_dacrate, ai_bitrate, cont_lastcmd
    )


def config(engines: dict[int, bytes]) -> bytes:
    """The whole configuration block: one record per ENGINE_* value."""
    out = bytearray(CONFIG_ENGINE_SIZE * ENGINE_COUNT)
    for index, record in engines.items():
        if not 0 < index < ENGINE_COUNT or len(record) != CONFIG_ENGINE_SIZE:
            raise ValueError("bad engine record")
        out[index * CONFIG_ENGINE_SIZE : (index + 1) * CONFIG_ENGINE_SIZE] = record
    return bytes(out)


def checksum(block: bytes) -> int:
    """Same function as cb_checksum() in the header: words 0x30..0x7B."""
    total = 0x5AFEC0DE
    for (word,) in struct.iter_unpack(">I", block[0x30:0x7C]):
        total = (((total << 1) | (total >> 31)) & 0xFFFFFFFF) ^ word
    return total
