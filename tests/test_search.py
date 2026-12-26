"""The song search, link reading and download fallback, with fake services (no internet needed)."""
from __future__ import annotations

import json
import os
import re
import threading
import types
from pathlib import Path

import pytest

from songtomidi import popular
from songtomidi import search as S
from songtomidi.search import Searcher, Song


def song(title, artist, secs=200, vid=None, rtype="song", views=None, vtype=None, album=None):
    vid = vid or (title + artist).replace(" ", "")[:11]
    r = {"resultType": rtype, "title": title, "videoId": vid, "artists": [{"name": artist, "id": "x"}],
         "duration_seconds": secs, "isAvailable": True,
         "videoType": vtype or ("MUSIC_VIDEO_TYPE_ATV" if rtype == "song" else "MUSIC_VIDEO_TYPE_UGC")}
    if views:
        r["views"] = views
    if album:
        r["album"] = {"name": album}
    return r


class FakeYTM:
    def __init__(self, songs=(), top=(), videos=(), fail=None, suggestions=()):
        self.data = {"songs": list(songs), None: list(top), "videos": list(videos)}
        self.fail = fail
        self.calls = []
        self.sugg = list(suggestions)
        self.lock = threading.Lock()

    def search(self, q, filter=None, limit=20):
        with self.lock:
            self.calls.append((q, filter))
        if self.fail:
            raise self.fail
        return self.data[filter]

    def get_search_suggestions(self, q):
        return self.sugg


def wide_none(prefix, q, n):
    return []


@pytest.fixture(autouse=True)
def the_list(monkeypatch):
    """The list of popular songs in the app: empty, or what a test puts there."""
    rows = []
    monkeypatch.setattr(popular, "_list", lambda: (rows, {popular.WATCH + c[1]: c[6] for *_, c in rows}, frozenset(["arijit singh"])))
    return rows


def known(plays, title, artist, seconds=200, home=""):
    vid = (title + artist).replace(" ", "")[:11].ljust(11, "0")
    return plays * 1e6, S.typed(S.plain_title(title, artist)), S.typed(artist), [str(plays), vid, str(seconds), title, artist, "", home]


def test_artist_name_that_is_also_a_song_title():
    ytm = FakeYTM(songs=[song("Chicago", "Michael Jackson", views="348M"),
                         song("Colour My World", "Chicago", views="13M"),
                         song("If You Leave Me Now", "Chicago", views="200M")],
                  top=[{"category": "Top result", "resultType": "artist", "artists": [{"name": "Chicago"}]}])
    found = Searcher(ytm, wide_none).find("chicago")
    assert found.artist == "Chicago"
    assert [s.artist for s in found.songs[:2]] == ["Chicago", "Chicago"]
    assert found.songs[0].title == "If You Leave Me Now"        # the best-known song first
    assert found.songs[-1].artist == "Michael Jackson"


def test_artist_hint_with_more_words_is_not_artist_mode():
    ytm = FakeYTM(songs=[song("Hotel California", "Eagles")],
                  top=[{"category": "Top result", "resultType": "artist", "artists": [{"name": "Eagles"}]}])
    found = Searcher(ytm, wide_none).find("eagles hotel")
    assert found.artist == "" and found.songs[0].title == "Hotel California"


def test_typing_errors_and_unfinished_words_still_match():
    assert S.match(S.words("hotle califrnia"), "Hotel California Eagles") >= 0.8
    assert S.match(S.words("hotel calif"), "Hotel California") >= 0.9
    assert S.match(S.words("metalica"), "Enter Sandman Metallica") >= 0.8
    assert S.match(S.words("jerma rats"), "Rats Song - Jerma985") >= 0.9
    assert S.match(S.words("竹内まりや"), "Plastic Love 竹内 まりや") >= 0.9
    assert S.match(S.words("beatles"), "Bohemian Rhapsody Queen") == 0


def test_videos_find_what_the_songs_list_does_not_have():
    ytm = FakeYTM(songs=[song("Thunder", "Imagine Dragons"), song("Axel F", "Crazy Frog")],
                  videos=[song("Rats Song - Jerma985", "Schmerbe Productions", 17, rtype="video")])
    found = Searcher(ytm, wide_none).find("jerma rats song")
    assert [s.title for s in found.songs] == ["Rats Song - Jerma985"]      # unrelated songs are not shown
    assert found.songs[0].kind == "Video" and not found.weak


def test_no_match_is_weak_and_the_wide_search_gives_suggestions():
    ytm = FakeYTM(songs=[song("Thunder", "Imagine Dragons")], suggestions=["hotel california", "qwzxv"])
    found = Searcher(ytm, wide_none).find("qwzxv plorkington")
    assert found.songs == [] and found.weak
    wide = Searcher(ytm, wide_none).find_wide("qwzxv plorkington")
    assert wide.wide and wide.songs == [] and wide.suggestions == ["hotel california", "qwzxv"]


