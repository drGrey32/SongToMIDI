"""The song without the voice (a "minus one"): what "The original song" plays on the style page.

It is the recording itself, and only the voice is gone. Nothing else changes: no instrument gets louder, softer, drier or silent for a moment. Each of
these changes makes the small faults of the separation easy to hear (EXPERTS, "The original song", with all versions that were tried).

The model of "Best quality" does the work: it recognises a voice better than the models for karaoke. The mean of two results is the minus one (`Mix`): the
recording minus the voice, and all instruments together. Both come from the sound with full quality: a compressed voice leaves a ghost of itself.

- A conversion with Best quality has these sounds already: `keep` writes the minus one.
- For all other songs, also the ones of older versions, `run` makes it from the recording that the history keeps, in a process of its own (worker.ProcessRun).
  It works on pieces of STEP seconds, the ones that the buttons need first: the user hears Main A long before the whole song is ready.

Each piece is a file in the folder of the song, so it is made one time. `part` cuts a button out of them: with a seam that nobody hears where a Main
starts again, and as loud as the style."""
from __future__ import annotations

import functools
import logging
import shutil
import threading
import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from . import balance
from .audio import read_part
from .system import write_whole

log = logging.getLogger("songtomidi")

RATE = 44100
STEP = 13.9                    # s: one piece. With EDGE on both sides, the model (9.28 s) looks 4 times
EDGE = 4.64                    # s: the model hears this much before and after the piece, so it looks two times at each moment of it: with one look, the
                               # rest of the voice is 5 dB louder
JOIN = 0.05                    # s: two pieces lie this much over each other, and one goes over into the other
LEAD = 0.05                    # s: a part comes in this much before its bar line, over the end of the part before it (LEAD in static/yamaha.js)
HIT = 0.015                    # s: ... and it is there this much before the bar line: a drummer plays some notes a little early
NEAR = 0.04                    # s: the grid of the beats is this exact. `_even` finds the end of a loop to 1 ms
ALIKE, SOFT = 1.2, 20          # s of the music after the two places that it compares, and ms: two hits this near count as one
SURE = 0.6                     # so much alike must the two places be: 65 of 100 loops of 27 songs are. Their ends move by 4 ms in the middle, by 10 ms at most
IDLE = 0.5                     # s: how often the process looks for new wishes
WAIT = 20.0                    # s: with no wish for so long, the process ends and gives the memory back


@dataclass
class Job:
    """What the process gets. The window can change `wanted` while it works (ProcessRun.tell)."""
    recording: str              # a sound file of any kind
    folder: str                 # where the pieces go
    wanted: list[int]           # the pieces, the most important one first
    device: str


