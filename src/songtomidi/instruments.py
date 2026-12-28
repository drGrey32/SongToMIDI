"""Is this instrument really in the recording?

The note writer gives each part of the Other track a name, and the name is often wrong. In 20 s of 20 real songs, its common names (piano, guitar,
strings, brass section, synthesizer) are right for 58 % of the parts, and its rare ones (flute, cello, bassoon, vibraphone, organ ...) for 16 %. In a
salsa song, trumpets and trombones became a banjo, a guitar and a choir (2026-12-27).

This module confirms each part with the recording, in this order:

1. Where is its sound? (`settle`) The separated tracks know better than a name who plays. A "cello" whose notes sound in the Guitar track is the
   guitar, and a low "synth lead" that sounds in the Bass track is the bass. In 96 pieces of real songs (2026-12-28), 4 of 36 names were right when
   less than 40 % of the sound was in the Other track, and all 24 pianos with half of their sound in the Piano track were pianos.
2. Is it another instrument? (`right`) A small network (ced/) hears the separated track, and a table (heard.npz, made by tools/instrument_table.py
   from real music in which people named the instruments, OpenMIC-2018) says how sure it is that each of 20 instruments is there. It does not know
   which part is which, and it is not sure about each sound of a synthesizer. So a part gets another name only when the recording clearly has
   strings, brass, a saxophone or a synthesizer there, and clearly not what the note writer says (in "Blinding Lights", a synthesizer was a voice, a
   guitar and an organ).
3. Is it in the song at all? (`confirmed`) An instrument that the recording does not confirm is not sure (Part.sure): it stays in the MIDI file, and
   gets no part of the style. A wrong instrument is worse than none.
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
# General MIDI programs of instruments that few songs have: the harpsichord, bells, organs, solo strings, horns, woodwinds, the ones of one country
RARE = frozenset((6, *range(8, 24), *range(40, 44), 45, 46, 47, *range(55, 61), *range(64, 80), *range(104, 120)))
WINDOW, WINDOWS = 10.0, 3      # s: the network hears the track in pieces of this length; those in which a part plays the most say what it is
SOFT = 1e-3                    # a piece softer than this (RMS) is silence
LOW = 57                       # a brass line with its middle under this pitch is a trombone
# the separation has a track for each of these two; sounds.py finds out if the guitar is an electric one
USUAL = {"piano": ("piano", 0), "guitar": ("acoustic guitar", 25)}
TRACKS = ("guitar", "piano", "other")                            # the separated tracks of the band, without the bass and the drums
OWN = {"other": 0.4, "guitar": 0.35, "piano": 0.2}               # a part with less of its sound in its track belongs to the one that has the most
SECTION = (44, 48, 49)         # a string section (the note writer says 44) is spread over the tracks, and 14 of 16 names were right: it stays
IN_BASS, LOW_PART = 0.5, 52    # a part with its middle under this pitch, and so much of its sound in the Bass track, is the bass again
OWN_PIANO = 0.5                # a piano with so much of its sound in the Piano track is a piano, whatever the table says (check)
NOWHERE = 0.02                 # no part of the band sounds like this instrument
# With these names, the notes that sound in the Guitar track are as exact as the ones of the guitar itself (53 and 56 %). But only 16 % of the notes
# that sound in the Piano track are from the piano (its own: 65 %), so they do not go to it.
STRUMMED = ("guitar", "piano", "voice")
MEASURED = 200                 # so many notes of a part, evenly from the whole song, say where its sound is
SECTIONS = {"brass": ("brass section", 61), "strings": ("string ensemble", 48)}        # some parts of one family together


def family(program: int) -> str:
    """"" for a synthesizer or a sound effect: the table hears a synthesizer in each sound that the separation changed, so it cannot say something
    about it."""
    return next((name for name, (_, programs) in FAMILIES.items() if program in programs), "")


def is_bass(program: int) -> bool:
    """A bass outside the Bass track: the separation put it there (merge._fold_strangers). The table does not know this instrument."""
    return 32 <= program < 40


def hear(ear, *paths: str) -> dict[str, np.ndarray]:
    """{instrument: how sure it is that it plays in each piece of WINDOW s of these files together, 0 to 1 (nan: silence)}. {}: they are silent."""
    from .audio import read_mono

    x, rate = read_mono(paths[0])
    for path in paths[1:]:
        y, _ = read_mono(path)
        x, y = (x, y) if len(x) >= len(y) else (y, x)
        x = x + np.pad(y, (0, len(x) - len(y)))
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
    nothing is clear. The note writer knows a piano well: that name always stays. And brass or a saxophone never becomes a synthesizer: in 3 of 3
    songs, real brass did (2026-12-28). sure: `during`."""
    said = family(program)
    if said in ("", "piano") or not sure:
        return None
    there = _families(sure)
    best = max(CLEAR, key=there.get)
    if said not in ("brass", "sax") and sure.get("synthesizer", 0.0) >= max(SYNTH, CLEARER * there[said], CLEARER * there[best]):
        if float(np.mean(chord_mask(notes))) < 0.3:
            return "synth lead", 81
        return ("synth strings", 50) if said == "strings" else ("synth pad", 89)
    if there[said] >= NOT_THERE or there[best] < max(THERE, CLEARER * there[said]):
        return None
    middle = float(np.median(notes[:, 2]))
    if best == "brass" and float(np.mean(chord_mask(notes))) < 0.3:
        return ("trombone", 57) if middle < LOW else ("trumpet", 56)
    return SECTIONS.get(best) or (("tenor saxophone", 66) if middle < 62 else ("alto saxophone", 65))


