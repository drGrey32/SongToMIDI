"""The six steps, one after another, writing everything the screen shows into a RunState."""
from __future__ import annotations

import functools
import logging
import os
import shutil
import tempfile
import time
import traceback
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np

from . import audio as A
from . import balance, bends, card, instruments, names, singer, sounds
from . import dynamics as D
from .live import LiveNotes, LiveSound
from .merge import FAMILIES, Part, build_midi, density, one_key_at_a_time, plan, stem_title
from .search import Song, clock
from .settings import Settings, cache_dir, models_folder, notes_rate
from .state import UNEXPECTED, RunState, Status, Stem, Stopped
from .system import RESULTS, WORK_PREFIX, free_bytes, memory_gb, replace_file, write_whole

log = logging.getLogger("songtomidi")

ENV_COLUMNS = 240         # loudness/density slices kept per track (the screen resamples to its width)
QUIET_STEM = 0.03          # a separated track this quiet next to the song has no real part in it (skip writing notes)
ROLL_MAX = 3000            # notes kept per track for the window's piano roll (the MIDI file keeps all of them)
MAX_SECONDS = 2 * 3600     # longer recordings need more memory and disk space than most computers have
LISTEN_MAX = 30 * 60       # no sound for the Yamaha screen from a longer recording: it takes 5 MB for each minute
LONG_SECONDS = 15 * 60     # from this length the window says that it takes long
COMBINE_RATE = "combine:cpu"
MEMORY_GB = (3.0, 0.26)    # what a long recording needs: PyTorch, the models and the sound, and the separation of each minute
VOICES_MIN = 0.18          # backing vocals quieter than this next to the Vocals track are the voices model's noise
# How far one track is at the start of each stage of the note writer (measured: the first one takes 93 % of the time)
STAGE_AT = (0.0, 0.92, 0.93, 0.96)
DRUMS_WORK = 0.15          # the Drums track needs only the drum model: this part of the work of another track, or less
SPREAD_MIN = 0.5           # the two channels of the Guitar track this different: maybe two guitars panned apart
SIDE_RATIO = 0.5           # a note is on both sides when the softer one has at least this part of the louder one (6 dB)
HARMONY = ("guitar", "piano", "other")
SILENT_RMS = 1e-4          # quieter than about -80 dB over the whole recording: silence (or nearly)
MAX_OTHER_COPIES = 3       # after a failed download: how many other copies of the same song to try


def length_problem(seconds: float) -> tuple[str, str] | None:
    """(message, what to do) when a recording of this length is too long, or too long for the memory of this computer."""
    cut = "Cut the recording into shorter parts with an audio program, then open each part."
    if seconds > MAX_SECONDS:
        return "This recording is longer than 2 hours. SongToMIDI accepts recordings of up to 2 hours.", cut
    need, have = MEMORY_GB[0] + MEMORY_GB[1] * seconds / 60, memory_gb()
    if seconds > LONG_SECONDS and have and need > have:
        return (f"This recording is {round(seconds / 60)} minutes long. It needs about {need:.0f} GB of memory, and this "
                f"computer has {have:.0f} GB.", cut)
    return None


def space_problem(folder, seconds: float, tracks: int, split: bool, more_mb: int = 0) -> tuple[str, str] | None:
    """(message, what to do) when the disk of the work folder has too little space for a conversion: the song and every
    instrument track as 44.1 kHz stereo WAV, room for the downloaded original, and more_mb. split: lead, backing, left and
    right guitar are 4 more tracks."""
    need = seconds * 44100 * 2 * 2 * (tracks + 2 + (4 if split and tracks else 0)) + 300e6 + more_mb * 1e6
    free = free_bytes(Path(folder))
    if free is None or free >= need:
        return None
    return (f"The disk is almost full. This conversion needs about {need / 1e9:.1f} GB, and the disk has "
            f"{free / 1e9:.1f} GB free.", "Delete files that you do not need (or empty the Recycle Bin), then try again.")


def roll_of(parts) -> np.ndarray:
    """(N, 3) onset, offset, pitch of the notes in `parts` (Part objects or note arrays), thinned to ROLL_MAX."""
    arrays = [np.asarray(getattr(p, "notes", p), np.float64) for p in parts]
    arrays = [a[:, :3] for a in arrays if a.ndim == 2 and len(a)]
    if not arrays:
        return np.zeros((0, 3), np.float64)
    notes = np.concatenate(arrays)
    if len(notes) > ROLL_MAX:
        notes = notes[np.linspace(0, len(notes) - 1, ROLL_MAX).astype(int)]
    return notes


@dataclass
class Options:
    song: Song
    quality: str                     # "best", "balanced", "fast", "none"
    out_dir: Path | None             # the terminal version saves its files here; None: the window, where the user saves later (_keep)
    file_name: str                   # "Artist - Title.mid"
    keep: str = "midi"               # the terminal version: "midi", "mp3" (MIDI + MP3) or "all" (MIDI + MP3 + instrument tracks)
    clean_up: bool = True
    split: bool = True               # split instruments into parts (lead/backing vocals, left/right guitar, melody/chords)
    device: str = "cpu"
    style: bool = True               # also find the sections, for the keyboard style page of the window


class FriendlyError(Exception):
    def __init__(self, message: str, hint: str = "", code: str = ""):
        super().__init__(message)
        self.hint, self.code = hint, code


def _work_folder() -> Path:
    """A new work folder. The process id in the name tells the next start whether this folder still belongs to a
    running conversion."""
    try:
        return Path(tempfile.mkdtemp(prefix=f"{WORK_PREFIX}{os.getpid()}-", dir=cache_dir()))
    except OSError as e:
        log.error("could not make a work folder: %s", e)
        if getattr(e, "errno", None) == 28:
            raise FriendlyError("The disk is full.", "Free up some space (a few GB) and try again.") from e
        raise FriendlyError("SongToMIDI could not make a work folder on this computer.",
                            "Restart the computer, then try again. If the problem stays, make some free space on "
                            "the disk.") from e


def run(state: RunState, opts: Options, settings: Settings):
    """Runs every step. Errors end up in state.error (in plain words) and in the log file."""
    work: Path | None = None
    try:
        if opts.out_dir is not None:
            settings.last_output_dir = opts.out_dir
            _save_settings(settings)
        work = _work_folder()
        log.info("work folder %s, options %s", work, opts)
        A.ensure_ffmpeg_on_path()
        _find(state, opts)
        wav = _download(state, opts, work)
        state.check_stop()
        stems = _split(state, opts, wav, work, settings)
        state.check_stop()
        fade = functools.cache(lambda: _find_fade(state, wav))
        parts = _notes(state, opts, stems, settings, fade)
        state.check_stop()
        fading = D.played(fade(), [np.asarray(p.notes, np.float64) for each in parts.values() for p in each])
        with Beside(state, opts, stems, wav, work) as beside:
            pm = _combine(state, opts, parts, settings, fading, stems, beside)
            state.check_stop()
            _save(state, opts, pm, stems, beside)
        _save_settings(settings)      # the speeds that this run measured
        state.finished = True
    except Stopped:
        log.info("stopped by the user")
        _mark_stopped(state)
    except FriendlyError as e:
        if state.stop_requested:     # a download or a model that was cut off by the stop
            _mark_stopped(state)
            return
        log.error("%s\n%s", e, traceback.format_exc())
        state.fail(str(e), e.hint, e.code)
    except Exception as e:  # noqa: BLE001
        if state.stop_requested:
            _mark_stopped(state)
            return
        log.error("unexpected: %s\n%s", e, traceback.format_exc())
        msg, hint = _explain(e)
        state.fail(msg, hint)
    finally:
        if work is not None:
            shutil.rmtree(work, ignore_errors=True)


def _save_settings(settings: Settings):
    try:
        settings.save()
    except OSError as e:              # no failure of the conversion
        log.warning("could not save the settings: %s", e)


def _mark_stopped(state: RunState):
    with state.lock:
        for s in state.steps:
            if s.status == Status.ACTIVE:
                s.status, s.ended = Status.WAITING, time.monotonic()
        state.stopped = True


def _explain(e: Exception) -> tuple[str, str]:
    text = f"{type(e).__name__}: {e}"
    low = text.lower()
    if "out of memory" in low and any(w in low for w in ("cuda", "gpu", "mps", "hip")):
        return ("The graphics card ran out of memory.",
                "Close other programs that use the graphics card (games, video editors), or pick “Medium quality”.")
    if isinstance(e, MemoryError) or any(w in low for w in ("out of memory", "not enough memory", "allocate memory",
                                                            "memoryerror", "cannot allocate")):
        return ("The computer ran out of memory.",
                "Close other programs, choose “Quick”, or use a shorter song.")
    if "certificate" in low:
        return ("SongToMIDI could not check the security certificate of the website.",
                "This happens on some company or school networks. Try again on another network, or ask your IT team.")
    if "no space left" in low or "errno 28" in low:
        return "The disk is full.", "Free up some space (a few GB) and try again."
    if any(w in low for w in ("connection", "timed out", "getaddrinfo", "network", "ssl", "http error")):
        return "The internet connection dropped.", "Check that the computer is online, then try again."
    if isinstance(e, PermissionError) or "permission denied" in low or "access is denied" in low:
        return ("The system or another program did not let SongToMIDI use a file.",
                "Close programs that can use the file (a music player, a cloud folder), then try again.")
    return UNEXPECTED


