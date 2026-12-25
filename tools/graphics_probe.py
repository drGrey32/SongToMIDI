"""Compares the graphics part of an Apple chip with the processor: each separation model and the note writer. Temporary (graphics.yml)."""
from __future__ import annotations

import os
import platform
import sys
import time
from pathlib import Path

import numpy as np
import soundfile as sf
import torch
import torch.nn.functional as F

from songtomidi import audio, notes, separate
from songtomidi.settings import models_folder

CARD = os.environ.get("PROBE", "mps")


def error(a, b) -> str:
    """How far b is from a, in dB: 40 or more is the same sound, 0 or less is another sound."""
    a, b = np.asarray(a, np.float64), np.asarray(b, np.float64)
    n = min(len(a), len(b))
    a, b = a[:n], b[:n]
    if not np.isfinite(b).all():
        return "not a number"
    return f"{10 * np.log10(((a ** 2).sum() + 1e-9) / (((a - b) ** 2).sum() + 1e-9)):.1f} dB"


def operations():
    torch.manual_seed(0)
    x, wide = torch.randn(4, 48, 2048), torch.randn(8, 512, 64)
    lstm, conv = torch.nn.LSTM(64, 64, 2, bidirectional=True).eval(), torch.nn.Conv1d(48, 96, 8, 4, 2).eval()
    back, norm = torch.nn.ConvTranspose1d(48, 96, 8, 4).eval(), torch.nn.GroupNorm(4, 48).eval()
    lin, big = torch.nn.Linear(64, 64).eval(), torch.nn.Linear(512, 2048).eval()

    def heads(t, n):
        return t.reshape(t.shape[0], t.shape[1], n, -1).transpose(1, 2)

    tests = {
        "matmul": lambda d: wide.to(d) @ wide.to(d).transpose(1, 2),
        "conv1d": lambda d: conv.to(d)(x.to(d)),
        "conv_transpose1d": lambda d: back.to(d)(x.to(d)),
        "group_norm": lambda d: norm.to(d)(x.to(d)),
        "gelu": lambda d: F.gelu(x.to(d)),
        "softmax": lambda d: torch.softmax(wide.to(d), -1),
        "linear": lambda d: lin.to(d)(wide.to(d)),
        "linear, 2 dimensions": lambda d: lin.to(d)(wide.reshape(-1, 64).to(d)),
        "linear, 1 in the batch": lambda d: lin.to(d)(wide[:1].to(d)),
        "linear, 4 dimensions": lambda d: lin.to(d)(wide.reshape(8, 16, 32, 64).to(d)),
        "linear, no bias": lambda d: F.linear(wide.to(d), lin.weight.detach().to(d)),
        "linear, wide": lambda d: big.to(d)(torch.cat([wide] * 8, -1).to(d)),
        "matmul with 2 dimensions": lambda d: wide.to(d) @ lin.weight.detach().to(d).T,
        "lstm": lambda d: lstm.to(d)(wide.to(d))[0],
        "stft": lambda d: torch.view_as_real(torch.stft(x[:, 0].to(d), 512, 128, window=torch.hann_window(512).to(d), return_complex=True)),
        "einsum": lambda d: torch.einsum("bic,bjc->bij", wide.to(d), wide.to(d)),
        **{f"attention {n} heads, {length} long": (lambda d, n=n, length=length: F.scaled_dot_product_attention(
            *[heads(wide[:, :length].to(d), n)] * 3)) for n in (1, 4, 8) for length in (60, 512)},
    }
    with torch.no_grad():
        for name, run in tests.items():
            a = run("cpu").float().numpy().ravel()
            try:
                print(f"  {name:32} {error(a, run(CARD).float().cpu().numpy().ravel())}", flush=True)
            except Exception as e:  # noqa: BLE001
                print(f"  {name:32} {type(e).__name__}: {str(e)[:120]}", flush=True)


def main(song: str):
    print(f"macOS {platform.mac_ver()[0]}, PyTorch {torch.__version__}, mps {torch.backends.mps.is_available()}", flush=True)
    audio.ensure_ffmpeg_on_path()
    if len(sys.argv) > 2:
        plain = F.linear
        F.linear = lambda x, weight, bias=None: plain(x, weight) if bias is None else plain(x, weight) + bias
        print("the bias of each linear layer is added in a second step", flush=True)
    operations()
    folder, sounds = Path("probe" + "".join(sys.argv[2:])), {}
    for m in sorted((m for m in separate.MODELS if m.filename), key=lambda m: m.key != "fast"):
        for device, turn in (("cpu", 1), (CARD, 2), (CARD, 3)):
            t = time.monotonic()
            try:
                stems = separate.separate(song, str(folder / f"{m.key}-{device}{turn}"), m, models_folder(), lambda *_: None, device=device)
            except Exception as e:  # noqa: BLE001
                print(f"{m.key} {device}: {type(e).__name__}: {str(e)[:200]}", flush=True)
                continue
            sounds[m.key, device, turn] = {k: sf.read(p)[0].ravel() for k, p in stems.items()}
            if device == "cpu" and m.key == "fast":
                paths = stems
            print(f"{m.key} {device} {turn}: {time.monotonic() - t:.0f} s", flush=True)
        for a, b in ((("cpu", 1), (CARD, 2)), ((CARD, 2), (CARD, 3))):
            if (m.key, *a) in sounds and (m.key, *b) in sounds:
                one, two = sounds[m.key, *a], sounds[m.key, *b]
                print(f"  {m.key}: {b[0]} {b[1]} against {a[0]} {a[1]}:",
                      {k: (error(one[k], two[k]), round(float(np.sqrt((one[k] ** 2).mean())), 4)) for k in one}, flush=True)
    for device in ("cpu", CARD):                       # the notes of the same tracks, from the processor
        writer = notes.NoteWriter(device, lambda _: None)
        for stem in ("drums", "bass", "other"):
            found = writer.transcribe(paths[stem], want="drums" if stem == "drums" else "notes").tracks
            print(f"  notes {device} {stem}:", sum(len(t.notes) for t in found), flush=True)
        writer.free()


if __name__ == "__main__":
    main(sys.argv[1])
