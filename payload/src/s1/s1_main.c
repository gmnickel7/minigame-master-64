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
 *                     to the switcher; in the "Who's the best?" mode entry,
 *                     start at that mode's own set-up, leave the mode when
 *                     the player backs out or quits, and let the random
 *                     picks include Stadium 2's twelve games (run as guests).
 *
 * Original code for this project.
 */
#include "s1.h"
#include "switcher_state.h"
#include "os_sleep.h"

/* Guest progress (gS1Vars->phase).  The variables survive engine switches,
 * so this is reset by hand each time a request is picked up. */
#define s1_phase      (gS1Vars->phase)
#define PHASE_IDLE    0
#define PHASE_STARTED 1 /* request accepted, launcher not reached yet */
#define PHASE_PLAYING 2 /* the game has been handed to the launcher   */

static int s1_is_guest(void) {
    const volatile ControlBlock *cb = gControlBlock;
    return cb->magic == CB_MAGIC && cb->role == CB_ROLE_GUEST_CALL &&
           cb->target_engine == ENGINE_S1;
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

    /* The payload's own art (s1_wtb.c), stored by the builder outside
     * Stadium 1's ranges. */
    if (offset - S1_ART_VIRT < s1_cfg_art_size) {
        mesg->dev_addr = s1_cfg_art_rom + (offset - S1_ART_VIRT);
        return osEPiStartDma(handle, mesg, direction);
    }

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

    if (K32(k, K_PATCH_CODE) != K_PATCH_CODE_OLD || K32(k, K_PATCH_MENU) != K_PATCH_MENU_OLD ||
        K32(k, K_PATCH_DATA) != K_PATCH_DATA_OLD) {
        return 0;
    }
    K32(k, K_PATCH_DATA) = K_PATCH_DATA_NEW;
    K32(k, K_PATCH_CODE) = K_PATCH_CODE_NEW;
    K32(k, K_PATCH_MENU) = K_PATCH_MENU_NEW;
    osWritebackDCache(k + K_PATCH_CODE, K_PATCH_MENU + 4 - K_PATCH_CODE);
    osInvalICache(k + K_PATCH_CODE, K_PATCH_MENU + 4 - K_PATCH_CODE);
    /* A Mini-Game Champion round that ties shows FACE OFF on its banner. */
    gS1Vars->fo_kind = FO_NONE;
    if (cb->mode == CB_MODE_MATCH && s1_ovl_load()) {
        s1_fo_patch(k, FO_CHAMPION);
    }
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

    if (cmd == 0 || (cmd & (DEBUG_CMD_FAKE_RETURN | DEBUG_CMD_FORCE_PICK))) {
        return;
    }
    st->debug_cmd = 0;
    if (cmd & (DEBUG_CMD_COLD_BOOT | DEBUG_CMD_MODE_ENTRY)) {
        cb->role = (cmd & DEBUG_CMD_MODE_ENTRY) ? CB_ROLE_MODE_ENTRY : CB_ROLE_HOST_BOOT;
        cb->host_engine = ENGINE_S1;
        cb->mode = (u8)st->debug_diff;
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

    /* The switcher tells libultra the console has 4 MB while this engine
     * initialises.  That is read once, in osInitialize; put the real size
     * back so a RESET (which keeps low memory) finds the Expansion Pak. */
    if (cb->magic == CB_MAGIC && cb->real_mem_size &&
        *(volatile u32 *)0x80000318 != cb->real_mem_size) {
        *(volatile u32 *)0x80000318 = cb->real_mem_size;
    }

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
        /* Back to the engine that asked, at the menu the mode was started
         * from.  return_reason was set where the decision was taken (the
         * selector hook); the plain Kids Club leaves through its own menu. */
        if (cb->mode != CB_S1_MODE_WHOS_THE_BEST) {
            cb->return_reason = CB_EXIT_BACK;
        }
        cb->return_menu =
            cb->mode == CB_S1_MODE_WHOS_THE_BEST ? CB_RETURN_MINIGAME_MASTER : CB_RETURN_TITLE;
        cb->role = CB_ROLE_HOST_BOOT;
        cb->checksum = cb_checksum(cb);
        switcher_cold_boot(cb->host_engine == ENGINE_S1 ? ENGINE_S2 : cb->host_engine);
    }
    if (cb->magic == CB_MAGIC && (cb->build_flags & CB_BUILD_DEBUG)) {
        s1_debug_trigger();
    }
    return Game_DoCopyProtection(state);
}

