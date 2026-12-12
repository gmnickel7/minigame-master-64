/*
 * Stadium 2 mini-game select screen with all 21 games: entry points and
 * the tables the menu fragment reads.
 *
 * Original code for this project.  This blob is linked at 0x807FF000 and is
 * copied there from the cartridge every time the select screen is set up
 * (by a short loader inside the menu fragment, see genhooks.py).  The menu
 * fragment calls it through the fixed entry points below and reads the
 * tables at fixed offsets (selpage.h), so none of them may move.
 */
#include "selpage.h"

    .set noreorder
    .set noat
    .section .text.entry, "ax"
    .globl sel_table
sel_table:
    /* +0x00 */ j sel_init              /* a0 = select widget                */
    nop
    /* +0x08 */ j sel_icon              /* a0 = slot (0..20) -> sprite index  */
    nop
    /* +0x10 */ j sel_fade_stub         /* name cross-fade, t0/t1 kept        */
    nop
    /* +0x18 */ j sel_names_draw        /* name plates into the plate image   */
    nop
    /* +0x20 */ j sel_reset_stub        /* a0 = widget, t6 = context          */
    nop
    /* +0x28 */ j sel_icon_clear        /* a0 = Gfx **, a1 = fill colour      */
    nop
    /* +0x30 */ j sel_cursor_id         /* -> game id 0..20 under the cursor  */
    nop
    /* +0x38 */ j sel_goto              /* a0 = id, a1 = move cursor -> slot  */
    nop
    /* Tables the menu fragment reads directly; fixed addresses. */
    .globl sel_nb
sel_nb:                                 /* +0x040: u8[21][4] movement         */
    .space OFF_PREVIEW - OFF_NB
    .globl sel_preview
sel_preview:                            /* +0x098: void *[21][2] previews     */
    .space S2_GAMES * 8                 /* Stadium 2: filled by sel_init      */
    /* Stadium 1 games: our own records (selpage.c s1_preview), fixed. */
    .set k, 0
    .rept S1_GAMES
    .word s1_preview + k * PREVIEW_RECORD
    .if S1_FIRST_ID + k == S1_PREVIEW_PAIR_ID
    .word s1_preview + S1_PREVIEW_PAIR_REC * PREVIEW_RECORD
    .else
    .word 0
    .endif
    .set k, k + 1
    .endr
    .org OFF_REST                       /* (an error if the table overran)     */
    .globl sel_rest
sel_rest:                               /* +0x140: f32[21][3] rest positions  */
    .space OFF_START - OFF_REST
    .globl sel_start
sel_start:                              /* +0x23C: f32[21][3] fly-in / exit   */
    .space OFF_TABLES_END - OFF_START

    .text
/*
 * Called in place of the name fade loop in the plate node's update
 * (fragment 0x87E05964); the code after the loop uses t0 and t1.
 */
    .globl sel_fade_stub
sel_fade_stub:
    addiu $sp, $sp, -32
    sw    $ra, 16($sp)
    sw    $t0, 20($sp)
    jal   sel_fade
    sw    $t1, 24($sp)
    lw    $t1, 24($sp)
    lw    $t0, 20($sp)
    lw    $ra, 16($sp)
    jr    $ra
    addiu $sp, $sp, 32

/*
 * Called in place of "lb t7,8579(t6)" in the select reset (0x87E07AD8).
 * The caller expects t7 = the starting cursor position and a0 unchanged.
 */
    .globl sel_reset_stub
sel_reset_stub:
    addiu $sp, $sp, -24
    sw    $ra, 16($sp)
    sw    $a0, 20($sp)
    jal   sel_reset
    nop
    move  $t7, $v0
    lw    $a0, 20($sp)
    lw    $ra, 16($sp)
    jr    $ra
    addiu $sp, $sp, 24
