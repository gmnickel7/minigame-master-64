"""HAL "FRAGMENT" code modules, used by both games.

Header (0x20 bytes, big-endian):
    0x00  two instructions: "j <entry>" and "nop"
    0x08  "FRAGMENT"
    0x10  header size (0x20)
    0x14  offset of the relocation table (also the size of code + data)
    0x18  size in ROM (through the end of the relocation table)
    0x1C  size in RAM (includes .bss)

A module is linked at a placeholder address whose bits 20..27 name the module:
address 0x8XY00000 is module index 0xXY - 0x10 in the engine's table.  This
file calls 0x8XY (address >> 20) the module "tag", e.g. 0x860.

Relocation table at `reloc_offset`: a count, then one word per entry with the
type in bits 24..30 and the offset from the module start in bits 0..23.
Types are the standard MIPS ones: 2 = R_MIPS_32, 4 = R_MIPS_26,
5 = R_MIPS_HI16, 6 = R_MIPS_LO16.  A HI16 is remembered per register and
patched when the matching LO16 (whose base register is that register) arrives.
Only addresses inside 0x81000000..0x8FFFFFFF are rewritten, so calls into the
engine at 0x800xxxxx are left alone.
"""
from __future__ import annotations

import struct
from dataclasses import dataclass
from typing import Callable, Mapping

MAGIC = b"FRAGMENT"
HEADER_SIZE = 0x20

R_MIPS_32 = 2
R_MIPS_26 = 4
R_MIPS_HI16 = 5
R_MIPS_LO16 = 6
RELOC_NAMES = {2: "R_MIPS_32", 4: "R_MIPS_26", 5: "R_MIPS_HI16", 6: "R_MIPS_LO16"}


class FragmentError(ValueError):
    pass


@dataclass(frozen=True)
class Fragment:
    offset: int          # where the header sits in the buffer it was parsed from
    entry_word: int      # the "j <entry>" instruction
    header_size: int
    reloc_offset: int
    rom_size: int
    ram_size: int
    relocs: tuple[tuple[int, int], ...]   # (type, offset from module start)

    @property
    def entry(self) -> int:
        """Placeholder (link-time) address of the entry point."""
        return 0x80000000 | ((self.entry_word & 0x03FFFFFF) << 2)

    @property
    def tag(self) -> int:
        """Top 12 bits of the link address, e.g. 0x860."""
        return self.entry >> 20

    @property
    def index(self) -> int:
        """Index in the engine's module table."""
        return ((self.entry & 0x0FF00000) >> 20) - 0x10

    @property
    def link_base(self) -> int:
        return self.entry & 0xFFF00000


def looks_like_fragment(buf: bytes, offset: int) -> bool:
    return buf[offset + 8:offset + 16] == MAGIC


def parse(buf: bytes, offset: int = 0) -> Fragment:
    if not looks_like_fragment(buf, offset):
        raise FragmentError("missing FRAGMENT magic at 0x%X" % offset)
    entry_word, delay = struct.unpack_from(">II", buf, offset)
    hsize, reloc_off, rom_size, ram_size = struct.unpack_from(">4I", buf, offset + 0x10)
    if (entry_word >> 26) != 2 or delay != 0:
        raise FragmentError("module at 0x%X does not start with j/nop" % offset)
    if hsize != HEADER_SIZE:
        raise FragmentError("module at 0x%X has header size 0x%X" % (offset, hsize))
    if not (HEADER_SIZE <= reloc_off <= rom_size and reloc_off <= ram_size):
        raise FragmentError("module at 0x%X has inconsistent sizes" % offset)
    if offset + rom_size > len(buf):
        raise FragmentError("module at 0x%X runs past the end of the data" % offset)
    relocs: tuple[tuple[int, int], ...] = ()
    if rom_size > reloc_off:
        (count,) = struct.unpack_from(">I", buf, offset + reloc_off)
        if reloc_off + 4 + 4 * count > rom_size:
            raise FragmentError("module at 0x%X: relocation table overruns" % offset)
        raw = struct.unpack_from(">%dI" % count, buf, offset + reloc_off + 4)
        relocs = tuple(((w >> 24) & 0x7F, w & 0xFFFFFF) for w in raw)
        for kind, where in relocs:
            if kind not in RELOC_NAMES:
                raise FragmentError(
                    "module at 0x%X: unknown relocation type %d" % (offset, kind))
            if where + 4 > reloc_off or where & 3:
                raise FragmentError(
                    "module at 0x%X: relocation outside the module" % offset)
    return Fragment(offset, entry_word, hsize, reloc_off, rom_size, ram_size, relocs)


