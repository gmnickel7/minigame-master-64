"""Build and place the Stadium 2 engine-side payload (payload/src/s2).

The payload is linked at RESIDENT_S2_BASE (payload/include/control_block.h)
and is part of the "resident" image that the Stadium 2 boot hook
(tables/s2_hooks.json, "s2_bootstrap") copies from ROM to Expansion Pak
memory once per power-on:

    resident image, RESIDENT_SIZE bytes at ROM RESIDENT_ROM of the Stadium 2 image
      +0x0000  switcher            -> 0x807F0000
      +0x3000  Stadium 1 payload   -> 0x807F3000
      +0x5000  Stadium 2 payload   -> 0x807F5000   (this module)

The hooks in tables/s2_hooks.json jump to fixed slots at the start of the
payload, so they must only be applied to a ROM that also carries this blob.

Nothing here is game data; the blob is compiled from this project's sources.
"""

from __future__ import annotations

import os
import shutil
import subprocess

from . import payload

RESIDENT_BASE = 0x807F0000
RESIDENT_SIZE = 0xC000
RESIDENT_ROM = 0x3FF0000  # inside Stadium 2's trailing 0xFF padding;
# hard-coded in the "s2_bootstrap" hook
S2_PAYLOAD_BASE = 0x807F5000  # RESIDENT_S2_BASE
# RESIDENT_END minus the select screen's scratch (SEL_SCRATCH,
# payload/include/control_block.h), which the menu blob fills at set-up
S2_PAYLOAD_LIMIT = 0x807FBA00
S2_PAYLOAD_MARKER = b"S2MG"  # at +0x38 of the blob
SYMS = "../tables/s2_usa_symbols.ld"


def build_engine(name: str, base: int, defines: tuple[str, ...] = ()) -> payload.Payload:
    """Compile payload/src/<name> against the Stadium 2 symbols, linked at `base`."""
    if payload.PREBUILT:
        if defines:
            raise payload.PayloadError("prebuilt payloads cannot take -D defines")
        return payload.load(name)
    cross = os.environ.get("CROSS", "mips-linux-gnu-")
    if shutil.which(cross + "gcc") is None or shutil.which("make") is None:
        raise payload.PayloadError(
            "building the Stadium 2 payload needs a MIPS compiler "
            "(Debian/Ubuntu: apt install gcc-mips-linux-gnu make)"
        )
    cmd = [
        "make",
        "-C",
        str(payload.PAYLOAD_DIR),
        "engine",
        "NAME=" + name,
        "BASE=0x%08X" % base,
        "SYMS=" + SYMS,
        "CROSS=" + cross,
    ]
    if defines:
        cmd.append("EXTRA_CFLAGS=" + " ".join("-D" + d for d in defines))
    payload.BUILD_DIR.mkdir(parents=True, exist_ok=True)
    with open(payload.BUILD_DIR / ".lock", "w") as lock:
        _lock(lock)  # parallel test runs share the build directory
        # Objects do not depend on BASE or the -D flags, so always start clean.
        shutil.rmtree(payload.BUILD_DIR / name, ignore_errors=True)
        for ext in (".elf", ".bin", ".sym", ".map"):
            (payload.BUILD_DIR / (name + ext)).unlink(missing_ok=True)
        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode != 0:
            raise payload.PayloadError(
                "payload %s: build failed:\n%s%s" % (name, proc.stdout, proc.stderr)
            )
        return payload.load(name)


def _lock(handle) -> None:
    try:
        import fcntl
    except ImportError:  # Windows: single builds only
        return
    fcntl.flock(handle, fcntl.LOCK_EX)


def build(defines: tuple[str, ...] = ()) -> payload.Payload:
    """Compile payload/src/s2 and return the checked blob with its symbols."""
    blob = build_engine("s2", S2_PAYLOAD_BASE, defines)
    check(blob)
    return blob


def check(blob: payload.Payload) -> None:
    end = blob.symbols.get("payload_end", S2_PAYLOAD_BASE + len(blob.data))
    if end > S2_PAYLOAD_LIMIT or S2_PAYLOAD_BASE + len(blob.data) > S2_PAYLOAD_LIMIT:
        raise payload.PayloadError("Stadium 2 payload is larger than its resident span")
    if blob.symbols.get("s2_payload_table") != S2_PAYLOAD_BASE:
        raise payload.PayloadError("Stadium 2 payload is linked at the wrong address")
    if blob.data[0x38:0x3C] != S2_PAYLOAD_MARKER:
        raise payload.PayloadError("Stadium 2 payload has no jump table")


