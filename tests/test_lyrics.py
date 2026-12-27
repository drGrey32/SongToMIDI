"""The lyrics with chords (lyrics.py). All words in this file are invented."""
import copy

import numpy as np
import pytest
from test_history import finished, raw, show  # noqa: F401  (raw is a fixture)
from test_usb import watch
from test_yamaha import backend, save
from usb_keyboard import Instrument, Ports

from songtomidi import lyrics as L
from songtomidi import yamaha as Y
from songtomidi.gui.server import ApiError
from songtomidi.search import Song
from songtomidi.usb import TEXTS

WORDS = ["The river is running over the stones", "And nobody knows where it goes", "I follow it down to the harbour",
         "And wait for the wind to come home"]


def entry(id_=1, title="River Stones", artist="The Band", duration=30.0, lines=None, words=None, **more):
    """An entry of LRCLIB. lines: [(s, text)]. words: {s: [s of each piece]}, with a lyricsfile."""
    lines = lines or [(4.0 + 8 * i, w) for i, w in enumerate(WORDS)]
    e = {"id": id_, "trackName": title, "artistName": artist, "duration": duration, "hasWordSync": bool(words), "plainLyrics": "x",
         "syncedLyrics": "\n".join(f"[{int(t // 60):02d}:{t % 60:05.2f}] {x}" for t, x in lines)}
    if words:
        rows = "".join(f"  - text: \"{x}\"\n    start_ms: {int(t * 1000)}\n    end_ms: {int(t * 1000) + 6000}\n    words:\n" + "".join(
            f"      - text: \"{w}\"\n        start_ms: {int((t + a) * 1000)}\n" for w, a in zip(x.split(), words)) for t, x in lines)
        e["lyricsfile"] = "version: \"1.0\"\nlines:\n" + rows
    return {**e, **more}


def answers(*lists):
    asked = []

    def ask(words):
        asked.append(words)
        return lists[min(len(asked), len(lists)) - 1]
    ask.asked = asked
    return ask


def test_the_search_has_only_the_title_and_the_artist():
    ask = answers([entry()])
    L.find("River Stones (Official Video)", "The Band, Somebody", 30.0, ask)
    assert ask.asked == [{"track_name": "River Stones", "artist_name": "The Band"}, {"q": "River Stones The Band"}]
    assert L.HEADERS == {"User-Agent": "lyrics-client/1.0"}


def test_the_entry_of_this_recording_is_used():
    live = entry(2, duration=95.0, lines=[(20.0 + 9 * i, w) for i, w in enumerate(WORDS)])
    cover = entry(3, artist="Quite Another Singer")
    other = entry(4, title="Harbour Lights")
    got = L.find("River Stones", "The Band", 31.0, answers([cover, other, live, entry()]))
    assert got["length"] == 30.0 and got["lines"][0] == [4.0, WORDS[0]] and got["words"] == {}
    for nothing in ([], [cover], [entry(syncedLyrics=None)], ["x", None], [entry(syncedLyrics="[00:01.00] ♪")]):
        with pytest.raises(L.LyricsError, match="no lyrics"):
            L.find("River Stones", "The Band", 31.0, answers(nothing))
    with pytest.raises(L.LyricsError):
        L.find("(Official Video)", "", 31.0, answers([]))


def test_the_times_of_the_words_come_from_each_entry_that_has_them():
    at = [0.0, 0.4, 1.0, 1.5, 2.5, 3.0, 3.4]
    got = L.find("River Stones", "The Band", 30.0, answers([entry(), entry(2, words=at)]))
    assert got["words"][L.fold(WORDS[0])] == at and got["lines"][1] == [10.0, ""]                      # the end of the first line
    # only a longer version has them: the lines of this recording, with its words
    far = L.find("River Stones", "The Band", 30.0, answers([entry(), entry(2, duration=95.0, words=at, lines=[(50.0, WORDS[0])])]))
    assert far["lines"][0] == [4.0, WORDS[0]] and far["words"] == {L.fold(WORDS[0]): at}
    # one word in two pieces: the first piece counts
    assert L._words("lines:\n  - text: run away\n    words:\n      - {text: run, start_ms: 100}\n      - {text: a, start_ms: 300}\n"
                    "      - {text: way, start_ms: 700}\n    end_ms: 900") == [(0.1, "run away", [0.0, 0.2]), (0.9, "", [])]
    for bad in ("lines: 3", "a: [", "lines:\n  - text: x\n    words: [{text: y}]", "", "lines:\n  - 5"):
        assert L._words(bad) == []


