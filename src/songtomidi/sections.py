"""The parts of a song: intro, verse, chorus, bridge, solo and ending. variations.py makes the buttons of the keyboard from them.

Everything here counts in bars of the beat grid (beats.py), so a part starts and ends exactly on a bar line.

1. `hear` listens to the separated instruments with a network that knows the parts of a song (allin1): where a new part starts, and
   if it is an intro, a verse, a chorus, a bridge, a solo or the end.
2. `parts_of` cuts the song into these parts: the bar lines where a new part is most likely, with parts of 8 or 4 bars where the
   song agrees (dynamic programming over all bars). Without separated instruments, `guess` cuts it into phrases that sound alike.
3. The singer corrects the result (`_edges`): the bars before the first word are the intro.
"""
from __future__ import annotations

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
SINGS = 30                     # velocity of a vocal note: 20 dB under the loud parts of the track (dynamics.py)
EDGE_MAX = 16                  # bars before the first word or after the last one that can be the intro or the ending

# the parts of a song, and the labels of the network (allin1.LABELS) for each
ROLES = {"intro": ("start", "intro"), "verse": ("verse",), "chorus": ("chorus",), "bridge": ("bridge",), "solo": ("inst", "solo"),
         "break": ("break",), "ending": ("outro", "end")}
HEARD_FPS = 100
UNSURE = 0.012                 # a new part starts here or not: the network says both equally often at this value
LENGTHS = ((8, 0.0), (4, 0.3), (2, 1.0), (1, 2.0))    # what the length of a part costs: a multiple of 8 bars, of 4, ...
SHORT = 1.5                    # and a part of less than 4 bars
PART_MAX = 40                  # bars

# ---- 1. the picture of each bar -------------------------------------------------------------------------------------

def look(spec: np.ndarray, grid: Grid) -> np.ndarray:
    """(bars, places in a bar, bands): the sound of each bar from the spectrogram; 128 bands become BANDS."""
    s = np.asarray(spec, np.float64)
    s = s.reshape(len(s), BANDS, -1).mean(2) if s.shape[1] == 128 else s
    total = np.concatenate([np.zeros((1, s.shape[1])), np.cumsum(s, 0)])
    lines, out = grid.bars, []
    index = np.arange(len(grid.times))
    for a, b in pairwise(lines):
        t = np.interp(np.linspace(a, b, grid.meter * SLOTS + 1), index, grid.times)
        f = np.clip(np.round(t * FPS).astype(int), 0, len(s))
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

def hear(files: dict[str, str], device: str, on_piece, sings: bool = True) -> dict | None:
    """What the network hears in the separated instruments {track: path}: {"new": how sure a new part starts at each hundredth of a
    second, "label": the parts (allin1.LABELS), "voice": how loud the vocals are}. None: the song is not separated. sings: False when the Vocals
    track has only what leaked into it: then nobody sings."""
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
            voice = np.sqrt(np.add.reduceat(np.square(x), np.arange(0, len(x), hop)) / hop) if len(x) and sings else np.zeros(1)
        rows.append(allin1.spectrogram(x, rate))
    n = max(len(r) for r in rows)
    spec = np.array([np.pad(r, ((0, n - len(r)), (0, 0))) for r in rows])
    new, label = on_device(lambda d: allin1.listen(spec, d, on_piece), device, "the parts of the song")
    return {"new": new, "label": label, "voice": voice}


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


# ---- 3. the parts with their names ------------------------------------------------------------------------------------------------------

def _match(a: np.ndarray, x: tuple[int, int], y: tuple[int, int]) -> float:
    n = min(x[1] - x[0], y[1] - y[0])
    return float(np.mean([a[x[0] + i, y[0] + i] for i in range(n)]))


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


def choose(spec: np.ndarray, grid: Grid, parts=(), fades: bool = False, heard: dict | None = None) -> list[tuple[int, int, str]]:
    """The parts of a song: [(first bar, bar after the last, role)]. parts: the notes (score.PartIn); heard: `hear`. []: the song has no bar."""
    n = len(grid.bars) - 1
    first, last = _music(parts, grid, n)
    singing = _voice(heard["voice"], grid) if heard else _singing(parts, grid, n)
    if last - first < 1:
        return []
    if heard:
        return _edges(parts_of(*_in_bars(heard, grid), first, last), singing)
    return _edges(guess(alike(look(spec, grid)), first, last, singing, fades), singing)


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


def _music(parts, grid: Grid, n: int) -> tuple[int, int]:
    """The first bar with music in at least half of its beats, and the bar after the one where the last note starts."""
    lines = grid.bars
    on = [np.asarray(p.notes, np.float64)[:, 0] for p in parts if len(p.notes)]
    if not on:
        return 0, n
    u = np.interp(np.concatenate(on), grid.times, np.arange(len(grid.times))) + 0.12
    filled = np.zeros(len(grid.times) + 1, bool)
    filled[np.floor(u).astype(int)] = True
    share = [filled[a:b].mean() for a, b in pairwise(lines)]
    some = [i for i, v in enumerate(share) if v > 0]
    if not some:
        return 0, n
    first = some[0]
    if share[first] < 0.5 and first + 1 < n and share[first + 1] >= 0.5:         # only a pick-up
        first += 1
    last = some[-1] + 1
    return first, last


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
