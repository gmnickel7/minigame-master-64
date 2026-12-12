/*
 * Temporary debug trigger: lets the emulator tests start a guest call or a
 * cold boot from a quiet point of Stadium 2's game thread without any menu
 * work.  Reached only through the hook in tables/debug_trigger_s2.json,
 * which build.py applies with --debug-trigger; a normal build never calls
 * this file.  Original code for this project.
 *
 * The test writes a command to the switcher state (ST_DEBUG_CMD, with the
 * player set-up in ST_DEBUG_PORTS / ST_DEBUG_DIFF).  The hook sits at the
 * top of the Stadium 2 mini-game launcher's loop, where the menu fragment
 * has just returned and the next game has not been loaded.  If a command is
 * waiting and the menu picked a native game, the command runs instead of
 * that game and the launcher goes back to its menu.
 */
#include "switcher_state.h"

void switcher_debug_s2(s32 *next) {
    volatile SwitcherState *st = gSwitcherState;
    volatile ControlBlock *cb = gControlBlock;
    u32 cmd;
    u32 i;
    u32 humans = 0;

    if (st->installed != ST_INSTALLED_MAGIC) {
        return;
    }
    cmd = st->debug_cmd;
    if (cmd == 0 || (cmd & DEBUG_CMD_FORCE_PICK) || *next < 0 || *next > 11) {
        return;
    }
    st->debug_cmd = 0;
    if (cmd & DEBUG_CMD_FAKE_RETURN) {
        if (cb->role == CB_ROLE_GUEST_CALL && cb->target_engine == ENGINE_S2) {
            for (i = 0; i < 4; i++) {
                cb->winner[i] = (i == 0);
                cb->placing[i] = (i == 0) ? 1 : 2;
            }
            cb->native_result = *next;
            cb->status = CB_STATUS_DONE;
            switcher_guest_return();
        }
        return;
    }
    if (cmd & (DEBUG_CMD_COLD_BOOT | DEBUG_CMD_MODE_ENTRY)) {
        cb->role = (cmd & DEBUG_CMD_MODE_ENTRY) ? CB_ROLE_MODE_ENTRY : CB_ROLE_HOST_BOOT;
        cb->host_engine = ENGINE_S2;
        cb->mode = (u8)st->debug_diff;        /* mode entry: which mode */
        for (i = 0; i < 4; i++) {
            cb->port[i] = st->debug_ports[i];
        }
        cb->return_menu = CB_RETURN_TITLE;
        cb->checksum = cb_checksum(cb);
        switcher_cold_boot(cmd & 3);
    }

    cb->host_engine = ENGINE_S2;
    cb->target_engine = ENGINE_S1;
    cb->native_id = (u8)(cmd & DEBUG_CMD_CASE_MASK);
    cb->game = 0xFF;
    for (i = 0; i < 4; i++) {
        cb->port[i] = st->debug_ports[i];
        if (cb->port[i] == CB_PORT_HUMAN) {
            humans++;
        }
        cb->character[i] = 0;
        cb->placing[i] = 0;
        cb->score[i] = 0;
        cb->winner[i] = 0;
    }
    cb->difficulty = (u8)st->debug_diff;
    cb->num_players = (u8)humans;
    cb->mode = 0;
    cb->rng_seed = 0;
    cb->native_result = 0;
    cb->status = CB_STATUS_IDLE;
    st->debug_result = switcher_guest_call();
    *next = -1;
}
