#!/usr/bin/env python3
"""Emulator tests for the engine switcher and the Stadium 1 guest payload.

    python3 build.py --stadium1 S1 --stadium2 S2 --out DEV.z64 --dev-96mb \\
            --debug-trigger --manifest DEV.json
    python3 tools/switcher_tests.py --rom DEV.z64 --manifest DEV.json --out DIR TEST [options]

TEST is one of
    install       resident image, control block and configuration are in place
                  before the game starts; the game reaches its title
    install4mb    without an Expansion Pak the game boots and no switcher exists
    coldboot      Stadium 2 -> cold boot Stadium 1 (its intro plays) -> cold boot
                  Stadium 2 again
    guest         one guest call: --case N --ports HCCC --diff D
    games         all nine Stadium 1 games as guest calls in one session
    roundtrips    --count N guest calls in one session, low 4 MB hashed at park
                  and at resume, audio registers watched, then a native
                  Stadium 2 game is started from the resumed menu
    trap          an unmapped Stadium 1 cartridge read stops on the red screen
    reverse       Stadium 1 as host: parks, Stadium 2 runs, Stadium 1 resumes
    mode          mode entry: Stadium 1 Kids Club started from Stadium 2, and back

The ROM must be a --debug-trigger build: the tests start switches by writing a
command to the switcher state, which only the debug trigger reads.  Everything
written (screenshots, logs, savestates) goes to --out, which must be outside
the repository.  One emulator per process: run one TEST per invocation.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import struct
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "tools"))

import harness as H  # noqa: E402

from builder import control_block as C  # noqa: E402

CB = C.CONTROL_BLOCK_ADDR
ST = C.SWITCHER_STATE_ADDR
S2_CTX = 0x801291E0  # Stadium 2 mini-game context
S2_STATE = 0x8009DE94  # Stadium 2 gCurrentGameState
S1_STATE = 0x80075668  # Stadium 1 gCurrentGameState
S1_GAMES = {
    1: "Magikarp's Splash",
    2: "Clefairy Says",
    3: "Run, Rattata, Run",
    5: "Snore War",
    6: "Thundering Dynamo",
    9: "Sushi-Go-Round",
    13: "Ekans' Hoop Hurl",
    15: "Rock Harden",
    16: "Dig! Dig! Dig!",
}
G_FRAGMENTS = 0x800A58F0  # Stadium 1 gFragments[]: {vaddr, size}
F39 = 0x15  # game-select module slot
F2 = 0x68  # Kids Club module 0x878 slot
S1_VARS = 0x807FE600  # payload/src/s1/s1.h S1Vars
STATUS = {0: "IDLE", 1: "REQUESTED", 2: "RUNNING", 3: "DONE", 4: "ABORTED", 0x80: "ERROR"}


class Session:
    def __init__(self, args, **emu_kwargs):
        self.args = args
        self.out = Path(args.out).resolve()
        if REPO in self.out.parents or self.out == REPO:
            raise SystemExit("--out must be outside the repository")
        self.out.mkdir(parents=True, exist_ok=True)
        self.manifest = json.loads(Path(args.manifest).read_text())
        if not self.manifest.get("debug_trigger"):
            raise SystemExit("the ROM was not built with --debug-trigger")
        self.sym = {k: int(v, 16) for k, v in self.manifest["symbols"].items()}
        self.emu = H.Emulator(args.rom, emu_dir=args.emu_dir, **emu_kwargs)
        self.shots: list[str] = []
        self.failures: list[str] = []
        self.log_lines: list[str] = []

    # -- plumbing ----------------------------------------------------------
    def log(self, *parts):
        line = " ".join(str(p) for p in parts)
        print(line, flush=True)
        self.log_lines.append(line)

    def check(self, ok: bool, what: str):
        self.log("  %s  %s" % ("ok  " if ok else "FAIL", what))
        if not ok:
            self.failures.append(what)
        return ok

    def shot(self, name: str):
        path = str(self.out / (name + ".png"))
        self.emu.screenshot(path)
        self.shots.append(path)
        return path

    def sheet(self, name: str, paths=None, cols: int = 6):
        try:
            from PIL import Image
        except ImportError:
            return
        paths = paths or self.shots
        if not paths:
            return
        rows = (len(paths) + cols - 1) // cols
        im = Image.new("RGB", (cols * 320, rows * 240))
        for i, p in enumerate(paths):
            im.paste(Image.open(p).resize((320, 240)), ((i % cols) * 320, (i // cols) * 240))
        im.save(str(self.out / (name + ".png")))

    def finish(self, name: str) -> int:
        self.sheet(name + "_sheet")
        (self.out / (name + ".log")).write_text("\n".join(self.log_lines) + "\n")
        self.emu.close()
        print(
            "%s: %s" % (name, "PASS" if not self.failures else "FAIL: " + "; ".join(self.failures))
        )
        return 1 if self.failures else 0

    # -- state readers -----------------------------------------------------
    def cb(self) -> dict:
        d = self.emu.read(CB, C.SIZE)

        def u32(o):
            return struct.unpack_from(">I", d, o)[0]

        return dict(
            magic=u32(0),
            role=u32(C.CB_ROLE),
            host=d[C.CB_HOST_ENGINE],
            target=d[C.CB_TARGET_ENGINE],
            native=d[C.CB_NATIVE_ID],
            ports=list(d[C.CB_PORT : C.CB_PORT + 4]),
            diff=d[C.CB_DIFFICULTY],
            status=u32(C.CB_STATUS),
            placing=list(d[C.CB_PLACING : C.CB_PLACING + 4]),
            native_result=struct.unpack_from(">i", d, C.CB_NATIVE_RESULT)[0],
            switches=u32(C.CB_SWITCH_COUNT),
            last_error=u32(C.CB_LAST_ERROR),
            winner=list(d[C.CB_WINNER : C.CB_WINNER + 4]),
            flags=u32(0x28),
            real_mem=u32(0x2C),
            boot_rom=[u32(8), u32(12), u32(16)],
        )

    def st(self) -> dict:
        d = self.emu.read(ST, 0x480)

        def u32(o):
            return struct.unpack_from(">I", d, o)[0]

        return dict(
            installed=u32(C.ST_INSTALLED),
            cmd=u32(C.ST_DEBUG_CMD),
            parked=u32(C.ST_PARKED),
            park_bytes=u32(C.ST_PARK_BYTES),
            quiet_flags=u32(C.ST_QUIET_FLAGS),
            quiet_loops=u32(C.ST_QUIET_LOOPS),
            result=struct.unpack_from(">i", d, C.ST_DEBUG_RESULT)[0],
            calls=u32(C.ST_CALLS),
            hash_park=u32(C.ST_HASH_PARK),
            hash_resume=u32(C.ST_HASH_RESUME),
        )

    def command(self, cmd: int, ports: str = "HCCC", diff: int = 1):
        kinds = {"H": 1, "C": 2, "N": 0}
        self.emu.write(ST + C.ST_DEBUG_PORTS, bytes(kinds[c] for c in ports))
        self.emu.write32(ST + C.ST_DEBUG_DIFF, diff)
        self.emu.write32(ST + C.ST_DEBUG_CMD, cmd)

    # -- navigation --------------------------------------------------------
    def _rom_key(self) -> str:
        return self.manifest["sha1"][:16]

    def boot_to_menu(self):
        """Stadium 2 mini-game top menu from a fresh boot of that engine."""
        emu = self.emu
        emu.run_frames(420)
        if emu.read32(S2_STATE) == 10:
            return  # integrated ROM: boots straight to the mini-game menu
        emu.run_frames(480)
        for key, wait in (
            (H.START, 150),
            (H.START, 150),
            (H.A, 200),
            (H.A, 250),
            (H.A, 250),
            (H.D_UP, 80),
            (H.A, 400),
        ):
            emu.press(key, after=wait)

    def to_menu(self):
        """Stadium 2 mini-game top menu, from power-on (savestate cached per build)."""
        emu = self.emu
        path = self.out / ("menu_%s.st" % self._rom_key())
        if path.exists():
            emu.load_state(str(path))
            emu.run_frames(30)
            return
        self.boot_to_menu()
        emu.save_state(str(path))
        emu.run_frames(30)

    def pick_game(self):
        """From the top menu or the game-select screen: get a native game picked,
        which is the moment the debug trigger looks for a command."""
        emu = self.emu
        if emu.read32(S2_CTX + 0x2184) == 0:  # top menu
            emu.press(H.A, after=120)  # Play a Mini-Game; port 1 joins
            emu.press(H.D_DOWN, after=60)
            emu.press(H.A, after=150)  # Ready
            emu.press(H.A, after=150)  # COM level: Normal
        emu.press(H.A, after=10)  # game picked

    def pick_until(self, done, tries: int = 40) -> bool:
        """pick_game(), then keep pressing A until done() is true: right after
        a resume the game-select screen is still fading in and ignores input."""
        self.pick_game()
        for _ in range(tries):
            if done():
                return True
            self.emu.run_frames(20)
            if done():
                return True
            self.emu.press(H.A, after=10)
        return done()

    # -- one guest call ----------------------------------------------------
    def guest_call(
        self,
        case: int,
        ports: str,
        diff: int,
        tag: str,
        hash_ram: bool = False,
        max_frames: int = 9000,
    ) -> dict:
        """Start a guest call from the Stadium 2 menu, play it with scripted
        input, return what came back.  Leaves Stadium 2 resumed."""
        emu = self.emu
        info: dict = {"case": case, "ports": ports, "diff": diff}
        before = self.st()["calls"]
        marks: dict = {}

        def on_call(e, pc):
            marks.setdefault("call_frame", e.frame)
            return False

        def on_parked(e, pc):
            marks["park_frame"] = e.frame
            if hash_ram:
                ram = e.read(0x80000000, 0x400000)
                marks["park_sha"] = hashlib.sha1(ram).hexdigest()
                marks["park_ram"] = ram
            return False

        def on_s1_selector(e, pc):
            marks.setdefault("selector_frame", e.frame)
            return False

        def on_resume(e, pc):
            marks["resume_frame"] = e.frame
            if hash_ram:
                ram = e.read(0x80000000, 0x400000)
                marks["resume_sha"] = hashlib.sha1(ram).hexdigest()
                marks["resume_ram"] = ram
            return False

        emu.clear_breakpoints()
        emu.add_exec_breakpoint(self.sym["switcher_guest_call_entry"], on_call)
        emu.add_exec_breakpoint(self.sym["switcher_mark_parked"], on_parked)
        emu.add_exec_breakpoint(self.sym["s1_selector_hook"], on_s1_selector)
        emu.add_exec_breakpoint(self.sym["switcher_resume_done"], on_resume)

        self.command(case, ports, diff)
        if not self.pick_until(lambda: "call_frame" in marks):
            self.check(False, "the menu started the guest call for case %d" % case)

        # Wait for the first picture of the guest.
        # The emulator keeps showing the host's last frame while the video
        # output is blanked, so "first picture" is the first frame after the
        # guest reached its launcher that is not that frozen frame.
        first_picture = None
        frozen = None
        for _ in range(900):
            emu.run_frames(1)
            if "selector_frame" not in marks:
                continue
            h = emu.frame_rgba()
            if h is None:
                continue
            if frozen is None:
                frozen = h[2]
            elif h[2] != frozen and _is_picture(h):
                first_picture = emu.frame
                break
        marks["picture_frame"] = first_picture
        emu.run_frames(120)
        info["instr_shot"] = self.shot("%s_instructions" % tag)
        c = self.cb()
        info["running_status"] = c["status"]
        emu.press(H.START, after=30)

        recent: list[str] = []
        step = 0
        frames = 0
        while self.st()["calls"] == before and frames < max_frames:
            # Mash: A every few frames, a direction now and then, on every human port.
            for j in range(10):
                keys = H.A
                if j % 5 == 1:
                    keys |= (H.D_UP, H.D_LEFT, H.D_RIGHT, H.D_DOWN)[(step + j) % 4]
                for port, kind in enumerate(ports):
                    if kind == "H" or port == 0:
                        emu.set_keys(port, keys)
                emu.run_frames(2)
                for port in range(4):
                    emu.set_keys(port, 0)
                emu.run_frames(2)
            frames += 40
            step += 1
            if self.st()["calls"] != before:
                break
            if step % 20 == 5:
                self.shot("%s_play%02d" % (tag, step // 20))
            path = str(self.out / ("%s_recent%d.png" % (tag, step % 3)))
            emu.screenshot(path)
            recent.append(path)
        recent = recent[-3:]
        self.shots.extend(recent)
        info["end_shots"] = recent
        emu.run_frames(90)
        info["resumed_shot"] = self.shot("%s_resumed" % tag)
        emu.clear_breakpoints()

        c, s = self.cb(), self.st()
        info.update(
            status=c["status"],
            winner=c["winner"],
            placing=c["placing"],
            native_result=c["native_result"],
            rc=s["result"],
            calls=s["calls"],
            quiet_flags=s["quiet_flags"],
            quiet_loops=s["quiet_loops"],
            park_bytes=s["park_bytes"],
            hash_ok=s["hash_park"] == s["hash_resume"],
            last_error=c["last_error"],
            frames=frames,
        )
        for k in (
            "call_frame",
            "park_frame",
            "selector_frame",
            "picture_frame",
            "resume_frame",
            "park_sha",
            "resume_sha",
        ):
            info[k] = marks.get(k)
        if hash_ram and "park_ram" in marks and "resume_ram" in marks:
            a, b = marks["park_ram"], marks["resume_ram"]
            info["ram_diff_bytes"] = (
                sum(1 for i in range(0, len(a), 4) if a[i : i + 4] != b[i : i + 4]) * 4
                if a != b
                else 0
            )
            info["text_matches_rom"] = self._text_matches_rom(a)
        return info

    def _text_matches_rom(self, ram: bytes, engine: str = "s2") -> bool:
        cfg = json.loads((REPO / "tables" / "switcher_config.json").read_text())["engines"][engine]
        lo, hi = int(cfg["text_start"], 16) - 0x80000000, int(cfg["text_end"], 16) - 0x80000000
        if engine == "s2":
            boot_rom = 0x1000
        elif self.manifest.get("boot_rom_s1"):
            boot_rom = int(self.manifest["boot_rom_s1"], 16)  # fitted release layout
        else:
            boot_rom = int(self.manifest["stadium1_base"], 16) + 0x1000
        with open(self.args.rom, "rb") as fh:
            fh.seek(boot_rom + lo - 0x400)
            return fh.read(hi - lo) == ram[lo:hi]

    def report_call(self, info: dict):
        name = S1_GAMES.get(info["case"], "case %d" % info["case"])
        self.log("%s  ports %s  difficulty %d" % (name, info["ports"], info["diff"]))
        self.log(
            "  status %s  winner %s  placing %s  module returned %d  guest_call returned %d"
            % (
                STATUS.get(info["status"], info["status"]),
                info["winner"],
                info["placing"],
                info["native_result"],
                info["rc"],
            )
        )
        cf = info["call_frame"]
        if cf is not None and info["selector_frame"] is not None:
            self.log(
                "  frames from the call: parked +%s, guest launcher +%s, first picture +%s, "
                "resumed +%s"
                % tuple(
                    None if info[k] is None else info[k] - cf
                    for k in ("park_frame", "selector_frame", "picture_frame", "resume_frame")
                )
            )
        self.check(
            info["status"] == 3 and info["rc"] == 3, "game finished and guest_call returned DONE"
        )
        self.check(
            info["quiet_flags"] == 0,
            "quiet point found (flags %d, %d retries)" % (info["quiet_flags"], info["quiet_loops"]),
        )
        self.check(
            info["hash_ok"], "parked image unchanged while the guest ran (switcher's own sums)"
        )
        self.check(info["last_error"] == 0, "no switcher error")
        self.check(
            all(p in (1, 2) for p in info["placing"])
            and [1 if p == 1 else 0 for p in info["placing"]] == info["winner"],
            "placings consistent with winner flags",
        )
        if info.get("park_sha") is not None:
            self.check(
                info["park_sha"] == info["resume_sha"],
                "low 4 MB identical at park and at resume (sha1 %s, %s bytes differ)"
                % (info["park_sha"][:12], info.get("ram_diff_bytes")),
            )
            self.check(
                bool(info.get("text_matches_rom")), "Stadium 2 code in RAM at park equals the ROM"
            )


def _is_picture(frame) -> bool:
    """True for a real picture (many colours), False for a blank or flat frame.
    frame is harness.frame_rgba(): (width, height, rgba bytes)."""
    px = frame[2]
    colours = {px[i : i + 3] for i in range(0, len(px) - 4, 4 * 211)}
    return len(colours) > 48


# ---- tests -----------------------------------------------------------------


def test_install(args) -> int:
    s = Session(args, pause_at_start=True)
    emu = s.emu
    seen = {}

    def at_main(e, pc):  # Stadium 2's Main: nothing of the game has run yet
        seen["magic"] = e.read32(CB)
        seen["installed"] = e.read32(ST)
        seen["head"] = e.read32(C.SWITCHER_BASE)
        return False

    emu.add_exec_breakpoint(0x80001530, at_main)
    emu.cont(60)
    emu.clear_breakpoints()
    c = s.cb()
    s.check(
        seen.get("magic") == C.MAGIC and seen.get("installed") == C.ST_INSTALLED_MAGIC,
        "control block and switcher state initialised before Main (%s)" % seen,
    )
    with open(args.rom, "rb") as fh:
        fh.seek(int(s.manifest["resident"]["rom"], 16))
        image = fh.read(C.RESIDENT_SIZE)
    s.check(
        emu.read(C.RESIDENT_BASE, C.RESIDENT_SIZE) == image,
        "resident image in RAM equals the ROM copy",
    )
    s.check(c["real_mem"] == 0x800000, "8 MB recorded (0x%X)" % c["real_mem"])
    s.check(emu.read32(0x800871F4) == 0x400000, "Stadium 2 heap pinned to 4 MB")
    s.log("  control block:", c)
    emu.run_frames(900)
    s.shot("install_title")
    s.check(
        emu.read32(S2_STATE) in (1, 17),
        "Stadium 2 reached its boot/title state (%d)" % emu.read32(S2_STATE),
    )
    return s.finish("install")


def test_install4mb(args) -> int:
    """No Expansion Pak: the installer shows the "Expansion Pak required"
    screen (payload/src/nopak) and Stadium 2 never starts."""
    s = Session(args, rdram_mb=4)
    emu = s.emu
    emu.run_frames(300)
    s.shot("install4mb_screen")
    s.check(emu.read32(0x80000318) == 0x400000, "console reports 4 MB")
    s.check(emu.read(0x80200000, 4) == b"NOPK", "no-Pak screen copied to 0x80200000")
    s.check(
        0x80200000 <= emu.pc < 0x80200800,
        "CPU is in the no-Pak screen's loop (pc 0x%08X), Stadium 2 never started" % emu.pc,
    )
    frame = emu.frame_rgba()
    ok = False
    if frame:
        w, h, px = frame
        cols = {}
        for i in range(0, len(px), 4 * 7):
            cols[px[i : i + 3]] = cols.get(px[i : i + 3], 0) + 1
        top = sorted(cols.items(), key=lambda kv: -kv[1])[:4]
        s.log("  main colours:", [(c.hex(), n) for c, n in top])
        bg = top[0][0]
        yellow = any(c[0] > 200 and c[1] > 200 and c[2] < 80 for c in cols)
        white = any(min(c) > 200 for c in cols)
        ok = bg[2] > 60 and bg[0] < 40 and bg[1] < 40 and yellow and white
    s.check(ok, "screen shows the dark blue background with yellow and white text")
    pc0 = emu.frame
    emu.run_frames(120)
    s.check(
        0x80200000 <= emu.pc < 0x80200800 and emu.frame - pc0 == 120,
        "video keeps running (120 more frames) and the screen stays",
    )
    return s.finish("install4mb")


def test_coldboot(args) -> int:
    s = Session(args)
    emu = s.emu
    s.to_menu()
    s.shot("coldboot_0_s2_menu")
    s.command(C.ENGINE_S1 | 0x100)
    s.pick_game()
    for i in range(4):
        emu.run_frames(200)
        s.shot("coldboot_1_s1_%d" % i)
    c = s.cb()
    s.check(
        c["switches"] == 1 and c["target"] == C.ENGINE_S1 and c["last_error"] == 0,
        "switcher booted Stadium 1 (%s)" % c,
    )
    s.check(
        emu.read32(S1_STATE) in (1, 2),
        "Stadium 1 is in its intro/title state (%d)" % emu.read32(S1_STATE),
    )
    s.command(C.ENGINE_S2 | 0x100)
    emu.press(H.START, after=200)  # state change: the Stadium 1 hook sees the command
    for i in range(4):
        emu.run_frames(200)
        s.shot("coldboot_2_s2_%d" % i)
    c = s.cb()
    s.check(
        c["switches"] == 2 and c["target"] == C.ENGINE_S2,
        "switcher booted Stadium 2 again (%s)" % c,
    )
    s.check(
        emu.read32(S2_STATE) in (1, 17),
        "Stadium 2 is in its boot/title state (%d)" % emu.read32(S2_STATE),
    )
    return s.finish("coldboot")


def test_guest(args) -> int:
    s = Session(args)
    s.to_menu()
    info = s.guest_call(args.case, args.ports, args.diff, "guest%d" % args.case, hash_ram=True)
    s.report_call(info)
    return s.finish("guest%d_%s_%d" % (args.case, args.ports, args.diff))


def test_games(args) -> int:
    s = Session(args)
    s.to_menu()
    setups = ["HCCC", "HHCC", "CCCC", "HCCC", "CHCC", "HCCC", "HHHH", "HCCC", "HCCH"]
    for i, case in enumerate(S1_GAMES):
        info = s.guest_call(case, setups[i], i % 4, "game%02d" % case)
        s.report_call(info)
        s.check(s.emu.read32(S2_STATE) == 10, "Stadium 2 is back in its mini-game state")
    return s.finish("games")


def test_roundtrips(args) -> int:
    s = Session(args)
    emu = s.emu
    s.to_menu()
    ai_log: list[tuple[int, int, int]] = []

    def on_ai(e, pc, addr, rw):
        ai_log.append((e.frame, addr & 0x1F, pc))
        return False

    cases = list(S1_GAMES)
    for n in range(args.count):
        case = cases[(n * 2 + 2) % len(cases)] if args.case is None else args.case
        info = s.guest_call(case, args.ports, args.diff, "trip%02d" % n, hash_ram=True)
        s.log("round trip %d" % (n + 1))
        s.report_call(info)
        # Audio after the resume: the host keeps queueing buffers.
        ai_log.clear()
        for reg in (0x00, 0x04, 0x08, 0x10, 0x14):
            emu.add_mem_breakpoint(0xA4500000 + reg, 4, write=True, callback=on_ai)
        f0 = emu.frame
        emu.run_frames(120)
        emu.clear_breakpoints()
        lens = [x for x in ai_log if x[1] == 4]
        rates = [x for x in ai_log if x[1] in (0x10, 0x14)]
        s.check(
            len(lens) >= 60,
            "host audio keeps queueing buffers after resume (%d AI_LEN writes "
            "in 120 frames, %d rate writes)" % (len(lens), len(rates)),
        )
        s.check(
            emu.frame - f0 == 120 and emu.read32(S2_STATE) == 10,
            "Stadium 2 keeps running in its mini-game state",
        )
    # The resumed menu takes input and starts a native game.
    a = s.shot("native_0_menu")
    emu.run_frames(40)
    b = s.shot("native_1_menu_later")
    s.check(Path(a).read_bytes() != Path(b).read_bytes(), "resumed menu animates")
    game_before = emu.read8(S2_CTX + 0x2183)
    emu.press(H.D_RIGHT, after=40)
    s.shot("native_2_cursor_moved")
    emu.press(H.A, after=300)  # no command pending: the native game loads
    s.shot("native_3_instructions")
    game_after = emu.read8(S2_CTX + 0x2183)
    s.check(
        game_after != game_before,
        "menu took input: selected game id %d -> %d" % (game_before, game_after),
    )
    emu.press(H.START, after=240)
    for i in range(3):
        for _ in range(30):
            emu.press(H.A, hold=2, after=2)
        s.shot("native_4_play%d" % i)
    s.check(s.st()["calls"] == args.count, "%d guest calls completed in one session" % args.count)
    return s.finish("roundtrips")


def test_trap(args) -> int:
    s = Session(args)
    emu = s.emu
    s.to_menu()
    hit = {}

    def on_selector(e, pc):
        # Stadium 1 is up and about to load the game: empty every extent
        # (end = start), so its next cartridge read is unmapped in the dev
        # layout (one entry) and in the fitted release layout (many) alike.
        if "done" not in hit:
            n = e.read32(C.RESIDENT_S1_EXTENTS)
            for i in range(min(n, 4096)):
                at = C.RESIDENT_S1_EXTENTS + 4 + 12 * i
                e.write32(at + 4, e.read32(at))
            hit["done"] = e.frame
        return False

    emu.add_exec_breakpoint(s.sym["s1_selector_hook"], on_selector)
    s.command(3, "HCCC", 1)
    s.pick_until(lambda: "done" in hit)
    emu.run_frames(400)
    emu.clear_breakpoints()
    s.shot("trap_screen")
    c = s.cb()
    s.log("  control block:", c, "full argument 0x%08X" % emu.read32(CB + 0x74))
    s.check(
        c["last_error"] >> 24 == 1 and c["status"] == 0x80,
        "unmapped read recorded (last_error 0x%08X)" % c["last_error"],
    )
    frame = emu.frame_rgba()
    px = b""
    if frame:
        w, h, data = frame
        at = 4 * (
            (h // 4) * w + w // 2
        )  # a quarter down, centre: away from the border and the bits
        px = data[at : at + 4]
    s.check(
        len(px) >= 3 and px[0] > 200 and px[1] < 40 and px[2] < 40,
        "screen is solid red (%s)" % px.hex(),
    )
    return s.finish("trap")


def test_reverse(args) -> int:
    """Stadium 1 as the host: it parks at the top of its state loop, Stadium 2
    runs in its place (without a guest payload: the test drives it to its
    mini-game launcher and the debug trigger fakes the result), Stadium 1
    resumes."""
    s = Session(args)
    emu = s.emu
    s.to_menu()
    s.command(C.ENGINE_S1 | 0x100)
    s.pick_game()
    emu.run_frames(700)
    s.shot("reverse_0_s1_intro")
    s.check(
        s.cb()["target"] == C.ENGINE_S1 and emu.read32(S1_STATE) in (1, 2),
        "Stadium 1 is running as host",
    )
    marks: dict = {}

    def on_parked(e, pc):
        marks["park"] = e.read(0x80000000, 0x400000)
        marks["park_state"] = e.read32(S1_STATE)
        return False

    def on_resume(e, pc):
        marks["resume"] = e.read(0x80000000, 0x400000)
        return False

    emu.add_exec_breakpoint(s.sym["switcher_mark_parked"], on_parked)
    emu.add_exec_breakpoint(s.sym["switcher_resume_done"], on_resume)
    s.command(5 + 1, "HCCC", 1)  # Stadium 2 game 5 as the guest
    emu.press(H.START, after=120)  # leaves the intro: the state loop turns
    if "park" not in marks:
        emu.press(H.START, after=120)
    s.check("park" in marks, "Stadium 1 parked (state %s)" % marks.get("park_state"))
    c, st = s.cb(), s.st()
    s.check(
        c["role"] == 1
        and c["host"] == C.ENGINE_S1
        and c["target"] == C.ENGINE_S2
        and st["parked"] == C.ENGINE_S1,
        "guest call in flight: %s parked %d bytes" % (c, st["park_bytes"]),
    )
    s.boot_to_menu()  # Stadium 2 booted from scratch
    s.shot("reverse_1_s2_menu")
    s.command(0x400)
    s.pick_game()
    emu.run_frames(200)
    emu.clear_breakpoints()
    s.shot("reverse_2_s1_resumed")
    c, st = s.cb(), s.st()
    s.log("  control block:", c)
    s.log("  switcher state:", st)
    s.check(
        st["calls"] == 1 and st["result"] == 3 and c["winner"] == [1, 0, 0, 0],
        "guest call returned DONE with the guest's result",
    )
    s.check(st["quiet_flags"] == 0, "quiet point found (flags %d)" % st["quiet_flags"])
    if "park" in marks and "resume" in marks:
        s.check(
            marks["park"] == marks["resume"],
            "low 4 MB identical at park and at resume (sha1 %s)"
            % hashlib.sha1(marks["park"]).hexdigest()[:12],
        )
        s.check(
            s._text_matches_rom(marks["park"], "s1_v10"),
            "Stadium 1 code in RAM at park equals the ROM",
        )
    else:
        s.check(False, "resume breakpoint reached")
    # Stadium 1 carries on: title -> main menu -> map -> Kids Club.
    for key, wait in (
        (H.START, 150),
        (H.A, 150),
        (H.A, 200),
        (H.D_RIGHT, 40),
        (H.D_DOWN, 40),
        (H.D_LEFT, 40),
        (H.A, 300),
    ):
        emu.press(key, after=wait)
        s.shot("reverse_3_s1_%d" % len(s.shots))
    s.check(
        emu.read32(S1_STATE) == 0x23,
        "resumed Stadium 1 took input and reached its Kids Club (state 0x%X)"
        % emu.read32(S1_STATE),
    )
    return s.finish("reverse")


def test_mode(args) -> int:
    """Mode entry: Stadium 2 starts Stadium 1 straight in its Kids Club
    (nothing parked); leaving the Kids Club starts Stadium 2 again."""
    s = Session(args)
    emu = s.emu
    s.to_menu()
    s.command(C.ENGINE_S1 | 0x200, diff=C.CB_S1_MODE_PICK_A_GAME)
    s.pick_game()
    emu.run_frames(400)
    s.shot("mode_0_kids_club")
    c = s.cb()
    s.check(
        c["role"] == 3 and c["target"] == C.ENGINE_S1 and emu.read32(S1_STATE) == 0x23,
        "Stadium 1 started in its Kids Club (state 0x%X, %s)" % (emu.read32(S1_STATE), c),
    )
    for i in range(6):
        if s.cb()["switches"] >= 2:
            break
        emu.press(H.B, after=120)
        s.shot("mode_1_b%d" % i)
    emu.run_frames(600)
    s.shot("mode_2_s2")
    c = s.cb()
    s.check(
        c["switches"] == 2
        and c["role"] == 0
        and c["target"] == C.ENGINE_S2
        and emu.read32(S2_STATE) in (1, 17),
        "leaving the Kids Club started Stadium 2 (%s)" % c,
    )
    return s.finish("mode")


def _wtb_state(s) -> dict:
    """Who's the best? variables: Kids Club module and game-select module."""
    emu = s.emu
    f2 = emu.read32(G_FRAGMENTS + 8 * F2)
    f39 = emu.read32(G_FRAGMENTS + 8 * F39)
    d: dict = {"f2": f2, "f39": f39}
    if 0x80000000 <= f2 < 0x80400000:
        k = emu.read(f2 + 0xFA20, 0x40)

        def h(o):
            return struct.unpack_from(">h", k, o - 0xFA20)[0]

        d.update(
            mode=h(0xFA2A),
            humans=h(0xFA2C),
            com=[h(0xFA30 + 2 * i) for i in range(4)],
            diff=h(0xFA38),
            target=h(0xFA3A),
            stars=[h(0xFA40 + 2 * i) for i in range(4)],
            picker=h(0xFA48),
        )
    v = emu.read(S1_VARS, 0x20)
    d["vars"] = dict(
        zip(
            (
                "phase",
                "mode_boot",
                "unmapped",
                "wtb_boot",
                "played21",
                "s2_games",
                "last_s2",
                "back_patched",
            ),
            struct.unpack(">8i", v),
            strict=False,
        )
    )
    return d


