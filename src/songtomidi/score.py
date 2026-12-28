"""The score sheet: the same notes as the MIDI file, written as printed music.

The MIDI file keeps the recording's own timing. A score needs bars and beats, so this module:

1. finds the beats from the note onsets of all tracks (drums count most): tempo by autocorrelation, then the beat
   times by dynamic programming, so a song that speeds up or slows down still lines up (Ellis 2007);
2. finds the metre (4/4, 3/4, 6/8 or 12/8) and the first downbeat from where the bass drum, the bass and long notes
   fall, and the key from the pitch classes (Krumhansl-Kessler profiles);
3. snaps every onset and end to the grid of its beat: sixteenth notes, or eighth-note triplets where they fit better;
4. writes each bar by the rules of engraving (Gould, "Behind Bars"): a note or rest never hides the beat or the middle
   of a 4/4 bar, long notes are tied over the bar line, a full bar of rest is one whole rest, accidentals hold to the
   end of the bar in the same octave only, a note tied over a bar line does not repeat its accidental;
5. spells every pitch from the key (Bb, not A#, in F major; G#, not Ab, as the leading note of A minor).

The result is a plain dict for the window (`build`) and a MusicXML file for notation programs such as MuseScore,
Dorico, Finale and Sibelius (`to_musicxml`).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from itertools import pairwise
from xml.sax.saxutils import escape

import numpy as np

TPQ = 12                      # ticks per quarter note: sixteenths (3) and eighth-note triplets (4) are whole numbers
FPS = 100                     # frames per second of the onset curve

# ---- names, order and clefs of the parts --------------------------------------------------------------------------

ORDER = {"vocals": 0, "guitar": 1, "piano": 2, "other": 3, "song": 3, "bass": 4, "drums": 5}
ABBR = {"vocals": "Voc.", "guitar": "Gtr.", "piano": "Pno.", "other": "Oth.", "bass": "Bass", "drums": "Dr."}

# General MIDI drum sounds on a five-line percussion staff (Weinberg, "Guide to Standardized Drumset Notation").
# pitch -> (staff position, note head, voice: 1 = hands, stems up; 2 = feet, stems down, open hi-hat)
DRUMS: dict[int, tuple[str, str, int, bool]] = {
    35: ("f/4", "normal", 2, False), 36: ("f/4", "normal", 2, False),          # bass drum
    44: ("d/4", "x", 2, False),                                                  # hi-hat with the foot
    37: ("c/5", "x", 1, False), 38: ("c/5", "normal", 1, False), 39: ("c/5", "x", 1, False),
    40: ("c/5", "normal", 1, False),                                             # side stick, snare, clap
    41: ("g/4", "normal", 1, False), 43: ("a/4", "normal", 1, False),           # floor toms
    45: ("d/5", "normal", 1, False), 47: ("d/5", "normal", 1, False),           # mid toms
    48: ("e/5", "normal", 1, False), 50: ("e/5", "normal", 1, False),           # high toms
    42: ("g/5", "x", 1, False), 46: ("g/5", "x", 1, True),                      # hi-hat closed, open
    49: ("a/5", "x", 1, False), 57: ("a/5", "x", 1, False), 52: ("a/5", "x", 1, False),
    55: ("a/5", "x", 1, False),                                                  # crash, china, splash
    51: ("f/5", "x", 1, False), 59: ("f/5", "x", 1, False), 53: ("f/5", "x", 1, False),   # ride, ride bell
}
DRUM_OTHER = ("b/5", "x", 1, False)          # cowbell, tambourine and the rest: above the staff
KICKS, SNARES = {35, 36}, {38, 40, 37, 39}

LETTERS = "CDEFGAB"
NATURAL = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
ACC = {-2: "bb", -1: "b", 0: "n", 1: "#", 2: "##"}
XML_ACCIDENTAL = {"bb": "flat-flat", "b": "flat", "n": "natural", "#": "sharp", "##": "double-sharp"}

# Krumhansl-Kessler key profiles
KK_MAJOR = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88])
KK_MINOR = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17])
MAJOR_FIFTHS = {0: 0, 7: 1, 2: 2, 9: 3, 4: 4, 11: 5, 6: 6, 1: -5, 8: -4, 3: -3, 10: -2, 5: -1}


@dataclass
class PartIn:
    name: str
    stem: str
    is_drum: bool
    notes: np.ndarray          # (N, >=3): onset s, offset s, pitch[, velocity]
    program: int = 0


@dataclass
class Meter:
    beats: int                 # beats in a bar
    compound: bool             # True: a beat is a dotted quarter (6/8, 12/8)

    @property
    def tpb(self) -> int:
        return 18 if self.compound else 12

    @property
    def bar(self) -> int:
        return self.beats * self.tpb

    @property
    def signature(self) -> tuple[int, int]:
        return (self.beats * 3, 8) if self.compound else (self.beats, 4)


@dataclass
class Ev:
    start: int                 # ticks from the start of the bar
    dur: int
    pitches: list = field(default_factory=list)   # sounding MIDI pitches; empty: a rest
    tie: bool = False          # tied to the next element
    cont: bool = False         # the end of a tie
    tup: int = -1              # beat number when the element is part of an eighth-note triplet group
    whole_bar: bool = False    # a full bar of rest


# ---- 1. beats ------------------------------------------------------------------------------------------------------

def _onset_curve(parts: list[PartIn], end: float) -> np.ndarray:
    n = int(end * FPS) + FPS
    env = np.zeros(n)
    for p in parts:
        notes = np.asarray(p.notes, np.float64).reshape(-1, max(3, np.asarray(p.notes).shape[-1] if len(p.notes) else 3))
        if not len(notes):
            continue
        frames = np.clip((notes[:, 0] * FPS).astype(int), 0, n - 1)
        vel = notes[:, 3] / 127 if notes.shape[1] > 3 else np.full(len(notes), 0.8)
        vel = np.clip(vel, 0.3, 1.0)
        if p.is_drum:
            pitch = notes[:, 2].astype(int)
            w = np.where(np.isin(pitch, list(KICKS)), 2.0, np.where(np.isin(pitch, list(SNARES)), 1.6, 0.8))
        else:
            w = np.full(len(notes), 1.3 if p.stem == "bass" else 1.0)
        part = np.bincount(frames, weights=w * vel, minlength=n)[:n]
        env += np.minimum(part, 2.0 * w.max())          # a big chord counts like two notes, not ten
    k = np.exp(-0.5 * (np.arange(-6, 7) / 2.0) ** 2)
    return np.convolve(env, k / k.sum(), mode="same")


def _period(env: np.ndarray) -> float:
    """-> the beat period in frames (50–200 BPM, most likely near 120)."""
    x = env - env.mean()
    if not np.any(x):
        return FPS * 0.5
    spec = np.fft.rfft(x, 2 * len(x))
    ac = np.fft.irfft(spec * np.conj(spec))[: len(x)]
    ac = ac / (ac[0] or 1)
    lo, hi = int(FPS * 60 / 200), min(len(ac) // 2 - 1, int(FPS * 60 / 50))
    if hi <= lo + 2:
        return FPS * 0.5
    lags = np.arange(lo, hi)
    bpm = 60 * FPS / lags
    prior = np.exp(-0.5 * (np.log2(bpm / 120) / 0.9) ** 2)
    support = ac[lags] + 0.5 * ac[np.minimum(2 * lags, len(ac) - 1)]
    score = support * prior
    i = int(np.argmax(score))
    lag = float(lags[i])
    if 0 < i < len(score) - 1:                     # parabolic interpolation between frames
        a, b, c = score[i - 1], score[i], score[i + 1]
        den = a - 2 * b + c
        if den < 0:
            lag += 0.5 * (a - c) / den
    return lag


def _track(env: np.ndarray, period: float, tightness: float = 100.0) -> np.ndarray:
    """Beat frames by dynamic programming: strong onsets, spaced close to one period."""
    std = env.std()
    if std <= 0:
        return np.arange(0, len(env), period)
    w = np.exp(-0.5 * (np.arange(-int(period), int(period) + 1) * 32.0 / period) ** 2)
    local = np.convolve(env / std, w, mode="same")
    n = len(local)
    lo, hi = int(round(period / 2)), int(round(2 * period))
    offs = np.arange(lo, hi + 1)
    penalty = -tightness * np.log(offs / period) ** 2
    cum = local.copy()
    back = np.full(n, -1)
    for i in range(lo, n):
        prev = i - offs
        ok = prev >= 0
        cand = cum[prev[ok]] + penalty[ok]
        j = int(np.argmax(cand))
        if cand[j] > 0:
            cum[i] = local[i] + cand[j]
            back[i] = prev[ok][j]
    # the last beat: the best of the cumulative peaks in the last period
    tail = max(0, n - int(period * 1.5))
    last = tail + int(np.argmax(cum[tail:]))
    beats = []
    while last >= 0:
        beats.append(last)
        last = back[last]
    beats = np.array(beats[::-1], np.float64)
    # drop weak beats at the ends (silence), the curve there has no onsets to follow
    thresh = 0.1 * np.median(local[beats.astype(int)]) if len(beats) else 0
    strong = np.where(local[beats.astype(int)] > thresh)[0]
    if len(strong) >= 2:
        beats = beats[strong[0]: strong[-1] + 1]
    return beats


def _half_time(parts: list[PartIn], beats: np.ndarray) -> np.ndarray:
    """Bass drum and snare play on quarter notes. When the beats found are eighth notes (every bass drum and snare
    hit falls on every second beat), keep every second beat."""
    if len(beats) < 8 or 60 / float(np.median(np.diff(beats))) <= 100:
        return beats
    hits = [np.asarray(p.notes, np.float64) for p in parts if p.is_drum and len(p.notes)]
    if not hits:
        return beats
    notes = np.concatenate(hits)
    notes = notes[np.isin(notes[:, 2].astype(int), list(KICKS | SNARES))]
    if len(notes) < 16:
        return beats
    u = _positions(notes[:, 0], beats)
    j = np.round(u).astype(int)
    j = j[np.abs(u - j) < 0.2]
    if len(j) < 16:
        return beats
    odd = float(np.mean(j % 2 == 1))
    if odd <= 0.15:
        return beats[0::2]
    if odd >= 0.85:
        return beats[1::2]
    return beats


def find_beats(parts: list[PartIn]) -> np.ndarray:
    """-> beat times in seconds that cover every note, from before the first onset to after the last end."""
    ends = [float(np.max(np.asarray(p.notes)[:, 1])) for p in parts if len(p.notes)]
    starts = [float(np.min(np.asarray(p.notes)[:, 0])) for p in parts if len(p.notes)]
    if not ends:
        return np.arange(0, 4.5, 0.5)
    end, first = max(ends), min(starts)
    onsets = sum(len(p.notes) for p in parts)
    env = _onset_curve(parts, end)
    if onsets < 8:
        period = FPS * 0.5
        beats = np.arange(first * FPS, end * FPS + period, period)
    else:
        period = _period(env)
        beats = _track(env, period)
        if len(beats) < 2:
            beats = np.arange(first * FPS, end * FPS + period, period)
    beats = _half_time(parts, beats / FPS)
    # past both ends, the beats go on at the tempo of the last beats found (4 of them: one step can be 10 ms off)
    step0 = float(np.median(np.diff(beats[:5]))) if len(beats) > 1 else period / FPS
    step1 = float(np.median(np.diff(beats[-5:]))) if len(beats) > 1 else period / FPS
    pre = []
    t = beats[0] - step0
    while t > first - step0:
        pre.append(t)
        t -= step0
    post = []
    t = beats[-1] + step1
    while t < end + step1:
        post.append(t)
        t += step1
    return np.concatenate([np.array(pre[::-1]), beats, np.array(post)])


# ---- 2. metre, downbeat and key ----------------------------------------------------------------------------------

def _positions(times: np.ndarray, beats: np.ndarray) -> np.ndarray:
    """seconds -> beats (0 = the first beat), straight lines past both ends."""
    idx = np.arange(len(beats), dtype=np.float64)
    u = np.interp(times, beats, idx)
    if len(beats) > 1:
        a, b = beats[1] - beats[0], beats[-1] - beats[-2]
        u = np.where(times < beats[0], (times - beats[0]) / a, u)
        u = np.where(times > beats[-1], len(beats) - 1 + (times - beats[-1]) / b, u)
    return u


def _compound(fr: np.ndarray) -> bool:
    """True when the notes between the beats divide a beat into three. fr: the place of each note in its beat, 0 to 1."""
    trip = np.sum((np.abs(fr - 1 / 3) < 0.06) | (np.abs(fr - 2 / 3) < 0.06))
    straight = np.sum((np.abs(fr - 0.25) < 0.06) | (np.abs(fr - 0.5) < 0.06) | (np.abs(fr - 0.75) < 0.06))
    return bool(trip >= 16 and trip > 1.5 * straight)


def heard_metre(parts: list[PartIn], grid) -> tuple[Meter, int]:
    """-> (metre, the beat number of a downbeat) from the bar lines that were heard in the recording (beats.Grid). A song
    with a short bar in it has bar lines at more than one place in the count: most of the bars decide."""
    m = int(grid.meter)
    u = [_positions(np.asarray(p.notes, np.float64)[:, 0], grid.times) for p in parts if len(p.notes)]
    u = np.concatenate(u) if u else np.zeros(0)
    slow = float(np.median(np.diff(grid.times))) > SWING_S          # triplets in fast beats are a swing: 4/4, not 12/8 at 1.5 times the tempo
    compound = bool(grid.eighths) or (m == 4 and slow and _compound(u - np.floor(u)))
    return Meter(m, compound), int(np.argmax(np.bincount(np.flatnonzero(grid.numbers == 0) % m, minlength=m)))


def find_metre(parts: list[PartIn], beats: np.ndarray) -> tuple[Meter, int]:
    """-> (metre, the beat number of a downbeat)."""
    us, fr = [], []
    strength = np.zeros(len(beats) + 2)
    for p in parts:
        notes = np.asarray(p.notes, np.float64)
        if not len(notes):
            continue
        u = _positions(notes[:, 0], beats)
        us.append(u)
        if p.is_drum:
            pitch = notes[:, 2].astype(int)
            w = np.where(np.isin(pitch, list(KICKS)), 3.0, np.where(np.isin(pitch, list(SNARES)), -1.5, 0.0))
        else:
            length = _positions(notes[:, 1], beats) - u
            w = np.where(length >= 1.5, 1.5, 0.5) * (1.5 if p.stem == "bass" else 1.0)
        j = np.round(u).astype(int)
        near = (np.abs(u - j) < 0.15) & (j >= 0) & (j < len(strength))
        np.add.at(strength, j[near], w[near])
    if us:
        u = np.concatenate(us)
        fr = u - np.floor(u)
    compound = _compound(np.asarray(fr))
    strength = strength[: len(beats)]

    first = int(np.floor(min(float(np.min(x)) for x in us) + 1 / 6)) if us else 0
    last = int(np.floor(max(float(np.max(x)) for x in us) + 1 / 6)) if us else len(strength) - 1
    lo, hi = max(0, first), min(len(strength) - 1, max(first, last))

    def best(m: int) -> tuple[float, int]:
        scores = []
        idx = np.arange(lo, hi + 1)                  # only the beats where notes are: no empty beats at the ends
        for phase in range(m):
            sel = idx % m == phase
            on, off = strength[idx[sel]], strength[idx[~sel]]
            scores.append((on.mean() if len(on) else 0) - (off.mean() if len(off) else 0))
        top = max(scores)
        spread = top - min(scores)
        # near-equal phases (bass drum on beats 1 and 3): most songs start on a downbeat
        near = [i for i, s in enumerate(scores) if s >= top - 0.1 * spread]
        i = min(near, key=lambda ph: (first - ph) % m)      # the downbeat at or just before the first note
        return float(scores[i]), i

    s4, p4 = best(4)
    if compound:
        period = float(np.median(np.diff(beats))) if len(beats) > 1 else 0.5
        if 60 / period < 80:
            return Meter(4, True), p4
        return Meter(2, True), best(2)[1]
    s3, p3 = best(3)
    if s3 > 0 and s3 > 1.25 * max(s4, 0.0) + 0.05:
        return Meter(3, False), p3
    return Meter(4, False), p4


CHORDS_SAY = 5.0                # how much the chords count next to the notes in the choice of the key


def find_key(parts: list[PartIn], scales: np.ndarray | None = None) -> tuple[int, str]:
    """-> (key signature in fifths, -7..7, "major" or "minor"). scales: how well the chords of the song fit each of the 12 major scales
    (chords.song_key). The notes alone take the key of the fifth for one song in five."""
    hist = np.zeros(12)
    for p in parts:
        if p.is_drum or not len(p.notes):
            continue
        notes = np.asarray(p.notes, np.float64)
        w = np.clip(notes[:, 1] - notes[:, 0], 0.05, 2.0) * (1.5 if p.stem == "bass" else 1.0)
        np.add.at(hist, notes[:, 2].astype(int) % 12, w)
    if hist.sum() <= 0:
        return 0, "major"
    best = (-9.0, 0, "major")
    for tonic in range(12):
        for mode, prof in (("major", KK_MAJOR), ("minor", KK_MINOR)):
            r = float(np.corrcoef(hist, np.roll(prof, tonic))[0, 1])
            if scales is not None:
                r += CHORDS_SAY * float(scales[tonic if mode == "major" else (tonic + 3) % 12])
            if r > best[0]:
                best = (r, tonic, mode)
    _, tonic, mode = best
    fifths = MAJOR_FIFTHS[tonic if mode == "major" else (tonic + 3) % 12]
    return fifths, mode


def key_name(fifths: int, mode: str) -> str:
    q = fifths if mode == "major" else fifths + 3
    letter, alter = _from_fifths(q)
    return f"{letter}{'' if alter == 0 else ('♯' if alter > 0 else '♭') * abs(alter)} {mode}"


def _from_fifths(q: int) -> tuple[str, int]:
    return "FCGDAEB"[(q + 1) % 7], (q + 1) // 7


def spell(midi: int, fifths: int, mode: str) -> tuple[str, int, int]:
    """-> (letter, alter, octave) of a MIDI pitch in the key."""
    pc = midi % 12
    q0 = (pc * 7) % 12                       # line-of-fifths position, 0..11 (C = 0, G = 1, F# = 6, B# = 12)
    centre = fifths + 2
    best = None
    for q in (q0 - 12, q0, q0 + 12):
        d = abs(q - centre)
        sharp_side = q > centre
        rank = (d, 0 if sharp_side == (mode == "minor") else 1)
        if best is None or rank < best[0]:
            best = (rank, q)
    letter, alter = _from_fifths(best[1])
    octave = (midi - alter - NATURAL[letter]) // 12 - 1
    return letter, alter, octave


def _key_alters(fifths: int) -> dict[str, int]:
    alt = dict.fromkeys(LETTERS, 0)
    for i in range(abs(fifths)):
        alt["FCGDAEB"[i] if fifths > 0 else "BEADGCF"[i]] = 1 if fifths > 0 else -1
    return alt


# ---- 3. snapping to the grid -------------------------------------------------------------------------------------

def _triplet_beats(u: np.ndarray) -> set[int]:
    """Beats (absolute numbers) whose onsets sit better on eighth-note triplets than on sixteenths."""
    out = set()
    if not len(u):
        return out
    beat = np.floor(u + 1 / 6).astype(int)
    e4 = np.abs(u * 4 - np.round(u * 4)) / 4
    e3 = np.abs(u * 3 - np.round(u * 3)) / 3
    off = (np.round(u * 3).astype(int) % 3) != 0
    for b in np.unique(beat):
        sel = beat == b
        if off[sel].any() and e3[sel].sum() < 0.45 * e4[sel].sum():
            out.add(int(b))
    return out


def _snap(u: np.ndarray, meter: Meter, trip: set[int]) -> np.ndarray:
    """beat positions -> ticks on the grid of their beat."""
    if meter.compound:
        return (np.round(u * 6) * 3).astype(int)
    s = (np.round(u * 4) * 3).astype(int)
    if not trip:
        return s
    t = (np.round(u * 3) * 4).astype(int)
    trips = list(trip)
    ticks = np.where(np.isin(np.floor(u + 1 / 6), trips), t, s)
    # a note just before a beat can land in the beat before, which has the other grid: then it goes on that grid
    for other in (t, s, np.round(u).astype(int) * TPQ):
        off = ticks % np.where(np.isin(ticks // TPQ, trips), 4, 3) != 0
        ticks = np.where(off, other, ticks)
    return ticks


# ---- 4. writing bars ---------------------------------------------------------------------------------------------

NOTE_VALUES = {3: ("16", 0), 6: ("8", 0), 9: ("8", 1), 12: ("q", 0), 18: ("q", 1), 24: ("h", 0), 36: ("h", 1),
               48: ("w", 0), 72: ("w", 1)}
TRIPLET_VALUES = {4: ("8", 0), 8: ("q", 0)}


class BarWriter:
    def __init__(self, meter: Meter, trip: set[int]):
        self.m, self.trip = meter, trip

    def _is_trip(self, bar: int, t: int) -> bool:
        return (not self.m.compound) and (bar * self.m.beats + t // self.m.tpb) in self.trip

    def _on_grid(self, bar: int, t: int) -> bool:
        o = t % self.m.tpb
        return o % 4 == 0 if self._is_trip(bar, t) else o % 3 == 0

    def _level(self, bar: int, t: int) -> int:
        m = self.m
        if t % m.tpb == 0:
            return 1 if (m.beats == 4 and t == 2 * m.tpb) else 2
        o = t % m.tpb
        if m.compound:
            return 3 if o % 6 == 0 else 4
        if self._is_trip(bar, t):
            return 3
        return 3 if o == 6 else 4

    def _legal(self, bar: int, a: int, b: int, rest: bool) -> bool:
        m, d, tpb = self.m, b - a, self.m.tpb
        oa = a % tpb
        if a // tpb == (b - 1) // tpb:                       # inside one beat
            if self._is_trip(bar, a):
                if d == 12:
                    return oa == 0
                return d in TRIPLET_VALUES and oa % 4 == 0
            if m.compound:
                if rest:
                    return (d == 3) or (d == 6 and oa % 6 == 0) or (d in (12, 18) and oa == 0)
                return d in (3, 6, 9, 18) or (d == 12 and oa in (0, 6))
            if rest:
                return d == 3 or (d == 6 and oa % 6 == 0) or (d == 12 and oa == 0)
            return d in (3, 6, 9, 12)
        if not rest and not m.compound:                      # dotted quarter on a beat, quarter off the beat
            half = 2 * tpb if m.beats == 4 else m.bar
            crosses_half = a < half < b
            beats_straight = not self._is_trip(bar, a) and not self._is_trip(bar, b - 1)
            if d == 18 and oa == 0 and not crosses_half and beats_straight:
                return True
            if d == 12 and oa == 6 and not crosses_half and beats_straight:
                return True
        if oa != 0 or b % tpb != 0:
            return False
        k = d // tpb
        if rest:
            return d == m.bar or (m.beats == 4 and k == 2 and a in (0, 2 * tpb))
        if m.compound:
            return (k == 2 and (a == 0 or (m.beats == 4 and a == 2 * tpb))) or (k == 4 and m.beats == 4 and a == 0)
        if k == 2:
            return a in ((0, 12, 24) if m.beats == 4 else (0, 12))
        if k == 3:
            return a == 0
        if k == 4:
            return m.beats == 4 and a == 0
        return False

    def split(self, bar: int, a: int, b: int, rest: bool) -> list[tuple[int, int]]:
        if self._legal(bar, a, b, rest):
            return [(a, b)]
        at = min((t for t in range(a + 1, b) if self._on_grid(bar, t)), key=lambda t: self._level(bar, t), default=None)
        return self.split(bar, a, at, rest) + self.split(bar, at, b, rest) if at else [(a, b)]

    def voice(self, chords: list[tuple[int, int, list[int]]], nbars: int, drop_empty: bool = False) -> list:
        """chords: sorted (start tick, end tick, pitches), not overlapping -> one list of Ev per bar."""
        L = self.m.bar
        timeline, cur = [], 0
        for s, e, p in chords:
            s, e = max(s, cur), min(e, nbars * L)
            if e <= s:
                continue
            if s > cur:
                timeline.append((cur, s, []))
            timeline.append((s, e, p))
            cur = e
        if cur < nbars * L:
            timeline.append((cur, nbars * L, []))
        bars: list[list[Ev]] = [[] for _ in range(nbars)]
        for s, e, p in timeline:
            pieces = []
            a = s
            while a < e:
                bar = a // L
                b = min(e, (bar + 1) * L)
                ra, rb = a - bar * L, b - bar * L
                if not p and ra == 0 and rb == L:
                    pieces.append((bar, Ev(0, L, [], whole_bar=True)))
                else:
                    for x, y in self.split(bar, ra, rb, not p):
                        pieces.append((bar, Ev(x, y - x, list(p))))
                a = b
            if p:
                for i, (_, ev) in enumerate(pieces):
                    ev.tie = i < len(pieces) - 1
                    ev.cont = i > 0
            for bar, ev in pieces:
                if self._is_trip(bar, ev.start) and ev.dur in TRIPLET_VALUES:
                    ev.tup = bar * self.m.beats + ev.start // self.m.tpb
                bars[bar].append(ev)
        if drop_empty:
            bars = [None if len(b) == 1 and b[0].whole_bar else b for b in bars]
        return bars


# ---- 5. parts and staves -----------------------------------------------------------------------------------------

def _clefs(p: PartIn) -> list[tuple[str, int]]:
    """-> [(clef, octave shift of the written notes)] one per staff: (treble, -1) is the treble clef with an 8 below."""
    if p.is_drum:
        return [("percussion", 0)]
    if p.stem == "piano" or (p.stem == "song" and p.program < 8):
        return [("treble", 0), ("bass", 0)]
    if p.stem == "guitar" or 24 <= p.program < 32:
        return [("treble", -1)]
    if p.stem == "bass" or 32 <= p.program < 40:
        return [("bass", -1)]
    med = float(np.median(np.asarray(p.notes)[:, 2])) if len(p.notes) else 64
    if p.stem == "vocals":
        return [("treble", 0)] if med >= 60 else [("treble", -1)] if med >= 45 else [("bass", 0)]
    return [("treble", 0)] if med >= 57 else [("bass", 0)]


def _chords(starts: np.ndarray, ends: np.ndarray, pitches: np.ndarray, trip: set[int]) -> list:
    """Notes with the same start tick become one chord. A chord lasts to its typical end, but not past the next
    chord (one voice per staff). A gap of a sixteenth before the next chord, after a note at least twice as long, is
    closed: it is the player lifting the finger, not a rest."""
    if not len(starts):
        return []
    order = np.lexsort((pitches, starts))
    starts, ends, pitches = starts[order], ends[order], pitches[order]
    groups = []
    i = 0
    while i < len(starts):
        j = i
        while j < len(starts) and starts[j] == starts[i]:
            j += 1
        ps = sorted({int(x) for x in pitches[i:j]})
        groups.append([int(starts[i]), int(np.sort(ends[i:j])[(j - i - 1) // 2]), ps])     # one of the ends: it is on the grid
        i = j
    for k, g in enumerate(groups):
        nxt = groups[k + 1][0] if k + 1 < len(groups) else None
        if g[1] <= g[0]:
            g[1] = g[0] + (4 if g[0] // TPQ in trip else 3)
        if nxt is not None:
            gap = nxt - g[1]
            if g[1] > nxt or (0 < gap <= 3 and 2 * gap <= g[1] - g[0]):
                g[1] = nxt
    return [tuple(g) for g in groups if g[1] > g[0]]


def _drum_chords(starts: np.ndarray, pitches: np.ndarray, meter: Meter) -> list:
    """Drum hits: one chord per start; a hit lasts to the next hit or the end of its beat, whichever is first."""
    if not len(starts):
        return []
    by_start: dict[int, set[int]] = {}
    for st, p in zip(starts.tolist(), pitches.tolist()):
        by_start.setdefault(int(st), set()).add(int(p))
    uniq = sorted(by_start)
    out = []
    for k, s in enumerate(uniq):
        ps = sorted(by_start[s])
        beat_end = (s // meter.tpb + 1) * meter.tpb
        e = min(uniq[k + 1] if k + 1 < len(uniq) else beat_end, beat_end)
        out.append((s, e, ps))
    return out


# ---- 6. the whole score ------------------------------------------------------------------------------------------

def build(parts: list[PartIn], title: str = "", artist: str = "", grid=None, scales: np.ndarray | None = None) -> dict:
    """-> the score as a dict for the window (and for to_musicxml). grid (beats.Grid): the beats and the bar lines heard
    in the recording; without it, both come from the notes. scales: see find_key."""
    parts = [p for p in parts if len(p.notes)]
    parts.sort(key=lambda p: ORDER.get(p.stem, 3))
    if grid is not None and parts:
        beats = np.asarray(grid.times, np.float64)
        meter, phase = heard_metre(parts, grid)
    else:
        beats = find_beats(parts)
        meter, phase = find_metre(parts, beats)
    fifths, mode = find_key(parts, scales)
    if len(beats) > 2:                                   # the average tempo: a straight line through the beats
        period = float(np.polyfit(np.arange(len(beats)), beats, 1)[0])
    else:
        period = float(np.diff(beats)[0]) if len(beats) > 1 else 0.5
    bpm = int(round(60 / max(period, 0.1)))

    # bar 1 starts on a downbeat at or before the first note
    first_u = min(float(_positions(np.asarray([np.min(np.asarray(p.notes)[:, 0])]), beats)[0]) for p in parts) if parts else 0
    b0 = phase - meter.beats * math.ceil((phase - math.floor(first_u + 1 / 6)) / meter.beats)

    snapped = []
    last = 0
    for p in parts:
        notes = np.asarray(p.notes, np.float64)
        u_on = _positions(notes[:, 0], beats) - b0
        u_off = _positions(np.maximum(notes[:, 1], notes[:, 0] + 0.02), beats) - b0
        trip = set() if meter.compound else _triplet_beats(u_on)
        on = _snap(u_on, meter, trip)
        off = _snap(u_off, meter, trip)
        on = np.maximum(on, 0)
        snapped.append((p, on, off, notes[:, 2].astype(int), trip))
        last = max(last, int(off.max()), int(on.max()) + 1)
    nbars = max(1, -(-last // meter.bar))

    out_parts = []
    for p, on, off, pitch, trip in snapped:
        writer = BarWriter(meter, trip)
        clefs = _clefs(p)
        staves = []
        if p.is_drum:
            voices = []
            for v in (1, 2):
                sel = np.array([DRUMS.get(int(x), DRUM_OTHER)[2] == v for x in pitch], bool)
                chords = _drum_chords(on[sel], pitch[sel], meter)
                voices.append(writer.voice(chords, nbars, drop_empty=True))
            # a bar with no hits at all: one whole rest
            for i in range(nbars):
                if voices[0][i] is None and voices[1][i] is None:
                    voices[0][i] = [Ev(0, meter.bar, [], whole_bar=True)]
            staves.append({"clef": "percussion", "octave": 0, "voices": voices})
        else:
            if len(clefs) == 2:
                split = [pitch >= 60, pitch < 60]
            else:
                split = [np.ones(len(pitch), bool)]
            for (clef, octave), sel in zip(clefs, split):
                chords = _chords(on[sel], off[sel], pitch[sel], trip)
                staves.append({"clef": clef, "octave": octave, "voices": [writer.voice(chords, nbars)]})
        out_parts.append({"name": p.name, "abbr": ABBR.get(p.stem) or (p.name[:3] + "."), "stem": p.stem,
                          "drums": p.is_drum, "program": int(p.program), "staves": staves})

    # leave out empty bars at the start and the end
    def empty(i: int) -> bool:
        for part in out_parts:
            for st in part["staves"]:
                for v in st["voices"]:
                    bar = v[i]
                    if bar is not None and not (len(bar) == 1 and bar[0].whole_bar):
                        return False
        return True

    first = 0
    while first < nbars - 1 and empty(first):
        first += 1
    end = nbars
    while end > first + 1 and empty(end - 1):
        end -= 1
    for part in out_parts:
        for st in part["staves"]:
            st["voices"] = [v[first:end] for v in st["voices"]]

    num, den = meter.signature
    return {"title": title, "artist": artist, "tempo": bpm, "beat": "q." if meter.compound else "q",
            "beat_times": [float(x) for x in beats], "smooth": grid is not None, "downbeat": int(b0),
            "lines": np.flatnonzero(grid.numbers == 0).tolist() if grid is not None else [],
            "time": [num, den], "beats": meter.beats, "compound": meter.compound,
            "key": {"fifths": fifths, "mode": mode, "name": key_name(fifths, mode)},
            "bars": end - first, "parts": out_parts}


# ---- 7. the beat grid in the MIDI file ---------------------------------------------------------------------------

SWING_S = 0.5          # seconds: beats shorter than this are never the four beats of 12/8
STEADY = 0.028         # seconds: beats this close to one straight line get one tempo for the whole file. A live band moves 0.03 to 0.1 s away from it
SMOOTH = 4             # beats on each side: the tempo map follows real tempo changes, not the jitter of the tracker
ENDING_BEATS = 16      # a steady song that slows down only in this many last beats keeps one tempo before them...
SLOWER = 1.03          # ... when those beats are at least 3 % longer than the song's beat


def beat_grid(score: dict):
    """-> (time of beat k, one tempo or None). The beats found, smoothed; past both ends, straight lines. Beats that are smooth
    already (beats.smooth did this) stay as they are.

    A steady song (most studio recordings) gets one straight line: one tempo. A steady song that slows down only in its
    last 16 beats gets one tempo, then the beats of its ending (faster last beats are a mistake of the tracker). A song that changes its speed (a live
    recording) gets the beats, smoothed over 9 beats: the 10 ms steps of the beat tracker are not tempo changes."""
    beats = np.asarray(score.get("beat_times") or [], np.float64)
    n = len(beats)
    k = np.arange(n, dtype=np.float64)
    slope, base = np.polyfit(k, beats, 1)
    if score.get("smooth") and float(np.max(np.abs(beats - (base + slope * k)))) > 1e-3:
        def found(j):
            if j < 0:
                return beats[0] + j * (beats[1] - beats[0])
            return beats[int(j)] if j < n else beats[-1] + (j - n + 1) * (beats[-1] - beats[-2])
        return found, None
    sm = np.array([beats[max(0, i - h): i + h + 1].mean() for i, h in ((i, min(SMOOTH, i, n - 1 - i)) for i in range(n))])
    if float(np.max(np.abs(sm - (base + slope * k)))) < STEADY:
        return (lambda j: base + slope * j), float(slope)
    sm = np.where(np.abs(sm - beats) > STEADY, beats, sm)          # a sudden change of the tempo, or a pause: these beats are where they were heard
    h = min(2 * SMOOTH, n - 1)
    head, tail = (sm[h] - sm[0]) / h, (sm[-1] - sm[-1 - h]) / h
    # A steady song that slows down in its last beats: one tempo, then the beats of the ending. When the last beats
    # are faster, they are the tracker's mistake (a weak note in a fade-out), not the band: one tempo.
    body = 0
    for cut in range(SMOOTH, min(ENDING_BEATS, n // 4) + 1):
        b_slope, b_base = np.polyfit(k[: n - cut], beats[: n - cut], 1)
        if float(np.max(np.abs(beats[: n - cut] - (b_base + b_slope * k[: n - cut])))) < STEADY:
            body = n - cut
            break
    if body and float(np.mean(np.diff(beats[body - 1:]))) < SLOWER * b_slope:
        return (lambda j: b_base + b_slope * j), float(b_slope)
    if body:        # the ending is short: its own beats (a 9-beat mean would bend a slow-down by up to 0.1 s)
        end = beats.copy()
        end[:body] = b_base + b_slope * k[:body]
        tail = (beats[-1] - beats[-3]) / 2

    def at(j):
        if j < 0:
            return (b_base + b_slope * j) if body else sm[0] + j * head
        if j >= n:
            return (end if body else sm)[-1] + (j - n + 1) * tail
        return end[int(j)] if body else sm[int(j)]
    return at, None


def apply_to_midi(pm, score: dict) -> float:
    """Writes the beats as the tempo, with the time signature and the key, into a pretty_midi.PrettyMIDI. -> the
    seconds that the notes moved (0 to one bar; at most 0.05 s to the front).

    Bar 1 starts at the start of the file, at the tempo of the song: a program that reads only the first tempo (BandLab,
    GarageBand) gets the correct BPM, and the bar lines of every music program fall where the song has them. So that the
    first bar line is at 0 s, all notes move later by less than one bar (silence before the song). The notes keep their
    times relative to each other, so the file sounds the same; the audio files saved with it move by the same time."""
    import pretty_midi

    beats = np.asarray(score.get("beat_times") or [], np.float64)
    notes = [nt for ins in pm.instruments for nt in ins.notes]
    if len(beats) < 3 or not notes:
        return 0.0
    at, steady = beat_grid(score)
    m = int(score["beats"])
    per_beat = pm.resolution * (1.5 if score["compound"] else 1.0)          # ticks in one beat
    first = min(nt.start for nt in notes)
    # the last bar line at or before the first note and at or before 0 s (0.05 s after it at most: a cut of silence)
    lines = score.get("lines") or []                                         # the first beat of each bar that was heard
    short = any(b - a != m for a, b in pairwise(lines))                      # 2/4 between bars of 4/4: the file counts from the first bar line on
    d = int(lines[0] if short else score["downbeat"])
    d += m * math.floor((min(first + 0.001, 0.05) - at(d)) / (m * max(steady or (at(d + 1) - at(d)), 1e-3)))
    while at(d + m) <= min(first + 0.001, 0.05):
        d += m
    while at(d) > min(first + 0.001, 0.05):
        d -= m
    shift = -float(at(d))
    for nt in notes:
        nt.start = max(0.0, nt.start + shift)
        nt.end = max(nt.start + 0.01, nt.end + shift)
    for ins in pm.instruments:                  # the expression curve of a fade-out and the bends move with the notes
        for event in (*ins.control_changes, *ins.pitch_bends):
            event.time = max(0.0, event.time + shift) if event.time > 0 else 0.0
    end = max(nt.end for nt in notes)
    if steady is not None:
        scales, last_time = [(0, steady / per_beat)], 0.0
    else:
        scales, k = [], d
        while True:
            scales.append((int(round((k - d) * per_beat)), (at(k + 1) - at(k)) / per_beat))
            if at(k + 1) + shift > end:
                break
            k += 1
        last_time = at(k) + shift
    last_tick, last_scale = scales[-1]
    # one tempo change only where the tempo changes (a steady song with a slower ending: one tempo, then the ending)
    pm._tick_scales = [sc for i, sc in enumerate(scales) if i == 0 or abs(sc[1] - scales[i - 1][1]) > 1e-9 * sc[1]]
    pm._update_tick_to_time(int(last_tick + max(0.0, end - last_time) / last_scale + 4 * per_beat) + 1)
    num, den = score["time"]
    pm.time_signature_changes = [pretty_midi.TimeSignature(num, den, 0.0)]
    now = m                                                     # a new time signature where the bars change, so that each bar line stays right
    for a, b in pairwise(lines) if short else ():
        if a >= d and b - a != now and at(a) + shift <= end:
            now = b - a
            pm.time_signature_changes.append(pretty_midi.TimeSignature(now * num // m, den, float(at(a)) + shift))
    fifths, mode = score["key"]["fifths"], score["key"]["mode"]
    tonic = (fifths * 7) % 12 if mode == "major" else ((fifths * 7) - 3) % 12
    pm.key_signature_changes = [pretty_midi.KeySignature(tonic + (12 if mode == "minor" else 0), 0.0)]
    return shift


CHANGES = 1.08         # a song changes its tempo when it is this much faster in its fast parts than in its slow ones


def tempo_range(pm) -> tuple[float, float]:
    """The slow and the fast tempo of the song in quarter notes a minute: the ones between which 80 % of its time is. The same number two times when
    the song keeps its tempo: no band is exact, and the file has each small change (apply_to_midi). A slow ending is no change of tempo."""
    scales = pm._tick_scales
    ends = [t for t, _ in scales[1:]] + [max(scales[-1][0] + 1, pm.time_to_tick(pm.get_end_time()))]
    bpm = np.array([60.0 / (scale * pm.resolution) for _, scale in scales])
    long = np.array([(b - a) * scale for (a, scale), b in zip(scales, ends)])
    order = np.argsort(bpm)
    at = (np.cumsum(long[order]) - long[order] / 2) / long.sum()
    low, middle, high = np.interp((0.1, 0.5, 0.9), at, bpm[order])
    return (float(low), float(high)) if high > CHANGES * low else (float(middle), float(middle))


# ---- 8. for the window -------------------------------------------------------------------------------------------

def _written(midi: int, octave: int) -> int:
    return midi - 12 * octave


def to_view(score: dict) -> dict:
    """-> a compact, JSON-ready copy for the window: VexFlow keys, durations, accidentals, ties and triplets."""
    fifths, mode = score["key"]["fifths"], score["key"]["mode"]
    tpb = 18 if score["compound"] else 12
    parts = []
    for part in score["parts"]:
        staves = []
        for st in part["staves"]:
            drums = st["clef"] == "percussion"
            voices = []
            for voice in st["voices"]:
                bars = []
                for bar in voice:
                    if bar is None:
                        bars.append(None)
                        continue
                    evs = []
                    for ev in bar:
                        code, dots = (TRIPLET_VALUES if ev.tup >= 0 else NOTE_VALUES).get(ev.dur, ("q", 0))
                        if ev.whole_bar:
                            code, dots = "w", 0
                        e = {"d": code, "s": ev.start}
                        if dots:
                            e["dots"] = dots
                        if ev.tup >= 0:
                            e["tup"] = ev.tup
                        if not ev.pitches:
                            e["r"] = 1
                            if ev.whole_bar:
                                e["bar"] = 1
                        elif drums:
                            keys, heads, opened = [], [], False
                            for pch in ev.pitches:
                                pos, head, _v, op = DRUMS.get(pch, DRUM_OTHER)
                                if pos not in keys:
                                    keys.append(pos)
                                    heads.append(head)
                                opened = opened or op
                            e["k"], e["h"] = keys, heads
                            if opened:
                                e["open"] = 1
                        else:
                            e["k"], e["p"] = [], list(ev.pitches)
                            for pch in ev.pitches:
                                letter, _alter, octv = spell(_written(pch, st["octave"]), fifths, mode)
                                e["k"].append(f"{letter.lower()}/{octv}")
                            if ev.tie:
                                e["t"] = 1
                            if ev.cont:
                                e["c"] = 1
                        evs.append(e)
                    bars.append(evs)
                voices.append(bars)
            if not drums:
                _mark_accidentals(voices, fifths, mode, st["octave"])
            staves.append({"clef": st["clef"], "octave": st["octave"], "voices": voices})
        parts.append({"name": part["name"], "abbr": part["abbr"], "stem": part["stem"], "staves": staves})
    return {"title": score["title"], "artist": score["artist"], "tempo": score["tempo"], "beat": score["beat"],
            "time": score["time"], "key": score["key"], "bars": score["bars"], "tpb": tpb, "parts": parts}


def _mark_accidentals(voices: list, fifths: int, mode: str, octave: int):
    """Adds "a" (one entry per key: "#", "b", "n", "##", "bb" or null) to every note. An accidental holds to the end
    of the bar for the same letter in the same octave; a note at the end of a tie shows none."""
    base = _key_alters(fifths)
    nbars = max((len(v) for v in voices), default=0)
    for i in range(nbars):
        state: dict[tuple[str, int], int] = {}
        events = []
        for v in voices:
            if i < len(v) and v[i]:
                events += v[i]
        events.sort(key=lambda e: e["s"])
        for e in events:
            if "p" not in e:
                continue
            marks = []
            for pch in e["p"]:
                letter, alter, octv = spell(_written(pch, octave), fifths, mode)
                now = state.get((letter, octv), base[letter])
                if e.get("c"):
                    marks.append(None)
                    continue
                marks.append(ACC[alter] if alter != now else None)
                state[(letter, octv)] = alter
            e["a"] = marks


# ---- 9. MusicXML -------------------------------------------------------------------------------------------------

XML_TYPE = {"16": "16th", "8": "eighth", "q": "quarter", "h": "half", "w": "whole"}
CLEF_XML = {"treble": ("G", 2), "bass": ("F", 4), "percussion": ("percussion", None)}


def to_musicxml(score: dict) -> str:
    """-> a MusicXML 4.0 partwise document of the score."""
    view = to_view(score)
    fifths, mode = score["key"]["fifths"], score["key"]["mode"]
    num, den = score["time"]
    divisions = TPQ
    out = ['<?xml version="1.0" encoding="UTF-8" standalone="no"?>',
           '<!DOCTYPE score-partwise PUBLIC "-//Recordare//DTD MusicXML 4.0 Partwise//EN" '
           '"http://www.musicxml.org/dtds/partwise.dtd">',
           '<score-partwise version="4.0">']
    if score["title"]:
        out.append(f"  <work><work-title>{escape(score['title'])}</work-title></work>")
    out.append("  <identification>")
    if score["artist"]:
        out.append(f'    <creator type="composer">{escape(score["artist"])}</creator>')
    out.append("    <encoding><software>SongToMIDI</software></encoding>")
    out.append("  </identification>")
    out.append("  <part-list>")
    for n, part in enumerate(score["parts"], 1):
        pid = f"P{n}"
        out.append(f'    <score-part id="{pid}"><part-name>{escape(part["name"])}</part-name>'
                   f'<part-abbreviation>{escape(part["abbr"])}</part-abbreviation>')
        if part["drums"]:
            for pch in sorted(_drum_pitches(part)):
                out.append(f'      <score-instrument id="{pid}-I{pch}"><instrument-name>Drum {pch}</instrument-name>'
                           f'</score-instrument>')
            for pch in sorted(_drum_pitches(part)):
                out.append(f'      <midi-instrument id="{pid}-I{pch}"><midi-channel>10</midi-channel>'
                           f'<midi-unpitched>{pch + 1}</midi-unpitched></midi-instrument>')
        else:
            out.append(f'      <score-instrument id="{pid}-I1"><instrument-name>{escape(part["name"])}'
                       f'</instrument-name></score-instrument>')
            out.append(f'      <midi-instrument id="{pid}-I1"><midi-channel>{n if n < 10 else n + 1}</midi-channel>'
                       f'<midi-program>{part["program"] + 1}</midi-program></midi-instrument>')
        out.append("    </score-part>")
    out.append("  </part-list>")

    bar_ticks = score["beats"] * (18 if score["compound"] else 12)
    tempo_q = score["tempo"] * (1.5 if score["compound"] else 1)
    for n, (part, vpart) in enumerate(zip(score["parts"], view["parts"]), 1):
        pid = f"P{n}"
        out.append(f'  <part id="{pid}">')
        staves = part["staves"]
        for b in range(score["bars"]):
            out.append(f'    <measure number="{b + 1}">')
            if b == 0:
                out.append("      <attributes>")
                out.append(f"        <divisions>{divisions}</divisions>")
                out.append(f"        <key><fifths>{fifths}</fifths><mode>{mode}</mode></key>")
                out.append(f"        <time><beats>{num}</beats><beat-type>{den}</beat-type></time>")
                if len(staves) > 1:
                    out.append(f"        <staves>{len(staves)}</staves>")
                for si, st in enumerate(staves, 1):
                    sign, line = CLEF_XML[st["clef"]]
                    num_attr = f' number="{si}"' if len(staves) > 1 else ""
                    xml = f"        <clef{num_attr}><sign>{sign}</sign>"
                    if line:
                        xml += f"<line>{line}</line>"
                    if st["octave"]:
                        xml += f"<clef-octave-change>{st['octave']}</clef-octave-change>"
                    out.append(xml + "</clef>")
                out.append("      </attributes>")
                if n == 1:
                    dot = "<beat-unit-dot/>" if score["compound"] else ""
                    out.append('      <direction placement="above"><direction-type><metronome>'
                               f'<beat-unit>quarter</beat-unit>{dot}<per-minute>{score["tempo"]}</per-minute>'
                               f'</metronome></direction-type><sound tempo="{tempo_q:g}"/></direction>')
            first_voice = True
            voice_no = 0
            for si, (st, vst) in enumerate(zip(staves, vpart["staves"]), 1):
                for vi, (voice, vvoice) in enumerate(zip(st["voices"], vst["voices"])):
                    voice_no += 1
                    bar, vbar = voice[b], vvoice[b]
                    if bar is None:
                        continue
                    if not first_voice:
                        out.append(f"      <backup><duration>{bar_ticks}</duration></backup>")
                    first_voice = False
                    out += _xml_bar(bar, vbar, part, si if len(staves) > 1 else 0, voice_no, pid, fifths, mode,
                                    bar_ticks, vi)
            if b == score["bars"] - 1:
                out.append('      <barline location="right"><bar-style>light-heavy</bar-style></barline>')
            out.append("    </measure>")
        out.append("  </part>")
    out.append("</score-partwise>")
    return "\n".join(out) + "\n"


def _drum_pitches(part: dict) -> set[int]:
    found = set()
    for st in part["staves"]:
        for v in st["voices"]:
            for bar in v:
                for ev in bar or []:
                    found.update(ev.pitches)
    return found or {38}


def _xml_bar(bar, vbar, part, staff, voice_no, pid, fifths, mode, bar_ticks, vi) -> list[str]:
    out = []
    groups: dict[int, list[int]] = {}
    for i, ev in enumerate(bar):
        if ev.tup >= 0:
            groups.setdefault(ev.tup, []).append(i)
    for i, (ev, ve) in enumerate(zip(bar, vbar)):
        code, dots = ve["d"], ve.get("dots", 0)
        tup_xml, tup_note = "", ""
        if ev.tup >= 0:
            tup_xml = "<time-modification><actual-notes>3</actual-notes><normal-notes>2</normal-notes></time-modification>"
            idx = groups[ev.tup]
            if i == idx[0] and len(idx) > 1:
                tup_note = '<tuplet type="start" bracket="yes"/>'
            elif i == idx[-1] and len(idx) > 1:
                tup_note = '<tuplet type="stop"/>'
        staff_xml = f"<staff>{staff}</staff>" if staff else ""
        dot_xml = "<dot/>" * dots
        if not ev.pitches:
            rest = '<rest measure="yes"/>' if ev.whole_bar else "<rest/>"
            dur = bar_ticks if ev.whole_bar else ev.dur
            typ = "" if ev.whole_bar else f"<type>{XML_TYPE[code]}</type>{dot_xml}"
            notations = f"<notations>{tup_note}</notations>" if tup_note else ""
            out.append(f"      <note>{rest}<duration>{dur}</duration><voice>{voice_no}</voice>{typ}{tup_xml}"
                       f"{staff_xml}{notations}</note>")
            continue
        stem = ""
        if part["drums"]:
            stem = "<stem>up</stem>" if vi == 0 else "<stem>down</stem>"
            entries = []
            for pch in ev.pitches:
                pos_key, head, _v, _o = DRUMS.get(pch, DRUM_OTHER)
                entries.append((pos_key, head, pch))
        else:
            entries = list(zip(ve["k"], ve.get("a") or [None] * len(ve["k"]), ev.pitches))
        for j, entry in enumerate(entries):
            chord = "<chord/>" if j else ""
            tie = ""
            tied = []
            if ev.cont:
                tie += '<tie type="stop"/>'
                tied.append('<tied type="stop"/>')
            if ev.tie:
                tie += '<tie type="start"/>'
                tied.append('<tied type="start"/>')
            notations_inner = "".join(tied) + (tup_note if j == 0 else "")
            notations = f"<notations>{notations_inner}</notations>" if notations_inner else ""
            if part["drums"]:
                pos_key, head, pch = entry
                letter, octv = pos_key.split("/")
                pitch_xml = (f"<unpitched><display-step>{letter.upper()}</display-step>"
                             f"<display-octave>{octv}</display-octave></unpitched>")
                inst = f'<instrument id="{pid}-I{pch}"/>'
                head_xml = "<notehead>x</notehead>" if head == "x" else ""
                acc_xml = ""
            else:
                _key, acc, pch = entry
                letter, alter, octv = spell(pch, fifths, mode)        # sounding pitch; the clef shows the octave
                alter_xml = f"<alter>{alter}</alter>" if alter else ""
                pitch_xml = f"<pitch><step>{letter}</step>{alter_xml}<octave>{octv}</octave></pitch>"
                inst, head_xml = "", ""
                acc_xml = f"<accidental>{XML_ACCIDENTAL[acc]}</accidental>" if acc else ""
            out.append(f"      <note>{chord}{pitch_xml}<duration>{ev.dur}</duration>{tie}{inst}<voice>{voice_no}</voice>"
                       f"<type>{XML_TYPE[code]}</type>{dot_xml}{acc_xml}{tup_xml}{stem}{head_xml}{staff_xml}"
                       f"{notations}</note>")
    return out
