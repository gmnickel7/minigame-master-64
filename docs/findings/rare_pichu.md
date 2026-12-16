# Rare Zapdos in Pichu's Power Plant

One time in fifteen a player of Pichu's Power Plant is Zapdos instead of Pichu,
for that round and its "Play again" rounds. Only
the model, its animations and the name on the instruction screen change.
Code: `payload/src/s2/s2_pichu.c`, hooks `tables/s2_pichu_hooks.json`. The
shared roll and the select-screen override are described in `rare.md`.

All addresses are Stadium 2 (USA). The game is module 0x866 (launcher id 5,
ROM 0x299920, linked at 0x86600000). (E) marks what was seen in the emulator.

## What the game does

- Model: at module + 0x29A4 the game reads the species of each player's
  Pokemon record. 25 gives Pikachu's mini-game model 0xC9, anything else
  Pichu's 0x6B. The file is loaded by `0x8004DDF4(id)` (module + 0x29D0) and
  an object is made from its node tree by `0x8004DFEC(heap, id, tint)`
  (module + 0x2A14), once per player; the player number is at 0xCC(sp).
- The model id is read in one more place (module + 0x1430) to pick the
  radius of the spark, 8 or 20. The lightning is drawn at fixed positions
  from a table (module + 0x6B20), not from a node of the model, so it is in
  the right place for any model (E).
- Names: four pointers at module + 0x7334. Nine capitals fit the plate (E).
- Player objects: module + 0x7410 + 0x168 × player. +0x0C the model object,
  +0x1E the rotation (three s16), +0x24 the position, +0x30 the scale,
  +0x40 the animation state (+0x44 header, +0x48 frame as 16.16).
- Animations: every start is `jal 0x8003F210(object, n)`; the module has 24
  such calls. Pichu's twelve (E, read from the running game):

  | n | Frames | Kind | Used for |
  | - | ------ | ---- | -------- |
  | 0 | 24 | repeats | waiting |
  | 1 to 4 | 19 | once | turned to the right, left, upper, lower electrode |
  | 5 | 28 | repeats | the winner's dance |
  | 6 to 8 | 3 | once | still poses of the players who are behind, near the end |
  | 9 | 45 | once | a loser reels |
  | 10 | 10 | once | a short start |
  | 11 | 26 | once | a loser falls over |

- Timing: the game's code waits for the end of an animation
  (`0x8003EC34`) and for frames 12, 24 and 43 of some (module offsets
  0x1B74, 0x5004 and 0x4EF4). After a loser's fall has ended the game keeps setting
  its frame back to earlier ones, so the whole of animation 11 is shown
  again and again (E: the frame counter of a fallen player moves between 1
  and 24).
- Memory: after loading, the game's main pool has 0xB5F60 bytes (745 KB)
  free, on the instruction screen and in play (E).
- "Play again" does not load the models again (E).

## What the payload does

- `s2_pichu_setup` (launcher, 0x80072BD8, the call that hands the players
  their records in the Pichu case): after the original, decides who is rare.
  `s2_rare_roll(S2_RARE_ZAPDOS)` gives the select screen's override, or
  else 1 in 15 for each player. (The code keeps a table per kind of rare
  Pokemon, `KINDS`; Raikou was tried in the same way and dropped.)
- `s2_pichu_run` (0x80072BF8, the launcher's call of the game): runs the
  game, then forgets the block of this round.
- `s2_pichu_load` and `s2_pichu_model` (the two calls above): before the
  first player's file, if any player is rare, one block is taken from the
  game's main pool (only if the pool keeps 256 KB beyond it) and Zapdos's
  battle model (file archive 6, member = species) and its six
  animation files (archive 7) are loaded into it. A rare player gets that
  model and its name; the player's own model file is not loaded. If anything
  is not as expected, the players get Pichu.
- The model's own scale (command 0x1C at tree + 0x18) is rewritten, and the
  model gets a table of twelve animations in the game's order. Each entry
  is a copy of an animation header of the Pokemon with Pichu's length and
  kind for that number, so everything the game waits for happens on the same
  frame as with Pichu. The copy also names the frame of the file to start
  at; `s2_pichu_frame` (engine, 0x8003E83C in the animation tick
  0x8003E7B0) adds it to the frame that is drawn, for headers inside this
  round's block that carry the mark. The frame the game reads is unchanged.
- `s2_pichu_anim` (all 24 animation starts): a rare model has no "turned"
  poses, so the object is turned as a whole towards the electrode, and
  placed for the animation (Zapdos is lifted to hover in the middle of the
  room and is lower for its last pose).

| Game's animation | Zapdos (file, from frame) |
| ---------------- | ------------------------- |
| waiting, turned | 0 hovering |
| winner | 2 spin, whole file |
| still poses | 0 at 5, 26, 47 |
| loser reels | 5 hurt, 0 |
| short start | 5 hurt, 14 |
| loser falls | 5 hurt (down, wings folded), 45 |

Dizzy stars: the game puts a loser's stars over the first "attachment
point" its model records while drawing (node type 27, engine 0x8003C344,
table at object + 0xA8). Pichu has one, on its head. Zapdos has several and
its first is a wing tip, so the stars flapped with the wing (seen on
Project64). The payload turns every point of Zapdos's tree but its head
(tag 11) into a plain group node (type 28), so the head is first (E: the
table then starts with tag 11, and the stars sit over the head).

Zapdos's own faint (file 4) and its file 3 leave the room, so they are not
used.

## What was run (emulator, forced states)

- Select screen, cursor on Rock Harden, player 1: R, L, Z, C-Up made player
  1 Zapdos with the text and Zapdos's cry; a second C-Up did nothing.
  C-Right after a new R, L, Z added player 2. A C button with no R, L, Z
  before it, player 2's pad and other tiles did nothing.
- A round with three Zapdos and one Pichu, and one with four Zapdos: the
  approved names showed, the rounds finished, "Play again" kept the same
  Pokemon without loading anything, and the next load from the select
  screen had four Pichu and the whole pool free again (0xB5F60). Free pool
  with four Zapdos: 0xB2800.
- Odds set to "always": Mini-Game Champion with every Stadium 2 round
  turned into this game, three rounds of four Zapdos, played to the end of
  the match and back to the menu. (Raikou and Zapdos together were also run
  through Champion and a Who's the best? match before Raikou was dropped.)
- RESET in the middle of a round with rare players: back to the menu, no
  override left, and the next round had four Pichu and the whole pool free.

Not run: Project64 and a console.
