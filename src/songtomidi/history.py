"""The last songs: the notes, the edits and the sound of the last KEEP results stay on this computer, so that the user can open
a result again, change its keyboard style, and save its files (saving.py).

Each song is a folder in the cache folder (`history/<id>`):
- `info.json`: the song, the date, the saved files and the choices on the keyboard style page. It is written last: a folder
  without it is not complete, and it is removed.
- `result.json.gz`: what the window shows, and the data for the score sheet and the style (JSON only: nothing in it can run).
- `song.mid`: the MIDI file.
- `sound/`: the sound of each instrument (Ogg Vorbis) and the recording, for the style page and for the files that the user saves.

The files that the user saved are never deleted here. A removed song moves aside first (`removed-<id>`), so that the user can
bring it back; `purge` deletes it.
"""
from __future__ import annotations

import gzip
import json
import logging
import os
import re
import shutil
import threading
import time
import uuid
from dataclasses import asdict
from pathlib import Path

from . import balance, dynamics
from .system import write_whole

log = logging.getLogger("songtomidi")

KEEP = 6
FORMAT = 1
RINGS_SINCE = 14                # yamaha.PLAN of version 0.49
ID = re.compile(r"[0-9a-f]{12}")
KEYS = ("env:song", "final:", "score", "score_raw", "yamaha_raw", "kept")       # the data that the window needs after a conversion


class SavedRun:
    """A finished conversion from the disk, in the place of a worker.ProcessRun that has ended."""

    alive, stop_sent = False, None

    def __init__(self, view: dict, data: dict):
        self.view, self.data = view, data

    def read(self) -> tuple[dict, dict]:
        return self.view, self.data


def _recording(url: str | None) -> str:
    """The same for each address of one YouTube video (YouTube Music, YouTube, youtu.be): its id. Else the address."""
    m = re.match(r"https?://(?:[\w-]+\.)?(?:youtube\.com/(?:watch\?(?:.*&)?v=|shorts/)|youtu\.be/)([\w-]{11})(?![\w-])", url or "")
    return m.group(1) if m else url or ""


def _encode(obj):
    """What JSON does not know: the notes of the score sheet and numpy numbers."""
    from .score import Ev

    if isinstance(obj, Ev):
        return {"~ev": [obj.start, obj.dur, list(obj.pitches), obj.tie, obj.cont, obj.tup, obj.whole_bar]}
    if hasattr(obj, "tolist"):
        return obj.tolist()
    raise TypeError(f"{type(obj).__name__} is not for the history")


def _decode(obj: dict):
    if len(obj) == 1 and "~ev" in obj:
        from .score import Ev

        return Ev(*obj["~ev"])
    return obj


def size_of(path: Path) -> int:
    """Bytes of a file, or of all files in a folder. 0: it is not there."""
    path = Path(path)
    try:
        if not path.is_dir():
            return path.stat().st_size
        return sum(p.stat().st_size for p in path.rglob("*") if p.is_file())
    except OSError:
        return 0


