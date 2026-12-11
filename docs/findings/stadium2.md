# Stadium 2 (USA) mapping for the host and guest roles

Scope: what the combined ROM needs to know about Pokémon Stadium 2 (USA) to boot
straight into its mini-game mode, launch any of its 12 mini-games on request, and
hand a foreign (Stadium 1) game into its launcher loop. Machine-readable versions:

- `tables/s2_usa.json` – engine addresses, launcher and context layout, game table,
  menu fragment notes, hook sites with expected original words, fragment list,
  partial ROM usage. The `hooks` section is already in the builder's hook-table
  format but is kept inside this file so `build.py` does not apply it by accident.
- `tables/s2_usa_symbols.ld` – 119 `PROVIDE()` symbols for the S2-side payload.

Only addresses, sizes and short expected-instruction words are recorded. No game
code, data, screenshots or patched ROMs are in this repository.

## How facts were established

| Tag | Meaning |
|---|---|
| S | symbol names and split layout from pret/pokestadiumgs (it has almost no matched C; names are mostly `func_XXXXXXXX`) |
| M | function matched against the pret/pokestadium (Stadium 1) decomp by comparing instruction streams (448 exact matches) |
| R | read directly from the ROM by disassembly or table walk |
| E | run in the emulator harness (mupen64plus core, angrylion video) with breakpoints, memory watchpoints, a core-level cart-read log and screenshots, on the user ROM or on a scratch copy patched in place with a recomputed 6103 checksum |

Confidence: **high** = confirmed by E; **medium** = M/R agree, not exercised
("static only"); **low** = inferred. Everything marked medium or low should be
treated as static only.

Things learned about method that the next person will want to know:

- RAM pokes from a breakpoint at `Main` did not stick for boot-time experiments.
  Patched scratch ROMs (with a recomputed checksum, since the core runs the real
  IPL3) are the reliable way.
- The harness must run with video enabled. With the dummy video plugin the game
  stalls and breakpoints never fire.
- Memory-watchpoint callbacks report physical addresses.

## Two corrections to the plan

1. **Stadium 2 uses the Expansion Pak when one is present.** `Util_InitMainPools`
   (0x80003338) calls `osGetMemSize` and ends the main pool at
   `0x80000000 | memsize`. With 8 MB the cart-read log shows load targets up to
   0x807FFA90 (E). The plan assumed S2 stays below 4 MB by itself; it does not.
   One word fixes it: the `jal osGetMemSize` at 0x80003340 becomes `lui v0,0x40`.
   With that patch the cached size reads 0x400000 and no load target exceeded
   0x803FFA90 in any later run, including all 12 games (E, high). `osGetMemSize`
   has no other caller (R).
2. **The 0x3000000–0x3C00000 span is not streamed audio.** It is the inside of
   file-table archive 7 (0x2D7D000–0x3FD5000, 18.34 MB): 282 uncompressed
   per-species Pokémon models, the analogue of Stadium 1's `pokemon_models` (R,
   medium). In boot + menu + 12-game traces only its 0x11B0-byte header was read
   (E). The audio guess does hold for 0x4FB680–0x1550000 (see "Large spans").

## Boot and engine

