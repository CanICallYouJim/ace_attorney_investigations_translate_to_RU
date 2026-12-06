"""Reusable Tkinter widgets and theme constants for the AAI2-RU launcher."""
from __future__ import annotations

import math
import time
import tkinter as tk

BG, PANEL, TEXT, MUTED = "#101923", "#162330", "#eff4f5", "#a7b7c7"
BORDER, HOVER_PANEL = "#243648", "#1d2f40"
GOLD, GOLD_HOVER, CYAN = "#e5be79", "#f0cd90", "#70d4d0"
ACTIVE_PANEL, ACTIVE_HEADER = "#172a36", "#203d49"
BUSY_BG, BUSY_TEXT, BUSY_EDGE, BUSY_RING = "#1b3f46", "#edf9f7", "#39646c", "#8de3d9"

DETAIL_NAMES = {
    "script_ger": "Реплики пяти глав", "script_ger_trial": "Вступление и общая механика",
    "strings_ger_main": "Улики, профили и меню", "strings_ger": "Общие подписи",
    "gk1_script_ger": "Реплики первой игры", "gk1_script_ger_trial": "Вступление первой игры",
    "font_data.unity3d": "Кириллица и размеры символов",
    "gk2_mapbg": "Фоны и карты", "gk2_mapobj": "Предметы на картах",
    "gk2_upcut": "Иллюстрации и крупные планы", "gk2_upcutlocal": "Надписи на иллюстрациях",
    "gk2_cutdata": "Данные сцен", "gk2_cutobj": "Объекты в сценах",
    "gk2_cutobjlocal": "Надписи в сценах", "gk2_bustup": "Портреты",
    "gk2_movie": "Ролики", "gk2_se": "Звуки и выкрики",
    "gk2_modelitem": "Модели улик", "gk2_modelitemlocal": "Надписи на моделях улик",
    "gk2_idcom": "Оформление диалогов", "gk2_idlocal": "Подписи диалогов",
    "gk2_logicchess": "Логические шахматы", "gk2_logickeyword": "Карточки логики",
    "gk2_logickeywordlocal": "Надписи на карточках логики", "gk2_openinglocal": "Заставки",
    "gk_common_ingameui": "Игровой интерфейс",
    "localization-assets-german(de)": "Изображения интерфейса",
    "localization-asset-tables-german(de)": "Привязки изображений интерфейса",
}


def detail_name(detail: str) -> str:
    direct = DETAIL_NAMES.get(detail)
    if direct:
        return direct
    stem = detail.removesuffix("_trial").replace("_classic", "").removesuffix("classic")
    name = DETAIL_NAMES.get(stem)
    if not name:
        return detail
    suffixes = []
    if "classic" in detail:
        suffixes.append("классика")
    if detail.endswith("_trial"):
        suffixes.append("вступление")
    return " · ".join([name, *suffixes])


def bind_hover(widget, normal_bg, hover_bg, normal_fg=None, hover_fg=None):
    def enter(_):
        if str(widget.cget("state")) != "disabled":
            widget.config(bg=hover_bg, **({"fg": hover_fg} if hover_fg else {}))

    def leave(_):
        widget.config(bg=normal_bg, **({"fg": normal_fg} if normal_fg else {}))

    widget.bind("<Enter>", enter, add="+")
    widget.bind("<Leave>", leave, add="+")


