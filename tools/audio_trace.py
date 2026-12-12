#!/usr/bin/env python3
"""Sound logging for harness runs: what each engine asked its audio driver to
play, frame by frame, next to what the audio interface actually played.

    from audio_trace import AudioTrace
    emu = Emulator(rom, emu_dir, audio="/tmp/x/run.wav")    # WAV + per-frame RMS
    at = AudioTrace(emu)                                     # exec breakpoints below
    ...
    at.write("/tmp/x", "run")      # run_calls.tsv, run_audio.tsv, run_summary.json

Breakpoints (function entries; each is logged only when the expected first
instruction word of that engine is in RAM, because both engines use the same
addresses):

Stadium 2 (addresses found by disassembly, docs/findings/audio.md):
  0x80027BD4 sfx request (a0 = sound id; every play-sound wrapper of the game
             and the mini-game modules funnels here; a1 = channel/slot)
  0x80021ED8 play background music by the game's music id (a0); sequence =
             table[id] + 39 (e.g. id 0x48 -> sequence 111, the menu music)
  0x800226C0 play music by the game's own music id (a0), mapped to a sequence
  0x80025294 start a background-music sequence (a0 = sequence number)
  0x800186B8 audio command queue (a0 = command word, *a1 = argument); command
             0x82PPSS00 starts sequence SS on player PP, 0x83PP0000 stops
             player PP (argument = fade frames), 0x41.. volume, etc.
Stadium 1 (names from the pret/pokestadium decompilation):
  0x80048B90 game sound effect (a0 = id)
  0x8004B1CC game song (a0 = id)
  0x8004B9C4 music fade-out (a0 = frames)
  0x80038F30 MusLoadSong, 0x80039A7C MusLoadSongWithFade,
  0x80039024 MusStartSoundEffect (a2 = sample number), 0x80039940 MusStopAllSongs

Nothing here contains game data.
"""

from __future__ import annotations

import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
# pc of libultra's raw PI DMA routine in each engine (harness.md): tells
# which engine made a cartridge read in the harness DMA log.
DMA_PC = {0x8007D280: "s2", 0x8005EBF0: "s1"}

# (address, engine, name, expected first word, registers to log)
POINTS = [
    (0x80027BD4, "s2", "s2_sfx", 0x27BDFFE8, ("a0", "a1")),
    (0x800186B8, "s2", "s2_audio_cmd", 0x3C068012, ("a0", "a1")),
    (0x80021ED8, "s2", "s2_bgm", 0x27BDFFC8, ("a0",)),
    (0x800226C0, "s2", "s2_music", 0x27BDFFD8, ("a0",)),
    (0x80025294, "s2", "s2_bgm_seq", 0x27BDFFE0, ("a0", "a1", "a2")),
    (0x80048B90, "s1", "s1_sfx", 0x27BDFFD0, ("a0",)),
    (0x8004B1CC, "s1", "s1_song", 0x27BDFFD0, ("a0",)),
    (0x8004B9C4, "s1", "s1_music_fade", 0x27BDFFD8, ("a0",)),
    (0x80038F30, "s1", "MusLoadSong", 0x27BDFFD8, ("a0", "a1")),
    (0x80039A7C, "s1", "MusLoadSongWithFade", 0x27BDFFD0, ("a0", "a1", "a2")),
    (0x80039024, "s1", "MusStartSoundEffect", 0x27BDFFD0, ("a0", "a1", "a2", "a3")),
    (0x80039940, "s1", "MusStopAllSongs", 0x27BDFFB8, ()),
]

S2_CMD_NAMES = {
    0x82: "seq_start",
    0x83: "seq_stop",
    0x41: "player_fade_volume",
    0x46: "seqplayer_io",
    0x47: "player_tempo",
    0x48: "player_transpose",
    0x49: "player_tempo_change",
    0x4A: "player_fade_to",
    0x4B: "player_fade_in",
    0xF0: "sound_mode",
    0xF1: "mute",
    0xF2: "unmute",
    0xF8: "stop_sfx",
    0xF9: "reset",
    0x81: "sync_load_seq_parts",
    0x84: "async_load_font",
    0x85: "async_load_sample_bank",
    0x86: "async_load_seq",
}


