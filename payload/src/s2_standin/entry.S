/*
 * TEST ONLY: stand-in for the switcher, used by tools/s2_testrom.py to test
 * the Stadium 2 payload on a Stadium 2-only ROM.  It has the switcher's
 * entry table (control_block.h) but never switches engines.  It is never
 * part of a release build.  Original code for this project.
 */
#include "control_block.h"

    .set noreorder
    .set noat

    .section .text.entry, "ax"
    .globl standin_table
standin_table:
    j       standin_cold_boot             /* +0x00 SWITCHER_COLD_BOOT    */
     nop
    j       standin_guest_call            /* +0x08 SWITCHER_GUEST_CALL   */
     nop
    j       standin_guest_return          /* +0x10 SWITCHER_GUEST_RETURN */
     nop
    j       standin_init                  /* +0x18 SWITCHER_INIT         */
     nop
    /* +0x20: control block template (0x80 bytes) */
    .globl standin_template_cb
standin_template_cb:
    .word   CB_MAGIC
    .half   CB_VERSION, 0x80
    .fill   0x78, 1, 0
    /* +0xA0 SWITCHER_PANIC */
    j       standin_panic
     nop
    .fill   0x18, 1, 0
    /* +0xC0: test configuration, filled in by tools/s2_testrom.py */
    .globl standin_config
standin_config:
    .fill   0x20, 1, 0

    .text
    .globl standin_cold_boot
standin_cold_boot:
1:  b       1b
     nop
    .globl standin_panic
standin_panic:
1:  b       1b
     nop
