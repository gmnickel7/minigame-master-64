"""Everything the patcher app does, without any window: check ROMs, build, report.

The app (patcher/app.py) only draws; this module is what the tests drive.  It
calls the same builder as build.py, so the output is byte-identical to a
command-line build of the same commit.
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import sys
import time
import traceback
from dataclasses import dataclass, field
from pathlib import Path

APP_NAME = "Minigame Master 64"
OUTPUT_NAME = "Minigame Master 64.z64"
ROM_SUFFIXES = (".z64", ".v64", ".n64", ".rom", ".bin")
# Bigger files are never ROMs of these games (Stadium 2 is 64 MiB).
MAX_ROM_BYTES = 0x4000000


def resource_root() -> Path:
    """The repository (from source) or the unpacked bundle (frozen app)."""
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).resolve().parent.parent


ROOT = resource_root()
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import build as builder_cli  # noqa: E402  (the repository's build.py)
from builder import crc, payload, rom  # noqa: E402


def version() -> str:
    path = ROOT / "patcher" / "VERSION"
    try:
        return path.read_text(encoding="utf-8").strip()
    except OSError:
        return "dev"


def setup_payloads() -> str:
    """Use the payloads that ship with the app if there are any.

    Returns a one-line description for the log.  From source with a MIPS
    compiler, the builder compiles them as usual."""
    shipped = ROOT / "payloads"
    manifest = shipped / "payloads.json"
    if manifest.is_file():
        info = json.loads(manifest.read_text(encoding="utf-8"))
        for name, digest in info["files"].items():
            data = (shipped / name).read_bytes()
            if hashlib.sha1(data).hexdigest() != digest:
                raise payload.PayloadError(
                    f"bundled payload {name} is damaged; download the app again"
                )
        payload.use_prebuilt(shipped)
        return f"bundled payloads (source {info.get('commit', 'unknown')[:10]})"
    return "payloads compiled from source"


# --- input ROMs --------------------------------------------------------------

SLOT_S1 = "s1"
SLOT_S2 = "s2"
SLOT_TITLES = {SLOT_S1: "Pokémon Stadium", SLOT_S2: "Pokémon Stadium 2"}
ACCEPTED = {SLOT_S1: rom.ACCEPTED_STADIUM1, SLOT_S2: rom.ACCEPTED_STADIUM2}
ORDER_NAMES = {"z64": "big-endian .z64", "v64": "byte-swapped .v64", "n64": "little-endian .n64"}


@dataclass
class RomCheck:
    """What one file turned out to be."""

    path: str
    ok: bool  # usable for `slot`
    slot: str | None  # the slot it belongs in (None: neither)
    headline: str  # one short line for the card
    detail: str = ""  # a second line (version, byte order, or what to do)
    sha1: str = ""
    order: str = ""
    known_key: str | None = None
    rom: rom.Rom | None = field(default=None, repr=False)

    def summary(self) -> dict:
        return {
            "path": self.path,
            "ok": self.ok,
            "slot": self.slot,
            "headline": self.headline,
            "detail": self.detail,
            "sha1": self.sha1,
            "order": self.order,
            "known": self.known_key,
        }


def check_rom(path: str | Path) -> RomCheck:
    """Read `path` and say which game it is and whether the builder accepts it.

    Never raises for a bad file; the answer says what is wrong."""
    p = Path(path)
    try:
        size = p.stat().st_size
    except OSError as exc:
        return RomCheck(str(p), False, None, "Can't open this file", exc.strerror or str(exc))
    if size > MAX_ROM_BYTES or size < 0x101000:
        return RomCheck(
            str(p),
            False,
            None,
            "Not a Pokémon Stadium ROM",
            f"The file is {_size_text(size)}; these ROMs are 32 or 64 MB.",
        )
    try:
        r = rom.load_rom(p)
    except rom.RomError as exc:
        text = str(exc)
        if "not an N64 ROM" in text:
            return RomCheck(
                str(p), False, None, "Not an N64 ROM", "Choose a .z64, .v64 or .n64 file."
            )
        return RomCheck(str(p), False, None, "Can't read this file", text)
    order = ORDER_NAMES.get(r.source_order, r.source_order)
    if r.known is None:
        header = r.header
        detail = (
            f"Unrecognised dump (“{header.name}”, {header.game_code}). "
            "Only clean, unmodified dumps can be used."
        )
        return RomCheck(
            str(p),
            False,
            None,
            "Unknown or modified ROM",
            detail,
            sha1=r.sha1,
            order=r.source_order,
        )
    key = r.known.key
    slot = SLOT_S1 if key.startswith("s1") else SLOT_S2
    if key not in ACCEPTED[slot]:
        # Stadium 1 v1.2: recognised but not supported yet.
        return RomCheck(
            str(p),
            False,
            slot,
            "Pokémon Stadium v1.2 (Rev 2) isn't supported yet",
            "Use the original v1.0 release (USA). v1.2 changed two mini-games.",
            sha1=r.sha1,
            order=r.source_order,
            known_key=key,
        )
    if crc.cic6103_checksum(r.data) != crc.header_checksum(r.data):
        return RomCheck(
            str(p),
            False,
            slot,
            "This ROM's checksum is wrong",
            "The file is damaged; dump the cartridge again.",
            sha1=r.sha1,
            order=r.source_order,
            known_key=key,
        )
    title = "Pokémon Stadium (USA) v1.0" if slot == SLOT_S1 else "Pokémon Stadium 2 (USA)"
    return RomCheck(
        str(p),
        True,
        slot,
        "Verified: " + title,
        order + " · SHA-1 " + r.sha1[:12],
        sha1=r.sha1,
        order=r.source_order,
        known_key=key,
        rom=r,
    )


def _size_text(size: int) -> str:
    if size >= 1 << 20:
        return f"{size / (1 << 20):.1f} MB"
    if size >= 1 << 10:
        return f"{size / (1 << 10):.0f} KB"
    return f"{size} bytes"


def find_roms(folders: list[Path], limit: int = 40) -> dict[str, RomCheck]:
    """Look for usable ROMs in `folders` (not recursive).  Returns slot -> check."""
    found: dict[str, RomCheck] = {}
    seen = 0
    for folder in folders:
        try:
            entries = sorted(folder.iterdir())
        except OSError:
            continue
        for entry in entries:
            if seen >= limit or len(found) == 2:
                return found
            if entry.suffix.lower() not in ROM_SUFFIXES or not entry.is_file():
                continue
            try:
                size = entry.stat().st_size
            except OSError:
                continue
            if size not in (0x2000000, 0x4000000):
                continue
            seen += 1
            result = check_rom(entry)
            if result.ok and result.slot not in found:
                found[result.slot] = result
    return found


# --- building ----------------------------------------------------------------


class BuildFailed(Exception):
    pass


@dataclass
class BuildResult:
    path: str
    sha1: str
    crc1: str
    crc2: str
    seconds: float
    manifest: dict


def default_output(s1_path: str | None, s2_path: str | None) -> Path:
    for p in (s2_path, s1_path):
        if p:
            return Path(p).resolve().parent / OUTPUT_NAME
    return Path.home() / OUTPUT_NAME


def output_problem(out: Path, inputs: list[str]) -> str | None:
    """Why `out` can't be written, or None."""
    resolved = out.resolve()
    for p in inputs:
        if p and Path(p).resolve() == resolved:
            return "The output would overwrite one of your input ROMs. Choose another name."
    if resolved.suffix.lower() != ".z64":
        return "The output must be a .z64 file."
    parent = resolved.parent
    if not parent.is_dir():
        return f"The folder {parent} doesn't exist."
    if not os.access(parent, os.W_OK):
        return f"Can't write to {parent}. Choose another folder."
    try:
        builder_cli._check_out_path(resolved)
    except builder_cli.BuildError as exc:
        return str(exc).splitlines()[0]
    return None


