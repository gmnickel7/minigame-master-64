/*
 * Stadium 2 mini-game select screen, second page ("Stadium 1 games").
 *
 * Original code for this project.  This blob is linked at 0x807FF000 and is
 * copied there from the cartridge every time the select screen is set up
 * (by a short loader inside the menu fragment, see genhooks.py).  The menu
 * fragment calls it through the fixed entry points below, so their offsets
 * must never move.
 *
 * Register conventions at each call site are described in selpage.c.
 */
#include "selpage.h"

    .set noreorder
    .set noat
    .section .text.entry, "ax"
    .globl sel_table
sel_table:
    /* +0x00 */ j sel_init              /* a0 = select widget                */
    nop
    /* +0x08 */ j sel_icon              /* a0 = slot (0..11) -> sprite index  */
    nop
    /* +0x10 */ j sel_input_stub        /* a0 = buttons, s0 = widget          */
    nop
    /* +0x18 */ j sel_commit            /* a0 = widget                        */
    nop
    /* +0x20 */ j sel_reset_stub        /* a0 = widget, t6 = context          */
    nop
    /* +0x28 */ j sel_plate_stub        /* name plate draw, s2 = plate index  */
    nop
    /* +0x30 */ j sel_cursor_id         /* -> game id 0..20 under the cursor  */
    nop
    /* +0x38 */ j sel_goto              /* a0 = id, a1 = move cursor -> slot  */
    nop
    /* Tables the menu fragment reads directly; fixed addresses. */
    .balign 0x40
    .globl sel_nb_active
sel_nb_active:                          /* +0x40: u8[12][4] movement          */
    .space 48
    .globl sel_preview_active
sel_preview_active:                     /* +0x70: void *[12][2] previews      */
    .space 96

    .text
/*
 * Called in place of "lw t6,396(s0); move a1,v1" in the hand-pick handler
 * (fragment 0x87E076E0), with a0 = the buttons pressed this frame.  On
 * return the caller expects v1 = a1 = buttons and t6 = word at widget+396.
 * s0 (the widget) and sp survive the C call; ra was saved by the caller.
 */
    .globl sel_input_stub
sel_input_stub:
    addiu $sp, $sp, -24
    sw    $ra, 16($sp)
    jal   sel_input
    move  $a1, $s0
    move  $v1, $v0
    move  $a1, $v0
    lw    $t6, 396($s0)
    lw    $ra, 16($sp)
    jr    $ra
    addiu $sp, $sp, 24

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

/*
 * Called in place of "jal 0x8004D19C" (sprite draw) in the name plate loop
 * of fragment 0x87E0664C, with the draw's arguments in a0..a3 and the loop
 * index (0..11) in s2.  Draws the plate as before, then lets sel_plate()
 * add the page indicator after the last plate.  s0..s7 survive.
 */
    .globl sel_plate_stub
sel_plate_stub:
    addiu $sp, $sp, -24
    sw    $ra, 20($sp)
    jal   0x8004D19C
    sw    $zero, 16($sp)
    jal   sel_plate
    move  $a0, $s2
    lw    $ra, 20($sp)
    jr    $ra
    addiu $sp, $sp, 24
