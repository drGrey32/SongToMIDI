"""The volumes of a style: each song gives a style that is as loud as the last one, with its parts in balance, so that the
player does not have to correct the mixer of the keyboard.

* How loud a part is comes from its notes: their energy as the ear weights it (ITU-R BS.1770), for the kind of sound, the
  pitch, the length and the velocity. SOUNDS and KIT are the medians of three free General MIDI sound sets (TimGM6mb, FluidR3
  GM, MuseScore General), measured note by note. The sounds of a keyboard are other recordings: one sound can be some dB
  louder or softer than its kind. The level sliders of the style page are for that.
* Each part is equally loud (EACH) while it plays, in each section: no instrument is loud or quiet next to the others, also when
  the recording has it so (owner, 2026-12-26, two times). Beats in which a part is silent do not count (`playing`), as the gate of
  ITU-R BS.1770 does it: else an instrument with few notes gets too loud. A part never gets its volume from the other parts: an
  instrument that the user switches on or off changes no other one.
* Six parts together are UNDER_LEAD softer than a melody of the right hand at volume 100. In records, the lead voice is
  about 1 dB over the other instruments, and more for solo artists (Gerdes and Siedenburg 2023, "Lead-vocal level in
  recordings of popular music 1946-2020").
* The volume (controller 7) is the one that the part needs in its softest section, one time at the start. The expression (controller
  11) turns it down in the other sections. The velocities stay near one value (NOMINAL): so the result does not depend much on
  how a sound of the keyboard answers to velocity. Accents stay, at half their size.
"""
from __future__ import annotations

import functools
from itertools import pairwise

import numpy as np

PITCHES = (24, 36, 48, 60, 72, 84, 96)
LENGTHS = (0.12, 0.25, 0.5, 1.0, 2.0)
# kind of sound: (the energy in dB of a note of 0.5 s at each pitch of PITCHES, how it changes with each length of LENGTHS).
# Velocity 100 and volume 100; 0 dB is the middle of the guitars, strings, brass, saxophones and flutes.
SOUNDS = {
    "piano": ((-11.9, -11.7, -10.9, -9.6, -9.0, -9.6, -10.5), (-2.2, -0.9, 0, 0.5, 0.8)),
    "epiano": ((-9.4, -7.8, -6.4, -5.2, -3.7, -3.2, -3.9), (-4.8, -2.3, 0, 1.8, 3.1)),
    "clavi": ((-8.9, -8.3, -7.2, -5.5, -4.4, -4.2, -4.3), (-3.7, -1.4, 0, 1.3, 1.7)),
    "bells": ((-4.7, -4.1, -3.9, -3.9, -4.4, -4.9, -4.8), (-0.8, -0.3, 0, 0.1, 0.1)),
    "organ": ((-5.2, -3.3, -1.6, -0.9, -0.1, 1.2, 2.1), (-6.0, -2.9, 0, 3.0, 6.0)),
    "accordion": ((-11.5, -8.4, -6.1, -5.2, -4.2, -2.8, -2.2), (-6.2, -2.8, 0, 2.6, 5.3)),
    "nylon": ((-0.6, 0.3, 0.5, -0.2, -1.2, -3.2, -5.2), (-2.6, -1.1, 0, 0.4, 0.5)),
    "steel": ((-5.4, -4.6, -4.2, -4.5, -4.1, -4.1, -5.1), (-2.4, -0.9, 0, 0.5, 0.6)),
    "clean": ((0.2, 0.8, 0.9, 0.7, 0.8, -0.2, -2.6), (-3.8, -1.8, 0, 1.1, 1.5)),
    "drive": ((-7.2, -6.2, -4.3, -2.4, -1.3, -1.4, -2.1), (-6.6, -3.0, 0, 2.6, 5.1)),
    "bass": ((1.8, 2.7, 3.3, 3.0, 2.2, 1.4, 0.6), (-3.5, -1.5, 0, 1.1, 2.1)),
    "synthbass": ((1.1, 2.3, 2.3, 1.0, -0.6, -2.4, -3.2), (-2.5, -1.1, 0, 0.7, 1.1)),
    "strings": ((-5.6, -4.1, -2.4, -1.7, -2.0, -1.5, -0.1), (-6.9, -3.1, 0, 2.9, 5.7)),
    "voice": ((-10.2, -6.5, -3.3, -2.1, -1.7, -0.4, 1.4), (-5.8, -2.9, 0, 2.7, 5.6)),
    "brass": ((-1.5, -0.4, 0.6, 1.8, 3.0, 3.6, 3.9), (-5.9, -2.8, 0, 2.8, 5.8)),
    "sax": ((-0.4, 0.2, 0.4, 1.1, 2.9, 4.5, 4.7), (-5.6, -2.7, 0, 2.8, 5.6)),
    "wind": ((-9.6, -5.3, -1.6, 0.2, 1.6, 3.3, 5.2), (-7.8, -3.6, 0, 3.2, 6.3)),
    "lead": ((-2.2, -0.6, 1.3, 2.1, 2.4, 3.3, 4.4), (-5.0, -2.4, 0, 2.3, 5.0)),
    "pad": ((-5.0, -3.0, -0.6, 0.2, -0.2, -0.3, -0.2), (-3.9, -2.0, 0, 2.1, 4.3)),
}
KIT_FROM = 27                  # the drum sounds from this note on: the energy of one hit in dB
KIT = (-17, -5, -16, -15, -8, -24, -16, -6, -4, -4, -11, -1, -2, -3, -1, -17, 0, -18, -2, -13, -1, -1, -7, -3, -19, -11, -19, 0,
       -11, -9, -11, 3, -19, -11, -9, -13, -8, -6, -2, -4, -12, -14, -2, -5, -3, -1, -8, -8, -3, -5, -5, -3, 0, -5, -1, -5, 0, 9,
       -11, -5, 0)

