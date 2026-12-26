"""ffmpeg (the copy imageio-ffmpeg ships, else one from the PATH), conversions, and loudness envelopes for the
pictures."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from functools import lru_cache

import numpy as np


@lru_cache(maxsize=1)
def ffmpeg_exe() -> str:
    """The ffmpeg that comes with SongToMIDI (it can always make MP3 files). An ffmpeg on the PATH can be an old or
    reduced build, so it is used only when the bundled copy is not there."""
    try:
        import imageio_ffmpeg

        exe = imageio_ffmpeg.get_ffmpeg_exe()
        if exe and os.path.isfile(exe):
            return exe
    except Exception:  # noqa: BLE001
        pass
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    raise RuntimeError("ffmpeg is missing")


def ensure_ffmpeg_on_path():
    """audio-separator (and dettato, for some formats) call a program named plain "ffmpeg". Put the bundled copy under
    that name in the cache folder and put that folder first on this process's PATH, so they use the same ffmpeg."""
    from .settings import cache_dir

    try:
        src = ffmpeg_exe()
    except RuntimeError:
        return
    folder = cache_dir() / "bin"
    if os.path.dirname(os.path.abspath(src)) == str(folder) or shutil.which("ffmpeg") == str(
            folder / ("ffmpeg.exe" if sys.platform == "win32" else "ffmpeg")):
        return
    folder.mkdir(parents=True, exist_ok=True)
    dst = folder / ("ffmpeg.exe" if sys.platform == "win32" else "ffmpeg")
    if not dst.exists() or dst.stat().st_size != os.path.getsize(src):
        tmp = dst.with_name(dst.name + ".tmp")
        try:
            if tmp.exists():
                tmp.unlink()
            try:
                os.link(src, tmp)                  # no copy needed on the same disk
            except OSError:
                shutil.copyfile(src, tmp)
                os.chmod(tmp, 0o755)
            os.replace(tmp, dst)
        except OSError:
            if not dst.exists():
                return                             # the programs use the ffmpeg on the PATH, if there is one
    os.environ["PATH"] = str(folder) + os.pathsep + os.environ.get("PATH", "")


FFMPEG_TIMEOUT = 3600       # seconds: even a 2-hour recording takes a few minutes; more means that ffmpeg hangs


