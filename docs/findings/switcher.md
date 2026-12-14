# Switcher and Stadium 1 guest: design, proof, limits

Markers: **(E)** proven by running the dev ROM in the emulator harness
(mupen64plus core, `tools/harness.py`), **(S)** static only (read from the ROM
or the code, never executed), **(N)** not done. Nothing here has run on a
console or on a second emulator.

Everything was tested on the 96 MiB development ROM:

```text
python3 build.py --stadium1 S1.z64 --stadium2 S2.z64 --dev-96mb --debug-trigger \
    --out DEV.z64 --manifest DEV.json
python3 tools/switcher_tests.py --rom DEV.z64 --manifest DEV.json --out OUTDIR \
    --emu-dir EMU  TEST [--case N --ports HCCC --diff D --count N]
```

`TEST` is one of `install`, `install4mb`, `coldboot`, `guest`, `games`,
`roundtrips`, `trap`, `reverse`, `mode`, `wtb`, `wtb_s2`. Each prints
`ok`/`FAIL` lines and writes screenshots to OUTDIR (never into the
repository). One emulator process per test; run them one after another.

## Result summary

| Test | What it shows | Result (last run) |
|---|---|---|
| `install` | 8 MB: image and control block in place before Stadium 2's `Main`, title reached | **(E)** PASS |
| `install4mb` | 4 MB: "Expansion Pak required" screen, Stadium 2 never starts, no hang | **(E)** PASS |
| `coldboot` | Stadium 2 menu -> Stadium 1 intro -> Stadium 2 logo | **(E)** PASS |
| `guest --case 3` | one guest call (Run, Rattata, Run), low 4 MB hashed at park and resume | **(E)** PASS |
| `games` | all nine Stadium 1 games as guests in **one** session, mixed ports and all four levels | **(E)** PASS, 54 ok |
| `roundtrips --count 10` | ten guest calls in one session, then the resumed menu starts a native game; audio and RAM checks every trip | **(E)** PASS, 93 ok |
| `trap` | read outside the extent table -> red screen, `last_error` | **(E)** PASS |
| `reverse` | Stadium 1 as host parks, Stadium 2 boots, Stadium 1 resumes | **(E)** PASS |
| `mode` | mode entry "pick a game": Kids Club, B leaves, Stadium 2 boots | **(E)** PASS |
| `wtb` | mode entry "Who's the best?": its own player screen, native COM LEVEL screen, B leaves to Stadium 2 with `return_menu` = Minigame Master | **(E)** PASS |
| `wtb_s2` | Who's the best? with a Stadium 2 game picked: park at the select screen, guest call, star awarded, next picker, select screen again | **(E)** PASS (Stadium 2 side faked, see below) |

`games` and `roundtrips` ran on the build before the no-Pak screen and the
Who's the best? work were added; `install`, `install4mb` and `wtb` on the
build before the last debug-command tweak; everything else (`wtb_s2`, `mode`,
`guest --case 3`, `trap`, `coldboot`, `reverse`) on the current code. The
changes since the `games`/`roundtrips` build do not touch the guest path
except through shared code, which `guest --case 3` and `reverse` re-exercise.
The `trap` test used to read the top-left pixel, which is the video border
(black) in the emulator; it now samples the middle of the picture.

## Memory map

```text
0x80000000..0x80400000  the running engine, at its original addresses
0x80400000..0x807E0000  parking space for the host engine's RAM image
0x807E0000..0x807F0000  Stadium 1 extent table (count word, then triples)
0x807F0000..0x807F2800  switcher code                    \
0x807F2800..0x807F3000  no-Pak screen (runs only on 4 MB, |
                        copied to 0x80200000 there)       |
0x807F3000..0x807F5000  Stadium 1 payload                 } resident image,
0x807F5000..0x807FC000  Stadium 2 payload (other worker) /  0xC000 bytes
0x807FC000..0x807FE000  switcher stack
0x807FE000..0x807FE100  control block (payload/include/control_block.h)
0x807FE100..0x807FF000  switcher state and payload variables (zeroed at boot)
```

Both engines are told the console has 4 MB (`osMemSize` is rewritten before
each engine boot, and Stadium 2's one call of `osGetMemSize` at 0x80003340 is
replaced by `lui v0,0x40`), so neither touches the upper half. **(E)** With
the hook, Stadium 2's cached memory size reads 0x400000 and the game runs
normally; Stadium 1 never looks (it always assumes 4 MB).

### Why the heap is not pinned lower

