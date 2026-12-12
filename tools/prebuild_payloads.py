#!/usr/bin/env python3
"""Compile the payloads once and copy them to a folder the patcher app ships.

    python3 tools/prebuild_payloads.py --out dist/payloads

Needs the MIPS compiler (see README).  The blobs are this project's own code,
linked against address tables; they hold no game data and do not depend on the
ROMs.  The folder also gets payloads.json (SHA-1 of every file and the source
commit), which the app checks at start-up.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from builder import art_assets, payload, resident, s2_payload  # noqa: E402

MANIFEST = "payloads.json"


def _commit() -> str:
    try:
        out = subprocess.run(
            ["git", "-C", str(REPO), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            check=True,
        )
        return out.stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def prebuild(out: Path) -> dict:
    # The same three compile steps build.py runs, in the same order.
    resident.build_payloads()
    s2_payload.build()
    art_assets.select_page_code()
    out.mkdir(parents=True, exist_ok=True)
    files = {}
    for name in payload.PREBUILT_FILES:
        src = payload.BUILD_DIR / name
        shutil.copyfile(src, out / name)
        files[name] = hashlib.sha1(src.read_bytes()).hexdigest()
    manifest = {"commit": _commit(), "files": files}
    (out / MANIFEST).write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--out", required=True, help="folder to write the blobs to")
    args = ap.parse_args()
    try:
        manifest = prebuild(Path(args.out))
    except payload.PayloadError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    for name, digest in manifest["files"].items():
        print(f"  {digest}  {name}")
    print(f"Wrote {len(manifest['files'])} files to {args.out} (commit {manifest['commit'][:10]})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
