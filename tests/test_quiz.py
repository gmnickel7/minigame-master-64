"""Quiz for All question archive (builder/quiz.py) and the Gen 1 bank (builder/quiz_gen1.py).

Tests that read Stadium 2's own archive need the ROM (STADIUM_ROM_DIR);
the bank-shape tests run without it."""

import unittest

from builder import art_text, quiz, quiz_gen1
from tests.support import get_rom


class ArchiveFormat(unittest.TestCase):
    def test_template_round_trip(self):
        ops = [
            (quiz.OP_TEXT, [57, 521]),
            (quiz.OP_KEYS, [64, 3]),
            (quiz.OP_TRUE, [4]),
            (quiz.OP_FALSE, [5]),
        ]
        raw = quiz.build_template(ops)
        self.assertEqual(len(raw) % 16, 0)
        self.assertEqual(quiz.parse_template(raw), ops)

    def test_list_round_trip(self):
        entries = [(0, 24), (12, 10), (57, 900)]
        raw = quiz.build_list(entries)
        self.assertEqual(len(raw) % 16, 0)
        self.assertEqual(quiz.parse_list(raw), entries)

    def test_archive_join_split(self):
        members = [quiz.build_list([(0, i)]) for i in range(5)]
        data = quiz.join_archive(members)
        self.assertEqual(quiz.split_archive(data), members)


class Gen1BankShape(unittest.TestCase):
    """The bank keeps Stadium 2's pool sizes and only uses the first 151."""

    @classmethod
    def setUpClass(cls):
        cls.bank = quiz_gen1.build_bank()

    def test_pool_sizes(self):
        for name in quiz.PLAYED_POOLS:
            self.assertEqual(len(self.bank[name]), quiz.POOLS[name][1], name)
        self.assertEqual([len(self.bank[n]) for n in ("easy", "normal", "hard")], [23, 47, 72])

    def test_only_gen1_pokemon(self):
        for name in quiz.PLAYED_POOLS:
            for t in self.bank[name]:
                refs = list(t.true) + list(t.false)
                if t.kind in (quiz.KIND_PICTURE, quiz.KIND_SILHOUETTE, quiz.KIND_CRY):
                    refs += list(t.keys)
                for r in refs:
                    if isinstance(r, int):
                        self.assertTrue(1 <= r <= 151, (t.question, r))

    def test_pictures_and_cries_follow_stadium2(self):
        for name in quiz.PLAYED_POOLS:
            for t in self.bank[name]:
                if t.kind in (quiz.KIND_PICTURE, quiz.KIND_SILHOUETTE):
                    self.assertFalse(set(t.keys) & quiz_gen1.NO_PICTURE, t.question)
                if t.kind == quiz.KIND_CRY:
                    self.assertFalse(set(t.keys) & quiz_gen1.NO_CRY, t.question)

    def test_icon_answers_are_pokemon(self):
        for name in quiz.PLAYED_POOLS:
            for t in self.bank[name]:
                if t.icons:
                    for r in list(t.true) + list(t.false):
                        self.assertIsInstance(r, int, t.question)


class WithStadium2(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.s2 = get_rom("s2").data
        cls.banks = quiz.load_banks(cls.s2)

    def test_original_round_trip(self):
        original = quiz.original_archive(self.s2)
        self.assertEqual(quiz.round_trip(self.s2), original)
        lists, templates = quiz.decode(original)
        self.assertEqual(len(lists), quiz.LIST_COUNT)
        self.assertEqual(len(lists) + len(templates), quiz.MEMBER_COUNT)

    def test_original_text_bank(self):
        self.assertEqual(len(self.banks[quiz.QUIZ_TEXT_ENTRY]), quiz.QUIZ_TEXT_COUNT)

    def test_gen1_bank_checks(self):
        bank = quiz_gen1.build_bank()
        comp = quiz.compile_bank(bank, self.banks)
        width = quiz.stadium2_max_width(quiz.original_archive(self.s2), self.banks)
        questions = quiz.check_bank(bank, comp.table, width)
        # Every template must be able to ask at least one question, and every
        # list the templates name must exist.
        for name, per in questions.items():
            for i, qs in enumerate(per):
                self.assertTrue(qs, (name, i))
        lists, templates = quiz.decode(comp.archive)
        self.assertEqual(len(lists), quiz.LIST_COUNT)
        self.assertEqual(len(lists) + len(templates), quiz.MEMBER_COUNT)
        for t in templates:
            for op, args in t:
                if op in (quiz.OP_TRUE, quiz.OP_FALSE, quiz.OP_PICTURE, quiz.OP_CRY,
                          quiz.OP_SILHOUETTE, quiz.OP_ICONS):  # fmt: skip
                    for a in args:
                        self.assertLess(a, quiz.LIST_COUNT)
        # Lists only point into banks the quiz module loads.
        for lst in lists:
            for b, _ in lst:
                self.assertIn(b, quiz.LOADED_BANKS)

    def test_assets_and_install(self):
        assets = quiz.gen1_assets(self.s2)
        self.assertEqual(assets.text.archive_rom, art_text.TEXT_ARCHIVE_ROM)
        image = bytearray(len(assets.archive) + 0x40)
        start, end = quiz.install_archive(image, assets.archive, 0x20)
        self.assertEqual((start, end), (0x20, 0x20 + len(assets.archive)))
        self.assertEqual(bytes(image[start:end]), assets.archive)
        with self.assertRaises(quiz.QuizError):
            quiz.install_archive(image, assets.archive, 0x21)


if __name__ == "__main__":
    unittest.main()
