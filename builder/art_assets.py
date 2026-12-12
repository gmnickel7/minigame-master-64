"""The menu assets the builder adds to the output ROM, in one place.

Two Stadium 2 archive entries get a changed copy:

* sprite archive (ROM 0x1898000) entry 424: the top-menu label bank with the
  two new labels (builder/art.py);
* message archive (ROM 0x1D70000) entry 50: the help text (builder/art_text.py).

The originals are not edited.  Each copy is stored in free space of the
output image and the 8-byte directory entry (offset from the archive start,
size) is rewritten.  Use it like this, with any allocator that returns an
offset in the output image at or after the archive start:

    for asset in art_assets.menu_assets(s2_bytes):
        where = allocate(len(asset.data), asset.name)      # 16-byte aligned
        art_assets.install(image, asset, where)

`s2_bytes` is the unmodified Stadium 2 ROM in z64 order.  `image` is the
output ROM with Stadium 2 at offset 0 (if Stadium 2 is placed elsewhere, pass
`base`).  Both entries were read back by the game from a relocated copy in
the emulator (docs/findings/ui.md).
"""

from __future__ import annotations

from dataclasses import dataclass

from . import art, art_text, payload, sprites, sprites_select


@dataclass(frozen=True)
class Asset:
    name: str
    archive_rom: int  # ROM offset of the archive in Stadium 2
    entry: int  # directory index
    data: bytes  # what to store (already padded to 16 bytes)


def menu_assets(s2: bytes) -> list[Asset]:
    labels = art.build_menu_art(s2)
    recipe = art_text.load_recipe()
    text = art_text.build_file(s2, recipe)
    return [
        Asset(
            "s2 sprite bank %d (menu labels)" % labels.bank_index,
            sprites.SPRITE_ARCHIVE_ROM,
            labels.bank_index,
            labels.packed,
        ),
        Asset(
            "s2 message file %d (menu help)" % recipe["entry"],
            art_text.TEXT_ARCHIVE_ROM,
            recipe["entry"],
            text,
        ),
    ]


def install(
    image: bytearray, asset: Asset, rom_offset: int, base: int = 0, wrap: bool = False
) -> None:
    """Store `asset` at `rom_offset` of the output image and repoint its
    directory entry.  `base` is where Stadium 2's ROM offset 0 sits in the
    image.  The engine computes archive start + offset, so the data must not
    be placed before the archive."""
    if rom_offset % 16:
        raise sprites.SpriteError("menu assets must be 16-byte aligned")
    image[rom_offset : rom_offset + len(asset.data)] = asset.data
    sprites.repoint_entry(
        image, base + asset.archive_rom, asset.entry, rom_offset, len(asset.data), wrap=wrap
    )


# -- select screen with all 21 games -------------------------------------------

NAME_BANKS = (395, 400, 396, 405, 374, 408, 383, 411, 417, 375, 403, 388)  # per Stadium 2 game
# Stadium 1 game k's name plate is sprite 1 of the name bank of Stadium 2 game
# NAME_HOST[k] (payload/src/s2menu/selpage.c: name_bank[k - 12], sprite 1).
NAME_HOST = (0, 1, 2, 3, 4, 5, 6, 7, 8)
SELECT_CODE_ROM = 0x3FEE000  # fixed: the loader hook in s2_menu_hooks.json reads it from here
SELECT_CODE_SIZE = 0x1000


def _name_bank_with(s2: bytes, bank_index: int, extra: bytes) -> bytes:
    bank = sprites.load_bank(s2, bank_index)
    sps = sprites.parse_bank(bank)
    if len(sps) != 1 or (sps[0].width, sps[0].height, sps[0].fmt) != (240, 17, sprites.FMT_IA8):
        raise sprites.SpriteError("name bank %d is not one 240x17 IA8 plate" % bank_index)
    s = sps[0]
    raw = sprites.build_bank(
        [
            (s.width, s.height, s.fmt, bank[s.offset : s.offset + s.byte_size]),
            (240, 17, sprites.FMT_IA8, extra),
        ]
    )
    return sprites.pack_persszp(raw)


def select_page_assets(s1: bytes, s2: bytes, names=None) -> list[Asset]:
    """Bank 370 with the Stadium 1 icons and the nine name banks with a second plate.

    `names(s1, s2)` returns nine 240x17 IA8 plates (raw sprite bytes) for
    launcher ids 12..20; the default is builder.art_names.s1_name_plates."""
    icons = sprites_select.build_icon_bank(s1, s2)
    out = [
        Asset(
            "s2 sprite bank 370 (select icons + Stadium 1)",
            sprites.SPRITE_ARCHIVE_ROM,
            sprites_select.ICON_BANK,
            icons.packed,
        )
    ]
    if names is None:
        from . import art_names

        names = art_names.s1_name_plates
    plates = names(s1, s2)
    for game, host in enumerate(NAME_HOST):
        bank = NAME_BANKS[host]
        out.append(
            Asset(
                "s2 sprite bank %d (name plate + Stadium 1 game %d)" % (bank, 12 + game),
                sprites.SPRITE_ARCHIVE_ROM,
                bank,
                _name_bank_with(s2, bank, plates[game]),
            )
        )
    return out


def select_page_code() -> bytes:
    """The select-page code blob, zero-padded to SELECT_CODE_SIZE.  Store it at
    SELECT_CODE_ROM of the output image (Stadium 2 at offset 0)."""
    _make_select_code()
    code = payload.load("s2menu")
    blob = code.data
    end = code.symbols.get("payload_end", 0)
    if len(blob) > SELECT_CODE_SIZE or not 0x807FF000 < end <= 0x807FF000 + SELECT_CODE_SIZE:
        raise sprites.SpriteError("select-page code and data exceed their 4 KiB region")
    return blob + bytes(SELECT_CODE_SIZE - len(blob))


def _make_select_code() -> None:
    import os
    import shutil
    import subprocess

    if payload.PREBUILT:
        return
    cross = os.environ.get("CROSS", "mips-linux-gnu-")
    target = payload.BUILD_DIR / "s2menu.bin"
    if shutil.which(cross + "gcc") is None:
        if target.exists():
            return
        raise payload.PayloadError("select-page code not built and no MIPS compiler found")
    proc = subprocess.run(
        [
            "make",
            "-C",
            str(payload.PAYLOAD_DIR),
            "CROSS=" + cross,
            "engine",
            "NAME=s2menu",
            "BASE=0x807FF000",
            "SYMS=../tables/s2_usa_symbols.ld",
        ],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        raise payload.PayloadError("select-page code build failed:\n" + proc.stdout + proc.stderr)
