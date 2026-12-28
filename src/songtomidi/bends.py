"""Where a guitar player bends a string, slides on it or shakes it, the pitch leaves its key. The note writer knows only keys: it writes such
a tone as one or two plain notes. The pitch meter (singer.py) hears the path of the pitch 62 times a second, and `curve` gives it to the MIDI
file as pitch bends.

The meter can also follow another note that sounds at the same time. So the recording must confirm each bend: its overtones are at least two times
as strong at the bent pitch as at the key.

The bends come in addition to the notes: no note goes away, moves or gets another key, because each rule that joined two notes into one bent
note also took hammer-ons and strokes away (EXPERTS, Bends). A hammer-on, a pull-off and a slide to another fret stay two notes, and the bend
leads from one to the other. A pitch bend moves all notes of its track, so only a note that sounds alone gets one. The style has them too
(yamaha.py), the score sheet has none.
"""
from __future__ import annotations

import numpy as np

from . import singer
from .audio import read_mono

RANGE = 2.0                    # semitones: a bend goes up or down by this much at most, the usual range of all MIDI instruments
MOVES = 0.4                    # semitones: a smaller change is no bend
LATE = 3                       # moments: so long the meter still hears the note before
EDGE = 0.1                     # s: a note can sound together with others at its start and at its end ...
SHARE = 0.25                   # ... and in this part of the rest
SURE = 0.6                     # the meter hears the string near the key in this part of the note
JUMP = 0.6                     # semitones between two moments: at the end of a note, this is the next note already
LOUDER = 6.0                   # dB: the bent pitch is this much louder in the recording than the key, ...
BENT = 0.35                    # ... in the moments in which the string is this far from the key (semitones)
WINDOW_S, HARMONICS = 0.093, np.arange(1, 9)
FULL = 8191                    # the number for RANGE in a MIDI file


class Ear:
    """What is in the track of a guitar."""

    def __init__(self, path: str):
        self.voice = singer.hear(path)
        self.sound, self.rate = read_mono(path)

    def louder(self, times: np.ndarray, key: np.ndarray, pitch: np.ndarray) -> float:
        """How much louder (dB) a pitch is than a key at these times, in the mean."""
        n = int(WINDOW_S * self.rate)
        shape, turn = np.hanning(n), -2j * np.pi * np.arange(n) / self.rate
        out = []
        for t, both in zip(times, np.column_stack([pitch, key])):
            start = int(t * self.rate) - n // 2
            x = self.sound[max(0, start): max(0, start + n)]
            x = np.pad(x, (max(0, -start), 0))
            x = np.pad(x, (0, n - len(x))) * shape
            hz = 440 * 2 ** ((both - 69) / 12)[:, None] * HARMONICS
            tone = np.abs(np.exp(hz[..., None] * turn) @ x) * (hz < self.rate / 2)
            out.append(20 * np.log10((tone[0].sum() + 1e-6) / (tone[1].sum() + 1e-6)))
        return float(np.mean(out))


def _tuning(notes: np.ndarray, voice: singer.Voice) -> float:
    """How many semitones the guitar is higher than A = 440 Hz."""
    off = [voice.pitch[a:b][voice.sings[a:b]] - pitch for a, b, pitch in
           zip((notes[:, 0] / voice.step).astype(int) + LATE, (notes[:, 1] / voice.step).astype(int), notes[:, 2])]
    off = np.concatenate(off) if off else np.zeros(0)
    off = off[np.abs(off) < 0.5]
    return float(np.median(off)) if len(off) > 20 else 0.0


def _path(note: np.ndarray, ear: Ear, tuning: float) -> tuple[int, np.ndarray] | None:
    """(the first moment, how far the string is from the key of the note in each moment, in semitones), or None: it stays on its key"""
    voice = ear.voice
    first, end = int(np.ceil(note[0] / voice.step)), min(len(voice.pitch), int(note[1] / voice.step))
    if end - first < LATE + 3:
        return None
    away = voice.pitch[first:end] - note[2] - tuning
    good = voice.sings[first:end] & (np.abs(away) <= RANGE + 0.3)
    good[:LATE] = False
    if good[LATE:].mean() < SURE:
        return None
    at = np.arange(len(away))
    away = np.interp(at, at[good], away[good])
    away = np.median(np.lib.stride_tricks.sliding_window_view(np.pad(away, 1, mode="edge"), 3), 1)
    for i in (len(away) - 2, len(away) - 1):
        if abs(away[i] - away[i - 1]) > JUMP:
            away[i:] = away[i - 1]
            break
    bent = np.flatnonzero(np.abs(away) > BENT)
    if len(bent) < 2 or (np.ptp(away) < MOVES and abs(np.median(away)) < MOVES):
        return None
    key = np.full(len(bent), note[2] + tuning)
    if ear.louder((first + bent + 0.5) * voice.step, key, key + away[bent]) < LOUDER:
        return None
    return first, np.clip(away, -RANGE, RANGE)


def alone(notes: np.ndarray, k: int, edge: float) -> bool:
    """Note k sounds with no other note, or only at its start and its end (edge). notes: rows (start, end, ...)"""
    a, b = notes[k, :2]
    both = np.clip(np.minimum(notes[:, 1], b - edge) - np.maximum(notes[:, 0], a + edge), 0, None)
    return both.sum() - both[k] <= SHARE * (b - a)


def curve(heard: np.ndarray, written: np.ndarray, ear: Ear) -> list[tuple[float, int]]:
    """The pitch bends of one part of a guitar: [(time in s, -8191 to 8191)]. heard: its notes (onset s, offset s, pitch, velocity) at the times
    of the recording; written: the same notes in the MIDI file, where they are on the beat."""
    written = written[np.argsort(written[:, 0], kind="stable")]
    voice = ear.voice
    tuning, out = _tuning(heard, voice), []
    for k, note in enumerate(written):
        same = heard[heard[:, 2] == note[2]]
        if not alone(written, k, EDGE) or not len(same):
            continue
        source = same[np.argmin(np.abs(same[:, 0] - note[0]))]
        path = _path(source, ear, tuning)
        if path is None:
            continue
        until = written[k + 1, 0] if k + 1 < len(written) else np.inf
        times = (path[0] + np.arange(len(path[1]))) * voice.step + note[0] - source[0]
        times[0] = min(times[0], note[0])                          # the first value is there before the note starts
        out += [(float(t), int(round(v / RANGE * FULL))) for t, v in zip(times, path[1]) if t < until]
        out.append((float(max(min(note[1] + voice.step, until), times[0] + voice.step)), 0))
    return _fewer(out)


def _fewer(events: list[tuple[float, int]]) -> list[tuple[float, int]]:
    """Without the ones that change nothing that a person can hear (3 cents)."""
    out, now = [], 0
    for t, value in events:
        if value != now and (value == 0 or abs(value - now) >= 0.03 / RANGE * FULL):
            out.append((max(t, out[-1][0]) if out else t, value))
            now = value
    return out
