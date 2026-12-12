"""Check the select screen's preview records against the user's Stadium 2 ROM.

The Stadium 2 mini-game select screen shows a 3D Pokemon above the icons.  It
reads 0x44-byte records (docs/findings/ui.md, "Preview records"): species,
five body animation indices, five face animation indices, scale, rotation and
position.  The select-page blob (payload/src/s2menu) carries one record per
Stadium 1 game, written by this project from plain numbers.  This module reads
those records back out of the compiled blob, exactly as the menu will see them
through the blob's pointer table, and checks every index against the species'
model in the user's ROM, so the menu never asks for an animation the model
does not have.

Model facts used (Stadium 2 USA; read from the ROM, run in the emulator):

- File-table archive 6 (ROM 0x27ED000) member n = species n's model: a
  PERS-SZP packed FRAGMENT module linked at 0x8FF00000.  Its entry jumps to
  +0x20, a function that returns its animation header (the engine calls it
  through the object's +44 pointer, 0x8003F2E8).  The function is
  `sw a1,4(sp); bnez a0,+3; move v1,zero; lui v1,hi; addiu v1,v1,lo; jr ra;
  move v0,v1` in all 251 species; the header address is hi:lo.
- Header: u16 species, u8 flags, u8 flags, u8 body count, u8 face count, u16 0,
  then pointers to the body table (u16 0, u16 archive 7 sub-entry per body
  animation) and the face table.
- 0x8003F2C4 starts body animation i only if i < body count; 0x8003F3BC starts
  face animation i only if i < face count; -1 means "none" for both.  Other
  negative values would pass the signed compare, so they are refused here.
- File-table archive 7 (ROM 0x2D7D000) member n holds species n's body
  animations, one sub-archive entry each.
- The menu's model handle (0x87E06B98 -> 0x80041C98 with flags 5) has a
  0x26000-byte buffer for the model; the animation being played is loaded
  right behind the model in the same buffer (0x800426B4..0x800426F8), and
  gets no room if the model fills it.
"""
from __future__ import annotations

import math
import struct
from dataclasses import dataclass

from . import fragment, persszp, sprites

MODEL_ARCHIVE = 0x27ED000          # file-table archive 6: per-species models
ANIM_ARCHIVE = 0x2D7D000           # file-table archive 7: per-species body animations
MODEL_BASE = 0x8FF00000            # link address of the model fragments
MODEL_BUFFER = 0x26000             # menu's model buffer (0x80041CC0)
SPECIES_MAX = 251

SEL_BASE = 0x807FF000              # payload/src/s2menu/selpage.h
OFF_PREVIEW = 0x098
S2_GAMES, GAMES = 12, 21
RECORD = 0x44

# The header accessor at +0x20 of every model fragment; None = any value in
# the low half (the header address).
ACCESSOR = ((0xAFA50004, None), (0x14800003, None), (0x00001825, None), (0x3C030000, 0xFFFF0000),
            (0x24630000, 0xFFFF0000), (0x03E00008, None), (0x00601025, None))


class PreviewError(ValueError):
    pass


@dataclass(frozen=True)
class Record:
    species: int
    body: tuple          # slots 0..4: idle 0..3, picked
    face: tuple          # slots 5..9: with idle 0..3, blink
    scale: float
    rot: tuple
    pos: tuple

    @classmethod
    def parse(cls, data: bytes) -> "Record":
        v = struct.unpack(">I5i5if3hh3f", data[:RECORD])
        return cls(v[0], v[1:6], v[6:11], v[11], v[12:15], v[16:19])


@dataclass(frozen=True)
class Model:
    species: int
    body_count: int
    face_count: int
    ram_size: int                  # the model fragment's size in RAM
    body_sizes: tuple              # bytes loaded for each body animation