def test_wide_search_adds_youtube_and_soundcloud_but_not_previews():
    def wide(prefix, q, n):
        if prefix == "ytsearch":
            return [{"url": "https://www.youtube.com/watch?v=abc", "title": "Garage demo 2009", "duration": 200,
                     "channel": "Local Band - Topic"}]
        return [{"webpage_url": "https://soundcloud.com/a/b", "title": "Garage demo 2009", "duration": 30.0,
                 "uploader": "x"},
                {"webpage_url": "https://soundcloud.com/a/c", "title": "Garage demo (full)", "duration": 241.5,
                 "uploader": "Local Band", "thumbnails": [{"url": "https://i1.sndcdn.com/a-original.jpg"}]}]

    found = Searcher(FakeYTM(), wide).find_wide("garage demo")
    assert [s.source for s in found.songs] == ["YouTube", "SoundCloud"]
    assert found.songs[0].artist == "Local Band"
    assert found.songs[1].thumb.endswith("-t300x300.jpg")
    assert all(s.seconds != 30.0 for s in found.songs)


def test_repeats_and_unwanted_versions():
    ytm = FakeYTM(songs=[song("Hotel California (Karaoke Version)", "Sing It", 390, vid="k"),
                         song("Hotel California", "Eagles", 391, vid="a"),
                         song("Hotel California (2013 Remaster)", "Eagles", 392, vid="b"),
                         song("Hotel California (Live)", "Eagles", 433, vid="c")])
    titles = [s.title for s in Searcher(ytm, wide_none).find("hotel california").songs]
    assert titles[0] == "Hotel California"
    assert "Hotel California (2013 Remaster)" not in titles         # the same recording again
    assert titles[-1] == "Hotel California (Karaoke Version)"
    assert "Hotel California (Live)" in titles


def test_cache_and_clean_words():
    ytm = FakeYTM(songs=[song("Hotel California", "Eagles")])
    s = Searcher(ytm, wide_none)
    s.find("Hotel California")
    s.find("  hotel   california ")
    assert len(ytm.calls) == 3                                   # three lists, asked once
    assert S.clean_query('"Hotel California" by Eagles lyrics') == "Hotel California Eagles"


def test_youtube_music_broken_uses_youtube():
    def wide(prefix, q, n):
        assert prefix == "ytsearch"
        return [{"url": "https://www.youtube.com/watch?v=abc", "title": "Eagles - Hotel California", "duration": 391,
                 "channel": "Eagles"}]

    found = Searcher(FakeYTM(fail=KeyError("contents")), wide).find("hotel california")
    assert found.songs[0].source == "YouTube"


def test_no_internet_is_an_error():
    with pytest.raises(ConnectionError):
        Searcher(FakeYTM(fail=ConnectionError("Failed to resolve")), wide_none).find("hotel california")


def test_match_uses_title_artist_and_length():
    ytm = FakeYTM(songs=[song("Hotel California", "Eagles", 391, vid="a"),
                         song("Hotel California", "Gipsy Kings", 300, vid="b"),
                         song("Hotel California (2013 Remaster)", "Eagles", 600, vid="c")])
    s = Searcher(ytm, wide_none)
    got = s.match("Hotel California", "Eagles", 390)
    assert [x.url[-1] for x in got] == ["a"]
    assert s.match("Hotel California", "Eagles", 390, exclude={got[0].url}) == []


class Page:
    def __init__(self, text="", data=None, url=""):
        self.text, self._data, self.url = text, data, url

    def json(self):
        return self._data


def test_spotify_apple_and_deezer_links(monkeypatch):
    ytm = FakeYTM(songs=[song("Hotel California - 2013 Remaster", "Eagles", 391, vid="eagles"),
                         song("Hotel California", "Cover Band", 391, vid="cover")])
    s = Searcher(ytm, wide_none)
    def player(entity):                                 # the page of Spotify's small player
        data = {"props": {"pageProps": {"state": {"data": {"entity": entity}}}}}
        return Page(f'<html><script id="__NEXT_DATA__" type="application/json">{json.dumps(data)}</script></html>')

    pages = {
        "https://open.spotify.com/embed/track/40riOy7x9W7GXjyGp4pjAv": player(
            {"type": "track", "title": "Hotel California - 2013 Remaster", "artists": [{"name": "Eagles"}], "duration": 391000}),
        "https://open.spotify.com/embed/album/2widuo17g5CEC66IbzveRu": player(
            {"type": "album", "title": "Hotel California", "trackList": [{"title": "Hotel California", "subtitle": "Eagles", "duration": 391000}]}),
        "https://open.spotify.com/embed/track/other": Page("<html>another form</html>"),
        "https://open.spotify.com/oembed?url=https://open.spotify.com/track/other": Page(data={"title": "Hotel California - 2013 Remaster"}),
        "https://spoti.fi/xyz": Page('<a href="https://open.spotify.com/track/40riOy7x9W7GXjyGp4pjAv?si=1">open</a>', url="https://spoti.fi/xyz"),
        "https://itunes.apple.com/lookup?id=635770202": Page(data={"results": [
            {"wrapperType": "track", "trackName": "Hotel California", "artistName": "Eagles", "trackTimeMillis": 391000}]}),
        "https://api.deezer.com/track/3135556": Page(data={"title": "Hotel California", "duration": 391,
                                                           "artist": {"name": "Eagles"}}),
        "https://spotify.link/abc": Page(url="https://open.spotify.com/track/40riOy7x9W7GXjyGp4pjAv?si=1"),
    }
    monkeypatch.setattr(S, "_get", lambda url, **kw: pages[url])
    for link in ("https://open.spotify.com/track/40riOy7x9W7GXjyGp4pjAv?si=x",
                 "https://open.spotify.com/intl-de/track/40riOy7x9W7GXjyGp4pjAv?si=x",
                 "open.spotify.com/track/40riOy7x9W7GXjyGp4pjAv",
                 "Listen to this: https://open.spotify.com/track/40riOy7x9W7GXjyGp4pjAv?si=x",
                 "https://open.spotify.com/album/2widuo17g5CEC66IbzveRu",
                 "https://open.spotify.com/track/other",
                 "https://spoti.fi/xyz",
                 "spotify:track:40riOy7x9W7GXjyGp4pjAv",
                 "https://spotify.link/abc",
                 "https://music.apple.com/us/album/hotel-california/635770080?i=635770202",
                 "https://www.deezer.com/en/track/3135556"):
        assert S.looks_like_url(link), link
        got = S.song_from_url(link, s)
        assert got.artist == "Eagles", link


