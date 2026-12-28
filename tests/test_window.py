"""The window's server: the token and host checks, the page, and a whole run (with a fake pipeline: the real one needs
PyTorch and the models). The page itself is tested in a browser with tools/build_test_page.py."""
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import numpy as np
import pytest

from stand_ins import FakeSearcher, in_thread

from songtomidi.hardware import Hardware
from songtomidi.search import Found, Song
from songtomidi.state import MergeLine, Status, Stem, Stopped


HOLD = {"on": False}      # the fake run waits in the step "notes"
SCORE_PARTS = []          # the parts of the fake score (set before the run, so the finished run has them at once)


def fake_run(state, opts, settings):
    try:
        state.start("find"); state.finish("find", "found")
        state.start("download", 1)
        state.song_seconds = 100.0
        state.song_envelope = np.linspace(0, 1, 240)
        state.finish("download", "downloaded")
        state.start("split", 1)
        for k in ("vocals", "drums"):
            state.stems[k] = Stem(k, f"/tmp/{k}.wav", np.linspace(1, 0, 240), 0.5)
        state.stem_order = ["vocals", "drums"]
        state.finish("split", "separated")
        state.start("notes", 1)
        while HOLD["on"]:
            state.check_stop()
            time.sleep(0.01)
        for k in state.stem_order:
            st = state.stems[k]
            st.status, st.notes = Status.DONE, 3
            st.roll = np.array([[0.0, 0.5, 60], [1.0, 1.5, 62], [2.0, 2.5, 64]])
        state.finish("notes", "notes")
        state.start("combine", 1)
        state.merge_lines = [MergeLine("vocals", "Vocals", 3, True), MergeLine("other", "Other · synth", 5, False, "only 5 notes")]
        state.final_tracks = [("Vocals", 3, np.zeros(240), "vocals"), ("Drums", 3, np.zeros(240), "drums")]
        state.final_rolls = [state.stems["vocals"].roll, state.stems["drums"].roll]
        from songtomidi import score as sc

        melody = np.array([[0.5 * i, 0.5 * i + 0.45, 60 + (i % 8), 80] for i in range(32)])
        state.score = sc.build(SCORE_PARTS or [sc.PartIn("Vocals", "vocals", False, melody, 52)], "Hotel California",
                               "Eagles")
        state.finish("combine", "combined")
        state.start("save", 1)
        assert opts.out_dir is None                              # nothing is saved by itself
        folder = Path(os.environ["XDG_CACHE_HOME"]) / "result"
        folder.mkdir(parents=True, exist_ok=True)
        state.output_path = str(folder / "song.mid")
        Path(state.output_path).write_bytes(b"MThd")
        state.kept = {"folder": str(folder), "midi": "song.mid", "files": {}, "parts": {}, "song": "", "shift": 0.0}
        state.finish("save", "saved")
        state.finished = True
    except Stopped:
        for s in state.steps:
            if s.status == Status.ACTIVE:
                s.status = Status.WAITING
        state.stopped = True


@pytest.fixture()
def window(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    from songtomidi.gui import server as srv
    from songtomidi.settings import Settings
    from songtomidi.update import Updater

    settings = Settings(tmp_path / "settings.json")
    settings.last_output_dir = tmp_path / "out"
    backend = srv.Backend(str(tmp_path / "log.txt"), settings=settings, searcher=FakeSearcher(),
                          detect=lambda: Hardware("cuda", "Test card", 8.0), make_run=in_thread(fake_run),
                          updater=Updater(settings, can_install=False, fetch=lambda: {"version": "0.0.1"}),
                          journal=tmp_path / "run.json")
    server = srv.make_server(backend)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"

    def call(path, body=None, token=server.token, headers=None):
        req = urllib.request.Request(base + path, data=None if body is None else json.dumps(body).encode(),
                                     headers={"X-SongToMIDI": token, "Content-Type": "application/json", **(headers or {})})
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, json.loads(r.read() or b"{}"), r.headers
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}"), e.headers

    yield call, backend, base, tmp_path
    server.shutdown()


def test_requests_need_the_token_and_the_local_host(window):
    call, *_ = window
    assert call("/api/hello", token="wrong")[0] == 403
    assert call("/api/hello", headers={"Host": "evil.example:80"})[0] == 403
    status, body, _ = call("/api/hello")
    assert status == 200 and body["prefs"]["theme"] == "system" and body["run"] is None


def test_half_an_emoji_in_a_title_gives_an_answer(window, monkeypatch):
    """A title from the internet, or the name of a file from an old ZIP file, can have a character that is no text."""
    call, backend, *_ = window
    monkeypatch.setattr(backend.searcher, "quick", lambda q: Found([Song("Half \ud83d", "Band", "", 30.0, "https://youtu.be/1")]), raising=False)
    status, body, _ = call("/api/search?quick=1&q=half")
    assert status == 200 and body["songs"][0]["title"] == "Half ?"


