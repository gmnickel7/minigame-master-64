"""Name plates of the Stadium 1 games for Stadium 2's select screen.

A Stadium 2 name plate is a 240 x 17 IA8 sprite (one per game, banks listed
in builder.art_assets.NAME_BANKS): grey-gradient capitals with a dark outline
and a drop shadow, centred on x = 120.  The menu tints it and draws it on the
orange banner.  Every plate puts its letters on the same rows, so a letter
cut out of one plate can be pasted into another unchanged.

What this module does, all at build time and from the user's ROMs only:

1. Reads the twelve Stadium 2 game names from Stadium 2's message file 57
   (strings 617..628, the names in game-id order) and the nine Stadium 1
   names from Stadium 1's own string table (ROM 0x791B90, checked by CRC).
2. Cuts each Stadium 2 plate into letters: a column belongs to a letter when
   it has a fill pixel (alpha >= 8, intensity >= 7); runs of such columns are
   matched in order to the name's non-space characters.  Touching letters
   (two plates) are split at their thinnest column.  For each character the
   copy with the widest free space around it is kept, with up to three
   columns of outline and shadow on each side.
3. Builds the three characters no Stadium 2 plate contains from pieces of
   real letters, keeping every piece on the rows it came from (so the
   gradient and the outline stay right):
       K  stem of I, upper arm = right arm of Y, leg = leg of R
       !  I cut short (rows 0..9), the gap rows take I's shadow rows and the
          top edge of the dot, the dot is I's own bottom (rows 12..16)
       ,  the apostrophe moved down 9 rows; bright pixels are scaled by
          the ratio of the per-row fill intensity (measured over all
          plates) between the new row and the old one
4. Sets each Stadium 1 name with the gap seen between the same two letters
   in a Stadium 2 plate where there is one (otherwise the most common gap)
   and the measured word space, centred like the originals.

The recipe numbers (row cuts, offsets) are in tables/art/name_plates.json.
"""

from __future__ import annotations

import json
import zlib
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from . import art_text, sprites

RECIPE = Path(__file__).resolve().parent.parent / "tables" / "art" / "name_plates.json"
W, H = 240, 17

IA = list  # rows of (intensity, alpha) pairs, 4 bits each


class NameArtError(ValueError):
    pass


def load_recipe(path: Path = RECIPE) -> dict:
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _int(v) -> int:
    return v if isinstance(v, int) else int(str(v), 0)


# -- names ----------------------------------------------------------------------


def s1_names(s1: bytes, recipe: dict) -> list[str]:
    src = recipe["s1_names"]
    off, count = _int(src["rom"]), src["count"]
    parts, pos = [], off
    for _ in range(count):
        end = s1.index(b"\0", pos)
        parts.append(s1[pos:end])
        pos = end + 1
    if pos - off != _int(src["size"]) or zlib.crc32(s1[off:pos]) != _int(src["crc32"]):
        raise NameArtError("Stadium 1 name table not found where expected (US v1.0 only)")
    return [p.decode("latin-1") for p in parts]


def s2_names(s2: bytes, recipe: dict) -> list[str]:
    src = recipe["s2_names"]
    strings = art_text.load(s2, src["message_file"])
    first = src["first"]
    names = [s.decode("latin-1").upper() for s in strings[first : first + 12]]
    if any(not n or any(not (c.isalpha() or c in " '-") for c in n) for n in names):
        raise NameArtError(
            "Stadium 2 message file %d does not hold the game names at %d"
            % (src["message_file"], first)
        )
    return names


# -- plates and letters ------------------------------------------------------------


def plate_rows(s2: bytes, bank_index: int) -> IA:
    bank = sprites.load_bank(s2, bank_index)
    sps = sprites.parse_bank(bank)
    if len(sps) < 1 or (sps[0].width, sps[0].height, sps[0].fmt) != (W, H, sprites.FMT_IA8):
        raise NameArtError("bank %d is not a 240x17 IA8 name plate" % bank_index)
    return sprites.decode_ia8(bank, sps[0])


def _is_fill(px) -> bool:
    return px[1] >= 8 and px[0] >= 7


def fill_runs(rows: IA) -> list[tuple[int, int]]:
    col = [sum(1 for y in range(H) if _is_fill(rows[y][x])) for x in range(W)]
    runs, x = [], 0
    while x < W:
        if col[x]:
            s = x
            while x < W and col[x]:
                x += 1
            runs.append((s, x))
        else:
            x += 1
    return runs


