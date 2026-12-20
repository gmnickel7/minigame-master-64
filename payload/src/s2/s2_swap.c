/*
 * Rare Pokemon in five more Stadium 2 mini-games: now and then a player of
 * Gutsy Golbat is Crobat, of Barrier Ball Wobbuffet, of Tumbling Togepi
 * Celebi and of Egg Emergency Blissey.
 * Original code for this project; docs/findings/rare_more.md has the
 * evidence.
 *
 * It is the method of s2_pichu.c, driven by a table (s2_swap_games) with
 * one entry per game.  Each of these games loads one mini-game model file
 * per player and builds an object from it:
 *
 *     0x8004DDF4(id)                 load the model file
 *     0x8004DFEC(heap, id, tint)     object from its node tree
 *
 * Both calls go through this file, as does the launcher's call that runs
 * the game's module (hooks in tables/s2_swap_hooks.json).  A rare player
 * gets the Pokemon's own model, the one the battles use (file archive 6,
 * member = species), with a table of animations in the game's order made of
 * the Pokemon's animation files (file archive 7).  Each entry is a copy of
 * an animation header with the game's own length and kind for that number,
 * so whatever the game waits for happens on the same frame as with its own
 * Pokemon; the copy names the frame of the file to start at, which the
 * engine's animation tick adds to the frame it draws (s2_pichu_frame in
 * entry.S, which looks at s2_pichu_block).
 *
 * Who is rare is decided once when the launcher starts the game, so "Play
 * again" keeps the same Pokemon.  The files go into one block taken from
 * the game's main pool before the first player's file, and only if the pool
 * has room to spare for it; a rare player's own model file is not loaded.
 * If anything is not as expected the players get the game's own models.
 */
#include "s2.h"

#define ANIMS_MAX   16
#define FILES_MAX   8
#define KINDS_MAX   2
#define BLOCK_SLACK 0x800
#define ANIM_MAX    0x8000
#define ANIM_HEADER 0x1C   /* type, loop, channels, frames, four pointers */
#define ANIM_MARK   0x524B /* our copies of a header carry this and the first frame */
#define ANIM_FREE                                                                                  \
    0x524C /* ...or this, the first frame, the length and the speed:                               \
            * drawn by the clock (s2_pichu_frame in entry.S) */
#define COPY_SIZE  (ANIM_HEADER + 8)
#define ROOT_FIRST 3 /* the hips: x, y, z */
#define ROOT_LAST  5
#ifndef BODY_ROT_MASK
#define BODY_ROT_MASK 0x00 /* bit c: the body joint's (channel c + 3) turn is added too */
#endif
#ifndef SWAP_ROT_MASK
#define SWAP_ROT_MASK 0x00 /* bit c: channel c's turn follows the game's model too */
#endif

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
extern s32 s2_fragment_load_and_call(s32 a0, s32 a1, s32 a2, s32 a3, s32 a4);
extern u32 s2_pichu_block[2];

#define NAME_SIZE 10

/* One Pokemon that can stand in for a game's own. */
struct swap_kind {
    u8 species;
    s8 point;    /* attachment point to keep first (keep_one_point), -1: all */
    u8 model_kb; /* room for the unpacked model file */
    u8 portrait; /* size on the instruction screen, percent of the game's */
    u16 scale;   /* 8.8: the model's own scale in place of its 0.1 */
    s16 lift;    /* added to the height of the model's root in every animation */
    u8 anims;    /* body animations of the game's own model */
    u8 speed;  /* the whole animation by the clock, this many times the engine's 30 frames a second;
                  0: by the game */
    u8 motion; /* 1: the hips move as the game's own model's do (rest: animation 1) */
    const u8 *frames; /* per animation: length of the game's own, + 0x80 if it repeats */
    const u8 *map;    /* per animation of the game: file, first frame, length (0: the game's) */
    const s8 *pose;   /* per animation: turn x, y, z (1/256 of a full turn), lift; or 0 */
    char name[4][NAME_SIZE];
};

struct swap_game {
    u32 rom;   /* the module's cartridge address: names the launcher's call */
    u32 names; /* link address of the instruction screen's four name pointers */
    u32 objs;  /* link address and size of the players' own display objects, or 0 */
    u16 obj_size;
    u8 rare; /* S2_RARE_* */
    u8 kinds;
    u8 sites;  /* 2: the game has two models per player (kind 0, kind 1) */
    u8 own_kb; /* the pool must have this much left beside the block */
    struct swap_kind kind[KINDS_MAX];
};

