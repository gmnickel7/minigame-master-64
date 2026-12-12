# Playtest capture in Project64 (reusable)

Everything a developer needs to debug a playtest in Project64 3.0.x on
Windows is recorded while the tester plays, continuously, so an error box or a
Project64 crash loses nothing. The tester double-clicks one file and plays.

Kit files (`tools/pj64/`, copied to `NetplayScratch\MM64 Playtest Kit\` on the
tester's PC):

| File | What it is |
|---|---|
| `Start MM64 Playtest.cmd` | the one click; drag a ROM onto it to play that ROM |
| `mm64_playtest.ps1` | launcher: finds Project64 and the newest ROM, sets up the run folder and Project64, starts the watcher, collects logs at the end |
| `MM64Watcher.cs` | the watcher, compiled by the launcher on each run (C# 5, no installs) |
| `mm64_capture.js` | the script that runs inside Project64 (Debugger > Scripts) |
| `analyze_capture.py` | developer side: report on a run or incident folder |

## What the tester does

1. Double-click **Start MM64 Playtest.cmd** (or the desktop shortcut it offers
   to make after the first run). The newest `Minigame Master 64*.z64` under
   NetplayScratch starts after 5 seconds; press a number to pick another one.
2. Play. To flag a moment ("that sound was wrong", "text has a halo"):
   **hold the pad's View/Back button for 1.5 s**, or press **Ctrl+Alt+M**, or
   type a note in the black window and press Enter.
3. If Project64 shows an error box, wait for the black window to say
   **"Done capturing ... You can click OK now."** (a few seconds), then click OK.
4. Close Project64 when done. The black window prints a summary and the run
   folder.

First run only: it asks to confirm which Project64.exe to use. If Project64 is
installed somewhere the user cannot write, Windows asks once for permission to
copy the script into Project64's `Scripts` folder.

## What happens under the hood

1. **Project64 settings** (`Config\Project64.cfg`, a copy is kept in the run
   folder): `[Debugger] Debugger=1` (needed for scripts), `[Logging] Log Auto
   Flush=1` and slightly higher levels for Exception Handler, N64 System,
   Recompiler, GFX Plugin and Plugins (put back after the run), and the ROM
   becomes `Recent Rom 0`.
2. The launcher starts Project64 with no ROM. The watcher opens
   **Debugger > Scripts** (menu command 4211), selects `mm64_capture.js` in
   the list and presses Run, waits for the script to connect, then opens the
   ROM with **File > Recent ROM > 1** (command 4109), so frame 1 of the boot
   is recorded. If any step fails it says what to click instead.
3. `mm64_capture.js` reads `Scripts\mm64_run.json` (run folder, loopback port,
   token), connects to the watcher on 127.0.0.1 and streams one CSV row per
   frame plus events. Without the launcher it runs in **file mode**: it
   writes `NetplayScratch\captures\manual-<date>\` itself, flushing every
   second, and `dump()` / `mark("text")` work in the Scripts input line.
4. The watcher writes everything to the run folder as it arrives and watches
   Project64 from outside.

Why a watcher: in recompiler mode Project64 3.0.1 only runs a script's
per-frame hook (`events.onexec`/`onread`/`onwrite` work in the interpreter
only, `Debugger.cpp: CPUStepStarted`). Its fatal error box
(`CNotificationImp::BreakPoint`) blocks the emulation thread and, after OK,
stops the CPU, so anything that is not on disk when OK is clicked is lost. The
watcher is a separate process: it reads the console's RAM directly out of
Project64's memory (RDRAM is the start of a 512 MB reservation with the RSP
memories committed at +0x04000000; words are stored little-endian and are
swapped back) and keeps running after Project64 dies.

## Run folder

Next to the ROM when the ROM is in a subfolder of NetplayScratch
(`NetplayScratch\test 4\playtest 2026-12-12 1130\`), otherwise
`NetplayScratch\playtests\<date> <time> <ROM name>\`.

| Path | Contents |
|---|---|
| `summary.md` | duration, frames, incidents, event counts |
| `timeline.log` | every game event, watcher event and tester note, in order, with wall time, frame and script time |
| `frames-NNN.csv` | one row per frame (columns below), 48 MB per file |
| `input.csv` | every XInput pad change (125 Hz polling), all four pads |
| `notes.txt` | the tester's typed notes |
| `screens/t_HHMMSS.jpg` | Project64's window every 10 s |
| `snapshots/` | console RAM every 30 s (`rdram_f<frame>_<time>.bin.gz`, last 8) and a savestate every 3 min (last 5) |
| `incidents/NN_<kind>_<time>/` | see below |
| `pj64/` | Project64's logs, `Project64.cfg` before/after, other config files, Windows Application-log entries about Project64 |
| `system.txt`, `run.json` | Windows, CPU, GPU and driver, refresh rate, sound device, Project64 and plugin versions, ROM SHA-1 |
| `console.log`, `launcher.log` | what the black window said |

### Incidents

Kinds: `popup` (a Project64 message box), `stall` (no new frame for 4 s while
emulation should run, not paused), `frozen` (frames run but the game has not
swapped framebuffers for 5 s; at most 3 per run), `mark` (tester).

| File | Contents |
|---|---|
| `incident.txt` | kind, time, error box text, last frame and its state, what was captured |
| `rdram.bin` | 8 MB console RAM in N64 byte order, from Project64's memory (from the script when that fails) |
| `spmem.bin` | RSP DMEM + IMEM |
| `script/regs.txt` | 64-bit GPRs, PC, HI/LO, Cause, even FPRs |
| `script/frames_tail.csv`, `frames_tail.csv` | the last 30 s (script) and 60 s (watcher) of frame rows |
| `script/resident_807F0000.bin` | switcher, payloads, control block, select blob |
| `pc_samples.txt` | 48 PC reads from the script thread (shows a spin loop) |
| `screen.png`, `error_box.png`, `last_30s/` | whole desktop, the error box, the last 30 s of Project64's window at 5 pictures per second |
| `sound_last60s.wav` | the last 60 s of what the PC played (WASAPI loopback of the default output; kept in memory only and written only for incidents) |
| `pad_last60s.csv` | the last 60 s of pad input |
| `project64_small.dmp` | minidump with all thread stacks (popup and stall) |
| `project64_full.dmp` | full-memory minidump, first 2 popups/stalls, only with more than 8 GB free |
| `state_*` | a savestate (mark and frozen: the CPU still runs) |

## Frame columns

`frame, ms, pc, ra, entry, s2_state, s1_state, ctx_mode, ctx_level, ctx_game,
cursor, cb_role, cb_req, cb_status, cb_switches, cb_last_error, cb_return,
unmapped, vi_origin, vi_line, ai_len, mi_intr, sp_status, dpc_status,
pi_status, si_status, pif`

- `entry` is the word at 0x80000400: 0x0801DC48 (`j 0x80077120`) is Stadium 2,
  anything else Stadium 1. `ctx_*` and `cursor` are only read under Stadium 2.
- `cb_*` come from the control block at 0x807FE000 (role 0x30, request bytes
  0x34..0x37 host/target/game/native, status 0x4C, switch_count 0x68,
  last_error 0x6C, return_menu/reason 0x78).
- `unmapped` is 0x807FE608: Stadium 1 cartridge reads that no extent covered
  (release build). An increase means Stadium 1 read data the ROM does not
  have, typically a sound that then plays silent.
- `ai_len` is AI_LEN (bytes still queued to the DAC); `vi_origin` the
  framebuffer being shown; `pif` 36 bytes of PIF RAM (game-side pad reads:
  8 bytes per channel, `FF 01 04 01 BBBB XX YY`).

Events (`timeline.log`, source `game`): `start`, `engine`, `s2_state`,
`s1_state`, `menu`, `cursor`, `cb_request`, `cb_status`, `switch`, `cb_error`,
`cb_return`, `unmapped_read`, `module_load`/`module_unload` (Stadium 2
fragment table 0x800CC630, ids 0x810+, scanned every 10 frames),
`picture_frozen`/`picture_moving`, `audio_idle`/`audio_resumed` (AI_LEN 0 for
60 frames), `pad`, `mark`, `dump`, `script_error`.

## Developer side

Read a run straight from the tester's PC (folder access to
`C:\Users\garre\Claude`), then:

```
python3 tools/pj64/analyze_capture.py "<run or incident folder>"          # report
python3 tools/pj64/analyze_capture.py "<folder>" --frames 60 --json       # more rows, JSON
```

It lists incidents and their files, the important events in order, the frame
rows before each incident, pad decoding, control-block fields from each
`rdram.bin`, and PC/RA as `symbol+offset` from `tables/*_symbols.ld`.
Savestates load in Project64 3.0.1 (and in the local Linux Project64 core).
Minidumps open in WinDbg or with the Python `minidump` package (Project64 is a
32-bit process; the dump is taken from a 64-bit PowerShell).

## Options

`Start MM64 Playtest.cmd` passes nothing; run the script directly for options:

```
powershell -ExecutionPolicy Bypass -File mm64_playtest.ps1 -Rom "<path>" -NoSound -NoFullDumps -SavestateSeconds 0 -NoAutoStart -SelfTest
```

`-NoAutoStart` starts Project64 with the ROM on its command line and leaves
starting the script to the tester (the boot frames are then missed).
`-SelfTest` compiles the watcher and checks the Project64 folders without
starting anything.

## Limits

- Exec/read/write breakpoint hooks are interpreter-only in Project64 3.0.1, so
  cache invalidations and module loads are seen per frame, not per call. An
  in-ROM ring buffer written by the payload hooks would close that gap.
- The sound ring records the PC's default output device, so other programs'
  sound is in it too; it is never written except for an incident.
- Savestates use slot 10 for a moment and switch back to the default slot.