The brief asked to consider pinning Stadium 2's heap below 4 MB so the parked
image fits. That is not needed and was not done: the parked image leaves out
the engine's read-only code, which is copied back from the cartridge on
resume. Sizes: Stadium 2 code 0x80000400..0x800851A0, Stadium 1 code
0x80000400..0x80065FC0 (both from the public split configurations and checked
against the entry stubs' BSS-clear loops). Parked bytes: Stadium 2 0x37B260
(3,650,144), Stadium 1 0x39A440 (3,777,600); the space is 0x3E0000. No gap
skipping, heap stays a full 4 MB. `builder/control_block.py:engine_config`
refuses a configuration that does not fit.

The assumption "the code range is never written" is checked in every `guest`
and `roundtrips` run: the test compares the code range in RAM at the moment of
parking with the ROM. **(E)** Equal every time for Stadium 2, and for Stadium 1
in the `reverse` test.

## Install (console boot)

`tables/s2_switcher_hooks.json`. The first two instructions of Stadium 2's
entry stub (0x80000400) become `j 0x80077120; lui t0,0x8000` (the delay slot
holds the installer's first instruction). At 0x80077120 there are 24 words of
zero padding inside the engine's code segment (ROM 0x77D20; no jump, branch or
pointer into the range anywhere in the ROM, scanned). The installer uses all
24, no stack:

1. `osMemSize >> 23`: non-zero means 8 MB;
2. 8 MB: raw cartridge read of 0xC000 bytes, ROM 0x3FF0000 to RAM 0x807F0000,
   then `jalr 0x807F0018` (switcher init: control block from the template the
   builder filled, state cleared, the console's boot parameters saved);
3. 4 MB: raw cartridge read of the 0x800 bytes at image offset 0x2800 (the
   "Expansion Pak required" screen) to 0x80200000, then `jalr 0x80200018`,
   which never returns;
4. the two displaced instructions, `j 0x80000408`.

The switcher itself starts Stadium 2 at 0x80077174 (after the installer), so
the image is copied once per console boot and a later Stadium 2 boot does not
wipe the control block.

**(E)** `install`: with 8 MB the control block (magic, version 2, build flags,
real memory size 0x800000) and the engine records are in place before the
first frame, and the game reaches its title screen.

### Without an Expansion Pak

`payload/src/nopak` (original code, 1,056 bytes, linked at 0x80200000, stored
at resident image offset 0x2800 so it travels with the image): a dark blue
320x240 picture with three lines in a 5x7 font of our own, doubled:

```text
EXPANSION PAK REQUIRED          (yellow)

TURN THE POWER OFF AND          (white)
INSERT AN EXPANSION PAK
```

Nothing of either game runs, so nothing can touch the missing memory (the
Stadium 2 worker's bootstrap, which has no 8 MB check, is never reached).
No sound; the screen stays until power-off. **(E)** `install4mb`: emulator
set to 4 MB, the blob is at 0x80200000, the CPU stays in its loop, the
picture has the background and both text colours, and the video keeps
running for 120 more frames.

**RESET during an engine boot.** The boot code does not measure memory again
on a RESET, so the installer sees whatever `osMemSize` holds. From the
switcher's `boot_engine` until the new engine's payload restores the real
size (about 32 frames), that is 4 MB, and a RESET there used to land on this
screen with the Pak installed. The screen now first reads the control block
magic at 0x807FE000 through KSEG1: it survives a RESET and cannot be there
without the Pak (reads where no RDRAM is installed are harmless; libultra's
`osGetMemSize` probes the same way). With the magic present it writes 8 MB to
`osMemSize` (cached store plus Hit_Writeback_Invalidate_D, because the
installer's load left the old value in the D-cache) and jumps to Stadium 2's
entry stub, so the installer takes its 8 MB path. See
[hardware.md](hardware.md). `osResetType` cannot be used for this: the boot
code leaves 0x80000300.. alone on a RESET and the switcher writes 0 there.

Found on the way: mupen64plus schedules no vertical retrace at all while
`VI_V_INTR` is beyond `VI_V_SYNC` (`set_vi_vertical_interrupt`), so the first
version (V_INTR 0x3FF, like the panic screen) froze the emulator's video and
frame counter at frame 0. Real hardware scans out regardless. The screen now
writes V_SYNC first and a normal V_INTR of 2 (the MI mask is clear, so the
interrupt goes nowhere). The panic screen keeps 0x3FF; it is only ever
reached with a retrace already scheduled.

## Cold boot

`switcher_cold_boot(engine)`: interrupts off, own stack, bring the hardware to
rest (mask MI, wait for and halt the RSP, wait for the RDP, let the audio DAC
drain, blank video, acknowledge PI and SI), restore the boot parameters at
0x80000300 with memory size 4 MB and reset type 0, flush the data cache, read
the engine's first 1 MiB (ROM 0x1000 of that engine) to 0x80000400, load the
extent table when the engine is Stadium 1, flush both caches, set SR/Cause/
Compare/FCSR and the registers the boot code would leave, jump to the entry.

**(E)** `coldboot`: Stadium 2 menu, cold boot Stadium 1 (its intro plays; every
cartridge read went through the extent table to 0x4000000 and up), START,
cold boot Stadium 2 (logo and intro play). Screenshots only; the intro movies
were not compared frame by frame with the originals.

Since `s2_boot_logo` (tables/s2_hooks.json; docs/findings/stadium2.md, "N64
logo") a boot of Stadium 2 by the switcher shows no N64 logo: the boot state
runs only the logo fragment's lasting work, about 120 frames sooner. The
hook tells a switcher boot from power-on and RESET by `cb->switch_count`
(non-zero after any `switcher_cold_boot` or `switcher_guest_call`; the
switcher's init copies the template, which has 0). **(E)** `tools/e2e_tests.py
--film`: Stadium 2 guest and host boots without the logo; Stadium 1 booted as
a guest (`free --s1 0`) or for Who's the best? shows no logo or intro either
(its payload goes from the top of its state loop to the launcher or Kids
Club). Both engines show one field of their own RAM when their libultra starts
the VI (stadium2.md, "One field of RAM on the screen"), which the switcher
cannot prevent; not fixed.

## Guest call: parking the host

`switcher_guest_call()` is an ordinary function call for the host. The caller
must be the game thread at a point where it has stopped submitting graphics
tasks (both debug triggers sit at the top of a state loop: previous screen
torn down, next one not loaded).

1. Save s0..s7, gp, sp, fp, ra and SR; switch to the switcher stack.
2. Wait three video fields with interrupts **on**: the host's scheduler
   finishes whatever graphics task is in flight; only the per-field audio
   task keeps going.
3. Interrupts off; if the RSP is running, a DMA is in flight, PI or SI is
   busy, or an SP/SI/PI/DP interrupt is pending and unmasked, turn interrupts
   back on for a moment and try again (bounded; a forced park sets a flag).
4. Save CP0 (Index, Random, EntryLo0/1, Context, PageMask, Wired, EntryHi,
   Count, Compare, Cause, EPC, WatchLo/Hi, XContext, ErrorEPC), all 32 TLB
   entries, the 32 FPU registers as 64-bit values and FCSR.
5. Save device state: 14 VI registers, MI mask, SP status and PC, DPC status,
   the eight PI domain registers, the 64 bytes of PIF RAM.
6. Mask all interrupts, copy RAM below and above the code range to
   0x80400000, let the audio DAC run out (bounded to three fields).
7. Role `GUEST_CALL`, status `REQUESTED`, cold boot the guest.

**(E)** In every call made by the tests (the nine `games` calls, the ten
`roundtrips` calls, `guest`, `reverse` and `wtb_s2`) the quiet point was found
at the first try (flags 0, 0 retries) and the caller's wait was 39 video
interrupts from the call to "parked" in emulator time.

## Guest return: resume

`switcher_guest_return()` from the guest: quiet the hardware as for a cold
boot, flush the data cache, copy the parked image back, read the host's code
range from ROM, flush caches, then restore devices in this order: PI domain
registers; RSP halted with the host's signal bits, interrupt-on-break setting
and PC; RDP status; AI rate registers; controllers; VI registers; MI mask.
Then FPU, TLB, CP0, the saved registers, `v0 = cb->status`, SR, `jr ra`.

Details that mattered:

- **Count/Compare.** Count is restored to its value at the call and Compare
  rewritten, so the host's timer queue sees no jump. If the timer interrupt
  was pending at the park, Compare is set just ahead of Count so it fires
  again. The host's wall clock therefore does not include the guest's time.
- **Audio.** AI_DACRATE and AI_BITRATE are write-only. Both games call
  `osAiSetFrequency(32000)` exactly once at boot (**(E)**, write breakpoints
  from the first instruction: 0x5F0 and 0xF in both), so the values are in the
  engine record (`tables/switcher_config.json`) and written back on resume.
  The guest's queued samples are drained before the copy; the host comes back
  with an empty DAC and simply queues its next buffer. **(E)** After each
  resume the host wrote AI_LEN 120 times in 120 frames and never rewrote the
  rate registers; no hang. Whether there is an audible click cannot be judged
  in the harness **(N)**. What each engine still plays at the park and
  resume is now measured with the audio capture (docs/findings/audio.md):
  both sides of a Stadium 2 guest call are faded and silent at the switch
  **(E)**; a Stadium 2 host still cuts its menu music at the park **(E)**.
- **Controllers.** The saved PIF RAM is the host's last command block with
  answers. The error bits are cleared, the block is written back with the
  "new commands" flag, and the interface parses it again. **(E)** The resumed
  menu takes input from port 1 at once. The engine record has a slot
  (`cont_lastcmd`) for forcing the host to resend its commands; it is 0 for
  both engines because it was not needed.
- **Video.** All VI registers are rewritten, status last; the host's video
  manager rewrites them at its next retrace anyway.
- **RSP/RDP.** Because of the quiet point nothing is in flight, so there is no
  task to restart. The RSP's DMEM/IMEM are not saved; both engines load the
  microcode for every task.

**(E)** `guest` and `roundtrips`: a SHA-1 of the low 4 MB taken at the "parked"
breakpoint and one taken just before the switcher restores SR and returns are
identical (0 bytes differ), every trip. The switcher's own rotating XOR sum
of the parked image before and after the guest ran is also equal (the guest
never wrote above 4 MB).

## Stadium 1 payload (`payload/src/s1`, `tables/s1_hooks.json`)

Built for 0x807F3000 against `tables/s1_v10_symbols.ld`. Its variables are at
0x807FE600, outside the image, because the other worker's bootstrap may copy
the resident image again.

### Cartridge reads

The four `jal osEPiStartDma` that read the game cartridge (0x80000848 files,
0x8003CAB0 audio samples, 0x8004566C audio stream, 0x8004AE34 audio bank)
become `jal s1_dma_hook`. The hook looks the Stadium 1 offset up in the extent
table by binary search and rewrites the message's device address:

```text
ROM, at cb->extent_table_rom:   u32 count, then count x { s1_start, s1_end, new_start }
RAM, at 0x807E0000:             the same bytes, loaded by the switcher each time it boots Stadium 1
```

Sorted by `s1_start`, not overlapping; a read must lie inside one extent. The
builder writes the table (dev build: one entry {0, 0x2000000, 0x4000000}) and
sets `cb->extent_count`. The ROM area reserved in the dev build is
0x3FFC000..0x4000000 (1,365 entries); RAM takes 5,461.

A read that no extent covers: in a dev or debug build the switcher stops with
a **red screen** and the offset drawn as 32 squares (white = 1), and
`cb->last_error = 0x01000000 | offset`; in a release build the read goes
through untranslated and a counter at 0x807FE608 is bumped. **(E)** `trap`:
the test shortens the only extent while Stadium 1 is about to load a game;
the next read stops with a red screen, `last_error` 0x01xxxxxx and status
`ERROR`.

Site 0x8004566C (audio stream) was never reached in any test: **(S)**.

### Saves

`s1_flash_page_io` (0x80003A14) and `s1_flash_erase` (0x80003B04) return 0,
`s1_kids_club_flags` (0x800280C4) returns 1 (Hyper unlocked). Stadium 1 as a
guest never touches the save chip; the host's save data is not at risk from
it. **(E)** in the sense that the games run with the stubs; the flash probe at
boot is not skipped **(N)** and was not a problem in the emulator.

### Launching one game

- `s1_state` hook (0x8002B390, the `jal Game_DoCopyProtection` at the top of
  the state loop): in the guest role with status `REQUESTED`, set status
  `RUNNING` and go to state 0x23 (Kids Club launcher).
- `s1_selector` hook (0x8002F38C, the launcher's load-and-call of the
  game-select module): first time, set up the players and return
  `cb->native_id` (launcher case 1, 2, 3, 5, 6, 9, 13, 15 or 16) instead of
  showing the selector; second time (the game came back), collect results and
  call `switcher_guest_return()`.

Player setup writes the Kids Club variables in module 0x878 (addresses in
`docs/findings/stadium1.md`): human/COM per port from `cb->port[]`, human
count, COM level from `cb->difficulty` (0..3), free-play mode. The guest
always runs the game in Stadium 1's free-play mode whatever `cb->mode` says;
the host owns stars and totals.

Three words of module 0x878 are changed in RAM after it is loaded (expected
old values are checked; a mismatch returns status `ERROR`):

| Offset | Old | New | Effect |
|---|---|---|---|
| +0x53A8 | `li t9,3` | `li t9,6` | banner dismissed: finished, no end menu |
| +0x53B8 | `li t5,1` | `li t5,0` | do not draw the end-menu box during the fade-out |
| +0xF990 | 3 | 0 | end-menu entry 0 would return "selector", not "replay" |

The second one was added after screenshots showed the "Play again / Play a
different game / Quit" box for the half second of the fade-out.

Random numbers: a cold-booted engine would play the same "random" game every
time. The payload XORs `cb->rng_seed` (or, when that is 0, the CPU counter
mixed with the switch count) into the engine's `guRandom` seed and the Kids
Club counter.

### What comes back

`cb->winner[i]` = Stadium 1's winner flag for port i (0 or 1; all 0 is a draw),
`cb->placing[i]` = 1 for winners, 2 for the others (Stadium 1 has no finer
ranking), `cb->score[]` = 0, `cb->native_result` = what the game module
returned, `cb->status` = `DONE`, or `ABORTED` when the player chose Quit in the
pause menu, or `ERROR`. `switcher_guest_call()` returns `cb->status`.

The result banner is Stadium 1's own. It still waits for **A on controller 1**
after a three-second minimum, like the original; with four COM players
someone must press A.

**(E)** `games`, one session, all nine (ports per call, H human, C computer;
levels 0..3 rotate). Human ports get no input except the A presses the
script sends, so the computer usually wins; a draw comes back as all zero.

| Game | Ports | Level | Winner flags | Frames: call -> resumed |
|---|---|---|---|---|
| Magikarp's Splash | HCCC | 0 | 0 0 0 1 | 1980 |
| Clefairy Says | HHCC | 1 | 0 0 0 1 | 5731 |
| Run, Rattata, Run | CCCC | 2 | 0 1 0 0 | 2125 |
| Snore War | HCCC | 3 | 0 1 0 0 | 3444 |
| Thundering Dynamo | CHCC | 0 | 0 1 0 0 | 1461 |
| Sushi-Go-Round | HCCC | 1 | 0 1 0 0 | 4716 |
| Ekans' Hoop Hurl | HHHH | 2 | 0 0 0 0 (draw) | 4454 |
| Rock Harden | HCCC | 3 | 0 0 1 0 | 4619 |
| Dig! Dig! Dig! | HCCH | 0 | 0 0 1 0 | 1657 |

Every call: status DONE, placings consistent with the flags, no switcher
error, the parked image unchanged (switcher's own sums), Stadium 2 back in its
mini-game state.

## Other entry points

- **Reverse direction** (Stadium 1 host, Stadium 2 guest). The switcher is
  symmetric: one record per engine, nothing else differs. **(E)** `reverse`:
  Stadium 1 parks at its state loop (3,777,600 bytes), Stadium 2 boots, the
  debug trigger fakes "port 1 won" and returns, Stadium 1 resumes with the low
  4 MB identical, its code equal to the ROM, and goes on into Kids Club under
  scripted input. A real Stadium 2 mini-game as guest needs the other
  worker's Stadium 2 payload, which is not linked into these test builds:
  **(N)** here (that worker proved its guest role with its own stand-in).
- `switcher_guest_return()` with nothing parked cold boots `cb->host_engine`.
- `switcher_panic(code, arg)`: red (unmapped read) or blue screen with `arg`
  as 32 squares.

## Mode entry (whole modes of Stadium 1)

`cb->role = CB_ROLE_MODE_ENTRY`, `cb->target_engine = ENGINE_S1`,
`cb->host_engine` = the engine to come back to, `cb->mode`, then
`switcher_cold_boot(ENGINE_S1)`. Nothing is parked. The Stadium 2 host stub
(`s2_host_whos_the_best`, branch w2/s2-guest-host) does exactly this for the
menu's `next` = 191, with `cb->mode = 1` and `cb->port[]` from its human mask.

| `cb->mode` | Stadium 1 starts in |
|---|---|
| 0 `CB_S1_MODE_PICK_A_GAME` | the Kids Club's first menu (free play or Who's the best?) |
| 1 `CB_S1_MODE_WHOS_THE_BEST` | the player screen of "Who's the best?" |

### Who's the best?

The state hook sends the first state of the boot to the Kids Club (0x23). The
selector hook then loads the game-select module itself (module loader
0x80004454, call, `main_pool_try_free`: what the launcher's load-and-call
does) so it can patch it in between, and enters it with code 4, which is
what the module gets after a finished Who's the best? session:

- Kids Club variables first: mode 1, player 1 joined (they chose the mode on
  the Stadium 2 menu) plus any port the Stadium 2 menu had as human, the rest
  computer, stars 0, difficulty 1 (Normal, the native default), win target 3.
- The module opens its player screen ("Who wants to play?", `1P vs COM vs COM
  vs COM`, cursor on Ready!). From there everything is native: players join
  with A, Ready! opens the **COM LEVEL** box (Hyper / Hard / Normal / Easy;
  Hyper is offered because the save-flag getter is stubbed to "unlocked", the
  same choice the Stadium 2 side made for Very Hard), then the win target
  (1..9 stars), then the roulette for the first game.
- One word of the module is patched after loading (old word checked, it is a
  relocated `jal`, so the check is computed from the load address):
  +0x3504 `jal 0x82502FAC` ("B on the player screen: back to the first
  menu") becomes `jal s1_wtb_back`, which does what B on the first menu does:
  fade out and return "no game". So B leaves the mode instead of offering free
  play. B on the COM LEVEL and win-target screens still goes back one step
  (native).
- Leaving: the selector returns 0, the launcher leaves the Kids Club, the
  state hook sees the mode-entry role on a later state and cold boots
  `cb->host_engine` with role `CB_ROLE_HOST_BOOT` and:

| Field | Offset | Value |
|---|---|---|
| `return_menu` | 0x78 | `CB_RETURN_MINIGAME_MASTER` (1) after Who's the best?, `CB_RETURN_TITLE` (0) after the plain Kids Club |
| `return_reason` | 0x79 | `CB_EXIT_BACK` (0) backed out of the set-up, `CB_EXIT_QUIT` (1) chose Quit in a game's end menu, `CB_EXIT_ERROR` (2) |

  The engine that boots reads `return_menu`, opens that menu and sets the
  field back to 0. **The Stadium 2 side of this is not written** (it belongs
  to the s2-guest-host/menu-ui payload): today Stadium 2 boots to its title.

- "Quit" in a game's end menu returns code 0 to the selector; in this mode
  the hook returns 0 at once (leave, reason QUIT) instead of showing the Kids
  Club's first menu. "Play again" after a champion (code 4) goes back to the
  player screen, native. **(S)**: the Quit path was not run in the emulator.

**(E)** `wtb`: player screen in Who's the best? mode with ports `[human, COM,
COM, COM]` and the patch applied; Ready! opens COM LEVEL; D-down moves to
Easy; B returns to the player screen; B leaves; Stadium 2 is cold-booted
(switch count +1, role HOST_BOOT) with `return_menu` 1 and `return_reason` 0.
**(E)** `mode` (cb->mode 0): Kids Club first menu, B leaves, Stadium 2 boots.

### Stadium 2's games in Stadium 1's picks

How Stadium 1 picks (module 0x825, read from the code): the first game of a
session is a roulette over the 3x3 grid, uniform over the 9 games
(`0x82503F00`, the Kids Club RNG with n = 9). After each game the module 0x878
end code makes the player with the fewest stars the picker (`+0x304C`); a
human picker moves a cursor over the grid, a computer picker takes a random
game not played yet (`0x825060E0`) and the cursor walks to it.

What the payload adds, in the selector hook, after the module returns its
pick and before the launcher loads anything:

- **Random picks only** (roulette, or a computer picker). Roulette: draw
  0..20; 0..11 is a Stadium 2 game, otherwise the module's own pick stands,
  so all 21 games are equally likely, like the 9 natively. Computer picker:
  an equal chance among the games not yet picked of all 21 (bitmask
  `played21`, reset when all are played), the module's pick standing for
  "a Stadium 1 game".
- A human picker gets the native 3x3 grid: Stadium 1's nine only. **(N)**
  A page of Stadium 2 games in the grid would need icons and names drawn
  into the module's UI (see the art gap below).
- A Stadium 2 game is run with `switcher_guest_call()` right there: the
  select module has faded out and freed everything, which is the same kind
  of quiet point as the top of the state loop. Request: `native_id` = game id
  0..11 (`cb->game` the same, the combined list order of the Stadium 2 menu),
  ports from the Kids Club seats (human / COM, all four always play), level =
  Kids Club difficulty by index (0 Easy .. 3 Hyper = Very Hard), `mode` 1
  (a championship round). The mode-entry request is put back afterwards and
  the boot markers follow the switch count.
- Result into Stadium 1's own scoring: one star per winner flag (a draw
  gives none, as natively), the last-game winner flags, then the module's
  own next-picker function. If somebody reached the win target the module is
  entered with code 4 (player screen, as after a session); otherwise code 1,
  and the select screen comes back for the next pick. An ABORTED or failed
  call gives no stars and continues.

**(E)** `wtb_s2`: first pick forced (debug command 0x800 | id+1) to Stadium 2
game 0: Stadium 1 parks at the select screen, the request is
`native 0, ports [1,2,2,2], level 1`; Stadium 2 boots as the guest (no
Stadium 2 payload in this build: the test drives it to a game pick and the
debug trigger fakes "port 1 won"); Stadium 1 resumes with the low 4 MB
identical; at the next load of the select module: stars `[1,0,0,0]`, picker
port 1 (a computer), mode-entry request restored, `played21` bit 0 set; the
computer's pick (forced to stay a Stadium 1 game) Snore War runs natively.
In the first run, without forcing the second pick, the computer picked
another Stadium 2 game and a second guest call started, as designed.

### Not done / gaps

- **Art gap.** The roulette and the computer's cursor always land on one of
  Stadium 1's nine tiles; when the draw is a Stadium 2 game, the screen shows
  the Stadium 1 tile it landed on and then Stadium 2's own instruction screen
  appears. Stadium 1's select UI (`kids_club_select_ui`) has no icons or names
  for Stadium 2 games. A faithful roulette needs either 21 tiles (a second
  page) or a "Stadium 2" tile whose art is composed at build time from the
  Stadium 2 ROM's menu icons; neither is done.
- **Stars screen after a Stadium 2 game.** Natively the stars are shown by
  the Kids Club game's own end sequence (module 0x878 drawing inside the game
  module's loop). After a Stadium 2 game the stars are counted but Stadium 1
  shows no standings screen; the player sees Stadium 2's own result screen and
  then the select screen. If a Stadium 2 game decides the session, Stadium 1's
  champion ceremony is not shown and the player screen comes back. **(N)**
- The real Stadium 2 guest (its payload) was not linked into these builds:
  the round trip S1 -> S2 game -> S1 is proven with a faked result only.

## Timing

Emulator time, counted in video interrupts (60 per second) from the moment
the host calls `switcher_guest_call()`; the core does not model cartridge
speed faithfully, so the load part is optimistic.

| Step | Frames after the call |
|---|---|
| host parked | 39 (three fields of wait, then the copy) |
| Stadium 1 reaches its launcher | 46 |
| first picture of the guest (instruction screen) | 80..106 |
| resume after the game's banner | the game's length + about 40 |

Stadium 1's cold start is short because the guest role goes straight from the
top of the state loop to the launcher (no intro, no title).

## Debug trigger (temporary)

`build.py --debug-trigger` applies `tables/debug_trigger_s2.json` (the `jal`
at 0x80072994, top of Stadium 2's mini-game launcher loop, goes through
`switcher_debug_s2_hook`) and sets build flag `CB_BUILD_DEBUG`. A test writes
a command to 0x807FE104; the next time a game is picked in the Stadium 2 menu
(or Stadium 1 passes the top of its state loop) the command runs:

| Command | Meaning |
|---|---|
| 1..16 | guest call: Stadium 1 launcher case (from Stadium 2), or Stadium 2 game id + 1 (from Stadium 1); ports at 0x807FE108, COM level at 0x807FE10C |
| 0x100 + engine | cold boot that engine as host |
| 0x200 + engine | cold boot that engine in mode-entry role |
| 0x400 | (in a Stadium 2 guest) fake a result and return |

Without the flag none of this is in the ROM's hook list, and the unit tests
check that a default build does not contain the trigger hook.

## Failures and dead ends

- **The committed starting point did not build** (macro names in
  `control_block.h` collided with function names). The switcher was rewritten
  with separate names for the C bodies.
- **Short cartridge reads to unaligned RAM.** The first Stadium 1 cold boot
  stopped with "unmapped read": the extent table's last word was 0. A PI read
  of 0x80 bytes or less to a RAM address that is not a multiple of 8 is
  shortened by `address & 7` bytes (hardware behaviour the core emulates). The
  table is now stored with its count word and read in one piece to an aligned
  address; the switcher checks the count and stops if it does not match.
- **IS-Viewer window.** The core maps a debug device at cartridge address
  0x13FF0000 for CPU reads. The resident image sits at ROM 0x3FF0000 and is
  only ever read by DMA, which is not affected. Do not read it through the
  CPU.
- **Savestates are tied to the ROM build.** The test tool keeps one menu
  savestate per build.
- **Breakpoints added after start miss boot-time events** (the first Stadium 1
  audio probe saw nothing). Use `pause_at_start=True`.
- **Extent table location.** First placed at 0x807F8000; moved to 0x807E0000
  when the Stadium 2 payload took 0x807F5000..0x807FC000. `PARK_LIMIT` went
  from 0x807F0000 to 0x807E0000 for that.
- **Auto-exit value.** `docs/findings/stadium1.md` patched +0xF990 to 2 (leave
  Kids Club). 0 (back to the selector) is used instead so the launcher calls
  the selector hook again, which is where results are collected with the
  module's variables still loaded.
- **Test-tool faults that looked like switcher faults.** In the first
  nine-game run Clefairy Says and Ekans' Hoop Hurl "failed": the one A press
  after a resume was ignored while Stadium 2's game-select screen was still
  fading in, so the call started late and the script's START came before the
  instruction screen. The tool now keeps pressing A until the call happens.
  The "first picture" frame count was also wrong at first (the core keeps
  showing the host's last frame while video is blanked).

## Not verified, and risks

- No console, no second emulator. The core does not model RSP/RDP timing or
  DAC behaviour closely; the quiet-point logic and the audio drain are the
  parts most likely to behave differently on hardware. Mitigations kept in the
  code: bounded waits with flags in the switcher state (0x807FE118), the
  `cont_lastcmd` slot, and the fallback that cold boots the host.
- Parking is only proven from the two debug-trigger points (top of Stadium
  2's launcher loop, top of Stadium 1's state loop). A caller elsewhere must
  also be on the game thread with no graphics task about to be submitted.
- Host wall-clock time does not advance while the guest runs.
- Reset button during a guest: the console boots Stadium 2 through the
  installer, the control block is rebuilt and the parked image is forgotten.
  Not tested **(N)**.
- PAL, and Stadium 1 v1.2: not supported by the tables **(N)**.
- Stadium 1 flash probe at boot is left in place **(N)**.
- The 64 MiB layout (many extents): only the lookup code and a one-entry
  table have run. The lookup is a plain binary search; a unit test with a
  multi-entry table on the Python side is **(N)**.
- Who's the best?: the Quit path after a game, a session decided by a
  Stadium 2 game, and long sessions mixing both engines were not run **(N)**.

## Integration notes

- Stable interfaces: `payload/include/control_block.h` (layout version 2,
  `switcher_cold_boot`, `switcher_guest_call`, `switcher_guest_return`,
  `switcher_panic`, `SWITCHER_INIT` at 0x807F0018), mirrored in
  `builder/control_block.py`; a unit test compares the two.
- Two installers exist. Mine is the entry-stub hook above (checks for 8 MB).
  The Stadium 2 worker's `s2_bootstrap` copies the image from thread code and
  calls the same init; init is written to be called from either place and
  more than once. Their bootstrap has no 8 MB check, so on a 4 MB console it
  would write to memory that is not there. Keep one: the entry-stub installer
  makes the other unnecessary, and then their bootstrap only needs
  `cb->magic == CB_MAGIC` as its "is the switcher there" test.
- `s2_force_4mb` is in both workers' tables with identical words;
  `build.py` applies identical duplicates once and stops on any other overlap.
- `payload/Makefile` was edited by both workers (same two `CFLAGS` lines).
- `cb->rng_seed == 0` means "seed from the CPU counter".
- **New control block fields** (layout version unchanged, they were
  reserved): `reserved` at 0x74 (panic argument), `return_menu` 0x78,
  `return_reason` 0x79. Stadium 2's payload must, on a boot with role
  `CB_ROLE_HOST_BOOT` and `return_menu == CB_RETURN_MINIGAME_MASTER`, skip
  the title and open the Minigame Master submenu (WHO'S THE BEST? / MINI-GAME
  CHAMPION), then write 0 back. The s2-guest-host stub for `next` = 191
  already sets everything Stadium 1 reads (`role`, `host_engine`,
  `target_engine`, `mode` 1, `port[]`).
- **4 MB consoles** never run either game now; the s2 bootstrap's missing
  8 MB check no longer matters, but the entry-stub installer must stay the
  first code to run.
- The Stadium 2 guest started from Stadium 1 gets `mode` 1 (championship
  round) and `native_id` 0..11; the s2 payload's guest role must accept a
  request whose `host_engine` is Stadium 1.
- `cb->native_id` for Stadium 1 is the launcher case, not an index 0..8.
- The fit-64 worker's extents go in as `{s1_start, s1_end, new_start}` triples
  sorted by start; `build.py:build_dev` shows the two calls that write the
  table and fill `extent_table_rom`/`extent_count`.
