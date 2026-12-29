"""The last songs (history.py): a result opens again with its edits, its sound and its files."""
import json
import os

import mido
import numpy as np
import pytest
from test_yamaha import Done, backend, raw_of, save

from songtomidi.history import KEEP, History
from songtomidi.search import Song
from songtomidi.yamaha import PLAN


def finished(tmp_path, raw, name="Song", sound=True, score=None):
    """A finished conversion: its result is in the cache folder (pipeline._keep)."""
    import soundfile as sf

    results = tmp_path / "cache" / "results"
    out = results / f"{len(list(results.glob('*')))}{name}"
    out.mkdir(parents=True)
    mid = mido.MidiFile()
    mid.tracks.append(mido.MidiTrack([mido.MetaMessage("track_name", name=name)]))
    mid.save(out / "song.mid")
    raw = json.loads(json.dumps(raw))
    kept = {"folder": str(out), "midi": "song.mid", "files": {}, "parts": {}, "song": "", "shift": 0.0}
    if sound:
        t = np.arange(44100 * 4) / 44100
        for k, f in (("drums", 200), ("bass", 100)):
            sf.write(out / f"{k}.ogg", 0.2 * np.sin(2 * np.pi * f * t)[:, None].repeat(2, 1), 44100, format="OGG", subtype="VORBIS")
        kept["files"] = {"drums": "drums.ogg", "bass": "bass.ogg"}
    run = Done(out, raw)
    run.view["final"].update(path=str(out / "song.mid"), tracks=[{"name": "Bass", "notes": 1, "stem": "bass"}])
    run.data = {"env:song": [0.1, 0.5], "final:0": [0.0, 1.0, 40.0], "env:drums": [1.0] * 9, "yamaha_raw": raw, "kept": kept}
    if score:
        run.view["final"]["score"] = True
        run.data["score_raw"] = score
    return run


def show(b, run, song):
    """The window shows a finished conversion."""
    with b.lock:                               # as the window does: a save that starts now has the song before or this one
        b.run, b.song, b.sid, b.job, b.saved, b.sent, b.style, b.entry = run, song, "x", {"quality": "fast"}, {}, {}, None, ""
    return b.snapshot(["env:song"])


@pytest.fixture(scope="module")
def raw():
    return raw_of()[0]


def style_file(b):
    """The name of the saved style file, "" when it is not as the style is now"""
    return next(f["name"] for f in b.snapshot([])["final"]["files"] if f["kind"] == "style")


def test_a_song_whose_style_nobody_changed_opens_on_the_result(tmp_path, monkeypatch, raw):
    b = backend(tmp_path, monkeypatch, raw)
    b.save_prefs({"keyboard": "PSR-SX720"})
    show(b, finished(tmp_path, raw), Song("Dreams", "Band", "", 30.0, "https://youtu.be/1"))
    name = save(b, tmp_path / "Music", "style")["style"]
    b.save_prefs({"keyboard": "Genos2"})
    snap = b.history_open(b.history_list()["songs"][0]["id"])
    assert not any(f["name"] for f in snap["final"]["files"] if f["kind"] == "style")           # the file is for the other keyboard
    assert style_file(b) == ""
    b.save_prefs({"keyboard": "PSR-SX720"})
    assert style_file(b) == name


def test_the_files_of_an_older_version(tmp_path, monkeypatch, raw):
    """Before 0.21, SongToMIDI saved the files by itself, and the history had a list of them."""
    b = backend(tmp_path, monkeypatch, raw)
    show(b, finished(tmp_path, raw), Song("Dreams", "Band", "", 30.0, "https://youtu.be/1"))
    music, sid = tmp_path / "Music", b.entry
    (music / "Song - instrument tracks").mkdir(parents=True)
    names = {"midi": "Song.mid", "mp3": "Song.mp3", "app": "Song (Yamaha).mid", "score": "Song.musicxml", "style": "Song.sty"}
    for name in names.values():
        (music / name).write_bytes(b"old")
    info = b.history.info(sid)
    del info["saved"]
    files = [str(music / x) for x in ("Song.mid", "Song.mp3", "Song.sty", "Song - instrument tracks")]
    b.history._write(b.history._dir(sid), {**info, "files": files, "yamaha_file": str(music / names["app"]),
                                          "score_saved": str(music / names["score"])})
    snap = b.history_open(sid)
    assert {k: os.path.basename(x["path"]) for k, x in b.saved.items()} == {**names, "tracks": "Song - instrument tracks"}
    files = {f["kind"]: f["name"] for f in snap["final"]["files"]}
    assert files["midi"] == "Song.mid" and files["app"] == names["app"]
    assert files["style"] == ""                                                 # it does not follow the chords of the player
    assert sorted(p.name for p in music.iterdir()) == sorted([*names.values(), "Song - instrument tracks"])      # nothing new


