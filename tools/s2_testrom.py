#!/usr/bin/env python3
"""Build a Stadium 2-only test ROM with the Stadium 2 hooks and payload.

    python3 tools/s2_testrom.py STADIUM2_ROM OUT.z64 [options]

The output is the user's Stadium 2 image (64 MiB) with tables/s2_hooks.json
applied, a resident image at its ROM offset and the header checksum
recomputed.  The resident image holds the real Stadium 2 payload
(payload/src/s2) and, in place of the switcher, the TEST-ONLY stand-in from
payload/src/s2_standin.  It is for the emulator tests in tools/s2_tests.py
and is never part of a release; write it outside the repository.

Guest test (the stand-in plants a guest call before the payload looks):
    --guest GAME --ports HCCC --diff 1 --mode 1
        GAME 0..11; ports: one letter per port, H human, C computer, N nobody
Host test (what the stand-in's switcher_guest_call does):
    --call fake --winners 0100 [--status 3]      return this result at once
    --call native --native-game 5                run a native Stadium 2 game
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from builder import crc, hooks, rom, s2_payload  # noqa: E402

STADIUM2_SHA1 = "d8343e69a7dc63b869cf6361d87cde64444281d3"
STANDIN_BASE = 0x807F0000
STANDIN_LIMIT = 0x807F3000
CONFIG_OFFSET = 0xC0  # SWITCHER_CONFIG - SWITCHER_BASE
PORT_CODE = {"N": 0, "H": 1, "C": 2}


def standin_config(
    guest: int | None = None,
    ports: str = "HCCC",
    diff: int = 1,
    mode: int = 1,
    call: str = "fake",
    status: int = 3,
    winners: str = "0000",
    native_game: int = 5,
    cold_boot_returns: bool = False,
) -> bytes:
    cfg = bytearray(0x20)
    if guest is not None:
        cfg[0] = 1
        cfg[1] = guest
    cfg[2] = mode
    cfg[3] = diff
    cfg[4:8] = bytes(PORT_CODE[c] for c in ports.upper())
    cfg[8] = {"fake": 0, "native": 1}[call]
    cfg[9] = status & 0xFF
    cfg[10] = native_game
    cfg[11] = int(cold_boot_returns)
    cfg[12:16] = bytes(int(c) for c in winners)
    return bytes(cfg)


def build(
    src: str,
    out: str,
    config: bytes = bytes(0x20),
    only: set[str] | None = None,
    s1: str | None = None,
    champion_games: int = 12,
    hand_pick_games: int = 12,
) -> dict:
    out_path = Path(out).resolve()
    if REPO in out_path.parents:
        raise SystemExit("refusing to write a ROM inside the repository")
    image = bytearray(rom.to_z64(Path(src).read_bytes()))
    if rom.sha1(bytes(image)) != STADIUM2_SHA1:
        raise SystemExit("not Pokemon Stadium 2 (USA)")

    blob = s2_payload.build()
    s1_img = rom.to_z64(Path(s1).read_bytes()) if s1 else None
    blob = s2_payload.configure(blob, s1_img, champion_games, hand_pick_games)
    standin = s2_payload.build_engine("s2_standin", STANDIN_BASE)
    if standin.symbols["payload_end"] > STANDIN_LIMIT:
        raise SystemExit("stand-in switcher is too large")
    resident = bytearray(s2_payload.RESIDENT_SIZE)
    resident[: len(standin.data)] = standin.data
    resident[CONFIG_OFFSET : CONFIG_OFFSET + len(config)] = config
    s2_payload.place_in_resident(resident, blob)

    table = hooks.load_table(REPO / "tables" / "s2_hooks.json")
    if only is not None:
        table = hooks.HookTable(
            table.rom, table.path, tuple(h for h in table.hooks if h.name in only)
        )
    names = hooks.apply_table(image, table, blob.symbols)
    s2_payload.place_resident(image, bytes(resident))
    crc1, crc2 = crc.write_checksum(image)
    out_path.write_bytes(image)
    return {
        "hooks": names,
        "payload_size": len(blob.data),
        "payload_end": blob.symbols["payload_end"],
        "symbols": blob.symbols,
        "standin_symbols": standin.symbols,
        "crc": (crc1, crc2),
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("stadium2")
    ap.add_argument("out")
    ap.add_argument("--guest", type=int, help="guest test: Stadium 2 game 0..11")
    ap.add_argument("--ports", default="HCCC")
    ap.add_argument("--diff", type=int, default=1)
    ap.add_argument("--mode", type=int, default=1)
    ap.add_argument("--call", choices=("fake", "native"), default="fake")
    ap.add_argument("--status", type=int, default=3)
    ap.add_argument("--winners", default="0000")
    ap.add_argument("--native-game", type=int, default=5)
    ap.add_argument("--only", help="comma-separated hook names to apply")
    ap.add_argument("--s1", help="Stadium 1 ROM: Stadium 1 game names for the quiz header")
    ap.add_argument("--champion-games", type=int, default=12, choices=(12, 21))
    ap.add_argument("--hand-pick-games", type=int, default=12, choices=(12, 21))
    args = ap.parse_args()
    cfg = standin_config(
        args.guest,
        args.ports,
        args.diff,
        args.mode,
        args.call,
        args.status,
        args.winners,
        args.native_game,
    )
    info = build(
        args.stadium2,
        args.out,
        cfg,
        set(args.only.split(",")) if args.only else None,
        args.s1,
        args.champion_games,
        args.hand_pick_games,
    )
    print("hooks: " + ", ".join(info["hooks"]))
    print(
        "payload: %d bytes, 0x%08X..0x%08X"
        % (info["payload_size"], s2_payload.S2_PAYLOAD_BASE, info["payload_end"])
    )
    print("crc: %08X %08X" % info["crc"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
