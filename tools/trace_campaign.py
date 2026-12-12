#!/usr/bin/env python3
"""Run a list of trace jobs (tools/trace_s1.py / trace_s2.py) with a small
worker pool, skipping jobs that already finished and retrying crashed ones.

Job file: one job per line, `s1 <trace_s1.py arguments>` or
`s2 <trace_s2.py arguments>`; blank lines and lines starting with # are
skipped. Finished job lines are appended to <out>/<s1|s2>/done.txt, so the
campaign can be interrupted and restarted.

  tools/trace_campaign.py jobs.txt --roms /path/to/roms --emu-dir emu \
        --out traces --workers 2

Jobs run with the null video plugin (about five times faster; both games
make the same cartridge reads with it) unless the line contains --video.
"""

from __future__ import annotations

import argparse
import concurrent.futures as cf
import os
import shlex
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
LOCK = threading.Lock()


def run_job(line, args):
    which, rest = line.split(None, 1)
    out = os.path.join(args.out, which)
    scratch = os.path.join(args.out, "tmp")
    cmd = [sys.executable, "-X", "faulthandler", os.path.join(HERE, f"trace_{which}.py")]
    words = shlex.split(rest)
    cmd += [
        words[0],
        "--rom",
        os.path.join(args.roms, f"{which}.z64"),
        "--emu-dir",
        args.emu_dir,
        "--out",
        out,
        "--scratch",
        scratch,
    ]
    if "--video" not in words:
        cmd.append("--no-video")
    cmd += [w for w in words[1:] if w != "--video"]
    for attempt in range(1, args.retries + 1):
        t0 = time.time()
        p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        with LOCK:
            with open(os.path.join(args.out, "campaign.log"), "a") as f:
                f.write(
                    f"## {line}  (attempt {attempt}, rc {p.returncode}, {time.time() - t0:.0f}s)\n"
                )
                f.write(p.stdout if p.returncode else p.stdout.strip().splitlines()[-1] + "\n")
            if p.returncode == 0:
                with open(os.path.join(out, "done.txt"), "a") as f:
                    f.write(line + "\n")
                return line, True
    return line, False


def main():
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("jobs")
    ap.add_argument("--roms", required=True, help="folder with s1.z64 and s2.z64")
    ap.add_argument("--emu-dir", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--retries", type=int, default=3)
    args = ap.parse_args()
    with open(args.jobs) as fh:
        jobs = [ln.strip() for ln in fh if ln.strip() and not ln.startswith("#")]
    done = set()
    for which in ("s1", "s2"):
        os.makedirs(os.path.join(args.out, which), exist_ok=True)
        p = os.path.join(args.out, which, "done.txt")
        if os.path.exists(p):
            with open(p) as fh:
                done |= {ln.strip() for ln in fh}
    todo = [j for j in jobs if j not in done]
    print(f"{len(jobs)} jobs, {len(jobs) - len(todo)} already done")
    failed = []
    with cf.ThreadPoolExecutor(args.workers) as ex:
        for line, ok in ex.map(lambda j: run_job(j, args), todo):
            if not ok:
                failed.append(line)
    print(f"finished; {len(failed)} failed")
    for f in failed:
        print("FAILED", f)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
