"""Separating a song into instrument tracks ("stems") with audio-separator, on the graphics card when there is one.

audio-separator reports progress only through tqdm bars. While a separation runs, its tqdm is swapped for one that
forwards every step to the screen, so the screen can show exactly how much of the song has been processed.
"""
from __future__ import annotations

import contextlib
import functools
import importlib.util
import json
import logging
import os
import re
import sys
import types
from dataclasses import dataclass
from collections.abc import Callable

import tqdm as _tqdm_module

from . import audio as A
from . import card
from .state import Stopped

log = logging.getLogger("songtomidi")


@dataclass(frozen=True)
class SplitModel:
    key: str            # "best", "balanced", "fast", "none"
    label: str          # menu name
    stars: int          # 1..5, how clean the separation is
    stems: tuple[str, ...]
    filename: str | None
    blurb: str          # blunt, short and true: what the user gets
    download_mb: int    # one-time model download size (approximate)
    voices: str | None = None   # the model that splits the Vocals track into lead and backing vocals
    voices_mb: int = 0          # its one-time download size


@dataclass(frozen=True)
class Extra:
    """The lead-and-backing-vocals model as a model that can be downloaded and loaded on its own."""
    filename: str
    download_mb: int


# The blurbs are measured (EXPERTS, How exact is the result): change one only with a new measurement.
MODELS = [
    SplitModel("best", "Best quality", 5, ("vocals", "drums", "bass", "guitar", "piano", "other"), "BS-Roformer-SW.ckpt",
               "The fewest wrong notes, and a clean sound for each instrument.", 700,
               # lead vocals vs. the rest: median 8.4 dB SDR on audio-separator's test set (6_HP: 4.6 dB)
               "mel_band_roformer_karaoke_aufr33_viperx_sdr_10.1956.ckpt", 913),
    SplitModel("balanced", "Medium quality", 3, ("vocals", "drums", "bass", "guitar", "piano", "other"), "htdemucs_6s.yaml",
               "More wrong notes in the voice and the bass. The sound of guitar and piano is less clean.", 55,
               "6_HP-Karaoke-UVR.pth", 127),
    SplitModel("fast", "Quick", 3, ("vocals", "drums", "bass", "other"), "htdemucs.yaml",
               "As many wrong notes as Medium. Guitar, piano and strings have one sound together.", 84,
               "6_HP-Karaoke-UVR.pth", 127),
    SplitModel("none", "Do not separate", 1, (), None,
               "For one instrument alone. With a band, quiet instruments and drums have the most mistakes.", 0),
]


def model(key: str) -> SplitModel:
    return next(m for m in MODELS if m.key == key)


DOWNLOAD_MB_PER_S = 5.0     # a cautious guess at a home connection, for the one-time model download


def voices_model(m: SplitModel) -> Extra | None:
    return Extra(m.voices, m.voices_mb) if m.voices else None


def needs_download(m: SplitModel | Extra, models_dir: str) -> bool:
    """True when a file of this model is not on this computer yet. A Roformer model is a .ckpt and a .yaml file; a
    Demucs model is a .yaml file that names its .th files ("models: ['955717e8']" -> 955717e8-8726e21a.th)."""
    if not m.filename:
        return False
    path = os.path.join(models_dir, m.filename)
    if not os.path.exists(path):
        return True
    try:
        if m.filename.endswith(".ckpt"):
            stem = os.path.splitext(path)[0]       # "X.yaml" or "X_config.yaml", as the model list names it
            return not (os.path.exists(stem + ".yaml") or os.path.exists(stem + "_config.yaml"))
        if m.filename.endswith(".yaml"):
            with open(path, encoding="utf-8", errors="replace") as f:
                signatures = re.findall(r"\b[0-9a-f]{8}\b", f.read())
            names = os.listdir(models_dir)
            return any(not any(n.startswith(sig) and n.endswith(".th") for n in names) for sig in signatures)
    except OSError:
        return False
    return False


