/*
 * Pichu's Power Plant (module 0x866): a player is Zapdos instead of Pichu,
 * one time in fifteen.  Original code for this project;
 * docs/findings/rare_pichu.md has the evidence.
 *
 * The game gives every player one of two mini-game models, by the species
 * of the Pokemon record the launcher hands it (25 -> Pikachu's 0xC9, any
 * other -> Pichu's 0x6B), loads the file and builds an object from it:
 *
 *     0x8004DDF4(id)                 load the model file       (module + 0x29D0)
 *     0x8004DFEC(heap, id, tint)     object from its node tree (module + 0x2A14)
 *
 * Both calls go through this file.  For a rare player the model is the
 * Pokemon's own, the one the battles and the select screen's previews use
 * (file archive 6, member = species), made usable in a mini-game the way
 * s2_jynx.c does it: its animations are read from file archive 7 and its
 * tables are replaced with tables in the game's order, and its own scale
 * (0.1, for the battles) is rewritten.
 *
 * Animations.  The game plays twelve body animations of its model, and the
 * face track of the same number with each:
 *
 *     0 waiting   1..4 turned to the right / left / upper / lower electrode
 *     5 the winner's dance (repeats)   6..8 three still poses, shown to the
 *     players who are behind near the end   9 a loser reels   10 a short
 *     start   11 a loser falls over and stays down
 *
 * For those Zapdos plays its own animation files: the winner spins, a loser
 * flinches and then drops to the floor with its wings folded.
 *
 * A species model has six animation files and no "turned" poses.  So a rare
 * Pokemon turns as a whole: every start of a body animation in the module
 * goes through s2_pichu_anim, which sets the rotation of the object that
 * shows a rare model to suit the animation (s2_pichu_turn), and the tables
 * name the animation file to play for each of the twelve.
 *
 * Timing.  The game's code waits for the end of some animations and for
 * certain frames of others, and shows a fallen loser's last animation over
 * and over.  So each of the twelve entries of a rare model is a copy of one
 * of the Pokemon's animation headers with the game's own length and kind
 * for that entry, and with the frame of the file to start at; the engine's
 * animation tick adds that frame only to what is drawn (s2_pichu_frame in
 * entry.S), so the frame the game reads runs exactly as with Pichu.
 *
 * Memory.  The game ends its loading with 745 KB of its main pool free (E),
 * and both models with all their animations take 300 KB.  They are loaded
 * into one block taken from the pool before the first player's file; the
 * pool is given back as a whole when the game ends.  A rare player's model
 * file is not loaded, so with rare players the game has at least 440 KB
 * left where it needs none after loading.  If the pool is ever shorter
 * than the block and a reserve, or a file does not look as expected, the
 * players get the game's own models, as if nothing had been rolled.
 *
 * Who is rare is decided in the launcher (hook s2_pichu_setup, the call
 * that hands the players their Pokemon records before a round started from
 * a select screen, a board or Who's the best?), so "Play again" in the end
 * menu keeps the same Pokemon.
 */
#include "s2.h"

#define KINDS        1 /* 0 Zapdos (the code allows more) */
#define PICHU_ANIMS  12
#define ANIM_FILES   6
#define POOL_RESERVE 0x40000 /* left to the game whatever happens */
#define BLOCK_SLACK  0x1000  /* arena headers, alignment, names */
#define MODEL_MAX    0x18000
#define ANIM_MAX     0x8000
#define ANIM_HEADER  0x1C   /* type, loop, channels, frames, four pointers */
#define ANIM_MARK    0x524B /* our copies of a header carry this and the first frame */

#define FILE_SPECIES_MODELS 6    /* member n = species n's model */
#define FILE_SPECIES_ANIMS  7    /* member n = species n's body animations */
#define MODEL_MODULE        0xEF /* model files are linked at 0x8FF00000 */

typedef u8 *(*accessor_fn)(s32, s32);

