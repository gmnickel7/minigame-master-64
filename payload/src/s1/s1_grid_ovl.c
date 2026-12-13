/*
 * Stadium 1 payload, "Who's the best?": all 21 games on one select screen.
 *
 * An overlay (ld/engine.ld): linked at S1_OVL_RAM, stored at the end of the
 * select art blob (builder/art_s1.py) and read with it into Expansion Pak RAM
 * at every select screen by s1_sel_prepare (s1_wtb.c).  It only runs while the
 * select module runs.
 *
 * Stadium 1's game-select module (0x825) shows its nine games as a 3x3 grid
 * of panel objects.  Here the grid becomes 7 x 3 with all 21 games:
 *
 *   positions 0..8    Stadium 1's nine games, in the module's own order
 *   positions 9..20   Stadium 2's twelve games, in game-id order
 *
 * (row-major, 7 per row).  The module's code deals in nine slots
 * throughout, so the payload takes over the parts that do (all from the
 * module's own frame loop, each call site checked against its original word
 * before it is changed; if any check fails the grid stays Stadium 1's nine):
 *
 *   panels   21 panel objects of the payload's own (S1_GRID_RAM), built like
 *            the module's (same graph, same draw code, scale 1.0 instead of
 *            1.2, 78 units apart instead of 96).  The module's nine panels
 *            still run their state machine (flip in, the pick's fly-away,
 *            flip out) but draw nothing; every frame each of the 21 copies
 *            the rotation, visibility and strip fade of a module panel and
 *            moves by the same distance in its own direction.
 *   drawing  the module's own panel draw code, called with its panel table
 *            and picture table pointed at the payload's panel and its two
 *            games for that one call.
 *   state 5  (the grid takes a pick) the module's handler is replaced by
 *            s1_grid_step: the cursor moves over 7 x 3 (wrapping like the
 *            module's 3 x 3), a computer picker walks to its game one step
 *            every 15 frames (columns first, as the module does), and the
 *            roulette hops over all 21 games every 6 frames for 120 frames,
 *            shuffling the pictures, then turns every panel into its game.
 *   banner   the module's name banner shows the name of slot n; the payload
 *            alternates two slots, writing the coming name into the slot not
 *            shown, so the banner's own cross-fade runs between two names.
 *   hand     the module draws the hand cursor and the picker's badge at
 *            slot n of its 3 x 3 grid as (n % 3) * 96 + 165, (n / 3) * 96 + 170;
 *            the payload rewrites those two constants (two addiu words) every
 *            frame before drawing, so the hand points at the 7 x 3 position.
 *            The module's 3D hand object (not shown in this mode) is moved
 *            the same way.
 *
 * The pick returns through the module's own exit with slot 0 or 1 holding
 * the game's launcher case; a Stadium 2 game's case is S1_S2_CASE_BASE + id
 * and the selector hook (s1_main.c) runs it as a guest.
 *
 * The computer chooses evenly among the 21 games not picked yet in this
 * session (Stadium 1 does the same among its nine); the roulette lands on
 * each of the 21 with equal odds.
 *
 * Original code for this project.
 */
#include "s1.h"
#include "switcher_state.h"

/* ---- Stadium 1 engine functions (US v1.0, checked against the ROM) ---- */
#define ENGINE(type, addr) ((type)(addr))
#define render_reset       ENGINE(void (*)(void), 0x80015684)
#define object_init        ENGINE(void (*)(void *), 0x8001BB58)
#define object_attach      ENGINE(void (*)(void *, s32, s32, void *), 0x8001BC34)
#define play_sound         ENGINE(void (*)(s32), 0x80048B90)
#define CURRENT_OBJECT     (*(u8 *volatile *)0x8006F09C) /* object being drawn */

/* Buttons in the module's per-player edge state (stick folded into the
 * d-pad bits). */
#define BTN_A     0x8000
#define BTN_B     0x4000
#define BTN_UP    0x0800
#define BTN_DOWN  0x0400
#define BTN_LEFT  0x0200
#define BTN_RIGHT 0x0100

