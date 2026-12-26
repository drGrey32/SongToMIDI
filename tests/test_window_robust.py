"""The window's server when something is wrong: damaged settings, numbers that JSON cannot carry, a hardware check
that fails, a second start, a search that newer words replace. A problem must give an answer with words, never a
closed connection or a blank window."""
import json
import os
import logging
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import Future
from pathlib import Path

import pytest

from stand_ins import FakeSearcher, in_thread

from songtomidi.hardware import Hardware
from songtomidi.search import Searcher


class FakeUpdater:
    def __init__(self, can_install=True):
        self.can_install, self.repaired = can_install, 0

    def info(self):
        return {"current": "1", "latest": "", "state": "idle", "message": "", "progress": None,
                "canInstall": self.can_install}

    def check(self, force=False):
        return self.info()

    def repair(self, cache, pid, quit_app, gpu=False):
        self.gpu = gpu
        if not self.can_install:
            raise RuntimeError("This copy of SongToMIDI was not made by the installer.")
        self.repaired += 1
        return dict(self.info(), state="repairing")


@pytest.fixture()
def server(tmp_path, monkeypatch):
    from songtomidi import settings as places
    from songtomidi.gui import server as srv
    from songtomidi.settings import Settings

    # Windows does not look at XDG_CACHE_HOME: without this, a test finds the files of the conversions before it
    monkeypatch.setattr(places, "user_cache_dir", lambda *a, **k: str(tmp_path / "cache"))
    monkeypatch.setattr(places, "user_config_dir", lambda *a, **k: str(tmp_path / "config"))

    made = []

    def make(detect=lambda: Hardware("cpu", "4 cores", None), defer=False, updater=None, make_run=None):
        settings = Settings(tmp_path / "settings.json")
        backend = srv.Backend(str(tmp_path / "log.txt"), settings=settings, searcher=FakeSearcher(), detect=detect,
                              updater=updater or FakeUpdater(), make_run=make_run, defer_hardware=defer)
        httpd = srv.make_server(backend)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        made.append(httpd)
        backend.test_token = httpd.token
        base = f"http://127.0.0.1:{httpd.server_address[1]}"

        def call(path, body=None, raw=None):
            data = raw if raw is not None else None if body is None else json.dumps(body).encode()
            req = urllib.request.Request(base + path, data=data,
                                         headers={"X-SongToMIDI": httpd.token, "Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(req, timeout=30) as r:
                    return r.status, json.loads(r.read() or b"{}")
            except urllib.error.HTTPError as e:
                return e.code, json.loads(e.read() or b"{}")

        return backend, base, call

    yield make, srv
    for httpd in made:
        httpd.shutdown()


def test_a_damaged_settings_file_still_gives_a_window(server):
    make, _ = server
    backend, base, call = make()
    backend.settings.data["window"] = "dark"                  # not a dict: the old code failed on every start
    backend.settings.data["last_output_dir"] = ["not", "a", "path"]
    with urllib.request.urlopen(base + "/") as r:
        assert r.status == 200 and b'data-theme="system"' in r.read()
    status, hello = call("/api/hello")
    assert status == 200 and hello["prefs"]["theme"] == "system"
    sid = backend._keep_song(FakeSearcher().search("x")[0])["id"]
    status, opts = call("/api/options?song=" + sid)
    assert status == 200 and opts["folder"] and opts["length_known"] is True


def test_numbers_that_json_cannot_carry_become_null(server):
    make, _ = server
    backend, _, call = make()
    backend.hello = lambda page="": {"x": float("nan"), "y": [float("inf"), 1.5]}
    status, body = call("/api/hello")
    assert status == 200 and body == {"x": None, "y": [None, 1.5]}


def test_a_page_that_fails_gives_a_page_with_words(server):
    make, _ = server
    backend, base, call = make()
    backend.prefs = lambda: (_ for _ in ()).throw(RuntimeError("broken"))
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(base + "/")
    assert e.value.code == 500 and b"start SongToMIDI" in e.value.read()


def test_a_request_body_that_is_not_an_object_is_refused(server):
    make, _ = server
    _, _, call = make()
    status, body = call("/api/check-folder", raw=b"[1, 2]")
    assert status == 400 and body["message"]


def test_an_internal_problem_has_no_technical_words(server):
    make, _ = server
    backend, _, call = make()
    backend.check_folder = lambda folder: (_ for _ in ()).throw(AttributeError("x"))
    status, body = call("/api/check-folder", {"folder": "/tmp"})
    assert status == 500 and "AttributeError" not in json.dumps(body) and body["hint"]


def test_the_hardware_check_waits_for_the_page(server):
    make, _ = server
    calls = []
    backend, _, call = make(detect=lambda: calls.append(1) or Hardware("cpu", "4 cores", None), defer=True)
    time.sleep(0.2)
    assert calls == []                      # nothing loads PyTorch while the window starts
    call("/api/hello")
    backend._hw_thread.join(5)
    assert calls == [1] and backend.hw is not None


def test_a_failed_hardware_check_is_tried_again_then_offers_next_steps(server):
    make, _ = server
    tries = []

    def broken():
        tries.append(1)
        raise OSError("torch does not load")

    backend, _, call = make(detect=broken)
    sid = backend._keep_song(FakeSearcher().search("x")[0])["id"]
    backend._hw_thread.join(5)
    status, body = call("/api/options?song=" + sid)
    assert status == 503                    # it checks once more by itself
    backend._hw_thread.join(5)
    status, body = call("/api/options?song=" + sid)
    assert status == 500 and body["code"] == "hardware" and "Check again" in body["hint"]
    assert len(tries) == 2
    status, _ = call("/api/hardware-check", {})
    backend._hw_thread.join(5)
    assert status == 200 and len(tries) == 3


def test_start_says_when_a_conversion_runs_or_the_downloader_updates(server):
    make, _ = server
    from songtomidi.update import _refresh_lock

    gate = threading.Event()

    def held(state, opts, settings):
        gate.wait(10)
        state.stopped = True

    backend, base, call = make(make_run=in_thread(held))
    sid = backend._keep_song(FakeSearcher().search("x")[0])["id"]
    with _refresh_lock:
        status, body = call("/api/start", {"song": sid, "quality": "fast"})
    assert status == 503 and body["code"] == "downloader"
    from songtomidi.separate import MODELS

    status, body = call("/api/start", {"song": sid, "quality": MODELS[0].key})
    assert status == 200
    status, body = call("/api/start", {"song": sid, "quality": MODELS[0].key})
    assert status == 409 and body["code"] == "running"
    status, snap = call("/api/run", {})
    assert snap["job"]["quality"] == MODELS[0].key       # a page that opens again knows the choices
    status, body = call("/api/repair", {})
    assert status == 409                                  # no repair during a conversion
    gate.set()


def test_repair_starts_the_installer(server):
    make, _ = server
    backend, _, call = make()
    status, body = call("/api/repair", {})
    assert status == 200 and body["state"] == "repairing" and backend.updater.repaired == 1
    assert backend.updater.gpu is False
    call("/api/repair", {"gpu": True})                   # “Use graphics card”
    assert backend.updater.gpu is True
    backend2, _, call2 = make(updater=FakeUpdater(can_install=False))
    status, body = call2("/api/repair", {})
    assert status == 400 and body["hint"]


def test_only_the_newest_page_stays_open(server):
    make, _ = server
    backend, _, call = make()
    call("/api/hello?page=old")
    assert call("/api/ping", {"page": "old"})[1]["current"] is True
    call("/api/hello?page=new")
    assert call("/api/ping", {"page": "old"})[1]["current"] is False
    assert call("/api/ping", {"page": "new"})[1]["current"] is True
    call("/api/bye?page=old", {})                         # the old window closes: the new one stays open
    assert backend.bye_at is None
    call("/api/bye?page=new", {})
    assert backend.bye_at


def test_calls_to_the_open_window_do_not_use_a_proxy(server, monkeypatch):
    make, srv = server
    backend, base, _ = make()
    for name in ("HTTP_PROXY", "http_proxy"):
        monkeypatch.setenv(name, "http://127.0.0.1:9")          # a proxy that does not answer
    for name in ("NO_PROXY", "no_proxy"):
        monkeypatch.setenv(name, "")
    assert srv._call_open_window({"url": base + "/?t=x", "token": backend.test_token}, "ping")


def test_only_a_songtomidi_process_is_ended(server, tmp_path):
    _, srv = server
    other = subprocess.Popen(["sleep", "30"])
    ours = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)", "start.pyw"])
    try:
        time.sleep(0.3)
        assert not srv._is_songtomidi(other.pid)
        assert srv._is_songtomidi(ours.pid)
    finally:
        other.kill()
        ours.kill()


def test_a_start_while_the_terminal_version_runs_says_so(server, tmp_path, monkeypatch):
    _, srv = server
    from songtomidi.system import InstanceLock

    said, terminal = [], subprocess.Popen(["sleep", "30"])
    held = InstanceLock(tmp_path / "instance.lock")
    assert held.acquire()
    monkeypatch.setattr(srv, "_tell", said.append)
    monkeypatch.setattr(srv, "_ask", lambda m: pytest.fail("it does answer"))
    try:
        srv.write_marker(tmp_path, {"pid": terminal.pid, "terminal": True})
        assert srv._second_start(InstanceLock(tmp_path / "instance.lock"), tmp_path) == 0
    finally:
        terminal.kill()
        held.release()
    assert len(said) == 1 and "terminal window" in said[0]


def test_a_second_start_does_not_start_a_new_log(server, tmp_path, monkeypatch):
    _, srv = server
    from songtomidi.settings import cache_dir
    from songtomidi.system import InstanceLock

    cache = cache_dir()
    cache.mkdir(parents=True, exist_ok=True)
    log_file = cache / "songtomidi.log"
    log_file.write_text("the open window writes here\n", encoding="utf-8")
    held = InstanceLock(cache / "instance.lock")
    # another process holds the lock: the open window
    holder = subprocess.Popen([sys.executable, "-c",
                               "import sys, time; sys.path.insert(0, sys.argv[1]);"
                               "from songtomidi.system import InstanceLock; from pathlib import Path;"
                               "l = InstanceLock(Path(sys.argv[2])); print(l.acquire(), flush=True); time.sleep(30)",
                               str(Path(srv.__file__).resolve().parents[2]), str(cache / "instance.lock")],
                              stdout=subprocess.PIPE, text=True)
    try:
        assert holder.stdout.readline().strip() == "True"
        monkeypatch.setattr(srv, "_second_start", lambda lock, c: 0)
        root = logging.getLogger()
        saved = root.handlers[:]
        try:
            assert srv.main() == 0
        finally:
            for h in root.handlers:
                h.close()
            root.handlers[:] = saved
        assert log_file.read_text(encoding="utf-8").startswith("the open window writes here")
        assert not (cache / "songtomidi.1.log").exists()
    finally:
        holder.kill()
        held.release()


def test_newer_words_cancel_the_searches_that_wait():
    s = Searcher(ytm=object(), wide=lambda *a: [])
    waiting = Future()
    s._waiting["old words"] = [waiting]
    s._drop_waiting("new words")
    assert waiting.cancelled() and "old words" not in s._waiting


def test_a_replaced_wide_search_is_not_kept_as_empty():
    gate = threading.Event()
    started = []

    def wide(prefix, q, n):
        started.append(q)
        gate.wait(5)
        return []

    from songtomidi import search as S

    s = Searcher(ytm=object(), wide=wide)
    old_jobs = s._wide_jobs("first words", ("ytsearch",))
    s._wide_jobs("second words", ("ytsearch",))
    gate.set()
    for j in old_jobs.values():
        if j.cancelled():
            again = s._wide_jobs("first words", ("ytsearch",))
            assert not again["ytsearch"].cancelled()      # asked again: it searches again
    S._wide_executor()


def test_the_print_page_key_reads_only_the_score_sheet(server, monkeypatch):
    make, srv = server
    backend, base, call = make()
    opened = []
    monkeypatch.setattr("webbrowser.open", lambda url: opened.append(url) or True)
    backend.url = base + "/?t=" + backend.test_token
    backend.score = lambda: {"parts": []}
    status, _ = call("/api/print-score", {})
    assert status == 200 and opened and backend.test_token not in opened[0]     # the window's key stays in the window
    key = opened[0].split("t=")[1]

    def get(path, k):
        req = urllib.request.Request(base + path, headers={"X-SongToMIDI": k})
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status
        except urllib.error.HTTPError as e:
            return e.code

    assert get("/api/score", key) == 200
    assert get("/api/hello", key) == 403 and get("/api/run", key) == 403
    backend.print_tokens[key] = 0                                            # 30 minutes later
    assert get("/api/score", key) == 403
    assert get("/api/hello", "é" * 10) == 403                                 # no crash on other characters


def test_a_wrong_length_is_refused(server):
    make, _ = server
    backend, base, _ = make()
    import http.client

    port = int(base.rsplit(":", 1)[1])
    for length in ("-1", "abc"):
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        c.putrequest("POST", "/api/prefs")
        c.putheader("X-SongToMIDI", backend.test_token)
        c.putheader("Content-Length", length)
        c.endheaders()
        r = c.getresponse()                        # an answer at once (the old code waited for ever on "-1")
        assert r.status == 400
        c.close()


def test_the_window_key_file_is_private_and_album_art_comes_from_known_hosts(tmp_path):
    from songtomidi.gui import server as srv

    srv.write_marker(tmp_path, {"url": "http://127.0.0.1:1/?t=k", "token": "k"})
    if os.name != "nt":
        assert (tmp_path / "window.json").stat().st_mode & 0o077 == 0
    assert srv.Backend.safe_thumb("https://i.ytimg.com/vi/x/hq.jpg")
    assert srv.Backend.safe_thumb("https://lh3.googleusercontent.com/abc")
    for bad in ("http://i.ytimg.com/x.jpg", "https://evil.example/x.jpg", "https://ytimg.com.evil.example/x",
                "https://user@i.ytimg.com/x", "javascript:alert(1)", ""):
        assert srv.Backend.safe_thumb(bad) == ""


def test_try_again_right_after_a_failure(server):
    """The run has told that it failed, and its process still deletes the work folder."""
    make, _ = server
    ended, gate = [], threading.Event()

    def fails(state, opts, settings):
        if not ended:
            state.fail("The disk is full.", "Delete files.")
            gate.wait(10)

    backend, _, call = make(make_run=in_thread(fails))
    sid = backend._keep_song(FakeSearcher().search("x")[0])["id"]
    body = {"song": sid, "quality": "fast"}
    assert call("/api/start", body)[0] == 200
    while call("/api/run", {})[1]["status"] != "failed":
        time.sleep(0.01)
    first = backend.run
    monkey = first.end
    first.end = lambda: (ended.append(1), gate.set(), monkey())
    assert call("/api/start", body)[0] == 200 and ended and backend.run is not first


def test_only_a_problem_of_the_downloader_gets_a_new_downloader(server):
    make, _ = server
    backend, _, _ = make()
    asked = []
    backend._refresh_downloader_now = lambda: asked.append(1) or True

    class Failed:
        alive, stop_sent, exitcode = False, None, 0

        def __init__(self, code):
            self.code = code

        def read(self):
            return {"error": "x", "error_hint": "the correct hint", "error_code": self.code,
                    "steps": [{"key": "download", "status": "failed", "elapsed": 1}]}, {}

    backend.song, backend.sid = FakeSearcher().search("x")[0], "s"
    backend.run = Failed("")                               # a silent file, a full disk
    assert backend.snapshot([])["error"]["hint"] == "the correct hint" and not asked
    backend.run = Failed("downloader")
    assert "downloader" in backend.snapshot([])["error"]["hint"] and asked


def test_two_changes_of_the_settings_at_the_same_moment(server):
    make, _ = server
    backend, _, _ = make()
    for i in range(30):
        theme, text = ("dark", "large") if i % 2 else ("light", "standard")
        jobs = [threading.Thread(target=backend.save_prefs, args=(body,)) for body in ({"theme": theme}, {"text": text})]
        for j in jobs:
            j.start()
        for j in jobs:
            j.join()
        assert (backend.prefs()["theme"], backend.prefs()["text"]) == (theme, text)


def test_only_messages_for_the_user_are_shown_for_a_link(server, monkeypatch, tmp_path):
    make, _ = server
    backend, _, call = make()
    from songtomidi import search

    def technical(url, searcher):
        raise ValueError("Expecting value: line 1 column 1 (char 0)")

    monkeypatch.setattr(search, "song_from_url", technical)
    status, body = call("/api/resolve", {"text": "https://example.com/x"})
    assert status == 502 and "could not read that link" in body["message"]
    file = tmp_path / "my song.wav"
    file.write_bytes(b"RIFF")
    assert call("/api/resolve", {"text": file.as_uri()})[1]["song"]["title"] == "my song"
    monkeypatch.setenv("MY_MUSIC", str(tmp_path))
    assert call("/api/resolve", {"text": "$MY_MUSIC/my song.wav"})[1]["song"]["title"] == "my song"
    assert "no audio file" in call("/api/resolve", {"text": "file:///nowhere/x.mp3"})[1]["message"]


def test_a_folder_name_that_is_not_possible(server):
    make, _ = server
    _, _, call = make()
    status, body = call("/api/check-folder", {"folder": "/tmp/" + "x" * 300})
    assert status == 400 and "cannot save files in that folder" in body["message"]


def test_a_large_request_that_is_refused_does_not_break_the_next_one(server):
    import http.client

    make, _ = server
    backend, base, _ = make()
    c = http.client.HTTPConnection(base.removeprefix("http://"), timeout=5)
    head = {"X-SongToMIDI": backend.test_token, "Content-Type": "application/json"}
    c.request("POST", "/api/yamaha-piece", b"{" + b" " * (1 << 20) + b"}", head)
    r = c.getresponse()
    assert r.status == 400 and r.read() and r.will_close
