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
            self.assertEqual(
                (table[idx].width, table[idx].height, table[idx].fmt), (124, 51, sprites.FMT_RGBA16)
            )

    def test_pixel_roundtrip(self):
        bank = sprites.load_bank(self.s2, 424)
        for sp in sprites.parse_bank(bank):
            rows = sprites.decode_rgba16(bank, sp)
            self.assertEqual(
                sprites.encode_rgba16(rows), bank[sp.offset : sp.offset + sp.byte_size]
            )

    def test_pack_roundtrip(self):
        bank = sprites.load_bank(self.s2, 424)
        packed = sprites.pack_persszp(bank)
        self.assertEqual(persszp.parse(packed, 0).decode(packed), bank)

    def test_repoint(self):
        image = bytearray(self.s2[:0x1899B00]) + bytearray(0x100)
        sprites.repoint_entry(image, sprites.SPRITE_ARCHIVE_ROM, 424, 0x1899B00, 0x40)
        self.assertEqual(
            sprites.archive_entry(image, sprites.SPRITE_ARCHIVE_ROM, 424), (0x1899B00, 0x40)
        )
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
        table = sprites.parse_bank(old)
        new_table = sprites.parse_bank(new)
        # + QUIZ FOR ALL (9), STADIUM 2 QUIZ (10), a copy of it (11), GEN 1 QUIZ (12)
        self.assertEqual(len(new_table), len(table) + 4)
        replaced = {
            lab["replaces_sprite"] for lab in self.recipe["labels"] if "replaces_sprite" in lab
        }
        self.assertEqual(replaced, {0, 4})
        for idx, (sp, nsp) in enumerate(zip(table, new_table, strict=False)):
            self.assertEqual((sp.width, sp.height, sp.fmt), (nsp.width, nsp.height, nsp.fmt))
            same = (
                old[sp.offset : sp.offset + sp.byte_size]
                == new[nsp.offset : nsp.offset + nsp.byte_size]
            )
            self.assertEqual(same, idx not in replaced, "sprite %d" % idx)
        # Stadium 2's own QUIZ FOR ALL label is kept as sprite 9 for the top page
        q, nq = table[art.QUIZ_LABEL_SPRITE], new_table[art.QUIZ_LABEL_NEW_INDEX]
        self.assertEqual(
            old[q.offset : q.offset + q.byte_size], new[nq.offset : nq.offset + nq.byte_size]
        )
        # the question-set labels sit at button id + 5 (hook menu_label_quiz)
        for lab in self.recipe["labels"]:
            if "new_sprite" in lab:
                sp = new_table[lab["new_sprite"]]
                self.assertEqual(
                    new[sp.offset : sp.offset + sp.byte_size],
                    sprites.encode_rgba16(self.art.labels[lab["name"]]),
                )
        self.assertEqual({lab.get("new_sprite") for lab in self.recipe["labels"]}, {None, 10, 12})

    def test_frame_and_right_side_untouched(self):
        old = sprites.load_bank(self.s2, 424)
        table = sprites.parse_bank(old)
        for lab in self.recipe["labels"]:
            before = sprites.decode_rgba16(old, table[lab.get("replaces_sprite", lab.get("plate"))])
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
            bright = [
                (x, y)
                for y, row in enumerate(rows)
                for x, v in enumerate(row)
                if min(sprites.split5551(v)[:3]) >= 24 and 3 < x < 118 and 3 < y < 47
            ]
            letters = sum(len(line.replace(" ", "")) for line in lab["lines"])
            self.assertGreater(len(bright), 20 * letters, lab["name"])
            self.assertLessEqual(max(x for x, _ in bright), lab["max_right"])

    def test_every_character_has_a_source(self):
        glyphs = art.build_glyphs(self.s2, self.recipe)[0]
        for lab in self.recipe["labels"]:
            for ch in "".join(lab["lines"]).replace(" ", ""):
                self.assertIn(ch, glyphs)
        lifted = {c for c, g in glyphs.items() if g.source.startswith("bank 424")}
        self.assertTrue(set("MINGAERHO") <= lifted)
        self.assertEqual(
            {c for c in "MINIGAMEMASTERWHO'STHEBEST?" if c not in lifted}, set("STBW?'")
        )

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
        data = self.s2[off : off + size]
        self.assertEqual(art_text.serialise(art_text.parse(data)), data)

    def test_recipe(self):
        recipe = art_text.load_recipe()
        old = art_text.load(self.s2, recipe["entry"])
        new = art_text.parse(art_text.build_file(self.s2, recipe))
        self.assertEqual(len(old), len(new))
        changed = {i for i, (a, b) in enumerate(zip(old, new, strict=False)) if a != b}
        self.assertEqual(changed, {m["index"] for m in recipe["messages"]})
        for m in recipe["messages"]:
            body = m["text"].split("<LINE,14>")[-1]
            lines = body.split("\n")
            self.assertLessEqual(len(lines), 4)
            self.assertLessEqual(max(len(line) for line in lines), 34)
        # a message and its shadow carry the same words
        for a, b in ((38, 98), (40, 100), (48, 108)):
            self.assertTrue(new[b].endswith(new[a]))
        # QUIZ FOR ALL (menu message 3) keeps Stadium 2's own text
        for i in (41, 101):
            self.assertEqual(new[i], old[i])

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
            self.assertEqual(image[off : off + size], s2[off : off + size])
        # bank 424: sprites 0..8 in place (0 and 4 relabelled), Stadium 2's QUIZ FOR ALL as 9,
        # then STADIUM 2 QUIZ, its copy and GEN 1 QUIZ (10..12)
        got, orig = sprites.load_bank(image, 424), sprites.load_bank(s2, 424)
        gs, os_ = sprites.parse_bank(got), sprites.parse_bank(orig)
        self.assertEqual(len(gs), 13)

        def px(bank, sp):
            return bank[sp.offset : sp.offset + sp.byte_size]

        for i in range(9):
            self.assertEqual(
                (gs[i].width, gs[i].height, gs[i].fmt), (os_[i].width, os_[i].height, os_[i].fmt)
            )
            if i not in (0, 4):
                self.assertEqual(px(got, gs[i]), px(orig, os_[i]))
        self.assertEqual(px(got, gs[9]), px(orig, os_[4]))