def passes(m: SplitModel) -> int:
    """How many times the separation goes through the song: Demucs models listen twice (two "shifts"), and each pass
    has its own progress bar."""
    return 2 if (m.filename or "").endswith(".yaml") else 1


def bars_before(voices: Extra) -> int:
    """How many short progress bars (cutting up the sound) a voices model shows before the bar of the real work."""
    return 2 if voices.filename.endswith(".pth") else 0


def first_download_mb(m: SplitModel, models_dir: str, split: bool = True) -> int:
    """MB that the first use of quality m downloads: the separation model, and with "Split instruments into parts"
    the voices model. 0 when both are on this computer."""
    mb = m.download_mb if needs_download(m, models_dir) else 0
    voices = voices_model(m) if split else None
    if voices and needs_download(voices, models_dir):
        mb += voices.download_mb
    return mb


def first_use_seconds(m: SplitModel | Extra, models_dir: str) -> float:
    """Extra time the first run with this model takes to download it."""
    return m.download_mb / DOWNLOAD_MB_PER_S if needs_download(m, models_dir) else 0.0


# ---- progress ------------------------------------------------------------------------------------------------------

class _Hub:
    """Where the swapped-in tqdm bars report to. `callback(kind, done, total)`; kind is "download" or "work"."""
    callback: Callable[[str, float, float | None], None] | None = None
    item = None             # what the bar's loop works on now: the start of the piece, for a Roformer (see _hear)


class _ReportingTqdm(_tqdm_module.tqdm):
    def __init__(self, *args, **kwargs):
        kwargs["file"] = open(os.devnull, "w")  # noqa: SIM115  (closed in close())
        kwargs.pop("ncols", None)
        kwargs["mininterval"] = 0
        super().__init__(*args, **kwargs)
        self._kind = "download" if (self.unit or "").endswith("B") else "work"
        self._report()

    def __iter__(self):
        for item in self.iterable:
            _Hub.item = item
            yield item
            self.update(1)

    def update(self, n=1):
        r = super().update(n)
        self._report()
        return r

    def _report(self):
        if _Hub.callback:
            try:
                _Hub.callback(self._kind, float(self.n), float(self.total) if self.total else None)
            except Stopped:
                raise
            except Exception:  # noqa: BLE001  (the screen must never break the separation)
                pass

    def close(self):
        f = self.fp
        super().close()
        try:
            f.close()
        except Exception:  # noqa: BLE001
            pass


def _patch_tqdm():
    """Point every tqdm audio-separator uses at _ReportingTqdm. Returns an undo function."""
    import importlib

    undo = []
    targets = {
        "audio_separator.separator.separator": "tqdm",
        "audio_separator.separator.architectures.mdxc_separator": "tqdm",
        "audio_separator.separator.architectures.mdx_separator": "tqdm",
        "audio_separator.separator.architectures.vr_separator": "tqdm",
        "audio_separator.separator.uvr_lib_v5.demucs.apply": "tqdm-module",
        "audio_separator.separator.uvr_lib_v5.demucs.utils": "tqdm-module",
    }
    for modname, how in targets.items():
        try:
            mod = importlib.import_module(modname)
        except Exception:  # noqa: BLE001  (a module this version does not have)
            continue
        old = getattr(mod, "tqdm", None)
        if old is None:
            continue
        new = types.SimpleNamespace(tqdm=_ReportingTqdm) if how == "tqdm-module" else _ReportingTqdm
        mod.tqdm = new
        undo.append((mod, old))

    def restore():
        for mod, old in undo:
            mod.tqdm = old
    return restore


