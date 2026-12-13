"""Temporal FFT — pick a clip and where the result goes.

The command-line script needed the file names up front. This window asks.
"""

from __future__ import annotations

import ctypes
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import tkinter as tk
import urllib.request
import webbrowser
from tkinter import filedialog, messagebox

import cv2
import numpy as np
from PIL import Image, ImageTk

try:
    import segno  # only for the help QR: the zip version runs without it
except ImportError:
    segno = None

from temporal import SPECTRUM_FPS, Stopped, add_audio, find_ffmpeg, _progress_line, clip_needs_disk, filter_clip, fit_size, load_frames, render_clip, write_video

BG = "#10120f"
RAISED = "#242824"
TEXT = "#f3f1e8"
MUTED = "#9aa194"
ACCENT = "#d6f25c"
DARK = "#16180f"
TROUGH = "#2c312b"
RED = "#ff4d3a"
LINE = "#31362f"
ABOUT_EN = "Donate to Dr. Baysinger. He promises to spend it on hookers and beer."
ABOUT_BG = "Дарете на Dr. Baysinger. Той обещава да ги изхарчи за курви и бело."
REVOLUT = "revolut.me/georgi09qc"
BTC = (
    "bc1qr84akpfry7sjs6759wwq722fyert9apcarpst6",
    "bc1p6hp5q20u9t9upsjt7425wgqdrs0cr8wnnlf9atu24z92pzsnq85q62uc8e",
)

MODES = ("highpass", "lowpass", "bandpass", "spectrum")
SAVE_TYPES = (("MP4", "*.mp4"), ("AVI", "*.avi"))
# The Windows version. The arrow for a new version compares the GitHub release tag with it.
VERSION = "2.2"
LATEST_RELEASE = "https://api.github.com/repos/smouky577/temporal-fft/releases/latest"

HELP_BG = """TEMPORAL FFT – как работи
Всеки пиксел и всеки цвят се следи във времето: колко бързо се мени. 1 Hz = веднъж в секунда. Най-бързото, което се вижда, е половината от fps (15 Hz при 30 fps).

БУТОНИ
• Отвори клип – избира клип.
• Обработи – питаш къде да се запише, после чете клипа, филтрира го и записва резултата там.
• Отказ – спира обработката.
• Пусни / Спри – пуска клипа, след обработка – резултата. Плъзгачът над него мести кадъра.

РЕЖИМИ
• Бързи – усилва това, което се мени по-бързо от Граница: трептене, вибрации.
• Бавни – оставя само промените, по-бавни от Граница. Бързото и шумът се размазват.
• Лента – усилва само честотите между Долна и Горна.
• Спектър – всеки кадър е една честота между Долна и Горна. Светлото е силно движение с тази честота. Записва се с 10 кадъра/с, без звук.

ИЗГЛЕД
• Двата изключени – движението се рисува върху сиво.
• Цветове – картината остава, усиленото се добавя върху нея.
• Черно-бяло – същото, но в черно-бяло.
Включва се само единият.

ПЛЪЗГАЧИ
• Граница (Бързи, Бавни) – 0,2–12 Hz.
• Долна и Горна (Лента, Спектър) – 0,1–16 Hz.
• Усилване – колко силно е движението, 0,5–8×. При Спектър – колко светъл е.
• Бавни в сиво: Усилване 1–20×, неподвижното става сиво. Махат се общите промени на целия кадър (яркост на камерата). За големи усилвания ползвай стойка.

РАЗМЕР
• Ширина – 320–1920 px, до нея се вижда височината. Оригинал – без смаляване.
• Време – 1–60 сек от началото. Цял клип – целият.
Голям размер и дълъг клип искат много памет и време."""

HELP_EN = """TEMPORAL FFT – how it works
Every pixel and every color is followed through time: how fast it changes. 1 Hz = once a second. The fastest you can see is half the fps (15 Hz at 30 fps).

BUTTONS
• Open clip – picks a clip.
• Process – asks where to save, then reads the clip, filters it and saves the result there.
• Cancel – stops the processing.
• Play / Stop – plays the clip, after processing – the result. The slider above it moves the frame.

MODES
• Fast – amplifies what changes faster than the Cutoff: flicker, vibration.
• Slow – keeps only the changes slower than the Cutoff. Quick motion and noise blur away.
• Band – amplifies only the speeds between Low and High.
• Spectrum – every frame is one speed between Low and High. Bright means strong motion at that speed. Saved at 10 frames/s, no sound.

LOOK
• Both off – the motion is drawn on gray.
• Colors – the picture stays, the amplified part is added to it.
• Black & white – the same, in black and white.
Only one can be on.

SLIDERS
• Cutoff (Fast, Slow) – 0.2–12 Hz.
• Low and High (Band, Spectrum) – 0.1–16 Hz.
• Gain – how strong the motion is, 0.5–8×. In Spectrum – how bright it is.
• Slow on gray: Gain 1–20×, still areas turn gray. Changes of the whole frame (camera brightness) are taken away. For high gain use a stand.

SIZE
• Width – 320–1920 px, the height is shown next to it. Original – not scaled down.
• Duration – 1–60 sec from the start. Whole clip – all of it.
A big size and a long clip need a lot of memory and time."""


def help_qr_image(text: str, cell: int, quiet: int = 4) -> Image.Image:
    """QR code with the help text: black on white, UTF-8, level L, [quiet] modules of margin, [cell] px per module."""
    qr = segno.make_qr(text, error="l", boost_error=False, encoding="utf-8")
    rows = [list(row) for row in qr.matrix]
    modules = len(rows)
    dots = np.array(rows, dtype=bool)
    image = np.full((modules + quiet * 2, modules + quiet * 2), 255, np.uint8)
    image[quiet:quiet + modules, quiet:quiet + modules][dots] = 0
    big = np.repeat(np.repeat(image, cell, axis=0), cell, axis=1)
    return Image.fromarray(big, "L")


def version_tuple(text: str) -> tuple[int, ...]:
    parts = []
    for bit in text.strip().lstrip("vV").split("."):
        digits = "".join(ch for ch in bit if ch.isdigit())
        parts.append(int(digits) if digits else 0)
    return tuple(parts)


def is_newer(candidate: str, current: str) -> bool:
    """Compares dotted versions number by number, so 2.0 > 1.9 and 1.10 > 1.9."""
    a, b = version_tuple(candidate), version_tuple(current)
    size = max(len(a), len(b))
    return a + (0,) * (size - len(a)) > b + (0,) * (size - len(b))


def find_new_version() -> tuple[str, str] | None:
    """Asks GitHub for the latest release. Returns (version, page) only if it is newer. Blocking."""
    try:
        request = urllib.request.Request(
            LATEST_RELEASE,
            headers={"Accept": "application/vnd.github+json", "User-Agent": "TemporalFFT-Windows"},
        )
        with urllib.request.urlopen(request, timeout=5) as response:
            if response.status != 200:
                return None
            data = json.loads(response.read().decode("utf-8"))
        latest = str(data.get("tag_name", "")).strip().lstrip("vV")
        page = str(data.get("html_url", ""))
        # A release with only the phone APK is no news for Windows.
        names = [str(asset.get("name", "")).lower() for asset in data.get("assets", []) or []]
        windows = any(name.endswith((".exe", ".zip")) for name in names)
        if latest and windows and page.startswith("https://github.com/") and is_newer(latest, VERSION):
            return latest, page
    except Exception:
        pass
    return None

