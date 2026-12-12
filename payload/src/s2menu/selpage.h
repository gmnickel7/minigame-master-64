/*
 * Shared constants of the select-page blob.  Original code for this project.
 *
 * Addresses are Stadium 2 (USA) facts documented in docs/findings/ui.md.
 * The page-2 layout (which slot shows which Stadium 1 game) is also used by
 * the builder (builder/art_assets.PAGE2_SLOTS); keep the two in step
 */
#ifndef SELPAGE_H
#define SELPAGE_H

#define SEL_BASE            0x807FF000  /* link and load address           */
#define SEL_LIMIT           0x80800000  /* end of the region (4 KiB)       */

#ifndef _ASM
typedef unsigned char  u8;
typedef signed char    s8;
typedef unsigned short u16;
typedef short          s16;
typedef unsigned int   u32;
typedef int            s32;

/* Engine (boot segment) addresses. */
#define FRAG_TABLE          0x800CC630  /* loaded modules: {base, size} x n */
#define MENU_MODULE         0x6E        /* menu fragment 0x87E               */
#define PAD_PRESSED(port)   (*(volatile u16 *)(0x800CE068 + 40 * (port)))

/* Menu fragment offsets (from its link address 0x87E00000). */
#define F_SLOT_SPRITE       0x19B4C     /* u32[12]: slot -> bank 370 sprite  */
#define F_NEIGHBOURS        0x19B7C     /* u8[12][4]: up, down, left, right  */
#define F_PREVIEW           0x19F64     /* void *[12][2]: preview records    */

/* Select widget (menu object + 1844) fields. */
#define W_STATE             0x000
#define W_CURSOR            0x008       /* s32 slot 0..11                    */
#define W_NAME_PTRS         0x0E8       /* {sprite *, u8 alpha, ...}[12] x 8 */
#define W_PREVIEWS          0x154       /* -> 2 x 148-byte preview states    */
#define W_CTX               0x170
#define W_PICK_MODE         0x174       /* 1 = picked by hand                */
#define W_PORT              0x178
#define W_FLAGS             0x18C       /* bit 7 of the byte: choice made    */

/* Context (0x801291E0) fields. */
#define CTX_MODE            0x2180      /* 0 = PLAY A MINI-GAME              */
#define CTX_GAME            0x2183

/* Buttons. */
#define BTN_Z               0x2000
#define BTN_L               0x0020
#define BTN_R               0x0010
#endif

#define S1_FIRST_ID         12          /* launcher ids 12..20               */
#define S1_GAMES            9
#define SLOTS               12
#define ICON_S1_FIRST       12          /* bank 370: 12..20 Stadium 1 icons  */
#define ICON_EMPTY          21          /* bank 370: empty frame             */
#define NAME_S1_SPRITE      1           /* second sprite of a name bank      */

/* Page indicator: Stadium 2's button icons (bank 30, IA8), drawn into the
 * name plate image in the plate's colour. */
#define BTN_BANK            30
#define BTN_SPRITE_L        6           /* 24 x 17 "L"                       */
#define BTN_SPRITE_R        7           /* 24 x 17 "R"                       */
#define PLATE_ENV           0x643C00FF
#define IND_X_LEFT          1
#define IND_X_RIGHT         233
#define IND_Y               3

#endif