def _run(args: list[str], timeout: float = FFMPEG_TIMEOUT):
    flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    try:
        run = subprocess.run([ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-nostdin", "-y", *args],
                             capture_output=True, creationflags=flags, timeout=timeout)
    except subprocess.TimeoutExpired as e:      # subprocess.run ends ffmpeg before it raises
        raise RuntimeError(f"ffmpeg did not finish in {timeout:.0f} s") from e
    if run.returncode:
        raise RuntimeError("ffmpeg: " + run.stderr.decode(errors="replace").strip()[-800:])


def _later(seconds: float) -> list[str]:
    """ffmpeg: the sound starts `seconds` later (silence before it), or earlier when `seconds` < 0 (the start is cut)."""
    return ["-af", f"adelay=delays={round(seconds * 1000)}:all=1"] if seconds >= 0 else ["-ss", f"{-seconds:.3f}"]


def to_mp3(src: str, dst: str, tags: dict[str, str], later: float = 0.0):
    """The highest-quality MP3 there is: 320 kbps constant bit rate, 44.1 kHz. later: see _later."""
    meta = [x for k, v in tags.items() if v for x in ("-metadata", f"{k}={v}")]
    move = _later(later) if abs(later) >= 0.0005 else []
    _run(["-i", src, *move, "-vn", "-map_metadata", "-1", *meta, "-codec:a", "libmp3lame", "-b:a", "320k", "-ar", "44100", "-f", "mp3", dst])


WAV_CODECS = {"PCM_16": "pcm_s16le", "PCM_24": "pcm_s24le", "PCM_32": "pcm_s32le", "FLOAT": "pcm_f32le",
              "DOUBLE": "pcm_f64le"}


def shifted(src: str, dst: str, seconds: float):
    """A copy of an MP3 or WAV file that lines up with the MIDI file, whose bar 1 starts at 0 s (_later). The MP3 stays 320 kbps; a WAV
    file keeps its sample format."""
    if src.lower().endswith(".wav"):
        import soundfile as sf

        codec = ["-c:a", WAV_CODECS.get(sf.info(src).subtype, "pcm_s16le"), "-f", "wav"]
    else:
        codec = ["-codec:a", "libmp3lame", "-b:a", "320k", "-ar", "44100", "-f", "mp3"]
    _run(["-i", src, *_later(seconds), "-vn", "-map_metadata", "0", *codec, dst])


def to_wav(src: str, dst: str, max_seconds: float):
    """Lossless 44.1 kHz stereo for the separation model (made from the original download, not from the MP3). At most
    max_seconds are written: a very long recording does not fill the disk before its length is known."""
    _run(["-i", src, "-vn", "-t", f"{max_seconds:.0f}", "-ac", "2", "-ar", "44100", "-c:a", "pcm_s16le", dst])


def wav_seconds(path: str) -> float:
    """The length of a WAV file, from its header (nothing is read into memory)."""
    import soundfile as sf

    info = sf.info(path)
    return info.frames / float(info.samplerate or 1)


def read_mono(path: str) -> tuple[np.ndarray, int]:
    """(both channels as one, samples a second). A recording with one channel upside down would be silent then: its left channel."""
    import soundfile as sf

    x, rate = sf.read(path, dtype="float32", always_2d=True)
    both = x.mean(1)
    if x.shape[1] == 2 and rms(both[::16]) < 0.05 * rms(x[::16, 0]):
        both = x[:, 0].copy()
    return both, int(rate)


def stereo_spread(path: str) -> float:
    """How different the left and the right channel are: RMS of the side signal / RMS of the mid signal. 0 for a
    sound in the middle; about 1 when the two channels hold two different sounds (two guitars panned apart)."""
    import soundfile as sf

    x, _ = sf.read(path, dtype="float32", always_2d=True)
    if x.shape[1] < 2 or not len(x):
        return 0.0
    left, right = x[:, 0].astype(np.float64), x[:, 1].astype(np.float64)
    mid = rms((left + right) / 2)
    return rms((left - right) / 2) / mid if mid > 1e-6 else 0.0


def write_channels(path: str, left_path: str, right_path: str):
    """The left and the right channel of a stereo file as two mono files (same rate and sample format)."""
    import soundfile as sf

    info = sf.info(path)
    x, rate = sf.read(path, dtype="float32", always_2d=True)
    for i, dst in ((0, left_path), (1, right_path)):
        sf.write(dst, x[:, min(i, x.shape[1] - 1)], rate, subtype=info.subtype, format="WAV")


def without_voice(song: str, tracks: dict[str, str], dst: str):
    """The song with no singer, as a WAV or Ogg Vorbis file (dst). tracks: {instrument: its separated sound}, with "vocals". The voice is taken out of the
    recording: so what the separation did not put into any track is still there. All separated instruments together lose it, and sound hollow.
    The separation library turns each track down when its loudest sample is over 0.9, and some models turn the whole song down first. So the voice gets
    its level in the song back (least squares over all tracks), else a soft copy of it stays."""
    import soundfile as sf

    names = ["vocals", *(k for k in tracks if k not in ("vocals", "song"))]
    files = [sf.SoundFile(song), *(sf.SoundFile(tracks[k]) for k in names)]

    def together():
        for f in files:
            f.seek(0)
        while len((rows := [f.read(1 << 18, dtype="float32", always_2d=True) for f in files])[0]):
            yield [np.pad(x, ((0, len(rows[0]) - min(len(x), len(rows[0]))), (0, 0)))[:len(rows[0])] for x in rows]

    try:
        own, both = np.zeros((len(names), len(names))), np.zeros(len(names))
        for x, *rows in together():
            flat = np.stack([r.ravel() for r in rows])
            own += flat @ flat.T
            both += flat @ x.ravel()
        gain = float(np.clip(np.linalg.lstsq(own, both, rcond=None)[0][0], 1.0, 2.0))
        kind = {"format": "OGG", "subtype": "VORBIS", "compression_level": 0.2} if dst.lower().endswith(".ogg") else {"format": "WAV", "subtype": "PCM_16"}
        with sf.SoundFile(dst, "w", files[0].samplerate, files[0].channels, **kind) as out:
            for x, voice, *_ in together():
                out.write(np.clip(x - gain * voice, -1, 1))
    finally:
        for f in files:
            f.close()


class PitchLevels:
    """How loud one pitch is in a track's audio just after a time: the sum of the strongest bin near each of its first 4
    harmonics (within 3 %), from a Hann-windowed FFT that starts 10 ms after the onset. The files stay open, and each
    call reads only the window it needs, so a long song does not fill the memory. paths: {(stem, group): wav path};
    a group without its own file uses the file of group "". Call close() at the end."""
    HARMONICS = 4
    TOLERANCE = 0.03

    def __init__(self, paths: dict):
        self.paths = dict(paths)
        self._files: dict = {}
        self._seen: dict = {}       # a note that matches notes of several tracks is measured once
        self._waves: dict = {}      # the waves for `rise`: the pitches of a song come again and again

    def _file(self, stem: str, group: str):
        path = self.paths.get((stem, group)) or self.paths.get((stem, ""))
        if not path:
            return None
        if path not in self._files:
            import soundfile as sf

            try:
                self._files[path] = sf.SoundFile(path)
            except Exception:  # noqa: BLE001
                self._files[path] = None
        return self._files[path]

    def __call__(self, stem: str, group: str, onset: float, pitch: int) -> float | None:
        key = (stem, group, round(float(onset), 3), int(pitch))
        if key not in self._seen:
            self._seen[key] = self._measure(stem, group, onset, pitch)
        return self._seen[key]

    def _measure(self, stem: str, group: str, onset: float, pitch: int) -> float | None:
        f = self._file(stem, group)
        if f is None:
            return None
        try:
            rate = f.samplerate
            n = 8192 if pitch < 48 else 4096       # the notes below C3 need finer frequency steps
            n = int(n * rate / 44100) or 1024
            start = max(0, int((onset + 0.01) * rate))
            if start >= f.frames:
                return None
            f.seek(start)
            x = f.read(n, dtype="float32", always_2d=True).mean(1)
            if len(x) < n:
                x = np.pad(x, (0, n - len(x)))
            mag = np.abs(np.fft.rfft(x * np.hanning(n)))
            f0 = 440.0 * 2 ** ((pitch - 69) / 12)
            total = 0.0
            for h in range(1, self.HARMONICS + 1):
                lo = int(np.floor(h * f0 * (1 - self.TOLERANCE) * n / rate))
                hi = int(np.ceil(h * f0 * (1 + self.TOLERANCE) * n / rate)) + 1
                if lo >= len(mag):
                    break
                total += float(mag[max(0, lo):min(len(mag), hi)].max())
            return total
        except Exception:  # noqa: BLE001  (a file that cannot be read: no leak check for this note)
            return None

    RISE_LEAD_S, RISE_AFTER_S = 0.02, 0.012     # the note writer's starts are some ms early or late: a gap on both sides
    RISE_HARMONICS = (1, 3, 5)                  # not in a note one octave higher, which often starts at the same time

    def rise(self, stem: str, group: str, onset: float, pitch: int) -> float | None:
        """How much louder (dB) this pitch gets when a note starts: its odd harmonics just after the start, next to just
        before it. None: not known."""
        f = self._file(stem, group)
        if f is None:
            return None
        try:
            rate = f.samplerate
            n = int((0.093 if pitch >= 52 else 0.186) * rate)
            waves, spans = self._wave(pitch, rate, n)

            def sound(start: int) -> float:
                first = max(0, start)
                f.seek(min(first, f.frames))
                x = f.read(max(0, start + n - first), dtype="float32", always_2d=True).mean(1)
                x = np.pad(x, (first - start, 0))
                re, im = (waves @ np.pad(x, (0, n - len(x)))).reshape(2, -1)
                mag = np.hypot(re, im)
                return sum(float(mag[a:b].max()) for a, b in spans)
            before = sound(int((onset - self.RISE_LEAD_S) * rate) - n)
            after = sound(int((onset + self.RISE_AFTER_S) * rate))
            return 20 * float(np.log10((after + 1e-4) / (before + 1e-4)))
        except Exception:  # noqa: BLE001  (a file that cannot be read: no check for this note)
            return None

    def _wave(self, pitch: int, rate: int, n: int) -> tuple[np.ndarray, list[tuple[int, int]]]:
        """(the waves of the frequencies near the odd harmonics of a pitch, which rows belong to each harmonic): the few values of an FFT of
        4 * n points that `rise` needs, 4 times as fast as the whole FFT."""
        key = pitch, rate, n
        if key not in self._waves:
            size, f0, rows, spans = 4 * n, 440.0 * 2 ** ((pitch - 69) / 12), [], []
            for h in self.RISE_HARMONICS:
                lo, hi = int(h * f0 * 0.98 * size / rate), int(np.ceil(h * f0 * 1.02 * size / rate)) + 1
                if hi < size // 2 + 1:
                    spans.append((sum(map(len, rows)), sum(map(len, rows)) + hi - lo))
                    rows.append(np.arange(lo, hi))
            at = np.outer(np.concatenate(rows) if rows else np.zeros(0, int), np.arange(n)) % size
            turn = 2 * np.pi / size * np.arange(size)
            self._waves[key] = (np.concatenate([np.cos(turn)[at], np.sin(turn)[at]]) * np.hanning(n)).astype(np.float32), spans
        return self._waves[key]

    def close(self):
        self._waves.clear()
        for f in self._files.values():
            try:
                if f is not None:
                    f.close()
            except Exception:  # noqa: BLE001
                pass
        self._files.clear()


def envelope(x: np.ndarray, columns: int) -> np.ndarray:
    """Loudness (RMS) in `columns` equal slices of x, not yet normalised."""
    if len(x) == 0:
        return np.zeros(columns, np.float32)
    edges = np.linspace(0, len(x), columns + 1).astype(int)
    out = np.empty(columns, np.float32)
    for i in range(columns):
        seg = x[edges[i]:max(edges[i + 1], edges[i] + 1)]
        out[i] = float(np.sqrt(np.mean(seg.astype(np.float64) ** 2))) if len(seg) else 0.0
    return out


def rms(x: np.ndarray) -> float:
    return float(np.sqrt(np.mean(x.astype(np.float64) ** 2))) if len(x) else 0.0


PIECE_S = 0.05          # the level of a track is measured in pieces of 50 ms


def piece_rms(x: np.ndarray, step: int) -> np.ndarray:
    """The RMS level of each whole piece of `step` samples."""
    n = len(x) // step
    return np.sqrt(np.mean(np.asarray(x[: n * step], np.float64).reshape(n, step) ** 2, axis=1))


NAME_BYTES = 180     # file systems allow 255 bytes per name; room is kept for " (2)", " - instrument tracks", ".musicxml"
RESERVED = {"con", "prn", "aux", "nul", "conin$", "conout$", *(f"com{i}" for i in "0123456789¹²³"),
            *(f"lpt{i}" for i in "0123456789¹²³")}


def nice_name(text: str) -> str:
    """A file name that works on Windows, macOS and Linux: no forbidden characters, not a name that Windows keeps for
    itself ("CON", "AUX", ...), and at most NAME_BYTES bytes in UTF-8 (a title in Japanese takes 3 bytes a letter)."""
    import unicodedata

    bad = '<>:"/\\|?*'
    # No control characters, and no invisible format characters (U+202E turns "dim.exe" into "exe.mid" on screen)
    cleaned = "".join("_" if c in bad or ord(c) < 32 or ord(c) == 127 else c for c in text or ""
                      if unicodedata.category(c) != "Cf").strip(" .")
    while len(cleaned.encode("utf-8")) > NAME_BYTES:
        cleaned = cleaned[:-1]
    cleaned = cleaned.rstrip(" .")
    if cleaned.split(".")[0].strip().lower() in RESERVED:
        cleaned = "Song " + cleaned
    return cleaned or "song"


def safe_file_name(name: str) -> str:
    """nice_name for a whole file name with its extension ("Title.mid")."""
    root, ext = os.path.splitext(name or "")
    if not ext or len(ext) > 10:
        root, ext = name or "", ""
    return nice_name(root) + ext


def unique_path(path: str, folder: bool = False) -> str:
    """path, or "name (2).mid", "name (3).mid", ... when it exists already. folder: a dot in the name is not the start
    of an extension."""
    if not os.path.exists(path):
        return path
    root, ext = (path, "") if folder else os.path.splitext(path)
    n = 2
    while os.path.exists(f"{root} ({n}){ext}"):
        n += 1
    return f"{root} ({n}){ext}"
