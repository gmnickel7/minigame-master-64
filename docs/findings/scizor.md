# Rare Scizor in Clear Cut Challenge

Each player of Clear Cut Challenge has one chance in 10 per round to be Scizor
instead of Scyther or Pinsir. Code: `payload/src/s2/s2_scizor.c`, hook table
`tables/s2_scizor_hooks.json`, static tests `tests/test_scizor.py`, emulator
checks `tools/scizor_tests.py`.

Tags as in stadium2.md: R = read from the ROM, E = run in the emulator.

## The game already has a Scizor

Stadium 2 lets a Scizor from a Game Boy cartridge play this game, so
everything needed is in the original:

- The game's set-up (module 0x865 + 0x5C0C) reads the species byte of each
  player's Pokémon record and stores a mini-game model id: 127 (Pinsir) →
  0x37, 123 (Scyther) → 0x7A, any other species → 0xB3, the mini-game
  Scizor (R, E).
- The model id is read again in two places only: Pinsir's extra sound at
  three animation frames (0x865 + 0x3D70..0x3E24) and the choice between
  Pinsir's and the others' end-of-round animations (0x865 + 0x89C0). Scizor
  takes the Scyther path in both, so the round plays out as for Scyther (R).
- The instruction screen shows the game's own Scizor names for the four
  slots: SLICER, DICER, CHOPPER, CUTTER (E).
- Champion mode's post-game credits the winner's species through an 18-entry
  species table in the shared library (0x87F + 0x113D0); 212 (Scizor) is
  entry 4 (R). A Champion match forced to end on a round of four Scizor ran
  through the tie-break quiz and the ceremony back to the menu (E).
- Free main pool on the instruction screen: 571 KB with no Scizor, 556 KB
  with one, 507 KB with four (E).

## Where the record comes from

The launcher loop has one case per game. Each calls
`func_80072070(ctx, human mask)` (`s2_minigame_set_humans`) before the game's
module is loaded; for Clear Cut Challenge the call is at 0x80072B80. It runs
shared-library code (0x87F + 0xEC10) that stores, for every player, a pointer
to a 92-byte Pokémon record (species at +4, name at +0x38) in the player's
per-game pointer table: `ctx + 0x6C0 * player + 4 * game`. Clear Cut
Challenge is game 2, so its pointers are at +8 (E, write watchpoint).

- Humans point into their own block; computer players point into a shared
  pool (ctx + 0x1BB8 on), and several of them can share one record. Writing
  the species through the pointer would change every player sharing it.
- The pointers are stored again before every round started from the select
  screen, the Champion board or Who's the best?. "Play again" in the end
  menu restarts the round inside the game's module without this call, so the
  same Pokémon play again, as in the original.

## The change

Hook `s2_scizor_setup` replaces that one `jal` with a call to payload slot
+0x160. The payload calls the original, then for each rare player copies the
record it was given into a private record, sets the species to 212 and the
name to SCIZOR, and points the player's game-2 entry at the copy. Nothing in
the game's module is patched.

- Rare players: the forced mask `s2_rare_force[S2_RARE_SCIZOR]` of the shared
  `s2_rare.c` (bit p = player p; cleared by the call) or the shared roll
  `s2_rare_roll`, 1 in `s2_rare_odds[S2_RARE_SCIZOR]` per player (10; 0
  switches the roll off for tests, 1 makes every player Scizor).
- The roll hashes the CPU counter. The game's random numbers are not read
  or advanced, so the round is the one that would have been played.
- `s2_scizor_last` holds the mask of the round set up last (tests).

## Checks (E)

`tools/scizor_tests.py` forces every state from a savestate on the select
screen:

- forced masks 0, 1, 2, 4, 8, 15 load model 0xB3 for exactly those players;
- odds 1 gives four Scizor, and the forced mask is cleared after use;
- a full round with four Scizor reaches its result and the end menu; the
  next round from the select screen has no Scizor;
- over 256 KB of main pool stays free.
