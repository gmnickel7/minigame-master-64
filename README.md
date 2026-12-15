# Minigame Master 64

**All 21 Pokémon Stadium mini-games in one game.** Minigame Master 64 combines the
mini-games of *Pokémon Stadium* and *Pokémon Stadium 2* into a single N64 ROM, so
you can pick any of them, or run either game's championship mode with both games'
mini-games mixed together, and never see a game switch.

![The start menu: Play a Mini-Game, Minigame Master and Quiz for All](docs/images/game-top-menu.png)

You make the ROM yourself, from your own copies of the two games, with the free
**Minigame Master 64 Patcher** for Windows. Nothing from the games is shared
here, and the finished ROM stays on your computer.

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

1. **Download the patcher.** Open the
   [Patcher app runs](https://github.com/gmnickel7/minigame-master-64/actions/workflows/patcher.yml),
   click the newest green run, and under **Artifacts** download
   **Minigame Master 64 Patcher**. (GitHub asks you to sign in to download
   artifacts.) Unzip it to get `Minigame Master 64 Patcher.exe`. It is one file and
   needs no installation.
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
![The finished build](docs/images/patcher-done.png)

The same ROMs always give the same output, byte for byte, so the ROM's SHA-1
shown when the build finishes is the same on every computer. Nothing from the
games is included in the app.

More about the patcher, including a no-window mode and how to save a report if
something goes wrong, is in [docs/patcher-app.md](docs/patcher-app.md).

### Other systems

The patcher is a Windows app. On macOS or Linux you can run the builder from the
command line instead (Python 3.10 or newer, and a MIPS cross-compiler). See the
[developer notes](docs/developer.md#build).

## What you get

### One menu, three ways to play

The ROM starts straight at the mini-game menu, right after the N64 logo. There is
no title screen and no intro. It looks and works like Stadium 2's own menu.

![PLAY A MINI-GAME and MINIGAME MASTER, with a second page of two championships](docs/images/game-master-menu.png)

- **Play a Mini-Game:** choose any mini-game for 1 to 4 players.
- **Minigame Master:** the two championship modes, below.
- **Quiz for All:** Stadium 2's multi-player Pokémon quiz.

### All 21 mini-games on one screen

Stadium 2's twelve mini-games and Stadium 1's nine are laid out together as a
7 × 3 grid, with a preview of the highlighted game above. Everything that picks a
mini-game uses this one screen, so there is no page-flipping.

![The mini-game select screen with all 21 games](docs/images/game-select-21.png)

Each mini-game runs exactly as it did in its own game.

![A Stadium 1 mini-game](docs/images/game-stadium1-game.png)
![A Stadium 2 mini-game](docs/images/game-stadium2-game.png)

Each mode keeps its own game's COM level screen: Easy to Very Hard in Play a
Mini-Game and Mini-Game Champion, and Easy to Hyper in Who's the best?. The level
carries over when a game from the other title runs, and the top levels are
available from the first start.

![Choosing the COM level](docs/images/game-difficulty.png)

### Two championships, both games' mini-games

- **Mini-Game Champion** (Stadium 2's mode): roll the die, win coins, and race to
  the coin target. The roulette, the COM and the human pickers choose from all 21
  mini-games. A tie in a Stadium 1 game still goes to the tie-break quiz.

  ![The Mini-Game Champion token board](docs/images/game-champion-board.png)
  ![The die roll that decides the prizes](docs/images/game-champion-die.png)

- **Who's the best?** (Stadium 1's mode): win mini-games to earn stars and reach the
  target before anyone else. It keeps Stadium 1's roulette, star screens and champion
  ceremony, now drawing from all 21 mini-games, including after a Stadium 2 game.

  ![The Who's the best? roulette spinning over all 21 games](docs/images/game-whos-the-best.png)

### Quiz for All, with a Generation 1 question set

Before a quiz starts you choose its questions: **Stadium 2 Quiz** (the original
questions, the default) or **Gen 1 Quiz** (new questions and pictures about the
151 Pokémon of Stadium 1). The quiz is for 2 to 4 players.

![Choosing between the Stadium 2 quiz and the Gen 1 quiz](docs/images/game-quiz-sets.png)

### Built for emulators and real consoles

- **Expansion Pak required.** Both games' engines run side by side in the extra
  memory. Without it, the ROM shows a clear message instead of crashing.

  ![The Expansion Pak required screen](docs/images/game-no-pak.png)

- **Emulators:** no settings to change in Project64, mupen64plus, RMG, RetroArch
  Mupen64Plus-Next, ares or gopher64. Keep the Expansion Pak on.
- **Real console:** the ROM follows the rules a console and flash carts need (64 MiB,
  correct checksums, Stadium 2's save type, RESET returns to the menu). It has
  been run on ares, which models the console closely, but **not yet on real
  hardware**. Details are in [docs/findings/hardware.md](docs/findings/hardware.md).
- **Not included:** Transfer Pak features.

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
