"""Updates: is there a newer SongToMIDI, get it, and let the installer put it in place.

The window checks once a day (in the background, with no data about the user: two small files are read from GitHub).
Only a signed release counts (sign.py): the list of its files and their SHA-256, signed with the owner's private key.
"Install update" downloads the tagged version, checks the signature and every file against the list, and only then
starts the installer of the new version; SongToMIDI then closes. A file that does not agree stops the update, and an
older version is never installed. The installer waits until SongToMIDI has closed, replaces the program files (the settings, the models and the
MIDI files stay where they are), installs new parts only when the new version needs them, and starts SongToMIDI again.

YouTube changes often, and then the downloader (yt-dlp) needs its newest version. The installed copy gets it once a
week, and at once after a download failed: from PyPI only, and only a release that is 3 days old (1 day after a failed
download), so that a bad release is found and withdrawn before SongToMIDI takes it.
"""
from __future__ import annotations

import errno
import http.client
import io
import json
import logging
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

from . import __version__
from .sign import BadRelease, NoKey, check_files, check_signature
from .system import APP_ROOT, installed_copy

log = logging.getLogger("songtomidi")

REPO = "drGrey32/SongToMIDI"
BRANCH = "main"
MANIFEST_URL = f"https://raw.githubusercontent.com/{REPO}/{BRANCH}/release/latest.json"
SIGNATURE_URL = f"https://raw.githubusercontent.com/{REPO}/{BRANCH}/release/latest.sig"
TAG_ZIP_URL = "https://github.com/" + REPO + "/archive/refs/tags/{tag}.zip"
# The public keys that sign the releases (base64 of 32 bytes). tools/release.py keygen makes a key pair; the private
# key never goes into the repository. Two keys at the same time are possible while a key changes.
PUBLIC_KEYS: tuple[str, ...] = (
    "K0ZdzBfwZYEzAwARZHFeLJb+vZazRvYWj4Cb4jqsQb0=",     # drGrey32, made 2026-12-21
)
CHECK_EVERY = 24 * 3600
DOWNLOADER_EVERY = 7 * 24 * 3600
DOWNLOADER_MIN_AGE = 3 * 24 * 3600   # a new yt-dlp version only when it is 3 days old: time for others to find a bad one
MAX_ZIP = 300 * 1024 * 1024
MAX_UNPACKED = 600 * 1024 * 1024
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def parse_version(text: str) -> tuple[int, ...]:
    """'0.10.2' -> (0, 10, 2). Text that is not a version -> ()."""
    m = re.match(r"\s*v?(\d+(?:\.\d+)*)", text or "")
    return tuple(int(x) for x in m.group(1).split(".")) if m else ()


def is_newer(candidate: str, current: str = __version__) -> bool:
    a, b = parse_version(candidate), parse_version(current)
    return bool(a) and a > b


def version_in(init_text: str) -> str:
    m = re.search(r'''__version__\s*=\s*["']([^"']+)["']''', init_text or "")
    return m.group(1) if m else ""


def _get(url: str) -> urllib.request.Request:
    return urllib.request.Request(url, headers={"User-Agent": f"SongToMIDI/{__version__}"})


def _read(url: str, limit: int, timeout: float) -> bytes:
    with urllib.request.urlopen(_get(url), timeout=timeout) as r:
        data = r.read(limit + 1)
    if len(data) > limit:
        raise BadRelease("the answer is larger than expected")
    return data


def fetch_latest(timeout: float = 8.0, keys=None) -> dict:
    """The newest signed release: {"version", "tag", "files"}. Raises BadRelease when the signature or the list is not
    correct, and when this copy has no key to check it with."""
    keys = PUBLIC_KEYS if keys is None else keys
    if not keys:
        raise NoKey("this copy has no key to check updates with")
    manifest = _read(MANIFEST_URL, 2 * 1024 * 1024, timeout)
    signature = _read(SIGNATURE_URL, 4096, timeout).decode("ascii", "replace")
    info = check_signature(manifest, signature, keys)
    if not parse_version(info["version"]) or not re.fullmatch(r"v\d+(\.\d+){1,3}", info["tag"]) \
            or parse_version(info["tag"]) != parse_version(info["version"]):
        raise BadRelease("the version of the update is not correct")
    return info


