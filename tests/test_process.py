"""SongToMIDI as a program: the conversion process (stop, crash, hang), one copy at a time, clean-up after a crash,
settings that two processes share, the record of an interrupted conversion, and updates."""
import io
import json
import os
import subprocess
import sys
import time
import zipfile
from pathlib import Path

import pytest

from songtomidi import system
from songtomidi.pipeline import Options
from songtomidi.search import Song
from songtomidi.settings import Settings

ESTIMATES = {"find": 1, "download": 5, "split": 10, "notes": 10, "combine": 2, "save": 1}


@pytest.fixture()
def dirs(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    (tmp_path / "out").mkdir()
    return tmp_path


def options(tmp_path, score=False):
    return Options(song=Song("Test", "Band", seconds=60.0, url="https://x"), quality="fast", out_dir=tmp_path / "out",
                   file_name="Band - Test.mid", score=score)


def wait_for(fn, seconds=30.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if fn():
            return True
        time.sleep(0.05)
    return False


def start(dirs, target):
    from songtomidi.worker import ProcessRun

    settings = Settings(dirs / "settings.json")
    return ProcessRun(options(dirs), str(settings.path), str(dirs / "log.txt"), ESTIMATES, "Test — Band",
                      f"fake_targets:{target}")


# ---- the conversion process --------------------------------------------------------------------------------------

def test_a_conversion_in_its_own_process(dirs):
    run = start(dirs, "quick")
    assert wait_for(lambda: not run.alive and run.ended_cleanly)
    view, data = run.read()
    assert view["finished"] and view["final"]["file"] == "Band - Test.mid"
    assert {"env:song", "env:bass", "final:0"} <= set(data)
    assert all(isinstance(v, list) for v in data.values())          # plain lists: ready for JSON
    assert (dirs / "out" / "Band - Test.mid").read_bytes() == b"MThd"
    # the speed it measured is saved, and the window's own settings are not lost
    assert "split:fast:cpu" in Settings(dirs / "settings.json").data["rates"]
    assert "conversion process" in (dirs / "log.txt").read_text()


def test_the_last_report_is_never_lost(dirs):
    """The note blocks of the Done view: the data of the last report must arrive before the process ends."""
    run = start(dirs, "slow_last_report")
    assert wait_for(lambda: not run.alive and run.ended_cleanly)
    view, data = run.read()
    assert view["finished"] and {"final:0", "env:song", "env:bass"} <= set(data)


def test_show_score_sheet_reaches_the_conversion_process(dirs):
    run = start(dirs, "score_switch")
    assert wait_for(lambda: run.read()[0] is not None)
    run.set_score(True)
    assert wait_for(lambda: not run.alive and run.ended_cleanly)
    assert run.read()[0]["final"]["note"] == "score=True"
    run.set_score(False)                    # the process has ended: no error


def test_stop_asks_first(dirs):
    run = start(dirs, "stoppable")
    assert wait_for(lambda: run.read()[0] is not None)
    run.stop()
    assert wait_for(lambda: not run.alive)
    assert run.read()[0]["stopped"] and run.exitcode == 0


def test_stop_ends_a_step_that_does_not_listen(dirs):
    from songtomidi import worker

    worker.STOP_GRACE = 0.5
    run = start(dirs, "stubborn")
    assert wait_for(lambda: run.read()[0] is not None)
    t0 = time.monotonic()
    run.stop()
    assert wait_for(lambda: not run.alive, 10)
    assert time.monotonic() - t0 < 6


def test_a_hard_crash_is_reported(dirs):
    from songtomidi.worker import crash_words

    run = start(dirs, "crash")
    assert wait_for(lambda: not run.alive)
    assert not run.ended_cleanly and run.exitcode == 137
    message, hint = crash_words(run.exitcode)
    assert "unexpectedly" in message and "memory" in hint


def test_the_work_folder_goes_when_the_process_is_ended(dirs):
    from songtomidi.settings import cache_dir

    run = start(dirs, "leave_work")
    assert wait_for(lambda: any(cache_dir().glob(f"songtomidi-{run.pid}-*")))
    run.end()
    assert not run.alive
    assert not list(cache_dir().glob(f"songtomidi-{run.pid}-*"))


def test_the_conversion_ends_when_the_window_process_ends(dirs):
    """A window that crashes must not leave a conversion that holds the graphics card."""
    code = ("import sys, time; sys.path[:0] = %r\n"
            "from songtomidi.worker import ProcessRun\n"
            "from songtomidi.pipeline import Options\n"
            "from songtomidi.search import Song\n"
            "from pathlib import Path\n"
            "if __name__ == '__main__':\n"
            "    o = Options(song=Song('T', url='x'), quality='fast', out_dir=Path(%r), file_name='t.mid')\n"
            "    r = ProcessRun(o, %r, '', {}, 'T', 'fake_targets:stubborn')\n"
            "    print(r.pid, flush=True)\n"
            "    time.sleep(1.5)\n"
            "    import os; os._exit(9)\n") % (sys.path, str(dirs / "out"), str(dirs / "s.json"))
    script = dirs / "parent.py"
    script.write_text(code)
    out = subprocess.run([sys.executable, str(script)], capture_output=True, text=True, timeout=60)
    child = int(out.stdout.split()[0])
    assert wait_for(lambda: not system.pid_alive(child), 15)


# ---- one copy at a time ------------------------------------------------------------------------------------------

def test_only_one_copy_holds_the_lock(tmp_path):
    a, b = system.InstanceLock(tmp_path / "x.lock"), system.InstanceLock(tmp_path / "x.lock")
    assert a.acquire()
    assert not b.acquire()
    a.release()
    assert b.acquire()
    b.release()


def test_the_lock_goes_with_a_process_that_crashed(tmp_path):
    code = (f"import sys, os; sys.path[:0] = {sys.path!r}\n"
            "from songtomidi.system import InstanceLock\n"
            f"assert InstanceLock({str(tmp_path / 'x.lock')!r}).acquire()\n"
            "os._exit(1)\n")
    subprocess.run([sys.executable, "-c", code], timeout=30)
    lock = system.InstanceLock(tmp_path / "x.lock")
    assert lock.acquire()
    lock.release()


def test_pid_alive():
    assert system.pid_alive(os.getpid())
    p = subprocess.Popen([sys.executable, "-c", "pass"])
    p.wait()
    assert not system.pid_alive(p.pid)
    assert not system.pid_alive(0)


# ---- clean-up and logs ---------------------------------------------------------------------------------------------

def test_leftovers_of_a_crash_are_removed(tmp_path):
    cache, models = tmp_path / "cache", tmp_path / "cache" / "models"
    models.mkdir(parents=True)
    dead = subprocess.Popen([sys.executable, "-c", "pass"])
    dead.wait()
    (cache / f"songtomidi-{dead.pid}-abc").mkdir()
    (cache / f"songtomidi-{os.getpid()}-mine").mkdir()          # a running conversion: keep it
    (models / f"BS-Roformer-SW.ckpt.{dead.pid}.partial").write_bytes(b"half")
    (models / "htdemucs.yaml").write_text("keep")
    old = cache / "dropped" / "old"
    old.mkdir(parents=True)
    os.utime(old, (time.time() - 3 * 86400,) * 2)
    system.clear_leftovers(cache, models)
    assert not (cache / f"songtomidi-{dead.pid}-abc").exists()
    assert (cache / f"songtomidi-{os.getpid()}-mine").exists()
    assert not list(models.glob("*.partial")) and (models / "htdemucs.yaml").exists()
    assert not old.exists()


def test_the_log_of_a_crash_is_kept(tmp_path):
    log = tmp_path / "songtomidi.log"
    for n in range(5):
        log.write_text(f"run {n}")
        system.rotate_logs(log)
    assert not log.exists()
    assert (tmp_path / "songtomidi.1.log").read_text() == "run 4"
    assert (tmp_path / "songtomidi.3.log").read_text() == "run 2"
    assert not (tmp_path / "songtomidi.4.log").exists()


def test_a_crash_inside_a_library_is_written_down(tmp_path):
    code = (f"import sys; sys.path[:0] = {sys.path!r}\n"
            "from songtomidi.system import catch_crashes\n"
            f"catch_crashes({str(tmp_path / 'crash.log')!r})\n"
            "import faulthandler; faulthandler._sigsegv()\n")
    subprocess.run([sys.executable, "-c", code], capture_output=True, timeout=30)
    text = (tmp_path / "crash.log").read_text()
    assert "SongToMIDI" in text and "Fatal Python error" in text


def test_damaged_settings_start_fresh_and_are_kept(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text("{not json")
    s = Settings(path)
    assert s.data == {}
    assert (tmp_path / "settings.damaged.json").exists()


def test_two_processes_never_remove_each_others_settings(tmp_path):
    window, conversion = Settings(tmp_path / "s.json"), Settings(tmp_path / "s.json")
    window.set("window", {"theme": "dark"})
    window.save()
    conversion.learn_rate("notes:cpu", 120, 60)
    conversion.save()                          # it read the file before the window saved
    assert Settings(tmp_path / "s.json").data == {"window": {"theme": "dark"}, "rates": {"notes:cpu": 2.0}}
    window.reload()
    assert window.rate("notes:cpu") == 2.0


def test_files_are_written_whole(tmp_path):
    from songtomidi.pipeline import _write_whole

    def broken(tmp):
        Path(tmp).write_bytes(b"half")
        raise OSError(28, "No space left on device")

    with pytest.raises(OSError):
        _write_whole(str(tmp_path / "a.mid"), broken)
    assert list(tmp_path.iterdir()) == []
    _write_whole(str(tmp_path / "a.mid"), lambda tmp: Path(tmp).write_bytes(b"whole"))
    assert (tmp_path / "a.mid").read_bytes() == b"whole" and len(list(tmp_path.iterdir())) == 1


def test_space_check(tmp_path, monkeypatch):
    from songtomidi import pipeline

    monkeypatch.setattr(pipeline, "free_bytes", lambda p: 1_000_000_000)
    with pytest.raises(pipeline.FriendlyError, match="almost full"):
        pipeline.check_space(tmp_path, pipeline.work_bytes(600, 6), "Separating")
    pipeline.check_space(tmp_path, 10, "Separating")


# ---- updates -------------------------------------------------------------------------------------------------------

def test_versions():
    from songtomidi.update import is_newer, parse_version, version_in

    assert parse_version("0.10.2") == (0, 10, 2) and parse_version("x") == ()
    assert is_newer("0.10.0", "0.9.9") and not is_newer("0.2.0", "0.2.0") and not is_newer("", "0.1")
    assert version_in('"""x"""\n\n__version__ = "1.2.3"\n') == "1.2.3"


def test_update_check_once_a_day(tmp_path):
    from songtomidi.update import Updater

    calls = []
    s = Settings(tmp_path / "s.json")
    u = Updater(s, can_install=True, fetch=lambda: calls.append(1) or "99.0.0")
    assert u.check()["state"] == "available" and u.info()["latest"] == "99.0.0"
    assert u.check()["state"] == "available" and len(calls) == 1         # not again today
    from songtomidi import update

    update.PUBLIC_KEYS, keys = ("k",), update.PUBLIC_KEYS
    try:
        assert Updater(Settings(tmp_path / "s.json"), can_install=True).info()["state"] == "available"  # remembered
    finally:
        update.PUBLIC_KEYS = keys
    u.check(force=True)
    assert len(calls) == 2


def test_update_check_offline(tmp_path):
    from songtomidi.update import Updater

    def offline():
        raise OSError("no network")

    info = Updater(Settings(tmp_path / "s.json"), fetch=offline).check(force=True)
    assert info["state"] == "failed" and "internet" in info["message"]


def zip_of(files: dict) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, text in files.items():
            z.writestr(name, text)
    return buf.getvalue()


def test_update_check_when_github_refuses(tmp_path):
    import urllib.error
    from songtomidi.update import Updater

    def refused():
        raise urllib.error.HTTPError("https://example.invalid", 404, "Not Found", {}, None)

    info = Updater(Settings(tmp_path / "s.json"), fetch=refused).check(force=True)
    assert info["state"] == "failed"
    assert "internet" not in info["message"] and "GitHub" in info["message"]


def test_an_update_is_unpacked_safely(tmp_path):
    from songtomidi.update import safe_extract

    good = zip_of({"SongToMIDI-main/pyproject.toml": "x", "SongToMIDI-main/src/songtomidi/__init__.py": "v"})
    assert safe_extract(good, tmp_path / "a").name == "SongToMIDI-main"
    with pytest.raises(ValueError):
        safe_extract(zip_of({"../evil.txt": "x"}), tmp_path / "b")
    assert not (tmp_path / "evil.txt").exists()
    with pytest.raises(ValueError):
        safe_extract(zip_of({"other/readme.txt": "x"}), tmp_path / "c")


def test_install_update_starts_the_installer_and_quits(tmp_path, monkeypatch):
    from songtomidi import update

    started, quit_ = [], []
    holder = system.InstanceLock(tmp_path / "cache" / "install.lock")

    def popen(cmd, **kw):                   # the installer takes install.lock as its first step
        started.append(cmd)
        holder.acquire()
        return type("P", (), {"poll": lambda self: None, "returncode": None})()

    monkeypatch.setattr(update.subprocess, "Popen", popen)
    monkeypatch.setattr(update.time, "sleep", lambda s: None)
    import hashlib

    files = {"SongToMIDI-9.0.0/pyproject.toml": "x",
             "SongToMIDI-9.0.0/src/songtomidi/__init__.py": '__version__ = "9.0.0"\n',
             "SongToMIDI-9.0.0/install.sh": "", "SongToMIDI-9.0.0/install.ps1": ""}
    signed = {"version": "9.0.0", "tag": "v9.0.0",          # the signature itself: tests/test_update.py
              "files": {k.split("/", 1)[1]: hashlib.sha256(v.encode()).hexdigest() for k, v in files.items()}}
    u = update.Updater(Settings(tmp_path / "s.json"), can_install=True, fetch=lambda: signed)
    u.check(force=True)
    u.install(tmp_path / "cache", 4242, lambda: quit_.append(1), download=lambda tag: zip_of(files))
    assert wait_for(lambda: quit_, 10)
    cmd = " ".join(started[0])
    assert "4242" in cmd and ("install.sh" in cmd or "installer.py" in cmd or "SongToMIDI-update" in cmd)
    assert u.info()["state"] == "starting"


def test_install_update_needs_an_installed_copy(tmp_path):
    from songtomidi.update import Updater

    with pytest.raises(RuntimeError):
        Updater(Settings(tmp_path / "s.json"), can_install=False).install(tmp_path, 1, lambda: None)


def test_the_downloader_update_runs_only_in_an_installed_copy(tmp_path, monkeypatch):
    from songtomidi import update

    ran = []
    fake = lambda cmd, **kw: ran.append(cmd) or type("R", (), {"returncode": 0, "stderr": ""})()  # noqa: E731
    s = Settings(tmp_path / "s.json")
    monkeypatch.setattr(update, "installed_copy", lambda: False)
    assert not update.refresh_downloader(s, run=fake)
    monkeypatch.setattr(update, "installed_copy", lambda: True)
    new = lambda force: "2999.1.1"  # noqa: E731
    assert update.refresh_downloader(s, run=fake, latest=new)
    assert "yt-dlp[default]==2999.1.1" in ran[0] and "https://pypi.org/simple" in ran[0]
    assert not update.refresh_downloader(s, run=fake, latest=new)               # once a week
    assert update.refresh_downloader(s, force=True, run=fake, latest=new)
    assert not update.refresh_downloader(s, force=True, run=fake, latest=lambda force: "")   # none old enough


# ---- the window: the record of an interrupted conversion ------------------------------------------------------------

def test_an_interrupted_conversion_is_shown_once(dirs):
    from songtomidi.gui.server import Backend
    from songtomidi.hardware import Hardware
    from songtomidi.update import Updater

    journal = dirs / "run.json"
    journal.write_text(json.dumps({"song": {"title": "Hotel California", "artist": "Eagles", "url": "https://x",
                                            "seconds": 391.0, "unknown": 1}, "pid": 1}))
    s = Settings(dirs / "s.json")
    b = Backend(str(dirs / "log"), settings=s, searcher=object(), detect=lambda: Hardware("cpu", "4 cores", None),
                updater=Updater(s, can_install=False, fetch=lambda: "0"), journal=journal)
    b.read_journal()
    first = b.hello()["interrupted"]
    assert first["title"] == "Hotel California" and first["song"]["id"] in b.songs
    assert b.hello()["interrupted"] is None and not journal.exists()


def test_a_stalled_conversion_is_reported(dirs, monkeypatch):
    from songtomidi import worker
    from songtomidi.gui.server import Backend
    from songtomidi.hardware import Hardware
    from songtomidi.update import Updater

    s = Settings(dirs / "s.json")
    b = Backend(str(dirs / "log"), settings=s, searcher=object(), detect=lambda: Hardware("cpu", "4 cores", None),
                updater=Updater(s, can_install=False, fetch=lambda: "0"), run_target="fake_targets:stubborn")
    song = b._keep_song(Song("T", url="https://x", seconds=60.0))
    b.start({"song": song["id"], "quality": "fast", "folder": str(dirs / "out")})
    assert wait_for(lambda: b.run.read()[0] is not None)
    assert b.snapshot([])["silent"] is False
    monkeypatch.setattr(worker, "SILENT_AFTER", -1.0)
    assert b.snapshot([])["silent"] is True
    b.quit()
    assert not b.running and b.quit_requested


def test_no_conversion_without_disk_space(dirs, monkeypatch):
    from songtomidi import system as sysmod
    from songtomidi.gui.server import ApiError, Backend
    from songtomidi.hardware import Hardware
    from songtomidi.update import Updater

    monkeypatch.setattr(sysmod, "free_bytes", lambda p: 100_000_000)
    s = Settings(dirs / "s.json")
    b = Backend(str(dirs / "log"), settings=s, searcher=object(), detect=lambda: Hardware("cpu", "4 cores", None),
                updater=Updater(s, can_install=False, fetch=lambda: "0"), run_target=lambda *a: None)
    song = b._keep_song(Song("T", url="https://x", seconds=300.0))
    with pytest.raises(ApiError, match="almost full"):
        b.start({"song": song["id"], "quality": "fast", "folder": str(dirs / "out")})
    long_song = b._keep_song(Song("Mix", url="https://x", seconds=3 * 3600.0))
    monkeypatch.setattr(sysmod, "free_bytes", lambda p: None)
    with pytest.raises(ApiError, match="2 hours"):
        b.start({"song": long_song["id"], "quality": "fast", "folder": str(dirs / "out")})
    assert "minutes long" in b.options(b._keep_song(Song("Live", url="x", seconds=40 * 60.0))["id"])["length_note"]
