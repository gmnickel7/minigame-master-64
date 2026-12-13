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
   medium). The direct-launch boot + menu + 12-game traces read only its
   0x11B0-byte header, but the menu-driven flows read members: the Champion
   board and the select screen's preview load per-species models from it (E,
   layout.md). It is in scope and is not reclaimed. The audio guess does hold
   for 0x4FB680–0x1550000 (see "Large spans").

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

- State 17 (boot, `func_80065B20`): N64-logo fragment (ROM 0x10CF70–0x10D470,
  which also runs the one-time init), then the intro fragment (ROM
  0x33CB00–0x357D20), then state 1. In this ROM the intro is skipped
  (`s2_skip_intro`), state 1 becomes 10 (`s2_boot_to_minigames`), and on a boot
  by the switcher the logo is replaced by its lasting work (`s2_boot_logo`, see
  "N64 logo" below).
- Loading holds: while a scene loads, the screen shows a one-line frame
  buffer filled with one RGBA5551 colour (`s2_fill_line`, 0x80001E18). A new
  scene takes the line's first pixel as its own hold colour (descriptor
  +0x14). Stock Stadium 2 leaves it white on the title-to-menu fade, so every
  load from the mini-game menu on holds white. With the title skipped it stayed
  black, so the payload fills it white once the launcher starts as host
  (`s2_return_menu` hook). **(E)** mupen: menu to Pichu's Power Plant holds
  white for 60 frames like the original.
- State 1: title and attract loop.
- State 10: `func_800354B4(6,0,0); func_800727D4(0); set_state(3); func_800355D4()`
  – the whole mini-game mode is one call.

### Hooks confirmed on a scratch ROM (E, high)

| Name | Address | Expect | Replace | Effect |
|---|---|---|---|---|
| `s2_force_4mb` | 0x80003340 | 0x0C01E858 | 0x3C020040 | never use RAM above 4 MB |
| `s2_skip_intro` | 0x80065B88 | 0x0C01933A | nop | no intro movie |
| `s2_boot_to_minigames` | 0x80065B94 | 0x24040001 | 0x2404000A | boot lands on the mini-game top menu about 200 frames after power-on (N64 logo still shows) |
| `s2_boot_logo` | 0x80065B54 | 0x0C01933A | `jal` payload slot 16 | power-on and RESET: the logo as before; a boot by the switcher: no logo, about 120 frames sooner (see "N64 logo") |
| `s2_loop_minigames` | 0x80065128 | 0x24040003 | 0x2404000A | B at the top menu reloads the same menu instead of leaving to the main game |

The full, current hook list with the evidence for each is `tables/s2_hooks.json`
(generated by `tools/s2_hooks_gen.py`); the sections below explain them.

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
| +0x2181 | s8 | COM level: 0 Easy, 1 Normal, 2 Hard, 3 Very Hard (COM level screen buttons top to bottom = 3, 2, 1, 0; written at 0x87E050AC..0x87E050EC); with four humans the screen is skipped and the level left as it was, so this ROM picks 1, 2 or 3 at random for each game then (`cb_four_humans_level` in control_block.h; set by `sel_reset` for free play and `s2_champ_record_hook` for Champion picks) | high (E, all four) |
| +0x2182 | u8 | human bitmask, bit i = port i | high |
| +0x2183 | s8 | game id chosen on the select screen (default 5); the launcher's `next` is set to the same value. The unmodified select screen cannot be entered with 12..20 here (free play: black screen; Champion: the roulette never draws) | high |
| +0x2184 | s32 | flow state: 0 top menu, 1 single play, 2 champion, 3–6 results flow | high for 0–2 |
| +0x2188 | s32 | champion coin target (default 7, menu offers 5–9) | medium |
| +0x218C | u8[4] | die values | medium |
| +0x2190 + 0x18·i | struct | champion record: +0 coins, +8 pending award, +0x10 win count, +0x16 flags (0x80 = won the last game, 0x40 leader) | high for coins and 0x80 |
| +0x218F | s8 | Champion: != 0 = the game is picked by hand (cursor), 0 = roulette (read at 0x87E07B30) | medium (R) |
| +0x21F4 | u16 | Champion: games already played, bit = id; cleared when all 12 are set (0x87E072FC, 0x87E07A2C) and at the start of a match (0x87E08C5C) | high (E) |
| +0x21F6 | u8 | a counter of the Champion board (0x87E0999C); not part of the played mask | low |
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

