"""Results of a step before the step is finished, for the window: the loudness of each instrument while the separation
model pulls the song apart, and a first draft of the notes while the note writer listens.

Everything here is measured from what the models give; nothing is made up to fill the wait. Each piece goes into
RunState.bits under a key of its own and is sent to the window once. A piece that cannot be made is left out: a picture
must never stop a conversion."""
from __future__ import annotations

import logging
import math
from itertools import pairwise

import numpy as np

log = logging.getLogger("songtomidi")

DRAFT_MAX = 6000          # draft notes sent for one track
DRAFT_PIECES = 150        # at most this many pieces for one track, also for a very long recording


class LiveSound:
    """The loudness of each instrument, in the columns of the song's picture, from the pieces that the model returns."""

    def __init__(self, state, levels: np.ndarray, seconds: float):
        self.state, self.levels = state, np.asarray(levels, np.float64)
        self.seconds, self.columns = float(seconds), len(levels)
        self.last, self.broken = None, False

    def add(self, start: float, rate: float, mix, out, names):
        """mix: (batch, channels, samples), what the model heard; out: (batch, instruments, channels, samples), what
        it made of it, from `start` seconds. The model can work at any level, so the loudness is taken as a share of
        the mix and put on the scale of the song's own picture."""
        if self.broken:
            return
        try:
            self._add(start, rate, mix, out, names)
        except Exception as e:  # noqa: BLE001
            self.broken = True
            log.info("no live picture of the separation: %s", e)

    def _add(self, start, rate, mix, out, names):
        import torch

        n = out.shape[-1]
        length = n / rate
        col = self.seconds / self.columns
        a, b = max(0, math.ceil(start / col - 1e-6)), min(self.columns, math.floor((start + length) / col + 1e-6))
        if b <= a:                                   # a long recording: one column is longer than the piece
            a = min(self.columns - 1, max(0, int((start + length / 2) / col)))
            b = a + 1
            edges = [0, n]
        else:
            edges = [min(n, max(0, round((c * col - start) * rate))) for c in range(a, b + 1)]
        if self.last == (a, b):
            return
        self.last = (a, b)
        with torch.no_grad():
            sound = torch.cat([mix[0].float().mean(0, keepdim=True)[..., :n], out[0].float().mean(1)])
            rms = torch.stack([sound[:, i:max(j, i + 1)].square().mean(1).sqrt() for i, j in pairwise(edges)], 1)
            rms = rms.cpu().numpy().astype(np.float64)
        share = np.where(rms[0] > 1e-7, rms[1:] / np.maximum(rms[0], 1e-7), 0.0)
        level = np.clip(np.nan_to_num(share * self.levels[a:b]), 0, 1).round(3)
        self.state.add_bit("live", {"at": a, "v": {k: level[i].tolist() for i, k in enumerate(names)}})


class LiveNotes:
    """The first draft of the notes of one track, sent in pieces as the note writer goes through it."""

    def __init__(self, state, key: str, seconds: float):
        self.state, self.key, self.seconds = state, key, max(1e-6, float(seconds))
        self.waiting: list[np.ndarray] = []
        self.sent, self.sent_at = 0, 0.0

    def add(self, notes: np.ndarray, at: float, last: bool = False):
        """notes: (N, 3) onset s, offset s, pitch; at: how far the note writer is, in seconds of the song."""
        if len(notes) and self.sent < DRAFT_MAX:
            self.waiting.append(np.asarray(notes, np.float64)[:, :3])
        if self.waiting and (last or abs(at - self.sent_at) >= self.seconds / DRAFT_PIECES):
            piece = np.concatenate(self.waiting)
            self.waiting, self.sent_at = [], at
            self.sent += len(piece)
            self.state.add_bit(f"draft:{self.key}", piece)