/* Sounds the module plays. */
#define SND_MOVE 1
#define SND_BACK 3
#define SND_PICK 0x11

#define S2_GAMES  12
#define ALL_GAMES 21
#define COLS      7
#define ROWS      3
#define CENTRE    (COLS + COLS / 2) /* position 10: the middle panel */

/* Grid geometry, in the module's 640 x 480 screen units. */
#define PITCH   78.0f /* module: 96 */
#define SCALE   1.0f  /* module: 1.2 */
#define PANEL_Z (-579.0f)

/* First words of the overlay: checked by the resident part before it calls
 * in (a blob from another build of the payload is not used). */
__attribute__((section(".text.overlay_head"), used))
const u32 s1_ovl_head[2] = {S1_OVL_MAGIC, (u32)s1_grid_prepare};

/* ---- object layout (the module's panel object, 0x1A4 bytes) ---- */
#define P_STATE        0x002 /* s16 */
#define P_IMG_A        0x00A /* s16: picture row shown        */
#define P_IMG_B        0x00C /* s16: picture row faded to     */
#define P_FADE         0x00E /* s16[4]: per-strip LOD fraction (255 = row A) */
#define P_NODE         0x03C /* graph object */
#define P_SIZE         0x1A4
#define N_FLAGS        0x01 /* u8: bit 0 drawn */
#define N_ID           0x14 /* s32: the module's slot; payload: 0x100 + position */
#define N_ROT          0x1E /* s16[3] */
#define N_POS          0x24 /* f32[3] */
#define N_SCALE        0x30 /* f32[3] */
#define ID_BASE        0x100
#define F32(base, off) (*(volatile float *)((u8 *)(base) + (off)))

/* The hand cursor object: +0x168/+0x16A its base x/y, +0x16E shown. */
#define H_X     0x168
#define H_Y     0x16A
#define H_SHOWN 0x16E

typedef struct GridMem {
    u8 panel[ALL_GAMES][P_SIZE];
    float dir[ALL_GAMES][3];     /* fly-away direction, unit length        */
    u8 cur[ALL_GAMES];           /* game each panel shows                  */
    u8 next[ALL_GAMES];          /* game it fades to                       */
    signed char fade[ALL_GAMES]; /* fade frames left                       */
} GridMem;
_Static_assert(S1_GRID_RAM + sizeof(GridMem) <= S1_GRID_RAM_END, "grid memory");
#define gGrid ((GridMem *)S1_GRID_RAM)

static u8 *game_select_module(void) {
    return gFragments[S1_FRAGMENT39_INDEX].vaddr;
}

static u8 *kids_club_module(void) {
    return gFragments[S1_FRAGMENT2_INDEX].vaddr;
}

/* Combined id (0..11 Stadium 2 game id, 12..20 Stadium 1 game 0..8) at a
 * grid position, and back. */
static u32 game_at(u32 pos) {
    return pos < 9 ? S2_GAMES + pos : pos - 9;
}

static u32 pos_of(u32 g) {
    return g >= S2_GAMES ? g - S2_GAMES : g + 9;
}

static u32 case_of(u32 g) {
    return g < S2_GAMES ? S1_S2_CASE_BASE + g : s1_cases_w[g - S2_GAMES];
}

static u32 name_of(u32 g) {
    return g < S2_GAMES ? (S1_ART_RAM | 0x20000000) + S1_ART_NAMES + 8 + g * S1_ART_NAME_SIZE
                        : gS1Vars->orig_names[g - S2_GAMES];
}

static u32 picture_of(u32 g, u32 frame) {
    return g < S2_GAMES ? S1_ART_RAM + g * S1_ART_TILE
                        : gS1Vars->orig_images[4 * (g - S2_GAMES) + frame];
}

/* The Kids Club's rand(n), as the module uses it. */
static u32 k_rand(u32 n) {
    return ((u32 (*)(u32))(kids_club_module() + K_FUNC_RAND))(n);
}

static float fsqrt(float x) {
    float r;
    __asm__("sqrt.s %0, %1" : "=f"(r) : "f"(x));
    return r;
}

