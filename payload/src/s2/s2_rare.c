/*
 * Rare Pokemon: now and then a mini-game gives a player a different Pokemon
 * to look at (Jynx in Streaming Stampede).  Nothing but the model and its
 * animations changes.  Original code for this project;
 * docs/findings/rare.md has the evidence.
 *
 * This file holds what the rare Pokemon share: the per-slot roll and the
 * one-round override set from the select screen (s2_rare_force).
 */
#include "s2.h"

/* bit p = port p shows the rare Pokemon in the NEXT round of that game */
u8 s2_rare_force[S2_RARE_COUNT];

/* The chance is 1 in s2_rare_odds[which] per slot and round (0: never,
 * 1: always; tests set it).  Index 0 is Jynx, so a test that writes one
 * byte at s2_rare_odds sets Jynx's odds.  A new rare Pokemon adds its
 * S2_RARE_* index in s2.h and its odds here. */
u8 s2_rare_odds[S2_RARE_COUNT] = {
    S2_RARE_ODDS,        /* S2_RARE_JYNX                                   */
    S2_RARE_ODDS,        /* S2_RARE_HYPNO (Stadium 1 rolls its own seats)  */
    S2_RARE_ODDS,        /* S2_RARE_SCIZOR                                 */
    S2_RARE_ODDS_ZAPDOS, /* S2_RARE_ZAPDOS (s2_pichu.c)                */
    S2_RARE_ODDS,        /* S2_RARE_CROBAT (s2_swap.c)                     */
    S2_RARE_ODDS,        /* S2_RARE_WOBBUFFET                              */
    S2_RARE_ODDS_CELEBI, /* S2_RARE_CELEBI                                 */
    S2_RARE_ODDS,        /* S2_RARE_BLISSEY                                */
    S2_RARE_ODDS,        /* S2_RARE_EEVEE                                  */
    S2_RARE_ODDS,        /* S2_RARE_SEAKING (Stadium 1 rolls from here on) */
    S2_RARE_ODDS,        /* S2_RARE_CLEFABLE                               */
    S2_RARE_ODDS,        /* S2_RARE_RATICATE                               */
    S2_RARE_ODDS,        /* S2_RARE_DYNAMO                                 */
    S2_RARE_ODDS,        /* S2_RARE_GOLEM                                  */
    S2_RARE_ODDS,        /* S2_RARE_SANDSLASH                              */
};
/* bit p = the override asked for port p's second kind (Espeon) */
u8 s2_rare_alt[S2_RARE_COUNT];

/* A 32-bit hash of the CPU's cycle counter: differs from call to call and
 * with every button press before it.  The games' own random numbers are
 * not touched, so a round plays out exactly as it would have. */
static u32 rare_random(void) {
    static u32 state;
    u32 c;

    __asm__ volatile("mfc0 %0, $9" : "=r"(c));
    c += state;
    c ^= c >> 15;
    c *= 0x2C1B3C6Du;
    c ^= c >> 12;
    c *= 0x297A2D39u;
    c ^= c >> 15;
    state = c + 0x9E3779B9u;
    return c;
}

/* Four coin flips, one per port. */
u8 s2_rare_coins(void) {
    return (u8)(rare_random() >> 9);
}

u8 s2_rare_take(s32 which) {
    u8 mask = s2_rare_force[which];

    s2_rare_force[which] = 0;
    return mask;
}

/* Who is the rare Pokemon in the round that starts now: everybody the
 * override names, and each other slot with a chance of 1 in
 * s2_rare_odds[which]. */
u8 s2_rare_roll(s32 which) {
    u8 mask = s2_rare_take(which);
    u8 odds = s2_rare_odds[which];
    s32 p;

    for (p = 0; p < 4; p++) {
        if (odds && rare_random() % odds == 0) {
            mask |= 1 << p;
        }
    }
    return mask;
}

/* ---- The override, entered on the mini-game select screen ----------------
 *
 * With the cursor on a rare Pokemon's game (rare_row.cursor), player 1
 * presses R, then L, then Z, then one C button: C-Up, C-Right, C-Down or
 * C-Left makes player 1, 2, 3 or 4 that Pokemon in the next round of its
 * game.  Only the ORDER of new presses counts: buttons may be held as long
 * as the player likes and may overlap; any other new press starts over.
 * A line of small red text confirms it for a moment and the Pokemon's cry
 * plays.
 *
 * Both hooks are in the menu fragment (tables/s2_rare_hooks.json): the
 * frame's end and the fragment's exit. */
struct rare_row {
    u8 cursor;  /* game id under the select cursor */
    u8 species; /* national number, for the cry    */
    u8 second;  /* the game's second rare Pokemon, or 0 */
    char name[10];
    char name2[10];
};

