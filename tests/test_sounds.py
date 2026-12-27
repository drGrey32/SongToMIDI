"""The sound that is nearest to each instrument (sounds.py), and how it gets into the MIDI file and the keyboard style."""
import numpy as np
import pytest
import soundfile as sf

from songtomidi import keyboards as K
from songtomidi import library as L
from songtomidi import sounds as S
from songtomidi import yamaha as Y
from songtomidi.merge import MergeLine, Part, build_midi

KIT = dict.fromkeys(("808", "acoustic", "brush", "electronic"), 0.0)


def test_a_drum_machine_is_not_a_drummer():
    kits = lambda rock=False, **near: S.kits({**KIT, **near}, rock)
    assert kits(**{"808": 0.7, "acoustic": 0.3})[0] == "808kit" and kits(electronic=0.5, **{"808": 0.3}, acoustic=0.2)[0] == "dancekit"
    assert kits(electronic=0.5, acoustic=0.5)[0] == "kit" and "dancekit" in kits(electronic=0.5, acoustic=0.5)
    assert kits(brush=0.9, acoustic=0.1)[0] == "kit" and kits(brush=0.95, acoustic=0.05)[0] == "brushkit"
    assert kits(acoustic=1.0)[1] == "roomkit" and kits(True, acoustic=1.0)[1] == "rockkit" and S.kits(None)[0] == "kit"
    for near in ({"808": 0.9}, {"electronic": 0.9}, {"brush": 0.97}, {"acoustic": 1.0}, {"brush": 0.6}):
        found = kits(**near)
        assert len(found) == len(set(found)) and all(L.index()[k].get("kit") for k in found)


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


def planned(tmp_path, monkeypatch, guitar=("cleanchorus", "clean"), kit=None):
    """A song with an electric guitar (left and right), drums, and strings and a synthesizer in one track."""
    rate = 8000
    t = np.arange(rate * 20) / rate
    for name, gains in {"guitar": (1, 1), "left": (1, 0), "right": (0, 1), "drums": (1, 0.2), "other": (0.3, 1)}.items():
        sf.write(tmp_path / f"{name}.wav", 0.1 * np.sin(2 * np.pi * 220 * t)[:, None] * np.array(gains), rate)
    paths = {("guitar", ""): "guitar", ("guitar", "left"): "left", ("guitar", "right"): "right", ("drums", ""): "drums", ("other", ""): "other"}
    row = lambda a, b, p: np.array([[x, x + 0.9, p, 90] for x in np.arange(a, b)], float)
    parts = [("guitar", Part("electric guitar", 26, row(0, 18, 60), group="left")),
             ("guitar", Part("electric guitar", 26, row(0, 18, 64), group="right")),
             ("drums", Part("Drums", 0, row(0, 18, 36), True)), ("other", Part("string ensemble", 44, row(0, 14, 60))),
             ("other", Part("synth pad", 88, row(13, 15, 72))), ("bass", Part("double bass", 32, row(0, 18, 36)))]

    class Fake:
        """It hears that each instrument sounds like the kinds that the test gives."""

        def describe(self, x, rate):
            return x

        def compare(self, model, h):
            if model == "kit":
                return {**KIT, **(kit or {"acoustic": 1.0})}
            return {"nylon": 0.2, "steel": 0.2, "clean": 0.2, "jazz": 0.1, "crunch": 0.2, "dist": 0.1}

        def differences(self, song, rate, played, played_rate):
            assert abs(len(song) / rate - 10) < 0.01 and all(len(x) == 10 * played_rate for x in played)
            kinds = [k for k in L.choices(Fake.program) for _ in L.index()[k]["at"]]
            assert len(kinds) == len(played)
            liked = list(guitar) if Fake.program == 26 else ["slowstrings", "pizzicato"]
            return np.array([1.0 + 4 * liked.index(k) if k in liked else 20.0 for k in kinds])

    rank = S.rank

    def spy(ear, path, heard, notes, others, seconds, program, *rest):
        Fake.program = program
        return rank(ear, path, heard, notes, others, seconds, program, *rest)

    monkeypatch.setattr(S, "Ear", Fake)
    monkeypatch.setattr(S, "rank", spy)
    rows = [(stem, p, MergeLine(stem, f"{stem.title()} · {p.group or p.name}", len(p.notes), True)) for stem, p in parts]
    return S.choose(rows, {k: str(tmp_path / f"{v}.wav") for k, v in paths.items()}, 20.0, lambda: None)


