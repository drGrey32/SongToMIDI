"""The window: a small HTTP server on 127.0.0.1 that serves the page in static/ and runs the same pipeline as the
terminal. The page opens in a native window (pywebview) when that is installed, else in a browser window.

Every API request carries a random token that only the window knows, and the server answers only to 127.0.0.1, so
other web pages and other computers cannot start, stop or read anything.
"""
from __future__ import annotations

import base64
import contextlib
import errno
import functools
import hashlib
import inspect
import json
import logging
import mimetypes
import os
import queue
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from ..search import AUDIO_EXTS
from .. import saving
from ..system import RESULTS, write_whole

log = logging.getLogger("songtomidi")

STATIC = Path(__file__).resolve().parent / "static"
AUDIO_TYPES = tuple("*" + ext for ext in AUDIO_EXTS)
MAX_UPLOAD = 2 * 1024 ** 3
# The page shows album art only from these hosts (the same list is in the content security policy)
THUMB_HOSTS = ("ytimg.com", "googleusercontent.com", "ggpht.com", "sndcdn.com")
PRINT_TOKEN_S = 30 * 60        # the print page in the web browser can read the score sheet for 30 minutes


def _stems(value) -> list[str]:
    """The parts left out of the score sheet: part names ("Drums", "Vocals · backing"), from the window or the
    settings file."""
    if not isinstance(value, list):
        return []
    return sorted({v for v in value if isinstance(v, str) and re.fullmatch(r"[^\x00-\x1f\x7f]{1,80}", v)})[:32]


PREF_VALUES = {"theme": ("system", "light", "dark"), "text": ("standard", "large"), "motion": ("system", "reduced", "off"),
               "score": ("off", "on"), "split": ("on", "off")}
YAMAHA_APP = "https://usa.yamaha.com/support/updates/midi-song-win.html"


OTHER = "other"


def _keyboard(value) -> str:
    """The Yamaha keyboard in Settings: "" (not chosen yet), "none", OTHER (a model that is not in the list), or a model."""
    from ..yamaha import KEYBOARDS, NO_KEYBOARD

    return value if value in (*KEYBOARDS, NO_KEYBOARD, OTHER) else ""


def _on_drive(path) -> bytes:
    """A path on the keyboard, from the hexadecimal digits of the page: a drive ("0:"), or a file or folder on it. No "*" and "?": they would mean
    more than one file."""
    try:
        raw = bytes.fromhex(path if isinstance(path, str) else "")
    except ValueError:
        raw = b""
    if not re.fullmatch(rb'\d:(\\(?!\.\.?(\\|$))[^\x00-\x1f\\/:*?"<>|]+)*', raw):
        raise ApiError("There is no such file or folder.", status=404)
    return raw


def _keyboard_name(text) -> bytes:
    """A name for the keyboard, from what the user typed: simple letters, 50 characters at most (manual, page 122)"""
    from ..yamaha import _ascii

    name = re.sub(r'[\x00-\x1f\\/:*?"<>|]', " ", _ascii(text if isinstance(text, str) else ""))[:50].strip(" .")
    if not name:
        raise ApiError("Type a name with letters or digits.")
    return name.encode("ascii")


def _stamp(path: str) -> list[int] | None:
    """What changes in a file when somebody writes it. None: it is no file."""
    try:
        there = os.stat(path)
    except OSError:
        return None
    return None if os.path.isdir(path) else [there.st_size, int(there.st_mtime)]


def _saved(info: dict) -> dict[str, dict]:
    """{kind: {"path", "state"}} of the files that the user saved from a song of the history. Versions before 0.21 have a list of paths."""
    if isinstance(info.get("saved"), dict):
        return info["saved"]
    ends = ((" (Yamaha).mid", "app"), (".mid", "midi"), (".sty", "style"), (".musicxml", "score"), (".mp3", "mp3"))
    paths = [p for p in (*(info.get("files") or []), info.get("score_saved"), info.get("yamaha_file")) if p]
    out: dict[str, dict] = {}
    for path in paths:
        out.setdefault(next((kind for end, kind in ends if path.endswith(end)), "tracks"), {"path": path})
    return out


def _sent(info: dict) -> dict[str, dict]:
    """{"style" or "lyrics": {"name", "state"}} of the files that the user sent to the keyboard from a song of the history. Versions before 0.25
    could send a style only."""
    sent = info.get("sent") or {}
    return {"style": sent} if "state" in sent else sent


def _kinds(prefs: dict) -> list[str]:
    """The kinds of file that are chosen in "Save as": the user's last choice. The first time: the MIDI file, and the style for the keyboard."""
    from ..saving import KINDS

    if isinstance(prefs.get("save"), list):
        return [k for k in KINDS if k in prefs["save"]]
    return ["midi", "style"] if prefs["keyboard"] not in ("", "none") else ["midi"]


class ApiError(Exception):
    def __init__(self, message: str, hint: str = "", status: int = 400, code: str = ""):
        super().__init__(message)
        self.hint, self.status, self.code = hint, status, code


class Unsupported(Exception):
    """This window has no native file or folder picker."""


# ---- file and folder pickers -------------------------------------------------------------------------------------

class NoDialogs:
    def pick_folder(self, _start: str) -> str:
        raise Unsupported

    def pick_file(self) -> str:
        raise Unsupported


class WebviewDialogs:
    """The native pickers of the pywebview window. pywebview allows them from any thread but the GUI thread."""

    def __init__(self, webview):
        self.webview = webview
        self.window = None

    def _kind(self, name: str):
        fd = getattr(self.webview, "FileDialog", None)
        return getattr(fd, name) if fd is not None else getattr(self.webview, f"{name}_DIALOG")

    @staticmethod
    def _first(result) -> str:
        if not result:
            return ""
        return result if isinstance(result, str) else str(result[0])

    def pick_folder(self, start: str) -> str:
        return self._first(self.window.create_file_dialog(self._kind("FOLDER"), directory=start or ""))

    def pick_file(self) -> str:
        types = ("Audio files (" + ";".join(AUDIO_TYPES) + ")", "All files (*.*)")
        return self._first(self.window.create_file_dialog(self._kind("OPEN"), file_types=types))


class MainThread:
    """Runs functions on the main thread (Tk dialogs must run there on macOS) while the server works elsewhere."""

    def __init__(self):
        self.q: queue.Queue = queue.Queue()

    def call(self, fn, timeout: float = 900):
        box: dict = {}
        done = threading.Event()
        self.q.put((fn, box, done))
        if not done.wait(timeout):
            raise Unsupported
        if "error" in box:
            raise box["error"]
        return box.get("value")

    def loop(self, should_stop):
        while not should_stop():
            try:
                fn, box, done = self.q.get(timeout=0.5)
            except queue.Empty:
                continue
            try:
                box["value"] = fn()
            except Exception as e:  # noqa: BLE001
                box["error"] = e
            finally:
                done.set()


class TkDialogs:
    def __init__(self, main: MainThread):
        self.main = main

    def _run(self, ask):
        def go():
            try:
                import tkinter as tk
                from tkinter import filedialog
                top = tk.Tk()
            except Exception as e:  # no Tk, or no display
                raise Unsupported from e
            try:
                top.withdraw()
                top.attributes("-topmost", True)
                return ask(filedialog, top) or ""
            finally:
                top.destroy()
        return self.main.call(go)

    def pick_folder(self, start: str) -> str:
        return self._run(lambda fd, top: fd.askdirectory(parent=top, initialdir=start or None,
                                                         title="Choose the folder for the MIDI file"))

    def pick_file(self) -> str:
        return self._run(lambda fd, top: fd.askopenfilename(
            parent=top, title="Open an audio file",
            filetypes=[("Audio files", " ".join(AUDIO_TYPES)), ("All files", "*.*")]))


# ---- the backend -------------------------------------------------------------------------------------------------

