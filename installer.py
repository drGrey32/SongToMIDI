"""SongToMIDI installer: install, update and repair, on Windows, macOS and Linux.

install.ps1 (Windows) and install.sh (macOS, Linux) find or get a Python 3.11-3.13, then run this file with it. It uses
the Python standard library only.

Where everything goes:
  Program   Windows  %LOCALAPPDATA%\\Programs\\SongToMIDI
            macOS    ~/Library/Application Support/SongToMIDI/App   (and SongToMIDI.app in ~/Applications)
            Linux    ~/.local/share/SongToMIDI/app
            The program folder holds the program files, its own Python parts (.venv: PyTorch and the rest) and,
            when the computer has no suitable Python, a private Python (.tools).
  Settings, separation models, log files: the SongToMIDI folder in the user's settings and cache folders. They do
            not change on an update, so nothing is downloaded twice.

What it does:
  - A new version replaces only the program files. The Python parts are installed again only when the new version
    needs other parts (install.json keeps a fingerprint of the parts list). PyTorch is never downloaded again
    unless it does not work.
  - A copy that an older installer made inside the downloaded folder is moved here, with no new download.
  - It waits until SongToMIDI is closed. Two installers never run at the same time.
  - Every step that can fail says what to do, and the program files change only after the new parts work.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import traceback
import urllib.error
import urllib.request
from pathlib import Path

APP = "SongToMIDI"
SOURCE = Path(__file__).resolve().parent
WIN, MAC = sys.platform == "win32", sys.platform == "darwin"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
TESTED = "tested-versions.txt"     # the versions of the parts that SongToMIDI was tested with
CODE_ITEMS = ("src", "start.pyw", "pyproject.toml", TESTED, "README.md", "LICENSE", "installer.py", "install.ps1",
              "install.sh", "uninstall.ps1", "uninstall.sh", "SongToMIDI.bat", "SongToMIDI.command")
IGNORE = shutil.ignore_patterns("__pycache__", "*.pyc", "*.egg-info", ".DS_Store")
QUICK_AGAIN = 5 * 60     # seconds: a second start of the downloaded folder in this time repairs the installed copy
NEW_VENV_GB = 9          # PyTorch with graphics-card support, the models' parts, and room for pip to unpack
UPDATE_GB = 1
TORCH_INDEX = "https://download.pytorch.org/whl/"
PYPI_INDEX = "https://pypi.org/simple"
# pip itself: one exact version, checked against the SHA-256 of its wheel on PyPI (pip-26.3.1-py3-none-any.whl).
PIP_VERSION = "26.3.1"
PIP_SHA256 = "5a08f47025d7d2502ca1434017098ba9ad26ab253cbfde8065aa4accc0d22afb"
# The Microsoft Visual C++ runtime. The installer starts it only when Microsoft signed it (Authenticode).
VC_URL = "https://aka.ms/vs/17/release/vc_redist.x64.exe"
HOME_MARK = ".songtomidi-home"     # the installer writes this file in the program folder that it uses
UNINSTALL_KEY = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\SongToMIDI"
POWERSHELL = str(Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "WindowsPowerShell" / "v1.0" /
                 "powershell.exe") if WIN else "powershell"


class Failed(Exception):
    def __init__(self, message: str, hint: str = ""):
        super().__init__(message)
        self.hint = hint


# ---- output -----------------------------------------------------------------------------------------------------

_COLOUR = sys.stdout.isatty() if hasattr(sys.stdout, "isatty") else False


def _console():
    global _COLOUR
    if WIN:
        try:
            import ctypes

            k32 = ctypes.windll.kernel32
            handle = k32.GetStdHandle(-11)
            mode = ctypes.c_uint32()
            if k32.GetConsoleMode(handle, ctypes.byref(mode)):
                k32.SetConsoleMode(handle, mode.value | 0x0004)      # ENABLE_VIRTUAL_TERMINAL_PROCESSING
            else:
                _COLOUR = False
        except Exception:  # noqa: BLE001
            _COLOUR = False
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:  # noqa: BLE001
            pass


_LOG = None


def open_log() -> Path | None:
    """install.log in the SongToMIDI log folder: every step, every problem and its details, for help."""
    global _LOG
    path = cache_home() / "logs" / "install.log"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        old = path.with_name("install-previous.log")
        if path.exists():
            os.replace(path, old)
        _LOG = open(path, "w", encoding="utf-8", errors="replace")  # noqa: SIM115
        log(f"installer {version_of(SOURCE)} from {SOURCE}, Python {sys.version.split()[0]} {sys.executable}, "
            f"{sys.platform} {platform_text()}")
        return path
    except OSError:
        _LOG = None
        return None


def platform_text() -> str:
    try:
        import platform

        return f"{platform.platform()} {platform.machine()}"
    except Exception:  # noqa: BLE001
        return ""


def log(text: str):
    if _LOG is not None:
        try:
            _LOG.write(time.strftime("%H:%M:%S ") + text + "\n")
            _LOG.flush()
        except (OSError, ValueError):
            pass


def say(text: str, kind: str = "info"):
    colours = {"info": "36", "ok": "32", "warn": "33", "bad": "31", "plain": "0", "title": "1"}
    log(f"[{kind}] {text}")
    try:
        print(f"\033[{colours[kind]}m  {text}\033[0m" if _COLOUR else f"  {text}", flush=True)
    except (OSError, ValueError):     # no console (the window was closed): the log still has it
        pass


# ---- where things are -----------------------------------------------------------------------------------------------

def app_home() -> Path:
    if os.environ.get("SONGTOMIDI_HOME"):
        return Path(os.environ["SONGTOMIDI_HOME"]).expanduser()
    if WIN:
        return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "Programs" / APP
    if MAC:
        return Path.home() / "Library" / "Application Support" / APP / "App"
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / APP / "app"


def check_home(home: Path):
    """Stop when SONGTOMIDI_HOME is not a safe program folder. The installer replaces and removes files in the
    program folder, so it must not be a folder with the files of the user or of another program."""
    raw = os.environ.get("SONGTOMIDI_HOME")
    if not raw:
        return                       # the usual program folder: its name is SongToMIDI, in the user's own folders
    hint = "Set SONGTOMIDI_HOME to a new, empty folder, or remove SONGTOMIDI_HOME to use the usual program folder."
    if not Path(raw).expanduser().is_absolute():
        raise Failed(f"SONGTOMIDI_HOME must be a full path. It is: {raw}", hint)
    real = home.resolve()
    if real.parent == real or real == Path.home().resolve():
        raise Failed(f"SONGTOMIDI_HOME cannot be {real}. Use a folder for SongToMIDI only.", hint)
    if real.exists() and not real.is_dir():
        raise Failed(f"SONGTOMIDI_HOME is a file, not a folder: {real}", hint)
    if real.is_dir():
        names = {p.name for p in real.iterdir()}
        # A folder that the installer used before has install.json or the mark. Only .tools: install.sh or
        # install.ps1 put a private Python there before this step.
        if names - {".tools"} and not names & {"install.json", HOME_MARK}:
            raise Failed(f"The folder {real} is not empty, and it is not a SongToMIDI program folder.", hint)


def make_private(path: Path):
    """macOS and Linux: only this user can open the folder. Other users cannot read or change the program."""
    if WIN:
        return
    try:
        if path.is_dir() and not path.is_symlink() and path.stat().st_uid == os.getuid():
            os.chmod(path, 0o700)
    except OSError as e:
        log(f"cannot make {path} private: {e}")


def cache_home() -> Path:
    """The same folder as platformdirs.user_cache_dir("SongToMIDI", appauthor=False), which the program uses."""
    if WIN:
        return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / APP / "Cache"
    if MAC:
        return Path.home() / "Library" / "Caches" / APP
    return Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / APP


def venv_python(home: Path, windowed: bool = False) -> Path:
    if WIN:
        return home / ".venv" / "Scripts" / ("pythonw.exe" if windowed else "python.exe")
    return home / ".venv" / "bin" / "python"


def version_of(folder: Path) -> str:
    try:
        text = (folder / "src" / "songtomidi" / "__init__.py").read_text(encoding="utf-8")
    except OSError:
        return ""
    m = re.search(r'''__version__\s*=\s*["']([^"']+)["']''', text)
    return m.group(1) if m else ""


def parse_version(text: str) -> tuple[int, ...]:
    m = re.match(r"\s*v?(\d+(?:\.\d+)*)", text or "")
    return tuple(int(x) for x in m.group(1).split(".")) if m else ()


def read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:  # noqa: BLE001
        return {}


def write_json(path: Path, data: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def dependencies(source: Path) -> list[str]:
    import tomllib

    with open(source / "pyproject.toml", "rb") as f:
        project = tomllib.load(f)["project"]
    return list(project.get("dependencies") or [])


def tested_versions(source: Path) -> list[str]:
    """The lines of tested-versions.txt ("name==version"), without comments. [] when the file is not there."""
    try:
        text = (source / TESTED).read_text(encoding="utf-8")
    except OSError:
        return []
    return [line.split("#")[0].strip() for line in text.splitlines() if line.split("#")[0].strip()]


def deps_stamp(source: Path, python_tag: str) -> str:
    """A fingerprint of the parts a version needs. The same fingerprint: no need to install the parts again."""
    text = "\n".join([python_tag, sys.platform, *sorted(dependencies(source)), "pywebview>=5",
                      *sorted(tested_versions(source))])
    return hashlib.sha256(text.encode()).hexdigest()[:16]


# ---- locks and processes ------------------------------------------------------------------------------------------

class FileLock:
    """The same kind of lock as songtomidi.system.InstanceLock (released by the system when the process ends)."""

    def __init__(self, path: Path):
        self.path, self._f = Path(path), None

    def acquire(self) -> bool:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        f = open(self.path, "a+b")  # noqa: SIM115
        try:
            if WIN:
                import msvcrt

                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            f.close()
            return False
        self._f = f
        return True

    def release(self):
        f, self._f = self._f, None
        if f is not None:
            try:
                if WIN:
                    import msvcrt

                    f.seek(0)
                    msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
            except OSError:
                pass
            f.close()


def pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if WIN:
        import ctypes

        ctypes.windll.kernel32.OpenProcess.restype = ctypes.c_void_p
        handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)
        if not handle:
            return False
        code = ctypes.c_ulong()
        ctypes.windll.kernel32.GetExitCodeProcess(ctypes.c_void_p(handle), ctypes.byref(code))
        ctypes.windll.kernel32.CloseHandle(ctypes.c_void_p(handle))
        return code.value == 259
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True
    return True


def app_is_open() -> bool:
    """True when SongToMIDI runs now (its lock is held, or an older version's window answers)."""
    lock = FileLock(cache_home() / "instance.lock")
    if not lock.acquire():
        return True
    lock.release()
    info = read_json(cache_home() / "window.json")
    url = str(info.get("url") or "")
    # The window of SongToMIDI is on this computer only. Never send the token to another address.
    local = re.match(r"http://(127\.0\.0\.1|localhost|\[::1\]):\d+(/|$)", url)
    if local and info.get("token"):
        try:
            req = urllib.request.Request(url.split("/?")[0].rstrip("/") + "/api/ping", data=b"{}", method="POST",
                                         headers={"X-SongToMIDI": info["token"], "Content-Type": "application/json"})
            # No proxy: the token must not leave this computer.
            with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=2) as r:
                return r.status == 200
        except Exception:  # noqa: BLE001
            return False
    return False


