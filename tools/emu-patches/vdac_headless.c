/* Headless replacement for angrylion-rdp-plus src/output/vdac.c and the
 * mupen64plus screen.c glue. No OpenGL, no window: the last frame produced
 * by the VI emulation is kept in memory and can be fetched by a test harness
 * through harness_get_frame(). Original code written for this project. */
#include "core/n64video.h"
#include "output/vdac.h"
#include "output/screen.h"

#include <stdint.h>
#include <stdbool.h>
#include <stdlib.h>
#include <string.h>

#if defined(_WIN32)
#define HEXPORT __declspec(dllexport)
#else
#define HEXPORT __attribute__((visibility("default")))
#endif

static uint32_t *m_pixels;  /* RGBA8888, row-major, top-down */
static uint32_t m_capacity; /* in pixels */
static uint32_t m_width, m_height, m_height_out;
static uint32_t m_frames; /* number of valid frames written */

int32_t win_width, win_height, win_fullscreen;

void vdac_init(struct n64video_config *config) {
    (void)config;
    m_frames = 0;
}

void vdac_write(struct n64video_frame_buffer *fb) {
    uint32_t need = fb->width * fb->height;
    if (need == 0 || fb->pixels == NULL)
        return;
    if (need > m_capacity) {
        free(m_pixels);
        m_pixels = malloc((size_t)need * 4);
        m_capacity = m_pixels ? need : 0;
        if (!m_pixels)
            return;
    }
    for (uint32_t y = 0; y < fb->height; y++)
        memcpy(m_pixels + (size_t)y * fb->width, fb->pixels + (size_t)y * fb->pitch,
               (size_t)fb->width * 4);
    m_width = fb->width;
    m_height = fb->height;
    m_height_out = fb->height_out;
    m_frames++;
}

void vdac_read(struct n64video_frame_buffer *fb, bool alpha) {
    (void)alpha;
    fb->width = m_width;
    fb->height = fb->height_out = m_height;
    fb->pitch = m_width;
    if (fb->pixels && m_pixels)
        memcpy(fb->pixels, m_pixels, (size_t)m_width * m_height * 4);
}

void vdac_sync(bool valid) {
    (void)valid;
}
void vdac_close(void) {}

void screen_init(struct n64video_config *config) {
    (void)config;
}
void screen_adjust(int32_t wo, int32_t ho, int32_t *w, int32_t *h, int32_t *x, int32_t *y) {
    *w = wo;
    *h = ho;
    *x = 0;
    *y = 0;
}
void screen_update(void) {}
void screen_toggle_fullscreen(void) {}
void screen_close(void) {}

/* Returns a pointer to the last frame (RGBA bytes in memory order), or NULL. */
HEXPORT const uint32_t *harness_get_frame(uint32_t *width, uint32_t *height, uint32_t *height_out,
                                          uint32_t *frames) {
    if (width)
        *width = m_width;
    if (height)
        *height = m_height;
    if (height_out)
        *height_out = m_height_out;
    if (frames)
        *frames = m_frames;
    return m_pixels;
}
