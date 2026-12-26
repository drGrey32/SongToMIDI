"""The score sheet (score.py): beats, metre, key, spelling, bars, ties, triplets, drums and MusicXML."""
import re
import types
import xml.etree.ElementTree as ET

import numpy as np
import pytest

from songtomidi import score as S


def band(bpm=100.0, bars=16, beats=4, start=1.37, drift=0.0, seed=1):
    """Drums, bass and a melody in F major with a little human timing."""
    rng = np.random.default_rng(seed)
    q = 60 / bpm

    def t(beat):
        return start + beat * q * (1 + drift * beat / (bars * beats))

    drums, bass, mel = [], [], []
    for b in range(bars):
        for k in range(beats):
            B = b * beats + k
            if k == 0 or (beats == 4 and k == 2):
                drums.append([t(B), t(B) + 0.1, 36, 110])
            if (beats == 4 and k in (1, 3)) or (beats == 3 and k in (1, 2)):
                drums.append([t(B), t(B) + 0.1, 38, 100])
            for e in (0, 0.5):
                drums.append([t(B + e) + rng.normal(0, 0.008), t(B + e) + 0.05, 42, 70])
        root = [41, 46, 48, 41][b % 4]
        for e in range(beats * 2):
            bass.append([t(b * beats + e / 2) + rng.normal(0, 0.01), t(b * beats + e / 2) + q * 0.45, root, 90])
        if b % 2 == 0:
            for i, p in enumerate([65, 67, 69, 70, 72, 74, 76, 77][: beats * 2]):
                mel.append([t(b * beats + i / 2) + rng.normal(0, 0.01), t(b * beats + i / 2) + q * 0.48, p, 80])
        else:
            mel.append([t(b * beats) + 0.01, t(b * beats + 1.5) - 0.02, 72, 80])
            mel.append([t(b * beats + 1.5), t(b * beats + 2) - 0.02, 71, 80])      # B natural in F major
    P = S.PartIn
    return [P("Drums", "drums", True, np.array(drums)), P("Bass", "bass", False, np.array(bass), 33),
            P("Vocals", "vocals", False, np.array(mel), 52)]


def bar_lengths_ok(sc):
    L = sc["beats"] * (18 if sc["compound"] else 12)
    for part in sc["parts"]:
        for st in part["staves"]:
            for voice in st["voices"]:
                assert len(voice) == sc["bars"]
                for bar in voice:
                    if bar is None:
                        continue
                    pos = 0
                    for e in bar:
                        assert e.start == pos and e.dur > 0
                        pos += e.dur
                    assert pos == L


def short(bar):
    return [("R" if not e.get("k") else "") + e["d"] + "." * e.get("dots", 0) + ("~" if e.get("t") else "")
            + ("3" if "tup" in e else "") for e in bar]


@pytest.mark.parametrize("kw, tempo, time", [({}, 100, [4, 4]), ({"beats": 3, "bpm": 140}, 140, [3, 4]),
                                             ({"bpm": 76, "drift": 0.04}, 74, [4, 4])])
def test_tempo_metre_and_key(kw, tempo, time):
    sc = S.build(band(**kw), "Test", "Band")
    assert abs(sc["tempo"] - tempo) <= 2 and sc["time"] == time
    assert sc["key"]["name"] == "F major" and sc["bars"] == 16
    bar_lengths_ok(sc)


def test_the_melody_is_written_exactly():
    v = S.to_view(S.build(band(), "Test", ""))
    names = [p["name"] for p in v["parts"]]
    assert names == ["Vocals", "Bass", "Drums"]                            # score order: voice on top, drums last
    voc = v["parts"][0]["staves"][0]
    assert voc["clef"] == "treble" and voc["octave"] == 0
    bar1, bar2 = voc["voices"][0][0], voc["voices"][0][1]
    assert short(bar1) == ["8"] * 8 and [e["k"][0] for e in bar1] == ["f/4", "g/4", "a/4", "b/4", "c/5", "d/5", "e/5", "f/5"]
    assert bar1[3]["a"] == [None]                                           # Bb is in the key signature
    assert short(bar2) == ["q.", "8", "Rh"] and bar2[1]["k"] == ["b/4"] and bar2[1]["a"] == ["n"]
    bass = v["parts"][1]["staves"][0]
    assert bass["clef"] == "bass" and bass["octave"] == -1 and bass["voices"][0][0][0]["k"] == ["f/3"]   # F2 sounds


