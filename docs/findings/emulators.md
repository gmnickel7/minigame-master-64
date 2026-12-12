# Emulators: what a combined ROM gets by default

Question: the combined ROM is not in any emulator's database (its boot
segment carries hooks, so its header checksum differs from Stadium 2's).
What does each emulator then do about RDRAM size, save type, CIC, ROM size,
and code that the switcher overwrites at run time? Which settings must a
user change?

How this was established: by reading each emulator's source at the commit
given below (S), plus what the project's own harness (mupen64plus core)
showed when running patched ROMs, which are all "unknown" to its database
(E). Nothing was run on Project64, ares, gopher64 or RetroArch.

| Emulator | Commit read (date) |
| --- | --- |
| Project64 | [`1e78614`](https://github.com/project64/project64/tree/1e78614f1621b683e39633068897a8f65b6473d8) (2026-12-07) |
| ares | [`99a40a4`](https://github.com/ares-emulator/ares/tree/99a40a48677075c4b6b120ef69c656fe48fbed98) (2026-12-02) |
| mupen64plus-core (harness build) | [`eb40331`](https://github.com/mupen64plus/mupen64plus-core/tree/eb403312affbf1e17ad3338367e9a998b2dc90a0) (2026-12-07) |
| RetroArch Mupen64Plus-Next | [`8623e49`](https://github.com/libretro/mupen64plus-libretro-nx/tree/8623e490a8773fcb6c10f424cebbdb0ac44e88ea) (2026-11-24) |
| RMG (mupen64plus-core frontend) | [`e2bbb66`](https://github.com/Rosalie241/RMG/tree/e2bbb66415ef96ffe622b03672eafc11ae7c9e18) (2026-12-03) |
| gopher64 | [`c1175d4`](https://github.com/gopher64/gopher64/tree/c1175d49034bfdf2f8380a18a736dd3b5bc06d19) (2026-12-09) |
| simple64 | not read: the repository is archived (February 2025, superseded by gopher64, per the [emulation wiki](https://emulation.gametechwiki.com/index.php/Simple64)) and was not reachable from this session |
| ParaLLEl N64 (libretro `parallel-n64`) | not read |

## Short answer

With the header recommended below, **no setting has to be changed in any of
the emulators read**, provided the user has not switched off the Expansion
Pak (8 MB). The combined ROM needs 8 MB because the switcher and the parked
engine live in the upper 4 MB. The output ROM stays 64 MiB (the fit plan,
[layout.md](layout.md)), so no ROM-size limit is involved.

## Per emulator

| | RDRAM for an unknown ROM | Save type for an unknown ROM | CIC-6103 detection | Code reloaded by PI DMA | `CACHE` instructions | Settings a user must change |
| --- | --- | --- | --- | --- | --- | --- |
| **Project64** | 8 MB: setting "Unknown RDRAM Size" defaults to `0x800000` ([Settings.cpp:134](https://github.com/project64/project64/blob/1e78614f1621b683e39633068897a8f65b6473d8/Source/Project64-core/Settings.cpp#L134), used in [MemoryVirtualMem.cpp:163](https://github.com/project64/project64/blob/1e78614f1621b683e39633068897a8f65b6473d8/Source/Project64-core/N64System/Mips/MemoryVirtualMem.cpp#L163)). Known ROMs without an RDB value get 4 MB; Stadium 2's RDB entry says 8 | "Auto": the first access to the cartridge's save address switches to FlashRAM ([CartridgeDomain2Address2Handler.cpp:17](https://github.com/project64/project64/blob/1e78614f1621b683e39633068897a8f65b6473d8/Source/Project64-core/N64System/MemoryHandler/CartridgeDomain2Address2Handler.cpp#L17)) | sum of the words at 0x40..0x1000 ([N64Rom.cpp:280-299](https://github.com/project64/project64/blob/1e78614f1621b683e39633068897a8f65b6473d8/Source/Project64-core/N64System/N64Rom.cpp#L280)); unchanged bytes, so 6103 | default "SMM-PI DMA" = on: every PI DMA clears recompiled code in the target range ([PeripheralInterfaceHandler.cpp:310](https://github.com/project64/project64/blob/1e78614f1621b683e39633068897a8f65b6473d8/Source/Project64-core/N64System/MemoryHandler/PeripheralInterfaceHandler.cpp#L310)). Defaults also have "SMM-FUNC" (block contents re-validated) and "SMM-TLB" on ([Settings.cpp:175-179](https://github.com/project64/project64/blob/1e78614f1621b683e39633068897a8f65b6473d8/Source/Project64-core/Settings.cpp#L175)) | default "SMM-Cache" = on: the recompiler turns index/hit-invalidate `CACHE` ops into code invalidation ([x64RecompilerOps.cpp:2008](https://github.com/project64/project64/blob/1e78614f1621b683e39633068897a8f65b6473d8/Source/Project64-core/N64System/Recompiler/x64-86/x64RecompilerOps.cpp#L2008)) | none. Check that "Unknown RDRAM Size" (Options, Defaults) is still 8 MB and that the self-mod methods were not turned off |
| **mupen64plus core**, **RMG**, **RetroArch Mupen64Plus-Next** | 8 MB (`DisableExtraMem` default 0; Next: core option "Disable Expansion Pak" default False, [libretro_core_options.h:1463](https://github.com/libretro/mupen64plus-libretro-nx/blob/8623e490a8773fcb6c10f424cebbdb0ac44e88ea/libretro/libretro_core_options.h#L1463)) | unknown ROM gets the EEPROM default, but the cartridge code switches to FlashRAM on the first FlashRAM command ([cart.c:158](https://github.com/mupen64plus/mupen64plus-core/blob/eb403312affbf1e17ad3338367e9a998b2dc90a0/src/device/cart/cart.c#L158)); E: both games save and load in the harness | the core runs the real IPL3 from the ROM; any correct 6103 IPL3 boots | cart-ROM DMA invalidates cached and recompiled code for the target range ([cart_rom.c:139](https://github.com/mupen64plus/mupen64plus-core/blob/eb403312affbf1e17ad3338367e9a998b2dc90a0/src/device/cart/cart_rom.c#L139)); CPU stores invalidate too ([r4300_core.c:358](https://github.com/mupen64plus/mupen64plus-core/blob/eb403312affbf1e17ad3338367e9a998b2dc90a0/src/device/r4300/r4300_core.c#L358)) | no-op (no instruction cache emulated, [mips_instructions.def:987](https://github.com/mupen64plus/mupen64plus-core/blob/eb403312affbf1e17ad3338367e9a998b2dc90a0/src/device/r4300/mips_instructions.def#L987)), so stale code cannot happen | none. The unknown-ROM defaults (CountPerOp 2, SiDmaDuration 0x900, no Transfer Pak; [rom.c:204-217](https://github.com/mupen64plus/mupen64plus-core/blob/eb403312affbf1e17ad3338367e9a998b2dc90a0/src/main/rom.c#L204)) are exactly what every harness run of this project used, because patched scratch ROMs are unknown too (E). The database entries of both games say CountPerOp 1, SiDmaDuration 8192, Transfer Pak; not needed for mini-games |
| **ares** | Expansion Pak on by default (`expansionPak = true`, desktop-ui/settings/settings.hpp:117) | by **game ID**: `NP3` gives 128 KB FlashRAM and a Transfer Pak ([mia/medium/nintendo-64.cpp:471](https://github.com/ares-emulator/ares/blob/99a40a48677075c4b6b120ef69c656fe48fbed98/mia/medium/nintendo-64.cpp#L471)), so the CRC does not matter | checksum of the IPL3 bytes ([nintendo-64.cpp:154-168](https://github.com/ares-emulator/ares/blob/99a40a48677075c4b6b120ef69c656fe48fbed98/mia/medium/nintendo-64.cpp#L154)) | PI DMA invalidates the JIT for the range ([pi/dma.cpp:23](https://github.com/ares-emulator/ares/blob/99a40a48677075c4b6b120ef69c656fe48fbed98/ares/n64/pi/dma.cpp#L23)) | **emulated**: the JIT checks the instruction cache at block entry ([cpu/recompiler.cpp:140-160](https://github.com/ares-emulator/ares/blob/99a40a48677075c4b6b120ef69c656fe48fbed98/ares/n64/cpu/recompiler.cpp#L140)). Stale I-cache lines execute old code, as on hardware, so the switcher's D-cache write-back and I-cache invalidate are required (they are in `switcher.c`) | none (keep the Expansion Pak on). ares is the accuracy test for the switcher |
| **gopher64** | 8 MB unless the per-game "disable expansion pak" is set ([device.rs:58](https://github.com/gopher64/gopher64/blob/c1175d49034bfdf2f8380a18a736dd3b5bc06d19/src/device.rs#L58)) | by **game ID**: `NP3` is in the FlashRAM list ([ui/storage.rs:157](https://github.com/gopher64/gopher64/blob/c1175d49034bfdf2f8380a18a736dd3b5bc06d19/src/ui/storage.rs#L157)) | SHA-256 of 0x40..0x1000 ([cart/rom.rs:155](https://github.com/gopher64/gopher64/blob/c1175d49034bfdf2f8380a18a736dd3b5bc06d19/src/device/cart/rom.rs#L155)) | interpreter, DMA writes RDRAM directly | **emulated** instruction cache ([cache.rs](https://github.com/gopher64/gopher64/blob/c1175d49034bfdf2f8380a18a736dd3b5bc06d19/src/device/cache.rs)), same requirement as ares | none |

ROM size: Project64 allocates the file size it reads; mupen64plus accepts up
to 4 GB (`CART_ROM_MAX_SIZE`); gopher64 masks cartridge addresses with
0x0FFFFFFF. The harness core read a 96 MB image correctly (harness.md).
Older mupen64plus releases wrap at 64 MB. None of this matters for the
release layout, which is exactly 64 MiB; it only matters for the 96 MB
development image.

## Header recommendation

| Field | Value | Why |
| --- | --- | --- |
| 0x00..0x0F | Stadium 2's | PI timing word, clock rate, entry field 0x80100400 (the 6103 IPL3 offsets it by 0x100000 and boots 0x80000400); leave as is |
| 0x10, 0x14 CRC1/CRC2 | **recomputed** over the hooked 0x1000..0x101000 (`builder.crc.write_checksum`) | the IPL3 checks them; a stale checksum hangs every emulator that runs the real IPL3 (mupen64plus, ares, gopher64 low-level boot) and real hardware |
| 0x20 name | `MINIGAME MASTER 64` (build.py `INTERNAL_NAME`) | shown in ROM lists; Project64 shows it for unknown ROMs |
| 0x3B..0x3E game code | **keep `NP3E`** | ares and gopher64 choose FlashRAM and the Transfer Pak from the 3-letter ID; Project64 and mupen64plus get FlashRAM from auto-detection anyway |
| 0x3F version | keep 0 | |
| 0x40..0x1000 IPL3 | unchanged | every emulator detects CIC-6103 from these bytes |

**Keep Stadium 2's CRC values?** No. They can only be kept by also keeping
0x1000..0x101000 byte-identical, and the switcher installer and the 4 MB /
boot hooks live there. (Forging the 6103 checksum with filler words is
possible in principle but not worth it.) What a database match would give:
Project64's Stadium 2 RDB entry sets RDRAM 8, 32-bit engine, block linking
off; mupen64plus's sets CountPerOp 1, SiDmaDuration 8192, Transfer Pak. None
of these is needed by mini-game mode, and the unknown-ROM defaults are what
the whole harness campaign ran on. A database match would also make the two
ROMs share a save file and per-game settings with real Stadium 2, which is
undesirable (Stadium 2's save carries the user's real progress).

The libdragon/EverDrive "ED" header extension (game code `?ED?`, save type in
0x3F) is understood by ares, gopher64 and mupen64plus, but it would replace
`NP3E` and buys nothing here.

## Risks and things not checked

- Not run on any emulator other than the harness core. The two emulators
  with an emulated instruction cache (ares, gopher64) are the ones that
  will expose a missing cache maintenance step in the switcher or a
  payload; test the switcher there first.
- Project64 runs the unknown ROM with the "32-bit engine" off (default for
  unknown ROMs) and Stadium 1's RDB value "Delay SI=8192" not applied. Both
  are speed or timing differences; not tested.
- Project64 with a user who set "Unknown RDRAM Size" to 4 MB, mupen64plus
  with `DisableExtraMem`, RetroArch with "Disable Expansion Pak": the
  switcher needs the upper 4 MB. The switcher (or the S2 bootstrap) should
  check `osMemSize` and show a message rather than crash.
- ParaLLEl N64 and simple64 were not read.