| Item | Value | Source | Confidence |
|---|---|---|---|
| Entry | 0x80000400 (ROM 0x1000) | R | high |
| Boot segment | ROM 0x1000–0xA8A80 → 0x80000400–0x800A7E80 | S,R | medium |
| BSS | 0x800A7E80, size 0x8C5F0, ends 0x80134470 | R | medium |
| Main / idle thread | 0x80001530 / 0x80001460 | S | medium |
| Game thread | `Game_Thread` 0x80064FB0 (thread id 6), init 0x80064ED0, one-time init 0x80064F54 (called from the N64-logo fragment) | S,R | medium |
| Heap | main pool from 0x80134470 to `0x80000000 \| memsize`; cached size 0x800871F4 | R,E | high |
| 4 MB ceiling literals | `Util_CheckStubMemArea` compares with 0x80400000 at 0x800037C0 and 0x800037EC | R | medium |
| Pool push / pop | 0x80002B44 / 0x80002BF8 `(u32 tag)` | M,E | high |
| Pool alloc / free / try_free / init / available | 0x80002984 / 0x800027F0 / 0x800029E0 / 0x80002680 / 0x80002B24 | M | medium |
| Fragment load | 0x800047F8 `void *(idx, romStart, romEnd)`, idx = module id − 0x810 | M,E | high |
| Fragment load and call | 0x80064CE8 `(idx, romStart, romEnd, a, b)` → `entry(a, b)`, then try_free | M,E | high |
| Relocation | 0x80002210; loaded-address lookups 0x800024A0, 0x80002568; pointer resolver 0x80003240 | M | medium |
| Asset segment load | 0x80004638 `(segment, romStart, romEnd, 0)` | M | medium |
| Raw ROM file load | 0x800042C0 `(romStart, romEnd, 0, 0)` | R | medium |
| Yay0 | 0x8000B6C0 | M (0.97) | medium |
| Cart read funnel | func 0x800066EC → `osEPiStartDma` 0x8007BF00 (call at 0x80006744), queue 0x800D0474 | M,R | medium |
| Other `osEPiStartDma` callers | 0x80006630, 0x800066B8, 0x800067CC, 0x800350EC, plus libultra flash | R | medium |
| FlashRAM | libultra: init 0x80078CD0, read 0x80084FC0, write array 0x8007ECE0, write buffer 0x8007F1E0, erase 0x80076010 | S,R | medium |
| Controller read | `Cont_StartReadInputs` 0x80005EE0; setup 0x8000644C calls `osContInit` | M | medium |
| RNG | menu LCG: state 0x80124D50, seed 0x80035700, next 0x8003570C; `MathUtil_Random16` 0x8000B524 | M,R | medium |
| Scheduler | struct 0x800CD020; current-task pointers 0x800CDA34–0x800CDA44 (Stadium 1 layout shifted by 0x240) | M | medium |
| File table | ROM 0x437610: stamp, then 19 archive offsets at 0x437620; RAM copy 0x80124D00 | R,E | high for archives 1, 2, 12 |

The fragment format is the same as Stadium 1 (0x20 header, `FRAGMENT` magic,
reloc table of `(type<<24)|offset`). Only addresses at or above 0x81000000 are
relocated, so an engine or payload `jal` written over a fragment word that has no
reloc entry survives loading. All 88 fragment headers are listed in the JSON.

### Game state machine

`gCurrentGameState` is at 0x8009DE94 (previous state at 0x80128BE4), set by
0x80064DFC. The game thread loops over `state = func_80064C20(state)` and a
19-entry handler table at 0x800A53D0 (index state − 1). `func_80064C20` is a
copy-protection check: it reads the ROM word at 0xB0000E38 and wants a fixed low
half, otherwise it forces a bad state. That ROM word must stay where it is.

- State 17 (boot): N64-logo fragment (ROM 0x10CF70–0x10D470, which also runs the
  one-time init), then the intro fragment (ROM 0x33CB00–0x357D20), then state 1.
- State 1: title and attract loop.
- State 10: `func_800354B4(6,0,0); func_800727D4(0); set_state(3); func_800355D4()`
  – the whole mini-game mode is one call.

### Hooks confirmed on a scratch ROM (E, high)

| Name | Address | Expect | Replace | Effect |
|---|---|---|---|---|
| `s2_force_4mb` | 0x80003340 | 0x0C01E858 | 0x3C020040 | never use RAM above 4 MB |
| `s2_skip_intro` | 0x80065B88 | 0x0C01933A | nop | no intro movie |
| `s2_boot_to_minigames` | 0x80065B94 | 0x24040001 | 0x2404000A | boot lands on the mini-game top menu about 200 frames after power-on (N64 logo still shows) |
| `s2_loop_minigames` | 0x80065128 | 0x24040003 | 0x2404000A | B at the top menu reloads the same menu instead of leaving to the main game |