@contextlib.contextmanager
def _hear(sep, on_sound):
    """While a separation runs, give on_sound(start s, sample rate, mix, instruments, names) each piece of the song as
    the model returns it. audio-separator has no way to ask for this, so the call of the model passes it on. The
    result of the separation does not change; when this version of audio-separator is different, there is no live
    picture."""
    undo = []
    try:
        if on_sound is not None:
            instance = getattr(sep, "model_instance", None)
            settings = getattr(instance, "model_data_cfgdict", None)
            if settings is not None:                                    # a Roformer: its loop goes over the start samples
                model = getattr(instance, "model_run", None)
                names = [str(x).lower() for x in settings.training.instruments]
                rate = float(getattr(instance, "sample_rate", 0) or 44100)
                _pass_on(type(model), undo, on_sound, lambda _m: (names, rate), float)
            else:                                                       # Demucs
                from audio_separator.separator.uvr_lib_v5.demucs import apply

                _pass_on_demucs(apply, undo, on_sound, moved=bool(getattr(instance, "shifts", 0)))
    except Exception as e:  # noqa: BLE001
        log.info("no live picture of the separation: %s", e)
    try:
        yield
    finally:
        for owner, name, old in undo:
            setattr(owner, name, old)


def _pass_on(cls, undo, on_sound, about, start_of):
    old = cls.forward

    @functools.wraps(old)
    def forward(self, mix, *args, **kwargs):
        out = old(self, mix, *args, **kwargs)
        try:
            names, rate = about(self)
            if out.ndim == 4 and out.shape[1] == len(names):
                on_sound(start_of(_Hub.item) / rate, rate, mix, out, names)
        except Exception as e:  # noqa: BLE001  (a picture must never stop a separation)
            log.debug("no live picture of this piece: %s", e)
        return out

    cls.forward = forward
    undo.append((cls, "forward", old))


def _pass_on_demucs(apply, undo, on_sound, moved: bool):
    """apply_model() calls itself for each piece of the song (split=False); that call has the piece and its result.
    moved: each pass ("shift") has 0.5 s of silence before the song and starts at a random place in it."""
    old = apply.apply_model

    @functools.wraps(old)
    def apply_model(model, mix, *args, **kwargs):
        out = old(model, mix, *args, **kwargs)
        try:
            names = [str(x).lower() for x in getattr(model, "sources", ())]
            if kwargs.get("split") is False and hasattr(mix, "offset") and out.ndim == 4 and out.shape[1] == len(names):
                rate = float(model.samplerate)
                heard = mix.tensor[..., mix.offset:mix.offset + mix.length]
                on_sound(mix.offset / rate - (0.5 if moved else 0.0), rate, heard, out, names)
        except Exception as e:  # noqa: BLE001  (a picture must never stop a separation)
            log.debug("no live picture of this piece: %s", e)
        return out

    apply.apply_model = apply_model
    undo.append((apply, "apply_model", old))


# ---- separation ----------------------------------------------------------------------------------------------------

def stem_key(path: str) -> str:
    """'song_(Vocals)_BS-Roformer-SW.wav' -> 'vocals'."""
    m = re.findall(r"\(([^)]+)\)", os.path.basename(path))
    return (m[-1] if m else os.path.splitext(os.path.basename(path))[0]).strip().lower()


def _free_memory():
    import gc

    gc.collect()
    try:
        import torch

        if torch.cuda.is_available():
            torch.cuda.empty_cache()
        if getattr(torch.backends, "mps", None) and torch.backends.mps.is_available():
            torch.mps.empty_cache()
    except Exception:  # noqa: BLE001
        pass


@contextlib.contextmanager
def _processor_only(device: str):
    """audio-separator picks the graphics card by itself when PyTorch sees one. With device "cpu" (a card that is too
    old or too small, or a run that ran out of graphics memory), it must not see the card."""
    if device != "cpu":
        yield
        return
    import torch

    saved = [(torch.cuda, "is_available", torch.cuda.is_available)]
    mps = getattr(torch.backends, "mps", None)
    if mps is not None:
        saved.append((mps, "is_available", mps.is_available))
    for obj, name, _ in saved:
        setattr(obj, name, lambda: False)
    try:
        yield
    finally:
        for obj, name, old in saved:
            setattr(obj, name, old)


def _same_each_time():
    """The Demucs models move the song by a random time (up to 0.5 s) before they listen to it. With the same start value, a
    song gives the same tracks, and so the same notes, in each conversion on one computer."""
    import random

    import numpy as np
    import torch

    random.seed(0)
    np.random.seed(0)
    torch.manual_seed(0)


