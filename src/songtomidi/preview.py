"""Listening to a search result before the conversion, so that the user can pick the right recording.

yt-dlp finds the address of the audio stream (2 to 5 s for YouTube). The window does not open that address itself: the
window's own server asks for each part that the window's audio player wants (with the same "Range" header) and passes
the bytes on. So the page can only load sound from its own server (its content security policy), and YouTube gets the
headers that yt-dlp chose. AAC in M4A comes first, because every window engine plays it (WebView2, WebKit and Chrome);
the stream is the one that YouTube gives to everyone, at about 128 kbps.

A source with no single stream to pass on (SoundCloud gives HLS parts) is downloaded into the cache folder first, and
the window plays that file. These files are deleted when the window closes, and the next start deletes old ones.

Safety: a stream address must be https to a public internet host (each redirect too), and yt-dlp gets the same safe
options and a private copy of cookies.txt as a download (download.py).
"""
from __future__ import annotations

import logging
import os
import re
import shutil
import socket
import threading
import time
import uuid
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urljoin

from .netguard import MAX_REDIRECTS, check_url

log = logging.getLogger("songtomidi")

# A stream that can be passed on as it is (http or https, not HLS), M4A first: all window engines play AAC
PREVIEW_FORMAT = ("bestaudio[ext=m4a][protocol^=http]/bestaudio[acodec^=mp4a][protocol^=http]"
                  "/bestaudio[ext=mp3][protocol^=http]/bestaudio[protocol^=http]/best[protocol^=http]/bestaudio/best")
KEEP_S = 3 * 3600          # YouTube's stream addresses work for about 6 hours: find a new one after 3
CHUNK = 64 * 1024
MAX_KEEP = 50              # the most sources kept at one time (the oldest is forgotten first)
TYPES = {"m4a": "audio/mp4", "mp4": "audio/mp4", "aac": "audio/aac", "mp3": "audio/mpeg", "webm": "audio/webm",
         "weba": "audio/webm", "opus": "audio/ogg", "ogg": "audio/ogg", "oga": "audio/ogg", "wav": "audio/wav",
         "flac": "audio/flac"}


class PreviewError(Exception):
    pass


@dataclass
class Source:
    url: str = ""                  # the stream to pass on, or "" when the sound is in a file
    path: str = ""                 # the downloaded file
    headers: dict = field(default_factory=dict)
    ctype: str = "audio/mp4"
    made: float = field(default_factory=time.monotonic)


def content_type(ext: str) -> str:
    return TYPES.get((ext or "").lower().lstrip("."), "application/octet-stream")


def _extract(url: str, folder: Path, pid: str) -> Source:
    """yt-dlp: the stream address and its headers, or (for HLS and similar) a downloaded file."""
    from yt_dlp import YoutubeDL

    from .download import QuietLogger, private_cookies, refuse_live, safe_options

    opts = {**safe_options(), "format": PREVIEW_FORMAT, "format_sort": ["lang", "quality"], "quiet": True,
            "no_warnings": True, "noprogress": True, "logger": QuietLogger(), "socket_timeout": 15,
            "extractor_retries": 1}
    with private_cookies() as cookies:
        if cookies:
            opts["cookiefile"] = cookies
        with YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=False)
    why = refuse_live(info)
    if why:
        raise PreviewError(why)
    if info.get("_type") == "playlist" and info.get("entries"):
        info = next(e for e in info["entries"] if e)
    fmt = (info.get("requested_formats") or [info])[0]
    if str(fmt.get("protocol") or "").startswith("http") and str(fmt.get("url") or "").startswith("https://"):
        return Source(url=fmt["url"], headers=dict(fmt.get("http_headers") or {}), ctype=content_type(fmt.get("ext")))
    # No single stream: download the whole recording (a few MB)
    from .download import download

    folder.mkdir(parents=True, exist_ok=True)
    got = download(url, str(folder), lambda *_: None, name=pid)
    return Source(path=got.path, ctype=content_type(os.path.splitext(got.path)[1]))


def parse_range(header: str, size: int) -> tuple[int, int] | None:
    """ "bytes=100-" -> (100, size - 1). None for no range, a range in another form, or one past the end."""
    m = re.fullmatch(r"\s*bytes=(\d*)-(\d*)\s*", header or "")
    if not m or (not m.group(1) and not m.group(2)):
        return None
    if m.group(1):
        start = int(m.group(1))
        end = min(int(m.group(2)), size - 1) if m.group(2) else size - 1
    else:                                       # "bytes=-500": the last 500 bytes
        start, end = max(0, size - int(m.group(2))), size - 1
    if start >= size or start > end:
        return None
    return start, end


