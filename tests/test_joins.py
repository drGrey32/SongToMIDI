"""SongToMIDI listens to its own joins (joins.py), and chooses the way that sounds best (yamaha._led)."""
import numpy as np
import pytest

from songtomidi import joins as J
from songtomidi import yamaha as Y

BEAT_S = 0.5
KINDS, SOUNDS = {"Chd1": "piano", "Bass": "bass", "Rhy2": "kit"}, {"Chd1": "grand", "Bass": "fingerbass", "Rhy2": "kit"}
GROOVE = np.array([[k / 2, k / 2 + 0.1, key, 90] for k in range(8) for key in ((36, 42) if k % 4 == 0 else (42,))], float)
CHORD = np.array([[b, b + 0.95, p, 90] for b in range(4) for p in (60, 64, 67)], float)


def ends(chord=CHORD, drums=GROOVE, louder=0.0):
    notes = {"Chd1": chord, "Bass": np.array([[b, b + 0.9, 36, 90] for b in range(4)], float), "Rhy2": drums}
    return J.ends(notes, SOUNDS, KINDS, dict.fromkeys(notes, louder - 15.0), np.arange(5) * BEAT_S)


def test_a_bar_that_goes_on_is_a_good_join():
    assert J.bad(ends(), ends(), BEAT_S) == pytest.approx(0, abs=0.05)


@pytest.mark.parametrize("then, what", [
    ({"chord": CHORD[:0]}, "gone"),                                                     # the chords stop suddenly
    ({"louder": 24.0}, "step"),                                                         # the band is much louder
    ({"chord": CHORD + [0, 0, 1, 0]}, "other"),                                         # half a tone higher
])
def test_the_ear_notices_what_is_wrong(then, what):
    good, wrong = J.notice(ends(), ends(), BEAT_S), J.notice(ends(), ends(**then), BEAT_S)
    assert wrong[what] > good[what] + 0.15 * J.LIMITS[what]


def test_a_silent_last_beat_is_a_hole():
    late = lambda x: x[x[:, 0] < 2]
    stops = J.ends({"Chd1": late(CHORD) - [0, 0.5, 0, 0]}, SOUNDS, KINDS, {"Chd1": -15.0}, np.arange(5) * BEAT_S)
    assert J.bad(stops, ends(), BEAT_S) > J.bad(ends(), ends(), BEAT_S) + 0.1


def test_the_app_chooses_the_way_that_sounds_best(monkeypatch):
    """Each intro, break, fill and ending is tried in some ways, and the best one stays."""
    from test_yamaha import raw_of
    raw, _, _ = raw_of()
    raw = {**raw, "sections": [{**s, "over": 0} for s in raw["sections"]]}
    monkeypatch.setattr(Y._Listener, "inside", lambda self, name, at: 0.0)
    monkeypatch.setattr(Y._Listener, "bad", lambda self, a, b, known: 0.0 if self.sections[a]["bars"][0] % 2 or a[0] not in "IB" else 1.0)
    before = {s["name"]: s for s in raw["sections"]}
    after = {s["name"]: s for s in Y._led(raw)["sections"]}
    assert all(after[n]["over"] == 0 for n in after if n.startswith(("Intro", "Break")))                      # equal ways: as the song has it
    assert {n: s["bar"] for n, s in after.items()} == {n: s["bar"] for n, s in before.items()}
    monkeypatch.setattr(Y._Listener, "bad", lambda self, a, b, known: float(self.chords[a][-1] != self.chords["Main A"][-1]))
    after = {s["name"]: s for s in Y._led(raw)["sections"]}
    style = Y._Listener({**raw, "sections": list(after.values())}, {})
    assert all(style.chords[n][-1] == style.chords["Main A"][-1] for n in after if n.startswith("Intro"))