def describe(rec: dict) -> str:
    fn = rec["fn"]
    if fn == "s2_audio_cmd":
        cmd = rec["a0"]
        op = cmd >> 24
        name = S2_CMD_NAMES.get(op, "op%02X" % op)
        if op == 0x82:
            return "seq_start player %d seq %d (arg %d)" % (
                cmd >> 16 & 0xFF,
                cmd >> 8 & 0xFF,
                rec.get("arg", 0),
            )
        if op == 0x83:
            return "seq_stop player %d (fade %d)" % (cmd >> 16 & 0xFF, rec.get("arg", 0))
        return "%s %08X arg %08X" % (name, cmd, rec.get("arg", 0))
    if fn == "s2_bgm":
        return "bgm id %#x" % rec["a0"]
    if fn == "s2_music":
        return "music id %d" % rec["a0"]
    if fn == "s2_bgm_seq":
        return "bgm seq %d (a1 %d a2 %d)" % (rec["a0"], rec["a1"], rec["a2"])
    if fn == "s2_sfx":
        return "sfx %04X slot %d" % (rec["a0"] & 0xFFFF, rec["a1"] & 0xFF)
    if fn in ("s1_sfx", "s1_song", "s1_music_fade"):
        return "%s %#x" % (fn[3:], rec["a0"])
    return " ".join("%s=%08X" % (r, rec[r]) for r in ("a0", "a1", "a2", "a3") if r in rec)


