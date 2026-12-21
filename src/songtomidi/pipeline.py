"""The six steps, one after another, writing everything the screen shows into a RunState."""
from __future__ import annotations

import logging
import os
import shutil
import tempfile
import time
import traceback
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from . import audio as A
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
LONG_SECONDS = 15 * 60     # from this length the window says that it takes long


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
        parts = _notes(state, opts, stems, settings)
        state.check_stop()
        pm, planned = _combine(state, opts, parts)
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
        original = s.path
        summary = f"Opened {os.path.basename(original)}"
    else:
        state.start("download", 15, phase="Downloading the best-quality audio")

        def progress(done, total, speed):
            state.check_stop()
            step.progress = (done / total * 0.8) if total else None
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

    step.phase, step.sub = "Getting the audio ready for the next step", 2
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
    state.finish("download", f"{summary} · {clock(state.song_seconds)} long")
    return original, wav


SILENT_RMS = 1e-4          # quieter than about -80 dB over the whole recording: silence (or nearly)


def _get_note_writer(state: RunState, opts: Options):
    """The note writer's files (about 110 MB, a one-time download) must be on this computer before the long
    separation starts: a failed download then costs seconds, not the whole separation."""
    from .notes import DOWNLOAD_MB, prepare_weights, weights_missing

    step = state.step("download")
    if weights_missing():
        step.phase, step.progress = f"Getting the note writer (one-time download, about {DOWNLOAD_MB} MB)", None

        def on_file(i, n):
            state.check_stop()
            step.detail = f"file {i + 1} of {n}"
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
    from .separate import first_use_seconds, model, needs_download, passes, separate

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
    state.start("split", estimate + first_use_seconds(choice, models_dir),
                phase=("Getting the separation model (one-time download)" if first_time else "Loading the separation model"))
    step = state.step("split")
    t_work = [None]
    # A Demucs model goes through the song twice, each time with a progress bar from 0 to the end: count the passes,
    # so the bar on the screen goes from 0 to 100 % once and never jumps back.
    total_passes = passes(choice)
    bar = {"passes": 0, "last": None}

    def progress(kind, done, total):
        state.check_stop()
        if kind == "download":
            step.phase = "Getting the separation model (one-time download)"
            step.detail = f"{done / 1e6:.0f} MB" + (f" of {total / 1e6:.0f} MB" if total else "")
            step.progress = None
            return
        if t_work[0] is None:
            t_work[0] = time.monotonic()
        step.phase = "Listening and pulling the instruments apart"
        if total:
            if bar["last"] is not None and done < bar["last"]:
                bar["passes"] += 1
            bar["last"] = done
            whole = max(total_passes, bar["passes"] + 1)
            fraction = min(1.0, (bar["passes"] + done / total) / whole)
            step.progress = max(step.progress or 0.0, fraction)
            step.detail = f"listening at {clock(secs * step.progress)} of {clock(secs)}"

    t0 = time.monotonic()
    device = opts.device
    try:
        try:
            stems = separate(wav, str(work / "stems"), choice, models_dir, progress, device=device)
        except Exception as e:  # noqa: BLE001
            if not (out_of_memory(e) and device in ("cuda", "mps")):
                raise
            # The graphics card has too little free memory for this song: do it again on the processor. It is
            # slower, but the song gets done.
            log.warning("the graphics card ran out of memory while separating; separating on the processor: %s", e)
            state.check_stop()
            shutil.rmtree(work / "stems", ignore_errors=True)
            bar.update(passes=0, last=None)
            step.progress = None
            step.phase = "The graphics card is full: separating on the processor (slower)"
            device = "cpu"
            stems = separate(wav, str(work / "stems"), choice, models_dir, progress, device=device)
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

    step.phase, step.detail = "Measuring each instrument", ""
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
    state.finish("split", f"Separated {len(stems)} tracks; heard {', '.join(found) or 'nothing clear'}")
    return stems


# ---- 4. notes --------------------------------------------------------------------------------------------------------

