#!/usr/bin/env python3
"""Trace the cartridge reads of one Stadium 2 (USA) scenario.

Scenarios
  game   start one mini-game directly through the launcher's demo path with
         chosen mode, human mask and COM level (docs/findings/stadium2.md)
         and mash buttons. Free play repeats the game through its "Play
         again" end menu until --frames; Champion mode stops --tail frames
         after the game returns to the launcher.
  flow   boot straight to the mini-game top menu and drive the real menus
         with a token script, then keep mashing for --frames frames.

Every scenario runs with the 4 MB heap patch, because that is how the
combined ROM runs Stadium 2. Output: one JSON per scenario with merged
[start, end) ROM extents (offsets only).

  tools/trace_s2.py game --rom s2.z64 --emu-dir emu --out traces/s2 \
        --game 5 --mask 1 --mode 0 --level 1
"""

from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import (  # noqa: E402  # noqa: E402
    C_DOWN,
    C_LEFT,
    C_RIGHT,
    C_UP,
    D_DOWN,
    D_LEFT,
    D_RIGHT,
    D_UP,
    START,
    A,
    B,
    Emulator,
    Z,
    stick,
)
from trace_common import (  # noqa: E402
    extents_from_log,
    fill_hits,
    load_fill,
    patched_rom,
    save_trace,
)

CTX = 0x801291E0
STATE = 0x8009DE94
FRAGS = 0x800CC630  # loaded-module table, {vaddr, size} per index (module id - 0x810)
NAMES = [
    "golbat",
    "topsy_turvy",
    "clear_cut",
    "furret",
    "barrier_ball",
    "pichu",
    "rampage_rollout",
    "stampede",
    "togepi",
    "delibird",
    "egg_emergency",
    "eevee",
]


def rom_off(vaddr):
    return vaddr - 0x80000400 + 0x1000


BASE = [
    (rom_off(0x80003340), 0x0C01E858, 0x3C020040),  # heap pinned to 4 MB
    (rom_off(0x80065B88), 0x0C01933A, 0x00000000),  # skip intro
    (rom_off(0x80065B94), 0x24040001, 0x2404000A),  # boot to mini-game mode
]
LOOP_MENU = [(rom_off(0x80065128), 0x24040003, 0x2404000A)]