def test_a_second_question_without_an_answer_keeps_the_first_answer():
    asked = []

    def ask(words):
        asked.append(words)
        if len(asked) > 1:
            raise L.LyricsError("LRCLIB does not answer.")
        return [entry()]
    assert L.find("River Stones", "The Band", 30.0, ask) and len(asked) == 2
    with pytest.raises(L.LyricsError, match="does not answer"):                # nothing is known: the user reads why
        L.find("River Stones", "The Band", 30.0, ask)


def test_the_lines_of_an_lrc_text():
    assert L._lines("[ar: x]\n[00:05.50][01:00.00] Oh <00:05.70> river\n[00:09]\n[00:07.1] ♪\nwords") == [
        (5.5, "Oh river"), (7.1, ""), (9.0, ""), (60.0, "Oh river")]


def test_the_video_starts_later_than_the_record():
    rng = np.random.default_rng(1)
    lines = [(4.0 + 7 * i + float(rng.uniform(-1, 1)), WORDS[i % 4]) for i in range(24)]
    found = {"lines": lines, "words": {}, "length": 180.0}
    sung = [(t + 6.4 + k * 0.45, t + 6.8 + k * 0.45, 60, 90) for t, w in lines for k in range(sum(map(L.syllables, w.split())))]
    rows = L.timed(found, sung, 190.0)
    assert [r["times"][0] for r in rows] == pytest.approx([t + 6.4 for t, _ in lines], abs=0.1)
    # each word starts on the note of its first syllable
    want = np.cumsum([0, *[L.syllables(w) for w in WORDS[0].split()]])[:-1] * 0.45
    assert np.array(rows[0]["times"]) - rows[0]["times"][0] == pytest.approx(want, abs=0.06)
    # no notes: the times of the lyrics
    assert L.timed(found, [], 180.0)[0]["times"][0] == pytest.approx(lines[0][0])


def test_syllables():
    known = {"the": 1, "river": 2, "stones": 1, "running": 2, "home": 1, "walked": 1, "wanted": 2, "table": 2, "Ärger": 2, "I'm": 1, "夜": 1}
    assert {w: L.syllables(w) for w in known} == known


def singing(raw):  # noqa: F811
    """The song of the tests with a singer: each line starts on a bar line, and one word on each beat."""
    out = copy.deepcopy(raw)
    beats, bars = out["beats"], out["lines"]
    a = next(p[0] for p in out["phrases"] if p[2] == "A")
    lines = [(beats[bars[a + 2 * k]], " ".join(f"word{j}" for j in range(6))) for k in range(4)]
    out["tracks"].append({"id": 99, "name": "Vocals", "stem": "vocals", "drums": False, "program": 54, "part": "", "kinds": [],
                          "notes": [[beats[bars[a + 2 * k] + j], beats[bars[a + 2 * k] + j] + 0.3, 60, 90] for k in range(4) for j in range(6)]})
    return out, a, {"lines": lines, "words": {L.fold(lines[0][1]): [beats[bars[a] + j] - beats[bars[a]] for j in range(6)]}, "length": out["seconds"]}


def test_a_chord_is_above_the_word_where_it_starts(raw):  # noqa: F811
    song, a, found = singing(raw)
    page = L.sheet(song, {}, found)
    part = next(p for p in page["parts"] if any("cells" in x for x in p["lines"]))
    first = next(x for x in part["lines"] if "cells" in x)["cells"]
    names = Y.beat_chords(song, 0)
    here = song["lines"][a]
    assert first[0][0] == names[here] and first[0][1].startswith("word0")
    change = next(j for j in range(1, 6) if names[here + j] != names[here])
    assert next(c for c in first if c[0] == names[here + change])[1].startswith(f"word{change}")
    assert " ".join(w for _, w in first).split() == [f"word{j}" for j in range(6)]
    assert page["parts"][0]["name"] == "Intro" and all("bars" in x for x in page["parts"][0]["lines"])             # no words: bars of chords
    assert all(len(x["bars"]) <= L.BARS for p in page["parts"] for x in p["lines"] if "bars" in x)
    # another key on the style page: the chords go with it
    up = L.sheet(song, {"shift": 2}, found)
    assert up["key"] != page["key"] and up["parts"][0]["lines"] != page["parts"][0]["lines"]
    assert L.sheet({**song, "roles": {}}, {}, found)["parts"][1]["name"].startswith("Part ")


