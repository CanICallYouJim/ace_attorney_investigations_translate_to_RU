"""Approved IG sprite playback in the launcher's Tk canvas."""

import ctypes
import math
import time

from PIL import Image, ImageTk

FRAME_SIZE = (96, 85)
SPRITE_SIZE = (1440, 765)
COLUMNS = 15
FRAME_COUNT = 105
FPS = 30
SPI_GETCLIENTAREAANIMATION = 0x1042


def animations_enabled():
    enabled = ctypes.c_int()
    try:
        ok = ctypes.windll.user32.SystemParametersInfoW(
            SPI_GETCLIENTAREAANIMATION, 0, ctypes.byref(enabled), 0)
    except AttributeError:
        return True
    return bool(enabled.value) if ok else True


class BrandLogo:
    def __init__(self, canvas, assets):
        self.canvas = canvas
        self.sprite_path = assets / "ig-animation.png"
        self.static = self.sprite = self.photo = None
        self.started = self.job = None
        self.frame = 0
        self.size = None
        try:
            with Image.open(assets / "ig-logo.png") as logo:
                self.static = logo.convert("RGBA")
        except OSError:
            return

        self.item = canvas.create_image(0, 0, anchor="ne")
        self.focus_outline = canvas.create_rectangle(0, 0, 0, 0, outline="#a7b7c7", state="hidden")
        if self.sprite_path.is_file():
            canvas.tag_bind(self.item, "<Enter>", self.play)
            canvas.tag_bind(self.item, "<Leave>", self.stop)
            canvas.tag_bind(self.item, "<ButtonRelease-1>", self.play)
            canvas.configure(takefocus=True)
            canvas.bind("<Return>", self.play, add="+")
            canvas.bind("<space>", self.play, add="+")
            canvas.bind("<FocusIn>", lambda _: canvas.itemconfigure(self.focus_outline, state="normal"), add="+")
            canvas.bind("<FocusOut>", lambda _: canvas.itemconfigure(self.focus_outline, state="hidden"), add="+")
        canvas.bind("<Destroy>", self.destroy, add="+")

    def layout(self, window_width):
        width = min(72, max(32, round(48 * math.sqrt(window_width / 660))))
        height = round(width * self.static.height / self.static.width)
        right, top = window_width - 28, 20
        self.canvas.coords(self.item, right, top)
        self.canvas.coords(self.focus_outline, right - width - 4, top - 4, right + 4, top + height + 4)
        if self.size != (width, height):
            self.size = width, height
            self.photo = ImageTk.PhotoImage(self.render_frame(), master=self.canvas)
            self.canvas.itemconfigure(self.item, image=self.photo)

    def render_frame(self):
        image = self.static
        if self.frame:
            width, height = FRAME_SIZE
            row, column = divmod(self.frame, COLUMNS)
            x, y = column * width, row * height
            image = self.sprite.crop((x, y, x + width, y + height))
        return image.resize(self.size, Image.Resampling.LANCZOS)

    def play(self, event=None):
        if self.started is not None or self.photo is None or not animations_enabled():
            return
        if self.sprite is None:
            try:
                with Image.open(self.sprite_path) as sprite:
                    if sprite.size != SPRITE_SIZE:
                        return
                    self.sprite = sprite.convert("RGBA")
            except OSError:
                return
        self.started = time.monotonic()
        self.tick()

    def tick(self):
        self.job = None
        elapsed = time.monotonic() - self.started
        frame = int(elapsed * FPS)
        if frame >= FRAME_COUNT:
            self.stop()
            return
        if self.frame != frame:
            self.frame = frame
            self.photo.paste(self.render_frame())
        delay = max(1, math.ceil(1000 * ((frame + 1) / FPS - elapsed)))
        self.job = self.canvas.after(delay, self.tick)

    def stop(self, event=None):
        self.cancel()
        if self.frame:
            self.frame = 0
            self.photo.paste(self.render_frame())

    def cancel(self):
        if self.job is not None:
            self.canvas.after_cancel(self.job)
            self.job = None
        self.started = None

    def destroy(self, event):
        if event.widget is not self.canvas:
            return
        self.cancel()
        if self.sprite is not None:
            self.sprite.close()
        self.static.close()
        self.sprite = self.static = self.photo = None
