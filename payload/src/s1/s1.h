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
#define S1_STATE_KIDS_CLUB    0x23

/* Kids Club variables: offsets inside module 0x878 ("fragment2"), which the
 * launcher loads first and keeps for the whole session. */
#define S1_FRAGMENT2_INDEX    0x68       /* gFragments[] slot of module 0x878 */
#define K_SAVE_FLAGS   0xFA28   /* u16: bit 0 = Hyper difficulty unlocked     */
#define K_MODE         0xFA2A   /* s16: 0 pick a game, 1 Who's the best?      */
#define K_HUMANS       0xFA2C   /* s16: number of human players               */
#define K_IS_COM       0xFA30   /* s16[4]: 0 human, 1 computer                */
#define K_DIFFICULTY   0xFA38   /* s16: 0 easy .. 3 hyper                     */
#define K_WIN_TARGET   0xFA3A   /* s16                                        */
#define K_STARS        0xFA40   /* s16[4]                                     */
#define K_PICKER       0xFA48   /* s16: port that picks the next game         */
#define K_RNG_COUNTER  0xFA20   /* s32                                        */
#define K_WINNERS      0xFC50   /* u8[4]: 1 = this port won the last game     */

/* Three words of module 0x878 that the guest role changes in RAM so a game
 * ends after its result banner instead of showing the "play again" menu.
 * None of the words has a relocation entry.
 *   +0x53A8  li t9,3 -> li t9,6   banner dismissed: go straight to "finished"
 *   +0x53B8  li t5,1 -> li t5,0   ... and do not draw the menu box while the
 *                                 picture fades out
 *   +0xF990  3 -> 0               value the game returns for menu entry 0:
 *                                 "back to the selector" instead of "replay"
 */
#define K_PATCH_CODE        0x53A8
#define K_PATCH_CODE_OLD    0x24190003
#define K_PATCH_CODE_NEW    0x24190006
#define K_PATCH_MENU        0x53B8
#define K_PATCH_MENU_OLD    0x240D0001
#define K_PATCH_MENU_NEW    0x240D0000
#define K_PATCH_DATA        0xF990
#define K_PATCH_DATA_OLD    3
#define K_PATCH_DATA_NEW    0

/* What a mini-game module returns to the launcher, and the code the
 * launcher hands to the game-select module next time:
 *   0  back to the Kids Club's first menu (free play: "back to the selector")
 *   1  next game of the session (free play: pick again; Who's the best?:
 *      the player with the fewest stars picks, or the computer does)
 *   4  Who's the best? set-up again (player screen)
 * Who's the best? end menus (module 0x878 +0xF99C / +0xF9A8) give 1, 4, 0 and
 * 4, 0: 0 is always "Quit". */
#define S1_RET_SELECTOR   0
#define S1_RET_QUIT       1     /* "quit" from the pause menu */
#define S1_CODE_TOP_MENU  0
#define S1_CODE_NEXT_GAME 1
#define S1_CODE_WTB_SETUP 4

/* The game-select module ("fragment39", module 0x825, gFragments[] slot 0x15)
 * as loaded for one call.  Offsets from its load address. */
#define S1_FRAGMENT39_INDEX  0x15
#define F39_STATE      0xA26C   /* s16: screen state; 7 = fade out and return   */
#define F39_SLOT       0xA28E   /* s16: picked slot 0..8, -1 = none (returns 0) */
#define F39_BACK_CALL  0x3504   /* "B" on the player screen: jal 0x82502FAC
                                   (back to the first menu)                    */
#define F39_BACK_FUNC  0x2FAC
#define F39_STATE_LEAVE 7

/* Module 0x878: the player with the fewest stars picks next (the game end
 * code calls this after the stars are given). */
#define K_FUNC_NEXT_PICKER 0x304C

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
extern u32 osGetCount(void);
extern S1Fragment gFragments[];
extern s32 gCurrentGameState;
extern u32 s1_guRandom_seed;
typedef s32 (*S1Entry)(s32 arg0, s32 arg1);
extern S1Entry func_80004454(s32 id, u32 rom_start, u32 rom_end);   /* load a module */
extern void main_pool_try_free(void *p);
extern u32 guRandom(void);
extern void func_80007990(s32 arg);     /* screen fade-out start */
extern void func_80006CB4(s32 frames);
extern void func_8004B9C4(s32 frames);  /* music fade-out */

typedef struct S1Extent {
    u32 start;      /* Stadium 1 cartridge offset, inclusive */
    u32 end;        /* exclusive */
    u32 new_start;  /* where those bytes are in the output ROM */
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
    u32 phase;              /* guest progress, see s1_main.c              */
    u32 mode_boot;          /* cb->switch_count of the boot whose mode
                               entry has been started                     */
    u32 unmapped_reads;     /* non-dev builds: reads that had no mapping  */
    u32 wtb_boot;           /* cb->switch_count of the boot whose Who's the
                               best? set-up has been entered              */
    u32 played21;           /* Who's the best?: bit i = combined game i was
                               a random pick since the last reset         */
    u32 s2_games;           /* Stadium 2 games played as guests (stats)   */
    s32 last_s2_result;     /* what the last guest call returned          */
    u32 back_patched;       /* 1 = the player-screen "B" patch was applied */
} S1Vars;

#define S1_VARS_ADDR  0x807FE600
#define gS1Vars ((volatile S1Vars *)S1_VARS_ADDR)
#endif

#endif
