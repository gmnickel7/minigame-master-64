/*
 * Stadium 1 engine-side payload: shared declarations.
 * Original code for this project.
 *
 * The payload is part of the resident image in Expansion Pak memory
 * (RESIDENT_S1_BASE), so it is in place before Stadium 1 starts and keeps
 * its data across engine switches.  It calls Stadium 1 functions by address
 * (tables/s1_v10_symbols.ld) and is reached only through the hooks in
 * tables/s1_hooks.json.
 */
#ifndef S1_PAYLOAD_H
#define S1_PAYLOAD_H

#include "control_block.h"

/* Game states (gCurrentGameState). */
#define S1_STATE_KIDS_CLUB 0x23

/* Kids Club variables: offsets inside module 0x878 ("fragment2"), which the
 * launcher loads first and keeps for the whole session. */
#define S1_FRAGMENT2_INDEX 0x68   /* gFragments[] slot of module 0x878 */
#define K_SAVE_FLAGS       0xFA28 /* u16: bit 0 = Hyper difficulty unlocked     */
#define K_MODE             0xFA2A /* s16: 0 pick a game, 1 Who's the best?      */
#define K_HUMANS           0xFA2C /* s16: number of human players               */
#define K_IS_COM           0xFA30 /* s16[4]: 0 human, 1 computer                */
#define K_DIFFICULTY       0xFA38 /* s16: 0 easy .. 3 hyper                     */
#define K_WIN_TARGET       0xFA3A /* s16                                        */
#define K_STARS            0xFA40 /* s16[4]                                     */
#define K_PICKER           0xFA48 /* s16: port that picks the next game         */
#define K_RNG_COUNTER      0xFA20 /* s32                                        */
#define K_WINNERS          0xFC50 /* u8[4]: 1 = this port won the last game     */

/* Three words of module 0x878 that the guest role changes in RAM so a game
 * ends after its result banner instead of showing the "play again" menu.
 * None of the words has a relocation entry.
 *   +0x53A8  li t9,3 -> li t9,6   banner dismissed: go straight to "finished"
 *   +0x53B8  li t5,1 -> li t5,0   ... and do not draw the menu box while the
 *                                 picture fades out
 *   +0xF990  3 -> 0               value the game returns for menu entry 0:
 *                                 "back to the selector" instead of "replay"
 */
#define K_PATCH_CODE     0x53A8
#define K_PATCH_CODE_OLD 0x24190003
#define K_PATCH_CODE_NEW 0x24190006
#define K_PATCH_MENU     0x53B8
#define K_PATCH_MENU_OLD 0x240D0001
#define K_PATCH_MENU_NEW 0x240D0000
#define K_PATCH_DATA     0xF990
#define K_PATCH_DATA_OLD 3
#define K_PATCH_DATA_NEW 0

/* What a mini-game module returns to the launcher, and the code the
 * launcher hands to the game-select module next time:
 *   0  back to the Kids Club's first menu (free play: "back to the selector")
 *   1  next game of the session (free play: pick again; Who's the best?:
 *      the player with the fewest stars picks, or the computer does)
 *   4  Who's the best? set-up again (player screen)
 * Who's the best? end menus (module 0x878 +0xF99C / +0xF9A8) give 1, 4, 0 and
 * 4, 0: 0 is always "Quit". */
#define S1_RET_SELECTOR   0
#define S1_RET_QUIT       1 /* "quit" from the pause menu */
#define S1_CODE_TOP_MENU  0
#define S1_CODE_NEXT_GAME 1
#define S1_CODE_WTB_SETUP 4

/* The game-select module ("fragment39", module 0x825, gFragments[] slot 0x15)
 * as loaded for one call.  Offsets from its load address. */
#define S1_FRAGMENT39_INDEX 0x15
#define F39_STATE           0xA26C /* s16: screen state; 7 = fade out and return   */
#define F39_SLOT            0xA28E /* s16: picked slot 0..8, -1 = none (returns 0) */
/* "B" on the player screen: jal 0x82502FAC (back to the first menu) */
#define F39_BACK_CALL       0x3504
#define F39_BACK_FUNC       0x2FAC
#define F39_STATE_LEAVE     7

