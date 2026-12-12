"""Name plates for the Stadium 1 games on the select screen (placeholder; composer to follow)."""
from __future__ import annotations

from . import sprites


def s1_name_plates(s1: bytes, s2: bytes) -> list[bytes]:
    bank = sprites.load_bank(s2, 375)
    s = sprites.parse_bank(bank)[0]
    return [bank[s.offset:s.offset + s.byte_size]] * 9
