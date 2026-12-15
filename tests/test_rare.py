"""Rare Hypno in Snore War (builder/rare.py, payload/src/s1/s1_rare.c)."""

import json
import struct
import unittest
from pathlib import Path

from builder import fit, hooks, rare
from tests.support import get_rom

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
            self.assertAlmostEqual(hits[seat] / n, 1 / 20, delta=0.003, msg=seat)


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
