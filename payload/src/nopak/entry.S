/*
 * "Expansion Pak required" screen: entry.  Original code for this project.
 *
 * The switcher installer (tables/s2_switcher_hooks.json) runs first thing on
 * every console boot.  On a console without the Expansion Pak it copies the
 * resident image to 0x80200000 instead of 0x807F0000 and jumps here
 * (0x80200018, image offset 0x2800 + 0x18).  Nothing of either game has run.
 */
    .set noreorder
    .set noat

    .section .text.entry, "ax"
    .globl nopak_header
nopak_header:
    .word   0x4E4F504B               /* +0x00 "NOPK" */
    .word   payload_end - nopak_header
    .word   0, 0, 0, 0
    .globl nopak_entry
nopak_entry:                         /* +0x18 */
    lui     $sp, 0x8028              /* own stack, well inside 4 MB; the boot
                                        code left interrupts off */
    j       nopak_main
     nop