class Backend:
    def __init__(self, log_path: str, dialogs=None, settings=None, searcher=None, detect=None, make_run=None,
                 updater=None, journal: Path | None = None, defer_hardware: bool = False, history=None):
        from ..history import History
        from ..search import Searcher
        from ..settings import Settings, cache_dir
        from ..update import Updater

        self.log_path = log_path
        self.dialogs = dialogs or NoDialogs()
        self.settings = settings or Settings()
        self.searcher = searcher or Searcher()
        self.updater = updater or Updater(self.settings)
        self.history = history or History(cache_dir() / "history")
        self.entry = ""                       # the song of the history that the window shows
        self.remembered = None                # the run that is in the history (each run one time)
        self.songs: dict[str, object] = {}
        self.lock = threading.RLock()
        self.save_lock = threading.Lock()                 # files of the user are written now
        self.keyboard_lock = threading.Lock()             # a file goes to the keyboard or comes from it now
        self.run = None                       # the conversion (worker.ProcessRun), or a song of the history (history.SavedRun)
        self.make_run = make_run             # for the tests; else worker.ProcessRun
        self.placeholder: dict | None = None  # what the window shows before the conversion process reports
        self.song = None
        self.sid = ""
        self.asked = ""                       # the song that the Quality view shows
        self.want_score = False               # "Show score sheet" now: it can change in a run and after it
        self.saved: dict[str, dict] = {}      # {kind of file: {"path", "state"}}: what the user saved from this result (saving.KINDS)
        self.last_saved = ""                  # the file that "Show in folder" shows
        self.sent: dict[str, dict] = {}       # {"style" or "lyrics": {"name", "state"}}: what the user sent to the keyboard
        self.lyrics: dict | None = None       # the words of this song from LRCLIB (lyrics.find), when the user asked for them
        self.no_lyrics = False                # LRCLIB does not know this song: no file to save
        self.usb = None                       # usb.Watcher: the keyboard on the USB cable (the program starts it, not the tests)
        self.copied: int | None = None        # the per cent of a file that comes from the keyboard now
        self.from_keyboard = ""               # the last file that came from it
        self.style: dict | None = None        # the user's choices on the keyboard style page of this result
        self.job: dict = {}                   # the choices of the last conversion (a reloaded page needs them)
        self.result_seen = True
        self.downloader_refreshed = False
        self.journal = journal                # run.json: which conversion runs, for the next start after a crash
        self.interrupted: dict | None = None
        self.again = ""                       # the song of the notice "Make it again"
        self.updated: dict | None = None      # the result of an update, shown once after the start
        self.last_seen = time.monotonic()
        self.bye_at: float | None = None
        self.url = ""                         # the window's address, with the token
        self.print_tokens: dict[str, float] = {}   # print page key -> end time: it reads only the score sheet and the chords
        self.dialog_lock = threading.Lock()
        self.native = False                   # True in the pywebview window, which cannot print
        self.quit_requested = False
        self.close_ok = False                 # the user agreed to close while a conversion runs
        self.close_window = None              # set by the window: closes it
        self.raise_window = None              # set by the window: brings it to the front
        self.paint_window = None              # set by the window: the title bar in the colours of the page
        self.name_window, self.window_title = None, ""      # set by the window: its name in the title bar and the taskbar
        self.hw = None
        self.hellos = 0                       # how many times a page asked /api/hello (the start watchdog reads it)
        self.page = ""                        # the newest page: an older page (another window) closes itself
        self.minimized = False                # the native window is minimized (set by its events)
        self.previewer = None                 # preview.Previewer, made at the first "Listen"
        self.maker = None                     # minus.Maker, made when the style page wants the song without the voice
        self._detect_fn = detect
        self._hw_thread: threading.Thread | None = None
        self._hw_lock = threading.Lock()
        self._hw_retried = False
        if not defer_hardware:
            self.start_hardware_check()
        threading.Thread(target=self.searcher.warm, daemon=True, name="search warm-up").start()     # the first search is then fast

    # -- helpers
    def _end_maker(self):
        """No process takes the voice out of a song any more."""
        if self.maker is not None:
            self.maker.end()

    def start_hardware_check(self, again: bool = False) -> bool:
        """Find out what this computer can do (a separate process loads PyTorch; this can take a minute). The window
        starts it after the page shows, so PyTorch does not slow down the start of the window. again: check one more
        time after a failure. True when a check started now."""
        with self._hw_lock:
            if self._hw_thread is not None and (self._hw_thread.is_alive() or not again or self.hw is not None):
                return False
            self._hw_thread = threading.Thread(target=self._detect, args=(self._detect_fn,), daemon=True,
                                               name="hardware check")
            self._hw_thread.start()
            return True

    def _detect(self, detect):
        try:
            if detect is None:
                from ..worker import detect_hardware as detect
            self.hw = detect()
            log.info("hardware: %s", self.hw)
        except Exception:
            log.exception("hardware detection failed")

    def _keep_song(self, song) -> dict:
        sid = uuid.uuid4().hex[:12]
        with self.lock:
            self.songs[sid] = song
            if len(self.songs) > 500:          # search results pile up while typing; keep the newest, and the one in use
                for old in list(self.songs)[:250]:
                    if old not in (self.sid, self.again, self.asked):
                        self.songs.pop(old, None)
        return self.song_json(sid, song)

    @staticmethod
    def safe_thumb(url: str) -> str:
        """The album art address when it is https on a known image host, else "" (the page then shows no picture)."""
        from urllib.parse import urlsplit

        try:
            parts = urlsplit(url or "")
            host = (parts.hostname or "").lower()
        except ValueError:
            return ""
        ok = parts.scheme == "https" and any(host == h or host.endswith("." + h) for h in THUMB_HOSTS)
        return url if ok and not parts.username and not parts.port else ""

    @staticmethod
    def song_json(sid: str, song) -> dict:
        return {"id": sid, "title": song.title, "artist": song.artist, "album": song.album, "length": song.length,
                "thumb": Backend.safe_thumb(song.thumb), "path": bool(song.path), "kind": song.kind}

    def _song(self, sid: str):
        song = self.songs.get(sid or "")
        if song is None:
            raise ApiError("That song is no longer in the list. Search for it again.", status=404)
        if not song.seconds and song.url:
            # A song from the quick list has no length; the full search usually found the same recording with it
            with self.lock:
                other = next((s for s in reversed(list(self.songs.values()))
                              if s.url == song.url and s.seconds), None)
            if other is not None:
                song.seconds = other.seconds
        return song

    def _hardware(self):
        self.start_hardware_check()
        thread = self._hw_thread
        thread.join(timeout=20)
        if self.hw is None and thread.is_alive():   # the first start of PyTorch can take minutes
            raise ApiError("SongToMIDI is still checking what this computer can do.",
                           "The first start after an installation can take a minute or two.", status=503)
        if self.hw is None and not self._hw_retried:
            # The first check can fail when the computer is very busy (a virus scan of the new files): check again once
            self._hw_retried = True
            log.info("the hardware check failed; checking again")
            self.start_hardware_check(again=True)
            raise ApiError("SongToMIDI is still checking what this computer can do.",
                           "The first start after an installation can take a minute or two.", status=503)
        if self.hw is None:
            raise ApiError("SongToMIDI cannot start the part that separates the instruments and writes the notes.",
                           "Click “Check again”. If the problem stays, start the SongToMIDI installer again: it "
                           "repairs the installation.", status=500, code="hardware")
        return self.hw

    def check_hardware_again(self) -> dict:
        """The user clicked “Check again” after the hardware check failed."""
        self._hw_retried = True
        self.start_hardware_check(again=True)
        return {"ok": True}

    def output_dir(self) -> str:
        """The folder of the last MIDI file, or the default folder when the saved value is damaged."""
        from ..settings import default_output_dir

        try:
            return str(self.settings.last_output_dir)
        except Exception:  # noqa: BLE001
            return str(default_output_dir())

    @property
    def running(self) -> bool:
        """A conversion works. Its process can exist for a moment after the end: that is no work."""
        return self.run is not None and self.run.alive and not self._over()

    def prefs(self) -> dict:
        p = self._stored_prefs()
        return {**p, "save": _kinds(p)}

    def _stored_prefs(self) -> dict:
        saved = self.settings.data.get("window")
        p = dict(saved) if isinstance(saved, dict) else {}       # a damaged settings file: the defaults
        for k, allowed in PREF_VALUES.items():
            if p.get(k) not in allowed:
                p[k] = allowed[0]
        try:
            p["signaturePlays"] = int(p.get("signaturePlays") or 0)
        except (TypeError, ValueError):
            p["signaturePlays"] = 0
        p["scoreHide"] = _stems(p.get("scoreHide"))
        p["keyboard"] = _keyboard(p.get("keyboard"))
        return p

    # -- the record of a running conversion, for the next start after a crash or a power cut
    def _write_journal(self, song):
        if not self.journal:
            return
        from dataclasses import asdict

        try:
            self.journal.parent.mkdir(parents=True, exist_ok=True)
            write_whole(self.journal, json.dumps({"song": asdict(song)}), private=True)
        except (OSError, TypeError, ValueError) as e:
            log.info("could not write %s: %s", self.journal, e)

    def _clear_journal(self):
        if self.journal:
            try:
                self.journal.unlink()
            except OSError:
                pass

    def read_journal(self):
        """At the start: a conversion that was running when SongToMIDI closed unexpectedly."""
        from ..search import Song

        if not self.journal or not self.journal.is_file():
            return
        try:
            info = json.loads(self.journal.read_text(encoding="utf-8"))
            fields = {k: v for k, v in (info.get("song") or {}).items() if k in Song.__dataclass_fields__}
            song = Song(**fields)
            usable = bool(song.url) or bool(song.path and os.path.isfile(song.path))
            kept = self._keep_song(song) if usable else None
            self.again = kept["id"] if kept else ""
            self.interrupted = {"title": song.title, "artist": song.artist, "song": kept}
            log.info("the last conversion (%s) did not finish: SongToMIDI closed unexpectedly", song.label)
        except Exception as e:  # noqa: BLE001
            log.info("could not read %s: %s", self.journal, e)
        self._clear_journal()

    def read_update_result(self, path: Path):
        """At the start after an update: did it work?"""
        try:
            self.updated = json.loads(path.read_text(encoding="utf-8"))
            path.unlink()
            log.info("update result: %s", self.updated)
        except FileNotFoundError:
            pass
        except Exception as e:  # noqa: BLE001
            log.info("could not read %s: %s", path, e)

    # -- API
    def hello(self, page: str = "") -> dict:
        from .. import __version__

        self.hellos += 1
        if page:
            self.page = page[:64]
        self.start_hardware_check()           # the page shows now: find out what this computer can do
        run = None
        if self.run is not None and (self.running or not self.result_seen):
            run = self.snapshot([])
        interrupted, self.interrupted = self.interrupted, None
        updated, self.updated = self.updated, None
        if updated and not updated.get("ok"):
            updated = {"ok": False, "message": str(updated.get("message") or "")[:300], "repair": bool(updated.get("repair"))}
        return {"prefs": self.prefs(), "run": run, "example": False, "keyboard": self._plugged(), "native": self.native, "version": __version__,
                "folder": self.output_dir(),
                "update": self.updater.info(), "interrupted": interrupted, "updated": updated,
                "unsaved": None if run or updated or interrupted else self._unsaved()}

    def _unsaved(self) -> dict | None:
        """The last song, when SongToMIDI closed and none of its files was saved: the window says one time where it is."""
        info = next(iter(self.history.songs()), None)
        if info is None or _saved(info) or info.get("sent") or info.get("told"):
            return None
        self.history.update(info["id"], told=True)
        return {"id": info["id"], "title": (info.get("song") or {}).get("title") or ""}

    def search(self, q: str, wide: bool = False, quick: bool = False) -> dict:
        """The full search (YouTube Music), or with wide the search of all of YouTube and SoundCloud too. quick: only the
        most-played songs for the letters that are typed so far, at once."""
        from ..search import Found, is_network_error

        q = (q or "").strip()
        if not q:
            return {"songs": [], "weak": False, "wide": wide, "pending": False, "suggestions": []}
        if len(q) > 300:
            raise ApiError("That text is too long for a search. Type the song name and the artist.")
        if quick:
            # Only a head start for the full search, which comes next: a problem here shows nothing
            try:
                found = self.searcher.quick(q)
            except Exception as e:  # noqa: BLE001
                log.info("quick search failed: %s", e)
                found = Found([])
            return {"songs": [self._keep_song(s) for s in found.songs]}
        try:
            # The window asks for the wide search itself when the quick search is weak, for the newest words only
            found = self.searcher.find_wide(q, patience=0.6) if wide else self.searcher.find(q)
        except Exception as e:
            log.warning("search failed: %s", e)
            self._refresh_downloader_later()
            if is_network_error(e):
                raise ApiError("SongToMIDI cannot reach the internet.",
                               "Check the internet connection, then search again.", status=502) from e
            raise ApiError("YouTube Music did not answer.", "Search again in a minute. You can also paste a link "
                           "to the song, or open an audio file.", status=502) from e
        return {"songs": [self._keep_song(s) for s in found.songs], "weak": found.weak, "wide": found.wide,
                "pending": found.pending, "suggestions": found.suggestions}

    def resolve(self, text: str) -> dict:
        from ..search import (
            SongError,
            is_network_error,
            looks_like_file,
            looks_like_missing_file,
            looks_like_url,
            song_from_file,
            song_from_url,
        )

        text = (text or "").strip()
        try:
            if looks_like_file(text):
                return {"song": self._keep_song(song_from_file(text))}
            if looks_like_missing_file(text):
                raise ApiError("There is no audio file at that path.", "Check the path, or drag the file into the window.")
            if looks_like_url(text):
                return {"song": self._keep_song(song_from_url(text, self.searcher))}
        except SongError as e:
            raise ApiError(str(e)) from e
        except ApiError:
            raise
        except Exception as e:
            log.warning("could not read %s: %s", text, e)
            if is_network_error(e):
                raise ApiError("SongToMIDI cannot reach the internet.",
                               "Check the internet connection, then press Enter again.", status=502) from e
            raise ApiError("SongToMIDI could not read that link.",
                           "Type the song name and the artist instead, or open an audio file.", status=502) from e
        raise ApiError("That is not a link or an audio file.", "Type the song name to search for it.")

    def upload(self, name: str, read, size: int) -> dict:
        from ..audio import safe_file_name
        from ..search import song_from_file
        from ..settings import cache_dir
        from ..system import free_bytes

        name = safe_file_name(os.path.basename(name or ""))
        if not name.lower().endswith(AUDIO_EXTS):
            raise ApiError("SongToMIDI opens audio files only (MP3, WAV, FLAC, M4A and others).")
        if size <= 0 or size > MAX_UPLOAD:
            raise ApiError("The file is empty or larger than 2 GB.")
        free = free_bytes(cache_dir())
        if free is not None and free < size + 500e6:
            raise ApiError("The disk is almost full, so SongToMIDI cannot take this file.",
                           "Delete files that you do not need, then try again.")
        folder = cache_dir() / "dropped" / uuid.uuid4().hex[:8]
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / name
        left = size
        try:
            with open(path, "wb") as f:
                while left > 0:
                    chunk = read(min(left, 1 << 20))
                    if not chunk:
                        raise ApiError("The file did not arrive completely. Drag it into the window again.")
                    f.write(chunk)
                    left -= len(chunk)
        except BaseException:
            shutil.rmtree(folder, ignore_errors=True)
            raise
        return {"song": self._keep_song(song_from_file(str(path)))}

    @contextlib.contextmanager
    def _one_dialog(self):
        """One file or folder window at a time: a second click does not open another one after the first."""
        if not self.dialog_lock.acquire(blocking=False):
            raise ApiError("The window to choose a file or a folder is open already.", status=409, code="dialog")
        try:
            yield
        finally:
            self.dialog_lock.release()

    def pick_file(self) -> dict:
        from ..search import song_from_file

        try:
            with self._one_dialog():
                path = self.dialogs.pick_file()
        except Unsupported:
            return {"unsupported": True}
        return {"song": self._keep_song(song_from_file(path))} if path else {"cancelled": True}

    def pick_folder(self, current: str) -> dict:
        try:
            with self._one_dialog():
                path = self.dialogs.pick_folder(current)
        except Unsupported:
            return {"unsupported": True}
        return self.check_folder(path) if path else {"cancelled": True}

    def check_folder(self, folder: str) -> dict:
        from ..system import FolderError, folder_for_files

        try:
            return {"folder": str(folder_for_files(folder))}
        except FolderError as e:
            raise ApiError(str(e), e.hint, code="folder") from e

    def options(self, sid: str) -> dict:
        from ..app import auto_quality, step_estimates
        from ..pipeline import LONG_SECONDS, length_problem
        from ..notes import download_mb
        from ..separate import MODELS, needs_download, voices_model
        from ..settings import models_folder

        song = self._song(sid)
        self.asked = sid                         # the page shows this song: its number must stay valid, also after a long search
        if not self.running:
            self._name_window("SongToMIDI")
        hw = self._hardware()
        self.settings.reload()               # the speeds the last conversion measured
        secs = song.seconds or 210
        models_dir = models_folder()
        qualities, writer = [], download_mb()
        for m in MODELS:
            est = step_estimates(m, hw.device, self.settings, secs, local=bool(song.path))
            one = step_estimates(m, hw.device, self.settings, secs, local=bool(song.path), split=False)
            voices = voices_model(m)
            # "seconds" and "voices_mb" with "Split instruments into parts" on; "seconds_one" with it off
            qualities.append({"key": m.key, "label": m.label, "blurb": m.blurb,
                              "seconds": round(sum(v for k, v in est.items() if k != "find")),
                              "seconds_one": round(sum(v for k, v in one.items() if k != "find")),
                              "download_mb": writer + (m.download_mb if needs_download(m, models_dir) else 0),
                              "voices_mb": voices.download_mb if voices and needs_download(voices, models_dir) else 0})
        length, problem = "", length_problem(song.seconds or 0)
        if problem:
            length = problem[0]
        elif song.seconds and song.seconds > LONG_SECONDS:
            length = (f"This recording is {round(song.seconds / 60)} minutes long. A long recording takes much more "
                      "time and memory than a song.")
        return {"hardware": {"note": hw.note, "action": hw.action},
                "recommended": auto_quality(hw, self.settings, secs, split=self.prefs().get("split") != "off"),
                "qualities": qualities,
                "folder": self.output_dir(), "song_seconds": secs,
                "length_known": bool(song.seconds), "length_note": length}

    def start(self, body: dict) -> dict:
        from .. import pipeline
        from ..app import step_estimates
        from ..separate import MODELS, first_download_mb, model
        from ..settings import cache_dir, models_folder
        from ..state import RunState
        from ..update import _refresh_lock
        from ..worker import ProcessRun, view_of

        with self.lock:
            if self.run is not None and self.run.alive and self._over():
                self.run.end()                 # it has reported its end: do not wait until it has deleted its work folder
            if self.running:
                raise ApiError("A conversion is already running.", status=409, code="running")
            if self.updater.info()["state"] in ("downloading", "repairing", "starting"):
                raise ApiError("SongToMIDI is getting an update. Wait until it opens again.", status=409)
            if _refresh_lock.locked():         # pip changes the downloader now: a new conversion must not load it
                raise ApiError("SongToMIDI is updating its YouTube downloader. The conversion starts when that is "
                               "finished (about one minute).", status=503, code="downloader")
            song = self._song(body.get("song"))
            if song.path and not os.path.isfile(song.path):
                raise ApiError("The audio file is not in its folder any more.", "Open the file again.")
            quality = body.get("quality")
            if quality not in [m.key for m in MODELS]:
                raise ApiError("Choose how carefully to separate the instruments.")
            problem = pipeline.length_problem(song.seconds or 0)
            if problem:
                raise ApiError(*problem)
            hw = self._hardware()
            self._end_maker()                   # the conversion needs the graphics card and the memory
            choice = model(quality)
            secs = song.seconds or 300
            split = body.get("split") is not False
            problem = pipeline.space_problem(cache_dir(), secs, len(choice.stems), split,
                                             first_download_mb(choice, models_folder(), split))
            if problem:
                raise ApiError(*problem)
            opts = pipeline.Options(song=song, quality=quality, out_dir=None, file_name=song.file_name, split=split, device=hw.device)
            estimates = step_estimates(choice, hw.device, self.settings, song.seconds or 210, local=bool(song.path),
                                       split=split)
            blank = RunState(song.label)
            for s in blank.steps:
                s.estimate = estimates.get(s.key)
            self.placeholder = view_of(blank, set())[0]
            self._remember()
            self.run = (self.make_run or ProcessRun)(opts, str(self.settings.path), self.log_path, estimates, song.label)
            self.song, self.sid, self.result_seen = song, body.get("song"), False
            self.want_score = self.prefs()["score"] == "on"
            self.saved, self.last_saved, self.sent, self.style, self.lyrics, self.no_lyrics, self.entry = {}, "", {}, None, None, False, ""
            self._clear_results()
            self.job = {"quality": quality}
            self._write_journal(song)
        return {"ok": True}

    @property
    def writes(self) -> bool:
        """A file is saved, or the keyboard gets or gives one: the window must not close now."""
        return self.save_lock.locked() or self.keyboard_lock.locked()

    def _over(self) -> bool:
        """The run has told how it ended (its process can still exist for a moment)."""
        view = self.run.read()[0] or {}
        return any(view.get(k) for k in ("finished", "error", "stopped"))

    def stop(self) -> dict:
        if self.running:
            self.run.stop()
        return {"ok": True}

    def snapshot(self, have) -> dict:
        from ..worker import SILENT_AFTER, crash_words

        run = self.run
        if run is None:
            raise ApiError("No conversion has started.", status=404)
        have = set(have or [])
        alive = run.alive                         # first: a run that has ended does not change any more
        view, data = run.read()
        view = view or self.placeholder or {}
        asked_stop = bool(view.get("stop_requested") or getattr(run, "stop_sent", None))
        if view.get("finished"):
            status = "finished"
        elif view.get("error"):
            status = "failed"
        elif view.get("stopped") or (asked_stop and not alive):
            status = "stopped"
        elif asked_stop:
            status = "stopping"
        elif not alive:
            status = "failed"
        else:
            status = "running"
        error = None
        if view.get("error"):
            error = {"message": view["error"], "hint": view.get("error_hint") or ""}
        elif status == "failed":
            msg, hint = crash_words(run.exitcode)
            error = {"message": msg, "hint": hint}
        steps = view.get("steps") or []
        if status == "failed" and view.get("error_code") == "downloader" and self._refresh_downloader_now():
            error["hint"] = ("SongToMIDI now gets the newest version of its YouTube downloader. Wait one minute, "
                             "then click “Try again”.")
        silent = status == "running" and time.monotonic() - run.last_report > SILENT_AFTER
        active = next((s for s in steps if s["status"] == "active"), None)
        slow = bool(active and active.get("estimate") and active["elapsed"] > max(90.0, 2.5 * active["estimate"]))
        if status not in ("running", "stopping"):
            self._clear_journal()
            if status != "finished" or have:          # the window has the result now
                self.result_seen = True
        if status == "finished":
            self._remember()
        final = view.get("final")
        if final is not None:
            final = {**final, "score": bool(final.get("score") and self.want_score), "files": self._files() if status == "finished" else []}
            if status == "finished" and not self.entry:
                final["note"] = f"{final.get('note') or ''} SongToMIDI cannot keep this song. Save the files now.".strip()
            final.pop("path", None)
        out = {k: v for k, v in data.items()
               if k not in have and k not in ("score_raw", "yamaha_raw", "kept") and (k != "score" or (final and final["score"]))}
        title = self._window_title(status, view.get("remaining"))
        return {"status": status, "title": title, "steps": steps, "remaining": view.get("remaining"), "stems": view.get("stems") or [],
                "tracks": view.get("tracks") or [],
                "song": self.song_json(self.sid, self.song), "job": self.job, "song_seconds": view.get("song_seconds"),
                "final": final, "error": error, "silent": silent, "slow": slow, "data": out}

    def _window_title(self, status: str, left: float | None) -> str:
        """The name of the window: the taskbar shows how far a conversion is, also when the window is minimized."""
        song = self.song.title if self.song else ""
        now = f"{max(1, round(left / 60))} min left" if left else "Converting"
        state = {"finished": "Ready", "failed": "Not converted", "running": now}.get(status)
        title = f"{state}: {song}" if state else "SongToMIDI"
        self._name_window(title)
        return title

    def _name_window(self, title: str):
        if self.name_window and title != self.window_title:
            self.window_title = title
            try:
                self.name_window(title)
            except Exception as e:  # noqa: BLE001
                log.info("could not name the window: %s", e)

    def _hidden(self) -> list[str]:
        """The parts left out of the score sheet: only while the user sees the sheet and its parts."""
        return self.prefs()["scoreHide"] if self.want_score else []

    def _chosen(self, raw: dict) -> dict:
        """The score with only the parts chosen in the Score sheet section (all parts when none of them is chosen)."""
        hide = set(self._hidden())
        parts = [p for p in raw.get("parts") or [] if p.get("name") not in hide]
        return dict(raw, parts=parts) if parts else raw

    # -- saving the files that the user chooses
    def _result(self):
        """The result that the window shows, for saving.py."""
        from ..saving import Result

        data = self.run.read()[1]
        raw, score, kept, song = data.get("yamaha_raw"), data.get("score_raw"), data.get("kept") or {}, self.song
        style = raw if raw and self.prefs()["keyboard"] != "none" else None
        entry, folder = self.entry, kept.get("folder") or (str(self.history.sound(self.entry)) if self.entry else "")
        run, choice = self.run, self._yamaha_choice(self._style(raw)) if raw else {}
        return Result(midi=(lambda: self.history.midi(entry)) if entry else Path(folder, kept.get("midi") or "song.mid").read_bytes,
                      folder=Path(folder), kept=kept, yamaha=style, choice=choice if style else {},
                      score=self._chosen(score) if score else None,
                      lyrics=(lambda: self._lyrics_text(raw, run, entry, song, choice)) if raw and not self.no_lyrics else None,
                      tags={"title": song.title, "artist": song.artist, "album": song.album} if song else {})

    def _state(self, kind: str, result) -> str:
        """What a file of this kind depends on, as a short text. When it changes, the file on the disk is old."""
        if kind == "score":
            return json.dumps(sorted(self._hidden()))
        if kind == "lyrics":
            return json.dumps([result.choice.get(k) or 0 for k in ("shift", "beat")])
        if kind not in ("style", "app"):
            return ""
        from ..yamaha import check

        return hashlib.sha256(json.dumps(check(result.yamaha, result.choice), sort_keys=True, default=str).encode()).hexdigest()[:16]

    def _files(self) -> list[dict]:
        """The kinds of file that this result can give: [{"kind", "name", "folder", and "sent" for the style and the lyrics: the keyboard has it as it
        is now}].
        name: the file that the user saved, "" when there is none,
        when it is gone, or when the user changed something after it. Versions before 0.21 did not keep what a file depends on ("state"),
        and their style file does not follow the chords of the player: it is old."""
        result, out = self._result(), []
        for kind in result.kinds():
            old = self.saved.get(kind) or {}
            path = old.get("path") or ""
            try:
                there = bool(path) and os.path.exists(path)
                if there and kind in saving.CHANGE:
                    there = old["state"] == self._state(kind, result) if "state" in old else kind != "style"
            except (TypeError, ValueError, KeyError, AttributeError):         # a choice that is not usable
                there = False
            out.append({"kind": kind, "name": os.path.basename(path) if there else "", "folder": os.path.dirname(path) if there else ""})
            if kind in ("style", "lyrics"):
                out[-1]["sent"] = self._is_sent(result, kind)
        return out

    def _is_sent(self, result, kind: str) -> bool:
        try:
            return kind in self.sent and self.sent[kind].get("state") == self._state(kind, result)
        except (TypeError, ValueError, KeyError, AttributeError):             # a choice that is not usable
            return False

    def save(self, body: dict) -> dict:
        """Save the kinds of file that the user chose in the folder. The same file again: it is written over, in the same folder."""
        folder = self.check_folder(body["folder"] if isinstance(body.get("folder"), str) and body["folder"] else self.output_dir())["folder"]
        run, entry, result, song = self._shown(body)
        self.settings.last_output_dir = folder
        self._save_settings()
        kinds = [k for k in result.kinds() if k in (body.get("kinds") or [])]
        with self.save_lock:
            problem = self._save(kinds, folder, run, entry, result, song)
        return {"files": self._files() if self.run is run else [], "folder": folder, "problem": problem}

    def _shown(self, body: dict) -> tuple:
        """What the window shows now, with the choices of the style page in this request: the window can show another song when the files are
        written. -> (the run, its entry in the history, saving.Result, the name of the song for a file)"""
        with self.lock:
            if self.run is None or not ((self.run.read()[0] or {}).get("final") or {}).get("path"):
                raise ApiError("There is no result yet.", status=404)
            if isinstance(body.get("choice"), dict):
                self.yamaha_choice_keep(body["choice"])
            return self.run, self.entry, self._result(), os.path.splitext(self.song.file_name)[0]

    # -- the keyboard on the USB cable
    def _plugged(self) -> dict | None:
        """The keyboard that is connected now: its own name, and its value in the list of keyboards."""
        from ..yamaha import KEYBOARDS

        model = self.usb.model if self.usb is not None else ""
        known = model.rstrip("+")                    # the PSR-SX720+ has the sounds of the PSR-SX720
        return {"model": model, "keyboard": known if known in KEYBOARDS else OTHER,
                "copied": self.copied} if model else None

    def _abilities(self) -> list[str]:
        """What the user can do with the files of this keyboard: only what a real one of this model did (usb.PROVEN)."""
        from ..usb import FUNCTIONS, PROVEN

        return list(FUNCTIONS) if self.usb.model in PROVEN else []

    def _on_keyboard(self, step, calm: bool = False):
        """calm: not while somebody plays the keyboard"""
        from ..usb import NOT_THERE, Playing, UsbError

        try:
            if self.usb is None:
                raise UsbError(NOT_THERE)
            return self.usb.use(step, calm)
        except Playing as e:
            raise ApiError(str(e), status=409, code="playing") from e
        except UsbError as e:
            log.warning("the keyboard on the USB cable: %s", e.__cause__ or e)
            raise ApiError(str(e), status=409, code="keyboard") from e

    def keyboard_files(self, folder: str, calm: bool = False) -> dict:
        """The contents of a folder of the keyboard. folder: its path as hexadecimal digits (a name can have any bytes), "" for the drives, with the
        folders of the keyboard's own memory. calm: not while somebody plays the keyboard. A file that SongToMIDI sent and that is not there any
        more can be sent again."""
        def drives(k) -> list[dict]:
            out = []
            for n in range(3):
                name = k.drive(n)
                if not name:
                    break
                path = b"%d:" % n
                folders = [] if n else [r for r in self._rows(path, k) if r["folder"]]
                out.append({"name": name, "free": k.free(n), "path": path.hex(), "folders": folders})
            return out

        if not folder:
            return {"drives": self._on_keyboard(drives), "can": self._abilities()}
        path = _on_drive(folder)
        got = self._on_keyboard(lambda k: self._folder(path, k), calm)
        there = {bytes.fromhex(r["path"]).lower() for r in got["rows"]}
        gone = self._not_sent(lambda x: x.rpartition(b"\\")[0] == path.lower() and x not in there)
        return {"folders": [got], "files": self._files() if gone else []}

    def _folder(self, path: bytes, k) -> dict:
        return {"path": path.hex(), "rows": self._rows(path, k), "free": k.free(int(path[:1]))}

    @staticmethod
    def _rows(path: bytes, k) -> list[dict]:
        """fixed: the user cannot rename, move or delete it. takes: the user can put new things in this folder."""
        from ..usb import Entry, fixed

        path += b"\\"
        return [{"name": e.title, "path": (path + e.name).hex(), "folder": e.folder, "bytes": e.size, "fixed": fixed(path + e.name, e),
                 "takes": e.folder and not fixed(path + e.name + b"\\x", Entry(b"x", True, 0))} for e in k.folder(path)]

    def keyboard_do(self, body: dict) -> dict:
        """One change on the keyboard: body["do"] is "delete", "rename", "folder" (a new one) or "move", or "copy" a file to this computer.
        path: the file or folder. name: its new name, without the ending. to: the folder where it goes. -> where it is now, and the new contents of
        the folders that changed"""
        do, path = body.get("do"), _on_drive(body.get("path"))
        if self._plugged() and do not in self._abilities():
            raise ApiError("SongToMIDI cannot do this on this keyboard.", status=409, code="keyboard")
        if do == "copy":
            return self._copy_from_keyboard(path)
        parent, _, old = path.rpartition(b"\\")
        name = _keyboard_name(body.get("name")) if do in ("rename", "folder") else old
        to = path if do == "folder" else _on_drive(body.get("to")) if do == "move" else parent
        if do == "move" and (to.lower() + b"\\").startswith(path.lower() + b"\\"):
            raise ApiError("A folder cannot go into itself.")

        def step(k):
            new = to + b"\\" + name
            if do == "delete":
                k.delete(path)
            elif do == "folder":
                k.make_folder(new)
            else:
                e = k.entry(path)
                end = os.path.splitext(old)[1] if do == "rename" and e and not e.folder else b""
                new = new[:len(to) + 51 - len(end)].rstrip() + end
                (k.move if do == "move" else k.rename)(path, new)
            return new, [self._folder(x, k) for x in ({parent, to} if do == "move" else {to})]

        with self.keyboard_lock:                      # the window closes only when the keyboard is ready
            new, folders = self._on_keyboard(step)
        gone = do != "folder" and self._not_sent(lambda x: (x + b"\\").startswith(path.lower() + b"\\"))
        return {"path": new.hex(), "folders": folders, "files": self._files() if gone else []}

    def _not_sent(self, gone) -> bool:
        """A file that SongToMIDI sent is not in its place any more: the user can send it again, also from the history. gone: a function that gets the
        path in small letters, and says if it is not there. -> it is of this song"""
        from ..usb import STYLES, TEXTS

        places = {"style": STYLES, "lyrics": TEXTS}

        def still(sent: dict) -> dict:
            return {k: x for k, x in sent.items() if not gone((places[k] + x["name"].encode()).lower())}

        with self.lock:
            for info in self.history.songs():
                sent = _sent(info)
                if len(still(sent)) < len(sent):
                    self.history.update(info["id"], sent=still(sent))
            before, self.sent = self.sent, still(self.sent)
            return len(self.sent) < len(before)

    def _copy_from_keyboard(self, path: bytes) -> dict:
        """A file of the keyboard goes into the folder for the files. -> {"name", "folder"}"""
        from ..audio import safe_file_name, unique_path
        from ..usb import BIGGEST, NO_SUCH, TOO_LARGE, Refused, UsbError

        def told(part: float):
            if self.close_ok:                         # the user closes the window: the keyboard gets its goodbye, and can play again
                raise UsbError("SongToMIDI closes.")
            self.copied = round(100 * part)

        def step(k):
            e = k.entry(path)
            if not e or e.folder:
                raise Refused(NO_SUCH)
            if e.size > BIGGEST:
                raise UsbError(TOO_LARGE)
            return e.title, k.read(path, e.size, told)

        folder = self.check_folder(self.output_dir())["folder"]
        try:
            with self.keyboard_lock:
                name, content = self._on_keyboard(step)
            with self.save_lock:
                target = unique_path(os.path.join(folder, safe_file_name(name)))
                write_whole(target, content)
        except OSError as e:
            log.warning("the copy of a file of the keyboard was not written: %s", e)
            raise ApiError("SongToMIDI could not write the file. Choose another folder, then try again.", code="folder") from e
        finally:
            self.copied = None
        self.from_keyboard = target
        return {"name": os.path.basename(target), "folder": folder}

    def keyboard_send(self, body: dict) -> dict:
        """Send the style of the result, or its lyrics with chords (body["kind"]), to the keyboard. It needs no file on this computer."""
        from ..lyrics import text
        from ..stylefile import file_name, style
        from ..usb import STYLES, TEXTS

        run, entry, result, song = self._shown(body)
        kind = "lyrics" if body.get("kind") == "lyrics" else "style"
        if not (result.lyrics if kind == "lyrics" else result.yamaha):
            raise ApiError("This song has no chords." if kind == "lyrics" else "This song has no keyboard style.", status=404)
        try:
            state, name = self._state(kind, result), file_name(song)
            if kind == "lyrics":
                folder, name, content = TEXTS, name.removesuffix(".sty") + ".txt", text(self.lyrics_sheet(), plain=True).encode("ascii")
            else:
                folder, content = STYLES, style(result.yamaha, result.choice)
        except (TypeError, ValueError, KeyError, AttributeError) as e:
            log.warning("the choice for the style is not usable: %s", e)
            raise ApiError("The keyboard style has no buttons. Add one, then send it again.") from e
        with self.keyboard_lock:                      # the window closes only when the file is complete
            name = self._on_keyboard(lambda k: k.send(folder, name, content))
            with self.lock:
                sent = {**(self.sent if self.run is run else {}), kind: {"name": name, "state": state}}
                if entry:
                    self.history.update(entry, sent=sent)
                if self.run is run:
                    self.sent = sent
        return {"files": self._files() if self.run is run else [], "name": name}

    # -- the lyrics with chords
    def lyrics_sheet(self, choice=None) -> dict:
        """The lyrics with chords (lyrics.sheet), in the key of the style. LRCLIB gets the title and the artist the first time that the user wants the
        lyrics of this song."""
        raw, run, entry, song = self._yamaha(), self.run, self.entry, self.song
        if isinstance(choice, dict) and choice:
            self.yamaha_choice_keep(choice)
        return self._sheet(raw, run, entry, song, self._yamaha_choice(self._style(raw)))

    def _sheet(self, raw, run, entry: str, song, choice: dict) -> dict:
        """The lyrics of this song and no other one: the window can show another song while LRCLIB is asked."""
        from ..lyrics import NONE, LyricsError, find, sheet

        found = self.lyrics if self.run is run else None
        if found is None:
            try:
                found = find(song.title, song.artist, float(raw["seconds"]))
            except LyricsError as e:
                if self.run is run:
                    self.no_lyrics = str(e) == NONE
                raise ApiError(str(e), status=404, code="lyrics") from e
            with self.lock:
                if self.run is run:
                    self.lyrics = found
                if entry:
                    self.history.update(entry, lyrics=found)
        return sheet(raw, choice, found)

    def _lyrics_text(self, *of) -> str:
        from ..lyrics import text

        return text(self._sheet(*of))

    def print_lyrics(self, choice) -> dict:
        self.lyrics_sheet(choice)
        return self._print_page("chords.html", "the chords")

    def _save(self, kinds: list[str], folder: str, run, entry: str, result, name: str) -> str:
        """-> the problem in words for the user ("": none)"""
        from ..audio import unique_path

        with self.lock:
            saved = dict(self.saved) if self.run is run else _saved(self.history.info(entry)) if entry and self._kept(entry) else {}
        no_lyrics = ""
        for kind in kinds:
            path = (saved.get(kind) or {}).get("path") or ""
            if os.path.dirname(path) != folder or (saved.get(kind) or {}).get("stamp") not in (None, _stamp(path)):
                path = ""                                          # another folder, or the user changed this file: a new one
            try:
                if not path or not os.path.exists(path) or kind in saving.CHANGE:
                    path = path or unique_path(os.path.join(folder, saving.file_name(kind, name)), folder=kind == "tracks")
                    saving.write(kind, path, result)
                saved[kind] = {"path": path, "state": self._state(kind, result), "stamp": _stamp(path)}
                if kind == "style":
                    saved[kind]["choice"] = result.choice
                log.info("saved %s", path)
            except OSError as e:
                log.warning("could not save %s: %s", path, e)
                if e.errno == errno.ENOSPC:
                    return f"SongToMIDI could not save “{os.path.basename(path)}”. The disk is full. Make space on it, then save again."
                return f"SongToMIDI could not save “{os.path.basename(path)}”. Choose another folder, then save again."
            except RuntimeError as e:                              # ffmpeg
                log.warning("could not make %s: %s", path, e)
                return f"SongToMIDI could not make “{os.path.basename(path)}”. Try again."
            except ApiError as e:                                  # nobody knows the lyrics: the other files are saved
                no_lyrics = str(e)
                continue
            except (TypeError, ValueError, KeyError, AttributeError) as e:
                log.warning("the choice for the style is not usable: %s", e)
                return "The keyboard style has no buttons. Add one, then save again."
            with self.lock:
                if entry:
                    self.history.update(entry, saved=saved)
                if self.run is run:                               # else the window shows another song now
                    self.saved, self.last_saved = saved, path
        return no_lyrics

    def score(self) -> dict:
        """The score sheet of the last finished run, with the parts chosen: for the print page."""
        data = self.run.read()[1] if self.run is not None else {}
        view, raw = data.get("score"), data.get("score_raw")
        if view is None or not self.want_score:
            raise ApiError("There is no score sheet yet.", status=404)
        if raw:
            from ..score import to_view

            return to_view(self._chosen(raw))
        return view

    # -- the last songs
    def _remember(self):
        """The finished conversion goes into the history (one time)."""
        with self.lock:
            run = self.run
            if run is None or self.remembered is run or self.song is None:
                return
            view = run.read()[0] or {}
            if not view.get("finished") or not (view.get("final") or {}).get("path"):
                return
            self.remembered = run
            self.entry = self.history.add(run, self.song, self.job)
            self._clear_journal()                     # it is finished, also when no window asked for the result

    def history_list(self) -> dict:
        from ..search import Song

        songs = []
        for info in self.history.songs():
            fields = {k: v for k, v in (info.get("song") or {}).items() if k in Song.__dataclass_fields__}
            files = [x["path"] for x in _saved(info).values()]
            songs.append({"id": info["id"], "made": info.get("made"), "unsaved": not files and not info.get("sent"),
                          "bytes": self.history.bytes(info["id"]),
                          "song": self.song_json("", Song(**fields)),
                          "there": any(os.path.exists(f) for f in files)})
        return {"songs": songs, "busy": self.running}

    def _entry(self, sid) -> dict:
        try:
            return self.history.info(sid)
        except KeyError as e:
            raise ApiError("This song is not in the history any more.", status=404) from e

    def history_open(self, sid) -> dict:
        """Show a song of the history: the result page, the style page and the score sheet work as after its conversion."""
        from ..search import Song
        from ..yamaha import renew

        with self.lock:
            if self.running:
                raise ApiError("Open this song when the conversion is done.", status=409, code="running")
            self._entry(sid)
            try:
                run, info = self.history.open(sid)
            except KeyError as e:
                raise ApiError("SongToMIDI cannot read this song. Convert it again.", status=500) from e
            data = run.read()[1]
            if data.get("yamaha_raw"):
                data["yamaha_raw"] = renew(data["yamaha_raw"])
            song = Song(**{k: v for k, v in info["song"].items() if k in Song.__dataclass_fields__})
            self._end_maker()
            self.run = self.remembered = run
            self.entry, self.song = sid, song
            if song.path and not os.path.isfile(song.path):               # a dropped file, or one that the user moved: the history has a copy
                song.path = self._result().recording() or song.path
            self.sid = self._keep_song(song)["id"]
            self.want_score, self.result_seen = self.prefs()["score"] == "on", True
            self.saved, self.last_saved, self.style = _saved(info), "", info.get("style")
            self.sent = _sent(info)
            self.lyrics, self.no_lyrics = info.get("lyrics"), False
            self.job = info.get("job") or {}
        return self.snapshot([])

    def history_files(self, sid) -> dict:
        """Show the saved files of a song in their folder."""
        self._show([x["path"] for x in _saved(self._entry(sid)).values()])
        return {"ok": True}

    def history_remove(self, sid) -> dict:
        self._entry(sid)
        if sid == self.entry:
            self._end_maker()                      # it writes into the folder of this song
        try:
            self.history.remove(sid, self.entry)
        except OSError as e:
            log.warning("could not remove a song from the history: %s", e)
            raise ApiError("SongToMIDI could not remove this song. Close other programs that use it, then try again.") from e
        return self.history_list()

    def history_bring_back(self, sid) -> dict:
        try:
            self.history.bring_back(sid)
        except (KeyError, OSError) as e:
            raise ApiError("This song cannot come back.", status=404) from e
        return self.history_list()

    # -- the keyboard style
    def _yamaha(self) -> dict:
        view, data = self.run.read() if self.run is not None else (None, {})
        raw = data.get("yamaha_raw")
        if not raw or not ((view or {}).get("final") or {}).get("yamaha"):
            raise ApiError("There are no sections yet.", status=404)
        return raw

    def _audio(self, raw: dict) -> tuple[dict, str]:
        """(what the conversion kept, its folder; "": it is not there)"""
        audio = self.run.read()[1].get("kept") or raw.get("audio") or {}                     # raw: versions before 0.21
        return audio, audio.get("folder") or (str(self.history.sound(self.entry)) if self.entry else "")

    def _sounds(self, raw: dict) -> dict[str, str]:
        """{instrument track: the path of its sound}"""
        audio, folder = self._audio(raw)
        paths = {k: os.path.join(folder, f) for k, f in (audio.get("files") or {}).items()} if folder else {}
        return {k: p for k, p in paths.items() if os.path.exists(p)}

    def yamaha(self) -> dict:
        from ..yamaha import groups, view

        raw = self._yamaha()
        style = self._style(raw)
        others = style.get("others")                                 # the sounds that the user chose for other keyboards
        lists = [style.get("chosen"), *(others.values() if isinstance(others, dict) else [])]
        kept = {x for chosen in lists if isinstance(chosen, dict) for x in chosen.values() if isinstance(x, str)}
        keyboard = self._model()
        names = {v["id"]: v["name"] for drums in (False, True) for _, rows in groups(keyboard, drums) for v in rows if v["id"] in kept}
        return {**view(raw, self._yamaha_choice(style)), "audio": sorted(self._sounds(raw)), "soundNames": names, "choice": style}

    def _kept(self, sid: str) -> bool:
        try:
            return bool(self.history.info(sid))
        except KeyError:
            return False

    def _style(self, raw: dict) -> dict:
        """The choices for the style of this song: the user's changes, or the ones of the file that the user saved. Else what a new song has."""
        from ..yamaha import newer

        return newer(raw, self.style) if self.style else self._first_style()

    def _first_style(self) -> dict:
        return (self.saved.get("style") or {}).get("choice") or {}

    def yamaha_choice_keep(self, choice) -> dict:
        """The user changed something on the style page: it is there again when the song is opened from the history."""
        from ..yamaha import PLAN, check

        if isinstance(choice, dict):
            kept = ("sections", "shift", "beat", "parts", "levels", "chosen", "keyboard", "others")
            self.style = {"plan": PLAN, **{k: choice[k] for k in kept if k in choice}}      # see yamaha.newer
            try:                                      # no change: the song has no style of its own (History._tidy)
                raw, first = self._yamaha(), self._yamaha_choice(self._first_style())
                if not choice.get("others") and check(raw, self._yamaha_choice(self.style)) == check(raw, first):
                    self.style = None
            except (ApiError, TypeError, ValueError, KeyError, AttributeError) as e:
                log.info("the choice for the style is not complete: %s", e)
            if self.entry:
                self.history.update(self.entry, style=self.style)
        return {"ok": True}

    def _model(self) -> str:
        """The keyboard whose sounds the style gets. "": the sounds that all models have."""
        keyboard = self.prefs()["keyboard"]
        return "" if keyboard == OTHER else keyboard

    def yamaha_app(self) -> dict:
        """Yamaha's page of MIDI Song to Style, in the web browser."""
        import webbrowser

        if not webbrowser.open(YAMAHA_APP):
            raise ApiError("SongToMIDI could not open the web browser.", "Search for “Yamaha MIDI Song to Style”.")
        return {"ok": True}

    def _yamaha_choice(self, choice) -> dict:
        return {**(choice if isinstance(choice, dict) else {}), "keyboard": self._model()}

    def yamaha_loud(self, body) -> dict:
        """How loud each part is in each section for this choice, and the endings that get slower."""
        from ..yamaha import levels

        try:
            return levels(self._yamaha(), self._yamaha_choice(body))
        except (TypeError, ValueError, KeyError, AttributeError) as e:
            raise ApiError("The request is not valid.") from e

    def yamaha_original(self, body) -> dict:
        """The song without the voice for the parts of the page, the most important one first ({"parts": [[start, end] in seconds]}): a process makes
        what is not there yet. When that needs a download or much time (no graphics card), it starts only when the user wants to hear it ("asked").
        -> {"ready": how many of the first parts are there, "of": all parts, "getting": 0 to 1 while the model downloads (else None), "waits":
        nothing runs, "failed": the model does not work on this computer, or the recording is gone; then all are ready: the page plays the separated
        instruments}."""
        from .. import minus
        from ..separate import model, needs_download
        from ..settings import models_folder
        from ..worker import ProcessRun

        raw, parts = self._yamaha(), self._parts(body.get("parts"))
        folder, recording = self._audio(raw)[1], self._result().recording()
        needs = [minus.pieces(a, b, raw["seconds"]) for a, b in parts]
        ready = lambda: next((k for k, x in enumerate(needs) if not all(minus.file_of(folder, i).exists() for i in x)), len(needs))
        out = {"of": len(needs), "getting": None, "waits": False, "failed": False}
        if ready() == len(needs):
            return {"ready": len(needs), **out}
        if not recording:
            return {"ready": len(needs), **out, "failed": True}
        with self.lock:
            self.maker = self.maker or minus.Maker(functools.partial(ProcessRun, settings_path=str(self.settings.path), log_path=self.log_path,
                                                                     estimates={}, label="minus one", target="songtomidi.minus:run"))
        if body.get("first"):                 # the page has opened: try again after a problem, for example no internet
            self.maker.failed.discard(folder)
        if not body.get("asked") and (needs_download(model("best"), models_folder()) or self._hardware().device == "cpu"):
            return {"ready": ready(), **out, "waits": True}
        now = self.maker.want(recording, folder, list(dict.fromkeys(i for x in needs for i in x)), lambda: self._hardware().device)
        return {"ready": len(needs) if now["failed"] else ready(), **out, **now}

    @staticmethod
    def _parts(parts) -> list[tuple[float, float]]:
        """Parts of the song as (start, end) in seconds. Bar 1 can start before the recording (the song starts with an upbeat and no silence)."""
        try:
            out = [(float(a), float(b)) for a, b in parts]
        except (TypeError, ValueError) as e:
            raise ApiError("The request is not valid.") from e
        if len(out) > 40 or not all(-30 < a < b and b - a <= 300 for a, b in out):
            raise ApiError("The request is not valid.")
        return out

    def yamaha_sound(self, stem: str, start: str, end: str, loop: bool = False, like: tuple[str, str] | None = None) -> bytes:
        """The recording of one instrument, or of the song without the voice (stem "song"), from start to end (seconds) as WAV. loop, like:
        minus.part"""
        from .. import minus
        from ..yamaha import sound

        raw = self._yamaha()
        sounds, folder = self._sounds(raw), self._audio(raw)[1]
        if not (sounds if stem == "song" else sounds.get(stem)):
            raise ApiError("The sound of this song is not available any more.", "Convert the song again to listen to its "
                           "sections.", status=404)
        (a, b), usual = self._parts([(start, end), like or (start, end)])
        if stem != "song":
            return sound(sounds[stem], a, b)
        there = all(minus.file_of(folder, i).exists() for x in ((a, b), usual) for i in minus.pieces(*x, raw["seconds"]))
        return minus.part(functools.partial(*(minus.joined, folder) if there else (minus.together, sounds)), a, b, loop, usual)

    def yamaha_sounds(self) -> dict:
        """Every sound of the keyboard in Settings."""
        from ..yamaha import all_sounds

        return all_sounds(self._model())

    def yamaha_example(self, track: str, kind: str) -> bytes:
        """The notes of a track with a kind of sound; kind "": as they are in the song."""
        from .. import library
        from ..yamaha import example

        raw = self._yamaha()
        t = next((t for t in raw["tracks"] if str(t["id"]) == track), None)
        if t is None or (kind and kind not in library.index()):
            raise ApiError("The request is not valid.")
        song = "" if kind else self._sounds(raw).get(t["stem"], "")
        if not kind and not song:
            raise ApiError("The sound of this song is not available any more.", "Convert the song again to listen to it.", status=404)
        return example(raw, t["id"], kind, song)

    def yamaha_piece(self, body) -> bytes:
        """One part of a section with the notes and the sound that the style file has (yamaha.piece)."""
        from ..yamaha import piece

        raw = self._yamaha()
        try:
            line, slow = body.get("line"), body.get("slow")
            return piece(raw, self._yamaha_choice(body), str(body.get("name")), str(body.get("part")), None if line is None else int(line),
                         None if slow is None else float(slow))
        except (TypeError, ValueError, KeyError, AttributeError, StopIteration) as e:
            raise ApiError("The request is not valid.") from e

    def _clear_results(self):
        """A result that did not go into the history."""
        from ..settings import cache_dir

        shutil.rmtree(cache_dir() / RESULTS, ignore_errors=True)

    def print_score(self) -> dict:
        """Opens the score sheet in the web browser, where it prints on every system (and saves as PDF)."""
        self.score()
        return self._print_page("print.html", "the score", "Open the MusicXML file in a music program and print it from "
                                "there.")

    def _print_page(self, page: str, what: str, hint: str = "") -> dict:
        import webbrowser

        # The web browser keeps the address in its history, so it gets its own key: it can read only the score sheet and the
        # chords, for 30 minutes.
        key = secrets.token_urlsafe(24)
        now = time.monotonic()
        with self.lock:
            self.print_tokens = {k: end for k, end in self.print_tokens.items() if end > now}
            self.print_tokens[key] = now + PRINT_TOKEN_S
        if not self.url or not webbrowser.open(self.url.split("/?")[0] + f"/{page}?t={key}"):
            raise ApiError(f"SongToMIDI could not open the web browser to print {what}.", hint)
        return {"ok": True}

    def _show(self, paths: list[str]):
        """Show the first of these files that is there in its folder."""
        from ..app import open_folder

        path = next((p for p in paths if os.path.exists(p)), "")
        if not path:
            raise ApiError("The file is not in its folder any more. Save it again.")
        open_folder(path)

    def open_folder(self, body: dict) -> dict:
        """body["kind"]: the kind of file to show ("keyboard": the last copy from the keyboard); else the last one that the user saved."""
        own = self.from_keyboard if body.get("kind") == "keyboard" else (self.saved.get(str(body.get("kind") or "")) or {}).get("path")
        self._show([own] if own else [self.last_saved, *(x["path"] for x in self.saved.values())])
        return {"ok": True}

    def open_log(self) -> dict:
        _open_path(self.log_path)
        return {"ok": True}

    def save_prefs(self, body: dict) -> dict:
        with self.lock:                                       # two changes at the same moment: both stay
            p = self._stored_prefs()
            for k, allowed in PREF_VALUES.items():
                if body.get(k) in allowed:
                    p[k] = body[k]
            if isinstance(body.get("scoreHide"), list):
                p["scoreHide"] = _stems(body["scoreHide"])        # the parts left out of the score sheet
            if isinstance(body.get("keyboard"), str):
                p["keyboard"] = _keyboard(body["keyboard"])
            if isinstance(body.get("save"), list):
                p["save"] = _kinds(body)
            if isinstance(body.get("signaturePlays"), int):
                p["signaturePlays"] = max(0, min(10_000, body["signaturePlays"]))
            self.settings.set("window", p)
        if self.paint_window:
            self.paint_window(p["theme"])                # the title bar follows Settings, Colours
        if body.get("split") in ("on", "off") and self.running:
            self.run.tell("split", body["split"] == "on")       # the steps that did not start yet follow it (COMP-28)
        if body.get("score") in ("on", "off"):
            self.want_score = body["score"] == "on"                 # applies at once (COMP-28), also to the last result
        if isinstance(body.get("folder"), str) and body["folder"].strip():
            # The next start and the terminal version use this folder too.
            try:
                self.settings.last_output_dir = self.check_folder(body["folder"])["folder"]
            except ApiError as e:
                log.info("did not keep the chosen folder: %s", e)
        self._save_settings()
        return {"save": _kinds(p)}

    def _save_settings(self):
        try:
            self.settings.save()
        except OSError as e:
            log.info("could not save the settings: %s", e)

    # -- updates
    def check_update(self, force: bool) -> dict:
        return self.updater.check(force=force)

    def install_update(self) -> dict:
        from ..settings import cache_dir

        if self.running:
            raise ApiError("Wait until the MIDI file is made, then install the update.", status=409)
        try:
            return self.updater.install(cache_dir(), os.getpid(), self.quit)
        except RuntimeError as e:
            raise ApiError(str(e), "Download the new version from GitHub (see the README).") from e

    def repair(self, gpu: bool = False) -> dict:
        """Start the installer of this copy in repair mode; SongToMIDI closes and opens again when it is done. With gpu,
        the installer also tries again to set up the graphics card."""
        from ..settings import cache_dir

        if self.running:
            raise ApiError("Wait until the MIDI file is made, then repair SongToMIDI.", status=409)
        try:
            return self.updater.repair(cache_dir(), os.getpid(), self.quit, gpu=gpu)
        except RuntimeError as e:
            raise ApiError(str(e), "Start the SongToMIDI installer again: it repairs the installation.") from e

    def ping(self, page: str = "") -> dict:
        """An open page says that it is open, and learns which keyboard is on the USB cable. current is False when a newer window of SongToMIDI
        opened."""
        return {"ok": True, "current": not page or not self.page or page == self.page, "keyboard": self._plugged()}

    def _refresh_downloader_later(self):
        if not self.downloader_refreshed:
            from ..update import refresh_downloader

            threading.Thread(target=refresh_downloader, args=(self.settings,), daemon=True).start()

    def _refresh_downloader_now(self) -> bool:
        """After a failed download: get the newest yt-dlp (once per session). True when it started."""
        from ..system import installed_copy
        from ..update import refresh_downloader

        if self.downloader_refreshed or not installed_copy():
            return False
        self.downloader_refreshed = True
        threading.Thread(target=refresh_downloader, args=(self.settings, True), daemon=True).start()
        return True

    # -- the window
    def focus(self) -> dict:
        """A second start of SongToMIDI: bring this window to the front (or open it again)."""
        if self.raise_window is not None:
            try:
                self.raise_window()
                return {"ok": True}
            except Exception as e:  # noqa: BLE001
                log.info("could not bring the window to the front: %s", e)
        # A browser window cannot be brought to the front from here, and it can be behind other windows: open the page
        # again. The older page sees that it is not the newest one any more and closes its view.
        if self.url:
            _browser_window(self.url)
        return {"ok": True}

    def quit(self) -> dict:
        """Close SongToMIDI (the user agreed to stop the conversion, or an update starts)."""
        self.close_ok = True
        self.end_run()
        with self.keyboard_lock, self.save_lock:                  # a file that is saved or sent now is complete before the window goes
            self.quit_requested = True
        if self.close_window is not None:
            threading.Thread(target=self.close_window, daemon=True).start()
        return {"ok": True}

    def end_previews(self):
        self._remember()                      # the window closed at the moment when the conversion was finished
        self._clear_results()
        self.history.purge()
        if self.previewer is not None:
            self.previewer.clear()

    # -- listening to a result before the choice
    def _get_previewer(self):
        with self.lock:
            if self.previewer is None:
                from ..preview import Previewer
                from ..settings import cache_dir

                self.previewer = Previewer(cache_dir() / "preview")
            return self.previewer

    def preview(self, sid: str, warm: bool = False) -> dict:
        """Find the audio stream of a search result (2 to 5 s): the window then plays /api/preview-audio?id=... warm: only start this work. The answer
        comes at once, because the web view has 6 connections for all requests."""
        if warm:
            def start():
                with contextlib.suppress(ApiError):               # the click on Listen tells the user
                    self.preview(sid)

            threading.Thread(target=start, daemon=True, name="preview").start()
            return {"id": ""}
        from ..search import is_network_error

        song = self._song(sid)
        if song.path or not song.url:
            raise ApiError("This song is a file on this computer.", status=400)
        try:
            return {"id": self._get_previewer().prepare(song.url)}
        except Exception as e:
            log.warning("no preview for %s: %s", song.url, e)
            from ..download import problem

            if is_network_error(e):
                raise ApiError("SongToMIDI cannot reach the internet.", "Check the internet connection, then try "
                               "again.", status=502) from e
            kind = problem(e)
            hint = {"age": "YouTube shows this video only to users who are signed in.",
                    "region": "YouTube does not show this video in your country.",
                    "gone": "This video is no longer on YouTube.",
                    "blocked": "YouTube refused the request. Try again in a few minutes."}.get(
                        kind, "Try again, or select the song to convert it.")
            raise ApiError("SongToMIDI cannot play this song.", hint, status=502) from e

    def end_run(self):
        self._end_maker()
        run = self.run
        if run is not None and run.alive:
            log.info("SongToMIDI closes: the conversion ends")
            run.end()
            self._clear_journal()


