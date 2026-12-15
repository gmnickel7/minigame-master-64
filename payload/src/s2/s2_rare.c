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

/* The chance is 1 in s2_rare_odds per slot (0: never; tests set it). */
u8 s2_rare_odds = S2_RARE_ODDS;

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

u8 s2_rare_take(s32 which) {
    u8 mask = s2_rare_force[which];

    s2_rare_force[which] = 0;
    return mask;
}

/* Who is the rare Pokemon in the round that starts now: everybody the
 * override names, and each other slot with a chance of 1 in s2_rare_odds. */
u8 s2_rare_roll(s32 which) {
    u8 mask = s2_rare_take(which);
    s32 p;

    for (p = 0; p < 4; p++) {
        if (s2_rare_odds && rare_random() % s2_rare_odds == 0) {
            mask |= 1 << p;
        }
    }
    return mask;
}
