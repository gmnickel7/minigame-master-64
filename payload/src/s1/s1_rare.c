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
 * and four more in its per-frame animation code:
 *
 *   s1_snore_frame, s1_snore_face_frame
 *                   "go back to frame 24 / 119": where Drowzee's "asleep" and
 *                   "winner" animations start to repeat.  Hypno's stand-ins
 *                   stop on their last frame by themselves, so for a Hypno
 *                   seat the jump is left out.
 *
 * Everything the game does with a player afterwards (animation numbers,
 * frame numbers, the "Z" bubble) goes through the object's own model, so no
 * game logic changes: Hypno's animation table is rewritten once, in RAM, so
 * that the seven numbers Snore War uses name animations Hypno has.
 *
 * A seat is Hypno when the host asked for it (cb->character[seat], set by
 * the select screen's test code) or on a 1 in 10 roll.  The roll uses the
 * CPU counter, not the game's random numbers, so the game plays exactly as
 * it would have.  Kept for "Play again" only: the next pick of the game decides again.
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

/* A body animation, and one of its channels: how many values each of
 * scale / rotation / translation has (1 = the offset field is the value
 * itself) and where they start in the animation's packed value arrays. */
typedef struct S1AnimChannel {
    u8 scales, rots, moves, flags;
    s16 scale_at, rot_at, move_at;
} S1AnimChannel;

typedef struct S1Anim {
    s16 type;
    s16 pad2;
    s16 pad4;
    s16 loop_frame;
    u16 channels;
    u16 frames;
    S1AnimChannel *channel;
    s16 *scale;
    s16 *rot;
    s16 *move; /* 12-bit values */
} S1Anim;

/* A point a model marks while it is drawn ("the head is here"). */
typedef struct S1Mark {
    u16 id;
    u16 pad;
    float pos[3];
} S1Mark;

/* The part of a model object this file touches. */
typedef struct S1Object {
    u8 pad0[0x24];
    float pos[3];
    float scale[3];
    u8 pad3c[0xA7 - 0x3C];
    u8 marks;
    S1Mark mark[12];
} S1Object;

extern S1Model *func_80019D18(s32 id);
extern void func_8001BC34(void *obj, s32 arg1, s32 id, void *tree);
extern void func_80017464(void *obj, s32 frame); /* body animation: go to a frame */
extern void func_80017804(void *obj, s32 frame); /* face animation: go to a frame */
extern s16 func_80010500(s16 *packed, s32 index, s32 bits);
extern void *func_80005F5C(s32 size);
extern void *main_pool_alloc(u32 size, s32 side);
extern u32 main_pool_get_available(void);

/* Snore War's module (0x864) as loaded: its four player records, each with a
 * model object inside.  The module is relocated when it is loaded, so its
 * link addresses mean nothing at run time. */
#define SNORE_FRAGMENT_INDEX 0x54
#define SNORE_PLAYERS        0x4778u
#define SNORE_PLAYER_SZ      0x278u
#define SNORE_PLAYER_OBJ     0x28u

static S1Object *s1_snore_seat(u32 seat) {
    u8 *module = gFragments[SNORE_FRAGMENT_INDEX].vaddr;

    return (S1Object *)(module + SNORE_PLAYERS + seat * SNORE_PLAYER_SZ + SNORE_PLAYER_OBJ);
}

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
        if (cb->magic == CB_MAGIC && cb->character[i] != 0) {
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

/* Hypno's "faint" carries it more than its own height backwards, out of its
 * seat (and for the front seats off the screen).  Keep the hips over the seat
 * (sideways and front-to-back; up and down stays): each of those two
 * channels becomes the one value it starts with. */
static void s1_hypno_stay(S1Anim *a) {
    static const u8 axis[2] = {S1_HYPNO_ROOT_X, S1_HYPNO_ROOT_Z};
    u32 i;

    for (i = 0; i < 2; i++) {
        S1AnimChannel *c = &a->channel[axis[i]];

        if (axis[i] < a->channels && c->moves > 1) {
            c->move_at = func_80010500(a->move, c->move_at, 12);
            c->moves = 1;
        }
    }
}

/* Make the numbers Snore War uses name Hypno's animations. */
static int s1_hypno_remap(S1Model *m) {
    S1Anim *body[SNORE_ANIMS];
    void *face[SNORE_ANIMS];
    u32 i;

    if (m->trees < 1 || m->bodies < S1_HYPNO_BODIES || m->faces < S1_HYPNO_FACES) {
        return 0;
    }
    for (i = 0; i < SNORE_ANIMS; i++) {
        body[i] = (S1Anim *)m->body[s1_hypno_body[i]];
        face[i] = m->face[s1_hypno_face[i]];
    }
    for (i = 0; i < SNORE_ANIMS; i++) {
        m->body[i] = body[i];
        m->face[i] = face[i];
    }
    s1_hypno_stay(body[SNORE_ASLEEP]);
    s1_hypno_stay(body[SNORE_WINNER]);
    m->bodies = SNORE_ANIMS;
    m->faces = SNORE_ANIMS;
    return 1;
}

S1Model *s1_snore_load(s32 id) {
    S1Model *drowzee = func_80019D18(id);
    /* Decided once per pick of the game: "Play again" on the end menu sets
     * the game up again without a new pick and keeps the same seats. */
    u32 mask = gS1Vars->rare_decided ? gS1Vars->rare_mask : s1_rare_roll();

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
    gS1Vars->rare_decided = 1;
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
            S1Object *o = s1_snore_seat(i);

            for (k = 0; k < 3; k++) {
                o->scale[k] = o->scale[k] * S1_HYPNO_SCALE;
            }
        }
    }
    return func_80019D18(id);
}

