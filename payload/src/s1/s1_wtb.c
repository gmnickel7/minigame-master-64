/*
 * Stadium 1 payload, "Who's the best?" with all 21 games.
 *
 * Grid.  Stadium 1's game-select module draws its 3x3 grid from three small
 * tables: the picture of each slot (four animation frames), the name of each
 * slot and the launcher case of each slot.  The panels, cursor, roulette and
 * computer walk only ever deal in slots 0..8.  So the 21 games are shown as
 * three pages of those tables, written by this file while the module runs:
 *
 *   page 0  Stadium 1's nine games: the module's own tables, untouched
 *   page 1  Stadium 2 games 0..8
 *   page 2  Stadium 2 games 9..11 in the middle row, empty panels around
 *
 * A Stadium 2 game's slot gets the fake case S1_S2_CASE_BASE + id; the
 * selector hook (s1_main.c) runs it as a guest.  Pictures and names come from
 * builder/art_s1.py.
 *
 *   human picker     L or R (or Z) turns the page; on page 2 the cursor stays
 *                    in the middle row.  Opens on the page of the last game.
 *   computer picker  chooses evenly among the games of all 21 not picked yet
 *                    in this session (the module does the same among its 9);
 *                    the grid opens on that game's page with every other slot
 *                    marked as played, so the module's own choice and walk
 *                    land on it.
 *   roulette         (first game) the grid holds nine of the 21, all nine
 *                    picked at random and placed at random; the module's
 *                    roulette lands on one of its nine slots evenly, so each
 *                    of the 21 games is equally likely (9/21 * 1/9 = 1/21).
 *
 * Results.  After a Stadium 2 game, s1_wtb_results() does what every Kids
 * Club game module does around module 0x878's end-of-game sequence: the
 * stars, the standings board, the champion ceremony, the end menu and the
 * choice of the next picker are Stadium 1's own code.
 *
 * Original code for this project.
 */
#include "s1.h"
#include "switcher_state.h"

/* ---- Stadium 1 engine functions (US v1.0, checked against the ROM) ---- */
#define ENGINE(type, addr) ((type)(addr))
#define pool_push          ENGINE(void (*)(u32), 0x80002784)
#define pool_pop           ENGINE(void (*)(u32), 0x80002838)
#define rom_read           ENGINE(void (*)(void *, u32, u32, s32), 0x80003B30)
#define asset_load         ENGINE(void *(*)(s32, u32, u32, s32), 0x80004258)
#define cont_start_read    ENGINE(void (*)(void), 0x80005A84)
#define cont_read          ENGINE(void (*)(void), 0x80005AB0)
#define gfx_pool_open      ENGINE(void (*)(u32, s32), 0x80005E40)
#define gfx_pool_close     ENGINE(void (*)(void), 0x80005EAC)
#define clear_depth        ENGINE(void (*)(void *, s32, s32, s32, s32), 0x800067E4)
#define clear_colour       ENGINE(void (*)(void *, u32), 0x8000699C)
#define fade_in            ENGINE(s32 (*)(s32), 0x80006C6C)
#define fade_out           ENGINE(s32 (*)(s32), 0x80006CB4)
#define stage_new          ENGINE(void *(*)(s32, s32, s32, s32, s32, s32), 0x80007444)
#define fade_state         ENGINE(s32 (*)(void), 0x80007604)
#define stage_start        ENGINE(void (*)(void *), 0x80007678)
#define stage_end          ENGINE(void (*)(void), 0x800076C0)
#define frame_end          ENGINE(void (*)(void), 0x80007778)
#define frame_begin        ENGINE(void (*)(void), 0x800079C4)
#define font_open          ENGINE(void *(*)(s32, s32), 0x8001E94C)
#define font_close         ENGINE(void (*)(void), 0x8001E9CC)
#define text_width         ENGINE(s32 (*)(s32, s32, const char *), 0x8001F5B0)
#define pad_update         ENGINE(void (*)(void), 0x8001F730)
#define play_sound         ENGINE(void (*)(s32), 0x80048B90)
#define music_fade         ENGINE(void (*)(s32), 0x8004B9C4)
#define DISPLAY_LIST_HEAD  ((void *)0x800A7420)

