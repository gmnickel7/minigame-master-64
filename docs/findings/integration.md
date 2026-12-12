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

> The select screen's second page (R / L) described in the earlier sections was
> replaced by one screen with all 21 games: see "One select screen (s2-onescreen)"
> at the end. The older results below were taken with the two-page screen.

## Build

```text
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

- **Who's the best?**: superseded by docs/findings/whos_the_best.md (21 games on
  one 7x3 screen in Stadium 1's style (w5/s1-onescreen; earlier three pages), Stadium 1's own
  results and champion ceremony
  after Stadium 2 games, full matches and Quit **(E)**).
- **Champion**: superseded, see "Verification (champ-verify)" below: full
  matches to 7 and 5 tokens, hand pick from page 2, CPU walk to a Stadium 1
  game and the tie-break quiz after a Stadium 1 game are now **(E)**.
- **Pause menu / Quit paths**: superseded, see "Verification (champ-verify)".
- Stadium 1 sounds never reached by the traces still read unmapped in a release
  build (counter at 0x807FE608, 0 in every run here) **(S)**.
- Audio: superseded, see docs/findings/audio.md (audio capture in the
  harness, `e2e_tests.py --audio`). No console. Second emulator
  (ares): see "Verification (champ-verify)".
- Harness SIGBUS (exit 135) at start-up: cause found and fixed, see
  "Verification (champ-verify)".

## Commands

```text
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

## Verification (champ-verify)

Worker champ-verify, branch `w4/champ-verify`. ROMs: `rel` = `rel4` (SHA-1
17175a16f19d5d7738e7bbb0f278bbadfdeb45d0) and `rel5` = `rel4` plus the free-play
Quit change below (39f05b332b18d1d20b0584ecbb013ddaff57994f). Evidence (logs,
JSON, screenshots, all looked at) under `/home/user/work/scratch/champ-verify/`:
`e2e/` (target 7), `e2e5/` (target 5), `orig/` (unmodified Stadium 2),
`quit/`, `rst/`, `wtbq/`, `aresh/`, `sigbus/`. One human on port 1.

### Mini-Game Champion

