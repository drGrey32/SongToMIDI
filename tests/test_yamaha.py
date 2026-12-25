"""The beat grid from the recording (beats.py), the chords, the sections, and the file for Yamaha's app (yamaha.py)."""
import io
from itertools import pairwise

import mido
import numpy as np
import pytest
import soundfile as sf
from stand_ins import FakeSearcher

from songtomidi import beats as B
from songtomidi import chords as C
from songtomidi import keyboards
from songtomidi import sections as S
from songtomidi import yamaha as Y
from songtomidi.merge import MergeLine, Part
from songtomidi.score import PartIn, build

PLAN = [("intro", ["C", "G", "Am", "F"]), ("verse", ["C", "G", "Am", "F"] * 2), ("chorus", ["F", "G", "C", "Am", "F", "G", "C", "C"]),
        ("verse", ["C", "G", "Am", "F"] * 2), ("chorus", ["F", "G", "C", "Am", "F", "G", "C", "C"]), ("outro", ["F", "G", "C", "C"])]
CHORD = {"C": (0, 0, (0, 4, 7)), "G": (7, 0, (0, 4, 7)), "Am": (9, 1, (0, 3, 7)), "F": (5, 0, (0, 4, 7))}
START = {"intro": 0, "verse": 4, "chorus": 12}


def song(bpm=120.0, start=0.5, jitter=0.008, seed=3, short_bar=None):
    """A song with known bars. -> (parts, times of all beats, beat number of each bar line, what the network hears, the
    spectrogram)"""
    rng = np.random.default_rng(seed)
    q = 60 / bpm
    names = [(kind, c, i, len(cs)) for kind, cs in PLAN for i, c in enumerate(cs)]
    size = [2 if b == short_bar else 4 for b in range(len(names))]
    lines = np.concatenate([[0], np.cumsum(size)])
    times = start + q * np.arange(lines[-1] + 1)
    at = lambda b: start + q * b
    drums, bass, keys, voice = [], [], [], []

    def add(rows, b, n, pitch, vel=90):
        t = max(0.0, at(b) + rng.normal(0, jitter))
        rows.append([t, max(t + 0.05, at(b + n) - 0.02), pitch, vel])

    spec = np.full((int((times[-1] + 1) * B.FPS), 128), 0.2)
    for bar, (kind, chord, i, n) in enumerate(names):
        b, root = lines[bar], CHORD[chord][0]
        a, e = int(at(b) * B.FPS), int(at(lines[bar + 1]) * B.FPS)
        spec[a:e, {"intro": slice(0, 30), "verse": slice(20, 70), "chorus": slice(50, 128), "outro": slice(10, 40)}[kind]] += 2.0
        spec[a:e, 100 + CHORD[chord][0]] += 0.5
        for k in range(size[bar]):
            if kind != "intro":
                if k % 2 == 0:
                    add(drums, b + k, 0.1, 36, 110)
                elif i < n - 1:
                    add(drums, b + k, 0.1, 38, 100)
                add(drums, b + k, 0.1, 42)
                add(drums, b + k + 0.5, 0.1, 42)
            add(bass, b + k, 0.9, 36 + root)
            if kind == "chorus":
                add(keys, b + k, 0.9, 60)
        if kind != "intro" and i == n - 1 and size[bar] == 4:
            for k in range(8):
                add(drums, b + 2 + k / 4, 0.1, 47)
                spec[int(at(b + 2 + k / 4) * B.FPS), 60:90] += 3
        for x in CHORD[chord][2]:
            add(keys, b, size[bar], 60 + (root + x) % 12)
        if kind in ("verse", "chorus"):
            for k in range(size[bar]):
                add(voice, b + k, 0.8, 72 + (root + 4) % 12)
    heard = np.full((len(spec), 2), -6.0)
    for k, t in enumerate(times[:-1]):
        f = int(round(t * B.FPS))
        for d, v in ((-1, 0.0), (0, 4.0), (1, 0.0)):
            heard[f + d, 0] = v
            if k in lines:
                heard[f + d, 1] = v
    parts = [PartIn("Drums", "drums", True, np.array(drums)), PartIn("Bass", "bass", False, np.array(bass), 33),
             PartIn("Piano", "piano", False, np.array(keys), 0), PartIn("Vocals", "vocals", False, np.array(voice), 52)]
    return parts, times, lines, heard, spec


def grid_of(parts, heard):
    g = B.smooth(B.refine(B.count(heard, parts), parts))
    return B.cover(g, min(p.notes[:, 0].min() for p in parts), max(p.notes[:, 1].max() for p in parts))


