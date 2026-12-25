"""The last songs (history.py): a result opens again with its edits, its sound and its files."""
import io
import json
import os

import mido
import numpy as np
import pytest
from test_yamaha import Done, backend, raw_of

from songtomidi.history import KEEP, History, size_of
from songtomidi.search import Song


def finished(tmp_path, raw, name="Song", sound=True, score=None):
    """A finished conversion with a MIDI file on the disk and the sound of its instruments."""
    import soundfile as sf

    out = tmp_path / "Music"
    out.mkdir(exist_ok=True)
    mid = mido.MidiFile()
    mid.tracks.append(mido.MidiTrack([mido.MetaMessage("track_name", name=name)]))
    mid.save(out / f"{name}.mid")
    raw = json.loads(json.dumps(raw))
    if sound:
        folder = tmp_path / "cache" / "sections" / f"{len(list((tmp_path / 'cache' / 'sections').glob('*')))}{name}"
        folder.mkdir(parents=True)
        t = np.arange(44100 * 4) / 44100
        for k, f in (("drums", 200), ("bass", 100)):
            sf.write(folder / f"{k}.ogg", 0.2 * np.sin(2 * np.pi * f * t)[:, None].repeat(2, 1), 44100, format="OGG", subtype="VORBIS")
        raw["audio"] = {"folder": str(folder), "files": {"drums": "drums.ogg", "bass": "bass.ogg"}}
    run = Done(out, raw)
    run.view["final"].update(path=str(out / f"{name}.mid"), file=f"{name}.mid", tracks=[{"name": "Bass", "notes": 1, "stem": "bass"}])
    run.data = {"env:song": [0.1, 0.5], "final:0": [0.0, 1.0, 40.0], "env:drums": [1.0] * 9, "yamaha_raw": raw}
    if score:
        run.view["final"]["score"] = True
        run.data["score_raw"] = score
    return run


def show(b, run, song):
    """The window shows a finished conversion."""
    b.run, b.song, b.sid, b.job, b.yamaha_file, b.score_saved, b.entry = run, song, "x", {"quality": "fast"}, "", "", ""
    return b.snapshot(["env:song"])


@pytest.fixture(scope="module")
def raw():
    return raw_of()[0]


def test_a_song_with_a_style_file_that_nobody_changed_opens_on_the_result(tmp_path, monkeypatch, raw):
    b = backend(tmp_path, monkeypatch, raw)
    b.save_prefs({"keyboard": "PSR-SX720"})
    show(b, finished(tmp_path, raw), Song("Dreams", "Band", "", 30.0, "https://youtu.be/1"))
    b.save_prefs({"keyboard": "Genos2"})
    sid = b.history_list()["songs"][0]["id"]
    snap = b.history_open(sid)
    assert not snap["style"] and {"name": "Song.sty", "kind": "file"} in snap["final"]["extras"]
    page = b.yamaha()
    assert (page["keyboard"], page["fileKeyboard"], page["file"]) == ("Genos2", "PSR-SX720", "Song.sty")
    path = tmp_path / "Music" / page["file"]
    path.unlink()
    b.snapshot([])
    assert not path.exists()                                                       # SongToMIDI does not save it a second time by itself


def test_a_song_of_an_older_version_gets_its_style_file(tmp_path, monkeypatch, raw):
    """Before 0.20, SongToMIDI saved a MIDI file for Yamaha's app only."""
    from songtomidi import stylefile

    b = backend(tmp_path, monkeypatch, raw)
    b.save_prefs({"keyboard": "PSR-SX720"})
    show(b, finished(tmp_path, raw), Song("Dreams", "Band", "", 30.0, "https://youtu.be/1"))
    music, sid = tmp_path / "Music", b.history_list()["songs"][0]["id"]
    style = {"sections": [{"name": "Main A", "bar": 6, "bars": 2}], "shift": 2}
    for old_file, new_file in ((True, True), (False, False)):                      # the user deleted the old file: no new one either
        (music / "Song.sty").unlink()
        (music / "Song (Yamaha).mid").write_bytes(b"old") if old_file else (music / "Song (Yamaha).mid").unlink()
        b.history.update(sid, yamaha_file=str(music / "Song (Yamaha).mid"), style=style)
        b.history_open(sid)
        assert (music / "Song.sty").exists() == new_file and b.yamaha()["file"] == ("Song.sty" if new_file else "")
        if new_file:
            assert (music / "Song.sty").read_bytes() == stylefile.style(raw, {**style, "keyboard": "PSR-SX720"})      # with the user's changes
            assert (music / "Song (Yamaha).mid").read_bytes() == b"old"


