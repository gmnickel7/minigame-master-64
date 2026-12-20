#!/usr/bin/env python3
"""End-to-end emulator tests of the built ROM, driven by real button presses
from power-on (no debug trigger, no RAM pokes, no forced picks; the one
exception is `wtb_match --picks`, which needs a --debug-trigger build).

    python3 build.py --stadium1 S1 --stadium2 S2 --out OUT/rel.z64 --manifest OUT/rel.json
    python3 tools/e2e_tests.py --rom OUT/rel.z64 --manifest OUT/rel.json --out DIR TEST [options]

TEST is one of
    boot        power-on lands on the two-button menu; MINIGAME MASTER opens the
                second page (WHO'S THE BEST? / MINI-GAME CHAMPION); B goes back
    free        PLAY A MINI-GAME, 1 human + 3 COM, COM level --level (0 Easy ..
                3 Very Hard); a Stadium 2 game (--s2 N moves of the cursor) or,
                with --s1 N,.. (0..8 = ids 12..20), Stadium 1 games picked on the
                one select screen, one after the other in one session.
                Each game is played with mashed input to its end, and the select
                screen must come back.
    champion    MINIGAME MASTER -> MINI-GAME CHAMPION, 1 human + 3 COM, --rounds N
    wtb         MINIGAME MASTER -> WHO'S THE BEST?: Stadium 1's player screen
                opens; B leaves back to Stadium 2
    wtb_play    Who's the best? played with mashed input until a Stadium 2
                game was picked and played as Stadium 1's guest
    wtb_match   Who's the best? to the win target (--target), picks forced with
                --picks s2:N,s1:N on a --debug-trigger build; --quit-after N
                chooses Quit in the end menu after game N instead.  On the
                one-screen 7x3 grid a human picker is driven by presses: the
                first time the cursor visits all 21 positions (checked), then
                it walks to the next --hand game (s1:N,s2:N) and presses A.
                --humans 0,1,2,3 joins more players; --rng-wait N varies the
                session's random numbers (roulette landing)
    nopak       4 MB console: the Expansion Pak screen
    quiz        QUIZ FOR ALL from the top page, two humans, --level 0..2, played with
                random answers to the end; back on the top page
    grid        the one select screen: every slot reached, every direction from
                every slot (D-pad, stick), then 12 Stadium 2 slots + one Stadium 1 slot (--ids)
                launched

--film N (any test): a screenshot every --film-every (10) frames for N frames
from power-on and from every engine boot or resume by the switcher (black
while the VI is blanked, as a television shows it), a contact sheet per boot
(film*_sheet.png) and in TEST.json "films": the frame of the first picture,
of the game's dispatch and of its first picture (the instruction screen)
after each boot, and frames that look like uninitialised RAM ("noise").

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

import harness as H  # noqa: E402
from audio_trace import AudioTrace  # noqa: E402

from builder import control_block as C  # noqa: E402

CB = C.CONTROL_BLOCK_ADDR
ST = C.SWITCHER_STATE_ADDR
CTX = 0x801291E0  # Stadium 2 mini-game context
S2_STATE = 0x8009DE94  # Stadium 2 gCurrentGameState
DISPATCH = 0x8007299C  # launcher loop: `next` (sp+92) about to be dispatched
G_FRAGMENTS_S1 = 0x800A58F0  # Stadium 1 gFragments[]: {vaddr, size}
F2_S1 = 0x68  # Stadium 1 Kids Club module 0x878 slot
K_DIFFICULTY = 0xFA38

K_MODE = 0xFA2A
S1_VARS = 0x807FE600
S1_UNMAPPED = S1_VARS + 8  # release builds count unmapped reads here
S1_NAMES = [
    "Magikarp's Splash",
    "Clefairy Says",
    "Run, Rattata, Run",
    "Snore War",
    "Thundering Dynamo",
    "Sushi-Go-Round",
    "Ekans' Hoop Hurl",
    "Rock Harden",
    "Dig! Dig! Dig!",
]
S1_CASES = [1, 2, 3, 5, 6, 9, 13, 15, 16]
LEVELS = ["Easy", "Normal", "Hard", "Very Hard"]
STATUS = {0: "IDLE", 1: "REQUESTED", 2: "RUNNING", 3: "DONE", 4: "ABORTED", 0x80: "ERROR"}
# Select screen (s2-onescreen): one screen, slot k = launcher id k (0..11
# Stadium 2, 12..20 Stadium 1) in a 7 x 3 grid, row by row.  Up/down wrap
# within the column; left/right wrap within the row (the computer picker still
# steps through the ids in order: its walk needs that).
GRID_COLS, GRID_ROWS, GRID_GAMES = 7, 3, 21


def s1_level(level: int) -> int:
    """Kids Club difficulty a Stadium 1 game gets from Stadium 2's COM level:
    the same index, except Very Hard (3), which plays at Stadium 1's Hard (2)."""
    return min(level, 2)


def grid_neighbours(k: int) -> dict:
    row = k // GRID_COLS
    return {
        "U": k - GRID_COLS if row > 0 else k + GRID_COLS * (GRID_ROWS - 1),
        "D": k + GRID_COLS if row < GRID_ROWS - 1 else k - GRID_COLS * (GRID_ROWS - 1),
        "L": k - 1 if k % GRID_COLS > 0 else k + GRID_COLS - 1,
        "R": k + 1 if k % GRID_COLS < GRID_COLS - 1 else k - (GRID_COLS - 1),
    }


def grid_move(cur: int, target: int) -> str:
    """D-pad presses from slot `cur` to slot `target` (both = game ids)."""
    dr = target // GRID_COLS - cur // GRID_COLS
    path = ("D" * dr) if dr >= 0 else ("U" * -dr)
    dc = target % GRID_COLS - cur % GRID_COLS
    path += ("R" * dc) if dc >= 0 else ("L" * -dc)
    return path


KEYS = {
    "A": H.A,
    "B": H.B,
    "S": H.START,
    "U": H.D_UP,
    "D": H.D_DOWN,
    "L": H.D_LEFT,
    "R": H.D_RIGHT,
    "Z": H.Z,
    "l": H.L,
    "r": H.R,
}


NOISE_LIMIT = 15  # picture_stats: screens of both games measured 1..8, RAM shown as video 21..24


def picture_stats(px: bytes) -> tuple[float, float]:
    """(mean brightness 0..255, mean colour step between horizontal
    neighbours) over about 300 sampled pixels of an RGBA frame.  Uninitialised
    RAM shown as a picture is coloured noise: a step far above any screen
    of either game."""
    step = 4 * 1009
    idx = range(0, len(px) - 8, step)
    lum = sum(px[i] + px[i + 1] + px[i + 2] for i in idx) / (3.0 * len(idx))
    noise = sum(
        abs(px[i] - px[i + 4]) + abs(px[i + 1] - px[i + 5]) + abs(px[i + 2] - px[i + 6])
        for i in idx
    ) / (3.0 * len(idx))
    return round(lum, 1), round(noise, 1)


def vi_blanked(emu) -> bool:
    """True while the VI sends no picture: type bits blank, or an empty
    horizontal video range (H_VIDEO start == end, what osViBlack(TRUE) and the
    switcher write).  The core then keeps returning the last picture it made."""
    hv = emu.vi_reg(9)
    return (emu.vi_reg(0) & 3) < 2 or (hv >> 16) & 0x3FF == hv & 0x3FF


