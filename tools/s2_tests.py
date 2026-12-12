#!/usr/bin/env python3
"""Emulator tests for the Stadium 2 payload (guest and host roles).

    python3 tools/s2_tests.py guest STADIUM2_ROM OUTDIR --game 5 --ports HCCC [--mode 1] [--diff 1]
    python3 tools/s2_tests.py guest-matrix STADIUM2_ROM OUTDIR [--games 0,1,..] [--jobs 2]
    python3 tools/s2_tests.py host STADIUM2_ROM OUTDIR --mode free|champion --foreign 12..20
                              [--call fake --winners 0100 --status 3 | --call native --native-game 8]
    python3 tools/s2_tests.py wtb STADIUM2_ROM OUTDIR [--no-switcher]

Each test builds a scratch ROM with tools/s2_testrom.py (never inside the
repository), runs it in the harness (emu dir: $M64P_EMU_DIR or ./emu) and
prints one JSON line.  Screenshots go to OUTDIR; they contain game graphics,
so OUTDIR must stay outside the repository.

Host tests drive the real menus from power-on (Play a Mini-Game or Mini-Game
Champion, one human, COM level Normal).  Until the select screen can show
Stadium 1 games, the test rewrites the id the menu returned (and ctx+0x2183,
which the menu sets to the same value) to the requested foreign id at the
launcher's dispatch.  The stand-in switcher then returns the configured
result, or plays a native Stadium 2 game in place of the Stadium 1 game.

A guest test passes when the stand-in switcher's guest-return entry is
reached, the control block says DONE and its winner flags equal the flags the
game handed to the shared library's result function.
"""
from __future__ import annotations

import argparse
import json
import os
import random
import struct
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "tools"))

import s2_testrom  # noqa: E402

CB = 0x807FE000
CTX = 0x801291E0
GUEST_RETURN = 0x807F0010
GAMES = ["Gutsy Golbat", "Topsy-Turvy", "Clear Cut Challenge", "Furret's Frolic",
         "Barrier Ball", "Pichu's Power Plant", "Rampage Rollout", "Streaming Stampede",
         "Tumbling Togepi", "Delibird's Delivery", "Egg Emergency", "Eager Eevee"]


def emu_dir() -> str:
    return os.environ.get("M64P_EMU_DIR", str(REPO / "emu"))


def read_cb(emu) -> dict:
    b = emu.read(CB, 0x80)
    return {"role": struct.unpack_from(">I", b, 0x30)[0], "native_id": b[0x37],
            "port": list(b[0x38:0x3C]), "difficulty": b[0x3C], "mode": b[0x3E],
            "status": struct.unpack_from(">I", b, 0x4C)[0],
            "placing": list(b[0x50:0x54]), "native_result": struct.unpack_from(">i", b, 0x64)[0],
            "winner": list(b[0x70:0x74])}


def read_ctx(emu) -> dict:
    b = emu.read(CTX + 0x2180, 0x88)
    return {"mode": b[0], "level": struct.unpack_from(">b", b, 1)[0], "mask": b[2],
            "game": struct.unpack_from(">b", b, 3)[0],
            "flow": struct.unpack_from(">i", b, 4)[0],
            "target": struct.unpack_from(">i", b, 8)[0], "dice": list(b[0xC:0x10]),
            "coins": [struct.unpack_from(">i", b, 0x10 + 0x18 * i)[0] for i in range(4)],
            "pending": [struct.unpack_from(">i", b, 0x18 + 0x18 * i)[0] for i in range(4)],
            "wins": [struct.unpack_from(">i", b, 0x20 + 0x18 * i)[0] for i in range(4)],
            "flags": [b[0x26 + 0x18 * i] for i in range(4)]}


