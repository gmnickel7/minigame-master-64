"""Menu art, help text and menu hook table (needs the Stadium 2 ROM)."""
import json
import struct
import unittest
from pathlib import Path

from builder import art, art_assets, art_text, fragment, hooks, persszp, sprites
from tests.support import get_rom

TABLES = Path(__file__).resolve().parent.parent / "tables"
MENU_ROM = 0x303970
MENU_LINK = 0x87E00000


class SpriteBank(unittest.TestCase):
    def setUp(self):
        self.s2 = get_rom("s2").data

    def test_label_bank_layout(self):
        bank = sprites.load_bank(self.s2, 424)
        table = sprites.parse_bank(bank)
        self.assertEqual(len(table), 9)
        for idx in (0, 4, 5, 6):
            self.assertEqual((table[idx].width, table[idx].height, table[idx].fmt),
                             (124, 51, sprites.FMT_RGBA16))

    def test_pixel_roundtrip(self):
        bank = sprites.load_bank(self.s2, 424)
        for sp in sprites.parse_bank(bank):
            rows = sprites.decode_rgba16(bank, sp)
            self.assertEqual(sprites.encode_rgba16(rows),
                             bank[sp.offset:sp.offset + sp.byte_size])

    def test_pack_roundtrip(self):
        bank = sprites.load_bank(self.s2, 424)
        packed = sprites.pack_persszp(bank)
        self.assertEqual(persszp.parse(packed, 0).decode(packed), bank)

    def test_repoint(self):
        image = bytearray(self.s2[:0x1899B00]) + bytearray(0x100)
        sprites.repoint_entry(image, sprites.SPRITE_ARCHIVE_ROM, 424, 0x1899B00, 0x40)
        self.assertEqual(sprites.archive_entry(image, sprites.SPRITE_ARCHIVE_ROM, 424),
                         (0x1899B00, 0x40))
        with self.assertRaises(sprites.SpriteError):
            sprites.repoint_entry(image, sprites.SPRITE_ARCHIVE_ROM, 424, 0x1000, 0x40)