def test_spotify_podcast_is_refused(monkeypatch):
    with pytest.raises(ValueError, match="not a song"):
        S.song_from_url("https://open.spotify.com/episode/abc", Searcher(FakeYTM(), wide_none))


def test_download_problems_in_one_word():
    from songtomidi.download import PROBLEMS, problem

    assert problem(Exception("ERROR: Sign in to confirm you’re not a bot")) == "blocked"
    assert problem(Exception("Sign in to confirm your age")) == "age"
    assert problem(Exception("Video unavailable. This video is private")) == "gone"
    assert problem(Exception("The uploader has not made this video available in your country")) == "region"
    assert problem(Exception("[Errno 28] No space left on device")) == "disk"
    assert problem(Exception("<urlopen error [Errno -3] Temporary failure in name resolution>")) == "network"
    assert problem(Exception("something new")) == "other"
    for msg, hint in PROBLEMS.values():
        assert "!" not in msg + hint and "n't" not in msg + hint


class FakeState:
    def __init__(self):
        self.stop_requested = False
        self.song_seconds = None
        self._step = type("Step", (), {"phase": "", "detail": "", "progress": None})()

    def step(self, key):
        return self._step

    def check_stop(self):
        pass


def test_failed_download_uses_another_copy(monkeypatch, tmp_path: Path):
    from songtomidi import download as D
    from songtomidi import pipeline as P

    tried = []

    def fake_download(url, folder, progress, name="original"):
        tried.append((url, name))
        if "blocked" in url:
            raise Exception("ERROR: Sign in to confirm you’re not a bot")
        return D.Downloaded(str(tmp_path / f"{name}.webm"), "opus", 135.0, 1000)

    class Other:
        def match(self, title, artist, seconds, exclude=(), wide=False):
            assert wide and "https://music.youtube.com/watch?v=blocked" in exclude
            return [Song(title, artist, "", 200, "https://music.youtube.com/watch?v=blocked2", source="YouTube Music"),
                    Song(title, artist, "", 200, "https://soundcloud.com/x/y", kind="SoundCloud", source="SoundCloud")]

    monkeypatch.setattr("songtomidi.search.Searcher", Other)
    monkeypatch.setattr(D, "download", fake_download)
    monkeypatch.setattr(P, "_to_wav", lambda original, wav: 200.0)
    s = Song("Song", "Artist", "", 200, "https://music.youtube.com/watch?v=blocked")
    got, used, note = P._download_some_copy(FakeState(), s, tmp_path, lambda *a: None, "song.wav")
    assert used.source == "SoundCloud" and "SoundCloud" in note
    assert [n for _, n in tried] == ["original", "original-1", "original-2"]


def test_half_a_song_is_no_song(monkeypatch, tmp_path: Path):
    """A file with its end missing: the same address again, then another copy (owner, 2026-12-26: "accurate song downloads")."""
    from songtomidi import download as D
    from songtomidi import pipeline as P

    tried = []

    class Other:
        def match(self, title, artist, seconds, exclude=(), wide=False):
            return [Song(title, artist, "", 200, "https://x/2", source="YouTube")]

    monkeypatch.setattr("songtomidi.search.Searcher", Other)
    monkeypatch.setattr(D, "download",
                        lambda url, folder, progress, name="original": tried.append(name) or D.Downloaded(name, "opus", 135.0, 9, 200.0))
    monkeypatch.setattr(P, "_to_wav", lambda original, wav: 100.0 if "again" in original or original == "original" else 199.0)
    got, used, _ = P._download_some_copy(FakeState(), Song("Song", "Artist", "", 200, "https://x/1"), tmp_path, lambda *a: None, "song.wav")
    assert tried == ["original", "original-again", "original-1"] and used.url == "https://x/2"