static u32 jal_to(const void *target) {
    return 0x0C000000u | (((u32)target >> 2) & 0x03FFFFFFu);
}

static void put_word(u32 *site, u32 word) {
    *site = word;
    osWritebackDCache(site, 4);
    osInvalICache(site, 4);
}

static void set_state(u8 *obj, s32 state) {
    ((void (*)(u8 *, s32))(game_select_module() + F39_SET_STATE))(obj, state);
}

static int state_is(u8 *obj, s32 state) {
    return ((s32 (*)(u8 *, s32))(game_select_module() + F39_STATE_IS))(obj, state);
}

static u8 *module_panel(u8 *f, u32 slot) {
    return *(u8 **)(f + F39_PANELS + 4 * slot);
}

/* ---- the 21 panels ------------------------------------------------------ */

static float base_x(u32 pos) {
    return ((s32)(pos % COLS) - COLS / 2) * PITCH;
}

static float base_y(u32 pos) {
    return (1 - (s32)(pos / COLS)) * PITCH - 12.0f; /* rows centred where the module's are */
}

/* The module's base position of its slot s (func_8250182C). */
static float module_x(u32 s) {
    return (s32)(s % 3) * 96.0f + 224.0f - 320.0f;
}

static float module_y(u32 s) {
    return 240.0f - ((s32)(s / 3) * 96.0f + 156.0f);
}

/* Each panel follows a module panel: the middle one the module's middle
 * one (it grows when a game is picked), the others slot 0 or 1 by parity
 * (the module turns odd and even panels the opposite ways). */
static u32 twin_of(u32 pos) {
    return pos == CENTRE ? 4 : pos & 1;
}

static void grid_init(u8 *f) {
    GridMem *g = gGrid;
    u32 n, i, order;
    u8 *p = (u8 *)g;

    for (i = 0; i < sizeof(GridMem); i++) {
        p[i] = 0;
    }
    /* the middle panel last, so it is drawn over the others (as the module
     * creates its middle panel last) */
    for (order = 0; order < ALL_GAMES; order++) {
        u32 pos = order < CENTRE ? order : order < ALL_GAMES - 1 ? order + 1 : CENTRE;
        u8 *node = g->panel[pos] + P_NODE;
        s32 dx = (s32)(pos % COLS) - COLS / 2, row = pos / COLS;
        float vx = dx / 3.0f, vy = row == 0 ? 1.0f : row == 2 ? -1.0f : 0.0f;
        float vz = -vy, len;

        if (pos == CENTRE) {
            vz = 1.0f;
        }
        len = fsqrt(vx * vx + vy * vy + vz * vz);
        g->dir[pos][0] = vx / len;
        g->dir[pos][1] = vy / len;
        g->dir[pos][2] = vz / len;
        object_init(node);
        K16(node, N_ROT) = -0x4000;
        object_attach(node, 0, 0, *(void **)(f + F39_PANEL_GRAPH));
        node[N_FLAGS] &= ~1;
        K32(node, N_ID) = ID_BASE + pos;
        F32(node, N_POS) = base_x(pos);
        F32(node, N_POS + 4) = base_y(pos);
        F32(node, N_POS + 8) = PANEL_Z;
        for (i = 0; i < 3; i++) {
            F32(node, N_SCALE + 4 * i) = SCALE;
        }
        g->cur[pos] = g->next[pos] = (u8)game_at(pos);
        K16(g->panel[pos], P_IMG_A) = 0;
        K16(g->panel[pos], P_IMG_B) = 1;
        for (n = 0; n < 4; n++) {
            K16(g->panel[pos], P_FADE + 2 * n) = 0xFF;
        }
    }
}

/* Panel pos fades to game g (the module's func_82501C88: with `snap` an
 * unfinished fade is completed first). */
static void fade_to(u32 pos, u32 g, int snap) {
    GridMem *gm = gGrid;

    if (snap && gm->cur[pos] != gm->next[pos]) {
        gm->cur[pos] = gm->next[pos];
    }
    gm->fade[pos] = 6;
    gm->next[pos] = (u8)g;
}

/* Every frame after the module's own object update: the 21 panels follow
 * the module's panels. */
