"""Rare Jynx in Streaming Stampede (payload/src/s2/s2_jynx.c, tables/s2_jynx_hooks.json)."""

import json
import re
import struct
import unittest
from pathlib import Path

from builder import control_block
from tests.support import get_rom

ROOT = Path(__file__).resolve().parent.parent
STAMPEDE_ROM = 0x2CD3B0  # module 0x869
STAMPEDE_CODE = 0xF920  # up to its relocation table
JYNX = 124
SLOT = {"s2_jynx_load": 0x130, "s2_jynx_model": 0x138, "s2_jynx_portrait": 0x140}


def be32(data: bytes, off: int) -> int:
    return struct.unpack_from(">I", data, off)[0]


class Hooks(unittest.TestCase):
    def setUp(self):
        self.hooks = json.loads((ROOT / "tables" / "s2_jynx_hooks.json").read_text())["hooks"]

    def test_hooks_point_at_payload_slots(self):
        entry = (ROOT / "payload" / "src" / "s2" / "entry.S").read_text()
        self.assertEqual(len(self.hooks), 9)
        for h in self.hooks:
            symbol = re.sub(r"_\d$", "", h["name"])
            slot = SLOT[symbol]
            self.assertEqual(h["replace"], ["jal 0x%08X" % (0x807F5000 + slot)], h["name"])
            self.assertRegex(entry, r"j\s+%s\s+/\* \+0x%X " % (symbol, slot))
            off = int(h["rom_offset"], 16) - STAMPEDE_ROM
            self.assertTrue(0 <= off < STAMPEDE_CODE and off % 4 == 0, h["name"])

    def test_hooked_words_are_the_games_calls(self):
        rom = get_rom("s2").data
        for h in self.hooks:
            self.assertEqual(
                be32(rom, int(h["rom_offset"], 16)), int(h["expect"][0], 16), h["name"]
            )


class Files(unittest.TestCase):
    """What s2_jynx.c expects of Jynx's model and animation files."""

    def setUp(self):
        self.rom = get_rom("s2").data
        self.src = (ROOT / "payload" / "src" / "s2" / "s2_jynx.c").read_text()

    def member(self, archive_rom: int, index: int) -> tuple[int, int]:
        self.assertGreater(be32(self.rom, archive_rom + 0xC), index)
        off, size = struct.unpack_from(">II", self.rom, archive_rom + 0x10 + 16 * index)
        return archive_rom + off, size

    def test_chosen_animations_exist_and_the_first_loops(self):
        listed = re.search(r"s2_jynx_anim_file\[\w+\] = \{([\d, ]+)\}", self.src)[1]
        files = [int(x) for x in listed.split(",")]
        self.assertEqual(len(files), 4)
        base, _ = self.member(0x2D7D000, JYNX)  # file archive 7: body animations
        count = be32(self.rom, base + 0xC)
        total = 0
        for n, f in enumerate(files):
            self.assertLess(f, count)
            off, size = struct.unpack_from(">II", self.rom, base + 0x10 + 16 * f)
            header = base + off + be32(self.rom, base + off)
            kind, frames = struct.unpack_from(">H8xH", self.rom, header)
            self.assertGreater(frames, 1)
            if n == 0:
                self.assertEqual(kind, 1, "the waiting animation must be a looping one")
        for f in set(files):
            total += (struct.unpack_from(">II", self.rom, base + 0x10 + 16 * f)[1] + 15) & ~15
        # model (unpacked size in its PERS-SZP header) + animations + names fit the arena
        model, _ = self.member(0x27ED000, JYNX)  # file archive 6: species models
        self.assertEqual(self.rom[model : model + 8], b"PERS-SZP")
        unpacked = be32(self.rom, model + 0x10)
        arena = control_block.RARE_ARENA_END - control_block.RARE_ARENA - 0x10
        self.assertLessEqual(unpacked + total + 0x100, arena)

    def test_names_fit_the_screen(self):
        listed = re.search(r"s2_jynx_name\[4\]\[\w+\] = \{([^}]+)\}", self.src)[1]
        names = re.findall(r'"([A-Z]+)"', listed)
        self.assertEqual(len(names), 4)
        for name in names:
            self.assertLessEqual(len(name), 8)  # the game's own names: 8 capitals at most


class Arena(unittest.TestCase):
    def test_arena_is_clear_of_the_parked_image_and_the_tables(self):
        text = (ROOT / "payload" / "include" / "control_block.h").read_text()
        for name in ("PARK_LIMIT", "RARE_ARENA", "RARE_ARENA_END"):
            self.assertRegex(text, r"#define %s\s+0x%08X\b" % (name, getattr(control_block, name)))
        self.assertLessEqual(control_block.PARK_LIMIT, control_block.RARE_ARENA)
        self.assertLessEqual(control_block.RARE_ARENA_END, control_block.RESIDENT_S1_EXTENTS)
        s1 = (ROOT / "payload" / "src" / "s1" / "s1.h").read_text()
        grid_end = int(re.search(r"#define S1_GRID_RAM_END\s+(0x[0-9A-Fa-f]+)", s1)[1], 16)
        self.assertLessEqual(grid_end, control_block.RARE_ARENA)


if __name__ == "__main__":
    unittest.main()
