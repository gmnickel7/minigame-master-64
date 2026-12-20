# Minigame Master 64

**All 21 Pokémon Stadium mini-games in one game.** Minigame Master 64 combines the
mini-games of *Pokémon Stadium* and *Pokémon Stadium 2* into a single N64 ROM. Pick
any of them, or run either game's championship with both games' mini-games mixed
together, and never see a game switch. It starts straight at Stadium 2's mini-game
menu, with no title screen or intro.

You make the ROM yourself from your own copies of the two games, with a free
Windows patcher. Jump to [Make the ROM](#make-the-rom).

![The start menu: Play a Mini-Game, Minigame Master and Quiz for All](docs/images/game-top-menu.png)

- **Play a Mini-Game** lets 1 to 4 players pick any of the 21 mini-games from one
  screen, Stadium 2's twelve and Stadium 1's nine together.

  ![The select screen with all 21 mini-games](docs/images/game-select-21.png)

- **Minigame Master** opens the two championships.

  ![Who's the best? and Mini-Game Champion](docs/images/game-master-menu.png)

  - **Who's the best?** is Stadium 1's mode: win mini-games to earn stars.

    ![The Who's the best? roulette choosing from all 21 games](docs/images/game-whos-the-best.png)

  - **Mini-Game Champion** is Stadium 2's mode: roll the die, win tokens and race
    to the target.

    ![The Mini-Game Champion token board](docs/images/game-champion-board.png)

  Both draw their mini-games from all 21. A round that ends in a **tie** (or with
  no winner) shows **FACE OFF** on its win screen, whichever game it was, and the
  tied players settle it with a quiz face-off, as Stadium 2's Champion always
  has. Champion's face-offs ask Stadium 2's own questions; Who's the best? asks
  the Gen 1 questions, and only the face-off's winner gets the star. Face-off
  questions come at a random difficulty.

- **Quiz for All** is Stadium 2's multi-player quiz, with a choice of the original
  questions or a new set about the 151 Gen 1 Pokémon.

  ![Choosing the Stadium 2 quiz or the Gen 1 quiz](docs/images/game-quiz-sets.png)

**Computer players** use the level picked on the mode's own COM level screen. On
Stadium 2's **Very Hard**, Stadium 1's mini-games keep their computer players at
Stadium 1's **Hard**, not Hyper. They only play at **Hyper** when you pick Hyper on
Stadium 1's own screen in Who's the best?

It needs an **Expansion Pak** (without one it says so instead of crashing), and it
works on emulators without changing any settings. It has not yet been tried on a
real console.

## What you need

- A copy of **Pokémon Stadium (USA), version 1.0** (also called Rev 0).
- A copy of **Pokémon Stadium 2 (USA)**.
- A PC with Windows 10 or 11 for the patcher (see [other systems](#other-systems)).
- To play: an N64 emulator with the **Expansion Pak (8 MB) turned on**, or a flash
  cart in a console that has an Expansion Pak.

The ROM files can be `.z64`, `.v64` or `.n64`. The patcher recognises them by their
contents, not by their names.

> Pokémon Stadium **version 1.2** (Rev 2) is not supported yet. Only version 1.0
> works.

## Make the ROM

1. **Download the patcher:**
   [Minigame-Master-64-Patcher.exe](https://github.com/gmnickel7/minigame-master-64/releases/latest/download/Minigame-Master-64-Patcher.exe)
   (from the [latest release](https://github.com/gmnickel7/minigame-master-64/releases/latest)).
   It is one file and needs no installation.
2. **Open it.** Windows may say "Windows protected your PC" because the app is
   not code-signed. Choose **More info**, then **Run anyway**.
3. **Add your two ROMs.** Drop the files on the window or use **Choose…**. Each
   card shows a green check when the file is a good dump. A file dropped on the
   wrong card moves to the right one, and a card says what is wrong with a file it
   refuses.
4. **Click BUILD ROM.** It takes a few seconds and writes `Minigame Master 64.z64`
   next to your Stadium 2 ROM. **Change…** picks another place.

![The patcher before any ROM is chosen](docs/images/patcher-empty.png)
![Both ROMs verified, ready to build](docs/images/patcher-ready.png)

The same ROMs always give the same output, byte for byte, so the ROM's SHA-1
shown when the build finishes is the same on every computer. Nothing from the
games is included in the app.

More about the patcher, including a no-window mode and how to save a report if
something goes wrong, is in [docs/patcher-app.md](docs/patcher-app.md).

### Other systems

The patcher is a Windows app. On macOS or Linux you can run the builder from the
command line instead (Python 3.10 or newer, and a MIPS cross-compiler). See the
[developer notes](docs/developer.md#build).

## Questions

**Is this legal?** The repository holds original code and tables only. Everything
taken from the games is read from your own ROM files when you build, and the
result stays on your computer. Please do not share the ROMs or the built ROM. This project is not
affiliated with Nintendo, Creatures Inc. or GAME FREAK inc. Pokémon and Nintendo
64 are their trademarks.

**The patcher says "Unknown or modified ROM".** It only accepts clean dumps of
Stadium 1 version 1.0 and Stadium 2 (USA). Hacked, trimmed or other-region files
are refused. The patcher card says which check failed.

**The screenshots show Nintendo art.** They are pictures of a ROM built from game
files the author owns, shown only to explain what the patcher produces.

## For developers

How it works, how to build from the command line, how to test and the list of
known gaps are in [docs/developer.md](docs/developer.md). Style rules and the
lint check are in [CONTRIBUTING.md](CONTRIBUTING.md). Findings from the research
behind it are in [docs/findings/](docs/findings/).
