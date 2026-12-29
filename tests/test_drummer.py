"""One drummer with one groove, and joins that nobody hears (drummer.py, yamaha._cut, yamaha._comes_back). The owner, 2026-12-29: "make the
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


def test_each_bar_of_a_main_has_the_same_groove():
    """The note writer missed a snare in bar 2 and heard a bass drum too much in bar 4. In a loop, each of them comes back in each round."""
    wrong = [h for h in ROCK if h != (3, 38)], [*ROCK, (3.75, 36)]
    x = np.concatenate([kit(*ROCK), kit(*wrong[0], bar=1), kit(*ROCK, bar=2), kit(*wrong[1], bar=3)])
    out = D.one_groove({"Rhy2": x}, kit(*ROCK), 4, 4, PLACES)["Rhy2"]
    assert places(out, 38) == [1, 3, 5, 7, 9, 11, 13, 15] and places(out, 36) == [0, 2, 4, 6, 8, 10, 12, 14]


def test_a_groove_of_two_bars_stays():
    two = [(0, 36), (1, 38), (2.5, 36), (3, 38)], [(0.5, 36), (1, 38), (1.75, 36), (3.5, 38)]
    x = np.concatenate([kit(*two[k % 2], bar=k) for k in range(4)])
    assert np.allclose(D.one_groove({"Rhy2": x}, None, 4, 4, PLACES)["Rhy2"][:, 0], x[:, 0])


def test_a_main_with_a_very_different_bass_drum_gets_the_one_of_the_song():
    other = [(0.5, 36), (1.5, 36), (2.75, 38), (3.5, 36), *((k, 51) for k in range(4))]
    out = D.one_groove({"Rhy2": np.concatenate([kit(*other), kit(*other, bar=1)])}, kit(*ROCK), 2, 4, PLACES)["Rhy2"]
    assert places(out, 36) == [0, 2, 4, 6] and places(out, 38) == [1, 3, 5, 7] and places(out, 51) == list(range(8)) and not places(out, 42)


def test_the_drummer_plays_softly_where_the_song_has_no_drums():
    out = D.one_groove({}, kit(*ROCK), 2, 4, PLACES)["Rhy2"]
    assert places(out, 36) == [0, 2, 4, 6] and not places(out, 38) and out[:, 3].max() == 90 * D.SOFT
    assert D.one_groove({}, None, 2, 4, PLACES) == {}                                    # a song without drums stays without drums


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


def test_the_band_leads_out_of_a_break():
    """It came in out of the silence, 14 dB louder."""
    main = {"Bass": np.array([[0, 1, 36, 90], [3, 4, 43, 90]], float), "Rhy2": kit(*ROCK)}
    stop = {"Bass": np.array([[0, 1, 36, 90]], float)}
    out = Y._comes_back(stop, main, 1, 4)
    assert out["Bass"][:, 0].tolist() == [0, 3] and set(out) == {"Bass"}
    plays = {"Bass": np.array([[0, 1, 36, 90], [2, 4, 38, 90]], float)}
    assert Y._comes_back(plays, main, 1, 4) is plays              # the song has its own way back