def test_the_text_fits_on_the_display_of_the_keyboard():
    page = {"title": "Ärger & “Ruhm”", "artist": "Bjørn", "key": "G major", "time": "4/4", "tempo": 96, "parts": [
        {"name": "Verse", "lines": [
            {"cells": [["", "Oh "], ["G", "the river is "], ["D/F♯", "I "], ["Em7", "am "],
                       ["C", "running over all of the stones and away"], ["G", ""]]},
            {"bars": [["G"], ["D", "C"], []]}]}]}
    text = L.text(page)
    assert text.startswith("Ärger & “Ruhm” - Bjørn\r\nG major, 4/4, tempo 96\r\n\r\n[Verse]\r\n") and "| G | D C | N.C. |\r\n" in text
    rows = text.split("\r\n")
    assert max(map(len, rows)) <= L.WIDTH
    over, under = rows[4], rows[5]
    for chord, words in (("G", "the river"), ("D/F♯", "I "), ("Em7", "am")):
        assert under[over.index(chord):].startswith(words)
    assert rows[7] == "of the stones and away" and rows[6].index("G") == 23         # the rest of the line goes on under it, and its chord too
    plain = L.text(page, plain=True)
    assert plain.isascii() and plain.startswith('Arger & "Ruhm" - Bjorn') and "D/F#" in plain
    assert [len(x) for x in plain.split("\r\n")][4:] == [len(x) for x in rows][4:]


# ---- the window ------------------------------------------------------------------------------------------------------------

def window(tmp_path, monkeypatch, raw, got, instrument=None):  # noqa: F811
    song, _, found = singing(raw)
    asked = []

    def find(title, artist, seconds):
        asked.append((title, artist, seconds))
        if isinstance(got, Exception):
            raise got
        return found
    monkeypatch.setattr(L, "find", find)
    b = backend(tmp_path, monkeypatch, song)
    b.usb = watch(Ports(instrument)) if instrument else None
    show(b, finished(tmp_path, song), Song("Dreams", "Band", "", 30.0, "https://youtu.be/1"))
    return b, asked


def state(b):
    return next(f for f in b.snapshot([])["final"]["files"] if f["kind"] == "lyrics")


def test_the_window_asks_only_when_the_user_wants_the_lyrics(tmp_path, monkeypatch, raw):  # noqa: F811
    b, asked = window(tmp_path, monkeypatch, raw, None)
    assert state(b) == {"kind": "lyrics", "name": "", "folder": "", "sent": False} and asked == []
    page = b.lyrics_sheet({"shift": 0})
    assert page["title"] == "Tést song" and len(asked) == 1 and asked[0][:2] == ("Dreams", "Band")
    out = tmp_path / "Music"
    name = save(b, out, "lyrics")["lyrics"]
    assert name.endswith(" - lyrics and chords.txt") and (out / name).read_bytes().decode() == L.text(page) and state(b)["name"] == name
    b.yamaha_choice_keep({"shift": 2})                                              # another key: the file is old
    assert state(b)["name"] == ""
    sid = b.entry
    show(b, finished(tmp_path, raw, "Other"), Song("Other", "", "", 3.0, "https://y"))
    b.lyrics = None
    b.history_open(sid)
    assert b.lyrics_sheet()["key"] != page["key"] and len(asked) == 1               # the history has the words: no second question


def test_no_lyrics_for_a_song(tmp_path, monkeypatch, raw):  # noqa: F811
    b, _ = window(tmp_path, monkeypatch, raw, L.LyricsError(L.NONE))
    with pytest.raises(ApiError, match="no lyrics") as e:
        b.lyrics_sheet({})
    assert e.value.code == "lyrics"
    got = b.save({"kinds": ["lyrics", "app"], "folder": str(tmp_path)})
    assert got["problem"] == "" and "lyrics" not in {f["kind"] for f in got["files"]}                  # the user knows it already
    assert [f["kind"] for f in got["files"] if f["name"]] == ["app"]


def test_the_lyrics_go_to_the_keyboard(tmp_path, monkeypatch, raw):  # noqa: F811
    k = Instrument()
    b, _ = window(tmp_path, monkeypatch, raw, None, k)
    r = b.keyboard_send({"kind": "lyrics"})
    assert r["name"].endswith(".txt") and k.files[TEXTS + r["name"].encode()] == L.text(b.lyrics_sheet(), plain=True).encode("ascii")
    files = {f["kind"]: f for f in r["files"]}
    assert files["lyrics"]["sent"] and not files["style"]["sent"]
    r = b.keyboard_send({})
    assert all(f["sent"] for f in r["files"] if f["kind"] in ("style", "lyrics"))
    sid = b.entry
    show(b, finished(tmp_path, raw, "Other"), Song("Other", "", "", 3.0, "https://y"))
    b.history_open(sid)
    assert state(b)["sent"]
    old = Instrument()
    del old.files[rb"0:\TEXT"]
    b.usb = watch(Ports(old))
    with pytest.raises(ApiError, match="no folder"):
        b.keyboard_send({"kind": "lyrics"})
