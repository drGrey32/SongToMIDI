"""Combining each instrument track's notes into one MIDI file.

Separation is never perfect: a little of every instrument leaks into the other tracks, and the note writer (whose
weakest step is naming instruments) sometimes calls part of the Bass track a "harp". The separator knows better what
each track holds, so with clean-up on (the default):

* drum hits come only from the Drums track. Drum hits found elsewhere are leaked drums, consonants of the voice or the
  scratch of a strummed guitar, also when the song has no drums (its Drums track was too quiet to use); pitched notes
  found in the Drums track are ringing drums;
* a track made for one instrument (Vocals, Guitar, Piano) only holds that instrument. A part the note writer
  named as something else is added to that track's main part (notes it already has are not added twice);
* notes of the Vocals track that are much softer than the singer are instruments that leaked in (`_drop_soft`, needs `level`);
* the Bass track holds one bass, which plays one note at a time: the loud notes of the track, whatever the note writer calls them
  (`_one_bass`), in the octave that the recording has (needs `level` and `voice`);
* a part with only a handful of notes left is a leak, not a real part;
* a single note that another track plays at the same pitch and time, where the audio of that other track is at least
  4 times louder at that pitch (12 dB), is that other instrument heard in this track: it is removed (needs `level`);
* a second strike that nobody played is removed (needs `rise`): in the audio of the track, the pitch does not get louder when
  the note starts (an earlier note of this pitch still sounds, and another note started at that moment), and the note writer
  was not sure of it. The earlier note goes on until the end of the removed one;
* the drum model writes some sounds with two or three keys: a snare hit as two kinds of snare, a hi-hat hit also as a soft cabasa or
  tambourine. One hit gets one key;
* a ghost note is removed: very short (under 80 ms), much less sure than the other notes of its part (under 40 % of
  their median confidence), and alone (no other note of its part within 1 s).

With clean-up off, every part the note writer found goes into the file as it is.

With "Split instruments into parts" on (the default), a track can become two parts:

* lead and backing vocals: the Vocals track was separated again into two sounds (parts of group "lead"/"backing").
  The voices model puts the lead sung twice, its echo and its reverb into the backing sound too. When half or more of
  the backing notes are lead notes again (same pitch, and they start while the lead note sounds or up to 0.3 s after
  it), there is one singer, and the two become one part again. Otherwise such a note stays in the lead part only,
  unless it is louder in the backing sound;
* left and right guitar: the guitars of the Guitar track were panned apart, and each channel got its own notes (group
  "left"/"right"). Notes that both channels have are the same guitar heard in both: they stay in the louder channel.
  When most notes are in both channels, it is one guitar (or one part played twice), and the two become one part again;
* melody and chords: one Guitar or Piano part that plays a tune over chords becomes two parts (tune_mask). A picked chord is no tune: a guitar
  that plays only an accompaniment stays one part.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, replace

import numpy as np

from .singer import in_octave, sing
from .state import MergeLine

MIN_NOTES = 8           # a part with fewer notes is no part...
MIN_NOTES_S = 40.0      # ... in a recording of at least this length (s); in a shorter one, fewer notes are enough

STEM_NAMES = {"vocals": "Vocals", "drums": "Drums", "bass": "Bass", "guitar": "Guitar", "piano": "Piano",
              "other": "Other", "song": "Song"}

# General MIDI programs that belong in each single-instrument track, and the program used when none of its parts has one.
FAMILIES = {
    "vocals": (set(range(52, 55)) | {85, 91}, 52),          # choir, voice oohs, synth voice, lead voice
    "bass": (set(range(32, 40)) | {43}, 33),                 # basses, contrabass
    "guitar": (set(range(24, 32)), 25),
    "piano": (set(range(24)), 0),                         # pianos, electric pianos, keys, organs
}


@dataclass
class Part:
    name: str           # dettato's instrument name: "piano", "electric bass", "Drums"
    program: int        # General MIDI program
    notes: np.ndarray   # (N, 4) onset s, offset s, pitch, velocity
    is_drum: bool = False
    group: str = ""     # the part of a split track: "lead", "backing", "left", "right", "melody", "chords"
    pan: int = 64       # its place between left (0) and right (127), sounds.py
    near: tuple[str, ...] = ()      # the kinds of sound (library.py), the nearest to the recording first
    sure: bool = True   # False: the recording does not confirm this rare instrument (instruments.py)
    bends: tuple[tuple[float, int], ...] = ()       # (time s, -8191 to 8191): the pitch bends of a guitar (bends.py)


LOW_NOTES = {*range(8), *range(16, 32)}     # pianos, organs and guitars play low notes too: the note writer calls them a bass
SAME_ONSET = 0.06       # s: notes of the same pitch that start this close together are the same note
SAME_PART = 0.5         # this part of the notes of the smaller side also in the other side: one guitar, not two
MIN_SIDE = 0.15         # a side with less than this part of the notes is crosstalk, not a second guitar
ECHO_S = 0.3            # s: a backing note that starts in a lead note of its pitch, or this soon after it, is the lead again
CHORD_GAP = 0.05        # s: notes that start this close together are played together
CHORD_NOTES = 3         # played together, this many notes make a chord
MIN_SPLIT_NOTES = 30    # melody and chords each need this many notes, or the part stays one part...
MIN_TUNE = 0.03         # ... and a melody this part of all notes: a few notes are a voice that leaked into the track
CHORDS_SHARE = 0.5      # this part of the other notes plays together with another note: chords, not a second tune
TUNE_ABOVE = 2          # a note of a tune is this many semitones above the chords around it...
TUNE_NEAR = 6.0         # ... which start this many seconds before or after it
TUNE_APART = 8          # a note that is this far above the rest of its chord is a tune on top of the chord
TUNE_PAUSE = 1.5        # s: a longer pause ends a phrase
TUNE_NOTES = 10         # so many notes together show if they are a tune...
TUNE_STEPS, TUNE_LEAPS = 0.25, 0.35      # ... this part of them at least goes on by 1 or 2 semitones, and this part at most by 5 or more
TUNE_RINGS = 0.35       # ... this part of them at most still sounds in the next note, as the strings of a picked chord do
TUNE_BACK = 0.7         # ... this part of them at most comes back within 4 notes, as in a pattern
TUNE_KEYS = 4           # ... and they have this many different notes (C, D, ...)
SPLIT_STEMS = ("guitar", "piano")
LEAK_RATIO = 0.25       # the note's pitch in this track's audio at most this part of the louder track's: a leak (-12 dB)
STRIKE_DB = 3.0         # dB: a real strike makes its pitch louder than this...
STRIKE_SURE = 0.75      # ... only a note with a confidence under this part of its part's median is removed
STRIKE_GAP = 0.15       # s: the earlier note of the same pitch ended this long before at most: it goes on
BASS_SOFT = 24.0        # dB: a note in the Bass track that is so much softer than its loud notes is another instrument (25 to 50 dB softer) ...
BASS_HIGH, BASS_HIGH_SOFT = 16, 18.0     # ... a little less is enough for one that is so many semitones over the low notes of the bass
BASS_SURE = 0.6         # of two notes that start together, the lower one is the bass when it is at least this part as sure as the other one
VOICE_SOFT, VOICE_S = 24.0, 0.4          # dB, s: a note in the Vocals track that is so much softer, in its first moments, is not the singer
SUNG = 0.2              # the notes of the singer are this part of the time of all notes in the Vocals track at least, or nobody sings alone
HIT_S = 0.03            # s: drum hits this close together can be one hit with two keys
SNARES = (38, 40)
HATS = (46, 42, 44)     # open, closed, pedal: the first one that is there is the hit
SHAKERS = (54, 69, 70, 82)       # tambourine, cabasa, maracas, shaker: ...
SHADOW = 0.9            # ... one that has a hi-hat at the same time in this part of its hits is the hi-hat again, ...
LOUDER = 1.3            # ... if it is not clearly louder than the hi-hat: a real tambourine on beats 2 and 4 is
GHOST_S = 0.08          # s: a ghost note is shorter than this...
GHOST_SURE = 0.4        # ... its confidence (dettato's velocity) under this part of its part's median...
GHOST_ALONE = 1.0       # ... and no other note of its part starts within this many seconds


def stem_title(key: str) -> str:
    return STEM_NAMES.get(key, key.replace("_", " ").title())


def track_name(stem: str, part: Part, alone: bool = False) -> str:
    """"Guitar · acoustic guitar", "Drums", "Bass" (when it is the track's only part); whole-song mode: "Piano"."""
    inst = "Drums" if part.is_drum else part.name
    if stem == "song":
        return inst[:1].upper() + inst[1:]
    title = stem_title(stem)
    if part.group and not part.is_drum and not alone:
        return f"{title} · {part.group}"
    if alone or inst.lower() == title.lower() or (part.is_drum and stem == "drums"):
        return title
    return f"{title} · {inst}"


def daw_name(name: str) -> str:
    """The name of a track in the MIDI file: short, with only letters, digits and spaces. "Guitar · acoustic guitar"
    -> "Guitar acoustic", "Vocals · lead" -> "Vocals lead", "Other · strings" -> "Strings". BandLab removes all other
    characters and shows each space as "_"; the window keeps the long name."""
    head, _, tail = name.partition(" · ")
    ascii_only = lambda t: unicodedata.normalize("NFKD", t).encode("ascii", "ignore").decode()
    first = [w for w in re.split(r"[^0-9A-Za-z]+", ascii_only(head)) if w]
    rest = [w for w in re.split(r"[^0-9A-Za-z]+", ascii_only(tail)) if w]
    rest = [w for w in rest if w.lower() not in {f.lower() for f in first}]
    if rest and [w.lower() for w in first] == ["other"]:
        first, rest = [rest[0][:1].upper() + rest[0][1:]], rest[1:]
    return " ".join(first + rest) or "Track"


def fold(host: np.ndarray, extra: np.ndarray) -> tuple[np.ndarray, int]:
    """host + the notes of extra that don't overlap a host note of the same pitch. -> (notes, how many were added)."""
    host = np.asarray(host, np.float64).reshape(-1, 4)
    more = _new(host, extra)
    if not len(more):
        return host, 0
    out = np.concatenate([host, more])
    return out[np.argsort(out[:, 0], kind="stable")], len(more)


def _new(host: np.ndarray, extra: np.ndarray) -> np.ndarray:
    """The notes of extra that don't overlap a note of the same pitch in host, or in extra before them."""
    by_pitch: dict[int, list[tuple[float, float]]] = {}
    for on, off, pitch, _ in np.asarray(host, np.float64).reshape(-1, 4):
        by_pitch.setdefault(int(pitch), []).append((on, off))
    keep = []
    for row in np.asarray(extra, np.float64).reshape(-1, 4):
        spans = by_pitch.setdefault(int(row[2]), [])
        if not any(row[0] < b and row[1] > a for a, b in spans):
            spans.append((row[0], row[1]))
            keep.append(row)
    return np.array(keep, np.float64).reshape(-1, 4)


def one_key_at_a_time(notes: np.ndarray) -> np.ndarray:
    """The notes of a part in which each key sounds one time at each moment, as on a keyboard. The note writer has two voices for a key: when a
    string is struck again, the first note still sounds in it. In a MIDI file, its end would then stop the new note too soon (one in five notes
    of a picked guitar). So the first note stops when the next one starts, and the new one sounds as long as the longer of the two."""
    notes = np.asarray(notes, np.float64).reshape(-1, 4)
    order = np.lexsort((notes[:, 0], notes[:, 2]))
    x, keep = notes[order].copy(), np.ones(len(notes), bool)
    for k in range(1, len(x)):
        if x[k, 2] != x[k - 1, 2] or x[k, 0] >= x[k - 1, 1]:
            continue
        x[k, 1] = max(x[k, 1], x[k - 1, 1])
        if x[k, 0] - x[k - 1, 0] < CHORD_GAP / 2:                  # the same stroke, written two times
            x[k, 0], x[k, 3], keep[k - 1] = x[k - 1, 0], max(x[k, 3], x[k - 1, 3]), False
        else:
            x[k - 1, 1] = x[k, 0]
    x = x[keep]
    return x[np.argsort(x[:, 0], kind="stable")]


def plan(parts_by_stem: dict[str, list[Part]], clean_up: bool = True, split: bool = False,
         level=None, rise=None, voice=None) -> list[tuple[str, Part, MergeLine]]:
    """Decide what goes into the file. -> [(stem, part, line)]: every part found, with line.kept telling whether it
    became a track (with any folded-in notes added to it) and line.reason / line.into saying why not. Single notes
    taken out of a kept part come as extra lines (kept False) after it. split: make melody and chords parts
    (lead/backing and left/right parts come in already split). level(stem, group, onset, pitch) -> how loud that pitch
    is in that track's audio just after onset (None: not known); without it, there is no leak check between tracks.
    rise(stem, group, onset, pitch) -> how much louder (dB) that pitch gets at onset; without it, no check of the strikes.
    voice(stem, group) -> the measured pitch (singer.Voice) of the vocals, the lead vocals or the bass; without it, the note writer decides alone."""
    has_drum_stem = "drums" in parts_by_stem
    has_bass = any(len(p.notes) for p in parts_by_stem.get("bass", ()))
    length = max((float(np.max(np.asarray(p.notes)[:, 1])) for parts in parts_by_stem.values() for p in parts if len(p.notes)), default=0.0)
    least = max(3, round(MIN_NOTES * min(1.0, length / MIN_NOTES_S)))
    out: list[tuple[str, Part, MergeLine]] = []
    by_stem: dict[str, list] = {}
    removed: list[tuple[MergeLine, np.ndarray, str]] = []      # (the part's line, notes taken out, why)
    for stem, parts in parts_by_stem.items():
        rows = [(p, MergeLine(stem, "", int(len(p.notes)), True)) for p in parts]
        if clean_up and stem != "song":
            for p, line in rows:
                if p.is_drum and stem != "drums":
                    # Every separator puts the drums in the Drums track. When that track was too quiet to use, the
                    # song has no drums, and these "hits" are consonants of the voice or strums of a guitar.
                    line.kept, line.reason = False, (
                        f"Drums that leaked into the {stem_title(stem)} track" if has_drum_stem else
                        "Sharp sounds, for example consonants: this song has no drum part")
                elif not p.is_drum and stem == "drums":
                    line.kept, line.reason = False, "The sound of drums, heard as notes"
            bass = _bass_apart(rows) if stem == "guitar" and not has_bass else []
            if bass:
                mine = {id(line) for _, line in bass}
                rows = [r for r in rows if id(r[1]) not in mine]
            if stem == "bass":
                rows = _one_bass(stem, rows, level, voice, removed)
            elif stem in FAMILIES:
                rows = [r for g in _groups(rows) for r in _fold_strangers(stem, g)]
            rows = _join_sides(stem, rows, level) + bass
            if stem == "vocals":
                rows = _join_voices(stem, _drop_soft(stem, rows, level, removed) if clean_up else rows, level, removed)
                if clean_up and voice is not None:
                    rows = _one_singer(stem, rows, voice, removed)
            if clean_up and rise is not None and stem not in ("vocals", "drums", "song"):
                rows = _drop_strikes(stem, rows, rise, removed)
            if clean_up and stem == "drums":
                rows = _one_key(rows, removed)
            rows = _drop_ghosts(rows, removed)
            for p, line in rows:
                if line.kept and len(p.notes) < least:
                    line.kept, line.reason = False, "Too few notes for a part"
            if split and stem in SPLIT_STEMS:
                rows = _split_chords(stem, rows)
        by_stem[stem] = rows
    if clean_up:
        _second_bass(by_stem)
    if clean_up and level is not None and len(by_stem) > 1:
        by_stem = _drop_leaks(by_stem, level, removed, least)
    for stem, rows in by_stem.items():
        for p, line in rows:
            if len(p.notes) == 0 and line.kept:
                line.kept, line.reason = False, "No notes"
        kept_here = [p for p, line in rows if line.kept]
        for p, line in rows:
            line.name = line.name or track_name(stem, p, alone=line.kept and len(kept_here) == 1)
            line.notes = int(len(p.notes)) if line.kept else line.notes
            out.append((stem, p, line))
            for host, notes, why in removed:
                if host is line and line.kept and len(notes):
                    out.append((stem, Part(p.name, p.program, notes, p.is_drum, p.group),
                                MergeLine(stem, line.name, int(len(notes)), False, why)))
    return out


def _drop_strikes(stem: str, rows, rise, removed):
    """Notes that start where their pitch does not get louder: an earlier note still sounds. Not in the Vocals track: a
    singer goes from note to note without a strike."""
    out = []
    for p, line in rows:
        notes = np.asarray(p.notes, np.float64).reshape(-1, 4)
        if not line.kept or p.is_drum or len(notes) < MIN_NOTES:
            out.append((p, line))
            continue
        notes = notes[np.argsort(notes[:, 0], kind="stable")].copy()
        false = np.zeros(len(notes), bool)
        sure = STRIKE_SURE * float(np.median(notes[:, 3]))
        last: dict[int, int] = {}                          # pitch -> the last real note of this pitch
        for k, (on, off, pitch, v) in enumerate(notes):
            before = last.get(int(pitch))
            up = None
            if v < sure and before is not None and notes[before, 1] >= on - STRIKE_GAP:
                up = rise(stem, p.group, on, int(pitch))
            if up is None or up >= STRIKE_DB:
                last[int(pitch)] = k
                continue
            false[k] = True
            notes[before, 1] = max(notes[before, 1], off)
        if false.any():
            removed.append((line, notes[false], "Second strikes that are not in the recording"))      # an earlier note still sounds
            p = replace(p, notes=notes[~false])
        out.append((p, line))
    return out


def _one_key(rows, removed):
    """One key for each drum hit: one kind of snare, one kind of hi-hat at a time, and no shaker that is only the hi-hat again."""
    out = []
    for p, line in rows:
        notes = np.asarray(p.notes, np.float64).reshape(-1, 4)
        if not line.kept or not p.is_drum or not len(notes):
            out.append((p, line))
            continue
        notes, again = notes.copy(), np.zeros(len(notes), bool)
        at, key = notes[:, 0], notes[:, 2].astype(int)
        both = [np.flatnonzero(key == k) for k in SNARES]
        if all(map(len, both)):
            main, other = sorted(both, key=lambda b: -notes[b, 3].sum())
            same = _near(at[other], at[main])
            if same.mean() >= SAME_PART:
                again[other[same]] = True
                notes[other, 2] = key[main[0]]
        for i, k in enumerate(HATS[1:], 1):
            hat = np.flatnonzero(key == k)
            again[hat[_near(at[hat], at[np.isin(key, HATS[:i])])]] = True
        for k in SHAKERS:
            shaker, hats = np.flatnonzero(key == k), np.isin(key, HATS)
            if len(shaker) and _near(at[shaker], at[hats]).mean() >= SHADOW and (
                    np.median(notes[shaker, 3]) < LOUDER * np.median(notes[hats, 3])):
                again[shaker] = True
        if again.any():
            removed.append((line, notes[again], "Drum hits that were written two times"))
            p = replace(p, notes=notes[~again])
        out.append((p, line))
    return out


def _near(a: np.ndarray, b: np.ndarray, seconds: float = HIT_S) -> np.ndarray:
    """For each time of a: True when there is a time of b within this time."""
    if not len(b):
        return np.zeros(len(a), bool)
    b = np.sort(b)
    j = np.searchsorted(b, a)
    return np.minimum(np.abs(a - b[np.maximum(j - 1, 0)]), np.abs(b[np.minimum(j, len(b) - 1)] - a)) <= seconds


def _drop_ghosts(rows, removed):
    """Ghost notes out of each pitched part: very short, much less sure than the part's other notes, and alone."""
    out = []
    for p, line in rows:
        notes = np.asarray(p.notes, np.float64).reshape(-1, 4)
        if not line.kept or p.is_drum or len(notes) < MIN_NOTES:
            out.append((p, line))
            continue
        on = notes[:, 0]
        order = np.argsort(on, kind="stable")
        s = on[order]
        gap_before = np.diff(s, prepend=-np.inf)
        gap_after = np.diff(s, append=np.inf)
        alone = np.zeros(len(notes), bool)
        alone[order] = (gap_before > GHOST_ALONE) & (gap_after > GHOST_ALONE)
        ghost = alone & (notes[:, 1] - notes[:, 0] < GHOST_S) & (notes[:, 3] < GHOST_SURE * np.median(notes[:, 3]))
        if ghost.any():
            removed.append((line, notes[ghost], "Ghost notes: very short, with no other notes near them"))
            p = replace(p, notes=notes[~ghost])
        out.append((p, line))
    return out


def _drop_leaks(by_stem: dict, level, removed, least: int) -> dict:
    """A note that another track plays at the same pitch and time, much louder, is that track's instrument heard here.
    All decisions are made first, then applied, so the order of the tracks does not matter."""
    pitched = [(stem, i, p) for stem, rows in by_stem.items() if stem not in ("drums", "song")
               for i, (p, line) in enumerate(rows) if line.kept and not p.is_drum and len(p.notes)]
    cut: dict[tuple[str, int], tuple[np.ndarray, set]] = {}
    for stem, i, p in pitched:
        a = np.asarray(p.notes, np.float64).reshape(-1, 4)
        drop = np.zeros(len(a), bool)
        sources: set[str] = set()
        for other, _j, q in pitched:
            if other == stem:                           # lead/backing, left/right: their own checks
                continue
            b = np.asarray(q.notes, np.float64).reshape(-1, 4)
            for k in np.flatnonzero(same_notes(a, b) & ~drop):
                on, pitch = a[k, 0], int(a[k, 2])
                here, there = level(stem, p.group, on, pitch), level(other, q.group, on, pitch)
                if here is not None and there and here <= LEAK_RATIO * there:
                    drop[k] = True
                    sources.add(stem_title(other))
        if drop.any():
            cut[(stem, i)] = (drop, sources)
    for (stem, i), (drop, sources) in cut.items():
        p, line = by_stem[stem][i]
        notes = np.asarray(p.notes, np.float64).reshape(-1, 4)
        names = " and ".join(sorted(sources))
        why = f"Notes that leaked in from the {names} track"
        removed.append((line, notes[drop], why))
        by_stem[stem][i] = (replace(p, notes=notes[~drop]), line)
        if len(notes) - drop.sum() < least:                     # what is left is no part: the whole track is this leak
            line.kept, line.reason = False, why
    return by_stem


def _groups(rows):
    """rows in groups of the same Part.group, in the order of first appearance."""
    order: dict[str, list] = {}
    for r in rows:
        order.setdefault(r[0].group, []).append(r)
    return list(order.values())


def same_notes(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """For each note of a: True when b has a note of the same pitch that starts within SAME_ONSET."""
    a = np.asarray(a, np.float64).reshape(-1, 4)
    b = np.asarray(b, np.float64).reshape(-1, 4)
    out = np.zeros(len(a), bool)
    if not len(a) or not len(b):
        return out
    for pitch in np.unique(a[:, 2]):
        on_b = np.sort(b[b[:, 2] == pitch, 0])
        if not len(on_b):
            continue
        idx = np.flatnonzero(a[:, 2] == pitch)
        on_a = a[idx, 0]
        j = np.clip(np.searchsorted(on_b, on_a), 1, len(on_b)) - 1
        near = np.minimum(np.abs(on_b[j] - on_a), np.abs(on_b[np.minimum(j + 1, len(on_b) - 1)] - on_a))
        out[idx] = near <= SAME_ONSET
    return out


def _all(rows) -> np.ndarray:
    return np.concatenate([np.asarray(p.notes, np.float64).reshape(-1, 4) for p, _ in rows])


def _sides(rows, one: str, two: str) -> tuple[list, list]:
    """The parts of both halves of a split track, the one with the most notes first. The note writer can find two instruments in one half."""
    return tuple(sorted((r for r in rows if r[0].group == g and r[1].kept and not r[0].is_drum), key=lambda r: -len(r[0].notes)) for g in (one, two))


def _as_one(rows, stays: list, goes: list, why: str, into: str, more: np.ndarray):
    """The two halves are one instrument: the parts of `goes` are not in the file; their new notes (more) go to the first part of `stays`."""
    halves, gone = {id(line) for _, line in stays + goes}, {id(line) for _, line in goes}
    for _, line in goes:
        line.kept, line.into, line.reason = False, into, why
    return [(replace(p, notes=fold(p.notes, more)[0] if line is stays[0][1] else p.notes, group=""), line)
            if id(line) in halves - gone else (p, line) for p, line in rows]


def _partner(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """For each note of b: the number of the same note in a (pitch, and a start within SAME_ONSET), -1 when there is none."""
    out = np.full(len(b), -1)
    for pitch in np.unique(b[:, 2]):
        there, here = np.flatnonzero(a[:, 2] == pitch), np.flatnonzero(b[:, 2] == pitch)
        if len(there):
            far = np.abs(a[there, 0][None] - b[here, 0][:, None])
            k = far.argmin(1)
            out[here] = np.where(far[np.arange(len(here)), k] <= SAME_ONSET, there[k], -1)
    return out


def _join_sides(stem: str, rows, level):
    """Left and right guitar: notes in both channels stay in the louder one. Mostly the same notes, or one side with
    almost nothing: one guitar, so the two sides become one part again."""
    left, right = _sides(rows, "left", "right")
    if not left or not right:
        return [(replace(p, group="") if p.group in ("left", "right") else p, line) for p, line in rows]
    a, b = _all(left), _all(right)
    a_in_b, b_in_a = same_notes(a, b), same_notes(b, a)        # per note of a / of b: the other side has it too
    total = len(a) + len(b) - int(a_in_b.sum())
    smaller = min(len(a), len(b))
    shared = max(int(a_in_b.sum()), int(b_in_a.sum())) / smaller if smaller else 1.0
    if shared >= SAME_PART or smaller < MIN_SIDE * max(1, total):
        stays, goes = (left, right) if len(a) >= len(b) else (right, left)
        why = "The same guitar in both channels" if shared >= SAME_PART else "The same guitar, heard on the other side"
        return _as_one(rows, stays, goes, why, stem_title(stem), _new(_all(stays), _all(goes)))
    # two guitars: a note heard in both channels belongs to the side where it is louder. (Its velocity says only how sure the note writer is)
    keep_a, keep_b, twin = np.ones(len(a), bool), np.ones(len(b), bool), _partner(a, b)
    for k in np.flatnonzero(twin >= 0):
        m = twin[k]
        here = [level(stem, side, a[m, 0], int(a[m, 2])) if level is not None else None for side in ("left", "right")]
        here = here if None not in here else (a[m, 3], b[k, 3])
        if here[0] >= here[1]:
            keep_b[k] = False
        else:
            keep_a[m] = False
    return _only(rows, (left, keep_a), (right, keep_b))


def _only(rows, *sides):
    """The rows with only some notes of each half: (its parts, for each note of `_all` of them: it stays)."""
    new = {}
    for parts, keep in sides:
        at = 0
        for p, line in parts:
            new[id(line)] = replace(p, notes=np.asarray(p.notes, np.float64).reshape(-1, 4)[keep[at: at + len(p.notes)]])
            at += len(p.notes)
    return [(new.get(id(line), p), line) for p, line in rows]


def heard_in(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """For each note of b: True when a has a note of the same pitch that sounds when it starts (from SAME_ONSET before
    that note starts to ECHO_S past its end). For voices: the same voice sung twice (a double), or its echo."""
    a = np.asarray(a, np.float64).reshape(-1, 4)
    b = np.asarray(b, np.float64).reshape(-1, 4)
    out = np.zeros(len(b), bool)
    for pitch in np.unique(b[:, 2]) if len(a) else []:
        here = a[a[:, 2] == pitch]
        if not len(here):
            continue
        idx = np.flatnonzero(b[:, 2] == pitch)
        on = b[idx, 0][:, None]
        out[idx] = ((on >= here[None, :, 0] - SAME_ONSET) & (on <= here[None, :, 1] + ECHO_S)).any(axis=1)
    return out


def _join_voices(stem: str, rows, level, removed):
    """Lead and backing vocals. The voices model puts all that is not the lead voice into the backing part: real backing
    singers, but also the lead sung a second time (a double), its echo and its reverb. When most backing notes are lead
    notes again, there is one singer: the two parts become one part. Otherwise a backing note that the lead also sings
    is left out of the backing part when it is not louder there."""
    lead, back = _sides(rows, "lead", "backing")
    if not lead or not back:
        return rows
    a, b = _all(lead), _all(back)
    echo = heard_in(a, b)
    if not len(b) or float(echo.mean()) >= SAME_PART:
        return _as_one(rows, lead, back, "The lead voice again, or its echo", stem_title(stem), _new(a, b[~echo]))
    drop = np.zeros(len(b), bool)
    for k in np.flatnonzero(echo):
        on, pitch = b[k, 0], int(b[k, 2])
        here = level(stem, "backing", on, pitch) if level is not None else None
        there = level(stem, "lead", on, pitch) if level is not None else None
        drop[k] = here is None or there is None or here <= there
    if drop.any():
        removed.append((back[0][1], b[drop], "The lead voice, heard in the backing part"))
        rows = _only(rows, (back, ~drop))
    return rows


def chord_mask(notes: np.ndarray) -> np.ndarray:
    """True for the notes that are part of a chord: CHORD_NOTES or more notes that start within CHORD_GAP. One or two
    notes between chords less than 0.6 s away on both sides, and not above the top notes of those chords, are a chord
    with notes not heard (a strum that missed strings); a note above them is the melody."""
    notes = np.asarray(notes, np.float64).reshape(-1, 4)
    n = len(notes)
    if not n:
        return np.zeros(0, bool)
    order = np.argsort(notes[:, 0], kind="stable")
    on = notes[order, 0]
    clusters, start = [], 0
    for i in range(1, n + 1):
        if i == n or on[i] - on[start] > CHORD_GAP:
            clusters.append((start, i))
            start = i
    big = [e - s >= CHORD_NOTES for s, e in clusters]
    pitch = notes[order, 2]
    chord_on = np.array([on[s] for (s, _), b in zip(clusters, big) if b])
    chord_top = np.array([pitch[s:e].max() for (s, e), b in zip(clusters, big) if b])
    mask_sorted = np.zeros(n, bool)
    for (s, e), b in zip(clusters, big):
        if not b and len(chord_on) and e - s <= 2:
            k = int(np.searchsorted(chord_on, on[s]))
            if 0 < k < len(chord_on):
                b = (on[s] - chord_on[k - 1] <= 0.6 and chord_on[k] - on[s] <= 0.6
                     and pitch[s:e].max() <= min(chord_top[k - 1], chord_top[k]))
        mask_sorted[s:e] = b
    mask = np.zeros(n, bool)
    mask[order] = mask_sorted
    return mask


def _together(notes: np.ndarray) -> list[np.ndarray]:
    """The notes in groups that start together (CHORD_GAP), each group from low to high."""
    order = np.lexsort((notes[:, 2], notes[:, 0]))
    out, start = [], 0
    for i in range(1, len(order) + 1):
        if i == len(order) or notes[order[i], 0] - notes[order[start], 0] > CHORD_GAP:
            group = order[start:i]
            out.append(group[np.argsort(notes[group, 2], kind="stable")])
            start = i
    return out


def _is_tune(x: np.ndarray) -> bool:
    """Do these notes, one after the other, make a tune? (TUNE_NOTES of them, or a short phrase)"""
    steps, pause = np.abs(np.diff(x[:, 2])), np.maximum(np.diff(x[:, 0]), 0.05)
    rings = np.clip(x[:-1, 1] - x[1:, 0], 0, None) > 0.5 * pause
    back = [x[k, 2] in x[max(0, k - 4): k - 1, 2] for k in range(2, len(x))]
    return bool(np.mean((steps >= 1) & (steps <= 2)) >= TUNE_STEPS and np.mean(steps >= 5) <= TUNE_LEAPS and rings.mean() <= TUNE_RINGS
                and np.mean(back) <= TUNE_BACK and len(np.unique(x[:, 2] % 12)) >= min(TUNE_KEYS, len(x) // 2))


def tune_mask(notes: np.ndarray) -> np.ndarray:
    """True for the notes of a tune over the chords. Measured with the true notes of 100 songs (EXPERTS): 90 % of these notes are the lead guitar; the
    rule before it, "each single note", had 25 %."""
    notes = np.asarray(notes, np.float64).reshape(-1, 4)
    out = np.zeros(len(notes), bool)
    groups = _together(notes)
    if len(groups) < TUNE_NOTES:
        return out
    start = np.array([notes[g[0], 0] for g in groups])
    tops = np.full(len(groups), np.nan)                              # the top note of each chord, without a tune on top of it
    for k, g in enumerate(groups):
        if len(g) > 1:
            high, next_ = notes[g[-1], 2], notes[g[-2], 2]
            tops[k] = next_ if high - next_ >= TUNE_APART else high
    found = []
    for k, g in enumerate(groups):
        near = tops[np.searchsorted(start, start[k] - TUNE_NEAR): np.searchsorted(start, start[k] + TUNE_NEAR, "right")]
        near = near[~np.isnan(near)]
        chords = float(np.percentile(near, 75)) if len(near) > 1 else -np.inf
        if notes[g[-1], 2] >= chords + TUNE_ABOVE and (len(g) <= 2 or len(near) > 1):
            found.append(int(g[-1]))
    line = np.array(found, int)
    for phrase in np.split(line, np.flatnonzero(np.diff(notes[line, 0]) > TUNE_PAUSE) + 1):
        if len(phrase) < 6:
            continue
        yes, all_ = np.zeros(len(phrase)), np.zeros(len(phrase))
        for i in range(max(1, len(phrase) - TUNE_NOTES + 1)):
            yes[i: i + TUNE_NOTES] += _is_tune(notes[phrase[i: i + TUNE_NOTES]])
            all_[i: i + TUNE_NOTES] += 1
        out[phrase if yes.sum() >= 0.35 * all_.sum() else phrase[yes >= 0.8 * all_]] = True
    return out


def _split_chords(stem: str, rows):
    """One Guitar or Piano part that plays a tune over chords -> a melody part and a chords part."""
    pitched = [r for r in rows if r[1].kept and not r[0].is_drum and r[0].program not in FAMILIES["bass"][0]]
    if len(pitched) != 1 or pitched[0][0].group:
        return rows
    p, line = pitched[0]
    notes = np.asarray(p.notes, np.float64).reshape(-1, 4)
    tune = tune_mask(notes)
    n_chords, n_melody = int((~tune).sum()), int(tune.sum())
    if min(n_chords, n_melody) < MIN_SPLIT_NOTES or n_melody < MIN_TUNE * len(notes):
        return rows
    if sum(len(g) for g in _together(notes[~tune]) if len(g) > 1) < CHORDS_SHARE * n_chords:
        return rows
    i = next(k for k, r in enumerate(rows) if r[1] is line)
    melody = replace(p, notes=notes[tune], group="melody")
    chords = replace(p, notes=notes[~tune], group="chords")
    line.notes = n_melody
    extra = MergeLine(stem, "", n_chords, True)
    return rows[:i] + [(melody, line), (chords, extra)] + rows[i + 1:]


def _one_bass(stem: str, rows, level, voice, removed):
    """The Bass track holds one bass: one part, one note at a time. The note writer hears each track at the same loudness, so there it also writes
    the voice, the guitars and the strings that leaked in, 25 to 50 dB softer, and it often gives the bass itself another name ("synth lead").
    Up to 0.39 the part with the most notes became the bass: in 5 of 24 songs, this was a leak (EXPERTS). Now the loudness says what is the bass."""
    pitched = [r for r in rows if r[1].kept and not r[0].is_drum and len(r[0].notes)]
    if not pitched:
        return rows
    x = np.concatenate([np.asarray(p.notes, np.float64).reshape(-1, 4) for p, _ in pitched])
    who = np.repeat(np.arange(len(pitched)), [len(p.notes) for p, _ in pitched])
    order = np.lexsort((x[:, 2], x[:, 0]))
    x, who = x[order].copy(), who[order]
    keep, group = np.ones(len(x), bool), pitched[0][0].group
    loud = [level(stem, group, on, int(pitch)) for on, _, pitch, _ in x] if level is not None else [None]
    if None not in loud:
        soft = 20 * np.log10(max(float(np.percentile(loud, 95)), 1e-7) / np.maximum(loud, 1e-7))       # dB under the loud notes
        keep = soft < BASS_SOFT
        keep &= (x[:, 2] <= np.percentile(x[keep, 2], 25) + BASS_HIGH) | (soft < BASS_HIGH_SOFT)
    high = keep & (x[:, 2] > np.percentile(x[keep, 2], 25) + BASS_HIGH)
    for k in np.flatnonzero(high):                                 # a high note while the bass plays a low one
        keep[k] = not (keep & ~high & (x[:, 0] <= x[k, 0] + CHORD_GAP) & (x[:, 1] > x[k, 0] + 0.03)).any()
    for k in np.flatnonzero(keep):                                 # two notes that start together: the lower one, except when it is much less sure
        for m in np.flatnonzero(keep[k + 1:] & (x[k + 1:, 0] - x[k, 0] <= CHORD_GAP)) + k + 1:
            low, high = (k, m) if x[k, 2] <= x[m, 2] else (m, k)
            keep[high if x[low, 3] >= BASS_SURE * x[high, 3] else low] = False
            if not keep[k]:
                break
    host = max(range(len(pitched)), key=lambda i: (pitched[i][0].program in FAMILIES[stem][0], int(keep[who == i].sum())))
    notes = x[keep]
    if voice is not None and (heard := voice(stem, group)) is not None:
        notes[:, 2] = in_octave(notes, heard)
    notes[:-1, 1] = np.maximum(np.minimum(notes[:-1, 1], notes[1:, 0]), notes[:-1, 0] + 0.03)
    out = []
    for p, line in rows:
        i = next((i for i, r in enumerate(pitched) if r[1] is line), None)
        if i == host:
            if (~keep & (who == i)).any():
                removed.append((line, x[~keep & (who == i)], "Other instruments that leaked into the Bass track"))
            named = p.program in FAMILIES[stem][0]
            p = replace(p, notes=notes, name=p.name if named else stem_title(stem).lower(), program=p.program if named else FAMILIES[stem][1])
        elif i is not None:
            added, left = int((keep & (who == i)).sum()), int((~keep & (who == i)).sum())
            line.kept, line.into, line.name = False, stem_title(stem), track_name(stem, p)
            line.reason = f"{added:,} notes added" + (f", {left:,} left out" if left else "")
        out.append((p, line))
    return out


def _drop_soft(stem: str, rows, level, removed):
    """The Vocals track without the notes that are much softer than the singer (VOICE_SOFT): the instruments that leaked in, which the writer hears
    above all where nobody sings."""
    out = []
    for p, line in rows:
        x = np.asarray(p.notes, np.float64).reshape(-1, 4)
        if level is not None and line.kept and not p.is_drum and len(x):
            moments = lambda on, off: np.arange(on, max(on + 0.01, min(off, on + VOICE_S)), 0.06)
            loud = [[level(stem, p.group, t, int(pitch)) for t in moments(on, off)] for on, off, pitch, _ in x]
            loud = np.array([max((v for v in row if v), default=1e-7) for row in loud])      # a singer gets loud slowly: the loudest moment
            soft = 20 * np.log10(np.percentile(loud, 95) / loud) > VOICE_SOFT
            if soft.any():
                removed.append((line, x[soft], "Instruments that leaked into the Vocals track"))
                p = replace(p, notes=x[~soft])
        out.append((p, line))
    return out


def _one_singer(stem: str, rows, voice, removed):
    """The lead vocals with the notes of one singer (singer.sing), in one part. Backing vocals are many voices: they keep their notes."""
    out = []
    for group in _groups(rows):
        parts = [r for r in group if r[1].kept and not r[0].is_drum and len(r[0].notes)]
        heard = voice(stem, group[0][0].group) if parts and group[0][0].group != "backing" else None
        x, sung = (_all(parts), None) if parts else (None, None)
        if heard is not None:
            sung = sing(x, heard)
            if (sung[:, 1] - sung[:, 0]).sum() < SUNG * (x[:, 1] - x[:, 0]).sum():       # a choir, or an instrument
                sung = None
        host = max(parts, key=lambda r: len(r[0].notes))[1] if sung is not None else None
        for p, line in group:
            if line is host:
                lost = ~same_notes(x, sung)
                if lost.any():
                    removed.append((line, x[lost], "Notes that the singer does not sing"))
                p = replace(p, notes=sung)
            elif host is not None and any(line is r[1] for r in parts):                  # "synth voice" next to "voice": the same singer
                line.kept, line.into, line.name = False, stem_title(stem), track_name(stem, p)
                line.reason = "The same singer"
            out.append((p, line))
    return out


def _second_bass(by_stem: dict[str, list]):
    """A "double bass" in the Other track of a song that has its bass in the Bass track: the low notes of the piano or the guitar (67 of 75 in a test
    song). They go to the instrument of that track that plays at the same time. Changes the rows."""
    rows, family = by_stem.get("other", []), FAMILIES["bass"][0]
    if not any(line.kept for _, line in by_stem.get("bass", [])):
        return
    for i in [i for i, (p, line) in enumerate(rows) if line.kept and not p.is_drum and p.program in family]:
        p, line = rows[i]
        at = np.sort(np.asarray(p.notes, np.float64).reshape(-1, 4)[:, 0])
        hosts = {j: _near(np.asarray(q.notes, np.float64).reshape(-1, 4)[:, 0], at, 1.0).sum() for j, (q, other) in enumerate(rows)
                 if other.kept and not q.is_drum and q.program in LOW_NOTES}
        if not hosts or not max(hosts.values()):
            continue
        j = max(hosts, key=hosts.get)
        notes, added = fold(rows[j][0].notes, p.notes)
        line.kept, line.into, line.name = False, track_name("other", rows[j][0]), track_name("other", p)
        line.reason = f"{added:,} notes added"
        rows[j] = (replace(rows[j][0], notes=notes), rows[j][1])


def _bass_apart(rows: list[tuple[Part, MergeLine]]) -> list[tuple[Part, MergeLine]]:
    """The bass in the Guitar track of a song with an empty Bass track, as one part: the separation can put it there ("This Magic Moment", Ben E.
    King). The rest of its rows (a guitar with a left and a right side has it two times) go into the first one. []: no bass."""
    basses = [(p, line) for p, line in rows if line.kept and not p.is_drum and p.program in FAMILIES["bass"][0]]
    basses.sort(key=lambda r: -len(r[0].notes))
    if sum(len(p.notes) for p, _ in basses) < MIN_NOTES:
        return []
    (first, line), *rest = basses
    notes = first.notes
    for p, other in rest:
        notes, _ = fold(notes, p.notes)
        other.kept, other.into, other.reason = False, first.name, "The same instrument"
    return [(replace(first, notes=notes, group=""), line), *rest]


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
        line.reason = f"{added:,} notes added"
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
        base = daw_name(line.name)
        name, n = base, 2
        while name in used:                       # two parts with the same name: "Guitar acoustic 2"
            name, n = f"{base} {n}", n + 1
        used.add(name)
        ins = pretty_midi.Instrument(program=int(p.program), is_drum=p.is_drum, name=name)      # for drums: the kit
        if p.pan != 64:
            ins.control_changes.append(pretty_midi.ControlChange(10, int(p.pan), 0.0))
        for on, off, pitch, vel in np.asarray(p.notes, np.float64):
            if off <= on:
                off = on + 0.03
            ins.notes.append(pretty_midi.Note(velocity=int(max(1, min(127, vel))), pitch=int(max(0, min(127, pitch))),
                                              start=float(on), end=float(off)))
        ins.pitch_bends = [pretty_midi.PitchBend(value, t) for t, value in p.bends]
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
