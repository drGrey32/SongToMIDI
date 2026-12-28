"""The volumes of a style (balance.py): each instrument is as loud as the others, in each section."""
import copy
from itertools import pairwise

import numpy as np
import pytest
from keyboard import Keyboard
from test_yamaha import backend, raw_of, read, save, volumes

from songtomidi import balance as BA
from songtomidi import yamaha as Y


@pytest.fixture(scope="module")
def raw():
    return raw_of()[0]


def with_mix(raw, seed=0, **db):
    """The same song with another mix: how loud each instrument track is, with a small change from bar to bar."""
    rng = np.random.default_rng(seed)
    out = copy.deepcopy(raw)
    out["loud"] = {k: [v + float(rng.normal(0, 0.5)) for _ in raw["lines"][1:]] for k, v in db.items()}
    return out


def measured(raw, choice=None):
    """Each section of the file: {section: {part: dB}}, from the notes, velocities and volumes that are in the file."""
    mid, marks, tracks = read(Y.midi(raw, choice or {}))
    s = 60 / raw["tempo"] / Y.PPQ
    out = {name: {} for name, _ in marks[:-1]}
    for part, (track, _) in tracks.items():
        volume = [e.value for e in track if e.type == "control_change" and e.control == 7]
        turned = {}                                            # the expression at the start of each section
        assert len(volume) == 1, "the volume of a part changes in the style"
        kind, now, open_, notes = "kit" if part in Y.DRUM_PARTS else None, -raw["meter"] * Y.PPQ, {}, []        # one bar before the first section
        for e in track:
            now += e.time
            if e.type == "control_change" and e.control == 11:
                turned[now] = e.value
            if e.type == "program_change" and kind is None:
                kind = Y.family(e.program)
            if e.type == "note_on":
                open_[e.note] = (now, e.velocity)
            elif e.type == "note_off":
                on, v = open_.pop(e.note)
                notes.append((on, now, e.note, v))
        notes = np.array(notes, float)
        for (name, a), (_, b) in pairwise(marks):
            x = notes[(notes[:, 0] >= a) & (notes[:, 0] < b)]
            if len(x):
                out[name][part] = BA.loudness(kind, x, (b - a) * s, s) + 40 * np.log10(volume[0] / 100 * turned[a] / 127)
    return out


MIXES = [{"drums": -20, "bass": -20, "piano": -20}, {"drums": -45, "bass": -42, "piano": -50},
         {"drums": -12, "bass": -35, "piano": -30}, {"drums": -30, "bass": -14, "piano": -33}]


@pytest.mark.parametrize("mix", [{}, *MIXES])
def test_no_instrument_is_loud_or_quiet_next_to_the_others(raw, mix):
    """While they play, all instruments are equally loud in each section, also when the recording has one in front (owner, 2026-12-26)."""
    c = Y.check(with_mix(raw, **mix), {})
    sections, _, auto, _, _ = Y._levelled(raw, c)
    beat_s, kinds = Y._beat_s(raw), Y._arrange(raw, c)[2]
    for s in (s for s in sections if s["name"].startswith("Main")):
        loud = {p: BA.playing(kinds[p], [(x, s["beats"])], beat_s) + 40 * np.log10(auto[p] / 100 * s["expression"][p] / 127)
                for p, x in s["notes"].items()}
        assert loud and max(abs(x - BA.EACH) for x in loud.values()) < 0.7, (s["name"], loud)
    assert BA.level([], {}, 1.0) == {}


def test_an_instrument_that_is_switched_off_changes_no_other_one(raw):
    c = Y.check(raw, {})
    _, _, auto, _, _ = Y._levelled(raw, c)
    for t in (t for t in raw["tracks"] if t["part"]):
        less = volumes(raw, {"parts": {str(t["id"]): ""}})
        assert less == {p: v for p, v in auto.items() if p != t["part"]}


def test_a_section_with_few_notes_is_as_loud_as_a_full_one():
    """The volume is for the softest section, and the expression turns the part down in the others."""
    chord = lambda pitches: np.array([[b, b + 1, p, 90] for b in range(16) for p in pitches], float)
    rows = [{"name": n, "beats": 16, "notes": {"Chd1": chord(p)}}
            for n, p in (("Main A", (60,)), ("Main B", (48, 52, 55, 60, 64)), ("Fill A", (48, 52, 55, 60)))]
    volume = BA.level(rows, {"Chd1": "clean"}, 0.5)["Chd1"]
    turned = [s["expression"]["Chd1"] for s in rows]
    assert turned[0] == turned[2] == 127 and turned[1] < 115 and volume < 127                # a fill has the volume of its Main


