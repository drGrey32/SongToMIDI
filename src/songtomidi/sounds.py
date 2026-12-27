"""Which kinds of sound are nearest to each instrument in the recording?

The note writer names an instrument ("electric guitar"), but not its sound: clean, with chorus, or distorted. This module listens to the
instrument track at the moments where the part plays alone. Then it plays the notes of the part with each kind of sound in the library
(library.py), and compares: `rank`. A small network (ced/) tells what both sound like, as numbers. The separation of the instruments
changes a sound, so a difference that the separation often makes counts little (near.npz). Two more questions have a table of their
own, because it is better there (sounds.npz): is a guitar acoustic, clean or distorted, and are the drums a drummer or a machine?
tools/sound_match.py makes both files.

The result is a list of kinds, the nearest first. The first one gives the General MIDI sound of the track; keyboards.py finds the sounds
of the user's keyboard for the list.
"""
from __future__ import annotations

import logging
from dataclasses import replace
from pathlib import Path

import numpy as np

from . import library

log = logging.getLogger("songtomidi")

PIECES = 6                     # the network hears at most this many pieces of 10 s of each part, from the whole song
SHORTEST = 0.25                # s: a moment that is shorter than this tells nothing
ENOUGH = 3.0                   # s: with less sound than this there is no answer
LONGEST = 5.0                  # s: a longer moment is cut into pieces of this length
EDGE = 0.005                   # s: each moment fades in and out, so that the joins do not click
MIDDLE, NEAR_MIDDLE = 64, 10   # an instrument that is this near to the middle is in the middle
SIDES = {"left": 16, "right": 112}                               # the two sides of a guitar track that was split (merge.plan)
WINDOW, WINDOWS = 10.0, 2      # s: the comparison uses this many windows of each part, the ones where it plays the most
# how much a kind costs more or less, when the middle kind costs 10 (tuned with sounds that the training did not have)
RARE, USUAL, OTHER_GUITAR, TABLE = 1.5, 1.0, 3.0, 0.7
GUITARS = ("acoustic guitar", "electric guitar")                 # the names of the note writer
NOT_ACOUSTIC = 0.15            # a guitar that sounds less acoustic than this is electric, also when the note writer says "acoustic"
DRIVEN = frozenset(("crunch", "overdrive", "blueslead", "distortion", "heavy", "distortionwah"))
ELECTRONIC = {"808": ("808kit", "dancekit", "electrokit"), "electronic": ("dancekit", "electrokit", "808kit")}


# ---- the drum kit ------------------------------------------------------------------------------------------------------

def kits(p: dict[str, float] | None, rock: bool = False) -> list[str]:
    """The kinds of drum kit, the nearest first. p: how near the known kits are (0 to 1), or None: not heard. rock: a distorted guitar
    plays in the song."""
    drummer = ["kit", "rockkit", "roomkit", "jazzkit"] if rock else ["kit", "roomkit", "rockkit", "jazzkit"]
    if p is None:
        return drummer
    machine = p["808"] + p["electronic"]
    if machine > 0.6:
        return [*ELECTRONIC["808" if p["808"] > p["electronic"] else "electronic"], *drummer]
    # brushes in a rock song are a bad mistake, and sticks in a quiet song are a small one: only when it is very sure
    if p["brush"] > 0.93:
        return ["brushkit", "jazzkit", *drummer[:3]]
    return [*drummer[:2], *(["brushkit"] if p["brush"] > 0.5 else []), *(["dancekit"] if machine > 0.3 else []), *drummer[2:]]


# ---- listening ---------------------------------------------------------------------------------------------------------

def moments(notes: np.ndarray, others: np.ndarray | None, seconds: float, drums: bool = False) -> list[tuple[float, float]]:
    """Where a part plays and no other part of the same track does: [(start, end)] in seconds."""
    step = 0.01
    n = int(seconds / step) + 2
    here, not_here = np.zeros(n, np.int32), np.zeros(n, np.int32)

    def mark(line, rows, before, after):
        x = np.asarray(rows, np.float64).reshape(-1, 4)
        ends = x[:, 0] + 0.4 if drums else x[:, 1] + after
        np.add.at(line, np.clip(((x[:, 0] - before) / step).astype(int), 0, n - 1), 1)
        np.add.at(line, np.clip((ends / step).astype(int), 0, n - 1), -1)

    mark(here, notes, 0.02, 0.1)
    if others is not None and len(others):
        mark(not_here, others, 0.02, 0.2)
    on = (np.cumsum(here) > 0) & (np.cumsum(not_here) == 0)
    edges = np.flatnonzero(np.diff(np.concatenate([[0], on.astype(np.int8), [0]])))
    return [(a * step, b * step) for a, b in edges.reshape(-1, 2) if (b - a) * step >= SHORTEST]


