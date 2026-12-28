"""How the parts of a style follow each other (steps.py): owner, 2026-12-28, about changes from an easy quiet part to a busy loud part."""
from itertools import pairwise

import numpy as np
import pytest
from keyboard import Keyboard
from test_variations import song as song_of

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
    assert mains[0].band == {"Chd1"} and mains[0].count(True) == 0                             # the verse of the song
    assert mains[-1].band == {"Bass", "Chd1", "Pad"} and mains[-1].count(True) >= 3            # the chorus of the song, with nothing left out
    last = next(s for s in raw["sections"] if s["name"] == "Main D")
    assert last["rest"] == [] and last["kit"] == ST.FULL_KIT
    for a, b in pairwise(mains):
        assert a.band <= b.band and len(b.band - a.band) <= 1                                  # nobody goes away, and one comes in
        assert -0.1 <= b.loud - a.loud < 3.5 and -0.1 <= b.count(True) - a.count(True) <= 2.6
    # the fill of a Main has the band of its Main
    assert all(now["Fill " + n[-1]].band == now[n].band for n in V.MAINS)


def test_nothing_rests_when_the_song_itself_grows_in_small_steps():
    raw = style_of([("intro", 4, "g", 0, False), ("verse", 8, "gb", 0, False), ("chorus", 8, "gbs", 2, False), ("verse", 8, "gb", 0, False),
                    ("chorus", 8, "gbs", 2, False), ("ending", 4, "gbs", 0, False)])
    mains = [s for s in raw["sections"] if s["name"].startswith("Main")]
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
    assert not any(p.startswith("Rhy") for p in intro.power)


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
