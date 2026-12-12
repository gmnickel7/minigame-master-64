# Capturing a problem in Project64 (reusable)

When something goes wrong in Project64 that the project's own emulators don't
show, this procedure gets the developer everything needed in a few minutes:
the console's whole RAM, the CPU registers, where the CPU is stuck, and the
last 600 frames of game state. It needs Project64 3.0.x on Windows and the
script `tools/pj64/mm64_capture.js`.

Files go to `C:\Users\garre\Claude\MinigameMaster64\captures\<tag>\`
(change `OUT_DIR` at the top of the script for another folder):

| File | Contents |
|---|---|
| `rdram.bin` | 8 MB of RAM at the moment of `dump()` |
| `regs.txt` | CPU registers, PC, HI/LO, Cause |
| `pc_samples.txt` | 64 samples of the PC (shows a loop or a stuck spot) |
| `frames.txt` | per frame: PC, RA, Stadium 2 and Stadium 1 game state, menu mode/level/game, select cursor, control block words; plus your `mark()` notes |

## One-time setup

1. **Options > Settings**, untick **Hide advanced settings**, then **OK**.
2. **Options > Settings > Advanced**, tick **Enable Debugger**, then **OK**.
   A **Debugger** menu appears.
3. Copy `mm64_capture.js` into Project64's `Scripts` folder (next to
   `Project64.exe`; create it if missing). The kit folder
   `C:\Users\garre\Claude\MinigameMaster64` always has the latest copy.

## Each capture

1. Open the ROM.
2. **Debugger > Scripts...**, select `mm64_capture.js`, click **Run**. The
   console line says `MM64 capture ready`.
3. Play up to just before the problem. Optional: type `mark("about to move right")`
   in the input line at the bottom of the Scripts window and press Enter.
4. Make the problem happen.
5. In the Scripts window input line, type `dump()` and press Enter. It prints
   the folder it wrote to.
6. Optional extras that help: **System > Save State** (F5) right after, and a
   screenshot of **Debugger > Commands**.
7. Tell the developer it's done. They read the files straight from the
   capture folder.

If the script window itself does not respond, take the save state and the
Commands screenshot; those alone still help.