/* Module 0x878: the player with the fewest stars picks next (the game end
 * code calls this after the stars are given). */
#define K_FUNC_NEXT_PICKER 0x304C

/* Module 0x878: the end-of-game sequence every Kids Club game runs (result
 * banner, stars board, champion ceremony, end menu, next picker).  A game
 * calls K_FUNC_RESULTS_INIT when it starts, K_FUNC_STAR(port) for each
 * winner, K_FUNC_EVENT(1) when it is over, K_FUNC_OVERLAY() in every frame
 * it draws until the u16 at K_FINISHED is set, and returns K_FUNC_EXIT_CODE(). */
#define K_FUNC_RESULTS_INIT 0x29C0
#define K_FUNC_STAR         0x2F00
#define K_FUNC_EVENT        0x2EB8
#define K_FUNC_EXIT_CODE    0x3118
#define K_FUNC_OVERLAY      0x4FD4
#define K_FINISHED          0xFC96 /* u16 */
#define K_PLAYED            0xFA50 /* s16[9]: slot already picked this session */

/* Game-select module (0x825) data and code used for the 21-game grid
 * (offsets from its load address; the module is linked at 0x82500000).
 * docs/findings/whos_the_best.md has the design. */
#define F39_INPUT_FUNC   0x0EE8 /* read the pads, per-player edge state        */
#define F39_LOOP_INPUT   0x43EC /* jal F39_INPUT_FUNC at the top of the loop    */
#define F39_UPDATE_FUNC  0x1ED0 /* per-frame update of the 14 screen objects    */
#define F39_LOOP_UPDATE  0x4404 /* jal F39_UPDATE_FUNC                          */
#define F39_GRID_FUNC    0x416C /* screen state 5: cursor, COM walk, roulette   */
#define F39_LOOP_GRID    0x4554 /* jal F39_GRID_FUNC                            */
#define F39_HAND_FUNC    0x088C /* places the hand cursor for the screen state  */
#define F39_HAND_CALL    0x0C08 /* jal F39_HAND_FUNC in the hand's draw node    */
#define F39_HAND2D_X     0x2A08 /* addiu t7,t6,165: 2D hand x = col*96 + 165     */
#define F39_HAND2D_X_OLD 0x25CF00A5
#define F39_HAND2D_Y     0x2A44 /* addiu t3,t9,170: 2D hand y = row*96 + 170     */
#define F39_HAND2D_Y_OLD 0x272B00AA
/* The compiler's divide checks after `div v0,3` for x and for y (9 words
 * each, dead: the divisor is the constant 3).  The grid reuses them to load
 * the 2D hand's x and y from S1Vars, so the code is patched once per
 * select screen and never while it runs. */