class History:
    """The songs in the folder. Thread-safe."""

    def __init__(self, folder: Path):
        self.folder = Path(folder)
        self.lock = threading.RLock()

    # -- reading
    def _dir(self, sid: str) -> Path:
        if not isinstance(sid, str) or not ID.fullmatch(sid):
            raise KeyError(sid)
        return self.folder / sid

    def info(self, sid: str) -> dict:
        return self._info(self._dir(sid))

    @staticmethod
    def _info(here: Path) -> dict:
        try:
            info = json.loads((here / "info.json").read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            raise KeyError(here.name) from e
        if not isinstance(info, dict) or info.get("format") != FORMAT:
            raise KeyError(here.name)
        return info

    def songs(self) -> list[dict]:
        """The songs, the last used one first."""
        out = []
        for p in self.folder.glob("*") if self.folder.is_dir() else ():
            try:
                out.append(self.info(p.name))
            except KeyError:
                continue
        return sorted(out, key=lambda i: -float(i.get("used") or 0))

    def bytes(self, sid: str) -> int:
        return size_of(self._dir(sid))

    def sound(self, sid: str) -> Path:
        """The folder with the sound of the instruments."""
        return self._here(sid) / "sound"

    def open(self, sid: str) -> tuple[SavedRun, dict]:
        info = self.info(sid)
        try:
            with gzip.open(self._dir(sid) / "result.json.gz", "rt", encoding="utf-8") as f:
                result = json.load(f, object_hook=_decode)
            run = SavedRun(result["view"], result["data"])
            final = run.view.get("final") or {}          # versions before 0.30 said this for each small change of the tempo
            final["music"] = final.get("music", "").replace(" at the start (the tempo changes in the song)", "")
        except (OSError, EOFError, ValueError, KeyError, TypeError) as e:
            log.warning("the song %s of the history cannot be read: %s", sid, e)
            raise KeyError(sid) from e
        self._ring(sid, run.data)
        self.update(sid, used=time.time())
        return run, info

    def _ring(self, sid: str, data: dict):
        """The guitars of a song from a version before 0.49 ring as long as in the recording (dynamics.ring_again): in its style, and in the MIDI file
        the first time."""
        import pretty_midi

        raw, kept, path = data.get("yamaha_raw"), data.get("kept") or {}, self._here(sid) / "song.mid"
        files = {"": (kept.get("files") or {}).get("guitar"), **{k: (kept.get("parts") or {}).get(f"Guitar - {k}") for k in ("left", "right")}}
        sounds = {k: str(self.sound(sid) / f) for k, f in files.items() if f and (self.sound(sid) / f).is_file()}
        if not raw or not sounds or (raw.get("plan") or 0) >= RINGS_SINCE:
            return
        try:
            pm = pretty_midi.PrettyMIDI(str(path))
            data["yamaha_raw"] = dynamics.ring_again(raw, sounds, pm, float(kept.get("shift") or 0.0))
            if not self.info(sid).get("rings"):
                write_whole(path, pm.write)
                self.update(sid, rings=True)
        except Exception:
            log.exception("the guitars of the song %s keep their note ends", sid)

    def _here(self, sid: str) -> Path:
        """The folder of a song, also when the user removed it a moment ago: the window can still show it."""
        here, removed = self._dir(sid), self.folder / f"removed-{sid}"
        return removed if removed.is_dir() and not here.is_dir() else here

    def midi(self, sid: str) -> bytes:
        return balance.with_volumes((self._here(sid) / "song.mid").read_bytes())

    # -- writing
    def add(self, run, song, job: dict) -> str:
        """Keep a finished conversion. Its folder (pipeline._keep) moves into the history. -> its id, or "" when it could not be kept: then
        the result stays where it is, until the next song."""
        view, data = run.read()
        final = (view or {}).get("final") or {}
        if not final.get("path"):
            return ""
        with self.lock:
            sid = uuid.uuid4().hex[:12]
            here = self.folder / sid
            kept = data.get("kept") or {}
            sound = kept.get("folder") or ""
            try:
                here.mkdir(parents=True)
                shutil.copyfile(final["path"], here / "song.mid")
                if sound:
                    try:
                        os.replace(sound, here / "sound")
                    except OSError:                                     # another disk, or a file that is still open
                        shutil.copytree(sound, here / "sound", dirs_exist_ok=True)
                    kept["folder"] = ""                                 # from now on: History.sound
                keep = {k: v for k, v in data.items() if any(k == x or (x.endswith(":") and k.startswith(x)) for x in KEYS)}
                with gzip.open(here / "result.json.gz", "wt", encoding="utf-8", compresslevel=5) as f:
                    f.write(json.dumps({"view": view, "data": keep}, default=_encode, separators=(",", ":")))
                now = time.time()
                self._write(here, {"format": FORMAT, "id": sid, "made": now, "used": now, "song": asdict(song), "job": job,
                                   "saved": {}, "style": None})
            except Exception as e:  # noqa: BLE001
                log.warning("could not keep this song in the history: %s", e)
                if sound and not os.path.isdir(sound):
                    try:
                        os.replace(here / "sound", sound)
                    except OSError:
                        pass
                if sound:
                    kept["folder"] = sound
                shutil.rmtree(here, ignore_errors=True)
                return ""
            self._tidy(sid, song)
        return sid

    def _tidy(self, new: str, song):
        """Only KEEP songs, and each recording one time. An older copy that has changes for the keyboard style stays. Songs that are saved, with no
        changes since then, go first, then the ones that were not used for the longest time."""
        def same(old: dict) -> bool:
            return bool(song.url and _recording(old.get("url")) == _recording(song.url)) or bool(song.path and old.get("path") == song.path)

        old = [info for info in self.songs() if info["id"] != new]
        go = [info for info in old if same(info["song"]) and not info.get("style")]
        rest = sorted((info for info in old if info not in go), key=lambda info: bool(info.get("saved")) and not info.get("style"))
        for info in go + rest[KEEP - 1:]:
            shutil.rmtree(self.folder / info["id"], ignore_errors=True)
        self.purge()

    @staticmethod
    def _write(here: Path, info: dict):
        write_whole(here / "info.json", json.dumps(info), private=True)

    def update(self, sid: str, **changes):
        """Change values in info.json: the choices on the style page, the saved files."""
        with self.lock:
            try:
                here = self._here(sid)
                self._write(here, {**self._info(here), **changes})
            except (KeyError, OSError, TypeError, ValueError) as e:
                log.info("could not change the song %s in the history: %s", sid, e)

    # -- removing
    def remove(self, sid: str, shown: str = ""):
        """shown: the song in the window. When it was removed before, it stays until the window closes."""
        with self.lock:
            self.info(sid)
            self.purge(shown)
            os.replace(self._dir(sid), self.folder / f"removed-{sid}")

    def bring_back(self, sid: str):
        with self.lock:
            here = self._dir(sid)
            if not (self.folder / f"removed-{sid}" / "info.json").is_file():
                raise KeyError(sid)
            os.replace(self.folder / f"removed-{sid}", here)

    def purge(self, shown: str = ""):
        """Delete the removed songs, and folders that are not complete."""
        with self.lock:
            for p in self.folder.glob("*") if self.folder.is_dir() else ():
                if p.is_dir() and p.name != f"removed-{shown}" and (p.name.startswith("removed-") or not (p / "info.json").is_file()):
                    shutil.rmtree(p, ignore_errors=True)
