"""Entry point of the patcher app.

No arguments: open the window.  With arguments it runs without a window, which
is how CI checks the packaged .exe and how a test on a Windows PC can be
scripted:

    "Minigame Master 64 Patcher.exe" --selftest --log selftest.txt
    "Minigame Master 64 Patcher.exe" --stadium1 S1.z64 --stadium2 S2.n64 \
        --out "Minigame Master 64.z64" --log build.txt --report report.json

The packaged app has no console, so --log is where its output goes there.
Exit status: 0 success, 1 failure, 2 bad arguments.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


class _Out:
    def __init__(self, log_path: str | None):
        self.lines: list[str] = []
        self.fh = (
            open(log_path, "w", encoding="utf-8")  # noqa: SIM115 - log stays open for the run
            if log_path
            else None
        )

    def __call__(self, line: str = "") -> None:
        for part in str(line).splitlines() or [""]:
            self.lines.append(part)
            if sys.stdout is not None:
                print(part, flush=True)
            if self.fh:
                self.fh.write(part + "\n")
                self.fh.flush()


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if not argv:
        from .app import main as gui_main

        return gui_main()
    ap = argparse.ArgumentParser(
        prog="Minigame Master 64 Patcher",
        description="Build Minigame Master 64 without the window.",
    )
    ap.add_argument(
        "--selftest",
        action="store_true",
        help="check that the app's own files are complete, then exit",
    )
    ap.add_argument("--stadium1", help="Pokemon Stadium (USA) v1.0 ROM")
    ap.add_argument("--stadium2", help="Pokemon Stadium 2 (USA) ROM")
    ap.add_argument("--out", help="output .z64")
    ap.add_argument("--log", help="also write all output to this text file")
    ap.add_argument("--report", help="write a JSON report (paths, hashes, log; no game data)")
    try:
        args = ap.parse_args(argv)
    except SystemExit as exc:
        return int(exc.code or 0)
    out = _Out(args.log)
    try:
        return _run(args, out)
    finally:
        if out.fh:
            out.fh.close()


def _run(args, out) -> int:
    from . import core

    out(f"{core.APP_NAME} Patcher {core.version()}")
    try:
        out("Payloads: " + core.setup_payloads())
    except Exception as exc:
        out(f"error: {exc}")
        return 1

    if args.selftest:
        return _selftest(core, out)
    if not (args.stadium1 and args.stadium2 and args.out):
        out("error: give --stadium1, --stadium2 and --out (or --selftest)")
        return 2

    checks = {
        core.SLOT_S1: core.check_rom(args.stadium1),
        core.SLOT_S2: core.check_rom(args.stadium2),
    }
    for slot, check in checks.items():
        out(
            f"{core.SLOT_TITLES[slot]}: {check.headline}"
            + (f" ({check.detail})" if check.detail else "")
        )
    result, error = None, None
    if not all(c.ok and c.slot == slot for slot, c in checks.items()):
        error = "the inputs are not the two supported ROMs"
    else:
        try:
            result = core.run_build(
                checks[core.SLOT_S1], checks[core.SLOT_S2], Path(args.out), log=out
            )
        except core.BuildFailed as exc:
            error = str(exc)
    if error:
        out(f"error: {error}")
    if args.report:
        Path(args.report).write_text(
            json.dumps(core.report(checks, result, out.lines, error), indent=2), encoding="utf-8"
        )
    return 0 if result else 1


def _selftest(core, out) -> int:
    """No ROMs needed: the bundle loads, the payloads verify, the window code imports."""
    from builder import art_assets, payload, resident, s2_payload

    problems = []
    try:
        switcher, s1 = resident.build_payloads()
        s2 = s2_payload.build()
        select = art_assets.select_page_code()
        out(f"  switcher {switcher.sha1}")
        out(f"  s1       {s1.sha1}")
        out(f"  s2       {s2.sha1}")
        out(f"  select   {len(select)} bytes")
        payload.load("nopak")
        payload.load_overlay("s1")
    except Exception as exc:
        problems.append(f"payloads: {exc}")
    for table in (
        "s1_hooks.json",
        "s2_hooks.json",
        "s1_extents.json",
        "s2_reclaim.json",
        "switcher_config.json",
    ):
        if not (core.ROOT / "tables" / table).is_file():
            problems.append(f"missing tables/{table}")
    try:
        import tkinter  # noqa: F401

        from . import app  # noqa: F401
    except Exception as exc:
        problems.append(f"window code: {exc}")
    probe = core.check_rom(core.ROOT / "tables" / "s1_hooks.json")
    if probe.ok:
        problems.append("a non-ROM file passed the ROM check")
    for p in problems:
        out("FAIL " + p)
    out("selftest " + ("failed" if problems else "passed"))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