def _open_path(path: str):
    try:
        if sys.platform == "win32":
            os.startfile(path)
        elif sys.platform == "darwin":
            subprocess.run(["open", path], check=False)
        else:
            subprocess.run(["xdg-open", path], check=False)
    except Exception as e:  # noqa: BLE001
        log.info("could not open %s: %s", path, e)


# ---- HTTP --------------------------------------------------------------------------------------------------------

def _inline_script_hash(html: str) -> str:
    m = re.search(r"<script>(.*?)</script>", html, re.S)
    return "'sha256-" + base64.b64encode(hashlib.sha256(m.group(1).encode()).digest()).decode() + "'" if m else ""


GONE = (BrokenPipeError, ConnectionResetError, ConnectionAbortedError)      # the page closed the connection

PROBLEM_PAGE = (b"<!doctype html><meta charset=utf-8><title>SongToMIDI</title><body style=\"font: 18px/1.5 system-ui; "
                b"margin: 48px\"><p>SongToMIDI could not show this page.</p><p>Close this window and start SongToMIDI "
                b"again.</p>")


def _finite(obj):
    """obj with every NaN or infinity replaced by None (JSON has no such numbers)."""
    if isinstance(obj, float):
        return obj if obj == obj and obj not in (float("inf"), float("-inf")) else None
    if isinstance(obj, dict):
        return {k: _finite(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_finite(v) for v in obj]
    return obj


def make_server(backend: Backend, port: int = 0) -> ThreadingHTTPServer:
    token = secrets.token_urlsafe(24)
    page = (STATIC / "index.html").read_text(encoding="utf-8")
    thumbs = " ".join(f"https://{h} https://*.{h}" for h in THUMB_HOSTS)
    csp = (f"default-src 'self'; img-src 'self' data: {thumbs}; style-src 'self'; font-src 'self'; "
           "connect-src 'self'; media-src 'self'; object-src 'none'; "
           f"script-src 'self' {_inline_script_hash(page)}; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")

    class Handler(BaseHTTPRequestHandler):
        server_version = "SongToMIDI"
        protocol_version = "HTTP/1.1"
        disable_nagle_algorithm = True       # an answer is two writes: without this, the second one can wait 40 ms

        def log_message(self, fmt, *args):   # keep requests out of the log file
            pass

        def _send(self, status: int, body: bytes, ctype: str, extra: dict | None = None):
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            if self.close_connection:
                self.send_header("Connection", "close")
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def _json(self, status: int, obj):
            try:
                body = json.dumps(obj, ensure_ascii=False, allow_nan=False)
            except ValueError:              # NaN or infinity in a number: the window gets null for it
                body = json.dumps(_finite(obj), ensure_ascii=False, allow_nan=False)
            self._send(status, body.encode("utf-8", "replace"), "application/json; charset=utf-8")

        def _host_ok(self) -> bool:
            port = self.server.server_address[1]
            return self.headers.get("Host", "") in (f"127.0.0.1:{port}", f"localhost:{port}")

        def _authorised(self, query: dict, path: str, method: str) -> bool:
            given = (self.headers.get("X-SongToMIDI") or (query.get("t") or [""])[0]).encode("utf-8", "replace")
            if secrets.compare_digest(given, token.encode("ascii")):
                return True
            if path in ("/api/score", "/api/lyrics-sheet") and method == "GET":      # the print pages in the web browser
                now = time.monotonic()
                with backend.lock:
                    keys = [k for k, end in backend.print_tokens.items() if end > now]
                return any(secrets.compare_digest(given, k.encode("ascii")) for k in keys)
            return False

        def _length(self) -> int:
            raw = (self.headers.get("Content-Length") or "0").strip()
            if not raw.isdigit():
                raise ApiError("The request is not valid.")
            return int(raw)

        def _body(self) -> dict:
            n = self._length()
            if n > 1 << 20:
                raise ApiError("The request is too large.")
            raw = self.rfile.read(n) if n else b""
            try:
                body = json.loads(raw or b"{}")
            except ValueError as e:
                raise ApiError("The request is not valid JSON.") from e
            if not isinstance(body, dict):
                raise ApiError("The request is not valid.")
            return body

        def do_HEAD(self):
            self.do_GET()

        def do_GET(self):
            self._handle("GET")

        def do_POST(self):
            self._handle("POST")

        def _handle(self, method: str):
            try:
                self._answer(method)
            except GONE:
                self.close_connection = True          # the page does not wait for this answer any more

        def _answer(self, method: str):
            url = urlparse(self.path)
            query = parse_qs(url.query)
            if not self._host_ok():
                self._send(403, b"", "text/plain")
            elif url.path.startswith("/api/"):
                if self._authorised(query, url.path, method):
                    self._answer_api(method, url.path, query)
                else:
                    self.close_connection = True
                    self._json(403, {"message": "Not allowed."})
            elif method != "GET":
                self._send(405, b"", "text/plain")
            else:
                try:
                    self._static(url.path)
                except GONE:
                    raise
                except Exception:
                    log.exception("could not serve %s", url.path)
                    self._send(500, PROBLEM_PAGE, "text/html; charset=utf-8")

        def _answer_api(self, method: str, path: str, query: dict):
            backend.last_seen = time.monotonic()
            if path == "/api/preview-audio" and method == "GET":
                self._preview_audio((query.get("id") or [""])[0])
                return
            try:
                status, answer = 200, self._api(method, path[5:], query)
            except ApiError as e:
                status, answer = e.status, {"message": str(e), "hint": e.hint, "code": e.code}
            except Exception:
                log.exception("API %s failed", path)
                status, answer = 500, {"message": "SongToMIDI had an internal problem.",
                                       "hint": "Try again. If the problem stays, the log file has the details."}
            if status != 200 and method == "POST":
                self.close_connection = True      # the request body may be unread: do not read it as a request
            if isinstance(answer, bytes):
                self._send(status, answer, "audio/wav")
            else:
                self._json(status, answer)

        def _api(self, method: str, name: str, query: dict):
            """The answer: a dict (JSON), or the bytes of a WAV file."""
            q = lambda k: (query.get(k) or [""])[0]
            if method == "GET":
                if name == "hello":
                    return backend.hello(q("page"))
                if name == "search":
                    return backend.search(q("q"), wide=q("wide") == "1", quick=q("quick") == "1")
                if name == "options":
                    return backend.options(q("song"))
                if name == "preview":
                    return backend.preview(q("song"), q("warm") == "1")
                if name == "score":
                    return backend.score()
                if name == "yamaha":
                    return backend.yamaha()
                if name == "yamaha-sounds":
                    return backend.yamaha_sounds()
                if name == "yamaha-sound":
                    like = (q("likeFrom"), q("likeTo")) if q("likeTo") else None
                    return backend.yamaha_sound(q("stem"), q("from"), q("to"), q("loop") == "1", like)
                if name == "yamaha-example":
                    return backend.yamaha_example(q("track"), q("kind"))
                if name == "history":
                    return backend.history_list()
                if name == "keyboard-files":
                    return backend.keyboard_files(q("folder"), bool(q("calm")))
                if name == "lyrics-sheet":
                    return backend.lyrics_sheet()
                if name == "update":
                    return backend.updater.info()
            elif name == "upload":
                return backend.upload(unquote(self.headers.get("X-File-Name") or ""), self.rfile.read, self._length())
            elif name == "bye":
                if q("page") == backend.page:        # not an older page that closes after a new one opened
                    backend.bye_at = time.monotonic()
                return {"ok": True}
            else:
                body = self._body()
                actions = {"resolve": lambda: backend.resolve(body.get("text", "")),
                           "pick-file": backend.pick_file,
                           "pick-folder": lambda: backend.pick_folder(body.get("current") or ""),
                           "check-folder": lambda: backend.check_folder(body.get("folder") or ""),
                           "start": lambda: backend.start(body), "stop": backend.stop, "run": lambda: backend.snapshot(body.get("have")),
                           "open-folder": lambda: backend.open_folder(body), "open-log": backend.open_log,
                           "print-score": backend.print_score,
                           "save": lambda: backend.save(body),
                           "keyboard-send": lambda: backend.keyboard_send(body),
                           "keyboard-do": lambda: backend.keyboard_do(body),
                           "yamaha-piece": lambda: backend.yamaha_piece(body),
                           "yamaha-original": lambda: backend.yamaha_original(body),
                           "yamaha-app": backend.yamaha_app,
                           "yamaha-choice": lambda: backend.yamaha_choice_keep(body),
                           "history-open": lambda: backend.history_open(body.get("id")),
                           "history-files": lambda: backend.history_files(body.get("id")),
                           "history-remove": lambda: backend.history_remove(body.get("id")),
                           "history-bring-back": lambda: backend.history_bring_back(body.get("id")),
                           "yamaha-loud": lambda: backend.yamaha_loud(body),
                           "lyrics": lambda: backend.lyrics_sheet(body),
                           "print-lyrics": lambda: backend.print_lyrics(body),
                           "prefs": lambda: backend.save_prefs(body),
                           "ping": lambda: backend.ping(str(body.get("page") or "")),
                           "focus": backend.focus, "quit": backend.quit,
                           "update-check": lambda: backend.check_update(body.get("force") is True),
                           "update-install": backend.install_update,
                           "repair": lambda: backend.repair(body.get("gpu") is True),
                           "hardware-check": backend.check_hardware_again}
                if name in actions:
                    return actions[name]()
            raise ApiError("Unknown request.", status=404)

        def _preview_audio(self, pid: str):
            """The sound of a search result, passed on part by part as the window's audio player asks for it."""
            if backend.previewer is None:
                return self._send(404, b"", "text/plain")
            try:
                status, headers, chunks, close = backend.previewer.open(pid, self.headers.get("Range") or "")
            except Exception as e:  # noqa: BLE001
                from ..preview import PreviewError

                log.info("preview stream: %s", e)
                return self._send(404 if isinstance(e, PreviewError) else 502, b"", "text/plain")
            try:
                self.send_response(status)
                for k, v in headers.items():
                    self.send_header(k, v)
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                if "Content-Length" not in headers:
                    self.send_header("Connection", "close")
                    self.close_connection = True
                self.end_headers()
                if self.command != "HEAD":
                    for b in chunks:
                        self.wfile.write(b)
            except GONE:
                self.close_connection = True          # the player stopped or jumped to another place
            except Exception as e:  # noqa: BLE001
                log.info("preview stream ended: %s", e)
                self.close_connection = True
            finally:
                close()

        def _static(self, path: str):
            if path in ("/", "/index.html"):
                p = backend.prefs()
                html = page.replace('<html lang="en" data-theme="system" data-text="standard" data-motion="system">',
                                    f'<html lang="en" data-served data-theme="{p["theme"]}" data-text="{p["text"]}" '
                                    f'data-motion="{p["motion"]}">')
                self._send(200, html.encode("utf-8"), "text/html; charset=utf-8", {"Content-Security-Policy": csp})
                return
            target = (STATIC / unquote(path).lstrip("/")).resolve()
            if not target.is_relative_to(STATIC) or not target.is_file():
                self._send(404, b"Not found", "text/plain")
                return
            ctype = {".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml", ".woff2": "font/woff2",
                     ".txt": "text/plain"}.get(target.suffix) or mimetypes.guess_type(target.name)[0] or "application/octet-stream"
            if ctype.startswith("text/"):
                ctype += "; charset=utf-8"
            self._send(200, target.read_bytes(), ctype,
                       {"Content-Security-Policy": csp} if target.suffix == ".html" else None)

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.daemon_threads = True
    server.token = token
    return server


# ---- the window --------------------------------------------------------------------------------------------------

def _browser_window(url: str, saved: dict | None = None) -> bool:
    """Open the page in a browser window with no tabs or address bar (Edge or Chrome app mode), else any browser."""
    from ..settings import cache_dir
    from .place import browser_arguments

    candidates = []
    if sys.platform == "win32":
        for base in (os.environ.get("PROGRAMFILES(X86)"), os.environ.get("PROGRAMFILES"), os.environ.get("LOCALAPPDATA")):
            if base:
                candidates += [Path(base) / "Microsoft/Edge/Application/msedge.exe",
                               Path(base) / "Google/Chrome/Application/chrome.exe"]
    elif sys.platform == "darwin":
        candidates += [Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
                       Path("/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge")]
    else:
        candidates += [Path(p) for p in (shutil.which(n) for n in ("google-chrome", "chromium", "chromium-browser",
                                                                    "microsoft-edge")) if p]
    for exe in candidates:
        if exe.is_file():
            try:
                subprocess.Popen([str(exe), f"--app={url}", *browser_arguments(saved),
                                  f"--user-data-dir={cache_dir() / 'window-profile'}", "--no-first-run"])
                return True
            except OSError:
                continue
    import webbrowser

    return webbrowser.open(url)


def read_marker(cache: Path) -> dict:
    try:
        info = json.loads((cache / "window.json").read_text(encoding="utf-8"))
        return info if isinstance(info, dict) else {}
    except Exception:  # noqa: BLE001
        return {}


def write_marker(cache: Path, info: dict):
    """window.json: how a second start finds this window (pid at once; the address when the server runs). It holds the
    window's key: only this user can read it."""
    try:
        write_whole(cache / "window.json", json.dumps(info), private=True)
    except OSError as e:
        log.info("could not write window.json: %s", e)


def clear_marker(cache: Path):
    """This copy of SongToMIDI closes."""
    if _pid(read_marker(cache)) == os.getpid():
        with contextlib.suppress(OSError):
            (cache / "window.json").unlink()


def _pid(info: dict) -> int:
    """The process of a marker; 0: not known."""
    pid = info.get("pid")
    return pid if isinstance(pid, int) else 0


def _call_open_window(info: dict, name: str) -> bool:
    """POST /api/<name> to a SongToMIDI window that is open already. True when it answered."""
    import urllib.request

    try:
        url, token = info["url"], info["token"]
        req = urllib.request.Request(url.split("/?")[0] + "/api/" + name, data=b"{}", method="POST",
                                     headers={"X-SongToMIDI": token, "Content-Type": "application/json"})
        # Not through a proxy: on company networks the proxy cannot reach this computer
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=3) as r:
            return r.status == 200
    except Exception:  # noqa: BLE001
        return False


