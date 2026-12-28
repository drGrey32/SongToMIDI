"""The same music in other places of the song.

Most songs play a bar more than one time. So the song itself can say if a result is right:

* two places with the same music have the same count (beats.first_beats);
* a note that the note writer is not sure of, and that is missing each other time that its instrument plays this bar, is a wrong one (`steady`);
* the style takes its bars from the places in which the note writer is the surest (`surer`, variations.windows).
"""
from __future__ import annotations

from dataclasses import replace

import numpy as np

from .merge import MIN_NOTES, Part
from .state import MergeLine

MOST_BEATS = 4_000              # all beats are compared with all others: not in an hour of music
QUARTERS = 4                    # places in a beat
BESIDE = 0.35                   # a note that is farther than this from its place (1: the next place) does not count
KICK, SNARE, OTHER = 128, 129, 130                      # the drums, after the 128 pitches
WEIGHTS = {"bass": 2.0, "drums": 1.5}                   # how much a note counts; all others 1
SOFT_DRUM = 0.5                 # hi-hats and cymbals: they are the same in most bars
TIMES = 12                      # each bar is compared with this many others at most, the nearest ones ...
ALIKE = 0.35                    # ... which are the same music at least so much, ...
LEAST_TIMES = 2                 # ... if there are so many
FEW_NOTES = 3                   # a bar with fewer notes says nothing about the note writer
SAME_S = 0.06                   # s: a note is there again when it starts this close to its place
USUAL, FEW = 0.5, 0.1           # how much of a part comes again when it has nearly no other notes there, and how much this counts
STAYS = 0.5                     # a note stays with these odds (one in three)
SURE = 0.6                      # the note writer is sure of a note from here on. The others come again so often (next to the sure ones) in most ...
DOUBTFUL_AGAIN, LEAST_NOTES = 0.68, 20                  # ... songs. When it is more often, they are real, soft notes. For this, so many notes
GOES_ON = 0.15                  # s: the note before a wrong one ended this long before at most, on the same key: it goes on
MISSING = "Notes that are missing when the song plays this bar again"


