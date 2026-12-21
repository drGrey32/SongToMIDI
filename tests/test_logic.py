import numpy as np
import pytest

from songtomidi.audio import envelope, nice_name, unique_path
from songtomidi.merge import Part, build_midi, density, plan, track_name
from songtomidi.search import clean_input, clock, looks_like_url
from songtomidi.separate import model, stem_key
from songtomidi.settings import Settings


def notes(n, start=0.0, pitch=60):
    return np.array([[start + i * 0.5, start + i * 0.5 + 0.4, pitch, 90] for i in range(n)], np.float64)


def test_plan_removes_leaks_and_keeps_real_parts():
    parts = {
        "vocals": [Part("voice", 52, notes(219)), Part("Drums", 0, notes(51, pitch=38), is_drum=True)],
        "drums": [Part("Drums", 0, notes(754, pitch=36), is_drum=True), Part("timpani", 47, notes(20))],
        "other": [Part("synth lead", 80, notes(5))],
    }
    lines = {(stem, line.name): line for stem, _, line in plan(parts)}
    assert lines[("vocals", "Vocals")].kept
    assert not lines[("vocals", "Vocals · Drums")].kept           # drum hits outside the drum track: leak
    assert lines[("drums", "Drums")].kept
    assert not lines[("drums", "Drums · timpani")].kept           # pitched notes in the drum track: ringing drums
    assert not lines[("other", "Other · synth lead")].kept        # 5 notes: too few to be a part
    assert all(line.kept for _, _, line in plan(parts, clean_up=False) if line.notes)


def test_a_song_without_drums_gets_no_drum_tracks():
    # The Drums track was too quiet to use (an acoustic song), so it has no parts. The note writer still hears the
    # consonants of the voice and the strums of the guitar as drum hits: they are not drums.
    parts = {
        "vocals": [Part("voice", 52, notes(430)), Part("Drums", 0, notes(51, pitch=38), is_drum=True)],
        "bass": [Part("electric bass", 33, notes(342, pitch=40))],
        "guitar": [Part("acoustic guitar", 25, notes(300)), Part("Drums", 0, notes(129, pitch=42), is_drum=True)],
    }
    planned = plan(parts)
    kept = [line.name for _, _, line in planned if line.kept]
    assert kept == ["Vocals", "Bass", "Guitar"]
    removed = [line for _, _, line in planned if not line.kept]
    assert [line.name for line in removed] == ["Vocals · Drums", "Guitar · Drums"]
    assert all("this song has no drum part" in line.reason for line in removed)
    assert not any(i.is_drum for i in build_midi(planned).instruments)
    whole = plan({"song": [Part("piano", 0, notes(40)), Part("Drums", 0, notes(40, pitch=36), is_drum=True)]})
    assert all(line.kept for _, _, line in whole)                 # no separation: the drums are real


def test_mislabeled_parts_fold_into_the_tracks_instrument():
    bass = notes(20, pitch=40)
    harp = np.concatenate([notes(10, pitch=40), notes(30, start=100, pitch=43)])   # 10 duplicates of bass notes
    parts = {"bass": [Part("electric bass", 33, bass), Part("harp", 46, harp), Part("violin", 40, notes(3, pitch=55))],
             "guitar": [Part("electric guitar", 27, notes(50)), Part("acoustic guitar", 25, notes(40, start=60))]}
    planned = plan(parts)
    lines = [line for _, _, line in planned]
    kept = {line.name: line for line in lines if line.kept}
    assert set(kept) == {"Bass", "Guitar · electric guitar", "Guitar · acoustic guitar"}  # same-family parts stay apart
    assert kept["Bass"].notes == 20 + 30 + 3                       # harp's 10 duplicates not added twice
    harp_line = next(line for line in lines if line.name == "Bass · harp")
    assert harp_line.into == "Bass" and "30 notes added" in harp_line.reason
    pm = build_midi(planned)
    assert [i.name for i in pm.instruments][0] == "Bass" and pm.instruments[0].program == 33