def raw_of(**kw):
    parts, times, lines, heard, spec = song(**kw)
    g = grid_of(parts, heard)
    score = build(parts, "Test", "", g)
    ch = C.find(parts, g.times, g.numbers, g.meter)
    planned = [(p.stem, Part(p.name.lower(), p.program, p.notes, p.is_drum), MergeLine(p.stem, p.name, len(p.notes), True))
               for p in parts]
    raw = Y.prepare(planned, g, S.choose(spec, g, parts, ch), ch, score["key"], "Tést song", "Band", times[-1] + 1)
    return raw, times, lines


# ---- the bars ---------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("bpm", [72.0, 104.0, 168.0])
def test_the_bar_lines_are_exact(bpm):
    parts, times, lines, heard, _ = song(bpm=bpm)
    g = grid_of(parts, heard)
    found = g.times[g.bars]
    assert g.meter == 4 and g.sure > 0.95
    for t in times[lines[:-1]]:
        assert np.min(np.abs(found - t)) < 0.004                      # 4 ms, with notes that are 8 ms off the beat


def test_a_short_bar_does_not_move_the_bars_after_it():
    parts, times, lines, heard, _ = song(short_bar=11)
    g = grid_of(parts, heard)
    found = g.times[g.bars]
    assert all(np.min(np.abs(found - t)) < 0.01 for t in times[lines[:-1]])


def test_no_beat_in_the_recording_gives_no_grid():
    assert B.count(np.full((4000, 2), -5.0)) is None
    assert B.count(np.full((20, 2), 3.0)) is None


def test_six_eighths_become_two_beats():
    heard = np.full((3000, 2), -6.0)
    for k, f in enumerate(range(20, 2980, 15)):                        # 200 eighth notes a minute
        heard[f, 0] = 4.0
        heard[f, 1] = 4.0 if k % 6 == 0 else -6.0
    g = B.count(heard)
    assert g.meter == 2 and g.eighths and abs(float(np.median(np.diff(g.times))) - 0.9) < 0.01


def test_the_score_uses_the_bars_that_were_heard():
    """The notes alone cannot say where beat 1 is here: the bass drum is on beats 1 and 3."""
    parts, times, lines, heard, _ = song()
    g = grid_of(parts, heard)
    sc = build(parts, "", "", g)
    assert sc["time"] == [4, 4]
    assert min(abs(sc["beat_times"][sc["downbeat"] + 4 * k] - times[0]) for k in range(3)) < 0.01


# ---- chords and sections ------------------------------------------------------------------------------------------------

def test_the_chords_of_each_bar():
    raw, times, lines = raw_of()
    names = [c for _, cs in PLAN for c in cs]
    for t, want in zip(times[lines[:-1]], names):
        k = int(np.argmin(np.abs(np.array(raw["beats"]) - t)))
        assert raw["chords"][k][:2] == list(CHORD[want][:2])


def test_the_sections_start_where_the_song_changes():
    raw, times, lines = raw_of()
    first = int(np.argmin([abs(raw["beats"][x] - times[0]) for x in raw["lines"]]))
    borders = [a - first for a, *_ in raw["phrases"]]
    assert borders == [0, 4, 12, 20, 28, 36]
    tags = [p[2] for p in raw["phrases"]]
    assert tags[0] == "intro" and tags[-1] == "ending" and tags[1] == tags[3] != tags[2] == tags[4]
    by = {s["name"]: s for s in raw["sections"]}
    assert by["Intro 1"]["bar"] - first == 0 and by["Intro 1"]["bars"] == 4
    assert by["Main A"]["bar"] - first in (4, 20) and by["Main B"]["bar"] - first in (12, 28)
    assert by["Fill A"]["bar"] - first == 19 and by["Fill B"]["bar"] - first in (11, 27)       # the bars with the toms that lead to them
    assert by["Ending 1"]["bar"] - first == 36 and by["Ending 1"]["bars"] == 4


def test_notes_that_leaked_into_the_vocals_are_not_a_singer():
    """A real separation: in the intro, the Vocals track has a few very quiet notes of the guitar."""
    parts, times, _, heard, spec = song()
    leak = np.array([[t, t + 0.3, 64, 4] for t in times[:16]])
    parts[3] = PartIn("Vocals", "vocals", False, np.concatenate([leak, parts[3].notes]), 52)
    g = grid_of(parts, heard)
    found = S.choose(spec, g, parts)
    assert found["sections"][0]["name"] == "Intro 1" and found["phrases"][0][2] == "intro"


