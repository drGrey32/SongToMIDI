import numpy as np
import pytest

from songtomidi.audio import envelope, nice_name, unique_path
from songtomidi.merge import Part, build_midi, chord_mask, density, plan, track_name
from songtomidi.search import clean_input, clock, looks_like_url
from songtomidi.separate import model, stem_key
from songtomidi.settings import Settings
from songtomidi.singer import Voice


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
    assert kept["Bass"].notes == 20 + 30                           # not the notes that sound together with a bass note
    harp_line = next(line for line in lines if line.name == "Bass · harp")
    assert harp_line.into == "Bass" and "30 notes added" in harp_line.reason and "10 left out" in harp_line.reason
    pm = build_midi(planned)
    assert pm.instruments[0].name == "Bass" and pm.instruments[0].program == 33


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
    assert names == ["Guitar acoustic", "Guitar acoustic 2", "Drums"]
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


def _chords(n, start=0.0, step=1.0):
    return np.array([[start + i * step + 0.01 * k, start + i * step + 0.9, p, 80]
                     for i in range(n) for k, p in enumerate((48, 52, 55, 60))], np.float64)


def _melody(n, start=0.5, step=0.42, pitch=72):
    return np.array([[start + i * step, start + i * step + 0.3, pitch + i % 5, 90] for i in range(n)], np.float64)


def test_lead_and_backing_vocals_are_two_parts():
    planned = plan({"vocals": [Part("voice", 52, notes(200), group="lead"),
                               Part("voice", 53, notes(80, start=0.25, pitch=55), group="backing")]}, split=True)
    assert [(line.name, line.kept) for _, _, line in planned] == [("Vocals · lead", True), ("Vocals · backing", True)]
    planned = plan({"vocals": [Part("voice", 52, notes(200), group="lead"),
                               Part("voice", 53, notes(5), group="backing")]}, split=True)
    assert [(line.name, line.kept) for _, _, line in planned] == [("Vocals", True), ("Vocals · backing", False)]


def test_one_singer_sung_twice_is_one_vocals_part():
    lead = notes(200, pitch=64)
    double = lead[:150].copy()
    double[:, 0] += 0.02                                     # the lead sung a second time, 20 ms late
    echo = lead[150:190].copy()
    echo[:, :2] += 0.35                                      # its echo: in the lead note or just after it
    backing = np.concatenate([double, echo])
    planned = plan({"vocals": [Part("voice", 52, lead, group="lead"),
                               Part("voice", 53, backing[np.argsort(backing[:, 0])], group="backing")]}, split=True)
    lines = [line for _, _, line in planned]
    assert [(line.name, line.kept, line.notes) for line in lines] == [("Vocals", True, 200), ("Vocals · backing", False, 190)]
    assert lines[1].into == "Vocals" and "The lead voice again" in lines[1].reason


def test_backing_vocals_keep_their_own_notes_but_not_the_lead_notes():
    lead = notes(200, pitch=64)
    harmony = notes(80, start=0.02, pitch=60)               # a third under the lead: a real backing singer
    unison = lead[100:120].copy()                            # ... who also sings 20 lead notes with the lead
    unison[:, 0] += 0.01
    backing = np.concatenate([harmony, unison])
    backing = backing[np.argsort(backing[:, 0])]
    loud = {"lead": 4.0, "backing": 1.0}
    planned = plan({"vocals": [Part("voice", 52, lead, group="lead"), Part("voice", 53, backing, group="backing")]},
                   split=True, level=lambda stem, group, on, pitch: loud[group])
    lines = [(line.name, line.kept, line.notes) for _, _, line in planned]
    assert lines[:2] == [("Vocals · lead", True, 200), ("Vocals · backing", True, 80)]
    assert lines[2][1:] == (False, 20) and "heard in the backing part" in planned[2][2].reason
    louder_backing = {"lead": 1.0, "backing": 4.0}            # where the backing singer is louder, the note stays
    planned = plan({"vocals": [Part("voice", 52, lead, group="lead"), Part("voice", 53, backing, group="backing")]},
                   split=True, level=lambda stem, group, on, pitch: louder_backing[group])
    assert [(line.name, line.notes) for _, _, line in planned if line.kept] == [("Vocals · lead", 200),
                                                                                ("Vocals · backing", 100)]


