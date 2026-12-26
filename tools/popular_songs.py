"""Make src/songtomidi/popular.tsv.gz: the most-played songs of YouTube Music, for the suggestions while the user types (popular.py).

    python tools/popular_songs.py        (about 15 minutes; needs the internet)

The start is the artists in the charts of each country and in playlists of each decade and kind of music, the ones in most lists first.
For each artist the tool reads the songs with their number of plays; the related artists of an artist with many plays follow. One line
for each song, the most-played first: plays in millions, id of the recording, seconds, title, artist, album, home. Only facts, no text
and no picture.

home: the language of the only countries where people know the artist ("hi": the artist is in the lists of India and in no general list), or
nothing for an artist that people know everywhere. The search puts these songs lower on a computer with another language.
"""
from __future__ import annotations

import gzip
import heapq
import sys
import threading
import time
from collections import Counter
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from songtomidi import search  # noqa: E402

OUT = ROOT / "src" / "songtomidi" / "popular.tsv.gz"
LEAST = 20_000_000         # plays: a song with fewer comes from the search on the internet
KEEP = 20_000              # songs in the file at most
ARTISTS = 5000
# The charts of YouTube Music, and playlists to search for: {the language of the artists that only these places know: the places}
CHARTS = {
    "": "US ZZ AU BE CA CH GB IE KE MY NG NZ SG ZA", "es": "AR CL CO ES MX PE", "pt": "BR PT", "de": "DE", "fr": "FR", "it": "IT", "nl": "NL",
    "pl": "PL", "cs": "CZ", "hu": "HU", "ro": "RO", "el": "GR", "tr": "TR", "ru": "RU", "uk": "UA", "da": "DK", "fi": "FI", "no": "NO",
    "sv": "SE", "he": "IL", "ar": "EG SA", "hi": "IN", "id": "ID", "vi": "VN", "th": "TH", "zh": "TW", "ko": "KR", "ja": "JP", "tl": "PH"}
LISTS = {
    "": "50s hits, 60s hits, 70s hits, 80s hits, 90s hits, 2000s hits, 2010s hits, 2020s hits, 70s rock, 80s rock, 90s rock, "
        "classic rock, soft rock, country classics, country hits, folk classics, singer songwriter, motown, soul classics, "
        "disco hits, 70s funk, reggae classics, jazz standards, swing big band, crooners, blues classics, bossa nova, christmas "
        "songs, movie songs, musicals broadway, love songs, wedding songs, gospel, worship songs, r&b classics, hip hop "
        "classics, metal classics, punk rock, new wave, synth pop, eurodance, dance hits, house classics, indie hits, "
        "afrobeats, celtic irish songs, oldies but goodies, piano ballads, guitar classics, karaoke party originals, disney "
        "songs, tv themes, instrumental classics, billboard hot 100, eurovision hits",
    "es": "latin hits, salsa clasica, bachata, boleros, baladas romanticas, reggaeton, corridos, flamenco pop",
    "pt": "sertanejo, funk brasil, mpb classicos, fado", "hi": "bollywood hits, punjabi hits, bhojpuri hits",
    "de": "schlager hits, deutsche hits, deutschrap", "fr": "chanson francaise, rap francais", "it": "canzoni italiane classiche",
    "nl": "nederlandstalige hits", "pl": "polish hits", "tr": "turkish pop hits", "ar": "arabic hits", "ru": "russian hits", "ko": "k-pop hits",
    "ja": "j-pop hits", "tl": "opm classics, opm hits", "zh": "mandopop hits", "id": "indonesian hits"}


WHERE = {place: home for home, names in CHARTS.items() for place in names.split()}
WHERE |= {place: home for home, names in LISTS.items() for place in names.split(", ")}