def test_the_sounds_and_the_places_go_into_the_file(tmp_path, monkeypatch):
    out = planned(tmp_path, monkeypatch)
    near = [p.near for _, p, _ in out]
    assert near[0][:2] == ("cleanchorus", "clean") and near[0] == near[1] and set(near[0]) == set(L.choices(26))
    assert near[2][0] == "kit" and near[3][:2] == ("slowstrings", "pizzicato")
    assert near[4][0] == "warmpad" and near[5] == tuple(L.usual(32))              # the pad plays alone for 1 s only, and the bass has no sound
    assert [p.program for _, p, _ in out] == [27, 27, 0, 49, 89, 32]
    assert [p.pan for _, p, _ in out] == [16, 112, 64, S.place(np.array([[0.3, 1.0]])), 64, 64]
    pm = build_midi(out)
    pan = {i.name: [c.value for c in i.control_changes if c.number == 10] for i in pm.instruments}
    assert pan["Guitar left"] == [16] and pan["Guitar right"] == [112] and pan["Drums"] == []
    tracks = {t["name"]: t for t in Y.tracks_of(out)}
    assert tracks["Guitar · left"]["near"][0] == "cleanchorus" and tracks["Guitar · left"]["pan"] == 16
    assert [v["name"] for v in Y.voices("PSR-SX720", tracks["Guitar · left"])][:2] == ["BrightChorus", "FingerChorus"]


def test_a_distorted_guitar_and_a_drum_machine(tmp_path, monkeypatch):
    out = planned(tmp_path, monkeypatch, ("heavy", "distortion"), {"electronic": 0.9})
    assert out[0][1].program == 30 and out[2][1].program == 24 and out[2][1].near[0] == "dancekit"
    assert next(i for i in build_midi(out).instruments if i.is_drum).program == 24
    rock = planned(tmp_path, monkeypatch, ("heavy", "distortion"))
    assert rock[2][1].near[:2] == ("kit", "rockkit")                              # the drums of a rock song


def test_the_note_writer_knows_acoustic_from_electric(tmp_path, monkeypatch):
    out = planned(tmp_path, monkeypatch, ("steel",))
    assert out[0][1].near[0] == "steel" and out[0][1].name == "acoustic guitar" and out[0][1].program == 25      # clearly wrong: corrected
    monkeypatch.setattr(S, "OTHER_GUITAR", 1000.0)
    assert planned(tmp_path, monkeypatch, ("steel",))[0][1].near[0] == "clean"


def test_a_part_that_cannot_be_read_keeps_the_usual_sound(tmp_path):
    rows = [("guitar", Part("electric guitar", 26, np.array([[x, x + 1, 60, 90] for x in range(20)], float)),
             MergeLine("guitar", "Guitar", 20, True))]
    electric = tuple(L.usual(26, "electric guitar"))                              # never the sound of an acoustic guitar
    assert electric[0] == "clean" and L.usual(26, "acoustic guitar")[0] == "steel"
    assert S.choose(rows, {("guitar", ""): str(tmp_path / "not there.wav")}, 20, lambda: None)[0][1].near == electric
    # nothing was separated: there is no sound of this part alone
    got = S.choose([("song", *rows[0][1:])], {}, 20, lambda: None)[0][1]
    assert got.near == electric and got.name == "electric guitar" and got.program == L.index()["clean"]["program"]


def test_guitars_that_never_play_alone(tmp_path, monkeypatch):
    """Two guitars and a "synth lead" in the Guitar track, all at the same time: the app hears the complete track, and the names count."""
    rate = 8000
    x = 0.1 * np.sin(2 * np.pi * 220 * np.arange(rate * 20) / rate)
    for name in ("guitar", "other"):
        sf.write(tmp_path / f"{name}.wav", x, rate)
    row = lambda p: np.array([[t, t + 0.9, p, 90] for t in range(18)], float)
    asked = []

    class Fake:
        def describe(self, x, rate):
            return x

        def compare(self, model, h):
            return {"nylon": 0.05, "steel": 0.05, "clean": 0.05, "jazz": 0.05, "crunch": 0.3, "dist": 0.5}

        def differences(self, song, rate, played, played_rate):
            asked.append(len(played))
            return np.full(len(played), 10.0)

    monkeypatch.setattr(S, "Ear", Fake)
    parts = lambda stem: [(stem, Part(n, p, row(at), group=""), MergeLine(stem, f"{stem.title()} · {n}", 18, True))
                          for n, p, at in (("electric guitar", 26, 60), ("acoustic guitar", 24, 64), ("synth lead", 81, 72))]
    out = S.choose(parts("guitar"), {("guitar", ""): str(tmp_path / "guitar.wav")}, 20.0, lambda: None)
    assert out[0][1].near[0] in S.DRIVEN and out[0][1].name == "electric guitar" and asked
    # the whole Guitar track sounds electric: the "acoustic" guitar in it is an electric one too
    assert out[1][1].name == "electric guitar" and out[1][1].near[0] in S.DRIVEN
    monkeypatch.setattr(S, "NOT_ACOUSTIC", 0.05)
    kept = S.choose(parts("guitar"), {("guitar", ""): str(tmp_path / "guitar.wav")}, 20.0, lambda: None)
    assert kept[1][1].name == "acoustic guitar"
    # in the Other track, the lead always plays with the guitars: nothing to hear, so the names give the sounds
    asked.clear()
    out = S.choose(parts("other"), {("other", ""): str(tmp_path / "other.wav")}, 20.0, lambda: None)
    assert [p.near[0] for _, p, _ in out[:2]] == ["clean", "steel"] and not asked


