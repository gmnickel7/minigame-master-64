/*
 * Switcher entry table and the low-level pieces that cannot be written in C.
 * Original code for this project.
 *
 * The file starts with a fixed table of jumps so callers never depend on
 * where functions land inside the blob (see control_block.h).
 */
#include "switcher_state.h"
#include "n64hw.h"

    .set noreorder
    .set noat

#define STATE_AT(reg)  li reg, SWITCHER_STATE_ADDR
#define OWN_STACK      li $sp, SWITCHER_STACK_TOP - 0x20

/* Status while the switcher owns the machine: CU1 | FR, kernel mode,
 * interrupts off, normal exception vectors. */
#define SR_SWITCHER    0x24000000

    .section .text.entry, "ax"
    .globl switcher_table
switcher_table:
    j       switcher_cold_boot_entry      /* +0x00 */
     nop
    j       switcher_guest_call_entry     /* +0x08 */
     nop
    j       switcher_guest_return_entry   /* +0x10 */
     nop
    j       switcher_init_entry           /* +0x18 */
     nop
    /* +0x20: control block template, filled in by the builder */
    .globl switcher_template_cb
switcher_template_cb:
    .fill   0x80, 1, 0
    j       switcher_panic_entry          /* +0xA0 */
     nop
    .fill   0x18, 1, 0
    /* +0xC0: one EngineConfig per ENGINE_* value, filled in by the builder */
    .globl switcher_config
switcher_config:
    .fill   CFG_ENGINE_SIZE * ENGINE_COUNT, 1, 0

    .text

/* ---- entry points ------------------------------------------------------ */

/* void switcher_cold_boot(u32 engine)  -- never returns. */
    .globl switcher_cold_boot_entry
switcher_cold_boot_entry:
    mfc0    $t0, $12
    li      $t1, ~1
    and     $t0, $t0, $t1
    mtc0    $t0, $12                      /* interrupts off */
    nop
    nop
    OWN_STACK
    j       switcher_cold_boot_c
     nop

/* s32 switcher_guest_call(void)
 * Called like a function by the host.  The callee-saved registers and the
 * return address go into the switcher state; everything after that runs on
 * the switcher's own stack.  The C code only comes back here when nothing
 * was parked (v0 < 0).  A successful call "returns" from switcher_resume. */
    .globl switcher_guest_call_entry
switcher_guest_call_entry:
    STATE_AT($t0)
    sw      $s0, ST_GPR + 0($t0)
    sw      $s1, ST_GPR + 4($t0)
    sw      $s2, ST_GPR + 8($t0)
    sw      $s3, ST_GPR + 12($t0)
    sw      $s4, ST_GPR + 16($t0)
    sw      $s5, ST_GPR + 20($t0)
    sw      $s6, ST_GPR + 24($t0)
    sw      $s7, ST_GPR + 28($t0)
    sw      $gp, ST_GPR + 32($t0)
    sw      $sp, ST_GPR + 36($t0)
    sw      $fp, ST_GPR + 40($t0)
    sw      $ra, ST_GPR + 44($t0)
    mfc0    $t1, $12
    sw      $t1, ST_SR($t0)
    OWN_STACK
    jal     switcher_guest_call_c
     nop
    STATE_AT($t0)
    lw      $t1, ST_SR($t0)
    lw      $ra, ST_GPR + 44($t0)
    lw      $sp, ST_GPR + 36($t0)
    mtc0    $t1, $12
    nop
    jr      $ra
     nop

/* void switcher_guest_return(void)  -- never returns to the guest. */
    .globl switcher_guest_return_entry
switcher_guest_return_entry:
    mfc0    $t0, $12
    li      $t1, ~1
    and     $t0, $t0, $t1
    mtc0    $t0, $12
    nop
    nop
    OWN_STACK
    j       switcher_guest_return_c
     nop

/* u32 switcher_init(void)
 * Called once per console boot, right after the resident image was copied
 * into RAM: by the installer in the base game's entry stub (no stack yet,
 * interrupts off), or by an engine payload from thread code.  The caller's
 * sp and ra are kept in two slots at the top of the switcher's stack. */
    .globl switcher_init_entry
