"""How the parts of a style follow each other (steps.py): owner, 2026-12-28, about changes from an easy quiet part to a busy loud part."""
from itertools import pairwise

import numpy as np
import pytest
from keyboard import Keyboard
from test_variations import song as song_of

from songtomidi import balance as BL
from songtomidi import steps as ST
from songtomidi import stylefile as F
from songtomidi import variations as V
from songtomidi import yamaha as Y

# (role, bars, who plays, louder dB, a drum fill in the last bar): a soft guitar, and then at once the full band, as in a ballad
JUMP = [("intro", 4, "g", 0, False), ("verse", 8, "g", 0, False), ("verse", 8, "g", 0, False), ("chorus", 8, "dbgs", 9, True),
        ("verse", 8, "g", 0, False), ("chorus", 8, "dbgs", 9, True), ("chorus", 8, "dbgs", 9, False), ("ending", 4, "g", 0, False)]


def style_of(plan=JUMP, **kw) -> dict:
    raw = song_of(plan, **kw)
    return Y._buttons({**raw, "places": [0.0, 0.25, 0.5, 0.75], "title": "A song", "seconds": raw["beats"][-1], "sure": 1.0,
                       "tracks": [{**t, "near": [], "pan": 64, "sure": True} for t in raw["tracks"]]})


def heard(raw: dict) -> dict[str, ST.Heard]:
    sections, _, kinds = Y._arrange(raw, Y.check(raw, {}))
    beat_s = Y._beat_s(raw)
    gain = lambda s: ST.gains(s["notes"], kinds, s["beats"], beat_s)
    return {s["name"]: ST.hear(s["notes"], kinds, gain(s), 0, s["beats"], raw["meter"], beat_s) for s in sections}


def test_the_mains_grow_in_small_steps():
    """The song goes from a guitar to the full band in one step. The style does not: what comes between has fewer instruments or lighter drums."""
    raw = style_of()
    now = heard(raw)
    mains = [now[n] for n in V.MAINS]
    # the verse of the song, and the drummer plays softly with it: in real styles the drums never start suddenly between two parts
    assert mains[0].band == {"Chd1"} and 0 < mains[0].count(True) <= 3
    assert mains[-1].band == {"Bass", "Chd1", "Pad"} and mains[-1].count(True) >= 3            # the chorus of the song, with nothing left out
    last = next(s for s in raw["sections"] if s["name"] == "Main D")
    assert last["rest"] == [] and last["kit"] == ST.FULL_KIT
    for a, b in pairwise(mains):
        assert a.band <= b.band and len(b.band - a.band) <= 1                                  # nobody goes away, and one comes in
        assert -0.1 <= b.loud - a.loud < 3.5 and -0.1 <= b.count(True) - a.count(True) <= 2.6
    # the fill of a Main has the band of its Main
    assert all(now["Fill " + n[-1]].band == now[n].band for n in V.MAINS)


def mains_of(raw: dict) -> list[dict]:
    return [s for s in raw["sections"] if s["name"].startswith("Main")]


def test_each_main_is_another_part_of_the_song():
    """Owner, 2026-12-28: "why are all Main variations the exact same part of the song". In 0.47, two or three Mains of 9 songs of
    20 had the same bars, with fewer instruments or lighter drums: small steps, but one part of the song."""
    raw = style_of()
    bars = [set(range(s["bar"], s["bar"] + s["bars"])) for s in mains_of(raw)]
    assert len(bars) == 4 and sum(len(b) for b in bars) == len(set().union(*bars))
    assert {"verse", "chorus"} <= set(raw["roles"].values())


