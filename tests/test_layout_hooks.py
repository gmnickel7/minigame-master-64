import struct
import unittest

from builder import hooks, mips
from builder.layout import Layout, LayoutError


class LayoutTests(unittest.TestCase):
    def test_overlap_is_refused(self):
        lay = Layout(0x1000)
        lay.place(0x100, bytes(0x100), "a")
        for start, size in ((0x100, 1), (0x1FF, 2), (0x80, 0x81), (0x80, 0x400), (0x150, 4)):
            with self.assertRaises(LayoutError):
                lay.place(start, bytes(size), "b")
        lay.place(0x200, bytes(0x10), "c")  # touching is fine
        lay.place(0xF0, bytes(0x10), "d")
        lay.verify()

    def test_bounds(self):
        lay = Layout(0x100)
        with self.assertRaises(LayoutError):
            lay.place(0xF0, bytes(0x20), "x")
        with self.assertRaises(LayoutError):
            lay.reserve(0, 0, "empty")

    def test_alloc_and_free_pool(self):
        lay = Layout(0x1000)
        lay.place(0, bytes(0x800), "base")
        with self.assertRaises(LayoutError):
            lay.add_free(0x700, 0x900)  # owned by base
        lay.carve("base", 0x200, 0x300)
        lay.add_free(0x200, 0x300)
        lay.add_free(0x800, 0x1000)
        a = lay.alloc(b"\x11" * 0x80, "a")
        b = lay.alloc(b"\x22" * 0x90, "b")  # no longer fits in the hole
        c = lay.alloc(b"\x33" * 0x70, "c")
        self.assertEqual((a.start, b.start, c.start), (0x200, 0x800, 0x280))
        self.assertEqual(lay.image[0x200:0x280], b"\x11" * 0x80)
        with self.assertRaises(LayoutError):
            lay.alloc(bytes(0x1000), "huge")
        lay.verify()

    def test_alloc_is_deterministic_and_aligned(self):
        def run():
            lay = Layout(0x1000)
            lay.add_free(0x13, 0x1000)
            return [lay.alloc(bytes(n), f"r{n}").start for n in (5, 33, 1, 64)]

        first = run()
        self.assertEqual(first, run())
        self.assertTrue(all(s % 16 == 0 for s in first))

    def test_mappings(self):
        lay = Layout(0x1000)
        lay.add_free(0x400, 0x1000)
        src = bytes(range(256)) * 8
        lay.copy_extent("s1", src, 0x100, 0x80)
        lay.copy_extent("s1", src, 0x180, 0x40)
        lay.copy_extent("s1", src, 0x300, 0x20)
        self.assertEqual(lay.locate("s1", 0x1A0, 4), 0x400 + 0xA0)
        with self.assertRaises(LayoutError):
            lay.locate("s1", 0x1C0, 1)
        with self.assertRaises(LayoutError):
            lay.locate("s1", 0x17E, 4)  # straddles two entries
        with self.assertRaises(LayoutError):
            lay.add_mapping("s1", 0x150, 0x10, 0x900)  # mapped twice
        table = lay.mapping_table("s1")
        count = struct.unpack_from(">I", table)[0]
        rows = [struct.unpack_from(">3I", table, 4 + 12 * i) for i in range(count)]
        self.assertEqual(rows, [(0x100, 0x1C0, 0x400), (0x300, 0x320, 0x4C0)])
        lay.verify()
        lay.verify_sources({"s1": src})
        lay.image[0x410] ^= 0xFF
        with self.assertRaises(LayoutError):
            lay.verify_sources({"s1": src})


def table(**over):
    hook = {
        "name": "h",
        "what": "test",
        "confirmed": "unit test",
        "vaddr": "0x80000500",
        "expect": ["0x0C000200", "0x00000000"],
        "replace": ["jal my_hook", "nop"],
    }
    hook.update(over)
    return {"rom": "x", "hooks": [hook]}


class HookTests(unittest.TestCase):
    def image(self):
        img = bytearray(0x2000)
        struct.pack_into(">II", img, 0x1100, 0x0C000200, 0)
        return img

    def test_apply(self):
        img = self.image()
        t = hooks.parse_table(table())
        self.assertEqual(t.hooks[0].rom_offset, 0x1100)
        names = hooks.apply_table(img, t, {"my_hook": 0x807F0100})
        self.assertEqual(names, ["h"])
        self.assertEqual(struct.unpack_from(">II", img, 0x1100), (mips.jal(0x807F0100), 0))

    def test_mismatch_refused_and_nothing_written(self):
        img = self.image()
        doc = table()
        doc["hooks"].append(
            {
                "name": "second",
                "what": "",
                "confirmed": "",
                "rom_offset": "0x1200",
                "expect": ["0x12345678"],
                "replace": ["nop"],
            }
        )
        before = bytes(img)
        with self.assertRaises(hooks.HookError) as ctx:
            hooks.apply_table(img, hooks.parse_table(doc), {"my_hook": 0x807F0100})
        self.assertIn("refusing", str(ctx.exception))
        self.assertEqual(bytes(img), before, "a failed table must not change anything")

    def test_located(self):
        img = bytearray(0x4000)
        struct.pack_into(">II", img, 0x3100, 0x0C000200, 0)
        hooks.apply_table(
            img,
            hooks.parse_table(table()),
            {"my_hook": 0x80001000},
            locate=lambda off, size: off + 0x2000,
        )
        self.assertEqual(struct.unpack_from(">I", img, 0x3100)[0], mips.jal(0x80001000))

    def test_errors(self):
        with self.assertRaises(hooks.HookError):
            hooks.apply_table(self.image(), hooks.parse_table(table()), {})  # no symbol
        with self.assertRaises(hooks.HookError):
            hooks.parse_table(table(replace=["nop"]))  # length
        with self.assertRaises(hooks.HookError):
            hooks.parse_table(table(vaddr="0x90000000"))  # segment
        doc = table()
        doc["hooks"].append(
            dict(doc["hooks"][0], name="dup", vaddr="0x80000504", expect=["0x0"], replace=["nop"])
        )
        with self.assertRaises(hooks.HookError):
            hooks.parse_table(doc)  # overlap
        bad = table()
        del bad["hooks"][0]["confirmed"]
        with self.assertRaises(hooks.HookError):
            hooks.parse_table(bad)

    def test_disabled_and_keep(self):
        img = self.image()
        hooks.apply_table(img, hooks.parse_table(table(enabled=False)), {})
        self.assertEqual(struct.unpack_from(">I", img, 0x1100)[0], 0x0C000200)
        hooks.apply_table(img, hooks.parse_table(table(replace=["keep", "0x24040001"])), {})
        self.assertEqual(struct.unpack_from(">II", img, 0x1100), (0x0C000200, 0x24040001))


if __name__ == "__main__":
    unittest.main()