switcher_init_entry:
    li      $t0, SWITCHER_STACK_TOP - 0x20
    sw      $ra, 0x18($t0)
    sw      $sp, 0x1C($t0)
    move    $sp, $t0
    jal     switcher_init_c
     nop
    lw      $ra, 0x18($sp)
    lw      $sp, 0x1C($sp)
    jr      $ra
     nop

/* void switcher_panic(u32 code, u32 arg)  -- never returns. */
    .globl switcher_panic_entry
switcher_panic_entry:
    mfc0    $t0, $12
    li      $t1, ~1
    and     $t0, $t0, $t1
    mtc0    $t0, $12
    nop
    nop
    OWN_STACK
    j       switcher_panic_c
     nop

/* ---- small helpers ----------------------------------------------------- */

/* u32 switcher_irq_off(void): clear IE, return the previous Status. */
    .globl switcher_irq_off
switcher_irq_off:
    mfc0    $v0, $12
    li      $t0, ~1
    and     $t0, $v0, $t0
    mtc0    $t0, $12
    nop
    nop
    jr      $ra
     nop

/* void switcher_set_sr(u32 sr) */
    .globl switcher_set_sr
switcher_set_sr:
    mtc0    $a0, $12
    nop
    nop
    jr      $ra
     nop

/* void switcher_mark_parked(void): does nothing.  Called when the host's
 * RAM has been copied and nothing of it has been overwritten yet; emulator
 * tests put a breakpoint here to hash the low 4 MB. */
    .globl switcher_mark_parked
switcher_mark_parked:
    jr      $ra
     nop

/* u32 switcher_count(void): the CPU's free-running counter. */
    .globl switcher_count
switcher_count:
    mfc0    $v0, $9
    jr      $ra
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

/* void switcher_inval_icache_range(u32 start, u32 len): Hit_Invalidate_I on
 * every line of [start, start + len).  The index flush below already empties
 * the whole cache; this one names the addresses, which is what Project64's
 * recompiler needs to drop code it compiled there (it maps each hit op to its
 * own line and an index op to 0x80000000 + index).  See emulators.md. */
    .globl switcher_inval_icache_range
switcher_inval_icache_range:
    beqz    $a1, 2f
     addu   $t1, $a0, $a1
    li      $t2, ~(ICACHE_LINE - 1)
    and     $t0, $a0, $t2
1:  cache   0x10, 0($t0)                  /* Hit_Invalidate_I */
    addiu   $t0, $t0, ICACHE_LINE
    sltu    $at, $t0, $t1
    bnez    $at, 1b
     nop
2:  jr      $ra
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

/* ---- CPU state --------------------------------------------------------- */

#define SAVE_CP0(reg, slot)     mfc0 $t0, reg ; sw $t0, ST_CP0 + 4 * slot($a0)
#define LOAD_CP0(reg, slot)     lw $t0, ST_CP0 + 4 * slot($a0) ; mtc0 $t0, reg

/* sdc1/ldc1 on odd registers are written as words: the assembler runs in
 * the 32-bit FPU model and would refuse them. */
#define SDC1(n, off, base)      .word (0x3D << 26) | (base << 21) | (n << 16) | (off)
#define LDC1(n, off, base)      .word (0x35 << 26) | (base << 21) | (n << 16) | (off)
#define REG_A0 4

/* void switcher_save_cpu(SwitcherState *st)
 * Interrupts must be off.  Saves the system-control registers, all 32 TLB
 * entries and all 32 floating-point registers (as 64-bit values, whatever
 * the host's FR setting is). */
    .globl switcher_save_cpu