def wait_until_closed(pid: int, minutes: float = 15):
    if pid:
        end = time.monotonic() + 120
        if pid_alive(pid):
            say("Waiting for SongToMIDI to close...")
        while pid_alive(pid) and time.monotonic() < end:
            time.sleep(0.5)
    if not app_is_open():
        return
    say("SongToMIDI is open. Close its window: the installer then goes on by itself.", "warn")
    end = time.monotonic() + minutes * 60
    while app_is_open():
        if time.monotonic() > end:
            raise Failed("SongToMIDI is still open.", "Close SongToMIDI, then start the installer again.")
        time.sleep(1)


def run(cmd: list, quiet: bool = False, **kw) -> subprocess.CompletedProcess:
    """Run a command. Its output shows in this window unless quiet. It never raises: a program that is missing, that
    cannot start or that does not end in time gives a return code that is not 0, and the reason in stderr."""
    kw.setdefault("creationflags", NO_WINDOW if quiet else 0)
    if quiet:
        kw.setdefault("capture_output", True)
        kw.setdefault("text", True)
        kw.setdefault("encoding", "utf-8")
        kw.setdefault("errors", "replace")
    args = [str(c) for c in cmd]
    try:
        r = subprocess.run(args, check=False, **kw)  # noqa: S603
    except subprocess.TimeoutExpired:
        log(f"timeout: {args}")
        return subprocess.CompletedProcess(args, -1, "", f"{Path(args[0]).name} did not answer in time")
    except (OSError, ValueError) as e:
        log(f"cannot run {args}: {e}")
        return subprocess.CompletedProcess(args, -1, "", f"{Path(args[0]).name} could not start: {e}")
    if quiet:
        log(f"{args[1:4] if len(args) > 1 else args} -> {r.returncode}: {(r.stderr or '').strip()[-300:]}")
    return r


def last_line(text: str | None, prefix: str = "") -> str:
    """The last line of a program's output that starts with prefix, without the prefix; "" when there is none. Other
    lines (warnings, empty lines) do not matter."""
    for line in reversed((text or "").splitlines()):
        line = line.strip()
        if line.startswith(prefix) and (prefix or line):
            return line[len(prefix):].strip()
    return ""


def retry(fn, tries: int = 20, wait: float = 0.5):
    """Windows: a virus scanner or the search indexer can hold a file for a moment."""
    for i in range(tries):
        try:
            return fn()
        except PermissionError:
            if i == tries - 1:
                raise
            time.sleep(wait)


def remove(path: Path):
    if path.is_dir() and not path.is_symlink():
        def on_error(func, p, exc):
            try:
                os.chmod(p, 0o700)
                func(p)
            except OSError:
                pass
        retry(lambda: shutil.rmtree(path, onexc=on_error) if sys.version_info >= (3, 12)
              else shutil.rmtree(path, onerror=lambda f, p, e: on_error(f, p, e)))
    elif path.exists() or path.is_symlink():
        retry(path.unlink)


def free_gb(path: Path) -> float:
    p = path
    while not p.exists() and p != p.parent:
        p = p.parent
    return shutil.disk_usage(p).free / 1024 ** 3


# ---- the program files ----------------------------------------------------------------------------------------------

def copy_code(source: Path, home: Path):
    """Replace the program files in home with those of source, all or nothing. .venv and .tools stay."""
    stage, old = home / f".new-{os.getpid()}", home / f".old-{os.getpid()}"
    for p in (stage, old):
        if p.exists():
            remove(p)
    stage.mkdir(parents=True)
    items = []
    for name in CODE_ITEMS:
        src = source / name
        if src.is_dir():
            shutil.copytree(src, stage / name, ignore=IGNORE)
        elif src.is_file():
            shutil.copy2(src, stage / name)
        else:
            continue
        items.append(name)
    if not WIN:
        # The copies keep the permissions of the downloaded files: other users must not be able to change them.
        for root, dirs, files in os.walk(stage):
            for n in dirs + files:
                q = os.path.join(root, n)
                if not os.path.islink(q):
                    os.chmod(q, os.stat(q).st_mode & ~0o022)
    old.mkdir()
    moved = []
    try:
        for name in items:
            if (home / name).exists():
                retry(lambda n=name: os.replace(home / n, old / n))
            moved.append(name)
            retry(lambda n=name: os.replace(stage / n, home / n))
    except BaseException:
        for name in reversed(moved):
            try:
                if (home / name).exists():
                    remove(home / name)
                if (old / name).exists():
                    os.replace(old / name, home / name)
            except OSError:
                pass
        raise
    finally:
        for p in (stage, old):
            try:
                remove(p)
            except OSError:
                pass
    if not WIN:
        for name in ("install.sh", "uninstall.sh", "SongToMIDI.command"):
            if (home / name).exists():
                os.chmod(home / name, 0o755)


# ---- an installation made by an older installer (inside the downloaded folder) -----------------------------------

def legacy_folders(source: Path) -> list[Path]:
    """Folders where an older installer put SongToMIDI: this folder, and the folder the old icons start."""
    found = [source]
    try:
        if WIN:
            script = ("$s = New-Object -ComObject WScript.Shell; foreach ($d in @([Environment]::GetFolderPath('Desktop'),"
                      " [Environment]::GetFolderPath('Programs'))) { $p = Join-Path $d 'SongToMIDI.lnk';"
                      " if (Test-Path $p) { $s.CreateShortcut($p).Arguments } }")
            out = run([POWERSHELL, "-NoProfile", "-Command", script], quiet=True, timeout=30).stdout or ""
            for line in out.splitlines():
                line = line.strip().strip('"')
                if line.lower().endswith("start.pyw"):
                    found.append(Path(line).parent)
        elif MAC:
            scpt = Path.home() / "Applications" / "SongToMIDI.app" / "Contents" / "Resources" / "Scripts" / "main.scpt"
            if scpt.exists() and shutil.which("osadecompile"):
                out = run(["osadecompile", scpt], quiet=True, timeout=30).stdout or ""
                m = re.search(r'quoted form of "([^"]+)"', out)
                if m:
                    found.append(Path(m.group(1)))
        else:
            desktop = Path.home() / ".local" / "share" / "applications" / "songtomidi.desktop"
            if desktop.exists():
                m = re.search(r'^Exec=.*?"([^"]+)/start\.pyw"', desktop.read_text(encoding="utf-8"), re.M)
                if m:
                    found.append(Path(m.group(1)))
    except Exception as e:  # noqa: BLE001
        say(f"(The old icons could not be read: {e})", "plain")
    return [p for p in dict.fromkeys(f.resolve() for f in found) if (p / ".venv" / "installed.ok").is_file()]


def _venv_works(home: Path) -> bool:
    py = venv_python(home)
    if not py.exists():
        return False
    r = run([py, "-c", "import sys; sys.exit(0 if (3, 11) <= sys.version_info[:2] <= (3, 13) else 1)"],
            quiet=True, timeout=120)
    return r.returncode == 0


