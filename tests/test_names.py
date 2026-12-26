"""The names of the tracks (names.py)."""
import numpy as np
import pytest

from songtomidi import names
from songtomidi.merge import MergeLine, Part, daw_name


def rows(kind: str, base: int = 52, bars: int = 12) -> np.ndarray:
    """Notes that are strummed chords, a picked chord, or a line"""
    out = []
    for b in range(bars):
        t = 2.0 * b
        if kind == "chords":
            out += [[t + k * 0.5, t + k * 0.5 + 0.45, base + x, 80] for k in range(4) for x in (0, 4, 7, 12)]
        elif kind == "picked":
            out += [[t + k * 0.25, t + 2.0, base + (0, 7, 4, 12)[k % 4], 80] for k in range(8)]
        else:
            out += [[t + k * 0.25, t + k * 0.25 + 0.2, base + (0, 2, 4, 5, 7, 5, 4, 2)[k], 80] for k in range(8)]
    return np.array(out, float)


def named(*parts) -> list[str]:
    planned = [(stem, p, MergeLine(stem, "", len(p.notes), True)) for stem, p in parts]
    names.give(planned)
    return [line.name for _, _, line in planned]


@pytest.mark.parametrize("kind", ["chords", "picked", "line"])
def test_what_an_instrument_does(kind):
    assert names.plays(rows(kind)) == kind


def test_two_guitars_have_two_names():
    """No "acoustic guitar" and "acoustic guitar 2" (owner, 2026-12-26)."""
    steel, clean, heavy = (lambda kind, n=near, p=program: ("guitar", Part("guitar", p, rows(kind), near=(n,))) for near, program in (
        ("steel", 25), ("clean", 27), ("heavy", 30)))
    assert named(steel("chords"), steel("picked")) == ["Strummed acoustic guitar", "Picked acoustic guitar"]
    assert named(clean("chords"), clean("line"), heavy("chords"), heavy("line")) == [
        "Electric rhythm guitar", "Electric lead guitar", "Distorted rhythm guitar", "Distorted lead guitar"]
    # the same playing: the high and the low one, or a word for the number; the one with the most notes keeps its name
    low = ("guitar", Part("guitar", 25, rows("chords", 40), near=("steel",)))
    assert named(steel("chords"), low) == ["High strummed acoustic guitar", "Low strummed acoustic guitar"]
    few = ("guitar", Part("guitar", 25, rows("chords", bars=6), near=("steel",)))
    assert named(few, steel("chords")) == ["Second strummed acoustic guitar", "Strummed acoustic guitar"]
    assert named(("guitar", Part("guitar", 25, rows("chords"), near=("ukulele",)))) == ["Strummed ukulele"]


def test_the_other_instruments():
    p = lambda name, program, kind="chords", **kw: Part(name, program, rows(kind), **kw)
    assert named(("vocals", p("voice", 52, "line", group="lead")), ("vocals", p("voice", 53, "line", group="backing")),
                 ("drums", p("Drums", 0, is_drum=True)),
                 ("bass", p("electric bass", 33, "line")), ("piano", p("piano", 0)), ("other", p("strings", 48))) == [
        "Lead vocals", "Backing vocals", "Drums", "Bass", "Piano", "Strings"]
    assert named(("vocals", p("voice", 52, "line"))) == ["Vocals"]
    assert named(("piano", p("piano", 0, "line")), ("other", p("piano", 0))) == ["Piano melody", "Piano chords"]
    assert named(("bass", p("electric bass", 33, "line")), ("bass", p("synth bass", 38, "line"))) == ["Electric bass", "Synth bass"]
    left, right = (("guitar", p("electric guitar", 27, near=("clean",), group=g)) for g in ("left", "right"))
    assert named(left, right) == ["Electric rhythm guitar · left", "Electric rhythm guitar · right"]
    assert daw_name("Electric rhythm guitar · left") == "Electric rhythm guitar left"


def test_a_track_that_is_left_out_keeps_its_name():
    line = MergeLine("other", "Other · synth lead", 5, False)
    names.give([("other", Part("synth lead", 80, rows("line")), line)])
    assert line.name == "Other · synth lead"
