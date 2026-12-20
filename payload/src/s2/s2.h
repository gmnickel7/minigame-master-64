/*
 * Stadium 2 engine-side payload: shared declarations.
 * Original code for this project.
 *
 * The payload is part of the "resident" image in Expansion Pak memory (see
 * control_block.h): it is linked at RESIDENT_S2_BASE (0x807F5000), outside
 * the 4 MB that either engine is allowed to use, so it is never parked,
 * never reloaded with an engine and never overlaps anything a game
 * allocates.  It only runs while Stadium 2 is the engine in the low 4 MB.
 */
#ifndef S2_PAYLOAD_H
#define S2_PAYLOAD_H

#include "control_block.h"

#define S2_PAYLOAD_BASE  RESIDENT_S2_BASE
#define S2_PAYLOAD_LIMIT RESIDENT_END

/* Roles this boot of the Stadium 2 engine can have. */
#define S2_ROLE_HOST  0 /* menus, free play, Mini-Game Champion           */
#define S2_ROLE_GUEST 1 /* run one mini-game for another engine, return   */

/* Mini-game context (gMiniCtx) field offsets used here. */
#define CTX_MODE         0x2180 /* u8: 0 free play, 1 champion, 4 demo       */
/* Top-menu button remembered in CTX_MODE (s2_menu.c); 3 is Stadium 2's own
 * Quiz for All value, which the quiz's player entry screen reads. */
#define S2_MODE_PLAY     0
#define S2_MODE_CHAMPION 1
#define S2_MODE_MASTER   2
#define S2_MODE_QUIZ     3
#define S2_MODE_WTB      5
#define S2_MODE_QUIZ_SET 6      /* top menu showing the Quiz for All question-set page */
#define S2_QUIZ_FOR_ALL  2      /* argument of the menu's quiz start: Quiz for All */
#define CTX_COM_LEVEL    0x2181 /* s8: 0 easy, 1 normal, 2 hard, 3 very hard */
#define CTX_HUMAN_MASK   0x2182 /* u8: bit i = port i is a human             */
#define CTX_GAME         0x2183 /* s8: game picked on the select screen      */
#define CTX_FLOW         0x2184 /* s32: 0 top menu, 1 free play, 2 champion  */
#define CTX_CHAMP        0x2190 /* 4 records of 0x18 bytes                   */
#define CHAMP_SIZE       0x18
#define CHAMP_FLAGS      0x16 /* u8: 0x80 = won the last game              */

/* Values of the launcher's `next` variable. */
#define NEXT_MENU          (-1)
#define NEXT_RESULTS       254
#define NEXT_EXIT          255
#define NEXT_WHOS_THE_BEST 191 /* menu-ui hand-off: WHO'S THE BEST? picked  */
#define NEXT_FACEOFF       193 /* guest: only a quiz face-off (s2_faceoff.c) */
#define S2_NATIVE_GAMES    12
#define FOREIGN_FIRST      12 /* 12..20 = Stadium 1 games, see s2_host.c   */
#define FOREIGN_SNORE_WAR  (FOREIGN_FIRST + 3)
#define S2_SPECIES_HYPNO   97 /* cb->character value: this seat is Hypno   */
#define FOREIGN_COUNT      9

/* The quiz (module 0x8AB) reads its set-up from QuizInfo: u16 mode (4 Quiz
 * for All, 6 single player, 8 tie-break), u8 +2 difficulty 1..3, u8 +0xE
 * players (bits 0..3 humans, 4..7 COMs), u8 +0xF the tie-break's winner,
 * u8 +0x14 the game the tie-break decides. */
#define QUIZ_INFO_ADDR      0x8012B3E8
#define QUIZ_MODE_ALL       4
#define QUIZ_MODE_TIE       8
#define QI_LEVEL            2
#define QI_WINNER           0xF
/* Tie-break quiz header: text bank 57, entry 617 + game id. */
#define S2_QUIZ_TITLE_BANK  57
#define S2_QUIZ_TITLE_FIRST 617
#define S1_NAME_SIZE        32 /* bytes per name in s2_s1_game_names   */

/* Values a mini-game module returns to the launcher. */
#define GAME_RET_FREE_PLAY_DONE 0
#define GAME_RET_QUIT           1
#define GAME_RET_CHAMPION_DONE  2