# ---- 1. find ---------------------------------------------------------------------------------------------------------

def _find(state: RunState, opts: Options):
    s = opts.song
    state.start("find")
    where = "your computer" if s.path else (s.source or "YouTube Music")
    state.finish("find", f"“{s.title}”" + (f" by {s.artist}" if s.artist else "") + f" ({s.length or '?'}) from {where}")


# ---- 2. download -----------------------------------------------------------------------------------------------------

def _download(state: RunState, opts: Options, work: Path) -> str:
    """The song as a WAV file in the work folder."""
    s = opts.song
    step, wav = state.step("download"), str(work / "song.wav")
    want_mp3 = opts.keep in ("mp3", "all")
    if s.path:
        state.start("download", phase="Reading your audio file")
        step.now = {"key": "file"}
        original = s.path
        summary = f"Opened {os.path.basename(original)}"
    else:
        state.start("download", phase="Downloading the best-quality audio")
        step.now = {"key": "song"}

        def progress(done, total, speed):
            state.check_stop()
            step.progress = (done / total * 0.8) if total else None
            step.now = {"key": "song", "at": min(1.0, done / total) if total else None}
            parts = [f"{done / 1e6:.1f} MB" + (f" of {total / 1e6:.1f} MB" if total else "")]
            if speed:
                parts.append(f"{speed / 1e6:.1f} MB/s")
            step.detail = " · ".join(parts)

        got, used, note = _download_some_copy(state, s, work, progress, wav)
        if used is not s:            # the Done view says where the song came from
            state.add_note(f"The chosen recording could not be downloaded, so SongToMIDI used another copy of the song: "
                           f"“{used.title}”" + (f" by {used.artist}" if used.artist else "")
                           + f" from {used.source or 'the internet'}.")
        original = got.path
        quality = f"{got.kbps:.0f} kbps {got.codec.split('.')[0]}" if got.kbps else (got.codec or "best available")
        step.progress, step.detail = 0.8, f"source: {quality}"
        summary = f"Downloaded the best audio ({quality})" + note

    state.original = original
    step.phase, step.sub, step.now = "Getting the audio ready for the next step", 2, {"key": "ready"}
    step.progress = 0.85 if step.progress is not None else None
    try:
        seconds = _to_wav(original, wav) if s.path else A.wav_seconds(wav)
    except Exception as e:
        log.warning("could not read %s as audio: %s", original, e)
        if "no space left" in str(e).lower():
            raise                       # not the fault of the file (_explain)
        raise FriendlyError("This file could not be read as audio.", "Try a different file (MP3, WAV, FLAC or M4A).") from e
    if s.path and _is_part(seconds, s.seconds):
        state.add_note(f"This file is damaged: SongToMIDI could read only {clock(seconds)} of {clock(s.seconds)}.")
    problem = length_problem(seconds)
    if problem:
        raise FriendlyError(*problem)
    if seconds < 1:
        raise FriendlyError("This file has no sound in it.", "Try a different file.")
    state.check_stop()
    x, rate = A.read_mono(wav)
    state.song_seconds = len(x) / rate
    state.song_rms = A.rms(x)
    if state.song_rms < SILENT_RMS:
        raise FriendlyError("This recording is silent, so it has no notes to write down.",
                            "Check that the correct file or song was chosen, then try again.")
    env = A.envelope(x, ENV_COLUMNS)
    del x
    state.song_env_scale = max(1e-9, float(np.percentile(env, 99)))
    state.song_envelope = np.clip(env / state.song_env_scale, 0, 1)

    if want_mp3:                     # "MIDI file and the song as MP3": an MP3 that cannot be made is no failure
        if s.path and original.lower().endswith(".mp3"):
            state.extra_mp3 = original
        else:
            step.phase, step.progress = "Making a high-quality MP3 (320 kbps)", 0.9 if step.progress is not None else None
            step.now = {"key": "mp3"}
            mp3 = str(work / "song.mp3")
            try:
                A.to_mp3(original, mp3, {"title": s.title, "artist": s.artist, "album": s.album})
                state.extra_mp3 = mp3
                summary += " and made a 320 kbps MP3"
            except Exception as e:  # noqa: BLE001
                log.warning("could not make the MP3: %s", e)
                state.add_note("The MP3 file could not be made.")
    state.check_stop()
    _get_note_writer(state)
    state.finish("download", f"{summary} · {clock(state.song_seconds)} long")
    return wav


def _get_note_writer(state: RunState):
    """The note writer's files (about 110 MB, a one-time download) must be on this computer before the long
    separation starts: a failed download then costs seconds, not the whole separation."""
    from .notes import DOWNLOAD_MB, prepare_weights, weights_missing

    step = state.step("download")
    if weights_missing():
        step.phase, step.progress = f"Getting the note writer (one-time download, about {DOWNLOAD_MB} MB)", None
        step.now = {"key": "writer"}

        def on_file(i, n):
            state.check_stop()
            step.detail = f"file {i + 1} of {n}"
            step.now = {"key": "writer", "at": i / n}
    else:
        on_file = None
    try:
        prepare_weights(on_file)
    except Stopped:
        raise
    except Exception as e:
        if state.stop_requested:
            raise Stopped() from e
        log.error("could not get the note writer: %s", e)
        raise FriendlyError(f"SongToMIDI could not download the note writer (a one-time download of about "
                            f"{DOWNLOAD_MB} MB).",
                            "Check the internet connection, then try again. Some company and school networks block "
                            "the website huggingface.co: then try again on another network.") from e
    finally:
        step.detail = ""


def _to_wav(original: str, wav: str) -> float:
    """-> the length of the WAV file (s)."""
    # one second more than the limit is enough to know that a recording is too long, and keeps the disk free
    A.to_wav(original, wav, max_seconds=MAX_SECONDS + 1)
    if A.upside_down(wav):
        A.turn_right_side(wav)
    return A.wav_seconds(wav)


def _is_part(seconds: float, whole: float | None) -> bool:
    """The end of the recording is missing."""
    return bool(whole) and whole <= MAX_SECONDS and seconds < whole - max(3.0, 0.03 * whole)


def _download_some_copy(state: RunState, s: Song, work: Path, progress, wav: str):
    """Download the chosen recording, and make the WAV file of it. When that does not work (YouTube blocks it, it was removed, it is not available
    in this country, a part of it is missing), download the same song from another copy: YouTube Music, YouTube, then SoundCloud. Only copies
    with the same title, artist and length (within 3 %) are used. Returns (Downloaded, the Song used, a note)."""
    from .download import PROBLEMS, Incomplete, download, problem

    step = state.step("download")

    def get(song: Song, name: str):
        got = download(song.url, str(work), progress, name=name)
        step.now = {"key": "ready"}
        seconds = _to_wav(got.path, wav)
        if _is_part(seconds, got.seconds or song.seconds):
            raise Incomplete(f"{seconds:.0f} s of {got.seconds or song.seconds:.0f} s")
        return got

    for again in (False, True):
        try:
            return get(s, "original-again" if again else "original"), s, ""
        except Stopped:
            raise
        except Exception as e:
            first = problem(e)
            log.warning("download failed (%s): %s", first, e)
            state.check_stop()
            if first in ("part", "other") and not again:            # a new answer of the website has new addresses for the sound
                continue
            if first in ("network", "disk") or not s.title:
                msg, hint = PROBLEMS[first]
                raise FriendlyError(msg, hint) from e
            details = str(e)
            break
    step.phase, step.detail, step.progress = "Looking for another copy of the song", "", None
    step.now = {}
    try:
        from .search import Searcher

        others = Searcher().match(s.title, s.artist, s.seconds or state.song_seconds or None,
                                  exclude={s.url}, wide=True)[:MAX_OTHER_COPIES]
    except Exception as e:  # noqa: BLE001
        log.info("no other copy: %s", e)
        others = []
    kinds = [first]
    for n, other in enumerate(others, 1):
        state.check_stop()
        where = other.source or "the internet"
        step.phase = f"Downloading another copy of the song from {where}"
        log.info("trying another copy: %s (%s)", other.label, other.url)
        try:
            got = get(other, f"original-{n}")
        except Stopped:
            raise
        except Exception as e:  # noqa: BLE001
            kinds.append(problem(e))
            log.warning("the other copy did not download either (%s): %s", kinds[-1], e)
            if kinds[-1] in ("network", "disk"):
                break
            continue
        return got, other, f" (from {where}: the first copy was not available)"
    worst = next((k for k in ("disk", "network") if k in kinds), first)
    msg, hint = PROBLEMS[worst]
    log.warning("no copy could be downloaded; the first problem: %s", details[:500])
    raise FriendlyError(msg, hint, "downloader" if worst in ("blocked", "gone", "region", "other") else "")


