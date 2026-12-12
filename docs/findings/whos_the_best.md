# Who's the best? over 21 games (Stadium 1's mode, Stadium 2's games added)

Markers: **(E)** seen in the emulator (mupen64plus + angrylion, `tools/harness.py`)
on a ROM `build.py` makes; **(S)** static only (code reading, decomp, unit
tests); **(N)** not done. Nothing here has run on a console.

Branch `w4/wtb-polish`. Code: `payload/src/s1/s1_wtb.c` (new), `s1_main.c`,
`s1.h`; `builder/art_s1.py` (new) and three lines of `build.py`; tests
`tests/test_art_s1.py`, `tools/e2e_tests.py wtb_match`.

## What the player sees

Who's the best? (MINIGAME MASTER -> WHO'S THE BEST?) runs Stadium 1's own
mode: player screen, COM level, win target, roulette, games, stars board,
champion ceremony. The select screen (Stadium 1 module 0x825, "fragment 39")
now offers all 21 games:

| page | slots | shows |
|---|---|---|
| 0 | 3x3 | Stadium 1's nine games: the module's own tables, untouched |
| 1 | 3x3 | Stadium 2 games 0..8 (game-id order) |
| 2 | middle row | Stadium 2 games 9..11; the six other panels are empty |

- **Pictures**: each Stadium 2 select icon (sprite bank 370) restyled into
  Stadium 1's panel frame at build time: the frame is the 1071 pixels that are
  equal in all nine Stadium 1 first frames; Stadium 2 frame pixels outside it
  take the nearest inner pixel. 64x64 RGBA16 like Stadium 1's. Stadium 1
  animates its own pictures (3 frames); the Stadium 2 ones are stills (all four
  frame entries point at the one picture). **(E)** (roulette and pick screens)
- **Names**: Stadium 2 message file 57 strings 617..628, upper case, drawn by
  Stadium 1's banner in Stadium 1's font (e.g. GUTSY GOLBAT, CLEAR CUT
  CHALLENGE). **(E)**
- **Human picker**: R = next page, L or Z = previous page (sound 1); on page 2
  the cursor is held in the middle row (up/down ignored). The grid opens on the
  page and slot of the last game played. **(S)** for the flip itself: the
  mashed e2e input does press L/R/Z and `flips` counts them, but no test
  asserts a flip by screenshot yet.
- **Roulette** (first game of a session): the grid holds a random nine of the
  21 in random order; the module's own roulette (rand(9) slot, panel
  shuffles) lands on one of them. Each of the 21 is equally likely
  (9/21 x 1/9 = 1/21). **(E)** grids with mixed Stadium 1/2 panels seen.