#include "s2_swap_data.h"

/* s2_swap_kind[p]: 0 = the game's own Pokemon, 1.. = kind + 1, in the game
 * the launcher started last (tests read and write it). */
u8 s2_swap_kind[4];
u32 s2_swap_count; /* players shown as a rare Pokemon since power-on (tests) */
u8 s2_swap_view;   /* tests: file + 1 shown for every animation, repeating */

struct kind_files {
    accessor_fn file; /* the model file all players of this kind share */
    u32 tree;
    u32 model_dir[8]; /* one-member directory, in the engine's layout */
    u32 anim_rom;
    u32 anim_dir[4 + 4 * FILES_MAX];
    u8 *anim[FILES_MAX];
};
static struct kind_files files[KINDS_MAX] __attribute__((aligned(16)));
static s32 own_id;                   /* the game's own model file */
static const struct swap_game *game; /* the game the launcher is running, or 0 */
static void *block;
static u8 *block_end;
static u8 loaded;  /* bit k = kind k's files are ready */
static u8 load_n;  /* calls of the load hook in this run */
static u8 model_n; /* calls of the model hook in this run */
#define FITTED_MAX 12
static struct fitted { /* objects moved to suit their model */
    u8 *obj;
    float y, scale; /* as written here last */
    float base;     /* where the game put it */
} fitted[FITTED_MAX];
static u8 fitted_n;

static s32 in_block(const void *p) {
    return block && (u8 *)p >= (u8 *)block && (u8 *)p < block_end && ((u32)p & 3) == 0;
}

static u32 round16(u32 n) {
    return (n + 15) & ~15u;
}

static s32 file_used(const struct swap_kind *k, u32 file) {
    u32 i;

    if (s2_swap_view) {
        return file == (u32)s2_swap_view - 1 || file == 0;
    }
    for (i = 0; i < k->anims; i++) {
        if (k->map[3 * i] == file) {
            return 1;
        }
    }
    return 0;
}

/* Where kind k's files are on the cartridge and how much room they take;
 * 0 if they are not as expected. */