# ---- 3. split --------------------------------------------------------------------------------------------------------

class _Model:
    """What audio-separator reports about one separation model, as words for the step: its one-time download, then its
    progress bars. A model can go through the song two times, with a bar from 0 to the end each time: `turn` counts them.
    keys: what runs, for the window (Step.now), while the model downloads and while it loads. now: more for Step.now."""

    def __init__(self, step, name: str, download: bool, keys: tuple[str, str], now: dict):
        self.step, self.name, self.download, self.keys, self.now = step, name, download, keys, now
        self.started: float | None = None        # the download
        self.turns, self.last = 0, None
        self.show(download)

    def show(self, downloads: bool, at: float | None = None):
        self.step.phase = (f"Getting the {self.name} model (one-time download)" if downloads else f"Loading the {self.name} model")
        self.step.detail = ""
        self.step.now = {"key": self.keys[0] if downloads else self.keys[1], **({"at": at} if downloads else {}), **self.now}

    def downloads(self, done: float, total: float | None) -> float | None:
        """Show how far the download is. -> 0 to 1; None when that is not known, or when it is ready."""
        if total < 1e6 if total else not self.download:      # a small list or settings file, not the model
            return None
        if total and done >= total:
            self.show(False)
            return None
        self.started = self.started or time.monotonic()
        at = min(1.0, done / total) if total else None
        self.show(True, at)
        self.step.detail = f"{done / 1e6:.0f} MB" + (f" of {total / 1e6:.0f} MB" if total else "")
        return at

    def turn(self, done: float) -> int:
        """How many progress bars are complete: a bar that starts again is the next one."""
        if self.last is not None and done < self.last:
            self.turns += 1
        self.last = done
        return self.turns


def _check_card(state: RunState, opts: Options, wav: str, work: Path, settings: Settings, models: list):
    """An Apple chip: when its graphics part does not give the same results as the processor, the processor does all the work (card.py).
    models: the separation models that this song needs."""
    from . import hardware
    from .notes import NoteWriter
    from .separate import needs_download, sounds

    step, models_dir = state.step("split"), models_folder()

    def separation(m):
        def run(piece: str, device: str):
            now = _Model(step, "separation", needs_download(m, models_dir), ("model" if m is models[0] else "voices-model", "check"), {})

            def progress(kind, done, total):
                state.check_stop()
                if kind == "download":
                    now.downloads(done, total)
            return sounds(m.filename, piece, str(work / "check" / device), models_dir, progress, device)
        return m.filename, run, card.same_sound

    def writer(piece: str, device: str):
        state.check_stop()
        step.now, step.phase = {"key": "check"}, "Checking the graphics part of this Mac"
        w = NoteWriter(device, lambda _: state.check_stop())
        try:
            return np.concatenate([np.zeros((0, 4)), *(t.notes for t in w.transcribe(piece).tracks)])
        finally:
            w.free()

    card.bias_in_a_second_step()
    state.start("split")
    step.progress = 0.0
    try:
        right = card.works(wav, str(work / "check"), [*map(separation, models), ("note writer", writer, card.same_notes)], settings,
                           hardware.apple_chip())
    except Stopped:
        raise
    except Exception:
        if state.stop_requested:
            raise
        log.warning("the graphics part could not be checked", exc_info=True)       # the processor is always correct
        opts.device = "cpu"
        return
    _save_settings(settings)
    if not right:
        opts.device = "cpu"
        state.add_note(card.WRONG)


def _split(state: RunState, opts: Options, wav: str, work: Path, settings: Settings) -> dict[str, str]:
    from .notes import out_of_memory
    from .separate import first_use_seconds, model, needs_download, passes, separate, voices_model

    choice, split = model(opts.quality), opts.split              # the user can change this setting during the step: it counts from the next step on
    secs = state.song_seconds or 180
    voices = voices_model(choice) if split and "vocals" in choice.stems else None
    if opts.device == "mps":
        _check_card(state, opts, wav, work, settings, [m for m in (choice, voices) if m and m.filename])
    if choice.filename is None:
        state.stems["song"] = Stem("song", wav, state.song_envelope, 1.0)
        state.stem_order = ["song"]
        state.skip("split", "Skipped: the whole song goes to the note writer at once")
        return {"song": wav}

    problem = space_problem(work, secs, len(choice.stems), split)
    if problem:
        raise FriendlyError(*problem)
    for k in choice.stems:
        state.stems[k] = Stem(k)
    state.stem_order = list(choice.stems)
    rate_key = f"split:{choice.key}:{opts.device}"
    estimate = settings.estimate("split", rate_key, secs)
    models_dir = models_folder()
    first_time = needs_download(choice, models_dir)
    voices_estimate = (settings.estimate("split", f"voices:{choice.key}:{opts.device}", secs)
                       + first_use_seconds(voices, models_dir)) if voices else 0.0
    main_estimate = estimate + first_use_seconds(choice, models_dir)
    main_share = main_estimate / max(1e-9, main_estimate + voices_estimate)     # of the step's progress bar
    state.start("split", main_estimate + voices_estimate)
    step = state.step("split")
    more = {"then": "voices"} if voices else {}      # what comes after this in the same step, for "Next"
    now = _Model(step, "separation", first_time, ("model", "load"), {})
    live = LiveSound(state, state.song_envelope, secs)
    t_work, base = [None], [0.0]
    total_passes = passes(choice)        # the bar on the screen goes from 0 to 100 % once and never jumps back

    def progress(kind, done, total):
        state.check_stop()
        if kind == "download":
            got = now.downloads(done, total)
            took = time.monotonic() - now.started if got else 0.0
            if got and got > 0.02 and took > 2 and total > 5e6:      # the real speed of this connection
                left = took * (1 - got) / got + estimate + voices_estimate
                step.left = (left, time.monotonic())
                step.progress = max(step.progress or 0.0, 0.95 * main_share * took / (took + left))
            return
        if t_work[0] is None:
            t_work[0], base[0] = time.monotonic(), min(step.fraction(), 0.9 * main_share)
            step.progress = base[0]              # from here on it is measured; the bar never goes back
            step.left = None if now.started is None else (estimate + voices_estimate, time.monotonic())
        step.phase = "Listening and pulling the instruments apart"
        if total:
            turn = now.turn(done)
            whole = max(total_passes, turn + 1)
            fraction = min(1.0, (turn + done / total) / whole)
            step.progress = max(step.progress or 0.0, base[0] + fraction * (main_share - base[0]))
            step.now = {"key": "listen", "at": done / total, "pass": turn + 1, **more}
            if fraction > 0.04:
                step.left = ((time.monotonic() - t_work[0]) * (1 - fraction) / fraction + voices_estimate,
                             time.monotonic())
            step.detail = f"listening at {clock(secs * fraction)} of {clock(secs)}"
            if fraction >= 1:                                # the model is done; its tracks go to the disk
                step.phase, step.detail, step.now = "Saving the instrument tracks", "", {"key": "tracks", **more}

    def run_on(device):
        return separate(wav, str(work / "stems"), choice, models_dir, progress, device=device, on_sound=live.add)

    t0 = time.monotonic()
    device = opts.device
    try:
        try:
            stems = run_on(device)
        except Exception as e:
            if not card.gave_up(e, device):
                raise
            # The graphics card has too little free memory for this song, or it stopped: do it again on the
            # processor. It is slower, but the song gets done.
            log.warning("the graphics card could not separate the song; separating on the processor: %s", e)
            state.check_stop()
            shutil.rmtree(work / "stems", ignore_errors=True)
            now.turns, now.last = 0, None
            more["slow"] = True
            step.progress, step.left, step.now, t_work[0] = None, None, {"key": "load", "slow": True}, None
            step.phase = "Separating on the processor (slower): the graphics card is full or does not answer"
            device = "cpu"
            stems = run_on(device)
    except Stopped:
        raise
    except Exception as e:
        if state.stop_requested:
            raise Stopped() from e
        text = str(e).lower()
        if out_of_memory(e):
            raise FriendlyError("The computer ran out of memory while separating the instruments.",
                                "Close other programs, then try again, or choose “Quick”.") from e
        if first_time and ("download" in text or "http" in text or (isinstance(e, OSError) and "url" in text)):
            log.error("could not download the separation model: %s", e)
            raise FriendlyError("SongToMIDI could not download the separation model (a one-time download).",
                                "Check the internet connection, then try again. Or choose another quality.") from e
        raise
    if device != opts.device:
        state.add_note("The graphics card was full or did not answer, so SongToMIDI separated the song on the processor.")
    else:                              # a run that moved to the processor says nothing about the card's speed
        settings.learn_rate(rate_key, time.monotonic() - (t_work[0] or t0), secs)

    step.phase, step.detail, step.now = "Measuring each instrument", "", {"key": "measure", **more}
    mix_rms = state.song_rms or 1e-9
    found = []

    def measured(path: str) -> tuple[float, np.ndarray, np.ndarray]:
        x, rate = A.read_mono(path)
        return min(1.0, A.rms(x) / mix_rms), _picture(state, x), A.piece_rms(x, rate)

    with ThreadPoolExecutor(3 if secs <= LISTEN_MAX else 1) as pool:             # each one is in the memory for that time
        rows = list(pool.map(measured, stems.values()))
    alone = _alone([level for _, _, level in rows], mix_rms)
    for (k, path), (presence, picture, _), on_its_own in zip(stems.items(), rows, alone):
        st = state.stems.get(k) or Stem(k)
        st.path, st.presence, st.envelope = path, presence, picture
        if st.presence < QUIET_STEM and not on_its_own:
            st.skipped_reason = "almost silent: this song has no real part for it"
        else:
            found.append(stem_title(k))
        state.stems[k] = st
        if k not in state.stem_order:
            state.stem_order.append(k)
    for k in list(state.stem_order):
        if k not in stems:
            state.stem_order.remove(k)
            state.stems.pop(k, None)
    split_into = _split_parts(state, choice, work, settings, device, main_share) if split else []
    state.finish("split", f"Separated {len(stems)} tracks; heard {', '.join(found) or 'nothing clear'}"
                 + (f"; split {' and '.join(split_into)}" if split_into else ""))
    return stems