class MusicSlider(tk.Canvas):
    """Compact dark-themed slider replacing clam's boxy ttk.Scale."""
    def __init__(self, master, *, length=172, value=35, command=None):
        super().__init__(master, width=length, height=20, bg=BG,
                         highlightthickness=0, takefocus=True)
        self._length = length
        self._value = float(value)
        self._command = command
        self._disabled = False
        self._pad = 6
        self._knobs = {}
        self.bind("<Configure>", lambda e: self._draw())
        self.bind("<Button-1>", self._drag)
        self.bind("<B1-Motion>", self._drag)
        self.bind("<Left>", lambda e: self._step(-5))
        self.bind("<Right>", lambda e: self._step(5))
        self.bind("<Home>", lambda e: self._set_from_user(0))
        self.bind("<End>", lambda e: self._set_from_user(100))
        self._draw()

    def _knob_photo(self, color):
        photo = self._knobs.get(color)
        if photo is not None:
            return photo
        try:
            from PIL import Image, ImageDraw, ImageTk
            size = 14
            scale = 4
            img = Image.new("RGBA", (size * scale, size * scale), (0, 0, 0, 0))
            draw = ImageDraw.Draw(img)
            draw.ellipse((2, 2, size * scale - 3, size * scale - 3), fill=color)
            photo = ImageTk.PhotoImage(img.resize((size, size), Image.Resampling.LANCZOS), master=self)
            self._knobs[color] = photo
            return photo
        except Exception:
            return None

    def set(self, value):
        self._value = max(0.0, min(100.0, float(value)))
        self._draw()

    def state(self, statespec):
        if "disabled" in statespec:
            self._disabled = True
        elif "!disabled" in statespec:
            self._disabled = False
        self.config(cursor="" if self._disabled else "hand2")
        self._draw()

    def _step(self, delta):
        if not self._disabled:
            self._set_from_user(self._value + delta)
        return "break"

    def _drag(self, event):
        if self._disabled:
            return
        self.focus_set()
        width = max(1, self.winfo_width() - 2 * self._pad)
        fraction = (event.x - self._pad) / width
        self._set_from_user(fraction * 100.0)

    def _set_from_user(self, value):
        value = max(0.0, min(100.0, float(value)))
        self._value = value
        self._draw()
        if self._command:
            self._command(value)
        return "break"

    def _draw(self):
        self.delete("all")
        w = max(self._length, self.winfo_width())
        h = max(20, self.winfo_height())
        cy = h // 2
        left, right = self._pad, w - self._pad
        span = max(1, right - left)
        knob_x = round(left + span * (self._value / 100.0))
        track_color = "#233343"
        fill_color = "#495867" if self._disabled else CYAN
        knob_color = "#5a6b7c" if self._disabled else TEXT
        self.create_rectangle(left, cy - 2, right, cy + 2, fill=track_color, outline="")
        if knob_x > left:
            self.create_rectangle(left, cy - 2, knob_x, cy + 2, fill=fill_color, outline="")
        photo = self._knob_photo(knob_color)
        if photo is not None:
            self.create_image(knob_x, cy, image=photo)
        else:
            r = 6
            self.create_oval(knob_x - r, cy - r, knob_x + r, cy + r,
                             fill=knob_color, outline=BG, width=1)


class AnimatedBar(tk.Canvas):
    """Ease toward measured progress; runs its timer only while animating."""
    def __init__(self, master, **kwargs):
        kwargs.pop("style", None)
        kwargs.pop("maximum", None)
        super().__init__(master, height=8, bg="#223242", highlightthickness=0, **kwargs)
        self.target = self.value = 0.0
        self.mode = "determinate"
        self.running = False
        self.born = time.monotonic()
        self.drawn = None
        self._job = None
        self.bind("<Configure>", lambda e: self._schedule())
        self.bind("<Destroy>", self._on_destroy, add="+")

    def _on_destroy(self, event):
        if event.widget is self and self._job is not None:
            try:
                self.after_cancel(self._job)
            except tk.TclError:
                pass
            self._job = None

    def _schedule(self):
        if self._job is None:
            self._job = self.after(33, self.animate)

    def config(self, **kwargs):
        changed = False
        if "mode" in kwargs:
            self.mode = kwargs.pop("mode")
            changed = True
        if "value" in kwargs:
            self.target = max(0.0, min(100.0, float(kwargs.pop("value"))))
            changed = True
        if kwargs:
            super().config(**kwargs)
        if changed:
            self._schedule()

    configure = config

    def __setitem__(self, key, value):
        self.config(**{key: value})

    def start(self, interval=None):
        self.running = True
        self._schedule()

    def stop(self):
        self.running = False
        self._schedule()

    def animate(self):
        self._job = None
        self.value += (self.target - self.value) * .18
        if abs(self.target - self.value) < .05:
            self.value = self.target
        width, height = self.winfo_width(), self.winfo_height()
        age = time.monotonic() - self.born
        if self.mode == "indeterminate" and self.running:
            span = width * .25
            left = (width - span) * (.5 - .5 * math.cos(age * 1.8))
            right = left + span
        else:
            left, right = 0, width * self.value / 100
        bounds = (width, height, round(left), round(right), self.running)
        if bounds != self.drawn:
            self.drawn = bounds
            self.delete("all")
            if right > left:
                self.create_rectangle(left, 0, right, height, fill=CYAN, outline="")
        if (self.mode == "indeterminate" and self.running) or self.value != self.target:
            self._job = self.after(33, self.animate)


