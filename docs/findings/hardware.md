# Real console (N64 hardware) readiness

Question: what in the combined ROM could work on emulators but fail on a
console, in practice on a flash cart such as SummerCart64 or EverDrive 64?

Markers as elsewhere: **(E-ares)** run on ares with its CPU instruction and
data caches modelled and the RDP drawn by parallel-RDP (software Vulkan,
llvmpipe), **(S)** read from code or ROM only, **(N)** not done. Nothing here
was run on a console; ares is the closest stand-in available.

## How ares was used

`tools/build_ares.sh` builds the headless `aresh`. ares models both CPU
caches: dirty data-cache lines reach RDRAM only on write-back, and a RESET
drops them, as on the console (`ares/n64/cpu/dcache.cpp`). By default the
harness runs without Vulkan, so the RDP draws nothing. With Mesa's software
Vulkan driver installed (`apt install mesa-vulkan-drivers`) and
`ares::Nintendo64::option("Enable GPU acceleration", "true")` set before the
system is loaded, parallel-RDP renders frames that `shot` can save. Graphics
problems that come from the CPU and the RCP seeing different memory (a
texture or display list not written back) then show up in pictures, not
only in RAM. `ares::Nintendo64::option("Expansion Pak", "false")` gives a
4 MB console.

## Checked

| Item | Result |
|---|---|
| Header, size, boot code | **(S)** 64 MiB, PI word 0x80371240, CIC-6103 IPL3 bytes unchanged, CRC1/CRC2 recomputed independently over 0x1000..0x101000 and equal to the header, game code `NP3E` kept |
| Save chip on flash carts | **(S)** The SummerCart64 menu (N64FlashcartMenu `rom_info.c`) picks the save type from the game code: `NP3` gives 1 Mbit FlashRAM. Stadium 1 as a guest never writes the save chip (switcher.md, Saves) |
| Cache maintenance in the switcher | **(S)** D-cache written back and invalidated before each cartridge read into RAM, both caches flushed before an engine starts, parked RAM copied by the CPU then written back; I-cache hit-invalidated over every range the CPU rewrote |
| Cache maintenance in the payloads | **(S)** Every code patch is followed by `osWritebackDCache` + `osInvalICache`; cartridge reads that the CPU then reads go through KSEG1 or are preceded by `osInvalDCache`; data the RSP reads (the results screen's lights) is constant data loaded by DMA |
| PI DMA alignment | **(S)** All RAM targets are 8-byte aligned and all lengths even |
| Stadium 1 guest round trip | **(E-ares)** Magikarp's Splash and Thundering Dynamo (recompiler) and Rock Harden (interpreter, Very Hard): menu, select screen, Stadium 1 game, results, back to the select screen. Pictures correct throughout |
| RESET on the menu and in a guest game | **(E-ares)** PASS |
| 4 MB console | **(E-ares)** "Expansion Pak required" screen at power-on and again after RESET |

## Fixed

**RESET during an engine boot showed "Expansion Pak required" on a console
with the Pak.** The switcher tells each engine it has 4 MB while it starts,
until its payload writes the real size back (about 32 frames per switch). A
RESET keeps RAM, and the boot code does not measure memory again, so the
installer read 4 MB and showed the no-Pak screen until power-off.
**(E-ares)** reproduced by pressing RESET on the first frame the switcher had
written 4 MB. The no-Pak screen now checks for the control block first and
restarts the boot when it is there (switcher.md, "Without an Expansion
Pak"). **(E-ares)** the same forced RESET now returns to the mini-game menu.

## Not checked, and why

- **Real console timing (N).** ares is close but not cycle-exact for the RCP.
  Waits in the switcher are bounded and flagged in the switcher state, so a
  slow device shows up as a flag rather than a hang.
- **EverDrive 64 save type (N).** Its menu chooses the save type from its own
  database; if it does not pick FlashRAM, set "FlashRAM 1 Mbit" for the ROM
  in the menu.
- **64drive (N).** Its FlashRAM mode for Stadium 2 differs between hardware
  revisions; not looked into.
- **Controller Pak, Rumble Pak, Transfer Pak (N).** Not used by the mini-games.