def test_a_main_is_as_loud_at_its_end_as_at_its_start():
    """Owner, 2026-12-28: "can one part be quiet in the beginning then gets more busy at the end and gets quieter again when it loops"."""
    bars = lambda x: [BA.loudness("piano", x[(x[:, 0] >= b * 4) & (x[:, 0] < b * 4 + 4)], 2.0, 0.5) for b in range(4)]
    notes = np.array([[b * 4 + k / (1 + b), b * 4 + k / (1 + b) + 0.2, 60, 90] for b in range(4) for k in range(4 * (1 + b))], float)
    quiet = {"beats": 16, "expression": {"Chd1": 127, "Pad": 127}, "notes": {"Chd1": notes.copy(), "Pad": np.zeros((0, 4))}}
    assert np.ptp(bars(notes)) > 5
    BA.even(quiet, {"Chd1": 100, "Pad": 100}, {"Chd1": "piano", "Pad": "pad"}, 4, 0.5)
    assert np.ptp(bars(quiet["notes"]["Chd1"])) <= 2 * BA.EVEN + 0.3 and np.array_equal(quiet["notes"]["Chd1"][:, :3], notes[:, :3])
    same = {"beats": 4, "expression": {"Chd1": 100}, "notes": {"Chd1": notes[:4].copy()}}
    BA.even(same, {"Chd1": 100}, {"Chd1": "piano"}, 4, 0.5)
    assert np.array_equal(same["notes"]["Chd1"], notes[:4])


def test_an_instrument_with_few_notes_is_not_louder():
    """Four beats of a chord in 16 beats, or in all of them: the same loudness while it plays."""
    chord = lambda beats: np.array([[b, b + 1, p, 90] for b in beats for p in (60, 64, 67)], float)
    few, many = (BA.playing("steel", [(chord(x), 16)], 0.5) for x in (range(4), range(16)))
    assert few == pytest.approx(many, abs=0.1)
    quiet = chord(range(16))
    quiet[12:, 3] = 20                                                            # and a soft tail is a pause
    assert BA.playing("steel", [(quiet, 16)], 0.5) == pytest.approx(many, abs=0.1)
    assert BA.playing("steel", [(np.array([[0.0, 8, 60, 90]]), 8)], 0.5) < BA.playing("steel", [(np.array([[0.0, 1, 60, 90]]), 8)], 0.5)


def test_the_velocities_stay_in_the_middle_and_keep_the_accents():
    v = np.array([20.0, 40, 40, 40, 120])
    out = BA.velocities(v, BA.ACCENTS, 40.0)
    assert out[1] == BA.NOMINAL and out[0] < out[1] < out[4] and out.min() >= BA.VELOCITY[0] and out.max() <= BA.VELOCITY[1]


def test_a_level_that_the_user_moved_goes_into_the_file_and_stays_with_the_song(raw, tmp_path, monkeypatch):
    b = backend(tmp_path, monkeypatch, raw)
    b.save_prefs({"keyboard": "PSR-SX720"})
    auto = volumes(raw, {"keyboard": "PSR-SX720"})
    assert set(auto) == {"Rhy2", "Bass", "Chd2"}
    bass = next(str(t["id"]) for t in raw["tracks"] if t["name"] == "Bass")

    def in_file(choice):
        b.yamaha_choice_keep(choice)
        save(b, tmp_path / "out", "style")
        setup = Keyboard((tmp_path / "out" / "Song - Band.sty").read_bytes()).setup
        return {p: setup[channel][7] for p, _, channel in Y.PARTS if p in auto}
    assert in_file({}) == auto
    choice = {"levels": {bass: 40 * np.log10(40 / auto["Bass"])}}
    assert in_file(choice) == {**auto, "Bass": 40} and b.yamaha()["choice"]["levels"] == choice["levels"]
    assert b.yamaha_loud(choice)["loud"] == b.yamaha_loud({})["loud"]              # the automatic level stays
    # another sound: as much softer as before
    other = {**choice, "chosen": {bass: "0/112/35"}}
    moved = 40 * np.log10(in_file(other)["Bass"] / volumes(raw, {**other, "keyboard": "PSR-SX720"})["Bass"])
    assert moved == pytest.approx(choice["levels"][bass], abs=0.4)
    assert "levels" not in backend(tmp_path, monkeypatch, raw).yamaha()["choice"]                                  # the next song


