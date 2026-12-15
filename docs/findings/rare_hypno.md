# Rare Hypno in Snore War, and the select-screen override

Markers: **(E)** seen in the emulator (mupen64plus + angrylion) on a ROM
`build.py` makes; **(S)** static only (code reading, decomp, unit tests).
Nothing here has run on a console.

Code: `payload/src/s1/s1_rare.c`, `payload/src/s2/s2_rare.c`,
`builder/rare.py`; tables `tables/s1_hooks.json` (the eight `s1_snore_*`
hooks), `tables/s2_rare_hooks.json`; tests `tests/test_rare.py`. The Jynx and
Scizor work shares `s2_rare.c` and has its own notes.

## What the player sees

- In Snore War each of the four seats (players and COM alike) is Hypno
  instead of Drowzee one time in twenty, decided when the game is picked.
  Only the model and its animations differ: the rules, the pendulum, the
  timing and the COM play are untouched. **(E)**
- On the Stadium 2 select screen, with the cursor on **Furret's Frolic**,
  player 1 presses **R, L, Z** and then one C button: C-Up, C-Right, C-Down
  or C-Left makes player 1, 2, 3 or 4 Hypno in the next Snore War round.
  "HYPNO ENABLED 2P" shows in small red text for two and a half seconds and
  Hypno's cry plays. **(E)**
- The same code on Eager Eevee asks for Jynx, and on Gutsy Golbat for Scizor
  (their games are handled by their own code).
- An override lasts one round. One that was entered but not used is forgotten
  when the select screen next comes up. **(E)**

## Snore War (Stadium 1 module 0x864, ROM 0x134680)

| Fact | How known |
| --- | --- |
| The set-up loads model 0xC4 (Drowzee, mini-game model) once and binds its tree to four player objects (module + 0x4778 + seat * 0x278 + 0x28) | S, E |
| Seven body and seven face animations are used: 0-4 awake to drowsy, 5 asleep (loops from frame 0x18), 6 winner (loops from 0x77). They are looks only; the rules never read them | S, E |
| The "Z" bubble is drawn at the model's mark 0 | E |
| Passing a model id below 0x98 to the object set-up switches on battle-only code, so the id stays 0xC4 and only the tree pointer changes | S, E |
| A module's link addresses are not its run-time addresses: the payload reaches the seats through the fragment table (index 0x54) | E |

Stadium 1's battle models carry their animations inside the model file
(Stadium 2's do not). Hypno is member 96 of the model archive (ROM
0x1057250-0x1076B60, 129,296 bytes packed, 221 KB unpacked, 10 body and 11
face animations). That span was not among the carried Stadium 1 data; it is
added to `tables/s1_extents.json`, and `builder/rare.py` refuses to build if
the user's ROM does not hold the model the payload expects.

### How Hypno is fitted

- **Animations:** Hypno's table is rewritten once in RAM so that Snore War's
  seven numbers name animations Hypno has: idle sway for awake and mildly
  drowsy, its droop for very drowsy, its faint for asleep and for the
  winner's nap. The faint stops on its last frame, so the game's "jump back
  to frame n" is skipped for Hypno seats; the bubble's frame test still
  passes. **(E)**
- **Staying in the seat:** the faint moves the hips 280 units backwards (off
  the screen from the front seats). Those two channels are pinned to their
  first value, in RAM, once. **(E)**
- **Size:** drawn at 0.8, which puts the head where Drowzee's is; the player
  badges and the pendulum stay in front. **(E)**
- **Z bubble:** Hypno's head mark (id 11) is copied over mark 0 each frame.
  **(E)**
- **Memory:** one Hypno model is shared by every Hypno seat; with it loaded
  the main pool still has about 1 MB free. **(E)**
- **The roll** hashes the CPU counter, not the game's random numbers, so a
  round plays out exactly as it would have. 5.0 % per seat over 400,000
  simulated values. **(S)**

## The override (Stadium 2 menu fragment, module 0x87E)

| Fact | How known |
| --- | --- |
| The menu's draw function ends each frame with `jal 0x80008648` at fragment + 0xBC4 (hook `rare_menu_frame`) | S, E |
| The fragment's exit calls `0x8004C398` at + 0x1588 (hook `rare_menu_exit`) | S, E |
| Screen number at menu state + 0x24 (4 = select); select cursor at + 0x734 + 8 | E |
| Controllers: 0x28 bytes each from 0x800CE060; buttons down at + 6, new presses at + 8 | S, E |
| The quiz's cry player: set up with a 0x8400-byte buffer (0x80025F84, then 0x800251F8(0)), play by national number (0x80026068), taken down with 0x8002602C and 0x800251F8(1); flag at 0x80090B8C | S, E |

- **Order, not timing:** the payload makes its own "new press" bits from the
  buttons-down word. A step counts when the new press is exactly the next
  button; any other new press starts over (a new R starts at step one).
  Buttons may be held and may overlap. **(E)**: held and overlapping, 20
  frames per press, six wrong orders, player 2's pad, another game.
- **Text:** a 5 x 7 font drawn for this project, sent as RDP fill rectangles
  after the frame's own drawing. **(E)**
- **Cry:** the buffer is the rare-Pokemon arena (free while the menu is up)
  and the player is taken down when the menu fragment exits, before a game
  loads. Recorded sound shows the cry and the menu music continuing
  unchanged. **(E)**
- The forced seats travel to Stadium 1 in `cb->character[]` (97 = Hypno) and
  are cleared there when read.

## Known limits

- Asleep, Hypno holds the last frame of its faint (no breathing loop).
- Awake and mildly drowsy look the same apart from the eyes.
- Stadium 1 games return straight to the select screen, so there is no "Play
  again" to carry Hypno over; a replay without a new pick would keep the
  seats.
- Not checked: Who's the best? with Hypno forced (the roll path is the same
  code), Project64, console.
