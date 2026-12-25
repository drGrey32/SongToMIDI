"""How loud are the sounds of a real keyboard? One time for each model:

    python tools/keyboard_volumes.py make "volume test.mid" [keyboard]      a song that plays the best sound of each kind (keyboards.py)
    python tools/keyboard_volumes.py read recording.wav [keyboard]          the loudness of each sound, next to its kind (balance.SOUNDS)

Play the song on the keyboard with all volumes at their standard value, and record the sound of the keyboard as a WAV or FLAC file.
The silence before the song and the level of the recording do not matter: `read` finds the start, and only the differences count.
"""
from __future__ import annotations

import io
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from songtomidi import balance, keyboards, library, yamaha  # noqa: E402

START, NOTE, STEP, HIT = 3.0, 0.5, 0.95, 0.55        # s: the first sound, its length, from sound to sound, from hit to hit
VELOCITY = 90
HITS = (36, 38, 42, 46, 47, 49)
EARLY = 1.8                                          # s: the keyboard gets the number of a sound this long before it plays
RATE = 200                                           # steps in a second, to find the start of the song


def events(keyboard: str = "PSR-SX720") -> list[dict]:
    """Each note of the test song: {"key", "kind", "sound", "pitch", "at", "drums"}."""
    out, t = [], START
    best = {kind: rows[0] for kind, rows in keyboards.by_kind(keyboard).items()}
    for kind, (_, msb, lsb, program, _) in best.items():
        if not library.index()[kind].get("kit"):
            family = yamaha.family(library.index()[kind]["program"])
            out.append({"key": f"{msb}/{lsb}/{program}", "kind": family, "sound": (msb, lsb, program - 1), "drums": False,
                        "pitch": 36 if "bass" in family else 60, "at": t})
            t += STEP
    for kind, (_, msb, lsb, program, _) in best.items():
        for pitch in HITS if library.index()[kind].get("kit") else ():
            out.append({"key": f"{msb}/{lsb}/{program}", "kind": "kit", "sound": (msb, lsb, program - 1), "drums": True, "pitch": pitch, "at": t})
            t += HIT
    return out


def make(keyboard: str = "PSR-SX720") -> bytes:
    import mido

    mid = mido.MidiFile(type=0, ticks_per_beat=480)
    tick = lambda s: int(round(s * 960))  # noqa: E731                 (120 BPM)
    rows = [(0, 0, mido.MetaMessage("track_name", name="SongToMIDI volume test")), (0, 0, mido.MetaMessage("set_tempo", tempo=500000)),
            (0, 0, mido.Message("sysex", data=[0x43, 0x10, 0x4C, 0x00, 0x00, 0x7E, 0x00]))]
    # the channels take turns, so that each one has the time to change its sound: 1 to 8 for notes, 10 for the kits
    for i, e in enumerate(events(keyboard)):
        ch = 9 if e["drums"] else i % 8
        if not e["drums"] or e["pitch"] == HITS[0]:
            msb, lsb, program = e["sound"]
            before = max(0.5, e["at"] - (0.3 if e["drums"] else EARLY))
            for k, m in enumerate([mido.Message("control_change", channel=ch, control=c, value=v)
                                   for c, v in ((0, msb), (32, lsb), (7, 100), (11, 127), (91, 0), (93, 0), (94, 0))]):
                rows.append((tick(before), 1 + k, m))
            rows.append((tick(before), 3, mido.Message("program_change", channel=ch, program=program)))
        rows.append((tick(e["at"]), 20, mido.Message("note_on", channel=ch, note=e["pitch"], velocity=VELOCITY)))
        rows.append((tick(e["at"] + (0.1 if e["drums"] else NOTE)), 0, mido.Message("note_off", channel=ch, note=e["pitch"], velocity=64)))
    track, now = mido.MidiTrack(), 0
    for t, _, m in sorted(rows, key=lambda r: r[:2]):
        track.append(m.copy(time=t - now))
        now = t
    track.append(mido.MetaMessage("end_of_track", time=960))
    mid.tracks.append(track)
    out = io.BytesIO()
    mid.save(file=out)
    return out.getvalue()


def start_of(x: np.ndarray, rate: int, rows: list[dict]) -> float:
    """How much later the song starts in the recording (s): there, the most notes start at a rise of the sound."""
    step = rate // RATE
    level = np.sqrt(np.mean(np.square(x[: len(x) // step * step].mean(1)).reshape(-1, step), 1))
    rise = np.maximum(np.diff(np.log(level + 1e-5 + level.max() * 1e-3), prepend=0), 0)
    want = np.zeros(int((rows[-1]["at"] + 2) * RATE))
    for e in rows:
        want[int(round(e["at"] * RATE))] = 1
    size = 1 << int(np.ceil(np.log2(len(rise) + len(want))))
    fit = np.fft.irfft(np.fft.rfft(rise, size) * np.conj(np.fft.rfft(np.convolve(want, [0.5, 1, 1, 0.5], "same"), size)), size)
    k = int(np.argmax(fit))
    return (k - size if k > size // 2 else k) / RATE


def read(path: str, keyboard: str = "PSR-SX720") -> dict[str, float]:
    """{sound: dB louder than balance.SOUNDS says}, all sounds together 0 dB."""
    import soundfile as sf

    x, rate = sf.read(path, dtype="float32", always_2d=True)
    rows = events(keyboard)
    late = start_of(x, rate, rows)
    if not -START < late < len(x) / rate - rows[-1]["at"]:
        raise SystemExit("The recording does not have the whole test song.")
    found: dict[str, list[float]] = {}
    for e in rows:
        a = int((e["at"] + late - 0.01) * rate)
        part = x[max(0, a): a + int((HIT if e["drums"] else STEP - 0.05) * rate)]
        size = 1 << int(np.ceil(np.log2(len(part))))
        w = balance.weighting(size, rate)
        power = sum(float((np.abs(np.fft.rfft(part[:, c], size)) ** 2 * w).sum()) for c in range(part.shape[1])) * 2 / size / rate
        known = float(balance.energy(e["kind"], e["pitch"], NOTE, VELOCITY))
        found.setdefault(e["key"], []).append(10 * np.log10(max(power, 1e-12)) - known)
    each = {k: float(np.mean(v)) for k, v in found.items()}
    middle = float(np.median(list(each.values())))
    return {k: round(v - middle, 1) for k, v in each.items()}


if __name__ == "__main__":
    if len(sys.argv) not in (3, 4) or sys.argv[1] not in ("make", "read"):
        raise SystemExit(__doc__)
    model = sys.argv[3] if len(sys.argv) > 3 else "PSR-SX720"
    if sys.argv[1] == "make":
        Path(sys.argv[2]).write_bytes(make(model))
        print(f"{len(events(model))} notes, {events(model)[-1]['at'] + 2:.0f} s")
    else:
        print(json.dumps(read(sys.argv[2], model), indent=1))
