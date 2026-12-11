/*
 * Switcher entry table and the low-level pieces that cannot be written in C.
 * Original code for this project.
 *
 * The file starts with a fixed table of jumps so callers never depend on
 * where functions land inside the blob (see control_block.h).
 */
#include "control_block.h"
#include "n64hw.h"

    .set noreorder
    .set noat

    .section .text.entry, "ax"
    .globl switcher_table
switcher_table:
    j       switcher_cold_boot_entry      /* +0x00 */
     nop
    j       switcher_guest_call_entry     /* +0x08 */
     nop
    j       switcher_guest_return_entry   /* +0x10 */
     nop
    j       switcher_init                 /* +0x18 */
     nop
    /* +0x20: control block template, filled in by the builder */
    .globl switcher_template_cb
switcher_template_cb:
    .fill   0x80, 1, 0

    .text

/* void switcher_cold_boot_entry(u32 engine)  -- never returns.
 * Moves to the private stack with interrupts off, then runs the C code. */
    .globl switcher_cold_boot_entry
switcher_cold_boot_entry:
    mfc0    $t0, $12
    li      $t1, ~1
    and     $t0, $t0, $t1
    mtc0    $t0, $12                      /* interrupts off */
    nop
    nop
    li      $sp, SWITCHER_STACK_TOP
    j       switcher_cold_boot
     addiu  $sp, $sp, -0x20

/* Not implemented yet: park the host, run a guest, resume. */
    .globl switcher_guest_call_entry
switcher_guest_call_entry:
    jr      $ra
     li     $v0, -1

    .globl switcher_guest_return_entry
switcher_guest_return_entry:
1:  b       1b
     nop

/* void switcher_flush_dcache(void): write back and invalidate every line. */
    .globl switcher_flush_dcache
switcher_flush_dcache:
    li      $t0, KSEG0
    li      $t1, KSEG0 + DCACHE_SIZE
1:  cache   0x01, 0($t0)                  /* Index_Writeback_Invalidate_D */
    addiu   $t0, $t0, DCACHE_LINE
    bne     $t0, $t1, 1b
     nop
    jr      $ra
     nop

/* void switcher_flush_icache(void): invalidate every line. */
    .globl switcher_flush_icache
switcher_flush_icache:
    li      $t0, KSEG0
    li      $t1, KSEG0 + ICACHE_SIZE
1:  cache   0x00, 0($t0)                  /* Index_Invalidate_I */
    addiu   $t0, $t0, ICACHE_LINE
    bne     $t0, $t1, 1b
     nop
    jr      $ra
     nop

/* void switcher_jump_to_engine(void)  -- never returns.
 * Puts the CPU in the state the boot code (IPL3, CIC-6103) hands to a game
 * and jumps to the engine entry.  Both engines' entry stubs only clear .bss
 * and set their own stack, so the register values matter only to be tidy;
 * libultra reads its boot parameters from low memory (0x80000300..), which
 * switcher_cold_boot has already set. */
    .globl switcher_jump_to_engine
switcher_jump_to_engine:
    li      $t0, 0x34000000               /* CU1 | CU0 | FR, interrupts off */
    mtc0    $t0, $12
    mtc0    $zero, $13                    /* Cause */
    mtc0    $zero, $11                    /* Compare: clears a pending timer interrupt */
    mtc0    $zero, $18                    /* WatchLo */
    nop
    ctc1    $zero, $31                    /* FCSR */
    li      $s3, 0                        /* ROM type: cartridge */
    li      $s4, 1                        /* TV type: NTSC */
    li      $s5, 0                        /* reset type: cold */
    li      $s6, 0x78                     /* CIC-6103 seed byte */
    li      $s7, 0
    li      $t0, ENGINE_ENTRY
    li      $sp, 0xA4001FF0               /* where IPL3 leaves it */
    move    $ra, $zero
    jr      $t0
     nop
