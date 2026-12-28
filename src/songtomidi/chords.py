"""The chord of each beat, from the notes of the song (not the vocals) and from the recording, for the Yamaha sections and the chord sheet.

1. `activity`: how surely each of the 12 notes sounds in each beat, in the harmony and in the bass.
2. `fit`: how well each chord explains them. A note that is not in the chord speaks against it; the bass speaks for its root.
3. `hear` listens to the recording with a network that knows chords (chordnet), and `agree` says how well each chord fits what it heard. The
   notes and the network make different errors: both together are better than each of them (EXPERTS).
4. `share`: bars that come again share what was heard, so that one wrong note in one verse does not change its chord.
5. The best path through the song pays for each change of the chord, more in the middle of a bar than on a bar line."""
from __future__ import annotations

from dataclasses import dataclass
from itertools import pairwise

import numpy as np

# name on the sheet, notes above the root, how usual the chord is, number of the type in Yamaha's XF format.
# New types go to the end: a song in the history has the numbers of this list.
TYPES = [
    ("", (0, 4, 7), 1.9, 0), ("m", (0, 3, 7), 0.6, 8), ("7", (0, 4, 7, 10), -0.3, 19),
    ("maj7", (0, 4, 7, 11), 0.1, 2), ("m7", (0, 3, 7, 10), 0.1, 10), ("sus4", (0, 5, 7), -1.1, 32),
    ("6", (0, 4, 7, 9), -1.4, 1), ("dim", (0, 3, 6), -2.2, 17), ("aug", (0, 4, 8), -1.6, 7),
    ("m7b5", (0, 3, 6, 10), -2.1, 11), ("5", (0, 7), None, 31), ("7sus4", (0, 5, 7, 10), -1.9, 20),
    ("sus2", (0, 2, 7), -2.0, 33), ("m6", (0, 3, 7, 9), -1.5, 9), ("dim7", (0, 3, 6, 9), -2.5, 18),
]
# The answer of the network (chordnet) for each moment, how likely: no chord, then for each kind of three notes the 12 roots (C first); the
# bass (none, then C first); the seventh
TRIADS = ("maj", "min", "sus4", "sus2", "dim", "aug")
SEVENTHS = ("", "maj7", "7", "dim7")
SPLIT = (1 + 12 * len(TRIADS), 1 + 12, len(SEVENTHS))
HEARD_FPS = 22050 / 512
# How it says each of TYPES. It does not know a 6: that is less usual
HEARD_AS = {"": ("maj", ""), "m": ("min", ""), "7": ("maj", "7"), "maj7": ("maj", "maj7"), "m7": ("min", "7"), "sus4": ("sus4", ""), "6": ("maj", ""),
            "dim": ("dim", ""), "aug": ("aug", ""), "m7b5": ("dim", "7"), "7sus4": ("sus4", "7"), "sus2": ("sus2", ""), "m6": ("min", ""),
            "dim7": ("dim", "dim7")}
NOT_SAID = {"6": 1.0, "m6": 1.0}
MAJ, MIN, BARE = 0, 1, 10      # BARE: a chord with no third (None: the path does not look for it); the key then gives the third
NO_THIRD = 0.1                 # both thirds together sound less than this in a beat, also in the bars that are the same: the chord has none
NOTES = ("C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B")     # the names of the roots in C major; other keys: yamaha.spelling
# What a note says for a chord, from the root up: a note of the chord counts CHORD_NOTE, any other one this
UPPER = (2.2, -1.6, -0.3, -1.6, -1.6, -1.0, -1.6, -1.6, -1.6, -1.0, -0.6, -1.6)
CHORD_NOTE = 1.6
LOWER = (2.8, -0.7, -0.7, -0.7, -0.7, -0.7, -0.7, 0.3, -0.7, -0.7, -0.7, -0.7)      # the bass
BASS_THIRD = 0.3
LEAST = -9.0                   # one beat says no more than this against a chord
CHANGE = (0.7, 1.5, 3.0)       # the cost of a new chord on a bar line, in the middle of a bar, on another beat
QUIET = 0.1                    # a beat with less sound than this part of a normal beat keeps the chord before it
PHRASE = 4                     # bars that must be alike together
SAME_AS = 0.5                  # how much a bar that comes again counts
NO_CHORD = 0.5                 # the network is this sure that a beat has no chord
BASS_PART = 0.6                # C/E: this part of the bass notes is an E ...
BASS_SURE = 0.5                # ... or the network is this sure of it
OWN = 0.6                      # ... and the bar itself must be this much as alike as its phrase: a new chord in a phrase stays