UI = {
    "bg": {
        "hint": "бързи  ·  бавни  ·  лента  ·  спектър  ·  размер",
        "placeholder": "Отвори клип\nПосле избери къде да се запише резултатът",
        "detail": "Отвори клип. Резултатът се записва където посочиш.",
        "highpass": "Бързи",
        "lowpass": "Бавни",
        "bandpass": "Лента",
        "spectrum": "Спектър",
        "size": "Размер",
        "gray": "Черно-бяло",
        "gray_on": "Черно-бяло ВКЛ",
        "colors": "Цветове",
        "colors_on": "Цветове ВКЛ",
        "original": "Оригинал",
        "original_on": "Оригинал ВКЛ",
        "whole": "Цял клип",
        "whole_on": "Цял клип ВКЛ",
        "play": "Пусни",
        "stop": "Спри",
        "open": "Отвори клип",
        "run": "Обработи",
        "cancel": "Отказ",
        "cutoff": "Граница",
        "low": "Долна",
        "high": "Горна",
        "gain": "Усилване",
        "width": "Ширина",
        "length": "Време",
        "original_size": "оригинал",
        "whole_clip": "цял клип",
        "sec": "сек",
        "fps": "кадъра/сек",
        "open_title": "Избери клип",
        "save_title": "Къде да се запише",
        "video": "Видео",
        "all_files": "Всички файлове",
        "cannot_open": "Не мога да отворя този клип.",
        "no_frames": "Клипът няма кадри.",
        "reading": "Чете клипа…",
        "saving": "Записва {done}/{total}",
        "done": "Готово: {name}  ·  {note}",
        "spectrum_note": "спектър",
        "silent_note": "без звук",
        "audio_note": "със звук",
        "adding_audio": "Добавя звука…",
        "error": "Грешка",
        "stopped": "Спряно.",
        "same_file": "Това е самият клип. Избери друго име, за да не се загуби оригиналът.",
        "qr_close": "Сканирай с телефона. Цъкни, за да затвориш.",
    },
    "en": {
        "hint": "fast  ·  slow  ·  band  ·  spectrum  ·  size",
        "placeholder": "Open a clip\nThen choose where the result is saved",
        "detail": "Open a clip. The result is saved where you choose.",
        "highpass": "Fast",
        "lowpass": "Slow",
        "bandpass": "Band",
        "spectrum": "Spectrum",
        "size": "Size",
        "gray": "Black & white",
        "gray_on": "Black & white ON",
        "colors": "Colors",
        "colors_on": "Colors ON",
        "original": "Original",
        "original_on": "Original ON",
        "whole": "Whole clip",
        "whole_on": "Whole clip ON",
        "play": "Play",
        "stop": "Stop",
        "open": "Open clip",
        "run": "Process",
        "cancel": "Cancel",
        "cutoff": "Cutoff",
        "low": "Low",
        "high": "High",
        "gain": "Gain",
        "width": "Width",
        "length": "Duration",
        "original_size": "original",
        "whole_clip": "whole clip",
        "sec": "sec",
        "fps": "fps",
        "open_title": "Choose a clip",
        "save_title": "Where to save",
        "video": "Video",
        "all_files": "All files",
        "cannot_open": "Cannot open this clip.",
        "no_frames": "The clip has no frames.",
        "reading": "Reading the clip…",
        "saving": "Saving {done}/{total}",
        "done": "Done: {name}  ·  {note}",
        "spectrum_note": "spectrum",
        "silent_note": "no audio",
        "audio_note": "with audio",
        "adding_audio": "Adding the audio…",
        "error": "Error",
        "stopped": "Stopped.",
        "same_file": "This is the clip itself. Choose another name, so the original is not lost.",
        "qr_close": "Scan it with your phone. Click to close.",
    },
}


def enable_dpi_awareness() -> None:
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def media_dir() -> str:
    videos = os.path.join(os.path.expanduser("~"), "Videos")
    if os.path.isdir(videos):
        return videos
    return os.path.expanduser("~")


def to_gray(frame: np.ndarray) -> np.ndarray:
    if frame.ndim == 3:
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        return cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR)
    out = np.empty_like(frame)
    for index in range(frame.shape[0]):
        gray = cv2.cvtColor(frame[index], cv2.COLOR_BGR2GRAY)
        out[index] = cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR)
    return out


def fit_display(image: np.ndarray, box_w: int, box_h: int) -> np.ndarray:
    height, width = image.shape[:2]
    if box_w < 2 or box_h < 2 or width < 1 or height < 1:
        return image
    scale = min(box_w / width, box_h / height)
    new_w = max(1, int(width * scale))
    new_h = max(1, int(height * scale))
    if new_w == width and new_h == height:
        return image
    interp = cv2.INTER_AREA if scale < 1 else cv2.INTER_LINEAR
    return cv2.resize(image, (new_w, new_h), interpolation=interp)


