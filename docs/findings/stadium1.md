# Stadium 1 (US v1.0) mapping for the guest launch

Scope: everything the combined ROM needs to know about Pokémon Stadium 1 v1.0 to
run its nine Kids Club mini-games as a guest. Machine-readable versions:

- `tables/s1_v10_symbols.ld` – 186 linker `PROVIDE()` symbols
- `tables/s1_v10.json` – hook sites (vaddr, ROM offset, expected original words), state
  layout, game table
- `tables/s1_extents_static.json` – ROM extents with sizes

Only addresses, sizes and short expected-instruction words are recorded here.
No game code or data is in this repository.

## How facts were established

| Tag | Meaning |
|---|---|
| D | read from the pret/pokestadium decompilation (names, structure) |
| R | read directly from the ROM by disassembly or table walk |
| E | run in the emulator harness (`tools/harness.py`) with a patched test ROM |

Confidence: **high** = D or R confirmed by E; **medium** = D and R agree, not run;
**low** = inferred.

## Boot

| Item | Value | Source | Confidence |
|---|---|---|---|
| Entry | 0x80000400 (ROM 0x1000) | R | high |
| Boot segment | ROM 0x1000–0x7F980 → 0x80000400–0x8007ED80 | R | high |
| BSS | 0x8007ED80, size 0x85E30, ends 0x80104BB0 (cleared by the entry stub) | R | high |
| Boot stack top | 0x8007F180 | R | high |
| Main | 0x80000530 | D,R | high |
| Game thread | function 0x8002B330, thread struct 0x8007F730, stack top 0x800818E0 | D,R | medium |
| Heap | 0x80104BB0 up to the ceiling | R | high |
| 4 MB ceiling | `lui a1,0x8040` at 0x80002FA8; 6 MB branch at 0x80002F90 is not taken on retail; second use at 0x80003350 | R | medium |

ROM 0x40–0x1000 is byte-identical between S1 and S2 (compared, E). The
copy-protection read at 0xB0000E38 and the font DMA at 0xB70–0xC70 therefore
keep working when S2 owns the first megabyte of the combined ROM.

The IPL3 is CIC-6103. Any patched ROM must have its header CRC recomputed
(`builder.crc.write_checksum`); otherwise the real IPL3 hangs before the first
frame. This cost one debugging round.

## Game state dispatch and the first hook

`Game_Thread` (0x8002B330) loops on `gCurrentGameState` (0x80075668; previous
state at 0x8007566C). At the top of every iteration it calls the copy-protection
function with the current state and dispatches on the value returned.

- Hook site: 0x8002B390 (ROM 0x2BF90), `0C00A3E8` (`jal Game_DoCopyProtection`),
  delay slot `8C440000`. The return value is moved to `s0` at 0x8002B3A0.
  Replace the `jal` target with the payload entry: `s32 hook(s32 state)` returns
  the state to dispatch. It is an ordinary call site, so all caller-saved
  registers are free. Full ABI notes are in the JSON.
- State values: Kids Club 0x23, area select 0x10. State 0x23 calls
  0x8002A670, which runs the launcher and then sets state 0x10.
- The initial state is a data word at ROM 0x76268 (value 1).

Verified (E): changing ROM 0x76268 from 1 to 0x23 boots straight into the Kids
Club menu in under 100 frames. This skips the one-time init at 0x80023068 /
0x80021920 with no visible effect on the mini-games; long-run effect unverified.

## Memory pool, module and asset loaders

- Main pool control block at 0x800A6070 (left head pointer +0x28, right +0x2C).
  State is pushed and popped with four-character tags; the launcher uses
  `KDCM` for the session and `mini` per game. Popping `mini` frees everything a
  game loaded. (D,R; high, exercised by nine relaunch tests.)
- Modules ("fragments") are relocatable. Module id is the top 12 bits of the
  link address; the table index is `((vaddr >> 20) & 0xFF) - 0x10`.
  Loader 0x80004454, load-and-call 0x80029008. (D,R,E; high)