static void grid_follow(u8 *f) {
    GridMem *g = gGrid;
    u8 *m0 = module_panel(f, 0);
    float dist, s0x;
    u32 pos, i;

    if (m0 == 0) {
        return;
    }
    /* distance the module's panels have flown (slot 0 flies along
     * (-1, 1, -1) / sqrt 3) */
    s0x = F32(m0 + P_NODE, N_POS) - module_x(0);
    dist = -s0x * 1.7320508f;
    if (dist < 0.0f) {
        dist = 0.0f;
    }
    for (pos = 0; pos < ALL_GAMES; pos++) {
        u8 *t = module_panel(f, twin_of(pos));
        u8 *tn = t + P_NODE;
        u8 *p = g->panel[pos];
        u8 *n = p + P_NODE;
        s32 st = K16(t, P_STATE);

        n[N_FLAGS] = (n[N_FLAGS] & ~1) | (tn[N_FLAGS] & 1);
        for (i = 0; i < 3; i++) {
            K16(n, N_ROT + 2 * i) = K16(tn, N_ROT + 2 * i);
            F32(n, N_SCALE + 4 * i) = F32(tn, N_SCALE + 4 * i) * (SCALE / 1.2f);
        }
        if (pos == CENTRE) {
            F32(n, N_POS) = base_x(pos) + (F32(tn, N_POS) - module_x(4));
            F32(n, N_POS + 4) = base_y(pos) + (F32(tn, N_POS + 4) - module_y(4));
            F32(n, N_POS + 8) = F32(tn, N_POS + 8);
        } else {
            F32(n, N_POS) = base_x(pos) + g->dir[pos][0] * dist;
            F32(n, N_POS + 4) = base_y(pos) + g->dir[pos][1] * dist;
            F32(n, N_POS + 8) = PANEL_Z + g->dir[pos][2] * dist;
        }
        if (st == 5 || st == 6) {
            /* a game was picked: the strips turn to its picture */
            for (i = 0; i < 4; i++) {
                K16(p, P_FADE + 2 * i) = K16(t, P_FADE + 2 * i);
            }
        } else if (g->cur[pos] != g->next[pos]) {
            /* the roulette's picture swaps (the module's func_82501D08) */
            if (st == 2) {
                g->fade[pos]--;
            }
            for (i = 0; i < 4; i++) {
                K16(p, P_FADE + 2 * i) = (s16)(g->fade[pos] * 0xFF / 6);
            }
            if (g->fade[pos] <= 0) {
                g->cur[pos] = g->next[pos];
            }
        }
    }
}

/* The panels' draw callback (the geo layout's word points here).  The
 * module's own panels draw nothing; a payload panel is drawn by the
 * module's code with the module's panel 0 and picture rows 0 and 1 standing
 * for it during the call. */
s32 s1_panel_draw(s32 arg0, void *node) {
    u8 *f = game_select_module();
    u8 *obj = CURRENT_OBJECT;
    GridMem *g = gGrid;
    u32 saved[9], i, pos;
    s32 id;

    if (arg0 != 5) {
        return 0;
    }
    id = (s32)K32(obj, N_ID);
    if (id < ID_BASE || id >= ID_BASE + ALL_GAMES) {
        render_reset();
        return 0;
    }
    pos = (u32)(id - ID_BASE);
    saved[0] = K32(f, F39_PANELS);
    for (i = 0; i < 8; i++) {
        saved[1 + i] = K32(f, F39_IMAGES + 4 * i);
    }
    {
        s16 slot = K16(f, F39_SLOT);
        K32(f, F39_PANELS) = (u32)g->panel[pos];
        for (i = 0; i < 4; i++) {
            K32(f, F39_IMAGES + 4 * i) = picture_of(g->cur[pos], i);
            K32(f, F39_IMAGES + 16 + 4 * i) = picture_of(g->next[pos], i);
        }
        /* the module animates the panel whose picture row equals the slot */
        K16(f, F39_SLOT) = g->cur[pos] == gS1Vars->sel_hl ? 0 : -1;
        K32(obj, N_ID) = 0;
        ((s32 (*)(s32, void *))(f + F39_PANEL_DRAW))(arg0, node);
        K32(obj, N_ID) = (u32)id;
        K16(f, F39_SLOT) = slot;
    }
    K32(f, F39_PANELS) = saved[0];
    for (i = 0; i < 8; i++) {
        K32(f, F39_IMAGES + 4 * i) = saved[1 + i];
    }
    return 0;
}

