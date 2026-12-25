"""All-In-One: a small network that hears the parts of a song, intro, verse, chorus, bridge, outro (Kim and Nam 2023, "All-in-one metrical
and functional structure analysis with neighborhood attentions on demixed audio"). SongToMIDI uses it to find the sections of a
Yamaha style (sections.py).

The weights are 4 of the 8 "harmonix" models of taejunkim/allinone (MIT License, LICENSE.txt), as 16-bit numbers. This file is new code for the same
networks, with PyTorch only: 4 spectrograms (bass, drums, the other instruments, vocals), 11 blocks that look at 5 moments
farther and farther away, and one answer for each hundredth of a second. The 4 answers are averaged.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import torch
import torch.nn.functional as F
from torch import nn

from ..allin1_names import LABELS, TRACKS

RATE, FPS, HOP, FFT = 44100, 100, 441, 2048
WIDTH, HEADS, BLOCKS, NEAR, BANDS, MODELS = 24, 2, 11, 5, 81, 4


# ---- the spectrogram ---------------------------------------------------------------------------------------------------

def _filters() -> np.ndarray:
    """(bins, BANDS): triangles between the notes from 30 Hz to 17 kHz, 12 in an octave; each one adds up to 1."""
    notes = 440.0 * 2.0 ** (np.arange(np.floor(np.log2(30 / 440) * 12), np.ceil(np.log2(17000 / 440) * 12)) / 12)
    notes = notes[(notes >= 30) & (notes <= 17000)]
    at = np.unique(np.clip(np.round(notes * FFT / RATE), 1, FFT // 2 - 1).astype(int))
    out = []
    for a, b, c in zip(at, at[1:], at[2:]):
        if c - a < 2:
            b, c = a, a + 1
        row = np.zeros(FFT // 2)
        row[a:b] = np.linspace(0, 1, b - a, endpoint=False)
        row[b:c] = np.linspace(1, 0, c - b, endpoint=False)
        out.append(row / row.sum())
    return np.array(out, np.float32).T


def spectrogram(x: np.ndarray, rate: int) -> np.ndarray:
    """(frames, BANDS) of one track (samples)."""
    if rate != RATE:
        x = np.interp(np.arange(0, len(x) * RATE / rate) * rate / RATE, np.arange(len(x)), x)
    n = int(np.ceil(len(x) / HOP))
    y = torch.from_numpy(np.pad(np.asarray(x, np.float32), (FFT // 2, FFT + HOP)))
    window = torch.from_numpy(np.hanning(FFT).astype(np.float32))
    bank, out = torch.from_numpy(_filters()), []
    for a in range(0, n, 4096):
        b = min(n, a + 4096)
        rows = y[a * HOP:(b - 1) * HOP + FFT].unfold(0, FFT, HOP) * window
        out.append(torch.log10(torch.fft.rfft(rows).abs()[:, :-1] @ bank + 1))
    return torch.cat(out).numpy() if out else np.zeros((0, BANDS), np.float32)


# ---- the network -------------------------------------------------------------------------------------------------------

def _near(n: int, step: int, device=None) -> tuple[torch.Tensor, torch.Tensor]:
    """For each of n places the 5 places that it looks at, `step` apart, and how far away they are (0 to 8, 4 is the place
    itself). At the start and at the end the 5 places move inside."""
    i = torch.arange(n, device=device)
    first = i % step
    last = first + step * torch.div(n - 1 - first, step, rounding_mode="floor") - (NEAR - 1) * step
    start = torch.maximum(torch.minimum(i - NEAR // 2 * step, last), first)
    at = start[:, None] + step * torch.arange(NEAR, device=device)
    return at, torch.div(at - i[:, None], step, rounding_mode="floor") + NEAR - 1


class Attention(nn.Module):
    """Each moment looks at the moments near it: 5 of its own instrument, or 5 of each instrument."""

    def __init__(self, *shape: int):
        super().__init__()
        self.q, self.k, self.v, self.out = (nn.Linear(WIDTH, WIDTH) for _ in range(4))
        self.place = nn.Parameter(torch.zeros(HEADS, *shape))

    def forward(self, x, step: int = 1, tracks: int | None = None):   # (tracks, time, WIDTH) -> the first `tracks` of them
        k, n, _ = x.shape
        q, key, v = (f(x).transpose(1, 2).reshape(k, HEADS, -1, n) for f in (self.q, self.k, self.v))
        q = q[:tracks] / q.shape[2] ** 0.5
        at, far = _near(n, step, x.device)
        keys, values = ([y.index_select(3, at[:, t]) for t in range(NEAR)] for y in (key, v))
        if self.place.dim() == 2:
            looks = [(keys[t], values[t], self.place[:, far[:, t]]) for t in range(NEAR)]
        else:                                                         # 5 rows, so each row sees all rows
            up = torch.arange(NEAR, device=x.device)[:, None] - torch.arange(len(q), device=x.device) + NEAR - 1
            looks = [(keys[t][r:r + 1], values[t][r:r + 1], self.place[:, up[r]][:, :, far[:, t]].transpose(0, 1))
                     for r in range(NEAR) for t in range(NEAR)]
        share = torch.stack([(q * y).sum(2).add_(place) for y, _, place in looks]).softmax(0)
        out = torch.zeros_like(q)
        for (_, y, _), part in zip(looks, share):
            out.addcmul_(part[:, :, None], y)
        return self.out(out.reshape(len(q), WIDTH, n).transpose(1, 2))


def _pad(x, tracks: int, time: int):
    return F.pad(x, (0, 0, 0, max(0, time - x.shape[1]), 0, max(0, tracks - x.shape[0])))


class Block(nn.Module):
    def __init__(self, step: int):
        super().__init__()
        self.step = step
        self.norm1, self.norm2 = nn.LayerNorm(WIDTH), nn.LayerNorm(2 * WIDTH)
        self.near, self.far = Attention(2 * NEAR - 1), Attention(2 * NEAR - 1)
        self.fc1, self.fc2 = nn.Linear(2 * WIDTH, 8 * WIDTH), nn.Linear(8 * WIDTH, WIDTH)
        self.norm3, self.norm4 = nn.LayerNorm(WIDTH), nn.LayerNorm(WIDTH)
        self.between = Attention(2 * NEAR - 1, 2 * NEAR - 1)
        self.fc3, self.fc4 = nn.Linear(WIDTH, 4 * WIDTH), nn.Linear(4 * WIDTH, WIDTH)

    def forward(self, x):
        k, n, _ = x.shape
        y = _pad(self.norm1(x), k, 2 * NEAR * self.step)
        a, b = x + self.near(y, self.step)[:, :n], x + self.far(y, 2 * self.step)[:, :n]
        x = (a + b) / 2 + self.fc2(F.gelu(self.fc1(self.norm2(torch.cat([a, b], -1)))))
        x = x + self.between(_pad(self.norm3(x), NEAR, NEAR), 1, k)[:, :n]
        return x + self.fc4(F.gelu(self.fc3(self.norm4(x))))


class Net(nn.Module):
    def __init__(self):
        super().__init__()
        self.conv0 = nn.Conv2d(1, WIDTH // 2, (3, 3), padding=(1, 0))
        self.conv1 = nn.Conv2d(WIDTH // 2, WIDTH, (1, 12))
        self.conv2 = nn.Conv2d(WIDTH, WIDTH, (3, 3), padding=(1, 0))
        self.norm0, self.norm = nn.LayerNorm(WIDTH), nn.LayerNorm(WIDTH)
        self.blocks = nn.ModuleList(Block(2 ** i) for i in range(BLOCKS))
        self.section, self.label = nn.Linear(4 * WIDTH, 1), nn.Linear(4 * WIDTH, len(LABELS))

    def forward(self, x):                                             # (tracks, time, BANDS)
        x = x[:, None]
        for conv in (self.conv0, self.conv1, self.conv2):
            x = F.elu(F.max_pool2d(conv(x), (1, 3)))
        x = self.norm0(x[..., 0].transpose(1, 2))
        for block in self.blocks:
            x = block(x)
        x = self.norm(x).transpose(0, 1).flatten(1)
        return self.section(x)[:, 0], self.label(x)


def load() -> list[Net]:
    from safetensors.torch import load_file

    weights = load_file(str(Path(__file__).with_name("harmonix.safetensors")))
    nets = []
    for i in range(MODELS):
        net = Net()
        net.load_state_dict({k[2:]: v.float() for k, v in weights.items() if k.startswith(f"{i}.")})
        nets.append(net.eval())
    return nets


@torch.inference_mode()
def listen(spec: np.ndarray, device: str = "cpu", on_piece=None) -> tuple[np.ndarray, np.ndarray]:
    """spec: (4 tracks, frames, BANDS), in the order of TRACKS -> how sure the networks are that a new part starts at each
    hundredth of a second (0 to 1), and how likely each of LABELS is there (frames, 10)."""
    x = torch.from_numpy(np.asarray(spec, np.float32)).to(device)
    new, label = torch.zeros(x.shape[1], device=device), torch.zeros(x.shape[1], len(LABELS), device=device)
    for i, net in enumerate(load()):
        if on_piece:
            on_piece(i, MODELS)
        a, b = net.to(device)(x)
        new += a / MODELS
        label += b / MODELS
    return new.sigmoid().cpu().numpy(), label.softmax(-1).cpu().numpy()
