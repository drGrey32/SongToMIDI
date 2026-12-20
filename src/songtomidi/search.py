"""Finding the song: YouTube Music search (with suggestions while typing), pasted links, or an audio file on disk.

Which downloader is better? Song search comes from YouTube Music, so the exact recording is already known and yt-dlp
downloads it directly; that is always the better route here. spotDL's job is matching a Spotify track to a YouTube Music
recording and then downloading that with yt-dlp, so for a pasted Spotify link this module does the same match itself
(Spotify's page gives the title and artist, YouTube Music gives the recording) and yt-dlp does the download.
"""
from __future__ import annotations

import os
import re
import threading
import time
from dataclasses import dataclass
from functools import lru_cache

AUDIO_EXTS = (".mp3", ".wav", ".flac", ".m4a", ".ogg", ".opus", ".aac", ".aiff", ".aif", ".wma", ".webm", ".mp4")


@dataclass
class Song:
    title: str
    artist: str = ""
    album: str = ""
    seconds: float | None = None
    url: str | None = None        # something yt-dlp can download
    path: str | None = None       # an audio file already on this computer
    kind: str = "Song"            # "Song" or "Video" (YouTube Music result type)
    thumb: str = ""               # album art URL, for the window

    @property
    def label(self) -> str:
        return f"{self.title} — {self.artist}" if self.artist else self.title

    @property
    def length(self) -> str:
        return clock(self.seconds) if self.seconds else ""


def _thumb(thumbs) -> str:
    """The album art URL at 240 px (YouTube Music gives 60 and 120 px; its image server makes any size)."""
    if not thumbs:
        return ""
    url = (thumbs[-1] or {}).get("url", "") if isinstance(thumbs, list) else ""
    if not url.startswith("https://"):
        return ""
    return re.sub(r"=w\d+-h\d+", "=w240-h240", url)


def clock(seconds: float | None) -> str:
    if seconds is None:
        return ""
    s = int(round(seconds))
    return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}"


def _parse_duration(text: str | None) -> float | None:
    if not text:
        return None
    try:
        parts = [int(p) for p in text.split(":")]
    except ValueError:
        return None
    total = 0
    for p in parts:
        total = total * 60 + p
    return float(total)


class Searcher:
    """YouTube Music song search. Thread-safe; results are cached so typing back and forth costs nothing."""

    def __init__(self):
        self._yt = None
        self._lock = threading.Lock()

    def _client(self):
        with self._lock:
            if self._yt is None:
                from ytmusicapi import YTMusic

                self._yt = YTMusic()
            return self._yt

    def search(self, query: str, limit: int = 8) -> list[Song]:
        return list(self._search(query.strip().lower(), limit))

    @lru_cache(maxsize=256)
    def _search(self, query: str, limit: int) -> tuple[Song, ...]:
        if not query:
            return ()
        results = self._client().search(query, filter="songs", limit=limit)
        songs = []
        for r in results:
            vid = r.get("videoId")
            if not vid:
                continue
            artists = ", ".join(a.get("name", "") for a in (r.get("artists") or []) if a.get("name"))
            album = (r.get("album") or {}).get("name", "") if isinstance(r.get("album"), dict) else ""
            secs = r.get("duration_seconds") or _parse_duration(r.get("duration"))
            songs.append(Song(r.get("title") or "Unknown title", artists, album, secs,
                              f"https://music.youtube.com/watch?v={vid}", thumb=_thumb(r.get("thumbnails"))))
        return tuple(songs[:limit])


# ---- what did the user type? -------------------------------------------------------------------------------------

def clean_input(text: str) -> str:
    """Drag-and-drop puts quotes (or a leading '& ' in PowerShell) around paths; take them off."""
    t = text.strip()
    if t.startswith("& "):
        t = t[2:].strip()
    if len(t) >= 2 and t[0] == t[-1] and t[0] in "'\"":
        t = t[1:-1]
    return t


def looks_like_file(text: str) -> bool:
    t = clean_input(text)
    return t.lower().endswith(AUDIO_EXTS) and os.path.isfile(os.path.expanduser(t))


def looks_like_missing_file(text: str) -> bool:
    """A path to an audio file that isn't there (so it isn't sent to the song search either)."""
    t = clean_input(text)
    return t.lower().endswith(AUDIO_EXTS) and ("/" in t or "\\" in t) and not os.path.isfile(os.path.expanduser(t))