def test_drums_are_two_voices_with_cross_heads():
    v = S.to_view(S.build(band(), "Test", ""))
    dr = v["parts"][2]["staves"][0]
    assert dr["clef"] == "percussion"
    hands, feet = dr["voices"][0][0], dr["voices"][1][0]
    assert short(hands) == ["8"] * 8 and hands[0]["k"] == ["g/5"] and hands[0]["h"] == ["x"]
    assert hands[2]["k"] == ["c/5", "g/5"]                                 # snare and hi-hat together
    assert short(feet) == ["q", "Rq", "q", "Rq"] and feet[0]["k"] == ["f/4"]


def test_long_notes_are_tied_and_beats_stay_visible():
    q, s = 60 / 90, 0.5
    notes = [[s, s + 6 * q, 69, 80],                       # six beats: tied over the bar line
             [s + 6 * q, s + 7 * q, 72, 80], [s + 7 * q, s + 8 * q, 71, 80],
             [s + 8.5 * q, s + 10 * q, 72, 80], [s + 10 * q, s + 12 * q, 74, 80]]   # starts off the beat
    drums = [[s + i * q, s + i * q + 0.1, 36 if i % 2 == 0 else 38, 100] for i in range(12)]
    sc = S.build([S.PartIn("Vocals", "vocals", False, np.array(notes), 52), S.PartIn("Drums", "drums", True, np.array(drums))])
    bar_lengths_ok(sc)
    voc = S.to_view(sc)["parts"][0]["staves"][0]["voices"][0]
    assert short(voc[0]) == ["w~"] and short(voc[1]) == ["h", "q", "q"]
    assert voc[1][0].get("c") and voc[1][0]["a"] == [None]                # end of a tie: no accidental again
    assert short(voc[2]) == ["R8", "8~", "q", "h"]                         # a dotted quarter must start on a beat


def test_triplets():
    q, s = 60 / 90, 0.5
    notes = [[s + k * q / 3, s + (k + 1) * q / 3 - 0.02, [64, 67, 71][k % 3], 80] for k in range(12)]
    drums = [[s + i * q, s + i * q + 0.1, 36 if i % 2 == 0 else 38, 100] for i in range(16)]
    sc = S.build([S.PartIn("Vocals", "vocals", False, np.array(notes), 52), S.PartIn("Drums", "drums", True, np.array(drums))])
    bar_lengths_ok(sc)
    bar = S.to_view(sc)["parts"][0]["staves"][0]["voices"][0][0]
    assert short(bar) == ["83"] * 12 and len({e["tup"] for e in bar}) == 4


def test_shuffle_is_twelve_eight():
    q = 60 / 70
    drums, mel = [], []
    for B in range(32):
        drums.append([1 + B * q, 1 + B * q + 0.05, 36 if B % 2 == 0 else 38, 100])
        drums += [[1 + B * q + k * q / 3, 1 + B * q + k * q / 3 + 0.05, 42, 70] for k in range(3)]
        mel += [[1 + B * q, 1 + B * q + 2 * q / 3 - 0.02, 60, 80], [1 + B * q + 2 * q / 3, 1 + B * q + q - 0.02, 62, 80]]
    sc = S.build([S.PartIn("Drums", "drums", True, np.array(drums)), S.PartIn("Guitar", "guitar", False, np.array(mel), 25)])
    bar_lengths_ok(sc)
    assert sc["time"] == [12, 8] and sc["beat"] == "q." and abs(sc["tempo"] - 70) <= 1
    gtr = S.to_view(sc)["parts"][0]["staves"][0]
    assert gtr["clef"] == "treble" and gtr["octave"] == -1 and short(gtr["voices"][0][0]) == ["q", "8"] * 4


