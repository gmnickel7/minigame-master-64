/*
 * Streaming Stampede (module 0x869): a player is Jynx instead of Cleffa or
 * Igglybuff, one time in twenty.  Original code for this project;
 * docs/findings/rare.md has the evidence.
 *
 * The game loads one model file per player (file archive 12: 0x72/0xBA
 * Cleffa, 0x77/0xCD Igglybuff) and builds an object from it:
 *
 *     0x8004DDF4(id)                 load the model file
 *     0x8004DFEC(heap, id, tint)     object from the file's node tree
 *
 * Both calls go through this file (hooks s2_jynx_load_* and
 * s2_jynx_model_*, s2 = player).  For a rare player the model is Jynx's
 * own, the one the battles and the select screen's previews use (file
 * archive 6, member = species).  The two kinds of model file have the same
 * layout: a code module whose entry returns a header
 *
 *     +0  u16 id   +3 u8 trees   +4 u8 body animations   +5 u8 face tracks
 *     +8  tree table   +0xC body animation table   +0x10 face track table
 *
 * with two differences.
 *
 * Animations.  A mini-game model carries its animations, and its body table
 * holds pointers to them; the game starts animation i with
 * 0x8003F210(object, i), which reads table[i].  A species model keeps its
 * animations in file archive 7 and its table holds file numbers.  So Jynx's
 * animations are read here, made usable the way the engine's own loader
 * does it (0x8004186C: four offsets in the animation's header become
 * pointers), and written into the loaded model's table in the order of the
 * game's four animations.  The game's own calls then play them.
 *
 * Size.  A node tree starts with the model's own scale (command 0x1C).
 * Mini-game models say 1.0 and the game scales its objects to suit;
 * Jynx's says 0.1, for the battles.  It is rewritten in the loaded file.
 *
 * Memory.  The game ends its loading with about 117 KB of the main pool
 * left (E), and Jynx's model is 78 KB where Cleffa's is 20 KB.  So Jynx's
 * files do not go into the game's pool at all: they are loaded into the
 * part of the upper 4 MB that nothing else uses (control_block.h
 * RARE_ARENA), with the engine's own loader for a caller-supplied arena
 * (0x80004A40), and all Jynx of a round share them.  From the pool a Jynx
 * takes only her object, which is less than the model file she replaces,
 * so the game never has less memory than without her.  The engine's
 * pointer check (0x80003240) turns pointers above its RAM size into 0, so
 * that size (s2_mem_size, 4 MB) is raised to the end of the arena for a
 * round that has a Jynx, and put back at the next round.  If anything does
 * not look as expected the players get the game's own models, as if
 * nothing had been rolled.
 */
#include "s2.h"

#define JYNX_SPECIES   124
#define STAMPEDE_ANIMS 4 /* body animations of the game's own models */
#define ANIM_FILES_MAX 16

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
extern u32 s2_file_rom(s32 n); /* cartridge address of file-table archive n */
extern u32 s2_mem_size;
extern void s2_anim_start(u8 *obj, s32 index);
extern void *s2_resolve_fragment_ptr(void *p); /* link address -> where it is loaded, or 0 */

#define MEM_SIZE_GAME 0x00400000

/* Jynx's body animation (file number in her member of archive 7) for each
 * of the game's animations: 0 waiting, 1 the booth sinks (lost), 2 cheering
 * (right answer, booth rises), 3 wrong answer. */
u8 s2_jynx_anim_file[STAMPEDE_ANIMS] = {0, 5, 2, 5};
/* The game goes back to the waiting animation only if the other one has
 * ended while the answer is still being shown (about 77 animation frames;
 * its own run 19 to 50).  Jynx's are longer and would stay frozen on their
 * last frame through the next question, so each is cut to this many frames
 * (0: as it is).  Cheering starts at frame 11. */
u8 s2_jynx_anim_frames[STAMPEDE_ANIMS] = {0, 60, 71, 60};

/* Jynx's own scale (16.16), in place of her model's 0.1. */
#define TREE_SCALE_AT 0x18
#define TREE_SCALE_OP 0x1C000000u
u32 s2_jynx_scale = 0x00010000;

/* Names.  The instruction screen names each player's Pokemon by species
 * and slot (Cleffa: CLEFSOR, FANCLE, EFFACLE, CLEYFOR); the game keeps the
 * four name pointers at STAMPEDE_NAMES (written by 0x87F06734 before the
 * models are loaded).  A Jynx gets her slot's name from here. */
#define STAMPEDE_NAMES 0x8690F9FC /* char *[4], module 0x869's link address */
#define NAME_SIZE      12
const char s2_jynx_name[4][NAME_SIZE] = {"HIJYNX", "LIPSYNX", "JYNGLE", "JYNXED"};
static char *jynx_names; /* the copy the game is given (in the arena) */

