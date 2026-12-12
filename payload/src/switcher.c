/*
 * Engine switcher.
 *
 * Runs from Expansion Pak memory (0x807F0000), which neither game uses.
 *
 *   cold boot     replace whatever engine is in the low 4 MB with another
 *                 one, the way the console's boot code would have loaded it
 *                 from a cartridge, and start it;
 *   guest call    park the running engine (the host) in the upper 4 MB,
 *                 cold-boot the other engine (the guest) into one mini-game;
 *   guest return  throw the guest away, put the host back exactly as it was
 *                 and return into it as if a function had returned.
 *
 * Original code for this project.  No libultra: hardware registers are used
 * directly, because the engine that owns libultra is being parked or thrown
 * away.
 */
#include "switcher_state.h"
#include "n64hw.h"

/* switcher_entry.S */
unsigned int switcher_irq_off(void);
void switcher_set_sr(unsigned int sr);
unsigned int switcher_count(void);
void switcher_flush_dcache(void);
void switcher_flush_icache(void);
void switcher_inval_icache_range(unsigned int start, unsigned int len);
void switcher_mark_parked(void);
void switcher_save_cpu(volatile SwitcherState *st);
void switcher_resume(volatile SwitcherState *st, int result) __attribute__((noreturn));
void switcher_jump_to_engine(unsigned int entry) __attribute__((noreturn));
extern const ControlBlock switcher_template_cb;
extern const EngineConfig switcher_config[ENGINE_COUNT];

void switcher_panic_c(unsigned int code, unsigned int arg) __attribute__((noreturn));

#define SR_IE 1u

static void spin_until_clear(unsigned int reg, unsigned int mask, unsigned int tries) {
    while ((IO_READ(reg) & mask) != 0 && tries != 0) {
        tries--;
    }
}

/* Busy-wait for `ticks` of the CPU counter (46.875 MHz on the console). */
static void wait_ticks(unsigned int ticks) {
    unsigned int start = switcher_count();
    while (switcher_count() - start < ticks) {
    }
}

/* Let the audio DAC play out what it has queued (at most two buffers), so it
 * is not left reading memory that is about to hold something else.  Bounded:
 * three video fields. */
static int drain_audio(void) {
    unsigned int start = switcher_count();
    while ((IO_READ(AI_STATUS) & AI_STATUS_BUSY) != 0) {
        if (switcher_count() - start > 3 * COUNT_PER_FIELD) {
            return 0;
        }
    }
    return 1;
}

/* Bring every device that can raise an interrupt or touch RAM to rest.
 * Used on an engine that is being thrown away. */
static void quiet_hardware(void) {
    /* No device may interrupt the CPU from here on. */
    IO_WRITE(MI_INTR_MASK, MI_MASK_CLR_ALL);

    /* Signal processor: give a running task a moment to finish, then halt. */
    {
        unsigned int tries = 2000000;
        while ((IO_READ(SP_STATUS) & SP_STATUS_HALT) == 0 && tries != 0) {
            tries--;
        }
    }
    spin_until_clear(SP_DMA_BUSY, 1, 1000000);
    IO_WRITE(SP_STATUS, SP_RESET_VALUE);

    /* Display processor: wait for the pipeline to drain, then clear the
     * sticky control bits a task may have left set. */
    spin_until_clear(DPC_STATUS, DPC_BUSY_MASK, 2000000);
    IO_WRITE(DPC_STATUS, DPC_CLR_XBUS | DPC_CLR_FREEZE | DPC_CLR_FLUSH);
    IO_WRITE(MI_MODE, MI_CLR_DP_INTR);

    /* Audio: let queued samples finish, then stop the DAC from pulling
     * more and acknowledge its interrupt. */
    drain_audio();
    IO_WRITE(AI_CONTROL, 0);
    IO_WRITE(AI_STATUS, 0);

    /* Video: blank the screen (the frame buffer is about to be overwritten),
     * park the interrupt line and acknowledge it, as the boot code does. */
    IO_WRITE(VI_STATUS, 0);
    IO_WRITE(VI_V_INTR, 0x3FF);
    IO_WRITE(VI_H_VIDEO, 0);
    IO_WRITE(VI_CURRENT, 0);

    /* Cartridge and controller buses: let a transfer in flight finish. */
    spin_until_clear(PI_STATUS, PI_STATUS_BUSY, 4000000);
    IO_WRITE(PI_STATUS, PI_RESET | PI_CLR_INTR);
    spin_until_clear(SI_STATUS, SI_STATUS_BUSY, 4000000);
    IO_WRITE(SI_STATUS, 0);
}

