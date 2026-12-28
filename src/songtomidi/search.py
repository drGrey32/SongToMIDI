"""Finding the song: a search over several sources, pasted links, or an audio file on disk.

While the user types, quick() shows the most-played songs for the letters from a list in the app (popular.py), with no
request, also for one letter. find() then asks YouTube Music what the unfinished words probably mean (_hint, about 0.1 s:
"yell" -> "yellow coldplay"), and searches the catalogue for the complete words: this adds the songs that the list does not
have. Both have the same order (_rank): the songs with all the words, the most-played one first. Two more lists
(the unfiltered one and "videos": live recordings, uploads that are not in the catalogue) follow only when no song
matches well, so "jerma rats song" finds a video that the songs list does not have.

When nothing matches well, the window asks for the wide search: all of YouTube and SoundCloud (1 to 4 s). When
YouTube Music does not answer at all, the search uses YouTube instead. When there is still nothing, YouTube Music's
spelling suggestions give the next step.

Which downloader is better? Song search comes from YouTube Music, so the exact recording is already known and yt-dlp
downloads it directly. A pasted Spotify, Apple Music or Deezer link gives the title, the artist and the length; the
search finds the same recording on YouTube Music (match() also checks the length), and yt-dlp downloads that.
"""
from __future__ import annotations

import difflib
import html
import importlib
import json
import logging
import math
import os
import re
import threading
import time
import unicodedata
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor, wait
from dataclasses import dataclass, field, replace

from .netguard import SongError, check_url, get_page

log = logging.getLogger("songtomidi")

AUDIO_EXTS = (".mp3", ".wav", ".flac", ".m4a", ".ogg", ".opus", ".aac", ".aiff", ".aif", ".wma", ".webm", ".mp4")
TIMEOUT = (5, 10)          # seconds to connect, seconds to wait for an answer (ytmusicapi's own default is 30)
LIMIT_WAIT = 12            # the most time that a search waits for its lists of songs


@dataclass
class Song:
    title: str
    artist: str = ""
    album: str = ""
    seconds: float | None = None
    url: str | None = None        # something yt-dlp can download
    path: str | None = None       # an audio file already on this computer
    kind: str = "Song"            # "Song" (an official recording), "Video" or "SoundCloud"
    thumb: str = ""               # album art URL, for the window
    source: str = ""              # "YouTube Music", "YouTube", "SoundCloud" or "" (a file, or an older record)
    official: bool = False        # an official recording or an official music video
    plays: int = 0                # how many times it was played, when the source says it

    @property
    def label(self) -> str:
        return f"{self.title} — {self.artist}" if self.artist else self.title

    @property
    def length(self) -> str:
        return clock(self.seconds) if self.seconds else ""

    @property
    def file_name(self) -> str:
        """ "Title - Artist.mid", with only the characters that each system allows."""
        from .audio import nice_name

        return nice_name(f"{self.title} - {self.artist}" if self.artist else self.title) + ".mid"


@dataclass
class Found:
    songs: list[Song]
    artist: str = ""                  # the words are this artist's name: their songs come first
    weak: bool = False                # no result matches the words well: the wide search can help
    wide: bool = False                # this result includes all of YouTube and SoundCloud
    pending: bool = False             # a slow source (SoundCloud) still searches: ask again in a second
    partial: bool = False             # a source did not answer: the next search for these words asks again
    suggestions: list[str] = field(default_factory=list)   # other spellings, when nothing matches
    sure: bool = False                # a result matches (almost) all the words


@dataclass
class Hint:
    """What YouTube Music's search field shows for the words typed so far."""
    songs: list[Song] = field(default_factory=list)        # the best-known songs, with no lengths
    texts: list[str] = field(default_factory=list)         # the words, completed: "yellow coldplay"
    artist: str = ""                                       # the words are (the start of) this artist's name

    def searches(self, q: str) -> list[str]:
        """What to look for in the catalogue: the artist, or the completed words (at most 3 searches). The words as
        they are only when their last word is complete: "piano m" finds songs that nobody means."""
        if self.artist:
            return [self.artist]
        typed = set(fold(q).split())
        whole = not self.texts or any(typed <= set(fold(t).split()) for t in self.texts)
        out = [q] if whole else []
        for t in self.texts:
            if len(out) < 3 and all(fold(t) != fold(x) for x in out):
                out.append(t)
        return out or [q]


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


# ---- matching words ------------------------------------------------------------------------------------------------

_STOP = {"the", "a", "an", "by", "and", "feat", "ft", "featuring", "official", "video", "audio", "lyrics", "lyric",
         "hd", "hq", "mp3", "song", "music", "with", "de", "la", "el", "le", "les", "y"}
# Versions that the user does not want unless the words ask for them: (words, how much lower they rank).
_UNWANTED = ((("karaoke", "カラオケ", "原曲歌手", "8d", "nightcore", "slowed", "sped", "reverb", "reaction", "tutorial", "lesson",
               "hour", "hours", "loop", "shorts", "ringtone"), 1.5),
             (("live", "cover", "remix", "instrumental", "acoustic", "demo", "edit", "mix", "mashup", "drumless", "extended"), 0.5),
             (("version",), 0.25))
POPULAR = 0.6              # rank: this much for each factor of 10 in the number of plays (more than most other things: owner, 2026-12-26)
PLAYS_UNKNOWN = 1e5        # a song whose source does not say how many times it was played ranks like this
KNOWN = 10_000_000         # a song with fewer plays is not shown beside one with 100 times more, unless it matches better
SHOWN = 10                 # songs in the list
MAX_OTHER_COPIES = 3       # after a failed download: how many other copies of the same song to try
_EXTRA_TITLE = re.compile(
    r"\s*[\(\[][^\)\]]*\b(remaster(ed)?|official|video|audio|lyrics?|hd|4k|visuali[sz]er|explicit|clean|mono|stereo)"
    r"\b[^\)\]]*[\)\]]|\s+-\s+(\d{4}\s+)?remaster(ed)?(\s+\d{4})?(\s+version)?\s*$", re.I)


def fold(text: str) -> str:
    """Lower case, no accents, "&" as "and", only letters and digits."""
    t = text or ""
    if not t.isascii():
        t = "".join(c for c in unicodedata.normalize("NFKD", t) if not unicodedata.combining(c))
    return " ".join(re.findall(r"\w+", t.lower().replace("&", " and ")))


def words(text: str) -> list[str]:
    all_words = fold(text).split()
    kept = [w for w in all_words if w not in _STOP]
    return kept or all_words


