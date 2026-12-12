#!/usr/bin/env python3
"""Developer report for a Minigame Master 64 playtest capture folder.

    python3 tools/pj64/analyze_capture.py <run-or-incident-folder> [--frames N] [--json]

Stdlib only.  Functions are importable: parse_timeline, read_frames, decode_pif,
rdram_summary, load_symbols, symbolize.
"""
import argparse
import bisect
import csv
import json
import os
import re
import sys

IMPORTANT = ("engine", "switch", "cb_request", "cb_status", "cb_error", "unmapped_read",
             "picture_frozen", "audio_idle", "module_load", "script_error", "mark", "note", "incident")
GAP_MS = 500
CB_BASE = 0x7FE000
CB_FIELDS = {"role": 0x30, "status": 0x4C, "switch_count": 0x68, "last_error": 0x6C}
UNMAPPED_OFF = 0x7FE608
S2_ENTRY = "0801dc48"
BUTTONS = [("A", 0x8000), ("B", 0x4000), ("Z", 0x2000), ("Start", 0x1000), ("DU", 0x0800), ("DD", 0x0400),
           ("DL", 0x0200), ("DR", 0x0100), ("L", 0x0020), ("R", 0x0010), ("CU", 0x0008), ("CD", 0x0004),
           ("CL", 0x0002), ("CR", 0x0001)]
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def read_text(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return None


def parse_timeline(path):
    """timeline.log (HH:MM:SS.fff  frame  ms  source  kind  text) or events.log
    (frame ms kind text).  Returns a list of dicts."""
    text = read_text(path)
    if text is None:
        return []
    events = []
    is_timeline = os.path.basename(path).startswith("timeline")
    for line in text.splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        try:
            if is_timeline:
                p = line.split("  ", 5)
                if len(p) < 5:
                    continue
                events.append({"time": p[0].strip(), "frame": _int(p[1]), "ms": _int(p[2]),
                               "source": p[3].strip(), "kind": p[4].strip(),
                               "text": p[5].strip() if len(p) > 5 else ""})
            else:
                p = line.split(" ", 3)
                if len(p) < 3:
                    continue
                events.append({"time": "", "frame": _int(p[0]), "ms": _int(p[1]), "source": "game",
                               "kind": p[2], "text": p[3] if len(p) > 3 else ""})
        except ValueError:
            continue
    return events


def _int(s):
    try:
        return int(s)
    except ValueError:
        return 0


def read_frames(path):
    """CSV with a header line; returns a list of dicts (strings).  Bad rows skipped."""
    text = read_text(path)
    if not text:
        return []
    rows = list(csv.reader(text.splitlines()))
    if not rows:
        return []
    head = rows[0]
    return [dict(zip(head, r)) for r in rows[1:] if len(r) == len(head)]


def read_all_frames(folder):
    names = sorted(n for n in os.listdir(folder) if re.match(r"frames-\d+\.csv$", n))
    out = []
    for n in names:
        out += read_frames(os.path.join(folder, n))
    return out


def frame_gaps(frames):
    gaps, last = [], None
    for r in frames:
        ms = _int(r.get("ms", "0"))
        if last is not None and ms - last[1] > GAP_MS:
            gaps.append({"after_frame": last[0], "frame": _int(r.get("frame", "0")), "gap_ms": ms - last[1]})
        last = (_int(r.get("frame", "0")), ms)
    return gaps


def decode_pif(hexstr):
    """72 hex chars of PIF RAM -> list of 4 dicts (one per port) or None if malformed."""
    if not hexstr or len(hexstr) < 64 or not re.fullmatch(r"[0-9a-fA-F]+", hexstr):
        return None
    res = []
    for c in range(4):
        b = bytes.fromhex(hexstr[16 * c:16 * c + 16])
        ok = b[0] == 0xFF and b[1] == 0x01 and b[3] == 0x01 and not (b[2] & 0xC0)
        if not ok:
            res.append({"port": c + 1, "present": False, "buttons": [], "bits": None, "x": None, "y": None})
            continue
        bits = (b[4] << 8) | b[5]
        s8 = lambda v: v - 256 if v > 127 else v
        res.append({"port": c + 1, "present": True, "bits": bits,
                    "buttons": [n for n, m in BUTTONS if bits & m], "x": s8(b[6]), "y": s8(b[7])})
    return res


def pad_text(hexstr):
    d = decode_pif(hexstr)
    if d is None:
        return "pif?"
    return " | ".join("P%d %s (%d,%d)" % (p["port"], "+".join(p["buttons"]) or "-", p["x"], p["y"])
                      if p["present"] else "P%d --" % p["port"] for p in d)


def rdram_summary(path):
    size = os.path.getsize(path)
    res = {"file": path, "size": size}
    with open(path, "rb") as f:
        if size < CB_BASE + 0x10:
            res["error"] = "too small for control block"
            return res
        f.seek(CB_BASE)
        res["magic"] = f.read(4)
        res["magic_ok"] = res["magic"] == b"SMF1"
        res["magic"] = res["magic"].decode("latin-1")
        for name, off in CB_FIELDS.items():
            f.seek(CB_BASE + off)
            res[name] = int.from_bytes(f.read(4), "big")
        if size >= UNMAPPED_OFF + 4:
            f.seek(UNMAPPED_OFF)
            res["unmapped_reads"] = int.from_bytes(f.read(4), "big")
    res["size_ok"] = size == 8 * 1024 * 1024
    return res


_SYM_RE = re.compile(r"(?:PROVIDE\(\s*)?([A-Za-z_][\w.]*)\s*=\s*(0[xX][0-9a-fA-F]+)\s*\)?\s*;")


def load_symbols(path):
    """-> sorted list of (addr, name)."""
    text = read_text(path) or ""
    syms = sorted((int(m.group(2), 16), m.group(1)) for m in _SYM_RE.finditer(text))
    return syms


def symbolize(syms, addr, max_off=0x10000):
    if not syms:
        return hex(addr)
    i = bisect.bisect_right([a for a, _ in syms], addr) - 1
    if i < 0 or addr - syms[i][0] > max_off:
        return "0x%08x" % addr
    a, n = syms[i]
    return "%s+0x%x" % (n, addr - a) if addr != a else n


def parse_regs(path):
    text = read_text(path) or ""
    regs = {}
    for line in text.splitlines():
        p = line.split()
        if len(p) >= 2 and re.fullmatch(r"[0-9a-fA-F]+", p[1]):
            regs[p[0]] = int(p[1], 16) & 0xFFFFFFFF
    return regs


def engine_of(rows):
    for r in reversed(rows):
        if "entry" in r:
            return "S2" if r["entry"].lower() == S2_ENTRY else "S1"
    return "S1"


def tail_rows(path, n):
    rows = read_frames(path)
    return rows[-n:] if n else rows


def analyze_incident(d, nframes, symtabs):
    rep = {"folder": d, "name": os.path.basename(d.rstrip("/\\"))}
    rep["incident_txt"] = (read_text(os.path.join(d, "incident.txt")) or "").strip()
    arts = {}
    for dp, _, fns in os.walk(d):
        for fn in sorted(fns):
            p = os.path.join(dp, fn)
            arts[os.path.relpath(p, d).replace(os.sep, "/")] = os.path.getsize(p)
    rep["artifacts"] = arts
    ft = os.path.join(d, "frames_tail.csv")
    if not os.path.exists(ft):
        ft = os.path.join(d, "script", "frames_tail.csv")
    rows = tail_rows(ft, nframes) if os.path.exists(ft) else []
    rep["tail_columns"] = list(rows[0].keys()) if rows else []
    rep["tail"] = rows
    for r in rows:
        r["pad"] = pad_text(r.get("pif", ""))
    rep["engine"] = engine_of(rows)
    rep["rdram"] = [rdram_summary(os.path.join(d, p)) for p in ("rdram.bin", "script/rdram.bin")
                    if os.path.exists(os.path.join(d, p))]
    regs_p = os.path.join(d, "script", "regs.txt")
    if os.path.exists(regs_p):
        regs = parse_regs(regs_p)
        syms = symtabs["S2" if rep["engine"] == "S2" else "S1"]
        rep["symbols"] = {k: symbolize(syms, regs[k]) for k in ("pc", "ra") if k in regs}
        rep["symbols"]["engine"] = rep["engine"]
    return rep


def find_incidents(folder):
    if os.path.exists(os.path.join(folder, "incident.txt")):
        return [folder]
    base = os.path.join(folder, "incidents")
    if not os.path.isdir(base):
        return []
    return [os.path.join(base, n) for n in sorted(os.listdir(base)) if os.path.isdir(os.path.join(base, n))]


def default_symbols():
    return {"S1": load_symbols(os.path.join(ROOT, "tables", "s1_v10_symbols.ld")),
            "S2": load_symbols(os.path.join(ROOT, "tables", "s2_usa_symbols.ld"))}


def analyze(folder, nframes=20):
    rep = {"folder": folder}
    symtabs = default_symbols()
    rj = read_text(os.path.join(folder, "run.json"))
    try:
        rep["run"] = json.loads(rj) if rj else None
    except ValueError:
        rep["run"] = {"raw": rj}
    st = read_text(os.path.join(folder, "system.txt"))
    rep["system_head"] = st.splitlines()[:8] if st else []
    frames = read_all_frames(folder) if os.path.isdir(folder) else []
    rep["frames"] = len(frames)
    rep["duration_ms"] = _int(frames[-1].get("ms", "0")) - _int(frames[0].get("ms", "0")) if frames else 0
    rep["gaps"] = frame_gaps(frames)
    ev = []
    for n in ("timeline.log", "events.log"):
        if os.path.exists(os.path.join(folder, n)):
            ev = parse_timeline(os.path.join(folder, n))
            break
    rep["event_counts"] = {}
    for e in ev:
        rep["event_counts"][e["kind"]] = rep["event_counts"].get(e["kind"], 0) + 1
    rep["important_events"] = [e for e in ev if e["kind"] in IMPORTANT]
    rep["incidents"] = [analyze_incident(d, nframes, symtabs) for d in find_incidents(folder)]
    return rep


def _fmt_size(n):
    return "%d B" % n if n < 4096 else "%.1f KiB" % (n / 1024) if n < 4 << 20 else "%.1f MiB" % (n / 1048576)


def render(rep):
    L = ["== Run: %s" % rep["folder"]]
    if rep.get("run"):
        L += ["  %s: %s" % (k, v) for k, v in rep["run"].items()]
    L += ["  " + s for s in rep["system_head"]]
    L.append("Frames: %d, duration %.1f s, frame gaps > %d ms: %d" %
             (rep["frames"], rep["duration_ms"] / 1000.0, GAP_MS, len(rep["gaps"])))
    for g in rep["gaps"][:20]:
        L.append("  gap of %d ms between frame %d and %d" % (g["gap_ms"], g["after_frame"], g["frame"]))
    L.append("Event counts: " + (", ".join("%s=%d" % kv for kv in sorted(rep["event_counts"].items())) or "none"))
    L.append("Important events:")
    for e in rep["important_events"]:
        L.append("  %s f%-6d %-6s %-14s %s" % (e["time"], e["frame"], e["source"], e["kind"], e["text"]))
    for inc in rep["incidents"]:
        L += ["", "== Incident %s" % inc["name"], inc["incident_txt"] or "(no incident.txt)", "Artifacts:"]
        L += ["  %-40s %s" % (k, _fmt_size(v)) for k, v in inc["artifacts"].items()]
        for r in inc["rdram"]:
            L.append("RDRAM %s: size %d%s, magic %r%s, role=%s status=%s switches=%s last_error=0x%x unmapped_reads=%s" % (
                r["file"], r["size"], "" if r.get("size_ok") else " (expected 8 MiB)", r.get("magic"),
                "" if r.get("magic_ok") else " (BAD, expected SMF1)", r.get("role"), r.get("status"),
                r.get("switch_count"), r.get("last_error") or 0, r.get("unmapped_reads")))
        if "symbols" in inc:
            L.append("Symbols (%s): pc=%s ra=%s" % (inc["symbols"]["engine"], inc["symbols"].get("pc"), inc["symbols"].get("ra")))
        L.append("Last %d frames:" % len(inc["tail"]))
        for r in inc["tail"]:
            L.append("  " + " ".join("%s=%s" % (k, v) for k, v in r.items() if k != "pif"))
    return "\n".join(L)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("folder")
    ap.add_argument("--frames", type=int, default=20)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    if not os.path.isdir(a.folder):
        print("not a folder: " + a.folder, file=sys.stderr)
        return 2
    rep = analyze(a.folder, a.frames)
    print(json.dumps(rep, indent=1) if a.json else render(rep))
    return 0


if __name__ == "__main__":
    sys.exit(main())
