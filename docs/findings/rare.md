# Rare Pokemon: Jynx in Streaming Stampede, and the select-screen override

One time in ten, a player of Streaming Stampede (the counting game) is
Jynx instead of Cleffa or Igglybuff. Only the model, its animations and its
name on the instruction screen change; the game plays the same. This file
records what the hooks rely on and how each fact was checked. "Emulator"
means a headless mupen64plus run of a build of this repository, with RAM
pokes to force the state under test.

Shared code is in `payload/src/s2/s2_rare.c`, Jynx in
`payload/src/s2/s2_jynx.c`, the hooks in `tables/s2_jynx_hooks.json` and
`tables/s2_rare_hooks.json`.

## The roll and the override

- `s2_rare_roll(which)` gives the slots that are rare in the round that
  starts now: every slot named by the override, and each other slot with a
  chance of 1 in `s2_rare_odds[which]` (10 for each Stadium 2 rare Pokemon, 15 for Zapdos;
  Hypno's seats are rolled by the Stadium 1 payload, `S1_RARE_ODDS`). The
  random number is a hash of the CPU's cycle counter, so the games' own
  random numbers are untouched and a round plays out as it would have. A
  simulation of the hash gives 10.0% per slot.
- `s2_rare_force[which]` is the override: bit p makes slot p rare in the
  next load of that Pokemon's game. Taking it clears it.
- The roll happens when the game loads its player models. "Play again" in
  the end menu restarts the game without loading, so the same four Pokemon
  stay; the next load rolls again. Emulator: forced slot 0, 1, 2 and 3 in
  turn gave exactly that one Jynx, and the load after each gave none (odds
  set to "never" for the check).

### Adding another rare Pokemon

1. Give it the next `S2_RARE_*` index in `payload/src/s2/s2.h` and raise
   `S2_RARE_COUNT`.
2. Add its odds to `s2_rare_odds[]` and its select-screen row (game id under
   the cursor, national number for the cry, name for the red text) to
   `rare_rows[]` in `s2_rare.c`.
3. In its game's hook, call `s2_rare_roll(index)` once per round (or
   `s2_rare_take(index)` and a roll of its own).
4. Pick hook slots after the last one taken in `payload/src/s2/entry.S`
   (taken: +0x130..+0x150 Jynx and the override, +0x160 Scizor,
   +0x168..+0x190 Zapdos, +0x198..+0x1B8 the shared swap,
   `rare_more.md`) and keep big model data in `RARE_ARENA`
   only while its game runs, or in the game's own pool when it has room
   (`rare_pichu.md`).

### Entering the override

On the mini-game select screen, with the cursor on the Pokemon's game,
player 1 presses R, then L, then Z, then one C button: C-Up, C-Right, C-Down
or C-Left for player 1, 2, 3 or 4.

| Pokemon | Game it appears in | Cursor on |
| ------- | ------------------ | --------- |
| Jynx | Streaming Stampede | Streaming Stampede |
| Hypno | Snore War | Snore War |
| Scizor | Clear Cut Challenge | Clear Cut Challenge |
| Zapdos | Pichu's Power Plant | Pichu's Power Plant |
| Crobat | Gutsy Golbat | Gutsy Golbat |
| Wobbuffet | Barrier Ball | Barrier Ball |
| Celebi | Tumbling Togepi | Tumbling Togepi |
| Blissey | Egg Emergency | Egg Emergency |
| Umbreon or Espeon | Eager Eevee | Eager Eevee |
| Seaking | Magikarp's Splash | Magikarp's Splash |
| Clefable | Clefairy Says | Clefairy Says |
| Raticate | Run, Rattata, Run | Run, Rattata, Run |
| Raichu or Electrode | Thundering Dynamo | Thundering Dynamo |
| Golem | Rock Harden | Rock Harden |
| Sandslash | Dig! Dig! Dig! | Dig! Dig! Dig! |

The eleven added later are described in `rare_more.md`.

- Only the order of new presses counts. Buttons may be held for any number
  of frames and may overlap; any other new press starts over.
- A line of red text (`JYNX ENABLED 2P`) shows for a moment and the
  Pokemon's cry plays.
- An override that was not used is forgotten when the select screen comes up
  again.
- Hooks: the menu fragment's end-of-frame call (menu + 0xBC4) and a call in
  its exit code (menu + 0x1588). Emulator: R, L (while R is still down), Z,
  C-Right on Eager Eevee showed the text and made player 2 a Jynx in the
  next Streaming Stampede.

## Streaming Stampede's players

The game is module 0x869 (ROM 0x2CD3B0, linked at 0x86900000).

