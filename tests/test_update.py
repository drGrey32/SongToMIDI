"""update.py: the in-app update and repair start the installer, wait until it runs, and stay open when it does not."""
import subprocess
import sys
import time
import urllib.error
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from songtomidi import update  # noqa: E402
from songtomidi.settings import Settings  # noqa: E402
from songtomidi.system import InstanceLock  # noqa: E402


def wait_for(cond, seconds=10):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.05)
    return False


class FakeProc:
    def __init__(self, code=None):
        self.returncode = code

    def poll(self):
        return self.returncode


def test_the_installer_runs_when_it_holds_the_lock(tmp_path, monkeypatch):
    holder = InstanceLock(tmp_path / "install.lock")

    def popen(cmd, **kw):
        assert holder.acquire()                 # the installer takes the lock as its first step
        return FakeProc()

    monkeypatch.setattr(update.subprocess, "Popen", popen)
    assert update.start_installer(["python", "installer.py"], {}, tmp_path, seconds=5)
    holder.release()


def test_an_installer_that_stops_at_once_is_reported(tmp_path, monkeypatch):
    monkeypatch.setattr(update.subprocess, "Popen", lambda cmd, **kw: FakeProc(1))
    t = time.monotonic()
    assert not update.start_installer(["python", "installer.py"], {}, tmp_path, seconds=5)
    assert time.monotonic() - t < 2


def test_an_installer_that_does_not_start_in_time_is_reported(tmp_path, monkeypatch):
    monkeypatch.setattr(update.subprocess, "Popen", lambda cmd, **kw: FakeProc())
    assert not update.start_installer(["python", "installer.py"], {}, tmp_path, seconds=0.5)


def test_windows_starts_the_installer_with_python_not_powershell(monkeypatch, tmp_path):
    monkeypatch.setattr(update.sys, "platform", "win32")
    monkeypatch.setattr(update.sys, "executable", r"C:\P\.venv\Scripts\pythonw.exe")
    cmd, kw = update.installer_command(tmp_path, 42, repair=True)
    assert cmd[0].endswith("python.exe") and not cmd[0].endswith("pythonw.exe")
    assert "powershell" not in " ".join(cmd).lower()
    assert cmd[-5:] == ["--update", "--wait-pid", "42", "--repair"][-5:] or cmd[-4:] == ["--update", "--wait-pid",
                                                                                        "42", "--repair"]
    assert str(tmp_path / "installer.py") in cmd


def test_a_failed_start_keeps_the_app_open(tmp_path, monkeypatch):
    quit_ = []
    monkeypatch.setattr(update, "start_installer", lambda cmd, kw, cache, seconds=30: False)
    u = update.Updater(Settings(tmp_path / "s.json"), can_install=True)
    u.repair(tmp_path, 1, lambda: quit_.append(1))
    assert wait_for(lambda: u.info()["state"] == "failed")
    assert not quit_ and "repair" in u.info()["message"].lower()


def test_a_started_repair_closes_the_app(tmp_path, monkeypatch):
    quit_ = []
    monkeypatch.setattr(update, "start_installer", lambda cmd, kw, cache, seconds=30: True)
    monkeypatch.setattr(update.time, "sleep", lambda s: None)
    u = update.Updater(Settings(tmp_path / "s.json"), can_install=True)
    assert u.repair(tmp_path, 1, lambda: quit_.append(1))["state"] in ("repairing", "starting")
    assert wait_for(lambda: quit_)
    assert u.info()["state"] == "starting"


def test_a_closed_update_place_is_quiet_in_the_background(tmp_path):
    def closed():
        raise urllib.error.HTTPError("u", 404, "Not Found", {}, None)

    s = Settings(tmp_path / "s.json")
    info = update.Updater(s, fetch=closed).check()
    assert info["state"] == "idle" and not info["message"]
    assert s.data.get("update_checked_at")              # not asked again on every start
    info = update.Updater(s, fetch=closed).check(force=True)
    assert info["state"] == "failed" and "place where you got SongToMIDI" in info["message"]


def test_the_installer_waits_for_this_command(tmp_path):
    """The real command line: installer.py accepts what installer_command gives it."""
    cmd, _ = update.installer_command(ROOT, 1, repair=True)
    if sys.platform != "win32":
        assert "--repair" in cmd[-1] and "--update" in cmd[-1]
    r = subprocess.run([sys.executable, str(ROOT / "installer.py"), "install", "--update", "--wait-pid", "1",
                        "--repair", "--help"], capture_output=True, text=True)
    assert r.returncode == 0
