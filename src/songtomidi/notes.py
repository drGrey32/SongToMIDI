"""Writing down the notes with dettato, and reporting which of its four stages is running.

dettato runs four models in a chain and has no progress callback. Its four models are wrapped on the loaded instance
(not in dettato's code), so the screen can show "listening for notes", "double-checking", "sorting by instrument" and
"finding drum hits" as each one starts. If a future dettato renames one of them, that stage is simply not shown.
"""
from __future__ import annotations

import functools
import logging
from typing import Callable

from .state import Stopped

log = logging.getLogger("songtomidi")

STAGES = ["Listening for notes", "Double-checking every note", "Sorting notes by instrument", "Finding drum hits"]
STAGE_ICONS = ["👂", "🔍", "🗂", "🥁"]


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