def write_black_png(path: str, w: int, h: int):
    import zlib

    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))

    rows = (b"\x00" + b"\x00" * (3 * w)) * h
    with open(path, "wb") as f:
        f.write(
            b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows, 6))
            + chunk(b"IEND", b"")
        )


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
        self.atrace = None
        if getattr(args, "audio", False):
            emu_kwargs["audio"] = str(self.out / ((args.name or args.test) + ".wav"))
        self.emu = H.Emulator(args.rom, emu_dir=args.emu_dir, **emu_kwargs)
        if getattr(args, "audio", False):
            self.atrace = AudioTrace(
                self.emu,
                rom_path=args.rom,
                manifest=None if getattr(args, "orig", False) else self.manifest,
            )
        self.shots: list[str] = []
        self.failures: list[str] = []
        self.log_lines: list[str] = []
        self.result: dict = {
            "rom_sha1": self.manifest["sha1"],
            "layout": self.manifest["layout"],
            "debug": self.manifest.get("debug"),
        }
        self.rnd = random.Random(args.seed)
        # --film N: a screenshot every --film-every frames for N frames from
        # power-on and from every engine boot or resume by the switcher
        # (Watch starts those), with a timing summary in TEST.json "films"
        self.films: list[dict] = []
        self._film: dict | None = None
        if getattr(args, "film", 0):
            self.emu.frame_hook = self._film_hook
            self.start_film("power_on", engine=2, role="power-on")

    # -- films -------------------------------------------------------------
    def start_film(self, tag: str, **info):
        """Start filming at the current frame (ends a film still running).
        Runs on the emulator thread when called from a breakpoint."""
        n = len(self.films)
        film = {
            "tag": "film%02d_%s" % (n, tag),
            "start": self.emu.frame,
            "every": self.args.film_every,
            "length": self.args.film,
            "shots": [],
        }
        film.update(info)
        self.films.append(film)
        self._film = film
        return film

    def stop_film(self, discard: bool = False):
        if self._film is not None and discard:
            self.films.remove(self._film)
        self._film = None

    def _film_hook(self, emu):
        f = self._film
        if f is None:
            return
        k = emu.frame - f["start"]
        if k % f["every"] == 0:
            fr = emu.frame_rgba()
            if fr is not None:
                path = str(self.out / ("%s_%04d.png" % (f["tag"], k)))
                if vi_blanked(emu):
                    # the core keeps its last picture while the VI is blanked;
                    # a television shows black
                    write_black_png(path, fr[0], fr[1])
                    lum, noise = 0.0, 0.0
                else:
                    emu.screenshot(path)
                    lum, noise = picture_stats(fr[2])
                f["shots"].append((k, path, lum, noise))
        if k >= f["length"]:
            self._film = None

    def film_report(self, events=()):
        """Contact sheets (one per film, frame offsets written on each cell)
        and timing: first frame with a picture, and for a boot that starts a
        game, frames from the boot to the game's dispatch and to its first
        picture (the instruction screen)."""
        try:
            from PIL import Image, ImageDraw
        except ImportError:
            Image = None
        out = []
        for f in self.films:
            shots = f["shots"]
            noisy = [k for k, _, _, noise in shots if noise > NOISE_LIMIT]
            lit = [k for k, _, lum, noise in shots if lum > 8 and noise <= NOISE_LIMIT]
            rep = {
                "tag": f["tag"],
                "start_frame": f["start"],
                "engine": f.get("engine"),
                "role": f.get("role"),
                "first_picture": lit[0] if lit else None,
                "noise_frames": noisy,
                "luminance_noise": [(k, lum, noise) for k, _, lum, noise in shots],
            }
            end = f["start"] + f["length"]
            game = next(
                (
                    ev
                    for ev in events
                    if ev["kind"] == "dispatch"
                    and 0 <= ev["next"] < 21
                    and f["start"] <= ev["frame"] <= end
                ),
                None,
            )
            if game is not None:
                rep["game_dispatch"] = game["frame"] - f["start"]
                after = [k for k in lit if k >= rep["game_dispatch"]]
                rep["game_first_picture"] = after[0] if after else None
            if Image is not None and shots:
                cols = 8
                rows = (len(shots) + cols - 1) // cols
                im = Image.new("RGB", (cols * 240, rows * 180))
                dr = ImageDraw.Draw(im)
                for i, (k, path, _lum, _noise) in enumerate(shots):
                    x, y = (i % cols) * 240, (i // cols) * 180
                    im.paste(Image.open(path).convert("RGB").resize((240, 180)), (x, y))
                    dr.text((x + 3, y + 2), "+%d" % k, fill=(255, 255, 0))
                rep["sheet"] = str(self.out / (f["tag"] + "_sheet.png"))
                im.save(rep["sheet"])
            self.log(
                "  film %s: start frame %d, first picture +%s, noise at %s%s"
                % (
                    f["tag"],
                    f["start"],
                    rep["first_picture"],
                    noisy or "none",
                    ""
                    if game is None
                    else ", game dispatched +%d, its first picture +%s"
                    % (rep["game_dispatch"], rep["game_first_picture"]),
                )
            )
            out.append(rep)
        return out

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
        if self.films:
            self._film = None
            self.result["films"] = self.film_report(getattr(self, "watch_events", ()))
        (self.out / (name + ".log")).write_text("\n".join(self.log_lines) + "\n")
        self.result["failures"] = self.failures
        self.result["pass"] = not self.failures
        (self.out / (name + ".json")).write_text(json.dumps(self.result, indent=1, default=str))
        self.emu.close()  # also writes the WAV
        if self.atrace:
            summ = self.atrace.write(str(self.out), name)
            print(
                "audio: %s, calls %s, %d of %d frames silent, %d Stadium 2 reads in "
                "reclaimed spans"
                % (
                    summ.get("wav"),
                    summ["calls"],
                    summ.get("silent_frames", 0),
                    summ.get("frames", 0),
                    len(summ.get("s2_reads_in_reclaimed", [])),
                )
            )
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
            game=d[0x36],
            ports=list(d[C.CB_PORT : C.CB_PORT + 4]),
            diff=d[C.CB_DIFFICULTY],
            mode=d[0x3E],
            status=u32(C.CB_STATUS),
            placing=list(d[C.CB_PLACING : C.CB_PLACING + 4]),
            native_result=struct.unpack_from(">i", d, C.CB_NATIVE_RESULT)[0],
            switches=u32(C.CB_SWITCH_COUNT),
            last_error=u32(C.CB_LAST_ERROR),
            winner=list(d[C.CB_WINNER : C.CB_WINNER + 4]),
            flags=u32(0x28),
            real_mem=u32(0x2C),
            return_menu=d[0x78],
            return_reason=d[0x79],
        )

    def calls(self) -> int:
        return struct.unpack(">I", self.emu.read(ST + C.ST_CALLS, 4))[0]

    def ctx(self) -> dict:
        b = self.emu.read(CTX + 0x2180, 0x88)
        return {
            "mode": b[0],
            "level": struct.unpack_from(">b", b, 1)[0],
            "mask": b[2],
            "game": struct.unpack_from(">b", b, 3)[0],
            "flow": struct.unpack_from(">i", b, 4)[0],
            "coins": [struct.unpack_from(">i", b, 0x10 + 0x18 * i)[0] for i in range(4)],
            "played": struct.unpack_from(">H", self.emu.read(CTX + 0x21F4, 2))[0],
        }

    # -- input -------------------------------------------------------------
    def keys(self, seq: str, wait: int = 90, hold: int = 4):
        """seq: one letter per press (KEYS), '.' = wait `wait` frames."""
        for ch in seq:
            if ch == ".":
                self.emu.run_frames(wait)
            else:
                self.emu.press(KEYS[ch], hold=hold, after=wait)

    def mash(self, frames: int, ports=(0,), choices=None):
        """Random input on the human ports for `frames` frames (A often)."""
        choices = choices or [
            H.A,
            H.A,
            H.B,
            0,
            H.A | H.D_UP,
            H.D_LEFT,
            H.D_RIGHT,
            H.D_DOWN,
            H.Z,
            H.A,
            H.C_LEFT,
            H.C_RIGHT,
            H.R,
            0,
        ]
        done = 0
        while done < frames:
            for p in ports:
                self.emu.set_keys(
                    p,
                    self.rnd.choice(choices)
                    | H.stick(self.rnd.choice([-70, 0, 70]), self.rnd.choice([-70, 0, 70])),
                )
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
            if self.films and self.films[0]["tag"].endswith("power_on"):
                self.stop_film(discard=True)  # the state skips power-on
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
    for _f in range(0, 420, 30):
        emu.run_frames(30)
        states.append(emu.read32(S2_STATE))
    s.shot("boot_top_menu")
    c = s.cb()
    s.result["cb"] = c
    s.check(c["magic"] == C.MAGIC, "control block installed (magic %08X)" % c["magic"])
    s.check(c["real_mem"] == 0x800000, "switcher saw 8 MB (real_mem 0x%X)" % c["real_mem"])
    s.check(
        states[-1] == 10,
        "Stadium 2 is in its mini-game state (states seen %s)" % sorted(set(states)),
    )
    s.check(1 not in states, "no title screen on the way (state 1 never seen)")
    x = s.ctx()
    s.result["ctx_top"] = x
    s.log("  ctx", x)
    s.keys("R", wait=110)  # MINIGAME MASTER is right of PLAY A MINI-GAME
    s.shot("boot_cursor_master")
    s.keys("A", wait=140)
    s.shot("boot_master_page")
    x2 = s.ctx()
    s.check(
        x2["mode"] & 1 == 1, "MINIGAME MASTER opened the second page (ctx mode %d)" % x2["mode"]
    )
    s.keys("D", wait=110)
    s.shot("boot_master_page_champion")
    s.keys("B", wait=140)
    s.shot("boot_back_to_top")
    x3 = s.ctx()
    s.check(x3["mode"] & 1 == 0, "B back to the first page (ctx mode %d)" % x3["mode"])
    s.result["note"] = (
        "look at boot_*.png: labels PLAY A MINI-GAME / MINIGAME MASTER, then "
        "WHO'S THE BEST? / MINI-GAME CHAMPION"
    )
    return s.finish("boot")


# ---------------------------------------------------------------------------
class Watch:
    """Breakpoints that record the launcher's dispatches, guest calls,
    parks, resumes, Stadium 1's difficulty and any switcher panic."""

    def __init__(self, s: Session, hash_ram: bool = True):
        self.s = s
        self.events: list[dict] = []
        self.hash_ram = hash_ram
        self.force_winner = None  # champ_full --force-tie
        emu = s.emu
        emu.clear_breakpoints()
        if s.atrace:
            s.atrace.install()
        emu.add_exec_breakpoint(DISPATCH, self.on_dispatch)
        emu.add_exec_breakpoint(s.sym["switcher_guest_call_entry"], self.on_call)
        emu.add_exec_breakpoint(s.sym["switcher_mark_parked"], self.on_parked)
        emu.add_exec_breakpoint(s.sym["switcher_guest_return_entry"], self.on_return)
        emu.add_exec_breakpoint(s.sym["switcher_resume_done"], self.on_resume)
        emu.add_exec_breakpoint(s.sym["switcher_panic_entry"], self.on_panic)
        emu.add_exec_breakpoint(s.sym["switcher_cold_boot_entry"], self.on_cold)
        if "s2_capture_hook" in s.s2sym:
            emu.add_exec_breakpoint(s.s2sym["s2_capture_hook"], self.on_capture)
        s.watch_events = self.events
        if getattr(s.args, "film", 0):
            emu.add_exec_breakpoint(s.sym["switcher_jump_to_engine"], self.on_engine_boot)

    def add(self, kind, **kw):
        ev = {"kind": kind, "frame": self.s.emu.frame}
        ev.update(kw)
        self.events.append(ev)
        if self.s.atrace and not (kind == "dispatch" and kw.get("next") == -1):
            self.s.atrace.mark(kind if kind != "dispatch" else "dispatch %s" % kw.get("next"))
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
            if self.force_winner and kw["cb"]["status"] == 3:
                # test injection: a tie as Stadium 1's result, so that the
                # Champion post-game has to run its tie-break quiz
                e.write(CB + C.CB_WINNER, bytes(self.force_winner))
                kw["forced_winner"] = list(self.force_winner)
                self.force_winner = None
        self.add("guest_return", **kw)
        return False

    def on_engine_boot(self, e, pc):
        """--film: the switcher jumps to an engine's entry (cold boot or guest
        call); film it from here."""
        c = self.s.cb()
        role = {0: "host", 1: "guest", 2: "return", 3: "mode"}.get(c["role"], str(c["role"]))
        self.add("engine_boot", engine=c["target"], role=role, switches=c["switches"])
        self.s.start_film("s%d_%s" % (c["target"], role), engine=c["target"], role=role)
        return False

    def on_resume(self, e, pc):
        if getattr(self.s.args, "film", 0):
            c = self.s.cb()
            self.s.start_film("s%d_resume" % c["host"], engine=c["host"], role="resume")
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
    s.keys("A", wait=110)  # PLAY A MINI-GAME; port 1 joins
    s.keys("D", wait=40)
    s.keys("A", wait=100)  # Ready -> COM level screen
    s.shot("free_level_screen_%d" % level)
    moves = (3 - level) - 2  # buttons: Very Hard, Hard, Normal, Easy; cursor on Normal
    s.keys(("D" if moves > 0 else "U") * abs(moves), wait=40)
    s.shot("free_level_cursor_%d" % level)
    s.keys("A", wait=150)  # level picked -> game select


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
    if not s.check(
        any(ev["kind"] == "capture" for ev in w.events[start:]),
        "%s: result recorded by the shared library after %d frames" % (tag, n),
    ):
        return False
    # Result banner (waits for A), then the end menu (Play again / Play a
    # different game / Quit, cursor on Play again, a gold box): A until the
    # box is seen, then Down, A.
    since = len(w.events)
    menu = False
    for _i in range(40):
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
        ok = s.check(
            d is not None and 0 <= d["next"] < 12,
            "a Stadium 2 game was dispatched (next %s)" % (d and d["next"]),
        )
        if ok:
            s.check(
                d["ctx"]["level"] == args.level,
                "COM level in ctx+0x2181 = %d (%s)" % (d["ctx"]["level"], LEVELS[args.level]),
            )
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
        for n, slot in enumerate(slots):
            cur = select_cursor(s)
            s.log("  select cursor at slot %d" % cur)
            _s1_round(s, w, slot, cur, args.level, n)
    s.result["events"] = w.events
    return s.finish(args.name or "free")


def grid_walk(s: Session, target: int, read_cursor, wait: int = 30) -> int:
    """Walk the cursor to `target` one press at a time, checking each step
    against the grid's neighbours and repeating a press the screen did not
    take yet (it ignores input until its slots have flown in).  Returns the
    number of repeated presses."""
    retries = 0
    for _ in range(40):
        cur = read_cursor()
        path = grid_move(cur, target)
        if not path:
            break
        s.keys(path[0], wait=wait)
        if read_cursor() == cur:
            retries += 1
    return retries


def select_cursor(s: Session) -> int:
    """Slot under the select screen's cursor (widget = menu object + 1844, +8)."""
    base = s.emu.read32(0x800CC630 + 0x6E * 8)  # loaded address of module 0x87E
    obj = s.emu.read32(base + 0x1BA20)
    return s.emu.read32(obj + 1844 + 8)


