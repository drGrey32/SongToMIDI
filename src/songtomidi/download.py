"""Downloading with yt-dlp: the best audio stream there is, with byte-by-byte progress for the screen.

Sound quality: YouTube gives Opus at about 130 to 160 kbps (format 251) or AAC at 128 kbps (format 140) to everyone,
and 256 kbps to YouTube Music Premium accounts. yt-dlp needs a JavaScript program (Deno, installed with SongToMIDI)
to read the full list of formats and to download at full speed; without it YouTube can give fewer formats and slow
downloads. A cookies.txt file in the settings folder (exported from a browser that is signed in to YouTube Music
Premium) gives the 256 kbps formats and helps when YouTube asks to sign in. For the best sound, open your own file
(FLAC or WAV from a CD or a purchase).

Safety: yt-dlp gets a private copy of cookies.txt for each run (yt-dlp writes the file back when it ends, and runs at
the same time must not damage the user's file), the copy is deleted after the run, and only this user can read it.
A download stops at MAX_BYTES (an endless radio stream must not fill the disk), a live stream is refused, a playlist
gives only its first song, and local files (file://) are never read.
"""
from __future__ import annotations

import glob
import logging
import os
import shutil
import stat
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass
from collections.abc import Callable

log = logging.getLogger("songtomidi")

# Original language first (no dubbed track), then YouTube's own quality mark (it puts the compressed "DRC" copy and
# the low formats lower), then the bit rate. YouTube gives AAC and Opus the same mark, and Opus sounds better at the same bit rate: it comes first,
# but not before 256 kbps AAC (YouTube Premium) and not when it has less than 90 kbps (SoundCloud: 64).
FORMAT = ("bestaudio[format_id!*=drc][abr>=200]/bestaudio[format_id!*=drc][acodec=opus][abr>=90]/bestaudio[format_id!*=drc]/bestaudio/best")
FORMAT_SORT = ["lang", "quality", "abr", "asr"]
MAX_BYTES = 1_500_000_000     # 2 hours of WAV is about 1.3 GB; a compressed stream is less than 300 MB


class Incomplete(Exception):
    """A part of the song is missing in the file."""


class TooLarge(Exception):
    """The download is larger than MAX_BYTES (an endless stream, or not a song)."""


class QuietLogger:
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
    seconds: float | None = None    # how long the recording is, as its website says


def cookies_file() -> str | None:
    """settings folder/cookies.txt, when the user put one there (for experts; see docs/EXPERTS.md)."""
    try:
        from .settings import config_dir

        path = config_dir() / "cookies.txt"
        if not path.is_file() or path.stat().st_size == 0:
            return None
        if os.name != "nt" and path.stat().st_mode & (stat.S_IRWXG | stat.S_IRWXO):
            os.chmod(path, 0o600)           # a signed-in session: only this user can read it
        return str(path)
    except Exception:  # noqa: BLE001
        return None


@contextmanager
def private_cookies(folder: str | None = None):
    """The path of a copy of cookies.txt for one yt-dlp run (None without cookies.txt). The copy is deleted after it."""
    src = cookies_file()
    if not src:
        yield None
        return
    fd, path = tempfile.mkstemp(prefix="cookies-", suffix=".txt", dir=folder)      # 0600
    try:
        with os.fdopen(fd, "wb") as f, open(src, "rb") as g:
            shutil.copyfileobj(g, f)
        yield path
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


def refuse_live(info, *, incomplete=False):  # noqa: ARG001  (yt-dlp gives it)
    """yt-dlp match_filter: no live streams (they never end)."""
    if info.get("is_live") or info.get("live_status") in ("is_live", "is_upcoming"):
        return "SongToMIDI cannot use a live stream. Choose a recorded song."
    return None


def safe_options() -> dict:
    """The yt-dlp options that every run of SongToMIDI uses."""
    return {"enable_file_urls": False, "noplaylist": True, "playlist_items": "1", "match_filter": refuse_live,
            "max_filesize": MAX_BYTES, "js_runtimes": js_runtimes()}


def js_runtimes() -> dict:
    """Deno (installed with SongToMIDI), and Node.js when the computer has it: yt-dlp uses the first one it finds."""
    runtimes: dict = {"deno": {}}
    if shutil.which("node"):
        runtimes["node"] = {}
    return runtimes


def options(folder: str, name: str, hook, cookies: str | None = None) -> dict:
    opts = {
        **safe_options(),
        "format": FORMAT,
        "format_sort": FORMAT_SORT,
        # "%" in a folder name is not a yt-dlp field
        "outtmpl": {"default": f"{folder.replace('%', '%%')}/{name.replace('%', '%%')}.%(ext)s"},
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "progress_hooks": [hook],
        "logger": QuietLogger(),
        "skip_unavailable_fragments": False,    # a song with a hole in it is no song: another copy is better
        "retry_sleep_functions": dict.fromkeys(("http", "fragment", "extractor"), lambda n: min(8, 2 ** n)),      # s: a short break of the connection
        "retries": 5,
        "fragment_retries": 5,
        "extractor_retries": 2,
        "socket_timeout": 20,
        "http_chunk_size": 10 * 1024 * 1024,    # YouTube slows down one long request; 10 MB parts keep full speed
    }
    if cookies:
        opts["cookiefile"] = cookies
    return opts


def _one(info: dict) -> dict:
    """The song: a link to a list of songs gives its first one."""
    return next(e for e in info["entries"] if e) if info.get("_type") == "playlist" and info.get("entries") else info