#define F39_HAND2D_XCHK  0x29E0
#define F39_HAND2D_YCHK  0x2A18
#define F39_HAND2D_CHK_N 9
#define F39_PANEL_DRAW   0x042C /* draw callback of one grid panel              */
#define F39_PANEL_GEO_FN 0x871C /* the panel geo layout's callback word         */
#define F39_SET_STATE    0x1B18 /* object state change, passed down its chain   */
#define F39_STATE_IS     0x1CBC /* object is in a given state                   */
#define F39_LINK         0x1AE4 /* link two objects (back chain)                */
#define F39_BANNER_MODE  0x5874 /* name banner: 1 in, 2 shown, 3 out            */
#define F39_NAME_FUNC    0x57A8 /* name banner moves to a slot                  */
#define F39_MENU_FUNC    0x4844 /* set-up menu panel                            */
#define F39_FRAMES       0x8AF4 /* u32 frame counter (picture animation)        */
#define F39_CASES        0x885C /* s32[9]: launcher case of each slot           */
#define F39_IMAGES       0x8914 /* u32[9][4]: picture of each slot, 4 frames    */
#define F39_PADS         0x8B00 /* 4 x 12 bytes; +4 u16 buttons pressed         */
#define F39_PAD_SIZE     12
#define F39_PAD_PRESSED  4
#define F39_MENU_OBJ     0xA230 /* object *[2]: set-up menu panels              */
#define F39_PANELS       0xA240 /* panel *[9]; panel +2 s16 = 2 when shown      */
#define F39_PANEL_GRAPH  0xA280 /* the panels' graph (geo layout, processed)    */
#define F39_ENTRY        0xA26E /* s16: how the screen was entered (0, 1, 4)    */
#define F39_ROW          0xA288 /* s16: set-up cursor (0 = pick a game)         */
#define F39_COM_TARGET   0xA292 /* s16: slot a computer picker walks to, -1     */
#define F39_COM_TIMER    0xA294 /* s16: frames to the computer's next step      */
#define F39_ROUL_TIMER   0xA296 /* s16: roulette frames left (0x78 at start)    */
#define F39_ROUL_MODE    0xA298 /* s16: roulette shuffle 0..2                   */
/* name banner: +4/+6 x, +0xC/+0xE width, +0x10/+0x12 slot shown / slot coming */
#define F39_BANNER       0xA498
#define F39_NAMES        0xA4B0 /* char *[9]: name of each slot                 */
#define F39_STATE_GRID   5      /* F39_STATE while the grid takes a pick        */
#define F39_STATE_PICKED 6
#define F39_STATE_SETUP  2

/* Kids Club module (0x878) helpers the select module calls. */
#define K_FUNC_TICK 0x01D0 /* advances the Kids Club random counter       */
#define K_FUNC_RAND 0x01E8 /* rand(n)                                     */

/* Launcher cases the payload gives Stadium 2 games on the grid; the launcher
 * never sees them (the selector hook runs those games as guests). */
#define S1_S2_CASE_BASE 0x40

/* Stadium 2 select art in Stadium 1's style (builder/art_s1.py), read from
 * the cartridge into Expansion Pak RAM above the largest parked Stadium 1
 * image.  The payload reads it through the cartridge funnel at this fake
 * Stadium 1 offset; s1_dma_hook sends that window to s1_cfg_art_rom. */
#define S1_ART_RAM       0x807A0000
#define S1_ART_VIRT      0x08000000
#define S1_ART_TILE      0x2000
#define S1_ART_NAMES     (12 * S1_ART_TILE)
#define S1_ART_MAGIC     0x4D4D5754 /* "MMWT" */
#define S1_ART_NAME_SIZE 32

/* The art blob ends with the grid's code (s1_grid_ovl.c, an overlay linked
 * at S1_ART_RAM + art_s1.OVL_OFFSET; builder/art_s1.py checks the address and
 * that it ends below S1_GRID_RAM), which starts with these two words: the
 * magic and the address of s1_grid_prepare. */
#define S1_OVL_MAGIC 0x4D4D5747 /* "MMWG" */

/* The 21-panel grid's objects and state (s1_grid_ovl.c), set up again at
 * every select screen, above the art blob. */
#define S1_GRID_RAM     0x807BE000
#define S1_GRID_RAM_END 0x807C1000

#ifndef _ASM
typedef signed short s16;

typedef struct S1Fragment {
    u8 *vaddr;
    u32 size;
} S1Fragment;

/* Stadium 1 engine (addresses from tables/s1_v10_symbols.ld). */
extern s32 Game_DoCopyProtection(s32 state);
extern s32 func_80029008(s32 id, u32 rom_start, u32 rom_end, s32 arg0, s32 arg1);
extern s32 osEPiStartDma(void *handle, void *mesg, s32 direction);
extern void osInvalICache(void *addr, s32 size);
extern void osWritebackDCache(void *addr, s32 size);
extern void osInvalDCache(void *addr, s32 size);
extern u32 osGetCount(void);
extern S1Fragment gFragments[];
extern s32 gCurrentGameState;
extern u32 s1_guRandom_seed;
typedef s32 (*S1Entry)(s32 arg0, s32 arg1);
extern S1Entry func_80004454(s32 id, u32 rom_start, u32 rom_end); /* load a module */
extern void main_pool_try_free(void *p);
extern u32 guRandom(void);
extern void func_80007990(s32 arg); /* screen fade-out start */
extern void func_80006CB4(s32 frames);
extern void func_8004B9C4(s32 frames); /* music fade-out */
extern void MusStopAllSongs(void);     /* libmus: stop every song channel now */
#define S1_MUSIC_STOP_FRAMES 6         /* music fade before a Stadium 2 guest call */
#define S1_MUSIC_FADE_WAIT   10        /* fields slept after the fade */
#define S1_MUSIC_STOP_WAIT   24        /* fields slept after the stop: the echo dies away */

