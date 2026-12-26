"""Build one HTML file that holds the SongToMIDI window with the example backend, for navigation tests in a browser.

    python tools/build_test_page.py            ->  dist/SongToMIDI-window-test.html

The file has the same markup, styles and script as the app (src/songtomidi/gui/static), with fonts and icons inlined
and tools/example-backend.js in place of the local server. Nothing in it downloads or saves anything.
"""
from __future__ import annotations

import base64
import json
import re
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "src" / "songtomidi" / "gui" / "static"
sys.path.insert(0, str(ROOT / "src"))

from songtomidi import __version__, popular, yamaha  # noqa: E402
from songtomidi import score as sc  # noqa: E402
from songtomidi.separate import MODELS  # noqa: E402

SEARCH = ('<meta name="claude:search" content="A working copy of the SongToMIDI desktop window with example data. '
          'Type a song name, convert it, watch the instrument tracks appear, and choose the files to save, to test the '
          'navigation. Light and dark colours, large text and reduced motion are in Settings. A song to MIDI converter, '
          'like a music transcription app.">')

# The viewer of the page can set its own colour scheme on the root. The checkboxes and lists must have the one of the page.
VIEWER = """
<style>
:root[data-scheme="light"] body { color-scheme: light; }
:root[data-scheme="dark"] body { color-scheme: dark; }
</style>"""


def example_score() -> dict:
    """A short original arrangement in G major (96 BPM, 4/4), played with a little human timing, written as a score by
    the same code as the app (src/songtomidi/score.py). The test page shows it for every song."""
    rng = np.random.default_rng(7)
    q, t0 = 60 / 96, 0.8

    def at(beat: float) -> float:
        return t0 + beat * q + rng.normal(0, 0.008)

    chords = [(55, 59, 62), (50, 54, 57), (52, 55, 59), (48, 52, 55)]          # G D Em C
    roots = [43, 38, 40, 36]
    melody = [  # (beat in the 4 bars, length in beats, pitch)
        (0, 1.5, 71), (1.5, 0.5, 72), (2, 1, 74), (3, 1, 71), (4, 2, 69), (6, 0.5, 66), (6.5, 0.5, 67), (7, 1, 69),
        (8, 0.75, 67), (8.75, 0.25, 69), (9, 1, 71), (10, 2.5, 67), (12.5, 0.5, 64), (13, 1, 67),
        (14, 1 / 3, 69), (14 + 1 / 3, 1 / 3, 71), (14 + 2 / 3, 1 / 3, 72), (15, 1, 74)]
    voc, gtr, pno, bass, drums = [], [], [], [], []
    for rep in range(4):
        base = rep * 16
        for b in range(4):
            bar = base + b * 4
            c = chords[b]
            for k in range(8):                                                 # guitar eighths
                gtr += [[at(bar + k / 2), at(bar + k / 2) + q * 0.45, p, 70] for p in c]
            pno += [[at(bar), at(bar + 4) - 0.05, p + 12, 60] for p in c]       # piano: whole-note chords
            pno += [[at(bar), at(bar + 2) - 0.05, roots[b], 60], [at(bar + 2), at(bar + 4) - 0.05, roots[b] + 7, 60]]
            for k, length in ((0, 1.5), (1.5, 0.5), (2, 1), (3, 1)):         # bass
                bass.append([at(bar + k), at(bar + k + length) - 0.04, roots[b] - (0 if k != 3 else -2), 90])
            for k in range(8):
                drums.append([at(bar + k / 2), at(bar + k / 2) + 0.05, 42, 70])
            drums += [[at(bar), at(bar) + 0.1, 36, 110], [at(bar + 1.5), at(bar + 1.5) + 0.1, 36, 100],
                      [at(bar + 2), at(bar + 2) + 0.1, 36, 110], [at(bar + 1), at(bar + 1) + 0.1, 38, 100],
                      [at(bar + 3), at(bar + 3) + 0.1, 38, 100]]
        if rep % 2 == 0:
            voc += [[at(base + s), at(base + s + n) - 0.03, p, 85] for s, n, p in melody]
        else:
            voc += [[at(base + s), at(base + s + n) - 0.03, p, 85] for s, n, p in melody[:8]]
            voc += [[at(base + 8), at(base + 12) - 0.03, 67, 85], [at(base + 12), at(base + 16) - 0.03, 66, 85]]
        drums.append([at(base + 15), at(base + 15) + 0.2, 49, 110])
    parts = [sc.PartIn("Vocals", "vocals", False, np.array(voc), 52), sc.PartIn("Guitar", "guitar", False, np.array(gtr), 25),
             sc.PartIn("Piano", "piano", False, np.array(pno), 0), sc.PartIn("Bass", "bass", False, np.array(bass), 33),
             sc.PartIn("Drums", "drums", True, np.array(drums))]
    return sc.to_view(sc.build(parts, "Example", ""))