/* Engine functions (tables/s2_usa_symbols.ld). */
extern void *s2_model_file_load(s32 id);
extern void *s2_model_make(void *heap, s32 id, u32 tint);
extern u8 *s2_obj_make(void *heap, void *tree);
extern void *s2_arena_init(void *mem, u32 size);
extern void *s2_arena_alloc(void *arena, u32 size, s32 align);
extern accessor_fn s2_archive_member_load_to(void *arena, void *archive, u32 index);
extern void s2_rom_read(void *dest, u32 rom_start, u32 rom_end, s32 unused);
extern u32 s2_file_rom(s32 n);
extern s32 s2_anim_start(u8 *obj, s32 index);
extern void *s2_resolve_fragment_ptr(void *p);
extern void *main_pool_alloc(u32 size, s32 side);
extern u32 main_pool_get_available(void);
extern void s2_minigame_set_humans(u8 *ctx, u32 mask);
extern s32 s2_fragment_load_and_call(s32 a0, s32 a1, s32 a2, s32 a3, s32 a4);

const u8 s2_pichu_species[KINDS] = {145};

/* The animation file (in the Pokemon's member of archive 7) for each of the
 * game's twelve animations, and the face track with it. */
u8 s2_pichu_body[KINDS][PICHU_ANIMS] = {
    {0, 0, 0, 0, 0, 2, 0, 0, 0, 5, 5, 5},
};
u8 s2_pichu_face[KINDS][PICHU_ANIMS] = {
    {0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0},
};
/* The frame of the file at which each starts (see "Timing" above). */
u8 s2_pichu_first[KINDS][PICHU_ANIMS] = {
    {0, 0, 0, 0, 0, 0, 5, 26, 47, 0, 14, 45},
};

/* Length and kind (1 repeats, 2 stops on its last frame) of the game's own
 * twelve animations (Pichu's model 0x6B, read from the running game;
 * docs/findings/rare_pichu.md).  The game's code waits for the end of some and for
 * frames 12, 24 and 43 of others, so a rare Pokemon's run exactly as long. */
static const u8 pichu_frames[PICHU_ANIMS] = {24, 19, 19, 19, 19, 28, 3, 3, 3, 45, 10, 26};
static const u8 pichu_type[PICHU_ANIMS] = {1, 2, 2, 2, 2, 1, 2, 2, 2, 2, 2, 2};

/* The object's rotation (x, y, z; 0x10000 = a full turn) with each of the
 * game's animations.  TURN_KEEP leaves it as it is (the short start keeps
 * the turn it interrupts). */
#define TURN_KEEP 0x7FFF
#define TURNS(right, down, left, up)                                                               \
    {                                                                                              \
        {0, 0, 0},         right,     left,      up,        down,                                  \
        {0, 0, 0},         {0, 0, 0}, {0, 0, 0}, {0, 0, 0}, {0, 0, 0},                             \
        {TURN_KEEP, 0, 0}, {0, 0, 0},                                                              \
    }
#define ROT(x, y, z) {x, y, z}
s16 s2_pichu_turn[KINDS][PICHU_ANIMS][3] = {
    TURNS(ROT(0, 0x3000, 0), ROT(0x1000, 0, 0), ROT(0, -0x3000, 0), ROT(-0x1000, 0, 0)),
};

/* The Pokemon's own scale (16.16), in place of its model's 0.1. */
#define TREE_SCALE_AT 0x18
#define TREE_SCALE_OP 0x1C000000u
u32 s2_pichu_scale[KINDS] = {0x00005800};
/* An object that shows the Pokemon is raised by this much of its own
 * height scale (Zapdos hovers; its model's origin is the ground), and on
 * the instruction screen, where the object is not one of the players' own,
 * it is first made this much smaller. */
u8 s2_pichu_lift[KINDS][PICHU_ANIMS] = {
    {115, 115, 115, 115, 115, 80, 115, 115, 115, 115, 115, 35},
};
float s2_pichu_portrait[KINDS] = {0.7f};

/* Names.  The instruction screen names each player's Pokemon by species
 * and slot (Pichu: PICHUP, PICHUR, PIKCHO, PICHEPS); the game keeps the
 * four name pointers at PICHU_NAMES. */
#define PICHU_NAMES 0x86607334 /* char *[4], module 0x866's link address */
#define NAME_SIZE   12
const char s2_pichu_name[KINDS][4][NAME_SIZE] = {
    {"ZAPDOZE", "ZAPDOJO", "KAZAPDOS", "ZAPDASH"},
};

