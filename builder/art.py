"""Build-time composition of the new menu button labels.

Nothing in this file is a picture.  The new "MINIGAME MASTER" and
"WHO'S THE BEST?" buttons are assembled, when the user runs the builder, from
pixels of the user's own Stadium 2 ROM:

* the button plates are the plates of the two quiz buttons that the combined
  menu no longer shows (sprite bank 424), with their lettering removed by
  copying the plate's own 10-pixel checker pattern over it;
* the letters are lifted from the four existing button labels in bank 424
  (same typeface, size, fill, outline and shadow by construction);
* the six characters those labels do not contain (S, T, W, B, ?, ') come from
  other Stadium 2 text sprites drawn in the same typeface at a larger size,
  scaled down, or are assembled from parts of lifted letters.

The recipe (which sprite, which rows, which text) lives in
tables/art/labels.json.  See docs/findings/ui.md for how each fact was found
and for what is exact and what is an approximation.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from . import sprites

RECIPE = Path(__file__).resolve().parent.parent / "tables" / "art" / "labels.json"

Map = list  # list[list[float]]


class ArtError(Exception):
    pass


# -- small image helpers (lists of rows, floats) -------------------------------


def _zeros(w: int, h: int) -> Map:
    return [[0.0] * w for _ in range(h)]


def _rgb(v: int) -> tuple[float, float, float]:
    return float((v >> 11) & 31), float((v >> 6) & 31), float((v >> 1) & 31)


def _lum(c) -> float:
    return 0.30 * c[0] + 0.59 * c[1] + 0.11 * c[2]


def _resample(src: Map, sx: float, sy: float) -> Map:
    """Area (box) resample by independent x and y factors."""
    h, w = len(src), len(src[0])
    nw, nh = max(1, round(w * sx)), max(1, round(h * sy))

    def axis(n_out: int, n_in: int, scale: float):
        spans = []
        for i in range(n_out):
            a, b = i / scale, (i + 1) / scale
            items = []
            j = int(a)
            while j < b and j < n_in:
                cover = min(b, j + 1) - max(a, j)
                if cover > 1e-9:
                    items.append((j, cover))
                j += 1
            total = b - a
            spans.append([(j, c / total) for j, c in items])
        return spans

    xs, ys = axis(nw, w, nw / w), axis(nh, h, nh / h)
    tmp = [[sum(row[j] * c for j, c in span) for span in xs] for row in src]
    return [[sum(tmp[j][x] * c for j, c in span) for x in range(nw)] for span in ys]


# -- matting: separate lettering from a plate ---------------------------------


@dataclass
class Layers:
    """Lettering of one label: fill and outline coverage, 0..1, sprite-sized."""

    fill: Map
    edge: Map
    fill_rgb: tuple[float, float, float]
    edge_rgb: tuple[float, float, float]
    plate: list[list[tuple[float, float, float]]]  # estimated clean plate


def _plate_checker(px, region, period):
    """Clean plate for a periodic (checker) button: copy same-phase pixels from
    the part of the sprite that has no lettering."""
    x0, y0, x1, y1 = region
    w = len(px[0])
    out = [[_rgb(v) for v in row] for row in px]
    for y in range(y0, y1):
        for x in range(x0, x1):
            sx = x
            while sx < x1:
                sx += period
            if sx >= w - 4:  # keep clear of the frame
                sx -= period
                while x0 <= sx < x1:
                    sx -= period
            out[y][x] = _rgb(px[y][sx])
    return out


def _plate_inpaint(px, region, clean, passes=120):
    """Clean plate for a cloud button.

    `clean` is a lettering-free rectangle of the same plate; its luminance
    range tells plate from lettering.  Everything outside that range, grown
    by two pixels to take in the antialiased rims, is filled in by diffusing
    the surrounding plate inward.
    """
    x0, y0, x1, y1 = region
    cx0, cy0, cx1, cy1 = clean
    out = [[list(_rgb(v)) for v in row] for row in px]
    lums = [_lum(out[y][x]) for y in range(cy0, cy1) for x in range(cx0, cx1)]
    lo, hi = min(lums) - 1.0, max(lums) + 1.0
    mask = set()
    for y in range(y0, y1):
        for x in range(x0, x1):
            if not lo <= _lum(out[y][x]) <= hi:
                mask.add((x, y))
    for _ in range(2):
        grown = set(mask)
        for x, y in mask:
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    if x0 <= x + dx < x1 and y0 <= y + dy < y1:
                        grown.add((x + dx, y + dy))
        mask = grown
    known = [(x, y) for y in range(y0, y1) for x in range(x0, x1) if (x, y) not in mask]
    mean = [sum(out[y][x][i] for x, y in known) / len(known) for i in range(3)]
    order = sorted(mask, key=lambda p: (p[1], p[0]))
    for x, y in order:
        out[y][x] = list(mean)
    for _ in range(passes):
        for x, y in order:
            out[y][x] = [
                (out[y][x - 1][i] + out[y][x + 1][i] + out[y - 1][x][i] + out[y + 1][x][i]) * 0.25
                for i in range(3)
            ]
    return [[tuple(c) for c in row] for row in out], mask


def extract_layers(px, region, kind: str, period: int = 10, clean=None) -> Layers:
    """Solve pixel = plate + fill*(F - plate) + edge*(E - plate) per pixel."""
    x0, y0, x1, y1 = region
    h, w = len(px), len(px[0])
    mask = None
    if kind == "checker":
        plate = _plate_checker(px, region, period)
    else:
        plate, mask = _plate_inpaint(px, region, clean)
    inside = sorted((_rgb(px[y][x]) for y in range(y0, y1) for x in range(x0, x1)), key=_lum)
    n = max(4, len(inside) // 40)
    F = tuple(sum(c[i] for c in inside[-n:]) / n for i in range(3))
    E = tuple(sum(c[i] for c in inside[:n]) / n for i in range(3))
    fill, edge = _zeros(w, h), _zeros(w, h)
    for y in range(y0, y1):
        for x in range(x0, x1):
            if mask is not None and (x, y) not in mask:
                continue
            p, b = _rgb(px[y][x]), plate[y][x]
            u = [F[i] - b[i] for i in range(3)]
            v = [E[i] - b[i] for i in range(3)]
            d = [p[i] - b[i] for i in range(3)]
            uu = sum(a * a for a in u)
            vv = sum(a * a for a in v)
            uv = sum(a * c for a, c in zip(u, v, strict=False))
            du = sum(a * c for a, c in zip(d, u, strict=False))
            dv = sum(a * c for a, c in zip(d, v, strict=False))
            det = uu * vv - uv * uv
            if det < 1e-6:
                continue
            f = (du * vv - dv * uv) / det
            e = (dv * uu - du * uv) / det
            f = min(1.0, max(0.0, f))
            e = min(1.0, max(0.0, e))
            if f + e > 1.0:
                s = f + e
                f /= s
                e /= s
            if f + e < 0.14:  # plate noise, not lettering
                f = e = 0.0
            if f > 0.93:
                f, e = 1.0, 0.0
            if e > 0.93:
                f, e = 0.0, 1.0
            fill[y][x], edge[y][x] = f, e
    return Layers(fill, edge, F, E, plate)


# -- glyphs --------------------------------------------------------------------


@dataclass
class Glyph:
    """One character: coverage maps over a cell, with the fill box's position.

    `left`/`top` are the offsets of the fill's bounding box inside the cell,
    `width`/`height` its size, and `drop` the distance from the line's cap
    top to the fill's top (0 for capitals, larger for '-' and the like).
    """

    char: str
    fill: Map
    edge: Map
    left: int
    top: int
    width: int
    height: int
    drop: int = 0
    source: str = ""


MARGIN = 3
FILL_T = 0.30  # coverage that counts as "inside the letter"


def flat_height(fill: Map, x0: int, x1: int, y0: int, y1: int) -> float:
    """Height of a letter in fractional pixels: the sum over rows of the
    strongest fill coverage in the row.  For a flat-topped capital this is
    the cap height including the antialiased first and last rows."""
    return sum(max(fill[y][x0:x1]) for y in range(y0, y1))


def _cut_glyph(char, fill, edge, gx0, gx1, y0, y1, cap_top, source) -> Glyph:
    h, w = len(fill), len(fill[0])
    rows = [y for y in range(y0, y1) if any(fill[y][x] >= FILL_T for x in range(gx0, gx1))]
    if not rows:
        raise ArtError("empty glyph %r from %s" % (char, source))
    ty0, ty1 = rows[0], rows[-1] + 1
    cx0, cy0 = max(0, gx0 - MARGIN), max(0, ty0 - MARGIN)
    cx1, cy1 = min(w, gx1 + MARGIN + 1), min(h, ty1 + MARGIN + 1)
    own = [(x, y) for y in range(ty0, ty1) for x in range(gx0, gx1) if fill[y][x] >= FILL_T]
    gf, ge = _zeros(cx1 - cx0, cy1 - cy0), _zeros(cx1 - cx0, cy1 - cy0)
    for y in range(cy0, cy1):
        for x in range(cx0, cx1):
            if gx0 <= x < gx1 and ty0 <= y < ty1:
                gf[y - cy0][x - cx0] = fill[y][x]
            e = edge[y][x]
            if e > 0.0:
                # keep the outline that belongs to this letter
                near = any(-2.1 <= x - ox <= 2.1 and -2.1 <= y - oy <= 2.1 for ox, oy in own)
                if near:
                    ge[y - cy0][x - cx0] = e
    return Glyph(char, gf, ge, gx0 - cx0, ty0 - cy0, gx1 - gx0, ty1 - ty0, ty0 - cap_top, source)


def glyphs_from_line(
    layers: Layers, text: str, rows, boxes, source: str, gaps: dict | None = None
) -> list[Glyph]:
    """Cut the letters of one text line out of a label's layers.

    `boxes` lists the fill columns [x0, x1) of every non-space character of
    `text`, left to right (letters in the labels touch, so the columns come
    from the recipe; every box is checked to hold lettering).
    """
    y0, y1 = rows
    chars = [c for c in text if c != " "]
    if len(boxes) != len(chars):
        raise ArtError(
            "%s: line %r has %d letters but %d boxes" % (source, text, len(chars), len(boxes))
        )
    lo, hi = min(b[0] for b in boxes), max(b[1] for b in boxes)
    cap_rows = [y for y in range(y0, y1) if any(layers.fill[y][x] >= FILL_T for x in range(lo, hi))]
    if not cap_rows:
        raise ArtError("%s: no lettering found for line %r" % (source, text))
    cap_top = cap_rows[0]
    out = []
    for ch, (a, b) in zip(chars, boxes, strict=False):
        for edge_col in (a, b - 1):
            if not any(layers.fill[y][edge_col] >= FILL_T for y in range(y0, y1)):
                raise ArtError(
                    "%s: box of %r in %r does not match the lettering" % (source, ch, text)
                )
        out.append(
            _cut_glyph(
                ch, layers.fill, layers.edge, a, b, y0, y1, cap_top, "%s %r" % (source, text)
            )
        )
    if gaps is not None:
        i = 0
        prev = None
        for ch in text:
            if ch == " ":
                prev = None
                continue
            if prev is not None:
                gaps.setdefault(prev + ch, boxes[i][0] - boxes[i - 1][1])
            prev = ch
            i += 1
    return out


def _unslant(src: Map, k: float, base: int) -> Map:
    """Undo an italic slant: row y moves left by k * (base - y) pixels
    (linear interpolation), so a letter leaning right stands upright."""
    h, w = len(src), len(src[0])
    out = _zeros(w, h)
    for y in range(h):
        d = k * (base - y)
        for x in range(w):
            sx = x + d
            i = int(sx // 1)
            f = sx - i
            a = src[y][i] if 0 <= i < w else 0.0
            b = src[y][i + 1] if 0 <= i + 1 < w else 0.0
            out[y][x] = a * (1 - f) + b * f
    return out


def ia8_fill(rows_ia) -> Map:
    """Fill coverage of a white-on-black-outline IA8 text sprite."""
    return [[(i / 15.0) * (a / 15.0) for i, a in row] for row in rows_ia]


def _shift(src: Map, dx: float, dy: float) -> Map:
    """Shift right/down by a fraction of a source pixel (bilinear)."""
    h, w = len(src), len(src[0])
    out = _zeros(w + 1, h + 1)
    for y in range(h + 1):
        for x in range(w + 1):
            acc = 0.0
            for sy, wy in ((y, 1.0 - dy), (y - 1, dy)):
                if not 0 <= sy < h or wy <= 0.0:
                    continue
                for sx, wx in ((x, 1.0 - dx), (x - 1, dx)):
                    if 0 <= sx < w and wx > 0.0:
                        acc += src[sy][sx] * wx * wy
            out[y][x] = acc
    return out


def _contrast(fill: Map, gain: float) -> Map:
    return [[min(1.0, max(0.0, 0.5 + (v - 0.5) * gain)) for v in row] for row in fill]


def glyph_from_scaled(
    char: str, fill: Map, box, scale: float, source: str, xscale: float = 1.0, gain: float = 1.6
) -> Glyph:
    """A letter from another rendering of the typeface, brought to the label
    size by area averaging.  `box` = (x0, y0, x1, y1) around the letter's
    fill.  The sampling phase that gives the crispest result is used (the
    labels' stems sit on the pixel grid), the antialiasing is tightened to
    the labels' by `gain`, and the outline is regenerated at the new size."""
    x0, y0, x1, y1 = box
    cut = [list(row[x0:x1]) for row in fill[y0:y1]]
    steps = 1 if scale * xscale > 0.95 and scale > 0.95 else 4
    best, best_score = None, -1.0
    for py in range(4):
        for px in range(4):
            if steps == 1:
                # same size: only whole or half-pixel phases, no resampling
                moved = _shift(cut, px / 4.0, py / 4.0)
                small = moved
            else:
                span_x, span_y = 1.0 / (scale * xscale), 1.0 / scale
                moved = _shift(cut, px / 4.0 * span_x % 1.0, py / 4.0 * span_y % 1.0)
                # whole source pixels of the phase are added as empty rows/columns
                padx, pady = int(px / 4.0 * span_x), int(py / 4.0 * span_y)
                moved = [[0.0] * (len(moved[0]) + padx) for _ in range(pady)] + [
                    [0.0] * padx + row for row in moved
                ]
                small = _resample(moved, scale * xscale, scale)
            small = _contrast(small, gain)
            score = sum(v * v for row in small for v in row) / max(
                1e-9, sum(v for row in small for v in row)
            )
            if score > best_score + 1e-9:
                best, best_score = small, score
    return _glyph_from_fill(char, best, source)


# Outline model for letters that were not lifted from a button label.  The
# labels' outline is about one pixel of full-strength dark colour around the
# antialiased fill, a little heavier below.  The weights were fitted against
# the outlines of the lettering lifted from labels 0, 4 and 5 (rms error 0.07
# of full coverage; see docs/findings/ui.md): outline = min(1 - fill,
# clamp(sum of weight * fill at the offset)).
_OUTLINE = [
    (-1, -2, 0.30),
    (0, -2, 0.30),
    (1, -2, 0.20),
    (-2, -1, 0.10),
    (-1, -1, 0.60),
    (0, -1, 0.30),
    (1, -1, 0.60),
    (2, -1, 0.15),
    (-2, 0, 0.30),
    (2, 0, 0.30),
    (-2, 1, 0.20),
    (-1, 1, 0.60),
    (1, 1, 0.60),
    (2, 1, 0.20),
    (-1, 2, 0.10),
    (0, 2, 0.50),
    (1, 2, 0.15),
]


def outline_of(fill: Map) -> Map:
    h, w = len(fill), len(fill[0])
    out = _zeros(w, h)
    for y in range(h):
        for x in range(w):
            acc = 0.0
            for dx, dy, wt in _OUTLINE:
                sx, sy = x - dx, y - dy
                if 0 <= sx < w and 0 <= sy < h:
                    acc += fill[sy][sx] * wt
            out[y][x] = max(0.0, min(1.0, acc, 1.0 - fill[y][x]))
    return out


def _glyph_from_fill(char: str, fill: Map, source: str, drop: int = 0) -> Glyph:
    h, w = len(fill), len(fill[0])
    pad = 3
    big = _zeros(w + 2 * pad, h + 2 * pad)
    for y in range(h):
        for x in range(w):
            big[y + pad][x + pad] = min(1.0, fill[y][x])
    edge = outline_of(big)
    xs = [x for x in range(len(big[0])) if any(r[x] >= FILL_T for r in big)]
    ys = [y for y in range(len(big)) if any(v >= FILL_T for v in big[y])]
    if not xs:
        raise ArtError("empty glyph %r from %s" % (char, source))
    return Glyph(
        char, big, edge, xs[0], ys[0], xs[-1] + 1 - xs[0], ys[-1] + 1 - ys[0], drop, source
    )


def glyph_from_parts(char: str, parts, glyphs: dict, source: str) -> Glyph:
    """Assemble a letter from rows of lifted letters.

    `parts` is a list of [glyph char, first row, last row (inclusive), flip],
    rows counted inside that glyph's fill box; rows are stacked top to bottom.
    Only the fill is taken; the outline is regenerated.
    """
    rows_out: list[list[float]] = []
    for src, r0, r1, flip in parts:
        g = glyphs[src]
        seq = range(r0, r1 + 1) if r1 >= r0 else range(r0, r1 - 1, -1)
        for r in seq:
            row = g.fill[g.top + r][g.left : g.left + g.width]
            rows_out.append(list(reversed(row)) if flip else list(row))
    width = max(len(r) for r in rows_out)
    rows_out = [r + [0.0] * (width - len(r)) for r in rows_out]
    return _glyph_from_fill(char, rows_out, source)


def glyph_tee(char: str, bar: Glyph, stem: Glyph, width: int, source: str) -> Glyph:
    """A T from lifted lettering: the top bar of `bar` (an E: its first three
    rows, the antialiased top, the full row and the softer lower edge, taken
    from the arm right of the stem and spread over `width` columns with the
    arm's own end pixel at both ends), and the stem of `stem` (an I) centred
    under it.  The result has the lifted capitals' height and top row, so it
    lines up with them; the outline is regenerated like every non-lifted
    letter."""
    bx0, by0 = bar.left, bar.top
    sx0, sy0 = stem.left, stem.top
    rows = [[0.0] * width for _ in range(bar.height)]
    for r in range(3):
        src = bar.fill[by0 + r]
        arm = src[bx0 + 2 : bx0 + bar.width]  # right of the stem
        inner = sum(arm[:-1]) / max(1, len(arm) - 1)
        end = arm[-1]
        rows[r] = [end] + [inner] * (width - 2) + [end]
    c0 = (width - stem.width) // 2
    for r in range(min(stem.height, bar.height)):
        for k in range(stem.width):
            v = stem.fill[sy0 + r][sx0 + k]
            if r >= 1:
                rows[r][c0 + k] = max(rows[r][c0 + k], v)
    return _glyph_from_fill(char, rows, source)


# -- composing a label ------------------------------------------------------------


@dataclass
class LabelSpec:
    name: str
    plate: int  # sprite index in bank 424 whose plate is reused
    lines: list[str]
    line_tops: list[int]  # cap-top row of each line
    left: int  # x of the first letter's fill
    max_right: int  # fill must not pass this column


def measure(text: str, glyphs: dict, gaps: dict, default_gap: int, space: int) -> int:
    x = 0
    prev = None
    for ch in text:
        if ch == " ":
            x += space
            prev = None
            continue
        g = glyphs[ch]
        if prev is not None:
            x += gaps.get(prev + ch, default_gap)
        x += g.width
        prev = ch
    return x


def compose(
    plate_rgb, F, E, spec: LabelSpec, glyphs: dict, gaps: dict, default_gap: int, space: int
) -> list[list[int]]:
    """Return the new label as rows of RGBA5551 words."""
    h, w = len(plate_rgb), len(plate_rgb[0])
    fill, edge = _zeros(w, h), _zeros(w, h)
    for text, top in zip(spec.lines, spec.line_tops, strict=False):
        width = measure(text, glyphs, gaps, default_gap, space)
        if spec.left + width > spec.max_right:
            raise ArtError(
                "%s: line %r is %d px wide, limit %d"
                % (spec.name, text, width, spec.max_right - spec.left)
            )
        x = spec.left
        prev = None
        for ch in text:
            if ch == " ":
                x += space
                prev = None
                continue
            g = glyphs[ch]
            if prev is not None:
                x += gaps.get(prev + ch, default_gap)
            ox, oy = x - g.left, top + g.drop - g.top
            for gy, (frow, erow) in enumerate(zip(g.fill, g.edge, strict=False)):
                y = oy + gy
                if not 0 <= y < h:
                    continue
                for gx, (f, e) in enumerate(zip(frow, erow, strict=False)):
                    xx = ox + gx
                    if 0 <= xx < w:
                        if f > fill[y][xx]:
                            fill[y][xx] = f
                        if e > edge[y][xx]:
                            edge[y][xx] = e
            x += g.width
            prev = ch
    out = []
    for y in range(h):
        row = []
        for x in range(w):
            f = fill[y][x]
            e = min(edge[y][x], 1.0 - f)
            b = plate_rgb[y][x]
            c = [b[i] + f * (F[i] - b[i]) + e * (E[i] - b[i]) for i in range(3)]
            row.append(sprites.join5551(*(min(31, max(0, int(round(v)))) for v in c), 1))
        out.append(row)
    return out


# -- the whole job -------------------------------------------------------------------


@dataclass
class MenuArt:
    bank_index: int
    bank: bytes  # rebuilt, uncompressed bank
    packed: bytes  # PERS-SZP block to store in the ROM
    labels: dict = field(default_factory=dict)  # name -> rows (for inspection)
    notes: list = field(default_factory=list)


def load_recipe(path: Path = RECIPE) -> dict:
    return json.loads(Path(path).read_text())


def _source_fill(s2: bytes, bank_index: int, sprite_index: int, cache: dict) -> Map:
    key = (bank_index, sprite_index)
    if key not in cache:
        bank = sprites.load_bank(s2, bank_index)
        sp = sprites.parse_bank(bank)[sprite_index]
        cache[key] = ia8_fill(sprites.decode_ia8(bank, sp))
    return cache[key]


def build_glyphs(s2: bytes, recipe: dict):
    """Return (glyphs, gaps, layers by label sprite, decoded bank, sprite table, pixels)."""
    bank_index = recipe["bank"]
    bank = sprites.load_bank(s2, bank_index)
    table = sprites.parse_bank(bank)
    glyphs: dict[str, Glyph] = {}
    gaps: dict[str, int] = {}
    layers: dict[int, Layers] = {}
    pixels: dict[int, list] = {}
    region, clean = tuple(recipe["region"]), tuple(recipe["clean"])
    for src in recipe["label_sources"]:
        idx = src["sprite"]
        sp = table[idx]
        if (sp.width, sp.height, sp.fmt) != (recipe["width"], recipe["height"], sprites.FMT_RGBA16):
            raise ArtError(
                "bank %d sprite %d is not a %dx%d RGBA16 label"
                % (bank_index, idx, recipe["width"], recipe["height"])
            )
        px = sprites.decode_rgba16(bank, sp)
        pixels[idx] = px
        lay = extract_layers(px, region, src["plate"], recipe.get("period", 10), clean)
        layers[idx] = lay
        for line in src["lines"]:
            got = glyphs_from_line(
                lay,
                line["text"],
                tuple(line["rows"]),
                line["boxes"],
                "bank %d sprite %d" % (bank_index, idx),
                gaps,
            )
            for g in got:
                if "take" in line and g.char not in line["take"]:
                    continue
                glyphs.setdefault(g.char, g)
    # cap height of the label lettering, from the lifted flat-topped capitals
    refs = [glyphs[c] for c in recipe["cap_reference"]]
    cap = sum(flat_height(g.fill, g.left, g.left + g.width, 0, len(g.fill)) for g in refs) / len(
        refs
    )
    cap_rows = max(g.height for g in refs)
    cache: dict = {}
    for b in recipe.get("borrowed", []):
        fill = _source_fill(s2, b["bank"], b["sprite"], cache)
        if b.get("shear"):
            fill = _unslant(fill, b["shear"], b["box"][3])
        rx0, ry0, rx1, ry1 = b["cap_ref"]
        scale = cap / flat_height(fill, rx0, rx1, ry0, ry1)
        g = glyph_from_scaled(
            b["char"],
            fill,
            tuple(b["box"]),
            scale,
            "bank %d sprite %d" % (b["bank"], b["sprite"]),
            b.get("xscale", 1.0),
            recipe.get("borrowed_gain", 1.6),
        )
        if b.get("align", "base") == "base":
            # stand on the same baseline as the lifted capitals
            g.drop = cap_rows - g.height + b.get("drop", 0)
        else:
            g.drop = b.get("drop", 0)
        glyphs[b["char"]] = g
    for a in recipe.get("assembled", []):
        if a.get("kind") == "tee":
            glyphs[a["char"]] = glyph_tee(
                a["char"], glyphs[a["bar"]], glyphs[a["stem"]], a["width"], "assembled"
            )
        else:
            glyphs[a["char"]] = glyph_from_parts(a["char"], a["parts"], glyphs, "assembled")
        glyphs[a["char"]].drop = a.get("drop", 0)
    return glyphs, gaps, layers, bank, table, pixels


def build_menu_art(s2: bytes, recipe: dict | None = None) -> MenuArt:
    """Compose the new labels and return the rebuilt sprite bank.

    The rebuilt bank is the original bank 424 with the pixel data of the two
    quiz labels replaced; it must be stored in free ROM space and archive
    entry `bank_index` repointed at it (sprites.repoint_entry).  The original
    bank bytes stay where they are.
    """
    recipe = recipe or load_recipe()
    glyphs, gaps, layers, bank, table, pixels = build_glyphs(s2, recipe)
    # pairs that never occur in a source label: spacing chosen by eye at 8x
    gaps.update(recipe.get("gaps", {}))
    art = MenuArt(recipe["bank"], bank, b"")
    extra: dict[int, list] = {}
    for lab in recipe["labels"]:
        new = lab.get("new_sprite")
        idx = lab["plate"] if new is not None else lab["replaces_sprite"]
        lay = layers[idx]
        spec = LabelSpec(
            lab["name"], idx, lab["lines"], lab["line_tops"], lab["left"], lab["max_right"]
        )
        rows = compose(
            lay.plate,
            lay.fill_rgb,
            lay.edge_rgb,
            spec,
            glyphs,
            gaps,
            recipe["default_gap"],
            recipe["space"],
        )
        # keep the original frame and everything outside the lettering area
        x0, y0, x1, y1 = lab["area"]
        orig = pixels[idx]
        final = [list(r) for r in orig]
        for y in range(y0, y1):
            final[y][x0:x1] = rows[y][x0:x1]
        art.labels[lab["name"]] = final
        if new is not None:
            extra[new] = final
        else:
            art.bank = sprites.replace_pixels(art.bank, table[idx], sprites.encode_rgba16(final))
    art.bank = with_quiz_label(art.bank, bank, extra)
    art.packed = sprites.pack_persszp(art.bank)
    return art


QUIZ_LABEL_SPRITE = 4  # QUIZ FOR ALL in Stadium 2's bank 424 (replaced by WHO'S THE BEST?)
QUIZ_LABEL_NEW_INDEX = 9  # where the rebuilt bank keeps a copy (hook menu_label_quiz)


def with_quiz_label(rebuilt: bytes, original: bytes, extra: dict | None = None) -> bytes:
    """The rebuilt bank with Stadium 2's own QUIZ FOR ALL label appended as
    sprite 9, so the top page can show it next to WHO'S THE BEST? (sprite 4),
    then the new labels of `extra` (sprite index -> RGBA5551 rows, indices
    10 and up; a gap repeats the sprite before it, as the menu shows label
    id + 5 and the question-set ids are 5 and 7).  Sprites 0..8 keep their
    index and pixels."""
    have = sprites.parse_bank(rebuilt)
    if len(have) != QUIZ_LABEL_NEW_INDEX:
        raise ArtError("bank %d: expected %d sprites" % (424, QUIZ_LABEL_NEW_INDEX))
    src = sprites.parse_bank(original)[QUIZ_LABEL_SPRITE]
    parts = [
        (sp.width, sp.height, sp.fmt, rebuilt[sp.offset : sp.offset + sp.byte_size]) for sp in have
    ]
    parts.append(
        (src.width, src.height, src.fmt, original[src.offset : src.offset + src.byte_size])
    )
    extra = extra or {}
    for i in range(QUIZ_LABEL_NEW_INDEX + 1, max(extra, default=QUIZ_LABEL_NEW_INDEX) + 1):
        if i in extra:
            parts.append((src.width, src.height, src.fmt, sprites.encode_rgba16(extra[i])))
        else:
            parts.append(parts[-1])
    return sprites.build_bank(parts)


def install(
    image: bytearray, art: MenuArt, rom_offset: int, archive: int = sprites.SPRITE_ARCHIVE_ROM
) -> None:
    """Store the rebuilt bank at `rom_offset` and repoint its archive entry."""
    image[rom_offset : rom_offset + len(art.packed)] = art.packed
    sprites.repoint_entry(image, archive, art.bank_index, rom_offset, len(art.packed))
