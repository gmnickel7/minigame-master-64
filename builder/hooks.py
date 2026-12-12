"""Apply hook tables: small, verified instruction patches to an engine image.

A hook table is a JSON file in tables/ with this shape:

    {
      "rom": "s1_v10",                    registry key the table is for
      "segments": {                       optional; "boot" is always defined
        "boot": {"vaddr": "0x80000400", "rom": "0x1000", "size": "0x100000"}
      },
      "hooks": [
        {
          "name": "dma_redirect",
          "what": "one line saying what the patch does",
          "confirmed": "how the site was confirmed (breakpoint, trace, ...)",
          "vaddr": "0x80001234", "segment": "boot",     either this pair ...
          "rom_offset": "0x1E34",                       ... or a ROM offset
          "expect":  ["0x0C000A1B", "0x00000000"],
          "replace": ["jal s1_dma_hook", "nop"],
          "enabled": true
        }
      ]
    }

Every hook lists the exact words it expects to find.  If the image holds
anything else the builder stops; it never patches bytes it does not recognise.

Replacement words are hex words, "nop", "j TARGET" or "jal TARGET", where
TARGET is a hex address or a symbol exported by a payload.  Offsets are
offsets in the *source* ROM; the caller supplies `locate` to translate them
into the output image.
"""

from __future__ import annotations

import json
import struct
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

from . import mips

BOOT_SEGMENT = {"vaddr": 0x80000400, "rom": 0x1000, "size": 0x100000}


class HookError(Exception):
    pass


def _int(value) -> int:
    if isinstance(value, int):
        return value
    return int(str(value), 0)


@dataclass(frozen=True)
class Hook:
    name: str
    what: str
    confirmed: str
    rom_offset: int
    vaddr: int | None
    expect: tuple[int, ...]
    replace: tuple[str, ...]
    enabled: bool


@dataclass(frozen=True)
class HookTable:
    rom: str
    path: str
    hooks: tuple[Hook, ...]


def _segments(doc: dict) -> dict[str, dict[str, int]]:
    segs = {"boot": dict(BOOT_SEGMENT)}
    for name, seg in (doc.get("segments") or {}).items():
        segs[name] = {k: _int(seg[k]) for k in ("vaddr", "rom", "size")}
    return segs


def parse_table(doc: dict, path: str = "<memory>") -> HookTable:
    if "rom" not in doc:
        raise HookError(f'{path}: missing "rom"')
    segs = _segments(doc)
    hooks = []
    seen = set()
    for raw in doc.get("hooks", []):
        name = raw.get("name")
        if not name or name in seen:
            raise HookError(f"{path}: hook without a unique name: {name!r}")
        seen.add(name)
        for key in ("what", "confirmed", "expect", "replace"):
            if key not in raw:
                raise HookError(f'{path}: hook {name}: missing "{key}"')
        vaddr = None
        if "rom_offset" in raw:
            rom_offset = _int(raw["rom_offset"])
            if "vaddr" in raw:
                vaddr = _int(raw["vaddr"])
        elif "vaddr" in raw:
            vaddr = _int(raw["vaddr"])
            seg_name = raw.get("segment", "boot")
            if seg_name not in segs:
                raise HookError(f"{path}: hook {name}: unknown segment {seg_name!r}")
            seg = segs[seg_name]
            if not seg["vaddr"] <= vaddr < seg["vaddr"] + seg["size"]:
                raise HookError(f"{path}: hook {name}: 0x{vaddr:08X} is outside segment {seg_name}")
            rom_offset = seg["rom"] + (vaddr - seg["vaddr"])
        else:
            raise HookError(f'{path}: hook {name}: needs "rom_offset" or "vaddr"')
        if rom_offset & 3:
            raise HookError(f"{path}: hook {name}: offset is not word aligned")
        expect = tuple(_int(w) for w in raw["expect"])
        replace = tuple(str(w) if not isinstance(w, int) else "0x%08X" % w for w in raw["replace"])
        if len(expect) != len(replace) or not expect:
            raise HookError(
                f'{path}: hook {name}: "expect" and "replace" must be the same non-zero length'
            )
        hooks.append(
            Hook(
                name,
                raw["what"],
                raw["confirmed"],
                rom_offset,
                vaddr,
                expect,
                replace,
                bool(raw.get("enabled", True)),
            )
        )
    ordered = sorted(hooks, key=lambda h: h.rom_offset)
    for a, b in zip(ordered, ordered[1:], strict=False):
        if a.rom_offset + 4 * len(a.expect) > b.rom_offset:
            raise HookError(f"{path}: hooks {a.name} and {b.name} overlap")
    return HookTable(doc["rom"], path, tuple(hooks))