static int s1_is_hypno(const void *obj) {
    u32 seat = (u32)((const u8 *)obj - (const u8 *)s1_snore_seat(0)) / SNORE_PLAYER_SZ;

    return seat < 4 && (gS1Vars->rare_mask >> seat & 1);
}

void s1_snore_frame(void *obj, s32 frame) {
    if (!s1_is_hypno(obj)) {
        func_80017464(obj, frame);
    }
}

void s1_snore_face_frame(void *obj, s32 frame) {
    if (!s1_is_hypno(obj)) {
        func_80017804(obj, frame);
    }
}

/* Snore War draws a seat's "Z" bubble at the first point its model marks:
 * Drowzee marks one, at its head.  Hypno's model marks eleven (feet first),
 * so give the game Hypno's head.  Runs once per seat and frame, in place of
 * a call the bubble code makes before it reads the point. */
void *s1_snore_gfx(s32 size) {
    u32 mask = gS1Vars->rare_mask;
    u32 i, k;

    for (i = 0; i < 4; i++) {
        if (mask >> i & 1) {
            S1Object *o = s1_snore_seat(i);
            u32 n = 12; /* the count is cleared before this runs; the marks stay */

            for (k = 1; k < n; k++) {
                if (o->mark[k].id == S1_HYPNO_HEAD_MARK) {
                    o->mark[0].pos[0] = o->mark[k].pos[0];
                    o->mark[0].pos[1] = o->mark[k].pos[1];
                    o->mark[0].pos[2] = o->mark[k].pos[2];
                    break;
                }
            }
        }
    }
    return func_80005F5C(size);
}