#define TAG_mini 0x6D696E69     /* the launcher's per-game pool state */
#define TAG_MINI 0x4D494E49     /* a game module's own pool state     */

/* ROM ranges of the two UI blocks a Kids Club game has loaded (the launcher
 * loads the game UI into segment 3, the game the common menu UI into 1). */
#define KIDS_CLUB_GAME_UI_ROM     0x675FA0
#define KIDS_CLUB_GAME_UI_ROM_END 0x696350
#define COMMON_MENU1_UI_ROM       0x4BD6B0
#define COMMON_MENU1_UI_ROM_END   0x4BE810

#define BTN_Z      0x2000
#define BTN_UP     0x0800
#define BTN_DOWN   0x0400
#define BTN_L      0x0020
#define BTN_R      0x0010

/* Build-time configuration (builder/art_s1.py: configure()). */
__attribute__((section(".data"))) volatile u32 s1_cfg_art_rom = 0;
__attribute__((section(".data"))) volatile u32 s1_cfg_art_size = 0;

#define S2_GAMES   12
#define ALL_GAMES  21
#define PAGES      3
#define EMPTY      0xFF

static const u8 s1_cases_w[9] = { 1, 2, 3, 5, 6, 9, 13, 15, 16 };

/* Combined id on each slot of each page: 0..11 Stadium 2, 12..20 Stadium 1. */
static const u8 page_games[PAGES][9] = {
    { 12, 13, 14, 15, 16, 17, 18, 19, 20 },
    { 0, 1, 2, 3, 4, 5, 6, 7, 8 },
    { EMPTY, EMPTY, EMPTY, 9, 10, 11, EMPTY, EMPTY, EMPTY },
};

static u8 *game_select_module(void) {
    return gFragments[S1_FRAGMENT39_INDEX].vaddr;
}

static u8 *kids_club_module(void) {
    return gFragments[S1_FRAGMENT2_INDEX].vaddr;
}

static u32 page_of(u32 g) {
    return g >= S2_GAMES ? 0 : g < 9 ? 1 : 2;
}

static u32 slot_of(u32 g) {
    return g >= S2_GAMES ? g - S2_GAMES : g < 9 ? g : g - 6;
}

/* Combined id of a launcher case the grid returned, -1 for none. */
s32 s1_game_of_case(s32 c) {
    s32 i;

    if (c >= S1_S2_CASE_BASE && c < S1_S2_CASE_BASE + S2_GAMES) {
        return c - S1_S2_CASE_BASE;
    }
    for (i = 0; i < 9; i++) {
        if (s1_cases_w[i] == c) {
            return S2_GAMES + i;
        }
    }
    return -1;
}

static u32 rnd(u32 n) {
    return n == 0 ? 0 : guRandom() % n;
}

static int art_ready(void) {
    return gS1Vars->art_ok && s1_cfg_art_size != 0;
}

/* Read the art blob and check it (through KSEG1: the CPU must not see stale
 * cache lines of what was there before the DMA). */
static void load_art(void) {
    gS1Vars->art_ok = 0;
    if (s1_cfg_art_size == 0) {
        return;
    }
    osInvalDCache((void *)S1_ART_RAM, s1_cfg_art_size);
    rom_read((void *)S1_ART_RAM, S1_ART_VIRT, S1_ART_VIRT + s1_cfg_art_size, 0);
    gS1Vars->art_ok = K32(S1_ART_RAM | 0x20000000, S1_ART_NAMES) == S1_ART_MAGIC;
}

