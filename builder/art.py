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
    plate: list[list[tuple[float, float, float]]]   # estimated clean plate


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
            if sx >= w - 4:           # keep clear of the frame
                sx -= period
                while x0 <= sx < x1:
                    sx -= period
            out[y][x] = _rgb(px[y][sx])
    return out


def _plate_smooth(px, region, passes=200):
    """Clean plate for a cloud button: diffuse the surrounding plate inward."""
    x0, y0, x1, y1 = region
    out = [[list(_rgb(v)) for v in row] for row in px]
    # start from the mean of the region's border
    ring = [out[y][x] for y in (y0 - 1, y1) for x in range(x0, x1)]
    ring += [out[y][x] for y in range(y0, y1) for x in (x0 - 1, x1)]
    mean = [sum(c[i] for c in ring) / len(ring) for i in range(3)]
    for y in range(y0, y1):
        for x in range(x0, x1):
            out[y][x] = list(mean)
    for _ in range(passes):
        for y in range(y0, y1):
            row, up, dn = out[y], out[y - 1], out[y + 1]
            for x in range(x0, x1):
                row[x] = [(row[x - 1][i] + row[x + 1][i] + up[x][i] + dn[x][i]) * 0.25
                          for i in range(3)]
    return [[tuple(c) for c in row] for row in out]