/* ---- "Who's the best?" mode entry --------------------------------------- */

static int s1_is_wtb_mode(void) {
    const volatile ControlBlock *cb = gControlBlock;
    return cb->magic == CB_MAGIC && cb->role == CB_ROLE_MODE_ENTRY &&
           cb->target_engine == ENGINE_S1 && cb->mode == CB_S1_MODE_WHOS_THE_BEST;
}

static u8 *game_select(void) {
    return gFragments[S1_FRAGMENT39_INDEX].vaddr;
}

/* Patched over the game-select module's `jal` for "B on the player screen"
 * (which would go back to the Kids Club's first menu, where free play could
 * be picked).  Does what "B" on that first menu does: fade out and return
 * "no game", so the launcher leaves the Kids Club and the state hook starts
 * the host engine again.  The module's own code after the call closes the
 * panel and plays the "back" sound as before. */
void s1_wtb_back(void) {
    u8 *f = game_select();

    K16(f, F39_STATE) = F39_STATE_LEAVE;
    K16(f, F39_SLOT) = -1;
    func_80007990(1);
    func_80006CB4(15);
    func_8004B9C4(15);
    gControlBlock->return_reason = CB_EXIT_BACK;
}

/* With four humans the Kids Club skips its COM level screen and leaves the
 * level where it was (Normal); this ROM picks Normal, Hard or Hyper at random
 * for each game then. Set when a game has been picked (the select module also
 * runs the player screen); a Stadium 2 guest game gets it as its COM level. */
static void s1_four_humans_level(u8 *k) {
    u32 i;

    for (i = 0; i < 4; i++) {
        if (K16(k, K_IS_COM + 2 * i) != 0) {
            return;
        }
    }
    K16(k, K_DIFFICULTY) = (s16)cb_four_humans_level();
}

/* Load the game-select module, patch it for the mode, run it, free it: what
 * the launcher's load-and-call does, with the patches in between. */
static s32 s1_run_game_select(u8 *k, s32 id, u32 rom_start, u32 rom_end, s32 code, s32 last) {
    S1Entry entry = func_80004454(id, rom_start, rom_end);
    u8 *f = game_select();
    u32 *site = (u32 *)(f + F39_BACK_CALL);
    u32 expect = 0x0C000000u | (((u32)(f + F39_BACK_FUNC) >> 2) & 0x03FFFFFFu);
    s32 picker = K16(k, K_PICKER);
    s32 r;

    gS1Vars->back_patched = 0;
    if (*site == expect) {
        *site = 0x0C000000u | (((u32)s1_wtb_back >> 2) & 0x03FFFFFFu);
        osWritebackDCache(site, 4);
        osInvalICache(site, 4);
        gS1Vars->back_patched = 1;
    }
    s1_sel_prepare(k, f, code, picker >= 0 && picker <= 3 && K16(k, K_IS_COM + 2 * picker) != 0);
    r = entry(code, last);
    main_pool_try_free((void *)entry);
    return r;
}

/* Run Stadium 2 game `id` as a guest, with this session's players and
 * difficulty (mode CB_MODE_WTB_MATCH), or only the quiz face-off that
 * decides game `id` among the players in `tied` (CB_MODE_FACEOFF).  Returns
 * the guest call's result. */
