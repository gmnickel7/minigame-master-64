// Minigame Master 64: continuous capture for Project64 3.0.x (Debugger > Scripts).
//
// Two ways to use it:
//
//  * Through "Start MM64 Playtest.cmd" (recommended). The launcher writes
//    Scripts/mm64_run.json, starts this script for you and runs a watcher
//    outside Project64. Every frame's state is streamed to the watcher, so
//    nothing is lost if Project64 shows an error box or closes. The watcher
//    asks this script for a dump whenever something goes wrong.
//
//  * By hand (Debugger > Scripts, double-click mm64_capture.js). The script
//    then writes its own files, flushing every second, to
//    NetplayScratch/captures/manual-<date>/ and you can type  dump()  or
//    mark("what happened")  in the Scripts window's input line.
//
// Only Project64's per-frame hook works in recompiler mode (execution hooks
// need the interpreter), so everything here is sampled once per frame.
// Written for Duktape 1.5 (ES5): no let, arrow functions or template strings.
// Nothing is sent anywhere except to the watcher on this computer (127.0.0.1).

var MM64_VERSION = 2;
var DEFAULT_OUT = "C:/Users/garre/Claude/NetplayScratch/captures";
var RUN_CONFIG = "Scripts/mm64_run.json";

var RING = 1800;            // frames kept in memory for dumps (30 s)
var FLUSH_FRAMES = 60;      // file mode: flush to disk every second
var STREAM_FRAMES = 6;      // watcher mode: send every 0.1 s
var MODTAB_EVERY = 10;      // frames between module-table scans
var FREEZE_FRAMES = 180;    // same framebuffer this long = "picture frozen"
var ROTATE_BYTES = 48 * 1024 * 1024;

// ---------------------------------------------------------------- addresses
// docs/findings/stadium2.md, switcher.md, ui.md; payload/include/control_block.h
var A = {
    ENTRY: 0x80000400,           // engine entry stub: S2 has "j 0x80077120"
    S2_ENTRY_WORD: 0x0801DC48,
    S2_STATE: 0x8009DE94,
    S1_STATE: 0x80075668,
    CTX: 0x801291E0,             // S2 menu context: +0x2180 mode, +0x2181 level, +0x2183 game
    MODTAB: 0x800CC630,          // S2 fragment table, 8 bytes per module (base, size), id 0x810 + i
    MODTAB_N: 0x90,
    CB: 0x807FE000,              // control block
    SW: 0x807FE100,              // switcher state
    S1VARS: 0x807FE600,          // Stadium 1 payload variables
    UNMAPPED: 0x807FE608,        // release build: count of S1 cartridge reads no extent covered
    VI_ORIGIN: 0xA4400004, VI_CURLINE: 0xA4400010,
    AI_LEN: 0xA4500004,
    MI_INTR: 0xA4300008, MI_MASK: 0xA430000C,
    SP_STATUS: 0xA4040010, DPC_STATUS: 0xA410000C,
    PI_STATUS: 0xA4600010, SI_STATUS: 0xA4800018,
    PIF: 0xBFC007C0              // PIF RAM: controller commands and replies
};

// ---------------------------------------------------------------- helpers
function hex(v) { return ("00000000" + ((v >>> 0).toString(16))).slice(-8); }
function r32(a) { try { var v = mem.u32[a]; return (v === undefined) ? 0xDEADBEEF : (v >>> 0); } catch (e) { return 0xDEADBEEF; } }
function r8(a)  { try { var v = mem.u8[a];  return (v === undefined) ? 0xEE : v; } catch (e) { return 0xEE; } }
function now()  { return (new Date()).getTime(); }
function pad2(n) { return (n < 10 ? "0" : "") + n; }
function stamp() {
    var d = new Date();
    return d.getFullYear() + "-" + pad2(d.getMonth() + 1) + "-" + pad2(d.getDate()) + "_" +
           pad2(d.getHours()) + pad2(d.getMinutes()) + pad2(d.getSeconds());
}
function bufToString(b) {
    if (b === null || b === undefined) return "";
    if (typeof b === "string") return b;
    var s = "";
    try {
        for (var i = 0; i < b.length; i++) s += String.fromCharCode(b[i]);
        return s;
    } catch (e) {}
    try { return String(b); } catch (e2) {}
    return "";
}

var t0 = now();
var frame = 0;
var ring = [];
var marks = [];
var prev = null;
var modtab = [];
var lastOriginChange = 0;
var aiZeroSince = -1;
var frozenReported = false;

