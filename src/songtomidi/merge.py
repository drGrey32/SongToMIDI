"""Combining each instrument track's notes into one MIDI file.

Separation is never perfect: a little of every instrument leaks into the other tracks, and the note writer (whose
weakest step is naming instruments) sometimes calls part of the Bass track a "harp". The separator knows better what
each track holds, so with clean-up on (the default):

* drum hits come only from the Drums track. Drum hits found elsewhere are leaked drums, consonants of the voice or the
  scratch of a strummed guitar, also when the song has no drums (its Drums track was too quiet to use); pitched notes
  found in the Drums track are ringing drums;
* a track made for one instrument (Vocals, Bass, Guitar, Piano) only holds that instrument. A part the note writer
  named as something else is added to that track's main part (notes it already has are not added twice);
* a part with only a handful of notes left is a leak, not a real part.

With clean-up off, every part the note writer found goes into the file as it is.
"""
from __future__ import annotations

from dataclasses import dataclass, replace

import numpy as np

from .state import MergeLine

MIN_NOTES = 8

STEM_NAMES = {"vocals": "Vocals", "drums": "Drums", "bass": "Bass", "guitar": "Guitar", "piano": "Piano",
              "other": "Other", "song": "Song"}

# General MIDI programs that belong in each single-instrument track, and the program used when none of its parts has one.
FAMILIES = {
    "vocals": (set(range(52, 55)) | {85, 91}, 52),          # choir, voice oohs, synth voice, lead voice
    "bass": (set(range(32, 40)) | {43}, 33),                 # basses, contrabass
    "guitar": (set(range(24, 32)), 25),
    "piano": (set(range(0, 24)), 0),                         # pianos, electric pianos, keys, organs
}


@dataclass
class Part:
    name: str           # dettato's instrument name: "piano", "electric bass", "Drums"
    program: int        # General MIDI program
    notes: np.ndarray   # (N, 4) onset s, offset s, pitch, velocity
    is_drum: bool = False


def stem_title(key: str) -> str:
    return STEM_NAMES.get(key, key.replace("_", " ").title())


def track_name(stem: str, part: Part, alone: bool = False) -> str:
    """"Guitar · acoustic guitar", "Drums", "Bass" (when it is the track's only part); whole-song mode: "Piano"."""
    inst = "Drums" if part.is_drum else part.name
    if stem == "song":
        return inst[:1].upper() + inst[1:]
    title = stem_title(stem)
    if alone or inst.lower() == title.lower() or (part.is_drum and stem == "drums"):
        return title
    return f"{title} · {inst}"


def fold(host: np.ndarray, extra: np.ndarray) -> tuple[np.ndarray, int]:
    """host + the notes of extra that don't overlap a host note of the same pitch. -> (notes, how many were added)."""
    host = np.asarray(host, np.float64).reshape(-1, 4)
    extra = np.asarray(extra, np.float64).reshape(-1, 4)
    by_pitch: dict[int, list[tuple[float, float]]] = {}
    for on, off, pitch, _ in host:
        by_pitch.setdefault(int(pitch), []).append((on, off))
    keep = []
    for row in extra:
        on, off, pitch = row[0], row[1], int(row[2])
        spans = by_pitch.setdefault(pitch, [])
        if any(on < b and off > a for a, b in spans):
            continue
        spans.append((on, off))
        keep.append(row)
    if not keep:
        return host, 0
    out = np.concatenate([host, np.array(keep)])
    return out[np.argsort(out[:, 0], kind="stable")], len(keep)


