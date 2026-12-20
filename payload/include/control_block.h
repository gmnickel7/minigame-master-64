/*
 * Control block shared by the switcher and both engine payloads, plus the
 * fixed addresses of everything that lives in Expansion Pak memory.
 *
 * Original code for this project.  Everything is big-endian and uses fixed
 * width types so the Python builder can read and write the same structure
 * (see builder/control_block.py).
 *
 * ---------------------------------------------------------------------------
 * Memory map of the "resident" region (never touched by either game: both
 * engines are told the console has 4 MB)
 *
 *   0x80400000  parked image of the host engine (while a guest runs);
 *               at most 0x3A0000 bytes: the host's read-only code is not
 *               parked, it is read from the cartridge again on resume
 *   0x807A0000  Stadium 1's select screen art and panels (s1.h), while
 *               that screen is up
 *   0x807C1000  a rare Pokemon's model and animations (RARE_ARENA), while
 *               its mini-game runs
 *   0x807E0000  Stadium 1 cartridge extent table (RESIDENT_S1_EXTENTS:
 *               count, then {s1_start, s1_end, new_start} triples), read
 *               from ROM by the switcher each time it starts Stadium 1
 *   0x807F0000  switcher code and data          (RESIDENT_SWITCHER, <= 0x3000)
 *   0x807F3000  Stadium 1 engine payload        (RESIDENT_S1_BASE,  <= 0x2000)
 *   0x807F5000  Stadium 2 engine payload        (RESIDENT_S2_BASE,  <= 0x7000)
 *   0x807FBA00  select screen scratch (SEL_SCRATCH): the menu blob's copy of
 *               the preview records (+0) and the hand neighbours (+0x500),
 *               filled at set-up; the Stadium 2 payload stays below it
 *   0x807FC000  end of the image copied from ROM; switcher stack above it
 *   0x807FE000  ControlBlock (this file)
 *   0x807FE100  switcher private state (saved registers and so on)
 *   0x807FE600  Stadium 1 payload's variables (cleared at console boot)
 *
 * The three code blobs are copied from ROM in one piece by the Stadium 2 boot
 * hook, once per power-on or reset.  They stay in place across every engine
 * switch, so a payload's .data/.bss survives switches (and is NOT cleared
 * again when its engine is restarted).
 *
 * ---------------------------------------------------------------------------
 * How a foreign mini-game is run (the host is parked and resumed)
 *
 *   host:   fill in the "request" fields below, then
 *               s32 r = switcher_guest_call();      (SWITCHER_GUEST_CALL)
 *           It returns like an ordinary function, seconds later, with the
 *           "result" fields filled in.  r is cb->status (CB_STATUS_DONE or
 *           CB_STATUS_ABORTED) or a negative number if nothing was run.
 *           Call it on the game thread, with interrupts enabled, at a point
 *           where the screen may go black (after the host's own fade-out).
 *   guest:  on start-up see role == CB_ROLE_GUEST_CALL, run game
 *           cb->native_id with the players in cb->port[], write winner[],
 *           placing[], score[], status, then
 *               switcher_guest_return();            (SWITCHER_GUEST_RETURN)
 *           which never returns.
 *
 * How a whole mode of the other game is started (nothing is parked)
 *
 *   set cb->role = CB_ROLE_MODE_ENTRY and cb->mode, then
 *       switcher_cold_boot(ENGINE_xx);              (SWITCHER_COLD_BOOT)
 *   The engine that is thrown away never resumes.  To come back, the mode
 *   sets role = CB_ROLE_HOST_BOOT and cold-boots the other engine.
 */
#ifndef CONTROL_BLOCK_H
#define CONTROL_BLOCK_H

