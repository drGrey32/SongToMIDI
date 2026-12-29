"""The drums where the song has none, and joins that nobody hears (drummer.py, joins.py, yamaha._cut, yamaha._led). The owner, 2026-12-29: "make the
transitions sound as one … the stitching sounds so bad … even on loops"."""
import numpy as np
import pytest

from songtomidi import drummer as D
from songtomidi import yamaha as Y

PLACES = [0.0, 0.25, 0.5, 0.75]


def kit(*hits, bar=0):
    """hits: (beat, key)"""
    return np.array([[4 * bar + at, 4 * bar + at + 0.1, key, 90] for at, key in hits], float)


ROCK = [(0, 36), (1, 38), (2, 36), (3, 38), *((k / 2, 42) for k in range(8))]


def places(x, key):
    return sorted(round(float(a), 2) for a, _, k, _ in x if k == key)


def test_the_drummer_plays_softly_where_the_song_has_no_drums():
    out = D.light(kit(*ROCK), 2, 4, PLACES)
    assert places(out, 36) == [0, 2, 4, 6] and not places(out, 38) and out[:, 3].max() == 90 * D.SOFT


def test_the_usual_bar_of_the_song():
    lines = [4 * k for k in range(13)]
    most = np.concatenate([kit(*(ROCK if k not in (3, 7) else ROCK[:3]), bar=k) for k in range(12)])
    assert D.usual_bar(most, lines, 4) not in (None, 3, 7)
    assert D.usual_bar(most[most[:, 0] < 12], lines, 4) is None and D.usual_bar(None, lines, 4) is None


def test_a_strike_for_the_next_bar_belongs_to_beat_1():
    """A band often plays the next chord half a beat before the bar line. The loop had this strike of another bar at its end, cut off, and
    its own beat 1
    was missing or soft."""
    rows = [(0.0, 3.4, 60, 90), (3.5, 7.4, 62, 90), (7.5, 11.0, 65, 90), (11.5, 15.0, 67, 90)]
    out = Y._cut(rows, 4, 8, False, True)
    assert out == [(0.0, pytest.approx(4.0), 62, 90)]             # its own chord on beat 1 as strong as it was, until the end, and not the next one
    again = [(0.0, 3.9, 60, 90), (4.0, 7.4, 62, 90), (7.5, 7.9, 64, 90)]
    assert [(x, p) for x, _, p, _ in Y._cut(again, 4, 8, False, True)] == [(0.0, 62), (3.5, 64)]        # a note that ends there is of this bar
    assert Y._cut([(4.09, 5, 60, 90), (4.1, 5, 64, 90)], 4, 8, False)[0][0] == 0.0       # Desperado: Main A started 80 ms late


def test_the_band_of_the_main_leads_out_of_a_break():
    """It came in out of the silence, 14 dB louder. The last beats can be the ones of the Main; the drums keep their fill."""
    main = {"Bass": np.array([[0, 1, 36, 90], [3, 4, 43, 90]], float), "Rhy2": kit(*ROCK)}
    stop = {"Bass": np.array([[0, 3.8, 36, 90]], float), "Rhy2": kit((3.5, 38))}
    out = Y._taken_over(stop, main, 1, 4, 1)
    assert out["Bass"].tolist() == [[0, 3, 36, 90], [3, 4, 43, 90]] and np.array_equal(out["Rhy2"], stop["Rhy2"])
    assert Y._taken_over(stop, main, 1, 4, 0) is stop