/* The instruction screen shows each player's model in an oval, as its own
 * object (y 50, scale 1/15).  Jynx is tall, so there she is this much
 * smaller and lower than in her booth: {scale factor, y}. */
float s2_jynx_portrait_fit[2] = {0.9f, 51.0f};

u32 s2_jynx_count; /* players shown as Jynx since power-on (tests read it) */

static u8 jynx_mask;                  /* this round: bit p = player p is Jynx */
static u8 jynx_ready;                 /* this round: the files below are loaded */
static accessor_fn jynx_file;         /* the model file all Jynx of the round share */
static u32 jynx_tree;                 /* its node tree */
static u8 *jynx_anim[ANIM_FILES_MAX]; /* loaded animation headers, by file */

/* Directory of Jynx's animation files: 16 bytes, then {offset, size, 0, 0}
 * per file. */
static u32 anim_dir[4 + 4 * ANIM_FILES_MAX] __attribute__((aligned(16)));
static u32 anim_rom;
/* A one-member archive directory for the model file, in the layout of the
 * engine's own: {u16 flags, u16 module}, cartridge address, size, count,
 * then {offset, size, loaded address, 0}. */
static u32 model_dir[8] __attribute__((aligned(16)));

static s32 in_arena(const void *p) {
    return (u32)p >= RARE_ARENA && (u32)p < RARE_ARENA_END && ((u32)p & 3) == 0;
}

static u32 anim_size(u32 file) {
    return file < ANIM_FILES_MAX && file < anim_dir[3] ? (anim_dir[5 + 4 * file] + 15) & ~15u : 0;
}

/* Where the files are on the cartridge; 0 if they are not as expected. */
static s32 find_files(void) {
    u32 rom, i, size;

    rom = s2_file_rom(FILE_SPECIES_MODELS);
    s2_rom_read(anim_dir, rom, rom + 0x10, 0);
    if (anim_dir[3] <= JYNX_SPECIES) {
        return 0;
    }
    s2_rom_read(anim_dir, rom + 0x10 + 16 * JYNX_SPECIES, rom + 0x20 + 16 * JYNX_SPECIES, 0);
    model_dir[0] = MODEL_MODULE;
    model_dir[1] = rom;
    model_dir[3] = 1;
    model_dir[4] = anim_dir[0];
    model_dir[5] = anim_dir[1];
    model_dir[6] = 0;
    model_dir[7] = 0;
    if (model_dir[5] < 0x100 || model_dir[5] > 0x20000) {
        return 0;
    }

    rom = s2_file_rom(FILE_SPECIES_ANIMS);
    s2_rom_read(anim_dir, rom, rom + 0x10, 0);
    if (anim_dir[3] <= JYNX_SPECIES) {
        return 0;
    }
    s2_rom_read(anim_dir, rom + 0x10 + 16 * JYNX_SPECIES, rom + 0x20 + 16 * JYNX_SPECIES, 0);
    anim_rom = rom + anim_dir[0];
    s2_rom_read(anim_dir, anim_rom, anim_rom + sizeof(anim_dir), 0);
    for (i = 0; i < STAMPEDE_ANIMS; i++) {
        size = anim_size(s2_jynx_anim_file[i]);
        if (size < 0x40 || size > 0x10000) {
            return 0;
        }
    }
    return 1;
}

/* One animation file of Jynx, ready to play; 0 if it cannot be had. */
static u8 *anim_get(u32 file) {
    u32 off, size, i;
    u32 *buf, *hdr;

    if (jynx_anim[file]) {
        return jynx_anim[file];
    }
    off = anim_dir[4 + 4 * file];
    size = anim_dir[5 + 4 * file];
    if ((size & 1) || (off & 1)) {
        return 0;
    }
    buf = s2_arena_alloc((void *)RARE_ARENA, anim_size(file), 16);
    if (!buf) {
        return 0;
    }
    s2_rom_read(buf, anim_rom + off, anim_rom + off + size, 0);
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
    jynx_anim[file] = (u8 *)hdr;
    return jynx_anim[file];
}

