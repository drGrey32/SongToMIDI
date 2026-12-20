"""Small things remembered between runs: the last folder used, and how fast this computer really is.

Time estimates start from built-in guesses. After every run the measured speed is blended in, so the estimates the menus
show get closer to this computer's real speed each time.
"""
from __future__ import annotations

import json
import os
import tempfile
import threading
from pathlib import Path

from platformdirs import user_cache_dir, user_config_dir, user_music_dir

APP = "SongToMIDI"
_SAVE_LOCK = threading.Lock()       # the window saves display settings while a run saves its speeds

# Seconds of work per second of audio, before any measurement. key: "<what>:<device>"
DEFAULT_RATES = {
    "split:best:cuda": 0.20, "split:best:mps": 0.9, "split:best:cpu": 3.5,
    "split:balanced:cuda": 0.06, "split:balanced:mps": 0.35, "split:balanced:cpu": 1.2,
    "split:fast:cuda": 0.04, "split:fast:mps": 0.25, "split:fast:cpu": 0.8,
    "notes:cuda": 0.08, "notes:mps": 0.35, "notes:cpu": 4.0,
}
# Fixed seconds on top (loading a model, reading files)
DEFAULT_OVERHEAD = {"split": 8.0, "notes": 10.0}


def _real(p: Path) -> Path:
    """Create p and return its real location.

    Python from the Microsoft Store silently redirects AppData writes into its own package folder. Python itself sees
    the file in both places, but other programs (ffmpeg) and the user only find it at the real path."""
    p.mkdir(parents=True, exist_ok=True)
    return Path(os.path.realpath(p))


def config_dir() -> Path:
    return _real(Path(user_config_dir(APP, appauthor=False)))


def cache_dir() -> Path:
    return _real(Path(user_cache_dir(APP, appauthor=False)))


def default_output_dir() -> Path:
    try:
        music = Path(user_music_dir())
    except Exception:  # noqa: BLE001
        music = Path.home() / "Music"
    return music / "SongToMIDI"


class Settings:
    def __init__(self, path: Path | None = None):
        self.path = path or (config_dir() / "settings.json")
        try:
            self.data = json.loads(self.path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001  (missing or damaged: start fresh)
            self.data = {}

    def save(self):
        with _SAVE_LOCK:
            text = json.dumps(self.data, indent=2)
            self.path.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(prefix="settings-", suffix=".tmp", dir=self.path.parent)
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    f.write(text)
                os.replace(tmp, self.path)
            except BaseException:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
                raise

    @property
    def last_output_dir(self) -> Path:
        p = self.data.get("last_output_dir")
        return Path(p) if p else default_output_dir()

    @last_output_dir.setter
    def last_output_dir(self, value: Path):
        self.data["last_output_dir"] = str(value)

    def rate(self, key: str) -> float:
        return float(self.data.get("rates", {}).get(key, DEFAULT_RATES.get(key, 1.0)))

    def learn_rate(self, key: str, work_seconds: float, audio_seconds: float):
        """Blend one measured speed into the stored one (new runs count for half)."""
        if audio_seconds <= 1 or work_seconds <= 0:
            return
        measured = work_seconds / audio_seconds
        rates = self.data.setdefault("rates", {})
        old = rates.get(key)
        rates[key] = measured if old is None else 0.5 * old + 0.5 * measured

    def estimate(self, kind: str, key: str, audio_seconds: float, count: int = 1) -> float:
        """Expected seconds for `count` runs of `kind` ("split" / "notes") on audio this long."""
        return DEFAULT_OVERHEAD.get(kind, 5.0) + self.rate(key) * audio_seconds * count