LEAD = 0.0                     # a melody of the right hand at volume 100: the middle of the sounds above, C4 to C6, velocity 90
UNDER_LEAD = 1.0               # dB: six parts together are this much softer
EACH = LEAD - UNDER_LEAD - 7.8 # dB: how loud each part is while it plays
NOMINAL = 90                   # the middle velocity of each part
ACCENTS = 0.5                  # the part of an accent that stays (in dB)...
FILL_OVER = 3.0                # dB: how much louder than in the Mains the drums can be in a fill, an intro, a break or an ending
KIT_ACCENTS = 1.0              # ... in a drum kit, where the velocities are the balance between its sounds
VELOCITY = (45, 118)
EVEN, EVEN_MOST = 0.75, 6.0    # dB: the bars of a Main are this much louder or softer than its middle at most; a bar changes no more than this
GATE = 10.0                    # dB: a beat this much under the mean of a part is a pause


def _db(x) -> np.ndarray:
    return 10 * np.log10(np.maximum(x, 1e-12))


def _sum_db(values) -> float:
    return float(_db(np.sum(10 ** (np.asarray(list(values), np.float64) / 10))))


# ---- how loud notes are ------------------------------------------------------------------------------------------------

def energy(kind: str, pitch, seconds, velocity) -> np.ndarray:
    """The energy of each note in dB at volume 100. kind: a name in SOUNDS, or "kit"."""
    pitch, velocity = np.asarray(pitch, np.float64), np.asarray(velocity, np.float64)
    if kind == "kit":
        at = np.clip(pitch.astype(int) - KIT_FROM, 0, len(KIT) - 1)
        base = np.asarray(KIT, np.float64)[at]
    else:
        level, length = SOUNDS[kind]
        base = np.interp(pitch, PITCHES, level) + np.interp(np.log(np.maximum(seconds, 0.03)), np.log(LENGTHS), length)
    return base + 40 * np.log10(np.maximum(velocity, 1) / 100)


def loudness(kind: str, notes, seconds: float, beat_s: float) -> float:
    """How loud notes (start, end, pitch, velocity) are together over this time: dB, volume 100. beat_s: the length of one
    unit of start and end in seconds."""
    x = np.asarray(notes, np.float64).reshape(-1, 4)
    if not len(x) or seconds <= 0:
        return -120.0
    return _sum_db(energy(kind, x[:, 2], (x[:, 1] - x[:, 0]) * beat_s, x[:, 3])) - 10 * np.log10(seconds)


def playing(kind: str, sections: list[tuple[np.ndarray, float]], beat_s: float) -> float:
    """How loud a part is while it plays (dB, volume 100): the mean of its beats, without the pauses. sections: [(notes, length in beats)]."""
    beats = []
    for notes, length in sections:
        row = np.zeros(max(1, int(np.ceil(length))))
        power = 10 ** (energy(kind, notes[:, 2], (notes[:, 1] - notes[:, 0]) * beat_s, notes[:, 3]) / 10)
        for (a, b), p in zip(notes[:, :2], power):               # the energy of a note is spread over the beats in which it sounds
            at = np.arange(max(0, int(a)), min(len(row), max(int(np.ceil(b)), int(a) + 1)))
            part = np.minimum(at + 1, b) - np.maximum(at, a)
            row[at] += p * part / part.sum() if len(at) and part.sum() > 0 else 0.0
        beats.append(row / beat_s)
    x = np.concatenate(beats) if beats else np.zeros(0)
    x = x[x > 0]
    return float(_db(np.mean(x[_db(x) >= _db(np.mean(x)) - GATE]))) if len(x) else -120.0


