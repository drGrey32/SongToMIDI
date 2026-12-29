"""SongToMIDI listens to its own style: each join between two buttons as sound, before the user hears it.

The owner, 2026-12-29: "make the transitions sound as one", and "I don't want to keep telling you to fix a song, either you figure it out for all
songs or the app figures it out itself". Rules about notes and volumes did not find what a listener hears at a join. So the program makes the last
moment of a button and the first moment of the next one as sound, with the sounds of the style page, and measures what the ear notices there:

- "gone": what sounded a moment ago stops suddenly, and nothing takes its place;
- "hole": the sound nearly goes away around the join;
- "step": the instruments (without the drums) are much louder or softer in the next beat;
- "other": the harmony has other notes than a moment before.

A song has all of this at its own bar lines too, but seldom so much. LIMITS: what 97.5 % of the bar lines of 20 complete recordings stay under, with
the same sounds (EXPERTS, The joins). `bad` is 0 when a join is as good as a usual bar line. yamaha._stepped chooses the Mains with it (steps.Piece),
and the way out of an intro and a break (yamaha._lead).
"""
from __future__ import annotations

import functools
from dataclasses import dataclass

import numpy as np

from . import balance, library

LIMITS = {"gone": 3.4, "hole": 43.6, "step": 12.0, "other": 0.8}
FROM = 0.75                    # a join gets worse from this part of a limit on
RATE = library.RATE
SIZE = 1024                    # samples that the ear takes together (46 ms)
MORE_S = 0.12                  # s: a little more than one beat on each side
RINGS_S = 1.6                  # s: a note that ended so long ago can still ring
FLOOR_DB = 45.0                # dB: what is so much softer than the loudest band is not heard
BANDS = 39


@functools.lru_cache(1)
def _ear() -> np.ndarray:
    """(bands, frequencies): the bands of the ear from 60 Hz to 9 kHz"""
    f = np.fft.rfftfreq(SIZE, 1 / RATE)
    hz = np.geomspace(60, min(9000, RATE / 2.1), BANDS + 2)
    return np.array([np.clip(np.minimum((f - a) / (b - a), (c - f) / (c - b)), 0, None) for a, b, c in zip(hz[:-2], hz[1:-1], hz[2:])])


@functools.lru_cache(256)
def _gain(sound: str, kind: str) -> float:
    """How much this sound of the library is turned up, so that all sounds are as loud as balance.py says"""
    keys = (36, 42, 38, 42) if kind == "kit" else tuple((40 if kind == "bass" else 60) + x for x in (0, 4, 7, 12))
    notes = np.array([[i, i + 0.96, keys[i % 4], 100] for i in range(8)], np.float64)
    heard = library.play(sound, notes * [0.5, 0.5, 1, 1], 4.5, live=True)[: 4 * RATE]
    return float(10 ** ((balance.loudness(kind, notes, 4.0, 0.5) - balance.measure(heard, RATE)) / 20))


@dataclass
class Ends:
    """The first and the last moment of a button as sound: (the instruments, the drums) x samples"""
    first: np.ndarray
    last: np.ndarray                                              # goes on after the end: what rings out
    line: int                                                     # the sample of `last` where the button ends


def ends(notes: dict[str, np.ndarray], sounds: dict[str, str], kinds: dict[str, str], gains: dict[str, float], times: np.ndarray) -> Ends:
    """notes: {part: rows (start, end in beats, key, velocity)}; sounds: the sound of each part (library); kinds: its kind (balance.SOUNDS); gains:
    its volume in dB; times: when each beat starts, and the end (s)"""
    beat, end = float(times[1] - times[0]), float(times[-1])
    size, before = int((beat + MORE_S) * RATE), max(0.0, end - beat - MORE_S)
    first, last = np.zeros((2, size), np.float32), np.zeros((2, 2 * size), np.float32)
    for p, x in notes.items():
        if p not in sounds or not len(x):
            continue
        at = np.column_stack([np.interp(x[:, :2], np.arange(len(times)), times), x[:, 2:]])
        at = at[at[:, 0] < end - 1e-6]
        at[:, 1] = np.minimum(at[:, 1], end - 0.01)                # the keyboard stops the notes that are held
        row, loud = int(kinds[p] == "kit"), _gain(sounds[p], kinds[p]) * 10 ** (gains.get(p, 0.0) / 20)
        start, late = at[at[:, 0] < beat + MORE_S], at[at[:, 1] > before - RINGS_S]
        if len(start):
            y = library.play(sounds[p], start, size / RATE + 0.05, live=True)[:size]
            first[row, : len(y)] += y * loud
        if len(late):
            zero = min(max(0.0, before - RINGS_S), float(late[:, 0].min()))
            y = library.play(sounds[p], late - [zero, zero, 0, 0], before - zero + 2 * size / RATE + 0.05, live=True)
            y = y[int((before - zero) * RATE):][: 2 * size]
            last[row, : len(y)] += y * loud
    return Ends(first, last, int(round((end - before) * RATE)))


def _bands(x: np.ndarray, at: int) -> np.ndarray:
    part = np.pad(x[max(0, at): max(0, at) + SIZE], (0, SIZE))[:SIZE]
    return 10 * np.log10(_ear() @ np.abs(np.fft.rfft(part * np.hanning(SIZE))) ** 2 + 1e-3)


def _notes(x: np.ndarray) -> np.ndarray:
    """How much of each of the 12 notes sounds here"""
    size = 16384
    if len(x) < 2 * SIZE:
        return np.zeros(12)
    f = np.fft.rfftfreq(size, 1 / RATE)
    on = (f > 60) & (f < 2000)
    much = np.abs(np.fft.rfft(x * np.hanning(len(x)), size))[on] ** 2
    out = np.sqrt(np.bincount(np.round(12 * np.log2(f[on] / 440) + 69).astype(int) % 12, much, 12))
    return out / max(1e-9, float(np.linalg.norm(out)))


def _db(x: np.ndarray) -> float:
    return float(10 * np.log10(np.mean(x ** 2) + 1e-7)) if len(x) else -70.0


def notice(a: Ends, b: Ends, beat_s: float) -> dict[str, float]:
    """What the ear notices when button b comes after button a: see LIMITS"""
    x, line = a.last.copy(), a.line
    n = min(x.shape[1] - line, b.first.shape[1])
    x[:, line: line + n] += b.first[:, :n]
    band, beat, ms = x[0], int(beat_s * RATE), RATE / 1000
    before, after = _bands(band, int(line - 20 * ms) - SIZE), _bands(band, int(line + 30 * ms))
    low = max(before.max(), after.max()) - FLOOR_DB
    every, from_ = x.sum(0), lambda t: max(0, line + int(t))
    moments = [_db(every[from_(t * ms): from_((t + 20) * ms)]) for t in range(-120, 120, 10)]
    return {"gone": float(np.clip(np.maximum(before, low) - np.maximum(after, low), 0, None).mean()),
            "hole": _db(every[from_(-beat): from_(beat)]) - min(moments),
            "step": abs(_db(band[line: from_(0.9 * beat)]) - _db(band[from_(-beat): line])),
            "other": 1 - float(_notes(band[from_(-beat / 2): from_(-10 * ms)]) @ _notes(band[from_(30 * ms): from_(beat / 2)]))}


def bad(a: Ends, b: Ends, beat_s: float) -> float:
    """How much worse than a usual bar line of a song this join sounds: 0 for as good, 1 for far over a limit"""
    return float(sum(max(0.0, x / LIMITS[k] - FROM) for k, x in notice(a, b, beat_s).items()))