def _is_songtomidi(pid: int) -> bool:
    """True when the process pid is a Python that runs SongToMIDI (Windows reuses process ids: the pid in an old
    window.json can belong to another program now)."""
    try:
        if sys.platform == "win32":
            # The full command line (the image name "python" alone can be another Python program of the user)
            out = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                                  "(Get-CimInstance Win32_Process -Filter \"ProcessId=$([int]$env:STM_PID)\")"
                                  ".CommandLine"], capture_output=True, text=True, timeout=30,
                                 env=dict(os.environ, STM_PID=str(int(pid))),
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout or ""
            low = out.lower()
            return "python" in low and ("start.pyw" in low or "songtomidi" in low)
        if Path(f"/proc/{pid}/cmdline").exists():
            text = Path(f"/proc/{pid}/cmdline").read_bytes().replace(b"\0", b" ").decode("utf-8", "replace")
        else:
            text = subprocess.run(["ps", "-p", str(pid), "-o", "command="], capture_output=True, text=True,
                                  timeout=15).stdout or ""
        return "python" in text.lower() and ("start.pyw" in text or "songtomidi" in text.lower())
    except Exception as e:  # noqa: BLE001
        log.info("could not check process %s: %s", pid, e)
        return False


def _tell(message: str):
    """A message box, for a problem before the window is open (pythonw has no console to print to)."""
    try:
        import tkinter
        from tkinter import messagebox

        root = tkinter.Tk()
        root.withdraw()
        messagebox.showerror("SongToMIDI", message)
        root.destroy()
    except Exception:  # noqa: BLE001
        print(message, file=sys.stderr)