/* cb->mode with role CB_ROLE_MODE_ENTRY and target Stadium 1: the value of
 * Stadium 1's own Kids Club mode variable (D_8780FA2A) to start in. */
#define CB_S1_MODE_PICK_A_GAME   0
#define CB_S1_MODE_WHOS_THE_BEST 1

/* Rare Pokemon (s2_rare.c): index of each, and the odds of one slot. */
#define S2_RARE_JYNX        0 /* Streaming Stampede: Jynx for Cleffa or Igglybuff */
#define S2_RARE_HYPNO       1 /* Snore War (Stadium 1): the host passes the override on */
#define S2_RARE_SCIZOR      2 /* Clear Cut Challenge */
#define S2_RARE_ZAPDOS      3 /* Pichu's Power Plant: Zapdos for Pichu */
/* s2_swap.c */
#define S2_RARE_CROBAT      4 /* Gutsy Golbat */
#define S2_RARE_WOBBUFFET   5 /* Barrier Ball */
#define S2_RARE_CELEBI      6 /* Tumbling Togepi */
#define S2_RARE_BLISSEY     7 /* Egg Emergency */
/* Stadium 1 games: the host passes the override on (s2_host.c) */
#define S2_RARE_DYNAMO      8  /* Thundering Dynamo: Raichu for Pikachu, Electrode for Voltorb */
#define S2_RARE_GOLEM       9  /* Rock Harden */
#define S2_RARE_SANDSLASH   10 /* Dig! Dig! Dig! */
#define S2_RARE_COUNT       11
#define S2_RARE_ODDS        10
#define S2_RARE_ODDS_CELEBI 15 /* one slot of Tumbling Togepi in 15 */
#define S2_RARE_ODDS_ZAPDOS 15 /* one slot of Pichu's Power Plant in 15 */

#ifndef _ASM

typedef signed char s8;
typedef signed short s16;

extern u8 s2_role;
extern u8 s2_guest_game;
extern u8 s2_guest_mode;
extern u8 s2_guest_level;
extern u8 s2_guest_mask;
extern s32 s2_last_ret;
extern u32 s2_capture_count;
extern u8 s2_won[4];
extern u8 s2_foreign_active;
extern u8 s2_guest_faceoff; /* s2_faceoff.c: FACEOFF_* for this guest boot */
extern u8 s2_tiebreak_gen1; /* 1 while a face-off reads the Gen 1 questions */
#define FACEOFF_NONE      0
#define FACEOFF_AFTER_TIE 1 /* CB_MODE_WTB_MATCH */
#define FACEOFF_ONLY      2 /* CB_MODE_FACEOFF   */
void s2_guest_post_game(s32 ret, s32 *next);
void s2_guest_faceoff_only(u8 *ctx, s32 *next);

/* Engine functions (addresses from tables/s2_usa_symbols.ld). */
extern void s2_minigame_launcher(s32 arg);
extern void s2_minigame_post_game(s32 ret, s32 *next);
extern u8 gMiniCtx[];
void s2_cer_new_match(u8 *ctx);
void s2_credit_s1(void);
s32 s2_cer_lookup(u8 *st, s32 *out1, s32 *out2);
extern s32 osAiSetFrequency(u32 hz);
extern volatile u8 __osContLastCmd;     /* libultra: format of the PIF command block */
extern volatile u16 s2_audio_frequency; /* rate the audio driver last asked for      */
extern s32 s2_audio_flush(void);   /* hand queued audio commands to the audio thread (0x800187AC) */
extern void s2_sound_play(u32 id); /* the engine's play-sound wrapper (0x80027EE0) */
#define S2_SOUND_SFX_START 0x0FFF  /* special id: start the sound-effect sequence  */
#define S2_GUEST_EXIT_WAIT 10      /* fields slept after the launcher's own fade-out */

/* Rare Pokemon (s2_rare.c). */
u8 s2_rare_take(s32 which);
u8 s2_rare_roll(s32 which);
void s2_pichu_done(void);
extern u8 s2_rare_odds[];
extern u8 s2_rare_force[];
s32 s2_rare_menu_frame(void);
void s2_rare_menu_exit(void);

void s2_host_run_foreign(s32 next, u8 *ctx, s32 *next_ptr);
void s2_host_whos_the_best(u8 *ctx, s32 *next_ptr);
extern u32 s2_wtb_refused;
#endif

#endif