def find_all(buf: bytes) -> list[int]:
    """Offsets of every FRAGMENT header in a buffer (uncompressed modules only)."""
    out = []
    pos = buf.find(MAGIC)
    while pos >= 0:
        if pos >= 8:
            out.append(pos - 8)
        pos = buf.find(MAGIC, pos + 8)
    return out


def find_modules(buf: bytes) -> list[Fragment]:
    """Every well-formed, word-aligned module in a buffer, in offset order.

    The byte string "FRAGMENT" also turns up inside compressed streams; those
    hits fail the header checks and are skipped.
    """
    out = []
    for off in find_all(buf):
        if off & 3:
            continue
        try:
            out.append(parse(buf, off))
        except FragmentError:
            pass
    return out


Resolver = Callable[[int], int]


def resolver_from_bases(bases: Mapping[int, int]) -> Resolver:
    """Build an address resolver from {module tag: load address}.

    Addresses that belong to a module with no entry are returned unchanged,
    which mirrors the engine when a module is not loaded (base 0 is not
    modelled; callers that care should list every module that is referenced).
    """
    def resolve(addr: int) -> int:
        if 0x81000000 <= addr < 0x90000000:
            base = bases.get(addr >> 20)
            if base is not None:
                return (base + (addr & 0xFFFFF)) & 0xFFFFFFFF
        return addr
    return resolve


def referenced_tags(buf: bytes, frag: Fragment) -> set[int]:
    """Module tags that this module's relocations point at (including its own)."""
    tags: set[int] = set()
    relocate(buf, frag, lambda a: (tags.add(a >> 20) if 0x81000000 <= a < 0x90000000 else None) or a)
    return tags


def relocate(buf: bytes, frag: Fragment, resolve: Resolver) -> bytes:
    """Return the RAM image of a module after applying its relocation table.

    The result is `ram_size` bytes: code and data with pointers rewritten, the
    relocation table zeroed and .bss zero-filled, as the engine leaves it.
    """
    image = bytearray(buf[frag.offset:frag.offset + frag.reloc_offset])
    hi_at: dict[int, int] = {}
    hi_val: dict[int, int] = {}
    for kind, where in frag.relocs:
        (word,) = struct.unpack_from(">I", image, where)
        if kind == R_MIPS_32:
            word = resolve(word)
        elif kind == R_MIPS_26:
            target = resolve(((word << 2) & 0x0FFFFFFC) | 0x80000000)
            word = (word & 0xFC000000) | ((target & 0x0FFFFFFF) >> 2)
        elif kind == R_MIPS_HI16:
            reg = (word >> 16) & 31
            hi_at[reg] = where
            hi_val[reg] = word
            continue
        elif kind == R_MIPS_LO16:
            reg = (word >> 21) & 31
            if reg not in hi_at:
                raise FragmentError(
                    "LO16 at +0x%X has no preceding HI16 for register %d" % (where, reg))
            lo = word & 0xFFFF
            lo -= (lo & 0x8000) << 1
            addr = resolve(((hi_val[reg] << 16) + lo) & 0xFFFFFFFF)
            hi = ((addr >> 16) + ((addr >> 15) & 1)) & 0xFFFF
            (hi_word,) = struct.unpack_from(">I", image, hi_at[reg])
            struct.pack_into(">I", image, hi_at[reg], (hi_word & 0xFFFF0000) | hi)
            word = (word & 0xFFFF0000) | (addr & 0xFFFF)
        struct.pack_into(">I", image, where, word & 0xFFFFFFFF)
    image += bytes(frag.ram_size - frag.reloc_offset)
    return bytes(image)