# an instrument that has this part of the sound for so many seconds is in the song, also when it is silent after that
ALONE_S, ALONE_SHARE = 3, 0.3


def _alone(levels: list[np.ndarray], mix_rms: float) -> list[bool]:
    """For each track: it is a clear part of the song for some seconds, for example a piano that plays only the intro. levels: RMS of each second."""
    n = min(map(len, levels), default=0)
    power = np.array([x[:n] ** 2 for x in levels])
    whole = power.sum(0)
    heard = whole > (0.05 * mix_rms) ** 2                       # not the noise before and after the song
    return [int(np.sum(heard & (row >= ALONE_SHARE * whole))) >= ALONE_S for row in power]


def _picture(state: RunState, x: np.ndarray) -> np.ndarray:
    """The loudness of a track over time, in the scale of the song's own picture: a quiet instrument also looks quiet."""
    return np.clip(A.envelope(x, ENV_COLUMNS) / max(1e-9, state.song_env_scale), 0, 1)


def _open_parts(state: RunState, st: Stem, subs: list[tuple[str, str]]):
    """The track is split: each part gets a lane of its own in the window, with its own sound."""
    parts = [Stem(f"{st.key}/{group}", path, _picture(state, A.read_mono(path)[0])) for group, path in subs]
    st.subs, st.parts = subs, parts


def _split_parts(state: RunState, choice, work: Path, settings: Settings, device: str, main_share: float) -> list[str]:
    """"Split instruments into parts": the Vocals track into lead and backing vocals (a second separation), the
    Guitar track into the left and the right guitar (its two channels, when they hold different sounds). Each split is
    extra: when it cannot be made, the track stays one part. -> what was split ("lead and backing vocals", ...)."""
    from .separate import bars_before, first_use_seconds, needs_download, split_voices, voices_model

    step = state.step("split")
    secs = state.song_seconds or 180
    done: list[str] = []
    guitar = state.stems.get("guitar")
    if guitar and guitar.path and not guitar.skipped_reason:            # first: it takes some seconds, and the vocals some minutes
        (work / "sides").mkdir(exist_ok=True)
        left, right = str(work / "sides" / "guitar_left.wav"), str(work / "sides" / "guitar_right.wav")

        def on_share(share):
            state.check_stop()
            step.now = {"key": "sides", "stem": "guitar", "at": share}

        try:
            step.phase, step.detail = "Splitting the left and the right guitar", ""
            on_share(0.0)
            spread = A.split_sides(guitar.path, left, right, on_share)
            log.info("guitar stereo spread: %.2f", spread)
            if spread >= SPREAD_MIN:
                _open_parts(state, guitar, [("left", left), ("right", right)])
                done.append("the left and right guitar")
        except Stopped:
            raise
        except Exception as e:  # noqa: BLE001
            log.warning("could not split the guitar channels: %s", e)
    vocals = state.stems.get("vocals")
    voices = voices_model(choice)
    if voices and vocals and vocals.path and not vocals.skipped_reason:
        models_dir = models_folder()
        first = needs_download(voices, models_dir)
        rate_key = f"voices:{choice.key}:{device}"
        now = _Model(step, "voices", first, ("voices-model", "load-voices"), {"stem": "vocals"})
        step.left = (settings.estimate("split", rate_key, secs) + first_use_seconds(voices, models_dir), time.monotonic())
        t_work, t_bar, short, slow = [None], [None], bars_before(voices), {}

        def progress(kind, n, total):
            state.check_stop()
            if kind == "download":
                now.downloads(n, total)
                return
            t_work[0] = t_work[0] or time.monotonic()
            step.phase, step.detail = "Splitting lead and backing vocals", ""
            if kind == "look":
                step.now = {"key": "voices", "at": None, "stem": "vocals", **slow}
            elif total:
                if now.turn(n) < short:
                    step.now = {"key": "voices", "at": None, "stem": "vocals", **slow}
                    return
                t_bar[0] = t_bar[0] or time.monotonic()
                fraction = min(1.0, n / total)
                step.progress = max(step.progress or 0.0, main_share + (1 - main_share) * fraction * 0.95)
                step.now = {"key": "voices", "at": fraction, "stem": "vocals", **slow}
                if fraction > 0.04:
                    step.left = ((time.monotonic() - t_bar[0]) * (1 - fraction) / fraction, time.monotonic())

        try:
            try:
                found = split_voices(vocals.path, str(work / "voices"), choice, models_dir, progress, device, VOICES_MIN)
                if t_work[0] is not None and found:
                    settings.learn_rate(rate_key, time.monotonic() - t_work[0], secs)
            except Exception as e:
                if not card.gave_up(e, device):
                    raise
                log.warning("the graphics card gave up on the voices; the processor splits them: %s", e)
                now.turns, now.last = 0, None
                t_work[0] = t_bar[0] = step.left = None
                slow["slow"] = True
                found = split_voices(vocals.path, str(work / "voices"), choice, models_dir, progress, "cpu", VOICES_MIN)
                state.add_note("The graphics card was full or did not answer, so SongToMIDI split the vocals on the processor.")
            share = 0.0
            if found:
                whole = vocals.presence * state.song_rms if vocals.presence and state.song_rms else A.rms(A.read_mono(vocals.path)[0])
                share = A.rms(A.read_mono(found[1])[0]) / max(1e-9, whole)
                log.info("backing vocals: %.2f of the Vocals track", share)
            if share >= VOICES_MIN:
                _open_parts(state, vocals, list(zip(("lead", "backing"), found)))
                done.append("lead and backing vocals")
            vocals.one_singer = share < VOICES_MIN
        except Stopped:
            raise
        except Exception as e:
            if state.stop_requested:
                raise Stopped() from e
            log.warning("could not split the lead and backing vocals: %s\n%s", e, traceback.format_exc())
            state.add_note("SongToMIDI could not download the voices model, so the lead and backing vocals are one part."
                           if needs_download(voices, models_dir) else "SongToMIDI could not split the lead and backing vocals, so they are one part.")
            shutil.rmtree(work / "voices", ignore_errors=True)
    return done


# ---- 4. notes --------------------------------------------------------------------------------------------------------

def _find_fade(state: RunState, wav: str):
    """The fade-out at the end of the song (dynamics.find_fade), or None. It is measured on the instrument tracks
    without the Vocals track (dynamics.mix_levels), or on the song when it was not separated. It only helps: when it
    fails, there is none."""
    try:
        tracks = [st.path for k, st in state.stems.items()
                  if k not in ("vocals", "song") and st.path and not st.skipped_reason]
        return D.find_fade(D.mix_levels(tracks) if tracks else D.piece_levels(wav))
    except Exception as e:  # noqa: BLE001
        log.warning("could not look for a fade-out: %s", e)
        return None


@dataclass
class _Pass:
    """What the note writer listens to in one go, and who gets the notes. lanes: (instrument, part of a split instrument). deal(notes, program):
    which notes go to each lane, one mask for each; program: the General MIDI number of their instrument, None for the first draft, which has no names
    yet. deal None: there is one lane. drums: only the drum hits count."""
    path: str
    lanes: list[tuple[str, str]]
    deal: Callable[[np.ndarray, int | None], list[np.ndarray]] | None = None
    drums: bool = False

    @property
    def stems(self) -> list[str]:
        return list(dict.fromkeys(k for k, _ in self.lanes))

    def share(self, notes: np.ndarray, program: int | None) -> list[tuple[tuple[str, str], np.ndarray]]:
        """The notes of each lane."""
        masks = self.deal(notes, program) if self.deal and len(notes) else [np.ones(len(notes), bool)] * len(self.lanes)
        return [(lane, notes[mask]) for lane, mask in zip(self.lanes, masks)]