switcher_save_cpu:
    SAVE_CP0($0, ST_CP0_INDEX)
    SAVE_CP0($2, ST_CP0_ENTRYLO0)
    SAVE_CP0($3, ST_CP0_ENTRYLO1)
    SAVE_CP0($4, ST_CP0_CONTEXT)
    SAVE_CP0($5, ST_CP0_PAGEMASK)
    SAVE_CP0($6, ST_CP0_WIRED)
    SAVE_CP0($9, ST_CP0_COUNT)
    SAVE_CP0($10, ST_CP0_ENTRYHI)
    SAVE_CP0($11, ST_CP0_COMPARE)
    SAVE_CP0($13, ST_CP0_CAUSE)
    SAVE_CP0($14, ST_CP0_EPC)
    SAVE_CP0($18, ST_CP0_WATCHLO)
    SAVE_CP0($19, ST_CP0_WATCHHI)
    SAVE_CP0($30, ST_CP0_ERROREPC)
    SAVE_CP0($16, ST_CP0_CONFIG)

    move    $t1, $zero
    addiu   $t2, $a0, ST_TLB
    li      $t3, 32
1:  mtc0    $t1, $0
    nop
    tlbr
    nop
    nop
    mfc0    $t0, $5
    sw      $t0, 0($t2)
    mfc0    $t0, $10
    sw      $t0, 4($t2)
    mfc0    $t0, $2
    sw      $t0, 8($t2)
    mfc0    $t0, $3
    sw      $t0, 12($t2)
    addiu   $t1, $t1, 1
    bne     $t1, $t3, 1b
     addiu  $t2, $t2, 16
    LOAD_CP0($0, ST_CP0_INDEX)            /* tlbr overwrote these */
    LOAD_CP0($2, ST_CP0_ENTRYLO0)
    LOAD_CP0($3, ST_CP0_ENTRYLO1)
    LOAD_CP0($5, ST_CP0_PAGEMASK)
    LOAD_CP0($10, ST_CP0_ENTRYHI)

    mfc0    $t3, $12
    li      $t0, SR_SWITCHER
    mtc0    $t0, $12
    nop
    nop
    cfc1    $t0, $31
    sw      $t0, ST_FCSR($a0)
    .set    push
    .set    noreorder
    .irp    n, 0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26, 27, 28, 29, 30, 31
    SDC1(\n, ST_FPR + 8 * \n, REG_A0)
    .endr
    .set    pop
    mtc0    $t3, $12
    nop
    nop
    jr      $ra
     nop

/* void switcher_resume(SwitcherState *st, s32 result)  -- never returns here.
 * Puts back everything switcher_save_cpu and switcher_guest_call_entry
 * saved, then returns to the host's caller of switcher_guest_call with
 * v0 = result and the host's own Status (interrupts on again). */
    .globl switcher_resume
switcher_resume:
    li      $t0, SR_SWITCHER
    mtc0    $t0, $12
    nop
    nop
    .irp    n, 0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26, 27, 28, 29, 30, 31
    LDC1(\n, ST_FPR + 8 * \n, REG_A0)
    .endr
    lw      $t0, ST_FCSR($a0)
    ctc1    $t0, $31

    move    $t1, $zero
    addiu   $t2, $a0, ST_TLB
    li      $t3, 32
1:  lw      $t0, 0($t2)
    mtc0    $t0, $5
    lw      $t0, 4($t2)
    mtc0    $t0, $10
    lw      $t0, 8($t2)
    mtc0    $t0, $2
    lw      $t0, 12($t2)
    mtc0    $t0, $3
    mtc0    $t1, $0
    nop
    tlbwi
    nop
    nop
    addiu   $t1, $t1, 1
    bne     $t1, $t3, 1b
     addiu  $t2, $t2, 16

    LOAD_CP0($0, ST_CP0_INDEX)
    LOAD_CP0($2, ST_CP0_ENTRYLO0)
    LOAD_CP0($3, ST_CP0_ENTRYLO1)
    LOAD_CP0($4, ST_CP0_CONTEXT)
    LOAD_CP0($5, ST_CP0_PAGEMASK)
    LOAD_CP0($6, ST_CP0_WIRED)
    LOAD_CP0($10, ST_CP0_ENTRYHI)
    LOAD_CP0($14, ST_CP0_EPC)
    LOAD_CP0($18, ST_CP0_WATCHLO)
    LOAD_CP0($19, ST_CP0_WATCHHI)
    LOAD_CP0($30, ST_CP0_ERROREPC)
    /* Time stands still for the host while it is parked: the counter goes
     * back to where it was.  Writing Compare also drops a timer interrupt
     * left pending by the guest. */
    lw      $t1, ST_CP0 + 4 * ST_CP0_COUNT($a0)
    mtc0    $t1, $9
    lw      $t2, ST_CP0 + 4 * ST_CP0_COMPARE($a0)
    mtc0    $t2, $11
    lw      $t0, ST_CP0 + 4 * ST_CP0_CAUSE($a0)
    andi    $t3, $t0, 0x0300              /* the two software interrupt bits */
    mtc0    $t3, $13
    /* A timer interrupt that was pending when the host parked would be
     * lost; make it fire again right after the return. */
    andi    $t0, $t0, 0x8000
    beqz    $t0, 2f
     addiu  $t1, $t1, 0x200
    mtc0    $t1, $11
