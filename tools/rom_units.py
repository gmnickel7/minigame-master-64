"""Structural maps ("units") of the two ROMs, derived from the ROMs themselves.

A unit is the smallest span that the game loads as one piece: the boot
segment, one FRAGMENT module, one member of a file-table archive, one audio
font / sample bank / sequence, or one plain asset file. The trace campaign
records which bytes were read; padding every read out to its unit gives the
spans that must survive in the combined ROM.

Only offsets, sizes and descriptive labels come out of this module. Nothing
here contains game data; the tables are read from the user's ROM at run time.
"""

from __future__ import annotations

import os
import struct
import sys
from dataclasses import dataclass

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from builder import fragment  # noqa: E402


@dataclass(frozen=True)
class Unit:
    start: int
    end: int
    kind: str  # boot, fragment, archive_toc, archive_member, audio_*, file, ...
    name: str
    group: str = ""  # containing archive / table, for summaries

    @property
    def size(self):
        return self.end - self.start


def u32(rom, off):
    return struct.unpack_from(">I", rom, off)[0]


def archive_units(rom, start, label, limit=None):
    """HAL file archive: {flag, 0, total size, count}, then 16-byte entries
    {offset from archive start, size, 0, 0}. Returns [] if the header does
    not look like one."""
    flag, zero, total, count = struct.unpack_from(">4I", rom, start)
    if flag not in (0, 0xEF) or zero or not 0 < count < 0x1000 or total < 0x10 + 16 * count:
        return []
    if limit is not None and start + total > limit:
        return []
    out = [Unit(start, start + 0x10 + 16 * count, "archive_toc", f"{label} header", label)]
    for i in range(count):
        off, size = struct.unpack_from(">2I", rom, start + 0x10 + 16 * i)
        if size == 0:
            continue
        if off < 0x10 + 16 * count or off + size > total:
            return []
        out.append(Unit(start + off, start + off + size, "archive_member", f"{label}[{i}]", label))
    return out


def fragment_units(rom, lo=0, hi=None):
    out = []
    for frag in fragment.find_modules(rom):
        if frag.offset < lo or (hi is not None and frag.offset >= hi):
            continue
        out.append(
            Unit(
                frag.offset,
                frag.offset + frag.rom_size,
                "fragment",
                f"module {frag.tag:#x}",
                "fragments",
            )
        )
    return out


# --------------------------------------------------------------------------
# Stadium 1 (US v1.0)
# --------------------------------------------------------------------------
S1_BOOT = (0x1000, 0x7F980)
# Plain asset files between the last code module and the aligned archives:
# start offset and a descriptive label (from the loader call sites; labels
# follow the community names for these files). Each runs to the next start.
S1_FILES = [
    (0x3B96B0, "n64_logo_texture"),
    (0x3BA190, "fonts"),
    (0x3CB130, "backgrounds"),
    (0x45B580, "battle_headers"),
    (0x4A21C0, "common_menu0_ui"),
    (0x4BD6B0, "common_menu1_ui"),
    (0x4BE810, "common_menu2_ui"),
    (0x4D1330, "area_select_ui"),
    (0x4EB0C0, "menu_select_ui"),
    (0x5046B0, "stadium_select_ui"),
    (0x52ABA0, "title_ui"),
    (0x52F6D0, "unused_ui"),
    (0x533B20, "battle_portraits"),
    (0x56E7D0, "stadium_models"),
    (0x5C7A70, "small_file_5C7A70"),
    (0x5C7AD0, "pokedex_area_model"),
    (0x5F6790, "sushi_go_round"),
    (0x5F92A0, "order_select_ui"),
    (0x5FFC30, "cup_ball_select_ui"),
    (0x613110, "trade_select_ui"),
    (0x6230D0, "kids_club_select_ui"),
    (0x66E1D0, "gym_leader_castle_clear_gfx"),
    (0x66F540, "rental_rules_ui"),
    (0x66FD80, "sushi_go_round_sprites"),
    (0x675FA0, "kids_club_game_ui"),
    (0x696350, "gallery_ui"),
    (0x69D090, "album_ui"),
    (0x6A9750, "file_6A9750"),
    (0x6AE1D0, "snap_select_ui"),
    (0x6B0FB0, "cup_clear_ui"),
    (0x6B4F00, "gb_pak_select_ui"),
    (0x6C1AB0, "victory_palace_plate_text"),
    (0x6C4CE0, "run_rattata_run_flag_gfx"),
    (0x6C4E50, "kanto_gb_map"),
    (0x6CA730, "file_6CA730"),
    (0x6E2F90, "file_6E2F90"),
    (0x6E2FC0, "battle_ui"),
    (0x6E8910, "transfer_pak_error_ui"),
    (0x6EB340, "file_6EB340"),
    (0x6EC4D0, "file_6EC4D0"),
    (0x6ECE80, "badge_ui"),
    (0x701E50, "gym_leader_castle_ui"),
    (0x70D3A0, "file_70D3A0"),
    (0x7820E0, "file_7820E0"),
    (0x783760, "textdata"),
    (0x798CD0, "file_798CD0"),
    (0x7994B0, "snap_mode_ui"),
    (0x79AFB0, "copyright"),
    (0x79B8F0, None),
]
S1_ARCHIVES = [
    (0x3CB130, "backgrounds"),
    (0x783760, "textdata"),
    (0x8CC000, "archive_8CC000"),
    (0x920000, "pokemon_models"),
]
S1_AUDIO = 0x15C0000
S1_DATA_END = 0x1FEC050


