#!/usr/bin/env bash
# Builds `aresh`, a headless ares (Nintendo 64 core only) for tools/ares_e2e.py.
# Usage: tools/build_ares.sh [target-dir]   (default: ./emu-ares, ignored by git)
# Needs: git, cmake >= 3.28, ninja, g++.  No GUI toolkit, no Vulkan driver:
# ares is configured without its desktop UI, and without a Vulkan device the
# RDP draws nothing (tests read RAM only).  Nothing here contains game data.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
DIR="${1:-$HERE/../emu-ares}"
mkdir -p "$DIR" && cd "$DIR"
ARES_REV=99a40a48677075c4b6b120ef69c656fe48fbed98 # 2026-12-02, the commit emulators.md read
[ -d ares ] || git clone -q https://github.com/ares-emulator/ares.git ares
cd ares
git fetch -q --depth 1 origin "$ARES_REV" 2>/dev/null || true
git checkout -q "$ARES_REV" 2>/dev/null || echo "note: using current ares checkout"
# 1. without Vulkan nothing allocates RDRAM's hidden bits, which CPU writes update
git apply --check "$HERE/emu-patches/ares-hidden-ram.patch" 2>/dev/null \
    && git apply "$HERE/emu-patches/ares-hidden-ram.patch" || echo "note: hidden-RAM patch already applied"
# 2. no GUI subprojects (they need GTK/Qt); add the headless front end
sed -i 's/^add_subdirectory(ruby)/#&/; s/^add_subdirectory(hiro)/#&/; s/^add_subdirectory(desktop-ui)/#&/' CMakeLists.txt
grep -q '^add_subdirectory(aresh)' CMakeLists.txt \
    || sed -i 's|^add_subdirectory(mia)|add_subdirectory(mia)\nadd_subdirectory(aresh)|' CMakeLists.txt
mkdir -p aresh && cp "$HERE/aresh/aresh.cpp" "$HERE/aresh/CMakeLists.txt" aresh/
cmake -S . -B build -G Ninja -DARES_CORES=n64 -DCMAKE_BUILD_TYPE=Release -Wno-dev >/dev/null
ninja -C build -j"$(nproc)" aresh
echo "built $DIR/ares/build/aresh/aresh"