/* Where the hand points for grid position pos (the module: 59 left of and
 * 14 below a panel's centre, at its 1.2 scale; here 45 and 12, so the
 * picker's badge left of the hand stays on screen at the left column). */
static s32 hand_x(u32 pos) {
    return (s32)(320.0f + base_x(pos)) - 45;
}

static s32 hand_y(u32 pos) {
    return (s32)(240.0f - base_y(pos)) + 12;
}

/* The 2D hand and badge: the module draws them at (hand2d_x, hand2d_y),
 * read by the code s1_grid_prepare patched (hand2d_patch). */
static void hand2d_place(u8 *f, u32 pos) {
    (void)f;
    if (pos < ALL_GAMES) {
        gS1Vars->hand2d_x = (s16)hand_x(pos);
        gS1Vars->hand2d_y = (s16)hand_y(pos);
    }
}

/* The divide checks the compiler put after the module's two `div v0,3`. */
static const u32 div3_checks[F39_HAND2D_CHK_N] = {
    0x14600002, 0x00000000, 0x0007000D, 0x2401FFFF, 0x14610004,
    0x3C018000, 0x14410002, 0x00000000, 0x0006000D,
};

static int hand2d_patchable(u8 *f) {
    u32 i;

    if (K32(f, F39_HAND2D_X) != F39_HAND2D_X_OLD || K32(f, F39_HAND2D_Y) != F39_HAND2D_Y_OLD) {
        return 0;
    }
    for (i = 0; i < F39_HAND2D_CHK_N; i++) {
        if (K32(f, F39_HAND2D_XCHK + 4 * i) != div3_checks[i] ||
            K32(f, F39_HAND2D_YCHK + 4 * i) != div3_checks[i]) {
            return 0;
        }
    }
    return 1;
}

/* Once per select screen, before the module runs: `lui at, hi` where the x
 * checks were (nothing in between writes at), `lh t7, lo(at)` for x and
 * `lh t3, lo+2(at)` for y in place of the two `addiu`.  The hand used to be
 * placed by rewriting those immediates on every move; Project64's
 * recompiler can keep running the old code, so the hand stayed behind or
 * jumped between two places while the cursor moved. */
static void hand2d_patch(u8 *f) {
    u32 a = (u32)&gS1Vars->hand2d_x;
    u32 hi = (a + 0x8000) >> 16;
    u32 lo = (a - (hi << 16)) & 0xFFFF;
    u32 i;

    for (i = 0; i < F39_HAND2D_CHK_N; i++) {
        K32(f, F39_HAND2D_XCHK + 4 * i) = 0;
        K32(f, F39_HAND2D_YCHK + 4 * i) = 0;
    }
    K32(f, F39_HAND2D_XCHK) = 0x3C010000u | hi;               /* lui at, hi        */
    K32(f, F39_HAND2D_X) = 0x842F0000u | lo;                  /* lh t7, lo(at)     */
    K32(f, F39_HAND2D_Y) = 0x842B0000u | ((lo + 2) & 0xFFFF); /* lh t3, lo+2(at)   */
    osWritebackDCache(f + F39_HAND2D_XCHK, F39_HAND2D_Y + 4 - F39_HAND2D_XCHK);
    osInvalICache(f + F39_HAND2D_XCHK, F39_HAND2D_Y + 4 - F39_HAND2D_XCHK);
}

/* The hand cursor: the module places it at a 3 x 3 slot; it goes to the
 * same corner of the 7 x 3 panel. */
