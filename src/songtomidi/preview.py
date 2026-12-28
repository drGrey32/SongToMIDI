"""Listening to a search result before the conversion, so that the user can pick the right recording.

The sound comes with the same download as a conversion (download.py), in a file of the cache folder, and the window's own server gives it to the
window's audio player part by part (HTTP Range). So the page loads sound only from its own server (its content security policy), and **Listen** works
when **Convert song** works: the same yt-dlp, the same tries, and the same other copies when the chosen recording does not download.

Up to 0.46, the window's player got the address of YouTube's stream. A player asks for the whole sound at once ("bytes=0-"), and YouTube then answers
403: it gives parts of a limited size only. yt-dlp knows the rules of each website, and it changes with them.

AAC in M4A comes first, because every window engine plays it (WebView2, WebKit and Chrome). A song has about 4 MB. The files are deleted when the
window closes, and the next start deletes old ones.
"""
from __future__ import annotations

import logging
import os
import re
import shutil
import threading
import uuid
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path

from .download import FORMAT, download, problem
from .search import Song, other_copies

log = logging.getLogger("songtomidi")

FORM = "bestaudio[format_id!*=drc][ext=m4a]/bestaudio[acodec^=mp4a]/bestaudio[ext=mp3]/" + FORMAT
WAIT_S = 90                # the most time for one song. The download goes on, so the next click finds it
CHUNK = 64 * 1024
MAX_KEEP = 20              # the most songs kept at one time (the oldest is forgotten first): about 80 MB
TYPES = {"m4a": "audio/mp4", "mp4": "audio/mp4", "aac": "audio/aac", "mp3": "audio/mpeg", "webm": "audio/webm",
         "weba": "audio/webm", "opus": "audio/ogg", "ogg": "audio/ogg", "oga": "audio/ogg", "wav": "audio/wav",
         "flac": "audio/flac"}


class PreviewError(Exception):
    pass


def _fetch(song: Song, folder: Path, name: str, go_on) -> str:
    """-> the file with the sound: the chosen recording, or the same song from another place, as a conversion finds it. go_on: called during the
    download; it raises PreviewError when nobody wants the sound any more."""
    first = None

    def copies():
        yield song
        if problem(first) in ("part", "other"):              # a new answer of the website has new addresses for the sound
            yield song
        yield from other_copies(song)

    folder.mkdir(parents=True, exist_ok=True)
    for copy in copies():
        try:
            return download(copy.url, str(folder), go_on, name=name, form=FORM).path
        except PreviewError:
            raise
        except Exception as e:  # noqa: BLE001
            log.info("no sound from %s: %s", copy.url, e)
            first = first or e
            if problem(e) in ("network", "disk"):
                break
    raise first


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
    """The songs that the window can play, by a short id. Thread-safe.

    fetch: a function(song, folder, name, go_on) -> path (the tests give their own)."""

    def __init__(self, folder: Path, fetch=_fetch):
        self.folder = Path(folder)
        self._fetch = fetch
        self._lock = threading.Lock()
        self._files: dict[str, str] = {}        # id -> file
        self._ids: dict[str, str] = {}          # song address -> id
        self._jobs: dict[str, Future] = {}
        self._pool = ThreadPoolExecutor(max_workers=3, thread_name_prefix="preview")
        self._closed = False

    def prepare(self, song: Song) -> str:
        """The id of the sound of this song (downloaded again when its file is gone)."""
        url = song.url
        if not url or not url.startswith("https://"):
            raise PreviewError("no address")
        with self._lock:
            pid = self._ids.get(url, "")
            if os.path.isfile(self._files.get(pid, "")):
                return pid
            job = self._jobs.get(url)
            if job is None or job.done():
                job = self._jobs[url] = self._pool.submit(self._make, song)
        try:
            return job.result(timeout=WAIT_S)
        finally:
            with self._lock:
                if job.done() and self._jobs.get(url) is job:
                    self._jobs.pop(url, None)

    def _go_on(self, *_):
        if self._closed:
            raise PreviewError("the window closed")

    def _make(self, song: Song) -> str:
        pid = uuid.uuid4().hex[:12]
        path = self._fetch(song, self.folder, pid, self._go_on)
        with self._lock:
            self._forget(self._ids.get(song.url, ""))
            self._files[pid] = path
            self._ids[song.url] = pid
            while len(self._files) > MAX_KEEP:
                self._forget(next(iter(self._files)))
        return pid

    def _forget(self, pid: str):
        path = self._files.pop(pid, "")
        for u, i in list(self._ids.items()):
            if i == pid:
                self._ids.pop(u, None)
        if path:
            try:
                os.remove(path)
            except OSError:
                pass

    def open(self, pid: str, range_header: str = ""):
        """(status, headers, chunks, close) for one request of the window's audio player."""
        with self._lock:
            path = self._files.get(pid, "")
        if not os.path.isfile(path):
            raise PreviewError("unknown preview")
        size = os.path.getsize(path)
        rng = parse_range(range_header, size)
        start, end = rng or (0, size - 1)
        f = open(path, "rb")  # noqa: SIM115  (closed by the caller)
        f.seek(start)

        def chunks():
            left = end - start + 1
            while left > 0:
                b = f.read(min(CHUNK, left))
                if not b:
                    break
                left -= len(b)
                yield b

        headers = {"Content-Type": TYPES.get(os.path.splitext(path)[1].lower().lstrip("."), "application/octet-stream"), "Accept-Ranges": "bytes",
                   "Content-Length": str(end - start + 1)}
        if rng:
            headers["Content-Range"] = f"bytes {start}-{end}/{size}"
        return (206 if rng else 200), headers, chunks(), f.close

    def clear(self):
        """Forget all songs, delete their files and stop the downloads (when the window closes)."""
        self._closed = True
        with self._lock:
            for pid in list(self._files):
                self._forget(pid)
        shutil.rmtree(self.folder, ignore_errors=True)
