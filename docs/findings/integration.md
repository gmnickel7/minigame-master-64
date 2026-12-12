# Integration: the release ROM, end to end

Markers: **(E)** seen in the emulator (mupen64plus + angrylion, `tools/harness.py`)
on the ROM `build.py` makes, driven only by button presses from power-on;
**(S)** static only; **(N)** not done. Nothing here has run on a console or a
second emulator.

Branch `w3/integrate` merges w2/switcher-s1, w2/s2-guest-host, w2/select-page
(which contains w2/menu-ui) and w2/fit-64. The only textual conflicts were
`payload/Makefile` (both added the same `CFLAGS` line) and
`payload/include/control_block.h` (switcher-s1's version kept: it has
`return_menu`/`return_reason`). The Stadium 2 stand-in switcher
(`payload/src/s2_standin`, `tools/s2_testrom.py`) stays test-only.

## Build

```
python3 build.py --stadium1 S1.z64 --stadium2 S2.z64 --out OUT/mm64.z64 [--manifest OUT/mm64.json]
        [--debug]            # trap (red screen) on any Stadium 1 read outside the extent table
        [--dev-96mb]         # Stadium 1 whole at 0x4000000, 96 MiB (always traps)
        [--debug-trigger]    # + tables/debug_trigger_s2.json, for tools/switcher_tests.py
```

Default = release, 64 MiB, deterministic (unit test builds twice), prints the
SHA-1 of the ROM and of each payload. Output only outside the repository or
under the ignored `out/`. Contents (`build.build()`):

| What | Where (ROM) | From |
|---|---|---|
| Stadium 2, all its own offsets | 0..0x4000000 except the spans below | user's ROM |
| 53 hooks: `s2_hooks.json` (23), `s2_menu_hooks.json` (30), `s2_switcher_hooks.json` (3, `s2_force_4mb` shared) | in place | tables |
| Stadium 1, hooked (`s1_hooks.json`, 9) and fitted: 6.43 MB in 31 extents, boot segment at 0x5175F0 | reclaimed tier-A spans (`fit.plan_from_tables`) | user's ROM |
| 12 art assets (label bank 424, help text 50, icon bank 370, nine name banks) | reclaimed spans (fit "extras"), 207 KB | composed at build time |
| select-page code blob (4 KiB) | 0x3FEE000 | `payload/src/s2menu` |
| resident image: switcher, no-Pak screen, Stadium 1 payload, Stadium 2 payload (21-game config, Stadium 1 names) | 0x3FF0000..0x3FFC000 | `payload/src/*` |
| Stadium 1 extent table (31 entries) | 0x3FFC000 | fit plan |
| header "MINIGAME MASTER 64", NP3E, CIC-6103 CRC | | |

Self-check before writing: every remaining Stadium 2 region equals the hooked
original (with the 12 repointed archive entries), every Stadium 1 extent equals
the hooked Stadium 1 bytes, the extent table equals the fit plan, resident image /
table / select code are where their loaders read them, the template carries
`boot_rom_s1` and the extent count, CRC verifies, boot code unchanged.

### Archive entries that point backwards (E)

The reclaimed spans all lie below the sprite archive (0x1898000) and the message
archive (0x1D70000), and the art builder refused offsets before the archive. The
entries are now stored modulo 2^32 (`sprites.repoint_entry(..., wrap=True)`): the
engine's 32-bit `archive + offset` wraps to the real place. **(E)** the new labels,
help texts, Stadium 1 icons and name plates all show (e2e `boot`, `free`).

## Integration bugs found and fixed

1. **Mini-Game Champion over 21 games needs the paged select screen.** The
   s2-guest-host picker walked the cursor (widget+8) to ids 12..20, which the
   select screen uses as a *slot* (0..11) to index 12-entry tables. Fixed:
   - select blob: entries +0x30 `sel_cursor_id()` (id under the cursor, page
     aware) and +0x38 `sel_goto(id, move)` (show the page holding `id`, return its
     slot); pages are allowed in Champion too (ctx mode 0 or 1);
   - `s2_picker.c`: roulette step, "already played?" test and "mark played" go
     through them (`have_pages()` checks the blob is loaded and the config is 21);
   - the CPU picker's random target stays an id; new hook `s2_champ_com_walk`
     (0x87E07740, payload slot 14) turns it into slot + page once, right before
     the original walk. A first attempt flipped the page inside the random hook,
     which the select reset calls on **every** entry (free play included): it
     broke the hand pick (cursor on page 2 with page-1 previews, A ignored).
