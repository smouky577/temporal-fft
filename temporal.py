"""Temporal FFT for a whole clip.

One real FFT along time, per pixel and color channel. Highpass and bandpass
keep the original frame and add the amplified motion. Lowpass keeps the
slow component itself.
"""

from __future__ import annotations

import gc
import os
import shutil
import subprocess
import sys
import tempfile
import ctypes

import cv2
import numpy as np


class Stopped(Exception):
    pass


def say_error(lang: str, key: str) -> str:
    table = {
        "open": ("Не мога да отворя клипа.", "Cannot open this clip."),
        "no_frames": ("Клипът няма кадри.", "The clip has no frames."),
        "too_few": ("Твърде малко кадри.", "Too few frames."),
        "no_writer": ("Не мога да създам изходния файл.", "Cannot create the output file."),
    }
    bg, en = table[key]
    return en if lang == "en" else bg


def _free_ram() -> int:
    class MemoryStatus(ctypes.Structure):
        _fields_ = (
            ("dwLength", ctypes.c_ulong),
            ("dwMemoryLoad", ctypes.c_ulong),
            ("ullTotalPhys", ctypes.c_ulonglong),
            ("ullAvailPhys", ctypes.c_ulonglong),
            ("ullTotalPageFile", ctypes.c_ulonglong),
            ("ullAvailPageFile", ctypes.c_ulonglong),
            ("ullTotalVirtual", ctypes.c_ulonglong),
            ("ullAvailVirtual", ctypes.c_ulonglong),
            ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
        )

    status = MemoryStatus()
    status.dwLength = ctypes.sizeof(status)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
        return 8 * 1024**3
    return int(status.ullAvailPhys)


def _scaled_size(width: int, height: int, max_width: int | None) -> tuple[int, int]:
    if width < 2 or height < 2:
        return 0, 0
    if max_width is not None and width > max_width:
        new_w = max(2, int(max_width) - int(max_width) % 2)
        new_h = max(2, int(round(height * new_w / width / 2.0) * 2))
        return new_h, new_w
    return height - height % 2, width - width % 2


def _progress_line(
    action: str,
    seen: int,
    total: int,
    row: int | None,
    rows: int | None,
    fps: float,
    lang: str = "bg",
) -> str:
    words = {
        "bg": {"read": "Чете", "compute": "Смята", "row": "ред", "to": "до", "sec": "сек"},
        "en": {"read": "Reading", "compute": "Computing", "row": "row", "to": "up to", "sec": "sec"},
    }
    label = words["en" if lang == "en" else "bg"]
    name = label.get(action, action)
    if total:
        text = f"{name} {seen}/{total}"
    else:
        text = f"{name} {seen}"
    if row is not None and rows:
        text += f", {label['row']} {row}/{rows}"
    if fps > 0 and seen > 0:
        text += f" · {label['to']} {seen / fps:.1f} {label['sec']}"
    return text


def _row_line(done: int, rows: int, lang: str) -> str:
    if lang == "en":
        return f"Computing row {done}/{rows}"
    return f"Смята ред {done}/{rows}"