def match(query: list[str], text: str) -> float:
    """0 to 1: how well the words of the query are in text. Typing errors and the word still being typed count."""
    if not query:
        return 0.0
    have = words(text)
    joined = "".join(have)
    if not have:
        return 0.0
    total = 0.0
    for i, q in enumerate(query):
        best = 0.0
        last = i == len(query) - 1
        for w in have:
            if w == q:
                best = 1.0
                break
            if w.startswith(q) and (len(q) >= 3 or last):
                best = max(best, 0.9)           # still typing ("calif"), or a longer name ("jerma" in "jerma985")
            elif q.startswith(w) and len(w) >= 4:
                best = max(best, 0.7)
            elif len(q) >= 4 and abs(len(q) - len(w)) <= 3 and difflib.SequenceMatcher(None, q, w).ratio() >= 0.8:
                best = max(best, 0.8)           # a typing error ("metalica")
        if best < 0.95 and not q.isascii() and len(q) >= 2 and q in joined:
            best = 0.95                         # Japanese, Chinese, ...: no spaces between the words
        total += best
    return total / len(query)


def plain_title(title: str, artist: str = "") -> str:
    """The title without "(2009 Remaster)", "(Official Video)" and "Artist - " in front."""
    t = title or ""
    if not any(c in t for c in "([-"):
        return t
    t = _EXTRA_TITLE.sub("", _EXTRA_TITLE.sub("", t))
    if artist and " - " in t and fold(t).startswith(fold(artist) + " "):
        t = t.split(" - ", 1)[1]
    return t


def core_title(title: str, artist: str = "") -> str:
    """The same for finding repeats: only letters and digits."""
    return fold(plain_title(title, artist))


_ARTICLE = re.compile(r"^(the|a|an) ")
BEST_FIT = 3.0


def typed(text: str) -> str:
    """For strength(): folded, and "Don't" as "dont", because many people type it with no apostrophe."""
    return fold(re.sub(r"(?<=\w)['’`´](?=\w)", "", text))


def strength(q: str, title: str, artist: str) -> float:
    """How well a song fits the words that are typed so far, as a factor for its number of plays: 1 for a title or an artist that starts with
    them, 0 when they are not there. All three as typed() gives them; the last word can be unfinished. One or two letters mean a title: an artist with
    these letters has too many songs that nobody means."""
    every = f" {title} {artist} "
    if f" {q}" not in every:                     # each word is there, also in another order: "coldplay yellow", "hotel cal eag"
        each = q.split()
        return 0.0 if len(each) < 2 or any(f" {w}" not in every for w in each) else 1.0 if len(each) > 2 or len(each[-1]) > 2 else 0.1
    bare = _ARTICLE.sub("", title)
    if q in (title, bare):
        return BEST_FIT                         # the complete title
    if title.startswith(q) or bare.startswith(q):
        return 1.0
    if artist.startswith(q) or _ARTICLE.sub("", artist).startswith(q):
        return 1.0 if len(q) > 2 and q != "the" else 0.02
    if len(q) < 3:
        return 0.0
    inside = f" {q} " in f" {artist} " or (f" {q}" not in f" {title}" and f" {q}" not in f" {artist}")      # or over both
    return 1.0 if inside else 0.1


def _altered(song: Song, qw: list[str]) -> bool:
    """A karaoke, sped-up or slowed copy (and the like) that the words do not ask for."""
    title = set(fold(song.title).split())
    return any(w in title and w not in qw for w in _UNWANTED[0][0])


_GUEST = re.compile(r"\s*[\(\[](feat|ft|featuring|with|from)\b[^\)\]]*[\)\]]", re.I)


_EDIT = re.compile(r"\s+-\s+[^-]*\b(version|edit|mix|mono|stereo|remaster(ed)?)\b[^-]*$", re.I)       # Spotify: "Something - 2019 Mix"
_TAKES = frozenset({"live", "cover", "karaoke", "instrumental", "acoustic", "demo", "remix", "8d", "slowed", "sped", "nightcore", "reverb", "loop",
                    "hour", "hours", "mashup", "drumless", "extended"})


def _takes(title: str) -> frozenset[str]:
    """The words in a title that say that this is another recording of the song."""
    return _TAKES & set(fold(title).split())


def _same(song: Song) -> tuple[str, str]:
    """The same song from two lists has the same key (not one version of it from another: see core_title)."""
    return core_title(_GUEST.sub("", song.title), song.artist), fold(song.artist.split(",")[0])


def same_name(a: str, b: str) -> bool:
    a, b = fold(a), fold(b)
    if not a or not b:
        return False
    a2, b2 = re.sub(r"^the ", "", a), re.sub(r"^the ", "", b)
    return a2 == b2 or difflib.SequenceMatcher(None, a2, b2).ratio() >= 0.85


_PATH = re.compile(r"""^\s*["']?(~|/|\\|\.{1,2}[\\/]|[A-Za-z]:[\\/]|file:|%[A-Za-z]+%)|\\""")


def looks_like_path(text: str) -> bool:
    """A file or folder path (also one that is not complete yet): it has the user's name and folders in it, so it is
    never sent to a search on the internet. "AC/DC" is not a path."""
    return bool(_PATH.search(text or ""))


def clean_query(text: str) -> str:
    """What the user typed, ready for a search: no quotes, "song by artist" as "song artist", no "lyrics". A path
    gives "" (no search)."""
    if looks_like_path(text):
        return ""
    t = re.sub(r"[\"“”«»]", " ", text or "")
    t = re.sub(r"\s+by\s+", " ", t, flags=re.I)
    t = re.sub(r"\b(official\s+(music\s+)?video|lyrics?\s+video|with\s+lyrics|lyrics|mp3|full\s+song)\b", " ", t,
               flags=re.I)
    t = " ".join(t.split())
    return t or " ".join((text or "").split())


# ---- the search ----------------------------------------------------------------------------------------------------

_pool: ThreadPoolExecutor | None = None
_wide_pool: ThreadPoolExecutor | None = None
_pool_lock = threading.Lock()


def _executor() -> ThreadPoolExecutor:
    """The quick searches (YouTube Music)."""
    global _pool
    with _pool_lock:
        if _pool is None:
            _pool = ThreadPoolExecutor(max_workers=8, thread_name_prefix="search")
        return _pool


def _wide_executor() -> ThreadPoolExecutor:
    """The slow searches of all of YouTube and SoundCloud (yt-dlp): their own threads, so a quick search never waits
    behind them."""
    global _wide_pool
    with _pool_lock:
        if _wide_pool is None:
            _wide_pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="wide search")
        return _wide_pool


