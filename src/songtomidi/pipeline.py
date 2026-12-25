"""The six steps, one after another, writing everything the screen shows into a RunState."""
from __future__ import annotations

import functools
import logging
import os
import shutil
import tempfile
import time
import traceback
from dataclasses import dataclass, field, replace
from pathlib import Path

import numpy as np

from . import audio as A
from . import dynamics as D
from . import sounds
from .live import LiveNotes, LiveSound
from .merge import Part, build_midi, density, plan, stem_title
from .search import Song, clock
from .settings import Settings, cache_dir
from .state import RunState, Status, Stem, Stopped
from .system import WORK_PREFIX, free_bytes

log = logging.getLogger("songtomidi")

def models_folder() -> str:
    return str(cache_dir() / "separation-models")


ENV_COLUMNS = 240         # loudness/density slices kept per track (the screen resamples to its width)
QUIET_STEM = 0.03          # a separated track this quiet next to the song has no real part in it (skip writing notes)
ROLL_MAX = 3000            # notes kept per track for the window's piano roll (the MIDI file keeps all of them)
MAX_SECONDS = 2 * 3600     # longer recordings need more memory than most computers have
LISTEN_MAX = 30 * 60       # no sound for the Yamaha screen from a longer recording: it takes 5 MB for each minute
LONG_SECONDS = 15 * 60     # from this length the window says that it takes long
VOICES_MIN = 0.18          # backing vocals quieter than this next to the Vocals track are the voices model's noise
# How far one track is at the start of each stage of the note writer (measured: the first one takes 93 % of the time)
STAGE_AT = (0.0, 0.92, 0.93, 0.96)
DRUMS_WORK = 0.15          # the Drums track needs only the drum model: this part of the work of another track, or less
SPREAD_MIN = 0.5           # the two channels of the Guitar track this different: maybe two guitars panned apart


def work_bytes(seconds: float, tracks: int) -> int:
    """Disk space a conversion needs in the work folder: the song and every instrument track as 44.1 kHz stereo WAV,
    plus room for the downloaded original."""
    wav = seconds * 44100 * 2 * 2
    return int(wav * (tracks + 2) + 300e6)


def check_space(folder, need: int, what: str):
    free = free_bytes(Path(folder))
    if free is not None and free < need:
        raise FriendlyError(f"The disk is almost full. {what} needs about {need / 1e9:.1f} GB, and the disk has "
                            f"{free / 1e9:.1f} GB free.",
                            "Delete files that you do not need (or empty the Recycle Bin), then try again.")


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
    out_dir: Path
    file_name: str                   # "Artist - Title.mid"
    keep: str = "midi"               # "midi", "mp3" (MIDI + MP3) or "all" (MIDI + MP3 + instrument tracks)
    score: bool = False              # also save the score sheet as a MusicXML file (the window can change it in a run)
    clean_up: bool = True
    split: bool = True               # split instruments into parts (lead/backing vocals, left/right guitar, melody/chords)
    device: str = "cpu"
    extra: dict = field(default_factory=dict)


class FriendlyError(Exception):
    def __init__(self, message: str, hint: str = ""):
        super().__init__(message)
        self.hint = hint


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
        work = _work_folder()
        log.info("work folder %s, options %s", work, opts)
        A.ensure_ffmpeg_on_path()
        _find(state, opts)
        original, wav = _download(state, opts, work, settings)
        state.check_stop()
        stems = _split(state, opts, wav, work, settings)
        state.check_stop()
        fade = functools.cache(lambda: _find_fade(state, wav))
        parts = _notes(state, opts, stems, settings, fade)
        state.check_stop()
        pm, planned = _combine(state, opts, parts, fade(), wav, stems)
        state.check_stop()
        _save(state, opts, pm, original, stems, work)
        settings.last_output_dir = opts.out_dir
        try:
            settings.save()
        except OSError as e:          # the MIDI file is saved: a settings file that cannot be written is no failure
            log.warning("could not save the settings: %s", e)
        state.finished = True
    except Stopped:
        log.info("stopped by the user")
        _mark_stopped(state)
    except FriendlyError as e:
        if state.stop_requested:     # a download or a model that was cut off by the stop
            _mark_stopped(state)
            return
        log.error("%s\n%s", e, traceback.format_exc())
        state.fail(str(e), e.hint)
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
                "Close other programs that use the graphics card (games, video editors), or pick “Good quality”.")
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
        return ("Windows or another program did not let SongToMIDI use a file.",
                "Close programs that can use the file (a music player, a cloud folder), then try again.")
    # the technical text stays in the log file only
    return ("SongToMIDI had an unexpected problem.",
            "Try again. If the problem stays, open the log file and give it to the person who helps you.")


# ---- 1. find ---------------------------------------------------------------------------------------------------------

def _find(state: RunState, opts: Options):
    s = opts.song
    state.start("find")
    where = "your computer" if s.path else (s.source or "YouTube Music")
    state.finish("find", f"“{s.title}”" + (f" by {s.artist}" if s.artist else "") + f" ({s.length or '?'}) from {where}")


# ---- 2. download -----------------------------------------------------------------------------------------------------

