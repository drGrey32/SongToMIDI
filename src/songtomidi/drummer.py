"""One drummer plays one groove: the same bar again and again in a Main, and nearly the same one in all Mains.

The owner, 2026-12-29: "make the transitions sound as one … the stitching sounds so bad … even on loops". Measured with 51 styles of Yamaha keyboards
(EXPERTS, The joins): when a Main starts again, its bass drum plays 84 % of the same places as in the bar before, its snare 81 % and its hi-hat 94 %.
In the Mains of SongToMIDI it was 45 to 74 %, 41 to 73 % and 66 to 80 %: the note writer misses hits and hears others, and a drummer changes a little
in each bar. In the song nobody hears that. In a loop, and at each change, it sounds as if another drummer sits down. So:

- `one_groove`: a Main has the bar (or the two bars) of its own that is the most like its others, again and again. Each hit is one of the song;
- `usual_bar`: the bar that the drummer of the song plays the most. A Main with a very different bass drum and snare gets the ones of this bar;
- a Main in which the drummer does not play has this groove too, soft and with the bass drum and the hi-hat only: in the real styles the drums never
  start or stop between two parts.
"""
from __future__ import annotations

import numpy as np

from . import steps
from .variations import KICKS, SNARES

SLOTS = 4                      # places in a beat
COUNTS = (1.0, 1.0, 0.5)       # how much the bass drum, the snare and the cymbals count for the bar
FEW = 0.6                      # a bar with less than this part of the usual hits is a hole of the note writer, not the groove
TWO = 0.15                     # the groove has two bars when each second bar is so much more alike than the next one
SAME = 0.5                     # the bass drum and the snare of a Main are the groove of the song when they are so much alike
LEAST_BARS, LEAST_PART = 8, 0.25        # a song has a groove when its drummer plays in so many bars, and in this part of them
SOFT = 0.8                     # how strong the light groove is in a Main without drums
KIT = "Rhy2"


def _pictures(kit: np.ndarray, bars: int, meter: int) -> np.ndarray:
    """(bars, 3, places): where the bass drum, the snare and the cymbals play. kit: rows (start in beats, end, key, velocity)"""
    out = np.zeros((bars, 3, meter * SLOTS), bool)
    at = np.round(kit[:, 0] * SLOTS).astype(int)
    kind = np.where(np.isin(kit[:, 2], KICKS), 0, np.where(np.isin(kit[:, 2], SNARES), 1, np.where(np.isin(kit[:, 2], steps.KEEPERS), 2, 3)))
    ok = (at >= 0) & (at < bars * meter * SLOTS) & (kind < 3)
    out[at[ok] // (meter * SLOTS), kind[ok], at[ok] % (meter * SLOTS)] = True
    return out


def _alike(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """(bars of a, bars of b): how much two bars have the same hits, 0 to 1. A kind of drum that neither of them has does not count."""
    x, y = a.astype(np.float32), b.astype(np.float32)
    both = np.einsum("ikp,jkp->ijk", x, y)
    all_ = x.sum(2)[:, None] + y.sum(2)[None] - both
    counts = np.asarray(COUNTS[: x.shape[1]], np.float32) * (all_ > 0)
    return (counts * both / np.maximum(all_, 1)).sum(2) / np.maximum(counts.sum(2), 1e-6)


def _typical(kit: np.ndarray, bars: int, meter: int) -> tuple[int, int]:
    """(the first bar of the groove, 1 or 2 bars)"""
    x = _pictures(kit, bars, meter)
    hits = x.sum((1, 2))
    same = _alike(x, x)
    able = hits >= FEW * np.median(hits)
    if bars >= 4:
        near = lambda k, far: same[k, k + far if k + far < bars else k - far]
        if np.mean([near(k, 2) - near(k, 1) for k in range(bars)]) > TWO:
            whole = [(same[a, ::2].mean() + same[a + 1, 1::2].mean()) * (able[a] and able[a + 1]) for a in range(0, bars - 1, 2)]
            return 2 * int(np.argmax(whole)), 2
    return int(np.argmax(same.mean(1) * able)), 1


def usual_bar(kit: np.ndarray | None, lines, meter: int) -> int | None:
    """The bar of the song with the groove that its drummer plays the most. None: nobody plays the drums, or only in a small part of the song.
    kit: rows (start in beats of the song, end, key, velocity); lines: the beats where the bars start"""
    if kit is None or not len(kit):
        return None
    lines = np.asarray(lines)
    bar = np.searchsorted(lines, kit[:, 0] + 0.06, "right") - 1
    ok = (bar >= 0) & (bar < len(lines) - 1)
    ok[ok] &= np.diff(lines)[bar[ok]] == meter                      # no short bar
    rows = kit[ok].copy()
    rows[:, 0] += bar[ok] * meter - lines[bar[ok]]
    x = _pictures(rows, len(lines) - 1, meter)
    plays = np.flatnonzero(x[:, 0].any(1) & x[:, 1].any(1))
    if len(plays) < max(LEAST_BARS, LEAST_PART * (len(lines) - 1)):
        return None
    return int(plays[np.argmax(_alike(x[plays], x[plays]).mean(1))])


def light(groove: np.ndarray, bars: int, meter: int, places) -> np.ndarray:
    """The groove of the song (one bar), soft, with its bass drum and one cymbal only, for so many bars"""
    x = steps.lighter(groove, 1, meter, places).copy()
    x[:, 3] = np.maximum(1, x[:, 3] * SOFT)
    return again(x, 1, bars, meter)


def again(x: np.ndarray, size: int, bars: int, meter: int) -> np.ndarray:
    """The first `size` bars again and again, for so many bars"""
    out = np.concatenate([x + [k * meter, k * meter, 0, 0] for k in range(0, bars, size)]) if len(x) else x
    return out[out[:, 0] < bars * meter - 0.02]


def one_groove(drums: dict[str, np.ndarray], usual: np.ndarray | None, bars: int, meter: int, places) -> dict[str, np.ndarray]:
    """The drums of a Main. drums: {part: its rows in these bars}; usual: the bar of `usual_bar` as rows, None when the song has no groove"""
    out = {}
    for part, x in drums.items():
        first, size = _typical(x, bars, meter)
        mine = x[(x[:, 0] >= first * meter - 0.02) & (x[:, 0] < (first + size) * meter - 0.02)] - [first * meter, first * meter, 0, 0]
        if part == KIT and usual is not None and len(usual):
            mine, size = _of_the_song(mine, usual, size, meter)
        out[part] = again(mine, size, bars, meter)
    if KIT not in out and usual is not None and len(usual):
        out[KIT] = light(usual, bars, meter, places)
    return {p: x for p, x in out.items() if len(x)}


def _of_the_song(mine: np.ndarray, usual: np.ndarray, size: int, meter: int) -> tuple[np.ndarray, int]:
    """The groove of a Main with the bass drum and the snare of the song when its own ones are very different: (rows, how many bars)"""
    a, b = _pictures(mine, size, meter)[:, :2], _pictures(usual, 1, meter)[:, :2]
    if not a.any() or _alike(a, b).mean() >= SAME:                  # a hi-hat alone stays
        return mine, size
    beat = lambda x: np.isin(x[:, 2], (*KICKS, *SNARES))
    here = again(usual[beat(usual)], 1, size, meter)
    here[:, 3] = np.clip(here[:, 3] * np.median(mine[beat(mine), 3]) / max(1.0, np.median(usual[beat(usual), 3])), 1, 127)
    out = np.concatenate([mine[~beat(mine)], here])
    return out[np.lexsort((out[:, 2], out[:, 0]))], size
