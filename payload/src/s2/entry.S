/*
 * Stadium 2 payload: entry point and the hook trampolines that have to be
 * written in assembly because they are entered in the middle of engine
 * functions.  Original code for this project.
 *
 * Every trampoline is the target of one entry in tables/s2_hooks.json; the
 * comment above each says which, and what the register state is there.
 */
#include "s2.h"

    .set noreorder
    .set noat

/* ------------------------------------------------------------------------
 * Payload entry.  The boot hook (tables/s2_hooks.json, "s2_bootstrap")
 * jumps to slot 0 on every boot of the Stadium 2 engine (not a call: ra
 * still points into Game_Thread), right after the engine's own game-thread
 * init has run and the resident image is known to be in place.
 * ---------------------------------------------------------------------- */
    .section .text.entry, "ax"
/* Fixed jump table: tables/s2_hooks.json refers to these slots by address,
 * so the hook table does not depend on where the functions land. */
    .globl s2_payload_table
s2_payload_table:
    j       s2_payload_start         /* +0x00  bootstrap -> here            */
     nop
    j       s2_launcher_hook         /* +0x08  hook s2_launcher             */
     nop
    j       s2_guest_setup           /* +0x10  hook s2_guest_setup          */
     nop
    j       s2_post_game_hook        /* +0x18  hook s2_post_game            */
     nop
    j       s2_host_dispatch         /* +0x20  hook s2_host_dispatch        */
     nop
    j       s2_capture_hook          /* +0x28  hook s2_capture_result       */
     nop
    j       s2_award_guard           /* +0x30  hook s2_award_guard          */
     nop
    .word   0x53324D47               /* +0x38  "S2MG": payload is present   */
    .word   payload_end - s2_payload_table
    j       s2_champ_count_hook      /* +0x40  hook s2_champ_count          */
     nop
    j       s2_champ_record_hook     /* +0x48  hook s2_champ_record         */
     nop
    j       s2_champ_step_hook       /* +0x50  hook s2_champ_roulette_step  */
     nop
    j       s2_champ_roulette_played /* +0x58  hook s2_champ_roulette_test  */
     nop
    j       s2_champ_random_hook     /* +0x60  hook s2_champ_random         */
     nop
    j       s2_quiz_text_hook        /* +0x68  hooks s2_quiz_title_1..3     */
     nop
    j       s2_champ_com_walk        /* +0x70  hook s2_champ_com_walk       */
     nop
    j       s2_return_menu_hook      /* +0x78  hook s2_return_menu          */
     nop
    j       s2_boot_logo_hook        /* +0x80  hook s2_boot_logo            */
     nop
    j       s2_guest_bgm             /* +0x88  hooks s2_guest_bgm_after_banner_1..2
                                                (tables/s2_audio_hooks.json) */
     nop
    j       s2_menu_pos              /* +0x90  hook menu_show_positions         */
     nop
    j       s2_menu_nav              /* +0x98  hook menu_input_dpad             */
     nop
    j       s2_menu_confirm          /* +0xA0  hook menu_input_confirm          */
     nop
    j       s2_menu_choice           /* +0xA8  hook menu_dispatch               */
     nop
    j       s2_menu_restore          /* +0xB0  hook menu_restore                */
     nop
    j       s2_sel_loader            /* +0xB8  hook sel_init_call               */
     nop
    j       s2_quiz_file             /* +0xC0  hook quiz_file (module 0x8AB)    */
     nop
    .org    0xC8
/* Help box per top-menu button id 0..7: speaker, message, expression
 * (s2_menu.c; read by the fragment through hook menu_help_table_ptr).
 * Messages 0..3 are strings 38..41 of message file 50.  WHO'S THE BEST?,
 * QUIZ FOR ALL and the question sets share message 3; s2_menu.c points it
 * at the highlighted button's own text (help_text_for). */
    .globl s2_menu_help
