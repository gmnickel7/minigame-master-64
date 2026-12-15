#!/usr/bin/env python3
"""Combine the user's own Pokemon Stadium and Pokemon Stadium 2 ROMs.

    python build.py --stadium1 <rom> --stadium2 <rom> --out out/minigame-master-64.z64

This program contains no game code or assets.  Everything in the output that
is not original to this project is read from the two ROMs you supply.

Default: the release image, 64 MiB.  Stadium 2 is the base (its own offsets);
Stadium 1's needed data is copied into Stadium 2 spans the kept modes never
read (builder/fit.py, tables/s1_extents.json + s2_reclaim.json).  Options:

    --debug          stop with a red screen on any Stadium 1 read outside the
                     extent table (instead of letting it through)
    --dev-96mb       development layout: Stadium 2 whole, then Stadium 1 whole
                     at 0x4000000 (96 MiB); unmapped reads always trap there
    --debug-trigger  development only: also apply tables/debug_trigger_*.json,
                     the command channel of the emulator tests; implies --debug
"""

from __future__ import annotations

import argparse
import json
import struct
import sys
from pathlib import Path

from builder import (
    art_assets,
    art_s1,
    control_block,
    crc,
    fit,
    hooks,
    payload,
    previews,
    quiz,
    rare,
    resident,
    rom,
    s2_payload,
    sprites,
)
from builder.layout import Layout, LayoutError

REPO = Path(__file__).resolve().parent
TABLES = REPO / "tables"

INTERNAL_NAME = "MINIGAME MASTER 64"
S2_SIZE = 0x4000000
S1_SIZE = 0x2000000
RELEASE_SIZE = 0x4000000
DEV_SIZE = 0x6000000
DEV_S1_BASE = 0x4000000
# The resident image (switcher and engine payloads) and the Stadium 1 extent
# table are stored in padding at the very end of the Stadium 2 image; the
# select-page code blob just before them.  All three offsets are fixed by
# hooks (installer / s2_bootstrap / sel_loader).
SWITCHER_ROM = 0x3FF0000
SWITCHER_ROM_LIMIT = 0x4000000
SELECT_CODE_ROM = art_assets.SELECT_CODE_ROM
TAIL_ROM = SELECT_CODE_ROM  # start of the trailing span this build uses
DEBUG_TRIGGER_TABLES = ("debug_trigger_s2.json",)
# Mini-Game Champion's roulette and the hand pick cover all 21 games: the
# select screen's second page (s2_menu_hooks.json) shows ids 12..20.
CHAMPION_GAMES = 21
HAND_PICK_GAMES = 21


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
        "  Use a path outside it, or under out/ (which git ignores)."
    )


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
                if other.rom_offset < hook.rom_offset + 4 * len(
                    hook.expect
                ) and hook.rom_offset < other.rom_offset + 4 * len(other.expect):
                    clash = other
                    break
            if clash is None:
                merged.append(hook)
            elif (clash.rom_offset, clash.expect, clash.replace) != (
                hook.rom_offset,
                hook.expect,
                hook.replace,
            ):
                raise BuildError(f"hooks {clash.name} and {hook.name} ({table.path}) overlap")
    if not merged:
        return None
    return hooks.HookTable(
        key, "+".join(Path(t.path).name for t in tables if t.rom == key), tuple(merged)
    )


def _payloads(s1: rom.Rom, log) -> dict:
    """Compile every blob from this project's sources."""
    switcher, s1_payload = resident.build_payloads()
    s2_blob = s2_payload.configure(
        s2_payload.build(), s1.data, champion_games=CHAMPION_GAMES, hand_pick_games=HAND_PICK_GAMES
    )
    select_code = art_assets.select_page_code()
    return {"switcher": switcher, "s1": s1_payload, "s2": s2_blob, "select": select_code}


