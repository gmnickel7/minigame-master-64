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
from trace_common import extents_from_log, patched_rom, save_trace  # noqa: E402
from harness import A, B, START, Emulator, stick  # noqa: E402

try:
    from harness import D_DOWN, D_UP, D_LEFT, D_RIGHT, Z, R_TRIG, L_TRIG  # noqa: F401
except ImportError:  # names differ between harness revisions
    D_DOWN = D_UP = D_LEFT = D_RIGHT = Z = 0

STATE = 0x80075668          # gCurrentGameState
KIDS_CLUB = 0x23
FRAGS = 0x800A58F0          # gFragments, {vaddr, size} per index
F2 = 0x68                   # fragment2 index

SAVE_STUBS = [
    (0x4614, 0x27BDFFB8, 0x03E00008), (0x4618, 0xAFB10024, 0x00001025),   # flash io -> return 0
    (0x4704, 0x27BDFFE8, 0x03E00008), (0x4708, 0x00042C00, 0x00001025),   # flash erase -> return 0
    (0x28CC4, 0x3C0E800B, 0x03E00008), (0x28CC8, 0x8DCEE504, 0x24020001), # Kids Club flags -> 1 (Hyper)
]
BOOT_KIDS_CLUB = [(0x76268, 1, KIDS_CLUB)]
AUTO_EXIT = [(0x10D348, 0x24190003, 0x24190006), (0x117930, 3, 2)]
CASES = {1: "magikarp", 2: "clefairy", 3: "rattata", 5: "snore_war", 6: "dynamo",
         9: "sushi", 13: "ekans", 15: "rock_harden", 16: "dig"}


def frag2(emu):
    return emu.read32(FRAGS + F2 * 8)


def mash(emu, humans, f, style):
    """One 20-frame input step. `style` varies the pattern so different runs
    exercise different sounds. Until frame 600 every style only presses A
    (plus START once at 400 on port 1 to leave the instruction screen):
    B there backs out to the selector, which would relaunch the game."""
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
            keys = (A if (f // 20) % 2 else B) | stick(70 if (f // 40) % 2 else -70, 70 if (f // 80) % 2 else -70)
        else:
            keys = A if f % 200 == 0 else 0            # idle human: only dismiss banners
        emu.set_keys(p, keys)
    if f == 400:
        emu.set_keys(0, START)
    elif not humans and f % 200 == 0:
        emu.set_keys(0, A)                             # all-COM: dismiss banners
    emu.run_frames(4)
    for p in range(4):
        emu.set_keys(p, 0)
    emu.run_frames(16)


def run_game(args):
    humans = [int(c) - 1 for c in args.humans] if args.humans not in ("", "0") else []
    tag = f"game_{CASES[args.case]}_h{args.humans or '0'}_d{args.difficulty}_s{args.style}"
    rom = os.path.join(args.scratch, f"s1_{tag}.z64")
    patched_rom(args.rom, rom, BOOT_KIDS_CLUB + AUTO_EXIT + SAVE_STUBS
                + [(0x2FF8C, 0x0C00A402, 0x24020000 | args.case)])
    notes = []
    with Emulator(rom, emu_dir=args.emu_dir, video=not args.no_video) as emu:
        applied = []

        def setup(e, pc):
            b = frag2(e)
            if not b:
                return False
            e.write16(b + 0xFA2A, 0)                               # free play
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
        doc = save_trace(os.path.join(args.out, f"{tag}.json"), tag, "s1_v10", ext, emu.frame, notes,
                         {"case": args.case, "humans": [h + 1 for h in humans],
                          "difficulty": args.difficulty, "winner_flags": winners,
                          "exited": ended, "video": not args.no_video})
    os.remove(rom)
    print(tag, "frames", doc["frames"], "bytes", doc["bytes"], "exited", ended, "winners", winners, notes)


def run_flow(args):
    """Drive the real selector. `--script` is a space-separated list of
    tokens: A B S(tart) U D L R (port 1), a digit prefix selects the port
    (2A = port 2 presses A), wN waits N frames, shot saves a screenshot."""
    tag = f"flow_{args.name}"
    rom = os.path.join(args.scratch, f"s1_{tag}.z64")
    patched_rom(args.rom, rom, BOOT_KIDS_CLUB + SAVE_STUBS)
    btn = {"A": A, "B": B, "S": START, "U": stick(0, 80), "D": stick(0, -80),
           "L": stick(-80, 0), "R": stick(80, 0)}
    notes = []
    with Emulator(rom, emu_dir=args.emu_dir, video=not args.no_video) as emu:
        emu.run_frames(args.boot_frames)
        n = 0
        for tok in args.script.split():
            if tok[0] == "w":
                emu.run_frames(int(tok[1:]))
            elif tok == "shot":
                emu.screenshot(os.path.join(args.scratch, f"s1_{tag}_{n:02d}.png")); n += 1
            else:
                port = 0
                if tok[0].isdigit():
                    port = int(tok[0]) - 1; tok = tok[1:]
                emu.press(btn[tok], port=port, hold=5, after=args.step)
        humans = [int(c) - 1 for c in args.humans] if args.humans not in ("", "0") else []
        f = 0
        info = None
        while f < args.frames:
            mash(emu, humans, f, args.style)
            f += 20
            if args.shot_every and f % args.shot_every == 0:
                emu.screenshot(os.path.join(args.scratch, f"s1_{tag}_f{f:06d}.png"))
            b = frag2(emu)
            if b and f % 200 == 0:
                info = {"mode": emu.read16(b + 0xFA2A), "humans": emu.read16(b + 0xFA2C),
                        "difficulty": emu.read16(b + 0xFA38), "target": emu.read16(b + 0xFA3A),
                        "stars": emu.read(b + 0xFA40, 8).hex(), "played": emu.read(b + 0xFA50, 18).hex()}
            if emu.read32(STATE) != KIDS_CLUB:
                notes.append(f"left Kids Club at frame {emu.frame}")
                break
        last = len(emu.dma_log)
        if emu.read32(STATE) != KIDS_CLUB:
            cut = emu.frame - 20
            while last and emu.dma_log[last - 1][0] >= cut:
                last -= 1
        ext = extents_from_log(emu.dma_log, 0, last)
        doc = save_trace(os.path.join(args.out, f"{tag}.json"), tag, "s1_v10", ext, emu.frame, notes,
                         {"script": args.script, "final_state": info, "video": not args.no_video})
    os.remove(rom)
    print(tag, "frames", doc["frames"], "bytes", doc["bytes"], info, notes)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("kind", choices=["game", "flow"])
    ap.add_argument("--rom", required=True)
    ap.add_argument("--emu-dir", default=None)
    ap.add_argument("--out", required=True, help="directory for trace JSON files")
    ap.add_argument("--scratch", default=None, help="where the patched scratch ROM and screenshots go")
    ap.add_argument("--case", type=int, choices=sorted(CASES), default=1)
    ap.add_argument("--humans", default="1234", help="ports with a human, e.g. 1, 13, 1234, 0 for none")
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
    args = ap.parse_args()
    args.scratch = args.scratch or args.out
    os.makedirs(args.scratch, exist_ok=True)
    (run_game if args.kind == "game" else run_flow)(args)


if __name__ == "__main__":
    main()