#define SWITCHER_BASE           0x807F0000 /* switcher code is linked here   */
#define RESIDENT_BASE           SWITCHER_BASE
#define RESIDENT_S1_BASE        0x807F3000 /* Stadium 1 payload is linked here */
#define RESIDENT_S2_BASE        0x807F5000 /* Stadium 2 payload is linked here */
#define RESIDENT_END            0x807FC000 /* end of the image copied from ROM */
#define SEL_SCRATCH             0x807FBA00 /* select screen scratch, to 0x807FC000 */
#define RESIDENT_SIZE           (RESIDENT_END - RESIDENT_BASE)
#define SWITCHER_STACK_TOP      0x807FDFF0 /* switcher's private stack       */
#define CONTROL_BLOCK_ADDR      0x807FE000 /* this structure                 */
#define SWITCHER_STATE_ADDR     0x807FE100 /* private to the switcher        */
#define PARK_BASE               0x80400000 /* parked image of the host       */
#define PARK_LIMIT              0x807A0000 /* (Stadium 1's select screen uses up to RARE_ARENA) */
#define RARE_ARENA              0x807C1000 /* a rare Pokemon's model, while its game runs */
#define RARE_ARENA_END          0x807E0000
#define RESIDENT_S1_EXTENTS     0x807E0000 /* u32 count, then count x 3 u32  */
#define RESIDENT_S1_EXTENTS_MAX ((RESIDENT_BASE - RESIDENT_S1_EXTENTS - 4) / 12)
#define RESIDENT_VARS           0x807FE100 /* cleared at console boot ...    */
#define RESIDENT_VARS_END       0x807FF000 /* ... up to here                 */

#define CB_MAGIC   0x534D4631 /* "SMF1" */
#define CB_VERSION 2

/* Engines. */
#define ENGINE_NONE  0
#define ENGINE_S1    1 /* Stadium 1 */
#define ENGINE_S2    2 /* Stadium 2 */
#define ENGINE_COUNT 3

/* What the engine that is starting up should do. */
#define CB_ROLE_HOST_BOOT    0 /* normal start: go to the top menu           */
#define CB_ROLE_GUEST_CALL   1 /* run one mini-game, then return to the host */
#define CB_ROLE_GUEST_RETURN 2 /* results are ready; the host has resumed    */
#define CB_ROLE_MODE_ENTRY   3 /* start a whole mode (no host is parked)     */

/* Per-port player kind. */
/* nobody: a game that always has four players fills the seat with a computer player */
#define CB_PORT_NONE  0
#define CB_PORT_HUMAN 1
#define CB_PORT_CPU   2

/* Difficulty index, shared by both games: Hyper and Very Hard are both 3. */
#define CB_DIFF_EASY   0
#define CB_DIFF_NORMAL 1
#define CB_DIFF_HARD   2
#define CB_DIFF_TOP    3

/* Four humans: neither game asks for a COM level then, so each new game is
 * played at Normal, Hard or the top level, equally likely (a hash of the CPU
 * count, which depends on when the players pressed their buttons). */
#ifndef __ASSEMBLER__
static inline unsigned int cb_four_humans_level(void) {
    unsigned int c;

    __asm__ volatile("mfc0 %0, $9" : "=r"(c));
    c ^= c >> 15;
    c *= 0x2C1B3C6Du;
    c ^= c >> 12;
    return CB_DIFF_NORMAL + (c >> 8) % 3;
}

/* A quiz face-off in either championship mode asks its questions at a
 * random difficulty: Stadium 2's quiz levels 1 Easy, 2 Normal, 3 Hard,
 * equally likely (the same hash, with other constants). */
static inline unsigned int cb_faceoff_level(void) {
    unsigned int c;

    __asm__ volatile("mfc0 %0, $9" : "=r"(c));
    c ^= c >> 16;
    c *= 0x7FEB352Du;
    c ^= c >> 15;
    c *= 0x846CA68Bu;
    c ^= c >> 16;
    return 1 + c % 3;
}
#endif

/* return_menu (with role CB_ROLE_HOST_BOOT) */
#define CB_RETURN_TITLE           0 /* normal start (power-on behaviour)         */
/* Stadium 2: open the "Minigame Master" submenu (WHO'S THE BEST? / MINI-GAME CHAMPION) instead
 * of the title */
#define CB_RETURN_MINIGAME_MASTER 1

/* return_reason */
#define CB_EXIT_BACK  0 /* the player backed out of the mode's set-up */
#define CB_EXIT_QUIT  1 /* the player chose Quit after a game         */
#define CB_EXIT_ERROR 2 /* the mode could not run                     */

