"""The same music in other places of the song (repeats.py): the count of the bars, and wrong notes."""
import numpy as np

from songtomidi import beats as B
from songtomidi import repeats as R
from songtomidi.merge import MergeLine, Part
from songtomidi.score import PartIn

BEAT = 0.5
VERSE = ((0, 45, 0.0), (3, 52, 1.0), (4, 50, 2.5), (7, 47, 0.5))             # (beat, pitch, how much longer)


def riff(first: int, beats: int, lift: int = 0) -> np.ndarray:
    """A bass line of two bars, again and again from this beat on"""
    rows = np.array([(first + k + at, first + k + at + 0.5 + more, pitch + lift, 80) for k in range(0, beats, 8) for at, pitch, more in VERSE], float)
    rows = rows[rows[:, 0] < first + beats]
    rows[:, :2] *= BEAT
    return rows


def grid_of(numbers) -> B.Grid:
    return B.Grid(np.arange(len(numbers)) * BEAT, np.asarray(numbers), 4)


def test_the_same_music_has_the_same_count():
    """RWC Genre 42, 43, 78 and 96 (2026-12-28): between two short bars that the song does not have, the count was one or two beats late."""
    beat = np.arange(160)
    late = np.concatenate([np.arange(50) % 4, np.arange(46) % 4, np.arange(64) % 4])
    value = np.where(late == 0, 2.0, -2.0)                                   # the network likes the wrong count
    band = [PartIn("Bass", "bass", False, riff(0, 160), 33)]
    assert np.array_equal(B._same_count(late, value, beat * BEAT, band, 4), beat % 4)
    # a new melody in each piece says nothing: the count stays
    new = np.stack([beat * BEAT, (beat + 1) * BEAT, np.random.default_rng(2).integers(30, 90, 160), np.full(160, 80)], 1).astype(float)
    other = [PartIn("Bass", "bass", False, new, 33)]
    assert np.array_equal(B._same_count(late, 2 * value, beat * BEAT, other, 4), late)
    # a real bar of 2/4: the music after it starts again on beat 1
    real = np.concatenate([np.arange(82) % 4, np.arange(78) % 4])
    band = [PartIn("Bass", "bass", False, np.concatenate([riff(0, 80), riff(82, 78)]), 33)]
    assert np.array_equal(B._same_count(real, np.where(real == 0, 2.0, -2.0), beat * BEAT, band, 4), real)
    assert np.array_equal(B._same_count(beat % 4, value, beat * BEAT, band, 4), beat % 4)             # no short bars: nothing to do


def chords(bars: int) -> np.ndarray:
    return np.array([[at * BEAT, (at + 0.9) * BEAT, pitch, 70] for at in range(4 * bars) for pitch in (60, 64, 67)], float)


def planned_of(*parts: Part):
    return [("guitar", p, MergeLine("guitar", p.name, len(p.notes), True)) for p in parts]


def steady(planned, sure, beats=65):
    parts = [PartIn(line.name, stem, p.is_drum, p.notes, p.program) for stem, p, line in planned]
    belief = {(on, pitch): v / 127 for _, p, _ in planned for on, _, pitch, v in p.notes}
    return R.steady(planned, grid_of(np.arange(beats) % 4), parts, ("guitar",), {**belief, **sure})


def test_a_doubtful_note_that_never_comes_again_is_wrong():
    x = chords(16)
    wrong, loud = np.array([[21.0 * BEAT, 22 * BEAT, 61, 40]]), np.array([[37.0 * BEAT, 38 * BEAT, 66, 125]])
    notes = np.concatenate([x, wrong, loud])
    out = steady(planned_of(Part("guitar", 25, notes[np.argsort(notes[:, 0], kind="stable")])), {})
    stays, gone = out
    assert len(stays[1].notes) == len(x) + 1 == stays[2].notes and 66 in stays[1].notes[:, 2]      # the note writer is sure of the other one
    assert np.array_equal(gone[1].notes, wrong) and gone[2] == MergeLine("guitar", "guitar", 1, False, R.MISSING)


