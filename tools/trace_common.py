"""Shared helpers for the cartridge-read trace campaign (tools/trace_*.py).

The traces record which ROM offsets each game reads while a scenario runs in
the headless emulator harness. Only offsets and lengths are written out; no
game bytes ever leave the emulator.
"""

from __future__ import annotations

import json
import os
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))

from builder.crc import write_checksum  # noqa: E402

FILL_PATTERN = b"FIT64 RECLAIMED "  # 16 bytes, written over spans under test


def load_fill(path, tiers=("A",)):
    """[start, end) spans of a tables/s2_reclaim.json to overwrite in a test ROM."""
    with open(path) as fh:
        doc = json.load(fh)
    return [
        (int(r["start"], 16), int(r["end"], 16))
        for r in doc["spans"]
        if r.get("tier", "A") in tiers
    ]


def fill_hits(extents, fills):
    """Read extents that touch a filled span (should be none)."""
    return [[f"{s:#x}", f"{e:#x}"] for s, e in extents if any(a < e and s < b for a, b in fills)]


def patched_rom(src: str, out: str, patches, fills=()) -> str:
    """Write a scratch copy of `src` with (rom_offset, expected, new) word
    patches and a recomputed header checksum. `expected` may be None.
    `fills` are [start, end) spans overwritten with FILL_PATTERN."""
    with open(src, "rb") as fh:
        rom = bytearray(fh.read())
    for a, b in fills:
        n = b - a
        rom[a:b] = (FILL_PATTERN * (n // 16 + 1))[:n]
    for off, old, new in patches:
        have = struct.unpack_from(">I", rom, off)[0]
        if old is not None and have != old:
            raise SystemExit(f"patch site {off:#x}: expected {old:#010x}, found {have:#010x}")
        struct.pack_into(">I", rom, off, new & 0xFFFFFFFF)
    write_checksum(rom)
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    with open(out, "wb") as f:
        f.write(rom)
    return out


IPL_LOAD = (0x1000, 0x101000)  # power-on boot-segment copy by the IPL3


def merge(intervals):
    """Merge [start, end) pairs."""
    out = []
    for s, e in sorted(intervals):
        if out and s <= out[-1][1]:
            out[-1][1] = max(out[-1][1], e)
        else:
            out.append([s, e])
    return out


def extents_from_log(dma_log, first=0, last=None):
    """DMA log entries -> merged [start, end) cart extents."""
    iv = []
    for fr, cart, _ram, ln, _pc, _ra, _sp in dma_log[first:last]:
        cart &= 0x0FFFFFFF
        if (
            cart == IPL_LOAD[0]
            and IPL_LOAD[1] - IPL_LOAD[0] <= ln <= IPL_LOAD[1] - IPL_LOAD[0] + 8
            and fr <= 1
        ):
            # the boot code's 1 MiB copy of the boot segment at power-on; kept
            # apart so later reads in 0x1000..0x101000 stay visible
            continue
        iv.append((cart, cart + ln))
    return merge(iv)


def save_trace(path, scenario, rom_tag, extents, frames, notes=None, extra=None):
    doc = {
        "scenario": scenario,
        "rom": rom_tag,
        "frames": frames,
        "bytes": sum(e - s for s, e in extents),
        "extents": [[f"{s:#x}", f"{e:#x}"] for s, e in extents],
    }
    if notes:
        doc["notes"] = notes
    if extra:
        doc.update(extra)
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w") as f:
        json.dump(doc, f, indent=1)
    return doc