/* Read `size` bytes of cartridge at `rom` into physical RAM at `ram`. */
static void cart_read(unsigned int ram, unsigned int rom, unsigned int size) {
    spin_until_clear(PI_STATUS, PI_STATUS_BUSY, 4000000);
    IO_WRITE(PI_DRAM_ADDR, ram & 0x00FFFFFF);
    IO_WRITE(PI_CART_ADDR, CART_BASE + rom);
    IO_WRITE(PI_WR_LEN, size - 1);
    while ((IO_READ(PI_STATUS) & PI_STATUS_BUSY) != 0) {
    }
    IO_WRITE(PI_STATUS, PI_CLR_INTR);
}

static void copy_words(unsigned int dst, unsigned int src, unsigned int bytes) {
    unsigned int *d = (unsigned int *)dst;
    const unsigned int *s = (const unsigned int *)src;
    const unsigned int *end = (const unsigned int *)(src + bytes);
    while (s < end) {
        *d++ = *s++;
    }
}

static unsigned int sum_words(unsigned int start, unsigned int bytes) {
    const unsigned int *s = (const unsigned int *)start;
    const unsigned int *end = (const unsigned int *)(start + bytes);
    unsigned int sum = 0;
    while (s < end) {
        sum = (sum << 1 | sum >> 31) ^ *s++;
    }
    return sum;
}

static const EngineConfig *engine_config(unsigned int engine) {
    const EngineConfig *cfg;
    if (engine == ENGINE_NONE || engine >= ENGINE_COUNT) {
        return 0;
    }
    cfg = &switcher_config[engine];
    if (cfg->entry == 0 || cfg->boot_rom == 0) {
        return 0;
    }
    return cfg;
}

/* Bytes of an engine's RAM that are parked: everything below its memory top
 * except the read-only code, which comes back from the cartridge. */
static unsigned int park_size(const EngineConfig *cfg) {
    return (cfg->text_start - KSEG0) + (cfg->mem_top - cfg->text_end);
}

/* Called once per console boot (power-on or reset) by the installer, right
 * after it copied the resident image into RAM.  Whatever was going on before
 * a reset is forgotten. */
unsigned int switcher_init_c(void) {
    volatile ControlBlock *cb = gControlBlock;
    volatile SwitcherState *st = gSwitcherState;
    const unsigned char *src = (const unsigned char *)&switcher_template_cb;
    volatile unsigned char *dst = (volatile unsigned char *)cb;
    unsigned int i;

    IO_WRITE(PI_STATUS, PI_CLR_INTR);     /* left by the installer's read */

    for (i = 0; i < sizeof(ControlBlock); i++) {
        dst[i] = src[i];
    }
    for (dst = (volatile unsigned char *)RESIDENT_VARS;
         dst < (volatile unsigned char *)RESIDENT_VARS_END; dst++) {
        *dst = 0;
    }
    for (i = 0; i < 8; i++) {
        st->boot_params[i] = ((volatile unsigned int *)OS_BOOT_PARAMS)[i];
    }
    cb->real_mem_size = *(volatile unsigned int *)OS_MEM_SIZE;
    cb->role = CB_ROLE_HOST_BOOT;
    cb->status = CB_STATUS_IDLE;
    cb->checksum = cb_checksum(cb);
    st->installed = ST_INSTALLED_MAGIC;
    return 1;
}

/* Load `engine` into the low 4 MB and start it.  Interrupts are off and we
 * are on the switcher's stack. */
