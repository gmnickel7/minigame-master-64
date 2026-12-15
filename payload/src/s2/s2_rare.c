/*
 * Stadium 2 payload: rare Pokemon, the part every rare Pokemon shares.
 *
 * s2_rare_force[which] holds the seats (bit p = port p) that were asked to be
 * the rare Pokemon in the next round of its game; s2_rare_take() hands the
 * seats to that round and forgets them, so they last one round.
 *
 * Original code for this project.
 */
#include "s2.h"

u8 s2_rare_force[S2_RARE_COUNT];

u8 s2_rare_take(int which) {
    u8 mask = s2_rare_force[which];

    s2_rare_force[which] = 0;
    return mask;
}