def minor(kind: int) -> bool:
    """A chord with a minor third: the keyboard plays the version for minor chords (stylefile)."""
    return 4 not in TYPES[kind][1] and 3 in TYPES[kind][1]


@dataclass(frozen=True)
class Chord:
    root: int                  # 0 = C
    kind: int                  # number in TYPES
    bass: int = -1             # the note in the bass when it is not the root

    def name(self, names=NOTES, shift: int = 0) -> str:
        """names: the 12 notes as roots in the key (yamaha.spelling)."""
        root = names[(self.root + shift) % 12]
        return root + TYPES[self.kind][0] + ("/" + _above(root, (self.bass - self.root) % 12, names) if self.bass >= 0 else "")


PITCH = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
STEPS = (0, 1, 1, 2, 2, 3, 4, 4, 4, 5, 6, 6)      # how many letters a note of a chord is over the root: a third is always 2 letters


def _above(root: str, semitones: int, names) -> str:
    """The name of the note this many semitones over the root: G sharp over E, not A flat."""
    letter = "CDEFGAB"[("CDEFGAB".index(root[0]) + STEPS[semitones]) % 7]
    pitch = (PITCH[root[0]] + root.count("#") - root.count("b") + semitones) % 12
    alter = (pitch - PITCH[letter] + 6) % 12 - 6
    return letter + ("#" * alter if alter > 0 else "b" * -alter) if abs(alter) < 2 else names[pitch]


def activity(parts, beats: np.ndarray) -> np.ndarray:
    """(beats - 1, 24): how surely each of the 12 notes sounds in each beat, 0 to 1: in the harmony, then in the bass."""
    n = len(beats) - 1
    upper, low = np.zeros((n, 12)), np.zeros((n, 12))
    for p in parts:
        if p.is_drum or p.stem == "vocals" or not len(p.notes):
            continue
        notes, one = np.asarray(p.notes, np.float64), np.zeros((n, 12))
        loud = np.clip(notes[:, 3] / 90, 0.3, 1.2) if notes.shape[1] > 3 else np.ones(len(notes))
        first = np.clip(np.searchsorted(beats, notes[:, 0] + 0.04, "right") - 1, 0, n - 1)
        last = np.clip(np.searchsorted(beats, notes[:, 1] - 0.04) - 1, first, np.minimum(first + 16, n - 1))
        for (on, off, pitch), w, a, b in zip(notes[:, :3], loud, first, last):
            k = np.arange(a, b + 1)
            here = np.minimum(off, beats[k + 1]) - np.maximum(on, beats[k])
            one[k, int(pitch) % 12] += w * np.maximum(0.0, here) / (beats[k + 1] - beats[k])
        if p.stem == "bass":
            low += one
        else:
            upper += np.minimum(one, 1.0)                    # one track counts one time
    return np.hstack([1 - np.exp(-upper / 0.35), 1 - np.exp(-low / 0.5)])


def fit(heard: np.ndarray) -> tuple[np.ndarray, list[tuple[int, int]]]:
    """(how likely each chord is in each beat, as a logarithm; the chords as (root, kind))."""
    weights, usual, names = [], [], []
    for kind, (_, tones, often, _) in enumerate(TYPES):
        if often is None:
            continue
        upper, lower = np.array(UPPER), np.array(LOWER)
        upper[list(tones[1:])] = CHORD_NOTE
        lower[4] = BASS_THIRD if 4 in tones else lower[4]
        for root in range(12):
            weights.append(np.concatenate([np.roll(upper, root), np.roll(lower, root)]))
            usual.append(often)
            names.append((root, kind))
    score = heard @ np.array(weights).T + np.array(usual)
    score -= score.max(1, keepdims=True)
    return np.maximum(score - np.log(np.exp(score).sum(1, keepdims=True)), LEAST), names


def hear(path: str, device: str, on_piece) -> np.ndarray:
    """What the network hears in the recording: (frames, sum of SPLIT), HEARD_FPS frames for each second."""
    from . import chordnet
    from .audio import read_mono
    from .hardware import on_device

    x, rate = read_mono(path)
    spec = chordnet.spectrogram(x, rate)
    return on_device(lambda d: chordnet.listen(spec, d, on_piece), device, "the chords")


def _in_beats(answer: np.ndarray, beats: np.ndarray) -> np.ndarray:
    """(beats - 1, sum of SPLIT): the mean of what the network heard (`hear`) in each beat, as a logarithm."""
    total = np.vstack([np.zeros((1, answer.shape[1])), np.cumsum(np.log(np.maximum(answer, 1e-4), dtype=np.float64), 0)])
    at = np.clip(np.round(np.asarray(beats) * HEARD_FPS).astype(int), 0, len(answer))
    return (total[at[1:]] - total[at[:-1]]) / np.maximum(np.diff(at), 1)[:, None]