def _passes(state: RunState, opts: Options, stems: dict[str, str], todo: list[str]) -> tuple[list[_Pass], A.PitchLevels]:
    """The passes of the note writer, and the levels that deal the notes out (close them at the end).

    A guitar track with a left and a right guitar is one pass, not two: the notes are as exact, and it is half of the work. Each note goes to the
    side where it sounds, or to both. The guitar, the piano and the other instruments of Medium quality are one pass too, because that model puts one
    instrument into two or three of these tracks: the names that the note writer gives say who plays (EXPERTS, How exact is the result)."""
    guitar = state.stems.get("guitar")
    sides = [("guitar", group) for group, _ in guitar.subs] if guitar and "guitar" in todo else []
    band = [k for k in HARMONY if k in todo] if opts.quality == "balanced" else []
    try:
        together = str(Path(stems[band[0]]).with_name("band.wav")) if len(band) > 1 else ""
        if together:
            A.add_up([stems[k] for k in band], together)
    except Exception as e:  # noqa: BLE001  (a track that cannot be read must not cost the others)
        log.warning("could not join the tracks; the note writer hears each one alone: %s", e)
        together = ""
    band = band if together else []
    levels = A.PitchLevels({**{(k, ""): stems[k] for k in band}, **{("guitar", group): path for group, path in (guitar.subs if sides else [])}})
    lanes = [lane for k in band for lane in (sides if k == "guitar" and sides else [(k, "")])]

    def loud(notes, where) -> np.ndarray:
        """(notes, lanes): how loud each note is in the sound of each lane"""
        return np.array([[levels(k, group, on, int(pitch)) or 0.0 for k, group in where] for on, _, pitch in notes[:, :3]])

    def by_side(notes, _program=None) -> list[np.ndarray]:
        x = loud(notes, sides)
        return list((x >= SIDE_RATIO * x.max(1, keepdims=True)).T)

    def by_name(notes, program) -> list[np.ndarray]:
        if program is None:                                   # the draft: the track that has most of its sound
            who = np.array(band)[loud(notes, [(k, "") for k in band]).argmax(1)]
        else:                                                 # a "bass" outside the Bass track is the low strings of the guitar
            family = next((k for k in ("guitar", "piano", "bass") if program in FAMILIES[k][0]), "other")
            named = "guitar" if family == "bass" else family
            who = np.full(len(notes), named if named in band else "other" if "other" in band else band[0])
        side = dict(zip(sides, by_side(notes))) if sides else {}
        return [(who == k) & side.get((k, group), True) for k, group in lanes]

    out = []
    for k in todo:
        if k in band:
            state.stems[k].heard_in = together
            if k == band[0]:
                out.append(_Pass(together, lanes, by_name))
        elif k == "guitar" and sides:
            out.append(_Pass(stems[k], sides, by_side))
        else:
            drums = k == "drums" and opts.clean_up            # merge.plan: drum hits from the Drums track only, and only drum hits from it
            out += [_Pass(path, [(k, group)], drums=drums) for group, path in state.stems[k].subs or [("", stems[k])]]
    return out, levels


def _notes(state: RunState, opts: Options, stems: dict[str, str], settings: Settings, fade=None) -> dict[str, list[Part]]:
    """fade: the song's fade-out, or a function that finds it (it reads each track, so the step starts first)."""
    secs = state.song_seconds or 180
    todo = [k for k in state.stem_order if k in stems and not state.stems[k].skipped_reason]
    if not todo:
        raise FriendlyError("SongToMIDI found no instruments in this recording, so it has no notes to write down.",
                            "Check that the correct file or song was chosen. A recording with very quiet music can "
                            "also cause this.")
    rate_key = notes_rate(opts.device)
    per_pass = settings.rate(rate_key) * secs + 2
    passes, levels = _passes(state, opts, stems, todo)
    weight = [DRUMS_WORK if p.drums else 1 for p in passes]
    state.start("notes", settings.estimate("notes", rate_key, secs, sum(weight)), phase="Loading the note writer")
    step = state.step("notes")
    step.now, step.progress = {"key": "load-writer"}, 0.0          # the bar starts with the first track
    for k in todo:
        state.stems[k].estimate = per_pass * sum(w for p, w in zip(passes, weight) if k in p.stems)
    from .notes import NoteWriter, out_of_memory

    if callable(fade):
        fade = fade()

    turn = {"pass": None, "i": 0}                # the pass that runs, and its number
    far, drafts = [0.0], []                      # how far it is, 0 to 1; the first draft of each lane

    def lanes(k: str, group: str) -> list[Stem]:
        """The lanes in the window that show this part: its instrument, and its own when the instrument is split."""
        return [state.stems[k], *(part for part in state.stems[k].parts if part.key == f"{k}/{group}")]

    def reached(x: float, stage: int, at: float | None):
        far[0] = x
        for k in turn["pass"].stems:
            mine = [i for i, p in enumerate(passes) if k in p.stems]
            state.stems[k].progress = (mine.index(turn["i"]) + x) / len(mine)
        done = step.fraction()
        if done > 0.03:                          # the time left, from the speed in this run (without the time to load the note writer)
            step.left = ((time.monotonic() - t_all) * (1 - done) / done, time.monotonic())
        step.now = {**step.now, "stage": stage, "at": at}

    def on_stage(i):
        state.check_stop()
        if turn["pass"] is None:
            return
        for k in turn["pass"].stems:
            state.stems[k].stage = i
        if i and not turn["pass"].drums:         # the first stage reports how far it is (on_draft)
            reached(STAGE_AT[min(i, 3)], i, None)

    def on_draft(notes, x, at):
        state.check_stop()
        if turn["pass"] is None:
            return
        drums = turn["pass"].drums               # the drum model has one stage only
        reached(x if drums else STAGE_AT[1] * x, 3 if drums else 0, min(1.0, at / secs))
        for (lane, mine), draft in zip(turn["pass"].share(np.asarray(notes, np.float64).reshape(-1, 3), None), drafts):
            draft.add(mine, at, x >= 1)
            for st in lanes(*lane):
                st.found += len(mine)

    device = opts.device

    def make_writer(where: str):
        w = NoteWriter(where, on_stage)
        w.on_draft = on_draft
        return w

    try:
        writer = make_writer(device)
    except Exception as e:
        if not card.gave_up(e, device):
            raise
        log.warning("the graphics card cannot use the note writer; the processor does the work: %s", e)
        device = "cpu"
        writer = make_writer(device)
    found: dict[tuple[str, str], list[Part]] = {}
    failed: list[str] = []
    # {"slow": True}: the graphics card is full or does not answer, the processor does the work
    slow: dict[str, bool] = {} if device == opts.device else {"slow": True}
    t_all = time.monotonic()
    step.progress_fn = lambda: (sum(weight[: turn["i"]]) + weight[turn["i"]] * far[0]) / sum(weight)
    for i, p in enumerate(passes):
        state.check_stop()
        if set(p.stems) <= set(failed):
            continue
        first_stage, group = 3 if p.drums else 0, p.lanes[0][1] if len(p.lanes) == 1 else ""
        turn["pass"], turn["i"], far[0] = p, i, 0.0
        for lane in p.lanes:
            for st in lanes(*lane):
                st.status, st.started, st.stage = Status.ACTIVE, st.started or time.monotonic(), first_stage
        step.now = {"key": "write", "stems": p.stems, "group": group, "n": i + 1, "of": len(passes), "stage": first_stage, **slow}
        label = f"Track {i + 1} of {len(passes)}: {', '.join(map(stem_title, p.stems))}" + (f", {group} part" if group else "")
        step.phase = label
        drafts[:] = [LiveNotes(state, "/".join(filter(None, lane)), secs) for lane in p.lanes]
        want, before = "drums" if p.drums else "notes" if opts.clean_up and p.stems != ["song"] else "all", {k: state.stems[k].found for k in p.stems}
        try:
            try:
                result = writer.transcribe(p.path, fade, want)
            except Exception as e:
                if not card.gave_up(e, device):
                    raise
                # The processor does the rest of the tracks.
                log.warning("the graphics card could not write the notes of %s; the processor does it: %s", p.stems, e)
                writer.free()
                device = "cpu"
                state.check_stop()
                step.phase = f"{label} (on the processor: the graphics card is full or does not answer)"
                writer = make_writer(device)
                for lane in p.lanes:
                    for st in lanes(*lane):
                        st.stage, st.found = first_stage, before.get(st.key, 0)
                slow["slow"] = True
                step.now = {**step.now, "stage": first_stage, "at": None, **slow}
                result = writer.transcribe(p.path, fade, want)
            for t in result.tracks:
                for lane, notes in p.share(np.asarray(t.notes, np.float64).reshape(-1, 4), int(t.program)):
                    if len(notes):
                        found.setdefault(lane, []).append(Part(t.name, int(t.program), notes, bool(t.is_drum), lane[1]))
        except Stopped:
            raise
        except Exception as e:  # one odd track must not cost the others
            if state.stop_requested:
                raise Stopped() from e
            if isinstance(e, MemoryError) or out_of_memory(e):
                raise
            log.error("could not write the notes of %s: %s\n%s", p.stems, e, traceback.format_exc())
            failed += [k for k in p.stems if k not in failed]
        for k, group in p.lanes:
            here = found.get((k, group), [])
            for part in state.stems[k].parts:
                if part.key == f"{k}/{group}":
                    part.notes, part.roll, part.status = sum(len(q.notes) for q in here), roll_of(here), Status.DONE
        for k in p.stems:
            if k not in failed and any(k in q.stems for q in passes[i + 1:]):
                continue
            st, ps = state.stems[k], [q for lane, qs in found.items() if lane[0] == k for q in qs]
            st.ended, st.status = time.monotonic(), Status.SKIPPED if k in failed else Status.DONE
            if k in failed:
                st.skipped_reason, st.parts = "the note writer could not read this track", []
                continue
            st.notes, st.roll = sum(len(q.notes) for q in ps), roll_of(ps)
            st.tracks = [("Drums" if q.is_drum else (f"{q.group} · {q.name}" if q.group else q.name), len(q.notes),
                          density(q.notes, secs, ENV_COLUMNS)) for q in ps]
    writer.free()
    levels.close()
    if len(failed) == len(todo):
        raise FriendlyError("The note writer could not read the instrument tracks of this recording.",
                            "Try again. If the problem stays, choose another quality, or try a different "
                            "recording.")
    done = [k for k in todo if k not in failed]
    parts = {k: [q for lane, qs in found.items() if lane[0] == k for q in qs] for k in done}
    if done and device == opts.device:
        settings.learn_rate(rate_key, (time.monotonic() - t_all) / sum(w for p, w in zip(passes, weight) if p.stems[0] in done), secs)
    total = sum(state.stems[k].notes for k in done)
    if total == 0:
        raise FriendlyError("SongToMIDI found no notes in this recording.",
                            "A recording with only speech, noise or very quiet music can cause this. Try a different "
                            "recording.")
    if device != opts.device:
        state.add_note("The graphics card was full or did not answer, so SongToMIDI wrote some notes on the processor.")
    if failed:
        state.add_note("SongToMIDI could not write the notes of these tracks: " + ", ".join(stem_title(k) for k in failed) + ".")
    state.finish("notes", f"Wrote down {total:,} notes from {len(done)} track{'s' if len(done) != 1 else ''}")
    return parts


