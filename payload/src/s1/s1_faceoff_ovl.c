/*
 * Stadium 1 payload: quiz face-offs (an overlay, like s1_grid_ovl.c: it
 * rides at the end of the select art blob, which the resident part reads
 * before a game that may need it).
 *
 * A round that several players won (or that nobody won) is settled by a
 * quiz face-off, as Stadium 2's Mini-Game Champion settles its own:
 *
 *   FACE OFF  Every Kids Club game ends with module 0x878's result banner
 *             (func_87804320: the winners' badges and WINS, or DRAW).  In a
 *             championship round that is a tie, Stadium 2's FACE OFF banner
 *             (its own pictures, read from the user's Stadium 2 ROM by the
 *             builder) is drawn under it, the way Stadium 2 shows it under
 *             its "1P COM WINS".
 *   Champion  (Stadium 1 game as a guest of Mini-Game Champion): the banner
 *             only; Stadium 2 runs its tie-break quiz when the result is
 *             back.
 *   Who's the best?  The stars are given when the game ends, so the round
 *             is held back: A on the banner ends the game without the stars
 *             board, the stars just given are taken back, and the selector
 *             (s1_main.c) has Stadium 2 run the face-off with the Gen 1
 *             questions; its winner gets the star through the same end of
 *             game that follows a Stadium 2 game (s1_wtb_results).
 *
 * Original code for this project.
 */
#include "s1.h"
#include "switcher_state.h"

#define ENGINE(type, addr) ((type)(addr))
#define play_sound         ENGINE(void (*)(s32), 0x80048B90)
#define play_cue           ENGINE(void (*)(s32, s32), 0x8004D858)
#define gfx_alloc          ENGINE(void *(*)(u32), 0x80005F5C)
#define DISPLAY_LIST_HEAD  (*(u32 *volatile *)0x800A7420)
#define F32(base, off)     (*(volatile float *)((u8 *)(base) + (off)))

/* Module 0x878 (offsets from its load address; pret/pokestadium
 * fragment2_2.c names). */
#define K_FUNC_BANNER  0x4320 /* func_87804320(timer, won 1P..4P): result banner  */
#define K_CALL_BANNER  0x5B08 /* its jal in the end-of-game overlay (states 0..6) */
#define K_CALL_BOARD   0x53D4 /* jal func_8004D858(0x12, 0): A on the banner in
                                 Who's the best?, the stars board starts          */
#define CUE_BOARD      0x12
#define SND_CONFIRM    4      /* what A on the banner plays outside Who's the best? */
#define K_STATE        0xFC40 /* s32: 1 banner, 2 stars board, 6 finished        */
#define K_BOARD        0xFC64 /* s32: stars board shown                          */
#define K_MENU         0xFC70 /* s32: end menu shown                             */
#define K_STAR_NEW     0xFDFC /* u8[4]: star given in this round, still to fly in */
#define K_STREAK       0xFC58 /* u8[4]: rounds won in a row                      */
#define K_BANNER_SIZE  0xF8B0 /* f32[11]: the banner's zoom per timer value      */
#define K_STATE_BOARD  2
#define K_STATE_DONE   6

/* The FACE OFF pictures in the art blob (builder/art_s1.py). */
#define FO_MAGIC_AT  0x181F0
#define FO_OFFSET_AT 0x181F4
#define FO_MAGIC     0x4D4D464F /* "MMFO" */
#define CAP_W        20         /* red end cap, RGBA32 */
#define CAP_H        38
#define TEXT_W       180        /* "FACE OFF" on blue, RGBA16 */
#define TEXT_H       24
#define TEXT_Y       7 /* rows of the band above the words */
#define STRIP_H      8 /* rows of the words per texture load */
#define BAND_W       (CAP_W + TEXT_W + CAP_W)

static u8 *kids_club_module(void) {
    return gFragments[S1_FRAGMENT2_INDEX].vaddr;
}

static u32 jal_to(const void *target) {
    return 0x0C000000u | (((u32)target >> 2) & 0x03FFFFFFu);
}

/* Patch one call of module 0x878, once, before the module's code has run in
 * this boot (Project64 keeps a compiled block it has seen unless the block
 * starts in the range that is invalidated). */
static void repoint(u8 *k, u32 site, u32 from, const void *to) {
    u32 *w = (u32 *)(k + site);

    if (*w == from) {
        *w = jal_to(to);
        osWritebackDCache(w, 4);
        osInvalICache(w, 4);
    }
}

void s1_fo_banner(u32 timer, s32 w1, s32 w2, s32 w3, s32 w4);
void s1_fo_board_cue(s32 id, s32 arg);

