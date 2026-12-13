"""Generator for tables/s2_menu_hooks.json (the committed table is the artifact the builder uses).

The replacement instructions below are original code, assembled with mips-linux-gnu-as at
their absolute address. The words they replace are read from the user's Stadium 2 ROM and
recorded as the `expect` list of each hook, so the builder refuses any other ROM.

    python3 payload/src/s2menu/genhooks.py /path/to/stadium2.z64 [out.json]

Design and evidence: docs/findings/ui.md.
"""

import json
import os
import re
import struct
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_OUT = os.path.normpath(os.path.join(HERE, "..", "..", "..", "tables", "s2_menu_hooks.json"))


def asm(src, vaddr):
    """Assemble `src` at absolute address `vaddr`, return its instruction words."""
    with tempfile.TemporaryDirectory() as d:
        s = os.path.join(d, "a.s")
        o = os.path.join(d, "a.o")
        e = os.path.join(d, "a.elf")
        b = os.path.join(d, "a.bin")
        pad = (vaddr & 0xF) // 4
        base = vaddr & ~0xF  # the linker aligns .text to 16 bytes
        with open(s, "w") as fh:
            fh.write(
                ".set noreorder\n.set noat\n.text\n.globl _start\n_start:\n"
                + " nop\n" * pad
                + src
                + "\n"
            )
        subprocess.check_call(["mips-linux-gnu-as", "-EB", "-march=vr4300", "-mabi=32", "-o", o, s])
        subprocess.check_call(
            ["mips-linux-gnu-ld", "-EB", "-Ttext", "0x%X" % base, "-e", "_start", "-o", e, o],
            stderr=subprocess.DEVNULL,
        )
        subprocess.check_call(["mips-linux-gnu-objcopy", "-O", "binary", "-j", ".text", e, b])
        with open(b, "rb") as fh:
            data = fh.read()
    n = len([ln for ln in src.split("\n") if ln.strip() and not ln.strip().endswith(":")])
    return list(struct.unpack(">%dI" % (len(data) // 4), data))[pad : pad + n]


if len(sys.argv) < 2:
    sys.exit(__doc__)
with open(sys.argv[1], "rb") as fh:
    rom = fh.read()
FV = 0x87E00000
FR = 0x303970


def words(v, n):
    return list(struct.unpack_from(">%dI" % n, rom, v - FV + FR))


hooks = []


def hook(name, vaddr, src_or_words, what, confirmed, n=None, expect=None):
    new = asm(src_or_words, vaddr) if isinstance(src_or_words, str) else list(src_or_words)
    old = words(vaddr, len(new))
    if expect is not None:
        assert old == expect, (name, [hex(x) for x in old])
    rep = [
        "keep" if a == b else ("nop" if b == 0 else "0x%08X" % b)
        for a, b in zip(old, new, strict=False)
    ]
    hooks.append(
        dict(
            name=name,
            what=what,
            confirmed=confirmed,
            vaddr="0x%08X" % vaddr,
            segment="menu",
            expect=["0x%08X" % w for w in old],
            replace=rep,
        )
    )


E = "emulator: two-button pages shown and navigated on a patched scratch ROM (docs/findings/ui.md)"
hook(
    "menu_show_first_index",
    0x87E01BD0,
    "lb $s4,647($s8)",
    (
        "top menu: start the button loop at the page's first id (widget+647, a padding byte the "
        "payload fills: 0 top page, 1 Minigame Master page, 5 question-set page) instead of 0"
    ),
    E,
    expect=[0x0000A025],
)
hook(
    "menu_show_set_index",
    0x87E01C9C,
    "sw $s4,4($s7)\n andi $t3,$s4,1\n nop\n nop\n nop",
    (
        "top menu: give the button object the loop index as its id (the three words after it were "
        "dead code for non-negative indices)"
    ),
    E,
)
hook(
    "menu_show_step_a",
    0x87E01D3C,
    "addiu $s4,$s4,2",
    "top menu: button loop steps by two (buttons 0,2 or 1,3)",
    E,
    expect=[0x26940001],
)
hook(
    "menu_show_step_b",
    0x87E01D60,
    "addiu $s4,$s4,2\n lb $at,646($s8)\n slt $at,$s4,$at\n bnez $at,.-0x198",
    "top menu: button loop steps by two and ends at the page's limit (widget+646, a padding "
    "byte the payload fills; page 0: ids 0, 2, 4; page 1: ids 1, 3; page 2: ids 5, 7). The "
    "branch goes back to the loop's lw a1,124(sp) (0x87E01BD4) because its delay slot is now "
    "the epilogue's lw ra (harmless while looping)",
    E,
    expect=[0x26940001, 0x24010004, 0x5681FF9B, 0x8FA5007C],
)
hook(
    "menu_input_back",
    0x87E02358,
    "lbu $t2,647($s0)\n jal 0x87e13688\n li $t1,2\n and $v0,$v0,$t2\n beqz $v0,.+0xa0\n"
    " li $a0,3\n jal 0x800226c0\n sw $t1,52($sp)\n b .+0x90\n nop",
    (
        "top menu: B does nothing on the top page (stock Stadium 2 left for the main menu, "
        "which is gone); on the Minigame Master and question-set pages it returns 2 (change "
        "page) and plays the B sound: the page's first id (widget+647: 0, 1, 5) has bit 0 set "
        "on those pages only. "
        "0x87e13688 only uses t6 and v0, so t2 (the page) survives the call"
    ),
    "emulator: B on the top page leaves the screen as it is; B on the Minigame Master page "
    "goes back to the top page (docs/findings/ui.md)",
)


# ---- Three buttons on the top page (PLAY A MINI-GAME, MINIGAME MASTER, QUIZ FOR ALL) and two on
# the Minigame Master page (WHO'S THE BEST?, MINI-GAME CHAMPION).  Button ids: 0 PLAY, 1 CHAMPION,
# 2 MASTER, 3 WHO'S THE BEST?, 4 QUIZ FOR ALL.  The logic is in the Stadium 2 payload
# (payload/src/s2/s2_menu.c), reached through its fixed jump table.
S2P = 0x807F5000  # RESIDENT_S2_BASE; slots of s2_payload_table (payload/src/s2/entry.S)
S2_MENU_POS, S2_MENU_NAV, S2_MENU_CONFIRM, S2_MENU_CHOICE, S2_MENU_RESTORE, S2_SEL_LOADER = (
    S2P + o for o in (0x90, 0x98, 0xA0, 0xA8, 0xB0, 0xB8)
)
S2_MENU_HELP = S2P + 0xC8  # 5 x {speaker, message, expression}


def hi(a):
    return ((a + 0x8000) >> 16) & 0xFFFF


def lo(a):
    return a - (hi(a) << 16)


Q = "emulator: three-button top page, two-button Minigame Master and question-set pages shown, "
Q += "navigated and "
Q += "entered on the release ROM (docs/findings/quiz.md)"
hook(
    "menu_show_positions",
    0x87E01BF4,
    f"jal 0x{S2_MENU_POS:x}",
    "top menu: the show loop asks the payload for the button's fly-in start (s3) and resting "
    "position (s6) by id 0..4 instead of indexing the four-entry tables 0x87E1973C/0x87E1976C; "
    "the delay slot and the next four words (the old table address arithmetic, now unused) stay",
    Q,
    expect=[0x00541023],
)
hook(
    "menu_show_positions_use",
    0x87E01C0C,
    "nop\n nop",
    "top menu: the two adds that set s3 and s6 from the old tables are dropped",
    Q,
    expect=[0x004E9821, 0x004FB021],
)
hook(
    "menu_restore",
    0x87E01E24,
    f"j 0x{S2_MENU_RESTORE:x}\n nop",
    "top menu: selection and page from the context mode byte (0 PLAY, 1 CHAMPION, 2 MASTER, "
    "3 QUIZ FOR ALL, 5 WHO'S THE BEST?) come from the payload (s2_menu_restore, a0 = widget)",
    Q,
    expect=[0x8C8E0280, 0x24030001],
)
hook(
    "menu_input_dpad",
    0x87E0226C,
    f"""
 move $a0,$s0
 jal 0x{S2_MENU_NAV:x}
 move $a1,$v1
 lhu $v1,46($sp)
 lhu $a1,46($sp)
 andi $t8,$v1,0xf00
 beqz $t8,.+0x90
 ori $a0,$zero,0xcf01
 b .+0x7c
 nop
""",
    "top menu: the D-pad moves the selection through the payload (s2_menu_nav: page 0 left/right "
    "between PLAY and MASTER, up/down to and from QUIZ FOR ALL; page 1 any direction toggles); "
    "then the original cursor sound (0x87E02308) as before",
    Q,
)
hook(
    "menu_input_confirm",
    0x87E02388,
    f"jal 0x{S2_MENU_CONFIRM:x}\n move $a0,$s0\n b .+0x78\n sw $v0,52($sp)",
    "top menu: when the pressed button's animation ends, the payload stores the button in the "
    "mode byte and returns its id as the choice (the original switch handled ids 0..3 only)",
    Q,
)
hook(
    "menu_dispatch",
    0x87E00CAC,
    f"move $a0,$v1\n jal 0x{S2_MENU_CHOICE:x}\n lw $a1,32($sp)",
    "top menu: choices go to the payload (s2_menu_choice: 0/1 player entry as before, 2 change "
    "page, 3 WHO'S THE BEST? hand-off (next = 191), 4 QUIZ FOR ALL = Stadium 2's own quiz start "
    "0x87E000D4 + 0x87E00100(2)) instead of the five-entry jump table",
    Q,
)
hook(
    "menu_dispatch_return",
    0x87E00CBC,
    "b .+0x88",
    "top menu: after the payload's choice handler, return (0x87E00D44); the HI16/LO16 pair of the "
    "old jump table address on either side stays as it was (harmless loads)",
    Q,
)
hook(
    "menu_help_table_ptr",
    0x87E02160,
    f"lui $t8,0x{hi(S2_MENU_HELP):x}",
    "top menu: the help box reads {speaker, message, expression} per button id from the payload "
    "(8 entries; the quiz buttons keep Stadium 2's quiz host and message 3) (HI16)",
    Q,
    expect=[0x3C1887E2],
)
hook(
    "menu_help_table_ptr_lo",
    0x87E02170,
    f"addiu $t8,$t8,{lo(S2_MENU_HELP)}",
    "top menu: help table address in the payload (LO16)",
    Q,
)
hook(
    "menu_label_quiz",
    0x87E0266C,
    "li $t9,4\n b .+0x5c\n addiu $t9,$a3,5",
    "top menu button render: id 3 (WHO'S THE BEST?) keeps label sprite 4 of bank 424 and ids "
    "4, 5, 7 get sprite id + 5 (9 Stadium 2's own QUIZ FOR ALL label, 10 STADIUM 2 QUIZ, 12 GEN 1 "
    "QUIZ, all added to the rebuilt bank by builder/art.py); all use the case-3 code (animated "
    "sprite bank 421)",
    Q,
    expect=[0x240401A8, 0x1000001D, 0x00002025],
)
hook(
    "menu_label_quiz_use",
    0x87E026D0,
    "move $a1,$t9",
    "top menu button render: the case-3 label call takes its sprite index from t9",
    Q,
    expect=[0x24050004],
)

# ---- Select screen with all 21 games (Stadium 2 and Stadium 1) on one screen.  Code blob:
# payload/src/s2menu/*.c|S, linked at SEL_BASE and copied there from ROM by the loader below
# every time the select screen is set up.  Slot k shows launcher id k; tables at fixed offsets
# (selpage.h).
SEL_BASE = 0x807FF000
SEL_SIZE = 0x1000  # Expansion Pak RAM 0x807FF000..0x80800000 (unclaimed)
SEL_ROM = 0x3FEE000  # Stadium 2 trailing padding, before the switcher span
SEL_INIT, SEL_ICON, SEL_FADE, SEL_NAMES, SEL_RESET, SEL_CLEAR = (
    SEL_BASE + o for o in (0, 8, 0x10, 0x18, 0x20, 0x28)
)
SEL_NB = SEL_BASE + 0x40
SEL_NB_HAND = 0x807FBF00  # control_block.h: left/right wrap within the row
SEL_PV = SEL_BASE + 0x98
SEL_REST = SEL_BASE + 0x140
SEL_START = SEL_BASE + 0x23C
GAMES = 21
SLOT_SCALE = 0x3F10  # f32 0.5625 (was 0.625): 36-unit icons on a 40-unit grid


S = "select screen (21 games): "
P = (
    "emulator: release ROM, real presses: all 21 slots shown, reached and launched "
    "(docs/findings/ui.md, integration.md)"
)
PS = (
    "static: hook table relocation check and call graph (docs/findings/ui.md); "
    "not exercised in the emulator runs"
)
hook(
    "sel_init_call",
    0x87E06DDC,
    "jal 0x%x" % S2_SEL_LOADER,
    S
    + (
        "select widget set-up calls the loader in the Stadium 2 payload (s2_sel_loader: read the "
        "select blob to 0x807FF000, invalidate the I-cache, call sel_init) where it called an "
        "empty function (0x87E06D84), a0 = widget"
    ),
    P,
    expect=[0x0DF81B61],
)
# slot nodes, slot structures and their textures: 12 -> 21
hook(
    "sel_pool_size",
    0x87E06078,
    f"li $a0,{22 * 396}",
    S + "node pool for the plate and the slots: 22 nodes of 396 bytes (was 13 = 1 + 12)",
    P,
    expect=[0x2404141C],
)
hook(
    "sel_pool_count",
    0x87E06094,
    "li $a3,22",
    S + "node pool count 22 (was 13)",
    P,
    expect=[0x2407000D],
)
hook(
    "sel_slot_alloc",
    0x87E06C1C,
    f"li $a0,{GAMES * 156}",
    S + "slot structures: 21 x 156 bytes (was 12)",
    P,
    expect=[0x24040750],
)
hook(
    "sel_slot_init_loop",
    0x87E06C54,
    f"li $s3,{GAMES}",
    S + "slot set-up loop (one 64x64 texture each) runs for 21 slots",
    P,
    expect=[0x2413000C],
)
hook(
    "sel_icon_loop",
    0x87E0685C,
    f"li $s7,{GAMES}",
    S + "icon render loop (icon into each slot texture) runs for 21 slots",
    P,
    expect=[0x2417000C],
)
hook(
    "sel_icon_index",
    0x87E068A4,
    f"jal 0x{SEL_ICON:x}",
    S
    + (
        "icon loop asks sel_icon(slot) for the bank 370 sprite instead of the 12-entry slot table "
        "accessor 0x87E067F0 (12..20: the Stadium 1 icons)"
    ),
    P,
    expect=[0x0DF819FC],
)
hook(
    "sel_icon_clear",
    0x87E06870,
    f"jal 0x{SEL_CLEAR:x}",
    S + "icon loop clears the slot texture through sel_icon_clear (only on the first pass "
    "after set-up) instead of calling the fill 0x80007820 every frame: "
    "a per-frame clear followed by the sprite and, later in the same display list, the "
    "load of that texture shows the cleared rows as stripes on renderers that run RDP "
    "commands in parallel batches (angrylion-plus: slot 17)",
    "emulator: angrylion-plus default settings, 21 slots over many frames and cursor "
    "positions, free play and Champion (docs/findings/ui.md)",
    expect=[0x0C001E08],
)
hook(
    "sel_ready_loop",
    0x87E06E5C,
    f"slti $at,$a1,{GAMES}",
    S + '"all slots in place" test checks 21 slots',
    P,
    expect=[0x28A1000C],
)
hook(
    "sel_slot_scale",
    0x87E063A4,
    f"lui $at,0x{SLOT_SCALE:x}",
    S + "slot nodes are drawn at scale 0.5625 (was 0.625) so 21 fit",
    P,
    expect=[0x3C013F20],
)
hook(
    "sel_slot_tables",
    0x87E063E4,
    (
        f"lui $t0,0x{hi(SEL_START):x}\n lui $t1,0x{hi(SEL_REST):x}\n addiu "
        f"$t1,$t1,{lo(SEL_REST)}\n addiu $t0,$t0,{lo(SEL_START)}"
    ),
    S
    + (
        "slot reset reads the fly-in start and resting positions from the blob (21 entries; were "
        "0x87E19FC4 and 0x87E1A054)"
    ),
    P,
    expect=[0x3C0887E2, 0x3C0987E2, 0x2529A054, 0x25089FC4],
)
hook(
    "sel_slot_loop",
    0x87E064BC,
    f"slti $at,$s5,{GAMES}",
    S + "slot reset loop runs for 21 slots",
    P,
    expect=[0x2AA1000C],
)
hook(
    "sel_exit_table",
    0x87E06EEC,
    f"lui $s3,0x{hi(SEL_START):x}\n addiu $s3,$s3,{lo(SEL_START)}",
    S + "slot exit animation reads its positions from the blob (were 0x87E1A0E4)",
    P,
    expect=[0x3C1387E2, 0x2673A0E4],
)
hook(
    "sel_nb_com",
    0x87E074E8,
    f"lui $t7,0x{hi(SEL_NB):x}\n addiu $t7,$t7,{lo(SEL_NB)}",
    S + "computer pick reads the 21-entry neighbour table from the blob",
    P,
)
hook(
    "sel_nb_hand",
    0x87E076F0,
    f"lui $t8,0x{hi(SEL_NB_HAND):x}\n addiu $t8,$t8,{lo(SEL_NB_HAND)}",
    S + "hand pick reads the 21-entry hand neighbour table (left/right wrap within the row; "
    "filled by the blob)",
    P,
)
hook(
    "sel_reset_start",
    0x87E07AD8,
    f"jal 0x{SEL_RESET:x}",
    S
    + (
        "select reset takes the starting slot from sel_reset (the context game id 0..20, 0 for "
        "anything else)"
    ),
    P,
    expect=[0x81CF2183],
)
# name plates: 21 {sprite, alpha} entries in the blob (the widget holds 12)
hook(
    "sel_names_fade",
    0x87E05964,
    f"jal 0x{SEL_FADE:x}\n nop\n b .+0x%x\n nop" % (0x87E059CC - 0x87E0596C),
    S
    + (
        "plate node update: the 12-entry name cross-fade loop is replaced by sel_fade (21 "
        "entries; the stub keeps t0 and t1 for the code after the loop)"
    ),
    P,
    expect=[0x00002025, 0x2407000C, 0x240600FF, 0x25030090],
)
hook(
    "sel_names_draw",
    0x87E06734,
    f"sw $t8,0($v0)\n sw $t9,4($v0)\n jal 0x{SEL_NAMES:x}\n nop\n b .+0x%x\n nop"
    % (0x87E067A8 - 0x87E06744),
    S
    + (
        "name plate image: the 12-plate draw loop is replaced by sel_names_draw (21 plates, same "
        "commands); the first two words finish the prim colour command the loop set-up was writing"
    ),
    P,
    expect=[0x267000E8, 0x3C13E700, 0x00009025, 0x2416000C, 0x3C15643C, 0x3C14FB00],
)
# preview model records: 21-entry table in the blob (Stadium 1 games: none)
hook(
    "sel_preview_a",
    0x87E05DD8,
    f"lui $s1,0x{hi(SEL_PV):x}",
    S + "preview records come from the blob (first of three lookups, HI16)",
    P,
    expect=[0x3C1187E2],
)
hook(
    "sel_preview_a_lo",
    0x87E05DF4,
    f"lw $s1,{lo(SEL_PV)}($s1)",
    S + "preview records come from the blob (first lookup, LO16)",
    P,
    expect=[0x8E319F64],
)
hook(
    "sel_preview_b",
    0x87E05F84,
    f"lui $s1,0x{hi(SEL_PV):x}",
    S + "preview records come from the blob (second lookup, HI16)",
    P,
    expect=[0x3C1187E2],
)
hook(
    "sel_preview_b_lo",
    0x87E05F98,
    f"lw $s1,{lo(SEL_PV)}($s1)",
    S + "preview records come from the blob (second lookup, LO16)",
    P,
    expect=[0x8E319F64],
)
hook(
    "sel_preview_c",
    0x87E064D0,
    f"lui $s5,0x{hi(SEL_PV):x}\n addiu $s5,$s5,{lo(SEL_PV)}",
    S + "preview records come from the blob (third lookup, in the select reset)",
    P,
    expect=[0x3C1587E2, 0x26B59F64],
)
doc = dict(
    rom="s2",
    comment=(
        "Stadium 2 mini-game menu fragment (module 0x87E, ROM 0x303970). Two-button top menu and "
        "Minigame Master page; select screen with all 21 games on one screen (code blob "
        "payload/src/s2menu, ROM 0x%X, RAM 0x%08X)."
    )
    % (SEL_ROM, SEL_BASE)
    + (
        " See docs/findings/ui.md. Words that sit on a relocation entry are either an in-fragment "
        "jal or have bits 25..22 clear, which the loader leaves alone."
    ),
    handoff={
        "whos_the_best_next": 191,
        "what": (
            "WHO'S THE BEST? makes the menu fragment return 191 (0xBF) as the launcher's `next`, "
            "with ctx+0x2180 (mode byte) = 3. The launcher dispatch reaches 0x800729B0 with t7 = "
            "191 and s3 = &next. The host stub there must act on it (start Stadium 1 as host) or "
            "store -1 to *s3 to show the menu again; the unpatched launcher loops forever on any "
            "unknown `next`."
        ),
    },
    select_page=dict(
        code_rom="0x%X" % SEL_ROM,
        code_size="0x%X" % SEL_SIZE,
        code_ram="0x%08X" % SEL_BASE,
        what=(
            "The select-screen code blob (payload/src/s2menu, make engine NAME=s2menu "
            "BASE=0x807FF000) padded with zeros to code_size must be stored at code_rom; the hook "
            "sel_loader copies it to code_ram. builder.art_assets.select_page_code() builds the "
            "padded blob; the builder stores it at code_rom."
        ),
    ),
    segments={"menu": {"vaddr": "0x87E00000", "rom": "0x303970", "size": "0x1F300"}},
    hooks=hooks,
)
out = sys.argv[2] if len(sys.argv) > 2 else DEFAULT_OUT
s = json.dumps(doc, indent=2)
# compact the word lists
s = re.sub(r'\[\s+((?:"[^"]*",?\s*)+)\]', lambda m: "[" + " ".join(m.group(1).split()) + "]", s)
with open(out, "w") as fh:
    fh.write(s + "\n")
print(len(hooks), "hooks")
