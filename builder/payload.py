"""Locate (and if needed build) the compiled payloads in payload/build/."""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from .hooks import load_symbols

REPO = Path(__file__).resolve().parent.parent
PAYLOAD_DIR = REPO / "payload"
BUILD_DIR = PAYLOAD_DIR / "build"
# Set by use_prebuilt(): load ready-made blobs instead of running make.  The
# patcher app ships them (compiled from payload/ by tools/prebuild_payloads.py)
# because Windows has no MIPS compiler.  Unset, nothing changes.
PREBUILT = False

# Every file the builder loads from BUILD_DIR.
PREBUILT_FILES = (
    "switcher.bin",
    "switcher.sym",
    "s1.bin",
    "s1.sym",
    "s1.ovl",
    "nopak.bin",
    "nopak.sym",
    "s2.bin",
    "s2.sym",
    "s2menu.bin",
    "s2menu.sym",
)


class PayloadError(Exception):
    pass


@dataclass(frozen=True)
class Payload:
    name: str
    data: bytes
    symbols: dict[str, int]

    @property
    def sha1(self) -> str:
        return hashlib.sha1(self.data).hexdigest()


def _stale(target: Path) -> bool:
    if not target.exists():
        return True
    stamp = target.stat().st_mtime
    for sub in ("src", "include", "ld"):
        for path in (PAYLOAD_DIR / sub).rglob("*"):
            if path.is_file() and path.stat().st_mtime > stamp:
                return True
    return (PAYLOAD_DIR / "Makefile").stat().st_mtime > stamp


def use_prebuilt(directory: str | Path) -> None:
    """Load payloads from `directory` (holding PREBUILT_FILES) and never compile."""
    global BUILD_DIR, PREBUILT
    directory = Path(directory)
    missing = [name for name in PREBUILT_FILES if not (directory / name).is_file()]
    if missing:
        raise PayloadError(
            f"prebuilt payloads in {directory} are incomplete: " + ", ".join(missing)
        )
    BUILD_DIR = directory
    PREBUILT = True


def build(force: bool = False) -> None:
    """Run make in payload/ when the blobs are missing or older than the sources."""
    target = BUILD_DIR / "switcher.bin"
    if PREBUILT:
        return
    if not force and not _stale(target):
        return
    cross = os.environ.get("CROSS", "mips-linux-gnu-")
    if shutil.which(cross + "gcc") is None or shutil.which("make") is None:
        if target.exists():
            return  # use what is there
        raise PayloadError(
            "the payload has not been built and no MIPS compiler was found.\n"
            f"  Install one (Debian/Ubuntu: apt install gcc-mips-linux-gnu make) and run\n"
            f"  make -C {PAYLOAD_DIR}\n"
            "  or set CROSS to your toolchain prefix (for example mips64-elf-)."
        )
    proc = subprocess.run(
        ["make", "-C", str(PAYLOAD_DIR), "CROSS=" + cross], capture_output=True, text=True
    )
    if proc.returncode != 0:
        raise PayloadError("payload build failed:\n" + proc.stdout + proc.stderr)


def load(name: str) -> Payload:
    blob = BUILD_DIR / f"{name}.bin"
    sym = BUILD_DIR / f"{name}.sym"
    if not blob.exists() or not sym.exists():
        raise PayloadError(f"payload {name} is missing; run make -C {PAYLOAD_DIR}")
    return Payload(name, blob.read_bytes(), load_symbols(sym))


def load_overlay(name: str) -> bytes:
    """The code of payload `name`'s *_ovl.c files (ld/engine.ld), b"" if none."""
    path = BUILD_DIR / f"{name}.ovl"
    if not path.exists():
        raise PayloadError(f"payload {name} overlay is missing; run make -C {PAYLOAD_DIR}")
    return path.read_bytes()
