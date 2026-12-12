"""Fit Stadium 1's needed ROM spans into Stadium 2 space that is safe to reuse.

Inputs are two tables produced by tools/trace_merge.py:

* ``tables/s1_extents.json``: the Stadium 1 spans the guest engine reads
  (whole load units, with provenance);
* ``tables/s2_reclaim.json``: Stadium 2 spans that are never read in the
  modes the combined ROM keeps *and* are identified by content as belonging
  to modes it drops.

``plan()`` places every Stadium 1 extent, then any extra blobs (payloads, menu
art), into the reclaimed spans. It is deterministic: the same inputs give
the same plan. The plan yields

* the mapping table the Stadium 1 cart-read wrapper searches: a big-endian
  u32 count, then ``{s1_start, s1_end, new_start}`` u32 triples sorted by
  ``s1_start`` (adjacent extents with the same displacement merged);
* the output offset of Stadium 1's boot segment (``boot_rom_s1`` in the
  control block);
* a manifest (JSON-ready dict) listing every placement and what is left.

Placement rules:

* An extent is never split: the wrapper only translates a read that lies
  inside one table entry, so an extent is placed contiguously.
* ``dst % 16 == src % 16``: the cartridge offset keeps its alignment, so a
  transfer has the same shape as on the original cartridge.
* The boot segment's new offset leaves ``boot_window`` bytes (1 MiB) before
  the end of the ROM, because the switcher always reads that much.
* Shared spans (Stadium 1 bytes equal to Stadium 2's at the same offset,
  0x40..0x1000) are mapped to themselves and use no space.
* Best fit, largest extent first; ties broken by offset.

Only offsets and sizes are handled here; the bytes are copied by ``apply()``.
"""

from __future__ import annotations

import json
import struct
from dataclasses import dataclass, field
from pathlib import Path

ROM_SIZE = 0x4000000
BOOT_SEGMENT = (0x1000, 0x7F980)
BOOT_WINDOW = 0x100000
SHARED = ((0x40, 0x1000),)


class FitError(Exception):
    pass


@dataclass(frozen=True)
class Extent:
    start: int
    end: int
    why: str = ""

    @property
    def size(self) -> int:
        return self.end - self.start


@dataclass(frozen=True)
class FreeSpan:
    start: int
    end: int
    label: str = ""

    @property
    def size(self) -> int:
        return self.end - self.start


@dataclass(frozen=True)
class Placement:
    kind: str  # "s1", "s1_shared" or "extra"
    name: str
    src_start: int  # Stadium 1 offset (s1 kinds) or -1
    size: int
    dst: int

    @property
    def dst_end(self) -> int:
        return self.dst + self.size


@dataclass
class Plan:
    rom_size: int
    placements: list[Placement]
    free_after: list[tuple[int, int]]
    free_before: int
    spans: list[FreeSpan] = field(default_factory=list)
    boot: tuple[int, int] = BOOT_SEGMENT
    boot_window: int = BOOT_WINDOW

    # -- results -----------------------------------------------------------
    def s1_placements(self) -> list[Placement]:
        return sorted(
            (p for p in self.placements if p.kind.startswith("s1")), key=lambda p: p.src_start
        )

    def extra(self, name: str) -> Placement:
        for p in self.placements:
            if p.kind == "extra" and p.name == name:
                return p
        raise KeyError(name)

    @property
    def boot_rom_s1(self) -> int:
        for p in self.placements:
            if p.kind == "s1" and p.src_start <= self.boot[0] < p.src_start + p.size:
                return p.dst + (self.boot[0] - p.src_start)
        raise FitError("boot segment was not placed")

    def triples(self) -> list[tuple[int, int, int]]:
        out: list[list[int]] = []
        for p in self.s1_placements():
            s, e, d = p.src_start, p.src_start + p.size, p.dst
            if out and out[-1][1] == s and out[-1][2] + (out[-1][1] - out[-1][0]) == d:
                out[-1][1] = e
            else:
                out.append([s, e, d])
        return [tuple(x) for x in out]

    def mapping_table(self) -> bytes:
        t = self.triples()
        return struct.pack(">I", len(t)) + b"".join(struct.pack(">3I", *x) for x in t)

    def translate(self, s1_offset: int, size: int = 1) -> int:
        """Output offset of a Stadium 1 read, as the run-time wrapper does it."""
        for s, e, d in self.triples():
            if s <= s1_offset and s1_offset + size <= e:
                return d + (s1_offset - s)
        raise FitError(f"Stadium 1 read 0x{s1_offset:X}+0x{size:X} is not mapped")

    def manifest(self) -> dict:
        h = "0x{:X}".format
        used = sum(p.size for p in self.placements if p.kind != "s1_shared")
        free = sum(e - s for s, e in self.free_after)
        return {
            "rom_size": h(self.rom_size),
            "reclaimed_bytes": self.free_before,
            "placed_bytes": used,
            "s1_bytes": sum(p.size for p in self.placements if p.kind == "s1"),
            "extra_bytes": sum(p.size for p in self.placements if p.kind == "extra"),
            "free_after_bytes": free,
            "largest_free_after": max((e - s for s, e in self.free_after), default=0),
            "boot_rom_s1": h(self.boot_rom_s1),
            "mapping_entries": len(self.triples()),
            "mapping": [[h(s), h(e), h(d)] for s, e, d in self.triples()],
            "placements": [
                {
                    "kind": p.kind,
                    "name": p.name,
                    "src": h(p.src_start) if p.src_start >= 0 else None,
                    "size": p.size,
                    "dst": h(p.dst),
                    "dst_end": h(p.dst_end),
                }
                for p in sorted(self.placements, key=lambda p: p.dst)
            ],
            "free_after": [[h(s), h(e)] for s, e in self.free_after],
        }