- Asset loads take ROM start/end pairs directly as arguments. All of them are
  listed with their call sites in `scratch` output `romrefs.json` and
  summarised in the extents table.

## Cartridge read funnel

Every ROM read goes through `osEPiStartDma` (0x8005E0F0). A scan of every `jal`
in the boot segment and all 77 fragments found 13 call sites, all in the boot
segment; no fragment calls a PI function and `osPiRawStartDma` has no caller.
Four of the 13 read the ROM:

| Site | Function | Use |
|---|---|---|
| 0x80000848 | 0x800007D4 | generic ROM read (modules, assets) |
| 0x8003CAB0 | audio DMA callback | sample data |
| 0x8004566C | 0x800455DC | streamed data |
| 0x8004AE34 | 0x8004ADB0 | audio bank/sequence loads |

The other nine are SRAM, FlashRAM or 64DD.

**Recommended hook:** retarget these four `jal`s to one payload wrapper that
adds the S1 base to the device address in the I/O message (offset +0xC) and
tail-jumps to `osEPiStartDma`. Verified (E) that in 45,000 frames of play every
traced cart DMA came from the single return address 0x8005EB98, so nothing
bypasses the funnel. Two direct PI reads exist (0xB0000E38 and the font block)
and both land in the region that is identical in S2.

## Save data

| Function | Role |
|---|---|
| 0x80003A14 | flash page read/write |
| 0x80003B04 | flash sector erase |
| 0x8000C8F8 | flash probe, called from 0x80000BB8 |
| 0x800280C4 | Kids Club flags from the save (bit 0 = Hyper unlocked) |

Neutralise with `03E00008 00001025` (return 0) on the IO functions and
`03E00008 24020001` (return 1) on the flag getter. Verified (E): with these
stubs the selector boots and the flag word at fragment2+0xFA28 reads 1.
Skipping the probe itself is unverified.

## Mini-game launcher

Function 0x8002F2A0 (D,R,E; high):

1. push `KDCM`; load fragment2 and call its entry (`jalr` at 0x8002F314).
2. Loop: call the selector through load-and-call at **0x8002F38C**
   (ROM 0x2FF8C, `0C00A402`, delay slot `sw t9,0x10(sp)`), arguments
   (module index 0x15, ROM 0x27BCA0, 0x285DC0, code, last game).
3. The selector returns a case id. The launcher pushes `mini`, loads
   kids_club_game_ui into segment 3, loads fragment34, the shared library for
   that game, then the game module, and calls the game entry with (0, 0).
4. Pop `mini`. Return code 0, 1 or 4 goes back to the selector, 3 replays the
   same game, 2 leaves Kids Club.

**Second hook:** replace the `jal` at 0x8002F38C. The payload returns the case
id the host menu chose. Verified (E) by replacing the word with
`addiu v0,zero,N` for each N: all nine games showed their instruction screen,
gameplay, result banner, end menu and relaunch.

| Case | Game | Fragment | Module | Entry | Shared lib |
|---|---|---|---|---|---|
| 1 | Magikarp's Splash | 6 | 0x860 | 0x86002778 | 4 |
| 2 | Clefairy Says | 7 | 0x861 | 0x86104474 | 4 |
| 3 | Run, Rattata, Run | 8 | 0x862 | 0x8620369C | 4 |
| 5 | Snore War | 10 | 0x864 | 0x864025A0 | 5 |
| 6 | Thundering Dynamo | 11 | 0x865 | 0x86501E9C | 5 |
| 9 | Sushi-Go-Round | 14 | 0x868 | 0x86801E2C | 3 |
| 13 | Ekans' Hoop Hurl | 18 | 0x86C | 0x86C046B0 | 3 |
| 15 | Rock Harden | 20 | 0x86E | 0x86E02E40 | 3 |
| 16 | Dig! Dig! Dig! | 21 | 0x86F | 0x86F02520 | 3 |

