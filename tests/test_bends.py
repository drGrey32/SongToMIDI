"""The bends of a guitar in the MIDI file (bends.py)."""
import numpy as np

from songtomidi import bends as B
from songtomidi.singer import Voice

STEP = 0.016


class Ear(B.Ear):
    """What the meter hears: pieces of (from s, to s, pitch at the start, pitch at the end), and a tone with this pitch. key: another tone, louder."""
    def __init__(self, *pieces, key=None):
        n = int(max(p[1] for p in pieces) / STEP) + 10
        pitch, sings = np.full(n, 10.0), np.zeros(n, bool)
        for a, b, low, high in pieces:
            i = np.arange(round(a / STEP), round(b / STEP))
            pitch[i], sings[i] = np.linspace(low, high, len(i)), True
        self.voice, self.rate = Voice(pitch, sings, STEP), 16000
        self.sound = self.tone(np.interp(np.arange(int(n * STEP * 16000)) / 16000, (np.arange(n) + 0.5) * STEP, pitch))
        if key:
            self.sound = 0.1 * self.sound + self.tone(np.full(len(self.sound), float(key)))

    def tone(self, pitch):
        turn = 2 * np.pi * np.cumsum(440 * 2 ** ((pitch - 69) / 12)) / self.rate
        return sum(np.sin(h * turn) / h for h in range(1, 7))


def at(events, t):
    """How far the notes are bent at this time, in semitones."""
    return next((v for when, v in reversed(events) if when <= t), 0) / B.FULL * B.RANGE


def test_a_bent_string_gives_a_bend_and_the_next_note_starts_on_its_key():
    notes = np.array([[0.0, 1.0, 64, 90], [1.0, 2.0, 67, 90]])
    events = B.curve(notes, notes, Ear((0, 0.3, 64, 64), (0.3, 0.5, 64, 66), (0.5, 1.0, 66, 66), (1.0, 2.0, 67, 67)))
    assert at(events, 0.2) == 0 and 0.5 < at(events, 0.4) < 1.5 and abs(at(events, 0.9) - 2) < 0.05
    assert at(events, 1.0) == 0 == at(events, 1.9)
    assert events == sorted(events) and all(abs(v) <= B.FULL for _, v in events)


def test_a_plain_note_a_guitar_that_is_out_of_tune_and_a_chord_have_no_bend():
    notes = np.array([[i, i + 0.9, 60 + i, 90] for i in range(4)], np.float64)
    assert B.curve(notes, notes, Ear(*((i, i + 0.9, 60 + i, 60 + i) for i in range(4)))) == []
    assert B.curve(notes, notes, Ear(*((i, i + 0.9, 60.45 + i, 60.45 + i) for i in range(4)))) == []
    chord = np.array([[0, 1, 64, 90], [0, 1, 67, 90]], np.float64)           # a bend would move both notes
    assert B.curve(chord, chord, Ear((0, 0.3, 64, 64), (0.3, 1.0, 64, 66))) == []


def test_the_note_before_and_another_instrument_are_no_bend():
    notes = np.array([[0.0, 0.5, 62, 90], [0.5, 1.0, 64, 90], [1.0, 1.5, 65, 90]])
    late = Ear((0, 0.54, 62, 62), (0.54, 1.04, 64, 64), (1.04, 1.5, 65, 65))                # the meter hears each note 40 ms too late
    assert B.curve(notes, notes, late) == []
    assert B.curve(notes, notes, Ear((0, 1.5, 76, 79))) == []                               # the voice in the track of the guitar
    assert B.curve(notes, notes, Ear((0, 0.1, 62, 64))) == []


def test_the_recording_must_confirm_a_bend():
    """The meter follows another tone near the key, and the key itself sounds on: nobody bent the string."""
    notes, path = np.array([[0.0, 1.0, 64, 90]]), ((0, 0.3, 64, 64), (0.3, 0.5, 64, 66), (0.5, 1.0, 66, 66))
    assert B.curve(notes, notes, Ear(*path)) and B.curve(notes, notes, Ear(*path, key=64)) == []


def test_a_bend_moves_with_its_note_to_the_beat():
    heard = np.array([[1.03, 1.9, 64, 90]])
    written = heard - [[0.03, 0.03, 0, 0]]
    v = Ear((1.03, 1.4, 64, 64), (1.4, 1.5, 64, 65), (1.5, 1.9, 65, 65))
    a, b = B.curve(heard, heard, v), B.curve(heard, written, v)
    assert a and [x for _, x in a] == [x for _, x in b] and np.allclose([t for t, _ in a], [t + 0.03 for t, _ in b])
