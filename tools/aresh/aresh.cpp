// aresh: headless ares (Nintendo 64 core only) driven by a line protocol on
// stdin, for this project's emulator tests.  Written for this project; it only
// calls ares' public core API and reads RDRAM.  No game data is contained.
//
//   run N            run N frames                      -> "ok FRAME"
//   keys P HEX       held buttons of port P (harness bit layout, stick in bits 16..31)
//   read ADDR LEN    RDRAM bytes (hex, big-endian)     -> "ok HEX"
//   write ADDR HEX   RDRAM bytes
//   pc               CPU program counter               -> "ok HEX"
//   shot PATH        last VI frame as PPM              -> "ok W H"
//   reset            soft reset (the console's RESET button)
//   quit
#include <ares/ares.hpp>
#include <n64/n64.hpp>
#include <mia/mia.hpp>
#include <iostream>
#include <map>
#include <cstdio>

using namespace ares::Nintendo64;

struct Headless : ares::Platform {
    ares::Node::System root;
    std::shared_ptr<mia::Pak> game, sys;
    std::vector<u32> frame;
    u32 fw = 0, fh = 0;
    u64 frames = 0;
    u32 keys[4] = {0, 0, 0, 0};
    std::map<void *, std::pair<int, u32>> buttons; // node -> (port, bit or axis id)

    auto attach(ares::Node::Object node) -> void override {}
    auto pak(ares::Node::Object node) -> std::shared_ptr<vfs::directory> override {
        if (node->name() == "Nintendo 64")
            return sys->pak;
        if (node->name() == "Nintendo 64 Cartridge")
            return game->pak;
        return {};
    }
    auto event(ares::Event e) -> void override {}
    auto video(ares::Node::Video::Screen, const u32 *data, u32 pitch, u32 width, u32 height)
        -> void override {
        fw = width;
        fh = height;
        frame.resize(width * height);
        for (u32 y = 0; y < height; y++)
            memcpy(&frame[y * width], (const u8 *)data + y * pitch, width * 4);
    }
    auto input(ares::Node::Input::Input node) -> void override {
        auto it = buttons.find(node.get());
        if (it == buttons.end())
            return;
        auto [port, bit] = it->second;
        u32 k = keys[port];
        if (bit == 0x10000) { // X axis
            if (auto a = node->cast<ares::Node::Input::Axis>())
                a->setValue((s8)(k >> 16 & 0xFF) * 32767 / 80);
        } else if (bit == 0x20000) {
            if (auto a = node->cast<ares::Node::Input::Axis>())
                a->setValue(-((s8)(k >> 24 & 0xFF)) * 32767 / 80);
        } else if (auto b = node->cast<ares::Node::Input::Button>()) {
            b->setValue((k & bit) != 0);
        }
    }
};

static Headless H;

