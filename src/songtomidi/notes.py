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

    def transcribe(self, path: str):
        """-> dettato.Transcription (tracks with notes as (N, 4) arrays: onset s, offset s, pitch, velocity)."""
        return self.model.transcribe(path)

    def free(self):
        import gc

        import torch

        self.model = None
        gc.collect()
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
