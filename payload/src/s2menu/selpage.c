/*
 * Stadium 2 mini-game select screen: a second page with the nine Stadium 1
 * mini-games.  Original code for this project; see docs/findings/ui.md.
 *
 * The select screen keeps its own 12-slot U layout.  `page` says which set
 * of games the slots show:
 *
 *   page 0  the twelve Stadium 2 games, exactly as before
 *   page 1  the nine Stadium 1 games in the slots named by page2_slot[],
 *           the other slots show an empty frame and cannot be reached
 *
 * L, R or Z flips the page while a human picks a game in PLAY A MINI-GAME.
 * The cursor (widget+8) stays a slot number 0..11 on both pages, so all the
 * menu's own position, highlight and name-plate code is reused untouched;
 * only these things depend on the page:
 *
 *   icon      sel_icon() returns the bank 370 sprite for a slot
 *   name      the per-slot name sprite pointers (widget+232) are switched
 *             between sprite 0 and sprite 1 of the slot's name bank
 *   movement  the menu reads its neighbour table from sel_nb_active
 *   preview   the menu reads its preview records from sel_preview_active;
 *             page 1 has none, so no model is shown
 *   result    sel_commit() stores 12..20 for a Stadium 1 game
 *   Champion  the Stadium 2 payload's roulette, played mask and CPU picker
 *             work with game ids 0..20 through sel_cursor_id() and
 *             sel_goto(), which turn the page as an id crosses 11/12
 *
 * The blob is reloaded from the cartridge each time the screen is set up,
 * so every variable below starts from its initial value then.
 */
#include "selpage.h"

/* Which Stadium 1 game (0..8, launcher id 12 + n) each slot shows on page 1;
 * -1 = empty.  builder/art_assets.PAGE2_SLOTS holds the same list. */
static const s8 page2_slot[SLOTS] = { 0, 1, 2, 3, 4, 5, 6, 7, 8, -1, -1, -1 };

/* Name sprite bank of each slot (from the menu's own set-up code). */
static const u16 name_bank[SLOTS] = {
    395, 400, 396, 405, 374, 408, 383, 411, 417, 375, 403, 388
};

/* At fixed addresses (entry.S): the menu fragment reads them directly. */
extern u8 sel_nb_active[SLOTS][4];
extern void *sel_preview_active[SLOTS][2];
extern u8 payload_load_end[], payload_end[];

static u8 nb_page0[SLOTS][4];
static u8 nb_page1[SLOTS][4];
static void *preview_page0[SLOTS][2];
static u8 *g_widget;
static s32 page;
static s32 applied = -1;

extern void *s2_sprite_get(s32 bank, s32 index);
/* Sprite bank load (returns at once if the bank is already loaded) and
 * sprite draw into the current colour image, as the menu calls them. */
#define s2_bank_load(bank) ((s32 (*)(s32))0x8004C8C0)(bank)
#define s2_sprite_draw(x, y, spr) \
    ((void (*)(s32, s32, void *, s32, s32))0x8004D19C)(x, y, spr, 0, 0)
/* Display list write pointer (Gfx **) the menu's draw code appends to. */
#define DL_HEAD             ((u32 **)0x800D0510)
/* Menu sound effect by id (the menu itself calls it for 0xCF05). */
#define s2_sound_play(id) ((void (*)(s32))0x800279C4)(id)

static inline u32 frag_base(void)
{
    return *(volatile u32 *)(FRAG_TABLE + MENU_MODULE * 8);
}

static inline u8 *ctx_of(u8 *w)
{
    return *(u8 **)(w + W_CTX);
}

static inline s32 *cursor(u8 *w)
{
    return (s32 *)(w + W_CURSOR);
}

/* PLAY A MINI-GAME (0) and MINI-GAME CHAMPION (1): both pick from all 21
 * games (the Stadium 2 payload's Champion pick counts 21 when this blob is
 * in the ROM). */
static s32 page_allowed(u8 *w)
{
    return ctx_of(w)[CTX_MODE] <= 1;
}

