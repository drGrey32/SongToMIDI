"""The sections of a song for a Yamaha style: Intro, Main A to D, a Fill In for each, Break and Ending.

Everything here counts in bars of the beat grid (beats.py), so a section starts and ends exactly on a bar line.

1. `hear` listens to the separated instruments with a network that knows the parts of a song (allin1): where a new part starts, and
   if it is an intro, a verse, a chorus, a bridge, a solo or the end.
2. `parts_of` cuts the song into these parts: the bar lines where a new part is most likely, with parts of 8 or 4 bars where the
   song agrees (dynamic programming over all bars). Without separated instruments, `guess` cuts it into phrases that sound alike.
3. `mains` puts the parts with the same name and the same accompaniment together. The verse is first (Main A), then the part
   before the chorus, the chorus, and the bridge or solo.
4. `choose` takes the best 4 or 8 bars of each: from the start of the part, typical for it, and with no drum fill at the end. Each
   Fill In is the bar with the clearest drum fill that leads into its Main.
"""
from __future__ import annotations

from dataclasses import dataclass
from itertools import pairwise

import numpy as np

from .allin1_names import LABELS, TRACKS
from .audio import read_mono
from .beats import FPS, Grid
from .hardware import on_device

SLOTS = 4                      # places in a beat
BANDS = 32                     # frequency bands of the picture of a bar
BAND = 7                       # bars at most this far apart say how alike a phrase is
LENGTH_COST = {8: 0.0, 4: 0.25, 2: 0.75, 1: 1.0}      # a phrase of 8 bars; of 4, 12, 16; of an even number; any other
LENGTH_WEIGHT = 0.5
CHANGE_WEIGHT = 0.1
LONGEST = 32                   # bars in one phrase at most
SAME = 0.75                    # phrases more alike than this are one family always
RELATED = 0.10                 # and never put phrases together that are less alike than this
INSIDE = 0.3                   # what a drum fill, the ending or the break inside a Main costs: a Main repeats, so it comes back each time
CLEAR = 0.02                   # how much a clear start of a phrase counts in the choice of the bars
MAINS = ("Main A", "Main B", "Main C", "Main D")
NAMES = ("Intro 1", "Intro 2", "Intro 3", "Main A", "Main B", "Main C", "Main D", "Fill A", "Fill B", "Fill C", "Fill D",
         "Break", "Ending 1", "Ending 2", "Ending 3")
ONE_BAR = ("Fill A", "Fill B", "Fill C", "Fill D", "Break")
REPEATS = 3                    # a bar is compared with this many of the bars that are most like it
AGREE = 0.1                    # how much the agreement of the notes with these bars counts in the choice of the bars
SINGS = 30                     # velocity of a vocal note: 20 dB under the loud parts of the track (dynamics.py)
EDGE_MAX = 16                  # bars before the first word or after the last one that can be the intro or the ending
EDGE_BARS = 8                  # an intro or ending of a style has no more bars than this: the ones next to the song, or the last ones
RING = 2                       # and up to this many more bars at the end, where the last chord still sounds

# the parts of a song, and the labels of the network (allin1.LABELS) for each
ROLES = {"intro": ("start", "intro"), "verse": ("verse",), "chorus": ("chorus",), "bridge": ("bridge",), "solo": ("inst", "solo"),
         "break": ("break",), "ending": ("outro", "end")}
ORDER = {"verse": 0, "lift": 1, "chorus": 2, "bridge": 3, "solo": 4, "break": 5}      # "lift": the part between verse and chorus
HEARD_FPS = 100
UNSURE = 0.012                 # a new part starts here or not: the network says both equally often at this value
LENGTHS = ((8, 0.0), (4, 0.3), (2, 1.0), (1, 2.0))    # what the length of a part costs: a multiple of 8 bars, of 4, ...
SHORT = 1.5                    # and a part of less than 4 bars
PART_MAX = 40                  # bars
AGAIN = 0.7                    # a second Main with the same name counts this much, a third one this much again
ALIKE = 0.45                   # two parts with the same name are one Main when their accompaniment is more alike than this


@dataclass
class Section:
    name: str
    bar: int                   # first bar (number in the grid)
    bars: int

    def as_dict(self) -> dict:
        return {"name": self.name, "bar": int(self.bar), "bars": int(self.bars)}


# ---- 1. the picture of each bar -------------------------------------------------------------------------------------

