# Minigame Master 64: developer notes

This page is for people who build, test or change the project. If you only want to
make and play the ROM, read the [README](../README.md).

Minigame Master 64 is a builder that turns two N64 ROMs you already own,
**Pokémon Stadium (USA, v1.0)** and **Pokémon Stadium 2 (USA)**, into one
64 MiB N64 ROM that plays the mini-games of both games as if they had always
been one game.

- **Play a Mini-Game:** pick any of the 21 mini-games, 1 to 4 players, all on
  one Stadium 2 select screen (a 7 x 3 grid of icons under the name plate, with
  the preview model above the grid).
- **Minigame Master**
  - **Mini-Game Champion:** Stadium 2's mode with its die, coins and
    tie-break quiz. The roulette, the CPU picker and human pickers use the same
    one-screen grid of all 21 games.
  - **Who's the best?:** Stadium 1's mode with its stars, its own results
    screens and its champion ceremony. Its select screen shows all 21 games
    at once as a 7x3 grid in Stadium 1's style (no pages), and the roulette
    draws from all 21.
- **CPU difficulty:** each mode keeps its own game's difficulty screen. Stadium
  2's is Easy / Normal / Hard / Very Hard, and Stadium 1's Who's the best? is
  Easy / Normal / Hard / Hyper. The level carries over by position when a game
  from the other title runs, except that Very Hard plays a Stadium 1 game at
  Stadium 1's Hard (`s2_host_run_foreign`): Stadium 1's computer players are on
  Hyper only when Hyper is picked in Who's the best? (where a Stadium 2 game
  then runs at Very Hard). Very Hard and Hyper are available from the first
  boot.
- **Rare Hypno:** in Snore War each seat is Hypno instead of Drowzee one time
  in ten (looks only, the game plays the same). See
  `findings/rare_hypno.md`, which also gives the test code for the
  select screen.
- **Rare Zapdos:** in Pichu's Power Plant each player is Zapdos instead of
  Pichu one time in fifteen (looks and name only, the game plays the same). See `findings/rare_pichu.md`.
- **Seven more rare Pokemon:** Crobat, Wobbuffet, Celebi (one time in
  fifteen), Blissey, Raichu or Electrode, Golem and Sandslash, one time in
  ten each in their games (looks
  and names only). See `findings/rare_more.md`.
- **Power-on:** the ROM boots to the mini-game menu right after the N64 logo,
  with no intro and no title screen. Switching between the two games never
  shows a logo or intro.

> **This repository contains no Nintendo code, graphics, sound or text.** It
> holds original source code, address tables and build recipes. Everything
> taken from the games is read out of *your* ROM files at build time, and the
> output stays on your machine. Do not share the ROMs or the built ROM.

## Status

This is a first version. Everything below the line "Works" was run end to end
in a headless mupen64plus emulator with real button presses from power-on.
Parts were also run on ares. None of it has been tried in Project64's
interface, on a flash cart or on a real console yet.

### Works, proven in the emulator

- Boot lands on the two-button menu (PLAY A MINI-GAME / MINIGAME MASTER) in
  about 5 seconds. MINIGAME MASTER opens WHO'S THE BEST? / MINI-GAME CHAMPION,
  and B goes back.
- All 12 Stadium 2 games and all 9 Stadium 1 games play to their result
  screens in free play, at every difficulty, with 1 to 4 humans. After a
  game, the select screen comes back with the cursor on the game just played.
- **Engine switching:** while a game from the other title runs, the running
  game is parked in Expansion Pak memory and then resumed. Its 4 MB of RAM is
  byte-identical before and after (checked by SHA-1 on every trip). Both
  directions work.
- **Mini-Game Champion:** full matches to 7 and to 5 coins mixing both titles.
  A human picks a Stadium 1 game by hand, the CPU walks to a Stadium 1
  game, and the tie-break quiz runs after a tied Stadium 1 game.
- **Who's the best?:** full matches mixing both titles. After every Stadium 2
  game, Stadium 1's own results and star screens run, and the champion
  ceremony runs when a Stadium 2 game decides the match. Quit returns to the
  Minigame Master menu.
- **Pause menu Quit** inside a game from the other title lands where the
  original game's Quit would.
- **RESET** on the menu, in either engine's game and in Who's the best?
  comes back to the menu.
- **Without an Expansion Pak**, a clear "EXPANSION PAK REQUIRED" screen
  appears instead of a crash.
- **Determinism:** the same inputs, builder version and compiler always give
  the same output SHA-1.

### Known gaps and approximations