def confirmed(program: int, sure: dict[str, float], band: dict[str, float]) -> bool:
    """False: the recording does not have this instrument. sure: `during` in the track of the part; band: `during` in the tracks of the band
    together."""
    name = family(program)
    if program in RARE and sure and _families(sure).get(name, 0.0) < CONFIRMED:
        return False
    return not band or is_bass(program) or (_families(band)[name] if name else band.get("synthesizer", 1.0)) >= NOWHERE


def _families(sure: dict[str, float]) -> dict[str, float]:
    return {name: max(sure[k] for k in heard) for name, (heard, _) in FAMILIES.items()}


def place(notes: np.ndarray, tracks, level) -> tuple[dict[str, float], float] | None:
    """In which separated track the sound of these notes is: ({track of the band: its share, together 1}, the share of the Bass track next to them).
    level: how loud a pitch is in each of these files (audio.PitchLevels). None: the files do not tell."""
    some = notes[np.unique(np.linspace(0, len(notes) - 1, min(len(notes), MEASURED)).astype(int))]
    loud = np.array([[level(k, "", on, int(pitch)) or 0.0 for k in (*tracks, "bass")] for on, _, pitch in some[:, :3]]) ** 2
    loud = loud[loud[:, :-1].sum(1) > 0]
    if not len(loud):
        return None
    share = lambda x: (x / x.sum(1, keepdims=True)).mean(0)
    return dict(zip(tracks, share(loud[:, :-1]).tolist())), float(share(loud)[-1])