def _old_torch():
    """PyTorch 2.2, for a Mac with an Intel processor (old-mac-intel.txt), does not have two things that audio-separator asks for. With
    torch.nn.attention it chooses how a graphics card calculates: on the processor there is nothing to choose. And SongToMIDI compiles no model."""
    import torch

    if not hasattr(torch.compiler, "is_compiling"):
        torch.compiler.is_compiling = lambda: False
    if importlib.util.find_spec("torch.nn.attention") is None:
        names = ("MATH", "FLASH_ATTENTION", "EFFICIENT_ATTENTION", "CUDNN_ATTENTION")
        module = types.ModuleType("torch.nn.attention")
        module.SDPBackend, module.sdpa_kernel = types.SimpleNamespace(**{n: n for n in names}), lambda *_, **__: contextlib.nullcontext()
        sys.modules["torch.nn.attention"] = torch.nn.attention = module


@contextlib.contextmanager
def loaded(filename: str, out_dir: str, models_dir: str, on_progress, device: str, on_sound=None):
    """One model of audio-separator, ready to work: a function that splits a WAV file. -> {what the file holds: wav path}."""
    from audio_separator.separator import Separator

    _old_torch()
    os.makedirs(out_dir, exist_ok=True)
    restore, held = _patch_tqdm(), []
    _Hub.callback = on_progress
    try:
        with _processor_only(device):
            # Setting up prints an onnxruntime warning about CUDA DLLs to the terminal. The models used here run on
            # PyTorch, not onnxruntime, so the warning does not apply; keep it off the screen.
            # normalization_threshold: else the library turns the whole song and then each track down when a peak is over 0.9
            with open(os.devnull, "w") as null, contextlib.redirect_stdout(null), contextlib.redirect_stderr(null):
                sep = Separator(log_level=logging.ERROR, model_file_dir=models_dir, output_dir=out_dir,
                                output_format="WAV", use_soundfile=True, normalization_threshold=1.0)
            _no_telemetry()
            _drop_damaged_lists(models_dir)
            require_checksum(sep, filename)
            sep.load_model(model_filename=filename)
            held.append(sep)
            del sep

            def split(wav: str) -> dict[str, str]:
                _same_each_time()
                with _hear(held[0], on_sound):
                    files = held[0].separate(wav)
                card.must_work(device)
                return {stem_key(f): f if os.path.isabs(f) else os.path.join(out_dir, f) for f in files}

            yield split
    except SystemExit as e:            # audio-separator ends the program when a model does not load, for example on a full graphics card
        raise (e.__context__ or RuntimeError("the separation model could not be loaded")) from None
    finally:
        _Hub.callback = None
        restore()
        held.clear()            # nothing holds the model any more
        _free_memory()          # the note writer needs the graphics memory next (4–6 GB cards)


def _run(filename: str, wav: str, out_dir: str, models_dir: str, on_progress, device: str, on_sound=None) -> dict[str, str]:
    """Run one model of audio-separator on a WAV file."""
    with loaded(filename, out_dir, models_dir, on_progress, device, on_sound) as split:
        return split(wav)


def separate(wav: str, out_dir: str, choice: SplitModel, models_dir: str,
             on_progress: Callable[[str, float, float | None], None], device: str = "", on_sound=None) -> dict[str, str]:
    """Split `wav` into stems. Returns {stem key: wav path}. on_progress(kind, done, total) as in _Hub; on_sound gets
    the sound of the instruments piece by piece (_hear)."""
    found = _run(choice.filename, wav, out_dir, models_dir, on_progress, device, on_sound)
    # "instrumental": everything but the vocals, not a single instrument
    return {k: path for k, path in found.items() if k not in ("instrumental", "instrum", "no vocals")}