def agree(answer: np.ndarray, names: list[tuple[int, int]]) -> np.ndarray:
    """(beats - 1, chords): how well each chord fits what the network heard in each beat (`_in_beats`), as a logarithm."""
    out = np.zeros((len(answer), len(names)))
    for i, (root, kind) in enumerate(names):
        name = TYPES[kind][0]
        triad, seventh = HEARD_AS[name]
        out[:, i] = answer[:, 1 + 12 * TRIADS.index(triad) + root] + answer[:, sum(SPLIT[:2]) + SEVENTHS.index(seventh)] - NOT_SAID.get(name, 0.0)
    out[answer[:, 0] > np.log(NO_CHORD)] = 0.0                # drums alone, or a break: the chord before it goes on
    return np.maximum(out - out.max(1, keepdims=True), LEAST)


def share(score: np.ndarray, heard: np.ndarray, lines: np.ndarray, meter: int) -> np.ndarray:
    """score (some numbers for each beat): each bar gets the mean of itself and of the bars that sound like it, in a phrase of PHRASE
    bars that comes again, and counts more with each of them. lines: the beats where a bar starts."""
    lines = lines[lines + meter <= len(score)]
    n = len(lines)
    if n < 2 * PHRASE:
        return score
    x = np.stack([heard[i:i + meter].ravel() for i in lines])
    x -= x.mean(0)
    x /= np.maximum(np.linalg.norm(x, axis=1, keepdims=True), 1e-9)
    edge = PHRASE - 1
    alike = np.pad(x @ x.T, edge, constant_values=-9.0)
    at = lambda k: alike[edge + k: edge + k + n, edge + k: edge + k + n]       # the bars k later
    phrase = np.max([sum(at(j - first) for j in range(PHRASE)) / PHRASE for first in range(PHRASE)], 0)
    limit = np.clip(0.8 * np.median((phrase - 9 * np.eye(n)).max(1)), 0.35, 0.7)
    use = np.where((phrase > limit) & (at(0) > OWN * limit), SAME_AS, 0.0)
    np.fill_diagonal(use, 1.0)
    whole = use @ np.stack([score[i:i + meter].ravel() for i in lines]) / np.sqrt(use.sum(1, keepdims=True))
    out = score.copy()
    for i, row in zip(lines, whole):
        out[i:i + meter] = row.reshape(meter, -1)
    return out


def find(parts, beats: np.ndarray, numbers: np.ndarray, meter: int, answer: np.ndarray | None = None) -> list[Chord | None]:
    """The chord of each beat (None: nothing sounds yet). answer: what the network heard (`hear`); None: the notes alone say it."""
    n = len(beats) - 1
    if n < 1:
        return []
    heard = activity(parts, np.asarray(beats, np.float64))
    amount = heard.sum(1)
    if not amount.any():
        return [None] * n
    numbers = np.asarray(numbers)[:n]
    quiet = amount < QUIET * float(np.median(amount[amount > 0]))
    score, names = fit(heard)
    score[quiet] = 0.0
    if answer is not None:
        answer = _in_beats(answer, beats)
        score = score + agree(answer, names)
    lines = np.flatnonzero(numbers == 0)
    score, repeats = share(score, heard, lines, meter), share(heard, heard, lines, meter)
    half = meter // 2 if meter % 2 == 0 else -1
    total, came, own = score[0].copy(), np.zeros(score.shape, np.int32), np.arange(score.shape[1])
    for i in range(1, n):
        j = int(np.argmax(total))
        jump = total[j] - (CHANGE[0] if numbers[i] == 0 else CHANGE[1] if numbers[i] == half else CHANGE[2])
        came[i] = np.where(total >= jump, own, j)
        total = np.maximum(total, jump) + score[i]
    path = [int(np.argmax(total))]
    for i in range(n - 1, 0, -1):
        path.append(int(came[i, path[-1]]))
    path = np.array(path[::-1])
    out: list[Chord | None] = []
    for a, b in pairwise([0, *(np.flatnonzero(np.diff(path)) + 1), n]):
        root, kind = names[path[a]]
        if answer is None:
            under = heard[a:b, 12:].sum(0)
            in_bass, least = under / max(under.sum(), 1e-9), BASS_PART
        else:
            here = answer[a:b][answer[a:b].any(1)]            # the beats after the end of the recording say nothing
            in_bass, least = np.exp(here[:, SPLIT[0] + 1: sum(SPLIT[:2])].mean(0)) if len(here) else np.zeros(12), BASS_SURE
        pc = int(np.argmax(in_bass))                          # another note of the chord in the bass for most of the time: C/E
        slash = pc != root and pc in {(root + x) % 12 for x in TYPES[kind][1]} and in_bass[pc] > least
        if answer is None and kind in (MAJ, MIN) and repeats[a:b][:, [(root + x) % 12 + y for x in (3, 4) for y in (0, 12)]].sum(1).mean() < NO_THIRD:
            kind = BARE                                       # the network hears the third in the sound of the chord
        out += [Chord(root, kind, pc if slash else -1)] * int(b - a)
    first = int(np.argmax(~quiet))
    return _thirds([None] * first + out[first:], numbers)


