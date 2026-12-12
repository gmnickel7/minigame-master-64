"""builder/fit.py: the planner that places Stadium 1 extents into reclaimed
Stadium 2 space, and the consistency of the committed tables it reads."""

from __future__ import annotations

import json
import struct
import unittest
from pathlib import Path

from builder import fit
from builder.layout import Layout

TABLES = Path(__file__).resolve().parent.parent / "tables"
MiB = 0x100000


def ext(a, b):
    return fit.Extent(a, b, f"x{a:X}")


def span(a, b):
    return fit.FreeSpan(a, b, f"f{a:X}")


BOOT = ext(0x1000, 0x7F980)


class PlannerTests(unittest.TestCase):
    def test_deterministic_and_complete(self):
        exts = [
            BOOT,
            ext(0x40, 0x1000),
            ext(0x107FA0, 0x118990),
            ext(0x200000, 0x200010),
            ext(0x300000, 0x340000),
        ]
        free = [span(0x800000, 0x900000), span(0x1000000, 0x1200000), span(0x2000000, 0x2000100)]
        a = fit.plan(exts, free, [("art", 0x10000, 16)])
        b = fit.plan(list(reversed(exts)), list(reversed(free)), [("art", 0x10000, 16)])
        self.assertEqual(a.manifest(), b.manifest())
        self.assertEqual(a.mapping_table(), b.mapping_table())
        # every source byte translates, with the same alignment, into a reclaimed span
        for x in exts:
            for off in (x.start, x.end - 1):
                dst = a.translate(off)
                self.assertEqual(dst % 16, off % 16)
        self.assertEqual(a.translate(0x40), 0x40)  # shared span maps to itself
        self.assertEqual(a.translate(0x7F97F) - a.translate(0x1000), 0x7F97F - 0x1000)

    def test_small_pieces_go_to_small_spans(self):
        exts = [BOOT, ext(0x200000, 0x200010)]
        free = [span(0x800000, 0x900000), span(0x2000000, 0x2000100)]
        p = fit.plan(exts, free)
        self.assertEqual(p.translate(0x200000), 0x2000000)  # best fit keeps the big span whole
        self.assertEqual(p.boot_rom_s1, 0x800000)

    def test_mapping_table_format(self):
        exts = [BOOT, ext(0x100000, 0x100100), ext(0x100100, 0x100200)]  # touching: merged
        p = fit.plan(exts, [span(0x800000, 0x900000)])
        raw = p.mapping_table()
        n = struct.unpack_from(">I", raw)[0]
        self.assertEqual(len(raw), 4 + 12 * n)
        rows = [struct.unpack_from(">3I", raw, 4 + 12 * i) for i in range(n)]
        self.assertEqual([r[0] for r in rows], sorted(r[0] for r in rows))
        self.assertIn((0x100000, 0x100200), [(r[0], r[1]) for r in rows])
        for s, e, _d in rows:
            self.assertLess(s, e)

    def test_boot_window_inside_rom(self):
        # the only span big enough sits too close to the end for a 1 MiB read
        free = [span(fit.ROM_SIZE - 0x90000, fit.ROM_SIZE)]
        with self.assertRaises(fit.FitError):
            fit.plan([BOOT], free)
        p = fit.plan([BOOT], free + [span(0x1000000, 0x1080000)])
        self.assertEqual(p.boot_rom_s1, 0x1000000)

    def test_too_big_is_refused(self):
        with self.assertRaises(fit.FitError):
            fit.plan(
                [BOOT, ext(0x200000, 0x400000)],
                [span(0x800000, 0x900000), span(0xA00000, 0xB00000)],
            )
        with self.assertRaises(fit.FitError):
            fit.plan([BOOT], [span(0x800000, 0x900000)], [("art", 2 * MiB, 16)])

    def test_overlapping_free_spans_refused(self):
        with self.assertRaises(fit.FitError):
            fit.plan([BOOT], [span(0x800000, 0x900000), span(0x8F0000, 0xA00000)])

    def test_missing_boot_refused(self):
        with self.assertRaises(fit.FitError):
            fit.plan([ext(0x200000, 0x200010)], [span(0x800000, 0x900000)])

    def test_apply_to_layout(self):
        s2 = bytes(range(256)) * (0x200000 // 256)
        s1 = bytes(reversed(range(256))) * (0x200000 // 256)
        exts = [ext(0x40, 0x1000), ext(0x1000, 0x2000), ext(0x10000, 0x10010)]
        free = [span(0x100000, 0x180000)]
        p = fit.plan(
            exts,
            free,
            [("art", 0x100, 16)],
            rom_size=0x200000,
            boot_window=0x1000,
            boot=(0x1000, 0x2000),
        )
        lay = Layout(0x200000)
        lay.place(0, s2, "s2", "s2", 0)
        fit.apply(lay, p, s1)
        lay.place(p.extra("art").dst, b"\x01" * 0x100, "art")
        lay.verify()
        self.assertEqual(lay.locate("s1", 0x10000, 0x10), p.translate(0x10000, 0x10))
        d = p.translate(0x1000)
        self.assertEqual(bytes(lay.image[d : d + 0x1000]), s1[0x1000:0x2000])
        self.assertEqual(
            bytes(lay.image[:0x100000]), s2[:0x100000]
        )  # outside the reclaim: untouched


class CommittedTablesTests(unittest.TestCase):
    """The committed tables are consistent with each other and the plan fits."""

    @classmethod
    def setUpClass(cls):
        for name in ("s1_extents.json", "s2_used.json", "s2_reclaim.json"):
            if not (TABLES / name).exists():
                raise unittest.SkipTest(f"tables/{name} not generated")
        cls.s1 = json.loads((TABLES / "s1_extents.json").read_text())
        cls.used = json.loads((TABLES / "s2_used.json").read_text())
        cls.reclaim = json.loads((TABLES / "s2_reclaim.json").read_text())

    def test_reclaim_never_overlaps_used(self):
        used = [(int(x["start"], 16), int(x["end"], 16)) for x in self.used["used"]]
        exact = [(int(a, 16), int(b, 16)) for a, b in self.used["read_exact"]]
        for row in self.reclaim["spans"]:
            a, b = int(row["start"], 16), int(row["end"], 16)
            for s, e in used + exact:
                self.assertFalse(s < b and a < e, f"{row['what']} overlaps used 0x{s:X}..0x{e:X}")

    def test_reclaim_keeps_indexes_and_boot(self):
        for row in self.reclaim["spans"]:
            a, b = int(row["start"], 16), int(row["end"], 16)
            self.assertGreaterEqual(a, 0x101000)  # S2 boot window (IPL3 and switcher)
            self.assertFalse(a < 0x437700 and b > 0x437610)  # file table
            self.assertLessEqual(b, 0x3FF0000)  # resident image and extent table

    def test_s1_extents_cover_static_essentials(self):
        exts = fit.load_extents(TABLES / "s1_extents.json")

        def covered(a, b):
            return any(x.start <= a and b <= x.end for x in exts)

        self.assertTrue(covered(0x1000, 0x7F980))  # boot segment
        for a, b in ((0x107FA0, 0x118990), (0x261F70, 0x271260), (0x675FA0, 0x696350)):
            self.assertTrue(covered(a, b), hex(a))  # fragment2, fragment34, game UI
        for game_module in (
            (0x120A10, 0x124570),
            (0x1278D0, 0x12DF40),
            (0x12DF40, 0x1329E0),
            (0x134680, 0x138F20),
            (0x138F20, 0x142B10),
            (0x1442E0, 0x14CA50),
            (0x1708B0, 0x17FB40),
            (0x1802B0, 0x185A10),
            (0x185A10, 0x191660),
        ):
            self.assertTrue(covered(*game_module), hex(game_module[0]))

    def test_default_plan_fits_with_margin(self):
        p = fit.plan_from_tables(TABLES, extras=[("menu_art", MiB, 16), ("payloads", 0x40000, 16)])
        m = p.manifest()
        self.assertGreater(m["free_after_bytes"], 2 * MiB)  # margin left after art and payloads
        self.assertLessEqual(m["mapping_entries"], (0x807F0000 - 0x807E0000 - 4) // 12)
        self.assertLessEqual(len(p.mapping_table()), 0x4000)  # ROM 0x3FFC000..0x4000000
