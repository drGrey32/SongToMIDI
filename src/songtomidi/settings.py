"""Small things remembered between runs: the last folder used, and how fast this computer really is.

Time estimates start from built-in guesses. After every run the measured speed is blended in, so the estimates the menus
show get closer to this computer's real speed each time.
"""
from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path

from platformdirs import user_cache_dir, user_config_dir, user_music_dir

from .system import write_whole

APP = "SongToMIDI"
_SAVE_LOCK = threading.Lock()       # the window saves display settings while a run saves its speeds

# Seconds of work per second of audio, before any measurement. key: "<what>:<device>"
DEFAULT_RATES = {
    "split:best:cuda": 0.20, "split:best:mps": 0.9, "split:best:cpu": 3.5,
    "split:balanced:cuda": 0.06, "split:balanced:mps": 0.35, "split:balanced:cpu": 1.2,
    "split:fast:cuda": 0.04, "split:fast:mps": 0.25, "split:fast:cpu": 0.8,
    "notes:cuda": 0.08, "notes-4s:mps": 0.2, "notes-4s:cpu": 1.4, "combine:cpu": 0.12,
    # the Vocals track split into lead and backing vocals (Roformer for Best, a VR model for the others)
    "voices:best:cuda": 0.20, "voices:best:mps": 0.9, "voices:best:cpu": 3.5,
    "voices:balanced:cuda": 0.05, "voices:balanced:mps": 0.3, "voices:balanced:cpu": 1.0,
    "voices:fast:cuda": 0.05, "voices:fast:mps": 0.3, "voices:fast:cpu": 1.0,
}
# Fixed seconds on top (loading a model, reading files)
DEFAULT_OVERHEAD = {"split": 8.0, "notes": 10.0, "combine": 0.0}


def notes_rate(device: str) -> str:
    """The name of the speed of the note writer. Without an NVIDIA card it listens every 4 s, not every 2 s, since 0.19 (notes.STEP): a speed
    that this computer measured before says nothing."""
    return "notes:cuda" if device == "cuda" else f"notes-4s:{device}"


def _real(p: Path) -> Path:
    """Create p and return its real location.

    Python from the Microsoft Store silently redirects AppData writes into its own package folder. Python itself sees
    the file in both places, but other programs (ffmpeg) and the user only find it at the real path."""
    p.mkdir(parents=True, exist_ok=True)
    if os.name != "nt":
        try:
            if p.stat().st_mode & 0o077:
                os.chmod(p, 0o700)        # the settings, the logs and the window's key: for this user only
        except OSError:
            pass
    return Path(os.path.realpath(p))


def config_dir() -> Path:
    return _real(Path(user_config_dir(APP, appauthor=False)))


def cache_dir() -> Path:
    return _real(Path(user_cache_dir(APP, appauthor=False)))


def models_folder() -> str:
    """Where audio-separator keeps the separation models."""
    return str(cache_dir() / "separation-models")


def default_output_dir() -> Path:
    try:
        music = Path(user_music_dir())
    except Exception:  # noqa: BLE001
        music = Path.home() / "Music"
    return music / "SongToMIDI"


class Settings:
    """settings.json. The window and a conversion process can both change it: save() writes only the keys that this
    copy changed, on top of what is on the disk now, so one never removes what the other saved."""

    def __init__(self, path: Path | None = None):
        self.path = Path(path) if path else (config_dir() / "settings.json")
        self.data = self._read()
        self._base = self._copy(self.data)        # as last read or saved: a key that differs was changed here
        self._changed: set[str] = set()

    @staticmethod
    def _copy(data: dict) -> dict:
        try:
            return json.loads(json.dumps(data))
        except (TypeError, ValueError):
            return dict(data)

    def _mine(self) -> set[str]:
        return self._changed | {k for k, v in self.data.items() if self._base.get(k, object()) != v}

    def _read(self, strict: bool = False) -> dict:
        """The settings on the disk. A file that is damaged (not JSON) is kept as settings.damaged.json and the
        settings start again. A file that cannot be read now (another program, such as a virus scanner, holds it for
        a moment) is never treated as damaged: it is read again a few times, then {} is used for now, and with
        strict=True an OSError is raised (save() must not write over settings that it could not read)."""
        for attempt in range(4):
            try:
                text = self.path.read_text(encoding="utf-8")
            except FileNotFoundError:
                return {}
            except OSError:
                if attempt < 3:
                    time.sleep(0.05 * (attempt + 1))
                    continue
                if strict:
                    raise
                return {}
            try:
                data = json.loads(text)
            except ValueError:            # not JSON, or not UTF-8: damaged
                try:
                    os.replace(self.path, self.path.with_suffix(".damaged.json"))
                except OSError:
                    pass
                return {}
            return data if isinstance(data, dict) else {}
        return {}

    def set(self, key: str, value):
        with _SAVE_LOCK:              # not in the middle of a save(): it would lose this value
            self.data[key] = value
            self._changed.add(key)

    def reload(self):
        """Take what another process saved, but keep the changes of this copy that are not saved yet."""
        with _SAVE_LOCK:
            try:
                disk = self._read(strict=True)
            except OSError:               # cannot be read now: keep what this copy has
                return
            mine = self._mine()
            base = self._copy(disk)
            for k in mine:
                if k in self.data:
                    disk[k] = self.data[k]
            self.data, self._base, self._changed = disk, base, mine

    def save(self):
        with _SAVE_LOCK:
            disk = self._read(strict=True)
            for k in self._mine():
                if k in self.data:
                    disk[k] = self.data[k]
            self.data = disk
            self.path.parent.mkdir(parents=True, exist_ok=True)
            write_whole(self.path, json.dumps(disk, indent=2), private=True)
            self._changed.clear()
            self._base = self._copy(disk)

    @property
    def last_output_dir(self) -> Path:
        p = self.data.get("last_output_dir")
        return Path(p) if isinstance(p, str) and p.strip() else default_output_dir()

    @last_output_dir.setter
    def last_output_dir(self, value: Path):
        self.set("last_output_dir", str(value))

    def _rates(self) -> dict:
        rates = self.data.get("rates")
        return rates if isinstance(rates, dict) else {}

    def rate(self, key: str) -> float:
        default = DEFAULT_RATES.get(key, 1.0)
        try:
            value = float(self._rates().get(key, default))
        except (TypeError, ValueError):
            return default
        return value if 0 < value < 1000 else default      # not a number, or not a real speed: the built-in guess

    def learn_rate(self, key: str, work_seconds: float, audio_seconds: float):
        """Blend one measured speed into the stored one (new runs count for half)."""
        if audio_seconds <= 1 or work_seconds <= 0:
            return
        measured = work_seconds / audio_seconds
        rates = dict(self._rates())
        old = rates.get(key)
        ok = isinstance(old, (int, float)) and not isinstance(old, bool) and 0 < old < 1000
        rates[key] = 0.5 * old + 0.5 * measured if ok else measured
        self.set("rates", rates)

    def estimate(self, kind: str, key: str, audio_seconds: float, count: int = 1) -> float:
        """Expected seconds for `count` runs of `kind` (DEFAULT_OVERHEAD) on audio this long."""
        return DEFAULT_OVERHEAD[kind] + self.rate(key) * audio_seconds * count