# --------------------------------------------------------------------------
# tables
# --------------------------------------------------------------------------
def _int(x) -> int:
    return int(x, 0) if isinstance(x, str) else int(x)


def load_extents(path: str | Path) -> list[Extent]:
    doc = json.loads(Path(path).read_text())
    out = []
    for row in doc["extents"]:
        why = row.get("why", "")
        out.append(
            Extent(
                _int(row["start"]),
                _int(row["end"]),
                "; ".join(why) if isinstance(why, list) else str(why),
            )
        )
    return out


def load_reclaim(path: str | Path, tiers: tuple[str, ...] = ("A",)) -> list[FreeSpan]:
    doc = json.loads(Path(path).read_text())
    out = []
    for row in doc["spans"]:
        if row.get("tier", "A") in tiers:
            out.append(FreeSpan(_int(row["start"]), _int(row["end"]), row.get("what", "")))
    return out


# --------------------------------------------------------------------------
# planning
# --------------------------------------------------------------------------
def _normalise_extents(extents: list[Extent]) -> list[Extent]:
    """Sort and merge overlapping or touching extents."""
    out: list[Extent] = []
    for x in sorted(extents, key=lambda x: (x.start, x.end)):
        if x.start >= x.end:
            raise FitError(f"empty extent at 0x{x.start:X}")
        if out and x.start <= out[-1].end:
            last = out[-1]
            out[-1] = Extent(last.start, max(last.end, x.end), last.why)
        else:
            out.append(x)
    return out


def _normalise_free(spans: list[FreeSpan], rom_size: int) -> list[list[int]]:
    out: list[list[int]] = []
    for s in sorted(spans, key=lambda s: (s.start, s.end)):
        if s.start < 0 or s.end > rom_size or s.start >= s.end:
            raise FitError(f"bad free span 0x{s.start:X}..0x{s.end:X}")
        if out and s.start < out[-1][1]:
            raise FitError(f"free spans overlap at 0x{s.start:X}")
        if out and s.start == out[-1][1]:
            out[-1][1] = s.end
        else:
            out.append([s.start, s.end])
    return out


def _congruent(pos: int, src: int, align: int) -> int:
    """Smallest dst >= pos with dst % align == src % align."""
    want = src % align
    return pos + ((want - pos) % align)


def _best_fit(free: list[list[int]], size: int, src: int, align: int, limit: int) -> int | None:
    """Index of the smallest free span that holds `size` bytes (congruent to
    `src`) ending at or before `limit`; ties go to the lowest offset."""
    best = None
    for i, (s, e) in enumerate(free):
        d = _congruent(s, src, align)
        if d + size <= min(e, limit):
            key = (e - s, s)
            if best is None or key < best[0]:
                best = (key, i)
    return None if best is None else best[1]


def _take(free: list[list[int]], i: int, dst: int, size: int) -> None:
    s, e = free[i]
    pieces = []
    if s < dst:
        pieces.append([s, dst])
    if dst + size < e:
        pieces.append([dst + size, e])
    free[i : i + 1] = pieces


