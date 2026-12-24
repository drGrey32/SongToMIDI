"""CED-tiny: a small network that knows 527 kinds of sound (Dinkel, Wang, Yan, Zhang and Wang 2023, "CED: Consistent ensemble
distillation for audio tagging"). SongToMIDI uses it to hear what an instrument sounds like (sounds.py).

The weights are mispeech/ced-tiny (Apache License 2.0, LICENSE.txt), as 16-bit numbers. This file is new code for the same network:
a spectrogram with 64 mel bands, pieces of 16 x 16, and 12 transformer blocks.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import torch
import torch.nn.functional as F
from torch import nn

RATE = 16000
PIECE_S = 10.0                 # the network hears at most this long at one time
WIDTH, HEADS, BLOCKS, PATCH, BANDS, FFT, HOP = 192, 3, 12, 16, 64, 512, 160


class Block(nn.Module):
    def __init__(self):
        super().__init__()
        self.norm1, self.norm2 = nn.LayerNorm(WIDTH, eps=1e-6), nn.LayerNorm(WIDTH, eps=1e-6)
        self.qkv, self.proj = nn.Linear(WIDTH, 3 * WIDTH), nn.Linear(WIDTH, WIDTH)
        self.fc1, self.fc2 = nn.Linear(WIDTH, 4 * WIDTH), nn.Linear(4 * WIDTH, WIDTH)

    def forward(self, x):
        b, n, _ = x.shape
        q, k, v = self.qkv(self.norm1(x)).reshape(b, n, 3, HEADS, -1).permute(2, 0, 3, 1, 4)
        x = x + self.proj(F.scaled_dot_product_attention(q, k, v).transpose(1, 2).reshape(b, n, -1))
        return x + self.fc2(F.gelu(self.fc1(self.norm2(x))))


def _mel() -> torch.Tensor:
    """(bins, bands): triangles, evenly spaced on the mel scale (HTK) from 0 to 8000 Hz."""
    hz = np.linspace(0, RATE / 2, FFT // 2 + 1)
    at = 700 * (10 ** (np.linspace(0, 2595 * np.log10(1 + RATE / 2 / 700), BANDS + 2) / 2595) - 1)
    up = (hz[:, None] - at[None, :-2]) / np.diff(at)[None, :-1]
    down = (at[None, 2:] - hz[:, None]) / np.diff(at)[None, 1:]
    return torch.from_numpy(np.maximum(0, np.minimum(up, down)).astype(np.float32))


class Net(nn.Module):
    def __init__(self):
        super().__init__()
        self.scale = nn.BatchNorm2d(BANDS)
        self.patch = nn.Conv2d(1, WIDTH, PATCH, PATCH)
        self.time = nn.Parameter(torch.zeros(1, WIDTH, 1, 63))
        self.freq = nn.Parameter(torch.zeros(1, WIDTH, BANDS // PATCH, 1))
        self.blocks = nn.ModuleList(Block() for _ in range(BLOCKS))
        self.norm = nn.LayerNorm(WIDTH, eps=1e-6)
        self.head_norm, self.head = nn.LayerNorm(WIDTH), nn.Linear(WIDTH, 527)
        self.register_buffer("mel", _mel(), persistent=False)
        self.register_buffer("window", torch.hann_window(FFT), persistent=False)

    def spectrogram(self, x):
        s = torch.stft(x, FFT, HOP, window=self.window, center=True, pad_mode="reflect", return_complex=True).abs() ** 2
        db = 10 * torch.log10(torch.clamp(s.transpose(1, 2) @ self.mel, min=1e-10)).transpose(1, 2)
        return torch.maximum(db, db.amax((1, 2), keepdim=True) - 120)

    def forward(self, x):
        """x: (pieces, samples) at 16 kHz -> (pieces, 192): what each piece sounds like."""
        s = self.scale(self.spectrogram(x)[:, :, None])[:, None, :, 0]
        s = s[..., : self.time.shape[3] * PATCH]
        h = self.patch(s)
        h = h + self.time[..., : h.shape[3]] + self.freq
        h = h.flatten(2).transpose(1, 2)
        for block in self.blocks:
            h = block(h)
        return self.norm(h).mean(1)

    def kinds(self, h):
        """The 527 kinds of AudioSet, 0 to 1 (for tests)."""
        return torch.sigmoid(self.head(self.head_norm(h)))


def load() -> Net:
    from safetensors.torch import load_file

    net = Net()
    net.load_state_dict({k: v.float() for k, v in load_file(str(Path(__file__).with_name("ced-tiny.safetensors"))).items()})
    return net.eval()