def test_an_acoustic_verse_and_distorted_choruses(tmp_path, monkeypatch):
    """The acoustic guitar plays alone for 30 s, then a loud distorted guitar for 90 s: the acoustic one keeps its sound."""
    rate = 8000
    t = np.arange(rate * 120) / rate
    sf.write(tmp_path / "guitar.wav", np.where(t < 30, 0.1 * np.sin(2 * np.pi * 220 * t), 0.4 * np.sin(2 * np.pi * 1760 * t)), rate)
    row = lambda a, b, p: np.array([[x, x + 0.9, p, 90] for x in range(a, b)], float)

    class Fake:
        def describe(self, x, rate):
            return float(np.mean(np.abs(np.diff(np.sign(x)))) * rate / 4)                        # about the frequency

        def compare(self, model, h):
            wood = 0.96 if h < 500 else 0.06
            return {"nylon": wood / 2, "steel": wood / 2, "clean": 0.01, "jazz": 0.01, "crunch": 0.01, "dist": 0.97 - wood}

        def differences(self, song, rate, played, played_rate):
            return np.full(len(played), 10.0)

    monkeypatch.setattr(S, "Ear", Fake)
    parts = [("guitar", Part("acoustic guitar", 24, row(0, 30, 60), group=""), MergeLine("guitar", "Guitar · acoustic guitar", 30, True)),
             ("guitar", Part("electric guitar", 26, row(30, 120, 52), group=""), MergeLine("guitar", "Guitar · electric guitar", 90, True))]
    out = S.choose(parts, {("guitar", ""): str(tmp_path / "guitar.wav")}, 120.0, lambda: None)
    assert out[0][1].name == "acoustic guitar" and out[0][1].near[0] in L.ACOUSTIC and out[1][1].near[0] in S.DRIVEN


def test_the_windows_are_where_the_part_plays_alone():
    a = np.array([[x, x + 0.8, 60, 90] for x in np.arange(5, 60, 1.0)])
    other = np.array([[x, x + 1.0, 40, 90] for x in np.arange(0, 40, 1.0)])
    starts = S.windows(a, other, 70)
    assert len(starts) == 2 and min(starts) >= 34 and abs(starts[0] - starts[1]) >= 10
    assert S.windows(a[:3], None, 70) == [] and S.windows(a, np.array([[0, 70, 40, 90.0]]), 70) == []


def test_the_library_has_a_sound_for_each_kind():
    index = L.index()
    assert {k for kinds in L.CHOICES.values() for k in kinds} | L.RARE | L.USUAL | S.DRIVEN <= set(index)
    assert {k for rules in K._RULES.values() for _, k in rules} - {""} <= set(index)
    assert set(L.WORDS) <= set(index) and {k for kinds in L.CHOICES.values() for k in kinds if len(kinds) > 2} - set(L.WORDS) <= {
        "ukulele", "mandolin", "accordion", "rain", "soundtrack", "startheme", "calliope", "chifflead", "charang", "voxlead", "basslead"}
    for program in range(128):
        assert L.usual(program) == [] or L.usual(program)[0] in index
        assert set(L.choices(program)) == set(L.usual(program))
    assert L.usual(26)[0] in ("clean", "steel") and L.usual(0)[0] == "grand" and L.usual(33)[0] == "fingerbass"
    for kind, row in index.items():
        for which in range(len(row["at"])):
            x = L.notes_of(kind, which)
            assert len(x) == len(L.HITS if row.get("kit") else L.PERCUSSION if kind == "percussion" else row["pitches"])
            assert np.abs(x).max() > 0.02, kind