class MenuHooks(unittest.TestCase):
    def setUp(self):
        self.s2 = get_rom("s2").data
        self.table = hooks.load_table(TABLES / "s2_menu_hooks.json")

    def test_applies(self):
        image = bytearray(self.s2)
        names = hooks.apply_table(image, self.table)
        self.assertEqual(len(names), len(self.table.hooks))
        changed = [i for i in range(0, len(image), 4) if image[i : i + 4] != self.s2[i : i + 4]]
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
                    self.assertTrue(
                        in_fragment or not 0x81000000 <= target < 0x90000000,
                        "%s word %d" % (hook.name, i),
                    )
                elif kind == 2:
                    self.assertTrue(MENU_LINK <= new < MENU_LINK + 0x1B9C0, hook.name)

    def test_relocation_as_the_engine_does_it(self):
        """Relocate the original and the patched fragment with the engine's
        algorithm (HI16 per register, LO16 paired by base register): every
        word outside the hooks relocates as before, and hooked words on
        HI16/LO16 slots come out exactly as written."""
        frag = fragment.parse(self.s2, MENU_ROM)
        kinds = {where: kind & 0x7F for kind, where in frag.relocs}
        image = bytearray(self.s2)
        hooks.apply_table(image, self.table)
        resolve = fragment.resolver_from_bases({0x87E: 0x80167760})
        before = fragment.relocate(self.s2, frag, resolve)
        after = fragment.relocate(bytes(image), fragment.parse(bytes(image), MENU_ROM), resolve)
        patched = {
            h.rom_offset - MENU_ROM + 4 * i for h in self.table.hooks for i in range(len(h.expect))
        }
        for off in range(0, frag.reloc_offset, 4):
            if off in patched:
                if kinds.get(off) in (5, 6):
                    self.assertEqual(
                        after[off : off + 4],
                        image[MENU_ROM + off : MENU_ROM + off + 4],
                        "hooked word at 0x%X changed by relocation" % (MENU_LINK + off),
                    )
            else:
                self.assertEqual(
                    after[off : off + 4],
                    before[off : off + 4],
                    "word at 0x%X relocates differently" % (MENU_LINK + off),
                )

    def test_handoff_value_is_documented(self):
        doc = json.loads((TABLES / "s2_menu_hooks.json").read_text())
        self.assertEqual(doc["handoff"]["whos_the_best_next"], 191)