int main(int argc, char **argv) {
    if (argc < 2) {
        fprintf(stderr, "usage: aresh ROM [--interpreter] [--no-expansion]\n");
        return 2;
    }
    bool recompiler = true, expansion = true;
    for (int i = 2; i < argc; i++) {
        if (!strcmp(argv[i], "--interpreter"))
            recompiler = false;
        if (!strcmp(argv[i], "--no-expansion"))
            expansion = false;
    }
    ares::platform = &H;
    mia::setHomeLocation([]() -> string { return "/tmp/aresh-home/"; });
    mia::setSaveLocation([]() -> string { return "/tmp/aresh-save/"; });
    H.game = mia::Medium::create("Nintendo 64");
    if (H.game->load(argv[1]) != successful) {
        printf("err load rom\n");
        return 1;
    }
    H.sys = mia::System::create("Nintendo 64");
    if (H.sys->load() != successful) {
        printf("err load system\n");
        return 1;
    }
    option("Enable GPU acceleration", "false");
    option("Recompiler", recompiler ? "true" : "false");
    option("Expansion Pak", expansion ? "true" : "false");
    option("Homebrew Mode", "false");
    option("Deterministic Entropy", "true");
    string region = H.game->pak->attribute("region");
    if (!region)
        region = "NTSC";
    if (!load(H.root, {"[Nintendo] Nintendo 64 (", region == "PAL" ? "PAL" : "NTSC", ")"})) {
        printf("err load system node\n");
        return 1;
    }
    if (auto port = H.root->find<ares::Node::Port>("Cartridge Slot")) {
        port->allocate();
        port->connect();
    }
    const char *names[] = {"Right", "Left",    "Down",   "Up",     "Start", "Z", "B",
                           "A",     "C-Right", "C-Left", "C-Down", "C-Up",  "R", "L"};
    for (int id = 0; id < 4; id++) {
        if (auto port = H.root->find<ares::Node::Port>({"Controller Port ", 1 + id})) {
            auto per = port->allocate("Gamepad");
            port->connect();
            for (int b = 0; b < 14; b++)
                if (auto n = per->find<ares::Node::Input::Button>(names[b]))
                    H.buttons[n.get()] = {id, 1u << b};
            if (auto n = per->find<ares::Node::Input::Axis>("X-Axis"))
                H.buttons[n.get()] = {id, 0x10000};
            if (auto n = per->find<ares::Node::Input::Axis>("Y-Axis"))
                H.buttons[n.get()] = {id, 0x20000};
        }
    }
    // Without Vulkan (parallel-RDP) nothing allocates the RDRAM "hidden" (9th)
    // bits, which the CPU's RDRAM writes still update: give them a buffer.
    static std::vector<u8> hidden(8 << 20);
    if (!rdram.hidden.data)
        rdram.hidden.data = hidden.data();
    H.root->power();
    printf("ok ready %s\n", (const char *)H.game->pak->attribute("title"));
    fflush(stdout);
    std::string line;
    while (std::getline(std::cin, line)) {
        char cmd[32] = {0};
        char arg[1024] = {0};
        unsigned long a = 0, b = 0;
        sscanf(line.c_str(), "%31s", cmd);
        if (!strcmp(cmd, "run")) {
            sscanf(line.c_str(), "%*s %lu", &a);
            for (unsigned long i = 0; i < a; i++) {
                H.root->run();
                H.frames++;
            }
            printf("ok %llu\n", (unsigned long long)H.frames);
        } else if (!strcmp(cmd, "keys")) {
            sscanf(line.c_str(), "%*s %lu %lx", &a, &b);
            if (a < 4)
                H.keys[a] = (u32)b;
            printf("ok\n");
        } else if (!strcmp(cmd, "read")) {
            sscanf(line.c_str(), "%*s %lx %lx", &a, &b);
            std::string out;
            char hx[4];
            for (unsigned long i = 0; i < b; i++) {
                u32 addr = (u32)((a + i) & 0x7FFFFF);
                u8 v =
                    static_cast<ares::Nintendo64::Memory::Writable &>(rdram.ram).read<Byte>(addr);
                snprintf(hx, sizeof hx, "%02x", v);
                out += hx;
            }
            printf("ok %s\n", out.c_str());
        } else if (!strcmp(cmd, "write")) {
            sscanf(line.c_str(), "%*s %lx %1000s", &a, arg);
            for (size_t i = 0; arg[2 * i] && arg[2 * i + 1]; i++) {
                unsigned v;
                sscanf(arg + 2 * i, "%2x", &v);
                static_cast<ares::Nintendo64::Memory::Writable &>(rdram.ram).write<Byte>(
                    (u32)((a + i) & 0x7FFFFF), (u8)v);
            }
            printf("ok\n");
        } else if (!strcmp(cmd, "pc")) {
            printf("ok %08x\n", (u32)cpu.ipu.pc);
        } else if (!strcmp(cmd, "shot")) {
            sscanf(line.c_str(), "%*s %1000s", arg);
            FILE *f = fopen(arg, "wb");
            if (f) {
                fprintf(f, "P6\n%u %u\n255\n", H.fw, H.fh);
                for (u32 p : H.frame) {
                    u8 c[3] = {(u8)(p >> 16), (u8)(p >> 8), (u8)p};
                    fwrite(c, 1, 3, f);
                }
                fclose(f);
            }
            printf("ok %u %u\n", H.fw, H.fh);
        } else if (!strcmp(cmd, "reset")) {
            H.root->power(true);
            printf("ok\n");
        } else if (!strcmp(cmd, "quit")) {
            printf("ok\n");
            fflush(stdout);
            break;
        } else {
            printf("err %s\n", cmd);
        }
        fflush(stdout);
    }
    H.root->unload();
    return 0;
}