class Labels(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.s2 = get_rom("s2").data
        cls.recipe = art.load_recipe()
        cls.art = art.build_menu_art(cls.s2)

    def test_only_the_two_quiz_labels_change(self):
        old = sprites.load_bank(self.s2, 424)
        new = self.art.bank
        self.assertEqual(len(old), len(new))
        table = sprites.parse_bank(old)
        self.assertEqual(sprites.parse_bank(new), table)
        replaced = {lab["replaces_sprite"] for lab in self.recipe["labels"]}
        self.assertEqual(replaced, {0, 4})
        for idx, sp in enumerate(table):
            same = old[sp.offset:sp.offset + sp.byte_size] == new[sp.offset:sp.offset + sp.byte_size]
            self.assertEqual(same, idx not in replaced, "sprite %d" % idx)

    def test_frame_and_right_side_untouched(self):
        old = sprites.load_bank(self.s2, 424)
        table = sprites.parse_bank(old)
        for lab in self.recipe["labels"]:
            before = sprites.decode_rgba16(old, table[lab["replaces_sprite"]])
            after = self.art.labels[lab["name"]]
            x0, y0, x1, y1 = lab["area"]
            for y in range(51):
                for x in range(124):
                    if not (x0 <= x < x1 and y0 <= y < y1):
                        self.assertEqual(before[y][x], after[y][x])
            self.assertTrue(all(v & 1 for row in after[y0:y1] for v in row[x0:x1]))

    def test_lettering_is_present_and_inside_the_text_area(self):
        for lab in self.recipe["labels"]:
            rows = self.art.labels[lab["name"]]
            bright = [(x, y) for y, row in enumerate(rows) for x, v in enumerate(row)
                      if min(sprites.split5551(v)[:3]) >= 24 and 3 < x < 118 and 3 < y < 47]
            self.assertGreater(len(bright), 250)
            self.assertLessEqual(max(x for x, _ in bright), lab["max_right"])

    def test_every_character_has_a_source(self):
        glyphs = art.build_glyphs(self.s2, self.recipe)[0]
        for lab in self.recipe["labels"]:
            for ch in "".join(lab["lines"]).replace(" ", ""):
                self.assertIn(ch, glyphs)
        lifted = {c for c, g in glyphs.items() if g.source.startswith("bank 424")}
        self.assertTrue(set("MINGAERHO") <= lifted)
        self.assertEqual({c for c in "MINIGAMEMASTERWHO'STHEBEST?" if c not in lifted},
                         set("STBW?'"))

    def test_deterministic(self):
        self.assertEqual(art.build_menu_art(self.s2).packed, self.art.packed)

    def test_packed_bank_decodes(self):
        packed = self.art.packed
        self.assertEqual(len(packed) % 16, 0)
        self.assertEqual(persszp.parse(packed, 0).decode(packed), self.art.bank)


class HelpText(unittest.TestCase):
    def setUp(self):
        self.s2 = get_rom("s2").data

    def test_roundtrip(self):
        off, size = sprites.archive_entry(self.s2, art_text.TEXT_ARCHIVE_ROM, 50)
        data = self.s2[off:off + size]
        self.assertEqual(art_text.serialise(art_text.parse(data)), data)

    def test_recipe(self):
        recipe = art_text.load_recipe()
        old = art_text.load(self.s2, recipe["entry"])
        new = art_text.parse(art_text.build_file(self.s2, recipe))
        self.assertEqual(len(old), len(new))
        changed = {i for i, (a, b) in enumerate(zip(old, new)) if a != b}
        self.assertEqual(changed, {m["index"] for m in recipe["messages"]})
        for m in recipe["messages"]:
            body = m["text"].split("<LINE,14>")[-1]
            lines = body.split("\n")
            self.assertLessEqual(len(lines), 4)
            self.assertLessEqual(max(len(line) for line in lines), 34)
        # a message and its shadow carry the same words
        for a, b in ((38, 98), (40, 100), (41, 101)):
            self.assertTrue(new[b].endswith(new[a]))

    def test_refuses_unknown_text(self):
        recipe = art_text.load_recipe()
        recipe["messages"][0]["expect_start"] = "something else"
        with self.assertRaises(art_text.TextError):
            art_text.build_file(self.s2, recipe)


class Assets(unittest.TestCase):
    def test_install(self):
        s2 = get_rom("s2").data
        image = bytearray(s2)
        where = 0x3FEE000
        for asset in art_assets.menu_assets(s2):
            self.assertEqual(len(asset.data) % 16, 0)
            art_assets.install(image, asset, where)
            off, size = sprites.archive_entry(image, asset.archive_rom, asset.entry)
            self.assertEqual((off, size), (where, len(asset.data)))
            where += len(asset.data)
        # the original data is still where it was
        for archive, entry in ((sprites.SPRITE_ARCHIVE_ROM, 424), (art_text.TEXT_ARCHIVE_ROM, 50)):
            off, size = sprites.archive_entry(s2, archive, entry)
            self.assertEqual(image[off:off + size], s2[off:off + size])
        self.assertEqual(sprites.load_bank(image, 424)[:48], sprites.load_bank(s2, 424)[:48])


class MenuHooks(unittest.TestCase):
    def setUp(self):
        self.s2 = get_rom("s2").data
        self.table = hooks.load_table(TABLES / "s2_menu_hooks.json")

    def test_applies(self):
        image = bytearray(self.s2)
        names = hooks.apply_table(image, self.table)
        self.assertEqual(len(names), len(self.table.hooks))
        changed = [i for i in range(0, len(image), 4) if image[i:i + 4] != self.s2[i:i + 4]]
        self.assertTrue(all(MENU_ROM <= i < MENU_ROM + 0x1B9C0 for i in changed))

    def test_relocation_slots_stay_valid(self):
        """A patched word that the loader relocates must survive relocation:
        an in-fragment jal or pointer stays one; anything else must decode to
        an address the loader leaves alone (outside 0x81000000..0x8FFFFFFF)."""
        frag = fragment.parse(self.s2, MENU_ROM)
        kinds = {where: kind & 0x7F for kind, where in frag.relocs}
        image = bytearray(self.s2)
        hooks.apply_table(image, self.table)
        for hook in self.table.hooks:
            for i in range(len(hook.expect)):
                off = hook.rom_offset + 4 * i
                (old,) = struct.unpack_from(">I", self.s2, off)
                (new,) = struct.unpack_from(">I", image, off)
                kind = kinds.get(off - MENU_ROM)
                if kind is None or old == new:
                    continue
                if kind == 4:
                    target = 0x80000000 | ((new & 0x03FFFFFF) << 2)
                    in_fragment = (new >> 26) == 3 and MENU_LINK <= target < MENU_LINK + 0x1B9C0
                    self.assertTrue(in_fragment or not 0x81000000 <= target < 0x90000000,
                                    "%s word %d" % (hook.name, i))
                elif kind == 2:
                    self.assertTrue(MENU_LINK <= new < MENU_LINK + 0x1B9C0, hook.name)
                else:
                    self.fail("%s rewrites a HI16/LO16 relocated word" % hook.name)

    def test_handoff_value_is_documented(self):
        doc = json.loads((TABLES / "s2_menu_hooks.json").read_text())
        self.assertEqual(doc["handoff"]["whos_the_best_next"], 191)


if __name__ == "__main__":
    unittest.main()