def plan(parts_by_stem: dict[str, list[Part]], clean_up: bool = True) -> list[tuple[str, Part, MergeLine]]:
    """Decide what goes into the file. -> [(stem, part, line)]: every part found, with line.kept telling whether it
    became a track (with any folded-in notes added to it) and line.reason / line.into saying why not."""
    has_drum_stem = "drums" in parts_by_stem
    out: list[tuple[str, Part, MergeLine]] = []
    for stem, parts in parts_by_stem.items():
        rows = [(p, MergeLine(stem, "", int(len(p.notes)), True)) for p in parts]
        if clean_up and stem != "song":
            for p, line in rows:
                if p.is_drum and stem != "drums":
                    # Every separator puts the drums in the Drums track. When that track was too quiet to use, the
                    # song has no drums, and these "hits" are consonants of the voice or strums of a guitar.
                    line.kept, line.reason = False, (
                        "drum sounds that leaked in; the Drums track has the real ones" if has_drum_stem else
                        "sharp sounds (consonants, strums) heard as drum hits; this song has no drum part")
                elif not p.is_drum and stem == "drums" and has_drum_stem:
                    line.kept, line.reason = False, "ringing drums heard as notes"
            if stem in FAMILIES:
                rows = _fold_strangers(stem, rows)
            for p, line in rows:
                if line.kept and len(p.notes) < MIN_NOTES:
                    line.kept, line.reason = False, f"only {len(p.notes)} notes: a leak, not a real part"
        for p, line in rows:
            if len(p.notes) == 0 and not line.into:
                line.kept, line.reason = False, "no notes"
        kept_here = [p for p, line in rows if line.kept]
        for p, line in rows:
            line.name = line.name or track_name(stem, p, alone=line.kept and len(kept_here) == 1)
            line.notes = int(len(p.notes)) if line.kept else line.notes
            out.append((stem, p, line))
    return out


def _fold_strangers(stem: str, rows: list[tuple[Part, MergeLine]]) -> list[tuple[Part, MergeLine]]:
    family, default_program = FAMILIES[stem]
    pitched = [(p, line) for p, line in rows if line.kept and not p.is_drum]
    inside = [(p, line) for p, line in pitched if p.program in family]
    strangers = [(p, line) for p, line in pitched if p.program not in family]
    if not strangers:
        return rows
    rows = list(rows)
    if not inside:      # nothing carries the right name: the biggest part becomes the track's instrument
        biggest = max(strangers, key=lambda r: len(r[0].notes))
        strangers = [r for r in strangers if r is not biggest]      # by identity: == on note arrays is not a bool
        i = next(k for k, r in enumerate(rows) if r[1] is biggest[1])
        renamed = replace(biggest[0], name=stem_title(stem).lower(), program=default_program)
        rows[i] = (renamed, biggest[1])
        inside = [rows[i]]
    host_part, host_line = max(inside, key=lambda r: len(r[0].notes))
    host_i = next(i for i, r in enumerate(rows) if r[1] is host_line)
    notes = host_part.notes
    for p, line in strangers:
        notes, added = fold(notes, p.notes)
        line.kept, line.into = False, stem_title(stem)
        line.name = track_name(stem, p)
        line.reason = (f"named “{p.name}”, but this track only holds {stem_title(stem).lower()}: "
                       f"{added:,} notes added to it" + (f", {len(p.notes) - added:,} it already had" if added < len(p.notes) else ""))
    rows[host_i] = (replace(host_part, notes=notes), host_line)
    return rows


def build_midi(planned: list[tuple[str, Part, MergeLine]]):
    """-> pretty_midi.PrettyMIDI with one track per kept part (120 BPM; note times are real seconds)."""
    import pretty_midi

    pm = pretty_midi.PrettyMIDI(initial_tempo=120.0)
    used: set[str] = set()
    for _stem, p, line in planned:
        if not line.kept:
            continue
        name, n = line.name, 2
        while name in used:                       # two parts with the same name: "Guitar · piano (2)"
            name, n = f"{line.name} ({n})", n + 1
        used.add(name)
        ins = pretty_midi.Instrument(program=0 if p.is_drum else int(p.program), is_drum=p.is_drum, name=name)
        for on, off, pitch, vel in np.asarray(p.notes, np.float64):
            if off <= on:
                off = on + 0.03
            ins.notes.append(pretty_midi.Note(velocity=int(max(1, min(127, vel))), pitch=int(max(0, min(127, pitch))),
                                              start=float(on), end=float(off)))
        pm.instruments.append(ins)
    return pm


def density(notes: np.ndarray, seconds: float, columns: int) -> np.ndarray:
    """How busy a part is over time: note time covered per column, 0..1 (scaled to the part's own busiest moment)."""
    d = np.zeros(columns, np.float32)
    if seconds <= 0 or len(notes) == 0:
        return d
    width = seconds / columns
    for on, off, *_ in np.asarray(notes, np.float64):
        a = int(min(columns - 1, max(0, on // width)))
        b = int(min(columns - 1, max(a, off // width)))
        d[a:b + 1] += 1
    peak = d.max()
    return d / peak if peak > 0 else d
