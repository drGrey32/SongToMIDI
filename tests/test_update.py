"""update.py: the in-app update and repair start the installer, wait until it runs, and stay open when it does not."""
import errno
import hashlib
import http.client
import io
import json
import subprocess
import sys
import time
import urllib.error
import zipfile
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from songtomidi import sign as S  # noqa: E402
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


def test_a_terminal_program_that_hands_over_is_not_a_failure(tmp_path, monkeypatch):
    """gnome-terminal ends at once with code 0; the installer then runs in the window that is open."""
    holder, looks = InstanceLock(tmp_path / "install.lock"), []

    class HandsOver(FakeProc):
        def poll(self):
            looks.append(1)
            if len(looks) == 3:
                holder.acquire()
            return 0

    monkeypatch.setattr(update.sys, "platform", "linux")
    monkeypatch.setattr(update.subprocess, "Popen", lambda cmd, **kw: HandsOver(0))
    assert update.start_installer(["/usr/bin/gnome-terminal", "--", "bash"], {}, tmp_path, seconds=5)
    holder.release()
    assert not update.start_installer(["bash", "-c", "x"], {}, tmp_path, seconds=5)


def test_a_check_does_not_change_an_update_that_runs(tmp_path):
    s = Settings(tmp_path / "s.json")
    u = update.Updater(s, can_install=True)
    for answer in (lambda: {"version": "9.0.0"}, lambda: {}["no"]):
        def fetch(answer=answer):
            u.state = "downloading"                          # the user clicks "Install update" while the check runs
            return answer()
        u.fetch, u.state = fetch, "available"
        assert u.check(force=True)["state"] == "downloading"


def test_the_reason_when_an_update_does_not_download(tmp_path, monkeypatch):
    manifest, sig = release(FILES)
    for error, words in ((OSError(errno.ENOSPC, "No space left on device"), "disk is full"),
                         (http.client.IncompleteRead(b"x"), "could not be downloaded"), (zipfile.BadZipFile("cut"), "could not be downloaded"),
                         (KeyError("x"), "could not start")):
        u = update.Updater(Settings(tmp_path / "s.json"), can_install=True, fetch=fetcher(monkeypatch, manifest, sig))
        u.check(force=True)

        def broken(tag, error=error):
            raise error
        u.install(tmp_path, 1, lambda: None, download=broken)
        assert wait_for(lambda u=u: u.info()["state"] == "failed") and words in u.info()["message"]


def test_an_installer_that_does_not_start_in_time_is_reported(tmp_path, monkeypatch):
    monkeypatch.setattr(update.subprocess, "Popen", lambda cmd, **kw: FakeProc())
    assert not update.start_installer(["python", "installer.py"], {}, tmp_path, seconds=0.5)


def test_windows_starts_the_installer_with_python_not_powershell(monkeypatch, tmp_path):
    monkeypatch.setattr(update.sys, "platform", "win32")
    monkeypatch.setattr(update.sys, "executable", r"C:\P\.venv\Scripts\pythonw.exe")
    cmd, kw = update.installer_command(tmp_path, 42, repair=True)
    assert kw["env"]["SONGTOMIDI_HOME"] == str(update.APP_ROOT)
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


# ---- signed updates --------------------------------------------------------------------------------------------------

SEED = bytes(range(32))
KEY = S.b64(S.public_key(SEED))


def test_ed25519_agrees_with_rfc_8032():
    seed = bytes.fromhex("4ccd089b28ff96da9db6c346ec114e0f5b8a319f35aba624da8cf6ed4fb8a6fb")
    assert S.public_key(seed).hex() == "3d4017c3e843895a92b70aa74d1b7ebc9c982ccf2ec4968cc0cd55f12af4660c"
    sig = S.sign(seed, b"\x72")
    assert sig.hex() == ("92a009a9f0d4cab8720e820b5f642540a2b27b5416503f8fb3762223ebdb69da"
                         "085ac1e43e15996e458f3613d0f11d8c387b2eaeb4302aeeb00d291612bb0c00")
    assert S.verify(S.public_key(seed), b"\x72", sig)
    assert not S.verify(S.public_key(seed), b"\x73", sig)
    s = int.from_bytes(sig[32:], "little") + S._Q                      # the same signature in a second form
    assert not S.verify(S.public_key(seed), b"\x72", sig[:32] + s.to_bytes(32, "little"))