def test_eighth_note_beats_become_quarter_notes():
    """Hi-hat eighths at 76 BPM can look like 152 BPM; the bass drum and snare show the real beat."""
    sc = S.build(band(bpm=76), "", "")
    assert abs(sc["tempo"] - 76) <= 1


@pytest.mark.parametrize("midi, fifths, mode, want", [
    (70, -1, "major", ("B", -1, 4)), (71, -1, "major", ("B", 0, 4)), (68, 0, "minor", ("G", 1, 4)),
    (68, 0, "major", ("A", -1, 4)), (66, 1, "major", ("F", 1, 4)), (61, -1, "minor", ("C", 1, 4)),
    (60, 4, "minor", ("B", 1, 3)), (59, -6, "major", ("C", -1, 4)), (63, -3, "major", ("E", -1, 4))])
def test_spelling(midi, fifths, mode, want):
    assert S.spell(midi, fifths, mode) == want


def test_accidentals_hold_to_the_end_of_the_bar_in_one_octave():
    q = 0.5
    notes = [[i * q, (i + 1) * q - 0.02, p, 80] for i, p in enumerate([61, 61, 73, 60, 60, 61, 62, 64] * 4)]
    cmaj = [60, 64, 67, 72, 65, 69, 62, 67, 71, 74, 60, 64, 67, 72, 60, 64]          # C major, long notes
    notes += [[16 + i * 2 * q, 16 + (i + 1) * 2 * q - 0.02, p, 80] for i, p in enumerate(cmaj * 2)]
    drums = [[i * q, i * q + 0.1, 36 if i % 2 == 0 else 38, 100] for i in range(96)]
    sc = S.build([S.PartIn("Piano", "piano", False, np.array(notes), 0), S.PartIn("Drums", "drums", True, np.array(drums))])
    v = S.to_view(sc)
    assert sc["key"]["fifths"] == 0
    rh = v["parts"][0]["staves"][0]["voices"][0]                          # piano right hand: quarter notes
    bar1, bar2 = rh[0], rh[1]
    assert [e["k"][0] for e in bar1] == ["c/4", "c/4", "c/5", "c/4"] and [e["k"][0] for e in bar2] == ["c/4", "c/4", "d/4", "e/4"]
    assert [e["a"][0] for e in bar1] == ["#", None, "#", "n"]             # C#4, C#4, C#5 (other octave), C natural
    assert [e["a"][0] for e in bar2] == [None, "#", None, None]           # a new bar: C natural needs no sign


def test_piano_is_a_grand_staff():
    notes = np.array([[i * 0.5, i * 0.5 + 0.4, p, 80] for i, p in enumerate([72, 48, 76, 43] * 8)])
    sc = S.build([S.PartIn("Piano", "piano", False, notes, 0)])
    st = S.to_view(sc)["parts"][0]["staves"]
    assert [s["clef"] for s in st] == ["treble", "bass"]
    assert all(e.get("k", ["x/5"])[0][-1] in "45" for e in st[0]["voices"][0][0])
    assert all(e.get("k", ["x/3"])[0][-1] in "23" for e in st[1]["voices"][0][0])


def test_empty_and_tiny_input():
    sc = S.build([], "Nothing", "")
    assert sc["bars"] == 1 and sc["parts"] == []
    sc = S.build([S.PartIn("Vocals", "vocals", False, np.array([[1.0, 1.5, 64, 80]]), 52)])
    bar_lengths_ok(sc)
    assert S.to_musicxml(sc).startswith("<?xml")


