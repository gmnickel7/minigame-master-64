"""Output image layout: who owns which bytes, with overlap detection.

The layout tracks three things:

* regions: named, non-overlapping spans of the output that something was
  deliberately written to (or reserved);
* a free pool: spans the builder is allowed to allocate from (for example
  Stadium 2 spans that have been shown to be unused);
* a mapping table from "source ROM offset" to "output offset" for data that
  was moved, which the run-time payload uses to redirect cartridge reads.
"""

from __future__ import annotations

import bisect
import struct
from dataclasses import dataclass


class LayoutError(Exception):
    pass


@dataclass(frozen=True)
class Region:
    start: int
    end: int  # exclusive
    name: str
    source: str = ""  # e.g. "s1" when the bytes came from an input ROM
    source_offset: int = -1

    @property
    def size(self) -> int:
        return self.end - self.start


@dataclass(frozen=True)
class Mapping:
    source: str
    src_start: int
    src_end: int  # exclusive
    dst_start: int

    def translate(self, offset: int) -> int:
        return self.dst_start + (offset - self.src_start)


def _align(value: int, align: int) -> int:
    return (value + align - 1) & ~(align - 1)


class Layout:
    def __init__(self, size: int, fill: int = 0xFF):
        self.size = size
        self.image = bytearray([fill]) * size
        self._regions: list[Region] = []  # sorted by start
        self._starts: list[int] = []
        self._free: list[tuple[int, int]] = []  # sorted, disjoint
        self._mappings: list[Mapping] = []

    # -- regions -----------------------------------------------------------
    @property
    def regions(self) -> tuple[Region, ...]:
        return tuple(self._regions)

    def overlapping(self, start: int, end: int) -> Region | None:
        i = bisect.bisect_right(self._starts, start)
        if i and self._regions[i - 1].end > start:
            return self._regions[i - 1]
        if i < len(self._regions) and self._regions[i].start < end:
            return self._regions[i]
        return None

    def reserve(
        self, start: int, size: int, name: str, source: str = "", source_offset: int = -1
    ) -> Region:
        end = start + size
        if size <= 0:
            raise LayoutError(f"{name}: empty region")
        if start < 0 or end > self.size:
            raise LayoutError(
                f"{name}: 0x{start:X}..0x{end:X} is outside the 0x{self.size:X}-byte image"
            )
        clash = self.overlapping(start, end)
        if clash is not None:
            raise LayoutError(
                f"{name}: 0x{start:X}..0x{end:X} overlaps {clash.name} "
                f"(0x{clash.start:X}..0x{clash.end:X})"
            )
        region = Region(start, end, name, source, source_offset)
        i = bisect.bisect_left(self._starts, start)
        self._regions.insert(i, region)
        self._starts.insert(i, start)
        self._remove_free(start, end)
        return region

    def place(
        self, start: int, data: bytes, name: str, source: str = "", source_offset: int = -1
    ) -> Region:
        region = self.reserve(start, len(data), name, source, source_offset)
        self.image[start : region.end] = data
        return region

    def release(self, name: str) -> None:
        """Forget a region so its bytes can be re-used (the bytes are left as they are)."""
        for i, region in enumerate(self._regions):
            if region.name == name:
                del self._regions[i]
                del self._starts[i]
                return
        raise LayoutError(f"no region named {name}")

    def carve(self, name: str, start: int, end: int) -> None:
        """Remove [start, end) from an existing region, splitting it if needed.

        Used to open holes in the base ROM's region where its bytes may be
        overwritten.  The carved span is not added to the free pool; call
        add_free for that.
        """
        for i, region in enumerate(self._regions):
            if region.name == name and region.start <= start and end <= region.end:
                del self._regions[i]
                del self._starts[i]
                pieces = []
                if region.start < start:
                    pieces.append(
                        Region(region.start, start, name, region.source, region.source_offset)
                    )
                if end < region.end:
                    off = region.source_offset
                    if off >= 0:
                        off += end - region.start
                    pieces.append(Region(end, region.end, name, region.source, off))
                for piece in pieces:
                    j = bisect.bisect_left(self._starts, piece.start)
                    self._regions.insert(j, piece)
                    self._starts.insert(j, piece.start)
                return
        raise LayoutError(f"0x{start:X}..0x{end:X} is not inside a region named {name}")

    # -- free pool ---------------------------------------------------------
    @property
    def free_spans(self) -> tuple[tuple[int, int], ...]:
        return tuple(self._free)

    def add_free(self, start: int, end: int) -> None:
        if start >= end:
            return
        clash = self.overlapping(start, end)
        if clash is not None:
            raise LayoutError(f"cannot free 0x{start:X}..0x{end:X}: owned by {clash.name}")
        spans = self._free + [(start, end)]
        spans.sort()
        merged: list[tuple[int, int]] = []
        for s, e in spans:
            if merged and s <= merged[-1][1]:
                merged[-1] = (merged[-1][0], max(merged[-1][1], e))
            else:
                merged.append((s, e))
        self._free = merged

    def _remove_free(self, start: int, end: int) -> None:
        out = []
        for s, e in self._free:
            if e <= start or s >= end:
                out.append((s, e))
                continue
            if s < start:
                out.append((s, start))
            if e > end:
                out.append((end, e))
        self._free = out

    def free_bytes(self) -> int:
        return sum(e - s for s, e in self._free)

    def alloc(
        self, data: bytes, name: str, align: int = 16, source: str = "", source_offset: int = -1
    ) -> Region:
        """First-fit allocation from the free pool (deterministic)."""
        size = len(data)
        for s, e in self._free:
            start = _align(s, align)
            if start + size <= e:
                return self.place(start, data, name, source, source_offset)
        raise LayoutError(
            f"{name}: no free span holds 0x{size:X} bytes "
            f"(0x{self.free_bytes():X} bytes free in {len(self._free)} spans)"
        )

    # -- source mappings ---------------------------------------------------
    def add_mapping(self, source: str, src_start: int, size: int, dst_start: int) -> Mapping:
        m = Mapping(source, src_start, src_start + size, dst_start)
        for other in self._mappings:
            if (
                other.source == source
                and other.src_start < m.src_end
                and m.src_start < other.src_end
            ):
                raise LayoutError(
                    f"{source}: source span 0x{m.src_start:X}..0x{m.src_end:X} is mapped twice"
                )
        self._mappings.append(m)
        return m

    def mappings(self, source: str) -> list[Mapping]:
        return sorted((m for m in self._mappings if m.source == source), key=lambda m: m.src_start)

    def copy_extent(
        self,
        source: str,
        rom: bytes,
        src_start: int,
        size: int,
        name: str | None = None,
        align: int = 16,
    ) -> Mapping:
        """Allocate space for rom[src_start:src_start+size] and record the mapping."""
        name = name or f"{source}:0x{src_start:X}"
        region = self.alloc(rom[src_start : src_start + size], name, align, source, src_start)
        return self.add_mapping(source, src_start, size, region.start)

    def locate(self, source: str, offset: int, size: int = 1) -> int:
        """Output offset of `size` bytes at a source ROM offset, or raise."""
        for m in self._mappings:
            if m.source == source and m.src_start <= offset and offset + size <= m.src_end:
                return m.translate(offset)
        raise LayoutError(f"{source}: offset 0x{offset:X} (+0x{size:X}) is not in the output")

    def mapping_table(self, source: str) -> bytes:
        """Binary table for the payload: count, then (src_start, src_end, dst_start) triples.

        Sorted by src_start so the payload can binary-search it.  Adjacent
        entries with the same displacement are merged.
        """
        merged: list[list[int]] = []
        for m in self.mappings(source):
            if (
                merged
                and merged[-1][1] == m.src_start
                and merged[-1][2] + (merged[-1][1] - merged[-1][0]) == m.dst_start
            ):
                merged[-1][1] = m.src_end
            else:
                merged.append([m.src_start, m.src_end, m.dst_start])
        out = bytearray(struct.pack(">I", len(merged)))
        for entry in merged:
            out += struct.pack(">3I", *entry)
        return bytes(out)

    # -- checks ------------------------------------------------------------
    def verify(self) -> None:
        prev: Region | None = None
        for region in self._regions:
            if region.start < 0 or region.end > self.size or region.start >= region.end:
                raise LayoutError(f"{region.name}: bad bounds")
            if prev is not None and region.start < prev.end:
                raise LayoutError(f"{region.name} overlaps {prev.name}")
            prev = region
        for m in self._mappings:
            clash = self.overlapping(m.dst_start, m.dst_start + (m.src_end - m.src_start))
            if clash is None or not (
                clash.start <= m.dst_start and m.dst_start + (m.src_end - m.src_start) <= clash.end
            ):
                raise LayoutError(
                    f"{m.source}: mapping for 0x{m.src_start:X} does not sit inside one region"
                )

    def verify_sources(self, roms: dict[str, bytes]) -> None:
        """Check that every mapped span still holds the source bytes.

        Hooks legitimately change a few words, so callers pass the already
        hooked source images.
        """
        for m in self._mappings:
            src = roms.get(m.source)
            if src is None:
                continue
            size = m.src_end - m.src_start
            if self.image[m.dst_start : m.dst_start + size] != src[m.src_start : m.src_end]:
                raise LayoutError(
                    f"{m.source}: bytes for 0x{m.src_start:X}..0x{m.src_end:X} "
                    f"did not land at 0x{m.dst_start:X}"
                )

    def describe(self) -> str:
        lines = []
        for r in self._regions:
            src = f"  <- {r.source}+0x{r.source_offset:X}" if r.source else ""
            lines.append(f"0x{r.start:07X}..0x{r.end:07X}  {r.size:>9}  {r.name}{src}")
        return "\n".join(lines)