def release(files: dict, version="9.0.0", seed=SEED):
    info = {"app": "SongToMIDI", "version": version, "tag": f"v{version}",
            "files": {k: hashlib.sha256(v.encode()).hexdigest() for k, v in files.items()}}
    manifest = json.dumps(info).encode()
    return manifest, S.b64(S.sign(seed, manifest))


def zip_of(files: dict, top="SongToMIDI-9.0.0") -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, text in files.items():
            z.writestr(f"{top}/{name}", text)
    return buf.getvalue()


FILES = {"pyproject.toml": "[project]\n", "src/songtomidi/__init__.py": '__version__ = "9.0.0"\n',
         "installer.py": "print('install')\n", "install.sh": "echo install\n"}


def fetcher(monkeypatch, manifest, sig):
    answers = {update.MANIFEST_URL: manifest, update.SIGNATURE_URL: sig.encode()}
    monkeypatch.setattr(update, "_read", lambda url, limit, timeout: answers[url])
    return lambda: update.fetch_latest(keys=(KEY,))


def test_only_a_release_signed_with_our_key_counts(monkeypatch):
    manifest, sig = release(FILES)
    assert fetcher(monkeypatch, manifest, sig)()["version"] == "9.0.0"
    other = S.b64(S.sign(bytes(32), manifest))                      # signed, but with another key
    for bad in ((manifest, other), (manifest.replace(b"9.0.0", b"9.0.1"), sig), (manifest, "not base64!")):
        try:
            fetcher(monkeypatch, *bad)()
        except S.BadRelease:
            continue
        raise AssertionError("an unsigned release was accepted")
    try:
        update.fetch_latest(keys=())
        raise AssertionError("no key: no update")
    except S.BadRelease:
        pass


def install_with(tmp_path, monkeypatch, manifest, sig, data):
    started = []
    monkeypatch.setattr(update, "start_installer", lambda cmd, kw, cache, seconds=30: started.append(cmd) or True)
    monkeypatch.setattr(update.time, "sleep", lambda s: None)
    u = update.Updater(Settings(tmp_path / "s.json"), can_install=True, fetch=fetcher(monkeypatch, manifest, sig))
    assert u.check(force=True)["state"] == "available"
    quit_ = []
    u.install(tmp_path, 1, lambda: quit_.append(1), download=lambda tag: data)
    assert wait_for(lambda: u.info()["state"] in ("failed", "starting") and (quit_ or u.info()["state"] == "failed"))
    return u.info(), started


def test_a_signed_update_with_the_same_files_installs(tmp_path, monkeypatch):
    manifest, sig = release(FILES)
    info, started = install_with(tmp_path, monkeypatch, manifest, sig, zip_of(FILES))
    assert info["state"] == "starting" and started


def test_an_update_with_a_changed_or_extra_file_does_not_run(tmp_path, monkeypatch):
    manifest, sig = release(FILES)
    for files in (dict(FILES, **{"installer.py": "import evil\n"}), dict(FILES, **{"src/songtomidi/evil.py": "x"}),
                  {k: v for k, v in FILES.items() if k != "install.sh"}):
        info, started = install_with(tmp_path / str(len(files)) / str(hash(str(files)) % 1000), monkeypatch,
                                     manifest, sig, zip_of(files))
        assert info["state"] == "failed" and not started
        assert "signed list" in info["message"]


