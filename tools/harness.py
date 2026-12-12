#!/usr/bin/env python3
"""Headless N64 test harness on top of the mupen64plus core C API.

Build the emulator first with tools/build_emu.sh. Nothing in this file contains
game data; it only drives an emulator with a ROM the user supplies.

Typical use:

    from harness import Emulator, A, START
    with Emulator("combined.z64", emu_dir="emu") as emu:
        emu.run_frames(300)
        emu.press(START, hold=4, after=60)
        emu.screenshot("menu.png")
        word = emu.read32(0x80000318)        # osMemSize
        emu.add_exec_breakpoint(0x80000400, lambda e, pc: print(hex(pc)))
        emu.save_state("menu.st")

Only one Emulator can exist per process (the core is a singleton). Use a new
process per ROM run.
"""

from __future__ import annotations

import array
import ctypes as C
import os
import struct
import sys
import tempfile
import threading
import time
import zlib

# --- controller bits (BUTTONS.Value as the core expects it) -----------------
D_RIGHT, D_LEFT, D_DOWN, D_UP = 0x0001, 0x0002, 0x0004, 0x0008
START, Z, B, A = 0x0010, 0x0020, 0x0040, 0x0080
C_RIGHT, C_LEFT, C_DOWN, C_UP = 0x0100, 0x0200, 0x0400, 0x0800
R, L = 0x1000, 0x2000


def stick(x: int = 0, y: int = 0) -> int:
    """Analog stick value, each axis -80..80, to OR with button bits."""
    return ((x & 0xFF) << 16) | ((y & 0xFF) << 24)


# --- core API constants -----------------------------------------------------
_CMD_ROM_OPEN, _CMD_ROM_CLOSE, _CMD_EXECUTE, _CMD_STOP = 1, 2, 5, 6
_CMD_STATE_LOAD, _CMD_STATE_SAVE, _CMD_CORE_STATE_SET, _CMD_RESET = 10, 11, 17, 19
_CORE_SPEED_LIMITER = 5
_CORE_STATE_LOADCOMPLETE, _CORE_STATE_SAVECOMPLETE = 10, 11
_PLUGIN_RSP, _PLUGIN_GFX, _PLUGIN_AUDIO, _PLUGIN_INPUT = 1, 2, 3, 4
_TYPE_INT, _TYPE_BOOL, _TYPE_STRING = 1, 3, 4
_DBG_PTR_RDRAM, _DBG_PTR_PI, _DBG_PTR_VI = 1, 2, 4
_CPU_PC, _CPU_REG, _CPU_HI, _CPU_LO, _CPU_COP0 = 1, 2, 3, 4, 5
_RUN_PAUSED, _RUN_STEPPING, _RUN_RUNNING = 0, 1, 2
_BKP_ADD_STRUCT, _BKP_REMOVE_IDX = 2, 5
BP_ENABLED, BP_READ, BP_WRITE, BP_EXEC = 0x01, 0x02, 0x04, 0x08

REG_NAMES = [
    "zero",
    "at",
    "v0",
    "v1",
    "a0",
    "a1",
    "a2",
    "a3",
    "t0",
    "t1",
    "t2",
    "t3",
    "t4",
    "t5",
    "t6",
    "t7",
    "s0",
    "s1",
    "s2",
    "s3",
    "s4",
    "s5",
    "s6",
    "s7",
    "t8",
    "t9",
    "k0",
    "k1",
    "gp",
    "sp",
    "fp",
    "ra",
]


class _Breakpoint(C.Structure):
    _fields_ = [("address", C.c_uint32), ("endaddr", C.c_uint32), ("flags", C.c_uint32)]


_DebugCb = C.CFUNCTYPE(None, C.c_void_p, C.c_int, C.c_char_p)
_StateCb = C.CFUNCTYPE(None, C.c_void_p, C.c_int, C.c_int)
_DbgInitCb = C.CFUNCTYPE(None)
_DbgUpdateCb = C.CFUNCTYPE(None, C.c_uint)
_DbgViCb = C.CFUNCTYPE(None)
_DmaCb = C.CFUNCTYPE(None, C.c_uint32, C.c_uint32, C.c_uint32, C.c_uint32, C.c_uint32, C.c_uint32)


class HarnessError(RuntimeError):
    pass


