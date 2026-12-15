/*
 * Stadium 2 payload: rare Scizor in Clear Cut Challenge.
 * Original code for this project.
 *
 * Clear Cut Challenge picks each player's model from the species of the
 * Pokemon record the launcher hands it: Pinsir, Scyther, or (any other
 * species) the game's own mini-game Scizor, which the original only shows
 * for a Scizor brought over with the Transfer Pak.  Scizor runs the same
 * code as Scyther; only the model and its animations differ.
 *
 * Hook "s2_scizor_setup" (tables/s2_scizor_hooks.json) replaces the
 * launcher's `jal s2_minigame_set_humans` of the Clear Cut case.  That call
 * stores one record pointer per player at ctx + 8 + 0x6C0 * i before every
 * round.  Computer players share records, so a rare slot gets a private
 * copy with the species changed and its pointer is moved to the copy.  The
 * next call stores fresh pointers again: the change lasts one round.
 */
#include "s2.h"

#define PLAYER_SIZE    0x6C0
#define PLAYER_RECORD  8    /* pointer to the Pokemon record in use */
#define RECORD_SIZE    92
#define RECORD_SPECIES 4
#define RECORD_NAME    0x38
#define SPECIES_SCIZOR 212

extern void s2_minigame_set_humans(u8 *ctx, u32 mask);
extern u32 osGetCount(void);

/* bit p = player p is Scizor in the next round (then cleared).  Set by the
 * select screen's test code; the emulator tests write it directly. */
u8 s2_scizor_force;
/* 0 = no random Scizor (tests); otherwise one chance in this many per slot. */
u8 s2_scizor_odds = 20;
/* bit p = player p was Scizor in the round set up last (tests read it). */
u8 s2_scizor_last;

static u8 scizor_record[4][RECORD_SIZE];
static const char scizor_name[] = "SCIZOR";

/* The game's own random numbers are left alone, so a round plays out the
 * same with or without this file: the roll comes from the CPU counter. */
static u32 scizor_roll(u32 slot) {
    u32 x = osGetCount() + slot * 0x9E3779B9u;

    x ^= x >> 16;
    x *= 0x7FEB352Du;
    x ^= x >> 15;
    x *= 0x846CA68Bu;
    x ^= x >> 16;
    return x;
}

void s2_scizor_setup(u8 *ctx, u32 mask) {
    u32 rare = s2_scizor_force & 15;
    u32 i, k;

    s2_minigame_set_humans(ctx, mask);
    s2_scizor_force = 0;
    for (i = 0; i < 4; i++) {
        if (s2_scizor_odds != 0 && scizor_roll(i) % s2_scizor_odds == 0) {
            rare |= 1u << i;
        }
    }
    s2_scizor_last = (u8)rare;
    for (i = 0; i < 4; i++) {
        u8 **slot = (u8 **)(ctx + PLAYER_SIZE * i + PLAYER_RECORD);
        u8 *rec = scizor_record[i];

        if ((rare >> i & 1) == 0 || *slot == 0) {
            continue;
        }
        for (k = 0; k < RECORD_SIZE; k++) {
            rec[k] = (*slot)[k];
        }
        rec[RECORD_SPECIES] = SPECIES_SCIZOR;
        for (k = 0; k < sizeof(scizor_name); k++) {
            rec[RECORD_NAME + k] = (u8)scizor_name[k];
        }
        *slot = rec;
    }
}