def is_network_error(e: BaseException) -> bool:
    """True when the computer cannot reach the internet (not when a service gives a wrong answer)."""
    try:
        import requests

        if isinstance(e, (requests.ConnectionError, requests.Timeout)):
            return True
    except ImportError:
        pass
    text = str(e).lower()
    return isinstance(e, (ConnectionError, TimeoutError)) or any(k in text for k in (
        "getaddrinfo", "name or service not known", "nodename nor servname", "failed to resolve",
        "temporary failure in name resolution", "network is unreachable", "no route to host", "timed out",
        "max retries exceeded", "connection aborted", "connection refused", "unable to connect"))


class Searcher:
    """The song search. Thread-safe. Results stay in a cache, so typing back and forth costs nothing.

    ytm: a YTMusic-like object (for the tests). wide: a function(prefix, query, count) -> yt-dlp search entries."""

    def __init__(self, ytm=None, wide=None):
        self._yt = ytm
        self._wide_fn = wide or _ydl_search
        self._lock = threading.Lock()
        self._cache: OrderedDict = OrderedDict()
        self._cache_lock = threading.Lock()
        self._waiting: dict = {}          # the quick searches that wait for a free thread, by words

    # -- the YouTube Music client
    def _client(self):
        with self._lock:
            if self._yt is None:
                import requests
                from functools import partial

                from ytmusicapi import YTMusic

                session = requests.Session()
                session.request = partial(session.request, timeout=TIMEOUT)  # type: ignore[method-assign]
                self._yt = YTMusic(requests_session=session)
            return self._yt

    def _ytm(self, method: str, *args, **kw):
        """One YouTube Music request, tried again once after a network problem."""
        try:
            return getattr(self._client(), method)(*args, **kw)
        except Exception as e:
            if not is_network_error(e):
                raise
        time.sleep(0.3)
        return getattr(self._client(), method)(*args, **kw)

    def warm(self):
        """At the start of the window: load the search parts and open the connection, so the first search and the first sound are fast."""
        self._popular("a")
        try:
            importlib.import_module("yt_dlp.extractor.youtube")
            self._ytm("get_search_suggestions", "a")
        except Exception as e:  # noqa: BLE001
            log.info("search warm-up: %s", e)

    # -- the cache
    def _cached(self, key, make):
        with self._cache_lock:
            if key in self._cache:
                self._cache.move_to_end(key)
                return self._cache[key]
        value = make()
        with self._cache_lock:
            self._cache[key] = value
            while len(self._cache) > 256:
                self._cache.popitem(last=False)
        return value

    @staticmethod
    def _copy(found: Found) -> Found:
        return replace(found, songs=list(found.songs), suggestions=list(found.suggestions))

    # -- the public calls
    def search(self, query: str, limit: int = SHOWN) -> list[Song]:
        """The best songs for the words (the terminal version uses this)."""
        found = self.find(query, limit)
        if not found.songs or found.weak:
            try:
                found = self.find_wide(query, limit)
            except Exception:  # noqa: BLE001
                pass
        return found.songs

    def find(self, query: str, limit: int = SHOWN, versions: bool = False, without: frozenset = frozenset()) -> Found:
        """The songs for the words. versions: also the other recordings of a song (with another length). without: links that are not wanted."""
        q = clean_query(query)
        if not q:
            return Found([])
        return self._whole(("find", fold(q) or q.lower(), limit, versions, without), lambda: self._find(q, limit, versions, without))

    def find_wide(self, query: str, limit: int = SHOWN, patience: float | None = None, versions: bool = False,
                  without: frozenset = frozenset()) -> Found:
        """The quick search plus all of YouTube and SoundCloud. patience: the most seconds to wait for SoundCloud after
        YouTube answered (None: wait for it); when it is not ready, the result has pending=True, and the same call a
        little later gives the complete result. versions, without: see find."""
        q = clean_query(query)
        if not q:
            return Found([], wide=True)
        return self._whole(("wide", fold(q) or q.lower(), limit, versions, without), lambda: self._find_wide(q, limit, patience, versions, without))

    def _whole(self, key, search) -> Found:
        """The result of search(), kept only when every source answered."""
        with self._cache_lock:
            found = self._cache.get(key)
        if found is None:
            found = search()
            if not found.pending and not found.partial:
                self._cached(key, lambda: found)
        return self._copy(found)

    def quick(self, query: str, limit: int = SHOWN) -> Found:
        """The most-played songs for the letters typed so far: from the list in the app, at once. When it has only a few (a
        song that is not so well known), also the ones that YouTube Music shows under its search field (about 0.1 s)."""
        q = clean_query(query)
        if not q:
            return Found([])
        cands, artist = self._popular(q), ""
        if len(cands) < limit / 2:
            try:
                hint = self._hint(q)
                cands, artist = cands + [(s, i) for i, s in enumerate(hint.songs)], hint.artist
            except Exception as e:  # noqa: BLE001  (the full search tells the user when there is a problem)
                log.info("no hint for the search: %s", e)
        found = self._rank(q, cands, limit, artist=artist, one_each=True)
        real = [s for s in found.songs if not _altered(s, words(q))]
        found.songs = real or found.songs
        found.weak = False                # the full search decides about the wide search
        return found

    def _popular(self, q: str) -> list[tuple[Song, int]]:
        """The songs of the list in the app for _rank. They come in their order already, so their place in it changes nothing."""
        from . import popular

        return [(song, 0) for song in popular.find(q, 2 * SHOWN)]

    def _lengths(self, songs: list[Song]) -> dict[str, float]:
        """{url: seconds} for songs from _hint, which has no lengths: one request for all of them, about 0.1 s."""
        out = {}
        try:
            raw = self._ytm("_send_request", "music/get_queue", {"videoIds": [s.url.rpartition("=")[2] for s in songs]})
            for d in raw.get("queueDatas") or []:
                item = d.get("content") or {}
                item = (item.get("playlistPanelVideoWrapperRenderer") or {}).get("primaryRenderer") or item
                item = item.get("playlistPanelVideoRenderer") or {}
                runs = (item.get("lengthText") or {}).get("runs") or [{}]
                secs = _parse_duration(runs[0].get("text"))
                if secs and item.get("videoId"):
                    out[f"https://music.youtube.com/watch?v={item['videoId']}"] = secs
        except Exception as e:  # noqa: BLE001  (a row without a length is no problem)
            log.info("no lengths: %s", e)
        return out

    def _hint(self, q: str) -> Hint:
        """What the words probably mean, from YouTube Music's search field (one request, kept)."""
        def ask():
            try:
                return _read_hint(self._ytm("_send_request", "music/get_search_suggestions", {"input": q}), q)
            except AttributeError:        # a YTMusic-like object without it (the tests)
                return Hint()
        return self._cached(("hint", fold(q) or q.lower()), ask)

    def suggestions(self, query: str) -> list[str]:
        """Other spellings from YouTube Music, for a search that found nothing."""
        q = clean_query(query)
        try:
            raw = self._ytm("get_search_suggestions", q) or []
        except Exception as e:  # noqa: BLE001
            log.info("no suggestions: %s", e)
            return []
        out = []
        for s in raw:
            text = s if isinstance(s, str) else (s or {}).get("text", "") if isinstance(s, dict) else ""
            text = " ".join(str(text).split())
            if text and fold(text) != fold(q) and text not in out:
                out.append(text)
        return out[:3]

    # -- the work
    def _drop_waiting(self, keep: str):
        """Cancel the searches of older words that did not start yet (the user typed on)."""
        with self._cache_lock:
            for q, futures in list(self._waiting.items()):
                if q != keep:
                    for f in futures:
                        f.cancel()
                    self._waiting.pop(q, None)

    def _find(self, q: str, limit: int, versions: bool, without: frozenset) -> Found:
        known = self._popular(q)
        if len(fold(q)) <= 2 and len(known) >= limit:         # one or two letters: the internet knows nothing better
            return self._rank(q, known, limit, one_each=True)
        try:
            hint = self._hint(q)
        except Exception as e:  # noqa: BLE001  (the lists below tell the user when there is a problem)
            log.info("no hint for the search: %s", e)
            hint = Hint()
        cands = [(s, i) for i, s in enumerate(hint.songs)]
        if cands or hint.artist or hint.texts:
            job = _executor().submit(self._lengths, hint.songs) if hint.songs else None
            lists, errors = self._lists(q, {t: {"filter": "songs", "limit": 20} for t in hint.searches(q)})
            lengths = job.result() if job else {}
            cands = known + [(replace(s, seconds=lengths.get(s.url)), i) for s, i in cands] + _songs_in(lists.values())
            found = self._rank(q, cands, limit, artist=hint.artist, one_each=not versions, without=without)
            if found.sure and len(found.songs) >= 3:
                found.partial = bool(errors)
                return found
        # No good answer yet: the words as they are, in the three lists
        lists, errors = self._lists(q, {"songs": {"filter": "songs", "limit": 20}, "top": {},
                                        "videos": {"filter": "videos", "limit": 10}}, same=True)
        if not lists and not cands and known:                    # nobody answers: the songs of the list in the app stay
            found = self._rank(q, known, limit, one_each=True)
            found.partial, found.weak = True, False
            return found
        if not lists and not cands:
            # YouTube Music does not answer, or its answers changed form: use YouTube itself.
            if any(is_network_error(e) for e in errors):
                raise errors[0]
            try:
                found = self._rank(q, self._wide_entries(q, ("ytsearch",))[0], limit)
            except Exception:  # noqa: BLE001
                raise errors[0] from None
            found.partial = True
            return found
        cands = (cands or known) + _songs_in(lists.get(name, []) for name in ("songs", "videos", "top"))
        found = self._rank(q, cands, limit, top=lists.get("top", []), artist=hint.artist, one_each=not versions, without=without)
        found.partial = bool(errors)
        return found

    def _lists(self, q: str, asks: dict, same: bool = False) -> tuple[dict, list]:
        """Several YouTube Music lists at the same time: {name: arguments}. The name is the words to search for, or with
        same the words are q. -> ({name: results}, errors)."""
        pool = _executor()
        self._drop_waiting(q)
        jobs = {name: pool.submit(self._ytm, "search", q if same else name, **kw) for name, kw in asks.items()}
        with self._cache_lock:
            self._waiting.setdefault(q, []).extend(jobs.values())
        wait(jobs.values(), timeout=LIMIT_WAIT)
        with self._cache_lock:
            self._waiting.pop(q, None)
        if any(job.cancelled() for job in jobs.values()):     # newer words replaced these: no answer to keep
            raise TimeoutError("the search was replaced by a newer one")
        got, errors = {}, []
        for name, job in jobs.items():
            if not job.done():
                errors.append(TimeoutError(f"YouTube Music did not answer in {LIMIT_WAIT} s"))
                continue
            try:
                got[name] = job.result() or []
            except Exception as e:  # noqa: BLE001
                log.info("search %s failed: %s", name, e)
                errors.append(e)
        return got, errors

    def _wide_jobs(self, q: str, prefixes) -> dict:
        """The running or finished searches of other sources for q (kept, so that a second call does not search again)."""
        counts = {"ytsearch": 10, "scsearch": 8}
        with self._cache_lock:
            key = ("jobs", fold(q) or q.lower())
            # The wide searches of other words that did not start yet are not needed any more
            for k, other in list(self._cache.items()):
                if isinstance(k, tuple) and k[0] == "jobs" and k != key:
                    for job in other.values():
                        job.cancel()
            jobs = self._cache.setdefault(key, {})
            for p in prefixes:
                job = jobs.get(p)
                # a cancelled or failed search is done again
                if job is None or job.cancelled() or (job.done() and job.exception() is not None):
                    jobs[p] = _wide_executor().submit(self._wide_fn, p, q, counts[p])
            return {p: jobs[p] for p in prefixes}

    def _wide_entries(self, q: str, prefixes=("ytsearch", "scsearch"), patience: float | None = None):
        """(candidates, still running, a source failed). YouTube is waited for; SoundCloud for `patience` seconds more at
        most."""
        jobs = self._wide_jobs(q, prefixes)
        if "ytsearch" in jobs:
            wait([jobs["ytsearch"]], timeout=LIMIT_WAIT + 4)
        rest = [j for p, j in jobs.items() if p != "ytsearch"]
        if rest:
            wait(rest, timeout=LIMIT_WAIT + 4 if patience is None else patience)
        cands, errors, running = [], [], False
        for p, job in jobs.items():
            if job.cancelled():           # newer words replaced it: the result is not complete, so it is not kept
                running = True
                continue
            if not job.done():
                if p == "ytsearch":                           # it needs too long: this result is not complete, so it is not kept
                    errors.append(TimeoutError("YouTube did not answer in time"))
                else:
                    running = True
                continue
            try:
                for i, e in enumerate(job.result() or []):
                    song = _from_ydl(e, p)
                    if song:
                        cands.append((song, i))
            except Exception as e:  # noqa: BLE001
                log.info("%s failed: %s", p, e)
                errors.append(e)
        if not cands and not running and errors and len(errors) == len(jobs):
            raise errors[0]
        return cands, running, bool(errors)

    def _find_wide(self, q: str, limit: int, patience: float | None, versions: bool, without: frozenset) -> Found:
        try:
            first = self.find(q, limit, versions, without)
        except Exception as e:  # noqa: BLE001
            log.info("wide search without YouTube Music: %s", e)
            first = Found([], partial=True)
        extra, running, failed = self._wide_entries(q, patience=patience)
        cands = [(s, i) for i, s in enumerate(first.songs)] + extra
        found = self._rank(q, cands, limit, artist=first.artist, without=without)
        found.wide, found.pending, found.partial = True, running, failed or first.partial
        if not running and (not found.songs or found.weak):
            found.suggestions = self.suggestions(q)
        return found

    def _rank(self, q: str, cands: list[tuple[Song, int]], limit: int, top=(), artist: str = "",
              one_each: bool = False, without: frozenset = frozenset()) -> Found:
        from .popular import of

        qw = words(q)
        artist = artist or _artist_in(top, qw)
        artist_mode = bool(artist) and match(qw, artist) >= 0.8 and len(qw) <= len(words(artist))
        scored = []
        for song, i in cands:
            if song.url in without:
                continue
            fits = strength(typed(q), typed(plain_title(song.title, song.artist)), typed(song.artist))
            m = 1.0 if fits else match(qw, f"{song.title} {song.artist}")
            m = max(m, 0.9 * match(qw, f"{song.title} {song.artist} {song.album}"))
            s = 2.0 * m - 0.03 * min(i, 10) + POPULAR * math.log10(of(song, song.plays or PLAYS_UNKNOWN) * (fits or 0.1))
            s -= 10.0 * max(0.0, 0.8 - m)       # a word is missing: a hit must not come before the song that was named
            s += 0.3 if song.kind == "Song" else 0.15 if song.official else 0.0
            if song.source == "SoundCloud":
                s -= 0.1                       # lower bit rate than YouTube: rank it after an equal YouTube copy
            if artist and same_name(song.artist.split(",")[0], artist):
                s += 1.5 if artist_mode else 0.5
            title = set(fold(song.title).split())
            for bad, cost in _UNWANTED:
                if any(w in title and w not in qw for w in bad):
                    s -= cost
            if song.seconds:
                if song.seconds > 20 * 60:
                    s -= 0.8                   # a mix or a whole album
                elif song.seconds < 30:
                    s -= 0.3
            scored.append((s, m, song))
        scored.sort(key=lambda x: -x[0])
        lengths = {song.url: song.seconds for _, _, song in scored if song.seconds}
        out, seen_urls, seen = [], set(), []
        best, top_m, top_plays = 0.0, 0.0, 0
        for _, m, song in scored:
            # no word matches, or far fewer than for the songs above: not shown, it only confuses
            if m < (0.6 * best if best >= 0.85 else 0.2) or song.url in seen_urls:
                continue
            if song.plays and song.plays < KNOWN and song.plays * 100 < top_plays and m <= top_m + 0.05:
                continue                                  # hardly anybody played it: a song that only has the same words
            song = replace(song, seconds=song.seconds or lengths.get(song.url))
            key = _same(song)
            video = next((k for k, x in enumerate(seen) if x[0] == key and x[2] == "Video"), None)
            if one_each and video is not None and song.kind == "Song" and song.source == "YouTube Music":
                out[video], seen[video] = song, (key, song.seconds, song.kind)          # the record, not its video with a long story
                seen_urls.add(song.url)
                continue
            if any(key == k and (one_each or not song.seconds or not secs or abs(song.seconds - secs) <= 3 or
                                 (kind == "Song" and song.kind == "Video" and song.source == "YouTube Music"))
                   for k, secs, kind in seen):
                continue
            seen_urls.add(song.url)
            seen.append((key, song.seconds, song.kind))
            out.append(song)
            best, top_m, top_plays = max(best, m), max(top_m, m), max(top_plays, song.plays)
            if len(out) >= limit:
                break
        return Found(out, artist=artist if artist_mode else "", weak=best < 0.6, sure=best >= 0.85)

    # -- the same recording somewhere else (a pasted Spotify link, or a download that did not work)
    def match(self, title: str, artist: str = "", seconds: float | None = None, exclude=(), wide: bool = False,
              strict: bool = True) -> list[Song]:
        """Recordings of this song, the closest first: the same title and artist, and the same kind of recording (a studio recording has no live or
        karaoke copy). strict: also the same length."""
        query = f"{title} {artist}".strip()
        find, without = self.find_wide if wide else self.find, frozenset(exclude)
        tw, aw, takes = words(core_title(_EDIT.sub("", _GUEST.sub("", title)))), words(artist), _takes(title)
        scored = []
        for song in find(query, 12, versions=True, without=without).songs:
            tm = match(tw, core_title(song.title, song.artist) + " " + song.title)
            am = match(aw, f"{song.artist} {song.title}") if aw else 1.0
            away = abs(song.seconds - seconds) if seconds and song.seconds else None
            if tm < 0.75 or am < 0.5 or (strict and (_takes(song.title) != takes or (away is not None and away > max(3.0, 0.03 * seconds)))):
                continue
            close = 0.0 if away is None else 1.0 - min(2.0, away / 10)
            score = 2 * tm + am + close + (0.3 if song.kind == "Song" else 0) - (0.2 if song.source == "SoundCloud" else 0)
            scored.append((score - len(_takes(song.title) ^ takes), song))
        scored.sort(key=lambda x: -x[0])
        return [s for _, s in scored]


