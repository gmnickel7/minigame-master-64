import random
import struct
import unittest

from builder import fragment, mips, persszp, yay0
from tests.support import get_rom


class Yay0Synthetic(unittest.TestCase):
    def roundtrip(self, data):
        packed = yay0.encode(data)
        self.assertEqual(yay0.decode(packed), data)
        self.assertEqual(yay0.compressed_size(packed), len(packed))
        self.assertEqual(yay0.encode(data), packed, "encoder must be deterministic")
        return packed

    def test_edge_cases(self):
        for data in (
            b"",
            b"a",
            b"ab",
            b"abc",
            b"aaaa",
            bytes(1),
            bytes(17),
            bytes(18),
            bytes(19),
            bytes(272),
            bytes(273),
            bytes(274),
            bytes(5000),
            b"abc" * 1000,
            bytes(range(256)) * 20,
        ):
            self.roundtrip(data)

    def test_compresses(self):
        self.assertLess(len(self.roundtrip(bytes(4096))), 200)
        self.assertLess(len(self.roundtrip(b"0123456789abcdef" * 512)), 400)

    def test_random(self):
        rng = random.Random(1234)
        for _ in range(30):
            n = rng.randrange(1, 3000)
            alphabet = rng.choice((2, 4, 16, 256))
            self.roundtrip(bytes(rng.randrange(alphabet) for _ in range(n)))

    def test_long_distance(self):
        rng = random.Random(5)
        block = bytes(rng.randrange(256) for _ in range(300))
        filler = bytes(rng.randrange(256) for _ in range(4096 - 300))
        self.roundtrip(block + filler + block + filler[:1] + block)

    def test_bad_input(self):
        with self.assertRaises(yay0.Yay0Error):
            yay0.decode(b"Yaz0" + bytes(12))
        packed = yay0.encode(b"hello hello hello hello")
        with self.assertRaises(yay0.Yay0Error):
            yay0.decode(packed[:-3])