0x80065B88 is also the earliest safe hook point: heap, scheduler, controllers and
the file table are initialised, and nothing of the title has loaded.

## Mini-game launcher

`func_800727D4(arg)` at 0x800727D4 (E). `arg` 0 is the menu-driven mode, 1 is the
attract demo.

1. Push pool tag `mini`. Load modules 0x81A, 0x87F (shared mini-game library),
   0x810, 0x819.
2. `func_80072184(ctx)` resets the context, `func_80072740(ctx)`,
   `func_800721D8(ctx+0x2208)`.
3. `arg == 0`: `next = -1`. `arg == 1`: `next` = entry of a 12-entry demo table,
   mode 4, COM level 1, human mask 15, then `func_80072030(ctx, mask, 0)`
   (player and COM set-up).
4. `func_80072070(ctx, mask)`, `func_80072774(ctx)`.
5. Loop: push `zmgm`; dispatch on `next` (−1 menu, 0–11 game, 254 results and
   award, anything else nothing); `func_800723FC(ret, &next)`; pop `zmgm`; stop
   when `next == 255`.
6. `func_800727A4(ctx)`, `func_80035424(2)`, pop `mini`.

Every game entry is called as `entry(0, ctx)`.

### Context (`ctx` = 0x801291E0)

| Offset | Type | Meaning | Confidence |
|---|---|---|---|
| +0x0000 | 4 × 1728 bytes | per-player blocks (18 Pokémon × 92 bytes at +48) | medium |
| +0x2180 | u8 | mode: 0 Play a Mini-Game, 1 Champion, 2 1P Quiz, 3 Quiz for All, 4 attract demo | high |
| +0x2181 | s8 | COM level; Normal = 1 | high for Normal, low for the others (guess: Easy 0, Hard 2, Very Hard 3) |
| +0x2182 | u8 | human bitmask, bit i = port i | high |
| +0x2183 | s8 | game id chosen on the select screen (default 5); games ran fine with it stale | high |
| +0x2184 | s32 | flow state: 0 top menu, 1 single play, 2 champion, 3–6 results flow | high for 0–2 |
| +0x2188 | s32 | champion coin target (default 7, menu offers 5–9) | medium |
| +0x218C | u8[4] | die values | medium |
| +0x2190 + 0x18·i | struct | champion record: +0 coins, +8 pending award, +0x10 win count, +0x16 flags (0x80 = won the last game, 0x40 leader) | high for coins and 0x80 |
| +0x2208 | struct | results block handed to the results fragments | medium |

### Game table (names confirmed from each instruction screen, E)

| Id | Game | Module | ROM | Extra libraries |
|---|---|---|---|---|
| 0 | Gutsy Golbat | 0x861 | 0x25A670–0x266A40 | 0x87D |
| 1 | Topsy-Turvy | 0x860 | 0x246620–0x256000 | 0x87C |
| 2 | Clear Cut Challenge | 0x865 | 0x2894B0–0x299920 | – |
| 3 | Furret's Frolic | 0x862 | 0x266A40–0x275E20 | 0x87D, 0x87C |
| 4 | Barrier Ball | 0x863 | 0x275E20–0x27E4C0 | 0x87D, 0x87C |
| 5 | Pichu's Power Plant | 0x866 | 0x299920–0x2A24E0 | – |
| 6 | Rampage Rollout | 0x864 | 0x27E4C0–0x2894B0 | 0x87D, 0x87C |
| 7 | Streaming Stampede | 0x869 | 0x2CD3B0–0x2E1080 | 0x87C |
| 8 | Tumbling Togepi | 0x867 | 0x2A24E0–0x2B1540 | – |
| 9 | Delibird's Delivery | 0x86A | 0x2E1080–0x2F2F50 | 0x87C |
| 10 | Egg Emergency | 0x868 | 0x2B1540–0x2BB830 | – |
| 11 | Eager Eevee | 0x86B | 0x2F2F50–0x303510 | 0x87C |