def other_copies(song: Song, seconds: float | None = None) -> list[Song]:
    """The same song (title, artist and length) from other places, the best first, for a recording that does not download."""
    try:
        return Searcher().match(song.title, song.artist, song.seconds or seconds, exclude={song.url}, wide=True)[:MAX_OTHER_COPIES]
    except Exception as e:  # noqa: BLE001
        log.info("no other copy: %s", e)
        return []


def _artist_in(top, qw: list[str]) -> str:
    """The artist's name when YouTube Music's top result (or the first artist result) is an artist named like the
    words, or when the words include the artist's whole name."""
    for r in top or []:
        if r.get("resultType") != "artist":
            continue
        name = r.get("artist") or ((r.get("artists") or [{}])[0] or {}).get("name") or ""
        if name and match(words(name), " ".join(qw)) >= 0.8:
            return name
        if r.get("category") == "Top result":
            continue
        break
    return ""


def _from_ytm(r: dict) -> Song | None:
    vid = r.get("videoId")
    if not vid or r.get("isAvailable") is False or r.get("resultType") not in ("song", "video"):
        return None
    vtype = r.get("videoType") or ""
    song = r.get("resultType") == "song" or vtype == "MUSIC_VIDEO_TYPE_ATV"
    names = [a.get("name", "") for a in (r.get("artists") or []) if isinstance(a, dict) and a.get("name")]
    names = [n for n in names if not re.search(r"\b(views?|plays?)$", n, re.I)]
    album = (r.get("album") or {}).get("name", "") if isinstance(r.get("album"), dict) else ""
    secs = r.get("duration_seconds") or _parse_duration(r.get("duration"))
    return Song(r.get("title") or "Unknown title", ", ".join(names), album, float(secs) if secs else None,
                f"https://music.youtube.com/watch?v={vid}", kind="Song" if song else "Video",
                thumb=_thumb(r.get("thumbnails")), source="YouTube Music",
                official=song or vtype == "MUSIC_VIDEO_TYPE_OMV", plays=_count(r.get("views")))


