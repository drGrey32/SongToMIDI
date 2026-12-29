"""The beat grid from the recording (beats.py), the chords, the sections, the style file (stylefile.py), and the file for Yamaha's app
(yamaha.py)."""
import io
from itertools import pairwise

import mido
import numpy as np
import pytest
import soundfile as sf
from keyboard import Keyboard
from stand_ins import FakeSearcher

from songtomidi import beats as B
from songtomidi import chords as C
from songtomidi import keyboards
from songtomidi import sections as S
from songtomidi import stylefile as F
from songtomidi import variations as V
from songtomidi import yamaha as Y
from songtomidi.merge import MergeLine, Part
from songtomidi.score import PartIn, apply_to_midi, build, find_key, key_name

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
    raw = Y.prepare(planned, g, S.choose(spec, g, parts), ch, score["key"], "Tést song", "Band", times[-1] + 1)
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


def pulses(*parts) -> np.ndarray:
    """What the network hears: parts of (beats, s for each beat, peaks for each beat, beats in a bar)"""
    at, out = 0.4, []
    for beats, long, each, meter in parts:
        out += [(at + k * long / each, k % each == 0 and k // each % meter == 0) for k in range(beats * each)]
        at += beats * long
    heard = np.full((int((at + 1) * B.FPS), 2), -6.0)
    for t, line in out:
        heard[int(round(t * B.FPS))] = 4.0, 4.0 if line else -6.0
    return heard


def test_a_song_keeps_its_speed():
    """Desperado (Eagles), 2026-12-27: the verses were counted at 60 beats a minute and the choruses, with their eighth notes, at 120. The style then
    played both at a speed in the middle, and nothing was on the beat."""
    g = B.count(pulses((32, 1.0, 1, 4), (120, 1.0, 2, 4), (32, 1.0, 1, 4)))
    long = np.diff(g.times)
    assert long.max() / long.min() < 1.1 and (abs(np.median(long) - 1.0) < 0.02 or abs(np.median(long) - 0.5) < 0.02)
    # a song that really gets slower by a third keeps its two speeds
    long = np.diff(B.count(pulses((64, 0.5, 1, 4), (48, 0.68, 1, 4))).times)
    assert abs(np.median(long[:50]) - 0.5) < 0.02 and abs(np.median(long[-30:]) - 0.68) < 0.02


def test_no_bar_has_one_beat():
    heard = pulses((17, 0.5, 1, 16), (32, 0.5, 1, 4))                 # a bar line that comes one beat late
    g = B.count(heard)
    assert np.diff(g.bars).min() >= 2


@pytest.mark.parametrize("meter, beat", [(5, 0.5), (5, 0.36), (7, 0.5), (7, 0.32)])
def test_songs_with_5_or_7_beats_in_a_bar(meter, beat):
    """5/4 became 4/4 with one bar line in four at its place, and fast ones got half of their speed."""
    g = B.count(pulses((meter * 30, beat, 1, meter)))
    assert g.meter == meter and not g.eighths and np.median(np.diff(g.times)) == pytest.approx(beat, abs=0.01)


def test_a_sudden_change_of_the_tempo_does_not_bend_the_beats():
    """100, then 130 beats a minute: the mean over 9 beats moved the beats near the change by 0.15 s, and the notes with them."""
    beats = 0.4 + np.cumsum([0.0, *[0.6] * 96, *[60 / 130] * 96])
    g = B.smooth(B.Grid(beats, np.arange(len(beats)) % 4, 4, 1.0))
    assert np.abs(g.times - beats).max() < 0.03


def test_the_file_has_the_bar_lines_of_a_song_with_a_short_bar():
    """The file had one time signature: after a bar of 2/4, each bar line was two beats late in every music program."""
    import pretty_midi

    parts, times, lines, heard, _ = song(short_bar=11, jitter=0.0)
    g = grid_of(parts, heard)
    pm = pretty_midi.PrettyMIDI(initial_tempo=120.0)
    pm.instruments.append(pretty_midi.Instrument(0))
    pm.instruments[0].notes = [pretty_midi.Note(80, int(p), float(a), float(b)) for a, b, p, _ in parts[1].notes]
    shift = apply_to_midi(pm, build(parts, "Test", "", g))
    file = io.BytesIO()
    pm.write(file)
    file.seek(0)
    found = pretty_midi.PrettyMIDI(file).get_downbeats() - shift
    assert [(s.numerator, s.denominator) for s in pm.time_signature_changes] == [(4, 4), (2, 4), (4, 4)]
    assert max(np.min(np.abs(found - t)) for t in times[lines[:-2]]) < 0.02


def test_a_fast_swing_keeps_its_speed():
    """RWC Popular 46 has 167 beats a minute, and the window said 252: triplets in 4 slow beats are 12/8, in fast beats they are a swing."""
    def metre(beat):
        g = B.Grid(0.5 + beat * np.arange(129), np.arange(129) % 4, 4, 1.0)
        starts = np.concatenate([g.times[:-1], g.times[:-1] + beat * 2 / 3, g.times[:-1] + beat / 3])
        x = np.column_stack([starts, starts + 0.1, np.full(len(starts), 42), np.full(len(starts), 90)])
        return build([PartIn("Drums", "drums", True, x[np.argsort(x[:, 0])])], "Test", "", g)
    assert metre(0.36)["time"] == [4, 4] and metre(0.36)["tempo"] == pytest.approx(167, abs=1)
    assert metre(0.8)["time"] == [12, 8]


def test_a_note_that_was_written_two_times_keeps_its_length():
    """Desperado: strings of 9 s became 20 ms, because the second start of the same stroke came to the same place."""
    g = B.Grid(0.5 * np.arange(65), np.arange(65) % 4, 4, 1.0)
    x = np.array([[k * 0.5, k * 0.5 + 0.4, 40, 90] for k in range(64)] + [[8.0, 12.0, 60, 90], [8.035, 11.0, 60, 70]], float)
    (_, p, _), = B.tighten([("other", Part("strings", 48, x), MergeLine("other", "Strings", len(x), True))], g)
    held = p.notes[p.notes[:, 2] == 60]
    assert len(held) == 1 and held[0, 1] - held[0, 0] == pytest.approx(4.0, abs=0.05)


def test_six_notes_in_a_beat_stay_even():
    places = np.array([0, 0.25, 0.5, 0.75])
    u = np.concatenate([np.arange(0, 8, 0.5), 8 + np.arange(6) / 6, np.arange(9, 16, 0.5)])
    assert np.allclose(B.snap(u, places, False), u)


def test_an_upbeat_belongs_to_a_bar():
    """The notes before the first bar line were in no bar: the style page and the file for Yamaha's app did not have them."""
    parts, _, _, heard, _ = song()
    g = B.smooth(B.refine(B.count(heard, parts), parts))
    first = g.times[g.bars[0]]
    with_ = B.cover(g, first - 0.6, 60.0)
    assert with_.numbers[0] == 0 and with_.times[0] <= first - 0.6 and with_.times[with_.bars[1]] == pytest.approx(first)
    without = B.cover(g, first, 60.0)
    assert without.times[without.bars[0]] == pytest.approx(first)                          # no upbeat: no silent bar


def test_the_chords_say_where_a_bar_starts():
    """202 songs with marked bars, 2026-12-27: for a part of a song, the network heard the bar lines on beat 3, and the count had two short bars that
    the song does not have. The bass and the chords change on beat 1."""
    beat = 0.5
    grid = B.Grid(np.arange(128) * beat, np.concatenate([np.arange(48) % 4, np.arange(2), np.arange(46) % 4, np.arange(32) % 4]), 4)
    heard = np.full((int(128 * beat * B.FPS) + 20, 2), -6.0)
    for k, n in enumerate(grid.numbers):
        heard[int(round(k * beat * B.FPS))] = 4.0, 3.0 if n == 0 else -4.0
    roots = [(0, 5, 7, 9)[b % 4] for b in range(32)]
    chord = np.array([[b * 4 * beat, (b * 4 + 3.9) * beat, 48 + roots[b] + t, 80] for b in range(32) for t in (0, 4, 7)], float)
    bass = np.array([[b * 4 * beat, (b * 4 + 3.9) * beat, 36 + roots[b], 80] for b in range(32)], float)
    parts = [PartIn("Piano", "piano", False, chord, 0), PartIn("Bass", "bass", False, bass, 33)]
    assert np.array_equal(B.first_beats(grid, heard, parts).numbers, np.arange(128) % 4)
    assert np.array_equal(B.first_beats(grid, heard, []).numbers, grid.numbers)                # without notes, the network decides


def bars_heard(numbers, sure) -> tuple[B.Grid, np.ndarray]:
    """A count, and a network that hears its bar lines: sure, how likely (log odds) each beat is a bar line"""
    grid = B.Grid(np.arange(len(numbers)) * 0.5, np.asarray(numbers), 4)
    heard = np.full((int(len(numbers) * 0.5 * B.FPS) + 20, 2), -6.0)
    heard[np.round(grid.times * B.FPS).astype(int)] = np.column_stack([np.full(len(numbers), 4.0), sure])
    return grid, heard


def test_the_snare_is_not_on_beat_1():
    """The network hears the bar lines of a pop song one beat late, and the snare then plays on beat 1 and 3 (RWC Popular 37)."""
    beat = np.arange(128)
    grid, heard = bars_heard((beat - 1) % 4, np.where(beat % 4 == 1, 1.0, np.where(beat % 4 == 0, 0.0, -4.0)))
    drums = np.array([[b * 0.5, b * 0.5 + 0.1, 38 if b % 2 else 36, 90] for b in beat], float)
    first = lambda parts: np.flatnonzero(B.first_beats(grid, heard, parts).numbers == 0)
    assert np.array_equal(first([]), np.arange(1, 128, 4))
    assert np.array_equal(first([PartIn("Drums", "drums", True, drums)]), np.arange(0, 128, 4))
    drums[:, 2] = 38                                               # a snare on each beat says nothing
    assert np.array_equal(first([PartIn("Drums", "drums", True, drums)]), np.arange(1, 128, 4))


def test_a_count_does_not_move_there_and_back():
    """In 12 bars, the network is a little surer of beat 3. A song with one bar of 2/4 before them and one after them is not likely."""
    beat = np.arange(160)
    inside = (beat >= 48) & (beat < 96)
    for first, third, moves in ((0.0, 3.0, False), (-4.0, 3.0, True)):
        sure = np.where(beat % 4 == 0, np.where(inside, first, 3.0), np.where((beat % 4 == 2) & inside, third, -4.0))
        grid, heard = bars_heard(beat % 4, sure)
        assert np.array_equal(B.first_beats(grid, heard, []).numbers, beat % 4) != moves, first
    # one bar of 2/4 stays: the bar lines do not come back
    late = np.concatenate([np.arange(82) % 4, np.arange(78) % 4])
    grid, heard = bars_heard(late, np.where(late == 0, 3.0, -4.0))
    assert np.array_equal(B.first_beats(grid, heard, []).numbers, late)


def test_no_button_is_silent_when_the_song_has_more_instruments_than_the_style():
    """A song of the test set, 2026-12-27: 14 instruments, and Main A had bars in which only three without a part played: the button was silent."""
    raw, _, _ = raw_of()
    beats, lines = np.asarray(raw["beats"]), raw["lines"]
    busy = next(t for t in raw["tracks"] if t["stem"] == "piano")
    more = []
    for k in range(8):                                                 # eight more instruments, all with many notes ...
        notes = [[a, b, min(100, p + k), v] for a, b, p, v in busy["notes"] if a > beats[lines[12]]]
        more.append({**busy, "id": 100 + k, "name": f"piano {k}", "notes": notes})
    a, b = lines[4], lines[8]                                          # ... and one that plays alone for 4 bars, and never again
    solo = {**busy, "id": 200, "name": "celesta", "notes": [[beats[i], beats[i] + 0.2, 84, 80] for i in range(a, b)]}
    quiet = lambda t: [x for x in t["notes"] if not beats[a] - 0.1 <= x[0] < beats[b] - 0.1]
    tracks = [{**t, "notes": quiet(t)} for t in raw["tracks"]] + more + [solo]
    out = Y._buttons({**raw, "tracks": tracks})
    sections = Y._arrange(out, Y.check(out, {}))[0]
    assert not Y._silent(out) and {s["name"] for s in sections if s["name"].startswith("Main")} == {f"Main {x}" for x in "ABCD"}
    for s in sections:
        if s["name"].startswith(("Main", "Intro", "Ending")):
            assert sum(len(x) for x in s["notes"].values()) > 0, s["name"]


def test_the_notes_of_the_midi_file_are_on_the_beat():
    """The note writer hears notes some ms early or late: strings all late, because they get loud slowly."""
    rng, beat = np.random.default_rng(1), 0.5
    grid = B.Grid(np.arange(65) * beat, np.arange(65) % 4, 4)
    row = lambda t, p=60, long=0.2: [t, t + long, p, 80]
    exact = np.arange(2, 122) * beat / 2
    guitar = np.array([row(t + d, p) for t in exact for p, d in zip((52, 56, 59), rng.uniform(-0.02, 0.02, 3))])
    strings = np.array([row(t + 0.035 + rng.uniform(-0.01, 0.01), 72, 0.4) for t in np.arange(60) * beat])
    tremolo = np.array([row(k * 0.0731, 76, 0.05) for k in range(400)])
    grace = np.array([row(t, 64) for t in exact[:40]] + [row(4.0 - 0.07, 63, 0.05)])
    part = lambda stem, name, x: (stem, Part(name, 0, x), MergeLine(stem, name, len(x), True))
    planned = [part("guitar", "guitar", guitar), part("other", "strings", strings), part("other", "mandolin", tremolo), part("piano", "piano", grace)]
    out = {p.name: p.notes for _, p, _ in B.tighten(planned, grid)}
    on = lambda x: np.abs(x[:, 0] / beat * 2 - np.round(x[:, 0] / beat * 2)) < 1e-6
    assert on(out["guitar"]).all() and len(np.unique(out["guitar"][:, 0])) == 120                               # each chord starts at one moment
    assert on(out["strings"]).all() and np.allclose(np.diff(out["strings"][:, :2], axis=1), 0.4, atol=1e-6)     # and a note keeps its length
    assert np.allclose(out["mandolin"], tremolo)                                                       # no rhythm that the beat has
    before = out["piano"][~on(out["piano"]), 0]
    assert len(before) == 1 and abs(before[0] - 3.93) < 0.01                                              # the grace note stays before its note
    assert np.array_equal(planned[0][1].notes, guitar)                                                    # the plan itself does not change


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
    assert tags[0] == "intro" and tags[-1] == "ending" and set(tags[1:5]) == set("ABCD")               # each part has the letter of its Main
    by = {s["name"]: s for s in raw["sections"]}
    assert by["Intro 1"]["bar"] - first == 0 and by["Intro 1"]["bars"] == 4
    # each Main starts with a phrase of its part, and no button is empty: one Main for each verse and each chorus
    mains = [by[f"Main {x}"]["bar"] - first for x in "ABCD"]
    assert not any((m - 4) % 4 for m in mains) and {(m - 4) // 8 for m in mains} == {0, 1, 2, 3}
    # the bars with the toms that lead to them: 19 goes to a verse, 11 and 27 go to a chorus
    goes = {x: by[f"Fill {x}"]["bar"] - first for x in "ABCD"}
    assert all((goes[x] == 19) if (m - 4) // 8 % 2 == 0 else (goes[x] in (11, 27)) for x, m in zip("ABCD", mains))
    end = by["Ending 1"]["bar"] - first                       # F, G, then C for two bars: the song is fast
    assert raw["final"] is None and end + by["Ending 1"]["bars"] - 2 in (26, 38) and by["Ending 1"]["bars"] == 4


def test_notes_that_leaked_into_the_vocals_are_not_a_singer():
    """A real separation: in the intro, the Vocals track has a few very quiet notes of the guitar."""
    parts, times, _, heard, spec = song()
    leak = np.array([[t, t + 0.3, 64, 4] for t in times[:16]])
    parts[3] = PartIn("Vocals", "vocals", False, np.concatenate([leak, parts[3].notes]), 52)
    g = grid_of(parts, heard)
    found = S.choose(spec, g, parts)
    assert found[0][2] == "intro" and found[1][2] == "verse"


def test_very_short_songs_do_not_fail():
    parts, _, _, heard, spec = song()
    cut = 8.6
    parts = [PartIn(p.name, p.stem, p.is_drum, p.notes[p.notes[:, 0] < cut], p.program) for p in parts]
    parts = [p for p in parts if len(p.notes)]
    n = int((cut + 1) * B.FPS)
    g = grid_of(parts, heard[:n])
    assert S.choose(spec[:n], g, parts)


# ---- the file for the Yamaha app ------------------------------------------------------------------------------------------

def read(data: bytes):
    """-> (the file, [(text, tick)], {part: (its events, [(start, end, pitch)])}). The ticks count from the first section."""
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
        first = marks[0][1]
        tracks[t.name] = (t, sorted((a - first, b - first, p) for a, b, p in notes))
    return mid, [(text, at - marks[0][1]) for text, at in marks], tracks


def test_a_soft_copy_of_the_guitar_gets_no_part():
    """The separation leaves some of a loud guitar in the Other track: the "organ" there plays the notes of the guitar."""
    row = lambda pitches: [[t * 0.5, t * 0.5 + 0.4, p, 90] for t in range(40) for p in pitches]
    track = lambda k, name, stem, program, notes: {"id": k, "name": name, "stem": stem, "drums": False, "program": program,
                                                   "notes": np.array(notes, float)}
    tracks = [track(0, "Guitar", "guitar", 27, row((52, 55, 59))), track(1, "Other · organ", "other", 16, row((55, 59))),
              track(2, "Other · strings", "other", 48, row((72, 76))), track(3, "Piano", "piano", 0, row((60, 64)))]
    loud = {"guitar": [-20.0] * 10, "other": [-31.0] * 10, "piano": [-28.0] * 10}
    assert Y._copies(tracks, loud) == {1}
    assert Y._copies(tracks, {**loud, "other": [-19.0] * 10}) == set() and Y._copies(tracks, {}) == set()      # as loud: two instruments


def test_a_simple_reader_finds_every_instrument():
    """As the channel list of MIDI Song to Style: bank 0 and the General MIDI group of the number say which instrument it is. Bank 127: drums.
    The resets come first, then the sounds, then the first section, with enough time after each."""
    raw, _, _ = raw_of()
    for keyboard in ("", *Y.KEYBOARDS):
        mid, _, tracks = read(Y.midi(raw, {"keyboard": keyboard}))
        for t in (t for t in raw["tracks"] if t["part"]):
            events = tracks[t["part"]][0]
            bank = next(e.value for e in events if e.type == "control_change" and e.control == 0)
            program = next(e.program for e in events if e.type == "program_change")
            assert bank == 127 if t["drums"] else bank == 0 and program // 8 == t["program"] // 8, (keyboard, t["name"], bank, program)
    at, times = 0, {}
    for e in mid.tracks[0]:
        at += e.time
        times.setdefault("marker" if e.type == "marker" else tuple(e.data[:1]) if e.type == "sysex" else "", at)
    sounds = next(iter(tracks.values()))[0]
    voices = sum(e.time for e in sounds[: next(i for i, e in enumerate(sounds) if e.type == "program_change") + 1])
    pause = 0.05 * raw["tempo"] / 60 * Y.PPQ
    assert times[0x7E,] == 0 and times[0x43,] > pause and voices > times[0x43,] + pause and times["marker"] > voices + pause
    assert times["marker"] == raw["meter"] * Y.PPQ                                     # one bar


def test_a_kind_without_a_standard_sound():
    """Every kind of sound of every instrument has a sound that Yamaha's app knows, or the next kind takes its place."""
    from songtomidi import library

    for keyboard in Y.KEYBOARDS:
        for program in range(112):
            for first in library.choices(program):
                v = Y.voices(keyboard, {"drums": False, "program": program, "near": [first]}, standard=True)[0]
                row = next(r for _, rows in keyboards.groups(keyboard) for r in rows if keyboards.sound_id(r) == v["id"])
                assert keyboards.is_standard(row, v["kind"]), (keyboard, first, row)


def test_the_file_has_the_texts_that_the_yamaha_app_reads():
    raw, _, _ = raw_of()
    mid, marks, tracks = read(Y.midi(raw, {}))
    # MIDI Song to Style Owner's Manual, page 32
    sections = {"Intro 1", "Intro 2", "Intro 3", "Main A", "Main B", "Main C", "Main D", "Fill A", "Fill B", "Fill C", "Fill D",
                "Break", "Ending 1", "Ending 2", "Ending 3"}
    parts = {"Rhy1", "Rhy2", "Bass", "Chd1", "Chd2", "Pad", "Phr1", "Phr2"}
    assert {m for m, _ in marks} == {s["name"] for s in raw["sections"]} | {"End of Section"} <= sections | {"End of Section"}
    assert marks[-1][0] == "End of Section"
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
        assert name == "End of Section" or b - a == by[name] * bar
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
    # a triplet and a 32nd note next to each other: they are too near for two notes of one pitch
    assert Y._cut([(1 / 3, 0.5, 60, 70), (0.375, 0.5, 60, 90)], 0, 4, drums=False) == [(1 / 3, 0.5, 60, 90)]


def test_the_rhythm_keeps_a_swing_and_a_straight_fill_in_it():
    rng = np.random.default_rng(0)
    u = np.concatenate([[k, k + 0.64] for k in range(80)]) + rng.normal(0, 0.012, 160)
    places = B.rhythm(u, False)
    assert len(places) == 2 and abs(places[1] - 0.64) < 0.011
    fill = np.array([80, 80.25, 80.5, 80.75]) + 0.004
    assert np.allclose(B.snap(fill, places, False), [80, 80.25, 80.5, 80.75])
    assert np.allclose(B.rhythm(np.arange(100) / 4, False), [0, 0.25, 0.5, 0.75])
    three = np.array([4, 4.333, 4.667]) + 0.002
    assert np.allclose(B.snap(three, np.arange(4) / 4, False), [4, 13 / 3, 14 / 3])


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
        t, _ = read(Y.midi(raw, {"keyboard": keyboard, "chosen": voices or {}}))[2]["Bass"]
        cc = {e.control: e.value for e in t if e.type == "control_change"}
        return cc[0], cc[32], next(e.program for e in t if e.type == "program_change") + 1
    assert bank("") == (0, 0, 34)                                                             # the basic sound
    assert bank("PSR-SX720") == (0, 114, 34)                                                  # ElectricBass
    bass = next(t for t in raw["tracks"] if t["name"] == "Bass")
    number = str(bass["id"])
    assert bank("PSR-SX720", {number: "0/112/35"}) == (0, 112, 35)
    # a sound that only the keyboard knows: it is in the style file, and Yamaha's app gets the nearest sound that it knows
    special = next(x[0] for _, rows in Y.all_sounds("PSR-SX720")["notes"] for x in rows if x[0].startswith("8/"))
    msb, lsb, program = (int(x) for x in special.split("/"))
    chosen = {"keyboard": "PSR-SX720", "chosen": {number: special}}
    volume = volumes(raw, chosen)["Bass"]
    assert Keyboard(F.style(raw, chosen)).setup[10] == {7: volume, 10: 64, 91: 6, 0: msb, 32: lsb, "program": program - 1}
    assert bank("PSR-SX720", {number: special}) == (0, 114, 34)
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
        return x[: len(x) - int(Y.RING_S * rate)]                           # without the time in which it rings out
    x = play(piano["part"])
    assert len(x) == pytest.approx(main["bars"] * 4 * 60 / raw["tempo"] * 32000, abs=2) and 0.02 < np.abs(x).max() < 1
    # another sound, another key: another sound, as loud as before
    organ = next(v[0] for g, rows in Y.all_sounds("PSR-SX720")["notes"] for v in rows if v[2] == "jazzorgan")
    # Yamaha's app knows CleanGuitar and ElectricBass, and not 50sVintageAmp and AmbientGrand
    assert {"0/112/28", "0/114/34"} <= Y._standard("PSR-SX720") and not {"8/41/4", "104/9/1"} & Y._standard("PSR-SX720")
    y, z = play(piano["part"], chosen={str(piano["id"]): organ}), play(piano["part"], shift=3)
    for other in (y, z):
        assert np.abs(np.corrcoef(x[:, 0], other[:, 0])[0, 1]) < 0.9
        assert balance.measure(other[:, 0], 32000) == pytest.approx(balance.measure(x[:, 0], 32000), abs=1.5)
    # the place: left is louder
    assert x.shape[1] == 1                                                                  # the page adds the place between left and right
    piano["pan"] = 20
    assert next(t for t in Y.view(raw, choice)["tracks"] if t["id"] == piano["id"])["pan"] == 20
    # the volumes of the file: the parts are next to each other as loud as the balance wants them
    c = Y.check(raw, choice)
    sections, _, auto, _, _ = Y._levelled(raw, c)
    notes = next(s for s in sections if s["name"] == "Main A")["notes"]
    turned = next(s for s in sections if s["name"] == "Main A")["expression"]
    want = [balance.loudness("bass", notes["Bass"], 1.0, 0.5) + 40 * np.log10(auto["Bass"] * turned["Bass"]),
            balance.loudness("piano", notes[piano["part"]], 1.0, 0.5) + 40 * np.log10(auto[piano["part"]] * turned[piano["part"]])]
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
    bass = next(t for t in before["tracks"] if t["label"] == "Bass")
    assert before["names"] == list(V.NAMES) and before["soundNames"] == {}                   # the page needs the order of the buttons for "+"
    b.yamaha_choice_keep({"chosen": {str(bass["id"]): bass["voices"][1]["id"]}, "keyboard": "PSR-SX720"})
    assert bass["voices"][1]["kind"] == bass["voices"][0]["kind"]
    again = backend(tmp_path, monkeypatch, raw)
    after = again.yamaha()
    assert after["keyboard"] == "PSR-SX720" and after["tracks"] == before["tracks"] and after["loud"] == before["loud"]


def test_sections_that_overlap_are_all_complete_in_the_file():
    """Each section is written on its own: the same bars can be in two sections."""
    raw, _, _ = raw_of()
    first = raw["phrases"][1][0]
    choice = {"sections": [{"name": "Main A", "bar": first, "bars": 8}, {"name": "Main B", "bar": first, "bars": 4},
                           {"name": "Fill A", "bar": first + 3, "bars": 1},
                           {"name": "Intro 1", "bar": first + 2, "bars": 4}]}
    _, marks, tracks = read(Y.midi(raw, choice))
    bar, end = 4 * Y.PPQ, len(raw["lines"]) - 1 - first
    # the intro has the first choice of its place in the song (the count starts there); the others come after the last bar of the song
    assert [(n, t // bar + 2) for n, t in marks] == [("Intro 1", 2), ("End of Section", 6), ("Main A", end), ("Main B", end + 8),
                                                     ("Fill A", end + 12), ("End of Section", end + 13)]
    notes = [(on + 2 * bar, p) for on, _, p in tracks["Bass"][1]]
    part = lambda a, n: sorted((on - a * bar, p) for on, p in notes if a * bar <= on < (a + n) * bar)
    assert part(end, 4) == part(end + 8, 4) != [] and part(end + 3, 1) == part(end + 12, 1) and part(end + 2, 4) == part(2, 4)


def test_the_file_for_yamahas_app_has_the_whole_song():
    """Each bar of the song is in the file, in its order: Yamaha's app shows the same bars as the window."""
    raw, _, _ = raw_of()
    _, marks, tracks = read(Y.midi(raw, {}))
    bar, lines = 4 * Y.PPQ, [raw["beats"][x] for x in raw["lines"]]
    first = next(s["bar"] for s in raw["sections"] if s["name"] == marks[0][0])              # the count of the ticks starts at the first section
    at = {name: t // bar + first for name, t in marks if name != "End of Section"}
    in_place = [s for s in raw["sections"] if at[s["name"]] == s["bar"]]
    assert {"Intro 1", "Main A", "Ending 1"} <= {s["name"] for s in in_place}
    assert all(at[s["name"]] >= len(lines) - 1 for s in raw["sections"] if s not in in_place)       # a fill inside a verse: also after the song
    for name, part in (("Bass", "Bass"), ("Piano", "Chd2")):
        notes = [n for t in raw["tracks"] if t["name"] == name for n in t["notes"]]
        song = {(int(np.searchsorted(lines, on + 0.03) - 1), p) for on, _, p, _ in notes}
        mine = {(on // bar + first, p) for on, _, p in tracks[part][1] if on // bar + first < len(lines) - 1}
        last = {s["bar"] + s["bars"] - k for s in in_place if s["name"].startswith("Ending") for k in (1, 2)}        # the last chord of an ending
        last |= {b for s in in_place if s.get("grows") for b in range(s["bar"], s["bar"] + s["bars"] // 2)}       # one instrument starts alone
        assert {x for x in song if x[0] not in last} == {x for x in mine if x[0] not in last}


def test_a_song_of_an_older_version_gets_the_new_buttons():
    """It has other bars, and the instruments of these bars. What the user changed stays."""
    now, _, _ = raw_of()
    best = [dict(s, bars=2) if s["name"].startswith("Main") else s for s in now["sections"]]
    old = {**{k: v for k, v in now.items() if k not in ("plan", "looks")}, "whole": True, "sections": best,
           "phrases": [[*p[:4], p[6]] for p in now["phrases"]],
           "tracks": [{**t, "part": "" if t["name"] == "Bass" else t["part"]} for t in now["tracks"]]}
    new = Y.renew(old)
    assert new["sections"] == now["sections"] and new["phrases"] == now["phrases"]
    assert [t["part"] for t in new["tracks"]] == [t["part"] for t in now["tracks"]]
    assert Y.renew(new) is new and Y.renew(now) is now
    parts = {str(t["id"]): t["part"] for t in old["tracks"]}
    mine = {"name": "Main B", "bar": best[0]["bar"], "bars": 4}
    kept = {"sections": [next(s for s in best if s["name"] == "Main A"), mine], "parts": parts, "shift": 1}
    first = next(s for s in now["sections"] if s["name"] == "Main A")
    assert Y.newer(new, kept) == {"sections": [first, mine], "shift": 1}                        # the buttons that the user removed stay away
    empty = {**old, "sections": [s for s in best if s["name"] not in ("Intro 2", "Break")]}      # version 0.32 left these empty
    assert [s["name"] for s in Y.newer(Y.renew(empty), kept)["sections"]] == ["Main A", "Main B", "Intro 2", "Break"]
    assert Y.newer(new, {**kept, "plan": Y.PLAN})["sections"] == kept["sections"]
    assert Y.newer(new, {"parts": {**parts, "0": ""}}) == {"parts": {**parts, "0": ""}} and Y.newer(now, kept) == kept


def test_an_ending_rings_and_dies_away():
    """The last chord is the chord of the key on beat 1 of its bar. No note is cut: they all sound to the end, and get softer."""
    raw, _, _ = raw_of()
    for shift, root in ((0, 0), (2, 2)):
        ending = next(s for s in Y._arrange(raw, Y.check(raw, {"shift": shift}))[0] if s["name"] == "Ending 1")
        home, end = ending["home"], ending["beats"]
        assert end - home == 8 and Y.fading(ending) == (home + 4, end)
        for part, x in ending["notes"].items():
            last = x[x[:, 0] >= home - 1e-6]
            assert len(last) and (x[x[:, 0] < home - 1e-6][:, 1] <= home + 1e-6).all(), part
            if part not in Y.DRUM_PARTS:
                assert (last[:, 1] > end - 0.05).all() and {int(p - root) % 12 for p in last[:, 2]} <= {0, 4, 7} and (last[0, 2] - root) % 12 == 0
    k = Keyboard(F.style(raw, {}))
    section, q = k.sections["Ending A"], k.song.ticks_per_beat
    bass = [((t - section["start"]) / q, m.value) for t, m in k.events
            if m.type == "control_change" and m.control == 11 and m.channel == CHANNEL["Bass"] and section["start"] <= t < section["start"] + end * q]
    late = [v for t, v in bass if t > home + 4]
    usual = bass[0][1]
    assert all(v == usual for t, v in bass if t <= home + 4) and late[-1] == int(V.FADE * usual / 127) and late == sorted(late, reverse=True)
    page = sf.read(io.BytesIO(Y.piece(raw, {}, "Ending 1", "Bass")), always_2d=True)[0][:, 0]
    at = lambda beat: np.abs(page[int(beat * Y._beat_s(raw) * 32000):][:3200]).max()
    assert at(home) > 0.02 and at(end - 0.3) < 0.1 * at(home)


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
    main = dict(marks)["Main D"]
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


@pytest.mark.parametrize("seed", range(10))
def test_random_songs_keep_the_rules_of_a_style_file(seed):
    """Songs in 4/4, 3/4 and 6/8 with short bars, missing instruments, key changes and odd notes."""
    r = np.random.default_rng(seed)
    meter, bars = [4, 3, 2][seed % 3], int(r.integers(1, 40))
    numbers = np.concatenate([np.arange(meter if r.random() > 0.05 or meter == 2 else meter - 1) for _ in range(bars)] + [np.zeros(1, int)])
    g = B.Grid(r.uniform(0, 2) + 0.5 * np.arange(len(numbers)), numbers, meter, 0.9, meter == 2)
    planned = []
    for stem, program, name in (("drums", 0, "Drums"), ("bass", 33, "Bass"), ("guitar", 27, "Guitar"), ("piano", 0, "Piano"),
                                ("other", 38, "Synth bass"), ("other", 61, "Brass"), ("other", 48, "Strings"), ("vocals", 52, "Vocals")):
        n = int(r.integers(1, 200))
        if r.random() < 0.3:
            continue
        on = g.times[0] + np.sort(np.round(r.uniform(-1, len(numbers) + 1, n) * 12) / 12) * 0.5
        pitch = r.choice([36, 38, 40, 42, 46, 49, 54, 69], n) if stem == "drums" else 48 + r.choice([0, 1, 4, 7, 12], n)
        notes = np.stack([on, on + r.exponential(0.5, n) + 0.02, pitch, r.integers(1, 128, n)], 1)
        planned.append((stem, Part(name.lower(), program, notes, stem == "drums"), MergeLine(stem, name, n, True)))
    parts = [PartIn(line.name, stem, p.is_drum, p.notes, p.program) for stem, p, line in planned]
    song_chords = C.find(parts, g.times, g.numbers, meter)
    assert len(song_chords) == len(g.times) - 1
    found = S.choose(r.random((int(g.times[-1] * 50) + 50, 128)), g, parts)
    if not found:
        return
    key = build(parts, "", "", g, C.song_key(song_chords, g.bars)[0])["key"]
    raw = Y.prepare(planned, g, found, song_chords, key, "Song", "", g.times[-1])
    assert all(s["bar"] >= 0 and 1 <= s["bars"] <= (10 if s["name"] == "Ending 3" else 8) and s["bar"] + s["bars"] <= bars for s in raw["sections"])
    raw["lift"] = [int(x) for x in r.choice([0, 0, 1, -2], bars)]
    for choice in ({}, {"beat": 1, "shift": -3}, {"parts": {str(t["id"]): "Rhy1" if t["drums"] else "Chd1" for t in raw["tracks"]}}):
        same_notes_on_the_keyboard(raw, choice)
        _, marks, _ = read(Y.midi(raw, choice))                                    # read: no note sounds two times
        assert marks[-1][0] == "End of Section" and all(t % (Y.PPQ // 2) == 0 for _, t in marks)


# ---- the style file ------------------------------------------------------------------------------------------------------------

CHANNEL = {part: channel for part, _, channel in Y.PARTS}


def same_notes_on_the_keyboard(raw, choice):
    """When the player plays the chords of the song, the keyboard plays each section as SongToMIDI: all its notes, and no other ones. A note that
    sounds longer than its chord is played again with the next chord."""
    c = Y.check(raw, choice)
    beat = 1.5 if raw["compound"] else 1.0
    wanted = {}
    for s in Y._levelled(raw, c)[0]:
        notes = [(CHANNEL[part], a, min(b, s["beats"]), int(p), round(v)) for part, x in s["notes"].items() for a, b, p, v in x]
        wanted[s["name"]] = (s, sorted(notes, key=lambda n: (n[0], round(n[1] * beat * F.PPQ), n[3], n[4])))
    keyboard = Keyboard(F.style(raw, choice))
    assert set(keyboard.sections) == {F.MARKERS[n] for n in wanted}
    tonic, minor = V.tonic(raw, c["shift"])
    for name, (s, notes) in wanted.items():
        section = keyboard.sections[F.MARKERS[name]]
        assert section["end"] - section["start"] == s["beats"] * beat * F.PPQ
        held = Y.held_chords(raw, s["chords"], c["shift"])
        chord = lambda t, held=held: (lambda r, m: (r, 8 if m else 0))(*held[min(int(t / beat + 1e-3), len(held) - 1)])
        if name.startswith(("Intro", "Ending")):
            chord = lambda t: (tonic, 8 if minor else 0)
        got = {(ch, round(a / beat, 2), p): v for ch, a, _, p, v in keyboard.play(F.MARKERS[name], chord)}
        first = {(ch, round(a, 2), p): v for ch, a, _, p, v in notes if 6 < p < 121}
        assert first.items() <= got.items()
        for ch, a, p in got.keys() - first.keys():
            assert held[int(a + 1e-3)] != held[int(a - 0.01)] and any(n[0] == ch and n[3] == p and n[1] < a < n[2] for n in notes)


def test_the_keyboard_plays_what_the_window_plays():
    raw, _, _ = raw_of()
    for choice in ({}, {"shift": 5, "keyboard": "PSR-SX720"}, {"beat": 1, "keyboard": "Genos2"}):
        same_notes_on_the_keyboard(raw, choice)


def test_a_style_that_follows_the_left_hand():
    raw, _, _ = raw_of()
    k = Keyboard(F.style(raw, {}))
    bass = lambda root, kind=0: {p % 12 for ch, _, _, p, _ in k.play("Main A", lambda t: (root, kind)) if ch == 10}
    chords = lambda root, kind=0: {p % 12 for ch, _, _, p, _ in k.play("Main A", lambda t: (root, kind)) if ch in (11, 12, 13, 14, 15)}
    assert bass(0) == {0} and bass(5) == {5} and bass(11, 10) == {11}              # one chord, also where the song changes its chord
    assert chords(0) == {0, 4, 7} and chords(9, 8) == {9, 0, 4} and chords(7, 19) == {7, 11, 2}


def test_a_note_that_sounds_longer_than_its_chord_is_played_again():
    held = [(0, False)] * 4 + [(7, False)] * 4 + [(9, True)] * 4
    over = F._over_c(np.array([[0, 10, 67, 80], [3.5, 4.1, 60, 70]]), held, False, F.HIGH_KEY)
    assert over[:, :3].tolist() == [[0, 4, 67], [3.5, 4.0, 60], [4, 8, 72], [8, 10, 71]]      # G is the 5th of C, the root of G, the 7th of A minor
    assert F._over_c(np.array([[0, 1, 64, 80], [8, 9, 72, 80]]), held, True, F.HIGH_KEY)[:, 2].tolist() == [63, 75]      # the thirds of a minor chord


def test_an_instrument_does_not_jump_over_one_chord():
    """C, F, G and A minor in the song, with the bass on 36, 29, 31 and 33: over the chord C, all are 36. With "High Key" F sharp for all, F was at
    24."""
    held = [(0, False)] * 4 + [(5, False)] * 4 + [(7, False)] * 4 + [(9, True)] * 4
    bass = np.array([[b * 4 + k, b * 4 + k + 0.9, p, 90] for b, p in enumerate((36, 29, 31, 33)) for k in range(4)], float)
    high, first = F._high_key(bass, held, 4)
    assert high < 5 and first == 36 and set(F._over_c(bass, held, False, high)[:, 2]) == {36}
    fill = bass[4:8] - [4, 4, 0, 0]
    assert F._high_key(fill, held[4:8], 4, 36.0)[0] < 5 and F._high_key(fill, held[4:8], 4, 24.0)[0] >= 5          # as the Main after it
    raw, _, _ = raw_of()
    k = Keyboard(F.style(raw, {}))
    assert len(k.rules) == len(raw["sections"])                       # each section has its own rules


def test_the_style_file_has_the_form_of_a_yamaha_style():
    """The rules that all 58 real style files keep, and the common faults that a style course names (EXPERTS, The style file)."""
    raw, _, _ = raw_of()
    k = Keyboard(F.style(raw, {"keyboard": "PSR-SX720"}))
    q, marks = k.song.ticks_per_beat, [(t, m.text) for t, m in k.events if m.type == "marker"]
    assert q == 1920 and marks[:3] == [(0, "SFF1"), (0, "SInt"), (4 * q, "Main A")]
    assert [m for _, m in marks[2:]] == sorted((F.MARKERS[s["name"]] for s in raw["sections"]), key=[F.MARKERS[n] for n in F.ORDER].index)
    assert all(k.sections[n]["end"] - k.sections[n]["start"] == 4 * q for n in k.sections if "Fill" in n)
    for s in k.sections.values():                                              # a bar with no event stops some keyboards
        for bar in range(s["start"], s["end"], 4 * q):
            assert any(bar <= t < bar + 4 * q and m.type == "control_change" for t, m in k.events)
    for channel, setup in k.setup.items():
        assert {0, 7, 10, 32, 91, "program"} <= set(setup) and (setup[0] == 127) == (channel in (8, 9))
    for rules in k.rules.values():
        drums = [c for c in rules if c.to in (8, 9)]
        assert drums and all((c.chords, c.rule, c.table) == (0x7FFFFFFFF, 1, 0) for c in drums)                      # also with no chord
        for to in {c.to for c in rules}:                                       # each chord has one version of each part
            assert all(sum(c.plays(kind) for c in rules if c.to == to) == 1 for kind in range(34))
    assert F.file_name("Für Elise - Beethoven") == "Fur Elise - Beethoven.sty"
    assert F.file_name("上を向いて歩こう") == "Song.sty" and len(F.file_name("x" * 200)) == 50


# ---- the style from the bars that were chosen ------------------------------------------------------------------------------------

def track(i, stem, program, notes, name="", near=()):
    return {"id": i, "name": name or f"T{i}", "stem": stem, "drums": stem == "drums", "program": program, "pan": 64, "near": list(near),
            "notes": np.asarray(notes, float).reshape(-1, 4)}


def test_the_instruments_of_the_chosen_bars_get_the_parts():
    """Bars of 2 s; the style has bars 4 to 7 and 12 to 15."""
    line = lambda a, b, pitch=60, each=0.5: [[t, t + 0.4, pitch, 80] for t in np.arange(2 * a, 2 * b, each)]
    tracks = [track(0, "bass", 33, line(0, 8, 40)), track(1, "guitar", 27, line(0, 40, 70, 0.125)[:200]),      # a solo in bars 0 to 12
              track(2, "other", 80, line(12, 16)), track(3, "other", 38, line(8, 16, 38)), track(4, "piano", 0, line(20, 40)),
              track(5, "other", 73, line(4, 8)), track(6, "other", 56, line(12, 14)), track(7, "other", 61, line(4, 6)),
              track(8, "other", 66, line(12, 16)), track(9, "other", 57, line(14, 16))]
    beats = np.arange(161) * 0.5
    spans = Y._half_beats(beats, np.arange(0, 161, 4), [{"name": "Main A", "bar": 4, "bars": 4}, {"name": "Main B", "bar": 12, "bars": 4}])
    sounds = Y.presence(tracks, spans)
    assert len(sounds[0]) == 2 * 2 * 32 and sounds[4].sum() == 0 and sounds[0].sum() == 64
    use = Y.assign(tracks, 0.5, sounds)
    assert use[4] == "" and use[0] == use[3] == "Bass"                   # the piano does not play there; the second bass fills the gaps
    pitched = [use[i] for i in (1, 2, 5, 8, 7, 6)]
    assert all(pitched) and len(set(pitched[:5])) == 5
    assert use[9] == use[6]                                              # two horns that do not play together share a part
    third = track(10, "other", 58, line(14, 16))                         # and a third one, before a horn would be silent
    again = Y.assign([*tracks, third], 0.5, Y.presence([*tracks, third], spans))
    assert again[10] == again[9] == again[6]
    Y._main_first(tracks, use, sounds)
    assert [t["id"] for t in tracks][:4] == [0, 1, 2, 3]
    soft = Y.presence(tracks, spans, {"bass": [-20.0] * 40, "other": [-40.0] * 40, "guitar": [-20.0] * 40})
    assert soft[2].sum() < 0.4 * sounds[2].sum() and soft[0].sum() == sounds[0].sum()


def test_a_second_bass_plays_where_the_first_one_is_silent():
    first = [(0.0, 1.0, 40, 90), (4.0, 5.0, 40, 90)]
    assert Y._in_gaps(first, [(0.5, 0.9, 38, 90), (1.0, 2.0, 38, 90), (4.0, 5.0, 28, 90)]) == [*first, (1.0, 2.0, 38, 90)]
    # the end of the first bass stops for the first note of the other one, and a long note stops when the first bass comes back
    assert Y._in_gaps([(3.0, 4.1, 40, 90)], [(4.0, 4.9, 38, 90)]) == [(3.0, 4.0, 40, 90), (4.0, 4.9, 38, 90)]
    assert Y._in_gaps([(4.0, 5.0, 40, 90)], [(2.0, 4.2, 38, 90)]) == [(4.0, 5.0, 40, 90), (2.0, 4.0, 38, 90)]


def test_the_bass_guitar_stays_the_bass():
    """The synthesizer bass plays in more bars, but the bass guitar is in the Bass track."""
    line = lambda a, b, pitch: [[t, t + 0.4, pitch, 80] for t in np.arange(2 * a, 2 * b, 0.5)]
    tracks = [track(0, "other", 38, line(4, 16, 38)), track(1, "bass", 33, line(4, 8, 40) + line(12, 14, 40))]
    beats = np.arange(81) * 0.5
    style = [{"name": "Main A", "bar": 4, "bars": 4}, {"name": "Main B", "bar": 12, "bars": 4}]
    sounds = Y.presence(tracks, Y._half_beats(beats, np.arange(0, 81, 4), style))
    assert sounds[0].sum() > sounds[1].sum()
    use = Y.assign(tracks, 0.5, sounds)
    Y._main_first(tracks, use, sounds)
    assert use == {0: "Bass", 1: "Bass"} and [t["id"] for t in tracks] == [1, 0]


def test_the_volume_of_the_bass_does_not_count_a_doubled_note():
    raw, _, _ = raw_of()
    raw = dict(raw, loud={t["stem"]: [-10.0] * (len(raw["lines"]) - 1) for t in raw["tracks"]})
    bass = next(t for t in raw["tracks"] if t["part"] == "Bass")
    two = dict(raw, tracks=[*raw["tracks"], dict(bass, id=99, stem="other", program=38)])
    assert volumes(two, {}) == volumes(raw, {})


def test_a_main_does_not_repeat_the_crash_that_opens_it():
    hats = [[k / 2, k / 2 + 0.1, 42, 70] for k in range(1, 32)]
    drums = np.array([[0.0, 0.1, 49, 110], [0.0, 0.1, 36, 100], *hats])
    out = Y._no_crash(drums, 4)
    assert 49 not in out[:, 2] and [42.0, 70.0] in out[out[:, 0] == 0][:, 2:].tolist() and len(out) == len(drums)
    ride = np.array([[float(k), k + 0.1, 57, 100] for k in range(16)])   # the crash is the rhythm
    assert np.array_equal(Y._no_crash(ride, 4), ride)


def test_a_fill_lands_on_the_main_with_a_crash():
    """As in real style files: the crash of beat 1 is the last moment of the fill, so it does not come again when the Main repeats."""
    kit = [[float(k) / 2, k / 2 + 0.1, 42, 80] for k in range(40)] + [[k, k + 0.1, 38 if k % 2 else 36, 100] for k in range(20)]
    rows = lambda more: {"Rhy2": sorted((float(a), float(b), int(p), int(v)) for a, b, p, v in kit + more)}
    fill = {"Rhy2": np.array([[0, 0.1, 36, 100], [1, 1.1, 38, 100], *[[3 + k / 4, 3.1 + k / 4, 45, 90] for k in range(4)], [3, 3.1, 38, 90]], float)}
    heard = Y._landing(rows([[8.0, 8.1, 57, 90]]), fill, 4, 8.0, 16.0)
    assert heard[:2] == ("Rhy2", 57) and heard[2] == pytest.approx(90 / 80)
    assert Y._landing(rows([[16.0, 16.1, 49, 90]]), fill, 4, 8.0, 16.0)[1] == 49      # the crash that opens the Main at its own place in the song
    assert Y._landing(rows([]), fill, 4, 8.0, 16.0) == ("Rhy2", 49, 0.0)              # not heard between the other drums: a soft one
    toms = {"Rhy2": fill["Rhy2"][fill["Rhy2"][:, 2] != 38]}
    assert Y._landing(rows([]), toms, 4, 8.0, 16.0) is None                  # a quiet song without a snare: no cymbal
    assert Y._landing({}, {}, 4, 8.0, 16.0) is None
    raw, _, _ = raw_of()
    sections = {s["name"]: s for s in Y._levelled(raw, Y.check(raw, {}))[0]}
    assert not np.isin(sections["Fill A"]["notes"]["Rhy2"][:, 2], Y.CRASHES).any()           # the drums of Main A are light: no crash
    fill, main = sections["Fill D"], sections["Main D"]
    last = fill["notes"]["Rhy2"][-1]
    assert last[0] == pytest.approx(fill["beats"] - Y.LAST) and last[1] < fill["beats"] and last[2] == 49 and Y.CRASH[0] <= last[3] <= Y.CRASH[1]
    assert not any(x[0] < 0.1 and x[2] == 49 for x in main["notes"]["Rhy2"])
    k = Keyboard(F.style(raw, {}))                                          # it also ends before the Main starts
    assert any(p == 49 and end - a < 60 for (_, a, _, p, _), end in ((n, k.sections["Fill In DD"]["end"]) for n in k.sections["Fill In DD"]["notes"]))


def test_a_piece_rings_out_after_its_end():
    """What the page plays: after a piece, the held notes stop and the cymbals ring; a change in the middle has the same sound as the piece."""
    raw, _, _ = raw_of()
    choice, rate = {"keyboard": "PSR-SX720"}, 32000
    main = next(s for s in raw["sections"] if s["name"] == "Main A")
    play = lambda name, part, line=None: sf.read(io.BytesIO(Y.piece(raw, choice, name, part, line)), always_2d=True)[0][:, 0]
    whole, bar = play("Main A", "Bass"), 4 * 60 / raw["tempo"] * rate
    assert len(whole) == pytest.approx(main["bars"] * bar + Y.RING_S * rate, abs=2)
    ring = play("Main A", "Bass", 2)
    assert len(ring) == pytest.approx(Y.RING_S * rate, abs=2)
    at = int(round(2 * bar))
    assert abs(ring[0] - whole[at - 1]) < 0.05 and np.abs(ring[: rate // 20]).max() > 0.01 and np.abs(ring[rate // 2:]).max() < 1e-3
    drums = play("Fill D", "Rhy2")
    end = int(round(bar))
    assert np.abs(drums[end: end + rate // 10]).max() > 0.01 and np.abs(drums[end + rate: end + rate + 3200]).max() > 1e-4         # the crash


def test_an_ending_gets_slower():
    """ENDING/rit.: the same sound up to the place where it starts, then each beat is longer, 1.7 times at the end."""
    raw, _, _ = raw_of()
    choice, rate, beat = {"keyboard": "PSR-SX720"}, 32000, 60 / raw["tempo"]
    play = lambda slow: sf.read(io.BytesIO(Y.piece(raw, choice, "Ending 1", "Bass", None, slow)), always_2d=True)[0][:, 0]
    even, rit = play(None), play(2 * beat)
    long = len(even) / rate - Y.RING_S - 2 * beat
    assert len(rit) - len(even) == pytest.approx(Y.RIT * long * rate, abs=3)
    same = int(1.9 * beat * rate)
    assert np.abs(even[:same] - rit[:same]).max() < 0.02 and np.abs(rit).max() > 0.05
    times = Y.slower(np.arange(0.0, 9.0), 4.0, 8.0)
    assert list(times[:5]) == [0, 1, 2, 3, 4] and (np.diff(times, 2)[3:7] > 0).all() and times[8] == pytest.approx(8 + 4 * Y.RIT)


def test_the_loudness_of_each_instrument_for_the_page():
    """The server gives the original song at the level of one instrument (minus.part), and the page adds what the instruments of the section have
    together."""
    raw, _, _ = raw_of()
    loud = Y.levels(raw, {})["loud"]
    assert set(loud) == {s["name"] for s in raw["sections"]}
    assert all(-12 < x < 4 for name, row in loud.items() if name not in ("Intro 2", "Break", "Ending 2") for part, x in row.items()
               if not (name.startswith("Intro") and part == "Rhy2"))                  # the drummer has one beat there


def test_an_instrument_that_stops_for_a_bar_plays_its_own_bar_there():
    """Ikaw (Yeng Constantino), 2026-12-27: 5, 14, 13 and 9 hits in the bars of a Main. In each round, the drums would start again."""
    drums = np.array([[b * 4 + k / 2, b * 4 + k / 2 + 0.1, 42, 90] for b in range(1, 4) for k in range(8)] + [[0, 0.1, 36, 90]], float)
    chords = [(0, False)] * 4 + [(7, False)] * 4 + [(9, True)] * 4 + [(5, False)] * 4                          # C, G, Am, F
    tones = {1: (55, 59, 62), 2: (57, 60, 64), 3: (53, 57, 60)}
    guitar = np.array([[b * 4 + k, b * 4 + k + 0.9, p, 80] for b in tones for k in range(4) for p in tones[b]], float)
    line = np.array([[b * 4 + k, b * 4 + k + 0.9, 72, 80] for b in (0, 1, 3) for k in range(4)], float)
    out = Y._even({"Rhy2": drums, "Chd1": guitar, "Phr1": line}, 4, 4, chords, set())
    keys = lambda x, b: sorted((round(r[0] - 4 * b, 2), int(r[2])) for r in x if b * 4 - 0.05 <= r[0] < b * 4 + 3.95)
    assert all(keys(out["Rhy2"], b) == [(k / 2, 42) for k in range(8)] for b in range(4))
    assert keys(out["Chd1"], 0) == [(k, p) for k in range(4) for p in (60, 64, 67)]                             # bar 3 is Am: here it is C
    assert all(keys(out["Chd1"], b) == keys(guitar, b) for b in (1, 2, 3))
    assert np.array_equal(out["Phr1"], line)                                                                  # a single line can pause
    assert Y._even({"Chd1": guitar[:0]}, 4, 4, chords, set())["Chd1"].shape == (0, 4)


def test_a_track_that_only_leaked_gets_no_part():
    """We Belong Together, 2026-12-27: the song has no bass that the separation finds. The Bass track has soft pieces of the guitar, and the style
    played them as loud as the guitar."""
    raw, _, _ = raw_of()
    assert next(t for t in raw["tracks"] if t["stem"] == "bass")["part"] == "Bass"
    soft = Y._buttons({**raw, "loud": {**raw["loud"], "guitar": [-20.0] * len(raw["lines"]), "bass": [-45.0] * len(raw["lines"])}})
    bass = next(t for t in soft["tracks"] if t["stem"] == "bass")
    assert bass["part"] == "" and Y._why(soft)[bass["id"]].startswith("Not in the song")


def leader_of_the_band():
    """A guitar from the first bar to the last one, brass in a short interlude, and a march with drums and brass at the end"""
    raw, _, _ = raw_of()
    at, bars = np.array(raw["beats"])[raw["lines"]], len(raw["lines"]) - 1
    keys, other = next(t for t in raw["tracks"] if t["stem"] == "piano"), max(t["id"] for t in raw["tracks"]) + 1
    row = lambda b, k, n, p: [float(at[b] + k * (at[b + 1] - at[b]) / 4), float(at[b] + (k + n) * (at[b + 1] - at[b]) / 4) - 0.02, p, 90]
    guitar = {**keys, "name": "Picked acoustic guitar", "stem": "guitar", "program": 25,
              "notes": [row(b, k / 2, 0.5, 60 + (0, 4, 7, 12)[k % 4]) for b in range(bars) for k in range(8)]}
    wind = lambda k, name, program, pitch, where: {**keys, "id": other + k, "name": name, "stem": "other", "program": program, "near": [],
                                                   "notes": [row(b, k, 1, pitch + k) for b in where for k in range(4)]}
    march = range(bars - 4, bars)
    drums = {**next(t for t in raw["tracks"] if t["drums"]), "notes": [row(b, k, 0.2, p) for b in march for k, p in enumerate((36, 38, 36, 38))]}
    winds = wind(0, "Trumpet", 56, 72, (9, 10)), wind(1, "French horn", 60, 55, (9, 10, *march)), wind(2, "Brass section", 61, 62, march)
    there = lambda where, loud: [loud if b in where else -80.0 for b in range(bars)]
    loud = {"guitar": there(range(bars), -14.0), "other": there((9, 10, *march), -20.0), "drums": there(march, -20.0)}
    return {**raw, "tracks": [{**t, "part": ""} for t in (guitar, *winds, drums)], "loud": loud}


def test_each_instrument_of_the_song_is_on_and_a_button_plays_it():
    """Owner, 2026-12-29, Leader of the Band: "detected instruments turned off by default". The brass and the drums were "too soft", because the
    guitar alone plays most of the song."""
    raw = Y._buttons(leader_of_the_band())
    assert Y._why(raw) == {} and all(t["part"] for t in raw["tracks"]) and not Y._never(raw)
    plays = {s["name"]: s["notes"] for s in Y._arrange(raw, Y.check(raw, {}))[0]}
    assert all("Rhy2" not in x for name, x in plays.items() if name.startswith("Main"))                      # no drums where the song has none


def test_more_instruments_than_parts():
    """The style has 5 parts for them, next to the bass and the drums: those of one family go together, best the ones that do not play at the
    same time."""
    notes = np.array([[i * 0.5, i * 0.5 + 0.4, 60, 90] for i in range(40)])
    of = lambda *programs: [{"id": i, "name": str(i), "stem": "other", "drums": False, "program": p, "notes": notes} for i, p in enumerate(programs)]
    every = lambda n: {i: np.ones(8) for i in range(n)}
    use = Y.assign(of(0, 24, 48, 16, 56, 60), 0.5, every(6))                          # the horn goes to the trumpet
    assert all(use.values()) and use[4] == use[5] and len(set(use.values())) == 5
    use = Y.assign(of(24, 25, 0, 48, 16, 56), 0.5, every(6))                          # two guitars make room for the trumpet
    assert all(use.values()) and use[0] == use[1] and len(set(use.values())) == 5
    kits = [{**t, "name": name, "stem": "drums", "drums": True} for t, name in zip(of(0, 0, 0), ("Drums", "Percussion", "Percussion"))]
    assert list(Y.assign(kits, 0.5, every(3)).values()) == ["Rhy2", "Rhy1", "Rhy1"]


def test_an_instrument_that_the_recording_does_not_confirm_gets_no_part():
    """instruments.check: a wrong instrument in the style is worse than none. The user can switch it on."""
    raw, _, _ = raw_of()
    unsure = Y._buttons({**raw, "tracks": [{**t, "sure": t["stem"] != "piano"} for t in raw["tracks"]]})
    piano = next(t for t in unsure["tracks"] if t["stem"] == "piano")
    assert piano["part"] == "" and "does not confirm" in Y._why(unsure)[piano["id"]]


def test_an_instrument_with_few_notes_is_in_the_style():
    """The Boxer, 2026-12-26: a guitar with 4,309 notes, and a cello with 47, a harmonica with 73 and a double bass with 34 that the style left
    out."""
    guitar = np.array([[i * 0.1, i * 0.1 + 0.09, 60, 90] for i in range(1200)])
    cello, bass = (np.array([[i * 2.0, i * 2.0 + 1.8, p, 90] for i in range(20, 40)]) for p in (50, 36))
    tracks = [{"id": i, "name": n, "stem": s, "drums": False, "program": p, "notes": x} for i, (n, s, p, x) in enumerate(
        (("Guitar", "guitar", 25, guitar), ("Cello", "other", 42, cello), ("Double bass", "other", 43, bass)))]
    use = Y.assign(tracks, 0.5, {0: np.ones(100), 1: np.ones(100) * 0.3, 2: np.ones(100) * 0.3})
    assert use[2] == "Bass" and all(use.values()) and len(set(use.values())) == 3


def test_an_instrument_that_never_plays_is_off():
    """One bar of a Main with 8: the instrument would be on, and the user would never hear it."""
    beats, lines = np.arange(65) * 0.5, list(range(0, 65, 4))
    sections = [{"name": "Intro 1", "bar": 0, "bars": 2}, {"name": "Main A", "bar": 2, "bars": 8}, {"name": "Ending 1", "bar": 12, "bars": 4}]
    notes = lambda *bars: np.array([[b * 2.0, b * 2.0 + 1.5, 60, 90] for b in bars])
    assert [Y._plays(notes(*x), beats, lines, sections) for x in ((13, 14), (4, 5), (4, 5, 6, 7), (0,), (10,))] == [True, False, True, True, False]


def test_a_fill_is_its_main_with_the_drum_fill_of_the_song():
    """Owner, 2026-12-27: "their fills sound so random and do not transition well into the main". The band is the last bar of the Main, and the drums
    go from its groove into the fill of the song. Only a hole of the note writer is filled."""
    raw, _, _ = raw_of()
    section = lambda r, name: next(s for s in Y._arrange(r, Y.check(r, {}))[0] if s["name"] == name)
    fill, main, bar = section(raw, "Fill A"), section(raw, "Main A"), next(s for s in raw["sections"] if s["name"] == "Fill A")["bar"]
    beats, lines, last = np.array(raw["beats"]), raw["lines"], main["beats"] - 4
    keys = lambda x, a, b, at: {(round(4 * (r[0] - at)), int(r[2])) for r in x if a - 0.05 <= r[0] - at < b - 0.05}
    assert set(fill["notes"]) == set(main["notes"]) and fill["chords"] == main["chords"][-4:]
    for part, x in main["notes"].items():
        if part not in Y.DRUM_PARTS:
            assert keys(fill["notes"][part], 0, 4, 0) == keys(x, 0, 4, last) != set()
    drums = next(t for t in raw["tracks"] if t["drums"])
    u = [[x, 0, n[2]] for x, n in zip(np.interp(np.array(drums["notes"])[:, 0], beats, np.arange(len(beats))), drums["notes"])]
    assert keys(fill["notes"]["Rhy2"], 0, 2, 0) == keys(main["notes"]["Rhy2"], 0, 2, last)
    assert keys(fill["notes"]["Rhy2"], 2, 3.9, 0) == keys(u, 2, 3.9, lines[bar])
    a, b = beats[lines[bar]] - 0.05, beats[lines[bar] + 2] - 0.05
    missed = {**raw, "tracks": [{**t, "notes": [n for n in t["notes"] if not a <= n[0] < b]} if t["drums"] else t for t in raw["tracks"]]}
    made = section(missed, "Fill A")["notes"]["Rhy2"]
    assert (made[:, 0] < 2).sum() >= 4 and (made[:, 0] >= 3).sum() >= 3                 # the Main goes on, with a short fill


def test_a_break_that_the_song_does_not_have():
    """The band plays beat 1 and stops, and the drums go on. A break of the song stays as it is."""
    raw, _, _ = raw_of()
    at = next(s for s in raw["sections"] if s["name"] == "Main B")["bar"]
    made = {**raw, "stop": at, "sections": [{**s, "bar": at, "over": 1} if s["name"] == "Break" else s for s in raw["sections"]]}
    stops, real = (next(s for s in Y._arrange(r, Y.check(r, {}))[0] if s["name"] == "Break") for r in (made, {**made, "stop": -1}))
    assert stops["short"] and set(stops["notes"]) == {"Rhy2", "Bass", "Chd2"} and stops["notes"]["Rhy2"][:, 0].max() >= 3
    bass = stops["notes"]["Bass"]
    assert (bass[bass[:, 0] < 2.9, 1] <= 1).all() and (bass[:, 0] >= 2.9).any()         # and the band leads back into the Main on the last beat
    piano = stops["notes"]["Chd2"]                                # it is struck on beat 1 only, and its strings ring: no sudden silence
    assert set(piano[:, 0]) == {0, 3} and piano[piano[:, 0] < 1, 1].max() > 2.9
    assert real["notes"]["Bass"][:, 0].max() >= 3


def test_a_break_never_loses_the_beat():
    """The song stops in this bar. At its start, a silence of more than 1.5 beats is a hole: another bar is the break. Before the next Main, the
    drummer leads in, and when there is none, the band of this Main."""
    raw, _, _ = raw_of()
    bar = next(s for s in raw["sections"] if s["name"] == "Main B")["bar"] + 1
    beats, lines = np.asarray(raw["beats"]), raw["lines"]
    a, b, beat = beats[lines[bar]] - 0.1, beats[lines[bar + 1]] - 0.1, beats[1] - beats[0]

    def song(keep, drums=True):
        short = lambda n: [n[0], min(n[1], n[0] + 0.4 * beat), *n[2:]] if a <= n[0] < b else n
        tracks = [{**t, "notes": [short(n) for n in t["notes"] if not a <= n[0] < b or keep(n[0] - a)]} for t in raw["tracks"]
                  if drums or not t["drums"]]
        return {**raw, "stop": -1, "tracks": tracks,
                "sections": [{**s, "bar": bar, "over": 0} if s["name"] == "Break" else s for s in raw["sections"]]}
    stops = song(lambda t: t < 0.5 * beat)
    here = next(s for s in Y._arrange(stops, Y.check(stops, {}))[0] if s["name"] == "Break")["notes"]
    assert here["Rhy2"][:, 0].max() >= 3.4 and not ((here["Rhy2"][:, 0] > 0.5) & (here["Rhy2"][:, 0] < 2.9)).any() and bar not in Y._silent(stops)
    assert bar in Y._silent(song(lambda t: t > 2.5 * beat)) and bar not in Y._silent(song(lambda t: t < 0.5 * beat, drums=False))
    alone = song(lambda t: t < 0.5 * beat, drums=False)
    break_ = next(s for s in Y._led(alone)["sections"] if s["name"] == "Break")
    assert break_["over"] and break_["bar"] == bar
    assert bar not in Y._silent({**song(lambda t: t > 2.5 * beat), "stop": bar})              # a break that SongToMIDI makes is never silent


def test_an_ending_with_the_last_chord_of_the_song():
    """The notes of the song, and no chord that SongToMIDI writes. Other bars that the user chooses get one."""
    raw, _, _ = raw_of()
    last = len(raw["lines"]) - 1
    own = {**raw, "final": [last - 1, last],
           "sections": [{**s, "bar": last - 3, "bars": 3} if s["name"] == "Ending 1" else s for s in raw["sections"]]}
    ending = lambda r, c=None: next(s for s in Y._arrange(r, Y.check(r, c or {}))[0] if s["name"] == "Ending 1")
    assert not ending(own)["made"] and ending(own)["home"] == 8
    assert ending(own, {"sections": [{"name": "Ending 1", "bar": 10, "bars": 4}]})["made"] and ending(raw)["made"]


def test_a_last_chorus_in_a_higher_key_comes_back_to_the_key_of_the_song():
    raw, _, _ = raw_of()
    assert raw["lift"] == [0] * (len(raw["lines"]) - 1)
    end = next(s for s in raw["sections"] if s["name"] == "Ending 1")
    x = raw["beats"][raw["lines"][end["bar"]]] - 0.05
    higher = dict(raw, lift=[0] * end["bar"] + [2] * (len(raw["lift"]) - end["bar"]),
                  tracks=[dict(t, notes=[[*n[:2], n[2] + (0 if t["drums"] or n[0] < x else 2), n[3]] for n in t["notes"]]) for t in raw["tracks"]],
                  chords=[c and ([(c[0] + 2) % 12, *c[1:]] if i >= raw["lines"][end["bar"]] else c) for i, c in enumerate(raw["chords"])])
    assert F.style(higher, {}) == F.style(raw, {})
    # the bars of the file for Yamaha's app that are in no section keep the key of the song
    only = {"sections": [s for s in raw["sections"] if s["name"] == "Main A"]}
    (_, _, before), (_, _, after) = read(Y.midi(raw, only)), read(Y.midi(higher, only))
    changes = {p2 - p for (_, _, p), (_, _, p2) in zip(before["Bass"][1], after["Bass"][1])}
    assert changes == {0, 2}


def in_chords(text, up=0):
    """"C G Am7" -> the chords, one bar each."""
    names, kinds = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}, [t[0] for t in C.TYPES]
    return [C.Chord((names[c[0]] + up) % 12, kinds.index(c[1:])) for c in text.split() for _ in range(4)]


@pytest.mark.parametrize("up", [1, 2])
def test_a_last_chorus_in_a_higher_key_is_found(up):
    song_ = in_chords("C G Am F " * 6) + in_chords("C G Am F " * 2, up)
    lines = np.arange(0, len(song_) + 1, 4)
    fit, lift = C.song_key(song_, lines)
    assert lift == [0] * 24 + [up] * 8 and int(fit.argmax()) == 0
    # A minor, then A major: the first note of the key stays, so nothing moves
    assert C.song_key(in_chords("Am F C G " * 6 + "A D E A " * 3), np.arange(0, 145, 4))[1] == [0] * 36
    assert C.song_key([None] * 8, [0, 4, 8]) == (None, [0, 0]) and C.song_key([], [0]) == (None, [])


@pytest.mark.parametrize("chords, key", [("G C", "G major"), ("G Em C G", "G major"), ("A A D A", "A major"), ("Em Em Am Em", "E minor"),
                                         ("B E", "B major"), ("C G Am F", "C major"), ("Am F C G Am", "A minor")])
def test_the_key_from_the_chords_and_the_notes(chords, key):
    song_ = in_chords((chords + " ") * 8)
    notes = [[b / 2, b / 2 + 0.5, 48 + c.root + x, 80] for b, c in enumerate(song_) for x in C.TYPES[c.kind][1]]
    notes += [[b / 2, b / 2 + 0.5, 36 + c.root, 80] for b, c in enumerate(song_)]
    part = [PartIn("Piano", "piano", False, np.array(notes, float), 0)]
    beats = np.arange(len(song_) + 1) / 2
    found = C.find(part, beats, np.arange(len(beats)) % 4, 4)
    assert [c.name() for c in found[::4]] == [c.name() for c in song_[::4]]
    assert key_name(*find_key(part, C.song_key(found, np.arange(0, len(song_) + 1, 4))[0])) == key
    assert find_key(part[:0], None) == (0, "major")


def test_a_guitar_with_no_thirds_gets_the_chords_of_the_key():
    """E5 C5 G5 D5: in a song in G, the first one is E minor."""
    rows = [[2 * b, 2 * b + 1.9, 40 + root + x, 90] for b, root in enumerate([0, 8, 3, 10] * 6) for x in (0, 7, 12)]
    beats = np.arange(97) / 2
    found = C.find([PartIn("Guitar", "guitar", False, np.array(rows, float), 30)], beats, np.arange(97) % 4, 4)
    assert [c.name() for c in found[:16:4]] == ["Em", "C", "G", "D"]


def heard_chords(names: str, beat: float = 0.5) -> np.ndarray:
    """What the network says (chords.hear) for one chord in each bar of four beats: 80 % sure"""
    frames = np.zeros((round(len(names.split()) * 4 * beat * C.HEARD_FPS), sum(C.SPLIT)), np.float32)
    for bar, c in enumerate(in_chords(names)[::4]):
        triad, seventh = C.HEARD_AS[C.TYPES[c.kind][0]]
        a, b = (round((bar + x) * 4 * beat * C.HEARD_FPS) for x in (0, 1))
        frames[a:b, 1 + 12 * C.TRIADS.index(triad) + c.root] = 0.8
        frames[a:b, sum(C.SPLIT[:2]) + C.SEVENTHS.index(seventh)] = 0.8
    return frames


def test_the_notes_and_the_network_find_the_chords_together():
    """The note writer missed the sevenths and one third. The network heard them, but it took one chord for another one."""
    song_, beats = in_chords("Am7 Fmaj7 C G7 " * 3), np.arange(49) / 2
    rows = [[2.0 * b, 2.0 * b + 1.9, 48 + c.root + x, 80] for b, c in enumerate(song_[::4]) for x in C.TYPES[c.kind][1][:3] if b != 6 or x == 0]
    rows += [[2.0 * b, 2.0 * b + 1.9, 36 + c.root, 80] for b, c in enumerate(song_[::4])]
    part = [PartIn("Piano", "piano", False, np.array(rows, float), 0)]
    find = lambda answer: [c.name() for c in C.find(part, beats, np.arange(49) % 4, 4, answer)[::4]]
    assert "Am7" not in find(None) and find(heard_chords("Am7 Fmaj7 C G7 Am7 Fmaj7 C G7 Am7 Em C G7")) == ["Am7", "Fmaj7", "C", "G7"] * 3
    assert find(heard_chords("Am7 Fmaj7"))[:2] == ["Am7", "Fmaj7"]                 # the recording ends before the beats
    low = heard_chords("Am7 Fmaj7 C G7")
    low[round(4 * C.HEARD_FPS):round(6 * C.HEARD_FPS), C.SPLIT[0] + 1 + 4] = 0.9        # an E in the bass of the third bar
    assert find(low)[:4] == ["Am7", "Fmaj7", "C/E", "G7"]
    assert set(C.HEARD_AS) == {t[0] for t in C.TYPES if t[2] is not None}


def test_a_break_and_the_end_of_the_recording_have_no_new_chord():
    """Two bars of drums alone: the network hears no chord there, so the chord before goes on. After the end of the recording it says nothing."""
    beats, song_ = np.arange(49) / 2, in_chords("Am7 Fmaj7 C G7 " * 3)
    rows = [[2.0 * b, 2.0 * b + 1.9, 48 + c.root + x, 80] for b, c in enumerate(song_[::4]) for x in C.TYPES[c.kind][1] if b not in (6, 7)]
    answer = heard_chords("Am7 Fmaj7 C G7 Am7 Fmaj7 C G7 Am7 Fmaj7 C G7")
    at = lambda s: round(s * C.HEARD_FPS)
    answer[at(12):at(16)] = 0.01
    answer[at(12):at(16), 0], answer[at(12):at(16), 1 + 12 * 2 + 6] = 0.7, 0.2                    # no chord, or perhaps F#sus4
    answer = answer[:at(23)]                                                                     # the last bar has one second of sound
    answer[at(22):, C.SPLIT[0] + 1 + 11] = 0.3                                                   # not sure of the B in the bass of G7
    found = C.find([PartIn("Piano", "piano", False, np.array(rows, float), 0)], beats, np.arange(49) % 4, 4, answer)
    names = [c.name() for c in found[::4]]
    assert names[:6] == ["Am7", "Fmaj7", "C", "G7", "Am7", "Fmaj7"] and names[8:] == ["Am7", "Fmaj7", "C", "G7"]
    assert set(names[6:8]) <= {"Fmaj7", "Am7"}


def test_the_network_hears_a_chord():
    pytest.importorskip("torch")
    from songtomidi import chordnet as N

    rate, calls = 44100, []
    t = np.arange(rate * 30) / rate
    tones = lambda root: sum(np.sin(2 * np.pi * 440 * 2 ** ((root + x - 69) / 12) * k * t) / k for x in (0, 7, 12, 16, 19) for k in range(1, 6))
    x = np.where(t < 15, tones(48), tones(53)) * 0.1                                    # C, then F
    spec = N.spectrogram(x, rate)
    y = N.listen(spec, "cpu", lambda i, n: calls.append((i, n)))
    assert y.shape == (len(spec), sum(C.SPLIT)) and abs(len(y) / C.HEARD_FPS - 30) < 0.1 and calls == [(1, 2), (2, 2)]
    assert np.allclose(y[:, :C.SPLIT[0]].sum(1), 1, atol=1e-3)
    at = lambda s: int(y[round(s * C.HEARD_FPS), 1:C.SPLIT[0]].argmax())
    assert [at(s) for s in (5, 25)] == [0, 5]
    assert N.listen(N.spectrogram(np.zeros(100, np.float32), rate), "cpu", lambda *_: None).shape[1] == sum(C.SPLIT)      # a very short sound


def test_the_names_of_the_chords_fit_the_key():
    names = lambda fifths, mode="major", shift=0: " ".join(Y.spelling({"key": {"fifths": fifths, "mode": mode}}, shift))
    assert names(0) == "C C# D Eb E F F# G Ab A Bb B" and names(4) == "C C# D D# E F F# G G# A A# B"
    assert names(-3) == "C Db D Eb E F Gb G Ab A Bb B" and names(0, "minor").split()[8] == "G#" and names(0, shift=1) == names(-5)
    assert all(len(set(names(k, m).split())) == 12 for k in range(-6, 7) for m in ("major", "minor"))
    key = names(0).split()                                                   # a bass note belongs to its chord: E/G#, not E/Ab
    assert [C.Chord(*c).name(key) for c in ((8, 3), (4, 0, 8), (5, 1, 8), (10, 0, 2), (6, 7, 0))] == ["Abmaj7", "E/G#", "Fm/Ab", "Bb/D", "F#dim/C"]
    assert C.xf_event(C.Chord(4, 0, 8))[3:6] == [0x33, 0x00, 0x45] and tuple(C.xf_event(C.Chord(8, 0))) == (0x43, 0x7B, 0x01, 0x26, 0x00, 0x7F, 0x7F)


def test_a_bar_with_a_missing_note_gets_the_chord_of_its_repeats():
    """The same four chords eight times; in one bar, the note writer missed the third of the chord. E major is not in the key of C."""
    def names_of(whole):
        chords = (in_chords("C E Am F") * 8)[: 4 * whole: 4]
        rows = [[2.0 * b, 2.0 * b + 1.9, 48 + c.root + x, 80] for b, c in enumerate(chords) for x in C.TYPES[c.kind][1] if b != 5 % whole or x != 4]
        beats = np.arange(whole * 4 + 1) * 0.5
        found = C.find([PartIn("Piano", "piano", False, np.array(rows, float), 0)], beats, np.arange(len(beats)) % 4, 4)
        return [found[4 * b].name() for b in range(whole)]
    assert names_of(32) == ["C", "E", "Am", "F"] * 8
    assert names_of(4) == ["C", "Em", "Am", "F"]                             # with no repeats, only the key gives the third
    assert C.TYPES[10][0] == "5" and [t[0] for t in C.TYPES[:4]] == ["", "m", "7", "maj7"]                 # the songs in the history use the numbers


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
                     "final": {"path": str(folder / "Song.mid"), "yamaha": True}}
        self.data = {"yamaha_raw": raw}

    def read(self):
        return self.view, self.data


def volumes(raw, choice):
    """The automatic volume of each part"""
    return Y._levelled(raw, Y.check(raw, choice))[2]


def backend(tmp_path, monkeypatch, raw):
    from songtomidi import settings
    from songtomidi.gui import server
    from songtomidi.search import Song

    monkeypatch.setattr(settings, "cache_dir", lambda: tmp_path / "cache")
    b = server.Backend(str(tmp_path / "log.txt"), settings=settings.Settings(tmp_path / "s.json"), searcher=FakeSearcher(),
                       defer_hardware=True)
    b.run, b.song, b.sid = Done(tmp_path, raw), Song("Song", "Band", "", 30.0, ""), "x"
    return b


def save(b, folder, *kinds, choice=None):
    """The user saves these kinds of file. -> {kind: the name of its file, "" when it is not saved}"""
    r = b.save({"kinds": kinds, "folder": str(folder), "choice": choice})
    assert not r["problem"], r["problem"]
    return {f["kind"]: f["name"] for f in r["files"]}


def test_the_window_saves_the_yamaha_file(tmp_path, monkeypatch):
    raw, _, _ = raw_of()
    b = backend(tmp_path, monkeypatch, raw)
    b.save_prefs({"keyboard": "PSR-SX720"})
    page = b.yamaha()
    assert page["keyboard"] == "PSR-SX720" and page["audio"] == [] and "notes" in page["tracks"][0]
    assert isinstance(page["tracks"][0]["notes"], int)                       # the page does not get each note a second time
    assert Y._labels([{"name": x} for x in ("Guitar · a", "Bass", "Guitar · a")]) == ["Guitar · a", "Bass", "Guitar · a 2"]
    assert "yamaha_raw" not in b.snapshot([])["data"]
    out, name = tmp_path / "out", "Song - Band.sty"
    assert save(b, out, "style", choice={"shift": 0}) == {"midi": "", "style": name, "lyrics": "", "app": ""}
    first = (out / name).read_bytes()
    assert first == F.style(raw, {"keyboard": "PSR-SX720"})
    assert save(b, out, "style", choice={"shift": 2})["style"] == name                  # the same file again, not a second one
    assert (out / name).read_bytes() != first
    assert {"kind": "style", "name": name, "folder": str(out), "sent": False} in b.snapshot([])["final"]["files"]
    assert save(b, out, "app", choice={})["app"] == "Song - Band (Yamaha).mid"           # the second way: the file for Yamaha's app
    assert (out / "Song - Band (Yamaha).mid").read_bytes() == Y.midi(raw, {"keyboard": "PSR-SX720"})
    assert not any(f["name"] for f in b.snapshot([])["final"]["files"] if f["kind"] == "style")       # the choice changed after the style was saved


def test_a_style_that_is_late_does_not_count_for_another_song(tmp_path, monkeypatch):
    """The user opens another song from the history while a style is saved."""
    raw, _, _ = raw_of()
    b = backend(tmp_path, monkeypatch, raw)
    b.save_prefs({"keyboard": "PSR-SX720"})
    style = F.style

    def slow(*a):
        b.run = type(b.run)(tmp_path, raw)                                   # the other song
        return style(*a)
    monkeypatch.setattr(F, "style", slow)
    assert b.save({"kinds": ["style"], "folder": str(tmp_path / "out")})["files"] == []
    assert (tmp_path / "out" / "Song - Band.sty").exists() and b.saved == {}


def test_bad_requests_for_the_yamaha_file(tmp_path, monkeypatch):
    from songtomidi.gui.server import ApiError

    raw, _, _ = raw_of()
    b = backend(tmp_path, monkeypatch, raw)
    for choice in ({"sections": [{"name": "Main A", "bar": 99999}]}, {"sections": "x"}, {"sections": [1]}, {"shift": "a"},
                   {"parts": 3}, {"chosen": [2]}):
        r = b.save({"kinds": ["style"], "folder": str(tmp_path / "out"), "choice": choice})
        assert "no buttons" in r["problem"] and not any(f["name"] for f in r["files"]) and not list((tmp_path / "out").iterdir())
    b.style = None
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
    """A 2/4 bar in a 4/4 song: each bar of the song starts on a bar line of the style, and the short bar plays its 2 beats again."""
    raw, *_ = raw_of(short_bar=6)
    short = next(i for i, (a, b) in enumerate(pairwise(raw["lines"])) if b - a == 2)
    choice = {"sections": [{"name": "Intro 1", "bar": short - 1, "bars": 4}]}
    c = Y.check(raw, choice)
    (section,), _, _ = Y._arrange(raw, c)
    assert section["beats"] == 16 and abs(section["seconds"] - 16 * Y._beat_s(raw)) < 1e-9
    drums = section["notes"]["Rhy2"]
    kicks = sorted({round(x, 2) for x, _, p, _ in drums if p == 36})
    assert {0.0, 4.0, 8.0, 12.0} <= set(kicks)
    beats = lambda a: sorted((round(x - a, 2), p) for x, _, p, _ in drums if a - 1e-6 <= x < a + 2 - 1e-6)
    assert beats(4) == beats(6) != []
    assert all(b <= 16 + 1e-6 for _, b, _, _ in section["notes"]["Bass"])
    marks = read(Y.midi(raw, choice))[1]
    assert marks == [("Intro 1", 0), ("End of Section", 16 * Y.PPQ)]
    page = sf.read(io.BytesIO(Y.piece(raw, choice, "Intro 1", "Rhy2")))[0]
    assert abs(len(page) / 32000 - section["seconds"] - Y.RING_S) < 0.01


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


def test_a_note_a_moment_before_a_bar_line_is_on_it():
    """Desperado, 2026-12-27: the drummer is 88 ms early on beat 1, so a Main started without its bass drum and played it at its end."""
    u, key, lines = np.array([1.0, 3.9, 3.9, 7.9, 8.0, 11.7]), np.array([38, 36, 51, 36, 36, 36]), [0, 4, 8, 12]
    assert B.on_the_line(u, key, lines, 0.9).tolist() == [1.0, 4.0, 4.0, 7.9, 8.0, 11.7]         # two strokes of one key, and a real pickup, stay
    assert B.on_the_line(u, key, lines, 1.2).tolist() == u.tolist()                               # 120 ms are no mistake of a player
    assert B.on_the_line(np.array([7.98, 12.5]), np.array([36, 36]), lines, 0.5).tolist() == [8.0, 12.5]        # after the last line


def test_a_drum_fill_inside_a_main_does_not_come_back_in_each_round():
    beat = [[k / 2, k / 2 + 0.1, 42, 80] for k in range(8)] + [[k, k + 0.1, 38 if k % 2 else 36, 100] for k in range(4)]
    bar = lambda b, more=(): np.array([[x + 4 * b, y + 4 * b, *z] for x, y, *z in [*beat, *more]], float)
    roll = [[2 + k / 4, 2.1 + k / 4, 45, 100] for k in range(8)]
    drums = np.concatenate([bar(0), bar(1), bar(2), bar(3, roll)])
    assert Y._rolls({"Rhy2": drums}, 4, 4) == {3} and Y._rolls({"Rhy2": drums[:12]}, 1, 4) == set() and Y._rolls({}, 2, 4) == set()
    out = Y._even({"Rhy2": drums}, 4, 4, [(0, False)] * 16, {3})["Rhy2"]
    assert 45 not in out[:, 2] and len(out) == 4 * len(beat)
    crash = np.concatenate([bar(0), bar(1, [[0, 0.1, 49, 110]])])                                 # a crash on a later line of the Main
    assert 49 not in Y._no_crash(crash, 4)[:, 2]


def test_a_slider_at_its_end_still_makes_the_part_louder():
    raw, _, _ = raw_of()
    bass = next(t for t in raw["tracks"] if t["part"] == "Bass")
    at = lambda db: Y._levelled(raw, Y.check(raw, {"levels": {str(bass["id"]): db}}))
    auto = at(0.0)[2]["Bass"]
    end = 40 * np.log10(127 / auto)
    middle = lambda x: float(np.median(np.concatenate([s["notes"]["Bass"][:, 3] for s in x[0] if "Bass" in s["notes"]])))
    assert at(end)[3]["Bass"] == at(end + 3)[3]["Bass"] == 127 and middle(at(end + 3)) == pytest.approx(middle(at(end)) * 10 ** (3 / 40), rel=0.02)
    assert Y.levels(raw, {"levels": {str(bass["id"]): end + 3}}) == Y.levels(raw, {})               # the page adds what the user moved


def test_no_note_starts_at_the_end_of_a_section(monkeypatch):
    """Bobby Goldsboro, Honey: a note at beat 15.9999 started on the tick of the next button and never stopped."""
    monkeypatch.setattr(Y, "placed", lambda u, *_: u)                            # a track with no rhythm: its notes stay where they are
    raw, _, _ = raw_of()
    first = next(s for s in raw["sections"] if s["name"] == "Main A")
    line = Y.lines_of(raw, 0)[first["bar"] + first["bars"]]
    at = lambda b: float(np.interp(b, np.arange(len(raw["beats"])), raw["beats"]))
    more = [[at(line - 1e-4), at(line), 30, 90], [at(line), at(line + 1), 30, 90]]
    raw = dict(raw, tracks=[dict(x, notes=[*x["notes"], *more]) if x["part"] == "Bass" else x for x in raw["tracks"]])
    main = Keyboard(F.style(raw, {})).sections["Main A"]                       # it checks that no note goes on into the next section
    assert any(a == main["end"] - 2 for _, a, *_ in main["notes"])


def test_the_style_bends_the_strings_as_the_song_does():
    raw, _, _ = raw_of()
    bass, beats = next(t for t in raw["tracks"] if t["stem"] == "bass"), np.array(raw["beats"])
    main = next(s for s in raw["sections"] if s["name"] == "Main A")
    a, b = beats[raw["lines"][main["bar"]] + 1: raw["lines"][main["bar"]] + 3]                  # beat 2 of the Main
    bass["bends"] = [[a + (b - a) / 2, 4096], [b - 0.05, 0]]
    section = next(s for s in Y._arrange(raw, Y.check(raw, {}))[0] if s["name"] == "Main A")
    assert list(section["bends"]) == ["Bass"] and section["bends"]["Bass"][0] == (1.0, 0)
    (half, up), *_, (end, back) = section["bends"]["Bass"][1:]
    assert half == pytest.approx(1.5, abs=0.02) and 1.8 < end < 2.0 and (up, back) == (4096, 0)
    # the file: both versions of the part, and each section starts with a string that is not bent
    keyboard = Keyboard(F.style(raw, {}))
    start, ppq = keyboard.sections["Main A"]["start"], keyboard.song.ticks_per_beat
    moves = [(m.channel, round((t - start) / ppq, 1), m.pitch) for t, m in keyboard.events if m.type == "pitchwheel" and start <= t < start + 4 * ppq]
    channels = {c for c, _, _ in moves}
    assert len(channels) == 2 and all([(x, p) for c, x, p in moves if c == ch][:3] == [(0.0, 0), (1.0, 0), (1.5, 4096)] for ch in channels)
    assert all([p for c, _, p in moves if c == ch][-1] == 0 and keyboard.setup[ch][6] == 2 for ch in channels)
    assert {t for t, m in keyboard.events if m.type == "pitchwheel" and m.pitch == 0} >= {
        s["start"] for name, s in keyboard.sections.items() if any(c in channels for c, *_ in s["notes"])}
    # the page plays it: one semitone higher after the middle of beat 2
    bent = sf.read(io.BytesIO(Y.piece(raw, {}, "Main A", "Bass")))[0]
    del bass["bends"]
    plain, rate = sf.read(io.BytesIO(Y.piece(dict(raw), {}, "Main A", "Bass")))
    beat = int(Y._beat_s(raw) * rate)
    here = slice(int(1.55 * beat), int(1.8 * beat))
    pitch = lambda x: np.argmax(np.abs(np.fft.rfft(x[here] * np.hanning(here.stop - here.start), 1 << 18)))
    assert 12 * np.log2(pitch(bent) / pitch(plain)) == pytest.approx(1.0, abs=0.1)
    assert np.allclose(bent[: int(0.9 * beat)], plain[: int(0.9 * beat)], atol=1e-3)


def test_an_ending_gets_slower_where_the_song_does():
    raw, _, _ = raw_of()
    last = len(raw["lines"]) - 1
    raw = {**raw, "final": [last - 1, last], "sections": [{"name": "Ending 1", "bar": last - 3, "bars": 3},
                                                            {"name": "Ending 2", "bar": last - 2, "bars": 2}]}
    first = raw["sections"]
    assert Y.levels(raw, {})["slows"] == {}                                                      # a steady song
    old, home = np.array(raw["beats"]), raw["lines"][raw["final"][0]]
    each = np.diff(old)
    each[home - 3: home] *= [1.1, 1.3, 1.6]
    new = np.concatenate([[old[0]], old[0] + np.cumsum(each)])
    for t in raw["tracks"]:
        t["notes"] = [[float(np.interp(x, old, new)), float(np.interp(y, old, new)), p, v] for x, y, p, v in t["notes"]]
    raw["beats"] = new.tolist()
    slows, bar_s, length = Y.levels(raw, {})["slows"], 4 * Y._beat_s(raw), {s["name"]: s["bars"] for s in first}
    assert set(slows) == set(length)
    for name, times in slows.items():
        ring = raw["final"][1] - raw["final"][0]
        assert len(times) == length[name] + 1 and times[-1] == pytest.approx(length[name] * bar_s + bar_s / 4 * 1.0, abs=0.02)
        assert times[-1] - times[-1 - ring] == pytest.approx(ring * bar_s, abs=0.01)                                # the last chord rings as before
    keyboard = Keyboard(F.style(raw, {}))
    tempos = [(t, 60e6 / m.tempo) for t, m in keyboard.events if m.type == "set_tempo"]
    start = min(s["start"] for name, s in keyboard.sections.items() if name.startswith("Ending"))
    assert [t for t, _ in tempos if t < start] == [0] and len(tempos) == 1 + 4 * len(slows)
    for name in ("Ending A", "Ending B"):
        here = [v / raw["tempo"] for t, v in tempos if keyboard.sections[name]["start"] <= t < keyboard.sections[name]["end"]]
        assert here == pytest.approx([1 / 1.1, 1 / 1.3, 1 / 1.6, 1], abs=0.01)
    x, rate = sf.read(io.BytesIO(Y.piece(raw, {}, "Ending 1", "Bass")))
    assert len(x) / rate == pytest.approx(slows["Ending 1"][-1] + Y.RING_S, abs=0.02)


def test_a_song_whose_groove_has_no_hit_that_can_be_soft():
    """Found with 1,359 songs: the usual bar has its bass drum and its snare between the places of the soft groove, and no cymbal. A Main without
    drums had a list that is no table, and the program stopped."""
    raw, _, _ = raw_of()
    beats, lines = np.asarray(raw["beats"]), raw["lines"]
    place = lambda beat: float(np.interp(beat, np.arange(len(beats)), beats))
    odd = [[place(b + at), place(b + at) + 0.05, key, 90] for b in lines[len(lines) // 2: -1]
           for at, key in ((0.25, 36), (1.25, 38), (2.25, 36), (3.25, 38))]
    song = {**raw, "tracks": [{**t, "notes": odd} if t["drums"] else t for t in raw["tracks"]]}
    found = Y._buttons(song)
    assert all(x.ndim == 2 for s in Y._arrange(found, Y.check(found, {}))[0] for x in s["notes"].values()) and F.style(found, {})