@functools.lru_cache(6)
def weighting(n: int, rate: int) -> np.ndarray:
    """The K-weighting of ITU-R BS.1770 as a power gain for each bin of a real FFT of n samples."""
    z = np.exp(-2j * np.pi * np.fft.rfftfreq(n))
    out = np.ones(len(z), complex)
    k, q, top = np.tan(np.pi * 1681.974450955533 / rate), 0.7071752369554196, 10 ** (3.999843853973347 / 20)
    mid, a0 = top ** 0.4996667741545416, 1 + k / q + k * k
    out *= ((top + mid * k / q + k * k) + 2 * (k * k - top) * z + (top - mid * k / q + k * k) * z * z) / a0 \
        / (1 + 2 * (k * k - 1) / a0 * z + (1 - k / q + k * k) / a0 * z * z)
    k, q = np.tan(np.pi * 38.13547087602444 / rate), 0.5003270373238773
    a0 = 1 + k / q + k * k
    out *= (1 - 2 * z + z * z) / (1 + 2 * (k * k - 1) / a0 * z + (1 - k / q + k * k) / a0 * z * z)
    return np.abs(out) ** 2


def measure(x: np.ndarray, rate: int) -> float:
    """How loud a sound is (dB, K-weighting)."""
    if not len(x):
        return -120.0
    size = 1 << int(np.ceil(np.log2(len(x))))
    return float(_db(2 * float((np.abs(np.fft.rfft(x, size)) ** 2 * weighting(size, rate)).sum()) / size / len(x)))


def heard(paths: dict[str, str], times) -> dict[str, list[float]]:
    """How loud each instrument track of the recording is in each bar: {track: [dB]}. times: s, the bar lines."""
    from concurrent.futures import ThreadPoolExecutor

    import soundfile as sf

    def measured(path: str) -> list[float]:
        with sf.SoundFile(path) as f:
            row = []
            for a, b in pairwise(times):
                first, n = int(round(a * f.samplerate)), max(1, int(round((b - a) * f.samplerate)))
                f.seek(min(max(0, first), f.frames))
                x = f.read(max(0, min(n, n + first)), dtype="float32", always_2d=True)       # bar 1 can start before 0 s
                size = 1 << int(np.ceil(np.log2(n)))
                w = weighting(size, f.samplerate)
                power = sum(float((np.abs(np.fft.rfft(c, size)) ** 2 * w).sum()) for c in x.T) if len(x) else 0.0
                row.append(round(float(_db(2 * power / size / n)), 1))
            return row

    with ThreadPoolExecutor(3) as pool:
        return dict(zip(paths, pool.map(measured, paths.values())))


# ---- the volumes and velocities of a style --------------------------------------------------------------------------------

def velocities(v: np.ndarray, accents: float, usual: float) -> np.ndarray:
    """The velocities of a part in one section: near NOMINAL, with a part of the accents. usual: the middle of its velocities"""
    return np.clip(NOMINAL * (np.maximum(v, 1) / max(usual, 1)) ** accents, *VELOCITY)


def _softer_roll(notes: np.ndarray, beats: float, most: float, beat_s: float) -> float:
    """A fill that is louder than `most` dB: the hits of its second half get softer. The groove before them goes on. -> how loud it is"""
    late, now = notes[:, 0] >= beats / 2 - 0.05, playing("kit", [(notes, beats)], beat_s)
    while late.any() and notes[late, 3].max() > VELOCITY[0] and now > most:
        notes[late, 3] = np.maximum(notes[late, 3] * 0.95, VELOCITY[0])
        now = playing("kit", [(notes, beats)], beat_s)
    return now