def starts(times: np.ndarray, parts) -> np.ndarray:
    """(beats, places and pitches): what the band starts in each beat. The voice does not count: it has other words in each verse. parts:
    score.PartIn"""
    from .beats import KICKS, SNARES

    n = len(times)
    out = np.zeros((n, QUARTERS, OTHER + 1), np.float32)
    ends = np.append(times, 2 * times[-1] - times[-2])
    for p in parts:
        notes = np.asarray(p.notes, np.float64).reshape(-1, 4)
        if p.stem == "vocals" or not len(notes):
            continue
        at = np.interp(notes[:, 0], ends, np.arange(n + 1)) * QUARTERS
        place, pitch = np.round(at).astype(int), notes[:, 2].astype(int)
        counts = np.full(len(notes), WEIGHTS.get("drums" if p.is_drum else p.stem, 1.0))
        if p.is_drum:
            pitch = np.where(np.isin(pitch, KICKS), KICK, np.where(np.isin(pitch, SNARES), SNARE, OTHER))
            counts[pitch == OTHER] = SOFT_DRUM
        on = (place >= 0) & (place < n * QUARTERS) & (np.abs(at - place) < BESIDE)
        np.maximum.at(out, (place[on] // QUARTERS, place[on] % QUARTERS, pitch[on]), counts[on])
    return out.reshape(n, -1)


def alike(x: np.ndarray, beats: int) -> np.ndarray:
    """(n, n), 0 to 1: how much the music of so many beats from beat i on is the music from beat j on. x: `starts`"""
    n, each = len(x), x @ x.T
    out = each.copy()
    for k in range(1, beats):
        out[: n - k, : n - k] += each[k:, k:]
    size = np.sqrt(np.maximum(np.diag(out), 1e-6))
    return out / size[:, None] / size


def _odds(share: np.ndarray, edge: float) -> np.ndarray:
    x = np.clip(share, edge, 1 - edge)
    return x / (1 - x)


def _again(at: np.ndarray, pitch: np.ndarray, bars: np.ndarray, same: np.ndarray, meter: int, near: float) -> np.ndarray:
    """For each note: in which part of the other bars with the same music it is there too (nan: no such bars). at: its place in beats; bars: the
    first beat of each whole bar; same: how much the bars are alike; near: beats"""
    out = np.full(len(at), np.nan)
    bar = np.searchsorted(bars, at + 1e-6, "right") - 1
    place = at - bars[np.maximum(bar, 0)]
    bar[place >= meter] = -1                                       # in a short bar
    inside = [np.flatnonzero(bar == k) for k in range(len(bars))]
    for k, mine in enumerate(inside):
        others = np.argsort(-same[k], kind="stable")[: TIMES + 1]
        others = others[(others != k) & (same[k][others] >= ALIKE)][:TIMES]
        if len(others) < LEAST_TIMES or not len(mine):
            continue
        there = [((pitch[mine, None] == pitch[i]) & (np.abs(place[mine, None] - place[i]) <= near)).any(1) for i in (inside[o] for o in others)]
        out[mine] = np.average(there, axis=0, weights=same[k][others] ** 2)
    return out


def _usual(at: np.ndarray, share: np.ndarray, sure: np.ndarray, reach: float) -> np.ndarray:
    """How much of a part comes again around each of its notes (the note itself does not count): a solo is new music each time. at: in order"""
    weight = sure ** 2 * np.isfinite(share)
    so_far = np.cumsum(np.pad(np.stack([weight, weight * np.nan_to_num(share)]), ((0, 0), (1, 0))), axis=1)
    a, b = np.searchsorted(at, at - reach), np.searchsorted(at, at + reach, "right")
    count, total = so_far[:, b] - so_far[:, a]
    return (total - weight * np.nan_to_num(share) + USUAL * FEW) / (count - weight + FEW)


def _trust(share: np.ndarray, sure: np.ndarray) -> float:
    """How much more than in most songs the doubtful notes are right (odds). The song says it: with soft picked strings, they come again as often as
    the sure ones. In two songs, 0.86 times as often: 48 and 69 % of them are right. In two others, 0.6 times: 17 and 27 %."""
    doubtful, clear = (share[np.isfinite(share) & k] for k in (sure < SURE, sure >= SURE))
    if min(len(doubtful), len(clear)) < LEAST_NOTES or not clear.any():
        return 1.0
    return float(np.clip(doubtful.mean() / clear.mean() / DOUBTFUL_AGAIN, 0.7, 1.4) ** 2)


def steady(planned, grid, parts, stems, sure: dict[tuple[float, float], float]):
    """The parts without the notes that the song itself does not confirm. planned: merge.plan; grid: beats.Grid; parts: the whole band
    (score.PartIn); stems: the tracks in which the note writer is often wrong; sure: {(onset, pitch): how sure the note writer is, 0 to 1}."""
    bars = grid.bars[:-1][np.diff(grid.bars) == grid.meter]
    mine = [i for i, (stem, p, line) in enumerate(planned) if stem in stems and line.kept and not p.is_drum and len(p.notes)]
    if len(bars) <= LEAST_TIMES or not mine or len(grid.times) > MOST_BEATS:
        return planned
    notes = {i: (lambda x: x[np.argsort(x[:, 0], kind="stable")])(np.asarray(planned[i][1].notes, np.float64).reshape(-1, 4)) for i in mine}
    who = np.repeat(mine, [len(notes[i]) for i in mine])
    rows = np.concatenate([notes[i] for i in mine])
    at = np.interp(rows[:, 0], grid.times, np.arange(len(grid.times)))
    same = alike(starts(grid.times, parts), grid.meter)[np.ix_(bars, bars)]
    share = _again(at, rows[:, 2], bars, same, grid.meter, SAME_S / float(np.median(np.diff(grid.times))))
    belief = np.array([sure.get((on, pitch), 1.0) for on, pitch in rows[:, [0, 2]]])
    trust = _trust(share, belief)
    out = []
    for i, (stem, p, line) in enumerate(planned):
        me = who == i
        known = np.isfinite(share[me]) if me.any() else np.zeros(0, bool)
        if not known.any():
            out.append((stem, p, line))
            continue
        usual = _usual(at[me], share[me], belief[me], grid.meter)
        odds = trust * _odds(belief[me], 0.02) * np.sqrt(_odds(np.nan_to_num(share[me]), 0.05) / _odds(usual, 0.05))
        wrong = known & (odds < STAYS)
        x = notes[i].copy()
        for k in np.flatnonzero(wrong):                            # a second start that nobody played: the note before it goes on
            before = np.flatnonzero((x[:k, 2] == x[k, 2]) & ~wrong[:k] & (x[:k, 1] >= x[k, 0] - GOES_ON))
            if len(before):
                x[before[-1], 1] = max(x[before[-1], 1], x[k, 1])
        if not wrong.any() or (~wrong).sum() < MIN_NOTES:           # too few notes for a part: it was never one
            out.append((stem, p, replace(line, kept=False, reason=MISSING) if wrong.any() else line))
            continue
        out.append((stem, replace(p, notes=x[~wrong]), replace(line, notes=int((~wrong).sum()))))
        out.append((stem, Part(p.name, p.program, x[wrong], group=p.group), MergeLine(stem, line.name, int(wrong.sum()), False, MISSING)))
    return out


def surer(grid, sure: dict[tuple[float, float], float]) -> list[float]:
    """For each bar: how much surer (0 to 1) the note writer is of its notes than in most bars of the song. 0: as usual, or nearly no notes."""
    starts_at = grid.times[grid.bars]
    bar = np.searchsorted(starts_at, np.array([on for on, _ in sure]) + SAME_S / 2, "right") - 1
    belief = np.array(list(sure.values()))
    each = [belief[bar == k] for k in range(len(starts_at) - 1)]
    mean = np.array([x.mean() if len(x) >= FEW_NOTES else np.nan for x in each])
    return np.round(np.nan_to_num(mean - np.nanmedian(mean)), 3).tolist() if np.isfinite(mean).any() else [0.0] * len(each)