def test_a_song_opens_again_with_its_edits_and_its_sound(tmp_path, monkeypatch, raw):
    b = backend(tmp_path, monkeypatch, raw)
    show(b, finished(tmp_path, raw), Song("Dreams", "Band", "", 30.0, "https://youtu.be/1"))
    one = b.history_list()
    assert len(one["songs"]) == 1 and one["songs"][0]["song"]["title"] == "Dreams" and one["songs"][0]["open"]
    assert one["bytes"] == one["songs"][0]["bytes"] > 10_000 and one["songs"][0]["there"]
    b.snapshot([])
    assert len(b.history_list()["songs"]) == 1                                     # each conversion one time
    page = b.yamaha()
    assert page["audio"] == ["bass", "drums"] and page["choice"] is None
    assert b.yamaha_sound("bass", 0.5, 1.5)[:4] == b"RIFF"
    edit = {"sections": [{"name": "Main A", "bar": 6, "bars": 2}], "shift": 2, "beat": 0, "parts": {"0": "Rhy2"}, "chosen": {}, "follow": True}
    b.yamaha_choice_keep({**edit, "nonsense": 1})
    name = b.yamaha_save(edit)["file"]

    again = backend(tmp_path, monkeypatch, raw)                                    # SongToMIDI starts again
    again.run = None
    row = again.history_list()["songs"][0]
    assert not row["open"] and row["fileBytes"] == sum(size_of(tmp_path / "Music" / f) for f in ("Song.mid", name))
    snap = again.history_open(row["id"])
    assert snap["status"] == "finished" and snap["song"]["title"] == "Dreams" and snap["style"] and snap["final"]["file"] == "Song.mid"
    assert snap["data"]["final:0"] == [0.0, 1.0, 40.0] and "env:drums" not in snap["data"] and "yamaha_raw" not in snap["data"]
    page = again.yamaha()
    assert page["choice"] == {**edit, "whole": True} and page["file"] == name and page["audio"] == ["bass", "drums"]
    before = (tmp_path / "Music" / name).read_bytes()
    assert again.yamaha_save(edit)["file"] == name and (tmp_path / "Music" / name).read_bytes() == before
    assert not list((tmp_path / "cache" / "sections").glob("*"))                   # the sound moved into the history


def test_only_the_last_songs_stay_and_each_recording_one_time(tmp_path, monkeypatch, raw):
    b = backend(tmp_path, monkeypatch, raw)
    clock = iter(range(1, 1000))
    monkeypatch.setattr("songtomidi.history.time.time", lambda: float(next(clock)))
    for i in range(KEEP):
        show(b, finished(tmp_path, raw, f"S{i}"), Song(f"S{i}", "", "", 30.0, f"https://youtu.be/{i}"))
    titles = lambda: [s["song"]["title"] for s in b.history_list()["songs"]]
    assert titles() == ["S2", "S1", "S0"]
    b.history_open(b.history_list()["songs"][2]["id"])                             # S0 is in use again: S1 is now the oldest
    show(b, finished(tmp_path, raw, "S3"), Song("S3", "", "", 30.0, "https://youtu.be/3"))
    assert titles() == ["S3", "S0", "S2"] and len(list((tmp_path / "cache" / "history").iterdir())) == KEEP
    show(b, finished(tmp_path, raw, "S0"), Song("S0", "", "", 30.0, "https://youtu.be/0"))
    assert titles() == ["S0", "S3", "S2"]
    assert all((tmp_path / "Music" / f"S{i}.mid").exists() for i in range(4))      # the user's files are never deleted


def test_a_removed_song_can_come_back(tmp_path, monkeypatch, raw):
    from songtomidi.gui.server import ApiError

    b = backend(tmp_path, monkeypatch, raw)
    show(b, finished(tmp_path, raw), Song("A", "", "", 30.0, "https://youtu.be/1"))
    sid = b.history_list()["songs"][0]["id"]
    assert b.history_remove(sid)["songs"] == []
    assert b.yamaha()["audio"] == ["bass", "drums"]                                # it still shows: its sound plays
    assert b.history_bring_back(sid)["songs"][0]["id"] == sid
    b.history_remove(sid)
    b.end_previews()                                                               # the window closes
    assert not list((tmp_path / "cache" / "history").iterdir()) and (tmp_path / "Music" / "Song.mid").exists()
    for call in (b.history_open, b.history_files, b.history_remove, b.history_bring_back):
        for bad in (sid, "../../x", None, 7, "a" * 12):
            with pytest.raises(ApiError):
                call(bad)