def test_a_song_opens_again_with_its_edits_and_its_sound(tmp_path, monkeypatch, raw):
    b = backend(tmp_path, monkeypatch, raw)
    show(b, finished(tmp_path, raw), Song("Dreams", "Band", "", 30.0, "https://youtu.be/1"))
    one = b.history_list()
    assert len(one["songs"]) == 1 and one["songs"][0]["song"]["title"] == "Dreams"
    assert one["songs"][0]["bytes"] > 10_000 and one["songs"][0]["unsaved"] and not one["songs"][0]["there"]        # nothing is saved by itself
    b.snapshot([])
    assert len(b.history_list()["songs"]) == 1                                     # each conversion one time
    page = b.yamaha()
    assert page["audio"] == ["bass", "drums"] and page["choice"] == {}
    assert b.yamaha_sound("bass", 0.5, 1.5)[:4] == b"RIFF" and b.yamaha_sound("song", 0.5, 1.5, True, ("0.5", "2.5"))[:4] == b"RIFF"
    got = b.yamaha_original({"parts": [[0.5, 1.5]], "asked": True})
    assert got == {"ready": 1, "of": 1, "getting": None, "waits": False, "failed": True}       # no recording
    edit = {"sections": [{"name": "Main A", "bar": 6, "bars": 2}], "shift": 2, "beat": 0, "parts": {"0": "Rhy2"}, "chosen": {}}
    b.yamaha_choice_keep({**edit, "nonsense": 1})
    out = tmp_path / "Music"
    name = save(b, out, "midi", "style")["style"]

    again = backend(tmp_path, monkeypatch, raw)                                    # SongToMIDI starts again
    again.run = None
    row = again.history_list()["songs"][0]
    assert row["there"] and not row["unsaved"] and row["made"]
    snap = again.history_open(row["id"])
    assert snap["status"] == "finished" and snap["song"]["title"] == "Dreams" and snap["title"] == "Ready: Dreams"
    assert [f["name"] for f in snap["final"]["files"] if f["name"]] == ["Dreams - Band.mid", name]
    assert snap["data"]["final:0"] == [0.0, 1.0, 40.0] and "env:drums" not in snap["data"] and "yamaha_raw" not in snap["data"]
    page = again.yamaha()
    assert page["choice"] == {**edit, "plan": PLAN} and style_file(again) == name and page["audio"] == ["bass", "drums"]
    before = (out / name).read_bytes()
    assert save(again, out, "style", choice=edit)["style"] == name and (out / name).read_bytes() == before
    assert not list((tmp_path / "cache" / "results").glob("*"))                    # the result moved into the history


def test_only_the_last_songs_stay_and_each_recording_one_time(tmp_path, monkeypatch, raw):
    b = backend(tmp_path, monkeypatch, raw)
    clock = iter(range(1, 1000))
    monkeypatch.setattr("songtomidi.history.time.time", lambda: float(next(clock)))
    for i in range(KEEP):
        show(b, finished(tmp_path, raw, f"S{i}"), Song(f"S{i}", "", "", 30.0, f"https://youtu.be/{i}"))
        save(b, tmp_path / "Music", "midi")
    titles = lambda: [s["song"]["title"] for s in b.history_list()["songs"]]
    names = [f"S{i}" for i in reversed(range(KEEP))]
    assert KEEP == 6 and titles() == names
    b.history_open(b.history_list()["songs"][-1]["id"])                            # S0 is in use again: S1 is now the oldest
    show(b, finished(tmp_path, raw, "New"), Song("New", "", "", 30.0, "https://youtu.be/new"))
    assert titles() == ["New", "S0", *names[:-2]] and len(list((tmp_path / "cache" / "history").iterdir())) == KEEP
    show(b, finished(tmp_path, raw, "S0"), Song("S0", "", "", 30.0, "https://youtu.be/0"))
    assert titles() == ["S0", "New", *names[:-2]]
    assert all((tmp_path / "Music" / f"S{i}.mid").exists() for i in range(KEEP))   # the user's files are never deleted