def model(s2: bytes, species: int) -> Model:
    """The animation header of `species` from the user's Stadium 2 ROM."""
    if not 1 <= species <= SPECIES_MAX:
        raise PreviewError("species %d is not a Pokemon with a model" % species)
    off, _size = sprites.archive_entry(s2, MODEL_ARCHIVE, species)
    data = persszp.parse(s2, off).decode(s2)
    frag = fragment.parse(data)
    words = struct.unpack_from(">7I", data, 0x20)
    for got, (want, mask) in zip(words, ACCESSOR):
        if (got & mask if mask else got) != want:
            raise PreviewError("species %d: model header accessor not as expected" % species)
    hi, lo = words[3] & 0xFFFF, words[4] & 0xFFFF
    hdr = ((hi << 16) + (lo - 0x10000 if lo & 0x8000 else lo)) - MODEL_BASE
    if not 0 <= hdr <= len(data) - 0x14:
        raise PreviewError("species %d: animation header outside the model" % species)
    sp, _f0, _f1, n_body, n_face = struct.unpack_from(">HBBBB", data, hdr)
    if sp != species:
        raise PreviewError("species %d: model header names species %d" % (species, sp))
    body_tab = struct.unpack_from(">I", data, hdr + 12)[0] - MODEL_BASE
    anim_off, _ = sprites.archive_entry(s2, ANIM_ARCHIVE, species)
    members = sprites.archive_count(s2, anim_off)
    sizes = []
    for i in range(n_body):
        sub = struct.unpack_from(">H", data, body_tab + 4 * i + 2)[0]
        if sub >= members:
            raise PreviewError("species %d: body animation %d has no data" % (species, i))
        sizes.append(sprites.archive_entry(s2, anim_off, sub)[1])
    return Model(species, n_body, n_face, max(frag.ram_size, len(data)), tuple(sizes))


def check(s2: bytes, rec: Record, what: str = "") -> Model:
    """Raise PreviewError unless every index of `rec` is valid for its model
    and the model plus each animation it can play fit the menu's buffer."""
    m = model(s2, rec.species)
    name = what or "species %d" % rec.species
    for slot, i in enumerate(rec.body):
        if i != -1 and not 0 <= i < m.body_count:
            raise PreviewError("%s: body animation %d (slot %d) not in 0..%d"
                               % (name, i, slot, m.body_count - 1))
    for slot, i in enumerate(rec.face):
        if i != -1 and not 0 <= i < m.face_count:
            raise PreviewError("%s: face animation %d (slot %d) not in 0..%d"
                               % (name, i, slot + 5, m.face_count - 1))
    if rec.body[0] == -1:
        raise PreviewError("%s: slot 0 (first animation) must be an animation" % name)
    for i in set(rec.body) - {-1}:
        if m.ram_size + m.body_sizes[i] > MODEL_BUFFER:
            raise PreviewError("%s: model and body animation %d do not fit the menu's buffer"
                               % (name, i))
    if not (math.isfinite(rec.scale) and 0 < rec.scale < 10):
        raise PreviewError("%s: scale %r" % (name, rec.scale))
    if not all(math.isfinite(v) and abs(v) < 1000 for v in rec.pos):
        raise PreviewError("%s: position %r" % (name, rec.pos))
    return m


def blob_records(blob: bytes) -> dict:
    """{(game id, 0|1): Record} for the Stadium 1 games (ids 12..20), read
    through the blob's own pointer table (sel_preview)."""
    out = {}
    for game in range(S2_GAMES, GAMES):
        for alt in range(2):
            ptr = struct.unpack_from(">I", blob, OFF_PREVIEW + 8 * game + 4 * alt)[0]
            if ptr == 0:
                continue
            off = ptr - SEL_BASE
            if not OFF_PREVIEW + 8 * GAMES <= off <= len(blob) - RECORD:
                raise PreviewError("game %d: preview pointer 0x%08X outside the blob's data"
                                   % (game, ptr))
            out[(game, alt)] = Record.parse(blob[off:off + RECORD])
    return out


def check_blob(s2: bytes, blob: bytes) -> dict:
    """Check every Stadium 1 preview record of the select-page blob; every
    Stadium 1 game must have one.  Returns {(game, alt): Record}."""
    recs = blob_records(blob)
    missing = [g for g in range(S2_GAMES, GAMES) if (g, 0) not in recs]
    if missing:
        raise PreviewError("no preview record for game(s) %s" % missing)
    for (game, alt), rec in recs.items():
        check(s2, rec, "game %d preview %d (species %d)" % (game, alt, rec.species))
    return recs