def test_a_song_that_fades_out_ends_before_the_silence():
    parts, times, _, heard, spec = song()
    g = grid_of(parts, heard)
    n, spec = len(spec), spec.copy()
    spec[int(0.88 * n):] *= np.linspace(1, 0, n - int(0.88 * n))[:, None]
    end = {s["name"]: s for s in S.choose(spec, g, parts, None, fades=True)["sections"]}["Ending 1"]
    last = S.choose(spec, g, parts, None)["phrases"][-1][1]
    assert end["bars"] in (4, 8) and end["bar"] + end["bars"] < last


def test_very_short_songs_do_not_fail():
    parts, _, _, heard, spec = song()
    cut = 8.6
    parts = [PartIn(p.name, p.stem, p.is_drum, p.notes[p.notes[:, 0] < cut], p.program) for p in parts]
    parts = [p for p in parts if len(p.notes)]
    n = int((cut + 1) * B.FPS)
    g = grid_of(parts, heard[:n])
    assert S.choose(spec[:n], g, parts)["sections"]


# ---- the file for the Yamaha app ------------------------------------------------------------------------------------------

def read(data: bytes):
    mid = mido.MidiFile(file=io.BytesIO(data))
    marks, now = [], 0
    for e in mid.tracks[0]:
        now += e.time
        if e.type == "marker":
            marks.append((e.text, now))
    tracks = {}
    for t in mid.tracks[1:]:
        now, notes, open_ = 0, [], {}
        for e in t:
            now += e.time
            if e.type == "note_on" and e.velocity:
                assert e.note not in open_, "the same note two times"
                open_[e.note] = now
            elif e.type == "note_off":
                notes.append((open_.pop(e.note), now, e.note))
        assert not open_
        tracks[t.name] = (t, sorted(notes))
    return mid, marks, tracks


def test_the_file_has_the_texts_that_the_yamaha_app_reads():
    raw, _, _ = raw_of()
    mid, marks, tracks = read(Y.midi(raw, {}))
    # MIDI Song to Style Owner's Manual, page 32
    sections = {"Intro 1", "Intro 2", "Intro 3", "Main A", "Main B", "Main C", "Main D", "Fill A", "Fill B", "Fill C", "Fill D",
                "Break", "Ending 1", "Ending 2", "Ending 3"}
    parts = {"Rhy1", "Rhy2", "Bass", "Chd1", "Chd2", "Pad", "Phr1", "Phr2"}
    assert {m for m, _ in marks[:-1]} <= sections and marks[-1][0] == "End of Section"
    assert set(Y.NAMES) == sections and {p for p, _, _ in Y.PARTS} == parts
    assert set(tracks) == {"Rhy2", "Bass", "Chd2"}                                            # and no vocals
    assert mid.ticks_per_beat == Y.PPQ
    text = Y.midi(raw, {})
    assert text.isascii() is False and b"Test song" in text                                   # names in ASCII only
    tempos = [e for t in mid.tracks for e in t if e.type == "set_tempo"]
    assert len(tempos) == 1 and abs(mido.tempo2bpm(tempos[0].tempo) - 120) < 0.05              # a style has one tempo


