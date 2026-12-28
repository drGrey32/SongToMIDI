"""Listening to a search result before the conversion, so that the user can pick the right recording.

yt-dlp downloads the sound into a file of the cache folder, and the window's own server gives this file to the window's audio player while it still
grows (HTTP Range). So the page loads sound only from its own server (its content security policy), and the song starts with its first bytes. It
starts at once, because three things are quicker than in a conversion (owner, 2026-12-28: "the loading time ... way too slow"):

- The question comes first: `look` asks the website about the songs that the user looks at, before the click. No sound is downloaded for that.
- yt-dlp asks YouTube as it does on a computer without a JavaScript program (`_quick`): one page and one answer. The complete way asks more services
  and calculates with Deno, for the best quality. When the quick way does not work, the complete way follows, and then the other copies of the song,
  as in a conversion.
- Nothing waits for the end of the download, and nothing repairs the file after it.

Never give the player the address of YouTube's stream (up to 0.46.0): a player asks for the whole sound at once ("bytes=0-"), and YouTube then answers
403. yt-dlp asks for parts, and it knows the rules of each website.

AAC in M4A comes first, because every window engine plays it (WebView2, WebKit and Chrome). A song has about 4 MB. The files are deleted when the
window closes, and the next start deletes old ones.
"""
from __future__ import annotations

import logging
import os
import re
import shutil
import threading
import time
import uuid
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

from .audio import in_one_piece
from .download import FORMAT, cookies_file, download, look_up, problem
from .search import Song, other_copies

log = logging.getLogger("songtomidi")

# "nopart" and "fixup": the file has its name from the start, and nothing changes it at the end. Pieces of 64 KB: the player gets each one at once
HOW = {"format": "bestaudio[format_id!*=drc][ext=m4a]/bestaudio[acodec^=mp4a]/bestaudio[ext=mp3]/" + FORMAT, "nopart": True, "fixup": "never",
       "buffersize": 64 * 1024, "noresizebuffer": True}
KEEP_S = 3 * 3600          # the addresses of YouTube work for about 6 hours: ask again after 3
WAIT_S = 90                # the most time for the start of a song. The download goes on, so the next click finds it
CHUNK = 64 * 1024
MAX_KEEP = 20              # the most songs kept at one time (the oldest is forgotten first): about 80 MB
TYPES = {"m4a": "audio/mp4", "mp4": "audio/mp4", "aac": "audio/aac", "mp3": "audio/mpeg", "webm": "audio/webm",
         "weba": "audio/webm", "opus": "audio/ogg", "ogg": "audio/ogg", "oga": "audio/ogg", "wav": "audio/wav",
         "flac": "audio/flac"}


class PreviewError(Exception):
    pass


@dataclass
class Sound:
    """The sound of a song: a file that can still grow."""
    name: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    path: str = ""
    size: int = 0                  # of the complete file
    ready: threading.Event = field(default_factory=threading.Event)       # the player can start (or `error`)
    done: threading.Event = field(default_factory=threading.Event)        # nothing comes after this
    error: Exception | None = None


def _quick() -> dict:
    """The options for the quick way to ask YouTube: the services that yt-dlp uses on a computer without a JavaScript program. {}: there is none, or
    the user is signed in (these services do not know the user)."""
    from yt_dlp.extractor.youtube import YoutubeIE

    clients = getattr(YoutubeIE, "_DEFAULT_JSLESS_CLIENTS", ())
    return {**HOW, "extractor_args": {"youtube": {"player_client": list(clients)}}, "js_runtimes": {}} if clients and not cookies_file() else {}


def ask(url: str) -> dict:
    """What the website says about the sound: the quick way, or else the complete way."""
    quick = _quick() if "youtube.com/" in url else {}
    if quick:
        try:
            return look_up(url, quick)
        except Exception as e:
            log.info("no quick answer about %s: %s", url, e)
            if problem(e) == "network":
                raise
    return look_up(url, HOW)