def test_deleted_files_are_saved_again(tmp_path, monkeypatch, raw):
    opened = []
    monkeypatch.setattr("songtomidi.app.open_folder", opened.append)
    b = backend(tmp_path, monkeypatch, raw)
    show(b, finished(tmp_path, raw), Song("A", "", "", 30.0, "https://youtu.be/1"))
    sid, path = b.history_list()["songs"][0]["id"], tmp_path / "Music" / "Song.mid"
    want = path.read_bytes()
    assert b.history_files(sid)["saved"] is False and opened == [str(path)]
    path.unlink()
    assert b.history_list()["songs"][0]["there"] is False
    assert b.history_files(sid)["saved"] is True and path.read_bytes() == want
    path.unlink()
    path.parent.rmdir()                                                            # the whole folder is gone
    b.settings.last_output_dir = tmp_path / "New folder"
    assert b.history_files(sid)["folder"] == str(tmp_path / "New folder") and (tmp_path / "New folder" / "Song.mid").read_bytes() == want
    assert b.output_path() == str(tmp_path / "New folder" / "Song.mid")
    assert os.path.exists(tmp_path / "New folder" / b.yamaha_save({})["file"])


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
    assert b.entry == "" and b.history_list() == {"songs": [], "bytes": 0, "busy": False}
    assert b.yamaha()["audio"] == ["bass", "drums"]


def test_the_sound_of_each_instrument(tmp_path, monkeypatch):
    import soundfile as sf

    from songtomidi import pipeline as P

    monkeypatch.setattr(P, "cache_dir", lambda: tmp_path)
    rng, stems = np.random.default_rng(0), {}
    for k, level in (("drums", 0.3), ("bass", 0.2), ("piano", 0.0)):
        x = level * np.sin(np.arange(44100 * 3) / 20)[:, None].repeat(2, 1) + level * rng.normal(0, 0.05, (44100 * 3, 2))
        sf.write(tmp_path / f"{k}.wav", x, 44100)
        stems[k] = str(tmp_path / f"{k}.wav")
    got = P._listen_files("", stems)
    assert set(got["files"]) == {"drums", "bass"}                                  # nobody plays the piano
    x, rate = sf.read(io.BytesIO((tmp_path / "sections" / str(os.getpid()) / "bass.ogg").read_bytes()), always_2d=True)
    y, _ = sf.read(stems["bass"], always_2d=True)
    assert rate == 44100 and x.shape == y.shape and np.corrcoef(x[:, 0], y[:, 0])[0, 1] > 0.99       # exact in time
    assert P._listen_files("", {"drums": str(tmp_path / "gone.wav")}) == {}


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
        assert call("yamaha-choice", {"shift": 1})[0] == 200 and b.yamaha()["choice"] == {"shift": 1, "whole": True}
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
    with pytest.raises(ApiError, match="when the MIDI file is made"):
        b.history_open(sid)


def test_a_song_is_kept_also_while_its_process_still_ends(tmp_path, monkeypatch, raw):
    """The page stops asking when the song is finished; the process can need some more time to delete its work folder."""
    b = backend(tmp_path, monkeypatch, raw)
    run = finished(tmp_path, raw)
    run.alive = True
    show(b, run, Song("Dreams", "", "", 30.0, "https://youtu.be/1"))
    assert [s["song"]["title"] for s in b.history_list()["songs"]] == ["Dreams"]


def test_a_file_that_is_saved_again_is_the_file_of_the_song(tmp_path, monkeypatch, raw):
    monkeypatch.setattr("songtomidi.app.open_folder", lambda path: None)
    b = backend(tmp_path, monkeypatch, raw)
    show(b, finished(tmp_path, raw, "A"), Song("A", "", "", 30.0, "https://youtu.be/1"))
    show(b, finished(tmp_path, raw, "B"), Song("B", "", "", 30.0, "https://youtu.be/2"))
    sid = b.history_list()["songs"][1]["id"]                                       # A is not open
    (tmp_path / "Music" / "A.mid").unlink()
    (tmp_path / "Music" / "B.mid").unlink()
    (tmp_path / "Music").rmdir()
    b.settings.last_output_dir = tmp_path / "New"
    b.history_files(sid)
    assert b.history_open(sid)["final"]["folder"] == str(tmp_path / "New") and b.output_path() == str(tmp_path / "New" / "A.mid")
    b.open_folder()


def test_opening_a_song_does_not_write_its_score_sheet_again(tmp_path, monkeypatch):
    from test_yamaha import grid_of, song

    from songtomidi.score import build

    parts, _, _, heard, _ = song()
    raw = raw_of()[0]
    b = backend(tmp_path, monkeypatch, raw)
    b.settings.set("window", {"score": "on"})
    b.want_score = True
    run = finished(tmp_path, raw, score=build(parts, "Song", "", grid_of(parts, heard)))
    show(b, run, Song("A", "", "", 30.0, "https://youtu.be/1"))
    file = tmp_path / "Music" / "Song.musicxml"
    assert file.exists()
    file.write_text("the user changed it")
    show(b, finished(tmp_path, raw, "B"), Song("B", "", "", 30.0, "https://youtu.be/2"))
    b.save_prefs({"scoreHide": ["Bass"]})                                          # chosen for song B
    b.history_open(b.history_list()["songs"][1]["id"])
    b.snapshot([])
    assert file.read_text() == "the user changed it"
    b.save_prefs({"scoreHide": []})                                                # another choice for this song
    b.snapshot([])
    assert "score-partwise" in file.read_text()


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
