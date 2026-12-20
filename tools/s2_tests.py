#!/usr/bin/env python3
"""Emulator tests for the Stadium 2 payload (guest and host roles).

    python3 tools/s2_tests.py guest STADIUM2_ROM OUTDIR --game 5 --ports HCCC [--mode 1] [--diff 1]
    python3 tools/s2_tests.py guest-matrix STADIUM2_ROM OUTDIR [--games 0,1,..] [--jobs 2]
    python3 tools/s2_tests.py host STADIUM2_ROM OUTDIR --mode free|champion --foreign 12..20
                              [--call fake --winners 0100 --status 3
                               | --call native --native-game 8]
    python3 tools/s2_tests.py wtb STADIUM2_ROM OUTDIR [--no-switcher]
    python3 tools/s2_tests.py level STADIUM2_ROM OUTDIR --level 0..3 [--mode free|champion]
    python3 tools/s2_tests.py champ21 STADIUM2_ROM OUTDIR [--s1 STADIUM1_ROM] [--rounds 10]

Each test builds a scratch ROM with tools/s2_testrom.py (never inside the
repository), runs it in the harness (emu dir: $M64P_EMU_DIR or ./emu) and
prints one JSON line.  Screenshots go to OUTDIR; they contain game graphics,
so OUTDIR must stay outside the repository.

Host tests drive the real menus from power-on (Play a Mini-Game or Mini-Game
Champion, one human, COM level Normal).  Until the select screen can show
Stadium 1 games, the test rewrites the id the menu returned (and ctx+0x2183,
which the menu sets to the same value) to the requested foreign id at the
launcher's dispatch, and puts the menu's id back in ctx+0x2183 when the
launcher loop resumes (the unmodified select screen cannot be re-entered
with 12..20 there).  The stand-in switcher then returns the configured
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
GAMES = [
    "Gutsy Golbat",
    "Topsy-Turvy",
    "Clear Cut Challenge",
    "Furret's Frolic",
    "Barrier Ball",
    "Pichu's Power Plant",
    "Rampage Rollout",
    "Streaming Stampede",
    "Tumbling Togepi",
    "Delibird's Delivery",
    "Egg Emergency",
    "Eager Eevee",
]


def emu_dir() -> str:
    return os.environ.get("M64P_EMU_DIR", str(REPO / "emu"))


def read_cb(emu) -> dict:
    b = emu.read(CB, 0x80)
    return {
        "role": struct.unpack_from(">I", b, 0x30)[0],
        "native_id": b[0x37],
        "port": list(b[0x38:0x3C]),
        "difficulty": b[0x3C],
        "mode": b[0x3E],
        "status": struct.unpack_from(">I", b, 0x4C)[0],
        "placing": list(b[0x50:0x54]),
        "native_result": struct.unpack_from(">i", b, 0x64)[0],
        "winner": list(b[0x70:0x74]),
    }


def read_ctx(emu) -> dict:
    b = emu.read(CTX + 0x2180, 0x88)
    return {
        "mode": b[0],
        "level": struct.unpack_from(">b", b, 1)[0],
        "mask": b[2],
        "game": struct.unpack_from(">b", b, 3)[0],
        "flow": struct.unpack_from(">i", b, 4)[0],
        "target": struct.unpack_from(">i", b, 8)[0],
        "dice": list(b[0xC:0x10]),
        "coins": [struct.unpack_from(">i", b, 0x10 + 0x18 * i)[0] for i in range(4)],
        "pending": [struct.unpack_from(">i", b, 0x18 + 0x18 * i)[0] for i in range(4)],
        "wins": [struct.unpack_from(">i", b, 0x20 + 0x18 * i)[0] for i in range(4)],
        "flags": [b[0x26 + 0x18 * i] for i in range(4)],
    }


class Masher:
    """Random but repeatable controller input for the human ports."""

    def __init__(self, emu, ports, seed, calm=False):
        import harness as H

        self.emu, self.ports, self.rnd, self.H = emu, ports, random.Random(seed), H
        self.buttons = [
            H.A,
            H.B,
            H.A | H.B,
            0,
            H.A,
            H.Z,
            H.D_UP,
            H.D_DOWN,
            H.D_LEFT,
            H.D_RIGHT,
            H.A | H.D_UP,
            H.C_LEFT,
            H.C_RIGHT,
            H.R,
            H.A,
            H.B,
        ]
        if calm:
            # Mostly nothing pressed: some games (Clear Cut Challenge) never
            # finish a round while A is held down half of the time.
            self.buttons = [0] * 12 + [H.A, H.B, H.D_LEFT, H.D_RIGHT]

    def run(self, frames):
        """Mash for `frames` frames; returns early with the stop reason."""
        done = 0
        while done < frames:
            for p in self.ports:
                key = self.rnd.choice(self.buttons) | self.H.stick(
                    self.rnd.choice([-70, 0, 70]), self.rnd.choice([-70, 0, 70])
                )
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


def run_guest(
    rom_src: str,
    outdir: str,
    game: int,
    ports: str,
    mode: int = 1,
    diff: int = 1,
    max_frames: int = 20000,
    shots: bool = True,
    calm: bool = False,
) -> dict:
    import harness as H

    out = Path(outdir)
    out.mkdir(parents=True, exist_ok=True)
    tag = "g%02d_%s_m%d_d%d" % (game, ports, mode, diff)
    rom_path = out / (tag + ".z64")
    info = s2_testrom.build(
        rom_src,
        str(rom_path),
        s2_testrom.standin_config(guest=game, ports=ports, diff=diff, mode=mode),
    )
    sym = info["symbols"]
    humans = [i for i, c in enumerate(ports.upper()) if c == "H"]
    res = {
        "test": "guest",
        "game": game,
        "name": GAMES[game],
        "ports": ports,
        "mode": mode,
        "diff": diff,
        "calm": calm,
    }
    with H.Emulator(str(rom_path), emu_dir=emu_dir()) as emu:
        caps = []

        def on_capture(e, pc):
            if not e.read32(e.reg("a0") + 56) & 1:
                caps.append(
                    {
                        "frame": e.frame,
                        "won": [
                            int(e.reg("a1") != 0),
                            int(e.reg("a2") != 0),
                            int(e.reg("a3") != 0),
                            int(e.read32(e.reg("sp") + 16) != 0),
                        ],
                        "flags_before": read_ctx(e)["flags"],
                    }
                )

        emu.add_exec_breakpoint(sym["s2_capture_result"], on_capture)
        emu.add_exec_breakpoint(GUEST_RETURN, lambda e, pc: True)
        # boot time: power-on to the player set-up of the requested game
        emu.add_exec_breakpoint(
            sym["s2_guest_setup"], lambda e, pc: res.setdefault("frame_setup", e.frame) and None
        )
        r = emu.cont(330)
        res["ctx_at_instructions"] = read_ctx(emu)
        res["role"] = emu.read8(sym["s2_role"])
        if shots:
            emu.screenshot(str(out / (tag + "_a_instr.png")))
        emu.press(H.START, port=humans[0] if humans else 0, hold=4, after=30)
        mash = Masher(emu, humans, game * 16 + len(humans), calm)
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
    res["pass"] = bool(
        res["end"] == "guest_return"
        and cb["status"] == 3
        and cb["role"] == 2
        and len(caps) == 1
        and cb["winner"] == caps[0]["won"]
    )
    rom_path.unlink(missing_ok=True)
    return res


# --- host role ---------------------------------------------------------------
DISPATCH = 0x8007299C  # launcher loop: `next` is about to be dispatched
AFTER_GAME = 0x8007300C  # launcher loop: a case has finished
GUEST_CALL = 0x807F0008
NAV_FREE = "A:110,SD:30,A:90,A:90,N:60"
NAV_CHAMPION = (
    "SD:30,A:110,SD:30,A:90,N:30,A:100,N:60,A:100,N:60,A:100,N:60,A:100,N:90,N:90,A:100,N:90,N:130"
)


def navigate(emu, seq):
    """seq: tokens BUTTON[:frames_after]; SD/SU = stick down/up (menus want the stick)."""
    import harness as H

    keys = {
        "A": H.A,
        "B": H.B,
        "START": H.START,
        "N": 0,
        "SD": H.stick(0, -70),
        "SU": H.stick(0, 70),
        "SL": H.stick(-70, 0),
        "SR": H.stick(70, 0),
    }
    for tok in seq.split(","):
        name, _, after = tok.partition(":")
        emu.press(
            keys[name], hold=12 if name[0] == "S" and name != "START" else 4, after=int(after or 40)
        )


def run_host(
    rom_src: str,
    outdir: str,
    mode: str,
    foreign: int,
    call: str = "fake",
    winners: str = "0100",
    status: int = 3,
    native_game: int = 8,
    max_frames: int = 16000,
    shots: bool = True,
    set_ctx_game: bool = True,
    s1: str | None = None,
) -> dict:
    import harness as H

    out = Path(outdir)
    out.mkdir(parents=True, exist_ok=True)
    tag = "h_%s_%d_%s_%s_%d" % (
        mode,
        foreign,
        call,
        winners if call == "fake" else native_game,
        status,
    )
    rom_path = out / (tag + ".z64")
    info = s2_testrom.build(
        rom_src,
        str(rom_path),
        s2_testrom.standin_config(
            call=call, status=status, winners=winners, native_game=native_game
        ),
        s1=s1,
    )
    sym, ssym = info["symbols"], info["standin_symbols"]
    champion = mode == "champion"
    res = {
        "test": "host",
        "mode": mode,
        "foreign": foreign,
        "call": call,
        "status": status,
        "winners_cfg": winners if call == "fake" else None,
    }
    ev = []
    with H.Emulator(str(rom_path), emu_dir=emu_dir()) as emu:

        def at_dispatch(e, pc):
            sp = e.reg("sp")
            nxt = struct.unpack(">i", e.read(sp + 92, 4))[0]
            if 0 <= nxt < 12 and "forced" in res:
                res.setdefault("later_picks", []).append([e.frame, nxt])
            if 0 <= nxt < 12 and "forced" not in res:
                e.write32(sp + 92, foreign)
                if set_ctx_game:
                    e.write8(CTX + 0x2183, foreign)
                res["forced"] = {"menu_returned": nxt, "to": foreign}

        def at_call(e, pc):
            res["at_call"] = {
                "cb": read_cb(e),
                "ctx": read_ctx(e),
                "sched": [e.read32(a) for a in range(0x800CDA34, 0x800CDA48, 4)],
                "sp_status": e.core.DebugMemRead32(0xA4040010),
                "dpc_status": e.core.DebugMemRead32(0xA410000C),
                "vi_h_start": e.core.DebugMemRead32(0xA4400024),
                "ai_status": e.core.DebugMemRead32(0xA450000C),
                "pi_status": e.core.DebugMemRead32(0xA4600010),
                "si_status": e.core.DebugMemRead32(0xA4800018),
                "mi_intr": e.core.DebugMemRead32(0xA4300008),
                "mi_mask": e.core.DebugMemRead32(0xA430000C),
                "cp0_status": e.cop0(12),
                "frame": e.frame,
            }
            if shots:
                e.screenshot(str(out / (tag + "_at_call.png")))

        def at_after(e, pc):
            if "at_call" in res and "after" not in res:
                res["after"] = {
                    "frame": e.frame,
                    "cb": read_cb(e),
                    "ctx": read_ctx(e),
                    "next": struct.unpack(">i", e.read(e.reg("sp") + 92, 4))[0],
                }
                if set_ctx_game:
                    # The unmodified select screen cannot be entered with a
                    # Stadium 1 id in ctx+0x2183 (free play: black screen;
                    # Champion: the roulette never draws).  select-page's
                    # screen must accept 12..20; until then the test puts
                    # back the id the menu really returned.
                    e.write8(CTX + 0x2183, res["forced"]["menu_returned"])
                return True
            return False

        emu.add_exec_breakpoint(DISPATCH, at_dispatch)
        emu.add_exec_breakpoint(GUEST_CALL, at_call)
        emu.add_exec_breakpoint(AFTER_GAME, at_after)
        emu.add_exec_breakpoint(
            sym["s2_capture_result"],
            lambda e, pc: (
                ev.append(
                    [
                        int(e.reg("a1") != 0),
                        int(e.reg("a2") != 0),
                        int(e.reg("a3") != 0),
                        int(e.read32(e.reg("sp") + 16) != 0),
                    ]
                )
                if not e.read32(e.reg("a0") + 56) & 1
                else None
            ),
        )

        def at_award(e, pc):
            res.setdefault("flags_at_award", read_ctx(e)["flags"])

        emu.add_exec_breakpoint(sym["s2_award_guard"], at_award)
        emu.run_frames(320)
        navigate(emu, NAV_CHAMPION if champion else NAV_FREE)
        res["ctx_before"] = read_ctx(emu)
        r = emu.press(H.A, hold=4, after=10)  # pick the game / stop the roulette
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
        res["native_winners"] = ev[0] if ev else None
        # Follow the menu for a while: coins, the next die roll, input still works.
        track = []
        for i in range(24 if champion else 14):  # Champion: up to the next pick
            if i >= 14 and res.get("later_picks"):
                break
            emu.run_frames(90)
            c = read_ctx(emu)
            track.append(
                {
                    "frame": emu.frame,
                    "flow": c["flow"],
                    "coins": c["coins"],
                    "dice": c["dice"],
                    "flags": c["flags"],
                }
            )
            if shots and i in (1, 3, 5, 8, 11, 13):
                emu.screenshot(str(out / (tag + "_d%02d.png" % i)))
            emu.press(H.A if champion else H.stick(70, 0), hold=4 if champion else 12, after=10)
        res["track"] = track
        # (a tie-break quiz runs inside the post-game call, so the launcher
        # gets back to its loop only after it)
        res["returned"] = "after" in res
        log = emu.read(ssym["standin_log"], 20)
        res["standin"] = {
            "calls": struct.unpack_from(">I", log, 4)[0],
            "native_ret": struct.unpack_from(">i", log, 12)[0],
            "native_flags": list(log[16:20]),
        }
    res["pass"] = _judge_host(res, champion, call, winners, status)
    rom_path.unlink(missing_ok=True)
    return res


def _judge_host(res, champion, call, winners, status) -> bool:
    if not res.get("returned") or "at_call" not in res:
        return False
    req = res["at_call"]["cb"]
    before = res["ctx_before"]
    ok = (
        req["role"] == 1
        and req["native_id"] == [1, 2, 3, 5, 6, 9, 13, 15, 16][res["foreign"] - 12]
        and req["difficulty"] == min(before["level"], 2)  # Very Hard -> S1 Hard
        and req["mode"] == int(champion)
        and req["port"] == [1 if before["mask"] >> i & 1 else 2 for i in range(4)]
    )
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
        # the next round started: a new die value, or the next game was picked
        rolled_again = any(t["dice"] != before["dice"] for t in res["track"]) or bool(
            res.get("later_picks")
        )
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
    info = s2_testrom.build(
        rom_src, str(rom_path), s2_testrom.standin_config(cold_boot_returns=no_switcher)
    )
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
            res.setdefault(
                "cold_boot",
                {
                    "frame": e.frame,
                    "engine": e.reg("a0"),
                    "cb": read_cb(e),
                    "host_engine": e.read8(CB + 0x34),
                    "target_engine": e.read8(CB + 0x35),
                },
            )
            if shots and "shot" not in res:
                res["shot"] = 1
                e.screenshot(str(out / (tag + "_at_cold_boot.png")))
            return not no_switcher

        def at_after(e, pc):
            if "forced" in res and "after" not in res:
                res["after"] = {
                    "frame": e.frame,
                    "next": struct.unpack(">i", e.read(e.reg("sp") + 92, 4))[0],
                }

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
                emu.press(H.A, hold=4, after=100)  # the zoomed-in view waits for A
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
        res["pass"] = bool(
            cold
            and res.get("after", {}).get("next") == -1
            and res["refused"] == 1
            and any(0 <= n < 12 for _, n in res["dispatch_after"])
        )
    else:
        res["pass"] = bool(
            cold
            and cold["engine"] == 1
            and cold["cb"]["role"] == 3
            and cold["host_engine"] == 2
            and cold["target_engine"] == 1
            and cold["cb"]["mode"] == 1
            and "after" not in res
        )
    rom_path.unlink(missing_ok=True)
    return res


# --- COM level: all four offered from first boot, value reaches the guest -----
LEVEL_NAMES = ["Easy", "Normal", "Hard", "Very Hard"]


def run_level(
    rom_src: str, outdir: str, level: int, mode: str = "free", foreign: int = 14, shots: bool = True
) -> dict:
    """Power-on (blank save), one human, pick COM level `level` on the COM
    level screen (buttons top to bottom: Very Hard, Hard, Normal, Easy; the
    cursor starts on Normal), then the game the menu returns is replaced by a
    Stadium 1 id.  Passes when ctx+0x2181 == level and the guest request
    carries difficulty == level, except Very Hard, which a Stadium 1 game
    plays at Hard."""
    import harness as H

    out = Path(outdir)
    out.mkdir(parents=True, exist_ok=True)
    tag = "lv_%s_%d" % (mode, level)
    rom_path = out / (tag + ".z64")
    s2_testrom.build(
        rom_src, str(rom_path), s2_testrom.standin_config(call="fake", status=3, winners="1000")
    )
    res = {"test": "level", "mode": mode, "level": level, "name": LEVEL_NAMES[level]}
    champion = mode == "champion"
    with H.Emulator(str(rom_path), emu_dir=emu_dir()) as emu:

        def at_dispatch(e, pc):
            sp = e.reg("sp")
            nxt = struct.unpack(">i", e.read(sp + 92, 4))[0]
            if 0 <= nxt < 12 and "forced" not in res:
                e.write32(sp + 92, foreign)
                e.write8(CTX + 0x2183, foreign)
                res["forced"] = {"menu_returned": nxt, "to": foreign}

        def at_call(e, pc):
            res.setdefault("request", read_cb(e))
            res.setdefault("ctx_at_call", read_ctx(e))

        emu.add_exec_breakpoint(DISPATCH, at_dispatch)
        emu.add_exec_breakpoint(GUEST_CALL, at_call)
        emu.run_frames(320)
        # Up to the COM level screen (the last "A" of each path picks the level).
        seq = (NAV_FREE if not champion else NAV_CHAMPION).split(",")
        if champion:
            pre, post = "SD:30,A:110,SD:30,A:90", seq[4:]
        else:
            pre, post = "A:110,SD:30,A:90", seq[3:]
        navigate(emu, pre)
        emu.run_frames(60)
        if shots:
            emu.screenshot(str(out / (tag + "_screen.png")))
        index = 3 - level  # 0 = Very Hard (top)
        moves = index - 2  # cursor starts on Normal
        for _ in range(abs(moves)):
            navigate(emu, ("SD" if moves > 0 else "SU") + ":30")
        if shots:
            emu.screenshot(str(out / (tag + "_cursor.png")))
        navigate(emu, ",".join(post))
        res["ctx_after_menu"] = read_ctx(emu)
        r = emu.press(H.A, hold=4, after=10)
        if r == "frames":
            emu.cont(600)
    req = res.get("request")
    res["pass"] = bool(
        req and res["ctx_at_call"]["level"] == level and req["difficulty"] == min(level, 2)
    )
    rom_path.unlink(missing_ok=True)
    return res


# --- Mini-Game Champion picking from 21 games -----------------------------------
STANDIN_WINNERS = 0x807F00C0 + 12


def run_champ21(
    rom_src: str,
    outdir: str,
    s1: str | None = None,
    rounds: int = 10,
    max_frames: int = 60000,
    shots: bool = True,
    games: int = 21,
    original_picker: bool = False,
) -> dict:
    """Champion, one human, payload configured for 21 games.  Every game the
    roulette picks is run as a Stadium 1 game through the stand-in (a native
    pick is turned into a foreign call at the dispatch, keeping ctx+0x2183,
    so the round is short); the winner rotates over the four players so the
    match lasts.  Records every pick with the played mask after it.

    games=12 runs the same with the payload's default configuration: the
    picker hooks must then behave exactly as the original (ids 0..11 only).
    games=21 needs a select screen that can draw ids 12..20: the unmodified
    screen stops updating as soon as the roulette reaches id 12."""
    import harness as H

    out = Path(outdir)
    out.mkdir(parents=True, exist_ok=True)
    tag = "champ%d%s" % (games, "_orig" if original_picker else "")
    rom_path = out / (tag + ".z64")
    only = None
    if original_picker:  # reference run: the game's own picker code
        import builder.hooks as hk

        table = hk.load_table(REPO / "tables" / "s2_hooks.json")
        only = {h.name for h in table.hooks if not h.name.startswith("s2_champ_")}
    info = s2_testrom.build(
        rom_src,
        str(rom_path),
        s2_testrom.standin_config(call="fake", status=3, winners="1000"),
        only=only,
        s1=s1,
        champion_games=games,
    )
    sym = info["symbols"]
    res = {"test": "champ21", "games": games, "picks": [], "random": []}
    with H.Emulator(str(rom_path), emu_dir=emu_dir()) as emu:
        state = {"n": 0}

        def at_dispatch(e, pc):
            sp = e.reg("sp")
            nxt = struct.unpack(">i", e.read(sp + 92, 4))[0]
            if 0 <= nxt < 21:
                c = read_ctx(e)
                res["picks"].append(
                    {
                        "frame": e.frame,
                        "next": nxt,
                        "ctx_game": c["game"],
                        "mask": e.read16(CTX + 0x21F4),
                        "hi": e.read8(sym["s2_played_hi"]) if "s2_played_hi" in sym else None,
                        "coins": c["coins"],
                    }
                )
                if nxt < 12:
                    e.write32(sp + 92, 12)  # run it through the stand-in
                state["n"] += 1
                w = [0, 0, 0, 0]
                w[state["n"] % 4] = 1
                e.write(STANDIN_WINNERS, bytes(w))
                if shots:
                    e.screenshot(str(out / ("%s_pick%02d_%d.png" % (tag, state["n"], nxt))))

        def at_roulette_test(e, pc):
            # cursor on a Stadium 1 game during the roulette: one picture each
            gid = e.reg("a1")
            if shots and gid >= 12 and gid not in state.setdefault("shot", set()):
                state["shot"].add(gid)
                e.screenshot(str(out / ("%s_roulette_%d.png" % (tag, gid))))

        def at_random(e, pc):
            # the result of the random pick lands in obj+12 when the next step runs
            state["random_obj"] = e.reg("a0")

        def at_step(e, pc):
            o = state.pop("random_obj", None)
            if o is not None:
                res["random"].append(struct.unpack(">i", e.read(o + 12, 4))[0])

        emu.add_exec_breakpoint(DISPATCH, at_dispatch)
        emu.add_exec_breakpoint(sym["s2_champ_is_played"], at_roulette_test)
        emu.add_exec_breakpoint(sym["s2_champ_random_hook"], at_random)
        emu.add_exec_breakpoint(sym["s2_champ_step_hook"], at_step)
        emu.run_frames(320)
        navigate(emu, NAV_CHAMPION)
        while emu.frame < max_frames and len(res["picks"]) < rounds:
            r = emu.press(H.A, hold=4, after=60)
            if r != "frames":
                res["stopped"] = r
                break
        res["frames"] = emu.frame
        res["end_ctx"] = read_ctx(emu)
        if shots:
            emu.screenshot(str(out / (tag + "_end.png")))
    ids = [p["ctx_game"] for p in res["picks"]]
    res["foreign_picked"] = sorted({i for i in ids if i >= 12})
    # every pick is a game id 0..20; each pick's bit is in the mask at the next pick
    ok = bool(ids) and all(0 <= i < games for i in ids)
    if games > 12:
        ok = ok and res["foreign_picked"] != []
    for a, b in zip(res["picks"], res["picks"][1:], strict=False):
        g = a["ctx_game"]
        if games == 12 or g < 15:
            ok = ok and (b["mask"] >> g & 1) == 1
        else:
            ok = ok and (b["mask"] & 0x8000) != 0 and (b["hi"] >> (g - 15) & 1) == 1
    res["pass"] = ok
    rom_path.unlink(missing_ok=True)
    return res


def cmd_champ21(args) -> int:
    res = run_champ21(
        args.rom,
        args.outdir,
        args.s1,
        args.rounds,
        games=args.games,
        original_picker=args.original_picker,
    )
    print(json.dumps(res))
    return 0 if res["pass"] else 1


def cmd_level(args) -> int:
    res = run_level(args.rom, args.outdir, args.level, args.mode)
    print(json.dumps(res))
    return 0 if res["pass"] else 1


def cmd_wtb(args) -> int:
    res = run_wtb(args.rom, args.outdir, args.no_switcher)
    print(json.dumps(res))
    return 0 if res["pass"] else 1


def cmd_host(args) -> int:
    res = run_host(
        args.rom,
        args.outdir,
        args.mode,
        args.foreign,
        args.call,
        args.winners,
        args.status,
        args.native_game,
        args.max_frames,
        set_ctx_game=not args.keep_ctx_game,
        s1=args.s1,
    )
    print(json.dumps(res))
    return 0 if res["pass"] else 1


def cmd_guest(args) -> int:
    res = run_guest(
        args.rom,
        args.outdir,
        args.game,
        args.ports,
        args.mode,
        args.diff,
        args.max_frames,
        calm=args.calm,
    )
    print(json.dumps(res))
    return 0 if res["pass"] else 1


def cmd_guest_matrix(args) -> int:
    games = [int(g) for g in args.games.split(",")]
    jobs = []
    for g in games:
        for ports in args.ports.split(","):
            jobs.append(
                [
                    sys.executable,
                    __file__,
                    "guest",
                    args.rom,
                    args.outdir,
                    "--game",
                    str(g),
                    "--ports",
                    ports,
                    "--mode",
                    str(args.mode),
                    "--diff",
                    str(args.diff),
                    "--max-frames",
                    str(args.max_frames),
                ]
            )
    running, failed = [], 0
    log = open(Path(args.outdir) / "guest_matrix.jsonl", "a")  # noqa: SIM115 - kept open for the run
    while jobs or running:
        while jobs and len(running) < args.jobs:
            running.append(
                subprocess.Popen(
                    jobs.pop(0), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True
                )
            )
        proc = running.pop(0)
        out, _ = proc.communicate()
        line = (
            out.strip().splitlines()[-1] if out.strip() else '{"pass": false, "error": "no output"}'
        )
        log.write(line + "\n")
        log.flush()
        r = json.loads(line)
        failed += not r.get("pass")
        print(
            "%-4s game %2s %-20s %s mode %s: end %s, frames %s, winner %s"
            % (
                "PASS" if r.get("pass") else "FAIL",
                r.get("game"),
                r.get("name"),
                r.get("ports"),
                r.get("mode"),
                r.get("end"),
                r.get("frames"),
                r.get("cb", {}).get("winner"),
            ),
            flush=True,
        )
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
    g.add_argument("--calm", action="store_true", help="mostly idle input for the humans")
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
    h.add_argument(
        "--keep-ctx-game",
        action="store_true",
        help="leave ctx+0x2183 at the native id the unmodified menu chose",
    )
    h.add_argument("--s1", help="Stadium 1 ROM: its game names for the quiz header")
    h.set_defaults(fn=cmd_host)
    w = sub.add_parser("wtb")
    w.add_argument("rom")
    w.add_argument("outdir")
    w.add_argument("--no-switcher", action="store_true")
    w.set_defaults(fn=cmd_wtb)
    lv = sub.add_parser("level")
    lv.add_argument("rom")
    lv.add_argument("outdir")
    lv.add_argument("--level", type=int, required=True, choices=range(4))
    lv.add_argument("--mode", choices=("free", "champion"), default="free")
    lv.set_defaults(fn=cmd_level)
    c21 = sub.add_parser("champ21")
    c21.add_argument("rom")
    c21.add_argument("outdir")
    c21.add_argument("--s1")
    c21.add_argument("--rounds", type=int, default=10)
    c21.add_argument("--games", type=int, choices=(12, 21), default=21)
    c21.add_argument(
        "--original-picker", action="store_true", help="reference run without the s2_champ_* hooks"
    )
    c21.set_defaults(fn=cmd_champ21)
    args = ap.parse_args()
    if REPO in Path(args.outdir).resolve().parents:
        raise SystemExit("OUTDIR must be outside the repository")
    Path(args.outdir).mkdir(parents=True, exist_ok=True)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
