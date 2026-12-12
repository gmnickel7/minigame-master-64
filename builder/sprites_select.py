"""Select-screen art for the second page: Stadium 1 icons in Stadium 2's icon bank.

Everything is composed at build time from the user's two ROMs; no pixel data
lives in this repository.  Facts used (docs/findings/ui.md, "Select screen,
second page"):

* Stadium 1 `kids_club_select_ui` is one PERS-SZP block at Stadium 1 ROM
  0x6230D0 that unpacks to 0xCD590 bytes and is loaded as segment 3.  The
  Kids Club selector (fragment 39) draws each game's icon as a textured quad
  from a 9 x 4 table of segment-3 addresses; the first frame of game n (in
  the selector's slot order, launcher cases 1, 2, 3, 5, 6, 9, 13, 15, 16) is
  a 64 x 64 RGBA16 image at offset 0x8B290 + 0x6000 * n, rows stored in plain
  order (the selector loads it with LoadBlock from linear data).
* Stadium 2 icon bank 370 holds twelve 64 x 64 RGBA16 sprites; the menu
  picks sprite slot_table[slot] for each select-screen slot.  All twelve share
  the same outer frame (transparent corners and a two-pixel white ring); the
  pixels where all twelve agree are that frame.

The new bank 370 keeps sprites 0..11 byte for byte and appends

    12..20  the nine Stadium 1 icons, launcher ids 12..20 in order, with
            Stadium 2's frame put over Stadium 1's (dark) one
    21      an empty slot: Stadium 2's frame with a transparent middle
"""
from __future__ import annotations

import struct
from dataclasses import dataclass

from . import persszp, sprites

S1_UI_ROM = 0x6230D0
S1_UI_SIZE = 0xCD590
S1_ICON_FIRST = 0x8B290
S1_ICON_STRIDE = 0x6000          # three animation frames of 0x2000 per game
S1_ICON_SIZE = 64
S1_GAMES = 9

ICON_BANK = 370
ICON_S1_FIRST = 12
ICON_EMPTY = 21


class SelectArtError(ValueError):
    pass


def s1_ui_segment(s1: bytes) -> bytes:
    """The unpacked kids_club_select_ui block of a Stadium 1 (US v1.0) ROM."""
    try:
        block = persszp.parse(s1, S1_UI_ROM)
    except Exception as exc:  # noqa: BLE001 - re-raised with context
        raise SelectArtError("no PERS-SZP block at Stadium 1 ROM 0x%X: %s" % (S1_UI_ROM, exc))
    if block.size != S1_UI_SIZE:
        raise SelectArtError("kids_club_select_ui has size 0x%X, expected 0x%X"
                             % (block.size, S1_UI_SIZE))
    return block.decode(s1)


def s1_icon_rows(ui: bytes, game: int) -> list[list[int]]:
    """First frame of Stadium 1 game `game` (0..8) as rows of 5551 words."""
    if not 0 <= game < S1_GAMES:
        raise SelectArtError("Stadium 1 game index out of range")
    off = S1_ICON_FIRST + S1_ICON_STRIDE * game
    n = S1_ICON_SIZE
    words = struct.unpack_from(">%dH" % (n * n), ui, off)
    return [list(words[y * n:(y + 1) * n]) for y in range(n)]


def s2_icons(s2: bytes) -> tuple[bytes, list[sprites.Sprite], list[list[list[int]]]]:
    bank = sprites.load_bank(s2, ICON_BANK)
    sps = sprites.parse_bank(bank)
    if len(sps) != 12 or any((s.width, s.height, s.fmt) != (64, 64, sprites.FMT_RGBA16)
                             for s in sps):
        raise SelectArtError("Stadium 2 bank 370 is not twelve 64x64 RGBA16 icons")
    return bank, sps, [sprites.decode_rgba16(bank, s) for s in sps]


def frame_mask(icons: list[list[list[int]]]) -> list[list[bool]]:
    """Pixels identical in every Stadium 2 icon (the shared frame)."""
    first = icons[0]
    return [[all(ic[y][x] == first[y][x] for ic in icons) for x in range(64)]
            for y in range(64)]


def restyle(s1_rows, frame_rows, mask) -> list[list[int]]:
    """Stadium 1 picture inside Stadium 2's frame."""
    return [[frame_rows[y][x] if mask[y][x] else s1_rows[y][x] for x in range(64)]
            for y in range(64)]


def empty_icon(frame_rows, mask) -> list[list[int]]:
    return [[frame_rows[y][x] if mask[y][x] else 0 for x in range(64)] for y in range(64)]


@dataclass(frozen=True)
class IconBank:
    raw: bytes          # decompressed bank (22 sprites)
    packed: bytes       # PERS-SZP, 16-byte padded, ready for the archive
    icons: list         # rows of the 10 new sprites (12..21), for previews/tests


def build_icon_bank(s1: bytes, s2: bytes) -> IconBank:
    bank, sps, icons = s2_icons(s2)
    mask = frame_mask(icons)
    # The frame must be a closed ring: the outermost row and column agree.
    if not (all(mask[0]) and all(mask[63]) and all(mask[y][0] for y in range(64))):
        raise SelectArtError("Stadium 2 icons do not share a frame; unexpected ROM")
    ui = s1_ui_segment(s1)
    new = [restyle(s1_icon_rows(ui, g), icons[0], mask) for g in range(S1_GAMES)]
    new.append(empty_icon(icons[0], mask))
    entries = [(s.width, s.height, s.fmt, bank[s.offset:s.offset + s.byte_size]) for s in sps]
    entries += [(64, 64, sprites.FMT_RGBA16, sprites.encode_rgba16(rows)) for rows in new]
    raw = sprites.build_bank(entries)
    return IconBank(raw, sprites.pack_persszp(raw), new)