void s1_hand(u8 *hand) {
    u8 *f = game_select_module();
    u32 pos = gS1Vars->sel_pos;

    ((void (*)(u8 *))(f + F39_HAND_FUNC))(hand);
    if (K16(f, F39_STATE) == F39_STATE_GRID && K16(hand, H_SHOWN) != 0 && pos < ALL_GAMES) {
        s32 hx = hand_x(pos), hy = hand_y(pos);
        F32(hand, N_POS) += (float)(hx - K16(hand, H_X));
        F32(hand, N_POS + 4) -= (float)(hy - K16(hand, H_Y));
        K16(hand, H_X) = (s16)hx;
        K16(hand, H_Y) = (s16)hy;
    }
}

/* ---- the banner and the cursor --------------------------------------- */

/* Show game g's name: written into the slot the banner does not show, then
 * the banner's own change to that slot (with its cross-fade). */
static void show_name(u8 *f, u32 g, int animate) {
    s16 slot = K16(f, F39_SLOT) == 0 ? 1 : 0;

    K32(f, F39_NAMES + 4 * slot) = name_of(g);
    K16(f, F39_SLOT) = slot;
    if (animate) {
        ((void (*)(s32))(f + F39_NAME_FUNC))(slot);
    }
}

static void move_cursor(u8 *f, u32 pos) {
    gS1Vars->sel_pos = pos;
    gS1Vars->sel_hl = game_at(pos);
    show_name(f, game_at(pos), 1);
    play_sound(SND_MOVE);
    gS1Vars->moves++;
}

/* The computer's choice: evenly among the games not picked yet this session
 * (all 21 again once every one has been picked), drawn with the Kids Club's
 * own rand(n) like the module's func_825060E0.  A bare guRandom() % n would
 * repeat a short cycle in its low bits (odd/even alternates every call). */
static u32 computer_choice(void) {
    volatile SwitcherState *st = gSwitcherState;
    u32 played = gS1Vars->played21, free = 0, r, g;

    if ((gControlBlock->build_flags & CB_BUILD_DEBUG) && (st->debug_cmd & DEBUG_CMD_FORCE_PICK)) {
        g = (st->debug_cmd & DEBUG_CMD_CASE_MASK) - 1;
        st->debug_cmd = 0;
        if (g < ALL_GAMES) {
            return g;
        }
    }
    for (g = 0; g < ALL_GAMES; g++) {
        free += !(played >> g & 1);
    }
    if (free == 0) {
        gS1Vars->played21 = played = 0;
        free = ALL_GAMES;
    }
    r = k_rand(free);
    for (g = 0; g < ALL_GAMES; g++) {
        if (!(played >> g & 1) && r-- == 0) {
            break;
        }
    }
    return g;
}

/* A human or computer picker (the module's func_82503C50 over 7 x 3).
 * Returns 1 picked, -1 back, 0 nothing yet. */
static s32 cursor_step(u8 *f, s32 picker) {
    u32 pos = gS1Vars->sel_pos;
    s32 col = pos % COLS, row = pos / COLS, r = 0;

    if (gS1Vars->sel_target == SEL_NONE) {
        u16 b = K16(f, F39_PADS + F39_PAD_SIZE * picker + F39_PAD_PRESSED);

        if (b & BTN_UP) {
            row = row == 0 ? ROWS - 1 : row - 1;
        }
        if (b & BTN_DOWN) {
            row = row == ROWS - 1 ? 0 : row + 1;
        }
        if (b & BTN_LEFT) {
            col = col == 0 ? COLS - 1 : col - 1;
        }
        if (b & BTN_RIGHT) {
            col = col == COLS - 1 ? 0 : col + 1;
        }
        if (b & BTN_A) {
            r = 1;
        } else if (b & BTN_B) {
            s32 entry = K16(f, F39_ENTRY);
            if (entry == 0) {
                r = -1;
            } else if ((entry == 1 || entry == 4) && K16(f, F39_ROW) == 0) {
                r = -1;
                K16(f, F39_ENTRY) = 0;
                ((void (*)(u8 *, u8 *))(f + F39_LINK))(*(u8 **)(f + F39_MENU_OBJ),
                                                       module_panel(f, 0));
            }
        }
    } else {
        s16 t = K16(f, F39_COM_TIMER) - 1;
        if (t <= 0) {
            s32 tc = gS1Vars->sel_target % COLS, tr = gS1Vars->sel_target / COLS;
            t = 15;
            if (tc != col) {
                col += tc > col ? 1 : -1;
            } else if (tr != row) {
                row += tr > row ? 1 : -1;
            } else {
                r = 1;
            }
        }
        K16(f, F39_COM_TIMER) = t;
    }
    if ((u32)(row * COLS + col) != pos) {
        move_cursor(f, row * COLS + col);
    }
    return r;
}

