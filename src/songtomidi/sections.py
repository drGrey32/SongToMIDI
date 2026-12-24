"""The sections of a song for a Yamaha style: Intro, Main A to D, a Fill In for each, Break and Ending.

Everything here counts in bars of the beat grid (beats.py), so a section starts and ends exactly on a bar line.

1. `look` describes each bar by its sound at 4 places in each beat; `alike` compares all bars with each other.
2. `phrases` cuts the song into phrases: groups of bars that sound alike, that start where the sound changes, and that
   are 8 bars long where possible, or else 4 (dynamic programming over all bars; Marmoret, Cohen and Bimbot 2023).
3. `families` puts the phrases that sound alike together: the verses, the choruses. The families that cover the most
   bars become Main A to D, from the quietest to the loudest, as on the keyboard.
4. `choose` takes the best 4 or 8 bars of each family: typical for it, and with no drum fill at the end. Each Fill In
   is the bar with the most different drums among the last bars of its phrases.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass

import numpy as np

from .beats import FPS, Grid

log = logging.getLogger("songtomidi")

SLOTS = 4                      # places in a beat
BANDS = 32                     # frequency bands of the picture of a bar
BAND = 7                       # bars at most this far apart say how alike a phrase is
LENGTH_COST = {8: 0.0, 4: 0.25, 2: 0.75, 1: 1.0}      # a phrase of 8 bars; of 4, 12, 16; of an even number; any other
LENGTH_WEIGHT = 0.5
CHANGE_WEIGHT = 0.1
LONGEST = 32                   # bars in one phrase at most
SAME = 0.75                    # phrases more alike than this are one family always
RELATED = 0.10                 # and never put phrases together that are less alike than this
FILL = 1.6                     # a bar whose drums differ this many times more than usual has a fill
CLEAR = 0.02                   # how much a clear start of a phrase counts in the choice of the bars
MAINS = ("Main A", "Main B", "Main C", "Main D")
NAMES = ("Intro 1", "Intro 2", "Intro 3", "Main A", "Main B", "Main C", "Main D", "Fill A", "Fill B", "Fill C", "Fill D",
         "Break", "Ending 1", "Ending 2", "Ending 3")
ONE_BAR = ("Fill A", "Fill B", "Fill C", "Fill D", "Break")
MAX_BARS = 32                  # in one section
SINGS = 30                     # velocity of a vocal note: 20 dB under the loud parts of the track (dynamics.py)
INTRO_MAX = 16                 # a longer intro: only its last 8 bars


@dataclass
class Section:
    name: str
    bar: int                   # first bar (number in the grid)
    bars: int

    def as_dict(self) -> dict:
        return {"name": self.name, "bar": int(self.bar), "bars": int(self.bars)}


def edges(grid: Grid) -> np.ndarray:
    """The beat number of each bar line. The last one ends the last whole bar."""
    b = grid.bars
    if len(grid.times) - 1 - b[-1] >= grid.meter:              # the last bar is whole, but no bar line follows it
        b = np.append(b, b[-1] + grid.meter)
    return b


# ---- 1. the picture of each bar -------------------------------------------------------------------------------------

def look(spec: np.ndarray, grid: Grid) -> np.ndarray:
    """(bars, places in a bar, BANDS): the sound of each bar from the spectrogram."""
    s = np.asarray(spec).reshape(len(spec), BANDS, -1).mean(2).astype(np.float64)
    total = np.concatenate([np.zeros((1, BANDS)), np.cumsum(s, 0)])
    lines, out = edges(grid), []
    index = np.arange(len(grid.times))
    for a, b in zip(lines[:-1], lines[1:]):
        t = np.interp(np.linspace(a, b, grid.meter * SLOTS + 1), index, grid.times)
        f = np.clip(np.round(t * FPS).astype(int), 0, len(s))
        x, y = f[:-1], np.maximum(f[1:], f[:-1] + 1)
        ok = x < len(s)
        row = np.zeros((len(x), BANDS))
        row[ok] = (total[np.minimum(y[ok], len(s))] - total[x[ok]]) / (y[ok] - x[ok])[:, None]
        out.append(row)
    return np.array(out).reshape(len(lines) - 1, grid.meter * SLOTS, BANDS)


def alike(bars: np.ndarray) -> np.ndarray:
    """How alike each two bars are, -1 to 1 (compared with the average bar of the song)."""
    x = bars.reshape(len(bars), -1)
    x = x - x.mean(0)
    x = x / (np.linalg.norm(x, axis=1, keepdims=True) + 1e-9)
    return x @ x.T


# ---- 2. phrases -----------------------------------------------------------------------------------------------------

def change(a: np.ndarray, k: int = 4) -> np.ndarray:
    """How much the sound changes at each bar line, from the k bars before to the k bars after it (Foote 2000)."""
    n = len(a)
    side = np.concatenate([-np.ones(k), np.ones(k)])
    t = (np.arange(-k, k) + 0.5) / k
    w = np.outer(side, side) * np.exp(-2 * (t[:, None] ** 2 + t[None] ** 2))
    w /= np.abs(w).sum()
    p = np.pad(a, k, mode="edge")
    v = np.array([(p[i:i + 2 * k, i:i + 2 * k] * w).sum() for i in range(n + 1)])
    return np.clip((v - v.mean()) / (v.std() + 1e-9), -2, 3)


def _length_cost(n: int) -> float:
    return LENGTH_COST[8 if n == 8 else 4 if n % 4 == 0 else 2 if n % 2 == 0 else 1]


def phrases(a: np.ndarray) -> list[tuple[int, int]]:
    """[(first bar, bar after the last)] of each phrase; together they cover all bars."""
    n = len(a)
    if n < 9:
        return [(0, n)] if n else []
    near = np.abs(np.subtract.outer(np.arange(n), np.arange(n))) <= BAND
    k = a * near
    np.fill_diagonal(k, 0)
    s = np.zeros((n + 1, n + 1))
    s[1:, 1:] = k.cumsum(0).cumsum(1)

    def block(i, j):
        return (s[j, j] - s[i, j] - s[j, i] + s[i, i]) / (j - i)

    unit = max(max(block(i, i + 8) for i in range(n - 7)), 1e-6)
    new = change(a)
    best, came = np.full(n + 1, -1e18), np.zeros(n + 1, int)
    best[0] = 0
    for j in range(1, n + 1):
        for i in range(max(0, j - LONGEST), j):
            v = best[i] + block(i, j) + unit * (CHANGE_WEIGHT * (new[i] if i else 0) - LENGTH_WEIGHT * _length_cost(j - i))
            if v > best[j]:
                best[j], came[j] = v, i
    cut = [n]
    while cut[-1] > 0:
        cut.append(int(came[cut[-1]]))
    cut = cut[::-1]
    return list(zip(cut[:-1], cut[1:]))


# ---- 3. families ----------------------------------------------------------------------------------------------------

def _match(a: np.ndarray, x: tuple[int, int], y: tuple[int, int]) -> float:
    n = min(x[1] - x[0], y[1] - y[0])
    return float(np.mean([a[x[0] + i, y[0] + i] for i in range(n)]))


def families(a: np.ndarray, parts: list[tuple[int, int]], most: int = 4) -> list[list[int]]:
    """Groups of phrases (their numbers) that sound alike: at most `most` large ones, when the song has that many."""
    n = len(parts)
    total = np.array([[_match(a, x, y) for y in parts] for x in parts])      # the sum over the phrases of two groups
    size = np.ones(n)
    groups = [[i] for i in range(n)]
    while len(groups) > 1:
        mean = total / np.outer(size, size)
        np.fill_diagonal(mean, -9.0)
        i, j = sorted(np.unravel_index(int(np.argmax(mean)), mean.shape), reverse=True)
        if mean[i, j] < RELATED or (mean[i, j] < SAME and len(groups) <= most):
            break
        total[j] += total[i]
        total[:, j] += total[:, i]
        size[j] += size[i]
        groups[j] += groups[i]
        total, size = np.delete(np.delete(total, i, 0), i, 1), np.delete(size, i)
        del groups[i]
    return groups


# ---- 4. the bars of each section ------------------------------------------------------------------------------------

def drums_of(parts, grid: Grid) -> np.ndarray | None:
    """(bars, places, 4): bass drum, snare, cymbals, toms in each bar; None when the song has no drum notes."""
    notes = [np.asarray(p.notes, np.float64) for p in parts if p.is_drum and len(p.notes)]
    if not notes:
        return None
    x = np.concatenate(notes)
    if len(x) < 32:
        return None
    lines = edges(grid)
    u = np.interp(x[:, 0], grid.times, np.arange(len(grid.times)), left=-1, right=-1)
    bar = np.searchsorted(lines, u + 0.06, "right") - 1
    ok = (u >= 0) & (bar >= 0) & (bar < len(lines) - 1)
    x, u, bar = x[ok], u[ok], bar[ok]
    size = (lines[1:] - lines[:-1])[bar]
    place = np.clip(np.round((u - lines[bar]) / size * grid.meter * SLOTS).astype(int), 0, grid.meter * SLOTS - 1)
    kind = np.select([np.isin(x[:, 2], (35, 36)), np.isin(x[:, 2], (37, 38, 39, 40)),
                      np.isin(x[:, 2], (41, 43, 45, 47, 48, 50))], [0, 1, 3], 2)
    out = np.zeros((len(lines) - 1, grid.meter * SLOTS, 4))
    out[bar, place, kind] = np.array([1.0, 1.2, 0.5, 1.5])[kind]
    return out


def oddness(rows: np.ndarray, groups: list[list[tuple[int, int]]]) -> np.ndarray:
    """How much each bar differs from the usual bar of its family, 1 = as much as most bars do."""
    x = rows.reshape(len(rows), -1)
    out = np.zeros(len(rows))
    for spans in groups:
        bars = np.concatenate([np.arange(a, b) for a, b in spans])
        d = np.linalg.norm(x[bars] - np.median(x[bars], 0), axis=1)
        out[bars] = d / max(float(np.median(d)), 0.15 * float(np.linalg.norm(np.median(x[bars], 0))), 1e-6)
    return out


def _window(a, odd, spans, chord_bars, new, whole) -> tuple[int, int]:
    """The best bars of a family to repeat: (first bar, 4 or 8)."""
    bars = np.concatenate([np.arange(x, y) for x, y in spans])
    typical = a[np.ix_(bars, bars)].mean(1)
    typical = dict(zip(bars.tolist(), typical.tolist()))
    best = (-1e9, spans[0][0], min(4, spans[0][1] - spans[0][0]))
    for x, y in spans:
        for length in (8, 4):
            for at in range(x, y - length + 1, 4):
                w = np.arange(at, at + length)
                if not whole[w].all():
                    continue
                v = float(np.mean([typical[i] for i in w]))
                v -= 0.10 * max(0.0, min(float(odd[w[-1]]), 4.0) - 1.0)            # a fill would come back in each round
                v -= 0.05 * float(np.mean(np.clip(odd[w[:-1]], 1, 4) - 1))
                v += CLEAR * float(new[at]) if at == x else 0.0                    # a clear start of a phrase
                v -= 0.03 * (at - x) / 4                                           # the start of the phrase, not its middle
                if length == 8:
                    same = chord_bars is not None and chord_bars[at:at + 4] == chord_bars[at + 4:at + 8]
                    v += -0.06 if same else 0.08                                   # 8 bars only when the chords need them
                if v > best[0]:
                    best = (v, at, length)
    return best[1], best[2]


def choose(spec: np.ndarray, grid: Grid, parts=(), chords=None, fades: bool = False) -> dict:
    """The sections and the phrases of a song. parts: the notes (score.PartIn); chords: one for each beat."""
    bars = look(spec, grid)
    n = len(bars)
    a = alike(bars)
    lines = edges(grid)
    first, last = _music(parts, grid, n)
    singing = _singing(parts, grid, n)
    cut = [(x + first, y + first) for x, y in phrases(a[first:last, first:last])]
    out: list[Section] = []
    if not cut:
        return {"sections": [], "phrases": []}
    whole = np.diff(lines) == grid.meter                       # not a 2/4 bar in a 4/4 song
    loud = bars.mean((1, 2))
    new = change(a)
    chord_bars = None
    if chords:
        chord_bars = [tuple(chords[i] for i in range(lines[b], lines[b + 1]) if i < len(chords)) for b in range(n)]

    # the bars before the singer (or before the first phrase that comes back) are the intro
    start = _after_intro(cut, singing, a)
    body = [i for i, (x, y) in enumerate(cut) if i >= start and y - x >= 4]
    # the last phrase is the ending; with a fade-out the song has none
    end_phrase = cut[-1]
    if len(body) > 2 and body[-1] == len(cut) - 1 and not (singing is not None and singing[slice(*end_phrase)].mean() > 0.5):
        body = body[:-1]
    if not body:
        body = [max(range(len(cut)), key=lambda i: cut[i][1] - cut[i][0])]
    fams = [[cut[body[i]] for i in g] for g in families(a, [cut[i] for i in body])]
    fams.sort(key=lambda g: -sum(y - x for x, y in g))
    fams = fams[:len(MAINS)]
    fams.sort(key=lambda g: float(np.mean(np.concatenate([loud[x:y] for x, y in g]))))
    drums = drums_of(parts, grid)
    odd = oddness(drums if drums is not None else bars, fams)

    intro = (first, cut[start][0]) if start else None
    if intro and intro[1] - intro[0] >= 1:
        x, y = intro
        if y - x > INTRO_MAX:
            x = y - 8
        out.append(Section("Intro 1", x, y - x))
    labels = {}
    for name, g in zip(MAINS, fams):
        at, length = _window(a, odd, g, chord_bars, new, whole)
        out.append(Section(name, at, length))
        for x, y in g:
            labels[(x, y)] = name[-1]
        ends = [y - 1 for x, y in g] + [y - 1 for x, y in g if y - x >= 8 for y in (x + 4,)]
        ends = [e for e in ends if whole[e]] or ends
        ends = [e for e in ends if not at <= e < at + length] or [y - 1 for _, y in g]
        out.append(Section("Fill " + name[-1], max(ends, key=lambda e: (min(odd[e], 6), e)), 1))
    stop = _break(drums, whole, fams, {s.bar for s in out if s.bars == 1})
    if stop is not None:
        out.append(Section("Break", stop, 1))
    if not fades:
        x, y = end_phrase
        length = min(8, y - x) if y - x >= 2 else min(4, last - first)
        x = max(first, y - (length if length in (2, 3, 4, 5, 6, 8) else 4))
        out.append(Section("Ending 1", x, y - x))
    order = {k: i for i, k in enumerate(NAMES)}
    out.sort(key=lambda s: order[s.name])
    spans = []
    for x, y in cut:
        # a phrase of no family (a short one, a bridge of its own): the family that it sounds most like
        near = max(range(len(fams)), key=lambda i: np.mean([_match(a, (x, y), g) for g in fams[i]]))
        tag = labels.get((x, y), MAINS[near][-1])
        if intro and y <= intro[1]:
            tag = "intro"
        elif not fades and (x, y) == end_phrase and (x, y) not in labels:
            tag = "ending"
        spans.append([int(x), int(y), tag])
    return {"sections": [s.as_dict() for s in out], "phrases": spans}


def _music(parts, grid: Grid, n: int) -> tuple[int, int]:
    """The first bar with music in at least half of its beats, and the bar after the one with the last note."""
    lines = edges(grid)
    on = [np.asarray(p.notes, np.float64)[:, 0] for p in parts if len(p.notes)]
    if not on:
        return 0, n
    u = np.interp(np.concatenate(on), grid.times, np.arange(len(grid.times))) + 0.12
    filled = np.zeros(len(grid.times) + 1, bool)
    filled[np.floor(u).astype(int)] = True
    share = [filled[a:b].mean() for a, b in zip(lines[:-1], lines[1:])]
    some = [i for i, v in enumerate(share) if v > 0]
    if not some:
        return 0, n
    first = some[0]
    if share[first] < 0.5 and first + 1 < n and share[first + 1] >= 0.5:         # only a pick-up
        first += 1
    return first, some[-1] + 1


def _singing(parts, grid: Grid, n: int) -> np.ndarray | None:
    """Which bars have vocals; None: the song has no separate vocals."""
    v = [np.asarray(p.notes, np.float64) for p in parts if p.stem == "vocals" and len(p.notes)]
    if not v:
        return None
    v = np.concatenate(v)
    if v.shape[1] > 3:                       # quiet notes in the Vocals track are other instruments that leaked in
        v = v[v[:, 3] >= SINGS]
    lines, out = edges(grid), np.zeros(n, bool)
    u = np.interp(v[:, 0], grid.times, np.arange(len(grid.times)))
    b = np.searchsorted(lines, u + 0.12, "right") - 1
    out[b[(b >= 0) & (b < n)]] = True
    return out


def _after_intro(cut, singing, a) -> int:
    """The number of the first phrase after the intro."""
    if singing is not None and singing.any():
        for i, (x, y) in enumerate(cut):
            if singing[x:y].mean() >= 0.4:
                return i if x - cut[0][0] <= 40 else 0
        return 0
    for i in range(min(3, len(cut) - 2)):                     # no vocals: the first phrase that comes back
        if max(_match(a, cut[i], c) for c in cut[i + 1:]) > 0.3 and cut[i][1] - cut[i][0] >= 4:
            return i
    return min(1, len(cut) - 1)


def _break(drums, whole, fams, taken) -> int | None:
    """A bar inside the song where the drums stop."""
    if drums is None:
        return None
    hits = (drums > 0).sum((1, 2)).astype(float)
    usual = float(np.median(hits[hits > 0])) if np.any(hits > 0) else 0.0
    if usual < 4:
        return None
    inside = [b for g in fams for x, y in g for b in range(x + 1, y)]
    found = [b for b in inside if whole[b] and b not in taken and 0 < hits[b] <= 0.35 * usual and hits[b - 1] >= 0.7 * usual]
    return min(found, key=lambda b: hits[b]) if found else None