def example_yamaha() -> dict:
    """The Yamaha screen of the test page: the same data as the app sends (src/songtomidi/yamaha.py) for each keyboard. The
    example backend sets the beats and the bars for the length of each song."""
    names = [("Lead vocals", "vocals", 52, ""), ("Backing vocals", "vocals", 53, ""), ("Drums", "drums", 0, "Rhy2"),
             ("Bass", "bass", 33, "Bass"), ("Electric lead guitar", "guitar", 27, "Phr1"),
             ("Strummed acoustic guitar", "guitar", 25, "Chd1"), ("Strings", "other", 48, "Pad")]
    raw = {"title": "", "artist": "", "seconds": 0, "beats": [], "lines": [], "meter": 4, "compound": False, "sure": 0.98,
           "tempo": 96, "key": {"fifths": 1, "mode": "major", "name": "G major"}, "sections": [], "phrases": [], "roles": {},
           "looks": {}, "final": None, "stop": -1, "places": [0.0],
           "chords": [[7, 0, -1], [2, 0, -1], [4, 1, -1], [0, 0, -1]],
           "tracks": [{"id": i, "name": n, "stem": s, "drums": s == "drums", "program": p, "part": part,
                       "notes": np.zeros((9, 4)).tolist()} for i, (n, s, p, part) in enumerate(names)]}
    return {k: yamaha.view(raw, {"keyboard": k}) for k in ("", *yamaha.KEYBOARDS)}



def popular_songs() -> list[list]:
    """[title, artist, album, seconds, plays in millions]: the first part of the list of the app (popular.py), for the search field. The plays are
    as popular.counted gives them."""
    rows = [[c[3], c[4], c[5], int(c[2]), popular.counted(float(c[0]) * 1e6, c[6]) / 1e6] for *_, c in popular._list()[0]]
    return sorted(rows, key=lambda r: -r[4])[:6000]


def data_uri(path: Path, mime: str) -> str:
    return f"data:{mime};base64," + base64.b64encode(path.read_bytes()).decode()


def build() -> str:
    def text(name: str) -> str:
        return (STATIC / name).read_text(encoding="utf-8")

    html = text("index.html")
    tokens = re.sub(r'url\("(fonts/[^"]+)"\)', lambda m: f'url("{data_uri(STATIC / m[1], "font/woff2")}")', text("tokens.css"))
    data = {"VERSION": __version__, "QUALITIES": [[m.key, m.label, m.blurb, m.stems] for m in MODELS],
            "SCORE": example_score(), "STYLE": example_yamaha(),
            "SOUNDS": {k: yamaha.all_sounds(k) for k in ("", *yamaha.KEYBOARDS)}, "POPULAR": popular_songs()}
    example = ("window.SONGTOMIDI_EXAMPLE_DATA = " + json.dumps(data, separators=(",", ":")) + ";\n"
               + (ROOT / "tools" / "example-backend.js").read_text(encoding="utf-8"))
    html = html.replace('<link rel="icon" href="icon.svg" type="image/svg+xml">',
                        f'<link rel="icon" href="{data_uri(STATIC / "icon.svg", "image/svg+xml")}" type="image/svg+xml">')
    html = re.sub(r'<link rel="preload"[^>]*>\n', "", html)
    html = html.replace('<link rel="stylesheet" href="tokens.css">', f"<style>\n{tokens}\n</style>")
    html = html.replace('<link rel="stylesheet" href="app.css">', f"<style>\n{text('app.css')}\n</style>")
    for name in ("panel.css", "lyrics.css"):
        html = html.replace(f'<link rel="stylesheet" href="{name}">', f"<style>\n{text(name)}\n</style>")
    for name in ("vexflow/vexflow.js", "score.js", "lyrics.js", "yamaha.js", "keyboard.js", "app.js"):
        before = f"<script>\n{example}\n</script>\n" if name == "app.js" else ""
        html = html.replace(f'<script src="{name}"></script>', f"{before}<script>\n{text(name)}\n</script>")
    html = html.replace("<title>SongToMIDI</title>", "<title>SongToMIDI window: navigation test</title>\n" + SEARCH + VIEWER)
    left = re.findall(r'<(?:script src|link rel="stylesheet")[^>]*>', html)
    assert not left, left
    return html


def main() -> int:
    out = ROOT / "dist" / "SongToMIDI-window-test.html"
    out.parent.mkdir(exist_ok=True)
    out.write_text(build(), encoding="utf-8")
    print(out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