def run_build(s1: RomCheck, s2: RomCheck, out: Path, log=print) -> BuildResult:
    """Build the release ROM to `out`.  Writes to a temporary file first and
    re-reads it, so a failed build never leaves a half-written ROM."""
    if not (s1.ok and s2.ok and s1.rom and s2.rom):
        raise BuildFailed("both ROMs must be verified first")
    problem = output_problem(out, [s1.path, s2.path])
    if problem:
        raise BuildFailed(problem)
    start = time.monotonic()
    log("Building the 64 MB image")
    try:
        image, manifest = builder_cli.build(
            s1.rom, s2.rom, layout_kind="release", log=lambda line: log(line.strip())
        )
    except Exception as exc:  # anything the builder raises ends this build, not the app
        log(traceback.format_exc())
        raise BuildFailed(f"{type(exc).__name__}: {exc}") from exc
    log(f"Writing {out.name}")
    tmp = out.with_name(out.name + ".part")
    try:
        tmp.write_bytes(image)
        written = tmp.read_bytes()
        if hashlib.sha1(written).hexdigest() != manifest["sha1"]:
            raise BuildFailed(
                "the file on disk doesn't match what was built; check the disk and try again"
            )
        os.replace(tmp, out)
    except OSError as exc:
        raise BuildFailed(f"couldn't write {out}: {exc.strerror or exc}") from exc
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass
    seconds = time.monotonic() - start
    log(f"Done in {seconds:.1f} s. SHA-1 {manifest['sha1']}")
    return BuildResult(
        str(out), manifest["sha1"], manifest["crc1"], manifest["crc2"], seconds, manifest
    )


# --- report and settings ------------------------------------------------------


def report(
    checks: dict[str, RomCheck | None],
    result: BuildResult | None,
    log_lines: list[str],
    error: str | None = None,
) -> dict:
    """A JSON-able description of this session for bug reports.  Paths, hashes,
    offsets and the log only: no game data."""
    return {
        "app": APP_NAME,
        "version": version(),
        "frozen": bool(getattr(sys, "frozen", False)),
        "payloads": "prebuilt" if payload.PREBUILT else "compiled",
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "inputs": {slot: (c.summary() if c else None) for slot, c in checks.items()},
        "result": None
        if result is None
        else {
            "path": result.path,
            "sha1": result.sha1,
            "crc1": result.crc1,
            "crc2": result.crc2,
            "seconds": round(result.seconds, 2),
            "manifest": result.manifest,
        },
        "error": error,
        "log": log_lines,
    }


def settings_path() -> Path:
    base = (
        os.environ.get("APPDATA")
        or os.environ.get("XDG_CONFIG_HOME")
        or str(Path.home() / ".config")
    )
    return Path(base) / APP_NAME / "settings.json"


def load_settings() -> dict:
    try:
        data = json.loads(settings_path().read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_settings(data: dict) -> None:
    path = settings_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    except OSError:
        pass
