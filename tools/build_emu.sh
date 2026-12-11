#!/usr/bin/env bash
# Builds the headless emulator used by tools/harness.py.
# Usage: tools/build_emu.sh [target-dir]   (default: ./emu, ignored by git)
# Needs: git, gcc, g++, make, nasm, pkg-config and the dev packages
#   libsdl2-dev libpng-dev zlib1g-dev libfreetype-dev binutils-dev libiberty-dev
# Nothing here contains or needs game data.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
EMU="${1:-$HERE/../emu}"
mkdir -p "$EMU" && cd "$EMU"
EMU="$(pwd)"

# Commits this harness was developed against.
CORE_REV=eb40331
clone() { [ -d "$2" ] || git clone -q "https://github.com/$1" "$2"; }
clone mupen64plus/mupen64plus-core mupen64plus-core
clone mupen64plus/mupen64plus-rsp-cxd4 mupen64plus-rsp-cxd4
clone ata4/angrylion-rdp-plus angrylion-rdp-plus

# 1. core, with debugger and the DMA callback patch
( cd mupen64plus-core
  git checkout -q "$CORE_REV" 2>/dev/null || echo "note: using current core checkout"
  git apply --check "$HERE/emu-patches/core-dma-callback.patch" 2>/dev/null \
    && git apply "$HERE/emu-patches/core-dma-callback.patch" || echo "note: DMA patch already applied"
  make -C projects/unix -j"$(nproc)" all DEBUGGER=1 OSD=0 VULKAN=0 )

# 2. LLE RSP (the software RDP needs low-level display lists)
make -C mupen64plus-rsp-cxd4/projects/unix -j"$(nproc)" all

# 3. angrylion RDP with a headless output layer instead of OpenGL
( cd angrylion-rdp-plus
  A=src; O="$EMU/obj-alp"; mkdir -p "$O"
  sed -e 's/@GIT_BRANCH@/headless/' -e 's/@GIT_TAG@/headless/' \
      -e 's/@GIT_COMMIT_HASH@/0/' -e 's/@GIT_COMMIT_DATE@/0/' \
      $A/core/version.h.in > $A/core/version.h
  CF="-O3 -fPIC -I$A -I$A/plugin/mupen64plus -DNDEBUG -msse4.1 -w"
  gcc $CF -c $A/core/n64video.c -o "$O/n64video.o"
  g++ $CF -std=c++14 -c $A/core/parallel.cpp -o "$O/parallel.o"
  gcc $CF -c $A/plugin/mupen64plus/gfx_m64p.c -o "$O/gfx_m64p.o"
  gcc $CF -c $A/plugin/mupen64plus/msg.c -o "$O/msg.o"
  gcc $CF -c "$HERE/emu-patches/vdac_headless.c" -o "$O/vdac_headless.o"
  g++ -shared -o "$EMU/mupen64plus-video-angrylion-headless.so" "$O"/*.o -lpthread )

# 4. scripted input plugin
gcc -O2 -fPIC -shared -I mupen64plus-core/src/api \
    "$HERE/emu-patches/input_harness.c" -o "$EMU/mupen64plus-input-harness.so"

# 5. null video plugin for fast runs without pictures
gcc -O2 -fPIC -shared -I mupen64plus-core/src/api \
    "$HERE/emu-patches/video_null.c" -o "$EMU/mupen64plus-video-null.so"

cp -f mupen64plus-core/projects/unix/libmupen64plus.so.2.0.0 "$EMU/libmupen64plus.so.2"
cp -f mupen64plus-rsp-cxd4/projects/unix/mupen64plus-rsp-cxd4*.so "$EMU/mupen64plus-rsp-cxd4.so"
mkdir -p "$EMU/data" && cp -f mupen64plus-core/data/* "$EMU/data/" 2>/dev/null || true
echo "built into $EMU:"; ls -1 "$EMU"/*.so*