def chunk_plan(frames: int, height: int, width: int, free_bytes: int) -> tuple[bool, int]:
    # float32 frames + complex spectrum + inverse transform + temporaries
    per = max(1, height * width * 3)
    need = per * max(frames, 1) * 20 + 2 * 1024**3
    if frames > 0 and need <= free_bytes:
        return False, frames
    room = min(max(free_bytes // 2, per * 8), 8 * 1024**3)
    chunk = max(8, int(room // per))
    return True, chunk


def clip_needs_chunks(path: str, max_width: int | None, max_seconds: float | None) -> tuple[bool, int]:
    capture = cv2.VideoCapture(path)
    if not capture.isOpened():
        return False, 0
    fps = float(capture.get(cv2.CAP_PROP_FPS) or 0)
    count = int(capture.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    width = int(capture.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
    height = int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
    capture.release()
    if fps < 1 or fps > 240:
        fps = 30.0
    height, width = _scaled_size(width, height, max_width)
    if width < 2 or height < 2:
        return True, 8
    limit = None if max_seconds is None else max(4, int(max_seconds * fps))
    if count > 0 and limit is not None:
        frames = min(count, limit)
    else:
        frames = count
    return chunk_plan(frames, height, width, _free_ram())


def load_frames(path: str, max_width: int | None, max_seconds: float | None, progress=None, cancel=None, lang: str = "bg"):
    capture = cv2.VideoCapture(path)
    if not capture.isOpened():
        raise RuntimeError(say_error(lang, "open"))
    fps = float(capture.get(cv2.CAP_PROP_FPS) or 0)
    if fps < 1 or fps > 240:
        fps = 30.0
    total = int(capture.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    limit = None if max_seconds is None else max(4, int(max_seconds * fps))
    frames = []
    while True:
        if cancel is not None and cancel():
            break
        if limit is not None and len(frames) >= limit:
            break
        ok, frame = capture.read()
        if not ok:
            break
        frame = _fit_width(frame, max_width)
        frames.append(frame)
        if progress is not None and (len(frames) == 1 or len(frames) % 8 == 0):
            progress(len(frames), total)
    capture.release()
    if cancel is not None and cancel():
        raise Stopped()
    if len(frames) < 4:
        raise RuntimeError(say_error(lang, "too_few"))
    return np.stack(frames).astype(np.float32), fps


def _scaled_size(width: int, height: int, max_width: int | None) -> tuple[int, int]:
    """Size before cropping to even numbers: shrunk to max_width, height kept in proportion."""
    if max_width is not None and width > max_width:
        new_h = max(2, int(round(height * max_width / width / 2) * 2))
        return max_width - max_width % 2, new_h
    return width, height


def fit_size(width: int, height: int, max_width: int | None) -> tuple[int, int]:
    """Width and height a frame gets from _fit_width."""
    width, height = _scaled_size(width, height, max_width)
    return width - width % 2, height - height % 2


def _fit_width(frame: np.ndarray, max_width: int | None) -> np.ndarray:
    height, width = frame.shape[:2]
    new_w, new_h = _scaled_size(width, height, max_width)
    if (new_w, new_h) != (width, height):
        frame = cv2.resize(frame, (new_w, new_h), interpolation=cv2.INTER_AREA)
    even_w, even_h = fit_size(width, height, max_width)
    if even_h != new_h or even_w != new_w:
        frame = frame[:even_h, :even_w]
    return frame


def _frame_mean(video) -> np.ndarray:
    """Mean of every frame and color over the whole picture, shape (count, channels)."""
    count = video.shape[0]
    out = np.zeros((count, video.shape[-1]), dtype=np.float64)
    step = 64
    for start in range(0, count, step):
        out[start:start + step] = np.asarray(video[start:start + step], dtype=np.float64).mean(axis=(1, 2))
    return out


def _edge_line(video: np.ndarray, fps: float):
    """Straight line per pixel that takes away the jump where the clip wraps around.

    The FFT treats the clip as a loop: when a pixel ends brighter than it starts, the jump
    from the last frame back to the first is smeared over both ends, and the first and last
    frames show a ghost of each other. Taking this line away first makes the ends meet. It
    costs one pass and no extra FFT, unlike mirroring the clip (twice the time).

    The jump is measured where the loop closes: a short straight fit (about 1/6 s, at least
    3 frames) at each end, carried half a frame past the edge. A plain mean of the ends
    was tried and failed: over half a period of a vibration it invents a tilt that is not
    there. The line has zero mean, so the average color (DC) stays as it was.
    Returns (rise, weights): line = rise * weights.
    """
    count = video.shape[0]
    edge = int(max(3, min(count // 4, round(float(fps) / 6.0))))
    t = np.arange(edge, dtype=np.float64) - (edge - 1) / 2.0
    slope_w = (t / float(np.sum(t * t))).reshape((edge,) + (1,) * (video.ndim - 1))
    head = np.asarray(video[:edge], dtype=np.float64)
    tail = np.asarray(video[-edge:], dtype=np.float64)
    reach = (edge + 1) / 2.0
    start = head.mean(axis=0) - reach * np.sum(head * slope_w, axis=0)
    end = tail.mean(axis=0) + reach * np.sum(tail * slope_w, axis=0)
    rise = (end - start).astype(np.float32)
    weights = ((np.arange(count, dtype=np.float64) + 0.5) / count - 0.5).astype(np.float32)
    return rise, weights.reshape((count,) + (1,) * (video.ndim - 1))


def filter_clip(
    video: np.ndarray,
    fps: float,
    mode: str,
    cutoff: float,
    low: float,
    high: float,
    gain: float,
    colors: bool = False,
    frame_mean: np.ndarray | None = None,
) -> np.ndarray:
    """frame_mean: for Slow on gray, the mean of each frame and color over the whole picture,
    shape (count, channels). Given when video is only a strip of rows; worked out here otherwise.
    """
    count = video.shape[0]
    base = video.astype(np.float32)
    if mode == "lowpass" and not colors:
        # Slow on gray amplifies up to 20x, and then the camera's own brightness and white
        # balance changes tint the whole picture. They change every pixel alike, so the mean
        # of each frame (per color) is taken away first; what moves in one part stays.
        # Same as frame_mean in fft.cpp.
        if frame_mean is None:
            frame_mean = _frame_mean(base)
        base -= np.asarray(frame_mean, dtype=np.float32).reshape((count, 1, 1, -1))
    rise, weights = _edge_line(base, fps)
    flat = base - rise * weights
    spectrum = np.fft.rfft(flat, axis=0)
    del flat
    freqs = np.fft.rfftfreq(count, d=1.0 / fps)
    if mode == "spectrum":
        mag = np.log1p(np.abs(spectrum))
        if high > low:
            keep = (freqs >= low) & (freqs <= high)
            if np.any(keep):
                mag = mag[keep]
                kept = freqs[keep]
            else:
                mag = mag[:1]
                kept = freqs[:1]
        else:
            kept = freqs
        sample = mag[1:] if mag.shape[0] > 1 and kept[0] <= 1e-8 else mag
        ref = np.percentile(sample, 99.5) if sample.size else 1.0
        if ref <= 1e-8:
            ref = 1.0
        floor = float(np.percentile(sample, 50)) if sample.size else 0.0
        floor, span = _spectrum_levels(floor, float(ref))
        scale = gain if gain > 0 else 1.0
        return (np.clip((mag - floor) / span * scale, 0, 1) * 255).astype(np.uint8)

    if mode == "highpass":
        mask = freqs >= cutoff
    elif mode == "lowpass":
        mask = freqs <= cutoff
    else:
        mask = (freqs >= low) & (freqs <= high)
    spectrum *= mask[:, None, None, None]
    slow_gray = mode == "lowpass" and not colors
    if slow_gray:
        # Slow on gray: only how the picture moves away from its average, so the still
        # background turns gray and weak slow changes (sway, sagging, breathing) can be
        # amplified up to 20x. Same as fft.cpp.
        spectrum[0] = 0
    result = np.fft.irfft(spectrum, n=count, axis=0)
    if mode == "lowpass":
        # The line is the slowest change of all, so it belongs to the slow picture.
        # Fast and Band drop it anyway; with colors they add the original frame, line included.
        slow = result + rise * weights
        out = np.clip(128 + gain * slow if slow_gray else slow, 0, 255)
    elif colors:
        out = np.clip(video + gain * result, 0, 255)
    else:
        out = np.clip(128 + gain * result, 0, 255)
    return out.astype(np.uint8)


def _drop_memmap(mapped) -> None:
    if mapped is None:
        return
    try:
        mapped.flush()
    except Exception:
        pass
    handle = getattr(mapped, "_mmap", None)
    if handle is not None:
        try:
            handle.close()
        except Exception:
            pass
        try:
            mapped._mmap = None
        except Exception:
            pass


def _check_cancel(cancel) -> None:
    if cancel is not None and cancel():
        raise Stopped()


def _band_size(count: int, height: int, width: int, channels: int, max_band: int | None) -> int:
    row_bytes = max(1, int(count) * int(width) * int(channels) * 4)
    band = max(1, min(int(height), (64 * 1024 * 1024) // row_bytes))
    if max_band is not None:
        band = max(1, min(band, int(max_band)))
    if band > 1 and band % 2:
        band -= 1
    return max(1, band)


def _freq_index(count: int, fps: float, low: float, high: float) -> np.ndarray:
    freqs = np.fft.rfftfreq(count, d=1.0 / fps)
    if high > low:
        chosen = np.flatnonzero((freqs >= low) & (freqs <= high))
        if chosen.size == 0:
            middle = (float(low) + float(high)) * 0.5
            chosen = np.array([int(np.argmin(np.abs(freqs - middle)))], dtype=np.int64)
        return np.asarray(chosen, dtype=np.int64)
    return np.arange(freqs.size, dtype=np.int64)


# Frames played per second in a saved spectrum. Its frames are frequencies, not moments,
# so the clip's own rate would make 25 frames of a 240 fps clip last a tenth of a second.
SPECTRUM_FPS = 10.0


def _spectrum_levels(floor: float, ref: float) -> tuple[float, float]:
    """Black at the median magnitude, white at the 99.5th percentile.

    Log magnitudes sit close together, so scaling from zero turned almost every pixel white.
    """
    span = ref - floor
    if span <= 1e-8:
        return 0.0, ref if ref > 1e-8 else 1.0
    return floor, span


def _histogram_quantile(point: int, hist: np.ndarray, log_lo: float, log_hi: float, min_pos: float, q: float) -> float:
    """Quantile q of the magnitudes counted in hist; point counts the ones at zero."""
    positive = int(hist.sum())
    total = int(point) + positive
    if total <= 0 or positive <= 0:
        return 0.0
    if total == 1:
        return float(min_pos)
    target = q * (total - 1)
    lower = int(np.floor(target))
    upper = int(np.ceil(target))
    frac = target - lower
    if upper < point:
        return 0.0
    if lower < point:
        return frac * float(min_pos)
    rank = target - point
    width = (log_hi - log_lo) / float(hist.size)
    running = 0.0
    estimate = log_hi
    for index, count in enumerate(hist.tolist()):
        count = int(count)
        if count <= 0:
            continue
        nxt = running + count
        if rank < nxt:
            estimate = log_lo + (index + (rank - running) / count) * width
            break
        running = nxt
    return float(np.exp(estimate))


def _histogram_ref(point: int, hist: np.ndarray, log_lo: float, log_hi: float, min_pos: float) -> float:
    value = _histogram_quantile(point, hist, log_lo, log_hi, min_pos, 0.995)
    return value if value > 1e-8 else 1.0


def _spectrum_stored(src, dst, fps, low, high, gain, cancel, on_band, max_band) -> None:
    count, height, width, channels = src.shape
    freqs = np.fft.rfftfreq(count, d=1.0 / fps)
    keep = _freq_index(count, fps, low, high)
    kept = int(keep.size)
    drop_dc = kept > 1 and float(freqs[int(keep[0])]) <= 1e-8
    band = _band_size(count, height, width, channels, max_band)
    folder = tempfile.mkdtemp(prefix="temporal-fft-mag-")
    mag = None
    try:
        mag = np.memmap(
            os.path.join(folder, "mag.dat"),
            dtype=np.float32,
            mode="w+",
            shape=(kept, height, width, channels),
        )
        # Log bins: a linear 4096-bin grid smears the quiet tail and the
        # scaled frame drifts by more than a couple of levels.
        bins = 4096
        point_cut = 1e-8
        mag_cap = float(np.log1p(float(count) * 255.0)) + 1.0
        if mag_cap <= point_cut:
            mag_cap = point_cut * 10.0
        log_lo = float(np.log(point_cut))
        log_hi = float(np.log(mag_cap))
        hist = np.zeros(bins, dtype=np.int64)
        point = 0
        min_pos = None
        for top in range(0, height, band):
            _check_cancel(cancel)
            bottom = min(height, top + band)
            slab = np.array(src[:, top:bottom], dtype=np.float32, copy=True)
            # Same edge line as filter_clip: without it the jump from the end back to the
            # start shows up as false strength at the low frequencies.
            rise, weights = _edge_line(slab, fps)
            slab -= rise * weights
            spectrum = np.fft.rfft(slab, axis=0)
            part = np.log1p(np.abs(spectrum[keep])).astype(np.float32, copy=False)
            mag[:, top:bottom] = part
            sample = part[1:] if drop_dc else part
            if sample.size:
                point += int(np.count_nonzero(sample <= point_cut))
                positive = sample[sample > point_cut]
                if positive.size:
                    smallest = float(positive.min())
                    min_pos = smallest if min_pos is None else min(min_pos, smallest)
                    logs = np.log(np.clip(np.asarray(positive, dtype=np.float64), point_cut, mag_cap))
                    hist += np.histogram(logs, bins=bins, range=(log_lo, log_hi))[0]
            del slab, spectrum, part, sample
            if on_band is not None:
                on_band(bottom, height)
        smallest = 0.0 if min_pos is None else min_pos
        ref = _histogram_ref(point, hist, log_lo, log_hi, smallest)
        floor = _histogram_quantile(point, hist, log_lo, log_hi, smallest, 0.5)
        floor, span = _spectrum_levels(floor, ref)
        scale = gain if gain > 0 else 1.0
        for top in range(0, height, band):
            _check_cancel(cancel)
            bottom = min(height, top + band)
            part = np.array(mag[:, top:bottom], dtype=np.float64, copy=True)
            dst[:, top:bottom] = (np.clip((part - floor) / span * scale, 0.0, 1.0) * 255.0).astype(np.uint8)
            del part
            if on_band is not None:
                on_band(bottom, height)
        mag.flush()
    finally:
        _drop_memmap(mag)
        mag = None
        gc.collect()
        shutil.rmtree(folder, ignore_errors=True)


def _filter_stored(src, dst, fps, mode, cutoff, low, high, gain, colors, cancel, on_band, max_band=None) -> None:
    if mode == "spectrum":
        _spectrum_stored(src, dst, fps, low, high, gain, cancel, on_band, max_band)
        return
    count, height, width, channels = src.shape
    band = _band_size(count, height, width, channels, max_band)
    # Whole frames, not the strip: every strip must take away the same mean.
    means = _frame_mean(src) if mode == "lowpass" and not colors else None
    for top in range(0, height, band):
        _check_cancel(cancel)
        bottom = min(height, top + band)
        slab = np.array(src[:, top:bottom], dtype=np.float32, copy=True)
        filtered = filter_clip(slab, fps, mode, cutoff, low, high, gain, colors, means)
        dst[:, top:bottom] = filtered
        del slab, filtered
        if on_band is not None:
            on_band(bottom, height)


def render_clip(
    path: str,
    dest: str,
    mode: str,
    cutoff: float,
    low: float,
    high: float,
    gain: float,
    max_width: int | None,
    max_seconds: float | None,
    gray: bool = False,
    colors: bool = False,
    progress=None,
    cancel=None,
    lang: str = "bg",
    chunk_frames: int | None = None,
    overlap_frames: int | None = None,
) -> tuple[int, float]:
    """Filter every frame along time, in row strips, and write one file.

    chunk_frames and overlap_frames are accepted and ignored.
    """
    del chunk_frames, overlap_frames
    capture = cv2.VideoCapture(path)
    if not capture.isOpened():
        capture.release()
        raise RuntimeError(say_error(lang, "open"))
    fps = float(capture.get(cv2.CAP_PROP_FPS) or 0)
    if fps < 1 or fps > 240:
        fps = 30.0
    reported = int(capture.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    limit = None if max_seconds is None else max(4, int(max_seconds * fps))
    total = reported if limit is None else (min(reported, limit) if reported else limit)

    ok, first = capture.read()
    if not ok or first is None:
        capture.release()
        raise RuntimeError(say_error(lang, "no_frames"))
    first = _fit_width(first, max_width)
    height, width = first.shape[:2]
    ext = os.path.splitext(dest)[1].lower()
    code = "XVID" if ext == ".avi" else "mp4v"
    out_fps = SPECTRUM_FPS if mode == "spectrum" else fps
    writer = cv2.VideoWriter(dest, cv2.VideoWriter_fourcc(*code), float(out_fps), (width, height))
    if not writer.isOpened():
        capture.release()
        raise RuntimeError(say_error(lang, "no_writer"))

    work = tempfile.mkdtemp(prefix="temporal-fft-")
    src = None
    dst = None
    writer_open = True

    def say(text: str) -> None:
        if progress is not None:
            progress(text)

    try:
        raw_path = os.path.join(work, "in.dat")
        seen = 0
        pending = first
        with open(raw_path, "wb") as raw:
            while True:
                _check_cancel(cancel)
                if limit is not None and seen >= limit:
                    break
                if pending is not None:
                    frame = pending
                    pending = None
                else:
                    got, frame = capture.read()
                    if not got or frame is None:
                        break
                    frame = _fit_width(frame, max_width)
                    if frame.shape[0] != height or frame.shape[1] != width:
                        frame = cv2.resize(frame, (width, height), interpolation=cv2.INTER_AREA)
                raw.write(np.ascontiguousarray(frame).tobytes())
                seen += 1
                if seen == 1 or seen % 8 == 0:
                    say(_progress_line("read", seen, total, None, None, fps, lang))
        if seen > 1 and seen % 8 != 0:
            say(_progress_line("read", seen, total, None, None, fps, lang))
        if seen < 4:
            raise RuntimeError(say_error(lang, "too_few"))

        src = np.memmap(raw_path, dtype=np.uint8, mode="r", shape=(seen, height, width, 3))
        out_count = int(_freq_index(seen, fps, low, high).size) if mode == "spectrum" else seen
        dst = np.memmap(
            os.path.join(work, "out.dat"),
            dtype=np.uint8,
            mode="w+",
            shape=(out_count, height, width, 3),
        )

        def on_band(done: int, rows: int) -> None:
            say(_row_line(done, rows, lang))

        _filter_stored(
            src,
            dst,
            fps,
            mode,
            cutoff,
            low,
            high,
            gain,
            bool(colors or gray),
            cancel,
            on_band,
        )
        dst.flush()
        written = 0
        for index in range(out_count):
            _check_cancel(cancel)
            frame = np.array(dst[index], copy=True)
            if gray:
                mono = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
                frame = cv2.cvtColor(mono, cv2.COLOR_GRAY2BGR)
            writer.write(np.ascontiguousarray(frame))
            written += 1
        if written < 1:
            raise RuntimeError(say_error(lang, "too_few"))
        return written, out_fps
    except Exception:
        writer.release()
        writer_open = False
        try:
            os.remove(dest)
        except OSError:
            pass
        raise
    finally:
        if writer_open:
            writer.release()
        capture.release()
        _drop_memmap(src)
        _drop_memmap(dst)
        src = None
        dst = None
        gc.collect()
        shutil.rmtree(work, ignore_errors=True)


def write_video(path: str, frames: np.ndarray, fps: float, progress=None, cancel=None, lang: str = "bg") -> None:
    count, height, width, _ = frames.shape
    ext = os.path.splitext(path)[1].lower()
    code = "XVID" if ext == ".avi" else "mp4v"
    writer = cv2.VideoWriter(path, cv2.VideoWriter_fourcc(*code), float(fps), (width, height))
    if not writer.isOpened():
        raise RuntimeError(say_error(lang, "no_writer"))
    try:
        for index, frame in enumerate(frames):
            if cancel is not None and cancel():
                raise Stopped()
            writer.write(frame)
            if progress is not None and (index == 0 or index % 8 == 0 or index + 1 == count):
                progress(index + 1, count)
    finally:
        writer.release()


def find_ffmpeg() -> str | None:
    """ffmpeg next to this file, on PATH, or from the imageio-ffmpeg package."""
    here = os.path.dirname(os.path.abspath(__file__))
    for name in ("ffmpeg.exe", "ffmpeg"):
        local = os.path.join(here, name)
        if os.path.isfile(local):
            return local
    found = shutil.which("ffmpeg")
    if found:
        return found
    try:
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None


def add_audio(source: str, dest: str, seconds: float) -> bool:
    """Copy the sound of source into dest, cut to the same length.

    Only for Fast, Slow and Band: they keep the frame count and fps, so the
    sound still matches the picture. Returns False when there is no ffmpeg,
    no sound in the clip, or ffmpeg fails; dest then stays silent.
    """
    exe = find_ffmpeg()
    if exe is None or seconds <= 0 or not os.path.isfile(dest):
        return False
    root, ext = os.path.splitext(dest)
    temp = root + ".with-audio" + ext
    if ext.lower() == ".avi":
        choices = (["-c:a", "libmp3lame", "-b:a", "192k"], ["-c:a", "pcm_s16le"])
    else:
        choices = (["-c:a", "copy"], ["-c:a", "aac", "-b:a", "160k"])
    hidden = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
    try:
        for audio in choices:
            command = [
                exe, "-v", "error", "-y",
                "-i", dest, "-i", source,
                "-map", "0:v:0", "-map", "1:a:0",
                "-c:v", "copy", *audio,
                "-t", f"{seconds:.3f}",
                temp,
            ]
            try:
                done = subprocess.run(command, capture_output=True, creationflags=hidden, timeout=600)
            except (OSError, subprocess.SubprocessError):
                return False
            if done.returncode == 0 and os.path.isfile(temp) and os.path.getsize(temp) > 0:
                os.replace(temp, dest)
                return True
        return False
    finally:
        try:
            os.remove(temp)
        except OSError:
            pass


def _self_test() -> None:
    # A pixel that brightens steadily: the ends must not bleed into each other.
    ramp = np.linspace(40, 200, 300, dtype=np.float32).reshape(300, 1, 1, 1) * np.ones((1, 2, 2, 3), np.float32)
    slow = filter_clip(ramp, 30.0, "lowpass", 2.0, 0, 0, 1, colors=True).astype(np.float32)
    assert np.abs(slow - ramp).max() <= 1.5, np.abs(slow - ramp).max()
    # Slow on gray: one pixel's ramp minus its average, times the gain, around 128.
    # (A ramp over the whole picture is a brightness change and turns gray: see below.)
    slow_gray = filter_clip(ramp, 30.0, "lowpass", 2.0, 0, 0, 4, frame_mean=np.zeros((300, 3))).astype(np.float32)
    assert np.abs(slow_gray - np.clip(128 + 4 * (ramp - 120), 0, 255)).max() <= 2.0
    assert np.abs(filter_clip(ramp, 30.0, "lowpass", 2.0, 0, 0, 4).astype(np.float32) - 128).max() <= 1.0
    fast = filter_clip(ramp, 30.0, "highpass", 2.0, 0, 0, 3).astype(np.float32)
    assert np.abs(fast - 128).max() <= 1.5, np.abs(fast - 128).max()
    assert fit_size(1920, 1080, 480) == (480, 270)
    assert fit_size(1080, 1920, 480) == (480, 854)
    assert fit_size(641, 361, None) == (640, 360)
    assert fit_size(320, 240, 480) == (320, 240)
    for size, limit in (((1920, 1080), 480), ((1080, 1920), 481), ((641, 361), None), ((333, 201), 160)):
        image = np.zeros((size[1], size[0], 3), np.uint8)
        fitted = _fit_width(image, limit)
        assert (fitted.shape[1], fitted.shape[0]) == fit_size(size[0], size[1], limit)

    count = 32
    fps = float(count)
    sine = 40 + 3 * np.sin(2 * np.pi * 2 * np.arange(count) / count)
    video = np.broadcast_to(sine[:, None, None, None], (count, 2, 2, 3)).astype(np.float32).copy()
    fast = filter_clip(video, fps, "highpass", 1.5, 0, 0, 2).astype(np.float32)
    expect = 128 + 6 * np.sin(2 * np.pi * 2 * np.arange(count) / count)
    assert np.max(np.abs(fast - expect[:, None, None, None])) < 2
    colored = filter_clip(video, fps, "highpass", 1.5, 0, 0, 2, colors=True).astype(np.float32)
    color_expect = 40 + 9 * np.sin(2 * np.pi * 2 * np.arange(count) / count)
    assert np.max(np.abs(colored - color_expect[:, None, None, None])) < 2

    slow = filter_clip(video, fps, "lowpass", 0.5, 0, 0, 1, colors=True)
    assert np.all(np.abs(slow.astype(np.int16) - 40) <= 1)
    slow_gray = filter_clip(video, fps, "lowpass", 0.5, 0, 0, 3)
    assert np.all(np.abs(slow_gray.astype(np.int16) - 128) <= 1)
    # The whole picture slowly brightening and turning red (what the camera does by itself)
    # stays gray; a patch that slowly changes on its own shows.
    frames_n = 120
    slow_wave = np.sin(2 * np.pi * 0.4 * np.arange(frames_n) / 30.0).astype(np.float32)
    drift = np.full((frames_n, 6, 8, 3), 100, np.float32) + 10 * slow_wave[:, None, None, None]
    drift[:, :, :, 2] += 6 * slow_wave[:, None, None]
    drift[:, :2, :2] += 10 * slow_wave[:, None, None, None]
    drift_out = filter_clip(drift, 30.0, "lowpass", 2.0, 0, 0, 3).astype(np.float32)
    assert np.abs(drift_out[:, :, 4:] - 128).max() <= 8, np.abs(drift_out[:, :, 4:] - 128).max()
    assert np.abs(drift_out[:, :2, :2] - 128).max() >= 15

    band = filter_clip(video, fps, "bandpass", 0, 1.5, 2.5, 1).astype(np.float32)
    band_expect = 128 + 3 * np.sin(2 * np.pi * 2 * np.arange(count) / count)
    assert np.max(np.abs(band - band_expect[:, None, None, None])) < 2
    band_color = filter_clip(video, fps, "bandpass", 0, 1.5, 2.5, 1, colors=True).astype(np.float32)
    band_color_expect = 40 + 6 * np.sin(2 * np.pi * 2 * np.arange(count) / count)
    assert np.max(np.abs(band_color - band_color_expect[:, None, None, None])) < 2

    spec = filter_clip(video, fps, "spectrum", 0, 0, 0, 1)
    assert spec.shape[0] == count // 2 + 1
    assert spec.max() > 200
    narrow = filter_clip(video, fps, "spectrum", 0, 1.5, 2.5, 1)
    assert 1 <= narrow.shape[0] < spec.shape[0]
    bright = filter_clip(video, fps, "spectrum", 0, 0, 0, 2)
    assert bright.mean() >= spec.mean()

    import tempfile

    folder = tempfile.mkdtemp()
    sample = os.path.join(folder, "in.mp4")
    out = os.path.join(folder, "out.mp4")
    blank = np.zeros((12, 48, 64, 3), np.uint8)
    blank[:, :, :] = (20, 40, 80)
    for index in range(12):
        blank[index, 10:30, 8 + index : 20 + index] = 220
    write_video(sample, blank, 24)
    loaded, loaded_fps = load_frames(sample, 32, None)
    assert loaded.shape[2] == 32
    assert abs(loaded_fps - 24) < 0.2
    filtered = filter_clip(loaded, loaded_fps, "highpass", 1, 0, 0, 3)
    write_video(out, filtered, loaded_fps)
    chunked, chunk_frames = chunk_plan(1500, 3840, 2160, 16 * 1024**3)
    assert chunked and 8 <= chunk_frames < 1500
    once, whole = chunk_plan(300, 480, 270, 16 * 1024**3)
    assert once is False and whole == 300

    check = cv2.VideoCapture(out)
    ok, frame = check.read()
    check.release()
    assert ok and frame is not None and frame.shape[1] == 32

    pieces = os.path.join(folder, "pieces.mp4")
    longer = np.zeros((20, 24, 32, 3), np.uint8)
    longer[:, :, :] = (30, 60, 90)
    for index in range(20):
        longer[index, 4:16, index : index + 4] = 200
    write_video(os.path.join(folder, "long.mp4"), longer, 10)
    produced, produced_fps = render_clip(
        os.path.join(folder, "long.mp4"),
        pieces,
        "highpass",
        1,
        0,
        0,
        2,
        None,
        None,
        chunk_frames=8,
        overlap_frames=2,
    )
    assert produced == 20
    assert abs(produced_fps - 10) < 0.2

    def disk_frames(video, clip_fps, mode, cut, lo, hi, amp, use_colors=False, max_band=2):
        bench = tempfile.mkdtemp(prefix="temporal-fft-test-")
        mapped_src = mapped_dst = None
        try:
            frames, frame_h, frame_w, _ = video.shape
            mapped_src = np.memmap(
                os.path.join(bench, "src.dat"), dtype=np.uint8, mode="w+", shape=video.shape
            )
            mapped_src[:] = video
            mapped_src.flush()
            out_count = frames
            if mode == "spectrum":
                out_count = int(_freq_index(frames, clip_fps, lo, hi).size)
            mapped_dst = np.memmap(
                os.path.join(bench, "dst.dat"),
                dtype=np.uint8,
                mode="w+",
                shape=(out_count, frame_h, frame_w, 3),
            )
            _filter_stored(
                mapped_src, mapped_dst, clip_fps, mode, cut, lo, hi, amp, use_colors, None, None, max_band
            )
            mapped_dst.flush()
            return np.array(mapped_dst)
        finally:
            _drop_memmap(mapped_src)
            _drop_memmap(mapped_dst)
            gc.collect()
            shutil.rmtree(bench, ignore_errors=True)

    def same_as_ram(video, clip_fps, mode, cut, lo, hi, amp, use_colors=False):
        ram = filter_clip(video.astype(np.float32), clip_fps, mode, cut, lo, hi, amp, use_colors)
        disk = disk_frames(video, clip_fps, mode, cut, lo, hi, amp, use_colors, 2)
        assert ram.shape == disk.shape, (mode, ram.shape, disk.shape)
        delta = int(np.max(np.abs(ram.astype(np.int16) - disk.astype(np.int16))))
        assert delta <= 2, (mode, use_colors, delta)

    count = 32
    fps = 16.0
    wave = np.sin(2 * np.pi * 4 * np.arange(count) / count)
    made = np.zeros((count, 8, 6, 3), np.float32)
    level = np.zeros((8, 1, 1), np.float32)
    level[:4] = 28
    level[4:] = 4
    made[:] = 128 + level * wave[:, None, None, None]
    made += np.linspace(-6, 6, 6, dtype=np.float32)[None, None, :, None]
    # A little camera-like noise: with a perfectly clean clip the spectrum has a few separate
    # values only, and the exact median and the histogram median land on different ones.
    made += np.random.default_rng(7).normal(0, 1.5, made.shape).astype(np.float32)
    made = np.clip(np.rint(made), 0, 255).astype(np.uint8)
    for mode, cut, lo, hi, amp, use_colors in (
        ("highpass", 1.0, 0.0, 0.0, 2.0, False),
        ("lowpass", 0.5, 0.0, 0.0, 1.0, False),
        ("bandpass", 0.0, 1.0, 3.0, 2.0, False),
        ("spectrum", 0.0, 0.0, 0.0, 1.0, False),
        ("spectrum", 0.0, 0.0, 0.0, 2.0, False),
        ("highpass", 1.0, 0.0, 0.0, 2.0, True),
        ("bandpass", 0.0, 1.0, 3.0, 1.0, True),
        ("spectrum", 0.0, 1.5, 2.5, 1.0, False),
    ):
        same_as_ram(made, fps, mode, cut, lo, hi, amp, use_colors)

    band_freqs = np.fft.rfftfreq(count, d=1.0 / fps)
    kept = int(np.count_nonzero((band_freqs >= 1.5) & (band_freqs <= 2.5)))
    narrow = disk_frames(made, fps, "spectrum", 0.0, 1.5, 2.5, 1.0, False, 2)
    assert narrow.shape[0] == kept and kept >= 1
    assert int(_freq_index(count, fps, 10.0, 12.0)[0]) == int(np.argmin(np.abs(band_freqs - 11.0)))
    assert disk_frames(made, fps, "spectrum", 0.0, 10.0, 12.0, 1.0).shape[0] == 1

    ram = filter_clip(made.astype(np.float32), fps, "spectrum", 0, 0, 0, 1)
    strips = np.concatenate(
        [
            filter_clip(made[:, top : top + 2].astype(np.float32), fps, "spectrum", 0, 0, 0, 1)
            for top in range(0, made.shape[1], 2)
        ],
        axis=1,
    )
    assert int(np.max(np.abs(ram.astype(np.int16) - strips.astype(np.int16)))) > 2
    assert int(ram[4, :4].max()) > int(ram[4, 4:].max()) + 20

    still = np.full((32, 8, 8, 3), 90, np.uint8)
    still = still.copy()
    still[:, 0, 0, 0] = np.clip(90 + 15 * np.sin(2 * np.pi * np.arange(32) / 32), 0, 255).astype(np.uint8)
    same_as_ram(still, 16.0, "spectrum", 0, 0, 0, 1)

    rng = np.random.default_rng(0)
    noise = rng.integers(0, 256, size=(24, 10, 8, 3), dtype=np.uint8)
    for mode, cut, lo, hi, amp in (
        ("highpass", 1.0, 0.0, 0.0, 2.0),
        ("lowpass", 0.5, 0.0, 0.0, 1.0),
        ("bandpass", 0.0, 1.0, 3.0, 1.0),
        ("spectrum", 0.0, 0.0, 0.0, 1.0),
    ):
        same_as_ram(noise, 12.0, mode, cut, lo, hi, amp)

    # Default gain 3 must leave a picture: black below the median, not a white screen.
    lively = filter_clip(noise.astype(np.float32), 12.0, "spectrum", 0, 0.5, 5.0, 3)
    assert float((lively >= 250).mean()) < 0.5
    assert float((lively <= 5).mean()) > 0.3
    assert _spectrum_levels(2.0, 2.0) == (0.0, 2.0)
    assert _spectrum_levels(1.0, 3.0) == (1.0, 2.0)

    sooner, _ = chunk_plan(200, 270, 480, 3 * 1024**3)
    assert sooner is True

    spec_in = os.path.join(folder, "spec-in.mp4")
    spec_out = os.path.join(folder, "spec-out.mp4")
    write_video(spec_in, made, fps)
    notes = []
    produced, produced_fps = render_clip(
        spec_in,
        spec_out,
        "spectrum",
        0,
        1.5,
        2.5,
        1,
        None,
        None,
        progress=notes.append,
    )
    used = np.fft.rfftfreq(made.shape[0], d=1.0 / fps)
    expect_n = int(np.count_nonzero((used >= 1.5) & (used <= 2.5)))
    assert 1 <= produced < made.shape[0] // 2 + 1
    assert produced == expect_n
    assert produced_fps == SPECTRUM_FPS
    reader = cv2.VideoCapture(spec_out)
    assert abs(float(reader.get(cv2.CAP_PROP_FPS)) - SPECTRUM_FPS) < 0.2
    reader.release()
    assert any(line.startswith("Чете ") for line in notes)
    assert sum(line.startswith("Смята ред ") for line in notes) >= 2
    reader = cv2.VideoCapture(spec_out)
    seen_out = 0
    while True:
        ok, _frame = reader.read()
        if not ok:
            break
        seen_out += 1
    reader.release()
    assert seen_out == produced

    exe = find_ffmpeg()
    if exe is None:
        # The exe carries its own ffmpeg (build_exe.py); there a missing one is a broken build.
        assert not getattr(sys, "frozen", False), "the exe has no ffmpeg"
        print("audio test skipped: no ffmpeg")
    else:
        hidden = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
        sound_in = os.path.join(folder, "sound-in.mp4")
        sound_out = os.path.join(folder, "sound-out.mp4")
        subprocess.run(
            [exe, "-v", "error", "-y",
             "-f", "lavfi", "-i", "testsrc=size=64x48:rate=30:duration=3",
             "-f", "lavfi", "-i", "sine=frequency=440:duration=3",
             "-c:v", "mpeg4", "-c:a", "aac", "-shortest", sound_in],
            check=True, capture_output=True, creationflags=hidden,
        )
        written, out_fps = render_clip(sound_in, sound_out, "highpass", 2.0, 1.0, 3.0, 2.0, None, 2.0)
        assert add_audio(sound_in, sound_out, written / out_fps)
        probe = subprocess.run([exe, "-i", sound_out], capture_output=True, text=True, creationflags=hidden)
        assert "Audio:" in probe.stderr and "Video:" in probe.stderr
        reader = cv2.VideoCapture(sound_out)
        assert int(reader.get(cv2.CAP_PROP_FRAME_COUNT)) == written
        reader.release()
        silent = os.path.join(folder, "silent.mp4")
        write_video(silent, made, fps)
        assert not add_audio(silent, sound_out, 1.0)
        print("audio test: ok")
    print("temporal tests: ok")


if __name__ == "__main__":
    _self_test()