def test_an_unsaved_song_stays_longer_than_a_saved_one(tmp_path, monkeypatch, raw):
    b = backend(tmp_path, monkeypatch, raw)
    clock = iter(range(1, 1000))
    monkeypatch.setattr("songtomidi.history.time.time", lambda: float(next(clock)))
    for i in range(KEEP + 1):
        show(b, finished(tmp_path, raw, f"S{i}"), Song(f"S{i}", "", "", 30.0, f"https://youtu.be/{i}"))
        if i == 1:
            save(b, tmp_path / "Music", "midi")
    here = [s["song"]["title"] for s in b.history_list()["songs"]]
    assert here == [f"S{i}" for i in reversed(range(KEEP + 1)) if i != 1]                # S1 is on the disk of the user


def test_the_song_on_the_screen_can_be_saved_after_two_removals(tmp_path, monkeypatch, raw):
    b = backend(tmp_path, monkeypatch, raw)
    for i in range(2):
        show(b, finished(tmp_path, raw, f"S{i}"), Song(f"S{i}", "", "", 30.0, f"https://youtu.be/{i}"))
    first, other = b.entry, next(s["id"] for s in b.history_list()["songs"] if s["id"] != b.entry)
    b.history_remove(first)
    b.history_remove(other)
    assert set(save(b, tmp_path / "Music", "midi", "style").values()) >= {"S1.mid", "S1.sty"}
    b.end_previews()
    assert not list((tmp_path / "cache" / "history").iterdir())


def test_a_style_without_a_change_is_not_a_change(tmp_path, monkeypatch, raw):
    b = backend(tmp_path, monkeypatch, raw)
    show(b, finished(tmp_path, raw), Song("A", "", "", 30.0, "https://youtu.be/1"))
    page = b.yamaha()
    parts = {str(t["id"]): t["part"] for t in page["tracks"]}
    same = {"sections": page["sections"], "shift": 0, "beat": 0, "parts": parts, "chosen": {}, "keyboard": "", "others": {}}
    save(b, tmp_path / "Music", "style", choice=same)
    assert b.history.info(b.entry)["style"] is None
    b.yamaha_choice_keep({**same, "shift": 1})
    assert b.history.info(b.entry)["style"]["shift"] == 1
    b.yamaha_choice_keep(same)
    assert b.history.info(b.entry)["style"] is None and style_file(b) == "A.sty"


def test_a_song_with_changes_of_the_style_stays_after_a_second_conversion(tmp_path, monkeypatch, raw):
    b = backend(tmp_path, monkeypatch, raw)
    for shift in (2, 0):
        show(b, finished(tmp_path, raw), Song("A", "", "", 30.0, "https://youtu.be/1"))
        if shift:
            b.yamaha_choice_keep({"shift": shift})
    songs = b.history_list()["songs"]
    assert len(songs) == 2
    b.history_open(songs[1]["id"])
    assert b.yamaha()["choice"]["shift"] == 2


def test_the_next_start_tells_about_a_song_that_is_not_saved(tmp_path, monkeypatch, raw):
    b = backend(tmp_path, monkeypatch, raw)
    show(b, finished(tmp_path, raw), Song("Dreams", "Band", "", 30.0, "https://youtu.be/1"))
    b.end_previews()                                                               # the window closes
    for told in (False, True):
        again = backend(tmp_path, monkeypatch, raw)
        again.run = None
        now = again.hello()["unsaved"]
        assert now == (None if told else {"id": b.entry, "title": "Dreams"})         # one time
    show(b, finished(tmp_path, raw, "B"), Song("B", "", "", 30.0, "https://youtu.be/2"))
    save(b, tmp_path / "Music", "midi")
    again.run = None
    assert again.hello()["unsaved"] is None


def test_a_removed_song_can_come_back(tmp_path, monkeypatch, raw):
    from songtomidi.gui.server import ApiError

    b = backend(tmp_path, monkeypatch, raw)
    show(b, finished(tmp_path, raw), Song("A", "", "", 30.0, "https://youtu.be/1"))
    save(b, tmp_path / "Music", "midi")
    sid = b.history_list()["songs"][0]["id"]
    assert b.history_remove(sid)["songs"] == []
    assert b.yamaha()["audio"] == ["bass", "drums"]                                # it still shows: its sound plays, and it can be saved
    assert save(b, tmp_path / "New", "midi")["midi"] == "A.mid"
    b.yamaha_choice_keep({"shift": 3})
    b.history_bring_back(sid)                                                      # with what happened in the meantime
    row = b.history_list()["songs"][0]
    assert not row["unsaved"] and row["there"]
    b.history_open(sid)
    assert b.yamaha()["choice"]["shift"] == 3
    b.history_remove(sid)
    assert b.yamaha()["choice"]["shift"] == 3                                      # the style of the song on the screen stays
    assert b.history_bring_back(sid)["songs"][0]["id"] == sid
    b.history_remove(sid)
    b.end_previews()                                                               # the window closes
    assert not list((tmp_path / "cache" / "history").iterdir()) and (tmp_path / "Music" / "A.mid").exists()
    for call in (b.history_open, b.history_files, b.history_remove, b.history_bring_back):
        for bad in (sid, "../../x", None, 7, "a" * 12):
            with pytest.raises(ApiError):
                call(bad)