def _ask(message: str) -> bool:
    """A Yes / No question before the window is open. No answer possible (no Tk): No."""
    try:
        import tkinter
        from tkinter import messagebox

        root = tkinter.Tk()
        root.withdraw()
        answer = messagebox.askyesno("SongToMIDI", message, icon="warning")
        root.destroy()
        return bool(answer)
    except Exception:  # noqa: BLE001
        print(message, file=sys.stderr)
        return False


def start():
    """Open the window; the program ends with it. A search or a "Listen" that still runs must not keep the process: a normal
    exit waits for their threads, up to a minute."""
    code = main()
    logging.shutdown()
    os._exit(code)


def main() -> int:
    from ..worker import needs_output

    needs_output()
    log_path = ""
    try:
        from ..cli import _setup_logging
        from ..settings import cache_dir
        from ..system import InstanceLock

        cache = cache_dir()
        installing = InstanceLock(cache / "install.lock")
        if not installing.wait(10):
            _tell("SongToMIDI is being installed or updated now.\n\nIt starts by itself when the installer is finished.")
            return 0
        installing.release()
        # The lock first: a second start must not start a new log file, because the open window still writes to it.
        lock = InstanceLock(cache / "instance.lock")
        first = lock.acquire()
        log_path = _setup_logging(append=not first)
        return _main(log_path, lock, first)
    except Exception as e:
        log.exception("the window could not start")
        _tell("SongToMIDI could not start.\n\n"
              f"{type(e).__name__}: {str(e)[:300]}\n\n"
              "Start the SongToMIDI installer again: it repairs the installation. If that does not help, the details "
              "are in this file:\n" + (log_path or "(no log file)"))
        return 1