def mash(emu, humans, f, style):
    for p in humans:
        if style == 0:
            keys = A | (stick(0, 75) if (f // 20) % 2 else stick(0, -75))
        elif style == 1:
            keys = A | (stick(75, 0) if (f // 20) % 2 else stick(-75, 0))
            if (f // 20) % 3 == 0:
                keys |= B
        elif style == 2:
            keys = (A if (f // 20) % 2 else B | Z) | stick(
                75 if (f // 40) % 2 else -75, 75 if (f // 80) % 2 else -75
            )
            if (f // 20) % 4 == 0:
                keys |= (C_LEFT, C_RIGHT, C_UP, C_DOWN)[(f // 80) % 4]
        elif style == 4:  # menu-safe: lone A, then lone left/right
            keys = A if (f // 20) % 2 else stick(75 if (f // 40) % 2 else -75, 0)
        else:
            keys = 0
        emu.set_keys(p, keys)
    emu.run_frames(4)
    for p in range(4):
        emu.set_keys(p, 0)
    emu.run_frames(16)


def ctx_info(emu):
    return {
        "mode": emu.read8(CTX + 0x2180),
        "level": emu.read8(CTX + 0x2181),
        "mask": emu.read8(CTX + 0x2182),
        "game": emu.read8(CTX + 0x2183),
        "flow": emu.read32(CTX + 0x2184),
        "target": emu.read32(CTX + 0x2188),
        "coins": [emu.read32(CTX + 0x2190 + 0x18 * i) for i in range(4)],
        "flags": [emu.read8(CTX + 0x21A6 + 0x18 * i) for i in range(4)],
    }


def run_game(args):
    humans = [p for p in range(4) if args.mask >> p & 1]
    tag = f"game_{NAMES[args.game]}_m{args.mask:x}_mode{args.mode}_l{args.level}_s{args.style}"
    rom = os.path.join(args.scratch, f"s2_{tag}.z64")
    fills = load_fill(args.fill) if args.fill else []
    patched_rom(
        args.rom,
        rom,
        BASE
        + [
            (rom_off(0x80065120), 0x00002025, 0x24040001),  # launcher on the demo path
            (rom_off(0x80072908), 0x240D0004, 0x240D0000 | args.mode),  # mode
            (
                rom_off(0x8007290C),
                0x252A0001,
                0x24070000 | args.level,
            ),  # a3 = COM level (stored at 0x80072938)
            (rom_off(0x80072930), 0x858C5B00, 0x240C0000 | args.game),  # game id
            (rom_off(0x80072934), 0x240E000F, 0x240E0000 | args.mask),  # human mask
        ],
        fills,
    )
    notes = []
    with Emulator(rom, emu_dir=args.emu_dir, video=not args.no_video) as emu:
        # launcher saw the game return (Champion: after each game; free play: only on quit)
        results = []
        finishes = []  # shared-library "report winners" call: one per completed play

        def done(e, pc):
            results.append({"frame": e.frame, "ret": e.reg("a0") & 0xFFFFFFFF, **ctx_info(e)})
            return False

        def finished(e, pc):
            finishes.append(e.frame)
            return False

        emu.add_exec_breakpoint(0x800723FC, done)
        emu.run_frames(300)
        lib = emu.read32(FRAGS + (0x87F - 0x810) * 8)
        if lib:
            emu.add_exec_breakpoint(lib + 0xA098, finished)
        else:
            notes.append("shared library 0x87F not loaded at frame 300")
        emu.run_frames(120)
        start_info = ctx_info(emu)
        f = 0
        tail = None
        # START leaves the instruction screen. Pressed during play it opens the
        # pause menu, so every START is followed by a lone A (no stick), which
        # picks the default "Continue". In free play the end menu's default is
        # "Play again", so the game repeats until the frame budget is used up.
        arm, tries, seen = 0, 0, 0
        while f < args.frames:
            if len(finishes) > seen:  # a play just ended: banner, end menu, reload
                seen, arm, tries = len(finishes), f + 360, 0
            if f >= arm:
                emu.press(START, hold=4, after=26)
                emu.press(A, hold=4, after=26)
                f += 60
                tries += 1
                arm = f + (180 if tries < 3 else 3000)
            else:
                mash(emu, humans or [0], f, args.style if humans else 3)
                f += 20
            if (not humans or args.style == 3) and f % 100 < 20:
                emu.press(A, hold=4, after=0)  # idle 1P pad: nudge text boxes and menus
            if args.shot_every and f % args.shot_every < 20:
                emu.screenshot(os.path.join(args.scratch, f"s2_{tag}_f{f:06d}.png"))
            if results and tail is None:
                tail = f + args.tail
            if tail is not None and f >= tail:
                break
        if not finishes:
            notes.append(f"no play finished within {args.frames} frames")
        if args.mode == 1 and not results:
            notes.append("Champion-mode game did not return to the launcher")
        ext = extents_from_log(emu.dma_log)
        hi = max((ram + ln for _, _, ram, ln, _, _, _ in emu.dma_log), default=0)
        if args.shot:
            emu.screenshot(os.path.join(args.scratch, f"s2_{tag}.png"))
        doc = save_trace(
            os.path.join(args.out, f"{tag}.json"),
            tag,
            "s2_usa",
            ext,
            emu.frame,
            notes,
            {
                "game": args.game,
                "mask": args.mask,
                "mode": args.mode,
                "level": args.level,
                "start": start_info,
                "plays_finished": finishes,
                "results": results,
                "highest_dma_target": f"{hi:#x}",
                "video": not args.no_video,
                "filled": bool(fills),
                "fill_hits": fill_hits(ext, fills),
            },
        )
    os.remove(rom)
    print(tag, "fill_hits", doc["fill_hits"])
    print(
        tag,
        "frames",
        doc["frames"],
        "bytes",
        doc["bytes"],
        "plays",
        finishes,
        "ret",
        [r["ret"] for r in results],
        notes,
    )


BTN = {
    "A": A,
    "B": B,
    "S": START,
    "Z": Z,
    "U": stick(0, 80),
    "D": stick(0, -80),
    "L": stick(-80, 0),
    "R": stick(80, 0),
    "DU": D_UP,
    "DD": D_DOWN,
    "DL": D_LEFT,
    "DR": D_RIGHT,
}


def run_flow(args):
    """--script tokens: A B S Z U D L R (port 1); a digit prefix picks the port
    (2A); wN waits N frames; mN mashes N frames with the --mask ports; play
    waits for a game to load, starts it and mashes until it reports its
    winners (+300 frames); shot saves a screenshot; info prints the context.
    After the script the driver mashes for --frames frames and presses START
    (then a lone A) whenever a mini-game module has been loaded."""
    tag = f"flow_{args.name}"
    rom = os.path.join(args.scratch, f"s2_{tag}.z64")
    fills = load_fill(args.fill) if args.fill else []
    patched_rom(args.rom, rom, (BASE + LOOP_MENU) if not args.stock else BASE[:1], fills)
    humans = [p for p in range(4) if args.mask >> p & 1]
    notes = []
    with Emulator(rom, emu_dir=args.emu_dir, video=not args.no_video) as emu:
        results, finishes, games = [], [], []
        lib_bp = []

        def done(e, pc):
            results.append({"frame": e.frame, "ret": e.reg("a0") & 0xFFFFFFFF, **ctx_info(e)})
            return False

        def on_load_ret(e, pc):
            # return of the module loader: v0 = load address. Watch the shared
            # library's "report winners" entry wherever it lands.
            if pending and pending.pop() == 0x87F:
                addr = (e.reg("v0") + 0xA098) & 0xFFFFFFFF
                if addr not in lib_bp:
                    lib_bp.append(addr)
                    e.add_exec_breakpoint(addr, lambda e2, pc2: finishes.append(e2.frame) and False)
            return False

        pending = []

        def on_load(e, pc):
            mod = (e.reg("a0") & 0xFFFF) + 0x810
            pending.append(mod)
            if 0x860 <= mod <= 0x86B:
                games.append((e.frame, mod))
            return False

        emu.add_exec_breakpoint(0x800723FC, done)
        emu.add_exec_breakpoint(0x800047F8, on_load)
        emu.add_exec_breakpoint(0x80004844, on_load_ret)
        emu.run_frames(args.boot_frames)

        def start_step():
            emu.press(START, hold=4, after=26)
            emu.press(A, hold=4, after=26)

        n = 0
        for tok in args.script.split():
            if tok[0] in "wm" and tok[1:].isdigit():
                if tok[0] == "w":
                    emu.run_frames(int(tok[1:]))
                else:
                    for f in range(0, int(tok[1:]), 20):
                        mash(emu, humans, f, args.style)
            elif tok == "play":
                g0, f0 = len(games), len(finishes)
                for _ in range(60):
                    if len(games) > g0:
                        break
                    emu.run_frames(20)
                emu.run_frames(300)
                start_step()
                for f in range(0, 12000, 20):
                    if len(finishes) > f0:
                        break
                    mash(emu, humans, f, args.style)
                else:
                    notes.append(f"play token: no finish by frame {emu.frame}")
                emu.run_frames(300)
            elif tok == "shot":
                emu.screenshot(os.path.join(args.scratch, f"s2_{tag}_{n:02d}.png"))
                n += 1
            elif tok == "info":
                print(emu.frame, ctx_info(emu))
            else:
                port = 0
                if tok[0].isdigit():
                    port = int(tok[0]) - 1
                    tok = tok[1:]
                emu.press(BTN[tok], port=port, hold=5, after=args.step)
        f = 0
        seen, arm, tries = len(games), None, 0
        while f < args.frames:
            if len(games) > seen:
                seen, arm, tries = len(games), f + 300, 0
            if arm is not None and f >= arm:
                start_step()
                f += 60
                tries += 1
                arm = f + 180 if tries < 3 else None
            else:
                mash(emu, humans, f, args.style)
                f += 20
            if args.nudge and f % args.nudge < 20:
                emu.press(A, hold=4, after=0)
            if args.shot_every and f % args.shot_every < 20:
                emu.screenshot(os.path.join(args.scratch, f"s2_{tag}_f{f:06d}.png"))
            if args.stop_after and len(results) >= args.stop_after:
                args.stop_after = 0
                f = max(f, args.frames - args.tail)
        ext = extents_from_log(emu.dma_log)
        hi = max((ram + ln for _, _, ram, ln, _, _, _ in emu.dma_log), default=0)
        doc = save_trace(
            os.path.join(args.out, f"{tag}.json"),
            tag,
            "s2_usa",
            ext,
            emu.frame,
            notes,
            {
                "script": args.script,
                "mask": args.mask,
                "style": args.style,
                "stock_boot": args.stock,
                "games_loaded": [[fr, f"{m:#x}"] for fr, m in games],
                "plays_finished": finishes,
                "results": results,
                "final": ctx_info(emu),
                "state": emu.read32(STATE),
                "highest_dma_target": f"{hi:#x}",
                "video": not args.no_video,
                "filled": bool(fills),
                "fill_hits": fill_hits(ext, fills),
            },
        )
    os.remove(rom)
    print(tag, "fill_hits", doc["fill_hits"])
    print(
        tag,
        "frames",
        doc["frames"],
        "bytes",
        doc["bytes"],
        "games",
        [f"{m:#x}" for _, m in games],
        "finished",
        len(finishes),
        "returns",
        [r["ret"] for r in results],
        doc["final"],
        notes,
    )


def main():
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("kind", choices=["game", "flow"])
    ap.add_argument("--rom", required=True)
    ap.add_argument("--emu-dir", default=None)
    ap.add_argument("--out", required=True)
    ap.add_argument("--scratch", default=None)
    ap.add_argument("--game", type=int, default=5)
    ap.add_argument(
        "--mask", type=lambda s: int(s, 0), default=1, help="human bitmask, bit i = port i+1"
    )
    ap.add_argument("--mode", type=int, default=0, help="0 free play, 1 Champion")
    ap.add_argument("--level", type=int, default=1, help="COM level byte")
    ap.add_argument("--style", type=int, default=0)
    ap.add_argument("--frames", type=int, default=6000)
    ap.add_argument("--tail", type=int, default=900, help="frames to keep running after the result")
    ap.add_argument("--no-video", action="store_true")
    ap.add_argument(
        "--fill",
        default=None,
        help="tables/s2_reclaim.json: overwrite its tier A spans with a pattern",
    )
    ap.add_argument("--shot", action="store_true")
    ap.add_argument("--name", default="x")
    ap.add_argument("--script", default="")
    ap.add_argument("--boot-frames", type=int, default=450)
    ap.add_argument("--step", type=int, default=60)
    ap.add_argument("--shot-every", type=int, default=0)
    ap.add_argument("--nudge", type=int, default=0, help="press A on port 1 every N frames")
    ap.add_argument(
        "--stock",
        action="store_true",
        help="flow: unmodified boot (title, main menu) with only the 4 MB heap patch",
    )
    ap.add_argument(
        "--stop-after", type=int, default=0, help="stop --tail frames after this many games"
    )
    args = ap.parse_args()
    args.scratch = args.scratch or args.out
    os.makedirs(args.scratch, exist_ok=True)
    (run_game if args.kind == "game" else run_flow)(args)


if __name__ == "__main__":
    main()