def test_show_files(tmp_path, monkeypatch, raw):
    from songtomidi.gui.server import ApiError

    opened = []
    monkeypatch.setattr("songtomidi.app.open_folder", opened.append)
    b = backend(tmp_path, monkeypatch, raw)
    b.save_prefs({"keyboard": "PSR-SX720"})
    show(b, finished(tmp_path, raw), Song("A", "", "", 30.0, "https://youtu.be/1"))
    sid, music = b.entry, tmp_path / "Music"
    for call in (lambda: b.history_files(sid), lambda: b.open_folder({})):
        with pytest.raises(ApiError, match="Save it again"):                       # nothing is saved yet
            call()
    save(b, music, "midi", "style")
    b.open_folder({})
    b.open_folder({"kind": "midi"})
    b.history_files(sid)
    assert opened == [str(music / x) for x in ("A.sty", "A.mid", "A.mid")]
    (music / "A.mid").unlink()
    assert b.history_list()["songs"][0]["there"] and {f["kind"]: f["name"] for f in b.snapshot([])["final"]["files"]}["midi"] == ""
    b.history_files(sid)
    assert opened[-1] == str(music / "A.sty") and not (music / "A.mid").exists()


def test_the_score_sheet_is_the_same_after_the_history(tmp_path, monkeypatch):
    from test_yamaha import grid_of, song

    from songtomidi.score import build, to_musicxml

    parts, _, _, heard, _ = song()
    score = build(parts, "T", "A", grid_of(parts, heard))
    want = to_musicxml(score)
    raw = raw_of()[0]
    b = backend(tmp_path, monkeypatch, raw)
    show(b, finished(tmp_path, raw, score=score), Song("A", "", "", 30.0, "https://youtu.be/1"))
    run, _ = b.history.open(b.entry)
    assert to_musicxml(run.data["score_raw"]) == want


def test_a_damaged_or_unfinished_song_does_not_stop_the_history(tmp_path, monkeypatch, raw):
    from songtomidi.gui.server import ApiError

    b = backend(tmp_path, monkeypatch, raw)
    show(b, finished(tmp_path, raw), Song("A", "", "", 30.0, "https://youtu.be/1"))
    folder = tmp_path / "cache" / "history"
    (folder / ("b" * 12)).mkdir()                                                  # a power cut while it was written
    (folder / "notes.txt").write_text("x")
    sid = b.entry
    (folder / sid / "result.json.gz").write_bytes(b"damaged")
    assert [s["id"] for s in b.history_list()["songs"]] == [sid]
    with pytest.raises(ApiError):
        b.history_open(sid)
    (folder / sid / "info.json").write_text("{")
    assert b.history_list()["songs"] == []
    History(folder).purge()
    assert not (folder / ("b" * 12)).exists() and (folder / "notes.txt").exists()


def test_no_history_when_the_disk_refuses(tmp_path, monkeypatch, raw):
    b = backend(tmp_path, monkeypatch, raw)
    (tmp_path / "cache").mkdir(exist_ok=True)
    (tmp_path / "cache" / "history").write_text("a file, not a folder")
    assert show(b, finished(tmp_path, raw), Song("A", "", "", 30.0, "u"))["status"] == "finished"      # the result still shows
    assert b.entry == "" and b.history_list() == {"songs": [], "busy": False}
    assert b.yamaha()["audio"] == ["bass", "drums"]
    assert "cannot keep this song" in b.snapshot([])["final"]["note"]                 # the user must save it now