def _s1_container(rom, start):
    """Audio container with a 0x5331 ("S1") magic: u16 magic, u16 count,
    then {offset, size} pairs relative to the container start."""
    magic, count = struct.unpack_from(">2H", rom, start)
    if magic != 0x5331 or not 0 < count < 0x400:
        return None
    return [struct.unpack_from(">2I", rom, start + 4 + 8 * i) for i in range(count)]


def s1_units(rom):
    units = [
        Unit(0x40, 0x1000, "ipl", "boot code and font (identical in Stadium 2)", "shared"),
        Unit(*S1_BOOT, "boot", "boot segment", "boot"),
    ]
    units += fragment_units(rom, S1_BOOT[1])
    arch = dict(S1_ARCHIVES)
    for (start, label), (end, _) in zip(S1_FILES, S1_FILES[1:], strict=False):
        members = archive_units(rom, start, label, end) if start in arch else []
        units += members or [Unit(start, end, "file", label, "assets")]
    for start, label in S1_ARCHIVES[2:]:
        units += archive_units(rom, start, label)
    # audio: {total size, six offsets} at S1_AUDIO
    total = u32(rom, S1_AUDIO)
    offs = [u32(rom, S1_AUDIO + 4 + 4 * i) for i in range(6)] + [total]
    units.append(Unit(S1_AUDIO, S1_AUDIO + 0x20, "audio_header", "audio archive header", "audio"))
    for i in range(6):
        a, b = S1_AUDIO + offs[i], S1_AUDIO + offs[i + 1]
        parts = _s1_container(rom, a) if i == 3 else None
        if not parts:
            units.append(Unit(a, b, "audio_sub", f"audio sub-archive {i + 1}", "audio"))
            continue
        # sub-archive 4: a container whose members are a 165-entry sound set,
        # a small table and its sample data; only the first two and the start
        # of the third were ever read in the mini-game traces
        hdr_end = a + 4 + 8 * len(parts)
        units.append(Unit(a, hdr_end, "audio_sub4", "audio sub-archive 4 header", "audio"))
        for j, (off, size) in enumerate(parts):
            m = a + off
            inner = _s1_container(rom, m)
            if not inner:
                units.append(
                    Unit(m, m + size, "audio_sub4", f"audio sub-archive 4 member {j}", "audio")
                )
                continue
            # members 0 (per-sound banks) and 2 (their sample data) are
            # containers again: one unit per entry, so a sound that is played
            # keeps its whole entry and the rest can be left out
            toc_end = m + 4 + 8 * len(inner)
            units.append(
                Unit(
                    m, toc_end, "audio_sub4_toc", f"audio sub-archive 4 member {j} header", "audio"
                )
            )
            for k, (o2, s2) in enumerate(inner):
                if s2:
                    units.append(
                        Unit(
                            m + o2,
                            m + o2 + s2,
                            "audio_sub4_entry",
                            f"audio sub-archive 4 member {j} entry {k}",
                            "audio",
                        )
                    )
    return sorted(units, key=lambda u: u.start)


# --------------------------------------------------------------------------
# Stadium 2 (USA)
# --------------------------------------------------------------------------
S2_BOOT = (0x1000, 0xA8A80)
S2_FILE_TABLE = 0x437610  # 16-byte stamp, then 19 archive offsets
S2_ARCHIVE_COUNT = 19
# Audio tables in the boot segment's data (ROM offsets). Each: s16 count,
# 14 bytes of header, then 16-byte entries {offset, size, medium, cache
# policy, s16 x 3}. Offsets are relative to the start of that table's data.
S2_FONT_TABLE, S2_BANK_TABLE, S2_SEQ_TABLE = 0x86960, 0x86F30, 0x87020
S2_SEQ_FONT_MAP = 0x878C0  # u16 offsets[count], then {u8 n, u8 font[n]}
S2_FONT_BASE = 0x4AD450  # soundfont data; banks and sequences follow, 16-aligned
S2_PADDING = (0x3FEDFD0, 0x4000000)


