"""Beat This!, a network that finds the beats and the bar lines in a recording.

Francesco Foscarin, Jan Schlueter, Gerhard Widmer: "Beat This! Accurate Beat Tracking Without DBN Postprocessing",
ISMIR 2024. https://github.com/CPJKU/beat_this, code and weights: MIT License (LICENSE.txt in this folder).

This is their small model, written again for use only (no training) with PyTorch alone: their package needs torchaudio,
which has to match the PyTorch build of each computer. The names of the layers are the same, so their weights load.
small0.safetensors holds the weights of small0.ckpt in half precision (4 MB). They come with SongToMIDI, so nothing is
downloaded.
"""
from __future__ import annotations

import os

import numpy as np
import torch
import torch.nn.functional as F
from torch import nn

FPS = 50                     # frames per second of the spectrogram and of the result
RATE, N_FFT, HOP, BANDS = 22050, 1024, 441, 128
CHUNK, BORDER = 1500, 6      # the network reads 30 s at a time; the frames at the edges of a piece are not used
WEIGHTS = os.path.join(os.path.dirname(__file__), "small0.safetensors")
DIM, HEAD = 128, 32


class RMSNorm(nn.Module):
    def __init__(self, size):
        super().__init__()
        self.scale = size ** 0.5
        self.gamma = nn.Parameter(torch.ones(size))

    def forward(self, x):
        return F.normalize(x, dim=-1) * self.scale * self.gamma


class FeedForward(nn.Module):
    def __init__(self, dim):
        super().__init__()
        self.net = nn.Sequential(RMSNorm(dim), nn.Linear(dim, dim * 4), nn.GELU(), nn.Identity(),
                                 nn.Linear(dim * 4, dim))

    def forward(self, x):
        return self.net(x)


class Rotary(nn.Module):
    """Rotary position embedding (Su et al. 2021): pairs of values turn with their place in the sequence."""

    def __init__(self):
        super().__init__()
        self.freqs = nn.Parameter(1.0 / (10000 ** (torch.arange(0, HEAD, 2).float() / HEAD)), requires_grad=False)

    def forward(self, x):                                       # (batch, heads, sequence, HEAD)
        turn = torch.arange(x.shape[-2], device=x.device).float()[:, None] * self.freqs[None]
        a, b = x[..., 0::2], x[..., 1::2]
        cos, sin = turn.cos(), turn.sin()
        return torch.stack((a * cos - b * sin, b * cos + a * sin), -1).flatten(-2)


class Attention(nn.Module):
    def __init__(self, dim, rotary):
        super().__init__()
        self.heads = dim // HEAD
        self.rotary_embed = rotary
        self.norm = RMSNorm(dim)
        self.to_qkv = nn.Linear(dim, dim * 3, bias=False)
        self.to_gates = nn.Linear(dim, self.heads)
        self.to_out = nn.Sequential(nn.Linear(dim, dim, bias=False))

    def forward(self, x):
        x = self.norm(x)
        b, n, _ = x.shape
        q, k, v = self.to_qkv(x).view(b, n, 3, self.heads, HEAD).permute(2, 0, 3, 1, 4)
        out = F.scaled_dot_product_attention(self.rotary_embed(q), self.rotary_embed(k), v)
        out = out * self.to_gates(x).transpose(1, 2)[..., None].sigmoid()
        return self.to_out(out.transpose(1, 2).reshape(b, n, -1))


class Partial(nn.Module):
    """Attention over the frequencies, then over the time, of (batch, channels, frequencies, time)."""

    def __init__(self, dim, rotary):
        super().__init__()
        self.attnF, self.ffF = Attention(dim, rotary), FeedForward(dim)
        self.attnT, self.ffT = Attention(dim, rotary), FeedForward(dim)

    def forward(self, x):
        b, c, f, t = x.shape
        x = x.permute(0, 3, 2, 1).reshape(b * t, f, c)
        x = x + self.attnF(x)
        x = x + self.ffF(x)
        x = x.view(b, t, f, c).transpose(1, 2).reshape(b * f, t, c)
        x = x + self.attnT(x)
        x = x + self.ffT(x)
        return x.view(b, f, t, c).permute(0, 3, 1, 2)