class AudioTrace:
    def __init__(
        self,
        emu,
        points=POINTS,
        engines=("s1", "s2"),
        rom_path: str | None = None,
        manifest: dict | None = None,
    ):
        """rom_path (and the build's manifest): the ROM being run; with it
        write() also classifies the cartridge reads (audio_reads) and writes
        NAME_dma.tsv."""
        self.emu = emu
        self.rom_path = rom_path
        self.manifest = manifest
        self.log: list[dict] = []
        self.marks: list[tuple[int, str]] = []
        self.points = [p for p in points if p[1] in engines]
        self.install()

    def install(self):
        """(Re)install the breakpoints, e.g. after emu.clear_breakpoints()."""
        emu = self.emu
        for addr, _eng, name, word, regs in self.points:
            extra = None
            if name == "s2_audio_cmd":

                def extra(e):
                    return {"arg": e.read32(e.reg("a1"))}

            emu.trace_calls(addr, name, regs=regs, expect=word, log=self.log, extra=extra)

    def mark(self, text: str):
        """A labelled point in the logs (the test's own milestones)."""
        self.marks.append((self.emu.frame, text))

    def events(self, lo: int = 0, hi: int = 1 << 30, fn=None):
        return [r for r in self.log if lo <= r["frame"] < hi and (fn is None or r["fn"] == fn)]

    def audio_reads(
        self, rom_path: str, manifest: dict | None = None, reclaim_json: str | None = None
    ) -> dict:
        """Classify the emulator's cartridge DMA log.  Stadium 2's reads
        (told apart by the DMA routine's pc) are counted per Stadium 2 audio
        unit (fonts, sample banks, sequences, from the ROM's own tables, which
        the combined ROM keeps at Stadium 2's offsets).  A Stadium 2 read that
        lands on Stadium 1 data (a manifest region named "s1:...") or on a
        reclaimed span (tier A of s2_reclaim.json) the builder left unused is
        listed in s2_reads_in_reclaimed: it got the wrong bytes.  The builder's
        own art in reclaimed space is read legitimately and not listed."""
        import rom_units

        with open(rom_path, "rb") as f:
            rom = f.read()
        if rom[:4] != b"\x80\x37\x12\x40":
            sys.path.insert(0, os.path.join(HERE, ".."))
            from builder.rom import to_z64  # any byte order

            rom = to_z64(rom)
        aud = rom_units.s2_audio(rom)
        units = []
        for kind in ("fonts", "banks", "seqs"):
            for e in aud[kind]:
                if e["size"]:
                    units.append((e["start"], e["end"], "%s %d" % (kind[:-1], e["index"])))
        units.sort()
        if reclaim_json is None:
            reclaim_json = os.path.join(HERE, "..", "tables", "s2_reclaim.json")
        reclaim = []
        if os.path.exists(reclaim_json):
            with open(reclaim_json) as f:
                reclaim = [
                    (int(x["start"], 16), int(x["end"], 16), x["what"])
                    for x in json.load(f)["spans"]
                    if x["tier"] == "A"
                ]
        regions = [
            (int(r["start"], 16), int(r["end"], 16), r["name"])
            for r in (manifest or {}).get("regions", [])
        ]
        wrong = [(a, b, "Stadium 1 data " + n) for a, b, n in regions if n.startswith("s1:")]
        for a, b, what in reclaim:  # reclaimed, and nothing of ours placed there
            cuts = sorted((max(a, ra), min(b, rb)) for ra, rb, _n in regions if ra < b and rb > a)
            p = a
            for ca, cb in cuts + [(b, b)]:
                if ca > p:
                    wrong.append((p, ca, "unused reclaimed " + what))
                p = max(p, cb)
        per, bad = {}, []
        for fr, cart, _ram, ln, pc, _ra, _sp in self.emu.dma_log:
            if DMA_PC.get(pc) != "s2":
                continue
            off = cart & 0x0FFFFFFF
            for a, b, what in wrong:
                if off < b and off + ln > a:
                    bad.append({"frame": fr, "rom": "%#x" % off, "len": ln, "span": what})
            other = next((n for a, b, n in regions if a <= off < b and n != "s2"), None)
            if other is not None:  # the builder's art or Stadium 1 data
                d = per.setdefault("[%s]" % other.split(":")[0], [0, 0, fr, fr])
                d[0] += 1
                d[1] += ln
                d[3] = fr
                continue
            for a, b, what in units:
                if a <= off < b:
                    d = per.setdefault(what, [0, 0, fr, fr])
                    d[0] += 1
                    d[1] += ln
                    d[3] = fr
                    break
        return {
            "s2_audio_units": {
                k: {"reads": v[0], "bytes": v[1], "first": v[2], "last": v[3]}
                for k, v in sorted(per.items())
            },
            "s2_reads_in_reclaimed": bad,
        }

    def write(self, out: str, name: str):
        """NAME_calls.tsv (frame, function, description, ra), NAME_audio.tsv
        (per-frame RMS, if the emulator captures audio), NAME_summary.json."""
        rows = [(r["frame"], 0, r["fn"], describe(r), "%08X" % r["ra"]) for r in self.log]
        rows += [(f, 1, "mark", t, "") for f, t in self.marks]
        rows.sort()
        with open(os.path.join(out, name + "_calls.tsv"), "w") as f:
            f.write("frame\tfn\twhat\tra\n")
            for fr, _k, fn, what, ra in rows:
                f.write(f"{fr}\t{fn}\t{what}\t{ra}\n")
        summary = {"calls": {}, "marks": self.marks}
        for r in self.log:
            summary["calls"][r["fn"]] = summary["calls"].get(r["fn"], 0) + 1
        if getattr(self.emu, "audio_path", None):
            self.emu.write_audio_log(os.path.join(out, name + "_audio.tsv"))
            summary["wav"] = self.emu.audio_path
            summary["rate"] = self.emu.audio_rate
            summary["silent_frames"] = sum(1 for x in self.emu.audio_log if x[2] and x[3] < 1.0)
            summary["frames"] = len(self.emu.audio_log)
        if getattr(self, "rom_path", None):
            summary.update(self.audio_reads(self.rom_path, self.manifest))
            self.emu.write_dma_log(os.path.join(out, name + "_dma.tsv"))
        with open(os.path.join(out, name + "_summary.json"), "w") as f:
            json.dump(summary, f, indent=1)
        return summary
