"""Optional installer music, read from the player's installed game.

No game audio is shipped with the installer. Decoding happens off the GUI thread
and stays in memory. Attenuation changes only PCM samples, never the Windows
mixer or the game's audio settings.
"""
from __future__ import annotations

import array
import ctypes
import io
import math
import sys
import threading
import traceback
import wave
from pathlib import Path


def _synthesize_chime(rate: int, channels: int) -> array.array:
    """Short triumphant chime (C5-E5-G5-C6) in PCM16, interleaved for ``channels``."""
    notes = (
        (0.00, 0.55, 523.25, 0.24),
        (0.11, 0.60, 659.25, 0.24),
        (0.22, 0.70, 783.99, 0.26),
        (0.35, 1.85, 1046.50, 0.36),
        (0.35, 1.85, 523.25, 0.16),
        (0.35, 1.85, 783.99, 0.14),
    )
    total_frames = max(1, round(2.3 * rate))
    try:
        import numpy as np

        mix = np.zeros(total_frames, dtype=np.float64)
        for start_s, dur_s, freq, amp in notes:
            i0 = round(start_s * rate)
            n = min(round(dur_s * rate), total_frames - i0)
            if n <= 0:
                continue
            t = np.arange(n, dtype=np.float64) / rate
            attack = np.minimum(1.0, t / 0.012)
            decay = np.exp(-3.2 * t / dur_s)
            wave_val = np.sin(2.0 * math.pi * freq * t) + 0.25 * np.sin(4.0 * math.pi * freq * t)
            mix[i0:i0 + n] += amp * attack * decay * wave_val
        mono = np.clip(np.round(mix * 24000.0), -32768, 32767).astype(np.int16)
        if channels > 1:
            mono = np.repeat(mono, channels)
        out = array.array("h")
        out.frombytes(mono.tobytes())
        return out
    except Exception:
        mix = [0.0] * total_frames
        two_pi = 2.0 * math.pi
        for start_s, dur_s, freq, amp in notes:
            i0 = round(start_s * rate)
            n = min(round(dur_s * rate), total_frames - i0)
            for k in range(n):
                t = k / rate
                env = min(1.0, t / 0.012) * math.exp(-3.2 * t / dur_s)
                mix[i0 + k] += amp * env * (math.sin(two_pi * freq * t) + 0.25 * math.sin(2.0 * two_pi * freq * t))
        out = array.array("h")
        for val in mix:
            sample = max(-32768, min(32767, round(val * 24000.0)))
            for _ in range(channels):
                out.append(sample)
        return out