def test_a_second_start_that_nobody_played_goes_on():
    x = chords(16)
    hit = np.flatnonzero((x[:, 0] == 20 * BEAT) & (x[:, 2] == 64))[0]
    x[hit, 1] = 20.5 * BEAT
    again = np.array([[20.5 * BEAT, 20.9 * BEAT, 64, 35]])
    notes = np.concatenate([x, again])
    out = steady(planned_of(Part("guitar", 25, notes[np.argsort(notes[:, 0], kind="stable")])), {})
    held = out[0][1].notes
    assert len(held) == len(x) and held[(held[:, 0] == 20 * BEAT) & (held[:, 2] == 64), 1] == 20.9 * BEAT


def test_a_solo_keeps_its_notes():
    """A solo is new music each time, so the other bars say nothing about it. Without this, a guitar solo lost 45 % of its right notes."""
    rng = np.random.default_rng(1)
    at = np.arange(16, 48, 0.5)
    solo = np.stack([at * BEAT, (at + 0.45) * BEAT, rng.integers(70, 90, len(at)), np.full(len(at), 60)], 1).astype(float)
    planned = planned_of(Part("guitar", 25, chords(16)), Part("lead guitar", 30, solo))
    out = steady(planned, {})
    stays = {line.name: line.notes for _, _, line in out if line.kept}
    assert stays["guitar"] == 192 and stays["lead guitar"] >= 62


def test_a_part_of_wrong_notes_goes_away():
    """Nine doubtful notes that never come again, and three sure ones: no track with three notes."""
    ghosts = np.array([[(16 * k + 2) * BEAT, (16 * k + 3) * BEAT, 81, 25] for k in range(9)] + [[(4 * k + 1) * BEAT, (4 * k + 2) * BEAT, 72, 120]
                      for k in (1, 2, 3)], float)
    ghosts[:9, 2] += np.arange(9)
    out = steady(planned_of(Part("guitar", 25, chords(40)), Part("flute", 73, ghosts[np.argsort(ghosts[:, 0], kind="stable")])), {}, 161)
    assert [(line.name, line.kept, line.reason) for _, _, line in out] == [("guitar", True, ""), ("flute", False, R.MISSING)]


def test_a_song_without_repeats_stays_the_same():
    few = np.array([[k * BEAT, (k + 1) * BEAT, 60 + k, 30] for k in range(8)], float)
    planned = planned_of(Part("guitar", 25, few))
    parts = [PartIn("guitar", "guitar", False, few, 25)]
    assert R.steady(planned, grid_of(np.arange(9) % 4), parts, ("guitar",), {}) is planned
    assert R.steady([], grid_of(np.arange(65) % 4), [], ("guitar",), {}) == []


def test_the_bars_in_which_the_note_writer_is_the_surest():
    sure = {(bar * 4 * BEAT + k, 60.0): v for bar, v in enumerate((0.5, 0.5, 0.9, 0.5)) for k in (0.0, 0.5, 1.0)}
    sure[16 * BEAT, 60.0] = 1.0                                                      # one note says nothing about its bar
    assert R.surer(grid_of(np.arange(21) % 4), sure) == [0.0, 0.0, 0.4, 0.0, 0.0]
    assert R.surer(grid_of(np.arange(21) % 4), {}) == [0.0] * 5


def test_the_conversion_remembers_how_sure_the_note_writer_was():
    """Before the beats are known, the velocities become the level of the track (pipeline._dynamics)."""
    from dataclasses import replace

    from songtomidi import pipeline

    wrong = np.array([[21.0 * BEAT, 22 * BEAT, 61, 40]])
    notes = np.concatenate([chords(16), wrong])
    planned = planned_of(Part("guitar", 25, notes[np.argsort(notes[:, 0], kind="stable")]))
    sure = pipeline._belief(planned)
    assert sure[21.0 * BEAT, 61] == 40 / 127
    level = lambda p: replace(p, notes=np.column_stack([p.notes[:, :3], np.full(len(p.notes), 100.0)]))
    planned = [(stem, level(p), line) for stem, p, line in planned]
    grid = grid_of(np.arange(65) % 4)
    assert pipeline._steady(planned, grid, sure)[0][2].notes == 192
    assert pipeline._steady(planned, grid, None) is planned                          # an error: all notes stay