class PhaseSection(tk.Frame):
    def __init__(self, master, title, description, toggle, reveal):
        super().__init__(master, bg=PANEL, highlightthickness=1, highlightbackground=PANEL)
        self.title = title
        self.description = description
        self.entries = {}
        self.count = 0
        self.all_records = False
        self.header = tk.Frame(self, bg=PANEL)
        self.header.pack(fill="x")
        self.header.columnconfigure(0, weight=1)
        self.button = tk.Button(self.header, anchor="w", bg=PANEL, fg=TEXT, width=1,
                                relief="flat", bd=0, padx=12, pady=5, cursor="hand2",
                                activebackground=ACTIVE_HEADER, activeforeground=TEXT,
                                highlightcolor=CYAN, highlightthickness=1,
                                font=("Segoe UI", 10), command=toggle)
        self.button.grid(row=0, column=0, sticky="nsew")
        self.button.bind("<Return>", lambda e: self.button.invoke() or "break")
        self.button.bind("<FocusIn>", lambda e: reveal())
        self.status = tk.Label(self.header, bg=PANEL, fg=MUTED, anchor="e",
                               padx=11, font=("Segoe UI", 9), cursor="hand2")
        self.status.grid(row=0, column=1, sticky="ns")
        self.status.bind("<ButtonRelease-1>", lambda e: toggle())
        self.details = tk.Frame(self, bg=ACTIVE_PANEL, padx=29, pady=5)
        controls = tk.Frame(self.details, bg=ACTIVE_PANEL)
        controls.pack(fill="x")
        self.bar = AnimatedBar(controls)
        self.bar.config(height=4)
        self.bar.pack(side="left", fill="x", expand=True, pady=(1, 4))
        self.records = tk.Label(self.details, bg=ACTIVE_PANEL, fg=MUTED, anchor="w",
                                justify="left", font=("Segoe UI", 9))
        self.records.pack(fill="x")
        self.more = tk.Button(controls, command=self.toggle_records, bg=ACTIVE_PANEL,
                              fg=CYAN, relief="flat", bd=0, cursor="hand2", padx=0, pady=2,
                              activebackground=ACTIVE_HEADER, activeforeground=TEXT,
                              font=("Segoe UI", 9))
        self.set_records()
        self.set_state("Ожидание")
        self.expand(False)

    def set_state(self, value, *, active=False, error=False):
        background = ACTIVE_HEADER if active else PANEL
        border = CYAN if active else GOLD if error else PANEL
        self.config(highlightbackground=border)
        self.header.config(bg=background)
        self.button.config(bg=background)
        color = GOLD if error else TEXT if active else CYAN if value == "Готово" else MUTED
        self.status.config(text=value, bg=background, fg=color)

    def expand(self, show):
        arrow = "▾" if show else "▸"
        self.button.config(text=f"{arrow}  {self.title}")
        if show:
            self.details.pack(fill="x")
        else:
            self.details.pack_forget()
            self.all_records = False
            self.set_records()

    def set_records(self):
        records = list(self.entries.items())
        if not self.all_records:
            records = records[-3:]
        self.records.config(text="\n".join(
            f"{'✓' if done else '•'}  {detail_name(name)}"
            for name, done in records
        ) if records else self.description)
        if len(self.entries) > 3:
            self.more.config(text="Свернуть список" if self.all_records else f"Все записи ({len(self.entries)})")
            self.more.pack(side="right", padx=(10, 0))
        else:
            self.more.pack_forget()

    def toggle_records(self):
        self.all_records = not self.all_records
        self.set_records()

    def record(self, name, count, streaming):
        if name:
            self.entries[name] = not streaming or count > self.count or self.entries.get(name, False)
            self.set_records()
        self.count = count

    def finish(self):
        self.entries = dict.fromkeys(self.entries, True)
        self.set_records()
        self.set_state("Готово")
        self.bar.stop()
        self.bar.config(mode="determinate", value=100)

    def reset(self):
        self.entries.clear()
        self.count = 0
        self.set_records()
        self.set_state("Ожидание")
        self.expand(False)
        self.bar.stop()
        self.bar.config(mode="determinate", value=0)
        self.bar.value = 0
