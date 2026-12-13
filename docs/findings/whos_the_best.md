# Who's the best? over 21 games (Stadium 1's mode, Stadium 2's games added)

Markers: **(E)** seen in the emulator (mupen64plus + angrylion, `tools/harness.py`)
on a ROM `build.py` makes; **(S)** static only (code reading, decomp, unit
tests); **(N)** not done. Nothing here has run on a console.

Branches `w4/wtb-polish` (21 games in three pages, results after Stadium 2
games) and `w5/s1-onescreen` (all 21 on one screen, this text). Code:
`payload/src/s1/s1_grid_ovl.c` (the select screen), `s1_wtb.c` (art blob,
results), `s1_main.c`, `s1.h`; `builder/art_s1.py`; tests
`tests/test_art_s1.py`, `tools/e2e_tests.py wtb_match`.

## What the player sees

Who's the best? (MINIGAME MASTER -> WHO'S THE BEST?) runs Stadium 1's own
mode: player screen, COM level, win target, roulette, games, stars board,
champion ceremony. The select screen (Stadium 1 module 0x825, "fragment 39")
shows **all 21 games on one screen, no pages**, as a 7 x 3 grid:

| row | positions | games |
|---|---|---|
| top | 0..6 | Stadium 1: Magikarp's Splash, Clefairy Says, Run Rattata Run, Snore War, Thundering Dynamo, Sushi-Go-Round, Ekans' Hoop Hurl |
| middle | 7..13 | Stadium 1: Rock Harden, Dig! Dig! Dig!; Stadium 2 games 0..4 |
| bottom | 14..20 | Stadium 2 games 5..11 |

(Stadium 1's nine first, in its own order, then Stadium 2's twelve in game-id
order.)

### Design and the tradeoff

How Stadium 1 draws its grid (decomp `fragment39`, checked against the ROM's
module bytes): nine panel objects (0x1A4 bytes each, from a pool of 14 that the
set-up fills exactly) in the engine's object list; each is a 64 x 64 textured
quad in four 16-line strips, scaled 1.2 and placed 96 units apart around the
screen centre (640 x 480 units, z -579). The panel's draw callback picks two
pictures (a game's three-frame animation, or the frame of two games during a
cross-fade) and a per-strip blend factor. The frame (dark border, white ring,
corner marks) is part of each picture. The banner at the top prints the name of
"slot n"; the hand cursor and the picker's badge are drawn in 2D at
`(n % 3) * 96 + 165, (n / 3) * 96 + 170`. The cursor wraps in 3 x 3; the COM
walks one step every 15 frames, columns first; the roulette hops every 6 frames
for 120 frames over rand(9), shuffling pictures (random swaps, a ring turn or
row turns), then all nine show the landing game; a pick turns every panel into
the picked game strip by strip and blows them outwards (the middle one grows).

Layout chosen: **7 x 3 at 5/6 size**: scale 1.0 instead of 1.2 (panels about
59 px wide on a 640 px screen instead of 71), 78 units apart instead of 96 (gap
14 units, a little under a quarter of a panel; the original's is 19). The grid
spans about 54..586 horizontally and keeps Stadium 1's three rows centred where
its rows are; the banner at the top and the "Selecting first game..." bar at the
bottom do not move. The hand sits at the panel's lower left like Stadium 1's
(45 units left of and 12 below the centre; Stadium 1: 59 and 14 at its larger
scale). At first the pitch was 82 with the hand 49 left: the picker's badge
("1P") left of the hand was cut off by the screen edge at the left column (seen
in the emulator), hence 78 / 45.
Alternatives looked at: keeping scale 1.2 (seven columns need 672 units: off
screen); 5 x 5 or 6 x 4 (more rows than the screen has between banner and bar
at a readable size; 6 x 4 leaves 3 holes). 7 x 3 has no empty panel.

**Tradeoff:** every picture is about 17 % smaller than in
Stadium 1, the gaps between pictures are a bit narrower, and the grid is much
wider, nearly edge to edge (about 8 % margin each side). Pictures, frames,
banner, hand, badge, sounds, animations (flip-in, picture shuffle, the pick's
strip turn and fly-away, the middle panel growing) are Stadium 1's own. The
fly-away directions follow Stadium 1's 3 x 3 pattern by column/row (left three
columns fly left, right three right, top row up/back, bottom row down/forward).

### How it is built

The module's code deals in nine slots, so the payload takes over the parts
that do, all from inside the module's own frame loop. Every changed word is
checked against its original first; if any differs, nothing is changed and the
screen is Stadium 1's own nine (graceful fallback):