/* Object fields (the game's model objects and the objects that show them). */
#define OBJ_MODEL    0x0C       /* the model object shown */
#define OBJ_ROT      0x1E       /* s16 x, y, z */
#define OBJ_Y        0x28       /* float */
#define OBJ_SCALE    0x30       /* float x, y, z */
#define PICHU_OBJS   0x86607410 /* the four players' objects, module 0x866's link address */
#define PICHU_OBJ    0x168
#define MODEL_ACCESS 0x2C /* the model file's header accessor */

/* s2_pichu_kind[p]: 0 = the game's own Pokemon, 1 Zapdos, in the
 * round set up last (tests read it; "Play again" loads from it again). */
u8 s2_pichu_kind[4];
u32 s2_pichu_count; /* players shown as a rare Pokemon since power-on (tests) */

struct kind_files {
    accessor_fn file; /* the model file all players of this kind share */
    u32 tree;
    u32 model_dir[8]; /* one-member directory, in the engine's layout */
    u32 anim_rom;
    u32 anim_dir[4 + 4 * ANIM_FILES];
    char *names;
};
static struct kind_files files[KINDS] __attribute__((aligned(16)));
static void *block; /* this load: the arena in the game's pool */
static u8 *block_end;
/* The same two addresses for s2_pichu_frame (entry.S); {0, 0} while the
 * game is not running. */
u32 s2_pichu_block[2];
#define FITTED_MAX 12
static struct fitted { /* this load: objects moved to suit their model */
    u8 *obj;
    float y, scale; /* as written here last */
    float base;     /* where the game put it */
} fitted[FITTED_MAX];
static u8 fitted_n;
static u8 loaded; /* this load: bit k = kind k's files are ready */

static s32 in_block(const void *p) {
    return block && (u8 *)p >= (u8 *)block && (u8 *)p < block_end && ((u32)p & 3) == 0;
}

static u32 round16(u32 n) {
    return (n + 15) & ~15u;
}

/* Where kind k's files are on the cartridge and how much room they take;
 * 0 if they are not as expected. */
static u32 find_files(s32 k) {
    struct kind_files *f = &files[k];
    u32 species = s2_pichu_species[k];
    u32 rom, i, total;
    u32 head[4] __attribute__((aligned(16)));

    rom = s2_file_rom(FILE_SPECIES_MODELS);
    s2_rom_read(head, rom, rom + 0x10, 0);
    if (head[3] <= species) {
        return 0;
    }
    s2_rom_read(head, rom + 0x10 + 16 * species, rom + 0x20 + 16 * species, 0);
    f->model_dir[0] = MODEL_MODULE;
    f->model_dir[1] = rom;
    f->model_dir[2] = 0;
    f->model_dir[3] = 1;
    f->model_dir[4] = head[0];
    f->model_dir[5] = head[1];
    f->model_dir[6] = 0;
    f->model_dir[7] = 0;
    if (head[1] < 0x100 || head[1] > MODEL_MAX) {
        return 0;
    }

    rom = s2_file_rom(FILE_SPECIES_ANIMS);
    s2_rom_read(head, rom, rom + 0x10, 0);
    if (head[3] <= species) {
        return 0;
    }
    s2_rom_read(head, rom + 0x10 + 16 * species, rom + 0x20 + 16 * species, 0);
    f->anim_rom = rom + head[0];
    s2_rom_read(f->anim_dir, f->anim_rom, f->anim_rom + sizeof(f->anim_dir), 0);
    if (f->anim_dir[3] < ANIM_FILES) {
        return 0;
    }
    total = MODEL_MAX;
    for (i = 0; i < ANIM_FILES; i++) {
        u32 size = f->anim_dir[5 + 4 * i];

        if (size < 0x40 || size > ANIM_MAX || (size & 1) || (f->anim_dir[4 + 4 * i] & 1)) {
            return 0;
        }
        total += round16(size) + 16;
    }
    return total;
}

/* One animation file, ready to play (the engine's own loader for these,
 * 0x8004186C, turns four offsets in the header into pointers); 0 if it
 * cannot be had. */