def test_the_window_asks_for_the_history(tmp_path, monkeypatch, raw):
    import threading
    import urllib.error
    import urllib.request

    from songtomidi.gui import server

    b = backend(tmp_path, monkeypatch, raw)
    show(b, finished(tmp_path, raw), Song("A", "", "", 30.0, "https://youtu.be/1"))
    opened = []
    monkeypatch.setattr("webbrowser.open", lambda url: opened.append(url) or True)
    srv = server.make_server(b, 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    def call(name, body=None, token=None):
        r = urllib.request.Request(f"http://127.0.0.1:{srv.server_address[1]}/api/{name}", None if body is None else json.dumps(body).encode(),
                                   {"X-SongToMIDI": token or srv.token})
        try:
            with urllib.request.urlopen(r, timeout=10) as a:
                return a.status, a.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()
    try:
        sid = json.loads(call("history")[1])["songs"][0]["id"]
        assert call("history", token="wrong")[0] == 403
        assert json.loads(call("history-open", {"id": sid})[1])["status"] == "finished"
        assert call("history-open", {"id": "../.."})[0] == 404 and call("history-remove", {})[0] == 404
        assert call("yamaha-sound?stem=bass&from=0&to=1")[1][:4] == b"RIFF"
        assert call("yamaha-sound?stem=../../info&from=0&to=1")[0] == 404 and call("yamaha-sound?stem=bass&from=x&to=1")[0] == 400
        assert call("yamaha-choice", {"shift": 1})[0] == 200 and b.yamaha()["choice"] == {"shift": 1, "plan": PLAN}
        assert call("yamaha-app", {})[0] == 200 and opened == [server.YAMAHA_APP]
    finally:
        srv.shutdown()
        srv.server_close()


def test_a_song_cannot_be_opened_while_another_one_is_made(tmp_path, monkeypatch, raw):
    from songtomidi.gui.server import ApiError

    b = backend(tmp_path, monkeypatch, raw)
    show(b, finished(tmp_path, raw), Song("A", "", "", 30.0, "https://youtu.be/1"))
    sid = b.entry
    b.run = type("Busy", (), {"alive": True, "end": lambda self: None, "read": lambda self: (None, {})})()
    assert b.history_list()["busy"] is True
    with pytest.raises(ApiError, match="when the conversion is done"):
        b.history_open(sid)


def test_a_song_is_kept_also_while_its_process_still_ends(tmp_path, monkeypatch, raw):
    """The page stops asking when the song is finished; the process can need some more time to delete its work folder."""
    b = backend(tmp_path, monkeypatch, raw)
    run = finished(tmp_path, raw)
    run.alive = True
    show(b, run, Song("Dreams", "", "", 30.0, "https://youtu.be/1"))
    assert [s["song"]["title"] for s in b.history_list()["songs"]] == ["Dreams"]


def test_one_video_has_one_place(tmp_path, monkeypatch, raw):
    b = backend(tmp_path, monkeypatch, raw)
    for url in ("https://music.youtube.com/watch?v=abcdefghijk", "https://www.youtube.com/watch?list=x&v=abcdefghijk",
                "https://youtu.be/abcdefghijk", "https://www.youtube.com/watch?v=abcdefghijK"):
        show(b, finished(tmp_path, raw), Song("A", "", "", 30.0, url))
    assert len(b.history_list()["songs"]) == 2


def test_the_sound_stays_when_a_song_cannot_be_kept(tmp_path, monkeypatch, raw):
    b = backend(tmp_path, monkeypatch, raw)

    def full(*_a, **_kw):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr("songtomidi.history.gzip.open", full)
    show(b, finished(tmp_path, raw), Song("A", "", "", 30.0, "https://youtu.be/1"))
    assert b.history_list()["songs"] == [] and b.yamaha()["audio"] == ["bass", "drums"]


def test_the_guitars_of_a_song_from_an_older_version_ring(tmp_path, monkeypatch, raw):
    """dynamics.ring_again when the song opens: the style each time, and the MIDI file one time."""
    from songtomidi import dynamics

    calls = []
    monkeypatch.setattr(dynamics, "ring_again", lambda raw, sounds, pm, shift: calls.append((list(sounds), shift)) or raw)
    b = backend(tmp_path, monkeypatch, raw)
    for plan in (13, PLAN):
        run = finished(tmp_path, {**raw, "plan": plan}, name=f"Song {plan}")
        run.data["kept"]["files"]["guitar"] = "bass.ogg"
        show(b, run, Song(f"Song {plan}", "Band", "", 30.0, f"https://youtu.be/{plan}"))
        sid = b.entry
        b.history_open(sid)
        assert bool(b.history.info(sid).get("rings")) == (plan == 13)
    assert calls == [([""], 0.0)]
