# Quiz for All: question file and the Gen 1 bank

Stadium 2 (USA) quiz module 0x8AB (ROM 0x225180-0x23C2E0, linked at
0x8AB00000; UI library 0x8AC). The launcher starts it in case 254
(0x800729E4); QuizInfo at 0x8012B3E8 holds the mode (+0, u16; 4 = Quiz for
All) and the difficulty (+2, 1..3).

## Question file

A HAL archive at ROM 0x47D310-0x48B920, read whole by
`func_8000484C(0x47D310, 0x48B920, 1, 1)` at module +0x56B8 (ROM 0x22A838).
The member count, 598, is hard-coded at 0x8AB056E8.

- Header: four big-endian words `0, 0, total size, member count`, then one
  16-byte record per member: offset from the archive start, size, 0, 0.
  Members are padded to 16 bytes with 0xFF.
- Members 0-329 are lists of `(text bank, string id)` u16 pairs, ended by
  `FFFF FFFF`.
- Members 330-597 are templates 0-267. The pools are hard-coded (0x8AB02BA8,
  0x8AB02C20): Earl 0-83, lecture 84-125, Easy 126-148 (23), Normal 149-195
  (47), Hard 196-267 (72). Quiz for All only draws from Easy, Normal and Hard.

A template is a run of u16 words: an opcode (0x8000 or above) and its
arguments, ended by `FFFF`.

| Op | Arguments | Meaning |
| --- | --- | --- |
| 8000 | bank, id | question text |
| 8001 | code, list | placeholder `#<code>` in the text and the key list |
| 800E | list | keys shown as a colour picture (80x80, routine 0x80042FBC) |
| 8010 | list | keys shown as a silhouette |
| 800F | list | keys played as a cry |
| 8003 | list | right answer per key (parallel to the keys; one entry if no keys) |
| 8004 | list | wrong-answer pool: three are drawn, text-equal ones redrawn |
| 8008/9/A | index | leave out that key / right / wrong entry |
| 800B/C/D | index, bank, id | replace that key / right / wrong entry |
| 8011 | | answers shown as 40x40 Pokemon icons (answers must be bank 0) |

Placeholder codes seen: 15, 38, 47, 64, 65, 67. A key list whose
placeholder is not in the sentence only picks which right answer is used
(Stadium 2's "Which of these is the biggest POKeMON?").

The module loads text banks 58, 12, 0, 8, 9, 57, 6, 1, 2, 3, 14, 49 and 42
(table at 0x8AB05728), so lists may only name those. Bank 0 is Pokemon
names (dex - 1), 6 moves (id - 1), 12 types, 57 and 58 the quiz sentences.
Text bank files live in text archive 2 (ROM 0x1D70000).

## Gen 1 bank

`builder/quiz_gen1.py` writes 23 Easy, 47 Normal and 72 Hard templates,
each mirroring the kind and difficulty of Stadium 2's template in the same
slot, with facts from Red, Blue and Yellow (`tables/quiz/gen1_facts.json`,
extracted from the pret disassemblies by `tools/quiz_gen1_facts.py`). Only
Pokemon 1-151 appear. Pictures and cries leave out the same Pokemon that
Stadium 2's own picture and cry lists leave out.

`builder/quiz.py` compiles the bank: strings already in a loaded bank are
reused, new ones are appended to a copy of message file 57 (Stadium 2's
823 strings keep their ids), and the Earl and lecture slots are filled with
copies so the archive keeps its 598 members. `check_bank` proves for every
key that the wrong-answer pool holds no right answer and at least three
wrong ones, and that every line fits the widest line Stadium 2 itself shows.
Re-encoding Stadium 2's own archive gives identical bytes (`round_trip`).

`quiz.gen1_assets(s2)` returns the archive and the extended message file;
`quiz.install_archive` stores the archive and returns the `(start, end)`
pair for payload variable `s2_quiz_gen1_rom`.
