import contextlib
import io
import shutil
import struct
import tempfile
import unittest
from pathlib import Path

import build
from builder import control_block, crc, payload, rom
from tests.support import get_rom


def have_payload():
    try:
        payload.build()
        payload.load("switcher")
        return True
    except payload.PayloadError:
        return False


class ControlBlock(unittest.TestCase):
    def test_template_layout(self):
        cb = control_block.template(0x4001000, 0x1000, rom_base_s1=0x4000000, build_flags=1)
        self.assertEqual(len(cb), 0x80)
        self.assertEqual(struct.unpack_from(">IHH", cb), (0x534D4631, 1, 0x80))
        self.assertEqual(struct.unpack_from(">3I", cb, 0x08), (0, 0x4001000, 0x1000))
        self.assertEqual(struct.unpack_from(">3I", cb, 0x14), (0, 0x4000000, 0))
        self.assertEqual(struct.unpack_from(">I", cb, 0x28)[0], 1)

    def test_header_offsets_match_python(self):
        """The offsets written in control_block.h comments are the ones Python uses."""
        text = (Path(build.REPO) / "payload/include/control_block.h").read_text()
        for field, off in (("boot_rom", 0x08), ("rom_base", 0x14), ("extent_table_rom", 0x20),
                           ("build_flags", 0x28), ("role", 0x30), ("checksum", 0x7C)):
            self.assertRegex(text, r"/\* 0x%02X \*/ \w+\s+%s\b" % (off, field))


class DevBuild(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.s1 = get_rom("s1_v10")
        cls.s2 = get_rom("s2")
        if not have_payload():
            raise unittest.SkipTest("payload not built and no MIPS compiler available")
        cls.image, cls.manifest = build.build_dev(cls.s1, cls.s2, log=lambda *_: None)

    def test_size_and_header(self):
        self.assertEqual(len(self.image), 96 * 1024 * 1024)
        h = rom.parse_header(self.image)
        self.assertEqual(h.name, "POKEMON STADIUM MINI")
        self.assertEqual(h.game_code, "NP3E")
        self.assertEqual(crc.cic6103_checksum(self.image), (h.crc1, h.crc2))
        self.assertEqual(self.image[0x40:0x1000], self.s2.data[0x40:0x1000])

    def test_contents(self):
        sw = build.SWITCHER_ROM
        if not self.manifest["hooks"]:
            # With no hook tables the two games are present byte for byte.
            self.assertEqual(self.image[0x40:sw], self.s2.data[0x40:sw])
            self.assertEqual(self.image[0x4000000:], self.s1.data)
        blob = payload.load("switcher").data
        self.assertEqual(self.image[sw:sw + 0x20], blob[:0x20])
        cb = self.image[sw + 0x20:sw + 0xA0]
        self.assertEqual(cb, control_block.template(0x4001000, 0x1000, rom_base_s1=0x4000000,
                                                    build_flags=control_block.BUILD_DEV_96MB))
        self.assertEqual(self.image[sw + 0xA0:sw + len(blob)], blob[0xA0:])

    def test_deterministic(self):
        again, manifest = build.build_dev(self.s1, self.s2, log=lambda *_: None)
        self.assertEqual(rom.sha1(again), rom.sha1(self.image))
        self.assertEqual(manifest, self.manifest)

    def test_no_overlapping_regions(self):
        spans = sorted((int(r["start"], 16), int(r["end"], 16)) for r in self.manifest["regions"])
        for (_, end), (start, _) in zip(spans, spans[1:]):
            self.assertLessEqual(end, start)


class Cli(unittest.TestCase):
    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = build.main(list(args))
        return code, out.getvalue(), err.getvalue()

    def test_refuses_to_write_into_repo(self):
        code, _, err = self.run_cli("--stadium1", "a", "--stadium2", "b",
                                    "--out", str(Path(build.REPO) / "combined.z64"))
        self.assertEqual(code, 1)
        self.assertIn("refusing to write a ROM inside the repository", err)

    def test_rejects_wrong_rom(self):
        with tempfile.TemporaryDirectory() as tmp:
            junk = Path(tmp) / "junk.z64"
            junk.write_bytes(rom.Z64_MAGIC + bytes(0x1000))
            code, _, err = self.run_cli("--stadium1", str(junk), "--stadium2", str(junk),
                                        "--out", str(Path(tmp) / "o.z64"), "--dev-96mb")
            self.assertEqual(code, 1)
            self.assertIn("not a supported Stadium 1 ROM", err)
            self.assertFalse((Path(tmp) / "o.z64").exists())

    def test_swapped_inputs_and_byte_order(self):
        s1, s2 = get_rom("s1_v10"), get_rom("s2")
        if not have_payload():
            raise unittest.SkipTest("payload not built")
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "o.z64"
            code, _, err = self.run_cli("--stadium1", s2.path, "--stadium2", s1.path,
                                        "--out", str(out), "--dev-96mb")
            self.assertEqual(code, 1)
            self.assertIn("not accepted as the Stadium 1 input", err)
            # A little-endian copy of Stadium 1 with a misleading name still works.
            odd = Path(tmp) / "stadium.v64"
            odd.write_bytes(rom.from_z64(s1.data, "n64"))
            code, text, err = self.run_cli("--stadium1", str(odd), "--stadium2", s2.path,
                                           "--out", str(out), "--dev-96mb")
            self.assertEqual(code, 0, err)
            self.assertIn("converted from n64 order", text)
            expected, _ = build.build_dev(s1, s2, log=lambda *_: None)
            self.assertEqual(rom.sha1(out.read_bytes()), rom.sha1(expected))

    def test_final_layout_not_implemented(self):
        s1, s2 = get_rom("s1_v10"), get_rom("s2")
        with tempfile.TemporaryDirectory() as tmp:
            code, _, err = self.run_cli("--stadium1", s1.path, "--stadium2", s2.path,
                                        "--out", str(Path(tmp) / "o.z64"))
            self.assertEqual(code, 1)
            self.assertIn("not implemented yet", err)


if __name__ == "__main__":
    unittest.main()