def migrate(old_root: Path, home: Path) -> bool:
    """Move the Python parts of an older installation into home. Nothing is downloaded. False when it is not
    possible (then the parts are installed new)."""
    old_venv, old_tools = old_root / ".venv", old_root / ".tools"
    cfg = old_venv / "pyvenv.cfg"
    if not cfg.is_file() or (home / ".venv").exists():
        return False
    base = ""
    for line in cfg.read_text(encoding="utf-8", errors="replace").splitlines():
        if line.strip().lower().startswith("home"):
            base = line.split("=", 1)[1].strip()
    private = bool(base) and old_tools.is_dir() and str(Path(base).resolve()).startswith(str(old_tools.resolve()))
    if private and (home / ".tools").exists():
        return False
    say(f"Moving the parts that are installed already from {old_root} (no new download)...")
    new_tools = home / ".tools"
    try:
        home.mkdir(parents=True, exist_ok=True)
        if private:
            retry(lambda: shutil.move(str(old_tools), str(new_tools)))
        try:
            retry(lambda: shutil.move(str(old_venv), str(home / ".venv")))
        except OSError:
            if private and new_tools.exists() and not old_tools.exists():
                shutil.move(str(new_tools), str(old_tools))          # put it back: the old copy still works
            raise
        if private:
            old_s, new_s = str(old_tools.resolve()), str(new_tools.resolve())
            new_cfg = home / ".venv" / "pyvenv.cfg"
            new_cfg.write_text(new_cfg.read_text(encoding="utf-8").replace(old_s, new_s), encoding="utf-8")
            if not WIN:
                for link in (home / ".venv" / "bin").iterdir():
                    if link.is_symlink() and os.readlink(link).startswith(old_s):
                        target = os.readlink(link).replace(old_s, new_s)
                        link.unlink()
                        link.symlink_to(target)
        (home / ".venv" / "installed.ok").unlink(missing_ok=True)
    except OSError as e:
        say(f"The parts could not be moved ({e}). They are installed new.", "warn")
        return False
    if not _venv_works(home):
        say("The moved parts do not work here. They are installed new.", "warn")
        remove(home / ".venv")
        return False
    return True


# ---- the Python parts ---------------------------------------------------------------------------------------------

def torch_state(py: Path, fix: bool = True) -> tuple[bool, str]:
    """(PyTorch loads, its CUDA version or ""). On Windows, PyTorch does not load without the Microsoft Visual C++
    runtime: when that is the reason, the runtime is installed and PyTorch is checked again."""
    r = run([py, "-c", "import torch; print('cuda=' + (torch.version.cuda or ''))"], quiet=True, timeout=300)
    if r.returncode != 0:
        if fix and WIN and re.search(r"DLL|WinError 126|WinError 193|vcruntime|msvcp|c10", r.stderr or "", re.I):
            vc_runtime()
            return torch_state(py, fix=False)
        return False, ""
    return True, last_line(r.stdout, prefix="cuda=")


def pip(py: Path, *args, quiet: bool = False, tries: int = 1) -> int:
    """Run pip. With tries > 1, a failed step is done again after a pause (a short loss of the connection, a file
    that a virus scanner holds for a moment)."""
    cmd = [py, "-m", "pip", *args, "--disable-pip-version-check", "--no-input", "--retries", "10", "--timeout", "60"]
    code = 1
    for attempt in range(tries):
        if attempt:
            say("That step did not work. Trying it again in 10 seconds...", "warn")
            time.sleep(10)
            wait_for_internet()
        code = run(cmd, quiet=quiet).returncode
        log(f"pip {' '.join(map(str, args))[:200]} -> {code}")
        if code == 0:
            break
    return code


def online(timeout: float = 10) -> bool:
    """True when the package server answers (any answer: an error page still means there is a connection)."""
    for url in ("https://pypi.org/simple/pip/", "https://files.pythonhosted.org/"):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, method="HEAD"), timeout=timeout):  # noqa: S310
                return True
        except urllib.error.HTTPError:
            return True
        except Exception as e:  # noqa: BLE001
            # A certificate problem (a company network, a Mac Python with no certificates) is not a lost connection:
            # pip has its own certificates and can work.
            if "CERTIFICATE" in str(e).upper() or "SSL" in type(getattr(e, "reason", e)).__name__.upper():
                return True
            log(f"no answer from {url}: {e}")
    return False


def wait_for_internet(minutes: float = 3):
    """Before a download: wait a short time for the connection to come back, then stop with a clear message."""
    if online():
        return
    say("There is no internet connection. Waiting for it...", "warn")
    end = time.monotonic() + minutes * 60
    while time.monotonic() < end:
        time.sleep(10)
        if online():
            say("The internet connection is back.", "ok")
            return
    raise Failed("SongToMIDI cannot download its parts: there is no internet connection.",
                 "Connect to the internet, then start the installer again. The parts that are downloaded already stay.")


# ---- the graphics card --------------------------------------------------------------------------------------------

MIN_CARD_GB = 3.5     # as hardware.MIN_CARD_GB: with less graphics memory, SongToMIDI uses the processor
GPU_TRIES = 3         # PyTorch versions for the graphics card to try (each one is a download of 2 to 4 GB)
# The CUDA versions that PyTorch has builds for. The installer reads the real list from the PyTorch server; it uses this
# list only when the server does not answer.
KNOWN_BUILDS = ("cu135", "cu134", "cu132", "cu130", "cu129", "cu128", "cu126", "cu124", "cu121", "cu118")
# The oldest NVIDIA driver for each CUDA version (Windows, Linux), from NVIDIA's CUDA release notes. Used only when
# nvidia-smi does not tell the CUDA version.
DRIVER_CUDA = (((452, 39), (450, 80), 110), ((522, 6), (520, 61), 118), ((527, 41), (525, 60), 120),
               ((531, 14), (530, 30), 121), ((536, 25), (535, 54), 122), ((545, 84), (545, 23), 123),
               ((551, 61), (550, 54), 124), ((555, 85), (555, 42), 125), ((560, 76), (560, 28), 126),
               ((572, 16), (570, 26), 128), ((576, 2), (575, 51), 129), ((580, 88), (580, 65), 130))
# The card generation (compute capability) from the card name, when the driver does not tell it.
CARD_GENERATION = ((r"RTX\s*PRO\s*\d+\s*Blackwell|RTX\s*50\d\d|\bB[12]00\b|GB10|Thor", 12.0),
                   (r"RTX\s*40\d\d|RTX\s*\d+\s*Ada|\bL4\b|\bL40", 8.9),
                   (r"RTX\s*30\d\d|RTX\s*A\d{3,4}|\bA\d{1,2}\b|\bA40\b|\bA[2-6]000\b", 8.6),
                   (r"\bA100\b|\bA30\b", 8.0),
                   (r"RTX\s*20\d\d|GTX\s*16\d\d|TITAN\s*RTX|Quadro\s*RTX|\bT\d{3,4}\b|\bT4\b|MX\s*[45]50", 7.5),
                   (r"TITAN\s*V\b|V100", 7.0),
                   (r"GTX\s*10\d\d|TITAN\s*Xp?\b|Quadro\s*P|\bP\d{3,4}\b|MX\s*[1-3][1-5]0|\bP100\b", 6.1),
                   (r"GTX\s*9\d\d|GTX\s*7[45]0|Quadro\s*M|\bM\d{3,4}\b|\bMX\s*1[13]0\b", 5.2),
                   (r"GTX\s*[4-7]\d\d|GT\s*\d{3}\b|Quadro\s*K|\bK\d{2,4}\b", 3.5))

# Runs in the program's Python: does this PyTorch calculate on the graphics card? The same kinds of steps as the
# separation models (a spectrogram, a convolution, a matrix product), so a build without code for the card fails here
# and not in the middle of a song.
GPU_TEST = r"""
import json, torch
r = {"cuda": torch.version.cuda or "", "ok": False, "error": ""}
try:
    if not torch.cuda.is_available():
        r["error"] = "CUDA is not available"
        torch.zeros(1, device="cuda")
    else:
        d = torch.device("cuda")
        s = torch.stft(torch.randn(2, 44100, device=d), 2048, 512, window=torch.hann_window(2048, device=d),
                       return_complex=True).abs().sum()
        c = torch.nn.functional.conv1d(torch.randn(1, 2, 4096, device=d), torch.randn(8, 2, 16, device=d)).sum()
        m = (torch.randn(256, 256, device=d) @ torch.randn(256, 256, device=d)).sum()
        torch.cuda.synchronize()
        r["ok"] = bool(torch.isfinite(s + c + m))
        r["name"] = torch.cuda.get_device_name(0)
        r["memory_gb"] = round(torch.cuda.get_device_properties(0).total_memory / 1024 ** 3, 1)
except Exception as e:
    r["error"] = ((str(e).strip().splitlines() or [""])[0] or type(e).__name__)[:300]
print("gpu=" + json.dumps(r))
"""


def _number(text: str) -> float:
    m = re.match(r"\s*(\d+(?:\.\d+)?)", text or "")
    return float(m.group(1)) if m else 0.0


def nvidia_smi() -> str | None:
    """The NVIDIA tool that tells the card and the driver. It is not always on the PATH: the driver also puts it in
    System32, in the driver store, or (older drivers) in Program Files."""
    found = shutil.which("nvidia-smi")
    if found:
        return found
    places = []
    if WIN:
        root = Path(os.environ.get("SystemRoot", r"C:\Windows"))
        program_files = Path(os.environ.get("ProgramW6432") or os.environ.get("ProgramFiles") or r"C:\Program Files")
        places += [root / "System32" / "nvidia-smi.exe", program_files / "NVIDIA Corporation" / "NVSMI" / "nvidia-smi.exe"]
        try:
            places += sorted((root / "System32" / "DriverStore" / "FileRepository").glob("nv*/nvidia-smi.exe"),
                             key=lambda p: p.stat().st_mtime, reverse=True)
        except OSError:
            pass
    else:
        places += [Path("/usr/bin/nvidia-smi"), Path("/usr/local/bin/nvidia-smi"), Path("/usr/lib/wsl/lib/nvidia-smi")]
    for p in places:
        try:
            if p.is_file():
                return str(p)
        except OSError:
            continue
    return None


