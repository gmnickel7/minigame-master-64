"""The Minigame Master 64 patcher window (Tk, standard library only).

Everything is drawn on one canvas so the look is the same on every Windows
version and scales cleanly on high-DPI screens.  The work happens in
patcher/core.py on a worker thread; this file only draws and routes clicks.
"""

from __future__ import annotations

import contextlib
import json
import math
import os
import queue
import subprocess
import sys
import threading
import tkinter as tk
import tkinter.font as tkfont
from pathlib import Path
from tkinter import filedialog, messagebox

from . import core

# Unscaled layout size; everything is multiplied by the DPI scale.
W, H = 760, 668

C = {
    "bg_top": (10, 20, 66),
    "bg_bottom": (24, 56, 150),
    "card": "#132463",
    "card_edge": "#2b4bb0",
    "shadow": "#070f33",
    "text": "#ffffff",
    "muted": "#a8b8ec",
    "faint": "#7184c4",
    "accent": "#ffd23f",
    "accent_hover": "#ffe27a",
    "accent_text": "#0b1640",
    "ok": "#43e08a",
    "bad": "#ff6b6b",
    "warn": "#ffb347",
    "button": "#1d3487",
    "button_hover": "#28449f",
    "button_edge": "#5675d8",
    "disabled": "#2a3a78",
    "disabled_text": "#6f80bd",
    "track": "#0c1849",
    "outline": "#081036",
}

ROM_FILETYPES = [("N64 ROMs", "*.z64 *.v64 *.n64 *.rom *.bin"), ("All files", "*.*")]


# --- small drawing helpers ------------------------------------------------------


def rounded_points(x1, y1, x2, y2, r, steps=10):
    """Outline of a rounded rectangle with sampled quarter circles (no splines,
    so straight edges stay perfectly straight)."""
    r = max(0.0, min(r, (x2 - x1) / 2, (y2 - y1) / 2))
    pts = []
    for cx, cy, start in (
        (x2 - r, y1 + r, -90),
        (x2 - r, y2 - r, 0),
        (x1 + r, y2 - r, 90),
        (x1 + r, y1 + r, 180),
    ):
        for i in range(steps + 1):
            a = math.radians(start + 90 * i / steps)
            pts += [cx + r * math.cos(a), cy + r * math.sin(a)]
    return pts


def pick_family(candidates, fallback="TkDefaultFont"):
    families = {f.lower(): f for f in tkfont.families()}
    for name in candidates:
        if name.lower() in families:
            return families[name.lower()]
    return fallback


