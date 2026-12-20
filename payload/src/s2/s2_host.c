/*
 * Stadium 2 payload: host role.  Runs a Stadium 1 mini-game from inside
 * Stadium 2's own launcher loop, so that "Play a Mini-Game" and Mini-Game
 * Champion see it as one more game that returned.
 * Original code for this project.
 */
#include "s2.h"

/* Launcher ids 12..20 -> Stadium 1's own game numbers, in Stadium 1's order:
 * Magikarp's Splash, Clefairy Says, Run Rattata Run, Snore War, Thundering
 * Dynamo, Sushi-Go-Round, Ekans' Hoop Hurl, Rock Harden, Dig! Dig! Dig! */
static const u8 s1_case[FOREIGN_COUNT] = {1, 2, 3, 5, 6, 9, 13, 15, 16};
/* Each Stadium 1 game's rare Pokemon (s2_rare.c index), 0xFF = none. */
static const u8 s1_rare[FOREIGN_COUNT] = {
    0xFF, 0xFF, 0xFF, S2_RARE_HYPNO, S2_RARE_DYNAMO, 0xFF, 0xFF, S2_RARE_GOLEM, S2_RARE_SANDSLASH};

/* The other engine has used the console in between.  The switcher puts the
 * hardware registers back; these two are libultra's own ideas about the
 * hardware, which it cannot know:
 *  - the PIF command block may no longer hold Stadium 2's "read buttons"
 *    request, so make osContStartReadData write its request again;
 *  - the DAC rate: program it again from the audio driver's current setting. */
u8 s2_foreign_active; /* the game being accounted for is not a Stadium 2 game */

static void s2_after_resume(void) {
    __osContLastCmd = 0xFF;
    if (s2_audio_frequency != 0) {
        osAiSetFrequency(s2_audio_frequency);
    }
}

void s2_host_run_foreign(s32 next, u8 *ctx, s32 *next_ptr) {
    volatile ControlBlock *cb = gControlBlock;
    int champion = ctx[CTX_MODE] == 1;
    s8 level;
    int i, humans = 0;
    u8 rare = 0;
    s32 rc;

    if (next < FOREIGN_FIRST || next >= FOREIGN_FIRST + FOREIGN_COUNT) {
        return; /* original behaviour: do nothing */
    }
    level = (s8)ctx[CTX_COM_LEVEL];
    if (s1_rare[next - FOREIGN_FIRST] != 0xFF) {
        /* Seats the select screen's test code asked to be the game's rare
         * Pokemon, for this round only.  Stadium 1 makes its own roll for
         * the others (payload/src/s1/s1_rare.c). */
        rare = s2_rare_take(s1_rare[next - FOREIGN_FIRST]);
    }

    /* Request. */
    cb->role = CB_ROLE_GUEST_CALL;
    cb->host_engine = ENGINE_S2;
    cb->target_engine = ENGINE_S1;
    cb->game = (u8)next;
    cb->native_id = s1_case[next - FOREIGN_FIRST];
    for (i = 0; i < 4; i++) {
        int human = ctx[CTX_HUMAN_MASK] >> i & 1;

        humans += human;
        cb->port[i] = human ? CB_PORT_HUMAN : CB_PORT_CPU;
        cb->character[i] = (rare >> i & 1) ? S2_SPECIES_HYPNO : 0; /* any non-zero: asked for */
        cb->placing[i] = 0;
        cb->score[i] = 0;
        cb->winner[i] = 0;
    }
    /* Stadium 2's COM level is the shared index: 0 Easy, 1 Normal, 2 Hard,
     * 3 Very Hard.  Very Hard plays a Stadium 1 game at Stadium 1's Hard:
     * its computer players are only on Hyper when Hyper is picked on
     * Stadium 1's own COM level screen ("Who's the best?"). */
    cb->difficulty = level < 0 ? CB_DIFF_EASY : level > CB_DIFF_HARD ? CB_DIFF_HARD : level;
    cb->num_players = humans;
    cb->mode = champion ? CB_MODE_MATCH : CB_MODE_FREE_PLAY;
    cb->rng_seed = 0;
    cb->native_result = 0;
    cb->status = CB_STATUS_IDLE;
    cb->checksum = cb_checksum(cb);

    rc = switcher_guest_call(); /* park, run Stadium 1, resume */

    s2_after_resume();

    if (rc != CB_STATUS_DONE) {
        /* The player left the game from its pause menu ("Quit", the only
         * way out Stadium 1's pause offers), or nothing ran: what "Quit" in
         * a native game's pause menu does (module returns 1), in free play
         * and in Champion alike.  Back to the two-button top menu; a
         * Champion match ends. */
        s2_minigame_post_game(GAME_RET_QUIT, next_ptr);
        return;
    }

    if (champion) {
        /* What the shared library does for a native game: flag the winners.
         * No winner and several winners are both legal; the engine's own
         * post-game code then runs its tie-break among the flagged players
         * (or among everybody when nobody is flagged). */
        for (i = 0; i < 4; i++) {
            u8 *flags = ctx + CTX_CHAMP + CHAMP_SIZE * i + CHAMP_FLAGS;

            if (cb->winner[i]) {
                *flags |= 0x80;
            } else {
                *flags &= 0x7F;
            }
        }
    }

    /* The call a native game's case makes with the module's return value.
     * While it runs, entry.S keeps the engine from crediting a Stadium 2
     * Pokemon for this game (hook "s2_award_guard"). */
    s2_foreign_active = 1;
    s2_minigame_post_game(champion ? GAME_RET_CHAMPION_DONE : GAME_RET_FREE_PLAY_DONE, next_ptr);
    s2_foreign_active = 0;
}