def look(spec: np.ndarray, grid: Grid, fps: float = FPS) -> np.ndarray:
    """(bars, places in a bar, bands): the sound of each bar from the spectrogram; 128 bands become BANDS."""
    s = np.asarray(spec, np.float64)
    s = s.reshape(len(s), BANDS, -1).mean(2) if s.shape[1] == 128 else s
    total = np.concatenate([np.zeros((1, s.shape[1])), np.cumsum(s, 0)])
    lines, out = grid.bars, []
    index = np.arange(len(grid.times))
    for a, b in pairwise(lines):
        t = np.interp(np.linspace(a, b, grid.meter * SLOTS + 1), index, grid.times)
        f = np.clip(np.round(t * fps).astype(int), 0, len(s))
        x, y = f[:-1], np.maximum(f[1:], f[:-1] + 1)
        ok = x < len(s)
        row = np.zeros((len(x), s.shape[1]))
        row[ok] = (total[np.minimum(y[ok], len(s))] - total[x[ok]]) / (y[ok] - x[ok])[:, None]
        out.append(row)
    return np.array(out).reshape(len(lines) - 1, grid.meter * SLOTS, s.shape[1])


def alike(bars: np.ndarray) -> np.ndarray:
    """How alike each two bars are, -1 to 1 (compared with the average bar of the song)."""
    x = bars.reshape(len(bars), -1)
    x = x - x.mean(0)
    x = x / (np.linalg.norm(x, axis=1, keepdims=True) + 1e-9)
    return x @ x.T


# ---- 2. the parts of the song: what the network hears ------------------------------------------------------------------

