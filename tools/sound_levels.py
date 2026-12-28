"""How loud each kind of General MIDI sound is: the numbers SOUNDS and KIT in balance.py.

    python tools/sound_levels.py FluidR3_GM.sf2 MuseScore_General_Lite.sf3 TimGM6mb.sf2

It needs FluidSynth, soundfile, mido and 1 GB on the disk for a moment. FluidSynth plays each sound of each set alone: 7 pitches, 5 lengths,
velocity 100. Do not use another player without a check: TinySoundFont, used up to 0.43, plays the pianos of these sets 6 dB softer, because it
reads the "attenuation" of a sound in another way than the players for which the sets were made (docs/EXPERTS.md, Levels of the style).
"""
from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path

import mido
import numpy as np
import soundfile as sf

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from songtomidi.balance import FAMILIES, KIT_FROM, LENGTHS, PITCHES, SOUNDS, weighting

RATE, TICKS, RING = 32000, 960, 0.4
KIT_TO, KIT_S = 88, 2.0
SILENT = -30.0                                                    # dB: a set has no samples of a bass for the highest notes
MIDDLE = [*range(24, 29), *range(40, 47), *range(56, 76)]        # guitars, strings, brass, saxophones and flutes: 0 dB is their middle


def measure(sound_set: str) -> tuple[np.ndarray, np.ndarray]:
    """(the energy in dB of each sound at each pitch and length, the energy of each drum sound)"""
    events, slots, at = [], [], 0.0

    def play(channel: int, note: int, held: float, until: float):
        nonlocal at
        on = at + 0.05
        events.extend([(on, mido.Message("note_on", channel=channel, note=note, velocity=100)),
                       (on + held, mido.Message("note_off", channel=channel, note=note)),
                       (on + until, mido.Message("control_change", channel=channel, control=120, value=0))])
        slots.append((on, until))
        at = on + until + 0.05

    for program in range(128):
        events.append((at, mido.Message("program_change", channel=0, program=program)))
        for pitch in PITCHES:
            for length in LENGTHS:
                play(0, pitch, length, length + RING)
    for note in range(KIT_FROM, KIT_TO):
        play(9, note, 0.1, KIT_S)
    mid, track, last = mido.MidiFile(ticks_per_beat=TICKS), mido.MidiTrack(), 0
    mid.tracks.append(track)
    for t, event in sorted(events, key=lambda e: e[0]):
        tick = round(t * 2 * TICKS)
        track.append(event.copy(time=tick - last))
        last = tick
    with tempfile.TemporaryDirectory() as folder:
        mid.save(f"{folder}/all.mid")
        subprocess.run(["fluidsynth", "-ni", "-q", "-R", "0", "-C", "0", "-g", "0.5", "-r", str(RATE), "-F", f"{folder}/all.wav", sound_set,
                        f"{folder}/all.mid"], check=True)
        out = []
        with sf.SoundFile(f"{folder}/all.wav") as f:
            for on, long in slots:
                f.seek(int(on * RATE))
                x = f.read(int(long * RATE), always_2d=True)
                size = 1 << int(np.ceil(np.log2(len(x))))
                w = weighting(size, RATE)
                out.append(sum(2 * float((np.abs(np.fft.rfft(c, size)) ** 2 * w).sum()) for c in x.T) / size / RATE)
    level = 10 * np.log10(np.maximum(out, 1e-9))
    n = 128 * len(PITCHES) * len(LENGTHS)
    sounds = level[:n].reshape(128, len(PITCHES), len(LENGTHS))
    middle = np.median(sounds[MIDDLE][:, 2:5, 2])
    return sounds - middle, level[n:] - middle


def main():
    sets = [measure(name) for name in sys.argv[1:]]
    for kind in SOUNDS:
        programs = [p for name, group in FAMILIES if name == kind for p in group if p < 104 or kind not in ("clean", "bells", "pad")]
        x = np.concatenate([sounds[programs] for sounds, _ in sets])
        x = np.where(x[:, :, 2:3] < SILENT, np.nan, x)
        level = np.convolve(np.pad(np.nanmedian(x[:, :, 2], 0), 1, mode="edge"), [0.25, 0.5, 0.25], "valid")      # one bad sample makes no step
        length = np.nanmedian((x - x[:, :, 2:3])[:, 1:6].reshape(-1, len(LENGTHS)), 0)
        print(f'    "{kind}": ({tuple(round(float(v), 1) for v in level)}, {tuple(round(float(v), 1) for v in length)}),')
    print("KIT =", tuple(int(v) for v in np.median([kit for _, kit in sets], 0).round()))


if __name__ == "__main__":
    main()