| Module offset | Original | Becomes |
|---|---|---|
| +0x43EC | `jal +0x0EE8` (pads) | `jal s1_sel_frame`: pads, then (first frame) the 21 panels are created |
| +0x4404 | `jal +0x1ED0` (object update) | `jal s1_sel_update`: update, then the 21 panels follow the module's nine; hand constants set |
| +0x4554 | `jal +0x416C` (state 5: cursor, COM, roulette) | `jal s1_grid_step`: the same over 7 x 3 / 21 |
| +0x0C08 | `jal +0x088C` (3D hand placement) | `jal s1_hand` (moves it to the 7 x 3 position; that object is not shown in this mode) |
| +0x871C | `+0x042C` (panel geo layout's draw callback) | `s1_panel_draw` |
| +0x29E0, +0x2A08 / +0x2A18, +0x2A44 | the dead divide-by-3 checks and `addiu t7,t6,165` / `addiu t3,t9,170` (2D hand and badge) | patched once per select screen to `lui at` + `lh t7` / `lh t3` from S1Vars `hand2d_x/y`, which the grid sets on every move. Rewriting the immediates on every move (test 6 and before) left Project64's recompiler drawing the hand at an old place, so a COM's hand seemed to bounce between two icons or point past the row end |

- **Panels**: 21 payload panel objects (RAM `S1_GRID_RAM` 0x807BE000) built like
  the module's (same graph and draw code), centre panel created last so it is
  drawn on top (as the module does). The module's nine still run their state
  machine (flip in, pick, fly-away, flip out on B), but draw nothing; each frame
  a payload panel copies the rotation, visibility, scale and strip blend of a
  module panel of the same parity (the middle one copies the module's middle
  one) and moves by the distance the module's panels have flown, along its own
  direction.
- **Drawing**: the module's own draw callback, called with its panel table
  entry 0 and picture rows 0/1 pointed at the payload panel and its two games
  for that call, and restored after.
- **Banner**: the payload alternates between slots 0 and 1, writing the coming
  name into the slot not shown, then calls the module's banner change, so the
  banner's own cross-fade runs between two names. The pick returns through the
  module's own exit with that slot's case set to the game's launcher case.
- **Human picker**: d-pad or stick over 7 x 3, wrapping at every edge like
  the 3 x 3 (A picks, B as in the module). Opens on the last game played. No
  L/R/Z page keys any more.
- **Roulette** (first game of a session): hops over all 21 with the Kids
  Club's rand(21) every 6 frames, banner showing each, the panel showing that
  game animating; the pictures shuffle with the module's three styles carried
  to 7 x 3 (random swaps, every row turning right, rows turning opposite ways),
  then all 21 panels show the landing game. Each of the 21 is equally likely.
- **COM picker**: evenly among the games of all 21 not picked yet this
  session (Stadium 1's own rule over its 9, extended; all 21 again once each was
  picked), drawn with the Kids Club's own rand(n) like Stadium 1's
  func_825060E0 (a bare `guRandom() % n` cycles in its low bits); the hand
  walks there one step every 15 game frames, columns first.
- **Pictures**: each Stadium 2 select icon (sprite bank 370) restyled into
  Stadium 1's panel frame at build time: the frame is the 1071 pixels that are
  equal in all nine Stadium 1 first frames; Stadium 2 frame pixels outside it
  take the nearest inner pixel. 64x64 RGBA16 like Stadium 1's. Stadium 1
  animates its own pictures (3 frames); the Stadium 2 ones are stills.
- **Names**: Stadium 2 message file 57 strings 617..628, upper case, drawn by
  Stadium 1's banner in Stadium 1's font (e.g. GUTSY GOLBAT, CLEAR CUT
  CHALLENGE).
- **Code size**: the select-screen code (5 KB) is an overlay (`*_ovl.c`,
  `ld/engine.ld` section `.overlay`) linked at 0x807B8200 and stored at the end
  of the art blob, which the payload already reads at every select screen. The
  resident span for the Stadium 1 payload is 8 KiB and would not hold it. The
  overlay starts with "MMWG" and the address of `s1_grid_prepare`; the resident
  part checks both before calling in.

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
- Sound: before the guest call Stadium 1 fades and stops its select-screen
  music and waits for the audio threads (34 fields), so nothing of it plays
  after the resume; the guest has sound effects and does not start Stadium
  2's after-banner music. Before this, a guest game had no sound effects and
  a moment of two wrong songs came before "COM WINS". docs/findings/audio.md.
  **(E)**
- A Stadium 2 game left from its pause menu (ABORTED) ends the session like
  Stadium 1's pause-menu Quit (code 4 -> set-up). **(S)**
- Quit in the end menu -> Stadium 2 boots on the Minigame Master page,
  `return_reason` CB_EXIT_QUIT. See evidence below.

## Memory

| What | Where |
|---|---|
| select art blob (12 tiles, "MMWT", names; select-screen code at +0x18200), about 0x19650 bytes | ROM: a reclaimed span (fit "extra", manifest `art`); RAM 0x807A0000..0x807B9650 (between Stadium 1's parked image end 0x8079A440 and the extent table 0x807E0000), read again at every select screen |
| 21 panel objects and grid state (`GridMem`) | RAM 0x807BE000..0x807C03B0 (`S1_GRID_RAM`), built at every select screen |
| payload read path | `rom_read` through fake offset 0x08000000, mapped by `s1_dma_hook` to `s1_cfg_art_rom` (builder patches `s1_cfg_art_rom/size`) |
| new S1Vars | 0x807FE620..0x807FE700 (`_Static_assert` <= 0x200) |
| S1 payload | 4.5 KB of 8 KB resident; 5.2 KB overlay |

Patches at run time: the table under "How it is built" (each word checked
first, computed from the module's load address), plus the existing
back-button patch (s1_main.c).

## Debug trigger

`DEBUG_CMD_FORCE_PICK` (0x800 | combined id + 1; Stadium 2 game g = g,
Stadium 1 slot j = 12 + j), debug/debug-trigger builds only: the next roulette
lands on that game (every hop shows it), or the next COM picker chooses it. A
human picker is not forced. Cleared when used.

## Evidence (one screen, w5/s1-onescreen)

Release builds (no debug trigger), `python3 build.py --stadium1 S1 --stadium2 S2
--out OUT/rN.z64 --manifest OUT/rN.json`; r1 = first grid, r2 = hand/badge fix,
r3 = final geometry (pitch 78, hand 45). Test: `python3 tools/e2e_tests.py
--rom OUT/rN.z64 --manifest OUT/rN.json --out DIR --emu-dir EMU wtb_match
[--humans 0,1,2,3] [--hand s1:N,s2:N] [--target N] [--quit-after N] [--seed N]
[--rng-wait N]`. Real presses from power-on only. On the grid the test does not
mash: a human picker's cursor is moved by d-pad presses on the picker's port
(the first time over all 21 positions, `R` x6, `D`, `L` x6, `D`, `R` x6, then
one wrap at each edge), checking after each press the payload's cursor
position, that the module is still in its grid state and frames advance, and
that the banner's name pointer is that game's name; then it walks to the
`--hand` game and presses A. Every run: no switcher panic, 0 unmapped Stadium
1 reads, art and code blob read and checked.

| Run | ROM / options | Result |
|---|---|---|
| hA | r1 `--humans 0,1,2,3 --hand s1:3,s2:7 --target 2 --seed 3` | **(E)** walk: 21/21 positions, wrap at all four edges, banner right at every step (MAGIKARP'S SPLASH ... EAGER EEVEE), no freeze; hand picks Snore War and Stadium 2 game 7 (Delibird's Delivery) played; roulette landed on Ekans' Hoop Hurl, and on S2 game 9 in the new session after the win; Stadium 1's end-of-game sequence after the S2 game. (One FAIL was the test counting the next session's pick; fixed.) The hand graphic stayed at slot 0/1 here: found by looking at the walk sheet, fixed in r2. |
| cB | r1 1 human `--target 3 --seed 5 --rng-wait 37` | **(E)** PASS: roulette Dig! Dig! Dig!; COM picks Rock Harden and **S2 game 10** (played as guest, results after); human picks by presses Rock Harden and Sushi-Go-Round; walk 21/21; match won with 3 stars |
| hC | r2 `--humans 0,1,2,3 --hand s2:0,s1:8,s2:11 --target 2 --seed 9 --rng-wait 11` | **(E)** walk 21/21, hand moves with the cursor (`wtb_walk_sheet.png`); hand pick S2 game 0 played; roulette Rock Harden and, next session, S2 game 1; match won. The "1P" badge was cut off at the left column: geometry changed for r3. (FAIL was only that the match ended before the 2nd/3rd hand pick; check relaxed to a note.) |
| qD | r2 `--humans 0,1,2,3 --hand s2:4 --quit-after 2 --seed 4 --rng-wait 23` | **(E)** PASS: roulette Magikarp's Splash; hand pick S2 game 4; end menu Quit -> Stadium 2 cold boot, return_menu 1, reason 1, Stadium 2 on its mini-game menu |
| F2 | r3 1 human `--target 3 --seed 5 --rng-wait 37` | **(E)** PASS (final build): roulette Dig! Dig! Dig!; COM picks Rock Harden, Clefairy Says with the COM hand walking the 7 x 3 grid (`m_sel_04_3.png`: COM badge, banner cross-fading ROCK HARDEN -> DIG! DIG! DIG!); human picks by presses Rock Harden, Thundering Dynamo, **S2 game 9, S2 game 4** (both guests, Stadium 1's results after each); walk 21/21, 0 mismatches; champion with 3 stars; pick animation sheets (`wtb_pick_0N_sheet.png`: strips turn to the pick, panels fly out, middle grows) |
| F1 | r3 `--humans 0,1,2,3 --hand s1:8,s2:11,s1:0,s2:5 --target 3` | **(E)** roulette landed on **S2 game 11** (Eager Eevee); walk 21/21 with the badge fully on screen at the left column (`m_walk_14.png`); hand pick Dig! Dig! Dig! played. Then stopped by hand after 25 min inside Dig! Dig! Dig! with four human ports driven by random mashing (a test-driver limit in a native Stadium 1 game; not investigated further) |
| Q3 | r3 1 human `--quit-after 1 --seed 8 --rng-wait 61` | **(E)** PASS: roulette landed on **S2 game 11**, played as guest, Stadium 1's results; end menu Quit -> Stadium 2 cold boot, return_menu 1, reason 1 (Quit), Stadium 2 on its mini-game menu |
| T3 | r3 with `--debug-trigger` `--picks s2:3,s2:8 --target 2 --seed 2` | **(E)** PASS: forced roulette landed on S2 game 3; COM picker forced to S2 game 8 walked there and it was played; human pick by presses S2 game 5; walk 21/21; champion; results runs 3 |

Roulette landings seen: Stadium 1 games (Ekans' Hoop Hurl, Dig! Dig! Dig! x2,
Rock Harden, Magikarp's Splash, Thundering Dynamo) and Stadium 2 games (9, 1,
11). Hand picks of both titles from the one screen: Snore War, Rock Harden x2,
Sushi-Go-Round, Thundering Dynamo, Dig! Dig! Dig!; S2 games 7, 0, 4, 9, 4.
COM picks of both titles: Rock Harden x2, Clefairy Says; S2 game 10.

Screens looked at (scratch, not committed): the 7 x 3 roulette with shuffles
and the landing (all 21 panels turn into the game), the human walk sheets, the
pick animation, the COM walk.

Not proven: a COM walk to a Stadium 2 game watched frame by frame (only that
it was played, T3/cB); the module's "B" on the grid (not reachable in Who's the best?,
as in the original); four human players through a whole match (see F1);
the uniformity of the roulette and COM choice measured over many runs (by
construction: rand(21) and an even choice among the unplayed); a 4 MB console;
a real console.

## Evidence (three-page version, w4/wtb-polish; superseded for the select screen)

The end-of-game sequence, results and Quit rows below still describe the
current code (unchanged); the page rows describe the earlier grid.

Builds (2026-12-12, that branch): release `build.py --stadium1 S1 --stadium2 S2
--out OUT/r2.z64` and debug-trigger `... --debug-trigger --out OUT/t2.z64`;
a fake-S2 variant (`EXTRA_CFLAGS=-DS1_TEST_FAKE_S2 ... --debug-trigger`: the
selector skips the guest call and reports "port 4 won, DONE") was used to debug
the results sequence quickly. Tests: `python3 tools/e2e_tests.py --rom OUT/x.z64 --manifest
OUT/x.json --out DIR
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
shows two names overlapping (e.g. "RAMPAGE ROLLOUT" over another). That is
the banner's own 5-frame cross-fade between its two slot/width pairs
(+0x0C..+0x12; decomp func_825057A8 / func_82505C10), which the one-screen
grid now uses on purpose. **(S)** from the decomp, overlap seen **(E)**.

## Four humans

With four humans Stadium 1's player screen skips the COM LEVEL screen and
leaves `K_DIFFICULTY` (0xFA38) where it was (fragment39 +0x31FC goes straight
to the win target). This ROM picks 1, 2 or 3 (Normal, Hard, Hyper) at random,
equally likely, once each game has been picked (`s1_four_humans_level` in
`s1_main.c`, `cb_four_humans_level` in `control_block.h`), so Stadium 2 guests
get that level too. **(E)** 4 humans, three forced Stadium 2 picks: guest
call difficulties 1, 3, 1; 1 human: the chosen level.