def collect(path: str, where: list[tuple[float, float]]) -> tuple[np.ndarray, int, int] | None:
    """The sound of these moments, one after the other: (mono, sample rate, its place between left 0 and right 127). At most
    PIECES x 10 s, from the whole song. None: too little."""
    import soundfile as sf

    if sum(b - a for a, b in where) < ENOUGH:
        return None
    where = [(a + k * LONGEST, min(b, a + (k + 1) * LONGEST)) for a, b in where for k in range(int(np.ceil((b - a) / LONGEST)))]
    most = sum(b - a for a, b in where) / (PIECES * 10.0)
    if most > 1:                                                 # moments from the whole song, evenly
        where = [where[int(i)] for i in np.arange(0, len(where) - 1e-9, most)]
    parts = []
    with sf.SoundFile(path) as f:
        rate = f.samplerate
        ramp = np.linspace(0, 1, max(2, int(EDGE * rate)), dtype=np.float32)[:, None]
        for a, b in where:
            f.seek(min(int(a * rate), f.frames))
            x = f.read(int((b - a) * rate), dtype="float32", always_2d=True)
            if len(x) >= 2 * len(ramp):
                x[: len(ramp)] *= ramp
                x[-len(ramp):] *= ramp[::-1]
                parts.append(x)
    x = np.concatenate(parts) if parts else np.zeros((0, 1), np.float32)
    mono = x.mean(1)
    level = float(np.sqrt(np.mean(np.square(mono)))) if len(x) else 0.0
    if len(x) < 0.8 * ENOUGH * rate or level <= 1e-4:
        return None
    return mono / level * 0.1, rate, place(x)


def place(x: np.ndarray) -> int:
    """Where a sound is between left and right, as controller 10 has it (0 to 127, the middle is 64)."""
    if x.shape[1] != 2:
        return MIDDLE
    left, right = (float(np.sqrt(np.mean(np.square(x[:, c], dtype=np.float64)))) for c in (0, 1))
    at = int(round(1 + 126 * np.arctan2(right, left) / (np.pi / 2)))
    return at if abs(at - MIDDLE) >= NEAR_MIDDLE else MIDDLE