def _second_start(lock, cache: Path) -> int | None:
    """SongToMIDI was started while it is open. Show the open window and return an exit code; or, when the other copy
    closed in the meantime or was ended because it did not answer, return None with the lock held."""
    from ..system import end_process, pid_alive

    start = time.monotonic()
    while True:
        info = read_marker(cache)
        if info.get("url") and _call_open_window(info, "focus"):
            log.info("SongToMIDI is open already; showed its window")
            return 0
        if lock.acquire():
            return None
        if info.get("terminal") and pid_alive(_pid(info)):
            _tell("SongToMIDI runs in a terminal window.\n\nWait until it is finished, or close that window. Then start "
                  "SongToMIDI again.")
            return 0
        # The other copy can still be starting (a slow computer after a restart): wait longer while it says so
        starting = bool(info.get("starting")) and pid_alive(_pid(info)) and time.time() - float(info.get("since") or 0) < 180
        if time.monotonic() - start > (120 if starting else 20):
            break
        time.sleep(0.5)
    info = read_marker(cache)
    if not _ask("SongToMIDI is open already, but it does not answer.\n\n"
                "Close it and start SongToMIDI again? A conversion that it is making stops."):
        return 0
    pid = _pid(info)
    if pid and pid != os.getpid() and _is_songtomidi(pid):
        log.info("ending the copy of SongToMIDI that does not answer (process %s)", pid)
        end_process(pid)
    if lock.wait(15):
        return None
    _tell("SongToMIDI could not close the other copy.\n\nRestart the computer, then start SongToMIDI again.")
    return 1