// ---------------------------------------------------------------- output
// "watcher" mode streams to the launcher's watcher; "file" mode writes files.
var out = { mode: "starting", dir: null, sock: null, connected: false, pending: [],
            fileBuf: [], eventBuf: [], part: 0, partBytes: 0 };

function readConfig() {
    try {
        var b = fs.readFile(RUN_CONFIG);
        if (b === false) return null;
        var cfg = JSON.parse(bufToString(b));
        if (!cfg || cfg.active !== true) return null;
        return cfg;
    } catch (e) { return null; }
}

function mkdirs(path) {
    var parts = path.split("/");
    var cur = "";
    for (var i = 0; i < parts.length; i++) {
        cur = (i === 0) ? parts[0] : cur + "/" + parts[i];
        if (cur.length > 2) { try { fs.mkdir(cur); } catch (e) {} }
    }
}

function appendText(path, text) {
    var fd = fs.open(path, "ab");
    if (fd === false) return false;
    try { fs.write(fd, text); } finally { fs.close(fd); }
    return true;
}

function writeText(path, text) {
    var fd = fs.open(path, "wb");
    if (fd === false) { console.log("cannot write " + path); return false; }
    try { fs.write(fd, text); } finally { fs.close(fd); }
    return true;
}

var FRAME_HEADER = "frame,ms,pc,ra,entry,s2_state,s1_state,ctx_mode,ctx_level,ctx_game,cursor," +
    "cb_role,cb_req,cb_status,cb_switches,cb_last_error,cb_return,unmapped," +
    "vi_origin,vi_line,ai_len,mi_intr,sp_status,dpc_status,pi_status,si_status,pif";

function startFileMode(why) {
    if (out.mode === "file") return;
    out.mode = "file";
    if (!out.dir) out.dir = DEFAULT_OUT + "/manual-" + stamp();
    mkdirs(out.dir);
    appendText(out.dir + "/frames-000.csv", FRAME_HEADER + "\n");
    appendText(out.dir + "/events.log", "# mm64_capture v" + MM64_VERSION + " file mode (" + why + ")\n");
    // whatever was waiting for the watcher goes to the files instead
    var waiting = out.pending.join("").split("\n");
    out.pending = [];
    var fr = [], ev = [];
    for (var i = 0; i < waiting.length; i++) {
        if (waiting[i].indexOf("F ") === 0) fr.push(waiting[i].substring(2));
        else if (waiting[i].indexOf("E ") === 0) ev.push(waiting[i].substring(2));
    }
    if (fr.length) appendText(out.dir + "/frames-000.csv", fr.join("\n") + "\n");
    if (ev.length) appendText(out.dir + "/events.log", ev.join("\n") + "\n");
    console.log("MM64 capture: writing to " + out.dir + " (" + why + ")");
}

function send(line) {
    if (out.connected && out.sock) {
        try { out.sock.write(line); return true; } catch (e) { out.connected = false; }
    }
    return false;
}

function flushFrames() {
    if (out.fileBuf.length === 0) return;
    var text = out.fileBuf.join("");
    out.fileBuf = [];
    if (out.mode === "watcher") {
        if (send(text)) return;
        startFileMode("watcher connection lost");
    }
    if (out.mode === "file") {
        var name = out.dir + "/frames-" + ("00" + out.part).slice(-3) + ".csv";
        // watcher lines start with "F "; files hold plain CSV
        appendText(name, text.replace(/^F /gm, ""));
        out.partBytes += text.length;
        if (out.partBytes > ROTATE_BYTES) {
            out.part++; out.partBytes = 0;
            appendText(out.dir + "/frames-" + ("00" + out.part).slice(-3) + ".csv", FRAME_HEADER + "\n");
        }
    } else {
        out.pending.push(text);              // still connecting: keep it
        if (out.pending.length > 600) out.pending.shift();
    }
}

function event(kind, text) {
    var line = "E " + frame + " " + (now() - t0) + " " + kind + " " + text + "\n";
    if (out.mode === "watcher" && send(line)) return;
    if (out.mode === "file") { appendText(out.dir + "/events.log", line.substring(2)); return; }
    out.pending.push(line);
}