def test_track_with_no_right_name_gets_the_tracks_instrument():
    planned = plan({"piano": [Part("voice", 52, notes(40)), Part("cello", 42, notes(12, start=50))]})
    kept = [(p, line) for _, p, line in planned if line.kept]
    assert len(kept) == 1 and kept[0][1].name == "Piano" and kept[0][0].program == 0 and kept[0][1].notes == 52


def test_whole_song_mode_keeps_everything_and_names_by_instrument():
    parts = {"song": [Part("piano", 0, notes(30)), Part("Drums", 0, notes(3, pitch=36), is_drum=True)]}
    planned = plan(parts)
    assert [line.name for _, _, line in planned] == ["Piano", "Drums"]
    assert all(line.kept for _, _, line in planned)


def test_build_midi_tracks_and_unique_names():
    parts = {"guitar": [Part("acoustic guitar", 25, notes(10)), Part("acoustic guitar", 25, notes(12))],
             "drums": [Part("Drums", 0, notes(40, pitch=36), is_drum=True)]}
    pm = build_midi(plan(parts))
    names = [i.name for i in pm.instruments]
    assert names == ["Guitar · acoustic guitar", "Guitar · acoustic guitar (2)", "Drums"]
    assert pm.instruments[2].is_drum
    assert sum(len(i.notes) for i in pm.instruments) == 62


def test_track_name():
    assert track_name("bass", Part("bass", 33, notes(1))) == "Bass"
    assert track_name("drums", Part("Drums", 0, notes(1), is_drum=True)) == "Drums"
    assert track_name("song", Part("electric guitar", 27, notes(1))) == "Electric guitar"


def test_density_shape_and_scale():
    d = density(notes(20), 12.0, 24)
    assert d.shape == (24,) and d.max() == pytest.approx(1.0) and d[-1] == 0
    assert density(np.zeros((0, 4)), 10, 8).sum() == 0


def test_envelope_columns():
    x = np.concatenate([np.zeros(1000), np.ones(1000)]).astype(np.float32)
    e = envelope(x, 4)
    assert e.tolist() == [0, 0, 1, 1]


def test_names_and_paths(tmp_path):
    assert nice_name('AC/DC: "Back" <In> Black?') == "AC_DC_ _Back_ _In_ Black_"
    p = tmp_path / "a.mid"
    assert unique_path(str(p)) == str(p)
    p.write_bytes(b"x")
    assert unique_path(str(p)).endswith("a (2).mid")


def test_input_helpers():
    assert clean_input('"C:\\Music\\song.mp3"') == "C:\\Music\\song.mp3"
    assert clean_input("& 'C:\\Music\\song.mp3'") == "C:\\Music\\song.mp3"
    assert looks_like_url("https://music.youtube.com/watch?v=x") and not looks_like_url("hotel california")
    assert clock(177) == "2:57" and clock(3725) == "1:02:05"


def test_stem_key():
    assert stem_key("song_(Vocals)_BS-Roformer-SW.wav") == "vocals"
    assert stem_key("/x/song (live)_(Guitar)_htdemucs_6s.wav") == "guitar"
    assert model("best").stems == ("vocals", "drums", "bass", "guitar", "piano", "other")


def test_settings_learn_and_estimate(tmp_path):
    s = Settings(tmp_path / "s.json")
    base = s.estimate("notes", "notes:cuda", 100)
    s.learn_rate("notes:cuda", 30, 100)              # first measurement on this computer replaces the guess
    assert s.rate("notes:cuda") == pytest.approx(0.3)
    assert s.estimate("notes", "notes:cuda", 100) > base
    s.learn_rate("notes:cuda", 10, 100)              # later ones are blended in
    assert s.rate("notes:cuda") == pytest.approx(0.2)
    s.save()
    assert Settings(tmp_path / "s.json").rate("notes:cuda") == pytest.approx(0.2)
