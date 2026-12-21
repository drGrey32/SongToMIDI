"""Writing down the notes with dettato, and reporting which of its four stages is running.

dettato runs four models in a chain and has no progress callback. Its four models are wrapped on the loaded instance
(not in dettato's code), so the screen can show "listening for notes", "double-checking", "sorting by instrument" and
"finding drum hits" as each one starts. If a future dettato renames one of them, that stage is simply not shown.
"""
from __future__ import annotations

import functools
import logging
import os
from typing import Callable

import numpy as np

from .state import Stopped

log = logging.getLogger("songtomidi")

STAGES = ["Listening for notes", "Double-checking every note", "Sorting notes by instrument", "Finding drum hits"]
STAGE_ICONS = ["👂", "🔍", "🗂", "🥁"]


# The note writer's four models, each a config.json and a model.safetensors in its own Hugging Face repo
# (dettato.hub.REPOS). About 110 MB in all, downloaded once into the Hugging Face cache.
WEIGHT_FILES = ("config.json", "model.safetensors")
DOWNLOAD_MB = 110
_REPOS = {"transcriber": "kobimusic/dettato", "evidence": "kobimusic/dettato-evidence",
          "grouper": "kobimusic/dettato-grouper", "drums": "kobimusic/dettato-drums"}


def _repos() -> dict[str, str]:
    try:
        from dettato.hub import REPOS

        return dict(REPOS)
    except Exception:  # noqa: BLE001
        return dict(_REPOS)


def cached_weights() -> dict[tuple[str, str], str] | None:
    """{(stage, file name): path} when every file of the note writer is on this computer, else None."""
    from huggingface_hub import try_to_load_from_cache

    found = {}
    for stage, repo in _repos().items():
        for name in WEIGHT_FILES:
            path = try_to_load_from_cache(repo, name)
            if not isinstance(path, str) or not os.path.isfile(path):
                return None
            found[(stage, name)] = path
    return found


def weights_missing() -> bool:
    if os.environ.get("DETTATO_WEIGHTS"):
        return False
    try:
        return cached_weights() is None
    except Exception:  # noqa: BLE001
        return True


def prepare_weights(on_file: Callable[[int, int], None] | None = None):
    """Make sure that the note writer's files are on this computer, before the long steps start. A file that is
    missing is downloaded now. After this, loading the note writer uses the files on this computer and does not ask
    the internet again (no wait and no failure on a slow or blocked network)."""
    if os.environ.get("DETTATO_WEIGHTS"):
        return
    paths = cached_weights()
    if paths is None:
        from huggingface_hub import hf_hub_download

        items = [(stage, repo, name) for stage, repo in _repos().items() for name in WEIGHT_FILES]
        for i, (_stage, repo, name) in enumerate(items):
            if on_file:
                on_file(i, len(items))
            hf_hub_download(repo, name)
        paths = cached_weights()
    if paths:
        _use_local(paths)


def _use_local(paths: dict[tuple[str, str], str]):
    try:
        import dettato.hub as hub
    except Exception:  # noqa: BLE001
        return
    original = getattr(hub.fetch, "songtomidi_original", hub.fetch)

    def fetch(stage, filename, revision=None):
        path = paths.get((stage, filename))
        if path and revision is None and not os.environ.get("DETTATO_WEIGHTS") and os.path.isfile(path):
            return path
        return original(stage, filename, revision)

    fetch.songtomidi_original = original
    hub.fetch = fetch


def out_of_memory(e: BaseException) -> bool:
    text = f"{type(e).__name__}: {e}".lower()
    return "out of memory" in text or "outofmemory" in text


# ---- skipping the silent parts of a track ----------------------------------------------------------------------------
# The note writer takes the same time for silence as for music. A separated track is often silent for a long time (no
# singing in the intro and the solo, no piano in the verses), so only the parts with sound go to the note writer, with
# 1 s of silence between them. The note times are then moved back to their place in the song.

PIECE_S = 0.05          # the loudness is measured in pieces of 50 ms
QUIET_DB = 45.0         # a piece this much below the track's loud parts (its 95th percentile) counts as silence
PAD_S = 0.5             # sound kept before and after each part with sound (soft starts and long endings)
GAP_S = 3.0             # silence shorter than this stays in, so the note writer keeps its context
JOIN_S = 1.0            # silence put between two parts with sound
MIN_SAVING = 0.15       # skip nothing when this would save less than 15 % of the time


