"""The volumes of a style (balance.py): the same loudness for each song and each section, and room for the right hand."""
import copy
import json
from itertools import pairwise

import numpy as np
import pytest
from keyboard import Keyboard
from test_yamaha import backend, raw_of, read, save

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
        assert len(volume) == 1, "the volume of a part changes in the style"
        kind, now, open_, notes = "kit" if part in Y.DRUM_PARTS else None, -raw["meter"] * Y.PPQ, {}, []        # one bar before the first section
        for e in track:
            now += e.time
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
                out[name][part] = BA.loudness(kind, x, (b - a) * s, s) + 40 * np.log10(volume[0] / 100)
    return out


def total(parts):
    return BA._sum_db(parts.values())


MIXES = [{"drums": -20, "bass": -20, "piano": -20}, {"drums": -45, "bass": -42, "piano": -50},
         {"drums": -12, "bass": -35, "piano": -30}, {"drums": -30, "bass": -14, "piano": -33}]


@pytest.mark.parametrize("mix", MIXES)
def test_each_style_is_as_loud_as_the_last_one(raw, mix):
    m = measured(with_mix(raw, **mix))
    main = [total(p) for name, p in m.items() if name.startswith("Main")]
    assert abs(np.mean(main) - (BA.LEAD - BA.UNDER_LEAD)) < 0.6                    # as a loud or a very quiet recording
    for name, p in m.items():
        lo, hi = BA.MAIN_RANGE if name.startswith("Main") else BA.OTHER_RANGE
        assert lo - 0.7 < total(p) - np.mean(main) < hi + 0.7, name                # no jump from section to section


def test_the_balance_follows_the_song_but_no_part_gets_lost_or_covers_the_others(raw):
    even, bass, drums = (measured(with_mix(raw, **m))["Main B"] for m in (MIXES[0], MIXES[3], MIXES[2]))
    assert bass["Bass"] - bass["Rhy2"] > even["Bass"] - even["Rhy2"] > drums["Bass"] - drums["Rhy2"]
    usual = BA.USUAL["bass"][0] - BA.USUAL["drums"][0]
    most = BA.USUAL["bass"][1] + BA.USUAL["drums"][1] + 1.5                        # 1.5: one section, not all
    for m in (even, bass, drums):
        assert abs(m["Bass"] - m["Rhy2"] - usual) < most


def test_a_song_that_was_not_measured_gets_the_usual_balance(raw):
    assert raw["loud"] == {}
    m = measured(raw)
    assert abs(np.mean([total(p) for n, p in m.items() if n.startswith("Main")]) + BA.UNDER_LEAD) < 0.6
    t = BA.targets({"Rhy2": None, "Bass": None, "Chd1": None, "Pad": None})
    assert BA._sum_db(t.values()) == pytest.approx(BA.LEAD - BA.UNDER_LEAD)
    assert t["Rhy2"] - t["Bass"] == pytest.approx(BA.USUAL["drums"][0] - BA.USUAL["bass"][0])
    assert BA.targets({}) == {} and BA.level([], {}, {}, 1.0) == {}


def test_the_velocities_stay_in_the_middle_and_keep_the_accents():
    v = np.array([20.0, 40, 40, 40, 120])
    out = BA.velocities(v, 40, 40, BA.ACCENTS)
    assert out[1] == BA.NOMINAL and out[0] < out[1] < out[4] and out.min() >= BA.VELOCITY[0] and out.max() <= BA.VELOCITY[1]
    quiet, loud = BA.velocities(np.array([40.0]), 40, 80, BA.ACCENTS), BA.velocities(np.array([80.0]), 80, 80, BA.ACCENTS)
    assert 78 < quiet[0] < loud[0] == BA.NOMINAL                                   # a soft verse stays a little softer


def test_a_volume_that_the_user_corrected_stays_for_this_sound(raw, tmp_path, monkeypatch):
    b = backend(tmp_path, monkeypatch, raw)
    b.save_prefs({"keyboard": "PSR-SX720"})
    before = b.yamaha()["volumes"]
    assert set(before) == {"Rhy2", "Bass", "Chd2"} and all(v["auto"] == v["now"] for v in before.values())
    after = b.yamaha_volumes({"set": {"part": "Bass", "value": 40}})["volumes"]
    assert after["Bass"]["now"] == 40 and after["Bass"]["auto"] == before["Bass"]["auto"]
    assert after["Chd2"] == before["Chd2"] and after["Rhy2"] == before["Rhy2"]

    def in_file(part):
        save(b, tmp_path / "out", "style")
        return Keyboard((tmp_path / "out" / "Song - Band.sty").read_bytes()).setup[next(channel for p, _, channel in Y.PARTS if p == part)][7]
    assert in_file("Bass") == 40 and in_file("Chd2") == before["Chd2"]["auto"]
    # the next song, after a new start: the same sound has the same correction, another sound and another keyboard do not
    louder = with_mix(raw, **MIXES[3])
    again = backend(tmp_path, monkeypatch, louder)
    auto = again.yamaha()["volumes"]["Bass"]
    assert auto["auto"] != before["Bass"]["auto"]
    assert auto["now"] == pytest.approx(40 * auto["auto"] / before["Bass"]["auto"], abs=1)
    bass = next(str(t["id"]) for t in raw["tracks"] if t["name"] == "Bass")
    other = again.yamaha_volumes({"chosen": {bass: "0/112/35"}})["volumes"]["Bass"]
    assert other["now"] == other["auto"]
    again.save_prefs({"keyboard": "PSR-SX920"})
    assert all(v["auto"] == v["now"] for v in again.yamaha()["volumes"].values())
    again.save_prefs({"keyboard": "PSR-SX720"})
    assert again.yamaha_volumes({"set": {"part": "Bass", "value": None}})["volumes"]["Bass"]["now"] == auto["auto"]
    assert json.loads((tmp_path / "s.json").read_text())["yamaha_volumes"]["PSR-SX720"] == {}


def test_bad_volumes_are_refused(raw, tmp_path, monkeypatch):
    from songtomidi.gui.server import ApiError

    b = backend(tmp_path, monkeypatch, raw)
    for bad in ({"part": "Nonsense", "value": 5}, {"part": "Bass", "value": "loud"}, {"part": "Bass"}, 7, {"part": "Bass", "value": [1]}):
        with pytest.raises(ApiError):
            b.yamaha_volumes({"set": bad})
    for damaged in ("x", {"other": 3}, {"other": {"0/0/34": "a", "0/0/1": True}}):
        b.settings.data["yamaha_volumes"] = damaged
        assert all(v["auto"] == v["now"] for v in b.yamaha()["volumes"].values())
    assert b.yamaha_volumes({"set": {"part": "Bass", "value": 9999}})["volumes"]["Bass"]["now"] <= 127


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
    assert set(BA.SOUNDS) == {name for name, _ in Y._FAMILY} and BA.KIT_FROM + len(BA.KIT) == 88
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
