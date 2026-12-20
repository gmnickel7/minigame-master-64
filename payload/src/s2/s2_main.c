/*
 * Stadium 2 payload: role detection and the guest role.
 * Original code for this project.
 *
 * Guest role: another engine (Stadium 1) is parked in Expansion Pak memory
 * and has asked for one Stadium 2 mini-game.  This engine boots normally,
 * goes straight into its mini-game launcher on the launcher's own "demo"
 * path (the only path that sets players up without the menu), plays the one
 * game, writes who won into the control block and hands back to the
 * switcher.
 */
#include "s2.h"
#include "os_sleep.h"

u8 s2_role;
u8 s2_guest_game;
u8 s2_guest_mode;
u8 s2_guest_level;
u8 s2_guest_mask;
s32 s2_last_ret;
u32 s2_capture_count;
u8 s2_won[4];

static int cb_request_is_for_us(void) {
    const volatile ControlBlock *cb = gControlBlock;

    if (cb->magic != CB_MAGIC) {
        return 0;
    }
    if (cb->role != CB_ROLE_GUEST_CALL || cb->target_engine != ENGINE_S2) {
        return 0;
    }
    return cb->native_id < S2_NATIVE_GAMES;
}

/* Called once per boot of the Stadium 2 engine (entry.S clears .bss first),
 * on the game thread, after the engine's own game-thread init. */
void s2_payload_init(void) {
    volatile ControlBlock *cb = gControlBlock;
    int i;
    u8 mask = 0;

    s2_role = S2_ROLE_HOST;
    /* See s1_state_hook: undo the switcher's 4 MB report once libultra has
     * read it, so a RESET still finds the Expansion Pak. */
    if (cb->magic == CB_MAGIC && cb->real_mem_size) {
        *(volatile u32 *)0x80000318 = cb->real_mem_size;
    }
    if (!cb_request_is_for_us()) {
        return;
    }

    for (i = 0; i < 4; i++) {
        if (cb->port[i] == CB_PORT_HUMAN) {
            mask |= 1 << i;
        }
    }
    s2_guest_game = cb->native_id;
    s2_guest_mode = (cb->mode == CB_MODE_FREE_PLAY) ? 0 : 1;
    s2_guest_faceoff = cb->mode == CB_MODE_WTB_MATCH ? FACEOFF_AFTER_TIE
                       : cb->mode == CB_MODE_FACEOFF ? FACEOFF_ONLY
                                                     : FACEOFF_NONE;
    if (s2_guest_faceoff == FACEOFF_ONLY) {
        s2_guest_game = NEXT_FACEOFF; /* the launcher's first `next` */
    }
    s2_guest_level = cb->difficulty > CB_DIFF_TOP ? CB_DIFF_TOP : cb->difficulty;
    s2_guest_mask = mask;
    s2_last_ret = -1;
    s2_role = S2_ROLE_GUEST;

    cb->status = CB_STATUS_RUNNING;
    cb->checksum = cb_checksum(cb);
}

/* The shared mini-game library reports the outcome of every game through one
 * function; entry.S forwards its arguments here.  The library ignores repeat
 * calls for the same game object (bit 0 of obj+56), and so do we. */
void s2_capture_result(const u32 *obj, u32 w1, u32 w2, u32 w3, u32 w4) {
    if (obj[56 / 4] & 1) {
        return;
    }
    s2_won[0] = w1 != 0;
    s2_won[1] = w2 != 0;
    s2_won[2] = w3 != 0;
    s2_won[3] = w4 != 0;
    s2_capture_count++;
}

/* Results of the game that just ran, into the control block. */
static void s2_report_results(s32 ret) {
    volatile ControlBlock *cb = gControlBlock;
    int finished =
        (ret == GAME_RET_FREE_PLAY_DONE || ret == GAME_RET_CHAMPION_DONE) && s2_capture_count != 0;
    int i;

    for (i = 0; i < 4; i++) {
        u8 won = finished && s2_won[i];

        cb->winner[i] = won;
        cb->placing[i] = !finished ? 0 : won ? 1 : 2;
        cb->score[i] = 0; /* Stadium 2 games only report winners */
    }
    cb->native_result = ret;
    /* A module that returns anything else, or that never reported an
     * outcome, was left from its pause menu. */
    cb->status = finished ? CB_STATUS_DONE : CB_STATUS_ABORTED;
}

/* Hook "s2_launcher": replaces `jal func_800727D4` in the state-10 handler
 * (0x8006511C).  The original argument (0) is in a0 and ignored. */