static u8 *anim_load(struct kind_files *f, u32 file) {
    u32 off = f->anim_dir[4 + 4 * file], size = f->anim_dir[5 + 4 * file], i;
    u32 *buf, *hdr;

    buf = s2_arena_alloc(block, round16(size), 16);
    if (!buf) {
        return 0;
    }
    s2_rom_read(buf, f->anim_rom + off, f->anim_rom + off + size, 0);
    if (buf[0] > size - 0x1C || (buf[0] & 3)) {
        return 0;
    }
    hdr = (u32 *)((u8 *)buf + buf[0]);
    for (i = 3; i < 7; i++) {
        if (hdr[i] >= size) {
            return 0;
        }
        hdr[i] += (u32)buf;
    }
    return (u8 *)hdr;
}

/* Kind k's model and animations into the block, and its tables in the
 * game's order. */
static s32 load_files(s32 k) {
    struct kind_files *f = &files[k];
    accessor_fn acc;
    u8 *hdr, *anim[ANIM_FILES];
    u32 *trees, *faces, *tree, *body, *face;
    u32 i, nface;

    f->model_dir[6] = 0;
    acc = s2_archive_member_load_to(block, f->model_dir, 0);
    if (!in_block(acc)) {
        return 0;
    }
    hdr = acc(0, 0);
    if (!in_block(hdr) || hdr[3] < 1 || hdr[5] < 1) {
        return 0;
    }
    nface = hdr[5];
    trees = *(u32 **)(hdr + 8);
    faces = *(u32 **)(hdr + 16);
    if (!in_block(trees) || !in_block(faces)) {
        return 0;
    }
    tree = (u32 *)trees[0];
    if (!in_block(tree) || tree[TREE_SCALE_AT / 4] != TREE_SCALE_OP) {
        return 0;
    }
    for (i = 0; i < ANIM_FILES; i++) {
        anim[i] = anim_load(f, i);
        if (!anim[i]) {
            return 0;
        }
    }
    body = s2_arena_alloc(block, 4 * PICHU_ANIMS, 4);
    face = s2_arena_alloc(block, 4 * PICHU_ANIMS, 4);
    f->names = s2_arena_alloc(block, 4 * NAME_SIZE, 4);
    if (!body || !face || !f->names) {
        return 0;
    }
    /* From here on the file is this Pokemon for this game. */
    tree[TREE_SCALE_AT / 4 + 1] = s2_pichu_scale[k];
    tree[TREE_SCALE_AT / 4 + 2] = s2_pichu_scale[k];
    tree[TREE_SCALE_AT / 4 + 3] = s2_pichu_scale[k];
    for (i = 0; i < PICHU_ANIMS; i++) {
        u32 b = s2_pichu_body[k][i], t = s2_pichu_face[k][i];

        /* Each of the twelve gets its own copy of the animation's header,
         * with the game's own length and kind for that animation, followed
         * by the mark and the file's frame to start at (s2_pichu_frame in
         * entry.S adds it to the frame that is drawn).  The two that repeat
         * keep the file's length: nothing waits for their end. */
        u32 *src = (u32 *)anim[b < ANIM_FILES ? b : 0];
        u16 *copy = s2_arena_alloc(block, ANIM_HEADER + 4, 4);
        u32 w, total = ((u16 *)src)[5], first = s2_pichu_first[k][i];

        if (!copy) {
            return 0;
        }
        for (w = 0; w < ANIM_HEADER / 4; w++) {
            ((u32 *)copy)[w] = src[w];
        }
        copy[0] = pichu_type[i];
        if (pichu_type[i] == 1) {
            first = 0;
        } else {
            if (total < pichu_frames[i]) {
                return 0;
            }
            if (first + pichu_frames[i] > total) {
                first = total - pichu_frames[i];
            }
            copy[5] = pichu_frames[i];
        }
        copy[ANIM_HEADER / 2] = ANIM_MARK;
        copy[ANIM_HEADER / 2 + 1] = (u16)first;
        body[i] = (u32)copy;
        face[i] = faces[t < nface ? t : 0];
    }
    *(u32 **)(hdr + 12) = body;
    *(u32 **)(hdr + 16) = face;
    hdr[4] = PICHU_ANIMS;
    hdr[5] = PICHU_ANIMS;
    for (i = 0; i < 4 * NAME_SIZE; i++) {
        f->names[i] = s2_pichu_name[k][i / NAME_SIZE][i % NAME_SIZE];
    }
    f->file = acc;
    f->tree = (u32)tree;
    return 1;
}

