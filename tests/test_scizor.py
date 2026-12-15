"""Rare Scizor in Clear Cut Challenge (payload/src/s2/s2_scizor.c), without an
emulator: the hook's original word is in the user's ROM, the hook reaches the
payload function, and the odds the payload ships with are 1 in 20.

The emulator checks are tools/scizor_tests.py.
"""

from __future__ import annotations

import struct
import unittest
from pathlib import Path

from builder import fragment, hooks, rom, s2_payload

from .support import get_rom
from .test_s2_payload import _need_compiler

REPO = Path(__file__).resolve().parent.parent
TABLE = REPO / "tables" / "s2_scizor_hooks.json"
CLEAR_CUT_ROM = 0x2894B0  # module 0x865
SPECIES_READ = 0x5C0C  # lbu v0, 4(t0): the species of a player's record


class ScizorTests(unittest.TestCase):
    def test_hook_word_and_target(self):
        _need_compiler()
        blob = s2_payload.build()
        table = hooks.load_table(TABLE)
        (hook,) = table.hooks
        self.assertEqual(hook.name, "s2_scizor_setup")
        image = bytearray(rom.to_z64(get_rom("s2").data))
        self.assertEqual(hooks.apply_table(image, table, {}), ["s2_scizor_setup"])
        (word,) = [w for w in hook.replace if w != "keep"]
        slot = int(word.split()[1], 0)
        (jump,) = struct.unpack_from(">I", blob.data, slot - s2_payload.S2_PAYLOAD_BASE)
        self.assertEqual(jump >> 26, 2)
        target = (slot & 0xF0000000) | ((jump & 0x03FFFFFF) << 2)
        self.assertEqual(target, blob.symbols["s2_scizor_setup"])

    def test_ships_with_one_in_twenty_and_nothing_forced(self):
        _need_compiler()
        blob = s2_payload.build()

        at = blob.symbols["s2_rare_odds"] - s2_payload.S2_PAYLOAD_BASE
        # one in 20 for each of Jynx, Hypno and Scizor (S2_RARE_* order)
        self.assertEqual(blob.data[at : at + 3], bytes([20, 20, 20]))
        # .bss is not in the blob or is zero there
        at = blob.symbols["s2_rare_force"] - s2_payload.S2_PAYLOAD_BASE
        self.assertTrue(at + 3 > len(blob.data) or blob.data[at : at + 3] == bytes(3))

    def test_game_picks_its_model_from_the_species(self):
        """The game itself turns any species but Scyther and Pinsir into its
        mini-game Scizor model: the code this feature relies on."""
        s2 = rom.to_z64(get_rom("s2").data)
        frag = fragment.parse(s2, CLEAR_CUT_ROM)
        self.assertEqual(frag.tag, 0x865)
        words = struct.unpack_from(">12I", s2, CLEAR_CUT_ROM + SPECIES_READ - 0x10)
        self.assertEqual(words[0], 0x2401007F)  # addiu at, zero, 127 (Pinsir)
        self.assertEqual(words[4], 0x91020004)  # lbu v0, 4(t0)
        self.assertEqual(words[9], 0x2401007B)  # addiu at, zero, 123 (Scyther)
        self.assertEqual(words[11], 0x240C00B3)  # addiu t4, zero, 0xB3 (Scizor model)


if __name__ == "__main__":
    unittest.main()