/* Put game g (or EMPTY) on slot s of the module's tables. */
static void set_slot(u8 *f, u32 s, u32 g) {
    u32 i, pic, name, c;

    if (g == EMPTY || g < S2_GAMES) {
        pic = S1_ART_RAM + (g == EMPTY ? S1_ART_EMPTY : g * S1_ART_TILE);
        name = (S1_ART_RAM | 0x20000000) + S1_ART_NAMES + 8
             + (g == EMPTY ? 0 : g) * S1_ART_NAME_SIZE;
        c = g == EMPTY ? 0 : S1_S2_CASE_BASE + g;
        for (i = 0; i < 4; i++) {
            K32(f, F39_IMAGES + 16 * s + 4 * i) = pic;
        }
    } else {
        u32 k = g - S2_GAMES;
        for (i = 0; i < 4; i++) {
            K32(f, F39_IMAGES + 16 * s + 4 * i) = gS1Vars->orig_images[4 * k + i];
        }
        name = gS1Vars->orig_names[k];
        c = s1_cases_w[k];
    }
    K32(f, F39_CASES + 4 * s) = c;
    if (gS1Vars->sel_saved) {
        K32(f, F39_NAMES + 4 * s) = name;
    }
}

/* The name banner shows the slot's (new) name at once. */
static void refresh_banner(u8 *f) {
    s32 slot = K16(f, F39_SLOT);
    s32 w;

    if (slot < 0 || slot > 8) {
        return;
    }
    w = text_width(0, 0, *(const char **)(f + F39_NAMES + 4 * slot)) + 0x30;
    K16(f, F39_BANNER + 0x10) = (s16)slot;
    K16(f, F39_BANNER + 0x12) = (s16)slot;
    K16(f, F39_BANNER + 0x0C) = (s16)w;
    K16(f, F39_BANNER + 0x0E) = (s16)w;
    K16(f, F39_BANNER + 0x04) = (s16)((0x280 - w) / 2);
    K16(f, F39_BANNER + 0x06) = (s16)((0x280 - w) / 2);
}

static void show_page(u8 *f, u32 page) {
    u32 s;

    for (s = 0; s < 9; s++) {
        set_slot(f, s, page_games[page][s]);
    }
    gS1Vars->sel_page = page;
}

/* The roulette's nine: a random nine of the 21 in random order. */
static void show_roulette(u8 *f) {
    volatile SwitcherState *st = gSwitcherState;
    u8 pool[ALL_GAMES];
    u32 s, n = ALL_GAMES, forced = EMPTY;

    if ((gControlBlock->build_flags & CB_BUILD_DEBUG) && (st->debug_cmd & DEBUG_CMD_FORCE_PICK)) {
        u32 g = (st->debug_cmd & DEBUG_CMD_CASE_MASK) - 1;
        st->debug_cmd = 0;
        if (g < ALL_GAMES) {
            forced = g;               /* debug builds: every panel holds this game */
        }
    }
    for (s = 0; s < ALL_GAMES; s++) {
        pool[s] = (u8)s;
    }
    for (s = 0; s < 9; s++) {
        u32 r = rnd(n);
        u8 g = pool[r];
        pool[r] = pool[--n];
        set_slot(f, s, forced != EMPTY ? forced : g);
    }
    gS1Vars->sel_page = SEL_NONE;
}

/* The computer's choice: evenly among the games not picked yet this session
 * (all 21 again once every one has been picked). */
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
    r = rnd(free);
    for (g = 0; g < ALL_GAMES; g++) {
        if (!(played >> g & 1) && r-- == 0) {
            break;
        }
    }
    return g;
}