def sound_spans(x: np.ndarray, rate: int) -> list[tuple[int, int]] | None:
    """[(first sample, end sample)] of the parts of x with sound, or None when skipping the rest saves too little."""
    step = max(1, int(PIECE_S * rate))
    n = len(x) // step
    if n < 4:
        return None
    level = np.sqrt(np.mean(x[:n * step].astype(np.float64).reshape(n, step) ** 2, axis=1))
    loud = float(np.percentile(level, 95))
    if loud <= 0:
        return None
    on = np.flatnonzero(level > loud * 10 ** (-QUIET_DB / 20))
    if not len(on):
        return None
    pad, gap = int(PAD_S / PIECE_S), int(GAP_S / PIECE_S)
    spans, a, b = [], on[0], on[0]
    for i in on[1:]:
        if i - b > gap:
            spans.append((a, b))
            a = i
        b = i
    spans.append((a, b))
    out = [(max(0, (a - pad) * step), min(len(x), (b + 1 + pad) * step)) for a, b in spans]
    kept = sum(e - s for s, e in out) + JOIN_S * rate * (len(out) - 1)
    return out if kept <= (1 - MIN_SAVING) * len(x) else None


def compact(x: np.ndarray, rate: int, spans: list[tuple[int, int]]) -> tuple[np.ndarray, list[tuple[float, float, float]]]:
    """x with only the spans, JOIN_S of silence between them, and [(start in x s, start in the result s, length s)]."""
    join = np.zeros(int(JOIN_S * rate), x.dtype)
    pieces, where, at = [], [], 0
    for i, (s, e) in enumerate(spans):
        if i:
            pieces.append(join)
            at += len(join)
        pieces.append(x[s:e])
        where.append((s / rate, at / rate, (e - s) / rate))
        at += e - s
    return np.concatenate(pieces), where


def restore(notes: np.ndarray, where: list[tuple[float, float, float]]) -> np.ndarray:
    """Move notes (onset s, offset s, ...) found in the compact audio back to their times in the full track. A note
    that starts in the added silence is dropped; a note that ends after its part is cut at the end of the part."""
    notes = np.asarray(notes, np.float64)
    if not len(notes):
        return notes
    out = notes.copy()
    keep = np.zeros(len(notes), bool)
    for src, dst, length in where:
        inside = (notes[:, 0] >= dst) & (notes[:, 0] < dst + length)
        shift = src - dst
        out[inside, 0] += shift
        out[inside, 1] = np.minimum(notes[inside, 1], dst + length) + shift
        keep |= inside
    return out[keep]


class NoteWriter:
    def __init__(self, device: str, on_stage: Callable[[int], None]):
        from dettato import Dettato

        self.model = Dettato.from_pretrained(device)
        self.on_stage = on_stage
        for idx, (part, method) in enumerate([("transcriber", "run"), ("repairer", "from_run"), ("grouper", "group"),
                                              ("drums", "transcribe")]):
            obj = getattr(self.model, part, None)
            fn = getattr(obj, method, None) if obj is not None else None
            if fn is None:
                log.info("dettato has no %s.%s; that stage will not be shown", part, method)
                continue
            setattr(obj, method, self._announce(idx, fn))

    def _announce(self, idx: int, fn):
        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            try:
                self.on_stage(idx)
            except Stopped:
                raise
            except Exception:  # noqa: BLE001
                pass
            return fn(*args, **kwargs)
        return wrapper

    def transcribe(self, path: str, fade=None):
        """-> dettato.Transcription (tracks with notes as (N, 4) arrays: onset s, offset s, pitch, velocity). The
        silent parts of the track are not sent to the note writer (sound_spans). fade: the song's fade-out
        (dynamics.Fade), turned up again so that the note writer hears its notes."""
        try:
            import soundfile as sf

            x, rate = sf.read(path, dtype="float32", always_2d=True)
            x = x.mean(1)
            if fade is not None:
                x = fade.lift(x, int(rate))
        except Exception:  # noqa: BLE001  (a file that soundfile cannot read: the note writer reads it itself)
            return self.model.transcribe(path)
        spans = sound_spans(x, int(rate))
        if spans is None:
            return self.model.transcribe(x, int(rate))
        y, where = compact(x, int(rate), spans)
        log.info("note writer: %s has sound in %.0f of %.0f s; the rest is skipped", os.path.basename(path),
                 len(y) / rate, len(x) / rate)
        result = self.model.transcribe(y, int(rate))
        for t in result.tracks:
            t.notes = restore(t.notes, where)
        result.seconds = len(x) / rate
        return result

    def free(self):
        import gc

        import torch

        self.model = None
        gc.collect()
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
