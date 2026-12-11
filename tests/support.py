"""Shared helpers: find the user's ROMs without ever bundling them.

Set STADIUM_ROM_DIR to a folder holding the ROMs (any file names, any byte
order).  Tests that need a ROM are skipped when it is not found.
"""
from __future__ import annotations

import os
import unittest
from functools import lru_cache
from pathlib import Path

from builder import rom

ROM_SUFFIXES = {".z64", ".n64", ".v64", ".rom"}


@lru_cache(maxsize=None)
def _scan() -> dict[str, rom.Rom]:
    folder = os.environ.get("STADIUM_ROM_DIR")
    found: dict[str, rom.Rom] = {}
    if not folder or not Path(folder).is_dir():
        return found
    for path in sorted(Path(folder).iterdir()):
        if path.suffix.lower() not in ROM_SUFFIXES or not path.is_file():
            continue
        try:
            loaded = rom.load_rom(path)
        except rom.RomError:
            continue
        if loaded.known is not None:
            found.setdefault(loaded.known.key, loaded)
    return found


def get_rom(key: str) -> rom.Rom:
    roms = _scan()
    if key not in roms:
        raise unittest.SkipTest(
            f"ROM {key} not available (set STADIUM_ROM_DIR to a folder with your ROMs)")
    return roms[key]
