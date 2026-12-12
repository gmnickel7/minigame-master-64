"""The patcher app's logic (patcher/core.py and patcher/cli.py), without a window.

ROM-dependent tests skip without STADIUM_ROM_DIR.  The prebuilt-payload test
also needs the MIPS compiler (it compiles, copies, then builds both ways).
"""

from __future__ import annotations

import io
import json
import os
import shutil
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from builder import payload
from patcher import cli, core
from tests import support


class TempDir(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="mm64-patcher-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)


class CheckRomWithoutRoms(TempDir):
    def test_missing_file(self):
        result = core.check_rom(self.tmp / "nope.z64")
        self.assertFalse(result.ok)
        self.assertIsNone(result.slot)
        self.assertIn("open", result.headline)

    def test_small_file(self):
        path = self.tmp / "small.z64"
        path.write_bytes(b"\x80\x37\x12\x40" + bytes(100))
        result = core.check_rom(path)
        self.assertFalse(result.ok)
        self.assertEqual(result.headline, "Not a Pokémon Stadium ROM")

    def test_not_n64(self):
        path = self.tmp / "zeros.z64"
        path.write_bytes(bytes(0x200000))
        result = core.check_rom(path)
        self.assertFalse(result.ok)
        self.assertEqual(result.headline, "Not an N64 ROM")

    def test_unknown_n64(self):
        path = self.tmp / "other.z64"
        data = bytearray(0x200000)
        data[:4] = bytes.fromhex("80371240")
        data[0x20:0x2A] = b"SOME  GAME"
        data[0x3B:0x3F] = b"NXXE"
        path.write_bytes(bytes(data))
        result = core.check_rom(path)
        self.assertFalse(result.ok)
        self.assertEqual(result.headline, "Unknown or modified ROM")
        self.assertIn("NXXE", result.detail)

    def test_find_roms_ignores_other_files(self):
        (self.tmp / "a.txt").write_text("x")
        (self.tmp / "b.z64").write_bytes(bytes(0x1000))
        self.assertEqual(core.find_roms([self.tmp, self.tmp / "missing"]), {})


class Prebuilt(TempDir):
    def test_use_prebuilt_rejects_incomplete_folder(self):
        with self.assertRaises(payload.PayloadError):
            payload.use_prebuilt(self.tmp)
        self.assertFalse(payload.PREBUILT)


class OutputPath(TempDir):
    def test_default_follows_inputs(self):
        self.assertEqual(
            core.default_output(None, str(self.tmp / "s2.n64")),
            self.tmp.resolve() / core.OUTPUT_NAME,
        )
        self.assertEqual(
            core.default_output(str(self.tmp / "s1.z64"), None),
            self.tmp.resolve() / core.OUTPUT_NAME,
        )

    def test_problems(self):
        rom_in = self.tmp / "s1.z64"
        self.assertIn("overwrite", core.output_problem(rom_in, [str(rom_in)]))
        self.assertIn(".z64", core.output_problem(self.tmp / "out.n64", []))
        self.assertIn("doesn't exist", core.output_problem(self.tmp / "no" / "o.z64", []))
        self.assertIsNone(core.output_problem(self.tmp / "o.z64", [str(rom_in)]))

    def test_never_inside_the_repository(self):
        inside = core.ROOT / "builder" / "x.z64"
        self.assertIsNotNone(core.output_problem(inside, []))


class Settings(TempDir):
    def test_round_trip(self):
        old = os.environ.get("APPDATA")
        os.environ["APPDATA"] = str(self.tmp)
        try:
            self.assertEqual(core.load_settings(), {})
            core.save_settings({"s1": "a"})
            self.assertEqual(core.load_settings(), {"s1": "a"})
            core.settings_path().write_text("[not a dict]")
            self.assertEqual(core.load_settings(), {})
        finally:
            if old is None:
                os.environ.pop("APPDATA")
            else:
                os.environ["APPDATA"] = old


class Cli(TempDir):
    def test_needs_all_paths(self):
        with redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(["--stadium1", "x"]), 2)

    def test_refuses_wrong_inputs_and_reports(self):
        junk = self.tmp / "junk.z64"
        junk.write_bytes(bytes(0x200000))
        report = self.tmp / "r.json"
        log = self.tmp / "log.txt"
        with redirect_stdout(io.StringIO()):
            code = cli.main(
                [
                    "--stadium1",
                    str(junk),
                    "--stadium2",
                    str(junk),
                    "--out",
                    str(self.tmp / "o.z64"),
                    "--report",
                    str(report),
                    "--log",
                    str(log),
                ]
            )
        self.assertEqual(code, 1)
        data = json.loads(report.read_text())
        self.assertIsNone(data["result"])
        self.assertIn("not the two supported ROMs", data["error"])
        self.assertIn("error:", log.read_text())
        self.assertFalse((self.tmp / "o.z64").exists())


class WithRoms(TempDir):
    def setUp(self):
        super().setUp()
        self.s1 = support.get_rom("s1_v10")
        self.s2 = support.get_rom("s2")

    def test_check_and_slot(self):
        a, b = core.check_rom(self.s1.path), core.check_rom(self.s2.path)
        self.assertTrue(a.ok and b.ok)
        self.assertEqual((a.slot, b.slot), (core.SLOT_S1, core.SLOT_S2))
        self.assertEqual(a.sha1, self.s1.sha1)

    def test_v12_is_named(self):
        try:
            v12 = support.get_rom("s1_v12")
        except unittest.SkipTest:
            self.skipTest("v1.2 not available")
        result = core.check_rom(v12.path)
        self.assertFalse(result.ok)
        self.assertEqual(result.slot, core.SLOT_S1)
        self.assertIn("v1.2", result.headline)

    def test_find_roms(self):
        for r in (self.s1, self.s2):
            os.symlink(r.path, self.tmp / Path(r.path).name)
        found = core.find_roms([self.tmp])
        self.assertEqual(set(found), {core.SLOT_S1, core.SLOT_S2})

    def test_prebuilt_build_matches_compiled_build(self):
        """The app's prebuilt-payload path gives the same bytes as build.py."""
        import importlib.util

        import build

        spec = importlib.util.spec_from_file_location(
            "prebuild_payloads", core.ROOT / "tools" / "prebuild_payloads.py"
        )
        prebuild_payloads = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(prebuild_payloads)
        if shutil.which(os.environ.get("CROSS", "mips-linux-gnu-") + "gcc") is None:
            self.skipTest("no MIPS compiler")
        compiled, _ = build.build(self.s1, self.s2, log=lambda *_: None)
        shipped = self.tmp / "payloads"
        prebuild_payloads.prebuild(shipped)
        saved = (payload.BUILD_DIR, payload.PREBUILT)
        try:
            payload.use_prebuilt(shipped)
            out = self.tmp / "out.z64"
            result = core.run_build(
                core.check_rom(self.s1.path), core.check_rom(self.s2.path), out, log=lambda *_: None
            )
        finally:
            payload.BUILD_DIR, payload.PREBUILT = saved
        self.assertEqual(out.read_bytes(), compiled)
        self.assertEqual(result.sha1, core.rom.sha1(compiled))
        self.assertFalse((self.tmp / "out.z64.part").exists())


if __name__ == "__main__":
    unittest.main()