def safe_extract(data: bytes, dest: Path) -> Path:
    """Unpack a ZIP file into dest, refusing paths that would leave dest, links and too much data. Returns the folder
    with pyproject.toml."""
    dest = dest.resolve()
    dest.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        total = 0
        for info in z.infolist():
            target = (dest / info.filename).resolve()
            if not target.is_relative_to(dest):
                raise ValueError(f"unsafe path in the update: {info.filename}")
            if (info.external_attr >> 16) & 0o170000 == 0o120000:
                raise ValueError(f"a link in the update: {info.filename}")
            total += info.file_size
            if total > MAX_UNPACKED:
                raise ValueError("the update is larger than expected")
        z.extractall(dest)
    for p in [dest, *sorted(dest.iterdir())]:
        if p.is_dir() and (p / "pyproject.toml").is_file() and (p / "src" / "songtomidi" / "__init__.py").is_file():
            return p
    raise ValueError("the update has no SongToMIDI in it")


def console_python() -> str:
    """This program's own Python, the kind that has a console window (python.exe, not pythonw.exe)."""
    python = sys.executable
    if python.lower().endswith("pythonw.exe"):
        python = python[:-len("pythonw.exe")] + "python.exe"
    return python


def installer_command(source: Path, pid: int, repair: bool = False, gpu: bool = False) -> tuple[list[str], dict]:
    """The command that starts the installer in update mode (or repair mode), and the Popen options. SONGTOMIDI_HOME
    tells it the program folder of this copy: the user can have chosen another folder for the installation.

    Windows: the installer runs with this program's own Python in a new console window. PowerShell is not used, so a
    computer that blocks PowerShell scripts can still update. macOS and Linux: install.sh in a terminal window."""
    extra = (["--repair"] if repair else []) + (["--gpu"] if gpu else [])
    if sys.platform == "win32":
        return ([console_python(), "-X", "utf8", str(source / "installer.py"), "install", "--update", "--wait-pid",
                 str(pid), *extra],
                {"creationflags": getattr(subprocess, "CREATE_NEW_CONSOLE", 0), "cwd": str(source),
                 "env": dict(os.environ, SONGTOMIDI_HOME=str(APP_ROOT))})
    script = shlex.join(["env", f"SONGTOMIDI_HOME={APP_ROOT}", "bash", str(Path(source) / "install.sh"), "--update", "--wait-pid",
                         str(int(pid)), *extra])
    if sys.platform == "darwin":
        folder = Path(tempfile.mkdtemp(prefix="SongToMIDI-"))         # 0700: only this user can change the file
        cmd_file = folder / f"SongToMIDI-{'repair' if repair else 'update'}.command"
        cmd_file.write_text(f"#!/bin/bash\n{script}\n", encoding="utf-8")
        cmd_file.chmod(0o700)
        return (["open", "-a", "Terminal", str(cmd_file)], {"cwd": str(source)})
    for term, flag in (("x-terminal-emulator", "-e"), ("gnome-terminal", "--"), ("konsole", "-e"),
                       ("xfce4-terminal", "-x"), ("xterm", "-e")):
        exe = shutil.which(term)
        if exe:
            return ([exe, flag, "bash", "-c", script], {"cwd": str(source), "start_new_session": True})
    return (["bash", "-c", script], {"cwd": str(source), "start_new_session": True})


def start_installer(cmd: list[str], kw: dict, cache: Path, seconds: float = 30.0) -> bool:
    """Start the installer and wait until it runs: it holds install.lock while it works. False when it stopped at once
    or did not start in time (then SongToMIDI stays open)."""
    from .system import InstanceLock

    proc = subprocess.Popen(cmd, **kw)
    lock = InstanceLock(Path(cache) / "install.lock")
    deadline = time.monotonic() + seconds
    # A program that opens a terminal window (macOS "open", gnome-terminal) can end at once with code 0: the installer
    # then runs in that window
    hands_over = sys.platform != "win32" and cmd[0] != "bash"
    while time.monotonic() < deadline:
        if not lock.acquire():
            return True                                         # the installer holds the lock: it runs
        lock.release()
        if proc.poll() is not None and not (hands_over and proc.returncode == 0):
            log.info("the installer stopped at once with code %s", proc.returncode)
            return False
        time.sleep(0.25)
    log.info("the installer did not start in %.0f s", seconds)
    return False


