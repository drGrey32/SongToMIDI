"""Updates: is there a newer SongToMIDI, get it, and let the installer put it in place.

The window checks once a day (in the background, with no data about the user: one small file is read from GitHub).
"Install update" downloads the new version, checks it, and starts the installer of the new version; SongToMIDI then
closes. The installer waits until SongToMIDI has closed, replaces the program files (the settings, the models and the
MIDI files stay where they are), installs new parts only when the new version needs them, and starts SongToMIDI again.

YouTube changes often, and then the downloader (yt-dlp) needs its newest version. The installed copy gets it once a
week, and at once after a download failed.
"""
from __future__ import annotations

import io
import logging
import os
import re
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
from .system import APP_ROOT, installed_copy

log = logging.getLogger("songtomidi")

REPO = "drGrey32/SongToMIDI"
BRANCH = "main"
VERSION_URL = f"https://raw.githubusercontent.com/{REPO}/{BRANCH}/src/songtomidi/__init__.py"
ZIP_URL = f"https://github.com/{REPO}/archive/refs/heads/{BRANCH}.zip"
CHECK_EVERY = 24 * 3600
DOWNLOADER_EVERY = 7 * 24 * 3600
MAX_ZIP = 300 * 1024 * 1024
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


def fetch_latest(timeout: float = 8.0) -> str:
    with urllib.request.urlopen(_get(VERSION_URL), timeout=timeout) as r:
        text = r.read(64 * 1024).decode("utf-8", "replace")
    found = version_in(text)
    if not parse_version(found):
        raise ValueError("no version in the answer")
    return found


def safe_extract(data: bytes, dest: Path) -> Path:
    """Unpack a ZIP file into dest, refusing paths that would leave dest. Returns the folder with pyproject.toml."""
    dest = dest.resolve()
    dest.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        for info in z.infolist():
            target = (dest / info.filename).resolve()
            if not target.is_relative_to(dest):
                raise ValueError(f"unsafe path in the update: {info.filename}")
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
    """The command that starts the installer in update mode (or repair mode), and the Popen options.

    Windows: the installer runs with this program's own Python in a new console window. PowerShell is not used, so a
    computer that blocks PowerShell scripts can still update. macOS and Linux: install.sh in a terminal window."""
    extra = (["--repair"] if repair else []) + (["--gpu"] if gpu else [])
    if sys.platform == "win32":
        return ([console_python(), "-X", "utf8", str(source / "installer.py"), "install", "--update", "--wait-pid",
                 str(pid), *extra],
                {"creationflags": getattr(subprocess, "CREATE_NEW_CONSOLE", 0), "cwd": str(source)})
    script = f'bash "{source}/install.sh" --update --wait-pid {pid}' + "".join(" " + x for x in extra)
    if sys.platform == "darwin":
        cmd_file = Path(tempfile.gettempdir()) / f"SongToMIDI-{'repair' if repair else 'update'}-{os.getpid()}.command"
        cmd_file.write_text(f"#!/bin/bash\n{script}\n", encoding="utf-8")
        cmd_file.chmod(0o755)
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

    proc = subprocess.Popen(cmd, **kw)  # noqa: S603
    lock = InstanceLock(Path(cache) / "install.lock")
    deadline = time.monotonic() + seconds
    watch = sys.platform == "win32" or cmd[0] != "open"     # "open" (macOS) ends at once by design
    while time.monotonic() < deadline:
        if not lock.acquire():
            return True                                         # the installer holds the lock: it runs
        lock.release()
        if watch and proc.poll() is not None:
            log.info("the installer stopped at once with code %s", proc.returncode)
            return False
        time.sleep(0.25)
    log.info("the installer did not start in %.0f s", seconds)
    return False