def test_another_copy_is_the_same_recording():
    """The length decides, a live or karaoke copy is another recording, and "- 2019 Mix" or "(feat. X)" does not hide the song."""
    row = lambda title, url, seconds, kind="Song": (Song(title, "Band", "", seconds, url, kind=kind, source="YouTube Music"), 0)
    rows = [row("Yellow (Live in Rome)", "live", 267), row("Yellow (Karaoke Version)", "karaoke", 267), row("Yellow", "far", 275),
            row("Yellow", "near", 268), row("Yellow", "gone", 267)]
    s = Searcher(None, None)
    s.find = lambda q, limit, versions, without: s._rank(q, rows, limit, without=without)
    got = lambda title, seconds, **more: [x.url for x in s.match(title, "Band", seconds, **more)]
    assert got("Yellow (feat. X) - 2019 Mix", 267, exclude={"gone"}) == ["near", "far"]
    assert got("Yellow", 200) == [] and got("Yellow - Live", 267) == ["live"]
    assert S._closest(s, "Yellow", "Band", 267.0, "Spotify").url in ("near", "gone")          # 1 s apart: one recording


def test_no_internet_does_not_try_other_copies(monkeypatch, tmp_path: Path):
    from songtomidi import download as D
    from songtomidi import pipeline as P

    def fake_download(url, folder, progress, name="original"):
        raise Exception("Temporary failure in name resolution")

    class Other:
        def match(self, *a, **kw):
            raise AssertionError("no search without internet")

    monkeypatch.setattr("songtomidi.search.Searcher", Other)
    monkeypatch.setattr(D, "download", fake_download)
    with pytest.raises(P.FriendlyError, match="internet connection"):
        P._download_some_copy(FakeState(), Song("A", "B", "", 200, "https://x/y"), tmp_path, lambda *a: None, "song.wav")


def test_no_other_copy_gives_a_clear_message(monkeypatch, tmp_path: Path):
    from songtomidi import download as D
    from songtomidi import pipeline as P

    def fake_download(url, folder, progress, name="original"):
        raise Exception("Video unavailable")

    class Other:
        def match(self, *a, **kw):
            return []

    monkeypatch.setattr("songtomidi.search.Searcher", Other)
    monkeypatch.setattr(D, "download", fake_download)
    with pytest.raises(P.FriendlyError, match="not available any more") as e:
        P._download_some_copy(FakeState(), Song("A", "B", "", 200, "https://x/y"), tmp_path, lambda *a: None, "song.wav")
    assert "open an audio file" in e.value.hint


def test_download_options_choose_the_best_stream(monkeypatch, tmp_path: Path):
    from songtomidi import download as D

    monkeypatch.setattr(D, "cookies_file", lambda: None)
    opts = D.options(str(tmp_path), "original", lambda d: None)
    assert opts["format_sort"][:2] == ["lang", "quality"] and "drc" in opts["format"]
    assert "deno" in opts["js_runtimes"] and "cookiefile" not in opts
    assert opts["max_filesize"] == D.MAX_BYTES and opts["playlist_items"] == "1" and not opts["enable_file_urls"]
    assert D.options(str(tmp_path), "original", lambda d: None, "/tmp/c.txt")["cookiefile"] == "/tmp/c.txt"
    user = tmp_path / "cookies.txt"
    user.write_text("# Netscape HTTP Cookie File\n")
    monkeypatch.setattr(D, "cookies_file", lambda: str(user))
    with D.private_cookies(str(tmp_path)) as copy:            # yt-dlp writes back to a copy, never to the user's file
        assert copy != str(user) and open(copy).read() == user.read_text()
        if os.name != "nt":
            assert os.stat(copy).st_mode & 0o077 == 0
    assert not os.path.exists(copy) and user.exists()
    assert D.refuse_live({"is_live": True}) and not D.refuse_live({"duration": 200})


def test_window_search_quick_then_wide(tmp_path: Path):
    from songtomidi.gui import server as srv
    from songtomidi.hardware import Hardware
    from songtomidi.settings import Settings

    ytm = FakeYTM(songs=[song("Thunder", "Imagine Dragons")],
                  videos=[song("Rats Song - Jerma985", "Schmerbe", 17, rtype="video")], suggestions=["rats song"])
    b = srv.Backend(str(tmp_path / "log"), settings=Settings(tmp_path / "s.json"), searcher=Searcher(ytm, wide_none),
                    detect=lambda: Hardware("cpu", "4 cores", None))
    quick = b.search("jerma rats")
    assert quick["songs"][0]["kind"] == "Video" and not quick["weak"] and not quick["wide"]
    none = b.search("qwzxv plorkington", wide=True)
    assert none["songs"] == [] and none["wide"] and none["suggestions"] == ["rats song"]

    b.searcher = Searcher(FakeYTM(fail=ConnectionError("Failed to resolve")), wide_none)
    with pytest.raises(srv.ApiError, match="cannot reach the internet"):
        b.search("hotel california")
    b.searcher = Searcher(FakeYTM(fail=KeyError("contents")), lambda *a: (_ for _ in ()).throw(KeyError("x")))
    with pytest.raises(srv.ApiError, match="YouTube Music did not answer"):
        b.search("hotel california")


def test_wide_search_does_not_wait_for_soundcloud():
    gate = threading.Event()

    def wide(prefix, q, n):
        if prefix == "scsearch":
            gate.wait(5)
            return [{"webpage_url": "https://soundcloud.com/a/c", "title": "Garage demo", "duration": 241,
                     "uploader": "Local Band"}]
        return [{"url": "https://www.youtube.com/watch?v=abc", "title": "Garage demo", "duration": 200,
                 "channel": "Local Band"}]

    s = Searcher(FakeYTM(), wide)
    first = s.find_wide("garage demo", patience=0.05)
    assert first.pending and [x.source for x in first.songs] == ["YouTube"]
    gate.set()
    second = s.find_wide("garage demo", patience=2)
    assert not second.pending and {x.source for x in second.songs} == {"YouTube", "SoundCloud"}


