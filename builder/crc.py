"""Header checksum for CIC-NUS-6103 cartridges.

The boot code sums the first megabyte after the boot block (ROM 0x1000 to
0x101000) and compares the result with the two words at header 0x10 and 0x14.

Two details differ from the routine found in most public tools:

* 6103 finishes with  crc1 = (t6 ^ t4) + t3  and  crc2 = (t5 ^ t2) + t1
  (6102 and 6105 XOR all three values).
* The comparison inside the loop is "t2 < d", so the equal case takes the same
  path as "t2 > d".  The commonly copied routine tests "t2 > d", which is wrong
  when t2 == d.  Stadium 1 v1.2 hits the equal case and is the test vector.
"""

from __future__ import annotations

import struct

from .rom import CRC_LENGTH, CRC_START

SEED_6103 = 0xA3886759
MASK = 0xFFFFFFFF


def cic6103_checksum(z64: bytes, strict_less: bool = True) -> tuple[int, int]:
    """Return (crc1, crc2).  strict_less=False reproduces the common wrong variant."""
    if len(z64) < CRC_START + CRC_LENGTH:
        raise ValueError("ROM is too small to checksum")
    words = struct.unpack_from(">%dI" % (CRC_LENGTH // 4), z64, CRC_START)
    t1 = t2 = t3 = t4 = t5 = t6 = SEED_6103
    for d in words:
        s = (t6 + d) & MASK
        if s < t6:
            t4 = (t4 + 1) & MASK
        t6 = s
        t3 ^= d
        n = d & 31
        r = ((d << n) | (d >> (32 - n))) & MASK
        t5 = (t5 + r) & MASK
        if (t2 < d) if strict_less else (t2 <= d):
            t2 ^= t6 ^ d
        else:
            t2 ^= r
        t1 = (t1 + (t5 ^ d)) & MASK
    crc1 = ((t6 ^ t4) + t3) & MASK
    crc2 = ((t5 ^ t2) + t1) & MASK
    return crc1, crc2


def header_checksum(z64: bytes) -> tuple[int, int]:
    return struct.unpack_from(">II", z64, 0x10)


def write_checksum(image: bytearray) -> tuple[int, int]:
    crc = cic6103_checksum(image)
    struct.pack_into(">II", image, 0x10, *crc)
    return crc
