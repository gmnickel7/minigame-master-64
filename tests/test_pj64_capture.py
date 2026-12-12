"""Tests for the Project64 capture kit (tools/pj64).  No game ROMs needed."""
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
KIT = ROOT / "tools" / "pj64"
JS = KIT / "mm64_capture.js"


def _load_analyzer():
    spec = importlib.util.spec_from_file_location("analyze_capture", KIT / "analyze_capture.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["analyze_capture"] = mod
    spec.loader.exec_module(mod)
    return mod


ac = _load_analyzer()


def frame_header():
    m = re.search(r'var FRAME_HEADER = ((?:"[^"]*"\s*\+\s*)*"[^"]*");', JS.read_text())
    return "".join(re.findall(r'"([^"]*)"', m.group(1)))


def frame_row(header, n, **over):
    vals = {c: "0" for c in header.split(",")}
    vals.update(frame=str(n), ms=str(n * 17), pc="80001530", ra="80001460", entry="00000000", pif=make_pif())
    vals.update(over)
    return ",".join(vals[c] for c in header.split(","))


def make_pif():
    """Port 1: A+Start, stick (10,-5); ports 2-4 absent.  72 hex chars."""
    ch1 = "ff010401" + "9000" + "0afb"
    absent = "ff010480" + "ffffffff"
    return ch1 + absent * 3 + "00000000"


# ---------------------------------------------------------------- analyzer

@pytest.fixture
def run_folder(tmp_path):
    hdr = frame_header()
    (tmp_path / "run.json").write_text(json.dumps({"rom": "x.z64", "rom_sha1": "ab", "project64_version": "3.0.1"}))
    (tmp_path / "system.txt").write_text("Windows 10\nCPU test\n")
    (tmp_path / "timeline.log").write_text(
        "# mm64 timeline\n"
        "12:00:00.100  1  17  game  start  engine=S1\n"
        "12:00:01.000  60  1000  game  switch  count=1\n"
        "12:00:02.000  120  2000  game  unmapped_read  count 0->3 (x)\n"
        "12:00:03.000  130  2100  watcher  incident  error box\n"
        "12:00:03.500  130  2100  you  note  it went black\n")
    rows = [frame_row(hdr, n, entry="0801dc48") for n in range(1, 31)]
    rows[-1] = rows[-1].replace(",%d," % (30 * 17), ",%d," % (30 * 17 + 900), 1)
    (tmp_path / "frames-000.csv").write_text(hdr + "\n" + "\n".join(rows) + "\n")
    inc = tmp_path / "incidents" / "01_errorbox_120003"
    (inc / "script").mkdir(parents=True)
    (inc / "incident.txt").write_text("Project64 error box appeared: bad thing")
    (inc / "frames_tail.csv").write_text(hdr + "\n" + "\n".join(rows[-10:]) + "\n")
    ram = bytearray(8 * 1024 * 1024)
    ram[0x7FE000:0x7FE004] = b"SMF1"
    ram[0x7FE068:0x7FE06C] = (7).to_bytes(4, "big")
    ram[0x7FE608:0x7FE60C] = (5).to_bytes(4, "big")
    (inc / "rdram.bin").write_bytes(bytes(ram))
    (inc / "script" / "regs.txt").write_text("pc 80001534\nra 80001464\nr0 0000000000000000\n")
    return tmp_path


def test_decode_pif():
    d = ac.decode_pif(make_pif())
    assert len(d) == 4
    assert d[0]["present"] and d[0]["buttons"] == ["A", "Start"]
    assert (d[0]["x"], d[0]["y"]) == (10, -5)
    assert not any(p["present"] for p in d[1:])
    assert ac.decode_pif("zz") is None


def test_parse_and_frames(run_folder):
    ev = ac.parse_timeline(str(run_folder / "timeline.log"))
    assert [e["kind"] for e in ev] == ["start", "switch", "unmapped_read", "incident", "note"]
    assert ev[3]["source"] == "watcher" and ev[1]["frame"] == 60
    rows = ac.read_frames(str(run_folder / "frames-000.csv"))
    assert len(rows) == 30 and rows[0]["entry"] == "0801dc48"
    gaps = ac.frame_gaps(rows)
    assert len(gaps) == 1 and gaps[0]["frame"] == 30


def test_rdram_and_symbols(run_folder):
    r = ac.rdram_summary(str(run_folder / "incidents/01_errorbox_120003/rdram.bin"))
    assert r["magic_ok"] and r["size_ok"] and r["switch_count"] == 7 and r["unmapped_reads"] == 5
    syms = ac.load_symbols(str(ROOT / "tables" / "s2_usa_symbols.ld"))
    assert ac.symbolize(syms, 0x80001530) == "Main"
    assert ac.symbolize(syms, 0x80001534) == "Main+0x4"


def test_cli(run_folder):
    p = subprocess.run([sys.executable, str(KIT / "analyze_capture.py"), str(run_folder), "--frames", "5"],
                       capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
    assert "01_errorbox_120003" in p.stdout and "Main+0x4" in p.stdout and "SMF1" in p.stdout
    j = subprocess.run([sys.executable, str(KIT / "analyze_capture.py"), str(run_folder), "--json"],
                       capture_output=True, text=True)
    data = json.loads(j.stdout)
    assert data["frames"] == 30 and len(data["incidents"]) == 1


# ---------------------------------------------------------------- script in Duktape

MOCK = r"""
var __mem = {}, __files = {}, __fds = {}, __nextFd = 1, __log = [], __sock = null, __cfg = null, __ondraw = null;
function __bank() {
  return new Proxy({}, { get: function (t, k) { var v = __mem[Number(k)]; return v === undefined ? 0 : v; } });
}
var mem = { u8: __bank(), u32: __bank(), getblock: function (a, n) { var r = []; for (var i = 0; i < n; i++) r.push(0); return r; } };
var gpr = { pc: 0x80001530, ra: 0x80001460, hi: 0, lo: 0 };
var ugpr = {}, dfpr = {}, cop0 = { cause: 0 };
var events = { ondraw: function (cb) { __ondraw = cb; } };
var console = { log: function (t) { __log.push(String(t)); } };
var fs = {
  open: function (p, m) { var fd = __nextFd++; __fds[fd] = p; if (m.charAt(0) === "w" || __files[p] === undefined) __files[p] = ""; return fd; },
  write: function (fd, d) { __files[__fds[fd]] += (typeof d === "string") ? d : "[" + d.length + " bytes]"; },
  close: function (fd) { delete __fds[fd]; },
  mkdir: function (p) { return true; },
  writeFile: function (p, d) { __files[p] = d; },
  readFile: function (p) { return (p === "Scripts/mm64_run.json" && __cfg) ? __cfg : false; }
};
function Socket() {
  this.handlers = {}; this.written = []; this.connectArgs = null;
  __sock = this;
}
Socket.prototype.on = function (ev, cb) { this.handlers[ev] = cb; };
Socket.prototype.connect = function (opts, cb) { this.connectArgs = opts; this.connectCb = cb; };
Socket.prototype.write = function (d) { this.written.push(d); };
function __frames(n, each) { for (var i = 0; i < n; i++) { if (each) each(i); __ondraw(); } }
function __bytes(s) { var a = []; for (var i = 0; i < s.length; i++) a.push(s.charCodeAt(i)); return a; }
"""

SCENARIO_FILE = r"""
(0, eval)(dukpy.src);
__frames(400, function (i) {
  if (i === 50) __mem[0x807FE068] = 1;
  if (i === 100) __mem[0x807FE608] = 3;
  if (i === 150) __mem[0xA4400004] = 0x00200000;
});
({ files: __files, log: __log, sock: !!__sock });
"""

SCENARIO_WATCHER = r"""
__cfg = JSON.stringify({ active: true, run_dir: "X:/run", port: 1234, token: "abc" });
(0, eval)(dukpy.src);
__frames(10);
var r = { port: __sock.connectArgs && __sock.connectArgs.port };
__sock.connectCb();
r.hello = __sock.written[0];
__sock.handlers.data(__bytes("WELCOME\n"));
__frames(20, function (i) { if (i === 3) __mem[0x807FE068] = 2; });
__sock.handlers.data(__bytes("DUMP 0 X:/run/inc1/script\n"));
r.written = __sock.written;
r.files = __files;
r.log = __log;
r;
"""


def run_js(scenario):
    dukpy = pytest.importorskip("dukpy")
    src = JS.read_text()
    return dukpy.evaljs(MOCK + scenario, src=src)


def test_script_file_mode():
    res = run_js(SCENARIO_FILE)
    assert not res["sock"]
    d = [k for k in res["files"] if k.endswith("/frames-000.csv")]
    assert d, list(res["files"])
    lines = res["files"][d[0]].splitlines()
    assert lines[0] == frame_header()
    assert len(lines) > 300 and all(l.count(",") == lines[0].count(",") for l in lines[1:])
    ev = res["files"][d[0].replace("frames-000.csv", "events.log")]
    assert re.search(r"^\d+ \d+ switch ", ev, re.M)
    assert re.search(r"^\d+ \d+ unmapped_read ", ev, re.M)
    assert "script_error" not in ev


def test_script_watcher_mode():
    res = run_js(SCENARIO_WATCHER)
    assert res["port"] == 1234
    assert res["hello"].startswith("HELLO 2 abc " + frame_header())
    w = "".join(x for x in res["written"] if isinstance(x, str))
    lines = w.splitlines()
    assert any(l.startswith("F ") for l in lines)
    assert any(l.startswith("E ") and " switch " in l for l in lines)
    assert "DUMPED 1 X:/run/inc1/script" in w
    assert "script_error" not in w
    assert "X:/run/inc1/script/regs.txt" in res["files"]
    tail = res["files"]["X:/run/inc1/script/frames_tail.csv"].splitlines()
    assert tail[0] == frame_header() and len(tail) > 10
    assert "pc 80001530" in res["files"]["X:/run/inc1/script/regs.txt"]


# ---------------------------------------------------------------- static checks

def test_js_parses_as_es5():
    node = shutil.which("node")
    if not node or not Path("/tmp/node_modules/acorn").exists():
        pytest.skip("node + acorn not available")
    code = "const a=require('/tmp/node_modules/acorn');a.parse(require('fs').readFileSync(process.argv[1],'utf8'),{ecmaVersion:5});"
    p = subprocess.run([node, "-e", code, str(JS)], capture_output=True, text=True)
    assert p.returncode == 0, p.stderr


def test_powershell_parses():
    pwsh = shutil.which("pwsh") or ("/tmp/pwsh/pwsh" if Path("/tmp/pwsh/pwsh").exists() else None)
    if not pwsh:
        pytest.skip("pwsh not available")
    ps = KIT / "mm64_playtest.ps1"
    cmd = ("$e=$null;[void][System.Management.Automation.Language.Parser]::ParseFile('%s',[ref]$null,[ref]$e);"
           "if($e.Count){$e|%%{$_.Message};exit 1}" % ps)
    p = subprocess.run([pwsh, "-NoProfile", "-Command", cmd], capture_output=True, text=True)
    assert p.returncode == 0, p.stdout + p.stderr


def test_watcher_compiles(tmp_path):
    mcs = shutil.which("mcs")
    if not mcs:
        pytest.skip("mcs not available")
    p = subprocess.run([mcs, "-langversion:5", "-target:library", "-r:System.Drawing.dll", "-r:System.Core.dll",
                        "-out:" + str(tmp_path / "w.dll"), str(KIT / "MM64Watcher.cs")],
                       capture_output=True, text=True)
    assert p.returncode == 0, p.stdout + p.stderr