def test_left_and_right_guitar_are_two_parts_only_when_they_play_different_notes():
    one = notes(200)
    quieter = one[:180].copy()
    quieter[:, 3] = 60
    planned = plan({"guitar": [Part("acoustic guitar", 25, one, group="left"),
                               Part("acoustic guitar", 25, quieter, group="right")]}, split=True)
    lines = [line for _, _, line in planned]
    assert (lines[0].name, lines[0].kept, lines[0].notes) == ("Guitar", True, 200)
    assert lines[1].into == "Guitar" and "both channels" in lines[1].reason
    chords, solo = _chords(60), _melody(150, start=0.25, step=0.4, pitch=70)
    leak = chords[::5].copy()
    leak[:, 3] = 30                                       # the left guitar, heard quietly in the right channel
    right = np.concatenate([solo, leak])
    planned = plan({"guitar": [Part("electric guitar", 27, chords, group="left"),
                               Part("electric guitar", 29, right[np.argsort(right[:, 0])], group="right")]}, split=True)
    kept = {line.name: line.notes for _, _, line in planned if line.kept}
    assert kept == {"Guitar · left": 240, "Guitar · right": 150}      # the leaked notes stay on the left only


def test_melody_and_chords_of_one_part_become_two_parts():
    mix = np.concatenate([_chords(50), _melody(120)])
    mix = mix[np.argsort(mix[:, 0])]
    planned = plan({"piano": [Part("piano", 0, mix)]}, split=True)
    kept = [(line.name, line.notes) for _, _, line in planned if line.kept]
    assert [k[0] for k in kept] == ["Piano · melody", "Piano · chords"]
    assert kept[0][1] >= 110 and kept[0][1] + kept[1][1] == len(mix)  # a melody note on a chord's beat joins the chord
    assert [i.name for i in build_midi(planned).instruments] == ["Piano melody", "Piano chords"]
    assert [line.name for _, _, line in plan({"piano": [Part("piano", 0, mix)]})] == ["Piano"]   # split off
    only_chords = plan({"guitar": [Part("acoustic guitar", 25, _chords(80))]}, split=True)
    assert [line.name for _, _, line in only_chords] == ["Guitar"]   # nothing to split


