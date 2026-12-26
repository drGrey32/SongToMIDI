"""The original song on the style page as a clean minus one: a new mix of the separated instruments, without the voice.

The instruments as the separation leaves them do not sound like a studio mix: a soft rest of the voice and its echo is in each of them, the room of
the recording is in all of them, and the background gets darker each time somebody sings. So this mix does what a sound engineer does:

1. Each instrument is open only while it plays. The notes of the song say when that is: in the pauses, only the rest of the others is left.
2. Echo and background noise get softer (`dry`): in each narrow band of tones, what is far under its last loud moment goes down more. A note that is
   held stays as it is.
3. The instruments are about equally loud, as in the style (`balance`), but no one gets more than LIFT: a very soft track has more faults than music.

It needs only what the history keeps, so it works for the songs of older versions too, and numpy only: the window process makes it."""
from __future__ import annotations

import numpy as np

from . import balance

SIZE, HOP = 2048, 512          # samples: one piece of the sound, and from one to the next
BEFORE = 2.0                   # s: the sound before the part, so that its start is like its middle
HOLD = {True: 0.45, False: 0.30}         # s: how long an instrument stays open after a drum hit, and after the end of a note
CLOSE = 0.15                   # s: how fast it closes then
SHUT = 0.12                    # how open it is in the pauses (-18 dB): a note that the note writer did not hear is soft, and not gone
# for `dry`: how much more softer things go down, and how many seconds a loud moment counts (it gets 60 dB softer in this time: an echo is faster).
# The notes of a guitar or a violin ring as long as an echo: only a drum hit is short, so the echo of the drums can go down the most (EXPERTS)
DRY = {"drums": (0.9, 6.0)}
GENTLE = (0.35, 3.0)
LEAST = 0.06                   # the most that `dry` takes away (-24 dB)
LIFT = 6.0                     # dB: how much an instrument gets louder or softer at most
UNKNOWN = 15.0                 # dB: an instrument with no notes in the song is in the mix only when it is not more than this under the loudest one


def opened(tracks: list[dict], start: float, frames: int, step: float) -> np.ndarray | None:
    """How open an instrument is at each piece of the sound: 1 while one of these tracks plays. None: they have no notes there."""
    t = start + np.arange(frames) * step
    target = np.zeros(frames, bool)
    for track in tracks:
        for a, b, *_ in track["notes"]:
            if b > start - 1 and a < t[-1] + 1:
                target |= (t >= a - 0.03) & (t <= (a if track["drums"] else b) + HOLD[track["drums"]])
    if not target.any():
        return None
    out, now, fall = np.empty(frames), 0.0, np.exp(-step / CLOSE)
    for i, on in enumerate(target):
        now = 1.0 if on else now * fall
        out[i] = now
    return SHUT + (1 - SHUT) * out


def dry(power: np.ndarray, much: float, memory: float, step: float) -> np.ndarray:
    """What makes echo and noise softer: a gain for each piece and band. power: (pieces, bands)."""
    p = np.pad(power, ((1, 1), (2, 2)), mode="edge")
    p = (p[:-2] + p[1:-1] + p[2:]) / 3                                     # with its neighbours: no single tones that come and go
    near = (p[:, :-4] + p[:, 1:-3] + p[:, 2:-2] + p[:, 3:-1] + p[:, 4:]) / 5
    fall, top, out = 10 ** (-6 * step / memory), np.zeros(power.shape[1]), np.empty_like(power)
    for i, row in enumerate(near):
        top = np.maximum(row, top * fall)
        out[i] = row / np.maximum(top, 1e-12)
    return np.clip(out ** (much / 2), LEAST, 1.0)


def clean(x: np.ndarray, rate: int, stem: str, tracks: list[dict], start: float) -> np.ndarray | None:
    """One instrument, dry and with soft pauses. x: (samples, channels), from `start` (s) on. None: it does not play there."""
    step, w = HOP / rate, np.sqrt(np.hanning(SIZE + 1)[:SIZE])[:, None].astype(np.float32)
    padded = np.pad(x, ((SIZE, SIZE + HOP), (0, 0)))
    at = np.arange(0, len(padded) - SIZE, HOP)
    gate = opened(tracks, start - SIZE / 2 / rate, len(at), step) if tracks else np.ones(len(at))
    if gate is None:
        return None
    f = np.stack([np.fft.rfft(padded[a: a + SIZE] * w, axis=0) for a in at])                         # (pieces, bands, channels)
    f *= (dry((np.abs(f) ** 2).sum(2), *DRY.get(stem, GENTLE), step) * gate[:, None])[:, :, None].astype(np.float32)
    out = np.zeros_like(padded, dtype=np.float64)
    for a, piece in zip(at, f):
        out[a: a + SIZE] += np.fft.irfft(piece, SIZE, axis=0) * w
    return out[SIZE: SIZE + len(x)] / (SIZE / HOP / 2)


def loudness(x: np.ndarray, rate: int) -> float:
    """dB, all channels together, without the pauses"""
    n = rate // 5
    p = np.array([sum(10 ** (balance.measure(c, rate) / 10) for c in x[i: i + n].T) for i in range(0, max(1, len(x) - n + 1), n)])
    p = p[p > 1e-9]
    return float(10 * np.log10(p[p >= p.mean() / 10].mean())) if len(p) else -120.0


def mix(read, stems: list[str], tracks: list[dict], start: float, end: float) -> tuple[np.ndarray, int]:
    """The instruments of the song from start to end (s) as one sound, without the voice. -> ((samples, channels), samples a second).
    read(stem, start, end): the separated sound of an instrument; tracks: raw["tracks"]."""
    parts, rate = {}, 0
    for stem in (s for s in stems if s != "vocals"):
        mine = [t for t in tracks if t["stem"] == stem]
        x, rate = read(stem, start - BEFORE, end)
        got = clean(x, rate, stem, mine, start - BEFORE)
        if got is not None:
            parts[stem] = got[len(x) - int(round((end - start) * rate)):], bool(mine)
    loud = {k: loudness(x, rate) for k, (x, _) in parts.items()}
    top = max(loud.values(), default=-120.0)
    keep = [k for k, (_, known) in parts.items() if loud[k] > top - (45.0 if known else UNKNOWN)]
    if not keep:
        return np.zeros((int(round((end - start) * rate)), 2)), rate
    middle = float(np.median([loud[k] for k in keep]))
    return sum(parts[k][0] * 10 ** (float(np.clip(middle - loud[k], -LIFT, LIFT)) / 20) for k in keep), rate
