"""How SongToMIDI behaves as a program on this computer: one copy at a time, logs that survive a crash, no sleep in
the middle of a conversion, and clean-up of what a crash or a power cut left behind.

Nothing here imports PyTorch or the models.
"""
from __future__ import annotations

import contextlib
import faulthandler
import logging
import os
import platform
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

from . import __version__

log = logging.getLogger("songtomidi")

APP_ROOT = Path(__file__).resolve().parents[2]      # the folder with start.pyw (src/songtomidi/system.py -> ../..)
LOG_KEEP = 3                                          # older log files kept: songtomidi.1.log ... songtomidi.3.log
_crash_file = None


# ---- processes ---------------------------------------------------------------------------------------------------

def pid_alive(pid: int | None) -> bool:
    """True when a process with this id runs now."""
    if not pid or pid <= 0:
        return False
    if pid == os.getpid():
        return True
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.OpenProcess.restype = wintypes.HANDLE
        handle = k32.OpenProcess(0x1000, False, int(pid))          # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return ctypes.get_last_error() == 5                    # access denied: it exists
        try:
            code = wintypes.DWORD()
            if not k32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return True
            return code.value == 259                               # STILL_ACTIVE
        finally:
            k32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def end_process(pid: int) -> bool:
    """Ends a process (first politely, then by force). True when it is gone."""
    import signal

    if not pid_alive(pid):
        return True
    try:
        os.kill(pid, signal.SIGTERM)          # on Windows this is TerminateProcess
    except OSError:
        pass
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        if not pid_alive(pid):
            return True
        time.sleep(0.1)
    if sys.platform != "win32":
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass
        time.sleep(0.3)
    return not pid_alive(pid)


# ---- one copy at a time --------------------------------------------------------------------------------------------

