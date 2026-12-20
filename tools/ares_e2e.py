#!/usr/bin/env python3
"""The release ROM on ares (second emulator, instruction cache emulated),
driven by button presses from power-on.

ares runs headless through `aresh` (tools/aresh/aresh.cpp, built by
tools/build_ares.sh): a line protocol on stdin (run / keys / read / pc /
reset).  ares is built without Vulkan, so the RDP draws no pixels: every check
here reads RAM (control block, Stadium 2 context, menu object, Stadium 1's
Kids Club variables), none looks at pictures.

    python3 tools/ares_e2e.py --aresh BUILD/aresh/aresh --rom OUT/rel.z64 TEST

TEST:
    boot      power-on -> Stadium 2 mini-game menu, switcher installed, 8 MB
    s1_round  PLAY A MINI-GAME, Normal, a Stadium 1 game on the one select
              screen: Stadium 2 parks, Stadium 1 cold-boots into it (Kids Club
              difficulty = level, Very Hard -> Hard), DONE, Stadium 2 resumes on the select screen
    reset     the console's RESET during menu / guest game: back to the menu
"""

from __future__ import annotations

import argparse
import contextlib
import random
import struct
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "tools"))

import e2e_tests as E  # noqa: E402  (constants, navigation tables)
import harness as H  # noqa: E402  (button bits only)

from builder import control_block as C  # noqa: E402


class Ares:
    def __init__(self, aresh: str, rom: str, interpreter: bool = False):
        cmd = [aresh, rom] + (["--interpreter"] if interpreter else [])
        self.p = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            bufsize=1,
        )
        hello = self.p.stdout.readline()
        while hello and not hello.startswith(("ok", "err")):
            hello = self.p.stdout.readline()
        if not hello.startswith("ok ready"):
            raise RuntimeError("aresh did not start: %r" % hello)
        self.frame = 0
        self.keys_now = [0, 0, 0, 0]
        self.messages: list[str] = []

    def cmd(self, line: str) -> str:
        self.p.stdin.write(line + "\n")
        self.p.stdin.flush()
        r = self.p.stdout.readline().strip()
        while r and not r.startswith(("ok", "err")):  # ares' own messages
            self.messages.append(r)
            r = self.p.stdout.readline().strip()
        if not r.startswith("ok"):
            raise RuntimeError("aresh: %r -> %r" % (line, r))
        return r[3:]

    def run_frames(self, n: int):
        self.frame = int(self.cmd("run %d" % n))

    def set_keys(self, port: int, v: int):
        if self.keys_now[port] != v:
            self.cmd("keys %d %x" % (port, v & 0xFFFFFFFF))
            self.keys_now[port] = v

    def press(self, buttons: int, port: int = 0, hold: int = 4, after: int = 10):
        self.set_keys(port, buttons)
        self.run_frames(hold)
        self.set_keys(port, 0)
        if after:
            self.run_frames(after)

    def read(self, addr: int, n: int) -> bytes:
        return bytes.fromhex(self.cmd("read %x %x" % (addr & 0x7FFFFF, n)))

    def read32(self, addr: int) -> int:
        return struct.unpack(">I", self.read(addr, 4))[0]

    def read8(self, addr: int) -> int:
        return self.read(addr, 1)[0]

    @property
    def pc(self) -> int:
        return int(self.cmd("pc"), 16)

    def write(self, addr: int, data: bytes):
        self.cmd("write %x %s" % (addr & 0x7FFFFF, data.hex()))

    def reset(self):
        self.cmd("reset")

    def close(self):
        with contextlib.suppress(Exception):
            self.cmd("quit")
        self.p.wait(10)


