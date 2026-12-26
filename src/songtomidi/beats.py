"""Where the beats and the bar lines are: the grid under the MIDI file, the score sheet and the Yamaha sections.

1. `listen` reads the whole recording with a small network that was trained on many songs with marked bar lines
   (beatthis). It says for each fiftieth of a second how sure it is of a beat and of a bar line.
2. `count` finds the one count through the song ("1 2 3 4 1 2 ...") that fits this best: the Viterbi path of a bar
   pointer (Whiteley et al. 2006, Krebs et al. 2015), with the tempo free to move a little and with short bars (a 2/4
   bar in a 4/4 song) allowed at a cost.
3. `refine` moves the beats from the 20 ms steps of the network onto the notes: the drums and the bass say where a beat
   is to a few milliseconds.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .audio import read_mono
from .hardware import on_device

FPS = 50
SLOWEST, FASTEST = 62, 14      # frames per beat: 48 to 214 beats a minute
STAY = 100.0                   # how much a change of the tempo from one beat to the next costs
SHORT_BAR = -9.0               # the cost of a bar that ends early
CLIP = 4.0                     # one very sure frame counts no more than this
KICK_SNARE = (35, 36, 38, 40)
NEAR = 0.07                    # s: an onset this close to a beat belongs to it
NOTES = 0.5                    # how much the notes count in the choice between 3 and 4 beats in a bar
RARE = 0.25                    # songs with 3 or 6 beats in a bar are rare: they must fit clearly better
EIGHTH_MAX = 0.42              # s: 6 beats in a bar that are shorter than this are eighth notes
AROUND = 8                     # beats on each side that say how far the notes are from the grid


@dataclass
class Grid:
    times: np.ndarray          # s, each beat
    numbers: np.ndarray        # 0 for the first beat of a bar, 1 for the second, ...
    meter: int                 # beats in a normal bar
    sure: float = 1.0          # part of the bar lines that the network hears too
    eighths: bool = False      # 6/8: each beat has three eighth notes

    @property
    def bars(self) -> np.ndarray:
        """The beat numbers (index in `times`) where a bar starts. The last one ends the last whole bar."""
        return np.flatnonzero(self.numbers == 0)


def listen(path: str, device: str, on_piece) -> tuple[np.ndarray, np.ndarray]:
    """(spectrogram, what the network heard) of an audio file: both have 50 frames for each second."""
    from . import beatthis

    spec = beatthis.spectrogram(*read_mono(path))
    return spec, on_device(lambda d: beatthis.listen(spec, d, on_piece), device, "the beats")


def count(heard: np.ndarray, parts=()) -> Grid | None:
    """The beats of a song, counted in bars, from what the network heard. None: there is no beat to count.
    When 3, 4 and 6 beats in a bar fit about equally well, the notes (parts) decide."""
    n = len(heard)
    if n < 4 * SLOWEST or np.max(heard[:, 0]) < 0:
        return None
    beat = 1 / (1 + np.exp(-np.clip(heard[:, 0], -15, 15)))
    line = np.minimum(1 / (1 + np.exp(-np.clip(heard[:, 1], -15, 15))), beat * 0.999)
    none = np.log(1 - beat + 1e-6)
    first = np.clip(np.log(line + 1e-6) - none, -CLIP, CLIP)
    other = np.clip(np.log(np.maximum(beat - line, 1e-6)) - none, -CLIP, CLIP)
    steps = np.arange(FASTEST, SLOWEST + 1)
    move = -STAY * np.abs(steps[None, :] / steps[:, None] - 1)             # from one beat length (row) to the next
    best = None
    for m in (3, 4, 6):
        total, frames, numbers = _path(np.stack([first] + [other] * (m - 1), 1), steps, move)
        if len(frames) < 2 * m:
            continue
        if m == 6 and float(np.median(np.diff(frames))) > EIGHTH_MAX * FPS:
            continue                                         # slow beats: 3/4 or 4/4 say the same with shorter bars
        lines = frames[numbers == 0]
        near = [line[max(0, f - 2): f + 3].max() > 0.3 for f in lines]
        grid = Grid(np.array([_fine(beat, f) for f in frames]) / FPS, numbers, m, float(np.mean(near)) if near else 0.0)
        fit = total / len(frames) + (NOTES * accent(parts, grid) if len(parts) else 0.0)
        if m != 4:
            fit -= RARE
        if best is None or fit > best[0]:
            best = (fit, grid)
    return _six(best[1]) if best else None


def _six(grid: Grid) -> Grid:
    """6 short beats in a bar are 6/8: 2 beats of 3 eighth notes."""
    if grid.meter != 6:
        return grid
    # an early bar line can leave 1 or 2 eighth notes over: they belong to the beat before
    keep = grid.numbers % 3 == 0
    return Grid(grid.times[keep], grid.numbers[keep] // 3, 2, grid.sure, True)


def accent(parts, grid: Grid) -> float:
    """How much stronger the notes are on the first beat of the bars than on the others (in standard deviations): the
    bass drum, the bass, and the notes that change."""
    n = len(grid.times)
    kick, low, chroma = np.zeros(n), np.zeros((n, 12)), np.zeros((n, 12))
    for p in parts:
        notes = np.asarray(p.notes, np.float64)
        if not len(notes) or p.stem == "vocals":
            continue
        k = np.clip(np.searchsorted(grid.times, notes[:, 0] + 0.08, "right") - 1, 0, n - 1)
        on = np.abs(notes[:, 0] - grid.times[k]) < 0.1
        pitch = notes[:, 2].astype(int)
        if p.is_drum:
            np.add.at(kick, k[on & np.isin(pitch, (35, 36))], 1.0)
        else:
            np.add.at(low if p.stem == "bass" else chroma, (k, pitch % 12), 1.0)
    value = np.zeros(n)
    if kick.any():
        value += np.minimum(kick, 1.0)
    for x in (low, chroma):
        if x.any():
            u = x / np.maximum(np.linalg.norm(x, axis=1, keepdims=True), 1e-9)
            new = np.zeros(n)
            new[1:] = np.where((x[1:].sum(1) > 0) & (x[:-1].sum(1) > 0), 1 - (u[1:] * u[:-1]).sum(1), 0)
            value += new
    if value.std() < 1e-6:
        return 0.0
    first = grid.numbers == 0
    return float((value[first].mean() - value[~first].mean()) / value.std()) if first.any() and (~first).any() else 0.0


def _path(value: np.ndarray, steps: np.ndarray, move: np.ndarray):
    """The best count. value: (frames, m), what each frame is worth as beat 1, 2, ... m of a bar.
    Score[t, b, s]: the best count that ends with beat b at frame t, when the next beat is steps[s] frames later."""
    n, m = value.shape
    k, block = len(steps), int(steps[0])
    cols, last = np.arange(k), int(steps[-1])
    ring = last + block                                      # only the last frames of the score are needed (2 h of sound)
    score = np.full((ring, m, k), -1e9)
    came = np.full((n, m, k), -1, np.int8)                   # the length of the beat before; -1: the count starts here
    ended = np.zeros((n, k), np.int8)                        # before a bar line: the number of the last beat of the bar
    early = np.full((m, 1), SHORT_BAR)
    early[-1] = 0.0
    back, room = move.T.copy(), np.empty((block, m, k, k))
    for a in range(0, n, block):                             # no beat is shorter than a block, so its frames do not need each other
        t = np.arange(a, min(n, a + block))
        i = t[:, None] - steps
        before = np.where((i >= 0)[:, None], score[i % ring, :, cols].transpose(0, 2, 1), -1e9)
        close = before + early
        ended[t] = first = np.argmax(close, 1)
        into = np.concatenate([np.take_along_axis(close, first[:, None], 1), before[:, :-1]], 1)
        way = np.add(into[:, :, None], back, out=room[:len(t)])                  # (frame, beat, length, length before); always the same memory
        j = np.argmax(way, 3)
        v = np.take_along_axis(way, j[..., None], 3)[..., 0]
        new = (v < 0) & (t < last)[:, None, None]
        score[t % ring] = np.where(new, 0.0, v) + value[t][:, :, None]
        came[t] = np.where(new, -1, j)
    at = max(0, n - last)
    ends = np.arange(at, n)
    tail = np.where((ends[:, None] + steps[None] >= n)[:, None, :], score[ends % ring], -1e9)
    f, b, s = np.unravel_index(int(np.argmax(tail)), tail.shape)
    total = float(tail[f, b, s])
    t, b, s = int(f) + at, int(b), int(s)
    out = []
    while True:
        out.append((t, b))
        j = int(came[t, b, s])
        if j < 0:
            break
        b = b - 1 if b > 0 else int(ended[t, j])
        t, s = t - int(steps[j]), j
    path = np.array(out[::-1])
    return total, path[:, 0], path[:, 1]


def _fine(beat: np.ndarray, f: int) -> float:
    """The middle of a peak that is a few frames wide."""
    lo, hi = max(0, f - 2), min(len(beat), f + 3)
    w = beat[lo:hi]
    return float((w * np.arange(lo, hi)).sum() / w.sum()) if w.max() > 0.2 else float(f)


def _onsets(parts) -> tuple[np.ndarray, np.ndarray]:
    """(times, weights) of the notes that show the beat best: bass drum, snare and bass; all notes without them."""
    strong, rest = [], []
    for p in parts:
        notes = np.asarray(p.notes, np.float64)
        if not len(notes):
            continue
        vel = notes[:, 3] / 127 if notes.shape[1] > 3 else np.full(len(notes), 0.7)
        rows = np.stack([notes[:, 0], np.clip(vel, 0.2, 1.0)], 1)
        if p.is_drum:
            hit = np.isin(notes[:, 2].astype(int), KICK_SNARE)
            rows[hit, 1] *= 3.0
            strong.append(rows[hit])
            rest.append(rows[~hit])
        elif p.stem == "bass":
            strong.append(rows)
        elif p.stem != "vocals":                                  # a singer is often before or after the beat
            rest.append(rows)
    use = [r for r in strong if len(r)]
    if sum(map(len, use)) < 64:
        use += [r for r in rest if len(r)]
    if not use:
        return np.zeros(0), np.zeros(0)
    all_ = np.concatenate(use)
    all_ = all_[np.argsort(all_[:, 0])]
    return all_[:, 0], all_[:, 1]


def weighted_median(x: np.ndarray, w: np.ndarray) -> float:
    o = np.argsort(x)
    c = np.cumsum(w[o])
    return float(x[o][np.searchsorted(c, c[-1] / 2)])


def refine(grid: Grid, parts) -> Grid:
    """The same count, with each beat where the notes around it say it is."""
    beats = np.asarray(grid.times, np.float64)
    t, w = _onsets(parts)
    if len(t) < 16 or len(beats) < 4:
        return grid
    for near in (NEAR, 0.04):
        k = np.clip(np.searchsorted(beats, t), 1, len(beats) - 1)
        k -= (t - beats[k - 1]) < (beats[k] - t)
        d = t - beats[k]
        ok = np.abs(d) <= near
        kk, dd, ww = k[ok], d[ok], w[ok]
        off = np.full(len(beats), np.nan)
        for i in range(len(beats)):
            a, b = np.searchsorted(kk, [i - AROUND, i + AROUND + 1])           # the notes are in the order of time, so kk is too
            if b - a >= 6:
                off[i] = weighted_median(dd[a:b], ww[a:b])
        good = np.flatnonzero(~np.isnan(off))
        if len(good) < 2:
            return grid
        beats = beats + np.interp(np.arange(len(beats)), good, off[good])
    return Grid(beats, grid.numbers, grid.meter, grid.sure, grid.eighths)


def smooth(grid: Grid) -> Grid:
    """A steady song gets one tempo; a song that changes its speed gets beats without the jitter (score.beat_grid)."""
    from .score import beat_grid

    if len(grid.times) < 3:
        return grid
    at, _ = beat_grid({"beat_times": grid.times.tolist()})
    return Grid(np.array([float(at(i)) for i in range(len(grid.times))]), grid.numbers, grid.meter, grid.sure, grid.eighths)


def find(heard: np.ndarray, parts) -> Grid | None:
    """The beats and bar lines of a recording. heard: what the network heard (`listen`); parts: its notes (score.PartIn), at the same times."""
    grid = count(heard, parts)
    ends = [np.asarray(p.notes, np.float64) for p in parts if len(p.notes)]
    if grid is None or not ends:
        return None
    grid = smooth(refine(grid, parts))
    return cover(grid, min(float(n[:, 0].min()) for n in ends), max(float(n[:, 1].max()) for n in ends))


def cover(grid: Grid, start: float, end: float) -> Grid:
    """The count goes on past both ends, at the tempo of the beats there, until it covers start to end in whole bars: the last chord
    of a song often starts a bar that the recording does not complete."""
    t, k, m = list(grid.times), list(grid.numbers), grid.meter
    a = float(np.median(np.diff(t[:9])))
    b = float(np.median(np.diff(t[-9:])))
    pre = []
    while t[0] - a * len(pre) > start - a:
        pre.append(len(pre) + 1)
    head = [t[0] - a * i for i in reversed(pre)]
    head_k = [(k[0] - i) % m for i in reversed(pre)]
    while t[-1] < end + b or k[-1] != 0:
        t.append(t[-1] + b)
        k.append((k[-1] + 1) % m)
    return Grid(np.array(head + t), np.array(head_k + k), m, grid.sure, grid.eighths)