/*
 * Six more games: Magikarp's Splash (Seaking), Clefairy Says (Clefable),
 * Run, Rattata, Run (Raticate), Thundering Dynamo (Raichu for Pikachu,
 * Electrode for Voltorb), Rock Harden (Golem) and Dig! Dig! Dig!
 * (Sandslash).  Each game loads its players' mini-game model and gives its
 * tree to the player objects; two calls go through here:
 *
 *   s1_swap_load   the load of a player model: decide the rare seats (once
 *                  per pick, as for Hypno) and, if any, load the rare
 *                  Pokemon's battle model next to it;
 *   s1_swap_bind   the call that gives a player object its tree: a rare seat
 *                  gets the rare Pokemon's tree.
 *
 * The game then plays its own animation numbers on that tree.  The battle
 * model's tables are rewritten once, in RAM, so that each number the game
 * uses names a copy of the rare Pokemon's idle animation that carries the
 * game's own length, loop point and kind: everything the game times on
 * animations runs exactly as before.  A frame past the idle's own end shows
 * its last pose (the engine holds the last value of every channel).  The
 * size is set with the model's top joint scale.
 */
typedef struct S1Swap {
    u8 game;        /* the game's player model                  */
    u8 species;     /* the rare Pokemon's battle model          */
    u16 scale;      /* size, 1000 = as the battle model is      */
    u32 size : 31;  /* unpacked model file, bytes             */
    u32 motion : 1; /* 1 = the game's animations move the body (Magikarp's jump): keep that */
} S1Swap;

static const S1Swap s1_swap[S1_SWAP_KINDS] = {
    {0xAD, 119, 550, 0x1D7D0, 1}, /* Magikarp -> Seaking    */
    {0xB1, 36, 600, 0x1F3B0, 0},  /* Clefairy -> Clefable   */
    {0xAF, 20, 350, 0x1B510, 0},  /* Rattata -> Raticate    */
    {0xC5, 26, 800, 0x3A1C0, 0},  /* Pikachu -> Raichu      */
    {0xC6, 101, 800, 0x19500, 0}, /* Voltorb -> Electrode   */
    {0x9B, 76, 420, 0x2D3D0, 0},  /* Metapod -> Golem       */
    {0x9E, 76, 420, 0x2D3D0, 0},  /* Kakuna -> Golem        */
    {0xA1, 28, 600, 0x334F0, 1},  /* Sandshrew -> Sandslash */
};

static void s1_copy16(void *to, const void *from, u32 bytes) {
    volatile u16 *d = to; /* volatile: no memcpy call */
    const u16 *f = from;
    u32 i;

    for (i = 0; i < bytes / 2; i++) {
        d[i] = f[i];
    }
}

/* Copies of animation `from` with the length, loop point and kind of each of
 * the game's `n` animations (`game`); channels shared, or `chan` if given. */
static void **s1_swap_anims(void **game, u32 n, const S1Anim *from, S1AnimChannel *chan) {
    S1Anim *a = main_pool_alloc(n * (sizeof(S1Anim) + sizeof(void *)), 0);
    void **table;
    u32 i;

    if (a == 0) {
        return 0;
    }
    table = (void **)(a + n);
    for (i = 0; i < n; i++) {
        const S1Anim *g = game[i];

        s1_copy16(&a[i], from, sizeof(S1Anim));
        a[i].type = g->type & 3;
        a[i].loop_frame = g->loop_frame;
        a[i].frames = g->frames;
        if (chan != 0) {
            a[i].channel = chan;
        }
        table[i] = &a[i];
    }
    return table;
}

/* The position channels of the top joint and the hips (sideways, up,
 * front-to-back each). */

#define ROOT_LAST 5

/* Give `a` (a copy of the idle) the hip movement of the game's animation
 * `g`: the hip channels read the game's own values, every other position
 * channel keeps the idle's first value.  0 if there is no room. */
static int s1_swap_motion(S1Anim *a, const S1Anim *g) {
    S1AnimChannel *chan;
    u32 c;

    if (a->channels <= ROOT_LAST || g->channels <= ROOT_LAST) {
        return 1;
    }
    chan = main_pool_alloc(a->channels * sizeof(S1AnimChannel), 0);
    if (chan == 0) {
        return 0;
    }
    s1_copy16(chan, a->channel, a->channels * sizeof(S1AnimChannel));
    for (c = 0; c < a->channels; c++) {
        if (c <= ROOT_LAST) {
            chan[c].moves = g->channel[c].moves;
            chan[c].move_at = g->channel[c].move_at;
        } else if (chan[c].moves > 1) {
            chan[c].move_at = func_80010500(a->move, chan[c].move_at, 12);
            chan[c].moves = 1;
        }
    }
    a->channel = chan;
    a->move = g->move;
    return 1;
}

