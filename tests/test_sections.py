"""The parts of a song from what the network hears (sections.py, allin1), and the sections of the style."""
import numpy as np
import pytest

from songtomidi import allin1_names as names
from songtomidi import beats as B
from songtomidi import sections as S
from songtomidi.score import PartIn

# (role that the network hears, label, bars, who plays, singer, a drum fill in the last bar)
SONG = [("intro", "intro", 4, "a", False, False), ("verse", "verse", 8, "a", True, False), ("verse", "verse", 4, "b", True, True),
        ("chorus", "chorus", 8, "c", True, False), ("verse", "verse", 8, "a", True, False), ("verse", "verse", 4, "b", True, True),
        ("chorus", "chorus", 8, "c", True, True), ("solo", "solo", 8, "d", False, True), ("chorus", "chorus", 8, "c", True, False),
        ("ending", "outro", 4, "a", False, False)]
BANDS = {"a": 10, "b": 30, "c": 50, "d": 70}


def heard_song(plan=SONG, bpm=120.0, start=0.5, unsure=(), seed=0):
    """-> (grid, notes, what the network hears)."""
    rng = np.random.default_rng(seed)
    beat, count = 60 / bpm, sum(p[2] for p in plan)
    times = start + beat * np.arange(4 * count + 1)
    grid = B.Grid(times, np.arange(len(times)) % 4, 4)
    n = int((times[-1] + 1) * 100)
    new, label = np.full(n, 0.001), np.full((n, len(names.LABELS)), 0.01)
    tracks, voice = rng.random((3, n, 81)).astype(np.float32) * 0.1, np.zeros(n // 10 + 1)
    drums, bar = [], 0
    for i, (_, name, bars, who, sings, fill) in enumerate(plan):
        a, e = (int(round((start + 4 * beat * b) * 100)) for b in (bar, bar + bars))
        new[a - 1: a + 2] = 0.03 if i in unsure else 0.4
        label[a:e, names.LABELS.index(name)] = 0.9
        tracks[:, a:e, BANDS[who]: BANDS[who] + 10] += 2.0
        if sings:
            voice[a // 10: e // 10] = 0.2
        for b in range(bar, bar + bars):
            t = start + 4 * beat * b
            drums += [[t, t + 0.1, 36, 100], [t + beat, t + beat + 0.1, 38, 100], [t + 2 * beat, t + 2 * beat + 0.1, 36, 100],
                      [t + 3 * beat, t + 3 * beat + 0.1, 38, 100]]
            if fill and b == bar + bars - 1:
                drums += [[t + (2 + k / 4) * beat, t + (2 + k / 4) * beat + 0.1, 45, 100] for k in range(8)]
        bar += bars
    heard = {"new": new, "label": label / label.sum(1, keepdims=True), "tracks": tracks, "voice": voice}
    return grid, [PartIn("Drums", "drums", True, np.array(drums, float))], heard


def bars_of(plan):
    ends = np.cumsum([p[2] for p in plan])
    return [(int(e - p[2]), int(e), p[0]) for p, e in zip(plan, ends)]


def by_name(found):
    return {s["name"]: (s["bar"], s["bars"]) for s in found["sections"]}


def test_the_parts_start_on_the_right_bars():
    for unsure in ((), (3, 5)):                              # also when the network is not sure of two of them
        grid, parts, heard = heard_song(unsure=unsure)
        found = S.choose(None, grid, parts, heard=heard)
        # the bars before the singer are the intro; two verses in a row stay two parts, because a new part starts there
        assert [(a, b, r) for a, b, _, r, *_ in found["phrases"]] == [(a, b, r) for a, b, r in bars_of(SONG)]


def test_the_mains_are_the_verse_the_lift_the_chorus_and_the_solo():
    grid, parts, heard = heard_song()
    found = S.choose(None, grid, parts, heard=heard)
    at = by_name(found)
    assert found["roles"] == {"Main A": "verse", "Main B": "lift", "Main C": "chorus", "Main D": "solo"}
    assert at["Intro 1"] == (0, 4) and at["Ending 1"] == (60, 4)
    assert at["Main A"][0] in (4, 8, 24, 28) and at["Main B"][0] in (12, 32) and at["Main C"][0] in (16, 20, 36, 40, 52, 56)
    assert at["Main D"][0] in (44, 48)
    for name, (_, bars) in at.items():
        assert bars == 1 if name.startswith("Fill") or name == "Break" else bars in (4, 8)
    # each letter of the map is the Main that plays this part
    assert [p[2] for p in found["phrases"]] == ["intro", "A", "B", "C", "A", "B", "C", "D", "C", "ending"]


def test_a_fill_leads_to_its_main():
    grid, parts, heard = heard_song()
    at = by_name(S.choose(None, grid, parts, heard=heard))
    assert at["Fill C"][0] in (15, 35, 51) and at["Fill D"][0] == 43                 # the bars with the toms before the chorus and the solo


def test_a_main_has_no_fill_ending_or_break_inside():
    """A Main repeats: a fill inside it would come back each time."""
    plan = [("intro", "intro", 4, "a", False, False), ("verse", "verse", 8, "a", True, True), ("chorus", "chorus", 8, "c", True, True),
            ("verse", "verse", 8, "a", True, True),
            ("chorus", "chorus", 8, "c", True, True), ("solo", "solo", 8, "d", False, True), ("chorus", "chorus", 8, "c", True, False)]
    for seed in range(4):
        grid, parts, heard = heard_song(plan, seed=seed)
        found = S.choose(None, grid, parts, heard=heard)
        at = by_name(found)
        toms = {11, 19, 27, 35, 43}
        others = toms | {b for n, (x, k) in at.items() if not n.startswith("Main") for b in range(x, x + k)}
        for name in ("Main A", "Main B", "Main C"):
            assert not others & set(range(at[name][0], sum(at[name]))), (name, at)
        assert {at["Fill A"][0], at["Fill B"][0], at["Fill C"][0]} <= toms | {3}


def test_each_part_of_the_song_has_its_best_bars():
    """The user can put each part on another button."""
    grid, parts, heard = heard_song()
    for x, y, _, _, at, bars, fill in S.choose(None, grid, parts, heard=heard)["phrases"]:
        assert x <= at and at + bars <= y and bars in (4, 8) and 0 <= fill < y
    chorus = S.choose(None, grid, parts, heard=heard)["phrases"][3]
    assert chorus[:2] == [16, 24] and chorus[6] == 15                                 # the bar with the toms before it


def test_an_instrumental_part_is_no_chorus_and_the_intro_ends_where_the_singer_starts():
    plan = [("intro", "verse", 4, "a", False, False), ("solo", "chorus", 8, "c", False, False), ("verse", "verse", 8, "a", True, False),
            ("chorus", "chorus", 8, "c", True, False),
            ("solo", "chorus", 8, "d", False, False), ("verse", "verse", 8, "a", True, False), ("chorus", "chorus", 8, "c", True, False),
            ("ending", "chorus", 4, "a", False, False)]
    grid, parts, heard = heard_song(plan)
    found = S.choose(None, grid, parts, heard=heard)
    assert by_name(found)["Intro 1"] == (4, 8)                                        # the last 8 of the 12 bars before the singer
    assert [p[3] for p in found["phrases"]] == ["intro", "intro", "verse", "chorus", "solo", "verse", "chorus", "ending"]
    assert by_name(found)["Ending 1"] == (52, 4)
    assert "solo" in found["roles"].values()


def test_a_long_intro_and_a_last_chord():
    plan = [("intro", "intro", 24, "a", False, False), ("verse", "verse", 8, "a", True, False), ("chorus", "chorus", 8, "c", True, False),
            ("ending", "outro", 1, "a", False, False)]
    grid, parts, heard = heard_song(plan)
    at = by_name(S.choose(None, grid, parts, heard=heard))
    # the 8 bars before the singer; the last chord with the bars before it
    assert at["Intro 1"] == (16, 8) and at["Ending 1"] == (37, 4)


@pytest.mark.parametrize("plan", [SONG[1:2], SONG[1:4], SONG[:1], [SONG[7]] * 3])
def test_songs_with_few_parts(plan):
    grid, parts, heard = heard_song(plan)
    found = S.choose(None, grid, parts, heard=heard)
    count = sum(p[2] for p in plan)
    assert "Main A" in by_name(found) and "Ending 1" in by_name(found)
    assert all(a >= 0 and n >= 1 and a + n <= count for a, n in by_name(found).values())
    assert found["phrases"][0][0] == 0 and found["phrases"][-1][1] == count


def test_the_singer():
    grid, _, heard = heard_song()
    sings = S._voice(heard["voice"], grid)
    assert not sings[:4].any() and sings[4:44].all() and not sings[44:52].any() and not sings[60:].any()
    assert not S._voice(np.full(400, 0.001), grid).any()                              # only noise


# ---- the network ---------------------------------------------------------------------------------------------------------------

def test_the_network(tmp_path):
    torch = pytest.importorskip("torch")
    sf = pytest.importorskip("soundfile")
    from songtomidi import allin1 as A

    assert A.LABELS == names.LABELS and A._filters().shape == (1024, 81) and np.allclose(A._filters().sum(0), 1)
    # the 5 places of the first, a middle and the last moment, and how far away they are
    at, far = A._near(12, 2)
    assert at[0].tolist() == [0, 2, 4, 6, 8] and at[6].tolist() == [2, 4, 6, 8, 10] and at[11].tolist() == [3, 5, 7, 9, 11]
    assert far[0].tolist() == [4, 5, 6, 7, 8] and far[6].tolist() == [2, 3, 4, 5, 6] and far[11].tolist() == [0, 1, 2, 3, 4]
    rate, rng = 44100, np.random.default_rng(0)
    t = np.arange(rate * 6) / rate
    files = {}
    for i, k in enumerate(("bass", "drums", "vocals", "guitar", "other")):
        files[k] = str(tmp_path / f"{k}.wav")
        sf.write(files[k], 0.1 * np.sin(2 * np.pi * 110 * (i + 1) * t) * (1 + 0.1 * rng.random(len(t))), rate)
    calls = []
    heard = S.hear(files, "cpu", lambda i, n: calls.append((i, n)))
    assert heard["tracks"].shape == (3, 600, 81) and heard["new"].shape == (600,) and heard["label"].shape == (600, 10)
    assert np.allclose(heard["label"].sum(1), 1, atol=1e-4) and 0 <= heard["new"].min() <= heard["new"].max() <= 1
    assert len(calls) == A.MODELS and len(heard["voice"]) == 60
    # guitar and other are one track for the network
    both = A.spectrogram(sf.read(files["guitar"])[0] + sf.read(files["other"])[0], rate)
    assert np.allclose(heard["tracks"][2], both, atol=1e-3)
    again = S.hear(files, "cpu", lambda i, n: None)
    assert np.array_equal(again["new"], heard["new"]) and torch.is_tensor(torch.zeros(1))
    assert S.hear({"song": files["bass"]}, "cpu", None) is None                                     # the song was not separated


def test_an_ending_in_the_middle_is_no_ending():
    """The network can hear "ending, intro" at the end of a song: only the start has an intro, and only the end has an ending."""
    names = lambda cut: [r for _, _, r in S._edges([(8 * i, 8 * i + 8, r) for i, r in enumerate(cut)], None)]
    assert names(["intro", "verse", "ending", "intro"]) == ["intro", "verse", "solo", "solo"]
    got = names(["intro", "intro", "chorus", "intro", "verse", "ending", "ending"])
    assert got == ["intro", "intro", "chorus", "solo", "verse", "ending", "ending"]
    assert names(["verse"]) == ["verse"] and names(["intro", "ending"]) == ["intro", "ending"] and names([]) == []


# ---- the choice of the bars ------------------------------------------------------------------------------------------------------

def test_a_song_that_starts_with_the_singer_gets_an_intro_from_its_instrumental_bars():
    plan = [p for p in SONG if p[0] != "intro"]
    grid, parts, heard = heard_song(plan)
    at = by_name(S.choose(None, grid, parts, heard=heard))
    assert at["Intro 1"] == (40, 8)                                                   # the solo: it leads to the last chorus
    grid, parts, heard = heard_song([p for p in plan if p[0] != "solo"])
    assert "Intro 1" not in by_name(S.choose(None, grid, parts, heard=heard))         # there are no such bars


def test_the_last_chord_rings_until_its_end():
    grid, parts, heard = heard_song([*SONG[:-1], ("ending", "outro", 4, "a", False, False), ("ending", "outro", 3, "a", False, False)])
    at = lambda bar: float(grid.times[grid.bars[bar]])
    drums = parts[0].notes[parts[0].notes[:, 0] < at(64)]
    chord = np.array([[at(63), at(63) + length, p, 90] for p in (48, 52, 55) for length in (3.4,)])      # 1.7 bars
    song = [PartIn("Drums", "drums", True, drums), PartIn("Piano", "piano", False, chord, 0)]
    assert by_name(S.choose(None, grid, song, heard=heard))["Ending 1"] == (60, 5)
    song[1] = PartIn("Piano", "piano", False, np.minimum(chord, [1e9, at(64) + 0.2, 1e9, 1e9]), 0)
    assert by_name(S.choose(None, grid, song, heard=heard))["Ending 1"] == (60, 4)    # less than half a beat in the next bar
    assert S._music(song, grid, 67) == (0, 64, 0) and S._ending([(0, 50, "verse"), (50, 63, "ending")], 0, 63, np.ones(63), False) == (58, 63)


def test_a_break_is_a_bar_without_drums_and_the_drums_come_back():
    grid, parts, heard = heard_song()
    bar = lambda b: float(grid.times[grid.bars[b]])
    x = parts[0].notes
    parts[0].notes = x[~((x[:, 0] >= bar(20) - 0.01) & (x[:, 0] < bar(21) - 0.01))]
    assert by_name(S.choose(None, grid, parts, heard=heard))["Break"] == (20, 1)
    parts[0].notes = x[~((x[:, 0] >= bar(20) - 0.01) & (x[:, 0] < bar(23) - 0.01))]   # a quiet part is no break
    assert "Break" not in by_name(S.choose(None, grid, parts, heard=heard))


def test_the_bars_with_notes_that_come_again_are_chosen():
    """The verse is there two times; a wrong note is in one of them only."""
    grid, parts, heard = heard_song()
    rows = []
    for b in range(64):
        t = float(grid.times[grid.bars[b]])
        rows += [[t + k * 0.5, t + k * 0.5 + 0.4, 36 + (b % 4) * 2 + k, 90] for k in range(4)]
    bass = np.array(rows)
    wrong = bass.copy()
    first = float(grid.times[grid.bars[4]])
    bad = (bass[:, 0] >= first - 0.01) & (bass[:, 0] < first + 15.9)
    wrong[bad, 2] += np.random.default_rng(1).integers(3, 9, bad.sum())
    agree = S.agreement([PartIn("Bass", "bass", False, wrong, 33)], grid)
    assert agree[24:32].min() > 0.95 and agree[4:12].max() < 0.7
    assert by_name(S.choose(None, grid, [*parts, PartIn("Bass", "bass", False, wrong, 33)], heard=heard))["Main A"][0] == 24
    assert not S.agreement([parts[0]], grid).any()
