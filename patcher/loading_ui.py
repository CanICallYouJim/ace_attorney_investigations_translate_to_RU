"""Графический установщик. Рабочий поток сообщает события, Tk рисует их в главном."""
from __future__ import annotations

import copy
import sys
import queue
import threading
import time
import tempfile
import traceback
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from ig_brand import BrandLogo
from launcher_update import CHECK_INTERVAL_MS, announce_ready, download_and_launch, latest
from ui_widgets import (
    ACTIVE_HEADER, ACTIVE_PANEL, BG, BORDER, BUSY_BG, BUSY_EDGE, BUSY_RING, BUSY_TEXT,
    CYAN, DETAIL_NAMES, GOLD, GOLD_HOVER, HOVER_PANEL, MUTED, PANEL, TEXT,
    AnimatedBar, MusicSlider, PhaseSection, bind_hover as _bind_hover, detail_name,
)

PHASES = [
    ("scripts", "Реплики и сцены"), ("strings", "Органайзер и улики"),
    ("gk1", "Язык первой игры"), ("fonts", "Русские шрифты"),
    ("graphics", "Графика и звуки"),
]
PHASE_WEIGHTS = {
    "scripts": 4.0, "strings": 3.0, "gk1": 3.0, "fonts": 10.0, "graphics": 80.0,
}
DESCRIPTIONS = {
    "scripts": "Главы 1–5 и общая механика", "strings": "Улики, профили и меню",
    "gk1": "Немецкий → английский", "fonts": "Кириллица и размеры символов",
    "graphics": "Изображения, ролики и аудио",
}


def version_presentation(tag: str | None, current_sha: str | None, manifest: dict) -> tuple[str, str, str, str]:
    """Return (title, summary, cta, version_text) distinguishing installer vs translation updates."""
    installed = manifest.get("release_tag")
    installed_sha = manifest.get("content_sha")
    if not installed:
        return (
            "Перевод готов к установке",
            "Начните установку, когда игра закрыта",
            "Установить перевод",
            f"Установщик {tag}" if tag else "",
        )
    same_content = (
        (bool(current_sha) and installed_sha == current_sha)
        or (not installed_sha and bool(tag) and installed == tag)
    )
    if same_content:
        if tag and installed != tag:
            return (
                "Установлен актуальный перевод",
                "Обновился только установщик — переустанавливать перевод не нужно",
                "Переустановить перевод",
                f"Установщик {tag} · перевод актуален (от {installed})",
            )
        label = tag or installed
        return (
            "Установлен актуальный перевод",
            "Перевод в игре уже соответствует этому выпуску",
            "Переустановить перевод",
            f"Версия {label} · перевод актуален" if label else "",
        )
    version_text = f"Перевод в игре {installed} → новый {tag}" if tag else f"Перевод в игре {installed}"
    return (
        "Доступно обновление перевода",
        "Начните обновление, когда игра закрыта",
        "Обновить перевод",
        version_text,
    )


