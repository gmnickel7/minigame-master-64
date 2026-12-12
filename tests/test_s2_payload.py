"""Stadium 2 payload (payload/src/s2) and its hook table, without an emulator.

The emulator tests are tools/s2_tests.py; these check what can be checked
statically: the payload builds and fits, every hook's original words are in
the user's ROM, every hook jumps to the payload slot whose function it means,
and the build-time configuration lands where the code reads it.
"""

from __future__ import annotations

import shutil
import struct
import unittest
from pathlib import Path

from builder import hooks, payload, rom, s2_payload

from .support import get_rom

REPO = Path(__file__).resolve().parent.parent

# hook name -> payload function its slot must lead to
HOOK_TARGET = {
    "s2_launcher": "s2_launcher_hook",
    "s2_guest_setup": "s2_guest_setup",
    "s2_post_game": "s2_post_game_hook",
    "s2_host_dispatch": "s2_host_dispatch",
    "s2_capture_result": "s2_capture_hook",
    "s2_award_guard": "s2_award_guard",
    "s2_champ_count": "s2_champ_count_hook",
    "s2_champ_record": "s2_champ_record_hook",
    "s2_champ_roulette_step": "s2_champ_step_hook",
    "s2_champ_roulette_test": "s2_champ_roulette_played",
    "s2_champ_com_walk": "s2_champ_com_walk",
    "s2_return_menu": "s2_return_menu_hook",
    "s2_champ_random": "s2_champ_random_hook",
    "s2_quiz_title_1": "s2_quiz_text_hook",
    "s2_quiz_title_2": "s2_quiz_text_hook",
    "s2_quiz_title_3": "s2_quiz_text_hook",
}


def _need_compiler():
    if shutil.which("mips-linux-gnu-gcc") is None or shutil.which("make") is None:
        raise unittest.SkipTest("no MIPS compiler")


class S2PayloadTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _need_compiler()
        cls.blob = s2_payload.build()
        cls.table = hooks.load_table(REPO / "tables" / "s2_hooks.json")

    def slot_target(self, addr: int) -> int:
        """Address a slot of the payload's jump table jumps to."""
        at = addr - s2_payload.S2_PAYLOAD_BASE
        (word,) = struct.unpack_from(">I", self.blob.data, at)
        self.assertEqual(word >> 26, 2, "slot 0x%08X is not a j" % addr)
        return (addr & 0xF0000000) | ((word & 0x03FFFFFF) << 2)

    def test_fits_and_marker(self):
        s2_payload.check(self.blob)
        self.assertLessEqual(self.blob.symbols["payload_end"], s2_payload.S2_PAYLOAD_LIMIT)

    def test_every_hook_reaches_its_function(self):
        seen = set()
        for h in self.table.hooks:
            if h.name not in HOOK_TARGET:
                continue
            seen.add(h.name)
            words = [w for w in h.replace if w != "keep"]
            calls = []
            for w in words:
                if w.startswith(("j ", "jal ")):
                    calls.append(int(w.split()[1], 0))
                elif w != "nop":
                    v = int(w, 0)
                    if v >> 26 in (2, 3):  # raw j / jal word
                        calls.append(0x80000000 | ((v & 0x03FFFFFF) << 2))
            self.assertEqual(len(calls), 1, h.name)
            self.assertEqual(
                self.slot_target(calls[0]), self.blob.symbols[HOOK_TARGET[h.name]], h.name
            )
        self.assertEqual(seen, set(HOOK_TARGET))

    def test_configure_defaults_are_the_original_game(self):
        cfg = s2_payload.configure(self.blob)
        sym = cfg.symbols

        def at(name):
            return sym[name] - s2_payload.S2_PAYLOAD_BASE

        self.assertEqual(cfg.data[at("s2_cfg_champion_games")], 12)
        self.assertEqual(cfg.data[at("s2_cfg_hand_pick_games")], 12)
        self.assertEqual(cfg.data[at("s2_s1_game_names")], 0)
        wide = s2_payload.configure(self.blob, champion_games=21)
        self.assertEqual(wide.data[at("s2_cfg_champion_games")], 21)
        with self.assertRaises(payload.PayloadError):
            s2_payload.configure(self.blob, champion_games=16)
        with self.assertRaises(payload.PayloadError):
            s2_payload.configure(self.blob, hand_pick_games=21)

    def test_names_from_stadium1(self):
        s1 = get_rom("s1_v10")
        names = s2_payload.s1_game_names(rom.to_z64(s1.data))
        self.assertEqual(len(names), 9)
        for n in names:
            self.assertTrue(0 < len(n) < s2_payload.S1_NAME_SIZE)
            self.assertNotIn(b"'S ", n)
        cfg = s2_payload.configure(self.blob, rom.to_z64(s1.data))
        at = cfg.symbols["s2_s1_game_names"] - s2_payload.S2_PAYLOAD_BASE
        for i, n in enumerate(names):
            slot = cfg.data[at + 32 * i : at + 32 * (i + 1)]
            self.assertEqual(slot.rstrip(b"\0"), n)
        with self.assertRaises(payload.PayloadError):
            s2_payload.s1_game_names(bytes(0x800000))


class S2HookTableTests(unittest.TestCase):
    def test_original_words_present(self):
        s2 = get_rom("s2")
        image = bytearray(rom.to_z64(s2.data))
        table = hooks.load_table(REPO / "tables" / "s2_hooks.json")
        names = hooks.apply_table(image, table, {})
        self.assertEqual(len(names), len([h for h in table.hooks if h.enabled]))

    def test_every_hook_says_how_it_was_confirmed(self):
        table = hooks.load_table(REPO / "tables" / "s2_hooks.json")
        for h in table.hooks:
            self.assertTrue(h.confirmed and "NOT YET" not in h.confirmed, h.name)


if __name__ == "__main__":
    unittest.main()