def test_musicxml_is_well_formed_and_every_bar_is_full():
    sc = S.build(band(), "Test & Co", "The <Band>")
    root = ET.fromstring(S.to_musicxml(sc).split("\n", 2)[2])
    assert root.tag == "score-partwise" and root.find("work/work-title").text == "Test & Co"
    assert root.find("identification/creator").text == "The <Band>"
    parts = root.findall("part")
    assert len(parts) == 3
    bar_ticks = 48
    for part in parts:
        measures = part.findall("measure")
        assert len(measures) == sc["bars"]
        for m in measures:
            pos, end = 0, 0
            for el in m:
                if el.tag == "note" and el.find("chord") is None:
                    pos += int(el.find("duration").text)
                elif el.tag == "backup":
                    pos -= int(el.find("duration").text)
                elif el.tag == "forward":
                    pos += int(el.find("duration").text)
                end = max(end, pos)
            assert end == bar_ticks
    bass = parts[1].find("measure/attributes/clef")
    assert bass.find("sign").text == "F" and bass.find("clef-octave-change").text == "-1"
    first = parts[1].find("measure/note/pitch")
    assert (first.find("step").text, first.find("octave").text) == ("F", "2")    # sounding pitch
    drum = parts[2].find("measure/note")
    assert drum.find("unpitched") is not None and drum.find("instrument") is not None


def test_the_midi_file_gets_the_beats_and_still_sounds_the_same(tmp_path):
    import pretty_midi

    parts = band(bpm=100, drift=0.03)
    sc = S.build(parts, "Test", "")
    pm = pretty_midi.PrettyMIDI(initial_tempo=120.0)
    for p in parts:
        ins = pretty_midi.Instrument(program=0, is_drum=p.is_drum, name=p.name)
        ins.notes = [pretty_midi.Note(int(v), int(pi), float(a), float(b)) for a, b, pi, v in p.notes]
        pm.instruments.append(ins)
    want = sorted(n.start for i in pm.instruments for n in i.notes)
    shift = S.apply_to_midi(pm, sc)
    assert 0 <= shift < 4 * 0.6 * 1.1                                            # less than one bar of silence
    path = tmp_path / "t.mid"
    pm.write(str(path))
    back = pretty_midi.PrettyMIDI(str(path))
    got = sorted(n.start for i in back.instruments for n in i.notes)
    assert np.max(np.abs(np.array(want) + shift - np.array(got))) < 0.01         # the same timing, moved by `shift`
    assert back.time_signature_changes[0].numerator == 4
    assert pretty_midi.key_number_to_key_name(back.key_signature_changes[0].key_number) == "F Major"
    # the first bar of the score starts on a bar line of the MIDI file
    downbeats = back.get_downbeats()
    beats = np.asarray(sc["beat_times"])
    start = beats[sc["downbeat"]] + shift
    assert np.min(np.abs(downbeats - start)) < 0.03


@pytest.mark.parametrize("bpm, start, beats, drift", [(100, 1.37, 4, 0), (100, 0.2, 4, 0), (128, 0.0, 4, 0),
                                                      (140, 0.6, 3, 0), (76, 2.9, 4, 0), (90, 0.4, 4, 0.08)])