s2_menu_help:                         /* +0xC8 */
    .word   0, 0, 0                   /* PLAY A MINI-GAME                    */
    .word   0, 1, 0                   /* MINI-GAME CHAMPION                  */
    .word   0, 2, 0                   /* MINIGAME MASTER                     */
    .word   0, 3, 0                   /* WHO'S THE BEST? (see above)         */
    .word   1, 3, 3                   /* QUIZ FOR ALL: Stadium 2's own entry */
    .word   1, 3, 3                   /* STADIUM 2 QUIZ (string 41)          */
    .word   0, 0, 0                   /* (no button 6)                       */
    .word   1, 3, 3                   /* GEN 1 QUIZ (string 49)              */
    .org    0x128
    j       s2_cer_lookup            /* +0x128 hook s2_cer_lookup           */
     nop
    j       s2_jynx_load             /* +0x130 hooks s2_jynx_load_*: a1 = player */
     move   $a1, $s2
    j       s2_jynx_model            /* +0x138 hooks s2_jynx_model_*: a3 = player */
     move   $a3, $s2
    j       s2_jynx_portrait         /* +0x140 hook s2_jynx_portrait: a2 = player */
     move   $a2, $s2
    .org    0x148
    j       s2_rare_menu_frame       /* +0x148 hook rare_menu_frame         */
     nop
    j       s2_rare_menu_exit        /* +0x150 hook rare_menu_exit          */
     nop
    .org    0x160
    j       s2_scizor_setup          /* +0x160 hook s2_scizor_setup
                                                (tables/s2_scizor_hooks.json) */
     nop
    j       s2_pichu_setup           /* +0x168 hook s2_pichu_setup
                                                (tables/s2_pichu_hooks.json) */
     nop
    j       s2_pichu_load            /* +0x170 hook s2_pichu_load: a1 = player */
     lw     $a1, 0xCC($sp)
    j       s2_pichu_model           /* +0x178 hook s2_pichu_model: a3 = player */
     lw     $a3, 0xCC($sp)
    j       s2_pichu_anim            /* +0x180 hooks s2_pichu_anim_* */
     nop
    j       s2_pichu_frame           /* +0x188 hook s2_pichu_frame */
     lw     $t5, 8($a3)               /* displaced */
    j       s2_pichu_run             /* +0x190 hook s2_pichu_run */
     nop
    j       s2_swap_run              /* +0x198 hooks s2_swap_run_*
                                                (tables/s2_swap_hooks.json) */
     nop
    j       s2_swap_load             /* +0x1A0 hooks s2_swap_load_* */
     nop
    j       s2_swap_model            /* +0x1A8 hooks s2_swap_model_* */
     nop
    j       s2_tiebreak_setup        /* +0x1B0 hook s2_tiebreak_setup
                                                (tables/s2_quiz_hooks.json) */
     nop
    j       s2_swap_anim             /* +0x1B8 hooks s2_swap_anim_* */
     nop

    .text

/* ------------------------------------------------------------------------
 * Hook "menu_show_positions": the top menu's show loop (0x87E01BF4) calls
 * here instead of indexing the fragment's four-entry position tables.
 * s4 = button id 0..4.  Sets s3 = fly-in start, s6 = resting position
 * (3 floats each).
 * ---------------------------------------------------------------------- */
    .globl s2_menu_pos
s2_menu_pos:
    sll     $t0, $s4, 3
    sll     $t1, $s4, 2
    addu    $t0, $t0, $t1                 /* 12 * id */
    la      $t1, s2_menu_start
    addu    $s3, $t1, $t0
    la      $t1, s2_menu_rest
    jr      $ra
     addu   $s6, $t1, $t0

/* ------------------------------------------------------------------------
 * Hook "sel_init_call": the select widget's set-up calls here (a0 = widget).
 * Read the select-page blob from the cartridge to its RAM, invalidate the
 * I-cache over it and run its set-up.  (Was in dead quiz code of the menu
 * fragment; the quiz is back, so it lives here now.)
 * ---------------------------------------------------------------------- */
#define SEL_BASE 0x807FF000
#define SEL_ROM  0x3FEE000
#define SEL_SIZE 0x1000
    .globl s2_sel_loader
s2_sel_loader:
    addiu   $sp, $sp, -24
    sw      $ra, 20($sp)
    sw      $a0, 24($sp)
    li      $a0, SEL_BASE
    li      $a1, SEL_ROM
    li      $a2, SEL_ROM + SEL_SIZE
    jal     s2_rom_read
     move   $a3, $zero
    li      $a0, SEL_BASE
    jal     osInvalICache
     li     $a1, SEL_SIZE
    jal     SEL_BASE
     lw     $a0, 24($sp)
    lw      $ra, 20($sp)
    jr      $ra
     addiu  $sp, $sp, 24

s2_payload_start:
    la      $t0, payload_load_end
    la      $t1, payload_end
1:  beq     $t0, $t1, 2f
     nop
    sw      $zero, 0($t0)
    b       1b
     addiu  $t0, $t0, 4
2:  j       s2_payload_init          /* C; returns to Game_Thread */
     nop