class _WavePlayer:
    """Queue short PCM blocks so gain changes leave the track position intact."""

    def __init__(self, wav: bytes):
        from ctypes import wintypes

        class Format(ctypes.Structure):
            _fields_ = [("tag", wintypes.WORD), ("channels", wintypes.WORD),
                        ("rate", wintypes.DWORD), ("bytes_per_sec", wintypes.DWORD),
                        ("block", wintypes.WORD), ("bits", wintypes.WORD),
                        ("extra", wintypes.WORD)]

        class Header(ctypes.Structure):
            _fields_ = [("data", ctypes.c_void_p), ("length", wintypes.DWORD),
                        ("recorded", wintypes.DWORD), ("user", ctypes.c_size_t),
                        ("flags", wintypes.DWORD), ("loops", wintypes.DWORD),
                        ("next", ctypes.c_void_p), ("reserved", ctypes.c_size_t)]

        with wave.open(io.BytesIO(wav), "rb") as source:
            channels, width, rate, frames, _, _ = source.getparams()
            if width != 2:
                raise ValueError("Музыка должна быть в формате PCM16.")
            self.pcm = source.readframes(frames)
        if not self.pcm:
            raise ValueError("Звуковая дорожка пуста.")
        self.channels = channels
        self.rate = rate
        self.offset = 0
        self.chime_pcm: array.array | None = None
        self.chime_pos = 0
        self.duck_total = 0
        self.duck_pos = 0
        block_size = max(1, rate // 40) * channels * width
        self.format = Format(1, channels, rate, rate * channels * 2,
                             channels * 2, 16, 0)
        self.dll = ctypes.WinDLL("winmm")
        self.handle = ctypes.c_void_p()
        self.blocks = []
        code = self.dll.waveOutOpen(ctypes.byref(self.handle), wintypes.UINT(-1),
                                    ctypes.byref(self.format), None, None, 0)
        self._check(code)
        try:
            for _ in range(3):
                buffer = ctypes.create_string_buffer(block_size)
                header = Header(ctypes.addressof(buffer), block_size, 0, 0, 0, 0, None, 0)
                self._check(self.dll.waveOutPrepareHeader(self.handle,
                            ctypes.byref(header), ctypes.sizeof(header)))
                self.blocks.append((buffer, header))
        except Exception:
            self.close()
            raise

    @staticmethod
    def _check(code: int) -> None:
        if code:
            raise RuntimeError(f"Аудиоустройство недоступно (WinMM {code}).")

    def trigger_chime(self, duck_seconds: float = 5.0) -> None:
        self.chime_pcm = _synthesize_chime(self.rate, self.channels)
        self.chime_pos = 0
        self.duck_total = max(0, round(duck_seconds * self.rate))
        self.duck_pos = 0

    def _duck_gain(self, frame: int) -> float:
        if self.duck_total <= 0 or frame >= self.duck_total:
            return 1.0
        fade_down = max(1, round(0.15 * self.rate))
        fade_up = max(1, round(1.2 * self.rate))
        floor = 0.05
        if frame < fade_down:
            return 1.0 - (1.0 - floor) * (frame / fade_down)
        if frame >= self.duck_total - fade_up:
            return floor + (1.0 - floor) * ((frame - (self.duck_total - fade_up)) / fade_up)
        return floor

    def _next_block(self, size: int, volume: float) -> bytes:
        end = self.offset + size
        block = self.pcm[self.offset:end]
        remaining = size - len(block)
        if remaining:
            loops, tail = divmod(remaining, len(self.pcm))
            block += self.pcm * loops + self.pcm[:tail]
        self.offset = end % len(self.pcm)
        chime_pcm = getattr(self, "chime_pcm", None)
        duck_total = getattr(self, "duck_total", 0)
        duck_pos = getattr(self, "duck_pos", 0)
        ducking = duck_pos < duck_total
        has_chime = chime_pcm is not None and self.chime_pos < len(chime_pcm)
        if not ducking and not has_chime:
            if volume == 0:
                return bytes(size)
            if volume == 1:
                return block
            samples = array.array("h", block)
            return array.array("h", (round(sample * volume) for sample in samples)).tobytes()
        if volume == 0:
            frames = size // (2 * self.channels)
            if ducking:
                self.duck_pos = min(duck_total, duck_pos + frames)
            if has_chime:
                self.chime_pos = min(len(chime_pcm), self.chime_pos + frames * self.channels)
                if self.chime_pos >= len(chime_pcm):
                    self.chime_pcm = None
            return bytes(size)
        samples = array.array("h", block)
        ch = self.channels
        frames = len(samples) // ch
        out = array.array("h", [0] * len(samples))
        for f in range(frames):
            gain = volume * (self._duck_gain(duck_pos + f) if ducking else 1.0)
            base = f * ch
            for c in range(ch):
                val = samples[base + c] * gain
                if has_chime and self.chime_pos < len(chime_pcm):
                    val += chime_pcm[self.chime_pos] * volume
                    self.chime_pos += 1
                out[base + c] = max(-32768, min(32767, round(val)))
        if ducking:
            self.duck_pos = min(duck_total, duck_pos + frames)
        if chime_pcm is not None and self.chime_pos >= len(chime_pcm):
            self.chime_pcm = None
        return out.tobytes()

    def pump(self, volume: float) -> None:
        for buffer, header in self.blocks:
            if header.flags & 0x10:  # WHDR_INQUEUE
                continue
            pcm = self._next_block(header.length, volume)
            ctypes.memmove(buffer, pcm, header.length)
            self._check(self.dll.waveOutWrite(self.handle, ctypes.byref(header), ctypes.sizeof(header)))

    def close(self) -> None:
        if not self.handle:
            return
        self.dll.waveOutReset(self.handle)
        for _, header in self.blocks:
            self.dll.waveOutUnprepareHeader(self.handle, ctypes.byref(header), ctypes.sizeof(header))
        self.dll.waveOutClose(self.handle)
        self.handle = ctypes.c_void_p()


class LoadingAudio:
    """Asynchronous looping background music with a quiet failure path.

    Call ``start(game_root)`` once a game is found, ``set_volume(float)`` from
    the slider, and ``stop()`` on completion or window close. ``available``
    becomes true after playback opens; ``error`` explains unavailable audio.
    A missing audio device or codec must never prevent installation.
    """

    def __init__(self, volume: float = 0.35):
        self.volume = max(0.0, min(1.0, volume))
        self.available = False
        self.error: str | None = None
        self._lock = threading.RLock()
        self._cancel: threading.Event | None = None
        self._thread: threading.Thread | None = None
        self._pending_chime: float | None = None

    def start(self, game_root: str | Path) -> None:
        """Start loading immediately; never block the Tk event loop."""
        self.stop()
        self.error = None
        if sys.platform != "win32":
            self.error = "Музыка доступна только в Windows."
            return
        cancel = threading.Event()
        self._cancel = cancel
        self._thread = threading.Thread(
            target=self._play, args=(Path(game_root), cancel),
            name="installer-music", daemon=True)
        self._thread.start()

    def _play(self, game_root: Path, cancel: threading.Event) -> None:
        try:
            from stream_bundle import open_bundle

            bundles = game_root / "GK12_Data/StreamingAssets/aa/StandaloneWindows64"
            candidates = sorted(bundles.glob("gk2_bgm_trial_assets_all_*.bundle"))
            if not candidates:
                candidates = sorted(bundles.glob("gk2_bgm_assets_all_*.bundle"))
            if not candidates:
                raise FileNotFoundError("Музыкальный бандл игры не найден.")
            with open_bundle(candidates[0]) as env:
                if cancel.is_set():
                    return
                clip = next((obj for obj in env.objects
                             if obj.type.name == "AudioClip"
                             and obj.peek_name() == "BGM_04"), None)
                if clip is None:
                    raise LookupError("Фоновая композиция игры не найдена.")
                samples = clip.read().samples
                wav = next((data for name, data in samples.items()
                            if name.lower().endswith(".wav")), None)
            if not wav or wav[:4] != b"RIFF":
                raise ValueError("Не удалось декодировать музыку игры.")
            # Release the bundle before installation starts its heavier work.
            del samples, clip, env
            if cancel.is_set():
                return
            player = _WavePlayer(wav)
            del wav
            try:
                with self._lock:
                    if cancel.is_set():
                        return
                    player.pump(self.volume)
                    self.available = True
                while not cancel.wait(.01):
                    with self._lock:
                        duck = self._pending_chime
                        self._pending_chime = None
                    if duck is not None:
                        player.trigger_chime(duck)
                    player.pump(self.volume)
            finally:
                player.close()
                with self._lock:
                    if self._cancel is cancel:
                        self.available = False
        except Exception as exc:
            with self._lock:
                if not cancel.is_set():
                    self.error = traceback.format_exc()

    def set_volume(self, volume: float) -> None:
        self.volume = max(0.0, min(1.0, volume))

    def play_complete(self, duck_seconds: float = 5.0) -> None:
        """Play a short completion chime while ducking background music."""
        with self._lock:
            if self.available:
                self._pending_chime = duck_seconds

    def stop(self) -> None:
        """Stop sound immediately; decoding and cleanup finish asynchronously."""
        with self._lock:
            if self._cancel:
                self._cancel.set()
            self.available = False

    def wait_closed(self, timeout: float = 5.0) -> None:
        """Optional shutdown hook for callers outside the UI thread."""
        thread = self._thread
        if thread and thread is not threading.current_thread():
            thread.join(timeout)
