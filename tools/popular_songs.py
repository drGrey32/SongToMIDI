"""Make src/songtomidi/popular.tsv.gz: the most-played songs of YouTube Music, for the suggestions while the user types (popular.py).

    python tools/popular_songs.py        (about 15 minutes; needs the internet)

The start is the artists in the charts of each country and in playlists of each decade and kind of music, the ones in most lists first.
For each artist the tool reads the songs with their number of plays; the related artists of an artist with many plays follow. One line
for each song, the most-played first: plays in millions, id of the recording, seconds, title, artist, album, home. Only facts, no text
and no picture. The last line has the names of the artists of popular.NEVER: the search knows them by their names.

home: the language of the only countries where people know the artist ("tl": the artist is in the lists of the Philippines and in no general
list), or nothing for an artist that people know everywhere. popular.FIRST says how much each language counts.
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
from songtomidi.popular import NEVER, counted, hidden  # noqa: E402

OUT = ROOT / "src" / "songtomidi" / "popular.tsv.gz"
LEAST = {"": 20_000_000, "tl": 1_000_000, "ilo": 50_000}      # plays: a song with fewer comes from the search on the internet; other languages as ""
KEEP = 20_000              # songs in the file at most
ARTISTS = 5000
NEAR = ("tl", "ilo")       # the artists of the Philippines are not in many lists: the ones in 2 of them come first, and no others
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
        "classics, metal classics, punk rock, new wave, synth pop, eurodance, club dance anthems, house classics, indie rock classics, "
        "afrobeats, celtic irish songs, oldies but goodies, piano ballads, guitar classics, karaoke party originals, disney "
        "songs, tv themes, instrumental classics, billboard hot 100, eurovision hits",
    "es": "latin hits, salsa clasica, bachata, boleros, baladas romanticas, reggaeton, corridos, flamenco pop",
    "pt": "sertanejo, funk brasil, mpb classicos, fado",
    "hi": "bollywood hits, bollywood 90s, bollywood romantic, hindi songs, hindi old songs, punjabi hits, bhojpuri hits, haryanvi hits, tamil hits, "
          "tamil melody, telugu hits, malayalam hits, kannada hits, marathi hits, bengali songs, gujarati songs, odia songs, bhajan, hindi "
          "devotional, ghazal, qawwali, pakistani songs, coke studio pakistan, coke studio india, nepali songs, sinhala songs, indian indie",
    "de": "schlager hits, deutsche hits, deutschrap", "fr": "chanson francaise, rap francais", "it": "canzoni italiane classiche",
    "nl": "nederlandstalige hits", "pl": "polish hits", "tr": "turkish pop hits", "ar": "arabic hits", "ru": "russian hits", "ko": "k-pop hits",
    "ja": "j-pop hits", "zh": "mandopop hits", "id": "indonesian hits",
    "tl": "opm classics, opm hits, opm love songs, opm rock, opm rap, opm acoustic, opm ballads, opm 70s, opm 80s, opm 90s, opm 2000s, opm karaoke, "
          "manila sound, pinoy rock classics, pinoy folk songs, pinoy novelty songs, pinoy reggae, tagalog love songs, tagalog worship songs, "
          "tagalog christmas songs, kundiman, p-pop hits philippines, sad opm, jukebox opm, bisaya songs, bisaya love songs, visayan songs, "
          "bisrock, ilonggo songs, bicolano songs, kapampangan songs",
    "ilo": "ilocano songs, ilocano love songs, ilocano folk songs, ilocano medley, ilocano classic songs, ilocano nonstop, ilokano hits"}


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

    def artist(self, channel: str, name: str, home: str):
        """-> (songs of the artist: rows, related artists)"""
        rows, least = [], LEAST.get(home, LEAST[""])
        for r in self.ask("search", name, filter="songs", limit=60) or []:
            song = search._from_ytm(r)
            if song and song.plays >= least and channel in [a.get("id") for a in r.get("artists") or []]:
                rows.append(song)
        big = sum(s.plays >= 5 * least for s in rows)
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
        home = next((x for x in NEVER if charts[x] and "US" not in places), "")
        return home or ("" if general or charts[""] or not charts else charts.most_common(1)[0][0])
    home = max(lists, key=lambda x: (lists[x] + charts[x], x))
    return "" if 2 * general > lists[home] + charts[home] else home


def collect() -> tuple[dict[str, tuple[search.Song, str]], set[str]]:
    """({address: (song, home)}, the names of the artists of NEVER)"""
    reader, songs, lists = Reader(), {}, {}
    with ThreadPoolExecutor(12) as pool:
        for place, found in zip(WHERE, pool.map(reader.seeds, WHERE)):
            for artist in found:
                lists.setdefault(artist, []).append(place)
        seen, queue, never = {channel for channel, _ in lists}, [], {"Tiger Shroff"}          # he is in no list
        for (channel, name), places in lists.items():
            home = home_of(places)
            if home in NEVER:
                never.add(name)
            elif home not in NEAR or len(places) > 1:
                queue.append((-len(places) - 100 * (home in NEAR), channel, name, home))
        heapq.heapify(queue)
        print(len(queue), "artists at the start", flush=True)
        jobs, done = {}, 0
        while queue or jobs:
            while queue and len(jobs) < 24 and done + len(jobs) < ARTISTS:
                count, channel, name, home = heapq.heappop(queue)
                jobs[pool.submit(reader.artist, channel, name, home)] = count, home
            if not jobs:
                break
            for job in wait(jobs, return_when=FIRST_COMPLETED).done:
                count, home = jobs.pop(job)
                done += 1
                rows, related = job.result()
                for s in rows:                        # a song of two artists: people know it where they know one of them
                    songs[s.url] = s, home if songs.get(s.url, (s, home))[1] == home else ""
                for channel, name in related.items():
                    if channel not in seen and home not in NEAR:
                        seen.add(channel)
                        heapq.heappush(queue, (count / 2, channel, name, home))
                if done % 250 == 0:
                    print(done, "artists,", len(songs), "songs,", len(queue), "wait", flush=True)
    return songs, never


def main():
    songs, never = collect()
    best, twins, names = {}, {}, {search.typed(name) for name in never}
    for s, home in sorted(songs.values(), key=lambda x: (-counted(x[0].plays, x[1]), len(x[0].title))):
        # the most-played recording of each song. YouTube gives all versions of a song the same number of plays
        twin, artists = (s.plays, search.fold(s.title).split(" ")[0]), set(search.fold(s.artist).split())
        if not hidden(s, names) and (s.seconds or 0) <= 20 * 60 and not search._altered(s, []) \
                and not artists & twins.setdefault(twin, set()):
            best.setdefault(search._same(s), (s, home))
            twins[twin] |= artists

    def row(s: search.Song, home: str) -> str:
        cells = [f"{s.plays / 1e6:.3g}", s.url.rpartition("=")[2], f"{s.seconds or 0:.0f}", s.title, s.artist, s.album, home]
        return "\t".join(" ".join(c.split()) for c in cells)

    kept = sorted(list(best.values())[:KEEP], key=lambda x: -x[0].plays)
    lines = [row(*x) for x in kept] + ["\t".join(sorted(" ".join(name.split()) for name in never))]
    OUT.write_bytes(gzip.compress(("\n".join(lines) + "\n").encode(), 9, mtime=0))
    print(len(kept), "songs,", OUT.stat().st_size, "bytes")


if __name__ == "__main__":
    main()
