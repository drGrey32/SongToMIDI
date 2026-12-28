"""What the tool is doing right now, what it has done and what comes next.

The pipeline (a worker thread) writes to one RunState; the screen (the main thread) reads it several times a second and
draws it. Nothing here imports torch or any model code, so the screen stays responsive while the models load.
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from enum import StrEnum

import numpy as np


# A problem that has no words of its own: the technical text is in the log file only
UNEXPECTED = ("SongToMIDI had an unexpected problem.",
              "Try again. If the problem stays, open the log file and give it to the person who helps you.")


class Stopped(Exception):
    """The user asked to stop the run (raised from a progress callback or between steps)."""


class Status(StrEnum):
    WAITING = "waiting"
    ACTIVE = "active"
    DONE = "done"
    SKIPPED = "skipped"
    FAILED = "failed"


@dataclass
class Step:
    key: str            # "find", "download", ...
    title: str          # one word for the step rail: "Download"
    doing: str          # what it says while it runs: "Getting the song"
    explain: str        # one plain sentence: why this step exists
    status: Status = Status.WAITING
    summary: str = ""   # one line once it is done: "Downloaded 7.1 MB, 2:57 long"
    phase: str = ""     # what part of the step is running: "Making a high-quality MP3"
    detail: str = ""    # small live numbers: "4.2 of 7.1 MB · 2.3 MB/s"
    sub: int = 0        # which part of the step's little flow diagram is running
    progress: float | None = None   # 0..1 when the step can measure it, else None (the estimate is used)
    estimate: float | None = None   # seconds this step is expected to take
    started: float | None = None
    ended: float | None = None
    progress_fn: object = None      # optional () -> 0..1, for steps whose progress is worked out from parts
    left: tuple[float, float] | None = None     # (seconds left, when this was measured), better than the estimate
    now: dict = field(default_factory=dict)     # what runs, for the window: {"key": "listen", "at": 0..1, ...}

    @property
    def elapsed(self) -> float:
        if self.started is None:
            return 0.0
        return (self.ended or time.monotonic()) - self.started

    def fraction(self) -> float:
        """How far along the step is, 0..1: measured progress when there is some, else time spent / time expected."""
        if self.status in (Status.DONE, Status.SKIPPED):
            return 1.0
        if self.status == Status.ACTIVE and callable(self.progress_fn):
            try:
                return max(0.0, min(1.0, float(self.progress_fn())))
            except Exception:  # noqa: BLE001
                pass
        if self.progress is not None:
            return max(0.0, min(1.0, self.progress))
        if self.estimate and self.started is not None:
            return min(0.95, self.elapsed / self.estimate)
        return 0.0

    def remaining(self) -> float | None:
        """Seconds left, or None when the step does not run or has no estimate. A step that takes longer than expected still has a time: half of the
        time that it is late, because the later it is, the less anybody knows."""
        if self.status != Status.ACTIVE:
            return None
        if self.left is not None:
            left = self.left[0] - (time.monotonic() - self.left[1])
            return left if left > 0 else -left / 2
        p = self.fraction() if (self.progress is not None or callable(self.progress_fn)) else None
        if p is not None and p > 0.04:
            return max(0.0, self.elapsed * (1 - p) / p)
        if self.estimate:
            left = self.estimate - self.elapsed
            return left if left > 0 else -left / 2
        return None


@dataclass
class Stem:
    """One separated instrument track (or the whole song, when nothing is separated)."""
    key: str                       # "vocals", "drums", ..., or "song"
    path: str | None = None
    envelope: np.ndarray | None = None   # loudness over time, 0..1, for the little waveform
    presence: float | None = None        # how loud it is next to the whole song, 0..1
    skipped_reason: str = ""             # set when there is too little of it to write notes for
    heard_in: str = ""                   # the file that its notes come from, when the note writer hears it together with other tracks
    subs: list = field(default_factory=list)     # [(part, wav)]: "lead"/"backing" vocals, "left"/"right" guitar
    one_singer: bool = False             # the voices model listened to the vocals and found no backing vocals
    parts: list = field(default_factory=list)    # a Stem ("vocals/lead", ...) for each of subs: its own lane in the window
    # note writing
    status: Status = Status.WAITING
    stage: int = -1                      # which of the four note-writing stages runs (0..3)
    notes: int = 0
    tracks: list = field(default_factory=list)   # [(track name, note count, density envelope)]
    roll: np.ndarray | None = None       # (N, 3) onset s, offset s, pitch: the notes found, for the window's piano roll
    started: float | None = None
    ended: float | None = None
    estimate: float | None = None

    progress: float | None = None        # 0..1, when the note writer reports how far it is
    found: int = 0                       # notes in the first draft so far

    def fraction(self) -> float:
        """Note writing on this track: 1 when done, else measured, else time spent / time expected (below 0.95)."""
        if self.status in (Status.DONE, Status.SKIPPED):
            return 1.0
        if self.status == Status.ACTIVE and self.progress is not None:
            return max(0.0, min(0.99, self.progress))
        if self.status != Status.ACTIVE or self.started is None or not self.estimate:
            return 0.0
        return min(0.95, (time.monotonic() - self.started) / self.estimate)


@dataclass
class MergeLine:
    stem: str
    name: str
    notes: int
    kept: bool
    reason: str = ""
    into: str = ""      # when its notes were added to another track: that track's name


STEP_DEFS = [
    ("find", "Find", "Finding the song", "Finds the song you typed, so that the correct recording is downloaded."),
    ("download", "Download", "Getting the song",
     "Downloads the audio at the highest quality available. When you ask for an MP3 file, it also makes a 320 kbps "
     "MP3 of it."),
    ("split", "Separate", "Separating the instruments",
     "A separation model splits the song into one audio track for each instrument, like a cake that is taken "
     "apart into its ingredients."),
    ("notes", "Notes", "Writing down the notes",
     "Finds every note in each instrument track: when it starts, how long it lasts and how high it is."),
    ("combine", "Combine", "Putting it all together",
     "Puts the notes of all instruments into one MIDI file and removes stray sounds that leaked from one track "
     "into another."),
    ("save", "Finish", "Writing the MIDI file", "Writes the MIDI file."),
]


class RunState:
    def __init__(self, song_label: str):
        self.lock = threading.RLock()
        self.song_label = song_label
        self.steps = [Step(*d) for d in STEP_DEFS]
        self.history: list[tuple[str, str, float]] = []   # (step title, what happened, seconds it took)
        self.song_seconds: float | None = None
        self.song_envelope: np.ndarray | None = None
        self.song_env_scale: float = 1.0
        self.song_rms: float = 0.0
        self.extra_mp3: str | None = None
        self.stems: dict[str, Stem] = {}
        self.stem_order: list[str] = []
        self.merge_lines: list[MergeLine] = []
        self.output_path: str | None = None
        self.final_tracks: list = []          # [(track name, notes, density envelope, color key)]
        self.final_rolls: list = []           # one (N, 3) note array per final track, for the window's piano roll
        self.extras: list[str] = []           # other files saved next to the MIDI
        self.score: dict | None = None        # the score sheet (score.build), when it could be written
        self.yamaha: dict | None = None       # the sections for a Yamaha style (yamaha.prepare)
        self.midi_tempo: tuple[float, float] | None = None  # BPM: score.tempo_range
        self.audio_shift: float = 0.0         # seconds that the notes moved so that bar 1 starts at 0 s (score.apply_to_midi)
        self.original: str = ""               # the audio file of the song: the download, or the user's own file
        self.kept: dict = {}                  # the window: where the result is (pipeline._keep)
        self.save_note: str = ""              # for the Done view: another copy of the song was used, or another folder
        self.error: str | None = None
        self.error_hint: str = ""
        self.error_code: str = ""             # "downloader": a newer yt-dlp can help
        self.finished = False
        self.stop_requested = False
        self.stopped = False
        self.started = time.monotonic()
        self.bits: dict[str, object] = {}     # results of a step that still runs, each sent once (live.py)

    def add_bit(self, kind: str, value):
        with self.lock:
            self.bits[f"{kind}:{len(self.bits)}"] = value

    def add_note(self, text: str):
        """One more sentence for the note on the Done view."""
        self.save_note = f"{self.save_note} {text}".strip()

    def check_stop(self):
        """Called from progress callbacks and between steps: ends the run when the user asked to stop."""
        if self.stop_requested:
            raise Stopped()

    def step(self, key: str) -> Step:
        return next(s for s in self.steps if s.key == key)

    def start(self, key: str, estimate: float | None = None, phase: str = ""):
        with self.lock:
            s = self.step(key)
            s.status, s.started, s.phase, s.progress, s.detail, s.sub = Status.ACTIVE, time.monotonic(), phase, None, "", 0
            s.left, s.now = None, {}
            if estimate is not None:
                s.estimate = estimate

    def finish(self, key: str, summary: str):
        with self.lock:
            s = self.step(key)
            s.left, s.now = None, {}
            s.status, s.ended, s.summary, s.progress = Status.DONE, time.monotonic(), summary, 1.0
            self.history.append((s.title, summary, s.elapsed))

    def skip(self, key: str, summary: str):
        with self.lock:
            s = self.step(key)
            s.status, s.summary = Status.SKIPPED, summary
            self.history.append((s.title, summary, 0.0))

    def fail(self, message: str, hint: str = "", code: str = ""):
        with self.lock:
            for s in self.steps:
                if s.status == Status.ACTIVE:
                    s.status, s.ended = Status.FAILED, time.monotonic()
            self.error, self.error_hint, self.error_code = message, hint, code

    def active(self) -> Step | None:
        return next((s for s in self.steps if s.status in (Status.ACTIVE, Status.FAILED)), None)

    def upcoming(self) -> Step | None:
        return next((s for s in self.steps if s.status == Status.WAITING), None)