def _songs_in(lists) -> list[tuple[Song, int]]:
    return [(song, i) for results in lists for i, song in enumerate(map(_from_ytm, results)) if song]


def _read_hint(raw, q: str) -> Hint:
    """The answer for the search field: the completed words, then songs, videos, artists, albums and playlists."""
    texts, first = [], None
    try:
        for s in (raw or {}).get("contents") or []:
            for it in (s.get("searchSuggestionsSectionRenderer") or {}).get("contents") or []:
                runs = ((it.get("searchSuggestionRenderer") or {}).get("suggestion") or {}).get("runs") or []
                text = " ".join("".join(r.get("text") or "" for r in runs).split())
                if text:
                    texts.append(text)
                elif first is None and "musicResponsiveListItemRenderer" in it:
                    first = it["musicResponsiveListItemRenderer"]
    except (AttributeError, TypeError):
        pass
    songs = _quick_songs(raw)
    return Hint(songs, texts, _hint_artist(first, words(q), bool(songs)))


def _hint_artist(item, qw: list[str], songs: bool) -> str:
    """The artist's name when the first item is an artist ("Queen", "153M monthly audience") named like the words. When
    there are songs too, the words must be whole words of the name: "yell" is Yellow, not Yella Beezy."""
    try:
        name = item["flexColumns"][0]["musicResponsiveListItemFlexColumnRenderer"]["text"]["runs"][0]["text"]
        page = item["navigationEndpoint"]["browseEndpoint"]["browseEndpointContextSupportedConfigs"][
            "browseEndpointContextMusicConfig"]["pageType"]
    except (KeyError, IndexError, TypeError):
        return ""
    ok = page == "MUSIC_PAGE_TYPE_ARTIST" and len("".join(qw)) >= 3 and match(qw, name) >= 0.8 and \
        (not songs or set(qw) <= set(words(name)))
    return name if ok else ""


