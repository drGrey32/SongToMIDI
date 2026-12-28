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
    ok = lambda program, there, band=None: I.confirmed(program, there, band or {})
    assert not ok(73, sure(violin=0.4)) and ok(73, sure(flute=0.5)) and ok(42, sure(violin=0.5))
    assert not ok(16, sure()) and not ok(11, sure()) and not ok(47, sure()) and not ok(6, sure())      # organ, vibraphone, timpani, harpsichord
    assert all(ok(p, sure()) for p in (0, 4, 25, 30, 33, 44, 48, 61, 81, 89))                 # common ones stay; 44: "string ensemble" (note writer)
    assert ok(73, {})                                                                         # nothing was heard: no opinion


def test_an_instrument_that_no_track_of_the_band_has_is_not_there():
    """A "piano" and a "guitar" in songs that have none (RWC, 2026-12-28). A bass is not in the table."""
    silent = dict.fromkeys(sure(), 0.01)
    assert not any(I.confirmed(p, sure(), {**silent, "synthesizer": 0.01}) for p in (0, 25, 61, 81)) and I.confirmed(33, sure(), silent)
    assert I.confirmed(0, sure(), {**silent, "piano": 0.05}) and I.confirmed(81, sure(), silent)               # no synthesizer in this table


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
    monkeypatch.setattr(I, "hear", lambda ear, *p: {} if silent else {k: np.array([np.nan, v, v, v, v]) for k, v in sure(**SALSA).items()})
    planned = [part("piano", "piano", 0, line(60)), part("other", "banjo", 105, line(64)), part("other", "trumpet", 56, line(70, 60)),
               part("other", "voice", 52, line(62, at=30.0)), part("other", "synth pad", 89, line(72)), part("other", "flute", 73, line(84))]
    out = I.check(planned, {"other": str(path)}, lambda: None, lambda: None)
    if silent:
        assert kept(out) == kept(planned)
        return
    parts = [(p.name, p.program, len(p.notes), p.sure) for _, p, line in out if line.kept]
    # the flute too: the brass is much clearer
    assert parts == [("piano", 0, 40, True), ("brass section", 61, 180, True), ("synth pad", 89, 40, True)]
    assert planned[1][2].kept and all(line.into == "trumpet" for _, _, line in out if not line.kept)       # the plan itself does not change
    assert I.check(planned, {}, lambda: None, lambda: None) is planned
    monkeypatch.setattr(I, "hear", lambda ear, *p: {k: np.full(5, v) for k, v in sure(synthesizer=0.98).items()})
    parts = [(p.name, len(p.notes)) for _, p, line in I.check(planned, {"other": str(path)}, lambda: None, lambda: None) if line.kept]
    # each stays a part; the brass is no synthesizer, because the table hears one in each separated sound
    assert parts == [("piano", 40), ("synth lead", 40), ("trumpet", 60), ("synth lead", 40), ("synth pad", 40), ("synth lead", 40)]


RATE = 8000


@pytest.fixture
def band(tmp_path, monkeypatch):
    """A band whose separated tracks have the sound of the notes that `plays` says: check(planned, plays={track: [notes]}) -> the parts that stay."""
    def check(planned, plays, heard=None):
        files = {}
        for track, parts in plays.items():
            x = np.zeros(RATE * 45)
            for a, b, pitch, _ in np.concatenate(parts):
                t = np.arange(int(a * RATE), int(b * RATE))
                x[t] += 0.05 * np.sin(2 * np.pi * 440 * 2 ** ((pitch - 69) / 12) * t / RATE)
            files[track] = str(tmp_path / f"{track}.wav")
            sf.write(files[track], x, RATE)
        monkeypatch.setattr(I, "hear", lambda ear, *p: {k: np.full(5, v) for k, v in (heard or sure(guitar=0.9, piano=0.9, flute=0.9)).items()})
        return I.check(planned, files, lambda: None, lambda: None)
    return check


def part(stem, name, program, notes, group=""):
    return stem, Part(name, program, notes, group=group), MergeLine(stem, name, len(notes), True)


def kept(planned):
    return [(stem, p.name, len(p.notes), p.sure) for stem, p, line in planned if line.kept]


def test_a_part_whose_sound_is_in_the_guitar_track_is_the_guitar(band):
    """In songs of RWC, a "voice" or a "piano" in the Other track was the guitar. The separation knows better than the name."""
    guitar, more, flute = line(52, 20), line(64, 30), line(84)
    planned = [part("guitar", "acoustic guitar", 25, guitar), part("other", "voice", 52, more), part("other", "flute", 73, flute)]
    out = band(planned, {"guitar": [guitar, more], "other": [flute]})
    assert kept(out) == [("guitar", "acoustic guitar", 50, True), ("other", "flute", 40, True)]
    assert out[1][2].into == "acoustic guitar" and "30 notes added" in out[1][2].reason and planned[1][2].kept
    assert kept(band(planned, {"guitar": [guitar], "other": [more, flute]}))[1][:3] == ("other", "voice", 30)          # its sound is in its own track
    alone = band(planned[1:], {"guitar": [more], "other": [flute]})                            # no guitar yet: now there is one
    assert kept(alone) == [("guitar", "acoustic guitar", 30, True), ("other", "flute", 40, True)]


def test_a_wrong_name_gets_no_part_of_the_style_and_does_not_spoil_the_piano(band):
    """Of the notes that sound in the Piano track and have another name, 16 % were notes of the piano (RWC, 2026-12-28): it does not get them."""
    piano, cello = line(60), line(48, 30)
    planned = [part("piano", "piano", 0, piano), part("other", "cello", 42, cello), part("other", "string ensemble", 44, line(72))]
    out = band(planned, {"piano": [piano, cello, line(72)], "other": [line(90)]})
    assert kept(out) == [("piano", "piano", 40, True), ("other", "cello", 30, False), ("other", "string ensemble", 40, True)]      # a section stays


def test_the_bass_again_is_no_instrument(band):
    low, high = line(40, 30), line(76, 30)
    planned = [part("bass", "electric bass", 33, low), part("guitar", "acoustic guitar", 25, line(60)), part("other", "synth lead", 81, low),
               part("other", "synth lead", 81, high)]
    plays = {"bass": [low, low, high, high], "guitar": [line(60)], "other": [line(40, 30, at=0.25), high]}
    out = band(planned, plays)
    assert [line.reason for _, _, line in out] == ["", "", "The sound of the bass", ""] and kept(out)[0][1] == "electric bass"
    assert kept(band(planned[1:], plays))[1][1] == "synth lead"                                # the song has no other bass


def test_files_that_cannot_be_read_change_nothing(monkeypatch):
    monkeypatch.setattr(I, "hear", lambda ear, *p: {})
    planned = [part("guitar", "acoustic guitar", 25, line(52, 20)), part("other", "voice", 52, line(64)), part("other", "flute", 73, line(84))]
    assert kept(I.check(planned, {"guitar": "no.wav", "other": "no.wav", "bass": "no.wav"}, lambda: None, lambda: None)) == kept(planned)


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