def _f39_state(s) -> int:
    f39 = s.emu.read32(G_FRAGMENTS + 8 * F39)
    if not 0x80000000 <= f39 < 0x80400000:
        return -99
    return struct.unpack(">h", s.emu.read(f39 + 0xA26C, 2))[0]


def _wtb_enter(s, ports: str = "HCCC"):
    """Stadium 2 menu -> mode entry "Who's the best?" (what the s2 host stub
    does for next = 191) -> Stadium 1 at that mode's player screen."""
    emu = s.emu
    s.to_menu()
    s.command(C.ENGINE_S1 | 0x200, ports, C.CB_S1_MODE_WHOS_THE_BEST)
    s.pick_game()
    for _ in range(60):
        emu.run_frames(20)
        if _f39_state(s) == 2:
            break
    emu.run_frames(60)


def test_wtb(args) -> int:
    """Mode entry "Who's the best?": Stadium 1 opens that mode's own player
    screen (not the Kids Club's first menu); its native difficulty screen
    follows OK; B backs out of the set-up, and B on the player screen leaves
    the mode: Stadium 2 is cold-booted with return_menu = Minigame Master."""
    s = Session(args)
    emu = s.emu
    _wtb_enter(s)
    s.shot("wtb_0_player_screen")
    c, w = s.cb(), _wtb_state(s)
    s.log("  control block:", c)
    s.log("  kids club:", w)
    s.check(
        c["role"] == C.CB_ROLE_MODE_ENTRY
        and c["target"] == C.ENGINE_S1
        and emu.read32(S1_STATE) == 0x23,
        "Stadium 1 runs its Kids Club in mode-entry role",
    )
    s.check(
        _f39_state(s) == 2 and w.get("mode") == 1,
        "game-select module is at the player screen (state %d) in Who's the best? (mode %s)"
        % (_f39_state(s), w.get("mode")),
    )
    s.check(
        w.get("com") == [0, 1, 1, 1] and w["vars"]["back_patched"] == 1,
        "player 1 joined, others computer; player-screen B patched",
    )
    # OK -> the native difficulty screen.
    emu.press(H.A, after=90)
    s.shot("wtb_1_difficulty")
    st4 = _f39_state(s)
    s.check(st4 == 4, "A on OK opens the difficulty screen (state %d)" % st4)
    emu.press(H.D_DOWN, after=40)
    s.shot("wtb_2_difficulty_moved")
    emu.press(H.B, after=90)  # back to the player screen (native)
    s.shot("wtb_3_back_to_players")
    s.check(
        _f39_state(s) == 2,
        "B on the difficulty screen goes back to the player screen (state %d)" % _f39_state(s),
    )
    before = s.cb()["switches"]
    emu.press(H.B, after=60)  # leave the mode
    s.shot("wtb_4_leaving")
    for _ in range(40):
        if s.cb()["switches"] > before:
            break
        emu.run_frames(20)
    emu.run_frames(600)
    s.shot("wtb_5_s2")
    c = s.cb()
    d = emu.read(CB, C.SIZE)
    s.log(
        "  control block:", c, "return_menu", d[C.CB_RETURN_MENU], "reason", d[C.CB_RETURN_REASON]
    )
    s.check(
        c["switches"] == before + 1
        and c["role"] == C.CB_ROLE_HOST_BOOT
        and c["target"] == C.ENGINE_S2
        and emu.read32(S2_STATE) in (1, 17),
        "B on the player screen cold-booted Stadium 2 (%s)" % c,
    )
    s.check(
        d[C.CB_RETURN_MENU] == C.CB_RETURN_MINIGAME_MASTER
        and d[C.CB_RETURN_REASON] == C.CB_EXIT_BACK,
        "control block asks Stadium 2 for the Minigame Master submenu, reason 'backed out'",
    )
    return s.finish("wtb")