/* A round's files: everything the kinds in play need, in one block from
 * the game's pool. */
static void load_round(void) {
    u32 need[KINDS], total = BLOCK_SLACK;
    s32 k, p;
    u8 want = 0;

    block = 0;
    loaded = 0;
    fitted_n = 0;
    s2_pichu_block[0] = 0;
    s2_pichu_block[1] = 0;
    for (p = 0; p < 4; p++) {
        if (s2_pichu_kind[p] >= 1 && s2_pichu_kind[p] <= KINDS) {
            want |= 1 << (s2_pichu_kind[p] - 1);
        }
    }
    if (!want) {
        return;
    }
    for (k = 0; k < KINDS; k++) {
        if ((want >> k) & 1) {
            need[k] = find_files(k);
            if (!need[k]) {
                return;
            }
            total += need[k];
        }
    }
    if (main_pool_get_available() < total + POOL_RESERVE) {
        return;
    }
    block = main_pool_alloc(total, 0);
    if (!block) {
        return;
    }
    block_end = (u8 *)block + total;
    s2_arena_init(block, total);
    for (k = 0; k < KINDS; k++) {
        if (((want >> k) & 1) && load_files(k)) {
            loaded |= 1 << k;
        }
    }
    if (loaded) {
        s2_pichu_block[0] = (u32)block;
        s2_pichu_block[1] = (u32)block_end;
    }
}

/* Hook s2_pichu_run: the launcher's call that runs the game's module.  When
 * it returns the pool is given back, and with it the block. */
s32 s2_pichu_run(s32 a0, s32 a1, s32 a2, s32 a3, s32 a4) {
    s32 ret = s2_fragment_load_and_call(a0, a1, a2, a3, a4);

    s2_pichu_done();
    return ret;
}

void s2_pichu_done(void) {
    block = 0;
    loaded = 0;
    fitted_n = 0;
    s2_pichu_block[0] = 0;
    s2_pichu_block[1] = 0;
}

/* Kind (0 Zapdos) of player p in this load, or -1. */
static s32 kind_of(s32 p) {
    s32 k = (s32)s2_pichu_kind[p & 3] - 1;

    return k >= 0 && k < KINDS && ((loaded >> k) & 1) ? k : -1;
}

/* Hook s2_pichu_setup: the launcher's call that hands the players their
 * Pokemon records before a round of this game. */
void s2_pichu_setup(u8 *ctx, u32 mask) {
    u8 zapdos;
    s32 p;

    s2_minigame_set_humans(ctx, mask);
    zapdos = s2_rare_roll(S2_RARE_ZAPDOS); /* the override, else 1 in 15 each */
    for (p = 0; p < 4; p++) {
        s2_pichu_kind[p] = (zapdos >> p) & 1;
    }
}

/* Hook s2_pichu_load: the game's `jal 0x8004DDF4` for player `player`. */
void *s2_pichu_load(s32 id, s32 player) {
    s32 k;

    if (player == 0) { /* the first player's file: the game is loading */
        load_round();
    }
    k = kind_of(player);
    if (k >= 0) {
        char **names = s2_resolve_fragment_ptr((void *)PICHU_NAMES);

        if (names) {
            names[player & 3] = files[k].names + NAME_SIZE * (player & 3);
        }
        return files[k].file;
    }
    return s2_model_file_load(id);
}

/* Attachment points.  A model's tree has "note this point" nodes (type
 * NODE_POINT, a tag at +0x18); drawing an object appends each one's place
 * to a table in the object (+0xA8, count at +0xA7), in tree order.  The
 * game puts a loser's dizzy stars over the table's FIRST point.  Pichu has
 * one, on its head; Zapdos has several, and its first is a wing tip.  So
 * every point of a rare model but the one named in s2_pichu_point becomes
 * a plain group node (NODE_GROUP: draws its children only), which makes
 * the head the first.  Nodes: type at +0, children (a ring through +8) at
 * +0xC. */