# ---- 5. combine ------------------------------------------------------------------------------------------------------

def _audio_files(state: RunState) -> dict[tuple[str, str], str]:
    """The sound that the notes of each track come from, (track, ""), and each part of a split track, (track, group)."""
    files = {}
    for k, st in state.stems.items():
        if st.path:
            files[(k, "")] = st.heard_in or st.path
            files.update({(k, group): path for group, path in st.subs})
    return files


class Beside:
    """The work of Combine that needs only the audio files, not the notes. It runs next to the clean-up of the notes, which takes about a third of
    the time away (measured: 50 s, then 34 s, with the same result): what the networks hear of the beats and of the parts of the song, and the sound
    of the instruments for the result."""

    def __init__(self, state: RunState, opts: Options, stems: dict[str, str], wav: str, work: Path):
        self.state, self.opts, self.stems, self.wav, self.folder = state, opts, stems, wav, work / "result"
        # a long recording needs much memory: then one after the other
        self.pool = ThreadPoolExecutor(3 if (state.song_seconds or 0) <= LISTEN_MAX else 1)
        self.beats = self.chords = self.parts = self.sounds = self.minus = None
        self.over = False

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.over = True                                       # nobody needs what still runs, for example in a song without a steady beat
        self.pool.shutdown(cancel_futures=True)                # the work folder goes after this

    def start(self):
        from . import beats

        device, (heard, named) = _small_model_device(self.opts), (0.25, 0.55) if self.opts.style else (0.4, 0.9)
        self.beats = self.pool.submit(beats.listen, self.wav, device, self._pieces(0.0, heard))
        self.chords = self.pool.submit(self._chords, device, self._pieces(heard, named))
        if self.opts.out_dir is None and (self.state.song_seconds or 0) <= LISTEN_MAX:
            self.folder.mkdir(exist_ok=True)
            self.sounds = self.pool.submit(_sounds, self.folder, _heard_files(self.state, self.stems, self.wav))
            if self.opts.quality == "best":                    # the other models leave more of the voice: minus.run makes it when the user wants it
                from .minus import keep

                self.minus = self.pool.submit(keep, self.folder, self.wav, self.stems, self.state.song_seconds)
        if self.opts.style:
            self.parts = self.pool.submit(self._parts, device, self._pieces(named, 0.95))

    def _chords(self, device: str, on_piece):
        """What the network hears of the chords in the recording (chords.hear). None: the notes alone say them."""
        from . import chords

        self.beats.exception()                                 # one network at a time
        if (self.state.song_seconds or 0) > LISTEN_MAX:
            return None
        try:
            return chords.hear(self.wav, device, on_piece)
        except Stopped:
            raise
        except Exception:
            log.exception("could not listen for the chords; the notes give them")
            return None

    def _parts(self, device: str, on_piece) -> dict | None:
        """The parts of the song (intro, verse, chorus ...) that the network hears in the separated instruments (sections.hear). None: the
        song is not separated; then they come from the phrases that sound alike."""
        from . import sections

        self.chords.exception()
        try:
            vocals = self.state.stems.get("vocals")
            return sections.hear(self.stems, device, on_piece, sings=not (vocals and vocals.skipped_reason))
        except Stopped:
            raise
        except Exception:
            log.exception("could not listen for the parts of the song; the phrases give the sections")
            return None

    def _pieces(self, start: float, end: float):
        """on_piece(i, n) for a network that listens in n pieces: on the processor, which needs the most time for it, they are the part from start to
        end of the Combine bar. The bar never goes back (the time estimate can be further already)."""
        step = self.state.step("combine")

        def on_piece(i, n):
            self.state.check_stop()
            if self.over:
                raise Stopped()
            if _small_model_device(self.opts) == "cpu":
                step.progress = max(step.fraction(), start + (end - start) * i / n)
        return on_piece


def _heard_files(state: RunState, stems: dict[str, str], wav: str) -> dict[tuple[str, str], str]:
    """{(instrument, part): the file with its sound}, for the result."""
    subs = {(k, group): sub for k, st in state.stems.items() for group, sub in st.subs if group and sub and os.path.exists(sub)}
    return {**{(k, ""): p for k, p in (stems or {"song": wav}).items()}, **subs}


def _combine(state: RunState, opts: Options, parts: dict[str, list[Part]], settings: Settings, fade, stems: dict[str, str], beside: Beside):
    """The MIDI file (pretty_midi) with the tracks that stay. Also the beats, the score sheet and the sections."""
    started = time.monotonic()
    state.start("combine", phase="Joining the tracks and removing leaks")
    beside.start()
    step = state.step("combine")
    step.now = {"key": "tunes" if opts.split else "combine"}
    # The leak check between tracks listens to the separated audio of each track (and of each part of a split track).
    files = _audio_files(state)
    paths = {key: path for key, path in files.items() if key[0] != "song"}
    levels = A.PitchLevels(paths)
    try:
        def loud(stem: str, group: str, on: float, pitch: int) -> float | None:
            """As before the fade-out of the song: the last notes of an instrument are soft, but no leaks"""
            x = levels(stem, group, on, pitch)
            return x if x is None or fade is None else x * 10 ** (float(fade.fall_at(on)) / 20)
        planned = plan(parts, opts.clean_up, opts.split, level=loud if len(paths) > 1 else None,
                       voice=functools.partial(_voice, state, paths))
        if not any(line.kept for _, _, line in planned):       # a short clip: each part has only a few notes, so keep them
            planned = plan(parts, False, opts.split)
        sure = _belief(planned)
        planned = _dynamics(state, planned, fade, levels, files)
    finally:
        levels.close()
    step.phase, step.now = "Finding the nearest sounds", {"key": "sounds"}
    loud = {k: stems[k] for k in (*HARMONY, "bass") if k in stems and not state.stems[k].skipped_reason}
    planned = instruments.check(planned, loud, sounds.Ear, state.check_stop)
    planned = sounds.choose(planned, paths, state.song_seconds or 0.0, state.check_stop)
    names.give(planned)
    _show_tracks(state, planned)
    step.phase, step.now = "Finding the tempo and the beats", {"key": "beats"}
    grid, spec = _beats(planned, beside)
    if grid is not None and opts.clean_up:
        planned = _steady(planned, grid, sure)
        _show_tracks(state, planned)
    heard = planned
    if grid is not None:
        planned = _on_the_beat(planned, grid)
    planned = _bends(heard, planned, files)
    pm = build_midi(planned)
    balance.song(pm)
    curve = D.expression(fade)
    if curve:
        import pretty_midi

        for ins in pm.instruments:
            if not ins.is_drum:
                ins.control_changes += [pretty_midi.ControlChange(11, v, t) for t, v in curve]
    song_chords = _chords(planned, grid, beside)
    state.score = _score(opts, planned, grid, song_chords)
    if grid is not None and state.score and opts.style:
        step.now = {"key": "sections"}
        state.yamaha = _sections(state, opts, planned, grid, spec, song_chords, fade is not None, stems, beside, sure)
    kept = sum(1 for line in state.merge_lines if line.kept)
    folded = [line for line in state.merge_lines if line.into]
    removed = [line for line in state.merge_lines if not line.kept and not line.into and line.notes]
    msg = f"{kept} tracks in one MIDI file"
    if folded:
        msg += f"; moved {len(folded)} mislabeled part{'s' if len(folded) != 1 else ''} into the right track"
    if removed:
        msg += f"; removed {len(removed)} leak{'s' if len(removed) != 1 else ''} ({sum(r.notes for r in removed):,} notes)"
    state.finish("combine", msg)
    settings.learn_rate(COMBINE_RATE, time.monotonic() - started, state.song_seconds or 0)
    return pm


