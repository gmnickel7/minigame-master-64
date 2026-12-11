/*
 * Stadium 1 payload: fixed jump table.  tables/s1_hooks.json refers to the
 * functions by symbol, but the table keeps the first bytes of the payload
 * recognisable and gives tests stable addresses.
 * Original code for this project.
 */
#include "s1.h"

    .set noreorder
    .set noat

    .section .text.entry, "ax"
    .globl s1_payload_table
s1_payload_table:
    j       s1_state_hook            /* +0x00 */
     nop
    j       s1_selector_hook         /* +0x08 */
     nop
    j       s1_dma_hook              /* +0x10 */
     nop
    .word   0x53314D47               /* +0x18  "S1MG" */
    .word   payload_end - s1_payload_table