def _s1_round(s: Session, w: Watch, slot: int, cur: int, level: int, n: int):
    emu = s.emu
    name = S1_NAMES[slot]
    tag = "s1_%d_%s" % (n, name.split()[0].strip("'!,").lower())
    s.log("Stadium 1 game: %s (id %d), level %s" % (name, 12 + slot, LEVELS[level]))
    s.keys(grid_move(cur, 12 + slot), wait=40)
    s.check(select_cursor(s) == 12 + slot, "cursor on slot %d (%d)" % (12 + slot, select_cursor(s)))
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
    s.check(
        d is not None and d["next"] == 12 + slot,
        "dispatch next = %d (%s)" % (12 + slot, d and d["next"]),
    )
    call = next((ev for ev in w.events[since:] if ev["kind"] == "guest_call"), None)
    if not s.check(call is not None, "guest call started"):
        return
    cb = call["cb"]
    s.check(
        cb["target"] == 1 and cb["native"] == S1_CASES[slot],
        "request: Stadium 1 launcher case %d (got target %d case %d)"
        % (S1_CASES[slot], cb["target"], cb["native"]),
    )
    want = s1_level(level)
    s.check(cb["diff"] == want, "request difficulty %d (%s)" % (cb["diff"], LEVELS[want]))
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
        if (
            frames % 200 == 0
            and w.last("guest_return")
            and any(ev["kind"] == "guest_return" for ev in w.events[since:])
        ):
            break
    ret = next((ev for ev in w.events[since:] if ev["kind"] == "guest_return"), None)
    if not s.check(
        ret is not None,
        "%s finished and Stadium 1 called guest_return (%d frames)" % (name, frames),
    ):
        s.shot(tag + "_stuck")
        return
    s.check(
        ret.get("s1_difficulty") == want,
        "Stadium 1 played it at Kids Club difficulty %s (%s)"
        % (ret.get("s1_difficulty"), ["Easy", "Normal", "Hard", "Hyper"][want]),
    )
    s.check(
        ret["cb"]["status"] == 3,
        "status DONE (%s), winner %s"
        % (STATUS.get(ret["cb"]["status"], ret["cb"]["status"]), ret["cb"]["winner"]),
    )
    s.check(
        ret.get("s1_unmapped", 0) == 0,
        "no unmapped Stadium 1 reads (counter %s)" % ret.get("s1_unmapped"),
    )
    s.check(not any(ev["kind"] == "panic" for ev in w.events[since:]), "no switcher panic")
    for _ in range(60):
        if any(ev["kind"] == "resumed" for ev in w.events[since:]):
            break
        emu.run_frames(10)
    park = next((ev for ev in w.events[since:] if ev["kind"] == "parked"), None)
    res = next((ev for ev in w.events[since:] if ev["kind"] == "resumed"), None)
    if s.check(park is not None and res is not None, "Stadium 2 parked and resumed"):
        s.check(
            park.get("sha") == res.get("sha"),
            "Stadium 2 low 4 MB identical at park and resume (%s)" % (park.get("sha") or "")[:12],
        )
    idx = w.events.index(res) if res else since
    if s.check(_wait_select(s, w, idx), "back to the select screen (next = -1)"):
        emu.run_frames(150)
        s.shot(tag + "_back_select")
    s.result["games"].append(
        {
            "engine": "s1",
            "slot": slot,
            "name": name,
            "level": level,
            "s1_difficulty": ret.get("s1_difficulty"),
            "winner": ret["cb"]["winner"],
            "frames": frames,
            "park_frame": park and park["frame"],
            "resume_frame": res and res["frame"],
        }
    )


# ---------------------------------------------------------------------------
def test_wtb(args) -> int:
    s = Session(args)
    emu = s.emu
    s.to_top_menu()
    w = Watch(s, hash_ram=False)
    s.keys("R", wait=110)  # MINIGAME MASTER is right of PLAY A MINI-GAME
    s.keys("A", wait=140)  # MINIGAME MASTER page
    s.shot("wtb_master_page")
    s.keys("A", wait=10)  # WHO'S THE BEST? (top button)
    for _ in range(120):
        if w.last("cold_boot"):
            break
        emu.run_frames(10)
    cold = w.last("cold_boot")
    if s.check(cold is not None and cold["engine"] == 1, "cold boot of Stadium 1 requested"):
        c = cold["cb"]
        s.check(
            c["role"] == C.CB_ROLE_MODE_ENTRY and c["mode"] == 1 and c["host"] == 2,
            "mode entry, mode 1 (Who's the best?), host Stadium 2 (role %d mode %d host %d)"
            % (c["role"], c["mode"], c["host"]),
        )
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
        s.check(
            back["cb"]["return_menu"] == 1 and back["cb"]["return_reason"] == 0,
            "return_menu 1 (Minigame Master), reason 0 (backed out)",
        )
    emu.run_frames(500)
    s.shot("wtb_back_in_s2")
    x = s.ctx()
    s.result["ctx_after"] = x
    s.check(
        emu.read32(S2_STATE) == 10,
        "Stadium 2 back in its mini-game menu (state %d)" % emu.read32(S2_STATE),
    )
    s.check(
        x["mode"] & 1 == 1, "Stadium 2 opened the Minigame Master page (ctx mode %d)" % x["mode"]
    )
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
    s.keys("R", wait=110)  # MINIGAME MASTER is right of PLAY A MINI-GAME
    s.keys("A", wait=140)
    s.keys("A", wait=10)  # WHO'S THE BEST?
    emu.run_frames(600)
    s.shot("wp_player_screen")
    s.keys("A", wait=120)  # Ready! -> COM LEVEL (cursor on Normal)
    moves = 1 - args.level  # Hyper, Hard, Normal, Easy top to bottom
    s.keys(("D" if moves > 0 else "U") * abs(moves), wait=40)
    s.shot("wp_com_level")
    s.keys("A", wait=120)  # level -> win target
    s.shot("wp_win_target")
    s.keys("A", wait=120)  # win target (default)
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
        in_s2 = (
            call is not None
            and call["cb"]["target"] == 2
            and not any(ev["kind"] == "guest_return" for ev in w.events[w.events.index(call) :])
        )
        if in_s2:
            d = next(
                (
                    ev
                    for ev in w.events[w.events.index(call) :]
                    if ev["kind"] == "dispatch" and 0 <= ev["next"] < 12
                ),
                None,
            )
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
        if (
            r
            and done_s2 is None
            and any(ev["kind"] == "guest_call" and ev["cb"]["target"] == 2 for ev in w.events)
        ):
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
    s.log(
        "  guest calls: %s"
        % [
            (
                ev["frame"],
                ev["cb"]["target"],
                ev["cb"]["native"],
                ev["cb"]["diff"],
                ev["cb"]["mode"],
            )
            for ev in calls
        ]
    )
    s2c = [ev for ev in calls if ev["cb"]["target"] == 2]
    if s.check(bool(s2c), "Who's the best? picked a Stadium 2 game (guest call to Stadium 2)"):
        c = s2c[0]["cb"]
        s.check(
            c["host"] == 1 and c["native"] < 12 and c["mode"] == 1,
            "request: host Stadium 1, Stadium 2 game %d, championship round" % c["native"],
        )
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
# Who's the best? over 21 games (wtb-polish).  These two tests may use the
# debug trigger (a --debug-trigger build) to force what the roulette or a COM
# picker lands on; on a release build they play whatever is picked.
V_SEL_POS = S1_VARS + 0x20  # grid position under the cursor (0..20)
V_SEL_PATCHED = S1_VARS + 0x30
V_LAST_GAME = S1_VARS + 0x38
V_ART_OK = S1_VARS + 0x3C
V_RESULTS_RUNS = S1_VARS + 0x44
V_MOVES = S1_VARS + 0x40
V_RESULTS_CODE = S1_VARS + 0x48
F39_STATE = 0xA26C
F39_PANEL0 = 0xA240  # panel *; +2 s16 = 2 while the grid takes input
K_PICKER = 0xFA48
K_IS_COM = 0xFA30
COLS = 7  # the one-screen grid: 7 x 3, row-major


def grid_game(pos: int) -> int:
    """Combined id of the game at a grid position: Stadium 1's nine first."""
    return 12 + pos if pos < 9 else pos - 9


def grid_pos(g: int) -> int:
    return g - 12 if g >= 12 else g + 9


