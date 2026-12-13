import contextlib
import io
import struct
import tempfile
import unittest
from pathlib import Path

import build
from builder import art_s1, control_block, crc, hooks, payload, resident, rom
from tests.support import get_rom


def have_payload():
    try:
        resident.build_payloads()
        return True
    except payload.PayloadError:
        return False


C_ROLE = control_block.CB_ROLE


class ControlBlock(unittest.TestCase):
    def test_template_layout(self):
        cb = control_block.template(0x4001000, 0x1000, rom_base_s1=0x4000000, build_flags=1)
        self.assertEqual(len(cb), 0x80)
        self.assertEqual(struct.unpack_from(">IHH", cb), (0x534D4631, 2, 0x80))
        self.assertEqual(struct.unpack_from(">3I", cb, 0x08), (0, 0x4001000, 0x1000))
        self.assertEqual(struct.unpack_from(">3I", cb, 0x14), (0, 0x4000000, 0))
        self.assertEqual(struct.unpack_from(">I", cb, 0x28)[0], 1)

    def test_header_offsets_match_python(self):
        """The offsets written in control_block.h comments are the ones Python uses."""
        text = (Path(build.REPO) / "payload/include/control_block.h").read_text()
        for field, off in (
            ("boot_rom", 0x08),
            ("rom_base", 0x14),
            ("extent_table_rom", 0x20),
            ("build_flags", 0x28),
            ("role", C_ROLE),
            ("checksum", 0x7C),
            ("host_engine", control_block.CB_HOST_ENGINE),
            ("native_id", control_block.CB_NATIVE_ID),
            ("port", control_block.CB_PORT),
            ("status", control_block.CB_STATUS),
            ("placing", control_block.CB_PLACING),
            ("native_result", control_block.CB_NATIVE_RESULT),
            ("winner", control_block.CB_WINNER),
            ("mode", control_block.CB_MODE),
            ("return_menu", control_block.CB_RETURN_MENU),
            ("return_reason", control_block.CB_RETURN_REASON),
        ):
            self.assertRegex(text, r"/\* 0x%02X \*/ \w+\s+%s\b" % (off, field))
        for name in (
            "CB_RETURN_MINIGAME_MASTER",
            "CB_EXIT_BACK",
            "CB_EXIT_QUIT",
            "CB_S1_MODE_WHOS_THE_BEST",
            "CB_ROLE_MODE_ENTRY",
        ):
            self.assertRegex(text, r"#define %s\s+%d\b" % (name, getattr(control_block, name)))
        self.assertRegex(text, r"#define CB_VERSION\s+%d\b" % control_block.VERSION)
        for name in (
            "SWITCHER_BASE",
            "RESIDENT_S1_BASE",
            "RESIDENT_S2_BASE",
            "RESIDENT_END",
            "CONTROL_BLOCK_ADDR",
            "SWITCHER_STATE_ADDR",
            "PARK_BASE",
            "PARK_LIMIT",
            "RESIDENT_S1_EXTENTS",
        ):
            self.assertRegex(text, r"#define %s\s+0x%08X\b" % (name, getattr(control_block, name)))

    def test_state_offsets_match_python(self):
        text = (Path(build.REPO) / "payload/include/switcher_state.h").read_text()
        for name in (
            "ST_DEBUG_CMD",
            "ST_DEBUG_PORTS",
            "ST_DEBUG_DIFF",
            "ST_PARKED",
            "ST_PARK_BYTES",
            "ST_QUIET_FLAGS",
            "ST_DEBUG_RESULT",
            "ST_CALLS",
            "ST_HASH_PARK",
            "ST_HASH_RESUME",
        ):
            self.assertRegex(text, r"#define %s\s+0x%03X\b" % (name, getattr(control_block, name)))

    def test_engine_config(self):
        rec = control_block.engine_config(
            0x1000, 0x80077174, 0x80000400, 0x800851A0, ai_dacrate=0x5F0, ai_bitrate=0xF
        )
        self.assertEqual(
            struct.unpack(">8I", rec),
            (0x1000, 0x80077174, 0x80000400, 0x800851A0, 0x80400000, 0x5F0, 0xF, 0),
        )
        with self.assertRaises(ValueError):  # nothing left out: 4 MB does not fit
            control_block.engine_config(0x1000, 0x80000400, 0x80000400, 0x80000400)
        blob = control_block.config({2: rec})
        self.assertEqual(len(blob), 0x60)
        self.assertEqual(blob[0x40:], rec)
        self.assertFalse(any(blob[:0x40]))


