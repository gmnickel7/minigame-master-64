# Emulator test harness

`tools/harness.py` drives a headless mupen64plus core from Python. It needs no
GPU and no display. It was verified against both original ROMs on 2026-12-11.

## Build

```
sudo apt-get install build-essential git nasm pkg-config libsdl2-dev libpng-dev \
     zlib1g-dev libfreetype-dev binutils-dev libiberty-dev
tools/build_emu.sh            # builds into ./emu (ignored by git)
tools/build_emu.sh /some/dir  # or anywhere else; pass emu_dir= or set M64P_EMU_DIR
```

The script clones and builds:

| Piece | Source | Change |
| --- | --- | --- |
| CPU core with debugger | mupen64plus-core, commit `eb40331`, `DEBUGGER=1 OSD=0 VULKAN=0` | `emu-patches/core-dma-callback.patch` adds `DebugSetDmaCallback` |
| RSP | mupen64plus-rsp-cxd4 (low-level) | none |
| Video | angrylion-rdp-plus core, software renderer | `emu-patches/vdac_headless.c` replaces the OpenGL output with an in-memory frame |
| Fast video | `emu-patches/video_null.c` | draws nothing, completes RDP lists and raises the DP interrupt |
| Input | `emu-patches/input_harness.c` | four pads, state set from Python |

Audio uses the core's built-in dummy output. There is no audio capture yet.

## Use

```python
import sys; sys.path.insert(0, "tools")
from harness import Emulator, A, B, START, D_UP, stick

with Emulator("roms/s2.z64", emu_dir="emu") as emu:      # video=False for speed
    emu.run_frames(900)
    emu.press(START, after=150)            # port 0; hold 4 frames, then wait
    emu.set_keys(1, A | stick(40, 0))      # port 1, held until changed
    emu.screenshot("shot.png")
    emu.read32(0x80000318); emu.write32(0x80300000, 0x12345678)
    emu.read(0x80000400, 0x100)            # bytes in N64 order
    emu.reg("a0"); emu.set_reg("v0", 1); emu.pc
    emu.add_exec_breakpoint(0x80003348, lambda e, pc: e.set_reg("v0", 0x400000))
    emu.add_mem_breakpoint(0xA460000C, 4, write=True,
                           callback=lambda e, pc, addr, rw: True)   # True = stop
    reason = emu.cont(max_frames=600)      # 'frames' or ('breakpoint', pc, addr)
    emu.save_state("menu.st"); emu.load_state("menu.st")
    emu.write_dma_log("dma.tsv")           # frame, cart, ram, len, pc, ra, sp
```

Command line: `python3 tools/harness.py rom.z64 --frames 1200 --shot-every 300
--out dir --dma-log [--no-video] [--rdram-mb 4]`.

Other options: `pause_at_start=True` returns before the first CPU instruction so
breakpoints can catch boot code; `rdram_mb=4` removes the Expansion Pak;
`controllers=(1,1,0,0)` unplugs pads; `save_dir=` keeps the cartridge save
between runs (default is a fresh blank save every run); `emu.dma_hook` and
`emu.frame_hook` are per-event Python callbacks.

One `Emulator` per process. Start a new process for each run.

## Measured

| Fact | Value |
| --- | --- |
| Speed with software video | 55 to 120 frames/s on 4 shared cores (1x to 2x real time) |
| Speed with null video | 350 to 530 frames/s |
| Savestate round trip | Load is deterministic, and RAM after load matches the uninterrupted run frame for frame (Stadium 1, 8 frames compared) |
| Null video vs software video | Same DMA count over 1,200 frames of Stadium 2 (1,580) |
| RDRAM for a ROM not in the core's database | 8 MB (`DisableExtraMem` default 0) |
| Save type for a ROM not in the database | Core falls back to "4K EEPROM" but still serves FlashRAM: it switches to FlashRAM on the first FlashRAM command (`cart.c`, `use_flashram`) |
| ROM larger than 64 MB | Works in this core revision (`CART_ROM_MAX_SIZE` is 4 GB). A 96 MB image booted; direct reads at 0x4000000+ and a DMA from 0x4120A10 returned the right bytes. No patch needed. Older releases wrap at 64 MB |
| Database match | By MD5, then by header CRC1/CRC2. The header name is not used. A combined ROM with a new CRC is "unknown" |

### Game facts found while testing

- **Stadium 2 uses the Expansion Pak.** Its title screen prints "N64 Expansion
  Pak Found", and with 8 MB it DMAs into 0x8068xxxx-0x807Fxxxx from frame 20
  (330 DMAs above 4 MB in the first 1,350 frames). It does not read `osMemSize` at
  0x80000318. It calls the libultra memory probe at 0x8007A160 from
  `jal` at 0x80003340 (ROM 0x3F40). Forcing the return value to 0x400000 at
  0x80003348 removed every game access above 4 MB through boot, title, main
  menu and map, and the title no longer shows the Expansion Pak line. Writing
  0x80000318 alone does nothing.
- Stadium 2 also runs on a real 4 MB configuration (`rdram_mb=4`).
- Stadium 1 touched nothing above 4 MB in its first 600 frames with 8 MB fitted.
- Both games read FlashRAM in many small DMAs at boot (254 in Stadium 1's first
  30 frames). The DMA log only records cartridge ROM transfers.

### Input paths to the mini-game menus (from power-on, port 0)

- Stadium 1: wait 700, START, wait 120, START, wait 120, A (main menu), A (map),
  RIGHT, DOWN, LEFT (Kids Club), A. Lands on "Pick a game / Who's the best?".
- Stadium 2: wait 900, START, wait 150, START, wait 150, A (main menu), A (map),
  UP (Mini-Games), A. Lands on the four-button mini-game menu.

`press()` defaults (hold 4 to 5 frames, wait 25 to 250 after) were enough.

## Limits

- Exec breakpoints do not fire on an instruction in a branch delay slot in the
  pure interpreter, and are unreliable there in the cached interpreter. Put
  them on the branch or the function entry.
- Memory breakpoints are word-granular and matched on physical addresses (the
  harness converts). The reported pc is approximate (the accessing instruction
  or the one after).
- The DMA log's pc/ra/sp are taken when the PI length register is written. In
  both games that happens inside libultra's raw DMA routine on the PI manager
  thread, so pc and ra are the same for every entry (Stadium 1 pc 0x8005EBF0,
  Stadium 2 pc 0x8007D280). To attribute a read to its requester, put an exec
  breakpoint on the game's own DMA entry point and read `ra` there.
- At a `pause_at_start` stop the CPU registers are not valid yet (`emu.pc`
  crashes). Only add breakpoints there, then run.
- `write()` invalidates the cached interpreter for the touched pages, so
  patching code in RAM works in emumode 0 and 1. Not tested with the dynarec
  (emumode 2), where breakpoints are unavailable anyway.
- Savestates are mupen64plus format and only load in this core build.
- Software video output is 640 wide; 240-line modes are line-doubled in PNGs.
- No audio capture. No Transfer Pak emulation in the input plugin.
- Timing is emulator timing with `RandomizeInterrupt` off, so runs are
  repeatable but not cycle-accurate. Use ares for accuracy checks.
