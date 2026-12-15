#!/usr/bin/env python3
"""Emulator checks for the rare Scizor in Clear Cut Challenge.

    python3 tools/scizor_tests.py --rom OUT.z64 --manifest OUT.json --out DIR \
            [--emu-dir EMU] [--pictures]

OUT.z64 is a --debug-trigger or release build with its --manifest.  Every
check forces its state (the payload's s2_rare_force[2] and s2_rare_odds[2]
bytes) from a savestate on the select screen instead of waiting for luck:

  slots     forced masks 0, 1, 2, 4, 8, 15: the game loads its Scizor model
            (0xB3) for exactly those players and Scyther or Pinsir for the rest
  odds      odds 1 (always) gives four Scizor; odds 0 gives none
  round     a full round with four Scizor reaches its result; back on the
            select screen the next round has none (one round only)
  memory    the main pool's free space with four Scizor

Prints one JSON line; exit status 0 when every check passed.  DIR must be
outside the repository.  Original code for this project.
"""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import e2e_tests as E  # noqa: E402

H = E.H
CLEAR_CUT = 2
MODEL_LOAD = 0x8004DDF4  # load a mini-game model by id (a0)
MODELS = {0x37: "pinsir", 0x7A: "scyther", 0xB3: "scizor"}
POOL_FREE = 0x800CCDCC  # main pool: bytes available + 0x10
SPECIES_SCIZOR = 212
RARE_SCIZOR = 2  # S2_RARE_SCIZOR (s2.h): index into s2_rare_force


def species(emu) -> list[int]:
    return [emu.read8(emu.read32(E.CTX + 8 + 0x6C0 * i) + 4) for i in range(4)]


class Run:
    def __init__(self, args):
        args.name = args.test = "scizor"
        args.no_state = False
        args.level = 1
        self.s = E.Session(args)
        self.emu = self.s.emu
        self.sym = self.s.s2sym
        self.loads: list[int] = []
        self.state = self.s.out / ("scizor_select_%s.st" % self.s.manifest["sha1"][:12])
        self.watch = None

    def _on_load(self, e, pc):
        a0 = e.reg("a0") & 0xFFFFFFFF
        if a0 in MODELS:
            self.loads.append(a0)
        return False

    def select(self):
        """The free-play select screen with the cursor on Clear Cut Challenge."""
        s, emu = self.s, self.emu
        if self.state.exists():
            emu.load_state(str(self.state))
            emu.run_frames(5)
        else:
            s.to_top_menu()
            E._enter_free_play(s, 1)
            emu.run_frames(90)
            E.grid_walk(s, CLEAR_CUT, lambda: E.select_cursor(s))
            emu.save_state(str(self.state))
        s.check(E.select_cursor(s) == CLEAR_CUT, "cursor on Clear Cut Challenge")
        if self.watch is None:
            # breakpoints set before the first frame has run do not fire
            self.watch = E.Watch(s)
            emu.add_exec_breakpoint(MODEL_LOAD, self._on_load)

    def start(self, force: int, odds: int) -> dict:
        """Pick the game with the given forced mask and odds; stop on its
        instruction screen."""
        emu = self.emu
        emu.write8(self.sym["s2_rare_force"] + RARE_SCIZOR, force)
        emu.write8(self.sym["s2_rare_odds"] + RARE_SCIZOR, odds)
        del self.loads[:]
        emu.press(H.A, after=10)
        emu.run_frames(300)
        return {
            "models": [MODELS[m] for m in self.loads],
            "species": species(emu),
            "last": emu.read8(self.sym["s2_scizor_last"]),
            "force_after": emu.read8(self.sym["s2_rare_force"] + RARE_SCIZOR),
        }

    def expect(self, got: dict, mask: int, what: str):
        want = [mask >> i & 1 for i in range(4)]
        s = self.s
        s.check(
            [m == "scizor" for m in got["models"]] == [bool(x) for x in want],
            "%s: models %s" % (what, got["models"]),
        )
        s.check(
            [sp == SPECIES_SCIZOR for sp in got["species"]] == [bool(x) for x in want],
            "%s: species %s" % (what, got["species"]),
        )
        s.check(got["last"] == mask, "%s: s2_scizor_last %d" % (what, got["last"]))
        s.check(got["force_after"] == 0, "%s: forced mask cleared" % what)

    def finish_round(self, tag: str, pictures: bool) -> bool:
        """START, nobody cuts, wait for the result, then "Play a different game"."""
        s, emu, w = self.s, self.emu, self.watch
        since = len(w.events)
        emu.press(H.START, after=60)
        n = 0
        while not any(ev["kind"] == "capture" for ev in w.events[since:]) and n < 9000:
            emu.run_frames(60)
            n += 60
            if pictures and n % 600 == 0:
                s.shot("%s_play%02d" % (tag, n // 600))
        if not s.check(n < 9000, "%s: result after %d frames" % (tag, n)):
            return False
        for _ in range(40):
            emu.run_frames(60)
            if E._end_menu_up(s):
                break
            emu.press(H.A, after=10)
        since = len(w.events)
        emu.press(H.D_DOWN, after=40)
        emu.press(H.A, after=30)
        ok = s.check(E._wait_select(s, w, since), "%s: back on the select screen" % tag)
        emu.run_frames(150)
        return ok


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--rom", required=True)
    ap.add_argument("--manifest", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--emu-dir", default=None)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--pictures", action="store_true", help="screenshots of the played round")
    args = ap.parse_args()
    r = Run(args)
    s = r.s
    for mask in (0, 1, 2, 4, 8, 15):
        r.select()
        got = r.start(mask, 0)
        r.expect(got, mask, "forced mask %d" % mask)
        if args.pictures:
            s.shot("scizor_mask%02d_instructions" % mask)
    r.select()
    r.expect(r.start(0, 1), 15, "odds 1")
    s.result["free_four_scizor"] = r.emu.read32(POOL_FREE) - 0x10
    s.check(s.result["free_four_scizor"] > 0x40000, "over 256 KB free with four Scizor")
    # one round only: play it, come back, start again with nothing forced
    r.emu.write8(r.sym["s2_rare_odds"] + RARE_SCIZOR, 0)
    if r.finish_round("scizor_round", args.pictures):
        s.check(E.select_cursor(s) == CLEAR_CUT, "cursor still on Clear Cut Challenge")
        r.expect(r.start(0, 0), 0, "next round")
        s.result["free_no_scizor"] = r.emu.read32(POOL_FREE) - 0x10
    s.result["failures"] = s.failures
    print(json.dumps({k: s.result[k] for k in s.result if k.startswith(("free", "fail"))}))
    return 1 if s.failures else 0


if __name__ == "__main__":
    sys.exit(main())
