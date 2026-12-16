# Eleven more rare Pokemon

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
| Eager Eevee | Umbreon or Espeon (even chance) | Stadium 2 | `s2_swap.c` |
| Magikarp's Splash | Seaking | Stadium 1 | `s1_rare.c` (`s1_swap_*`) |
| Clefairy Says | Clefable | Stadium 1 | `s1_rare.c` |
| Run, Rattata, Run | Raticate | Stadium 1 | `s1_rare.c` |
| Thundering Dynamo | Raichu for a Pikachu seat, Electrode for a Voltorb seat | Stadium 1 | `s1_rare.c` |
| Rock Harden | Golem (for Metapod and Kakuna) | Stadium 1 | `s1_rare.c` |
| Dig! Dig! Dig! | Sandslash | Stadium 1 | `s1_rare.c` |

Sentret was asked for as an option in Run, Rattata, Run; Stadium 1 has no
Sentret model, so Raticate it is. In Thundering Dynamo the game itself picks
which seats are Voltorb, so the override's text reads `RAICHU OR ELECTRODE`.
Entering the override twice for one player on Eager Eevee switches between
Umbreon and Espeon.

Marks: S = static (disassembly, data), E = seen in the emulator.

## Stadium 2 games: one table-driven swap

`s2_swap.c` does for five games what `s2_pichu.c` does for Pichu's Power
Plant, from tables (`s2_swap_data.h`, generated from the ROM's model data):

- the launcher's call that loads a game module goes through `s2_swap_run`,
  which knows the game by the module's ROM start and decides the rare players
  (forced by the override, or `s2_rare_roll`; Umbreon or Espeon by a coin);
- the game's per-player model load and object set-up calls go through
  `s2_swap_load` / `s2_swap_model` (Eager Eevee's set-up passes a tint, so it
  has its own slot that moves it into place);
- the species model (archive 6) and the animations the game needs (archive 7)
  load into a block of the game's own pool; the animation headers are copies
  with the game's lengths, played through `s2_pichu_frame` (S, E);
- size and height per Pokemon (tree scale, root height) and the instruction
  screen's four names per Pokemon are in the table.

Hooks: `tables/s2_swap_hooks.json`. Slots: entry.S +0x198..+0x1B8.

Free pool with three rare players, on the instruction screen (E): Gutsy
Golbat 0x48170, Barrier Ball 0xD9FA0, Tumbling Togepi 0x559D0, Egg Emergency
0x6FCA0, Eager Eevee 0x5F7D0.

## Stadium 1 games: one swap for six games

Each of the six games loads its player model (`func_80019D18`) and binds its
tree to the four player objects (`func_8001BC34`) in its set-up. Both calls
go through `s1_swap_load` / `s1_swap_bind` (`tables/s1_hooks.json`):

| Game | Module (ROM) | Player model | Rare model |
| ---- | ------------ | ------------ | ---------- |
| Magikarp's Splash | 0x120A10 | 0xAD | 119 Seaking |
| Clefairy Says | 0x1278D0 | 0xB1 | 36 Clefable |
| Run, Rattata, Run | 0x12DF40 | 0xAF | 20 Raticate |
| Thundering Dynamo | 0x138F20 | 0xC5 Pikachu, 0xC6 Voltorb | 26 Raichu, 101 Electrode |
| Rock Harden | 0x1802B0 | 0x9B Metapod, 0x9E Kakuna (one load per player) | 76 Golem |
| Dig! Dig! Dig! | 0x185A10 | 0xA1 | 28 Sandslash |

- The rare seats are decided once per pick, as for Hypno (`rare.md`); the
  host passes forced seats in `cb->character[]` (any non-zero value).
- The battle model loads next to the game's model in the game's pool (only
  if 0x20000 bytes stay free after it). Its animation tables are replaced,
  in RAM, by copies of its idle animation that carry the length and loop
  point of each animation the game uses, so everything the game times on
  animations is unchanged. The engine holds each channel's last value past
  its end (S: `0x800167B4`), so a long game animation on a short idle is
  safe. Face animations: copies of the battle model's first one, the same way.
- The animation kind is the game's with only its low two bits kept: Dig's
  digging animations have kind 10, and with bit 8 set on Sandslash's copies
  the model filled the screen while digging (E).
- Size: the top joint's scale channels (value 1000 = as drawn in battles)
  per Pokemon. Magikarp's Splash and Dig! Dig! Dig! take the position
  channels of the top joint and the hips from the game's own animation, so
  Seaking jumps and Sandslash digs with the game (E).
- The model files are added to `tables/s1_extents.json` (seven archive
  members, about 600 KB of ROM).
- The Stadium 1 payload has a hard 0x2000-byte limit; with this code it is
  about 7.8 KB.

## Checked (emulator, forced states)

| Check | Result |
| ----- | ------ |
| Each of the 11 with players 2-4 (or all four) forced, instruction screen and play | loads, plays, no CPU exception (E) |
| Override for all 15 rows, players 1-4, on each game's own square | the right row and player, nothing else (E) |
| Eager Eevee override entered twice | Espeon; in game Espeon and Umbreon both shown (E) |
| Play again on Gutsy Golbat, Egg Emergency, Eager Eevee | same Pokemon, round finishes, back to select (E) |
| Unit tests (`tests/`) | pass |

Not checked: Project64, a console.