PAYLOAD_SRC = Path(__file__).resolve().parent.parent / "payload" / "src" / "s2menu"


class SelectPage(unittest.TestCase):
    """The mini-game select screen with all 21 games (Stadium 1 icons and names)."""

    @classmethod
    def setUpClass(cls):
        cls.s1 = get_rom("s1_v10").data  # the art offsets are US v1.0 facts
        cls.s2 = get_rom("s2").data

    def test_icon_bank(self):
        from builder import sprites_select

        bank = sprites_select.build_icon_bank(self.s1, self.s2)
        sps = sprites.parse_bank(bank.raw)
        self.assertEqual(len(sps), 22)
        self.assertTrue(
            all((s.width, s.height, s.fmt) == (64, 64, sprites.FMT_RGBA16) for s in sps)
        )
        orig = sprites.load_bank(self.s2, sprites_select.ICON_BANK)
        for old, new in zip(sprites.parse_bank(orig), sps[:12], strict=False):
            self.assertEqual(
                orig[old.offset : old.offset + old.byte_size],
                bank.raw[new.offset : new.offset + new.byte_size],
            )
        ui = sprites_select.s1_ui_segment(self.s1)
        for game in range(9):
            rows = sprites.decode_rgba16(bank.raw, sps[12 + game])
            src = sprites_select.s1_icon_rows(ui, game)
            self.assertEqual(rows[32][32], src[32][32])  # picture from Stadium 1
            self.assertEqual(rows[0], sprites.decode_rgba16(orig, sprites.parse_bank(orig)[0])[0])
        self.assertEqual(
            persszp.parse(bank.packed, 0).decode(bank.packed)[: len(bank.raw)], bank.raw
        )

    def test_name_plates(self):
        from builder import art_names

        plates = art_names.build(self.s1, self.s2)
        self.assertEqual(
            plates.names,
            [
                "MAGIKARP'S SPLASH",
                "CLEFAIRY SAYS",
                "RUN, RATTATA, RUN",
                "SNORE WAR",
                "THUNDERING DYNAMO",
                "SUSHI-GO-ROUND",
                "EKANS' HOOP HURL",
                "ROCK HARDEN",
                "DIG! DIG! DIG!",
            ],
        )
        for rows, data in zip(plates.rows, plates.data, strict=False):
            self.assertEqual((len(rows), len(rows[0]), len(data)), (17, 240, 240 * 17))
            cols = [x for x in range(240) if any(r[x][1] for r in rows)]
            # names stay clear of the page indicator (24 px icons at x 1 and 233
            # of the plate image; plates start at x 9)
            self.assertGreaterEqual(cols[0], 16)
            self.assertLessEqual(cols[-1], 223)
        self.assertEqual(art_names.build(self.s1, self.s2).data, plates.data)

    def test_assets_keep_original_plates(self):
        assets = art_assets.select_page_assets(self.s1, self.s2)
        self.assertEqual(len(assets), 10)
        for asset in assets[1:]:
            raw = persszp.parse(asset.data, 0).decode(asset.data)
            new = sprites.parse_bank(raw)
            orig = sprites.load_bank(self.s2, asset.entry)
            old = sprites.parse_bank(orig)[0]
            self.assertEqual(len(new), 2)
            self.assertEqual(
                raw[new[0].offset : new[0].offset + new[0].byte_size],
                orig[old.offset : old.offset + old.byte_size],
            )

    def test_layout_matches_payload(self):
        import re

        src = (PAYLOAD_SRC / "selpage.c").read_text()
        m = re.search(r"name_bank\[S2_GAMES\] = \{([^}]*)\}", src)
        self.assertEqual(tuple(int(v) for v in m.group(1).split(",")), art_assets.NAME_BANKS)
        # Stadium 1 game k's plate: sprite 1 of the bank of Stadium 2 game k
        self.assertIn("name_bank[k - S1_FIRST_ID], NAME_S1_SPRITE", src)
        self.assertEqual(art_assets.NAME_HOST, tuple(range(9)))

    def test_table_offsets_match_generator(self):
        """The fragment reads the blob's tables at addresses genhooks.py
        assembles into the hooks; selpage.h defines them."""
        import re

        hdr = (PAYLOAD_SRC / "selpage.h").read_text()
        off = {k: int(v, 16) for k, v in re.findall(r"#define OFF_(\w+)\s+(0x[0-9A-Fa-f]+)", hdr)}
        gen = (PAYLOAD_SRC / "genhooks.py").read_text()
        for name, key in (
            ("SEL_NB", "NB"),
            ("SEL_PV", "PREVIEW"),
            ("SEL_REST", "REST"),
            ("SEL_START", "START"),
        ):
            m = re.search(name + r"\s*=\s*SEL_BASE\s*\+\s*(0x[0-9A-Fa-f]+)", gen)
            self.assertEqual(int(m.group(1), 16), off[key], name)
        self.assertEqual(off["PREVIEW"] - off["NB"], 21 * 4 + 4)  # u8[21][4], aligned
        self.assertEqual(off["REST"] - off["PREVIEW"], 21 * 8)
        self.assertEqual(off["START"] - off["REST"], 21 * 12)
        self.assertEqual(off["TABLES_END"] - off["START"], 21 * 12)
        try:
            art_assets.select_page_code()
        except Exception as exc:  # no MIPS compiler and nothing built
            self.skipTest(str(exc))
        from builder import payload

        sym = payload.load("s2menu").symbols
        for name, key in (
            ("sel_nb", "NB"),
            ("sel_preview", "PREVIEW"),
            ("sel_rest", "REST"),
            ("sel_start", "START"),
        ):
            self.assertEqual(sym[name], 0x807FF000 + off[key], name)

    def test_code_region(self):
        doc = json.loads((TABLES / "s2_menu_hooks.json").read_text())["select_page"]
        rom_at, size = int(doc["code_rom"], 16), int(doc["code_size"], 16)
        self.assertEqual((rom_at, size), (art_assets.SELECT_CODE_ROM, art_assets.SELECT_CODE_SIZE))
        # Stadium 2 padding, below the switcher span at 0x3FF0000
        self.assertEqual(set(self.s2[rom_at : rom_at + size]), {0xFF})
        self.assertLessEqual(rom_at + size, 0x3FF0000)
        try:
            code = art_assets.select_page_code()
        except Exception as exc:  # no MIPS compiler and nothing built
            self.skipTest(str(exc))
        self.assertEqual(len(code), size)
        base = int(doc["code_ram"], 16)
        for k in (0, 1, 2, 3, 4, 6, 7):  # fixed entry points: j into the blob (+0x28 unused)
            (word,) = struct.unpack_from(">I", code, 8 * k)
            self.assertEqual(word >> 26, 2)
            self.assertTrue(base <= (0x80000000 | (word & 0x03FFFFFF) << 2) < base + size)

    def test_table_matches_generator(self):
        import os
        import subprocess
        import sys
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            out, rom_copy = os.path.join(tmp, "h.json"), os.path.join(tmp, "s2.z64")
            Path(rom_copy).write_bytes(self.s2)  # big-endian, whatever the user's file is
            subprocess.run(
                [sys.executable, str(PAYLOAD_SRC / "genhooks.py"), rom_copy, out],
                check=True,
                capture_output=True,
            )
            self.assertEqual(
                json.loads(Path(out).read_text()),
                json.loads((TABLES / "s2_menu_hooks.json").read_text()),
            )


if __name__ == "__main__":
    unittest.main()