class Installer:
    def __init__(self, args, runner):
        try:
            import ctypes
            ctypes.windll.user32.SetProcessDPIAware()
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("AAI2.RU.Installer")
        except (AttributeError, OSError):
            pass
        self.args, self.runner = args, runner
        self.events = queue.Queue()
        self.root = tk.Tk()
        self.root.title("AAI2 · Русская локализация")
        self.assets = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent)) / "assets"
        icon = self.assets / "installer.ico"
        if icon.exists():
            self.root.iconbitmap(default=str(icon))
            self.root.iconbitmap(str(icon))
        width = min(980, self.root.winfo_screenwidth() - 40)
        height = min(736, self.root.winfo_screenheight() - 100)
        self.root.geometry(f"{width}x{height}")
        self.root.minsize(min(780, width), min(570, height))
        self.root.configure(bg=BG)
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.temp = tempfile.TemporaryDirectory(prefix="aai2-loading-")
        self.busy = False
        self.ready = False
        self.preparing = True
        self.code = 0
        self.game = None
        self.audio = None
        self.music_volume = 35
        self._saved_volume = 35
        self._last_music_text = None
        self._last_elapsed = None
        self._last_subtitle = None
        self._prepare_id = 0
        self._prepare_cancel = threading.Event()
        self.log = []
        self.log_window = self.log_text = None
        self.audio_status = None
        self.data_ok = False
        self.completed = set()
        self.active = None
        self.last_progress = None
        self.progress_description = ""
        self.graphics_detail = None
        self.expanded_phases = set()
        self.reveal_job = None
        self.jump_job = None
        self.spinner_job = None
        self.spinner_key = None
        self.hero_image = self.background = None
        self.background_size = None
        self.scenes = []
        self.started = None
        self.release = None
        self.updating = False
        self.rollback = False
        self._build()
        self.root.report_callback_exception = self.report_ui_exception
        self.root.after(60, self.poll)
        self.root.after(150, self.tick)
        self._start_prepare()
        if self.args.update_cache:
            self.root.after(0, self.check_updates)

    def _start_prepare(self):
        self._prepare_cancel.set()
        self._prepare_id += 1
        self._prepare_cancel = threading.Event()
        gen, cancel = self._prepare_id, self._prepare_cancel
        threading.Thread(target=self.prepare, args=(gen, cancel), daemon=True).start()

    def _build(self):
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure("Progress.Vertical.TScrollbar", background="#485e70", troughcolor="#15212d",
                        bordercolor=BG, arrowcolor=TEXT, lightcolor="#485e70", darkcolor="#485e70")
        self.hero = tk.Canvas(self.root, height=196, bg="#203144", highlightthickness=0)
        self.hero.pack(fill="x")
        self.hero_background = self.hero.create_image(0, 0, anchor="nw")
        self.hero_left_photo = self.hero_left_geometry = None
        self.hero_left_scrim = self.hero.create_image(0, 0, anchor="nw")
        self.hero.bind("<Configure>", self.draw_hero_background)
        self.hero_eyebrow = self.hero.create_text(
            28, 18, text="ACE ATTORNEY INVESTIGATIONS 2", anchor="nw",
            fill=GOLD, font=("Segoe UI", 11, "bold"), tags="hero_text")
        self.hero_headline = self.hero.create_text(
            28, 44, text="Расследование\nначинается по-русски", anchor="nw",
            fill=TEXT, font=("Segoe UI", 23, "bold"), tags="hero_text")
        self.hero_scene = self.hero.create_text(
            0, 0, text="", anchor="e", fill=TEXT, font=("Segoe UI", 10),
            tags="scene", state="hidden")
        self.logo_corner_photo = self.logo_corner_geometry = None
        self.logo_corner = self.hero.create_image(0, 0, anchor="ne")
        self.brand = BrandLogo(self.hero, self.assets)

        # Reserve footer and subtle divider before allocating the flexible body.
        self.footer = tk.Frame(self.root, bg=BG)
        self.footer.pack(side="bottom", fill="x", padx=28, pady=(12, 14))
        tk.Frame(self.root, bg=BORDER, height=1).pack(side="bottom", fill="x")

        body = tk.Frame(self.root, bg=BG)
        body.pack(fill="both", expand=True, padx=28, pady=(14, 8))
        top = tk.Frame(body, bg=BG)
        top.pack(fill="x")
        self.title = tk.Label(top, text="Готовим материалы дела…", bg=BG, fg=TEXT,
                              font=("Segoe UI", 16, "bold"), anchor="w", justify="left",
                              width=1, wraplength=1)
        self.title.grid(row=0, column=0, sticky="ew")
        self.elapsed = tk.Label(top, text="", bg=BG, fg=MUTED, font=("Segoe UI", 10))
        self.elapsed.grid(row=0, column=1, sticky="ne", padx=(12, 0))
        top.columnconfigure(0, weight=1)
        self.title.bind("<Configure>", lambda e: self.title.config(wraplength=max(1, e.width - 4)))

        subtitle_row = tk.Frame(body, bg=BG)
        subtitle_row.pack(fill="x", pady=(4, 10))
        subtitle_row.columnconfigure(0, weight=1)
        self.subtitle = tk.Label(subtitle_row, text="Ищем установленную игру", bg=BG, fg=MUTED,
                                 font=("Segoe UI", 10), anchor="w", justify="left", width=1)
        self.subtitle.grid(row=0, column=0, sticky="ew")
        self.subtitle.bind("<Configure>", lambda e: self.subtitle.config(wraplength=max(1, e.width - 4)))
        self.folder_button = tk.Button(
            subtitle_row, text="Изменить папку…", command=self.choose_game,
            bg=PANEL, fg=TEXT, activebackground=HOVER_PANEL, activeforeground=TEXT,
            disabledforeground="#5a6b7c", relief="flat", bd=0, padx=10, pady=3,
            highlightthickness=1, highlightbackground=BORDER, cursor="hand2",
            font=("Segoe UI", 9))
        self.folder_button.grid(row=0, column=1, sticky="e", padx=(12, 0))
        _bind_hover(self.folder_button, PANEL, HOVER_PANEL)

        self.overall = AnimatedBar(body)
        self.summary_row = tk.Frame(body, bg=BG)
        self.summary_row.pack(fill="x", pady=(2, 8))
        self.summary = tk.Label(self.summary_row, text="Подготовка", bg=BG, fg=GOLD,
                                font=("Segoe UI", 9), anchor="w")
        self.summary.pack(side="left")
        self.jump_button = tk.Button(self.summary_row, text="К текущему этапу", command=self.jump_to_phase,
                                     bg=BG, fg=CYAN, activebackground=PANEL, activeforeground=TEXT,
                                     relief="flat", bd=0, padx=7, pady=1, font=("Segoe UI", 9),
                                     cursor="hand2")

        stage_panel = tk.Frame(body, bg=BG)
        stage_panel.pack(fill="both", expand=True)
        self.version_bar = tk.Frame(stage_panel, bg=BG)
        self.version_bar.columnconfigure(0, weight=1)
        self.version_label = tk.Label(self.version_bar, text=self.args.release_tag or "", bg=BG,
                                      fg=MUTED, font=("Segoe UI", 9), anchor="w", justify="left", width=1)
        self.version_label.grid(row=0, column=0, sticky="ew")
        self.version_label.bind("<Configure>", lambda e: self.version_label.config(wraplength=max(1, e.width - 4)))
        self.rollback_button = tk.Button(
            self.version_bar, text="Откатить перевод", command=self.restore,
            bg=PANEL, fg=TEXT, activebackground=HOVER_PANEL, activeforeground=TEXT,
            disabledforeground="#5a6b7c", relief="flat", bd=0, padx=10, pady=3,
            highlightthickness=1, highlightbackground=BORDER, cursor="hand2",
            font=("Segoe UI", 9))
        _bind_hover(self.rollback_button, PANEL, HOVER_PANEL)
        self.update_button = tk.Button(
            self.version_bar, command=self.update,
            bg=PANEL, fg=CYAN, activebackground=HOVER_PANEL, activeforeground=TEXT,
            disabledforeground="#5a6b7c", relief="flat", bd=0, padx=10, pady=3,
            highlightthickness=1, highlightbackground=BORDER, cursor="hand2",
            font=("Segoe UI", 9))
        _bind_hover(self.update_button, PANEL, HOVER_PANEL)
        if self.args.release_tag:
            self.version_bar.pack(side="bottom", fill="x", pady=(8, 0))
        self._build_progress(stage_panel)

        self.action = tk.Frame(self.footer, bg=GOLD, width=280, height=54)
        self.action.pack(side="right")
        self.action.pack_propagate(False)
        self.spinner = tk.Canvas(self.action, width=32, height=32, bg=BUSY_BG, highlightthickness=0)
        self.start_button = tk.Button(
            self.action, text="Установить перевод", command=self.start,
            state="disabled", bg=GOLD, fg=BG, activebackground=GOLD_HOVER,
            activeforeground=BG, relief="flat", bd=0, cursor="hand2",
            disabledforeground="#4e4637", padx=8, font=("Segoe UI", 12, "bold"))
        self.start_button.pack(side="right", fill="both", expand=True)
        self.start_button.bind(
            "<Enter>",
            lambda e: (self.start_button.config(bg=GOLD_HOVER), self.action.config(bg=GOLD_HOVER))
            if not self.busy and str(self.start_button.cget("state")) == "normal" else None,
            add="+",
        )
        self.start_button.bind(
            "<Leave>",
            lambda e: (self.start_button.config(bg=GOLD), self.action.config(bg=GOLD))
            if not self.busy else None,
            add="+",
        )

        music = tk.Frame(self.footer, bg=BG)
        music.pack(side="left", padx=(0, 16))
        self.music_label = tk.Label(music, text="Музыка · ожидание", bg=BG, fg=MUTED,
                                    font=("Segoe UI", 9), anchor="w", bd=0, padx=0,
                                    highlightthickness=0, cursor="hand2")
        self.music_label.pack(fill="x", padx=(6, 0))
        self.music_label.bind("<ButtonRelease-1>", lambda e: self.toggle_mute())
        self.music_slider = MusicSlider(music, length=168, value=self.music_volume,
                                        command=self.set_music_volume)
        self.music_slider.state(["disabled"])
        self.music_slider.pack(fill="x", pady=(2, 0))

        self.log_button = tk.Button(
            self.footer, text="Журнал", command=self.show_log,
            bg=PANEL, fg=MUTED, activebackground=HOVER_PANEL, activeforeground=TEXT,
            relief="flat", bd=0, padx=12, pady=7, cursor="hand2",
            highlightthickness=1, highlightbackground=BORDER, font=("Segoe UI", 9))
        self.log_button.pack(side="left")
        _bind_hover(self.log_button, PANEL, HOVER_PANEL, MUTED, TEXT)

        self.root.bind("<Configure>", self.resize_hero)

    def _build_progress(self, body):
        pane = tk.Frame(body, bg=BG)
        pane.pack(fill="both", expand=True)
        self.viewport = tk.Canvas(pane, bg=BG, highlightthickness=0, takefocus=True)
        self.viewport.grid(row=0, column=0, sticky="nsew")
        self.scrollbar = ttk.Scrollbar(pane, orient="vertical", command=self.viewport.yview,
                                       style="Progress.Vertical.TScrollbar")
        self.scrollbar.grid(row=0, column=1, sticky="ns")
        self.viewport.config(yscrollcommand=self.scroll_progress)
        pane.rowconfigure(0, weight=1)
        pane.columnconfigure(0, weight=1)
        grid = tk.Frame(self.viewport, bg=BG)
        window = self.viewport.create_window(0, 0, window=grid, anchor="nw")
        self.viewport.bind("<Configure>", lambda e: self.viewport.itemconfigure(window, width=e.width))
        grid.bind("<Configure>", lambda e: self.viewport.config(scrollregion=self.viewport.bbox(window)))
        self.root.bind("<MouseWheel>", self.progress_wheel)
        self.viewport.bind("<Button-1>", lambda e: self.viewport.focus_set())
        for key, amount, unit in (("Up", -1, "units"), ("Down", 1, "units"),
                                  ("Prior", -1, "pages"), ("Next", 1, "pages")):
            self.viewport.bind(f"<{key}>", lambda e, n=amount, u=unit: self.viewport.yview_scroll(n, u))
        self.rows = {}
        phases = [p for p in PHASES if p[0] != "graphics" or not self.args.no_graphics]
        for i, (key, title) in enumerate(phases):
            row = PhaseSection(grid, title, DESCRIPTIONS[key], lambda k=key: self.toggle_phase(k),
                               lambda k=key: self.show_phase(k, header_only=True))
            row.grid(row=i, column=0, sticky="nsew", pady=(0, 4))
            self.rows[key] = row
        grid.columnconfigure(0, weight=1)

    def set_expanded_phases(self, keys):
        for key in self.expanded_phases ^ keys:
            self.rows[key].expand(key in keys)
        self.expanded_phases = keys
        self.schedule_jump_update()

    def toggle_phase(self, key):
        if key in self.expanded_phases:
            self.set_expanded_phases(self.expanded_phases - {key})
            self.show_phase(key, header_only=True)
        else:
            self.open_phase(key)

    def open_phase(self, key):
        self.set_expanded_phases(self.expanded_phases | {key})
        self.show_phase(key)

    def show_phase(self, key, *, header_only=False):
        def scroll():
            self.reveal_job = None
            self.root.update_idletasks()
            row = self.rows[key]
            bounds = self.viewport.bbox("all")
            if not bounds or not row.winfo_ismapped():
                self.update_jump_button()
                return
            row_top = row.winfo_y()
            row_height = row.header.winfo_height() if header_only else row.winfo_height()
            view_top = self.viewport.canvasy(0)
            view_height = self.viewport.winfo_height()
            if row_top < view_top or row_height >= view_height:
                target = row_top
            elif row_top + row_height > view_top + view_height:
                target = row_top + row_height - view_height
            else:
                self.update_jump_button()
                return
            self.viewport.yview_moveto(target / max(1, bounds[3]))
            self.root.update_idletasks()
            self.update_jump_button()

        if self.reveal_job is not None:
            self.root.after_cancel(self.reveal_job)
        self.reveal_job = self.root.after_idle(scroll)

    def active_phase_visible(self):
        if not self.active or self.active not in self.expanded_phases:
            return False
        row = self.rows[self.active]
        if not row.winfo_ismapped():
            return False
        view_height = self.viewport.winfo_height()
        if view_height <= 1:
            return True
        row_top = row.winfo_y()
        row_height = row.winfo_height()
        view_top = self.viewport.canvasy(0)
        if row_height >= view_height:
            return row_top <= view_top + 2 and row_top + row_height >= view_top + view_height - 2
        return row_top >= view_top - 2 and row_top + row_height <= view_top + view_height + 2

    def update_jump_button(self):
        self.jump_job = None
        visible = bool(self.busy and self.active) and not self.active_phase_visible()
        if visible:
            if not self.jump_button.winfo_manager():
                self.jump_button.pack(side="right")
        elif self.jump_button.winfo_manager():
            self.jump_button.pack_forget()

    def schedule_jump_update(self):
        if self.jump_job is not None:
            self.root.after_cancel(self.jump_job)
        self.jump_job = self.root.after_idle(self.update_jump_button)

    def jump_to_phase(self):
        if self.active:
            self.open_phase(self.active)

    def scroll_progress(self, first, last):
        self.scrollbar.set(first, last)
        if float(first) > 0 or float(last) < 1:
            self.scrollbar.grid()
        else:
            self.scrollbar.grid_remove()
        if self.reveal_job is None:
            self.update_jump_button()

    def progress_wheel(self, event):
        widget = event.widget
        while widget is not None and widget is not self.viewport:
            widget = widget.master
        if widget is self.viewport and event.delta:
            steps = max(1, abs(event.delta) // 120)
            self.viewport.yview_scroll(-steps if event.delta > 0 else steps, "units")
            return "break"

    def resize_hero(self, event):
        if event.widget is self.root:
            short = event.height < 640
            tall = event.height > 760
            if short:
                eyebrow_size, headline_size = 10, 18
                eyebrow_y, headline_y = 14, 36
            elif tall:
                extra = min(1.0, (event.height - 760) / 260)
                eyebrow_size = round(11 + 2 * extra)
                headline_size = round(23 + 7 * extra)
                eyebrow_y = round(18 + 20 * extra)
                headline_y = eyebrow_y + eyebrow_size + 16
            else:
                eyebrow_size, headline_size = 11, 23
                eyebrow_y, headline_y = 18, 44
            self.hero.itemconfigure(self.hero_eyebrow, font=("Segoe UI", eyebrow_size, "bold"))
            self.hero.coords(self.hero_eyebrow, 28, eyebrow_y)
            self.hero.itemconfigure(self.hero_headline, font=("Segoe UI", headline_size, "bold"))
            self.hero.coords(self.hero_headline, 28, headline_y)
            bottom = self.hero.bbox(self.hero_headline)[3]
            if short:
                hero_height = max(132, bottom + 18)
            else:
                # Give extra vertical window space to the hero artwork instead of empty space below stages.
                min_hero = max(188, bottom + 32)
                hero_height = max(min_hero, min(round(event.height * 0.54), event.height - 548))
            self.hero.config(height=hero_height)
            self.hero.coords(self.hero_scene, event.width - 28, hero_height - 18)
            has_scene = bool(getattr(self, "displayed_scene", None))
            self.hero.itemconfigure(self.hero_scene, state="normal" if (not short and has_scene) else "hidden")
            self.draw_left_scrim(event.width, hero_height)
            self.draw_logo(event.width)

    def draw_left_scrim(self, window_width, hero_height):
        scrim_width = min(window_width, max(380, min(680, round(window_width * 0.48))))
        geometry = (scrim_width, hero_height)
        if self.hero_left_geometry == geometry or min(geometry) <= 1:
            return
        from PIL import Image, ImageTk

        try:
            import numpy as np
            x = np.linspace(0.0, 1.0, scrim_width, dtype=np.float32)
            # Solid dark hold on the left, smooth fade to 0 on the right.
            t = np.clip((x - 0.32) / 0.68, 0.0, 1.0)
            fade = 1.0 - (t * t * (3.0 - 2.0 * t))
            row = np.rint(185.0 * fade).astype(np.uint8)
            alpha_arr = np.broadcast_to(row, (hero_height, scrim_width))
            alpha = Image.fromarray(alpha_arr, mode="L")
        except Exception:
            row = []
            for i in range(scrim_width):
                t = max(0.0, min(1.0, (i / max(1, scrim_width - 1) - 0.32) / 0.68))
                row.append(round(185.0 * (1.0 - t * t * (3.0 - 2.0 * t))))
            alpha = Image.new("L", (scrim_width, hero_height))
            alpha.putdata(row * hero_height)
        scrim = Image.new("RGBA", (scrim_width, hero_height), BG)
        scrim.putalpha(alpha)
        self.hero_left_photo = ImageTk.PhotoImage(scrim, master=self.hero)
        self.hero.itemconfigure(self.hero_left_scrim, image=self.hero_left_photo)
        self.hero_left_geometry = geometry

    def draw_logo(self, window_width):
        from PIL import Image, ImageTk

        if self.brand.static is None:
            return
        self.brand.layout(window_width)
        self.hero.coords(self.logo_corner, window_width, 0)
        fraction = min(1, max(0, (window_width - 780) / 280))
        corner_width = round(180 + 28 * fraction)
        corner_height = round(116 + 16 * fraction)
        solid_width = round(90 + 10 * fraction)
        solid_height = round(67 + 11 * fraction)
        geometry = (corner_width, corner_height, solid_width, solid_height)
        if self.logo_corner_geometry == geometry:
            return

        try:
            import numpy as np
            hx = np.clip(np.arange(corner_width, dtype=np.float32) / max(1, corner_width - solid_width), 0.0, 1.0)
            hy = np.clip(np.arange(corner_height - 1, -1, -1, dtype=np.float32) / max(1, corner_height - solid_height), 0.0, 1.0)
            hx = hx * hx * (3.0 - 2.0 * hx)
            hy = hy * hy * (3.0 - 2.0 * hy)
            alpha = Image.fromarray(np.rint(216.0 * hy[:, None] * hx[None, :]).astype(np.uint8), mode="L")
        except Exception:
            def smoothstep(value):
                value = min(1, value)
                return value * value * (3 - 2 * value)
            horizontal = [smoothstep(x / (corner_width - solid_width)) for x in range(corner_width)]
            vertical = [smoothstep(y / (corner_height - solid_height)) for y in reversed(range(corner_height))]
            alpha = Image.new("L", (corner_width, corner_height))
            alpha.putdata([round(216 * x * y) for y in vertical for x in horizontal])
        corner = Image.new("RGBA", alpha.size, BG)
        corner.putalpha(alpha)

        self.logo_corner_photo = ImageTk.PhotoImage(corner, master=self.hero)
        self.hero.itemconfigure(self.logo_corner, image=self.logo_corner_photo)
        self.logo_corner_geometry = geometry

    def hero_caption_y(self):
        return int(self.hero.cget("height")) - 20

    def draw_hero_background(self, event=None):
        size = self.hero.winfo_width(), self.hero.winfo_height()
        if self.hero_image is None or size == self.background_size or min(size) <= 1:
            return
        from PIL import Image, ImageTk
        from PIL.ImageOps import fit

        image = fit(self.hero_image, size, method=Image.Resampling.LANCZOS, centering=(0.5, 0.44))
        self.background = ImageTk.PhotoImage(image)
        self.hero.itemconfigure(self.hero_background, image=self.background)
        self.background_size = size

    def check_updates(self):
        self.root.after(CHECK_INTERVAL_MS, self.check_updates)
        if not self.updating:
            threading.Thread(target=self.find_update, daemon=True).start()

    def find_update(self):
        try:
            self.events.put({"kind": "update_available", "release": latest(self.args.release_tag)})
        except Exception as exc:
            self.events.put({"kind": "log", "text": f"Проверка обновлений: {exc}"})

    def update(self):
        if not self.release or self.busy or self.updating or self.preparing:
            return
        self.updating = True
        self.update_button.config(text="Скачиваем установщик…")
        self.refresh_versions()
        release = self.release
        arguments = ["--gui"]
        for flag in ("no_graphics", "backup_graphics", "gk1_graphics", "full"):
            if getattr(self.args, flag):
                arguments.append("--" + flag.replace("_", "-"))
        if self.game:
            arguments.extend(("--game-path", str(self.game)))

        def worker():
            try:
                download_and_launch(self.args.update_cache, release, arguments, current=self.args.release_tag)
            except Exception as exc:
                self.events.put({"kind": "update_error", "text": str(exc)})
            else:
                self.events.put({"kind": "update_started"})

        threading.Thread(target=worker, daemon=True).start()

    def refresh_versions(self):
        from aai2ru import BACKUP_DIR, load_manifest

        idle = not (self.busy or self.updating)
        enabled = "normal" if (idle and not self.preparing) else "disabled"
        # Allow changing folder even while searching drives; hide it during install/rollback.
        if self.busy:
            self.folder_button.grid_remove()
        else:
            self.folder_button.grid(row=0, column=1, sticky="e", padx=(12, 0))
            self.folder_button.config(state="normal" if idle else "disabled")
        if self.busy:
            self.version_bar.pack_forget()
            return

        manifest = load_manifest(self.game / BACKUP_DIR) if self.game and not self.args.preview else {}
        tag = self.args.release_tag
        current_sha = getattr(self.args, "content_sha", None)
        if not self.started:
            if self.ready and not self.args.preview:
                title, summary, cta, version_text = version_presentation(tag, current_sha, manifest)
                self.title.config(text=title)
                self.summary.config(text=summary)
            else:
                cta = "Установить перевод"
                version_text = f"Установщик {tag}" if tag else ""
            self.start_button.config(text=cta, state=enabled if self.ready else "disabled")
        else:
            _, _, _, version_text = version_presentation(tag, current_sha, manifest)

        if self.release:
            if not self.updating:
                self.update_button.config(text="Обновить установщик")
            self.update_button.config(state=enabled)
            self.update_button.grid(row=0, column=2, padx=(8, 0))
        else:
            self.update_button.grid_remove()

        self.version_label.config(text=version_text)

        if manifest.get("rollback"):
            self.rollback_button.config(state=enabled)
            self.rollback_button.grid(row=0, column=1, padx=(8, 0))
        else:
            self.rollback_button.grid_remove()

        if version_text or self.release or manifest.get("rollback"):
            pane = self.viewport.master
            self.version_bar.pack(side="bottom", fill="x", pady=(8, 0),
                                  before=pane if pane.winfo_manager() else None)
        else:
            self.version_bar.pack_forget()
        return manifest.get("rollback_tag") or "до последнего обновления"

    def restore(self):
        if self.busy or self.updating or self.preparing or not self.game:
            return
        tag = self.refresh_versions()
        if messagebox.askyesno("Вернуть предыдущую версию перевода",
                               f"Вернуть перевод ({tag})? Перед откатом закройте игру.",
                               parent=self.root):
            self.start(rollback=True)

    def prepare(self, gen=0, cancel=None):
        def emit(event):
            if cancel is not None and cancel.is_set():
                return False
            self.events.put({"gen": gen, **event})
            return True

        found_game = None
        chapters_ok = False
        try:
            import locate
            game = locate.find_game(
                self.args.game_path,
                progress=lambda s: emit({"kind": "log", "text": s}),
                cancel=cancel,
            )
            if cancel is not None and cancel.is_set():
                return
            if not game:
                emit({"kind": "missing"})
                return
            found_game = game
            from loading_assets import prepare, check_chapters
            from aai2ru import data_dir
            try:
                check_chapters(data_dir(self.args.data), lambda ev: emit(ev))
            except (OSError, ValueError, TypeError) as exc:
                emit({"kind": "log", "text": traceback.format_exc()})
                emit({"kind": "data_error", "text": str(exc)})
                return
            chapters_ok = True
            if cancel is not None and cancel.is_set():
                return
            assets = prepare(game, Path(self.temp.name))
            if not emit({"kind": "assets", **assets}):
                return
            from loading_audio import LoadingAudio
            audio = LoadingAudio()
            audio.start(game)
            if not emit({"kind": "audio", "audio": audio}):
                audio.stop()
                return
            emit({"kind": "ready", "path": str(game), "game": game})
        except Exception as exc:
            emit({"kind": "log", "text": traceback.format_exc()})
            emit({"kind": "prepare_error", "text": str(exc),
                  "game": found_game, "data_ok": chapters_ok})

    def choose_game(self):
        if self.updating or self.busy:
            return
        folder = filedialog.askdirectory(title="Выберите папку с GK12.exe")
        if folder:
            if self.audio:
                self.audio.stop()
                self.audio = None
            self.game = None
            self.data_ok = False
            self.ready = False
            self.preparing = True
            self.reset_progress()
            self.title.config(text="Ищем установленную игру")
            self.subtitle.config(text=folder)
            self.summary.config(text="Подготовка")
            self.update_music_status()
            self.args.game_path = folder
            self.refresh_versions()
            self._start_prepare()

    def reset_progress(self):
        self.started = self.active = self.last_progress = None
        self.graphics_detail = None
        self.completed.clear()
        self.elapsed.config(text="")
        self.overall.stop()
        self.overall.config(mode="determinate", value=0)
        self.overall.value = 0
        self.overall.pack_forget()
        self.expanded_phases.clear()
        for row in self.rows.values():
            row.reset()
        self.jump_button.pack_forget()
        self.viewport.master.pack(fill="both", expand=True)
        self.viewport.yview_moveto(0)
        self.start_button.config(text="Установить перевод", state="disabled", command=self.start)

    def start(self, rollback=False):
        if (not self.ready and not rollback) or self.busy or self.updating or self.preparing:
            return
        self.reset_progress()
        self.rollback = rollback
        self.busy = True
        self.started = time.monotonic()
        self.last_progress = self.started
        self.action.config(bg=BUSY_BG, highlightbackground=BUSY_EDGE, highlightthickness=1)
        self.start_button.config(state="disabled", text="Возвращаем…" if rollback else "Устанавливаем…",
                                 bg=BUSY_BG, fg=BUSY_TEXT, activebackground=BUSY_BG,
                                 disabledforeground=BUSY_TEXT)
        self.spinner.config(bg=BUSY_BG)
        self.spinner.pack(side="left", before=self.start_button, padx=(12, 0))
        self.animate_spinner()
        self.append_log("Предпросмотр установки: файлы игры не меняются." if self.args.preview else "Начинаем установку перевода.")
        self.folder_button.config(state="disabled")
        self.title.config(text="Возвращаем предыдущий перевод" if rollback else "Собираем русский перевод")
        self.progress_description = "Проверяем резервную копию" if rollback else "Готовим файлы игры"
        self.subtitle.config(text=self.progress_description)
        self.summary.config(text="Восстановление файлов" if rollback else f"Завершено этапов: 0 из {len(self.rows)}")
        if not self.overall.winfo_manager():
            self.overall.pack(fill="x", before=self.summary_row, pady=(0, 5))
        if rollback:
            self.viewport.master.pack_forget()
            self.overall.config(mode="indeterminate")
            self.overall.start()
        self.refresh_versions()
        threading.Thread(target=self.work, daemon=True).start()

    def work(self):
        args = copy.copy(self.args)
        args.game_path = str(self.game)
        args.progress = self.events.put
        args.rollback = self.rollback
        failure = None
        try:
            if args.preview:
                # Демонстрация интерфейса: этот путь не вызывает установщик.
                for key, title in PHASES:
                    if key not in self.rows:
                        continue
                    self.events.put({"kind": "phase", "id": key, "title": title})
                    for n in range(1, 9):
                        time.sleep(.6)
                        self.events.put({"kind": "progress", "id": key, "current": n, "total": 8})
                    self.events.put({"kind": "phase_done", "id": key})
                code = 0
            else:
                code = self.runner(args)
        except Exception as exc:
            self.events.put({"kind": "log", "text": traceback.format_exc()})
            if isinstance(exc, MemoryError):
                failure = "memory"
            code = 1
        self.events.put({"kind": "finished", "code": code, "failure": failure})

    def _overall_percent(self, active_key=None, active_fraction=0.0):
        total_weight = sum(PHASE_WEIGHTS.get(k, 1.0) for k in self.rows) or 1.0
        done_weight = sum(PHASE_WEIGHTS.get(k, 1.0) for k in self.completed if k in self.rows)
        if active_key and active_key not in self.completed and active_key in self.rows:
            done_weight += PHASE_WEIGHTS.get(active_key, 1.0) * max(0.0, min(1.0, active_fraction))
        return 100.0 * done_weight / total_weight

    def handle(self, event):
        kind = event.get("kind")
        if "gen" in event and event["gen"] != getattr(self, "_prepare_id", 0):
            if kind == "audio" and event.get("audio"):
                event["audio"].stop()
            return False
        if kind == "log":
            self.append_log(event["text"])
        elif kind == "update_available":
            self.release = event["release"]
            self.refresh_versions()
        elif kind == "update_error":
            self.updating = False
            self.refresh_versions()
            self.append_log(event["text"])
            messagebox.showerror("Обновление установщика", event["text"], parent=self.root)
        elif kind == "update_started":
            self.updating = False
            self.close()
            return True
        elif kind == "audio":
            if self.audio:
                self.audio.stop()
            self.audio = event["audio"]
            self.audio.set_volume(self.music_volume / 100)
        elif kind == "assets":
            if event.get("warning"):
                self.append_log(event["warning"])
            self.scenes = event.get("scenes", [])
            if event.get("background"):
                from PIL import Image

                with Image.open(event["background"]) as image:
                    self.hero_image = image.convert("RGB")
                self.background_size = None
                self.draw_hero_background()
        elif kind in ("ready", "prepare_error"):
            self.preparing = False
            if event.get("game") is not None:
                self.game = event["game"]
            elif event.get("path"):
                self.game = Path(event["path"])
            if kind == "ready" or event.get("data_ok"):
                self.data_ok = True
            self.ready = self.game is not None and self.data_ok
            if self.ready:
                self.append_log("Игра найдена: " + str(self.game))
            self.start_button.config(state="normal" if self.ready else "disabled")
            self.title.config(text="Перевод готов к установке" if self.ready else "Нужна папка игры")
            self.subtitle.config(text=str(self.game) if self.ready else event.get("text", ""))
            if kind == "prepare_error":
                self.append_log("Оформление: " + event["text"])
            if self.args.preview:
                self.summary.config(text="ПРЕДПРОСМОТР · файлы игры не изменяются")
            else:
                self.summary.config(text="Начните установку, когда игра закрыта")
            self.refresh_versions()
        elif kind == "missing":
            self.preparing = False
            self.title.config(text="Укажите папку игры")
            self.subtitle.config(text="Нажмите «Изменить папку…» и выберите папку с GK12.exe")
            self.summary.config(text="")
            self.refresh_versions()
        elif kind == "chapter":
            self.append_log(f"Глава {event['chapter']}: данные проверены, записей {event['count']}.")
        elif kind == "data_error":
            self.preparing = False
            self.ready = self.data_ok = False
            self.title.config(text="Не удалось проверить данные перевода")
            self.subtitle.config(text=event["text"])
            self.summary.config(text="Подробности в журнале")
            self.append_log("Ошибка данных: " + event["text"])
            self.refresh_versions()
        elif kind == "phase" and event.get("id") in self.rows:
            key = event["id"]
            self.append_log("Этап: " + event.get("title", key))
            self.active = key
            self.last_progress = time.monotonic()
            self._last_subtitle = None
            row = self.rows[key]
            row.set_state("В работе", active=True)
            row.bar.config(mode="indeterminate")
            row.bar.start()
            if not self.expanded_phases:
                self.open_phase(key)
            else:
                self.set_expanded_phases(self.expanded_phases | {key})
            self.title.config(text=row.title)
            self.progress_description = DESCRIPTIONS[key]
            self.subtitle.config(text=self.progress_description)
        elif kind == "progress" and event.get("id") in self.rows:
            key = event["id"]
            row = self.rows[key]
            self.last_progress = time.monotonic()
            self._last_subtitle = None
            total = event.get("total", 0)
            count = event.get("current", 0)
            detail = event.get("detail")
            label = detail_name(detail) if detail else DESCRIPTIONS[key]
            self.progress_description = label
            if total:
                row.bar.stop()
                row.bar.config(mode="determinate", value=100 * count / total)
                self.overall["value"] = self._overall_percent(key, count / total)
                row.set_state(f"{count} из {total}", active=key == self.active)
                self.progress_description += f" · {count} из {total}"
            row.record(detail, count, streaming=key == "graphics")
            if key == "graphics" and detail and detail != self.graphics_detail:
                self.graphics_detail = detail
                self.append_log(f"Графика: {detail} · обработано {count} из {total}")
            self.subtitle.config(text=self.progress_description)
        elif kind == "phase_done" and event.get("id") in self.rows:
            key = event["id"]
            row = self.rows[key]
            self.append_log("Этап завершён: " + row.title)
            self.completed.add(key)
            if self.active == key:
                self.active = None
                self.jump_button.pack_forget()
            row.finish()
            self.set_expanded_phases(self.expanded_phases - {key})
            self.overall["value"] = self._overall_percent()
            self.summary.config(text=f"Завершено этапов: {len(self.completed)} из {len(self.rows)}")
            if len(self.completed) == len(self.rows):
                self.last_progress = time.monotonic()
                self._last_subtitle = None
                self.title.config(text="Завершаем установку")
                self.progress_description = "Сохраняем итоговое состояние"
                self.subtitle.config(text=self.progress_description)
        elif kind == "finished":
            self.busy = False
            self.code = event["code"]
            self.spinner.pack_forget()
            if self.spinner_job is not None:
                self.root.after_cancel(self.spinner_job)
                self.spinner_job = None
            self.jump_button.pack_forget()
            self.action.config(bg=GOLD, highlightthickness=0)
            self.start_button.config(bg=GOLD, fg=BG, activebackground=GOLD_HOVER, disabledforeground="#4e4637")
            action = "Откат" if self.rollback else "Установка"
            self.append_log("Предпросмотр завершён." if self.args.preview else
                            f"{action}: {'готово' if not self.code else 'ошибка'}.")
            self.overall.stop()
            self.overall.config(mode="determinate")
            for row in self.rows.values():
                row.bar.stop()
            title = "Предыдущая версия перевода возвращена" if self.rollback else "Всё готово. Можно начинать!"
            if self.args.preview and not self.code:
                title = "Предпросмотр завершён"
            if self.code:
                title = f"{action}: ошибка"
                if self.active:
                    row = self.rows[self.active]
                    row.set_state("Ошибка", error=True)
                    title = f"Ошибка: {row.title.lower()}"
            self.title.config(text=title)
            if event.get("failure") == "memory":
                message = "Не хватило памяти для обработки файлов. Подробности в журнале."
            elif self.code:
                message = "Подробности ошибки — в журнале."
            elif self.args.preview:
                message = "Игра не изменена."
            else:
                message = "Выберите «Русский» в настройках игры."
            self.subtitle.config(text=message)
            if not self.code:
                self.overall["value"] = 100
                if self.audio:
                    self.audio.play_complete()
                self.start_button.config(text="Закрыть", state="normal", command=self.close)
            else:
                retry_label = "Повторить откат" if self.rollback else "Повторить установку"
                retry_cmd = (lambda: self.start(rollback=self.rollback)) if hasattr(self, "start") else self.close
                self.start_button.config(text=retry_label, state="normal", command=retry_cmd)
            self.refresh_versions()

    def poll(self):
        for _ in range(100):
            try:
                event = self.events.get_nowait()
            except queue.Empty:
                break
            try:
                if self.handle(event):
                    return
            except Exception:
                self.root.report_callback_exception(*sys.exc_info())
        self.root.after(60, self.poll)

    def tick(self):
        self.root.after(150, self.tick)
        if self.started and self.busy:
            now = time.monotonic()
            seconds = int(now - self.started)
            elapsed_text = f"{seconds // 60:02d}:{seconds % 60:02d}"
            if elapsed_text != getattr(self, "_last_elapsed", None):
                self._last_elapsed = elapsed_text
                self.elapsed.config(text=elapsed_text)
            if self.last_progress and now - self.last_progress >= 30:
                hint = f"{self.progress_description} · Этот шаг может занять несколько минут."
                if hint != getattr(self, "_last_subtitle", None):
                    self._last_subtitle = hint
                    self.subtitle.config(text=hint)
            scene = self.scenes[(seconds // 7) % len(self.scenes)] if self.scenes else None
            if scene and scene != getattr(self, "displayed_scene", None):
                self.displayed_scene = scene
                self.hero.itemconfigure(
                    self.hero_scene, text=scene,
                    state="hidden" if self.root.winfo_height() < 640 else "normal",
                )
        self.update_music_status()

    def animate_spinner(self):
        self.spinner_job = None
        if not self.busy:
            return
        span = round(self.overall.value * 3.6)
        start = -90
        if self.overall.target == 0:
            start = round(time.monotonic() * 260) % 360
            span = 76
        key = start, span
        if key != self.spinner_key:
            self.draw_ring(start, span)
            self.spinner_key = key
        self.spinner_job = self.root.after(40, self.animate_spinner)

    def draw_ring(self, start, span):
        self.spinner.delete("all")
        box = (5, 5, 27, 27)
        self.spinner.create_oval(*box, outline=BUSY_EDGE, width=3)
        if span >= 360:
            self.spinner.create_oval(*box, outline=BUSY_RING, width=3)
        elif span:
            # Tk angles go counter-clockwise from 3 o'clock; convert from clockwise.
            self.spinner.create_arc(*box, start=-start, extent=-span,
                                    style="arc", outline=BUSY_RING, width=3)

    def toggle_mute(self):
        if self.audio_status != "playing":
            return
        if self.music_volume > 0:
            self._saved_volume = self.music_volume
            self.music_slider.set(0)
            self.set_music_volume(0)
        else:
            restored = self._saved_volume or 35
            self.music_slider.set(restored)
            self.set_music_volume(restored)

    def set_music_volume(self, value):
        self.music_volume = round(float(value))
        if self.audio:
            self.audio.set_volume(self.music_volume / 100)
        self.update_music_status()

    def update_music_status(self):
        if self.audio and self.audio.available:
            status = "playing"
            text = "Музыка · выкл." if self.music_volume == 0 else f"Музыка · {self.music_volume}%"
        elif self.audio and self.audio.error:
            status, text = "error", "Музыка недоступна"
        elif self.started and not self.busy:
            status, text = "stopped", "Музыка остановлена"
        elif self.preparing or self.audio:
            status, text = "loading", "Загрузка музыки…"
        else:
            status, text = "unavailable", "Музыка недоступна"
        if status != self.audio_status:
            self.audio_status = status
            self.music_slider.state(["!disabled" if status == "playing" else "disabled"])
            if status == "playing":
                self.append_log("Музыка готова.")
            elif status == "error":
                self.append_log("Музыка недоступна: " + self.audio.error)
        fg = TEXT if status == "playing" else MUTED
        if (text, fg) != getattr(self, "_last_music_text", None):
            self._last_music_text = (text, fg)
            self.music_label.config(text=text, fg=fg)

    def append_log(self, message):
        line = time.strftime("%H:%M:%S") + "  " + message
        self.log.append(line)
        if self.log_text is not None and self.log_text.winfo_exists():
            follow = self.log_text.yview()[1] >= 0.999
            self.log_text.config(state="normal")
            self.log_text.insert("end", line + "\n")
            if follow:
                self.log_text.see("end")
            self.log_text.config(state="disabled")

    def report_ui_exception(self, exc_type, exc, tb):
        self.append_log("Ошибка интерфейса:\n" + "".join(traceback.format_exception(exc_type, exc, tb)))

    def show_log(self):
        if self.log_window is not None and self.log_window.winfo_exists():
            self.log_window.lift()
            return
        window = tk.Toplevel(self.root)
        self.log_window = window
        window.title("Журнал установки")
        window.geometry("860x470")
        text = tk.Text(window, width=110, height=28, bg=PANEL, fg=TEXT, wrap="word")
        self.log_text = text
        text.pack(fill="both", expand=True)
        text.insert("1.0", "\n".join(self.log) + "\n")
        text.config(state="disabled")
        text.see("end")

    def close(self):
        if self.busy or self.updating:
            messagebox.showinfo("Идёт обновление" if self.updating else "Перевод",
                                "Дождитесь окончания операции. Окно можно свернуть.")
            return
        self._prepare_cancel.set()
        if self.audio:
            self.audio.stop()
        self.temp.cleanup()
        for callback in self.root.tk.splitlist(self.root.tk.call("after", "info")):
            self.root.tk.call("after", "cancel", callback)
        self.root.destroy()


def launch(args, runner):
    app = Installer(args, runner)

    def mark_ready():
        if not announce_ready(args.release_tag):
            app.code = 1
            app.temp.cleanup()
            app.root.destroy()

    app.root.after_idle(mark_ready)
    app.root.mainloop()
    return app.code
