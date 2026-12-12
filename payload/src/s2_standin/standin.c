/*
 * TEST ONLY: stand-in switcher for Stadium 2 payload tests (see entry.S).
 * Original code for this project.
 *
 * guest tests: standin_init plants a "guest call" request in the control
 *   block from the configuration, as the real switcher would have before
 *   cold-booting Stadium 2; standin_guest_return records that it was reached
 *   and stops.
 * host tests: standin_guest_call logs the request and either returns a
 *   configured result at once, or runs a native Stadium 2 mini-game in place
 *   of the requested Stadium 1 game and returns who really won it.
 */
#include "control_block.h"

typedef struct StandinConfig {
    /* 0x00 */ u8 guest_enable;      /* 1: plant a guest call at init        */
    /* 0x01 */ u8 guest_game;        /* Stadium 2 game 0..11                 */
    /* 0x02 */ u8 guest_mode;        /* cb->mode                             */
    /* 0x03 */ u8 guest_diff;        /* cb->difficulty                       */
    /* 0x04 */ u8 guest_port[4];     /* CB_PORT_*                            */
    /* 0x08 */ u8 call_mode;         /* 0 = configured result, 1 = native game */
    /* 0x09 */ u8 call_status;       /* configured result: CB_STATUS_*       */
    /* 0x0A */ u8 native_game;       /* 2, 5, 8 or 10                        */
    /* 0x0B */ u8 cold_boot_returns; /* 1: cold boot returns (no switcher)  */
    /* 0x0C */ u8 call_winner[4];    /* configured result                    */
} StandinConfig;

typedef struct StandinLog {
    u32 init_count;
    u32 call_count;
    u32 return_count;
    s32 native_ret;                  /* what the native stand-in game returned */
    u8  native_flags[4];             /* champion win flags it left             */
    u8  request[0x80];               /* control block as the host sent it      */
    u32 cold_boot_count;
    u32 cold_boot_engine;
    u8  cold_boot_cb[0x80];          /* control block at the cold boot         */
} StandinLog;

extern const StandinConfig standin_config;
extern const u32 standin_template_cb[0x20];
StandinLog standin_log;

/* Stadium 2 engine (tables/s2_usa_symbols.ld). */
extern u8 gMiniCtx[];
extern void s2_minigame_set_humans(void *ctx, u32 mask);
extern s32 s2_fragment_load_and_call(s32 idx, u32 rom_start, u32 rom_end, s32 a, void *b);

#define CTX_MODE        0x2180
#define CTX_HUMAN_MASK  0x2182
#define CTX_FLAGS(i)    (0x2190 + 0x18 * (i) + 0x16)

/* The four Stadium 2 games whose modules need no extra library. */
static const struct { u8 id; u8 set_humans; u16 module; u32 rom_start, rom_end; } native[] = {
    {  2, 1, 0x865, 0x2894B0, 0x299920 },
    {  5, 1, 0x866, 0x299920, 0x2A24E0 },
    {  8, 1, 0x867, 0x2A24E0, 0x2B1540 },
    { 10, 0, 0x868, 0x2B1540, 0x2BB830 },
};

u32 standin_init(void) {
    volatile ControlBlock *cb = gControlBlock;
    volatile u32 *dst = (volatile u32 *)CONTROL_BLOCK_ADDR;
    unsigned i;

    for (i = 0; i < 0x20; i++) {
        dst[i] = standin_template_cb[i];
    }
    for (i = 0; i < sizeof(standin_log); i++) {
        ((u8 *)&standin_log)[i] = 0;
    }
    standin_log.init_count = 1;
    if (standin_config.guest_enable) {
        cb->role          = CB_ROLE_GUEST_CALL;
        cb->host_engine   = ENGINE_S1;
        cb->target_engine = ENGINE_S2;
        cb->game          = standin_config.guest_game;
        cb->native_id     = standin_config.guest_game;
        for (i = 0; i < 4; i++) {
            cb->port[i] = standin_config.guest_port[i];
        }
        cb->difficulty    = standin_config.guest_diff;
        cb->mode          = standin_config.guest_mode;
        cb->status        = CB_STATUS_REQUESTED;
    }
    cb->checksum = cb_checksum(cb);
    return 0;
}

s32 standin_guest_call(void) {
    volatile ControlBlock *cb = gControlBlock;
    unsigned i;

    for (i = 0; i < 0x80; i++) {
        standin_log.request[i] = ((volatile u8 *)cb)[i];
    }
    standin_log.call_count++;

    if (standin_config.call_mode == 0) {
        for (i = 0; i < 4; i++) {
            cb->winner[i]  = standin_config.call_winner[i];
            cb->placing[i] = standin_config.call_winner[i] ? 1 : 2;
        }
    } else {
        u8 *ctx = gMiniCtx;
        s32 ret = -1;

        for (i = 0; i < sizeof(native) / sizeof(native[0]); i++) {
            if (native[i].id == standin_config.native_game) {
                if (native[i].set_humans) {
                    s2_minigame_set_humans(ctx, ctx[CTX_HUMAN_MASK]);
                }
                ret = s2_fragment_load_and_call(native[i].module - 0x810, native[i].rom_start,
                                                native[i].rom_end, 0, ctx);
            }
        }
        standin_log.native_ret = ret;
        for (i = 0; i < 4; i++) {
            u8 flags = ctx[CTX_FLAGS(i)];

            standin_log.native_flags[i] = flags;
            cb->winner[i]  = flags >> 7;
            cb->placing[i] = flags >> 7 ? 1 : 2;
            /* Leave the opposite of the truth behind, so a host stub that
             * did not translate the control block would award the wrong
             * players. */
            ctx[CTX_FLAGS(i)] = flags ^ 0x80;
        }
        if (ctx[CTX_MODE] != 1 || (ret != 0 && ret != 2)) {
            for (i = 0; i < 4; i++) {
                ctx[CTX_FLAGS(i)] = standin_log.native_flags[i];
            }
        }
        cb->native_result = ret;
        cb->status = (ret == 0 || ret == 2) ? CB_STATUS_DONE : CB_STATUS_ABORTED;
        cb->role = CB_ROLE_GUEST_RETURN;
        cb->checksum = cb_checksum(cb);
        return cb->status;
    }
    cb->status = standin_config.call_status;
    cb->role = CB_ROLE_GUEST_RETURN;
    cb->checksum = cb_checksum(cb);
    return (s32)(signed char)standin_config.call_status;
}

/* Records a mode entry / host boot request.  The real switcher never
 * returns from here; with cold_boot_returns set this one does, which is what
 * the host stub sees when the switcher cannot start the other engine. */
void standin_cold_boot(u32 engine) {
    unsigned i;

    for (i = 0; i < 0x80; i++) {
        standin_log.cold_boot_cb[i] = ((volatile u8 *)gControlBlock)[i];
    }
    standin_log.cold_boot_engine = engine;
    standin_log.cold_boot_count++;
    if (standin_config.cold_boot_returns) {
        return;
    }
    for (;;) {
    }
}

void standin_guest_return(void) {
    standin_log.return_count++;
    for (;;) {
    }
}