/* kind: FO_CHAMPION (the banner only) or FO_WTB.  Called by the resident part
 * with this overlay just read and module 0x878 loaded. */
void s1_fo_patch(u8 *k, u32 kind) {
    gS1Vars->fo_kind = (u8)kind;
    gS1Vars->fo_pending = 0;
    repoint(k, K_CALL_BANNER, jal_to(k + K_FUNC_BANNER), s1_fo_banner);
    if (kind == FO_WTB) {
        repoint(k, K_CALL_BOARD, jal_to((void *)play_cue), s1_fo_board_cue);
    }
}

/* ---- drawing ------------------------------------------------------------ */

static u32 *gp;

static void put(u32 w0, u32 w1) {
    gp[0] = w0;
    gp[1] = w1;
    gp += 2;
}

typedef struct Vtx {
    s16 x, y, z;
    u16 flag;
    s16 s, t;
    u8 r, g, b, a;
} Vtx;

/* gDPLoadTextureBlock for RGBA (siz 3 = 32-bit, 2 = 16-bit), clamped. */
static void load_block(const void *img, u32 siz, u32 w, u32 h) {
    u32 bytes = siz == 3 ? 4 : 2;
    u32 words = w * bytes / 8;
    u32 dxt = (2048 + words - 1) / words;
    u32 line = (w * 2 + 7) >> 3; /* 32-bit textures are split in two halves */
    u32 clamp = 0x00080200;      /* cmt = cms = G_TX_CLAMP                   */

    put(0xFD000000 | siz << 19, (u32)img & 0x1FFFFFFF);          /* SetTextureImage */
    put(0xF5000000 | siz << 19, 0x07000000 | clamp);             /* SetTile, load tile 7 */
    put(0xE6000000, 0);                                          /* LoadSync */
    put(0xF3000000, 0x07000000 | (w * h - 1) << 12 | dxt);       /* LoadBlock */
    put(0xE7000000, 0);                                          /* PipeSync */
    put(0xF5000000 | siz << 19 | line << 9, clamp);              /* SetTile, render tile 0 */
    put(0xF2000000, ((w - 1) << 2) << 12 | ((h - 1) << 2));     /* SetTileSize */
}

/* gDPLoadTextureTile for RGBA16: rows r0..r1-1 of a picture w wide.  (A
 * LoadBlock of the words would need a line length that divides 2048 words
 * evenly; 180 pixels do not, and the odd rows came out scrambled.) */
static void load_rows16(const void *img, u32 w, u32 r0, u32 r1) {
    u32 line = (w * 2 + 7) >> 3;
    u32 clamp = 0x00080200;
    u32 lr = ((w - 1) << 2) << 12 | ((r1 - 1) << 2);

    put(0xFD100000 | (w - 1), (u32)img & 0x1FFFFFFF); /* SetTextureImage RGBA16 */
    put(0xF5100000 | line << 9, 0x07000000 | clamp);  /* SetTile, load tile 7 */
    put(0xE6000000, 0);                               /* LoadSync */
    put(0xF4000000 | r0 << 2, 0x07000000 | lr);       /* LoadTile */
    put(0xE7000000, 0);                               /* PipeSync */
    put(0xF5100000 | line << 9, clamp);               /* SetTile, render tile 0 */
    put(0xF2000000 | r0 << 2, lr);                    /* SetTileSize */
}

/* One textured quad; positions in the banner's units, s/t in texels. */
static void quad(s32 x0, s32 y0, s32 x1, s32 y1, s32 s0, s32 t0, s32 s1, s32 t1) {
    Vtx *v = gfx_alloc(4 * sizeof(Vtx));
    s32 i;

    for (i = 0; i < 4; i++) {
        v[i].x = (s16)(i & 1 ? x1 : x0);
        v[i].y = (s16)(i & 2 ? y1 : y0);
        v[i].z = 0;
        v[i].flag = 0;
        v[i].s = (s16)((i & 1 ? s1 : s0) << 5);
        v[i].t = (s16)((i & 2 ? t1 : t0) << 5);
        v[i].r = v[i].g = v[i].b = v[i].a = 0xFF;
    }
    put(0x01004008, (u32)v & 0x1FFFFFFF); /* gSPVertex(v, 4, 0)          */
    put(0x06000406, 0x00000602);          /* gSP2Triangles(0,2,3, 0,3,1) */
}

/* The band, `top` = its upper edge, `size` in 1/256 (the matrices are the
 * banner's own: x to the right and y down from the middle of the screen). */
