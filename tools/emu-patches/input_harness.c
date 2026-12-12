/* Minimal mupen64plus input plugin for automated tests. Four controllers are
 * always plugged in; their state is whatever the harness last stored with
 * harness_set_keys(). Original code written for this project. */
#include <stdint.h>
#include <string.h>

#define M64P_PLUGIN_PROTOTYPES 1
#include "m64p_types.h"
#include "m64p_plugin.h"

static BUTTONS l_keys[4];
static int l_present[4] = {1, 1, 1, 1};
static int l_pak[4] = {PLUGIN_NONE, PLUGIN_NONE, PLUGIN_NONE, PLUGIN_NONE};
static CONTROL *l_controls;
static volatile uint32_t l_polls;

/* value: buttons in the low 16 bits as the core stores them, X in bits 16-23,
 * Y in bits 24-31 (same packing as BUTTONS.Value). */
EXPORT void CALL harness_set_keys(int port, uint32_t value) {
    if (port >= 0 && port < 4)
        l_keys[port].Value = value;
}
EXPORT void CALL harness_set_present(int port, int present, int pak) {
    if (port < 0 || port > 3)
        return;
    l_present[port] = present;
    l_pak[port] = pak;
    if (l_controls) {
        l_controls[port].Present = present;
        l_controls[port].Plugin = pak;
    }
}
EXPORT uint32_t CALL harness_poll_count(void) {
    return l_polls;
}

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
        *type = M64PLUGIN_INPUT;
    if (version)
        *version = 0x010000;
    if (api)
        *api = 0x020100;
    if (name)
        *name = "Harness input";
    if (caps)
        *caps = 0;
    return M64ERR_SUCCESS;
}
EXPORT void CALL InitiateControllers(CONTROL_INFO info) {
    l_controls = info.Controls;
    for (int i = 0; i < 4; i++) {
        info.Controls[i].Present = l_present[i];
        info.Controls[i].RawData = 0;
        info.Controls[i].Plugin = l_pak[i];
    }
}
EXPORT void CALL GetKeys(int port, BUTTONS *keys) {
    l_polls++;
    if (port >= 0 && port < 4)
        *keys = l_keys[port];
}
EXPORT void CALL ControllerCommand(int port, unsigned char *cmd) {
    (void)port;
    (void)cmd;
}
EXPORT void CALL ReadController(int port, unsigned char *cmd) {
    (void)port;
    (void)cmd;
}
EXPORT int CALL RomOpen(void) {
    return 1;
}
EXPORT void CALL RomClosed(void) {}
EXPORT void CALL SDL_KeyDown(int mod, int sym) {
    (void)mod;
    (void)sym;
}
EXPORT void CALL SDL_KeyUp(int mod, int sym) {
    (void)mod;
    (void)sym;
}