def test_a_daw_gets_the_tempo_of_the_song(tmp_path, bpm, start, beats, drift):
    """BandLab and GarageBand read only the first tempo of a MIDI file: it must be the tempo of the song, bar 1 must
    start at 0 s, and the drum hits must fall on the beats of the file."""
    import mido
    import pretty_midi

    parts = band(bpm=bpm, start=start, beats=beats, drift=drift)
    sc = S.build(parts, "Test", "")
    pm = pretty_midi.PrettyMIDI(initial_tempo=120.0)
    for p in parts:
        ins = pretty_midi.Instrument(program=0, is_drum=p.is_drum, name=p.name)
        ins.notes = [pretty_midi.Note(int(v), int(pi), float(a), float(b)) for a, b, pi, v in p.notes]
        pm.instruments.append(ins)
    S.apply_to_midi(pm, sc)
    pm.write(str(tmp_path / "t.mid"))
    tempos = [mido.tempo2bpm(e.tempo) for e in mido.MidiFile(str(tmp_path / "t.mid")).tracks[0] if e.type == "set_tempo"]
    if drift:
        assert abs(tempos[0] - bpm) < 2.5 and len(tempos) > 10                  # a tempo map that follows the song
    else:
        assert len(tempos) == 1 and abs(tempos[0] - bpm) < 0.5                  # one tempo: the song's
    back = pretty_midi.PrettyMIDI(str(tmp_path / "t.mid"))
    kicks = [back.time_to_tick(n.start) / back.resolution for i in back.instruments if i.is_drum
             for n in i.notes if n.pitch == 36]
    assert max(abs(k - round(k)) for k in kicks) < 0.05                        # on the beats
    assert min(kicks) % beats < 0.05                                           # the first kick on a bar line


def test_the_saved_audio_lines_up_with_the_midi_file(tmp_path):
    """"Files to keep": the MP3 and the instrument WAV files move by the same time as the notes."""
    import pretty_midi
    import soundfile as sf

    from songtomidi import audio as A
    from songtomidi import pipeline
    from songtomidi.search import Song
    from songtomidi.state import RunState

    parts = band(bpm=100, start=0.2)
    state = RunState("Song")
    state.score = S.build(parts, "Test", "")
    pm = pretty_midi.PrettyMIDI(initial_tempo=120.0)
    for p in parts:
        ins = pretty_midi.Instrument(program=0, is_drum=p.is_drum, name=p.name)
        ins.notes = [pretty_midi.Note(int(v), int(pi), float(a), float(b)) for a, b, pi, v in p.notes]
        pm.instruments.append(ins)
    x = np.zeros((44100 * 3, 2), np.float32)
    x[44100:44150] = 0.9                                                  # a click at 1.0 s
    sf.write(tmp_path / "drums.wav", x, 44100, subtype="PCM_16")
    A.to_mp3(str(tmp_path / "drums.wav"), str(tmp_path / "song.mp3"), {})
    state.extra_mp3 = str(tmp_path / "song.mp3")
    opts = pipeline.Options(song=Song("Song", "Band", "", 100.0, ""), quality="fast", out_dir=tmp_path / "out",
                            file_name="Band - Song.mid", keep="all")
    pipeline._save(state, opts, pm, {"drums": str(tmp_path / "drums.wav")})
    shift = state.audio_shift
    assert 2.0 < shift < 2.4                               # the first bar line (0.2 s) moves to the start of bar 2
    for f in (tmp_path / "out" / "Band - Song.mp3", tmp_path / "out" / "Band - Song - instrument tracks" / "Drums.wav"):
        y, rate = sf.read(f, always_2d=True)
        assert abs(np.argmax(np.abs(y[:, 0]) > 0.5) / rate - (1.0 + shift)) < 0.005


def test_the_expression_curve_of_a_fade_moves_with_the_notes():
    import pretty_midi

    from songtomidi.score import apply_to_midi

    beats = [0.3 + 0.5 * k for k in range(40)]
    pm = pretty_midi.PrettyMIDI()
    ins = pretty_midi.Instrument(0)
    ins.notes = [pretty_midi.Note(80, 60, b, b + 0.4) for b in beats]
    ins.control_changes = [pretty_midi.ControlChange(11, 127, 0.0), pretty_midi.ControlChange(11, 40, 15.0)]
    pm.instruments.append(ins)
    score = {"beat_times": beats, "beats": 4, "compound": False, "downbeat": 0, "time": (4, 4),
             "key": {"fifths": 0, "mode": "major"}}
    shift = apply_to_midi(pm, score)
    assert [round(c.time, 3) for c in ins.control_changes] == [0.0, round(15.0 + shift, 3)]
    assert abs(ins.notes[0].start - (0.3 + shift)) < 1e-9