class Previewer:
    """The sources that the window can play, by a short id. Thread-safe.

    extract: a function(url, folder, id) -> Source (the tests give their own). session: a requests-like session."""

    def __init__(self, folder: Path, extract=None, session=None, resolve=None):
        self.folder = Path(folder)
        self._resolve = resolve or socket.getaddrinfo
        self._extract = extract or _extract
        self._session = session
        self._lock = threading.Lock()
        self._sources: dict[str, Source] = {}
        self._ids: dict[str, str] = {}          # song address -> id
        self._jobs: dict[str, Future] = {}
        self._pool = ThreadPoolExecutor(max_workers=3, thread_name_prefix="preview")

    def prepare(self, url: str, timeout: float = 60) -> str:
        """The id of a playable source for this song (found again when it is older than KEEP_S)."""
        if not url or not url.startswith("https://"):
            raise PreviewError("no address")
        with self._lock:
            pid = self._ids.get(url)
            src = self._sources.get(pid or "")
            if src is not None and (src.path or time.monotonic() - src.made < KEEP_S):
                return pid
            job = self._jobs.get(url)
            if job is None:
                job = self._jobs[url] = self._pool.submit(self._make, url)
        try:
            return job.result(timeout=timeout)
        finally:
            with self._lock:
                if job.done() and self._jobs.get(url) is job:
                    self._jobs.pop(url, None)

    def _make(self, url: str) -> str:
        pid = uuid.uuid4().hex[:12]
        src = self._extract(url, self.folder, pid)
        with self._lock:
            old = self._ids.get(url)
            if old:
                self._forget(old)
            self._sources[pid] = src
            self._ids[url] = pid
            while len(self._sources) > MAX_KEEP:
                self._forget(next(iter(self._sources)))
        return pid

    def _forget(self, pid: str):
        src = self._sources.pop(pid, None)
        for u, i in list(self._ids.items()):
            if i == pid:
                self._ids.pop(u, None)
        if src is not None and src.path:
            try:
                os.remove(src.path)
            except OSError:
                pass

    def source(self, pid: str) -> Source:
        with self._lock:
            src = self._sources.get(pid or "")
        if src is None:
            raise PreviewError("unknown preview")
        return src

    def open(self, pid: str, range_header: str = ""):
        """(status, headers, chunks, close) for one request of the window's audio player."""
        src = self.source(pid)
        if src.path:
            return self._open_file(src, range_header)
        session = self._get_session()
        headers = dict(src.headers)
        if range_header:
            headers["Range"] = range_header
        url = src.url
        for _ in range(MAX_REDIRECTS + 1):        # each address must be a public host (not the local network)
            check_url(url, self._resolve)
            r = session.get(url, headers=headers, stream=True, timeout=(5, 20), allow_redirects=False)
            if not (r.is_redirect and r.headers.get("Location")):
                break
            r.close()
            url = urljoin(url, r.headers["Location"])
            if not url.startswith("https://"):
                raise PreviewError("the stream moved to an address without https")
        else:
            raise PreviewError("too many redirects")
        if r.status_code not in (200, 206):
            r.close()
            if r.status_code in (403, 410):       # the address expired: the next prepare() finds a new one
                src.made = -KEEP_S
            raise PreviewError(f"the stream answered {r.status_code}")
        out = {"Content-Type": src.ctype, "Accept-Ranges": "bytes"}
        for k in ("Content-Length", "Content-Range"):
            if r.headers.get(k):
                out[k] = r.headers[k]
        return r.status_code, out, r.iter_content(CHUNK), r.close

    @staticmethod
    def _open_file(src: Source, range_header: str):
        size = os.path.getsize(src.path)
        rng = parse_range(range_header, size) if range_header else None
        start, end = rng or (0, size - 1)
        f = open(src.path, "rb")  # noqa: SIM115  (closed by the caller)
        f.seek(start)

        def chunks():
            left = end - start + 1
            while left > 0:
                b = f.read(min(CHUNK, left))
                if not b:
                    break
                left -= len(b)
                yield b

        headers = {"Content-Type": src.ctype, "Accept-Ranges": "bytes", "Content-Length": str(end - start + 1)}
        if rng:
            headers["Content-Range"] = f"bytes {start}-{end}/{size}"
        return (206 if rng else 200), headers, chunks(), f.close

    def _get_session(self):
        with self._lock:
            if self._session is None:
                import requests

                self._session = requests.Session()
            return self._session

    def clear(self):
        """Forget all sources and delete the downloaded files (when the window closes)."""
        with self._lock:
            for pid in list(self._sources):
                self._forget(pid)
        shutil.rmtree(self.folder, ignore_errors=True)