/* The roulette (the module's func_82503F00 over 21): `t` frames left. */
static s32 roulette_step(u8 *f, s32 t) {
    GridMem *gm = gGrid;
    u32 i;

    if (t >= 0) {
        k_rand(2);
        if (t % 6 == 0) {
            volatile SwitcherState *st = gSwitcherState;
            u32 g = k_rand(ALL_GAMES);

            if ((gControlBlock->build_flags & CB_BUILD_DEBUG) &&
                (st->debug_cmd & DEBUG_CMD_FORCE_PICK)) {
                u32 forced = (st->debug_cmd & DEBUG_CMD_CASE_MASK) - 1;
                if (forced < ALL_GAMES) {
                    g = forced; /* debug builds: the roulette lands here */
                }
                if (t == 0) {
                    st->debug_cmd = 0;
                }
            }
            gS1Vars->sel_roul_game = g;
            gS1Vars->sel_hl = g;
            show_name(f, g, 1);
            if (t != 0) {
                u8 was[ALL_GAMES];
                for (i = 0; i < ALL_GAMES; i++) {
                    was[i] = gm->next[i];
                }
                for (i = 0; i < ALL_GAMES; i++) {
                    u32 row = i / COLS, col = i % COLS, from;
                    switch (K16(f, F39_ROUL_MODE)) {
                    case 0: { /* swap with a random panel */
                        u32 o = k_rand(ALL_GAMES);
                        u8 mine = gm->next[i];
                        fade_to(i, gm->next[o], 0);
                        gm->next[o] = mine;
                        continue;
                    }
                    case 1: /* every row turns right */
                        from = row * COLS + (col + COLS - 1) % COLS;
                        break;
                    default: /* rows turn the opposite ways */
                        from = row == 1 ? row * COLS + (col + 1) % COLS
                                        : row * COLS + (col + COLS - 1) % COLS;
                        break;
                    }
                    fade_to(i, was[from], 0);
                }
            } else {
                for (i = 0; i < ALL_GAMES; i++) {
                    fade_to(i, g, 1);
                }
            }
            play_sound(SND_MOVE);
        }
    }
    return t < -0x1D;
}

/* Replaces the module's state-5 handler (func_8250416C). */
void s1_grid_step(void) {
    u8 *f = game_select_module();
    u8 *k = kids_club_module();
    u8 *m0 = module_panel(f, 0);
    s32 picker, r = 0;
    u32 g, i;

    ((void (*)(void))(k + K_FUNC_TICK))();
    if (!state_is(m0, 2)) {
        return;
    }
    picker = K16(k, K_PICKER);
    if (picker >= 0) {
        r = cursor_step(f, picker);
        g = game_at(gS1Vars->sel_pos);
    } else {
        s16 t = K16(f, F39_ROUL_TIMER) - 1;
        K16(f, F39_ROUL_TIMER) = t;
        r = roulette_step(f, t);
        g = gS1Vars->sel_roul_game;
    }
    if (r == 1 && g < ALL_GAMES) {
        /* the module returns the case of the slot the banner shows */
        K32(f, F39_CASES + 4 * K16(f, F39_SLOT)) = case_of(g);
        K16(f, F39_STATE) = F39_STATE_PICKED;
        set_state(m0, 5);
        for (i = 0; i < ALL_GAMES; i++) {
            gGrid->next[i] = (u8)g;
        }
        if (g >= S2_GAMES) {
            K16(k, K_PLAYED + 2 * (g - S2_GAMES)) = 1;
        }
        play_sound(SND_PICK);
    } else if (r == -1) {
        ((void (*)(s32, s32))(f + F39_BANNER_MODE))(3, -1);
        set_state(m0, 8);
        K16(f, F39_STATE) = F39_STATE_SETUP;
        ((void (*)(s32))(f + F39_MENU_FUNC))(1);
        play_sound(SND_BACK);
    }
}