#define NODE_POINT 27 /* engine 0x8003C344 */
#define NODE_GROUP 28 /* engine 0x8003C370 */
#define NODE_TAG   0x18
#define NODE_DEPTH 24
const s16 s2_pichu_point[KINDS] = {11}; /* Zapdos: its head */

static void keep_one_point(u8 *node, s16 tag, s32 depth) {
    u8 *first, *child;

    if (!node || depth > NODE_DEPTH) {
        return;
    }
    if (node[0] == NODE_POINT && *(s16 *)(node + NODE_TAG) != tag) {
        node[0] = NODE_GROUP;
    }
    first = *(u8 **)(node + 0xC);
    for (child = first; child;) {
        keep_one_point(child, tag, depth + 1);
        child = *(u8 **)(child + 8);
        if (child == first) {
            break;
        }
    }
}

/* Hook s2_pichu_model: the game's `jal 0x8004DFEC` for player `player`.
 * The Pokemon keeps its own colours: the tint is the game's nickname colour
 * shift for its own models, and it is written into the model file, which
 * all players of a kind share. */
void *s2_pichu_model(void *heap, s32 id, u32 tint, s32 player) {
    s32 k = kind_of(player);
    u8 *obj;

    if (k < 0) {
        return s2_model_make(heap, id, tint);
    }
    obj = s2_obj_make(heap, (void *)files[k].tree);
    if (obj) {
        *(accessor_fn *)(obj + MODEL_ACCESS) = files[k].file;
        keep_one_point(obj, s2_pichu_point[k], 0);
        s2_pichu_count++;
    }
    return obj;
}

/* An object that shows kind k's model gets a place and a size that suit
 * the model.  The game sets both after it has started the object's first
 * animation, and again when it likes, so this is done at every start of an
 * animation: values that are not the ones written here last are the game's
 * own, and are adjusted. */
static void fit(u8 *obj, s32 k, s32 anim) {
    float *f = (float *)obj;
    u8 *own = s2_resolve_fragment_ptr((void *)PICHU_OBJS);
    struct fitted *t = 0;
    s32 i;

    for (i = 0; i < fitted_n; i++) {
        if (fitted[i].obj == obj) {
            t = &fitted[i];
        }
    }
    if (!t) {
        if (fitted_n == FITTED_MAX) {
            return;
        }
        t = &fitted[fitted_n++];
        t->obj = obj;
        t->scale = 0.0f;
        t->y = -1.0e9f;
    }
    if (!(own && obj >= own && obj < own + 4 * PICHU_OBJ) && f[OBJ_SCALE / 4 + 1] != t->scale) {
        f[OBJ_SCALE / 4] *= s2_pichu_portrait[k];
        f[OBJ_SCALE / 4 + 1] *= s2_pichu_portrait[k];
        f[OBJ_SCALE / 4 + 2] *= s2_pichu_portrait[k];
        t->scale = f[OBJ_SCALE / 4 + 1];
        t->y = -1.0e9f;
    }
    if (f[OBJ_Y / 4] != t->y) {
        t->base = f[OBJ_Y / 4]; /* the game has placed it (again) */
    }
    f[OBJ_Y / 4] = t->base + (float)s2_pichu_lift[k][anim] * f[OBJ_SCALE / 4 + 1];
    t->y = f[OBJ_Y / 4];
}

/* Hook s2_pichu_anim_*: every `jal 0x8003F210` of the module.  An object
 * that shows a rare model is turned to suit the animation. */
s32 s2_pichu_anim(u8 *obj, s32 anim) {
    u8 *model = obj ? *(u8 **)(obj + OBJ_MODEL) : 0;
    s32 k;

    if (model && loaded && anim >= 0 && anim < PICHU_ANIMS) {
        accessor_fn acc = *(accessor_fn *)(model + MODEL_ACCESS);

        for (k = 0; k < KINDS; k++) {
            if (((loaded >> k) & 1) && acc == files[k].file) {
                const s16 *turn = s2_pichu_turn[k][anim];

                fit(obj, k, anim);
                if (turn[0] != TURN_KEEP) {
                    s16 *rot = (s16 *)(obj + OBJ_ROT);

                    rot[0] = turn[0];
                    rot[1] = turn[1];
                    rot[2] = turn[2];
                }
            }
        }
    }
    return s2_anim_start(obj, anim);
}
