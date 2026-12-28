"""The volumes of a style: each song gives a style that is as loud as the last one, with its parts in balance, so that the
player does not have to correct the mixer of the keyboard.

* How loud a part is comes from its notes: their energy as the ear weights it (ITU-R BS.1770), for the kind of sound, the
  pitch, the length and the velocity. SOUNDS and KIT are the medians of three free General MIDI sound sets (TimGM6mb, FluidR3
  GM, MuseScore General), measured note by note (tools/sound_levels.py). The sounds of a keyboard are other recordings: one sound can be some
  dB louder or softer than its kind. The level sliders of the style page are for that.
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
import io
import logging
from itertools import pairwise

import numpy as np

log = logging.getLogger("songtomidi")

PITCHES = (24, 36, 48, 60, 72, 84, 96)
LENGTHS = (0.12, 0.25, 0.5, 1.0, 2.0)
# kind of sound: (the energy in dB of a note of 0.5 s at each pitch of PITCHES, how it changes with each length of LENGTHS).
# Velocity 100 and volume 100; 0 dB is the middle of the guitars, strings, brass, saxophones and flutes.
SOUNDS = {
    "piano": ((-4.9, -4.4, -3.9, -3.5, -4.0, -5.1, -5.8), (-2.7, -1.1, 0, 0.6, 0.8)),
    "epiano": ((-5.0, -3.6, -2.5, -1.8, -1.3, -1.4, -1.8), (-4.7, -2.2, 0, 1.8, 2.9)),
    "clavi": ((-5.6, -4.9, -3.6, -2.2, -1.7, -1.9, -2.3), (-3.4, -1.4, 0, 1.0, 1.4)),
    "bells": ((-4.1, -3.8, -3.2, -2.9, -3.0, -3.4, -3.8), (-0.7, -0.2, 0, 0.1, 0.1)),
    "organ": ((-3.7, -2.6, -1.3, -0.4, 0.5, 1.9, 2.9), (-6.1, -2.9, 0, 2.9, 6.0)),
    "accordion": ((-7.2, -4.5, -2.4, -1.4, -0.5, 0.8, 1.5), (-6.2, -2.9, 0, 2.7, 5.4)),
    "nylon": ((0.0, 0.8, 0.4, -1.5, -4.2, -7.2, -9.6), (-2.6, -1.1, 0, 0.4, 0.5)),
    "steel": ((-1.8, -1.6, -2.4, -3.4, -4.3, -6.4, -8.5), (-2.4, -1.0, 0, 0.5, 0.6)),
    "clean": ((-1.2, -0.7, -0.4, 0.0, 0.7, -0.4, -2.9), (-3.9, -1.7, 0, 0.9, 1.2)),
    "drive": ((-2.0, -1.4, -0.1, 1.7, 2.4, 1.9, 1.3), (-6.7, -3.0, 0, 2.6, 5.0)),
    "bass": ((-1.5, -0.6, 0.0, -0.2, -1.0, -2.0, -2.4), (-3.5, -1.4, 0, 1.1, 2.1)),
    "synthbass": ((-2.3, -1.0, -0.5, -1.3, -1.8, -2.0, -2.3), (-2.8, -1.0, 0, 0.5, 0.6)),
    "strings": ((-3.9, -2.6, -1.5, -0.8, -0.1, 1.1, 2.4), (-7.1, -3.2, 0, 3.0, 5.9)),
    "voice": ((-7.3, -4.1, -1.5, -0.5, 0.3, 2.0, 3.9), (-6.1, -2.9, 0, 2.8, 5.7)),
    "brass": ((-3.5, -1.9, -0.4, 0.6, 1.4, 2.1, 2.7), (-6.0, -2.8, 0, 2.8, 5.8)),
    "sax": ((-1.6, -1.2, -1.0, -0.2, 1.5, 2.8, 3.0), (-5.8, -2.9, 0, 2.8, 5.6)),
    "wind": ((-6.7, -3.5, -0.5, 1.3, 2.5, 3.8, 5.1), (-7.9, -3.6, 0, 3.2, 6.2)),
    "lead": ((-3.0, -1.5, 0.2, 1.3, 2.1, 3.2, 4.3), (-4.9, -2.4, 0, 2.3, 5.1)),
    "pad": ((-4.7, -3.4, -1.9, -0.7, -0.4, -0.4, -0.1), (-3.9, -2.1, 0, 2.1, 4.5)),
}
# the General MIDI sounds of each kind
FAMILIES = [("piano", range(4)), ("epiano", (4, 5)), ("clavi", (6, 7)), ("bells", range(8, 16)), ("organ", range(16, 21)),
            ("accordion", (21, 22, 23)), ("nylon", (24,)), ("steel", (25,)), ("clean", (26, 27, 28, 31)), ("drive", (29, 30)),
            ("bass", range(32, 38)), ("synthbass", (38, 39)), ("strings", range(40, 52)), ("voice", range(52, 55)),
            ("brass", range(55, 64)), ("sax", range(64, 68)), ("wind", range(68, 80)), ("lead", range(80, 88)),
            ("pad", range(88, 104)), ("clean", (104, 105, 106, 107)), ("bells", (108, *range(112, 120))), ("wind", (109, 111)),      # bagpipe, shanai
            ("strings", (110,)), ("pad", range(120, 128))]                                                                            # fiddle
KIT_FROM = 27                  # the drum sounds from this note on: the energy of one hit in dB
KIT = (-11, -3, -12, -11, -12, -18, -19, -2, -6, -6, -10, -6, -6, -8, -4, -15, -4, -14, -7, -13, -6, -7, -2, -8, -12, -6, -11, -5, -8, -10,
       -4, -1, -13, -10, -9, -13, -7, -5, -5, -4, -10, -10, -8, -10, -3, -1, -8, -9, -6, -9, -8, -2, 2, -10, -6, -10, -4, 4, -14, -6, -1)

LEAD = 0.0                     # a melody of the right hand at volume 100: the middle of the sounds above, C4 to C6, velocity 90
UNDER_LEAD = 1.0               # dB: six parts together are this much softer
EACH = LEAD - UNDER_LEAD - 7.8 # dB: how loud each part is while it plays
NOMINAL = 90                   # the middle velocity of each part
ACCENTS = 0.5                  # the part of an accent that stays (in dB)...
FILL_OVER = 3.0                # dB: how much louder than in the Mains the drums can be in a fill, an intro, a break or an ending
KIT_ACCENTS = 1.0              # ... in a drum kit, where the velocities are the balance between its sounds
VELOCITY = (45, 118)
EVEN, EVEN_MOST = 0.75, 6.0    # dB: the bars of a Main are this much louder or softer than its middle at most; a bar changes no more than this
FIRST_HIT, SOFTEST = 2.0, 30    # dB: an instrument is so much louder at the start of an intro at most; no velocity gets less than this
LESS_THAN_BAND = 3.0           # dB: the first bars of an intro are so much softer than its last one at most
DIES = frozenset(("piano", "epiano", "clavi", "bells", "nylon", "steel", "clean"))            # sounds that get softer from the moment they are struck
BESIDE, BESIDE_MOST = 2.0, 4.0 # dB: a break, and the last bar of an intro, are so near to the Main beside them; they change so much at most
GATE = 10.0                    # dB: a beat this much under the mean of a part is a pause


def _db(x) -> np.ndarray:
    return 10 * np.log10(np.maximum(x, 1e-12))


def _sum_db(values) -> float:
    return float(_db(np.sum(10 ** (np.asarray(list(values), np.float64) / 10))))


# ---- how loud notes are ------------------------------------------------------------------------------------------------

def family(program: int) -> str:
    """The kind of a General MIDI sound: a name in SOUNDS."""
    return next(name for name, programs in FAMILIES if program in programs)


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


# ---- the volumes of the MIDI file -------------------------------------------------------------------------------------------

def song(pm):
    """The volume (controller 7) of each track of the MIDI file (pretty_midi): each instrument is as loud as the others while it plays (owner,
    2026-12-26 and 2026-12-28), as in the style. The velocities stay, so a quiet verse stays quieter than the chorus. They change only when the
    volume is at its end, and for the second drum track: all drums of a MIDI file are on one channel, and a channel has one volume. Up to 0.43
    the file had no volumes: in the middle of 20 songs, the loudest track was 14 dB over the softest one."""
    import pretty_midi

    drums = None
    for track in pm.instruments:
        notes = np.array([(n.start, n.end, n.pitch, n.velocity) for n in track.notes], np.float64).reshape(-1, 4)
        if not len(notes):
            continue
        kind = "kit" if track.is_drum else family(track.program)
        need = 100 * 10 ** ((EACH - playing(kind, [(notes, float(notes[:, 1].max()))], 1.0)) / 40)
        volume = drums if track.is_drum and drums else int(np.clip(round(need), 1, 127))
        drums = volume if track.is_drum else drums
        track.control_changes = [c for c in track.control_changes if c.number != 7]
        track.control_changes.insert(0, pretty_midi.ControlChange(7, volume, 0.0))
        for n in track.notes if need > 127 or (track.is_drum and abs(need - volume) > 1) else ():
            n.velocity = int(np.clip(round(n.velocity * need / volume), 1, 127))


def with_volumes(data: bytes) -> bytes:
    """A MIDI file of the history. One of a version before 0.44 has no volumes and gets them; the others stay as they are."""
    import pretty_midi

    try:
        pm = pretty_midi.PrettyMIDI(io.BytesIO(data))
        if any(c.number == 7 for track in pm.instruments for c in track.control_changes):
            return data
        song(pm)
        out = io.BytesIO()
        pm.write(out)
        return out.getvalue()
    except Exception:
        log.exception("could not set the volumes in the MIDI file; it stays as it is")
        return data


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


def bars(section: dict, volume: dict[str, int], kinds: dict[str, str], meter: int, beat_s: float) -> np.ndarray:
    """How loud each bar of a section is (dB), after `level`. volume: its result."""
    edges = np.arange(int(section["beats"] // meter) + 1) * meter
    out = np.zeros(len(edges) - 1)
    for p, x in section["notes"].items():
        if len(x):
            gain = 40 * np.log10(volume[p] / 100 * section["expression"][p] / 127)
            power = 10 ** ((energy(kinds[p], x[:, 2], (x[:, 1] - x[:, 0]) * beat_s, x[:, 3]) + gain) / 10)
            inside = np.clip(np.minimum(x[:, 1:2], edges[1:]) - np.maximum(x[:, :1], edges[:-1]), 0, None)
            out += (power[:, None] * inside / np.maximum(x[:, 1:2] - x[:, :1], 1e-6)).sum(0)
    return _db(out)


def _louder(section: dict, more: np.ndarray, meter: int):
    """All instruments of a bar get so many dB more: they stay in balance. more: for each bar"""
    for x in section["notes"].values():
        bar = np.clip(((x[:, 0] + 0.05) // meter).astype(int), 0, len(more) - 1)
        x[:, 3] = np.clip(x[:, 3] * 10 ** (more[bar] / 40), *VELOCITY)


def beside(section: dict, volume: dict[str, int], kinds: dict[str, str], meter: int, beat_s: float, bar: int, main: float):
    """A bar that goes to a Main, or comes from it, is not much softer or louder than this Main (main: dB): no jump in the volume. After `level`."""
    away = bars(section, volume, kinds, meter, beat_s) - main
    more = np.zeros(len(away))
    more[bar] = np.clip(np.clip(away[bar], -BESIDE, BESIDE) - away[bar], -BESIDE_MOST, BESIDE_MOST)
    _louder(section, more, meter)


def gentle(section: dict, volume: dict[str, int], kinds: dict[str, str], meter: int, beat_s: float):
    """An intro does not start with a hit: in its first two beats, no instrument, and not all of them together, are much louder than in the rest
    (owner, 2026-12-28: "no surprise loud instruments at the beginning of intros?"). And no bar is much softer than the last one, where the whole
    band plays. After `level`."""
    loud = bars(section, volume, kinds, meter, beat_s)
    _louder(section, np.clip(loud[-1] - LESS_THAN_BAND - loud, 0, BESIDE_MOST), meter)
    parts = {p: x for p, x in section["notes"].items() if len(x)}
    beat = {p: np.clip((x[:, 0] + 0.05).astype(int), 0, int(section["beats"]) - 1) for p, x in parts.items()}

    def struck(p: str) -> np.ndarray:
        """The energy of the notes that start in each beat"""
        x, gain = parts[p], 40 * np.log10(volume[p] / 100 * section["expression"][p] / 127)
        power = 10 ** ((energy(kinds[p], x[:, 2], (x[:, 1] - x[:, 0]) * beat_s, x[:, 3]) + gain) / 10)
        return np.bincount(beat[p], power, minlength=int(section["beats"]))

    for some in (*([p] for p in parts), list(parts)):
        beats = np.sum([struck(p) for p in some], axis=0)
        rest = beats[2:][beats[2:] > 0]
        for b in (0, 1) if len(rest) else ():
            more = min(0.0, float(_db(np.median(rest)) + FIRST_HIT - _db(beats[b])))
            for p in some:
                now, first = parts[p][:, 3], beat[p] == b
                now[first] = np.maximum(now[first] * 10 ** (more / 40), np.minimum(now[first], SOFTEST))


def even(section: dict, volume: dict[str, int], kinds: dict[str, str], meter: int, beat_s: float):
    """The bars of a Main are equally loud: it plays again and again, and a bar that is softer or louder would come back in each round (owner,
    2026-12-28: "can one part be quiet in the beginning then gets more busy at the end and gets quieter again when it loops"). The velocities of
    all instruments in a bar change together, so they stay in balance. section: after `level`; volume: its result. Changes the velocities."""
    for _ in range(3):                                           # a long note sounds in two bars
        loud = bars(section, volume, kinds, meter, beat_s)
        away = loud - np.median(loud)
        more = np.clip(np.clip(away, -EVEN, EVEN) - away, -EVEN_MOST, EVEN_MOST)
        if not more.any():
            return
        _louder(section, more, meter)