def test_a_sound_is_prepared_while_the_window_goes_on(window, tmp_path, monkeypatch):
    """The pointer on Listen: the answer comes at once, the work goes on behind it. The web view has 6 connections only."""
    call, backend, *_ = window
    started, go = threading.Event(), threading.Event()

    def ask(_url):
        started.set()
        go.wait(5)
        return {}

    def fetch(_song, known, _folder, sound, _go_on):
        assert known.result() == {}
        sound.name = "ready"

    from songtomidi.preview import Previewer

    monkeypatch.setattr(backend, "previewer", Previewer(tmp_path / "preview", fetch=fetch, ask=ask))
    sid = backend._keep_song(Song("Song", "Band", "", 30.0, "https://youtu.be/1"))["id"]
    before = time.monotonic()
    assert call(f"/api/preview?song={sid}&warm=1")[:2] == (200, {"id": ""}) and time.monotonic() - before < 1
    assert started.wait(2)
    go.set()
    assert call(f"/api/preview?song={sid}")[1] == {"id": "ready"}


def test_page_and_static_files(window):
    _, backend, base, _ = window
    backend.save_prefs({"theme": "dark", "text": "large", "motion": "off", "score": "on"})
    assert backend.prefs()["score"] == "on"
    with urllib.request.urlopen(base + "/") as r:
        html = r.read().decode()
        assert 'data-theme="dark" data-text="large" data-motion="off">' in html
        assert "script-src 'self' 'sha256-" in r.headers["Content-Security-Policy"]
    with urllib.request.urlopen(base + "/tokens.css") as r:
        assert r.headers["Content-Type"].startswith("text/css")
    with urllib.request.urlopen(base + "/print.html") as r:
        assert "script-src 'self'" in r.headers["Content-Security-Policy"]
    with urllib.request.urlopen(base + "/vexflow/vexflow.js") as r:
        assert r.headers["Content-Type"].startswith("text/javascript")
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(base + "/%2e%2e/server.py")
    assert e.value.code == 404


def test_the_folder_stays(window, tmp_path):
    """The folder next to "Save file" stays for the next start."""
    call, backend, *_ = window
    target = tmp_path / "My MIDI files"
    backend.save_prefs({"folder": str(target)})
    status, body, _ = call("/api/hello")
    assert body["folder"] == str(target.resolve()) and target.is_dir()
    backend.save_prefs({"folder": str(target / "x.mid" / "\0bad")})                     # a damaged value: no change
    assert backend.output_dir() == str(target.resolve())


def test_search_options_and_a_whole_run(window):
    call, backend, _, tmp_path = window
    status, body, _ = call("/api/search?q=hotel")
    song = body["songs"][0]
    assert status == 200 and song["title"] == "Hotel California" and song["thumb"].endswith("w240-h240")
    assert call("/api/search?q=offline")[0] == 502

    status, opts, _ = call("/api/options?song=" + song["id"])
    assert status == 200 and opts["recommended"] == "best"
    assert [q["key"] for q in opts["qualities"]] == ["best", "balanced", "fast", "none"]
    assert all(q["seconds"] > 0 for q in opts["qualities"])

    assert call("/api/start", {"song": song["id"], "quality": "odd"})[0] == 400
    status, _, _ = call("/api/start", {"song": song["id"], "quality": "best"})
    assert status == 200
    have, snap = [], None
    for _ in range(200):
        snap = call("/api/run", {"have": have})[1]
        have += list(snap["data"])
        if snap["status"] != "running":
            break
        time.sleep(0.02)
    assert snap["status"] == "finished"
    assert {"env:song", "env:vocals", "roll:vocals", "final:0", "final:1"} <= set(have)
    assert len(have) == len(set(have))          # each array is sent once
    assert not {"path", "kept", "score_raw"} & {*snap["final"], *have}
    assert snap["final"]["files"] == [{"kind": "midi", "name": "", "folder": ""}, {"kind": "score", "name": "", "folder": ""}]
    status, r, _ = call("/api/save", {"kinds": ["midi", "tracks"], "folder": str(tmp_path / "out")})
    assert status == 200 and r["problem"] == ""
    assert r["files"][0] == {"kind": "midi", "name": "Hotel California - Eagles.mid", "folder": str(tmp_path / "out")}
    assert [p.name for p in (tmp_path / "out").iterdir()] == ["Hotel California - Eagles.mid"]
    assert snap["final"]["removed"] == [{"name": "Other · synth", "notes": 5, "moved": False, "reason": "only 5 notes"}]
    assert snap["final"]["score"] is False and "score" not in have      # "Show score sheet" was off