def test_a_level_that_is_not_a_number(raw, tmp_path, monkeypatch):
    from songtomidi.gui.server import ApiError

    b = backend(tmp_path, monkeypatch, raw)
    bass = next(t["id"] for t in raw["tracks"] if t["name"] == "Bass")
    for bad in ({str(bass): "loud"}, {str(bass): [1]}, 7, "x"):
        with pytest.raises(ApiError):
            b.yamaha_loud({"levels": bad})
    for level, value in ((999, 127), (-999, 1), (float("inf"), 127), (float("nan"), None)):
        _, _, auto, final, _ = Y._levelled(raw, Y.check(raw, {"levels": {str(bass): level, "77": 5}}))
        assert final == {**auto, "Bass": value or auto["Bass"]}


def test_how_loud_the_tracks_are_in_each_bar(tmp_path):
    import soundfile as sf

    rate, t = 44100, np.arange(44100 * 4) / 44100
    tone = 0.1 * np.sin(2 * np.pi * 997 * t) * np.where(t < 2, 1, 2)
    sf.write(tmp_path / "a.wav", np.stack([tone, tone], 1), rate, subtype="FLOAT")
    got = BA.heard({"bass": str(tmp_path / "a.wav")}, [0.0, 1.0, 2.0, 3.0, 4.0, 5.0])["bass"]
    # ITU-R BS.1770: a sine of 997 Hz at level x in both channels has 0.691 dB more than its power
    assert got[0] == pytest.approx(10 * np.log10(2 * 0.1 ** 2 / 2) + 0.691, abs=0.1)
    assert got[2] - got[1] == pytest.approx(6.02, abs=0.1) and got[4] < -90       # past the end of the file: silence
    w = 10 * np.log10(BA.weighting(rate, rate)[[30, 997, 10000]])
    assert w[0] < -5 and w[1] == pytest.approx(0.691, abs=0.05) and w[2] == pytest.approx(4.0, abs=0.1)


def test_the_table_has_each_kind_of_sound():
    assert set(BA.SOUNDS) == {name for name, _ in BA.FAMILIES} and BA.KIT_FROM + len(BA.KIT) == 88
    for level, length in BA.SOUNDS.values():
        assert len(level) == len(BA.PITCHES) and len(length) == len(BA.LENGTHS) and length[2] == 0
    assert BA.energy("kit", [0, 127], [1, 1], [100, 100]).shape == (2,)           # a drum note that is not in the table


def test_the_test_song_measures_a_keyboard(tmp_path):
    """tools/keyboard_volumes.py: a recording of its song gives back how loud each sound is."""
    import importlib.util
    from pathlib import Path

    import soundfile as sf

    spec = importlib.util.spec_from_file_location("keyboard_volumes", Path(__file__).parents[1] / "tools" / "keyboard_volumes.py")
    kv = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(kv)
    rows, rng, rate = kv.events("PSR-SX720"), np.random.default_rng(4), 16000
    assert rows[-1]["at"] < 220                                                    # a WAV file under 30 MB
    sounds = {k: float(rng.uniform(-8, 8)) for k in {e["key"] for e in rows}}
    x = rng.normal(0, 1e-5, int((rows[-1]["at"] + 6) * rate))                      # it starts 2.345 s late, with a little noise
    for e in rows:
        want = float(BA.energy(e["kind"], e["pitch"], kv.NOTE, kv.VELOCITY)) + sounds[e["key"]] - 40
        n = int(0.3 * rate)
        a = int((e["at"] + 2.345) * rate)
        x[a: a + n] += 10 ** (want / 20) * np.sqrt(2 / 0.3) * np.sin(2 * np.pi * 997 * np.arange(n) / rate)
    sf.write(tmp_path / "r.wav", x, rate, subtype="FLOAT")
    got, middle = kv.read(str(tmp_path / "r.wav"), "PSR-SX720"), np.median(list(sounds.values()))
    assert set(got) == set(sounds) and max(abs(got[k] - v + middle) for k, v in sounds.items()) < 0.3

    import io

    import mido

    mid = mido.MidiFile(file=io.BytesIO(kv.make("PSR-SX720")))
    now, bank, played = 0, {}, []
    for m in mid.tracks[0]:
        now += m.time
        if m.type == "control_change" and m.control in (0, 32):
            bank.setdefault(m.channel, {})[m.control] = m.value
        elif m.type == "program_change":
            bank[m.channel]["program"] = m.program + 1
        elif m.type == "note_on":
            b = bank[m.channel]
            played.append((round(now / 960, 2), f"{b[0]}/{b[32]}/{b['program']}", m.note))
    assert played == [(round(e["at"], 2), e["key"], e["pitch"]) for e in rows]


