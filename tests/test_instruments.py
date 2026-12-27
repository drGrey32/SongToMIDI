"""The second opinion about the names of the instruments (instruments.py)."""
import numpy as np
import pytest
import soundfile as sf

from songtomidi import instruments as I
from songtomidi.merge import Part
from songtomidi.state import MergeLine

SALSA = {"trumpet": 0.84, "trombone": 0.66, "saxophone": 0.5, "violin": 0.4, "piano": 0.27, "guitar": 0.05, "banjo": 0.1, "synthesizer": 0.9}


def sure(**kw):
    return {**dict.fromkeys((k for heard, _ in I.FAMILIES.values() for k in heard), 0.05), **kw}


def line(pitch, count=40, step=0.5, at=0.0):
    return np.array([[at + k * step, at + k * step + 0.4, pitch, 90] for k in range(count)], float)


def test_a_name_stays_when_the_instrument_can_be_there():
    """The table does not know which part is which: it only says no to an instrument that is clearly not there."""
    assert I.right(56, line(67), sure(**SALSA)) is None                                       # a trumpet, and there is one
    assert I.right(24, line(50), sure(cello=0.8, guitar=0.3)) is None                         # a guitar is possible
    assert I.right(105, line(60), sure(violin=0.5)) is None                                   # no banjo, but nothing else is clear
    assert I.right(0, line(60), sure(violin=0.9)) is None                                     # the note writer knows a piano
    # a synthesizer: each separated sound is a little like one
    assert I.right(81, line(60), sure(violin=0.99)) is None
    assert I.right(24, line(60), sure(accordion=0.95, piano=0.9)) is None                     # the table is too often wrong about these
    assert I.right(48, line(60), {}) is None


def test_an_instrument_that_is_not_there_gets_the_name_of_the_one_that_is():
    chords = np.array([[k * 0.5, k * 0.5 + 0.4, 60 + p, 90] for k in range(30) for p in (0, 4, 7)], float)
    assert I.right(105, line(64), sure(**SALSA)) == ("trumpet", 56) and I.right(24, line(50), sure(**SALSA)) == ("trombone", 57)
    assert I.right(24, chords, sure(**SALSA)) == ("brass section", 61)
    assert I.right(24, chords, sure(cello=0.9, violin=0.7)) == ("string ensemble", 48)
    assert I.right(53, line(76), sure(voice=0.1, saxophone=0.9)) == ("alto saxophone", 65) and I.right(73, line(50), sure(saxophone=0.9))[1] == 66


def test_a_synthesizer_only_when_the_recording_is_very_sure():
    """Blinding Lights (synth-pop), 2026-12-27: its synthesizers were a voice, a guitar and an organ. The voice got no part of the style."""
    chords = np.array([[k * 0.5, k * 0.5 + 0.4, 60 + p, 90] for k in range(30) for p in (0, 4, 7)], float)
    heard = sure(synthesizer=0.98, voice=0.27, organ=0.16)
    assert I.right(52, line(63), heard) == ("synth lead", 81) and I.right(16, chords, heard) == ("synth pad", 89)
    assert I.right(48, chords, heard) == ("synth strings", 50)
    assert I.right(0, chords, heard) is None                                                  # the note writer knows a piano
    assert I.right(52, line(63), sure(synthesizer=0.8)) is None and I.right(52, line(63), sure(synthesizer=0.95, voice=0.4)) is None
    assert I.right(24, line(63), sure(synthesizer=0.92, violin=0.9)) == ("string ensemble", 48)                       # strings, and clearly so


def test_a_rare_instrument_must_be_confirmed():
    """In 20 real songs, 16 % of the rare names were right, and 58 % of the common ones."""
    assert not I.confirmed(73, sure(violin=0.4)) and I.confirmed(73, sure(flute=0.5)) and I.confirmed(42, sure(violin=0.5))
    assert not I.confirmed(16, sure()) and not I.confirmed(11, sure()) and not I.confirmed(47, sure())                  # organ, vibraphone, timpani
    assert all(I.confirmed(p, sure()) for p in (0, 4, 25, 30, 33, 48, 61, 81, 89))                                    # common ones stay
    assert I.confirmed(73, {})                                                                # nothing was heard: no opinion


def test_every_instrument_has_one_family():
    programs = [p for _, some in I.FAMILIES.values() for p in some]
    assert len(programs) == len(set(programs)) and I.family(81) == I.family(89) == "" and I.family(48) == "strings"