def test_the_library_plays_the_notes():
    rate = L.RATE
    x = L.play("sinelead", [[1.0, 4.0, 69, 100]], 6.0)                              # longer than the recorded note
    assert len(x) == 6 * rate and np.abs(x[: int(0.99 * rate)]).max() < 1e-6 and np.abs(x[int(4.2 * rate):]).max() < 1e-3
    held = x[int(3 * rate): int(3.5 * rate)]
    assert abs(np.argmax(np.abs(np.fft.rfft(held))) * 2 - 440) <= 4 and np.sqrt(np.mean(held ** 2)) > 0.01
    kit = L.play("kit", [[0.5, 0.6, 35, 100], [1.0, 1.1, 40, 100], [2.0, 2.1, 90, 100]], 3.0)
    level = [np.abs(kit[int(a * rate): int((a + 0.1) * rate)]).max() for a in (0.2, 0.5, 1.0, 2.05)]
    assert level[1] > 0.05 and level[2] > 0.05 and level[0] < 1e-6 and level[3] < 0.02     # a note that is no drum is silent


def test_the_name_of_a_sound_tells_its_kind():
    kind = lambda group, name, program=1, msb=0: K.kind_of(group, name, msb, program)
    assert kind("E.Guitar", "SeventiesChorus") == "cleanchorus" and kind("Guitar", "50sHeavyRock") == "heavy"
    assert kind("E.Guitar", "CleanGuitar") == "clean"
    assert kind("A.Guitar", "SpanishGuitar") == "nylon" and kind("A.Guitar", "12StringPicked") == "steel12"
    assert kind("Guitar & Bass", "Deep Sub", 30) == "subbass"
    assert kind("Piano & E.Piano", "SuitcasePhaser") == "rhodesphaser" and kind("Piano & E.Piano", "ConcertGrand") == "grand"
    assert kind("Piano", "Vintage Electric Piano") == "wurli"
    assert kind("Organ & Accordion", "WhiterBars JS", 28) == "softorgan" and kind("Organ", "Bandoneon", 24) == "bandoneon"
    assert kind("Choir & Pad", "BoysChoirOoh", 50) == "choirooh" and kind("Choir & Pad", "80sBalladPad", 55) == "warmpad"
    assert kind("Drum kits", "AnalogT8Kit", 59, 127) == "808kit" and kind("Drum kits", "RealBrushesKit", 42, 127) == "brushkit"
    assert kind("GM & XG: Guitar", "OverdrivenGuitar", 30) == "overdrive" and kind("XGlite", "Pick Bass", 35) == "pickbass"
    # never chosen by itself: a slide, a sound effect, two instruments, percussion of other countries
    for group, name, program, msb in (("A.Guitar", "NylonGuitarSlide", 25, 0), ("GM & XG: SoundEffect", "PhoneCall", 65, 64),
                                      ("Organ & Accordion", "AccordionClarinet", 22, 0),
                                      ("Drum kits", "ArabicKit1", 37, 126), ("Brass", "PopHornsFall SW", 62, 8), ("Strings", "ErHu", 111, 0)):
        assert K.kind_of(group, name, msb, program) == "", name


def test_the_five_nearest_sounds():
    near = K.nearest("PSR-SX720", ["overdrive", "distortion", "crunch"])
    assert len(near) == 5 and [k for _, k in near].count("overdrive") >= 2 and {k for _, k in near} == {"overdrive", "distortion", "crunch"}
    assert near[0][1] == "overdrive" and len({row[0] for row, _ in near}) == 5
    # the style file can have each sound of the keyboard; Yamaha's app knows the standard ones only
    first = lambda kind, **more: K.nearest("PSR-SX720", [kind], **more)[0][0][0]
    assert [first(k) for k in ("upright", "steel", "clean", "strings")] == ["PopUpright", "SteelGuitar", "50sVintageAmp", "SeattleStrings"]
    assert [first(k, standard=True) for k in ("steel", "clean", "strings")] == ["SteelGuitar2", "CleanGuitar", "Strings f"]
    assert K.nearest("PSR-SX720", []) == [] and K.nearest("no keyboard", ["grand"]) == []
    for keyboard in Y.KEYBOARDS:
        have = K.by_kind(keyboard)
        assert {"grand", "jazzorgan", "clean", "overdrive", "distortion", "fingerbass", "pickbass", "strings", "brass", "kit", "rockkit",
                "sawlead"} <= set(have), keyboard
        assert keyboard in K._data() and not any("mega" in g.lower() for g, _ in K.groups(keyboard))