def test_a_slower_ending_gets_its_own_beats_but_a_faster_one_does_not():
    from songtomidi.score import beat_grid

    steady = [0.5 * k for k in range(100)]
    slower, faster = list(steady), list(steady)
    for i in range(6):
        slower.append(slower[-1] + 0.5 * 1.08 ** (i + 1))
        faster.append(faster[-1] + 0.5 / 1.08 ** (i + 1))
    at, tempo = beat_grid({"beat_times": slower})
    assert tempo is None and abs(at(50) - 25.0) < 0.01 and abs(at(105) - slower[105]) < 0.01
    at, tempo = beat_grid({"beat_times": faster})
    assert tempo is not None and abs(tempo - 0.5) < 0.01            # one tempo: a faster end is the tracker's mistake


def test_every_note_has_a_length_that_the_sheet_can_show():
    """Chords whose notes end at different times, triplets next to sixteenths, and very short notes."""
    rng = np.random.default_rng(4)
    for case in range(12):
        beats, rows = 0.5 * np.arange(64), []
        for b in range(60):
            div = 3 if case % 2 and rng.random() < 0.4 else 4
            for k in range(div):
                on = max(0.0, beats[b] + 0.5 * k / div + rng.normal(0, 0.02))
                rows += [[on, on + rng.uniform(0.02, 0.9) * rng.choice([0.1, 1]), p, 80] for p in rng.choice(np.arange(48, 76), 3, replace=False)]
        sc = S.build([S.PartIn("Piano", "piano", False, np.array(rows), 0)], grid=types.SimpleNamespace(
            times=beats, numbers=np.arange(64) % 4, meter=4, eighths=False))
        for bar in (b for st in sc["parts"][0]["staves"] for b in st["voices"][0]):
            assert all(e.whole_bar or e.dur in (S.TRIPLET_VALUES if e.tup >= 0 else S.NOTE_VALUES) for e in bar)
        assert not re.search(r"<duration>[125]</duration>", S.to_musicxml(sc))


def test_beats_that_are_smooth_already_stay_as_they_are():
    from songtomidi import beats as B

    k = np.arange(120)
    times = np.where(k < 60, 0.5 * k, 30 + 0.4 * (k - 60)) + np.random.default_rng(1).normal(0, 0.004, 120)     # 120, then 150 BPM
    grid = B.smooth(B.Grid(times, k % 4, 4))
    at, tempo = S.beat_grid({"beat_times": grid.times.tolist(), "smooth": True})
    assert tempo is None and max(abs(at(i) - grid.times[i]) for i in k) == 0
    assert at(-1) < grid.times[0] and at(120) > grid.times[-1]
    line = S.beat_grid({"beat_times": (0.3 + 0.5 * k).tolist(), "smooth": True})
    assert abs(line[1] - 0.5) < 1e-9


def test_small_changes_of_the_tempo_are_no_change():
    """No band is exact: the page says "100 BPM", and "90 to 120 BPM" only when the song really changes its tempo."""
    import pretty_midi

    def song(*bpm):
        pm = pretty_midi.PrettyMIDI(resolution=480)
        pm._tick_scales = [(i * 480, 60.0 / (b * 480)) for i, b in enumerate(bpm)]
        pm.instruments.append(pretty_midi.Instrument(0))
        pm.instruments[0].notes.append(pretty_midi.Note(90, 60, 0.0, sum(60 / b for b in bpm)))
        pm._update_tick_to_time(len(bpm) * 480 + 1)
        return S.tempo_range(pm)
    low, high = song(*[100 + (i % 5 - 2) for i in range(80)])
    assert low == high == pytest.approx(100, abs=0.5)
    low, high = song(*[100] * 80, 90, 80, 70, 60)                              # a slow ending
    assert low == high == pytest.approx(100, abs=0.5)
    low, high = song(*[90] * 40, *[120] * 40)
    assert (round(low), round(high)) == (90, 120)