/* ------------------------------------------------------------------------
 * Hook "s2_guest_setup": replaces `jal func_80072030` on the launcher's demo
 * path (0x80072950).  a0 = ctx, a1 = human mask, a2 = 0; the launcher's
 * `next` is at 92(sp) and has just been set to a demo game.
 *   guest: put the requested mode, COM level, human mask and game in place,
 *          then run the engine's player set-up with the requested mask.
 *   host : unchanged behaviour (the demo path is not reachable in this ROM).
 * ---------------------------------------------------------------------- */
    .globl s2_guest_setup
s2_guest_setup:
    lui     $t0, %hi(s2_role)
    lbu     $t1, %lo(s2_role)($t0)
    beqz    $t1, 1f
     nop
    lui     $t0, %hi(s2_guest_game)
    lbu     $t1, %lo(s2_guest_game)($t0)
    sw      $t1, 92($sp)
    lui     $t0, %hi(s2_guest_mode)
    lbu     $t1, %lo(s2_guest_mode)($t0)
    sb      $t1, CTX_MODE($a0)
    lui     $t0, %hi(s2_guest_level)
    lbu     $t1, %lo(s2_guest_level)($t0)
    sb      $t1, CTX_COM_LEVEL($a0)
    lui     $t0, %hi(s2_guest_mask)
    lbu     $a1, %lo(s2_guest_mask)($t0)
    sb      $a1, CTX_HUMAN_MASK($a0)
1:  j       s2_minigame_player_setup
     nop

/* ------------------------------------------------------------------------
 * Hooks "s2_guest_bgm_after_banner_1/2" (tables/s2_audio_hooks.json): the
 * two `jal` of the shared mini-game library's result banner (module 0x87F)
 * that start the after-banner music (music id 0x50, sequence 119) 120
 * frames after the banner or when A is pressed.  a0 = music id (set in the
 * delay slot).
 *   guest: no music.  The game is about to end and hand back to the other
 *          engine; natively this music carries on into the next Stadium 2
 *          screen, here it would be cut after half a second by the engine
 *          switch (heard as a stray piece of the wrong song before the host's
 *          own results).
 *   host : the engine's music function, unchanged.
 * ---------------------------------------------------------------------- */
    .globl s2_guest_bgm
s2_guest_bgm:
    lui     $t0, %hi(s2_role)
    lbu     $t0, %lo(s2_role)($t0)
    bnez    $t0, 1f
     nop
    j       s2_bgm_play
     nop
1:  jr      $ra
     nop

/* ------------------------------------------------------------------------
 * Hook "s2_post_game": the first two instructions of func_800723FC
 * (0x800723FC) become a jump here.  a0 = value the game returned,
 * a1 = &next.
 *   guest: remember the return value and leave the launcher (next = 255).
 *   host : run the two displaced instructions and continue in the original.
 * ---------------------------------------------------------------------- */
    .globl s2_post_game_hook
s2_post_game_hook:
    lui     $t0, %hi(s2_role)
    lbu     $t0, %lo(s2_role)($t0)
    bnez    $t0, 1f
     nop
    lui     $a3, %hi(gMiniCtx)                 /* displaced */
    j       s2_minigame_post_game + 8
     addiu  $a3, $a3, %lo(gMiniCtx)            /* displaced */
1:  j       s2_guest_post_game         /* (ret, &next): s2_faceoff.c */
     nop

/* ------------------------------------------------------------------------
 * Hook "s2_award_guard": replaces `jal func_800723C4` inside func_800723FC
 * (0x80072600).  The original credits the winner's Pokemon for the game in
 * ctx+0x2183 through a table that only has entries for games 0..11; for any
 * other id it would follow a pointer that is not there.  A Stadium 1 game
 * has no Stadium 2 Pokemon to credit: count its win for the ceremony
 * instead (s2_credit_s1, s2_ceremony.c).
 * ---------------------------------------------------------------------- */
    .globl s2_award_guard
s2_award_guard:
    lui     $t0, %hi(gMiniCtx + CTX_GAME)
    lbu     $t0, %lo(gMiniCtx + CTX_GAME)($t0)
    sltiu   $t0, $t0, S2_NATIVE_GAMES
    beqz    $t0, 2f
     lui    $t0, %hi(s2_foreign_active)
    lbu     $t0, %lo(s2_foreign_active)($t0)
    bnez    $t0, 1f
     nop
    j       func_800723C4
     nop
1:  jr      $ra
     nop
2:  j       s2_credit_s1
     nop

