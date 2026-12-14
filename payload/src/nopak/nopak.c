/*
 * "Expansion Pak required" screen.  Original code for this project.
 *
 * Draws three lines of text with a 5x7 font of our own (doubled to 10x14)
 * into a 320x240 16-bit picture and shows it with a plain NTSC video mode.
 * It never returns: the game cannot run without the Expansion Pak, because
 * the switcher, both engine payloads and the parked engine image all live
 * in the upper 4 MB.
 */
#include "control_block.h"
#include "n64hw.h"

#define FB     0xA0300000u /* uncached view of 0x80300000 */
#define W      320
#define H      240
#define BG     0x0010u /* dark blue */
#define FG     0xFFFFu
#define SHADOW 0x0001u

/* 5x7 glyphs, one byte per row, bit 4 = leftmost column. */
static const unsigned char glyph[26][7] = {
    ['A' - 'A'] = {0x0E, 0x11, 0x11, 0x1F, 0x11, 0x11, 0x11},
    ['D' - 'A'] = {0x1E, 0x11, 0x11, 0x11, 0x11, 0x11, 0x1E},
    ['E' - 'A'] = {0x1F, 0x10, 0x10, 0x1E, 0x10, 0x10, 0x1F},
    ['F' - 'A'] = {0x1F, 0x10, 0x10, 0x1E, 0x10, 0x10, 0x10},
    ['H' - 'A'] = {0x11, 0x11, 0x11, 0x1F, 0x11, 0x11, 0x11},
    ['I' - 'A'] = {0x0E, 0x04, 0x04, 0x04, 0x04, 0x04, 0x0E},
    ['K' - 'A'] = {0x11, 0x12, 0x14, 0x18, 0x14, 0x12, 0x11},
    ['N' - 'A'] = {0x11, 0x19, 0x15, 0x13, 0x11, 0x11, 0x11},
    ['O' - 'A'] = {0x0E, 0x11, 0x11, 0x11, 0x11, 0x11, 0x0E},
    ['P' - 'A'] = {0x1E, 0x11, 0x11, 0x1E, 0x10, 0x10, 0x10},
    ['Q' - 'A'] = {0x0E, 0x11, 0x11, 0x11, 0x15, 0x12, 0x0D},
    ['R' - 'A'] = {0x1E, 0x11, 0x11, 0x1E, 0x14, 0x12, 0x11},
    ['S' - 'A'] = {0x0F, 0x10, 0x10, 0x0E, 0x01, 0x01, 0x1E},
    ['T' - 'A'] = {0x1F, 0x04, 0x04, 0x04, 0x04, 0x04, 0x04},
    ['U' - 'A'] = {0x11, 0x11, 0x11, 0x11, 0x11, 0x11, 0x0E},
    ['W' - 'A'] = {0x11, 0x11, 0x11, 0x15, 0x15, 0x15, 0x0A},
    ['X' - 'A'] = {0x11, 0x11, 0x0A, 0x04, 0x0A, 0x11, 0x11},
};

static const char *const lines[] = {
    "EXPANSION PAK REQUIRED",
    "",
    "TURN THE POWER OFF AND",
    "INSERT AN EXPANSION PAK",
};

static void put(unsigned int x, unsigned int y, unsigned short c) {
    if (x < W && y < H) {
        ((volatile unsigned short *)FB)[y * W + x] = c;
    }
}

static void draw_char(unsigned int x0, unsigned int y0, char ch, unsigned short c) {
    unsigned int row, col;

    if (ch < 'A' || ch > 'Z') {
        return;
    }
    for (row = 0; row < 7; row++) {
        for (col = 0; col < 5; col++) {
            if (glyph[ch - 'A'][row] & (0x10 >> col)) {
                unsigned int x = x0 + col * 2, y = y0 + row * 2;
                put(x, y, c);
                put(x + 1, y, c);
                put(x, y + 1, c);
                put(x + 1, y + 1, c);
            }
        }
    }
}

/* A RESET keeps RAM, and the boot code does not measure memory again on a
 * RESET: the installer reads the size the last engine was told.  While an
 * engine boots, the switcher reports 4 MB (switcher.c, boot_engine) until the
 * payload puts the real size back, so a RESET in that half second lands here
 * on a console that has the Expansion Pak.  The control block in the upper
 * 4 MB tells the two apart: it survives a RESET, and it cannot be there
 * without the Pak (reading where no memory is installed is harmless;
 * libultra's osGetMemSize probes that way).  osResetType is no help: the boot
 * code leaves 0x80000300.. alone on a RESET, and the switcher wrote 0 there.
 * Put the real size back, through the cache (the installer's load left the
 * old value there) and out to RAM, and start the game's boot again: the
 * installer then takes its 8 MB path. */
static void recover_after_reset(void) {
    volatile unsigned int *mem_size = (volatile unsigned int *)OS_MEM_SIZE;

    if (*(volatile unsigned int *)(CONTROL_BLOCK_ADDR | 0x20000000) != CB_MAGIC) {
        return;
    }
    *mem_size = 0x00800000;
    __asm__ volatile("cache 0x15, 0(%0)" : : "r"(mem_size) : "memory"); /* Hit_WB_Inv_D */
    ((void (*)(void))0x80000400)(); /* Stadium 2's entry stub; does not return */
}

void nopak_main(void) __attribute__((noreturn));
void nopak_main(void) {
    unsigned int i, n, y;

    recover_after_reset();
    IO_WRITE(MI_INTR_MASK, MI_MASK_CLR_ALL);
    for (i = 0; i < W * H; i++) {
        ((volatile unsigned short *)FB)[i] = BG;
    }
    for (i = 0, y = 76; i < sizeof(lines) / sizeof(lines[0]); i++, y += 24) {
        const char *s = lines[i];
        unsigned int x;

        for (n = 0; s[n] != 0; n++) {
        }
        x = (W - n * 12 + 2) / 2;
        for (n = 0; s[n] != 0; n++, x += 12) {
            draw_char(x + 1, y + 1, s[n], SHADOW);
            draw_char(x, y, s[n], i == 0 ? 0xFFC1u : FG); /* first line yellow */
        }
    }

    /* Plain NTSC 320 x 240 non-interlaced mode.  The vertical interrupt line
     * is a normal one (2) although nothing listens (the MI mask is clear):
     * mupen64plus schedules no vertical retrace at all while V_INTR is past
     * V_SYNC, which freezes its video output and frame counting. */
    IO_WRITE(VI_ORIGIN, FB & 0x00FFFFFF);
    IO_WRITE(VI_WIDTH, W);
    IO_WRITE(VI_BURST, 0x03E52239);
    IO_WRITE(VI_V_SYNC, 0x20D);
    IO_WRITE(VI_V_INTR, 2);
    IO_WRITE(VI_H_SYNC, 0x00000C15);
    IO_WRITE(VI_LEAP, 0x0C150C15);
    IO_WRITE(VI_H_VIDEO, 0x006C02EC);
    IO_WRITE(VI_V_VIDEO, 0x002501FF);
    IO_WRITE(VI_V_BURST, 0x000E0204);
    IO_WRITE(VI_X_SCALE, 0x200);
    IO_WRITE(VI_Y_SCALE, 0x400);
    IO_WRITE(VI_CURRENT, 0);
    IO_WRITE(VI_STATUS, 0x3202);
    for (;;) {
    }
}
