"""Build the resident image: the code that lives in Expansion Pak memory.

    +0x0000  switcher            -> 0x807F0000   (payload/src/switcher*)
    +0x2800  no-Pak screen       (payload/src/nopak; at most 0x800 bytes).
                                  Only used on a 4 MB console: the installer
                                  then copies these 0x800 bytes to 0x80200000
                                  (where the blob is linked) and enters it at
                                  +0x18.  On 8 MB it is copied along unused.
    +0x3000  Stadium 1 payload   -> 0x807F3000   (payload/src/s1)
    +0x5000  Stadium 2 payload   -> 0x807F5000   (placed by its own module)
    0xC000 bytes in all, stored at one ROM offset and copied to RAM in one
    piece by the installer hook.

Nothing here is game data; the blobs are compiled from this project's
sources.  The per-engine facts come from tables/switcher_config.json.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from . import control_block, payload

REPO = Path(__file__).resolve().parent.parent
CONFIG_TABLE = REPO / "tables" / "switcher_config.json"
S1_SYMS = "../tables/s1_v10_symbols.ld"
S1_MARKER = b"S1MG"  # at +0x18 of the Stadium 1 payload
NOPAK_MARKER = b"NOPK"  # at +0x00 of the no-Pak screen
NOPAK_OFFSET = 0x2800  # in the resident image (end of the switcher span)
NOPAK_LIMIT = 0x3000
NOPAK_BASE = 0x80200000  # where the installer puts it on a 4 MB console


@dataclass(frozen=True)
class Resident:
    image: bytes  # RESIDENT_SIZE bytes
    symbols: dict[str, int]  # switcher and Stadium 1 payload symbols
    switcher: payload.Payload
    s1: payload.Payload
    rom: int  # where the installer expects the image
    extent_rom: int  # where the Stadium 1 extent table goes
    extent_rom_limit: int


def load_config() -> dict:
    with open(CONFIG_TABLE, encoding="utf-8") as fh:
        return json.load(fh)


def _int(value) -> int:
    return value if isinstance(value, int) else int(str(value), 0)


def _make(*args: str) -> None:
    cross = os.environ.get("CROSS", "mips-linux-gnu-")
    if shutil.which(cross + "gcc") is None or shutil.which("make") is None:
        raise payload.PayloadError(
            "building the payload needs a MIPS compiler and make.\n"
            "  Debian/Ubuntu: apt install gcc-mips-linux-gnu make\n"
            "  or set CROSS to your toolchain prefix (for example mips64-elf-)."
        )
    proc = subprocess.run(
        ["make", "-C", str(payload.PAYLOAD_DIR), "CROSS=" + cross, *args],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        raise payload.PayloadError("payload build failed:\n" + proc.stdout + proc.stderr)


def build_payloads() -> tuple[payload.Payload, payload.Payload]:
    """Compile the switcher and the Stadium 1 payload (always from clean objects,
    so header changes are never missed).  The no-Pak screen is built too; get it
    with payload.load("nopak") (compose() does)."""
    if payload.PREBUILT:
        return payload.load("switcher"), payload.load("s1")
    payload.BUILD_DIR.mkdir(parents=True, exist_ok=True)
    with open(payload.BUILD_DIR / ".lock", "w") as lock:
        try:
            import fcntl

            fcntl.flock(lock, fcntl.LOCK_EX)
        except ImportError:  # Windows: single builds only
            pass
        _make()
        shutil.rmtree(payload.BUILD_DIR / "s1", ignore_errors=True)
        for ext in (".elf", ".bin", ".sym", ".map", ".ovl"):
            (payload.BUILD_DIR / ("s1" + ext)).unlink(missing_ok=True)
        # the select screen's code runs where it lands with the art blob
        from . import art_s1

        _make(
            "engine",
            "NAME=s1",
            "BASE=0x%08X" % control_block.RESIDENT_S1_BASE,
            "SYMS=" + S1_SYMS,
            "OVERLAY_BASE=0x%08X" % art_s1.S1_OVL_RAM,
        )
        shutil.rmtree(payload.BUILD_DIR / "nopak", ignore_errors=True)
        _make("engine", "NAME=nopak", "BASE=0x%08X" % NOPAK_BASE, "SYMS=ld/nosyms.ld")
        return payload.load("switcher"), payload.load("s1")


def engine_records(boot_rom: dict[str, int]) -> dict[int, bytes]:
    """EngineConfig records from tables/switcher_config.json.

    `boot_rom` maps the table's engine keys ("s1_v10", "s2") to the output-ROM
    offset of that engine's 1 MiB boot segment."""
    table = load_config()
    out = {}
    for key, eng in table["engines"].items():
        if key not in boot_rom:
            continue
        out[_int(eng["engine"])] = control_block.engine_config(
            boot_rom[key],
            _int(eng["entry"]),
            _int(eng["text_start"]),
            _int(eng["text_end"]),
            _int(eng["mem_top"]),
            _int(eng["ai_dacrate"]),
            _int(eng["ai_bitrate"]),
            _int(eng["cont_lastcmd"]),
        )
    return out


