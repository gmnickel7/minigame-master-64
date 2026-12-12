# Switcher and Stadium 1 guest: design, proof, limits

Markers: **(E)** proven by running the dev ROM in the emulator harness
(mupen64plus core, `tools/harness.py`), **(S)** static only (read from the ROM
or the code, never executed), **(N)** not done. Nothing here has run on a
console or on a second emulator.

Everything was tested on the 96 MiB development ROM:

```
python3 build.py --stadium1 S1.z64 --stadium2 S2.z64 --dev-96mb --debug-trigger \
    --out DEV.z64 --manifest DEV.json
python3 tools/switcher_tests.py --rom DEV.z64 --manifest DEV.json --out OUTDIR \
    --emu-dir EMU  TEST [--case N --ports HCCC --diff D --count N]
```

`TEST` is one of `install`, `install4mb`, `coldboot`, `guest`, `games`,
`roundtrips`, `trap`, `reverse`, `mode`. Each prints `ok`/`FAIL` lines and
writes screenshots to OUTDIR (never into the repository).

## Result summary

RESULTS_PLACEHOLDER

## Memory map

```
0x80000000..0x80400000  the running engine, at its original addresses
0x80400000..0x807E0000  parking space for the host engine's RAM image
0x807E0000..0x807F0000  Stadium 1 extent table (count word, then triples)
0x807F0000..0x807F3000  switcher code                    \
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
entry stub (0x80000400) become `j 0x80077120; nop`. At 0x80077120 there are 24
words of zero padding inside the engine's code segment (ROM 0x77D20; no jump,
branch or pointer into the range anywhere in the ROM, scanned). The installer
there is 20 instructions, no stack, no calls:

1. if `osMemSize` (0x80000318) is not 0x800000, skip to step 4;
2. raw cartridge read of 0xC000 bytes, ROM 0x3FF0000 to RAM 0x807F0000;
3. `jal 0x807F0018` (switcher init: control block from the template the
   builder filled, state cleared, the console's boot parameters saved);
4. the two displaced instructions, `j 0x80000408`.

The switcher itself starts Stadium 2 at 0x80077164 (after the installer), so
the image is copied once per console boot and a later Stadium 2 boot does not
wipe the control block.

**(E)** `install`: with 8 MB the control block (magic, version 2, build flags,
real memory size 0x800000) and the engine records are in place before the
first frame, and the game reaches its title screen. `install4mb`: with the
emulator set to 4 MB nothing is written above 4 MB and the game boots as if
unmodified. INSTALL_PLACEHOLDER

On a 4 MB console the result is therefore "plain Stadium 2", not a message.
A proper "Expansion Pak required" screen is **(N)**; the control block is
absent in that case and `switcher_guest_call` is never reached because nothing
points at it.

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

**(E)** In every call made by the tests (PARK_COUNT_PLACEHOLDER) the quiet point
was found at the first try (flags 0, 0 retries) and the caller's wait was 39
video interrupts from the call to "parked" in emulator time.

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
  in the harness **(N)**.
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

```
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
through untranslated and a counter at 0x807FE608 is bumped. TRAP_PLACEHOLDER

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

GAMES_PLACEHOLDER

## Other entry points

- **Mode entry** (`role = MODE_ENTRY`, target Stadium 1, `switcher_cold_boot`):
  Stadium 1 boots straight into Kids Club with its own game-select screen;
  leaving it cold boots the host engine named in the control block. **(E)**
  `mode` test.
- **Reverse direction** (Stadium 1 host, Stadium 2 guest). The switcher is
  symmetric: one record per engine, nothing else differs. **(E)** `reverse`:
  Stadium 1 parks at its state loop (3,777,600 bytes), Stadium 2 boots, the
  debug trigger fakes "port 1 won" and returns, Stadium 1 resumes with the low
  4 MB identical, its code equal to the ROM, and goes on into Kids Club under
  scripted input. What is **not** proven here is a real Stadium 2 mini-game
  as guest: that needs the other worker's Stadium 2 payload, which was not
  linked into these test builds.
- `switcher_guest_return()` with nothing parked cold boots `cb->host_engine`.
- `switcher_panic(code, arg)`: red (unmapped read) or blue screen with `arg`
  as 32 squares.

## Timing

Emulator time, counted in video interrupts (60 per second) from the moment
the host calls `switcher_guest_call()`; the core does not model cartridge
speed faithfully, so the load part is optimistic.

TIMING_PLACEHOLDER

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
- `cb->native_id` for Stadium 1 is the launcher case, not an index 0..8.
- The fit-64 worker's extents go in as `{s1_start, s1_end, new_start}` triples
  sorted by start; `build.py:build_dev` shows the two calls that write the
  table and fill `extent_table_rom`/`extent_count`.