static void boot_engine(const EngineConfig *cfg) __attribute__((noreturn));
static void boot_engine(const EngineConfig *cfg) {
    volatile ControlBlock *cb = gControlBlock;
    volatile SwitcherState *st = gSwitcherState;
    volatile unsigned int *params = (volatile unsigned int *)OS_BOOT_PARAMS;
    unsigned int i;

    quiet_hardware();

    /* Boot parameters libultra reads during osInitialize: what the console
     * set at power-on, except that both engines are told the console has
     * 4 MB (so neither touches the upper half) and that this is a cold boot. */
    for (i = 0; i < 8; i++) {
        params[i] = st->boot_params[i];
    }
    *(volatile unsigned int *)OS_MEM_SIZE = 0x00400000;
    *(volatile unsigned int *)OS_RESET_TYPE = 0;

    /* Everything dirty must reach RAM before the load, or a later write-back
     * would land on top of the new engine. */
    switcher_flush_dcache();

    cart_read(ENGINE_ENTRY & 0x00FFFFFF, cfg->boot_rom, ENGINE_BOOT_SIZE);

    /* Stadium 1 finds its cartridge data through the extent table: a count
     * word and that many triples, stored in ROM in exactly that form.  (The
     * read starts on an 8-byte boundary; the cartridge interface shortens
     * small transfers that do not.) */
    if (cfg == &switcher_config[ENGINE_S1]) {
        volatile unsigned int *count = (volatile unsigned int *)(RESIDENT_S1_EXTENTS | 0x20000000);
        unsigned int n = cb->extent_count;
        if (n != 0 && n <= RESIDENT_S1_EXTENTS_MAX) {
            cart_read(RESIDENT_S1_EXTENTS & 0x00FFFFFF, cb->extent_table_rom, 4 + n * 12);
            if (*count != n) {
                switcher_panic_c(PANIC_BAD_STATE, 3);
            }
        } else {
            *count = 0;
        }
    }

    /* The CPU may still hold the old engine's code and data in its caches. */
    switcher_flush_dcache();
    switcher_flush_icache();

    st->count_boot = switcher_count();
    switcher_jump_to_engine(cfg->entry);
}

/* Replace the running engine with `engine` and start it.  Never returns.
 * The caller sets cb->role first (CB_ROLE_HOST_BOOT or CB_ROLE_MODE_ENTRY).
 * Anything that was parked is dropped. */
void switcher_cold_boot_c(unsigned int engine) {
    volatile ControlBlock *cb = gControlBlock;
    volatile SwitcherState *st = gSwitcherState;
    const EngineConfig *cfg = engine_config(engine);

    if (cfg == 0) {
        engine = ENGINE_S2;
        cfg = engine_config(engine);
        if (cfg == 0) {
            switcher_panic_c(PANIC_BAD_STATE, 1);
        }
        cb->role = CB_ROLE_HOST_BOOT;
    }
    st->parked = ENGINE_NONE;
    cb->target_engine = (u8)engine;
    cb->switch_count++;
    cb->checksum = cb_checksum(cb);
    boot_engine(cfg);
}

/* True when nothing is in flight: no RSP task, no cartridge or controller
 * transfer, and no interrupt from those waiting to be handled. */
static int rcp_idle(void) {
    if ((IO_READ(SP_STATUS) & SP_STATUS_HALT) == 0) {
        return 0;
    }
    if ((IO_READ(SP_DMA_BUSY) & 1) != 0) {
        return 0;
    }
    if ((IO_READ(PI_STATUS) & PI_STATUS_BUSY) != 0) {
        return 0;
    }
    if ((IO_READ(SI_STATUS) & SI_STATUS_BUSY) != 0) {
        return 0;
    }
    if ((IO_READ(MI_INTR) & IO_READ(MI_INTR_MASK)
         & (MI_INTR_SP | MI_INTR_SI | MI_INTR_PI | MI_INTR_DP)) != 0) {
        return 0;
    }
    return 1;
}

static void save_devices(volatile SwitcherState *st) {
    unsigned int i;

    for (i = 0; i < VI_REG_COUNT; i++) {
        st->vi[i] = IO_READ(VI_BASE + 4 * i);
    }
    st->mi_mask = IO_READ(MI_INTR_MASK) & 0x3F;
    st->sp_status = IO_READ(SP_STATUS);
    st->sp_pc = IO_READ(SP_PC);
    st->dpc_status = IO_READ(DPC_STATUS);
    for (i = 0; i < PI_DOM_COUNT; i++) {
        st->pi_dom[i] = IO_READ(PI_DOM1_LAT + 4 * i);
    }
    for (i = 0; i < 16; i++) {
        *(volatile unsigned int *)&st->pif[4 * i] = IO_READ(PIF_RAM + 4 * i);
    }
}

