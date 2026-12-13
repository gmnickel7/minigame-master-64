"""Stadium 2 message files: read, edit and store a changed copy.

Worked out from the user's ROM (docs/findings/ui.md).  File-table archive 2
(ROM 0x1D70000) has the same directory as the sprite archive (builder/sprites.py).
Each entry is an uncompressed message file:

    u32 count
    u32 offset[count]        from the start of the file
    NUL-terminated strings, one after another, zero padded to 16 bytes

Strings are single-byte text (0xE9 is the accented e of POKeMON) with tags
such as <LINE,14> (line pitch) and <COL1,PUSH,r,g,b,a> ... <COL1,POP>.

The mini-game menu reads its help text from entry 50: the string for help
message m is number 38 + m, and its drop shadow, drawn first, is the same
text at 98 + m behind a <COL1,PUSH,0,0,0,100> tag.

Nothing here edits the original file.  A changed copy is stored in free ROM
space and the archive's directory entry is pointed at it, exactly as for the
sprite bank.  The new strings live in tables/art/help_text.json; they are
this project's own words.
"""

from __future__ import annotations

import json
import struct
from pathlib import Path

from . import sprites

TEXT_ARCHIVE_ROM = 0x1D70000  # Stadium 2 (USA) file-table entry 2
RECIPE = Path(__file__).resolve().parent.parent / "tables" / "art" / "help_text.json"


class TextError(ValueError):
    pass


def parse(data: bytes) -> list[bytes]:
    (count,) = struct.unpack_from(">I", data, 0)
    if not 0 < count < 0x4000 or 4 + 4 * count > len(data):
        raise TextError("not a message file")
    offsets = struct.unpack_from(">%dI" % count, data, 4)
    out = []
    for off in offsets:
        if not 4 + 4 * count <= off < len(data):
            raise TextError("message offset outside the file")
        end = data.index(b"\0", off)
        out.append(data[off:end])
    return out


def serialise(strings: list[bytes]) -> bytes:
    head = 4 + 4 * len(strings)
    body = bytearray()
    offsets = []
    for s in strings:
        if b"\0" in s:
            raise TextError("a message cannot contain a NUL byte")
        offsets.append(head + len(body))
        body += s + b"\0"
    out = (
        struct.pack(">I", len(strings)) + struct.pack(">%dI" % len(strings), *offsets) + bytes(body)
    )
    return out + bytes(-len(out) % 16)


def load(rom: bytes, entry: int, archive: int = TEXT_ARCHIVE_ROM) -> list[bytes]:
    off, size = sprites.archive_entry(rom, archive, entry)
    return parse(rom[off : off + size])


def encode(text: str) -> bytes:
    """Recipe text -> game bytes (Latin-1; the files use 0xE9 for the accented e)."""
    try:
        return text.encode("latin-1")
    except UnicodeEncodeError as exc:
        raise TextError("character outside the game's single-byte text: %r" % text) from exc


def load_recipe(path: Path = RECIPE) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def build_file(rom: bytes, recipe: dict) -> bytes:
    """The changed copy of the message file named by the recipe."""
    archive = int(str(recipe.get("archive_rom", hex(TEXT_ARCHIVE_ROM))), 0)
    strings = load(rom, recipe["entry"], archive)
    if len(strings) != recipe["count"]:
        raise TextError(
            "message file %d has %d strings, the recipe expects %d"
            % (recipe["entry"], len(strings), recipe["count"])
        )
    for item in recipe["messages"]:
        idx = item["index"]
        old = strings[idx]
        if not old.startswith(encode(item["expect_start"])):
            raise TextError(
                "message %d does not start with %r; refusing to replace it"
                % (idx, item["expect_start"])
            )
        if item.get("expect_empty") and old:
            raise TextError("message %d is not empty; refusing to replace it" % idx)
        strings[idx] = encode(item["text"])
    return serialise(strings)


def install(
    image: bytearray, data: bytes, entry: int, rom_offset: int, archive: int = TEXT_ARCHIVE_ROM
) -> None:
    """Store the changed file at `rom_offset` and repoint its directory entry."""
    image[rom_offset : rom_offset + len(data)] = data
    sprites.repoint_entry(image, archive, entry, rom_offset, len(data))
