/*
 * Mini-Game Champion ceremony: the champion's Pokemon on the stand, also for
 * Stadium 1 games.  Original code for this project; docs/findings/stadium2.md
 * ("Champion ceremony") has the evidence.
 *
 * After each Stadium 2 game the engine credits every winner with the
 * Pokemon of that game (0x87F097B0: one count per stand species in the
 * player's record at ctx+0x2190).  At the end of the match the stand shows
 * the champion's Pokemon one after the other: the menu's lookup at
 * 0x87E14578 walks the 18 species slots of the stand list, takes the next
 * one the champion won with, and hands back its table entry (0x87E1ADC0, 52
 * bytes: species, animations, scale, rotation, position) and animations.
 *
 * Stadium 1 games credit nothing there (there is no Stadium 2 Pokemon of
 * theirs), and a champion without any credit made the original lookup loop
 * forever.  Here a Stadium 1 win is counted per player and game
 * (s2_credit_s1, from the award hook), and the lookup (hook
 * s2_cer_lookup, replacing 0x87E14578) cycles through both: the Stadium 2
 * species exactly as before, and for each Stadium 1 game won, that game's
 * Pokemon as a Stadium 2 model (the species of the select screen's
 * previews).  A Stadium 1 Pokemon is shown through a stand slot the
 * champion did not win with: the slot's Pokemon record is copied, given the
 * Stadium 1 species, and the slot points at the copy.
 */
#include "s2.h"

typedef float f32;

#define CER_SLOTS     18
#define CER_LIST_SLOT 0x88 /* list object: slots of 12 bytes from +0x88 */
#define CER_SLOT_SIZE 12
#define CER_WON_BIT   0x40000000u /* slot word 2: the champion won with it */
#define CER_ALT_BIT   0x80000000u /* slot word 2: second animation pair    */
#define CER_TABLE     0x1ADC0     /* in module 0x87E (the menu)            */
#define CER_ENTRY     52
#define CER_RECORD    0x5C /* the Pokemon record a slot points at   */

#define FRAG_TABLE  0x800CC630 /* loaded modules: {base, size} x n */
#define MENU_MODULE 0x6E

#define S1_GAMES 9 /* launcher ids 12..20 */

/* Wins in Stadium 1 games, per player and game (launcher id - 12); cleared
 * when a Champion match starts (s2_cer_new_match). */
static u8 s1_wins[4][S1_GAMES];

/* Stand entries for the Stadium 1 games, in the menu's 52-byte layout:
 * species, animation pair (+4 body, +8 face), second pair (+0x10, +0x14,
 * not used: the slots lent to these never have the alternative bit), the
 * scale (+0x1C), rotation (+0x20, s16 x 3) and position (+0x28).  Species
 * as the select screen's previews (payload/src/s2menu/selpage.c); the
 * scale is the preview's, times the stand/preview ratio of Pikachu, the one
 * Pokemon both have (3.0 / 3.4); Lickitung and Kakuna a little larger,
 * and Magikarp (its model's origin is mid-body) raised onto the pedestal,
 * as checked on forced ceremony pictures. */
struct cer_entry {
    u32 species;
    s32 anim[2];
    s32 one, two;
    s32 alt;
    s32 flag;
    f32 scale;
    s16 rot[3];
    s16 pad;
    f32 pos[3];
};

typedef char cer_entry_size[sizeof(struct cer_entry) == CER_ENTRY ? 1 : -1];

#define CER(sp, sc, y) {sp, {0, 0}, 1, 2, 0, 0, (sc) * (3.0f / 3.4f), {0, 0, 0}, 0, {0, (y), 0}}

static const struct cer_entry s1_entry[S1_GAMES] = {
    CER(129, 2.2f, 18.0f), /* Magikarp's Splash: Magikarp */
    CER(35, 2.6f, 0),      /* Clefairy Says: Clefairy */
    CER(19, 3.5f, 0),      /* Run, Rattata, Run: Rattata */
    CER(96, 1.6f, 0),      /* Snore War: Drowzee */
    CER(25, 3.4f, 0),      /* Thundering Dynamo: Pikachu */
    CER(108, 1.25f, 0),    /* Sushi-Go-Round: Lickitung */
    CER(23, 3.0f, 0),      /* Ekans' Hoop Hurl: Ekans */
    CER(14, 2.6f, 0),      /* Rock Harden: Kakuna */
    CER(27, 2.1f, 0),      /* Dig! Dig! Dig!: Sandshrew */
};

/* The lookup's own state: which candidate shows now (0..17 a stand slot,
 * 18 + g Stadium 1 game g), the slot lent to Stadium 1 Pokemon and its
 * original record, and the record copy. */
static s32 cer_shown = -1;
static u8 *cer_lent_list;
static s32 cer_lent = -1;
static u32 cer_lent_record;
static u32 cer_record[CER_RECORD / 4];

static u8 *menu_table(void) {
    return (u8 *)(*(volatile u32 *)(FRAG_TABLE + MENU_MODULE * 8) + CER_TABLE);
}

/* The champion: the player with the most tokens. */
static int champion(void) {
    int p, best = 0;

    for (p = 1; p < 4; p++) {
        if (*(s32 *)(gMiniCtx + CTX_CHAMP + 0x18 * p) >
            *(s32 *)(gMiniCtx + CTX_CHAMP + 0x18 * best)) {
            best = p;
        }
    }
    return best;
}

