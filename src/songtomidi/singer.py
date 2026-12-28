"""The notes of a singer, who sings one note at a time.

The note writer hears each track as an instrument with many voices. In the Vocals track, it also writes the instruments that leaked in, the
overtones and the echo: 42 % of the time in its notes was the note of the singer (EXPERTS). So a second, very small network measures the pitch of the
voice 62 times a second (swiftf0), and `sing` puts both together:

1. Each moment belongs to one note: of the notes that sound then, the one that has the pitch of the singer for the most time.
2. A note ends where the singer leaves its pitch: earlier or later than the note writer says.
3. Where the singer holds a pitch and the note writer has no note, there is one more.

The note writer still says when most notes start: from the pitch alone, each glide from note to note would be some short notes.

A bass plays one note at a time too: `in_octave` puts its notes into the octave of the recording.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from itertools import pairwise

import numpy as np

from .audio import read_mono

SURE = 0.5                     # somebody sings: the network is this sure ...
SOFT = 30.0                    # ... and it is not this much softer (dB) than the loud moments
NEAR = 0.8                     # semitones: a voice is this far from the middle of its note at most (vibrato, glides)
AGREES = 0.3                   # a note of the note writer stays when the voice has its pitch in this part of the time
SHORTEST = 0.1                 # s: a note keeps this much of its length, also when the voice leaves its pitch at once
HELD = 0.18                    # s: a pitch that the singer holds this long is a note
WOBBLE = 5                     # moments: the middle of so many pitches says which note it is


OCTAVE_FROM, OCTAVE_TO = 0.02, 0.4       # s: this part of a note of the bass says its octave ...
OCTAVE_SURE = 0.3              # ... when the network hears a tone in this part of it


@dataclass
class Voice:
    """What the network heard in a track, for each moment."""
    pitch: np.ndarray          # as a MIDI note number, not rounded
    sings: np.ndarray          # True: somebody sings
    step: float                # s: one moment


def hear(path: str, deep: bool = False) -> Voice:
    """deep: a bass. The network hears nothing under 47 Hz (F sharp 1), so it gets the sound two times as fast, one octave higher."""
    import soxr

    from . import swiftf0

    x, rate = read_mono(path)
    speed = 2 if deep else 1
    if rate * speed != swiftf0.RATE:
        x = soxr.resample(x, rate * speed, swiftf0.RATE)
    hz, sure = swiftf0.listen(x)
    blocks = np.square(np.asarray(x[: len(hz) * swiftf0.HOP], np.float64)).reshape(len(hz), swiftf0.HOP).mean(1)
    loud = 10 * np.log10(blocks + 1e-12)
    loudest = np.percentile(loud, 95) if len(loud) else 0.0
    return Voice(69 + 12 * np.log2(np.maximum(hz / speed, 1.0) / 440), (sure >= SURE) & (loud >= loudest - SOFT), swiftf0.STEP_S * speed)


def in_octave(notes: np.ndarray, voice: Voice) -> np.ndarray:
    """The pitch of each note of a bass (onset s, offset s, pitch, velocity): one octave higher or lower when the recording has the tone there."""
    keys = notes[:, 2].copy()
    for i, (on, off, key, _) in enumerate(notes):
        a = int((on + OCTAVE_FROM) / voice.step)
        b = max(a + 1, int(min(off, on + OCTAVE_TO) / voice.step))
        heard = voice.pitch[a:b][voice.sings[a:b]]
        if len(heard) >= OCTAVE_SURE * (b - a):
            away = float(np.median(heard)) - key
            keys[i] += 12 * np.sign(away) * (abs(abs(away) - 12) < 1)
    return keys


def _runs(flag: np.ndarray) -> np.ndarray:
    """(first, end) of each run of True."""
    return np.flatnonzero(np.diff(np.concatenate([[0], np.asarray(flag, np.int8), [0]]))).reshape(-1, 2)


def _tuning(notes: np.ndarray, spans: list[tuple[int, int]], voice: Voice) -> float:
    """How many semitones the song is higher than A = 440 Hz: the note writer has written it in its own tuning."""
    off = [voice.pitch[a:b][voice.sings[a:b]] - pitch for (a, b), pitch in zip(spans, notes[:, 2])]
    off = np.concatenate(off) if off else np.zeros(0)
    off = off[np.abs(off) < 0.6]
    return float(np.median(off)) if len(off) > 20 else 0.0


def sing(notes: np.ndarray, voice: Voice) -> np.ndarray:
    """The notes of one singer. notes: (onset s, offset s, pitch, velocity), what the note writer has for the track"""
    notes = np.asarray(notes, np.float64).reshape(-1, 4)
    notes = notes[np.argsort(notes[:, 0], kind="stable")]
    n, step = len(voice.pitch), voice.step
    first = np.clip(np.round(notes[:, 0] / step).astype(int), 0, n)
    spans = [(a, min(n, max(a + 1, b))) for a, b in zip(first, np.round(notes[:, 1] / step).astype(int))]
    pitch = voice.pitch - _tuning(notes, spans, voice)
    fits = [(np.abs(pitch[a:b] - key) < NEAR) & voice.sings[a:b] for (a, b), key in zip(spans, notes[:, 2])]
    agrees = np.array([f.sum() / max(1, voice.sings[a:b].sum()) for f, (a, b) in zip(fits, spans)])
    owner = np.full(n, -1)
    good = np.flatnonzero(agrees >= AGREES)
    for i in sorted(good, key=lambda i: -agrees[i] * min(1.0, notes[i, 1] - notes[i, 0])):
        a, b = spans[i]
        owner[a:b][owner[a:b] < 0] = i
    out = []
    for i in good:
        a, b = max(_runs(owner == i).tolist(), key=lambda r: r[1] - r[0], default=(0, 0))
        here = np.flatnonzero(fits[i][a - spans[i][0]: b - spans[i][0]])
        if len(here):
            end = a + int(here[-1]) + 1                            # as long as the voice has this pitch
            while end < n and owner[end] < 0 and voice.sings[end] and abs(pitch[end] - notes[i, 2]) < NEAR:
                owner[end], end = i, end + 1
            out.append([max(notes[i, 0], a * step), max(end * step, min(notes[i, 1], notes[i, 0] + SHORTEST)), notes[i, 2], notes[i, 3]])
    return _held(np.array(out, np.float64).reshape(-1, 4), replace(voice, pitch=pitch), float(np.median(notes[:, 3])) if len(notes) else 80.0)


def _held(notes: np.ndarray, voice: Voice, velocity: float) -> np.ndarray:
    """notes, and a note where the singer holds a pitch that has none. A hole just after a note of this pitch: that note goes on."""
    free, step = voice.sings.copy(), voice.step
    for on, off, *_ in notes:
        free[int(on / step): int(np.ceil(off / step))] = False
    more = []
    for a, b in _runs(free):
        wide = np.pad(voice.pitch[a:b], WOBBLE // 2, mode="edge")
        key = np.round(np.median(np.lib.stride_tricks.sliding_window_view(wide, WOBBLE), 1))
        for x, y in pairwise([0, *(np.flatnonzero(np.diff(key)) + 1), b - a]):
            if (y - x) * step >= HELD:
                same = np.flatnonzero((notes[:, 2] == key[x]) & (np.abs(notes[:, 1] - (a + x) * step) < 0.05))
                if len(same):
                    notes[same[0], 1] = (a + y) * step
                else:
                    more.append([(a + x) * step, (a + y) * step, key[x], velocity])
    notes = np.concatenate([notes, np.array(more, np.float64).reshape(-1, 4)])
    notes = notes[np.argsort(notes[:, 0], kind="stable")]
    notes[:-1, 1] = np.maximum(np.minimum(notes[:-1, 1], notes[1:, 0]), notes[:-1, 0] + 0.03)
    return notes
