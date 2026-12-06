"""Build a portable Windows exe: dist/Temporal-FFT.exe

One file, no Python needed on the other computer. Same way as Motion Extraction:
a single exe instead of an installer, so there is nothing to install or remove.
ffmpeg from imageio-ffmpeg goes inside, so the sound is copied there too.

Run with the global Python (needs PyInstaller, OpenCV, NumPy, Pillow, imageio-ffmpeg, segno for the help QR):
    C:\\Python314\\python.exe build_exe.py
"""

from __future__ import annotations

import os
import subprocess
import sys

from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.abspath(__file__))
BUILD = os.path.join(HERE, "build")
ICON = os.path.join(BUILD, "icon.ico")


def _bezier(p0, p1, p2, p3, steps=40):
    for i in range(steps + 1):
        t = i / steps
        u = 1 - t
        yield (
            u ** 3 * p0[0] + 3 * u * u * t * p1[0] + 3 * u * t * t * p2[0] + t ** 3 * p3[0],
            u ** 3 * p0[1] + 3 * u * u * t * p1[1] + 3 * u * t * t * p2[1] + t ** 3 * p3[1],
        )


def draw_icon(size: int = 256) -> Image.Image:
    """The phone's launcher icon (res/drawable/ic_launcher.xml): a wave on dark green-black."""
    big = 1080
    k = big / 108
    img = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((0, 0, big - 1, big - 1), radius=round(18 * k), fill="#10120F")
    curves = (
        ((18, 70), (30, 70), (30, 38), (42, 38)),
        ((42, 38), (54, 38), (54, 70), (66, 70)),
        ((66, 70), (78, 70), (78, 46), (90, 46)),
    )
    points = []
    for curve in curves:
        points.extend(_bezier(*curve, steps=400))
    # A row of dots instead of a thick line: Pillow's joints leave small notches.
    radius = 3 * k
    for x, y in points:
        x, y = x * k, y * k
        d.ellipse((x - radius, y - radius, x + radius, y + radius), fill="#D6F25C")
    return img.resize((size, size), Image.LANCZOS)


def write_ico(path: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    draw_icon(256).save(path, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])


def main() -> int:
    write_ico(ICON)
    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm", "--clean", "--onefile", "--windowed",
        "--name", "Temporal-FFT",
        "--icon", ICON,
        "--distpath", os.path.join(HERE, "dist"),
        "--workpath", BUILD,
        "--specpath", BUILD,
        # The ffmpeg binary lives in the package's data, PyInstaller does not see it by itself.
        "--collect-all", "imageio_ffmpeg",
        "--exclude-module", "matplotlib",
        "--exclude-module", "scipy",
        "--exclude-module", "pandas",
        "--exclude-module", "IPython",
        "--exclude-module", "pytest",
        os.path.join(HERE, "temporal_app.py"),
    ]
    result = subprocess.run(cmd, cwd=HERE)
    if result.returncode:
        return result.returncode
    exe = os.path.join(HERE, "dist", "Temporal-FFT.exe")
    print("built:", exe, f"{os.path.getsize(exe) / 1e6:.1f} MB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
