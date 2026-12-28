"""Where the beats and the bar lines are: the grid under the MIDI file, the score sheet and the Yamaha sections.

1. `listen` reads the whole recording with a small network that was trained on many songs with marked bar lines
   (beatthis). It says for each fiftieth of a second how sure it is of a beat and of a bar line.
2. `count` finds the one count through the song ("1 2 3 4 1 2 ...") that fits this best: the Viterbi path of a bar
   pointer (Whiteley et al. 2006, Krebs et al. 2015), with the tempo free to move a little and with short bars (a 2/4
   bar in a 4/4 song) allowed at a cost. A song never goes from one count to one that is two times as fast.
3. `refine` moves the beats from the 20 ms steps of the network onto the notes: the drums and the bass say where a beat
   is to a few milliseconds.
4. `first_beats` looks a second time which beats start a bar, now with the chords, the bass, the bass drum and the music that comes again.
5. `tighten` puts the notes of the MIDI file on their places in the beat. The style uses the same rule (`placed`).
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from itertools import pairwise

import numpy as np

from .audio import read_mono
from .hardware import on_device
from .merge import one_key_at_a_time
from .repeats import MOST_BEATS, alike, starts

FPS = 50
SLOWEST, FASTEST = 62, 14      # frames per beat: 48 to 214 beats a minute
STAY = 100.0                   # how much a change of the tempo from one beat to the next costs
CHANGES = 1.25                 # beats that are so much longer than others in the same song: maybe a wrong count (`_one_speed`)
TWICE = 1.7                    # and so much: two times as long, one of the two counts is wrong
SHORT_AGAIN = 25.0             # the same in the second look (`first_beats`)
SHORT_BAR = -9.0               # the cost of a bar that ends early
MOVES = 6.5                    # for each bar: so much surer must the bar lines be when the count moves and comes back (_there_and_back)
AGAIN, AGAIN_BEATS = 8.0, 8    # how much each beat counts whose music comes again (pieces of so many beats) with the same number (_same_count)
MOST_COUNTS = 70_000           # _same_count tries all counts of the pieces of a song: not with 9 short bars
CLIP = 4.0                     # one very sure frame counts no more than this
KICKS = (35, 36)
SNARES = (37, 38, 39, 40)
KICK_SNARE = (*KICKS, 38, 40)
NEAR = 0.07                    # s: an onset this close to a beat belongs to it
NOTES = 0.5                    # how much the notes count in the choice between 3 and 4 beats in a bar
RARE = 0.25                    # songs with 3 or 6 beats in a bar are rare: they must fit clearly better
ODD, ODD_SURE, ODD_BETTER = (5, 7), 0.8, 1.05      # 5/4 and 7/4: so many bar lines are heard, and the path is so much better than with 3, 4 or 6
EIGHTH_MAX = 0.42              # s: 6 beats in a bar that are shorter than this are eighth notes
FAR = 0.055                    # s: a note that is farther than this from its place stays where it is
CHORD = 0.05                   # s: the notes of a chord start within this time, also when a guitar strums them
NO_RHYTHM = 0.75               # a track whose notes are nearly as far from the places as chance would put them (1.0) does not go with them
LATE_COST = 0.25               # a track that is late as a whole must fit so much better
EARLY, EARLY_S = 0.15, 0.1     # beats, s: a note that is not farther before a bar line than this belongs to beat 1 (on_the_line)
AROUND = 8                     # beats on each side that say how far the notes are from the grid
BACK_BEAT = 10.0               # how much a snare counts against beat 1, where it plays on some of the beats around and not on others ...
SOME = (0.15, 0.85)            # ... on this part of them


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
    def fit(a: float, b: float):
        return _fit(beat, line, first, other, parts, max(FASTEST, round(FPS * a)), min(SLOWEST, round(FPS * b)))

    best = fit(FASTEST / FPS, SLOWEST / FPS)
    for middles, wide, enough in _one_speed(np.diff(best[1].times)) if best else ():
        tries = [x for m in middles if (x := fit(m / wide, m * wide))]
        one = max(tries, key=lambda x: x[2], default=None)
        if one and one[2] >= enough * best[2]:
            best = one
            break
    return _six(best[1]) if best else None


def _fit(beat, line, first, other, parts, fastest: int, slowest: int) -> tuple[float, Grid, float] | None:
    """(how well it fits, the best count, its score in the path) with beats of fastest to slowest frames: 3, 4 or 6 in a bar. 5 and 7 (ODD) are so
    rare that they must be clear: nearly each bar line is heard, and the path is better than those of 3, 4 and 6."""
    steps = np.arange(fastest, slowest + 1)
    move = -STAY * np.abs(steps[None, :] / steps[:, None] - 1)             # from one beat length (row) to the next
    best, most = None, -np.inf
    for m in (3, 4, 6, *ODD):
        if m in ODD and best and best[1].sure >= ODD_SURE and np.mean(np.diff(best[1].bars) == best[1].meter) >= ODD_SURE:
            break                                            # the usual count has whole bars, and their lines are heard: no need for another one
        total, frames, numbers = _path(np.stack([first] + [other] * (m - 1), 1), steps, move)
        if len(frames) < 2 * m:
            continue
        if m == 6 and float(np.median(np.diff(frames))) > EIGHTH_MAX * FPS:
            continue                                         # slow beats: 3/4 or 4/4 say the same with shorter bars
        lines = frames[numbers == 0]
        near = [line[max(0, f - 2): f + 3].max() > 0.3 for f in lines]
        grid = Grid(np.array([_fine(beat, f) for f in frames]) / FPS, numbers, m, float(np.mean(near)) if near else 0.0)
        if m in ODD and (grid.sure < ODD_SURE or total < ODD_BETTER * max(most, 0.0)):
            continue
        most = max(most, total)
        fit = total / len(frames) + (NOTES * accent(parts, grid) if len(parts) else 0.0)
        if m != 4:
            fit -= RARE
        if best is None or fit > best[0] or m in ODD:
            best = (fit, grid, total)
    return best


def _one_speed(lengths: np.ndarray) -> list[tuple[tuple[float, ...], float, float]]:
    """[(lengths of a beat in s, how much shorter and longer the beats around it can be, how well this must fit next to the free count)]: the counts
    with one speed to try when the free count changes its speed. Nobody plays like this, but the count can go wrong in two ways:
    - in a soft end, it takes 4 triplets for a beat and not 3 ("We Belong Together", 2026-12-27), or it goes on at another speed;
    - it counts a soft verse at 60 beats a minute and the chorus, in which the drums play eighth notes, at 120 ("Desperado", 2026-12-27).
    A song that really changes its speed does not fit so well."""
    long, short = np.percentile(lengths, (97, 3))
    if long < CHANGES * short:
        return []
    ways = [((float(np.median(lengths)),), 1.18, 0.95)]
    if long >= TWICE * short:
        middle = np.sqrt(long * short)
        ways.append(((float(np.median(lengths[lengths >= middle])), float(np.median(lengths[lengths < middle]))), 1.3, 0.7))
    return ways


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
            np.add.at(kick, k[on & np.isin(pitch, KICKS)], 1.0)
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
    early[0] = -1e6                                          # no song has a bar of one beat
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


def _onsets(parts) -> list[tuple[np.ndarray, np.ndarray]]:
    """[(times, weights)] of the notes that show the beat: the bass drum, snare and bass, which show it best, and all notes of the band."""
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
    out = []
    for rows in (strong, strong + rest):
        x = np.concatenate([np.zeros((0, 2)), *rows])
        x = x[np.argsort(x[:, 0])]
        out.append((x[:, 0], x[:, 1]))
    return out


def weighted_median(x: np.ndarray, w: np.ndarray) -> float:
    o = np.argsort(x)
    c = np.cumsum(w[o])
    return float(x[o][np.searchsorted(c, c[-1] / 2)])


def refine(grid: Grid, parts) -> Grid:
    """The same count, with each beat where the notes around it say it is: the drums and the bass, or the others where these two do not play."""
    beats = np.asarray(grid.times, np.float64)
    notes = _onsets(parts)
    if len(notes[-1][0]) < 16 or len(beats) < 4:
        return grid
    for near in (NEAR, 0.04):
        off = np.full(len(beats), np.nan)
        for t, w in notes:
            k = np.clip(np.searchsorted(beats, t), 1, len(beats) - 1)
            k -= (t - beats[k - 1]) < (beats[k] - t)
            d = t - beats[k]
            ok = np.abs(d) <= near
            kk, dd, ww = k[ok], d[ok], w[ok]
            for i in np.flatnonzero(np.isnan(off)):
                a, b = np.searchsorted(kk, [i - AROUND, i + AROUND + 1])       # the notes are in the order of time, so kk is too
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
    grid = smooth(refine(first_beats(grid, heard, parts), parts))
    return cover(grid, min(float(n[:, 0].min()) for n in ends), max(float(n[:, 1].max()) for n in ends))


def first_beats(grid: Grid, heard: np.ndarray, parts) -> Grid:
    """The same beats, and a second look at which of them start a bar: what the network heard, and the notes. The network alone sometimes hears the
    bar lines two beats late for a part of a song, and then the count has two short bars that the song does not have."""
    n, m = len(grid.times), grid.meter
    if grid.eighths or n < 4 * m:
        return grid
    sure = 1 / (1 + np.exp(-np.clip(heard, -15, 15)))
    frames = np.clip(np.round(grid.times * FPS).astype(int), 0, len(heard) - 1)
    beat, line = (np.array([sure[max(0, f - 2): f + 3, i].max() for f in frames]) for i in (0, 1))
    line = np.minimum(line, beat * 0.999)
    value = np.clip(np.log(line + 1e-6) - np.log(np.maximum(beat - line, 1e-3)), -CLIP, CLIP) + _news(grid.times, parts)
    score, came = np.full((n, m), -1e9), np.zeros((n, m), int)
    score[0] = 0.0
    score[0, 0] = value[0]
    for i in range(1, n):
        score[i, 1:], came[i, 1:] = score[i - 1, :-1], np.arange(m - 1)
        ends = score[i - 1] - SHORT_AGAIN
        ends[0], ends[-1] = -1e9, score[i - 1, -1]
        came[i, 0] = k = int(np.argmax(ends))
        score[i, 0] = ends[k] + value[i]
    numbers = [int(np.argmax(score[-1]))]
    for i in range(n - 1, 0, -1):
        numbers.append(int(came[i, numbers[-1]]))
    return replace(grid, numbers=_same_count(_there_and_back(np.array(numbers[::-1]), value, m), value, grid.times, parts, m))


def _there_and_back(numbers: np.ndarray, value: np.ndarray, m: int) -> np.ndarray:
    """The same count, but not when it moves by some beats one time and later moves back, for a part of the song in which its bar lines are only a
    little surer: nobody plays a bar of 2/4 there, and one more to be right again. value: how likely each beat starts a bar"""
    lines = np.flatnonzero(numbers == 0)
    short = np.flatnonzero(np.diff(lines) != m)
    if len(short) != 2 or np.diff(lines)[short].sum() % m:
        return numbers
    a, b = lines[short[0]], lines[short[1] + 1]
    straight = numbers.copy()
    straight[a:b] = np.arange(b - a) % m
    surer = value[a:b][numbers[a:b] == 0].sum() - value[a:b][straight[a:b] == 0].sum()
    return straight if surer < MOVES * (short[1] - short[0]) else numbers


def _same_count(numbers: np.ndarray, value: np.ndarray, times: np.ndarray, parts, m: int) -> np.ndarray:
    """The same music has the same count each time it comes. A short bar divides the song into two pieces, and when it is wrong, the second verse has
    its beat 1 where the first one has its beat 3. This tries each count for each piece: how likely its bar lines are, how many short bars the song
    needs then, and how much of the music that comes again has the same number again."""
    lines = np.flatnonzero(numbers == 0)
    edges = np.array([0, *lines[1:][np.diff(lines) != m], len(numbers)])
    k = len(edges) - 1
    if k < 2 or m ** k > MOST_COUNTS or len(numbers) > MOST_BEATS:
        return numbers
    moves = np.indices((m,) * k).reshape(k, -1)                    # each column: so many beats more for each piece
    pieces = [np.arange(a, b) for a, b in pairwise(edges)]
    total = sum(np.array([value[i][(numbers[i] + o) % m == 0].sum() for o in range(m)])[move] for i, move in zip(pieces, moves))
    for a in range(k - 1):
        gap = numbers[edges[a + 1]] - numbers[edges[a + 1] - 1] - 1
        total = total - SHORT_AGAIN * ((gap + moves[a + 1] - moves[a]) % m != 0)
    same = alike(starts(times, parts), AGAIN_BEATS)
    whole = [i[: max(1, len(i) - AGAIN_BEATS + 1)] for i in pieces]
    for a in range(k):
        for b in range(a + 1, k):
            both = same[np.ix_(whole[a], whole[b])]
            apart = (numbers[whole[b]][None] - numbers[whole[a]][:, None]) % m
            shorter = 1 if len(whole[a]) <= len(whole[b]) else 0
            again = np.array([np.where(apart == o, both, 0.0).max(shorter).sum() for o in range(m)])
            total = total + AGAIN * (again - again.mean())[(moves[a] - moves[b]) % m]
    best = moves[:, int(np.argmax(total))]
    return np.concatenate([(numbers[i] + o) % m for i, o in zip(pieces, best)])


def _news(times: np.ndarray, parts) -> np.ndarray:
    """How much changes in the music on each beat (0: as usual): a bass drum, another bass note, another chord (next to the beat before, and next to
    the two beats before), many notes that start together. All of this is most likely on the first beat of a bar, and a snare is most likely on the
    others: a count that is one beat late has the back beat of the drummer on beat 1 and 3."""
    n = len(times)
    kick, snare, starts, low, chord = np.zeros(n), np.zeros(n), np.zeros(n), np.zeros((n, 12)), np.zeros((n, 12))
    ends = np.append(times[1:], 2 * times[-1] - times[-2])
    for p in parts:
        notes = np.asarray(p.notes, np.float64)
        if not len(notes) or p.stem == "vocals":
            continue
        k = np.clip(np.searchsorted(times, notes[:, 0] + 0.08, "right") - 1, 0, n - 1)
        on, pitch = np.abs(notes[:, 0] - times[k]) < 0.1, notes[:, 2].astype(int)
        if p.is_drum:
            np.add.at(kick, k[on & np.isin(pitch, KICKS)], 1.0)
            snare[k[on & np.isin(pitch, SNARES)]] = 1.0
            continue
        if p.stem != "bass":
            np.add.at(starts, k[on], 1.0)
        for a, b, q, i in zip(notes[:, 0], notes[:, 1], pitch % 12, k):               # how long it sounds in each beat, 6 s at most
            j = np.arange(i, max(i + 1, min(n, int(np.searchsorted(times, min(b, a + 6))))))
            (low if p.stem == "bass" else chord)[j, q] += np.clip(np.minimum(b, ends[j]) - np.maximum(a, times[j]), 0, None)

    def change(x: np.ndarray, beats: int) -> np.ndarray:
        so_far, i = np.concatenate([np.zeros((1, 12)), np.cumsum(x, 0)]), np.arange(n)
        before, after = so_far[i] - so_far[np.maximum(i - beats, 0)], so_far[np.minimum(i + beats, n)] - so_far[i]
        size = np.linalg.norm(before, axis=1) * np.linalg.norm(after, axis=1)
        return np.where(size > 0, 1 - (before * after).sum(1) / np.maximum(size, 1e-9), 0.0)

    usual = lambda x: (x - x.mean()) / (x.std() + 1e-6)
    near = np.convolve(np.pad(snare, AROUND, mode="edge"), np.full(2 * AROUND + 1, 1 / (2 * AROUND + 1)), "valid")
    back = np.where((near > SOME[0]) & (near < SOME[1]), snare - near, 0.0)
    return (0.5 * usual(np.minimum(kick, 1)) + 0.5 * usual(change(low, 1)) + 0.75 * usual(change(chord, 1)) + 0.6 * usual(change(chord, 2))
            + 0.3 * usual(np.sqrt(starts)) - BACK_BEAT * back)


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
    t, k = head + t, head_k + k
    first = t[k.index(0)]
    while k[0] != 0 and start < first - 0.05:                      # a pick-up: its bar starts before it
        t.insert(0, t[0] - a)
        k.insert(0, (k[0] - 1) % m)
    return Grid(np.array(t), np.array(k), m, grid.sure, grid.eighths)


# ---- the notes on the beat -------------------------------------------------------------------------------------------

def rhythm(u: np.ndarray, compound: bool) -> np.ndarray:
    """The places in a beat (0 to 1) that the notes of the song use: 4 sixteenths, a swing with its own ratio, or
    triplets. u: the starts of the notes in beats."""
    if compound:
        return np.arange(6) / 6
    f = np.asarray(u) % 1.0
    choices = [np.arange(4) / 4]
    if len(f) >= 32:
        choices.append(np.arange(3) / 3)
        for s in np.arange(0.54, 0.73, 0.01):
            choices += [np.array([0, s]), np.array([0, s / 2, 0.5, 0.5 + s / 2])]
    best = None
    for c in choices:
        d = np.min(np.abs(f[:, None] - np.append(c, 1.0)[None]), 1)
        cost = float(np.mean(np.minimum(d, 0.1))) + 0.004 * len(c) + (0.004 if c is not choices[0] else 0.0) if len(f) else 0
        if best is None or cost < best[0]:
            best = (cost, c)
    return best[1]


def _late(u: np.ndarray, places: np.ndarray, beat_s: float) -> float | None:
    """How late (in beats) all notes of a track are: strings and horns get loud slowly, so the note writer hears them late. None: the notes are nearly
    as far from the places as chance would put them, as in a tremolo."""
    if len(u) < 16:
        return 0.0
    steps, at = np.diff(np.append(places, 1.0)), np.append(places, 1.0)
    far = lambda x: float(np.abs(((u - x) % 1.0)[:, None] - at[None]).min(1).mean())
    late = min(np.arange(-4, 5) * 0.01 / beat_s, key=lambda x: far(x) + LATE_COST * abs(x))
    return late if far(late) <= NO_RHYTHM * float(np.mean(steps ** 2) / np.mean(steps) / 4) else None


def song_rhythm(tracks: list[np.ndarray], compound: bool, beat_s: float) -> np.ndarray:
    """The places in a beat that the band uses (`rhythm`), without the tracks that have no rhythm of the beat. tracks: the starts of their notes"""
    tracks = [u for u in tracks if _late(u, rhythm(u, compound), beat_s) is not None] or tracks
    return rhythm(np.concatenate(tracks) if tracks else np.zeros(0), compound)


def snap(u: np.ndarray, places: np.ndarray, compound: bool) -> np.ndarray:
    """Each start at its exact place. Beats that fit triplets much better get triplets (a fill in a straight song)."""
    def to(c):
        c = np.append(c, 1.0)
        base = np.floor(u)
        k = np.argmin(np.abs((u - base)[:, None] - c[None]), 1)
        return base + c[k]

    out = to(places)
    if compound:
        return out
    # beats with other places than the rest of the song: a straight fill in a swing song, triplets, a roll of 32nd notes
    others = [(to(np.arange(n) / n), at_least) for n, at_least in ((4, 3), (3, 3), (8, 5), (6, 4)) if n != len(places)
              or not np.allclose(places, np.arange(n) / n)]
    beat = np.floor(u + 0.1).astype(int)
    for b in np.unique(beat):
        sel = beat == b
        own, new = float(np.abs(out[sel] - u[sel]).mean()), None
        if own <= 0.03:
            continue
        for v, at_least in others:
            far = float(np.abs(v[sel] - u[sel]).mean())
            if len(np.unique(v[sel])) >= at_least and far < 0.4 * own:
                own, new = far, v
        if new is not None:
            out[sel] = new[sel]
    # a single note far from each place, but exactly on a sixteenth note or a triplet (in a straight song: a triplet or a 32nd note)
    for v, _ in others[:2]:
        sel = (np.abs(out - u) > 0.07) & (np.abs(v - u) < 0.025)
        out[sel] = v[sel]
    return out


def placed(u: np.ndarray, places: np.ndarray, compound: bool, beat_s: float) -> np.ndarray:
    """The starts of the notes of one track (in beats) on their places in the beat. The note writer hears a note some
    ms too early or too late, above all of strings and voices, and a player is not exact too. These notes stay where they are:
    - a note that is far from each place (a grace note, or a rhythm that this grid does not have);
    - one of two notes that come after each other and would then sound at the same moment (a fast run);
    - all notes of a track that does not go with the places at all (a tremolo)."""
    if not len(u):
        return u
    order = np.argsort(u, kind="stable")
    back, u = np.argsort(order, kind="stable"), np.asarray(u, np.float64)[order]
    late = _late(u, places, beat_s)
    if late is None:                                              # a rhythm of its own: triplets over a straight song
        places = rhythm(u, compound)
        late = _late(u, places, beat_s)
    if late is None:
        return u[back]
    u = u - late
    on = snap(u, places, compound)
    off = np.abs(on - u)
    keep = off * beat_s > FAR
    first = 0
    for i in range(1, len(u) + 1):                                # the notes at one place: a chord, or notes that were not together
        if i < len(u) and abs(on[i] - on[first]) < 1e-6:
            continue
        if i - first > 1 and (u[i - 1] - u[first]) * beat_s > CHORD:
            near = first + int(np.argmin(off[first:i]))
            keep[first:i] |= np.abs(u[first:i] - u[near]) * beat_s > CHORD
        first = i
    return np.where(keep, u, on)[back]


def on_the_line(u: np.ndarray, pitch: np.ndarray, lines, beat_s: float) -> np.ndarray:
    """The starts of the notes of one part (in beats), where a note that comes a moment before a bar line is on it: a drummer who is early on beat 1.
    A button starts at the line, so it would lose this note, and play it at its end. Not when the key also starts on the line: two strokes."""
    lines, u = np.asarray(lines, np.float64), np.array(u, np.float64)
    line = lines[np.minimum(np.searchsorted(lines, u + 1e-9), len(lines) - 1)]
    early = line - u
    for k in np.flatnonzero((early > 0) & (early <= EARLY) & (early * beat_s < EARLY_S)):
        if ((pitch == pitch[k]) & (np.abs(u - line[k]) < 0.05)).sum() <= (early[k] < 0.05):       # itself does not count
            u[k] = line[k]
    return u


def tighten(planned, grid: Grid):
    """The parts of the MIDI file (merge.plan) with their notes on the beat (`placed`). A note keeps its length."""
    times, index = grid.times, np.arange(len(grid.times), dtype=np.float64)
    beat = lambda t: np.interp(t, times, index)
    starts = [beat(np.asarray(p.notes, np.float64)[:, 0]) for stem, p, line in planned if line.kept and stem != "vocals" and len(p.notes)]
    if not starts:
        return planned
    beat_s = float(np.median(np.diff(times)))
    places = song_rhythm(starts, grid.eighths, beat_s)
    out = []
    for stem, p, line in planned:
        x = np.asarray(p.notes, np.float64).reshape(-1, 4)
        if line.kept and len(x):
            inside = (x[:, 0] > times[0]) & (x[:, 0] < times[-1])
            on = np.where(inside, np.interp(placed(beat(x[:, 0]), places, grid.eighths, beat_s), index, times), x[:, 0])
            x = one_key_at_a_time(np.column_stack([on, x[:, 1] + on - x[:, 0], x[:, 2:]]))      # a stroke that was written two times is one note
            x = x[np.lexsort((x[:, 2], x[:, 0]))]
            for pitch in np.unique(x[:, 2]):                       # the next note of the same key stops this one
                same = np.flatnonzero(x[:, 2] == pitch)
                x[same[:-1], 1] = np.minimum(x[same[:-1], 1], np.maximum(x[same[1:], 0] - 0.005, x[same[:-1], 0] + 0.02))
            p = replace(p, notes=x)
        out.append((stem, p, line))
    return out