def show_about(root: tk.Tk) -> None:
    window = tk.Toplevel(root)
    window.title("About")
    window.configure(bg=BG)
    window.resizable(False, False)
    window.transient(root)
    frame = tk.Frame(window, bg=BG, padx=18, pady=16)
    frame.pack(fill="both", expand=True)
    tk.Label(frame, text="About", bg=BG, fg=TEXT, font=("Segoe UI", 16, "bold"), anchor="w").pack(fill="x")
    tk.Label(
        frame, text=ABOUT_EN, bg=BG, fg=TEXT, font=("Segoe UI", 11), wraplength=640, justify="left", anchor="w"
    ).pack(fill="x", pady=(16, 8))
    tk.Label(
        frame, text=ABOUT_BG, bg=BG, fg=TEXT, font=("Segoe UI", 11), wraplength=640, justify="left", anchor="w"
    ).pack(fill="x")
    tk.Frame(frame, bg=LINE, height=1).pack(fill="x", pady=14)
    tk.Label(frame, text="Revolut", bg=BG, fg=TEXT, font=("Segoe UI", 12, "bold"), anchor="w").pack(fill="x")
    note = tk.Label(frame, text="", bg=BG, fg=ACCENT, font=("Segoe UI", 9), anchor="w")

    def copy(value: str) -> None:
        root.clipboard_clear()
        root.clipboard_append(value)
        note.configure(text="Copied")

    def link(value: str) -> None:
        label = tk.Label(
            frame, text=value, bg=BG, fg=ACCENT, font=("Segoe UI", 10), cursor="hand2", anchor="w", justify="left"
        )
        label.pack(fill="x", pady=(6, 0))
        label.bind("<Button-1>", lambda _event: copy(value))

    link(REVOLUT)
    tk.Label(frame, text="BTC address", bg=BG, fg=TEXT, font=("Segoe UI", 12, "bold"), anchor="w").pack(
        fill="x", pady=(16, 0)
    )
    for address in BTC:
        link(address)
    note.pack(fill="x", pady=(14, 0))
    window.update_idletasks()
    width, height = 700, window.winfo_reqheight()
    parent_x = root.winfo_rootx() + max(0, (root.winfo_width() - width) // 2)
    parent_y = root.winfo_rooty() + max(0, (root.winfo_height() - height) // 2)
    window.geometry(f"{width}x{height}+{parent_x}+{parent_y}")
    window.grab_set()
    window.focus_set()


def same_file(first: str, second: str) -> bool:
    try:
        return os.path.samefile(first, second)
    except OSError:  # one of them does not exist yet
        return os.path.normcase(os.path.abspath(first)) == os.path.normcase(os.path.abspath(second))


def remove_quietly(path: str | None) -> None:
    if path:
        try:
            os.remove(path)
        except OSError:
            pass


def put_in_place(part: str, dest: str) -> str:
    """Give the finished file its name, over an old file if there is one. Returns the name used.

    Windows refuses when another program holds the old file open. The result may have taken
    minutes, so then it is kept next to it as "name (2).mp4".
    """
    try:
        os.replace(part, dest)
        return dest
    except PermissionError:
        if not os.path.exists(dest):
            raise
    root, ext = os.path.splitext(dest)
    number = 2
    while os.path.exists(f"{root} ({number}){ext}"):
        number += 1
    free = f"{root} ({number}){ext}"
    os.rename(part, free)
    return free


def open_player(path: str) -> cv2.VideoCapture:
    """A capture for the player. The video card decodes if it can: a 240 fps phone clip
    has to skip through 240 frames a second, and that is about 2 times faster there."""
    capture = cv2.VideoCapture(path, cv2.CAP_FFMPEG, [cv2.CAP_PROP_HW_ACCELERATION, cv2.VIDEO_ACCELERATION_ANY])
    if capture.isOpened():
        return capture
    capture.release()
    return cv2.VideoCapture(path)


def extract_wav(media: str) -> str | None:
    """The clip's sound as a WAV in the temp folder, made by the ffmpeg that is already in the exe.
    None when there is no ffmpeg or the clip has no sound. Blocking: call off the main thread."""
    exe = find_ffmpeg()
    if exe is None or not media or not os.path.isfile(media):
        return None
    handle, wav = tempfile.mkstemp(prefix="temporal-fft-", suffix=".wav")
    os.close(handle)
    hidden = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    command = [
        exe, "-v", "error", "-y", "-i", media,
        "-map", "0:a:0", "-vn", "-ac", "2", "-ar", "44100", "-c:a", "pcm_s16le", wav,
    ]
    try:
        done = subprocess.run(command, capture_output=True, creationflags=hidden, timeout=300)
        if done.returncode == 0 and os.path.getsize(wav) > 1000:
            return wav
    except (OSError, subprocess.SubprocessError):
        pass
    try:
        os.remove(wav)
    except OSError:
        pass
    return None


def _mci(command: str) -> tuple[int, str]:
    buffer = ctypes.create_unicode_buffer(256)
    error = ctypes.windll.winmm.mciSendStringW(command, buffer, 256, 0)
    return int(error), buffer.value


class Sound:
    """Sound for the player. Windows plays the WAV itself (winmm / MCI), so nothing new goes into the exe.
    MCI calls stay on the Tk thread; only the ffmpeg step runs in the background."""

    ALIAS = "temporalfft"

    def __init__(self) -> None:
        self.wav: str | None = None
        self.ready = False
        self._token = 0

    def load(self, root: tk.Misc, media: str, on_ready=None) -> None:
        self.close()
        self._token += 1
        token = self._token
        box: list[str | None] = []

        def work() -> None:
            box.append(extract_wav(media))

        def poll() -> None:
            # Tk may only be touched from its own thread, so the worker just leaves the result here.
            if not box:
                try:
                    root.after(50, poll)
                except tk.TclError:
                    pass
                return
            self._opened(token, box[0], on_ready)

        threading.Thread(target=work, daemon=True).start()
        root.after(50, poll)

    def _opened(self, token: int, wav: str | None, on_ready) -> None:
        if token != self._token or wav is None:
            self._remove(wav)
            return
        error, _ = _mci(f'open "{wav}" type waveaudio alias {self.ALIAS}')
        if error:
            self._remove(wav)
            return
        _mci(f"set {self.ALIAS} time format milliseconds")
        self.wav = wav
        self.ready = True
        if on_ready:
            on_ready()

    def length_ms(self) -> int:
        if not self.ready:
            return 0
        error, value = _mci(f"status {self.ALIAS} length")
        return int(value) if not error and value.isdigit() else 0

    def play(self, ms: int) -> None:
        if not self.ready:
            return
        length = self.length_ms()
        if length and ms >= length:
            self.stop()
            return
        _mci(f"play {self.ALIAS} from {max(0, int(ms))}")

    def stop(self) -> None:
        if self.ready:
            _mci(f"stop {self.ALIAS}")

    def position_ms(self) -> int | None:
        """Where the sound is, or None when it is not playing (stopped, or the sound is shorter than the picture)."""
        if not self.ready:
            return None
        error, mode = _mci(f"status {self.ALIAS} mode")
        if error or mode != "playing":
            return None
        error, value = _mci(f"status {self.ALIAS} position")
        return int(value) if not error and value.isdigit() else None

    def close(self) -> None:
        self._token += 1
        if self.ready:
            _mci(f"close {self.ALIAS}")
        self.ready = False
        self._remove(self.wav)
        self.wav = None

    @staticmethod
    def _remove(wav: str | None) -> None:
        if wav:
            try:
                os.remove(wav)
            except OSError:
                pass


class TemporalApp:
    def __init__(self, visible: bool = True) -> None:
        enable_dpi_awareness()
        self.root = tk.Tk()
        self.root.withdraw()
        self.root.title("Temporal FFT")
        self.root.configure(bg=BG)
        self.root.minsize(920, 700)
        try:
            ppi = float(self.root.winfo_fpixels("1i"))
            if ppi > 1:
                self.root.tk.call("tk", "scaling", ppi / 72.0)
        except tk.TclError:
            pass

        self.path = ""
        self.panel = "highpass"
        self.busy = False
        self.cancel_flag = False
        self.frames: np.ndarray | None = None
        self.source_count = 0
        self.play_index = 0
        self.play_fps = 30.0
        self.playing = False
        self._play_start = (0.0, 0)
        self.play_after = None
        self.capture = None
        self.capture_pos = -1
        self._capture_path = ""
        self.view_path = ""
        self._show_result = False
        self._seeking = False
        self.photo = None
        self.image_id = None
        self._shown = None
        self.gray = tk.BooleanVar(value=False)
        self.colors = tk.BooleanVar(value=False)
        self.lang = "bg"
        self.clip_info = None
        self._ready = False
        self.qr_big = False
        self._qr_cache: dict[str, Image.Image] = {}
        self.qr_small_photo = None
        self.qr_big_photo = None
        self._qr_big_key = None
        self.new_version: tuple[str, str] | None = None
        self.sound = Sound()

        self._build()
        self._place_window()
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self._ready = True
        self._apply_mode()
        self._apply_language()
        if visible:
            self.root.deiconify()
            self.root.lift()
            threading.Thread(target=self._check_version, daemon=True).start()

    def _check_version(self) -> None:
        found = find_new_version()
        if found:
            try:
                self.root.after(0, lambda: self._set_new_version(found))
            except (tk.TclError, RuntimeError):
                pass

    def _set_new_version(self, found: tuple[str, str]) -> None:
        self.new_version = found
        self.canvas.itemconfigure(self.update_text, text=found[0])
        self._draw()

    def _open_new_version(self, _event=None) -> None:
        if self.new_version:
            webbrowser.open(self.new_version[1])

    def _qr_base(self) -> Image.Image:
        """The QR at 1 px per module for the current language."""
        if self.lang not in self._qr_cache:
            self._qr_cache[self.lang] = help_qr_image(HELP_EN if self.lang == "en" else HELP_BG, 1)
        return self._qr_cache[self.lang]

    def _paint_qr_small(self) -> None:
        if segno is None:
            return
        base = self._qr_base()
        side = 120
        self.qr_small_photo = ImageTk.PhotoImage(base.resize((side, side), Image.LANCZOS))
        self.canvas.itemconfigure(self.qr_small, image=self.qr_small_photo)

    def _toggle_qr(self, _event=None) -> None:
        if segno is None:
            return
        self.qr_big = not self.qr_big
        if self.qr_big:
            self.qr_overlay.place(x=0, y=0, relwidth=1, relheight=1)
            tk.Misc.lift(self.qr_overlay)  # Canvas.lift raises canvas items, not the widget
            self.root.update_idletasks()
            self._draw_qr_big()
        else:
            self.qr_overlay.place_forget()

    def _close_qr(self) -> None:
        if self.qr_big:
            self._toggle_qr()

    def _draw_qr_big(self) -> None:
        """Black window with the QR as big as fits, whole pixels per module so it stays sharp."""
        if not self.qr_big:
            return
        width = max(1, self.qr_overlay.winfo_width())
        height = max(1, self.qr_overlay.winfo_height())
        base = self._qr_base()
        room = min(width - 24, height - 64)
        cell = max(1, room // base.width)
        key = (self.lang, cell)
        if key != self._qr_big_key:
            side = base.width * cell
            self.qr_big_photo = ImageTk.PhotoImage(base.resize((side, side), Image.NEAREST))
            self.qr_overlay.itemconfigure(self.qr_big_image, image=self.qr_big_photo)
            self._qr_big_key = key
        side = base.width * cell
        middle = (height - 40) // 2
        self.qr_overlay.coords(self.qr_big_image, width // 2, middle)
        self.qr_overlay.coords(self.qr_big_note, width // 2, min(height - 18, middle + side // 2 + 22))

    def _place_window(self) -> None:
        width, height = 1180, 780
        self.root.update_idletasks()
        screen_w = self.root.winfo_screenwidth()
        screen_h = self.root.winfo_screenheight()
        x = max(0, (screen_w - width) // 2)
        y = max(0, (screen_h - height) // 2)
        self.root.geometry(f"{width}x{height}+{x}+{y}")

    def _build(self) -> None:
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(1, weight=1)

        header = tk.Frame(self.root, bg=BG)
        header.grid(row=0, column=0, sticky="ew", padx=18, pady=(14, 0))
        title_box = tk.Frame(header, bg=BG)
        title_box.pack(side="left", anchor="w")
        tk.Label(title_box, text="TEMPORAL", bg=BG, fg=ACCENT, font=("Segoe UI", 18, "bold")).pack(side="left")
        tk.Label(title_box, text="  FFT", bg=BG, fg=TEXT, font=("Segoe UI", 18)).pack(side="left")
        self.hint = tk.Label(
            header,
            text="",
            bg=BG,
            fg=MUTED,
            font=("Segoe UI", 9),
        )
        self.hint.pack(side="left", padx=(16, 0), pady=(8, 0))
        mark = tk.Frame(header, bg=BG)
        mark.pack(side="right", anchor="e")
        credit = tk.Label(
            mark,
            text="by Dr. Baysinger",
            bg=BG,
            fg=MUTED,
            font=("Segoe UI", 9),
            cursor="hand2",
        )
        credit.pack(side="right")
        credit.bind("<Button-1>", lambda _event: show_about(self.root))
        self.flag = tk.Canvas(
            mark, width=28, height=18, highlightthickness=0, bd=0, cursor="hand2", bg=BG,
        )
        self.flag.pack(side="left", padx=(0, 8))
        self.flag.bind("<Button-1>", lambda _event: self._toggle_language())
        self.draw_flag()

        rule = tk.Frame(self.root, bg=ACCENT, height=2)
        rule.grid(row=2, column=0, sticky="ew", padx=18, pady=(8, 0))
        rule.grid_propagate(False)

        self.preview = tk.Frame(self.root, bg="#070807")
        self.preview.grid(row=1, column=0, sticky="nsew", padx=18, pady=(8, 0))
        self.canvas = tk.Canvas(
            self.preview,
            bg="#070807",
            highlightthickness=0,
            bd=0,
            width=800,
            height=180,
        )
        self.canvas.pack(fill="both", expand=True)
        self.placeholder = self.canvas.create_text(
            450,
            210,
            text="",
            fill=MUTED,
            font=("Segoe UI", 13),
            justify="center",
        )
        # Empty preview: help QR bottom right, arrow for a new version bottom left.
        self.qr_small = self.canvas.create_image(0, 0, anchor="se", state="hidden")
        self.canvas.tag_bind(self.qr_small, "<Button-1>", self._toggle_qr)
        self.canvas.tag_bind(self.qr_small, "<Enter>", lambda _e: self.canvas.configure(cursor="hand2"))
        self.canvas.tag_bind(self.qr_small, "<Leave>", lambda _e: self.canvas.configure(cursor=""))
        arrow = dict(fill="#d9d9d9", width=3, capstyle="round", joinstyle="round", state="hidden", tags="update")
        self.update_box = self.canvas.create_rectangle(0, 0, 1, 1, fill="#1c1f1b", outline="", state="hidden", tags="update")
        self.update_head = self.canvas.create_line(0, 0, 1, 1, **arrow)
        self.update_stem = self.canvas.create_line(0, 0, 1, 1, **arrow)
        self.update_text = self.canvas.create_text(
            0, 0, text="", anchor="w", fill="#d9d9d9", font=("Segoe UI", 11), state="hidden", tags="update"
        )
        self.canvas.tag_bind("update", "<Button-1>", self._open_new_version)
        self.canvas.tag_bind("update", "<Enter>", lambda _e: self.canvas.configure(cursor="hand2"))
        self.canvas.tag_bind("update", "<Leave>", lambda _e: self.canvas.configure(cursor=""))
        # The big QR covers the whole window: the preview alone is too low for a sharp, scannable code.
        self.qr_overlay = tk.Canvas(self.root, bg="#000000", highlightthickness=0, bd=0, cursor="hand2")
        self.qr_big_image = self.qr_overlay.create_image(0, 0)
        self.qr_big_note = self.qr_overlay.create_text(0, 0, text="", fill=MUTED, font=("Segoe UI", 11))
        self.qr_overlay.bind("<Button-1>", self._toggle_qr)
        self.qr_overlay.bind("<Configure>", lambda _e: self._draw_qr_big())
        self.root.bind("<Escape>", lambda _e: self._close_qr())
        self.canvas.bind("<Configure>", lambda _e: self._draw())

        self.seek_row = tk.Frame(self.root, bg=BG)
        self.seek_row.grid(row=3, column=0, sticky="ew", padx=18, pady=(8, 0))
        times = tk.Frame(self.seek_row, bg=BG)
        times.pack(fill="x")
        self.time_now = tk.Label(times, text="0:00", bg=BG, fg=MUTED, font=("Segoe UI", 9), width=6, anchor="w")
        self.time_now.pack(side="left")
        self.seek_var = tk.IntVar(value=0)
        self.seek = self._scale(times, self.seek_var, 0, 1, self._on_seek, TROUGH)
        self.seek.pack(side="left", fill="x", expand=True, padx=8)
        self.time_end = tk.Label(times, text="0:00", bg=BG, fg=MUTED, font=("Segoe UI", 9), width=6, anchor="e")
        self.time_end.pack(side="right")
        self.play_btn = self._button(self.seek_row, "Пусни", self._toggle_play)
        self.play_btn.pack(fill="x", pady=(6, 0))
        self.seek_row.grid_remove()

        buttons = tk.Frame(self.root, bg=BG)
        buttons.grid(row=4, column=0, sticky="ew", padx=18, pady=(10, 0))
        self.open_btn = self._button(buttons, "Отвори клип", self._on_open, primary=True)
        self.run_btn = self._button(buttons, "Обработи", self._on_run)
        self.cancel_btn = self._button(buttons, "Отказ", self._on_cancel)
        self.open_btn.pack(side="left", padx=(0, 8))
        self.run_btn.pack(side="left", padx=(0, 8))
        self.run_btn.configure(state="disabled")

        modes = tk.Frame(self.root, bg=BG)
        modes.grid(row=5, column=0, sticky="ew", padx=18, pady=(8, 0))
        self.mode_var = tk.StringVar(value="highpass")
        self.mode_buttons = {}
        for key in MODES:
            button = self._button(modes, key, lambda key=key: self._set_mode(key))
            button.pack(side="left", padx=(0, 8))
            self.mode_buttons[key] = button
        self.fit_btn = self._button(modes, "Размер", self._show_size)
        self.fit_btn.pack(side="left", padx=(0, 8))
        self.gray_btn = self._button(modes, "Черно-бяло", self._toggle_gray)
        self.colors_btn = self._button(modes, "Цветове", self._toggle_colors)
        self.size_btn = self._button(modes, "Оригинал", self._toggle_size)
        self.clip_btn = self._button(modes, "Цял клип", self._toggle_clip)
        self.gray_btn.pack(side="left", padx=(16, 8))
        self.colors_btn.pack(side="left", padx=(0, 8))
        self.size_btn.pack(side="left", padx=(0, 8))
        self.clip_btn.pack(side="left")

        self.slider_dock = tk.Frame(self.root, bg=BG, height=126)
        self.slider_dock.grid(row=6, column=0, sticky="ew", padx=18, pady=(8, 0))
        self.slider_dock.grid_propagate(False)
        self.slider_dock.columnconfigure(0, weight=1)
        for slot in range(3):
            self.slider_dock.rowconfigure(slot, weight=1, uniform="slider")

        self.cutoff_var = tk.DoubleVar(value=2.0)
        self.cutoff_row, self.cutoff_caption, self.cutoff_value = self._slider_row("cutoff", self.cutoff_var, 0.2, 12, 0.1)
        self.low_var = tk.DoubleVar(value=0.5)
        self.low_row, self.low_caption, self.low_value = self._slider_row("low", self.low_var, 0.1, 12, 0.1)
        self.high_var = tk.DoubleVar(value=3.0)
        self.high_row, self.high_caption, self.high_value = self._slider_row("high", self.high_var, 0.2, 16, 0.1)
        self.gain_var = tk.DoubleVar(value=3.0)
        self.gain_row, self.gain_caption, self.gain_value = self._slider_row("gain", self.gain_var, 0.5, 8, 0.1)
        # Slow on gray has its own gain: its changes are weak, so it goes up to 20x.
        self.slow_gain_var = tk.DoubleVar(value=5.0)
        self.slow_gain_row, self.slow_gain_caption, self.slow_gain_value = self._slider_row(
            "gain", self.slow_gain_var, 1, 20, 1
        )
        self.width_var = tk.IntVar(value=480)
        self.width_row, self.width_caption, self.width_value = self._slider_row("width", self.width_var, 320, 1920, 16)
        self.seconds_var = tk.IntVar(value=10)
        self.seconds_row, self.seconds_caption, self.seconds_value = self._slider_row("length", self.seconds_var, 1, 60, 1)
        self.slider_rows = (
            self.cutoff_row,
            self.low_row,
            self.high_row,
            self.gain_row,
            self.slow_gain_row,
            self.width_row,
            self.seconds_row,
        )
        self.full_size = tk.BooleanVar(value=False)
        self.full_clip = tk.BooleanVar(value=False)

        status = tk.Frame(self.root, bg=BG)
        status.grid(row=13, column=0, sticky="ew", padx=18, pady=(8, 14))
        self.detail = tk.Label(
            status,
            text="",
            bg=BG,
            fg=MUTED,
            font=("Segoe UI", 9),
            anchor="w",
        )
        self.detail.pack(side="left", fill="x", expand=True)
        self.message = tk.Label(status, text="", bg=BG, fg=MUTED, font=("Segoe UI", 9), anchor="e")
        self.message.pack(side="right")

    def _caption(self, parent: tk.Misc, text: str) -> tk.Label:
        return tk.Label(parent, text=text, bg=BG, fg=MUTED, font=("Segoe UI", 10), width=16, anchor="w")

    def _button(self, parent: tk.Misc, text: str, command, primary: bool = False) -> tk.Button:
        bg = ACCENT if primary else RAISED
        fg = DARK if primary else TEXT
        return tk.Button(
            parent,
            text=text,
            command=command,
            bg=bg,
            fg=fg,
            activebackground=bg,
            activeforeground=fg,
            disabledforeground="#6e726c",
            relief="flat",
            bd=0,
            padx=14,
            pady=8,
            font=("Segoe UI", 10),
            cursor="hand2",
            takefocus=0,
        )

    def _scale(self, parent, variable, start, end, command, trough, resolution=1):
        return tk.Scale(
            parent,
            from_=start,
            to=end,
            orient="horizontal",
            showvalue=False,
            variable=variable,
            resolution=resolution,
            command=command,
            bg=parent["bg"],
            fg=TEXT,
            troughcolor=trough,
            activebackground=ACCENT,
            highlightthickness=0,
            bd=0,
            sliderrelief="flat",
            sliderlength=16,
            width=12,
            cursor="hand2",
            takefocus=0,
        )

    def _slider_row(self, key: str, variable, start, end, resolution):
        row = tk.Frame(self.slider_dock, bg=BG)
        caption = self._caption(row, key)
        caption.pack(side="left")
        scale = self._scale(row, variable, start, end, lambda _v: self._refresh_limits(), TROUGH, resolution)
        scale.pack(side="left", fill="x", expand=True, padx=12)
        value = tk.Label(row, text="", bg=BG, fg=TEXT, font=("Segoe UI", 10), width=28, anchor="e")
        value.pack(side="right")
        return row, caption, value

    def t(self, key: str) -> str:
        return UI["en" if self.lang == "en" else "bg"][key]

    def _toggle_language(self) -> None:
        self.lang = "en" if self.lang == "bg" else "bg"
        self._apply_language()

    def draw_flag(self) -> None:
        canvas = self.flag
        canvas.delete("all")
        width, height = 28, 18
        if self.lang != "en":
            canvas.create_rectangle(0, 0, width, height / 3, fill="#ffffff", width=0)
            canvas.create_rectangle(0, height / 3, width, height * 2 / 3, fill="#00966E", width=0)
            canvas.create_rectangle(0, height * 2 / 3, width, height, fill="#D62612", width=0)
            return
        canvas.create_rectangle(0, 0, width, height, fill="#012169", width=0)
        canvas.create_line(0, 0, width, height, fill="#ffffff", width=5)
        canvas.create_line(width, 0, 0, height, fill="#ffffff", width=5)
        canvas.create_line(0, 2, width, height + 2, fill="#C8102E", width=2)
        canvas.create_line(width, 2, 0, height + 2, fill="#C8102E", width=2)
        canvas.create_rectangle(width / 2 - 3, 0, width / 2 + 3, height, fill="#ffffff", width=0)
        canvas.create_rectangle(0, height / 2 - 2.5, width, height / 2 + 2.5, fill="#ffffff", width=0)
        canvas.create_rectangle(width / 2 - 1.6, 0, width / 2 + 1.6, height, fill="#C8102E", width=0)
        canvas.create_rectangle(0, height / 2 - 1.2, width, height / 2 + 1.2, fill="#C8102E", width=0)

    def _apply_language(self) -> None:
        self.hint.configure(text=self.t("hint"))
        self.canvas.itemconfigure(self.placeholder, text=self.t("placeholder"))
        for key, button in self.mode_buttons.items():
            button.configure(text=self.t(key))
        self.open_btn.configure(text=self.t("open"))
        self.run_btn.configure(text=self.t("run"))
        self.cancel_btn.configure(text=self.t("cancel"))
        self.cutoff_caption.configure(text=self.t("cutoff"))
        self.low_caption.configure(text=self.t("low"))
        self.high_caption.configure(text=self.t("high"))
        self.gain_caption.configure(text=self.t("gain"))
        self.slow_gain_caption.configure(text=self.t("gain"))
        self.width_caption.configure(text=self.t("width"))
        self.seconds_caption.configure(text=self.t("length"))
        self._paint_size()
        self.draw_flag()
        self.qr_overlay.itemconfigure(self.qr_big_note, text=self.t("qr_close"))
        self._draw_qr_big()
        self._paint_qr_small()
        self._draw()
        self._paint_toggles()
        self._paint_play()
        if self.clip_info:
            self._paint_info()
        elif not self.path:
            self.detail.configure(text=self.t("detail"))
        if self._ready:
            self._refresh_limits()

    def _paint_play(self) -> None:
        if self.playing:
            self._paint(self.play_btn, ACCENT, DARK, self.t("stop"))
        else:
            self._paint(self.play_btn, RAISED, TEXT, self.t("play"))

    def _paint_info(self) -> None:
        info = self.clip_info
        if not info:
            self.detail.configure(text=self.t("detail"))
            return
        bits = [info["name"], f"{info['width']}×{info['height']}"]
        if info["fps"] > 1:
            bits.append(f"{info['fps']:.2f} {self.t('fps')}")
        if info["seconds"]:
            bits.append(f"{info['seconds']:.1f} {self.t('sec')}")
        self.detail.configure(text="    ".join(bits))

    def _paint(self, button: tk.Button, bg: str, fg: str, text: str) -> None:
        button.configure(text=text, bg=bg, fg=fg, activebackground=bg, activeforeground=fg)

    def _toggle_size(self) -> None:
        if self.busy:
            return
        self.full_size.set(not self.full_size.get())
        self._paint_toggles()
        self._refresh_limits()

    def _toggle_clip(self) -> None:
        if self.busy:
            return
        self.full_clip.set(not self.full_clip.get())
        self._paint_toggles()
        self._refresh_limits()

    def _paint_toggles(self) -> None:
        if self.full_size.get():
            self._paint(self.size_btn, ACCENT, DARK, self.t("original_on"))
        else:
            self._paint(self.size_btn, RAISED, TEXT, self.t("original"))
        if self.full_clip.get():
            self._paint(self.clip_btn, ACCENT, DARK, self.t("whole_on"))
        else:
            self._paint(self.clip_btn, RAISED, TEXT, self.t("whole"))
        if self.gray.get():
            self._paint(self.gray_btn, ACCENT, DARK, self.t("gray_on"))
        else:
            self._paint(self.gray_btn, RAISED, TEXT, self.t("gray"))
        if self.colors.get():
            self._paint(self.colors_btn, ACCENT, DARK, self.t("colors_on"))
        else:
            self._paint(self.colors_btn, RAISED, TEXT, self.t("colors"))

    def _toggle_gray(self) -> None:
        if self.busy:
            return
        self.gray.set(not self.gray.get())
        if self.gray.get():
            self.colors.set(False)
        self._apply_mode()
        self._draw()

    def _toggle_colors(self) -> None:
        if self.busy:
            return
        self.colors.set(not self.colors.get())
        if self.colors.get():
            self.gray.set(False)
        self._apply_mode()
        self._draw()

    def _set_mode(self, key: str) -> None:
        if self.busy:
            return
        self.mode_var.set(key)
        self.panel = key
        self._apply_mode()

    def _show_size(self) -> None:
        if self.busy:
            return
        self.panel = "size"
        self._apply_mode()

    def _paint_size(self) -> None:
        if getattr(self, "fit_btn", None) is None:
            return
        if self.panel == "size":
            self._paint(self.fit_btn, ACCENT, DARK, self.t("size"))
        else:
            self._paint(self.fit_btn, RAISED, TEXT, self.t("size"))

    def _apply_mode(self) -> None:
        mode = self.mode_var.get()
        for key, button in self.mode_buttons.items():
            if key == mode:
                button.configure(bg=ACCENT, fg=DARK, activebackground=ACCENT, activeforeground=DARK)
            else:
                button.configure(bg=RAISED, fg=TEXT, activebackground=RAISED, activeforeground=TEXT)
        shown = {
            "highpass": (self.cutoff_row, self.gain_row),
            "lowpass": (self.cutoff_row,) if self.gray.get() or self.colors.get() else (self.cutoff_row, self.slow_gain_row),
            "bandpass": (self.low_row, self.high_row, self.gain_row),
            "spectrum": (self.low_row, self.high_row, self.gain_row),
            "size": (self.width_row, self.seconds_row),
        }[self.panel]
        for row in self.slider_rows:
            row.grid_remove()
        for index, row in enumerate(shown):
            row.grid(row=index, column=0, sticky="ew")
        self._paint_size()
        self._paint_toggles()
        self._refresh_limits()

    def _refresh_limits(self) -> None:
        if not self._ready:
            return
        self.cutoff_value.configure(text=f"{self.cutoff_var.get():.1f} Hz")
        low = min(self.low_var.get(), self.high_var.get())
        high = max(self.low_var.get(), self.high_var.get())
        self.low_value.configure(text=f"{low:.1f} Hz")
        self.high_value.configure(text=f"{high:.1f} Hz")
        self.gain_value.configure(text=f"{self.gain_var.get():.1f}×")
        self.slow_gain_value.configure(text=f"{self.slow_gain_var.get():.0f}×")
        self.width_value.configure(text=self._size_text())
        if self.full_clip.get():
            self.seconds_value.configure(text=self.t("whole_clip"))
        else:
            self.seconds_value.configure(text=f"{int(self.seconds_var.get())} {self.t('sec')}")

    def _size_text(self) -> str:
        """Width and the height that follows from it. The height has no slider of its own."""
        limit = None if self.full_size.get() else int(self.width_var.get())
        info = self.clip_info
        if info:
            width, height = fit_size(info["width"], info["height"], limit)
            text = f"{width} × {height} px"
            return f"{self.t('original_size')} · {text}" if limit is None else text
        if limit is None:
            return self.t("original_size")
        return f"{limit} px"

    def _on_open(self) -> None:
        if self.busy:
            return
        path = filedialog.askopenfilename(
            parent=self.root,
            title=self.t("open_title"),
            initialdir=os.path.dirname(self.path) if self.path else media_dir(),
            filetypes=(
                (self.t("video"), "*.mp4 *.mov *.mkv *.avi *.webm *.m4v"),
                (self.t("all_files"), "*.*"),
            ),
        )
        if not path:
            return
        capture = open_player(path)
        if not capture.isOpened():
            messagebox.showerror("Temporal FFT", self.t("cannot_open"))
            return
        ok, frame = capture.read()
        fps = float(capture.get(cv2.CAP_PROP_FPS) or 0)
        count = int(capture.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        if not ok or frame is None:
            capture.release()
            messagebox.showerror("Temporal FFT", self.t("no_frames"))
            return
        self._stop_play()
        self._close_capture()
        self.path = path
        self.view_path = path
        self._capture_path = path
        self.frames = None
        self.capture = capture
        self.capture_pos = 1
        self.source_count = max(count, 1)
        self.play_fps = fps if fps > 1 else 30.0
        self.play_index = 0
        last = max(0, self.source_count - 1)
        self.seek.configure(to=max(1, last))
        self._seeking = True
        self.seek_var.set(0)
        self._seeking = False
        self._show_bgr(frame)
        self._paint_time()
        if last > 0:
            self.seek_row.grid()
        else:
            self.seek_row.grid_remove()
        seconds = (count / fps) if fps > 1 and count > 0 else 0
        height, width = frame.shape[:2]
        self.clip_info = {
            "name": os.path.basename(path),
            "width": width,
            "height": height,
            "fps": fps,
            "seconds": seconds,
        }
        self._paint_info()
        self._refresh_limits()
        self.message.configure(text="", fg=MUTED)
        self.run_btn.configure(state="normal")
        self._load_sound(path)

    def _load_sound(self, media: str) -> None:
        self.sound.load(self.root, media, self._sound_ready)

    def _sound_ready(self) -> None:
        # The sound came after Play was pressed: join in where the picture is.
        if self.playing:
            self.sound.play(self._frame_ms(self.play_index))

    def _frame_ms(self, index: int) -> int:
        fps = self.play_fps if self.play_fps >= 1 else 30.0
        return int(index * 1000 / fps)

    def _clock(self, frame: int) -> str:
        fps = self.play_fps if self.play_fps >= 1 else 30.0
        total = max(0, int(frame / fps))
        return f"{total // 60}:{total % 60:02d}"

    def _play_count(self) -> int:
        if self.frames is not None:
            return int(self.frames.shape[0])
        return int(self.source_count)

    def _close_capture(self) -> None:
        if self.capture is not None:
            self.capture.release()
            self.capture = None
            self.capture_pos = -1

    def _frame_at(self, index: int) -> np.ndarray | None:
        if self.frames is not None:
            return self.frames[index]
        media = self.view_path or self.path
        if not media:
            return None
        if self.capture is None or not self.capture.isOpened() or self._capture_path != media:
            self._close_capture()
            self.capture = open_player(media)
            self._capture_path = media
            self.capture_pos = 0
        if self.capture_pos < index <= self.capture_pos + 30:
            # A short skip forward (fast clips while playing): grab() is much cheaper than a seek.
            while self.capture_pos < index:
                if not self.capture.grab():
                    return None
                self.capture_pos += 1
        elif self.capture_pos != index:
            self.capture.set(cv2.CAP_PROP_POS_FRAMES, index)
        ok, frame = self.capture.read()
        if not ok or frame is None:
            return None
        self.capture_pos = index + 1
        return frame

    def _move_to(self, index: int) -> None:
        count = self._play_count()
        if count <= 0:
            return
        index = max(0, min(index, count - 1))
        frame = self._frame_at(index)
        if frame is None:
            return
        self.play_index = index
        if int(self.seek_var.get()) != index:
            self._seeking = True
            self.seek_var.set(index)
            self._seeking = False
        self._show_bgr(frame)
        self._paint_time()

    def _paint_time(self) -> None:
        count = self._play_count()
        if count <= 0:
            return
        self.time_now.configure(text=self._clock(self.play_index))
        self.time_end.configure(text=self._clock(count))

    def _toggle_play(self) -> None:
        if self.busy or self._play_count() < 2:
            return
        if self.playing:
            self._stop_play()
            return
        self.playing = True
        self._paint_play()
        start = 0 if self.play_index >= self._play_count() - 1 else self.play_index
        self._move_to(start)
        self._play_start = (time.perf_counter(), start)
        self.sound.play(self._frame_ms(start))
        self._play_tick()

    def _stop_play(self) -> None:
        self.playing = False
        self.sound.stop()
        if self.play_after is not None:
            self.root.after_cancel(self.play_after)
            self.play_after = None
        if getattr(self, "play_btn", None) is not None:
            self._paint_play()

    def _play_tick(self) -> None:
        if not self.playing:
            return
        count = self._play_count()
        if count < 2:
            self._stop_play()
            return
        # Follow the real clock and skip frames: a 240 fps clip cannot be drawn 240 times a second.
        fps = self.play_fps if self.play_fps >= 1 else 30.0
        now = time.perf_counter()
        heard = self.sound.position_ms()
        if heard is not None:
            # While the sound plays it is the clock, so picture and sound cannot drift apart.
            self._play_start = (now - heard / 1000.0, 0)
        t0, i0 = self._play_start
        target = i0 + int((now - t0) * fps)
        if target >= count:
            t0, i0, target = now, 0, 0
            self._play_start = (t0, i0)
            self.sound.play(0)
        if target != self.play_index:
            self._move_to(target)
        wait = (target + 1 - i0) / fps - (time.perf_counter() - t0)
        self.play_after = self.root.after(max(5, int(wait * 1000)), self._play_tick)

    def _on_seek(self, _value=None) -> None:
        if self._seeking:
            return
        index = int(self.seek_var.get())
        self._move_to(index)
        if self.playing:
            # Go on from the new place, with the sound.
            self._play_start = (time.perf_counter(), self.play_index)
            self.sound.play(self._frame_ms(self.play_index))

    def _on_close(self) -> None:
        self._stop_play()
        self.sound.close()
        self._close_capture()
        self.root.destroy()

    def _show_bgr(self, frame: np.ndarray) -> None:
        self._shown = frame
        self._draw()

    def _draw(self) -> None:
        frame = getattr(self, "_shown", None)
        width = max(1, self.canvas.winfo_width())
        height = max(1, self.canvas.winfo_height())
        if frame is not None:
            self._close_qr()
        for item in (self.qr_small, "update"):
            self.canvas.itemconfigure(item, state="hidden")
        if frame is None:
            self.canvas.coords(self.placeholder, width // 2, height // 2)
            self.canvas.itemconfigure(self.placeholder, state="normal")
            if self.image_id is not None:
                self.canvas.itemconfigure(self.image_id, state="hidden")
            if segno is not None:
                self.canvas.coords(self.qr_small, width - 12, height - 12)
                self.canvas.itemconfigure(self.qr_small, state="normal")
            if self.new_version:
                x, y = 12, height - 12
                self.canvas.coords(self.update_box, x, y - 40, x + 40, y)
                self.canvas.coords(self.update_head, x + 8, y - 23, x + 20, y - 35, x + 32, y - 23)
                self.canvas.coords(self.update_stem, x + 20, y - 34, x + 20, y - 5)
                self.canvas.coords(self.update_text, x + 48, y - 20)
                self.canvas.itemconfigure("update", state="normal")
            return
        view = to_gray(frame) if self.gray.get() else frame
        fitted = fit_display(cv2.cvtColor(view, cv2.COLOR_BGR2RGB), width - 12, height - 12)
        image = Image.fromarray(fitted)
        self.photo = ImageTk.PhotoImage(image=image)
        cx, cy = width // 2, height // 2
        if self.image_id is None:
            self.image_id = self.canvas.create_image(cx, cy, image=self.photo)
        else:
            self.canvas.itemconfigure(self.image_id, image=self.photo, state="normal")
            self.canvas.coords(self.image_id, cx, cy)
        self.canvas.itemconfigure(self.placeholder, state="hidden")

    def _on_cancel(self) -> None:
        self.cancel_flag = True

    def _on_run(self) -> None:
        if self.busy or not self.path:
            return
        stem = os.path.splitext(os.path.basename(self.path))[0]
        folder = os.path.dirname(self.path) or media_dir()
        dest = filedialog.asksaveasfilename(
            parent=self.root,
            title=self.t("save_title"),
            initialdir=folder,
            initialfile=f"{stem}-fft.mp4",
            defaultextension=".mp4",
            filetypes=SAVE_TYPES,
        )
        if not dest:
            return
        if same_file(dest, self.path):
            messagebox.showerror("Temporal FFT", self.t("same_file"))
            return
        mode = self.mode_var.get()
        cutoff = float(self.cutoff_var.get())
        low = min(float(self.low_var.get()), float(self.high_var.get()))
        high = max(float(self.low_var.get()), float(self.high_var.get()))
        # Slow has its own gain, and only on gray: with Colors or Black & white its slider is
        # hidden (_apply_mode) and filter_clip does not use the value.
        gain = float(self.slow_gain_var.get() if self.mode_var.get() == "lowpass" else self.gain_var.get())
        max_width = None if self.full_size.get() else int(self.width_var.get())
        max_seconds = None if self.full_clip.get() else float(self.seconds_var.get())
        gray = bool(self.gray.get())
        colors = bool(self.colors.get()) or gray
        self.busy = True
        self.cancel_flag = False
        self._stop_play()
        self.run_btn.configure(state="disabled")
        self.open_btn.configure(state="disabled")
        if not self.cancel_btn.winfo_ismapped():
            self.cancel_btn.pack(side="left")
        self.message.configure(text=self.t("reading"), fg=MUTED)
        threading.Thread(
            target=self._work,
            args=(self.path, dest, mode, cutoff, low, high, gain, max_width, max_seconds, gray, colors),
            daemon=True,
        ).start()

    def _work(self, src, dest, mode, cutoff, low, high, gain, max_width, max_seconds, gray, colors) -> None:
        # Everything goes into a new file next to dest. dest itself is touched only at the end
        # (_done), so a stop or an error never costs the user an older file.
        part = None
        try:
            def note(text: str) -> None:
                self._status(text)

            handle, part = tempfile.mkstemp(
                prefix="temporal-fft-", suffix=os.path.splitext(dest)[1], dir=os.path.dirname(dest) or "."
            )
            os.close(handle)
            frames = None
            if clip_needs_disk(src, max_width, max_seconds):
                written, clip_fps = render_clip(
                    src,
                    part,
                    mode,
                    cutoff,
                    low,
                    high,
                    gain,
                    max_width,
                    max_seconds,
                    gray,
                    colors,
                    note,
                    lambda: self.cancel_flag,
                    lang=self.lang,
                )
            else:
                probe = cv2.VideoCapture(src)
                fps_guess = float(probe.get(cv2.CAP_PROP_FPS) or 30)
                probe.release()
                if fps_guess < 1 or fps_guess > 240:
                    fps_guess = 30.0

                def reading(done: int, total_frames: int) -> None:
                    note(_progress_line("read", done, total_frames if total_frames > 1 else 0, None, None, fps_guess, self.lang))

                video, clip_fps = load_frames(src, max_width, max_seconds, reading, lambda: self.cancel_flag, self.lang)
                count = int(video.shape[0])
                note(_progress_line("compute", count, count, None, None, clip_fps, self.lang))
                result = filter_clip(video, clip_fps, mode, cutoff, low, high, gain, colors)
                del video
                saved = to_gray(result) if gray else result

                def writing(done: int, total_frames: int) -> None:
                    note(self.t("saving").format(done=done, total=total_frames))

                if mode == "spectrum":
                    clip_fps = SPECTRUM_FPS
                write_video(part, saved, clip_fps, writing, lambda: self.cancel_flag, self.lang)
                frames = result
                written = int(result.shape[0])
            with_audio = False
            if mode != "spectrum" and not self.cancel_flag:
                note(self.t("adding_audio"))
                with_audio = add_audio(src, part, written / float(clip_fps))
            if self.cancel_flag:
                raise Stopped()
            if mode == "spectrum":
                note_text = self.t("spectrum_note")
            else:
                note_text = self.t("audio_note") if with_audio else self.t("silent_note")
            self.root.after(0, lambda: self._done(part, dest, frames, written, float(clip_fps), note_text))
        except Stopped:
            remove_quietly(part)
            text = self.t("stopped")
            self.root.after(0, lambda text=text: self._finish(text, error=False))
        except Exception as exc:
            remove_quietly(part)
            text = str(exc) or self.t("error")
            self.root.after(0, lambda text=text: self._finish(text, error=True))

    def _done(self, part: str, dest: str, frames, written: int, fps: float, note: str) -> None:
        """On the main thread: the player lets go of dest, then the result takes its place."""
        self._stop_play()
        self._close_capture()
        try:
            dest = put_in_place(part, dest)
        except OSError as exc:
            remove_quietly(part)
            self._finish(str(exc) or self.t("error"), error=True)
            return
        self.frames = frames
        self.view_path = dest
        self.source_count = written
        self.play_fps = fps
        self._show_result = True
        self._finish(self.t("done").format(name=os.path.basename(dest), note=note))

    def _status(self, text: str) -> None:
        self.root.after(0, lambda: self.message.configure(text=text, fg=MUTED))

    def _finish(self, text: str, error: bool = False) -> None:
        self.busy = False
        self.cancel_btn.pack_forget()
        self.open_btn.configure(state="normal")
        self.run_btn.configure(state="normal" if self.path else "disabled")
        self.message.configure(text=text, fg=RED if error else ACCENT)
        if error:
            messagebox.showerror("Temporal FFT", text)
        if not error and self._show_result:
            self._show_result = False
            self._close_capture()
            self._stop_play()
            last = max(0, self.source_count - 1)
            self.play_index = 0
            self.seek.configure(to=max(1, last))
            self._seeking = True
            self.seek_var.set(0)
            self._seeking = False
            if last > 0:
                self.seek_row.grid()
            else:
                self.seek_row.grid_remove()
            frame = self._frame_at(0)
            if frame is not None:
                self._show_bgr(frame)
            self._paint_time()
            self._load_sound(self.view_path)


def _sound_self_test() -> None:
    """The player's sound: ffmpeg makes the WAV, MCI opens it and its clock moves. The track is silent."""
    exe = find_ffmpeg()
    if exe is None:
        if getattr(sys, "frozen", False):
            raise AssertionError("no ffmpeg in the exe")
        print("player sound test: skipped (no ffmpeg)")
        return
    folder = tempfile.mkdtemp(prefix="temporal-fft-test-")
    with_sound = os.path.join(folder, "with-sound.mp4")
    silent = os.path.join(folder, "silent.mp4")
    hidden = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    video = ["-f", "lavfi", "-i", "color=c=gray:s=64x48:r=30:d=3"]
    subprocess.run(
        [exe, "-v", "error", "-y", *video, "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo",
         "-t", "3", "-c:v", "mpeg4", "-c:a", "aac", "-shortest", with_sound],
        check=True, capture_output=True, creationflags=hidden,
    )
    subprocess.run(
        [exe, "-v", "error", "-y", *video, "-c:v", "mpeg4", silent],
        check=True, capture_output=True, creationflags=hidden,
    )
    assert extract_wav(silent) is None, "a clip without sound gave a WAV"
    root = tk.Tk()
    root.withdraw()
    sound = Sound()
    sound.load(root, with_sound)
    deadline = time.perf_counter() + 20
    while not sound.ready and time.perf_counter() < deadline:
        root.update()
        time.sleep(0.02)
    assert sound.ready, "the sound did not open"
    assert 2800 <= sound.length_ms() <= 3200, sound.length_ms()
    sound.play(500)
    time.sleep(0.6)
    heard = sound.position_ms()
    assert heard is not None and 900 <= heard <= 1500, heard
    sound.stop()
    assert sound.position_ms() is None
    wav = sound.wav
    sound.close()
    assert wav and not os.path.exists(wav), "the WAV was not removed"
    root.destroy()
    for name in (with_sound, silent):
        os.remove(name)
    os.rmdir(folder)
    print("player sound test: ok")


def _save_self_test(app: TemporalApp) -> None:
    """A stop or an error leaves an older file as it was; a good run replaces it."""
    global clip_needs_disk, add_audio
    real_disk, real_audio = clip_needs_disk, add_audio
    folder = tempfile.mkdtemp(prefix="temporal-fft-test-")
    src, dest = os.path.join(folder, "in.mp4"), os.path.join(folder, "out.mp4")
    noise = np.random.default_rng(1).integers(0, 255, (24, 48, 64, 3), dtype=np.uint8)
    write_video(src, noise, 30)
    write_video(dest, noise[:8], 30)

    def content(path: str) -> bytes:
        with open(path, "rb") as file:
            return file.read()

    def run(mode: str = "highpass") -> None:
        app._work(src, dest, mode, 1.0, 0.5, 3.0, 3.0, None, None, False, False)
        app.root.update()

    def broken(*_args):
        raise RuntimeError("test")

    def stop_late(*_args):
        app.cancel_flag = True
        return True

    errors = []
    real_box = messagebox.showerror
    messagebox.showerror = lambda _title, text: errors.append(text)
    app._load_sound = lambda _media: None  # these clips are silent; _sound_self_test covers the sound
    original, old = content(src), content(dest)
    try:
        for disk in (False, True):
            clip_needs_disk = lambda *_args, disk=disk: disk
            # The player shows the older file, as after a first run.
            app._close_capture()
            app.frames = None
            app.view_path = dest
            assert app._frame_at(0) is not None
            app.cancel_flag = True
            run()
            assert content(dest) == old, "a stop changed the older file"
            app.cancel_flag = False
            add_audio = stop_late
            run()
            assert content(dest) == old, "a late stop changed the older file"
            app.cancel_flag = False
            add_audio = broken
            run()
            assert content(dest) == old and errors == ["test"], "an error changed the older file"
            errors.clear()
            add_audio = real_audio
            assert sorted(os.listdir(folder)) == ["in.mp4", "out.mp4"], os.listdir(folder)
            assert app._frame_at(0) is not None
            run()
            assert not errors, errors
            assert content(dest) != old and app.view_path == dest and app.source_count == 24
            assert (app.frames is None) == disk
            old = content(dest)
            run("spectrum")  # once more over a file the player has just shown
            assert content(dest) != old and app.view_path == dest
            old = content(dest)
            # Another program holds the older file: the result is kept under a free name.
            holder = open_player(dest)
            run()
            holder.release()
            extra = os.path.join(folder, "out (2).mp4")
            assert content(dest) == old and app.view_path == extra and not errors
            app._close_capture()
            os.remove(extra)
            assert sorted(os.listdir(folder)) == ["in.mp4", "out.mp4"], os.listdir(folder)
        assert content(src) == original
        # The clip itself is refused as the place to save.
        real_ask = filedialog.asksaveasfilename
        filedialog.asksaveasfilename = lambda **_options: src.upper()
        try:
            app.path = src
            app._on_run()
        finally:
            filedialog.asksaveasfilename = real_ask
        assert errors == [app.t("same_file")] and not app.busy
        assert not same_file(src, os.path.join(folder, "new.mp4"))
    finally:
        clip_needs_disk, add_audio = real_disk, real_audio
        messagebox.showerror = real_box
        del app._load_sound
        app._stop_play()
        app._close_capture()
    for name in os.listdir(folder):
        os.remove(os.path.join(folder, name))
    os.rmdir(folder)
    print("save test: ok")


def main() -> None:
    if "--self-test" in sys.argv:
        from temporal import _self_test

        _self_test()
        app = TemporalApp(visible=False)
        app.root.update()
        assert app.mode_buttons["highpass"].cget("text") == "Бързи"
        order = [widget.cget("text") for widget in app.gray_btn.master.pack_slaves()]
        assert order == ["Бързи", "Бавни", "Лента", "Спектър", "Размер", "Черно-бяло", "Цветове", "Оригинал", "Цял клип"]
        mark = app.flag.master
        assert mark.pack_info()["side"] == "right"
        assert app.flag.pack_info()["side"] == "left"
        credit = next(widget for widget in mark.winfo_children() if widget is not app.flag)
        assert credit.cget("text") == "by Dr. Baysinger"
        assert credit.pack_info()["side"] == "right"
        assert len(app.flag.find_all()) == 3
        app._toggle_language()
        app.root.update()
        assert app.lang == "en"
        assert len(app.flag.find_all()) > 3
        assert app.mode_buttons["highpass"].cget("text") == "Fast"
        assert app.fit_btn.cget("text") == "Size"
        assert app.gray_btn.cget("text") == "Black & white"
        assert app.colors_btn.cget("text") == "Colors"
        assert app.open_btn.cget("text") == "Open clip"
        assert app.cutoff_caption.cget("text") == "Cutoff"
        assert app.hint.cget("text").startswith("fast")
        app._toggle_language()
        assert app.mode_buttons["bandpass"].cget("text") == "Лента"
        app._set_mode("spectrum")
        app.root.update()
        assert app.low_row.grid_info() and app.gain_row.grid_info()
        assert not app.width_row.grid_info()
        # Slow: its own 1-20x gain on gray, none with a picture.
        app._set_mode("lowpass")
        app.root.update()
        assert app.slow_gain_row.grid_info() and not app.gain_row.grid_info()
        app._toggle_gray()
        app.root.update()
        assert not app.slow_gain_row.grid_info()
        app._toggle_gray()
        app._set_mode("spectrum")
        app.root.update()
        app._show_size()
        app.root.update()
        assert app.mode_var.get() == "spectrum"
        assert app.width_row.grid_info() and app.seconds_row.grid_info()
        assert not app.low_row.grid_info()
        assert app.seconds_caption.cget("text") == "Време"
        assert app.width_value.cget("text") == "480 px"
        app.clip_info = {"name": "test.mp4", "width": 1920, "height": 1080, "fps": 30.0, "seconds": 4.0}
        app._refresh_limits()
        assert app.width_value.cget("text") == "480 × 270 px"
        app.width_var.set(960)
        app._refresh_limits()
        assert app.width_value.cget("text") == "960 × 540 px"
        app._toggle_size()
        assert app.width_value.cget("text") == "оригинал · 1920 × 1080 px"
        app._toggle_size()
        app.width_var.set(480)
        app.clip_info = None
        app._refresh_limits()
        assert _progress_line("compute", 10, 20, 3, 8, 10, "en") == "Computing 10/20, row 3/8 · up to 1.0 sec"
        # Help QR: decodes back to the same text, small one only on the empty preview.
        detector = cv2.QRCodeDetectorAruco() if hasattr(cv2, "QRCodeDetectorAruco") else cv2.QRCodeDetector()
        for text in (HELP_BG, HELP_EN):
            image = np.array(help_qr_image(text, 8).convert("RGB"))
            decoded, _points, _code = detector.detectAndDecode(image)
            assert decoded == text, "help QR does not decode"
        app.root.update()
        assert app.canvas.itemcget(app.qr_small, "state") == "normal"
        assert app.canvas.itemcget(app.update_text, "state") == "hidden"
        app._toggle_qr()
        assert app.qr_overlay.winfo_manager() == "place"
        assert app.qr_overlay.itemcget(app.qr_big_note, "text").startswith("Сканирай")
        app._toggle_qr()
        assert app.qr_overlay.winfo_manager() == ""
        app._set_new_version(("9.9", "https://github.com/smouky577/temporal-fft/releases/tag/v9.9"))
        assert app.canvas.itemcget(app.update_text, "state") == "normal"
        assert app.canvas.itemcget(app.update_text, "text") == "9.9"
        app._show_bgr(np.zeros((20, 20, 3), np.uint8))
        assert app.canvas.itemcget(app.qr_small, "state") == "hidden"
        assert app.canvas.itemcget(app.update_text, "state") == "hidden"
        assert is_newer("2.2", "2.1") and is_newer("1.10", "1.9") and not is_newer("2.0", "2.0")
        assert not is_newer("v2.1", "2.2")
        _save_self_test(app)
        app.root.destroy()
        _sound_self_test()
        print("temporal app: ok")
        return
    TemporalApp().root.mainloop()


if __name__ == "__main__":
    main()