def _main(log_path: str, lock, first: bool) -> int:
    from ..cli import _clear_old_work, _quiet_libraries, _system_certificates
    from ..settings import cache_dir

    _quiet_libraries()
    _system_certificates()
    cache = cache_dir()
    if not first:
        code = _second_start(lock, cache)
        if code is not None:
            return code
    try:
        # This copy has the lock now: say so at once, so a second start waits for it instead of asking to end it
        write_marker(cache, {"pid": os.getpid(), "starting": True, "since": time.time()})
        # Work folders that a crash left behind: in the background (after a crash this can be gigabytes)
        threading.Thread(target=_clear_old_work, daemon=True, name="clean-up").start()

        backend = Backend(log_path, journal=cache / "run.json", defer_hardware=True)
        backend.read_journal()
        backend.read_update_result(cache / "update-result.json")
        from ..usb import Watcher

        backend.usb = Watcher()
        backend.usb.start()
        server = make_server(backend)
        threading.Thread(target=server.serve_forever, daemon=True, name="window server").start()
        url = f"http://127.0.0.1:{server.server_address[1]}/?t={server.token}"
        backend.url = url
        log.info("window server on port %s", server.server_address[1])
        write_marker(cache, {"url": url, "token": server.token, "pid": os.getpid()})
        # The hardware check loads PyTorch in another process: after the page shows (or after a few seconds)
        later = threading.Timer(6, backend.start_hardware_check)
        later.daemon = True
        later.start()
        threading.Thread(target=_background_checks, args=(backend,), daemon=True, name="background checks").start()
        try:
            return _show(backend, url)
        finally:
            backend.end_run()
            backend.end_previews()
            clear_marker(cache)
            server.shutdown()
    finally:
        lock.release()