def _suggest_item(title, info, album=None, vid="abcdefghijk", vtype="MUSIC_VIDEO_TYPE_ATV", page=None):
    cols = [{"musicResponsiveListItemFlexColumnRenderer": {"text": {"runs": [{"text": title}]}}},
            {"musicResponsiveListItemFlexColumnRenderer": {"text": {"runs": [{"text": t} for t in info]}}}]
    if album is not None:
        cols.append({"musicResponsiveListItemFlexColumnRenderer": {"text": {"runs": [{"text": album}]}}})
    nav = ({"browseEndpoint": {"browseEndpointContextSupportedConfigs": {"x": {"pageType": page}}}} if page else
           {"watchEndpoint": {"videoId": vid, "watchEndpointMusicSupportedConfigs": {
               "watchEndpointMusicConfig": {"musicVideoType": vtype}}}})
    thumbs = {"musicThumbnailRenderer": {"thumbnail": {"thumbnails": [
        {"url": "https://lh3.googleusercontent.com/a=w60-h60"}]}}}
    return {"musicResponsiveListItemRenderer": {"flexColumns": cols, "navigationEndpoint": nav, "thumbnail": thumbs}}


def _suggest_answer(*items):
    return {"contents": [{"searchSuggestionsSectionRenderer": {"contents": [
                {"searchSuggestionRenderer": {"suggestion": {"runs": [{"text": "hotel california"}]}}}]}},
            {"searchSuggestionsSectionRenderer": {"contents": list(items)}}]}


def test_the_quick_list_reads_the_songs_under_the_search_field():
    from songtomidi.search import _quick_songs

    raw = _suggest_answer(
        _suggest_item("Hotel California", ["Song", " • ", "Eagles", " • ", "1B plays"], "Legacy", vid="BciS5krYL80"),
        _suggest_item("Chicago Freestyle", ["Song", " • ", "Drake", " & ", "Giveon", " • ", "370M plays"], "Dark Lane"),
        _suggest_item("Rats Song - Jerma985", ["Video", " • ", "469K views"], "", vid="cZH_jDIjWV4",
                      vtype="MUSIC_VIDEO_TYPE_UGC"),
        _suggest_item("Eagles", ["Artist"], page="MUSIC_PAGE_TYPE_ARTIST"),
        _suggest_item("Hell Freezes Over", ["Album", " • ", "Eagles", " • ", "1994"], page="MUSIC_PAGE_TYPE_ALBUM"),
        _suggest_item("Bad id", ["Song", " • ", "X"], vid="not an id"))
    songs = _quick_songs(raw)
    assert [(s.title, s.artist, s.kind, s.seconds) for s in songs] == [
        ("Hotel California", "Eagles", "Song", None), ("Chicago Freestyle", "Drake, Giveon", "Song", None),
        ("Rats Song - Jerma985", "", "Video", None)]
    assert songs[0].url == "https://music.youtube.com/watch?v=BciS5krYL80" and songs[0].album == "Legacy"
    assert songs[0].plays == 1_000_000_000 and songs[0].thumb.endswith("w240-h240") and songs[0].official
    assert not songs[2].official
    assert _quick_songs({"contents": "changed"}) == [] and _quick_songs(None) == []


def test_the_quick_search_asks_once_and_keeps_the_answer():
    class QuickYTM(FakeYTM):
        def _send_request(self, endpoint, body):
            self.calls.append((endpoint, body["input"]))
            return _suggest_answer(_suggest_item("Hotel California", ["Song", " • ", "Eagles"], "Hotel California"))

    ytm = QuickYTM()
    s = Searcher(ytm, wide_none)
    found = s.quick("hotel cali")
    assert [x.title for x in found.songs] == ["Hotel California"] and not found.weak
    s.quick("Hotel  Cali")
    assert ytm.calls == [("music/get_search_suggestions", "hotel cali")]
    assert Searcher(FakeYTM(), wide_none).quick("hotel").songs == []      # no quick list: the full search follows


def test_a_pasted_link_to_this_computer_or_the_local_network_is_not_opened():
    from songtomidi import netguard as N

    def resolver(ip):
        return lambda host, port, type=0: [(2, 1, 6, "", (ip, port))]

    for ip in ("127.0.0.1", "192.168.1.1", "10.0.0.5", "169.254.169.254", "100.64.0.1", "::1", "fe80::1",
               "::ffff:192.168.0.1", "0.0.0.0"):
        with pytest.raises(N.Blocked):
            N.check_url("http://router.example/", resolver(ip))
    assert N.check_url("https://music.example/x", resolver("142.250.1.1"))
    for bad in ("file:///etc/passwd", "ftp://x.example/", "https://"):
        with pytest.raises(N.Blocked):
            N.check_url(bad, resolver("142.250.1.1"))