2. **After Who's the best? Stadium 2 booted to the first menu page.** New hook
   `s2_return_menu` (0x80072964, the launcher's `jal func_80072774` before its
   loop, payload slot 15): on a boot with role HOST_BOOT and `return_menu == 1` it
   sets ctx mode 3 (Minigame Master page, WHO'S THE BEST? highlighted) and clears
   `return_menu`.
3. `build.py` had no release layout; the dev layout would have applied the
   Stadium 2 and menu hooks without their payloads (it now carries them too).

## End-to-end results (`tools/e2e_tests.py`, release ROM `rel4`)

ROM: `scratch/integrate/out/rel4.z64` (SHA-1 17175a16f19d5d7738e7bbb0f278bbadfdeb45d0),
debug variant `dbg4.z64` (d7540d4dd45afae5802a3eafb3612209aa3b3ee7). Evidence:
`/home/user/work/scratch/integrate/e2e_final/` (`NAME.out` log, `NAME.json`,
`NAME_sheet.png` contact sheet, single screenshots) and `e2e_rel4/` (wtb,
wtb_play). One human on port 1, three COMs, human input mashed at random; all
screenshots were looked at.

| Test | Result |
|---|---|
| `boot`: power-on -> two-button menu (PLAY A MINI-GAME / MINIGAME MASTER) by frame 300, no title; MINIGAME MASTER -> WHO'S THE BEST? / MINI-GAME CHAMPION, B back | **(E)** PASS |
| `free`, Stadium 2 game, COM level Easy / Normal / Hard / Very Hard (games 5, 6, 7, 3): ctx level 0..3, game played to its result, end menu "Play a different game" -> select screen | **(E)** PASS x4 (see table note on Easy) |
| `free`, Stadium 1 games from page 2 (R), each level with three games, all nine games covered: dispatch 12+slot, request case/difficulty/ports, Stadium 1 played it at Kids Club difficulty = level (Easy..Hyper), DONE, 0 unmapped reads, Stadium 2's low 4 MB SHA-1 identical at park and resume, select screen back on page 2 | **(E)** PASS x4 (12 games) |
| `champion` (Normal, 6 rounds): roulette over 21 ids; picks 5, 12, 12, 10, 19, 19 (Magikarp's Splash and Rock Harden as real guest calls), coins credited after Stadium 1 games, played mask with bit 15 | **(E)** PASS |
| `champion` (Very Hard, 6 rounds): picks 8, 9, 20, 19, 19, 19 (Dig! Dig! Dig! and Rock Harden at Stadium 1 Hyper), winner's coins credited (port 2: 1 -> 2 -> 4 -> 5) | **(E)** PASS |
| `wtb`: WHO'S THE BEST? -> Stadium 1 cold boot (mode entry, mode 1) -> its player screen, COM LEVEL Hyper/Hard/Normal/Easy, B, B leaves -> Stadium 2 boots onto the Minigame Master page, `return_menu` consumed | **(E)** PASS |
| `wtb_play`: Who's the best? played; the first roulette picked Stadium 2 game 10 (Egg Emergency): Stadium 1 parked, Stadium 2 guest played it (difficulty index 1, championship round), DONE winner port 4, Stadium 1 resumed SHA-identical, stars [0,0,0,1], Stadium 1 select grid back | **(E)** PASS |
| `nopak` (4 MB): "EXPANSION PAK REQUIRED" screen, CPU stays in its code | **(E)** PASS |
| debug build (`--debug`, `dbg4`), all nine Stadium 1 games from page 2 in one session at Hard: every read inside the fitted extent table (no red-screen panic), each DONE, SHA-identical resume | **(E)** PASS |
| `switcher_tests.py` on the fitted layout + `--debug-trigger` (`trig4`): `trap` (all extents emptied in RAM -> red screen, last_error 0x01675FA0), `guest --case 3` | **(E)** PASS, PASS |

Per-game detail (Stadium 1 games, `free`; winner flags per port, frames of play):

| Level | Games (Kids Club difficulty seen in Stadium 1 = level in every case) |
|---|---|
| Easy | Magikarp's Splash, Snore War, Ekans' Hoop Hurl |
| Normal | Clefairy Says, Thundering Dynamo, Rock Harden |
| Hard | Run, Rattata, Run, Sushi-Go-Round, Dig! Dig! Dig! (and all nine on the debug build) |
| Hyper / Very Hard | Dig! Dig! Dig!, Thundering Dynamo, Magikarp's Splash |

Stadium 2 games in free play: Pichu's Power Plant (Easy), game 6 (Normal),
game 7 (Hard), game 3 (Very Hard): result captured by the shared library, end
menu seen, "Play a different game" brings the select screen back; no engine
switch. Switch timing seen here (Champion, Sushi-Go-Round): Stadium 2 parked
19 frames after `switcher_guest_call` was entered, and resumed 17 frames after
Stadium 1 called `switcher_guest_return`.

Note on the test tool: the first Stadium 2 runs "failed" because the tool
pressed A on the end menu (Play again) and later took "COM WINS" for the end
menu; it now looks for the menu's gold box in two bands. Not a ROM fault.

## What is not proven / known gaps

- **Who's the best? art gap** (switcher.md): Stadium 1's roulette and CPU cursor
  land on one of its own nine tiles when the draw is a Stadium 2 game; no stars
  screen after a Stadium 2 game; a session decided by a Stadium 2 game does not
  show Stadium 1's champion ceremony **(N)**. A full Who's the best? match to the
  win target was not run **(N)**; Quit after a game in it **(S)**.
- **Champion**: a full match to 7 tokens was not run; the human hand pick with
  a page flip in Champion (L/R now allowed there) and the CPU picker walking to a
  Stadium 1 game on page 2 were not observed (the runs got roulette picks) **(S)**.
  The tie-break quiz header for ids 12..20 was proven by s2-guest-host on its
  test ROM only.
- **Pause menu / Quit paths** inside guest games (ABORTED status) were not run on
  the release ROM **(S)** (proven by s2-guest-host / switcher-s1 on their test ROMs).
- Stadium 1 sounds never reached by the traces still read unmapped in a release
  build (counter at 0x807FE608, 0 in every run here) **(S)**.
- No audio check (harness has no audio capture), no console, no second emulator.
- Harness: four runs died with SIGBUS (exit 135) during emulator start-up, before
  any output; reruns passed. Seen by fit-64 too. Cause unknown.

## Commands

```
export M64P_EMU_DIR=/home/user/work/emu
python3 build.py --stadium1 roms/s1.z64 --stadium2 roms/s2.z64 --out OUT/rel.z64 --manifest OUT/rel.json
python3 build.py ... --debug --out OUT/dbg.z64 --manifest OUT/dbg.json
E="python3 tools/e2e_tests.py --rom OUT/rel.z64 --manifest OUT/rel.json --emu-dir $M64P_EMU_DIR --out DIR"
$E boot
$E free --level 0..3 [--s2 N]                 # Stadium 2 game (N cursor moves right)
$E free --level L --s1 0,3,6                  # Stadium 1 games, page-2 slots
$E champion --level L --rounds 6 --seed 7 --max-frames 90000
$E wtb ; $E wtb_play --level 1 --seed 5 --max-frames 40000 ; $E nopak
python3 tools/e2e_tests.py --rom OUT/dbg.z64 --manifest OUT/dbg.json ... free --level 2 --s1 0,1,2,3,4,5,6,7,8
STADIUM_ROM_DIR=roms python3 -m unittest
```

`--name` sets the output file names; a savestate of the top menu is cached per
ROM in DIR (`--no-state` to skip). One emulator per process.