def pieces(start: float, end: float, seconds: float) -> list[int]:
    """The pieces that have the song from start to end (s), and what `part` hears around it. seconds: the length of the song."""
    first, last = max(0.0, start - 0.06), min(end + NEAR + ALIKE, seconds)
    return list(range(int(first // STEP), int(np.ceil(last / STEP)))) if last > first else []


def file_of(folder, i: int) -> Path:
    return Path(folder) / f"minus-{i:03d}.ogg"


# ---- the work, in a process of its own -----------------------------------------------------------------------------------

def run(state, job: Job, settings):
    """Take the voice out, piece by piece. state.step("split").now says what runs: {"key": "get", "at": 0 to 1} while the model downloads."""
    import soundfile as sf

    from . import audio, card, hardware
    from .pipeline import _work_folder
    from .separate import needs_download, sounds
    from .settings import models_folder

    state.start("split")
    step, models, best = state.step("split"), models_folder(), _model()
    first_time, work = needs_download(best, models), _work_folder()

    def progress(kind, done, total):
        state.check_stop()
        if kind == "download" and first_time and total and total > 1e6:          # the model, not a small list
            step.now = {"key": "get", "at": done / total} if done < total else {}

    try:
        audio.ensure_ffmpeg_on_path()
        wav = str(work / "song.wav")
        audio.to_wav(job.recording, wav, 2 * 3600)
        if job.device == "mps":
            card.bias_in_a_second_step()
            check = lambda piece, device: sounds(best.filename, piece, str(work / "check" / device), models, progress, device)
            if not card.works(wav, str(work / "check"), [(best.filename, check, card.same_sound)], settings, hardware.apple_chip()):
                job.device = "cpu"
        with sf.SoundFile(wav) as song:
            for device in dict.fromkeys((job.device, "cpu")):
                try:
                    _work(state, job, song, work, models, progress, device)
                    break
                except Exception as e:
                    if not card.gave_up(e, device):
                        raise
                    log.warning("the graphics card could not take the voice out; the processor does it: %s", e)
        state.finish("split", "")
        state.finished = True
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _model():
    from .separate import model

    return model("best")


def _work(state, job: Job, song, work: Path, models: str, progress, device: str):
    import soundfile as sf

    from .separate import loaded

    look, left = str(work / "look.wav"), lambda: [i for i in job.wanted if not file_of(job.folder, i).exists()]
    if not left():
        return
    with loaded(_model().filename, str(work / "out"), models, progress, device) as split:
        rested = 0.0
        while rested < WAIT:
            state.check_stop()
            todo = left()
            if not todo:                              # the user can want another part a moment later: the model is still there
                time.sleep(IDLE)
                rested += IDLE
                continue
            rested, start = 0.0, todo[0] * STEP
            sf.write(look, read_part(song, start - EDGE, start + STEP + EDGE), song.samplerate, subtype="PCM_16")
            with Mix(look, split(look)) as mix:
                mix.write(job.folder, todo[0], start - EDGE)


def keep(folder: Path, song: str, tracks: dict[str, str], seconds: float) -> list[str]:
    """A conversion with Best quality: the minus one of the whole song. song, tracks: its files. -> the names of the pieces"""
    names = []
    with Mix(song, tracks) as mix:
        for i in range(int(np.ceil(seconds / STEP))):
            names.append(mix.write(folder, i).name)
    return names


class Mix:
    """The minus one of a separated sound. song: its file; tracks: {instrument: file}, with "vocals"."""

    def __init__(self, song: str, tracks: dict[str, str]):
        import soundfile as sf

        self.files = [sf.SoundFile(p) for p in (song, tracks["vocals"], *(p for k, p in tracks.items() if k != "vocals"))]
        self.gains = self._gains()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        for f in self.files:
            f.close()

    def _gains(self) -> np.ndarray:
        """audio-separator turns a track down when its peak is over 1. It then has a peak of exactly 1, and gets its level in the song back (least
        squares), else a soft copy of the voice stays."""
        tracks = len(self.files) - 1
        peaks, own, both = np.zeros(tracks), np.zeros((tracks, tracks)), np.zeros(tracks)
        for f in self.files:
            f.seek(0)
        while len((rows := [f.read(1 << 18, dtype="float32", always_2d=True) for f in self.files])[0]):
            n = min(map(len, rows))
            x, flat = rows[0][:n].ravel(), np.stack([r[:n].ravel() for r in rows[1:]])
            peaks = np.maximum(peaks, np.abs(flat).max(1, initial=0.0))
            own, both = own + flat @ flat.T, both + flat @ x
        out, down = np.ones(tracks), peaks > 0.9998
        if down.any():
            out[down] = np.clip(np.linalg.lstsq(own[np.ix_(down, down)], both[down] - own[np.ix_(down, ~down)].sum(1), rcond=None)[0], 1.0, 2.0)
        return out

    def write(self, folder, i: int, first: float = 0.0) -> Path:
        """Piece i of the song. first: where the song file starts in the song (s)"""
        a, b = i * STEP - JOIN - first, (i + 1) * STEP + JOIN - first
        x, voice, *others = [read_part(f, a, b) * g for f, g in zip(self.files, (1.0, *self.gains))]
        write_whole(file_of(folder, i), functools.partial(_store, (x - voice + sum(others)) / 2, self.files[0].samplerate))
        return file_of(folder, i)


def _store(x: np.ndarray, rate: int, path: str):
    """Ogg Vorbis, about 256 kbit/s"""
    import soundfile as sf

    with sf.SoundFile(path, "w", rate, x.shape[1], "VORBIS", format="OGG", compression_level=0.2) as f:
        for i in range(0, len(x), 1 << 16):           # more at one time crashes libvorbis
            f.write(np.clip(x[i: i + (1 << 16)], -1, 1))


# ---- a part of it, for the page ------------------------------------------------------------------------------------------

def joined(folder, start: float, end: float) -> tuple[np.ndarray, int]:
    """((samples, channels), samples a second) of the minus one from start to end. Silence where a piece is not there"""
    import soundfile as sf

    total = int(round(end * RATE)) - int(round(start * RATE))
    out, at0 = np.zeros((total, 2), np.float32), int(round(start * RATE))
    up = np.linspace(0, 1, int(2 * JOIN * RATE), dtype=np.float32)[:, None]
    for i in range(max(0, int((start - JOIN) // STEP)), int((end + JOIN) // STEP) + 1):
        if not file_of(folder, i).exists():
            continue
        x, _ = sf.read(file_of(folder, i), dtype="float32", always_2d=True)
        x = np.repeat(x, 2, 1) if x.shape[1] == 1 else x
        if i:
            x[: len(up)] *= up
        x[-len(up):] *= up[::-1]
        a = int(round((i * STEP - JOIN) * RATE)) - at0
        lo, hi = max(a, 0), min(a + len(x), total)
        if lo < hi:
            out[lo:hi] += x[lo - a: hi - a]
    return out, RATE


def _attacks(x: np.ndarray, rate: int) -> np.ndarray:
    """Where notes start, for each millisecond: how much louder it gets"""
    n, soft = rate // 1000, np.hanning(SOFT + 2)[1:-1]
    mono = np.diff(x.mean(1), prepend=0.0)[: len(x) // n * n]                         # the high tones say more about the time
    loud = np.log10(np.convolve((mono.reshape(-1, n) ** 2).mean(1), soft / soft.sum(), "same") + 1e-7)
    rise = np.maximum(0, loud[SOFT:] - loud[:-SOFT])
    return rise - rise.mean()


def _even(read, start: float, end: float) -> float:
    """The end of a loop, corrected by NEAR at most: the band must play beat 1 after the seam at the moment when it would play it there in the song."""
    (a, rate), (b, _) = read(start - 0.06, start + ALIKE), read(end - 0.06 - NEAR, end + ALIKE + NEAR)
    x, y = _attacks(a, rate), _attacks(b, rate)
    score = [float(x @ y[k: k + len(x)]) / (np.linalg.norm(x) * np.linalg.norm(y[k: k + len(x)]) + 1e-9) for k in range(len(y) - len(x) + 1)]
    k = int(np.argmax(score))
    return end + (k / 1000 - NEAR) if score[k] >= SURE else end


def part(read, start: float, end: float, loop: bool, like: tuple[float, float]) -> bytes:
    """The song from LEAD before start to end, as a WAV file. loop: it starts again after its end, and its last moment goes over into the moment
    before its start: so its first beat comes as in the song. like: as loud as the style where this part of the song has its usual loudness (a fill
    has the loudness of its Main, else the volume jumps between them). read(start, end): the sound."""
    from .yamaha import PIECE_LOUD, wav

    end = _even(read, start, end) if loop else end
    x, rate = read(start - LEAD, end)
    lead, hit = int(round(LEAD * rate)), int(round(HIT * rate))
    if loop and len(x) > 2 * lead:
        over = np.concatenate([np.linspace(0, 1, lead - hit, dtype=np.float32), np.ones(hit, np.float32)])[:, None]
        x[-lead:] = x[-lead:] * (1 - over) + x[:lead] * over
    usual = loudness(read(*like)[0], rate)
    return wav(x * 10 ** (min(balance.EACH + PIECE_LOUD - usual, 30.0) / 20), rate)


def loudness(x: np.ndarray, rate: int) -> float:
    """dB, all channels together, without the pauses"""
    n = rate // 5
    power = np.array([sum(10 ** (balance.measure(c, rate) / 10) for c in x[i: i + n].T) for i in range(0, max(1, len(x) - n + 1), n)])
    power = power[power > 1e-9]
    return float(10 * np.log10(power[power >= power.mean() / 10].mean())) if len(power) else -120.0


def together(paths: dict[str, str], start: float, end: float) -> tuple[np.ndarray, int]:
    """In the place of the minus one, when the model does not work on this computer: the separated instruments, as they are. paths: {instrument: file}"""
    import soundfile as sf

    out, rate = np.zeros((1, 1), np.float32), RATE
    for path in (p for k, p in paths.items() if k != "vocals"):
        with sf.SoundFile(path) as f:
            out, rate = out + read_part(f, start, end), f.samplerate
    return out, rate


class Maker:
    """The window's side: starts the process, tells it what the page needs, and says how far it is. make_run: as worker.ProcessRun."""

    def __init__(self, make_run):
        self.make_run, self.lock, self.run, self.job = make_run, threading.Lock(), None, None
        self.failed: set[str] = set()               # songs for which it did not work: the page then plays the separated instruments

    def want(self, recording: str, folder: str, wanted: list[int], device) -> dict:
        """-> {"getting": 0 to 1 while the model downloads (else None), "failed"}. device(): asked only when there is work."""
        left = [i for i in wanted if not file_of(folder, i).exists()]
        with self.lock:
            view = (self.run.read()[0] or {}) if self.run is not None else {}
            if self.run is not None and not self.run.alive:
                if view.get("error") or not view.get("finished"):
                    log.warning("the voice could not be taken out: %s", view.get("error") or "the process stopped")
                    self.failed.add(self.job.folder)
                self.run = None
            if left and folder not in self.failed:
                if self.run is not None and self.job.folder != folder:
                    self.run.end()
                    self.run = None
                if self.run is None:
                    self.job, view = Job(recording, folder, left, device()), {}
                    self.run = self.make_run(self.job)
                elif self.job.wanted != left:
                    self.job.wanted = left
                    self.run.tell("wanted", left)
            now = next((s["now"] for s in view.get("steps") or [] if s["key"] == "split"), {}) or {}
            return {"getting": now.get("at") if now.get("key") == "get" else None, "failed": folder in self.failed}

    def end(self):
        """A conversion starts, another song is open, or the window closes."""
        with self.lock:
            if self.run is not None:
                self.run.end()
                self.run = None