def _show_tracks(state: RunState, planned):
    """The window shows these tracks from now on, before the file is saved (worker.view_of)."""
    secs = state.song_seconds or 1
    state.merge_lines = [line for _, _, line in planned]
    state.final_rolls = [roll_of([p]) for _stem, p, line in planned if line.kept]
    state.final_tracks = [(line.name, line.notes, density(p.notes, secs, ENV_COLUMNS), stem) for stem, p, line in planned if line.kept]


def _belief(planned) -> dict[tuple[float, float], float]:
    """{(onset, pitch): how sure the note writer is of this note, 0 to 1} for the guitar, the piano and the others. Later, the velocities are the
    level of the track (_dynamics)."""
    out: dict[tuple[float, float], float] = {}
    for stem, p, line in planned:
        if stem in HARMONY and line.kept and not p.is_drum and len(p.notes):
            for on, _, pitch, v in np.asarray(p.notes, np.float64):
                out[on, pitch] = max(v / 127, out.get((on, pitch), 0.0))
    return out


def _steady(planned, grid, sure: dict[tuple[float, float], float]):
    """The parts without the notes that the repeats of the song do not confirm (repeats.steady)."""
    from . import repeats

    try:
        out = repeats.steady(planned, grid, _note_parts(planned), HARMONY, sure)
    except Exception:
        log.exception("could not compare the bars of the song; all notes stay")
        return planned
    log.info("%d notes that the repeats of the song do not confirm", sum(line.notes for _, _, line in out if line.reason == repeats.MISSING))
    return out


def _voice(state: RunState, paths: dict[tuple[str, str], str], stem: str, group: str):
    """The pitch in the Vocals track, in its lead vocals or in the Bass track (singer.hear). None: not known, or nobody looked for backing vocals
    (the split is off, or it did not work): then some of the notes can be theirs, and all of them stay."""
    vocals = state.stems.get("vocals")
    if stem == "vocals" and not (vocals and (vocals.one_singer or vocals.subs)):
        return None
    path = paths.get((stem, group)) or paths.get((stem, ""))
    try:
        return singer.hear(path, deep=stem == "bass") if path else None
    except Exception:
        log.exception("could not measure the pitch of the %s; the note writer decides alone", stem)
        return None


def _bends(heard, planned, files: dict[tuple[str, str], str]):
    """The parts with the pitch bends of the guitars (bends.py). heard: the parts at the times of the recording; planned: on the beat"""
    out, ears = [], {}
    for (stem, p, line), (_, q, _) in zip(heard, planned):
        path = files.get((stem, p.group)) or files.get((stem, ""))
        if stem == "guitar" and line.kept and path and len(p.notes):
            try:
                if path not in ears:
                    ears[path] = bends.Ear(path)
                q = replace(q, bends=tuple(bends.curve(p.notes, q.notes, ears[path])))
            except Exception:
                log.exception("could not measure the bends of %s; its notes stay plain", line.name)
        out.append((stem, q, line))
    return out


def _dynamics(state: RunState, planned, fade, levels, files: dict[tuple[str, str], str]):
    """The kept parts with the real dynamics of the song: their last notes ring on as long as their track still holds
    the pitch, a pitched note's velocity is the level of its track, and drum hits in a fade-out get quieter with it
    (see dynamics.py; the fade of the pitched tracks is an expression curve, added in _combine). Each part keeps its
    notes when its track cannot be read."""
    secs = state.song_seconds or 0.0
    out, longer = [], 0
    for stem, p, line in planned:
        if not line.kept or not len(p.notes):
            out.append((stem, p, line))
            continue
        notes = np.asarray(p.notes, np.float64).reshape(-1, 4)
        try:
            if p.is_drum:
                notes[:, 3] = D.drum_velocities(notes, fade)
            else:
                path = files.get((stem, p.group)) or files.get((stem, ""))
                if stem != "song" and secs:
                    notes, n = D.ring_out(notes, functools.partial(levels, stem, p.group), secs)
                    longer += n
                if path:
                    notes[:, 3] = D.velocities(notes, D.piece_levels(path), fade)
        except Exception as e:  # noqa: BLE001
            log.warning("could not measure the level of %s: %s", line.name or stem, e)
            notes = np.asarray(p.notes, np.float64).reshape(-1, 4)
        out.append((stem, replace(p, notes=notes if p.is_drum else one_key_at_a_time(notes)), line))
    if longer:
        log.info("%d last notes ring on", longer)
    return out


def _note_parts(planned) -> list:
    from .score import PartIn

    return [PartIn(line.name, stem, p.is_drum, np.asarray(p.notes, np.float64), int(p.program))
            for stem, p, line in planned if line.kept and len(p.notes)]


def _small_model_device(opts: Options) -> str:
    """The models for the beats and the parts of the song are small: they use the processor, not an Apple chip."""
    return "cuda" if opts.device == "cuda" else "cpu"


def _beats(planned, beside: Beside):
    """(the beats and bar lines heard in the recording, its spectrogram), or (None, None): then the notes alone give the
    beats (score.find_beats)."""
    parts = _note_parts(planned)
    if not parts:
        return None, None
    from . import beats

    try:
        spec, heard = beside.beats.result()
        grid = beats.find(heard, parts)
    except Stopped:
        raise
    except Exception:
        log.exception("could not listen for the beats; the notes give them")
        return None, None
    if grid is None:
        log.info("no steady beat in the recording")
        return None, None
    log.info("beats: %d, %d in a bar%s, %.0f %% of the bar lines heard clearly", len(grid.times), grid.meter,
             " (6/8)" if grid.eighths else "", 100 * grid.sure)
    return grid, spec


def _on_the_beat(planned, grid):
    """The notes of the MIDI file on the beat (beats.tighten): the note writer hears some of them too early or too late."""
    from . import beats

    try:
        return beats.tighten(planned, grid)
    except Exception:
        log.exception("could not put the notes on the beat; they keep the times of the recording")
        return planned


def _chords(planned, grid, beside: Beside) -> list:
    """The chord of each beat. []: there is no beat, or an error (the score sheet and the style need them, the MIDI file does not)."""
    from . import chords

    try:
        return chords.find(_note_parts(planned), grid.times, grid.numbers, grid.meter, beside.chords.result()) if grid is not None else []
    except Stopped:
        raise
    except Exception:
        log.exception("could not find the chords")
        return []


def _sections(state: RunState, opts: Options, planned, grid, spec, found_chords: list, fades: bool, stems, beside: Beside, sure) -> dict | None:
    """What the Yamaha screen needs: the sections, the chords and the notes. It is extra: the MIDI file is saved without
    it, too."""
    from . import repeats, sections, yamaha

    try:
        found = sections.choose(spec, grid, _note_parts(planned), fades, beside.parts.result())
        if not found:
            return None
        out = yamaha.prepare(planned, grid, found, found_chords, state.score["key"],
                             opts.song.title or "", opts.song.artist or "", state.song_seconds or 0.0, _loud(state, grid, stems),
                             repeats.surer(grid, sure))
        log.info("sections: %s", ", ".join(f"{s['name']} {s['bar'] + 1}+{s['bars']}" for s in out["sections"]))
        return out
    except Stopped:
        raise
    except Exception:
        log.exception("could not find the sections")
        return None