def _reserve_probe_guard(size: int = 4 << 20):
    """Start-up SIGBUS (exit 135) guard.

    The cxd4 RSP plugin's InitiateRSP (run by CoreAttachPlugin) sizes RDRAM by
    reading one byte every 2 MB from RDRAM up to 2 GB and stops at the first
    fault, catching SIGSEGV only.  RDRAM is the start of the core's 512 MB
    block, so the probe walks on through whatever is mapped above that block
    (shared libraries, Python's heap).  When one of those pages faults with
    SIGBUS (a file mapped past its end, for example) the process dies.
    tools/emu-patches/cxd4-probe-sigbus.patch fixes the plugin; this guard
    protects unpatched builds: a PROT_NONE region reserved right before
    CoreStartup, so that the core's block (the next large mmap, placed top
    down) ends where the guard begins and the probe stops there with SIGSEGV.
    Returns (address, size) or None."""
    try:
        libc = C.CDLL(None, use_errno=True)
        libc.mmap.restype = C.c_void_p
        libc.mmap.argtypes = [C.c_void_p, C.c_size_t, C.c_int, C.c_int, C.c_int, C.c_long]
        MAP_PRIVATE, MAP_ANONYMOUS, MAP_NORESERVE = 0x02, 0x20, 0x4000
        p = libc.mmap(None, size, 0, MAP_PRIVATE | MAP_ANONYMOUS | MAP_NORESERVE, -1, 0)
        if p in (None, C.c_void_p(-1).value):
            return None
        return (p, size)
    except (OSError, AttributeError):
        return None


def probe_guard_ok(guard) -> bool | None:
    """True when the core's 512 MB block ends at the guard (see above)."""
    if not guard:
        return None
    try:
        with open("/proc/self/maps") as f:
            for line in f:
                lo, hi = (int(x, 16) for x in line.split()[0].split("-"))
                if hi - lo >= 0x20000000 and hi == guard[0]:
                    return True
    except OSError:
        return None
    return False