## Guest role: Stadium 2 runs one game for Stadium 1 (E, high)

The payload (`payload/src/s2`, linked at 0x807F5000 in the resident region) sees
`cb->role == CB_ROLE_GUEST_CALL`, `target_engine == ENGINE_S2` and a native id
0..11 at its init and becomes the guest. Hooks (tables/s2_hooks.json):

- `s2_launcher` (0x8006511C): the state-10 call to the launcher goes through the
  payload; the guest calls the launcher with 1 (the demo path, the only path that
  sets players up without the menu).
- `s2_guest_setup` (0x80072950, `jal func_80072030` on the demo path; `a0` = ctx,
  `next` at `92(sp)`): writes mode (0 free play / 1 Champion), COM level, human
  mask and the requested game id, then runs the engine's player set-up.
- `s2_capture_result` (module 0x87F + 0xA098, the shared library's result
  function): records one won flag per player. Repeat calls for the same game
  object (bit 0 of obj+56) are ignored, as the library does.
- `s2_post_game` (0x800723FC): the guest keeps the module's return value and
  sets `next = 255`; the launcher returns, the payload writes winner[],
  placing[] (1 winner / 2 others), status (DONE when the module returned 0 or 2
  and a result was recorded, else ABORTED) and calls `switcher_guest_return`.
- Sound (docs/findings/audio.md): the guest starts the sound-effect sequence
  itself (the menu does it natively), `tables/s2_audio_hooks.json` skips the
  after-banner music in the guest role, and the queued fade-out is handed to
  the audio thread and given 10 fields before the return (E).

Evidence: `tools/s2_tests.py guest` with a stand-in switcher that plants the
request at power-on. Every game 0..11 with ports HCCC, HHHH and CCCC reached the
guest return with `status = DONE` and winner flags equal to the captured ones
(mode 1, Normal); free-play mode (`cb->mode = 0`) on games 5 and 10; COM levels 0,
2, 3 arrive in ctx+0x2181. Game 2 with four humans needs calm input (a human who
holds A never lets Clear Cut Challenge drop a log): `--calm`.

Guest boot time (E): with the stand-in switcher (boot from power-on), from
power-on of the Stadium 2 engine to the requested game's player set-up was 163
frames (about 2.7 s), the instruction screen up by frame 330, the N64 logo shown
on the way. With the real switcher and `s2_boot_logo` the logo is gone and the
instruction screen is up about 90 frames after the jump to the engine (see "N64
logo" for the before/after numbers).

## Host role: Stadium 1 games inside Stadium 2's launcher (E, high)

Hook `s2_host_dispatch` (0x800729B0, reached when `next` is outside −1..11;
`s2` = ctx, `s3` = &next, `t7` = next):

| `next` | Action |
|---|---|
| 254 | the original results case (0x800729E4 with `a0` = ctx) |
| 12..20 | `s2_host_run_foreign`: fill the control block (role GUEST_CALL, host S2, target S1, game, Stadium 1 launcher case 1, 2, 3, 5, 6, 9, 13, 15, 16, ports from ctx+0x2182, difficulty = ctx+0x2181 as the shared index 0..3, mode 0 free play / 1 Champion), `switcher_guest_call()`, then the engine's own post-game call |
| 191 | WHO'S THE BEST? (menu-ui's hand-off): `s2_host_whos_the_best` |
| other | nothing (0x8007300C), as the original |

After a foreign game:

- DONE, free play: `func_800723FC(0)` → `next = −1`, back to the select screen.
- DONE, Champion: winner flags (0x80 in ctx+0x21A6 + 0x18·i) set or cleared from
  `cb->winner[]`, then `func_800723FC(2)`: one winner gets the coins the die
  promised and the next die is rolled; a tie or no winner runs the engine's own
  tie-break quiz among the flagged players (or everybody), then coins.
- ABORTED (Quit from Stadium 1's pause menu): `func_800723FC(1)`, what "Quit"
  does in a native game, in free play and Champion alike: back to the top menu
  (a Champion match ends). Until champ-verify, free play used
  `func_800723FC(0)` ("Play a different game", back to the select screen);
  changed so both land where a native game's Quit does (E, e2e `quit`, see
  integration.md).
- `s2_award_guard` (0x80072600): the Champion post-game credits the winner's
  Pokémon through a 12-entry per-game pointer table; for 12..20 it would follow a
  null pointer and hang (E). The guard skips the call for ids ≥ 12.