def place_in_resident(resident: bytearray, blob: payload.Payload) -> None:
    """Write the blob at its offset of a resident image (RESIDENT_SIZE bytes)."""
    if len(resident) != RESIDENT_SIZE:
        raise payload.PayloadError("resident image has the wrong size")
    check(blob)
    at = S2_PAYLOAD_BASE - RESIDENT_BASE
    resident[at : at + len(blob.data)] = blob.data


def place_resident(image: bytearray, resident: bytes, base: int = 0) -> None:
    """Write a resident image into a Stadium 2 image that starts at `base`.

    The span must still be the original 0xFF padding."""
    lo = base + RESIDENT_ROM
    span = image[lo : lo + RESIDENT_SIZE]
    if span.count(0xFF) != len(span):
        raise payload.PayloadError("the ROM span for the resident image is not padding")
    image[lo : lo + len(resident)] = resident


# --- build-time configuration --------------------------------------------------
# Stadium 1 (USA v1.0, z64 order): the Kids Club text holds the nine game names
# in selector order (= launcher ids 12..20), NUL-terminated, right after the
# COM level names.  Checked by fingerprint, so no game text lives here.
S1_NAMES_ROM = 0x791B90
S1_NAMES_SHA1 = "fe76bfd2eb40760dee891418c56e71ef52f453ad"  # the 9 names with their NULs
S1_NAME_SIZE = 32  # s2.h S1_NAME_SIZE
S2_FOREIGN_COUNT = 9
S2_GAMES_MAX = 21


def s1_game_names(s1_z64: bytes) -> list[bytes]:
    """The nine Stadium 1 game names (ids 12..20), restyled the way Stadium 2
    writes its own (FURRET's FROLIC): "'S " -> "'s "."""
    block = s1_z64[S1_NAMES_ROM : S1_NAMES_ROM + 0x100]
    names = block.split(b"\0")[:S2_FOREIGN_COUNT]
    joined = b"\0".join(names) + b"\0"
    import hashlib

    if len(names) != S2_FOREIGN_COUNT or hashlib.sha1(joined).hexdigest() != S1_NAMES_SHA1:
        raise payload.PayloadError("Stadium 1 game names not found where expected (v1.0 only)")
    out = []
    for n in names:
        n = n.replace(b"'S ", b"'s ")
        if len(n) >= S1_NAME_SIZE:
            raise payload.PayloadError("Stadium 1 game name too long")
        out.append(n)
    return out


def configure(
    blob: payload.Payload,
    s1_z64: bytes | None = None,
    champion_games: int = 12,
    hand_pick_games: int = 12,
) -> payload.Payload:
    """Return the blob with its build-time data filled in.

    champion_games / hand_pick_games: 12 keeps Mini-Game Champion's pick exactly
    as the original; 21 lets the roulette (and the hand pick) land on Stadium 1
    games.  Use 21 only together with a select screen that can show ids 12..20
    (select-page).  s1_z64: the user's Stadium 1 ROM, for the tie-break quiz
    header of Stadium 1 games (without it the original text is shown)."""
    for n in (champion_games, hand_pick_games):
        if n not in (12, S2_GAMES_MAX):
            raise payload.PayloadError("games must be 12 or 21")
    if hand_pick_games > champion_games:
        raise payload.PayloadError("hand pick cannot have more games than the roulette")
    data = bytearray(blob.data)

    def put(sym: str, raw: bytes) -> None:
        at = blob.symbols[sym] - S2_PAYLOAD_BASE
        data[at : at + len(raw)] = raw

    put("s2_cfg_champion_games", bytes([champion_games]))
    put("s2_cfg_hand_pick_games", bytes([hand_pick_games]))
    if s1_z64 is not None:
        table = b"".join(n.ljust(S1_NAME_SIZE, b"\0") for n in s1_game_names(s1_z64))
        put("s2_s1_game_names", table)
    return payload.Payload(blob.name, bytes(data), dict(blob.symbols))


def set_quiz_file(blob: payload.Payload, start: int, end: int) -> payload.Payload:
    """Return the blob with the cartridge range of the Gen 1 question file
    (s2_quiz_gen1_rom = {start, end}) filled in.  The quiz file hook reads it
    when Quiz for All runs with GEN 1 QUIZ picked; {0, 0} keeps Stadium 2's
    own file (docs/findings/quiz.md)."""
    if not 0 < start < end <= 0x4000000 or start % 2:
        raise payload.PayloadError("bad question file range 0x%X..0x%X" % (start, end))
    data = bytearray(blob.data)
    at = blob.symbols["s2_quiz_gen1_rom"] - S2_PAYLOAD_BASE
    data[at : at + 8] = start.to_bytes(4, "big") + end.to_bytes(4, "big")
    return payload.Payload(blob.name, bytes(data), dict(blob.symbols))