static const struct rare_row rare_rows[S2_RARE_COUNT] = {
    {7, 124, 0, "JYNX", ""},               /* on Streaming Stampede   */
    {15, 97, 0, "HYPNO", ""},              /* on Snore War            */
    {2, 212, 0, "SCIZOR", ""},             /* on Clear Cut Challenge  */
    {5, 145, 0, "ZAPDOS", ""},             /* on Pichu's Power Plant  */
    {0, 169, 0, "CROBAT", ""},             /* on Gutsy Golbat         */
    {4, 202, 0, "WOBBUFFET", ""},          /* on Barrier Ball         */
    {8, 251, 0, "CELEBI", ""},             /* on Tumbling Togepi      */
    {10, 242, 0, "BLISSEY", ""},           /* on Egg Emergency        */
    {11, 197, 196, "UMBREON", "ESPEON"},   /* on Eager Eevee          */
    {12, 119, 0, "SEAKING", ""},           /* on Magikarp's Splash    */
    {13, 36, 0, "CLEFABLE", ""},           /* on Clefairy Says        */
    {14, 20, 0, "RATICATE", ""},           /* on Run, Rattata, Run    */
    {16, 26, 101, "RAICHU", "ELECTRODE"},  /* on Thundering Dynamo    */
    {19, 76, 0, "GOLEM", ""},              /* on Rock Harden          */
    {20, 28, 0, "SANDSLASH", ""},          /* on Dig! Dig! Dig!       */
};

/* Engine and menu facts (Stadium 2 USA; docs/findings/rare.md). */
#define FRAG_TABLE      0x800CC630 /* {vaddr, size} per fragment          */
#define MENU_MODULE     0x6E
#define F_MENU_STATE    0x1BA20 /* menu fragment: pointer to its state  */
#define MS_SCREEN       0x24    /* s32: 4 = the select screen           */
#define MS_SELECT       0x734   /* the select widget                    */
#define W_CURSOR        8       /* s32: game id under the cursor        */
#define SCREEN_SELECT   4
#define PAD1_HELD       ((volatile u16 *)0x800CE066) /* player 1, buttons down */
#define DL_HEAD         ((u32 **)0x800D0510)
#define CRY_ACTIVE      ((volatile s8 *)0x80090B8C) /* the cry player is set up */
#define CRY_BUFFER_SIZE 0x8400

#define BTN_Z       0x2000
#define BTN_L       0x0020
#define BTN_R       0x0010
#define BTN_C_UP    0x0008
#define BTN_C_DOWN  0x0004
#define BTN_C_LEFT  0x0002
#define BTN_C_RIGHT 0x0001

#define TEXT_FRAMES 75 /* menu frames: two and a half seconds */
#define TEXT_X      20 /* left of the preview model, under the name plate */
#define TEXT_Y      52

extern s32 s2_frame_end(void);          /* 0x80008648: the menu's end of frame      */
extern void s2_msg_system_end(void);    /* 0x8004C398                               */
extern void s2_cry_start(void *buffer); /* 0x80025F84: set the cry player up        */
extern void s2_cry_stop(void);          /* 0x8002602C                               */
extern void s2_cry_channel(s32 off);    /* 0x800251F8: 0 with start, 1 with stop    */
extern void s2_cry_play(s32 species);   /* 0x80026068: national number 1..251       */

static u16 pad_before;
static u8 step;      /* presses of the sequence seen so far */
static u8 on_select; /* the select screen was up last frame */
static u8 text_frames, text_which, text_player, text_second;
static u8 cry_wait, cry_species, cry_ours;

static const u16 sequence[3] = {BTN_R, BTN_L, BTN_Z};
static const u16 c_button[4] = {BTN_C_UP, BTN_C_RIGHT, BTN_C_DOWN, BTN_C_LEFT};

/* The cry player (the quiz's "whose cry is this?" uses it the same way)
 * needs a work buffer for as long as it is up.  RARE_ARENA is free on the
 * menu: the rare Pokemon's game is not running. */
static void cry_begin(s32 species) {
    if (*CRY_ACTIVE == 0) {
        s2_cry_start((void *)RARE_ARENA);
        s2_cry_channel(0);
        cry_ours = 1;
    }
    cry_species = (u8)species;
    cry_wait = 2; /* frames for the set-up to reach the audio thread */
}

static void cry_end(void) {
    if (cry_ours) {
        s2_cry_stop();
        s2_cry_channel(1);
    }
    cry_ours = 0;
    cry_wait = 0;
}

