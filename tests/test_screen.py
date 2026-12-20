"""The screen draws every step and the final/error panels without errors, at several widths."""
import time

import numpy as np
import pytest
from rich.console import Console

from songtomidi import screen
from songtomidi.state import MergeLine, RunState, Status, Stem


def draw(renderable, width=100) -> str:
    c = Console(width=width, record=True, color_system="truecolor", force_terminal=True)
    c.print(renderable)
    return c.export_text()


def make_state():
    st = RunState("Please Come Home for Christmas — Eagles")
    st.song_seconds = 177
    st.song_envelope = np.abs(np.sin(np.linspace(0, 20, 240)))
    for s in st.steps:
        s.estimate = 10
    return st


@pytest.mark.parametrize("width", [70, 100, 160])
def test_each_step_draws(width):
    st = make_state()
    st.start("find"); st.finish("find", "found it")
    st.start("download"); st.step("download").progress = 0.4; st.step("download").detail = "3.1 of 7.1 MB"
    out = draw(screen.render(st, width), width)
    assert "Getting the song" in out and "Just happened" in out and "Coming up next" in out
    assert "Separating the instruments" in out          # the next step is named

    st.finish("download", "Downloaded")
    st.start("split", 30, phase="Listening and pulling the instruments apart")
    st.step("split").progress = 0.5
    st.stem_order = ["vocals", "drums", "bass", "guitar", "piano", "other"]
    for k in st.stem_order:
        st.stems[k] = Stem(k)
    st.stems["vocals"].envelope, st.stems["vocals"].presence = np.random.rand(240), 0.4
    out = draw(screen.render(st, width), width)
    assert "Vocals" in out and "▼" in out and "lots" in out

    st.finish("split", "Separated 6 tracks")
    st.start("notes", 60)
    st.stems["vocals"].status, st.stems["vocals"].notes = Status.DONE, 219
    st.stems["vocals"].tracks = [("voice", 219, np.random.rand(240))]
    st.stems["drums"].status, st.stems["drums"].stage, st.stems["drums"].started = Status.ACTIVE, 2, time.monotonic()
    st.stems["other"].skipped_reason = "almost silent"
    out = draw(screen.render(st, width), width)
    assert "219 notes" in out and "Sorting notes by instrument" in out and "skipped" in out

    st.finish("notes", "Wrote 4,000 notes")
    st.start("combine")
    st.merge_lines = [MergeLine("vocals", "Vocals · voice", 219, True),
                      MergeLine("vocals", "Vocals · Drums", 51, False, "drum sounds that leaked in")]
    out = draw(screen.render(st, width), width)
    assert "leaked" in out and "one MIDI file" in out


def test_final_and_error_panels():
    st = make_state()
    for s in st.steps:
        st.start(s.key); st.finish(s.key, f"{s.title} done")
    st.output_path = "C:/Music/Eagles - Please Come Home for Christmas.mid"
    st.final_tracks = [("Vocals · voice", 219, np.random.rand(240), "vocals"), ("Drums", 754, np.random.rand(240), "drums")]
    out = draw(screen.final_panel(st, 100))
    assert "Your MIDI file is ready" in out and "754 notes" in out and "2:57" in out

    st2 = make_state()
    st2.start("download")
    st2.fail("Couldn't download this song.", "Try again.")
    out = draw(screen.render(st2, 100)) + draw(screen.error_panel(st2, "log.txt"))
    assert "Couldn't download" in out and "log.txt" in out


@pytest.mark.parametrize("width", [8, 20, 33, 80])
def test_ruler_fits(width):
    r = screen.ruler(177, width).plain
    assert len(r) == width and r.startswith("0:00") and r.endswith("2:57")


def test_bars_heights():
    t = screen.bars(np.array([0, 0.5, 1.0]), 3, rows=2)
    lines = t.plain.split("\n")
    assert len(lines) == 2 and lines[1][2] == "█" and lines[0][0] == " "