| Run | Result |
|---|---|
| `champ_full --level 1 --hand-s1 --states` (rel, `e2e/cf7b`), target 7 | **(E)** whole match, 13 rounds, 9 Stadium 2 and 4 Stadium 1 games (Rock Harden x2, Snore War x2, all DONE at Kids Club difficulty 1); a COM reached 7 on the board ("gets two coins", "The Champion!", "Please play again!"), coins cleared, menu back on the players screen; no switcher panic |
| earlier tries of the same run (rel, `e2e/cf7_try1`, `e2e/cf7`), target 7 | **(E)** CPU picker (4th player) walked the cursor to Sushi-Go-Round (id 17, `walk` event target 17, `cf7_try1`) and to Ekans' Hoop Hurl (id 18, `cf7`); human hand pick R -> page 2 -> Thundering Dynamo (id 16, `cf7_try1`). Their logs end in FAIL lines from the tool (try1: its B presses quit the match; cf7: the old end-of-match check, the players screen after round 7 is most likely the ceremony as in cf7b, not re-checked) |
| `champ_full --level 1 --target 5 --hand-s1 --force-tie` (rel5, `e2e5/cf5b`), target 5 | **(E)** PASS: 5 rounds, 4 Stadium 1 games (Thundering Dynamo, Ekans' Hoop Hurl, Clefairy Says, Sushi-Go-Round), three of them human hand picks from page 2, the match ends at 5 tokens, top menu back |
| tie-break quiz after a Stadium 1 game (`e2e5/cf5b`, `cf_r1_tie*.png`) | **(E)** with the winners forced to a tie (test injection: `cb->winner` = 1P + port 2 written at `switcher_guest_return_entry`; Stadium 1 itself reported one winner): the quiz runs between exactly those two, header "THUNDERING DYNAMO! First correct answer wins!" from the payload, "COM wins THUNDERING DYNAMO!!", that COM gets the die's coin on the board. (The first try, `e2e5/cf5`, had a natural two-winner result from Thundering Dynamo, overwritten by the injection.) The quiz is its own module, not menu screen 6 |
| original Stadium 2, same input (`champ_full --orig`, `orig/cforig7`) | **(E)** same end: ceremony -> top -> players screen with coins cleared; ours lands the same way |

Die (ctx+0x218C..F): the first three rolls are identical with the original
under the same seed and input timing ([3,2,0,1], [1,1,0,1], [4,1,2,1]; then
the runs diverge because different games are played). The bonus table on the
board (six faces: 1/1/2/2/3/3 coins, "?" roulette or hand pick alternating) is
the same picture in both. Who rolls is chosen by a spinning pointer stopped by
input timing, so the roller differs between the runs **(E, qualitative)**. A
statistical comparison over many rolls was not done **(N)**.

Tool notes: the coins logged as "after round N" are read before the board
credits round N (the board adds them a few seconds later); `champ_full` now
takes the best coin count seen on the board and ends the match when the
ceremony clears the coins. A 9-token run was not done **(N)**.

### Pause / Quit inside games

| Case | Original's Quit lands | Ours | |
|---|---|---|---|
| Stadium 2 free play, native game (`quit --where free --engine s2`) | top menu (pause: Continue / Play a different game / Quit) | top menu | reference |
| Stadium 1 game from free play (`quit --where free --engine s1`) | — (Stadium 1's pause has Continue / Quit only) | rel4: select screen page 2 (`func_800723FC(0)`); **rel5: top menu**, cb ABORTED native_result 1, Stadium 2 resumed | **(E)** fixed |
| Stadium 2 Champion, native game (`quit --where champ --engine s2`) | Continue / Quit, "Quit? Yes/No" -> top menu, match over | same | reference |
| Stadium 1 game in Champion (`quit --where champ --engine s1`, Snore War) | — | top menu, flow 0, cb ABORTED native_result 1 | **(E)** PASS |
| Stadium 2 game from Who's the best? (`wtbq/probe_wtbq.py`, rel5, Egg Emergency) | original Stadium 1, pause Quit in a Who's the best? game: back to the "Who wants to play?" player screen (`wtbq/s1wtbq_sheet.png`) | the Stadium 2 guest's pause is Continue / Quit + Yes/No; cb ABORTED native_result 1, Stadium 1 resumed, then Stadium 1 starts a new pick ("Selecting first game...") instead of the player screen | **(E)** mismatch, Stadium 1 side |

Fix made (`payload/src/s2/s2_host.c`): ABORTED from a Stadium 1 guest now
calls the post-game with 1 (native Quit) in free play too, not 0 ("Play a
different game"). Stadium 1 side (wtb-polish's area, not edited): on ABORTED
from a Stadium 2 guest, Who's the best? must end the session and return to its
player screen, as Stadium 1's own Quit does. wtb-polish's branch (aeecad3)
already returns `S1_CODE_WTB_SETUP` for ABORTED in `s1_wtb_results`; not run
here **(S)**.

### RESET button (`reset --phase P`, mupen64plus soft reset: PRE-NMI, NMI 0.5 s later)

| Phase | Result |
|---|---|
| menu, native Stadium 2 game, after a whole Stadium 1 round trip | **(E)** PASS: control block installed again, two-button top menu, ctx mode 0 flow 0 |
| Stadium 1 guest game; Who's the best? (Stadium 1 host) | **(E)** FAIL: "EXPANSION PAK REQUIRED" screen. Also on ares (`aresh/reset.out`: never boots back) |
| same with `--fix-memsize` (the real size written to 0x80000318 before RESET) | **(E)** PASS on mupen (`rst/rs1fix`, `rst/rwtbfix`) and ares (`aresh/reset_fix.out`) |
| mid-switch (`--phase switch`, `probe_rswitch.py`) | **(N)** emulator hangs: see below |

Cause **(E)**: `boot_engine` writes 0x400000 to `osMemSize` (0x80000318)
before each engine boot, and Stadium 1 sizes its heap from it
(`s1_v10.json`). The IPL3 warm-boot path keeps that word, and the installer
reads it (`osMemSize >> 23`), so a RESET while Stadium 1 is resident takes the
no-Pak branch. After a round trip the word is 8 MB again (the switcher's
resume), so RESET on the menu is fine. Proposed fix (switcher / Stadium 1
payload owners): once Stadium 1 has sized its pools (`Util_InitMainPools`),
put `cb->real_mem_size` back into 0x80000318, or have the installer trust a
valid control block on a warm boot. Not changed here (not my files).

**Fixed (lead, after the merge):** `s1_state_hook` and `s2_payload_init` now
write `cb->real_mem_size` back to 0x80000318 once the engine is running (both
run after libultra's `osInitialize` has read it). On the release build
`reset --phase s1game`, `--phase wtb`, `--phase after_s1` and `--phase s2game`
all **(E)** PASS without `--fix-memsize`, and free play, boot, nopak and a
`wtb_match` were re-run as regression checks, PASS.

Mid-switch: the PRE-NMI arrives while the switcher has interrupts off, so the
switch completes; Stadium 1 boots, sees the pending PRE-NMI and waits
(pc 0x80059408); the NMI comes ~60 frames after the press. IPL3 then finds
SP_PC non-zero and single-steps the RSP (SP_STATUS = 0x41 at 0x800001C0);
cxd4 does not implement single-step (`SP_STATUS_SSTEP` is defined, never
used), runs the RSP and never returns: the emulator thread stops (frame
counter frozen, pc 0x800001C4). An emulator limit, not a ROM finding. A press
early enough that the NMI lands before the switch is handled by Stadium 2
(`probe_rsw2.py`: menu back each time). On hardware this case should behave
like the Stadium 1 guest case (needs the fix above) **(S)**.

### Harness SIGBUS (exit 135) — fixed

Cause **(E)**: cxd4's `InitiateRSP` sizes RDRAM by reading the core's RDRAM
pointer + k x 2 MB up to 2 GB and catches only SIGSEGV. The core's RDRAM is a
512 MB block; past it the probe walks through other mappings of the Python
process, and a page that raises SIGBUS (a file mapped past its end, or a .so
overwritten in place) kills the process inside `CoreAttachPlugin(RSP)`, the
line of every recorded traceback (fit-64's campaign log and one live crash
here). `sigbus/provoke.py` reproduces it on demand. Fixes, both verified:
`tools/emu-patches/cxd4-probe-sigbus.patch` (probe stops on SIGBUS too,
applied by `build_emu.sh`), and a 4 MB PROT_NONE guard that `harness.py`
reserves before `CoreStartup` so the block ends at it (works with unpatched
builds: 5/5 provoked starts survive, guard placed 20/20;
`Emulator.probe_guard_ok`). `build_emu.sh` also installs libraries by rename,
since overwriting a mapped .so SIGBUSes running harnesses. The shared
`/home/user/work/emu` was not rebuilt (others were using it): rerun
`tools/build_emu.sh` when it is idle.

### Second emulator: ares (headless)

`tools/build_ares.sh` builds ares 99a40a4 with only the N64 core and no GUI
(`tools/emu-patches/ares-hidden-ram.patch`: without Vulkan the RDRAM hidden
bits had no buffer and the first RDRAM write crashed), plus `tools/aresh/`, a
stdin-driven frontend (run, keys, read, write, pc, shot, reset).
`tools/ares_e2e.py`:

| Test | Result |
|---|---|
| `boot` | **(E-ares)** control block, 8 MB seen, mini-game state 10 by frame 420, Minigame Master page and B back |
| `s1_round --s1 0,4,8 --level 2` (recompiler) | **(E-ares)** Magikarp's Splash, Thundering Dynamo, Dig! Dig! Dig! at Hard: request, Kids Club difficulty 2, DONE, select screen back |
| `--interpreter s1_round --s1 2 --level 3` | **(E-ares)** Run, Rattata, Run at Very Hard, same checks |
| `reset` | **(E-ares)** RESET on the menu PASS; in a guest game FAIL without / PASS with `--fix-memsize` (as on mupen) |

ares models the CPU instruction cache in its interpreter (`cpu.hpp`
`InstructionCache`) **(S)**; the interpreter round trip passed. No pixels: the
RDP renderer is parallel-RDP (Vulkan), so checks are RAM only.

### Commands

```text
E="python3 tools/e2e_tests.py --rom OUT/rel.z64 --manifest OUT/rel.json --emu-dir $M64P_EMU_DIR --out DIR"
$E --name cf7 champ_full --level 1 --hand-s1 [--target 5] [--force-tie] [--states] --max-frames 250000
$E --rom roms/s2.z64 --name orig champ_full --orig --level 1      # unmodified Stadium 2 reference
$E quit --where free|champ --engine s1|s2
$E reset --phase menu|s2game|s1game|switch|wtb|after_s1 [--fix-memsize]
tools/build_ares.sh DIR ; python3 tools/ares_e2e.py --aresh DIR/build/aresh/aresh --rom OUT/rel.z64 boot|s1_round|reset [--interpreter]
```

## One select screen (s2-onescreen)

Worker s2-onescreen, branch `w5/s2-onescreen`. The two-page select screen is
replaced by one screen with all 21 games (7 x 3 grid, slot = launcher id; design
in ui.md). Release ROM `rel` = this branch's `build.py` output, SHA-1
e1ee19c2eec6efb39f3075914c23ff04a06fba2e (rebuilt from the final commit: same
SHA-1). Evidence (logs, JSON, screenshots, all looked at) under
`/home/user/work/scratch/s2-onescreen/`. One human on port 1, real presses.

| Run | Result |
|---|---|
| `grid` (`e2e/grid2`), PLAY A MINI-GAME, Normal | **(E)** PASS: all 21 slots reached; from every slot each of Up/Down/Left/Right gives the grid neighbour and the opposite press comes back (168 moves); the stick moves the cursor in all four directions (slots 0, 10, 20); still on the select screen afterwards. Launched from a savestate of the screen: ids 0..11 each dispatched with its own id and show their own Stadium 2 instruction screen, no switch (`launch_sheet.png`); id 20 dispatched, switcher starts Stadium 1 case 16 (Dig! Dig! Dig!), running. `e2e/grid1/grid_slots_sheet.png`: one picture per slot, right icon and name plate on all 21 |
| `free --level 2 --s1 0,1,2,3,4,5,6,7,8` (`e2e/free_s1`) | **(E)** PASS: all nine Stadium 1 games picked on the grid one after the other in one session, each dispatched as 12..20, right Kids Club case, Hard, DONE, 0 unmapped reads, Stadium 2's 4 MB SHA-identical at park and resume, and the select screen comes back **with the cursor on the game just played** (12, 13, ..., 19 logged) |
| `champ_full --level 3 --target 5 --hand-s1 --hand-slot 6` (`e2e/champ5`, cf5) | **(E)** PASS: whole match at Very Hard to 5 coins, 10 rounds; CPU walks to Rock Harden (19) and Dig! Dig! Dig! (20); human hand picks of Ekans' Hoop Hurl (18), Magikarp's Splash (12), Clefairy Says (13) on the grid; roulette rounds; all Stadium 1 games DONE at Hyper |
| `champ_full --level 1 --hand-s1 --states` (`e2e/champ`, cf7), target 7 | **(E)** whole match, 16 rounds, 6 Stadium 1 games, ends with the ceremony and the top menu. Roulette stopped on Rock Harden (19), Sushi-Go-Round (17), Dig! Dig! Dig! (20); CPU walk to Ekans' Hoop Hurl (18); human hand pick Thundering Dynamo (16). The log's two FAIL lines are the tool's old hand-pick walk (one press sent before the screen took input); the tool now walks one checked press at a time (`grid_walk`, used in cf5: 0 repeats needed) |
| roulette on the grid (`probe_pick.py` on `cf7_r12.st`, `shots/roul_sheet.png`) | **(E)** fly-in from outside, roulette steps 19, 20, 0, 1, ... over all 21 slots (cursor sampled every 8 frames: 1, 3, 5, 7, 10, 13, 17, 0, 2, 4), stops, slots fly out, preview zooms in |
| CPU walk on the grid (`probe_pick.py` on `cf7_r4.st`, `shots/walk_sheet.png`) | **(E)** COM 2 walks 9 → 16 (down) → 17 → 18 and takes Ekans' Hoop Hurl |
| hand pick in Champion, all four directions (`probe_hand.py` on `cf7_r2.st`) | **(E)** 8 → D 15 → R 16 → R 17 → U 10 → L 9 |
| `quit --where free --engine s1`, `reset --phase s1game` | **(E)** PASS, PASS (regressions with the new navigation) |
| ares `s1_round --s1 0,8 --level 2` (RAM checks only) | **(E-ares)** PASS: Magikarp's Splash and Dig! Dig! Dig! picked on the grid, DONE, resumed onto the select screen with ctx game 12 / 20 |
| unit tests | 109 OK (`tests/test_menu_ui.py`: blob table offsets match genhooks, sym file and the hook table) |

Not checked: Who's the best? (Stadium 1's grid, other worker), a 9-coin match,
real hardware. Seen in angrylion: on some frames one icon (id 17 in these runs)
shows horizontal stripes for a frame; its texture is allocated and valid
(`probe_tex.py`), and the same flicker was seen on the unmodified ROM's slot 11
(select-page notes), so it looks like a renderer effect of the menu's
render-to-texture, not a layout fault; not checked on another renderer (ares
here draws no pixels).

Commands:

```text
E="python3 tools/e2e_tests.py --rom OUT/rel.z64 --manifest OUT/rel.json --emu-dir $M64P_EMU_DIR --out DIR"
$E --ids 0,1,2,3,4,5,6,7,8,9,10,11,20 grid
$E --level 2 --s1 0,1,2,3,4,5,6,7,8 free
$E --name cf5 --level 3 --target 5 --hand-s1 --hand-slot 6 --seed 11 --max-frames 250000 champ_full
$E --name cf7 --level 1 --hand-s1 --states --max-frames 250000 champ_full
$E quit --where free --engine s1 ; $E reset --phase s1game
python3 tools/ares_e2e.py --aresh ARES/build/aresh/aresh --rom OUT/rel.z64 --s1 0,8 --level 2 s1_round
```