def _remember(settings, **values):
    """Keep values in the settings. A settings file that cannot be written is no failure: SongToMIDI asks again later."""
    for key, value in values.items():
        settings.set(key, value)
    try:
        settings.save()
    except OSError as e:
        log.info("could not save the settings: %s", e)


class Updater:
    """The update state the window shows: idle, current, checking, available, downloading, repairing, starting, failed."""

    def __init__(self, settings, can_install: bool | None = None, fetch=fetch_latest):
        self.settings = settings
        self.can_install = installed_copy() if can_install is None else can_install
        self.fetch = fetch
        self.lock = threading.Lock()
        self.state = "idle"
        self.latest = ""
        self.message = ""
        self.progress: float | None = None
        known = str(settings.data.get("update_latest") or "")
        if is_newer(known) and PUBLIC_KEYS:
            self.state, self.latest = "available", known

    def info(self) -> dict:
        with self.lock:
            return self.info_unlocked()

    def check(self, force: bool = False) -> dict:
        """Ask GitHub for the newest version (at most once a day unless force)."""
        with self.lock:
            if self.state in ("checking", "downloading", "starting", "repairing"):
                return self.info_unlocked()
            try:
                last = float(self.settings.data.get("update_checked_at") or 0)
            except (TypeError, ValueError):
                last = 0.0
            if not force and time.time() - last < CHECK_EVERY:
                return self.info_unlocked()
            self.state, self.message = "checking", ""
        try:
            latest = self.fetch()["version"]
        except Exception as e:  # noqa: BLE001
            log.info("update check failed: %s", e)
            closed = isinstance(e, urllib.error.HTTPError) and e.code in (401, 403, 404)
            if isinstance(e, BadRelease) and not isinstance(e, NoKey):
                log.warning("the update on GitHub is not signed correctly: %s", e)
            if closed:          # the place of the updates is not open to this copy: do not ask again on every start
                _remember(self.settings, update_checked_at=time.time())
            with self.lock:
                if self.state != "checking":
                    return self.info_unlocked()       # the user started an update or a repair in the meantime
                if is_newer(self.latest):
                    self.state, self.message = "available", ""
                elif (closed or isinstance(e, NoKey)) and not force:
                    self.state, self.message = "idle", ""       # a check in the background: show nothing
                elif isinstance(e, NoKey):
                    self.state = "failed"
                    self.message = ("This copy of SongToMIDI cannot check updates. Get a new version from the place "
                                    "where you got SongToMIDI.")
                elif isinstance(e, BadRelease):
                    self.state = "failed"
                    self.message = ("SongToMIDI found an update that it cannot check, so it does not install it. Get "
                                    "a new version from the place where you got SongToMIDI.")
                else:
                    self.state = "failed"
                    self.message = ("SongToMIDI cannot get updates from GitHub. Get a new version from the place "
                                    "where you got SongToMIDI." if closed else
                                    "SongToMIDI could not check for updates. Check the internet connection, then "
                                    "try again.")
                return self.info_unlocked()
        _remember(self.settings, update_checked_at=time.time(), update_latest=latest)
        with self.lock:
            if self.state != "checking":
                return self.info_unlocked()
            self.latest = latest
            self.state = "available" if is_newer(latest) else "current"
            self.message = ""
            return self.info_unlocked()

    def info_unlocked(self) -> dict:
        return {"current": __version__, "latest": self.latest, "state": self.state, "message": self.message,
                "progress": self.progress, "canInstall": self.can_install}

    def install(self, cache: Path, pid: int, quit_app, download=None) -> dict:
        """Download and check the new version in the background, start its installer, then quit_app()."""
        with self.lock:
            if not self.can_install:
                raise RuntimeError("This copy of SongToMIDI was not made by the installer.")
            if self.state in ("downloading", "starting", "repairing"):
                return self.info_unlocked()
            if not is_newer(self.latest):
                raise RuntimeError("There is no newer version of SongToMIDI to install.")
            self.state, self.progress, self.message = "downloading", 0.0, ""
        threading.Thread(target=self._install, args=(Path(cache), pid, quit_app, download or self._download),
                         daemon=True, name="update").start()
        return self.info()

    def _download(self, tag: str) -> bytes:
        with urllib.request.urlopen(_get(TAG_ZIP_URL.format(tag=tag)), timeout=30) as r:
            total = int(r.headers.get("Content-Length") or 0)
            chunks, got = [], 0
            while True:
                chunk = r.read(1 << 16)
                if not chunk:
                    break
                got += len(chunk)
                if got > MAX_ZIP:
                    raise ValueError("the update is larger than expected")
                chunks.append(chunk)
                with self.lock:
                    self.progress = min(0.99, got / total) if total else None
        return b"".join(chunks)

    def _install(self, cache: Path, pid: int, quit_app, download):
        try:
            release = self.fetch()                      # again, now: the signed list of this very download
            if not is_newer(release["version"]):
                raise BadRelease("the signed release is not newer than this copy")
            data = download(release["tag"])
            folder = cache / "update" / f"{int(time.time())}"
            source = safe_extract(data, folder)
            if [p for p in folder.iterdir() if p != source]:
                raise BadRelease("the update has more than one folder")
            check_files(source, release["files"])      # every file, before any file of the update runs
            found = version_in((source / "src" / "songtomidi" / "__init__.py").read_text(encoding="utf-8"))
            if found != release["version"]:
                raise BadRelease("the version in the files is not the signed version")
            cmd, kw = installer_command(source, pid)
            log.info("starting the update to %s: %s", found, cmd)
            with self.lock:
                self.progress, self.latest = 1.0, found
            started = start_installer(cmd, kw, cache)
        except Exception as e:
            log.exception("the update could not start")
            if isinstance(e, BadRelease):
                shutil.rmtree(cache / "update", ignore_errors=True)
            with self.lock:
                self.state, self.progress = "failed", None
                if isinstance(e, BadRelease):
                    self.message = ("SongToMIDI did not install the update: its files do not agree with the signed list. "
                                    "Get a new version from the place where you got SongToMIDI.")
                elif isinstance(e, OSError) and e.errno == errno.ENOSPC:
                    self.message = "The disk is full, so the update could not be saved. Delete files that you do not need, then try again."
                elif isinstance(e, (OSError, http.client.HTTPException, zipfile.BadZipFile)):
                    self.message = "The update could not be downloaded. Check the internet connection, then try again."
                else:
                    self.message = ("The update could not start. Try again. If it does not work, get the new version from "
                                    "the place where you got SongToMIDI.")
            return
        with self.lock:
            if not started:
                self.state, self.progress = "failed", None
                self.message = ("The installer of the update did not start. Try again. If it does not work, get the "
                                "new version from the place where you got SongToMIDI.")
                return
            self.state = "starting"
        time.sleep(1.5)            # let the window show "SongToMIDI closes and opens again"
        quit_app()

    def repair(self, cache: Path, pid: int, quit_app, gpu: bool = False) -> dict:
        """Start the installer of this copy in repair mode: it checks every part, repairs what does not work, and
        starts SongToMIDI again. SongToMIDI closes when the installer runs."""
        with self.lock:
            if not self.can_install:
                raise RuntimeError("This copy of SongToMIDI was not made by the installer.")
            if self.state in ("downloading", "starting", "repairing"):
                return self.info_unlocked()
            self.state, self.progress, self.message = "repairing", None, ""

        def go():
            try:
                cmd, kw = installer_command(APP_ROOT, pid, repair=True, gpu=gpu)
                log.info("starting the repair: %s", cmd)
                started = start_installer(cmd, kw, cache)
            except Exception:
                log.exception("the repair could not start")
                started = False
            if not started:
                with self.lock:
                    self.state = "failed"
                    self.message = ("The repair did not start. Close SongToMIDI, then start the installer again "
                                    "(SongToMIDI.bat or SongToMIDI.command in the downloaded folder).")
                return
            with self.lock:
                self.state = "starting"
            time.sleep(1.0)
            quit_app()

        threading.Thread(target=go, daemon=True, name="repair").start()
        return self.info()