def load_table(path: str | Path) -> HookTable:
    with open(path, encoding="utf-8") as fh:
        try:
            doc = json.load(fh)
        except json.JSONDecodeError as exc:
            raise HookError(f"{path}: {exc}") from exc
    return parse_table(doc, str(path))


def _resolve_target(text: str, symbols: Mapping[str, int], hook: Hook) -> int:
    try:
        return int(text, 0)
    except ValueError:
        pass
    if text not in symbols:
        raise HookError(f"hook {hook.name}: unknown symbol {text!r}")
    return symbols[text]


def assemble(hook: Hook, symbols: Mapping[str, int]) -> list[int]:
    words = []
    for i, text in enumerate(hook.replace):
        parts = text.replace(",", " ").split()
        pc = None if hook.vaddr is None else hook.vaddr + 4 * i
        if len(parts) == 1 and parts[0].lower() == "nop":
            words.append(0)
        elif len(parts) == 1 and parts[0].lower() == "keep":
            words.append(hook.expect[i])
        elif len(parts) == 1:
            try:
                words.append(int(parts[0], 0) & 0xFFFFFFFF)
            except ValueError as exc:
                raise HookError(f"hook {hook.name}: cannot parse {text!r}") from exc
        elif len(parts) == 2 and parts[0].lower() in ("j", "jal"):
            target = _resolve_target(parts[1], symbols, hook)
            try:
                enc = mips.j if parts[0].lower() == "j" else mips.jal
                words.append(enc(target, pc))
            except ValueError as exc:
                raise HookError(f"hook {hook.name}: {exc}") from exc
        else:
            raise HookError(f"hook {hook.name}: cannot parse {text!r}")
    return words


def apply_table(
    image: bytearray,
    table: HookTable,
    symbols: Mapping[str, int] | None = None,
    locate: Callable[[int, int], int] | None = None,
) -> list[str]:
    """Apply every enabled hook.  All hooks are checked before any byte changes.

    `locate(rom_offset, size)` maps a source ROM offset to an offset in
    `image`; the default is the identity.  Returns the names applied.
    """
    symbols = symbols or {}
    locate = locate or (lambda off, size: off)
    todo = []
    for hook in table.hooks:
        if not hook.enabled:
            continue
        size = 4 * len(hook.expect)
        where = locate(hook.rom_offset, size)
        if where < 0 or where + size > len(image):
            raise HookError(f"hook {hook.name}: offset 0x{where:X} is outside the image")
        found = struct.unpack_from(">%dI" % len(hook.expect), image, where)
        if found != hook.expect:
            raise HookError(
                "hook %s: refusing to patch 0x%X (source offset 0x%X).\n"
                "  expected %s\n  found    %s"
                % (
                    hook.name,
                    where,
                    hook.rom_offset,
                    " ".join("%08X" % w for w in hook.expect),
                    " ".join("%08X" % w for w in found),
                )
            )
        todo.append((hook, where, assemble(hook, symbols)))
    for _hook, where, words in todo:
        struct.pack_into(">%dI" % len(words), image, where, *words)
    return [hook.name for hook, _, _ in todo]


def load_symbols(path: str | Path) -> dict[str, int]:
    """Read a symbol file with lines of the form "name = 0x80001234;".

    This is the same text GNU ld accepts as an implicit linker script, so one
    file serves both the payload link and the builder.
    """
    out: dict[str, int] = {}
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.split("/*")[0].split("//")[0].strip().rstrip(";")
            if "=" not in line:
                continue
            name, value = (p.strip() for p in line.split("=", 1))
            if name.startswith("PROVIDE"):
                name = name[name.index("(") + 1 :].strip()
                value = value.rstrip(")").strip()
            try:
                out[name] = int(value, 0)
            except ValueError:
                continue
    return out
