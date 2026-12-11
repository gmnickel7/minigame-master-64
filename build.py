#!/usr/bin/env python3
"""Combine the user's own Pokemon Stadium and Pokemon Stadium 2 ROMs.

    python build.py --stadium1 <rom> --stadium2 <rom> --out out/combined.z64 --dev-96mb

This program contains no game code or assets.  Everything in the output that
is not original to this project is read from the two ROMs you supply.

Current state: only the 96 MiB development layout exists (Stadium 2 whole,
then Stadium 1 whole).  See README.md for what the output can and cannot do.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from builder import control_block, crc, hooks, payload, rom
from builder.layout import Layout, LayoutError

REPO = Path(__file__).resolve().parent
TABLES = REPO / "tables"

INTERNAL_NAME = "POKEMON STADIUM MINI"
S2_SIZE = 0x4000000
S1_SIZE = 0x2000000
DEV_SIZE = 0x6000000
DEV_S1_BASE = 0x4000000
# The switcher is stored in padding at the very end of the Stadium 2 image.
SWITCHER_ROM = 0x3FF0000
SWITCHER_ROM_LIMIT = 0x4000000


class BuildError(Exception):
    pass


def _check_out_path(out: Path) -> None:
    """Never write ROM data into the source tree, except under the ignored out/."""
    resolved = out.resolve()
    try:
        rel = resolved.relative_to(REPO)
    except ValueError:
        return
    if rel.parts and rel.parts[0] == "out":
        return
    raise BuildError(
        f"refusing to write a ROM inside the repository ({rel}).\n"
        "  Use a path outside it, or under out/ (which git ignores).")


def _is_padding(data: bytes) -> bool:
    return data.count(0xFF) == len(data) or data.count(0x00) == len(data)


def _hook_tables(keys: set[str]) -> list[hooks.HookTable]:
    tables = []
    if TABLES.is_dir():
        for path in sorted(TABLES.glob("*hooks*.json")):
            table = hooks.load_table(path)
            if table.rom in keys:
                tables.append(table)
    return tables


def build_dev(s1: rom.Rom, s2: rom.Rom, log=print) -> tuple[bytes, dict]:
    """96 MiB development image: Stadium 2 at 0, Stadium 1 at 0x4000000."""
    payload.build()
    switcher = payload.load("switcher")
    if SWITCHER_ROM + len(switcher.data) > SWITCHER_ROM_LIMIT:
        raise BuildError("switcher does not fit in the reserved ROM span")
    if not _is_padding(s2.data[SWITCHER_ROM:SWITCHER_ROM_LIMIT]):
        raise BuildError("the ROM span reserved for the switcher is not padding")

    layout = Layout(DEV_SIZE)
    layout.place(0, s2.data, "s2", "s2", 0)
    layout.place(DEV_S1_BASE, s1.data, "s1", "s1", 0)
    layout.add_mapping("s1", 0, S1_SIZE, DEV_S1_BASE)

    # Open a hole in Stadium 2's trailing padding for the switcher.
    layout.carve("s2", SWITCHER_ROM, SWITCHER_ROM_LIMIT)
    layout.add_mapping("s2", 0, SWITCHER_ROM, 0)
    blob = bytearray(switcher.data)
    cb = control_block.template(
        boot_rom_s1=DEV_S1_BASE + rom.CRC_START,
        boot_rom_s2=rom.CRC_START,
        rom_base_s1=DEV_S1_BASE,
        build_flags=control_block.BUILD_DEV_96MB)
    off = control_block.TEMPLATE_OFFSET
    if any(blob[off:off + control_block.SIZE]):
        raise BuildError("switcher blob has no empty control block template")
    blob[off:off + control_block.SIZE] = cb
    layout.place(SWITCHER_ROM, bytes(blob), "switcher")

    # Reference copies of the inputs that receive the same patches, so the
    # self-check can prove nothing else changed.
    expect = {"s1": bytearray(s1.data), "s2": bytearray(s2.data)}

    symbols = dict(switcher.symbols)
    symbols.update({
        "SWITCHER_ROM": SWITCHER_ROM,
        "SWITCHER_SIZE": len(blob),
        "DEV_S1_BASE": DEV_S1_BASE,
    })
    applied: dict[str, list[str]] = {}
    key_to_source = {s1.known.key: "s1", s2.known.key: "s2"}
    for table in _hook_tables(set(key_to_source)):
        source = key_to_source[table.rom]
        names = hooks.apply_table(
            layout.image, table, symbols,
            locate=lambda o, n, source=source: layout.locate(source, o, n))
        hooks.apply_table(expect[source], table, symbols)
        applied[Path(table.path).name] = names
        log(f"  hooks from {Path(table.path).name}: {len(names)} applied")
    if not applied:
        log("  no hook tables found: the output boots as plain Stadium 2")

    rom.set_internal_name(layout.image, INTERNAL_NAME)
    rom.set_internal_name(expect["s2"], INTERNAL_NAME)
    crc1, crc2 = crc.write_checksum(layout.image)
    expect["s2"][0x10:0x18] = layout.image[0x10:0x18]

    # Self-check.
    layout.verify()
    layout.verify_sources({k: bytes(v) for k, v in expect.items()})
    image = bytes(layout.image)
    if len(image) != DEV_SIZE:
        raise BuildError("output has the wrong size")
    if crc.cic6103_checksum(image) != crc.header_checksum(image):
        raise BuildError("output checksum does not verify")
    header = rom.parse_header(image)
    if header.game_code != "NP3E" or header.name != INTERNAL_NAME:
        raise BuildError("output header is wrong")
    if image[rom.BOOT_START:rom.BOOT_END] != s2.data[rom.BOOT_START:rom.BOOT_END]:
        raise BuildError("boot code changed")

    manifest = {
        "layout": "dev-96mb",
        "size": len(image),
        "sha1": rom.sha1(image),
        "crc1": "%08X" % crc1,
        "crc2": "%08X" % crc2,
        "internal_name": INTERNAL_NAME,
        "inputs": {"stadium1": s1.sha1, "stadium2": s2.sha1},
        "payloads": {"switcher": {"sha1": switcher.sha1, "rom": "0x%X" % SWITCHER_ROM,
                                  "size": len(blob),
                                  "ram": "0x%08X" % control_block.SWITCHER_BASE}},
        "stadium1_base": "0x%X" % DEV_S1_BASE,
        "hooks": applied,
        "regions": [{"start": "0x%X" % r.start, "end": "0x%X" % r.end, "name": r.name}
                    for r in layout.regions],
    }
    return image, manifest


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--stadium1", required=True, help="Pokemon Stadium (USA) v1.0 ROM")
    ap.add_argument("--stadium2", required=True, help="Pokemon Stadium 2 (USA) ROM")
    ap.add_argument("--out", required=True, help="output ROM path (z64 order)")
    ap.add_argument("--dev-96mb", action="store_true",
                    help="build the 96 MiB development layout (the only one so far)")
    ap.add_argument("--manifest", help="also write a JSON description of the output "
                                       "(offsets and hashes only)")
    args = ap.parse_args(argv)

    try:
        out = Path(args.out)
        _check_out_path(out)
        if args.manifest:
            _check_out_path(Path(args.manifest))
        print("Reading inputs")
        s1 = rom.load_supported(args.stadium1, rom.ACCEPTED_STADIUM1, "Stadium 1")
        s2 = rom.load_supported(args.stadium2, rom.ACCEPTED_STADIUM2, "Stadium 2")
        for r in (s1, s2):
            note = "" if r.source_order == "z64" else f" (converted from {r.source_order} order)"
            print(f"  {r.known.title}: OK{note}")
            if crc.cic6103_checksum(r.data) != crc.header_checksum(r.data):
                raise BuildError(f"{r.path}: header checksum does not verify")
        if not args.dev_96mb:
            raise BuildError(
                "the final 64 MiB layout is not implemented yet.\n"
                "  Pass --dev-96mb to build the 96 MiB development image.")
        print("Building 96 MiB development image")
        image, manifest = build_dev(s1, s2)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(image)
        if args.manifest:
            Path(args.manifest).write_text(json.dumps(manifest, indent=2) + "\n")
        print(f"Wrote {out} ({len(image)} bytes)")
        print(f"  CRC1 {manifest['crc1']}  CRC2 {manifest['crc2']}")
        print(f"  switcher payload SHA-1 {manifest['payloads']['switcher']['sha1']}")
        print(f"  SHA-1 {manifest['sha1']}")
        return 0
    except (rom.RomError, BuildError, LayoutError, hooks.HookError,
            payload.PayloadError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
