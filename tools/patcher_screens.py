#!/usr/bin/env python3
"""Drive the patcher window through its states and screenshot each one.

    xvfb-run -s "-screen 0 1600x1000x24 -dpi 96" python3 tools/patcher_screens.py \
        --roms DIR --out /tmp/screens [--scale 1.5]

DIR holds s1.z64 (Stadium 1 v1.0), s2.n64 (Stadium 2) and optionally s1r2.z64
(Stadium 1 v1.2).  Needs ImageMagick's `import` for the screenshots.  Writes
NN-state.png plus states.json with the text of each state, and exits 1 if a
state did not show what it should.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--roms", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--scale", type=float, default=None, help="force tk scaling (DPI / 72)")
    args = ap.parse_args()
    roms, out = Path(args.roms), Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="mm64-screens-"))
    os.environ["APPDATA"] = str(work / "appdata")  # fresh settings
    os.environ["HOME"] = str(work)  # no ~/Downloads ROMs
    os.chdir(work)

    import tkinter as tk

    from patcher import app as appmod
    from patcher import core

    root = tk.Tk()
    if args.scale:
        root.tk.call("tk", "scaling", args.scale)
    ui = appmod.PatcherApp(root)
    states, failures = [], []

    def text(item):
        return ui.cv.itemcget(item, "text")

    def snap(name, expect=None):
        root.update()
        n = len(states) + 1
        path = out / f"{n:02d}-{name}.png"
        subprocess.run(["import", "-window", str(root.winfo_id()), str(path)], check=False)
        info = {
            name: {
                slot: text(c["status"]) + " | " + text(c["detail"]) for slot, c in ui.cards.items()
            }
        }
        info[name]["output"] = text(ui.out_name) + " | " + text(ui.out_detail)
        info[name]["hint"] = text(ui.hint_id)
        info[name]["result"] = text(ui.result_title) + " | " + text(ui.result_detail)
        states.append(info)
        if expect and not expect():
            failures.append(name)

    def wait_until(cond, then, timeout=20000):
        left = [timeout]

        def tick():
            if cond():
                root.after(400, then)
            elif left[0] <= 0:
                failures.append("timeout before " + then.__name__)
                then()
            else:
                left[0] -= 100
                root.after(100, tick)

        root.after(100, tick)

    built = {}
    idle = lambda: not any(ui.checking.values())  # noqa: E731
    out_rom = work / "out" / core.OUTPUT_NAME
    (work / "out").mkdir()

    def s0():
        snap("empty", lambda: not ui.build_btn.enabled)
        ui._check_files([str(roms / "s2.n64")], core.SLOT_S1)  # wrong slot on purpose
        wait_until(idle, s1)

    def s1():
        snap("s2-moved", lambda: ui.checks[core.SLOT_S2] and ui.checks[core.SLOT_S2].ok)
        bad = roms / "s1r2.z64"
        if bad.exists():
            ui._check_files([str(bad)], core.SLOT_S1)
            wait_until(idle, s2)
        else:
            s2()

    def s2():
        snap("rev2-refused", lambda: not ui.build_btn.enabled)
        junk = work / "notes.z64"
        junk.write_bytes(b"\0" * 0x200000)
        ui._check_files([str(junk)], core.SLOT_S1)
        wait_until(idle, s3)

    def s3():
        snap("not-a-rom", lambda: not ui.build_btn.enabled)
        ui._check_files([str(roms / "s1.z64")], core.SLOT_S1)
        wait_until(idle, s4)

    def s4():
        ui.out_path, ui.out_chosen = out_rom, True
        ui._refresh()
        snap("ready", lambda: ui.build_btn.enabled)
        ui._build()
        root.after(250, s5)

    def s5():
        snap("building", lambda: ui.state == "building")
        wait_until(lambda: ui.state != "building", s6, timeout=120000)

    def s6():
        root.after(600, s6b)

    def s6b():
        snap("done", lambda: ui.state == "done" and out_rom.is_file())
        built["sha1"] = core.check_rom(out_rom).sha1
        ui._open_details()
        root.after(500, s7)

    def s7():
        root.update()
        n = len(states) + 1
        subprocess.run(
            ["import", "-window", str(ui.details.winfo_id()), str(out / f"{n:02d}-details.png")],
            check=False,
        )
        states.append({"details": "\n".join(ui.log_lines)})
        ui._close_details()
        ui._reset()
        root.after(300, s8)

    def s8():
        snap("again", lambda: ui.build_btn.enabled)
        # a build that fails inside the builder
        real = core.builder_cli.build

        def broken(*a, **k):
            raise core.builder_cli.BuildError("simulated failure for the screenshot test")

        core.builder_cli.build = broken
        out_rom.unlink()  # no "replace?" question
        ui._build()
        restore = lambda: setattr(core.builder_cli, "build", real)  # noqa: E731
        wait_until(lambda: ui.state != "building", lambda: (restore(), s9()))

    def s9():
        snap("failed", lambda: ui.state == "failed" and ui.retry_btn.visible)
        ui._reset()
        root.after(300, finish)

    def finish():
        result = ui.result
        (out / "states.json").write_text(
            json.dumps(
                {"states": states, "failures": failures, "scale": ui.s, "sha1": built.get("sha1")},
                indent=2,
                ensure_ascii=False,
            )
        )
        print(
            json.dumps({"failures": failures, "scale": ui.s, "sha1": built.get("sha1")}, indent=2)
        )
        del result
        root.destroy()

    root.after(3000, s0)  # let the start-up search finish
    root.mainloop()
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