def _fetch(song: Song, known: Future, folder: Path, sound: Sound, go_on):
    """Download the sound: the chosen recording, or the same song from another place, as a conversion finds it. go_on: called during the download; it
    raises PreviewError when nobody wants the sound any more."""
    first = None

    def addresses():
        yield song.url                                       # as `known` has it
        yield song.url                                       # a new answer of the website, the complete way
        yield from (copy.url for copy in other_copies(song))

    def progress(_done, total, _speed):
        go_on()
        if total and info.get("protocol") in ("http", "https"):     # else the size is not known before the end (SoundCloud gives many pieces)
            sound.size = total
            sound.ready.set()

    folder.mkdir(parents=True, exist_ok=True)
    for n, url in enumerate(addresses()):
        try:
            info = look_up(url, HOW) if n else known.result()
            sound.path = str(folder / f"{sound.name}.{info['ext']}")
            sound.path = download(url, str(folder), progress, sound.name, HOW, info).path
            sound.size = os.path.getsize(sound.path)
            return
        except PreviewError:
            raise
        except Exception as e:  # noqa: BLE001
            log.info("no sound from %s: %s", url, e)
            first = first or e
            if sound.ready.is_set() or problem(e) in ("network", "disk"):        # ready: the player has the start of this file already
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
    """The songs that the window can play. Thread-safe. fetch: as _fetch, and ask: as ask (the tests give their own)."""

    def __init__(self, folder: Path, fetch=_fetch, ask=ask):
        self.folder = Path(folder)
        self._fetch, self._ask = fetch, ask
        self._lock = threading.Lock()
        self._answers: dict[str, tuple[float, Future]] = {}      # song address -> when, and what the website says
        self._sounds: dict[str, Sound] = {}                      # song address -> its sound
        self._pool = ThreadPoolExecutor(max_workers=6, thread_name_prefix="preview")
        self._closed = False

    def look(self, song: Song) -> Future:
        """Ask the website about this song, one time in KEEP_S."""
        with self._lock:
            when, answer = self._answers.get(song.url, (0.0, None))
            if answer is None or time.monotonic() - when > KEEP_S or (answer.done() and answer.exception()):
                answer = self._pool.submit(self._ask, song.url)
                self._answers[song.url] = time.monotonic(), answer
            return answer

    def prepare(self, song: Song, whole: bool = False) -> str:
        """The name of the sound of this song, as soon as it can start. whole: the complete song in one piece, for a web view that cannot play a file
        that still grows."""
        if not song.url or not song.url.startswith("https://"):
            raise PreviewError("no address")
        with self._lock:
            sound = self._sounds.get(song.url)
            new = sound is None or sound.error is not None or (sound.done.is_set() and not os.path.isfile(sound.path))
            if new:
                self._forget(song.url)
                sound = self._sounds[song.url] = Sound()
                while len(self._sounds) > MAX_KEEP:
                    self._forget(next(iter(self._sounds)))
        if new:
            threading.Thread(target=self._load, args=(song, sound), daemon=True, name="preview").start()
        if not (sound.done if whole else sound.ready).wait(WAIT_S):
            raise PreviewError("the sound needs too long")
        if sound.error is not None:
            raise sound.error
        if whole:
            piece = str(self.folder / f"{sound.name}-whole.m4a")
            in_one_piece(sound.path, piece)
            sound.path, sound.size = piece, os.path.getsize(piece)
        return sound.name

    def _go_on(self):
        if self._closed:
            raise PreviewError("the window closed")

    def _load(self, song: Song, sound: Sound):
        try:
            self._fetch(song, self.look(song), self.folder, sound, self._go_on)
        except Exception as e:  # noqa: BLE001
            sound.error = e
        sound.done.set()
        sound.ready.set()

    def _forget(self, url: str):
        sound = self._sounds.pop(url, None)
        if sound is not None:
            for path in self.folder.glob(sound.name + "*"):
                try:
                    path.unlink()
                except OSError:                    # the player has it open (Windows): it goes when the window closes
                    pass

    def open(self, name: str, range_header: str = ""):
        """(status, headers, chunks, close) for one request of the window's audio player."""
        with self._lock:
            sound = next((s for s in self._sounds.values() if s.name == name), None)
        if sound is None or not sound.size or not os.path.isfile(sound.path):
            raise PreviewError("unknown preview")
        path, size = sound.path, sound.size
        rng = parse_range(range_header, size)
        start, end = rng or (0, size - 1)
        f = open(path, "rb")  # noqa: SIM115  (closed by the caller)
        f.seek(start)

        def chunks():
            left = end - start + 1
            while left > 0:
                complete = sound.done.is_set()               # asked before the file is read: the last bytes come before this mark
                b = f.read(min(CHUNK, left))
                left -= len(b)
                if b:
                    yield b
                elif complete:
                    raise PreviewError(f"the end of the sound is missing: {sound.error}")
                else:
                    sound.done.wait(0.02)

        headers = {"Content-Type": TYPES.get(os.path.splitext(path)[1].lower().lstrip("."), "application/octet-stream"), "Accept-Ranges": "bytes",
                   "Content-Length": str(end - start + 1)}
        if rng:
            headers["Content-Range"] = f"bytes {start}-{end}/{size}"
        return (206 if rng else 200), headers, chunks(), f.close

    def clear(self):
        """Forget all songs, delete their files and stop the downloads (when the window closes)."""
        self._closed = True
        with self._lock:
            for url in list(self._sounds):
                self._forget(url)
        self._pool.shutdown(wait=False, cancel_futures=True)
        shutil.rmtree(self.folder, ignore_errors=True)
