"""The sound that is nearest to each instrument (sounds.py), and how it gets into the MIDI file and the keyboard style."""
import numpy as np
import pytest
import soundfile as sf

from songtomidi import sounds as S
from songtomidi import yamaha as Y
from songtomidi.merge import MergeLine, Part, build_midi

GUITAR = dict.fromkeys(("clean", "crunch", "dist", "jazz", "nylon", "steel"), 0.0)
KIT = dict.fromkeys(("808", "acoustic", "brush", "electronic"), 0.0)


def guitar(name="electric guitar", **near):
    return S.pick(26 if name.startswith("electric") else 24 if name.startswith("acoustic") else 25, False, name, {**GUITAR, **near}) + 1


def test_a_guitar_gets_the_sound_of_the_recording():
    assert guitar(crunch=0.6, dist=0.2, clean=0.2) == 30 and guitar(crunch=0.2, dist=0.6, jazz=0.2) == 31      # overdriven, distorted
    assert guitar(clean=0.6, jazz=0.4) == 28 and guitar(jazz=0.8, clean=0.1, crunch=0.1) == 27                 # clean, jazz
    assert guitar("acoustic guitar", steel=0.9, nylon=0.1) == 26 and guitar("acoustic guitar", nylon=0.9, steel=0.1) == 25
    assert guitar("acoustic guitar", nylon=0.5, steel=0.4, clean=0.1) == 26                                    # not sure: steel strings
    # acoustic or electric: the note writer decides, unless the sound says clearly that it is wrong
    assert guitar("electric guitar", steel=0.7, clean=0.3) == 28 and guitar("electric guitar", steel=0.95, clean=0.05) == 26
    assert guitar("acoustic guitar", dist=0.8, steel=0.2) == 26 and guitar("acoustic guitar", dist=0.95, steel=0.05) == 31
    assert guitar("guitar", dist=0.7, steel=0.3) == 31                                                         # no name: the sound decides


def test_a_drum_machine_is_not_a_drummer():
    kit = lambda **near: S.pick(0, True, "Drums", {**KIT, **near})  # noqa: E731
    assert kit(**{"808": 0.7, "acoustic": 0.3}) == 25 and kit(electronic=0.5, **{"808": 0.3}, acoustic=0.2) == 24
    assert kit(electronic=0.5, acoustic=0.5) == 0 and kit(brush=0.9, acoustic=0.1) == 0 and kit(brush=0.95, acoustic=0.05) == 40


def test_without_a_sure_answer_the_usual_sound_stays():
    usual = lambda program, name="x": S.pick(program, False, name, None) + 1  # noqa: E731
    assert usual(26, "electric guitar") == 28 and usual(24, "acoustic guitar") == 26
    assert usual(44) == 49 and usual(80) == 82 and usual(96) == 100              # not tremolo strings, not "Rain"
    assert usual(0) == 1 and S.pick(0, True, "Drums", None) == 0
    assert S.pick(0, False, "piano", {"bright": 0.1, "egrand": 0.6, "grand": 0.1, "honky": 0.2}) == 0
    bass = lambda **near: S.pick(33, False, "electric bass", {**dict.fromkeys(("finger", "fretless", "pick", "slap"), 0.0), **near}) + 1  # noqa: E731
    assert bass(finger=0.5, pick=0.5) == 34 and bass(pick=0.7, slap=0.3) == 35 and bass(slap=0.7, finger=0.3) == 34 and bass(slap=0.8, pick=0.2) == 38
    for program in range(128):
        assert 0 <= S.pick(program, False, "x", None) < 128


def test_only_the_moments_where_the_part_plays_alone():
    a = np.array([[1.0, 2.0, 60, 90], [2.0, 3.0, 62, 90], [6.0, 6.05, 60, 90]])
    assert S.moments(a, None, 10) == [(pytest.approx(0.98, abs=0.02), pytest.approx(3.1, abs=0.02))]            # too short: left out
    other = np.array([[1.5, 1.8, 40, 90]])
    got = S.moments(a, other, 10)
    assert len(got) == 2 and got[0][1] == pytest.approx(1.48, abs=0.02) and got[1][0] == pytest.approx(2.0, abs=0.02)
    hits = np.array([[1.0, 1.02, 36, 90], [1.3, 1.32, 38, 90]])
    assert S.moments(hits, None, 10, drums=True) == [(pytest.approx(0.98, abs=0.02), pytest.approx(1.7, abs=0.02))]


