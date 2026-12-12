#!/usr/bin/env python3
"""End-to-end emulator tests of the built ROM, driven by real button presses
from power-on (no debug trigger, no RAM pokes, no forced picks).

    python3 build.py --stadium1 S1 --stadium2 S2 --out OUT/rel.z64 --manifest OUT/rel.json
    python3 tools/e2e_tests.py --rom OUT/rel.z64 --manifest OUT/rel.json --out DIR TEST [options]

TEST is one of
    boot        power-on lands on the two-button menu; MINIGAME MASTER opens the
                second page (WHO'S THE BEST? / MINI-GAME CHAMPION); B goes back
    free        PLAY A MINI-GAME, 1 human + 3 COM, COM level --level (0 Easy ..
                3 Very Hard); a Stadium 2 game (--s2 N moves of the cursor) or,
                with --s1 SLOTS (comma list, 0..8), Stadium 1 games picked on the
                select screen's second page, one after the other in one session.
                Each game is played with mashed input to its end, and the select
                screen must come back.
    champion    MINIGAME MASTER -> MINI-GAME CHAMPION, 1 human + 3 COM, --rounds N
    wtb         MINIGAME MASTER -> WHO'S THE BEST?: Stadium 1's player screen
                opens; B leaves back to Stadium 2
    wtb_play    Who's the best? played with mashed input until a Stadium 2
                game was picked and played as Stadium 1's guest
    nopak       4 MB console: the Expansion Pak screen

Everything written (screenshots, logs, savestates) goes to --out, outside the
repository.  One emulator per process; run one TEST per invocation.  Each
test prints ok/FAIL lines and a final PASS/FAIL, and writes TEST.json.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import random
import struct
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "tools"))

import harness as H                      # noqa: E402
from builder import control_block as C   # noqa: E402

CB = C.CONTROL_BLOCK_ADDR
ST = C.SWITCHER_STATE_ADDR
CTX = 0x801291E0                         # Stadium 2 mini-game context
S2_STATE = 0x8009DE94                    # Stadium 2 gCurrentGameState
DISPATCH = 0x8007299C                    # launcher loop: `next` (sp+92) about to be dispatched
G_FRAGMENTS_S1 = 0x800A58F0              # Stadium 1 gFragments[]: {vaddr, size}
F2_S1 = 0x68                             # Stadium 1 Kids Club module 0x878 slot
K_DIFFICULTY = 0xFA38
K_MODE = 0xFA2A
S1_VARS = 0x807FE600
S1_UNMAPPED = S1_VARS + 8                # release builds count unmapped reads here
S1_NAMES = ["Magikarp's Splash", "Clefairy Says", "Run, Rattata, Run", "Snore War",
            "Thundering Dynamo", "Sushi-Go-Round", "Ekans' Hoop Hurl", "Rock Harden",
            "Dig! Dig! Dig!"]
S1_CASES = [1, 2, 3, 5, 6, 9, 13, 15, 16]
LEVELS = ["Easy", "Normal", "Hard", "Very Hard"]
STATUS = {0: "IDLE", 1: "REQUESTED", 2: "RUNNING", 3: "DONE", 4: "ABORTED", 0x80: "ERROR"}
# Select screen, page 2 (select-page): slots 0..2 left column top to bottom,
# 3..8 bottom row left to right.  From slot 0: moves to reach each slot.
PAGE2_PATH = {0: "", 1: "D", 2: "DD", 3: "DDD", 4: "DDDR", 5: "DDDRR", 6: "DDDRRR",
              7: "DDDRRRR", 8: "DDDRRRRR"}
KEYS = {"A": H.A, "B": H.B, "S": H.START, "U": H.D_UP, "D": H.D_DOWN, "L": H.D_LEFT,
        "R": H.D_RIGHT, "Z": H.Z, "l": H.L, "r": H.R}


class Session:
    def __init__(self, args, **emu_kwargs):
        self.args = args
        self.out = Path(args.out).resolve()
        if REPO in self.out.parents or self.out == REPO:
            raise SystemExit("--out must be outside the repository")
        self.out.mkdir(parents=True, exist_ok=True)
        self.manifest = json.loads(Path(args.manifest).read_text())
        self.sym = {k: int(v, 16) for k, v in self.manifest["symbols"].items()}
        self.s2sym = {k: int(v, 16) for k, v in self.manifest.get("s2_symbols", {}).items()}
        self.emu = H.Emulator(args.rom, emu_dir=args.emu_dir, **emu_kwargs)
        self.shots: list[str] = []
        self.failures: list[str] = []
        self.log_lines: list[str] = []
        self.result: dict = {"rom_sha1": self.manifest["sha1"], "layout": self.manifest["layout"],
                             "debug": self.manifest.get("debug")}
        self.rnd = random.Random(args.seed)

    # -- plumbing ----------------------------------------------------------
    def log(self, *parts):
        line = " ".join(str(p) for p in parts)
        print(line, flush=True)
        self.log_lines.append(line)

    def check(self, ok: bool, what: str):
        self.log("  %s  %s" % ("ok  " if ok else "FAIL", what))
        if not ok:
            self.failures.append(what)
        return bool(ok)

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
        self.result["failures"] = self.failures
        self.result["pass"] = not self.failures
        (self.out / (name + ".json")).write_text(json.dumps(self.result, indent=1, default=str))
        self.emu.close()
        print("%s: %s" % (name, "PASS" if not self.failures else "FAIL: " + "; ".join(self.failures)))
        return 1 if self.failures else 0

    # -- state readers -----------------------------------------------------
    def cb(self) -> dict:
        d = self.emu.read(CB, C.SIZE)
        u32 = lambda o: struct.unpack_from(">I", d, o)[0]
        return dict(magic=u32(0), role=u32(C.CB_ROLE), host=d[C.CB_HOST_ENGINE],
                    target=d[C.CB_TARGET_ENGINE], native=d[C.CB_NATIVE_ID], game=d[0x36],
                    ports=list(d[C.CB_PORT:C.CB_PORT + 4]), diff=d[C.CB_DIFFICULTY],
                    mode=d[0x3E], status=u32(C.CB_STATUS),
                    placing=list(d[C.CB_PLACING:C.CB_PLACING + 4]),
                    native_result=struct.unpack_from(">i", d, C.CB_NATIVE_RESULT)[0],
                    switches=u32(C.CB_SWITCH_COUNT), last_error=u32(C.CB_LAST_ERROR),
                    winner=list(d[C.CB_WINNER:C.CB_WINNER + 4]), flags=u32(0x28),
                    real_mem=u32(0x2C), return_menu=d[0x78], return_reason=d[0x79])

    def calls(self) -> int:
        return struct.unpack(">I", self.emu.read(ST + C.ST_CALLS, 4))[0]

    def ctx(self) -> dict:
        b = self.emu.read(CTX + 0x2180, 0x88)
        return {"mode": b[0], "level": struct.unpack_from(">b", b, 1)[0], "mask": b[2],
                "game": struct.unpack_from(">b", b, 3)[0],
                "flow": struct.unpack_from(">i", b, 4)[0],
                "coins": [struct.unpack_from(">i", b, 0x10 + 0x18 * i)[0] for i in range(4)],
                "played": struct.unpack_from(">H", self.emu.read(CTX + 0x21F4, 2))[0]}

    # -- input -------------------------------------------------------------
    def keys(self, seq: str, wait: int = 90, hold: int = 4):
        """seq: one letter per press (KEYS), '.' = wait `wait` frames."""
        for ch in seq:
            if ch == ".":
                self.emu.run_frames(wait)
            else:
                self.emu.press(KEYS[ch], hold=hold, after=wait)

    def mash(self, frames: int, ports=(0,)):
        """Random input on the human ports for `frames` frames (A often)."""
        choices = [H.A, H.A, H.B, 0, H.A | H.D_UP, H.D_LEFT, H.D_RIGHT, H.D_DOWN, H.Z,
                   H.A, H.C_LEFT, H.C_RIGHT, H.R, 0]
        done = 0
        while done < frames:
            for p in ports:
                self.emu.set_keys(p, self.rnd.choice(choices)
                                  | H.stick(self.rnd.choice([-70, 0, 70]), self.rnd.choice([-70, 0, 70])))
            self.emu.run_frames(3)
            for p in ports:
                self.emu.set_keys(p, 0)
            self.emu.run_frames(2)
            done += 5

    # -- navigation --------------------------------------------------------
    def to_top_menu(self):
        """Power-on to the two-button top menu (savestate cached per ROM).
        With --orig (the unmodified Stadium 2 as --rom): power-on to its
        title screen's START prompts, pressed here."""
        if getattr(self.args, "orig", False):
            self.emu.run_frames(900)
            self.emu.press(H.START, after=150)
            self.emu.press(H.START, after=150)
            return
        path = self.out / ("top_%s.st" % self.manifest["sha1"][:16])
        if path.exists() and not self.args.no_state:
            self.emu.load_state(str(path))
            self.emu.run_frames(10)
            return
        self.emu.run_frames(420)
        if not self.args.no_state:
            self.emu.save_state(str(path))
        self.emu.run_frames(10)


