"""Stadium 1's select-screen art for Stadium 2's games (Who's the best?)."""
from __future__ import annotations

import struct
import unittest

from builder import art_s1, control_block, payload, resident, sprites_select
from tests.support import get_rom


class SelectArt(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.s1 = get_rom("s1_v10").data
        cls.s2 = get_rom("s2").data
        cls.blob = art_s1.build_select_art(cls.s1, cls.s2)

    def test_layout(self):
        b = self.blob
        self.assertEqual(len(b) % 16, 0)
        self.assertGreaterEqual(len(b), art_s1.BLOB_SIZE)
        self.assertEqual(b[art_s1.NAMES_OFFSET:art_s1.NAMES_OFFSET + 4], art_s1.MAGIC)
        self.assertEqual(struct.unpack_from(">I", b, art_s1.NAMES_OFFSET + 4)[0], 12)
        # loaded below the extent table, above Stadium 1's parked image
        self.assertLessEqual(art_s1.S1_ART_RAM + len(b), art_s1.S1_ART_RAM_LIMIT)

    def test_names(self):
        for g in range(12):
            at = art_s1.NAMES_OFFSET + 8 + g * art_s1.NAME_SIZE
            raw = self.blob[at:at + art_s1.NAME_SIZE]
            name = raw.split(b"\0")[0].decode("ascii")
            self.assertTrue(name, g)
            self.assertTrue(set(name) <= art_s1.NAME_CHARS, name)
            self.assertIn(b"\0", raw)

    def test_tiles_share_stadium1_frame(self):
        frame, mask = art_s1.s1_frame(sprites_select.s1_ui_segment(self.s1))
        enc = art_s1.encode_linear(frame)
        tiles = [self.blob[g * art_s1.TILE_BYTES:(g + 1) * art_s1.TILE_BYTES] for g in range(13)]
        n = 0
        for y in range(art_s1.TILE):
            for x in range(art_s1.TILE):
                if mask[y][x]:
                    o = (y * art_s1.TILE + x) * 2
                    n += 1
                    for t in tiles:
                        self.assertEqual(t[o:o + 2], enc[o:o + 2], (y, x))
        self.assertGreater(n, 500)
        self.assertEqual(len(set(tiles)), 13)          # 12 games and the empty panel differ

    def test_deterministic(self):
        self.assertEqual(art_s1.build_select_art(self.s1, self.s2), self.blob)


class PayloadConfig(unittest.TestCase):
    def test_configure_sets_symbols(self):
        _switcher, s1 = resident.build_payloads()
        out = art_s1.configure(s1, 0x1234560, 0x1A190)
        off = lambda n: s1.symbols[n] - control_block.RESIDENT_S1_BASE
        self.assertEqual(art_s1.PAYLOAD_BASE, control_block.RESIDENT_S1_BASE)
        self.assertEqual(struct.unpack_from(">I", out.data, off("s1_cfg_art_rom"))[0], 0x1234560)
        self.assertEqual(struct.unpack_from(">I", out.data, off("s1_cfg_art_size"))[0], 0x1A190)
        self.assertLessEqual(len(out.data), 0x2000)
        with self.assertRaises(art_s1.S1ArtError):
            art_s1.configure(s1, 0x1234561, 0x1A190)


if __name__ == "__main__":
    unittest.main()