class Ear:
    """What sounds are like. The network and the comparison load one time."""

    def __init__(self):
        from . import ced

        self.net, self.rate, self.piece = ced.load(), ced.RATE, int(ced.PIECE_S * ced.RATE)
        with np.load(Path(__file__).with_name("sounds.npz")) as f:
            self.known = {k[:-2]: (f[k].astype(np.float64), f[k[:-2] + "_b"].astype(np.float64), [str(n) for n in f[k[:-2] + "_n"]])
                          for k in f.files if k.endswith("_w")}
        with np.load(Path(__file__).with_name("near.npz")) as f:
            self.middle, self.matter = f["middle"].astype(np.float64), f["matter"].astype(np.float64)

    def describe(self, x: np.ndarray, rate: int) -> np.ndarray:
        """192 numbers for a sound (mono)."""
        import torch

        y = resample(x, rate, self.rate)
        pieces = [y[i: i + self.piece] for i in range(0, max(1, len(y) - self.piece // 3), self.piece)][:PIECES]
        with torch.inference_mode():
            return np.mean([self.net(torch.from_numpy(np.ascontiguousarray(p))[None])[0].numpy() for p in pieces], 0)

    def profile(self, x: np.ndarray, rate: int) -> np.ndarray:
        """222 numbers for 10 s of sound: what the network hears, the level of 24 bands, and how the loudness moves."""
        return self.profiles([x], rate)[0]

    def _rows(self, sounds: list[np.ndarray], rate: int) -> list[np.ndarray]:
        rows = [resample(x, rate, self.rate) for x in sounds]
        return [x / (float(np.sqrt(np.mean(np.square(x)))) + 1e-9) * 0.1 for x in rows]

    def hear(self, sounds: list[np.ndarray], rate: int) -> np.ndarray:
        """192 numbers for each of some sounds of the same length, all at the same loudness: what the network hears."""
        import torch

        rows, heard = self._rows(sounds, rate), []
        with torch.inference_mode():
            for i in range(0, len(rows), 8):
                heard.append(self.net(torch.from_numpy(np.stack(rows[i: i + 8]).astype(np.float32))).numpy())
        return np.concatenate(heard)

    def profiles(self, sounds: list[np.ndarray], rate: int) -> np.ndarray:
        return np.concatenate([self.hear(sounds, rate), [spectrum(x, self.rate) for x in self._rows(sounds, rate)]], 1)

    def differences(self, song: np.ndarray, rate: int, played: list[np.ndarray], played_rate: int) -> np.ndarray:
        """How far each played sound is from the separated sound of the song. A silent one is infinitely far."""
        loud = [np.abs(x).max(initial=0) > 1e-4 for x in played]
        d = self.profiles(played, played_rate) - (self.profile(song, rate) - self.middle)
        return np.where(loud, np.einsum("ij,jk,ik->i", d, self.matter, d), np.inf)

    def compare(self, model: str, h: np.ndarray) -> dict[str, float]:
        """{known sound: how near, 0 to 1}, together 1."""
        w, b, names = self.known[model]
        z = w @ h + b
        z = np.exp(z - z.max())
        return dict(zip(names, (z / z.sum()).tolist()))


def spectrum(x: np.ndarray, rate: int) -> np.ndarray:
    n = 1024
    power = np.abs(np.fft.rfft(x[np.arange(0, len(x) - n, n // 2)[:, None] + np.arange(n)] * np.hanning(n), axis=1)) ** 2
    at = np.digitize(np.fft.rfftfreq(n, 1 / rate), np.geomspace(60, 7500, 25))
    bands = 10 * np.log10(np.array([power[:, at == i].sum(1).mean() for i in range(1, 25)]) + 1e-9)
    level = 10 * np.log10(power.sum(1) + 1e-6)
    return np.concatenate([bands - bands.mean(), np.percentile(level, [10, 30, 50, 70, 90]) - level.max(), [np.mean(np.abs(np.diff(level)))]])


def resample(x: np.ndarray, rate: int, new: int) -> np.ndarray:
    """Another sample rate, without what the new one cannot hold."""
    x = np.asarray(x, np.float32)
    if rate == new:
        return x
    n = int(round(len(x) * new / rate))
    spectrum = np.fft.rfft(x)
    bins = n // 2 + 1
    spectrum = spectrum[:bins] if len(spectrum) >= bins else np.pad(spectrum, (0, bins - len(spectrum)))
    return (np.fft.irfft(spectrum, n) * (n / len(x))).astype(np.float32)


def windows(notes: np.ndarray, others: np.ndarray | None, seconds: float) -> list[float]:
    """Where the windows for the comparison start: the part plays there as much as possible, and as much as possible alone."""
    alone = np.zeros(int(seconds * 10) + 200)
    for a, b in moments(notes, others, seconds):
        alone[int(a * 10): int(b * 10)] = 1
    whole = np.cumsum(alone)
    size = int(WINDOW * 10)
    found: list[tuple[float, float]] = []
    for a in sorted({max(0.0, round(float(x) - 0.05, 2)) for x in notes[:, 0]}):
        k = int(a * 10)
        inside = (notes[:, 0] >= a) & (notes[:, 0] < a + WINDOW)
        if a + WINDOW <= seconds + 0.5 and inside.sum() >= 4:
            found.append((whole[k + size] - whole[k] + 0.02 * min(int(inside.sum()), 60), a))
    out: list[float] = []
    for value, a in sorted(found, reverse=True):
        if value >= ENOUGH * 10 and all(abs(a - x) >= WINDOW for x in out):
            out.append(a)
            if len(out) == WINDOWS:
                break
    return out


def rank(ear: Ear, path: str, heard: tuple[np.ndarray, int] | None, notes: np.ndarray, others: np.ndarray | None, seconds: float,
         program: int, name: str, sure: bool, stop) -> list[str]:
    """The kinds of library.choices(program), the nearest to the recording first. [] when there is too little to hear; a guitar still has
    its name. heard: the sound of the part where it plays alone (collect), and its sample rate. sure: the name of a guitar is right."""
    import soundfile as sf

    kinds = library.choices(program)
    sounds = [(kind, k) for kind in kinds for k in range(len(library.index()[kind]["at"]))]
    where = windows(notes, others, seconds) if heard is not None and len(kinds) > 1 else []
    total = np.zeros(len(sounds))
    for a in where:
        stop()
        with sf.SoundFile(path) as f:
            f.seek(min(int(a * f.samplerate), f.frames))
            song, rate = f.read(int(WINDOW * f.samplerate), dtype="float32", always_2d=True).mean(1), f.samplerate
        if len(song) < 0.9 * WINDOW * rate or np.abs(song).max() < 1e-4:
            continue
        here = notes[(notes[:, 0] >= a) & (notes[:, 0] < a + WINDOW)] - [a, a, 0, 0]
        played = [library.play(kind, here, WINDOW, k) for kind, k in sounds]
        near = ear.differences(np.pad(song, (0, max(0, int(WINDOW * rate) - len(song)))), rate, played, library.RATE)
        total += 10 * near / np.median(near)
    guitars = name in GUITARS
    if not total.any() and not guitars:
        return []
    cost: dict[str, float] = {}
    for (kind, _), v in zip(sounds, total / max(1, len(where))):
        cost[kind] = min(v, cost.get(kind, np.inf))
    table = ear.compare("guitar", ear.describe(*heard)) if guitars and heard is not None else None
    for kind in cost:
        cost[kind] += RARE * (kind in library.RARE) - USUAL * ((kind in library.USUAL) + 0.9 * (kind in library.ALSO_USUAL))
        if guitars:
            acoustic = kind in library.ACOUSTIC
            cost[kind] += (100.0 if sure else OTHER_GUITAR) * (acoustic != (name == "acoustic guitar"))
            if table is not None:
                group = ("nylon", "steel") if acoustic else ("crunch", "dist") if kind in DRIVEN else ("clean", "jazz")
                cost[kind] -= TABLE * np.log(sum(table[g] for g in group) + 0.03)
    best = min(cost, key=cost.get)
    # an acoustic guitar: the other acoustic guitars are nearer than any electric one
    return sorted(cost, key=lambda k: (guitars and (k in library.ACOUSTIC) != (best in library.ACOUSTIC), cost[k]))


def _guitars(stem: str, parts: list) -> tuple[list, list]:
    """(the guitars, the rest) of the parts of one track. All of the Guitar track is guitars: the note writer can call one "synth lead"."""
    if stem == "guitar":
        return parts, []
    return [p for p in parts if p.name in GUITARS], [p for p in parts if p.name not in GUITARS]


def choose(planned, paths: dict, seconds: float, stop):
    """The parts of the MIDI file with the sounds that are nearest to the recording (Part.program and Part.near), and their places
    between left and right. paths: {(track, group): its sound file}."""
    def file_of(stem, p) -> str:
        return "" if stem == "song" else paths.get((stem, p.group)) or paths.get((stem, "")) or ""

    groups: dict[tuple, list[int]] = {}                          # parts of one instrument (its melody and its chords) are heard together
    for i, (stem, p, line) in enumerate(planned):
        if line.kept and len(p.notes):
            groups.setdefault((file_of(stem, p), p.is_drum, int(p.program), p.name), []).append(i)
    out, ear, driven = list(planned), None, False
    for (path, drums, program, name), members in sorted(groups.items(), key=lambda g: g[0][1]):      # the drums last: they ask for the guitars
        stop()
        kinds, at, called = [], MIDDLE, name
        try:
            if path:
                rows = lambda parts: np.concatenate([np.asarray(q.notes, np.float64).reshape(-1, 4) for q in parts])
                same_file = [q for j, (stem, q, line) in enumerate(planned) if j not in members and line.kept and not q.is_drum
                             and len(q.notes) and file_of(stem, q) == path]
                notes, others = rows(planned[i][1] for i in members), rows(same_file) if same_file else None
                stem = planned[members[0]][0]
                alone = moments(notes, others, seconds, drums)
                sure = others is not None                                # two guitars in one track: the note writer knows which
                together, rest = _guitars(stem, same_file) if name in GUITARS else ([], [])
                if together and sum(b - a for a, b in alone) < WINDOW:           # hardly ever alone: heard with the other guitars
                    notes, others, sure = np.concatenate([notes, rows(together)]), rows(rest) if rest else None, False
                    alone = moments(notes, others, seconds)
                heard = collect(path, alone)
                if name == "acoustic guitar" and stem == "guitar" and heard is not None:
                    ear = ear or Ear()
                    table = ear.compare("guitar", ear.describe(*heard[:2]))
                    called = "electric guitar" if table["nylon"] + table["steel"] < NOT_ACOUSTIC else name
                if heard is not None:
                    at = MIDDLE if drums else heard[2]
                if drums and heard is not None:
                    ear = ear or Ear()
                    kinds = kits(ear.compare("kit", ear.describe(*heard[:2])), driven)
                elif not drums and len(library.choices(program)) > 1:
                    ear = ear or Ear()
                    kinds = rank(ear, path, heard and heard[:2], notes[notes[:, 0].argsort()], others, seconds, program, called, sure, stop)
        except Exception as e:  # the part keeps the usual sound
            if type(e).__name__ == "Stopped":
                raise
            log.warning("could not listen to the sound of %s: %s", name, e)
        kinds = kinds or (kits(None, driven) if drums else library.usual(program, called))
        best = library.index()[kinds[0]]["program"] if kinds else program
        driven = driven or (bool(kinds) and kinds[0] in DRIVEN)
        log.info("sound of %s: %s", name, ", ".join(kinds[:5]) or best + 1)
        right = name
        if name in GUITARS:
            right = "acoustic guitar" if kinds[0] in library.ACOUSTIC else "electric guitar"
        for i in members:
            stem, p, line = planned[i]
            out[i] = (stem, replace(p, program=best, name=right, pan=SIDES.get(p.group, at), near=tuple(kinds)), line)
    return out