def _split_touching(rows: IA, runs, want: int):
    runs = list(runs)
    col = [sum(1 for y in range(H) if _is_fill(rows[y][x])) for x in range(W)]
    while len(runs) < want:
        i = max(range(len(runs)), key=lambda k: runs[k][1] - runs[k][0])
        s, e = runs[i]
        if e - s < 8:
            return None
        cut = min(range(s + 3, e - 3), key=lambda x: (col[x], abs(x - (s + e) // 2)))
        runs[i : i + 1] = [(s, cut), (cut + 1, e)]
    return runs


@dataclass
class Glyph:
    char: str
    pixels: IA  # H rows of (i, a), columns of the cut
    fill_x0: int  # first fill column inside `pixels`
    fill_x1: int  # one past the last fill column
    source: str


def _cut(rows: IA, x0: int, x1: int, left: int, right: int, char: str, source: str) -> Glyph:
    a, b = x0 - left, x1 + right
    pix = [[rows[y][x] if 0 <= x < W else (0, 0) for x in range(a, b)] for y in range(H)]
    return Glyph(char, pix, left, left + (x1 - x0), source)


def harvest(s2: bytes, recipe: dict):
    """Letters of the Stadium 2 plates, the gaps seen between letter pairs and
    the word spaces, and the per-row fill intensity."""
    names = s2_names(s2, recipe)
    banks = recipe["s2_name_banks"]
    best: dict[str, tuple[int, Glyph]] = {}
    pair_gaps: dict[str, Counter] = {}
    gaps, spaces = Counter(), Counter()
    profile = [Counter() for _ in range(H)]
    margin = recipe["margin"]
    for _game, (bank, name) in enumerate(zip(banks, names, strict=False)):
        rows = plate_rows(s2, bank)
        chars = name.replace(" ", "")
        runs = fill_runs(rows)
        if len(runs) != len(chars):
            runs = _split_touching(rows, runs, len(chars))
            if runs is None or len(runs) != len(chars):
                continue
        for y in range(H):
            for x in range(W):
                if _is_fill(rows[y][x]) and rows[y][x][1] == 15:
                    profile[y][rows[y][x][0]] += 1
        # word boundaries: positions in `chars` after which a space follows
        space_after, k = set(), -1
        for c in name:
            if c == " ":
                space_after.add(k)
            else:
                k += 1
        for i, (c, (x0, x1)) in enumerate(zip(chars, runs, strict=False)):
            lg = x0 - runs[i - 1][1] if i else 99
            rg = runs[i + 1][0] - x1 if i + 1 < len(runs) else 99
            if i + 1 < len(runs):
                if i in space_after:
                    spaces[rg] += 1
                else:
                    gaps[rg] += 1
                    pair_gaps.setdefault(c + chars[i + 1], Counter())[rg] += 1
            score = min(lg, rg)
            if c not in best or score > best[c][0]:
                left = min(margin, max(1, lg - 1)) if lg < 99 else margin
                right = min(margin, max(1, rg - 1)) if rg < 99 else margin
                best[c] = (
                    score,
                    _cut(rows, x0, x1, left, right, c, "bank %d %s col %d" % (bank, c, x0)),
                )
    glyphs = {c: g for c, (_s, g) in best.items()}
    prof = [p.most_common(1)[0][0] if p else 0 for p in profile]
    return glyphs, pair_gaps, gaps, spaces, prof


# -- the three letters no plate has -----------------------------------------------


def _blank(w: int) -> IA:
    return [[(0, 0)] * w for _ in range(H)]


def _paste(dst: IA, src: IA, dx: int, rows=None, cols=None, dy: int = 0) -> None:
    """Max-alpha merge of src (selected rows/cols) into dst at column offset dx."""
    rows = range(H) if rows is None else rows
    for y in rows:
        ty = y + dy
        if not 0 <= ty < H:
            continue
        for x in range(len(src[0])) if cols is None else cols:
            tx = x + dx
            if not 0 <= tx < len(dst[0]):
                continue
            p = src[y][x]
            q = dst[ty][tx]
            if p[1] > q[1] or (p[1] == q[1] and p[0] > q[0]):
                dst[ty][tx] = p


def _from(g: Glyph, fill_col: int) -> int:
    """Column of `g.pixels` that is `fill_col` columns right of its first fill column."""
    return g.fill_x0 + fill_col


def synth(glyphs: dict, recipe: dict, profile) -> dict:
    out = {}
    r = recipe["synth"]
    if "K" not in glyphs:
        gi, Y, R = glyphs["I"], glyphs["Y"], glyphs["R"]
        k = r["K"]
        width = k["width"]
        pix = _blank(width)
        stem0 = k["stem_at"]  # fill column of the stem in K
        # stem: whole I, aligned on its first fill column
        _paste(pix, gi.pixels, stem0 - gi.fill_x0)
        # upper arm: Y's right arm, rows <= arm_rows_end, columns from Y fill + arm_from
        ya = _from(Y, k["arm_from"])
        _paste(
            pix,
            Y.pixels,
            stem0 + k["arm_to"] - ya,
            rows=range(0, k["arm_last_row"] + 1),
            cols=range(ya, len(Y.pixels[0])),
        )
        # leg: R's leg, rows >= leg_first_row, columns from R fill + leg_from
        rl = _from(R, k["leg_from"])
        _paste(
            pix,
            R.pixels,
            stem0 + k["leg_to"] - rl,
            rows=range(k["leg_first_row"], H),
            cols=range(rl, len(R.pixels[0])),
        )
        out["K"] = Glyph("K", pix, stem0, stem0 + k["fill_width"], "I + Y arm + R leg")
    if "!" not in glyphs:
        gi = glyphs["I"]
        e = r["!"]
        w = len(gi.pixels[0])
        pix = _blank(w)
        _paste(pix, gi.pixels, 0, rows=range(0, e["bar_last_row"] + 1))
        for dst, src in e["gap_rows"]:  # [[dst_row, src_row], ...]
            _paste(pix, gi.pixels, 0, rows=[src], dy=dst - src)
        _paste(pix, gi.pixels, 0, rows=range(e["dot_first_row"], H))
        out["!"] = Glyph("!", pix, gi.fill_x0, gi.fill_x1, "I cut into bar and dot")
    if "," not in glyphs:
        q = glyphs["'"]
        c = r[","]
        dy = c["down"]
        w = len(q.pixels[0])
        pix = _blank(w)
        _paste(pix, q.pixels, 0, dy=dy)
        last = max(y for y in range(H) if profile[y])
        for y in range(H):
            src = y - dy
            if not 0 <= src < H or not profile[src]:
                continue
            ratio = profile[min(y, last)] / profile[src]
            for x in range(w):
                i, a = pix[y][x]
                if a >= 12 and i >= 4:
                    pix[y][x] = (min(15, int(i * ratio + 0.5)), a)
        out[","] = Glyph(",", pix, q.fill_x0, q.fill_x1, "apostrophe moved down, re-shaded")
    return out


# -- setting a name ----------------------------------------------------------------


def compose(text: str, glyphs: dict, pair_gaps: dict, gap: int, space: int) -> IA:
    placed = []  # (glyph, fill start x)
    x = 0
    prev = None
    for c in text:
        if c == " ":
            x += space
            prev = None
            continue
        g = glyphs.get(c)
        if g is None:
            raise NameArtError("no letter %r for the name plate %r" % (c, text))
        if prev is not None:
            pg = pair_gaps.get(prev + c)
            x += pg.most_common(1)[0][0] if pg else gap
        placed.append((g, x))
        x += g.fill_x1 - g.fill_x0
        prev = c
    width = x
    start = (W - width) // 2
    if start < 2:
        raise NameArtError("name %r is too wide for the plate (%d px)" % (text, width))
    out = _blank(W)
    for g, fx in placed:
        _paste(out, g.pixels, start + fx - g.fill_x0)
    return out


def encode_ia8(rows: IA) -> bytes:
    """IA8 sprite bytes in the bank's TMEM order (odd rows swapped in groups of four)."""
    out = bytearray()
    for y, row in enumerate(rows):
        b = [((i & 15) << 4) | (a & 15) for i, a in row]
        if y & 1:
            for x in range(0, len(b) - 7, 8):
                b[x : x + 4], b[x + 4 : x + 8] = b[x + 4 : x + 8], b[x : x + 4]
        out += bytes(b)
    return bytes(out)


@dataclass
class NamePlates:
    names: list
    rows: list  # IA rows per plate
    data: list  # IA8 bytes per plate
    glyph_sources: dict


def build(s1: bytes, s2: bytes, recipe: dict | None = None) -> NamePlates:
    recipe = recipe or load_recipe()
    glyphs, pair_gaps, gaps, spaces, profile = harvest(s2, recipe)
    glyphs.update(synth(glyphs, recipe, profile))
    gap = gaps.most_common(1)[0][0]
    space = spaces.most_common(1)[0][0]
    names = s1_names(s1, recipe)
    rows = [compose(n, glyphs, pair_gaps, gap, space) for n in names]
    return NamePlates(
        names, rows, [encode_ia8(r) for r in rows], {c: g.source for c, g in glyphs.items()}
    )


def s1_name_plates(s1: bytes, s2: bytes) -> list[bytes]:
    return build(s1, s2).data