def _quick_songs(raw) -> list[Song]:
    """The songs and videos in YouTube Music's answer for the search field (music/get_search_suggestions). Each item
    has three columns: the title; "Song • Artist • 2.7B plays" or "Video • 469K views"; the album. Artists, albums and
    playlists are left out. An answer in another form gives an empty list."""
    out = []
    try:
        sections = (raw or {}).get("contents") or []
        items = [it for s in sections for it in (s.get("searchSuggestionsSectionRenderer") or {}).get("contents") or []]
    except AttributeError:
        return out
    for it in items:
        try:
            m = it.get("musicResponsiveListItemRenderer")
            if not m:
                continue
            watch = (m.get("navigationEndpoint") or {}).get("watchEndpoint") or {}
            vid = watch.get("videoId")
            if not vid or not re.fullmatch(r"[\w-]{11}", vid):
                continue
            vtype = (((watch.get("watchEndpointMusicSupportedConfigs") or {}).get("watchEndpointMusicConfig") or {})
                     .get("musicVideoType") or "")
            cols = [[r.get("text") or "" for r in
                     ((c.get("musicResponsiveListItemFlexColumnRenderer") or {}).get("text") or {}).get("runs") or []]
                    for c in m.get("flexColumns") or []]
            if not cols or not cols[0]:
                continue
            title = "".join(cols[0]).strip()
            info = [t.strip() for t in (cols[1] if len(cols) > 1 else []) if t.strip() and t.strip() not in ("•", "&", ",")]
            kind_word = info[0] if info else ""
            if kind_word not in ("Song", "Video"):
                continue
            rest = info[1:]
            plays = rest.pop() if rest and re.search(r"\b(plays?|views?)$", rest[-1], re.I) else ""
            album = "".join(cols[2]).strip() if len(cols) > 2 else ""
            song = kind_word == "Song" or vtype == "MUSIC_VIDEO_TYPE_ATV"
            thumbs = ((((m.get("thumbnail") or {}).get("musicThumbnailRenderer") or {}).get("thumbnail") or {})
                      .get("thumbnails"))
            out.append(Song(title or "Unknown title", ", ".join(rest), album if song else "", None,
                            f"https://music.youtube.com/watch?v={vid}", kind="Song" if song else "Video",
                            thumb=_thumb(thumbs), source="YouTube Music",
                            official=song or vtype == "MUSIC_VIDEO_TYPE_OMV", plays=_count(plays)))
        except (AttributeError, TypeError):
            continue
    return out


def _count(text) -> int:
    """ "13M" -> 13000000. """
    m = re.match(r"^\s*([\d.,]+)\s*([KMB]?)", str(text or ""), re.I)
    if not m:
        return 0
    try:
        n = float(m.group(1).replace(",", ""))
    except ValueError:
        return 0
    return int(n * {"": 1, "K": 1e3, "M": 1e6, "B": 1e9}[m.group(2).upper()])


def _from_ydl(e: dict, prefix: str) -> Song | None:
    secs = e.get("duration")
    if e.get("live_status") in ("is_live", "is_upcoming") or not secs:
        return None
    if prefix == "scsearch":
        if abs(float(secs) - 30.0) < 0.6:       # a 30-second preview of a paid track
            return None
        url = e.get("webpage_url") or ""
        thumbs = e.get("thumbnails") or []
        thumb = thumbs[-1].get("url", "") if thumbs else ""
        thumb = thumb.replace("-original.", "-t300x300.") if thumb.startswith("https://") else ""
        return Song(e.get("title") or "Unknown title", e.get("uploader") or "", "", float(secs), url or None,
                    kind="SoundCloud", thumb=thumb, source="SoundCloud") if url else None
    url = e.get("url") or ""
    if not url.startswith("https://") or "/shorts/" in url:
        return None
    thumbs = e.get("thumbnails") or []
    thumb = thumbs[-1].get("url", "") if thumbs else ""
    artist = re.sub(r"\s*-\s*Topic$", "", e.get("channel") or e.get("uploader") or "")
    return Song(e.get("title") or "Unknown title", artist, "", float(secs), url, kind="Video",
                thumb=thumb if thumb.startswith("https://") else "", source="YouTube",
                plays=int(e.get("view_count") or 0))


