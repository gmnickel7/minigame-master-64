"""ROM loading: byte-order detection, normalisation to z64, hashing, header access.

Nothing in this file contains game data. The registry below holds only hashes,
sizes and names so the builder can tell the user which dump it was given.
"""

from __future__ import annotations

import hashlib
import struct
from dataclasses import dataclass
from pathlib import Path

Z64_MAGIC = bytes.fromhex("80371240")  # big-endian, the native cartridge order
V64_MAGIC = bytes.fromhex("37804012")  # byte-swapped (pairs swapped)
N64_MAGIC = bytes.fromhex("40123780")  # little-endian (words reversed)

HEADER_SIZE = 0x40
BOOT_START = 0x40  # IPL3 boot code
BOOT_END = 0x1000
CRC_START = 0x1000  # range covered by the header checksum
CRC_LENGTH = 0x100000


class RomError(Exception):
    """A problem with an input ROM that the user can act on."""


@dataclass(frozen=True)
class KnownRom:
    key: str  # short id used by the builder: "s1_v10", "s1_v12", "s2"
    title: str  # human readable
    sha1: str
    md5: str
    size: int
    game_code: str  # 4 chars at 0x3B
    revision: int  # byte at 0x3F
    crc1: int
    crc2: int


KNOWN_ROMS = {
    r.sha1: r
    for r in (
        KnownRom(
            "s1_v10",
            "Pokemon Stadium (USA) v1.0",
            "ed7bef5a306f88c0a6e96b15e71fee2ef32058f3",
            "ed1378bc12115f71209a77844965ba50",
            0x2000000,
            "NPOE",
            0,
            0x90F5D9B3,
            0x9D0EDCF0,
        ),
        KnownRom(
            "s1_v12",
            "Pokemon Stadium (USA) v1.2 (Rev 2)",
            "0d3b1d740c6ee6da6923550bf24ad827262fd8c0",
            "6dc6820cef755fc1253d06df45c9bd2a",
            0x2000000,
            "NPOE",
            2,
            0x9C8FB2FA,
            0x9B84A09B,
        ),
        KnownRom(
            "s2",
            "Pokemon Stadium 2 (USA)",
            "d8343e69a7dc63b869cf6361d87cde64444281d3",
            "1561c75d11cedf356a8ddb1a4a5f9d5d",
            0x4000000,
            "NP3E",
            0,
            0x03571182,
            0x892FD06D,
        ),
    )
}

# Which registry keys the builder currently accepts for each input slot.
ACCEPTED_STADIUM1 = ("s1_v10",)
ACCEPTED_STADIUM2 = ("s2",)


def detect_byte_order(data: bytes) -> str:
    """Return 'z64', 'v64' or 'n64' from the first four bytes (never the file name)."""
    magic = bytes(data[:4])
    if magic == Z64_MAGIC:
        return "z64"
    if magic == V64_MAGIC:
        return "v64"
    if magic == N64_MAGIC:
        return "n64"
    raise RomError(
        "not an N64 ROM: first bytes are %s, expected 80371240 (z64), "
        "37804012 (v64) or 40123780 (n64)" % magic.hex()
    )


def to_z64(data: bytes) -> bytes:
    """Return the ROM in big-endian (z64) order regardless of how it was dumped."""
    order = detect_byte_order(data)
    if order == "z64":
        return bytes(data)
    if order == "v64":
        if len(data) % 2:
            raise RomError("byte-swapped ROM has an odd length")
        out = bytearray(len(data))
        out[0::2] = data[1::2]
        out[1::2] = data[0::2]
        return bytes(out)
    if len(data) % 4:
        raise RomError("little-endian ROM length is not a multiple of 4")
    out = bytearray(len(data))
    out[0::4] = data[3::4]
    out[1::4] = data[2::4]
    out[2::4] = data[1::4]
    out[3::4] = data[0::4]
    return bytes(out)


def from_z64(data: bytes, order: str) -> bytes:
    """Convert z64 data to another byte order (used by tests)."""
    if order == "z64":
        return bytes(data)
    out = bytearray(len(data))
    if order == "v64":
        out[0::2] = data[1::2]
        out[1::2] = data[0::2]
    elif order == "n64":
        out[0::4] = data[3::4]
        out[1::4] = data[2::4]
        out[2::4] = data[1::4]
        out[3::4] = data[0::4]
    else:
        raise ValueError(order)
    return bytes(out)


@dataclass(frozen=True)
class Header:
    pi_config: int
    clock_rate: int
    entry_point: int
    libultra_version: int  # word at 0x0C; low byte is the revision letter
    crc1: int
    crc2: int
    name: str
    game_code: str
    revision: int

    @property
    def libultra_letter(self) -> str:
        return chr(self.libultra_version & 0xFF)


def parse_header(z64: bytes) -> Header:
    if len(z64) < HEADER_SIZE:
        raise RomError("file is too small to hold an N64 header")
    pi, clock, entry, ver, crc1, crc2 = struct.unpack_from(">6I", z64, 0)
    name = z64[0x20:0x34].decode("ascii", "replace").rstrip(" \0")
    code = z64[0x3B:0x3F].decode("ascii", "replace")
    return Header(pi, clock, entry, ver, crc1, crc2, name, code, z64[0x3F])


def set_internal_name(image: bytearray, name: str) -> None:
    raw = name.encode("ascii")
    if len(raw) > 20:
        raise ValueError("internal name is limited to 20 characters")
    image[0x20:0x34] = raw.ljust(20, b" ")


def sha1(data: bytes) -> str:
    return hashlib.sha1(data).hexdigest()


def md5(data: bytes) -> str:
    return hashlib.md5(data).hexdigest()


@dataclass(frozen=True)
class Rom:
    path: str
    source_order: str
    data: bytes  # always z64 order
    sha1: str
    known: KnownRom | None

    @property
    def header(self) -> Header:
        return parse_header(self.data)


def load_rom(path: str | Path) -> Rom:
    p = Path(path)
    try:
        raw = p.read_bytes()
    except OSError as exc:
        raise RomError(f"cannot read {p}: {exc.strerror}") from exc
    try:
        order = detect_byte_order(raw)
        data = to_z64(raw)
    except RomError as exc:
        raise RomError(f"{p.name}: {exc}") from exc
    digest = sha1(data)
    return Rom(str(p), order, data, digest, KNOWN_ROMS.get(digest))


def load_supported(path: str | Path, accepted: tuple[str, ...], slot: str) -> Rom:
    """Load a ROM and insist that it is one of the accepted dumps for this slot."""
    rom = load_rom(path)
    wanted = [r for r in KNOWN_ROMS.values() if r.key in accepted]
    if rom.known is None:
        lines = [
            f"{Path(path).name}: this is not a supported {slot} ROM.",
            f"  SHA-1 of the file (in z64 order): {rom.sha1}",
            f"  header: name={rom.header.name!r} code={rom.header.game_code} "
            f"revision={rom.header.revision} size={len(rom.data)}",
            "  Supported:",
        ]
        lines += [f"    {r.title}: SHA-1 {r.sha1}" for r in wanted]
        lines.append("  Unknown or modified dumps are never patched.")
        raise RomError("\n".join(lines))
    if rom.known.key not in accepted:
        lines = [
            f"{Path(path).name}: this is {rom.known.title}, which is not accepted "
            f"as the {slot} input.",
            "  Supported:",
        ]
        lines += [f"    {r.title}: SHA-1 {r.sha1}" for r in wanted]
        raise RomError("\n".join(lines))
    return rom
