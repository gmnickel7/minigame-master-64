/*
 * Stadium 1 payload.
 *
 *   s1_dma_hook       every cartridge ROM read: translate the Stadium 1
 *                     offset to where those bytes are in the output ROM;
 *   s1_state_hook     top of the game-state loop: in the guest role, go
 *                     straight to the Kids Club launcher;
 *   s1_selector_hook  the launcher's call of the game-select screen: in the
 *                     guest role, set up the players and name the game
 *                     instead, and when the game is over hand the results
 *                     to the switcher.
 *
 * Original code for this project.
 */
#include "s1.h"
#include "switcher_state.h"

/* Guest progress (gS1Vars->phase).  The variables survive engine switches,
 * so this is reset by hand each time a request is picked up. */
#define s1_phase       (gS1Vars->phase)
#define PHASE_IDLE     0
#define PHASE_STARTED  1    /* request accepted, launcher not reached yet */
#define PHASE_PLAYING  2    /* the game has been handed to the launcher   */

static int s1_is_guest(void) {
    const volatile ControlBlock *cb = gControlBlock;
    return cb->magic == CB_MAGIC && cb->role == CB_ROLE_GUEST_CALL
        && cb->target_engine == ENGINE_S1;
}

/* ---- cartridge reads --------------------------------------------------- */

typedef struct S1IoMesg {
    u32 hdr[2];
    void *dram_addr;
    u32 dev_addr;
    u32 size;
} S1IoMesg;

/* Replaces the four `jal osEPiStartDma` that read the game cartridge.  The
 * message's device address is a Stadium 1 ROM offset (some callers leave the
 * cartridge base 0xB0000000 in it; the driver ORs the base in anyway). */
s32 s1_dma_hook(void *handle, S1IoMesg *mesg, s32 direction) {
    const S1ExtentTable *table = gS1Extents;
    u32 offset = mesg->dev_addr & 0x0FFFFFFF;
    u32 lo = 0;
    u32 hi = table->count;

    /* Binary search: the last extent that starts at or before the offset. */
    while (lo < hi) {
        u32 mid = (lo + hi) / 2;
        if (table->extent[mid].start <= offset) {
            lo = mid + 1;
        } else {
            hi = mid;
        }
    }
    if (lo != 0 && offset + mesg->size <= table->extent[lo - 1].end) {
        const S1Extent *e = &table->extent[lo - 1];
        mesg->dev_addr = e->new_start + (offset - e->start);
    } else if (gControlBlock->build_flags & (CB_BUILD_DEV_96MB | CB_BUILD_DEBUG)) {
        switcher_panic(PANIC_UNMAPPED_READ, offset);
    } else {
        gS1Vars->unmapped_reads++;
    }
    return osEPiStartDma(handle, mesg, direction);
}

/* ---- guest role -------------------------------------------------------- */

static u8 *kids_club(void) {
    return gFragments[S1_FRAGMENT2_INDEX].vaddr;
}

#define K16(base, off)  (*(volatile s16 *)((base) + (off)))
#define K32(base, off)  (*(volatile u32 *)((base) + (off)))

static void s1_guest_finish(s32 native_result, u32 status) __attribute__((noreturn));
static void s1_guest_finish(s32 native_result, u32 status) {
    volatile ControlBlock *cb = gControlBlock;
    u8 *k = kids_club();
    u32 i;

    for (i = 0; i < 4; i++) {
        u8 won = 0;
        if (status == CB_STATUS_DONE && k != 0) {
            won = k[K_WINNERS + i] != 0;
        }
        cb->winner[i] = won;
        cb->placing[i] = (status != CB_STATUS_DONE) ? 0 : won ? 1 : 2;
        cb->score[i] = 0;
    }
    cb->native_result = native_result;
    cb->status = status;
    cb->role = CB_ROLE_GUEST_RETURN;
    cb->checksum = cb_checksum(cb);
    s1_phase = PHASE_IDLE;
    switcher_guest_return();
    for (;;) {
    }
}

/* Players, difficulty and the "leave after the banner" patches. */
static int s1_guest_setup(void) {
    volatile ControlBlock *cb = gControlBlock;
    u8 *k = kids_club();
    u32 humans = 0;
    u32 seed;
    u32 i;

    if (k == 0) {
        return 0;
    }
    for (i = 0; i < 4; i++) {
        int human = cb->port[i] == CB_PORT_HUMAN;
        K16(k, K_IS_COM + 2 * i) = human ? 0 : 1;
        K16(k, K_STARS + 2 * i) = 0;
        humans += human;
    }
    K16(k, K_SAVE_FLAGS) = 1;
    K16(k, K_MODE) = 0;
    K16(k, K_HUMANS) = (s16)humans;
    K16(k, K_DIFFICULTY) = cb->difficulty > CB_DIFF_TOP ? CB_DIFF_TOP : cb->difficulty;
    K16(k, K_WIN_TARGET) = 3;
    K16(k, K_PICKER) = 0;

    /* A cold-booted engine would otherwise play the same "random" game every
     * time.  Use the caller's seed, or the free-running CPU counter. */
    seed = cb->rng_seed;
    if (seed == 0) {
        seed = osGetCount() ^ (cb->switch_count * 0x9E3779B1u);
    }
    s1_guRandom_seed ^= seed;
    K32(k, K_RNG_COUNTER) = seed >> 8;

    if (K32(k, K_PATCH_CODE) != K_PATCH_CODE_OLD || K32(k, K_PATCH_MENU) != K_PATCH_MENU_OLD
        || K32(k, K_PATCH_DATA) != K_PATCH_DATA_OLD) {
        return 0;
    }
    K32(k, K_PATCH_DATA) = K_PATCH_DATA_NEW;
    K32(k, K_PATCH_CODE) = K_PATCH_CODE_NEW;
    K32(k, K_PATCH_MENU) = K_PATCH_MENU_NEW;
    osWritebackDCache(k + K_PATCH_CODE, K_PATCH_MENU + 4 - K_PATCH_CODE);
    osInvalICache(k + K_PATCH_CODE, K_PATCH_MENU + 4 - K_PATCH_CODE);
    return 1;
}