def _ydl_search(prefix: str, query: str, count: int) -> list[dict]:
    from yt_dlp import YoutubeDL

    from .download import QuietLogger

    opts = {"quiet": True, "no_warnings": True, "extract_flat": True, "skip_download": True, "socket_timeout": 10,
            "logger": QuietLogger(), "noplaylist": True}
    with YoutubeDL(opts) as ydl:
        info = ydl.extract_info(f"{prefix}{count}:{query}", download=False) or {}
    return [e for e in info.get("entries") or [] if e]


# ---- what did the user type? -------------------------------------------------------------------------------------

def clean_input(text: str) -> str:
    """Drag-and-drop puts quotes (or a leading '& ' in PowerShell) around paths; take them off."""
    t = text.strip()
    if t.startswith("& "):
        t = t[2:].strip()
    if len(t) >= 2 and t[0] == t[-1] and t[0] in "'\"":
        t = t[1:-1]
    return t


def _file_path(text: str) -> str:
    """The path that the text means: "~/song.mp3", "%USERPROFILE%\\song.mp3" or "file:///home/me/my%20song.mp3"."""
    t = clean_input(text)
    if t.lower().startswith("file:"):
        from urllib.parse import urlsplit
        from urllib.request import url2pathname

        return url2pathname(urlsplit(t).path)
    path = os.path.expanduser(t)
    return path if os.path.isfile(path) else os.path.expandvars(path)       # a name can have a "$" or a "%" in it


def looks_like_file(text: str) -> bool:
    path = _file_path(text)
    return path.lower().endswith(AUDIO_EXTS) and os.path.isfile(path)


def looks_like_missing_file(text: str) -> bool:
    """A path to an audio file that isn't there (so it isn't sent to the song search either)."""
    path = _file_path(text)
    return path.lower().endswith(AUDIO_EXTS) and ("/" in path or "\\" in path) and not os.path.isfile(path)


def link_in(text: str) -> str:
    """The link in the text that the user pasted, else "": also with no "https://" ("open.spotify.com/track/..."), Spotify's own form
    ("spotify:track:..."), and a link with words around it, as a phone shares it."""
    t = clean_input(text)
    if m := re.search(r"https?://[^\s<>\"]+", t, re.I):
        return m[0]
    if re.match(r"^spotify:(track|album|playlist|artist):\w+$", t, re.I):
        return "https://open.spotify.com/" + "/".join(t.split(":")[1:3])
    return "https://" + t if re.match(r"^([a-z0-9-]+\.)+[a-z]{2,}/\S+$", t, re.I) else ""


def looks_like_url(text: str) -> bool:
    return bool(link_in(text))


def song_from_file(text: str) -> Song:
    from .audio import about

    path = os.path.abspath(_file_path(text))
    title, artist, seconds = about(path)
    if not title or not artist:                    # the file says nothing: its name
        title, artist = os.path.splitext(os.path.basename(path))[0], ""
        if " - " in title:
            artist, title = (p.strip() for p in title.split(" - ", 1))
    return Song(title, artist, "", seconds, path=path)


_SHORT_LINKS = ("spotify.link", "spoti.fi", "link.deezer.com", "deezer.page.link", "apple.co", "youtu.be")
_HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                          "Chrome/126.0 Safari/537.36", "Accept-Language": "en"}


def _host(url: str) -> str:
    m = re.match(r"^[a-z]+://([^/?#]+)", url.strip(), re.I)
    return (m.group(1).lower().split("@")[-1].split(":")[0] if m else "").removeprefix("www.")


def _get(url: str):
    """A page of a music service or of a pasted link: public hosts only, every redirect checked."""
    return get_page(url, _HEADERS, TIMEOUT)


def song_from_url(text: str, searcher: Searcher) -> Song:
    url = link_in(text)
    host = _host(url)
    if host in _SHORT_LINKS and host != "youtu.be":
        page = _get(url)           # a share link: it goes to the real page, or it is a page with the real link in it
        real = re.search(r"https://open\.spotify\.com/(?:[\w-]+/)?(?:track|album|playlist|artist)/\w+", page.text)
        url = real[0] if real and _host(page.url) != "open.spotify.com" else page.url
        host = _host(url)
    if host.endswith("spotify.com"):
        return _song_from_spotify(url, searcher)
    if host.endswith(("music.apple.com", "itunes.apple.com")):
        return _song_from_apple(url, searcher)
    if host.endswith("deezer.com"):
        return _song_from_deezer(url, searcher)
    check_url(url)                  # not this computer or the local network
    try:
        return _song_from_ydl(url)
    except Exception as e:
        if is_network_error(e) or "unsupported url" not in str(e).lower():
            raise
        log.info("yt-dlp cannot read %s; reading the page title instead", url)
        return _song_from_page(url, searcher)


def _song_from_ydl(url: str) -> Song:
    from yt_dlp import YoutubeDL

    from .download import QuietLogger, private_cookies, refuse_live, safe_options

    # A playlist link: read only its first song (reading every song of a long playlist takes minutes).
    opts = {**safe_options(), "quiet": True, "no_warnings": True, "skip_download": True, "socket_timeout": 15,
            "extract_flat": "in_playlist", "logger": QuietLogger()}
    with private_cookies() as cookies, YoutubeDL({**opts, **({"cookiefile": cookies} if cookies else {})}) as ydl:
        info = ydl.extract_info(url, download=False)
        for _ in range(3):              # a channel is a list of lists: its videos, its shorts ...
            if info.get("_type") != "playlist":
                break
            first = next((e for e in info.get("entries") or [] if e), None)
            if first is None:
                raise SongError("That playlist has no songs. Paste a link to one song.")
            info = ydl.extract_info(first.get("url") or first.get("webpage_url") or first["id"], download=False)
        else:
            raise SongError("That link is not a song. Paste a link to one song, or type the song's name.")
    if refuse_live(info):
        raise SongError("That link is a live stream. Paste a link to a recorded song.")
    artist = info.get("artist") or info.get("creator") or info.get("uploader") or ""
    artist = re.sub(r"\s*-\s*Topic$", "", artist)
    thumb = info.get("thumbnail") or ""
    host = _host(info.get("webpage_url") or url)
    source = ("YouTube Music" if host == "music.youtube.com" else "YouTube" if "youtube" in host or host == "youtu.be"
              else "SoundCloud" if "soundcloud" in host else info.get("extractor_key") or host)
    return Song(info.get("track") or info.get("title") or "Unknown title", artist, info.get("album") or "",
                info.get("duration"), info.get("webpage_url") or url, thumb=thumb if thumb.startswith("https://") else "",
                kind="Song" if info.get("track") else "Video", source=source)


