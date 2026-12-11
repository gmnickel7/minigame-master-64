/*
 * Engine switcher: cold-boot path.
 *
 * Runs from Expansion Pak memory (0x807F0000), which neither game uses.
 * switcher_cold_boot() replaces whatever engine is in the low 4 MB with the
 * other one, the same way the console's boot code would have loaded it from
 * a cartridge, and starts it.
 *
 * Original code for this project.  No libultra: hardware registers are used
 * directly because the engine that owns libultra is being thrown away.
 */
#include "control_block.h"
#include "n64hw.h"

void switcher_flush_dcache(void);
void switcher_flush_icache(void);
void switcher_jump_to_engine(void) __attribute__((noreturn));
extern const ControlBlock switcher_template_cb;

static void spin_until_clear(unsigned int reg, unsigned int mask, unsigned int tries) {
    while ((IO_READ(reg) & mask) != 0 && tries != 0) {
        tries--;
    }
}

/* Bring every device that can raise an interrupt or touch RAM to rest. */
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

    /* Audio: stop the DAC from pulling samples, acknowledge its interrupt. */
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

/* Called once by the host right after it copies the switcher into RAM. */
void switcher_init(void) {
    volatile ControlBlock *cb = gControlBlock;
    const unsigned char *src = (const unsigned char *)&switcher_template_cb;
    volatile unsigned char *dst = (volatile unsigned char *)cb;
    unsigned int i;

    if (cb->magic == CB_MAGIC && cb->version == CB_VERSION) {
        return;   /* already set up; keep any request that is in flight */
    }
    for (i = 0; i < sizeof(ControlBlock); i++) {
        dst[i] = src[i];
    }
    cb->real_mem_size = *(volatile unsigned int *)OS_MEM_SIZE;
    cb->status = CB_STATUS_IDLE;
    cb->checksum = cb_checksum(cb);
}

/* Replace the running engine with `engine` and start it.  Never returns.
 * Entered through switcher_cold_boot_entry with interrupts off and on the
 * switcher's own stack. */
void switcher_cold_boot(unsigned int engine) {
    volatile ControlBlock *cb = gControlBlock;
    unsigned int rom;

    if (engine == ENGINE_NONE || engine >= ENGINE_COUNT) {
        engine = ENGINE_S2;
    }
    rom = cb->boot_rom[engine];
    if (cb->magic != CB_MAGIC || rom == 0) {
        /* No usable control block: fall back to the base game's own boot
         * segment, which is always at its original place. */
        engine = ENGINE_S2;
        rom = ENGINE_BOOT_ROM;
    }
    cb->switch_count++;

    quiet_hardware();

    /* Boot parameters libultra reads during osInitialize.  Both engines are
     * told the console has 4 MB so neither ever touches the upper half. */
    *(volatile unsigned int *)OS_MEM_SIZE = 0x00400000;
    *(volatile unsigned int *)OS_RESET_TYPE = 0;      /* behave as a cold boot */
    *(volatile unsigned int *)OS_TV_TYPE = 1;         /* NTSC */
    *(volatile unsigned int *)OS_ROM_BASE = 0xB0000000;

    /* Everything dirty must reach RAM before the load, or a later write-back
     * would land on top of the new engine. */
    switcher_flush_dcache();

    cart_read(ENGINE_ENTRY & 0x00FFFFFF, rom, ENGINE_BOOT_SIZE);

    /* The CPU may still hold the old engine's code and data in its caches. */
    switcher_flush_dcache();
    switcher_flush_icache();

    switcher_jump_to_engine();
}