def compose(
    switcher: payload.Payload, s1: payload.Payload, cb_template: bytes, engines: dict[int, bytes]
) -> Resident:
    """Put the blobs, the control block template and the configuration together."""
    cbm = control_block
    table = load_config()
    if _int(table["resident_size"]) != cbm.RESIDENT_SIZE:
        raise payload.PayloadError("switcher_config.json: resident_size is out of step")
    image = bytearray(cbm.RESIDENT_SIZE)

    sw = bytearray(switcher.data)
    sw_end = switcher.symbols.get("switcher_end", cbm.SWITCHER_BASE + len(sw))
    if (
        cbm.SWITCHER_BASE + len(sw) > cbm.SWITCHER_BASE + NOPAK_OFFSET
        or sw_end > cbm.SWITCHER_BASE + NOPAK_OFFSET
    ):
        raise payload.PayloadError("switcher is larger than its resident span")
    if (
        switcher.symbols.get("switcher_template_cb") != cbm.SWITCHER_BASE + cbm.TEMPLATE_OFFSET
        or switcher.symbols.get("switcher_config") != cbm.SWITCHER_BASE + cbm.CONFIG_OFFSET
    ):
        raise payload.PayloadError("switcher header layout is out of step with the builder")
    config = cbm.config(engines)
    for off, data, what in (
        (cbm.TEMPLATE_OFFSET, cb_template, "control block template"),
        (cbm.CONFIG_OFFSET, config, "configuration"),
    ):
        if any(sw[off : off + len(data)]):
            raise payload.PayloadError("switcher blob has no empty " + what)
        sw[off : off + len(data)] = data
    image[: len(sw)] = sw

    nopak = payload.load("nopak")
    nopak_end = nopak.symbols.get("payload_end", NOPAK_BASE + len(nopak.data))
    if (
        nopak.symbols.get("nopak_header") != NOPAK_BASE
        or nopak.data[:4] != NOPAK_MARKER
        or nopak.symbols.get("nopak_entry") != NOPAK_BASE + 0x18
    ):
        raise payload.PayloadError("no-Pak screen is not linked at its address")
    if nopak_end > NOPAK_BASE + NOPAK_LIMIT - NOPAK_OFFSET:
        raise payload.PayloadError("no-Pak screen is larger than its span")
    image[NOPAK_OFFSET : NOPAK_OFFSET + len(nopak.data)] = nopak.data

    at = cbm.RESIDENT_S1_BASE - cbm.RESIDENT_BASE
    s1_end = s1.symbols.get("payload_end", cbm.RESIDENT_S1_BASE + len(s1.data))
    if s1_end > cbm.RESIDENT_S2_BASE or cbm.RESIDENT_S1_BASE + len(s1.data) > cbm.RESIDENT_S2_BASE:
        raise payload.PayloadError("Stadium 1 payload is larger than its resident span")
    if (
        s1.symbols.get("s1_payload_table") != cbm.RESIDENT_S1_BASE
        or s1.data[0x18:0x1C] != S1_MARKER
    ):
        raise payload.PayloadError("Stadium 1 payload is not linked at its resident address")
    image[at : at + len(s1.data)] = s1.data

    symbols = dict(switcher.symbols)
    for name, value in s1.symbols.items():
        if name.startswith("s1_") and cbm.RESIDENT_S1_BASE <= value < cbm.RESIDENT_S2_BASE:
            symbols[name] = value
    return Resident(
        bytes(image),
        symbols,
        switcher,
        s1,
        _int(table["resident_rom"]),
        _int(table["extent_rom"]),
        _int(table["extent_rom_limit"]),
    )
