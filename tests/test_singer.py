"""The notes of a singer from the pitch of the voice (singer.py, swiftf0)."""
import numpy as np
import pytest

from songtomidi import singer as S
from songtomidi.merge import Part, plan

STEP = 0.016


def voice(*held, seconds=4.0, tuning=0.0, wobble=0.3):
    """The network hears these notes: (start, end, key). Between them, nobody sings."""
    n = round(seconds / STEP)
    pitch, sings, t = np.full(n, 40.0), np.zeros(n, bool), np.arange(n) * STEP
    for a, b, key in held:
        here = (t >= a) & (t < b)
        pitch[here], sings[here] = key + tuning + wobble * np.sin(2 * np.pi * 5.5 * t[here]), True
    return S.Voice(pitch, sings, STEP)


def rows(notes):
    return [(round(float(a), 1), round(float(b), 1), int(p)) for a, b, p, _ in notes]


def test_one_note_at_a_time():
    """A guitar leaked into the Vocals track: the note writer wrote its chords and an overtone of the voice too."""
    heard = voice((0.5, 1.5, 60), (1.5, 2.5, 62), (3.0, 3.6, 64))
    written = np.array([[0.5, 1.5, 60, 90], [0.5, 1.5, 72, 80], [0.5, 2.5, 55, 60], [1.5, 2.5, 62, 90], [1.6, 2.4, 67, 70],
                        [3.0, 3.6, 64, 90]], float)
    assert rows(S.sing(written, heard)) == [(0.5, 1.5, 60), (1.5, 2.5, 62), (3.0, 3.6, 64)]
    assert (S.sing(written, heard)[:, 3] == 90).all()


def test_a_note_is_as_long_as_the_voice_holds_it():
    heard = voice((0.5, 1.5, 60), (2.0, 3.5, 62))
    written = np.array([[0.5, 1.0, 60, 90], [2.0, 2.2, 62, 90], [2.2, 3.9, 62, 90]], float)     # too short; one word on two syllables; too long
    assert rows(S.sing(written, heard)) == [(0.5, 1.5, 60), (2.0, 2.2, 62), (2.2, 3.5, 62)]


def test_a_note_that_the_note_writer_missed():
    heard = voice((0.5, 1.5, 60), (1.5, 2.0, 64), (2.5, 2.6, 67))
    got = S.sing(np.array([[0.5, 1.5, 60, 90]], float), heard)
    assert rows(got) == [(0.5, 1.5, 60), (1.5, 2.0, 64)] and got[1, 3] == 90             # 0.1 s is a glide, not a note
    assert rows(S.sing(np.zeros((0, 4)), heard)) == [(0.5, 1.5, 60), (1.5, 2.0, 64)]
    assert not len(S.sing(np.array([[0.5, 1.5, 60, 90]], float), voice()))


def test_a_song_that_is_not_in_the_usual_tuning():
    """The song is 45 cents too high, as from an old tape: the note writer wrote the keys of the song, so the voice is 45 cents higher too."""
    heard = voice((0.5, 1.5, 60), (1.5, 2.5, 62), (2.8, 3.5, 65), tuning=0.45, wobble=0.1)
    written = np.array([[0.5, 1.5, 60, 90], [1.5, 2.5, 62, 90]], float)
    assert rows(S.sing(written, heard)) == [(0.5, 1.5, 60), (1.5, 2.5, 62), (2.8, 3.5, 65)]