# ---- the YouTube downloader ------------------------------------------------------------------------------------------

_refresh_lock = threading.Lock()
PYPI_URL = "https://pypi.org/pypi/yt-dlp/json"


def settled_version(info: dict, now: float | None = None, min_age: float = DOWNLOADER_MIN_AGE) -> str:
    """The newest yt-dlp release in PyPI's answer that is at least min_age old and not withdrawn ("" when none). A bad
    release is usually found and withdrawn within hours, so SongToMIDI does not take a release on its first days."""
    from datetime import datetime

    now = time.time() if now is None else now
    best: tuple[int, ...] = ()
    found = ""
    for version, files in (info.get("releases") or {}).items():
        if not re.fullmatch(r"\d{4}\.\d{1,2}\.\d{1,2}(\.\d+)?", version) or not files:
            continue                                           # only normal releases (no test or pre-releases)
        try:
            if any(f.get("yanked") for f in files):
                continue
            first = min(datetime.fromisoformat(f["upload_time_iso_8601"]).timestamp() for f in files)
        except (KeyError, TypeError, ValueError):
            continue
        if now - first >= min_age and parse_version(version) > best:
            best, found = parse_version(version), version
    return found


def _settled_on_pypi(force: bool) -> str:
    with urllib.request.urlopen(_get(PYPI_URL), timeout=20) as r:
        # After a failed download (force) a fix is urgent: then a release of 1 day is enough
        return settled_version(json.loads(r.read(16 * 1024 * 1024)), min_age=24 * 3600 if force else DOWNLOADER_MIN_AGE)


