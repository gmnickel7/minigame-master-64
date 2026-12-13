/*
 * Shared constants of the select-screen blob.  Original code for this project.
 *
 * Addresses are Stadium 2 (USA) facts documented in docs/findings/ui.md.
 * The fixed offsets of the tables below are also used by genhooks.py (the
 * menu fragment reads the tables directly); keep the two in step.
 */
#ifndef SELPAGE_H
#define SELPAGE_H

#define SEL_BASE  0x807FF000 /* link and load address           */
#define SEL_LIMIT 0x80800000 /* end of the region (4 KiB)       */

/* One select screen with every game: slot k shows launcher id k. */
#define GAMES       21 /* 12 Stadium 2 + 9 Stadium 1      */
#define S2_GAMES    12
#define S1_FIRST_ID 12 /* launcher ids 12..20             */
#define S1_GAMES    9

/* Fixed offsets (from SEL_BASE) of the tables the fragment reads. */
#define OFF_NB         0x040 /* u8[21][4]: up, down, left, right */
#define OFF_PREVIEW    0x098 /* void *[21][2]: preview records   */
#define OFF_REST       0x140 /* f32[21][3]: resting positions    */
#define OFF_START      0x23C /* f32[21][3]: fly-in / exit        */
#define OFF_TABLES_END 0x338
/* Outside the 4 KiB blob, at the end of the Stadium 2 payload span
 * (control_block.h SEL_SCRATCH; the Stadium 2 payload stays below it):
 * the copied preview records and the hand neighbours u8[21][4]. */
#define SEL_RECORDS    0x807FBA00
#define SEL_NB_HAND    0x807FBF00

/* Preview records (0x44 bytes, the menu's own layout).  Our own records for
 * the Stadium 1 games (selpage.c s1_preview): launcher id 12 + k shows record
 * k; Rock Harden shows a second model, record S1_PREVIEW_PAIR_REC. */
#define PREVIEW_RECORD      0x44
#define S1_PREVIEWS         10
#define S1_PREVIEW_PAIR_ID  19
#define S1_PREVIEW_PAIR_REC 9

#ifndef _ASM
typedef unsigned char u8;
typedef signed char s8;
typedef unsigned short u16;
typedef short s16;
typedef unsigned int u32;
typedef int s32;
typedef float f32;

/* Engine (boot segment) addresses. */
#define FRAG_TABLE  0x800CC630 /* loaded modules: {base, size} x n */
#define MENU_MODULE 0x6E       /* menu fragment 0x87E               */

/* Menu fragment offsets (from its link address 0x87E00000). */
#define F_SLOT_SPRITE     0x19B4C /* u32[12]: slot -> bank 370 sprite  */
#define F_PREVIEW         0x19F64 /* void *[12][2]: preview records    */
#define F_PREVIEW_RECORDS 0x19BAC /* first record                      */
#define F_PREVIEW_LAST    0x19F20 /* last record                       */
#define PR_SCALE          44      /* f32                               */
#define PR_POS            56      /* f32 x, y, z                       */

/* Select widget (menu object + 1844) fields. */
#define W_CURSOR 0x008 /* s32 slot = launcher id 0..20      */
#define W_CTX    0x170

/* Context (0x801291E0) fields. */
#define CTX_LEVEL  0x2181 /* s8: COM level, 0 Easy .. 3 Very Hard */
#define CTX_HUMANS 0x2182 /* u8: bit i = port i is a human     */
#define CTX_GAME   0x2183

/* Bank 370 (select icons): 0..11 Stadium 2 (through the slot table),
 * 12..20 the Stadium 1 icons composed by the builder. */
#define ICON_S1_FIRST  12
/* Name plates: one bank per Stadium 2 game; the builder adds a second
 * sprite with Stadium 1 game k's plate to the bank of Stadium 2 game k. */
#define NAME_S1_SPRITE 1
#define PLATE_ENV      0x643C0000 /* | alpha                         */
#endif

#endif
