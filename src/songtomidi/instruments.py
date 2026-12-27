"""Is this instrument really in the recording?

The note writer gives each part of the Other track a name, and the name is often wrong. In 20 s of 20 real songs, its common names (piano, guitar,
strings, brass section, synthesizer) are right for 58 % of the parts, and its rare ones (flute, cello, bassoon, vibraphone, organ ...) for 16 %. In a
salsa song, trumpets and trombones became a banjo, a guitar and a choir (2026-12-27).

This module is a second opinion. A small network (ced/) hears the separated track, and a table (heard.npz, made by tools/instrument_table.py from real
music in which people named the instruments, OpenMIC-2018) says how sure it is that each of 20 instruments is there. It does not know which part is
which, and it is not sure about each sound of a synthesizer. So it does three things only:

- a part gets another name when the recording clearly has strings, brass, a saxophone or a synthesizer there, and clearly not what the note writer
  says (in "Blinding Lights", a synthesizer was a voice, a guitar and an organ);
- with Medium quality, a "piano" is the guitar when the separation found a guitar and no piano, and the other way round;
- a rare instrument that the recording does not confirm is not sure (Part.sure): it stays in the MIDI file, and gets no part of the style. A wrong
  instrument is worse than none.
"""
from __future__ import annotations

import logging
from dataclasses import replace
from pathlib import Path

import numpy as np

from .merge import chord_mask, fold

log = logging.getLogger("songtomidi")

# family: (its instruments in heard.npz, the General MIDI programs that belong to it)
FAMILIES = {
    "guitar": (("guitar", "banjo", "mandolin", "ukulele"), (*range(24, 32), 105, 106, 107)),
    "piano": (("piano",), tuple(range(8))),
    "bells": (("mallet_percussion",), (*range(8, 16), 46, 108, 112, 114)),
    "organ": (("organ",), tuple(range(16, 21))),
    "accordion": (("accordion",), (21, 22, 23)),
    "strings": (("violin", "cello"), (*range(40, 46), 48, 49, 110)),
    "voice": (("voice",), (52, 53, 54)),
    "brass": (("trumpet", "trombone"), tuple(range(56, 62))),
    "sax": (("saxophone",), tuple(range(64, 68))),
    "wind": (("flute", "clarinet"), (*range(68, 80), 109, 111)),
}
NOT_THERE, THERE = 0.25, 0.6   # the instrument of the name is not in the track, and another one is ...
CLEARER = 3.0                  # ... and that one is so much surer
SYNTH = 0.9                    # only a very sure synthesizer is one: each sound that the separation changed is a little like one
CLEAR = ("strings", "brass", "sax")                              # the families that the table knows well enough to give a new name
CONFIRMED = 0.35               # a rare instrument is there
# General MIDI programs of instruments that few songs have: bells, organs, solo strings, horns and woodwinds, and the ones of one country
RARE = frozenset((*range(8, 24), *range(40, 48), *range(55, 61), *range(64, 80), *range(104, 120)))
WINDOW, WINDOWS = 10.0, 3      # s: the network hears the track in pieces of this length; those in which a part plays the most say what it is
SOFT = 1e-3                    # a piece softer than this (RMS) is silence
LOW = 57                       # a brass line with its middle under this pitch is a trombone
SWAP = {"piano": "guitar", "guitar": "piano"}                    # the separation has a track for each of these two
USUAL = {"piano": ("piano", 0), "guitar": ("acoustic guitar", 25)}                          # sounds.py finds out if it is an electric one
SECTIONS = {"brass": ("brass section", 61), "strings": ("string ensemble", 48)}        # some parts of one family together


def family(program: int) -> str:
    """"" for a synthesizer or a sound effect: the table hears a synthesizer in each sound that the separation changed, so it cannot say something
    about it."""
    return next((name for name, (_, programs) in FAMILIES.items() if program in programs), "")


def hear(ear, path: str) -> dict[str, np.ndarray]:
    """{instrument: how sure it is that it plays in each piece of WINDOW s of this file, 0 to 1 (nan: silence)}. {}: the file is silent."""
    from .audio import read_mono

    x, rate = read_mono(path)
    size = int(WINDOW * rate)
    pieces = [np.pad(x[i: i + size], (0, max(0, i + size - len(x)))) for i in range(0, max(1, len(x)), size)]
    loud = np.array([float(np.sqrt(np.mean(np.square(p)))) > SOFT for p in pieces])
    if not loud.any():
        return {}
    with np.load(Path(__file__).with_name("heard.npz")) as f:
        w, b, names = f["w"].astype(np.float64), f["b"].astype(np.float64), [str(n) for n in f["names"]]
    out = np.full((len(names), len(pieces)), np.nan)
    out[:, loud] = (1 / (1 + np.exp(-(ear.hear([p for p, on in zip(pieces, loud) if on], rate) @ w.T + b)))).T
    return dict(zip(names, out))


