"""A small network that hears the chords of a recording (Jiang, Chen, Li and Xia 2019, "Large-vocabulary chord transcription via chord
structure decomposition"). SongToMIDI uses it together with the notes to find the chord of each beat (chords.py).

The weights are the 5 networks of their release (MIT License, LICENSE.txt), as 16-bit numbers. This file is new code for the same networks,
with PyTorch only: a spectrogram with 3 bands for each semitone, 10 small filters, one layer with a memory in both directions, and an answer 43
times a second. The 5 answers are averaged.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import torch
import torch.nn.functional as F
from torch import nn

from ..chords import SPLIT

RATE, HOP, MODELS = 22050, 512, 5              # 43 frames a second (chords.HEARD_FPS)
LOWEST, BANDS, SEMITONE = "C1", 252, 3
PIECE = 1000                          # frames: the networks learned from pieces of this length (23 s)
MORE = 4 + 3 + 3                      # notes above the seventh (9, 11, 13), which SongToMIDI does not use


def spectrogram(x: np.ndarray, rate: int) -> np.ndarray:
    """(frames, BANDS) of mono audio: the strength of each third of a semitone from C1, 7 octaves, in the tuning of the song."""
    import librosa

    if rate != RATE:
        import soxr

        x = soxr.resample(x, rate, RATE)
    x = np.asarray(x, np.float32)
    if len(x) < RATE:
        x = np.pad(x, (0, RATE - len(x)))
    return np.abs(librosa.hybrid_cqt(x, sr=RATE, hop_length=HOP, fmin=librosa.note_to_hz(LOWEST), n_bins=BANDS,
                                     bins_per_octave=12 * SEMITONE, tuning=None)).astype(np.float32).T


class Net(nn.Module):
    # filter: channels in and out, frames of padding on the side of the pitch; a number alone: only the strongest of so many bands goes on
    FILTERS = ((1, 16, 1), (16, 16, 1), (16, 16, 1), 3, (16, 32, 1), (32, 32, 1), (32, 32, 1), 3, (32, 64, 1), (64, 64, 1), 4,
               (64, 80, 0), (80, 80, 0))

    def __init__(self):
        super().__init__()
        self.filters = nn.ModuleList(nn.Conv2d(a, b, 3, padding=(1, side)) for a, b, side in (f for f in self.FILTERS if isinstance(f, tuple)))
        self.memory = nn.LSTM(240, 96, batch_first=True, bidirectional=True)
        self.answer = nn.Linear(192, sum(SPLIT) + MORE)

    def forward(self, x):                                       # (pieces, time, BANDS) -> (pieces, time, chords.SPLIT): how likely
        x, filters = x[:, None], iter(self.filters)
        for f in self.FILTERS:
            x = F.selu(F.instance_norm(next(filters)(x))) if isinstance(f, tuple) else F.max_pool2d(x, (1, f))
        parts = self.answer(self.memory(x.transpose(1, 2).flatten(2))[0]).split((*SPLIT, MORE), -1)
        return torch.cat([p.softmax(-1) for p in parts[:3]], -1)


def load() -> list[Net]:
    from safetensors.torch import load_file

    weights = load_file(str(Path(__file__).with_name("chords.safetensors")))
    nets = []
    for i in range(MODELS):
        net = Net()
        net.load_state_dict({k[2:]: v.float() for k, v in weights.items() if k.startswith(f"{i}.")})
        nets.append(net.eval())
    return nets


@torch.inference_mode()
def listen(spec: np.ndarray, device: str, on_piece) -> np.ndarray:
    """spec: (frames, BANDS) -> (frames, sum of chords.SPLIT): how likely each answer is in each frame."""
    nets = [net.to(device) for net in load()]
    n = len(spec)
    starts = sorted({*range(0, max(1, n - PIECE + 1), PIECE), max(0, n - PIECE)})             # the last piece is whole too
    out, x = np.zeros((n, sum(SPLIT)), np.float32), torch.from_numpy(np.asarray(spec, np.float32))
    for i, at in enumerate(starts):
        piece = x[at: at + PIECE][None].to(device)
        out[at: at + PIECE] = (sum(net(piece) for net in nets) / MODELS)[0].cpu().numpy()
        on_piece(i + 1, len(starts))
    return out