def plan(
    extents: list[Extent],
    free_spans: list[FreeSpan],
    extras: list[tuple[str, int, int]] = (),
    *,
    rom_size: int = ROM_SIZE,
    align: int = 16,
    boot_window: int = BOOT_WINDOW,
    shared: tuple[tuple[int, int], ...] = SHARED,
    boot: tuple[int, int] = BOOT_SEGMENT,
) -> Plan:
    """Place Stadium 1 `extents` and then `extras` ((name, size, align)) into
    `free_spans`. Raises FitError when something does not fit."""
    exts = _normalise_extents(list(extents))
    free = _normalise_free(list(free_spans), rom_size)
    free_before = sum(e - s for s, e in free)
    placements: list[Placement] = []

    # shared spans map to themselves; cut them out of any extent
    todo: list[Extent] = []
    for x in exts:
        pieces = [(x.start, x.end)]
        for ss, se in shared:
            nxt = []
            for a, b in pieces:
                if b <= ss or a >= se:
                    nxt.append((a, b))
                    continue
                placements.append(
                    Placement(
                        "s1_shared",
                        "shared with Stadium 2",
                        max(a, ss),
                        min(b, se) - max(a, ss),
                        max(a, ss),
                    )
                )
                if a < ss:
                    nxt.append((a, ss))
                if b > se:
                    nxt.append((se, b))
            pieces = nxt
        todo += [Extent(a, b, x.why) for a, b in pieces]

    if not any(x.start <= boot[0] and boot[1] <= x.end for x in todo):
        raise FitError("the Stadium 1 extents do not contain the boot segment")

    # the boot segment first (it has the extra window constraint), then the
    # rest, largest first
    order = sorted(todo, key=lambda x: (not (x.start <= boot[0] < x.end), -x.size, x.start))
    for x in order:
        is_boot = x.start <= boot[0] < x.end
        limit = rom_size
        if is_boot:
            # dst(0x1000) + window must stay inside the ROM
            limit = rom_size - boot_window - (boot[0] - x.start) + x.size
            limit = min(limit, rom_size)
        i = _best_fit(free, x.size, x.start, align, limit)
        if i is None:
            raise FitError(
                f"Stadium 1 extent 0x{x.start:X}..0x{x.end:X} (0x{x.size:X} bytes) does not fit; "
                f"largest free span 0x{max((e - s for s, e in free), default=0):X}"
            )
        dst = _congruent(free[i][0], x.start, align)
        _take(free, i, dst, x.size)
        placements.append(Placement("s1", x.why or f"s1 0x{x.start:X}", x.start, x.size, dst))

    for name, size, al in sorted(extras, key=lambda t: (-t[1], t[0])):
        i = _best_fit(free, size, 0, max(al, 1), rom_size)
        if i is None:
            raise FitError(
                f"{name} (0x{size:X} bytes) does not fit; "
                f"largest free span 0x{max((e - s for s, e in free), default=0):X}"
            )
        dst = _congruent(free[i][0], 0, max(al, 1))
        _take(free, i, dst, size)
        placements.append(Placement("extra", name, -1, size, dst))

    p = Plan(
        rom_size,
        placements,
        [tuple(x) for x in free],
        free_before,
        list(free_spans),
        boot,
        boot_window,
    )
    check(p)
    return p


def check(p: Plan) -> None:
    """Independent re-check of a plan: no overlaps, every placement inside a
    reclaimed span, S1 mapping consistent."""
    spans = sorted((s.start, s.end) for s in p.spans)
    placed = sorted((x.dst, x.dst_end, x.name) for x in p.placements if x.kind != "s1_shared")
    for (_a, b, n), (c, _d, m) in zip(placed, placed[1:], strict=False):
        if c < b:
            raise FitError(f"{n} and {m} overlap")
    for a, b, n in placed:
        if not any(s <= a and b <= e for s, e in _merge_touching(spans)):
            raise FitError(f"{n} at 0x{a:X}..0x{b:X} is not inside a reclaimed span")
    for x in p.placements:
        if x.kind.startswith("s1") and (x.dst - x.src_start) % 16:
            raise FitError(f"{x.name}: alignment not preserved")
    t = p.triples()
    for (_s, e, _d), (s2, _e2, _d2) in zip(t, t[1:], strict=False):
        if s2 < e:
            raise FitError("mapping entries overlap")
    if p.boot_rom_s1 + p.boot_window > p.rom_size:
        raise FitError("boot window runs past the end of the ROM")


def _merge_touching(spans):
    out = []
    for s, e in sorted(spans):
        if out and s <= out[-1][1]:
            out[-1][1] = max(out[-1][1], e)
        else:
            out.append([s, e])
    return out


# --------------------------------------------------------------------------
# build integration
# --------------------------------------------------------------------------
def plan_from_tables(
    tables: str | Path,
    extras: list[tuple[str, int, int]] = (),
    tiers: tuple[str, ...] = ("A",),
    rom_size: int = ROM_SIZE,
) -> Plan:
    tables = Path(tables)
    return plan(
        load_extents(tables / "s1_extents.json"),
        load_reclaim(tables / "s2_reclaim.json", tiers),
        extras,
        rom_size=rom_size,
    )


def apply(layout, p: Plan, s1_data: bytes, s2_region: str = "s2") -> None:
    """Write a plan into a builder.layout.Layout whose Stadium 2 image is the
    region `s2_region` at offset 0: carve every reclaimed span out of it,
    copy the Stadium 1 extents and record their mappings under source "s1".
    Extras are left to the caller (``p.extra(name).dst``); their spans are
    carved too, so ``layout.place`` works there."""
    for a, b in _merge_touching(sorted((s.start, s.end) for s in p.spans)):
        layout.carve(s2_region, a, b)
    for x in p.s1_placements():
        if x.kind == "s1_shared":
            layout.add_mapping("s1", x.src_start, x.size, x.dst)
            continue
        layout.place(
            x.dst,
            s1_data[x.src_start : x.src_start + x.size],
            f"s1:0x{x.src_start:X}",
            "s1",
            x.src_start,
        )
        layout.add_mapping("s1", x.src_start, x.size, x.dst)
    for a, b in p.free_after:
        layout.add_free(a, b)