class RealArchives(unittest.TestCase):
    SAMPLES = 40
    MAX_SIZE = 0x40000

    def check(self, key):
        data = get_rom(key).data
        offsets = persszp.find_all(data)
        self.assertGreater(len(offsets), 100)
        step = max(1, len(offsets) // self.SAMPLES)
        tested = 0
        for off in offsets[::step]:
            arc = persszp.parse(data, off)
            self.assertEqual(arc.header_size, 0x18)
            self.assertEqual(arc.size, arc.size2)
            if arc.size > self.MAX_SIZE:
                continue
            plain = arc.decode(data)
            packed = yay0.encode(plain)
            self.assertEqual(yay0.decode(packed), plain)
            # Our encoder should be in the same league as the original.
            original = arc.packed_size(data) - arc.header_size
            self.assertLessEqual(len(packed), original * 1.05 + 64)
            tested += 1
        self.assertGreater(tested, 10)

    def test_stadium1(self):
        self.check("s1_v10")

    def test_stadium2(self):
        self.check("s2")

    def test_bare_yay0_blocks(self):
        """Yay0 blocks that are not inside a PERS-SZP wrapper also decode."""
        for key in ("s1_v10", "s2"):
            data = get_rom(key).data
            done = 0
            pos = data.find(b"Yay0")
            while pos >= 0 and done < 25:
                size, link, chunk = struct.unpack_from(">3I", data, pos + 4)
                if pos % 4 == 0 and 0 < size <= 0x20000 and 0x10 < link <= chunk:
                    plain = yay0.decode(data, pos)
                    self.assertEqual(len(plain), size)
                    done += 1
                pos = data.find(b"Yay0", pos + 0x4000)
            self.assertEqual(done, 25)


class Fragments(unittest.TestCase):
    EXPECT = {"s1_v10": 78, "s1_v12": 78, "s2": 89}

    def check(self, key):
        data = get_rom(key).data
        mods = fragment.find_modules(data)
        self.assertEqual(len(mods), self.EXPECT[key])
        tags = [m.tag for m in mods]
        self.assertEqual(len(set(tags)), len(tags), "module tags must be unique")
        bases = {m.tag: 0x80200000 + i * 0x10000 for i, m in enumerate(mods)}
        resolve = fragment.resolver_from_bases(bases)
        prev_end = 0
        for m in mods:
            self.assertGreaterEqual(m.offset, prev_end)
            prev_end = m.offset + m.rom_size
            self.assertEqual(m.entry & 0xFFF00000, m.link_base)
            self.assertLess(m.entry - m.link_base, m.reloc_offset)
            image = fragment.relocate(data, m, resolve)
            self.assertEqual(len(image), m.ram_size)
            # The entry jump must now point into the loaded copy.
            target = mips.decode_jump_target(struct.unpack_from(">I", image)[0], bases[m.tag])
            self.assertEqual(target, bases[m.tag] + (m.entry - m.link_base))
            # Relocating to the link address itself must change nothing.
            same = fragment.relocate(data, m, lambda a: a)
            self.assertEqual(same[: m.reloc_offset], data[m.offset : m.offset + m.reloc_offset])
        return mods

    def test_stadium1_v10(self):
        mods = self.check("s1_v10")
        by_tag = {m.tag: m for m in mods}
        self.assertEqual(mods[0].offset, 0x7F980)
        self.assertEqual(mods[0].tag, 0x812)
        self.assertEqual(by_tag[0x860].offset, 0x120A10)
        self.assertEqual(by_tag[0x825].offset, 0x27BCA0)

    def test_stadium1_v12(self):
        mods = self.check("s1_v12")
        self.assertEqual(mods[0].offset, 0x7FAB0)

    def test_stadium2(self):
        mods = self.check("s2")
        by_tag = {m.tag: m for m in mods}
        self.assertEqual(by_tag[0x860].offset, 0x246620)

    def test_synthetic_relocation(self):
        # header + 4 code words + reloc table, linked as module tag 0x860
        code = [
            mips.lui("t0", 0x8601),  # HI16/LO16 -> 0x86008FF0 (lo is negative)
            mips.addiu("t0", "t0", 0x8FF0 - 0x10000),
            mips.jal(0x86000030),
            0x86000020,  # data pointer
        ]
        relocs = [(5 << 24) | 0x20, (6 << 24) | 0x24, (4 << 24) | 0x28, (2 << 24) | 0x2C]
        body = mips.words_to_bytes(code)
        table = struct.pack(">I", len(relocs)) + mips.words_to_bytes(relocs)
        reloc_off = 0x20 + len(body)
        header = (
            mips.words_to_bytes([mips.j(0x86000020), 0])
            + b"FRAGMENT"
            + struct.pack(">4I", 0x20, reloc_off, reloc_off + len(table), reloc_off + 0x40)
        )
        blob = header + body + table
        frag = fragment.parse(blob)
        self.assertEqual((frag.tag, frag.index, len(frag.relocs)), (0x860, 0x50, 4))
        base = 0x8023C000
        image = fragment.relocate(blob, frag, fragment.resolver_from_bases({0x860: base}))
        words = mips.bytes_to_words(image[:reloc_off])
        addr = base + 0x8FF0
        self.assertEqual(words[8] & 0xFFFF, ((addr >> 16) + ((addr >> 15) & 1)) & 0xFFFF)
        self.assertEqual(words[9] & 0xFFFF, addr & 0xFFFF)
        self.assertEqual(mips.decode_jump_target(words[10], base), base + 0x30)
        self.assertEqual(words[11], base + 0x20)
        self.assertEqual(image[reloc_off:], bytes(0x40))


class Mips(unittest.TestCase):
    def test_known_encodings(self):
        # Taken from the public MIPS instruction set reference.
        self.assertEqual(mips.jal(0x80000400), 0x0C000100)
        self.assertEqual(mips.j(0x80000400), 0x08000100)
        self.assertEqual(mips.lui("t0", 0x8008), 0x3C088008)
        self.assertEqual(mips.addiu("sp", "sp", -0x18), 0x27BDFFE8)
        self.assertEqual(mips.ori("t1", "t1", 0x5E30), 0x35295E30)
        self.assertEqual(mips.jr("ra"), 0x03E00008)
        self.assertEqual(mips.sw("ra", 0x14, "sp"), 0xAFBF0014)
        self.assertEqual(mips.lw("ra", 0x14, "sp"), 0x8FBF0014)
        self.assertEqual(mips.nop(), 0)
        self.assertEqual(mips.li32("t9", 0x807F0000), [0x3C19807F, 0x37390000])

    def test_range_checks(self):
        with self.assertRaises(ValueError):
            mips.jal(0x807F0000, pc=0x90000000)
        with self.assertRaises(ValueError):
            mips.j(0x80000402)
        with self.assertRaises(ValueError):
            mips.addiu("t0", "t0", 0x8000)
        mips.jal(0x807F0000, pc=0x80001000)  # same 256 MB region: fine


if __name__ == "__main__":
    unittest.main()