def refresh_downloader(settings, force: bool = False, run=subprocess.run, latest=_settled_on_pypi) -> bool:
    """Install the newest yt-dlp that is at least 3 days old, in this program's own Python (installed copies only). True
    when it installed one."""
    if not installed_copy() or not _refresh_lock.acquire(blocking=False):
        return False
    try:
        try:
            last = float(settings.data.get("downloader_checked_at") or 0)
        except (TypeError, ValueError):
            last = 0.0
        if not force and time.time() - last < DOWNLOADER_EVERY:
            return False
        python = console_python()
        target = latest(force)
        if not target:
            log.info("no yt-dlp release is old enough yet")
            return False
        try:
            from importlib.metadata import PackageNotFoundError
            from importlib.metadata import version as installed

            if parse_version(installed("yt-dlp")) >= parse_version(target):
                _remember(settings, downloader_checked_at=time.time())
                return False
        except PackageNotFoundError:
            pass
        log.info("getting the YouTube downloader %s", target)
        # From PyPI only, as a built package (no setup code runs); pip changes another part only when this version needs it
        result = run([python, "-m", "pip", "install", "--disable-pip-version-check", "--quiet", "--only-binary", ":all:",
                      "--index-url", "https://pypi.org/simple", f"yt-dlp[default]=={target}"],
                     capture_output=True, text=True, timeout=600, creationflags=NO_WINDOW, cwd=str(APP_ROOT))
        _remember(settings, downloader_checked_at=time.time())
        if result.returncode:
            log.info("the downloader update failed: %s", (result.stderr or "")[-500:])
        else:                                       # this process can have the old one: its other parts would come from the new files
            for name in [m for m in sys.modules if m.startswith("yt_dlp")]:
                del sys.modules[name]
        return result.returncode == 0
    except Exception as e:  # noqa: BLE001
        log.info("the downloader update failed: %s", e)
        return False
    finally:
        _refresh_lock.release()
