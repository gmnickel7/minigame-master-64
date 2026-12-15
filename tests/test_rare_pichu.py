"""Rare Raikou and Zapdos in Pichu's Power Plant (payload/src/s2/s2_pichu.c,
tables/s2_pichu_hooks.json), without an emulator."""

import json
import re
import struct
import unittest
from pathlib import Path

from builder import s2_payload
from tests.support import get_rom

from .test_s2_payload import _need_compiler

ROOT = Path(__file__).resolve().parent.parent
PLANT_ROM = 0x299920  # module 0x866
PLANT_END = 0x2A24E0
SPECIES = (243, 145)  # Raikou, Zapdos
SLOT = {
    "s2_pichu_setup": 0x168,
    "s2_pichu_load": 0x170,
    "s2_pichu_model": 0x178,
    "s2_pichu_anim": 0x180,
    "s2_pichu_frame": 0x188,
    "s2_pichu_run": 0x190,
}
ANIM_START = 0x0C00FC84  # jal 0x8003F210


def be32(data: bytes, off: int) -> int:
    return struct.unpack_from(">I", data, off)[0]


def table(src: str, name: str) -> list[list[int]]:
    body = re.search(r"\b%s\[KINDS\]\[PICHU_ANIMS\] = \{(.*?)\n\};" % name, src, re.S)[1]
    return [[int(x) for x in row.split(",")] for row in re.findall(r"\{([\d, ]+)\}", body)]


class Hooks(unittest.TestCase):
    def setUp(self):
        self.hooks = json.loads((ROOT / "tables" / "s2_pichu_hooks.json").read_text())["hooks"]
        self.rom = get_rom("s2").data

    def test_hooks_point_at_payload_slots(self):
        entry = (ROOT / "payload" / "src" / "s2" / "entry.S").read_text()
        seen = set()
        for h in self.hooks:
            symbol = re.sub(r"_\d+$", "", h["name"])
            seen.add(symbol)
            slot = SLOT[symbol]
            self.assertEqual(h["replace"], ["jal 0x%08X" % (0x807F5000 + slot)], h["name"])
            self.assertRegex(entry, r"j\s+%s\s+/\* \+0x%X " % (symbol, slot))
        self.assertEqual(seen, set(SLOT))

    def test_hooked_words_are_the_games_calls(self):
        for h in self.hooks:
            if "rom_offset" in h:
                off = int(h["rom_offset"], 16)
                self.assertTrue(PLANT_ROM <= off < PLANT_END and off % 4 == 0, h["name"])
                self.assertEqual(be32(self.rom, off), int(h["expect"][0], 16), h["name"])

    def test_every_animation_start_of_the_game_is_hooked(self):
        """A start that is not hooked would leave a rare Pokemon unturned."""
        calls = {off for off in range(PLANT_ROM, PLANT_END, 4) if be32(self.rom, off) == ANIM_START}
        hooked = {
            int(h["rom_offset"], 16) for h in self.hooks if h["name"].startswith("s2_pichu_anim_")
        }
        self.assertEqual(len(hooked), 24)
        self.assertEqual(hooked, calls)


class Files(unittest.TestCase):
    """What s2_pichu.c expects of the two Pokemon's model and animation files."""

    def setUp(self):
        self.rom = get_rom("s2").data
        self.src = (ROOT / "payload" / "src" / "s2" / "s2_pichu.c").read_text()

    def member(self, archive_rom: int, index: int) -> tuple[int, int]:
        self.assertGreater(be32(self.rom, archive_rom + 0xC), index)
        off, size = struct.unpack_from(">II", self.rom, archive_rom + 0x10 + 16 * index)
        return archive_rom + off, size

    def test_species(self):
        listed = re.search(r"s2_pichu_species\[KINDS\] = \{([\d, ]+)\}", self.src)[1]
        self.assertEqual(tuple(int(x) for x in listed.split(",")), SPECIES)

    def test_every_animation_stays_inside_its_file(self):
        body = table(self.src, "s2_pichu_body")
        first = table(self.src, "s2_pichu_first")
        frames = [
            int(x)
            for x in re.search(r"pichu_frames\[\w+\] = \{([\d, ]+)\}", self.src)[1].split(",")
        ]
        kinds = [
            int(x) for x in re.search(r"pichu_type\[\w+\] = \{([\d, ]+)\}", self.src)[1].split(",")
        ]
        self.assertEqual((len(frames), len(kinds)), (12, 12))
        for k, species in enumerate(SPECIES):
            base, _ = self.member(0x2D7D000, species)  # file archive 7: body animations
            count = be32(self.rom, base + 0xC)
            self.assertEqual(count, 6)
            total = 0
            for f in range(count):
                total += (struct.unpack_from(">II", self.rom, base + 0x10 + 16 * f)[1] + 15) & ~15
            self.assertLessEqual(total, 6 * 0x8000)
            for a in range(12):
                f = body[k][a]
                self.assertLess(f, count)
                off, _ = struct.unpack_from(">II", self.rom, base + 0x10 + 16 * f)
                header = base + off + be32(self.rom, base + off)
                _, length = struct.unpack_from(">H8xH", self.rom, header)
                if kinds[a] == 1:
                    self.assertEqual(first[k][a], 0, "a repeating one plays its whole file")
                else:
                    self.assertLessEqual(first[k][a] + frames[a], length, (species, a))
            model, _ = self.member(0x27ED000, species)  # file archive 6: species models
            self.assertEqual(self.rom[model : model + 8], b"PERS-SZP")
            self.assertLessEqual(be32(self.rom, model + 0x10), 0x18000)  # MODEL_MAX

    def test_names_are_the_approved_ones_and_fit(self):
        names = re.findall(r'"([A-Z]+)"', re.search(r"s2_pichu_name\[.*?\n\};", self.src, re.S)[0])
        self.assertEqual(
            names,
            [
                "HAIKOU",
                "RAIKOOL",
                "RAIKOUGAR",
                "RAIKUDOS",
                "ZAPDOZE",
                "ZAPDOJO",
                "KAZAPDOS",
                "ZAPDASH",
            ],
        )
        for name in names:
            self.assertLessEqual(len(name), 9)


class Odds(unittest.TestCase):
    def test_ships_with_one_in_fifty_split_evenly(self):
        _need_compiler()
        blob = s2_payload.build()
        at = blob.symbols["s2_rare_odds"] - s2_payload.S2_PAYLOAD_BASE
        # Jynx, Hypno, Scizor, then Raikou's entry rolls for both; Zapdos has none of its own
        self.assertEqual(blob.data[at : at + 5], bytes([20, 20, 20, 50, 0]))
        at = blob.symbols["s2_pichu_zapdos_in"] - s2_payload.S2_PAYLOAD_BASE
        self.assertEqual(blob.data[at], 2)


if __name__ == "__main__":
    unittest.main()