// ---------------------------------------------------------------- watcher link
function handleCommand(line) {
    var sp = line.indexOf(" ");
    var cmd = sp < 0 ? line : line.substring(0, sp);
    var arg = sp < 0 ? "" : line.substring(sp + 1);
    if (cmd === "WELCOME") {
        out.mode = "watcher";
        while (out.pending.length) send(out.pending.shift());
        console.log("MM64 capture: streaming to the playtest watcher, run folder " + out.dir);
    }
    else if (cmd === "PING") { send("PONG " + frame + " " + (now() - t0) + "\n"); }
    else if (cmd === "DUMP") {
        // DUMP <withRam 0|1> <dir>
        var withRam = arg.charAt(0) === "1";
        var dir = arg.substring(2);
        var ok = dumpTo(dir, withRam);
        send("DUMPED " + (ok ? 1 : 0) + " " + dir + "\n");
    }
    else if (cmd === "PCS") {
        var n = parseInt(arg, 10) || 32;
        var pcs = [];
        for (var i = 0; i < n; i++) {
            pcs.push(hex(gpr.pc));
            for (var j = 0; j < 20000; j++) {}
        }
        send("PCS " + pcs.join(" ") + "\n");
    }
    else if (cmd === "MARK") { mark(arg); }
}

function connectWatcher(cfg) {
    out.dir = cfg.run_dir;
    var s;
    try { s = new Socket(); } catch (e) { startFileMode("no sockets"); return; }
    out.sock = s;
    var partial = "";
    s.on("data", function (data) {
        if (data === null) return;
        partial += bufToString(data);
        var nl;
        while ((nl = partial.indexOf("\n")) >= 0) {
            var line = partial.substring(0, nl).replace(/\r$/, "");
            partial = partial.substring(nl + 1);
            if (line.length) { try { handleCommand(line); } catch (e) { event("script_error", "" + e); } }
        }
    });
    s.on("close", function () {
        out.connected = false;
        if (out.mode === "watcher") startFileMode("watcher closed the connection");
    });
    s.connect({ host: "127.0.0.1", port: cfg.port }, function () {
        out.connected = true;          // the watcher answers WELCOME, then frames flow
        send("HELLO " + MM64_VERSION + " " + (cfg.token || "-") + " " + FRAME_HEADER + "\n");
        send("SIG " + signature() + "\n");
    });
}

// Words the watcher uses to find RDRAM inside Project64's memory: the
// resident switcher code and the control block header do not change once the
// boot hook has installed them.
function signature() {
    var w = [];
    var addrs = [0x807F0000, 0x807F0004, 0x807F0008, 0x807F000C, 0x807F0010, 0x807F0014, 0x807F0018, 0x807F001C,
                 0x807F0020, 0x807F0024, 0x807F00A0, 0x807F00A4, 0x807F00C0, 0x807FE000, 0x807FE004, 0x80000318];
    for (var i = 0; i < addrs.length; i++) w.push(hex(addrs[i]) + ":" + hex(r32(addrs[i])));
    return w.join(" ");
}

// ---------------------------------------------------------------- sampling
function menuCursor() {
    var base = r32(A.MODTAB + 0x6E * 8);             // loaded address of menu module 0x87E
    if (base < 0x80000000 || base >= 0x80800000) return -1;
    var obj = r32(base + 0x1BA20);
    if (obj < 0x80000000 || obj >= 0x80800000) return -1;
    var c = r32(obj + 1844 + 8);
    return (c > 0xFFFF) ? -1 : c;
}

function sample() {
    var s = {};
    s.pc = gpr.pc >>> 0; s.ra = gpr.ra >>> 0;
    s.entry = r32(A.ENTRY);
    s.engine = (s.entry === A.S2_ENTRY_WORD) ? "S2" : "S1";
    s.s2 = r32(A.S2_STATE); s.s1 = r32(A.S1_STATE);
    if (s.engine === "S2") {
        s.mode = r8(A.CTX + 0x2180); s.level = r8(A.CTX + 0x2181); s.game = r8(A.CTX + 0x2183);
        s.cursor = menuCursor();
    } else { s.mode = -1; s.level = -1; s.game = -1; s.cursor = -1; }
    s.role = r32(A.CB + 0x30); s.req = r32(A.CB + 0x34); s.status = r32(A.CB + 0x4C);
    s.switches = r32(A.CB + 0x68); s.lastErr = r32(A.CB + 0x6C); s.ret = r32(A.CB + 0x78);
    s.unmapped = r32(A.UNMAPPED);
    s.origin = r32(A.VI_ORIGIN); s.line = r32(A.VI_CURLINE);
    s.ai = r32(A.AI_LEN);
    s.mi = r32(A.MI_INTR); s.sp = r32(A.SP_STATUS); s.dpc = r32(A.DPC_STATUS);
    s.pi = r32(A.PI_STATUS); s.si = r32(A.SI_STATUS);
    var p = [];
    for (var i = 0; i < 9; i++) p.push(hex(r32(A.PIF + i * 4)));
    s.pif = p.join("");
    return s;
}

