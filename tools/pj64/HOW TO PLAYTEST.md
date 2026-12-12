# How to playtest Minigame Master 64 (with automatic capture)

1. Double-click **Start MM64 Playtest.cmd** in this folder.
   - The newest Minigame Master 64 ROM in NetplayScratch starts after 5
     seconds. Press a number to pick a different one, or drag any ROM onto
     the .cmd file.
   - Project64 opens, its Scripts window opens, the capture script starts and
     the ROM boots by itself. Leave the Scripts window open (you can move it).
2. Play normally. Everything is recorded as you go.
3. When something looks or sounds wrong, mark it right away:
   - hold the controller's **View/Back** button for 1.5 seconds, or
   - press **Ctrl+Alt+M**, or
   - click the black window, type what you saw, press **Enter**.
4. If Project64 shows an error box: **wait** until the black window says
   **"Done capturing ... You can click OK now."**, then click OK.
5. When you're done, close Project64. The black window shows a short summary
   and where the run folder is, then you can close it.

That's all. Tell Claude the playtest is done; it reads the run folder directly.

Notes
- The first run asks you to confirm which Project64.exe to use, and offers a
  desktop shortcut at the end.
- The last 60 seconds of your PC's sound are kept in memory so a bad sound can
  be heard later. They are saved only when you mark a moment or something
  breaks. Turn it off with `-NoSound` (see docs in the repo).
- Nothing is sent anywhere. Each run gets its own folder.
