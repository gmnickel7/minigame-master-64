/*
 * Stadium 1 payload, "Who's the best?" with all 21 games: the resident part.
 *
 * The select screen's 21-game grid is s1_grid_ovl.c, an overlay that comes
 * with the art blob (builder/art_s1.py) and is read into Expansion Pak RAM at
 * every select screen; this file reads the blob, checks it and hands over.
 * docs/findings/whos_the_best.md has the design.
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
#define pad_update         ENGINE(void (*)(void), 0x8001F730)
#define music_fade         ENGINE(void (*)(s32), 0x8004B9C4)
#define DISPLAY_LIST_HEAD  ((void *)0x800A7420)

#define TAG_mini 0x6D696E69 /* the launcher's per-game pool state */
#define TAG_MINI 0x4D494E49 /* a game module's own pool state     */

/* ROM ranges of the two UI blocks a Kids Club game has loaded (the launcher
 * loads the game UI into segment 3, the game the common menu UI into 1). */
#define KIDS_CLUB_GAME_UI_ROM     0x675FA0
#define KIDS_CLUB_GAME_UI_ROM_END 0x696350
#define COMMON_MENU1_UI_ROM       0x4BD6B0
#define COMMON_MENU1_UI_ROM_END   0x4BE810

/* Build-time configuration (builder/art_s1.py: configure()). */
__attribute__((section(".data"))) volatile u32 s1_cfg_art_rom = 0;
__attribute__((section(".data"))) volatile u32 s1_cfg_art_size = 0;

#define S2_GAMES  12
#define ALL_GAMES 21
const u8 s1_cases_w[9] = {1, 2, 3, 5, 6, 9, 13, 15, 16};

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

/* Read the art blob with the overlay's code; 1 if it can be called.
 * Without the blob (or with a blob that does not match this payload) the
 * select module runs as it is, with Stadium 1's nine games, and a tied
 * round shows Stadium 1's own banner. */
int s1_ovl_load(void) {
    load_art();
    if (!art_ready()) {
        return 0;
    }
    osInvalICache(overlay_start, overlay_end - overlay_start);
    if (s1_ovl_head[0] != S1_OVL_MAGIC || s1_ovl_head[1] != (u32)s1_grid_prepare) {
        gS1Vars->art_ok = 0;
        return 0;
    }
    return 1;
}

void s1_sel_prepare(u8 *k, u8 *f, s32 code, s32 picker_is_com) {
    gS1Vars->sel_patched = 0;
    if (s1_ovl_load()) {
        s1_grid_prepare(k, f, code, picker_is_com);
    }
}

/* ---- the end-of-game sequence after a Stadium 2 game -------------------- */

/* A Kids Club game's scene graph loads its lights every frame before the
 * overlay draws; the overlay's lit, environment-mapped stars rely on that
 * (without any light state the RSP task never finishes).  The pseudo-game
 * has no scene, so it loads one directional light and an ambient light:
 * F3DEX2 gSPNumLights(1), gSPLight(dir, 1), gSPLight(amb, 2). */
static const u8 results_lights[32] __attribute__((aligned(16))) = {
    0xC8, 0xC8, 0xC8, 0, 0xC8, 0xC8, 0xC8, 0, 0x28, 0x28, 0x5A, 0, 0, 0, 0, 0, /* directional */
    0x50, 0x50, 0x50, 0, 0x50, 0x50, 0x50, 0, 0,    0,    0,    0, 0, 0, 0, 0, /* ambient */
};

static void results_lights_load(void) {
    u32 **head = (u32 **)DISPLAY_LIST_HEAD;
    u32 *p = *head;
    u32 phys = (u32)results_lights & 0x1FFFFFFF;
    p[0] = 0xDB020000;
    p[1] = 24; /* G_MOVEWORD G_MW_NUMLIGHT NUML(1) */
    p[2] = 0xDC08060A;
    p[3] = phys; /* G_MOVEMEM G_MV_LIGHT light 1 */
    p[4] = 0xDC08090A;
    p[5] = phys + 16; /* G_MOVEMEM G_MV_LIGHT light 2 */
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
    u8 fo = gS1Vars->fo_kind;

    if (status == CB_STATUS_ABORTED) {
        return S1_CODE_WTB_SETUP; /* a game left from its pause menu ends the session */
    }
    if (status != CB_STATUS_DONE) {
        return S1_CODE_NEXT_GAME; /* nothing was played: pick again */
    }
    gS1Vars->fo_kind = FO_NONE; /* the round is decided: one banner, no face-off */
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
    gS1Vars->fo_kind = fo;
    gS1Vars->results_runs++;
    gS1Vars->results_code = code;
    return code;
}