def _loud(state: RunState, grid, stems: dict[str, str]) -> dict:
    """How loud each instrument track is in each bar, for the balance of the style. {}: the usual balance."""
    try:
        paths = {k: p for k, p in stems.items() if k not in ("vocals", "song") and not state.stems[k].skipped_reason}
        return balance.heard(paths, grid.times[grid.bars].tolist())
    except Exception:
        log.exception("could not measure the instrument tracks; the style gets the usual balance")
        return {}


def _score(opts: Options, planned, grid, song_chords: list) -> dict | None:
    """The score sheet. It is extra: when it cannot be written, the MIDI file is still saved."""
    from . import chords
    from . import score as sc

    try:
        parts = _note_parts(planned)
        if not parts:
            return None
        scales = chords.song_key(song_chords, grid.bars)[0] if grid is not None else None
        return sc.build(parts, opts.song.title or "", opts.song.artist or "", grid, scales)
    except Exception:
        log.exception("could not write the score sheet")
        return None


# ---- 6. save ---------------------------------------------------------------------------------------------------------

def _copy_audio(src: str, dst: str, shift: float):
    """A copy of an audio file that lines up with the MIDI file: it starts `shift` seconds later, as the notes do."""
    if abs(shift) < 0.0005:
        shutil.copyfile(src, dst)
        return
    try:
        A.shifted(src, dst, shift)
    except RuntimeError as e:          # ffmpeg failed: a copy that does not line up is better than no copy
        log.warning("could not move the start of %s by %.3f s: %s", src, shift, e)
        shutil.copyfile(src, dst)


def _keep(state: RunState, opts: Options, pm, beside: Beside) -> dict:
    """The window: the result stays in the cache folder, and the user chooses which files to save (saving.py). The window process moves
    the folder into the history. -> {"folder", "midi", "files": {instrument: file name}, "parts": {"Vocals - lead": file name}, "song": the
    recording (a file name, or the path of the user's own file), "shift": seconds that the notes moved}."""
    folder = cache_dir() / RESULTS / str(os.getpid())
    try:
        shutil.rmtree(folder, ignore_errors=True)
        folder.mkdir(parents=True)
        write_whole(folder / "song.mid", pm.write)
    except OSError as e:
        log.error("could not keep the result in %s: %s", folder, e)
        if getattr(e, "errno", None) == 28:
            raise FriendlyError("The disk is full, so the result could not be kept.", "Free up some space (a few GB) and try again.") from e
        raise FriendlyError("SongToMIDI could not keep the result on this computer.", "Restart the computer, then try again.") from e
    kept = {"folder": str(folder), "midi": "song.mid", "files": {}, "parts": {}, "song": opts.song.path or "", "shift": state.audio_shift}
    # a copy that SongToMIDI made: a dropped file is deleted after a day, and a song of the history with its entry
    dropped = bool(kept["song"]) and any(Path(kept["song"]).is_relative_to(cache_dir() / x) for x in ("dropped", "history"))
    original = kept["song"] if dropped else "" if kept["song"] else state.original
    if original:
        name = "song" + os.path.splitext(original)[1].lower()
        try:
            (shutil.copyfile if dropped else shutil.move)(original, folder / name)
            kept["song"] = name
        except OSError as e:          # the other files are there: no failure
            log.warning("could not keep the recording: %s", e)
    if beside.sounds is not None:
        for (k, group), name in beside.sounds.result().items():
            try:
                shutil.move(beside.folder / name, folder / name)
            except OSError as e:
                log.warning("could not keep the sound of %s: %s", k, e)
                continue
            if group:
                kept["parts"][f"{stem_title(k)} - {group}"] = name
            else:
                kept["files"][k] = name
    if beside.minus is not None:
        try:
            for name in beside.minus.result():
                shutil.move(beside.folder / name, folder / name)
        except Exception as e:  # noqa: BLE001  (minus.run can make it later)
            log.warning("could not keep the song without the voice: %s", e)
    return kept


def _sounds(folder: Path, use: dict[tuple[str, str], str]) -> dict[tuple[str, str], str]:
    """The sound of each instrument as Ogg Vorbis (about 1 MB a minute): for the buttons on the style page, and for the instrument tracks that the
    user saves. An instrument that is not in the song has no file."""
    import soundfile as sf

    def write(item):
        key, path = item
        name = "-".join(x for x in key if x) + ".ogg"
        with sf.SoundFile(path) as f, sf.SoundFile(str(folder / name), "w", f.samplerate, f.channels, "VORBIS", format="OGG") as out:
            loud = 0.0
            for block in f.blocks(1 << 16, dtype="float32", always_2d=True):
                loud = max(loud, float(np.abs(block).max(initial=0.0)))
                out.write(np.clip(block, -1, 1))
        if loud > 0.003:
            return key, name
        (folder / name).unlink()
        return None

    try:
        with ThreadPoolExecutor(3) as pool:
            return dict(x for x in pool.map(write, use.items()) if x)
    except Exception as e:  # noqa: BLE001  (the MIDI file and the style work without the sound)
        log.warning("could not keep the sound of the instruments: %s", e)
        return {}


def _save(state: RunState, opts: Options, pm, stems: dict[str, str], beside: Beside | None = None):
    state.start("save", phase="Writing the MIDI file")
    state.step("save").now = {"key": "save"}
    if state.score:
        from .score import apply_to_midi, tempo_range

        try:
            state.audio_shift = apply_to_midi(pm, state.score)
            state.midi_tempo = tempo_range(pm)
        except Exception:  # the file still plays the same with the plain 120 BPM grid
            log.exception("could not write the beats into the MIDI file")
    if opts.out_dir is None:
        state.kept = _keep(state, opts, pm, beside)
        state.output_path = os.path.join(state.kept["folder"], state.kept["midi"])
        state.finish("save", "Ready")
        return
    out_dir = Path(opts.out_dir)
    name = A.safe_file_name(opts.file_name or "song.mid")
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
        path = A.unique_path(str(out_dir / name))
        write_whole(path, pm.write)
    except OSError as e:
        # Windows "Controlled folder access", a full or removed drive: keep the work, save it in the home folder
        log.warning("could not save in %s: %s", out_dir, e)
        wanted = out_dir
        path = None
        for out_dir, name_here in ((Path.home() / "SongToMIDI files", name),
                                   (Path.home() / "SongToMIDI files", "song.mid"), (Path.home(), "SongToMIDI song.mid")):
            try:
                out_dir.mkdir(parents=True, exist_ok=True)
                path = A.unique_path(str(out_dir / name_here))
                write_whole(path, pm.write)
                break
            except OSError as e2:
                log.warning("could not save in %s: %s", out_dir, e2)
                path = None
        if path is None:
            if getattr(e, "errno", None) == 28:
                raise FriendlyError("The disk is full, so the MIDI file could not be saved.",
                                    "Free up some space (a few GB) and try again.") from e
            raise FriendlyError("SongToMIDI could not save the MIDI file in any folder.",
                                "Choose another folder, then try again.") from e
        state.add_note(f"SongToMIDI could not save in {wanted} ({e.strerror or e}), so it saved the files in {out_dir}.")
    state.output_path = path
    base = os.path.splitext(path)[0]
    mp3 = state.extra_mp3
    if opts.keep in ("mp3", "all") and mp3 and os.path.exists(mp3):
        try:
            dst = A.unique_path(base + ".mp3")
            write_whole(dst, lambda tmp: _copy_audio(mp3, tmp, state.audio_shift))
            state.extras.append(dst)
        except OSError as e:          # the MIDI file is saved: a missing MP3 is no failure
            log.warning("could not save the MP3: %s", e)
            state.add_note(f"The MP3 file could not be saved ({e.strerror or e}).")
    if opts.keep == "all" and "song" not in stems:
        folder = Path(A.unique_path(base + " - instrument tracks", folder=True))
        partial = Path(f"{folder}.{os.getpid()}.part")
        try:
            partial.mkdir(parents=True, exist_ok=True)
            for k, p in stems.items():
                _copy_audio(p, str(partial / f"{stem_title(k)}.wav"), state.audio_shift)
                # the audio of each part: "Vocals - lead.wav", "Vocals - backing.wav", "Guitar - left.wav", ...
                # (melody and chords are one audio track: they are split by the notes, not by the sound)
                st = state.stems.get(k)
                for group, sub in (st.subs if st else []):
                    if group and sub and os.path.exists(sub):
                        _copy_audio(sub, str(partial / f"{stem_title(k)} - {group}.wav"), state.audio_shift)
            replace_file(partial, folder)
            state.extras.append(str(folder))
        except OSError as e:          # the MIDI file is saved: missing instrument tracks are no failure
            log.warning("could not save the instrument tracks: %s", e)
            shutil.rmtree(partial, ignore_errors=True)
            state.add_note(f"The instrument tracks could not be saved ({e.strerror or e}).")
    state.finish("save", f"Saved {os.path.basename(path)}")