/* Called with the select module loaded, before it runs (s1_main.c). */
void s1_sel_prepare(u8 *k, u8 *f, s32 code, s32 picker_is_com) {
    u32 *site = (u32 *)(f + F39_LOOP_INPUT);
    u32 expect = 0x0C000000u | (((u32)(f + F39_INPUT_FUNC) >> 2) & 0x03FFFFFFu);
    u32 i;

    gS1Vars->sel_patched = 0;
    gS1Vars->sel_saved = 0;
    gS1Vars->sel_roulette = 0;
    gS1Vars->sel_pending = SEL_NONE;
    gS1Vars->sel_cursor = SEL_NONE;
    gS1Vars->sel_page = 0;
    load_art();
    if (!art_ready() || *site != expect) {
        return;                           /* the grid stays Stadium 1's nine */
    }
    for (i = 0; i < 36; i++) {
        gS1Vars->orig_images[i] = K32(f, F39_IMAGES + 4 * i);
    }
    *site = 0x0C000000u | (((u32)s1_sel_frame >> 2) & 0x03FFFFFFu);
    osWritebackDCache(site, 4);
    osInvalICache(site, 4);
    gS1Vars->sel_patched = 1;

    if (code != S1_CODE_NEXT_GAME) {
        return;                           /* set-up screens, then the roulette */
    }
    if (picker_is_com) {
        u32 g = computer_choice();
        for (i = 0; i < 9; i++) {
            K16(k, K_PLAYED + 2 * i) = i != slot_of(g);
        }
        gS1Vars->sel_pending = page_of(g);
    } else if (gS1Vars->last_game < ALL_GAMES) {
        gS1Vars->sel_pending = page_of(gS1Vars->last_game);
        gS1Vars->sel_cursor = slot_of(gS1Vars->last_game);
    }
}

/* Replaces the select loop's call of its pad reader (once per frame, before
 * anything is updated or drawn). */
void s1_sel_frame(void) {
    u8 *f = game_select_module();
    u8 *k = kids_club_module();
    s32 picker;

    ((void (*)(void))(f + F39_INPUT_FUNC))();
    if (!gS1Vars->sel_saved) {
        /* The module filled its name table during set-up. */
        u32 i;
        for (i = 0; i < 9; i++) {
            gS1Vars->orig_names[i] = K32(f, F39_NAMES + 4 * i);
        }
        gS1Vars->sel_saved = 1;
    }
    if (gS1Vars->sel_pending != SEL_NONE) {
        show_page(f, gS1Vars->sel_pending);
        if (gS1Vars->sel_cursor != SEL_NONE) {
            K16(f, F39_SLOT) = (s16)gS1Vars->sel_cursor;
        }
        gS1Vars->sel_pending = SEL_NONE;
        gS1Vars->sel_cursor = SEL_NONE;
        refresh_banner(f);
    }
    if (K16(f, F39_STATE) != F39_STATE_GRID) {
        return;
    }
    picker = K16(k, K_PICKER);
    if (picker < 0 || picker > 3) {
        if (!gS1Vars->sel_roulette) {
            gS1Vars->sel_roulette = 1;
            show_roulette(f);
            refresh_banner(f);
        }
        return;
    }
    if (K16(k, K_IS_COM + 2 * picker) != 0 || K16(f, F39_COM_TARGET) != -1) {
        return;
    }
    {
        volatile u16 *pressed = (volatile u16 *)(f + F39_PADS + F39_PAD_SIZE * picker + F39_PAD_PRESSED);
        u8 *panel = *(u8 **)(f + F39_PANELS);
        u16 b = *pressed;

        if (gS1Vars->sel_page == SEL_NONE || panel == 0 || K16(panel, 2) != 2) {
            return;                       /* grid not on screen or not taking input */
        }
        if (b & (BTN_L | BTN_R | BTN_Z)) {
            u32 page = gS1Vars->sel_page;
            s32 slot = K16(f, F39_SLOT);
            page = (b & BTN_R) ? (page + 1) % PAGES : (page + PAGES - 1) % PAGES;
            show_page(f, page);
            if (page == 2) {
                K16(f, F39_SLOT) = (s16)(3 + slot % 3);
            }
            refresh_banner(f);
            play_sound(1);
            gS1Vars->flips++;
            b &= ~(BTN_L | BTN_R | BTN_Z);
        }
        if (gS1Vars->sel_page == 2) {
            b &= ~(BTN_UP | BTN_DOWN);    /* only the middle row holds games */
        }
        *pressed = b;
    }
}

/* ---- the end-of-game sequence after a Stadium 2 game -------------------- */