static s32 s1_play_s2_game(u8 *k, int id, u8 guest_mode, u32 tied) {
    volatile ControlBlock *cb = gControlBlock;
    u8 mode = cb->mode, host = cb->host_engine;
    u32 humans = 0, i;
    s32 r;

    cb->role = CB_ROLE_GUEST_CALL;
    cb->host_engine = ENGINE_S1;
    cb->target_engine = ENGINE_S2;
    cb->game = (u8)id;
    cb->native_id = (u8)(id < 12 ? id : 0);
    for (i = 0; i < 4; i++) {
        int human = K16(k, K_IS_COM + 2 * i) == 0;
        cb->port[i] = human ? CB_PORT_HUMAN : CB_PORT_CPU;
        cb->character[i] = 0;
        cb->winner[i] = (u8)(tied >> i & 1);
        cb->placing[i] = 0;
        cb->score[i] = 0;
        humans += human;
    }
    /* Kids Club difficulty is the shared index: 0 Easy .. 3 Hyper (= Very Hard). */
    i = (u32)K16(k, K_DIFFICULTY);
    cb->difficulty = (u8)(i > CB_DIFF_TOP ? CB_DIFF_TOP : i);
    cb->num_players = (u8)humans;
    cb->mode = guest_mode;
    cb->rng_seed = 0;
    cb->native_result = 0;
    cb->status = CB_STATUS_IDLE;
    cb->checksum = cb_checksum(cb);
    /* The select screen's music is still playing (a Stadium 1 game fades it
     * out when it starts).  Fade it out now and give the audio threads time
     * to do it, so the engine is parked silent.  Otherwise the parked music
     * plays on for the 15-20 frames between the resume and the results' own
     * song (s1_wtb_results).  The stop and the longer second wait let the
     * echo die away too.  A sleep, not a busy-wait: the audio threads have a
     * lower priority than this one (os_sleep.h). */
    func_8004B9C4(S1_MUSIC_STOP_FRAMES);
    os_sleep_fields(S1_MUSIC_FADE_WAIT);
    MusStopAllSongs(); /* whatever the fade left, and its echo */
    os_sleep_fields(S1_MUSIC_STOP_WAIT);
    r = switcher_guest_call();

    /* Back in the mode: restore the request that started it.  Each engine
     * switch counts, so the boot markers move with the count. */
    cb->role = CB_ROLE_MODE_ENTRY;
    cb->host_engine = host;
    cb->target_engine = ENGINE_S1;
    cb->mode = mode;
    cb->checksum = cb_checksum(cb);
    gS1Vars->mode_boot = cb->switch_count;
    gS1Vars->wtb_boot = cb->switch_count;
    gS1Vars->s2_games++;
    gS1Vars->last_s2_result = r;
    return r;
}

/* A Stadium 1 game of this session ended in a tie (s1_faceoff_ovl.c held
 * its stars back): Stadium 2 runs the face-off, and its winner gets the star
 * through the end of game that follows a Stadium 2 game.  If the face-off
 * could not run, every tied player keeps the star, as Stadium 1 gives it. */
static s32 s1_wtb_faceoff(u8 *k) {
    volatile ControlBlock *cb = gControlBlock;
    u32 tied = gS1Vars->fo_mask, i;

    gS1Vars->fo_pending = 0;
    if (s1_play_s2_game(k, (int)gS1Vars->last_game, CB_MODE_FACEOFF, tied) != CB_STATUS_DONE) {
        for (i = 0; i < 4; i++) {
            cb->winner[i] = (u8)(tied >> i & 1);
        }
    }
    return s1_wtb_results(k, CB_STATUS_DONE);
}