/* Can a page flip happen now? (PLAY A MINI-GAME, picked by hand, open.) */
static s32 flip_possible(u8 *w)
{
    return page_allowed(w) && *(s32 *)(w + W_PICK_MODE) == 1 && !(w[W_FLAGS] & 0x80);
}

static s32 slot_of_game(s32 n)
{
    s32 k;
    for (k = 0; k < SLOTS; k++)
        if (page2_slot[k] == n)
            return k;
    return 0;
}

/* Page-1 movement: follow the original links until a slot that is used. */
static void build_nb_page1(void)
{
    s32 k, d, n, steps;
    for (k = 0; k < SLOTS; k++) {
        for (d = 0; d < 4; d++) {
            n = nb_page0[k][d];
            for (steps = 0; steps < SLOTS && page2_slot[n] < 0; steps++)
                n = nb_page0[n][d];
            nb_page1[k][d] = (u8)(page2_slot[n] < 0 ? k : n);
        }
    }
}

static void copy_bytes(void *dst, const void *src, u32 n)
{
    u8 *d = dst;
    const u8 *s = src;
    while (n--)
        *d++ = *s++;
}

/* Make the menu's view (name sprites, movement, previews) match `page`. */
static void apply_page(void)
{
    u8 *w = g_widget;
    s32 k;
    u8 *pv;

    if (w == 0)
        return;
    for (k = 0; k < SLOTS; k++) {
        s32 idx = (page && page2_slot[k] >= 0) ? NAME_S1_SPRITE : 0;
        void *spr = s2_sprite_get(name_bank[k], idx);
        if (spr)
            *(void **)(w + W_NAME_PTRS + 8 * k) = spr;
    }
    copy_bytes(sel_nb_active, page ? nb_page1 : nb_page0, sizeof(sel_nb_active));
    if (page) {
        for (k = 0; k < SLOTS; k++)
            sel_preview_active[k][0] = sel_preview_active[k][1] = 0;
    } else {
        copy_bytes(sel_preview_active, preview_page0, sizeof(sel_preview_active));
    }
    /* Make both preview objects reload for the current slot. */
    pv = *(u8 **)(w + W_PREVIEWS);
    if (pv) {
        *(s32 *)(pv + 0) = -2;
        *(s32 *)(pv + 148) = -2;
    }
    applied = page;
}

/* Starting slot for the context's game id; sets `page`. */
static s32 start_slot(u8 *w)
{
    s32 id = (s8)ctx_of(w)[CTX_GAME];

    if (id >= S1_FIRST_ID && id < S1_FIRST_ID + S1_GAMES && page_allowed(w)) {
        page = 1;
        return slot_of_game(id - S1_FIRST_ID);
    }
    page = 0;
    if (id < 0 || id >= SLOTS)
        return 0;
    return id;
}

/* Entry +0x00: select widget set-up (after widget+8 = ctx game id). */
void sel_init(u8 *w)
{
    u32 base = frag_base();
    u8 *p;

    for (p = payload_load_end; p < payload_end; p++)
        *p = 0;
    page = 0;
    g_widget = w;
    copy_bytes(nb_page0, (void *)(base + F_NEIGHBOURS), sizeof(nb_page0));
    copy_bytes(preview_page0, (void *)(base + F_PREVIEW), sizeof(preview_page0));
    build_nb_page1();
    *cursor(w) = start_slot(w);
    copy_bytes(sel_nb_active, page ? nb_page1 : nb_page0, sizeof(sel_nb_active));
    copy_bytes(sel_preview_active, preview_page0, sizeof(sel_preview_active));
    if (page) {
        s32 k;
        for (k = 0; k < SLOTS; k++)
            sel_preview_active[k][0] = sel_preview_active[k][1] = 0;
    }
    applied = -1;
    s2_bank_load(BTN_BANK);
}

/* Entry +0x08: sprite of bank 370 for slot k (was the slot table lookup). */
s32 sel_icon(s32 k)
{
    if (applied != page)
        apply_page();
    if (page == 0)
        return *(s32 *)(frag_base() + F_SLOT_SPRITE + 4 * k);
    return page2_slot[k] >= 0 ? ICON_S1_FIRST + page2_slot[k] : ICON_EMPTY;
}