def test_a_picked_chord_is_no_melody():
    """A guitar that picks its chords string by string, with a strum now and then (The Boxer): one part. A tune above the chords: two parts."""
    shape = [48, 55, 60, 64, 60, 55, 52, 64]
    picked = [[k * 0.18, k * 0.18 + 0.5, shape[k % 8] + (5 if k // 16 % 2 else 0), 70] for k in range(400)]
    strums = _chords(40)
    guitar = np.array(sorted(picked + (strums + [80, 80, 0, 0]).tolist()), np.float64)
    assert [line.name for _, _, line in plan({"guitar": [Part("acoustic guitar", 25, guitar)]}, split=True) if line.kept] == ["Guitar"]
    scale = [72, 74, 76, 77, 76, 74, 72, 71, 72, 74, 76, 79, 77, 76, 74, 76]
    tune = np.array([[0.25 + k * 0.4, 0.55 + k * 0.4, scale[k % 16], 90] for k in range(64)])
    both = plan({"guitar": [Part("acoustic guitar", 25, np.concatenate([_chords(60), tune]))]}, split=True)
    kept = {line.name: p.notes for _, p, line in both if line.kept}
    assert list(kept) == ["Guitar · melody", "Guitar · chords"]
    assert np.mean(kept["Guitar · melody"][:, 2] >= 71) > 0.95 and len(kept["Guitar · melody"]) > 55


def test_a_missed_string_is_still_part_of_the_strum_but_a_high_note_is_melody():
    strums = _chords(4)
    gap = np.array([[1.5, 1.8, 52, 70], [2.5, 2.8, 79, 90]], np.float64)  # a two-string strum, then a high note
    mask = chord_mask(np.concatenate([strums, gap]))
    assert mask[:16].all() and mask[16] and not mask[17]


def test_a_note_of_another_track_heard_here_is_left_out():
    vocal = notes(40, pitch=67)                                   # the singer: pitches 67..71
    guitar = np.concatenate([notes(40, start=0.25, pitch=48), vocal[:10]])   # 10 vocal notes leaked into the guitar
    guitar = guitar[np.argsort(guitar[:, 0])]
    loud = {"vocals": 10.0, "guitar": 1.0}                        # the guitar track has the vocal notes 20 dB quieter

    def level(stem, group, onset, pitch):
        return loud[stem] if pitch >= 67 else (5.0 if stem == "guitar" else 0.1)

    planned = plan({"vocals": [Part("voice", 52, vocal)], "guitar": [Part("acoustic guitar", 25, guitar)]},
                   level=level)
    lines = [(line.name, line.notes, line.kept) for _, _, line in planned]
    assert lines == [("Vocals", 40, True), ("Guitar", 40, True), ("Guitar", 10, False)]
    assert "Vocals track" in planned[2][2].reason
    loud["guitar"] = 6.0                                         # a guitar that really doubles the voice: it stays
    planned = plan({"vocals": [Part("voice", 52, vocal)], "guitar": [Part("acoustic guitar", 25, guitar)]},
                   level=level)
    assert [line.notes for _, _, line in planned] == [40, 50]
    planned = plan({"vocals": [Part("voice", 52, vocal)], "guitar": [Part("acoustic guitar", 25, guitar)]})
    assert [line.notes for _, _, line in planned] == [40, 50]      # no audio: no leak check


def test_ghost_notes_are_left_out_but_real_short_notes_stay():
    part = notes(30)                                              # 0 .. 14.9 s, velocity 90
    ghost = np.array([[30.0, 30.04, 64, 20]])                     # 40 ms, unsure, 15 s from the others
    short_near = np.array([[15.2, 15.24, 65, 20]])                # as short and unsure, but next to the others
    sure_alone = np.array([[40.0, 40.04, 64, 90]])                # alone and short, but sure
    planned = plan({"piano": [Part("piano", 0, np.concatenate([part, ghost, short_near, sure_alone]))]})
    lines = [(line.notes, line.kept) for _, _, line in planned]
    assert lines == [(32, True), (1, False)] and "Ghost" in planned[1][2].reason
    drums = np.concatenate([notes(30, pitch=38), [[30.0, 30.04, 38, 10]]])
    assert plan({"drums": [Part("Drums", 0, drums, is_drum=True)]})[0][2].notes == 31   # drum ghost notes are music


def test_midi_track_names_are_short_and_plain():
    from songtomidi.merge import daw_name
    assert daw_name("Guitar · acoustic guitar") == "Guitar acoustic"
    assert daw_name("Vocals · lead") == "Vocals lead"
    assert daw_name("Other · string ensemble 1") == "String ensemble 1"
    assert daw_name("Piano · electric piano 1") == "Piano electric 1"
    assert daw_name("Bass") == "Bass"
    assert daw_name("Guitar · guitar (nylon)") == "Guitar nylon"
    assert daw_name("Café · ·") == "Cafe"
    assert daw_name("·") == "Track"


def test_a_part_that_is_only_a_leak_goes_out_whole():
    """48 of 50 Piano notes are the guitar: the 2 that stay are no part."""
    guitar = np.array([[0.5 * i, 0.5 * i + 0.4, 50 + i % 12, 90.0] for i in range(48)])
    piano = np.concatenate([guitar, [[30.1, 30.6, 80, 60], [31.2, 31.7, 83, 60]]])
    level = lambda stem, _group, _on, pitch: 1.0 if stem == "guitar" or pitch >= 80 else 0.05
    planned = plan({"guitar": [Part("acoustic guitar", 25, guitar)], "piano": [Part("piano", 0, piano)]}, level=level)
    lines = {line.name: line for _, _, line in planned}
    assert lines["Guitar"].kept and not lines["Piano"].kept and "Guitar track" in lines["Piano"].reason
    assert len(planned) == 2                                                # the notes are not counted two times


def test_a_drum_hit_gets_one_key():
    """The drum model writes one snare as two kinds of snare, and the hi-hat also as a cabasa."""
    hits = lambda pitch, times, v=90: [[t, t + 0.1, pitch, v] for t in times]
    beat = np.arange(32) * 0.5
    kit = hits(36, beat[::2]) + hits(38, beat[1::2], 100) + hits(40, beat[1::2] + 0.01) + hits(42, beat) + hits(44, beat[:4])
    kit += hits(69, beat + 0.01, 40) + hits(40, [16.25]) + hits(54, beat[1::2] + 0.25)      # a lonely snare; a tambourine of its own
    planned = plan({"drums": [Part("Drums", 0, np.array(kit, float), True)]})
    notes, line = next((p.notes, line) for _, p, line in planned if line.kept)
    count = {k: int((notes[:, 2] == k).sum()) for k in (36, 38, 40, 42, 44, 54, 69)}
    assert count == {36: 16, 38: 17, 40: 0, 42: 32, 44: 0, 54: 16, 69: 0} and line.notes == len(notes)
    assert sum(line.notes for _, _, line in planned if not line.kept) == 16 + 4 + 32
    assert sum(len(p.notes) for _, p, line in plan({"drums": [Part("Drums", 0, np.array(kit, float), True)]}, clean_up=False)) == len(kit)
    # a loud tambourine on beats 2 and 4 is an instrument, also with a hi-hat at the same time
    loud = hits(42, beat, 70) + hits(38, beat[1::2], 100) + hits(54, beat[1::2], 110)
    notes = next(p.notes for _, p, line in plan({"drums": [Part("Drums", 0, np.array(loud, float), True)]}) if line.kept)
    assert (notes[:, 2] == 54).sum() == 16


def test_the_bass_track_holds_one_bass_whatever_the_note_writer_calls_it():
    """5 of 24 real songs: the note writer called the bass "synth lead" and heard more notes of the voice, 30 dB softer, which became the bass."""
    bass = notes(60, pitch=43)
    bass[:, :2] *= 0.5                                                   # each half second
    voice = np.array([[k * 0.25, k * 0.25 + 0.2, 67 + k % 3, 120] for k in range(120)], float)
    loud = lambda stem, group, on, pitch: 0.01 if pitch > 60 else 1.0
    parts = {"bass": [Part("violin", 40, voice), Part("synth lead", 80, bass)], "vocals": [Part("voice", 52, voice)]}
    kept = {line.name: p for _, p, line in plan(parts, level=loud) if line.kept}
    assert set(kept) == {"Vocals", "Bass"} and kept["Bass"].program == 33 and set(kept["Bass"].notes[:, 2]) == {43} and len(kept["Bass"].notes) == 60
    # the recording has the tone one octave lower: the bass is there. Another pitch, or none, does not move it
    heard = lambda key, sings=True: lambda stem, group: Voice(np.full(1000, key), np.full(1000, sings), 0.032) if stem == "bass" else None
    for voice_, key in ((heard(31.2), 31), (heard(55.0), 55), (heard(38.0), 43), (heard(31.2, False), 43)):
        assert set(next(p for _, p, line in plan(parts, level=loud, voice=voice_) if line.name == "Bass").notes[:, 2]) == {key}
    # two notes together: the lower one, but not a doubtful one. A bass plays one note at a time
    two = np.array([[0, 1.5, 40, 100], [0, 1, 52, 100], [1, 2, 28, 20], [1, 2, 45, 100], [2, 3, 47, 90], [3, 4, 40, 90]], float)
    line = next(p for _, p, m in plan({"bass": [Part("electric bass", 33, two)]}) if m.kept).notes
    assert line[:, 2].tolist() == [40, 45, 47, 40] and line[0, 1] == 1.0


def test_soft_notes_in_the_vocals_track_are_not_the_singer():
    voice = notes(40, pitch=64)
    guitar = notes(30, start=30, pitch=71)
    loud = lambda stem, group, on, pitch: (0.02 if pitch == 71 else 0.3 if on % 0.5 < 0.05 else 1.0) if stem == "vocals" else 0.0
    parts = {"vocals": [Part("voice", 52, np.concatenate([voice, guitar]))], "piano": [Part("piano", 0, notes(40, pitch=40))]}
    planned = plan(parts, level=loud)
    kept = {line.name: p for _, p, line in planned if line.kept}
    assert set(kept["Vocals"].notes[:, 2]) == {64} and len(kept["Vocals"].notes) == 40       # the soft start of a note is no reason
    assert any(line.reason == "Instruments that leaked into the Vocals track" and line.notes == 30 for _, _, line in planned)


def test_a_second_bass_in_the_other_track_is_the_left_hand_of_the_piano():
    """Quick quality: a "double bass" that nobody plays was in the list of the tracks."""
    piano, guitar = notes(40, pitch=64), notes(60, start=40, pitch=60)
    parts = {"bass": [Part("electric bass", 33, notes(100, pitch=36))],
             "other": [Part("piano", 0, piano), Part("double bass", 32, notes(20, start=4, pitch=48)), Part("acoustic guitar", 25, guitar)]}
    rows = plan(parts)
    kept = {line.name: p for _, p, line in rows if line.kept}
    assert set(kept) == {"Bass", "Other · piano", "Other · acoustic guitar"} and len(kept["Other · piano"].notes) == 60
    assert next(line.into for _, _, line in rows if not line.kept) == "Other · piano"
    # no bass in the Bass track: it is the bass of the song
    alone = plan({"other": parts["other"]})
    assert "Other · double bass" in {line.name for _, _, line in alone if line.kept}


def test_the_bass_that_the_separation_put_into_the_guitar_track_stays_a_bass():
    """"This Magic Moment" (Ben E. King) and a country song, 2026-12-28: an empty Bass track, and the style had no bass."""
    guitar, bass = notes(100, pitch=64), notes(60, start=2, pitch=40)
    parts = {"guitar": [Part("acoustic guitar", 25, guitar), Part("double bass", 32, bass)]}
    kept = {p.name: len(p.notes) for _, p, line in plan(parts, split=True) if line.kept}
    assert kept == {"acoustic guitar": 100, "double bass": 60}
    both = {**parts, "bass": [Part("electric bass", 33, notes(100, pitch=36))]}               # now these are the low strings of the guitar
    kept = {p.name: len(p.notes) for _, p, line in plan(both) if line.kept}
    assert set(kept) == {"electric bass", "acoustic guitar"} and kept["acoustic guitar"] > 100
    assert {p.name for _, p, line in plan({**parts, "bass": []}) if line.kept} == {"acoustic guitar", "double bass"}
    # a guitar with a left and a right side: the bass is in both
    sides = [Part("acoustic guitar", 25, guitar, group="left"), Part("acoustic guitar", 25, notes(100, start=0.25, pitch=60), group="right"),
             Part("double bass", 32, bass, group="left"), Part("double bass", 32, bass[:40], group="right")]
    kept = [(p.name, p.group, len(p.notes)) for _, p, line in plan({"guitar": sides}, split=True) if line.kept]
    assert kept == [("acoustic guitar", "left", 100), ("acoustic guitar", "right", 100), ("double bass", "", 60)]