/* The model file and the animations, once per round. */
static s32 load_files(void) {
    accessor_fn acc;
    u8 *hdr;
    u32 *trees, *body, *tree;
    u32 i;

    s2_arena_init((void *)RARE_ARENA, RARE_ARENA_END - RARE_ARENA);
    model_dir[6] = 0;
    acc = s2_archive_member_load_to((void *)RARE_ARENA, model_dir, 0);
    if (!in_arena(acc)) {
        return 0;
    }
    hdr = acc(0, 0);
    if (!in_arena(hdr) || hdr[3] < 1 || hdr[4] < STAMPEDE_ANIMS) {
        return 0;
    }
    trees = *(u32 **)(hdr + 8);
    body = *(u32 **)(hdr + 12);
    if (!in_arena(trees) || !in_arena(body)) {
        return 0;
    }
    tree = (u32 *)trees[0];
    if (!in_arena(tree) || tree[TREE_SCALE_AT / 4] != TREE_SCALE_OP) {
        return 0;
    }
    for (i = 0; i < STAMPEDE_ANIMS; i++) {
        if (!anim_get(s2_jynx_anim_file[i])) {
            return 0;
        }
    }
    jynx_names = s2_arena_alloc((void *)RARE_ARENA, sizeof(s2_jynx_name), 4);
    if (!jynx_names) {
        return 0;
    }
    /* From here on the file is Jynx for this game: her size, and the
     * game's four animations. */
    tree[TREE_SCALE_AT / 4 + 1] = s2_jynx_scale;
    tree[TREE_SCALE_AT / 4 + 2] = s2_jynx_scale;
    tree[TREE_SCALE_AT / 4 + 3] = s2_jynx_scale;
    for (i = 0; i < STAMPEDE_ANIMS; i++) {
        u16 *frames = (u16 *)(jynx_anim[s2_jynx_anim_file[i]] + 0xA);

        if (s2_jynx_anim_frames[i] && *frames > s2_jynx_anim_frames[i]) {
            *frames = s2_jynx_anim_frames[i];
        }
        body[i] = (u32)jynx_anim[s2_jynx_anim_file[i]];
    }
    hdr[4] = STAMPEDE_ANIMS;
    for (i = 0; i < sizeof(s2_jynx_name); i++) {
        jynx_names[i] = s2_jynx_name[i / NAME_SIZE][i % NAME_SIZE];
    }
    s2_mem_size = RARE_ARENA_END - 0x80000000u;
    jynx_file = acc;
    jynx_tree = (u32)tree;
    return 1;
}

/* Hook s2_jynx_load_*: the game's `jal 0x8004DDF4` for player `player`. */
void *s2_jynx_load(s32 id, s32 player) {
    u32 i;

    if (player == 0) { /* the first player's file: a round starts */
        jynx_mask = s2_rare_roll(S2_RARE_JYNX);
        s2_mem_size = MEM_SIZE_GAME;
        jynx_ready = 0;
        jynx_file = 0;
        for (i = 0; i < ANIM_FILES_MAX; i++) {
            jynx_anim[i] = 0;
        }
        if (jynx_mask && !find_files()) {
            jynx_mask = 0;
        }
    }
    player &= 3;
    if (((jynx_mask >> player) & 1) && !jynx_ready) {
        if (load_files()) {
            jynx_ready = 1;
        } else {
            jynx_mask = 0;
        }
    }
    if ((jynx_mask >> player) & 1) {
        char **names = s2_resolve_fragment_ptr((void *)STAMPEDE_NAMES);

        if (names) {
            names[player] = jynx_names + NAME_SIZE * player;
        }
        return jynx_file;
    }
    return s2_model_file_load(id);
}

/* Hook s2_jynx_model_*: the game's `jal 0x8004DFEC` for player `player`.
 * Jynx keeps her own colours: the tint is the game's nickname colour shift
 * for its own models, and it is written into the model file, which all
 * Jynx share. */
void *s2_jynx_model(void *heap, s32 id, u32 tint, s32 player) {
    u8 *obj;

    if (!((jynx_mask >> (player & 3)) & 1)) {
        return s2_model_make(heap, id, tint);
    }
    obj = s2_obj_make(heap, (void *)jynx_tree);
    if (obj) {
        *(accessor_fn *)(obj + 0x2C) = jynx_file;
        s2_jynx_count++;
    }
    /* (no object cannot happen: the heap is all of the pool at this point,
     * and the game's own model would have taken more of it) */
    return obj;
}

/* Hook s2_jynx_portrait: the game's `jal 0x8003F210` (start animation 0)
 * for player `player`'s object on the instruction screen, right after the
 * game placed it. */
void s2_jynx_portrait(u8 *obj, s32 anim, s32 player) {
    if ((jynx_mask >> (player & 3)) & 1) {
        float *f = (float *)obj;

        f[0x28 / 4] = s2_jynx_portrait_fit[1];
        f[0x30 / 4] *= s2_jynx_portrait_fit[0];
        f[0x34 / 4] *= s2_jynx_portrait_fit[0];
        f[0x38 / 4] *= s2_jynx_portrait_fit[0];
    }
    s2_anim_start(obj, anim);
}
