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
    "lb $s4,644($s8)",
    (
        "top menu: start the button loop at the page number (widget+644: 0 top page, 1 Minigame "
        "Master page) instead of 0"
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
    "addiu $s4,$s4,2\n slti $at,$s4,4\n bnezl $at,.-0x190",
    "top menu: button loop steps by two and ends at index >= 4",
    E,
    expect=[0x26940001, 0x24010004, 0x5681FF9B],
)
hook(
    "menu_input_no_row",
    0x87E02268,
    "andi $t1,$v1,0",
    "top menu: the page number (widget+644) no longer changes with D-pad down",
    E,
    expect=[0x30690400],
)
hook(
    "menu_input_no_row2",
    0x87E02274,
    "andi $t4,$v1,0",
    "top menu: the page number no longer changes with D-pad up",
    E,
    expect=[0x306C0800],
)
hook(
    "menu_input_next",
    0x87E0228C,
    "andi $t8,$v1,0x500",
    "top menu: D-pad right or down moves to the other button",
    E,
    expect=[0x30780100],
)
hook(
    "menu_input_prev",
    0x87E02298,
    "andi $t0,$v1,0xa00",
    "top menu: D-pad left or up moves to the other button",
    E,
    expect=[0x30680200],
)
hook(
    "menu_input_back",
    0x87E02358,
    "lb $t2,644($s0)\n jal 0x87e13688\n li $t1,2\n and $v0,$v0,$t2\n beqz $v0,.+0xa0\n"
    " li $a0,3\n jal 0x800226c0\n sw $t1,52($sp)\n b .+0x90\n nop",
    (
        "top menu: B does nothing on the top page (stock Stadium 2 left for the main menu, "
        "which is gone); on the Minigame Master page it returns 2 (change page) and plays the "
        "B sound. "
        "0x87e13688 only uses t6 and v0, so t2 (the page) survives the call"
    ),
    "emulator: B on the top page leaves the screen as it is; B on the Minigame Master page "
    "goes back to the top page (docs/findings/ui.md)",
)
hook(
    "menu_exit_code",
    0x87E00330,
    "addiu $t6,$t6,-1",
    (
        "menu exit helper takes its return code from the caller (t6 - 1) instead of the constant "
        "255; its only caller is the patched dispatch below"
    ),
    "static: single jal to 0x87E00320 in the fragment; " + E,
    expect=[0x240E00FF],
)
hook(
    "menu_dispatch",
    0x87E00D0C,
    """
 nop
 lb $t6,644($a0)
 li $t7,3
 lw $t8,640($a0)
 subu $t7,$t7,$t6
 nop
 jal 0x87e00148
 sb $t7,8576($t8)
 nop
 b .+0x18
 lw $ra,20($sp)
 sll $t6,$v1,6
""",
    (
        "top menu choices 2 and 3 (were the quiz modes): 2 = change page (mode byte = 3 - page, "
        "redraw the top menu); 3 and 4 share one exit that returns choice*64-1 (191 = WHO'S THE "
        "BEST? hand-off, 255 = leave)"
    ),
    E,
)
hook(
    "menu_dispatch_table",
    0x87E1B4C0,
    [0x87E00D10, 0x87E00D38, 0x87E00D38],
    "jump table entries for choices 2, 3 and 4 point at the rewritten handlers",
    E,
    expect=[0x87E00D0C, 0x87E00D24, 0x87E00D3C],
)


def f(x):
    return struct.unpack(">I", struct.pack(">f", x))[0]