/* cb->mode of a guest call (CB_ROLE_GUEST_CALL). */
#define CB_MODE_FREE_PLAY 0 /* a single game picked from a select screen */
#define CB_MODE_MATCH     1 /* a round of a championship mode            */
/* cb->mode of a guest call to Stadium 2 made by Stadium 1's "Who's the
 * best?".  Both run a quiz face-off with the Gen 1 questions at a random
 * difficulty when the round ends in a tie (several winners, or none). */
#define CB_MODE_WTB_MATCH 2 /* a Stadium 2 game, then the face-off if it ties */
#define CB_MODE_FACEOFF                                                                            \
    3 /* no game: only the face-off among the players set                                          \
         in cb->winner[] (none set = everybody); cb->game                                          \
         names the game it decides (0..20)             */

/* cb->mode with role CB_ROLE_MODE_ENTRY and target Stadium 1 */
#define CB_S1_MODE_PICK_A_GAME   0 /* Kids Club, its own first menu        */
#define CB_S1_MODE_WHOS_THE_BEST 1 /* Kids Club "Who's the best?" set-up   */

/* status */
#define CB_STATUS_IDLE      0
#define CB_STATUS_REQUESTED 1 /* set by the switcher when a call starts   */
#define CB_STATUS_RUNNING   2 /* set by the guest when it has the request */
#define CB_STATUS_DONE      3 /* guest: game finished, results are valid  */
#define CB_STATUS_ABORTED   4 /* guest: player quit from the pause menu   */
#define CB_STATUS_ERROR     0x80

/* Negative returns of switcher_guest_call (nothing was parked or run). */
#define SWITCHER_ERR_NO_PAK      (-1) /* no Expansion Pak                    */
#define SWITCHER_ERR_BAD_REQUEST (-2) /* unknown engine, or host == target   */
#define SWITCHER_ERR_NO_FIT      (-3) /* parked image would not fit          */

#ifndef _ASM

typedef unsigned char u8;
typedef unsigned short u16;
typedef unsigned int u32;
typedef signed int s32;

typedef struct ControlBlock {
    /* 0x00 */ u32 magic;
    /* 0x04 */ u16 version;
    /* 0x06 */ u16 size; /* sizeof(ControlBlock) */

    /* Filled in once by the builder (copied from ROM with the switcher). */
    /* 0x08 */ u32 boot_rom[ENGINE_COUNT]; /* output-ROM offset of each engine's
                                              1 MB boot segment (its original
                                              ROM offset 0x1000)            */
    /* 0x14 */ u32 rom_base[ENGINE_COUNT]; /* dev layout only: value added to
                                              every cartridge offset the
                                              engine asks for (informative;
                                              the Stadium 1 payload uses the
                                              extent table)                 */
    /* 0x20 */ u32 extent_table_rom;       /* output-ROM offset of the Stadium
                                              1 extent table: a count word,
                                              then extent_count triples
                                              {s1_start, s1_end, new_start}
                                              sorted by s1_start            */
    /* 0x24 */ u32 extent_count;
    /* 0x28 */ u32 build_flags;
    /* 0x2C */ u32 real_mem_size; /* RAM size measured at first boot */

    /* Request. */
    /* 0x30 */ u32 role;         /* CB_ROLE_*                      */
    /* 0x34 */ u8 host_engine;   /* ENGINE_* of the caller         */
    /* 0x35 */ u8 target_engine; /* ENGINE_* to run                */
    /* 0x36 */ u8 game;          /* 0..20: combined list index     */
    /* 0x37 */ u8 native_id;     /* the engine's own game number
                                    (Stadium 1: launcher case
                                    1,2,3,5,6,9,13,15,16)          */
    /* 0x38 */ u8 port[4];       /* CB_PORT_*                      */
    /* 0x3C */ u8 difficulty;    /* CB_DIFF_*                      */
    /* 0x3D */ u8 num_players;   /* humans; informative            */
    /* 0x3E */ u8 mode;          /* host-defined: which mode asked */
    /* 0x3F */ u8 pad0;
    /* 0x40 */ u16 character[4];
    /* 0x48 */ u32 rng_seed; /* 0 = leave the guest's own seed */

    /* Result. */
    /* 0x4C */ u32 status;        /* CB_STATUS_*                    */
    /* 0x50 */ u8 placing[4];     /* 1 = first; 0 = did not play.
                                     Stadium 1 games only report
                                     winners: 1 for a winner, 2 for
                                     everybody else                 */
    /* 0x54 */ s32 score[4];      /* game-specific raw score, 0 if
                                     the guest cannot tell          */
    /* 0x64 */ s32 native_result; /* value the module returned      */

    /* 0x68 */ u32 switch_count; /* diagnostics                    */
    /* 0x6C */ u32 last_error;
    /* 0x70 */ u8 winner[4];     /* 1 = this port won the game; all
                                    zero = draw                    */
    /* 0x74 */ u32 reserved;     /* switcher_panic: full argument   */
    /* 0x78 */ u8 return_menu;   /* CB_RETURN_*: where the engine
                                    booted with CB_ROLE_HOST_BOOT
                                    should open; set by the mode
                                    that ends, cleared by the
                                    engine that consumes it        */
    /* 0x79 */ u8 return_reason; /* CB_EXIT_*: how that mode ended */
    /* 0x7A */ u16 pad1;
    /* 0x7C */ u32 checksum; /* over 0x30..0x7B, see below     */
} ControlBlock;              /* size 0x80 */

