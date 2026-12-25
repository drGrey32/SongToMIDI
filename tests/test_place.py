"""The place and the size of the window: always inside the free part of the screen, at each display scale."""
from __future__ import annotations

import sys
import time
import types

import pytest

from songtomidi.gui import place, server

# (free part of the screen in pixels, display scale). The taskbar of Windows 11 is 48 px before the scale.
SCREENS = [((0, 0, 1920, 1080 - round(48 * s)), s) for s in (1.0, 1.25, 1.5, 1.75, 2.0, 2.5)] + [
    ((0, 0, 1366, 720), 1.0), ((0, 0, 1366, 706), 1.25), ((0, 0, 3840, 2064), 2.0), ((0, 0, 2880, 1704), 2.0),
    ((1920, 0, 1280, 672), 1.0), ((-1920, 48, 1920, 1032), 1.0), ((0, 0, 640, 432), 1.0)]
SAVED = [None, {}, "damaged", {"width": 3000, "height": 2000, "maximized": False}, {"width": "x", "height": -5},
         {"width": 900, "height": 600, "maximized": False}, {"width": True, "height": 10 ** 9, "maximized": 1}]


@pytest.mark.parametrize("area,scale", SCREENS)
@pytest.mark.parametrize("saved", SAVED)
def test_the_window_is_always_inside_the_free_part(area, scale, saved):
    at = place.fit(area, scale, saved)
    x, y, w, h = area
    assert x <= at["x"] and at["x"] + at["width"] <= x + w
    assert y <= at["y"] and at["y"] + at["height"] <= y + h
    assert at["min_width"] <= at["width"] and at["min_height"] <= at["height"]     # Windows never makes it larger


def test_the_first_start():
    at = place.fit((0, 0, 1920, 1032), 1.0)
    assert (at["width"], at["height"], at["maximized"]) == (*place.SIZE, False)
    assert at["x"] == (1920 - at["width"]) // 2 and at["y"] == (1032 - at["height"]) // 2
    assert place.fit((0, 0, 1920, 984), 2.0)["maximized"]                 # 492 px of height: each row counts


def test_the_size_of_the_last_window_is_used_again():
    at = place.fit((0, 0, 3840, 2064), 2.0, {"width": 1400, "height": 900, "maximized": False})
    assert (at["width"], at["height"], at["maximized"]) == (2800, 1800, False)
    assert place.fit((0, 0, 1920, 1032), 1.0, {"width": 1000, "height": 700, "maximized": True})["maximized"]


def test_a_window_over_the_edge_is_moved_into_the_screen():
    assert place.inside((160, 0, 2240, 1600), (0, 0, 1920, 984)) == (0, 0, 1920, 984)
    assert place.inside((1000, 700, 800, 600), (0, 0, 1920, 1032)) == (1000, 432, 800, 600)
    assert place.inside((100, 100, 800, 600), (0, 0, 1920, 1032)) == (100, 100, 800, 600)


def test_the_colours_of_the_title_bar_are_the_colours_of_the_page():
    sys.path.insert(0, str(__import__("pathlib").Path(__file__).parent))
    import test_gui_tokens as tokens

    def hex_of(lch):
        enc = (12.92 * c if c <= 0.0031308 else 1.055 * c ** (1 / 2.4) - 0.055 for c in (max(0, v) for v in tokens.srgb(lch)))
        return "#" + "".join(f"{round(255 * c):02X}" for c in enc)
    for dark, name in ((False, "Score"), (True, "Booth")):
        theme = tokens.themes()[name]
        assert (hex_of(theme["page"]), hex_of(theme["text"])) == (place.PAGE[dark], place.TEXT[dark])
    assert place._colorref("#010203") == 0x030201


class _Event(list):
    def __iadd__(self, f):
        self.append(f)
        return self

    def wait(self, _timeout=None):
        return True


def _wait(ready, seconds=5.0):
    end = time.monotonic() + seconds
    while not ready() and time.monotonic() < end:
        time.sleep(0.01)
    time.sleep(0.02)
    return ready()


def test_the_native_window_is_placed_before_it_shows(tmp_path, monkeypatch):
    """_show() with a stand-in for pywebview: the size fits the screen, and the place is set before the window shows."""
    from songtomidi.settings import Settings

    backend = server.Backend("", settings=Settings(tmp_path / "s.json"))
    backend.settings.set("window_size", {"width": 1000, "height": 4000, "maximized": False})
    calls, made, titles, asked, ended, closed, answers = [], {}, [], [], [], [], [True]

    def ask(_script):
        asked.append(1)
        while not answers:
            time.sleep(0.01)
        return True

    events = types.SimpleNamespace(**{n: _Event() for n in ("closing", "shown", "before_show", "minimized", "restored",
                                                            "maximized")})

    def create_window(title, **kw):
        made.update(kw)
        return types.SimpleNamespace(events=events, load_url=lambda u: calls.append("load"), destroy=lambda: None, set_title=titles.append,
                                     evaluate_js=ask)

    def start(func, **_kw):
        for f in events.before_show:
            f()
        backend.hellos = 1
        func()
        close = events.closing[0]
        assert close() is None                                              # nothing runs: it closes
        # a conversion runs: the page asks, and more clicks do not end the conversion before the user answers
        backend.run = types.SimpleNamespace(alive=True, end=lambda: ended.append(1), read=lambda: (None, {}))
        backend.close_ok = False
        for _ in range(3):
            assert close() is False
            assert _wait(lambda: asked and answers)
        assert ended == [] and len(asked) == 3
        # the page does not answer: a click after some time closes the window
        answers.clear()
        monkeypatch.setattr(server, "NO_ANSWER_S", 0.05)
        assert close() is False
        assert _wait(lambda: len(asked) == 4)
        time.sleep(0.1)
        assert close() is None and _wait(lambda: ended)
        answers.append(True)
        backend.run = None
        # a file is saved now: the window closes when it is complete
        backend.close_ok, backend.close_window = False, lambda: closed.append(1)
        with backend.save_lock:
            assert close() is False
            time.sleep(0.05)
            assert not closed
        assert _wait(lambda: closed)
        backend.name_window("Ready: Dreams")

    monkeypatch.setitem(sys.modules, "webview", types.SimpleNamespace(
        create_window=create_window, start=start, screens=[types.SimpleNamespace(width=1440, height=900)]))
    monkeypatch.setattr(server, "_webview2_present", lambda: True)
    monkeypatch.setattr(server, "WebviewDialogs", lambda w: types.SimpleNamespace(window=None))
    monkeypatch.setattr(place, "place", lambda w, saved: calls.append("place"))
    monkeypatch.setattr(place, "keep_on_screen", lambda w: calls.append("check"))
    monkeypatch.setattr(place, "current", lambda w: {"width": 1100, "height": 700, "maximized": True})
    monkeypatch.delenv("SONGTOMIDI_BROWSER", raising=False)
    assert server._show(backend, "http://127.0.0.1/") == 0
    assert calls == ["place", "check", "load"] and titles == ["Ready: Dreams"]
    if sys.platform != "win32":
        assert made["width"] == 1000 and made["height"] <= 800
    assert Settings(tmp_path / "s.json").data["window_size"]["maximized"] is True
