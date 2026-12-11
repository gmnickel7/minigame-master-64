# Builder: confirmed format facts

Everything here was checked against the three ROMs named in the README
(Stadium 1 v1.0, Stadium 1 v1.2, Stadium 2 USA) by the tests in `tests/`.
Run them with `STADIUM_ROM_DIR=<folder with your ROMs> python -m unittest`.

## ROM container

- Byte order is decided from the first four bytes only: `80 37 12 40` z64,
  `37 80 40 12` v64, `40 12 37 80` n64. The Stadium 2 dump supplied for this
  project has an `.n64` extension but is v64 data.
- Header fields used: CRC1 at 0x10, CRC2 at 0x14, internal name at 0x20
  (20 bytes, space padded), game code at 0x3B (4 bytes), revision at 0x3F.
- All three ROMs: entry point field 0x80100400, boot code 0x40..0x1000
  byte-identical between the three.

## Header checksum (CIC-6103)

- Covers ROM 0x1000..0x101000, seed 0xA3886759.
- Final step: `CRC1 = (t6 ^ t4) + t3`, `CRC2 = (t5 ^ t2) + t1`.
- Inner comparison: `if t2 < d: t2 ^= t6 ^ d  else: t2 ^= rol(d, d & 31)`.
  The equal case goes with "greater". The routine in most public tools tests
  `t2 > d` instead and sends the equal case the other way.
- Confirmed: the routine in `builder/crc.py` reproduces the header of all
  three ROMs. The common variant gives CRC2 `9B8E6E56` for Stadium 1 v1.2
  (correct: `9B84A09B`) and is right for the other two, which never hit the
  equal case.

## Engine entry

Both engines' entry stubs at 0x80000400 do exactly three things: zero `.bss`,
set the stack pointer, jump to the C entry. They read no register left by the
boot code.

| | Stadium 1 v1.0 | Stadium 2 |
| --- | --- | --- |
| `.bss` start | 0x8007ED80 | 0x800A7E80 |
| `.bss` size | 0x85E30 | 0x8C5F0 |
| initial stack | 0x8007F180 | 0x800A8280 |
| C entry | 0x80000530 | 0x80001530 |

So code plus initialised data of each boot segment is well under the 1 MiB
that the console's boot code loads from ROM 0x1000, and the switcher loads the
same 1 MiB. The boot parameters libultra reads live in low memory
(0x80000300..0x8000031F), which the entry stub does not clear; the switcher
sets the RAM size word at 0x80000318 to 4 MiB and the reset type at
0x8000030C to "cold".

## FRAGMENT modules

- Header is 0x20 bytes: `j entry; nop`, `"FRAGMENT"`, header size (0x20),
  relocation table offset, size in ROM, size in RAM.
- Uncompressed, well-formed modules found by scanning: 78 in Stadium 1 v1.0,
  78 in v1.2, 89 in Stadium 2. The string `FRAGMENT` also occurs at unaligned
  offsets inside compressed streams (375 raw hits in Stadium 1, 762 in
  Stadium 2); those are not modules.
- Link address `0x8XY00000`: the engine's table index is `0xXY - 0x10`.
  This project calls `0x8XY` the module tag (0x860 is the first mini-game in
  both games). Tags are unique within each ROM.
- The entry jump is not always to +0x20: Stadium 2's first module enters at
  +0x3918.
- Relocation table: count, then words `type << 24 | offset`; only types 2
  (R_MIPS_32), 4 (R_MIPS_26), 5 (HI16), 6 (LO16) occur in any module of the
  three ROMs. LO16 immediates are signed and pair with the last HI16 that
  wrote the LO16's base register. Addresses outside 0x81000000..0x8FFFFFFF
  are not rewritten, so engine calls stay absolute.
- `builder/fragment.py` relocates every module of all three ROMs; relocating
  to the link address reproduces the ROM bytes.

## Yay0 and PERS-SZP

- Yay0: `"Yay0"`, decompressed size, link table offset, byte stream offset,
  then 32-bit flag words (MSB first). Flag 1 = literal. Flag 0 = 16-bit link
  `NDDD`: distance `DDD + 1`, length `N + 2`, or `next byte + 18` when N = 0
  (maximum 273).
- PERS-SZP: `"PERS-SZP"`, header size (0x18 in every archive sampled), two
  equal size words (the decompressed size), a zero word, then a Yay0 block.
- Counts by raw magic scan: Stadium 1 v1.0 has 410 PERS-SZP and 1,044 Yay0
  magics; Stadium 2 has 1,418 and 1,626.
- `builder/yay0.py` encodes deterministically. On sampled real archives its
  output is within a fraction of a percent of the original compressor's size
  (for example 9,797 bytes against 9,793). It does not reproduce the original
  bytes and does not need to: existing archives are copied verbatim.

## Stadium 2 trailing padding

ROM 0x3FEDFD0..0x4000000 of Stadium 2 (73,776 bytes) is all 0xFF. The dev
build stores the switcher at 0x3FF0000 inside it.

## Payload toolchain

- `mips-linux-gnu-gcc` (Ubuntu package `gcc-mips-linux-gnu`, GCC 12.4) accepts
  `-EB -march=vr4300 -mabi=32 -mfp32 -mno-abicalls -fno-pic -G0 -ffreestanding`
  and produces position-dependent o32 code that links at a fixed address with
  a plain linker script. No libgcc is linked, so payload code must avoid
  64-bit division and similar helpers.
- Compiled payload blobs are not committed. They contain only this project's
  code, so shipping prebuilt copies in a release is possible later; for now
  `build.py` runs `make -C payload` itself and needs the cross compiler.
  The output ROM hash therefore depends on the compiler version as well as on
  the inputs. `build.py` prints the payload hash so builds can be compared.

## Not verified

- The switcher's cold-boot path (`payload/src/switcher.c`) compiles and links
  but has never run: nothing calls it yet, because no hook copies it into
  RAM. Its hardware sequence is written from documentation and needs to be
  proven in an emulator.
- The values the switcher puts in s3..s7 before jumping mimic the boot code,
  but neither entry stub reads them, so they are untested by design.