def build(
    s1: rom.Rom,
    s2: rom.Rom,
    *,
    layout_kind: str = "release",
    debug: bool = False,
    debug_trigger: bool = False,
    log=print,
) -> tuple[bytes, dict]:
    """Build the output image.  layout_kind: "release" (64 MiB, fitted) or
    "dev-96mb" (Stadium 1 whole at 0x4000000)."""
    if layout_kind not in ("release", "dev-96mb"):
        raise BuildError("unknown layout " + layout_kind)
    dev = layout_kind == "dev-96mb"
    debug = debug or debug_trigger
    blobs = _payloads(s1, log)
    try:
        pv = previews.check_blob(s2.data, blobs["select"])
    except previews.PreviewError as exc:
        raise BuildError("select-screen preview records: %s" % exc) from exc
    log(
        "  preview models for Stadium 1 games: %d records checked against the Stadium 2 models"
        % len(pv)
    )
    try:
        hypno = rare.check(
            s1.data, [(e.start, e.end) for e in fit.load_extents(TABLES / "s1_extents.json")]
        )
    except rare.RareError as exc:
        raise BuildError("rare Hypno: %s" % exc) from exc
    log(
        "  rare Hypno in Snore War: model checked (%d body and %d face animations)"
        % (len(hypno.body), len(hypno.face_frames))
    )
    if not _is_padding(s2.data[TAIL_ROM:SWITCHER_ROM_LIMIT]):
        raise BuildError("the ROM span reserved for the switcher is not padding")

    # Hooks for each source, merged; Stadium 1's go into a copy of its image
    # first, so the fitted copy carries them.
    key_to_source = {s1.known.key: "s1", s2.known.key: "s2"}
    tables = _hook_tables(set(key_to_source), DEBUG_TRIGGER_TABLES if debug_trigger else ())
    symbols: dict[str, int] = {}
    symbols.update(blobs["switcher"].symbols)
    symbols.update({k: v for k, v in blobs["s1"].symbols.items() if k.startswith("s1_")})
    symbols.update({"SWITCHER_ROM": SWITCHER_ROM, "DEV_S1_BASE": DEV_S1_BASE})
    s1_hooked = bytearray(s1.data)
    applied: dict[str, list[str]] = {}
    s1_table = _merge_tables(tables, s1.known.key)
    if s1_table is None:
        raise BuildError("no Stadium 1 hook table")
    applied["s1"] = hooks.apply_table(s1_hooked, s1_table, symbols)
    log(f"  hooks for s1 ({s1_table.path}): {len(applied['s1'])} applied")

    # Menu and select-page art, composed from the user's ROMs.
    assets = art_assets.menu_assets(s2.data) + art_assets.select_page_assets(s1.data, s2.data)
    # Quiz for All's Gen 1 question set: its message file is stored like the
    # menu art; the question archive is read by cartridge address (payload
    # variable s2_quiz_gen1_rom, docs/findings/quiz.md).
    quiz_assets = quiz.gen1_assets(s2.data)
    assets.append(quiz_assets.text)

    size = DEV_SIZE if dev else RELEASE_SIZE
    layout = Layout(size)
    layout.place(0, s2.data, "s2", "s2", 0)
    layout.carve("s2", TAIL_ROM, SWITCHER_ROM_LIMIT)

    # Stadium 2's games in Stadium 1's style for Who's the best? (read by the
    # Stadium 1 payload, not through an archive).
    s1_art = art_s1.build_select_art(s1.data, s2.data, payload.load_overlay("s1"))
    if blobs["s1"].symbols.get("overlay_start") != art_s1.S1_OVL_RAM:
        raise BuildError("Stadium 1 select screen code is not linked where the art blob puts it")

    extras = (
        [(a.name, len(a.data), 16) for a in assets]
        + [(art_s1.ASSET_NAME, len(s1_art), 16)]
        + [(quiz.GEN1_ARCHIVE_NAME, len(quiz_assets.archive), 16)]
    )
    plan = fit.plan_from_tables(TABLES, extras=extras)
    s1_art_rom = plan.extra(art_s1.ASSET_NAME).dst
    blobs["s1"] = art_s1.configure(blobs["s1"], s1_art_rom, len(s1_art))
    quiz_rom = plan.extra(quiz.GEN1_ARCHIVE_NAME).dst
    blobs["s2"] = s2_payload.set_quiz_file(
        blobs["s2"], quiz_rom, quiz_rom + len(quiz_assets.archive)
    )
    if dev:
        # Stadium 1 whole at 0x4000000; the reclaimed spans only take the art.
        layout.place(DEV_S1_BASE, bytes(s1_hooked), "s1", "s1", 0)
        layout.add_mapping("s1", 0, S1_SIZE, DEV_S1_BASE)
        for x in plan.placements:
            if x.kind == "extra":
                layout.carve("s2", x.dst, x.dst_end)
        boot_rom_s1, rom_base_s1 = DEV_S1_BASE + rom.CRC_START, DEV_S1_BASE
    else:
        fit.apply(layout, plan, bytes(s1_hooked))
        boot_rom_s1, rom_base_s1 = plan.boot_rom_s1, 0
    extents = layout.mapping_table("s1")
    extent_count = int.from_bytes(extents[:4], "big")
    if extent_count > control_block.RESIDENT_S1_EXTENTS_MAX:
        raise BuildError("too many Stadium 1 extents for the resident table")
    if not dev and extents != plan.mapping_table():
        raise BuildError("extent table differs from the fit plan")

    # Resident image: switcher (+ control block template and engine records),
    # no-Pak screen, Stadium 1 payload, Stadium 2 payload.
    flags = (control_block.BUILD_DEV_96MB if dev else 0) | (
        control_block.BUILD_DEBUG if debug else 0
    )
    cb = control_block.template(
        boot_rom_s1=boot_rom_s1,
        boot_rom_s2=rom.CRC_START,
        rom_base_s1=rom_base_s1,
        extent_table_rom=int(str(resident.load_config()["extent_rom"]), 0),
        extent_count=extent_count,
        build_flags=flags,
    )
    engines = resident.engine_records({s1.known.key: boot_rom_s1, s2.known.key: rom.CRC_START})
    res = resident.compose(blobs["switcher"], blobs["s1"], cb, engines)
    res_image = bytearray(res.image)
    s2_payload.place_in_resident(res_image, blobs["s2"])
    if (
        res.rom != SWITCHER_ROM
        or res.rom + len(res_image) > res.extent_rom
        or res.extent_rom + len(extents) > min(res.extent_rom_limit, SWITCHER_ROM_LIMIT)
    ):
        raise BuildError("resident image or extent table does not fit in the reserved ROM span")
    layout.place(SELECT_CODE_ROM, blobs["select"], "select_page_code")
    layout.place(res.rom, bytes(res_image), "resident")
    layout.place(res.extent_rom, extents, "s1_extents")

    # Stadium 2 hooks, on the image and on a reference copy.
    expect_s2 = bytearray(s2.data)
    s2_table = _merge_tables(tables, s2.known.key)
    if s2_table is None:
        raise BuildError("no Stadium 2 hook table")
    symbols["SWITCHER_SIZE"] = len(res_image)
    applied["s2"] = hooks.apply_table(layout.image, s2_table, symbols)
    hooks.apply_table(expect_s2, s2_table, symbols)
    log(f"  hooks for s2 ({s2_table.path}): {len(applied['s2'])} applied")

    # Art: stored in reclaimed space, archive entries repointed (in the image
    # and in the reference copy; the directories stay inside Stadium 2's region).
    art = []
    for a in assets:
        dst = plan.extra(a.name).dst
        layout.place(dst, a.data, "art: " + a.name)
        art_assets.install(layout.image, a, dst, wrap=True)
        sprites.repoint_entry(expect_s2, a.archive_rom, a.entry, dst, len(a.data), wrap=True)
        art.append({"name": a.name, "rom": "0x%X" % dst, "size": len(a.data)})
    layout.place(s1_art_rom, s1_art, "art: " + art_s1.ASSET_NAME)
    art.append({"name": art_s1.ASSET_NAME, "rom": "0x%X" % s1_art_rom, "size": len(s1_art)})
    start, end = quiz.install_archive(layout.image, quiz_assets.archive, quiz_rom)
    layout.place(start, quiz_assets.archive, "quiz: " + quiz.GEN1_ARCHIVE_NAME)
    art.append({"name": quiz.GEN1_ARCHIVE_NAME, "rom": "0x%X" % start, "size": end - start})

    rom.set_internal_name(layout.image, INTERNAL_NAME)
    rom.set_internal_name(expect_s2, INTERNAL_NAME)
    crc1, crc2 = crc.write_checksum(layout.image)
    expect_s2[0x10:0x18] = layout.image[0x10:0x18]

    # Self-check: Stadium 2's surviving regions are the hooked original, every
    # Stadium 1 extent holds the hooked original, the tables are where the
    # payloads look for them.
    for r in layout.regions:
        if r.name == "s2":
            layout.add_mapping("s2", r.start, r.end - r.start, r.start)
    layout.verify()
    layout.verify_sources({"s1": bytes(s1_hooked), "s2": bytes(expect_s2)})
    image = bytes(layout.image)
    _self_check(image, s2, size, res, res_image, extents, blobs["select"])

    manifest = {
        "layout": layout_kind,
        "size": len(image),
        "sha1": rom.sha1(image),
        "crc1": "%08X" % crc1,
        "crc2": "%08X" % crc2,
        "internal_name": INTERNAL_NAME,
        "inputs": {"stadium1": s1.sha1, "stadium2": s2.sha1},
        "debug": debug,
        "debug_trigger": debug_trigger,
        "build_flags": flags,
        "payloads": {
            "switcher": {
                "sha1": blobs["switcher"].sha1,
                "rom": "0x%X" % res.rom,
                "size": len(blobs["switcher"].data),
                "ram": "0x%08X" % control_block.SWITCHER_BASE,
            },
            "s1": {
                "sha1": blobs["s1"].sha1,
                "rom": "0x%X"
                % (res.rom + control_block.RESIDENT_S1_BASE - control_block.RESIDENT_BASE),
                "size": len(blobs["s1"].data),
                "ram": "0x%08X" % control_block.RESIDENT_S1_BASE,
            },
            "s2": {
                "sha1": blobs["s2"].sha1,
                "rom": "0x%X"
                % (res.rom + control_block.RESIDENT_S2_BASE - control_block.RESIDENT_BASE),
                "size": len(blobs["s2"].data),
                "ram": "0x%08X" % control_block.RESIDENT_S2_BASE,
                "champion_games": CHAMPION_GAMES,
                "hand_pick_games": HAND_PICK_GAMES,
            },
            "select_page": {
                "sha1": rom.sha1(blobs["select"]),
                "rom": "0x%X" % SELECT_CODE_ROM,
                "size": len(blobs["select"]),
                "ram": "0x807FF000",
            },
        },
        "resident": {
            "rom": "0x%X" % res.rom,
            "size": len(res_image),
            "extent_rom": "0x%X" % res.extent_rom,
            "extent_count": extent_count,
        },
        "boot_rom_s1": "0x%X" % boot_rom_s1,
        "stadium1_base": "0x%X" % DEV_S1_BASE if dev else None,
        "symbols": {name: "0x%08X" % value for name, value in sorted(res.symbols.items())},
        "s2_symbols": {
            name: "0x%08X" % value
            for name, value in sorted(blobs["s2"].symbols.items())
            if name.startswith("s2_")
        },
        "hooks": applied,
        "art": art,
        "fit": plan.manifest() if not dev else None,
        "regions": [
            {"start": "0x%X" % r.start, "end": "0x%X" % r.end, "name": r.name}
            for r in layout.regions
        ],
    }
    return image, manifest