class Masher:
    """Random but repeatable controller input for the human ports."""

    def __init__(self, emu, ports, seed):
        import harness as H
        self.emu, self.ports, self.rnd, self.H = emu, ports, random.Random(seed), H
        self.buttons = [H.A, H.B, H.A | H.B, 0, H.A, H.Z, H.D_UP, H.D_DOWN, H.D_LEFT,
                        H.D_RIGHT, H.A | H.D_UP, H.C_LEFT, H.C_RIGHT, H.R, H.A, H.B]

    def run(self, frames):
        """Mash for `frames` frames; returns early with the stop reason."""
        done = 0
        while done < frames:
            for p in self.ports:
                key = self.rnd.choice(self.buttons) | self.H.stick(
                    self.rnd.choice([-70, 0, 70]), self.rnd.choice([-70, 0, 70]))
                self.emu.set_keys(p, key)
            r = self.emu.cont(3)
            if r != "frames":
                return r
            for p in self.ports:
                self.emu.set_keys(p, 0)
            r = self.emu.cont(2)
            if r != "frames":
                return r
            done += 5
        return "frames"


def run_guest(rom_src: str, outdir: str, game: int, ports: str, mode: int = 1,
              diff: int = 1, max_frames: int = 20000, shots: bool = True) -> dict:
    import harness as H
    out = Path(outdir)
    out.mkdir(parents=True, exist_ok=True)
    tag = "g%02d_%s_m%d_d%d" % (game, ports, mode, diff)
    rom_path = out / (tag + ".z64")
    info = s2_testrom.build(rom_src, str(rom_path), s2_testrom.standin_config(
        guest=game, ports=ports, diff=diff, mode=mode))
    sym = info["symbols"]
    humans = [i for i, c in enumerate(ports.upper()) if c == "H"]
    res = {"test": "guest", "game": game, "name": GAMES[game], "ports": ports, "mode": mode,
           "diff": diff}
    with H.Emulator(str(rom_path), emu_dir=emu_dir()) as emu:
        caps = []

        def on_capture(e, pc):
            if not e.read32(e.reg("a0") + 56) & 1:
                caps.append({"frame": e.frame, "won": [int(e.reg("a1") != 0), int(e.reg("a2") != 0),
                             int(e.reg("a3") != 0), int(e.read32(e.reg("sp") + 16) != 0)],
                             "flags_before": read_ctx(e)["flags"]})

        emu.add_exec_breakpoint(sym["s2_capture_result"], on_capture)
        emu.add_exec_breakpoint(GUEST_RETURN, lambda e, pc: True)
        r = emu.cont(330)
        res["ctx_at_instructions"] = read_ctx(emu)
        res["role"] = emu.read8(sym["s2_role"])
        if shots:
            emu.screenshot(str(out / (tag + "_a_instr.png")))
        emu.press(H.START, port=humans[0] if humans else 0, hold=4, after=30)
        mash = Masher(emu, humans, game * 16 + len(humans))
        n = 0
        shot_cap = False
        while r == "frames" and emu.frame < max_frames:
            r = mash.run(60)
            n += 1
            if shots and r == "frames" and (n % 10 == 3):
                emu.screenshot(str(out / (tag + "_b%02d.png" % (n // 10))))
            if shots and caps and not shot_cap and emu.frame > caps[0]["frame"] + 100:
                emu.screenshot(str(out / (tag + "_c_result.png")))
                shot_cap = True
        res["end"] = "guest_return" if r != "frames" else "timeout"
        res["frames"] = emu.frame
        res["capture"] = caps
        res["cb"] = read_cb(emu)
        res["ctx_flags_end"] = read_ctx(emu)["flags"]
        res["memsize_cache"] = emu.read32(0x800871F4)
    cb = res["cb"]
    res["pass"] = bool(res["end"] == "guest_return" and cb["status"] == 3 and cb["role"] == 2
                       and len(caps) == 1 and cb["winner"] == caps[0]["won"])
    rom_path.unlink(missing_ok=True)
    return res


# --- host role ---------------------------------------------------------------
DISPATCH = 0x8007299C          # launcher loop: `next` is about to be dispatched
AFTER_GAME = 0x8007300C        # launcher loop: a case has finished
GUEST_CALL = 0x807F0008
NAV_FREE = "A:110,SD:30,A:90,A:90,N:60"
NAV_CHAMPION = ("SD:30,A:110,SD:30,A:90,N:30,A:100,N:60,A:100,N:60,A:100,N:60,A:100,"
                "N:90,N:90,A:100,N:90,N:130")


def navigate(emu, seq):
    """seq: tokens BUTTON[:frames_after]; SD/SU = stick down/up (menus want the stick)."""
    import harness as H
    keys = {"A": H.A, "B": H.B, "START": H.START, "N": 0, "SD": H.stick(0, -70),
            "SU": H.stick(0, 70), "SL": H.stick(-70, 0), "SR": H.stick(70, 0)}
    for tok in seq.split(","):
        name, _, after = tok.partition(":")
        emu.press(keys[name], hold=12 if name[0] == "S" and name != "START" else 4,
                  after=int(after or 40))


def run_host(rom_src: str, outdir: str, mode: str, foreign: int, call: str = "fake",
             winners: str = "0100", status: int = 3, native_game: int = 8,
             max_frames: int = 16000, shots: bool = True, set_ctx_game: bool = True) -> dict:
    import harness as H
    out = Path(outdir)
    out.mkdir(parents=True, exist_ok=True)
    tag = "h_%s_%d_%s_%s_%d" % (mode, foreign, call, winners if call == "fake" else native_game,
                                status)
    rom_path = out / (tag + ".z64")
    info = s2_testrom.build(rom_src, str(rom_path), s2_testrom.standin_config(
        call=call, status=status, winners=winners, native_game=native_game))
    sym, ssym = info["symbols"], info["standin_symbols"]
    champion = mode == "champion"
    res = {"test": "host", "mode": mode, "foreign": foreign, "call": call, "status": status,
           "winners_cfg": winners if call == "fake" else None}
    ev = []
    with H.Emulator(str(rom_path), emu_dir=emu_dir()) as emu:
        def at_dispatch(e, pc):
            sp = e.reg("sp")
            nxt = struct.unpack(">i", e.read(sp + 92, 4))[0]
            if 0 <= nxt < 12 and "forced" not in res:
                e.write32(sp + 92, foreign)
                if set_ctx_game:
                    e.write8(CTX + 0x2183, foreign)
                res["forced"] = {"menu_returned": nxt, "to": foreign}

        def at_call(e, pc):
            res["at_call"] = {"cb": read_cb(e), "ctx": read_ctx(e),
                              "sched": [e.read32(a) for a in range(0x800CDA34, 0x800CDA48, 4)],
                              "sp_status": e.core.DebugMemRead32(0xA4040010),
                              "dpc_status": e.core.DebugMemRead32(0xA410000C),
                              "vi_h_start": e.core.DebugMemRead32(0xA4400024)}
            if shots:
                e.screenshot(str(out / (tag + "_at_call.png")))

        def at_after(e, pc):
            if "at_call" in res and "after" not in res:
                res["after"] = {"frame": e.frame, "cb": read_cb(e), "ctx": read_ctx(e),
                                "next": struct.unpack(">i", e.read(e.reg("sp") + 92, 4))[0]}
                return True
            return False

        emu.add_exec_breakpoint(DISPATCH, at_dispatch)
        emu.add_exec_breakpoint(GUEST_CALL, at_call)
        emu.add_exec_breakpoint(AFTER_GAME, at_after)
        emu.add_exec_breakpoint(sym["s2_capture_result"], lambda e, pc: ev.append(
            [int(e.reg("a1") != 0), int(e.reg("a2") != 0), int(e.reg("a3") != 0),
             int(e.read32(e.reg("sp") + 16) != 0)]) if not e.read32(e.reg("a0") + 56) & 1 else None)
        def at_award(e, pc):
            res.setdefault("flags_at_award", read_ctx(e)["flags"])

        emu.add_exec_breakpoint(sym["s2_award_guard"], at_award)
        emu.run_frames(320)
        navigate(emu, NAV_CHAMPION if champion else NAV_FREE)
        res["ctx_before"] = read_ctx(emu)
        r = emu.press(H.A, hold=4, after=10)          # pick the game / stop the roulette
        if call == "native":
            if r == "frames":
                r = emu.cont(400)
            if shots:
                emu.screenshot(str(out / (tag + "_a_instr.png")))
            if r == "frames":
                r = emu.press(H.START, hold=4, after=30)
            mash = Masher(emu, [0], 7)
            n = 0
            while r == "frames" and emu.frame < max_frames:
                r = mash.run(60)
                n += 1
                if shots and r == "frames" and n % 20 == 5:
                    emu.screenshot(str(out / (tag + "_b%02d.png" % (n // 20))))
        elif r == "frames":
            r = emu.cont(600)
        res["returned"] = "after" in res
        res["native_winners"] = ev[0] if ev else None
        # Follow the menu for a while: coins, the next die roll, input still works.
        track = []
        for i in range(14):
            emu.run_frames(90)
            c = read_ctx(emu)
            track.append({"frame": emu.frame, "flow": c["flow"], "coins": c["coins"],
                          "dice": c["dice"], "flags": c["flags"]})
            if shots and i in (1, 3, 5, 8, 11, 13):
                emu.screenshot(str(out / (tag + "_d%02d.png" % i)))
            emu.press(H.A if champion else H.stick(70, 0), hold=4 if champion else 12, after=10)
        res["track"] = track
        log = emu.read(ssym["standin_log"], 20)
        res["standin"] = {"calls": struct.unpack_from(">I", log, 4)[0],
                          "native_ret": struct.unpack_from(">i", log, 12)[0],
                          "native_flags": list(log[16:20])}
    res["pass"] = _judge_host(res, champion, call, winners, status)
    rom_path.unlink(missing_ok=True)
    return res


def _judge_host(res, champion, call, winners, status) -> bool:
    if not res.get("returned") or "at_call" not in res:
        return False
    req = res["at_call"]["cb"]
    before = res["ctx_before"]
    ok = (req["role"] == 1 and req["native_id"] == [1, 2, 3, 5, 6, 9, 13, 15, 16][res["foreign"] - 12]
          and req["difficulty"] == before["level"] and req["mode"] == int(champion)
          and req["port"] == [1 if before["mask"] >> i & 1 else 2 for i in range(4)])
    # Park point: no RSP task, no graphics task current or queued, RSP halted, RDP idle.
    at = res["at_call"]
    ok = ok and at["sched"][0] == 0 and at["sched"][2] == 0 and at["sched"][4] == 0
    ok = ok and at["sp_status"] & 1 == 1 and at["dpc_status"] & 0x170 == 0
    last = res["track"][-1]
    done = status == 3
    if call == "native":
        won = res["native_winners"]
        done = won is not None
    else:
        won = [int(c) for c in winners]
    if not champion:
        # back on the select screen (flow 1), next = -1
        return ok and res["after"]["next"] == -1 and last["flow"] == 1
    if not done:
        # the match ended: the launcher went back to the top menu
        return ok and res["after"]["ctx"]["flow"] == 0
    coins_at_stake = before["dice"][1]
    if sum(won) == 1:
        expect = [coins_at_stake if w else 0 for w in won]
        rolled_again = any(t["dice"] != before["dice"] for t in res["track"])
        if call == "native":
            ok = ok and res.get("flags_at_award") == [0x80 if w else 0 for w in won]
        return ok and last["coins"] == expect and last["flow"] == 2 and rolled_again
    # tie or no winner: the engine's tie-break quiz is running; the flags it was given
    return ok and res["after"]["ctx"]["flow"] == 2 and sum(last["coins"]) in (0, coins_at_stake)


# --- WHO'S THE BEST? hand-off (next == 191) -----------------------------------
COLD_BOOT = 0x807F0000


def run_wtb(rom_src: str, outdir: str, no_switcher: bool = False, shots: bool = True) -> dict:
    """Free play menu path; the game the menu returns is replaced by 191 at the
    launcher's dispatch (what menu-ui's WHO'S THE BEST? returns).  With the
    stand-in switcher the cold boot is recorded (and never returns); with
    --no-switcher it returns, and the menu must come back and take input."""
    import harness as H
    out = Path(outdir)
    out.mkdir(parents=True, exist_ok=True)
    tag = "wtb_%s" % ("noswitch" if no_switcher else "switch")
    rom_path = out / (tag + ".z64")
    info = s2_testrom.build(rom_src, str(rom_path), s2_testrom.standin_config(
        cold_boot_returns=no_switcher))
    sym, ssym = info["symbols"], info["standin_symbols"]
    res = {"test": "wtb", "no_switcher": no_switcher}
    disp = []
    with H.Emulator(str(rom_path), emu_dir=emu_dir()) as emu:
        def at_dispatch(e, pc):
            sp = e.reg("sp")
            nxt = struct.unpack(">i", e.read(sp + 92, 4))[0]
            disp.append([e.frame, nxt])
            if 0 <= nxt < 12 and "forced" not in res:
                e.write32(sp + 92, 191)
                e.write8(CTX + 0x2180, 3)
                res["forced"] = {"menu_returned": nxt, "frame": e.frame}

        def at_cold(e, pc):
            res.setdefault("cold_boot", {"frame": e.frame, "engine": e.reg("a0"),
                                         "cb": read_cb(e),
                                         "host_engine": e.read8(CB + 0x34),
                                         "target_engine": e.read8(CB + 0x35)})
            if shots and "shot" not in res:
                res["shot"] = 1
                e.screenshot(str(out / (tag + "_at_cold_boot.png")))
            return not no_switcher

        def at_after(e, pc):
            if "forced" in res and "after" not in res:
                res["after"] = {"frame": e.frame,
                                "next": struct.unpack(">i", e.read(e.reg("sp") + 92, 4))[0]}

        emu.add_exec_breakpoint(DISPATCH, at_dispatch)
        emu.add_exec_breakpoint(COLD_BOOT, at_cold)
        emu.add_exec_breakpoint(AFTER_GAME, at_after)
        emu.run_frames(320)
        navigate(emu, NAV_FREE)
        r = emu.press(H.A, hold=4, after=10)
        if r == "frames":
            r = emu.cont(600)
        res["stopped"] = r
        if no_switcher:
            # The menu comes back (here: the select screen the test came
            # from) and takes input: pick a game again.
            emu.run_frames(200)
            if shots:
                emu.screenshot(str(out / (tag + "_menu_again.png")))
            n0 = len(disp)
            emu.press(H.A, hold=4, after=10)
            for i in range(12):
                if len(disp) > n0:
                    break
                emu.press(H.A, hold=4, after=100)     # the zoomed-in view waits for A
                if shots and os.environ.get("S2_TESTS_DEBUG"):
                    emu.screenshot(str(out / (tag + "_dbg%02d.png" % i)))
            if shots:
                emu.screenshot(str(out / (tag + "_picked_again.png")))
            res["dispatch_after"] = disp[n0:]
            res["dispatch_all"] = disp
            res["refused"] = emu.read32(sym["s2_wtb_refused"])
        log = emu.read(ssym["standin_log"], 0xA8)
        res["standin_cold_boots"] = struct.unpack_from(">I", log, 0x94)[0]
    cold = res.get("cold_boot")
    if no_switcher:
        res["pass"] = bool(cold and res.get("after", {}).get("next") == -1 and res["refused"] == 1
                           and any(0 <= n < 12 for _, n in res["dispatch_after"]))
    else:
        res["pass"] = bool(cold and cold["engine"] == 1 and cold["cb"]["role"] == 3
                           and cold["host_engine"] == 2 and cold["target_engine"] == 1
                           and cold["cb"]["mode"] == 1 and "after" not in res)
    rom_path.unlink(missing_ok=True)
    return res


def cmd_wtb(args) -> int:
    res = run_wtb(args.rom, args.outdir, args.no_switcher)
    print(json.dumps(res))
    return 0 if res["pass"] else 1


def cmd_host(args) -> int:
    res = run_host(args.rom, args.outdir, args.mode, args.foreign, args.call, args.winners,
                   args.status, args.native_game, args.max_frames,
                   set_ctx_game=not args.keep_ctx_game)
    print(json.dumps(res))
    return 0 if res["pass"] else 1


def cmd_guest(args) -> int:
    res = run_guest(args.rom, args.outdir, args.game, args.ports, args.mode, args.diff,
                    args.max_frames)
    print(json.dumps(res))
    return 0 if res["pass"] else 1


def cmd_guest_matrix(args) -> int:
    games = [int(g) for g in args.games.split(",")]
    jobs = []
    for g in games:
        for ports in args.ports.split(","):
            jobs.append([sys.executable, __file__, "guest", args.rom, args.outdir, "--game",
                         str(g), "--ports", ports, "--mode", str(args.mode), "--diff",
                         str(args.diff), "--max-frames", str(args.max_frames)])
    running, failed = [], 0
    log = open(Path(args.outdir) / "guest_matrix.jsonl", "a")
    while jobs or running:
        while jobs and len(running) < args.jobs:
            running.append(subprocess.Popen(jobs.pop(0), stdout=subprocess.PIPE,
                                            stderr=subprocess.DEVNULL, text=True))
        proc = running.pop(0)
        out, _ = proc.communicate()
        line = out.strip().splitlines()[-1] if out.strip() else '{"pass": false, "error": "no output"}'
        log.write(line + "\n")
        log.flush()
        r = json.loads(line)
        failed += not r.get("pass")
        print("%-4s game %2s %-20s %s mode %s: end %s, frames %s, winner %s" % (
            "PASS" if r.get("pass") else "FAIL", r.get("game"), r.get("name"), r.get("ports"),
            r.get("mode"), r.get("end"), r.get("frames"), r.get("cb", {}).get("winner")),
            flush=True)
    return 1 if failed else 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("guest")
    g.add_argument("rom")
    g.add_argument("outdir")
    g.add_argument("--game", type=int, required=True)
    g.add_argument("--ports", default="HCCC")
    g.add_argument("--mode", type=int, default=1)
    g.add_argument("--diff", type=int, default=1)
    g.add_argument("--max-frames", type=int, default=20000)
    g.set_defaults(fn=cmd_guest)
    m = sub.add_parser("guest-matrix")
    m.add_argument("rom")
    m.add_argument("outdir")
    m.add_argument("--games", default=",".join(str(i) for i in range(12)))
    m.add_argument("--ports", default="HCCC,HHHH,CCCC")
    m.add_argument("--mode", type=int, default=1)
    m.add_argument("--diff", type=int, default=1)
    m.add_argument("--max-frames", type=int, default=20000)
    m.add_argument("--jobs", type=int, default=2)
    m.set_defaults(fn=cmd_guest_matrix)
    h = sub.add_parser("host")
    h.add_argument("rom")
    h.add_argument("outdir")
    h.add_argument("--mode", choices=("free", "champion"), default="free")
    h.add_argument("--foreign", type=int, default=12)
    h.add_argument("--call", choices=("fake", "native"), default="fake")
    h.add_argument("--winners", default="0100")
    h.add_argument("--status", type=int, default=3)
    h.add_argument("--native-game", type=int, default=8)
    h.add_argument("--max-frames", type=int, default=16000)
    h.add_argument("--keep-ctx-game", action="store_true",
                   help="leave ctx+0x2183 at the native id the unmodified menu chose")
    h.set_defaults(fn=cmd_host)
    w = sub.add_parser("wtb")
    w.add_argument("rom")
    w.add_argument("outdir")
    w.add_argument("--no-switcher", action="store_true")
    w.set_defaults(fn=cmd_wtb)
    args = ap.parse_args()
    if REPO in Path(args.outdir).resolve().parents:
        raise SystemExit("OUTDIR must be outside the repository")
    Path(args.outdir).mkdir(parents=True, exist_ok=True)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