def test_wtb_s2(args) -> int:
    """Who's the best? with a Stadium 2 game: the first pick (roulette) is
    forced to Stadium 2 game --case (debug command); Stadium 1 parks at its
    select screen, Stadium 2 boots as the guest (no Stadium 2 payload in this
    build: the test drives it to a game pick and fakes "port 1 won"),
    Stadium 1 resumes, port 1 gets a star, the player with the fewest stars
    becomes the picker, and the select screen comes back for the next game."""
    s = Session(args)
    emu = s.emu
    game = 0 if args.case is None else args.case
    _wtb_enter(s)
    s.command(0x800 | (game + 1))  # DEBUG_CMD_FORCE_PICK
    marks: dict = {}

    def on_parked(e, pc):
        marks.setdefault("park", e.read(0x80000000, 0x400000))
        return False

    def on_resume(e, pc):
        marks.setdefault("resume", e.read(0x80000000, 0x400000))
        return False

    emu.add_exec_breakpoint(s.sym["switcher_mark_parked"], on_parked)
    emu.add_exec_breakpoint(s.sym["switcher_resume_done"], on_resume)
    emu.press(H.A, after=90)  # OK
    emu.press(H.A, after=90)  # difficulty (Normal)
    emu.press(H.A, after=90)  # win target 3
    s.shot("wtb_s2_0_roulette")
    for _ in range(60):
        if "park" in marks:
            break
        emu.run_frames(20)
    s.check("park" in marks, "Stadium 1 parked after the pick")
    c, st = s.cb(), s.st()
    s.log("  control block:", c)
    s.check(
        c["role"] == C.CB_ROLE_GUEST_CALL
        and c["host"] == C.ENGINE_S1
        and c["target"] == C.ENGINE_S2
        and c["native"] == game
        and c["diff"] == 1
        and c["ports"] == [1, 2, 2, 2],
        "guest call for Stadium 2 game %d, ports human/COM from the Kids Club, difficulty index 1"
        % game,
    )
    seen: dict = {}

    def on_select(e, pc):
        # The game-select module is loaded again (a0 = its module slot):
        # this is after the stars were given.
        if e.reg("a0") == F39 and "resume" in marks and "sel" not in seen:
            seen["sel"] = _wtb_state(s)
            seen["cb"] = s.cb()
        return False

    emu.add_exec_breakpoint(0x80004454, on_select)
    s.boot_to_menu()
    s.shot("wtb_s2_1_s2_guest")
    s.command(0x400)  # fake: port 1 won
    s.pick_until(lambda: "resume" in marks)
    s.command(0x800 | 0xFF)  # next random pick: keep Stadium 1's
    emu.run_frames(200)
    s.shot("wtb_s2_2_resumed")
    for i in range(8):
        emu.run_frames(100)
        s.shot("wtb_s2_3_next_%d" % i)
        if "sel" in seen and s.st()["cmd"] == 0:
            break
    emu.clear_breakpoints()
    w, c = seen.get("sel", {}), seen.get("cb", {})
    s.log("  at the next select screen:", w)
    s.log("  control block:", c)
    s.check(
        "park" in marks and "resume" in marks and marks["park"] == marks["resume"],
        "low 4 MB identical at park and at resume",
    )
    s.check(
        c.get("role") == C.CB_ROLE_MODE_ENTRY and c.get("target") == C.ENGINE_S1,
        "mode-entry request restored after the guest call",
    )
    s.check(w.get("stars") == [1, 0, 0, 0], "port 1 got a star (%s)" % w.get("stars"))
    s.check(
        w.get("picker") in (1, 2, 3), "fewest-stars player picks next (port %s)" % w.get("picker")
    )
    v = w.get("vars", {})
    s.check(
        v.get("s2_games") == 1 and v.get("last_s2") == 3 and (v.get("played21", 0) >> game) & 1,
        "payload counted the Stadium 2 game (%s)" % v,
    )
    # The computer picker's choice stays a Stadium 1 game (forced), which the launcher runs.
    for _ in range(40):
        if emu.read32(G_FRAGMENTS + 8 * F39) == 0 or _f39_state(s) == -99:
            break
        emu.run_frames(30)
    emu.run_frames(300)
    s.shot("wtb_s2_4_s1_game")
    st = s.st()
    s.check(
        st["calls"] == 1 and s.cb()["switches"] == 2 and s.cb()["role"] == C.CB_ROLE_MODE_ENTRY,
        "no further engine switch: the computer's Stadium 1 pick runs in Stadium 1",
    )
    return s.finish("wtb_s2")


TESTS = {
    "reverse": test_reverse,
    "mode": test_mode,
    "install": test_install,
    "install4mb": test_install4mb,
    "coldboot": test_coldboot,
    "guest": test_guest,
    "games": test_games,
    "roundtrips": test_roundtrips,
    "trap": test_trap,
    "wtb": test_wtb,
    "wtb_s2": test_wtb_s2,
}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--rom", required=True)
    ap.add_argument("--manifest", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument(
        "--emu-dir", default=None, help="emulator build (default: M64P_EMU_DIR or ./emu)"
    )
    ap.add_argument("test", choices=sorted(TESTS))
    ap.add_argument("--case", type=int, default=None, help="Stadium 1 launcher case")
    ap.add_argument("--ports", default="HCCC", help="H human, C computer, per port")
    ap.add_argument("--diff", type=int, default=1, help="0 easy .. 3 hyper")
    ap.add_argument("--count", type=int, default=10)
    args = ap.parse_args()
    if args.test == "guest" and args.case is None:
        args.case = 3
    return TESTS[args.test](args)


if __name__ == "__main__":
    sys.exit(main())