/* Put the controller interface back the way the host left it.  The saved
 * bytes are the host's last command block with the answers filled in.  The
 * error flags the interface put in the length bytes are cleared, and the
 * block is written back with the "new commands" flag so the interface parses
 * it again; the host's next read then gets answers in the layout it expects
 * without having to resend its commands. */
static void restore_controllers(volatile SwitcherState *st) {
    volatile u8 *p = st->pif;
    unsigned int i = 0;
    unsigned int channels = 0;

    while (i < 63 && channels < 6) {
        unsigned int tx = p[i];
        if (tx == 0xFE) {
            break;
        }
        if (tx == 0xFF) {
            i++;
            continue;
        }
        if (tx == 0x00 || tx == 0xFD) {
            i++;
            channels++;
            continue;
        }
        if (i + 1 >= 63) {
            break;
        }
        p[i + 1] &= 0x3F;
        i += 2 + (tx & 0x3F) + (p[i + 1] & 0x3F);
        channels++;
    }
    p[63] = 1;
    switcher_flush_dcache();

    spin_until_clear(SI_STATUS, SI_STATUS_BUSY, 4000000);
    IO_WRITE(SI_DRAM_ADDR, ((unsigned int)p) & 0x00FFFFFF);
    IO_WRITE(SI_PIF_ADDR_WR64B, PIF_RAM_PHYS);
    spin_until_clear(SI_STATUS, SI_STATUS_BUSY, 4000000);
    IO_WRITE(SI_STATUS, 0);
}

static void restore_devices(volatile SwitcherState *st, const EngineConfig *cfg) {
    unsigned int i;
    unsigned int w;

    for (i = 0; i < PI_DOM_COUNT; i++) {
        IO_WRITE(PI_DOM1_LAT + 4 * i, st->pi_dom[i]);
    }

    /* Signal processor: halted, with the signal bits and the "interrupt on
     * break" setting the host last saw. */
    w = SP_SET_HALT | SP_CLR_BROKE | SP_CLR_INTR | SP_CLR_SSTEP;
    w |= (st->sp_status & SP_STATUS_INTR_BREAK) ? SP_SET_INTR_BREAK : SP_CLR_INTR_BREAK;
    for (i = 0; i < 8; i++) {
        unsigned int set = (st->sp_status >> (SP_STATUS_SIG_SHIFT + i)) & 1;
        w |= (SP_CLR_SIG0 << (2 * i)) << set;
    }
    IO_WRITE(SP_STATUS, w);
    IO_WRITE(SP_PC, st->sp_pc);
    IO_WRITE(SP_SEMAPHORE, 0);

    IO_WRITE(DPC_STATUS, ((st->dpc_status & DPC_STATUS_XBUS) ? DPC_SET_XBUS : DPC_CLR_XBUS)
                         | DPC_CLR_FREEZE | DPC_CLR_FLUSH);
    IO_WRITE(MI_MODE, MI_CLR_DP_INTR);

    /* Audio: the rate registers cannot be read back, so they come from the
     * engine's configuration.  Nothing is queued. */
    IO_WRITE(AI_DACRATE, cfg->ai_dacrate);
    IO_WRITE(AI_BITRATE, cfg->ai_bitrate);
    IO_WRITE(AI_CONTROL, 1);
    IO_WRITE(AI_STATUS, 0);

    restore_controllers(st);
    if (cfg->cont_lastcmd != 0) {
        /* Belt and braces: make the host resend its controller commands. */
        *(volatile u8 *)cfg->cont_lastcmd = 0xFE;
    }

    /* Video last, so the picture comes back once everything else is ready.
     * The host's video manager rewrites all of these at its next retrace. */
    for (i = 1; i < VI_REG_COUNT; i++) {
        if (i != 4) {
            IO_WRITE(VI_BASE + 4 * i, st->vi[i]);
        }
    }
    IO_WRITE(VI_CURRENT, 0);              /* acknowledge */
    IO_WRITE(VI_STATUS, st->vi[0]);

    w = 0;
    for (i = 0; i < 6; i++) {
        w |= (1u << (2 * i)) << ((st->mi_mask >> i) & 1);
    }
    IO_WRITE(MI_INTR_MASK, w);
}