function csv(s, ms) {
    return [frame, ms, hex(s.pc), hex(s.ra), hex(s.entry), hex(s.s2), hex(s.s1), s.mode, s.level, s.game, s.cursor,
            s.role, hex(s.req), s.status, s.switches, hex(s.lastErr), hex(s.ret), s.unmapped,
            hex(s.origin), s.line, s.ai, hex(s.mi), hex(s.sp), hex(s.dpc), hex(s.pi), hex(s.si), s.pif].join(",");
}

var ROLE = ["HOST_BOOT", "GUEST_CALL", "GUEST_RETURN", "MODE_ENTRY"];
var STATUS = { 0: "IDLE", 1: "REQUESTED", 2: "RUNNING", 3: "DONE", 4: "ABORTED", 128: "ERROR" };

function diff(s) {
    if (!prev) {
        event("start", "engine=" + s.engine + " entry=" + hex(s.entry) + " cb_magic=" + hex(r32(A.CB)));
        return;
    }
    if (s.entry !== prev.entry) event("engine", prev.engine + "->" + s.engine + " entry=" + hex(s.entry));
    if (s.s2 !== prev.s2 && s.engine === "S2") event("s2_state", hex(prev.s2) + "->" + hex(s.s2));
    if (s.s1 !== prev.s1 && s.engine === "S1") event("s1_state", hex(prev.s1) + "->" + hex(s.s1));
    if (s.mode !== prev.mode || s.level !== prev.level || s.game !== prev.game)
        event("menu", "mode=" + s.mode + " level=" + s.level + " game=" + s.game);
    if (s.cursor !== prev.cursor && s.cursor >= 0) event("cursor", "" + s.cursor);
    if (s.role !== prev.role || s.req !== prev.req)
        event("cb_request", "role=" + (ROLE[s.role] || s.role) + " host/target/game/native=" + hex(s.req));
    if (s.status !== prev.status) event("cb_status", (STATUS[prev.status] || prev.status) + "->" + (STATUS[s.status] || s.status));
    if (s.switches !== prev.switches) event("switch", "count=" + s.switches);
    if (s.lastErr !== prev.lastErr) event("cb_error", hex(s.lastErr));
    if (s.ret !== prev.ret) event("cb_return", hex(s.ret));
    if (s.unmapped !== prev.unmapped) event("unmapped_read", "count " + prev.unmapped + "->" + s.unmapped +
                                            " (a Stadium 1 cartridge read no extent covered: missing data, e.g. silent sound)");
    // picture frozen: VI keeps firing but the game stopped swapping framebuffers
    if (s.origin !== prev.origin) {
        if (frozenReported) event("picture_moving", "framebuffer " + hex(s.origin) + " after " + (frame - lastOriginChange) + " frames");
        lastOriginChange = frame; frozenReported = false;
    } else if (!frozenReported && frame - lastOriginChange >= FREEZE_FRAMES) {
        frozenReported = true;
        event("picture_frozen", "framebuffer " + hex(s.origin) + " unchanged for " + FREEZE_FRAMES + " frames, pc=" + hex(s.pc));
    }
    // audio: AI_LEN stays 0 when nothing is queued to the DAC
    if (s.ai === 0) {
        if (aiZeroSince < 0) aiZeroSince = frame;
        else if (frame - aiZeroSince === 60) event("audio_idle", "no audio queued for 60 frames");
    } else {
        if (aiZeroSince >= 0 && frame - aiZeroSince >= 60) event("audio_resumed", "after " + (frame - aiZeroSince) + " frames");
        aiZeroSince = -1;
    }
    if (s.pif !== prev.pif && padBits(s.pif) !== padBits(prev.pif)) event("pad", padText(s.pif));
}

// Port 1-4 button words out of PIF RAM. libultra's read format is 8 bytes per
// channel: FF, tx 01, rx 04 (bit 7 set = no controller), cmd 01, buttons(2), x, y.
function padBits(pif) {
    var r = [];
    for (var port = 0; port < 4; port++) {
        var o = port * 16;                    // 16 hex chars per channel
        var rx = parseInt(pif.substr(o + 4, 2), 16);
        var cmd = pif.substr(o + 6, 2);
        if (cmd === "01" && !(rx & 0xC0)) r.push(pif.substr(o + 8, 4)); else r.push("----");
    }
    return r.join(" ");
}
function padText(pif) { return "buttons p1..p4 " + padBits(pif); }

function scanModules() {
    if (!prev || prev.engine !== "S2") { modtab = []; return; }
    for (var i = 0; i < A.MODTAB_N; i++) {
        var base = r32(A.MODTAB + i * 8);
        var old = modtab[i];
        if (old !== undefined && old !== base) {
            var id = (0x810 + i).toString(16);
            if (base === 0) event("module_unload", "0x" + id + " was " + hex(old));
            else event("module_load", "0x" + id + " at " + hex(base) + " size " + hex(r32(A.MODTAB + i * 8 + 4)));
        }
        modtab[i] = base;
    }
}

