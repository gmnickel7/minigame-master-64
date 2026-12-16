"""Rare Hypno in Snore War (builder/rare.py, payload/src/s1/s1_rare.c)."""

import json
import re
import struct
import unittest
from pathlib import Path

from builder import fit, hooks, rare
from tests.support import get_rom

ROOT = Path(__file__).resolve().parent.parent

TABLES = Path(__file__).resolve().parent.parent / "tables"
SNORE_ROM = (0x134680, 0x138F20)  # module 0x864


def roll(count: int) -> int:
    """s1_rare_roll() without forced seats: the seats that are Hypno."""
    mask = 0
    for seat in range(4):
        count ^= count >> 15
        count = count * 0x2C1B3C6D & 0xFFFFFFFF
        count ^= count >> 12
        count = count + 0x9E3779B9 & 0xFFFFFFFF
        if (count >> 8) % rare.CONSTANTS["S1_RARE_ODDS"] == 0:
            mask |= 1 << seat
    return mask


class Constants(unittest.TestCase):
    def test_builder_and_payload_agree(self):
        self.assertEqual(rare.header_constants(), rare.CONSTANTS)

    def test_roll_is_one_in_twenty_per_seat(self):
        n = 200_000
        hits = [0, 0, 0, 0]
        # consecutive counter values, and values one video frame apart
        for k in range(n):
            mask = roll(0x12345678 + k) if k & 1 else roll(k * 1_562_500 & 0xFFFFFFFF)
            for seat in range(4):
                hits[seat] += mask >> seat & 1
        for seat in range(4):
            self.assertAlmostEqual(
                hits[seat] / n, 1 / rare.CONSTANTS["S1_RARE_ODDS"], delta=0.003, msg=seat
            )


class Tables(unittest.TestCase):
    def test_hooks_are_inside_snore_war(self):
        doc = json.loads((TABLES / "s1_hooks.json").read_text())
        mine = [h for h in doc["hooks"] if h["name"].startswith("s1_snore_")]
        self.assertEqual(len(mine), 8)
        for h in mine:
            off = int(h["rom_offset"], 16)
            self.assertTrue(SNORE_ROM[0] <= off < SNORE_ROM[1], h["name"])
            # each replaces one `jal` to an engine function and keeps its delay slot
            self.assertEqual(int(h["expect"][0], 16) >> 26, 3, h["name"])
            self.assertTrue(h["replace"][0].startswith("jal s1_snore_"), h["name"])
            self.assertEqual(h["replace"][1], "keep", h["name"])


class WithRom(unittest.TestCase):
    def setUp(self):
        self.s1 = get_rom("s1_v10").data

    def test_hook_sites_hold_the_expected_words(self):
        table = hooks.load_table(TABLES / "s1_hooks.json")
        for h in table.hooks:
            if h.name.startswith("s1_snore_"):
                got = struct.unpack_from(">%dI" % len(h.expect), self.s1, h.rom_offset)
                self.assertEqual(list(got), list(h.expect), h.name)

    def test_model_is_what_the_payload_expects(self):
        extents = [(e.start, e.end) for e in fit.load_extents(TABLES / "s1_extents.json")]
        m = rare.check(self.s1, extents)
        self.assertEqual((len(m.body), len(m.face_frames)), (10, 11))
        # the stand-ins for "asleep" and "winner" move the hips; the payload pins them
        faint = m.body[rare.CONSTANTS["S1_HYPNO_BODY"][rare.CONSTANTS["SNORE_ASLEEP"]]]
        self.assertGreater(faint.moves[rare.CONSTANTS["S1_HYPNO_ROOT_Z"]], 1)

    def test_drowzee_uses_seven_animations(self):
        # Snore War's own model (id 0xC4): the seven numbers the game uses
        m = rare.model(self.s1, 0xC4)
        self.assertEqual(len(m.body), rare.CONSTANTS["SNORE_ANIMS"])
        self.assertEqual(len(m.face_frames), rare.CONSTANTS["SNORE_ANIMS"])

    def test_check_refuses_a_missing_extent(self):
        with self.assertRaises(rare.RareError):
            rare.check(self.s1, [(0, 0x1000)])


if __name__ == "__main__":
    unittest.main()


class SelectOverride(unittest.TestCase):
    """The select-screen override's two menu hooks and their payload slots."""

    def setUp(self):
        self.hooks = json.loads((ROOT / "tables" / "s2_rare_hooks.json").read_text())["hooks"]

    def test_hooks_point_at_payload_slots(self):
        entry = (ROOT / "payload" / "src" / "s2" / "entry.S").read_text()
        want = {
            "rare_menu_frame": ("0x807F5148", "s2_rare_menu_frame"),
            "rare_menu_exit": ("0x807F5150", "s2_rare_menu_exit"),
        }
        self.assertEqual({h["name"] for h in self.hooks}, set(want))
        for h in self.hooks:
            target, symbol = want[h["name"]]
            self.assertEqual(h["replace"], ["jal " + target])
            # menu fragment: module 0x87E at ROM 0x303970, code up to its relocation table
            self.assertTrue(0x303970 <= int(h["rom_offset"], 16) < 0x303970 + 0x1B9C0)
            slot = re.search(r"j\s+%s\s+/\* \+0x(\w+)" % symbol, entry)
            self.assertIsNotNone(slot, symbol)
            self.assertEqual(0x807F5000 + int(slot.group(1), 16), int(target, 16))

    def test_one_row_per_rare_pokemon(self):
        src = (ROOT / "payload" / "src" / "s2" / "s2_rare.c").read_text()
        rows = re.findall(r'\{(\d+), (\d+), (\d+), "([A-Z]+)", "([A-Z]*)"\}', src)
        # each cheat sits on its own game's square
        self.assertEqual(
            rows,
            [
                ("7", "124", "0", "JYNX", ""),
                ("15", "97", "0", "HYPNO", ""),
                ("2", "212", "0", "SCIZOR", ""),
                ("5", "145", "0", "ZAPDOS", ""),
                ("0", "169", "0", "CROBAT", ""),
                ("4", "202", "0", "WOBBUFFET", ""),
                ("8", "251", "0", "CELEBI", ""),
                ("10", "242", "0", "BLISSEY", ""),
                ("11", "197", "196", "UMBREON", "ESPEON"),
                ("12", "119", "0", "SEAKING", ""),
                ("13", "36", "0", "CLEFABLE", ""),
                ("14", "20", "0", "RATICATE", ""),
                ("16", "26", "101", "RAICHU", "ELECTRODE"),
                ("19", "76", "0", "GOLEM", ""),
                ("20", "28", "0", "SANDSLASH", ""),
            ],
        )
        letters = len(re.findall(r"/\* [A-Z1-4] \*/", src))
        self.assertEqual(letters, 30)  # A-Z and 1-4: every character a line can hold