def test_a_long_part_is_heard_from_the_whole_song(tmp_path):
    rate = 8000
    t = np.arange(rate * 300) / rate
    level = np.where(t < 150, 0.1, 0.2)
    x = level * np.sin(2 * np.pi * 220 * t)
    sf.write(tmp_path / "x.wav", np.stack([x, x * 0.2], 1), rate)
    mono, r, at = S.collect(str(tmp_path / "x.wav"), [(0.0, 300.0)])
    assert r == rate and 55 <= len(mono) / rate <= 61 and at < 30                                               # one minute, from the left
    rms = np.sqrt(np.mean(mono.reshape(-1, len(mono) // 10)[:10] ** 2, 1)) if len(mono) % 10 == 0 else None
    halves = np.sqrt(np.mean(mono[: len(mono) // 3] ** 2)), np.sqrt(np.mean(mono[-len(mono) // 3:] ** 2))
    assert halves[1] / halves[0] == pytest.approx(2, abs=0.2) and (rms is None or len(rms))
    assert S.collect(str(tmp_path / "x.wav"), [(0.0, 1.0)]) is None                                             # too little
    assert S.place(np.ones((10, 1))) == S.place(np.ones((10, 2))) == 64
    assert S.place(np.array([[0.0, 1.0]])) == 127 and S.place(np.array([[1.0, 0.0]])) == 1
    assert S.place(np.array([[1.0, 1.1]])) == 64                                                                # nearly the middle


def planned(tmp_path, monkeypatch, near):
    """A song with an electric guitar (left and right), drums, and strings and a synthesizer in one track."""
    rate = 8000
    t = np.arange(rate * 20) / rate
    for name, gains in {"guitar": (1, 1), "left": (1, 0), "right": (0, 1), "drums": (1, 0.2), "other": (0.3, 1)}.items():
        sf.write(tmp_path / f"{name}.wav", 0.1 * np.sin(2 * np.pi * 220 * t)[:, None] * np.array(gains), rate)
    paths = {("guitar", ""): "guitar", ("guitar", "left"): "left", ("guitar", "right"): "right", ("drums", ""): "drums", ("other", ""): "other"}
    row = lambda a, b, p: np.array([[x, x + 0.9, p, 90] for x in np.arange(a, b)], float)  # noqa: E731
    parts = [("guitar", Part("electric guitar", 26, row(0, 18, 60), group="left")), ("guitar", Part("electric guitar", 26, row(0, 18, 64), group="right")),
             ("drums", Part("Drums", 0, row(0, 18, 36), True)), ("other", Part("string ensemble", 44, row(0, 9, 60))),
             ("other", Part("synth pad", 88, row(8, 10, 72))), ("bass", Part("double bass", 32, row(0, 18, 36)))]
    asked = []

    class Fake:
        def describe(self, x, rate):
            return x

        def compare(self, model, h):
            asked.append(model)
            return near[model]

    monkeypatch.setattr(S, "Ear", Fake)
    rows = [(stem, p, MergeLine(stem, f"{stem.title()} · {p.group or p.name}", len(p.notes), True)) for stem, p in parts]
    return S.choose(rows, {k: str(tmp_path / f"{v}.wav") for k, v in paths.items()}, 20.0), asked


def test_the_sounds_and_the_places_go_into_the_file(tmp_path, monkeypatch):
    near = {"guitar": {**GUITAR, "dist": 0.9, "crunch": 0.1}, "kit": {**KIT, "electronic": 0.9, "808": 0.1}, "strings": {"ens": 0.1, "pizz": 0.9}}
    out, asked = planned(tmp_path, monkeypatch, near)
    assert [p.program for _, p, _ in out] == [30, 30, 24, 45, 89, 32]           # the pad plays alone for 1 s only: the usual pad
    assert sorted(asked) == ["guitar", "guitar", "kit", "strings"]
    assert [p.pan for _, p, _ in out] == [16, 112, 64, S.place(np.array([[0.3, 1.0]])), 64, 64]
    pm = build_midi(out)
    pan = {i.name: [c.value for c in i.control_changes if c.number == 10] for i in pm.instruments}
    assert pan["Guitar left"] == [16] and pan["Guitar right"] == [112] and pan["Drums"] == []
    assert next(i for i in pm.instruments if i.is_drum).program == 24
    tracks = Y.tracks_of(out)
    assert {t["name"]: (t["program"], t["pan"]) for t in tracks}["Guitar · left"] == (30, 16)


def test_a_wrong_name_of_a_guitar_is_corrected(tmp_path, monkeypatch):
    out, _ = planned(tmp_path, monkeypatch, {"guitar": {**GUITAR, "steel": 0.99}, "kit": KIT, "strings": {"ens": 1.0, "pizz": 0.0}})
    assert out[0][1].program == 25 and out[0][1].name == "acoustic guitar"


def test_a_part_that_cannot_be_read_keeps_the_usual_sound(tmp_path):
    rows = [("guitar", Part("electric guitar", 26, np.array([[x, x + 1, 60, 90] for x in range(20)], float)), MergeLine("guitar", "Guitar", 20, True))]
    assert S.choose(rows, {("guitar", ""): str(tmp_path / "not there.wav")}, 20)[0][1].program == 27
    assert S.choose([("song", *rows[0][1:])], {}, 20)[0][1].program == 27       # nothing was separated: there is no sound of this part alone


def test_the_keyboard_starts_with_the_nearest_kit_and_sound():
    first = lambda keyboard, program, drums: Y.voices(keyboard, program, drums)[0]["name"]  # noqa: E731
    assert [first("PSR-SX720", k, True) for k in (0, 24, 25, 40)] == ["StandardKit1", "DanceKit", "AnalogT8Kit", "BrushKit"]
    assert [first("", k, True) for k in (0, 24, 25, 40)] == ["Standard Kit", "Electro Kit", "Analog Kit", "Brush Kit"]
    assert [first("PSR-SX720", k, False) for k in (24, 25, 26, 27, 29, 30)] == [
        "DynamicNylonGtr", "DynamicSteelGtr", "JazzGuitar", "CleanGuitar", "OverdriveGuitar", "DistortionGuitar"]
    assert [first("PSR-SX720", k, False) for k in (33, 34, 35, 37, 45, 80, 81)] == [
        "ElectricBass", "PickBass", "FretlessBass", "FunkBass", "PizzicatoStrings", "SquareLead", "SawLead"]
    for keyboard in ("", *Y.KEYBOARDS):
        for k in range(128):
            assert len({v["id"] for v in Y.voices(keyboard, k, True)}) == len(Y.voices(keyboard, k, True)) >= 8


def test_the_table_of_known_sounds():
    with np.load(S.Path(S.__file__).with_name("sounds.npz")) as f:
        names = {k[:-2]: set(f[k].tolist()) for k in f.files if k.endswith("_n")}
        for k in names:
            assert f[k + "_w"].shape == (len(names[k]), 192) and f[k + "_b"].shape == (len(names[k]),) and np.isfinite(f[k + "_w"]).all()
    assert names["guitar"] == set(GUITAR) and names["kit"] == set(KIT) == set(S.KITS)
    assert {S.model_of(p, False) for p in range(128)} - {""} == set(names) - {"kit"}
    assert names["pad"] | names["organ"] | names["lead"] <= set(S.SOUND)


def test_the_network_tells_sounds_apart():
    pytest.importorskip("torch")
    ear, rate = S.Ear(), 44100
    t = np.arange(rate * 12) / rate
    f0 = np.repeat([220.0, 330.0, 247.0, 165.0], rate * 3)
    phase = np.cumsum(f0) / rate
    env = np.exp(-(t % 0.5) * 3)
    saw = (2 * (phase % 1) - 1) * 0.2
    square = np.sign(np.sin(2 * np.pi * phase)) * 0.2
    a, b = (ear.compare("lead", ear.describe(x.astype(np.float32), rate)) for x in (saw, square))
    assert set(a) == {"saw", "square"} and abs(sum(a.values()) - 1) < 1e-6 and a["saw"] > b["saw"]
    # the same sound gives the same answer, each time and at each sample rate
    x = (env * saw).astype(np.float32)
    once, again, lower = ear.describe(x, rate), ear.describe(x, rate), ear.describe(S.resample(x, rate, 22050), 22050)
    assert np.array_equal(once, again) and np.corrcoef(once, lower)[0, 1] > 0.99


def test_resample():
    t = np.arange(44100) / 44100
    x = np.sin(2 * np.pi * 440 * t) + np.sin(2 * np.pi * 15000 * t)
    y = S.resample(x, 44100, 16000)
    want = np.sin(2 * np.pi * 440 * np.arange(16000) / 16000)
    assert len(y) == 16000 and np.abs(y - want)[100:-100].max() < 0.02                                          # 15 kHz is gone, not folded