/* Stand table entry for slot i's Pokemon, 0 if the table has none. */
static u8 *s2_entry(u8 *list, int i) {
    u8 *rec = *(u8 **)(list + CER_LIST_SLOT + CER_SLOT_SIZE * i);
    u8 *t = menu_table();
    int k;

    if (rec == 0) {
        return 0;
    }
    for (k = 0; k < CER_SLOTS; k++) {
        if (*(u32 *)(t + CER_ENTRY * k) == rec[4]) {
            return t + CER_ENTRY * k;
        }
    }
    return 0;
}

static int s2_candidate(u8 *list, int i) {
    u32 w = *(u32 *)(list + CER_LIST_SLOT + CER_SLOT_SIZE * i + 8);

    return (w & CER_WON_BIT) && s2_entry(list, i) != 0;
}

static void restore_lent(void) {
    if (cer_lent >= 0 && cer_lent_list != 0) {
        *(u32 *)(cer_lent_list + CER_LIST_SLOT + CER_SLOT_SIZE * cer_lent) = cer_lent_record;
    }
    cer_lent = -1;
}

/* Lend a slot the champion did not win with to Stadium 1 game g. */
static int lend_slot(u8 *list, int g) {
    u32 *slot;
    u32 *rec;
    int i, k;

    if (cer_lent < 0 || cer_lent_list != list) {
        cer_lent = -1;
        for (i = 0; i < CER_SLOTS; i++) {
            slot = (u32 *)(list + CER_LIST_SLOT + CER_SLOT_SIZE * i);
            if (slot[0] != 0 && !(slot[2] & (CER_WON_BIT | CER_ALT_BIT))) {
                cer_lent = i;
                cer_lent_list = list;
                cer_lent_record = slot[0];
                break;
            }
        }
        if (cer_lent < 0) {
            return -1;
        }
    }
    rec = (u32 *)cer_lent_record;
    for (k = 0; k < CER_RECORD / 4; k++) {
        cer_record[k] = rec[k];
    }
    ((u8 *)cer_record)[4] = (u8)s1_entry[g].species;
    *(u32 *)(list + CER_LIST_SLOT + CER_SLOT_SIZE * cer_lent) = (u32)cer_record;
    return cer_lent;
}

/* Hook "s2_cer_lookup" (payload slot +0x128) at 0x87E14578: st+4 = the
 * stand list, st+8 = the slot shown, st+12 = its table entry; out1/out2 =
 * the animations.  Returns nonzero when another Pokemon is to be shown. */
s32 s2_cer_lookup(u8 *st, s32 *out1, s32 *out2) {
    u8 *list = *(u8 **)(st + 4);
    u8 *wins = s1_wins[champion()];
    s32 prev = cer_shown, c;
    int n, i;

    if (list == 0) {
        return 0;
    }
    /* Next candidate after the one shown: slots 0..17, then games 18.. */
    for (n = 1; n <= CER_SLOTS + S1_GAMES; n++) {
        c = (prev + n) % (CER_SLOTS + S1_GAMES);
        if (c < 0) {
            c += CER_SLOTS + S1_GAMES;
        }
        if (c < CER_SLOTS ? s2_candidate(list, c) : wins[c - CER_SLOTS] != 0) {
            break;
        }
    }
    if (n > CER_SLOTS + S1_GAMES) {
        /* Nothing won anywhere (not possible for a champion who won a
         * game; a board-only champion): leave the stand as it is. */
        *(u8 **)(st + 12) = menu_table();
        *out1 = *(s32 *)(menu_table() + 4);
        *out2 = *(s32 *)(menu_table() + 8);
        return 0;
    }
    if (c < CER_SLOTS) {
        u8 *e = s2_entry(list, c);
        u32 w = *(u32 *)(list + CER_LIST_SLOT + CER_SLOT_SIZE * c + 8);

        if (cer_lent >= 0 && cer_lent_list == list && c == cer_lent) {
            restore_lent();
        }
        *(s32 *)(st + 8) = c;
        *(u8 **)(st + 12) = e;
        *out1 = *(s32 *)(e + ((w & CER_ALT_BIT) ? 0x10 : 4));
        *out2 = *(s32 *)(e + ((w & CER_ALT_BIT) ? 0x14 : 8));
    } else {
        const struct cer_entry *e = &s1_entry[c - CER_SLOTS];

        i = lend_slot(list, c - CER_SLOTS);
        if (i < 0) {
            return 0;
        }
        *(s32 *)(st + 8) = i;
        *(const struct cer_entry **)(st + 12) = e;
        *out1 = e->anim[0];
        *out2 = e->anim[1];
    }
    cer_shown = c;
    return c != prev;
}

/* From the award hook (Champion, after a Stadium 1 game): count the win
 * for every player the engine marked as a winner, as 0x87F097B0 does for a
 * Stadium 2 game. */
void s2_credit_s1(void) {
    s32 g = (s8)gMiniCtx[CTX_GAME] - FOREIGN_FIRST;
    int p;

    if (g < 0 || g >= S1_GAMES) {
        return;
    }
    for (p = 0; p < 4; p++) {
        if (*(s16 *)(gMiniCtx + CTX_CHAMP + 0x18 * p + 0x16) < 0 && s1_wins[p][g] < 255) {
            s1_wins[p][g]++;
        }
    }
}

/* From the Champion pick hook: a match starts with nothing played and no
 * tokens anywhere. */
void s2_cer_new_match(u8 *ctx) {
    int p, g;

    for (p = 0; p < 4; p++) {
        if (*(s32 *)(ctx + CTX_CHAMP + 0x18 * p) != 0) {
            return;
        }
    }
    for (p = 0; p < 4; p++) {
        for (g = 0; g < S1_GAMES; g++) {
            s1_wins[p][g] = 0;
        }
    }
    cer_shown = -1;
    cer_lent = -1;
    cer_lent_list = 0;
}