class Emulator:
    def __init__(
        self,
        rom_path: str,
        emu_dir: str | None = None,
        *,
        video: bool = True,
        rdram_mb: int = 8,
        emumode: int = 1,
        save_dir: str | None = None,
        verbose: bool = False,
        log_dma: bool = True,
        controllers=(1, 1, 1, 1),
        pause_at_start: bool = False,
        audio: str | None = None,
    ):
        """rom_path: any byte order. emumode: 0 pure interpreter, 1 cached
        interpreter (default; both support breakpoints), 2 dynarec (no breakpoints).
        video=False uses a null renderer (about 3x faster, no screenshots).
        pause_at_start: return before the first CPU instruction (needs emumode
        0 or 1) so breakpoints can be set that catch the boot code.
        save_dir: where the cartridge save file lives; default is a fresh temp
        dir, so every run starts with a blank save.
        audio: capture what the audio interface plays (plugin
        mupen64plus-audio-capture.so) into this WAV file, written at close();
        `audio_log` gets one (frame, sample_frames_total, n, rms, peak) row per
        video frame (write_audio_log)."""
        emu_dir = os.path.abspath(
            emu_dir
            or os.environ.get("M64P_EMU_DIR")
            or os.path.join(os.path.dirname(__file__), "..", "emu")
        )
        self.emu_dir = emu_dir
        self.verbose = verbose
        self.messages: list[tuple[int, str]] = []
        self.frame = 0
        self.dma_log: list[tuple[int, int, int, int, int, int, int]] = []
        self.dma_hook = None  # callable(emu, cart, ram, length, pc, ra, sp)
        self.frame_hook = None  # callable(emu) on every VI, on the emulator thread
        self._input_script: dict[int, list[int | None]] = {}
        self._exec_bps: dict[int, tuple[int, object]] = {}
        self._mem_bps: list[tuple[int, int, int, int, object]] = []
        self._frames_left: int | None = None if pause_at_start else 1
        self._pause_at_start = pause_at_start
        self._go = threading.Event()
        self._stopped = threading.Event()
        self._reason = None
        self._stop_request = None
        self._finished = False
        self._state_done = threading.Event()
        self._state_ok = False
        self._tmp = tempfile.TemporaryDirectory(prefix="m64harness_")
        save_dir = os.path.abspath(save_dir) if save_dir else os.path.join(self._tmp.name, "save")
        os.makedirs(save_dir, exist_ok=True)
        cfg_dir = os.path.join(self._tmp.name, "cfg")
        os.makedirs(cfg_dir, exist_ok=True)

        core = self.core = C.CDLL(os.path.join(emu_dir, "libmupen64plus.so.2"), mode=C.RTLD_GLOBAL)
        core.DebugMemGetPointer.restype = C.c_void_p
        core.DebugGetCPUDataPtr.restype = C.c_void_p
        core.CoreDoCommand.argtypes = [C.c_int, C.c_int, C.c_void_p]
        core.ConfigSetParameter.argtypes = [C.c_void_p, C.c_char_p, C.c_int, C.c_void_p]
        core.DebugBreakpointCommand.argtypes = [C.c_int, C.c_uint, C.c_void_p]
        core.DebugMemRead32.restype = C.c_uint32
        core.DebugMemRead32.argtypes = [C.c_uint]
        core.DebugMemWrite32.argtypes = [C.c_uint, C.c_uint]

        self._cb_debug = _DebugCb(self._on_message)
        self._cb_state = _StateCb(self._on_state)
        self._guard = _reserve_probe_guard()
        self._check(
            core.CoreStartup(
                0x020001,
                cfg_dir.encode(),
                os.path.join(emu_dir, "data").encode(),
                None,
                self._cb_debug,
                None,
                self._cb_state,
            ),
            "CoreStartup",
        )

        def setcfg(section, name, value):
            h = C.c_void_p()
            self._check(core.ConfigOpenSection(section.encode(), C.byref(h)), "ConfigOpenSection")
            if isinstance(value, bool):
                v = C.c_int(int(value))
                t = _TYPE_BOOL
                p = C.byref(v)
            elif isinstance(value, int):
                v = C.c_int(value)
                t = _TYPE_INT
                p = C.byref(v)
            else:
                v = C.create_string_buffer(value.encode())
                t = _TYPE_STRING
                p = v
            self._check(
                core.ConfigSetParameter(h, name.encode(), t, p), "ConfigSetParameter " + name
            )

        setcfg("Core", "R4300Emulator", emumode)
        setcfg("Core", "EnableDebugger", emumode < 2)
        setcfg("Core", "DisableExtraMem", rdram_mb <= 4)
        setcfg("Core", "RandomizeInterrupt", False)
        setcfg("Core", "SaveSRAMPath", save_dir)
        setcfg("Core", "SaveStatePath", save_dir)
        setcfg("Core", "ScreenshotPath", save_dir)
        setcfg("Core", "OnScreenDisplay", False)

        with open(rom_path, "rb") as f:
            rom = f.read()
        self.rom_size = len(rom)
        self._rom_buf = C.create_string_buffer(rom, len(rom))
        self._check(core.CoreDoCommand(_CMD_ROM_OPEN, len(rom), self._rom_buf), "ROM_OPEN")

        self._plugins = []
        self.gfx = None
        if video:
            self.gfx = self._load_plugin("mupen64plus-video-angrylion-headless.so")
            self.gfx.harness_get_frame.restype = C.c_void_p
            setcfg("Video-AngrylionPlus", "NumWorkers", 0)
            self._check(core.CoreAttachPlugin(_PLUGIN_GFX, self.gfx._handle), "attach gfx")
        else:
            self._null_gfx = self._load_plugin("mupen64plus-video-null.so")
            self._check(
                core.CoreAttachPlugin(_PLUGIN_GFX, self._null_gfx._handle), "attach null gfx"
            )
        self.audio_path = os.path.abspath(audio) if audio else None
        self.audio_log: list[tuple[int, int, int, float, int]] = []
        self._audio = None
        if audio:
            self._audio = self._load_plugin("mupen64plus-audio-capture.so")
            self._audio.harness_audio_open.argtypes = [C.c_char_p]
            self._audio.harness_audio_window.restype = C.c_uint64
            self._audio.harness_audio_window.argtypes = [
                C.POINTER(C.c_uint32),
                C.POINTER(C.c_double),
                C.POINTER(C.c_int32),
            ]
            self._audio.harness_audio_frequency.restype = C.c_uint32
            self._audio.harness_audio_frequency.argtypes = [
                C.POINTER(C.c_uint32),
                C.POINTER(C.c_uint32),
            ]
            self._audio_raw = self.audio_path + ".raw"
            if self._audio.harness_audio_open(self._audio_raw.encode()) != 0:
                raise HarnessError("cannot write " + self._audio_raw)
            self._aw = (C.c_uint32(), C.c_double(), C.c_int32())
            self._check(
                core.CoreAttachPlugin(_PLUGIN_AUDIO, self._audio._handle), "attach audio capture"
            )
        else:
            self._check(core.CoreAttachPlugin(_PLUGIN_AUDIO, None), "attach dummy audio")
        self.input = self._load_plugin("mupen64plus-input-harness.so")
        for port, present in enumerate(controllers):
            self.input.harness_set_present(port, int(bool(present)), 1)
        self._check(core.CoreAttachPlugin(_PLUGIN_INPUT, self.input._handle), "attach input")
        self.rsp = self._load_plugin("mupen64plus-rsp-cxd4.so")
        setcfg("rsp-cxd4", "DisplayListToGraphicsPlugin", False)
        setcfg("rsp-cxd4", "AudioListToAudioPlugin", False)
        self._check(core.CoreAttachPlugin(_PLUGIN_RSP, self.rsp._handle), "attach rsp")

        self._cb_init = _DbgInitCb(self._on_dbg_init)
        self._cb_update = _DbgUpdateCb(self._on_dbg_update)
        self._cb_vi = _DbgViCb(self._on_vi)
        self._debugger = emumode < 2
        if self._debugger:
            self._check(
                core.DebugSetCallbacks(self._cb_init, self._cb_update, self._cb_vi),
                "DebugSetCallbacks",
            )
        else:
            # no debugger: use the frame callback to keep frame stepping working
            self._cb_frame = C.CFUNCTYPE(None, C.c_uint)(lambda n: self._on_vi())
            core.CoreDoCommand(15, 0, C.cast(self._cb_frame, C.c_void_p))
        self._cb_dma = _DmaCb(self._on_dma)
        self._log_dma = log_dma
        core.DebugSetDmaCallback(self._cb_dma)
        off = C.c_int(0)
        core.CoreDoCommand(_CMD_CORE_STATE_SET, _CORE_SPEED_LIMITER, C.byref(off))

        if pause_at_start and not self._debugger:
            raise HarnessError("pause_at_start needs emumode 0 or 1")
        self.probe_guard_ok = probe_guard_ok(self._guard)
        self._rdram = None
        self._thread = threading.Thread(target=self._run_core, name="m64p-core", daemon=True)
        self._thread.start()
        self._wait_stop(60)  # parked at the first VI (or before the first instruction)
        self._rdram = core.DebugMemGetPointer(_DBG_PTR_RDRAM)
        self._vi_regs = core.DebugMemGetPointer(_DBG_PTR_VI)
        self._pi_regs = core.DebugMemGetPointer(_DBG_PTR_PI)
        self.rdram_size = rdram_mb * 0x100000 if rdram_mb <= 4 else 0x800000
        self.rdram_view = (C.c_uint32 * (self.rdram_size // 4)).from_address(self._rdram)

    # --- lifecycle ----------------------------------------------------------
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self):
        if self._finished:
            return
        self._stop_request = "close"
        self.core.CoreDoCommand(_CMD_STOP, 0, None)
        self._frames_left = None
        self._stopped.clear()
        self._go.set()
        self._thread.join(20)
        self._finished = True
        try:
            self.core.CoreDoCommand(_CMD_ROM_CLOSE, 0, None)
            self.core.CoreShutdown()
        except Exception:
            pass
        if self._audio is not None:
            self._audio.harness_audio_open(None)
            self._finish_wav()

    def _finish_wav(self):
        """Raw capture -> WAV (16-bit stereo at the rate the game set)."""
        raw = self._audio_raw
        if not os.path.exists(raw):
            return
        rate = self._audio.harness_audio_frequency(None, None) or 32000
        size = os.path.getsize(raw)
        hdr = (
            b"RIFF"
            + struct.pack("<I", 36 + size)
            + b"WAVEfmt "
            + struct.pack("<IHHIIHH", 16, 1, 2, rate, rate * 4, 4, 16)
            + b"data"
            + struct.pack("<I", size)
        )
        with open(self.audio_path, "wb") as f, open(raw, "rb") as r:
            f.write(hdr)
            while True:
                chunk = r.read(1 << 20)
                if not chunk:
                    break
                f.write(chunk)
        os.remove(raw)

    def _load_plugin(self, name):
        lib = C.CDLL(os.path.join(self.emu_dir, name))
        self._check(
            lib.PluginStartup(C.c_void_p(self.core._handle), None, self._cb_debug),
            "PluginStartup " + name,
        )
        self._plugins.append(lib)
        return lib

    def _check(self, rc, what):
        if rc != 0:
            raise HarnessError(
                f"{what} failed with m64p_error {rc}; messages: {self.messages[-5:]}"
            )

    def _run_core(self):
        rc = self.core.CoreDoCommand(_CMD_EXECUTE, 0, None)
        self._exec_rc = rc
        self._reason = "exit"
        self._finished_core = True
        self._stopped.set()

    # --- callbacks (emulator thread) ---------------------------------------
    def _on_message(self, ctx, level, msg):
        if level > 3 and not self.verbose:
            return
        text = msg.decode("latin-1", "replace") if msg else ""
        if level == 3 and ("block recompiled" in text or text.startswith("NOTCOMPILED")):
            return
        self.messages.append((level, text))
        del self.messages[:-200]
        if self.verbose or level <= 1:
            print(f"[m64p:{level}] {text}", file=sys.stderr)

    def _on_state(self, ctx, param, value):
        if param in (_CORE_STATE_LOADCOMPLETE, _CORE_STATE_SAVECOMPLETE):
            self._state_ok = bool(value)
            self._state_done.set()

    def _on_dbg_init(self):
        self._rdram = self.core.DebugMemGetPointer(_DBG_PTR_RDRAM)
        if self._pause_at_start:
            self._park("init")
        self.core.DebugSetRunState(_RUN_RUNNING)

    def _park(self, reason):
        self._reason = reason
        self._stopped.set()
        self._go.wait()
        self._go.clear()

    def _on_vi(self):
        self.frame += 1
        if self._audio is not None:
            n, sq, pk = self._aw
            total = self._audio.harness_audio_window(C.byref(n), C.byref(sq), C.byref(pk))
            rms = (sq.value / (2 * n.value)) ** 0.5 if n.value else 0.0
            self.audio_log.append((self.frame, total, n.value, rms, pk.value))
        if self.frame_hook:
            self.frame_hook(self)
        if self._frames_left is not None:
            self._frames_left -= 1
            if self._frames_left <= 0:
                self._frames_left = None
                self._park("frames")
        script = self._input_script
        if script:
            keys = script.pop(self.frame, None)
            if keys is not None:
                for port, v in enumerate(keys):
                    if v is not None:
                        self.input.harness_set_keys(port, v & 0xFFFFFFFF)

    def _on_dbg_update(self, pc):
        try:
            flags = C.c_uint32(0)
            accessed = C.c_uint32(0)
            self.core.DebugBreakpointTriggeredBy(C.byref(flags), C.byref(accessed))
            stop = False
            if flags.value & BP_EXEC or (flags.value & (BP_READ | BP_WRITE)) == 0:
                ent = self._exec_bps.get(pc)
                if ent and ent[1]:
                    stop = bool(ent[1](self, pc))
                elif ent:
                    stop = True
            else:
                hit = False
                for lo, hi, fl, _idx, cb in self._mem_bps:
                    if lo <= accessed.value <= hi and (fl & flags.value):
                        hit = True
                        if cb:
                            stop |= bool(
                                cb(self, pc, accessed.value, "w" if flags.value & BP_WRITE else "r")
                            )
                        else:
                            stop = True
                if not hit:
                    stop = False
            if stop:
                self._park(("breakpoint", pc, accessed.value))
        finally:
            self.core.DebugSetRunState(_RUN_RUNNING)
            self.core.DebugStep()

    def _on_dma(self, cart, ram, length, pc, ra, sp):
        if self._log_dma:
            self.dma_log.append((self.frame, cart, ram, length, pc, ra, sp))
        if self.dma_hook:
            self.dma_hook(self, cart, ram, length, pc, ra, sp)

    # --- running ------------------------------------------------------------
    def _wait_stop(self, timeout):
        if not self._stopped.wait(timeout):
            raise HarnessError(f"emulator did not stop within {timeout}s (frame {self.frame})")
        if self._reason == "exit" and self._stop_request is None:
            raise HarnessError(
                f"core exited unexpectedly (rc={getattr(self, '_exec_rc', None)}); "
                f"messages: {self.messages[-8:]}"
            )
        return self._reason

    def _resume(self, timeout):
        self._stopped.clear()
        self._go.set()
        return self._wait_stop(timeout)

    def run_frames(self, n: int = 1, timeout: float | None = None):
        """Run until n more VI interrupts have happened, or until a breakpoint
        callback asks to stop. Returns 'frames' or ('breakpoint', pc, address)."""
        self._frames_left = n
        return self._resume(timeout or max(60.0, n * 2.0))

    def cont(self, max_frames: int = 36000, timeout: float | None = None):
        """Continue until a breakpoint stops, at most max_frames."""
        return self.run_frames(max_frames, timeout)

    # --- input --------------------------------------------------------------
    def set_keys(self, port: int, value: int):
        self.input.harness_set_keys(port, value & 0xFFFFFFFF)

    def press(self, buttons: int, port: int = 0, hold: int = 4, after: int = 10):
        """Hold buttons for `hold` frames, release, then run `after` frames."""
        self.set_keys(port, buttons)
        r = self.run_frames(hold)
        self.set_keys(port, 0)
        if after and r == "frames":
            r = self.run_frames(after)
        return r

    def schedule_input(self, script: dict[int, list[int | None]], relative: bool = True):
        """script maps frame -> [port0, port1, port2, port3] values (None keeps
        the port unchanged). Applied on the emulator thread at that frame."""
        base = self.frame if relative else 0
        for f, keys in script.items():
            self._input_script[base + f] = list(keys) + [None] * (4 - len(keys))

    # --- memory -------------------------------------------------------------
    def _off(self, addr: int, size: int) -> int:
        off = addr & 0x1FFFFFFF
        if off + size > self.rdram_size:
            raise HarnessError(f"address {addr:#x}+{size:#x} outside RDRAM")
        return off

    def read(self, addr: int, size: int) -> bytes:
        """Read RDRAM bytes in N64 (big-endian) order. addr may be KSEG0/1 or physical."""
        off = self._off(addr, size)
        lo, hi = off & ~3, (off + size + 3) & ~3
        a = array.array("I", C.string_at(self._rdram + lo, hi - lo))
        a.byteswap()
        return a.tobytes()[off - lo : off - lo + size]

    def write(self, addr: int, data: bytes):
        off = self._off(addr, len(data))
        lo, hi = off & ~3, (off + len(data) + 3) & ~3
        buf = bytearray(self.read(lo, hi - lo))
        buf[off - lo : off - lo + len(data)] = data
        a = array.array("I", bytes(buf))
        a.byteswap()
        C.memmove(self._rdram + lo, a.tobytes(), hi - lo)
        # tell the CPU core that code here may have changed
        self._invalidate(lo, hi - lo)

    def _invalidate(self, off, length):
        # DebugMemWrite32 goes through the core's write handlers, which
        # invalidate cached interpreter blocks. Rewrite the first word of
        # every 4 KiB page touched.
        page = off & ~0xFFF
        while page < off + length:
            a = max(page, off) & ~3
            v = self.rdram_view[a // 4]
            self.core.DebugMemWrite32(0x80000000 | a, v)
            page += 0x1000

    def read8(self, addr):
        return self.read(addr, 1)[0]

    def read16(self, addr):
        return struct.unpack(">H", self.read(addr, 2))[0]

    def read32(self, addr):
        return struct.unpack(">I", self.read(addr, 4))[0]

    def write8(self, addr, v):
        self.write(addr, bytes([v & 0xFF]))

    def write16(self, addr, v):
        self.write(addr, struct.pack(">H", v & 0xFFFF))

    def write32(self, addr, v):
        self.write(addr, struct.pack(">I", v & 0xFFFFFFFF))

    def dump_rdram(self, path: str):
        with open(path, "wb") as f:
            f.write(self.read(0, self.rdram_size))

    # --- CPU ----------------------------------------------------------------
    @property
    def pc(self) -> int:
        return C.c_uint32.from_address(self.core.DebugGetCPUDataPtr(_CPU_PC)).value

    def reg(self, name_or_index) -> int:
        i = REG_NAMES.index(name_or_index) if isinstance(name_or_index, str) else name_or_index
        return (C.c_int64 * 32).from_address(self.core.DebugGetCPUDataPtr(_CPU_REG))[i] & 0xFFFFFFFF

    def set_reg(self, name_or_index, value: int):
        i = REG_NAMES.index(name_or_index) if isinstance(name_or_index, str) else name_or_index
        v = value & 0xFFFFFFFF
        if v & 0x80000000:
            v -= 1 << 32
        (C.c_int64 * 32).from_address(self.core.DebugGetCPUDataPtr(_CPU_REG))[i] = v

    def regs(self) -> dict[str, int]:
        return {n: self.reg(i) for i, n in enumerate(REG_NAMES)}

    def cop0(self, index: int) -> int:
        return (C.c_uint32 * 32).from_address(self.core.DebugGetCPUDataPtr(_CPU_COP0))[index]

    # --- breakpoints --------------------------------------------------------
    def _add_bp(self, lo, hi, flags):
        if not self._debugger:
            raise HarnessError("breakpoints need emumode 0 or 1")
        bp = _Breakpoint(lo, hi, flags | BP_ENABLED)
        idx = self.core.DebugBreakpointCommand(_BKP_ADD_STRUCT, 0, C.byref(bp))
        if idx < 0:
            raise HarnessError("could not add breakpoint")
        return idx

    def add_exec_breakpoint(self, addr: int, callback=None):
        """callback(emu, pc) runs on the emulator thread just before the
        instruction executes; return True to stop run_frames()/cont() there.
        With no callback the emulator always stops."""
        self._exec_bps[addr] = (self._add_bp(addr, addr, BP_EXEC), callback)

    def add_mem_breakpoint(
        self, addr: int, size: int = 4, read: bool = False, write: bool = True, callback=None
    ):
        """callback(emu, pc, accessed_physical_address, 'r'|'w'); return True to stop.
        addr may be KSEG0/KSEG1 or physical (RDRAM or 0xA4xxxxxx I/O registers).
        The check is word-granular: the reported address is the aligned word."""
        fl = (BP_READ if read else 0) | (BP_WRITE if write else 0)
        phys = addr & 0x1FFFFFFF  # the core matches memory breakpoints on physical addresses
        idx = self._add_bp(phys, phys + size - 1, fl)
        self._mem_bps.append((phys, phys + size - 1, fl, idx, callback))

    def clear_breakpoints(self):
        n = len(self._exec_bps) + len(self._mem_bps)
        for i in reversed(range(n)):
            self.core.DebugBreakpointCommand(_BKP_REMOVE_IDX, i, None)
        self._exec_bps.clear()
        self._mem_bps.clear()

    # --- savestates ---------------------------------------------------------
    def _state_cmd(self, cmd, path):
        self._state_done.clear()
        p = os.path.abspath(path).encode()
        self._check(self.core.CoreDoCommand(cmd, 1, C.c_char_p(p)), "state command")
        for _ in range(4):  # the job runs at the next interrupt check
            self.run_frames(1)
            if self._state_done.wait(0.05):
                break
        self._state_done.wait(10)  # saving finishes on a worker thread
        if not self._state_done.is_set() or not self._state_ok:
            raise HarnessError(f"savestate command on {path} failed: {self.messages[-3:]}")

    def save_state(self, path: str):
        """Writes a mupen64plus savestate. Advances emulation by one or two frames."""
        self._state_cmd(_CMD_STATE_SAVE, path)

    def load_state(self, path: str):
        self._state_cmd(_CMD_STATE_LOAD, path)

    def reset(self, hard: bool = False):
        self.core.CoreDoCommand(_CMD_RESET, 1 if hard else 0, None)

    # --- video --------------------------------------------------------------
    def vi_reg(self, index: int) -> int:
        return (C.c_uint32 * 14).from_address(self._vi_regs)[index]

    def frame_rgba(self):
        """(width, height, rgba_bytes) of the last frame the VI produced, or None."""
        if self.gfx is None:
            return None
        w, h, ho, n = C.c_uint32(), C.c_uint32(), C.c_uint32(), C.c_uint32()
        p = self.gfx.harness_get_frame(C.byref(w), C.byref(h), C.byref(ho), C.byref(n))
        if not p or not w.value or not h.value:
            return None
        self._height_out = ho.value
        return w.value, h.value, C.string_at(p, w.value * h.value * 4)

    def screenshot(self, path: str) -> bool:
        """Save the last displayed frame as PNG. Returns False if nothing was drawn yet."""
        fr = self.frame_rgba()
        if fr is None:
            return False
        w, h, px = fr
        rep = 2 if self._height_out >= 2 * h else 1  # non-interlaced modes: double the lines
        rows = bytearray()
        for y in range(h):
            row = bytearray(px[y * w * 4 : (y + 1) * w * 4])
            row[3::4] = b"\xff" * w
            rows += (b"\x00" + row) * rep
        h *= rep

        def chunk(tag, data):
            return (
                struct.pack(">I", len(data))
                + tag
                + data
                + struct.pack(">I", zlib.crc32(tag + data))
            )

        png = (
            b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(bytes(rows), 6))
            + chunk(b"IEND", b"")
        )
        with open(path, "wb") as f:
            f.write(png)
        return True

    def frame_hash(self) -> str | None:
        import hashlib

        fr = self.frame_rgba()
        return hashlib.sha1(fr[2]).hexdigest() if fr else None

    # --- audio --------------------------------------------------------------
    @property
    def audio_rate(self) -> int:
        return self._audio.harness_audio_frequency(None, None) if self._audio is not None else 0

    def audio_rms(self, lo: int, hi: int) -> float:
        """RMS (16-bit units, both channels) of what was played in frames lo..hi-1."""
        sq = n = 0.0
        for fr, _t, k, rms, _p in self.audio_log:
            if lo <= fr < hi:
                sq += rms * rms * k
                n += k
        return (sq / n) ** 0.5 if n else 0.0

    def write_audio_log(self, path: str, since_frame: int = 0):
        """Tab-separated, one row per video frame: frame, sample frames played
        so far (offset into the WAV), played this frame, RMS, peak."""
        with open(path, "w") as f:
            f.write("frame\tsample\tn\trms\tpeak\n")
            for fr, total, k, rms, pk in self.audio_log:
                if fr >= since_frame:
                    f.write(f"{fr}\t{total}\t{k}\t{rms:.1f}\t{pk}\n")

    # --- call log -------------------------------------------------------------
    def trace_calls(
        self,
        addr: int,
        name: str,
        regs=("a0", "a1", "a2", "a3"),
        expect=None,
        log: list | None = None,
        extra=None,
    ):
        """Log every execution of `addr` (a function entry) as
        (frame, name, {reg: value}, ra) in `self.call_log` (or `log`).
        expect: the instruction word that must be at addr (the RAM is shared by
        two engines; a call is only logged when the expected code is there).
        extra(emu) -> dict adds fields."""
        if not hasattr(self, "call_log"):
            self.call_log = []
        dest = self.call_log if log is None else log

        def cb(e, pc):
            if expect is not None and e.read32(addr) != expect:
                return False
            rec = {"frame": e.frame, "fn": name, "ra": e.reg("ra")}
            for r in regs:
                rec[r] = e.reg(r)
            if extra:
                rec.update(extra(e))
            dest.append(rec)
            return False

        self.add_exec_breakpoint(addr, cb)

    # --- DMA log ------------------------------------------------------------
    def write_dma_log(self, path: str, since: int = 0):
        """Tab-separated: frame, cart offset, RAM address, length, pc, ra, sp."""
        with open(path, "w") as f:
            f.write("frame\tcart\tram\tlen\tpc\tra\tsp\n")
            for fr, cart, ram, ln, pc, ra, sp in self.dma_log[since:]:
                f.write(
                    f"{fr}\t{cart & 0x0FFFFFFF:#010x}\t{ram:#010x}\t{ln:#x}"
                    f"\t{pc:#010x}\t{ra:#010x}\t{sp:#010x}\n"
                )


def _main(argv):
    import argparse

    ap = argparse.ArgumentParser(description="Boot a ROM headless, run frames, save screenshots.")
    ap.add_argument("rom")
    ap.add_argument("--emu-dir")
    ap.add_argument("--frames", type=int, default=600)
    ap.add_argument("--shot-every", type=int, default=0, help="save a PNG every N frames")
    ap.add_argument("--out", default=".", help="directory for screenshots and logs")
    ap.add_argument("--dma-log", action="store_true")
    ap.add_argument("--no-video", action="store_true")
    ap.add_argument("--rdram-mb", type=int, default=8)
    ap.add_argument("--audio", action="store_true", help="write audio.wav and audio.tsv")
    a = ap.parse_args(argv)
    os.makedirs(a.out, exist_ok=True)
    t0 = time.time()
    with Emulator(
        a.rom,
        a.emu_dir,
        video=not a.no_video,
        rdram_mb=a.rdram_mb,
        audio=os.path.join(a.out, "audio.wav") if a.audio else None,
    ) as emu:
        step = a.shot_every or a.frames
        while emu.frame < a.frames:
            emu.run_frames(min(step, a.frames - emu.frame))
            if not a.no_video:
                emu.screenshot(os.path.join(a.out, f"frame{emu.frame:06d}.png"))
        dt = time.time() - t0
        print(
            f"{emu.frame} frames in {dt:.1f}s ({emu.frame / dt:.1f} fps), {len(emu.dma_log)} DMAs"
        )
        if a.dma_log:
            emu.write_dma_log(os.path.join(a.out, "dma.tsv"))
        if a.audio:
            emu.write_audio_log(os.path.join(a.out, "audio.tsv"))


if __name__ == "__main__":
    _main(sys.argv[1:])