def extract_layers(px, region, kind: str, period: int = 10) -> Layers:
    """Solve pixel = plate + fill*(F - plate) + edge*(E - plate) per pixel."""
    x0, y0, x1, y1 = region
    h, w = len(px), len(px[0])
    plate = _plate_checker(px, region, period) if kind == "checker" else _plate_smooth(px, region)
    inside = sorted((_rgb(px[y][x]) for y in range(y0, y1) for x in range(x0, x1)), key=_lum)
    n = max(4, len(inside) // 40)
    F = tuple(sum(c[i] for c in inside[-n:]) / n for i in range(3))
    E = tuple(sum(c[i] for c in inside[:n]) / n for i in range(3))
    fill, edge = _zeros(w, h), _zeros(w, h)
    for y in range(y0, y1):
        for x in range(x0, x1):
            p, b = _rgb(px[y][x]), plate[y][x]
            u = [F[i] - b[i] for i in range(3)]
            v = [E[i] - b[i] for i in range(3)]
            d = [p[i] - b[i] for i in range(3)]
            uu = sum(a * a for a in u); vv = sum(a * a for a in v)
            uv = sum(a * c for a, c in zip(u, v))
            du = sum(a * c for a, c in zip(d, u)); dv = sum(a * c for a, c in zip(d, v))
            det = uu * vv - uv * uv
            if det < 1e-6:
                continue
            f = (du * vv - dv * uv) / det
            e = (dv * uu - du * uv) / det
            f = min(1.0, max(0.0, f)); e = min(1.0, max(0.0, e))
            if f + e > 1.0:
                s = f + e; f /= s; e /= s
            if f + e < 0.14:          # plate noise, not lettering
                f = e = 0.0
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
FILL_T = 0.30        # coverage that counts as "inside the letter"


def _column_runs(fill: Map, x0: int, x1: int, y0: int, y1: int) -> list[tuple[int, int]]:
    runs, start = [], None
    for x in range(x0, x1 + 1):
        on = x < x1 and any(fill[y][x] >= FILL_T for y in range(y0, y1))
        if on and start is None:
            start = x
        elif not on and start is not None:
            runs.append((start, x))
            start = None
    return runs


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
            if gx0 <= x < gx1:
                gf[y - cy0][x - cx0] = fill[y][x]
            e = edge[y][x]
            if e > 0.0:
                # keep outline that belongs to this letter (incl. its drop shadow)
                near = any(-1.6 <= x - ox <= 2.6 and -1.6 <= y - oy <= 2.6 for ox, oy in own)
                if near:
                    ge[y - cy0][x - cx0] = e
    return Glyph(char, gf, ge, gx0 - cx0, ty0 - cy0, gx1 - gx0, ty1 - ty0,
                 ty0 - cap_top, source)


def glyphs_from_line(layers: Layers, text: str, rows, source: str,
                     gaps: dict | None = None) -> list[Glyph]:
    """Cut the letters of one text line out of a label's layers.

    The line is segmented by empty fill columns; the number of segments must
    equal the number of non-space characters or the recipe is wrong.
    """
    y0, y1 = rows
    w = len(layers.fill[0])
    runs = _column_runs(layers.fill, 0, w, y0, y1)
    chars = [c for c in text if c != " "]
    if len(runs) != len(chars):
        raise ArtError("%s: line %r has %d letters but %d column runs were found"
                       % (source, text, len(chars), len(runs)))
    cap_rows = [y for y in range(y0, y1)
                if any(layers.fill[y][x] >= FILL_T for x in range(w))]
    cap_top = cap_rows[0]
    out = []
    for ch, (a, b) in zip(chars, runs):
        out.append(_cut_glyph(ch, layers.fill, layers.edge, a, b, y0, y1, cap_top,
                              "%s %r" % (source, text)))
    if gaps is not None:
        i = 0
        prev = None
        for ch in text:
            if ch == " ":
                prev = None
                continue
            if prev is not None:
                gaps.setdefault(prev + ch, runs[i][0] - runs[i - 1][1])
            prev = ch
            i += 1
    return out


def glyph_from_ia8(char: str, rows_ia, box, cap: int, target_cap: int, source: str,
                   xscale: float = 1.0, yscale: float = 1.0) -> Glyph:
    """A letter from a white-on-black-outline IA8 text sprite, scaled to the
    label size.  `box` = (x0, y0, x1, y1) around the letter's white fill;
    `cap` is the capital height of the source text in pixels."""
    x0, y0, x1, y1 = box
    m = 4
    h, w = len(rows_ia), len(rows_ia[0])
    cx0, cy0, cx1, cy1 = max(0, x0 - m), max(0, y0 - m), min(w, x1 + m), min(h, y1 + m)
    fill = [[(rows_ia[y][x][0] / 15.0) * (rows_ia[y][x][1] / 15.0) if x0 - 1 <= x < x1 + 1 else 0.0
             for x in range(cx0, cx1)] for y in range(cy0, cy1)]
    s = target_cap / cap
    fill = _resample(fill, s * xscale, s * yscale)
    return _glyph_from_fill(char, fill, source)


def _dilate(fill: Map, reach) -> Map:
    """Soft outline: max of the fill over a small neighbourhood with weights."""
    h, w = len(fill), len(fill[0])
    out = _zeros(w, h)
    for y in range(h):
        for x in range(w):
            best = 0.0
            for dx, dy, wt in reach:
                sx, sy = x - dx, y - dy
                if 0 <= sx < w and 0 <= sy < h:
                    v = fill[sy][sx] * wt
                    if v > best:
                        best = v
            out[y][x] = best
    return out


# Outline model for letters that were not lifted from a button label: a one
# pixel outline all round, half-strength on the diagonals, plus the drop
# shadow one pixel down and right that the original labels show.  Calibrated
# by re-deriving the outline of lifted letters from their fill (ui.md).
_OUTLINE = [(dx, dy, 1.0) for dx in (-1, 0, 1) for dy in (-1, 0, 1) if abs(dx) + abs(dy) == 1]
_OUTLINE += [(dx, dy, 0.55) for dx in (-1, 1) for dy in (-1, 1)]
_OUTLINE += [(2, 1, 0.85), (1, 2, 0.85), (2, 2, 0.75), (2, 0, 0.45), (0, 2, 0.45)]


def _glyph_from_fill(char: str, fill: Map, source: str, drop: int = 0) -> Glyph:
    h, w = len(fill), len(fill[0])
    pad = 3
    big = _zeros(w + 2 * pad, h + 2 * pad)
    for y in range(h):
        for x in range(w):
            big[y + pad][x + pad] = min(1.0, fill[y][x])
    edge = _dilate(big, _OUTLINE)
    for y in range(len(big)):
        for x in range(len(big[0])):
            edge[y][x] = max(0.0, min(edge[y][x], 1.0 - big[y][x]))
    xs = [x for x in range(len(big[0])) if any(r[x] >= FILL_T for r in big)]
    ys = [y for y in range(len(big)) if any(v >= FILL_T for v in big[y])]
    if not xs:
        raise ArtError("empty glyph %r from %s" % (char, source))
    return Glyph(char, big, edge, xs[0], ys[0], xs[-1] + 1 - xs[0], ys[-1] + 1 - ys[0],
                 drop, source)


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
            row = g.fill[g.top + r][g.left:g.left + g.width]
            rows_out.append(list(reversed(row)) if flip else list(row))
    width = max(len(r) for r in rows_out)
    rows_out = [r + [0.0] * (width - len(r)) for r in rows_out]
    return _glyph_from_fill(char, rows_out, source)


# -- composing a label ------------------------------------------------------------

@dataclass
class LabelSpec:
    name: str
    plate: int                  # sprite index in bank 424 whose plate is reused
    lines: list[str]
    line_tops: list[int]        # cap-top row of each line
    left: int                   # x of the first letter's fill
    max_right: int              # fill must not pass this column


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


def compose(plate_rgb, F, E, spec: LabelSpec, glyphs: dict, gaps: dict,
            default_gap: int, space: int) -> list[list[int]]:
    """Return the new label as rows of RGBA5551 words."""
    h, w = len(plate_rgb), len(plate_rgb[0])
    fill, edge = _zeros(w, h), _zeros(w, h)
    for text, top in zip(spec.lines, spec.line_tops):
        width = measure(text, glyphs, gaps, default_gap, space)
        if spec.left + width > spec.max_right:
            raise ArtError("%s: line %r is %d px wide, limit %d"
                           % (spec.name, text, width, spec.max_right - spec.left))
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
            for gy, (frow, erow) in enumerate(zip(g.fill, g.edge)):
                y = oy + gy
                if not 0 <= y < h:
                    continue
                for gx, (f, e) in enumerate(zip(frow, erow)):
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
    bank: bytes                     # rebuilt, uncompressed bank
    packed: bytes                   # PERS-SZP block to store in the ROM
    labels: dict = field(default_factory=dict)      # name -> rows (for inspection)
    notes: list = field(default_factory=list)


def load_recipe(path: Path = RECIPE) -> dict:
    return json.loads(Path(path).read_text())


def build_glyphs(s2: bytes, recipe: dict):
    """Return (glyphs, gaps, layers by plate sprite index, decoded bank, sprites)."""
    bank_index = recipe["bank"]
    bank = sprites.load_bank(s2, bank_index)
    table = sprites.parse_bank(bank)
    glyphs: dict[str, Glyph] = {}
    gaps: dict[str, int] = {}
    layers: dict[int, Layers] = {}
    pixels: dict[int, list] = {}
    for src in recipe["label_sources"]:
        idx = src["sprite"]
        sp = table[idx]
        if (sp.width, sp.height, sp.fmt) != (recipe["width"], recipe["height"], sprites.FMT_RGBA16):
            raise ArtError("bank %d sprite %d is not a %dx%d RGBA16 label"
                           % (bank_index, idx, recipe["width"], recipe["height"]))
        px = sprites.decode_rgba16(bank, sp)
        pixels[idx] = px
        lay = extract_layers(px, tuple(src["region"]), src["plate"], recipe.get("period", 10))
        layers[idx] = lay
        for line in src["lines"]:
            got = glyphs_from_line(lay, line["text"], tuple(line["rows"]),
                                   "bank %d sprite %d" % (bank_index, idx), gaps)
            for g in got:
                if g.char in line.get("skip", ""):
                    continue
                glyphs.setdefault(g.char, g)
    cap = recipe["cap_height"]
    for b in recipe.get("borrowed", []):
        src_bank = sprites.load_bank(s2, b["bank"])
        sp = sprites.parse_bank(src_bank)[b["sprite"]]
        rows = sprites.decode_ia8(src_bank, sp)
        glyphs[b["char"]] = glyph_from_ia8(
            b["char"], rows, tuple(b["box"]), b["cap"], cap,
            "bank %d sprite %d" % (b["bank"], b["sprite"]),
            b.get("xscale", 1.0), b.get("yscale", 1.0))
        glyphs[b["char"]].drop = b.get("drop", 0)
    for a in recipe.get("assembled", []):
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
    art = MenuArt(recipe["bank"], bank, b"")
    for lab in recipe["labels"]:
        idx = lab["replaces_sprite"]
        lay = layers[idx]
        spec = LabelSpec(lab["name"], idx, lab["lines"], lab["line_tops"], lab["left"],
                         lab["max_right"])
        rows = compose(lay.plate, lay.fill_rgb, lay.edge_rgb, spec, glyphs, gaps,
                       recipe["default_gap"], recipe["space"])
        # keep the original frame and everything outside the lettering area
        x0, y0, x1, y1 = lab["area"]
        orig = pixels[idx]
        final = [list(r) for r in orig]
        for y in range(y0, y1):
            final[y][x0:x1] = rows[y][x0:x1]
        art.labels[lab["name"]] = final
        art.bank = sprites.replace_pixels(art.bank, table[idx], sprites.encode_rgba16(final))
    art.packed = sprites.pack_persszp(art.bank)
    return art


def install(image: bytearray, art: MenuArt, rom_offset: int,
            archive: int = sprites.SPRITE_ARCHIVE_ROM) -> None:
    """Store the rebuilt bank at `rom_offset` and repoint its archive entry."""
    image[rom_offset:rom_offset + len(art.packed)] = art.packed
    sprites.repoint_entry(image, archive, art.bank_index, rom_offset, len(art.packed))