def _drop_damaged_lists(models_dir: str):
    """audio-separator keeps three lists from the internet and never checks them. A page of a company network, or half a file after a power cut,
    would stop every conversion: such a file goes, and audio-separator gets it again."""
    for name in ("download_checks.json", "vr_model_data.json", "mdx_model_data.json"):
        path = os.path.join(models_dir, name)
        try:
            with open(path, encoding="utf-8") as f:
                good = isinstance(json.load(f), dict)
        except OSError:
            continue
        except ValueError:
            good = False
        if not good:
            log.warning("%s is damaged: it is downloaded again", name)
            with contextlib.suppress(OSError):
                os.remove(path)


def require_checksum(sep, filename: str):
    """audio-separator checks each model file against the SHA-256 in its own model-checksums.json, but it lets a file
    with no listed checksum through. SongToMIDI loads only a model whose file has a listed checksum."""
    sums = sep.get_model_checksums() if hasattr(sep, "get_model_checksums") else {}
    if filename not in sums:
        raise RuntimeError(f"The model file {filename} has no published SHA-256, so SongToMIDI does not use it. "
                           "Repair SongToMIDI (Settings, Repair).")


def _no_telemetry():
    """onnxruntime (loaded by audio-separator) can send usage events on Windows: turn them off."""
    try:
        import onnxruntime

        onnxruntime.disable_telemetry_events()
    except Exception:  # noqa: BLE001
        pass


def sounds(filename: str, wav: str, out_dir: str, models_dir: str, on_progress, device: str) -> dict:
    """The sound of each track that this model makes from a short piece (card.py)."""
    import soundfile as sf

    return {k: sf.read(path, dtype="float32")[0] for k, path in _run(filename, wav, out_dir, models_dir, on_progress, device).items()}


LOOKS, LOOK_S = 4, 10.0         # how many, and s: the pieces of a long Vocals track that show if there are backing vocals. audio-separator
                                # gives the model a much shorter view of a sound under 10 s, which takes longer and is less exact
SOFTER = 0.8                    # in the loudest pieces, the backing vocals can be so much softer than in the whole song (measured, EXPERTS)


def split_voices(vocals: str, out_dir: str, choice: SplitModel, models_dir: str, on_progress: Callable[[str, float, float | None], None],
                 device: str, least: float) -> tuple[str, str] | None:
    """Split the Vocals track into the lead voice and the backing voices. -> (lead wav, backing wav), None when there are no backing vocals.

    A karaoke model takes the lead voice out of a mix and leaves the rest: given only the Vocals track, the rest is the
    backing vocals. The model needs longer than the song on a processor, and all of this work would be for nothing in a song with one
    singer: so it hears the loudest pieces of the Vocals track first, each one alone (several pieces in one file sound like several singers to it).
    least: how loud the backing vocals must be next to the Vocals track (RMS)."""
    import soundfile as sf

    def voices(split, wav: str) -> tuple[str, str]:
        found = split(wav)
        lead = found.get("vocals")
        backing = found.get("instrumental") or found.get("karaoke") or found.get("other")
        if not lead or not backing:
            raise RuntimeError(f"the voices model gave {sorted(found)}, not vocals and the rest")
        return lead, backing

    def one_singer(split) -> bool:
        piece, found = os.path.join(out_dir, "piece.wav"), 0.0
        with sf.SoundFile(vocals) as f:
            sound = [A.read_part(f, at, at + LOOK_S) for at in A.loudest(vocals, LOOKS, LOOK_S)]
            rate = f.samplerate
        enough = (SOFTER * least) ** 2 * sum(A.rms(x.mean(1)) ** 2 for x in sound)
        for x in sound:
            sf.write(piece, x, rate, subtype="FLOAT")
            found += A.rms(A.read_mono(voices(split, piece)[1])[0]) ** 2
            if found >= enough:
                return False
        return bool(sound)

    os.makedirs(out_dir, exist_ok=True)
    with loaded(choice.voices, out_dir, models_dir, on_progress, device) as split:
        _Hub.callback = lambda *_: on_progress("look", 0, None)
        if one_singer(split):
            log.info("one singer: no backing vocals in the loudest pieces")
            return None
        _Hub.callback = on_progress
        return voices(split, vocals)
