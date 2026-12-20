#!/usr/bin/env python3
"""Generate tables/s2_hooks.json (the Stadium 2 hook table) from the user's ROM.

    python3 tools/s2_hooks_gen.py STADIUM2_ROM

Every hook's "expect" words are read from the ROM and checked against the
words written here; replacement code is assembled with the MIPS cross
assembler.  Only addresses, short expected words and our own replacement
words end up in the table.  Original code for this project.
"""

import json
import os
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from builder import rom as _rom  # noqa: E402

if len(sys.argv) != 2:
    raise SystemExit(__doc__)
with open(sys.argv[1], "rb") as _fh:
    d = _rom.to_z64(_fh.read())
OUT = str(Path(__file__).resolve().parent.parent / "tables" / "s2_hooks.json")


def assemble(lines, vaddr):
    with tempfile.TemporaryDirectory() as td:
        src = os.path.join(td, "a.S")
        obj = os.path.join(td, "a.o")
        elf = os.path.join(td, "a.elf")
        binf = os.path.join(td, "a.bin")
        pre = (vaddr & 15) // 4
        vaddr -= vaddr & 15  # ld aligns .text to 16
        body = "\n".join(["nop"] * pre + list(lines))
        with open(src, "w") as fh:
            fh.write(".set noreorder\n.set noat\n.text\n.globl _start\n_start:\n" + body + "\n")
        subprocess.check_call(
            [
                "mips-linux-gnu-gcc",
                "-EB",
                "-march=vr4300",
                "-mabi=32",
                "-mno-abicalls",
                "-fno-pic",
                "-c",
                src,
                "-o",
                obj,
            ]
        )
        subprocess.check_call(
            [
                "mips-linux-gnu-ld",
                "-EB",
                "-m",
                "elf32btsmip",
                "-Ttext",
                "0x%08X" % vaddr,
                "-e",
                "_start",
                "-o",
                elf,
                obj,
            ]
        )
        subprocess.check_call(["mips-linux-gnu-objcopy", "-O", "binary", "-j", ".text", elf, binf])
        with open(binf, "rb") as fh:
            d = fh.read()
        return list(struct.unpack(">%dI" % (len(d) // 4), d))[pre:]


def off(va):
    return va - 0x80000400 + 0x1000


def words(va, n):
    return list(struct.unpack(">%dI" % n, d[off(va) : off(va) + 4 * n]))


def H(ws):
    return ["0x%08X" % w for w in ws]


BASE = 0x807F5000
boot_asm = [
    "addiu $sp,$sp,-24",
    "sw $ra,20($sp)",
    "jal 0x80064ED0",
    "nop",
    "lui $t0,0x807F",
    "ori $t0,$t0,0xE000",
    "lw $t1,0($t0)",
    "lui $t2,0x534D",
    "ori $t2,$t2,0x4631",
    "bne $t1,$t2,install",
    "lui $t3,0x8000",
    "lw $t3,0x30C($t3)",
    "beqz $t3,ready",
    "nop",
    "install: lui $a0,0x807F",
    "lui $a1,0x03FF",
    "lui $a2,0x03FF",
    "ori $a2,$a2,0xC000",
    "jal 0x80003F74",
    "or $a3,$zero,$zero",
    "lui $a0,0x807F",
    "jal 0x8007C1E0",
    "ori $a1,$zero,0xC000",
    "jal 0x807F0018",
    "nop",
    "ready: lw $ra,20($sp)",
    "lui $t9,0x807F",
    "ori $t9,$t9,0x5000",
    "jr $t9",
    "addiu $sp,$sp,24",
]
bw = assemble(boot_asm, 0x8007A160)[: len(boot_asm)]


def hook(
    name,
    what,
    confirmed,
    vaddr=None,
    expect_n=None,
    replace=None,
    rom_offset=None,
    expect=None,
    **kw,
):
    h = {"name": name, "what": what, "confirmed": confirmed}
    if vaddr is not None:
        h["vaddr"] = "0x%08X" % vaddr
        h["segment"] = "boot"
        h["expect"] = H(words(vaddr, len(replace)))
    else:
        h["rom_offset"] = "0x%X" % rom_offset
        h["expect"] = H(
            struct.unpack(">%dI" % len(replace), d[rom_offset : rom_offset + 4 * len(replace)])
        )
    if expect is not None:
        assert h["expect"] == expect, (name, h["expect"], expect)
    h["replace"] = replace
    h["enabled"] = True
    h.update(kw)
    return h


def slot(i):
    return "0x%08X" % (BASE + 8 * i)


TBD = "NOT YET CONFIRMED"


def M87E(va):
    return 0x303970 + (va - 0x87E00000)


def M8AB(va):
    return 0x225180 + (va - 0x8AB00000)


roul_test = assemble(
    ["lw $a0,368($s0)", "lw $a1,8($s0)", "jal %s" % slot(11), "nop", "move $t8,$v0", "nop", "nop"],
    0x87E073FC,
)[:7]
roul_step = assemble(["jal %s" % slot(10), "move $a0,$s0", "nop", "nop", "nop", "nop"], 0x87E073CC)[
    :6
]
quiz = assemble(["jal %s" % slot(13)], 0x8AB0E390)[:1]
picker = [
    hook(
        "s2_champ_count",
        (
            "Mini-Game Champion pick (menu module 0x87E + 0x7278, ROM 0x30ABE8): the count of "
            "games already played jumps to payload slot 8, which counts over "
            "s2_cfg_champion_games ids and returns played - (games - 12), because the only caller "
            "(the roulette) divides by 13 - count. No relocation entry on either word"
        ),
        TBD,
        rom_offset=M87E(0x87E07278),
        replace=["j " + slot(8), "nop"],
        expect=["0x8C8E0170", "0x00001825"],
    ),
    hook(
        "s2_champ_record",
        (
            "Mini-Game Champion pick (0x87E + 0x72FC, ROM 0x30AC6C): 'mark the picked game as "
            "played' jumps to payload slot 9, which marks the id under the cursor (obj+8; both "
            "callers pass 1 << that id as a u16) in the widened played mask and clears it once "
            "every game has been played. No relocation entry"
        ),
        TBD,
        rom_offset=M87E(0x87E072FC),
        replace=["j " + slot(9), "nop"],
        expect=["0xAFA50004", "0x8C820170"],
    ),
    hook(
        "s2_champ_roulette_step",
        (
            "Mini-Game Champion roulette (0x87E + 0x73CC, ROM 0x30AD3C): the step to the next id "
            "(original wraps at 12) calls payload slot 10, which wraps at s2_cfg_champion_games. "
            "No relocation entries"
        ),
        TBD,
        rom_offset=M87E(0x87E073CC),
        replace=H(roul_step),
        expect=["0x8E0F0008", "0x25F80001", "0x2B01000C", "0x14200002", "0xAE180008", "0xAE000008"],
    ),
    hook(
        "s2_champ_roulette_test",
        (
            "Mini-Game Champion roulette (0x87E + 0x73FC, ROM 0x30AD6C): the 'already played?' "
            "test on ctx+0x21F4 calls payload slot 11 (a0 = ctx, a1 = id) and leaves the answer "
            "in t8 for the original branch. The bit the original kept in a1/sp+42 is only passed "
            "to the record function, which no longer uses it. No relocation entries"
        ),
        TBD,
        rom_offset=M87E(0x87E073FC),
        replace=H(roul_test),
        expect=[
            "0x8E0E0170",
            "0x8E0C0008",
            "0x240D0001",
            "0x95CF21F4",
            "0x018D2804",
            "0x30A5FFFF",
            "0x01E5C024",
        ],
    ),
    hook(
        "s2_champ_com_walk",
        (
            "Mini-Game Champion pick (0x87E + 0x7740, ROM 0x30B0B0): the hand pick's call of the "
            "CPU picker's walk (jal 0x87E074BC) goes through payload slot 14, which first turns "
            "the target id 0..20 picked at the reset into a slot of the select page that shows it "
            "(select-page blob), then calls the walk. The word has an R_MIPS_26 entry; the loader "
            "leaves targets below 0x81000000 unchanged"
        ),
        TBD,
        rom_offset=M87E(0x87E07740),
        replace=["jal " + slot(14), "keep"],
        expect=["0x0DF81D2F", "0x02002025"],
    ),
    hook(
        "s2_champ_random",
        (
            "Mini-Game Champion pick (0x87E + 0x7A2C, ROM 0x30B39C): the random game (target of "
            "the CPU picker's cursor) jumps to payload slot 12: rand % 145 steps over the games "
            "not yet played, as the original, over s2_cfg_champion_games ids "
            "(s2_cfg_hand_pick_games when the pick is by hand). No relocation entry"
        ),
        TBD,
        rom_offset=M87E(0x87E07A2C),
        replace=["j " + slot(12), "nop"],
        expect=["0x27BDFFE0", "0xAFBF0014"],
    ),
] + [
    hook(
        "s2_quiz_title_%d" % (i + 1),
        (
            "tie-break quiz (results module 0x8AB + 0x%X, ROM 0x%X): the header text call "
            "get_text(57, 617 + game id) goes through payload slot 13, which returns Stadium 1's "
            "own name for ids 12..20 (entries 629..637 are other texts). The word has an "
            "R_MIPS_26 entry; the loader leaves targets below 0x81000000 unchanged"
        )
        % (va - 0x8AB00000, M8AB(va)),
        TBD,
        rom_offset=M8AB(va),
        replace=H(quiz),
        expect=["0x0C01321D"],
    )
    for i, va in enumerate([0x8AB0E390, 0x8AB0E55C, 0x8AB0F64C])
]
hooks = [
    hook(
        "s2_force_4mb",
        (
            "osGetMemSize call in Util_InitMainPools becomes lui v0,0x40: Stadium 2 never uses "
            "RAM above 4 MB, with or without an Expansion Pak"
        ),
        TBD,
        0x80003340,
        replace=["0x3C020040"],
        expect=["0x0C01E858"],
    ),
    hook(
        "s2_bootstrap",
        (
            "30 instructions in the body of osGetMemSize (no caller left after s2_force_4mb), run "
            "once per boot of the engine on the game thread: the engine's game-thread init; then, "
            "unless the control block magic is present and this is not an NMI reset, read the "
            "resident image (switcher + engine payloads, ROM 0x3FF0000..0x3FFC000) to 0x807F0000 "
            "with the engine's ROM reader, invalidate the I-cache and call SWITCHER_INIT; then "
            "jump to Stadium 2 payload slot 0"
        ),
        TBD,
        0x8007A160,
        replace=H(bw),
        asm=[ln.replace("$", "") for ln in boot_asm],
    ),
    hook(
        "s2_bootstrap_call",
        "Game_Thread calls the bootstrap instead of its init (the bootstrap calls the init first)",
        TBD,
        0x80064FB8,
        replace=["jal 0x8007A160"],
        expect=["0x0C0193B4"],
    ),
    hook(
        "s2_boot_logo",
        "boot state (17, func_80065B20): the call that loads and runs the N64-logo fragment "
        "(ROM 0x10CF70..0x10D470) goes through payload slot 16. At power-on and after RESET "
        "(cb->switch_count == 0) it calls the fragment as before; on a boot by the switcher "
        "(Stadium 2 as a guest, or as host after a mode of Stadium 1) it shows nothing and "
        "runs only what of the fragment lasts, in its order: pool push 'LGVW', message system "
        "up (func_8004C09C(3), which the init needs), the audio preset func_8002596C(10), the "
        "one-time init func_80064F54, message system end (func_8004C398), pool pop. The "
        "caller has already stored the fifth argument at 16(sp)",
        TBD,
        0x80065B54,
        replace=["jal " + slot(16)],
        expect=["0x0C01933A"],
    ),
    hook(
        "s2_skip_intro",
        "skip the intro movie fragment in the boot state",
        TBD,
        0x80065B88,
        replace=["nop"],
        expect=["0x0C01933A"],
    ),
    hook(
        "s2_boot_to_minigames",
        "boot state hands over to state 10 (mini-game mode) instead of state 1 (title)",
        TBD,
        0x80065B94,
        replace=["0x2404000A"],
        expect=["0x24040001"],
    ),
    hook(
        "s2_launcher",
        (
            "state 10: the mini-game launcher call goes through payload slot 1 (host: "
            "launcher(0); guest: launcher(1), then report results and return to the switcher)"
        ),
        TBD,
        0x8006511C,
        replace=["jal " + slot(1)],
        expect=["0x0C01C9F5"],
    ),
    hook(
        "s2_return_menu",
        (
            "the launcher's call of func_80072774(ctx) before its loop goes through payload slot "
            "15: after the call, a boot that ends Stadium 1's Who's the best? (cb->return_menu == "
            "1, role HOST_BOOT) opens the top menu on the Minigame Master page (ctx mode 3) and "
            "clears the request"
        ),
        TBD,
        0x80072964,
        replace=["jal " + slot(15), "keep"],
        expect=["0x0C01C9DD", "0x02402025"],
    ),
    hook(
        "s2_loop_minigames",
        "leaving the mini-game mode re-enters state 10 instead of state 3 (main game)",
        TBD,
        0x80065128,
        replace=["0x2404000A"],
        expect=["0x24040003"],
    ),
    hook(
        "s2_guest_setup",
        (
            "launcher demo path: player set-up call goes through payload slot 2, which in the "
            "guest role puts mode, COM level, human mask and game id from the control block in "
            "place first"
        ),
        TBD,
        0x80072950,
        replace=["jal " + slot(2)],
        expect=["0x0C01C80C"],
    ),
    hook(
        "s2_post_game",
        (
            "entry of func_800723FC jumps to payload slot 3 (host: displaced instructions, then "
            "the original; guest: keep the return value and set next = 255)"
        ),
        TBD,
        0x800723FC,
        replace=["j " + slot(3), "nop"],
        expect=["0x3C078013", "0x24E791E0"],
    ),
    hook(
        "s2_award_guard",
        (
            "inside func_800723FC (Champion, after the winner is known): the call that credits "
            "the winner's Pokemon for game ctx+0x2183 goes through payload slot 6, which skips it "
            "for ids outside 0..11 (the original indexes a 12-entry per-player pointer table and "
            "would dereference a null pointer)"
        ),
        TBD,
        0x80072600,
        replace=["jal " + slot(6)],
        expect=["0x0C01C8F1"],
    ),
    hook(
        "s2_host_dispatch",
        (
            "launcher dispatch for ids outside -1..11 jumps to payload slot 4 (254: original "
            "results case; 12..20: Stadium 1 game through the switcher; other: nothing)"
        ),
        TBD,
        0x800729B0,
        replace=["j " + slot(4), "nop", "keep", "keep"],
        expect=["0x240100FE", "0x11E1000B", "0x02402025", "0x10000194"],
    ),
    hook(
        "s2_capture_result",
        (
            "entry of the shared mini-game library's result function (module 0x87F + 0xA098, ROM "
            "0x32CD08) jumps to payload slot 5, which records the per-player won flags and "
            "continues in the module. Neither word has a relocation entry, and absolute jumps "
            "outside 0x81000000..0x8FFFFFFF are not rewritten by the loader"
        ),
        TBD,
        rom_offset=0x32CD08,
        replace=["j " + slot(5), "nop"],
        expect=["0x27BDFF80", "0xAFBF001C"],
    ),
    hook(
        "s2_invalicache_hit",
        (
            "osInvalICache (0x8007C1E0): the branch to the whole-cache path for lengths of 16 KB "
            "or more (Index_Invalidate_I over 0x80000000..0x80004000) becomes nop, so every call "
            "invalidates exactly the lines of the range it was given (Hit_Invalidate_I). Same "
            "effect on the cache for the range; Project64's recompiler (SMM-Cache, on by default) "
            "only drops compiled code for the lines named by a CACHE op, so without this the "
            "fragments Stadium 2 decompresses and relocates into the heap kept running the "
            "previous fragment's code under advanced block linking (docs/findings/emulators.md)"
        ),
        TBD,
        0x8007C1F0,
        replace=["nop"],
        expect=["0x1020000F"],
    ),
    hook(
        "s2_very_hard_unlocked",
        (
            "COM level screen (menu module 0x87E + 0x43F0, ROM 0x307D60): the function that tells "
            "whether Very Hard is offered returns 1 instead of bit 2 of the save file's unlock "
            "word, so all four COM levels are available from first boot (delay-slot word sltu "
            "v0,zero,v0 becomes addiu v0,zero,1; no relocation entry on it)"
        ),
        TBD,
        rom_offset=0x307D6C,
        replace=["0x24020001"],
        expect=["0x0002102B"],
    ),
] + picker

_G = "s2_tests.py guest (all 12 games x HCCC/HHHH/CCCC, modes 0 and 1, levels 0..3)"
CONF = {
    "s2_force_4mb": (
        "E: osGetMemSize cache reads 0x400000 in every guest run (memsize_cache); no load target "
        "at or above 0x80400000 in the boot + menu + 12-game traces"
    ),
    "s2_bootstrap": (
        "E: resident image in place and SWITCHER_INIT called on the game thread before the "
        "payload's init (frames 3 and 13 after power-on); every s2_tests.py run depends on it"
    ),
    "s2_bootstrap_call": (
        "E: breakpoint at 0x8007A160 from Game_Thread on every boot; every s2_tests.py run "
        "depends on it"
    ),
    "s2_boot_logo": (
        "E: tools/e2e_tests.py --film: no N64 logo on the Stadium 2 guest boot (wtb_match --hand "
        "s2:N) or on the host boot after Quit in Who's the best? (wtb_match --quit-after 1); "
        "power-on still shows it; regression set boot, free, free --s1 0, champion, quit, reset "
        "passes (docs/findings/stadium2.md, 'N64 logo')"
    ),
    "s2_skip_intro": (
        "E: no intro movie; the top menu takes input about 200 frames after power-on (every host "
        "test navigates from frame 320)"
    ),
    "s2_boot_to_minigames": "E: power-on lands on the mini-game top menu (every host test)",
    "s2_loop_minigames": (
        "E: B at the top menu reloads the same menu instead of leaving to the main game"
    ),
    "s2_return_menu": (
        "E: tools/e2e_tests.py wtb (B leaves Who's the best?; Stadium 2 boots to the Minigame "
        "Master page)"
    ),
    "s2_launcher": (
        "E: guest role runs the launcher on the demo path and leaves through "
        "switcher_guest_return; host role shows the menus (%s; s2_tests.py host)"
    )
    % _G,
    "s2_guest_setup": (
        "E: mode, COM level and human mask from the control block are in ctx at the instruction "
        "screen (%s)"
    )
    % _G,
    "s2_post_game": (
        "E: guest keeps the module's return value (cb native_result 0 or 2) and leaves with next "
        "= 255; host flows unchanged (s2_tests.py host)"
    ),
    "s2_award_guard": (
        "E: without it Champion's post-game hangs on a null pointer for ids 12..20; with it coins "
        "are credited and the next die is rolled (s2_tests.py host --mode champion)"
    ),
    "s2_host_dispatch": (
        "E: s2_tests.py host (free play and Champion; configured result, native stand-in game, "
        "abort) and s2_tests.py wtb (191 -> mode entry; fallback to the menu)"
    ),
    "s2_capture_result": (
        "E: the won flags captured here equal the control block's winner flags in every guest run "
        "(%s)"
    )
    % _G,
    "s2_invalicache_hit": (
        "E: Project64 3.0.1 core with advanced block linking on: without it the select screen "
        "stalls on the 2nd cursor move (stale heap fragment 0x803598E0, wrong pointer); with it "
        "56 cursor moves over all 21 slots, S2 and S1 rounds, no stall or recompiler breakpoint; "
        "same result on the Windows release of Project64 3.0.1 in a manual playtest; mupen64plus "
        "and ares unchanged"
    ),
    "s2_very_hard_unlocked": (
        "E: with a blank save the COM level screen shows Very Hard, Hard, Normal, Easy; each "
        "gives ctx+0x2181 = 3, 2, 1, 0 and the same cb->difficulty, except that a Stadium 1 game "
        "gets 2 (Hard) for Very Hard (s2_tests.py level)"
    ),
}
_P = (
    "E with the default 12 games: s2_tests.py champ21 --games 12 (8 rounds: every pick 0..11, "
    "played mask consistent, same as a reference run without these hooks). With 21 games: random "
    "pick returned 20 and the roulette stepped from 11 to 12, then the unmodified select screen "
    "stops (needs select-page's screen). Integrated ROM (select page, s2_champ_com_walk): "
    "tools/e2e_tests.py champion, roulette landed on 12, 17, 19, 20 and the Stadium 1 games ran "
    "as guests (docs/findings/integration.md)"
)
for n in (
    "s2_champ_count",
    "s2_champ_record",
    "s2_champ_roulette_step",
    "s2_champ_roulette_test",
    "s2_champ_random",
    "s2_champ_com_walk",
):
    CONF[n] = _P
for i in (1, 2, 3):
    CONF["s2_quiz_title_%d" % i] = (
        "E: after a tie on id 13 the quiz shows 'COM wins CLEFAIRY SAYS!!' with names from "
        "the user's Stadium 1 ROM (s2_tests.py host --mode champion --winners 1100 --s1); the "
        "three sites are the same call pattern (R)"
    )
for _h in hooks + []:
    pass
hooks = [dict(h, confirmed=CONF.get(h["name"], h["confirmed"])) for h in hooks]
doc = {
    "note": (
        "Stadium 2 (USA) hooks: boot patches and the entry points of the Stadium 2 engine payload "
        "(payload/src/s2, linked at RESIDENT_S2_BASE 0x807F5000). All of these belong together. "
        "Hook targets are slots of the payload's fixed jump table (slot i = 0x807F5000 + 8*i), so "
        "this table needs no payload symbols. The bootstrap expects the resident image "
        "(control_block.h: switcher at +0, Stadium 2 payload at +0x5000, 0xC000 bytes) at ROM "
        "0x3FF0000 of the Stadium 2 image. Addresses and the few expected original words only."
    ),
    "rom": "s2",
    "payload": {
        "name": "s2",
        "base": "0x807F5000",
        "limit": "0x807FC000",
        "resident_rom": "0x3FF0000",
        "resident_size": "0xC000",
    },
    "segments": {"boot": {"vaddr": "0x80000400", "rom": "0x1000", "size": "0x100000"}},
    "hooks": hooks,
}
with open(OUT, "w") as fh:
    json.dump(doc, fh, indent=1)
print(len(hooks), "hooks,", len(bw), "bootstrap words ->", OUT)
