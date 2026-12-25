"""The volumes of a style: each song gives a style that is as loud as the last one, with its parts in balance, so that the
player does not have to correct the mixer of the keyboard.

* How loud a part is comes from its notes: their energy as the ear weights it (ITU-R BS.1770), for the kind of sound, the
  pitch, the length and the velocity. SOUNDS and KIT are the medians of three free General MIDI sound sets (TimGM6mb, FluidR3
  GM, MuseScore General), measured note by note. The sounds of a keyboard are other recordings: one sound can be some dB
  louder or softer than its kind. For that, the user can type the volume that the keyboard's mixer shows, and SongToMIDI
  keeps the difference for this sound (`trims`).
* How loud a part must be: the balance of the recording (`heard`), but not further from the balance of a usual mix than
  such mixes are from each other. Usual mix: drums, bass and the other instruments of 62 pop and rock songs (Ward et al. 2017,
  "Estimating the loudness balance of musical mixtures using audio source separation"): the mean and the standard deviation.
* All parts together are UNDER_LEAD softer than a melody of the right hand at volume 100. In records, the lead voice is
  about 1 dB over the other instruments, and more for solo artists (Gerdes and Siedenburg 2023, "Lead-vocal level in
  recordings of popular music 1946-2020").
* The volume (controller 7) sets the balance, one time at the start. The velocities stay near one value (NOMINAL): so the
  result does not depend much on how a sound of the keyboard answers to velocity. Accents stay, at half their size; a quiet
  verse stays softer than a loud chorus, but only so much that a change of section is not a change of volume.
"""
from __future__ import annotations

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
UNDER_LEAD = 1.0               # dB: the whole style is this much softer
NOMINAL = 90                   # the middle velocity of each part
ACCENTS = 0.5                  # the part of an accent that stays (in dB)...
KIT_ACCENTS = 1.0              # ... in a drum kit, where the velocities are the balance between its sounds
VELOCITY = (45, 118)

# dB under the voice in a usual mix, and the standard deviation between the songs (Ward et al. 2017)
USUAL = {"drums": (-2.9, 2.5), "bass": (-4.5, 3.0), "other": (-1.4, 1.9)}
# parts that share one of these groups: dB next to each other in a usual style, and how far a song can move them
SHARE = {"Rhy1": -6.0, "Rhy2": 0.0, "Chd1": 0.0, "Chd2": -1.0, "Pad": -4.0, "Phr1": -1.0, "Phr2": -2.0}
SHARE_MOVES = 4.0
# how much softer or louder than the Main sections a section can be (dB)
MAIN_RANGE, OTHER_RANGE = (-1.5, 1.0), (-4.0, 1.0)


def group(part: str) -> str:
    return "drums" if part in ("Rhy1", "Rhy2") else "bass" if part == "Bass" else "other"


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
    import soundfile as sf

    out = {}
    for stem, path in paths.items():
        with sf.SoundFile(path) as f:
            row, known = [], {}
            for a, b in pairwise(times):
                first, n = int(round(a * f.samplerate)), max(1, int(round((b - a) * f.samplerate)))
                f.seek(min(max(0, first), f.frames))
                x = f.read(max(0, min(n, n + first)), dtype="float32", always_2d=True)       # bar 1 can start before 0 s
                size = 1 << int(np.ceil(np.log2(n)))
                w = known.setdefault(size, None)
                if w is None:
                    w = known[size] = weighting(size, f.samplerate).astype(np.float32)
                power = sum(float((np.abs(np.fft.rfft(c, size)) ** 2 * w).sum()) for c in x.T) if len(x) else 0.0
                row.append(round(float(_db(2 * power / size / n)), 1))
            out[stem] = row
    return out


# ---- the volumes and velocities of a style --------------------------------------------------------------------------------

def velocities(v: np.ndarray, middle: float, everywhere: float, accents: float) -> np.ndarray:
    """The velocities of a part in one section: near NOMINAL, with a part of the accents and of the change of this section.
    middle, everywhere: the middle velocity of the part in this section and in all sections."""
    db = lambda x: 40 * np.log10(np.maximum(x, 1))
    out = accents * (db(v) - db(middle)) + np.clip(ACCENTS * (db(middle) - db(everywhere)), -2, 1)
    return np.clip(NOMINAL * 10 ** (out / 40), *VELOCITY)