Libraries: 0x87C = ROM 0x256000–0x25A670, 0x87D = ROM 0x335DC0–0x3365F0. The
library column is static only. Module 0x86C (about 1 KB) has no known role.
Instruction screens belong to the game modules and shared library, so they come
for free with a launch.

### Results

All 12 games call the shared-library function linked at 0x87F0A098 with one
won/lost argument per player. In champion mode it sets bit 7 of
`ctx+0x21A6+0x18·i` for each winner (E, watchpoint). The game's return value goes
to `func_800723FC(ret, &next)`:

- 0 = finished in free play (E), 2 = finished in champion mode (E), 1 = backed
  out (static only).
- Mode 4 sets `next = 255`. Champion with `ret == 2` counts winner flags, may run
  the results fragments, and updates coins. Otherwise `next = -1` (back to the
  menu fragment).

A full champion round with one human and three COM players, and a full all-COM
round started directly, both produced `ret == 2` and one winner flag (E).

## Launching a game directly (guest role)

Presetting `next` (the `addiu t0,zero,-1` at 0x800728DC) is not enough: 10 games
start, but Furret's Frolic stays black and Streaming Stampede hangs on its
instruction screen with no 1P Pokémon, because player set-up
(`func_80072030`) only runs on the demo path (E).

What works (E, high for one human and for all-COM):

| Address | Expect | Change | Purpose |
|---|---|---|---|
| 0x80065120 | 0x00002025 | `addiu a0,zero,1` | call the launcher on the demo path |
| 0x80072908 | 0x240D0004 | immediate = mode | 0 single play, 1 champion |
| 0x80072930 | 0x858C5B00 | `addiu t4,zero,game` | game id |
| 0x80072934 | 0x240E000F | immediate = human mask | who is human |

Tested: ids 3, 7 and 5 with one human; id 5 with mode 1 and mask 0 to the end.