def test_a_run_with_the_score_sheet(window):
    call, backend, _, tmp_path = window
    song = call("/api/search?q=hotel")[1]["songs"][0]
    call("/api/options?song=" + song["id"])
    assert call("/api/score")[0] == 404
    call("/api/prefs", {"score": "on"})
    assert call("/api/start", {"song": song["id"], "quality": "best"})[0] == 200
    have, snap, data = [], None, {}
    for _ in range(200):
        snap = call("/api/run", {"have": have})[1]
        have += list(snap["data"])
        data.update(snap["data"])
        if snap["status"] != "running":
            break
        time.sleep(0.02)
    assert snap["final"]["score"] is True
    view = data["score"]
    assert view["title"] == "Hotel California" and view["time"] == [4, 4] and view["parts"][0]["name"] == "Vocals"
    assert call("/api/run", {"have": have})[1]["data"] == {}        # sent once
    assert call("/api/score")[1] == view


def test_show_score_sheet_applies_at_once(window):
    """The switch in Settings shows the score of a song that is done, and saves nothing."""
    call, backend, _, tmp_path = window
    song = call("/api/search?q=hotel")[1]["songs"][0]
    call("/api/options?song=" + song["id"])
    assert call("/api/start", {"song": song["id"], "quality": "best"})[0] == 200
    have, snap = [], None
    for _ in range(200):
        snap = call("/api/run", {"have": have})[1]
        have += list(snap["data"])
        if snap["status"] != "running":
            break
        time.sleep(0.02)
    assert snap["final"]["score"] is False and "score" not in have
    call("/api/prefs", {"score": "on"})                     # turned on in the result view
    snap = call("/api/run", {"have": have})[1]
    assert snap["final"]["score"] is True and snap["data"]["score"]["title"] == "Hotel California"
    assert not list(tmp_path.rglob("*.musicxml"))
    have += list(snap["data"])
    call("/api/prefs", {"score": "off"})
    assert call("/api/run", {"have": have})[1]["final"]["score"] is False
    call("/api/prefs", {"score": "on"})
    snap = call("/api/run", {"have": have})[1]
    assert snap["final"]["score"] is True and snap["data"] == {}


def test_the_parts_in_the_score(window, monkeypatch):
    """"Parts in the score": the MusicXML file and the print page have only the parts chosen; the choice is kept."""
    call, backend, _, tmp_path = window
    from songtomidi import score as sc

    melody = np.array([[0.5 * i, 0.5 * i + 0.45, 60 + (i % 8), 80] for i in range(32)])
    bass = np.array([[1.0 * i, 1.0 * i + 0.9, 40 + (i % 4), 80] for i in range(16)])
    monkeypatch.setattr(sys.modules[__name__], "SCORE_PARTS", [sc.PartIn("Vocals", "vocals", False, melody, 52),
                                                              sc.PartIn("Bass", "bass", False, bass, 33)])
    song = call("/api/search?q=hotel")[1]["songs"][0]
    call("/api/options?song=" + song["id"])
    call("/api/prefs", {"score": "on"})
    assert call("/api/start", {"song": song["id"], "quality": "best"})[0] == 200
    have, snap = [], None
    for _ in range(200):
        snap = call("/api/run", {"have": have})[1]
        have += list(snap["data"])
        if snap["status"] != "running":
            break
        time.sleep(0.02)
    assert "score_raw" not in have                                          # the page never gets the raw score
    xml = tmp_path / "out" / "Hotel California - Eagles.musicxml"

    def save():
        assert call("/api/save", {"kinds": ["score"], "folder": str(xml.parent)})[1]["problem"] == ""
        assert len(list(xml.parent.iterdir())) == 1                        # the same file, written again
        return xml.read_text(encoding="utf-8")
    assert save().count("<part id=") == 2
    assert [p["stem"] for p in call("/api/score")[1]["parts"]] == ["vocals", "bass"]

    call("/api/prefs", {"scoreHide": ["Vocals", "BAD\nname", "x" * 81, 3]})
    assert backend.prefs()["scoreHide"] == ["Vocals"]
    text = save()
    assert text.count("<part id=") == 1 and "<part-name>Bass</part-name>" in text and "<metronome" in text
    assert [p["stem"] for p in call("/api/score")[1]["parts"]] == ["bass"]

    call("/api/prefs", {"scoreHide": ["Vocals", "Bass"]})                  # none left: all parts
    assert save().count("<part id=") == 2


def test_stop(window, monkeypatch):
    call, backend, _, tmp_path = window
    monkeypatch.setitem(HOLD, "on", True)
    song = call("/api/search?q=hotel")[1]["songs"][0]
    call("/api/options?song=" + song["id"])
    assert call("/api/start", {"song": song["id"], "quality": "fast"})[0] == 200
    assert call("/api/start", {"song": song["id"], "quality": "fast"})[0] == 409
    call("/api/stop", {})
    for _ in range(200):
        snap = call("/api/run", {})[1]
        if snap["status"] == "stopped":
            break
        time.sleep(0.02)
    assert snap["status"] == "stopped"


