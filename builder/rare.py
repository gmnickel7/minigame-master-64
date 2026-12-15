"""Build-time checks for the rare Hypno in Snore War (payload/src/s1/s1_rare.c).

The Stadium 1 payload loads Hypno's own model with the game's loader and
rewrites its animation tables in RAM.  Everything it assumes about that model
is checked here against the user's ROM, so a ROM that does not match stops the
build instead of the game.  Offsets and counts only; no game data.
"""

from __future__ import annotations

import re
import struct
from dataclasses import dataclass
from pathlib import Path

from . import persszp

MODELS_ARCHIVE = 0x920000  # Stadium 1 "pokemon_models": HAL archive, file = id - 1
LINK_BASE = 0x8FF00000  # model files are FRAGMENT modules linked here
HEADER = Path(__file__).resolve().parent.parent / "payload" / "src" / "s1" / "s1.h"
SNORE_MODULE_ROM = 0x134680  # module 0x864, linked at 0x86400000
# Frame numbers the game jumps back to in Drowzee's "asleep" / "winner"
# animations; it shows the "Z" bubble from these frames on.
SNORE_SLEEP_FRAME = 0x18
SNORE_WIN_FRAME = 0x77


class RareError(ValueError):
    pass


@dataclass(frozen=True)
class Anim:
    kind: int  # bit 1: stops on its last frame (does not repeat)
    channels: int
    frames: int
    moves: tuple[int, ...]  # translation value count of each channel


@dataclass(frozen=True)
class Model:
    rom_start: int
    rom_end: int
    size: int  # unpacked
    trees: int
    body: tuple[Anim, ...]
    face_frames: tuple[int, ...]


def member_span(rom: bytes, index: int) -> tuple[int, int]:
    count = struct.unpack_from(">I", rom, MODELS_ARCHIVE + 0xC)[0]
    if not index < count:
        raise RareError("model archive has no file %d" % index)
    off, size = struct.unpack_from(">2I", rom, MODELS_ARCHIVE + 0x10 + 16 * index)
    return MODELS_ARCHIVE + off, MODELS_ARCHIVE + off + size


def model(rom: bytes, model_id: int) -> Model:
    start, end = member_span(rom, model_id - 1)
    data = persszp.parse(rom, start).decode(rom)
    if data[8:16] != b"FRAGMENT":
        raise RareError("model %d is not a FRAGMENT module" % model_id)
    # The entry function returns the header's address: lui v1 / addiu v1.
    hi, lo = struct.unpack_from(">2I", data, 0x2C)
    if hi >> 16 != 0x3C03 or lo >> 16 != 0x2463:
        raise RareError("model %d: unexpected entry function" % model_id)
    head = ((hi & 0xFFFF) << 16) + struct.unpack(">h", struct.pack(">H", lo & 0xFFFF))[0]
    head -= LINK_BASE
    _, _, trees, bodies, faces = struct.unpack_from(">HBBBB", data, head)
    _, body_at, face_at = struct.unpack_from(">3I", data, head + 8)
    body = []
    for k in range(bodies):
        a = struct.unpack_from(">I", data, body_at - LINK_BASE + 4 * k)[0] - LINK_BASE
        kind, _, _, _, channels, frames, chan_at = struct.unpack_from(">4hHHI", data, a)
        chan_at -= LINK_BASE
        moves = tuple(data[chan_at + 10 * c + 2] for c in range(channels))
        body.append(Anim(kind, channels, frames, moves))
    face = []
    for k in range(faces):
        a = struct.unpack_from(">I", data, face_at - LINK_BASE + 4 * k)[0] - LINK_BASE
        face.append(struct.unpack_from(">H", data, a + 0xA)[0])
    return Model(start, end, len(data), trees, tuple(body), tuple(face))