For the payload, do not patch immediates. Replace the single
`jal func_80072030` at 0x80072950 (expect 0x0C01C80C) with a `jal` to a stub. On
entry `a0 = ctx`, `a1 = mask`, `a2 = 0`, and the delay slot at 0x80072954 has
just stored the demo game id to `92(sp)` (the launcher's `next`; the stub is
entered with the launcher's `sp`). The stub writes mode, level and mask to
`ctx+0x2180..0x2182` and the wanted game id to `92(sp)` from the control block,
sets `a1` to the mask and tail-jumps to `func_80072030`, which returns to
0x80072958. Replace the body of `func_800723FC` in the guest role with "store
`ret` and the four winner flags, write `*next = 255`, return", and call the
switcher at 0x80065124 where the state handler would have called `set_state`.
These three replacements are
designed but not yet run.

## Running a foreign game from the S2 menu (host role)

The dispatch falls through to four words at 0x800729B0 when `next` is outside
−1..11 (expect 0x240100FE, 0x11E1000B, 0x02402025, 0x10000194; `s2 = ctx`,
`s3 = &next`, `t7 = next`). Put `j stub; nop` there. The stub:

- `next == 254`: `a0 = s2`, jump to 0x800729E4 (the original results case).
- `next` in 12..20: run the Stadium 1 game through the switcher. On return, in
  champion mode set or clear 0x80 in `ctx+0x21A6+0x18·i` per player, call
  `func_800723FC(2 or 0, s3)`, jump to 0x8007300C.
- otherwise: jump to 0x8007300C.

This is a design from static reading; nothing of it has run yet.

## The menu fragment (module 0x87E, ROM 0x303970–0x322C70)

One fragment draws the whole mini-game front end and returns `next`. Entry
0x87E01424, pool tag `MGSE`, object at 0x87E1BA28 (`+0` ctx, `+0x1C` return
value, `+0x24` screen id: 0 top menu, 1 player entry, 3 COM level and coin
target, 4 game select, 5 champion board and die, 6 quiz).

Flow seen on screen (E): top menu → player entry (A toggles each port) → COM
level → for Champion: coin target, who rolls, die → game select. With nobody
joined the COM picks and plays.

### Top menu

- 2 × 2 grid. Input function 0x87E021CC keeps column and row at widget +644 and
  +645, each wrapping at 2 (`slti at,v0,2` at 0x87E022B8 and 0x87E022DC, no reloc
  entries on either word). Choice = column + 2 × row, stored to `ctx.mode`.
- Handler 0x87E00C70 dispatches through a table at 0x87E1B4B8: 0 Play a
  Mini-Game, 1 Champion, 2 1P Quiz, 3 Quiz for All, 4 = B pressed (return 255).
- **Button labels are pictures, not text.** Sprite bank 424 (archive 1 entry 424,
  ROM 0x1CF13B0, 0xBD10 bytes compressed) holds nine RGBA5551 sprites; the four
  buttons are 124 × 51 (E: bank is read when the menu loads; the sprites were
  decoded in scratch to check). A new label means a new 124 × 51 texture. A
  rebuilt bank can live in free ROM space with the archive's entry at ROM
  0x1899A90 repointed (offset is relative to 0x1898000), so no original asset
  byte changes.
- Sprite calls: load bank 0x8004C8C0, get sprite 0x8004C990, draw 0x8004D19C
  (static only).

Adding a fifth button means changing the grid logic, the 12-byte-per-button table
at 0x87E1979C and the choice table, all static-only so far. Reusing a quiz button
slot is the cheaper first step.

### Game select (also the champion roulette)

- 12 icons in a U (3 left, 3 right, 6 along the bottom) around a preview model
  and name banner. Icons are sprite bank 370, index = game id.
- Slot → game table at 0x87E19B4C (12 words), neighbour table at 0x87E19B7C
  (12 × 4 bytes).
- Pick mode at object +372: 0 = manual (handler 0x87E0736C), 1 = roulette or COM
  pick (0x87E076E0, uses the menu RNG).
- The chosen id is written to `ctx+0x2183` at 0x87E079B8 (E) and 0x87E079D8.

The layout is hand-placed for 12. Growing it to 21 needs new positions, a new
neighbour table, nine more icons, names and previews. A second page ("Stadium 1
games") built by the payload is the smaller job and is what I recommend for a
first version.

### Champion

Die logic sits around 0x87E08DA8–0x87E09204 and coin updates at 0x87E0E310,
0x87E07FA8 and 0x87E08C24. All static only; only the resulting context writes
were observed.

## Large spans

| ROM range | What | Evidence |
|---|---|---|
| 0x2D7D000–0x3FD5000 | archive 7, Pokémon models | R; header only read in traces |
| 0x4FB680–0x107D810 | audio samples (entropy about 7.9 bits/byte), 11.5 MB never read in traces | R, E (absence) |
| 0x107D810–0x1550000 | audio samples that the mini-games read sparsely | E |

Which table points into the audio spans was not traced.

The JSON's `rom_usage_partial` lists the 169 extents (5.2 MB) read during boot,
the menus and about 20 seconds of each game with one human. **It is a lower
bound, not a free-space map**: longer play, more players, other difficulties,
champion award scenes and the quiz modes will read more.

## Not known yet

- COM level values other than Normal; the meaning of `ret == 1`.
- Die faces, roulette weighting, and how the champion picks who rolls.
- Name banner, rules text and preview model ids per game on the select screen.
- Which audio tables reference 0x4FB680–0x1550000, and whether mini-game mode
  ever reads below 0x107D810.
- Module 0x86C.
- Where the S2 threads can be parked and resumed safely around a switch (audio
  and scheduler state in particular).
- Whether the N64 logo can be dropped by calling the one-time init directly.

## Not verified

- Anything with 2–4 human players, Transfer Pak data, or the quiz modes.
- The payload stubs (0x80072950, `func_800723FC`, 0x80065124, 0x800729B0): sites
  and register state are read from disassembly; only immediate patches at the
  neighbouring words were run.
- Fragment-side patches (menu grid, select screen): no reloc entries on the words
  named above, but nothing there has been patched and run.
- Everything was run on the mupen64plus core only. Nothing was tried on ares,
  Project64 or hardware.