- After the resume the payload forces libultra to re-send the controller read
  command (`__osContLastCmd = 0xFF`) and re-programs the DAC rate from the audio
  driver's last setting (0x8011EA6E).

Evidence: `tools/s2_tests.py host` drives the real menus from power-on (one human,
Normal) and turns the menu's pick into a Stadium 1 id at the dispatch; the
stand-in switcher returns a configured result or plays a native Stadium 2 game in
place of the Stadium 1 game. Passing: free play (result, abort, native game),
Champion one winner, tie (1100), no winner (0000), abort, native game. Pause menus
seen: free play "Continue / Play a different game / Quit", Champion "Continue /
Quit" (+ confirm).

Contract for the select screen (select-page): when the launcher loop resumes,
ctx+0x2183 still holds 12..20. The unmodified screen cannot be entered like
that (E: free play stays black, Champion's roulette never draws), so the
second-page screen must accept 12..20 there. The tests put the menu's own id back
until then.

### Park point and hardware state at the call (E)

`switcher_guest_call` is entered on the game thread from the launcher loop, after
the menu fragment (or the previous game) has faded out and been unloaded, with
interrupts enabled (CP0 Status 0x2000FF01). In every sample (8 host runs):

| Item | Value |
|---|---|
| scheduler current RSP / audio / graphics task (0x800CDA34..) | 0 / 0 / 0 |
| next audio task | queued, not started (0x80122A48 or 0x80122AB0) |
| next graphics task | 0 |
| SP_STATUS | 0x243 (halted, broke, signal 2) |
| DPC_STATUS | 0x008 (idle, clock started) |
| AI_STATUS | 0xC0000000 (both AI buffers full and busy: the last audio still plays) |
| MI_INTR | 0 |
| screen | black (faded out) |

So nothing has to be drained on the RSP/RDP side; audio DMA is still running and
one audio task is queued, which the switcher must let finish or stop.

### WHO'S THE BEST? (`next` = 191)

menu-ui's new top-menu button returns 191 with ctx+0x2180 = 3. The stub sets
`role = CB_ROLE_MODE_ENTRY`, `host_engine = ENGINE_S2`, `target_engine =
ENGINE_S1`, `mode = 1` (Stadium 1's own Kids Club mode value: 0 pick a game,
1 Who's the best?), ports from the human mask, difficulty 1 (a hint only:
Stadium 1 asks for its own level), and calls `switcher_cold_boot(ENGINE_S1)`,
which does not return. If it does return (no switcher), the stub counts it in
`s2_wtb_refused`, puts ctx+0x2180 back to 0 (with 3 left there the select screen
zooms on A and never returns, E) and sets `next = −1`: the menu comes back.
Evidence: `s2_tests.py wtb` (cold boot reached with exactly those fields) and
`wtb --no-switcher` (menu back, a later pick dispatches normally).
On the release ROM Stadium 1 starts "Who's the best?" for `cb->mode == 1`, and
Stadium 2 boots back onto the Minigame Master page (`s2_return_menu`;
integration.md, e2e `wtb`).

### Tests and commands

All emulator tests build a scratch ROM outside the repository (Stadium 2 + hooks +
payload + the stand-in switcher of `payload/src/s2_standin`), run it with the
harness and print one JSON line; screenshots go to OUTDIR (outside the repo).

    export M64P_EMU_DIR=/home/user/work/emu          # harness core
    python3 tools/s2_tests.py guest  S2.z64 OUT --game 5 --ports HCCC [--mode 0|1] [--diff 0..3] [--calm]
    python3 tools/s2_tests.py guest-matrix S2.z64 OUT --games 0,1,...,11 --jobs 1
    python3 tools/s2_tests.py host   S2.z64 OUT --mode free|champion --foreign 12..20 \
            [--call fake --winners 0100 --status 3|4 | --call native --native-game 2|5|8|10] [--s1 S1.z64]
    python3 tools/s2_tests.py wtb    S2.z64 OUT [--no-switcher]
    python3 tools/s2_tests.py level  S2.z64 OUT --level 0..3 [--mode free|champion]
    python3 tools/s2_tests.py champ21 S2.z64 OUT --games 12|21 [--rounds 8] [--original-picker] [--s1 S1.z64]
    python3 tools/s2_testrom.py S2.z64 OUT.z64 [--s1 S1.z64] [--champion-games 21]   # just the ROM
    python3 tools/s2_hooks_gen.py S2.z64       # regenerates tables/s2_hooks.json

### COM level (E)

Very Hard is offered from the first boot: hook `s2_very_hard_unlocked`
(0x87E043F0 delay slot, ROM 0x307D6C) makes the "is Very Hard unlocked" test
return 1 (the original reads bit 2 of the save's unlock word). `s2_tests.py
level`: blank save, four buttons; each level gives ctx+0x2181 = 0..3 and the same
`cb->difficulty` for a Stadium 1 game, in free play and Champion. Stadium 1's
payload (switcher-s1) copies `cb->difficulty` into the Kids Club difficulty
(0 Easy .. 3 Hyper).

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
  (12 × 4 bytes: the ids reached with up/down/left/right).
- The widget state machine (0x87E078DC) runs, while choosing, either the
  roulette 0x87E0736C (object +372 = 0) or the hand pick 0x87E076E0 (+372 = 1).
  +372 is 1 in free play and in Champion when ctx+0x218F != 0 (0x87E07B30).
  (An earlier version of this page had the two the other way round.)
- Roulette (Champion): starts at ctx+0x2183, waits 21 frames, then moves one id
  per call, wrapping at 12 (0x87E073D4); after `rand % 13 + 6` steps it stops on
  an id not yet played with probability 1 / (13 − played).
- Hand pick: A confirms, the d-pad follows the neighbour table; a COM picker walks
  the cursor towards a random unplayed id chosen at 0x87E07A2C
  (`rand % 145` steps over the unplayed ids from 0).
- The chosen id is written to `ctx+0x2183` at 0x87E079B8 (E) and 0x87E079D8.

### Champion

Die logic sits around 0x87E08DA8–0x87E09204 and coin updates at 0x87E0E310,
0x87E07FA8 and 0x87E08C24. Some rounds play the same game again without a new
pick (seen with and without our hooks; die face not identified).

Played mask (ctx+0x21F4) and 21 games (payload `s2_picker.c`, hooks
`s2_champ_count`, `s2_champ_record`, `s2_champ_roulette_step`,
`s2_champ_roulette_test`, `s2_champ_random`): the five places that know "12"
call the payload. `s2_cfg_champion_games` (12 or 21, set at build time by
`builder.s2_payload.configure`) decides how many games take part; with 12 the
behaviour is the original's (E: 8-round match, picks and mask as in a reference
run without the hooks). With 21, ids 0..14 stay in the u16, bit 15 of it marks
"ids 15..20 are in the payload's `s2_played_hi`", so the engine's own clear at the
start of a match (0x87E08C5C) also clears them. The roulette's `13 − count`
becomes 22 − played. `s2_cfg_hand_pick_games` limits the COM picker's random
target to ids the hand-pick screen can reach. 21 needs a select screen that can
draw ids 12..20: the unmodified screen stops as soon as the roulette reaches 12
(E). On the release ROM the roulette lands on 12..20 and the CPU picker walks to
page 2 (E, integration.md: e2e `champion`, `champ_full`).

Tie-break quiz header: text bank 57, entry 617 + game id, at three sites in the
results module 0x8AB (0x8AB0E390, 0x8AB0E55C, 0x8AB0F64C; `jal get_text`). Entries
629..637 are other texts (id 12 printed "type!"). Hooks `s2_quiz_title_1..3`
send these calls to the payload, which returns Stadium 1's own name for ids 12..20:
the builder copies the nine names from the user's Stadium 1 ROM (Kids Club text
at ROM 0x791B90, checked by SHA-1; "'S " written "'s " as Stadium 2 writes
FURRET's). E: "COM wins CLEFAIRY SAYS!!" after a tie on id 13.

## N64 logo on switcher boots (E, high)

Problem: every cold boot of Stadium 2 by the switcher (a guest game picked in
Who's the best?, or the host boot that ends Who's the best?) showed the
"NINTENDO 64" logo screen, as at power-on.

**The fragment** (ROM 0x10CF70–0x10D470, linked at 0x83F00000, entry +0x2F4,
read from the ROM, R): inside a pool push/pop with tag `LGVW` it

1. allocates the two display-list buffers (`func_80006CD0(0x10000, 0)`, tags
   `DYN0`/`DYN1`) and a screen context (`func_800082E0(1,0,2,0,2,1)`);
2. starts the message system with text banks 1 and 2 (`func_8004C09C(3)`,
   pointer at 0x80097120);
3. loads sprite bank 237 (the logo), a print buffer (`func_80047588(24, 0)`,
   tag `PRNT`) and asset segment 1 from ROM 0x436E30–0x437D00;
4. runs a frame loop with a four-step state machine: fade in; then the audio
   preset `func_8002596C(10)` (four 0x0602xx00 commands to the audio thread);
   two frames later the time is taken and the **one-time init
   `func_80064F54`** runs; the logo stays until at least one second has passed
   since that time; fade out;
5. tears down everything from 1–3 (`func_80008574`, `func_80047610`,
   `func_8004C398`, `func_80006D3C`) and pops `LGVW`.

`func_80064F54` runs once per boot (flag 0x8009DE90, cleared by the game
thread's init): `func_8004B6E0` (a 0xFD0-byte table from ROM into
0x801270B0, own pool push `PMDB`), `func_80050BE0` (save data and settings,
own push `BKUP`; it formats 14 strings with the message system), then
`func_8005AEA0` inside its own push `GPAK`. The only call to it in the ROM is
the fragment's (R).

**Answer to the open question** (E): calling `func_80064F54` on its own is not
enough. The first try (pool push, audio preset, init, pool pop) stopped the
game thread (OSThread state 1, pc 0x8004C680 under `func_80050BE0`) on both
the guest and the host boot: the init uses the message system the fragment
starts. A static check of the init's call tree (268 functions) against what
the fragment's set-up writes found only that pointer (0x80097120) besides
heap and clock bookkeeping. With the message system around it, it works.

**Hook `s2_boot_logo`** (0x80065B54, the `jal` of the fragment call, expects
0x0C01933A; payload slot 16, `s2_boot_logo_hook` in `payload/src/s2/s2_main.c`):

- `cb->switch_count == 0` (power-on or RESET: the switcher's init has just
  copied the template; every switcher boot increments it): the original call,
  same arguments (the fifth is already at 16(sp)). **Power-on is unchanged:
  the logo still shows.** This was a choice: dropping the condition would skip
  it at power-on too through the same code, but there the init would run right after the
  game thread's start-up (`osContInit`) instead of after the logo's fade-in,
  and that was not tried on hardware with a Transfer Pak or Controller Pak.
- otherwise: push `LGVW`, `func_8004C09C(3)`, `func_8002596C(10)`,
  `func_80064F54()`, `func_8004C398()`, pop `LGVW`. Same order as the
  fragment, nothing drawn, no frames waited. Display lists, the logo's
  sprites and segment and the print buffer are left out: nothing under the
  init reads them, and the fragment frees them before it returns anyway.

Evidence (`tools/e2e_tests.py --film 450`: a screenshot every 10 frames from
each engine boot by the switcher, sheets `film*_sheet.png`):

| Boot | Before (frames after the jump to the engine) | After |
|---|---|---|
| Stadium 2 guest, Rampage Rollout (forced pick, `--debug-trigger` build, `wtb_match --target 1 --picks s2:6`) | logo +40..+140, game dispatched +156, instruction screen +210 | no logo, dispatched +34, instruction screen +90 |
| Stadium 2 guest, Barrier Ball picked by hand (`wtb_match --target 2 --hand s2:4`, release build) | (not run before) | no logo, dispatched +34, instruction screen +150 |
| Stadium 2 guest, Eager Eevee / Pichu's Power Plant (release, roulette) | logo, instruction screen +260 / +220 | – |
| Stadium 2 host after Quit in Who's the best? (`wtb_match --target 1 --quit-after 1`) | logo +40..+140, menu +220 | no logo, menu +100 |
| power-on | logo +50..+140, menu +220 | unchanged |

The guest's results came back as before (DONE, Stadium 1's results and star
screens ran, `wtb_match` PASS), and the host boot opened the Minigame Master
page. Also passing on the same release build: `boot`, `free`, `free --s1 0`,
`champion`, `quit`, `reset`, `reset --phase s1game --after-s1`, `wtb` (its
host boot: no logo, menu +100). `wtb_match --target 1 --hand s2:4` made no hand
pick in these runs (the first pick was the roulette's every time, and a
target of 1 ends the match after one game), hence the `--target 2` run.

**One field of RAM on the screen at every engine start** (E, not fixed): both
engines' libultra start the VI with the 320×240 mode at origin 0x80000280
(`framep` = K0BASE) and turn it black one frame later. For one field the VI
shows 0x80000280.., which is the engine's own code after a switcher boot. A
per-frame trace of the VI registers after Stadium 1's cold boot: frame +3
status 0x311E, origin 0x280, H_VIDEO 0x6C02EC; from +4 H_VIDEO 0 (blank) until
the game's first picture. On a television that is one field of coloured
noise; the same happens at power-on (where that RAM holds whatever IPL3 left).
The harness's video core keeps returning its last picture while the VI is
blanked, so in plain screenshots the noise seemed to last up to 60 frames;
`--film` writes black for blanked fields (what a television shows). Removing
the field would need a hook in each engine's VI start-up; not done.

## Large spans

| ROM range | What | Evidence |
|---|---|---|
| 0x2D7D000–0x3FD5000 | archive 7, Pokémon models | R; members read by the Champion board and select previews (layout.md), kept |
| 0x4FB680–0x107D810 | audio samples (entropy about 7.9 bits/byte), 11.5 MB never read in traces | R, E (absence) |
| 0x107D810–0x1550000 | audio samples that the mini-games read sparsely | E |

Which table points into the audio spans was not traced.

The JSON's `rom_usage_partial` lists the 169 extents (5.2 MB) read during boot,
the menus and about 20 seconds of each game with one human. **It is a lower
bound, not a free-space map**: longer play, more players, other difficulties,
champion award scenes and the quiz modes will read more.

## Not known yet

- The meaning of `ret == 1` beyond "Quit" from the pause menu (free play: Quit
  lands on the top menu, E, integration.md "Pause / Quit").
- Which die face makes Champion replay the same game; how the champion picks who
  rolls.
- Name banner, rules text and preview model ids per game on the select screen.
- Which audio tables reference 0x4FB680–0x1550000, and whether mini-game mode
  ever reads below 0x107D810.
- Module 0x86C.

## Not verified

- Anything with Transfer Pak data or the quiz modes.
- (Done since, see integration.md) the real switcher with this payload, and
  Champion picking among 21 games end to end, on the release ROM.
- The tests above ran on the mupen64plus core only. The release ROM's Stadium 1
  guest round trip has since run on ares too (integration.md, "Second
  emulator"); nothing on Project64 or hardware.

## Champion ceremony: the champion's Pokémon, also for Stadium 1 games

At the end of a Champion match the stand shows a Pokémon the champion won a
game with. Stadium 2 credits each winner per stand species (counts at
ctx+0x2194, by 0x87F097B0 after each Stadium 2 game); the menu builds an
18-slot stand list (list+0x88, 12 bytes a slot: Pokémon record pointer,
word 2 bit 30 = won with it, bit 31 = second animation pair) and its lookup
0x87E14578 picks the next won slot after st+8 and returns its 52-byte table
entry (0x87E1ADC0: species, animations, scale +0x1C, rotation +0x20,
position +0x28; y is up). 0x87E146DC (called with force = 1 when the
ceremony is set up and again as the stand appears: two calls in a whole
ceremony) loads the model from the slot's record and copies scale, rotation
and position from the entry **(E)**.

The original lookup loops forever when the champion has no credit, which a
Stadium 1 game never gives: a champion who won only Stadium 1 games hung on
"You're the champion!" **(E, test 9, seed 17611)**.

`s2_cer_lookup` (hook at 0x87E14578, payload slot +0x128, s2_ceremony.c)
replaces the lookup. `s2_award_guard` now counts Stadium 1 wins per player
and game (`s2_credit_s1`, cleared when a match starts). The lookup cycles
through the won Stadium 2 slots as before, then through the Stadium 1 games
the champion (most tokens) won; for those it lends a stand slot the champion
did not win with: copies the slot's Pokémon record, sets its species byte to
the game's Pokémon (the select screen's preview species: Magikarp, Clefairy,
Rattata, Drowzee, Pikachu, Lickitung, Ekans, Kakuna, Sandshrew) and returns
its own entry (preview scale × 3.0/3.4, the Pikachu stand/preview ratio;
Magikarp raised 18 units because its model's origin is mid-body).

Forced checks (states made on the Champion board just before the last
award, 1P the champion by a Magikarp's Splash win): no Stadium 2 credit →
Magikarp on the stand; plus one Stadium 2 credit → the second candidate as
in the original cycle (Magikarp); both go on to "Please play again!" and the
top menu **(E)**. All nine Stadium 1 species were placed on the stand with
their entries and pictured **(E)**.
