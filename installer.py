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
import urllib.request
from pathlib import Path

APP = "SongToMIDI"
SOURCE = Path(__file__).resolve().parent
WIN, MAC = sys.platform == "win32", sys.platform == "darwin"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
CODE_ITEMS = ("src", "start.pyw", "pyproject.toml", "README.md", "LICENSE", "installer.py", "install.ps1",
              "install.sh", "uninstall.ps1", "uninstall.sh", "SongToMIDI.bat", "SongToMIDI.command")
IGNORE = shutil.ignore_patterns("__pycache__", "*.pyc", "*.egg-info", ".DS_Store")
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


def say(text: str, kind: str = "info"):
    colours = {"info": "36", "ok": "32", "warn": "33", "bad": "31", "plain": "0", "title": "1"}
    print(f"\033[{colours[kind]}m  {text}\033[0m" if _COLOUR else f"  {text}", flush=True)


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


def deps_stamp(source: Path, python_tag: str) -> str:
    """A fingerprint of the parts a version needs. The same fingerprint: no need to install the parts again."""
    text = "\n".join([python_tag, sys.platform, *sorted(dependencies(source)), "pywebview>=5"])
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
    """Run a command. Its output shows in this window unless quiet."""
    kw.setdefault("creationflags", NO_WINDOW if quiet else 0)
    if quiet:
        kw.setdefault("capture_output", True)
        kw.setdefault("text", True)
        kw.setdefault("encoding", "utf-8")
        kw.setdefault("errors", "replace")
    return subprocess.run([str(c) for c in cmd], check=False, **kw)  # noqa: S603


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


def torch_state(py: Path) -> tuple[bool, str]:
    """(PyTorch loads, its CUDA version or "")."""
    r = run([py, "-c", "import torch; print(torch.version.cuda or '')"], quiet=True, timeout=300)
    return r.returncode == 0, (r.stdout or "").strip().splitlines()[-1] if r.returncode == 0 and r.stdout else ""


def pip(py: Path, *args, quiet: bool = False) -> int:
    cmd = [py, "-m", "pip", *args, "--disable-pip-version-check", "--retries", "10", "--timeout", "60"]
    return run(cmd, quiet=quiet).returncode


def install_torch(py: Path, repair: bool) -> bool:
    """True when PyTorch was installed now."""
    works, cuda = torch_state(py)
    choices = torch_choices()
    wants_gpu = any(name.startswith("cu") for name, _ in choices)
    if works and not repair and (cuda or not wants_gpu):
        say("PyTorch is installed already.", "ok")
        return False
    if works:
        say("PyTorch is installed for the processor only. Installing the graphics-card version...")
        pip(py, "uninstall", "-y", "torch", quiet=True)
    for name, index in choices:
        say(f"Installing PyTorch ({name}). This is a large download (up to 3 GB)...")
        args = ["install", "torch"] + (["--index-url", index] if index else [])
        if pip(py, *args) == 0 and torch_state(py)[0]:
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


