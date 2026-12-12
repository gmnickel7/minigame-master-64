#!/usr/bin/env python3
"""Trace the cartridge reads of one Stadium 1 (US v1.0) scenario.

Scenarios
  game   launch one Kids Club mini-game directly (selector call replaced, see
         docs/findings/stadium1.md) with a chosen human/COM mix and difficulty,
         play it with scripted button mashing until it exits.
  flow   boot into the real Kids Club selector and drive its menus: mode,
         player join, difficulty, win target, then let the match run.
  idle   sit on the selector's first screen for N frames (streamed music).

Output: one JSON per scenario with merged [start, end) ROM extents. Offsets
only; no game data is written.

  tools/trace_s1.py game --rom s1.z64 --emu-dir emu --out traces/s1 \
        --case 3 --humans 1 --difficulty 2
"""

from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import START, A, B, Emulator, stick  # noqa: E402
from trace_common import extents_from_log, patched_rom, save_trace  # noqa: E402

try:
    from harness import D_DOWN, D_LEFT, D_RIGHT, D_UP, L_TRIG, R_TRIG, Z  # noqa: F401
except ImportError:  # names differ between harness revisions
    D_DOWN = D_UP = D_LEFT = D_RIGHT = Z = 0

STATE = 0x80075668  # gCurrentGameState
KIDS_CLUB = 0x23
FRAGS = 0x800A58F0  # gFragments, {vaddr, size} per index
F2 = 0x68  # fragment2 index

SAVE_STUBS = [
    (0x4614, 0x27BDFFB8, 0x03E00008),
    (0x4618, 0xAFB10024, 0x00001025),  # flash io -> return 0
    (0x4704, 0x27BDFFE8, 0x03E00008),
    (0x4708, 0x00042C00, 0x00001025),  # flash erase -> return 0
    (0x28CC4, 0x3C0E800B, 0x03E00008),
    (0x28CC8, 0x8DCEE504, 0x24020001),  # Kids Club flags -> 1 (Hyper)
]
BOOT_KIDS_CLUB = [(0x76268, 1, KIDS_CLUB)]
AUTO_EXIT = [(0x10D348, 0x24190003, 0x24190006), (0x117930, 3, 2)]
CASES = {
    1: "magikarp",
    2: "clefairy",
    3: "rattata",
    5: "snore_war",
    6: "dynamo",
    9: "sushi",
    13: "ekans",
    15: "rock_harden",
    16: "dig",
}


def frag2(emu):
    return emu.read32(FRAGS + F2 * 8)


def turbo(emu, humans):
    """20 frames of fast A/B alternation with the stick rocking left/right:
    what the racing games (Dynamo, Dig) need to reach the finish."""
    for i in range(10):
        for p in humans:
            emu.set_keys(p, (A if i % 2 == 0 else B) | stick(70 if i % 2 == 0 else -70, 0))
        emu.run_frames(2)
    for p in humans:
        emu.set_keys(p, 0)


