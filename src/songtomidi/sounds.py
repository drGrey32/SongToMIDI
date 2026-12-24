"""Which sound is nearest to each instrument in the recording?

The note writer names an instrument ("electric guitar"), but not its sound: clean, overdriven or distorted. This module listens to
the instrument track at the moments where the part plays alone. A small network (ced/) tells what that sounds like, as 192 numbers,
and `sounds.npz` compares them with sounds that are known (tools/sound_match.py made it). The answer is a General MIDI sound: the MIDI
file uses it, and `yamaha.voices` starts with the keyboard's own sound of that kind.

An answer that is not sure changes nothing: the part keeps the most usual sound of its instrument (USUAL).
"""
from __future__ import annotations

import logging
from dataclasses import replace
from pathlib import Path

import numpy as np

log = logging.getLogger("songtomidi")

PIECES = 6                     # the network hears at most this many pieces of 10 s of each part, from the whole song
SHORTEST = 0.25                # s: a moment that is shorter than this tells nothing
ENOUGH = 3.0                   # s: with less sound than this there is no answer
LONGEST = 5.0                  # s: a longer moment is cut into pieces of this length
EDGE = 0.005                   # s: each moment fades in and out, so that the joins do not click
MIDDLE, NEAR_MIDDLE = 64, 10   # an instrument that is this near to the middle is in the middle
SIDES = {"left": 16, "right": 112}                               # the two sides of a guitar track that was split (merge.plan)

# the note writer gives each instrument the first General MIDI sound of its kind: a tremolo for all string sections, "Rain" for all
# synthesizer effects, a jazz guitar for each electric guitar. The most usual sound is a better start.
USUAL = {24: 25, 26: 27, 44: 48, 80: 81, 88: 89, 96: 99}
SOUND = {"nylon": 24, "steel": 25, "jazz": 26, "clean": 27, "crunch": 29, "dist": 30,
         "finger": 33, "pick": 34, "fretless": 35, "slap": 37,
         "jazzorg": 16, "percorg": 17, "rockorg": 18, "honky": 3, "pizz": 45, "saw": 81, "square": 80,
         "newage": 88, "warm": 89, "poly": 90, "choirpad": 91, "metal": 93, "sweep": 95, "crystal": 98, "atmos": 99, "bright2": 100}
KITS = {"acoustic": 0, "electronic": 24, "808": 25, "brush": 40}


# ---- the choice --------------------------------------------------------------------------------------------------------

def _guitar(p: dict[str, float], named: str) -> str:
    acoustic = p["nylon"] + p["steel"]
    # the note writer hears acoustic or electric well: the network corrects it only when it is very sure
    is_acoustic = acoustic > {"acoustic": 0.1, "electric": 0.9}.get(named, 0.5)
    if is_acoustic:
        return "nylon" if p["nylon"] > 0.6 * acoustic else "steel"
    if p["crunch"] + p["dist"] > 0.5 * (1 - acoustic):
        return "dist" if p["dist"] > p["crunch"] else "crunch"
    return "jazz" if p["jazz"] > 3 * p["clean"] else "clean"


def _over(p: dict[str, float], least: float, *kinds: str) -> str:
    best = max(kinds, key=lambda k: p[k])
    return best if p[best] > least else ""


def model_of(program: int, drums: bool) -> str:
    """The name of the comparison in sounds.npz for a part, or "" when there is nothing to choose."""
    if drums:
        return "kit"
    for name, programs in (("piano", (0, 1, 2, 3)), ("organ", (16, 17, 18)), ("guitar", range(24, 32)), ("bass", range(33, 38)),
                           ("strings", (44, 45, 48, 49)), ("lead", range(80, 88)), ("pad", range(88, 104))):
        if program in programs:
            return name
    return ""