static u32 find_files(s32 k) {
    const struct swap_kind *kind = &game->kind[k];
    struct kind_files *f = &files[k];
    u32 species = kind->species;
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
    if (head[1] < 0x100 || head[1] > (u32)kind->model_kb << 10) {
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
    total = (u32)kind->model_kb << 10;
    for (i = 0; i < FILES_MAX; i++) {
        u32 size = f->anim_dir[5 + 4 * i];

        f->anim[i] = 0;
        if (!file_used(kind, i)) {
            continue;
        }
        if (i >= f->anim_dir[3] || size < 0x40 || size > ANIM_MAX || (size & 1) ||
            (f->anim_dir[4 + 4 * i] & 1)) {
            return 0;
        }
        total += round16(size) + 16;
    }
    if (kind->motion) {
        total += kind->anims * 0xA00;
    }
    return total + 0x200;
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
    if (buf[0] > size - ANIM_HEADER || (buf[0] & 3)) {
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

/* A species model stands on its origin (or hovers over it); a mini-game
 * model may have its origin elsewhere.  The height of the model's root is
 * channel 4 of an animation (channels are x, y, z per joint; joint 0 does
 * not move): `moves` values of 12 bits packed in the animation's fourth
 * array from index `at`, or, if there is only one, `at` itself. */
#define ROOT_Y 4

static void lift_root(u8 *hdr, s32 lift) {
    u8 *ch = *(u8 **)(hdr + 0xC) + 10 * ROOT_Y;
    u8 *packed = *(u8 **)(hdr + 0x18);
    u32 n = ch[2], at = *(u16 *)(ch + 8), i;

    if (*(u16 *)(hdr + 8) <= ROOT_Y) {
        return;
    }
    if (n <= 1) {
        *(u16 *)(ch + 8) = (u16)((at + lift) & 0xFFF);
        return;
    }
    for (i = at; i < at + n; i++) {
        u8 *b = packed + i * 3 / 2;
        u32 v = i & 1 ? ((b[0] & 0xFu) << 8) | b[1] : ((u32)b[0] << 4) | (b[1] >> 4);

        v = (v + lift) & 0xFFF;
        if (i & 1) {
            b[0] = (u8)((b[0] & 0xF0) | (v >> 8));
            b[1] = (u8)v;
        } else {
            b[0] = (u8)(v >> 4);
            b[1] = (u8)((b[1] & 0x0F) | (v << 4));
        }
    }
}

/* Packed 12-bit values (the animations' rotation and position arrays). */
static u32 get12(const u8 *packed, u32 i) {
    const u8 *b = packed + i * 3 / 2;

    return i & 1 ? ((b[0] & 0xFu) << 8) | b[1] : ((u32)b[0] << 4) | (b[1] >> 4);
}

static void put12(u8 *packed, u32 i, u32 v) {
    u8 *b = packed + i * 3 / 2;

    v &= 0xFFF;
    if (i & 1) {
        b[0] = (u8)((b[0] & 0xF0) | (v >> 8));
        b[1] = (u8)v;
    } else {
        b[0] = (u8)(v >> 4);
        b[1] = (u8)((b[1] & 0x0F) | (v << 4));
    }
}

static s32 sext12(u32 v) {
    return (s32)(v << 20) >> 20;
}

/* Channel c of animation header h at frame 0: which = 0 scale, 1 rotation, 2 position. */
static u32 first_value(const u8 *h, u32 c, u32 which) {
    const u8 *ch = *(u8 **)(h + 0xC) + 10 * c;
    u32 at = *(u16 *)(ch + 4 + 2 * which);
    if (ch[which] <= 1) {
        return at;
    }
    if (which == 0) {
        return (u16)(*(s16 **)(h + 0x10))[at];
    }
    return get12(*(u8 **)(h + 0x10 + 4 * which), at);
}

/* Channel c of animation header h at frame f (held at its last value). */
static u32 value_at(const u8 *h, u32 c, u32 which, u32 f) {
    const u8 *ch = *(u8 **)(h + 0xC) + 10 * c;

    if (ch[which] <= 1) {
        return first_value(h, c, which);
    }
    if (f >= ch[which]) {
        f = ch[which] - 1u;
    }
    return get12(*(u8 **)(h + 0x10 + 4 * which), *(u16 *)(ch + 4 + 2 * which) + f);
}

/* The copy `copy` (of the game's animation `g`) on the Pokemon: every joint
 * holds the pose of its idle `idle` at frame 0, the hips move and turn as
 * the game's own model's do, measured from the game's resting animation
 * `rest` and fitted to the size (`ratio`). */
static s32 motion(u8 *copy, const u8 *idle, const u8 *g, const u8 *rest, float ratio) {
    u32 n = *(u16 *)(idle + 8), c, f, w, nr = 0, nm = 0;
    u8 *chan, *rot, *move;
    const u8 *gch = *(u8 **)(g + 0xC);

    if (n <= ROOT_LAST || *(u16 *)(g + 8) <= ROOT_LAST + 3 || *(u16 *)(rest + 8) <= ROOT_LAST + 3) {
        return 0;
    }
    for (c = ROOT_FIRST; c <= ROOT_LAST + 3; c++) {
        nr += gch[10 * c + 1];
        nm += gch[10 * c + 2];
    }
    chan = s2_arena_alloc(block, 10 * n + (nr + nm) * 2 + 8, 4);
    if (!chan) {
        return 0;
    }
    rot = chan + 10 * n;
    move = rot + nr * 2 + 4;
    for (c = 0; c < n; c++) {
        u8 *ch = chan + 10 * c;

        for (w = 0; w < 3; w++) {
            ch[w] = 1;
            *(u16 *)(ch + 4 + 2 * w) = (u16)first_value(idle, c, w);
        }
        ch[3] = (*(u8 **)(idle + 0xC))[10 * c + 3];
    }
    nr = 0;
    nm = 0;
    for (c = ROOT_FIRST; c <= ROOT_LAST; c++) {
        u8 *ch = chan + 10 * c;

        for (w = 1; w < 3; w++) {
            u32 use = w == 2 ? 3 : ((SWAP_ROT_MASK >> c) & 1) | (((BODY_ROT_MASK >> c) & 1) << 1);
            u32 cnt = 0, j;
            u8 *dst = w == 1 ? rot : move;
            u32 *k = w == 1 ? &nr : &nm;
            s32 base = w == 1 ? (s32)first_value(idle, c, 1) : sext12(first_value(idle, c, 2));

            for (j = 0; j < 2; j++) {
                if (((use >> j) & 1) && gch[10 * (c + 3 * j) + w] > cnt) {
                    cnt = gch[10 * (c + 3 * j) + w];
                }
            }
            if (cnt < 1) {
                continue;
            }
            for (f = 0; f < cnt; f++) {
                s32 d = 0;

                for (j = 0; j < 2; j++) {
                    if ((use >> j) & 1) {
                        u32 cj = c + 3 * j;
                        s32 v = sext12(value_at(g, cj, w, f)) - sext12(first_value(rest, cj, w));

                        d += w == 1 ? v : (s32)((float)v * ratio);
                    }
                }
                if (cnt == 1) {
                    *(u16 *)(ch + 4 + 2 * w) = (u16)((base + d) & 0xFFF);
                } else {
                    put12(dst, *k + f, (u32)(base + d));
                }
            }
            if (cnt > 1) {
                ch[w] = (u8)cnt;
                *(u16 *)(ch + 4 + 2 * w) = (u16)*k;
                *k += cnt;
            }
        }
    }
    *(u16 *)(copy + 8) = (u16)n;
    *(u8 **)(copy + 0xC) = chan;
    *(u8 **)(copy + 0x10) = *(u8 **)(idle + 0x10);
    *(u8 **)(copy + 0x14) = rot;
    *(u8 **)(copy + 0x18) = move;
    return 1;
}

/* Kind k's model and animations into the block, and its tables in the
 * game's order. */
static s32 load_files(s32 k) {
    const struct swap_kind *kind = &game->kind[k];
    struct kind_files *f = &files[k];
    accessor_fn acc;
    u8 *hdr;
    u32 *trees, *faces, *tree, *body, *face;
    u32 i, anims = kind->anims, scale;
    u32 **own_body = 0;
    float ratio = 1.0f;

    f->model_dir[6] = 0;
    acc = s2_archive_member_load_to(block, f->model_dir, 0);
    if (!in_block(acc)) {
        return 0;
    }
    hdr = acc(0, 0);
    if (!in_block(hdr) || hdr[3] < 1 || hdr[5] < 1) {
        return 0;
    }
    trees = *(u32 **)(hdr + 8);
    faces = *(u32 **)(hdr + 16);
    if (!in_block(trees) || !in_block(faces)) {
        return 0;
    }
    tree = (u32 *)trees[0];
    if (!in_block(tree) || tree[6] != 0x1C000000u) {
        return 0;
    }
    for (i = 0; i < FILES_MAX; i++) {
        if (file_used(kind, i)) {
            f->anim[i] = anim_load(f, i);
            if (!f->anim[i]) {
                return 0;
            }
            if (kind->lift) {
                lift_root(f->anim[i], kind->lift);
            }
        }
    }
    body = s2_arena_alloc(block, 4 * anims, 4);
    face = s2_arena_alloc(block, 4 * anims, 4);
    if (!body || !face) {
        return 0;
    }
    scale = (u32)kind->scale << 8;
    if (kind->motion) {
        /* the game's own model, for the way its hips move */
        accessor_fn own = s2_model_file_load(own_id);
        u8 *oh = own ? own(0, 0) : 0;
        u32 *otree;

        if (!oh || oh[4] < anims || anims < 2) {
            return 0;
        }
        own_body = *(u32 ***)(oh + 12);
        otree = (u32 *)(*(u32 **)(oh + 8))[0];
        if (otree[6] == 0x1C000000u && otree[7]) {
            ratio = (float)otree[7] / (float)scale;
        }
    }
    /* From here on the file is this Pokemon for this game: its size (a
     * node tree starts with the model's own scale, command 0x1C)... */
    tree[7] = scale;
    tree[8] = scale;
    tree[9] = scale;
    /* ...and the game's animations. */
    for (i = 0; i < anims; i++) {
        u32 file = kind->map[3 * i], first = kind->map[3 * i + 1], len = kind->map[3 * i + 2];
        u32 repeats = kind->frames[i] & 0x80, total, w;
        u32 *src;
        u16 *copy = s2_arena_alloc(block, COPY_SIZE, 4);

        if (s2_swap_view) {
            file = s2_swap_view - 1;
            first = 0;
            len = 0;
            repeats = 1;
        }
        src = (u32 *)f->anim[file < FILES_MAX ? file : 0];
        if (!copy || !src) {
            return 0;
        }
        for (w = 0; w < ANIM_HEADER / 4; w++) {
            ((u32 *)copy)[w] = src[w];
        }
        total = ((u16 *)src)[5];
        if (first >= total) {
            first = total - 1;
        }
        if (!len) {
            len = repeats ? total - first : (kind->frames[i] & 0x7Fu);
        }
        if (first + len > total) {
            if (repeats || total < len) {
                len = total - first;
            } else {
                first = total - len;
            }
        }
        copy[0] = repeats ? 1 : 2;
        copy[5] = (u16)len;
        copy[ANIM_HEADER / 2] = ANIM_MARK;
        copy[ANIM_HEADER / 2 + 1] = (u16)first;
        if (kind->speed && !s2_swap_view) {
            copy[ANIM_HEADER / 2] = ANIM_FREE;
            copy[ANIM_HEADER / 2 + 2] = (u16)(total - first);
            copy[ANIM_HEADER / 2 + 3] = kind->speed;
        }
        if (own_body &&
            !motion((u8 *)copy, (u8 *)src, (u8 *)own_body[i], (u8 *)own_body[1], ratio)) {
            return 0;
        }
        body[i] = (u32)copy;
        face[i] = faces[0];
    }
    *(u32 **)(hdr + 12) = body;
    *(u32 **)(hdr + 16) = face;
    hdr[4] = (u8)anims;
    hdr[5] = (u8)anims;
    f->file = acc;
    f->tree = (u32)tree;
    return 1;
}

/* A run's files: everything the kinds in play need, in one block from the
 * game's pool. */
static void load_round(void) {
    u32 need[KINDS_MAX], total = BLOCK_SLACK;
    s32 k, p;
    u8 want = 0;

    block = 0;
    loaded = 0;
    fitted_n = 0;
    for (p = 0; p < 4; p++) {
        if (s2_swap_kind[p] >= 1 && s2_swap_kind[p] <= game->kinds) {
            want |= 1 << (s2_swap_kind[p] - 1);
        }
    }
    if (!want) {
        return;
    }
    if (game->sites > 1) {
        want = 3;
    }
    for (k = 0; k < game->kinds; k++) {
        if ((want >> k) & 1) {
            need[k] = find_files(k);
            if (!need[k]) {
                return;
            }
            total += need[k];
        }
    }
    if (main_pool_get_available() < total + ((u32)game->own_kb << 10)) {
        return;
    }
    block = main_pool_alloc(total, 0);
    if (!block) {
        return;
    }
    block_end = (u8 *)block + total;
    s2_arena_init(block, total);
    for (k = 0; k < game->kinds; k++) {
        if (((want >> k) & 1) && load_files(k)) {
            loaded |= 1 << k;
        }
    }
    if (loaded) {
        s2_pichu_block[0] = (u32)block;
        s2_pichu_block[1] = (u32)block_end;
    }
}

static void forget(void) {
    game = 0;
    block = 0;
    loaded = 0;
    fitted_n = 0;
    load_n = 0;
    model_n = 0;
    s2_pichu_block[0] = 0;
    s2_pichu_block[1] = 0;
}

/* Hook s2_swap_run_*: the launcher's call that loads and runs one of these
 * games' modules.  Who is rare is decided here: the select screen's
 * override, else one chance in s2_rare_odds[] per player.  When the game returns its pool
 * is given back, and with it the block. */
s32 s2_swap_run(s32 a0, s32 a1, s32 a2, s32 a3, s32 a4) {
    s32 ret;
    u32 i, p;

    forget();
    for (i = 0; i < SWAP_GAMES; i++) {
        if (s2_swap_games[i].rom == (u32)a1) {
            u8 mask;

            game = &s2_swap_games[i];
            mask = s2_rare_roll(game->rare);
            for (p = 0; p < 4; p++) {
                s2_swap_kind[p] = (mask >> p) & 1;
            }
        }
    }
    ret = s2_fragment_load_and_call(a0, a1, a2, a3, a4);
    forget();
    return ret;
}

/* Kind for the n-th call of a hook in this run, or -1: the calls come once
 * per player in order (twice in a game with two models per player). */
static s32 kind_of(s32 n) {
    s32 k;

    if (!game) {
        return -1;
    }
    k = (s32)s2_swap_kind[(n / game->sites) & 3] - 1;
    if (k >= 0 && game->sites > 1) {
        k = n % game->sites;
    }
    return k >= 0 && k < game->kinds && ((loaded >> k) & 1) ? k : -1;
}

static void set_name(s32 p, s32 k) {
    char **names = s2_resolve_fragment_ptr((void *)game->names);

    p = (p / game->sites) & 3;
    if (names && k >= 0) {
        names[p] = (char *)game->kind[k].name[p];
    }
}

/* Hook s2_swap_load_*: the game's `jal 0x8004DDF4` in its player loop, once
 * per player in order. */
void *s2_swap_load(s32 id) {
    s32 p = load_n++, k;

    if (game) {
        if (p == 0) { /* the first player's file: the game is loading */
            own_id = id;
            load_round();
        }
        k = kind_of(p);
        if (k >= 0) {
            set_name(p, k);
            return files[k].file;
        }
    }
    return s2_model_file_load(id);
}

/* Attachment points: as in s2_pichu.c, every "note this point" node of a
 * rare model but the one tagged `tag` becomes a plain group node, so that
 * the point the game reads first is that one. */
#define NODE_POINT 27
#define NODE_GROUP 28
#define NODE_TAG   0x18
#define NODE_DEPTH 24

static void keep_one_point(u8 *node, s32 tag, s32 depth) {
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

/* Hook s2_swap_model_*: the game's `jal 0x8004DFEC` (or 0x8004E018 with
 * tree 0) in its player loop.  The Pokemon keeps its own colours: the tint
 * is written into the model file, which all players of a kind share. */
void *s2_swap_model(void *heap, s32 id, u32 tint) {
    s32 p = model_n++, k = kind_of(p);
    u8 *obj;

    if (k < 0) {
        return s2_model_make(heap, id, tint);
    }
    obj = s2_obj_make(heap, (void *)files[k].tree);
    if (obj) {
        *(accessor_fn *)(obj + 0x2C) = files[k].file;
        if (game->kind[k].point >= 0) {
            keep_one_point(obj, game->kind[k].point, 0);
        }
        set_name(p, k);
        s2_swap_count++;
    }
    return obj;
}

/* Object fields (the objects that show a model object). */
#define OBJ_MODEL 0x0C /* the model object shown */
#define OBJ_ROT   0x1E /* s16 x, y, z */
#define OBJ_Y     0x28 /* float */
#define OBJ_SCALE 0x30 /* float x, y, z */

/* An object that shows a rare model gets a place and a size that suit the
 * model (see s2_pichu.c: values that are not the ones written here last
 * are the game's own, and are adjusted). */
static void fit(u8 *obj, const struct swap_kind *kind, s32 lift) {
    float *f = (float *)obj;
    u8 *own = game->objs ? s2_resolve_fragment_ptr((void *)game->objs) : 0;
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
    if (kind->portrait != 100 && !(own && obj >= own && obj < own + 4 * game->obj_size) &&
        f[OBJ_SCALE / 4 + 1] != t->scale) {
        float s = (float)kind->portrait * 0.01f;

        f[OBJ_SCALE / 4] *= s;
        f[OBJ_SCALE / 4 + 1] *= s;
        f[OBJ_SCALE / 4 + 2] *= s;
        t->scale = f[OBJ_SCALE / 4 + 1];
        t->y = -1.0e9f;
    }
    if (lift) {
        if (f[OBJ_Y / 4] != t->y) {
            t->base = f[OBJ_Y / 4]; /* the game has placed it (again) */
        }
        f[OBJ_Y / 4] = t->base + (float)lift * f[OBJ_SCALE / 4 + 1];
        t->y = f[OBJ_Y / 4];
    }
}

/* Hook s2_swap_anim_*: every `jal 0x8003F210` of the modules.  An object
 * that shows a rare model is placed and turned to suit the animation. */
s32 s2_swap_anim(u8 *obj, s32 anim) {
    u8 *model = obj ? *(u8 **)(obj + OBJ_MODEL) : 0;
    s32 k;

    if (model && game && loaded && anim >= 0) {
        accessor_fn acc = *(accessor_fn *)(model + 0x2C);

        for (k = 0; k < game->kinds; k++) {
            if (((loaded >> k) & 1) && acc == files[k].file) {
                const struct swap_kind *kind = &game->kind[k];
                const s8 *pose = kind->pose && anim < kind->anims ? kind->pose + 4 * anim : 0;

                fit(obj, kind, pose ? pose[3] : 0);
                if (pose && pose[0] != -128) {
                    s16 *rot = (s16 *)(obj + OBJ_ROT);

                    rot[0] = (s16)(pose[0] << 8);
                    rot[1] = (s16)(pose[1] << 8);
                    rot[2] = (s16)(pose[2] << 8);
                }
            }
        }
    }
    return s2_anim_start(obj, anim);
}