/* WHO'S THE BEST? (menu-ui's top menu returns `next` = 191, with ctx+0x2180
 * = 3).  The mode is Stadium 1's own, with its own player screen and its own
 * difficulty selection, so nothing is parked: Stadium 2 is thrown away and
 * Stadium 1 is cold-booted into its Kids Club in "Who's the best?" mode.
 * When the mode ends, Stadium 1 sets role = CB_ROLE_HOST_BOOT and cold-boots
 * Stadium 2 again (control_block.h, "How a whole mode ... is started").
 * Called on the game thread from the launcher loop, after the menu's own
 * fade-out: the screen may go black here.
 *
 * switcher_cold_boot() never returns.  If the switcher is missing this
 * function does return, with next = -1, and the launcher shows the menu
 * again (the unpatched launcher would loop forever on 191). */
u32 s2_wtb_refused;

void s2_host_whos_the_best(u8 *ctx, s32 *next_ptr) {
    volatile ControlBlock *cb = gControlBlock;
    int i;

    if (switcher_present()) {
        cb->role = CB_ROLE_MODE_ENTRY;
        cb->host_engine = ENGINE_S2;
        cb->target_engine = ENGINE_S1;
        cb->game = 0;
        cb->native_id = 0;
        for (i = 0; i < 4; i++) {
            cb->port[i] = (ctx[CTX_HUMAN_MASK] >> i & 1) ? CB_PORT_HUMAN : CB_PORT_CPU;
            cb->character[i] = 0;
            cb->placing[i] = 0;
            cb->score[i] = 0;
            cb->winner[i] = 0;
        }
        /* Stadium 1 asks for its own difficulty; this is only a hint. */
        cb->difficulty = CB_DIFF_NORMAL;
        cb->num_players = 0;
        cb->mode = CB_S1_MODE_WHOS_THE_BEST;
        cb->rng_seed = 0;
        cb->native_result = 0;
        cb->status = CB_STATUS_IDLE;
        cb->checksum = cb_checksum(cb);
        switcher_cold_boot(ENGINE_S1);
    }
    /* the menu set the mode byte to S2_MODE_WTB; the select screen does not
     * take a pick while it is not 0 or 1 (seen in the emulator), so put back the
     * power-on value before the menu runs again. */
    s2_wtb_refused++;
    ctx[CTX_MODE] = 0;
    *next_ptr = NEXT_MENU;
}