def look_up(url: str, more: dict) -> dict:
    """What the website says about this sound, with no download: for `download(known=)`."""
    from yt_dlp import YoutubeDL

    with private_cookies() as cookies, YoutubeDL({**options("", "", lambda _: None, cookies), **more}) as ydl:
        info = _one(ydl.extract_info(url, download=False))
    why = refuse_live(info)
    if why:
        raise ValueError(why)
    return info


def download(url: str, folder: str, on_progress: Callable[[int, int | None, float | None], None],
             name: str = "original", more: dict | None = None, known: dict | None = None) -> Downloaded:
    """Best audio stream -> folder/<name>.<ext>. on_progress(done bytes, total bytes or None, bytes per second or None). more: other options of
    yt-dlp. known: the answer of look_up, so that the website is not asked again."""
    from yt_dlp import YoutubeDL

    from .audio import ffmpeg_exe

    def hook(d):
        if d.get("status") == "downloading":
            done = int(d.get("downloaded_bytes") or 0)
            if done > MAX_BYTES:        # also when the size is not known before (a stream with no end)
                raise TooLarge("The download is larger than 1.5 GB. That is not one song.")
            on_progress(done, d.get("total_bytes") or d.get("total_bytes_estimate"), d.get("speed"))

    try:
        with private_cookies(folder) as cookies, YoutubeDL({**options(folder, name, hook, cookies), "ffmpeg_location": ffmpeg_exe(),
                                                            **(more or {})}) as ydl:
            info = _one(ydl.process_ie_result(known, download=True) if known else ydl.extract_info(url, download=True))
            dl = (info.get("requested_downloads") or [info])[0]
            path = dl.get("filepath") or dl.get("_filename") or ydl.prepare_filename(info)
        if not os.path.isfile(path):              # yt-dlp skipped it: a live stream, or larger than MAX_BYTES
            why = refuse_live(info)
            if why:
                raise ValueError(why)
            if max(info.get("filesize") or 0, info.get("filesize_approx") or 0, dl.get("filesize") or 0,
                   dl.get("filesize_approx") or 0) > MAX_BYTES:
                raise TooLarge("The download is larger than 1.5 GB. That is not one song.")
            raise FileNotFoundError("yt-dlp saved no file")
    except BaseException:
        remove_parts(folder, name)        # a part file of this copy must not mix into the next copy
        raise
    return Downloaded(path, info.get("acodec") or "", info.get("abr"), os.path.getsize(path), info.get("duration"))


def remove_parts(folder: str, name: str):
    for p in glob.glob(os.path.join(glob.escape(folder), glob.escape(name) + ".*")):
        try:
            os.remove(p)
        except OSError:
            pass


def problem(e: BaseException) -> str:
    """What went wrong, in one word: network, blocked, age, region, gone, disk, large, live, part or other."""
    from .search import is_network_error

    text = str(e).lower()
    if isinstance(e, Incomplete):
        return "part"
    if isinstance(e, TooLarge) or "larger than 1.5 gb" in text or "larger than max-filesize" in text:
        return "large"
    if "live stream" in text or "live event" in text:
        return "live"
    if "no space left" in text or "errno 28" in text or "disk full" in text:
        return "disk"
    if "confirm your age" in text or "age-restricted" in text or "age restricted" in text or "inappropriate" in text:
        return "age"
    if "not a bot" in text or "sign in to confirm you" in text or "http error 429" in text:
        return "blocked"
    if "available in your country" in text or "geo restrict" in text or "geo-restrict" in text \
            or "blocked it in your country" in text:
        return "region"
    if any(k in text for k in ("video unavailable", "private video", "has been removed", "no longer available",
                               "does not exist", "http error 404", "this track is not available",
                               "requested format is not available", "drm protected")):
        return "gone"
    if is_network_error(e):
        return "network"
    return "other"


# What the window says when no copy of the song could be downloaded: (message, what to do).
PROBLEMS = {
    "network": ("The internet connection stopped during the download.",
                "Check the internet connection, then try again."),
    "disk": ("The disk is full.", "Delete files that you do not need (or empty the Recycle Bin), then try again."),
    "blocked": ("YouTube did not let SongToMIDI download this song, and SongToMIDI found no other copy.",
                "This can happen on a VPN or on a shared network. Wait a few minutes, then try again. "
                "You can also open an audio file of the song."),
    "age": ("YouTube lets only signed-in adults play this recording, and SongToMIDI found no other copy.",
            "Choose another version of the song, or open an audio file of it."),
    "region": ("This recording is not available in your country, and SongToMIDI found no other copy.",
               "Choose another version of the song, or open an audio file of it."),
    "gone": ("This recording is not available any more, and SongToMIDI found no other copy.",
             "Choose another version of the song, or open an audio file of it."),
    "large": ("This recording is larger than 1.5 GB, so it is not one song, and SongToMIDI found no other copy.",
              "Choose another version of the song, or open an audio file of it."),
    "live": ("This is a live stream, and SongToMIDI found no other copy. SongToMIDI needs a recorded song.",
             "Choose another version of the song, or open an audio file of it."),
    "part": ("Only a part of this recording arrived, and SongToMIDI found no other copy.",
             "Try again in a few minutes, choose another version of the song, or open an audio file of it."),
    "other": ("The song could not be downloaded, and SongToMIDI found no other copy.",
              "Try again in a few minutes, choose another version of the song, or open an audio file of it."),
}