def test_the_plan_of_the_vocals():
    line = np.array([[k * 0.5, k * 0.5 + 0.45, 60 + k % 5, 90] for k in range(40)], float)
    leak = line + [0, 0, 7, -20]
    heard = voice(*((a, b, p) for a, b, p, _ in line), seconds=21)
    both = lambda: [Part("voice", 52, line), Part("violin", 40, leak)]
    kept = lambda planned: {row.name: len(p.notes) for _, p, row in planned if row.kept}
    planned = plan({"vocals": both()}, split=True, voice=lambda stem, group: heard)
    assert kept(planned) == {"Vocals": 40}
    assert ("Notes that the singer does not sing", 40) in [(row.reason, row.notes) for _, _, row in planned if not row.kept]
    assert kept(plan({"vocals": both()}, split=True)) == {"Vocals": 80}                  # the pitch is not known
    names = [Part("voice", 52, line), Part("synth voice", 54, line[:9] + [0, 0, 7, 0])]      # two names of the note writer for one singer
    assert kept(plan({"vocals": names}, split=True, voice=lambda stem, group: heard)) == {"Vocals": 40}
    assert kept(plan({"vocals": both()}, split=True, voice=lambda stem, group: voice(seconds=21))) == {"Vocals": 80}        # a choir: no single pitch
    lead = [Part("voice", 52, np.concatenate([line, leak]), group="lead"), Part("voice", 52, line + [0.25, 0.25, 12, 0], group="backing")]
    asked = []
    planned = plan({"vocals": lead}, split=True, voice=lambda stem, group: asked.append((stem, group)) or heard)
    assert asked == [("vocals", "lead")] and kept(planned) == {"Vocals · lead": 40, "Vocals · backing": 40}


def test_the_network_measures_the_pitch(tmp_path):
    pytest.importorskip("onnxruntime")
    sf = pytest.importorskip("soundfile")
    rate = 44100
    t = np.arange(rate * 40) / rate
    hz = np.where(t < 20, 220.0, 293.66)                                                   # A3, then D4, in two pieces of the network
    phase = 2 * np.pi * np.cumsum(hz) / rate
    x = sum(np.sin(k * phase) / k for k in range(1, 8)) * 0.1 * ((t < 15) | (t > 20))      # silence from 15 to 20 s
    sf.write(tmp_path / "vocals.wav", x, rate)
    got = S.hear(str(tmp_path / "vocals.wav"))
    at = lambda s: round(s / STEP)
    assert abs(len(got.pitch) * STEP - 40) < 0.1 and got.sings[at(1):at(14)].mean() > 0.95 and not got.sings[at(15.2):at(19.8)].any()
    assert abs(np.median(got.pitch[at(1):at(14)]) - 57) < 0.1 and abs(np.median(got.pitch[at(21):at(39)]) - 62) < 0.1
    assert rows(S.sing(np.zeros((0, 4)), got)) == [(0.0, 15.0, 57), (20.0, 40.0, 62)]
    deep = sum(np.sin(2 * np.pi * 41.2 * k * t[: 5 * rate]) / k for k in range(1, 8)) * 0.1          # E1, the lowest string of a bass
    sf.write(tmp_path / "bass.wav", deep, rate)
    low = S.hear(str(tmp_path / "bass.wav"), deep=True)
    assert abs(np.median(low.pitch[low.sings]) - 28) < 0.1 and abs(len(low.pitch) * low.step - 5) < 0.1 and low.sings.mean() > 0.9
    assert S.in_octave(np.array([[1.0, 1.5, 40, 90], [2.0, 2.5, 28, 90]], float), low).tolist() == [28, 28]


def test_harmony_stays_when_nobody_looked_for_backing_vocals(monkeypatch):
    """The voices model could not be downloaded, or the split is off: the notes of a second singer are in the one Vocals part."""
    from songtomidi import pipeline as P
    from songtomidi.state import RunState, Stem

    state, paths = RunState("Song"), {("vocals", ""): "vocals.wav", ("vocals", "lead"): "lead.wav", ("bass", ""): "bass.wav"}
    monkeypatch.setattr(P.singer, "hear", lambda path, deep: (path, deep))
    state.stems["vocals"] = Stem("vocals", "vocals.wav")
    assert P._voice(state, paths, "vocals", "") is None and P._voice(state, paths, "bass", "") == ("bass.wav", True)
    state.stems["vocals"].one_singer = True
    assert P._voice(state, paths, "vocals", "") == ("vocals.wav", False)
    state.stems["vocals"].one_singer, state.stems["vocals"].subs = False, [("lead", "lead.wav"), ("backing", "backing.wav")]
    assert P._voice(state, paths, "vocals", "lead") == ("lead.wav", False) and P._voice(state, paths, "drums", "") is None
