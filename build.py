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

from builder import control_block, crc, hooks, payload, resident, rom
from builder.layout import Layout, LayoutError

REPO = Path(__file__).resolve().parent
TABLES = REPO / "tables"

INTERNAL_NAME = "MINIGAME MASTER 64"
S2_SIZE = 0x4000000
S1_SIZE = 0x2000000
DEV_SIZE = 0x6000000
DEV_S1_BASE = 0x4000000
# The resident image (switcher and engine payloads) and the Stadium 1 extent
# table are stored in padding at the very end of the Stadium 2 image.
SWITCHER_ROM = 0x3FF0000
SWITCHER_ROM_LIMIT = 0x4000000
DEBUG_TRIGGER_TABLES = ("debug_trigger_s2.json",)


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


def _hook_tables(keys: set[str], extra: tuple[str, ...] = ()) -> list[hooks.HookTable]:
    tables = []
    if TABLES.is_dir():
        paths = sorted(TABLES.glob("*hooks*.json")) + [TABLES / name for name in extra]
        for path in paths:
            table = hooks.load_table(path)
            if table.rom in keys:
                tables.append(table)
    return tables


def _merge_tables(tables: list[hooks.HookTable], key: str) -> hooks.HookTable | None:
    """One table with every hook for ROM `key`.

    Two tables may carry the very same patch (same place, same expected and
    replacement words); it is applied once.  Anything else that overlaps is an
    error, so two tables can never fight over a word."""
    merged: list[hooks.Hook] = []
    for table in tables:
        if table.rom != key:
            continue
        for hook in table.hooks:
            if not hook.enabled:
                continue
            clash = None
            for other in merged:
                if other.rom_offset < hook.rom_offset + 4 * len(hook.expect) and \
                        hook.rom_offset < other.rom_offset + 4 * len(other.expect):
                    clash = other
                    break
            if clash is None:
                merged.append(hook)
            elif (clash.rom_offset, clash.expect, clash.replace) != \
                    (hook.rom_offset, hook.expect, hook.replace):
                raise BuildError(f"hooks {clash.name} and {hook.name} ({table.path}) overlap")
    if not merged:
        return None
    return hooks.HookTable(key, "+".join(Path(t.path).name for t in tables if t.rom == key),
                           tuple(merged))


def build_dev(s1: rom.Rom, s2: rom.Rom, log=print, debug_trigger: bool = False
              ) -> tuple[bytes, dict]:
    """96 MiB development image: Stadium 2 at 0, Stadium 1 at 0x4000000."""
    switcher, s1_payload = resident.build_payloads()
    if not _is_padding(s2.data[SWITCHER_ROM:SWITCHER_ROM_LIMIT]):
        raise BuildError("the ROM span reserved for the switcher is not padding")

    layout = Layout(DEV_SIZE)
    layout.place(0, s2.data, "s2", "s2", 0)
    layout.place(DEV_S1_BASE, s1.data, "s1", "s1", 0)
    layout.add_mapping("s1", 0, S1_SIZE, DEV_S1_BASE)

    # Open a hole in Stadium 2's trailing padding for the resident image.
    layout.carve("s2", SWITCHER_ROM, SWITCHER_ROM_LIMIT)
    layout.add_mapping("s2", 0, SWITCHER_ROM, 0)

    # Where Stadium 1's cartridge data is in this ROM: {s1_start, s1_end,
    # new_start} triples, read by the switcher into RESIDENT_S1_EXTENTS.
    extents = layout.mapping_table("s1")       # count word, then the triples
    extent_count = int.from_bytes(extents[:4], "big")
    if extent_count > control_block.RESIDENT_S1_EXTENTS_MAX:
        raise BuildError("too many Stadium 1 extents for the resident table")

    flags = control_block.BUILD_DEV_96MB | (control_block.BUILD_DEBUG if debug_trigger else 0)
    cb = control_block.template(
        boot_rom_s1=DEV_S1_BASE + rom.CRC_START,
        boot_rom_s2=rom.CRC_START,
        rom_base_s1=DEV_S1_BASE,
        extent_table_rom=int(str(resident.load_config()["extent_rom"]), 0),
        extent_count=extent_count,
        build_flags=flags)
    engines = resident.engine_records({s1.known.key: DEV_S1_BASE + rom.CRC_START,
                                       s2.known.key: rom.CRC_START})
    res = resident.compose(switcher, s1_payload, cb, engines)
    if res.rom != SWITCHER_ROM or res.rom + len(res.image) > res.extent_rom \
            or res.extent_rom + len(extents) > min(res.extent_rom_limit, SWITCHER_ROM_LIMIT):
        raise BuildError("resident image or extent table does not fit in the reserved ROM span")
    layout.place(res.rom, res.image, "resident")
    layout.place(res.extent_rom, extents, "s1_extents")

    # Reference copies of the inputs that receive the same patches, so the
    # self-check can prove nothing else changed.
    expect = {"s1": bytearray(s1.data), "s2": bytearray(s2.data)}

    symbols = dict(res.symbols)
    symbols.update({
        "SWITCHER_ROM": SWITCHER_ROM,
        "SWITCHER_SIZE": len(res.image),
        "DEV_S1_BASE": DEV_S1_BASE,
    })
    applied: dict[str, list[str]] = {}
    key_to_source = {s1.known.key: "s1", s2.known.key: "s2"}
    tables = _hook_tables(set(key_to_source), DEBUG_TRIGGER_TABLES if debug_trigger else ())
    for key, source in key_to_source.items():
        table = _merge_tables(tables, key)
        if table is None:
            continue
        names = hooks.apply_table(
            layout.image, table, symbols,
            locate=lambda o, n, source=source: layout.locate(source, o, n))
        hooks.apply_table(expect[source], table, symbols)
        applied[source] = names
        log(f"  hooks for {source} ({table.path}): {len(names)} applied")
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
        "debug_trigger": debug_trigger,
        "payloads": {
            "switcher": {"sha1": switcher.sha1, "rom": "0x%X" % res.rom,
                         "size": len(switcher.data),
                         "ram": "0x%08X" % control_block.SWITCHER_BASE},
            "s1": {"sha1": s1_payload.sha1,
                   "rom": "0x%X" % (res.rom + control_block.RESIDENT_S1_BASE
                                    - control_block.RESIDENT_BASE),
                   "size": len(s1_payload.data),
                   "ram": "0x%08X" % control_block.RESIDENT_S1_BASE},
        },
        "resident": {"rom": "0x%X" % res.rom, "size": len(res.image),
                     "extent_rom": "0x%X" % res.extent_rom, "extent_count": extent_count},
        "symbols": {name: "0x%08X" % value for name, value in sorted(res.symbols.items())},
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
    ap.add_argument("--debug-trigger", action="store_true",
                    help="development only: also apply tables/debug_trigger_*.json so emulator "
                         "tests can start engine switches (never for a release)")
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
        image, manifest = build_dev(s1, s2, debug_trigger=args.debug_trigger)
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
