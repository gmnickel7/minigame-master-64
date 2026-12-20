"""Stadium 2's games on Stadium 1's "Who's the best?" select screen.

Everything here is composed at build time from the user's two ROMs; no pixel
or text data lives in this repository.  docs/findings/whos_the_best.md has the
design; the facts used:

* Stadium 1's game-select module (fragment 39) draws each of its nine 3x3
  grid panels from a 9 x 4 table of picture addresses (four animation frames
  per game, a 64 x 64 RGBA16 image each, rows in plain order).  The nine
  Stadium 1 pictures are in `kids_club_select_ui` (Stadium 1 ROM 0x6230D0,
  builder.sprites_select.s1_ui_segment); game n's first frame is at
  +0x8B290 + 0x6000 * n.  They share a frame: the pixels equal in all nine
  (1071 of 4096: a dark outer border, a white ring, the corner marks).
* Stadium 2's select-screen icons (sprite bank 370, twelve 64 x 64 RGBA16
  stills, slot order of builder.sprites_select) share their own frame.
* Stadium 2's game names are message file 57 strings 617..628, game-id order
  (builder.art_names.s2_names, upper case like Stadium 1's own names).

The blob the Stadium 1 payload loads (to S1_ART_RAM) is

    0x00000 + 0x2000 * id   Stadium 2 game id (0..11) in Stadium 1's frame
    0x18000                 "MMWT", u32 count (12)
    0x18008 + 32 * id       game name, NUL-padded, Stadium 1 font characters
    0x181F0                 "MMFO", u32 offset of the FACE OFF pictures
    0x18200                 the overlay's code (payload/src/s1/*_ovl.c: the
                            select screen and the quiz face-off banner),
                            linked to run at S1_OVL_RAM, first word "MMWG"
    FACE OFF pictures       after the code, 16-aligned: Stadium 2's red end cap
                            (sprite bank 444 #0, 20 x 38 RGBA32), then its
                            "FACE OFF" on blue (bank 445 #0, 180 x 24 RGBA16),
                            rows in plain order (Stadium 1 loads them with
                            LoadBlock); s1_faceoff_ovl.c draws the band
                            cap + stretched inner column + mirrored cap with
                            the words over it, as Stadium 2's banner looks

The code rides with the art because the Stadium 1 payload's resident span
(8 KiB) is too small for it and it only runs while the select screen runs,
right after the payload has read this blob.

Stadium 2's icons are stills; Stadium 1 animates its own pictures (three
frames).  All four frame entries of a Stadium 2 game use the one picture.
"""

from __future__ import annotations

import struct

from . import art_names, sprites, sprites_select

S2_GAMES = 12
TILE = 64
TILE_BYTES = TILE * TILE * 2
NAMES_OFFSET = S2_GAMES * TILE_BYTES  # 0x18000
NAME_SIZE = 32
MAGIC = b"MMWT"
OVL_OFFSET = 0x18200
OVL_MAGIC = b"MMWG"
ART_SIZE = NAMES_OFFSET + 8 + S2_GAMES * NAME_SIZE

# Where the payload puts the blob (Expansion Pak RAM above the largest parked
# Stadium 1 image, 0x80400000 + 0x39A440, and below the extent table).  The
# grid's objects follow it (S1_GRID_RAM in payload/src/s1/s1.h).
S1_ART_RAM = 0x807A0000
S1_OVL_RAM = S1_ART_RAM + OVL_OFFSET
S1_ART_RAM_LIMIT = 0x807BE000  # S1_GRID_RAM

# Stadium 2's FACE OFF banner (the shared mini-game library's result banner
# after a tied Champion round, seen in the emulator): sprite bank, index,
# size, format.
FACEOFF_CAP = (444, 0, 20, 38, sprites.FMT_RGBA32)
FACEOFF_TEXT = (445, 0, 180, 24, sprites.FMT_RGBA16)
FACEOFF_MAGIC = b"MMFO"
FACEOFF_PTR = 0x181F0

# Characters Stadium 1's font prints in its own game names.
NAME_CHARS = set("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 '-!,.")

# Stadium 2 game id -> Stadium 2 select-screen slot (bank 370 sprite index is
# picked per slot through sprites_select / the menu's slot table).  The slot
# table 0x87E19B4C maps slot -> sprite; the select screen's slot is the game
# id (docs/findings/ui.md), so game id g shows sprite SLOT_SPRITE[g].
SLOT_SPRITE = (4, 6, 5, 8, 0, 9, 2, 10, 11, 1, 7, 3)


class S1ArtError(ValueError):
    pass