/* Fit a freshly loaded battle model to the game model `g`. */
static int s1_swap_fit(S1Model *m, const S1Model *g, u32 scale, u32 motion) {
    const S1Anim *idle;
    S1AnimChannel *chan = 0;
    void **body, **face = 0;
    u32 k;

    if (m->trees < 1 || m->bodies < 1 || g->bodies < 1) {
        return 0;
    }
    idle = m->body[0];
    if (scale != 1000 && idle->channels >= 3) {
        chan = main_pool_alloc(idle->channels * sizeof(S1AnimChannel), 0);
        if (chan == 0) {
            return 0;
        }
        s1_copy16(chan, idle->channel, idle->channels * sizeof(S1AnimChannel));
        for (k = 0; k < 3; k++) {
            chan[k].scales = 1;
            chan[k].scale_at = (s16)scale;
        }
    }
    body = s1_swap_anims(g->body, g->bodies, idle, chan);
    if (body == 0) {
        return 0;
    }
    for (k = 0; motion && k < g->bodies; k++) {
        if (!s1_swap_motion(body[k], g->body[k])) {
            return 0;
        }
    }
    if (g->faces != 0) {
        if (m->faces < 1) {
            return 0;
        }
        face = s1_swap_anims(g->face, g->faces, m->face[0], 0);
        if (face == 0) {
            return 0;
        }
    }
    m->body = body;
    m->bodies = g->bodies;
    m->face = face;
    m->faces = g->faces;
    return 1;
}

S1Model *s1_swap_load(s32 id) {
    S1Model *g = func_80019D18(id);
    volatile S1Vars *v = gS1Vars;
    const S1Swap *w = 0;
    u32 i, n;

    if (v->swap_binds >= 4 || v->swap_n > 4) {
        v->swap_binds = 0; /* a new set-up (or "Play again") */
        v->swap_n = 0;
    }
    for (i = 0; i < S1_SWAP_KINDS; i++) {
        if (s1_swap[i].game == id) {
            w = &s1_swap[i];
        }
    }
    if (g == 0 || w == 0 || v->swap_n >= 4) {
        return g;
    }
    if (!v->rare_decided) {
        v->rare_mask = s1_rare_roll();
        v->rare_decided = 1;
    }
    if (v->rare_mask == 0) {
        return g;
    }
    n = v->swap_n;
    for (i = 0; i < n; i++) {
        if (v->swap_species[i] == w->species) { /* Golem for both of Rock Harden's */
            v->swap_from[n] = (u32)g->tree[0];
            v->swap_to[n] = v->swap_to[i];
            v->swap_species[n] = w->species;
            v->swap_n = n + 1;
            return g;
        }
    }
    if (main_pool_get_available() >= (u32)w->size + S1_SWAP_RESERVE) {
        S1Model *m = func_80019D18(w->species);

        if (m != 0 && s1_swap_fit(m, g, w->scale, w->motion)) {
            v->swap_from[n] = (u32)g->tree[0];
            v->swap_to[n] = (u32)m->tree[0];
            v->swap_species[n] = w->species;
            v->swap_n = n + 1;
        }
    }
    return g;
}

void s1_swap_bind(void *obj, s32 arg1, s32 id, void *tree) {
    volatile S1Vars *v = gS1Vars;
    u32 seat = v->swap_binds++;
    u32 i;

    if (seat < 4 && (v->rare_mask >> seat & 1)) {
        for (i = 0; i < v->swap_n && i < 4; i++) {
            if (v->swap_from[i] == (u32)tree) {
                tree = (void *)v->swap_to[i];
                break;
            }
        }
    }
    func_8001BC34(obj, arg1, id, tree);
}
