"""Build one HTML file that holds the SongToMIDI window with the example backend, for navigation tests in a browser.

    python tools/build_test_page.py            ->  dist/SongToMIDI-window-test.html

The file has the same markup, styles and script as the app (src/songtomidi/gui/static), with fonts and icons inlined
and tools/example-backend.js in place of the local server. Nothing in it downloads or saves anything.
"""
from __future__ import annotations

import base64
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "src" / "songtomidi" / "gui" / "static"


SEARCH = ('<meta name="claude:search" content="A working copy of the SongToMIDI desktop window with example data. '
          'Type a song name, choose settings, make a MIDI file and watch the instrument tracks appear, to test the '
          'navigation. Light and dark themes, large text and reduced motion are in Display. A song to MIDI converter, '
          'like a music transcription app.">')


def example_score() -> dict:
    """A short original arrangement in G major (96 BPM, 4/4), played with a little human timing, written as a score by
    the same code as the app (src/songtomidi/score.py). The test page shows it for every song."""
    import json

    import numpy as np

    sys.path.insert(0, str(ROOT / "src"))
    from songtomidi import score as sc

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
            voc += [[at(base + s), at(base + s + n) - 0.03, p + (1 if p == 65 else 0), 85] for s, n, p in melody[:8]]
            voc += [[at(base + 8), at(base + 12) - 0.03, 67, 85], [at(base + 12), at(base + 16) - 0.03, 66, 85]]
        drums.append([at(base + 15), at(base + 15) + 0.2, 49, 110])
    parts = [sc.PartIn("Vocals", "vocals", False, np.array(voc), 52), sc.PartIn("Guitar", "guitar", False, np.array(gtr), 25),
             sc.PartIn("Piano", "piano", False, np.array(pno), 0), sc.PartIn("Bass", "bass", False, np.array(bass), 33),
             sc.PartIn("Drums", "drums", True, np.array(drums))]
    view = sc.to_view(sc.build(parts, "Example", ""))
    return json.loads(json.dumps(view))


def example_yamaha() -> dict:
    """The Yamaha screen of the test page: the same data as the app sends (src/songtomidi/yamaha.py) for two keyboards. The
    example backend sets the beats and the bars for the length of each song."""
    import json

    import numpy as np

    sys.path.insert(0, str(ROOT / "src"))
    from songtomidi import yamaha

    names = [("Vocals · lead", "vocals", 52, ""), ("Vocals · backing", "vocals", 53, ""), ("Drums", "drums", 0, "Rhy2"),
             ("Bass", "bass", 33, "Bass"), ("Guitar · melody", "guitar", 27, "Phr1"), ("Guitar · chords", "guitar", 25, "Chd1"),
             ("Other", "other", 48, "Pad")]
    raw = {"title": "", "artist": "", "seconds": 0, "beats": [], "lines": [], "meter": 4, "compound": False, "sure": 0.98,
           "tempo": 96, "key": {"fifths": 1, "mode": "major", "name": "G major"}, "sections": [], "phrases": [], "chords": [], "places": [0.0],
           "tracks": [{"id": i, "name": n, "stem": s, "drums": s == "drums", "program": p, "part": part,
                       "notes": np.zeros((9, 4)).tolist()} for i, (n, s, p, part) in enumerate(names)]}
    volumes = {"Rhy2": 74, "Bass": 69, "Chd1": 78, "Phr1": 71, "Pad": 58}           # example values
    volumes = {p: {"auto": n, "now": n, "key": p} for p, n in volumes.items()}
    return json.loads(json.dumps({k: {**yamaha.view(raw, k), "volumes": volumes} for k in ("", "PSR-SX720")}))


def example_sounds() -> dict:
    """Every sound of the two keyboards, as the app sends them."""
    from songtomidi import yamaha

    return {k: yamaha.all_sounds(k) for k in ("", "PSR-SX720")}


def data_uri(path: Path, mime: str) -> str:
    return f"data:{mime};base64," + base64.b64encode(path.read_bytes()).decode()


def build() -> str:
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    tokens = (STATIC / "tokens.css").read_text(encoding="utf-8")
    tokens = tokens.replace('url("fonts/AtkinsonHyperlegibleNext-latin-wght.woff2")',
                            f'url("{data_uri(STATIC / "fonts" / "AtkinsonHyperlegibleNext-latin-wght.woff2", "font/woff2")}")')
    css = (STATIC / "app.css").read_text(encoding="utf-8")
    app = (STATIC / "app.js").read_text(encoding="utf-8")
    example = (ROOT / "tools" / "example-backend.js").read_text(encoding="utf-8")
    import json

    example = ("window.SONGTOMIDI_EXAMPLE_SCORE = " + json.dumps(example_score(), separators=(",", ":")) + ";\n"
               + "window.SONGTOMIDI_EXAMPLE_SOUNDS = " + json.dumps(example_sounds(), separators=(",", ":")) + ";\n"
               + "window.SONGTOMIDI_EXAMPLE_YAMAHA = " + json.dumps(example_yamaha(), separators=(",", ":")) + ";\n"
               + example)
    vexflow = (STATIC / "vexflow" / "vexflow.js").read_text(encoding="utf-8")
    score_js = (STATIC / "score.js").read_text(encoding="utf-8")

    html = html.replace('<link rel="icon" href="icon.svg" type="image/svg+xml">',
                        f'<link rel="icon" href="{data_uri(STATIC / "icon.svg", "image/svg+xml")}" type="image/svg+xml">')
    html = re.sub(r'<link rel="preload"[^>]*>\n', "", html)
    html = html.replace('<link rel="stylesheet" href="tokens.css">', f"<style>\n{tokens}\n</style>")
    html = html.replace('<link rel="stylesheet" href="app.css">', f"<style>\n{css}\n</style>")
    html = html.replace('<script src="vexflow/vexflow.js"></script>', f"<script>\n{vexflow}\n</script>")
    html = html.replace('<script src="score.js"></script>', f"<script>\n{score_js}\n</script>")
    html = html.replace('<script src="yamaha.js"></script>',
                        f'<script>\n{(STATIC / "yamaha.js").read_text(encoding="utf-8")}\n</script>')
    html = html.replace('<script src="app.js"></script>', f"<script>\n{example}\n</script>\n<script>\n{app}\n</script>")
    html = html.replace("<title>SongToMIDI</title>", "<title>SongToMIDI window: navigation test</title>\n" + SEARCH)
    for left in ('href="tokens.css"', 'href="app.css"', 'src="app.js"', 'src="score.js"', 'src="yamaha.js"', 'src="vexflow/vexflow.js"'):
        assert left not in html, left
    return html


def main() -> int:
    out = ROOT / "dist" / "SongToMIDI-window-test.html"
    out.parent.mkdir(exist_ok=True)
    out.write_text(build(), encoding="utf-8")
    print(out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