def hear(files: dict[str, str], device: str, on_piece) -> dict | None:
    """What the network hears in the separated instruments {track: path}: {"new": how sure a new part starts at each hundredth of a
    second, "label": the parts (allin1.LABELS), "tracks": the spectrograms of bass, drums and the other instruments, "voice": how loud the
    vocals are}. None: the song is not separated."""
    from . import allin1

    if "drums" not in files or "vocals" not in files:
        return None
    rows, voice = [], None
    for track in TRACKS:
        x, rate = np.zeros(0, np.float32), allin1.RATE
        for path in (p for k, p in files.items() if (k if k in TRACKS else "other") == track):
            y, rate = read_mono(path)
            if len(y) > len(x):
                x = np.pad(x, (0, len(y) - len(x)))
            x[:len(y)] += y
        if track == "vocals":
            hop = max(1, rate // 10)
            voice = np.sqrt(np.add.reduceat(np.square(x), np.arange(0, len(x), hop)) / hop) if len(x) else np.zeros(1)
        rows.append(allin1.spectrogram(x, rate))
    n = max(len(r) for r in rows)
    spec = np.array([np.pad(r, ((0, n - len(r)), (0, 0))) for r in rows])
    new, label = on_device(lambda d: allin1.listen(spec, d, on_piece), device, "the parts of the song")
    return {"new": new, "label": label, "tracks": spec[:3], "voice": voice}


def _in_bars(heard: dict, grid: Grid) -> tuple[np.ndarray, np.ndarray]:
    """(how sure a new part starts at each bar line, how likely each of ROLES is in each bar)."""
    t, beat = grid.times[grid.bars], float(np.median(np.diff(grid.times)))
    at = lambda s: int(np.clip(round(s * HEARD_FPS), 0, len(heard["new"]) - 1))
    most = lambda s, far: float(heard["new"][at(s - far): at(s + far) + 1].max())
    # a part can start with an upbeat, or on beat 3 of a wrong bar: it counts half
    new = np.array([max(most(x, 0.35 * beat), 0.5 * most(x, grid.meter / 2 * beat)) for x in t])
    mix = np.array([[label in labels for label in LABELS] for labels in ROLES.values()], float)
    share = np.array([heard["label"][at(a): max(at(a) + 1, at(b))].mean(0) for a, b in pairwise(t)])
    return new, share @ mix.T


def parts_of(new: np.ndarray, share: np.ndarray, first: int, last: int) -> list[tuple[int, int, str]]:
    """The parts between two bars: [(first bar, bar after the last, role)]."""
    names, n = list(ROLES), last - first
    sums = np.concatenate([np.zeros((1, len(names))), np.cumsum(np.log(share[first:last] + 0.02), 0)])
    start = np.clip(np.log(new[first:last + 1] / UNSURE + 1e-9), -2.5, 3.0)
    best, came = np.full(n + 1, -1e18), [(0, 0)] * (n + 1)
    best[0] = 0
    for j in range(1, n + 1):
        for i in range(max(0, j - PART_MAX), j):
            v, edge = sums[j] - sums[i], i == 0 or j == n
            v[0] -= 4 * (i > 0)                                # an intro is at the start of the song only, an ending at its end
            v[-1] -= 4 * (j < n)
            k = int(np.argmax(v))
            cost = next(c for m, c in LENGTHS if (j - i) % m == 0)
            total = best[i] + v[k] + (start[i] if i else 0.0) - cost * (0.4 if edge else 1.0) - SHORT * (j - i < 4 and not edge)
            if total > best[j]:
                best[j], came[j] = total, (i, k)
    out, j = [], n
    while j > 0:
        i, k = came[j]
        out.append((i + first, j + first, names[k]))
        j = i
    return out[::-1]


# ---- without separated instruments: phrases that sound alike -------------------------------------------------------------

def change(a: np.ndarray) -> np.ndarray:
    """How much the sound changes at each bar line, from the 4 bars before to the 4 bars after it (Foote 2000)."""
    n, k = len(a), 4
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

    unit = max(1e-6, *(block(i, i + 8) for i in range(n - 7)))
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
    cut.reverse()
    return list(pairwise(cut))


# ---- 3. the Mains ------------------------------------------------------------------------------------------------------

def _match(a: np.ndarray, x: tuple[int, int], y: tuple[int, int]) -> float:
    n = min(x[1] - x[0], y[1] - y[0])
    return float(np.mean([a[x[0] + i, y[0] + i] for i in range(n)]))


def families(a: np.ndarray, parts: list[tuple[int, int]], most: int = 4, same: float = SAME) -> list[list[int]]:
    """Groups of phrases (their numbers) that sound alike: phrases more alike than `same` are always together, and there are not
    more than `most` groups when the song agrees."""
    n = len(parts)
    total = np.array([[_match(a, x, y) for y in parts] for x in parts])      # the sum over the phrases of two groups
    size = np.ones(n)
    groups = [[i] for i in range(n)]
    while len(groups) > 1:
        mean = total / np.outer(size, size)
        np.fill_diagonal(mean, -9.0)
        i, j = sorted(np.unravel_index(int(np.argmax(mean)), mean.shape), reverse=True)
        if mean[i, j] < RELATED or (mean[i, j] < same and (len(groups) <= most or most == 1)):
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
    lines = grid.bars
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


def fills(odd: np.ndarray, drums: np.ndarray | None, cut) -> np.ndarray:
    """How sure each bar is a drum fill, 0 to 1: its drums differ from the usual bar of its part (cut), and its second half has more hits
    of the toms and the snare."""
    if drums is None:
        return np.clip((odd - 1.6) / 1.4, 0, 1)
    late = (drums[:, drums.shape[1] // 2:][:, :, [1, 3]] > 0).sum((1, 2)).astype(float)
    more = np.zeros(len(late))
    for x, y, *_ in cut:
        more[x:y] = late[x:y] - np.median(late[x:y])
    return np.clip((odd - 1.0) / 1.2, 0, 1) * np.clip(more / 3, 0, 1)


def agreement(parts, grid: Grid) -> np.ndarray:
    """How well the notes of each bar agree with the other bars of the song that play the same, 0 to 1. A note that the note writer
    heard wrong is usually wrong in one bar only, so bars that agree have fewer wrong notes. The bass counts half, all other instruments
    without the vocals and the drums the other half."""
    n, places = len(grid.bars) - 1, grid.meter * SLOTS
    values = []
    for low in (True, False):
        rows = [np.asarray(p.notes, np.float64)[:, [0, 2]] for p in parts
                if len(p.notes) and not p.is_drum and p.stem != "vocals" and (p.stem == "bass") == low]
        if not rows:
            continue
        x = np.concatenate(rows)
        u = np.interp(x[:, 0], grid.times, np.arange(len(grid.times)), left=-1, right=-1)
        bar = np.searchsorted(grid.bars, u + 0.06, "right") - 1
        at = np.round((u - grid.bars[np.clip(bar, 0, n)]) * SLOTS).astype(int)
        ok = (u >= 0) & (bar >= 0) & (bar < n) & (at >= 0) & (at < places)
        roll = np.zeros((n, places, 128), np.float32)
        roll[bar[ok], at[ok], x[ok, 1].astype(int)] = 1.0
        flat = roll.reshape(n, -1)
        near = np.maximum(roll, np.maximum(np.roll(roll, 1, 1), np.roll(roll, -1, 1))).reshape(n, -1)       # one sixteenth beside it is the same
        found = flat @ near.T / np.maximum(flat.sum(1, keepdims=True), 1.0)       # the part of the notes of a bar that another bar has
        both = np.minimum(found, found.T)
        np.fill_diagonal(both, 0.0)
        values.append(np.where(flat.sum(1) > 0, np.sort(both, 1)[:, -REPEATS:].mean(1), 0.0))
    return np.mean(values, 0) if values else np.zeros(n)


def _window(a, odd, spans, chord_bars, new, whole, bad, agree) -> tuple[int, int]:
    """The best bars of a family to repeat: (first bar, 4 or 8). bad: 0 to 1, bars that must not repeat (a fill, the ending).
    agree: `agreement`."""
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
                v -= INSIDE * float(min(2.0, bad[w].sum()))
                v += AGREE * float(agree[w].mean())
                v += CLEAR * float(new[at]) if at == x else 0.0                    # a clear start of a phrase
                v -= 0.03 * (at - x) / 4                                           # the start of the phrase, not its middle
                if length == 8:
                    same = chord_bars is not None and chord_bars[at:at + 4] == chord_bars[at + 4:at + 8]
                    v += -0.06 if same else 0.08                                   # 8 bars only when the chords need them
                if v > best[0]:
                    best = (v, at, length)
    return best[1], best[2]


def guess(a: np.ndarray, first: int, last: int, singing, fades: bool) -> list[tuple[int, int, str]]:
    """The parts of a song that was not separated: phrases that sound alike. The bars before the singer are the intro, the last
    phrase is the ending, and the loudest family is not known: all others are a "verse"."""
    cut = [(x + first, y + first) for x, y in phrases(a[first:last, first:last])]
    if len(cut) < 2:
        return [(x, y, "verse") for x, y in cut]
    start = _after_intro(cut, singing, a)
    out = [(x, y, "intro" if i < start else "verse") for i, (x, y) in enumerate(cut)]
    sings = singing is not None and singing[cut[-1][0]:cut[-1][1]].mean() > 0.5
    if len(cut) - start > 2 and not fades and not sings:
        out[-1] = (*cut[-1], "ending")
    return out


def mains(a: np.ndarray, body: list[tuple[int, int, str]], loud: np.ndarray, known: bool = True) -> list[dict]:
    """The Mains of a style: [{"role", "spans"}], at most 4, the verse first. known: the names of the parts are known."""
    groups: list[dict] = []
    for role in dict.fromkeys(r for _, _, r in body):
        spans = [(x, y) for x, y, r in body if r == role]
        for g in families(a, spans, 1 if known else len(MAINS), ALIKE if known else SAME):
            groups.append({"role": role, "spans": sorted(spans[i] for i in g)})
    size = lambda g: sum(y - x for x, y in g["spans"])
    near = lambda g, h: float(np.mean([_match(a, x, y) for x in g["spans"] for y in h["spans"]]))
    out: list[dict] = []
    for role in ("verse", "chorus"):
        mine = [g for g in groups if g["role"] == role]
        if mine and known:
            out.append(max(mine, key=size))
    while len(out) < len(MAINS):
        rest = [g for g in groups if not any(g is h for h in out)]
        if not rest:
            break
        # long parts that sound new, and first a role that the style does not have yet
        value = lambda g: size(g) * (1.1 - max([near(g, h) for h in out], default=0.0)) * AGAIN ** sum(h["role"] == g["role"] for h in out)
        out.append(max(rest, key=value))
    # a verse that always goes to the chorus, next to another verse: the lift
    verses, chorus = [g for g in out if g["role"] == "verse"], {x for x, _, r in body if r == "chorus"}
    if known and len(verses) > 1:
        lift = [g for g in verses if np.mean([y in chorus for _, y in g["spans"]]) >= 0.6]
        if 0 < len(lift) < len(verses):
            for g in lift:
                g["role"] = "lift"
    level = lambda g: float(np.mean(np.concatenate([loud[x:y] for x, y in g["spans"]])))
    return sorted(out, key=lambda g: (ORDER[g["role"]] if known else 0, level(g)))


def fill(odd: np.ndarray, drums: np.ndarray | None, whole: np.ndarray, spans, taken, repeats) -> int | None:
    """The bar with the clearest drum fill that leads into a Main. spans: the parts of the Main; taken: the bars of the other fills;
    repeats: the bars of the Mains."""
    n = len(odd)
    hits = drums.sum((1, 2)) if drums is not None else np.ones(n)
    usual = max(float(np.median(hits[hits > 0])) if (hits > 0).any() else 0.0, 1e-6)
    best: tuple[float, int] | None = None
    for x, y in spans:
        # the bar before the part starts, and the last bar of each 4 inside it
        for f, first in [(x - 1, True)] + [(k - 1, False) for k in range(x + 4, y, 4)]:
            if f < 0 or not whole[f]:
                continue
            v = min(float(odd[f]), 6.0) + (1.5 if first else 0.5 if (f + 1 - x) % 8 == 0 else 0.0)
            if drums is not None:
                late = drums[f, drums.shape[1] // 2:]
                v += min(1.5, 0.4 * float((late[:, 3] > 0).sum() + (late[:, 1] > 0).sum()))       # toms and snare in the second half
                v -= 3.0 * max(0.0, 0.6 - float(hits[f]) / usual)                                # a silent bar is no fill
            v -= 2.0 * (f in taken) + 1.5 * (f in repeats)
            if best is None or v > best[0]:
                best = (v, f)
    return best[1] if best else None


def choose(spec: np.ndarray, grid: Grid, parts=(), chords=None, fades: bool = False, heard: dict | None = None) -> dict:
    """The sections and the parts of a song. parts: the notes (score.PartIn); chords: one for each beat; heard: `hear`.
    -> {"sections": [...], "phrases": [[first bar, bar after the last, letter, "intro" or "ending", role, the best bars of this part to
    repeat: first bar, how many, the bar of its fill]], "roles": {Main: role}}"""
    lines = grid.bars
    n = len(lines) - 1
    bars = look(np.concatenate(list(heard["tracks"]), 1), grid, HEARD_FPS) if heard else look(spec, grid)
    a = alike(bars)
    first, last, ring = _music(parts, grid, n)
    singing = _voice(heard["voice"], grid) if heard else _singing(parts, grid, n)
    if last - first < 1:
        return {"sections": [], "phrases": [], "roles": {}}
    cut = parts_of(*_in_bars(heard, grid), first, last) if heard else guess(a, first, last, singing, fades)
    cut = _edges(cut, singing)
    whole = np.diff(lines) == grid.meter                       # not a 2/4 bar in a 4/4 song
    loud, new = bars.mean((1, 2)), change(a)
    chord_bars = None
    if chords:
        chord_bars = [tuple(chords[i] for i in range(lines[b], lines[b + 1]) if i < len(chords)) for b in range(n)]
    inside = [c for c in cut if c[2] not in ("intro", "ending")]
    body = [c for c in inside if c[1] - c[0] >= 4] or inside or [max(cut, key=lambda c: c[1] - c[0])]
    body = [(x, y, r if r in ORDER else "verse") for x, y, r in body]
    groups = mains(a, body, loud, heard is not None)
    drums = drums_of(parts, grid)
    odd = oddness(drums if drums is not None else bars, [[(x, y)] for x, y, _ in cut])

    out: list[Section] = []
    x, y = _ending(cut, first, last, loud, fades)
    y = min(n, y + (0 if fades else ring))
    bad = fills(odd, drums, cut)
    bad[x:y] = 1.0
    letter: dict[tuple[int, int], str] = {}
    taken: set[int] = set()
    agree = agreement(parts, grid)
    windows = [_window(a, odd, g["spans"], chord_bars, new, whole, bad, agree) for g in groups]
    repeats = {b for at, length in windows for b in range(at, at + length)}
    for name, g, (at, length) in zip(MAINS, groups, windows):
        out.append(Section(name, at, length))
        letter.update(dict.fromkeys(g["spans"], name[-1]))
        f = fill(odd, drums, whole, g["spans"], taken, repeats)
        if f is None:
            f = max((y - 1 for _, y in g["spans"]), key=lambda e: odd[e])
        taken.add(f)
        out.append(Section("Fill " + name[-1], f, 1))
    stop = _break(drums, whole, [g["spans"] for g in groups], taken | repeats)
    if stop is not None:
        out.append(Section("Break", stop, 1))
    out.append(Section("Ending 1", x, y - x))
    start = _intro(cut, repeats)
    if start:
        out.append(Section("Intro 1", start[0], start[1] - start[0]))
    order = {k: i for i, k in enumerate(NAMES)}
    out.sort(key=lambda s: order[s.name])
    spans = []
    for x, y, role in cut:
        tag = {"intro": "intro", "ending": "ending"}.get(role) or letter.get((x, y))
        if tag is None:                                        # a part with no Main of its own: the one with this name that is most alike
            same = [i for i, g in enumerate(groups) if g["role"] == role] or list(range(len(groups)))
            tag = MAINS[max(same, key=lambda i: np.mean([_match(a, (x, y), s) for s in groups[i]["spans"]]))][-1]
        # the best bars of this part to repeat, and the fill that leads into it: when the user puts this part on another button
        at, length = _window(a, odd, [(x, y)], chord_bars, new, whole, bad, agree)
        own = fill(odd, drums, whole, [(x, y)], set(), set(range(at, at + length)))
        spans.append([int(x), int(y), tag, role, int(at), int(length), int(own if own is not None else max(0, x - 1))])
    roles = {name: g["role"] for name, g in zip(MAINS, groups)} if heard else {}
    return {"sections": [s.as_dict() for s in out], "phrases": spans, "roles": roles}


def _intro(cut, repeats: set[int]) -> tuple[int, int] | None:
    """The bars of the intro: (first bar, bar after the last). A song that starts with the singer: the bars without a voice that
    lead to a part with one, as a band plays it on a stage. None: there are no such bars."""
    before = [c for c in cut if c[2] == "intro"]
    if before:
        x, y = before[0][0], before[-1][1]
        return max(x, y - EDGE_BARS), y
    found = [(x, y, after) for (x, y, role), (_, _, after) in pairwise(cut) if role == "solo" and after in ("verse", "chorus") and y - x >= 4]
    if not found:
        return None
    own = lambda c: any(b in repeats for b in range(max(c[0], c[1] - EDGE_BARS), c[1]))
    x, y, _ = min(found, key=lambda c: (own(c), c[2] != "verse", c[0]))        # bars that no Main has, and before a verse
    return max(x, y - EDGE_BARS), y


def _ending(cut, first: int, last: int, loud: np.ndarray, fades: bool) -> tuple[int, int]:
    """The bars of the ending: (first bar, bar after the last)."""
    after = [c for c in cut if c[2] == "ending"]
    x, y = (after[0][0], after[-1][1]) if after else (max(first, last - 4), last)
    if fades:                                                  # the last bars that are not almost silent
        heard = np.flatnonzero(loud[first:last] > 0.5 * float(np.median(loud[first:last]))) + first
        y = int(heard[-1]) + 1 if len(heard) else y
        return max(first, min(x, y - 4), y - 8), y
    if y - x > EDGE_BARS:                                      # the last bars, from the start of a phrase of 4 bars
        return y - EDGE_BARS + (x - y) % 4, y
    if y - x < 2:                                              # only the last chord: with the bars that lead to it
        return max(first, y - 4), y
    return x, y


def _edges(cut: list[tuple[int, int, str]], singing) -> list[tuple[int, int, str]]:
    """Corrects the parts with the singer: the bars before the first voice are the intro, the bars after the last voice are the
    ending, and a verse or chorus without a voice is an instrumental part."""
    cut = list(cut)
    if singing is not None and singing.any():
        for i, (x, y, role) in enumerate(cut):
            if role in ("verse", "chorus", "bridge") and singing[x:y].mean() < 0.25:
                cut[i] = (x, y, "solo")
        sings = [bool(singing[x:y].mean() >= 0.25) for x, y, _ in cut]
        first, start = next((i for i, v in enumerate(sings) if v), 0), cut[0][0]
        if first and cut[first][0] - start <= EDGE_MAX:
            cut[:first] = [(x, y, "intro") for x, y, _ in cut[:first]]
        end = len(sings) - next((i for i, v in enumerate(reversed(sings)) if v), 0)
        if end < len(cut) and cut[-1][1] - cut[end][0] <= EDGE_MAX:
            cut[end:] = [(x, y, "ending") for x, y, _ in cut[end:]]
        # the singer comes some bars after the start of the first part, or stops before the end of the last one
        x, y, role = cut[first]
        voice = x + int(np.argmax(singing[x:y]))
        if voice - x >= 2 and y - voice >= 4 and voice - start <= EDGE_MAX and role != "intro" and all(c[2] == "intro" for c in cut[:first]):
            cut[first: first + 1] = [(x, voice, "intro"), (voice, y, role)]
        x, y, role = cut[-1]
        stop = y - int(np.argmax(singing[x:y][::-1])) if singing[x:y].any() else y
        if role != "ending" and y - stop >= 2 and stop - x >= 4:
            cut[-1:] = [(x, stop, role), (stop, y, "ending")]
    # an intro or an ending in the middle is a part without a name: like a solo
    start = next((i for i, c in enumerate(cut) if c[2] != "intro"), len(cut))
    end = len(cut) - next((i for i, c in enumerate(reversed(cut)) if c[2] != "ending"), len(cut))
    return [(x, y, "solo") if start <= i < end and role in ("intro", "ending") else (x, y, role) for i, (x, y, role) in enumerate(cut)]


def _voice(level: np.ndarray, grid: Grid) -> np.ndarray:
    """In which bars the singer sings: the vocals are less than 20 dB under their loud parts (level: 10 values for each second)."""
    t, x = grid.times[grid.bars], np.asarray(level, np.float64)
    loud = float(np.percentile(x, 95)) if len(x) else 0.0
    if loud < 0.003:
        return np.zeros(len(t) - 1, bool)
    f = np.clip(np.round(t * 10).astype(int), 0, len(x))
    return np.array([len(x[p:q]) > 0 and float((x[p:q] > 0.1 * loud).mean()) >= 0.4 for p, q in pairwise(f)])


def _music(parts, grid: Grid, n: int) -> tuple[int, int, int]:
    """The first bar with music in at least half of its beats, the bar after the one where the last note starts, and in how many more
    bars the last chord still sounds."""
    lines = grid.bars
    on = [np.asarray(p.notes, np.float64)[:, 0] for p in parts if len(p.notes)]
    if not on:
        return 0, n, 0
    u = np.interp(np.concatenate(on), grid.times, np.arange(len(grid.times))) + 0.12
    filled = np.zeros(len(grid.times) + 1, bool)
    filled[np.floor(u).astype(int)] = True
    share = [filled[a:b].mean() for a, b in pairwise(lines)]
    some = [i for i, v in enumerate(share) if v > 0]
    if not some:
        return 0, n, 0
    first = some[0]
    if share[first] < 0.5 and first + 1 < n and share[first + 1] >= 0.5:         # only a pick-up
        first += 1
    last = some[-1] + 1
    ends = [float(np.max(np.asarray(p.notes, np.float64)[:, 1])) for p in parts if len(p.notes) and not p.is_drum and p.stem != "vocals"]
    end = float(np.interp(max(ends, default=0.0), grid.times, np.arange(len(grid.times))))
    ring = int(np.searchsorted(lines, end - 0.5, "left")) - last                # less than half a beat in a new bar is no bar
    return first, last, max(0, min(RING, ring))


def _singing(parts, grid: Grid, n: int) -> np.ndarray | None:
    """Which bars have vocals; None: the song has no separate vocals."""
    v = [np.asarray(p.notes, np.float64) for p in parts if p.stem == "vocals" and len(p.notes)]
    if not v:
        return None
    v = np.concatenate(v)
    if v.shape[1] > 3:                       # quiet notes in the Vocals track are other instruments that leaked in
        v = v[v[:, 3] >= SINGS]
    lines, out = grid.bars, np.zeros(n, bool)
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
    """A bar inside the song where the drums stop, and start again in the next bar."""
    if drums is None:
        return None
    hits = (drums > 0).sum((1, 2)).astype(float)
    usual = float(np.median(hits[hits > 0])) if np.any(hits > 0) else 0.0
    if usual < 4:
        return None
    inside = [b for g in fams for x, y in g for b in range(x + 1, min(y, len(hits) - 1))]
    found = [b for b in inside if whole[b] and b not in taken and hits[b] <= 0.35 * usual and min(hits[b - 1], hits[b + 1]) >= 0.7 * usual]
    return min(found, key=lambda b: hits[b]) if found else None