- **New button labels:** MINIGAME MASTER and WHO'S THE BEST? are composed
  from letters cut out of Stadium 2's own button labels. T and B are built
  from the labels' own E, I and R strokes. S, W, the apostrophe and the
  question mark do not occur on any Stadium 2 button, so they come from other
  Stadium 2 lettering, scaled and outlined to match; they are close but not
  pixel-identical. The two new buttons still show the
  quiz buttons' animated Pokémon.
- **Stadium 2 select screen:** to fit 21 games on one screen the icons are a
  little smaller (36 instead of 40 units), laid out as a 7 x 3 grid instead of
  Stadium 2's U, and the preview model is shown smaller above the grid. Stadium
  1 games show Stadium 2's own 3D model of their Pokémon there; which animations
  they play, their size and placement are our choice. Stadium 1 icons do not
  animate.
- **Who's the best? with a Stadium 2 game:** the star board is drawn on black
  rather than over a dimmed game scene, and its lighting values are our own
  choice.
- **CPU picking in Who's the best?** is uniform over the 21 games not yet
  played, and the roulette over all 21. The original's weighting among its own
  nine is not documented, so this is a choice, written up in
  `findings/whos_the_best.md`.
- **Sound around a switch** is checked in the test emulator only
  (`findings/audio.md`). When Stadium 2 is the host, its menu music
  stops abruptly when a Stadium 1 game starts.
- **Not checked:** Transfer Pak features, real hardware, and a reset in the
  exact middle of an engine switch (the test emulator cannot simulate it).

## Requirements

- Your ROM dumps, in any byte order (`.z64`, `.v64` or `.n64`; the order is
  detected from the data, not the file name):

  | Game | SHA-1 in big-endian (z64) order |
  |---|---|
  | Pokémon Stadium (USA) **v1.0** | `ed7bef5a306f88c0a6e96b15e71fee2ef32058f3` |
  | Pokémon Stadium 2 (USA) | `d8343e69a7dc63b869cf6361d87cde64444281d3` |

  Pokémon Stadium v1.2 (Rev 2) is recognised but not supported yet; the
  builder says so and stops. In v1.2, Nintendo changed Sushi-Go-Round and
  Ekans' Hoop Hurl.
- Python 3.10 or newer (standard library only).
- A big-endian MIPS GCC for the small amount of original N64 code. On
  Debian or Ubuntu: `sudo apt install gcc-mips-linux-gnu`. Prebuilt payloads
  may be shipped later so this step becomes optional.
- To play: an emulator with the **Expansion Pak (8 MB) enabled**, which is the
  default in every common emulator.

## Build

