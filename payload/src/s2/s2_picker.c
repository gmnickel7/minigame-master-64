/*
 * Stadium 2 payload: Mini-Game Champion's game pick for 21 games, and the
 * tie-break quiz header for Stadium 1 games.
 * Original code for this project.
 *
 * Mini-Game Champion picks the next game with a roulette (or by hand, when
 * the picker is a player and the match is set up that way) on the game
 * select screen of menu module 0x87E.  The original keeps the games already
 * played in a u16 at ctx+0x21F4 (bit = game id, reset when all 12 are set)
 * and walks ids 0..11.  Hooks in tables/s2_hooks.json ("s2_champ_*") send
 * the five places that know about "12" here:
 *
 *   0x87E07278  count of games played           -> s2_champ_count_hook
 *   0x87E072FC  mark the picked game as played  -> s2_champ_record_hook
 *   0x87E073CC  roulette: next id               -> s2_champ_step_hook
 *   0x87E073FC  roulette: may it stop here?     -> s2_champ_is_played
 *   0x87E07A2C  random game (CPU picker target) -> s2_champ_random_hook
 *   0x87E07740  CPU picker's walk (call)        -> s2_champ_com_walk
 *
 * How many games take part is s2_cfg_champion_games: 12 (the original
 * behaviour, bit for bit) unless the build includes a select screen that can
 * show ids 12..20 (then the builder sets 21).  s2_cfg_hand_pick_games is the
 * same for the hand pick, whose cursor moves through the select screen's
 * neighbour table (0x87E19B7C, 12 entries in the original).
 *
 * Played mask with 21 games: ids 0..14 stay in the u16 at ctx+0x21F4, bit 15
 * of that u16 says "ids 15..20 are recorded in s2_played_hi".  When the
 * engine starts a new match it clears the u16 (0x87E08C5C), which clears
 * bit 15 and with it the payload's part.  ctx+0x21F6 is used by something
 * else, so the u16 cannot be widened in place.
 */
#include "s2.h"

#define CTX_PLAYED       0x21F4 /* u16 */
#define CTX_PICK_BY_HAND 0x218F /* s8: != 0 -> the picker picks by hand */
#define OBJ_GAME         8      /* s32: id under the cursor / roulette  */
#define OBJ_CTX          368    /* u8 *: gMiniCtx                       */
#define PLAYED_HI_FIRST  15
#define PLAYED_HI_VALID  0x8000

#define S2_DATA __attribute__((section(".data.s2cfg")))

/* Build-time configuration (builder/s2_payload.py: configure()). */
S2_DATA u8 s2_cfg_champion_games = S2_NATIVE_GAMES;
S2_DATA u8 s2_cfg_hand_pick_games = S2_NATIVE_GAMES;
/* Tie-break quiz header for ids 12..20: Stadium 1's own game names, copied
 * from the user's Stadium 1 ROM by the builder (Latin-1, NUL-terminated).
 * An empty entry leaves the original text. */
S2_DATA char s2_s1_game_names[FOREIGN_COUNT][S1_NAME_SIZE] = {{0}};

u8 s2_played_hi;           /* exported for the tests */
static u8 s2_walk_pending; /* a CPU target was picked, not yet paged */

extern u32 s2_menu_rng_next(void);
extern void *s2_text_get(s32 bank, s32 entry);

static u8 *obj_ctx(const u8 *obj) {
    return *(u8 *const *)(obj + OBJ_CTX);
}

/* The select-page blob (payload/src/s2menu, loaded at 0x807FF000 whenever
 * the select screen is set up) shows ids 12..20 on its second page; the
 * cursor (obj+8) is then a slot of the current page, not an id.  Its fixed
 * entries +0x30 sel_cursor_id() and +0x38 sel_goto(id, move) translate. */
#define SEL_BLOB      0x807FF000
#define SEL_CURSOR_ID (SEL_BLOB + 0x30)
#define SEL_GOTO      (SEL_BLOB + 0x38)

static int games(void);

static int have_pages(void) {
    /* both entries are `j` instructions when the blob is loaded */
    return games() > S2_NATIVE_GAMES && (*(volatile u32 *)SEL_CURSOR_ID >> 26) == 2 &&
           (*(volatile u32 *)SEL_GOTO >> 26) == 2;
}

static s32 cursor_id(const u8 *obj) {
    if (have_pages()) {
        return ((s32 (*)(void))SEL_CURSOR_ID)();
    }
    return *(const s32 *)(obj + OBJ_GAME);
}

/* Show `id`; move the cursor there (move != 0) or only return its slot. */
static s32 goto_id(u8 *obj, s32 id, s32 move) {
    if (have_pages()) {
        return ((s32 (*)(s32, s32))SEL_GOTO)(id, move);
    }
    if (move) {
        *(s32 *)(obj + OBJ_GAME) = id;
    }
    return id;
}

static int games(void) {
    int n = s2_cfg_champion_games;

    return n > S2_NATIVE_GAMES && n <= S2_NATIVE_GAMES + FOREIGN_COUNT ? n : S2_NATIVE_GAMES;
}

int s2_champ_is_played(u8 *ctx, s32 id) {
    u16 lo = *(u16 *)(ctx + CTX_PLAYED);

    if (games() == S2_NATIVE_GAMES) {
        return (lo & (1u << id) & 0xFFFF) != 0;
    }
    if (id < PLAYED_HI_FIRST) {
        return lo >> id & 1;
    }
    return (lo & PLAYED_HI_VALID) && (s2_played_hi >> (id - PLAYED_HI_FIRST) & 1);
}