def driver_cuda(driver: str) -> int:
    """The newest CUDA version (x 10) that this NVIDIA driver version runs; 0 when not known."""
    parts = [int(x) for x in re.findall(r"\d+", driver or "")[:2]]
    if len(parts) < 2:
        return 0
    best = 0
    for win_min, linux_min, cuda in DRIVER_CUDA:
        if tuple(parts) >= (win_min if WIN else linux_min):
            best = cuda
    return best


def card_generation(name: str) -> float:
    for pattern, cap in CARD_GENERATION:
        if re.search(pattern, name or "", re.I):
            return cap
    return 0.0


_CARD: list = []          # the answer of nvidia_card(): the installer asks the card one time only


def nvidia_card() -> dict | None:
    if not _CARD:
        _CARD.append(_find_nvidia_card())
    return _CARD[0]


def _find_nvidia_card() -> dict | None:
    """The NVIDIA graphics card, or None when the computer has none. name; driver (version text); cuda: the newest CUDA
    version the driver runs, x 10 (0: not known); cap: the card generation, e.g. 8.6 (0: not known); memory_gb
    (0: not known); problem: "driver" when a card is there but its driver does not answer."""
    if MAC:
        return None
    card = {"name": "", "driver": "", "cuda": 0, "cap": 0.0, "memory_gb": 0.0, "problem": ""}
    smi = nvidia_smi()
    if smi:
        rows = []
        for fields in ("name,driver_version,memory.total,compute_cap", "name,driver_version,memory.total"):
            q = run([smi, f"--query-gpu={fields}", "--format=csv,noheader,nounits"], quiet=True, timeout=60)
            rows = [[c.strip() for c in line.split(",")] for line in (q.stdout or "").splitlines()
                    if q.returncode == 0 and line.count(",") >= 2]
            if rows:
                break
        head = run([smi], quiet=True, timeout=60)
        log("nvidia-smi: " + " | ".join(line.strip() for line in (head.stdout or head.stderr or "").splitlines()[:12]))
        if rows:
            best = max(rows, key=lambda r: _number(r[2]))              # the card with the most memory
            card["name"], card["driver"] = best[0], best[1]
            card["memory_gb"] = round(_number(best[2]) / 1024, 1)
            card["cap"] = _number(best[3]) if len(best) > 3 else 0.0
        m = re.search(r"CUDA Version\s*:\s*(\d+)\.(\d+)", head.stdout or "")
        if m:
            card["cuda"] = int(m.group(1)) * 10 + int(m.group(2))
        if not rows and not m:
            card["problem"] = "driver"                   # nvidia-smi is there, but the driver does not answer
    if WIN and not card["name"]:
        # No nvidia-smi, or it did not answer: Windows itself knows the cards and their driver versions.
        r = run([POWERSHELL, "-NoProfile", "-NonInteractive", "-Command",
                 "Get-CimInstance Win32_VideoController | ForEach-Object { $_.Name + '|' + $_.DriverVersion }"],
                quiet=True, timeout=90)
        for line in (r.stdout or "").splitlines():
            name, _, version = line.strip().partition("|")
            if "NVIDIA" in name.upper():
                card["name"] = name.strip()
                digits = "".join(version.split(".")[-2:])     # 32.0.15.6094 is driver 560.94
                if len(digits) >= 5 and digits.isdigit():
                    card["driver"] = f"{int(digits[-5:-2])}.{digits[-2:]}"
                break
    elif not WIN and not card["name"]:
        try:
            m = re.search(r"Kernel Module.*?\s(\d{3}\.\d+)", Path("/proc/driver/nvidia/version").read_text(errors="replace"))
            if m:
                card["name"], card["driver"] = "NVIDIA graphics card", m.group(1)
        except OSError:
            pass
        if not card["name"]:
            try:
                for dev in Path("/sys/bus/pci/devices").iterdir():
                    if (dev / "vendor").read_text().strip() == "0x10de" and \
                            (dev / "class").read_text().strip().startswith("0x03"):
                        card["name"], card["problem"] = "NVIDIA graphics card", "driver"
                        break
            except OSError:
                pass
    if not card["name"]:
        return None              # nvidia-smi without a card (a driver that stayed after the card was removed)
    if not card["cuda"] and card["driver"]:
        card["cuda"] = driver_cuda(card["driver"])
    if not card["cap"]:
        card["cap"] = card_generation(card["name"])
    log(f"graphics card: {card}")
    return card


_BUILDS: dict = {}        # the last answer of torch_builds(), for the exact version to install


def torch_builds(py_tag: str) -> dict[str, tuple[int, ...]]:
    """The PyTorch builds for graphics cards on the PyTorch server for this Python and this computer: {"cu130":
    newest PyTorch version}. Empty when the server does not answer."""
    py = "cp" + py_tag.replace(".", "")
    plat = "win_amd64" if WIN else "aarch64" if platform.machine().lower() in ("aarch64", "arm64") else "x86_64"
    try:
        with urllib.request.urlopen(TORCH_INDEX + "torch/", timeout=60) as r:  # noqa: S310
            page = r.read().decode("utf-8", "replace")
    except Exception as e:  # noqa: BLE001
        log(f"the PyTorch list could not be read: {e}")
        return {}
    found: dict[str, tuple[int, ...]] = {}
    for m in re.finditer(rf"torch-(\d+)\.(\d+)\.(\d+)(?:\+|%2B)(cu\d+)-{py}-{py}-[A-Za-z0-9_.]*?{plat}\.whl", page):
        version, tag = tuple(int(x) for x in m.groups()[:3]), m.group(4)
        if version >= (2, 2):                             # the note writer needs PyTorch 2.2 or newer
            found[tag] = max(found.get(tag, ()), version)
    log(f"PyTorch builds for {py} {plat}: {found}")
    return found


def card_fits(cuda: int, cap: float) -> bool:
    """True when the PyTorch builds for this CUDA version (x 10) have code for a card of this generation."""
    if not cap:
        return True                    # not known: the test on the card decides
    if cap < 5.0:
        return False                   # GTX 600 and 700 (Kepler): no PyTorch build has code for these
    if cap < 7.0:
        return cuda <= 126             # GTX 900 and 1000: the CUDA 12.8 and newer builds have no code for these
    if cap < 7.5:
        return cuda <= 129
    if cap >= 10:
        return cuda >= 128             # RTX 50: only the CUDA 12.8 and newer builds have code for these
    return True


DRIVER_HINT = "Install the newest graphics driver from nvidia.com, then click “Use graphics card” in SongToMIDI."