- Its player loop (module + 0x938..0xB64, `s2` = player) reads the player's
  species (173 Cleffa, 174 Igglybuff), loads one model file per player with
  `0x8004DDF4(id)` (file archive 12: 0x72 or 0xBA Cleffa, 0x77 or 0xCD
  Igglybuff) and builds an object with `0x8004DFEC(heap, id, tint)`. The
  eight calls are the hooks `s2_jynx_load_*` and `s2_jynx_model_*`.
- A mini-game model file and a species model file (archive 6, member =
  species; the battles and the select screen's previews use them) have the
  same layout: a code module linked at 0x8FF00000 whose entry returns a
  header with a node tree table (+8), a body animation table (+0xC) and a
  face track table (+0x10).
- A mini-game model carries its animations and its body table holds pointers
  to them. A species model's table holds file numbers of its member in
  archive 7. The engine's loader for those (0x8004186C) turns four offsets in
  an animation's header into pointers; the payload does the same and writes
  the pointers into the loaded model's table.
- The game starts body animation `i` with `0x8003F210(object, i)`: 0 while
  waiting (restarted whenever it ends), 1 when the booth sinks at the end,
  2 cheering (start of a question, right answer, booth rises), 3 wrong
  answer. Jynx's files for them are 0, 5, 2, 5: 0 is her looping stance
  (the header's first word is 1; the others are 2, play once), 2 is the kiss,
  5 a slap. Files 4 and 6 swing outside the booth and are not used.
- The game goes back to animation 0 after 2 or 3 only if that one has ended
  while the answer is still shown, about 77 animation frames (emulator: a
  76-frame one was restarted in the last frames, a 92-frame one never, and
  it stayed on its last frame through the next question). The game's own
  run 19 to 50 frames. Jynx's are cut to 60 played frames in the loaded
  copy. Emulator, two questions: every Jynx is back on animation 0 within
  125 frames of the answer.
- A node tree begins with the model's own scale (command 0x1C at tree +
  0x18). Mini-game models say 1.0 and the game scales its objects (1/15 on
  the instruction screen, 0.075 in the booth); Jynx's says 0.1. It is
  rewritten to 1.0 in the loaded file. Emulator: at that size her hands and
  hair stay between the booth's posts and the counter panel is in front of
  her, as for the game's own Pokemon.
- The instruction screen places each player's object and starts animation 0
  (module + 0x10BC, hook `s2_jynx_portrait`); a Jynx is made 0.9 as large
  there so that she sits in the oval.
- The instruction screen's four names are pointers at module + 0xF9FC,
  written by the library's 0x87F06734 from the text file's four names per
  species (Cleffa: CLEFSOR, FANCLE, EFFACLE, CLEYFOR) before the models are
  loaded. A Jynx slot's pointer is replaced with that slot's Jynx name.

## Memory

- The game ends its loading with about 117 KB of its main pool left
  (emulator, 9000 frames: nothing is allocated afterwards). Jynx's model is
  78 KB unpacked, a Cleffa is 20 KB. Three Jynx loaded into the pool run it
  dry (seen as a white screen), so nothing of Jynx goes into the pool except
  her object, which is smaller than the model file she replaces.
- Her model and three animation files (114 KB) are loaded into RAM
  0x807C1000..0x807E0000 (`RARE_ARENA` in `control_block.h`), with the
  engine's own loader for a caller's arena (`0x80004A40(arena, archive,
  index)`). All Jynx of a round share them. That range is above the parked
  image (at most 0x39A440 bytes from 0x80400000; `PARK_LIMIT` is now
  0x807A0000) and above what Stadium 1's select screen uses while it is up
  (to 0x807C1000), and below the extent table.
- The engine's pointer check 0x80003240 returns 0 for an address at or above
  its RAM size word (0x800871F4, 4 MB). The word is raised to the end of the
  arena when a round has a Jynx and put back at the next load. Its only
  other readers are the segment 0 set-up (a size) and the crash screen's
  frame buffer address.
- If any file does not look as expected, the players get the game's own
  models.

## What was run

| Check | Result |
| ----- | ------ |
| Four forced Jynx, full round of five questions to the end menu | no CPU exception, winner screen and menu as usual |
| Slots 0..3 forced one at a time, then a load without override | exactly that Jynx, then none |
| Who's the best? with Streaming Stampede picked twice, every slot Jynx | both guest games ran and returned to Stadium 1 |
| Override entered with held, overlapping presses | text shown, player 2 is Jynx |
| Unit tests (`tests/`) | pass |