class Reader:
    def __init__(self):
        self.of = threading.local()

    def ask(self, method: str, *args, **kw):
        for again in range(3):
            try:
                if not hasattr(self.of, "client"):
                    self.of.client = search.Searcher()._client()
                return getattr(self.of.client, method)(*args, **kw)
            except Exception as e:  # noqa: BLE001  (one artist without an answer changes nothing)
                if search.is_network_error(e) and again < 2:
                    time.sleep(2 + 3 * again)
                    continue
                return None
        return None

    def seeds(self, value: str) -> set[tuple[str, str]]:
        """The artists (channel, name) of the chart of a country, or of some playlists"""
        if value.isupper():
            rows = (self.ask("get_charts", value) or {}).get("artists") or []
            return {(r["browseId"], r["title"]) for r in rows if (r.get("browseId") or "").startswith("UC")}
        out = set()
        for p in (self.ask("search", value, filter="playlists", limit=20) or [])[:6]:
            for t in (self.ask("get_playlist", p["browseId"].removeprefix("VL"), limit=100) or {}).get("tracks") or []:
                out.update((a["id"], a["name"]) for a in (t.get("artists") or [])[:1] if a.get("id"))
        return out

    def artist(self, channel: str, name: str):
        """-> (songs of the artist: rows, related artists)"""
        rows = []
        for r in self.ask("search", name, filter="songs", limit=60) or []:
            song = search._from_ytm(r)
            if song and song.plays >= LEAST and channel in [a.get("id") for a in r.get("artists") or []]:
                rows.append(song)
        big = sum(s.plays >= 5 * LEAST for s in rows)
        page = self.ask("get_artist", channel) if big >= 2 else None
        return rows, {a["browseId"]: a["title"] for a in ((page or {}).get("related") or {}).get("results") or [] if a.get("browseId")}


def home_of(places: list[str]) -> str:
    """The language of the only countries where people know the artist, from the charts and playlists that have the artist. Playlists count:
    the charts of Great Britain and Canada also have the hits of India. The Eagles are in no list of one country; Arijit Singh is in the
    chart of India and two of its playlists, and in one general playlist."""
    lists, charts = Counter(), Counter()
    for place in places:
        (charts if place.isupper() else lists)[WHERE[place]] += 1
    general = lists.pop("", 0)
    if not lists:
        return "" if general or charts[""] or not charts else charts.most_common(1)[0][0]
    home = max(lists, key=lambda x: (lists[x] + charts[x], x))
    return "" if 2 * general > lists[home] + charts[home] else home


def collect() -> dict[str, tuple[search.Song, str]]:
    """{address: (song, home)}"""
    reader, songs, lists = Reader(), {}, {}
    with ThreadPoolExecutor(12) as pool:
        for place, found in zip(WHERE, pool.map(reader.seeds, WHERE)):
            for artist in found:
                lists.setdefault(artist, []).append(place)
        seen, queue = {channel for channel, _ in lists}, []
        for (channel, name), places in lists.items():
            queue.append((-len(places), channel, name, home_of(places)))
        heapq.heapify(queue)
        print(len(queue), "artists at the start", flush=True)
        jobs, done = {}, 0
        while queue or jobs:
            while queue and len(jobs) < 24 and done + len(jobs) < ARTISTS:
                count, channel, name, home = heapq.heappop(queue)
                jobs[pool.submit(reader.artist, channel, name)] = count, home
            if not jobs:
                break
            for job in wait(jobs, return_when=FIRST_COMPLETED).done:
                count, home = jobs.pop(job)
                done += 1
                rows, related = job.result()
                for s in rows:                        # a song of two artists: people know it where they know one of them
                    songs[s.url] = s, home if songs.get(s.url, (s, home))[1] == home else ""
                for channel, name in related.items():
                    if channel not in seen:
                        seen.add(channel)
                        heapq.heappush(queue, (count / 2, channel, name, home))
                if done % 250 == 0:
                    print(done, "artists,", len(songs), "songs,", len(queue), "wait", flush=True)
    return songs


def main():
    best, twins = {}, {}
    for s, home in sorted(collect().values(), key=lambda x: (-x[0].plays, len(x[0].title))):
        # the most-played recording of each song. YouTube gives all versions of a song the same number of plays
        twin, artists = (s.plays, search.fold(s.title).split(" ")[0]), set(search.fold(s.artist).split())
        if (s.seconds or 0) <= 20 * 60 and not search._altered(s, []) and not artists & twins.setdefault(twin, set()):
            best.setdefault(search._same(s), (s, home))
            twins[twin] |= artists
    def row(s: search.Song, home: str) -> str:
        cells = [f"{s.plays / 1e6:.0f}", s.url.rpartition("=")[2], f"{s.seconds or 0:.0f}", s.title, s.artist, s.album, home]
        return "\t".join(" ".join(c.split()) for c in cells)

    lines = [row(*x) for x in list(best.values())[:KEEP]]
    OUT.write_bytes(gzip.compress(("\n".join(lines) + "\n").encode(), 9, mtime=0))
    print(len(lines), "songs,", OUT.stat().st_size, "bytes")


if __name__ == "__main__":
    main()
