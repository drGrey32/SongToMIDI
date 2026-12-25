"""The window: a small HTTP server on 127.0.0.1 that serves the page in static/ and runs the same pipeline as the
terminal. The page opens in a native window (pywebview) when that is installed, else in a browser window.

Every API request carries a random token that only the window knows, and the server answers only to 127.0.0.1, so
other web pages and other computers cannot start, stop or read anything.
"""
from __future__ import annotations

import base64
import contextlib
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
from ..system import write_whole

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
               "score": ("off", "on"), "keep": ("midi", "mp3", "all"), "split": ("on", "off"),
               "chords": ("song", "hand")}              # what a keyboard style plays: the chords of the song, or of the left hand
YAMAHA_APP = "https://usa.yamaha.com/support/updates/midi-song-win.html"


def _keyboard(value) -> str:
    """The Yamaha keyboard in Settings: "" (another model or not chosen yet), "none", or a model."""
    from ..yamaha import KEYBOARDS, NO_KEYBOARD

    return value if value in (*KEYBOARDS, NO_KEYBOARD) else ""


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
        self.run = None                       # the conversion (worker.ProcessRun), or a song of the history (history.SavedRun)
        self.make_run = make_run             # for the tests; else worker.ProcessRun
        self.placeholder: dict | None = None  # what the window shows before the conversion process reports
        self.song = None
        self.sid = ""
        self.want_score = False               # "Show score sheet" now: it can change in a run and after it
        self.score_saved = ""                 # the MusicXML file that this process saved after the run
        self.score_note = ""                  # why that file could not be saved
        self.score_file_parts = None          # the parts left out of the MusicXML file as it is on the disk
        self.yamaha_file = ""                 # the style file from this result ...
        self.yamaha_keyboard = ""             # ... the keyboard that it is for ...
        self.yamaha_follow = False            # ... and if it follows the chords of the player
        self.styled = None                    # the run whose style file SongToMIDI saved by itself
        self.yamaha_choice: dict = {}         # the sections, key and parts of the last "Print chords"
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
        self.hw = None
        self.hellos = 0                       # how many times a page asked /api/hello (the start watchdog reads it)
        self.page = ""                        # the newest page: an older page (another window) closes itself
        self.minimized = False                # the native window is minimized (set by its events)
        self.previewer = None                 # preview.Previewer, made at the first "Listen"
        self._detect_fn = detect
        self._hw_thread: threading.Thread | None = None
        self._hw_lock = threading.Lock()
        self._hw_retried = False
        if not defer_hardware:
            self.start_hardware_check()
        threading.Thread(target=self.searcher.warm, daemon=True, name="search warm-up").start()     # the first search is then fast

    # -- helpers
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
                    if old not in (self.sid, self.again):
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
        return self.run is not None and self.run.alive

    def prefs(self) -> dict:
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
        return {"prefs": self.prefs(), "run": run, "example": False, "native": self.native, "version": __version__,
                "folder": self.output_dir(),
                "update": self.updater.info(), "interrupted": interrupted, "updated": updated}

    def search(self, q: str, wide: bool = False, quick: bool = False) -> dict:
        """The quick search (YouTube Music), or with wide the search of all of YouTube and SoundCloud too. quick: only
        the songs that YouTube Music shows while the user types (about 0.1 s), with no lengths."""
        from ..search import Found, is_network_error

        q = (q or "").strip()
        if not q:
            return {"songs": [], "weak": False, "wide": wide, "pending": False, "suggestions": []}
        if len(q) > 300:
            raise ApiError("That text is too long for a search. Type the song name and the artist.")
        if quick:
            # Only a head start for the full search, which comes next: a problem here shows nothing
            try:
                found = self.searcher.quick(q, 8)
            except Exception as e:  # noqa: BLE001
                log.info("quick search failed: %s", e)
                found = Found([])
            return {"songs": [self._keep_song(s) for s in found.songs]}
        try:
            # The window asks for the wide search itself when the quick search is weak, for the newest words only
            found = self.searcher.find_wide(q, 8, patience=0.6) if wide else self.searcher.find(q, 8)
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
            raise ApiError(str(e), e.hint) from e

    def options(self, sid: str) -> dict:
        from ..app import auto_quality, step_estimates
        from ..pipeline import LONG_SECONDS, length_problem
        from ..separate import MODELS, needs_download, voices_model
        from ..settings import models_folder

        song = self._song(sid)
        hw = self._hardware()
        self.settings.reload()               # the speeds the last conversion measured
        secs = song.seconds or 210
        models_dir = models_folder()
        qualities = []
        for m in MODELS:
            est = step_estimates(m, hw.device, self.settings, secs, local=bool(song.path))
            one = step_estimates(m, hw.device, self.settings, secs, local=bool(song.path), split=False)
            voices = voices_model(m)
            # "seconds" and "voices_mb" with "Split instruments into parts" on; "seconds_one" with it off
            qualities.append({"key": m.key, "label": m.label, "blurb": m.blurb,
                              "seconds": round(sum(v for k, v in est.items() if k != "find")),
                              "seconds_one": round(sum(v for k, v in one.items() if k != "find")),
                              "download_mb": m.download_mb if needs_download(m, models_dir) else 0,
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
            if self.running and self._over():
                self.run.end()                 # it has reported its end: do not wait until it has deleted its work folder
            if self.running:
                raise ApiError("A conversion is already running.", status=409, code="running")
            if self.updater.info()["state"] in ("downloading", "repairing", "starting"):
                raise ApiError("SongToMIDI is getting an update. Wait until it opens again.", status=409)
            if _refresh_lock.locked():         # pip changes the downloader now: a new conversion must not load it
                raise ApiError("SongToMIDI is updating its YouTube downloader. The conversion starts when that is "
                               "finished (about one minute).", status=503, code="downloader")
            song = self._song(body.get("song"))
            quality = body.get("quality")
            if quality not in [m.key for m in MODELS]:
                raise ApiError("Choose how carefully to separate the instruments.")
            problem = pipeline.length_problem(song.seconds or 0)
            if problem:
                raise ApiError(*problem)
            keep = body.get("keep") if body.get("keep") in PREF_VALUES["keep"] else "midi"
            folder = self.check_folder(body.get("folder") if isinstance(body.get("folder"), str) and body.get("folder")
                                       else self.output_dir())["folder"]
            hw = self._hardware()
            choice = model(quality)
            secs = song.seconds or 300
            split = body.get("split") is not False
            problem = pipeline.space_problem(cache_dir(), secs, len(choice.stems), split,
                                             first_download_mb(choice, models_folder(), split))
            if problem:
                raise ApiError(*problem)
            score = body.get("score") is True
            opts = pipeline.Options(song=song, quality=quality, out_dir=folder, file_name=song.file_name, keep=keep,
                                    clean_up=True, split=split, device=hw.device, score=score)
            estimates = step_estimates(choice, hw.device, self.settings, song.seconds or 210, local=bool(song.path),
                                       split=split)
            blank = RunState(song.label)
            for s in blank.steps:
                s.estimate = estimates.get(s.key)
            self.placeholder = view_of(blank, set())[0]
            self._remember()
            self.run = (self.make_run or ProcessRun)(opts, str(self.settings.path), self.log_path, estimates, song.label)
            self.song, self.sid, self.want_score, self.result_seen = song, body.get("song"), score, False
            self.score_saved = self.score_note = ""
            self.score_file_parts = None
            self.yamaha_file, self.yamaha_keyboard, self.yamaha_follow, self.yamaha_choice, self.entry = "", "", False, {}, ""
            self._clear_sections()
            self.job = {"quality": quality, "keep": keep, "folder": folder}
            self._write_journal(song)
        return {"ok": True}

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
            self._save_style(run)
        final = view.get("final")
        if final is not None:
            final = dict(final)
            if status == "finished" and final.get("score") and self.want_score:
                self._sync_score_file(final, data)
            final["score"] = bool(final.get("score") and self.want_score)
            if self.score_saved:
                final["extras"] = list(final.get("extras") or []) + [
                    {"name": os.path.basename(self.score_saved), "kind": "file"}]
            if self.yamaha_file:
                final["extras"] = list(final.get("extras") or []) + [
                    {"name": os.path.basename(self.yamaha_file), "kind": "file"}]
            if self.score_note:
                final["note"] = " ".join(x for x in (final.get("note"), self.score_note) if x)
            final.pop("path", None)
            final.pop("musicxml", None)
        out = {k: v for k, v in data.items()
               if k not in have and k not in ("score_raw", "yamaha_raw") and (k != "score" or (final and final["score"]))}
        return {"status": status, "steps": steps, "remaining": view.get("remaining"), "stems": view.get("stems") or [],
                "tracks": view.get("tracks") or [],
                "song": self.song_json(self.sid, self.song), "job": self.job, "song_seconds": view.get("song_seconds"),
                "final": final, "error": error, "silent": silent, "slow": slow, "data": out}

    def _chosen(self, raw: dict) -> dict:
        """The score with only the parts chosen in the Score sheet section (all parts when none of them is chosen)."""
        hide = set(self.prefs()["scoreHide"])
        parts = [p for p in raw.get("parts") or [] if p.get("name") not in hide]
        return dict(raw, parts=parts) if parts else raw

    def _sync_score_file(self, final: dict, data: dict):
        """The MusicXML file next to the MIDI file has the parts chosen now. "Show score sheet" turned on after the
        conversion: save the file now (one time). Parts chosen or left out: write the file again. A file that cannot be
        written is no failure (the MIDI file is saved)."""
        with self.lock:
            raw, mid = data.get("score_raw"), final.get("path")
            if not raw or not mid or self.score_note:
                return
            hide = tuple(self.prefs()["scoreHide"])
            path = final.get("musicxml") or self.score_saved
            if path and self.score_file_parts == hide:
                return
            if path and self.score_file_parts is None and not hide:     # saved by the conversion, with all parts
                self.score_file_parts = hide
                return
            from ..audio import unique_path
            from ..score import to_musicxml

            try:
                text = to_musicxml(self._chosen(raw))
                dst = path or unique_path(os.path.splitext(mid)[0] + ".musicxml")
                write_whole(dst, text)
                if not path:
                    self.score_saved = dst
                    self._note_files()
                self.score_file_parts = hide
                log.info("wrote the score sheet %s (parts left out: %s)", dst, ", ".join(hide) or "none")
            except Exception as e:  # noqa: BLE001
                log.warning("could not write the score sheet: %s", e)
                self.score_note = "The MusicXML file could not be saved" + \
                    (f" ({e.strerror})." if isinstance(e, OSError) and e.strerror else ".")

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
            self._note_files()

    @staticmethod
    def _saved_files(info: dict) -> list[str]:
        """The full paths of the files that belong to a song of the history: the MIDI file first."""
        return [p for p in (*(info.get("files") or []), info.get("score_saved"), info.get("yamaha_file")) if p]

    def _note_files(self):
        """The files of the song that the window shows, for the history: they can change after the conversion."""
        if not self.entry:
            return
        final = ((self.run.read()[0] if self.run is not None else None) or {}).get("final") or {}
        folder = final.get("folder") or ""
        files = [final.get("path")] + [os.path.join(folder, x["name"]) for x in final.get("extras") or []]
        self.history.update(self.entry, files=[f for f in files if f], score_saved=self.score_saved, yamaha_file=self.yamaha_file,
                            yamaha_keyboard=self.yamaha_keyboard, yamaha_follow=self.yamaha_follow)

    def history_list(self) -> dict:
        from ..history import size_of
        from ..search import Song

        songs = []
        for info in self.history.songs():
            fields = {k: v for k, v in (info.get("song") or {}).items() if k in Song.__dataclass_fields__}
            files = self._saved_files(info)
            songs.append({"id": info["id"], "used": info.get("used"), "bytes": self.history.bytes(info["id"]),
                          "song": self.song_json("", Song(**fields)), "open": info["id"] == self.entry,
                          "there": bool(files) and os.path.exists(files[0]), "fileBytes": sum(size_of(f) for f in files)})
        return {"songs": songs, "bytes": sum(s["bytes"] for s in songs), "busy": self.running}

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
                raise ApiError("Open this song when the MIDI file is made.", status=409, code="running")
            self._entry(sid)
            try:
                run, info = self.history.open(sid)
            except KeyError as e:
                raise ApiError("SongToMIDI cannot read this song. Convert it again.", status=500) from e
            data = run.read()[1]
            if data.get("yamaha_raw"):
                data["yamaha_raw"] = renew(data["yamaha_raw"])
            song = Song(**{k: v for k, v in info["song"].items() if k in Song.__dataclass_fields__})
            mid = next(iter(self._saved_files(info)), "")
            if mid:                             # the files can be in another folder now (history_files)
                run.read()[0]["final"].update(path=mid, file=os.path.basename(mid), folder=os.path.dirname(mid))
            self.run = self.remembered = self.styled = run
            self.entry, self.song, self.sid = sid, song, self._keep_song(song)["id"]
            self.want_score, self.result_seen = self.prefs()["score"] == "on", True
            # The MusicXML file stays as it is (the user can have changed it) until the user chooses other parts
            self.score_saved, self.score_note = info.get("score_saved") or "", ""
            self.score_file_parts = tuple(self.prefs()["scoreHide"])
            self.yamaha_file, self.yamaha_choice = info.get("yamaha_file") or "", {}
            self.yamaha_keyboard, self.yamaha_follow = info.get("yamaha_keyboard") or "", bool(info.get("yamaha_follow"))
            if self.yamaha_file.endswith(".mid"):         # before 0.20 it was a file for Yamaha's app: the song gets its style file now
                self.styled = None if os.path.isfile(self.yamaha_file) else run
                self.yamaha_file = ""
            self.job = info.get("job") or {}
        return {**self.snapshot([]), "style": bool(info.get("style"))}

    def history_files(self, sid) -> dict:
        """Show the files of a song in their folder. The MIDI file is saved again when it is gone."""
        from ..app import open_folder
        from ..audio import unique_path

        info = self._entry(sid)
        files = self._saved_files(info)
        path, saved = files[0] if files else "", False
        if not path or not os.path.exists(path):
            folder = os.path.dirname(path) if path and os.path.isdir(os.path.dirname(path)) else self.output_dir()
            name = os.path.basename(path) or "song.mid"
            try:
                os.makedirs(folder, exist_ok=True)
                data, path = self.history.midi(sid), unique_path(os.path.join(folder, name))
                write_whole(path, data)
            except OSError as e:
                raise ApiError(f"SongToMIDI could not save the file ({e.strerror or e}).",
                               "Choose another folder in Settings.") from e
            self.history.update(sid, files=[path, *files[1:len(info.get("files") or [])]])
            saved = True
            if sid == self.entry and self.run is not None:
                final = (self.run.read()[0] or {}).get("final")
                if final:
                    final.update(path=path, file=os.path.basename(path), folder=os.path.dirname(path))
        open_folder(path)
        return {"ok": True, "saved": saved, "file": os.path.basename(path), "folder": os.path.dirname(path)}

    def history_remove(self, sid) -> dict:
        self._entry(sid)
        try:
            self.history.remove(sid)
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

    def _sounds(self, raw: dict) -> dict[str, str]:
        """{instrument track: the path of its sound}"""
        audio = raw.get("audio") or {}
        folder = audio.get("folder") or (str(self.history.sound(self.entry)) if self.entry else "")
        paths = {k: os.path.join(folder, f) for k, f in (audio.get("files") or {}).items()} if folder else {}
        return {k: p for k, p in paths.items() if os.path.exists(p)}

    def yamaha(self) -> dict:
        from ..yamaha import groups, view

        raw = self._yamaha()
        style = self._kept_style(raw)
        chosen = (style or {}).get("chosen")
        kept = set(chosen.values()) if isinstance(chosen, dict) else set()
        keyboard = self.prefs()["keyboard"]
        names = {v["id"]: v["name"] for drums in (False, True) for _, rows in groups(keyboard, drums) for v in rows if v["id"] in kept}
        return {**view(raw, keyboard, self._trims()), "audio": sorted(self._sounds(raw)), "soundNames": names,
                "choice": style, "file": os.path.basename(self.yamaha_file) if os.path.isfile(self.yamaha_file) else "",
                "fileKeyboard": self.yamaha_keyboard, "follow": self.yamaha_follow if self.yamaha_file else self._follow()}

    def _kept(self) -> bool:
        try:
            return bool(self.history.info(self.entry))
        except KeyError:
            return False

    def _kept_style(self, raw: dict) -> dict | None:
        """The user's changes on the style page of this song."""
        from ..yamaha import newer

        style = self.history.info(self.entry).get("style") if self.entry and self._kept() else None
        return newer(raw, style) if style else style

    def yamaha_choice_keep(self, choice) -> dict:
        """The user changed something on the style page: it is there again when the song is opened from the history."""
        if self.entry and isinstance(choice, dict):
            choice = {**choice, "whole": True}                       # yamaha.newer: the sections are the ones that the user saw
            kept = ("whole", "sections", "shift", "beat", "parts", "chosen", "follow", "keyboard", "unsaved")
            self.history.update(self.entry, style={k: choice[k] for k in kept if k in choice})
        return {"ok": True}

    def _trims(self) -> dict:
        """The volumes that the user corrected for the keyboard in Settings: {sound: dB} (yamaha.trim)."""
        saved = self.settings.data.get("yamaha_volumes")
        own = saved.get(self.prefs()["keyboard"] or "other") if isinstance(saved, dict) else None
        return {k: float(v) for k, v in own.items() if isinstance(k, str) and isinstance(v, (int, float))
                and not isinstance(v, bool) and abs(v) < 100} if isinstance(own, dict) else {}

    def yamaha_app(self) -> dict:
        """Yamaha's page of MIDI Song to Style, in the web browser."""
        import webbrowser

        if not webbrowser.open(YAMAHA_APP):
            raise ApiError("SongToMIDI could not open the web browser.", "Search for “Yamaha MIDI Song to Style”.")
        return {"ok": True}

    def _follow(self) -> bool:
        """The chords that a new style plays: the user's last choice."""
        return self.prefs()["chords"] == "hand"

    def _yamaha_choice(self, choice) -> dict:
        return {**(choice if isinstance(choice, dict) else {}), "keyboard": self.prefs()["keyboard"], "trims": self._trims()}

    def yamaha_volumes(self, body) -> dict:
        """The volume of each part for this choice. body["set"] = {"part", "value"}: the user corrected the volume of a part;
        it stays for its sound in each new song. value None: the automatic volume again."""
        from ..yamaha import trim, volumes

        raw, choice = self._yamaha(), self._yamaha_choice(body)
        try:
            now = volumes(raw, choice)
            new = choice.get("set")
            if new is not None:
                part, value = now[new["part"]], new["value"]
                own = {k: v for k, v in choice["trims"].items() if k != part["key"]}
                if value is not None and int(value) != part["auto"]:
                    own[part["key"]] = round(trim(part["auto"], min(127, max(1, int(value)))), 2)
                with self.lock:
                    saved = self.settings.data.get("yamaha_volumes")
                    self.settings.set("yamaha_volumes", {**(saved if isinstance(saved, dict) else {}), choice["keyboard"] or "other": own})
                try:
                    self.settings.save()
                except OSError as e:
                    log.info("could not save the volumes: %s", e)
                now = volumes(raw, {**choice, "trims": own})
        except (TypeError, ValueError, KeyError, AttributeError) as e:
            raise ApiError("The request is not valid.") from e
        return {"volumes": now}

    def yamaha_sound(self, stem: str, start: str, end: str) -> bytes:
        """The recording of one instrument from start to end (seconds) as WAV."""
        from ..yamaha import sound

        path = self._sounds(self._yamaha()).get(stem)
        if not path:
            raise ApiError("The sound of this song is not available any more.", "Convert the song again to listen to its "
                           "sections.", status=404)
        try:
            a, b = float(start), float(end)
        except ValueError as e:
            raise ApiError("The request is not valid.") from e
        # Bar 1 can start before the recording (the song starts with an upbeat and no silence)
        if not -30 < a < b or b - a > 300:
            raise ApiError("The request is not valid.")
        return sound(path, a, b)

    def yamaha_sounds(self) -> dict:
        """Every sound of the keyboard in Settings."""
        from ..yamaha import all_sounds

        return all_sounds(self.prefs()["keyboard"])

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
            return piece(raw, self._yamaha_choice(body), str(body.get("name")), str(body.get("part")))
        except (TypeError, ValueError, KeyError, AttributeError, StopIteration) as e:
            raise ApiError("The request is not valid.") from e

    def _save_style(self, run):
        """The style file next to the MIDI file, without a question (one time), when SongToMIDI knows the keyboard."""
        with self.lock:
            if self.styled is run or run is not self.run:
                return
            self.styled = run
        from ..yamaha import KEYBOARDS

        if self.prefs()["keyboard"] not in KEYBOARDS:
            return
        try:
            self.yamaha_save({"follow": self._follow(), **(self._kept_style(self._yamaha()) or {})})
        except ApiError as e:                 # the song has no sections, or the folder is full: the page can save it later
            log.info("no style file yet: %s", e)

    def yamaha_save(self, choice, app: bool = False) -> dict:
        """The style file, next to the MIDI file of the song. Saved again: the same file. app: the MIDI file for Yamaha's MIDI Song to Style."""
        from ..audio import unique_path
        from ..stylefile import file_name, style
        from ..yamaha import midi

        with self.lock:
            run, raw, mid, choice = self.run, self._yamaha(), self.output_path(), self._yamaha_choice(choice)
        if not mid:
            raise ApiError("There is no saved file yet.")
        try:
            data = (midi if app else style)(raw, choice)
        except (TypeError, ValueError, KeyError, AttributeError) as e:
            log.warning("the choice for the style is not usable: %s", e)
            raise ApiError("Keep at least one section.") from e
        with self.lock:
            if self.run is not run:                       # another song was opened in this moment: its file stays as it is
                raise ApiError("SongToMIDI shows another song now.", "Open the song again from History, then save its style.", status=409)
            path = "" if app else self.yamaha_file
            try:
                if not path or not os.path.isdir(os.path.dirname(path)):          # the folder of an old song can be gone
                    folder = os.path.dirname(mid) if os.path.isdir(os.path.dirname(mid)) else self.output_dir()
                    os.makedirs(folder, exist_ok=True)
                    song = os.path.splitext(os.path.basename(mid))[0]
                    path = os.path.join(folder, song + " (Yamaha).mid") if app else unique_path(os.path.join(folder, file_name(song)))
                write_whole(path, data)
            except OSError as e:
                log.warning("could not write the style: %s", e)
                raise ApiError(f"SongToMIDI could not save the file ({e.strerror or e}).",
                               "Close other programs that use this file, or check that its folder still exists.") from e
            if not app:
                self.yamaha_file, self.yamaha_keyboard, self.yamaha_follow = path, choice["keyboard"], choice.get("follow") is True
                self._note_files()
        log.info("wrote the style %s", path)
        return {"file": os.path.basename(path), "folder": os.path.dirname(path)}

    def chord_sheet(self) -> dict:
        from ..yamaha import chord_sheet

        return chord_sheet(self._yamaha(), self.yamaha_choice)

    def print_chords(self, choice) -> dict:
        self.yamaha_choice = dict(choice) if isinstance(choice, dict) else {}
        try:
            self.chord_sheet()
        except (TypeError, ValueError, KeyError, AttributeError) as e:
            raise ApiError("The request is not valid.") from e
        return self._print_page("chords.html", "the chords")

    def _clear_sections(self):
        """The sound of a conversion that did not go into the history."""
        from ..settings import cache_dir

        shutil.rmtree(cache_dir() / "sections", ignore_errors=True)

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
        if not self.url or not webbrowser.open(self.url.split("/?")[0] + f"/{page}?t=" + key):
            raise ApiError(f"SongToMIDI could not open the web browser to print {what}.", hint)
        return {"ok": True}

    def output_path(self) -> str:
        view = self.run.read()[0] if self.run is not None else None
        final = (view or {}).get("final") or {}
        return final.get("path") or ""

    def open_folder(self) -> dict:
        from ..app import open_folder

        path = self.output_path()
        if not path:
            raise ApiError("There is no saved file yet.")
        if not os.path.exists(path):
            raise ApiError("The MIDI file is not in its folder any more. It was moved or deleted.")
        open_folder(path)
        return {"ok": True}

    def open_log(self) -> dict:
        _open_path(self.log_path)
        return {"ok": True}

    def save_prefs(self, body: dict) -> dict:
        with self.lock:                                       # two changes at the same moment: both stay
            p = self.prefs()
            for k, allowed in PREF_VALUES.items():
                if body.get(k) in allowed:
                    p[k] = body[k]
            if isinstance(body.get("scoreHide"), list):
                p["scoreHide"] = _stems(body["scoreHide"])        # the parts left out of the score sheet
            if isinstance(body.get("keyboard"), str):
                p["keyboard"] = _keyboard(body["keyboard"])
            if isinstance(body.get("signaturePlays"), int):
                p["signaturePlays"] = max(0, min(10_000, body["signaturePlays"]))
            self.settings.set("window", p)
        if self.paint_window:
            self.paint_window(p["theme"])                # the title bar follows Settings, Colours
        if body.get("split") in ("on", "off") and self.running:
            self.run.set_split(body["split"] == "on")       # the steps that did not start yet follow it (COMP-28)
        if body.get("score") in ("on", "off"):
            # "Show score sheet" applies at once (COMP-28): to the conversion that runs now, and to the last result.
            self.want_score = body["score"] == "on"
            if self.running:
                self.run.set_score(self.want_score)
        if isinstance(body.get("folder"), str) and body["folder"].strip():
            # The folder chosen in Settings: the next start and the terminal version use it too.
            try:
                self.settings.last_output_dir = self.check_folder(body["folder"])["folder"]
            except ApiError as e:
                log.info("did not keep the chosen folder: %s", e)
        try:
            self.settings.save()
        except OSError as e:
            log.info("could not save the display settings: %s", e)
        return {"ok": True}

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
        """An open page says that it is open. current is False when a newer window of SongToMIDI opened."""
        return {"ok": True, "current": not page or not self.page or page == self.page}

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
        self.quit_requested = True
        if self.close_window is not None:
            threading.Thread(target=self.close_window, daemon=True).start()
        return {"ok": True}

    def end_previews(self):
        self._remember()                      # the window closed at the moment when the conversion was finished
        self._clear_sections()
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

    def preview(self, sid: str) -> dict:
        """Find the audio stream of a search result (2 to 5 s): the window then plays /api/preview-audio?id=..."""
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
                        kind, "Try again, or select the song to make the MIDI file.")
            raise ApiError("SongToMIDI cannot play this song.", hint, status=502) from e

    def end_run(self):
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
            self._send(status, body.encode("utf-8"), "application/json; charset=utf-8")

        def _host_ok(self) -> bool:
            port = self.server.server_address[1]
            return self.headers.get("Host", "") in (f"127.0.0.1:{port}", f"localhost:{port}")

        def _authorised(self, query: dict, path: str, method: str) -> bool:
            given = (self.headers.get("X-SongToMIDI") or (query.get("t") or [""])[0]).encode("utf-8", "replace")
            if secrets.compare_digest(given, token.encode("ascii")):
                return True
            if path in ("/api/score", "/api/chord-sheet") and method == "GET":      # the print pages in the web browser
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
                    return backend.preview(q("song"))
                if name == "run":
                    return backend.snapshot([k for k in q("have").split(",") if k])
                if name == "score":
                    return backend.score()
                if name == "yamaha":
                    return backend.yamaha()
                if name == "yamaha-sounds":
                    return backend.yamaha_sounds()
                if name == "yamaha-sound":
                    return backend.yamaha_sound(q("stem"), q("from"), q("to"))
                if name == "yamaha-example":
                    return backend.yamaha_example(q("track"), q("kind"))
                if name == "history":
                    return backend.history_list()
                if name == "chord-sheet":
                    return backend.chord_sheet()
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
                           "start": lambda: backend.start(body), "stop": backend.stop,
                           "open-folder": backend.open_folder, "open-log": backend.open_log,
                           "print-score": backend.print_score,
                           "yamaha-save": lambda: backend.yamaha_save(body),
                           "yamaha-app-file": lambda: backend.yamaha_save(body, app=True),
                           "yamaha-piece": lambda: backend.yamaha_piece(body),
                           "yamaha-app": backend.yamaha_app,
                           "yamaha-choice": lambda: backend.yamaha_choice_keep(body),
                           "history-open": lambda: backend.history_open(body.get("id")),
                           "history-files": lambda: backend.history_files(body.get("id")),
                           "history-remove": lambda: backend.history_remove(body.get("id")),
                           "history-bring-back": lambda: backend.history_bring_back(body.get("id")),
                           "yamaha-volumes": lambda: backend.yamaha_volumes(body),
                           "print-chords": lambda: backend.print_chords(body),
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
            asked = {"at": 0.0}

            def on_closing():
                # A conversion runs: ask in the page first (the page calls /api/quit when the user agrees). A second
                # click on the close button within 5 s, or a page that does not answer, closes the window.
                if backend.running and not backend.close_ok:
                    now = time.monotonic()
                    if asked["at"] and now - asked["at"] < 5:
                        log.info("closed with a second click during a conversion")
                        backend.close_ok = True
                        threading.Thread(target=backend.end_run, daemon=True).start()
                        keep_size()
                        return None
                    asked["at"] = now

                    def ask():
                        try:
                            answer = window.evaluate_js(
                                "window.SongToMIDIAskClose ? (window.SongToMIDIAskClose(), true) : false")
                        except Exception:
                            log.exception("could not ask about closing")
                            answer = False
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
        if backend.running:
            ended["at"] = None
            return False
        ended["at"] = ended["at"] or now
        page_gone = bool(backend.bye_at) and backend.last_seen <= backend.bye_at
        if page_gone:
            # A conversion that ended while the window was closed: wait 10 minutes for the window to open again
            grace = 8 if backend.result_seen else 600
            return now - max(backend.bye_at, ended["at"]) > grace
        return now - backend.last_seen > 15 * 60      # an open page asks every 20 s; no question for 15 min: it is gone

    try:
        main_thread.loop(should_stop)
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    start()