def settle(planned, tracks, level) -> tuple[list, dict[int, float]]:
    """The parts, each one in the track that has its sound, and {part: how much of its sound is in its track}. tracks: the ones of the band that
    are not silent."""
    out, own, moves = list(planned), {}, []
    bass = any(stem == "bass" and line.kept for stem, _, line in planned)
    for i, (stem, p, line) in enumerate(planned):
        if stem not in tracks or not line.kept or p.is_drum or not len(p.notes):
            continue
        notes = np.asarray(p.notes, np.float64).reshape(-1, 4)
        found = place(notes, tracks, level)
        if found is None:
            continue
        share, low = found
        own[i] = share[stem]
        if stem == "other" and bass and low >= IN_BASS and np.median(notes[:, 2]) < LOW_PART and family(p.program) not in USUAL:
            out[i] = (stem, p, replace(line, kept=False, reason="The sound of the bass"))
        elif len(tracks) > 1 and share[stem] < OWN[stem] and not (stem == "other" and p.program in SECTION) and not is_bass(p.program):
            moves.append((i, max((k for k in tracks if k != stem), key=share.get)))
            own[i] = share[moves[-1][1]]
    going = {i for i, _ in moves}
    for i, to in moves:
        stem, p, line = out[i]
        log.info("%s in the %s track: its sound is in the %s track", p.name, stem, to)
        hosts = [j for j, (k, q, other) in enumerate(out) if k == to and other.kept and not q.is_drum and j not in going]
        if to == "other":
            out[i] = (to, p, line)
        elif not hosts:
            name, program = USUAL[to]
            out[i] = (to, replace(p, name=name, program=program), line)
            going.discard(i)                                    # the next part with its sound here belongs to this one
        elif to == "guitar" and family(p.program) in STRUMMED:
            j = max(hosts, key=lambda j: len(out[j][1].notes))
            _, q, other = out[j]
            notes, added = fold(q.notes, p.notes)
            out[j] = (to, replace(q, notes=notes), replace(other, notes=len(notes)))
            out[i] = (stem, p, replace(line, kept=False, reason=f"{added:,} notes added", into=other.name))
        else:
            out[i] = (stem, replace(p, sure=False), line)
    return out, own


def check(planned, tracks: dict[str, str], ear, stop):
    """The parts of the MIDI file (merge.plan), confirmed with the recording. tracks: {instrument: the sound of its separated track}, only the ones of
    TRACKS and the bass that are not silent; ear: sounds.Ear."""
    from .audio import PitchLevels

    files = {k: tracks[k] for k in TRACKS if k in tracks}
    if not files:
        return planned
    stop()
    level = PitchLevels({(k, ""): path for k, path in tracks.items()})
    try:
        out, own = settle(planned, tuple(files), level)
    finally:
        level.close()
    mine = [i for i, (stem, p, line) in enumerate(out) if stem in files and line.kept and not p.is_drum and len(p.notes)]
    if not mine:
        return out
    stop()
    try:
        ear = ear()
        known = hear(ear, files["other"]) if "other" in files else {}
        band = hear(ear, *files.values()) if len(files) > 1 or not known else known
    except Exception as e:  # noqa: BLE001  (the names of the note writer stay)
        log.warning("could not check the instruments of the band: %s", e)
        return out
    changed = set()
    for i in mine:
        stem, p, line = out[i]
        notes = np.asarray(p.notes, np.float64).reshape(-1, 4)
        there = during(notes, band) if band else {}
        sure = during(notes, known) if known and stem == "other" else there
        now = right(p.program, notes, sure) if p.sure and stem == "other" else None
        log.info("%s in the %s track (%.0f %% of its sound): %s%s", p.name, stem, 100 * own.get(i, 1.0),
                 ", ".join(f"{k} {v:.2f}" for k, v in sorted(sure.items(), key=lambda x: -x[1])[:5]), f": it is a {now[0]}" if now else "")
        # the table misses 2 of 29 real pianos: it says no only to one whose sound is not in the Piano track
        piano = p.program in range(6) and ("piano" not in files or (stem == "piano" and own.get(i, 0.0) >= OWN_PIANO))
        there = p.sure and (piano or confirmed(p.program, sure, there))
        out[i] = (stem, replace(p, name=now[0], program=now[1]) if now else replace(p, sure=there), line)
        if now and family(now[1]):                             # a song can have more than one synthesizer
            changed.add(family(now[1]))
    for name in changed:                                       # one instrument, not two or three with the same name
        same = [i for i, (stem, p, line) in enumerate(out)
                if stem in ("other", name) and line.kept and p.sure and not p.is_drum and family(p.program) == name]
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
