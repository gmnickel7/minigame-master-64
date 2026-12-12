// Minigame Master 64: capture script for Project64 3.0.x (Debugger > Scripts).
//
// Runs in the background while you play. It keeps a ring of the last 600
// frames of game state. When something goes wrong, type  dump()  in the
// Scripts window's input line and press Enter: it writes everything to
// OUT_DIR (8 MB of RAM, CPU registers, a burst of program-counter samples and
// the frame log). Nothing is sent anywhere; the files stay on this computer.
//
// Set OUT_DIR below if your folder is different.

var OUT_DIR = "C:/Users/garre/Claude/MinigameMaster64/captures";

var RING = 600;
var ring = [];
var frame = 0;
var marks = [];

function hex(v) { return ("00000000" + ((v >>> 0).toString(16))).slice(-8); }
function r32(a) { try { return mem.u32[a] >>> 0; } catch (e) { return 0xDEADBEEF; } }
function r8(a)  { try { return mem.u8[a]; } catch (e) { return 0xEE; } }

// Stadium 2 / switcher addresses (docs/findings/stadium2.md, switcher.md).
var S2_STATE = 0x8009DE94, S1_STATE = 0x80075668, CTX = 0x801291E0;
var CB = 0x807FE000, MODTAB = 0x800CC630;

function menuCursor() {
    var base = r32(MODTAB + 0x6E * 8);              // loaded address of menu module 0x87E
    if (base < 0x80000000 || base >= 0x80800000) return -1;
    var obj = r32(base + 0x1BA20);
    if (obj < 0x80000000 || obj >= 0x80800000) return -1;
    return r32(obj + 1844 + 8);
}

function sample() {
    return [frame, hex(gpr.pc), hex(gpr.ra), r32(S2_STATE), r32(S1_STATE),
            r8(CTX + 0x2180), r8(CTX + 0x2181), r8(CTX + 0x2183), menuCursor(),
            hex(r32(CB)), hex(r32(CB + 4)), hex(r32(CB + 8))].join(" ");
}

events.ondraw(function () {
    frame++;
    ring.push(sample());
    if (ring.length > RING) ring.shift();
});

function writeText(path, text) {
    var fd = fs.open(path, "wb");
    if (fd === false) { console.log("cannot write " + path); return false; }
    fs.write(fd, text);
    fs.close(fd);
    return true;
}

// Call mark("what you just did") to put a note into the log.
function mark(note) { marks.push(frame + " " + note); console.log("marked at frame " + frame); }

function dump(tag) {
    tag = tag || ("t" + frame);
    try { fs.mkdir(OUT_DIR); } catch (e) {}
    var dir = OUT_DIR + "/" + tag;
    try { fs.mkdir(dir); } catch (e) {}

    var pcs = [];
    for (var i = 0; i < 64; i++) {                  // where is the CPU spinning?
        pcs.push(hex(gpr.pc));
        for (var j = 0; j < 20000; j++) {}
    }

    var regs = [];
    var names = ["r0","at","v0","v1","a0","a1","a2","a3","t0","t1","t2","t3","t4","t5","t6","t7",
                 "s0","s1","s2","s3","s4","s5","s6","s7","t8","t9","k0","k1","gp","sp","fp","ra"];
    for (var k = 0; k < 32; k++) regs.push(names[k] + " " + hex(gpr[names[k]]));
    regs.push("pc " + hex(gpr.pc));
    regs.push("hi " + hex(gpr.hi) + " lo " + hex(gpr.lo));
    try { regs.push("cause " + hex(cop0.cause)); } catch (e) {}

    var ok = writeText(dir + "/regs.txt", regs.join("\n") + "\n");
    writeText(dir + "/pc_samples.txt", pcs.join("\n") + "\n");
    writeText(dir + "/frames.txt",
              "# frame pc ra s2_state s1_state ctx_mode ctx_level ctx_game cursor cb0 cb4 cb8\n" +
              ring.join("\n") + "\n# marks\n" + marks.join("\n") + "\n");
    try { fs.writeFile(dir + "/rdram.bin", mem.getblock(0x80000000, 0x800000)); }
    catch (e) { console.log("RAM dump failed: " + e); }
    console.log(ok ? ("MM64 capture written to " + dir) : "MM64 capture FAILED: check OUT_DIR");
    return dir;
}

console.log("MM64 capture ready (frame log running). After a problem: type dump() and press Enter.");
