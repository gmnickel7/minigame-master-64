/*
 * Control block shared by the switcher and both engine payloads.
 *
 * It lives at a fixed address in Expansion Pak memory, which neither game
 * touches on its own.  The host fills in a request, the switcher starts the
 * other engine, the guest reads the request, runs one mini-game (or a whole
 * mode) and writes the results back.
 *
 * Original code for this project.  Everything is big-endian and uses fixed
 * width types so the Python builder can read and write the same structure
 * (see builder/control_block.py).
 */
#ifndef CONTROL_BLOCK_H
#define CONTROL_BLOCK_H

#define SWITCHER_BASE        0x807F0000  /* switcher code is linked here   */
#define SWITCHER_STACK_TOP   0x807FDFF0  /* switcher's private stack       */
#define CONTROL_BLOCK_ADDR   0x807FE000  /* this structure                 */
#define PARK_BASE            0x80400000  /* parked image of the host       */
#define PARK_LIMIT           0x807F0000

#define CB_MAGIC             0x534D4631  /* "SMF1" */
#define CB_VERSION           1

/* Engines. */
#define ENGINE_NONE          0
#define ENGINE_S1            1   /* Stadium 1 */
#define ENGINE_S2            2   /* Stadium 2 */
#define ENGINE_COUNT         3

/* What the engine that is starting up should do. */
#define CB_ROLE_HOST_BOOT    0   /* normal start: go to the top menu           */
#define CB_ROLE_GUEST_CALL   1   /* run one mini-game, then return to the host */
#define CB_ROLE_GUEST_RETURN 2   /* results are ready; the host is resuming    */
#define CB_ROLE_MODE_ENTRY   3   /* start a whole mode (no host is parked)     */

/* Per-port player kind. */
#define CB_PORT_NONE         0
#define CB_PORT_HUMAN        1
#define CB_PORT_CPU          2

/* Difficulty index, shared by both games: Hyper and Very Hard are both 3. */
#define CB_DIFF_EASY         0
#define CB_DIFF_NORMAL       1
#define CB_DIFF_HARD         2
#define CB_DIFF_TOP          3

/* status */
#define CB_STATUS_IDLE       0
#define CB_STATUS_REQUESTED  1
#define CB_STATUS_RUNNING    2
#define CB_STATUS_DONE       3
#define CB_STATUS_ABORTED    4   /* player backed out of the mini-game */
#define CB_STATUS_ERROR      0x80

#ifndef _ASM

typedef unsigned char u8;
typedef unsigned short u16;
typedef unsigned int u32;
typedef signed int s32;

typedef struct ControlBlock {
    /* 0x00 */ u32 magic;
    /* 0x04 */ u16 version;
    /* 0x06 */ u16 size;              /* sizeof(ControlBlock) */

    /* Filled in once by the builder (copied from ROM with the switcher). */
    /* 0x08 */ u32 boot_rom[ENGINE_COUNT];   /* output-ROM offset of each engine's
                                                1 MB boot segment (its original
                                                ROM offset 0x1000)            */
    /* 0x14 */ u32 rom_base[ENGINE_COUNT];   /* dev layout only: value added to
                                                every cartridge offset the
                                                engine asks for               */
    /* 0x20 */ u32 extent_table_rom;         /* 64 MB layout: ROM offset of the
                                                Stadium 1 offset table, or 0  */
    /* 0x24 */ u32 extent_count;
    /* 0x28 */ u32 build_flags;
    /* 0x2C */ u32 real_mem_size;            /* RAM size measured at first boot */

    /* Request. */
    /* 0x30 */ u32 role;
    /* 0x34 */ u8  host_engine;
    /* 0x35 */ u8  target_engine;
    /* 0x36 */ u8  game;                     /* 0..20: combined list index     */
    /* 0x37 */ u8  native_id;                /* the engine's own game number   */
    /* 0x38 */ u8  port[4];                  /* CB_PORT_*                      */
    /* 0x3C */ u8  difficulty;               /* CB_DIFF_*                      */
    /* 0x3D */ u8  num_players;
    /* 0x3E */ u8  mode;                     /* host-defined: which mode asked */
    /* 0x3F */ u8  pad0;
    /* 0x40 */ u16 character[4];
    /* 0x48 */ u32 rng_seed;

    /* Result. */
    /* 0x4C */ u32 status;                   /* CB_STATUS_*                    */
    /* 0x50 */ u8  placing[4];               /* 1 = first; 0 = did not play    */
    /* 0x54 */ s32 score[4];                 /* game-specific raw score        */
    /* 0x64 */ s32 native_result;            /* value the module returned      */

    /* 0x68 */ u32 switch_count;             /* diagnostics                    */
    /* 0x6C */ u32 last_error;
    /* 0x70 */ u32 reserved[3];
    /* 0x7C */ u32 checksum;                 /* over 0x30..0x7B, see below     */
} ControlBlock; /* size 0x80 */

#define CB_BUILD_DEV_96MB    0x00000001   /* engines whole, S1 at rom_base  */

#define gControlBlock ((volatile ControlBlock *)CONTROL_BLOCK_ADDR)

/* Sum of the request/result words XOR a constant; cheap and good enough to
 * tell a real request from stale memory after a reset. */
static inline u32 cb_checksum(const volatile ControlBlock *cb) {
    const volatile u32 *p = (const volatile u32 *)&cb->role;
    const volatile u32 *end = (const volatile u32 *)&cb->checksum;
    u32 sum = 0x5AFEC0DE;
    while (p < end) {
        sum = (sum << 1 | sum >> 31) ^ *p++;
    }
    return sum;
}

#endif /* !_ASM */

/* Entry points at the start of switcher.bin (a table of jumps). */
#define SWITCHER_COLD_BOOT   (SWITCHER_BASE + 0x00)  /* void (u32 engine) noreturn */
#define SWITCHER_GUEST_CALL  (SWITCHER_BASE + 0x08)  /* s32 (void): park, run, resume
                                                        (not implemented yet)     */
#define SWITCHER_GUEST_RETURN (SWITCHER_BASE + 0x10) /* void (void) noreturn      */
#define SWITCHER_TEMPLATE_CB (SWITCHER_BASE + 0x20)  /* builder-filled ControlBlock
                                                        image copied to
                                                        CONTROL_BLOCK_ADDR by
                                                        switcher_init            */
#define SWITCHER_INIT        (SWITCHER_BASE + 0x18)  /* void (void): run once after
                                                        the host copies the
                                                        switcher into RAM        */

#endif /* CONTROL_BLOCK_H */