def piece(notes: list[int], part: int, role: str = "verse", good: float = 1.0, loud: int = 80) -> ST.Piece:
    """Two bars of a guitar: one note on each beat"""
    x = np.array([[k, k + 0.9, p, loud] for k, p in enumerate(notes * (8 // len(notes)))], float)
    return ST.Piece(role, part, 4 * part, {4 * k: 1.0 for k in range(9)}, True, good, True, {"Chd1": x}, 8)


def ladder(pieces: list[ST.Piece], count: int = 4) -> list[int]:
    return [n for n, _, _ in ST.ladder(pieces, {"Chd1": "steel"}, 4, 0.5, [0.0, 0.25, 0.5, 0.75], count)]


def test_the_same_music_at_another_place_is_not_another_part():
    """Verse 1 and verse 2 have the same notes. A third part of the song is a better Main, also when its bars are a little less even."""
    tune, other, third, last = [60, 64, 67, 64], [57, 60, 65, 60], [62, 65, 69, 65], [55, 59, 62, 59]
    pieces = [piece(tune, 0), piece(tune, 1), piece(other, 2), piece(third, 3, good=0.6), piece(last, 4, "chorus", 0.8)]
    same = ST.twins([(p.notes, p.beats) for p in pieces], 4)
    assert same[0, 1] == pytest.approx(1) and same[0, 2] < ST.OTHER and np.allclose(same, same.T)
    found = ladder(pieces)
    assert len({0, 1} & set(found)) == 1 and {2, 3, 4} <= set(found)


def test_a_verse_and_a_chorus_are_in_the_mains():
    """In 2 of 20 songs, 0.47 had no chorus: other verses fitted better beside each other."""
    pieces = [*(piece([60 + 2 * k, 64 + k, 67, 64], k) for k in range(5)), piece([55, 59, 62, 59], 5, "chorus", 0.6, loud=95)]
    assert 5 in ladder(pieces)


def test_a_song_with_too_few_parts_still_has_four_mains():
    raw = style_of([("verse", 4, "dbgs", 0, False)])
    assert len(mains_of(raw)) >= 1 and all(s["bars"] for s in mains_of(raw))
    x = np.array([[k, k + 0.9, 60, 80] for k in range(8)], float)
    one = ST.Piece("verse", 0, 0, {0: 1.0}, True, 1.0, True, {"Chd1": x, "Pad": x, "Phr1": x}, 8)
    way = ST.ladder([one], {"Chd1": "steel", "Pad": "strings", "Phr1": "nylon"}, 4, 0.5, [0.0, 0.25, 0.5, 0.75], 3)
    assert [n for n, *_ in way] == [0, 0, 0] and [len(rest) for _, rest, _ in way] == [2, 1, 0]        # at least another band each time


def test_a_fill_has_no_crash_before_a_main_with_only_a_hi_hat():
    """The demo song: Main A has a soft hi-hat, and its fill ended with a crash."""
    raw = style_of([("intro", 4, "dg", 0, False), ("verse", 8, "dg", 0, True), ("chorus", 8, "dbgs", 3, True), ("verse", 8, "dg", 0, True),
                    ("chorus", 8, "dbgs", 3, True), ("ending", 4, "dg", 0, False)])
    lands = lambda r: {s["name"]: s["lands"] for s in Y._arrange(r, Y.check(r, {}))[0]}
    assert lands(raw)["Fill D"]
    first = next(s for s in mains_of(raw) if s["name"] == "Main A")
    inside = range(raw["lines"][first["bar"]], raw["lines"][first["bar"] + first["bars"]])
    soft = {**raw, "tracks": [{**t, "notes": [n for n in t["notes"] if n[2] in (42, 49) or not first["bar"] <= int(
        np.searchsorted(raw["lines"], np.interp(n[0], raw["beats"], range(len(raw["beats"]))) + 0.06, "right")) - 1 < first["bar"] + first["bars"]]}
        if t["drums"] else t for t in raw["tracks"]]}
    assert len(inside) and not lands(soft)["Fill A"] and lands(soft)["Fill D"]


def test_nothing_rests_when_the_song_itself_grows_in_small_steps():
    raw = style_of([("intro", 4, "g", 0, False), ("verse", 8, "gb", 0, False), ("chorus", 8, "gbs", 2, False), ("verse", 8, "gb", 0, False),
                    ("chorus", 8, "gbs", 2, False), ("ending", 4, "gbs", 0, False)])
    mains = mains_of(raw)
    assert mains[-1]["rest"] == [] and len({s["bar"] for s in mains}) == 4                      # four places in the song
    assert heard(raw)["Main D"].band == {"Bass", "Chd1", "Pad"}


def test_a_break_and_an_intro_fit_to_the_mains():
    """A break with the full drums after a soft guitar was a jump two times: into the break, and back."""
    raw = style_of()
    now = heard(raw)
    full = now["Main D"].count(True)
    assert now["Break"].count(True) < full + 0.5 and now["Break"].loud < now["Main D"].loud + 0.5
    intro = now["Intro 1"]
    assert ST.sudden(intro, now["Main A"]) == pytest.approx(0, abs=0.3)
    drums = [x[:, 0].min() for p, x in next(s for s in Y._arrange(raw, Y.check(raw, {}))[0] if s["name"] == "Intro 1")["notes"].items()
             if p.startswith("Rhy")]
    assert len(drums) == 1 and drums[0] >= 14.9                  # no drums in it, only the beat before the Main: the drummer leads in


def test_an_intro_does_not_stop_before_the_main():
    """Desperado: the last bar of the intro had one note, and Main A came in 9 dB louder."""
    x = np.array([[b * 4 + k, b * 4 + k + 0.9, 48 + (0, 9, 5)[b] % 12, 80] for b in range(3) for k in range(4)] + [[12.0, 12.4, 55, 80]], float)
    held = [(r, False) for r in (0, 9, 5, 7) for _ in range(4)]
    out = Y._goes_on({"Chd1": x}, 4, 4, held)["Chd1"]
    last = out[out[:, 0] >= 12 - 1e-6]
    assert len(last) == 4 and set(last[:, 2].astype(int) % 12) == {7}                          # its own bar, over the chord of the last one
    assert np.array_equal(out[out[:, 0] < 12], x[:12])
    full = np.concatenate([x[:12], x[:4] + [12, 12, 0, 0]])
    assert Y._goes_on({"Chd1": full}, 4, 4, held)["Chd1"] is full                               # an intro that goes on by itself stays as it is


def test_a_lighter_kit_has_only_hits_of_the_song():
    """Level 2 is the usual pattern, 1 is only the bass drum and one cymbal, and 0 is silence."""
    hats = [[k / 4, k / 4 + 0.1, 46 if k == 6 else 42, 70] for k in range(32)]
    kit = np.array(sorted([*hats, *[[b * 4 + k, b * 4 + k + 0.1, 38 if k % 2 else 36, 100] for b in range(2) for k in range(4)],
                           [0.0, 0.1, 49, 110], [7.5, 7.6, 45, 90]]), float)
    places = [0.0, 0.25, 0.5, 0.75]
    assert ST.lighter(kit, 3, 4, places) is kit and not len(ST.lighter(kit, 0, 4, places))
    usual, soft = ST.lighter(kit, 2, 4, places), ST.lighter(kit, 1, 4, places)
    assert set(usual[:, 2]) == {36, 38, 42} and len(usual) == 16 + 8 and not (usual[:, 0] % 0.5).any()       # eighths, no crash, no tom
    assert set(soft[:, 2]) == {36, 42} and len(soft) == 16 + 4
    was = {(a, 42 if p == 46 else p) for a, _, p, _ in kit}
    assert all((a, p) in was for x in (usual, soft) for a, _, p, _ in x)


def test_a_place_that_the_user_chooses_has_all_instruments():
    raw = style_of()
    row = next(s for s in raw["sections"] if s["rest"] or s["kit"] < ST.FULL_KIT)
    same = Y.check(raw, {"sections": [{k: row[k] for k in ("name", "bar", "bars")}]})["sections"][0]
    moved = Y.check(raw, {"sections": [{"name": row["name"], "bar": row["bar"] + 1, "bars": row["bars"]}]})["sections"][0]
    assert (bool(same["rest"]), same["kit"]) == (bool(row["rest"]), row["kit"])
    assert not moved["rest"] and moved["kit"] == ST.FULL_KIT


def test_an_instrument_stays_near_its_place_at_a_change():
    """On the keyboard, over one chord: before 0.47, the bass was an octave away in one change of six, because each Main had its own "High Key"."""
    k = Keyboard(F.style(style_of(), {}))
    starts = {}
    for name in V.MAINS:
        for channel, start, _, pitch, _ in k.play(name, lambda _: (0, 0)):
            if channel == 10 and start < 3.9:
                starts.setdefault(name, []).append(pitch)
    middle = [np.median(x) for x in starts.values()]
    assert len(middle) >= 2 and np.ptp(middle) < 7


def test_an_intro_sounds_like_an_intro():
    """Owner, 2026-12-28: "intros sound like intros rather than main?". A song without an intro: one instrument starts alone, then
    the band comes in."""
    raw = style_of([(role, 8, "dbgs", louder, True) for role, louder in (("verse", 0), ("chorus", 3)) * 2])
    row = next(s for s in raw["sections"] if s["name"] == "Intro 1")
    assert row["grows"] and row["bars"] == 4
    notes = next(s for s in Y._arrange(raw, Y.check(raw, {}))[0] if s["name"] == "Intro 1")["notes"]
    first = {p for p, x in notes.items() if (x[:, 0] < 8 - 0.1).any()}
    assert first == {"Chd1"} and {"Bass", "Pad"} <= set(notes)
    own = style_of()                                             # the intro of the song stays as it is
    assert not next(s for s in own["sections"] if s["name"] == "Intro 1").get("grows")


def test_an_intro_with_the_music_of_a_main_comes_in_slowly():
    """Owner, 2026-12-29: "JUST … SOLVE THEM". The bars before a part can be the riff of the song. Then the whole band is there in the last quarter
    only: one instrument, a second one, all."""
    x = np.array([[k, k + 0.9, p, 80] for k in range(16) for p in (60, 64)], float)
    band = {"Chd1": x, "Pad": x, "Bass": x - [0, 0, 24, 0], "Rhy2": x}
    first = lambda grows: {p: float(y[0, 0]) for p, y in Y._comes_in(band, 4, 4, grows).items()}
    assert first(V.GROWS) == {"Chd1": 0, "Pad": 8, "Bass": 8, "Rhy2": 8}
    assert first(Y.SLOWLY) == {"Chd1": 0, "Pad": 8, "Bass": 12, "Rhy2": 12}
    raw = style_of([("verse", 8, "dbgs", 0, True)] * 6)         # one riff all the time
    assert all(s["grows"] == Y.SLOWLY for s in raw["sections"] if s["name"] in ("Intro 1", "Intro 3"))


def test_an_intro_does_not_start_with_a_hit():
    """Owner, 2026-12-28: "no surprise loud instruments at the beginning of intros?" """
    x = np.array([[k, k + 0.9, p, 118 if k == 0 else 70] for k in range(16) for p in ((48, 52, 55, 60, 64, 67) if k == 0 else (60,))], float)
    s = {"name": "Intro 1", "beats": 16, "notes": {"Chd1": x}, "expression": {"Chd1": 127}}
    was = BL.energy("steel", x[:, 2], np.full(len(x), 0.45), x[:, 3])
    BL.gentle(s, {"Chd1": 100}, {"Chd1": "steel"}, 4, 0.5)
    now = BL.energy("steel", x[:, 2], np.full(len(x), 0.45), x[:, 3])
    beat = lambda e, k: 10 * np.log10((10 ** (e[x[:, 0] == k] / 10)).sum())
    assert beat(was, 0) - beat(was, 8) > 8 and beat(now, 0) - beat(now, 8) <= BL.FIRST_HIT + 0.2


def test_strings_that_ring_are_not_struck_again():
    """A chord that still sounds when a section starts was struck again at full strength, together with the new one."""
    rows = [(2.0, 6.0, 60, 100), (2.0, 6.0, 64, 100), (4.0, 5.0, 67, 80)]
    assert [(p, v) for _, _, p, v in Y._cut(rows, 4, 8, False, True)] == [(67, 80)]                 # the guitar plays there itself
    assert [(p, v) for _, _, p, v in Y._cut(rows[:2], 4, 8, False, True)] == [(60, 75), (64, 75)]   # it does not: the chord goes on, softer
    assert len(Y._cut(rows, 4, 8, False)) == 3                                                      # strings and an organ hold the note


def test_the_mains_follow_each_other_with_chord_steps_of_the_song():
    """Owner, 2026-12-28: "what about chord changes during the transitions". The song goes to the third verse from everywhere, and never to the second
    one: of two verses that are as good, the third one is the Main. Main A comes after Intro I as in the song."""
    notes = [[60, 64, 67, 64], [57, 60, 65, 60], [62, 65, 69, 65], [55, 59, 62, 59], [58, 61, 66, 61]]
    pieces = [piece(x, k) for k, x in enumerate(notes)]
    for p in pieces:
        p.leads = {4 * k: float(k != 1) for k in range(5)}
    assert 1 not in ladder(pieces)
    for p in pieces:
        p.leads, p.begins = {4 * k: 1.0 for k in range(5)}, p.part == 2
    assert ladder(pieces)[0] == 2