def test_the_tables():
    with np.load(S.Path(S.__file__).with_name("sounds.npz")) as f:
        names = {k[:-2]: set(f[k].tolist()) for k in f.files if k.endswith("_n")}
        for k in names:
            assert f[k + "_w"].shape == (len(names[k]), 192) and f[k + "_b"].shape == (len(names[k]),) and np.isfinite(f[k + "_w"]).all()
    assert names == {"guitar": {"clean", "crunch", "dist", "jazz", "nylon", "steel"}, "kit": set(KIT)}
    with np.load(S.Path(S.__file__).with_name("near.npz")) as f:
        assert f["middle"].shape == (222,) and f["matter"].shape == (222, 222) and np.allclose(f["matter"], f["matter"].T, atol=1e-3)
        assert np.linalg.eigvalsh(f["matter"].astype(float)).min() > 0


def test_the_nearest_kind_is_found(tmp_path):
    """The notes of a song with a sound of the library: this kind is the nearest one, also with another equalizer and some noise."""
    pytest.importorskip("torch")
    rng, ear = np.random.default_rng(1), S.Ear()
    notes = np.array([[t, t + 0.45, p, 90] for i, t in enumerate(np.arange(0, 24, 0.5))
                      for p in ((52, 59, 64) if i % 4 == 0 else (57 + i % 5,))], float)
    for program, kind, wrong in ((26, "distortion", "clean"), (26, "clean", "heavy"), (33, "slapbass", "fingerbass"),
                                 (44, "pizzicato", "slowstrings")):
        x = L.play(kind, notes - [0, 0, 24 if program == 33 else 0, 0], 25.0)
        x = np.convolve(x, [0.9, 0.25, 0.1], "same") + rng.normal(0, 1e-3, len(x))
        sf.write(tmp_path / "x.wav", x, L.RATE)
        rows = notes - [0, 0, 24 if program == 33 else 0, 0]
        heard = S.collect(str(tmp_path / "x.wav"), S.moments(rows, None, 25.0))
        order = S.rank(ear, str(tmp_path / "x.wav"), heard[:2], rows, None, 25.0, program, "electric guitar" if program == 26 else "", False,
                       lambda: None)
        assert order.index(kind) <= 1 and order.index(kind) < order.index(wrong), (kind, order)
        assert set(order) == set(L.choices(program))
    # the same sound gives the same answer, each time and at each sample rate
    y = L.play("sawlead", notes, 12.0)
    once, again, lower = ear.describe(y, L.RATE), ear.describe(y, L.RATE), ear.describe(S.resample(y, L.RATE, 22050), 22050)
    assert np.array_equal(once, again) and np.corrcoef(once, lower)[0, 1] > 0.98


def test_resample():
    t = np.arange(44100) / 44100
    x = np.sin(2 * np.pi * 440 * t) + np.sin(2 * np.pi * 15000 * t)
    y = S.resample(x, 44100, 16000)
    want = np.sin(2 * np.pi * 440 * np.arange(16000) / 16000)
    assert len(y) == 16000 and np.abs(y - want)[100:-100].max() < 0.02                                          # 15 kHz is gone, not folded


def test_each_sound_is_there_on_the_beat():
    """Strings and pads get loud slowly: they were heard 0.08 s after the beat (2026-12-27)."""
    def late(kind: str, live: bool) -> float:
        x = np.square(L.play(kind, np.array([[0.1, 1.1, 60, 95.0]]), 1.3, live=live))
        loud = np.sqrt(np.convolve(x, np.ones(128) / 128, "same"))
        return float(np.argmax(loud > 0.3 * loud[: int(0.4 * L.RATE)].max()) / L.RATE - 0.1)

    assert late("strings", False) > 0.05                                   # so the recorded note is late: the comparison with a recording needs it
    for kind in ("strings", "slowstrings", "warmpad", "choiraah", "trombone", "grand", "steel", "clean", "fingerbass"):
        assert late(kind, True) < 0.02, kind


def test_the_page_plays_each_drum_sound_that_the_note_writer_knows():
    """A shaker (82) was silent on the page, and the keyboard played it."""
    for key in range(27, 88):
        assert np.abs(L.play("kit", [(0.0, 0.1, key, 100)], 0.5)).max() > 0.001, key