def looks_like_url(text: str) -> bool:
    return bool(re.match(r"^https?://", text.strip(), re.I))


def song_from_file(text: str) -> Song:
    path = os.path.abspath(os.path.expanduser(clean_input(text)))
    title = os.path.splitext(os.path.basename(path))[0]
    artist = ""
    if " - " in title:
        artist, title = (p.strip() for p in title.split(" - ", 1))
    seconds = None
    try:
        import soundfile as sf

        seconds = sf.info(path).duration
    except Exception:  # noqa: BLE001
        pass
    return Song(title, artist, "", seconds, path=path)


def song_from_url(url: str, searcher: Searcher) -> Song:
    url = url.strip()
    if "open.spotify.com" in url or url.startswith("spotify:"):
        return _song_from_spotify(url, searcher)
    from yt_dlp import YoutubeDL

    # A playlist link: read only its first song (reading every song of a long playlist takes minutes).
    opts = {"quiet": True, "no_warnings": True, "noplaylist": True, "skip_download": True,
            "extract_flat": "in_playlist", "playlist_items": "1"}
    with YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=False)
        if info.get("_type") == "playlist":
            first = next((e for e in info.get("entries") or [] if e), None)
            if first is None:
                raise ValueError("The playlist has no songs.")
            info = ydl.extract_info(first.get("url") or first.get("webpage_url") or first["id"], download=False)
    artist = info.get("artist") or info.get("creator") or info.get("uploader") or ""
    artist = re.sub(r"\s*-\s*Topic$", "", artist)
    thumb = info.get("thumbnail") or ""
    return Song(info.get("track") or info.get("title") or "Unknown title", artist, info.get("album") or "",
                info.get("duration"), info.get("webpage_url") or url, thumb=thumb if thumb.startswith("https://") else "")


def _song_from_spotify(url: str, searcher: Searcher) -> Song:
    import requests

    m = re.search(r"track[/:]([A-Za-z0-9]+)", url)
    if not m:
        raise ValueError("That Spotify link isn't a single song. Paste a link to one track, or type the song's name.")
    page = requests.get(f"https://open.spotify.com/track/{m.group(1)}", timeout=15,
                        headers={"User-Agent": "Mozilla/5.0", "Accept-Language": "en"}).text

    def meta(prop):
        mm = re.search(rf'<meta[^>]+property="{prop}"[^>]+content="([^"]*)"', page)
        return _unescape(mm.group(1)) if mm else ""

    title = meta("og:title")
    desc = meta("og:description")          # "Artist · Album · Song · 2013"
    artist = desc.split("·")[0].strip() if "·" in desc else ""
    if not title:
        raise ValueError("Couldn't read that Spotify link. Type the song's name instead.")
    matches = searcher.search(f"{title} {artist}".strip(), limit=5)
    if not matches:
        raise ValueError(f"Couldn't find \"{title}\" on YouTube Music. Try typing the song's name.")
    want = title.lower()
    best = next((s for s in matches if s.title.lower() == want), matches[0])
    return best


def _unescape(s: str) -> str:
    import html

    return html.unescape(s)


# ---- suggestions while typing -------------------------------------------------------------------------------------

def make_completer(searcher: Searcher, chosen: dict[str, Song]):
    """A prompt_toolkit completer that asks YouTube Music after a short pause in typing.

    Each suggestion fills in "Title — Artist"; `chosen` maps that text back to the Song so the pick is exact."""
    from prompt_toolkit.completion import Completer, Completion, ThreadedCompleter
    from prompt_toolkit.formatted_text import HTML

    def esc(s: str) -> str:
        return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    class SongCompleter(Completer):
        latest = ""

        def get_completions(self, document, complete_event):
            text = document.text.strip()
            if len(text) < 3 or looks_like_url(text) or os.sep in text or "/" in text or text in chosen:
                return
            SongCompleter.latest = text
            time.sleep(0.35)                 # wait for a pause in typing before asking the internet
            if SongCompleter.latest != text:
                return
            try:
                songs = searcher.search(text)
            except Exception:  # noqa: BLE001  (no internet: no suggestions, typing still works)
                return
            for s in songs:
                chosen[s.label] = s
                meta = " · ".join(p for p in (s.album, s.length) if p)
                yield Completion(s.label, start_position=-len(document.text),
                                 display=HTML(f"<b>{esc(s.title)}</b>  <i>{esc(s.artist)}</i>"),
                                 display_meta=meta)

    return ThreadedCompleter(SongCompleter())
