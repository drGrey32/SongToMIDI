"""Downloading with yt-dlp: the best audio stream there is, with byte-by-byte progress for the screen."""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Callable

log = logging.getLogger("songtomidi")


class _QuietLogger:
    def debug(self, msg):
        log.debug(msg)

    def info(self, msg):
        log.debug(msg)

    def warning(self, msg):
        log.info("yt-dlp: %s", msg)

    def error(self, msg):
        log.warning("yt-dlp: %s", msg)


@dataclass
class Downloaded:
    path: str
    codec: str          # "opus", "mp4a.40.2", ...
    kbps: float | None  # bit rate of the downloaded stream
    bytes: int


def download(url: str, folder: str, on_progress: Callable[[int, int | None, float | None], None]) -> Downloaded:
    """Best audio stream -> folder/original.<ext>. on_progress(done bytes, total bytes or None, bytes per second or None)."""
    from yt_dlp import YoutubeDL

    from .audio import ffmpeg_exe

    def hook(d):
        if d.get("status") == "downloading":
            on_progress(int(d.get("downloaded_bytes") or 0), d.get("total_bytes") or d.get("total_bytes_estimate"),
                        d.get("speed"))

    opts = {
        # Highest-bit-rate audio-only stream; a muxed video+audio file only if no audio-only stream exists.
        "format": "bestaudio/best",
        "format_sort": ["abr", "asr"],
        "outtmpl": {"default": f"{folder}/original.%(ext)s"},
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "progress_hooks": [hook],
        "logger": _QuietLogger(),
        "ffmpeg_location": ffmpeg_exe(),
        "retries": 5,
        "fragment_retries": 5,
    }
    with YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=True)
        if info.get("_type") == "playlist" and info.get("entries"):
            info = next(e for e in info["entries"] if e)
        dl = (info.get("requested_downloads") or [info])[0]
        path = dl.get("filepath") or dl.get("_filename") or ydl.prepare_filename(info)
    import os

    return Downloaded(path, info.get("acodec") or "", info.get("abr"), os.path.getsize(path))