def _download(state: RunState, opts: Options, work: Path, settings: Settings) -> tuple[str, str]:
    s = opts.song
    step = state.step("download")
    want_mp3 = opts.keep in ("mp3", "all")
    if s.path:
        state.start("download", 5, phase="Reading your audio file")
        step.now = {"key": "file"}
        original = s.path
        summary = f"Opened {os.path.basename(original)}"
    else:
        state.start("download", 15, phase="Downloading the best-quality audio")
        step.now = {"key": "song"}

        def progress(done, total, speed):
            state.check_stop()
            step.progress = (done / total * 0.8) if total else None
            step.now = {"key": "song", "at": min(1.0, done / total) if total else None}
            parts = [f"{done / 1e6:.1f} MB" + (f" of {total / 1e6:.1f} MB" if total else "")]
            if speed:
                parts.append(f"{speed / 1e6:.1f} MB/s")
            step.detail = " · ".join(parts)

        got, used, note = _download_some_copy(state, s, work, progress, opts.extra.get("searcher"))
        if used is not s:            # the Done view says where the song came from
            state.save_note = (f"The chosen recording could not be downloaded, so SongToMIDI used another copy of the "
                               f"song: “{used.title}”" + (f" by {used.artist}" if used.artist else "")
                               + f" from {used.source or 'the internet'}.")
        original = got.path
        quality = f"{got.kbps:.0f} kbps {got.codec.split('.')[0]}" if got.kbps else (got.codec or "best available")
        step.progress, step.detail = 0.8, f"source: {quality}"
        summary = f"Downloaded the best audio ({quality})" + note

    step.phase, step.sub, step.now = "Getting the audio ready for the next step", 2, {"key": "ready"}
    step.progress = 0.85 if step.progress is not None else None
    wav = str(work / "song.wav")
    try:
        # one second more than the limit is enough to know that a recording is too long, and keeps the disk free
        A.to_wav(original, wav, max_seconds=MAX_SECONDS + 1)
        seconds = A.wav_seconds(wav)
    except Exception as e:  # noqa: BLE001
        log.warning("could not read %s as audio: %s", original, e)
        raise FriendlyError("This file could not be read as audio.", "Try a different file (MP3, WAV, FLAC or M4A).") from e
    if seconds > MAX_SECONDS:
        raise FriendlyError("This recording is longer than 2 hours. SongToMIDI accepts recordings of up to 2 hours.",
                            "Cut the recording into shorter parts with an audio program, then open each part.")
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
                state.save_note = (state.save_note + " " if state.save_note else "") + \
                    "The MP3 file could not be made, so only the MIDI file is saved."
    state.check_stop()
    _get_note_writer(state, opts)
    state.finish("download", f"{summary} · {clock(state.song_seconds)} long", f"{clock(state.song_seconds)} long")
    return original, wav


SILENT_RMS = 1e-4          # quieter than about -80 dB over the whole recording: silence (or nearly)


def _get_note_writer(state: RunState, opts: Options):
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
    except Exception as e:  # noqa: BLE001
        if state.stop_requested:
            raise Stopped() from e
        log.error("could not get the note writer: %s", e)
        raise FriendlyError(f"SongToMIDI could not download the note writer (a one-time download of about "
                            f"{DOWNLOAD_MB} MB).",
                            "Check the internet connection, then try again. Some company and school networks block "
                            "the website huggingface.co: then try again on another network.") from e
    finally:
        step.detail = ""


MAX_OTHER_COPIES = 3       # after a failed download: how many other copies of the same song to try