/* Park the calling engine and run cb->target_engine as a guest.  Entered
 * through switcher_guest_call_entry on the switcher's stack, with the
 * caller's interrupt state.  Returns (a negative number) only when nothing
 * was parked. */
int switcher_guest_call_c(void) {
    volatile ControlBlock *cb = gControlBlock;
    volatile SwitcherState *st = gSwitcherState;
    const EngineConfig *host;
    const EngineConfig *guest;
    unsigned int sr;
    unsigned int tries;
    unsigned int size;
    unsigned int low;

    if (st->installed != ST_INSTALLED_MAGIC || cb->magic != CB_MAGIC) {
        return SWITCHER_ERR_NO_PAK;
    }
    host = engine_config(cb->host_engine);
    guest = engine_config(cb->target_engine);
    if (host == 0 || guest == 0 || cb->host_engine == cb->target_engine
        || st->parked != ENGINE_NONE) {
        cb->last_error = (PANIC_BAD_STATE << 24) | 2;
        return SWITCHER_ERR_BAD_REQUEST;
    }
    size = park_size(host);
    if (size > PARK_LIMIT - PARK_BASE) {
        return SWITCHER_ERR_NO_FIT;
    }
    st->count_call = switcher_count();
    st->quiet_flags = 0;

    /* Find a quiet point.  The caller has stopped submitting work, so within
     * a few video fields its scheduler has finished every graphics task and
     * only the per-field audio task remains.  Wait three fields with
     * interrupts on, then catch a moment when nothing at all is in flight. */
    wait_ticks(3 * COUNT_PER_FIELD);
    sr = st->sr;
    for (tries = 0; ; tries++) {
        switcher_irq_off();
        if (rcp_idle()) {
            break;
        }
        if (tries >= 20000) {
            st->quiet_flags |= QUIET_FORCED;
            break;
        }
        switcher_set_sr(sr);
        wait_ticks(2000);
    }
    st->quiet_loops = tries;
    if ((IO_READ(DPC_STATUS) & DPC_BUSY_MASK) != 0) {
        spin_until_clear(DPC_STATUS, DPC_BUSY_MASK, 200000);
        if ((IO_READ(DPC_STATUS) & DPC_BUSY_MASK) != 0) {
            st->quiet_flags |= QUIET_DP_IGNORED;
        }
    }

    /* Interrupts are off from here until the guest's own kernel turns them
     * on.  Save the machine. */
    switcher_save_cpu(st);
    save_devices(st);
    IO_WRITE(MI_INTR_MASK, MI_MASK_CLR_ALL);

    low = host->text_start - KSEG0;
    copy_words(PARK_BASE, KSEG0, low);
    copy_words(PARK_BASE + low, host->text_end, host->mem_top - host->text_end);
    st->park_bytes = size;
    st->parked = cb->host_engine;
    if (cb->build_flags & CB_BUILD_DEBUG) {
        st->hash_park = sum_words(PARK_BASE, size);
    }
    switcher_mark_parked();
    if (!drain_audio()) {
        st->quiet_flags |= QUIET_AI_TIMEOUT;
    }

    cb->role = CB_ROLE_GUEST_CALL;
    cb->status = CB_STATUS_REQUESTED;
    cb->switch_count++;
    cb->checksum = cb_checksum(cb);
    boot_engine(guest);
}

/* The guest is done: bring the host back.  Entered with interrupts off on
 * the switcher's stack.  Never returns to the guest. */