# ---------------------------------------------------------------------------
def test_boot(args) -> int:
    s = Session(args)
    emu = s.emu
    s.log("power-on")
    states = []
    for f in range(0, 420, 30):
        emu.run_frames(30)
        states.append(emu.read32(S2_STATE))
    s.shot("boot_top_menu")
    c = s.cb()
    s.result["cb"] = c
    s.check(c["magic"] == C.MAGIC, "control block installed (magic %08X)" % c["magic"])
    s.check(c["real_mem"] == 0x800000, "switcher saw 8 MB (real_mem 0x%X)" % c["real_mem"])
    s.check(states[-1] == 10, "Stadium 2 is in its mini-game state (states seen %s)"
            % sorted(set(states)))
    s.check(1 not in states, "no title screen on the way (state 1 never seen)")
    x = s.ctx()
    s.result["ctx_top"] = x
    s.log("  ctx", x)
    s.keys("D", wait=110)
    s.shot("boot_cursor_master")
    s.keys("A", wait=140)
    s.shot("boot_master_page")
    x2 = s.ctx()
    s.check(x2["mode"] & 1 == 1, "MINIGAME MASTER opened the second page (ctx mode %d)" % x2["mode"])
    s.keys("D", wait=110)
    s.shot("boot_master_page_champion")
    s.keys("B", wait=140)
    s.shot("boot_back_to_top")
    x3 = s.ctx()
    s.check(x3["mode"] & 1 == 0, "B back to the first page (ctx mode %d)" % x3["mode"])
    s.result["note"] = "look at boot_*.png: labels PLAY A MINI-GAME / MINIGAME MASTER, then " \
                       "WHO'S THE BEST? / MINI-GAME CHAMPION"
    return s.finish("boot")


# ---------------------------------------------------------------------------
class Watch:
    """Breakpoints that record the launcher's dispatches, guest calls,
    parks, resumes, Stadium 1's difficulty and any switcher panic."""

    def __init__(self, s: Session, hash_ram: bool = True):
        self.s = s
        self.events: list[dict] = []
        self.hash_ram = hash_ram
        emu = s.emu
        emu.clear_breakpoints()
        emu.add_exec_breakpoint(DISPATCH, self.on_dispatch)
        emu.add_exec_breakpoint(s.sym["switcher_guest_call_entry"], self.on_call)
        emu.add_exec_breakpoint(s.sym["switcher_mark_parked"], self.on_parked)
        emu.add_exec_breakpoint(s.sym["switcher_guest_return_entry"], self.on_return)
        emu.add_exec_breakpoint(s.sym["switcher_resume_done"], self.on_resume)
        emu.add_exec_breakpoint(s.sym["switcher_panic_entry"], self.on_panic)
        emu.add_exec_breakpoint(s.sym["switcher_cold_boot_entry"], self.on_cold)
        if "s2_capture_hook" in s.s2sym:
            emu.add_exec_breakpoint(s.s2sym["s2_capture_hook"], self.on_capture)

    def add(self, kind, **kw):
        ev = {"kind": kind, "frame": self.s.emu.frame}
        ev.update(kw)
        self.events.append(ev)
        if kind != "dispatch" or kw.get("next") not in (-1,):
            self.s.log("    [%d] %s %s" % (ev["frame"], kind, kw if kw else ""))
        return ev

    def last(self, kind):
        for ev in reversed(self.events):
            if ev["kind"] == kind:
                return ev
        return None

    def count(self, kind):
        return sum(1 for ev in self.events if ev["kind"] == kind)

    def on_dispatch(self, e, pc):
        nxt = struct.unpack(">i", e.read(e.reg("sp") + 92, 4))[0]
        self.add("dispatch", next=nxt, ctx=self.s.ctx())
        return False

    def on_call(self, e, pc):
        self.add("guest_call", cb=self.s.cb())
        return False

    def on_parked(self, e, pc):
        kw = {}
        if self.hash_ram:
            kw["sha"] = hashlib.sha1(e.read(0x80000000, 0x400000)).hexdigest()
        self.add("parked", **kw)
        return False

    def on_return(self, e, pc):
        # still the guest engine: if it is Stadium 1, read its Kids Club settings
        kw = {"cb": self.s.cb()}
        if kw["cb"]["target"] == 1:
            k = e.read32(G_FRAGMENTS_S1 + F2_S1 * 8)
            if 0x80000000 <= k < 0x80400000:
                kw["s1_difficulty"] = struct.unpack(">h", e.read(k + K_DIFFICULTY, 2))[0]
                kw["s1_mode"] = struct.unpack(">h", e.read(k + K_MODE, 2))[0]
            kw["s1_unmapped"] = e.read32(S1_UNMAPPED)
        self.add("guest_return", **kw)
        return False

    def on_resume(self, e, pc):
        kw = {}
        if self.hash_ram:
            kw["sha"] = hashlib.sha1(e.read(0x80000000, 0x400000)).hexdigest()
        self.add("resumed", **kw)
        return False

    def on_panic(self, e, pc):
        self.add("panic", a0=e.reg("a0") & 0xFFFFFFFF, a1=e.reg("a1") & 0xFFFFFFFF)
        return False

    def on_cold(self, e, pc):
        self.add("cold_boot", engine=e.reg("a0") & 0xFF, cb=self.s.cb())
        return False

    def on_capture(self, e, pc):
        self.add("capture")
        return False


