"""The drums of a style where the song has none: the drummer plays on, softly.

The owner, 2026-12-29: "make the transitions sound as one". In all 51 styles of Yamaha keyboards that were measured, the drums play in each Main.
A song often has a verse without drums: as a Main, the drums stopped there and started again with the next button. So a Main or an ending without
drums has the groove of the song itself (`usual_bar`: the bar that its drummer plays the most), soft and with the bass drum and the hi-hat only
(`light`). A Main in which the drummer plays keeps the drums of the song, hit by hit (0.52 gave each Main one bar again and again: the loops were
smoother, but only 71 to 81 % of its hits were in the song at that place, EXPERTS).
"""
from __future__ import annotations

import numpy as np

from . import steps
from .variations import KICKS, SNARES

SLOTS = 4                      # places in a beat
COUNTS = (1.0, 1.0, 0.5)       # how much the bass drum, the snare and the cymbals count for the bar
LEAST_BARS, LEAST_PART = 8, 0.25        # a song has a groove when its drummer plays in so many bars, and in this part of them
SOFT = 0.8                     # how strong the light groove is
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
    out = np.concatenate([x + [k * meter, k * meter, 0, 0] for k in range(bars)])
    return out[out[:, 0] < bars * meter - 0.02]
