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
    score: bool = False              # also save the score sheet as a MusicXML file
    clean_up: bool = True
    device: str = "cpu"
    extra: dict = field(default_factory=dict)


class FriendlyError(Exception):
    def __init__(self, message: str, hint: str = ""):
        super().__init__(message)
        self.hint = hint


def run(state: RunState, opts: Options, settings: Settings):
    """Runs every step. Errors end up in state.error (in plain words) and in the log file."""
    # the process id in the name tells the next start whether this folder still belongs to a running conversion
    work = Path(tempfile.mkdtemp(prefix=f"{WORK_PREFIX}{os.getpid()}-", dir=cache_dir()))
    log.info("work folder %s, options %s", work, opts)
    try:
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
    return f"Something went wrong: {text[:300]}", "The full details are in the log file shown below."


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
    if s.path:
        state.start("download", 5, phase="Reading your audio file")
        original = s.path
        summary = f"Opened {os.path.basename(original)}"
        if opts.keep in ("mp3", "all"):            # "MIDI file and the song as MP3": also for a file of your own
            if original.lower().endswith(".mp3"):
                state.extra_mp3 = original
            else:
                step.phase = "Making an MP3 of your file (320 kbps)"
                mp3 = str(work / "song.mp3")
                A.to_mp3(original, mp3, {"title": s.title, "artist": s.artist, "album": s.album})
                state.extra_mp3 = mp3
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
        step.progress, step.phase, step.detail, step.sub = 0.8, "Making a high-quality MP3 (320 kbps)", f"source: {quality}", 1
        mp3 = str(work / "song.mp3")
        A.to_mp3(original, mp3, {"title": s.title, "artist": s.artist, "album": s.album})
        state.extra_mp3 = mp3
        summary = f"Downloaded the best audio ({quality}) and saved a 320 kbps MP3" + note

    step.phase, step.sub = "Getting the audio ready for the next step", 2
    step.progress = 0.92 if step.progress is not None else None
    wav = str(work / "song.wav")
    try:
        A.to_wav(original, wav)
    except Exception as e:  # noqa: BLE001
        raise FriendlyError("This file could not be read as audio.", "Try a different file (MP3, WAV, FLAC or M4A).") from e
    x, rate = A.read_mono(wav)
    state.song_seconds = len(x) / rate
    if state.song_seconds > MAX_SECONDS:
        raise FriendlyError(f"This recording is {clock(state.song_seconds)} long. SongToMIDI accepts recordings of up "
                            "to 2 hours.", "Cut the recording into shorter parts with an audio program, then open "
                            "each part.")
    if state.song_seconds < 1:
        raise FriendlyError("This file has no sound in it.", "Try a different file.")
    env = A.envelope(x, ENV_COLUMNS)
    state.song_env_scale = max(1e-9, float(np.percentile(env, 99)))
    state.song_envelope = np.clip(env / state.song_env_scale, 0, 1)
    state.song_rms = A.rms(x)
    state.finish("download", f"{summary} · {clock(state.song_seconds)} long")
    return original, wav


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
            raise FriendlyError(msg, f"{hint}\n(Details: {str(e)[:200]})") from e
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
    raise FriendlyError(msg, f"{hint}\n(Details: {details[:200]})")


# ---- 3. split --------------------------------------------------------------------------------------------------------

