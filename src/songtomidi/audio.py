"""ffmpeg (from the PATH, else the copy imageio-ffmpeg ships), conversions, and loudness envelopes for the pictures."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from functools import lru_cache

import numpy as np


@lru_cache(maxsize=1)
def ffmpeg_exe() -> str:
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    import imageio_ffmpeg

    return imageio_ffmpeg.get_ffmpeg_exe()


def ensure_ffmpeg_on_path():
    """audio-separator (and dettato, for some formats) call a program named plain "ffmpeg". When there is none on the
    PATH, put the imageio-ffmpeg copy under that name in the cache folder and add that folder to this process's PATH."""
    if shutil.which("ffmpeg"):
        return
    from .settings import cache_dir

    src = ffmpeg_exe()
    folder = cache_dir() / "bin"
    folder.mkdir(parents=True, exist_ok=True)
    dst = folder / ("ffmpeg.exe" if sys.platform == "win32" else "ffmpeg")
    if not dst.exists() or dst.stat().st_size != os.path.getsize(src):
        tmp = dst.with_name(dst.name + ".tmp")
        try:
            if tmp.exists():
                tmp.unlink()
            try:
                os.link(src, tmp)                  # no copy needed on the same disk
            except OSError:
                shutil.copyfile(src, tmp)
                os.chmod(tmp, 0o755)
            os.replace(tmp, dst)
        except OSError:
            if not dst.exists():
                raise
    os.environ["PATH"] = str(folder) + os.pathsep + os.environ.get("PATH", "")


def _run(args: list[str]):
    flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    run = subprocess.run([ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-y", *args], capture_output=True,
                         creationflags=flags)
    if run.returncode:
        raise RuntimeError("ffmpeg: " + run.stderr.decode(errors="replace").strip()[-800:])


def to_mp3(src: str, dst: str, tags: dict[str, str] | None = None):
    """The highest-quality MP3 there is: 320 kbps constant bit rate, 44.1 kHz."""
    meta = []
    for k, v in (tags or {}).items():
        if v:
            meta += ["-metadata", f"{k}={v}"]
    _run(["-i", src, "-vn", "-map_metadata", "-1", *meta, "-codec:a", "libmp3lame", "-b:a", "320k", "-ar", "44100", dst])


def to_wav(src: str, dst: str):
    """Lossless 44.1 kHz stereo for the separation model (made from the original download, not from the MP3)."""
    _run(["-i", src, "-vn", "-ac", "2", "-ar", "44100", "-c:a", "pcm_s16le", dst])


def read_mono(path: str) -> tuple[np.ndarray, int]:
    import soundfile as sf

    x, rate = sf.read(path, dtype="float32", always_2d=True)
    return x.mean(1), int(rate)


def envelope(x: np.ndarray, columns: int) -> np.ndarray:
    """Loudness (RMS) in `columns` equal slices of x, not yet normalised."""
    if len(x) == 0:
        return np.zeros(columns, np.float32)
    edges = np.linspace(0, len(x), columns + 1).astype(int)
    out = np.empty(columns, np.float32)
    for i in range(columns):
        seg = x[edges[i]:max(edges[i + 1], edges[i] + 1)]
        out[i] = float(np.sqrt(np.mean(seg.astype(np.float64) ** 2))) if len(seg) else 0.0
    return out


def rms(x: np.ndarray) -> float:
    return float(np.sqrt(np.mean(x.astype(np.float64) ** 2))) if len(x) else 0.0


def nice_name(text: str) -> str:
    """A file name that works on Windows, macOS and Linux."""
    bad = '<>:"/\\|?*'
    cleaned = "".join("_" if c in bad or ord(c) < 32 else c for c in text).strip(" .")
    return cleaned[:150] or "song"


def unique_path(path: str) -> str:
    """path, or "name (2).mid", "name (3).mid", ... when it exists already."""
    if not os.path.exists(path):
        return path
    root, ext = os.path.splitext(path)
    n = 2
    while os.path.exists(f"{root} ({n}){ext}"):
        n += 1
    return f"{root} ({n}){ext}"
