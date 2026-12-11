#!/usr/bin/env python3
"""Emulator tests for the Stadium 2 payload (guest and host roles).

    python3 tools/s2_tests.py guest STADIUM2_ROM OUTDIR --game 5 --ports HCCC [--mode 1] [--diff 1]
    python3 tools/s2_tests.py guest-matrix STADIUM2_ROM OUTDIR [--games 0,1,..] [--jobs 2]

Each test builds a scratch ROM with tools/s2_testrom.py (never inside the
repository), runs it in the harness (emu dir: $M64P_EMU_DIR or ./emu) and
prints one JSON line.  Screenshots go to OUTDIR; they contain game graphics,
so OUTDIR must stay outside the repository.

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
    args = ap.parse_args()
    if REPO in Path(args.outdir).resolve().parents:
        raise SystemExit("OUTDIR must be outside the repository")
    Path(args.outdir).mkdir(parents=True, exist_ok=True)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