def test_a_page_is_read_with_a_limit_and_each_redirect_is_checked():
    from songtomidi import netguard as N

    class Answer:
        def __init__(self, status, headers=None, body=b""):
            self.status_code, self.headers, self.body = status, headers or {}, body
            self.is_redirect, self.encoding = status in (301, 302), "utf-8"

        def raise_for_status(self):
            pass

        def iter_content(self, n):
            for i in range(0, len(self.body), n):
                yield self.body[i:i + n]

        def close(self):
            pass

    pages = {"https://a.example/": Answer(302, {"Location": "https://b.example/song"}),
             "https://b.example/song": Answer(200, body=b"<title>Song</title>"),
             "https://c.example/": Answer(302, {"Location": "http://127.0.0.1:8080/admin"}),
             "https://d.example/": Answer(200, body=b"x" * (N.MAX_PAGE + 1))}
    session = type("S", (), {"get": lambda self, url, **kw: pages[url]})()
    ips = {"127.0.0.1": "127.0.0.1"}
    resolve = lambda host, port, type=0: [(2, 1, 6, "", (ips.get(host, "142.250.1.1"), port))]
    page = N.get_page("https://a.example/", {}, 5, session=session, resolve=resolve)
    assert page.url == "https://b.example/song" and page.text == "<title>Song</title>"
    with pytest.raises(N.Blocked):
        N.get_page("https://c.example/", {}, 5, session=session, resolve=resolve)
    with pytest.raises(N.Blocked, match="too large"):
        N.get_page("https://d.example/", {}, 5, session=session, resolve=resolve)


def test_a_download_that_is_too_large_or_live_has_its_own_message():
    from songtomidi import download as D

    assert D.problem(D.TooLarge("The download is larger than 1.5 GB.")) == "large"
    assert D.problem(ValueError("SongToMIDI cannot use a live stream.")) == "live"
    assert "large" in D.PROBLEMS and "live" in D.PROBLEMS


def test_a_file_path_is_never_sent_to_the_search():
    for path in ("/home/me/Music/so", "C:\\Users\\Mike\\Mus", "~/Music", "..\\a", "file:///x", "%USERPROFILE%\\x"):
        assert S.looks_like_path(path) and S.clean_query(path) == ""
    for words in ("AC/DC Thunderstruck", "24/7 song", "Snowman Sia"):
        assert not S.looks_like_path(words) and S.clean_query(words)
    assert Searcher(FakeYTM(), wide_none).find("/home/me/Music/my song").songs == []


def test_a_vpn_with_fake_addresses_and_a_proxy_do_not_block_links(monkeypatch):
    import socket

    from songtomidi import netguard as N

    fake = lambda host, port, type=0: [(2, 1, 6, "", ("198.18.0.7", port))]
    assert N.check_url("https://bandcamp.example/track/x", fake)
    local = lambda host, port, type=0: [(2, 1, 6, "", ("10.0.0.1", port))]
    assert N.check_url("https://open.spotify.com/track/x", local)            # a fixed service: no address check

    def nowhere(host, port, type=0):
        raise socket.gaierror("no name")

    import os

    for name in list(os.environ):
        if name.lower().endswith("_proxy"):
            monkeypatch.delenv(name)
    with pytest.raises(ConnectionError):
        N.check_url("https://music.example/x", nowhere)
    monkeypatch.setenv("https_proxy", "http://proxy.example:8080")
    assert N.check_url("https://music.example/x", nowhere)                  # the proxy finds the host
    assert N.Page("u", "é".encode(), "foo-bar").text == "é"              # an unknown character set


# ---- the search while the user types ------------------------------------------------------------------------------

def _runs(*texts):
    return {"text": {"runs": [{"text": t} for t in texts]}}


def _item(cols, vid=None):
    nav = {"watchEndpoint": {"videoId": vid}} if vid else {"browseEndpoint": {"browseEndpointContextSupportedConfigs": {
        "browseEndpointContextMusicConfig": {"pageType": "MUSIC_PAGE_TYPE_ARTIST"}}}}
    return {"musicResponsiveListItemRenderer": {"navigationEndpoint": nav, "flexColumns": [
        {"musicResponsiveListItemFlexColumnRenderer": c} for c in cols]}}


def _song_item(title, artist, plays, vid):
    return _item([_runs(title), _runs("Song", " • ", artist, " • ", f"{plays} plays")], vid)


class TypingYTM(FakeYTM):
    """YouTube Music's search field (completed words, then songs or artists) and a list of songs for each search."""

    def __init__(self, texts, items, songs, lengths=()):
        super().__init__()
        self.texts, self.items, self.by_words, self.lengths = texts, items, songs, dict(lengths)

    def _send_request(self, endpoint, body):
        if endpoint == "music/get_queue":
            return {"queueDatas": [{"content": {"playlistPanelVideoRenderer": {
                "videoId": v, "lengthText": {"runs": [{"text": self.lengths[v]}]}}}}
                for v in body["videoIds"] if v in self.lengths]}
        texts = [{"searchSuggestionRenderer": {"suggestion": {"runs": [{"text": t}]}}} for t in self.texts]
        return {"contents": [{"searchSuggestionsSectionRenderer": {"contents": x}} for x in (texts, self.items)]}

    def search(self, q, filter=None, limit=20):
        super().search(q, filter, limit)
        return self.by_words.get(q, []) if filter == "songs" else []


