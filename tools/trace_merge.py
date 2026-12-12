#!/usr/bin/env python3
"""Merge the cartridge-read traces (tools/trace_s1.py, trace_s2.py) with the
static structure of each ROM (tools/rom_units.py) into the tables the
planner uses:

  tables/s1_extents.json   Stadium 1 spans the guest needs, whole load units
  tables/s2_used.json      Stadium 2 spans read in the in-scope modes

Every read is padded out to the unit (module, archive member, audio entry,
asset file) that contains it, and each unit records which scenarios read it
(indices into the `scenarios` list), so the provenance of every byte that is
kept can be followed back to a run.

  tools/trace_merge.py --roms /path/to/roms --traces scratch/traces --out tables

Only offsets, sizes, names and scenario labels are written.
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import rom_units  # noqa: E402

IPL_SPAN = (0x1000, 0x101000)

# Stadium 1 static requirements that hold whatever the traces say: the
# shared IPL/font span (identical in both ROMs) and the boot segment, which
# the switcher copies itself.
S1_ALWAYS = [
    (0x40, 0x1000, "shared IPL3 and font block, byte-identical in Stadium 2"),
    (0x1000, 0x7F980, "boot segment (the switcher copies 1 MiB from here)"),
]


def h(x):
    return f"{x:#x}"


def load_traces(folder):
    out = []
    for path in sorted(glob.glob(os.path.join(folder, "*.json"))):
        with open(path) as fh:
            doc = json.load(fh)
        ext = [(int(s, 16), int(e, 16)) for s, e in doc["extents"]]
        out.append(
            {
                "name": doc["scenario"],
                "file": os.path.basename(path),
                "frames": doc["frames"],
                "extents": ext,
                "doc": doc,
            }
        )
    return out


def scenario_record(t, which):
    d = t["doc"]
    rec = {"name": t["name"], "frames": t["frames"], "bytes": d["bytes"]}
    keys = (
        "case",
        "humans",
        "difficulty",
        "style",
        "script",
        "games_loaded",
        "exited",
        "winner_flags",
        "notes",
        "game",
        "mask",
        "mode",
        "level",
        "plays",
        "returns",
        "final_state",
        "final_ctx",
        "stock",
    )
    for k in keys:
        if k in d and d[k] not in (None, [], ""):
            rec[k] = d[k]
    rec["kind"] = t["name"].split("_", 1)[0]
    # scenarios that are not part of the combined ROM's run modes
    rec["in_scope"] = not (
        which == "s2" and (t["name"].startswith("flow_stock") or t["name"].startswith("flow_oos"))
    )
    return rec


def finest_units(units):
    """Units sorted by start; where units nest (a module stored inside an
    archive member), keep both - reads are attributed to every unit they hit."""
    return sorted(units, key=lambda u: (u.start, u.end))


def attribute(units, traces, scope_ok, old_ipl_merge):
    """For each unit: union of bytes read and the scenario indices.
    Returns (per-unit dict, loose reads outside every unit)."""
    import bisect

    units = finest_units(units)
    starts = [u.start for u in units]
    maxlen = max(u.size for u in units)
    hit = {}
    loose = {}
    for idx, t in enumerate(traces):
        if not scope_ok[idx]:
            continue
        for s, e in t["extents"]:
            # old traces merged the IPL's 1 MiB copy with later reads: the
            # span tells nothing about 0x1000..0x101000 beyond the boot segment
            if old_ipl_merge(t) and s <= IPL_SPAN[0] and e >= IPL_SPAN[1]:
                # (the IPL's transfer is 4 bytes longer than 1 MiB: newer
                # traces show no separate read at 0x101000)
                pieces = [
                    (s, IPL_SPAN[0]),
                    (IPL_SPAN[1] + 8 if e <= IPL_SPAN[1] + 8 else IPL_SPAN[1], e),
                ]
            else:
                pieces = [(s, e)]
            for a, b in pieces:
                if a >= b:
                    continue
                covered = []
                i = bisect.bisect_left(starts, a - maxlen)
                while i < len(units) and units[i].start < b:
                    u = units[i]
                    if u.end > a:
                        rec = hit.setdefault(u, {"bytes": [], "scen": set()})
                        rec["bytes"].append((max(a, u.start), min(b, u.end)))
                        rec["scen"].add(idx)
                        covered.append((max(a, u.start), min(b, u.end)))
                    i += 1
                # the parts of [a, b) not inside any unit
                pos = a
                for cs, ce in sorted(covered):
                    if cs > pos:
                        loose.setdefault((pos, cs), set()).add(idx)
                    pos = max(pos, ce)
                if pos < b:
                    loose.setdefault((pos, b), set()).add(idx)
    return hit, loose


def merge_iv(iv):
    out = []
    for s, e in sorted(iv):
        if out and s <= out[-1][1]:
            out[-1][1] = max(out[-1][1], e)
        else:
            out.append([s, e])
    return out


def total(iv):
    return sum(e - s for s, e in iv)


def unit_rows(hit):
    rows = []
    for u, rec in sorted(hit.items(), key=lambda kv: (kv[0].start, kv[0].end)):
        rows.append(
            {
                "start": h(u.start),
                "end": h(u.end),
                "size": u.size,
                "kind": u.kind,
                "name": u.name,
                "group": u.group,
                "read": total(merge_iv(rec["bytes"])),
                "scenarios": sorted(rec["scen"]),
            }
        )
    return rows


def loose_rows(loose):
    # merge adjacent loose pieces, keeping the union of scenarios
    rows = []
    for (s, e), sc in sorted(loose.items()):
        if rows and s <= rows[-1][1]:
            rows[-1][1] = max(rows[-1][1], e)
            rows[-1][2] |= sc
        else:
            rows.append([s, e, set(sc)])
    return [
        {"start": h(s), "end": h(e), "size": e - s, "scenarios": sorted(sc)} for s, e, sc in rows
    ]


def old_ipl_merge_fn(traces):
    """A trace written before trace_common dropped the IPL copy has one
    extent covering all of 0x1000..0x101000."""

    def f(t):
        return any(s <= IPL_SPAN[0] and e >= IPL_SPAN[1] for s, e in t["extents"])

    return f


def s1_policy(units, hit, loose):
    """Stadium 1 extents to carry, as (start, end, why) with whole units."""
    keep = [(s, e, why) for s, e, why in S1_ALWAYS]
    by_group_toc = {}
    for u in units:
        if u.kind in ("archive_toc", "audio_sub4_toc", "audio_header"):
            by_group_toc.setdefault(u.group, []).append(u)
    for u, _rec in hit.items():
        if u.kind == "ipl" or u.kind == "boot":
            continue
        if (
            u.kind == "audio_sub"
            or u.kind.startswith("audio_sub4")
            or u.kind == "audio_header"
            or u.kind == "archive_member"
        ):
            keep.append((u.start, u.end, f"{u.name} (read)"))
        else:
            keep.append((u.start, u.end, f"{u.name} (read)"))
    # an archive whose members are read needs its TOC (the loaders index it)
    groups = {u.group for u in hit}
    for u in units:
        if u.kind in ("archive_toc", "audio_header") and u.group in groups:
            keep.append((u.start, u.end, f"{u.name} (index of a read archive)"))
    # sub-archive 4: the container headers are walked even when no entry is played
    if any(u.kind.startswith("audio_sub4") for u in hit):
        for u in units:
            if u.kind in ("audio_sub4", "audio_sub4_toc") and "header" in u.name:
                keep.append((u.start, u.end, f"{u.name} (index)"))
    for row in loose:
        s, e = int(row["start"], 16), int(row["end"], 16)
        if s >= 0x40 and e <= 0x1000:
            continue
        keep.append(((s & ~15), (e + 15) & ~15, "read outside any known unit (padded to 16)"))
    return keep


def collapse(keep):
    """Merge overlapping/adjacent keep spans; keep the reasons."""
    out = []
    for s, e, why in sorted(keep):
        if out and s <= out[-1][1]:
            out[-1][1] = max(out[-1][1], e)
            if why not in out[-1][2] and len(out[-1][2]) < 6:
                out[-1][2].append(why)
            elif len(out[-1][2]) == 6:
                out[-1][2].append("...")
        else:
            out.append([s, e, [why]])
    return out


def write(path, doc):
    with open(path, "w") as f:
        json.dump(doc, f, indent=1)
        f.write("\n")


def build_s1(rom, traces, out_dir):
    units = rom_units.s1_units(rom)
    recs = [scenario_record(t, "s1") for t in traces]
    hit, loose = attribute(units, traces, [True] * len(traces), old_ipl_merge_fn(traces))
    loose_r = loose_rows(loose)
    keep = collapse(s1_policy(units, hit, loose_r))
    read_bytes = total(merge_iv([iv for t in traces for iv in t["extents"]]))
    extents = [{"start": h(s), "end": h(e), "size": e - s, "why": why} for s, e, why in keep]
    by_kind = {}
    for u in hit:
        by_kind.setdefault(u.kind, [0, 0])
        by_kind[u.kind][0] += 1
        by_kind[u.kind][1] += u.size
    doc = {
        "_comment": (
            "Stadium 1 v1.0 ROM spans the guest engine needs in the combined ROM, from the "
            "trace campaign (tools/trace_s1.py, tools/trace_campaign.py) merged with the static "
            "structure of the ROM (tools/rom_units.py) by tools/trace_merge.py. Every read is "
            "padded "
            "to the whole unit that contains it (module, archive member, audio sub-archive or "
            "sub-archive-4 entry, asset file). Offsets and sizes only."
        ),
        "rom": "s1_v10",
        "generated_by": "tools/trace_merge.py",
        "totals": {
            "extents": len(extents),
            "bytes": sum(x["size"] for x in extents),
            "bytes_read_in_traces": read_bytes,
            "scenarios": len(recs),
            "units_read": len(hit),
            "units_read_by_kind": {
                k: {"count": v[0], "bytes": v[1]} for k, v in sorted(by_kind.items())
            },
        },
        "extents": extents,
        "units_read": unit_rows(hit),
        "loose_reads": loose_r,
        "scenarios": recs,
        "notes": [
            "Scenario indices in units_read refer to the scenarios list.",
            "Reads of 0x40..0x1000 are served from Stadium 2's identical bytes (identity mapping).",
            "The switcher reads 1 MiB from the boot segment's new location; only 0x1000..0x7F980 "
            "has to "
            "hold Stadium 1 data (the rest lands in .bss, which the entry stub clears), but the "
            "read must "
            "stay inside the ROM.",
            "Traces written before 2026-12-12 merged the IPL's 1 MiB boot copy with later reads; "
            "for those "
            "the span 0x1000..0x101000 is ignored (later traces drop the IPL copy only).",
        ],
    }
    write(os.path.join(out_dir, "s1_extents.json"), doc)
    return doc


def s2_scope(recs):
    return [r["in_scope"] for r in recs]


def build_s2(rom, traces, out_dir):
    units = rom_units.s2_units(rom)
    recs = [scenario_record(t, "s2") for t in traces]
    scope = s2_scope(recs)
    hit, loose = attribute(units, traces, scope, lambda t: False)
    hit_oos, loose_oos = attribute(units, traces, [not x for x in scope], lambda t: False)
    used_exact = merge_iv(
        [iv for t, ok in zip(traces, scope, strict=False) if ok for iv in t["extents"]]
    )
    audio = rom_units.s2_audio(rom)
    # audio closure: fonts read -> their sample banks; sequences read -> their fonts -> banks
    fonts_read = {int(u.name.split()[1]) for u in hit if u.kind == "audio_font"}
    seqs_read = {int(u.name.split()[1]) for u in hit if u.kind == "audio_seq"}
    fonts_needed = set(fonts_read)
    for s in seqs_read:
        fonts_needed |= set(audio["seqs"][s]["fonts"])
    banks_needed = set()
    for f in fonts_needed:
        for b in (audio["fonts"][f]["bank1"], audio["fonts"][f]["bank2"]):
            if b != 255:
                banks_needed.add(b)
    banks_read = {int(u.name.split()[1]) for u in hit if u.kind == "audio_bank"}
    keep = []
    for u in hit:
        keep.append((u.start, u.end, f"{u.name} (read)"))
    for b in sorted(banks_needed - banks_read):
        e = audio["banks"][b]
        keep.append((e["start"], e["end"], f"bank {b} (sample bank of a font in use)"))
    for f in sorted(fonts_needed - fonts_read):
        e = audio["fonts"][f]
        if e["size"]:
            keep.append((e["start"], e["end"], f"font {f} (font of a sequence in use)"))
    for row in loose_rows(loose):
        s, e = int(row["start"], 16), int(row["end"], 16)
        keep.append((s & ~15, (e + 15) & ~15, "read outside any known unit (padded to 16)"))
    keep.append((0, 0x40, "ROM header"))
    keep.append(
        (IPL_SPAN[0], IPL_SPAN[1], "boot segment window (IPL3 and the switcher copy 1 MiB)")
    )
    used = collapse(keep)
    doc = {
        "_comment": (
            "Stadium 2 (USA) ROM spans read in the modes the combined ROM keeps (boot to the "
            "mini-game menu, the menus, all 12 games with human and COM players at every COM "
            "level, "
            "Mini-Game Champion), padded to whole units (tools/rom_units.py), plus the audio "
            "closure "
            "(sequence -> fonts -> sample banks). Out-of-scope reference runs (stock boot through "
            "the "
            "title, quiz modes) are listed separately and are not part of `used`. Offsets only."
        ),
        "rom": "s2",
        "generated_by": "tools/trace_merge.py",
        "totals": {
            "used_extents": len(used),
            "used_bytes": sum(e - s for s, e, _ in used),
            "bytes_read_exact": total(used_exact),
            "scenarios": len(recs),
            "in_scope_scenarios": sum(scope),
        },
        "used": [{"start": h(s), "end": h(e), "size": e - s, "why": why} for s, e, why in used],
        "read_exact": [[h(s), h(e)] for s, e in used_exact],
        "audio": {
            "fonts_read": sorted(fonts_read),
            "seqs_read": sorted(seqs_read),
            "fonts_needed": sorted(fonts_needed),
            "banks_read": sorted(banks_read),
            "banks_needed": sorted(banks_needed),
        },
        "units_read": unit_rows(hit),
        "loose_reads": loose_rows(loose),
        "out_of_scope_only": {
            "note": "units read only by the out-of-scope reference runs",
            "units": [
                r
                for r in unit_rows(hit_oos)
                if not any(
                    r["start"] == x["start"] and r["end"] == x["end"] for x in unit_rows(hit)
                )
            ][:400],
        },
        "scenarios": recs,
    }
    write(os.path.join(out_dir, "s2_used.json"), doc)
    return doc, hit, hit_oos, banks_needed


# Stadium 2 modules the mini-game mode loads (docs/findings/stadium2.md):
# launcher set-up 0x810/0x819/0x81A, games 0x860..0x86B (+0x86C, role
# unknown, kept), libraries 0x87C/0x87D, menu 0x87E, shared library 0x87F.
S2_MINIGAME_MODULES = {0x810, 0x819, 0x81A, 0x87C, 0x87D, 0x87E, 0x87F} | set(range(0x860, 0x86D))
S2_PER_SPECIES = {
    0: "279 x 0x1530-byte per-species records",
    4: "279 x 0xC80-byte per-species records",
    6: "282 per-species PERS-SZP archives",
    14: "283 per-species entries",
    17: "280 per-species entries",
}


def build_s2_reclaim(rom, used_doc, hit, hit_oos, banks_needed, out_dir):
    """Spans of Stadium 2 that are (1) never read by any in-scope scenario,
    even after padding reads to whole units, and (2) identified by content
    as belonging to modes the combined ROM drops. Tier A is what the planner
    uses by default; tier B is listed for later."""
    audio = rom_units.s2_audio(rom)
    units = rom_units.s2_units(rom)
    used = [(int(x["start"], 16), int(x["end"], 16)) for x in used_doc["used"]]
    read_units = {(u.start, u.end) for u in hit}
    oos_units = {(u.start, u.end) for u in hit_oos}

    def clear(a, b):
        return not any(s < b and a < e for s, e in used)

    spans = []
    file_table = rom_units.S2_FILE_TABLE + 0x10
    # Tier A 1: sample banks no in-scope font uses
    bank_table = rom_units.S2_BANK_TABLE
    for b in audio["banks"]:
        i = b["index"]
        if not b["size"] or i in banks_needed or (b["start"], b["end"]) in read_units:
            continue
        fonts = [f["index"] for f in audio["fonts"] if i in (f["bank1"], f["bank2"])]
        seqs = sorted({q for f in fonts for q in audio["fonts"][f]["seqs"]})
        if not clear(b["start"], b["end"]):
            continue
        oos = (b["start"], b["end"]) in oos_units
        # read by a reference run (stock title, quiz): such a screen may still
        # be reachable in the combined ROM (for example a return to the title),
        # so it goes to tier B
        spans.append(
            {
                "start": h(b["start"]),
                "end": h(b["end"]),
                "size": b["size"],
                "tier": "B" if oos else "A",
                "what": f"audio sample bank {i}",
                "why_out_of_scope": (
                    f"used only by fonts {fonts}, which only sequences {seqs} load; "
                    "mini-game mode reads none of those fonts or sequences"
                ),
                "referenced_by": [
                    f"bank table entry {i} at ROM {h(bank_table + 16 + 16 * i)} "
                    "(boot segment data, left unchanged)"
                ]
                + [f"font {f} (bank field)" for f in fonts],
                "read_by_out_of_scope_runs": (b["start"], b["end"]) in oos_units,
            }
        )
    # Tier A 2: members of archive 7 (per-species Pokemon models) never read
    starts = rom_units.s2_archives(rom)
    a7 = starts[7]
    members = [u for u in units if u.group == "archive 7" and u.kind == "archive_member"]
    run = []

    def flush():
        if not run:
            return
        a, b = run[0].start, run[-1].end
        spans.append(
            {
                "start": h(a),
                "end": h(b),
                "size": b - a,
                "tier": "A",
                "what": f"archive 7 members {run[0].name.split('[')[1][:-1]}"
                f"..{run[-1].name.split('[')[1][:-1]}"
                " (uncompressed per-species Pokemon models)",
                "why_out_of_scope": (
                    "battle and Pokedex models; mini-game mode reads only the archive header"
                ),
                "referenced_by": [
                    f"archive 7 header at {h(a7)} (kept: mini-game mode reads it)",
                    f"file table entry 7 at {h(file_table + 4 * 7)}",
                ],
                "read_by_out_of_scope_runs": any((u.start, u.end) in oos_units for u in run),
            }
        )
        run.clear()

    # Members are picked per species at run time (the Champion board and the
    # game-select preview load models of varying species), so one member read
    # in scope makes the whole archive in use: no member of it is reclaimed.
    if any((u.start, u.end) in read_units for u in members):
        members = []
    for u in members:
        ok = (u.start, u.end) not in read_units and clear(u.start, u.end)
        if ok and run and u.start - run[-1].end <= 16 and clear(run[-1].end, u.start):
            run.append(u)
        elif ok:
            flush()
            run.append(u)
        else:
            flush()
    flush()
    species_archives_read = {
        int(u.group.split()[1])
        for u in hit
        if u.kind == "archive_member" and u.group.startswith("archive ")
    }
    # Tier B: never-read code modules of other modes, never-read members of per-species archives
    for u in units:
        if (u.start, u.end) in read_units or not clear(u.start, u.end):
            continue
        if u.kind == "fragment":
            tag = int(u.name.split()[1], 16)
            if tag in S2_MINIGAME_MODULES or u.start < IPL_SPAN[1]:
                continue  # mini-game code, or inside the 1 MiB boot window
            spans.append(
                {
                    "start": h(u.start),
                    "end": h(u.end),
                    "size": u.size,
                    "tier": "B",
                    "what": f"code {u.name} (not a mini-game module)",
                    "why_out_of_scope": "never loaded in mini-game mode",
                    "referenced_by": ["loader call sites in other modes' code"],
                    "read_by_out_of_scope_runs": (u.start, u.end) in oos_units,
                }
            )
        elif u.kind == "archive_member":
            idx = int(u.group.split()[1])
            if idx in S2_PER_SPECIES and idx not in species_archives_read:
                spans.append(
                    {
                        "start": h(u.start),
                        "end": h(u.end),
                        "size": u.size,
                        "tier": "B",
                        "what": f"{u.name} ({S2_PER_SPECIES[idx]})",
                        "why_out_of_scope": "per-species data never read in mini-game mode",
                        "referenced_by": [f"archive {idx} header at {h(starts[idx])} (kept)"],
                        "read_by_out_of_scope_runs": (u.start, u.end) in oos_units,
                    }
                )
    spans.sort(key=lambda r: int(r["start"], 16))
    for x, y in zip(spans, spans[1:], strict=False):
        assert int(y["start"], 16) >= int(x["end"], 16), (x, y)
    tot = {t: sum(r["size"] for r in spans if r["tier"] == t) for t in ("A", "B")}
    doc = {
        "_comment": (
            "Stadium 2 (USA) ROM spans the combined ROM may overwrite. Every span is (1) outside "
            "tables/s2_used.json, i.e. never read by any in-scope trace even after padding reads "
            "to "
            "whole units and adding the audio closure, and (2) identified by content as data of a "
            "dropped mode. Index structures that point at a span (archive headers, bank and font "
            "tables, the file table) are never inside a span and stay unchanged; tier A is what "
            "builder/fit.py uses by default. Offsets only."
        ),
        "rom": "s2",
        "generated_by": "tools/trace_merge.py",
        "totals": {
            "tier_A_bytes": tot["A"],
            "tier_B_bytes": tot["B"],
            "tier_A_spans": sum(1 for r in spans if r["tier"] == "A"),
            "tier_B_spans": sum(1 for r in spans if r["tier"] == "B"),
        },
        "spans": spans,
    }
    write(os.path.join(out_dir, "s2_reclaim.json"), doc)
    return doc


def main():
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--roms", required=True)
    ap.add_argument("--traces", required=True, help="folder with s1/ and s2/ trace JSON files")
    ap.add_argument("--out", required=True, help="tables folder")
    args = ap.parse_args()
    with open(os.path.join(args.roms, "s1.z64"), "rb") as fh:
        s1 = fh.read()
    with open(os.path.join(args.roms, "s2.z64"), "rb") as fh:
        s2 = fh.read()
    d1 = build_s1(s1, load_traces(os.path.join(args.traces, "s1")), args.out)
    d2, hit, hit_oos, banks_needed = build_s2(
        s2, load_traces(os.path.join(args.traces, "s2")), args.out
    )
    d3 = build_s2_reclaim(s2, d2, hit, hit_oos, banks_needed, args.out)
    print(
        "s1:",
        json.dumps(d1["totals"]["bytes"]),
        "bytes in",
        d1["totals"]["extents"],
        "extents from",
        d1["totals"]["scenarios"],
        "scenarios",
    )
    print(
        "s2:",
        d2["totals"]["used_bytes"],
        "bytes used in",
        d2["totals"]["used_extents"],
        "extents from",
        d2["totals"]["in_scope_scenarios"],
        "in-scope scenarios",
    )
    print("reclaim:", d3["totals"])


if __name__ == "__main__":
    main()