/* ------------------------------------------------------------------------
 * Hook "s2_host_dispatch": the launcher's dispatch reaches 0x800729B0 when
 * `next` is not -1..11; that site becomes a jump here.  s2 = ctx,
 * s3 = &next, t7 = next.  All of the launcher's saved registers must
 * survive.
 *   254     : the original results case (0x800729E4 with a0 = ctx).
 *   12..20  : a Stadium 1 game, run through the switcher (s2_host.c).
 *   191     : WHO'S THE BEST? on the new menu: start Stadium 1's mode
 *             (s2_host.c); if that cannot happen, next = -1 (menu again).
 *   other   : nothing, as in the original (0x8007300C).
 * ---------------------------------------------------------------------- */
    .globl s2_host_dispatch
s2_host_dispatch:
    li      $at, NEXT_RESULTS
    bne     $t7, $at, 1f
     move   $a0, $s2
    j       0x800729E4
     nop
1:  li      $at, NEXT_FACEOFF
    bne     $t7, $at, 3f
     move   $a0, $s2
    jal     s2_guest_faceoff_only      /* (ctx, &next): s2_faceoff.c */
     move   $a1, $s3
    j       0x8007300C
     nop
3:  li      $at, NEXT_WHOS_THE_BEST
    bne     $t7, $at, 2f
     move   $a0, $s2
    jal     s2_host_whos_the_best      /* (ctx, &next); returns only on failure */
     move   $a1, $s3
    j       0x8007300C
     nop
2:  move    $a0, $t7
    move    $a1, $s2
    jal     s2_host_run_foreign
     move   $a2, $s3
    j       0x8007300C
     nop

/* ------------------------------------------------------------------------
 * Hook "s2_capture_result": the first two instructions of the shared
 * mini-game library's result function (module 0x87F, +0xA098) become a jump
 * here.  Every mini-game calls it with one won/lost flag per player:
 * a0 = game object, a1 = ctx, a3 = player 1, 16/20/24(sp) = players 2..4.
 * Record the flags, then run the displaced instructions and continue in the
 * module, wherever the engine loaded it.
 * ---------------------------------------------------------------------- */
    .globl s2_capture_hook
s2_capture_hook:
    lw      $t0, 16($sp)
    lw      $t1, 20($sp)
    lw      $t2, 24($sp)
    addiu   $sp, $sp, -48
    sw      $ra, 44($sp)
    sw      $a0, 24($sp)
    sw      $a1, 28($sp)
    sw      $a2, 32($sp)
    sw      $a3, 36($sp)
    sw      $t2, 16($sp)               /* 5th argument */
    move    $a1, $a3
    move    $a2, $t0
    jal     s2_capture_result          /* (obj, w1, w2, w3, w4) */
     move   $a3, $t1
    lui     $a0, 0x87F1
    jal     s2_resolve_fragment_ptr    /* loaded address of 0x87F0A0A0 */
     addiu  $a0, $a0, (0xA0A0 - 0x10000)
    lw      $ra, 44($sp)
    lw      $a0, 24($sp)
    lw      $a1, 28($sp)
    lw      $a2, 32($sp)
    lw      $a3, 36($sp)
    addiu   $sp, $sp, 48
    addiu   $sp, $sp, -128             /* displaced */
    jr      $v0
     sw     $ra, 28($sp)               /* displaced */

/* ------------------------------------------------------------------------
 * Hook "s2_quiz_file" (tables/s2_quiz_hooks.json): the quiz module 0x8AB's
 * call that reads its question file, func_8000484C(start, end, 1, 1) at
 * +0x56B8, comes here with the original arguments.  Quiz for All (QuizInfo
 * mode 4) with the Gen 1 question set picked on the menu (s2_quiz_bank)
 * reads the Gen 1 file the builder stored instead; everything else (Stadium
 * 2's set, the Champion tie-break quiz) keeps Stadium 2's own file.  Then on to the
 * original reader, which returns to the module.
 * ---------------------------------------------------------------------- */
#define QUIZ_INFO     0x8012B3E8 /* u16 mode: 4 Quiz for All (menu flow 4), 6 single-player, 8 tie-break; u8 +2 difficulty 1..3 */
#define QUIZ_MODE_ALL 4
    .globl s2_quiz_file