def level(sections: list[dict], kinds: dict[str, str], beat_s: float) -> dict[str, int]:
    """Sets the velocities in `sections` and "expression" (controller 11: {part: 1 to 127}), and gives the volume (controller 7) of each part.
    sections: [{"name", "beats", "notes": {part: array of (start, end, pitch, velocity)}}], start and end in beats of beat_s;
    the arrays are changed. A section with the name "" (bars of the song that are in no section) does not count for the volume.
    kinds: the kind of sound of each part (a name in SOUNDS or "kit")."""
    out = {}
    for s in sections:
        s["expression"] = {}
    for p, kind in kinds.items():
        rows = [s for s in sections if len(s["notes"].get(p, ()))]
        groove = {"Fill" + s["name"][4:]: float(np.median(s["notes"][p][:, 3])) for s in rows if s["name"].startswith("Main") and kind == "kit"}
        for s in rows:
            v = s["notes"][p][:, 3]
            s["notes"][p][:, 3] = velocities(v, KIT_ACCENTS if kind == "kit" else ACCENTS, groove.get(s["name"], float(np.median(v))))
        need = [EACH - playing(kind, [(s["notes"][p], s["beats"])], beat_s) for s in rows]
        mains = {s["name"][-1]: x for s, x in zip(rows, need) if s["name"].startswith("Main")}
        # a fill goes from its Main to its Main: the same volume, and busy drums are louder in it, as in the song, but not more than FILL_OVER: next
        # to a quiet Main, a roll of the snare would jump out. "short": a break, one bar of
        # drums before the style and the last chord alone have the volume of the Mains too: a few hits are no reason to turn an instrument up
        middle = float(np.median(list(mains.values()))) if mains else None
        for i, s in enumerate(rows if mains else ()):
            own = mains.get(s["name"][-1]) if s["name"].startswith("Fill") else None
            if own is not None:
                need[i] = own
                if kind == "kit":
                    now = _softer_roll(s["notes"][p], s["beats"], EACH - own + FILL_OVER, beat_s)
                    need[i] = min(own, EACH - now + FILL_OVER)
            elif s.get("short"):
                need[i] = min(middle, need[i] + FILL_OVER) if kind == "kit" else middle
            elif kind == "kit" and s["name"] and not s["name"].startswith("Main"):      # a few hits of a hi-hat in an intro are quiet in the song too
                need[i] = min(need[i], max(mains.values()) + FILL_OVER)
        most = max((x for s, x in zip(rows, need) if s["name"]), default=None)
        if most is None:
            continue
        out[p] = int(np.clip(round(100 * 10 ** (most / 40)), 1, 127))
        for s, x in zip(rows, need):
            more = x - 40 * np.log10(out[p] / 100)
            s["expression"][p] = int(np.clip(round(127 * 10 ** (min(0.0, more) / 40)), 1, 127))
            if more > 0.1:                                       # the volume is at its end: the velocities do the rest
                s["notes"][p][:, 3] = np.clip(s["notes"][p][:, 3] * 10 ** (more / 40), *VELOCITY)
    return out


def even(section: dict, volume: dict[str, int], kinds: dict[str, str], meter: int, beat_s: float):
    """The bars of a Main are equally loud: it plays again and again, and a bar that is softer or louder would come back in each round (owner,
    2026-12-28: "can one part be quiet in the beginning then gets more busy at the end and gets quieter again when it loops"). The velocities of
    all instruments in a bar change together, so they stay in balance. section: after `level`; volume: its result. Changes the velocities."""
    edges = np.arange(int(section["beats"] // meter) + 1) * meter
    for _ in range(3):                                           # a long note sounds in two bars
        bars = np.zeros(len(edges) - 1)
        for p, x in section["notes"].items():
            if len(x):
                gain = 40 * np.log10(volume[p] / 100 * section["expression"][p] / 127)
                power = 10 ** ((energy(kinds[p], x[:, 2], (x[:, 1] - x[:, 0]) * beat_s, x[:, 3]) + gain) / 10)
                inside = np.clip(np.minimum(x[:, 1:2], edges[1:]) - np.maximum(x[:, :1], edges[:-1]), 0, None)
                bars += (power[:, None] * inside / np.maximum(x[:, 1:2] - x[:, :1], 1e-6)).sum(0)
        loud = _db(bars)
        away = loud - np.median(loud)
        more = np.clip(np.clip(away, -EVEN, EVEN) - away, -EVEN_MOST, EVEN_MOST)
        if not more.any():
            return
        for x in section["notes"].values():
            bar = np.clip(np.searchsorted(edges, x[:, 0] + 0.05, "right") - 1, 0, len(more) - 1)
            x[:, 3] = np.clip(x[:, 3] * 10 ** (more[bar] / 40), *VELOCITY)