class Transformer(nn.Module):
    def __init__(self, dim, depth, rotary):
        super().__init__()
        self.layers = nn.ModuleList(nn.ModuleList([Attention(dim, rotary), FeedForward(dim)]) for _ in range(depth))
        self.norm = RMSNorm(dim)

    def forward(self, x):
        for attn, ff in self.layers:
            x = attn(x) + x
            x = ff(x) + x
        return self.norm(x)


class BeatThis(nn.Module):
    def __init__(self):
        super().__init__()
        rotary = Rotary()
        self.frontend = nn.Module()
        stem = self.frontend.stem = nn.Module()
        stem.bn1d = nn.BatchNorm1d(BANDS)
        stem.conv2d = nn.Conv2d(1, 32, (4, 3), (4, 1), (0, 1), bias=False)
        stem.bn2d = nn.BatchNorm2d(32)
        self.frontend.blocks = nn.ModuleList()
        for dim in (32, 64, 128):
            block = nn.Module()
            block.partial = Partial(dim, rotary)
            block.conv2d = nn.Conv2d(dim, dim * 2, (2, 3), (2, 1), (0, 1), bias=False)
            block.norm = nn.BatchNorm2d(dim * 2)
            self.frontend.blocks.append(block)
        self.frontend.linear = nn.Linear(256 * 4, DIM)
        self.transformer_blocks = Transformer(DIM, 6, rotary)
        self.task_heads = nn.Module()
        self.task_heads.beat_downbeat_lin = nn.Linear(DIM, 2)

    def forward(self, x):                                       # (batch, time, BANDS) -> (batch, time, 2)
        stem = self.frontend.stem
        x = stem.bn1d(x.transpose(1, 2))[:, None]
        x = F.gelu(stem.bn2d(stem.conv2d(x)))
        for block in self.frontend.blocks:
            x = F.gelu(block.norm(block.conv2d(block.partial(x))))
        x = self.frontend.linear(x.permute(0, 3, 1, 2).flatten(2))
        out = self.task_heads.beat_downbeat_lin(self.transformer_blocks(x)).float()
        return torch.stack((out[..., 0] + out[..., 1], out[..., 1]), -1)      # a bar line is a beat too


def load(device: str = "cpu") -> BeatThis:
    from safetensors.torch import load_file

    model = BeatThis()
    model.load_state_dict({k: v.float() if v.is_floating_point() else v for k, v in load_file(WEIGHTS).items()})
    return model.to(device).eval()


def spectrogram(audio: np.ndarray, rate: int) -> np.ndarray:
    """(frames, BANDS) of mono audio: 50 frames per second, 30 Hz to 11 kHz, log(1 + 1000 x)."""
    import librosa

    if rate != RATE:
        import soxr

        audio = soxr.resample(audio, rate, RATE)
    if len(audio) < N_FFT:
        audio = np.pad(audio, (0, N_FFT - len(audio)))
    mel = torch.from_numpy(librosa.filters.mel(sr=RATE, n_fft=N_FFT, n_mels=BANDS, fmin=30, fmax=11000, norm=None))
    s = torch.stft(torch.from_numpy(np.ascontiguousarray(audio, np.float32)), N_FFT, HOP,
                   window=torch.hann_window(N_FFT), return_complex=True).abs() / N_FFT ** 0.5
    return torch.log1p(1000 * (mel.float() @ s)).T.numpy()


def listen(spec: np.ndarray, device: str = "cpu", model: BeatThis | None = None, on_piece=None) -> np.ndarray:
    """(frames, 2): how sure the network is of a beat and of a bar line at each frame (logits: 0 = 50 %)."""
    model = model or load(device)
    n = len(spec)
    out = np.full((n, 2), -20.0)
    starts = list(range(-BORDER, max(1, n - BORDER), CHUNK - 2 * BORDER))
    if n > CHUNK - 2 * BORDER:
        starts[-1] = n - (CHUNK - BORDER)
    x = torch.from_numpy(np.asarray(spec, np.float32))
    for i, at in enumerate(reversed(starts)):                   # the earlier piece wins where two overlap
        piece = F.pad(x[max(at, 0): min(at + CHUNK, n)], (0, 0, max(0, -at), max(0, min(BORDER, at + CHUNK - n))))
        with torch.inference_mode():
            y = model(piece[None].to(device))[0].cpu().numpy()[BORDER:-BORDER]
        out[at + BORDER: at + BORDER + len(y)] = y
        if on_piece:
            on_piece(i + 1, len(starts))
    return out