/* Debug builds only (see switcher_debug.c): run a command an emulator test
 * left in the switcher state.  The top of the game-state loop is a quiet
 * point of the game thread: the previous screen has been torn down and the
 * next one has not been loaded. */
static void s1_debug_trigger(void) {
    volatile ControlBlock *cb = gControlBlock;
    volatile SwitcherState *st = gSwitcherState;
    u32 cmd = st->debug_cmd;
    u32 i;

    if (cmd == 0 || (cmd & DEBUG_CMD_FAKE_RETURN)) {
        return;
    }
    st->debug_cmd = 0;
    if (cmd & (DEBUG_CMD_COLD_BOOT | DEBUG_CMD_MODE_ENTRY)) {
        cb->role = (cmd & DEBUG_CMD_MODE_ENTRY) ? CB_ROLE_MODE_ENTRY : CB_ROLE_HOST_BOOT;
        cb->host_engine = ENGINE_S1;
        switcher_cold_boot(cmd & 3);
    }
    cb->host_engine = ENGINE_S1;
    cb->target_engine = ENGINE_S2;
    cb->native_id = (u8)((cmd & DEBUG_CMD_CASE_MASK) - 1);
    cb->game = cb->native_id;
    for (i = 0; i < 4; i++) {
        cb->port[i] = st->debug_ports[i];
        cb->winner[i] = 0;
        cb->placing[i] = 0;
        cb->score[i] = 0;
    }
    cb->difficulty = (u8)st->debug_diff;
    cb->mode = 0;
    cb->rng_seed = 0;
    cb->status = CB_STATUS_IDLE;
    st->debug_result = switcher_guest_call();
}

/* Replaces `jal Game_DoCopyProtection` at the top of the game-state loop.
 * Returns the state to dispatch. */
s32 s1_state_hook(s32 state) {
    volatile ControlBlock *cb = gControlBlock;

    if (s1_is_guest()) {
        if (cb->status == CB_STATUS_REQUESTED) {
            cb->status = CB_STATUS_RUNNING;
            cb->checksum = cb_checksum(cb);
            s1_phase = PHASE_STARTED;
            gCurrentGameState = S1_STATE_KIDS_CLUB;
            return Game_DoCopyProtection(S1_STATE_KIDS_CLUB);
        }
        /* The launcher came back without passing through the selector hook
         * again: the game cannot have finished normally. */
        s1_guest_finish(-1, s1_phase == PHASE_PLAYING ? CB_STATUS_ABORTED : CB_STATUS_ERROR);
    }
    if (cb->magic == CB_MAGIC && cb->role == CB_ROLE_MODE_ENTRY && cb->target_engine == ENGINE_S1) {
        /* A whole mode of this game was asked for: the Kids Club, with its
         * own game-select screen.  When the player leaves it, go back to the
         * engine that asked. */
        if (gS1Vars->mode_boot != cb->switch_count) {
            gS1Vars->mode_boot = cb->switch_count;
            gCurrentGameState = S1_STATE_KIDS_CLUB;
            return Game_DoCopyProtection(S1_STATE_KIDS_CLUB);
        }
        cb->role = CB_ROLE_HOST_BOOT;
        switcher_cold_boot(cb->host_engine == ENGINE_S1 ? ENGINE_S2 : cb->host_engine);
    }
    if (cb->magic == CB_MAGIC && (cb->build_flags & CB_BUILD_DEBUG)) {
        s1_debug_trigger();
    }
    return Game_DoCopyProtection(state);
}

/* Replaces the launcher's `jal` that loads and runs the game-select screen
 * (module 0x825).  The selector returns the launcher case to run, 0 to
 * leave.  `code` is what the previous game returned (0 the first time). */
s32 s1_selector_hook(s32 id, u32 rom_start, u32 rom_end, s32 code, s32 last) {
    volatile ControlBlock *cb = gControlBlock;

    if (!s1_is_guest() || s1_phase == PHASE_IDLE) {
        return func_80029008(id, rom_start, rom_end, code, last);
    }
    if (s1_phase == PHASE_STARTED) {
        if (!s1_guest_setup()) {
            s1_guest_finish(-2, CB_STATUS_ERROR);
        }
        s1_phase = PHASE_PLAYING;
        return cb->native_id;
    }
    s1_guest_finish(code, code == S1_RET_QUIT ? CB_STATUS_ABORTED : CB_STATUS_DONE);
}