def _self_check(
    image: bytes, s2: rom.Rom, size: int, res, res_image: bytes, extents: bytes, select_code: bytes
) -> None:
    if len(image) != size:
        raise BuildError("output has the wrong size")
    if crc.cic6103_checksum(image) != crc.header_checksum(image):
        raise BuildError("output checksum does not verify")
    header = rom.parse_header(image)
    if header.game_code != "NP3E" or header.name != INTERNAL_NAME:
        raise BuildError("output header is wrong")
    if image[rom.BOOT_START : rom.BOOT_END] != s2.data[rom.BOOT_START : rom.BOOT_END]:
        raise BuildError("boot code changed")
    if image[SWITCHER_ROM : SWITCHER_ROM + len(res_image)] != res_image:
        raise BuildError("resident image is not at the installer's ROM offset")
    if image[res.extent_rom : res.extent_rom + len(extents)] != extents:
        raise BuildError("extent table is not where the switcher reads it")
    if image[SELECT_CODE_ROM : SELECT_CODE_ROM + len(select_code)] != select_code:
        raise BuildError("select-page code is not where its loader reads it")
    if (
        res_image[control_block.RESIDENT_S2_BASE - control_block.RESIDENT_BASE + 0x38 :][:4]
        != s2_payload.S2_PAYLOAD_MARKER
    ):
        raise BuildError("Stadium 2 payload is missing from the resident image")
    # the control block template's extent fields agree with the table
    cb = res_image[
        control_block.TEMPLATE_OFFSET : control_block.TEMPLATE_OFFSET + control_block.SIZE
    ]
    count = struct.unpack_from(">I", extents)[0]
    if count not in struct.unpack_from(">16I", cb):
        raise BuildError("control block template does not carry the extent count")


