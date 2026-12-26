"""The most-played songs of YouTube Music, in the app (popular.tsv.gz, made by tools/popular_songs.py): the suggestions from the first letter,
with no request to the internet. One line for each song: plays in millions, id of the recording, seconds, title, artist, album, home (the
language of the only countries where people know the artist, or nothing)."""
from __future__ import annotations

import functools
import gzip
from heapq import heappush, heapreplace
from pathlib import Path

from .search import BEST_FIT, Song, plain_title, strength, typed

FILE = Path(__file__).with_name("popular.tsv.gz")
WATCH = "https://music.youtube.com/watch?v="
ABROAD = 0.05              # a song that people know only in another country counts as if it had so many of its plays
# the language of the songs that only this country knows, when the language of the computer does not say it
COUNTRIES = {"IN": "hi", "PH": "tl", "SG": "zh", "HK": "zh"}


@functools.cache
def _rows() -> list[tuple[float, str, str, list[str]]]:
    """[(plays, title, artist, line)] with the words as strength() wants them, the most-played song first."""
    out = []
    for line in gzip.decompress(FILE.read_bytes()).decode().strip("\n").split("\n"):
        cells = line.split("\t")
        out.append((float(cells[0]) * 1e6, typed(plain_title(cells[3], cells[4])), typed(cells[4]), cells))
    return out


@functools.cache
def _homes() -> dict[str, str]:
    return {WATCH + cells[1]: cells[6] for *_, cells in _rows() if cells[6]}


def _languages(locale: str) -> set[str]:
    """ "en-PH" -> {"", "en", "tl"} """
    language, _, country = locale.partition("-")
    return {"", language.lower(), COUNTRIES.get(country.upper(), "")}


def abroad(url: str | None, locale: str) -> float:
    """The factor for the plays of a song: 1, or less for a song from another country. locale: of the computer, "en-US"."""
    return 1.0 if _homes().get(url or "", "") in _languages(locale) else ABROAD


def find(query: str, count: int, locale: str = "en") -> list[Song]:
    """The most-played songs for the words that the user typed so far, the best first."""
    q, here = typed(query), _languages(locale)
    if not q:
        return []
    best: list[tuple[float, int, list[str]]] = []
    for n, (plays, title, artist, cells) in enumerate(_rows()):
        if len(best) == count and plays * BEST_FIT <= best[0][0]:
            break                                   # no other song can have a better place
        fits = plays * strength(q, title, artist) * (1.0 if cells[6] in here else ABROAD)
        if fits and (len(best) < count or fits > best[0][0]):
            (heappush if len(best) < count else heapreplace)(best, (fits, -n, cells))
    return [_song(cells) for *_, cells in sorted(best, reverse=True)]


def _song(cells: list[str]) -> Song:
    plays, vid, seconds, title, artist, album, _ = cells
    return Song(title, artist, album, float(seconds) or None, WATCH + vid, thumb=f"https://i.ytimg.com/vi/{vid}/mqdefault.jpg",
                source="YouTube Music", official=True, plays=int(float(plays) * 1e6))
