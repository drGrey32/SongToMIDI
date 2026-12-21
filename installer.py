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
    if info.get("url") and info.get("token"):
        try:
            req = urllib.request.Request(info["url"].split("/?")[0] + "/api/ping", data=b"{}", method="POST",
                                         headers={"X-SongToMIDI": info["token"], "Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=2) as r:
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

def torch_choices() -> list[tuple[str, str | None]]:
    """(name, index URL) to try in turn. macOS: PyPI (with Apple graphics). NVIDIA card: the CUDA builds the driver
    can run; then the processor-only build."""
    if MAC:
        return [("Apple", None)]
    choices = []
    smi = shutil.which("nvidia-smi")
    if smi:
        head = run([smi], quiet=True, timeout=30).stdout or ""
        m = re.search(r"CUDA Version:\s*(\d+)\.(\d+)", head)
        cap_text = (run([smi, "--query-gpu=compute_cap", "--format=csv,noheader"], quiet=True, timeout=30).stdout
                    or "").strip().splitlines()
        name = (run([smi, "--query-gpu=name", "--format=csv,noheader"], quiet=True, timeout=30).stdout
                or "").strip().splitlines()
        try:
            cap = float(cap_text[0]) if cap_text else 0.0
        except ValueError:
            cap = 0.0
        if m:
            cuda = int(m.group(1)) * 10 + int(m.group(2))
            say(f"Graphics card: {name[0] if name else 'NVIDIA'} (driver for CUDA {m.group(1)}.{m.group(2)})")
            tags = []
            if 0 < cap < 7.5:              # GTX 900 and 1000: the newest PyTorch builds have no code for these
                tags = ["cu126"] if cuda >= 126 else []
            else:
                tags = [t for t, need in (("cu130", 130), ("cu128", 128), ("cu126", 126)) if cuda >= need]
            if not tags:
                say("The graphics driver is too old for PyTorch. Update it from nvidia.com for a large speed-up.",
                    "warn")
            choices = [(t, TORCH_INDEX + t) for t in tags]
    else:
        say("No NVIDIA graphics card found. SongToMIDI uses the processor: slower, but it works.", "warn")
    return choices + [("cpu", TORCH_INDEX + "cpu")]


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


def install_torch(py: Path, repair: bool) -> bool:
    """True when PyTorch was installed now."""
    works, cuda = torch_state(py)
    choices = torch_choices()
    wants_gpu = any(name.startswith("cu") for name, _ in choices)
    if works and (cuda or not wants_gpu):      # a PyTorch that loads is not downloaded again, also on a repair
        say("PyTorch is installed already.", "ok")
        return False
    if works:
        say("Installing PyTorch again..." if cuda or not wants_gpu
            else "PyTorch is installed for the processor only. Installing the graphics-card version...")
    for name, index in choices:
        say(f"Installing PyTorch ({name}). This is a large download (up to 3 GB)...")
        # --force-reinstall: pip downloads the new PyTorch first and removes the old one only when the new one is
        # there, so a lost connection never leaves the program without PyTorch.
        args = ["install", "torch"] + (["--force-reinstall"] if works else []) + (["--index-url", index] if index else [])
        if pip(py, *args, tries=2) == 0 and torch_state(py)[0]:
            return True
        say("That did not work. Trying the next choice.", "warn")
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


def repair_parts(py: Path, missing: list[str]) -> bool:
    """Repair the parts that the self-test names: install a part that is missing (a new version of one part can stop
    bringing another), and install a part again when it is there but does not load. True when it did something."""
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
    if not absent and not broken:
        return False
    say("Repairing some parts: " + ", ".join(absent + broken) + "...", "warn")
    done = False
    if absent:
        done = pip(py, "install", *absent, tries=2) == 0 or done
    if broken:
        done = pip(py, "install", "--force-reinstall", "--no-deps", *broken, tries=2) == 0 or done
    return done


def vc_runtime():
    """Install the Microsoft Visual C++ runtime (once per installer run)."""
    if _VC_DONE:
        return
    _VC_DONE.append(True)
    say("PyTorch needs the Microsoft Visual C++ runtime. Installing it (Windows asks for permission)...", "warn")
    exe = Path(tempfile.gettempdir()) / "vc_redist.x64.exe"
    try:
        download_file("https://aka.ms/vs/17/release/vc_redist.x64.exe", exe)
        r = run([exe, "/install", "/passive", "/norestart"], timeout=900)
        log(f"vc_redist -> {r.returncode}")      # 0, 1638 (a newer one is there) and 3010 (restart later) are all fine
    except Exception as e:  # noqa: BLE001
        say(f"The Visual C++ runtime could not be installed: {e}", "warn")
    finally:
        try:
            exe.unlink(missing_ok=True)
        except OSError:
            pass


def download_file(url: str, dest: Path, timeout: float = 60):
    """Download url to dest. A connection that stops for timeout seconds is an error, not a hang."""
    tmp = dest.with_name(dest.name + ".part")
    with urllib.request.urlopen(url, timeout=timeout) as r, open(tmp, "wb") as f:  # noqa: S310
        shutil.copyfileobj(r, f, 1024 * 1024)
    os.replace(tmp, dest)


def install_parts(home: Path, source: Path, repair: bool) -> dict:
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
    if not made and not repair and record.get("deps") == stamp:
        say("Checking the parts that are installed (this can take a minute)...")
        result = self_test(py, source)
        card_unused = (not MAC and result.get("ok") and not str(result.get("gpu", "")).startswith("NVIDIA")
                       and shutil.which("nvidia-smi") and any(n.startswith("cu") for n, _ in torch_choices()))
        if result.get("ok") and not card_unused:
            say("All parts are installed already. Nothing to download.", "ok")
            return {"deps": stamp, "python": tag, "gpu": result.get("gpu", "")}
        if card_unused:
            say("SongToMIDI does not use the graphics card yet. Installing the graphics-card parts...")
        else:
            say("Some parts do not work. Installing them again...", "warn")

    if free_gb(home) < UPDATE_GB:
        raise Failed(f"The disk is full ({free_gb(home):.1f} GB free).", "Delete files that you do not need, then try again.")
    wait_for_internet()
    if pip(py, "install", "--upgrade", "pip", "--quiet") != 0:
        say("pip could not be updated. The installer goes on with the pip that is there.", "warn")
    new_torch = install_torch(py, repair)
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
            say("Trying the newest versions of these parts...", "warn")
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
        if result.get("ok") or not repair_parts(py, result.get("missing", [])):
            break
        result = self_test(py, source)
    if not result.get("ok"):
        raise Failed("SongToMIDI is installed, but some parts do not load: " + "; ".join(result.get("missing", []))[:400],
                     "Start the installer again. If that does not help, ask for help and give this message.")
    if new_torch:                 # the PyTorch download (2-3 GB) in pip's download folder is not needed any more
        pip(py, "cache", "remove", "torch", quiet=True)
    return {"deps": stamp, "python": tag, "gpu": result.get("gpu", "")}


# ---- icons, the Windows "Apps" list, starting the program -----------------------------------------------------------

def shortcuts(home: Path, version: str):
    icon = home / "src" / "songtomidi" / "gui" / "static"
    if WIN:
        env = dict(os.environ, S_TARGET=str(venv_python(home, windowed=True)), S_ARGS=f'"{home / "start.pyw"}"',
                   S_DIR=str(home), S_ICON=str(icon / "icon.ico"))
        script = ("$s = New-Object -ComObject WScript.Shell;"
                  "foreach ($d in @([Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Programs')))"
                  "{ if (-not $d -or -not (Test-Path $d)) { continue };"
                  "  $l = $s.CreateShortcut((Join-Path $d 'SongToMIDI.lnk'));"
                  "  $l.TargetPath = $env:S_TARGET; $l.Arguments = $env:S_ARGS; $l.WorkingDirectory = $env:S_DIR;"
                  "  $l.IconLocation = $env:S_ICON + ',0'; $l.Description = 'Make a MIDI file from a song'; $l.Save() }")
        if run([POWERSHELL, "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script], quiet=True, env=env,
               timeout=120).returncode != 0:
            say("The desktop icon could not be made. Start SongToMIDI from the Start menu.", "warn")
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
        else:
            say("The SongToMIDI app could not be made in Applications.", "warn")
    else:
        apps = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "applications"
        apps.mkdir(parents=True, exist_ok=True)
        (apps / "songtomidi.desktop").write_text(
            "[Desktop Entry]\nType=Application\nName=SongToMIDI\nComment=Make a MIDI file from a song\n"
            f'Exec="{venv_python(home)}" "{home / "start.pyw"}"\nIcon={icon / "icon.svg"}\nTerminal=false\n'
            "Categories=AudioVideo;Audio;\n", encoding="utf-8")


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

    lock = FileLock(cache_home() / "install.lock")
    if not lock.acquire():
        raise Failed("Another SongToMIDI installer is running.", "Wait until it is finished.")
    start_after = False
    try:
        same_folder = source == home.resolve() if home.exists() else False
        record = read_json(home / "install.json")
        installed = str(record.get("version") or "")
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
        home.mkdir(parents=True, exist_ok=True)

        moved_from = None
        if not venv_python(home).exists():
            for old in legacy_folders(source):
                if old != home.resolve() and migrate(old, home):
                    moved_from = old
                    break
        parts = install_parts(home, source, args.repair)
        if not same_folder:
            say("Copying the program files...")
            copy_code(source, home)
        record = {"version": version, **parts, "installed": time.strftime("%Y-%m-%d %H:%M:%S")}
        write_json(home / "install.json", record)
        shortcuts(home, version)
        if moved_from is not None and moved_from != source:
            say(f"The old SongToMIDI folder is not needed any more: {moved_from}", "plain")
            say("You can delete it.", "plain")
        if args.update:
            write_json(cache_home() / "update-result.json", {"ok": True, "version": version, "repair": args.repair})
        elif not same_folder:
            say(f"You can delete the downloaded folder now: {source}", "plain")
        say("")
        gpu = parts.get("gpu") or "none"
        say(f"SongToMIDI {version} is installed. It uses " + ("the processor (no graphics card)." if gpu == "none"
                                                             else f"the graphics card: {gpu}."), "ok")
        if not args.no_launch:
            say("SongToMIDI starts now.", "ok")
            start_after = True
        return 0
    finally:
        lock.release()                 # first: SongToMIDI does not start while an installer holds this lock
        if start_after:
            launch(home)


def quick_start_ok(home: Path, source: Path, record: dict, version: str) -> bool:
    """True when the installed copy is this version (with the same parts) or newer, and its Python works: then there is
    nothing to install."""
    installed = parse_version(str(record.get("version") or ""))
    if not installed or installed < parse_version(version) or not (home / "start.pyw").is_file():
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