def _notes(state: RunState, opts: Options, stems: dict[str, str], settings: Settings) -> dict[str, list[Part]]:
    from .notes import NoteWriter, out_of_memory

    secs = state.song_seconds or 180
    todo = [k for k in state.stem_order if k in stems and not state.stems[k].skipped_reason]
    if not todo:
        raise FriendlyError("SongToMIDI found no instruments in this recording, so it has no notes to write down.",
                            "Check that the correct file or song was chosen. A recording with very quiet music can "
                            "also cause this.")
    rate_key = f"notes:{opts.device}"
    per_stem = settings.rate(rate_key) * secs + 2
    state.start("notes", settings.estimate("notes", rate_key, secs, max(1, len(todo))), phase="Loading the note writer")
    step = state.step("notes")
    for k in todo:
        state.stems[k].estimate = per_stem

    current: list[Stem | None] = [None]

    def on_stage(i):
        state.check_stop()
        if current[0] is not None:
            current[0].stage = i

    device = opts.device
    writer = NoteWriter(device, on_stage)
    parts: dict[str, list[Part]] = {}
    failed: list[str] = []
    t_all = time.monotonic()
    # finished tracks count whole, the running one by its time spent / time expected
    step.progress_fn = lambda: sum(state.stems[k].fraction() for k in todo) / len(todo)
    for n, k in enumerate(todo, 1):
        state.check_stop()
        st = state.stems[k]
        current[0] = st
        st.status, st.started, st.stage = Status.ACTIVE, time.monotonic(), 0
        step.phase = f"Track {n} of {len(todo)}: {stem_title(k)}"
        try:
            try:
                result = writer.transcribe(stems[k])
            except Exception as e:  # noqa: BLE001
                if not (out_of_memory(e) and device in ("cuda", "mps")):
                    raise
                # Too little free graphics memory for this track: the processor does the rest of the tracks.
                log.warning("the graphics card ran out of memory on %s; writing notes on the processor: %s", k, e)
                writer.free()
                device = "cpu"
                state.check_stop()
                step.phase = f"Track {n} of {len(todo)}: {stem_title(k)} (on the processor: the graphics card is full)"
                writer = NoteWriter(device, on_stage)
                st.started, st.stage = time.monotonic(), 0
                result = writer.transcribe(stems[k])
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
            failed.append(k)
            continue
        st.ended, st.status = time.monotonic(), Status.DONE
        ps = [Part(t.name, int(t.program), np.asarray(t.notes, np.float64), bool(t.is_drum)) for t in result.tracks]
        parts[k] = ps
        st.notes = sum(len(p.notes) for p in ps)
        st.tracks = [("Drums" if p.is_drum else p.name, len(p.notes), density(p.notes, secs, ENV_COLUMNS)) for p in ps]
        st.roll = roll_of(ps)
    writer.free()
    if len(failed) == len(todo):
        raise FriendlyError("The note writer could not read the instrument tracks of this recording.",
                            "Try again. If the problem stays, choose another quality in Settings, or try a different "
                            "recording.")
    done = [k for k in todo if k not in failed]
    if done and device == opts.device:
        settings.learn_rate(rate_key, (time.monotonic() - t_all) / len(done), secs)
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
    state.finish("notes", f"Wrote down {total:,} notes from {len(done)} track{'s' if len(done) != 1 else ''}")
    return parts


# ---- 5. combine ------------------------------------------------------------------------------------------------------

def _combine(state: RunState, opts: Options, parts: dict[str, list[Part]]):
    state.start("combine", 2, phase="Joining the tracks and removing leaks")
    planned = plan(parts, opts.clean_up)
    state.merge_lines = [line for _, _, line in planned]
    pm = build_midi(planned)
    secs = state.song_seconds or 1
    state.final_tracks = [(line.name, line.notes, density(p.notes, secs, ENV_COLUMNS), stem)
                          for stem, p, line in planned if line.kept]
    state.final_rolls = [roll_of([p]) for _stem, p, line in planned if line.kept]
    state.score = _score(opts, planned)
    kept = sum(1 for line in state.merge_lines if line.kept)
    folded = [line for line in state.merge_lines if line.into]
    removed = [line for line in state.merge_lines if not line.kept and not line.into and line.notes]
    msg = f"{kept} tracks in one MIDI file"
    if folded:
        msg += f"; moved {len(folded)} mislabeled part{'s' if len(folded) != 1 else ''} into the right track"
    if removed:
        msg += f"; removed {len(removed)} leak{'s' if len(removed) != 1 else ''} ({sum(r.notes for r in removed):,} notes)"
    state.finish("combine", msg)
    return pm, planned


def _score(opts: Options, planned) -> dict | None:
    """The score sheet. It is extra: when it cannot be written, the MIDI file is still saved."""
    from . import score as sc

    try:
        parts = [sc.PartIn(line.name, stem, p.is_drum, np.asarray(p.notes, np.float64), int(p.program))
                 for stem, p, line in planned if line.kept and len(p.notes)]
        if not parts:
            return None
        return sc.build(parts, opts.song.title or "", opts.song.artist or "")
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
            _replace(partial, folder)
            state.extras.append(str(folder))
        except OSError as e:          # the MIDI file is saved: missing instrument tracks are no failure
            log.warning("could not save the instrument tracks: %s", e)
            shutil.rmtree(partial, ignore_errors=True)
            state.save_note = (state.save_note + " " if state.save_note else "") + \
                f"The instrument tracks could not be saved ({e.strerror or e})."
    state.finish("save", f"Saved {os.path.basename(path)}")