typedef struct S1Extent {
    u32 start;     /* Stadium 1 cartridge offset, inclusive */
    u32 end;       /* exclusive */
    u32 new_start; /* where those bytes are in the output ROM */
} S1Extent;

typedef struct S1ExtentTable {
    u32 count;
    S1Extent extent[1];
} S1ExtentTable;

#define gS1Extents ((const S1ExtentTable *)RESIDENT_S1_EXTENTS)

/* The payload's own variables.  They live with the switcher's state, not in
 * the payload image, so they are cleared exactly once per console boot no
 * matter how often the resident image is copied from ROM. */
typedef struct S1Vars {
    u32 phase;          /* guest progress, see s1_main.c              */
    u32 mode_boot;      /* cb->switch_count of the boot whose mode
                           entry has been started                     */
    u32 unmapped_reads; /* non-dev builds: reads that had no mapping  */
    u32 wtb_boot;       /* cb->switch_count of the boot whose Who's the
                           best? set-up has been entered              */
    u32 played21;       /* Who's the best?: bit i = combined game i was
                           a random pick since the last reset         */
    u32 s2_games;       /* Stadium 2 games played as guests (stats)   */
    s32 last_s2_result; /* what the last guest call returned          */
    u32 back_patched;   /* 1 = the player-screen "B" patch was applied */
    /* 21-game grid (s1_wtb.c) */
    u32 sel_pos;       /* grid position (0..20) under the cursor              */
    u32 sel_target;    /* position a computer picker walks to, SEL_NONE = none */
    u32 sel_hl;        /* game (combined id) whose panel animates             */
    u32 sel_roul_game; /* game the roulette shows now                          */
    u32 sel_patched;   /* 1 = the module's calls go through the payload       */
    u32 sel_init;      /* 1 = the 21 panels exist for this select screen      */
    u32 last_game;     /* combined id of the last pick, SEL_NONE = none        */
    u32 art_ok;        /* 1 = the art blob was read and its magic checked      */
    u32 moves;         /* cursor moves (stats)                                 */
    s16 hand2d_x;      /* where the module draws the 2D hand and badge         */
    s16 hand2d_y;
    u32 results_runs;    /* end-of-game sequences run after Stadium 2 games      */
    s32 results_code;    /* what the last one returned (1 next, 4 set-up, 0 quit) */
    u32 orig_images[36]; /* the module's own picture table (Stadium 1's games)   */
    u32 orig_names[9];   /* the module's own name pointers                       */
    /* rare Hypno in Snore War (s1_rare.c): this round only */
    u32 rare_mask;    /* bit i = seat i is Hypno                              */
    u32 rare_tree;    /* Hypno's model tree, 0 = not loaded                   */
    u32 rare_seat;    /* seats bound so far in the game's set-up              */
    u32 rare_decided; /* 1 = rare_mask stands for this pick (Play again keeps it) */
    /* rare Pokemon in six more games (s1_rare.c, s1_swap_*) */
    u32 swap_binds;   /* player trees given out in this set-up                */
    u32 swap_n;       /* models swapped so far in this set-up                 */
    u32 swap_from[4]; /* a game model's tree ...                              */
    u32 swap_to[4];   /* ... and the rare Pokemon's tree that replaces it     */
    u8 swap_species[4];
    u8 swap_view; /* tests: battle animation + 1 for every number, 0 = the tables */
    /* quiz face-offs (s1_faceoff_ovl.c) */
    u8 fo_kind;    /* FO_*: what a tied round's banner does in this boot      */
    u8 fo_pending; /* Who's the best?: the last round tied, its face-off is due */
    u8 fo_mask;    /* ... among these players (bit i = port i; 0 = everybody) */
} S1Vars;