Model ids per game are in the JSON.

### Inputs and outputs (fragment2, module 0x878, loaded at 0x87800000)

| Offset | Meaning |
|---|---|
| +0xFA20 | RNG counter |
| +0xFA28 | save flags (bit 0 Hyper) |
| +0xFA2A | mode: 0 free play, 1 Who's the best |
| +0xFA2C | human count |
| +0xFA30 | s16[4]: 0 human, 1 COM |
| +0xFA38 | difficulty 0 Easy … 3 Hyper |
| +0xFA3A | win target |
| +0xFA40 | s16[4] stars |
| +0xFA48 | picker port (-1 = roulette) |
| +0xFA50 | s16[9] played flags |
| +0xFC50 | u8[4] winner flags of the last game |
| +0xFC96 | game-finished flag |

BSS defaults give four human players. Verified (E): with only P1 playing
Rattata, winner flags read `01 00 00 00` and stars[0] became 1. Magikarp with
idle players ended in a draw (all flags 0), so the host must handle "no winner".

**Auto-exit instead of the end menu** (so control returns to the host after the
result banner): fragment2+0x53A8 `24190003` → `24190006`, and the word at
fragment2+0xF990 3 → 2. As ROM patches these are at 0x10D348 and 0x117930.
Verified (E) for cases 1 and 5: the game exits after the banner and the state
goes to 0x10. Applying them as RAM patches after the module loads is
equivalent in principle but was only tested as ROM patches.

## Selector (fragment39) and "Who's the best?"

- Entry 0x825046AC (code, last game) → case id.
- Slot table at +0x885C = {1,2,3,5,6,9,13,15,16}; selected slot at +0xA288+6.
- Roulette pick at 0x82503F00 uses the fragment2 RNG helper with n = 9; COM
  pick at 0x825060E0.
- Kids Club RNG is `(guRandom() + counter) / 10 % n`; `guRandom` 0x8005D1B0,
  seed 0x8007A950. Fragment5 mixes in `osGetCount`.

For the 21-game mode the host should own selection, stars and the winner
screen, and treat S1 games as "launch case N, read winner flags". Reusing
fragment39 with a paged 3×3 grid is possible but it is the least-understood
piece and was not tested. Entering fragment39 directly with code 4 (E): opens the
Who's the best? player screen; see `docs/findings/switcher.md`.

## ROM extents

See `tables/s1_extents_static.json`.

| Tier | Size | Notes |
|---|---|---|
| Conservative | 13.75 MB | every referenced range, all audio |
| Recommended | 7.51 MB | all but audio sub-archive 4 (6.2 MB) |
| Without selector | 7.18 MB | host menu replaces fragment39 and its UI |
| Observed | 2.79 MB | traced reads, 108 extents; lower bound |

Every observed extent lies inside the static list (checked). Audio dominates:
traces touched 1.1 MB of the 10.7 MB audio archive, and only 6.6 KB of
sub-archive 4, at 0x197C1E0–0x197C728 and 0x1A2AD20–0x1A2C1AC. Mini-game
models are the files with id ≥ 0x98 (0x14A51C0–0x15BB7B0); the 11.5 MB of
battle models below that are not needed.

## Not verified

- Any 9→21 paging inside fragment39. (Entering it directly with code 4 is
  now proven: `docs/findings/switcher.md`, "Who's the best?".)
- The host-side star/winner screen for games that are not S1's.
- Skipping the flash probe; long-run effect of skipping the one-time init.
- COM players, non-default difficulty and rare sounds were not traced, so the
  observed extent list will grow.
- The auto-exit patches applied in RAM rather than in ROM.
- Running S1 above S2 in RAM (heap ceiling relocation); only the ceiling sites
  were located.
- Purpose of fragment2+0xFA68.
- Everything here is for US v1.0 only.