events.ondraw(function () {
    try { onFrame(); } catch (e) {
        if (!onFrame.failed) { onFrame.failed = true; try { event("script_error", "" + e); } catch (e2) {} }
    }
});

function onFrame() {
    frame++;
    var ms = now() - t0;
    var s = sample();
    var line = csv(s, ms);
    ring.push(line);
    if (ring.length > RING) ring.shift();
    diff(s);
    prev = s;
    if (frame % MODTAB_EVERY === 0) scanModules();
    if ((frame === 120 || frame % 3600 === 0) && out.mode === "watcher") send("SIG " + signature() + "\n");
    out.fileBuf.push("F " + line + "\n");
    if (out.mode === "starting" && frame > 300) startFileMode("no watcher answered");
    if (out.fileBuf.length >= (out.mode === "watcher" ? STREAM_FRAMES : FLUSH_FRAMES)) flushFrames();
}

// ---------------------------------------------------------------- dumps
function regsText() {
    var names = ["r0","at","v0","v1","a0","a1","a2","a3","t0","t1","t2","t3","t4","t5","t6","t7",
                 "s0","s1","s2","s3","s4","s5","s6","s7","t8","t9","k0","k1","gp","sp","fp","ra"];
    var lines = [];
    for (var k = 0; k < 32; k++) {
        var lo = 0, hi = 0;
        try { lo = gpr[names[k]] >>> 0; } catch (e) {}
        try { hi = ugpr[names[k]] >>> 0; } catch (e2) {}
        lines.push(names[k] + " " + hex(hi) + hex(lo));
    }
    lines.push("pc " + hex(gpr.pc));
    try { lines.push("hi " + hex(gpr.hi) + " lo " + hex(gpr.lo)); } catch (e3) {}
    try { lines.push("cause " + hex(cop0.cause)); } catch (e4) {}
    for (var f = 0; f < 32; f += 2) {
        try { lines.push("f" + f + " " + dfpr[f]); } catch (e5) {}
    }
    return lines.join("\n") + "\n";
}

function writeBlock(path, base, size, chunk) {
    // chunked so a closing Project64 still leaves the part already written
    var fd = fs.open(path, "wb"); if (fd === false) return false; fs.close(fd);
    for (var off = 0; off < size; off += chunk) {
        var b = mem.getblock(base + off, Math.min(chunk, size - off));
        var f2 = fs.open(path, "ab"); if (f2 === false) return false;
        try { fs.write(f2, b); } finally { fs.close(f2); }
    }
    return true;
}

function dumpTo(dir, withRam) {
    mkdirs(dir);
    var ok = writeText(dir + "/regs.txt", regsText());
    writeText(dir + "/frames_tail.csv", FRAME_HEADER + "\n" + ring.join("\n") + "\n");
    writeText(dir + "/script_state.txt",
        "frame " + frame + "\nms " + (now() - t0) + "\nmode " + out.mode + "\nsignature " + signature() +
        "\nmarks\n" + marks.join("\n") + "\n");
    try { writeBlock(dir + "/resident_807F0000.bin", 0x807F0000, 0x10000, 0x10000); } catch (e) {}
    try { writeBlock(dir + "/spmem_A4000000.bin", 0xA4000000, 0x2000, 0x2000); } catch (e2) {}
    if (withRam) {
        try { writeBlock(dir + "/rdram.bin", 0x80000000, 0x800000, 0x40000); }
        catch (e3) { console.log("RAM dump failed: " + e3); }
    }
    return ok;
}

// Typed in the Scripts window: dump() or dump("name"); mark("text").
function dump(tag) {
    if (out.mode !== "file" && out.mode !== "watcher") startFileMode("dump requested");
    var dir = out.dir + "/dump-" + (tag || ("f" + frame));
    var ok = dumpTo(dir, true);
    event("dump", dir);
    console.log(ok ? ("MM64 capture written to " + dir) : "MM64 capture FAILED: check the folder");
    return dir;
}

function mark(note) {
    marks.push(frame + " " + note);
    event("mark", note);
    console.log("marked at frame " + frame + ": " + note);
}

// ---------------------------------------------------------------- start
(function start() {
    var cfg = readConfig();
    if (cfg && cfg.port) connectWatcher(cfg);
    else startFileMode("no launcher config");
    console.log("MM64 capture v" + MM64_VERSION + " running. Type mark(\"note\") or dump() here if you need to.");
})();