static s32 s1_wtb_selector(s32 id, u32 rom_start, u32 rom_end, s32 code, s32 last) {
    volatile ControlBlock *cb = gControlBlock;
    u8 *k = kids_club();
    s32 picked;
    int i;

    if (gS1Vars->wtb_boot != cb->switch_count) {
        /* First call of this boot: open "Who's the best?" at its own player
         * screen, the way the module shows it after a finished session (code
         * 4): mode set, cursor on "OK", the native default difficulty and
         * win target.  Player 1 (who chose the mode on the Stadium 2 menu)
         * has joined, so player 1 can move the cursor up for the others to
         * join; the ports the Stadium 2 menu had as humans are joined too. */
        gS1Vars->wtb_boot = cb->switch_count;
        cb->return_reason = CB_EXIT_BACK;
        if (k != 0) {
            u32 humans = 0;

            K16(k, K_MODE) = CB_S1_MODE_WHOS_THE_BEST;
            for (i = 0; i < 4; i++) {
                int human = i == 0 || cb->port[i] == CB_PORT_HUMAN;
                K16(k, K_IS_COM + 2 * i) = human ? 0 : 1;
                K16(k, K_STARS + 2 * i) = 0;
                humans += human;
            }
            K16(k, K_HUMANS) = (s16)humans;
            K16(k, K_DIFFICULTY) = 1;
            K16(k, K_WIN_TARGET) = 3;
            /* Module 0x878 has just been loaded and has not run yet. */
            if (s1_ovl_load()) {
                s1_fo_patch(k, FO_WTB);
            }
        }
        s1_guRandom_seed ^= osGetCount() ^ (cb->switch_count * 0x9E3779B1u);
        code = S1_CODE_WTB_SETUP;
    } else if (code == S1_CODE_TOP_MENU) {
        /* "Quit" in a game's end menu: leave the mode. */
        cb->return_reason = CB_EXIT_QUIT;
        return 0;
    }
    if (k == 0) {
        cb->return_reason = CB_EXIT_ERROR;
        return 0;
    }
    if (gS1Vars->fo_pending) {
        code = s1_wtb_faceoff(k);
        if (code == S1_CODE_TOP_MENU) {
            cb->return_reason = CB_EXIT_QUIT;
            return 0;
        }
    }

    for (;;) {
        s32 g;

        if (code == S1_CODE_WTB_SETUP) {
            gS1Vars->played21 = 0; /* a new session starts with the set-up */
            gS1Vars->last_game = SEL_NONE;
        }
        picked = s1_run_game_select(k, id, rom_start, rom_end, code, last);
        if (picked == 0) {
            return 0; /* backed out: leave the mode */
        }
        s1_four_humans_level(k); /* the players are known now */
        g = s1_game_of_case(picked);
        if (g >= 0) {
            gS1Vars->played21 |= 1u << g;
            gS1Vars->last_game = (u32)g;
        }
        if (g < 0 || g >= 12) {
            return picked; /* a Stadium 1 game: the launcher runs it */
        }
        /* A Stadium 2 game: this engine is parked at a quiet point (the
         * select screen has faded out and freed everything), Stadium 2 runs
         * the game, this engine resumes here and shows the end of the game
         * the way its own games do. */
#ifdef S1_TEST_FAKE_S2
        /* Test builds only (EXTRA_CFLAGS): no engine switch, port 4 "won". */
        for (i = 0; i < 4; i++) {
            cb->winner[i] = i == 3;
        }
        code = s1_wtb_results(k, CB_STATUS_DONE);
#else
        code = s1_wtb_results(k, s1_play_s2_game(k, g, CB_MODE_WTB_MATCH, 0));
#endif
        if (code == S1_CODE_TOP_MENU) {
            cb->return_reason = CB_EXIT_QUIT;
            return 0;
        }
        last = picked;
    }
}

/* Replaces the launcher's `jal` that loads and runs the game-select screen
 * (module 0x825).  The selector returns the launcher case to run, 0 to
 * leave.  `code` is what the previous game returned (0 the first time). */
s32 s1_selector_hook(s32 id, u32 rom_start, u32 rom_end, s32 code, s32 last) {
    volatile ControlBlock *cb = gControlBlock;

    gS1Vars->rare_decided = 0; /* a new pick: the rare Pokemon are decided again */
    gS1Vars->swap_binds = 0;
    gS1Vars->swap_n = 0;

    if (s1_is_wtb_mode()) {
        return s1_wtb_selector(id, rom_start, rom_end, code, last);
    }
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
