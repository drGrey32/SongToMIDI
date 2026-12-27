"""ffmpeg (the copy imageio-ffmpeg ships, else one from the PATH), conversions, and loudness envelopes for the
pictures."""
from __future__ import annotations

import contextlib
import os
import re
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


def about(path: str) -> tuple[str, str, float | None]:
    """What an audio file says about itself: (title, artist, seconds). "" and None: it does not say it."""
    try:
        import soundfile as sf

        with sf.SoundFile(path) as f:
            title, artist, seconds = f.title, f.artist, f.frames / f.samplerate
    except Exception:  # noqa: BLE001  (M4A and others: ffmpeg knows them)
        try:
            run = subprocess.run([ffmpeg_exe(), "-hide_banner", "-nostdin", "-i", path, "-f", "ffmetadata", "-"], capture_output=True, timeout=10,
                                 creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0)
        except Exception:  # noqa: BLE001
            return "", "", None
        said = dict(re.findall(r"(?im)^(title|artist)=(.*)$", run.stdout.decode(errors="replace").replace("\r", "")))
        title, artist = (re.sub(r"\\(.)", r"\1", said.get(k, "")) for k in ("title", "artist"))
        clock = re.search(rb"Duration: (\d+):(\d+):([\d.]+)", run.stderr)
        seconds = sum(float(x) * k for x, k in zip(clock.groups(), (3600, 60, 1))) if clock else None
    title, artist = ("" if "\ufffd" in x else " ".join(x.split())[:200] for x in (title or "", artist or ""))
    return title, artist, seconds


def wav_seconds(path: str) -> float:
    """The length of a WAV file, from its header (nothing is read into memory)."""
    import soundfile as sf

    info = sf.info(path)
    return info.frames / float(info.samplerate or 1)


BLOCK = 1 << 18             # samples: a file is read in pieces of this size, so that a long song needs little memory


def read_mono(path: str) -> tuple[np.ndarray, int]:
    """(both channels as one, samples a second)."""
    import soundfile as sf

    with sf.SoundFile(path) as f:
        out, at = np.empty(f.frames, np.float32), 0
        for block in f.blocks(BLOCK, dtype="float32", always_2d=True):
            out[at: at + len(block)] = block.mean(1)
            at += len(block)
        return out[:at], int(f.samplerate)


def read_part(f, start: float, end: float) -> np.ndarray:
    """The sound of an open file from start to end (seconds). Before 0 s (bar 1 can start there) and after the end: silence."""
    a, b = int(round(start * f.samplerate)), int(round(end * f.samplerate))
    f.seek(min(max(a, 0), f.frames))
    x = f.read(max(0, b - max(a, 0)), dtype="float32", always_2d=True)
    before = min(max(0, -a), b - a)
    return np.pad(x, ((before, b - a - before - len(x)), (0, 0)))


def upside_down(path: str) -> bool:
    """One channel of this recording is the other one upside down: both together would be silent."""
    import soundfile as sf

    both = left = 0.0
    with sf.SoundFile(path) as f:
        if f.channels != 2:
            return False
        for block in f.blocks(BLOCK, dtype="float32", always_2d=True):
            both += float(np.sum(np.square(block.mean(1), dtype=np.float64)))
            left += float(np.sum(np.square(block[:, 0], dtype=np.float64)))
    return both < 0.05 ** 2 * left


def turn_right_side(path: str):
    """Turns the right channel of a stereo WAV file over (upside_down)."""
    turned = path + ".turned.wav"
    _run(["-i", path, "-af", "pan=stereo|c0=c0|c1=-1*c1", "-c:a", "pcm_s16le", turned])
    os.replace(turned, path)