def _closest(searcher: Searcher, title: str, artist: str, seconds: float | None, where: str) -> Song:
    """The recording on YouTube Music for a song from another service."""
    if not title:
        raise SongError(f"SongToMIDI could not read the song name from that {where + ' ' if where else ''}link. "
                         "Type the song name instead.")
    found = searcher.match(title, artist, seconds)
    if not found:
        found = searcher.match(title, artist, seconds, wide=True)
    if not found:
        found = searcher.match(title, artist, seconds, wide=True, strict=False)
    if not found:
        raise SongError(f"SongToMIDI could not find “{title}” to download. Type the song name and the artist "
                         "instead, or open an audio file of the song.")
    return found[0]


def _meta(page: str, prop: str) -> str:
    for pattern in (rf'<meta[^>]+(?:property|name)="{re.escape(prop)}"[^>]+content="([^"]*)"',
                    rf'<meta[^>]+content="([^"]*)"[^>]+(?:property|name)="{re.escape(prop)}"'):
        m = re.search(pattern, page)
        if m:
            return html.unescape(m.group(1)).strip()
    return ""


def _song_from_spotify(url: str, searcher: Searcher) -> Song:
    """Spotify's page of a song is an empty program since 2026. The small player that other sites show ("embed") has the title, the artists
    and the length in its page; of an album, a playlist or an artist it has the list of songs: take the first one."""
    m = re.search(r"/(track|album|playlist|artist|episode|show)/([A-Za-z0-9]+)", url)
    if not m or m[1] in ("episode", "show"):
        raise SongError("That Spotify link is not a song. Paste a link to one song, or type the song's name.")
    page = _get(f"https://open.spotify.com/embed/{m[1]}/{m[2]}").text
    try:
        data = json.loads(re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', page, re.S)[1])
        song = data["props"]["pageProps"]["state"]["data"]["entity"]
        song = song if m[1] == "track" else song["trackList"][0]
        artist = ", ".join(a["name"] for a in song["artists"]) if song.get("artists") else song.get("subtitle") or ""
        title, seconds = song["title"], (song.get("duration") or 0) / 1000 or None
    except (TypeError, KeyError, IndexError, ValueError) as e:       # another form: Spotify's public oEmbed answer has the title
        log.info("Spotify's player page has another form: %r", e)
        if m[1] != "track":
            raise SongError("SongToMIDI could not read a song from that Spotify link. Paste a link to one song.") from None
        title, artist, seconds = _get(f"https://open.spotify.com/oembed?url=https://open.spotify.com/track/{m[2]}").json().get("title", ""), "", None
    return _closest(searcher, title, " ".join(artist.split()), seconds, "Spotify")


def _song_from_apple(url: str, searcher: Searcher) -> Song:
    m = re.search(r"[?&]i=(\d+)", url) or re.search(r"/song/(?:[^/]+/)?(\d+)", url)
    entity = ""
    if not m:
        m = re.search(r"/album/(?:[^/]+/)?(\d+)", url)
        entity = "&entity=song"
    if not m:
        raise SongError("That Apple Music link is not a song. Paste a link to one song, or type the song's name.")
    data = _get(f"https://itunes.apple.com/lookup?id={m.group(1)}{entity}").json()
    track = next((r for r in data.get("results") or [] if r.get("wrapperType") == "track"), None)
    if not track:
        raise SongError("SongToMIDI could not read a song from that Apple Music link. Type the song's name instead.")
    ms = track.get("trackTimeMillis")
    return _closest(searcher, track.get("trackName", ""), track.get("artistName", ""), ms / 1000 if ms else None,
                    "Apple Music")


def _song_from_deezer(url: str, searcher: Searcher) -> Song:
    m = re.search(r"/(track|album|playlist)/(\d+)", url)
    if not m:
        raise SongError("That Deezer link is not a song. Paste a link to one song, or type the song's name.")
    data = _get(f"https://api.deezer.com/{m.group(1)}/{m.group(2)}").json()
    if m.group(1) != "track":
        data = next(iter((data.get("tracks") or {}).get("data") or []), None) or {}
    if not data.get("title"):
        raise SongError("SongToMIDI could not read a song from that Deezer link. Type the song's name instead.")
    return _closest(searcher, data.get("title", ""), (data.get("artist") or {}).get("name", ""),
                    data.get("duration") or None, "Deezer")


def _song_from_page(url: str, searcher: Searcher) -> Song:
    """Any other music page (Tidal, Amazon Music, Shazam, ...): its title, then the search."""
    page = _get(url).text
    title = _meta(page, "og:title") or _meta(page, "twitter:title")
    if not title:
        m = re.search(r"<title[^>]*>([^<]+)</title>", page, re.I)
        title = html.unescape(m.group(1)).strip() if m else ""
    artist = _meta(page, "music:musician_description") or _meta(page, "og:music:artist")
    title = re.sub(r"\s*[|–-]\s*(Tidal|Amazon Music|Shazam|Listen\b.*|Song\b.*)$", "", title, flags=re.I)
    if not title:
        raise SongError("SongToMIDI cannot read that link. Type the song name and the artist instead.")
    return _closest(searcher, title, artist, None, "")


# ---- suggestions while typing -------------------------------------------------------------------------------------

def make_completer(searcher: Searcher, chosen: dict[str, Song]):
    """A prompt_toolkit completer that asks YouTube Music after a short pause in typing.

    Each suggestion fills in "Title — Artist"; `chosen` maps that text back to the Song so the pick is exact."""
    from prompt_toolkit.completion import Completer, Completion, ThreadedCompleter
    from prompt_toolkit.formatted_text import HTML

    class SongCompleter(Completer):
        latest = ""

        def get_completions(self, document, complete_event):  # noqa: ARG002  (prompt_toolkit gives both)
            text = document.text.strip()
            if not text or looks_like_url(text) or looks_like_path(text) or text in chosen:
                return
            SongCompleter.latest = text
            time.sleep(0.35)                 # wait for a pause in typing before asking the internet
            if SongCompleter.latest != text:
                return
            try:
                songs = searcher.find(text).songs
            except Exception:  # noqa: BLE001  (no internet: no suggestions, typing still works)
                return
            for s in songs:
                chosen[s.label] = s
                meta = " · ".join(p for p in (s.album, s.length) if p)
                yield Completion(s.label, start_position=-len(document.text),
                                 display=HTML(f"<b>{html.escape(s.title)}</b>  <i>{html.escape(s.artist)}</i>"),
                                 display_meta=meta)

    return ThreadedCompleter(SongCompleter())
