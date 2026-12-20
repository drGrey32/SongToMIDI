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


def installer_command(source: Path, pid: int) -> tuple[list[str], dict]:
    """The command that starts the installer of the new version in update mode, and the Popen options."""
    if sys.platform == "win32":
        return ([os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "WindowsPowerShell", "v1.0",
                              "powershell.exe"),
                 "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(source / "install.ps1"),
                 "-Update", "-WaitPid", str(pid)],
                {"creationflags": getattr(subprocess, "CREATE_NEW_CONSOLE", 0), "cwd": str(source)})
    script = f'bash "{source}/install.sh" --update --wait-pid {pid}'
    if sys.platform == "darwin":
        cmd_file = source / "Update SongToMIDI.command"
        cmd_file.write_text(f"#!/bin/bash\n{script}\n", encoding="utf-8")
        cmd_file.chmod(0o755)
        return (["open", "-a", "Terminal", str(cmd_file)], {"cwd": str(source)})
    for term, flag in (("x-terminal-emulator", "-e"), ("gnome-terminal", "--"), ("konsole", "-e"),
                       ("xfce4-terminal", "-x"), ("xterm", "-e")):
        exe = shutil.which(term)
        if exe:
            return ([exe, flag, "bash", "-c", script], {"cwd": str(source), "start_new_session": True})
    return (["bash", "-c", script], {"cwd": str(source), "start_new_session": True})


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
            if self.state in ("checking", "downloading", "starting"):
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
            with self.lock:
                self.state = "available" if is_newer(self.latest) else "failed"
                self.message = "" if self.state == "available" else (
                    "SongToMIDI could not get the update information from GitHub. Try again later." if closed else
                    "SongToMIDI could not check for updates. Check the internet connection.")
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
            if self.state in ("downloading", "starting"):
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
                self.state, self.progress, self.latest = "starting", 1.0, found
            subprocess.Popen(cmd, **kw)  # noqa: S603
        except Exception as e:  # noqa: BLE001
            log.exception("the update could not start")
            with self.lock:
                self.state, self.progress = "failed", None
                self.message = ("The update could not be downloaded. Check the internet connection, then try again."
                                if isinstance(e, OSError) else f"The update could not start ({type(e).__name__}).")
            return
        time.sleep(1.5)            # let the window show "SongToMIDI closes and opens again"
        quit_app()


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
        python = sys.executable
        if python.lower().endswith("pythonw.exe"):
            python = python[:-len("pythonw.exe")] + "python.exe"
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
