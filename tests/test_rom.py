import tempfile
import unittest
from pathlib import Path

from builder import crc, rom
from tests.support import get_rom


def fake_rom(size=0x1000):
    data = bytearray(size)
    data[0:4] = rom.Z64_MAGIC
    data[0x20:0x34] = b"TEST ROM".ljust(20)
    data[0x3B:0x3F] = b"NTSE"
    for i in range(0x40, size):
        data[i] = (i * 7 + (i >> 8)) & 0xFF
    return bytes(data)


class ByteOrder(unittest.TestCase):
    def test_detect_and_normalise(self):
        z = fake_rom()
        for order in ("z64", "v64", "n64"):
            raw = rom.from_z64(z, order)
            self.assertEqual(rom.detect_byte_order(raw), order)
            self.assertEqual(rom.to_z64(raw), z)

    def test_magic_bytes(self):
        z = fake_rom()
        self.assertEqual(rom.from_z64(z, "v64")[:4], bytes.fromhex("37804012"))
        self.assertEqual(rom.from_z64(z, "n64")[:4], bytes.fromhex("40123780"))

    def test_not_a_rom(self):
        with self.assertRaises(rom.RomError):
            rom.detect_byte_order(b"PK\x03\x04 this is a zip")

    def test_extension_is_ignored(self):
        z = fake_rom()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "mislabelled.n64"      # v64 data, .n64 name
            path.write_bytes(rom.from_z64(z, "v64"))
            loaded = rom.load_rom(path)
            self.assertEqual(loaded.source_order, "v64")
            self.assertEqual(loaded.data, z)

    def test_header(self):
        h = rom.parse_header(fake_rom())
        self.assertEqual((h.name, h.game_code), ("TEST ROM", "NTSE"))


class HashRejection(unittest.TestCase):
    def test_unknown_rom_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "x.z64"
            path.write_bytes(fake_rom())
            with self.assertRaises(rom.RomError) as ctx:
                rom.load_supported(path, rom.ACCEPTED_STADIUM1, "Stadium 1")
            self.assertIn("not a supported", str(ctx.exception))
            self.assertIn("ed7bef5a306f88c0a6e96b15e71fee2ef32058f3", str(ctx.exception))

    def test_missing_file(self):
        with self.assertRaises(rom.RomError):
            rom.load_rom("/nonexistent/rom.z64")

    def test_one_changed_byte_is_rejected(self):
        good = get_rom("s2")
        data = bytearray(good.data)
        data[0x2000000] ^= 1
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "x.z64"
            path.write_bytes(data)
            with self.assertRaises(rom.RomError):
                rom.load_supported(path, rom.ACCEPTED_STADIUM2, "Stadium 2")

    def test_wrong_slot_is_rejected(self):
        s2 = get_rom("s2")
        with self.assertRaises(rom.RomError) as ctx:
            rom.load_supported(s2.path, rom.ACCEPTED_STADIUM1, "Stadium 1")
        self.assertIn("not accepted", str(ctx.exception))

    def test_v12_is_recognised_but_not_accepted(self):
        v12 = get_rom("s1_v12")
        with self.assertRaises(rom.RomError):
            rom.load_supported(v12.path, rom.ACCEPTED_STADIUM1, "Stadium 1")


class Checksum(unittest.TestCase):
    def check(self, key):
        r = get_rom(key)
        self.assertEqual(crc.cic6103_checksum(r.data), (r.known.crc1, r.known.crc2))
        self.assertEqual(crc.header_checksum(r.data), (r.known.crc1, r.known.crc2))
        self.assertEqual(rom.md5(r.data), r.known.md5)
        h = r.header
        self.assertEqual((h.game_code, h.revision), (r.known.game_code, r.known.revision))

    def test_stadium1_v10(self):
        self.check("s1_v10")

    def test_stadium1_v12(self):
        self.check("s1_v12")

    def test_stadium2(self):
        self.check("s2")

    def test_v12_exercises_the_equal_case(self):
        """The commonly copied routine (t2 > d) gets CRC2 wrong for v1.2 only."""
        r = get_rom("s1_v12")
        wrong = crc.cic6103_checksum(r.data, strict_less=False)
        self.assertEqual(wrong[0], r.known.crc1)
        self.assertEqual(wrong[1], 0x9B8E6E56)
        self.assertNotEqual(wrong[1], r.known.crc2)

    def test_write_checksum(self):
        r = get_rom("s2")
        image = bytearray(r.data)
        image[0x10:0x18] = bytes(8)
        crc.write_checksum(image)
        self.assertEqual(bytes(image), r.data)


if __name__ == "__main__":
    unittest.main()