def _download_some_copy(state: RunState, s: Song, work: Path, progress, searcher=None):
    """Download the chosen recording. When that does not work (YouTube blocks it, it was removed, it is not available
    in this country), download the same song from another copy: YouTube Music, YouTube, then SoundCloud. Only copies
    with the same title, artist and length (within 3 %) are used. Returns (Downloaded, the Song used, a note)."""
    from .download import PROBLEMS, download, problem

    step = state.step("download")
    try:
        return download(s.url, str(work), progress), s, ""
    except Stopped:
        raise
    except Exception as e:  # noqa: BLE001
        first = problem(e)
        log.warning("download failed (%s): %s", first, e)
        state.check_stop()
        if first in ("network", "disk") or not s.title:
            msg, hint = PROBLEMS[first]
            raise FriendlyError(msg, hint) from e
        details = str(e)
    step.phase, step.detail, step.progress = "Looking for another copy of the song", "", None
    step.now = {}
    try:
        from .search import Searcher

        others = (searcher or Searcher()).match(s.title, s.artist, s.seconds or state.song_seconds or None,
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
            got = download(other.url, str(work), progress, name=f"original-{n}")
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
    raise FriendlyError(msg, hint)


# ---- 3. split --------------------------------------------------------------------------------------------------------

def _split(state: RunState, opts: Options, wav: str, work: Path, settings: Settings) -> dict[str, str]:
    from .notes import out_of_memory
    from .separate import first_use_seconds, model, needs_download, passes, separate, voices_model

    choice = model(opts.quality)
    secs = state.song_seconds or 180
    if choice.filename is None:
        state.stems["song"] = Stem("song", wav, state.song_envelope, 1.0)
        state.stem_order = ["song"]
        state.skip("split", "Skipped: the whole song goes to the note writer at once")
        return {"song": wav}

    check_space(work, work_bytes(secs, len(choice.stems)), "Separating the instruments")
    for k in choice.stems:
        state.stems[k] = Stem(k)
    state.stem_order = list(choice.stems)
    rate_key = f"split:{choice.key}:{opts.device}"
    estimate = settings.estimate("split", rate_key, secs)
    models_dir = models_folder()
    first_time = needs_download(choice, models_dir)
    voices = voices_model(choice) if opts.split and "vocals" in choice.stems else None
    voices_estimate = (settings.estimate("split", f"voices:{choice.key}:{opts.device}", secs)
                       + first_use_seconds(voices, models_dir)) if voices else 0.0
    main_estimate = estimate + first_use_seconds(choice, models_dir)
    main_share = main_estimate / max(1e-9, main_estimate + voices_estimate)     # of the step's progress bar
    state.start("split", main_estimate + voices_estimate,
                phase=("Getting the separation model (one-time download)" if first_time else "Loading the separation model"))
    step = state.step("split")
    step.now = {"key": "model"} if first_time else {"key": "load"}
    live = LiveSound(state, state.song_envelope, secs) if state.song_envelope is not None else None
    t_work, t_load, base = [None], [None], [0.0]
    # A Demucs model goes through the song twice, each time with a progress bar from 0 to the end: count the passes,
    # so the bar on the screen goes from 0 to 100 % once and never jumps back.
    total_passes = passes(choice)
    bar = {"passes": 0, "last": None}
    more = {"then": "voices"} if voices else {}      # what comes after this in the same step, for "Next"

    def progress(kind, done, total):
        state.check_stop()
        if kind == "download":
            if total < 1e6 if total else not first_time:     # a small list or settings file, not the model
                return
            if total and done >= total:
                step.phase, step.detail, step.now = "Loading the separation model", "", {"key": "load"}
                return
            step.phase = "Getting the separation model (one-time download)"
            step.detail = f"{done / 1e6:.0f} MB" + (f" of {total / 1e6:.0f} MB" if total else "")
            t_load[0] = t_load[0] or time.monotonic()
            got = min(1.0, done / total) if total else None
            step.now = {"key": "model", "at": got}
            took = time.monotonic() - t_load[0]
            if got and got > 0.02 and took > 2 and total > 5e6:      # the real speed of this connection
                left = took * (1 - got) / got + estimate + voices_estimate
                step.left = (left, time.monotonic())
                step.progress = max(step.progress or 0.0, 0.95 * main_share * took / (took + left))
            return
        if t_work[0] is None:
            t_work[0], base[0] = time.monotonic(), min(step.fraction(), 0.9 * main_share)
            step.progress = base[0]              # from here on it is measured; the bar never goes back
            step.left = None if t_load[0] is None else (estimate + voices_estimate, time.monotonic())
        step.phase = "Listening and pulling the instruments apart"
        if total:
            if bar["last"] is not None and done < bar["last"]:
                bar["passes"] += 1
            bar["last"] = done
            whole = max(total_passes, bar["passes"] + 1)
            fraction = min(1.0, (bar["passes"] + done / total) / whole)
            step.progress = max(step.progress or 0.0, base[0] + fraction * (main_share - base[0]))
            step.now = {"key": "listen", "at": done / total, "pass": bar["passes"] + 1, "passes": whole, **more}
            if fraction > 0.04:
                step.left = ((time.monotonic() - t_work[0]) * (1 - fraction) / fraction + voices_estimate,
                             time.monotonic())
            step.detail = f"listening at {clock(secs * fraction)} of {clock(secs)}"
            if fraction >= 1:                                # the model is done; its tracks go to the disk
                step.phase, step.detail, step.now = "Saving the instrument tracks", "", {"key": "tracks", **more}

    t0 = time.monotonic()
    device = opts.device
    try:
        try:
            stems = separate(wav, str(work / "stems"), choice, models_dir, progress, device=device,
                             **({"on_sound": live.add} if live else {}))
        except Exception as e:  # noqa: BLE001
            if not (out_of_memory(e) and device in ("cuda", "mps")):
                raise
            # The graphics card has too little free memory for this song: do it again on the processor. It is
            # slower, but the song gets done.
            log.warning("the graphics card ran out of memory while separating; separating on the processor: %s", e)
            state.check_stop()
            shutil.rmtree(work / "stems", ignore_errors=True)
            bar.update(passes=0, last=None)
            more["slow"] = True
            step.progress, step.left, step.now, t_work[0] = None, None, {"key": "load", "slow": True}, None
            step.phase = "The graphics card is full: separating on the processor (slower)"
            device = "cpu"
            stems = separate(wav, str(work / "stems"), choice, models_dir, progress, device=device,
                             **({"on_sound": live.add} if live else {}))
    except Stopped:
        raise
    except Exception as e:  # noqa: BLE001
        if state.stop_requested:
            raise Stopped() from e
        text = str(e).lower()
        if out_of_memory(e):
            raise FriendlyError("The computer ran out of memory while separating the instruments.",
                                "Close other programs, then try again, or choose “Quick”.") from e
        if first_time and ("download" in text or "http" in text or isinstance(e, OSError) and "url" in text):
            log.error("could not download the separation model: %s", e)
            raise FriendlyError("SongToMIDI could not download the separation model (a one-time download).",
                                "Check the internet connection, then try again. Or choose another quality in "
                                "Settings.") from e
        raise
    if device != opts.device:
        state.save_note = (state.save_note + " " if state.save_note else "") + \
            "The graphics card did not have enough free memory, so SongToMIDI separated the song on the processor."
    work_secs = time.monotonic() - (t_work[0] or t0)
    if device == opts.device:          # a run that moved to the processor says nothing about the card's speed
        settings.learn_rate(rate_key, work_secs, secs)

    step.phase, step.detail, step.now = "Measuring each instrument", "", {"key": "measure", **more}
    mix_rms = state.song_rms or 1e-9
    found = []
    for k, path in stems.items():
        x, _ = A.read_mono(path)
        env = A.envelope(x, ENV_COLUMNS)
        st = state.stems.get(k) or Stem(k)
        st.path, st.presence = path, min(1.0, A.rms(x) / mix_rms)
        # same scale as the song's own picture, so a quiet instrument also looks quiet
        st.envelope = np.clip(env / max(1e-9, state.song_env_scale), 0, 1)
        if st.presence < QUIET_STEM:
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
    split_into = []
    if opts.split:
        split_into = _split_parts(state, choice, work, settings, device, main_share)
    state.finish("split", f"Separated {len(stems)} tracks; heard {', '.join(found) or 'nothing clear'}"
                 + (f"; split {' and '.join(split_into)}" if split_into else ""),
                 f"{len(found)} track{'s' if len(found) != 1 else ''}")
    return stems


def _open_parts(state: RunState, st: Stem, subs: list[tuple[str, str]]):
    """The track is split: each part gets a lane of its own in the window, with its own sound."""
    parts = []
    for group, path in subs:
        env = A.envelope(A.read_mono(path)[0], ENV_COLUMNS)
        parts.append(Stem(f"{st.key}/{group}", path, np.clip(env / max(1e-9, state.song_env_scale), 0, 1)))
    st.subs, st.parts = subs, parts


def _split_parts(state: RunState, choice, work: Path, settings: Settings, device: str, main_share: float) -> list[str]:
    """"Split instruments into parts": the Vocals track into lead and backing vocals (a second separation), the
    Guitar track into the left and the right guitar (its two channels, when they hold different sounds). Each split is
    extra: when it cannot be made, the track stays one part. -> what was split ("lead and backing vocals", ...)."""
    from .separate import bars_before, first_use_seconds, needs_download, split_voices, voices_model

    step = state.step("split")
    secs = state.song_seconds or 180
    done: list[str] = []
    vocals = state.stems.get("vocals")
    voices = voices_model(choice)
    if voices and vocals and vocals.path and not vocals.skipped_reason:
        models_dir = models_folder()
        first = needs_download(voices, models_dir)
        rate_key = f"voices:{choice.key}:{device}"
        step.phase = ("Getting the voices model (one-time download)" if first else "Loading the voices model")
        step.detail = ""
        step.now = {"key": "voices-model" if first else "load-voices", "stem": "vocals"}
        step.left = (settings.estimate("split", rate_key, secs) + first_use_seconds(voices, models_dir), time.monotonic())
        t_work, t_bar, short = [None], [None], bars_before(voices)
        bar = {"passes": 0, "last": None}

        def progress(kind, n, total):
            state.check_stop()
            if kind == "download":
                if total < 1e6 if total else not first:      # a small list or settings file, not the model
                    return
                if total and n >= total:
                    step.phase, step.detail = "Loading the voices model", ""
                    step.now = {"key": "load-voices", "stem": "vocals"}
                    return
                step.phase = "Getting the voices model (one-time download)"
                step.detail = f"{n / 1e6:.0f} MB" + (f" of {total / 1e6:.0f} MB" if total else "")
                step.now = {"key": "voices-model", "at": min(1.0, n / total) if total else None, "stem": "vocals"}
                return
            if t_work[0] is None:
                t_work[0] = time.monotonic()
            step.phase, step.detail = "Splitting lead and backing vocals", ""
            if total:
                if bar["last"] is not None and n < bar["last"]:
                    bar["passes"] += 1
                bar["last"] = n
                if bar["passes"] < short:
                    step.now = {"key": "voices", "at": None, "stem": "vocals"}
                    return
                t_bar[0] = t_bar[0] or time.monotonic()
                fraction = min(1.0, n / total)
                step.progress = max(step.progress or 0.0, main_share + (1 - main_share) * fraction * 0.95)
                step.now = {"key": "voices", "at": fraction, "stem": "vocals"}
                if fraction > 0.04:
                    step.left = ((time.monotonic() - t_bar[0]) * (1 - fraction) / fraction, time.monotonic())

        try:
            lead, backing = split_voices(vocals.path, str(work / "voices"), choice, models_dir, progress, device=device)
            if t_work[0] is not None:
                settings.learn_rate(rate_key, time.monotonic() - t_work[0], secs)
            share = A.rms(A.read_mono(backing)[0]) / max(1e-9, A.rms(A.read_mono(vocals.path)[0]))
            log.info("backing vocals: %.2f of the Vocals track", share)
            if share >= VOICES_MIN:
                _open_parts(state, vocals, [("lead", lead), ("backing", backing)])
                done.append("lead and backing vocals")
        except Stopped:
            raise
        except Exception as e:  # noqa: BLE001
            if state.stop_requested:
                raise Stopped() from e
            log.warning("could not split the lead and backing vocals: %s\n%s", e, traceback.format_exc())
            state.save_note = (state.save_note + " " if state.save_note else "") + (
                "SongToMIDI could not download the voices model, so the lead and backing vocals are one part."
                if first else "SongToMIDI could not split the lead and backing vocals, so they are one part.")
            shutil.rmtree(work / "voices", ignore_errors=True)
    guitar = state.stems.get("guitar")
    if guitar and guitar.path and not guitar.skipped_reason:
        try:
            spread = A.stereo_spread(guitar.path)
            log.info("guitar stereo spread: %.2f", spread)
            if spread >= SPREAD_MIN:
                (work / "sides").mkdir(exist_ok=True)
                left, right = str(work / "sides" / "guitar_left.wav"), str(work / "sides" / "guitar_right.wav")
                A.write_channels(guitar.path, left, right)
                _open_parts(state, guitar, [("left", left), ("right", right)])
                done.append("the left and right guitar")
        except Exception as e:  # noqa: BLE001
            log.warning("could not split the guitar channels: %s", e)
    return done


# ---- 4. notes --------------------------------------------------------------------------------------------------------

def _find_fade(state: RunState, wav: str):
    """The fade-out at the end of the song (dynamics.find_fade), or None. It is measured on the instrument tracks
    without the Vocals track (dynamics.mix_levels), or on the song when it was not separated. It only helps: when it
    fails, there is none."""
    try:
        tracks = [st.path for k, st in state.stems.items()
                  if k not in ("vocals", "song") and st.path and not st.skipped_reason]
        return D.find_fade(D.mix_levels(tracks) if tracks else D.piece_levels(wav)[0])
    except Exception as e:  # noqa: BLE001
        log.warning("could not look for a fade-out: %s", e)
        return None


def _notes(state: RunState, opts: Options, stems: dict[str, str], settings: Settings,
           fade=None) -> dict[str, list[Part]]:
    """fade: the song's fade-out, or a function that finds it (it reads each track, so the step starts first)."""
    secs = state.song_seconds or 180
    todo = [k for k in state.stem_order if k in stems and not state.stems[k].skipped_reason]
    if not todo:
        raise FriendlyError("SongToMIDI found no instruments in this recording, so it has no notes to write down.",
                            "Check that the correct file or song was chosen. A recording with very quiet music can "
                            "also cause this.")
    rate_key = f"notes:{opts.device}"
    per_stem = settings.rate(rate_key) * secs + 2
    # What counts from each track (merge.plan): drum hits from the Drums track only, and only drum hits from it
    want = {k: "all" if k == "song" or not opts.clean_up else "drums" if k == "drums" else "notes" for k in todo}
    weight = {k: DRUMS_WORK if want[k] == "drums" else max(1, len(state.stems[k].subs)) for k in todo}
    state.start("notes", settings.estimate("notes", rate_key, secs, sum(weight.values())),
                phase="Loading the note writer")
    step = state.step("notes")
    step.now, step.progress = {"key": "load-writer"}, 0.0          # the bar starts with the first track
    for k in todo:
        state.stems[k].estimate = per_stem * weight[k]
    from .notes import NoteWriter, out_of_memory

    if callable(fade):
        fade = fade()

    current: list[Stem | None] = [None]

    draft: list[LiveNotes | None] = [None]
    turn = {"run": 0, "runs": 1}                 # a split track is two runs of the note writer

    def measure():
        """The time left, from the speed of the note writer in this run (without the time to load it)."""
        done = step.fraction()
        if done > 0.03:
            step.left = ((time.monotonic() - t_all) * (1 - done) / done, time.monotonic())

    def on_stage(i):
        state.check_stop()
        st = current[0]
        if st is not None:
            st.stage = i
            if i and want[st.key] != "drums":    # the first stage reports how far it is (on_draft)
                st.progress = (turn["run"] + STAGE_AT[min(i, 3)]) / turn["runs"]
                measure()
                step.now = {**step.now, "stage": i, "at": None}

    def on_draft(notes, share, at):
        state.check_stop()
        st = current[0]
        if st is None:
            return
        st.progress = (turn["run"] + STAGE_AT[1] * share) / turn["runs"]
        measure()
        step.now = {**step.now, "stage": 0, "at": min(1.0, at / secs)}
        if draft[0] is not None:                 # the drum hits come from another model, at the end
            draft[0].add(notes, at, share >= 1)
            st.found += len(notes)
            if st.parts:
                st.parts[turn["run"]].found += len(notes)
        step.fact = f"{sum(state.stems[k].notes or state.stems[k].found for k in todo):,} notes"

    device = opts.device
    writer = NoteWriter(device, on_stage)
    writer.on_draft = on_draft
    parts: dict[str, list[Part]] = {}
    failed: list[str] = []
    slow: dict[str, bool] = {}                   # {"slow": True}: the graphics card is full, the processor does the work
    t_all = time.monotonic()
    # finished tracks count whole, the running one by its time spent / time expected
    step.progress_fn = lambda: sum(state.stems[k].fraction() * weight[k] for k in todo) / sum(weight.values())
    for n, k in enumerate(todo, 1):
        state.check_stop()
        st = state.stems[k]
        current[0] = st
        first_stage = 3 if want[k] == "drums" else 0
        st.status, st.started, st.stage = Status.ACTIVE, time.monotonic(), first_stage
        ps: list[Part] = []
        turn["run"], turn["runs"] = 0, max(1, len(st.subs))
        # None: time spent / time expected (the drum model does not report how far it is)
        st.progress = 0.0 if getattr(writer, "measures", False) and want[k] != "drums" else None
        try:
            for turn["run"], (group, path) in enumerate(st.subs or [("", stems[k])]):
                step.now = {"key": "write", "stem": k, "group": group, "n": n, "of": len(todo),
                            "stage": first_stage, **slow}
                part = st.parts[turn["run"]] if st.parts else None
                if part:
                    part.status = Status.ACTIVE
                draft[0] = LiveNotes(state, part.key if part else k, secs) if k != "drums" else None
                before = st.found
                label = f"Track {n} of {len(todo)}: {stem_title(k)}" + (f", {group} part" if group else "")
                step.phase = label
                try:
                    result = writer.transcribe(path, fade, want[k])
                except Exception as e:  # noqa: BLE001
                    if not (out_of_memory(e) and device in ("cuda", "mps")):
                        raise
                    # Too little free graphics memory for this track: the processor does the rest of the tracks.
                    log.warning("the graphics card ran out of memory on %s; writing notes on the processor: %s", k, e)
                    writer.free()
                    device = "cpu"
                    state.check_stop()
                    step.phase = f"{label} (on the processor: the graphics card is full)"
                    writer = NoteWriter(device, on_stage)
                    writer.on_draft = on_draft
                    st.stage, st.found = first_stage, before
                    if part:
                        part.found = 0
                    slow["slow"] = True
                    step.now = {**step.now, "stage": first_stage, "at": None, **slow}
                    result = writer.transcribe(path, fade, want[k])
                here = [Part(t.name, int(t.program), np.asarray(t.notes, np.float64), bool(t.is_drum), group)
                        for t in result.tracks]
                ps += here
                if part:
                    part.notes, part.roll, part.status = sum(len(p.notes) for p in here), roll_of(here), Status.DONE
        except Stopped:
            raise
        except Exception as e:  # noqa: BLE001  (one odd track must not cost the others)
            if state.stop_requested:
                raise Stopped() from e
            if isinstance(e, MemoryError) or out_of_memory(e):
                raise
            log.error("could not write the notes of %s: %s\n%s", k, e, traceback.format_exc())
            st.ended, st.status = time.monotonic(), Status.SKIPPED
            st.skipped_reason = "the note writer could not read this track"
            st.parts = []
            failed.append(k)
            continue
        st.ended, st.status = time.monotonic(), Status.DONE
        parts[k] = ps
        st.notes = sum(len(p.notes) for p in ps)
        st.tracks = [("Drums" if p.is_drum else (f"{p.group} · {p.name}" if p.group else p.name), len(p.notes),
                      density(p.notes, secs, ENV_COLUMNS)) for p in ps]
        st.roll = roll_of(ps)
    writer.free()
    if len(failed) == len(todo):
        raise FriendlyError("The note writer could not read the instrument tracks of this recording.",
                            "Try again. If the problem stays, choose another quality in Settings, or try a different "
                            "recording.")
    done = [k for k in todo if k not in failed]
    if done and device == opts.device:
        runs = sum(weight[k] for k in done)      # a split track is two runs
        settings.learn_rate(rate_key, (time.monotonic() - t_all) / runs, secs)
    total = sum(state.stems[k].notes for k in done)
    state.notes_total = total
    if total == 0:
        raise FriendlyError("SongToMIDI found no notes in this recording.",
                            "A recording with only speech, noise or very quiet music can cause this. Try a different "
                            "recording.")
    if device != opts.device:
        state.save_note = (state.save_note + " " if state.save_note else "") + \
            "The graphics card did not have enough free memory, so SongToMIDI wrote some notes on the processor."
    if failed:
        state.save_note = (state.save_note + " " if state.save_note else "") + \
            "SongToMIDI could not write the notes of these tracks: " + ", ".join(stem_title(k) for k in failed) + "."
    state.finish("notes", f"Wrote down {total:,} notes from {len(done)} track{'s' if len(done) != 1 else ''}",
                 f"{total:,} notes")
    return parts


# ---- 5. combine ------------------------------------------------------------------------------------------------------

def _combine(state: RunState, opts: Options, parts: dict[str, list[Part]], fade=None, wav: str = "", stems=None):
    state.start("combine", 3 + 0.03 * (state.song_seconds or 0), phase="Joining the tracks and removing leaks")
    state.step("combine").now = {"key": "combine"}
    # The leak check between tracks listens to the separated audio of each track (and of each part of a split track).
    paths = {}
    for k, st in state.stems.items():
        if st.path and k != "song":
            paths[(k, "")] = st.path
            for group, sub in st.subs:
                paths[(k, group)] = sub
    levels = A.PitchLevels(paths)
    try:
        planned = plan(parts, opts.clean_up, opts.split, level=levels if len(paths) > 1 else None, rise=levels.rise)
        planned = _dynamics(state, planned, fade, levels)
    finally:
        levels.close()
    step = state.step("combine")
    step.phase, step.now = "Finding the nearest sounds", {"key": "sounds"}
    planned = sounds.choose(planned, paths, state.song_seconds or 0.0, state.check_stop)
    state.merge_lines = [line for _, _, line in planned]
    pm = build_midi(planned)
    curve = D.expression(fade)
    if curve:
        import pretty_midi

        for ins in pm.instruments:
            if not ins.is_drum:
                ins.control_changes += [pretty_midi.ControlChange(11, v, t) for t, v in curve]
    secs = state.song_seconds or 1
    # The window shows these tracks from now on, before the beats are found and the file is saved (worker.view_of)
    state.final_rolls = [roll_of([p]) for _stem, p, line in planned if line.kept]
    state.final_tracks = [(line.name, line.notes, density(p.notes, secs, ENV_COLUMNS), stem)
                          for stem, p, line in planned if line.kept]
    step.phase, step.now = "Finding the tempo and the beats", {"key": "beats"}
    grid, spec = _beats(state, opts, planned, wav)
    state.score = _score(opts, planned, grid)
    if grid is not None and state.score:
        step.now = {"key": "sections"}
        state.yamaha = _sections(state, opts, planned, grid, spec, fade is not None, wav, stems)
    kept = sum(1 for line in state.merge_lines if line.kept)
    folded = [line for line in state.merge_lines if line.into]
    removed = [line for line in state.merge_lines if not line.kept and not line.into and line.notes]
    msg = f"{kept} tracks in one MIDI file"
    if folded:
        msg += f"; moved {len(folded)} mislabeled part{'s' if len(folded) != 1 else ''} into the right track"
    if removed:
        msg += f"; removed {len(removed)} leak{'s' if len(removed) != 1 else ''} ({sum(r.notes for r in removed):,} notes)"
    state.finish("combine", msg, f"{kept} track{'s' if kept != 1 else ''}")
    return pm, planned


def _dynamics(state: RunState, planned, fade, levels):
    """The kept parts with the real dynamics of the song: their last notes ring on as long as their track still holds
    the pitch, a pitched note's velocity is the level of its track, and drum hits in a fade-out get quieter with it
    (see dynamics.py; the fade of the pitched tracks is an expression curve, added in _combine). Each part keeps its
    notes when its track cannot be read."""
    secs = state.song_seconds or 0.0
    files: dict[tuple[str, str], str] = {}
    for k, st in state.stems.items():
        if st.path:
            files[(k, "")] = st.path
            for group, sub in st.subs:
                files[(k, group)] = sub
    piece_levels: dict[str, np.ndarray] = {}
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
                    notes, n = D.ring_out(notes, lambda t, pitch: levels(stem, p.group, t, pitch), secs)
                    longer += n
                if path:
                    if path not in piece_levels:
                        piece_levels[path] = D.piece_levels(path)[0]
                    notes[:, 3] = D.velocities(notes, piece_levels[path], fade)
        except Exception as e:  # noqa: BLE001
            log.warning("could not measure the level of %s: %s", line.name or stem, e)
            notes = np.asarray(p.notes, np.float64).reshape(-1, 4)
        out.append((stem, replace(p, notes=notes), line))
    if longer:
        log.info("%d last notes ring on", longer)
    return out


def _note_parts(planned) -> list:
    from .score import PartIn

    return [PartIn(line.name, stem, p.is_drum, np.asarray(p.notes, np.float64), int(p.program))
            for stem, p, line in planned if line.kept and len(p.notes)]


def _beats(state: RunState, opts: Options, planned, wav: str):
    """(the beats and bar lines heard in the recording, its spectrogram), or (None, None): then the notes alone give the
    beats (score.find_beats)."""
    parts = _note_parts(planned)
    if not wav or not parts:
        return None, None
    from . import beats

    step = state.step("combine")
    base = min(0.6, step.fraction())             # the bar never goes back

    def on_piece(i, n):
        state.check_stop()
        step.progress = base + (0.92 - base) * i / n

    try:
        grid, spec = beats.find(wav, parts, opts.device if opts.device == "cuda" else "cpu", on_piece)
    except Stopped:
        raise
    except Exception:  # noqa: BLE001
        log.exception("could not listen for the beats; the notes give them")
        return None, None
    if grid is None:
        log.info("no steady beat in the recording")
        return None, None
    log.info("beats: %d, %d in a bar%s, %.0f %% of the bar lines heard clearly", len(grid.times), grid.meter,
             " (6/8)" if grid.eighths else "", 100 * grid.sure)
    return grid, spec


def _sections(state: RunState, opts: Options, planned, grid, spec, fades: bool, wav: str, stems) -> dict | None:
    """What the Yamaha screen needs: the sections, the chords and the notes. It is extra: the MIDI file is saved without
    it, too."""
    from . import chords, sections, yamaha

    try:
        parts = _note_parts(planned)
        found_chords = chords.find(parts, grid.times, grid.numbers, grid.meter)
        found = sections.choose(spec, grid, parts, found_chords, fades, _parts_heard(state, opts, stems or {}))
        if not found["sections"]:
            return None
        out = yamaha.prepare(planned, grid, found, found_chords, state.score["key"],
                             opts.song.title or "", opts.song.artist or "", state.song_seconds or 0.0, _loud(grid, stems or {}))
        out["audio"] = _listen_files(wav, stems or {}) if (state.song_seconds or 0) <= LISTEN_MAX else {}
        log.info("sections: %s", ", ".join(f"{s['name']} {s['bar'] + 1}+{s['bars']}" for s in out["sections"]))
        return out
    except Stopped:
        raise
    except Exception:  # noqa: BLE001
        log.exception("could not find the sections")
        return None


def _parts_heard(state: RunState, opts: Options, stems: dict[str, str]) -> dict | None:
    """The parts of the song (intro, verse, chorus ...) that the network hears in the separated instruments (sections.hear). None: the
    song is not separated; then the sections come from the phrases that sound alike."""
    from . import sections

    step = state.step("combine")
    base = step.fraction()

    def on_piece(i, n):
        state.check_stop()
        step.progress = max(base, base + (0.97 - base) * i / n)

    try:
        return sections.hear({k: p for k, p in stems.items() if p and os.path.exists(p)}, opts.device if opts.device == "cuda" else "cpu", on_piece)
    except Stopped:
        raise
    except Exception:  # noqa: BLE001
        log.exception("could not listen for the parts of the song; the phrases give the sections")
        return None


def _loud(grid, stems: dict[str, str]) -> dict:
    """How loud each instrument track is in each bar, for the balance of the style. {}: the usual balance."""
    from . import balance
    from .sections import edges

    try:
        paths = {k: p for k, p in stems.items() if k not in ("vocals", "song") and p and os.path.exists(p)}
        return balance.heard(paths, [float(grid.times[x]) for x in edges(grid)])
    except Exception:  # noqa: BLE001
        log.exception("could not measure the instrument tracks; the style gets the usual balance")
        return {}


def _listen_files(wav: str, stems: dict[str, str]) -> dict:
    """The sound of each instrument (Ogg Vorbis, about 1 MB a minute), for the keyboard buttons on the style page: the page
    plays them together and can switch each one off. -> {"folder", "files": {track: file name}}. The window process moves
    the folder into the history (history.py)."""
    from concurrent.futures import ThreadPoolExecutor

    import soundfile as sf

    use = {k: p for k, p in stems.items() if p and os.path.exists(p)} or {"song": wav}
    folder = cache_dir() / "sections" / str(os.getpid())

    def write(item):
        key, path = item
        with sf.SoundFile(path) as f, sf.SoundFile(str(folder / f"{key}.ogg"), "w", f.samplerate, f.channels, "VORBIS",
                                                   format="OGG") as out:
            loud = 0.0
            for block in f.blocks(1 << 16, dtype="float32", always_2d=True):
                loud = max(loud, float(np.abs(block).max(initial=0.0)))
                out.write(np.clip(block, -1, 1))
        return key if loud > 0.003 else ""                    # an instrument that is not in the song has no file

    try:
        shutil.rmtree(folder, ignore_errors=True)
        folder.mkdir(parents=True)
        with ThreadPoolExecutor(3) as pool:
            done = [k for k in pool.map(write, use.items()) if k]
        return {"folder": str(folder), "files": {k: f"{k}.ogg" for k in done}}
    except Exception as e:  # noqa: BLE001  (the sections still work without the sound)
        log.warning("could not keep the sound of the instruments: %s", e)
        shutil.rmtree(folder, ignore_errors=True)
        return {}


def _score(opts: Options, planned, grid=None) -> dict | None:
    """The score sheet. It is extra: when it cannot be written, the MIDI file is still saved."""
    from . import score as sc

    try:
        parts = _note_parts(planned)
        if not parts:
            return None
        return sc.build(parts, opts.song.title or "", opts.song.artist or "", grid)
    except Exception:  # noqa: BLE001
        log.exception("could not write the score sheet")
        return None


# ---- 6. save ---------------------------------------------------------------------------------------------------------

def _replace(src, dst, tries: int = 6):
    """os.replace that waits a moment when Windows reports the file as in use (a virus scanner, a cloud folder or the
    search index can hold a new file for a short time)."""
    for i in range(tries):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if i == tries - 1:
                raise
            time.sleep(0.1 * (i + 1))


def _write_whole(dst: str, write):
    """write(tmp) to a temporary file beside dst, then put it in place in one step: a crash or a full disk never
    leaves half a file under the real name."""
    tmp = f"{dst}.{os.getpid()}.part"
    try:
        write(tmp)
        _replace(tmp, dst)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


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


def _save(state: RunState, opts: Options, pm, original: str, stems: dict[str, str], work: Path):
    state.start("save", 2, phase="Writing the MIDI file")
    state.step("save").now = {"key": "save"}
    if state.score:
        from .score import apply_to_midi

        try:
            state.audio_shift = apply_to_midi(pm, state.score)
            scales = getattr(pm, "_tick_scales", None) or []
            if scales:
                state.midi_tempo = (60.0 / (scales[0][1] * pm.resolution), len(scales) > 1)
        except Exception:  # noqa: BLE001  (the file still plays the same with the plain 120 BPM grid)
            log.exception("could not write the beats into the MIDI file")
    out_dir = Path(opts.out_dir)
    name = A.safe_file_name(opts.file_name or "song.mid")
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
        path = A.unique_path(str(out_dir / name))
        _write_whole(path, pm.write)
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
                _write_whole(path, pm.write)
                break
            except OSError as e2:
                log.warning("could not save in %s: %s", out_dir, e2)
                path = None
        if path is None:
            if getattr(e, "errno", None) == 28:
                raise FriendlyError("The disk is full, so the MIDI file could not be saved.",
                                    "Free up some space (a few GB) and try again.") from e
            raise FriendlyError("SongToMIDI could not save the MIDI file in any folder.",
                                "Choose another folder in Settings, then try again.") from e
        state.save_note = (state.save_note + " " if state.save_note else "") + \
            f"SongToMIDI could not save in {wanted} ({e.strerror or e}), so it saved the files in {out_dir}."
    state.output_path = path
    base = os.path.splitext(path)[0]
    mp3 = state.extra_mp3
    if opts.keep in ("mp3", "all") and mp3 and os.path.exists(mp3):
        try:
            dst = A.unique_path(base + ".mp3")
            _write_whole(dst, lambda tmp: _copy_audio(mp3, tmp, state.audio_shift))
            state.extras.append(dst)
        except OSError as e:          # the MIDI file is saved: a missing MP3 is no failure
            log.warning("could not save the MP3: %s", e)
            state.save_note = (state.save_note + " " if state.save_note else "") + \
                f"The MP3 file could not be saved ({e.strerror or e})."
    if opts.score and state.score:
        from .score import to_musicxml

        try:
            dst = A.unique_path(base + ".musicxml")
            text = to_musicxml(state.score)

            def write_xml(tmp):
                with open(tmp, "w", encoding="utf-8", newline="\n") as f:
                    f.write(text)
            _write_whole(dst, write_xml)
            state.extras.append(dst)
            state.musicxml_path = dst
        except Exception:  # noqa: BLE001
            log.exception("could not save the score sheet")
    if opts.keep == "all" and "song" not in stems:
        folder = Path(A.unique_path(base + " - instrument tracks"))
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
            _replace(partial, folder)
            state.extras.append(str(folder))
        except OSError as e:          # the MIDI file is saved: missing instrument tracks are no failure
            log.warning("could not save the instrument tracks: %s", e)
            shutil.rmtree(partial, ignore_errors=True)
            state.save_note = (state.save_note + " " if state.save_note else "") + \
                f"The instrument tracks could not be saved ({e.strerror or e})."
    state.finish("save", f"Saved {os.path.basename(path)}")
