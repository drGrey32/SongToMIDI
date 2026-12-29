"""What each button of the keyboard plays (variations.py): the Mains, the fills, the break, the intro and the ending."""
from itertools import pairwise

import numpy as np
import pytest

from songtomidi import variations as V

# (role, bars, who plays: d drums, b bass, g guitar, s strings; louder dB; a drum fill in the last bar)
SONG = [("intro", 4, "g", 0, False), ("verse", 8, "g", 0, False), ("verse", 8, "dbg", 0, True), ("chorus", 8, "dbgs", 4, True),
        ("verse", 8, "dbg", 0, True),
        ("chorus", 8, "dbgs", 4, True), ("solo", 8, "db", 0, True), ("chorus", 8, "dbgs", 4, False), ("ending", 4, "dbg", 0, False)]
STEMS = {"d": ("drums", 0), "b": ("bass", 33), "g": ("guitar", 25), "s": ("other", 48)}
CHORDS = [(0, (0, 4, 7)), (9, (9, 0, 4)), (5, (5, 9, 0)), (7, (7, 11, 2))]           # C, Am, F, G: G leads to C


def song(plan=SONG, meter=4, bpm=120.0) -> dict:
    """The song as yamaha.prepare gives it."""
    beat, count = 60 / bpm, sum(p[1] for p in plan)
    rows, loud, bar = {k: [] for k in STEMS}, {STEMS[k][0]: [] for k in STEMS}, 0
    for _, bars, who, louder, fill in plan:
        for b in range(bar, bar + bars):
            t, (root, tones) = b * meter * beat, CHORDS[b % 4]
            for k in STEMS:
                loud[STEMS[k][0]].append(-20.0 + louder if k in who else -90.0)
            if "d" in who:
                busy = fill and b == bar + bars - 1
                for k in range(meter):
                    rows["d"].append([t + k * beat, t + k * beat + 0.1, 38 if k % 2 else 36, 100])
                    rows["d"] += [[t + (k + h / 2) * beat, t + (k + h / 2) * beat + 0.1, 42, 80] for h in range(2)]
                if busy:
                    rows["d"] += [[t + (meter - 2 + k / 4) * beat, t + (meter - 2 + k / 4) * beat + 0.1, 45, 100] for k in range(8)]
            if "b" in who:
                rows["b"] += [[t + k * beat, t + (k + 0.9) * beat, 36 + root, 90] for k in range(meter)]
            if "g" in who:
                rows["g"] += [[t + k * beat, t + (k + 0.9) * beat, 48 + x, 80] for k in range(meter) for x in tones]
            if "s" in who:
                rows["s"] += [[t, t + meter * beat - 0.02, 60 + x, 70] for x in tones]
        bar += bars
    ends = np.cumsum([p[1] for p in plan])
    return {"meter": meter, "compound": False, "tempo": bpm, "beats": (np.arange(meter * count + 1) * beat).tolist(),
            "lines": list(range(0, meter * count + 1, meter)), "phrases": [[int(e - p[1]), int(e), "", p[0]] for p, e in zip(plan, ends)],
            "chords": [[CHORDS[i // meter % 4][0], int(i // meter % 4 == 1), -1] for i in range(meter * count)],
            "lift": [], "loud": {k: v for k, v in loud.items() if max(v) > -90}, "key": {"fifths": 0, "mode": "major", "name": "C major"},
            "tracks": [{"id": i, "name": k, "stem": STEMS[k][0], "drums": k == "d", "program": STEMS[k][1], "notes": rows[k]}
                       for i, k in enumerate(STEMS) if rows[k]]}


def by_name(found):
    return {s["name"]: (s["bar"], s["bars"]) for s in found["sections"]}


def test_a_verse_without_drums_and_a_verse_with_drums_are_two_buttons():
    """The Boxer (owner, 2026-12-26)."""
    found = V.choose(song())
    at = by_name(found)
    assert at["Main A"][0] in (4, 8) and at["Main B"][0] in (12, 28) and at["Main C"][0] == 44 and at["Main D"][0] in (20, 36, 52, 56)
    assert found["roles"] == {"Main A": "verse", "Main B": "verse", "Main C": "solo", "Main D": "chorus"}              # D: the full band
    assert found["looks"] == {"Main A": "without drums", "Main B": "with drums"}
    assert [p[2] for p in found["phrases"]] == ["intro", "A", "B", "D", "B", "D", "C", "D", "ending"]


def test_a_part_where_the_drums_start_becomes_two_parts():
    plan = [SONG[0], ("verse", 8, "g", 0, False), *SONG[2:]]
    raw = song(plan)
    raw["phrases"][1:3] = [[4, 20, "", "verse"]]                                      # the network hears one verse of 16 bars
    found = V.choose(raw)
    assert [p[:4] for p in found["phrases"][1:3]] == [[4, 12, "A", "verse"], [12, 20, "B", "verse"]]


def test_a_main_is_short_and_the_band_does_not_change_in_it():
    """A chorus of 40 bars gives 2 or 4 bars; no Main has a fill, the break or a bar of another part inside."""
    found = V.choose(song([*SONG[:7], ("chorus", 40, "dbgs", 4, True), SONG[8]]))
    at, parts = by_name(found), [(p[0], p[1]) for p in found["phrases"]]
    busy = {19, 27, 35, 43, 51, 91}
    for name in V.MAINS:
        a, n = at[name]
        assert n in (2, 4) and any(x <= a and a + n <= y for x, y in parts) and not busy & set(range(a, a + n)), (name, at)


def test_a_main_does_not_get_busier_in_each_round():
    """Owner, 2026-12-27: "when it loops, it starts quiet and gets busy again and again". The strings start in bar 3 of each phrase of the chorus,
    and the drums of the second verse start in the middle: no Main has these bars."""
    raw = song()
    for t in raw["tracks"]:
        if t["name"] == "s":
            t["notes"] = [n for n in t["notes"] if int(n[0] / 2) % 4 >= 2 or not 20 <= n[0] / 2 < 24]
        if t["drums"]:
            t["notes"] = [n for n in t["notes"] if not 12 <= n[0] / 2 < 14]
    band, at = V.Band(raw), by_name(V.choose(raw))
    for name in V.MAINS:
        a, n = at[name]
        plays = band.plays[:, a: a + n]
        assert np.ptp(plays, axis=1).max() < 0.2 and np.ptp(band.count[a: a + n]) <= 0.25 * band.count[a: a + n].max(), (name, a, n)


def test_a_fill_leads_to_its_main():
    at = by_name(V.choose(song()))
    assert at["Fill D"][0] in (19, 35, 51) and at["Fill C"][0] == 43 and at["Fill B"][0] in (19, 27, 35, 11)
    assert all(n == 1 for name, (_, n) in at.items() if name.startswith("Fill"))


def with_last_chord(bars=2):
    """The song with C on beat 1 after its last bar, and this chord rings."""
    raw, end = song(), 128.0
    for t in raw["tracks"]:
        keys = (36,) if t["name"] in "db" else (48, 52, 55)
        t["notes"] = t["notes"] + [[end, end + (0.1 if t["drums"] else 2 * bars), p, 90] for p in keys]
    raw["beats"] += [end + (k + 1) * 0.5 for k in range(4 * bars)]
    raw["lines"] += [raw["lines"][-1] + 4 * (k + 1) for k in range(bars)]
    raw["chords"] += [[0, 0, -1]] * 4 * bars
    raw["phrases"][-1][1] += bars
    raw["loud"] = {k: v + [-24.0] * bars for k, v in raw["loud"].items()}
    return raw


def test_an_ending_has_the_last_chord_of_the_song():
    """The last bars of the song, each from the start of a phrase, and the chord that rings after them."""
    found = V.choose(with_last_chord())
    at = by_name(found)
    assert found["final"] == [64, 66]
    assert at["Ending 1"] == (62, 4) and at["Ending 2"] == (63, 3) and at["Ending 3"] == (60, 6)
    assert V.choose(song())["final"] is None                                          # all play to the last beat, and no chord rings
    quiet = with_last_chord()
    quiet["loud"] = {k: v[:50] + [x - 3 * k for k, x in enumerate(v[50:])] for k, v in quiet["loud"].items()}
    assert V.choose(quiet)["final"] is None                                           # a fade-out


def test_the_ending_goes_to_the_chord_of_the_key():
    """A song without a last chord: bars that lead to C, here with G before it; then 1 bar for the chord, or 2 bars in a fast song. The player waits
    for the end, so 4 bars lead to it only in a fast song (in the middle, Ending I of Yamaha keyboards takes 3.4 s; owner, 2026-12-28)."""
    raw = song()
    for bpm, lead, ring in ((160.0, 4, 2), (120.0, 2, 2), (80.0, 2, 1), (50.0, 2, 1)):
        a, n = by_name(V.choose({**raw, "tempo": bpm}))["Ending 1"]
        home = a + n - ring
        assert V.ring_bars(240 / bpm) == ring and n == lead + ring and home % 4 == 0 and home >= 52 and a + n <= 64


def test_a_song_that_fades_out_has_its_ending_before_the_silence():
    raw = song()
    for v in raw["loud"].values():
        v[56:] = [x - 5 * k for k, x in enumerate(v[56:])]
    a, n = by_name(V.choose(raw))["Ending 1"]
    assert a + n - V.ring_bars(2.0) <= 60


@pytest.mark.parametrize("plan", [SONG[1:2], SONG[1:4], SONG[:1], [SONG[6]] * 3, [("verse", 1, "g", 0, False)], [("verse", 3, "dbg", 0, False)]])
def test_songs_with_few_parts(plan):
    found, count = V.choose(song(plan)), sum(p[1] for p in plan)
    assert "Main A" in by_name(found) and "Ending 1" in by_name(found)
    assert all(a >= 0 and n >= 1 and a + n <= count for a, n in by_name(found).values())
    assert found["phrases"][0][0] == 0 and found["phrases"][-1][1] == count
    assert all(p[4] >= 0 and p[4] + p[5] <= count and 0 <= p[6] < count for p in found["phrases"])


def test_a_song_that_was_not_separated():
    """No levels of the instruments, and no names of the parts: the notes say what the band does."""
    raw = {**song(), "loud": {}}
    for p in raw["phrases"][1:-1]:
        p[3] = "verse"
    found = V.choose(raw)
    assert found["roles"] == {} and len([s for s in found["sections"] if s["name"] in V.MAINS]) >= 3


def test_an_intro_from_the_song():
    plan = [("intro", 12, "g", 0, False), *SONG[1:]]
    assert by_name(V.choose(song(plan)))["Intro 1"] == (8, 4)                          # the last 4 bars before the verse: 8 s
    late = [("verse", 8, "dbg", 0, True), ("chorus", 8, "dbgs", 4, True), ("solo", 8, "dg", 0, False), ("verse", 8, "dbg", 0, True),
            ("chorus", 8, "dbgs", 4, False)]
    assert sum(by_name(V.choose(song(late)))["Intro 1"]) in (24, 32)                   # the solo that leads to the verse, if it is no Main
    a, n = by_name(V.choose(song([p for p in late if p[0] != "solo"])))["Intro 1"]
    assert (a + n) in (8, 16, 24) and n == 4                             # no bars without a voice: the end of a part that leads to the next one


def test_each_song_fills_all_buttons():
    """In 57 of 62 real styles, no button is empty (owner, 2026-12-26: "I have never seen the app fill in intro II, III, break, ending II, III")."""
    at = by_name(V.choose(song()))
    assert list(at) == list(V.NAMES)
    assert at["Intro 1"] == (0, 4) and at["Intro 2"] == (2, 2) and at["Intro 3"] == (48, 4)      # the intro, its end, and the solo
    (a, n), (last, short), (first, long) = (at[f"Ending {k}"] for k in (1, 2, 3))
    assert last + short == a + n and short == 3 and n == 4 and long == 6
    without = by_name(V.choose(song([(role, n, who.replace("d", ""), louder, False) for role, n, who, louder, _ in SONG])))
    assert set(without) == set(V.NAMES) - ({"Main D", "Fill D"} - set(without))


def test_each_button_goes_on_as_in_the_song():
    """The fill is the bar before its Main, the intro ends where Main A starts, and each Main starts with a phrase."""
    at = by_name(V.choose(song()))
    assert sum(at["Intro 1"]) == sum(at["Intro 2"]) == at["Main A"][0]
    phrases = set(range(4, 60, 4))
    assert all(at[name][0] in phrases for name in V.MAINS)
    assert all(at["Fill " + x][0] + 1 in phrases for x in "ABCD")
    assert at["Fill C"][0] + 1 == at["Main C"][0]


def test_the_song_itself_goes_on_after_a_main_as_it_starts():
    """Owner, 2026-12-29: "the stitching sounds so bad … even on loops". In 6 of 10 Mains, the song went on with other music than the first bar."""
    raw = song()
    band = V.Band(raw)
    joins = V.alike(band, True)
    assert joins[4, 8] == pytest.approx(1) and joins[4, 5] < 0.9            # C again after four bars; not Am
    for bar, bars in (x for n, x in by_name(V.choose(raw)).items() if n in V.MAINS):
        assert joins[bar + bars, bar] > 0.6


def test_short_parts_go_together():
    """A song that is cut into pieces of 1 to 3 bars had one Main only ("Oh Boy", 2026-12-27)."""
    parts = [(0, 1, "verse"), (1, 3, "verse"), (3, 4, "verse"), (4, 8, "verse"), (8, 10, "chorus"), (10, 11, "chorus"), (12, 14, "chorus")]
    assert V.joined(parts) == [(0, 4, "verse"), (4, 8, "verse"), (8, 11, "chorus"), (12, 14, "chorus")]
    raw = song()
    pieces = [[x, min(x + 2, b), "", role] for a, b, _, role in raw["phrases"] for x in range(a, b, 2)]
    mains = [s for s in V.choose({**raw, "phrases": pieces})["sections"] if s["name"].startswith("Main")]
    assert len(mains) == 4


def test_bars_that_the_style_cannot_play_are_not_chosen():
    raw = song()
    first = next(s for s in V.choose(raw)["sections"] if s["name"] == "Main B")
    bars = set(range(first["bar"], first["bar"] + first["bars"]))
    again = V.choose(raw, bars)["sections"]
    assert all(not bars & set(range(s["bar"], s["bar"] + s["bars"])) for s in again if s["name"].startswith("Main"))


def test_a_main_is_never_only_drums():
    """Blinding Lights, 2026-12-27: after the chorus, only the drums play for some bars. They were Main A."""
    drums = ("verse", 8, "d", 0, False)
    found = V.choose(song([*SONG[1:4], drums, ("chorus", 8, "dbgs", 4, True), drums, ("chorus", 8, "dbgs", 4, True)]))
    mains = [range(s["bar"], s["bar"] + s["bars"]) for s in found["sections"] if s["name"].startswith("Main")]
    assert len(mains) >= 3 and not any(24 <= b < 32 or 40 <= b < 48 for m in mains for b in m)


def test_an_intro_starts_with_music():
    """Two empty bars before the guitar are no intro: the player would hear a late start. Two bars with only the drums are one."""
    at = by_name(V.choose(song([("intro", 2, "", 0, False), *SONG])))
    assert at["Intro 1"] == (2, 4)
    at = by_name(V.choose(song([("intro", 2, "d", 0, False), *SONG])))
    assert at["Intro 1"] == (2, 4) and at["Intro 3"] == (0, 6)


def test_a_long_intro_is_on_two_buttons():
    at = by_name(V.choose(song([("intro", 12, "g", 0, False), *SONG[1:]])))
    assert at["Intro 1"] == (8, 4) and at["Intro 2"] == (10, 2) and at["Intro 3"] == (4, 8)


def test_an_intro_and_an_ending_of_a_slow_song_are_not_too_long():
    """At 60 beats a minute, 8 bars are 32 s (owner, 2026-12-28: "what about the parts' length")."""
    plan = [("intro", 16, "g", 0, False), *SONG[1:]]
    slow, fast = song(plan, bpm=60.0), song(plan, bpm=160.0)
    at = by_name(V.choose(slow))
    assert at["Intro 1"] == (14, 2) and all(n * 4 <= 20 for name, (_, n) in at.items() if name.startswith(("Intro", "Ending")))
    at = by_name(V.choose(fast))
    assert at["Intro 1"] == (12, 4) and at["Intro 3"] == (4, 12)
    every = V.real_endings(V.Band(song(bpm=60.0)), 60, 62, V.phrase_starts(song()["phrases"], 64), 4.0, [np.arange(4)])
    assert set(every) == {"Ending 1", "Ending 2", "Ending 3"} and all((a + n, n * 4 <= 20) == (62, True) for a, n in every.values())


def test_no_intro_and_no_ending_with_a_silent_bar():
    """"Bésame Mucho", 2026-12-28: its ending started with two bars in which only the voice sang."""
    raw = song()
    assert by_name(V.choose(raw, {2}))["Intro 1"] == (3, 1) and by_name(V.choose(raw, {3}))["Intro 1"] == (0, 3)
    band, mains = V.Band(raw, {55, 56}), [np.arange(4)]
    opens = V.phrase_starts(raw["phrases"], band.n)
    assert all(a >= 57 and a + n == 62 for a, n in V.real_endings(band, 60, 62, opens, band.bar_s, mains).values())
    assert len(V.real_endings(V.Band(raw), 60, 62, opens, band.bar_s, mains)) == 3
    for name, (a, n) in by_name(V.choose(raw, {55, 56})).items():
        assert not name.startswith("Ending") or not {55, 56} & set(range(a, a + n)), name


def test_the_drummer_leads_into_the_next_part_when_the_band_stops():
    """The band stops on beat 1 of the break: without a hit before the Main, the player loses the beat."""
    hit, drums = {"Chd1": np.array([[0, 0.5, 60, 80]], float)}, {"Rhy2": V.fill_in(groove(1), 4, (), 0.5)}
    out = V.lead_in(hit, drums, 4, 4, 0.5)
    assert out["Chd1"] is hit["Chd1"] and out["Rhy2"][:, 0].min() == 3 and len(out["Rhy2"]) >= 3
    long = V.lead_in({"Chd1": np.array([[0, 13, 60, 80]], float), "Rhy2": groove(2)}, drums, 16, 4, 0.5)
    assert len(long["Rhy2"]) > len(groove(2)) and long["Rhy2"][len(groove(2)):, 0].min() == 15                       # the last beat of 4 bars
    goes_on = {"Chd1": np.array([[0, 3, 60, 80]], float)}
    assert V.lead_in(goes_on, drums, 4, 4, 0.5) is goes_on and V.lead_in(hit, {}, 4, 4, 0.5) is hit                  # no hole; no drummer


def test_a_break_stops_the_band_and_the_drums_go_on():
    chord = np.array([[0, 3.9, 60, 80], [0.02, 0.5, 64, 80], [1, 2, 60, 80], [3, 4, 62, 80]], float)
    drums = {"Rhy2": groove(1)}
    out = V.stop({"Chd1": chord, "Pad": chord[2:3]}, drums, 4, 0.5)
    assert out["Rhy2"] is drums["Rhy2"] and "Pad" not in out
    assert out["Chd1"][:, :3].tolist() == [[0, 1, 60], [0.02, 0.5, 64]]
    assert V.stop({"Chd1": chord}, {}, 4, 0.5)["Chd1"][:, 0].tolist() == [0, 0.02, 3]   # a song without drums: the band comes back on the last beat


def test_a_break_is_a_bar_without_drums_and_the_drums_come_back():
    raw = song()
    drums = next(t for t in raw["tracks"] if t["drums"])
    every = drums["notes"]
    drums["notes"] = [n for n in every if not 22 * 2 - 0.01 <= n[0] < 23 * 2 - 0.01]
    assert by_name(V.choose(raw))["Break"] == (22, 1)
    drums["notes"] = [n for n in every if not 21 * 2 - 0.01 <= n[0] < 24 * 2 - 0.01]     # a quiet part is no break
    assert by_name(V.choose(raw))["Break"][0] not in (21, 22, 23)


def test_the_phrase_that_gives_the_most_of_the_song_back_is_chosen():
    """The verse is there two times; the note writer heard wrong notes in one of them."""
    raw = song()
    bass, r = next(t for t in raw["tracks"] if t["stem"] == "bass"), np.random.default_rng(1)
    bass["notes"] = [[a, b, p + int(r.integers(3, 9)) if 12 * 2 - 0.01 <= a < 20 * 2 - 0.01 else p, v] for a, b, p, v in bass["notes"]]
    like = V.alike(V.Band(raw))
    assert like.shape[0] == like.shape[1] and like[28, 32] > like[12, 32] + 0.1
    assert by_name(V.choose(raw))["Main B"][0] in (28, 32)


# ---- the notes of a fill and of the last chord -------------------------------------------------------------------------------------

def groove(bars=4):
    rows = [[b * 4 + k, b * 4 + k + 0.1, 38 if k % 2 else 36, 100] for b in range(bars) for k in range(4)]
    return np.array(sorted(rows + [[b * 4 + k / 2, b * 4 + k / 2 + 0.1, 42, 80] for b in range(bars) for k in range(8)]), float)


def test_a_main_comes_from_bars_whose_notes_are_sure():
    """RWC Popular 3 (2026-12-28): 47 % of the notes of its Mains were right, and 77 % in the bars in which the note writer was surer."""
    raw = song()
    first = by_name(V.choose(raw))["Main D"][0]
    chorus = [4 * k for k in (5, 6, 9, 10, 13, 14)]                                   # the places of the chorus: 20, 24, 36, 40, 52, 56
    assert first in chorus
    for at in chorus:
        surer = [0.0] * 56
        surer[at: at + 4] = [0.15] * 4
        chosen = by_name(V.choose({**raw, "surer": surer}))["Main D"][0]
        assert chosen == at or at in (24, 40), at                                    # a drum fill in the last bar costs more
    assert by_name(V.choose({**raw, "surer": [0.0] * 56}))["Main D"][0] == first


def test_a_fill_that_the_note_writer_missed():
    """Two beats without a hit, and the recording has drums there. When the band of the song stops, it is no hole."""
    bar = groove(1)
    raw = {"meter": 4, "loud": {"drums": [-20.0, -20.0, -21.0, -45.0]}}
    assert not V.hole(raw, 2, bar) and V.hole(raw, 2, bar[bar[:, 0] < 2]) and not V.hole(raw, 3, bar[bar[:, 0] < 2])
    assert V.hole(raw, 2, np.zeros((0, 4))) and V.hole({"meter": 4}, 2, bar[bar[:, 0] < 2])


def test_then_the_main_goes_on_with_a_short_fill():
    main, straight = groove(), [0, 0.25, 0.5, 0.75]
    bar = main[main[:, 0] < 4]
    x = V.fill_in(main, 4, straight, 0.5)
    same = lambda y: sorted(map(tuple, y[y[:, 0] < 3 - 0.01].tolist()))
    assert same(x) == same(bar)                                                      # three beats of the Main
    last = x[x[:, 0] >= 3 - 0.01]
    assert last[:, 0].tolist() == [3, 3.25, 3.5, 3.75] and set(last[:, 2]) <= {38, 45, 43} and (np.diff(last[:, 3]) > 0).all()
    fast = V.fill_in(main, 4, straight, 0.3)                                   # a fast song: eighths on two beats
    assert fast[fast[:, 0] >= 2 - 0.01][:, 0].tolist() == [2, 2, 2.5, 3, 3.5] or fast[fast[:, 0] >= 2 - 0.01][:, 0].tolist() == [2, 2.5, 3, 3.5]
    swing = V.fill_in(main, 4, [0, 0.66], 0.5)
    assert np.allclose(swing[swing[:, 0] >= 3 - 0.01][:, 0], [3, 3 + 1 / 3, 3 + 2 / 3])


def test_a_main_without_drums_has_a_fill_without_drums():
    assert not len(V.fill_in(np.zeros((0, 4)), 4, [0, 0.25, 0.5, 0.75], 0.5))
    shaker = np.array([[k / 2, k / 2 + 0.1, 70, 80] for k in range(16)])               # a shaker goes on
    assert V.fill_in(shaker, 4, [0, 0.5], 0.5)[:, 0].tolist() == [k / 2 for k in range(8)]


def test_the_last_chord():
    lead = np.array([[t, t + 0.9, p, 80] for t in range(8) for p in (55, 59, 62)], float)             # G major
    for home, tones in (((0, False), {0, 4, 7}), ((9, True), {9, 0, 4})):
        x = V.last_chord(lead, "Chd1", "steel", home, 8, 11.98)
        assert {int(p) % 12 for p in x[:, 2]} == tones and x[0, 2] % 12 == home[0]               # the root is the lowest note
        assert (np.diff(x[:, 0]) > 0).all() and x[0, 0] == 8 and x[-1, 0] < 8.3 and (x[:, 1] == 11.98).all()       # a slow stroke over the strings
        assert np.abs(x[:, 2] - 58).max() <= 14
    bass = V.last_chord(np.array([[7.0, 7.9, 43, 90]]), "Bass", "bass", (0, False), 8, 12)
    assert bass[:, 2].tolist() in ([36.0], [48.0])
    line = V.last_chord(np.array([[k, k + 0.9, 70 + k, 90] for k in range(4, 8)], float), "Phr1", "strings", (0, False), 8, 12)
    assert len(line) == 1 and line[0, 2] % 12 == 0
    kit = V.last_chord(groove(2), "Rhy2", "kit", (0, False), 8, 12)
    assert kit[:, 2].tolist() == [36, 49] and (kit[:, 0] == 8).all()
    assert V.last_chord(np.array([[7.0, 7.1, 36, 60]]), "Rhy2", "kit", (0, False), 8, 12)[:, 2].tolist() == [36]      # only a bass drum: no cymbal
    assert not len(V.last_chord(np.array([[0.0, 1.0, 60, 90]]), "Pad", "strings", (0, False), 8, 12))                  # it does not play any more


def test_each_bar_is_in_one_part():
    found = V.choose(song())
    assert all(a[1] == b[0] for a, b in pairwise(found["phrases"]))


def test_an_instrument_that_plays_in_one_place_only_gets_a_main():
    """The Boxer: a harmonica in the second verse, and a cello in the last bars of a long chorus. No Main had their bars (owner, 2026-12-26)."""
    raw = song([*SONG[:7], ("chorus", 24, "dbgs", 4, False), SONG[8]])
    bar_s, last = 2.0, 4 + 8 * 6 + 24
    raw["tracks"] += [{"id": 10 + i, "name": name, "stem": "other", "drums": False, "program": 42,
                       "notes": [[b * bar_s, (b + 0.9) * bar_s, 50, 80] for b in bars]} for i, (name, bars) in enumerate(
                           (("Harmonica", range(28, 36)), ("Cello", range(last - 8, last))))]
    found = V.choose(raw)
    mains = [range(at, at + n) for name, (at, n) in by_name(found).items() if name.startswith("Main")]
    for bars in (range(28, 36), range(last - 8, last)):
        assert any(len(set(m) & set(bars)) >= len(m) / 2 for m in mains), (list(bars), mains)


def test_hand_claps_are_no_drum_kit():
    """Bésame Mucho: a second roll of claps played on top of the drum roll."""
    claps = np.array([[k, k + 0.1, 39, 90] for k in range(4)] + [[k, k + 0.1, 54, 90] for k in range(4)], float)
    assert not V.is_kit(claps) and V.is_kit(np.array([[0, 0.1, 38, 90]], float))
    assert set(V.fill_in(claps, 4, [0, 0.25, 0.5, 0.75], 0.5)[:, 2]) == {39, 54}


def test_a_fill_has_the_bar_of_its_main_that_fits_after_the_others():
    """The band plays a bar of the Main in its fill. Measured on 2026-12-29: 1 in 4 fills came with a chord step that the song never makes."""
    raw = song()
    band, sections = V.Band(raw), V.choose(raw)["sections"]
    mains = {s["name"][-1]: s for s in sections if s["name"].startswith("Main")}
    for f in (s for s in sections if s["name"].startswith("Fill")):
        own = mains[f["name"][-1]]
        assert own["bar"] <= f["plays"] < own["bar"] + own["bars"] and band.leads(f["plays"], own["bar"])


def test_how_well_a_bar_comes_after_a_main():
    """C, Am, F, G: G leads to C and to nothing else, and the last bar counts as much as all bars together."""
    band = V.Band(song())
    bar = next(a for a in range(8, 40) if band.chords[a][0][0] == 0)
    assert band.leads(bar + 3, bar) and not band.leads(bar + 3, bar + 2)
    after = [np.arange(bar, bar + 4)]
    assert band.follows(bar, after) > band.follows(bar + 2, after)


def test_an_intro_that_the_song_does_not_have_is_not_the_music_of_a_main():
    """Half of the third intros sounded like a Main (2026-12-29)."""
    like = np.full((4, 4), 0.4)
    np.fill_diagonal(like, 1.0)
    like[2, 0] = like[0, 2] = 0.95
    known = V.as_main(like, {0})
    assert known[0] == 1.0 and known[1] == known[3] == 0.0 and 0.6 < known[2] < 0.9