def test_an_unfinished_word_finds_the_song_that_people_mean():
    yellow = song("Yellow", "Coldplay", 267, vid="yellow00001", views="2.5B")
    ytm = TypingYTM(["yella beezy", "yellow coldplay", "yellow submarine"],
                    [_item([_runs("Yella Beezy"), _runs("2M monthly audience")]),
                     _song_item("Yellow", "Coldplay", "2.5B", "yellow00001"),
                     _song_item("Yellow (Sped Up Version)", "Coldplay", "90M", "yellowfast1"),
                     _song_item("Yellow Submarine", "The Beatles", "185M", "yellowsub01")],
                    {"yellow coldplay": [yellow, song("Yell", "Nobody", views="120"),
                                         song("Yellow", "Cover Band", views="9K"),
                                         song("Bodak Yellow", "Cardi B", views="1.5B")]},
                    {"yellow00001": "4:27", "yellowsub01": "2:39"})
    s = Searcher(ytm, wide_none)
    quick = s.quick("yell")
    assert [x.title for x in quick.songs] == ["Yellow", "Yellow Submarine"] and quick.artist == ""
    found = s.find("yell")
    assert [x.title for x in found.songs] == ["Yellow", "Yellow Submarine", "Bodak Yellow", "Yellow (Sped Up Version)"]
    # The quick rows in place, then more. A song that has exactly the typed title stays, below the known ones; a cover
    # with few plays goes.
    assert [x.length for x in found.songs[:2]] == ["4:27", "2:39"]
    assert "yell" not in {q for q, _ in ytm.calls}                        # not the unfinished word
    assert {f for _, f in ytm.calls} == {"songs"}                         # a good answer: no more lists are needed


def test_an_artist_name_gives_the_best_known_songs():
    ytm = TypingYTM(["queen", "queen butterfly"], [_item([_runs("Queen"), _runs("153M monthly audience")])],
                    {"Queen": [song("Killer Queen", "Queen", views="391M"), song("Bohemian Rhapsody", "Queen", views="2.7B"),
                               song("Queen", "Somebody", views="300M"), song("Radio Ga Ga", "Queen", views="478M")]})
    found = Searcher(ytm, wide_none).find("queen")
    assert found.artist == "Queen" and found.songs[0].title == "Bohemian Rhapsody"
    assert {x.artist for x in found.songs[:3]} == {"Queen"}


def test_a_rare_song_is_found_when_the_words_name_it():
    ytm = TypingYTM(["yell nobody"], [_song_item("Yellow", "Coldplay", "2.5B", "yellow00001")],
                    {"yell nobody": [song("Yell", "Nobody", views="120")]})
    assert Searcher(ytm, wide_none).find("yell nobody").songs[0].artist == "Nobody"


def test_an_incomplete_answer_is_not_kept():
    """A list of YouTube Music, or SoundCloud, did not answer: the next search for the same words asks again."""
    answers = []

    class Flaky(FakeYTM):
        def search(self, q, filter=None, limit=20):
            answers.append(filter)
            if filter == "songs" and answers.count("songs") == 1:
                raise RuntimeError("HTTP 500")
            return super().search(q, filter, limit)

    s = Searcher(Flaky(), wide_none)
    s.find("hotel california")
    n = len(answers)
    s.find("hotel california")
    assert len(answers) > n
    n = len(answers)
    s.find("hotel california")
    assert len(answers) == n                                                 # complete now: kept


def test_the_title_of_a_music_page(monkeypatch):
    from songtomidi import search as M

    asked = []
    monkeypatch.setattr(M, "_closest", lambda searcher, title, artist, seconds, where: asked.append(title))
    for title in ("Fleetwood Mac - Songbird", "Rock &amp; Roll | Shazam", "Dreams - Song by Fleetwood Mac"):
        monkeypatch.setattr(M, "_get", lambda url, title=title: types.SimpleNamespace(text=f"<title>{title}</title>"))
        M._song_from_page("https://example.com", None)
    assert asked == ["Fleetwood Mac - Songbird", "Rock & Roll", "Dreams"]


def test_a_link_to_a_channel_gives_a_song_or_a_message(monkeypatch):
    import sys

    from songtomidi import search as M

    lists = {"channel": {"_type": "playlist", "title": "Eagles", "entries": [{"url": "videos"}]},
             "videos": {"_type": "playlist", "title": "Eagles - Videos", "entries": [{"url": "one"}]},
             "one": {"title": "Hotel California", "uploader": "Eagles", "duration": 391, "webpage_url": "https://www.youtube.com/watch?v=x"},
             "loop": {"_type": "playlist", "entries": [{"url": "loop"}]}}

    class Ydl:
        def __init__(self, opts):
            assert opts["match_filter"] and opts["logger"]

        def __enter__(self):
            return self

        def __exit__(self, *a):
            pass

        def extract_info(self, url, download):
            return lists[url]

    monkeypatch.setitem(sys.modules, "yt_dlp", types.SimpleNamespace(YoutubeDL=Ydl))
    assert M._song_from_ydl("channel").title == "Hotel California"
    with pytest.raises(M.SongError, match="not a song"):
        M._song_from_ydl("loop")