def during(notes: np.ndarray, heard: dict[str, np.ndarray]) -> dict[str, float]:
    """How sure each instrument is for this part: in the pieces in which it plays the most, and in the whole track (half and half, as odds): another
    instrument that is nearly always there is also likely in one piece that is not clear."""
    on = np.isfinite(next(iter(heard.values())))
    count = np.bincount(np.clip((notes[:, 0] // WINDOW).astype(int), 0, len(on) - 1), minlength=len(on)) * on
    best = [i for i in np.argsort(count, kind="stable")[::-1][:WINDOWS] if count[i] > 0]
    if not best:
        return {}
    odds = lambda p: np.log(p + 1e-3) - np.log(1 + 1e-3 - p)
    both = {name: 0.5 * (odds(np.average(v[best], weights=count[best])) + odds(v[on].mean())) for name, v in heard.items()}
    return {name: float(1 / (1 + np.exp(-x))) for name, x in both.items()}


def right(program: int, notes: np.ndarray, sure: dict[str, float]) -> tuple[str, int] | None:
    """(name, General MIDI program) of the instrument that this part is, when it cannot be what the note writer says. None: the name can be right, or
    nothing is clear. The note writer knows a piano well: that name always stays. sure: `during`."""
    said = family(program)
    if said in ("", "piano") or not sure:
        return None
    there = _families(sure)
    best = max(CLEAR, key=there.get)
    if sure.get("synthesizer", 0.0) >= max(SYNTH, CLEARER * there[said], CLEARER * there[best]):
        if float(np.mean(chord_mask(notes))) < 0.3:
            return "synth lead", 81
        return ("synth strings", 50) if said == "strings" else ("synth pad", 89)
    if there[said] >= NOT_THERE or there[best] < max(THERE, CLEARER * there[said]):
        return None
    middle = float(np.median(notes[:, 2]))
    if best == "brass" and float(np.mean(chord_mask(notes))) < 0.3:
        return ("trombone", 57) if middle < LOW else ("trumpet", 56)
    return SECTIONS.get(best) or (("tenor saxophone", 66) if middle < 62 else ("alto saxophone", 65))


def confirmed(program: int, sure: dict[str, float]) -> bool:
    """False: a rare instrument that the recording does not have."""
    return program not in RARE or not sure or _families(sure).get(family(program), 0.0) >= CONFIRMED


def _families(sure: dict[str, float]) -> dict[str, float]:
    return {name: max(sure[k] for k in heard) for name, (heard, _) in FAMILIES.items()}


def check(planned, tracks: dict[str, str], ear, stop):
    """The parts of the MIDI file (merge.plan) with the names corrected in the Other track. tracks: {instrument: the sound of its separated track},
    only the ones that are not silent; ear: sounds.Ear."""
    mine = [i for i, (stem, p, line) in enumerate(planned) if stem == "other" and line.kept and not p.is_drum and len(p.notes)]
    if "other" not in tracks or not mine:
        return planned
    stop()
    known: dict[str, dict] = {}
    try:
        ear = ear()
        for k in ("other", *(k for k in SWAP if k in tracks)):
            known[k] = hear(ear, tracks[k])
    except Exception as e:  # noqa: BLE001  (the names of the note writer stay)
        log.warning("could not check the instruments of the Other track: %s", e)
        return planned
    if not known["other"]:
        return planned
    out, changed = list(planned), set()
    for i in mine:
        stem, p, line = out[i]
        notes = np.asarray(p.notes, np.float64).reshape(-1, 4)
        sure, said = during(notes, known["other"]), family(p.program)
        now, other = right(p.program, notes, sure), SWAP.get(said, "")
        if sure and other in tracks and said not in tracks and _families(sure)[said] < NOT_THERE:
            there = during(notes, known[other]) if known[other] else {}
            if there and _families(there)[other] >= THERE:      # Medium quality: a guitar track and no piano track, or the other way round
                stem, now = other, USUAL[other]
        log.info("%s in the Other track: %s%s", p.name, ", ".join(f"{k} {v:.2f}" for k, v in sorted(sure.items(), key=lambda x: -x[1])[:5]),
                 f": it is a {now[0]}" if now else "")
        out[i] = (stem, replace(p, name=now[0], program=now[1]) if now else replace(p, sure=confirmed(p.program, sure)), line)
        if now and family(now[1]):                             # a song can have more than one synthesizer
            changed.add(family(now[1]))
    for name in changed:                                       # one instrument, not two or three with the same name
        same = [i for i, (stem, p, line) in enumerate(out)
                if stem in ("other", name) and line.kept and not p.is_drum and family(p.program) == name]
        first, *rest = sorted(same, key=lambda i: -len(out[i][1].notes))
        if not rest:
            continue
        stem, p, line = out[first]
        notes = np.asarray(p.notes, np.float64).reshape(-1, 4)
        for i in rest:
            notes, _ = fold(notes, out[i][1].notes)
            out[i] = (*out[i][:2], replace(out[i][2], kept=False, reason="The same instrument", into=line.name))
        title, program = SECTIONS.get(name, (p.name, p.program))
        out[first] = (stem, replace(p, name=title, program=program, notes=notes), replace(line, notes=len(notes)))
    return out