**On Windows:** download
[Minigame-Master-64-Patcher.exe](https://github.com/gmnickel7/minigame-master-64/releases/latest/download/Minigame-Master-64-Patcher.exe)
from the latest release, double-click it, drop your two ROMs on the
window and click **BUILD ROM**. Nothing to install. See
[patcher-app.md](patcher-app.md).

**From the command line:**

```sh
python3 build.py \
  --stadium1 "Pokemon Stadium (USA).z64" \
  --stadium2 "Pokemon Stadium 2 (USA).n64" \
  --out minigame-master-64.z64
```

The builder checks both ROMs by hash, builds the payloads, composes the new
art from your ROMs and lays everything out in 64 MiB. It then fixes the
header checksum, re-reads the result to verify it, and prints the output
SHA-1. It refuses to write inside the repository except under the
git-ignored `out/`.

Options: `--manifest out.json` writes offsets and hashes (no game data).
`--debug` shows a red screen if Stadium 1 ever reads cartridge data that was
not carried over. `--dev-96mb` and `--debug-trigger` exist for development
only.

## Emulator settings

The output keeps Stadium 2's game code `NP3E`, so emulators that look up the
save type by game code pick FlashRAM. The CRCs are recomputed and the boot code
is unchanged, so CIC-6103 is detected.

| Emulator | Settings to change |
|---|---|
| Project64 | None. Make sure *Options > Settings > Defaults > Unknown RDRAM Size* is still 8 MB and the self-modifying-code options are at their defaults. |
| mupen64plus, RMG, RetroArch Mupen64Plus-Next | None. Keep the Expansion Pak enabled. |
| ares | None. Keep the Expansion Pak on. ares emulates the instruction cache, which makes it the strictest test. |
| gopher64 | None. |

The sources for each claim are in `findings/emulators.md`.

## How it works

Porting mini-games between the two engines would mean re-binding hundreds of
calls into an engine that is barely documented, and that would change how they
behave. Instead, both engines ship side by side and each game runs on the
engine it was written for, unmodified.

1. **Base:** Stadium 2 is the base image and owns the menus. Small hooks make
   it boot to the mini-game menu, pin its memory to the low 4 MB, and route
   games 12 to 20 to a host stub.
2. **Switcher:** the switcher is our own code and lives at 0x807F0000 in
   Expansion Pak memory. For a game from the other title it:
   - waits for a quiet point;
   - parks the running engine's 4 MB in the upper half of RAM;
   - cold-boots the other engine straight into that one game, using a shared
     control block (game, players, difficulty, mode);
   - restores the parked engine after the game's own result banner, so the
     host sees its mini-game call return with placings.
3. **Stadium 1:** Stadium 1's engine reads its data through one cartridge-read
   function. A hook there translates its original ROM offsets through an extent
   table. That lets the 6.4 MB of Stadium 1 data that mini-games need live in
   10 MB of Stadium 2 battle-audio banks that no mini-game mode ever reads.
   The traces and fill tests behind this are in `findings/layout.md`.
4. **Hooks:** every patch to either game's code is listed in `tables/` with
   the original instruction words it expects, and the builder refuses to
   patch if they differ. No existing asset is edited. New art is stored
   separately, and archive entries are repointed to it.

## Repository layout

| Path | Contents |
|---|---|
| `build.py` | The builder's command line |
| `patcher/` | The patcher app (window, checks, headless mode); `packaging/` bundles it as one .exe |
| `builder/` | ROM handling, CIC-6103 checksum, Yay0, FRAGMENT modules, layout planner (`fit.py`), hook writer, art composers |
| `payload/` | Original MIPS C and assembly: switcher, Stadium 1 and Stadium 2 payloads, select-screen code, no-Pak screen |
| `tables/` | Addresses, hook sites with expected words, extent and reclaim tables, art recipes |
| `tests/` | Unit tests (`STADIUM_ROM_DIR=dir-with-roms python3 -m unittest`); ROM-dependent tests skip without ROMs |
| `tools/` | Headless emulator harness (`build_emu.sh`, `harness.py`), end-to-end tests (`e2e_tests.py`), trace and test tools, ares harness |
| `findings/` | What was learned, how, and how sure we are: start with `integration.md` |

## Testing

```sh
STADIUM_ROM_DIR=/path/to/roms python3 -m unittest      # 108 tests
tools/build_emu.sh                                      # headless mupen64plus + software renderer
python3 tools/e2e_tests.py --rom out.z64 --manifest out.json --out /tmp/e2e boot
```

Other end-to-end tests: `free`, `champion`, `champ_full`, `wtb`, `wtb_play`,
`wtb_match`, `quit`, `reset`, `nopak`, `quiz` (see `findings/integration.md`).

## Decisions taken for this version

These follow the project plan's defaults and can be changed:

- **Expansion Pak:** required. It is what lets both games run unmodified.
- **Unlocks:** Very Hard and Hyper are unlocked from the start, and Stadium 1
  never writes its save.
- **Quiz for All:** the third button on the top page. It opens a choice of
  question set: Stadium 2's own (the default) or a Gen 1 set. The Champion
  tie-break quiz keeps Stadium 2's questions. The single-player quiz is not
  offered (see `findings/quiz.md`).
- **Face-offs:** every tied (or winnerless) round in either championship is
  settled by Stadium 2's tie-break quiz at a random difficulty (1..3, not the
  COM level). Champion asks Stadium 2's questions; Who's the best? asks the
  Gen 1 set. A Stadium 1 game's result banner gets Stadium 2's FACE OFF band
  (pictures copied from the user's Stadium 2 ROM by `builder/art_s1.py`). See
  `findings/quiz.md`, "Face-offs".
- **Game order:** Stadium 2's twelve in their original order, then Stadium 1's
  nine in theirs: Magikarp's Splash, Clefairy Says, Run Rattata Run, Snore War,
  Thundering Dynamo, Sushi-Go-Round, Ekans' Hoop Hurl, Rock Harden, Dig! Dig!
  Dig!
- **Rare Jynx:** in Streaming Stampede each player is Jynx instead of Cleffa
  or Igglybuff one time in ten (looks and name only, the game plays the
  same). See `findings/rare.md`, which also gives the test code for the
  select screen.
- **Internal ROM name:** `MINIGAME MASTER 64`.
- **Stadium 1 input:** v1.0 only, because it is the revision the public
  decompilation matches exactly.

## Credits and legal

- **References:** the [pret/pokestadium](https://github.com/pret/pokestadium)
  and [pret/pokestadiumgs](https://github.com/pret/pokestadiumgs)
  decompilation projects. They were read for addresses and structure only; no
  decompiled code is copied here.
- **Trademarks:** Pokémon and Nintendo 64 are trademarks of Nintendo, Creatures
  Inc. and GAME FREAK inc. This project is not affiliated with or endorsed by
  them.
- **Licensing:** no license has been chosen yet while the position of every file
  is reviewed.
