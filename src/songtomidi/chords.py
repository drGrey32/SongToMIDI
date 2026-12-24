"""The chord of each beat, from the notes of the song (not the vocals), for the Yamaha sections and the chord sheet.

Each beat gets the time that each of the 12 notes sounds in it. Each chord type is a template (which notes it has); the
best path through the song pays for each change of the chord, more in the middle of a bar than at a bar line."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

# name on the sheet, notes above the root, cost of a rarer chord, number of the type in Yamaha's XF format
TYPES = [
    ("", (0, 4, 7), 0.0, 0), ("m", (0, 3, 7), 0.0, 8), ("7", (0, 4, 7, 10), 0.035, 19),
    ("maj7", (0, 4, 7, 11), 0.045, 2), ("m7", (0, 3, 7, 10), 0.035, 10), ("sus4", (0, 5, 7), 0.05, 32),
    ("6", (0, 4, 7, 9), 0.07, 1), ("dim", (0, 3, 6), 0.06, 17), ("aug", (0, 4, 8), 0.08, 7),
    ("m7b5", (0, 3, 6, 10), 0.07, 11), ("5", (0, 7), 0.05, 31),
]
SHARP = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
FLAT = ["C", "Db", "D", "Eb", "E", "F", "Gb", "G", "Ab", "A", "Bb", "B"]
CHANGE = (0.10, 0.22, 0.45)    # the cost of a new chord on a bar line, in the middle of a bar, on another beat
QUIET = 0.05                   # a beat with less sound than this part of a normal beat keeps the chord before it


@dataclass(frozen=True)
class Chord:
    root: int                  # 0 = C
    kind: int                  # number in TYPES
    bass: int = -1             # the note in the bass when it is not the root

    def name(self, flats: bool = False, shift: int = 0) -> str:
        names = FLAT if flats else SHARP
        text = names[(self.root + shift) % 12] + TYPES[self.kind][0]
        return text + ("/" + names[(self.bass + shift) % 12] if self.bass >= 0 else "")


def pitch_time(parts, beats: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(beats - 1, 12) how long each note sounds in each beat, for all parts together and for the bass alone."""
    n = len(beats) - 1
    all_, low = np.zeros((n, 12)), np.zeros((n, 12))
    for p in parts:
        if p.is_drum or p.stem == "vocals" or not len(p.notes):
            continue
        notes = np.asarray(p.notes, np.float64)
        on, off, pitch = notes[:, 0], np.maximum(notes[:, 1], notes[:, 0] + 0.05), notes[:, 2].astype(int)
        loud = np.clip(notes[:, 3] / 100, 0.1, 1.2) if notes.shape[1] > 3 else np.ones(len(notes))
        first = np.clip(np.searchsorted(beats, on + 0.04, "right") - 1, 0, n - 1)
        last = np.clip(np.searchsorted(beats, off - 0.04, "left") - 1, 0, n - 1)
        for a, b, x, y, pc, w in zip(first, last, on, off, pitch % 12, loud):
            for k in range(a, min(max(a, b), a + 16) + 1):
                length = beats[k + 1] - beats[k]
                part = (min(y, beats[k + 1]) - max(x, beats[k])) / length
                if part <= 0:
                    continue
                (low if p.stem == "bass" else all_)[k, pc] += w * min(1.0, part) ** 0.5
    if not low.any():                                      # no bass track: the lowest notes of the others
        low = all_ * 0.3
    return all_, low


def find(parts, beats: np.ndarray, numbers: np.ndarray, meter: int) -> list[Chord | None]:
    """The chord of each beat (None: nothing sounds yet)."""
    n = len(beats) - 1
    if n < 1:
        return []
    upper, low = pitch_time(parts, np.asarray(beats, np.float64))
    # the third of a chord often sounds a moment later or in another beat of the same half bar: look a little around
    mix = np.minimum(upper, 2.5)
    mix = mix + 0.35 * (np.vstack([mix[1:], mix[-1:]]) + np.vstack([mix[:1], mix[:-1]]))
    amount = (mix.sum(1) + low.sum(1))
    loud = float(np.median(amount[amount > 0])) if np.any(amount > 0) else 0.0
    if loud <= 0:
        return [None] * n
    chroma = mix + 0.8 * low
    chroma = chroma / np.maximum(np.linalg.norm(chroma, axis=1, keepdims=True), 1e-9)
    bass = low / np.maximum(low.max(1, keepdims=True), 1e-9)
    names, fit = [], []
    for kind, (_, tones, cost, _) in enumerate(TYPES):
        for root in range(12):
            t = np.full(12, -0.22)
            t[[(root + x) % 12 for x in tones]] = 1.0
            t[root] = 1.15
            t = t / np.linalg.norm(t)
            fit.append(chroma @ t - cost + 0.18 * bass[:, root])
            names.append((root, kind))
    fit = np.stack(fit, 1)
    fit[amount < QUIET * loud] = 0.0
    k = fit.shape[1]
    total, came = fit[0].copy(), np.zeros((n, k), np.int32)
    half = meter // 2 if meter % 2 == 0 else -1
    for i in range(1, n):
        cost = CHANGE[0] if numbers[i] == 0 else CHANGE[1] if numbers[i] == half else CHANGE[2]
        j = int(np.argmax(total))
        jump = total[j] - cost
        came[i] = np.where(total >= jump, np.arange(k), j)
        total = np.maximum(total, jump) + fit[i]
    path = [int(np.argmax(total))]
    for i in range(n - 1, 0, -1):
        path.append(int(came[i, path[-1]]))
    path = path[::-1]
    out: list[Chord | None] = []
    a = 0
    while a < n:
        b = a
        while b < n and path[b] == path[a]:
            b += 1
        root, kind = names[path[a]]
        # another note of the chord in the bass for most of the time: C/E
        under = low[a:b].sum(0)
        pc = int(np.argmax(under))
        tones = {(root + x) % 12 for x in TYPES[kind][1]}
        slash = pc if pc != root and pc in tones and under[pc] > 0.6 * max(under.sum(), 1e-9) else -1
        out += [Chord(root, kind, slash)] * (b - a)
        a = b
    first = int(np.argmax(amount >= QUIET * loud))
    return [None] * first + out[first:]


def xf_event(c: Chord, shift: int = 0, flats: bool = False) -> list[int]:
    """The chord as Yamaha's XF "Chord Name" event: the bytes after FF 7F 07 (XF Format Specifications 2.01, page 19)."""
    def note(pc: int) -> int:
        name = (FLAT if flats else SHARP)[(pc + shift) % 12]
        step = "CDEFGAB".index(name[0]) + 1
        return ({"b": 2, "#": 4}.get(name[1:], 3) << 4) | step

    root, kind = note(c.root), TYPES[c.kind][3]
    return [0x43, 0x7B, 0x01, root, kind, note(c.bass) if c.bass >= 0 else 0x7F, kind if c.bass >= 0 else 0x7F]