#define CB_BUILD_DEV_96MB 0x00000001 /* engines whole, S1 at rom_base  */
#define CB_BUILD_DEBUG    0x00000002 /* debug trigger hooks are present */

#define gControlBlock ((volatile ControlBlock *)CONTROL_BLOCK_ADDR)

/* Sum of the request/result words XOR a constant.  The switcher refreshes it
 * whenever it changes the block; nobody is required to check it. */
static inline u32 cb_checksum(const volatile ControlBlock *cb) {
    const volatile u32 *p = (const volatile u32 *)&cb->role;
    const volatile u32 *end = (const volatile u32 *)&cb->checksum;
    u32 sum = 0x5AFEC0DE;
    while (p < end) {
        sum = (sum << 1 | sum >> 31) ^ *p++;
    }
    return sum;
}

/* True when the switcher is installed (8 MB console, boot hook has run).
 * Engine payloads live in the resident region themselves, so code that runs
 * at all can rely on it; this is for completeness. */
static inline int switcher_present(void) {
    return gControlBlock->magic == CB_MAGIC;
}

/* Entry points, callable from either engine with a plain jal. */
#define switcher_cold_boot    ((void (*)(u32 engine))SWITCHER_COLD_BOOT)
#define switcher_guest_call   ((s32 (*)(void))SWITCHER_GUEST_CALL)
#define switcher_guest_return ((void (*)(void))SWITCHER_GUEST_RETURN)
#define switcher_panic        ((void (*)(u32 code, u32 arg))SWITCHER_PANIC)

#endif /* !_ASM */

/* Fixed entry points at the start of the switcher (a table of jumps). */
#define SWITCHER_COLD_BOOT    (SWITCHER_BASE + 0x00) /* void (u32 engine), no return */
/* s32 (void): park the caller, run cb->target_engine, resume, return status */
#define SWITCHER_GUEST_CALL   (SWITCHER_BASE + 0x08)
#define SWITCHER_GUEST_RETURN (SWITCHER_BASE + 0x10) /* void (void), no return  */
/* u32 (void): run by the boot hook after it copies the resident image into RAM */
#define SWITCHER_INIT         (SWITCHER_BASE + 0x18)
/* builder-filled ControlBlock image, copied to CONTROL_BLOCK_ADDR by switcher_init */
#define SWITCHER_TEMPLATE_CB  (SWITCHER_BASE + 0x20)
/* void (u32 code, u32 arg), no return: solid colour screen, code in cb->last_error */
#define SWITCHER_PANIC        (SWITCHER_BASE + 0xA0)
/* builder-filled, see switcher_state.h */
#define SWITCHER_CONFIG       (SWITCHER_BASE + 0xC0)

/* Panic codes (cb->last_error = code << 24 | low bits of arg). */
/* Stadium 1 asked for ROM data that is not in the output ROM; arg = its offset */
#define PANIC_UNMAPPED_READ 1
#define PANIC_BAD_STATE     2
#define PANIC_NO_RETURN     3

#endif /* CONTROL_BLOCK_H */