2:
    move    $v0, $a1
    lw      $s0, ST_GPR + 0($a0)
    lw      $s1, ST_GPR + 4($a0)
    lw      $s2, ST_GPR + 8($a0)
    lw      $s3, ST_GPR + 12($a0)
    lw      $s4, ST_GPR + 16($a0)
    lw      $s5, ST_GPR + 20($a0)
    lw      $s6, ST_GPR + 24($a0)
    lw      $s7, ST_GPR + 28($a0)
    lw      $gp, ST_GPR + 32($a0)
    lw      $sp, ST_GPR + 36($a0)
    lw      $fp, ST_GPR + 40($a0)
    lw      $ra, ST_GPR + 44($a0)
    lw      $t0, ST_SR($a0)
    .globl switcher_resume_done
switcher_resume_done:                     /* tests put a breakpoint here */
    mtc0    $t0, $12
    nop
    nop
    jr      $ra
     nop

/* void switcher_jump_to_engine(u32 entry)  -- never returns.
 * Puts the CPU in the state the boot code (IPL3, CIC-6103) hands to a game
 * and jumps to the engine entry.  Both engines' entry stubs only clear .bss
 * and set their own stack, so the register values matter only to be tidy;
 * libultra reads its boot parameters from low memory (0x80000300..), which
 * the caller has already set. */
    .globl switcher_jump_to_engine
switcher_jump_to_engine:
    li      $t0, 0x34000000               /* CU1 | CU0 | FR, interrupts off */
    mtc0    $t0, $12
    mtc0    $zero, $13                    /* Cause */
    mfc0    $t0, $9
    addiu   $t0, $t0, -1
    mtc0    $t0, $11                      /* Compare: drops a pending timer
                                             interrupt, next match is far away */
    mtc0    $zero, $18                    /* WatchLo */
    nop
    ctc1    $zero, $31                    /* FCSR */
    li      $s3, 0                        /* ROM type: cartridge */
    li      $s4, 1                        /* TV type: NTSC */
    li      $s5, 0                        /* reset type: cold */
    li      $s6, 0x78                     /* CIC-6103 seed byte */
    li      $s7, 0
    move    $t0, $a0
    li      $sp, 0xA4001FF0               /* where IPL3 leaves it */
    move    $ra, $zero
    jr      $t0
     nop

/* ---- debug trigger (see switcher_debug.c) ------------------------------ */

/* Replaces the `jal` to Stadium 2's pool-state push at the top of its
 * mini-game launcher loop (0x80072994).  a0 = pool tag, sp = the launcher's
 * frame, whose `next` variable is at 92(sp). */
    .globl switcher_debug_s2_hook
switcher_debug_s2_hook:
    addiu   $sp, $sp, -24
    sw      $ra, 20($sp)
    sw      $a0, 16($sp)
    jal     switcher_debug_s2
     addiu  $a0, $sp, 92 + 24
    lw      $a0, 16($sp)
    lw      $ra, 20($sp)
    j       0x80002B44
     addiu  $sp, $sp, 24
