# Sound around engine switches

Scope: how both engines play music and sound effects, what went wrong with
sound in Who's the best? when a Stadium 2 game runs as a guest, what was
changed, and how sound is measured in the harness. Investigated 2026-12-12
after a report from Project64 3.0.1 (sound on): during Rampage Rollout as a
guest the music played but Donphan's hit sounds did not; right before Stadium
1's "COM WINS" banner about 0.2 s of a wrong song played, then silence.

Tags as in `stadium2.md`: **E** = measured in the harness (mupen64plus core,
the audio capture plugin and exec breakpoints, `tools/audio_trace.py`);
**R** = read from the ROM by disassembly; **S** = static inference, not
exercised; **N** = not checked. Nothing here was run on Project64.

## Tools

`tools/emu-patches/audio_capture.c` (an audio plugin that writes what the
audio interface plays to a WAV, with per-frame RMS and peak) and
`tools/audio_trace.py` (breakpoints on both engines' sound entry points,
per-frame call log, cartridge reads per audio bank). Use:
`python3 tools/e2e_tests.py ... --audio TEST`. Details and limits are in
`harness.md`, section "Sound". The per-frame RMS is in 16-bit sample units
(full scale 32767); in these runs music plays at 1,500 to 5,000, and a
fade's echo below about 30 is inaudible next to it.

## Stadium 2 audio (R, E)

An Ocarina-of-Time-style driver: sequence, font and sample-bank tables at
boot-segment offsets 0x86960 / 0x86F30 / 0x87020, sequence-to-font map at
0x878C0, data from ROM 0x4AD450.

| Address | What | Tag |
|---|---|---|
| 0x800186B8 | queue an audio command (a0 = command, a1 = pointer to its argument); wrappers 0x80018704 (f32), 0x80018728 (s32) | R, E |
| 0x800187AC | hand the queued commands to the audio thread (`osSendMesg`, no block); a frame of the game calls it once | R, E |
| 0x80021ED8 | background music by music id (a0); sequence = table[id] + 39. 0x48 = seq 111 menu, 0x37 = seq 94 winner's fanfare, 0x50 = seq 119 after-banner music | R, E |
| 0x80027BD4 | sound-effect request (a0 = id); every play-sound wrapper ends here | R, E |
| 0x80027EE0 | play-sound wrapper; special ids 0xFFF start the effect sequence, 0xFFE stop it (fade 20), 0xFFD both | R, E |
| 0x800226C0, 0x80025294 | other music entry points; never reached in any run here | R |

Commands seen: 0x82PPSS00 start sequence SS on player PP, 0x83PP0000 stop
player PP (argument = fade frames), 0x41PP0000 player volume, 0x06PPCCII
channel I/O (how effects reach player 2), 0x10 per-channel pointer, 0xE4
callback, 0xF9 audio heap reset (spec 6 in the mini-game mode).

Sequence players: 0 background music, 1 sequence 0, 2 sound effects
(sequence 6 at boot, sequence 9 in the mini-game mode), 3 sequence 3.

How the mini-game mode starts its sound (E, free play): the state-10 handler
resets the audio heap to spec 6 and starts sequence 0 on player 1 and
sequence 3 on player 3; **the menu fragment (module 0x87E, entry
0x87E01424) then calls 0x80027EE0 with 0xFFF at 0x87E01450**, which starts
sequence 9 on player 2, sets its volume, the 16 channel pointers and the
callback 0x800275E8 (ra of the start in the trace: 0x80168BB8, menu module).

Result banner (shared mini-game library module 0x87F, stored uncompressed at
ROM 0x322C70, result function at +0xA098): fanfare (music 0x37) when the
result is captured; music 0x50 (sequence 119) either 120 frames later
(+0xA530) or when A dismisses the banner (+0xA598). The launcher's exit then
queues a stop for every player (fade 6; player 2 also fade 20).

## Stadium 1 audio (pret/pokestadium names; E)

| Address | What |
|---|---|
| 0x80048B90 | game sound effect (a0 = id) |
| 0x8004B1CC | game song (a0 = id): 0x16 player/select screen, 0x0A Magikarp, 0x1A Kids Club results ("COM WINS"), 0x2C champion ceremony |
| 0x8004B9C4 | music fade-out (a0 = frames) |
| 0x80038F30 / 0x80039A7C / 0x80039024 | MusLoadSong / MusLoadSongWithFade / MusStartSoundEffect |
| 0x80039940 | MusStopAllSongs: every song channel released (2 frames) |

The audio threads run below the game thread's priority (15 and 17 against
20). A busy-wait in the game thread starves them: nothing it asks the audio
library for happens until the thread blocks.

Native Stadium 1 game in Who's the best? (E, `wtb_match --picks s1:0`): song
0x16 → fade 60 at the instruction screen → 0x0A → fade 10 → about 76 frames
later 0x1A (results) → 0x2C (champion).

## Bug 1: no sound effects in a guest Stadium 2 game (fixed)

**Cause (E, high).** The guest goes from the Stadium 2 cold boot straight
into the launcher and never opens the mini-game menu, so the 0xFFF call above
never happens. Player 2 has no sequence; effect requests are made (the same
ids as natively) but have nowhere to play. Not the reclaimed audio banks (see
below), not missing menu-side loading.

Evidence, Rampage Rollout (game 6):

