/* Null video plugin for fast automated runs: draws nothing, but completes
 * every RDP command list immediately and raises the DP interrupt so games
 * that wait for the RDP keep running. Original code written for this project. */
#include <stdint.h>
#include <stddef.h>

#define M64P_PLUGIN_PROTOTYPES 1
#include "m64p_types.h"
#include "m64p_plugin.h"

static GFX_INFO gfx;

EXPORT m64p_error CALL PluginStartup(m64p_dynlib_handle h, void *ctx,
                                     void (*dbg)(void *, int, const char *)) {
    (void)h;
    (void)ctx;
    (void)dbg;
    return M64ERR_SUCCESS;
}
EXPORT m64p_error CALL PluginShutdown(void) {
    return M64ERR_SUCCESS;
}
EXPORT m64p_error CALL PluginGetVersion(m64p_plugin_type *type, int *version, int *api,
                                        const char **name, int *caps) {
    if (type)
        *type = M64PLUGIN_GFX;
    if (version)
        *version = 0x010000;
    if (api)
        *api = 0x020200;
    if (name)
        *name = "Harness null video";
    if (caps)
        *caps = 0;
    return M64ERR_SUCCESS;
}
EXPORT int CALL InitiateGFX(GFX_INFO info) {
    gfx = info;
    return 1;
}
EXPORT void CALL ProcessRDPList(void) {
    *gfx.DPC_CURRENT_REG = *gfx.DPC_END_REG;
    *gfx.DPC_STATUS_REG &= ~0x0C0u; /* not busy */
    *gfx.MI_INTR_REG |= 0x20;       /* MI_INTR_DP */
    gfx.CheckInterrupts();
}
EXPORT void CALL ProcessDList(void) {}
EXPORT int CALL RomOpen(void) {
    return 1;
}
EXPORT void CALL RomClosed(void) {}
EXPORT void CALL ChangeWindow(void) {}
EXPORT void CALL MoveScreen(int x, int y) {
    (void)x;
    (void)y;
}
EXPORT void CALL ShowCFB(void) {}
EXPORT void CALL UpdateScreen(void) {}
EXPORT void CALL ViStatusChanged(void) {}
EXPORT void CALL ViWidthChanged(void) {}
EXPORT void CALL ReadScreen2(void *dest, int *w, int *h, int front) {
    (void)dest;
    (void)front;
    if (w)
        *w = 0;
    if (h)
        *h = 0;
}
EXPORT void CALL SetRenderingCallback(void (*cb)(int)) {
    (void)cb;
}
EXPORT void CALL ResizeVideoOutput(int w, int h) {
    (void)w;
    (void)h;
}
EXPORT void CALL FBRead(unsigned int addr) {
    (void)addr;
}
EXPORT void CALL FBWrite(unsigned int addr, unsigned int size) {
    (void)addr;
    (void)size;
}
EXPORT void CALL FBGetFrameBufferInfo(void *p) {
    (void)p;
}
