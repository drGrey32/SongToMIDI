"""The most-played songs of YouTube Music, in the app (popular.tsv.gz, made by tools/popular_songs.py): the suggestions from the first letter,
with no request to the internet. One line for each song: plays in millions, id of the recording, seconds, title, artist, album, home (the
language of the only countries where people know the artist, or nothing). The last line has the names of the artists of NEVER.

Songs in English and in the languages of the Philippines come first, then Spanish ones; songs from India are no suggestions
(owner, 2026-12-26)."""
from __future__ import annotations

import functools
import gzip
import re
import threading
from heapq import heappush, heapreplace
from pathlib import Path

from .search import BEST_FIT, Song, plain_title, strength, typed

FILE = Path(__file__).with_name("popular.tsv.gz")
WATCH = "https://music.youtube.com/watch?v="
# How much the plays of a song count, by its home. A song in Tagalog has far fewer plays than one that the whole world knows, one in Ilocano
# still fewer
FIRST = {"": 1.0, "tl": 5.0, "ilo": 50.0, "es": 0.3}
MOST = 8e8                 # but no song gets more than this through its home: the world hits stay on top
OTHERS, LAST = 0.02, 1e-4
NEVER = ("hi",)            # the languages of India and its neighbours
INDIC = re.compile("[\u0900-\u0dff]")


def counted(plays: float, home: str) -> float:
    """The number of plays that counts for the order."""
    x = plays * (LAST if home in NEVER else FIRST.get(home, OTHERS))
    return max(min(x, MOST), plays) if x > plays else x


_READS = threading.Lock()


def _list():
    """`_read`, one time: the warm-up and the first key can come at the same moment."""
    with _READS:
        return _read()


@functools.cache
def _read() -> tuple[list[tuple[float, str, str, list[str]]], dict[str, str], frozenset[str]]:
    """([(plays, title, artist, line)] with the words as strength() wants them, the most-played song first; {address: home}; the names of NEVER)"""
    *lines, never = gzip.decompress(FILE.read_bytes()).decode().rstrip("\n").split("\n")
    rows, who = [], functools.cache(typed)
    for line in lines:
        cells = line.split("\t")
        rows.append((float(cells[0]) * 1e6, typed(plain_title(cells[3], cells[4])), who(cells[4]), cells))
    return rows, {WATCH + cells[1]: cells[6] for *_, cells in rows}, frozenset(map(typed, never.split("\t")))


def hidden(song: Song, never) -> bool:
    """Is this a song of NEVER? never: the names of its artists, as typed() gives them."""
    return bool(INDIC.search(song.title + song.artist)) or any(typed(name) in never for name in re.split(r",|&", song.artist))


def of(song: Song, plays: float) -> float:
    """The number of plays that counts, for a song from the internet."""
    _, homes, never = _list()
    return counted(plays, homes.get(song.url) or (NEVER[0] if hidden(song, never) else ""))


def find(query: str, count: int) -> list[Song]:
    """The most-played songs for the words that the user typed so far, the best first."""
    q = typed(query)
    if not q:
        return []
    best: list[tuple[float, int, list[str]]] = []
    most = max(FIRST.values()) * BEST_FIT
    for n, (plays, title, artist, cells) in enumerate(_list()[0]):
        if len(best) == count and plays * most <= best[0][0]:
            break                                   # no other song can have a better place
        fits = counted(plays, cells[6]) * strength(q, title, artist)
        if fits and (len(best) < count or fits > best[0][0]):
            (heappush if len(best) < count else heapreplace)(best, (fits, -n, cells))
    return [_song(cells) for *_, cells in sorted(best, reverse=True)]


def _song(cells: list[str]) -> Song:
    plays, vid, seconds, title, artist, album, _ = cells
    return Song(title, artist, album, float(seconds) or None, WATCH + vid, thumb=f"https://i.ytimg.com/vi/{vid}/mqdefault.jpg",
                source="YouTube Music", official=True, plays=int(float(plays) * 1e6))