def pick(program: int, drums: bool, name: str, p: dict[str, float] | None) -> int:
    """The General MIDI sound of a part. name: what the note writer calls it; p: how near each known sound is (0 to 1), or
    None: not heard."""
    if drums:
        if p is None:
            return 0
        machine = p["808"] + p["electronic"]
        # brushes in a rock song are a bad mistake, and sticks in a quiet song are a small one: only when it is very sure
        kit = ("808" if p["808"] > p["electronic"] else "electronic") if machine > 0.6 else "brush" if p["brush"] > 0.93 else "acoustic"
        return KITS[kit]
    usual = USUAL.get(program, program)
    if p is None:
        return usual
    kind = model_of(program, drums)
    if kind == "guitar":
        best = _guitar(p, name.split(" ")[0])
    elif kind == "piano":
        best = _over(p, 0.9, "honky")         # a separated piano can sound a little out of tune
    elif kind == "bass":
        best = _over(p, 0.75, "slap", "fretless") or _over(p, 0.6, "pick")
    elif kind == "strings":
        best = _over(p, 0.5, "pizz")
    else:
        best = _over(p, 0.7 if kind in ("organ", "pad") else 0.5, *p)
    return SOUND[best] if best else usual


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

    def describe(self, x: np.ndarray, rate: int) -> np.ndarray:
        """192 numbers for a sound (mono)."""
        import torch

        y = resample(x, rate, self.rate)
        pieces = [y[i: i + self.piece] for i in range(0, max(1, len(y) - self.piece // 3), self.piece)][:PIECES]
        with torch.inference_mode():
            return np.mean([self.net(torch.from_numpy(np.ascontiguousarray(p))[None])[0].numpy() for p in pieces], 0)

    def compare(self, model: str, h: np.ndarray) -> dict[str, float]:
        """{known sound: how near, 0 to 1}, together 1."""
        w, b, names = self.known[model]
        z = w @ h + b
        z = np.exp(z - z.max())
        return dict(zip(names, (z / z.sum()).tolist()))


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


def choose(planned, paths: dict, seconds: float, stop=lambda: None):
    """The parts of the MIDI file with the sounds that are nearest to the recording, and their places between left and right.
    paths: {(track, group): its sound file}."""
    def file_of(stem, p) -> str:
        return "" if stem == "song" else paths.get((stem, p.group)) or paths.get((stem, "")) or ""

    groups: dict[tuple, list[int]] = {}                          # parts of one instrument (its melody and its chords) are heard together
    for i, (stem, p, line) in enumerate(planned):
        if line.kept and len(p.notes):
            groups.setdefault((file_of(stem, p), p.is_drum, int(p.program), p.name), []).append(i)
    out, ear = list(planned), None
    for (path, drums, program, name), members in groups.items():
        stop()
        near, at, model = None, MIDDLE, model_of(program, drums)
        try:
            if path:
                rows = lambda parts: np.concatenate([np.asarray(q.notes, np.float64).reshape(-1, 4) for q in parts])  # noqa: E731
                same_file = [q for j, (stem, q, line) in enumerate(planned) if j not in members and line.kept and not q.is_drum
                             and len(q.notes) and file_of(stem, q) == path]
                heard = collect(path, moments(rows(planned[i][1] for i in members), rows(same_file) if same_file else None,
                                              seconds, drums))
                if heard is not None:
                    at = MIDDLE if drums else heard[2]
                    if model:
                        ear = ear or Ear()
                        near = ear.compare(model, ear.describe(*heard[:2]))
        except Exception as e:  # noqa: BLE001  (the part keeps the usual sound)
            log.warning("could not listen to the sound of %s: %s", name, e)
        best = pick(program, drums, name, near) if model else program
        log.info("sound of %s: %d%s", name, best + 1,
                 " (" + ", ".join(f"{k} {v:.2f}" for k, v in sorted(near.items(), key=lambda r: -r[1])[:3]) + ")" if near else "")
        right = name
        if name in ("acoustic guitar", "electric guitar"):
            right = "acoustic guitar" if best in (24, 25) else "electric guitar"
        for i in members:
            stem, p, line = planned[i]
            line.name = line.name.replace(name, right)
            out[i] = (stem, replace(p, program=best, name=right, pan=SIDES.get(p.group, at)), line)
    return out