def test_an_older_signed_version_is_never_installed(tmp_path, monkeypatch):
    manifest, sig = release(FILES, version="0.0.1")
    u = update.Updater(Settings(tmp_path / "s.json"), can_install=True, fetch=fetcher(monkeypatch, manifest, sig))
    assert u.check(force=True)["state"] == "current"
    try:
        u.install(tmp_path, 1, lambda: None, download=lambda tag: b"")
        raise AssertionError("an older version was offered")
    except RuntimeError:
        pass


def test_the_update_command_quotes_the_folder(tmp_path, monkeypatch):
    monkeypatch.setattr(update.sys, "platform", "linux")
    monkeypatch.setattr(update.shutil, "which", lambda name: None)
    folder = tmp_path / 'a"b $(touch PWNED)'
    cmd, _ = update.installer_command(folder, 7)
    import shlex
    # the installer puts the update in the folder of this copy, also when the user chose another one (SONGTOMIDI_HOME)
    assert shlex.split(cmd[-1]) == ["env", f"SONGTOMIDI_HOME={update.APP_ROOT}", "bash", str(folder / "install.sh"), "--update",
                                    "--wait-pid", "7"]


def test_the_downloader_waits_until_a_release_is_3_days_old():
    day = 24 * 3600
    now = 1_000 * day

    def rel(age, yanked=False):
        t = datetime.fromtimestamp(now - age, UTC).isoformat().replace("+00:00", "Z")
        return [{"upload_time_iso_8601": t, "yanked": yanked}]

    info = {"releases": {"2026.12.1": rel(10 * day), "2026.12.15": rel(4 * day), "2026.12.19": rel(1 * day),
                         "2026.12.16": rel(5 * day, yanked=True), "2026.12.20.dev0": rel(9 * day)}}
    assert update.settled_version(info, now=now) == "2026.12.15"
    assert update.settled_version(info, now=now, min_age=0.5 * day) == "2026.12.19"
    assert update.settled_version({"releases": {}}, now=now) == ""


def test_a_damaged_check_time_does_not_stop_the_update_check(tmp_path, monkeypatch):
    s = Settings(tmp_path / "s.json")
    s.set("update_checked_at", "yesterday")
    manifest, sig = release(FILES)
    assert update.Updater(s, fetch=fetcher(monkeypatch, manifest, sig)).check()["state"] == "available"


def test_every_release_key_is_a_real_public_key():
    assert update.PUBLIC_KEYS, "a version without a release key can never update again (CLAUDE.md)"
    for key in update.PUBLIC_KEYS:
        raw = S.unb64(key)
        assert len(raw) == 32 and S._decompress(raw) is not None


def test_the_signing_workflow_runs_no_outside_code_and_keeps_the_key_in_one_job():
    import importlib.util
    root = Path(__file__).resolve().parent.parent
    flow = (root / ".github" / "workflows" / "sign-release.yml").read_text(encoding="utf-8")
    assert "uses:" not in flow                              # no actions from other repositories
    assert "pull_request" not in flow                       # code from a fork never runs with the key
    assert flow.count("secrets.") == 1 and flow.index("secrets.") > flow.index("environment: release")
    spec = importlib.util.spec_from_file_location("release_tool", root / "tools" / "release.py")
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)
    answers = {"src/songtomidi/__init__.py": b"__version__ = '0.18.0'\n", "release/latest.json": b'{"version": "0.17.9"}'}
    tool.git = lambda *a: answers[a[1].partition(":")[2]]
    assert tool.pending("HEAD", "HEAD") == 0
    answers["release/latest.json"] = b'{"version": "0.18.0"}'
    assert tool.pending("HEAD", "HEAD") == 3
    answers["src/songtomidi/__init__.py"] = b""
    assert tool.pending("HEAD", "HEAD") == 1                    # an error is not "nothing to sign"
    assert "3)" in flow and '= 3 ]' in (root / "tools" / "sign-release.sh").read_text(encoding="utf-8")