void switcher_guest_return_c(void) {
    volatile ControlBlock *cb = gControlBlock;
    volatile SwitcherState *st = gSwitcherState;
    const EngineConfig *host = engine_config(st->parked);
    unsigned int low;
    int result;

    st->count_return = switcher_count();
    if (host == 0) {
        /* Nothing is parked (the guest was started by a plain cold boot, or
         * something went wrong).  The best that can be done is to start the
         * engine named as host from scratch. */
        cb->role = CB_ROLE_HOST_BOOT;
        switcher_cold_boot_c(cb->host_engine);
    }

    quiet_hardware();
    switcher_flush_dcache();              /* nothing of the guest may be written back later */

    low = host->text_start - KSEG0;
    if (cb->build_flags & CB_BUILD_DEBUG) {
        st->hash_resume = sum_words(PARK_BASE, st->park_bytes);
    }
    copy_words(KSEG0, PARK_BASE, low);
    copy_words(host->text_end, PARK_BASE + low, host->mem_top - host->text_end);
    switcher_flush_dcache();
    cart_read(host->text_start & 0x00FFFFFF,
              host->boot_rom + (host->text_start - ENGINE_ENTRY),
              host->text_end - host->text_start);
    switcher_flush_icache();
    /* The two ranges above were written by the CPU and may hold code (the
     * host's fragments in its heap) where the guest ran code of its own. */
    switcher_inval_icache_range(KSEG0, low);
    switcher_inval_icache_range(host->text_end, host->mem_top - host->text_end);

    restore_devices(st, host);
    switcher_flush_dcache();

    st->parked = ENGINE_NONE;
    st->calls++;
    cb->role = CB_ROLE_GUEST_RETURN;
    if (cb->status != CB_STATUS_DONE && cb->status != CB_STATUS_ABORTED) {
        cb->status = CB_STATUS_ERROR;
    }
    cb->checksum = cb_checksum(cb);
    result = (int)cb->status;
    st->count_resume = switcher_count();
    switcher_resume(st, result);
}

/* ---- fatal errors ------------------------------------------------------ */

#define PANIC_FB       0x80300000u        /* 320 x 240, 16 bits per pixel */
#define PANIC_W        320
#define PANIC_H        240

/* Stop with a solid colour on screen: red for an unmapped cartridge read,
 * blue for anything else.  The 32 bits of `arg` are drawn as a row of white
 * (1) and black (0) squares, most significant bit on the left, so a
 * screenshot is enough to read it.  cb->last_error has the same value. */
void switcher_panic_c(unsigned int code, unsigned int arg) {
    volatile ControlBlock *cb = gControlBlock;
    volatile unsigned short *fb = (volatile unsigned short *)PANIC_FB;
    unsigned short colour = (code == PANIC_UNMAPPED_READ) ? 0xF801 : 0x003F;
    unsigned int x, y;

    cb->last_error = (code << 24) | (arg & 0x00FFFFFF);
    cb->reserved = arg;
    cb->status = CB_STATUS_ERROR;
    cb->checksum = cb_checksum(cb);

    IO_WRITE(MI_INTR_MASK, MI_MASK_CLR_ALL);
    for (y = 0; y < PANIC_H; y++) {
        for (x = 0; x < PANIC_W; x++) {
            unsigned short c = colour;
            if (y >= 112 && y < 120 && x >= 32 && x < 288) {
                unsigned int bit = 31 - (x - 32) / 8;
                c = ((x - 32) % 8 == 7) ? colour : ((arg >> bit) & 1) ? 0xFFFF : 0x0001;
            }
            fb[y * PANIC_W + x] = c;
        }
    }
    switcher_flush_dcache();

    /* Plain NTSC 320 x 240 non-interlaced mode. */
    IO_WRITE(VI_ORIGIN, PANIC_FB & 0x00FFFFFF);
    IO_WRITE(VI_WIDTH, PANIC_W);
    IO_WRITE(VI_V_INTR, 0x3FF);
    IO_WRITE(VI_BURST, 0x03E52239);
    IO_WRITE(VI_V_SYNC, 0x20D);
    IO_WRITE(VI_H_SYNC, 0x00000C15);
    IO_WRITE(VI_LEAP, 0x0C150C15);
    IO_WRITE(VI_H_VIDEO, 0x006C02EC);
    IO_WRITE(VI_V_VIDEO, 0x002501FF);
    IO_WRITE(VI_V_BURST, 0x000E0204);
    IO_WRITE(VI_X_SCALE, 0x200);
    IO_WRITE(VI_Y_SCALE, 0x400);
    IO_WRITE(VI_CURRENT, 0);
    IO_WRITE(VI_STATUS, 0x3202);          /* 16-bit colour, resampling only */
    for (;;) {
    }
}