- **COM picker**: evenly among the games of all 21 not picked yet this
  session (Stadium 1 does the same among its 9; all 21 again once each was
  picked). The grid opens on that game's page and every other slot is marked
  played (`K_PLAYED`, 0xFA50), so the module's own choice and cursor walk land
  on it. Weighting: **uniform over the unplayed of 21** (documented choice;
  Stadium 1's own rule extended, not its 9-game odds).

## After a game

- Stadium 1 game: unchanged, Stadium 1's own code end to end.
- Stadium 2 game (fake case 0x40 + id in the slot->case table): Stadium 1
  parks, Stadium 2 plays it as guest (switcher, unchanged), Stadium 1 resumes,
  then `s1_wtb_results()` does what every Kids Club game module does around
  module 0x878's end-of-game overlay, calling only original code:
  push pool 'mini', load kids_club_game_ui (seg 3), push 'MINI', gfx pool,
  stage, font, common_menu1 (seg 1), overlay init (+0x29C0), star per winner
  (+0x2F00), event(1) (+0x2EB8), fade in, per frame {pads, frame begin,
  colour/depth clear, **lights**, overlay (+0x4FD4), frame end} until the
  finished flag (+0xFC96), fade out, teardown, exit code (+0x3118):
  1 next game, 4 session over (set-up), 0 quit.
  The banner ("COM WINS"), stars board with the star fly-in, the "The
  Champion!" ceremony and the Play again / Quit menu, and the choice of the
  next picker (fewest stars) are Stadium 1's own. **(E)**
- Lights: the overlay's stars are lit and environment-mapped. A game's scene
  graph loads lights each frame (engine 0x80013F84); without any the RSP task
  never finished (emulator hang at the first star fly-in, CPU waiting in
  osSpTaskStartGo). The pseudo-game now loads NUMLIGHT(1), one directional and
  one ambient light (F3DEX2 `G_MOVEWORD`/`G_MOVEMEM`). The colours are a
  choice (no game scene to inherit from); stars look gold, slightly dimmer
  than after a Stadium 1 game. **(E)**
- A Stadium 2 game left from its pause menu (ABORTED) ends the session like
  Stadium 1's pause-menu Quit (code 4 -> set-up). **(S)**
- Quit in the end menu -> Stadium 2 boots on the Minigame Master page,
  `return_reason` CB_EXIT_QUIT. See evidence below.

## Memory

| What | Where |
|---|---|
| select art blob (12 tiles, empty panel, "MMWT", names), 0x1A190 bytes | ROM: a reclaimed span (fit "extra", manifest `art`); RAM 0x807A0000..0x807BA190 (between Stadium 1's parked image end 0x8079A440 and the extent table 0x807E0000), read again at every select screen |
| payload read path | `rom_read` through fake offset 0x08000000, mapped by `s1_dma_hook` to `s1_cfg_art_rom` (builder patches `s1_cfg_art_rom/size`) |
| new S1Vars | 0x807FE620..0x807FE700 (`_Static_assert` <= 0x200) |
| S1 payload | 6.4 KB of 8 KB |

Patches at run time, each checked against the expected original word first
(the grid stays Stadium 1's nine if any check fails):
module 0x825 +0x43EC `jal func_82500EE8` -> `jal s1_sel_frame` (word computed
from the module's load address), the existing back-button patch, and the
module's own tables (+0x8914 pictures, +0xA4B0 names, +0x885C cases) rewritten
per page.

## Debug trigger

`DEBUG_CMD_FORCE_PICK` (0x800 | combined id + 1; Stadium 2 game g = g,
Stadium 1 slot j = 12 + j), debug/debug-trigger builds only: the next roulette
fills all nine panels with that game, or the next COM picker chooses it. A
human picker is not forced. Cleared when used.

## Evidence

Builds (2026-12-12, this branch): release `build.py --stadium1 S1 --stadium2 S2
--out OUT/r2.z64` and debug-trigger `... --debug-trigger --out OUT/t2.z64`;
a fake-S2 variant (`EXTRA_CFLAGS=-DS1_TEST_FAKE_S2 ... --debug-trigger`: the
selector skips the guest call and reports "port 4 won, DONE") was used to debug
the results sequence quickly. Tests: `python3 tools/e2e_tests.py --rom OUT/x.z64 --manifest OUT/x.json --out DIR
[--emu-dir EMU] wtb_match [--picks s2:N,s1:N] [--target N] [--quit-after N]
[--s1-only] [--orig] [--verbose]` (options per run below; `--orig` takes the
unmodified Stadium 1 ROM as `--rom`). Every run: no switcher panic, 0 unmapped Stadium 1 reads,
art read and magic checked.

| Run | ROM / options | Result |
|---|---|---|
| mixed match | t2 `--picks s2:10,s1:7,s2:3,s1:0,s2:6,s2:11,s1:4,s2:0,s1:2 --target 3` | **(E)** 12 picks: roulette forced to S2 game 10; S2 games 10, 5, 3, 11, 6, 3, 4, 3 played as guests (8 guest calls), Rock Harden x2, Magikarp; Stadium 1's end-of-game sequence after every DONE Stadium 2 game (7); S2 game 6 left from its pause menu (ABORTED) -> session over -> set-up, new session; human picker pages R, R, L = 1 -> 2 -> 0 -> 2 with screenshots of page 2 (DELIBIRD'S DELIVERY, Chansey, Eevee in the middle row) and page 0; COM port 3 champion with 3 stars. (Test then flagged 3 FAILs that were its own pick-logging race, fixed afterwards.) |
| S2 game decides | t2 `--picks s2:10 --target 1` | **(E)** PASS: S2 game 10 (guest), "COM WINS" banner, stars board with the star fly-in, "The Champion!" ceremony, Play again / Quit; overlay states 1, 2, 3, 6 like a Stadium 1 game that ends a session |
| Quit | t2 `--picks s2:5 --quit-after 1` | **(E)** PASS: after the S2 game, end menu Continue / Restart / Quit -> Quit -> Stadium 2 cold boot, `return_menu` 1, `return_reason` 1 (CB_EXIT_QUIT), Stadium 2 on its mini-game menu (state 10) |
| S1-only | t2 `--picks s1:... --s1-only --target 3` | **(E)** PASS: Rock Harden, Magikarp, Thundering Dynamo, Snore War; overlay states per game [1..6] x3, [1,2,3,6] |
| original | unmodified Stadium 1 `--orig --s1-only --target 3` | **(E)** PASS: 5 games; overlay states [1..6] x2, [1,2,3,5,6] x2, [1,2,3,6]; champion screen |
| release match | r2 (release, no debug trigger) `--target 3 --seed 11` | **(E)** PASS: roulette (mixed Stadium 1/2 panels, "Selecting first game...") -> Rock Harden; then S2 game 4 and S2 game 5 picked by the pickers on page 1 and played as guests (DONE), Stadium 1's end-of-game sequence after each; Thundering Dynamo; COM port 1 champion (3 stars), ceremony |
| release Quit | r2 `--quit-after 1 --seed 5` | **(E)** PASS: Sushi-Go-Round, end menu Quit -> Stadium 2 Minigame Master page, reason 1 |

S1-only vs original: same screens in the same order (player screen, COM level,
win target, roulette, instruction screen, game, banner, stars board, picker
roulette (states 4/5 when several players tie for fewest stars), select
screen with the human picker's cursor on the last game, champion ceremony,
Play again / Quit). Page 0 is the module's own tables: untouched when the grid opens on it, and
put back from the copies saved at entry (pictures, names) plus Stadium 1's
nine case numbers when a picker turns back to it.
Pixel-identical comparison was not possible: the roulette and the COM picks
are random and the panels animate; panel crops differ by animation frame.
Differences by design: a COM picker may choose a Stadium 2 game (uniform over
the unplayed of 21), the roulette's nine panels are a random nine of 21, and
L/R/Z turn pages. An all-Stadium-1 session therefore needs forced picks (as
above) or luck.

Observation: during the roulette and cursor moves the name banner sometimes
shows two names overlapping (e.g. "RAMPAGE ROLLOUT" over another). The banner
keeps two slot/width pairs (+0x0C..+0x12), which reads like its own
cross-fade; not compared with the original at the same moment. **(S)**

Not proven: page flips with Z; a COM picker's walk on pages 1/2 seen on
screen (only that the right game was played); a Stadium 2 game won by the
human; 4 MB console; a real console.