def _enter_free_play(s: Session, level: int):
    """Top menu -> PLAY A MINI-GAME -> 1P joined -> Ready -> COM level -> select."""
    s.keys("A", wait=110)                 # PLAY A MINI-GAME; port 1 joins
    s.keys("D", wait=40)
    s.keys("A", wait=100)                 # Ready -> COM level screen
    s.shot("free_level_screen_%d" % level)
    moves = (3 - level) - 2               # buttons: Very Hard, Hard, Normal, Easy; cursor on Normal
    s.keys(("D" if moves > 0 else "U") * abs(moves), wait=40)
    s.shot("free_level_cursor_%d" % level)
    s.keys("A", wait=150)                 # level picked -> game select


def _wait_select(s: Session, w: Watch, since: int, frames: int = 900) -> bool:
    """True once the launcher dispatched `next` = -1 (menu) after event index `since`."""
    for _ in range(frames // 10):
        if any(ev["kind"] == "dispatch" and ev["next"] == -1 for ev in w.events[since:]):
            return True
        s.emu.run_frames(10)
    return False


def _play_s2_game(s: Session, w: Watch, tag: str, max_frames: int = 12000) -> bool:
    """A native Stadium 2 game in free play: START past the instructions, mash
    until the result is captured, then pick "Play a different game" in the end
    menu."""
    emu = s.emu
    start = len(w.events)
    emu.run_frames(300)
    s.shot(tag + "_instructions")
    emu.press(H.START, after=60)
    n = 0
    while not any(ev["kind"] == "capture" for ev in w.events[start:]) and n < max_frames:
        s.mash(60)
        n += 60
        if n % 1200 == 600:
            s.shot("%s_play%02d" % (tag, n // 1200))
    if not s.check(any(ev["kind"] == "capture" for ev in w.events[start:]),
                   "%s: result recorded by the shared library after %d frames" % (tag, n)):
        return False
    # Result banner (waits for A), then the end menu (Play again / Play a
    # different game / Quit, cursor on Play again, a gold box): A until the
    # box is seen, then Down, A.
    since = len(w.events)
    menu = False
    for i in range(40):
        emu.run_frames(60)
        if _end_menu_up(s):
            menu = True
            break
        emu.press(H.A, after=10)
    s.shot(tag + "_end_menu")
    if not s.check(menu, "%s: end menu (Play again / Play a different game / Quit) seen" % tag):
        return False
    emu.press(H.D_DOWN, after=40)
    s.shot(tag + "_end_menu_down")
    emu.press(H.A, after=30)
    for _ in range(60):
        if any(ev["kind"] == "dispatch" for ev in w.events[since:]):
            break
        emu.run_frames(10)
    return True


def _end_menu_up(s: Session) -> bool:
    """The free-play end menu's gold box fills the middle of the picture."""
    from PIL import Image
    path = s.out / "_probe.png"
    s.emu.screenshot(str(path))
    im = Image.open(path).convert("RGB")
    return _gold_box(im)


def _gold_box(im) -> bool:
    """Two bands across the box (upper and lower part) both mostly gold; the
    "COM WINS" banner has gold letters in the upper band only."""
    w, h = im.size
    for y0, y1 in ((0.37, 0.43), (0.55, 0.62)):
        gold = total = 0
        for y in range(int(h * y0), int(h * y1), 4):
            for x in range(int(w * 0.22), int(w * 0.76), 6):
                r, g, b = im.getpixel((x, y))
                total += 1
                gold += r > 110 and 0.55 * r < g < 0.85 * r and b < 0.3 * r
        if gold < total * 0.5:
            return False
    return True


def test_free(args) -> int:
    s = Session(args)
    emu = s.emu
    s.to_top_menu()
    w = Watch(s)
    _enter_free_play(s, args.level)
    emu.run_frames(60)
    s.shot("free_select_page1")
    s.result["games"] = []
    if args.s1 is None:
        # A Stadium 2 game: move the cursor --s2 times to the right, A.
        s.keys("R" * args.s2, wait=40)
        since = len(w.events)
        s.keys("A", wait=10)
        emu.run_frames(60)
        d = next((ev for ev in w.events[since:] if ev["kind"] == "dispatch"), None)
        ok = s.check(d is not None and 0 <= d["next"] < 12,
                     "a Stadium 2 game was dispatched (next %s)" % (d and d["next"]))
        if ok:
            s.check(d["ctx"]["level"] == args.level,
                    "COM level in ctx+0x2181 = %d (%s)" % (d["ctx"]["level"], LEVELS[args.level]))
            s.check(d["ctx"]["mask"] == 1, "one human (mask %d)" % d["ctx"]["mask"])
            info = {"engine": "s2", "game": d["next"], "level": d["ctx"]["level"]}
            _play_s2_game(s, w, "s2g%d" % d["next"])
            emu.run_frames(30)
            if s.check(_wait_select(s, w, since + 1), "back to the select screen (next = -1)"):
                emu.run_frames(120)
                s.shot("s2g%d_back_select" % d["next"])
            info["calls"] = s.calls()
            s.result["games"].append(info)
            s.check(w.count("guest_call") == 0, "no engine switch for a Stadium 2 game")
    else:
        slots = [int(x) for x in args.s1.split(",")]
        emu.run_frames(30)
        s.keys("r", wait=100)              # R: page 2 (Stadium 1 games)
        s.shot("free_select_page2")
        for n, slot in enumerate(slots):
            cur = select_cursor(s)
            s.log("  select cursor at slot %d" % cur)
            _s1_round(s, w, slot, cur, args.level, n)
    s.result["events"] = w.events
    return s.finish(args.name or "free")


def select_cursor(s: Session) -> int:
    """Slot under the select screen's cursor (widget = menu object + 1844, +8)."""
    base = s.emu.read32(0x800CC630 + 0x6E * 8)      # loaded address of module 0x87E
    obj = s.emu.read32(base + 0x1BA20)
    return s.emu.read32(obj + 1844 + 8)


def _page2_move(cur: int, slot: int) -> str:
    """Moves from slot `cur` to `slot` on page 2 (slots 0..2 left column, 3..8
    bottom row)."""
    def pos(k):
        return ("col", k) if k < 3 else ("row", k - 3)
    if cur == slot:
        return ""
    # go to slot 3 (corner) first, then to the target
    path = ""
    kind, i = pos(cur)
    path += "D" * (3 - cur) if kind == "col" else "L" * i
    kind, i = pos(slot)
    path += "U" * (3 - slot) if kind == "col" else "R" * i
    return path


def _s1_round(s: Session, w: Watch, slot: int, cur: int, level: int, n: int):
    emu = s.emu
    name = S1_NAMES[slot]
    tag = "s1_%d_%s" % (n, name.split()[0].strip("'!,").lower())
    s.log("Stadium 1 game: %s (page 2 slot %d), level %s" % (name, slot, LEVELS[level]))
    s.keys(_page2_move(cur, slot), wait=40)
    emu.run_frames(30)
    s.shot(tag + "_cursor")
    since = len(w.events)
    calls0 = s.calls()
    emu.press(H.A, after=10)
    for _ in range(60):
        if w.last("guest_call") and any(ev["kind"] == "guest_call" for ev in w.events[since:]):
            break
        emu.run_frames(10)
    d = next((ev for ev in w.events[since:] if ev["kind"] == "dispatch"), None)
    s.check(d is not None and d["next"] == 12 + slot,
            "dispatch next = %d (%s)" % (12 + slot, d and d["next"]))
    call = next((ev for ev in w.events[since:] if ev["kind"] == "guest_call"), None)
    if not s.check(call is not None, "guest call started"):
        return
    cb = call["cb"]
    s.check(cb["target"] == 1 and cb["native"] == S1_CASES[slot],
            "request: Stadium 1 launcher case %d (got target %d case %d)"
            % (S1_CASES[slot], cb["target"], cb["native"]))
    s.check(cb["diff"] == level, "request difficulty %d (%s)" % (cb["diff"], LEVELS[level]))
    s.check(cb["ports"] == [1, 2, 2, 2], "ports human, COM, COM, COM (%s)" % cb["ports"])
    # Stadium 1 boots and shows the instruction screen
    emu.run_frames(240)
    s.shot(tag + "_instructions")
    emu.press(H.START, after=60)
    frames = 0
    while s.calls() == calls0 and frames < 12000 and not w.last("panic"):
        s.mash(40)
        frames += 40
        if frames % 1200 == 400:
            s.shot("%s_play%02d" % (tag, frames // 1200))
        if frames % 200 == 0 and w.last("guest_return") and \
                any(ev["kind"] == "guest_return" for ev in w.events[since:]):
            break
    ret = next((ev for ev in w.events[since:] if ev["kind"] == "guest_return"), None)
    if not s.check(ret is not None, "%s finished and Stadium 1 called guest_return (%d frames)"
                   % (name, frames)):
        s.shot(tag + "_stuck")
        return
    s.check(ret.get("s1_difficulty") == level,
            "Stadium 1 played it at Kids Club difficulty %s (%s)"
            % (ret.get("s1_difficulty"), ["Easy", "Normal", "Hard", "Hyper"][level]))
    s.check(ret["cb"]["status"] == 3, "status DONE (%s), winner %s"
            % (STATUS.get(ret["cb"]["status"], ret["cb"]["status"]), ret["cb"]["winner"]))
    s.check(ret.get("s1_unmapped", 0) == 0, "no unmapped Stadium 1 reads (counter %s)"
            % ret.get("s1_unmapped"))
    s.check(not any(ev["kind"] == "panic" for ev in w.events[since:]), "no switcher panic")
    for _ in range(60):
        if any(ev["kind"] == "resumed" for ev in w.events[since:]):
            break
        emu.run_frames(10)
    park = next((ev for ev in w.events[since:] if ev["kind"] == "parked"), None)
    res = next((ev for ev in w.events[since:] if ev["kind"] == "resumed"), None)
    if s.check(park is not None and res is not None, "Stadium 2 parked and resumed"):
        s.check(park.get("sha") == res.get("sha"), "Stadium 2 low 4 MB identical at park and "
                "resume (%s)" % (park.get("sha") or "")[:12])
    idx = w.events.index(res) if res else since
    if s.check(_wait_select(s, w, idx), "back to the select screen (next = -1)"):
        emu.run_frames(150)
        s.shot(tag + "_back_select")
    s.result["games"].append({"engine": "s1", "slot": slot, "name": name, "level": level,
                              "s1_difficulty": ret.get("s1_difficulty"),
                              "winner": ret["cb"]["winner"], "frames": frames,
                              "park_frame": park and park["frame"], "resume_frame": res and res["frame"]})


# ---------------------------------------------------------------------------
def test_wtb(args) -> int:
    s = Session(args)
    emu = s.emu
    s.to_top_menu()
    w = Watch(s, hash_ram=False)
    s.keys("D", wait=110)
    s.keys("A", wait=140)                 # MINIGAME MASTER page
    s.shot("wtb_master_page")
    s.keys("A", wait=10)                  # WHO'S THE BEST? (top button)
    for _ in range(120):
        if w.last("cold_boot"):
            break
        emu.run_frames(10)
    cold = w.last("cold_boot")
    if s.check(cold is not None and cold["engine"] == 1, "cold boot of Stadium 1 requested"):
        c = cold["cb"]
        s.check(c["role"] == C.CB_ROLE_MODE_ENTRY and c["mode"] == 1 and c["host"] == 2,
                "mode entry, mode 1 (Who's the best?), host Stadium 2 (role %d mode %d host %d)"
                % (c["role"], c["mode"], c["host"]))
    emu.run_frames(600)
    s.shot("wtb_s1_player_screen")
    k = emu.read32(G_FRAGMENTS_S1 + F2_S1 * 8)
    mode = struct.unpack(">h", emu.read(k + K_MODE, 2))[0] if 0x80000000 <= k < 0x80400000 else None
    s.check(mode == 1, "Stadium 1 Kids Club in Who's the best? mode (K_MODE %s)" % mode)
    # Ready! -> COM LEVEL (native) -> look, then back with B twice and leave
    s.keys("A", wait=120)
    s.shot("wtb_s1_after_A")
    s.keys("B", wait=120)
    s.shot("wtb_s1_after_B1")
    since = len(w.events)
    for i in range(6):
        if any(ev["kind"] == "cold_boot" for ev in w.events[since:]):
            break
        s.keys("B", wait=120)
        s.shot("wtb_s1_B%d" % (i + 2))
    back = next((ev for ev in w.events[since:] if ev["kind"] == "cold_boot"), None)
    if s.check(back is not None and back["engine"] == 2, "B left the mode: cold boot of Stadium 2"):
        s.check(back["cb"]["return_menu"] == 1 and back["cb"]["return_reason"] == 0,
                "return_menu 1 (Minigame Master), reason 0 (backed out)")
    emu.run_frames(500)
    s.shot("wtb_back_in_s2")
    x = s.ctx()
    s.result["ctx_after"] = x
    s.check(emu.read32(S2_STATE) == 10, "Stadium 2 back in its mini-game menu (state %d)"
            % emu.read32(S2_STATE))
    s.check(x["mode"] & 1 == 1, "Stadium 2 opened the Minigame Master page (ctx mode %d)" % x["mode"])
    s.check(s.cb()["return_menu"] == 0, "return_menu consumed")
    s.result["events"] = w.events
    return s.finish("wtb")


# ---------------------------------------------------------------------------
def test_wtb_play(args) -> int:
    """Who's the best? played: Ready, COM level (--level as Stadium 1's index,
    3 = Hyper), win target, then mashed input until a Stadium 2 game has been
    picked and played as a guest of Stadium 1 (S1 parks, S2 plays, S1
    resumes) or --max-frames."""
    s = Session(args)
    emu = s.emu
    s.to_top_menu()
    w = Watch(s)
    s.keys("D", wait=110)
    s.keys("A", wait=140)
    s.keys("A", wait=10)                  # WHO'S THE BEST?
    emu.run_frames(600)
    s.shot("wp_player_screen")
    s.keys("A", wait=120)                 # Ready! -> COM LEVEL (cursor on Normal)
    moves = 1 - args.level                # Hyper, Hard, Normal, Easy top to bottom
    s.keys(("D" if moves > 0 else "U") * abs(moves), wait=40)
    s.shot("wp_com_level")
    s.keys("A", wait=120)                 # level -> win target
    s.shot("wp_win_target")
    s.keys("A", wait=120)                 # win target (default)
    frames = 0
    done_s2 = None
    shots = 0
    started = set()
    s1_start_at = frames + 900
    while frames < args.max_frames:
        s.mash(60)
        frames += 60
        if frames % 900 == 0:
            s.shot("wp_%03d" % shots)
            shots += 1
        # START past the instruction screen: the Stadium 2 guest's game (330
        # frames after its launcher dispatched it), and now and then for
        # Stadium 1's own games (a pause menu opened by it is closed by the
        # next A, "Continue" being the first entry)
        call = w.last("guest_call")
        in_s2 = call is not None and call["cb"]["target"] == 2 and \
            not any(ev["kind"] == "guest_return" for ev in w.events[w.events.index(call):])
        if in_s2:
            d = next((ev for ev in w.events[w.events.index(call):] if ev["kind"] == "dispatch"
                      and 0 <= ev["next"] < 12), None)
            if d is not None and d["frame"] not in started and emu.frame >= d["frame"] + 330:
                started.add(d["frame"])
                s.shot("wp_s2_guest_instructions")
                emu.press(H.START, after=60)
        elif frames >= s1_start_at:
            s1_start_at = frames + 900
            emu.press(H.START, after=30)
        if w.last("panic"):
            break
        r = w.last("resumed")
        if r and done_s2 is None and any(ev["kind"] == "guest_call" and ev["cb"]["target"] == 2
                                          for ev in w.events):
            done_s2 = r
            emu.run_frames(400)
            s.shot("wp_after_s2_resume")
            k = emu.read32(G_FRAGMENTS_S1 + F2_S1 * 8)
            if 0x80000000 <= k < 0x80400000:
                s.result["stars_after"] = list(struct.unpack(">4h", emu.read(k + 0xFA40, 8)))
                s.log("  Stadium 1 stars after the Stadium 2 game: %s" % s.result["stars_after"])
            if not args.keep_going:
                break
    calls = [ev for ev in w.events if ev["kind"] == "guest_call"]
    s.log("  guest calls: %s" % [(ev["frame"], ev["cb"]["target"], ev["cb"]["native"],
                                  ev["cb"]["diff"], ev["cb"]["mode"]) for ev in calls])
    s2c = [ev for ev in calls if ev["cb"]["target"] == 2]
    if s.check(bool(s2c), "Who's the best? picked a Stadium 2 game (guest call to Stadium 2)"):
        c = s2c[0]["cb"]
        s.check(c["host"] == 1 and c["native"] < 12 and c["mode"] == 1,
                "request: host Stadium 1, Stadium 2 game %d, championship round" % c["native"])
        s.check(c["diff"] == args.level, "difficulty carried by index: %d" % c["diff"])
        i = w.events.index(s2c[0])
        ret = next((ev for ev in w.events[i:] if ev["kind"] == "guest_return"), None)
        park = next((ev for ev in w.events[i:] if ev["kind"] == "parked"), None)
        res = next((ev for ev in w.events[i:] if ev["kind"] == "resumed"), None)
        if s.check(ret is not None, "Stadium 2 played it and returned"):
            s.check(ret["cb"]["status"] == 3, "status DONE, winner %s" % ret["cb"]["winner"])
        if s.check(park is not None and res is not None, "Stadium 1 parked and resumed"):
            s.check(park["sha"] == res["sha"], "Stadium 1 low 4 MB identical at park and resume")
    s.check(not w.last("panic"), "no switcher panic")
    s.result["events"] = w.events
    return s.finish(args.name or "wtb_play")


# ---------------------------------------------------------------------------
def test_champion(args) -> int:
    s = Session(args)
    emu = s.emu
    s.to_top_menu()
    w = Watch(s)
    s.keys("D", wait=110)
    s.keys("A", wait=140)                 # MINIGAME MASTER page
    s.keys("D", wait=60)
    s.keys("A", wait=120)                 # MINI-GAME CHAMPION
    s.shot("ch_players")
    s.keys("D", wait=40)
    s.keys("A", wait=100)                 # Ready -> COM level
    s.shot("ch_level")
    moves = (3 - args.level) - 2
    s.keys(("D" if moves > 0 else "U") * abs(moves), wait=40)
    s.keys("A", wait=150)
    s.shot("ch_after_level")
    rounds = []
    frames = 0
    max_frames = args.max_frames
    seen_games = set()
    while len(rounds) < args.rounds and frames < max_frames:
        since = len(w.events)
        # board / die / roulette: A now and then until a game is dispatched
        got = None
        for i in range(200):
            emu.press(H.A, after=40)
            frames += 45
            got = next((ev for ev in w.events[since:] if ev["kind"] == "dispatch"
                        and 0 <= ev["next"] <= 20), None)
            if got or w.last("panic"):
                break
            if i in (3, 10, 30, 60):
                s.shot("ch_r%d_pre%d" % (len(rounds), i))
            if args.verbose:
                try:
                    base = emu.read32(0x800CC630 + 0x6E * 8)
                    wd = emu.read32(base + 0x1BA20) + 1844
                    wv = [emu.read32(wd + o) for o in (0, 8, 12, 372, 380, 384, 388, 392)]
                except Exception as exc:          # noqa: BLE001
                    wv = str(exc)
                s.log("    pre %d frame %d ctx %s blob %08X pc %08X widget %s" % (
                    i, emu.frame, s.ctx(), emu.read32(0x807FF030), emu.pc & 0xFFFFFFFF, wv))
        if not s.check(got is not None, "round %d: a game was dispatched" % len(rounds)):
            s.shot("ch_r%d_stuck" % len(rounds))
            break
        g = got["next"]
        seen_games.add(g)
        s.log("round %d: game %d (%s), level %d" % (len(rounds), g, "Stadium 1 " + S1_NAMES[g - 12]
                                                  if g >= 12 else "Stadium 2", got["ctx"]["level"]))
        s.check(got["ctx"]["level"] == args.level, "level in ctx %d" % got["ctx"]["level"])
        emu.run_frames(200)
        s.shot("ch_r%d_g%d_instr" % (len(rounds), g))
        emu.press(H.START, after=60)
        calls0 = s.calls()
        n = 0
        # play until the launcher dispatches again (next game or menu)
        while n < 15000:
            s.mash(60)
            n += 60
            if any(ev["kind"] == "dispatch" for ev in w.events[since + 1:]
                   if ev is not got and w.events.index(ev) > w.events.index(got)):
                break
            if w.last("panic"):
                break
            if n % 1500 == 600:
                s.shot("ch_r%d_play%02d" % (len(rounds), n // 1500))
        frames += n
        info = {"game": g, "frames": n, "ctx": s.ctx(), "switch_calls": s.calls() - calls0}
        if g >= 12:
            ret = next((ev for ev in w.events[since:] if ev["kind"] == "guest_return"), None)
            info["s1_difficulty"] = ret and ret.get("s1_difficulty")
            info["winner"] = ret and ret["cb"]["winner"]
            s.check(ret is not None and ret["cb"]["status"] == 3,
                    "round %d: Stadium 1 game came back DONE" % len(rounds))
            if ret is not None:
                s.check(ret.get("s1_difficulty") == args.level, "Stadium 1 difficulty %s"
                        % ret.get("s1_difficulty"))
        s.log("  after round: coins %s, played mask %04X" % (info["ctx"]["coins"], info["ctx"]["played"]))
        s.shot("ch_r%d_after" % len(rounds))
        rounds.append(info)
    s.result["rounds"] = rounds
    s.result["events"] = w.events
    s.check(not w.last("panic"), "no switcher panic")
    s.check(len(rounds) >= args.rounds, "%d rounds played" % len(rounds))
    return s.finish(args.name or "champion")


# ---------------------------------------------------------------------------
MENU_FRAG = 0x800CC630 + 0x6E * 8


def _sel_page_addr() -> int:
    """The select blob's `page` variable, from the payload build's map."""
    try:
        for line in (REPO / "payload/build/s2menu.map").read_text().splitlines():
            parts = line.split()
            if parts[:1] == [".bss.page"]:
                return int(parts[1], 16)
    except OSError:
        pass
    return 0x807FF950                    # value for the build of 2026-12-12


SEL_PAGE = _sel_page_addr()        # loaded {base, size} of menu module 0x87E
SCREENS = {0: "top", 1: "players", 3: "level/target", 4: "select", 5: "board", 6: "quiz"}


def menu_state(emu) -> dict | None:
    """Menu fragment object (screen id) and select widget, None when the
    menu module is not loaded."""
    base = emu.read32(MENU_FRAG)
    if not 0x80000000 <= base < 0x80400000:
        return None
    obj = emu.read32(base + 0x1BA20)
    if not 0x80000000 <= obj < 0x80400000:
        return None
    screen = emu.read32(obj + 0x24)
    # the select widget: object + 1844 in free play (screen 4); Champion runs
    # the select inside its board screen (5) with the widget at object + 3420
    w = obj + (3420 if screen == 5 else 1844)
    return {"screen": screen, "w_timer": emu.read32(w), "cursor": emu.read32(w + 8),
            "target": emu.read32(w + 12), "pick_mode": emu.read32(w + 0x174),
            "port": emu.read32(w + 0x178), "flags": emu.read8(w + 0x18C),
            "select": emu.read32(w + 0x170) == CTX}


def test_champ_full(args) -> int:
    """Mini-Game Champion played to the end of the match.

    Coin target --target (5..9; the screen's own default 7 when omitted),
    humans on --humans ports (default 1 = port 0 only).  Between games the
    tool presses A (board, die, roulette) except when a human picks by hand:
    then, with --hand-s1, it flips to page 2 (R) and picks the Stadium 1 game
    in slot --hand-slot (the next unplayed one when that one was played).
    Logged per round: die values, who picked, how (roulette / hand / COM
    walk), the game, the winners and the coins.  The match ends when the
    menu's top screen comes back (or --max-frames)."""
    s = Session(args)
    emu = s.emu
    s.to_top_menu()
    w = Watch(s, hash_ram=False)
    picks: list[dict] = []
    sym = s.s2sym

    def on_random(e, pc):
        picks.append({"kind": "com_target", "frame": e.frame, "ra": e.reg("ra")})
        return False

    def on_record(e, pc):
        picks.append({"kind": "record", "frame": e.frame, "played": s.ctx()["played"],
                      "hi": e.read8(sym["s2_played_hi"])})
        return False

    def on_walk(e, pc):
        if not picks or picks[-1]["kind"] != "walk":
            picks.append({"kind": "walk", "frame": e.frame, "target": e.read32(e.reg("a0") + 12)})
        return False

    if not args.orig:
        emu.add_exec_breakpoint(sym["s2_champ_random_hook"], on_random)
        emu.add_exec_breakpoint(sym["s2_champ_record_hook"], on_record)
        emu.add_exec_breakpoint(sym["s2_champ_com_walk"], on_walk)
    humans = [int(x) for x in args.humans.split(",")] if args.humans else [0]

    if args.orig:
        # the unmodified Stadium 2 ROM (--rom): title, map, Mini-Games, then
        # the four-button menu (Champion = top right)
        # Game Pak check, Please Select (its first A is not taken), map,
        # Mini-Games (found by trial on the harness core)
        for b, wait in ((H.A, 300), (H.A, 600), (H.D_UP, 200), (H.A, 600), (H.D_UP, 200),
                        (H.A, 300)):
            emu.press(b, after=wait)
        emu.run_frames(200)
        s.check(emu.read32(S2_STATE) == 10, "original: mini-game menu reached")
        s.shot("cf_orig_menu")
        s.keys("R", wait=60)
        s.keys("A", wait=120)
    else:
        s.keys("D", wait=110)
        s.keys("A", wait=140)             # MINIGAME MASTER page
        s.keys("D", wait=60)
        s.keys("A", wait=120)             # MINI-GAME CHAMPION: player entry
    for p in humans:
        if p != 0:
            emu.press(H.A, port=p, after=40)  # port p joins
    s.shot("cf_players")
    s.keys("D", wait=40)
    s.keys("A", wait=100)                 # Ready -> COM level
    moves = (3 - args.level) - 2
    s.keys(("D" if moves > 0 else "U") * abs(moves), wait=40)
    s.shot("cf_level")
    s.keys("A", wait=150)                 # -> coin target
    target0 = struct.unpack(">i", emu.read(CTX + 0x2188, 4))[0]
    s.log("coin target screen: ctx+0x2188 = %d" % target0)
    if args.target:
        for _ in range(8):
            t = struct.unpack(">i", emu.read(CTX + 0x2188, 4))[0]
            if t == args.target:
                break
            s.keys("U" if args.target > t else "D", wait=30)
    s.shot("cf_target")
    target = struct.unpack(">i", emu.read(CTX + 0x2188, 4))[0]
    s.check(not args.target or target == args.target, "coin target %d (default %d)" % (target, target0))
    s.result["target"] = target
    s.result["target_default"] = target0
    s.keys("A", wait=120)

    rounds: list[dict] = []
    frames = 0
    hand_s1_done = False
    last_screen = None
    hand_tries = 0
    while frames < args.max_frames:
        since = len(w.events)
        pk0 = len(picks)
        got = None
        info: dict = {"die": None, "picker": None, "how": None}
        if args.states:
            emu.save_state(str(s.out / ("%s_r%d.st" % (args.name or "champ_full", len(rounds)))))
        for i in range(400):
            m = menu_state(emu)
            x = s.ctx()
            if m and m["screen"] == 5 and not m["select"] and i % 6 == 3:
                s.shot("cf_r%d_board%03d" % (len(rounds), i))
            if m and m["screen"] != last_screen:
                s.log("    [%d] screen %s ctx %s" % (emu.frame, SCREENS.get(m["screen"], m["screen"]), x))
                last_screen = m["screen"]
                if m["screen"] in (5, 6):
                    s.shot("cf_r%d_scr%d_%d" % (len(rounds), m["screen"], emu.frame))
            if m and m["screen"] == 0 and x["flow"] != 2 and rounds:
                break                     # match over, top menu
            if m and m["select"] and m["screen"] in (4, 5):
                info["die"] = list(emu.read(CTX + 0x218C, 4))
                info["hand_flag"] = struct.unpack(">b", emu.read(CTX + 0x218F, 1))[0]
                info["pick_mode"] = m["pick_mode"]
                info["picker"] = m["port"]
                if m["pick_mode"] == 1 and m["port"] in humans and not (m["flags"] & 0x80):
                    # a human picks by hand
                    info["how"] = "human hand"
                    emu.run_frames(40)
                    s.shot("cf_r%d_hand_start" % len(rounds))
                    if args.hand_s1 and hand_tries < 3:
                        hand_tries += 1
                        for _ in range(6):    # R until the select blob's page is 1
                            if emu.read32(SEL_PAGE) == 1:
                                break
                            s.keys("r", wait=40)
                        s.check(emu.read32(SEL_PAGE) == 1, "round %d: R turned the hand pick to page 2"
                                % len(rounds))
                        s.shot("cf_r%d_hand_page2" % len(rounds))
                        played = s.ctx()["played"]
                        hi = emu.read8(sym["s2_played_hi"])
                        def is_played(gid):
                            if gid < 15:
                                return bool(played >> gid & 1)
                            return bool(played & 0x8000) and bool(hi >> (gid - 15) & 1)
                        slot = args.hand_slot
                        for k in range(9):
                            cand = (args.hand_slot + k) % 9
                            if not is_played(12 + cand):
                                slot = cand
                                break
                        cur = menu_state(emu)["cursor"]
                        s.log("    human hand pick: page 2, cursor slot %d -> slot %d (%s), played %04X hi %02X"
                              % (cur, slot, S1_NAMES[slot], played, hi))
                        s.keys(_page2_move(cur, slot), wait=40)
                        s.shot("cf_r%d_hand_cursor" % len(rounds))
                        info["hand_slot"] = slot
                    s.keys("A", wait=20)
                elif m["pick_mode"] == 1 and info["how"] is None:
                    info["how"] = "com walk"
                elif m["pick_mode"] == 0 and info["how"] is None:
                    info["how"] = "roulette"
            emu.press(H.A, after=20)
            frames += 24
            got = next((ev for ev in w.events[since:] if ev["kind"] == "dispatch"
                        and 0 <= ev["next"] <= 20), None)
            if got or w.last("panic"):
                break
        if got is None:
            m = menu_state(emu)
            if m and m["screen"] == 0 and rounds:
                s.log("match over: top menu (frame %d)" % emu.frame)
                break
            s.check(False, "round %d: a game was dispatched" % len(rounds))
            s.shot("cf_r%d_stuck" % len(rounds))
            break
        g = got["next"]
        if info["how"] != "human hand":
            info["how"] = "com walk" if any(p["kind"] == "walk" for p in picks[pk0:]) else "roulette"
        info.update({"game": g, "name": "S1 " + S1_NAMES[g - 12] if g >= 12 else "S2 %d" % g,
                     "level": got["ctx"]["level"], "picks": picks[pk0:]})
        s.log("round %d: game %d (%s) die %s picker %s how %s picks %s" % (
            len(rounds), g, info["name"], info["die"], info["picker"], info["how"], picks[pk0:]))
        s.check(got["ctx"]["level"] == args.level, "round %d: level in ctx %d" % (len(rounds), got["ctx"]["level"]))
        emu.run_frames(200)
        s.shot("cf_r%d_g%d_instr" % (len(rounds), g))
        emu.press(H.START, after=60)
        n = 0
        while n < 15000:
            # stop mashing as soon as the menu module is back: B on the
            # board opens Champion's quit question, which A would confirm
            s.mash(20, ports=humans)
            n += 20
            if any(ev["kind"] == "dispatch" for ev in w.events[w.events.index(got) + 1:]):
                break
            if s.cb()["status"] not in (1, 2) and menu_state(emu):
                break                     # back on the board / quiz / top menu
            if w.last("panic"):
                break
            if n % 1500 == 600:
                s.shot("cf_r%d_play%02d" % (len(rounds), n // 1500))
        if menu_state(emu) is None and n >= 15000:
            s.check(False, "round %d: game over within 15000 frames" % len(rounds))
        frames += n
        x = s.ctx()
        info.update({"frames": n, "coins": x["coins"], "played": x["played"]})
        if g >= 12:
            ret = next((ev for ev in w.events[since:] if ev["kind"] == "guest_return"), None)
            info["s1_difficulty"] = ret and ret.get("s1_difficulty")
            info["winner"] = ret and ret["cb"]["winner"]
            info["status"] = ret and STATUS.get(ret["cb"]["status"])
            s.check(ret is not None and ret["cb"]["status"] == 3,
                    "round %d: Stadium 1 game came back DONE (winner %s)" % (len(rounds), info["winner"]))
            if ret is not None:
                s.check(ret.get("s1_difficulty") == args.level, "round %d: Stadium 1 difficulty %s"
                        % (len(rounds), ret.get("s1_difficulty")))
        s.log("  after round %d: coins %s, played %04X" % (len(rounds), x["coins"], x["played"]))
        rounds.append(info)
        if w.last("panic"):
            break
    # the end: ceremony and the top menu
    for i in range(6):
        emu.run_frames(120)
        s.shot("cf_end_%d" % i)
        m = menu_state(emu)
        if m and m["screen"] == 0:
            break
        emu.press(H.A, after=20)
    x = s.ctx()
    m = menu_state(emu)
    s.result.update({"rounds": rounds, "events": w.events, "picks": picks, "ctx_end": x, "menu_end": m})
    s.log("end: ctx %s menu %s" % (x, m))
    s.check(not w.last("panic"), "no switcher panic")
    s.check(m is not None and m["screen"] == 0, "back on the menu's top screen after the match")
    best = max(r["coins"] and max(r["coins"]) or 0 for r in rounds) if rounds else 0
    s.check(best >= target, "a player reached the coin target (%d >= %d)" % (best, target))
    s1 = [r for r in rounds if r["game"] >= 12]
    s.check(bool(s1) and len(s1) < len(rounds), "both engines' games played (%d Stadium 1 of %d)"
            % (len(s1), len(rounds)))
    if args.hand_s1:
        s.check(any(r.get("how") == "human hand" and r["game"] >= 12 for r in rounds),
                "a human hand pick took a Stadium 1 game from page 2")
    return s.finish(args.name or "champ_full")


# ---------------------------------------------------------------------------
def test_nopak(args) -> int:
    s = Session(args, rdram_mb=4)
    emu = s.emu
    emu.run_frames(120)
    s.shot("nopak_screen")
    emu.run_frames(120)
    s.shot("nopak_screen_later")
    blob = emu.read(0x80200000, 4)
    s.check(blob == b"NOPK", "no-Pak screen code at 0x80200000 (%r)" % blob)
    st = emu.read32(S2_STATE)
    s.check(not 1 <= st <= 19, "Stadium 2 never started (state word 0x%X is no game state; "
            "its .bss was never cleared)" % st)
    pc = [emu.pc & 0xFFFFFFFF for _ in range(1)]
    emu.run_frames(30)
    pc.append(emu.pc & 0xFFFFFFFF)
    s.check(all(0x80200000 <= p < 0x80200800 for p in pc), "CPU stays in the screen's code (%s)"
            % " ".join("%08X" % p for p in pc))
    return s.finish("nopak")


TESTS = {"boot": test_boot, "free": test_free, "champion": test_champion, "wtb": test_wtb,
         "wtb_play": test_wtb_play, "champ_full": test_champ_full,
         "nopak": test_nopak}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--rom", required=True)
    ap.add_argument("--manifest", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--emu-dir", default=None)
    ap.add_argument("--level", type=int, default=1, choices=range(4))
    ap.add_argument("--s2", type=int, default=0, help="free: cursor moves right before A")
    ap.add_argument("--s1", help="free: Stadium 1 slots on page 2, comma separated")
    ap.add_argument("--rounds", type=int, default=3)
    ap.add_argument("--max-frames", type=int, default=60000)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--name", help="name of the log/json/sheet files")
    ap.add_argument("--no-state", action="store_true", help="do not use a cached savestate")
    ap.add_argument("--verbose", action="store_true")
    ap.add_argument("--keep-going", action="store_true", help="wtb_play: do not stop after "
                    "the first Stadium 2 game")
    ap.add_argument("--target", type=int, help="champ_full: coin target 5..9")
    ap.add_argument("--humans", help="champ_full: human ports, comma separated (default 0)")
    ap.add_argument("--hand-s1", action="store_true", help="champ_full: a human hand pick "
                    "flips to page 2 and takes a Stadium 1 game")
    ap.add_argument("--hand-slot", type=int, default=4, help="champ_full: page-2 slot to pick")
    ap.add_argument("--states", action="store_true", help="champ_full: savestate per round")
    ap.add_argument("--orig", action="store_true", help="champ_full: --rom is the unmodified "
                    "Stadium 2 (reference run; --manifest still names a built ROM's manifest)")
    ap.add_argument("test", choices=sorted(TESTS))
    args = ap.parse_args()
    return TESTS[args.test](args)


if __name__ == "__main__":
    sys.exit(main())