def gpu_plan(card: dict, py_tag: str) -> tuple[list[str], str, str]:
    """The PyTorch builds to try for this card, best first, and when there is none: the reason and what fixes it
    ("driver", "card", "memory" or "")."""
    name = card["name"]
    if card["problem"] == "driver":
        return [], f"The driver of the graphics card ({name}) does not answer. SongToMIDI uses the processor. " + \
            DRIVER_HINT, "driver"
    if card["memory_gb"] and card["memory_gb"] < MIN_CARD_GB:
        return [], (f"The graphics card ({name}) has only {card['memory_gb']:.0f} GB of memory. SongToMIDI needs "
                    f"{MIN_CARD_GB:g} GB, so it uses the processor. This is slower, but it works."), "memory"
    if card["cap"] and card["cap"] < 5.0:
        return [], (f"The graphics card ({name}) is too old for PyTorch, so SongToMIDI uses the processor. This is "
                    "slower, but it works."), "card"
    builds = torch_builds(py_tag)
    _BUILDS.clear()
    _BUILDS.update(builds)

    def cuda(t):
        return int(t[2:])

    fitting = [t for t in (builds or KNOWN_BUILDS) if card_fits(cuda(t), card["cap"])]
    if not fitting:
        return [], (f"PyTorch has no graphics-card version for this card ({name}) on this computer, so SongToMIDI uses "
                    "the processor. This is slower, but it works."), "card"
    drv = card["cuda"]
    if drv:
        # A driver runs the builds for its own CUDA version and older ones, and (minor version compatibility) the
        # newer builds of the same major version: a driver for CUDA 12.4 runs the CUDA 12.6 build.
        native = [t for t in fitting if cuda(t) <= drv]
        tags = native + [t for t in fitting if cuda(t) > drv and cuda(t) // 10 == drv // 10 and drv >= 110]
    else:
        native = tags = fitting                           # the driver version is not known: the test decides
    if not tags:
        return [], (f"The driver of the graphics card ({name}) is too old for PyTorch. SongToMIDI uses the "
                    "processor. " + DRIVER_HINT), "driver"

    def rank(t):
        return (builds.get(t, ()), t in native, cuda(t))   # the newest PyTorch first

    ranked = sorted(tags, key=rank, reverse=True)
    order = ranked[:1]
    # Second: the CUDA 12.6 build (it has code for the most card generations), then the best build that the driver
    # runs without the compatibility layer. A PyTorch version that was in the list already is tried only at the end.
    wish = ["cu126", *sorted(native, key=rank, reverse=True), *ranked]
    for t in wish:
        if t in tags and t not in order and (not builds or builds[t] not in {builds[o] for o in order}):
            order.append(t)
    order += [t for t in wish if t in tags and t not in order]
    return order[:GPU_TRIES], "", ""


def torch_spec(tag: str) -> str:
    """"torch==2.16.0+cu135" when the server told the version, else "torch"."""
    version = _BUILDS.get(tag)
    return f"torch=={'.'.join(map(str, version))}+{tag}" if version else "torch"


def gpu_state(py: Path) -> dict:
    """{"ok": PyTorch calculates on the graphics card, "error": why not, "name": ...}."""
    r = run([py, "-c", GPU_TEST], quiet=True, timeout=600)
    text = last_line(r.stdout, prefix="gpu=")
    try:
        result = json.loads(text) if text else {}
    except ValueError:
        result = {}
    if not result:
        result = {"ok": False, "error": ((r.stderr or "").strip().splitlines() or ["PyTorch did not load"])[-1][:300]}
    log(f"graphics-card test: {result}")
    return result


def gpu_reason(name: str, errors: list[str]) -> tuple[str, str]:
    """Why no PyTorch version runs on the card, in plain words, and what fixes it."""
    low = " ".join(errors).lower()
    if re.search(r"no kernel image|not compatible with the current pytorch|sm_\d+ is not|unsupported gpu", low):
        return (f"The graphics card ({name}) is too old for the PyTorch versions that SongToMIDI can use, so SongToMIDI "
                "uses the processor. This is slower, but it works."), "card"
    return (f"SongToMIDI cannot use the graphics card ({name}), so it uses the processor. " + DRIVER_HINT), "driver"


def remove_cuda_parts(py: Path):
    """Linux: a PyTorch for graphics cards brings NVIDIA libraries (about 3 GB). Remove them when the processor version
    is installed."""
    if WIN or MAC:
        return
    r = run([py, "-m", "pip", "list", "--format=json", "--disable-pip-version-check"], quiet=True)
    try:
        names = [p["name"] for p in json.loads(r.stdout or "[]")
                 if p["name"].lower().startswith("nvidia-") or p["name"].lower() == "triton"]
    except (ValueError, KeyError, TypeError):
        names = []
    if names:
        pip(py, "uninstall", "-y", *names, quiet=True)


def install_torch(py: Path, py_tag: str, previous: dict, force_gpu: bool = False) -> tuple[bool, dict]:
    """Install the PyTorch that is best for this computer: with an NVIDIA card, a version that calculates on the card
    (checked with a test on the card), else the processor version. Returns (installed now, the graphics-card record
    for install.json). The record keeps the card, the driver and the result: a card that no version runs on is not
    tried again (each try is a download of 2 to 4 GB) until its driver changes or the user asks for it."""
    works, cuda = torch_state(py)
    if MAC:
        if works:
            say("PyTorch is installed already.", "ok")
            return False, {}
        return _install_build(py, "Apple", None, works), {}
    card = nvidia_card()
    if card is None:
        say("No NVIDIA graphics card found. SongToMIDI uses the processor: slower, but it works.", "plain")
        if works:
            say("PyTorch is installed already.", "ok")
            return False, {"result": "no card"}
        return _install_build(py, "cpu", TORCH_INDEX + "cpu", works), {"result": "no card"}

    say(f"Graphics card: {card['name']}" + (f" (driver {card['driver']})" if card["driver"] else ""))
    record = {"card": card["name"], "driver": card["driver"]}
    if works and cuda:
        test = gpu_state(py)
        if test.get("ok"):
            say("PyTorch is installed already. It uses the graphics card.", "ok")
            return False, {**record, "result": "used"}
        say("The installed PyTorch does not run on this graphics card. Finding a version that does...", "warn")
    tags, reason, fix = gpu_plan(card, py_tag)
    tried_before = (previous.get("result") == "none" and previous.get("card") == record["card"]
                    and previous.get("driver") == record["driver"])
    if tags and tried_before and not force_gpu and works and not cuda:
        reason, fix, tags = previous.get("reason") or "", previous.get("fix") or "", []
    if not tags:
        say(reason, "warn")
        result = {**record, "result": "none", "reason": reason, "fix": fix}
        if works:                         # a graphics-card version that loads also calculates on the processor
            say("PyTorch is installed already.", "ok")
            return False, result
        return _install_build(py, "cpu", TORCH_INDEX + "cpu", works), result
    if works and not cuda:
        say("PyTorch is installed for the processor only. Installing the version for the graphics card...")

    errors, downloaded = [], False
    for tag in tags:
        say(f"Installing PyTorch for the graphics card ({tag}). This is a large download (2 to 4 GB)...")
        if torch_from_server(py, tag, reinstall=works) != 0:
            errors.append(f"{tag}: the download did not work")
            say("That did not work. Trying the next version.", "warn")
            continue
        downloaded = True
        works = torch_state(py)[0] or works
        test = gpu_state(py)
        if test.get("ok"):
            say(f"PyTorch uses the graphics card: {test.get('name') or card['name']}.", "ok")
            return True, {**record, "result": "used"}
        errors.append(f"{tag}: {test.get('error') or 'the test on the card did not work'}")
        say("This PyTorch version does not run on this graphics card. Trying another version...", "warn")

    if downloaded:
        reason, fix = gpu_reason(card["name"], errors)
        result = {**record, "result": "none", "reason": reason, "fix": fix, "errors": errors[-GPU_TRIES:]}
    else:                               # only downloads that did not work: try again at the next start of the installer
        reason, fix = "", ""
        result = {**record, "result": "retry", "errors": errors[-GPU_TRIES:]}
    if reason:
        say(reason, "warn")
    works, cuda = torch_state(py)
    if works and not cuda:
        return downloaded, result       # the processor version is still there (the downloads did not work)
    say("Installing the processor version of PyTorch...")
    if _install_build(py, "cpu", TORCH_INDEX + "cpu", works, cpu_after_gpu=True, must=not works):
        return True, result
    return downloaded, result           # a graphics-card version that loads also calculates on the processor


def torch_from_server(py: Path, tag: str, reinstall: bool) -> int:
    """Install the PyTorch build for graphics cards with this CUDA tag. Each pip command uses one package server only:
    two servers in one command let a part with the same name come from the wrong server (dependency confusion).
    --force-reinstall: pip downloads the new PyTorch first and removes the old one only when the new one is there, so
    a lost connection never leaves the program without PyTorch."""
    spec, again = torch_spec(tag), (["--force-reinstall"] if reinstall else [])
    if WIN or tag not in _BUILDS:
        return pip(py, "install", spec, "--index-url", TORCH_INDEX + tag, *again, tries=2)
    # Linux: the newest builds need NVIDIA parts that only PyPI has (cupti-python for CUDA 13.5). First PyTorch
    # itself, the exact version, from the PyTorch server only. Then its parts from PyPI only: pip reads them from the
    # PyTorch that is installed now (with the conditions for this computer), and PyPI has no PyTorch with this exact
    # version, so pip keeps the PyTorch from the PyTorch server.
    code = pip(py, "install", spec, "--index-url", TORCH_INDEX + tag, "--no-deps", *again, tries=2)
    if code != 0:
        return code
    log(f"the parts of {spec}: from {PYPI_INDEX} only")
    return pip(py, "install", spec, "--index-url", PYPI_INDEX, tries=2)


def update_pip(py: Path):
    """pip itself: the exact version PIP_VERSION, checked against its SHA-256. Only when the pip in .venv is older."""
    m = re.match(r"pip (\S+)", (run([py, "-m", "pip", "--version"], quiet=True, timeout=120).stdout or "").strip())
    if m and parse_version(m.group(1)) >= parse_version(PIP_VERSION):
        return
    with tempfile.TemporaryDirectory() as tmp:
        req = Path(tmp) / "pip.txt"
        req.write_text(f"pip=={PIP_VERSION} --hash=sha256:{PIP_SHA256}\n", encoding="utf-8")
        if pip(py, "install", "--require-hashes", "--only-binary", ":all:", "--quiet", "-r", req) != 0:
            say("pip could not be updated. The installer goes on with the pip that is there.", "warn")


def _install_build(py: Path, name: str, index: str | None, works: bool, cpu_after_gpu: bool = False,
                   must: bool = True) -> bool:
    say(f"Installing PyTorch ({name}). This is a large download..." if name != "cpu"
        else "Installing PyTorch for the processor (about 200 MB)...")
    args = ["install", "torch"] + (["--force-reinstall"] if works else []) + (["--index-url", index] if index else [])
    if pip(py, *args, tries=2) == 0 and torch_state(py)[0]:
        if cpu_after_gpu:
            remove_cuda_parts(py)
        return True
    if not must:
        say("The processor version did not install. The installed PyTorch stays: it also works on the processor.",
            "warn")
        return False
    raise Failed("PyTorch could not be installed.", "Check the internet connection, then start the installer again.")


def ensure_compiler(py: Path):
    """One part (diffq) is built on this computer when no ready-made copy exists for it (macOS and Linux)."""
    if WIN or run([py, "-c", "import diffq"], quiet=True, timeout=120).returncode == 0:
        return
    if MAC:
        if run(["xcode-select", "-p"], quiet=True).returncode != 0:
            say("SongToMIDI needs Apple's Command Line Tools. A window opens now: click Install, then Agree.")
            run(["xcode-select", "--install"], quiet=True)
            say("Waiting for the Command Line Tools (this can take 10 minutes or more)...")
            while run(["xcode-select", "-p"], quiet=True).returncode != 0:
                time.sleep(15)
            say("The Command Line Tools are installed.", "ok")
        return
    if not (shutil.which("cc") or shutil.which("gcc")):
        hint = ("sudo apt-get install build-essential" if shutil.which("apt-get") else
                "sudo dnf install gcc gcc-c++" if shutil.which("dnf") else
                "sudo pacman -S base-devel" if shutil.which("pacman") else "Install gcc with the package manager.")
        raise Failed("SongToMIDI needs a C compiler to build one of its parts. Install it with:", "  " + hint)


def self_test(py: Path, source: Path) -> dict:
    r = run([py, source / "start.pyw", "--self-test"], quiet=True, timeout=600, cwd=str(source))
    for line in reversed((r.stdout or "").splitlines()):
        if line.startswith("{"):
            try:
                return json.loads(line)
            except ValueError:
                break
    return {"ok": False, "missing": [((r.stderr or r.stdout or "no answer").strip().splitlines() or ["?"])[-1]]}


_VC_DONE = []


PACKAGE_OF = {"yaml": "pyyaml", "sklearn": "scikit-learn", "PIL": "pillow", "webview": "pywebview", "cv2": "opencv-python",
              "google.protobuf": "protobuf", "dateutil": "python-dateutil", "attr": "attrs"}


def part_name(name: str) -> str:
    """The standard form of a part name (PEP 503): "PyYAML" and "pyyaml" are the same part."""
    return re.sub(r"[-_.]+", "-", name).lower()


def own_parts(source: Path) -> set[str]:
    """The parts that SongToMIDI itself names: pyproject.toml, tested-versions.txt, PACKAGE_OF and the window part."""
    try:
        lines = dependencies(source)
    except Exception:  # noqa: BLE001
        lines = []
    names = set()
    for line in [*lines, *tested_versions(source), *PACKAGE_OF.values(), "pywebview"]:
        m = re.match(r"\s*([A-Za-z0-9][A-Za-z0-9._-]*)", line)
        if m:
            names.add(part_name(m.group(1)))
    return names


def repair_parts(py: Path, missing: list[str], source: Path | None = None) -> bool:
    """Repair the parts that the self-test names: install a part that is missing (a new version of one part can stop
    bringing another), and install a part again when it is there but does not load. True when it did something.
    Only the parts that SongToMIDI names are installed: a name from an error message can be any name."""
    absent, broken = [], []
    for text in missing:
        m = re.search(r"No module named '([\w.]+)'", text)
        if m:
            name = m.group(1)
            absent.append(PACKAGE_OF.get(name) or PACKAGE_OF.get(name.split(".")[0]) or name.split(".")[0])
        else:
            broken.append(text.split(":")[0].split(".")[0].strip())
    if broken:
        code = ("import importlib.metadata as m, sys; d = m.packages_distributions(); "
                "print('dists=' + ' '.join(sorted({x for n in sys.argv[1:] for x in d.get(n, [])})))")
        dists = last_line(run([py, "-c", code, *broken], quiet=True, timeout=120).stdout, "dists=").split()
        broken = [d for d in dists if d.lower() != "torch"]     # PyTorch has its own step
    absent, broken = list(dict.fromkeys(absent)), list(dict.fromkeys(broken))
    allowed = own_parts(source or SOURCE)
    other = [n for n in absent + broken if part_name(n) not in allowed]
    if other:
        log("not installed (not a part of SongToMIDI): " + " ".join(other))
        say("These names are not parts of SongToMIDI, so the installer does not install them: " + ", ".join(other),
            "plain")
    absent = [n for n in absent if part_name(n) in allowed]
    broken = [n for n in broken if part_name(n) in allowed]
    if not absent and not broken:
        return False
    say("Repairing some parts: " + ", ".join(absent + broken) + "...", "warn")
    done = False
    if absent:
        done = pip(py, "install", *absent, tries=2) == 0 or done
    if broken:
        done = pip(py, "install", "--force-reinstall", "--no-deps", *broken, tries=2) == 0 or done
    return done


# Windows checks the signature of the file. The path goes in an environment variable, not in the command text.
SIGNATURE_CHECK = ("$s = Get-AuthenticodeSignature -LiteralPath $env:S_FILE; 'status=' + $s.Status;"
                   " 'subject=' + [string]$s.SignerCertificate.Subject")


def microsoft_signed(path: Path) -> bool:
    """True when the file has a valid Authenticode signature of Microsoft Corporation."""
    r = run([POWERSHELL, "-NoProfile", "-NonInteractive", "-Command", SIGNATURE_CHECK], quiet=True, timeout=120,
            env=dict(os.environ, S_FILE=str(path)))
    status, subject = last_line(r.stdout, "status="), last_line(r.stdout, "subject=")
    log(f"signature of {path.name}: {status} {subject}")
    return r.returncode == 0 and status == "Valid" and \
        re.search(r"(^|,\s*)O=Microsoft Corporation(,|$)", subject) is not None


def vc_runtime():
    """Install the Microsoft Visual C++ runtime (once per installer run)."""
    if _VC_DONE:
        return
    _VC_DONE.append(True)
    say("PyTorch needs the Microsoft Visual C++ runtime. Installing it (Windows asks for permission)...", "warn")
    folder = Path(tempfile.mkdtemp(prefix="SongToMIDI-vc-"))     # a new folder that only this user can change
    exe = folder / "vc_redist.x64.exe"
    try:
        download_file(VC_URL, exe)
        if not microsoft_signed(exe):
            say("The downloaded Visual C++ runtime does not have a valid Microsoft signature. The installer does not "
                "start it.", "warn")
            return
        r = run([exe, "/install", "/passive", "/norestart"], timeout=900)
        log(f"vc_redist -> {r.returncode}")      # 0, 1638 (a newer one is there) and 3010 (restart later) are all fine
    except Exception as e:  # noqa: BLE001
        say(f"The Visual C++ runtime could not be installed: {e}", "warn")
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def download_file(url: str, dest: Path, timeout: float = 60):
    """Download url to dest. A connection that stops for timeout seconds is an error, not a hang."""
    tmp = dest.with_name(dest.name + ".part")
    with urllib.request.urlopen(url, timeout=timeout) as r, open(tmp, "wb") as f:  # noqa: S310
        shutil.copyfileobj(r, f, 1024 * 1024)
    os.replace(tmp, dest)


def gpu_check_needed(result: dict, previous: dict, force: bool = False) -> bool:
    """After a self-test that passed: True when the installer must try to set up the graphics card. Each try can be a
    download of several GB, so a card that no PyTorch version runs on is tried again only when its driver changes."""
    if MAC or str(result.get("gpu", "")).startswith("NVIDIA"):
        return False
    state = previous.get("result")
    if force or state in ("used", "retry"):       # "used": the card worked before; now it does not
        return force or nvidia_card() is not None
    card = nvidia_card()
    if card is None:
        return False
    if state == "none":
        return (card["name"], card["driver"]) != (previous.get("card"), previous.get("driver"))
    return True                                    # a new card, or an installer that did not record the card


def install_parts(home: Path, source: Path, repair: bool, force_gpu: bool = False) -> dict:
    """Make .venv if needed and install what source needs. Returns the record for install.json."""
    py = venv_python(home)
    if py.exists() and not _venv_works(home):
        say("The program's Python parts do not work. Making them again...", "warn")
        remove(home / ".venv")
    made = False
    if not py.exists():
        need = NEW_VENV_GB
        if free_gb(home) < need:
            raise Failed(f"SongToMIDI needs about {need} GB of free disk space. The disk has "
                         f"{free_gb(home):.0f} GB free.", "Delete files that you do not need, then try again.")
        say("Making the program's Python folder (.venv)...")
        r = run([sys.executable, "-m", "venv", home / ".venv"])
        if r.returncode != 0 or not py.exists():
            raise Failed("The program's Python folder could not be made.")
        made = True
    tag = last_line(run([py, "-c", "import sys; print('py=%d.%d' % sys.version_info[:2])"], quiet=True).stdout, "py=")
    stamp = deps_stamp(source, tag)
    record = read_json(home / "install.json")
    previous = record.get("gpu_setup") if isinstance(record.get("gpu_setup"), dict) else {}
    if not made and not repair and record.get("deps") == stamp:
        say("Checking the parts that are installed (this can take a minute)...")
        result = self_test(py, source)
        card_unused = result.get("ok") and gpu_check_needed(result, previous, force_gpu)
        if result.get("ok") and not card_unused:
            say("All parts are installed already. Nothing to download.", "ok")
            if str(result.get("gpu", "")).startswith("NVIDIA"):
                card = nvidia_card() or {}
                previous = {"card": card.get("name", ""), "driver": card.get("driver", ""), "result": "used"}
            return {"deps": stamp, "python": tag, "gpu": result.get("gpu", ""), "gpu_setup": previous}
        if card_unused:
            say("SongToMIDI does not use the graphics card yet. Setting up the graphics card...")
        else:
            say("Some parts do not work. Installing them again...", "warn")

    if free_gb(home) < UPDATE_GB:
        raise Failed(f"The disk is full ({free_gb(home):.1f} GB free).", "Delete files that you do not need, then try again.")
    wait_for_internet()
    update_pip(py)
    new_torch, gpu_setup = install_torch(py, tag, previous, force_gpu)
    ensure_compiler(py)
    say("Installing the other parts of SongToMIDI...")
    with tempfile.TemporaryDirectory() as tmp:
        req, pins = Path(tmp) / "requirements.txt", Path(tmp) / "constraints.txt"
        req.write_text("\n".join(dependencies(source)) + "\n", encoding="utf-8")
        version = last_line(run([py, "-c", "import torch; print('torch=' + torch.__version__)"], quiet=True,
                                timeout=300).stdout, "torch=")
        torch_pin = f"torch=={version}\n" if version else ""                       # keep the graphics-card build
        tested = [t for t in tested_versions(source) if not t.lower().startswith(("torch==", "torch "))]
        # First the versions that SongToMIDI was tested with. When one of them is not made for this computer, the
        # newest versions that fit the parts list.
        pins.write_text(torch_pin + "".join(t + "\n" for t in tested), encoding="utf-8")
        code = pip(py, "install", "-r", req, "-c", pins, tries=1 if tested else 2)
        if code != 0 and tested:
            # Some computers need this (a part with no tested version for this system). The parts list and the
            # package server stay the same: only the tested versions are not used.
            say("The tested versions of the parts do not install on this computer. Trying the newest versions "
                "that the parts list allows, from the same package server...", "warn")
            log("not used now: the tested versions " + " ".join(tested))
            pins.write_text(torch_pin, encoding="utf-8")
            code = pip(py, "install", "-r", req, "-c", pins, tries=2)
        if code != 0:
            raise Failed("Some parts of SongToMIDI could not be installed (see the messages above).",
                         "Check the internet connection, then start the installer again.")
    if pip(py, "install", "--quiet", "pywebview>=5", tries=2) != 0:
        say("The window part did not install. SongToMIDI opens in your web browser instead.", "warn")
    # An older installer installed the program itself into .venv; the program now runs from the program folder.
    if run([py, "-m", "pip", "show", "songtomidi"], quiet=True).returncode == 0:
        pip(py, "uninstall", "-y", "songtomidi", quiet=True)

    say("Checking that everything works...")
    result = self_test(py, source)
    if not result.get("ok") and WIN and re.search(r"DLL|vcruntime|msvcp", " ".join(result.get("missing", [])), re.I):
        vc_runtime()
        result = self_test(py, source)
    for _ in range(2):
        if result.get("ok") or not repair_parts(py, result.get("missing", []), source):
            break
        result = self_test(py, source)
    if not result.get("ok"):
        raise Failed("SongToMIDI is installed, but some parts do not load: " + "; ".join(result.get("missing", []))[:400],
                     "Start the installer again. If that does not help, ask for help and give this message.")
    if new_torch:                 # the PyTorch download (2-3 GB) in pip's download folder is not needed any more
        pip(py, "cache", "remove", "torch", quiet=True)
    gpu = str(result.get("gpu", ""))
    if gpu_setup.get("result") == "used" and not gpu.startswith("NVIDIA"):
        # The card calculated in the test, but SongToMIDI itself does not use it (for example: too little memory).
        gpu_setup = {**gpu_setup, "result": "none", "fix": "card",
                     "reason": "SongToMIDI cannot use the graphics card, so it uses the processor. This is slower, "
                               "but it works."}
    return {"deps": stamp, "python": tag, "gpu": gpu, "gpu_setup": gpu_setup}


# ---- icons, the Windows "Apps" list, starting the program -----------------------------------------------------------

ICON_PLACES = {"desktop": "on your desktop", "start": "in the Start menu", "apps": "in your Applications folder",
               "menu": "in the menu of your apps"}
OUR_PLACES = ("desktop", "start") if WIN else ("apps",) if MAC else ("menu",)


def places_text(places) -> str:
    return " and ".join(ICON_PLACES[p] for p in places if p in ICON_PLACES)


def shortcuts(home: Path, version: str, update: bool = False) -> dict[str, str]:
    """Makes the icons that start SongToMIDI. -> {place (ICON_PLACES): path} of the icons that are there now. update: a
    desktop icon that the user deleted does not come back."""
    made: dict[str, str] = {}
    icon = home / "src" / "songtomidi" / "gui" / "static"
    if WIN:
        env = dict(os.environ, S_TARGET=str(venv_python(home, windowed=True)), S_ARGS=f'"{home / "start.pyw"}"',
                   S_DIR=str(home), S_ICON=str(icon / "icon.ico"), S_UPDATE="1" if update else "0")
        script = ("[Console]::OutputEncoding = [Text.Encoding]::UTF8; $s = New-Object -ComObject WScript.Shell;"
                  "foreach ($n in @('Desktop', 'Programs')) { try {"
                  "  $d = [Environment]::GetFolderPath($n);"
                  "  if (-not $d -or -not (Test-Path -LiteralPath $d)) { continue };"
                  "  $p = Join-Path $d 'SongToMIDI.lnk';"
                  "  if ($n -eq 'Desktop' -and $env:S_UPDATE -eq '1' -and -not (Test-Path -LiteralPath $p)) { continue };"
                  "  $l = $s.CreateShortcut($p);"
                  "  $l.TargetPath = $env:S_TARGET; $l.Arguments = $env:S_ARGS; $l.WorkingDirectory = $env:S_DIR;"
                  "  $l.IconLocation = $env:S_ICON + ',0'; $l.Description = 'Make a MIDI file from a song'; $l.Save();"
                  "  Write-Output ('icon-' + $n + '=' + $p) } catch { [Console]::Error.WriteLine($_) } }")
        out = run([POWERSHELL, "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script], quiet=True, env=env,
                  timeout=120).stdout
        made = {place: path for place, path in (("desktop", last_line(out, "icon-Desktop=")),
                                                ("start", last_line(out, "icon-Programs="))) if path}
        register_windows(home, version)
    elif MAC:
        apps = Path.home() / "Applications"
        app = apps / "SongToMIDI.app"
        quoted = str(home).replace("\\", "\\\\").replace('"', '\\"')
        script = (f'do shell script "cd " & quoted form of "{quoted}" & '
                  '" && nohup .venv/bin/python start.pyw >/dev/null 2>&1 &"')
        apps.mkdir(exist_ok=True)
        tmp = apps / ".SongToMIDI-new.app"
        if tmp.exists():
            remove(tmp)
        if run(["osacompile", "-o", tmp, "-e", script], quiet=True).returncode == 0:
            if app.exists():
                remove(app)
            os.replace(tmp, app)
            made["apps"] = str(app)
    else:
        apps = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "applications"
        apps.mkdir(parents=True, exist_ok=True)
        entry = apps / "songtomidi.desktop"
        entry.write_text(
            "[Desktop Entry]\nType=Application\nName=SongToMIDI\nComment=Make a MIDI file from a song\n"
            f"Exec={desktop_arg(venv_python(home))} {desktop_arg(home / 'start.pyw')}\n"
            f"Icon={desktop_text(icon / 'icon.svg')}\nTerminal=false\nCategories=AudioVideo;Audio;\n", encoding="utf-8")
        made["menu"] = str(entry)
    return made


def say_icons(made: dict[str, str], home: Path, update: bool):
    """Tells the user which icons the installer made, and where. An update says nothing when all is as before."""
    if not update:
        for place, path in made.items():
            say(f"SongToMIDI icon {ICON_PLACES[place]}: {path}", "ok")
    missing = [p for p in OUR_PLACES if p not in made and not (update and p == "desktop")]
    if missing:
        say(f"The SongToMIDI icon {places_text(missing)} could not be made. " + (
            f"Use the icon {places_text(made)}." if made else f"To start SongToMIDI, open start.pyw in {home}."), "warn")


def desktop_text(value) -> str:
    """A value for a .desktop file (the Desktop Entry Specification): a backslash, a line break or a tab in a path
    must not change the entry."""
    return str(value).replace("\\", "\\\\").replace("\n", "\\n").replace("\t", "\\t").replace("\r", "\\r")


def desktop_arg(value) -> str:
    """One argument in the Exec line of a .desktop file: in quotes, with the characters that the specification
    reserves escaped, so a folder name cannot add a command."""
    text = str(value)
    for c in ("\\", '"', "`", "$"):
        text = text.replace(c, "\\" + c)
    return desktop_text('"' + text.replace("%", "%%") + '"')


def folder_kb(path: Path) -> int:
    total = 0
    for root, _dirs, files in os.walk(path):
        for f in files:
            try:
                total += os.path.getsize(os.path.join(root, f))
            except OSError:
                pass
    return total // 1024


def register_windows(home: Path, version: str):
    """The entry in Settings, Apps, Installed apps (with its Uninstall button). No administrator rights needed."""
    import winreg

    ps = POWERSHELL
    values = {"DisplayName": "SongToMIDI", "DisplayVersion": version, "Publisher": "SongToMIDI",
              "DisplayIcon": str(home / "src" / "songtomidi" / "gui" / "static" / "icon.ico"),
              "InstallLocation": str(home), "URLInfoAbout": "https://github.com/drGrey32/SongToMIDI",
              "UninstallString": f'"{ps}" -NoProfile -ExecutionPolicy Bypass -File "{home / "uninstall.ps1"}"'}
    try:
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, UNINSTALL_KEY) as key:
            for name, value in values.items():
                winreg.SetValueEx(key, name, 0, winreg.REG_SZ, value)
            winreg.SetValueEx(key, "NoModify", 0, winreg.REG_DWORD, 1)
            winreg.SetValueEx(key, "NoRepair", 0, winreg.REG_DWORD, 1)
            winreg.SetValueEx(key, "EstimatedSize", 0, winreg.REG_DWORD, min(folder_kb(home), 0x7FFFFFFF))
    except OSError as e:
        say(f"SongToMIDI could not be added to the list of installed apps ({e}).", "warn")


def launch(home: Path):
    try:
        if WIN:
            flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            subprocess.Popen([str(venv_python(home, windowed=True)), str(home / "start.pyw")], cwd=str(home),
                             creationflags=flags, close_fds=True)
        elif MAC and (Path.home() / "Applications" / "SongToMIDI.app").exists():
            subprocess.Popen(["open", str(Path.home() / "Applications" / "SongToMIDI.app")])
        else:
            subprocess.Popen([str(venv_python(home)), str(home / "start.pyw")], cwd=str(home),
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError as e:
        say(f"SongToMIDI could not start: {e}", "warn")


# ---- install, update, repair ----------------------------------------------------------------------------------------

def install(args) -> int:
    source, home = SOURCE, app_home()
    version = version_of(source)
    say(f"SongToMIDI {version} installer", "title")
    if struct.calcsize("P") != 8:
        raise Failed("SongToMIDI needs a 64-bit Python and a 64-bit system.")
    if not (3, 11) <= sys.version_info[:2] <= (3, 13):
        raise Failed(f"This installer needs Python 3.11 to 3.13; it runs with {sys.version.split()[0]}.")
    if not (source / "pyproject.toml").is_file() or not version:
        raise Failed("Some files of SongToMIDI are missing.", "Extract the whole ZIP file, then start the installer there.")
    check_home(home)

    lock = FileLock(cache_home() / "install.lock")
    if not lock.acquire():
        raise Failed("Another SongToMIDI installer is running.", "Wait until it is finished.")
    start_after = False
    # The files and folders that the installer makes: only this user can read and change them. SongToMIDI itself
    # starts with the umask from before (the MIDI files that it makes are for the user to share).
    old_umask = None if WIN else os.umask(0o077)
    try:
        same_folder = source == home.resolve() if home.exists() else False
        record = read_json(home / "install.json")
        installed = str(record.get("version") or "")
        if args.update and installed and parse_version(version) < parse_version(installed):
            # An update never installs an older version (an older version can have problems that are repaired).
            # A repair uses the same version.
            raise Failed(f"This update ({version}) is older than the installed SongToMIDI ({installed}). The "
                         "installer does not install an older version.", "Use the newest version of SongToMIDI.")
        quick = cache_home() / "quick-start.json"
        again = time.time() - float(read_json(quick).get("at") or 0) < QUICK_AGAIN
        if installed and not same_folder and not args.repair and not args.update and not again and \
                quick_start_ok(home, source, record, version):
            # The downloaded folder again (people keep the icon of the ZIP folder): start the installed copy at once.
            say(f"SongToMIDI {installed} is installed already. It starts now." if installed == version else
                f"SongToMIDI {installed} is installed already. This download ({version}) is older, so the installed "
                "version starts.", "ok")
            say("If SongToMIDI does not open, start this file again: then it checks and repairs SongToMIDI.", "plain")
            write_json(quick, {"at": time.time()})
            start_after = not args.no_launch
            return 0
        if again and installed and not same_folder and not args.update:
            # Started again soon after a quick start: SongToMIDI did not open. Check and repair everything.
            say("Checking and repairing SongToMIDI...")
            args.repair = True
        try:
            quick.unlink(missing_ok=True)
        except OSError:
            pass
        wait_until_closed(args.wait_pid)
        if installed and not same_folder:
            say(f"Updating SongToMIDI {installed} to {version}." if installed != version
                else f"SongToMIDI {version} is installed already. Checking it.")
        say(f"Program folder: {home}", "plain")
        if not installed:
            say(f"The installer also makes a SongToMIDI icon {places_text(OUR_PLACES)}.", "plain")
        home.mkdir(parents=True, exist_ok=True)
        (home / HOME_MARK).touch()
        for folder in (home, home.parent if home.parent.name == APP else None, cache_home()):
            if folder is not None:
                make_private(folder)

        moved_from = None
        if not venv_python(home).exists():
            for old in legacy_folders(source):
                if old != home.resolve() and migrate(old, home):
                    moved_from = old
                    break
        parts = install_parts(home, source, args.repair, getattr(args, "gpu", False))
        if not same_folder:
            say("Copying the program files...")
            copy_code(source, home)
        record = {"version": version, **parts, "installed": time.strftime("%Y-%m-%d %H:%M:%S")}
        write_json(home / "install.json", record)
        only_update = bool(installed) and not args.repair
        icons = shortcuts(home, version, update=only_update)
        if moved_from is not None and moved_from != source:
            say(f"The old SongToMIDI folder is not needed any more: {moved_from}", "plain")
            say("You can delete it.", "plain")
        if args.update:
            write_json(cache_home() / "update-result.json",
                       {"ok": True, "version": version, "repair": args.repair, "gpu_asked": bool(getattr(args, "gpu", False)),
                        "gpu": parts.get("gpu") or "", "gpu_reason": (parts.get("gpu_setup") or {}).get("reason", "")})
        elif not installed:                # the window says it too: this window closes after a moment
            write_json(cache_home() / "update-result.json", {"ok": True, "first": True, "version": version,
                                                             "icons": list(icons)})
        if not args.update and not same_folder:
            say(f"You can delete the downloaded folder now: {source}", "plain")
        say("")
        gpu, setup = parts.get("gpu") or "none", parts.get("gpu_setup") or {}
        if gpu != "none":
            uses = f"the graphics card: {gpu}."
        elif setup.get("card"):
            uses = "the processor, not the graphics card. " + (setup.get("reason") or
                                                               "Start the installer again to try the graphics card again.")
        else:
            uses = "the processor (this computer has no NVIDIA graphics card)."
        say(f"SongToMIDI {version} is installed. It uses " + uses, "ok")
        say_icons(icons, home, only_update)
        if not args.no_launch:
            say("SongToMIDI starts now.", "ok")
            start_after = True
        return 0
    finally:
        if old_umask is not None:
            os.umask(old_umask)
        lock.release()                 # first: SongToMIDI does not start while an installer holds this lock
        if start_after:
            launch(home)


def quick_start_ok(home: Path, source: Path, record: dict, version: str) -> bool:
    """True when the installed copy is this version (with the same parts) or newer, and its Python works: then there is
    nothing to install."""
    installed = parse_version(str(record.get("version") or ""))
    if not installed or installed < parse_version(version) or not (home / "start.pyw").is_file():
        return False
    setup = record.get("gpu_setup") if isinstance(record.get("gpu_setup"), dict) else {}
    if setup.get("result") == "retry":
        return False            # the graphics-card download did not work last time: try again now
    if setup.get("result") == "none" and setup.get("fix") == "driver":
        card = nvidia_card()    # a new graphics driver: try the graphics card again
        if card and (card["name"], card["driver"]) != (setup.get("card"), setup.get("driver")):
            return False
    if installed == parse_version(version):
        try:
            if record.get("deps") != deps_stamp(source, str(record.get("python") or "")):
                return False
        except Exception:  # noqa: BLE001
            return False
    return _venv_works(home)


def where() -> int:
    home = app_home()
    print(json.dumps({"program": str(home), "python": str(venv_python(home)), "cache": str(cache_home()),
                      "installed": read_json(home / "install.json")}, indent=2))
    return 0


def _start_old_copy():
    """After a failed update: the version from before still works; start it, so the user is not left with nothing."""
    home = app_home()
    if (home / "install.json").is_file() and venv_python(home).exists():
        say("The SongToMIDI you had before starts now.", "plain")
        launch(home)


def main(argv=None) -> int:
    _console()
    ap = argparse.ArgumentParser(prog="installer.py", description="Install, update or repair SongToMIDI.")
    sub = ap.add_subparsers(dest="command", required=True)
    inst = sub.add_parser("install")
    inst.add_argument("--update", action="store_true", help="started by SongToMIDI's own update")
    inst.add_argument("--wait-pid", type=int, default=0, help="wait until this process has ended")
    inst.add_argument("--repair", action="store_true", help="check every part and repair the parts that do not work")
    inst.add_argument("--no-launch", action="store_true", help="do not start SongToMIDI at the end")
    inst.add_argument("--gpu", action="store_true", help="try again to set up the graphics card")
    sub.add_parser("where", help="show where SongToMIDI is installed")
    args = ap.parse_args(argv)
    if args.command == "where":
        return where()
    log_path = open_log()
    for attempt in (1, 2):
        try:
            return install(args)
        except Failed as e:
            log(traceback.format_exc())
            say("")
            say(str(e), "bad")
            if e.hint:
                say(e.hint, "warn")
            say("Nothing is broken. Fix the problem above, then start the installer again.", "plain")
            return _failed(args, str(e), log_path)
        except KeyboardInterrupt:
            say("The installer was stopped. Start it again to finish: it goes on from where it stopped.", "warn")
            return _failed(args, "The update was stopped.", log_path)
        except Exception as e:  # noqa: BLE001
            # A problem that the installer does not know. All steps can be done again, so it tries once more by
            # itself: most such problems (a file that is held for a moment, a short network loss) do not repeat.
            log(traceback.format_exc())
            if attempt == 1:
                say(f"An unexpected problem occurred ({type(e).__name__}). The installer tries again by itself...",
                    "warn")
                time.sleep(3)
                continue
            say(f"The installer had an unexpected problem: {type(e).__name__}: {e}", "bad")
            say("Start the installer again. If that does not help, ask for help and give the file below.", "warn")
            return _failed(args, f"{type(e).__name__}: {e}", log_path)
    return 1


def _failed(args, message: str, log_path: Path | None) -> int:
    if log_path:
        say(f"Details: {log_path}", "plain")
    if getattr(args, "update", False):
        try:
            write_json(cache_home() / "update-result.json", {"ok": False, "message": message,
                                                             "repair": bool(getattr(args, "repair", False))})
        except OSError:
            pass
        _start_old_copy()
    return 1


if __name__ == "__main__":
    sys.exit(main())