#define FO_NONE     0 /* free play: Stadium 1's own banner                    */
#define FO_CHAMPION 1 /* a Mini-Game Champion round: FACE OFF under the banner */
#define FO_WTB      2 /* Who's the best?: FACE OFF, and the face-off is held   */

#define SEL_NONE 0xFFFFFFFFu

#define S1_VARS_ADDR 0x807FE600
_Static_assert(sizeof(S1Vars) <= 0x200, "S1Vars must stay below 0x807FE800");

#define K16(base, off) (*(volatile s16 *)((u8 *)(base) + (off)))
#define K32(base, off) (*(volatile u32 *)((u8 *)(base) + (off)))

/* Rare Hypno in Snore War (s1_rare.c). */
#define S1_SPECIES_HYPNO   97 /* model file and species number                 */
#define S1_RARE_ODDS       10 /* a seat is Hypno once in this many rounds      */
#define SNORE_ANIMS        7  /* animation numbers Snore War uses              */
#define S1_HYPNO_BODIES    10 /* animations Hypno's model must have            */
#define S1_HYPNO_FACES     11
/* Hypno's animation for each of Snore War's seven numbers. */
#define S1_HYPNO_BODY      0, 0, 0, 0, 2, 8, 8
#define S1_HYPNO_FACE      6, 6, 6, 7, 10, 8, 8
#define SNORE_ASLEEP       5
#define SNORE_WINNER       6
/* Hypno's model: animation channels of the hips, the mark at its head. */
#define S1_HYPNO_ROOT_X    3
#define S1_HYPNO_ROOT_Z    5
#define S1_HYPNO_HEAD_MARK 11
/* Hypno's head is at Drowzee's height at this size. */
#define S1_HYPNO_SCALE     0.8f

/* Rare Pokemon in three more games (s1_rare.c): each game model's stand-in. */
#define S1_SWAP_KINDS      5
#define S1_MAP_MAX         7 /* animation numbers a game uses, at most */
/* The Pokemon's battle animation for each of the game's numbers, and sizes
 * (1000 = as in battles). */
#define S1_MAP_RAICHU      0, 3, 3, 3, 4, 7, 7
#define S1_MAP_ELECTRODE   0, 3, 3, 3, 2, 7, 7
#define S1_MAP_GOLEM       0, 2, 8, 7, 3
#define S1_MAP_SANDSLASH   0, 3, 3, 3, 4
#define S1_SCALE_RAICHU    800
#define S1_SCALE_ELECTRODE 800
#define S1_SCALE_GOLEM     420
#define S1_SCALE_SANDSLASH 600
#define S1_SWAP_RESERVE    0x20000 /* pool left for the rest of the game's set-up */

/* s1_wtb.c */
extern const u8 s1_cases_w[9];
s32 s1_game_of_case(s32 c);
void s1_sel_prepare(u8 *k, u8 *f, s32 code, s32 picker_is_com);
/* s1_grid_ovl.c (the overlay) */
extern const u32 s1_ovl_head[2];
extern u8 overlay_start[], overlay_end[]; /* ld/engine.ld */
void s1_grid_prepare(u8 *k, u8 *f, s32 code, s32 picker_is_com);
void s1_sel_frame(void);
void s1_sel_update(void);
void s1_grid_step(void);
void s1_hand(u8 *hand);
s32 s1_panel_draw(s32 arg0, void *node);
s32 s1_wtb_results(u8 *k, s32 status);
int s1_ovl_load(void);
/* s1_faceoff_ovl.c (the overlay) */
void s1_fo_patch(u8 *k, u32 kind);
extern volatile u32 s1_cfg_art_rom;
extern volatile u32 s1_cfg_art_size;
#define gS1Vars ((volatile S1Vars *)S1_VARS_ADDR)
#endif

#endif