class Updater:
    """The update state the window shows: current, checking, available, downloading, starting, failed."""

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
        if is_newer(known):
            self.state, self.latest = "available", known

    def info(self) -> dict:
        with self.lock:
            return self.info_unlocked()

    def check(self, force: bool = False) -> dict:
        """Ask GitHub for the newest version (at most once a day unless force)."""
        with self.lock:
            if self.state in ("checking", "downloading", "starting", "repairing"):
                return self.info_unlocked()
            last = float(self.settings.data.get("update_checked_at") or 0)
            if not force and time.time() - last < CHECK_EVERY:
                return self.info_unlocked()
            self.state, self.message = "checking", ""
        try:
            latest = self.fetch()
        except Exception as e:  # noqa: BLE001
            log.info("update check failed: %s", e)
            closed = isinstance(e, urllib.error.HTTPError) and e.code in (401, 403, 404)
            if closed:          # the place of the updates is not open to this copy: do not ask again on every start
                self.settings.set("update_checked_at", time.time())
                try:
                    self.settings.save()
                except OSError:
                    pass
            with self.lock:
                if is_newer(self.latest):
                    self.state, self.message = "available", ""
                elif closed and not force:
                    self.state, self.message = "idle", ""       # a check in the background: show nothing
                else:
                    self.state = "failed"
                    self.message = ("SongToMIDI cannot get updates from GitHub. Get a new version from the place "
                                    "where you got SongToMIDI." if closed else
                                    "SongToMIDI could not check for updates. Check the internet connection, then "
                                    "try again.")
                return self.info_unlocked()
        self.settings.set("update_checked_at", time.time())
        self.settings.set("update_latest", latest)
        try:
            self.settings.save()
        except OSError:
            pass
        with self.lock:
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
            self.state, self.progress, self.message = "downloading", 0.0, ""
        threading.Thread(target=self._install, args=(Path(cache), pid, quit_app, download or self._download),
                         daemon=True, name="update").start()
        return self.info()

    def _download(self) -> bytes:
        with urllib.request.urlopen(_get(ZIP_URL), timeout=30) as r:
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
            data = download()
            folder = cache / "update" / f"{int(time.time())}"
            source = safe_extract(data, folder)
            found = version_in((source / "src" / "songtomidi" / "__init__.py").read_text(encoding="utf-8"))
            if not parse_version(found):
                raise ValueError("the update has no version number")
            cmd, kw = installer_command(source, pid)
            log.info("starting the update to %s: %s", found, cmd)
            with self.lock:
                self.progress, self.latest = 1.0, found
            started = start_installer(cmd, kw, cache)
        except Exception as e:  # noqa: BLE001
            log.exception("the update could not start")
            with self.lock:
                self.state, self.progress = "failed", None
                self.message = ("The update could not be downloaded. Check the internet connection, then try again."
                                if isinstance(e, OSError) else
                                "The update could not start. Try again. If it does not work, get the new version from "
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
            except Exception:  # noqa: BLE001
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


def update_status_file(cache: Path) -> Path:
    return Path(cache) / "update-result.json"


# ---- the YouTube downloader ------------------------------------------------------------------------------------------

_refresh_lock = threading.Lock()


def refresh_downloader(settings, force: bool = False, run=subprocess.run) -> bool:
    """pip install --upgrade yt-dlp in this program's own Python (installed copies only). True when it ran."""
    if not installed_copy() or not _refresh_lock.acquire(blocking=False):
        return False
    try:
        last = float(settings.data.get("downloader_checked_at") or 0)
        if not force and time.time() - last < DOWNLOADER_EVERY:
            return False
        python = console_python()
        pkgs = ["yt-dlp[default]"]
        try:
            from importlib.metadata import version

            major = int(version("ytmusicapi").split(".")[0])
            pkgs.append(f"ytmusicapi<{major + 1}")          # a new major version can change how search works
        except Exception:  # noqa: BLE001
            pass
        log.info("getting the newest YouTube downloader")
        result = run([python, "-m", "pip", "install", "--upgrade", "--disable-pip-version-check", "--quiet", *pkgs],
                     capture_output=True, text=True, timeout=600, creationflags=NO_WINDOW, cwd=str(APP_ROOT))
        settings.set("downloader_checked_at", time.time())
        try:
            settings.save()
        except OSError:
            pass
        if result.returncode:
            log.info("the downloader update failed: %s", (result.stderr or "")[-500:])
        return result.returncode == 0
    except Exception as e:  # noqa: BLE001
        log.info("the downloader update failed: %s", e)
        return False
    finally:
        _refresh_lock.release()