static void enable(s32 which, s32 player) {
    const struct rare_row *row = &rare_rows[which];
    u8 bit = (u8)(1 << player), second = 0;

    if (row->second && which != S2_RARE_DYNAMO) {
        /* (Thundering Dynamo: which of the two a player gets is the game's
         * choice, not ours: Pikachu's seats get Raichu, Voltorb's Electrode) */
        /* entered again for the same player: the other one */
        if (s2_rare_force[which] & bit) {
            s2_rare_alt[which] ^= bit;
        }
        second = (s2_rare_alt[which] & bit) != 0;
    }
    s2_rare_force[which] |= bit;
    text_which = (u8)which;
    text_player = (u8)player;
    text_second = second;
    text_frames = TEXT_FRAMES;
    cry_begin(second ? row->second : row->species);
}

static void watch_pad(void) {
    u32 state = *(volatile u32 *)(*(volatile u32 *)(FRAG_TABLE + MENU_MODULE * 8) + F_MENU_STATE);
    u16 held = *PAD1_HELD, fresh;
    s32 cursor, which, p;

    fresh = held & ~pad_before;
    pad_before = held;
    if (state == 0 || *(volatile s32 *)(state + MS_SCREEN) != SCREEN_SELECT) {
        on_select = 0;
        step = 0;
        return;
    }
    if (!on_select) {
        /* The select screen has just come up (again): an override that was
         * not used, because another game was played or nobody chose one,
         * is forgotten. */
        for (which = 0; which < S2_RARE_COUNT; which++) {
            s2_rare_force[which] = 0;
            s2_rare_alt[which] = 0;
        }
        on_select = 1;
        step = 0;
        return;
    }
    if (fresh == 0) {
        return;
    }
    cursor = *(volatile s32 *)(state + MS_SELECT + W_CURSOR);
    for (which = 0; which < S2_RARE_COUNT && rare_rows[which].cursor != cursor; which++) {
    }
    if (which == S2_RARE_COUNT) {
        step = 0;
        return;
    }
    if (step < 3) {
        step = fresh == sequence[step] ? step + 1 : fresh == BTN_R;
        return;
    }
    for (p = 0; p < 4; p++) {
        if (fresh == c_button[p]) {
            enable(which, p);
        }
    }
    step = fresh == BTN_R;
}

/* 5 x 7 letters drawn for this project: bit 4 is the left column. */
static const u8 glyph[][7] = {
    {0x0E, 0x11, 0x11, 0x1F, 0x11, 0x11, 0x11}, /* A */
    {0x1E, 0x11, 0x11, 0x1E, 0x11, 0x11, 0x1E}, /* B */
    {0x0E, 0x11, 0x10, 0x10, 0x10, 0x11, 0x0E}, /* C */
    {0x1E, 0x11, 0x11, 0x11, 0x11, 0x11, 0x1E}, /* D */
    {0x1F, 0x10, 0x10, 0x1E, 0x10, 0x10, 0x1F}, /* E */
    {0x1F, 0x10, 0x10, 0x1E, 0x10, 0x10, 0x10}, /* F */
    {0x0E, 0x11, 0x10, 0x17, 0x11, 0x11, 0x0F}, /* G */
    {0x11, 0x11, 0x11, 0x1F, 0x11, 0x11, 0x11}, /* H */
    {0x0E, 0x04, 0x04, 0x04, 0x04, 0x04, 0x0E}, /* I */
    {0x07, 0x02, 0x02, 0x02, 0x02, 0x12, 0x0C}, /* J */
    {0x11, 0x12, 0x14, 0x18, 0x14, 0x12, 0x11}, /* K */
    {0x10, 0x10, 0x10, 0x10, 0x10, 0x10, 0x1F}, /* L */
    {0x11, 0x1B, 0x15, 0x15, 0x11, 0x11, 0x11}, /* M */
    {0x11, 0x19, 0x15, 0x13, 0x11, 0x11, 0x11}, /* N */
    {0x0E, 0x11, 0x11, 0x11, 0x11, 0x11, 0x0E}, /* O */
    {0x1E, 0x11, 0x11, 0x1E, 0x10, 0x10, 0x10}, /* P */
    {0x0E, 0x11, 0x11, 0x11, 0x15, 0x12, 0x0D}, /* Q */
    {0x1E, 0x11, 0x11, 0x1E, 0x14, 0x12, 0x11}, /* R */
    {0x0F, 0x10, 0x10, 0x0E, 0x01, 0x01, 0x1E}, /* S */
    {0x1F, 0x04, 0x04, 0x04, 0x04, 0x04, 0x04}, /* T */
    {0x11, 0x11, 0x11, 0x11, 0x11, 0x11, 0x0E}, /* U */
    {0x11, 0x11, 0x11, 0x11, 0x11, 0x0A, 0x04}, /* V */
    {0x11, 0x11, 0x11, 0x15, 0x15, 0x1B, 0x11}, /* W */
    {0x11, 0x11, 0x0A, 0x04, 0x0A, 0x11, 0x11}, /* X */
    {0x11, 0x11, 0x0A, 0x04, 0x04, 0x04, 0x04}, /* Y */
    {0x1F, 0x01, 0x02, 0x04, 0x08, 0x10, 0x1F}, /* Z */
    {0x04, 0x0C, 0x04, 0x04, 0x04, 0x04, 0x0E}, /* 1 */
    {0x0E, 0x11, 0x01, 0x02, 0x04, 0x08, 0x1F}, /* 2 */
    {0x1F, 0x02, 0x04, 0x02, 0x01, 0x11, 0x0E}, /* 3 */
    {0x02, 0x06, 0x0A, 0x12, 0x1F, 0x02, 0x02}, /* 4 */
};
#define GLYPH_DIGIT 26
#define GLYPH_W     6 /* 5 columns and a gap */