def test_the_first_letters_give_the_most_played_songs_at_once(the_list):
    class Silent(FakeYTM):
        def _send_request(self, *a):
            raise AssertionError("one letter needs no request")

    titles = ["Yellow", "Yesterday", "You", "Yes", "Yeah!", "Young", "Your Song", "YMCA", "Yours", "Yell"]
    the_list += [known(5000, "Numb", "Young Band"), known(2500, "Hotel (Yard Version)", "Eagles")]
    the_list += [known(2000 - 100 * i, t, "Somebody") for i, t in enumerate(titles)]
    s = Searcher(Silent(fail=AssertionError("one letter needs no request")), wide_none)
    assert [x.title for x in s.quick("y").songs] == titles                  # a title with the letter; the most-played one first
    assert [x.title for x in s.find("Y").songs] == titles                   # the full search changes nothing
    assert s.quick("y").songs[0].seconds == 200


def test_the_songs_of_the_list_stay_when_youtube_music_does_not_answer(the_list):
    the_list += [known(1500, "Hotel California", "Eagles")]

    class Silent(FakeYTM):
        def _send_request(self, *a):
            raise OSError("403")

    found = Searcher(Silent(fail=OSError("403")), wide_none).find("hotel california")
    assert [x.artist for x in found.songs] == ["Eagles"] and found.partial and not found.weak


def test_the_order_is_the_number_of_plays(the_list):
    the_list += [known(3200, "Take On Me", "a-ha"), known(900, "Take On Me", "Other Band"), known(1500, "Taken", "One"),
                 known(700, "I Take Two", "Two"),
                 known(2700, "The Boxer", "Simon & Garfunkel")]
    s = Searcher(FakeYTM(), wide_none)
    assert [(x.title, x.artist) for x in s.quick("take").songs] == [("Take On Me", "a-ha"), ("Taken", "One"), ("Take On Me", "Other Band"),
                                                                     ("I Take Two", "Two")]
    assert [x.artist for x in s.quick("take on other").songs] == ["Other Band"]
    the_list += [known(1100, "Don't Stop Me Now", "Queen")]
    assert s.quick("dont st").songs[0].title == s.quick("don't st").songs[0].title == "Don't Stop Me Now"
    assert s.quick("boxer").songs[0].title == "The Boxer" and s.quick("garf").songs[0].title == "The Boxer"
    # a song that the list does not have comes in at its place
    ytm = TypingYTM(["take on me"], [], {"take on me": [song("Take It", "New", views="1.2B")], "take": []})
    assert [x.title for x in Searcher(ytm, wide_none).find("take").songs][:3] == ["Take On Me", "Taken", "Take It"]


def test_english_and_filipino_songs_come_first_and_songs_from_india_are_no_suggestions(the_list):
    """Owner, 2026-12-26."""
    the_list += [known(1400, "Khairiyat", "Arijit Singh", home="hi"), known(1300, "Killing Me Softly", "Fugees"),
                 known(900, "Kesariya", "Somebody", home="es"), known(300, "Kids", "MGMT"),
                 known(120, "Kundiman", "Silent Sanctuary", home="tl"), known(9000, "Kalinka", "Choir", home="ru")]
    s = Searcher(TypingYTM([], [], {"khai": [song("Khairiyat", "Arijit Singh", views="1.4B"), song("Khaite", "Other", views="12M")]}), wide_none)
    assert [x.title for x in s.quick("k").songs] == ["Killing Me Softly", "Kundiman", "Kids", "Kesariya", "Kalinka", "Khairiyat"]
    # from the internet: known by the name of the artist, or by the letters
    for title, artist, count in (("Tum Hi Ho", "Arijit Singh, Somebody", 1e5), ("\u0924\u0941\u092e", "X", 1e5), ("Yellow", "Coldplay", 1e9)):
        assert popular.of(S.Song(title, artist), 1e9) == count
    assert popular.counted(2e8, "tl") == 8e8 and popular.counted(9e8, "tl") == 9e8 and popular.counted(1e6, "ilo") == 5e7


def test_the_list_in_the_app(monkeypatch):
    monkeypatch.undo()
    rows, homes, never = popular._list()
    assert len(never) > 1000 and "arijit singh" in never and not set(homes.values()) & set(popular.NEVER)
    assert sum(h == "tl" for h in homes.values()) > 1000
    assert len(rows) > 10_000 and all(len(cells) == 7 and len(cells[1]) == 11 for *_, cells in rows)
    assert [r[0] for r in rows] == sorted((r[0] for r in rows), reverse=True)
    for letter in "abcdefghijklmnopqrstuvwxyz":
        songs = popular.find(letter, 10)
        assert len(songs) == 10 and songs[0].plays > 150e6, letter
        assert all(re.sub("^(the|a|an) ", "", S.fold(x.title)).startswith(letter) or S.fold(x.title).startswith(letter) for x in songs[:3]), letter
    for q, title, artist in (("yel", "Yellow", "Coldplay"), ("bohem", "Bohemian Rhapsody", "Queen"), ("hotel cal", "Hotel California", "Eagles"),
                             ("take on", "Take on Me", "a-ha"), ("ang huling el", "Ang Huling El Bimbo", "Eraserheads"),
                             ("wonderw", "Wonderwall", "Oasis"), ("billie je", "Billie Jean", "Michael Jackson")):
        best = popular.find(q, 1)[0]
        assert (S.fold(best.title), best.artist) == (S.fold(title), artist)