@pytest.mark.parametrize("silent", [False, True])
def test_the_parts_of_one_instrument_become_one_part(tmp_path, monkeypatch, silent):
    """Vivir Mi Vida, 2026-12-27: a banjo, a guitar, a choir and a trumpet were one brass section."""
    path = tmp_path / "other.wav"
    sf.write(path, np.zeros(8000 * 20) if silent else 0.1 * np.sin(np.arange(8000 * 20) / 5), 8000)
    names = [str(n) for n in np.load(I.Path(I.__file__).with_name("heard.npz"))["names"]]
    assert {k for heard, _ in I.FAMILIES.values() for k in heard} <= set(names)
    monkeypatch.setattr(I, "hear", lambda ear, p: {} if silent else {k: np.array([np.nan, v, v, v, v]) for k, v in sure(**SALSA).items()})
    part = lambda stem, name, program, notes: (stem, Part(name, program, notes), MergeLine(stem, name, len(notes), True))
    planned = [part("piano", "piano", 0, line(60)), part("other", "banjo", 105, line(64)), part("other", "trumpet", 56, line(70, 60)),
               part("other", "voice", 52, line(62, at=30.0)), part("other", "synth pad", 89, line(72)), part("other", "flute", 73, line(84))]
    out = I.check(planned, {"other": str(path)}, lambda: None, lambda: None)
    if silent:
        assert out is planned
        return
    kept = [(p.name, p.program, len(p.notes), p.sure) for _, p, line in out if line.kept]
    # the flute too: the brass is much clearer
    assert kept == [("piano", 0, 40, True), ("brass section", 61, 180, True), ("synth pad", 89, 40, True)]
    assert planned[1][2].kept and all(line.into == "trumpet" for _, _, line in out if not line.kept)       # the plan itself does not change
    assert I.check(planned, {}, lambda: None, lambda: None) is planned
    monkeypatch.setattr(I, "hear", lambda ear, p: {k: np.full(5, v) for k, v in sure(synthesizer=0.98).items()})
    kept = [(p.name, len(p.notes)) for _, p, line in I.check(planned, {"other": str(path)}, lambda: None, lambda: None) if line.kept]
    assert kept == [("piano", 40), *[("synth lead", n) for n in (40, 60, 40)], ("synth pad", 40), ("synth lead", 40)]         # each stays a part


def test_a_piano_without_a_piano_track_is_the_guitar(monkeypatch):
    """Pamulinawen (an Ilocano folk song, Medium quality), 2026-12-27: a guitar track, no piano track, and the note writer said "piano"."""
    tables = {"guitar.wav": sure(guitar=0.99), "other.wav": sure(flute=0.5, piano=0.14)}
    monkeypatch.setattr(I, "hear", lambda ear, p: {k: np.full(4, v) for k, v in tables[p].items()})
    part = lambda stem, name, program, notes: (stem, Part(name, program, notes), MergeLine(stem, name, len(notes), True))
    planned = [part("guitar", "acoustic guitar", 25, line(52, 20)), part("other", "piano", 0, line(60)), part("other", "flute", 73, line(84))]
    tracks = {"guitar": "guitar.wav", "other": "other.wav"}
    kept = lambda: [(stem, p.name, len(p.notes)) for stem, p, line in I.check(planned, tracks, lambda: None, lambda: None) if line.kept]
    assert kept() == [("guitar", "acoustic guitar", 60), ("other", "flute", 40)]
    tracks["piano"] = "guitar.wav"                                                            # the separation found a piano: the name can be right
    assert kept()[1] == ("other", "piano", 40)
    del tracks["piano"]
    tables["guitar.wav"] = sure(guitar=0.3)
    assert kept()[1] == ("other", "piano", 40)


def test_the_check_listens_where_the_part_plays(tmp_path):
    """A flute that plays for 10 s of a song is there, although the rest of the song has none."""
    x = np.zeros(8000 * 40)
    x[8000 * 12: 8000 * 34] = 0.2 * np.sin(np.arange(8000 * 22) / 4)
    sf.write(tmp_path / "x.wav", x, 8000)

    class Ear:
        def hear(self, sounds, rate):
            assert len(sounds) == 3 and {len(p) for p in sounds} == {80000}
            return np.zeros((3, 192))

    got = I.hear(Ear(), str(tmp_path / "x.wav"))
    assert len(got) == 20 and all(np.isnan(v).tolist() == [True, False, False, False] for v in got.values())
    assert all(0 <= np.nanmin(v) <= np.nanmax(v) <= 1 for v in got.values())
    heard = {"flute": np.array([np.nan, 0.1, 0.9, 0.0])}
    where = lambda *at: I.during(np.concatenate([line(70, 6, at=a) for a in at]), heard)["flute"]
    assert where(21.0) > 0.65 > where(21.0, 12.0) > 0.4 > where(12.0) > where(31.0)           # 0.33 in the whole track
    assert I.during(line(70, 5), heard) == {}                                                 # it plays in the silence only
    sf.write(tmp_path / "x.wav", x * 0, 8000)
    assert I.hear(Ear(), str(tmp_path / "x.wav")) == {}