def audio_table(rom, off):
    count = struct.unpack_from(">h", rom, off)[0]
    out = []
    for i in range(count):
        p = off + 16 + 16 * i
        a, s = struct.unpack_from(">2I", rom, p)
        medium, cache, d1, d2, d3 = struct.unpack_from(">bbHHH", rom, p + 8)
        out.append(
            {
                "index": i,
                "entry_rom": p,
                "offset": a,
                "size": s,
                "medium": medium,
                "cache": cache,
                "d1": d1,
                "d2": d2,
                "d3": d3,
            }
        )
    return out


def s2_audio(rom):
    """Fonts, sample banks, sequences and the sequence -> fonts map, with
    absolute ROM ranges."""
    fonts, banks, seqs = (audio_table(rom, t) for t in (S2_FONT_TABLE, S2_BANK_TABLE, S2_SEQ_TABLE))
    base = S2_FONT_BASE
    for table in (fonts, banks, seqs):
        end = 0
        for e in table:
            e["start"], e["end"] = base + e["offset"], base + e["offset"] + e["size"]
            if e["size"]:
                end = max(end, e["end"])
        table_end = end
        base = (end + 15) & ~15
    for f in fonts:
        f["bank1"], f["bank2"] = f["d1"] >> 8, f["d1"] & 0xFF
        f["seqs"] = []
    n = len(seqs)
    offs = struct.unpack_from(f">{n}H", rom, S2_SEQ_FONT_MAP)
    for s, off in zip(seqs, offs, strict=False):
        p = S2_SEQ_FONT_MAP + off
        s["fonts"] = list(rom[p + 1 : p + 1 + rom[p]])
        for f in s["fonts"]:
            fonts[f]["seqs"].append(s["index"])
    return {"fonts": fonts, "banks": banks, "seqs": seqs, "end": table_end}


def s2_archives(rom):
    starts = [u32(rom, S2_FILE_TABLE + 0x10 + 4 * i) for i in range(S2_ARCHIVE_COUNT)]
    return starts


def s2_units(rom):
    units = [
        Unit(0x40, 0x1000, "ipl", "boot code and font", "boot"),
        Unit(*S2_BOOT, "boot", "boot segment", "boot"),
    ]
    units += fragment_units(rom, S2_BOOT[1])
    units.append(
        Unit(
            S2_FILE_TABLE,
            S2_FILE_TABLE + 0x10 + 4 * S2_ARCHIVE_COUNT,
            "file_table",
            "file table",
            "file_table",
        )
    )
    starts = s2_archives(rom)
    order = sorted(range(S2_ARCHIVE_COUNT), key=lambda i: starts[i])
    for n, i in enumerate(order):
        label = f"archive {i}"
        members = archive_units(rom, starts[i], label)
        if members:
            units += members
        else:  # not a plain archive header: one opaque unit up to the next archive
            nxt = starts[order[n + 1]] if n + 1 < len(order) else S2_PADDING[0]
            units.append(Unit(starts[i], nxt, "archive_opaque", label, label))
    audio = s2_audio(rom)
    for kind, key in (("audio_font", "fonts"), ("audio_bank", "banks"), ("audio_seq", "seqs")):
        for e in audio[key]:
            if e["size"]:
                units.append(Unit(e["start"], e["end"], kind, f"{kind[6:]} {e['index']}", kind))
    units.append(Unit(*S2_PADDING, "padding", "trailing 0xFF padding", "padding"))
    units.sort(key=lambda u: (u.start, -u.end))
    # drop exact duplicates (two table entries naming the same span)
    out = []
    for u in units:
        if out and out[-1].start == u.start and out[-1].end == u.end:
            continue
        out.append(u)
    return out


def check_disjoint(units):
    """Return the list of overlapping unit pairs (should be empty)."""
    bad = []
    prev = None
    for u in sorted(units, key=lambda u: (u.start, u.end)):
        if prev is not None and u.start < prev.end:
            bad.append((prev, u))
        if prev is None or u.end > prev.end:
            prev = u
    return bad


if __name__ == "__main__":
    which, path = sys.argv[1:3]
    with open(path, "rb") as fh:
        rom = fh.read()
    units = (s1_units if which == "s1" else s2_units)(rom)
    for a, b in check_disjoint(units):
        print(f"OVERLAP {a.name} {a.start:#x}-{a.end:#x} / {b.name} {b.start:#x}-{b.end:#x}")
    groups = {}
    for u in units:
        g = groups.setdefault(u.group or u.kind, [0, 0, u.start, u.end])
        g[0] += 1
        g[1] += u.size
        g[2] = min(g[2], u.start)
        g[3] = max(g[3], u.end)
    for name, (n, size, lo, hi) in sorted(groups.items(), key=lambda kv: kv[1][2]):
        print(f"{lo:#9x}-{hi:#9x} {n:5d} units {size:9d} bytes  {name}")