def test_the_drums_of_a_fill_do_not_jump_out():
    """Next to a Main with a few soft hits, a roll of the snare was 7 to 10 dB louder (2026-12-27)."""
    few = np.array([[b, b + 0.1, 42, 90] for b in range(0, 16, 2)], float)
    roll = np.array([[k / 4, k / 4 + 0.1, 38, 90] for k in range(16)], float)
    rows = [{"name": "Main A", "beats": 16, "notes": {"Rhy2": few}}, {"name": "Fill A", "beats": 4, "notes": {"Rhy2": roll}}]
    volume = BA.level(rows, {"Rhy2": "kit"}, 0.5)["Rhy2"]
    loud = [BA.playing("kit", [(s["notes"]["Rhy2"], s["beats"])], 0.5) + 40 * np.log10(volume / 100 * s["expression"]["Rhy2"] / 127) for s in rows]
    assert loud[1] - BA.EACH <= BA.FILL_OVER + 0.3


def test_the_groove_goes_on_in_a_fill_and_only_the_roll_gets_softer():
    hats = [[k / 2, k / 2 + 0.1, 42, 40] for k in range(8)] + [[0, 0.1, 36, 60], [2, 2.1, 36, 60]]
    roll = [[2 + k / 4, 2.1 + k / 4, 38, 120] for k in range(8)]
    rows = [{"name": "Main A", "beats": 4, "notes": {"Rhy2": np.array(hats, float)}},
            {"name": "Fill A", "beats": 4, "notes": {"Rhy2": np.array([h for h in hats if h[0] < 2] + roll, float)}},
            {"name": "Intro 1", "beats": 4, "notes": {"Rhy2": np.array([[2, 2.1, 42, 100]], float)}}]
    BA.level(rows, {"Rhy2": "kit"}, 0.5)
    main, fill, intro = (s["notes"]["Rhy2"] for s in rows)
    same = lambda x: x[(x[:, 0] < 1.9)]
    assert np.allclose(same(main)[:, 2:], same(fill)[:, 2:]) and rows[0]["expression"] == rows[1]["expression"]
    loud = lambda i: BA.playing("kit", [(rows[i]["notes"]["Rhy2"], 4)], 0.5) + 40 * np.log10(rows[i]["expression"]["Rhy2"] / 127)
    assert loud(1) <= loud(0) + BA.FILL_OVER + 0.1
    hit = lambda i, x: 40 * np.log10(x[0, 3] * rows[i]["expression"]["Rhy2"] / 127)
    assert hit(2, intro) <= hit(0, main[main[:, 2] == 42]) + BA.FILL_OVER + 0.5                    # one hit of a hi-hat does not jump out


def a_song():
    """A MIDI file with a loud and a soft instrument, and two drum tracks."""
    import pretty_midi

    pm = pretty_midi.PrettyMIDI()
    for name, program, drums, pitch, velocity, held in (
            ("Lead", 30, False, 64, 110, 0.9), ("Piano", 0, False, 60, 40, 0.2), ("Bass", 33, False, 36, 100, 0.5),
            ("Drums", 0, True, 38, 90, 0.1), ("Percussion", 0, True, 82, 40, 0.1)):
        ins = pretty_midi.Instrument(program, drums, name)
        ins.notes = [pretty_midi.Note(velocity, pitch, i, i + held) for i in range(20)]
        pm.instruments.append(ins)
    return pm


def loud_tracks(pm):
    out = []
    for i in pm.instruments:
        notes = np.array([[n.start, n.end, n.pitch, n.velocity] for n in i.notes])
        volume = [c.value for c in i.control_changes if c.number == 7]
        assert len(volume) == 1
        out.append(BA.playing("kit" if i.is_drum else BA.family(i.program), [(notes, 20.0)], 1.0) + 40 * np.log10(volume[0] / 100))
    return out


def test_all_tracks_of_the_midi_file_are_equally_loud():
    pm = a_song()
    BA.song(pm)
    assert np.ptp(loud_tracks(pm)) < 0.6
    drums = [i for i in pm.instruments if i.is_drum]                                   # one channel has one volume
    assert drums[0].control_changes[0].value == drums[1].control_changes[0].value


def test_a_midi_file_of_the_history_gets_its_volumes_one_time():
    import io

    import pretty_midi

    pm, old = a_song(), io.BytesIO()
    pm.write(old)
    new = BA.with_volumes(old.getvalue())
    again = pretty_midi.PrettyMIDI(io.BytesIO(new))
    assert np.ptp(loud_tracks(again)) < 0.6 and BA.with_volumes(new) == new
    notes = lambda pm: [[(n.pitch, round(n.start, 3)) for n in i.notes] for i in pm.instruments]
    assert notes(again) == notes(pm)
    assert BA.with_volumes(b"no MIDI file") == b"no MIDI file"
