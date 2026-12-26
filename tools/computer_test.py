"""The checks of an installed SongToMIDI on a test computer (.github/workflows/computers.yml).

    python tools/computer_test.py all fast [best]    all tests, and at the same time a song in each of these qualities; then the window
    python tools/computer_test.py make song.wav      a short song with drums, a bass and chords
    python tools/computer_test.py check <folder>     the MIDI file has the notes of this song, and few others
    python tools/computer_test.py window             the window opens, and its page runs
    python tools/computer_test.py log                the end of the program log (after a conversion that failed)
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.request
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RATE, BARS = 44100, 10
# These use the lock files of the program, which are in one folder of the user on Windows: not at the same time as a conversion
ALONE = ["tests/test_installer.py", "tests/test_window_robust.py"] if sys.platform == "win32" else []
CHORDS = [(43, (67, 71, 74)), (38, (66, 69, 74)), (40, (67, 71, 76)), (36, (67, 72, 76))]        # the bass note and the chord of each bar


def run_all(*qualities: str):
    """The first conversion mostly waits for the download of its models: the tests use the processor in that time."""
    env = {**os.environ, "PYTHONPATH": str(ROOT / "src"), "PYTHONUTF8": "1"}
    start, me = time.monotonic(), [sys.executable, str(Path(__file__))]
    clock = lambda what: print(f"{what}: {time.monotonic() - start:.0f} s after the start", flush=True)
    pytest = [sys.executable, "-m", "pytest", "-q"]
    later = [f"--ignore={name}" for name in ("tests/test_usb_mac.py", *ALONE)]
    with open("tests.txt", "w+", encoding="utf-8") as out:
        tests = subprocess.Popen([*pytest, "-n", "auto", *later], cwd=ROOT, env=env, stdout=out, stderr=subprocess.STDOUT)
        try:
            subprocess.run([*me, "make", "song.wav"], env=env, check=True)
            for quality in qualities:
                subprocess.run([sys.executable, "-m", "songtomidi.cli", "-y", "-q", quality, "-o", f"out-{quality}", "song.wav"], env=env, check=True)
                subprocess.run([*me, "check", f"out-{quality}"], env=env, check=True)
                clock(quality)
        except subprocess.CalledProcessError:
            subprocess.run([*me, "log"], env=env, check=False)
            raise
        finally:
            failed = tests.wait()
            out.seek(0)
            print(out.read())
            clock("the tests")
    if ALONE:
        failed |= subprocess.run([*pytest, *ALONE], cwd=ROOT, env=env).returncode
        clock("the tests that run alone")
    subprocess.run([*me, "window"], env=env, check=True)
    clock("the window")
    if failed:
        raise SystemExit("A test failed.")


def show_log(letters: int = 6000):
    """The end of the program log: the message on the screen does not tell the cause of a failure."""
    from songtomidi.settings import cache_dir

    log = cache_dir() / "songtomidi.log"
    print(log.read_text(encoding="utf-8", errors="replace")[-letters:] if log.exists() else "no log", flush=True)


def make(path: str):
    import numpy as np
    import soundfile as sf

    rng, beat = np.random.default_rng(1), 0.5
    out = np.zeros(int(RATE * (BARS * 4 * beat + 1)), np.float32)

    def add(at: float, sound):
        i = int(at * RATE)
        out[i:i + len(sound)] += sound[:len(out) - i]

    def tone(midi: int, seconds: float, partials: int, level: float):
        t, f = np.arange(int(seconds * RATE)) / RATE, 440 * 2 ** ((midi - 69) / 12)
        return level * np.exp(-3 * t) * np.minimum(1, t / 0.005) * sum(np.sin(2 * np.pi * f * k * t) / k for k in range(1, partials + 1))

    t = np.arange(int(0.2 * RATE)) / RATE
    kick, snare = 0.9 * np.sin(2 * np.pi * (50 * t + 6 * (1 - np.exp(-30 * t)))) * np.exp(-18 * t), 0.4 * rng.normal(0, 1, len(t)) * np.exp(-25 * t)
    for bar in range(BARS):
        root, chord = CHORDS[bar % 4]
        for b in range(4):
            at = (bar * 4 + b) * beat
            add(at, kick if b % 2 == 0 else snare)
            add(at, tone(root, 0.45, 6, 0.3))
        for p in chord:
            add(bar * 4 * beat, tone(p, 1.9, 4, 0.12))
    sf.write(path, out / np.abs(out).max() * 0.8, RATE)


def check(folder: str):
    import mido

    from songtomidi.settings import Settings, cache_dir

    log = (cache_dir() / "songtomidi.log").read_text(encoding="utf-8", errors="replace")
    print("the graphics part of an Apple chip:", Settings().data.get("graphics_part"))
    print("\n".join(line for line in log.splitlines() if "graphics" in line))
    (path,) = Path(folder).rglob("*.mid")
    tracks = {t.name: Counter(m.note for m in t if m.type == "note_on" and m.velocity > 0) for t in mido.MidiFile(path).tracks if t.name}
    print(path.name, {name: sum(notes.values()) for name, notes in tracks.items()})
    bars = [CHORDS[i % 4] for i in range(BARS)]
    drums = sum(sum(notes.values()) for name, notes in tracks.items() if "Drums" in name)
    pitched = sum((notes for name, notes in tracks.items() if "Drums" not in name), Counter())
    for what, song in (("bass", Counter(root for root, _ in bars for _ in range(4))), ("chords", Counter(p for _, chord in bars for p in chord))):
        found = (pitched & song).total() / song.total()
        print(f"{what}: {found:.0%} of the notes")
        assert found >= 0.8, f"the notes of the {what} are not there"
    assert 40 <= drums <= 80 and pitched.total() <= 90, "the MIDI file has notes that the song does not have"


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
        show_log(3000)
        process.terminate()


if __name__ == "__main__":
    {"all": run_all, "make": make, "check": check, "window": window, "log": show_log}[sys.argv[1]](*sys.argv[2:])