def _background_checks(backend: Backend):
    """Once the window is open: look for a new version (once a day), and keep the YouTube downloader new."""
    from ..update import refresh_downloader

    time.sleep(8)
    try:
        backend.updater.check()
    except Exception:
        log.exception("update check failed")
    time.sleep(60)
    if not backend.running:
        refresh_downloader(backend.settings)


def _webview2_present() -> bool:
    """Windows: the Edge WebView2 runtime that pywebview needs. Without it pywebview falls back to Internet Explorer,
    which cannot show this page; then the window opens in Edge instead."""
    if sys.platform != "win32":
        return True
    import winreg

    guid = "{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
    for root, path in ((winreg.HKEY_LOCAL_MACHINE, rf"SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{guid}"),
                       (winreg.HKEY_LOCAL_MACHINE, rf"SOFTWARE\Microsoft\EdgeUpdate\Clients\{guid}"),
                       (winreg.HKEY_CURRENT_USER, rf"Software\Microsoft\EdgeUpdate\Clients\{guid}")):
        try:
            with winreg.OpenKey(root, path) as key:
                pv, _ = winreg.QueryValueEx(key, "pv")
                if pv and pv != "0.0.0.0":
                    return True
        except OSError:
            continue
    return False


def _splash(theme: str) -> str:
    """The page that shows before the window can load its files, in the colours of the window."""
    from .place import PAGE, TEXT

    def colours(dark: bool) -> str:
        return f"body {{ background: {PAGE[dark]}; color: {TEXT[dark]}; }}"
    style = colours(theme == "dark")
    if theme == "system":
        style += f" @media (prefers-color-scheme: dark) {{ {colours(True)} }}"
    return ('<!doctype html><html><head><meta charset="utf-8"><title>SongToMIDI</title><style>'
            'body { margin: 0; height: 100vh; display: grid; place-items: center; '
            'font: 500 22px/1.4 "Atkinson Hyperlegible Next", "Segoe UI", system-ui, sans-serif; } p { margin: 0; } '
            + style + "</style></head><body><p>Starting SongToMIDI…</p></body></html>")


SAVE_WAIT_S = 60          # a file is saved, or the keyboard is busy: the window closes when this is done, or after this time
NO_ANSWER_S = 2           # a page that does not answer the close button for this time: the next click closes the window
WATCHDOG_SECONDS = 30     # no page in the native window after this time: the window opens in a browser instead


def _screen(webview) -> tuple[int, int] | None:
    """The size of the screen, on macOS and Linux. On Windows gui/place.py measures it when the window exists."""
    if sys.platform == "win32":
        return None
    try:
        return int(webview.screens[0].width), int(webview.screens[0].height)
    except Exception:  # noqa: BLE001
        return None


def _window_icon(webview) -> dict:
    """Windows: the icon of SongToMIDI for the title bar and the taskbar, in place of the icon of Python."""
    if sys.platform == "win32" and "icon" in inspect.signature(webview.start).parameters:
        return {"icon": str(STATIC / "icon.ico")}
    return {}


def _show(backend: Backend, url: str) -> int:
    from . import place

    try:
        import webview
    except Exception:  # not installed, or its parts do not load on this computer
        log.info("no pywebview: the window opens in a browser", exc_info=True)
        webview = None
    fallback = {"browser": False}
    if webview is not None and os.environ.get("SONGTOMIDI_BROWSER") != "1" and _webview2_present():
        try:
            dialogs = WebviewDialogs(webview)
            backend.dialogs = dialogs
            backend.native = True
            theme, saved = backend.prefs()["theme"], backend.settings.data.get("window_size")
            size = place.start_size(_screen(webview), saved)
            # A small start page shows at once; the window loads SongToMIDI when the window is on the screen.
            window = webview.create_window("SongToMIDI", html=_splash(theme), width=size["width"], height=size["height"],
                                           min_size=(size["min_width"], size["min_height"]),
                                           background_color=place.background(theme), text_select=True)
            dialogs.window = window

            def before_show():
                place.place(window, saved)
                place.paint_title_bar(window, theme)

            if getattr(window.events, "before_show", None) is not None:
                window.events.before_show += before_show
            backend.paint_window = lambda theme: place.paint_title_bar(window, theme)
            backend.name_window = window.set_title
            asked = {"at": 0.0, "answer": True, "save": 0.0}

            def on_closing():
                # A file is saved now: the window closes when it is complete. A conversion runs: ask in the page first (the page
                # calls /api/quit when the user agrees). Only a page that does not answer lets a later click close the window.
                if backend.writes and not backend.running:
                    asked["save"] = asked["save"] or time.monotonic()
                    if time.monotonic() - asked["save"] < SAVE_WAIT_S:             # a second click must not cut the file or the keyboard off
                        if not backend.close_ok:
                            threading.Thread(target=backend.quit, daemon=True).start()
                        return False
                if backend.running and not backend.close_ok:
                    now = time.monotonic()
                    if not asked["answer"]:
                        if now - asked["at"] < NO_ANSWER_S:
                            return False
                        log.info("closed during a conversion: the page does not answer")
                        backend.close_ok = True
                        threading.Thread(target=backend.end_run, daemon=True).start()
                        keep_size()
                        return None
                    asked.update(at=now, answer=False)

                    def ask():
                        try:
                            answer = window.evaluate_js(
                                "window.SongToMIDIAskClose ? (window.SongToMIDIAskClose(), true) : false")
                        except Exception:
                            log.exception("could not ask about closing")
                            answer = False
                        asked["answer"] = True
                        if not answer:                    # no page to ask in: close
                            backend.quit()
                    threading.Thread(target=ask, daemon=True).start()
                    return False
                keep_size()
                return None

            def keep_size():
                now = place.current(window)
                if now:
                    backend.settings.set("window_size", now)
                    try:
                        backend.settings.save()
                    except OSError as e:
                        log.info("could not save the size of the window: %s", e)

            def bring_to_front():
                if backend.minimized:                     # restore() would also make a maximized window smaller
                    window.restore()
                window.show()
                window.on_top = True
                window.on_top = False

            def set_minimized(value: bool):
                def handler(*_args):
                    backend.minimized = value
                return handler

            def load_page():
                try:
                    shown = getattr(window.events, "shown", None)
                    if shown is not None:
                        shown.wait(15)
                    place.keep_on_screen(window)
                    window.load_url(url)
                except Exception:
                    log.exception("could not load the page into the window")
                # The watchdog: the page asks /api/hello as soon as it runs. No question: the window is blank (a
                # broken WebView2, for example). Then SongToMIDI opens in a browser window instead.
                end = time.monotonic() + WATCHDOG_SECONDS
                while time.monotonic() < end and not backend.hellos and not backend.quit_requested:
                    time.sleep(0.5)
                if not backend.hellos and not backend.quit_requested:
                    log.warning("the native window shows no page after %s s: using a browser window", WATCHDOG_SECONDS)
                    fallback["browser"] = True
                    try:
                        window.destroy()
                    except Exception:
                        log.exception("could not close the blank window")

            window.events.closing += on_closing
            for name, value in (("minimized", True), ("restored", False), ("maximized", False)):
                event = getattr(window.events, name, None)
                if event is not None:
                    event += set_minimized(value)
            backend.close_window = window.destroy
            backend.raise_window = bring_to_front
            webview.start(load_page, **_window_icon(webview))
            if not fallback["browser"]:
                return 0
        except Exception:  # no GUI toolkit for pywebview on this computer
            log.exception("pywebview could not open a window; using a browser window")
        backend.native = False
        backend.close_window = backend.raise_window = backend.paint_window = None
        backend.dialogs = NoDialogs()

    main_thread = MainThread()
    backend.dialogs = TkDialogs(main_thread)
    if not _browser_window(url, backend.settings.data.get("window_size")):
        _tell("SongToMIDI could not open a window: no web browser was found.\n\n"
              "Install Microsoft Edge, Google Chrome or Firefox, then start SongToMIDI again.")
        return 1
    ended = {"at": None, "tick": time.monotonic()}

    def should_stop() -> bool:
        now = time.monotonic()
        if now - ended["tick"] > 30:          # the computer slept: the page did not get the chance to ask
            backend.last_seen = now
            ended["at"] = None
        ended["tick"] = now
        if backend.quit_requested:
            return True
        if backend.writes:
            return False
        if backend.running:
            ended["at"] = None
            return False
        ended["at"] = ended["at"] or now
        page_gone = bool(backend.bye_at) and backend.last_seen <= backend.bye_at
        if page_gone:
            # A conversion that ended while the window was closed: wait 10 minutes for the window to open again
            grace = 8 if backend.result_seen else 600
            return now - max(backend.bye_at, ended["at"]) > grace
        return now - backend.last_seen > 15 * 60      # an open page asks every 3 s; no question for 15 min: it is gone

    try:
        main_thread.loop(should_stop)
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    start()