def grid_path(src: int, dst: int) -> str:
    """Presses (U/D/L/R) from grid position src to dst, shortest with wrap."""
    out = ""
    dc = (dst % COLS - src % COLS) % COLS
    out += "R" * dc if dc <= COLS // 2 else "L" * (COLS - dc)
    dr = (dst // COLS - src // COLS) % 3
    out += "D" * dr if dr <= 1 else "U"
    return out


GRID_STEP = {"R": (0, 1), "L": (0, -1), "D": (1, 0), "U": (-1, 0)}


def grid_after(pos: int, key: str) -> int:
    dr, dc = GRID_STEP[key]
    return ((pos // COLS + dr) % 3) * COLS + (pos % COLS + dc) % COLS


K_STARS = 0xFA40
K_OVERLAY_STATE = 0xFC40
DEBUG_CMD = ST + 4
FORCE_PICK = 0x800
F39_S1 = 0x15  # Stadium 1 gFragments slot of the select module 0x825
SEL_NONE = 0xFFFFFFFF


def game_name(g: int) -> str:
    return ("S2 game %d" % g) if g < 12 else S1_NAMES[g - 12]


def _parse_picks(text: str | None) -> list[int]:
    """'s2:10,s1:7' -> combined ids (Stadium 2 game g = g, Stadium 1 slot j = 12 + j)."""
    out = []
    for item in (text or "").split(","):
        if item:
            eng, n = item.split(":")
            out.append(int(n) + (12 if eng == "s1" else 0))
    return out


def _wtb_setup(
    s: Session,
    level: int,
    target: int,
    first_pick: int | None = None,
    orig: bool = False,
    humans=(0,),
    rng_wait: int = 0,
):
    """Power-on to the Who's the best? roulette.  humans: ports that join
    (port 0 always; with all four the COM level screen is skipped).
    rng_wait: frames on the top menu first (the session's random seed takes
    the CPU count when the mode starts, so this varies the roulette)."""
    if orig:
        # the unmodified Stadium 1 (docs/findings/harness.md): power-on to
        # Kids Club's "Pick a game / Who's the best?", then the lower button
        s.emu.run_frames(700)
        s.keys("S", wait=120)
        s.keys("S", wait=120)
        s.keys("A", wait=150)  # main menu
        s.keys("A", wait=150)  # map
        s.keys("RDL", wait=60)  # Kids Club
        s.keys("A", wait=300)
        s.emu.press(H.stick(0, -70), hold=12, after=60)  # this menu reads the stick
        s.shot("m_orig_kids_club")
        s.keys("A", wait=10)  # WHO'S THE BEST?
    else:
        s.to_top_menu()
        if rng_wait:
            s.emu.run_frames(rng_wait)
        s.keys("R", wait=110)  # MINIGAME MASTER is right of PLAY A MINI-GAME
        s.keys("A", wait=140)
        s.keys("A", wait=10)  # WHO'S THE BEST?
    s.emu.run_frames(600)
    s.shot("m_player_screen")
    others = [p for p in humans if p != 0]
    if others:
        s.keys("U", wait=40)  # "Who wants to play?" row
        for p in others:
            s.emu.press(H.A, port=p, after=40)
        s.keys("D", wait=40)
        s.shot("m_players_joined")
    s.keys("A", wait=120)  # Ready! -> COM LEVEL (cursor on Normal)
    if len(set(humans) | {0}) < 4:
        moves = 1 - level
        s.keys(("D" if moves > 0 else "U") * abs(moves), wait=40)
        s.keys("A", wait=120)  # -> win target (3)
    d = target - 3
    s.keys(("U" if d > 0 else "D") * abs(d), wait=30)
    s.shot("m_win_target")
    if first_pick is not None:  # the roulette starts right after this A
        s.emu.write32(DEBUG_CMD, FORCE_PICK | (first_pick + 1))
        s.log("  force next pick: %s" % game_name(first_pick))
    s.keys("A", wait=5)


def _kids(s: Session):
    k = s.emu.read32(G_FRAGMENTS_S1 + F2_S1 * 8)
    return k if 0x80000000 <= k < 0x80400000 else None


def _h16(emu, addr: int) -> int:
    return struct.unpack(">h", emu.read(addr, 2))[0]


def _cstr(emu, addr: int) -> str:
    raw = emu.read(addr & 0x9FFFFFFF | 0x80000000, 40)
    return raw.split(b"\0")[0].decode("latin-1")


def _banner(emu, fv: int) -> tuple[int, str]:
    """(name pointer, text) the select screen's banner holds for its slot."""
    slot = _h16(emu, fv + 0xA28E)
    ptr = emu.read32(fv + 0xA4B0 + 4 * slot) if slot in (0, 1) else 0
    return ptr, (_cstr(emu, ptr) if 0x80000000 <= ptr < 0xC0000000 else "?")


def _name_ptr(emu, g: int) -> int:
    """Where the payload takes game g's name from (s1_grid_ovl.c name_of)."""
    if g < 12:
        return 0xA07A0000 + 0x18008 + 32 * g
    return emu.read32(S1_VARS + 0x4C + 36 * 4 + 4 * (g - 12))


class HumanGrid:
    """A human picker on the one-screen grid: the first time, the cursor visits
    all 21 positions (and wraps at each edge), checking position, banner name
    and that the screen keeps running; every time, it walks to the next hand
    pick (--hand) or a random position and presses A."""

    def __init__(self, s: Session, hand: list[int], walk: bool = True):
        self.s, self.hand, self.walk = s, list(hand), walk
        self.walked = False
        self.expect: list[int] = []  # games picked by hand, in order
        self.visited: set[int] = set()
        self.errors = 0

    def press(self, port: int, key: str, fv: int, pos: int, tag: str) -> int:
        emu = self.s.emu
        f0 = emu.frame
        emu.press(GRID_KEY[key], port=port, hold=3, after=14)
        want = grid_after(pos, key)
        got = emu.read32(V_SEL_POS)
        state = _h16(emu, fv + F39_STATE)
        ptr, text = _banner(emu, fv)
        ok = (
            got == want and state == 5 and emu.frame > f0 and ptr == _name_ptr(emu, grid_game(want))
        )
        if not ok:
            self.errors += 1
        self.visited.add(got)
        self.s.log(
            "    %s %s -> pos %d (want %d) state %d banner %r %s"
            % (tag, key, got, want, state, text, "" if ok else "  <-- mismatch")
        )
        return got

    def run(self, fv: int, port: int):
        s, emu = self.s, self.s.emu
        for _ in range(60):  # the panels flip in first
            p0 = emu.read32(fv + F39_PANEL0)
            if 0x80000000 <= p0 < 0x80800000 and _h16(emu, p0 + 2) == 2:
                break
            emu.run_frames(10)
        pos = emu.read32(V_SEL_POS)
        s.log(
            "  [%d] human picker port %d on the grid at %d (%s)"
            % (emu.frame, port, pos, game_name(grid_game(pos)))
        )
        s.shot("m_grid_human_%d" % emu.frame)
        if self.walk and not self.walked:
            self.walked = True
            self.visited.add(pos)
            keys = grid_path(pos, 0) + "RRRRRRDLLLLLLDRRRRRR" + "RDLU"
            for i, key in enumerate(keys):
                pos = self.press(port, key, fv, pos, "walk")
                s.shot("m_walk_%02d" % i)
            s.sheet("wtb_walk_sheet", [x for x in s.shots if "/m_walk_" in x], cols=7)
        target = grid_pos(self.hand.pop(0)) if self.hand else s.rnd.randrange(21)
        for key in grid_path(pos, target):
            pos = self.press(port, key, fv, pos, "to pick")
        s.shot("m_hand_pick_%02d" % (len(self.expect) + 1))
        self.expect.append(grid_game(pos))
        s.log("  [%d] port %d presses A on %s" % (emu.frame, port, game_name(grid_game(pos))))
        emu.press(H.A, port=port, hold=3, after=2)
        n = len(self.expect)
        for i in range(8):  # the pick: strips turn, panels fly out
            emu.run_frames(5)
            s.shot("m_picked_%02d_%d" % (n, i))
        s.sheet(
            "wtb_pick_%02d_sheet" % n, [x for x in s.shots if "/m_picked_%02d_" % n in x], cols=4
        )


GRID_KEY = {"R": H.D_RIGHT, "L": H.D_LEFT, "U": H.D_UP, "D": H.D_DOWN}


def test_wtb_match(args) -> int:
    """A Who's the best? match to the win target (--target) with picks forced
    (--picks, debug-trigger builds) where the roulette or a COM picks.  Each
    pick, each Stadium 2 guest game, Stadium 1's end-of-game sequence after
    it (results_runs) and the stars are logged; the match must end with a
    champion.  --quit-after N: choose Quit in the end menu after game N
    instead, which must leave to Stadium 2's Minigame Master page."""
    s = Session(args)
    emu = s.emu
    orig = bool(args.orig)
    w = Watch(s)
    if orig:
        emu.clear_breakpoints()  # the payload's addresses mean nothing there
        if s.atrace:
            s.atrace.install()
    else:
        emu.add_exec_breakpoint(
            s.sym["s1_wtb_results"], lambda e, pc: (w.add("s1_results"), False)[1]
        )
    picks = _parse_picks(args.picks)
    hand = _parse_picks(args.hand)
    humans = sorted({0} | {int(x) for x in (args.humans or "0").split(",") if x != ""})
    debug = bool(s.manifest.get("debug_trigger") or s.manifest.get("debug"))
    if picks and (orig or not debug):
        s.check(False, "--picks needs a --debug-trigger build")
        return s.finish(args.name or "wtb_match")
    # --s1-only: no L/R/Z in the mashed input (the comparison with the
    # unmodified Stadium 1)
    choices = (
        [H.A, H.A, H.B, 0, H.A | H.D_UP, H.D_LEFT, H.D_RIGHT, H.D_DOWN, H.A, H.C_LEFT, H.C_RIGHT, 0]
        if args.s1_only
        else None
    )
    grid = HumanGrid(s, hand, walk=not orig)
    _wtb_setup(
        s, args.level, args.target or 3, picks[0] if picks else None, orig, humans, args.rng_wait
    )
    s.log("  humans on ports %s" % humans)
    k = _kids(s)
    mode = struct.unpack(">h", emu.read(k + K_MODE, 2))[0] if k else None
    s.check(mode == 1, "Kids Club in Who's the best? mode (K_MODE %s)" % mode)
    played, stars, pi = [], [0, 0, 0, 0], 1 if picks else 0
    flow: list = []  # per game: overlay states seen, in order
    last_ov = 0
    sel_slot, sel_seen, pending = -1, False, False
    frames, started, shots, s1_start, sel_shots = 0, set(), 0, [], 0
    roulettes: list[int] = []  # games the first-game roulette landed on
    pick_frames: list[int] = []
    champ_stars = None
    roulette_now = False
    hand_picks: list[int] = []  # (expected, got) checked at each human pick
    human_now = False
    max_pos_seen = -1
    champion = quit_sent = False
    champ_emu_frame = 0
    end_frame = None
    while frames < args.max_frames:
        if picks and pi < len(picks) and emu.read32(DEBUG_CMD) == 0 and len(played) >= pi:
            emu.write32(DEBUG_CMD, FORCE_PICK | (picks[pi] + 1))
            s.log("  force next pick: %s" % game_name(picks[pi]))
            pi += 1
        k = _kids(s)
        ov = struct.unpack(">i", emu.read(k + K_OVERLAY_STATE, 4))[0] if k else 0
        if not 0 <= ov <= 6:
            ov = 0  # module memory not (yet) the Kids Club's
        in_s2 = False
        call = w.last("guest_call")
        if call is not None and call["cb"]["target"] == 2:
            in_s2 = not any(ev["kind"] == "guest_return" for ev in w.events[w.events.index(call) :])
        fv0 = emu.read32(G_FRAGMENTS_S1 + F39_S1 * 8)
        grid_up = (
            not orig
            and not in_s2
            and k
            and 0x80000000 <= fv0 < 0x80400000
            and emu.read32(V_SEL_PATCHED) == 1
            and _h16(emu, fv0 + F39_STATE) in (0, 5, 6, 7)
        )
        if grid_up:
            # the select screen's grid: no mashing; a human picker is driven
            # by HumanGrid, the roulette and a COM picker run by themselves
            picker = _h16(emu, k + K_PICKER)
            st5 = _h16(emu, fv0 + F39_STATE) == 5
            if st5:
                max_pos_seen = max(max_pos_seen, emu.read32(V_SEL_POS))
            if picker < 0 and st5 and not roulette_now:
                roulette_now = True
                s.shot("m_roulette_%02d" % (len(played) + 1))
            if (
                st5
                and 0 <= picker <= 3
                and _h16(emu, k + K_IS_COM + 2 * picker) == 0
                and not human_now
            ):
                human_now = True
                grid.run(fv0, picker)
            else:
                emu.run_frames(30)
            frames += 30
        elif 1 <= ov <= 5 and not in_s2:  # 6 = finished; it stays until the next game
            # Stadium 1's end-of-game overlay: A only (B/Down would reach Quit)
            if ov == 3 and args.quit_after and len(played) >= args.quit_after and not quit_sent:
                emu.run_frames(30)
                s.shot("m_end_menu_quit")
                # Continue / Restart / Quit, or Play again / Quit for a champion
                s.keys("D" if champion else "DD", wait=30)
                s.shot("m_end_menu_quit_sel")
                s.keys("A", wait=60)
                quit_sent = True
                s.log("  Quit chosen after game %d" % len(played))
            else:
                emu.press(H.A, after=26)
            frames += 30
            if args.verbose:
                s.shot("m_ov_%05d_s%d" % (emu.frame, ov))
        else:
            s.mash(60, ports=tuple(humans), choices=choices)
            frames += 60
        if k and ov != last_ov:
            if ov != 0:
                if last_ov in (0, 6) or not flow:
                    flow.append([])
                flow[-1].append(ov)
            last_ov = ov
        if in_s2:
            d = next(
                (
                    ev
                    for ev in w.events[w.events.index(call) :]
                    if ev["kind"] == "dispatch" and 0 <= ev["next"] < 12
                ),
                None,
            )
            if d is not None and d["frame"] not in started and emu.frame >= d["frame"] + 330:
                started.add(d["frame"])
                emu.press(H.START, after=60)
        elif s1_start and emu.frame >= s1_start[0]:
            # a Stadium 1 game's instruction screen wants START; a pause menu
            # that START opens instead is closed by A ("Continue" is first)
            s1_start.pop(0)
            emu.press(H.START, after=20)
            for _ in range(3):
                emu.press(H.A, after=12)
        # a pick = the select module freed (the same game may be picked again)
        fv_now = emu.read32(G_FRAGMENTS_S1 + F39_S1 * 8)
        g = None
        if pending:  # the payload records the pick after the module returned
            pending = False
            g = emu.read32(V_LAST_GAME)
        if 0x80000000 <= fv_now < 0x80400000:
            sel_seen = True
            sel_slot = struct.unpack(">h", emu.read(fv_now + 0xA28E, 2))[0]
        elif sel_seen:
            sel_seen = False
            if orig:  # the unmodified game: slot j = Stadium 1 game j
                g = 12 + sel_slot if 0 <= sel_slot < 9 else None
            else:
                pending = True
        if g is not None and g < 21:
            if g >= 12:
                s1_start = [emu.frame + 300, emu.frame + 650]
            played.append(g)
            pick_frames.append(emu.frame)
            how = "roulette" if roulette_now else "human" if human_now else "COM"
            s.log("  [%d] pick %d (%s): %s" % (emu.frame, len(played), how, game_name(g)))
            s.shot("m_pick_%02d" % len(played))
            if roulette_now:
                roulettes.append(g)
            if human_now and grid.expect:
                hand_picks.append((grid.expect[-1], g))
            roulette_now = human_now = False
        fv = emu.read32(G_FRAGMENTS_S1 + F39_S1 * 8)
        if (
            not in_s2
            and 0x80000000 <= fv < 0x80400000
            and sel_shots < 4 * (len(played) + 1)
            and frames % 120 == 0
        ):
            s.shot("m_sel_%02d_%d" % (len(played) + 1, sel_shots % 4))
            sel_shots += 1
        if args.verbose and frames % 600 == 0:
            f39 = (
                struct.unpack(">hh", emu.read(fv + 0xA26C, 4))
                + struct.unpack(">h", emu.read(fv + 0xA28E, 2))
                if 0x80000000 <= fv < 0x80400000
                else None
            )
            s.log(
                "  [%d] ov %d picker %s f39(state,?,slot) %s debug_cmd %x"
                % (
                    emu.frame,
                    ov,
                    struct.unpack(">h", emu.read(k + 0xFA48, 2))[0] if k else None,
                    f39,
                    emu.read32(DEBUG_CMD),
                )
            )
            s.shot("m_t_%06d" % emu.frame)
        if k and not in_s2:
            st = list(struct.unpack(">4h", emu.read(k + K_STARS, 8)))
            if st != stars and all(0 <= x <= 9 for x in st):
                stars = st
                s.log("  [%d] stars %s" % (emu.frame, stars))
                s.shot("m_stars_%02d" % shots)
                shots += 1
                if max(stars) >= (args.target or 3) and not champion:
                    champion = True
                    champ_stars = list(stars)
                    end_frame = frames
                    champ_emu_frame = emu.frame
        if champion and ov == 3 and "m_champion" not in " ".join(s.shots):
            s.shot("m_champion")
        if w.last("panic") or (champion and frames > end_frame + 1500):
            break
        if quit_sent and w.last("cold_boot") and w.last("cold_boot")["engine"] == 2:
            break
    s.result.update(
        picks=played,
        stars=stars,
        events=w.events,
        flow=flow,
        roulettes=roulettes,
        hand_picks=hand_picks,
        walk_visited=sorted(grid.visited),
    )
    s.log("  played: %s" % [game_name(g) for g in played])
    s.log("  end-of-game overlay states per game: %s" % flow)
    if orig:
        s.check(
            champion, "a player reached the win target %d: stars %s" % (args.target or 3, stars)
        )
        return s.finish(args.name or "wtb_match")
    # The loop runs on for a while after the win and keeps mashing, which can
    # start a new session (Play again); only the match that was won counts.
    s2_calls = [
        ev
        for ev in w.events
        if ev["kind"] == "guest_call"
        and ev["cb"]["target"] == 2
        and (not champion or ev.get("frame", 0) <= champ_emu_frame)
    ]
    s2_played = [
        g
        for g, fr in zip(played, pick_frames, strict=False)
        if g < 12 and (not champion or fr <= champ_emu_frame)
    ]
    s.check(emu.read32(V_ART_OK) == 1, "Stadium 2 select art read and its magic checked")
    s.check(not w.last("panic"), "no switcher panic")
    s.check(
        emu.read32(S1_UNMAPPED) == 0, "no unmapped Stadium 1 reads (%d)" % emu.read32(S1_UNMAPPED)
    )
    if picks:
        s.check(
            bool(played) and played[0] == picks[0],
            "the roulette landed on the forced first pick (%s)" % game_name(picks[0]),
        )
        s.log(
            "  forced %d of %d picks; COM and roulette picks take them in order, "
            "a human picker picks by hand" % (pi, len(picks))
        )
    s.check(
        len(s2_calls) == len(s2_played),
        "every Stadium 2 pick ran as a guest game (%d picks, %d guest calls)"
        % (len(s2_played), len(s2_calls)),
    )
    for ev in s2_calls:
        i = w.events.index(ev)
        res = next((x for x in w.events[i:] if x["kind"] == "s1_results"), None)
        s.check(
            res is not None,
            "Stadium 1's end-of-game sequence ran after Stadium 2 game %d" % ev["cb"]["native"],
        )
    s.check(emu.read32(V_SEL_PATCHED) == 1, "the select screen ran as the one-screen 21-game grid")
    s.log("  roulette landed on: %s" % [game_name(g) for g in roulettes])
    s.log("  highest grid position seen under a cursor: %d" % max_pos_seen)
    if grid.walked:
        s.check(
            len(grid.visited) == 21 and grid.errors == 0,
            "a human picker's cursor visited all 21 positions with wrap at every edge, "
            "banner name right each step, screen kept running (%d visited, %d mismatches)"
            % (len(grid.visited), grid.errors),
        )
    for want, got in hand_picks:
        s.check(
            want == got,
            "human pick by presses: wanted %s, played %s" % (game_name(want), game_name(got)),
        )
    if hand:
        turns = sum(
            1
            for g, fr in zip(played, pick_frames, strict=False)
            if not champion or fr <= champ_emu_frame
        )
        if len(hand_picks) < len(hand):
            s.log(
                "  note: %d of %d --hand picks made; the match had %d picks in all"
                % (len(hand_picks), len(hand), turns)
            )
        s.check(len(hand_picks) >= 1, "at least one --hand pick was made")
    if args.quit_after:
        cold = w.last("cold_boot")
        s.check(quit_sent, "end menu reached and Quit chosen")
        if s.check(cold is not None and cold["engine"] == 2, "Quit left to Stadium 2"):
            s.check(
                cold["cb"]["return_menu"] == 1 and cold["cb"]["return_reason"] == 1,
                "return_menu 1 (Minigame Master), reason 1 (Quit) (%d, %d)"
                % (cold["cb"]["return_menu"], cold["cb"]["return_reason"]),
            )
            emu.run_frames(500)
            s.shot("m_back_in_s2")
            s.check(emu.read32(S2_STATE) == 10, "Stadium 2 back in its mini-game menu")
    else:
        s.check(
            champion,
            "a player reached the win target %d: stars %s"
            % (args.target or 3, champ_stars or stars),
        )
        s.check(
            emu.read32(V_RESULTS_RUNS) >= len(s2_calls),
            "results runs %d" % emu.read32(V_RESULTS_RUNS),
        )
    return s.finish(args.name or "wtb_match")


# ---------------------------------------------------------------------------
def test_champion(args) -> int:
    s = Session(args)
    emu = s.emu
    s.to_top_menu()
    w = Watch(s)
    s.keys("R", wait=110)  # MINIGAME MASTER is right of PLAY A MINI-GAME
    s.keys("A", wait=140)  # MINIGAME MASTER page
    s.keys("D", wait=60)
    s.keys("A", wait=120)  # MINI-GAME CHAMPION
    s.shot("ch_players")
    s.keys("D", wait=40)
    s.keys("A", wait=100)  # Ready -> COM level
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
            got = next(
                (
                    ev
                    for ev in w.events[since:]
                    if ev["kind"] == "dispatch" and 0 <= ev["next"] <= 20
                ),
                None,
            )
            if got or w.last("panic"):
                break
            if i in (3, 10, 30, 60):
                s.shot("ch_r%d_pre%d" % (len(rounds), i))
            if args.verbose:
                try:
                    base = emu.read32(0x800CC630 + 0x6E * 8)
                    wd = emu.read32(base + 0x1BA20) + 1844
                    wv = [emu.read32(wd + o) for o in (0, 8, 12, 372, 380, 384, 388, 392)]
                except Exception as exc:  # noqa: BLE001
                    wv = str(exc)
                s.log(
                    "    pre %d frame %d ctx %s blob %08X pc %08X widget %s"
                    % (i, emu.frame, s.ctx(), emu.read32(0x807FF030), emu.pc & 0xFFFFFFFF, wv)
                )
        if not s.check(got is not None, "round %d: a game was dispatched" % len(rounds)):
            s.shot("ch_r%d_stuck" % len(rounds))
            break
        g = got["next"]
        seen_games.add(g)
        s.log(
            "round %d: game %d (%s), level %d"
            % (
                len(rounds),
                g,
                "Stadium 1 " + S1_NAMES[g - 12] if g >= 12 else "Stadium 2",
                got["ctx"]["level"],
            )
        )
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
            if any(
                ev["kind"] == "dispatch"
                for ev in w.events[since + 1 :]
                if ev is not got and w.events.index(ev) > w.events.index(got)
            ):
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
            s.check(
                ret is not None and ret["cb"]["status"] == 3,
                "round %d: Stadium 1 game came back DONE" % len(rounds),
            )
            if ret is not None:
                s.check(
                    ret.get("s1_difficulty") == s1_level(args.level),
                    "Stadium 1 difficulty %s" % ret.get("s1_difficulty"),
                )
        s.log(
            "  after round: coins %s, played mask %04X"
            % (info["ctx"]["coins"], info["ctx"]["played"])
        )
        s.shot("ch_r%d_after" % len(rounds))
        rounds.append(info)
    s.result["rounds"] = rounds
    s.result["events"] = w.events
    s.check(not w.last("panic"), "no switcher panic")
    s.check(len(rounds) >= args.rounds, "%d rounds played" % len(rounds))
    return s.finish(args.name or "champion")


# ---------------------------------------------------------------------------
MENU_FRAG = 0x800CC630 + 0x6E * 8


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
    return {
        "screen": screen,
        "w_timer": emu.read32(w),
        "cursor": emu.read32(w + 8),
        "target": emu.read32(w + 12),
        "pick_mode": emu.read32(w + 0x174),
        "port": emu.read32(w + 0x178),
        "flags": emu.read8(w + 0x18C),
        "select": emu.read32(w + 0x170) == CTX,
    }


def test_champ_full(args) -> int:
    """Mini-Game Champion played to the end of the match.

    Coin target --target (5..9; the screen's own default 7 when omitted),
    humans on --humans ports (default 1 = port 0 only).  Between games the
    tool presses A (board, die, roulette) except when a human picks by hand:
    then, with --hand-s1, it moves the cursor to Stadium 1 game --hand-slot
    (0..8 = id 12..20; the next unplayed one when that one was played).
    Logged per round: die values, who picked, how (roulette / hand / COM
    walk), the game, the winners and the coins.  The match ends when the
    menu's top screen comes back (or --max-frames)."""
    s = Session(args)
    emu = s.emu
    s.to_top_menu()
    w = Watch(s, hash_ram=False)
    if args.force_tie:
        w.force_winner = [1, 1, 0, 0]
        s.log("  --force-tie: the first Stadium 1 game's winners become 1P and COM 2 (a tie)")
    picks: list[dict] = []
    sym = s.s2sym

    def on_random(e, pc):
        picks.append({"kind": "com_target", "frame": e.frame, "ra": e.reg("ra")})
        return False

    def on_record(e, pc):
        picks.append(
            {
                "kind": "record",
                "frame": e.frame,
                "played": s.ctx()["played"],
                "hi": e.read8(sym["s2_played_hi"]),
            }
        )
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
        # the four-button menu
        # Game Pak check, Please Select (its first A is not taken), map,
        # Mini-Games (found by trial on the harness core)
        for b, wait in (
            (H.A, 300),
            (H.A, 600),
            (H.D_UP, 200),
            (H.A, 600),
            (H.D_UP, 200),
            (H.A, 300),
        ):
            emu.press(b, after=wait)
        emu.run_frames(200)
        s.check(emu.read32(S2_STATE) == 10, "original: mini-game menu reached")
        s.shot("cf_orig_menu")
        s.keys("D", wait=60)  # MINI-GAME CHAMPION is below PLAY A MINI-GAME
        s.keys("A", wait=120)
    else:
        s.keys("R", wait=110)  # MINIGAME MASTER is right of PLAY A MINI-GAME
        s.keys("A", wait=140)  # MINIGAME MASTER page
        s.keys("D", wait=60)
        s.keys("A", wait=120)  # MINI-GAME CHAMPION: player entry
    for p in humans:
        if p != 0:
            emu.press(H.A, port=p, after=40)  # port p joins
    s.shot("cf_players")
    s.keys("D", wait=40)
    s.keys("A", wait=100)  # Ready -> COM level
    moves = (3 - args.level) - 2
    s.keys(("D" if moves > 0 else "U") * abs(moves), wait=40)
    s.shot("cf_level")
    s.keys("A", wait=150)  # -> coin target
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
    s.check(
        not args.target or target == args.target, "coin target %d (default %d)" % (target, target0)
    )
    s.result["target"] = target
    s.result["target_default"] = target0
    s.keys("A", wait=120)

    rounds: list[dict] = []
    frames = 0
    last_screen = None
    hand_tries = 0
    board_best = 0
    match_over = None
    quiz_rounds: list[int] = []
    tie_states: list[int] = []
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
                s.log(
                    "    [%d] screen %s ctx %s"
                    % (emu.frame, SCREENS.get(m["screen"], m["screen"]), x)
                )
                last_screen = m["screen"]
                if m["screen"] in (5, 6):
                    s.shot("cf_r%d_scr%d_%d" % (len(rounds), m["screen"], emu.frame))
                if m["screen"] == 6 and rounds and (len(rounds) - 1) not in quiz_rounds:
                    quiz_rounds.append(len(rounds) - 1)
            if m and m["screen"] == 5:
                board_best = max(board_best, max(x["coins"]))
            if m and m["screen"] == 0 and x["flow"] != 2 and rounds:
                break  # match over, top menu
            if m and m["screen"] in (0, 1) and rounds and board_best and not any(x["coins"]):
                # the ceremony ("The Champion!", "Please play again!")
                # clears the coins and goes back to the players screen
                match_over = emu.frame
                break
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
                        played = s.ctx()["played"]
                        hi = emu.read8(sym["s2_played_hi"])

                        def is_played(gid):
                            if gid < 15:
                                return bool(played >> gid & 1)  # noqa: B023 - only called within this iteration
                            return bool(played & 0x8000) and bool(hi >> (gid - 15) & 1)  # noqa: B023 - same

                        slot = args.hand_slot
                        for k in range(9):
                            cand = (args.hand_slot + k) % 9
                            if not is_played(12 + cand):
                                slot = cand
                                break
                        cur = menu_state(emu)["cursor"]
                        s.log(
                            "    human hand pick: cursor %d -> %d (%s), played %04X hi %02X"
                            % (cur, 12 + slot, S1_NAMES[slot], played, hi)
                        )
                        retries = grid_walk(s, 12 + slot, lambda: menu_state(emu)["cursor"])
                        s.check(
                            menu_state(emu)["cursor"] == 12 + slot,
                            "round %d: hand pick cursor on %d"
                            " (%d presses repeated)" % (len(rounds), 12 + slot, retries),
                        )
                        s.shot("cf_r%d_hand_cursor" % len(rounds))
                        info["hand_slot"] = slot
                    s.keys("A", wait=20)
                elif m["pick_mode"] == 1 and info["how"] is None:
                    info["how"] = "com walk"
                elif m["pick_mode"] == 0 and info["how"] is None:
                    info["how"] = "roulette"
            emu.press(H.A, after=20)
            frames += 24
            got = next(
                (
                    ev
                    for ev in w.events[since:]
                    if ev["kind"] == "dispatch" and 0 <= ev["next"] <= 20
                ),
                None,
            )
            if got or w.last("panic"):
                break
        if got is None and match_over is not None:
            s.log(
                "match over: coins cleared, %s screen (frame %d), best on the board %d"
                % (SCREENS.get(menu_state(emu)["screen"]), match_over, board_best)
            )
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
            info["how"] = (
                "com walk" if any(p["kind"] == "walk" for p in picks[pk0:]) else "roulette"
            )
        info.update(
            {
                "game": g,
                "name": "S1 " + S1_NAMES[g - 12] if g >= 12 else "S2 %d" % g,
                "level": got["ctx"]["level"],
                "picks": picks[pk0:],
            }
        )
        s.log(
            "round %d: game %d (%s) die %s picker %s how %s picks %s"
            % (len(rounds), g, info["name"], info["die"], info["picker"], info["how"], picks[pk0:])
        )
        s.check(
            got["ctx"]["level"] == args.level,
            "round %d: level in ctx %d" % (len(rounds), got["ctx"]["level"]),
        )
        emu.run_frames(200)
        s.shot("cf_r%d_g%d_instr" % (len(rounds), g))
        emu.press(H.START, after=60)
        n = 0
        while n < 15000:
            # stop mashing as soon as the menu module is back: B on the
            # board opens Champion's quit question, which A would confirm
            s.mash(20, ports=humans)
            n += 20
            if any(ev["kind"] == "dispatch" for ev in w.events[w.events.index(got) + 1 :]):
                break
            if s.cb()["status"] not in (1, 2) and menu_state(emu):
                break  # back on the board / quiz / top menu
            if w.last("panic"):
                break
            if n % 1500 == 600:
                s.shot("cf_r%d_play%02d" % (len(rounds), n // 1500))
            ret = w.last("guest_return")
            if ret and ret.get("forced_winner") and ret["frame"] >= got["frame"] and n % 100 == 0:
                s.shot("cf_r%d_tie%05d" % (len(rounds), n))  # the tie-break, frame by frame
                st = emu.read32(S2_STATE)
                if not tie_states or tie_states[-1] != st:
                    tie_states.append(st)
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
            s.check(
                ret is not None and ret["cb"]["status"] == 3,
                "round %d: Stadium 1 game came back DONE (winner %s)"
                % (len(rounds), info["winner"]),
            )
            if ret is not None:
                s.check(
                    ret.get("s1_difficulty") == s1_level(args.level),
                    "round %d: Stadium 1 difficulty %s" % (len(rounds), ret.get("s1_difficulty")),
                )
        s.log(
            "  after round %d: coins %s (before its award on the board), played %04X"
            % (len(rounds), x["coins"], x["played"])
        )
        rounds.append(info)
        if w.last("panic"):
            break
    # the end: ceremony and the top menu
    for i in range(6):
        emu.run_frames(120)
        s.shot("cf_end_%d" % i)
        m = menu_state(emu)
        if m and m["screen"] in (0, 1):
            break
        emu.press(H.A, after=20)
    x = s.ctx()
    m = menu_state(emu)
    s.result.update(
        {"rounds": rounds, "events": w.events, "picks": picks, "ctx_end": x, "menu_end": m}
    )
    s.log("end: ctx %s menu %s" % (x, m))
    s.check(not w.last("panic"), "no switcher panic")
    s.result["match_over"] = match_over
    s.result["quiz_rounds"] = quiz_rounds
    s.result["board_best"] = board_best
    s.check(
        m is not None and m["screen"] in (0, 1),
        "back on the menu after the match (%s screen)" % (m and SCREENS.get(m["screen"])),
    )
    best = max([board_best] + [max(r["coins"]) for r in rounds if r["coins"]])
    s.check(best >= target, "a player reached the coin target (%d >= %d)" % (best, target))
    if args.force_tie:
        tie = next((i for i, r in enumerate(rounds) if r["game"] >= 12), None)
        # the quiz is its own module (not the menu's screen 6): judged from
        # the cf_r<N>_tie* screenshots; the S2 states passed are logged
        s.log(
            "  forced tie in round %s: S2 states after the return %s, menu quiz screen in rounds %s"
            % (tie, tie_states, quiz_rounds)
        )
        s.result["tie_states"] = tie_states
    s1 = [r for r in rounds if r["game"] >= 12]
    s.check(
        bool(s1) and len(s1) < len(rounds),
        "both engines' games played (%d Stadium 1 of %d)" % (len(s1), len(rounds)),
    )
    if args.hand_s1:
        s.check(
            any(r.get("how") == "human hand" and r["game"] >= 12 for r in rounds),
            "a human hand pick took a Stadium 1 game",
        )
    return s.finish(args.name or "champ_full")


def test_grid(args) -> int:
    """The one select screen (PLAY A MINI-GAME): every slot reached, every
    direction from every slot checked against the grid's neighbours (D-pad,
    then the stick on a few slots), the name plate looked at per slot, and
    then the twelve Stadium 2 slots and one Stadium 1 slot (or --ids) launched
    from a savestate of the screen: the launcher dispatches the slot's id,
    Stadium 2 games start natively, a Stadium 1 game through the switcher with
    the right Kids Club case."""
    s = Session(args)
    emu = s.emu
    s.to_top_menu()
    w = Watch(s, hash_ram=False)
    _enter_free_play(s, args.level)
    emu.run_frames(60)
    s.shot("grid_start")
    m = menu_state(emu)
    s.check(
        m is not None and m["screen"] == 4 and m["pick_mode"] == 1,
        "select screen up, picked by hand (%s)" % m,
    )
    wait = 20
    cur = select_cursor(s)
    bad: list[str] = []
    moves = 0
    sheet: list[str] = []
    for k in range(GRID_GAMES):
        s.keys(grid_move(cur, k), wait=wait)
        cur = select_cursor(s)
        if cur != k:
            bad.append("could not reach %d (at %d)" % (k, cur))
            continue
        emu.run_frames(15)  # name plate fade (25 a frame)
        sheet.append(s.shot("grid_slot%02d" % k))
        for d, back in (("U", "D"), ("D", "U"), ("L", "R"), ("R", "L")):
            want = grid_neighbours(k)[d]
            s.keys(d, wait=wait)
            got = select_cursor(s)
            s.keys(back, wait=wait)
            again = select_cursor(s)
            moves += 2
            if got != want or again != k:
                bad.append("%d %s -> %d (want %d), %s -> %d" % (k, d, got, want, back, again))
    s.log("  %d slots visited, %d single moves checked" % (GRID_GAMES, moves))
    s.check(
        not bad,
        "every slot reached and every D-pad direction gives the grid neighbour (%s)"
        % ("; ".join(bad[:6]) or "all %d" % moves),
    )
    # the stick moves the cursor too (the menu's own stick-to-D-pad)
    stick_bad = []
    for k in (0, 10, 20):
        s.keys(grid_move(select_cursor(s), k), wait=wait)
        for d, (x, y) in (("U", (0, 80)), ("D", (0, -80)), ("L", (-80, 0)), ("R", (80, 0))):
            emu.set_keys(0, H.stick(x, y))
            emu.run_frames(4)
            emu.set_keys(0, 0)
            emu.run_frames(wait)
            got = select_cursor(s)
            if got != grid_neighbours(k)[d]:
                stick_bad.append("%d %s -> %d" % (k, d, got))
            s.keys(grid_move(got, k), wait=wait)
    s.check(
        not stick_bad,
        "the stick moves the cursor in all four directions (%s)"
        % ("; ".join(stick_bad) or "slots 0, 10, 20"),
    )
    m = menu_state(emu)
    s.check(
        m is not None and m["screen"] == 4 and emu.read32(S2_STATE) == 10,
        "still on the select screen after %d moves, no freeze (frame %d)" % (moves, emu.frame),
    )
    s.sheet("grid_slots_sheet", sheet, cols=7)
    # launch every slot from a savestate of the select screen
    st = str(s.out / "grid_select.st")
    emu.save_state(st)
    # Loading a savestate after Stadium 1 ran crashes this core's cached
    # interpreter ("error in ERET"), so at most one Stadium 1 id, launched
    # last; `free --s1 0,..,8` plays all nine from this screen in one session.
    ids = [int(x) for x in args.ids.split(",")] if args.ids else list(range(12)) + [12]
    s1_ids = [g for g in ids if g >= 12]
    ids = [g for g in ids if g < 12] + s1_ids[:1]
    if len(s1_ids) > 1:
        s.log("  only the first Stadium 1 id (%d) is launched in this process" % s1_ids[0])
    launched = []
    for g in ids:
        emu.load_state(st)
        emu.run_frames(5)
        since = len(w.events)
        s.keys(grid_move(select_cursor(s), g), wait=wait)
        emu.run_frames(20)
        s.shot("grid_launch%02d_cursor" % g)
        emu.press(H.A, after=10)
        d = None
        for _ in range(60):
            d = next(
                (ev for ev in w.events[since:] if ev["kind"] == "dispatch" and ev["next"] != -1),
                None,
            )
            if d:
                break
            emu.run_frames(10)
        ok = s.check(
            d is not None and d["next"] == g,
            "slot %d: launcher dispatched %s" % (g, d and d["next"]),
        )
        if g < 12:
            emu.run_frames(300)
            s.shot("grid_launch%02d_s2" % g)
            ok &= s.check(
                not any(ev["kind"] == "guest_call" for ev in w.events[since:])
                and emu.read32(S2_STATE) == 10,
                "slot %d: Stadium 2 game, no engine switch" % g,
            )
        else:
            call = None
            for _ in range(60):
                call = next((ev for ev in w.events[since:] if ev["kind"] == "guest_call"), None)
                if call:
                    break
                emu.run_frames(10)
            ok &= s.check(
                call is not None
                and call["cb"]["target"] == 1
                and call["cb"]["native"] == S1_CASES[g - 12],
                "slot %d: switcher starts Stadium 1 case %s (%s)"
                % (g, call and call["cb"]["native"], S1_NAMES[g - 12]),
            )
            emu.run_frames(300)
            s.shot("grid_launch%02d_s1" % g)
            ok &= s.check(
                s.cb()["status"] == 2 and not w.last("panic"),
                "slot %d: Stadium 1 game running (status %s)" % (g, STATUS.get(s.cb()["status"])),
            )
        launched.append({"id": g, "ok": bool(ok)})
    s.result["launched"] = launched
    s.result["events"] = w.events
    return s.finish(args.name or "grid")


# ---------------------------------------------------------------------------
STICK_DOWN = H.stick(0, -80)


def _pause_quit(s: Session, engine: str, champion: bool, tag: str):
    """Open the running game's pause menu and choose Quit.
    Stadium 1: START -> Continue / Quit (the stick moves), A.
    Stadium 2 free play: START -> Continue / Play a different game / Quit.
    Stadium 2 Champion: START -> Continue / Quit, then a yes/no question."""
    emu = s.emu
    emu.press(H.START, after=60)
    s.shot(tag + "_pause")
    if engine == "s1":
        emu.press(STICK_DOWN, hold=8, after=40)
    else:
        emu.press(H.D_DOWN, after=40)
        if not champion:
            emu.press(H.D_DOWN, after=40)
    s.shot(tag + "_pause_quit")
    emu.press(H.A, after=60)
    s.shot(tag + "_after_A")
    if engine == "s2" and champion:
        for i in range(3):  # the confirmation (cursor -> Yes)
            m = menu_state(emu)
            if m is not None:
                break
            if i == 0:
                emu.press(H.D_UP, after=30)
                s.shot(tag + "_confirm")
            emu.press(H.A, after=60)
            s.shot(tag + "_confirm_A%d" % i)


def _landing(s: Session, w: Watch, since: int, frames: int = 1500) -> dict:
    emu = s.emu
    for _ in range(frames // 30):
        emu.run_frames(30)
        if s.cb()["status"] in (1, 2):
            continue
        m = menu_state(emu)
        if m is not None and emu.read32(S2_STATE) == 10:
            break
    emu.run_frames(150)
    m = menu_state(emu)
    x = s.ctx()
    return {
        "screen": m and SCREENS.get(m["screen"], m["screen"]),
        "menu": m,
        "ctx": x,
        "cursor": m and m["cursor"],
        "cb": s.cb(),
        "dispatches": [ev["next"] for ev in w.events[since:] if ev["kind"] == "dispatch"],
    }


def test_quit(args) -> int:
    """Pause -> Quit inside a game: --where free|champ, --engine s1|s2 (s2 =
    a native Stadium 2 game, the reference).  Logs where the ROM lands."""
    s = Session(args)
    emu = s.emu
    s.to_top_menu()
    w = Watch(s, hash_ram=False)
    champion = args.where == "champ"
    tag = "q_%s_%s" % (args.where, args.engine)
    if not champion:
        _enter_free_play(s, 1)
        emu.run_frames(60)
        if args.engine == "s1":
            s.keys(grid_move(select_cursor(s), 12 + args.hand_slot % 9), wait=40)
        emu.press(H.A, after=10)
    else:
        s.keys("R", wait=110)  # MINIGAME MASTER is right of PLAY A MINI-GAME
        s.keys("A", wait=140)
        s.keys("D", wait=60)
        s.keys("A", wait=120)
        s.keys("D", wait=40)
        s.keys("A", wait=100)
        s.keys("A", wait=150)  # Normal
        s.keys("A", wait=120)  # 7 coins
    # until a game of the wanted engine is running (Champion: play the
    # others out)
    target = None
    for rnd in range(12):
        since = len(w.events)
        got = None
        for _i in range(400):
            emu.press(H.A, after=20)
            got = next(
                (
                    ev
                    for ev in w.events[since:]
                    if ev["kind"] == "dispatch" and 0 <= ev["next"] <= 20
                ),
                None,
            )
            if got:
                break
        if got is None:
            s.check(False, "a game was dispatched")
            return s.finish(args.name or tag)
        eng = "s1" if got["next"] >= 12 else "s2"
        s.log("round %d: game %d (%s)" % (rnd, got["next"], eng))
        if eng == args.engine:
            target = got
            break
        emu.run_frames(200)
        emu.press(H.START, after=60)
        for _ in range(750):
            s.mash(20)
            if s.cb()["status"] not in (1, 2) and menu_state(emu):
                break
    if target is None:
        s.check(False, "no %s game came up" % args.engine)
        return s.finish(args.name or tag)
    since = w.events.index(target)
    x0 = s.ctx()
    if args.engine == "s1":
        for _ in range(100):
            if s.cb()["status"] == 2:
                break
            emu.run_frames(10)
        emu.run_frames(240)
    else:
        emu.run_frames(330)
    s.shot(tag + "_instr")
    emu.press(H.START, after=300)  # past the instructions, play a bit
    s.shot(tag + "_play")
    _pause_quit(s, args.engine, champion, tag)
    land = _landing(s, w, since)
    s.shot(tag + "_landed")
    emu.run_frames(200)
    s.shot(tag + "_landed2")
    s.result.update({"game": target["next"], "ctx_before": x0, "landing": land, "events": w.events})
    s.log(
        "  landed: screen %s cursor %s ctx %s cb status %s native_result %s dispatches %s"
        % (
            land["screen"],
            land["cursor"],
            land["ctx"],
            STATUS.get(land["cb"]["status"]),
            land["cb"]["native_result"],
            land["dispatches"],
        )
    )
    if args.engine == "s1":
        ret = next((ev for ev in w.events[since:] if ev["kind"] == "guest_return"), None)
        s.check(
            ret is not None and ret["cb"]["status"] == 4,
            "Stadium 1 returned ABORTED (%s)" % (ret and STATUS.get(ret["cb"]["status"])),
        )
        s.check(any(ev["kind"] == "resumed" for ev in w.events[since:]), "Stadium 2 resumed")
    s.check(not w.last("panic"), "no switcher panic")
    if args.expect:
        s.check(
            land["screen"] == args.expect,
            "landed on the %s screen (%s)" % (args.expect, land["screen"]),
        )
    return s.finish(args.name or tag)


# ---------------------------------------------------------------------------
def test_reset(args) -> int:
    """The console's RESET button (mupen64plus soft reset: PRE-NMI, NMI half a
    second later, the PIF boots the cartridge again with RDRAM kept) at
    --phase: menu (select screen), s2game (native Stadium 2 game), s1game
    (Stadium 1 guest game), switch (inside switcher_guest_call, --delay
    frames after its entry), wtb (Stadium 1 host in Who's the best?).
    Then: the ROM must come back to the two-button menu, and (--after-s1) a
    Stadium 1 game must still make the round trip."""
    s = Session(args)
    emu = s.emu
    s.to_top_menu()
    w = Watch(s, hash_ram=False)
    ph = args.phase
    if ph == "wtb":
        s.keys("R", wait=110)  # MINIGAME MASTER is right of PLAY A MINI-GAME
        s.keys("A", wait=140)
        s.keys("A", wait=700)  # WHO'S THE BEST? -> Stadium 1 player screen
        s.keys("A", wait=120)
        s.keys("A", wait=120)
        s.keys("A", wait=300)
    else:
        _enter_free_play(s, 1)
        emu.run_frames(60)
        if ph == "s2game":
            emu.press(H.A, after=330)
            emu.press(H.START, after=300)
        elif ph in ("s1game", "switch"):
            s.keys(grid_move(select_cursor(s), 12), wait=40)
            if ph == "switch":
                hit = []
                emu.add_exec_breakpoint(
                    s.sym["switcher_guest_call_entry"], lambda e, pc: hit.append(e.frame) or True
                )
                emu.press(H.A, after=0)
                r = emu.run_frames(600)
                s.check(isinstance(r, tuple), "stopped at switcher_guest_call entry (%s)" % (r,))
                emu.clear_breakpoints()
                w = Watch(s, hash_ram=False)
                emu.run_frames(max(1, args.delay))
            else:
                emu.press(H.A, after=10)
                for _ in range(100):
                    if s.cb()["status"] == 2:
                        break
                    emu.run_frames(10)
                emu.run_frames(240)
                emu.press(H.START, after=200)
        elif ph == "after_s1":
            # a whole Stadium 1 round trip, then RESET on the select screen
            s.keys(grid_move(select_cursor(s), 12), wait=40)
            emu.press(H.A, after=10)
            for _ in range(100):
                if s.cb()["status"] == 2:
                    break
                emu.run_frames(10)
            emu.run_frames(240)
            emu.press(H.START, after=200)
            n = 0
            while n < 12000 and not (s.cb()["status"] not in (1, 2) and menu_state(emu)):
                s.mash(20)
                n += 20
            emu.run_frames(200)
            s.check(
                s.cb()["status"] == 3 and menu_state(emu) is not None,
                "Stadium 1 round trip done, menu back (cb %s)" % STATUS.get(s.cb()["status"]),
            )
    s.result["memsize_before"] = emu.read32(0x80000318)
    s.log("  osMemSize word before RESET: %08X" % s.result["memsize_before"])
    if args.fix_memsize:
        # what the proposed fix does: the real size back in osMemSize once
        # the engine has sized its heap
        emu.write(0x80000318, struct.pack(">I", s.cb()["real_mem"]))
        s.log("  --fix-memsize: osMemSize word set to %08X" % s.cb()["real_mem"])
    s.shot("reset_before_%s" % ph)
    s.result["cb_before"] = cb0 = s.cb()
    s.log(
        "  before RESET (frame %d): cb role %d status %s target %d switches %d"
        % (emu.frame, cb0["role"], STATUS.get(cb0["status"]), cb0["target"], cb0["switches"])
    )
    emu.reset(hard=False)
    states = []
    for i in range(30):
        emu.run_frames(30)
        states.append(emu.read32(S2_STATE))
        if i in (2, 8, 16):
            s.shot("reset_after_%s_%d" % (ph, i))
    s.shot("reset_after_%s_end" % ph)
    c = s.cb()
    m = menu_state(emu)
    x = s.ctx()
    s.result.update({"cb_after": c, "menu_after": m, "ctx_after": x, "states": states})
    s.log(
        "  after RESET: states %s cb role %d status %s switches %d last_error %X menu %s ctx %s"
        % (
            sorted(set(states)),
            c["role"],
            STATUS.get(c["status"]),
            c["switches"],
            c["last_error"],
            m,
            x,
        )
    )
    s.check(c["magic"] == C.MAGIC, "control block installed again (magic %08X)" % c["magic"])
    s.check(
        states[-1] == 10 and m is not None and m["screen"] == 0,
        "back on the two-button top menu (state %d, screen %s)" % (states[-1], m and m["screen"]),
    )
    s.check(
        x["mode"] & 1 == 0 and x["flow"] == 0,
        "menu on its first page, no game flow (mode %d flow %d)" % (x["mode"], x["flow"]),
    )
    s.check(not w.last("panic"), "no switcher panic")
    if args.after_s1:
        _enter_free_play(s, 1)
        emu.run_frames(90)
        s.result["games"] = []
        _s1_round(s, w, 1, select_cursor(s), 1, 0)
    s.result["events"] = w.events
    return s.finish(args.name or "reset_" + ph)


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
    s.check(
        not 1 <= st <= 19,
        "Stadium 2 never started (state word 0x%X is no game state; "
        "its .bss was never cleared)" % st,
    )
    pc = [emu.pc & 0xFFFFFFFF for _ in range(1)]
    emu.run_frames(30)
    pc.append(emu.pc & 0xFFFFFFFF)
    s.check(
        all(0x80200000 <= p < 0x80200800 for p in pc),
        "CPU stays in the screen's code (%s)" % " ".join("%08X" % p for p in pc),
    )
    return s.finish("nopak")


def test_topback(args) -> int:
    """B on the top page does nothing (stock Stadium 2 left for its main
    menu, which this ROM does not have); B on the Minigame Master page goes
    back to the top page."""
    s = Session(args)
    emu = s.emu
    s.to_top_menu()
    emu.run_frames(60)
    base = emu.read32(MENU_FRAG)
    m0, x0 = menu_state(emu), s.ctx()
    s.shot("topback_before")
    for _ in range(3):
        s.keys("B", wait=100)
    m1, x1 = menu_state(emu), s.ctx()
    s.shot("topback_after_B")
    s.result["top"] = [m0, x0, m1, x1]
    s.check(
        x1["mode"] == x0["mode"] and emu.read32(MENU_FRAG) == base,
        "B on the top page: no exit, no reload (ctx mode %d -> %d)" % (x0["mode"], x1["mode"]),
    )
    s.check(
        m1 is not None and m0 is not None and m1["screen"] == m0["screen"],
        "same menu screen after B (%s -> %s)" % (m0 and m0["screen"], m1 and m1["screen"]),
    )
    s.check(emu.read32(S2_STATE) == 10, "Stadium 2 still in its mini-game menu")
    s.keys("R", wait=110)  # MINIGAME MASTER is right of PLAY A MINI-GAME
    s.keys("A", wait=140)  # MINIGAME MASTER page
    xm = s.ctx()
    s.shot("topback_master")
    s.keys("B", wait=140)
    xb = s.ctx()
    s.shot("topback_master_B")
    s.result["master"] = [xm, xb]
    s.check(
        xm["mode"] & 1 == 1 and xb["mode"] & 1 == 0,
        "B on the Minigame Master page returns to the top page (ctx mode %d -> %d)"
        % (xm["mode"], xb["mode"]),
    )
    s.check(emu.read32(MENU_FRAG) == base, "page change without reloading the menu")
    return s.finish("topback")


QUIZ_INFO = 0x8012B3E8  # Stadium 2 QuizInfo: u16 mode (4 Quiz for All), u8 +2 difficulty 1..3


def test_quiz(args) -> int:
    """Top page -> QUIZ FOR ALL (down from PLAY A MINI-GAME) -> question set
    (--quiz-set: STADIUM 2 QUIZ default, GEN 1 QUIZ) -> two humans ->
    Ready -> difficulty (--level 0 Easy, 1 Normal, 2 Hard) -> the quiz played
    to its end by the COM players -> back on the top page with
    QUIZ FOR ALL highlighted.  Records which question file the module loaded."""
    s = Session(args)
    emu = s.emu
    s.to_top_menu()
    w = Watch(s, hash_ram=False)
    loads = []
    slot = s.s2sym.get("s2_quiz_file_read", s.s2sym.get("s2_quiz_file"))

    def on_file(e, pc):
        info = e.read(QUIZ_INFO, 16)
        base = e.read32(0x800CC630 + 0x9B * 8)  # quiz module 0x8AB
        ptr = e.read32(base + 0x11D0C) if 0x80000000 <= base < 0x80400000 else 0
        loads.append(
            {
                "frame": e.frame,
                "mode": info[0] << 8 | info[1],
                "level": info[2],
                "raw": info.hex(),
                "module_info_ptr": "0x%08X" % ptr,
                "a0": "0x%X" % e.reg("a0"),
                "a1": "0x%X" % e.reg("a1"),
            }
        )

    if slot is not None:
        emu.add_exec_breakpoint(slot, on_file)
    s.keys("D", wait=90)
    s.shot("quiz_top_highlight")
    st = menu_state(emu)
    s.check(
        st is not None and st["screen"] == 0,
        "top page shown (screen %s)" % (st or {}).get("screen"),
    )
    s.keys("A", wait=240)
    s.shot("quiz_sets")
    s.check(s.ctx()["mode"] == 6, "question-set page shown (mode %d)" % s.ctx()["mode"])
    wid = emu.read32(emu.read32(0x800CC630 + 0x6E * 8) + 0x1BA20) + 0x28
    s.check(
        emu.read32(wid + 4) == 5,
        "STADIUM 2 QUIZ highlighted by default (sel %d)" % emu.read32(wid + 4),
    )
    s.keys("B", wait=240)
    s.shot("quiz_sets_back")
    s.check(
        s.ctx()["mode"] == 3 and emu.read32(wid + 4) == 4,
        "B goes back to the top page with QUIZ FOR ALL highlighted (mode %d, sel %d)"
        % (s.ctx()["mode"], emu.read32(wid + 4)),
    )
    s.keys("A", wait=240)
    s.check(s.ctx()["mode"] == 6, "question-set page shown again (mode %d)" % s.ctx()["mode"])
    if args.quiz_set == "gen1":
        s.keys("D", wait=90)
        s.check(emu.read32(wid + 4) == 7, "GEN 1 QUIZ highlighted (sel %d)" % emu.read32(wid + 4))
    s.shot("quiz_set_pick")
    s.keys("A", wait=480)
    s.shot("quiz_players")
    s.check(s.ctx()["mode"] == 3, "mode byte 3 (Stadium 2's Quiz for All) after the press")
    bank_sym = s.s2sym.get("s2_quiz_bank")
    if bank_sym is not None:
        got = emu.read(bank_sym, 1)[0]
        s.check(got == (args.quiz_set == "gen1"), "question set stored (s2_quiz_bank %d)" % got)
    # The entry screen ignores presses while a join or the Ready plate animates:
    # press until the human mask shows both players.
    # Quiz for All needs two humans.  They never answer: the COM players do,
    # so the quiz reaches its end without the driver knowing the answers.
    for port in (0, 1):
        for _ in range(10):
            if s.ctx()["mask"] & (1 << port):
                break
            emu.press(H.A, port=port, hold=6, after=150)
    s.check(s.ctx()["mask"] & 3 == 3, "two humans joined (mask %d)" % s.ctx()["mask"])
    emu.run_frames(120)
    emu.press(H.D_DOWN, hold=6, after=150)
    s.shot("quiz_ready")
    emu.press(H.A, hold=6, after=300)
    s.shot("quiz_difficulty")
    # Hard / Normal / Easy, cursor on Normal
    lvl = min(args.level, 2)
    if lvl != 1:
        emu.press(H.D_DOWN if lvl == 0 else H.D_UP, hold=6, after=150)
    s.shot("quiz_difficulty_pick")
    emu.press(H.A, hold=6, after=300)
    s.shot("quiz_start")
    frame0 = emu.frame
    shots = 0
    back = False

    def at_top():
        st = menu_state(emu)
        return st is not None and st["screen"] == 0 and emu.frame - frame0 > 600

    # Random C-button answers (a wrong one costs that player a turn) until
    # someone wins or --max-frames; then START on 1P's pad quits the quiz.
    while emu.frame - frame0 < args.max_frames:
        for p in (0, 1):
            emu.set_keys(p, s.rnd.choice([H.C_UP, H.C_DOWN, H.C_LEFT, H.C_RIGHT, H.A, 0]))
        emu.run_frames(4)
        for p in (0, 1):
            emu.set_keys(p, 0)
        emu.run_frames(26)
        if (emu.frame - frame0) // 600 > shots:
            shots += 1
            if shots <= 12:
                s.shot("quiz_play_%02d" % shots)
        if at_top():
            back = True
            break
    quit_used = False
    if not back:
        quit_used = True
        # That's it! / Play again / Change level / Quit (cursor on Play again).
        # START is ignored while a question's text or a penalty animates: retry.
        for attempt in range(5):
            emu.press(H.START, hold=6, after=120)
            emu.press(H.D_DOWN, hold=6, after=30)
            emu.press(H.D_DOWN, hold=6, after=30)
            s.shot("quiz_quit_%d" % attempt)
            emu.press(H.A, hold=6, after=300)
            for _ in range(6):
                if at_top():
                    back = True
                    break
                emu.press(H.B, hold=6, after=200)
            if back:
                break
    s.result["quit_with_start"] = quit_used
    emu.run_frames(120)
    s.shot("quiz_back")
    s.result["file_loads"] = loads
    s.check(bool(loads), "the quiz module loaded its question file (%s)" % loads)
    if loads:
        s.check(loads[0]["mode"] == 4, "QuizInfo mode 4 (Quiz for All)")
        s.check(loads[0]["level"] == lvl + 1, "QuizInfo difficulty %d" % (lvl + 1))
        gen1 = s.s2sym.get("s2_quiz_gen1_rom")
        gen1_rom = emu.read32(gen1) if gen1 is not None else 0
        want = gen1_rom if args.quiz_set == "gen1" and gen1_rom else 0x47D310
        s.check(
            int(loads[0]["a0"], 16) == want,
            "question file read from 0x%X (%s set)" % (want, args.quiz_set),
        )
    s.check(
        back,
        "back on the top menu after the quiz (%d frames%s)"
        % (emu.frame - frame0, ", quit with START" if quit_used else ""),
    )
    s.check(s.ctx()["mode"] == 3, "QUIZ FOR ALL still remembered (mode %d)" % s.ctx()["mode"])
    s.check(not [e for e in w.events if e["kind"] == "panic"], "no switcher panic")
    return s.finish("quiz")


TESTS = {
    "boot": test_boot,
    "free": test_free,
    "champion": test_champion,
    "wtb": test_wtb,
    "wtb_play": test_wtb_play,
    "wtb_match": test_wtb_match,
    "champ_full": test_champ_full,
    "reset": test_reset,
    "quit": test_quit,
    "nopak": test_nopak,
    "grid": test_grid,
    "topback": test_topback,
    "quiz": test_quiz,
}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--rom", required=True)
    ap.add_argument("--manifest", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--emu-dir", default=None)
    ap.add_argument("--level", type=int, default=1, choices=range(4))
    ap.add_argument("--s2", type=int, default=0, help="free: cursor moves right before A")
    ap.add_argument("--s1", help="free: Stadium 1 games 0..8 (ids 12..20), comma separated")
    ap.add_argument("--rounds", type=int, default=3)
    ap.add_argument("--ids", help="grid: launcher ids to launch, comma separated (default all 21)")
    ap.add_argument("--max-frames", type=int, default=60000)
    ap.add_argument("--quiz-set", choices=("s2", "gen1"), default="s2")
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--name", help="name of the log/json/sheet files")
    ap.add_argument("--no-state", action="store_true", help="do not use a cached savestate")
    ap.add_argument("--verbose", action="store_true")
    ap.add_argument(
        "--audio",
        action="store_true",
        help="capture what is played to NAME.wav, "
        "per-frame RMS to NAME_audio.tsv and every sound/song request of both "
        "engines to NAME_calls.tsv (tools/audio_trace.py)",
    )
    ap.add_argument(
        "--keep-going",
        action="store_true",
        help="wtb_play: do not stop after the first Stadium 2 game",
    )
    ap.add_argument(
        "--picks", help="wtb_match: forced picks, e.g. s2:10,s1:7 (debug-trigger builds)"
    )
    ap.add_argument("--quit-after", type=int, default=0, help="wtb_match: Quit after game N")
    ap.add_argument(
        "--s1-only", action="store_true", help="wtb_match: no L/R/Z in the mashed input"
    )
    ap.add_argument(
        "--hand",
        help="wtb_match: games human pickers pick by presses, in order, "
        "e.g. s1:3,s2:7 (then random positions)",
    )
    ap.add_argument(
        "--rng-wait",
        type=int,
        default=0,
        help="wtb_match: frames on the top menu "
        "before the mode starts (varies the session's random numbers)",
    )
    ap.add_argument(
        "--target", type=int, help="champ_full: coin target 5..9; wtb_match: win target (default 3)"
    )
    ap.add_argument(
        "--humans", help="champ_full / wtb_match: human ports, comma separated (default 0)"
    )
    ap.add_argument(
        "--hand-s1",
        action="store_true",
        help="champ_full: a human hand pick takes a Stadium 1 game",
    )
    ap.add_argument(
        "--hand-slot", type=int, default=4, help="champ_full/quit: Stadium 1 game 0..8 to pick"
    )
    ap.add_argument(
        "--phase",
        default="menu",
        choices=["menu", "s2game", "s1game", "switch", "wtb", "after_s1"],
        help="reset: when RESET is pressed",
    )
    ap.add_argument("--delay", type=int, default=5, help="reset --phase switch: frames after entry")
    ap.add_argument("--after-s1", action="store_true", help="reset: then a Stadium 1 round trip")
    ap.add_argument("--where", default="free", choices=["free", "champ"], help="quit: mode")
    ap.add_argument("--engine", default="s1", choices=["s1", "s2"], help="quit: whose game")
    ap.add_argument(
        "--expect", help="quit: screen name the ROM must land on (top, select, players...)"
    )
    ap.add_argument("--states", action="store_true", help="champ_full: savestate per round")
    ap.add_argument(
        "--force-tie",
        action="store_true",
        help="champ_full: make the first Stadium 1 game a tie (1P and port 2) to reach the quiz",
    )
    ap.add_argument(
        "--fix-memsize",
        action="store_true",
        help="reset: put the real RAM size in osMemSize before RESET (proposed fix)",
    )
    ap.add_argument(
        "--orig",
        action="store_true",
        help="champ_full / wtb_match: --rom is the unmodified "
        "Stadium 2 / Stadium 1 (reference run; --manifest still names a built ROM's manifest)",
    )
    ap.add_argument(
        "--film",
        type=int,
        default=0,
        metavar="N",
        help="screenshots every --film-every frames for N frames from power-on and "
        "from every engine boot or resume by the switcher, with contact sheets and "
        "boot timing (TEST.json 'films')",
    )
    ap.add_argument("--film-every", type=int, default=10, metavar="K")
    ap.add_argument("test", choices=sorted(TESTS))
    args = ap.parse_args()
    return TESTS[args.test](args)


if __name__ == "__main__":
    sys.exit(main())
