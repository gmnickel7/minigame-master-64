"""Select-screen preview records (builder/previews.py; needs the Stadium 2 ROM)."""

import struct
import unittest

from builder import art_assets, previews
from tests.support import get_rom

MENU_ROM = 0x303970
MENU_RECORDS = 0x19BAC  # 14 records of the menu fragment (Stadium 2 games)

# launcher id -> species shown (Stadium 1 games, docs/findings/ui.md)
S1_SPECIES = {
    12: (129,),
    13: (35,),
    14: (19,),
    15: (96,),
    16: (25,),
    17: (108,),
    18: (23,),
    19: (14, 11),
    20: (27,),
}


class PreviewRecords(unittest.TestCase):
    def setUp(self):
        self.s2 = get_rom("s2").data

    def menu_record(self, i):
        off = MENU_ROM + MENU_RECORDS + previews.RECORD * i
        return previews.Record.parse(self.s2[off : off + previews.RECORD])

    def test_model_headers(self):
        # Counts read in the emulator from the engine's own header (probe_hdr).
        for species, body, face in (
            (129, 6, 5),
            (35, 7, 8),
            (19, 6, 5),
            (96, 6, 3),
            (25, 13, 14),
            (108, 8, 4),
            (23, 6, 7),
            (14, 6, 4),
            (11, 6, 5),
            (27, 7, 8),
            (42, 7, 6),
            (172, 11, 12),
        ):
            m = previews.model(self.s2, species)
            self.assertEqual((m.body_count, m.face_count), (body, face), species)
            self.assertEqual(len(m.body_sizes), body)

    def test_checker_accepts_the_games_own_records(self):
        """The rules hold for all 14 records the menu ships with."""
        for i in range(14):
            rec = self.menu_record(i)
            previews.check(self.s2, rec)
            # the menu's blink (slot 9) is always a short face track
            self.assertLessEqual(self._face_len(rec.species, rec.face[4]), 13)

    def _face_len(self, species, index):
        from builder import persszp, sprites

        off, _ = sprites.archive_entry(self.s2, previews.MODEL_ARCHIVE, species)
        data = persszp.parse(self.s2, off).decode(self.s2)
        w = struct.unpack_from(">2I", data, 0x2C)
        lo = w[1] & 0xFFFF
        hdr = ((w[0] & 0xFFFF) << 16) + (lo - 0x10000 if lo & 0x8000 else lo) - previews.MODEL_BASE
        tab = struct.unpack_from(">I", data, hdr + 16)[0] - previews.MODEL_BASE
        ptr = struct.unpack_from(">I", data, tab + 4 * index)[0] - previews.MODEL_BASE
        return struct.unpack_from(">H", data, ptr + 10)[0]

    def test_checker_refuses_bad_indices(self):
        rec = self.menu_record(0)  # Golbat: 7 body, 6 face animations
        bad = [
            rec.__class__(rec.species, (0, 2, 7, 0, 3), rec.face, rec.scale, rec.rot, rec.pos),
            rec.__class__(rec.species, rec.body, (-1, 4, -1, -1, 6), rec.scale, rec.rot, rec.pos),
            rec.__class__(rec.species, (0, -2, 0, 0, 3), rec.face, rec.scale, rec.rot, rec.pos),
            rec.__class__(rec.species, (-1, 2, 6, 0, 3), rec.face, rec.scale, rec.rot, rec.pos),
            rec.__class__(252, rec.body, rec.face, rec.scale, rec.rot, rec.pos),
        ]
        for r in bad:
            with self.assertRaises(previews.PreviewError):
                previews.check(self.s2, r)

    def test_blob_records(self):
        try:
            blob = art_assets.select_page_code()
        except Exception as exc:  # no MIPS compiler and nothing built
            self.skipTest(str(exc))
        recs = previews.check_blob(self.s2, blob)
        shown = {}
        for (game, _alt), rec in sorted(recs.items()):
            shown.setdefault(game, ())
            shown[game] += (rec.species,)
            # shrunk into the band above the grid like the copied Stadium 2 records
            self.assertAlmostEqual(rec.pos[1], -40 * 0.55 + 30, places=4)
            self.assertEqual(rec.pos[2], 100.0)
        self.assertEqual(shown, S1_SPECIES)
        # Stadium 2 entries are left for sel_init to fill (zero in the image)
        self.assertEqual(blob[previews.OFF_PREVIEW : previews.OFF_PREVIEW + 96], bytes(96))


if __name__ == "__main__":
    unittest.main()
