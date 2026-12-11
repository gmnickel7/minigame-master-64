"""Reader for HAL's PERS-SZP wrapper.

    0x00  "PERS-SZP"
    0x08  header size (0x18 in every archive seen in the supported ROMs)
    0x0C  decompressed size
    0x10  second size field (equal to 0x0C in every archive seen)
    0x14  zero
    0x18  a Yay0 block

The decompressed payload is frequently a FRAGMENT module (see fragment.py).
"""
from __future__ import annotations

import struct
from dataclasses import dataclass

from . import yay0

MAGIC = b"PERS-SZP"


class PersSzpError(ValueError):
    pass


@dataclass(frozen=True)
class PersSzp:
    offset: int
    header_size: int
    size: int            # decompressed size from the wrapper
    size2: int
    yay0_offset: int

    def decode(self, buf: bytes) -> bytes:
        data = yay0.decode(buf, self.yay0_offset)
        if len(data) != self.size:
            raise PersSzpError("size mismatch in PERS-SZP at 0x%X" % self.offset)
        return data

    def packed_size(self, buf: bytes) -> int:
        """Bytes occupied in the ROM: wrapper header plus the Yay0 block."""
        return self.header_size + yay0.compressed_size(buf, self.yay0_offset)


def parse(buf: bytes, offset: int = 0) -> PersSzp:
    if buf[offset:offset + 8] != MAGIC:
        raise PersSzpError("missing PERS-SZP magic at 0x%X" % offset)
    header_size, size, size2 = struct.unpack_from(">3I", buf, offset + 8)
    y = offset + header_size
    if buf[y:y + 4] != yay0.MAGIC:
        raise PersSzpError("PERS-SZP at 0x%X does not wrap a Yay0 block" % offset)
    return PersSzp(offset, header_size, size, size2, y)


def find_all(buf: bytes) -> list[int]:
    out = []
    pos = buf.find(MAGIC)
    while pos >= 0:
        out.append(pos)
        pos = buf.find(MAGIC, pos + 8)
    return out