def test_folder_check(window):
    call, _, _, tmp_path = window
    assert call("/api/check-folder", {"folder": "relative/path"})[0] == 400
    (tmp_path / "a-file").write_text("x")
    assert call("/api/check-folder", {"folder": str(tmp_path / "a-file")})[0] == 400
    status, body, _ = call("/api/check-folder", {"folder": str(tmp_path / "new" / "folder")})
    assert status == 200 and (tmp_path / "new" / "folder").is_dir()
    assert call("/api/pick-folder", {"current": ""})[1] == {"unsupported": True}


def test_split_instruments_into_parts(window):
    """"Split instruments into parts" is on by default, goes to the conversion, and the Quality view gets the times and
    the downloads for both values."""
    call, backend, _, tmp_path = window
    assert backend.prefs()["split"] == "on"
    seen = []

    def remember(state, opts, settings):
        seen.append(opts.split)
        fake_run(state, opts, settings)

    backend.make_run = in_thread(remember)
    song = call("/api/search?q=hotel")[1]["songs"][0]
    options = call("/api/options?song=" + song["id"])[1]
    best = next(q for q in options["qualities"] if q["key"] == "best")
    assert best["voices_mb"] == 913 and best["seconds"] > best["seconds_one"]
    assert next(q for q in options["qualities"] if q["key"] == "none")["voices_mb"] == 0
    for split in (None, False):
        body = {"song": song["id"], "quality": "fast"}
        if split is not None:
            body["split"] = split
        assert call("/api/start", body)[0] == 200
        for _ in range(200):
            if call("/api/run", {})[1]["status"] != "running":
                break
            time.sleep(0.02)
    assert seen == [True, False]
    call("/api/prefs", {"split": "off"})
    assert backend.prefs()["split"] == "off"
    call("/api/prefs", {"split": "maybe"})
    assert backend.prefs()["split"] == "off"


def test_the_quick_list_and_listening_to_a_result(window, tmp_path):
    """The quick list has no lengths; a song chosen from it gets the length of the same recording in the full list.
    Listen: the window gets an id, then the sound in parts (Range)."""
    from songtomidi.preview import Previewer

    call, backend, base, _ = window
    assert call("/api/search?quick=1&q=hotel")[1]["songs"] == []      # this searcher has no quick list
    from songtomidi.search import Found

    quick_song = Song("Hotel California", "Eagles", "", None, "https://music.youtube.com/watch?v=x")
    backend.searcher.quick = lambda q, limit=8: Found([quick_song])
    status, body, _ = call("/api/search?quick=1&q=hotel")
    assert status == 200 and body["songs"][0]["length"] == ""
    qid = body["songs"][0]["id"]
    call("/api/search?q=hotel")                                       # the full list has the same recording
    assert call("/api/options?song=" + qid)[1]["length_known"] is True

    sound = tmp_path / "sound.m4a"
    sound.write_bytes(bytes(range(256)) * 40)
    made = []

    def fetch(song, _known, _folder, got, _go_on):
        made.append(song.url)
        got.path, got.size = str(sound), 10240

    backend.previewer = Previewer(tmp_path / "preview", fetch=fetch, ask=lambda _url: {})
    status, body, _ = call("/api/preview?song=" + qid)
    assert status == 200 and made == ["https://music.youtube.com/watch?v=x"]
    pid = body["id"]
    assert call("/api/preview?song=" + qid)[1]["id"] == pid and len(made) == 1     # found once

    def audio(headers=None, token=None):
        req = urllib.request.Request(f"{base}/api/preview-audio?id={pid}&t={token or window_token(call)}",
                                     headers=headers or {})
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, r.read(), r.headers
        except urllib.error.HTTPError as e:
            return e.code, b"", e.headers

    status, data, headers = audio({"Range": "bytes=10-19"})
    assert status == 206 and data == bytes(range(10, 20)) and headers["Content-Range"] == "bytes 10-19/10240"
    assert headers["Content-Type"] == "audio/mp4"
    status, data, _ = audio()
    assert status == 200 and len(data) == 10240
    assert audio(token="wrong")[0] == 403
    pid_saved, pid = pid, "unknown"
    assert audio()[0] == 404
    pid = pid_saved

    file_song = backend._keep_song(Song("Mine", path=str(sound)))
    assert call("/api/preview?song=" + file_song["id"])[0] == 400


def window_token(call):
    """The token that the window fixture's call() sends."""
    return call.__defaults__[1]