def targets(shares: dict[str, float | None]) -> dict[str, float]:
    """How loud each part must be (dB, all parts together LEAD - UNDER_LEAD). shares: {part: dB in the recording, or None}."""
    groups: dict[str, list[str]] = {}
    for part in shares:
        groups.setdefault(group(part), []).append(part)
    known = {g: _sum_db(shares[p] for p in ps) for g, ps in groups.items() if all(shares[p] is not None for p in ps)}
    usual = {g: USUAL[g][0] for g in groups}
    want = dict(usual)
    if len(known) == len(groups) > 1:
        # the same total for the song and the usual mix of these groups; then only their balance is different
        song = {g: v - _sum_db(known.values()) + _sum_db(usual.values()) for g, v in known.items()}
        want = {g: usual[g] + float(np.clip(song[g] - usual[g], -USUAL[g][1], USUAL[g][1])) for g in groups}
    out = {}
    for g, ps in groups.items():
        own = {p: SHARE.get(p, 0.0) for p in ps}
        if len(ps) > 1 and g in known:
            total, mine = _sum_db(own.values()), {}
            for p in ps:
                here = shares[p] - known[g] + total
                mine[p] = own[p] + float(np.clip(here - own[p], -SHARE_MOVES, SHARE_MOVES))
            own = mine
        total = _sum_db(own.values())
        out.update({p: want[g] + v - total for p, v in own.items()})
    move = LEAD - UNDER_LEAD - _sum_db(out.values()) if out else 0.0
    return {p: v + move for p, v in out.items()}


def level(sections: list[dict], kinds: dict[str, str], shares: dict[str, float | None], beat_s: float, others=()) -> dict[str, int]:
    """Sets the velocities in `sections` and gives the volume (controller 7) of each part. others: pieces that get their velocities in the
    same way, but do not count: the bars of the song that are in no section.
    sections: [{"name", "seconds", "notes": {part: array of (start, end, pitch, velocity)}}], start and end in beats of beat_s;
    the arrays are changed. kinds: the kind of sound of each part (a name in SOUNDS or "kit")."""
    plays = lambda s, p: len(s["notes"].get(p, ())) > 0
    parts = [p for p in kinds if any(plays(s, p) for s in sections)]
    if not parts:
        return {}
    for p in parts:
        rows = [s["notes"][p] for s in sections if plays(s, p)]
        everywhere = float(np.median(np.concatenate([r[:, 3] for r in rows])))
        for r in rows + [s["notes"][p] for s in others if plays(s, p)]:
            r[:, 3] = velocities(r[:, 3], float(np.median(r[:, 3])), everywhere, KIT_ACCENTS if kinds[p] == "kit" else ACCENTS)

    def mean(where, use, gain) -> float:             # the parts `use` together, over the sections where one of them plays
        time = sum(s["seconds"] for s in where if any(plays(s, p) for p in use))
        if not time:
            return -120.0
        return _sum_db(loudness(kinds[p], s["notes"][p], s["seconds"], beat_s) + gain.get(p, 0.0) + 10 * np.log10(s["seconds"])
                       for s in where for p in use if plays(s, p)) - 10 * np.log10(time)

    main = [s for s in sections if s["name"].startswith("Main") and s["notes"]] or sections
    want = targets({p: shares.get(p) for p in parts})
    gain = {p: want[p] - mean(main if any(plays(s, p) for s in main) else sections, [p], {}) for p in parts}
    # each section next to the Main sections: too soft or too loud is corrected with its velocities
    middle = mean(main, parts, gain)
    for s in sections:
        here = mean([s], parts, gain) - middle
        move = float(np.clip(here, *(MAIN_RANGE if s["name"].startswith("Main") else OTHER_RANGE))) - here
        for x in s["notes"].values() if abs(move) > 0.1 else ():
            x[:, 3] = np.clip(x[:, 3] * 10 ** (move / 40), *VELOCITY)
    move = LEAD - UNDER_LEAD - mean(main, parts, gain)
    return {p: int(np.clip(round(100 * 10 ** ((g + move) / 40)), 1, 127)) for p, g in gain.items()}