def split_sides(path: str, left_path: str, right_path: str, on_share=None) -> float:
    """The left and the right channel of a stereo file as two mono files, and how different they are: RMS of the side signal / RMS of the
    mid signal. 0 for a sound in the middle; about 1 when the two channels hold two different sounds (two guitars panned apart).
    on_share: gets how much of the file is done, 0 to 1."""
    import soundfile as sf

    mid = side = 0.0
    with sf.SoundFile(path) as f:
        if f.channels < 2 or not f.frames:
            return 0.0
        with (sf.SoundFile(left_path, "w", f.samplerate, 1, f.subtype, format="WAV") as left,
              sf.SoundFile(right_path, "w", f.samplerate, 1, f.subtype, format="WAV") as right):
            for n, block in enumerate(f.blocks(BLOCK, dtype="float32", always_2d=True), 1):
                a, b = block[:, 0].astype(np.float64), block[:, 1].astype(np.float64)
                mid += float(np.sum(np.square((a + b) / 2)))
                side += float(np.sum(np.square((a - b) / 2)))
                left.write(block[:, 0])
                right.write(block[:, 1])
                if on_share:
                    on_share(min(1.0, n * BLOCK / f.frames))
        mid, side = (float(np.sqrt(v / f.frames)) for v in (mid, side))
    return side / mid if mid > 1e-6 else 0.0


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

    BELOW_S, BELOW_AFTER_S = 0.37, 0.03

    def below(self, stem: str, group: str, onset: float, pitch: int) -> float | None:
        """How strong the tone one octave under a note is, next to the strongest of its first 6 harmonics (dB): near 0 when the note sounds one octave
        lower than it is written. None: not known."""
        f = self._file(stem, group)
        if f is None:
            return None
        try:
            rate, n = f.samplerate, int(self.BELOW_S * f.samplerate)
            f.seek(min(max(0, int((onset + self.BELOW_AFTER_S) * rate)), f.frames))
            x = f.read(n, dtype="float32", always_2d=True).mean(1)
            if len(x) < n // 4:
                return None
            mag, f0 = np.abs(np.fft.rfft(x * np.hanning(len(x)), n)), 440.0 * 2 ** ((pitch - 12 - 69) / 12)
            tones = [float(mag[int(h * f0 * 0.975 * n / rate): int(np.ceil(h * f0 * 1.025 * n / rate)) + 1].max()) for h in range(1, 7)]
            return 20 * float(np.log10((tones[0] + 1e-6) / (max(tones) + 1e-6)))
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
    total = sum(float(np.sum(np.square(x[i: i + BLOCK], dtype=np.float64))) for i in range(0, len(x), BLOCK))
    return float(np.sqrt(total / len(x))) if len(x) else 0.0


PIECE_S = 0.05          # the level of a track is measured in pieces of 50 ms
QUIET = 0.06            # a piece with less than this part of the power of the loudest one (-12 dB) has only a rest of the band


def piece_rms(x: np.ndarray, step: int) -> np.ndarray:
    """The RMS level of each whole piece of `step` samples."""
    n = len(x) // step
    return np.sqrt(np.mean(np.asarray(x[: n * step], np.float64).reshape(n, step) ** 2, axis=1))


def add_up(paths: list[str], out: str):
    """The sum of some tracks of one song, as one sound file."""
    import soundfile as sf

    with contextlib.ExitStack() as stack:
        files = [stack.enter_context(sf.SoundFile(p)) for p in paths]
        with sf.SoundFile(out, "w", files[0].samplerate, files[0].channels, "FLOAT", format="WAV") as g:
            while len(block := files[0].read(BLOCK, dtype="float32", always_2d=True)):
                for f in files[1:]:
                    more = f.read(len(block), dtype="float32", always_2d=True)
                    block[: len(more)] += more
                g.write(block)


def loudest(path: str, count: int, seconds: float) -> list[float]:
    """Where the loudest piece of each of `count` equal parts of a sound file starts (s), the loudest one first. []: the sound is not much longer
    than these pieces."""
    x, rate = read_mono(path)
    step = max(1, rate // 10)
    long, part = round(seconds * rate / step), len(x) // step // count
    if part < 2 * long:
        return []
    power = np.concatenate([[0.0], np.cumsum(piece_rms(x, step) ** 2)])
    best = []
    for i in range(count):
        a, b = i * part, (i + 1) * part - long
        loud = power[a + long: b + long] - power[a:b]
        best.append((float(loud.max()), (a + int(loud.argmax())) * step / rate))
    top = max(best)[0]
    return [at for loud, at in sorted(best, reverse=True) if loud > QUIET * top]


# A file system allows 255 bytes for a name, and Windows 259 characters for a whole path. "Instrument sounds" makes a folder with this name and files
# in it (" - instrument sounds.12345.part", "Vocals - backing.wav": 52 more), and a Music folder in OneDrive has 40 to 80
NAME_BYTES = 120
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