class T:
    """Minimal session: logging and checks (no breakpoints on ares)."""

    def __init__(self, args):
        self.args = args
        self.emu = Ares(args.aresh, args.rom, args.interpreter)
        self.failures: list[str] = []
        self.rnd = random.Random(args.seed)

    def log(self, *a):
        print(" ".join(str(x) for x in a), flush=True)

    def check(self, ok, what):
        self.log("  %s  %s" % ("ok  " if ok else "FAIL", what))
        if not ok:
            self.failures.append(what)
        return bool(ok)

    def cb(self) -> dict:
        d = self.emu.read(E.CB, C.SIZE)

        def u32(o):
            return struct.unpack_from(">I", d, o)[0]

        return dict(
            magic=u32(0),
            role=u32(C.CB_ROLE),
            host=d[C.CB_HOST_ENGINE],
            target=d[C.CB_TARGET_ENGINE],
            native=d[C.CB_NATIVE_ID],
            game=d[0x36],
            diff=d[C.CB_DIFFICULTY],
            mode=d[0x3E],
            status=u32(C.CB_STATUS),
            switches=u32(C.CB_SWITCH_COUNT),
            last_error=u32(C.CB_LAST_ERROR),
            winner=list(d[C.CB_WINNER : C.CB_WINNER + 4]),
            real_mem=u32(0x2C),
        )

    def ctx(self) -> dict:
        b = self.emu.read(E.CTX + 0x2180, 8)
        return {
            "mode": b[0],
            "level": struct.unpack_from(">b", b, 1)[0],
            "game": b[3],
            "flow": struct.unpack_from(">i", b, 4)[0],
        }

    def calls(self) -> int:
        return self.emu.read32(E.ST + C.ST_CALLS)

    def keys(self, seq: str, wait: int = 90):
        for ch in seq:
            if ch == ".":
                self.emu.run_frames(wait)
            else:
                self.emu.press(E.KEYS[ch], after=wait)

    def mash(self, frames: int):
        choices = [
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
        for _ in range(frames // 5):
            self.emu.set_keys(
                0,
                self.rnd.choice(choices)
                | H.stick(self.rnd.choice([-70, 0, 70]), self.rnd.choice([-70, 0, 70])),
            )
            self.emu.run_frames(3)
            self.emu.set_keys(0, 0)
            self.emu.run_frames(2)

    def finish(self, name) -> int:
        self.emu.close()
        print(
            "%s: %s" % (name, "PASS" if not self.failures else "FAIL: " + "; ".join(self.failures))
        )
        return 1 if self.failures else 0


def boot(t: T) -> None:
    states = []
    for _ in range(14):
        t.emu.run_frames(30)
        states.append(t.emu.read32(E.S2_STATE))
    c = t.cb()
    t.check(c["magic"] == C.MAGIC, "control block installed (magic %08X)" % c["magic"])
    t.check(c["real_mem"] == 0x800000, "switcher saw 8 MB (0x%X)" % c["real_mem"])
    t.check(
        states[-1] == 10 and 1 not in states,
        "Stadium 2 in its mini-game state by frame %d, no title (states %s)"
        % (t.emu.frame, sorted(set(states))),
    )


def menu(t: T):
    """Menu object: screen id and the free-play select widget (cursor)."""
    base = t.emu.read32(E.MENU_FRAG)
    if not 0x80000000 <= base < 0x80400000:
        return None
    obj = t.emu.read32(base + 0x1BA20)
    if not 0x80000000 <= obj < 0x80400000:
        return None
    return {"screen": t.emu.read32(obj + 0x24), "cursor": t.emu.read32(obj + 1844 + 8)}


def test_boot(args) -> int:
    t = T(args)
    boot(t)
    t.keys("D", wait=110)
    t.keys("A", wait=140)
    t.check(
        t.ctx()["mode"] & 1 == 1,
        "MINIGAME MASTER opened the second page (ctx mode %d)" % t.ctx()["mode"],
    )
    t.keys("B", wait=140)
    t.check(t.ctx()["mode"] & 1 == 0, "B back to the first page")
    return t.finish("ares boot")


def to_select(t: T, level: int):
    t.keys("A", wait=110)  # PLAY A MINI-GAME
    t.keys("D", wait=40)
    t.keys("A", wait=100)  # Ready -> COM level (cursor on Normal)
    moves = (3 - level) - 2
    t.keys(("D" if moves > 0 else "U") * abs(moves), wait=40)
    t.keys("A", wait=150)
    t.emu.run_frames(90)


def s1_round(t: T, slot: int, level: int) -> bool:
    m = menu(t)
    t.check(m is not None and m["screen"] == 4, "on the select screen (%s)" % m)
    t.keys(E.grid_move(m["cursor"], 12 + slot), wait=40)
    t.emu.run_frames(30)
    calls0, sw0 = t.calls(), t.cb()["switches"]
    t.emu.press(H.A, after=10)
    seen = {}
    for _ in range(300):  # until Stadium 1 runs the game
        c = t.cb()
        if c["status"] == 1 and "requested" not in seen:
            seen["requested"] = t.emu.frame
            seen["request"] = c
        if c["status"] == 2 and c["target"] == 1:
            seen["running"] = t.emu.frame
            break
        t.emu.run_frames(5)
    req = seen.get("request") or t.cb()
    t.log("  request at frame %s: %s" % (seen.get("requested"), req))
    if not t.check(
        "running" in seen,
        "Stadium 1 guest running (status RUNNING, target 1) at frame %s" % seen.get("running"),
    ):
        t.log("  cb %s pc %08X" % (t.cb(), t.emu.pc))
        return False
    want = min(level, 2)  # Very Hard plays a Stadium 1 game at Stadium 1's Hard
    t.check(
        req["target"] == 1 and req["native"] == E.S1_CASES[slot] and req["diff"] == want,
        "request: Stadium 1 case %d difficulty %d (got %d, %d)"
        % (E.S1_CASES[slot], want, req["native"], req["diff"]),
    )
    t.emu.run_frames(240)
    k = t.emu.read32(E.G_FRAGMENTS_S1 + E.F2_S1 * 8)
    diff = (
        struct.unpack(">h", t.emu.read(k + E.K_DIFFICULTY, 2))[0]
        if 0x80000000 <= k < 0x80400000
        else None
    )
    t.check(diff == want, "Stadium 1 Kids Club difficulty %s (want %d)" % (diff, want))
    t.emu.press(H.START, after=60)
    done = None
    for _i in range(12000 // 40):
        t.mash(40)
        c = t.cb()
        if c["status"] in (3, 4, 0x80) and t.calls() != calls0:
            done = c
            break
        if c["last_error"]:
            break
    c = done or t.cb()
    t.check(
        done is not None and c["status"] == 3,
        "%s finished: status %s, winner %s (frame %d)"
        % (E.S1_NAMES[slot], E.STATUS.get(c["status"], c["status"]), c["winner"], t.emu.frame),
    )
    t.check(c["last_error"] == 0, "no switcher error (last_error 0x%X)" % c["last_error"])
    back = None
    for _ in range(200):
        t.emu.run_frames(10)
        m = menu(t)
        if t.emu.read32(E.S2_STATE) == 10 and m and m["screen"] == 4:
            back = t.emu.frame
            break
    t.check(back is not None, "Stadium 2 resumed onto its select screen (frame %s)" % back)
    t.emu.run_frames(120)
    x = t.ctx()
    t.check(x["game"] == 12 + slot, "ctx game id %d (Stadium 1 id %d)" % (x["game"], 12 + slot))
    t.log("  switches %d -> %d" % (sw0, t.cb()["switches"]))
    return True


def test_s1_round(args) -> int:
    t = T(args)
    boot(t)
    to_select(t, args.level)
    slots = [int(x) for x in args.s1.split(",")]
    for slot in slots:
        t.log("Stadium 1 game %s (id %d), level %d" % (E.S1_NAMES[slot], 12 + slot, args.level))
        if not s1_round(t, slot, args.level):
            break
    return t.finish("ares s1_round")


def test_reset(args) -> int:
    """RESET (soft reset, NMI) on the menu and during a Stadium 1 guest game."""
    t = T(args)
    boot(t)
    t.emu.reset()
    t.emu.run_frames(600)
    t.check(
        t.emu.read32(E.S2_STATE) == 10 and t.cb()["magic"] == C.MAGIC,
        "RESET on the menu: back in the mini-game menu (state %d)" % t.emu.read32(E.S2_STATE),
    )
    to_select(t, 1)
    m = menu(t)
    t.keys(E.grid_move(m["cursor"], 12), wait=40)
    t.emu.press(H.A, after=10)
    for _ in range(300):
        if t.cb()["status"] == 2:
            break
        t.emu.run_frames(5)
    t.emu.run_frames(400)
    t.log("  guest running: cb %s, osMemSize %08X" % (t.cb(), t.emu.read32(0x80000318)))
    if t.args.fix_memsize:
        t.emu.write(0x80000318, struct.pack(">I", t.cb()["real_mem"]))
        t.log("  --fix-memsize: osMemSize %08X" % t.emu.read32(0x80000318))
    t.emu.reset()
    states = []
    for _ in range(40):
        t.emu.run_frames(30)
        states.append(t.emu.read32(E.S2_STATE))
    t.log(
        "  after RESET: states %s pc %08X osMemSize %08X cb %s"
        % (states, t.emu.pc, t.emu.read32(0x80000318), t.cb())
    )
    t.check(
        states[-1] == 10,
        "RESET in the guest game: Stadium 2 mini-game menu again (state %d)" % states[-1],
    )
    return t.finish("ares reset")


TESTS = {"boot": test_boot, "s1_round": test_s1_round, "reset": test_reset}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--aresh", required=True)
    ap.add_argument("--rom", required=True)
    ap.add_argument("--level", type=int, default=1)
    ap.add_argument("--s1", default="0")
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--interpreter", action="store_true")
    ap.add_argument(
        "--fix-memsize",
        action="store_true",
        help="reset: real RAM size in osMemSize before RESET (proposed fix)",
    )
    ap.add_argument("test", choices=sorted(TESTS))
    a = ap.parse_args()
    return TESTS[a.test](a)


if __name__ == "__main__":
    sys.exit(main())