/* A Kids Club game's scene graph loads its lights every frame before the
 * overlay draws; the overlay's lit, environment-mapped stars rely on that
 * (without any light state the RSP task never finishes).  The pseudo-game
 * has no scene, so it loads one directional light and an ambient light:
 * F3DEX2 gSPNumLights(1), gSPLight(dir, 1), gSPLight(amb, 2). */
static const u8 results_lights[32] __attribute__((aligned(16))) = {
    0xC8, 0xC8, 0xC8, 0, 0xC8, 0xC8, 0xC8, 0, 0x28, 0x28, 0x5A, 0, 0, 0, 0, 0,   /* directional */
    0x50, 0x50, 0x50, 0, 0x50, 0x50, 0x50, 0, 0, 0, 0, 0, 0, 0, 0, 0,            /* ambient */
};

static void results_lights_load(void) {
    u32 **head = (u32 **)DISPLAY_LIST_HEAD;
    u32 *p = *head;
    u32 phys = (u32)results_lights & 0x1FFFFFFF;
    p[0] = 0xDB020000; p[1] = 24;              /* G_MOVEWORD G_MW_NUMLIGHT NUML(1) */
    p[2] = 0xDC08060A; p[3] = phys;            /* G_MOVEMEM G_MV_LIGHT light 1 */
    p[4] = 0xDC08090A; p[5] = phys + 16;       /* G_MOVEMEM G_MV_LIGHT light 2 */
    *head = p + 6;
}

static void results_frame(u8 *k) {
    if (fade_state() == 0) {
        cont_start_read();
        cont_read();
        pad_update();
    }
    frame_begin();
    clear_colour(DISPLAY_LIST_HEAD, 0);
    clear_depth(DISPLAY_LIST_HEAD, 0, 0, 320, 240);
    results_lights_load();
    ((void (*)(void))(k + K_FUNC_OVERLAY))();
    frame_end();
}

/* `status` is what the guest call returned; the winner flags are in the
 * control block.  Returns the code a Kids Club game returns to the
 * launcher: 1 next game, 4 the session is over (player screen), 0 quit. */
s32 s1_wtb_results(u8 *k, s32 status) {
    volatile ControlBlock *cb = gControlBlock;
    void *stage;
    s32 i, code;

    if (status == CB_STATUS_ABORTED) {
        return S1_CODE_WTB_SETUP;   /* a game left from its pause menu ends the session */
    }
    if (status != CB_STATUS_DONE) {
        return S1_CODE_NEXT_GAME;   /* nothing was played: pick again */
    }
    pool_push(TAG_mini);
    asset_load(3, KIDS_CLUB_GAME_UI_ROM, KIDS_CLUB_GAME_UI_ROM_END, 0);
    pool_push(TAG_MINI);
    gfx_pool_open(0x20000, 0);
    stage = stage_new(0, 1, 3, 1, 2, 1);
    font_open(0x36, 0);
    asset_load(1, COMMON_MENU1_UI_ROM, COMMON_MENU1_UI_ROM_END, 0);
    ((void (*)(void))(k + K_FUNC_RESULTS_INIT))();
    stage_start(stage);
    for (i = 0; i < 4; i++) {
        if (cb->winner[i]) {
            ((void (*)(s32))(k + K_FUNC_STAR))(i);
        }
    }
    ((void (*)(s32))(k + K_FUNC_EVENT))(1);
    fade_in(0x10);
    while (K16(k, K_FINISHED) == 0) {
        results_frame(k);
    }
    music_fade(30);
    fade_out(30);
    for (i = 0; i < 30; i++) {
        results_frame(k);
    }
    stage_end();
    font_close();
    gfx_pool_close();
    pool_pop(TAG_MINI);
    pool_pop(TAG_mini);
    code = ((s32 (*)(void))(k + K_FUNC_EXIT_CODE))();
    gS1Vars->results_runs++;
    gS1Vars->results_code = code;
    return code;
}
