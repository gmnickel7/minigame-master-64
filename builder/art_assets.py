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

from . import art, art_text, sprites


@dataclass(frozen=True)
class Asset:
    name: str
    archive_rom: int     # ROM offset of the archive in Stadium 2
    entry: int           # directory index
    data: bytes          # what to store (already padded to 16 bytes)


def menu_assets(s2: bytes) -> list[Asset]:
    labels = art.build_menu_art(s2)
    recipe = art_text.load_recipe()
    text = art_text.build_file(s2, recipe)
    return [
        Asset("s2 sprite bank %d (menu labels)" % labels.bank_index,
              sprites.SPRITE_ARCHIVE_ROM, labels.bank_index, labels.packed),
        Asset("s2 message file %d (menu help)" % recipe["entry"],
              art_text.TEXT_ARCHIVE_ROM, recipe["entry"], text),
    ]


def install(image: bytearray, asset: Asset, rom_offset: int, base: int = 0) -> None:
    """Store `asset` at `rom_offset` of the output image and repoint its
    directory entry.  `base` is where Stadium 2's ROM offset 0 sits in the
    image.  The engine computes archive start + offset, so the data must not
    be placed before the archive."""
    if rom_offset % 16:
        raise sprites.SpriteError("menu assets must be 16-byte aligned")
    image[rom_offset:rom_offset + len(asset.data)] = asset.data
    sprites.repoint_entry(image, base + asset.archive_rom, asset.entry, rom_offset, len(asset.data))