/* Replaces the loop's object update call: the module's, then the panels
 * follow. */
void s1_sel_update(void) {
    u8 *f = game_select_module();

    ((void (*)(void))(f + F39_UPDATE_FUNC))();
    if (gS1Vars->sel_init) {
        grid_follow(f);
        hand2d_place(f, gS1Vars->sel_pos);
    }
}

/* ---- set-up --------------------------------------------------------------- */

struct Patch {
    u16 at;
    u16 orig; /* module offset the original word calls or points to */
    void *to;
    u8 jal; /* 1 = a jal, 0 = a data word */
};

/* Called by s1_sel_prepare once the overlay is in place. */
void s1_grid_prepare(u8 *k, u8 *f, s32 code, s32 picker_is_com) {
    static const struct Patch patches[] = {
        {F39_LOOP_INPUT, F39_INPUT_FUNC, s1_sel_frame, 1},
        {F39_LOOP_UPDATE, F39_UPDATE_FUNC, s1_sel_update, 1},
        {F39_LOOP_GRID, F39_GRID_FUNC, s1_grid_step, 1},
        {F39_HAND_CALL, F39_HAND_FUNC, s1_hand, 1},
        {F39_PANEL_GEO_FN, F39_PANEL_DRAW, s1_panel_draw, 0},
    };
    u32 i, n = sizeof(patches) / sizeof(patches[0]);

    (void)k;
    gS1Vars->sel_patched = 0;
    gS1Vars->sel_init = 0;
    gS1Vars->sel_target = SEL_NONE;
    gS1Vars->sel_pos = 0;
    gS1Vars->sel_hl = SEL_NONE;
    gS1Vars->sel_roul_game = SEL_NONE;
    for (i = 0; i < n; i++) {
        const struct Patch *p = &patches[i];
        u32 want = p->jal ? jal_to(f + p->orig) : (u32)(f + p->orig);
        if (K32(f, p->at) != want) {
            return; /* not the module we know: keep its nine */
        }
    }
    if (!hand2d_patchable(f)) {
        return;
    }
    for (i = 0; i < 36; i++) {
        gS1Vars->orig_images[i] = K32(f, F39_IMAGES + 4 * i);
    }
    for (i = 0; i < n; i++) {
        const struct Patch *p = &patches[i];
        put_word((u32 *)(f + p->at), p->jal ? jal_to(p->to) : (u32)p->to);
    }
    gS1Vars->hand2d_x = (s16)hand_x(0);
    gS1Vars->hand2d_y = (s16)hand_y(0);
    hand2d_patch(f);
    gS1Vars->sel_patched = 1;
    if (code == S1_CODE_NEXT_GAME && picker_is_com) {
        gS1Vars->sel_target = pos_of(computer_choice());
    }
}

/* Replaces the select loop's call of its pad reader (once per frame, before
 * anything is updated or drawn).  The first time, the module has set up its
 * screen: the 21 panels are made and the banner gets its first name. */
void s1_sel_frame(void) {
    u8 *f = game_select_module();

    ((void (*)(void))(f + F39_INPUT_FUNC))();
    if (!gS1Vars->sel_init) {
        u32 i, pos;
        for (i = 0; i < 9; i++) {
            gS1Vars->orig_names[i] = K32(f, F39_NAMES + 4 * i);
        }
        grid_init(f);
        pos = gS1Vars->last_game < ALL_GAMES ? pos_of(gS1Vars->last_game) : 0;
        gS1Vars->sel_pos = pos;
        gS1Vars->sel_hl = game_at(pos);
        K16(f, F39_SLOT) = 1;
        show_name(f, game_at(pos), 0); /* slot 0 holds it when the banner comes in */
        gS1Vars->sel_init = 1;
    }
}