class HookTables(unittest.TestCase):
    def test_switcher_tables_parse(self):
        tables = Path(build.REPO) / "tables"
        for name in ("s1_hooks.json", "s2_switcher_hooks.json", "debug_trigger_s2.json"):
            table = hooks.load_table(tables / name)
            self.assertTrue(table.hooks, name)

    def test_installer_words(self):
        """The installer's branch and jump targets are what the comments say."""
        table = hooks.load_table(Path(build.REPO) / "tables" / "s2_switcher_hooks.json")
        hook = {h.name: h for h in table.hooks}["s2_switcher_installer"]
        words = hooks.assemble(hook, {})
        base = hook.vaddr
        cfg = resident.load_config()["engines"]["s2"]
        resume = int(cfg["entry"], 16)
        self.assertEqual(len(words), 24)
        self.assertEqual(words[6] >> 16, 0x1500)  # bnez t0,go
        self.assertEqual(6 + 1 + (words[6] & 0xFFFF), 12)  # go = the PI writes
        self.assertEqual(words[17], 0x15C0FFFD)  # bnez t6, wait
        self.assertEqual(words[19], 0x01E0F809)  # jalr t7
        # t7 = 0x807F0000 | 0x18 (SWITCHER_INIT) or 0x80200000 | 0x18 (no-Pak screen)
        self.assertEqual(words[5], 0x3C0F0000 | (control_block.SWITCHER_INIT >> 16))
        self.assertEqual(words[18], 0x35EF0000 | (control_block.SWITCHER_INIT & 0xFFFF))
        self.assertEqual(words[11], 0x3C0F0000 | (resident.NOPAK_BASE >> 16))
        self.assertEqual(
            words[8], 0x3C0B0000 | (resident.NOPAK_BASE >> 16 & 0x1FFF)
        )  # PI DRAM address
        self.assertEqual(words[9] & 0xFFFF, resident.NOPAK_OFFSET)
        self.assertEqual(words[10] & 0xFFFF, 0x800 - 1)
        self.assertEqual(words[3] & 0xFFFF, control_block.RESIDENT_SIZE - 1)
        self.assertEqual((resume - base) // 4, 21)
        self.assertEqual(words[21:24], [0x3C08800A, 0x08000102, 0x3C090008])
        entry = {h.name: h for h in table.hooks}["s2_switcher_entry"]
        self.assertEqual(entry.expect, (0x3C08800A, 0x3C090008))
        self.assertEqual(
            hooks.assemble(entry, {}), [0x08000000 | (base >> 2 & 0x3FFFFFF), 0x3C088000]
        )  # lui t0,0x8000 in the delay slot

    def test_merge_drops_identical_and_rejects_overlap(self):
        doc = {
            "rom": "s2",
            "hooks": [
                {
                    "name": "a",
                    "what": "",
                    "confirmed": "",
                    "vaddr": "0x80003340",
                    "expect": ["0x0C01E858"],
                    "replace": ["0x3C020040"],
                }
            ],
        }
        same = hooks.parse_table(doc, "one")
        again = hooks.parse_table(doc, "two")
        merged = build._merge_tables([same, again], "s2")
        self.assertEqual(len(merged.hooks), 1)
        doc2 = {"rom": "s2", "hooks": [dict(doc["hooks"][0], name="b", replace=["nop"])]}
        with self.assertRaises(build.BuildError):
            build._merge_tables([same, hooks.parse_table(doc2, "three")], "s2")


def _unhooked(image: bytes, manifest: dict, s1, s2):
    """Copies of the output with every hooked word, repointed archive entry
    and header field put back to the source bytes: (Stadium 2 view, Stadium 1
    view).  The Stadium 1 view undoes the Stadium 1 hooks at their output
    offsets (dev: 0x4000000 + offset; release: through the mapping)."""
    from builder import sprites

    tables = build._hook_tables({"s1_v10", "s2"})
    s2v = bytearray(image)
    table = build._merge_tables(tables, "s2")
    for hook in table.hooks:
        span = slice(hook.rom_offset, hook.rom_offset + 4 * len(hook.expect))
        s2v[span] = s2.data[span]
    s2v[0x10:0x18] = s2.data[0x10:0x18]
    s2v[0x20:0x34] = s2.data[0x20:0x34]
    # repointed directory entries: every entry that differs must point at a
    # placed art blob
    for archive in (sprites.SPRITE_ARCHIVE_ROM, 0x1D70000):
        count = struct.unpack_from(">I", s2.data, archive + 12)[0]
        for i in range(count):
            f = sprites.archive_entry_field(archive, i)
            if s2v[f : f + 8] != s2.data[f : f + 8]:
                off, size = struct.unpack_from(">2I", s2v, f)
                dst = (archive + off) & 0xFFFFFFFF
                assert {"rom": "0x%X" % dst, "size": size} in [
                    {"rom": a["rom"], "size": a["size"]} for a in manifest["art"]
                ], (archive, i)
                s2v[f : f + 8] = s2.data[f : f + 8]
    s1v = bytearray(image)
    table = build._merge_tables(tables, "s1_v10")
    if manifest["layout"] == "dev-96mb":

        def loc(o):
            return 0x4000000 + o
    else:
        triples = [tuple(int(x, 16) for x in t) for t in manifest["fit"]["mapping"]]

        def loc(o):
            for s, e, d in triples:
                if s <= o < e:
                    return d + o - s
            raise AssertionError("hook site 0x%X not mapped" % o)

    for hook in table.hooks:
        at = loc(hook.rom_offset)
        s1v[at : at + 4 * len(hook.expect)] = s1.data[
            hook.rom_offset : hook.rom_offset + 4 * len(hook.expect)
        ]
    return s2v, s1v


def _assert_s2_regions(test, s2v: bytes, manifest: dict, s2_data: bytes):
    n = 0
    for r in manifest["regions"]:
        if r["name"] != "s2":
            continue
        a, b = int(r["start"], 16), int(r["end"], 16)
        test.assertEqual(s2v[a:b], s2_data[a:b], r)
        n += b - a
    return n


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
        self.assertEqual(h.name, "MINIGAME MASTER 64")
        self.assertEqual(h.game_code, "NP3E")
        self.assertEqual(crc.cic6103_checksum(self.image), (h.crc1, h.crc2))
        self.assertEqual(self.image[0x40:0x1000], self.s2.data[0x40:0x1000])

    def test_contents(self):
        cbm = control_block
        res = int(self.manifest["resident"]["rom"], 16)
        self.assertEqual(res, build.SWITCHER_ROM)
        # Everything outside the hooked words, the art and the padding the
        # resident image lives in is the two games, byte for byte.
        s2_image, s1_image = _unhooked(self.image, self.manifest, self.s1, self.s2)
        _assert_s2_regions(self, s2_image, self.manifest, self.s2.data)
        self.assertEqual(bytes(s1_image[0x4000000:]), self.s1.data)
        # Resident image: switcher with template and configuration, Stadium 1 payload.
        switcher, s1_payload = payload.load("switcher"), payload.load("s1")
        image = self.image[res : res + cbm.RESIDENT_SIZE]
        self.assertEqual(image[:0x20], switcher.data[:0x20])
        cb = image[cbm.TEMPLATE_OFFSET : cbm.TEMPLATE_OFFSET + cbm.SIZE]
        ext = int(self.manifest["resident"]["extent_rom"], 16)
        self.assertEqual(
            cb,
            cbm.template(
                0x4001000,
                0x1000,
                rom_base_s1=0x4000000,
                extent_table_rom=ext,
                extent_count=1,
                build_flags=cbm.BUILD_DEV_96MB,
            ),
        )
        self.assertEqual(
            struct.unpack_from(">8I", image, cbm.CONFIG_OFFSET + 0x20)[:2], (0x4001000, 0x80000400)
        )
        self.assertEqual(
            struct.unpack_from(">8I", image, cbm.CONFIG_OFFSET + 0x40)[:2], (0x1000, 0x80077174)
        )
        at = cbm.RESIDENT_S1_BASE - cbm.RESIDENT_BASE
        s1_art = next(a for a in self.manifest["art"] if a["name"] == art_s1.ASSET_NAME)
        s1_payload = art_s1.configure(s1_payload, int(s1_art["rom"], 16), s1_art["size"])
        self.assertEqual(image[at : at + len(s1_payload.data)], s1_payload.data)
        art = int(s1_art["rom"], 16)
        self.assertEqual(
            self.image[art : art + s1_art["size"]],
            art_s1.build_select_art(self.s1.data, self.s2.data, payload.load_overlay("s1")),
        )
        at = cbm.RESIDENT_S2_BASE - cbm.RESIDENT_BASE
        self.assertEqual(image[at + 0x38 : at + 0x3C], b"S2MG")
        # No-Pak screen: where the 4 MB branch of the installer reads it.
        nopak = payload.load("nopak")
        self.assertEqual(
            image[resident.NOPAK_OFFSET : resident.NOPAK_OFFSET + len(nopak.data)], nopak.data
        )
        self.assertEqual(nopak.data[:4], b"NOPK")
        self.assertLessEqual(len(switcher.data), resident.NOPAK_OFFSET)
        # Dev layout: one extent, all of Stadium 1 at 0x4000000.
        self.assertEqual(struct.unpack_from(">4I", self.image, ext), (1, 0, 0x2000000, 0x4000000))
        self.assertFalse(self.manifest["debug_trigger"])

    def test_debug_trigger_is_opt_in(self):
        image, manifest = build.build_dev(self.s1, self.s2, log=lambda *_: None, debug_trigger=True)
        self.assertTrue(manifest["debug_trigger"])
        self.assertIn("debug_trigger_s2_launcher_loop", manifest["hooks"]["s2"])
        self.assertNotIn("debug_trigger_s2_launcher_loop", self.manifest["hooks"]["s2"])
        off = 0x80072994 - 0x80000400 + 0x1000
        self.assertEqual(self.image[off : off + 4], self.s2.data[off : off + 4])
        self.assertNotEqual(image[off : off + 4], self.s2.data[off : off + 4])

    def test_deterministic(self):
        again, manifest = build.build_dev(self.s1, self.s2, log=lambda *_: None)
        self.assertEqual(rom.sha1(again), rom.sha1(self.image))
        self.assertEqual(manifest, self.manifest)

    def test_no_overlapping_regions(self):
        spans = sorted((int(r["start"], 16), int(r["end"], 16)) for r in self.manifest["regions"])
        for (_, end), (start, _) in zip(spans, spans[1:], strict=False):
            self.assertLessEqual(end, start)


class ReleaseBuild(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.s1 = get_rom("s1_v10")
        cls.s2 = get_rom("s2")
        if not have_payload():
            raise unittest.SkipTest("payload not built and no MIPS compiler available")
        cls.image, cls.manifest = build.build_release(cls.s1, cls.s2, log=lambda *_: None)

    def test_size_and_header(self):
        self.assertEqual(len(self.image), 64 * 1024 * 1024)
        h = rom.parse_header(self.image)
        self.assertEqual(h.name, "MINIGAME MASTER 64")
        self.assertEqual(h.game_code, "NP3E")
        self.assertEqual(crc.cic6103_checksum(self.image), (h.crc1, h.crc2))
        self.assertEqual(self.image[0x40:0x1000], self.s2.data[0x40:0x1000])

    def test_stadium2_kept_and_stadium1_fitted(self):
        from builder import fit

        s2v, s1v = _unhooked(self.image, self.manifest, self.s1, self.s2)
        kept = _assert_s2_regions(self, s2v, self.manifest, self.s2.data)
        self.assertGreater(kept, 50 * 1024 * 1024)
        plan = fit.plan_from_tables(
            build.TABLES, extras=[(a["name"], a["size"], 16) for a in self.manifest["art"]]
        )
        self.assertEqual(
            [["0x%X" % x for x in t] for t in plan.triples()], self.manifest["fit"]["mapping"]
        )
        for s, e, d in plan.triples():
            self.assertEqual(bytes(s1v[d : d + e - s]), self.s1.data[s:e], hex(s))
        # extent table where the switcher reads it, count in the template
        ext = int(self.manifest["resident"]["extent_rom"], 16)
        self.assertEqual(self.image[ext : ext + 4 + 12 * len(plan.triples())], plan.mapping_table())
        cbm = control_block
        res = int(self.manifest["resident"]["rom"], 16)
        cb = self.image[res + cbm.TEMPLATE_OFFSET : res + cbm.TEMPLATE_OFFSET + cbm.SIZE]
        self.assertEqual(
            cb,
            cbm.template(
                plan.boot_rom_s1, 0x1000, extent_table_rom=ext, extent_count=len(plan.triples())
            ),
        )
        self.assertEqual(
            struct.unpack_from(">I", self.image, res + cbm.CONFIG_OFFSET + 0x20)[0],
            plan.boot_rom_s1,
        )
        self.assertEqual(self.manifest["build_flags"], 0)

    def test_payloads_and_art_in_place(self):
        from builder import art_assets, quiz, s2_payload

        cbm = control_block
        res = int(self.manifest["resident"]["rom"], 16)
        at = res + cbm.RESIDENT_S2_BASE - cbm.RESIDENT_BASE
        blob = self.image[at : at + self.manifest["payloads"]["s2"]["size"]]
        self.assertEqual(blob[0x38:0x3C], s2_payload.S2_PAYLOAD_MARKER)
        sym = {k: int(v, 16) for k, v in self.manifest["s2_symbols"].items()}

        def off(name):
            return sym[name] - s2_payload.S2_PAYLOAD_BASE

        self.assertEqual(blob[off("s2_cfg_champion_games")], 21)
        self.assertEqual(blob[off("s2_cfg_hand_pick_games")], 21)
        code = art_assets.select_page_code()
        self.assertEqual(
            self.image[art_assets.SELECT_CODE_ROM : art_assets.SELECT_CODE_ROM + len(code)], code
        )
        qz = quiz.gen1_assets(self.s2.data)
        assets = (
            art_assets.menu_assets(self.s2.data)
            + art_assets.select_page_assets(self.s1.data, self.s2.data)
            + [qz.text]
        )
        # the archive assets, Stadium 1's select art (builder/art_s1.py), then
        # the Gen 1 question archive, whose range the S2 payload holds
        self.assertEqual(len(assets) + 2, len(self.manifest["art"]))
        q = self.manifest["art"][-1]
        start = int(q["rom"], 16)
        self.assertEqual(self.image[start : start + len(qz.archive)], qz.archive)
        rng = blob[off("s2_quiz_gen1_rom") : off("s2_quiz_gen1_rom") + 8]
        self.assertEqual(
            rng, start.to_bytes(4, "big") + (start + len(qz.archive)).to_bytes(4, "big")
        )
        for a, m in zip(assets, self.manifest["art"], strict=False):
            dst = int(m["rom"], 16)
            self.assertEqual(self.image[dst : dst + len(a.data)], a.data, a.name)

    def test_debug_variant(self):
        image, manifest = build.build_release(self.s1, self.s2, log=lambda *_: None, debug=True)
        self.assertEqual(manifest["build_flags"], control_block.BUILD_DEBUG)
        self.assertNotIn("debug_trigger_s2_launcher_loop", manifest["hooks"]["s2"])
        self.assertNotEqual(rom.sha1(image), self.manifest["sha1"])

    def test_deterministic(self):
        again, manifest = build.build_release(self.s1, self.s2, log=lambda *_: None)
        self.assertEqual(rom.sha1(again), self.manifest["sha1"])
        self.assertEqual(manifest, self.manifest)

    def test_no_overlapping_regions(self):
        spans = sorted((int(r["start"], 16), int(r["end"], 16)) for r in self.manifest["regions"])
        for (_, end), (start, _) in zip(spans, spans[1:], strict=False):
            self.assertLessEqual(end, start)


class Cli(unittest.TestCase):
    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = build.main(list(args))
        return code, out.getvalue(), err.getvalue()

    def test_refuses_to_write_into_repo(self):
        code, _, err = self.run_cli(
            "--stadium1", "a", "--stadium2", "b", "--out", str(Path(build.REPO) / "combined.z64")
        )
        self.assertEqual(code, 1)
        self.assertIn("refusing to write a ROM inside the repository", err)

    def test_rejects_wrong_rom(self):
        with tempfile.TemporaryDirectory() as tmp:
            junk = Path(tmp) / "junk.z64"
            junk.write_bytes(rom.Z64_MAGIC + bytes(0x1000))
            code, _, err = self.run_cli(
                "--stadium1",
                str(junk),
                "--stadium2",
                str(junk),
                "--out",
                str(Path(tmp) / "o.z64"),
                "--dev-96mb",
            )
            self.assertEqual(code, 1)
            self.assertIn("not a supported Stadium 1 ROM", err)
            self.assertFalse((Path(tmp) / "o.z64").exists())

    def test_swapped_inputs_and_byte_order(self):
        s1, s2 = get_rom("s1_v10"), get_rom("s2")
        if not have_payload():
            raise unittest.SkipTest("payload not built")
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "o.z64"
            code, _, err = self.run_cli(
                "--stadium1", s2.path, "--stadium2", s1.path, "--out", str(out), "--dev-96mb"
            )
            self.assertEqual(code, 1)
            self.assertIn("not accepted as the Stadium 1 input", err)
            # A little-endian copy of Stadium 1 with a misleading name still works.
            odd = Path(tmp) / "stadium.v64"
            odd.write_bytes(rom.from_z64(s1.data, "n64"))
            code, text, err = self.run_cli(
                "--stadium1", str(odd), "--stadium2", s2.path, "--out", str(out), "--dev-96mb"
            )
            self.assertEqual(code, 0, err)
            self.assertIn("converted from n64 order", text)
            expected, _ = build.build_dev(s1, s2, log=lambda *_: None)
            self.assertEqual(rom.sha1(out.read_bytes()), rom.sha1(expected))

    def test_default_is_the_release_build(self):
        s1, s2 = get_rom("s1_v10"), get_rom("s2")
        if not have_payload():
            raise unittest.SkipTest("payload not built")
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "o.z64"
            code, text, err = self.run_cli(
                "--stadium1", s1.path, "--stadium2", s2.path, "--out", str(out)
            )
            self.assertEqual(code, 0, err)
            self.assertEqual(out.stat().st_size, 64 * 1024 * 1024)
            self.assertIn("SHA-1", text)
            expected, _ = build.build_release(s1, s2, log=lambda *_: None)
            self.assertEqual(rom.sha1(out.read_bytes()), rom.sha1(expected))


if __name__ == "__main__":
    unittest.main()