void s2_launcher_hook(void) {
    volatile ControlBlock *cb = gControlBlock;

    if (s2_role != S2_ROLE_GUEST) {
        s2_minigame_launcher(0);
        return;
    }

    s2_capture_count = 0;
    /* Sound effects.  The engine plays them through a sequence of its own
     * (seq 9 on sequence player 2), which the mini-game menu starts when it
     * opens (module 0x87E's entry: play-sound with the special id 0xFFF).
     * The guest goes from the boot straight to the game without the menu,
     * so start it the same way here; without it every effect that goes
     * through that player is silent (e.g. Rampage Rollout's hits).  The
     * state-10 handler has already reset the audio heap for the mini-game
     * mode and started the other players, as on a native launch. */
    s2_sound_play(S2_SOUND_SFX_START);
    s2_minigame_launcher(1); /* returns when the game is over */
    /* The launcher's exit has queued a fade-out (6 frames) for every
     * sequence player, but queued audio commands only reach the audio
     * thread when a frame hands them over, and no frame follows here.  Hand
     * them over, then let the fade happen before the switcher stops the
     * audio interface, instead of cutting whatever still sounds (the
     * winner's fanfare, still ringing when A dismissed the banner). */
    s2_audio_flush();
    os_sleep_fields(S2_GUEST_EXIT_WAIT);

    s2_report_results(s2_last_ret);
    cb->role = CB_ROLE_GUEST_RETURN;
    cb->checksum = cb_checksum(cb);
    switcher_guest_return();
    for (;;) {
    }
}

/* Hook "s2_return_menu": the launcher's call of func_80072774(ctx) right
 * before its loop (0x80072964, both paths).  After the call: when this boot
 * ends a whole mode of the other engine that was started from the Minigame
 * Master page (Stadium 1's "Who's the best?", cb->return_menu ==
 * CB_RETURN_MINIGAME_MASTER), open the top menu on that page, with WHO'S
 * THE BEST? highlighted (ctx mode S2_MODE_WTB, s2_menu.c), and consume the
 * request. */
extern void func_80072774(u8 *ctx);
extern void s2_fill_line(u16 rgba5551);

/* Loads show a one-line frame buffer filled with one colour; a new scene
 * takes the line's colour as its own, and the in-game fades keep it. In
 * Stadium 2 the title-to-menu fade leaves it white, so every load from
 * the mini-game menu on (menu to instructions, game back to the menu) holds
 * white. Our boot skips the title and would hold black instead. */
#define S2_HOLD_WHITE 0xFFFF

void s2_return_menu_hook(u8 *ctx) {
    volatile ControlBlock *cb = gControlBlock;

    func_80072774(ctx);
    if (s2_role == S2_ROLE_HOST) {
        s2_fill_line(S2_HOLD_WHITE);
    }
    if (s2_role != S2_ROLE_HOST || cb->magic != CB_MAGIC || cb->role != CB_ROLE_HOST_BOOT ||
        cb->return_menu != CB_RETURN_MINIGAME_MASTER) {
        return;
    }
    ctx[CTX_MODE] = S2_MODE_WTB;
    cb->return_menu = CB_RETURN_TITLE;
    cb->checksum = cb_checksum(cb);
}

/* Hook "s2_boot_logo": the boot state's (17) call of the N64-logo fragment
 * (func_80065B20 at 0x80065B54: s2_fragment_load_and_call(idx, 0x10CF70,
 * 0x10D470, 0, 0); the fifth argument is at 16(sp) of the caller).
 *
 * Inside its own pool push/pop ("LGVW") the fragment sets up display lists,
 * the message system (func_8004C09C(3): text banks 1 and 2), the logo's
 * sprite bank and asset segment and a print buffer, fades the logo in,
 * queues the audio preset func_8002596C(10), runs the engine's one-time init
 * func_80064F54 (flag 0x8009DE90: save data and settings, Pokemon data
 * table, Game Pak check; it formats 14 strings with the message system, so
 * that system must be up), holds the logo for at least a second, fades out
 * and tears everything down again (func_8004C398 ends the message system).
 *
 * When the switcher has booted this engine (a guest game, or the host after
 * a mode of the other engine; cb->switch_count != 0) the console was
 * switched on long ago and the logo has been seen: run only the parts that
 * last, in the fragment's order, and show nothing.  At power-on and after
 * RESET (switch_count is 0: the switcher's init has just copied the
 * template) the original fragment runs. */
#define POOL_TAG_LGVW     0x4C475657u /* "LGVW", the fragment's tag */
#define MSG_BANKS_1_2     3           /* func_8004C09C flags         */
#define AUDIO_PRESET_LOGO 10

extern s32 s2_fragment_load_and_call(s32 idx, u32 rom_start, u32 rom_end, s32 a, s32 b);
extern void main_pool_push_state(u32 tag);
extern void main_pool_pop_state(u32 tag);
extern void s2_msg_system_start(s32 flags);
extern void s2_msg_system_end(void);
extern void s2_audio_preset(s32 preset);
extern void s2_game_one_time_init(void);

void s2_boot_logo_hook(s32 idx, u32 rom_start, u32 rom_end, s32 a, s32 b) {
    const volatile ControlBlock *cb = gControlBlock;

    if (cb->magic != CB_MAGIC || cb->switch_count == 0) {
        s2_fragment_load_and_call(idx, rom_start, rom_end, a, b);
        return;
    }
    main_pool_push_state(POOL_TAG_LGVW);
    s2_msg_system_start(MSG_BANKS_1_2);
    s2_audio_preset(AUDIO_PRESET_LOGO);
    s2_game_one_time_init();
    s2_msg_system_end();
    main_pool_pop_state(POOL_TAG_LGVW);
}