def header_constants(path: Path = HEADER) -> dict:
    """The numbers s1_rare.c is built with, read from the payload's header."""
    text = path.read_text()

    def one(name):
        m = re.search(r"^#define\s+%s\s+(.+?)\s*(?:/\*.*)?$" % name, text, re.M)
        if not m:
            raise RareError("s1.h does not define " + name)
        return m.group(1)

    ints = (
        "S1_SPECIES_HYPNO S1_RARE_ODDS SNORE_ANIMS S1_HYPNO_BODIES S1_HYPNO_FACES "
        "SNORE_ASLEEP SNORE_WINNER S1_HYPNO_ROOT_X S1_HYPNO_ROOT_Z S1_HYPNO_HEAD_MARK"
    )
    out = {name: int(one(name), 0) for name in ints.split()}
    out["S1_HYPNO_BODY"] = [int(x, 0) for x in one("S1_HYPNO_BODY").split(",")]
    out["S1_HYPNO_FACE"] = [int(x, 0) for x in one("S1_HYPNO_FACE").split(",")]
    return out


# The same numbers as payload/src/s1/s1.h (tests/test_rare.py compares them):
# the packaged patcher ships built payloads, not their sources.
CONSTANTS = {
    "S1_SPECIES_HYPNO": 97,
    "S1_RARE_ODDS": 20,
    "SNORE_ANIMS": 7,
    "S1_HYPNO_BODIES": 10,
    "S1_HYPNO_FACES": 11,
    "SNORE_ASLEEP": 5,
    "SNORE_WINNER": 6,
    "S1_HYPNO_ROOT_X": 3,
    "S1_HYPNO_ROOT_Z": 5,
    "S1_HYPNO_HEAD_MARK": 11,
    "S1_HYPNO_BODY": [0, 0, 0, 0, 2, 8, 8],
    "S1_HYPNO_FACE": [6, 6, 6, 7, 10, 8, 8],
}


def check(s1: bytes, extents: list[tuple[int, int]] | None = None) -> Model:
    """Raise RareError unless Hypno's model is what s1_rare.c expects (and,
    given the carried extents, unless the model file is carried whole)."""
    c = CONSTANTS
    m = model(s1, c["S1_SPECIES_HYPNO"])
    n = c["SNORE_ANIMS"]
    if (
        m.trees < 1
        or len(m.body) < c["S1_HYPNO_BODIES"]
        or len(m.face_frames) < c["S1_HYPNO_FACES"]
    ):
        raise RareError("Hypno's model has fewer animations than the payload expects")
    if len(c["S1_HYPNO_BODY"]) != n or len(c["S1_HYPNO_FACE"]) != n:
        raise RareError("the animation tables in s1.h need %d entries each" % n)
    if max(c["S1_HYPNO_BODY"]) >= c["S1_HYPNO_BODIES"]:
        raise RareError("S1_HYPNO_BODY names an animation beyond S1_HYPNO_BODIES")
    if max(c["S1_HYPNO_FACE"]) >= c["S1_HYPNO_FACES"]:
        raise RareError("S1_HYPNO_FACE names an animation beyond S1_HYPNO_FACES")
    for state, frame in (
        (c["SNORE_ASLEEP"], SNORE_SLEEP_FRAME),
        (c["SNORE_WINNER"], SNORE_WIN_FRAME),
    ):
        a = m.body[c["S1_HYPNO_BODY"][state]]
        # The payload leaves out the game's "jump back" for these two, so the
        # animation must stop on its last frame by itself, and must reach
        # the frame from which the game shows the "Z" bubble.
        if not a.kind & 2:
            raise RareError("Hypno's animation for state %d repeats" % state)
        if a.frames <= frame:
            raise RareError("Hypno's animation for state %d is too short" % state)
        if max(c["S1_HYPNO_ROOT_X"], c["S1_HYPNO_ROOT_Z"]) >= a.channels:
            raise RareError("Hypno's animation for state %d has no hip channels" % state)
    if extents is not None and not any(lo <= m.rom_start and m.rom_end <= hi for lo, hi in extents):
        raise RareError("Hypno's model file is not in tables/s1_extents.json")
    return m