static void draw_band(const u8 *art, s32 top, s32 size) {
    const u8 *cap = art;
    const u8 *text = art + CAP_W * CAP_H * 4;
    s32 left = -(BAND_W * size >> 9);
    s32 x1 = left + (CAP_W * size >> 8);
    s32 x2 = left + ((CAP_W + TEXT_W) * size >> 8);
    s32 x3 = left + (BAND_W * size >> 8);
    s32 bottom = top + (CAP_H * size >> 8);
    s32 k;

    gp = DISPLAY_LIST_HEAD;
    put(0xE7000000, 0);
    put(0xFCFFFFFF, 0xFFFCF279); /* G_CC_DECALRGBA */
    load_block(cap, 3, CAP_W, CAP_H);
    quad(left, top, x1, bottom, 0, 0, CAP_W, CAP_H);
    quad(x1, top, x2, bottom, CAP_W - 1, 0, CAP_W - 1, CAP_H); /* the band's inner column */
    quad(x2, top, x3, bottom, CAP_W, 0, 0, CAP_H);              /* the cap, mirrored */
    for (k = 0; k < TEXT_H / STRIP_H; k++) {
        s32 y = top + ((TEXT_Y + k * STRIP_H) * size >> 8);

        load_rows16(text, TEXT_W, k * STRIP_H, (k + 1) * STRIP_H);
        quad(x1, y, x2, y + (STRIP_H * size >> 8), 0, k * STRIP_H, TEXT_W, (k + 1) * STRIP_H);
    }
    DISPLAY_LIST_HEAD = gp;
}

/* ---- the hooks ------------------------------------------------------------ */

/* Replaces the end-of-game overlay's call of the result banner.  w1..w4 are
 * the round's won flags (all -1: the champion's banner). */
void s1_fo_banner(u32 timer, s32 w1, s32 w2, s32 w3, s32 w4) {
    u8 *k = kids_club_module();
    const s32 won[4] = {w1, w2, w3, w4};
    const u8 *art = (const u8 *)S1_ART_RAM;
    u32 mask = 0;
    s32 i, n = 0, top, size = 256;

    ((void (*)(u32, s32, s32, s32, s32))(k + K_FUNC_BANNER))(timer, w1, w2, w3, w4);

    for (i = 0; i < 4; i++) {
        if (won[i] < 0) {
            return;
        }
        if (won[i]) {
            mask |= 1u << i;
            n++;
        }
    }
    if (n == 1 || gS1Vars->fo_kind == FO_NONE) {
        return;
    }
    if (gS1Vars->fo_kind == FO_WTB) {
        gS1Vars->fo_pending = 1;
        gS1Vars->fo_mask = (u8)mask;
        if (K32(k, K_STATE) == K_STATE_BOARD) {
            /* A was pressed on the banner (s1_fo_board_cue): no stars board
             * and no end menu, the game ends; the face-off comes next. */
            K32(k, K_STATE) = K_STATE_DONE;
            K32(k, K_BOARD) = 0;
            K32(k, K_MENU) = 0;
        }
    }
    if (K32(art, FO_MAGIC_AT) != FO_MAGIC || timer > 10 || F32(k, K_BANNER_SIZE + 4 * timer) <= 0) {
        return;
    }
    /* Under the banner: DRAW is 52 high; the badges stack 54 apart, 52 high,
     * from the middle.  At the banner's final zoom (0.8) the screen shows
     * 150 units below the middle. */
    top = n == 0 ? 26 + 6 : -27 * n + (n - 1) * 54 + 52 + 6 + 1;
    if (top + CAP_H > 146) {
        size = (146 - top) * 256 / CAP_H;
    }
    draw_band(art + K32(art, FO_OFFSET_AT), top, size);
}

/* Replaces the jal of func_8004D858(0x12, 0) where A on the banner starts the
 * stars board in Who's the best?.  With a face-off coming, take the round's
 * stars back (the game gave them when it ended) before the module checks
 * the win target and the next picker, and play the plain confirm sound. */
void s1_fo_board_cue(s32 id, s32 arg) {
    u8 *k = kids_club_module();
    s32 i;

    if (!gS1Vars->fo_pending) {
        play_cue(id, arg);
        return;
    }
    for (i = 0; i < 4; i++) {
        if (gS1Vars->fo_mask >> i & 1) {
            K16(k, K_STARS + 2 * i)--;
            k[K_STAR_NEW + i] = 0;
            if (k[K_STREAK + i] != 0) {
                k[K_STREAK + i]--;
            }
        }
    }
    play_sound(SND_CONFIRM);
}
