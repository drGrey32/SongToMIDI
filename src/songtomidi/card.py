"""Does the graphics part of an Apple chip calculate correctly? Some versions of macOS and of PyTorch give wrong results with it and no error
(EXPERTS, "Apple chips"). So, before SongToMIDI uses a model on it for the first time, both the graphics part and the processor work on the same
short piece of the song. When the results are different, SongToMIDI uses the processor from then on. The answer counts until macOS, PyTorch or
the chip changes."""
from __future__ import annotations

import logging
import os
import platform
import shutil
from collections.abc import Callable, Iterable

import numpy as np

from .settings import Settings
from .state import Stopped

log = logging.getLogger("songtomidi")

PIECE_S = 6.0                 # so much of the song, where it is loudest
SAME_DB = 40.0                # the difference is this much softer than the sound: nobody can hear it
SAME_NOTES = 0.9              # so many of the notes are the same
ENOUGH_NOTES = 8              # fewer notes than this say nothing
WRONG = ("The graphics part of this Mac gives wrong results with this version of macOS, so SongToMIDI uses the processor. This is slower, but "
         "the notes are correct.")


def _here(name: str) -> str:
    import torch

    return f"macOS {platform.mac_ver()[0]}, PyTorch {torch.__version__}, {name}"


def _known(settings: Settings, name: str) -> dict:
    known = settings.data.get("graphics_part")
    return known if isinstance(known, dict) and known.get("on") == _here(name) else {"on": _here(name), "right": [], "wrong": ""}


def is_wrong(settings: Settings, name: str) -> bool:
    """True when an earlier conversion on this Mac (name: its chip) found a wrong result."""
    return bool(_known(settings, name).get("wrong"))


def bias_in_a_second_step():
    """With macOS 26, a linear layer with a bias gives wrong numbers on the graphics part of an M1. Without the bias it is right, so the bias is
    added after it."""
    import torch.nn.functional as F

    plain = F.linear
    if getattr(plain, "second_step", False):
        return

    def linear(input, weight, bias=None):
        if bias is None or input.device.type != "mps":
            return plain(input, weight, bias)
        out = plain(input, weight)
        return out + bias.to(out.dtype)
    linear.second_step = True
    F.linear = linear


def still_works() -> bool:
    """False when the graphics part does not calculate any more. PyTorch prints such an error, but it goes on with wrong numbers."""
    import torch

    x = torch.rand(4096)
    there = (x.to("mps") * 3 + 1).cpu()
    return torch.allclose(there, x * 3 + 1)


def must_work(device: str):
    """After each long work: its result counts only when the graphics part still works."""
    if device == "mps" and not still_works():
        raise RuntimeError("the graphics part does not calculate any more")


def gave_up(e: Exception, device: str) -> bool:
    """True when the processor must do this work again: the graphics card is full or has an error of its driver, or the graphics part of an Apple
    chip stopped (any error can come after that) or had an error of PyTorch: it can answer again a moment later, but this work is lost."""
    from .notes import out_of_memory

    if isinstance(e, Stopped) or device == "cpu":
        return False
    text = str(e).lower()
    if device == "mps":
        driver = isinstance(e, RuntimeError) and "download" not in text
    else:
        driver = any(x in text for x in ("cuda", "cudnn", "cublas", "cufft", "unable to find an engine"))
    return driver or out_of_memory(e) or (device == "mps" and not still_works())


def same_sound(a: dict[str, np.ndarray], b: dict[str, np.ndarray]) -> bool:
    if a.keys() != b.keys() or any(a[k].shape != b[k].shape or not np.isfinite(b[k]).all() for k in a):
        return False
    sound = sum(float((a[k].astype(np.float64) ** 2).sum()) for k in a)
    difference = sum(float(((a[k].astype(np.float64) - b[k]) ** 2).sum()) for k in a)
    log.info("graphics part against processor: %.0f dB", 10 * np.log10((sound + 1e-9) / (difference + 1e-9)))
    return difference <= sound * 10 ** (-SAME_DB / 10)


def same_notes(a: np.ndarray, b: np.ndarray) -> bool | None:
    """a, b: notes (onset s, offset s, pitch, ...). None: too few notes to say something."""
    if max(len(a), len(b)) < ENOUGH_NOTES:
        return None
    left, found = [tuple(n[:3]) for n in b], 0
    for on, _, pitch, *_ in a:
        near = [n for n in left if n[2] == pitch and abs(n[0] - on) < 0.05]
        if near:
            left.remove(min(near, key=lambda n: abs(n[0] - on)))
            found += 1
    log.info("graphics part against processor: %d of %d and %d notes are the same", found, len(a), len(b))
    return found >= SAME_NOTES * max(len(a), len(b))


def piece(wav: str, path: str):
    """The loudest PIECE_S seconds of a WAV file, as a WAV file."""
    import soundfile as sf

    x, rate = sf.read(wav, dtype="float32", always_2d=True)
    n, step = int(PIECE_S * rate), rate // 2
    loud = np.concatenate([[0.0], np.cumsum((x.astype(np.float64) ** 2).sum(1))])
    at = max(range(0, max(1, len(x) - n + 1), step), key=lambda i: loud[min(i + n, len(x))] - loud[i])
    sf.write(path, x[at:at + n], rate)


def works(wav: str, folder: str, models: Iterable[tuple[str, Callable[[str, str], object], Callable]], settings: Settings, name: str) -> bool:
    """False when the graphics part gives another result than the processor for one of the models: (its name, run(wav, device), same(a, b)).
    An error of the graphics part is also a wrong result. The graphics part comes first: when it stops, its result can be old numbers in the
    memory, and these must not be the right ones."""
    from .notes import out_of_memory

    known, short = _known(settings, name), os.path.join(folder, "piece.wav")
    todo = [m for m in models if m[0] not in known["right"]]
    if known["wrong"] or not todo:
        return not known["wrong"]
    os.makedirs(folder, exist_ok=True)
    piece(wav, short)
    for model, run, same in todo:
        there, error = None, None
        try:
            there = run(short, "mps")
        except Stopped:
            raise
        except Exception as e:
            log.warning("the graphics part cannot use %s", model, exc_info=True)
            error = e
        right = run(short, "cpu")                        # an error here is not from the graphics part (no internet, for example)
        if error is None:
            answer = same(right, there)
        else:                                            # full: this can be different the next time
            answer = None if out_of_memory(error) else False
        if answer is not None:
            known = {**known, "right": [*known["right"], model]} if answer else {**known, "wrong": model}
            settings.set("graphics_part", known)
        if answer is False:
            log.warning("%s: the graphics part gives a wrong result for %s", known["on"], model)
            break
    shutil.rmtree(folder, ignore_errors=True)
    return not known["wrong"]
