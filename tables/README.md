# tables/

Address tables for the supported ROMs. Offsets, sizes and names only; no
bytes from either game except the few instruction words a hook expects to
find, which are there so the builder can refuse to patch anything else.

## Hook tables (`*hooks*.json`)

`build.py` applies every file here whose name contains `hooks` and whose
`"rom"` key matches an input (`s1_v10`, `s2`). Format:

```json
{
  "rom": "s1_v10",
  "segments": {
    "boot": {"vaddr": "0x80000400", "rom": "0x1000", "size": "0x100000"}
  },
  "hooks": [
    {
      "name": "unique_name",
      "what": "what the patch does, in one line",
      "confirmed": "how the site was confirmed (breakpoint, trace, decomp)",
      "vaddr": "0x80001234", "segment": "boot",
      "expect":  ["0x0C000A1B", "0x00000000"],
      "replace": ["jal some_symbol", "nop"]
    }
  ]
}
```

- Give either `vaddr` (+ `segment`, default `boot`) or `rom_offset` (an
  offset in the *source* ROM; the builder translates it to the output).
- `expect` and `replace` have the same length. `replace` entries are a hex
  word, `nop`, `keep`, `j TARGET` or `jal TARGET`; TARGET is a hex address or
  a symbol from a payload's `.sym` file. The builder also defines
  `SWITCHER_ROM`, `SWITCHER_SIZE` and `DEV_S1_BASE`.
- `"enabled": false` keeps an entry in the table without applying it.
- If any enabled hook's `expect` words are not found, nothing is written.
- Two tables may list the same hook (same place, same `expect`, same
  `replace`); it is applied once. Any other overlap between hooks stops the
  build.

Current hook tables: `s1_hooks.json` (Stadium 1: cartridge reads, save stubs,
state loop, launcher), `s2_switcher_hooks.json` (Stadium 2: switcher install
at the entry stub, heap pinned to 4 MB).

`debug_trigger_s2.json` has the same format but is applied only by
`build.py --debug-trigger`: a test command channel for the emulator tests in
`tools/switcher_tests.py`. Not for release builds.

## Switcher configuration (`switcher_config.json`)

Where the resident image and the Stadium 1 extent table go in the output ROM,
and one record per engine for the switcher: entry point, the address range of
the engine's read-only code (not parked, reloaded from ROM on resume) and the
audio rate registers to restore. See `docs/findings/switcher.md`.

## Symbol files (`*.ld`)

Lines of `name = 0x80001234;`. The same file is read by the builder
(`builder.hooks.load_symbols`) and passed to the linker when building
engine-side payloads (`make -C payload engine NAME=... BASE=... SYMS=...`).