start = [(-284, 171, 0), (284, -171, 0), (284, -171, 0), (-284, 171, 0)]
final = [(-0.5, 68, -50), (-0.5, 12, -50), (-0.5, 12, -50), (-0.5, 68, -50)]
hook(
    "menu_button_start_positions",
    0x87E1973C,
    [f(v) for p in start for v in p],
    (
        "fly-in start positions of buttons 0..3: upper buttons (0 and 3) from the top left, lower "
        "buttons (1 and 2) from the bottom right"
    ),
    E,
)
hook(
    "menu_button_positions",
    0x87E1976C,
    [f(v) for p in final for v in p],
    "resting positions of buttons 0..3: one centred column, buttons 0 and 3 above, 1 and 2 below",
    E,
)
hook(
    "menu_help_table",
    0x87E197B4,
    [0, 2, 0, 0, 3, 0],
    (
        "help box for buttons 2 and 3: speaker 0 (the same as the mini-game buttons) with "
        "messages 2 and 3, expression 0; was speaker 1 (quiz host), expression 3"
    ),
    E,
    expect=[1, 2, 3, 1, 3, 3],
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


def hi(a):
    return ((a + 0x8000) >> 16) & 0xFFFF


def lo(a):
    return a - (hi(a) << 16)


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
    "quiz_entry_off",
    0x87E00100,
    "b .+0x48\n nop",
    S
    + (
        "the quiz start (only reachable from the removed quiz buttons and the quiz flow states "
        "5/6) now shows the top menu instead; this makes every quiz-only function dead (one of "
        "them holds the loader below)"
    ),
    PS,
    expect=[0x3C0387E2, 0x2463BA20],
)
SEL_LOADER = 0x87E18CD8  # dead quiz code (see ui.md), 60 words without relocation entries
hook(
    "sel_loader",
    SEL_LOADER,
    f"""
 addiu $sp,$sp,-24
 sw $ra,20($sp)
 sw $a0,24($sp)
 lui $a0,0x{SEL_BASE >> 16:x}
 ori $a0,$a0,0x{SEL_BASE & 0xFFFF:x}
 lui $a1,0x{SEL_ROM >> 16:x}
 ori $a1,$a1,0x{SEL_ROM & 0xFFFF:x}
 lui $a2,0x{(SEL_ROM + SEL_SIZE) >> 16:x}
 ori $a2,$a2,0x{(SEL_ROM + SEL_SIZE) & 0xFFFF:x}
 jal 0x80003f74
 move $a3,$zero
 lui $a0,0x{SEL_BASE >> 16:x}
 ori $a0,$a0,0x{SEL_BASE & 0xFFFF:x}
 jal 0x8007c1e0
 li $a1,0x{SEL_SIZE:x}
 jal 0x{SEL_INIT:x}
 lw $a0,24($sp)
 lw $ra,20($sp)
 jr $ra
 addiu $sp,$sp,24
""",
    S
    + (
        "loader in dead quiz code: read the select blob (ROM 0x%X, 0x%X bytes) to 0x%08X with the "
        "engine ROM reader 0x80003F74, invalidate the I-cache, call sel_init(widget)"
    )
    % (SEL_ROM, SEL_SIZE, SEL_BASE),
    P,
)
hook(
    "sel_init_call",
    0x87E06DDC,
    "jal 0x%x" % SEL_LOADER,
    S
    + (
        "select widget set-up calls the loader where it called an empty function (0x87E06D84), a0 "
        "= widget"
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

hook(
    "champion_parade_guard",
    0x87E14638,
    "bnez $a1,.+0x34\n lw $t6,8($a0)\n bne $t6,$v1,.-0xa0\n nop",
    (
        "Champion ceremony: the lookup that picks the next Pokemon the champion won with "
        "(cycling through the 18 species slots for one whose won flag is set) loops forever "
        "when there is none, e.g. a champion who won only Stadium 1 games (they credit no "
        "Stadium 2 Pokemon) and got the last tokens on the board. Stop after one full cycle "
        "and fall into the function's own no-match path (0x87E14648): the pedestal stays "
        "empty and the ceremony goes on"
    ),
    "emulator: the test 9 Champion ceremony that hung (seed 17611) goes on to 'Please play "
    "again!' and the players screen with this patch",
    expect=[0x50A0FFD9, 0x8C8E0008, 0x54A0000B, 0x8C8D0008],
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