def vc_runtime():
    say("PyTorch needs the Microsoft Visual C++ runtime. Installing it (Windows asks for permission)...", "warn")
    exe = Path(tempfile.gettempdir()) / "vc_redist.x64.exe"
    try:
        urllib.request.urlretrieve("https://aka.ms/vs/17/release/vc_redist.x64.exe", exe)  # noqa: S310
        run([exe, "/install", "/passive", "/norestart"])
    except Exception as e:  # noqa: BLE001
        say(f"The Visual C++ runtime could not be installed: {e}", "warn")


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
    tag = (run([py, "-c", "import sys; print('%d.%d' % sys.version_info[:2])"], quiet=True).stdout or "").strip()
    stamp = deps_stamp(source, tag)
    record = read_json(home / "install.json")
    if not made and not repair and record.get("deps") == stamp:
        result = self_test(py, source)
        if result.get("ok"):
            say("All parts are installed already. Nothing to download.", "ok")
            return {"deps": stamp, "python": tag, "gpu": result.get("gpu", "")}
        say("Some parts do not work. Installing them again...", "warn")

    if free_gb(home) < UPDATE_GB:
        raise Failed(f"The disk is full ({free_gb(home):.1f} GB free).", "Delete files that you do not need, then try again.")
    if pip(py, "install", "--upgrade", "pip", "--quiet") != 0:
        raise Failed("pip could not be updated.", "Check the internet connection, then start the installer again.")
    new_torch = install_torch(py, repair)
    ensure_compiler(py)
    say("Installing the other parts of SongToMIDI...")
    with tempfile.TemporaryDirectory() as tmp:
        req, pins = Path(tmp) / "requirements.txt", Path(tmp) / "constraints.txt"
        req.write_text("\n".join(dependencies(source)) + "\n", encoding="utf-8")
        version = (run([py, "-c", "import torch; print(torch.__version__)"], quiet=True).stdout or "").strip()
        pins.write_text(f"torch=={version}\n" if version else "", encoding="utf-8")   # keep the graphics-card build
        if pip(py, "install", "-r", req, "-c", pins) != 0:
            raise Failed("Some parts of SongToMIDI could not be installed (see the messages above).",
                         "Check the internet connection, then start the installer again.")
    if pip(py, "install", "--quiet", "pywebview>=5") != 0:
        say("The window part did not install. SongToMIDI opens in your web browser instead.", "warn")
    # An older installer installed the program itself into .venv; the program now runs from the program folder.
    if run([py, "-m", "pip", "show", "songtomidi"], quiet=True).returncode == 0:
        pip(py, "uninstall", "-y", "songtomidi", quiet=True)

    say("Checking that everything works...")
    result = self_test(py, source)
    if not result.get("ok") and WIN and re.search(r"DLL|vcruntime|msvcp", " ".join(result.get("missing", [])), re.I):
        vc_runtime()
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
        wait_until_closed(args.wait_pid)
        same_folder = source == home.resolve() if home.exists() else False
        record = read_json(home / "install.json")
        installed = record.get("version", "")
        if installed and not same_folder and not args.repair and venv_python(home).exists():
            if parse_version(installed) > parse_version(version):
                say(f"SongToMIDI {installed} is installed already. This download ({version}) is older, so the installed "
                    "version starts.", "ok")
                start_after = not args.no_launch
                return 0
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
            write_json(cache_home() / "update-result.json", {"ok": True, "version": version})
        elif not same_folder:
            say(f"You can delete the downloaded folder now: {source}", "plain")
        say("")
        say(f"SongToMIDI {version} is installed. Graphics: {parts.get('gpu') or 'none (processor only)'}.", "ok")
        if not args.no_launch:
            say("SongToMIDI starts now.", "ok")
            start_after = True
        return 0
    finally:
        lock.release()                 # first: SongToMIDI does not start while an installer holds this lock
        if start_after:
            launch(home)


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
    inst.add_argument("--repair", action="store_true", help="install every part again")
    inst.add_argument("--no-launch", action="store_true", help="do not start SongToMIDI at the end")
    sub.add_parser("where", help="show where SongToMIDI is installed")
    args = ap.parse_args(argv)
    if args.command == "where":
        return where()
    try:
        return install(args)
    except Failed as e:
        say("")
        say(str(e), "bad")
        if e.hint:
            say(e.hint, "warn")
        say("Nothing is broken. Fix the problem above, then start the installer again.", "plain")
        if getattr(args, "update", False):
            write_json(cache_home() / "update-result.json", {"ok": False, "message": str(e)})
            _start_old_copy()
        return 1
    except KeyboardInterrupt:
        say("The installer was stopped. Start it again to finish.", "warn")
        return 1
    except Exception as e:  # noqa: BLE001
        say(f"The installer had an unexpected problem: {type(e).__name__}: {e}", "bad")
        say("Start the installer again. If that does not help, ask for help and give this message.", "warn")
        if getattr(args, "update", False):
            write_json(cache_home() / "update-result.json", {"ok": False, "message": f"{type(e).__name__}: {e}"})
            _start_old_copy()
        return 1


if __name__ == "__main__":
    sys.exit(main())