def mash(emu, humans, f, style):
    """One 20-frame input step. `style` varies the pattern so different runs
    exercise different sounds. Until frame 600 every style only presses A
    (plus START once at 400 on port 1 to leave the instruction screen):
    B there backs out to the selector, which would relaunch the game."""
    if style == 5 and f >= 600:
        return turbo(emu, humans)
    for p in humans:
        keys = A
        if f < 600:
            pass
        elif style == 0:
            keys |= stick(0, 70) if (f // 20) % 2 else stick(0, -70)
        elif style == 1:
            keys |= stick(70, 0) if (f // 20) % 2 else stick(-70, 0)
            if (f // 20) % 3 == 0:
                keys |= B
        elif style == 2:
            keys = (A if (f // 20) % 2 else B) | stick(
                70 if (f // 40) % 2 else -70, 70 if (f // 80) % 2 else -70
            )
        elif style == 4:  # menu-safe: lone A, then lone left/right
            keys = A if (f // 20) % 2 else stick(70 if (f // 40) % 2 else -70, 0)
        else:
            keys = A if f % 200 == 0 else 0  # idle human: only dismiss banners
        emu.set_keys(p, keys)
    if f == 400:
        emu.set_keys(0, START)
    elif not humans and f % 200 == 0:
        emu.set_keys(0, A)  # all-COM: dismiss banners
    emu.run_frames(4)
    for p in range(4):
        emu.set_keys(p, 0)
    emu.run_frames(16)


def run_game(args):
    humans = [int(c) - 1 for c in args.humans] if args.humans not in ("", "0") else []
    tag = f"game_{CASES[args.case]}_h{args.humans or '0'}_d{args.difficulty}_s{args.style}"
    rom = os.path.join(args.scratch, f"s1_{tag}.z64")
    patched_rom(
        args.rom,
        rom,
        BOOT_KIDS_CLUB + AUTO_EXIT + SAVE_STUBS + [(0x2FF8C, 0x0C00A402, 0x24020000 | args.case)],
    )
    notes = []
    with Emulator(rom, emu_dir=args.emu_dir, video=not args.no_video) as emu:
        applied = []

        def setup(e, pc):
            b = frag2(e)
            if not b:
                return False
            e.write16(b + 0xFA2A, 0)  # free play
            e.write16(b + 0xFA2C, len(humans))
            for p in range(4):
                e.write16(b + 0xFA30 + 2 * p, 0 if p in humans else 1)
            e.write16(b + 0xFA38, args.difficulty)
            applied.append(e.frame)
            return False

        emu.add_exec_breakpoint(0x8002F38C, setup)
        f = 0
        winners = None
        while f < args.frames:
            mash(emu, humans, f, args.style)
            f += 20
            st = emu.read32(STATE)
            b = frag2(emu)
            if b:
                winners = emu.read(b + 0xFC50, 4).hex()
            if st != KIDS_CLUB:
                break
        ended = emu.read32(STATE) != KIDS_CLUB
        if not applied:
            notes.append("player setup breakpoint never fired")
        if not ended:
            notes.append(f"game did not exit within {args.frames} frames")
        # reads after the state change belong to the area-select screen: drop
        # everything logged in the last step
        last = len(emu.dma_log)
        if ended:
            cut = emu.frame - 20
            while last and emu.dma_log[last - 1][0] >= cut:
                last -= 1
        ext = extents_from_log(emu.dma_log, 0, last)
        if args.shot:
            emu.screenshot(os.path.join(args.scratch, f"s1_{tag}.png"))
        doc = save_trace(
            os.path.join(args.out, f"{tag}.json"),
            tag,
            "s1_v10",
            ext,
            emu.frame,
            notes,
            {
                "case": args.case,
                "humans": [h + 1 for h in humans],
                "difficulty": args.difficulty,
                "winner_flags": winners,
                "exited": ended,
                "video": not args.no_video,
            },
        )
    os.remove(rom)
    print(
        tag,
        "frames",
        doc["frames"],
        "bytes",
        doc["bytes"],
        "exited",
        ended,
        "winners",
        winners,
        notes,
    )


def run_flow(args):
    """Drive the real selector. `--script` is a space-separated list of
    tokens: A B S(tart) U D L R (port 1), a digit prefix selects the port
    (2A = port 2 presses A), wN waits N frames, mN mashes for N frames with
    the --humans ports, shot saves a screenshot. After the script the driver
    keeps mashing for --frames frames; whenever a game module is loaded it
    presses START (then a lone A, which closes the pause menu if the game
    was already running) to leave the instruction screen."""
    tag = f"flow_{args.name}"
    rom = os.path.join(args.scratch, f"s1_{tag}.z64")
    patched_rom(args.rom, rom, BOOT_KIDS_CLUB + SAVE_STUBS)
    btn = {
        "A": A,
        "B": B,
        "S": START,
        "U": stick(0, 80),
        "D": stick(0, -80),
        "L": stick(-80, 0),
        "R": stick(80, 0),
    }
    notes = []
    humans = [int(c) - 1 for c in args.humans] if args.humans not in ("", "0") else []
    with Emulator(rom, emu_dir=args.emu_dir, video=not args.no_video) as emu:
        games = []  # (frame, module id) for every mini-game module load
        selector = []  # frames at which the launcher re-entered the selector

        def on_load(e, pc):
            mod = (e.reg("a0") & 0xFFFF) + 0x810
            if 0x860 <= mod <= 0x86F:
                games.append((e.frame, mod))
            return False

        emu.add_exec_breakpoint(0x80004454, on_load)
        emu.add_exec_breakpoint(0x8002F38C, lambda e, pc: selector.append(e.frame) and False)
        emu.run_frames(args.boot_frames)
        n = 0
        for tok in args.script.split():
            if tok[0] in "wm" and tok[1:].isdigit():
                if tok[0] == "w":
                    emu.run_frames(int(tok[1:]))
                else:
                    for f in range(0, int(tok[1:]), 20):
                        mash(emu, humans, 1000 + f, args.style)
            elif tok == "shot":
                emu.screenshot(os.path.join(args.scratch, f"s1_{tag}_{n:02d}.png"))
                n += 1
            else:
                port = 0
                if tok[0].isdigit():
                    port = int(tok[0]) - 1
                    tok = tok[1:]
                emu.press(btn[tok], port=port, hold=5, after=args.step)
        f = 0
        info = None
        seen, arm, tries = len(games), None, 0
        left = False
        while f < args.frames:
            if len(games) > seen:
                seen, arm, tries = len(games), f + 300, 0
            if arm is not None and f >= arm:
                emu.press(START, hold=4, after=26)
                emu.press(A, hold=4, after=26)
                f += 60
                tries += 1
                arm = f + 180 if tries < 3 else None
            else:
                if args.idle:
                    emu.run_frames(20)
                else:
                    mash(emu, humans, 1000 + f, args.style)
                f += 20
            if (not humans or args.style == 3) and not args.idle and f % 100 < 20:
                emu.press(A, hold=4, after=0)
            if args.shot_every and f % args.shot_every < 20:
                emu.screenshot(os.path.join(args.scratch, f"s1_{tag}_f{f:06d}.png"))
            b = frag2(emu)
            if b and f % 200 < 20:
                info = {
                    "mode": emu.read16(b + 0xFA2A),
                    "humans": emu.read16(b + 0xFA2C),
                    "difficulty": emu.read16(b + 0xFA38),
                    "target": emu.read16(b + 0xFA3A),
                    "stars": emu.read(b + 0xFA40, 8).hex(),
                    "played": emu.read(b + 0xFA50, 18).hex(),
                }
            if emu.read32(STATE) != KIDS_CLUB:
                notes.append(f"left Kids Club at frame {emu.frame}")
                left = True
                break
        last = len(emu.dma_log)
        if left:
            cut = emu.frame - 20
            while last and emu.dma_log[last - 1][0] >= cut:
                last -= 1
        ext = extents_from_log(emu.dma_log, 0, last)
        doc = save_trace(
            os.path.join(args.out, f"{tag}.json"),
            tag,
            "s1_v10",
            ext,
            emu.frame,
            notes,
            {
                "script": args.script,
                "humans": [h + 1 for h in humans],
                "style": args.style,
                "games_loaded": [[fr, f"{m:#x}"] for fr, m in games],
                "selector_entries": selector,
                "final_state": info,
                "video": not args.no_video,
            },
        )
    os.remove(rom)
    print(
        tag,
        "frames",
        doc["frames"],
        "bytes",
        doc["bytes"],
        "games",
        [f"{m:#x}" for _, m in games],
        info,
        notes,
    )


def main():
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("kind", choices=["game", "flow"])
    ap.add_argument("--rom", required=True)
    ap.add_argument("--emu-dir", default=None)
    ap.add_argument("--out", required=True, help="directory for trace JSON files")
    ap.add_argument(
        "--scratch", default=None, help="where the patched scratch ROM and screenshots go"
    )
    ap.add_argument("--case", type=int, choices=sorted(CASES), default=1)
    ap.add_argument(
        "--humans", default="1234", help="ports with a human, e.g. 1, 13, 1234, 0 for none"
    )
    ap.add_argument("--difficulty", type=int, default=1)
    ap.add_argument("--style", type=int, default=0)
    ap.add_argument("--frames", type=int, default=9000)
    ap.add_argument("--no-video", action="store_true")
    ap.add_argument("--shot", action="store_true")
    ap.add_argument("--name", default="x")
    ap.add_argument("--script", default="")
    ap.add_argument("--boot-frames", type=int, default=200)
    ap.add_argument("--step", type=int, default=50)
    ap.add_argument("--shot-every", type=int, default=0)
    ap.add_argument("--idle", action="store_true", help="flow: no input at all after the script")
    args = ap.parse_args()
    args.scratch = args.scratch or args.out
    os.makedirs(args.scratch, exist_ok=True)
    (run_game if args.kind == "game" else run_flow)(args)


if __name__ == "__main__":
    main()