static void clear_played(u8 *ctx) {
    *(u16 *)(ctx + CTX_PLAYED) = 0;
    s2_played_hi = 0;
}

static int count_played(u8 *ctx, int n) {
    int i, c = 0;

    for (i = 0; i < n; i++) {
        c += s2_champ_is_played(ctx, i);
    }
    return c;
}

/* The roulette computes `rand % (13 - count)`; with n games that has to be
 * n + 1 - played, so return played - (n - 12). */
s32 s2_champ_count_hook(u8 *obj) {
    int n = games();

    return count_played(obj_ctx(obj), n) - (n - S2_NATIVE_GAMES);
}

/* Both callers pass 1 << (id under the cursor) as a u16; use the id itself. */
void s2_champ_record_hook(u8 *obj) {
    u8 *ctx = obj_ctx(obj);
    s32 id = cursor_id(obj);
    int n = games();

    /* The first pick of a match: nothing played, no tokens anywhere. */
    if (*(u16 *)(ctx + CTX_PLAYED) == 0) {
        s2_cer_new_match(ctx);
    }
    /* Four humans: a random level for each Champion game. */
    if ((ctx[CTX_HUMAN_MASK] & 0xF) == 0xF) {
        ctx[CTX_COM_LEVEL] = (u8)cb_four_humans_level();
    }
    if (id < 0 || id >= n) {
        return;
    }
    if (n == S2_NATIVE_GAMES || id < PLAYED_HI_FIRST) {
        *(u16 *)(ctx + CTX_PLAYED) |= 1u << id;
    } else {
        if (!(*(u16 *)(ctx + CTX_PLAYED) & PLAYED_HI_VALID)) {
            s2_played_hi = 0;
        }
        s2_played_hi |= 1u << (id - PLAYED_HI_FIRST);
        *(u16 *)(ctx + CTX_PLAYED) |= PLAYED_HI_VALID;
    }
    if (count_played(ctx, n) == n) {
        clear_played(ctx);
    }
}

/* Roulette: move to the next id (the original wraps at 12). */
void s2_champ_step_hook(u8 *obj) {
    s32 id = cursor_id(obj) + 1;

    goto_id(obj, id < games() ? id : 0, 1);
}

/* Roulette: may it stop here?  (a0 = ctx, a1 = the cursor word, which is a
 * slot when the select screen has pages.) */
int s2_champ_roulette_played(u8 *ctx, s32 slot) {
    return s2_champ_is_played(ctx, have_pages() ? ((s32 (*)(void))SEL_CURSOR_ID)() : slot);
}

/* Random game: `rand % 145` steps through the games not yet played, from
 * id 0, as the original does.  The CPU picker walks the cursor to it. */
s32 s2_champ_random_hook(u8 *obj) {
    u8 *ctx = obj_ctx(obj);
    u32 steps = s2_menu_rng_next() % 145;
    int n = games();
    int hand = ctx[CTX_MODE] == 0 || (s8)ctx[CTX_PICK_BY_HAND] != 0;
    int range = n;
    int skip_played;
    s32 id = 0;

    if (hand && s2_cfg_hand_pick_games < n) {
        range = s2_cfg_hand_pick_games >= 1 ? s2_cfg_hand_pick_games : S2_NATIVE_GAMES;
    }
    if (count_played(ctx, n) == n) {
        clear_played(ctx);
    }
    skip_played = count_played(ctx, range) < range;
    while (steps-- > 0) {
        do {
            id = id + 1 < range ? id + 1 : 0;
        } while (skip_played && s2_champ_is_played(ctx, id));
    }
    /* The caller stores the id as the CPU picker's target (obj+12); the
     * walk hook below turns it into a slot of the right page. */
    s2_walk_pending = 1;
    return id;
}

/* Hook "s2_champ_com_walk": the hand pick's call of the CPU picker's walk
 * (0x87E074BC, which compares the cursor obj+8 with the target obj+12 and
 * returns the buttons it "presses").  With pages, the target picked at the
 * last reset is a game id: show its page and make the target its slot,
 * once, then walk as the original. */
#define FRAG_TABLE  0x800CC630
#define MENU_MODULE 0x6E
#define F_COM_WALK  0x74BC
#define OBJ_TARGET  12

u32 s2_champ_com_walk(u8 *obj) {
    u32 base = *(volatile u32 *)(FRAG_TABLE + MENU_MODULE * 8);

    if (s2_walk_pending) {
        s2_walk_pending = 0;
        if (have_pages()) {
            *(s32 *)(obj + OBJ_TARGET) = goto_id(obj, *(s32 *)(obj + OBJ_TARGET), 0);
        }
    }
    return ((u32 (*)(u8 *))(base + F_COM_WALK))(obj);
}

/* Tie-break quiz header: text bank 57, entry 617 + game id (three call
 * sites in results module 0x8AB).  Entries 629..637 are other texts, so a
 * Stadium 1 game gets its own name instead. */
void *s2_quiz_text_hook(s32 bank, s32 entry) {
    s32 i = entry - S2_QUIZ_TITLE_FIRST - FOREIGN_FIRST;

    if (bank == S2_QUIZ_TITLE_BANK && i >= 0 && i < FOREIGN_COUNT && s2_s1_game_names[i][0]) {
        return s2_s1_game_names[i];
    }
    return s2_text_get(bank, entry);
}