def _thirds(chords: list[Chord | None], numbers: np.ndarray) -> list[Chord | None]:
    """A guitar that plays only the root and the fifth: the third comes from the key, so E is E minor in a song in G."""
    if not any(c and c.kind == BARE for c in chords):
        return chords
    lines = [0, *np.flatnonzero(numbers == 0).tolist(), len(chords)]
    lines = sorted(set(lines))
    key = np.repeat(keys(chords, lines), np.diff(lines))
    return [Chord(c.root, MIN if (c.root + 3 - k) % 12 in MAJOR and (c.root + 4 - k) % 12 not in MAJOR else MAJ, c.bass)
            if c and c.kind == BARE else c for c, k in zip(chords, key)]


MAJOR = (0, 2, 4, 5, 7, 9, 11)
NEW_KEY = 2.5                  # what another key costs: as much as 2.5 bars with no note of the key
TONIC = 0.25                   # how much the chord of the key itself says for it (C or Am: the scale of C)
LIFT = 2                       # a part this many semitones higher or lower at most is a key change of the whole band. A minor to A major is
                               # 3, and a part in the key of the fifth is 5: there, the first note of the key stays or says little


def scales(chords, lines) -> np.ndarray:
    """(bars, 12): how well the chords of each bar fit each major scale (its first note: 0 = C; A minor has the scale of C)."""
    scale = np.array([[(x - tonic) % 12 in MAJOR for x in range(12)] for tonic in range(12)], np.float64)
    rows = np.zeros((max(0, len(lines) - 1), 12))
    for row, (a, b) in zip(rows, pairwise(lines)):
        found = [c for c in chords[a:b] if c]
        for c in found:
            tones = TYPES[c.kind][1]
            row += scale[:, [(c.root + x) % 12 for x in tones]].mean(1) / len(found)
            if 3 not in tones:
                row[c.root] += TONIC / len(found)
            if 4 not in tones:
                row[(c.root + 3) % 12] += TONIC / len(found)
    return rows


def keys(chords, lines) -> np.ndarray:
    """The key of each bar as the first note of its major scale. [] when there are no chords. lines: the bar lines (beats)."""
    rows = scales(chords, lines)
    if not rows.any():
        return np.zeros(0, int)
    total, came = rows[0].copy(), []
    for row in rows[1:]:
        j = int(np.argmax(total))
        came.append(np.where(total >= total[j] - NEW_KEY, np.arange(12), j))
        total = np.maximum(total, total[j] - NEW_KEY) + row
    path = [int(np.argmax(total))]
    for step in reversed(came):
        path.append(int(step[path[-1]]))
    return np.array(path[::-1])


def song_key(chords, lines) -> tuple[np.ndarray | None, list[int]]:
    """(how well the chords fit each of the 12 major scales, in the bars that are in the key of the song (the key of most bars); how many
    semitones each bar is higher than this key: a last chorus that is one key higher). No chords: (None, zeros)."""
    bars = keys(chords, lines)
    if not len(bars):
        return None, [0] * max(0, len(lines) - 1)
    home = int(np.bincount(bars, minlength=12).argmax())
    away = [(int(x) - home + 5) % 12 - 5 for x in bars]
    return scales(chords, lines)[bars == home].mean(0), [x if abs(x) <= LIFT else 0 for x in away]


def xf_event(c: Chord, shift: int = 0, names=NOTES) -> list[int]:
    """The chord as Yamaha's XF "Chord Name" event: the bytes after FF 7F 07 (XF Format Specifications 2.01, page 19)."""
    def note(name: str) -> int:
        step = "CDEFGAB".index(name[0]) + 1
        return ({"b": 2, "#": 4}.get(name[1:], 3) << 4) | step

    root, kind = names[(c.root + shift) % 12], TYPES[c.kind][3]
    low = [note(_above(root, (c.bass - c.root) % 12, names)), kind] if c.bass >= 0 else [0x7F, 0x7F]
    return [0x43, 0x7B, 0x01, note(root), kind, *low]
