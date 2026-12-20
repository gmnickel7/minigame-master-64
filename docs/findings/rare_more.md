# Seven more rare Pokemon

Each player, each round, has a 1 in 10 chance (Celebi: 1 in 15) of being
drawn as the game's rare Pokemon. Looks and the instruction screen's names
only: the game plays exactly the same. The select-screen override
(`rare.md`) works for all of them with the cursor on the game itself.

| Game | Rare Pokemon | Engine | Code |
| ---- | ------------ | ------ | ---- |
| Gutsy Golbat | Crobat | Stadium 2 | `s2_swap.c` |
| Barrier Ball | Wobbuffet | Stadium 2 | `s2_swap.c` |
| Tumbling Togepi | Celebi (1 in 15) | Stadium 2 | `s2_swap.c` |
| Egg Emergency | Blissey | Stadium 2 | `s2_swap.c` |
| Thundering Dynamo | Raichu for a Pikachu seat, Electrode for a Voltorb seat | Stadium 1 | `s1_rare.c` (`s1_swap_*`) |
| Rock Harden | Golem (for Metapod and Kakuna) | Stadium 1 | `s1_rare.c` |
| Dig! Dig! Dig! | Sandslash | Stadium 1 | `s1_rare.c` |

In Thundering Dynamo the game itself picks which seats are Voltorb, so the
override's text reads `RAICHU OR ELECTRODE`. Umbreon/Espeon (Eager Eevee),
Seaking, Clefable and Raticate were tried and left out: they did not look
right in their games.

Marks: S = static (disassembly, data), E = seen in the emulator.

## Stadium 2 games: one table-driven swap

`s2_swap.c` does for four games what `s2_pichu.c` does for Pichu's Power
Plant, from tables (`s2_swap_data.h`, generated from the ROM's model data):

- the launcher's call that loads a game module goes through `s2_swap_run`,
  which knows the game by the module's ROM start and decides the rare players
  (forced by the override, or `s2_rare_roll`);
- the game's per-player model load and object set-up calls go through
  `s2_swap_load` / `s2_swap_model`;
- the species model (archive 6) and the animations the game needs (archive 7)
  load into a block of the game's own pool; the animation headers are copies
  with the game's lengths, so the game's timing is unchanged (S, E);
- size and height per Pokemon (tree scale, root height) and the instruction
  screen's four names per Pokemon are in the table.

Animations by the clock: a copy marked `ANIM_FREE` (0x524C) is drawn at a
frame taken from the CPU counter (`s2_pichu_frame` in entry.S: 30 frames a
second times the table's speed), so the Pokemon's own animation always plays
to its end and loops, whatever the game's counter does. The game's counter,
which its code reads, is untouched. Crobat, Wobbuffet and Celebi use it;
Crobat at four times (the game drives Golbat's flap near 60 a second, so this
is about twice as fast as Golbat).

Blissey (`track` in the table): Chansey's own animation numbers can't be
copied onto Blissey. Chansey's hip joint is built turned on its side
(resting turn 90, -53, 90 degrees), so her numbers turn Blissey about the
wrong axes; that made Blissey spin and jump (E). Instead every joint holds
Blissey's idle pose, and her hips follow a track generated with the table
(`hips_track`), timed on Chansey's animations as recorded frame by frame
with L and R pressed (E):

- holding a side (animations 1-3): Blissey's whole idle (file 0, all
  joints, its 47 frames run by the clock), at that side's place;
- moving between sides (4-9, 8 frames): she slides 140 units across, turns
  toward the side and leans into it, eased, as Chansey turns and slides;
- a catch (10-12, 10 frames): a small hop and a lean back at that side;
- hit by a Voltorb (13): a wobble that dies down; the end (14, 15): the idle
  sway.

Size 0x168, no lift: her feet stand on the ledge, here and on the
instruction screen. The game registers a catch at the height of Chansey's
hands, not her pouch, and the egg meets Blissey at the same height (E).
Outside the holds every joint but the hips holds the idle's first frame, so
the arms can jump a little when a side change starts.

Hooks: `tables/s2_swap_hooks.json`. Slots: entry.S +0x198..+0x1A8 (+0x1B0
and +0x1B8 spare).

## Stadium 1 games: one swap for three games

Each game loads its player model (`func_80019D18`) and binds its tree to the
four player objects (`func_8001BC34`) in its set-up. Both calls go through
`s1_swap_load` / `s1_swap_bind` (`tables/s1_hooks.json`):

| Game | Module (ROM) | Player model | Rare model |
| ---- | ------------ | ------------ | ---------- |
| Thundering Dynamo | 0x138F20 | 0xC5 Pikachu, 0xC6 Voltorb | 26 Raichu, 101 Electrode |
| Rock Harden | 0x1802B0 | 0x9B Metapod, 0x9E Kakuna (one load per player) | 76 Golem |
| Dig! Dig! Dig! | 0x185A10 | 0xA1 | 28 Sandslash |

- The rare seats are decided once per pick, as for Hypno (`rare.md`); the
  host passes forced seats in `cb->character[]` (any non-zero value).
- The battle model loads next to the game's model in the game's pool (only
  if 0x20000 bytes stay free after it).
- Animations: each game animation is mapped (`S1_MAP_*` in `s1.h`) to one of
  the battle model's own animations, which plays at its full length. The hips'
  sideways and forward position is pinned (as for Hypno) so no animation
  walks the Pokemon off its seat.
  - Thundering Dynamo: battle animation 3 while pedalling (it stays in
    place; 2 leaps), 4 to win, 7 to lose.
  - Rock Harden: 2 to harden, 8 (a flinch) when a rock hits an unhardened
    Golem, 7 and 3 for the end.
  - Dig! Dig! Dig!: 3 (claws) for digging. The game's own root motion is not
    copied: on Sandslash it made him jump from place to place (E).
- The animation kind is the game's with only its low two bits kept: Dig's
  digging animations have kind 10, and with bit 8 set Sandslash filled the
  screen (E).
- Size: the top joint's scale channels (value 1000 = as drawn in battles).
- The model files are added to `tables/s1_extents.json`.
- The Stadium 1 payload has a hard 0x2000-byte limit; with this code it is
  about 7.2 KB.

## Checked (emulator, forced states)

| Check | Result |
| ----- | ------ |
| Each of the seven with all four players forced, play | loads, plays, no CPU exception (E) |
| Rock Harden: rocks land on Golem; unhardened Golem flinches | yes (E) |
| Egg Emergency: Blissey and Chansey side by side, same L/R presses | same turns and slides at the same frames, no jumps (E) |
| Unit tests (`tests/`) | pass |

Not checked: Project64, a console.
