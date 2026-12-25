"""The checks of an installed SongToMIDI on a test computer (.github/workflows/computers.yml).

    python tools/computer_test.py make song.wav      a short song with drums, a bass and chords
    python tools/computer_test.py check <folder>     the MIDI file of this song has these instruments
    python tools/computer_test.py window             the window opens, and its page runs
"""
from __future__ import annotations

import json
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RATE = 44100


def make(path: str):
    import numpy as np
    import soundfile as sf

    rng, beat, bars = np.random.default_rng(1), 0.5, 10
    out = np.zeros(int(RATE * (bars * 4 * beat + 1)), np.float32)

    def add(at: float, sound):
        i = int(at * RATE)
        out[i:i + len(sound)] += sound[:len(out) - i]

    def tone(midi: int, seconds: float, partials: int, level: float):
        t, f = np.arange(int(seconds * RATE)) / RATE, 440 * 2 ** ((midi - 69) / 12)
        return level * np.exp(-3 * t) * np.minimum(1, t / 0.005) * sum(np.sin(2 * np.pi * f * k * t) / k for k in range(1, partials + 1))

    t = np.arange(int(0.2 * RATE)) / RATE
    kick, snare = 0.9 * np.sin(2 * np.pi * (50 * t + 6 * (1 - np.exp(-30 * t)))) * np.exp(-18 * t), 0.4 * rng.normal(0, 1, len(t)) * np.exp(-25 * t)
    for bar in range(bars):
        root, chord = [(43, (67, 71, 74)), (38, (66, 69, 74)), (40, (67, 71, 76)), (36, (67, 72, 76))][bar % 4]
        for b in range(4):
            at = (bar * 4 + b) * beat
            add(at, kick if b % 2 == 0 else snare)
            add(at, tone(root, 0.45, 6, 0.3))
        for p in chord:
            add(bar * 4 * beat, tone(p, 1.9, 4, 0.12))
    sf.write(path, out / np.abs(out).max() * 0.8, RATE)


def check(folder: str):
    import mido

    (path,) = Path(folder).rglob("*.mid")
    tracks = {t.name: sum(m.type == "note_on" and m.velocity > 0 for m in t) for t in mido.MidiFile(path).tracks if t.name}
    print(path.name, tracks)
    assert sum(tracks.values()) > 60 and any("Drums" in n for n in tracks) and any("Bass" in n for n in tracks), "the MIDI file is not complete"


def window():
    """Start SongToMIDI as the icon does. The page of the window runs when it told the program its name (/api/hello): the answer to a ping with
    another name then says that this other page is not the newest one."""
    from songtomidi.settings import cache_dir

    marker = cache_dir() / "window.json"
    process = subprocess.Popen([sys.executable, str(ROOT / "start.pyw")])
    try:
        end = time.monotonic() + 120
        while time.monotonic() < end:
            time.sleep(1)
            assert process.poll() is None, "SongToMIDI ended"
            try:
                info = json.loads(marker.read_text(encoding="utf-8"))
                ask = urllib.request.Request(info["url"].split("/?")[0] + "/api/ping", json.dumps({"page": "test"}).encode(),
                                             {"X-SongToMIDI": info["token"], "Content-Type": "application/json"})
                with urllib.request.urlopen(ask, timeout=5) as r:
                    if not json.load(r)["current"]:
                        print("the window is open, and its page runs")
                        return
            except (OSError, ValueError, KeyError):
                continue
        raise SystemExit("The page of the window did not start.")
    finally:
        log = cache_dir() / "songtomidi.log"
        print(log.read_text(encoding="utf-8", errors="replace")[-3000:] if log.exists() else "no log")
        process.terminate()


if __name__ == "__main__":
    {"make": make, "check": check, "window": window}[sys.argv[1]](*sys.argv[2:])
