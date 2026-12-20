/*
 * Stadium 2 payload: quiz face-offs.
 * Original code for this project.
 *
 * Mini-Game Champion settles a round that several players won (or nobody
 * won) with its tie-break quiz, module 0x8AB in mode 8: func_800723FC counts
 * the winner flags and calls func_80072264(ctx, &QuizInfo, count), which
 * sets the mode, the players and the difficulty (the COM level), then loads
 * the quiz.  Every face-off in this ROM asks its questions at a random
 * difficulty instead (hook s2_tiebreak_setup, tables/s2_quiz_hooks.json).
 *
 * Stadium 1's "Who's the best?" has no quiz of its own; it asks this engine
 * as a guest (control_block.h):
 *   CB_MODE_WTB_MATCH  play a Stadium 2 game; if it ends in a tie, the
 *                      face-off runs right after it, the way Champion runs
 *                      it, and only its winner is reported;
 *   CB_MODE_FACEOFF    no game: only the face-off, among the players set in
 *                      cb->winner[] (after a tied Stadium 1 game).
 * Both read the Gen 1 questions (s2_tiebreak_gen1, hook s2_quiz_file).
 */
#include "s2.h"

u8 s2_guest_faceoff;
u8 s2_tiebreak_gen1;

#define QI ((u8 *)QUIZ_INFO_ADDR)

/* Engine (tables/s2_usa_symbols.ld). */
extern void s2_tiebreak_info(u8 *ctx, u8 *qi, s32 count);
extern void s2_fragment_load(s32 idx, u32 rom_start, u32 rom_end);
extern s32 s2_fragment_load_and_call(s32 idx, u32 rom_start, u32 rom_end, s32 a, void *b);

/* What func_800723FC loads for the tie-break (0x800724C0..0x8007251C):
 * the quiz's UI library 0x8AC, then module 0x8AB with &QuizInfo. */
#define QUIZ_UI_INDEX  (0xAC - 0x10)
#define QUIZ_UI_ROM    0x1E59F0
#define QUIZ_UI_END    0x1EE270
#define QUIZ_MOD_INDEX (0xAB - 0x10)
#define QUIZ_MOD_ROM   0x225180
#define QUIZ_MOD_END   0x23C2E0

/* Hook "s2_tiebreak_setup": replaces `jal func_80072264` in func_800723FC
 * (0x800724B8).  The engine's own set-up, then a random difficulty. */
void s2_tiebreak_setup(u8 *ctx, u8 *qi, s32 count) {
    s2_tiebreak_info(ctx, qi, count);
    qi[QI_LEVEL] = (u8)cb_faceoff_level();
}

static u8 *champ_flags(u8 *ctx, s32 i) {
    return ctx + CTX_CHAMP + CHAMP_SIZE * i + CHAMP_FLAGS;
}

/* The face-off among the players whose bit is set in `won` (all four when
 * none is), with the Gen 1 questions.  Returns the winner's port. */
static s32 faceoff(u8 *ctx, const u8 *won) {
    s32 i, n = 0;

    for (i = 0; i < 4; i++) {
        if (won[i]) {
            *champ_flags(ctx, i) |= 0x80;
            n++;
        } else {
            *champ_flags(ctx, i) &= 0x7F;
        }
    }
    s2_tiebreak_setup(ctx, QI, n);
    s2_tiebreak_gen1 = 1;
    s2_fragment_load(QUIZ_UI_INDEX, QUIZ_UI_ROM, QUIZ_UI_END);
    s2_fragment_load_and_call(QUIZ_MOD_INDEX, QUIZ_MOD_ROM, QUIZ_MOD_END, 0, QI);
    s2_tiebreak_gen1 = 0;
    return QI[QI_WINNER] & 3;
}

static void only_winner(s32 w) {
    s32 i;

    for (i = 0; i < 4; i++) {
        s2_won[i] = i == w;
    }
}

/* Guest role, hook "s2_post_game" (entry.S): a game is over.  Keep the
 * module's return value and leave the launcher; a "Who's the best?" round
 * that ended in a tie has its face-off first. */
void s2_guest_post_game(s32 ret, s32 *next) {
    s32 i, n = 0;

    s2_last_ret = ret;
    if (s2_guest_faceoff == FACEOFF_AFTER_TIE && ret == GAME_RET_CHAMPION_DONE &&
        s2_capture_count != 0) {
        for (i = 0; i < 4; i++) {
            n += s2_won[i] != 0;
        }
        if (n != 1) {
            /* the quiz's title names the context's game: in this mode the
             * context holds the mode's own slot, not the game just played */
            gMiniCtx[CTX_GAME] = gControlBlock->game;
            only_winner(faceoff(gMiniCtx, s2_won));
        }
    }
    *next = NEXT_EXIT;
}

/* Guest role, CB_MODE_FACEOFF: the launcher dispatches NEXT_FACEOFF
 * (s2_host_dispatch).  The face-off decides game cb->game; its winner is
 * reported as the round's only winner. */
void s2_guest_faceoff_only(u8 *ctx, s32 *next) {
    volatile ControlBlock *cb = gControlBlock;
    u8 won[4];
    s32 i;

    for (i = 0; i < 4; i++) {
        won[i] = cb->winner[i] != 0;
    }
    ctx[CTX_GAME] = cb->game;
    only_winner(faceoff(ctx, won));
    s2_capture_count = 1;
    s2_last_ret = GAME_RET_CHAMPION_DONE;
    *next = NEXT_EXIT;
}
