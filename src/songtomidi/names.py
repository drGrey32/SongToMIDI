"""The names of the tracks: what each instrument is and what it does, as on the mixer of a studio: "Picked acoustic guitar", "Electric rhythm guitar",
"Backing vocals", "Low strings". So two guitars never have the same name with a number (owner, 2026-12-26).

The kind of sound comes from the recording (Part.near, sounds.py), and what the instrument does from its notes."""
from __future__ import annotations

from collections import Counter

import numpy as np

from .library import ACOUSTIC
from .merge import CHORD_NOTES, Part, _together, stem_title

GUITARS = range(24, 32)
STRUMMED = 0.65            # a guitar with this part of its notes in chords of CHORD_NOTES or more is strummed (measured: 0.93; picked: 0.59) ...
LINE = 0.75                # ... and one with this part of its notes alone, one after the other, plays a line ...
RINGS = 0.35               # ... if so few of them still sound in the next one: the strings of a picked chord do
APART = 5                  # semitones: two instruments with the same name are the high and the low one
DISTORTED = ("crunch", "overdrive", "blueslead", "distortion", "heavy", "distortionwah")
OTHER_GUITARS = {"ukulele": "ukulele", "mandolin": "mandolin", "steel12": "12-string guitar", "pedalsteel": "pedal steel guitar"}
VOICES = {"lead": "Lead vocals", "backing": "Backing vocals"}
ORDER = ("Second", "Third", "Fourth", "Fifth", "Sixth")


def plays(notes: np.ndarray) -> str:
    """What an instrument does: "chords", "picked" (the notes of a chord one after the other) or "line" (a tune or a riff)."""
    x = np.asarray(notes, np.float64).reshape(-1, 4)
    groups = _together(x)
    if not groups:
        return "line"
    if sum(len(g) for g in groups if len(g) >= CHORD_NOTES) >= STRUMMED * len(x):
        return "chords"
    first = np.array([g[0] for g in groups])
    step = np.maximum(np.diff(x[first, 0]), 0.05)
    rings = float(np.mean(np.clip(x[first[:-1], 1] - x[first[1:], 0], 0, None) > 0.5 * step)) if len(first) > 1 else 0.0
    return "line" if np.mean([len(g) == 1 for g in groups]) >= LINE and rings <= RINGS else "picked"


def _guitar(p: Part) -> str:
    kind = p.near[0] if p.near else ""
    does = {"melody": "line"}.get(p.group) or plays(p.notes)
    if kind in OTHER_GUITARS:
        return {"chords": "Strummed ", "picked": "Picked ", "line": ""}[does] + OTHER_GUITARS[kind]
    if kind in ACOUSTIC if kind else p.program < 26:
        return {"chords": "Strummed acoustic guitar", "picked": "Picked acoustic guitar", "line": "Acoustic lead guitar"}[does]
    sound = "Distorted" if kind in DISTORTED or p.program in (29, 30) else "Electric"
    return sound + {"chords": " rhythm guitar", "picked": " guitar", "line": " lead guitar"}[does]


def _name(stem: str, p: Part, alone: bool) -> str:
    if p.is_drum:
        return "Drums"
    if stem == "vocals":
        return VOICES.get(p.group, "Vocals")
    if p.program in GUITARS:
        return _guitar(p) + (f" · {p.group}" if p.group in ("left", "right") else "")
    if (stem == "bass" and alone) or p.name.lower() == stem:
        return stem_title(stem) + (f" {p.group}" if p.group else "")
    return p.name[:1].upper() + p.name[1:] + (f" {p.group}" if p.group else "")


def give(planned) -> None:
    """Names the tracks that stay (MergeLine.name), each one differently."""
    kept = [(stem, p, line) for stem, p, line in planned if line.kept]
    basses = sum(stem == "bass" for stem, _, _ in kept)
    names = [_name(stem, p, basses == 1) for stem, p, _ in kept]
    middle = [float(np.median(np.asarray(p.notes, np.float64).reshape(-1, 4)[:, 2])) if len(p.notes) else 60.0 for _, p, _ in kept]
    for name in [n for n, k in Counter(names).items() if k > 1]:
        same = [i for i, n in enumerate(names) if n == name]
        lower = name[:1].lower() + name[1:]
        # first what they do, then how high they are, then a word for the number: the one with the most notes keeps its name
        does = [plays(kept[i][1].notes) for i in same]
        if name.split()[-1] != "guitar" and not kept[same[0]][1].is_drum and len(set(does)) == len(same):
            for i, d in zip(same, does):
                names[i] = f"{name} " + {"chords": "chords", "picked": "patterns", "line": "melody"}[d]
        elif len(same) == 2 and abs(middle[same[0]] - middle[same[1]]) >= APART:
            for i in same:
                names[i] = ("High " if middle[i] == max(middle[k] for k in same) else "Low ") + lower
        else:
            for word, i in zip(ORDER, sorted(same, key=lambda i: -len(kept[i][1].notes))[1:]):
                names[i] = f"{word} {lower}"
    new = {id(line): name for (_, _, line), name in zip(kept, names)}
    old = now = ""
    for _, _, line in planned:                                   # the notes that were left out of a track come after it, with its name
        if id(line) in new:
            old, line.name = line.name, new[id(line)]
            now = line.name
        elif old and line.name == old:
            line.name = now
