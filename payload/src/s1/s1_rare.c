/*
 * Stadium 1 payload: a rare Hypno in Snore War.
 *
 * Snore War loads one Drowzee model and gives its tree to the four player
 * objects.  Three calls in the game's set-up function go through this file
 * (tables/s1_hooks.json):
 *
 *   s1_snore_load   the load of the Drowzee model: decide which seats are
 *                   Hypno this round and, if any, load Hypno's own model
 *                   (the full model the battles use; the same file format)
 *                   with the game's loader;
 *   s1_snore_bind   the call that gives a player object its tree: a Hypno
 *                   seat gets Hypno's tree;
 *   s1_snore_post   the first call after the four players are set up: fit
 *                   the Hypno seats to Drowzee's size.
 *
 * Everything the game does with a player afterwards (animation numbers,
 * frame numbers, the "Z" bubble) goes through the object's own model, so no
 * game logic changes: Hypno's animation table is rewritten once, in RAM, so
 * that the seven numbers Snore War uses name animations Hypno has.
 *
 * A seat is Hypno when the host asked for it (cb->character[seat], set by
 * the select screen's test code) or on a 1 in 20 roll.  The roll uses the
 * CPU counter, not the game's random numbers, so the game plays exactly as
 * it would have.  Nothing is kept: the next round decides again.
 *
 * Original code for this project.
 */
#include "s1.h"

/* A loaded model: what the model file's entry function returns. */
typedef struct S1Model {
    u16 id;
    u8 pad2;
    u8 trees;
    u8 bodies; /* body animations */
    u8 faces;  /* face animations */
    u16 pad6;
    void **tree;
    void **body;
    void **face;
} S1Model;

/* The part of a model object this file touches. */
typedef struct S1Object {
    u8 pad0[0x24];
    float pos[3];
    float scale[3];
} S1Object;

extern S1Model *func_80019D18(s32 id);
extern void func_8001BC34(void *obj, s32 arg1, s32 id, void *tree);

#define SNORE_PLAYER0   0x864047A0u /* first player's model object */
#define SNORE_PLAYER_SZ 0x278u

/* Snore War's animation numbers: 0..4 awake to drowsy, 5 asleep, 6 winner. */
static const u8 s1_hypno_body[SNORE_ANIMS] = {S1_HYPNO_BODY};
static const u8 s1_hypno_face[SNORE_ANIMS] = {S1_HYPNO_FACE};

static u32 s1_rare_roll(void) {
    volatile ControlBlock *cb = gControlBlock;
    u32 c = osGetCount();
    u32 mask = 0;
    u32 i;

    for (i = 0; i < 4; i++) {
        c ^= c >> 15;
        c *= 0x2C1B3C6Du;
        c ^= c >> 12;
        c += 0x9E3779B9u;
        if (cb->magic == CB_MAGIC && cb->character[i] == S1_SPECIES_HYPNO) {
            cb->character[i] = 0; /* asked for: this round only */
            mask |= 1u << i;
        } else if ((c >> 8) % S1_RARE_ODDS == 0) {
            mask |= 1u << i;
        }
    }
    if (cb->magic == CB_MAGIC) {
        cb->checksum = cb_checksum(cb);
    }
    return mask;
}

/* Make the numbers Snore War uses name Hypno's animations. */
static int s1_hypno_remap(S1Model *m) {
    void *body[SNORE_ANIMS], *face[SNORE_ANIMS];
    u32 i;

    if (m->trees < 1 || m->bodies < S1_HYPNO_BODIES || m->faces < S1_HYPNO_FACES) {
        return 0;
    }
    for (i = 0; i < SNORE_ANIMS; i++) {
        body[i] = m->body[s1_hypno_body[i]];
        face[i] = m->face[s1_hypno_face[i]];
    }
    for (i = 0; i < SNORE_ANIMS; i++) {
        m->body[i] = body[i];
        m->face[i] = face[i];
    }
    m->bodies = SNORE_ANIMS;
    m->faces = SNORE_ANIMS;
    return 1;
}

S1Model *s1_snore_load(s32 id) {
    S1Model *drowzee = func_80019D18(id);
    u32 mask = s1_rare_roll();

    gS1Vars->rare_tree = 0;
    gS1Vars->rare_seat = 0;
    if (mask != 0 && drowzee != 0) {
        S1Model *hypno = func_80019D18(S1_SPECIES_HYPNO);

        if (hypno != 0 && s1_hypno_remap(hypno)) {
            gS1Vars->rare_tree = (u32)hypno->tree[0];
        } else {
            mask = 0;
        }
    }
    gS1Vars->rare_mask = mask;
    gS1Vars->rare_rounds += mask != 0;
    return drowzee;
}

void s1_snore_bind(void *obj, s32 arg1, s32 id, void *tree) {
    u32 seat = gS1Vars->rare_seat++;

    if (seat < 4 && (gS1Vars->rare_mask >> seat & 1) && gS1Vars->rare_tree != 0) {
        tree = (void *)gS1Vars->rare_tree;
    }
    func_8001BC34(obj, arg1, id, tree);
}

S1Model *s1_snore_post(s32 id) {
    u32 mask = gS1Vars->rare_mask;
    u32 i, k;

    for (i = 0; i < 4; i++) {
        if (mask >> i & 1) {
            S1Object *o = (S1Object *)(SNORE_PLAYER0 + i * SNORE_PLAYER_SZ);

            for (k = 0; k < 3; k++) {
                o->scale[k] = o->scale[k] * S1_HYPNO_SCALE;
            }
        }
    }
    return func_80019D18(id);
}