| Run | sequence 9 on player 2 | mean RMS over the game |
|---|---|---|
| native `free --s2 1` | started at the menu (frame 168) | 2536 |
| guest, before the fix (`wtb_match --picks s2:6 --target 1`) | never: after the spec-6 reset only players 1 and 3 start | 1931 |
| guest, after the fix | started at the guest's launch | 2556 |

**Fix.** `s2_launcher_hook` (guest role) calls the engine's play-sound
wrapper with 0xFFF before the launcher, the same call the menu makes
(`payload/src/s2/s2_main.c`). No ROM word changes.

## Bug 2: wrong song before "COM WINS" (fixed)

Two stray pieces of music, both measured (E) on the unfixed build in the
guest Rampage Rollout run (frame numbers of that run):

1. **Stadium 2's after-banner music.** The banner's timer started sequence
   119 at 8430; the launcher returned at 8453, and the switcher stopped the
   audio interface mid-song at 8456 (26 frames, about 0.43 s heard; the
   emulator's frame pacing differs from Project64's). Then silence for the
   switch (38 frames).
2. **Stadium 1's own select-screen music.** Stadium 1 was parked with song
   0x16 still playing (a native Stadium 1 game fades it at its instruction
   screen; the guest call did not). On resume it went on for 18 frames
   (RMS about 2000, frames 8495 to 8512) before the results' song 0x1A.

The results' song is the same as natively (0x1A); the jingle mapping is not
involved.

**Fixes.**

- `tables/s2_audio_hooks.json`: both `jal 0x80021ED8` with music 0x50 in the
  result banner go through payload slot +0x80 (`s2_guest_bgm`,
  `payload/src/s2/entry.S`), which skips the call in the guest role and makes
  it otherwise. Native free play is unchanged (verified on the final build,
  see Tests).
- After the launcher returns (guest role): hand the queued stop commands to
  the audio thread (0x800187AC; without it they wait for a frame that never
  comes and the fanfare is cut at full level), then sleep 10 fields.
- Before a Stadium 2 guest call (`s1_play_s2_game`): fade the music (6
  frames), sleep 10 fields, `MusStopAllSongs`, sleep 24 fields. Sleeps are
  `osSetTimer` + `osRecvMesg` (`payload/include/os_sleep.h`), so the audio
  threads run; a busy-wait (tried first) changed nothing.

After the fixes, same test (E, `batch6`): before the park the music fades
from RMS 1411 to 30 over 30 frames, then the switch; after the guest's
fade-out RMS falls from 94 to 8 in 11 frames; after the resume a tail of
24 → 1 for 16 frames (the parked echo), then 0x1A. No sequence 119 starts.
The time added to each guest call is 34 fields (0.57 s, the music fading
out) on the way in and 10 fields (0.17 s) on the way out.

## Hypotheses that did not hold

- **Reclaimed audio banks (E, high).** Every Stadium 2 cartridge read was
  classified by audio unit against the build's manifest. In free play of all
  12 Stadium 2 games and in the guest runs, no read landed on Stadium 1 data
  or on an unused reclaimed span (0 in every run). Effects use sample bank 12
  and font 12 (guest Rampage Rollout: 2742 bank-12 reads after the fix). The
  builder's own art inside reclaimed bank 6 is read as art, as intended.
- **Wrong end-of-game jingle id (E).** Stadium 1 plays 0x1A in both cases.

## Measured, not changed

- **Stadium 2 host, Stadium 1 guest (E, `free --s1 0`).** The menu's music
  (sequence 111) is cut from RMS about 1,600 to 0 at the park, the Stadium 1
  game plays its own songs, and after the return the menu's music continues
  from where it stopped. No wrong song; the hard cut may click. Natively the
  menu's music fades on the instruction screen and the menu starts it again
  (music 0x48) after the game. After the guest game no restart was seen in
  the 170 frames the test ran on, so a fade before the call might leave the
  menu silent; not changed until that is established (S).
- **Project64 (N).** Its audio-interface handler was read (fixed-audio
  timers, `DacrateChanged` on every AI_DACRATE write) but it could not be run
  here. Whether the "then silence" in the report was only the switch gap or
  Stadium 1's sound staying off after the resume on Project64 is not known.
  In the harness Stadium 1's sound comes back at once after every resume.

## Tests (2026-12-12, final code)

All with `--audio`, mupen64plus harness, at most two emulators at a time.

| Build | Test | Result |
|---|---|---|
| debug-trigger | `wtb_match --picks s2:N --target 1`, N = 0..11 | **(E)** 12 PASS. Every guest: sequence 9 on player 2 at its launch (frame 2253 or 2255), 227 to 5264 effect requests, no music 0x50; RMS at the park 30 (faded), at the guest's return 6 to 22, after the resume at most 24 before song 0x1A; 0 Stadium 2 reads on Stadium 1 data or unused reclaimed space |
| release | `boot` | **(E)** PASS |
| release | `free --level 1 --s2 1` (Rampage Rollout, native) | **(E)** PASS; music 0x50 after the banner as before (through the new hook) |
| release | `free --level 1 --s1 0,3` | **(E)** PASS |
| release | `champion --level 1 --rounds 6 --seed 7` | **(E)** PASS (6 rounds) |
| release | `wtb_match --level 1 --target 3 --seed 11` | **(E)** PASS: 9 games, 3 Stadium 2 guests (games 1, 0, 10, one picked by hand); at each switch the same RMS figures as above |
| release, before the result-banner hooks | `free --s2 k` for all 12 games | **(E)** 12 PASS, 0 reads on Stadium 1 data or unused reclaimed space |
