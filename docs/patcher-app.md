# The patcher app

`Minigame Master 64 Patcher.exe` is a window around `build.py`. It asks for the
two ROMs, checks them, builds, and writes `Minigame Master 64.z64`. It runs the
same builder code as the command line, so the output is byte-identical for the
same commit (tested by `tests/test_patcher.py`).

## Using it

1. Download `Minigame Master 64 Patcher.exe` (one file, no install).
2. Double-click it. Windows SmartScreen may say "Windows protected your PC"
   because the app is not code-signed: choose **More info**, then **Run anyway**.
3. Drop your two ROM files on the window, or use **Choose…** on each card.
   - Any byte order works (`.z64`, `.v64`, `.n64`); the order is read from the
     data, not the name.
   - A file put in the wrong card moves to the right one.
   - The app looks for the ROMs by itself in its own folder, the current
     folder and Downloads, and remembers the last files you used.
4. The new ROM is saved next to your Stadium 2 ROM unless you pick another
   place with **Change…**. Click **BUILD ROM**. A build takes a few seconds.
5. **Show in folder** opens Explorer on the result.

What the cards say:

| Card shows | Meaning |
|---|---|
| Verified: Pokémon Stadium (USA) v1.0 | Good dump, accepted |
| Pokémon Stadium v1.2 (Rev 2) isn't supported yet | Use the v1.0 cartridge release |
| Unknown or modified ROM | Not a clean dump of either game (hacked, trimmed, other region) |
| This ROM's checksum is wrong | Damaged dump |
| Not an N64 ROM | Wrong file |

**Details** (bottom right) shows the full log. **Save report…** writes a JSON
file with the app version, the input paths and hashes, the build manifest
(offsets and hashes) and the log. It contains no game data, so it is safe to
attach to a bug report.

## Without the window

The same .exe builds without a window when given arguments. It has no
console, so use `--log`:

```bat
"Minigame Master 64 Patcher.exe" --stadium1 "Pokemon Stadium (USA).z64" ^
    --stadium2 "Pokemon Stadium 2 (USA).n64" --out "Minigame Master 64.z64" ^
    --log build.txt --report report.json
"Minigame Master 64 Patcher.exe" --selftest --log selftest.txt
```

From source: `python -m patcher` opens the window (needs Python with Tk), and
`python -m patcher --help` lists the options.

## How it is built

- **Stack:** Python's standard library with Tk for the window, bundled by
  PyInstaller into one .exe (about 12 MB). Tk ships inside Python, so the app
  needs no runtime, no WebView and no install, and the builder code is used
  as-is instead of being ported. Everything is drawn on one canvas, so it
  looks the same on Windows 10 and 11, and it follows the screen's DPI
  scaling.
- **Payloads:** Windows has no MIPS compiler, so CI compiles the payloads on
  Linux (`tools/prebuild_payloads.py`) and the app ships the blobs with a
  SHA-1 list it checks at start-up. `builder.payload.use_prebuilt()` makes the
  builder load them instead of running make. The blobs are this project's own
  code linked against address tables; nothing in the bundle comes from a ROM.
- **Antivirus:** PyInstaller's stock launcher is reused by malware, so
  antivirus heuristics (Windows Defender, and Firefox through it) flag apps
  built with it. CI compiles the launcher from source with `waf` instead, fails
  if it matches the stock one, and scans the finished .exe with Defender.
- **CI:** `.github/workflows/patcher.yml` runs on changes to the app, the
  builder, the payloads or the tables. The Windows job runs the .exe's
  self-test and uploads it as the artifact "Minigame Master 64 Patcher".
- **Releases:** when the workflow runs on main and there is no release yet for
  the number in `patcher/VERSION`, it publishes one (tag `v<VERSION>`) with the
  .exe attached as `Minigame-Master-64-Patcher.exe`, after the self-test and
  Defender scan pass. To ship a new version, bump `patcher/VERSION` in the PR.
  The README links to `releases/latest/download/Minigame-Master-64-Patcher.exe`,
  so the link always gives the newest release.
- **Safety:** the ROM is written to `<name>.part`, re-read and checked against
  the build's SHA-1, then renamed, so a failed build never leaves a broken
  file. The app refuses to overwrite an input ROM and asks before replacing an
  existing output.

## Testing the window

```sh
xvfb-run -s "-screen 0 1600x1100x24 -dpi 120" python3 tools/patcher_screens.py \
    --roms DIR --out /tmp/screens
```

`DIR` holds `s1.z64`, `s2.n64` and optionally `s1r2.z64` (v1.2). It drives the
window through every state (empty, wrong card, v1.2 refused, not a ROM, ready,
building, done, details, failed) and saves a screenshot of each, plus the
text of each state in `states.json`.

The icon is original art drawn by `tools/patcher_icon.py`.
