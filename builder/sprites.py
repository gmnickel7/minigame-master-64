"""Stadium 2 sprite banks and the archives that hold them.

Everything here was worked out from the user's ROM (see docs/findings/ui.md):

File-table archive (the sprite archive is file-table entry 1, ROM 0x1898000):

    0x00  u32 flag, u32 0, u32 total size, u32 entry count
    0x10  entries: u32 offset (relative to the archive start), u32 size, 0, 0

Each sprite-archive entry is a PERS-SZP block.  Decompressed, a bank is

    0x00  u32 count
    0x04  u32 pointer[count]      (0x8FF00000 + offset of the pixel data)
    ...   per sprite: u16 width, u16 height, u16 format, u16 0, then pixels

`format` is (G_IM_FMT << 8) | G_IM_SIZ, e.g. 0x0002 RGBA16, 0x0301 IA8.

Pixel rows are stored the way LoadBlock leaves them in TMEM: on odd rows the
two 32-bit halves of every 64-bit word are exchanged.  For RGBA16 that swaps
pixel pairs (0,1)<->(2,3); for 8-bit formats it swaps groups of four.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass

from . import persszp, yay0

BANK_BASE = 0x8FF00000
FMT_RGBA16 = 0x0002
FMT_RGBA32 = 0x0003
FMT_IA8 = 0x0301

SPRITE_ARCHIVE_ROM = 0x1898000  # Stadium 2 (USA) file-table entry 1


class SpriteError(ValueError):
    pass


@dataclass(frozen=True)
class Sprite:
    width: int
    height: int
    fmt: int
    offset: int  # of the pixel data inside the decompressed bank

    @property
    def byte_size(self) -> int:
        if self.fmt == FMT_RGBA16:
            return self.width * self.height * 2
        if self.fmt == FMT_RGBA32:
            return self.width * self.height * 4
        if self.fmt == FMT_IA8:
            return self.width * self.height
        raise SpriteError("unsupported sprite format 0x%04X" % self.fmt)


# -- archives ---------------------------------------------------------------


def archive_count(rom: bytes, archive: int) -> int:
    return struct.unpack_from(">I", rom, archive + 12)[0]


def archive_entry(rom: bytes, archive: int, index: int) -> tuple[int, int]:
    """(ROM offset, size) of entry `index` of the archive at ROM offset `archive`."""
    if not 0 <= index < archive_count(rom, archive):
        raise SpriteError("archive entry %d out of range" % index)
    off, size = struct.unpack_from(">2I", rom, archive + 16 + 16 * index)
    return archive + off, size


def archive_entry_field(archive: int, index: int) -> int:
    """ROM offset of the 16-byte table entry itself (the thing a repoint rewrites)."""
    return archive + 16 + 16 * index


def repoint_entry(
    image: bytearray, archive: int, index: int, rom_offset: int, size: int, wrap: bool = False
) -> None:
    """Point an archive entry at data stored elsewhere in the ROM.

    The engine adds the entry's offset to the archive base without checking it
    against the archive size, so the data may live anywhere after the archive
    start.  The original data is left untouched.

    wrap=True also allows data before the archive start: the offset is then
    stored modulo 2**32, and the engine's 32-bit addition wraps back to
    `rom_offset` (docs/findings/integration.md has the emulator evidence).
    """
    if rom_offset < archive and not wrap:
        raise SpriteError("replacement data must be placed after the archive start")
    struct.pack_into(
        ">2I", image, archive_entry_field(archive, index), (rom_offset - archive) & 0xFFFFFFFF, size
    )


def load_bank(rom: bytes, index: int, archive: int = SPRITE_ARCHIVE_ROM) -> bytes:
    off, _size = archive_entry(rom, archive, index)
    return persszp.parse(rom, off).decode(rom)


def pack_persszp(raw: bytes) -> bytes:
    """Wrap data the way the sprite archive stores it (PERS-SZP header + Yay0)."""
    body = yay0.encode(raw)
    out = persszp.MAGIC + struct.pack(">4I", 0x18, len(raw), len(raw), 0) + body
    return out + bytes(-len(out) % 16)


# -- banks --------------------------------------------------------------------


def parse_bank(bank: bytes) -> list[Sprite]:
    (count,) = struct.unpack_from(">I", bank, 0)
    if count > 4096:
        raise SpriteError("not a sprite bank")
    out = []
    for ptr in struct.unpack_from(">%dI" % count, bank, 4):
        off = ptr - BANK_BASE
        if not 8 <= off <= len(bank):
            raise SpriteError("sprite pointer 0x%08X outside the bank" % ptr)
        w, h, fmt, _zero = struct.unpack_from(">4H", bank, off - 8)
        out.append(Sprite(w, h, fmt, off))
    return out


def _unswap(row: list, unit: int) -> None:
    """Exchange the halves of each `2*unit`-item group in place (odd rows)."""
    for x in range(0, len(row) - 2 * unit + 1, 2 * unit):
        row[x : x + unit], row[x + unit : x + 2 * unit] = (
            row[x + unit : x + 2 * unit],
            row[x : x + unit],
        )


def decode_rgba16(bank: bytes, sprite: Sprite) -> list[list[int]]:
    """Rows of raw 5-5-5-1 words in display order."""
    if sprite.fmt != FMT_RGBA16:
        raise SpriteError("sprite is not RGBA16")
    w = sprite.width
    rows = []
    for y in range(sprite.height):
        row = list(struct.unpack_from(">%dH" % w, bank, sprite.offset + 2 * y * w))
        if y & 1:
            _unswap(row, 2)
        rows.append(row)
    return rows


def encode_rgba16(rows: list[list[int]]) -> bytes:
    out = bytearray()
    for y, row in enumerate(rows):
        row = list(row)
        if y & 1:
            _unswap(row, 2)
        out += struct.pack(">%dH" % len(row), *row)
    return bytes(out)


def decode_ia8(bank: bytes, sprite: Sprite) -> list[list[tuple[int, int]]]:
    """Rows of (intensity 0..15, alpha 0..15)."""
    if sprite.fmt != FMT_IA8:
        raise SpriteError("sprite is not IA8")
    w = sprite.width
    rows = []
    for y in range(sprite.height):
        row = list(bank[sprite.offset + y * w : sprite.offset + (y + 1) * w])
        if y & 1:
            _unswap(row, 4)
        rows.append([(v >> 4, v & 15) for v in row])
    return rows


def decode_rgba32(bank: bytes, sprite: Sprite) -> list[list[tuple[int, int, int, int]]]:
    if sprite.fmt != FMT_RGBA32:
        raise SpriteError("sprite is not RGBA32")
    w = sprite.width
    rows = []
    for y in range(sprite.height):
        base = sprite.offset + 4 * y * w
        row = [tuple(bank[base + 4 * x : base + 4 * x + 4]) for x in range(w)]
        if y & 1:
            _unswap(row, 1)
        rows.append(row)
    return rows


def encode_rgba32(rows) -> bytes:
    out = bytearray()
    for y, row in enumerate(rows):
        row = list(row)
        if y & 1:
            _unswap(row, 1)
        for px in row:
            out += bytes(px)
    return bytes(out)


def split5551(v: int) -> tuple[int, int, int, int]:
    return (v >> 11) & 31, (v >> 6) & 31, (v >> 1) & 31, v & 1


def join5551(r: int, g: int, b: int, a: int = 1) -> int:
    return (r << 11) | (g << 6) | (b << 1) | (a & 1)


def replace_pixels(bank: bytes, sprite: Sprite, pixels: bytes) -> bytes:
    """A copy of the bank with one sprite's pixel data replaced (same size)."""
    if len(pixels) != sprite.byte_size:
        raise SpriteError("replacement pixels have the wrong size")
    out = bytearray(bank)
    out[sprite.offset : sprite.offset + len(pixels)] = pixels
    return bytes(out)


def build_bank(sprites: list[tuple[int, int, int, bytes]]) -> bytes:
    """A new bank from (width, height, format, pixel bytes) tuples."""
    count = len(sprites)
    head = 4 + 4 * count
    head += -head % 8
    out = bytearray(head)
    struct.pack_into(">I", out, 0, count)
    for i, (w, h, fmt, pixels) in enumerate(sprites):
        out += struct.pack(">4H", w, h, fmt, 0)
        struct.pack_into(">I", out, 4 + 4 * i, BANK_BASE + len(out))
        out += pixels
        out += bytes(-len(out) % 8)
    return bytes(out)
