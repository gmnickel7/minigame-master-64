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
RESIDENT_ROM = 0x3FF0000         # inside Stadium 2's trailing 0xFF padding;
                                 # hard-coded in the "s2_bootstrap" hook
S2_PAYLOAD_BASE = 0x807F5000     # RESIDENT_S2_BASE
S2_PAYLOAD_LIMIT = 0x807FC000    # RESIDENT_END
S2_PAYLOAD_MARKER = b"S2MG"      # at +0x38 of the blob
SYMS = "../tables/s2_usa_symbols.ld"


def build_engine(name: str, base: int, defines: tuple[str, ...] = ()) -> payload.Payload:
    """Compile payload/src/<name> against the Stadium 2 symbols, linked at `base`."""
    cross = os.environ.get("CROSS", "mips-linux-gnu-")
    if shutil.which(cross + "gcc") is None or shutil.which("make") is None:
        raise payload.PayloadError(
            "building the Stadium 2 payload needs a MIPS compiler "
            "(Debian/Ubuntu: apt install gcc-mips-linux-gnu make)")
    cmd = ["make", "-C", str(payload.PAYLOAD_DIR), "engine", "NAME=" + name,
           "BASE=0x%08X" % base, "SYMS=" + SYMS, "CROSS=" + cross]
    if defines:
        cmd.append("EXTRA_CFLAGS=" + " ".join("-D" + d for d in defines))
    payload.BUILD_DIR.mkdir(parents=True, exist_ok=True)
    with open(payload.BUILD_DIR / ".lock", "w") as lock:
        _lock(lock)       # parallel test runs share the build directory
        # Objects do not depend on BASE or the -D flags, so always start clean.
        shutil.rmtree(payload.BUILD_DIR / name, ignore_errors=True)
        for ext in (".elf", ".bin", ".sym", ".map"):
            (payload.BUILD_DIR / (name + ext)).unlink(missing_ok=True)
        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode != 0:
            raise payload.PayloadError("payload %s: build failed:\n%s%s"
                                       % (name, proc.stdout, proc.stderr))
        return payload.load(name)


def _lock(handle) -> None:
    try:
        import fcntl
    except ImportError:      # Windows: single builds only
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
    resident[at:at + len(blob.data)] = blob.data


def place_resident(image: bytearray, resident: bytes, base: int = 0) -> None:
    """Write a resident image into a Stadium 2 image that starts at `base`.

    The span must still be the original 0xFF padding."""
    lo = base + RESIDENT_ROM
    span = image[lo:lo + RESIDENT_SIZE]
    if span.count(0xFF) != len(span):
        raise payload.PayloadError("the ROM span for the resident image is not padding")
    image[lo:lo + len(resident)] = resident