/* Entry +0x10 (through sel_input_stub): buttons of the picking player. */
u32 sel_input(u32 buttons, u8 *w)
{
    s32 k;

    if (!(buttons & (BTN_L | BTN_R | BTN_Z)))
        return buttons;
    buttons &= ~(BTN_L | BTN_R | BTN_Z);
    if (!flip_possible(w))
        return buttons;
    page ^= 1;
    k = *cursor(w);
    if (page && page2_slot[k] < 0)
        k = slot_of_game(S1_GAMES - 1);
    *cursor(w) = k;
    apply_page();
    s2_sound_play(0xCF04);
    return buttons & ~0x0F00;   /* no D-pad move in the same frame */
}

/*
 * Entry +0x28 (through sel_plate_stub), after plate `idx` was drawn into
 * the name plate image (258 x 23 pixels; plates at x = 9, 240 wide, names
 * centred, never wider than x = 27..232).  After the last plate, draw the
 * Stadium 2 shoulder-button icon for the way to the other page in the
 * margin on that side: R on the right on page 0, L on the left on page 1.
 * The plate's own colour (env 0x643C00) is used at full opacity.
 */
void sel_plate(s32 idx)
{
    u8 *w = g_widget;
    u32 *dl;
    void *spr;

    if (idx != SLOTS - 1 || w == 0 || !flip_possible(w))
        return;
    spr = s2_sprite_get(BTN_BANK, page ? BTN_SPRITE_L : BTN_SPRITE_R);
    if (spr == 0)
        return;
    dl = *DL_HEAD;
    dl[0] = 0xE7000000; dl[1] = 0;              /* pipe sync     */
    dl[2] = 0xFB000000; dl[3] = PLATE_ENV;      /* env colour    */
    *DL_HEAD = dl + 4;
    s2_sprite_draw(page ? IND_X_LEFT : IND_X_RIGHT, IND_Y, spr);
}

/* Entry +0x18: store the chosen game in the context (was sb +8 -> ctx). */
void sel_commit(u8 *w)
{
    s32 k = *cursor(w);
    s32 id = k;

    if (page && page2_slot[k] >= 0)
        id = S1_FIRST_ID + page2_slot[k];
    ctx_of(w)[CTX_GAME] = (u8)id;
}

/* Entry +0x20 (through sel_reset_stub): starting slot on (re)entry. */
s32 sel_reset(u8 *w)
{
    s32 k = start_slot(w);
    g_widget = w;
    if (applied != page)
        applied = -1;
    copy_bytes(sel_nb_active, page ? nb_page1 : nb_page0, sizeof(sel_nb_active));
    return k;
}

/* Entry +0x30: game id 0..20 under the cursor of the current select
 * widget (what sel_commit would store). */
s32 sel_cursor_id(void)
{
    u8 *w = g_widget;
    s32 k;

    if (w == 0)
        return 0;
    k = *cursor(w);
    if (page && k >= 0 && k < SLOTS && page2_slot[k] >= 0)
        return S1_FIRST_ID + page2_slot[k];
    return k;
}

/*
 * Entry +0x38: show the page that holds game `id` (0..20) and return its
 * slot there.  move != 0: also put the cursor on it (roulette step).
 * move == 0: the cursor stays (a CPU picker walks to the slot), but if its
 * slot is empty on the new page it goes to the nearest used one.
 */
s32 sel_goto(s32 id, s32 move)
{
    u8 *w = g_widget;
    s32 want = id >= S1_FIRST_ID ? 1 : 0;
    s32 slot = want ? slot_of_game(id - S1_FIRST_ID) : id;

    if (w == 0 || id < 0 || id >= S1_FIRST_ID + S1_GAMES)
        return 0;
    if (want != page) {
        page = want;
        if (page && page2_slot[*cursor(w)] < 0)
            *cursor(w) = slot_of_game(S1_GAMES - 1);
        apply_page();
    }
    if (move)
        *cursor(w) = slot;
    return slot;
}