s2_quiz_file:
    lui     $t0, %hi(s2_tiebreak_gen1)
    lbu     $t1, %lo(s2_tiebreak_gen1)($t0)
    bnez    $t1, 2f                     /* a "Who's the best?" face-off */
     lui    $t0, %hi(QUIZ_INFO)
    lhu     $t1, %lo(QUIZ_INFO)($t0)
    li      $t2, QUIZ_MODE_ALL
    bne     $t1, $t2, 1f
     lui    $t0, %hi(s2_quiz_bank)
    lbu     $t1, %lo(s2_quiz_bank)($t0)
    beqz    $t1, 1f
2:   lui    $t0, %hi(s2_quiz_gen1_rom)
    lw      $t1, %lo(s2_quiz_gen1_rom)($t0)
    beqz    $t1, 1f
     nop
    move    $a0, $t1
    lw      $a1, %lo(s2_quiz_gen1_rom + 4)($t0)
    .globl s2_quiz_file_read             /* e2e quiz test: arguments as read */
s2_quiz_file_read:
1:  j       s2_archive_read
     nop

/* ------------------------------------------------------------------------
 * Hook "s2_pichu_frame" (tables/s2_pichu_hooks.json): the engine's
 * animation tick (0x8003E7B0) has just advanced an object's body animation
 * and is about to note the frame to draw; a3 = the animation state
 * ({+4 header, +8 frame 16.16}), t5 = the frame.  A header inside the block
 * s2_pichu.c loaded for Pichu's Power Plant that carries its mark is one of
 * its copies: the frame drawn is that many frames further into the file.
 * The counter itself, which the game's code reads, is not changed.  Only
 * t registers are used; the caller reloads everything else.
 * ---------------------------------------------------------------------- */
#define PICHU_ANIM_HEADER 0x1C
#define PICHU_ANIM_MARK   0x524B
#define CYCLES_PER_FRAME  1562500 /* the CPU counter's rate, 46.875 MHz, over 30 (the engine's animation rate) */
    .globl s2_pichu_frame
s2_pichu_frame:
    lui     $t0, %hi(s2_pichu_block)
    lw      $t1, %lo(s2_pichu_block)($t0)
    lw      $t2, 4($a3)
    beqz    $t1, 1f
     lw     $t3, %lo(s2_pichu_block + 4)($t0)
    sltu    $t4, $t2, $t1
    bnez    $t4, 1f
     sltu   $t4, $t2, $t3
    beqz    $t4, 1f
     li     $t3, PICHU_ANIM_MARK
    lhu     $t1, PICHU_ANIM_HEADER($t2)
    beq     $t1, $t3, 2f
     addiu  $t3, $t3, 1               /* SWAP_ANIM_FREE: s2_swap.c's free-running copies */
    bne     $t1, $t3, 1f
     nop
    /* The frame drawn follows the CPU's cycle counter, not the game's: the
     * Pokemon's whole animation, `speed` times as fast, whatever the game
     * starts and restarts.  {first, total, speed} follow the mark. */
    addiu   $sp, $sp, -16
    sw      $t6, 0($sp)
    sw      $t7, 4($sp)
    sw      $t8, 8($sp)
    sw      $t9, 12($sp)
    lhu     $t6, PICHU_ANIM_HEADER + 4($t2)   /* total */
    lhu     $t7, PICHU_ANIM_HEADER + 6($t2)   /* speed */
    li      $t9, CYCLES_PER_FRAME
    divu    $zero, $t9, $t7
    mflo    $t9                               /* cycles per frame drawn */
    mfc0    $t8, $9
    divu    $zero, $t8, $t9
    mflo    $t8                               /* frames */
    mfhi    $t4                               /* cycles into this one */
    divu    $zero, $t8, $t6
    mfhi    $t8                               /* frame % total */
    srl     $t4, $t4, 5                       /* (both under 2^16 so the shift fits) */
    sll     $t4, $t4, 16
    srl     $t9, $t9, 5
    divu    $zero, $t4, $t9
    mflo    $t4                               /* fraction, 1/65536 */
    sll     $t8, $t8, 16
    addu    $t5, $t8, $t4
    lw      $t6, 0($sp)
    lw      $t7, 4($sp)
    lw      $t8, 8($sp)
    lw      $t9, 12($sp)
    addiu   $sp, $sp, 16
2:  lhu     $t1, PICHU_ANIM_HEADER + 2($t2)
    sll     $t1, $t1, 16
    addu    $t5, $t5, $t1
1:  jr      $ra
     nop

    .data
    .balign 4
/* Cartridge range of the Gen 1 question file: {start, end}, written by the
 * builder (builder/quiz.py); {0, 0} = none, use Stadium 2's file. */
    .globl s2_quiz_gen1_rom
s2_quiz_gen1_rom:
    .word   0, 0