def build_dev(
    s1: rom.Rom, s2: rom.Rom, log=print, debug_trigger: bool = False
) -> tuple[bytes, dict]:
    """96 MiB development image: Stadium 2 at 0, Stadium 1 at 0x4000000."""
    return build(s1, s2, layout_kind="dev-96mb", debug_trigger=debug_trigger, log=log)


def build_release(
    s1: rom.Rom, s2: rom.Rom, log=print, debug: bool = False, debug_trigger: bool = False
) -> tuple[bytes, dict]:
    """64 MiB release image (fitted)."""
    return build(s1, s2, layout_kind="release", debug=debug, debug_trigger=debug_trigger, log=log)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--stadium1", required=True, help="Pokemon Stadium (USA) v1.0 ROM")
    ap.add_argument("--stadium2", required=True, help="Pokemon Stadium 2 (USA) ROM")
    ap.add_argument("--out", required=True, help="output ROM path (z64 order)")
    ap.add_argument(
        "--dev-96mb",
        action="store_true",
        help="build the 96 MiB development layout instead of the 64 MiB release",
    )
    ap.add_argument(
        "--debug",
        action="store_true",
        help="stop with a red screen on any Stadium 1 read outside the extent table",
    )
    ap.add_argument(
        "--debug-trigger",
        action="store_true",
        help="development only: also apply tables/debug_trigger_*.json so emulator "
        "tests can start engine switches (never for a release)",
    )
    ap.add_argument(
        "--manifest", help="also write a JSON description of the output (offsets and hashes only)"
    )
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
        kind = "dev-96mb" if args.dev_96mb else "release"
        print(
            "Building "
            + ("96 MiB development image" if args.dev_96mb else "64 MiB image")
            + (" (debug)" if args.debug or args.debug_trigger else "")
        )
        image, manifest = build(
            s1, s2, layout_kind=kind, debug=args.debug, debug_trigger=args.debug_trigger
        )
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(image)
        if args.manifest:
            Path(args.manifest).write_text(json.dumps(manifest, indent=2) + "\n")
        print(f"Wrote {out} ({len(image)} bytes)")
        if manifest["fit"]:
            f = manifest["fit"]
            print(
                f"  Stadium 1: {f['s1_bytes']} bytes in {f['mapping_entries']} extents, "
                f"{f['free_after_bytes']} bytes left free"
            )
        print(f"  CRC1 {manifest['crc1']}  CRC2 {manifest['crc2']}")
        for name in ("switcher", "s1", "s2", "select_page"):
            print(f"  {name} payload SHA-1 {manifest['payloads'][name]['sha1']}")
        print(f"  SHA-1 {manifest['sha1']}")
        return 0
    except (
        rom.RomError,
        BuildError,
        LayoutError,
        hooks.HookError,
        payload.PayloadError,
        fit.FitError,
        sprites.SpriteError,
    ) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