class InstanceLock:
    """An operating-system lock on a file. The system releases it when the process ends in any way (also after a
    crash or when the process is ended by force), so a lock is never left behind."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self._f = None

    def acquire(self) -> bool:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        f = open(self.path, "a+b")  # noqa: SIM115  (kept open while the lock is held)
        try:
            if sys.platform == "win32":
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

    def wait(self, seconds: float) -> bool:
        deadline = time.monotonic() + seconds
        while True:
            if self.acquire():
                return True
            if time.monotonic() >= deadline:
                return False
            time.sleep(0.25)

    def release(self):
        f, self._f = self._f, None
        if f is None:
            return
        try:
            if sys.platform == "win32":
                import msvcrt

                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(f.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
        f.close()


# ---- keep the computer awake during a conversion -----------------------------------------------------------------

@contextlib.contextmanager
def keep_awake():
    """Stops the computer from going to sleep while the block runs. The screen can still turn off.

    A conversion on the processor can take an hour; a laptop that goes to sleep after 15 minutes would stop it."""
    helper = None
    win = False
    try:
        if sys.platform == "win32":
            import ctypes

            # ES_CONTINUOUS | ES_SYSTEM_REQUIRED, for this thread until it is reset
            win = bool(ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | 0x00000001))
        elif sys.platform == "darwin" and shutil.which("caffeinate"):
            helper = subprocess.Popen(["caffeinate", "-i", "-w", str(os.getpid())],
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        elif shutil.which("systemd-inhibit"):
            helper = subprocess.Popen(
                ["systemd-inhibit", "--what=sleep:idle", "--who=SongToMIDI", "--why=SongToMIDI is converting a song", "--mode=block",
                 "sh", "-c", f"while kill -0 {os.getpid()} 2>/dev/null; do sleep 10; done"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception as e:  # noqa: BLE001  (no way to stop sleep: the conversion still runs)
        log.info("could not keep the computer awake: %s", e)
    try:
        yield
    finally:
        if win:
            try:
                import ctypes

                ctypes.windll.kernel32.SetThreadExecutionState(0x80000000)
            except Exception:  # noqa: BLE001
                pass
        if helper is not None:
            try:
                helper.terminate()
            except Exception:  # noqa: BLE001
                pass


# ---- logs and crashes ----------------------------------------------------------------------------------------------

# The log stays on this computer, but users send it to a helper. So it has no user name (the home folder is "~") and no
# private parts of links: only the parts that name a song are kept (YouTube "v" and "list", Apple "i"). A stream link
# from YouTube has the computer's IP address in its query, and a share link has a code that names the user.
_URL = re.compile(r"https?://[^\s'\"<>()\[\]]+", re.I)
_KEEP_QUERY = ("v", "list", "i")


def _short_url(m: re.Match) -> str:
    from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

    try:
        parts = urlsplit(m.group(0))
        query = urlencode([(k, v) for k, v in parse_qsl(parts.query) if k in _KEEP_QUERY])
        return urlunsplit((parts.scheme, parts.hostname or "", parts.path, query, ""))
    except ValueError:
        return m.group(0).split("?")[0]


def _home_pattern() -> re.Pattern | None:
    forms = set()
    for home in (os.path.expanduser("~"), str(Path.home())):
        if home and len(home) > 3:
            forms |= {home, os.path.realpath(home), home.replace("\\", "/"), home.replace("\\", "\\\\")}     # the last: in a repr()
    if not forms:
        return None
    alts = "|".join(re.escape(f) for f in sorted(forms, key=len, reverse=True))
    return re.compile(f"(?:{alts})(?![\\w.-])", re.I if os.name == "nt" else 0)


_HOME = _home_pattern()


def private(text: str) -> str:
    """text for the log: the home folder as "~", and links without their private parts."""
    text = _URL.sub(_short_url, text)
    return _HOME.sub("~", text) if _HOME else text


class PrivateFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        return private(super().format(record))


def rotate_logs(path: Path):
    """songtomidi.log -> songtomidi.1.log -> ... so the log of a run that crashed is still there after the next start."""
    path = Path(path)
    stem, suffix = path.stem, path.suffix
    for i in range(LOG_KEEP, 0, -1):
        older = path.with_name(f"{stem}.{i}{suffix}")
        newer = path if i == 1 else path.with_name(f"{stem}.{i - 1}{suffix}")
        try:
            if newer.exists():
                os.replace(newer, older)
        except OSError:
            pass


def describe_computer() -> str:
    """One line for the top of the log: which SongToMIDI, which system, which Python."""
    return private(f"SongToMIDI {__version__} · {platform.system()} {platform.release()} ({platform.machine()}) · "
                   f"Python {platform.python_version()} · {sys.executable} · program folder {APP_ROOT}")


def setup_logging(log_path: Path, append: bool = False) -> str:
    """Log to log_path. The window and the terminal start a new log (the old ones are kept); a conversion process
    adds to the log of the window that started it."""
    log_path = Path(log_path)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    if not append:
        rotate_logs(log_path)
        with contextlib.suppress(OSError):          # the old log is still here when another program holds it
            os.truncate(log_path, 0)
    # "a": a conversion process writes to the same file, and "w" would write over its lines
    handler = logging.FileHandler(log_path, mode="a", encoding="utf-8")
    handler.setFormatter(PrivateFormatter("%(asctime)s %(process)d %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(logging.INFO)
    logging.captureWarnings(True)
    if not append:
        log.info(describe_computer())
    return str(log_path)


def catch_crashes(crash_path: Path):
    """Writes every crash to the log: Python errors that nothing caught, in any thread, and hard crashes inside
    PyTorch or a driver (those go to crash.log, because the log handler cannot run any more)."""
    global _crash_file

    def hook(kind, value, tb):
        if issubclass(kind, KeyboardInterrupt):
            sys.__excepthook__(kind, value, tb)
            return
        log.critical("an error that nothing caught", exc_info=(kind, value, tb))

    def thread_hook(args):
        if args.exc_type is SystemExit:
            return
        log.critical("an error that nothing caught in thread %s", getattr(args.thread, "name", "?"),
                     exc_info=(args.exc_type, args.exc_value, args.exc_traceback))

    sys.excepthook = hook
    threading.excepthook = thread_hook
    try:
        crash_path = Path(crash_path)
        if crash_path.exists() and crash_path.stat().st_size > 2_000_000:
            with contextlib.suppress(OSError):      # Windows: another SongToMIDI process can have it open
                crash_path.unlink()
        _crash_file = open(crash_path, "a", encoding="utf-8")  # noqa: SIM115  (open for the life of the process)
        _crash_file.write(f"\n--- {time.strftime('%Y-%m-%d %H:%M:%S')} process {os.getpid()}: {describe_computer()}\n")
        _crash_file.flush()
        faulthandler.enable(file=_crash_file, all_threads=True)
    except Exception as e:  # noqa: BLE001
        log.info("no crash file: %s", e)


# ---- clean-up of what a crash or a power cut left behind ------------------------------------------------------------

WORK_PREFIX = "songtomidi-"
RESULTS = "results"                          # in the cache folder: a result until the window process moves it into the history


def work_folder_owner(name: str) -> int | None:
    """'songtomidi-1234-abcd' -> 1234 (the process that made the work folder)."""
    m = re.match(rf"{WORK_PREFIX}(\d+)-", name)
    return int(m.group(1)) if m else None


def clear_leftovers(cache: Path, models: Path):
    """Removes work folders and half-downloaded model files of processes that do not run any more, and dropped files,
    update downloads and preview files older than a day. Call it only while the instance lock is held."""
    now = time.time()

    def old(p: Path, age: float = 86400) -> bool:
        try:
            return now - p.stat().st_mtime > age
        except OSError:
            return False

    for p in Path(cache).glob(WORK_PREFIX + "*"):
        owner = work_folder_owner(p.name)
        if owner == os.getpid():
            continue
        # A folder of a process that runs is kept, but not for ever: the system can give the same process number to
        # another program later. No conversion runs for 2 days.
        if old(p) if owner is None else (not pid_alive(owner) or old(p, 2 * 86400)):
            shutil.rmtree(p, ignore_errors=True)
    for p in Path(models).glob("*.partial"):
        m = re.search(r"\.(\d+)\.partial$", p.name)
        if (m and not pid_alive(int(m.group(1)))) or old(p):
            with contextlib.suppress(OSError):
                p.unlink()
    for sub in ("dropped", "update", "preview", "sections", RESULTS):           # sections: versions before 0.21
        for p in (Path(cache) / sub).glob("*"):
            if old(p):
                if p.is_dir():
                    shutil.rmtree(p, ignore_errors=True)
                else:
                    with contextlib.suppress(OSError):
                        p.unlink()


# ---- files -----------------------------------------------------------------------------------------------------------

def replace_file(src, dst):
    """os.replace that waits a moment when Windows reports the file as in use (a virus scanner, a cloud folder or the
    search index can hold a new file for a short time)."""
    for i in range(5):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            time.sleep(0.1 * (i + 1))
    os.replace(src, dst)


def write_whole(dst, content, private: bool = False):
    """Write a file beside dst, then put it in place in one step: a crash or a full disk never leaves half a file under
    the real name. content: text, bytes, or a function that writes the file whose name it gets. private: no other user
    of this computer can read the file."""
    tmp = f"{dst}.{os.getpid()}.part"
    try:
        if callable(content):
            content(tmp)
        else:
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_BINARY", 0), 0o600 if private else 0o666)
            with os.fdopen(fd, "wb") as f:
                f.write(content.encode("utf-8") if isinstance(content, str) else content)
                f.flush()
                os.fsync(f.fileno())
        replace_file(tmp, dst)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


class FolderError(Exception):
    """A folder that SongToMIDI cannot save in. The text and the hint are for the user."""

    def __init__(self, message: str, hint: str = ""):
        super().__init__(message)
        self.hint = hint


def folder_for_files(text: str) -> Path:
    """The folder that the user typed or chose: it is made when it is not there, and SongToMIDI can save files in it."""
    p = Path(os.path.expandvars(os.path.expanduser((text or "").strip().strip("'\""))))
    if not p.is_absolute():
        raise FolderError("Type the full path of a folder, for example " + str(Path.home() / "Music") + ".")
    try:
        if p.exists() and not p.is_dir():
            raise FolderError("That path is a file. Type the path of a folder.")
        p.mkdir(parents=True, exist_ok=True)
        probe = p / f".songtomidi-{os.getpid()}-{time.monotonic_ns()}.tmp"
        probe.write_bytes(b"")
        probe.unlink()
        return p.resolve()
    except (OSError, ValueError) as e:                         # ValueError: a null character in the path
        log.info("no files can go into %s: %s", text, e)
        raise FolderError("SongToMIDI cannot save files in that folder.", "Choose another folder." + (
            " Or allow SongToMIDI in Windows Security, “Controlled folder access”." if sys.platform == "win32" else "")) from e


def free_bytes(path: Path) -> int | None:
    """Free space on the disk that holds path (or its nearest folder that exists)."""
    p = Path(path)
    while not p.exists() and p != p.parent:
        p = p.parent
    try:
        return shutil.disk_usage(p).free
    except OSError:
        return None


def memory_gb() -> float | None:
    """The memory of this computer."""
    try:
        if sys.platform == "win32":
            import ctypes

            class Status(ctypes.Structure):
                _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [
                    (name, ctypes.c_ulonglong) for name in ("total", "free", "total_page", "free_page", "total_virtual", "free_virtual", "x")]

            status = Status(length=ctypes.sizeof(Status))
            return status.total / 1024 ** 3 if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)) else None
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 1024 ** 3
    except (OSError, ValueError, AttributeError):
        return None


def installed_copy() -> bool:
    """True when this is the copy the installer made (it has install.json), not a downloaded or developer folder."""
    return (APP_ROOT / "install.json").is_file()