def _split(state: RunState, opts: Options, wav: str, work: Path, settings: Settings) -> dict[str, str]:
    from .separate import first_use_seconds, model, needs_download, separate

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
            step.progress = done / total
            step.detail = f"listening at {clock(secs * done / total)} of {clock(secs)}"

    t0 = time.monotonic()
    try:
        stems = separate(wav, str(work / "stems"), choice, models_dir, progress)
    except Exception as e:  # noqa: BLE001
        if "out of memory" in str(e).lower():
            raise FriendlyError("The graphics card ran out of memory while separating.",
                                "Close other programs that use the graphics card, or choose “Good quality”.") from e
        raise
    work_secs = time.monotonic() - (t_work[0] or t0)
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
    from .notes import NoteWriter

    secs = state.song_seconds or 180
    todo = [k for k in state.stem_order if k in stems and not state.stems[k].skipped_reason]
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

    writer = NoteWriter(opts.device, on_stage)
    parts: dict[str, list[Part]] = {}
    t_all = time.monotonic()
    if todo:   # finished tracks count whole, the running one by its time spent / time expected
        step.progress_fn = lambda: sum(state.stems[k].fraction() for k in todo) / len(todo)
    for n, k in enumerate(todo, 1):
        state.check_stop()
        st = state.stems[k]
        current[0] = st
        st.status, st.started, st.stage = Status.ACTIVE, time.monotonic(), 0
        step.phase = f"Track {n} of {len(todo)}: {stem_title(k)}"
        result = writer.transcribe(stems[k])
        st.ended, st.status = time.monotonic(), Status.DONE
        ps = [Part(t.name, int(t.program), np.asarray(t.notes, np.float64), bool(t.is_drum)) for t in result.tracks]
        parts[k] = ps
        st.notes = sum(len(p.notes) for p in ps)
        st.tracks = [("Drums" if p.is_drum else p.name, len(p.notes), density(p.notes, secs, ENV_COLUMNS)) for p in ps]
        st.roll = roll_of(ps)
    writer.free()
    if todo:
        settings.learn_rate(rate_key, (time.monotonic() - t_all) / len(todo), secs)
    total = sum(state.stems[k].notes for k in todo)
    state.notes_total = total
    state.finish("notes", f"Wrote down {total:,} notes from {len(todo)} track{'s' if len(todo) != 1 else ''}")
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

def _write_whole(dst: str, write):
    """write(tmp) to a temporary file beside dst, then put it in place in one step: a crash or a full disk never
    leaves half a file under the real name."""
    tmp = f"{dst}.{os.getpid()}.part"
    try:
        write(tmp)
        os.replace(tmp, dst)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _save(state: RunState, opts: Options, pm, original: str, stems: dict[str, str], work: Path):
    state.start("save", 2, phase="Writing the MIDI file")
    if state.score:
        from .score import apply_to_midi

        try:
            apply_to_midi(pm, state.score)
        except Exception:  # noqa: BLE001  (the file still plays the same with the plain 120 BPM grid)
            log.exception("could not write the beats into the MIDI file")
    out_dir = Path(opts.out_dir)
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
        path = A.unique_path(str(out_dir / opts.file_name))
        _write_whole(path, pm.write)
    except OSError as e:
        # Windows "Controlled folder access", a full or removed drive: keep the work, save it in the home folder
        log.warning("could not save in %s: %s", out_dir, e)
        wanted, out_dir = out_dir, Path.home() / "SongToMIDI files"
        out_dir.mkdir(parents=True, exist_ok=True)
        path = A.unique_path(str(out_dir / opts.file_name))
        _write_whole(path, pm.write)
        state.save_note = (state.save_note + " " if state.save_note else "") + \
            f"SongToMIDI could not save in {wanted} ({e.strerror or e}), so it saved the files in {out_dir}."
    state.output_path = path
    base = os.path.splitext(path)[0]
    mp3 = state.extra_mp3
    if opts.keep in ("mp3", "all") and mp3 and os.path.exists(mp3):
        try:
            dst = A.unique_path(base + ".mp3")
            _write_whole(dst, lambda tmp: shutil.copyfile(mp3, tmp))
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
        except Exception:  # noqa: BLE001
            log.exception("could not save the score sheet")
    if opts.keep == "all" and "song" not in stems:
        folder = Path(A.unique_path(base + " - instrument tracks"))
        partial = Path(f"{folder}.{os.getpid()}.part")
        try:
            partial.mkdir(parents=True, exist_ok=True)
            for k, p in stems.items():
                shutil.copyfile(p, partial / f"{stem_title(k)}.wav")
            os.replace(partial, folder)
            state.extras.append(str(folder))
        except OSError as e:          # the MIDI file is saved: missing instrument tracks are no failure
            log.warning("could not save the instrument tracks: %s", e)
            shutil.rmtree(partial, ignore_errors=True)
            state.save_note = (state.save_note + " " if state.save_note else "") + \
                f"The instrument tracks could not be saved ({e.strerror or e})."
    state.finish("save", f"Saved {os.path.basename(path)}")