def s1_frame(ui: bytes) -> tuple[list[list[int]], list[list[bool]]]:
    """Stadium 1's panel frame: first-frame pixels equal in all nine games."""
    pics = [sprites_select.s1_icon_rows(ui, g) for g in range(sprites_select.S1_GAMES)]
    first = pics[0]
    mask = [[all(p[y][x] == first[y][x] for p in pics) for x in range(TILE)] for y in range(TILE)]
    if not (
        all(mask[0])
        and all(mask[TILE - 1])
        and all(mask[y][0] for y in range(TILE))
        and all(mask[y][TILE - 1] for y in range(TILE))
    ):
        raise S1ArtError("Stadium 1 panels do not share a closed frame; unexpected ROM")
    if mask[TILE // 2][TILE // 2]:
        raise S1ArtError("Stadium 1 panel frame covers the middle; unexpected ROM")
    return first, mask


def _nearest_inside(rows, outside, y, x):
    """Value of the nearest pixel (Chebyshev rings) that is not in `outside`."""
    for r in range(1, TILE):
        best = None
        for yy in range(max(0, y - r), min(TILE, y + r + 1)):
            for xx in range(max(0, x - r), min(TILE, x + r + 1)):
                if max(abs(yy - y), abs(xx - x)) == r and not outside[yy][xx]:
                    best = rows[yy][xx]
                    break
            if best is not None:
                return best
    raise S1ArtError("no inner pixel")


def restyle(s2_rows, s2_mask, frame_rows, frame_mask) -> list[list[int]]:
    """Stadium 2 picture inside Stadium 1's frame.  Pixels of Stadium 2's own
    frame that Stadium 1's frame does not cover take the nearest picture pixel."""
    out = []
    for y in range(TILE):
        row = []
        for x in range(TILE):
            if frame_mask[y][x]:
                row.append(frame_rows[y][x])
            elif s2_mask[y][x]:
                row.append(_nearest_inside(s2_rows, s2_mask, y, x))
            else:
                row.append(s2_rows[y][x])
        out.append(row)
    return out


def v_alpha(v: int) -> int:
    return v & 1


def encode_linear(rows) -> bytes:
    """64 x 64 RGBA16 rows in plain order (Stadium 1 loads them with LoadBlock)."""
    return b"".join(struct.pack(">%dH" % TILE, *row) for row in rows)


def s1_names_for_s2(s2: bytes) -> list[bytes]:
    names = art_names.s2_names(s2, art_names.load_recipe())
    out = []
    for n in names:
        if any(c not in NAME_CHARS for c in n) or len(n) >= NAME_SIZE:
            raise S1ArtError("Stadium 2 name %r cannot be printed with Stadium 1's font" % n)
        out.append(n.encode("ascii"))
    return out


def _sprite_plain(s2: bytes, spec) -> bytes:
    """A sprite's pixels with Stadium 2's odd-row word swap undone."""
    bank_index, index, w, h, fmt = spec
    bank = sprites.load_bank(s2, bank_index)
    sps = sprites.parse_bank(bank)
    if index >= len(sps) or (sps[index].width, sps[index].height, sps[index].fmt) != (w, h, fmt):
        raise S1ArtError("Stadium 2 sprite %d/%d is not the FACE OFF picture" % (bank_index, index))
    sp = sps[index]
    px = 4 if fmt == sprites.FMT_RGBA32 else 2
    # odd rows are stored with pairs of pixels swapped (checked against the
    # pictures for both sizes: 2 for the RGBA32 cap and the RGBA16 words)
    out = bytearray()
    for y in range(h):
        row = [
            bank[sp.offset + (y * w + x) * px : sp.offset + (y * w + x + 1) * px] for x in range(w)
        ]
        if y & 1:
            sprites._unswap(row, 2)
        out += b"".join(row)
    return bytes(out)


def faceoff_art(s2: bytes) -> bytes:
    """Stadium 2's FACE OFF pictures for Stadium 1's result banner."""
    return _sprite_plain(s2, FACEOFF_CAP) + _sprite_plain(s2, FACEOFF_TEXT)


def build_select_art(s1: bytes, s2: bytes, code: bytes = b"") -> bytes:
    """The blob described in the module docstring; `code` is the select
    screen's code (payload.load_overlay("s1")), empty for the art alone."""
    ui = sprites_select.s1_ui_segment(s1)
    frame_rows, frame_mask = s1_frame(ui)
    _bank, _sps, icons = sprites_select.s2_icons(s2)
    s2_mask = sprites_select.frame_mask(icons)
    out = bytearray()
    for game in range(S2_GAMES):
        out += encode_linear(restyle(icons[SLOT_SPRITE[game]], s2_mask, frame_rows, frame_mask))
    out += MAGIC + struct.pack(">I", S2_GAMES)
    for n in s1_names_for_s2(s2):
        out += n.ljust(NAME_SIZE, b"\0")
    assert len(out) == ART_SIZE <= OVL_OFFSET
    if code:
        if code[:4] != OVL_MAGIC:
            raise S1ArtError("select screen code does not start with its magic")
        out += bytes(FACEOFF_PTR - len(out))
        out += FACEOFF_MAGIC + bytes(4)  # offset filled in below
        out += bytes(OVL_OFFSET - len(out)) + code
        out += bytes(-len(out) % 16)
        struct.pack_into(">I", out, FACEOFF_PTR + 4, len(out))
        out += faceoff_art(s2)
    if S1_ART_RAM + len(out) > S1_ART_RAM_LIMIT:
        raise S1ArtError("select art does not fit its RAM region")
    return bytes(out + bytes(-len(out) % 16))


# -- the Stadium 1 payload's side ------------------------------------------------

ASSET_NAME = "s1 select art (Stadium 2 games for Who's the best?)"
PAYLOAD_BASE = 0x807F3000  # control_block.RESIDENT_S1_BASE


def configure(blob, art_rom: int, art_size: int):
    """The Stadium 1 payload with the art's output-ROM offset and size filled
    in (symbols s1_cfg_art_rom / s1_cfg_art_size).  art_size 0 leaves the grid
    as Stadium 1's own nine games."""
    from . import payload

    if art_rom % 2 or art_size % 16 or not 0 <= art_rom < 0x4000000:
        raise S1ArtError("select art offset/size not usable for a cartridge DMA")
    data = bytearray(blob.data)
    for sym, value in (("s1_cfg_art_rom", art_rom), ("s1_cfg_art_size", art_size)):
        at = blob.symbols[sym] - PAYLOAD_BASE
        if not 0 <= at <= len(data) - 4:
            raise S1ArtError("payload symbol %s is outside the blob" % sym)
        struct.pack_into(">I", data, at, value)
    return payload.Payload(blob.name, bytes(data), dict(blob.symbols))
