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

    html = html.replace('<link rel="icon" href="icon.svg" type="image/svg+xml">',
                        f'<link rel="icon" href="{data_uri(STATIC / "icon.svg", "image/svg+xml")}" type="image/svg+xml">')
    html = re.sub(r'<link rel="preload"[^>]*>\n', "", html)
    html = html.replace('<link rel="stylesheet" href="tokens.css">', f"<style>\n{tokens}\n</style>")
    html = html.replace('<link rel="stylesheet" href="app.css">', f"<style>\n{css}\n</style>")
    html = html.replace('<script src="app.js"></script>', f"<script>\n{example}\n</script>\n<script>\n{app}\n</script>")
    html = html.replace("<title>SongToMIDI</title>", "<title>SongToMIDI window: navigation test</title>\n" + SEARCH)
    for left in ('href="tokens.css"', 'href="app.css"', 'src="app.js"'):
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
