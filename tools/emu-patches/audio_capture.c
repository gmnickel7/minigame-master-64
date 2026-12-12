/* Audio capture plugin for the headless harness (tools/harness.py).
 *
 * The core calls AiLenChanged() each time the audio interface has played a
 * piece of an AI DMA buffer (backends/plugins_compat/audio_plugin_compat.c:
 * AI_DRAM_ADDR_REG / AI_LEN_REG point at the samples just consumed).  This
 * plugin copies those samples (16-bit stereo, big-endian in RDRAM) to a raw
 * PCM file and keeps running totals that the harness reads once per video
 * frame: samples written, sum of squares and peak since the last read.  The
 * harness turns the raw file into a WAV and the totals into a per-frame RMS
 * log.  Nothing is played; the emulation is the same as with the core's dummy
 * audio (AI timing is the core's, not the plugin's).
 *
 * Original code written for this project.  No game data. */
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#define M64P_PLUGIN_PROTOTYPES 1
#include "m64p_types.h"
#include "m64p_plugin.h"

#define NTSC_VI_CLOCK 48681812u
#define PAL_VI_CLOCK  49656530u
#define MPAL_VI_CLOCK 48628316u

static AUDIO_INFO ai;
static FILE *out;
static uint64_t total_frames; /* stereo sample frames since open  */
static double win_sumsq;      /* since the last harness_audio_window() */
static uint32_t win_frames;
static int32_t win_peak;
static uint32_t frequency = 32000;
static uint32_t rate_changes;
static uint32_t dacrate_last;
static int system_type;

EXPORT m64p_error CALL PluginStartup(m64p_dynlib_handle h, void *ctx,
                                     void (*dbg)(void *, int, const char *)) {
    (void)h;
    (void)ctx;
    (void)dbg;
    return M64ERR_SUCCESS;
}

EXPORT m64p_error CALL PluginShutdown(void) {
    if (out) {
        fclose(out);
        out = NULL;
    }
    return M64ERR_SUCCESS;
}

EXPORT m64p_error CALL PluginGetVersion(m64p_plugin_type *type, int *version, int *api,
                                        const char **name, int *caps) {
    if (type)
        *type = M64PLUGIN_AUDIO;
    if (version)
        *version = 0x010000;
    if (api)
        *api = 0x020000;
    if (name)
        *name = "Harness audio capture";
    if (caps)
        *caps = 0;
    return M64ERR_SUCCESS;
}

EXPORT int CALL InitiateAudio(AUDIO_INFO info) {
    ai = info;
    return 1;
}
EXPORT int CALL RomOpen(void) {
    return 1;
}
EXPORT void CALL RomClosed(void) {
    if (out)
        fflush(out);
}

EXPORT void CALL AiDacrateChanged(int SystemType) {
    uint32_t clock = SystemType == SYSTEM_PAL    ? PAL_VI_CLOCK
                     : SystemType == SYSTEM_MPAL ? MPAL_VI_CLOCK
                                                 : NTSC_VI_CLOCK;
    system_type = SystemType;
    dacrate_last = *ai.AI_DACRATE_REG;
    frequency = clock / (dacrate_last + 1);
    rate_changes++;
}

EXPORT void CALL AiLenChanged(void) {
    uint32_t addr = *ai.AI_DRAM_ADDR_REG & 0xFFFFFF;
    uint32_t len = *ai.AI_LEN_REG & 0x3FFF8;
    uint32_t i;

    if (len == 0) {
        return;
    }
    for (i = 0; i < len; i += 4) {
        /* RDRAM is kept as host-order 32-bit words: the high half is the
         * left sample (first in N64 byte order), the low half the right. */
        uint32_t w = *(const uint32_t *)(ai.RDRAM + ((addr + i) & 0x7FFFFC));
        int16_t l = (int16_t)(w >> 16), r = (int16_t)(w & 0xFFFF);
        int32_t al = l < 0 ? -l : l, ar = r < 0 ? -r : r;
        win_sumsq += (double)l * l + (double)r * r;
        if (al > win_peak)
            win_peak = al;
        if (ar > win_peak)
            win_peak = ar;
        if (out) {
            uint8_t b[4] = {(uint8_t)l, (uint8_t)((uint16_t)l >> 8), (uint8_t)r,
                            (uint8_t)((uint16_t)r >> 8)};
            fwrite(b, 1, 4, out);
        }
    }
    win_frames += len / 4;
    total_frames += len / 4;
}

EXPORT void CALL ProcessAList(void) {}
EXPORT void CALL SetSpeedFactor(int percent) {
    (void)percent;
}
EXPORT void CALL VolumeUp(void) {}
EXPORT void CALL VolumeDown(void) {}
EXPORT int CALL VolumeGetLevel(void) {
    return 100;
}
EXPORT void CALL VolumeSetLevel(int level) {
    (void)level;
}
EXPORT void CALL VolumeMute(void) {}
EXPORT const char *CALL VolumeGetString(void) {
    return "100%";
}

/* ---- harness side ------------------------------------------------------ */

/* Raw little-endian 16-bit stereo PCM goes to `path` (NULL: stop writing). */
EXPORT int CALL harness_audio_open(const char *path) {
    if (out) {
        fclose(out);
        out = NULL;
    }
    if (path && *path) {
        out = fopen(path, "wb");
        if (!out)
            return -1;
    }
    return 0;
}

EXPORT void CALL harness_audio_flush(void) {
    if (out)
        fflush(out);
}

/* Totals since the previous call: sample frames, sum of squares over both
 * channels, peak absolute sample.  Returns the running frame total. */
EXPORT uint64_t CALL harness_audio_window(uint32_t *frames, double *sumsq, int32_t *peak) {
    if (frames)
        *frames = win_frames;
    if (sumsq)
        *sumsq = win_sumsq;
    if (peak)
        *peak = win_peak;
    win_frames = 0;
    win_sumsq = 0;
    win_peak = 0;
    return total_frames;
}

EXPORT uint32_t CALL harness_audio_frequency(uint32_t *changes, uint32_t *dacrate) {
    if (changes)
        *changes = rate_changes;
    if (dacrate)
        *dacrate = dacrate_last;
    return frequency;
}