def test_each_section_starts_on_a_bar_line_and_each_note_is_at_its_exact_place():
    raw, _, _ = raw_of()
    _, marks, tracks = read(Y.midi(raw, {}))
    bar = 4 * Y.PPQ
    assert all(t % bar == 0 for _, t in marks)
    by = {s["name"]: s["bars"] for s in raw["sections"]}
    for (name, a), (_, b) in pairwise(marks):
        assert b - a == by[name] * bar
    for name, (_, notes) in tracks.items():
        for on, off, _ in notes:
            assert on % (Y.PPQ // 4) == 0, name                                              # the notes were 8 ms off
            end = min(t for _, t in marks if t > on)
            assert off < end, "a note that sounds over the end of its section"
    kicks = [on for on, _, p in tracks["Rhy2"][1] if p == 36]
    assert kicks and all((on // Y.PPQ) % 2 == 0 and on % Y.PPQ == 0 for on in kicks)
    main = dict(marks)["Main A"]
    assert (main, 36) in {(on, p) for on, _, p in tracks["Rhy2"][1]}                          # the first note is not lost


def test_a_note_that_is_held_into_a_section_is_played_again():
    rows = [(3.0, 9.0, 60, 80), (2.0, 4.1, 62, 80), (4.0, 5.0, 64, 80)]
    out = Y._cut(rows, 4, 8, drums=False)
    assert sorted((x, p) for x, _, p, _ in out) == [(0.0, 60), (0.0, 64)]                  # not the one that ends at once
    assert [p for _, _, p, _ in Y._cut(rows, 4, 8, drums=True)] == [64]


def test_two_tracks_in_one_part_do_not_give_a_note_two_times():
    out = Y._cut([(0.0, 1.0, 60, 70), (0.0, 2.0, 60, 90), (1.5, 2.0, 60, 80)], 0, 4, drums=False)
    assert out == [(0.0, 1.49, 60, 90), (1.5, 2.0, 60, 80)]


def test_the_rhythm_keeps_a_swing_and_a_straight_fill_in_it():
    rng = np.random.default_rng(0)
    u = np.concatenate([[k, k + 0.64] for k in range(80)]) + rng.normal(0, 0.012, 160)
    places = Y.rhythm(u, False)
    assert len(places) == 2 and abs(places[1] - 0.64) < 0.011
    fill = np.array([80, 80.25, 80.5, 80.75]) + 0.004
    assert np.allclose(Y.snap(fill, places, False), [80, 80.25, 80.5, 80.75])
    assert np.allclose(Y.rhythm(np.arange(100) / 4, False), [0, 0.25, 0.5, 0.75])
    three = np.array([4, 4.333, 4.667]) + 0.002
    assert np.allclose(Y.snap(three, np.arange(4) / 4, False), [4, 13 / 3, 14 / 3])


def test_the_key_changes_the_notes_the_chords_and_the_key_signature():
    raw, _, _ = raw_of()
    a, b = read(Y.midi(raw, {}))[2], read(Y.midi(raw, {"shift": 3}))
    assert [n[2] + 3 for n in a["Bass"][1]] == [n[2] for n in b[2]["Bass"][1]]
    assert [n[2] for n in a["Rhy2"][1]] == [n[2] for n in b[2]["Rhy2"][1]]                    # the drums stay
    assert [e.key for e in b[0].tracks[0] if e.type == "key_signature"] == ["Eb"]
    chords = [e.data for e in b[0].tracks[0] if e.type == "sequencer_specific"][1:]
    assert tuple(chords[0]) == (0x43, 0x7B, 0x01, 0x23, 0x00, 0x7F, 0x7F)                     # E flat major
    keys = Y.keys(raw)
    assert keys[0]["shift"] == 0 and len({k["shift"] for k in keys}) == 12 and [k["name"] for k in keys if k["easy"]] == ["C major"]


def test_the_sounds_of_the_keyboard():
    raw, _, _ = raw_of()

    def bank(keyboard, voices=None):
        t, _ = read(Y.midi(raw, {"keyboard": keyboard, "voices": voices or {}}))[2]["Bass"]
        cc = {e.control: e.value for e in t if e.type == "control_change"}
        return cc[0], cc[32], next(e.program for e in t if e.type == "program_change") + 1
    assert bank("") == (0, 0, 34)                                                             # the basic sound
    assert bank("PSR-SX720") == (0, 114, 34)                                                  # ElectricBass
    bass = next(t for t in raw["tracks"] if t["name"] == "Bass")
    number = str(bass["id"])
    assert bank("PSR-SX720", {number: "0/112/35"}) == (0, 112, 35)
    assert bank("PSR-SX720", {number: "104/10/88"}) == (104, 10, 88) or ("104/10/88" not in Y._ids("PSR-SX720", False))
    assert bank("PSR-SX720", {number: "99/99/99"}) == (0, 114, 34)                            # the keyboard does not have it
    assert bank("PSR-SX720", {number: "127/0/1"}) == (0, 114, 34)                             # a drum kit is not a bass
    bass["near"] = ["slapbass", "pickbass"]
    assert Y.voices("PSR-SX720", bass)[0]["kind"] == "slapbass" and bank("PSR-SX720") != (0, 114, 34)
    assert len(Y.GM) == 128


def test_every_keyboard_has_a_sound_for_every_instrument():
    for keyboard in ("", *Y.KEYBOARDS):
        assert not keyboard or keyboards.groups(keyboard), keyboard
        every = {drums: Y._ids(keyboard, drums) for drums in (False, True)}
        for program in range(128):
            v = Y.voices(keyboard, {"drums": False, "program": program})
            assert 1 <= len(v) <= 5 and len({x["name"] for x in v}) == len(v) and {x["id"] for x in v} <= every[False], (keyboard, program)
        for kind in ("kit", "808kit", "dancekit", "brushkit", "rockkit"):
            v = Y.voices(keyboard, {"drums": True, "program": 0, "near": [kind, "kit", "roomkit"]})
            assert 1 <= len(v) <= 5 and {x["id"] for x in v} <= every[True], (keyboard, kind)
        sounds = Y.all_sounds(keyboard)
        assert {x[0] for _, rows in sounds["notes"] for x in rows} == every[False] and all(rows for _, rows in sounds["drums"])


def test_an_example_of_a_sound(tmp_path):

    raw, _, _ = raw_of()
    piano = next(t for t in raw["tracks"] if t["name"] == "Piano")
    drums = next(t for t in raw["tracks"] if t["drums"])
    rate = 8000
    sf.write(tmp_path / "piano.wav", 0.01 * np.sin(np.arange(rate * 100) / 5), rate)
    loud = []
    for track, kind in ((piano, "grand"), (piano, "honky"), (piano, ""), (drums, "808kit")):
        x, r = sf.read(io.BytesIO(Y.example(raw, track["id"], kind, str(tmp_path / "piano.wav"))))
        assert r == (rate if not kind else 32000) and len(x) == pytest.approx(8 * r, abs=2) and np.abs(x).max() < 1
        loud.append(np.sqrt(np.mean(x ** 2)))
    assert max(loud[:3]) / min(loud[:3]) < 1.3                                                # all are equally loud


def test_the_style_plays_with_the_chosen_sounds(tmp_path):
    """What the page plays is what the file has: the same length, notes, balance and place, with an example of the chosen sound."""

    from songtomidi import balance

    raw, _, _ = raw_of()
    piano, bass = (next(t for t in raw["tracks"] if t["name"] == n) for n in ("Piano", "Bass"))
    choice = {"keyboard": "PSR-SX720"}
    main = next(s for s in raw["sections"] if s["name"] == "Main A")

    def play(part, name="Main A", **more):
        x, rate = sf.read(io.BytesIO(Y.piece(raw, {**choice, **more}, name, part)), always_2d=True)
        assert rate == 32000
        return x
    x = play(piano["part"])
    assert len(x) == pytest.approx(main["bars"] * 4 * 60 / raw["tempo"] * 32000, abs=2) and 0.02 < np.abs(x).max() < 1
    # another sound, another key: another sound, as loud as before
    organ = next(v[0] for g, rows in Y.all_sounds("PSR-SX720")["notes"] for v in rows if v[2] == "jazzorgan")
    y, z = play(piano["part"], voices={str(piano["id"]): organ}), play(piano["part"], shift=3)
    for other in (y, z):
        assert np.abs(np.corrcoef(x[:, 0], other[:, 0])[0, 1]) < 0.9
        assert balance.measure(other[:, 0], 32000) == pytest.approx(balance.measure(x[:, 0], 32000), abs=1.5)
    # the place: left is louder
    piano["pan"] = 20
    left = play(piano["part"])
    assert np.abs(left[:, 0]).max() > 2 * np.abs(left[:, 1]).max()
    # the volumes of the file: the parts are next to each other as loud as the balance wants them
    c = Y.check(raw, choice)
    sections, _, auto, _ = Y._levelled(raw, c)
    notes = next(s for s in sections if s["name"] == "Main A")["notes"]
    want = [balance.loudness("bass", notes["Bass"], 1.0, 0.5) + 40 * np.log10(auto["Bass"]),
            balance.loudness("piano", notes[piano["part"]], 1.0, 0.5) + 40 * np.log10(auto[piano["part"]])]
    got = [balance.measure(play("Bass")[:, 0], 32000), balance.measure(x[:, 0], 32000)]
    assert got[0] - got[1] == pytest.approx(want[0] - want[1], abs=1.0)
    assert np.abs(play("Rhy2", "Fill A")).max() > 0.05 and bass["part"] == "Bass"
    with pytest.raises(StopIteration):
        Y.piece(raw, choice, "Main A", "Pad")


def test_percussion_can_be_heard():
    from songtomidi import library

    for pitch in library.PERCUSSION:
        assert np.abs(library.play("rockkit", [[0.1, 0.2, pitch, 100]], 1.0)).max() > 0.02, pitch


def test_a_chosen_sound_stays_with_its_song(tmp_path, monkeypatch):
    """The next song starts with the sounds that are nearest to that song, not with the choice for another song."""
    raw, _, _ = raw_of()
    b = backend(tmp_path, monkeypatch, raw)
    b.save_prefs({"keyboard": "PSR-SX720"})
    before = b.yamaha()
    bass = next(t for t in before["tracks"] if t["name"] == "Bass")
    assert before["names"] == list(S.NAMES) and before["soundNames"] == {}                   # the page needs the order of the buttons for "+"
    b.yamaha_choice_keep({"voices": {str(bass["id"]): bass["voices"][1]["id"]}, "keyboard": "PSR-SX720"})
    assert bass["voices"][1]["kind"] == bass["voices"][0]["kind"]
    again = backend(tmp_path, monkeypatch, raw)
    after = again.yamaha()
    assert after["keyboard"] == "PSR-SX720" and after["tracks"] == before["tracks"] and after["volumes"] == before["volumes"]


def test_sections_that_overlap_are_all_complete_in_the_file():
    """Each section is written on its own: the same bars can be in two sections."""
    raw, _, _ = raw_of()
    first = raw["phrases"][1][0]
    choice = {"sections": [{"name": "Main A", "bar": first, "bars": 8}, {"name": "Main B", "bar": first, "bars": 4},
                           {"name": "Fill A", "bar": first + 3, "bars": 1},
                           {"name": "Ending 1", "bar": first + 2, "bars": 4}]}
    _, marks, tracks = read(Y.midi(raw, choice))
    at = dict(marks)
    bar = 4 * Y.PPQ
    assert [at[n] // bar for n in ("Main A", "Main B", "Fill A", "Ending 1", "End of Section")] == [0, 8, 12, 13, 17]
    notes = [(on, p) for on, _, p in tracks["Bass"][1]]
    part = lambda a, n: sorted((on - a * bar, p) for on, p in notes if a * bar <= on < (a + n) * bar)
    assert part(0, 4) == part(8, 4) and part(3, 1) == part(12, 1) and part(2, 4) == part(13, 4)


def test_a_choice_that_does_not_fit_the_song_is_not_used():
    raw, _, _ = raw_of()
    c = Y.check(raw, {"sections": [{"name": "Main A", "bar": 2, "bars": 999}, {"name": "Fill A", "bar": 3, "bars": 4},
                                   {"name": "Nonsense", "bar": 0, "bars": 1}, {"name": "Main B", "bar": 5000, "bars": 1}],
                      "parts": {"0": "Bass", "1": "Rhy1", "2": "Pad"}, "shift": 99, "beat": -1})
    assert [s["name"] for s in c["sections"]] == ["Main A", "Fill A"]
    assert c["sections"][0]["bars"] <= 32 and c["sections"][1]["bars"] == 1
    assert c["parts"][0] == "" and c["parts"][1] == "" and c["parts"][2] == "Pad"             # drums only in rhythm parts
    assert c["shift"] == 6 and c["beat"] == 3
    with pytest.raises(ValueError):
        Y.midi(raw, {"sections": [{"name": "Main A", "bar": 5000, "bars": 1}]})


def test_the_first_beat_can_move():
    raw, _, _ = raw_of()
    assert Y.lines_of(raw, 1)[0] == raw["lines"][0] + 1
    _, marks, tracks = read(Y.midi(raw, {"beat": 1}))
    main = dict(marks)["Main A"]
    assert (main, 38) in {(on, p) for on, _, p in tracks["Rhy2"][1]}                          # now the snare is on beat 1


def test_percussion_gets_its_own_part():
    rng = np.random.default_rng(1)
    kit = np.array([[k / 2, k / 2 + 0.1, 36, 90] for k in range(40)], float)
    shaker = np.array([[k / 4, k / 4 + 0.1, 70, 60] for k in range(80)], float)
    drums = Part("drums", 0, np.concatenate([kit, shaker])[rng.permutation(120)], True)
    t = Y.tracks_of([("drums", drums, MergeLine("drums", "Drums", 120, True))])
    assert [(x["name"], len(x["notes"])) for x in t] == [("Drums", 40), ("Percussion", 80)]
    assert Y.assign(t, 0.5) == {0: "Rhy2", 1: "Rhy1"}


def test_more_than_eight_tracks_still_fit():
    line = np.array([[k, k + 0.4, 60, 80] for k in range(60)], float)
    chord = np.array([[k, k + 0.9, p, 80] for k in range(60) for p in (60, 64, 67)], float)
    tracks = [{"id": i, "name": f"T{i}", "stem": s, "drums": s == "drums", "program": p, "notes": x} for i, (s, p, x) in enumerate(
        [("vocals", 52, line), ("drums", 0, line), ("bass", 33, line), ("guitar", 25, chord), ("piano", 0, chord), ("other", 48, chord),
         ("other", 80, line), ("guitar", 27, line), ("other", 56, line), ("other", 52, chord), ("other", 38, line)])]
    use = Y.assign(tracks, 0.5)
    given = [p for p in use.values() if p]
    assert len(given) == len(set(given)) <= 8 and use[0] == "" and use[9] == "" and use[10] == ""        # no voices, one bass
    assert use[1] == "Rhy2" and use[2] == "Bass" and use[3] == "Chd1" and use[4] == "Chd2" and use[5] == "Pad"


def test_the_chord_sheet():
    raw, _, _ = raw_of()
    sheet = Y.chord_sheet(raw, {"shift": 2})
    verse = next(p for p in sheet["phrases"] if p["section"] == "Main A")
    assert [b[0] for b in verse["bars"][:4]] == ["D", "A", "Bm", "G"] and sheet["key"] == "D major"
    assert sheet["phrases"][0]["section"] == "Intro 1" and sheet["phrases"][-1]["section"] == "Ending 1"


def test_the_sound_of_a_section_is_exact(tmp_path):

    x = np.zeros((44100 * 3, 2), np.float32)
    x[44100 + 500] = 0.9
    sf.write(tmp_path / "a.flac", x, 44100)
    y, rate = sf.read(io.BytesIO(Y.sound(str(tmp_path / "a.flac"), 1.0, 2.5)), always_2d=True)
    assert rate == 44100 and len(y) == 66150 and int(np.argmax(np.abs(y[:, 0]))) == 500
    assert len(sf.read(io.BytesIO(Y.sound(str(tmp_path / "a.flac"), 2.5, 4.0)))[0]) == 66150            # past the end: silence


# ---- the window process -----------------------------------------------------------------------------------------------------

class Done:
    """A finished run, as worker.ProcessRun shows it."""

    alive, exitcode, last_report = False, 0, 0.0

    def __init__(self, folder, raw):
        self.view = {"finished": True, "steps": [], "stems": [], "song_seconds": 30,
                     "final": {"path": str(folder / "Song.mid"), "file": "Song.mid", "folder": str(folder), "extras": [], "yamaha": True}}
        self.data = {"yamaha_raw": raw}

    def read(self):
        return self.view, self.data


def backend(tmp_path, monkeypatch, raw):
    from songtomidi import settings
    from songtomidi.gui import server
    from songtomidi.search import Song

    monkeypatch.setattr(settings, "cache_dir", lambda: tmp_path / "cache")
    b = server.Backend(str(tmp_path / "log.txt"), settings=settings.Settings(tmp_path / "s.json"), searcher=FakeSearcher(),
                       defer_hardware=True)
    b.run, b.song, b.sid = Done(tmp_path, raw), Song("Song", "Band", "", 30.0, ""), "x"
    return b


def test_the_window_saves_the_yamaha_file(tmp_path, monkeypatch):
    raw, _, _ = raw_of()
    b = backend(tmp_path, monkeypatch, raw)
    b.save_prefs({"keyboard": "PSR-SX720"})
    page = b.yamaha()
    assert page["keyboard"] == "PSR-SX720" and page["audio"] == [] and "notes" in page["tracks"][0]
    assert isinstance(page["tracks"][0]["notes"], int)                       # the page does not get each note a second time
    assert "yamaha_raw" not in b.snapshot([])["data"]
    r = b.yamaha_save({"shift": 0})
    assert r["file"] == "Song (Yamaha).mid"
    first = (tmp_path / r["file"]).read_bytes()
    assert b.yamaha_save({"shift": 2})["file"] == r["file"]                  # the same file again, not a second one
    assert (tmp_path / r["file"]).read_bytes() != first
    assert {"name": r["file"], "kind": "file"} in b.snapshot([])["final"]["extras"]
    assert b.chord_sheet()["title"] == "Tést song"


def test_bad_requests_for_the_yamaha_file(tmp_path, monkeypatch):
    from songtomidi.gui.server import ApiError

    raw, _, _ = raw_of()
    b = backend(tmp_path, monkeypatch, raw)
    for choice in ({"sections": [{"name": "Main A", "bar": 99999}]}, {"sections": "x"}, {"sections": [1]}, {"shift": "a"},
                   {"parts": 3}, {"voices": [2]}):
        with pytest.raises(ApiError):
            b.yamaha_save(choice)
    with pytest.raises(ApiError):
        b.yamaha_sound("drums", 0, 1)                                                  # no sound was kept
    b.save_prefs({"keyboard": "../../x"})
    assert b.prefs()["keyboard"] == ""
    b.run = None
    with pytest.raises(ApiError):
        b.yamaha()


def test_the_page_has_the_same_keyboards_as_the_program():
    import json
    import re
    from pathlib import Path

    js = (Path(__file__).parents[1] / "src/songtomidi/gui/static/app.js").read_text(encoding="utf-8")
    assert json.loads(re.search(r"const KEYBOARDS = (\[.*?\]);", js).group(1)) == Y.KEYBOARDS


# ---- the network ---------------------------------------------------------------------------------------------------------------

def test_the_beat_network_hears_a_simple_beat(tmp_path):
    pytest.importorskip("torch")
    pytest.importorskip("librosa")

    rate, bpm = 22050, 100
    t = np.arange(rate * 24) / rate
    x = np.zeros_like(t)
    for k in range(38):
        at = int((0.5 + k * 60 / bpm) * rate)
        n = np.arange(min(4000, len(x) - at)) / rate
        x[at:at + len(n)] += (0.8 if k % 4 == 0 else 0.5) * np.sin(2 * np.pi * (60 if k % 2 == 0 else 200) * n) * np.exp(-20 * n)
        x[at:at + len(n)] += (0.3 if k % 2 else 0.05) * np.random.default_rng(k).normal(0, 1, len(n)) * np.exp(-30 * n)
    sf.write(tmp_path / "beat.wav", x * 0.8, rate)
    spec, heard = B.listen(str(tmp_path / "beat.wav"), "cpu", lambda i, n: None)
    assert len(spec) == len(heard) == 24 * 50 + 1
    g = B.count(heard)
    assert abs(60 / float(np.median(np.diff(g.times))) - bpm) < 2 or abs(60 / float(np.median(np.diff(g.times))) - 2 * bpm) < 4


def test_a_short_bar_inside_a_section_keeps_the_other_bars_in_time():
    """A 2/4 bar in a 4/4 song: each bar of the song starts on a bar line of the style."""
    raw, *_ = raw_of(short_bar=6)
    short = next(i for i, (a, b) in enumerate(pairwise(raw["lines"])) if b - a == 2)
    choice = {"sections": [{"name": "Ending 1", "bar": short - 1, "bars": 4}]}
    c = Y.check(raw, choice)
    (section,), _, _ = Y._arrange(raw, c)
    assert section["beats"] == 16 and abs(section["seconds"] - 16 * Y._beat_s(raw)) < 1e-9
    drums = section["notes"]["Rhy2"]
    kicks = sorted({round(x, 2) for x, _, p, _ in drums if p == 36})
    assert {0.0, 4.0, 8.0, 12.0} <= set(kicks) and not [x for x in drums[:, 0] if 6 - 1e-6 <= x < 8 - 1e-6]      # and a rest after 2 beats
    marks = read(Y.midi(raw, choice))[1]
    assert marks == [("Ending 1", 0), ("End of Section", 16 * Y.PPQ)]
    page = sf.read(io.BytesIO(Y.piece(raw, choice, "Ending 1", "Rhy2")))[0]
    assert abs(len(page) / 32000 - section["seconds"]) < 0.01


def test_a_song_that_starts_before_its_first_bar_line(tmp_path):
    """The first note is on beat 3, and the file has no silence before it: bar 1 starts before 0 s."""
    rate = 8000
    x = np.zeros((rate * 6, 1), np.float32)
    x[0] = 0.9                                                                    # the first sample of the recording
    sf.write(tmp_path / "bass.wav", x, rate)
    got, r = sf.read(io.BytesIO(Y.sound(str(tmp_path / "bass.wav"), -0.5, 1.5)), always_2d=True)
    assert r == rate and len(got) == 2 * rate and int(np.argmax(np.abs(got[:, 0]))) == rate // 2
    raw = {"tracks": [{"id": 1, "notes": [[0.0, 0.4, 40, 90], [0.6, 0.9, 40, 90]], "stem": "bass"}], "beats": [-0.5, 1.5, 3.5], "lines": [0, 1, 2]}
    assert len(sf.read(io.BytesIO(Y.example(raw, 1, "", str(tmp_path / "bass.wav"))))[0]) == 8 * rate
    from songtomidi import balance

    sf.write(tmp_path / "loud.wav", 0.3 * np.sin(np.arange(rate * 6) * 0.5), rate)
    first, second = balance.heard({"bass": str(tmp_path / "loud.wav")}, [-0.5, 1.5, 3.5])["bass"]
    assert abs(second - first - 10 * np.log10(2 / 1.5)) < 0.3                       # bar 1 has sound for 1.5 s of 2 s


def test_a_fiddle_is_no_bell():
    assert [Y.family(p) for p in (108, 109, 110, 111, 112)] == ["bells", "wind", "strings", "wind", "bells"]
