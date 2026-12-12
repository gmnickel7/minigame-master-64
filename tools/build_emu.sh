#!/usr/bin/env bash
# Builds the headless emulator used by tools/harness.py.
# Usage: tools/build_emu.sh [--plugins] [target-dir]   (default: ./emu, ignored by git)
#   --plugins: only (re)build the small harness plugins (input_harness,
#   video_null, audio_capture; PLUGINS="audio_capture" picks some) into an
#   existing emulator dir; needs the core checkout there.
# Needs: git, gcc, g++, make, nasm, pkg-config and the dev packages
#   libsdl2-dev libpng-dev zlib1g-dev libfreetype-dev binutils-dev libiberty-dev
# Nothing here contains or needs game data.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
PLUGINS_ONLY=0
if [ "${1:-}" = "--plugins" ]; then
    PLUGINS_ONLY=1; shift
fi
EMU="${1:-$HERE/../emu}"
mkdir -p "$EMU" && cd "$EMU"
EMU="$(pwd)"

# Install by rename, never by overwriting in place: a running harness maps
# these files, and truncating a mapped library kills it with SIGBUS.
install_lib() { cp -f "$1" "$2.new.$$" && mv -f "$2.new.$$" "$2"; }

# Small plugins written for the harness: source tools/emu-patches/NAME.c ->
# EMU/mupen64plus-SO.so.  Default all three.
plugin_so() { case "$1" in input_harness) echo input-harness ;; video_null) echo video-null ;;
    audio_capture) echo audio-capture ;; *)
        echo "unknown plugin $1" >&2; exit 1
        ;;
esac; }
build_plugins() {
    local T n group
    T="$(mktemp -d)"
    for group in "${@:-input_harness video_null audio_capture}"; do
        for n in $group; do
            gcc -O2 -fPIC -shared -I mupen64plus-core/src/api "$HERE/emu-patches/$n.c" -o "$T/$n.so"
            install_lib "$T/$n.so" "$EMU/mupen64plus-$(plugin_so "$n").so"
            echo "installed $EMU/mupen64plus-$(plugin_so "$n").so"
        done
    done
    rm -rf "$T"
}
if [ "$PLUGINS_ONLY" = 1 ]; then
    [ -d mupen64plus-core/src/api ] || {
        echo "no core checkout in $EMU; run without --plugins first"; exit 1
    }
    # shellcheck disable=SC2086 # PLUGINS is a space-separated list
    build_plugins ${PLUGINS:-}
    exit 0
fi

# Commits this harness was developed against.
CORE_REV=eb40331
clone() { [ -d "$2" ] || git clone -q "https://github.com/$1" "$2"; }
clone mupen64plus/mupen64plus-core mupen64plus-core
clone mupen64plus/mupen64plus-rsp-cxd4 mupen64plus-rsp-cxd4
clone ata4/angrylion-rdp-plus angrylion-rdp-plus

# 1. core, with debugger and the DMA callback patch
(
    cd mupen64plus-core
    git checkout -q "$CORE_REV" 2>/dev/null || echo "note: using current core checkout"
    git apply --check "$HERE/emu-patches/core-dma-callback.patch" 2>/dev/null \
        && git apply "$HERE/emu-patches/core-dma-callback.patch" || echo "note: DMA patch already applied"
    make -C projects/unix -j"$(nproc)" all DEBUGGER=1 OSD=0 VULKAN=0
)

# 2. LLE RSP (the software RDP needs low-level display lists).  The patch makes
#    InitiateRSP's RDRAM-size probe (reads every 2 MB past RDRAM until a fault)
#    stop on SIGBUS as well as SIGSEGV: unpatched, a SIGBUS mapping above the
#    core's 512 MB block killed the harness at start-up (exit 135, harness.md).
(
    cd mupen64plus-rsp-cxd4
    git apply --check "$HERE/emu-patches/cxd4-probe-sigbus.patch" 2>/dev/null \
        && git apply "$HERE/emu-patches/cxd4-probe-sigbus.patch" || echo "note: cxd4 patch already applied"
)
make -C mupen64plus-rsp-cxd4/projects/unix -j"$(nproc)" all APIDIR="$EMU/mupen64plus-core/src/api"

# 3. angrylion RDP with a headless output layer instead of OpenGL
(
    cd angrylion-rdp-plus
    A=src
    O="$EMU/obj-alp"
    mkdir -p "$O"
    sed -e 's/@GIT_BRANCH@/headless/' -e 's/@GIT_TAG@/headless/' \
        -e 's/@GIT_COMMIT_HASH@/0/' -e 's/@GIT_COMMIT_DATE@/0/' \
        $A/core/version.h.in >$A/core/version.h
    CF=(-O3 -fPIC "-I$A" "-I$A/plugin/mupen64plus" -DNDEBUG -msse4.1 -w)
    gcc "${CF[@]}" -c $A/core/n64video.c -o "$O/n64video.o"
    g++ "${CF[@]}" -std=c++14 -c $A/core/parallel.cpp -o "$O/parallel.o"
    gcc "${CF[@]}" -c $A/plugin/mupen64plus/gfx_m64p.c -o "$O/gfx_m64p.o"
    gcc "${CF[@]}" -c $A/plugin/mupen64plus/msg.c -o "$O/msg.o"
    gcc "${CF[@]}" -c "$HERE/emu-patches/vdac_headless.c" -o "$O/vdac_headless.o"
    g++ -shared -o "$EMU/mupen64plus-video-angrylion-headless.so.new" "$O"/*.o -lpthread
    mv -f "$EMU/mupen64plus-video-angrylion-headless.so.new" "$EMU/mupen64plus-video-angrylion-headless.so"
)

# 4. scripted input, null video (fast runs without pictures) and audio capture
build_plugins

install_lib mupen64plus-core/projects/unix/libmupen64plus.so.2.0.0 "$EMU/libmupen64plus.so.2"
rsp=(mupen64plus-rsp-cxd4/projects/unix/mupen64plus-rsp-cxd4*.so)
install_lib "${rsp[0]}" "$EMU/mupen64plus-rsp-cxd4.so"
mkdir -p "$EMU/data" && cp -f mupen64plus-core/data/* "$EMU/data/" 2>/dev/null || true
echo "built into $EMU:"
ls -1 "$EMU"/*.so*