def elide_middle(text: str, font: tkfont.Font, width: int) -> str:
    if font.measure(text) <= width:
        return text
    left, right = text[: len(text) // 2], text[len(text) // 2 :]
    while left and right and font.measure(left + "…" + right) > width:
        if len(left) >= len(right):
            left = left[:-1]
        else:
            right = right[1:]
    return left + "…" + right


class Button:
    """A rounded canvas button: primary (yellow) or secondary (outlined)."""

    def __init__(self, ui, x, y, w, h, text, command, primary=False, font=None, tag=None):
        self.ui, self.cv, self.command, self.primary = ui, ui.cv, command, primary
        s = ui.s
        self.tag = tag or f"btn{id(self)}"
        self.box = (x * s, y * s, (x + w) * s, (y + h) * s)
        self.enabled, self.hover, self.visible = True, False, True
        self.shape = self.cv.create_polygon(
            rounded_points(*self.box, min(h / 2, 12) * s),
            width=max(1, round(1.5 * s)),
            tags=(self.tag,),
        )
        self.label = self.cv.create_text(
            (self.box[0] + self.box[2]) / 2,
            (self.box[1] + self.box[3]) / 2,
            text=text,
            font=font or ui.f_button,
            tags=(self.tag,),
        )
        self.cv.tag_bind(self.tag, "<Enter>", lambda e: self._set_hover(True))
        self.cv.tag_bind(self.tag, "<Leave>", lambda e: self._set_hover(False))
        self.cv.tag_bind(self.tag, "<ButtonRelease-1>", self._click)
        self._paint()

    def _set_hover(self, on):
        self.hover = on
        self.cv.configure(cursor="hand2" if on and self.enabled else "")
        self._paint()

    def _click(self, _event):
        if self.enabled and self.visible:
            self.command()

    def _paint(self):
        if not self.enabled:
            fill, edge, fg = C["disabled"], C["disabled"], C["disabled_text"]
        elif self.primary:
            fill = C["accent_hover"] if self.hover else C["accent"]
            edge, fg = fill, C["accent_text"]
        else:
            fill = C["button_hover"] if self.hover else C["button"]
            edge, fg = C["button_edge"], C["text"]
        self.cv.itemconfigure(self.shape, fill=fill, outline=edge)
        self.cv.itemconfigure(self.label, fill=fg)

    def set_enabled(self, on):
        self.enabled = on
        self._paint()

    def set_text(self, text):
        self.cv.itemconfigure(self.label, text=text)

    def show(self, on):
        self.visible = on
        self.cv.itemconfigure(self.tag, state="normal" if on else "hidden")


class StatusIcon:
    """Empty ring, spinner, check or cross."""

    def __init__(self, ui, cx, cy, r):
        self.ui, self.cv, s = ui, ui.cv, ui.s
        self.cx, self.cy, self.r = cx * s, cy * s, r * s
        self.items = []
        self.angle = 0
        self.spinning = False
        self.set("empty")

    def _clear(self):
        for item in self.items:
            self.cv.delete(item)
        self.items = []

    def set(self, kind):
        self._clear()
        self.spinning = kind == "busy"
        cx, cy, r, s = self.cx, self.cy, self.r, self.ui.s
        box = (cx - r, cy - r, cx + r, cy + r)
        lw = max(2, round(2.2 * s))
        if kind == "empty":
            self.items.append(self.cv.create_oval(*box, outline=C["faint"], width=lw, dash=(3, 3)))
        elif kind == "busy":
            self.items.append(self.cv.create_oval(*box, outline=C["track"], width=lw))
            self.items.append(
                self.cv.create_arc(
                    *box, start=self.angle, extent=100, style="arc", outline=C["accent"], width=lw
                )
            )
            self._spin()
        elif kind == "ok":
            self.items.append(self.cv.create_oval(*box, fill=C["ok"], outline=C["ok"]))
            self.items.append(
                self.cv.create_line(
                    cx - r * 0.45,
                    cy + r * 0.02,
                    cx - r * 0.1,
                    cy + r * 0.38,
                    cx + r * 0.48,
                    cy - r * 0.35,
                    fill=C["card"],
                    width=lw + 1,
                    capstyle="round",
                    joinstyle="round",
                )
            )
        elif kind in ("bad", "warn"):
            color = C["bad"] if kind == "bad" else C["warn"]
            self.items.append(self.cv.create_oval(*box, fill=color, outline=color))
            d = r * 0.36
            for a, b in (((-d, -d), (d, d)), ((-d, d), (d, -d))):
                self.items.append(
                    self.cv.create_line(
                        cx + a[0],
                        cy + a[1],
                        cx + b[0],
                        cy + b[1],
                        fill=C["card"],
                        width=lw + 1,
                        capstyle="round",
                    )
                )

    def _spin(self):
        if not self.spinning or len(self.items) < 2:
            return
        self.angle = (self.angle - 12) % 360
        self.cv.itemconfigure(self.items[1], start=self.angle)
        self.cv.after(30, self._spin)


# --- the window ------------------------------------------------------------------


class PatcherApp:
    SLOT_SUB = {core.SLOT_S1: "USA · version 1.0", core.SLOT_S2: "USA"}

    def __init__(self, root: tk.Tk):
        self.root = root
        self.queue: queue.Queue = queue.Queue()
        self.log_lines: list[str] = []
        self.checks: dict[str, core.RomCheck | None] = {core.SLOT_S1: None, core.SLOT_S2: None}
        self.checking: dict[str, bool] = {core.SLOT_S1: False, core.SLOT_S2: False}
        self.out_path: Path | None = None
        self.out_chosen = False
        self.result: core.BuildResult | None = None
        self.state = "idle"  # idle, building, done, failed
        self.progress, self.progress_target = 0.0, 0.0
        self.settings = core.load_settings()
        self.details: tk.Toplevel | None = None
        self.details_text: tk.Text | None = None

        self.s = self._scale()
        self._fonts()
        root.title(core.APP_NAME + " Patcher")
        root.configure(bg=C["shadow"])
        root.resizable(False, False)
        sw, sh = round(W * self.s), round(H * self.s)
        x = max(0, (root.winfo_screenwidth() - sw) // 2)
        y = max(0, (root.winfo_screenheight() - sh) // 3)
        root.geometry(f"{sw}x{sh}+{x}+{y}")
        self.cv = tk.Canvas(root, width=sw, height=sh, highlightthickness=0, bd=0, bg=C["shadow"])
        self.cv.pack(fill="both", expand=True)
        self.drop_enabled = enable_file_drop(self.cv, self._dropped)
        self._draw()
        self.log(f"{core.APP_NAME} Patcher {core.version()}")
        try:
            self.log("Payloads: " + core.setup_payloads())
        except Exception as exc:  # damaged bundle: say so, keep the window
            self.log(f"Payload problem: {exc}")
            self._fail(str(exc))
        root.after(40, self._poll)
        root.after(60, self._animate)
        root.after(100, self._restore_inputs)

    # scale and fonts
    def _scale(self) -> float:
        try:
            dpi = self.root.winfo_fpixels("1i")
        except tk.TclError:
            dpi = 96.0
        s = max(1.0, min(3.0, round(dpi / 96.0 * 4) / 4))
        # Never larger than the screen.
        while s > 1.0 and (
            W * s > self.root.winfo_screenwidth() * 0.95
            or H * s > self.root.winfo_screenheight() * 0.9
        ):
            s -= 0.25
        return s

    def _fonts(self):
        ui = pick_family(["Segoe UI", "Helvetica Neue", "Inter", "DejaVu Sans", "Arial"])
        heavy = pick_family(["Segoe UI Black", "Arial Black", "Segoe UI", "DejaVu Sans"], ui)
        semi = pick_family(["Segoe UI Semibold", "Segoe UI", "DejaVu Sans"], ui)
        mono = pick_family(
            ["Cascadia Mono", "Consolas", "DejaVu Sans Mono", "Courier New"], "TkFixedFont"
        )
        px = lambda n: -round(n * self.s)  # noqa: E731  (pixel sizes, scaled)
        self.f_title = tkfont.Font(family=heavy, size=px(34), weight="bold", slant="italic")
        self.f_kicker = tkfont.Font(family=semi, size=px(12), weight="bold")
        self.f_sub = tkfont.Font(family=ui, size=px(14))
        self.f_card = tkfont.Font(family=semi, size=px(17), weight="bold")
        self.f_cardsub = tkfont.Font(family=ui, size=px(13))
        self.f_status = tkfont.Font(family=semi, size=px(14), weight="bold")
        self.f_small = tkfont.Font(family=ui, size=px(12))
        self.f_button = tkfont.Font(family=semi, size=px(14), weight="bold")
        self.f_big = tkfont.Font(family=heavy, size=px(19), weight="bold")
        self.f_badge = tkfont.Font(family=heavy, size=px(15), weight="bold")
        self.f_link = tkfont.Font(family=ui, size=px(12), underline=True)
        self.f_mono = tkfont.Font(family=mono, size=px(12))

    # static drawing
    def _draw(self):
        s, cv = self.s, self.cv
        sw, sh = round(W * s), round(H * s)
        steps = 64
        (r1, g1, b1), (r2, g2, b2) = C["bg_top"], C["bg_bottom"]
        for i in range(steps):
            t = i / (steps - 1)
            color = "#%02x%02x%02x" % (
                round(r1 + (r2 - r1) * t),
                round(g1 + (g2 - g1) * t),
                round(b1 + (b2 - b1) * t),
            )
            cv.create_rectangle(
                0, sh * i / steps, sw, sh * (i + 1) / steps + 1, fill=color, outline=""
            )

        # header
        cx = sw / 2
        cv.create_text(
            cx,
            36 * s,
            text="POKÉMON STADIUM  +  POKÉMON STADIUM 2",
            font=self.f_kicker,
            fill=C["accent"],
        )
        self._outlined_text(cx, 78 * s, "MINIGAME MASTER 64", self.f_title)
        sub = (
            "Drop your ROM files on this window, or choose them below."
            if self.drop_enabled
            else "Choose your two ROM files below."
        )
        self.sub_id = cv.create_text(cx, 120 * s, text=sub, font=self.f_sub, fill=C["muted"])

        # cards
        self.cards = {}
        self.cards[core.SLOT_S1] = self._rom_card(core.SLOT_S1, 1, 148)
        self.cards[core.SLOT_S2] = self._rom_card(core.SLOT_S2, 2, 262)
        self._output_card(376)

        # build area
        self.build_btn = Button(
            self, W / 2 - 160, 498, 320, 60, "BUILD ROM", self._build, primary=True, font=self.f_big
        )
        self.build_btn.set_enabled(False)
        self.hint_id = cv.create_text(
            cx, 580 * s, text="Choose both ROMs to continue.", font=self.f_small, fill=C["muted"]
        )
        # progress (hidden until building)
        x1, x2 = (W / 2 - 230) * s, (W / 2 + 230) * s
        self.bar_box = (x1, 518 * s, x2, 532 * s)
        self.bar_track = cv.create_polygon(
            rounded_points(*self.bar_box, 7 * s),
            fill=C["track"],
            outline=C["card_edge"],
            state="hidden",
        )
        self.bar_fill = cv.create_polygon(
            rounded_points(x1, self.bar_box[1], x1 + 1, self.bar_box[3], 7 * s),
            fill=C["accent"],
            outline="",
            state="hidden",
        )
        self.bar_text = cv.create_text(
            cx, 556 * s, text="", font=self.f_status, fill=C["text"], state="hidden"
        )
        # result (hidden until done/failed)
        self.result_icon = StatusIcon(self, W / 2, 506, 12)
        self.result_icon._clear()
        self.result_title = cv.create_text(
            cx, 506 * s, anchor="w", text="", font=self.f_card, fill=C["text"], state="hidden"
        )
        self.result_detail = cv.create_text(
            cx,
            533 * s,
            text="",
            font=self.f_small,
            fill=C["muted"],
            state="hidden",
            justify="center",
            width=(W - 120) * s,
        )
        self.show_btn = Button(
            self, W / 2 - 200, 556, 190, 40, "Show in folder", self._show_in_folder
        )
        self.again_btn = Button(self, W / 2 + 10, 556, 190, 40, "Build again", self._reset)
        self.retry_btn = Button(self, W / 2 - 95, 556, 190, 40, "Try again", self._reset)
        for b in (self.show_btn, self.again_btn, self.retry_btn):
            b.show(False)

        # footer
        cv.create_line(40 * s, 614 * s, (W - 40) * s, 614 * s, fill=C["card_edge"])
        cv.create_text(
            40 * s,
            641 * s,
            anchor="w",
            font=self.f_small,
            fill=C["faint"],
            text="No game data is included. Everything comes from your own ROM "
            "files and stays on this PC.",
        )
        self.details_link = cv.create_text(
            (W - 40) * s,
            641 * s,
            anchor="e",
            text=f"v{core.version()}  ·  Details",
            font=self.f_link,
            fill=C["muted"],
            tags=("link",),
        )
        cv.tag_bind("link", "<ButtonRelease-1>", lambda e: self._open_details())
        cv.tag_bind("link", "<Enter>", lambda e: cv.configure(cursor="hand2"))
        cv.tag_bind("link", "<Leave>", lambda e: cv.configure(cursor=""))

    def _outlined_text(self, x, y, text, font):
        o = max(2, round(2.5 * self.s))
        for dx in (-o, 0, o):
            for dy in (-o, 0, o):
                if dx or dy:
                    self.cv.create_text(x + dx, y + dy + o, text=text, font=font, fill=C["outline"])
        self.cv.create_text(x, y + round(1.5 * self.s), text=text, font=font, fill=C["accent"])
        self.cv.create_text(x, y, text=text, font=font, fill=C["text"])

    def _card(self, y, h):
        s = self.s
        x1, x2 = 40 * s, (W - 40) * s
        self.cv.create_polygon(
            rounded_points(x1, (y + 4) * s, x2, (y + h + 4) * s, 16 * s),
            fill=C["shadow"],
            outline="",
        )
        self.cv.create_polygon(
            rounded_points(x1, y * s, x2, (y + h) * s, 16 * s),
            fill=C["card"],
            outline=C["card_edge"],
            width=max(1, round(s)),
        )

    def _badge(self, x, y, n):
        s = self.s
        r = 15 * s
        self.cv.create_oval(
            x * s - r, y * s - r, x * s + r, y * s + r, fill=C["accent"], outline=""
        )
        self.cv.create_text(
            x * s, y * s + round(s), text=str(n), font=self.f_badge, fill=C["accent_text"]
        )

    def _rom_card(self, slot, n, y):
        s, cv = self.s, self.cv
        h = 100
        self._card(y, h)
        self._badge(76, y + 30, n)
        title = cv.create_text(
            104 * s,
            (y + 30) * s,
            anchor="w",
            text=core.SLOT_TITLES[slot],
            font=self.f_card,
            fill=C["text"],
        )
        bx = cv.bbox(title)
        cv.create_text(
            bx[2] + 10 * s,
            (y + 31) * s,
            anchor="w",
            text=self.SLOT_SUB[slot],
            font=self.f_cardsub,
            fill=C["faint"],
        )
        icon = StatusIcon(self, 113, y + 63, 9)
        status = cv.create_text(
            130 * s,
            (y + 63) * s,
            anchor="w",
            text="No file chosen",
            font=self.f_status,
            fill=C["muted"],
        )
        detail = cv.create_text(
            104 * s, (y + 84) * s, anchor="w", text="", font=self.f_small, fill=C["faint"]
        )
        btn = Button(
            self, W - 40 - 24 - 132, y + 30, 132, 40, "Choose…", lambda: self._choose(slot)
        )
        return {"icon": icon, "status": status, "detail": detail, "button": btn}

    def _output_card(self, y):
        s, cv = self.s, self.cv
        self._card(y, 100)
        self._badge(76, y + 30, 3)
        cv.create_text(
            104 * s,
            (y + 30) * s,
            anchor="w",
            text="Save the new ROM as",
            font=self.f_card,
            fill=C["text"],
        )
        self.out_name = cv.create_text(
            104 * s, (y + 63) * s, anchor="w", text="—", font=self.f_status, fill=C["muted"]
        )
        self.out_detail = cv.create_text(
            104 * s, (y + 84) * s, anchor="w", text="", font=self.f_small, fill=C["faint"]
        )
        self.out_btn = Button(
            self, W - 40 - 24 - 132, y + 30, 132, 40, "Change…", self._choose_output
        )

    # logging and details window
    def log(self, line: str):
        for part in str(line).rstrip().splitlines() or [""]:
            self.log_lines.append(part)
            if self.details_text is not None:
                self.details_text.configure(state="normal")
                self.details_text.insert("end", part + "\n")
                self.details_text.see("end")
                self.details_text.configure(state="disabled")

    def _open_details(self):
        if self.details is not None and self.details.winfo_exists():
            self.details.deiconify()
            self.details.lift()
            return
        s = self.s
        top = tk.Toplevel(self.root, bg=C["card"])
        top.title("Details — " + core.APP_NAME)
        top.geometry(f"{round(680 * s)}x{round(420 * s)}")
        set_window_icon(top)
        bar = tk.Frame(top, bg=C["card"])
        bar.pack(side="bottom", fill="x", padx=12 * s, pady=10 * s)
        for text, cmd in (("Save report…", self._save_report), ("Copy all", self._copy_log)):
            tk.Button(
                bar,
                text=text,
                command=cmd,
                font=self.f_small,
                bg=C["button"],
                fg=C["text"],
                activebackground=C["button_hover"],
                activeforeground=C["text"],
                relief="flat",
                padx=14 * s,
                pady=4 * s,
                bd=0,
                highlightthickness=0,
                cursor="hand2",
            ).pack(side="right", padx=(8 * s, 0))
        tk.Label(
            bar,
            text="The report holds file paths, hashes and this log. No game data.",
            bg=C["card"],
            fg=C["faint"],
            font=self.f_small,
        ).pack(side="left")
        text = tk.Text(
            top,
            bg=C["track"],
            fg=C["text"],
            insertbackground=C["text"],
            font=self.f_mono,
            relief="flat",
            bd=0,
            padx=10 * s,
            pady=8 * s,
            highlightthickness=0,
            wrap="word",
        )
        text.pack(fill="both", expand=True, padx=12 * s, pady=(12 * s, 0))
        text.insert("end", "\n".join(self.log_lines) + "\n")
        text.configure(state="disabled")
        text.see("end")
        self.details, self.details_text = top, text
        top.protocol("WM_DELETE_WINDOW", self._close_details)

    def _close_details(self):
        if self.details is not None:
            self.details.destroy()
        self.details, self.details_text = None, None

    def _copy_log(self):
        self.root.clipboard_clear()
        self.root.clipboard_append("\n".join(self.log_lines))

    def _save_report(self):
        path = filedialog.asksaveasfilename(
            parent=self.details or self.root,
            title="Save report",
            defaultextension=".json",
            initialfile="Minigame Master 64 report.json",
            filetypes=[("JSON", "*.json")],
        )
        if not path:
            return
        data = core.report(
            self.checks,
            self.result,
            self.log_lines,
            error=self.state if self.state == "failed" else None,
        )
        try:
            Path(path).write_text(json.dumps(data, indent=2), encoding="utf-8")
            self.log(f"Report saved to {path}")
        except OSError as exc:
            messagebox.showerror(
                "Save report", f"Couldn't save the report:\n{exc}", parent=self.details or self.root
            )

    # inputs
    def _restore_inputs(self):
        """Last session's files, else ROMs next to the app or in the working folder."""
        last = {slot: self.settings.get(slot) for slot in (core.SLOT_S1, core.SLOT_S2)}
        folders = []
        here = Path(sys.executable if getattr(sys, "frozen", False) else ".").resolve()
        for folder in (
            here.parent if here.is_file() else here,
            Path.cwd(),
            Path.home() / "Downloads",
        ):
            if folder not in folders:
                folders.append(folder)
        out_dir = self.settings.get("out_dir")

        def work():
            found = {}
            for slot, path in last.items():
                if path and Path(path).is_file():
                    result = core.check_rom(path)
                    if result.ok and result.slot == slot:
                        found[slot] = result
            if len(found) < 2:
                for slot, result in core.find_roms(folders).items():
                    found.setdefault(slot, result)
            return found

        for slot in (core.SLOT_S1, core.SLOT_S2):
            self._set_busy(slot, "Looking for your ROM…")

        def done(found):
            for slot in (core.SLOT_S1, core.SLOT_S2):
                self.checking[slot] = False
                if slot in found and self.checks[slot] is None:
                    self._apply_check(found[slot], slot, note="Found automatically")
                elif self.checks[slot] is None:
                    self._paint_slot(slot)
            if out_dir and Path(out_dir).is_dir() and not self.out_chosen:
                self.out_path = Path(out_dir) / core.OUTPUT_NAME
                self.out_chosen = True
            self._refresh()

        self._run(work, done)

    def _choose(self, slot):
        if self.state == "building":
            return
        initial = self.checks[slot].path if self.checks[slot] else self.settings.get(slot)
        path = filedialog.askopenfilename(
            parent=self.root,
            title=f"Choose your {core.SLOT_TITLES[slot]} ROM",
            initialdir=str(Path(initial).parent) if initial else None,
            filetypes=ROM_FILETYPES,
        )
        if path:
            self._check_files([path], slot)

    def _dropped(self, paths):
        if self.state == "building":
            return
        files = [p for p in paths if Path(p).is_file()][:4]
        if files:
            self._check_files(files, None)

    def _check_files(self, paths, wanted_slot):
        """Check files in the background and put each into the slot it belongs in."""
        busy_slots = [wanted_slot] if wanted_slot else [core.SLOT_S1, core.SLOT_S2]
        for slot in busy_slots:
            self._set_busy(slot, "Checking…")
        if self.state in ("done", "failed"):
            self._reset()

        def work():
            return [core.check_rom(p) for p in paths]

        def done(results):
            for slot in busy_slots:
                self.checking[slot] = False
            placed = set()
            for result in results:
                self.log(
                    f"Checked {result.path}: {result.headline}"
                    + (f" ({result.detail})" if result.detail else "")
                )
                target = result.slot or wanted_slot
                if target is None:
                    # a dropped file that is neither game: show it in an empty slot
                    target = next(
                        (
                            s
                            for s in (core.SLOT_S1, core.SLOT_S2)
                            if s not in placed and not (self.checks[s] and self.checks[s].ok)
                        ),
                        core.SLOT_S1,
                    )
                note = None
                if wanted_slot and result.ok and target != wanted_slot:
                    note = "Moved to this slot"
                self._apply_check(result, target, note=note)
                placed.add(target)
            for slot in busy_slots:
                if slot not in placed:
                    self._paint_slot(slot)
            self._refresh()

        self._run(work, done)

    def _apply_check(self, result: core.RomCheck, slot: str, note: str | None = None):
        self.checks[slot] = result
        if result.ok:
            self.settings[slot] = result.path
        self._paint_slot(slot, note)
        if not self.out_chosen:
            self.out_path = None  # follow the inputs' folder

    def _set_busy(self, slot, text):
        self.checking[slot] = True
        card = self.cards[slot]
        card["icon"].set("busy")
        self.cv.itemconfigure(card["status"], text=text, fill=C["muted"])
        self.cv.itemconfigure(card["detail"], text="")
        self._refresh()

    def _paint_slot(self, slot, note=None):
        card, result = self.cards[slot], self.checks[slot]
        width = round((W - 40 - 24 - 132 - 24 - 130) * self.s)
        if result is None:
            card["icon"].set("empty")
            self.cv.itemconfigure(card["status"], text="No file chosen", fill=C["muted"])
            self.cv.itemconfigure(card["detail"], text="")
            return
        card["icon"].set("ok" if result.ok else ("warn" if result.slot else "bad"))
        self.cv.itemconfigure(
            card["status"],
            text=elide_middle(result.headline, self.f_status, width),
            fill=C["text"] if result.ok else C["bad"],
        )
        name = Path(result.path).name
        detail = (
            (note + " · " if note else "") + name + "  ·  " + result.detail
            if result.ok
            else result.detail or name
        )
        self.cv.itemconfigure(
            card["detail"],
            text=elide_middle(detail, self.f_small, round((W - 40 - 24 - 132 - 24 - 104) * self.s)),
        )

    def _choose_output(self):
        if self.state == "building":
            return
        current = self._output()
        path = filedialog.asksaveasfilename(
            parent=self.root,
            title="Save the new ROM as",
            defaultextension=".z64",
            initialdir=str(current.parent),
            initialfile=current.name,
            filetypes=[("N64 ROM (big-endian)", "*.z64")],
            confirmoverwrite=False,
        )
        if path:
            self.out_path = Path(path)
            self.out_chosen = True
            if self.state in ("done", "failed"):
                self._reset()
            self._refresh()

    def _output(self) -> Path:
        if self.out_path is not None:
            return self.out_path
        s1, s2 = self.checks[core.SLOT_S1], self.checks[core.SLOT_S2]
        return core.default_output(
            s1.path if s1 and s1.ok else None, s2.path if s2 and s2.ok else None
        )

    def _ready(self) -> bool:
        return all(c is not None and c.ok for c in self.checks.values()) and not any(
            self.checking.values()
        )

    def _refresh(self):
        out = self._output()
        width = round((W - 40 - 24 - 132 - 24 - 104) * self.s)
        self.cv.itemconfigure(
            self.out_name, text=elide_middle(out.name, self.f_status, width), fill=C["text"]
        )
        self.cv.itemconfigure(
            self.out_detail, text=elide_middle("in " + str(out.parent), self.f_small, width)
        )
        if self.state != "idle":
            return
        ready = self._ready()
        problem = (
            core.output_problem(out, [c.path for c in self.checks.values() if c]) if ready else None
        )
        self.build_btn.set_enabled(ready and problem is None)
        if problem:
            hint, color = problem, C["bad"]
        elif ready:
            hint = (
                "Builds a 64 MB ROM. Play it with the Expansion Pak on "
                "(the default in every emulator)."
            )
            color = C["muted"]
        elif any(self.checking.values()):
            hint, color = "Checking your ROMs…", C["muted"]
        else:
            missing = [core.SLOT_TITLES[s] for s, c in self.checks.items() if not (c and c.ok)]
            hint = (
                "Choose your "
                + " and ".join(missing)
                + " ROM"
                + ("s" if len(missing) > 1 else "")
                + " to continue."
            )
            color = C["muted"]
        self.cv.itemconfigure(self.hint_id, text=hint, fill=color)

    # building
    def _build(self):
        if not self._ready() or self.state == "building":
            return
        out = self._output()
        if out.exists() and not messagebox.askyesno(
            "Replace file?",
            f"{out.name} already exists in\n{out.parent}\n\nReplace it with the new build?",
            parent=self.root,
        ):
            return
        self.state = "building"
        self.progress, self.progress_target = 0.0, 0.06
        self.build_btn.show(False)
        self.cv.itemconfigure(self.hint_id, state="hidden")
        for item in (self.bar_track, self.bar_fill, self.bar_text):
            self.cv.itemconfigure(item, state="normal")
        self._set_progress_text("Building the 64 MB image…")
        for card in self.cards.values():
            card["button"].set_enabled(False)
        self.out_btn.set_enabled(False)
        s1, s2 = self.checks[core.SLOT_S1], self.checks[core.SLOT_S2]
        self.log(f"Build: {s1.path} + {s2.path} -> {out}")

        def log(line):
            self.queue.put(("log", line))

        def work():
            return core.run_build(s1, s2, out, log=log)

        self._run(work, self._built, self._build_failed)

    STEP_TEXT = (
        ("hooks for s1", 0.35, "Patching Pokémon Stadium…"),
        ("hooks for s2", 0.7, "Patching Pokémon Stadium 2…"),
        ("Writing", 0.88, "Writing the ROM…"),
        ("Done in", 1.0, "Done"),
    )

    def _progress_from_log(self, line):
        for key, target, text in self.STEP_TEXT:
            if line.startswith(key):
                self.progress_target = max(self.progress_target, target)
                self._set_progress_text(text)

    def _set_progress_text(self, text):
        self.cv.itemconfigure(self.bar_text, text=text)

    def _built(self, result: core.BuildResult):
        self.result = result
        self.state = "done"
        self.progress_target = 1.0
        self.settings["out_dir"] = str(Path(result.path).parent)
        core.save_settings(self.settings)
        self.root.after(
            350,
            lambda: self._show_result(
                "ok",
                "Built " + Path(result.path).name,
                f"SHA-1 {result.sha1}  ·  {result.seconds:.1f} s",
            ),
        )

    def _build_failed(self, exc: BaseException):
        self.log(f"Build failed: {exc}")
        self._fail(str(exc))

    def _fail(self, message):
        self.state = "failed"
        self.build_btn.show(False)
        self.cv.itemconfigure(self.hint_id, state="hidden")
        self._show_result(
            "bad", "The build didn't finish", message + "\nDetails (bottom right) has the full log."
        )

    def _show_result(self, kind, title, detail):
        for item in (self.bar_track, self.bar_fill, self.bar_text):
            self.cv.itemconfigure(item, state="hidden")
        s = self.s
        self.cv.itemconfigure(
            self.result_title,
            text=title,
            state="normal",
            fill=C["text"] if kind == "ok" else C["bad"],
        )
        # icon and title centred together
        left = W * s / 2 - (34 * s + self.f_card.measure(title)) / 2
        self.cv.coords(self.result_title, left + 34 * s, 506 * s)
        self.result_icon.cx = left + 12 * s
        self.result_icon.set(kind)
        detail_lines = detail.count("\n") + 1
        self.cv.itemconfigure(self.result_detail, text=detail, state="normal")
        self.cv.coords(self.result_detail, W * s / 2, (533 + 8 * (detail_lines - 1)) * s)
        self.show_btn.show(kind == "ok")
        self.again_btn.show(kind == "ok")
        self.retry_btn.show(kind != "ok")
        for card in self.cards.values():
            card["button"].set_enabled(True)
        self.out_btn.set_enabled(True)

    def _reset(self):
        self.state = "idle"
        self.result = None
        self.result_icon._clear()
        for item in (
            self.result_title,
            self.result_detail,
            self.bar_track,
            self.bar_fill,
            self.bar_text,
        ):
            self.cv.itemconfigure(item, state="hidden")
        for b in (self.show_btn, self.again_btn, self.retry_btn):
            b.show(False)
        self.build_btn.show(True)
        self.cv.itemconfigure(self.hint_id, state="normal")
        for card in self.cards.values():
            card["button"].set_enabled(True)
        self.out_btn.set_enabled(True)
        self._refresh()

    def _show_in_folder(self):
        if not self.result:
            return
        path = Path(self.result.path)
        try:
            if sys.platform == "win32":
                # Full path: a bare "explorer" is searched for in the app's own
                # folder first (often Downloads), where any explorer.exe would run.
                windir = os.environ.get("SYSTEMROOT") or r"C:\Windows"
                subprocess.Popen([os.path.join(windir, "explorer.exe"), "/select,", str(path)])
            elif sys.platform == "darwin":
                subprocess.Popen(["open", "-R", str(path)])
            else:
                subprocess.Popen(["xdg-open", str(path.parent)])
        except OSError as exc:
            self.log(f"Couldn't open the folder: {exc}")

    # threads and animation
    def _run(self, work, done, failed=None):
        def target():
            try:
                self.queue.put(("done", done, work()))
            except BaseException as exc:  # reported on the UI thread
                self.queue.put(("failed", failed, exc))

        threading.Thread(target=target, daemon=True).start()

    def _poll(self):
        try:
            while True:
                msg = self.queue.get_nowait()
                if msg[0] == "log":
                    self.log(msg[1])
                    self._progress_from_log(msg[1])
                elif msg[0] == "done":
                    msg[1](msg[2])
                elif msg[0] == "failed":
                    if msg[1]:
                        msg[1](msg[2])
                    else:
                        self.log(f"Error: {msg[2]!r}")
                        for slot in self.checking:
                            self.checking[slot] = False
                            self._paint_slot(slot)
                        self._refresh()
        except queue.Empty:
            pass
        self.root.after(40, self._poll)

    def _animate(self):
        if self.state in ("building", "done") and self.progress < self.progress_target:
            # ease towards the target; creep while a long step runs
            self.progress += max(0.004, (self.progress_target - self.progress) * 0.12)
            self.progress = min(self.progress, self.progress_target)
            x1, y1, x2, y2 = self.bar_box
            x = x1 + max(y2 - y1, (x2 - x1) * self.progress)
            self.cv.coords(self.bar_fill, *rounded_points(x1, y1, x, y2, (y2 - y1) / 2))
        elif self.state == "building" and self.progress_target < 0.85:
            self.progress_target += 0.0015
        self.root.after(16, self._animate)


# --- Windows integration -----------------------------------------------------------


def set_window_icon(win):
    ico = core.ROOT / "patcher" / "icon.ico"
    if sys.platform == "win32" and ico.is_file():
        with contextlib.suppress(tk.TclError):
            win.iconbitmap(default=str(ico)) if isinstance(win, tk.Tk) else win.iconbitmap(str(ico))


def enable_file_drop(widget, callback) -> bool:
    """Accept files dropped from Explorer (Windows only).  False if unavailable."""
    if sys.platform != "win32":
        return False
    try:
        import ctypes
        from ctypes import wintypes

        user32, shell32 = ctypes.windll.user32, ctypes.windll.shell32
        LRESULT = ctypes.c_ssize_t
        WNDPROC = ctypes.WINFUNCTYPE(
            LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM
        )
        set_long = getattr(user32, "SetWindowLongPtrW", None) or user32.SetWindowLongW
        set_long.restype = ctypes.c_void_p
        set_long.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_void_p]
        call_proc = user32.CallWindowProcW
        call_proc.restype = LRESULT
        call_proc.argtypes = [
            ctypes.c_void_p,
            wintypes.HWND,
            wintypes.UINT,
            wintypes.WPARAM,
            wintypes.LPARAM,
        ]
        query = shell32.DragQueryFileW
        query.restype = wintypes.UINT
        query.argtypes = [ctypes.c_void_p, wintypes.UINT, ctypes.c_wchar_p, wintypes.UINT]
        shell32.DragFinish.argtypes = [ctypes.c_void_p]
        shell32.DragAcceptFiles.argtypes = [wintypes.HWND, wintypes.BOOL]
        WM_DROPFILES, GWLP_WNDPROC = 0x0233, -4
        hwnd = widget.winfo_id()
        state = {}

        def proc(h, msg, wparam, lparam):
            if msg == WM_DROPFILES:
                files = []
                try:
                    for i in range(query(wparam, 0xFFFFFFFF, None, 0)):
                        n = query(wparam, i, None, 0)
                        buf = ctypes.create_unicode_buffer(n + 1)
                        query(wparam, i, buf, n + 1)
                        files.append(buf.value)
                finally:
                    shell32.DragFinish(wparam)
                widget.after(0, lambda: callback(files))
                return 0
            return call_proc(state["old"], h, msg, wparam, lparam)

        state["proc"] = WNDPROC(proc)
        shell32.DragAcceptFiles(hwnd, True)
        state["old"] = set_long(hwnd, GWLP_WNDPROC, ctypes.cast(state["proc"], ctypes.c_void_p))
        if not state["old"]:
            return False
        widget._file_drop = state  # keep the callback alive
        return True
    except Exception:
        return False


def prepare_windows():
    if sys.platform != "win32":
        return
    try:
        import ctypes

        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)  # system DPI aware
        except (AttributeError, OSError):
            ctypes.windll.user32.SetProcessDPIAware()
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("MinigameMaster64.Patcher")
    except Exception:
        pass


def main() -> int:
    prepare_windows()
    root = tk.Tk()
    set_window_icon(root)
    PatcherApp(root)
    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