/* RDP commands (the same in every microcode). */
#define RDP_PIPESYNC  0xE7000000u
#define RDP_SCISSOR   0xED000000u
#define RDP_OTHERMODE 0xEF000000u
#define RDP_FILLCOLOR 0xF7000000u
#define RDP_FILLRECT  0xF6000000u
#define CYCLE_FILL    0x00300000u
#define RED5551       0xF801F801u
#define BLACK5551     0x00010001u

static u32 *rect(u32 *dl, s32 x0, s32 y0, s32 x1, s32 y1) { /* inclusive corners */
    dl[0] = RDP_FILLRECT | (u32)x1 << 14 | (u32)y1 << 2;
    dl[1] = (u32)x0 << 14 | (u32)y0 << 2;
    return dl + 2;
}

static u32 *draw_glyph(u32 *dl, s32 g, s32 x, s32 y) {
    s32 row, col;

    for (row = 0; row < 7; row++) {
        u32 bits = glyph[g][row];
        for (col = 0; col < 5; col++) {
            s32 from = col;
            if (!(bits & (0x10 >> col)))
                continue;
            while (col < 4 && (bits & (0x10 >> (col + 1))))
                col++;
            dl = rect(dl, x + from, y + row, x + col, y + row);
        }
    }
    return dl;
}

/* "<NAME> ENABLED <n>P", red on a black strip, over the finished
 * picture (the frame's own drawing is complete at the hook). */
static void draw_text(void) {
    static const char tail[] = " ENABLED ";
    const char *name = text_which == S2_RARE_DYNAMO ? "RAICHU OR ELECTRODE"
                       : text_second                ? rare_rows[text_which].name2
                                                    : rare_rows[text_which].name;
    u32 *dl = *DL_HEAD;
    s32 x = TEXT_X, n = 0, i;
    char line[32];

    for (i = 0; name[i]; i++)
        line[n++] = name[i];
    for (i = 0; tail[i]; i++)
        line[n++] = tail[i];
    line[n++] = (char)('1' + text_player);
    line[n++] = 'P';

    *dl++ = RDP_PIPESYNC;
    *dl++ = 0;
    *dl++ = RDP_SCISSOR;
    *dl++ = (320 * 4) << 12 | (240 * 4);
    *dl++ = RDP_OTHERMODE | CYCLE_FILL;
    *dl++ = 0;
    *dl++ = RDP_FILLCOLOR;
    *dl++ = BLACK5551;
    dl = rect(dl, x - 3, TEXT_Y - 3, x + n * GLYPH_W + 1, TEXT_Y + 9);
    *dl++ = RDP_PIPESYNC;
    *dl++ = 0;
    *dl++ = RDP_FILLCOLOR;
    *dl++ = RED5551;
    for (i = 0; i < n; i++, x += GLYPH_W) {
        char c = line[i];
        if (c >= 'A' && c <= 'Z')
            dl = draw_glyph(dl, c - 'A', x, TEXT_Y);
        else if (c >= '1' && c <= '4')
            dl = draw_glyph(dl, GLYPH_DIGIT + c - '1', x, TEXT_Y);
    }
    *dl++ = RDP_PIPESYNC;
    *dl++ = 0;
    *DL_HEAD = dl;
}

/* Hook "rare_menu_frame": the menu's draw function ends its frame through
 * here, once a frame on every menu screen. */
s32 s2_rare_menu_frame(void) {
    watch_pad();
    if (cry_wait != 0 && --cry_wait == 0 && *CRY_ACTIVE != 0) {
        s2_cry_play(cry_species);
    }
    if (text_frames != 0) {
        text_frames--;
        draw_text();
    }
    return s2_frame_end();
}

/* Hook "rare_menu_exit": the menu fragment is about to return (a game was
 * chosen, or the mode is left): give the cry player's buffer back before
 * anything else can use it. */
void s2_rare_menu_exit(void) {
    cry_end();
    text_frames = 0;
    on_select = 0;
    step = 0;
    s2_msg_system_end();
}
