"""The sections of a song as a style for a Yamaha keyboard: the choice of the user, the notes, sounds and volumes, the data for the style page,
and the MIDI file for Yamaha's MIDI Song to Style app (`midi`). `stylefile.py` writes the style file itself.

The app can take the sections and the parts of the style from texts in the file ("Utilize Song Meta Events for assigning
Sections/Parts" in its settings; MIDI Song to Style Owner's Manual, page 32). The MIDI file has these texts:
- a Marker at the start of each section ("Intro 1", "Main A", "Fill A", ...) and "End of Section" after the last one;
- a Track Name for each part of the style ("Rhy1", "Rhy2", "Bass", "Chd1", "Chd2", "Pad", "Phr1", "Phr2").

The sounds have standard numbers (keyboards.is_standard), so that the app finds the correct instrument for each part.
The file has the whole song, and each section is at its place in the song. Each bar starts exactly on a bar line, at one tempo. The notes go
to the exact places of the song's own rhythm (also a swing), so no note falls out of a section because it started 5 ms before the bar line. A
note that is still held when a section starts is played again at its start: in a loop, it would be missing.

SongToMIDI has no connection with Yamaha. This module writes standard MIDI only.
"""
from __future__ import annotations

import functools
import io
import re
import threading
from collections import defaultdict
from itertools import combinations, pairwise

import numpy as np

from . import balance, bends, drummer, joins, keyboards, library, steps, variations
from . import chords as C
from .audio import read_part
from .balance import family
from .beats import on_the_line, placed, song_rhythm
from .merge import chord_mask, same_notes
from .variations import CRASHES, FADE, FILL_HITS, KICKS, NAMES, ONE_BAR, SNARES, TOMS, tonic

PPQ = 480
# part, name in the window, MIDI channel (0 = channel 1): the channels that a style file uses
PARTS = [("Rhy1", "Rhythm 1", 8), ("Rhy2", "Rhythm 2", 9), ("Bass", "Bass", 10), ("Chd1", "Chord 1", 11),
         ("Chd2", "Chord 2", 12), ("Pad", "Pad", 13), ("Phr1", "Phrase 1", 14), ("Phr2", "Phrase 2", 15)]
DRUM_PARTS = ("Rhy1", "Rhy2")
# The models that MIDI Song to Style 1.2.0 lists, and the PSR-SX900, PSR-SX700 and Genos: Yamaha has a list of their sounds for the app
KEYBOARDS = ["PSR-SX720", "PSR-SX920", "PSR-SX620", "PSR-SX900", "PSR-SX700", "PSR-SX600", "Genos2", "Genos", "PSR-A5000",
             "PSR-A700", "PSR-E583", "PSR-E483", "PSR-E383", "PSR-EW320", "PSR-I300", "EZ-310"]
NO_KEYBOARD = "none"
# Drum sounds that are not part of a drum kit: a player can switch them off with Rhythm 1
PERCUSSION = {39, 54, 56, 58} | set(range(60, 88))
LEVEL_MAX = 84.2               # dB: the user can move a level slider from one end to the other (volume 1 to 127)
LONGEST = 32                   # bars: a style has no longer sections (Style Creator, Pattern Length)
PLAN = 19                      # which rules chose the buttons (variations.py): a song with an older number gets the new ones (renew)
ROUNDS = 8                     # times that the buttons and the instruments are chosen at most, until the result is good (_buttons)
PERCUSSION_MIN = 16            # fewer hits than this stay with the drum kit

GM = """Grand Piano|Bright Piano|Electric Grand|Honky-tonk|E.Piano 1|E.Piano 2|Harpsichord|Clavi|Celesta|Glockenspiel|
Music Box|Vibraphone|Marimba|Xylophone|Tubular Bells|Dulcimer|Drawbar Organ|Percussive Organ|Rock Organ|Church Organ|
Reed Organ|Accordion|Harmonica|Tango Accordion|Nylon Guitar|Steel Guitar|Jazz Guitar|Clean Guitar|Muted Guitar|
Overdriven Guitar|Distortion Guitar|Guitar Harmonics|Acoustic Bass|Finger Bass|Pick Bass|Fretless Bass|Slap Bass 1|
Slap Bass 2|Synth Bass 1|Synth Bass 2|Violin|Viola|Cello|Contrabass|Tremolo Strings|Pizzicato Strings|Orchestral Harp|
Timpani|Strings 1|Strings 2|Synth Strings 1|Synth Strings 2|Choir Aahs|Voice Oohs|Synth Voice|Orchestra Hit|Trumpet|
Trombone|Tuba|Muted Trumpet|French Horn|Brass Section|Synth Brass 1|Synth Brass 2|Soprano Sax|Alto Sax|Tenor Sax|
Baritone Sax|Oboe|English Horn|Bassoon|Clarinet|Piccolo|Flute|Recorder|Pan Flute|Blown Bottle|Shakuhachi|Whistle|
Ocarina|Square Lead|Sawtooth Lead|Calliope Lead|Chiff Lead|Charang Lead|Voice Lead|Fifths Lead|Bass & Lead|New Age Pad|
Warm Pad|Polysynth Pad|Choir Pad|Bowed Pad|Metallic Pad|Halo Pad|Sweep Pad|Rain|Sound Track|Crystal|Atmosphere|
Brightness|Goblins|Echoes|Sci-Fi|Sitar|Banjo|Shamisen|Koto|Kalimba|Bagpipe|Fiddle|Shanai|Tinkle Bell|Agogo|
Steel Drums|Woodblock|Taiko Drum|Melodic Tom|Synth Drum|Reverse Cymbal|Fret Noise|Breath Noise|Seashore|Bird Tweet|
Telephone Ring|Helicopter|Applause|Gunshot""".replace("\n", "").split("|")

# the drum kits of a keyboard whose list SongToMIDI does not know (XG): (name, number, kind)
_XG_KITS = [("Standard Kit", 1, "kit"), ("Room Kit", 9, "roomkit"), ("Rock Kit", 17, "rockkit"), ("Electro Kit", 25, "electrokit"),
            ("Analog Kit", 26, "808kit"), ("Dance Kit", 28, "dancekit"), ("Jazz Kit", 33, "jazzkit"), ("Brush Kit", 41, "brushkit")]
_BASIC = "Basic sounds"


def groups(keyboard: str, drums: bool) -> list[tuple[str, list[dict]]]:
    """Every sound of the keyboard that a part can have: [(group, [{"id": "MSB/LSB/program (1 to 128)", "name"}])]."""
    known = keyboards.groups(keyboard)
    if not known:
        return [("Drum kits", [{"id": f"127/0/{pc}", "name": name} for name, pc, _ in _XG_KITS])] if drums else [
            (_BASIC, [{"id": f"0/0/{p + 1}", "name": name} for p, name in enumerate(GM)])]
    return [(group, [{"id": keyboards.sound_id(row), "name": row[0]} for row in rows]) for group, rows in known
            if (group == keyboards.KIT_GROUP) == drums]


def voices(keyboard: str, track: dict, standard: bool = False) -> list[dict]:
    """The sounds of the keyboard that are nearest to the song, the best one first: {"id", "name", "group", "kind"}. track: one of
    raw["tracks"]. standard: for Yamaha's app, which does not know all sounds of the keyboard."""
    drums, program = track["drums"], track["program"]
    kinds = _kinds_of(track)
    if keyboards.groups(keyboard):
        where = {keyboards.sound_id(row): group for group, rows in keyboards.groups(keyboard) for row in rows}
        out = [{"id": keyboards.sound_id(row), "name": row[0], "group": where[keyboards.sound_id(row)], "kind": kind}
               for row, kind in keyboards.nearest(keyboard, kinds, standard)]
        if out:
            return out
        # a kind that this keyboard does not have: the basic sound with the same number, or the first kit
        row = next((v for group, rows in groups(keyboard, drums) for v in rows if drums or v["id"] == f"0/0/{program + 1}"), None)
        if row:
            return [{**row, "group": where[row["id"]], "kind": kinds[0] if kinds else ""}]
    if drums:
        order = {kind: i for i, kind in enumerate(kinds)}
        return [{"id": f"127/0/{pc}", "name": name, "group": "Drum kits", "kind": kind}
                for name, pc, kind in sorted(_XG_KITS, key=lambda k: order.get(k[2], 99))][: keyboards.NEAREST]
    programs = list(dict.fromkeys([library.index()[k]["program"] for k in kinds] or [program]))
    return [{"id": f"0/0/{p + 1}", "name": GM[p], "group": _BASIC, "kind": library.by_program().get(p, "")} for p in programs[: keyboards.NEAREST]]


def _kinds_of(track: dict) -> list[str]:
    """The kinds of sound of a track, the nearest to the recording first. A song from an old version was not heard: its number counts."""
    near, program = list(track.get("near") or ()), track["program"]
    if track["drums"]:
        return list(dict.fromkeys([*near, *sounds_kits(program)]))
    usual = library.usual(program)
    return list(dict.fromkeys(near + usual if near else sorted(usual, key=lambda k: library.index()[k]["program"] != program)))


def sounds_kits(program: int) -> list[str]:
    """The kinds of kit for the number of a kit in the MIDI file (an older song in the history has no list of kinds)."""
    first = next((k for k, row in library.index().items() if row.get("kit") and row["program"] == program), "kit")
    return list(dict.fromkeys([first, "kit", "roomkit", "rockkit"]))


def _voice(vid: str, keyboard: str, track: dict) -> tuple[int, int, int]:
    """The sound of a track as (MSB, LSB, program 0 to 127): the one that the user chose, if the keyboard has it, or the nearest one."""
    if vid not in _ids(keyboard, track["drums"]):
        vid = voices(keyboard, track)[0]["id"]
    msb, lsb, pc = (int(x) for x in vid.split("/"))
    return msb, lsb, pc - 1


@functools.lru_cache(16)
def _ids(keyboard: str, drums: bool) -> frozenset[str]:
    return frozenset(v["id"] for _, rows in groups(keyboard, drums) for v in rows)


# ---- the parts of the style ------------------------------------------------------------------------------------------

def tracks_of(planned) -> list[dict]:
    """The tracks of the MIDI file as the tracks that a style can use: a drum track with much percussion becomes two."""
    out = []
    for stem, p, line in planned:
        notes = np.asarray(p.notes, np.float64).reshape(-1, 4)
        if not line.kept or not len(notes):
            continue
        rows = [(line.name, notes)]
        if p.is_drum:
            extra = np.isin(notes[:, 2].astype(int), list(PERCUSSION))
            if extra.sum() >= PERCUSSION_MIN and (~extra).sum() >= PERCUSSION_MIN:
                rows = [(line.name, notes[~extra]), ("Percussion", notes[extra])]
        for name, x in rows:
            out.append({"id": len(out), "name": name, "stem": stem, "drums": bool(p.is_drum),
                        "program": int(p.program), "pan": int(p.pan), "near": list(p.near), "sure": bool(p.sure), "notes": x,
                        **({"bends": [[round(t, 4), v] for t, v in p.bends]} if p.bends else {})})
    return out


def presence(tracks: list[dict], spans, loud: dict | None = None) -> dict[int, np.ndarray]:
    """In which half beats of the style each track sounds, 0 (silent) to 1. spans: [(the times of the half beats, the number of the bar in the
    song for each one)] of the sections; loud: how loud each instrument track is in each bar (dB). A track counts less where its instrument
    is much softer than the loudest one."""
    out = {}
    loud = {k: np.asarray(v, np.float64) for k, v in (loud or {}).items() if k != "vocals" and len(v)}
    top = np.max(list(loud.values()), 0) if loud else np.zeros(0)
    for t in tracks:
        x, rows = np.asarray(t["notes"], np.float64).reshape(-1, 4), []
        for times, bars in spans:
            on = np.zeros(len(times) - 1)
            first = np.searchsorted(times, x[:, 0] + 0.04, "right") - 1
            last = np.maximum(first, np.searchsorted(times, x[:, 1] - 0.04, "left") - 1)
            for a, b in zip(first[(last >= 0) & (first < len(on))], last[(last >= 0) & (first < len(on))]):
                on[max(0, a): b + 1] = 1.0
            level = loud.get(t["stem"])
            if level is not None:
                bar = np.minimum(bars, len(level) - 1)
                on *= 10 ** (np.clip(level[bar] - top[bar], -30, 0) / 40)
            rows.append(on)
        out[t["id"]] = np.concatenate(rows) if rows else np.zeros(0)
    return out


def _copies(tracks: list[dict], loud: dict) -> set[int]:
    """The parts of the Other track that are the guitar or the piano again. The separation leaves a soft copy of a loud instrument in the Other
    track, and the note writer gives it a new name: "organ", "cello", "strings". The user would hear an instrument that is not in the song."""
    level = {k: 10 * np.log10(np.mean(10 ** (np.asarray(v, np.float64) / 10))) for k, v in loud.items() if len(v)}
    out = set()
    for t in tracks:
        if t["stem"] != "other" or t["drums"] or "other" not in level:
            continue
        again = np.zeros(len(t["notes"]), bool)
        for q in tracks:
            if q["stem"] in ("guitar", "piano") and level.get(q["stem"], -99.0) >= level["other"] + COPY_DB:
                again |= same_notes(t["notes"], q["notes"])
        if again.mean() >= COPY:
            out.add(t["id"])
    return out


def _leaks(tracks: list[dict], loud: dict, starts) -> set[int]:
    """The tracks of an instrument that is not in the song: its separated track has only what leaked from the others, much softer than they are, in
    their loud bars and also in the bars in which it plays. In the style it would be as loud as the others (balance.py). The brass of an interlude is
    no leak, also when the guitar alone plays the rest of the song (owner, 2026-12-29). starts: s, the bar lines"""
    level = {k: np.asarray(v, np.float64) for k, v in loud.items() if k not in ("vocals", "song") and len(v)}
    n, top = min((len(v) for v in level.values()), default=0), {k: float(np.percentile(v, 85)) for k, v in level.items()}
    out = set()
    for t in tracks:
        others = [v[:n] for k, v in level.items() if k != t["stem"]]
        if t["stem"] not in level or not others or not len(t["notes"]) or top[t["stem"]] >= max(top.values()) - LEAK_DB:
            continue
        bars = np.unique(np.clip(np.searchsorted(starts, np.asarray(t["notes"])[:, 0] + 0.06, "right") - 1, 0, n - 1))
        if np.median((level[t["stem"]][:n] - np.max(others, 0))[bars]) < -LEAK_DB:
            out.add(t["id"])
    return out


def _no_part(raw: dict) -> dict[int, str]:
    """{track: why it gets no part of the style}: what the player sings or plays, and what is no instrument of the song."""
    tracks = [{**t, "notes": np.asarray(t["notes"], np.float64).reshape(-1, 4)} for t in raw["tracks"]]
    loud = raw.get("loud") or {}
    copies, leaks = _copies(tracks, loud), _leaks(tracks, loud, np.asarray(raw["beats"], np.float64)[np.asarray(raw["lines"], int)])
    voice = lambda t: not t["drums"] and family(t["program"]) == "voice"
    why = lambda t: ("You sing or play this part" if t["stem"] == "vocals" else "Sounds like a voice" if voice(t)
                     else "Has the notes of another instrument" if t["id"] in copies
                     else "Not in the song: the sound of the other instruments" if t["id"] in leaks
                     else "" if t.get("sure", True) else "The recording does not confirm this instrument")
    return {t["id"]: text for t in tracks if (text := why(t))}


LEAK_DB = 20.0                 # dB: so much softer than the loudest other instrument
COPY, COPY_DB = 0.45, 3.0      # a soft copy: this part of its notes are also in the guitar or the piano, and those are so much louder (dB)
CONTRABASS = 43
BASS_FIRST = 1.5               # the bass guitar of the Bass track is the bass, also when a synthesizer bass plays a little more
GAPS = 0.10                    # a second bass goes into the Bass part when it fills this part of the style where the first one is silent


def assign(tracks: list[dict], beat_s: float, sounds: dict[int, np.ndarray] | None = None) -> dict[int, str]:
    """The part of the style for each track ("" = leave out). No vocals: the player plays the melody. sounds: `presence` in the bars of
    the style: a track that is silent there gets no part, and the ones that sound the most come first."""
    use: dict[int, str] = {t["id"]: "" for t in tracks}
    free = [p for p, _, _ in PARTS]
    weight = {t["id"]: _weight(t, sounds) for t in tracks}

    def give(t, *wanted) -> bool:
        for part in wanted:
            if part in free:
                free.remove(part)
                use[t["id"]] = part
                return True
        return False

    for t in tracks:
        if t["drums"] and (not sounds or weight[t["id"]] > 0) and not give(t, *("Rhy1",) if t["name"] == "Percussion" else ("Rhy2", "Rhy1")):
            use[t["id"]] = "Rhy1"                                  # two drummers and percussion: one part has both
    rest = [t for t in tracks if not t["drums"] and t["stem"] != "vocals" and family(t["program"]) != "voice" and weight[t["id"]] > 0]
    basses = [t for t in rest if t["stem"] == "bass" or 32 <= t["program"] <= 39 or t["program"] == CONTRABASS]
    basses.sort(key=lambda t: -weight[t["id"]])
    if basses:
        give(basses[0], "Bass")
        for t in basses[1:] if sounds else ():                    # a synthesizer bass that plays where the bass guitar does not
            silent = (sounds[t["id"]] > 0) & (sounds[basses[0]["id"]] == 0)
            if silent.mean() >= GAPS:
                use[t["id"]] = "Bass"
    rest = sorted((t for t in rest if not any(t is b for b in basses)), key=lambda t: -weight[t["id"]])
    left = []
    for t in rest:
        n = t["notes"]
        if len(n) < 8:
            continue
        together = float(np.mean(chord_mask(n)))
        length = float(np.median(n[:, 1] - n[:, 0])) / max(beat_s, 0.1)
        if family(t["program"]) in ("strings", "pad", "organ") and length >= 0.9 and give(t, "Pad"):
            continue
        if together >= 0.4 or t["name"].endswith("chords"):
            order = ("Chd1", "Chd2") if t["stem"] == "guitar" else ("Chd2", "Chd1")
            done = give(t, *order) or give(t, "Pad", "Phr2", "Phr1")
        else:
            done = give(t, "Phr1", "Phr2") or give(t, "Chd1", "Chd2", "Pad")
        if not done:
            left.append(t)
    for t in left if sounds else ():                              # no free part
        _share(t, [q for q in rest if use[q["id"]]], use, sounds)
    return use


KIN = {"nylon": "guitar", "steel": "guitar", "clean": "guitar", "drive": "guitar", "epiano": "piano", "lead": "synth", "pad": "synth"}


def _share(t: dict, others: list[dict], use: dict[int, str], sounds: dict[int, np.ndarray]):
    """A part for an instrument when none is free: with instruments of its family, best the ones that are silent when it plays. A trumpet and a horn
    are the brass section then. When nobody has its family, two others with one family go together, and it gets the part of the softer one. Then the
    same with instruments that are nearly one family (KIN): two kinds of guitar."""
    def together(a: list[dict], b: list[dict]) -> float:
        """How much two parts sound at the same time, 0 to 1, or 1 to 2 when they are only nearly one family; inf: they are not"""
        x, y = (np.max([sounds[q["id"]] for q in some], 0) > 0 for some in (a, b))
        same = {family(q["program"]) for q in (*a, *b)}
        far = 0 if len(same) == 1 else 1 if len({KIN.get(name, name) for name in same}) == 1 else np.inf
        return far + float((x & y).sum() / max(1, min(x.sum(), y.sum())))

    parts = {part: [q for q in others if use[q["id"]] == part] for part in dict.fromkeys(use[q["id"]] for q in others)}
    ways = [(together([t], some), part, None) for part, some in parts.items()]
    if min((x[0] for x in ways), default=np.inf) > 1:
        ways += [(together(parts[a], parts[b]), a, b) for a, b in combinations(parts, 2)]        # the ones that play more come first
    cost, part, gone = min(ways, key=lambda x: x[0], default=(np.inf, "", None))
    if cost < np.inf:
        for q in parts.get(gone, ()):
            use[q["id"]] = part
        use[t["id"]] = gone or part


def _weight(t: dict, sounds: dict[int, np.ndarray] | None) -> float:
    """How much a track plays in the bars of the style (or in the song)."""
    return (float(sounds[t["id"]].sum()) if sounds else float(len(t["notes"]))) * (BASS_FIRST if t["stem"] == "bass" else 1.0)


# ---- the song as data for the window ----------------------------------------------------------------------------------

def prepare(planned, grid, parts: list, song_chords, key: dict, title: str, artist: str, seconds: float,
            loud: dict | None = None, surer: list[float] | None = None) -> dict:
    """Everything that the section screen and `midi` need, as plain numbers and texts. A shuffle is 4/4 with triplets here,
    as in the styles of the keyboard, also when the score sheet writes it as 12/8. parts: the parts of the song (sections.choose);
    loud: how loud each instrument track is in each bar of the recording (balance.heard); surer: how much surer the note writer is of the notes of
    each bar than in most bars (repeats.surer)."""
    compound = bool(grid.eighths)
    beats = np.asarray(grid.times, np.float64)
    beat_s = float(np.median(np.diff(beats)))
    tracks = tracks_of(planned)
    onsets = [t["notes"][:, 0] for t in tracks if t["stem"] != "vocals"] or [t["notes"][:, 0] for t in tracks]
    places = song_rhythm([np.interp(t, beats, np.arange(len(beats))) for t in onsets], compound, beat_s)
    return _buttons({
        "title": title, "artist": artist, "seconds": float(seconds),
        "beats": [round(float(x), 4) for x in beats], "lines": [int(x) for x in grid.bars], "meter": int(grid.meter),
        "compound": bool(compound), "sure": round(float(grid.sure), 3), "key": key,
        "places": [round(float(x), 4) for x in places],
        "phrases": [[a, b, "", role] for a, b, role in parts],
        "chords": [[c.root, c.kind, c.bass] if c else None for c in song_chords],
        "lift": C.song_key(song_chords, grid.bars)[1],
        "tracks": [{**t, "part": "", "notes": np.round(t["notes"], 4).tolist()} for t in tracks],
        "loud": loud or {}, "surer": surer or [],
    })


def _buttons(raw: dict) -> dict:
    """The song with what each button plays (variations.choose), and the part of the style for each track. The result is checked, and chosen again
    until it is good:
    - a song can have more instruments than the style has parts: then only the instruments that got one count, else a button could have bars in which
      only the others play;
    - no Main, intro, break or ending has a bar in which the style is silent (`_silent`).
    Then the program listens to each join, and corrects it (`_led`).
    A style has one tempo: the one of the Mains, also when a band plays its intro slower, or gets faster on a stage."""
    raw = {**raw, "tempo": _tempo(raw, [(0, len(raw["lines"]))])}
    every = [{**t, "notes": np.asarray(t["notes"], np.float64).reshape(-1, 4)} for t in raw["tracks"]]
    same = {t["id"]: t for t in raw["tracks"]}
    never = _no_part(raw)
    use, silent, hidden, out = {t["id"]: "" if t["id"] in never else "?" for t in every}, set(), set(), raw
    for _ in range(ROUNDS):
        before = {k for k, part in use.items() if part}
        band = [t for t in every if t["id"] in before or t["stem"] == "vocals"]
        found = variations.choose({**raw, "tracks": [same[t["id"]] for t in band]}, silent, hidden=hidden)
        part = _parts(band, np.asarray(raw["beats"], np.float64), raw["lines"], found["sections"], raw["loud"])
        use = {t["id"]: part.get(t["id"], "") for t in every}
        first = [t["id"] for t in band]                                      # _parts can change the order of the tracks
        order = first + [t["id"] for t in every if t["id"] not in first]
        tempo = _tempo(raw, [(s["bar"], s["bars"]) for s in found["sections"] if s["name"].startswith("Main")])
        out = {**raw, **found, "plan": PLAN, "tempo": tempo, "tracks": [{**same[k], "part": use[k]} for k in order]}
        if before != {k for k, x in use.items() if x}:
            continue
        out = _stepped(out, silent, hidden)
        lost = _never(out)
        if lost - hidden:                                                    # it has a few notes only in these bars: an intro where it plays (guests)
            hidden |= lost
            continue
        if lost:                                                             # an instrument that is on and never plays would be a riddle for the user
            use = {k: "" if k in lost else x for k, x in use.items()}
            continue
        more = _silent(out) - silent
        if not more:
            break
        silent |= more
    return _led(out)


PIECES = 12                    # so many pieces of the song at most can be a Main


def _stepped(raw: dict, silent, hidden) -> dict:
    """The song with parts that follow each other in small steps (steps.py): the Mains, and then the intros, the break and the endings next to them.
    A section gets "rest", the tracks that do not play in it, and "kit", how full its drums are (steps.lighter). The Mains are chosen with the sound
    of each join between them (joins.py)."""
    meter, beat_s, places, c = raw["meter"], _beat_s(raw), raw["places"], check(raw, {})
    whole = {"rest": frozenset(), "kit": steps.FULL_KIT, "grows": 0.0, "over": 0}
    pieces = [p for p in raw["pieces"] if p["usual"]]
    pieces += [p for p in raw["pieces"] if not p["usual"]][: max(0, PIECES - len(pieces))]
    rows = [{"name": f"Main {n}", "bar": p["bar"], "bars": p["bars"], **whole} for n, p in enumerate(pieces)]
    begin = [s for s in c["sections"] if s["name"] == "Intro 1"]
    given, _, kinds = _arrange(raw, {**c, "sections": [*rows, *begin]})
    hear = lambda s, first, end: steps.hear(s["notes"], kinds, steps.gains(s["notes"], kinds, s["beats"], beat_s), first, end, meter, beat_s)
    intro = hear(given[-1], given[-1]["beats"] - meter, given[-1]["beats"]) if begin and given[-1]["notes"] else None
    volume = lambda notes, beats: {p: x + PIECE_LOUD for p, x in steps.gains(notes, kinds, beats, beat_s).items()}
    sounds = _sounds(raw, c)
    ends = [joins.ends(s["notes"], sounds, kinds, volume(s["notes"], s["beats"]), s["times"]) for s in given[: len(pieces)]]
    sounds = [steps.Piece(*(p[k] for k in ("role", "part", "bar", "leads", "begins", "good", "usual")), s["notes"], s["beats"],
                          {q["bar"]: joins.bad(a, b, beat_s) for q, b in zip(pieces, ends)}, s["light"]) for p, s, a in zip(pieces, given, ends)]
    count = sum(s["name"].startswith("Main") for s in raw["sections"])
    ladder = steps.ladder([s for s in sounds if s.notes], kinds, meter, beat_s, places, count, intro)
    known = [p for p, s in zip(pieces, sounds) if s.notes]
    tracks = lambda parts: sorted(t["id"] for t in raw["tracks"] if t["part"] in parts)
    mains = [{**{k: known[n][k] for k in ("role", "bar", "bars")}, "rest": tracks(rest), "kit": kit} for n, rest, kit in ladder]
    band = {**raw, "tracks": [t for t in raw["tracks"] if t["part"] or t["stem"] == "vocals"]}
    out = {**raw, **variations.choose(band, silent, mains or None, hidden)}
    out.pop("pieces")

    def heard(sections: list[dict], stop: int) -> dict[str, dict]:
        return {s["name"]: s for s in _arrange({**out, "stop": stop}, {**c, "sections": sections})[0]}

    rows = check(out, {})["sections"]
    all_ = heard(rows, out["stop"])
    near = [all_[n] for n in variations.MAINS if n in all_]
    # the music of a Main, and not the start of the song itself: it is an intro because the band comes in slowly
    guests = {s["name"] for s in out["sections"] if s.get("guest")}
    later = [s for s in rows if s["name"].startswith("Intro") and s["name"] not in guests and (s["grows"] or s["name"] == "Intro 3")
             and any(_same_music(all_[s["name"]], main, meter) for main in near)]
    for s in later:
        s["grows"] = next(o for o in out["sections"] if o["name"] == s["name"])["grows"] = SLOWLY
    all_ |= heard(rows, out["stop"]) if later else {}
    lasts, known = [held_chords(out, s["chords"], 0)[-1] for s in near], _chord_steps(out)
    near = [hear(s, 0, s["beats"]) for s in near]
    half = max(1, len(near) // 2)
    # after an intro comes Main A. A break comes after each Main; Ending I fits best to the quiet ones, and Ending III to the full ones
    beside = {"Intro": near[:1], "Break": near, "Ending 1": near[:half], "Ending 2": near, "Ending 3": near[-half:]}
    # a band grows after its intro, and an ending can be less than what plays before it
    jump = {"Intro": lambda me, main: steps.sudden(me, main, grows=0.4), "Break": lambda me, main: steps.sudden(main, me),
            "Endin": lambda me, main: steps.sudden(main, me, falls=0.4)}
    for s in rows if near else ():
        others = beside.get(s["name"]) or beside.get(s["name"][:5])
        if others is None or s["name"].startswith(("Main", "Fill")):
            continue
        tries = [(s, out["stop"])]
        if s["name"] == "Break":                                 # or the band of one of the Mains stops for a bar
            tries += [({**s, "bar": m["bar"]}, m["bar"]) for m in rows if m["name"].startswith("Main")]
        best = (np.inf, None, None)
        for n, (row, stop) in enumerate(tries):
            x = heard([*(m for m in rows if m["name"].startswith("Main")), row], stop)[s["name"]] if n else all_[s["name"]]
            if not x["notes"]:
                continue
            span = (max(0, x["beats"] - meter), x["beats"]) if s["name"].startswith("Intro") else (0, meter)
            cost, rest, kit = steps.fit(x["notes"], kinds, x["beats"], span, others, jump[s["name"][:5]], meter, beat_s, places,
                                         BREAK_RESTS if s["name"] == "Break" else 1.0)
            if s["name"] == "Break":
                cost += STRANGE * float(np.mean([(chord, held_chords(out, x["chords"], 0)[0]) not in known for chord in lasts]))
            if cost + BREAK_OF_SONG * (n > 0) < best[0]:
                best = cost + BREAK_OF_SONG * (n > 0), {**row, "rest": tracks(rest), "kit": kit}, stop
        if best[1]:
            next(o for o in out["sections"] if o["name"] == s["name"]).update({k: best[1][k] for k in ("bar", "rest", "kit")})
            if s["name"] == "Break":
                out["stop"] = best[2]
    # each instrument that is on plays somewhere: it does not rest in the intro or the ending that has it
    for k in _never(out):
        part = next(t["part"] for t in out["tracks"] if t["id"] == k)
        for s in reversed(out["sections"]):
            if s["name"].startswith(("Intro", "Ending")) and len(all_[s["name"]]["notes"].get(part, ())):
                s["rest"] = [q for q in s.get("rest", ()) if q != k]
                s["kit"] = steps.FULL_KIT if part == drummer.KIT else s.get("kit", steps.FULL_KIT)
                break
    return out


def _sounds(raw: dict, c: dict) -> dict[str, str]:
    """The sound of the library for each part. Two tracks in one part: the sound of the first."""
    first: dict[str, dict] = {}
    for t in (t for t in raw["tracks"] if c["parts"][t["id"]] and t["notes"]):
        first.setdefault(c["parts"][t["id"]], t)
    return {p: kind_of(voices(c["keyboard"], t)[0]["id"], c["keyboard"], t) for p, t in first.items()}


class _Listener:
    """One version of the style as sound, with the volumes of the file"""

    def __init__(self, raw: dict, same: dict[str, joins.Ends]):
        """same: sections that a version before had too"""
        c = check(raw, {})
        sections, _, self.auto, _, self.kinds = _levelled(raw, c)
        self.sections, self.sounds, self.beat_s = {s["name"]: s for s in sections}, _sounds(raw, c), _beat_s(raw)
        self.chords = {s["name"]: held_chords(raw, s["chords"], 0) for s in sections}
        self.ends = functools.cache(lambda name: same[name] if name in same else self._ends(self.sections[name], name))

    def _ends(self, s: dict, name: str) -> joins.Ends:
        volume = {p: 40 * float(np.log10(self.auto[p] / 100 * v / 127)) + PIECE_LOUD
                  for p, v in self.sections[name]["expression"].items() if p in self.auto}
        return joins.ends(s["notes"], self.sounds, self.kinds, volume, s["times"])

    def bad(self, a: str, b: str, known: set[tuple]) -> float:
        """How bad section b sounds after section a. known: the chord steps of the song"""
        step = self.chords[a][-1], self.chords[b][0]
        return joins.bad(self.ends(a), self.ends(b), self.beat_s) + STRANGE * (step not in known)

    def inside(self, name: str, at: int) -> float:
        """How bad it sounds at this beat inside a section"""
        s = self.sections[name]
        first = {p: np.minimum(x[x[:, 0] < at - 1e-6], [np.inf, at, np.inf, np.inf]) for p, x in s["notes"].items()}
        then = {p: x[x[:, 0] >= at - 1e-6] - [at, at, 0, 0] for p, x in s["notes"].items()}
        a = self._ends({"notes": first, "times": s["times"][: at + 1]}, name)
        return joins.bad(a, self._ends({"notes": then, "times": s["times"][at:] - s["times"][at]}, name), self.beat_s)


def _chord_steps(raw: dict) -> set[tuple]:
    """The chord steps that the song makes: ((root, minor), (root, minor)). A chord that stays is one too."""
    lift = [*(raw.get("lift") or []), *[0] * len(raw["lines"])]
    every = held_chords(raw, under(raw["lines"], lift, raw["meter"]), 0)
    return set(pairwise(every)) | {(x, x) for x in every}


def _led(raw: dict) -> dict:
    """The song with the intros, the break, the fills and the endings that go together with their Mains as well as possible. The last beats of an
    intro or the break can be the ones of the Main ("over": how many, see `_taken_over`), a fill can be another bar of its Main ("plays"), and an
    ending can start a bar later or earlier: in some songs nobody plays on its first beat. Each way is made as sound, and the best one stays: at the
    join, and also where the Main takes over."""
    out, meter = {**raw, "sections": [dict(s) for s in raw["sections"]]}, raw["meter"]
    known = _chord_steps(raw)
    at = {s["name"]: s for s in out["sections"]}
    mains = [n for n in variations.MAINS if n in at]
    goes = {n: mains if n == "Break" else mains[:1] for n in at if n.startswith(("Intro", "Break"))}
    fills = {n: "Main " + n[-1] for n in at if n.startswith("Fill") and "Main " + n[-1] in at}
    chosen, ways = {n: at[n].get("plays", -1) for n in fills}, sorted({0, 1, meter // 2, meter})
    first = {n: (at[n]["bar"], at[n]["bars"]) for n in at if n.startswith("Ending")}
    best, same = {n: (np.inf, {}) for n in (*goes, *fills, *first)}, {}
    for k in range(max(len(ways), *(at[main]["bars"] for main in fills.values()), 1) if mains else 0):
        for n in goes:
            at[n]["over"] = ways[min(k, len(ways) - 1)]
        for n, main in fills.items():
            at[n]["plays"] = at[main]["bar"] + k % at[main]["bars"]
        for n, (bar, bars) in first.items():
            later = LATER[min(k, len(LATER) - 1)]
            place = max(0, bar + later), bar + bars - max(0, bar + later)
            at[n]["bar"], at[n]["bars"] = place if place[1] > min(1, bars - 1) and place not in first.values() else (bar, bars)
        style = _Listener(out, same)
        same = {n: style.ends(n) for n in mains}
        for n, then in goes.items():
            over, beats = at[n]["over"], style.sections[n]["beats"]
            worse = float(np.mean([style.bad(n, main, known) for main in then])) + TAKEN * over / meter
            if 0 < over < beats:
                worse = max(worse, style.inside(n, beats - over))
            best[n] = min(best[n], (worse, {"over": over}), key=lambda x: x[0])
        for n, main in fills.items():
            worse = style.bad(n, main, known) + float(np.mean([style.bad(x, n, known) for x in mains]))
            best[n] = min(best[n], (worse + OTHER_BAR * (at[n]["plays"] != chosen[n]), {"plays": at[n]["plays"]}), key=lambda x: x[0])
        for n in first:
            place = {x: at[n][x] for x in ("bar", "bars")}
            worse = float(np.mean([style.bad(x, n, known) for x in mains])) + OTHER_BAR * ((place["bar"], place["bars"]) != first[n])
            best[n] = min(best[n], (worse, place), key=lambda x: x[0])
    for n, (_, way) in best.items():
        at[n].update(way)
    return out


LATER = (0, 1, -1)             # bars: where an ending can start
OTHER_BAR = 0.3                # how much better the joins of a fill or an ending must be with another bar than the one that variations.py chose
STRANGE = 0.5                  # what a chord step costs that the song never makes
TAKEN = 0.1                    # how much better a join must be for one more bar of the Main in an intro or a break


SAME_MUSIC, SLOWLY = 0.6, 0.75                 # an intro that is so much the same as a Main: the whole band is there after this part of it
BREAK_OF_SONG = 0.3            # how much better a break of the song itself is than a stop of a Main
BREAK_RESTS = 0.4              # in a break, it is natural that an instrument rests


def _same_music(a: dict, b: dict, meter: int) -> bool:
    """Two sections of _arrange have the same music, or nearly (steps.twins)."""
    return steps.twins([(s["notes"], s["beats"]) for s in (a, b)], meter)[0, 1] > SAME_MUSIC


def _never(raw: dict) -> set[int]:
    """The tracks that are on, and that no section plays"""
    plays = {p for s in _arrange(raw, check(raw, {}))[0] for p, x in s["notes"].items() if len(x)}
    return {t["id"] for t in raw["tracks"] if t["part"] and t["part"] not in plays}


def _tempo(raw: dict, spans: list[tuple[int, int]]) -> float:
    """The tempo (quarter notes in a minute) in the middle of some bars of the song: [(first bar, how many)]."""
    lines, beats = raw["lines"], np.asarray(raw["beats"], np.float64)
    each = [np.diff(beats[lines[a]: lines[min(a + n, len(lines) - 1)] + 1]) for a, n in spans]
    return 60.0 / float(np.median(np.concatenate(each))) * (1.5 if raw["compound"] else 1.0)


def _silent(raw: dict) -> set[int]:
    """The bars of the song in which a Main, an intro, a break or an ending of the style has nothing to play: the player would lose the beat. The
    silence after the last chord belongs to the song. A break of the song can stop, but not at its start: the
    band of the Main leads out of it (`_led`)."""
    out, meter = set(), raw["meter"]
    for s in _arrange(raw, check(raw, {}))[0]:
        if s["name"] == "Break" and s["bars"][0] != raw["stop"]:
            x = np.concatenate([*s["notes"].values(), np.zeros((0, 4))])
            if not len(x) or x[:, 0].min() > variations.HOLE:
                out.add(s["bars"][0])
        elif s["name"].startswith(("Main", "Intro", "Ending")):
            bars = s["bars"][1] - s["bars"][0]
            plays = sum((_sounding(x, bars, meter) for x in s["notes"].values()), np.zeros(bars))
            until = bars if s["home"] is None or not plays.any() else s["home"] // meter
            out |= {s["bars"][0] + int(b) for b in np.flatnonzero(plays == 0) if b < until}
    return out


def _parts(tracks: list[dict], beats: np.ndarray, lines, sections: list[dict], loud: dict | None) -> dict[int, str]:
    """The part of the style for each track (assign), from what plays in the bars of the sections."""
    heard = presence(tracks, _half_beats(beats, lines, sections), loud)
    plays = {t["id"]: _plays(t["notes"], beats, lines, sections) for t in tracks}
    for k in (k for k, on in plays.items() if not on and any(plays.values())):
        heard[k] = 0 * heard[k]
    use = assign(tracks, float(np.median(np.diff(beats))), heard)
    _main_first(tracks, use, heard)
    return use


def renew(raw: dict) -> dict:
    """A song of an older version gets the buttons of this one. "before": what it had (newer)."""
    if raw.get("plan") == PLAN:
        return raw
    before = {"sections": raw["sections"], "parts": {str(t["id"]): t["part"] for t in raw["tracks"]}}
    return {**_buttons({**raw, "loud": raw.get("loud") or {}}), "before": before}


def newer(raw: dict, choice: dict) -> dict:
    """The kept choice of the user. A choice from an older version: what the user did not change is as new (renew)."""
    before = raw.get("before")
    if not before or choice.get("plan") == PLAN:
        return choice
    choice = {k: v for k, v in choice.items() if k != "parts" or v != before["parts"]}
    if isinstance(choice.get("sections"), list):
        old, now = ({s["name"]: s for s in x["sections"]} for x in (before, raw))
        same = lambda s: isinstance(s, dict) and s == old.get(s.get("name")) and s["name"] in now
        kept = [now[s["name"]] if same(s) else s for s in choice["sections"]]
        have = {s.get("name") for s in kept if isinstance(s, dict)}
        # also the buttons that the older version left empty
        choice["sections"] = kept + [s for name, s in now.items() if name not in old and name not in have]
    return choice


def _half_beats(beats: np.ndarray, lines, sections: list[dict]) -> list[tuple[np.ndarray, np.ndarray]]:
    """[(the times of the half beats, the bar of each one)] of the sections (the Main sections play the longest: they count two times)."""
    out, lines = [], np.asarray(lines)
    for s in sections:
        a, b = lines[s["bar"]], lines[min(s["bar"] + s["bars"], len(lines) - 1)]
        u = np.arange(2 * a, 2 * b + 1) / 2
        if len(u) > 1:
            span = np.interp(u, np.arange(len(beats)), beats), np.searchsorted(lines, u[:-1], "right") - 1
            out += [span] * (2 if s["name"].startswith("Main") else 1)
    return out


def _plays(notes: np.ndarray, beats: np.ndarray, lines, sections: list[dict]) -> bool:
    """The style really has notes of this track (variations.has). An instrument that is on and never plays would be a riddle for the user."""
    on = variations.in_bars(notes, beats, lines)
    return any(variations.has(on, s) for s in sections)


def _main_first(tracks: list[dict], use: dict[int, str], sounds: dict[int, np.ndarray]):
    """Two tracks in one part have the sound of the first one: the track that plays the most comes first."""
    for part in {p for p in use.values() if p}:
        at = [i for i, t in enumerate(tracks) if use[t["id"]] == part]
        for i, t in zip(at, sorted((tracks[i] for i in at), key=lambda t: -_weight(t, sounds))):
            tracks[i] = t


def lines_of(raw: dict, beat: int) -> list[int]:
    """The bar lines (beat numbers) when beat 1 is `beat` beats later than SongToMIDI thinks."""
    beat = int(beat) % raw["meter"]
    return [x + beat for x in raw["lines"] if x + beat < len(raw["beats"])]


def spelling(raw: dict, shift: int) -> list[str]:
    """The names of the 12 notes as roots of chords in the key of the style: A flat in C major, G sharp in E major. No B sharp or C flat."""
    from .score import spell

    roots = [spell(60 + pc, _fifths(raw["key"]["fifths"], shift), raw["key"]["mode"])[:2] for pc in range(12)]
    usual = {*"ABCDEFG", "F#", "C#", "G#", "D#", "A#", "Bb", "Eb", "Ab", "Db", "Gb"}
    names = [letter + ("#" * alter if alter > 0 else "b" * -alter) for letter, alter in roots]
    return [name if name in usual else C.NOTES[pc] for pc, name in enumerate(names)]


def _fifths(fifths: int, shift: int) -> int:
    f = (fifths + 7 * shift) % 12
    return f - 12 if f > 6 or (f == 6 and fifths < 0) else f


# ---- the file --------------------------------------------------------------------------------------------------------

def check(raw: dict, choice: dict) -> dict:
    """The user's choice with only values that fit the song: an unknown section, part or sound is left out. A TypeError or ValueError
    when it does not have the form of a choice."""
    lines = lines_of(raw, choice.get("beat") or 0)
    bars = len(lines) - 1
    known = {p for p, _, _ in PARTS}
    parts, sounds, levels = {}, {}, {}
    for t in raw["tracks"]:
        part = str((choice.get("parts") or {}).get(str(t["id"]), t["part"]))
        parts[t["id"]] = part if part in known and (part in DRUM_PARTS) == t["drums"] else ""
        sounds[t["id"]] = str((choice.get("chosen") or {}).get(str(t["id"]), ""))
        levels[t["id"]] = float(np.clip(np.nan_to_num(float((choice.get("levels") or {}).get(str(t["id"])) or 0.0)), -LEVEL_MAX, LEVEL_MAX))
    shift, sections = int(choice.get("shift") or 0), {}
    found = {(s["name"], s["bar"], s["bars"]): s for s in raw["sections"]}
    for s in choice.get("sections") or raw["sections"]:
        name, bar, n = str(s.get("name")), int(s.get("bar", 0)), int(s.get("bars", 1))
        if name in NAMES and 0 <= bar < bars:
            n = 1 if name in ONE_BAR else max(1, min(n, bars - bar, LONGEST))
            own = found.get((name, bar, n), {})                 # another place that the user chose has all instruments
            rest = own.get("rest", ())
            plays = {part for k, part in parts.items() if k not in rest}
            sections[name] = {"name": name, "bar": bar, "bars": n, "rest": frozenset({parts[k] for k in rest if k in parts} - plays),
                              "kit": int(own.get("kit", steps.FULL_KIT)), "grows": float(own.get("grows", 0.0)), "plays": int(own.get("plays", -1)),
                              "over": int(own.get("over", 0))}
    return {"sections": [sections[n] for n in NAMES if n in sections], "parts": parts, "voices": sounds, "levels": levels,
            "shift": max(-5, min(6, shift)), "beat": int(choice.get("beat") or 0) % raw["meter"],
            "keyboard": str(choice.get("keyboard") or "")}


def _ascii(text: str) -> str:
    import unicodedata

    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().strip()[:60]


def _beat_s(raw: dict) -> float:
    return 60.0 / raw["tempo"] * (1.5 if raw["compound"] else 1.0)


def _layout(sections: list[dict], bars: int) -> tuple[list[dict], list[tuple[int, int]]]:
    """How the sections fit into the song: (the ones that come after it, the bars that no section has: [(first, last + 1)]). A section comes after
    the song when another section has its bars too, and a fill always: it has the band of its Main and the drums of the song."""
    free, twice = np.ones(bars, bool), []
    # Intro II and III and Ending II and III come last: they have the bars of Intro I and Ending I
    for s in sorted(sections, key=lambda s: (s["name"][-1] in "23", s["name"] in ONE_BAR, s["name"].startswith("Main"))):
        a, b = s["bar"], s["bar"] + s["bars"]
        if free[a:b].all() and not s["name"].startswith("Fill"):
            free[a:b] = False
        else:
            twice.append(s)
    edges = np.flatnonzero(np.diff(np.concatenate([[0], free, [0]])))
    return twice, [(int(a), int(b)) for a, b in zip(edges[::2], edges[1::2])]


def _arrange(raw: dict, c: dict, song: bool = False) -> tuple[list[dict], dict[str, tuple[int, int, int]], dict[str, str]]:
    """The style as sections with notes. -> (sections, the sound of each part, the kind of sound of each part: balance.SOUNDS). A section:
    {"name", "bars" (its bars in the song), "lines" (the beats of the song where they start and the last one ends), "beats" (its
    length), "seconds", "notes": {part: array of (start, end in beats, pitch, velocity)}, "chords" (the beats of the song that have its
    chords: `under`), "home" (the beat where the last chord of an ending starts),
    "made": SongToMIDI wrote this chord (variations.last_chord), "light": the drums of a Main in which the song has none (drummer.light),
    "lands" (_landing), "short": it has the volume of the Mains}. A style has whole bars only: each bar of the song starts on a bar line of the
    style, and a short bar (2/4 in 4/4) plays its beats again. All sections are in the key of the song: Yamaha's app has one key for the intro and
    the ending. song: also the other bars of the song, as pieces with the name "", in their own key."""
    beats = np.asarray(raw["beats"], np.float64)
    lines, compound = lines_of(raw, c["beat"]), raw["compound"]
    places = np.asarray(raw["places"], np.float64)
    index = np.arange(len(beats), dtype=np.float64)

    # each part: the notes of its tracks in beats, at their exact places
    notes: dict[str, list] = defaultdict(list)
    sounds: dict[str, tuple[int, int, int]] = {}
    bent: dict[str, list] = defaultdict(list)                    # the notes that the player of a guitar bends
    kinds: dict[str, str] = {}                                   # of the song: the last chord of an ending is written for it
    loud: dict[str, str] = {}                                    # of the sound that the user chose
    for t in raw["tracks"]:
        part = c["parts"][t["id"]]
        if not part or not t["notes"]:
            continue
        x = np.asarray(t["notes"], np.float64)
        u = np.interp(x[:, 0], beats, index)
        end = np.interp(x[:, 1], beats, index)
        on = on_the_line(placed(u, places, compound, _beat_s(raw)), x[:, 2], lines, _beat_s(raw))
        length = np.maximum(end - u, 0.06)
        pitch = x[:, 2].astype(int) + (0 if t["drums"] else c["shift"])
        rows = [(float(a), float(a + n), int(p), int(max(1, min(127, round(v))))) for a, n, p, v in zip(on, length, pitch, x[:, 3])]
        notes[part] = _in_gaps(notes[part], rows) if part == "Bass" and notes[part] else notes[part] + rows
        if t.get("bends"):
            bent[part] += _bent(u, end, on, pitch, [(float(np.interp(at_, beats, index)), v) for at_, v in t["bends"]])
        if part not in sounds:                                   # two tracks in one part: the sound of the first
            sounds[part] = _voice(c["voices"][t["id"]], c["keyboard"], t)
            loud[part] = kinds[part] = "kit" if t["drums"] else family(t["program"])
            if c["voices"][t["id"]] and not t["drums"]:
                loud[part] = family(library.index()[kind_of(c["voices"][t["id"]], c["keyboard"], t)]["program"])
    # all in the key of the song: a last chorus that is higher comes down
    lift = [*(raw.get("lift") or []), *[0] * len(lines)]
    away = lambda x: lift[max(0, int(np.searchsorted(lines, x + 1e-6, "right")) - 1)]
    in_order = {part: sorted(rows if part in DRUM_PARTS else [(x, y, p - away(x), v) for x, y, p, v in rows]) for part, rows in notes.items()}
    played = {part: _sounding(np.array(rows) - [lines[0], lines[0], 0, 0], len(lines) - 1, raw["meter"]) for part, rows in in_order.items()}
    usual = {part: float(np.median(x[x > 0])) if x.any() else 0.0 for part, x in played.items()}

    def bars(first: int, count: int, parts) -> tuple[list[int], list[int], dict[str, np.ndarray]]:
        """(bar lines, lift of each bar, the notes of these parts) of some bars of the song."""
        own = lines[first: first + count + 1]
        starts = np.asarray(own) - own[0]
        here = {}
        for part in parts:
            x = np.array(_cut(in_order[part], own[0], own[-1], part in DRUM_PARTS, kinds[part] in balance.DIES), np.float64).reshape(-1, 4)
            bar_of = lambda at: np.clip(np.searchsorted(starts, at, "right") - 1, 0, count - 1)
            a, b = bar_of(x[:, 0] + 1e-6), bar_of(x[:, 1] - 1e-6)
            x[:, 0] += a * raw["meter"] - starts[a]
            x[:, 1] += b * raw["meter"] - starts[b]
            more = []
            for k in np.flatnonzero(np.diff(starts) < raw["meter"]):
                bar, size = k * raw["meter"], int(starts[k + 1] - starts[k])
                rows = x[(x[:, 0] >= bar - 1e-6) & (x[:, 0] < bar + size - 1e-6)]
                more += [np.minimum(rows + [d, d, 0, 0], [np.inf, bar + raw["meter"], np.inf, np.inf]) for d in range(size, raw["meter"], size)]
            if more:
                x = np.concatenate([x, *more])
                x = _rows(x[x[:, 0] < x[:, 1] - 1e-6])
            x = x[(x[:, 2] >= 0) & (x[:, 2] <= 127)]
            if len(x):
                here[part] = x
        return own, lift[first: first + count], here

    sections, at, meter, none = [], {s["name"]: s for s in c["sections"]}, raw["meter"], np.zeros((0, 4))

    def light(here: dict[str, np.ndarray], s: dict) -> dict[str, np.ndarray]:
        """Without what rests in this section (_stepped)"""
        here = {p: x for p, x in here.items() if p not in s["rest"]}
        if "Rhy2" in here and s["kit"] < steps.FULL_KIT:
            here["Rhy2"] = _rows(steps.lighter(here["Rhy2"], s["kit"], meter, places))
        return {p: x for p, x in here.items() if len(x)}

    @functools.cache
    def usual_groove() -> np.ndarray | None:
        """One bar of the song with the groove that its drummer plays the most. None: the song has (nearly) no drums, or
        nothing of them stays when the drummer plays softly."""
        at = drummer.usual_bar(np.array(in_order[drummer.KIT]) if in_order.get(drummer.KIT) else None, lines, meter)
        groove = none if at is None else _no_crash(bars(at, 1, [drummer.KIT])[2].get(drummer.KIT, none), meter)
        return groove if len(groove) and len(drummer.light(groove, 1, meter, places)) else None

    @functools.cache
    def loop(bar: int, count: int) -> dict[str, np.ndarray]:
        """What a Main plays: the instruments that belong to it, without the crash that opens this part of the song, the same band in each bar, and
        a drummer who does not stop (drummer.py)."""
        own, up, here = bars(bar, count, in_order)
        here = {p: _no_crash(x, meter) if p in DRUM_PARTS else x for p, x in _steady(here, count, meter, usual).items()}
        here = _even(here, count, meter, held_chords(raw, under(own, up, meter), c["shift"]), _rolls(here, count, meter))
        here = {p: x for p, x in here.items() if len(x)}
        if drummer.KIT not in here and usual_groove() is not None:                  # the drummer does not stop between two Mains
            here[drummer.KIT] = _rows(drummer.light(usual_groove(), count, meter, places))
        return here

    def main_notes(main: dict) -> dict[str, np.ndarray]:
        return light(loop(main["bar"], main["bars"]), main)

    def main_bars(main: dict, k: int) -> dict[str, np.ndarray]:
        """Bar k of what a Main plays"""
        out = {p: _cut(x, k * meter, (k + 1) * meter, p in DRUM_PARTS, kinds[p] in balance.DIES) for p, x in main_notes(main).items()}
        return {p: np.array(x, np.float64).reshape(-1, 4) for p, x in out.items() if x}

    def fill_of(main: dict) -> dict[str, np.ndarray]:
        """The drums of this Main with a short fill (variations.fill_in)"""
        out = {p: variations.fill_in(main_notes(main).get(p, none), meter, places, _beat_s(raw)) for p in DRUM_PARTS}
        return {p: _rows(x) for p, x in out.items() if len(x)}

    def fill_drums(main: dict, bar: int) -> dict[str, np.ndarray]:
        """The drums of a fill: the groove of its Main, and in the second half of the bar the fill of the song (bar: where it is). When it is no fill,
        or the note writer has a hole there: a bar of the Main that has one in the song (`_rolls`), else a short fill on the last beat."""
        groove, half = main_bars(main, main["bars"] - 1), _second_half(meter)
        usual = np.concatenate([groove.get(p, none) for p in DRUM_PARTS])
        rolls = lambda x: int((np.isin(x[:, 2], SNARES + TOMS) & (x[:, 0] >= half)).sum())
        for at_ in (bar, *range(main["bar"], main["bar"] + main["bars"])) if variations.is_kit(usual) else ():
            song = bars(at_, 1, [p for p in DRUM_PARTS if p in in_order])[2]
            every = np.concatenate([song.get(p, none) for p in DRUM_PARTS])
            if rolls(every) - rolls(usual) < (FILL_HITS if at_ == bar else ROLL_HITS) or variations.hole(raw, at_, every):
                continue
            out = {}
            for p in DRUM_PARTS:
                a, b = groove.get(p, none), song.get(p, none)
                b = b[b[:, 0] >= half]
                goes_on = not len(b) and not variations.is_kit(a)        # the song has no tambourine in this fill: the one of the Main does not stop
                x = a if goes_on else np.concatenate([a[a[:, 0] < half], b])
                if len(x):
                    out[p] = _rows(x)
            return out
        return fill_of(main)

    def leads_in(main: dict | None) -> dict[str, np.ndarray]:
        """The short fill of this Main, or of the first one with a drum kit"""
        kits = (fill_of(x) for x in (main, *(at.get(n) for n in variations.MAINS)) if x)
        return next((x for x in kits if variations.is_kit(np.concatenate([*x.values(), none]))), {})

    for s in c["sections"]:
        own, up, here = bars(s["bar"], s["bars"], in_order)
        here = light(here, s)
        chords_, home, made, quiet, around = own, None, False, False, None
        main = at.get("Main " + s["name"][-1]) if s["name"].startswith("Fill") else None
        then = at.get("Main A") if s["name"].startswith("Intro") else main           # what the keyboard plays after it
        if s["name"] == "Break":                                 # after it, the keyboard goes on with the Main that played before
            then = None
            around = next((x for n, x in at.items() if n.startswith("Main") and x["bar"] <= s["bar"] < x["bar"] + x["bars"]), at.get("Main A"))
            if s["bar"] == raw.get("stop"):                      # the song has no break: the band stops, and the drums of this Main go on
                drums = light(fill_of(around), s) if around else {}
                rings = [p for p in here if kinds[p] in balance.DIES]
                here = variations.stop({p: x for p, x in here.items() if p not in DRUM_PARTS}, drums, meter, _beat_s(raw), rings)
                here = {p: _rows(x) for p, x in here.items()}
            else:
                here = variations.lead_in(here, light(leads_in(around), s), meter, meter, _beat_s(raw))
            if around:
                here = light(_taken_over(here, main_bars(around, around["bars"] - 1), 1, meter, s["over"]), s)
        elif s["name"].startswith("Intro") and then:
            here = _goes_on(here, s["bars"], meter, held_chords(raw, under(own, up, meter), c["shift"]))
            here = _comes_in(here, s["bars"], meter, s["grows"]) if s["grows"] else here
            here = variations.lead_in(here, fill_of(then), s["bars"] * meter, meter, _beat_s(raw))
            here = _taken_over(here, main_bars(then, then["bars"] - 1), s["bars"], meter, s["over"])
            if not any((x[:, 0] >= (s["bars"] - 1) * meter - 0.02).any() for p, x in here.items() if p in DRUM_PARTS):
                here = _drummer_leads(here, fill_of(then), s["bars"], meter)
        if main:                                                 # a bar of the Main, the last one if it fits, with the drum fill of the song
            k = s["plays"] - main["bar"] if main["bar"] <= s["plays"] < main["bar"] + main["bars"] else main["bars"] - 1
            chords_, up, _ = bars(main["bar"] + k, 1, ())
            here = {p: x for p, x in main_bars(main, k).items() if p not in DRUM_PARTS}
            here.update(fill_drums(main, s["bar"]))
        elif s["name"].startswith("Main"):
            here = main_notes(s)
            quiet = usual_groove() is not None and not len(bars(s["bar"], s["bars"], [drummer.KIT])[2].get(drummer.KIT, none))
        elif s["name"].startswith("Ending"):
            last_bar, final = s["bar"] + s["bars"], raw.get("final")
            made = not final or c["beat"] != 0 or not s["bar"] < final[0] < last_bar <= final[1]
            ring = min(s["bars"], variations.ring_bars(meter * _beat_s(raw))) if made else last_bar - final[0]
            home, end = (s["bars"] - ring) * meter, s["bars"] * meter
        if made:
            lead = here if home else {p: x - [meter, meter, 0, 0] for p, x in light(bars(max(0, s["bar"] - 1), 1, in_order)[2], s).items()}
            key = tonic(raw, c["shift"])
            last = {p: variations.last_chord(x[x[:, 0] < home - 1e-6], p, kinds[p], key, home, end - 0.02) for p, x in lead.items()}
            before = {p: np.minimum(x[x[:, 0] < home - 1e-6], [np.inf, home, np.inf, np.inf]) for p, x in here.items()}
            # an instrument that stops before the end does not play
            here = {p: _rows(np.concatenate([before.get(p, none), x])) for p, x in last.items() if len(x)}
        if s["name"].startswith("Ending") and home and usual_groove() is not None and not any(p in here for p in DRUM_PARTS):
            # the drummer does not stop before the last chord
            here[drummer.KIT] = _rows(drummer.light(usual_groove(), home // meter, meter, places))
        beats_, over_ = s["bars"] * meter, under(chords_, up, meter)
        if s["over"] and (then or around):                       # the last beats are the ones of a Main, with its chords
            over_[-s["over"]:] = under(*bars((then or around)["bar"] + (then or around)["bars"] - 1, 1, ())[:2], meter)[-s["over"]:]
        short = s["name"] == "Break" or home == 0
        # a soft Main does not start with a crash: one with a lighter kit, or with a hi-hat or a shaker only
        soft = min(s["kit"], then["kit"] if then else steps.FULL_KIT) <= 1
        soft |= bool(then) and not variations.is_kit(np.concatenate([none, *(x for p, x in main_notes(then).items() if p in DRUM_PARTS)]))
        crash = not soft and not s["name"].startswith(("Main", "Ending"))
        lands = _landing(in_order, here, beats_, own[-1], then and lines[then["bar"]]) if crash else None
        times = _paced(raw, own, beats_, None if made else home)
        sections.append({"name": s["name"], "bars": (s["bar"], s["bar"] + s["bars"]), "lines": own, "beats": beats_, "times": times,
                         "seconds": float(times[-1]), "notes": here, "chords": over_, "home": home, "made": made, "light": quiet,
                         "lands": lands, "short": short, "bends": _bends_in(bent, here, chords_, up, meter, _beat_s(raw))})
    for first, end in _layout(c["sections"], len(lines) - 1)[1] if song else ():
        own, up, here = bars(first, end - first, in_order)
        for part in (p for p in here if p not in DRUM_PARTS):
            x = here[part]
            x[:, 2] = np.minimum(x[:, 2] + np.asarray(up)[(x[:, 0] + 1e-6).astype(int) // raw["meter"]], 127)
            here[part] = _rows(x)
        beats_ = (end - first) * raw["meter"]
        sections.append({"name": "", "bars": (first, end), "lines": own, "beats": beats_, "seconds": beats_ * _beat_s(raw), "notes": here,
                         "chords": under(own, [0] * len(up), raw["meter"]), "home": None, "made": False, "lands": None, "short": False,
                         "bends": _bends_in(bent, here, own, [0] * len(up), meter, _beat_s(raw))})
    return sections, {p: v for p, v in sounds.items() if p in notes}, {p: k for p, k in loud.items() if p in notes}


def _bent(start: np.ndarray, end: np.ndarray, on: np.ndarray, pitch: np.ndarray, events: list[tuple[float, int]]) -> list[tuple]:
    """The notes of a guitar that its player bends: [(start in the style, key, [(beats after the start, pitch bend)])]. start, end: the notes in the
    song (beats); on: their starts on the beat; events: the pitch bends (beats, value)"""
    times, values, out = np.array([t for t, _ in events]), [v for _, v in events], []
    for a, b, at, key in zip(start, end, on, pitch):
        first, last = np.searchsorted(times, a + 1e-3, "right"), np.searchsorted(times, b - 1e-3)
        path = [(0.0, values[first - 1] if first else 0), *((float(times[i] - a), values[i]) for i in range(first, last))]
        if any(v for _, v in path):
            out.append((float(at), int(key), path))
    return out


def _bends_in(bent: dict[str, list], notes: dict[str, np.ndarray], starts, lift, meter: int, beat_s: float) -> dict[str, list[tuple[float, int]]]:
    """{part: the pitch bends of a section [(beat, -8191 to 8191)]}: of the notes that the section still has, and that sound alone in their part (a
    pitch bend moves the whole part). starts, lift: `under`"""
    out = {}
    for part, rows in bent.items():
        x, events = notes.get(part, np.zeros((0, 4))), []
        for bar, ((first, end), up) in enumerate(zip(pairwise(starts), lift)):
            for at, key, path in rows:
                here = at - first + bar * meter
                same = np.flatnonzero((np.abs(x[:, 0] - here) < 0.03) & (x[:, 2] == key - up)) if first - 1e-6 <= at < end - 1e-6 else ()
                if len(same) and bends.alone(x, same[0], bends.EDGE / beat_s):
                    a, b = x[same[0], :2]
                    then = x[x[:, 0] > a + 1e-6, 0].min(initial=np.inf)
                    events += [(a + t, v) for t, v in path if t < min(b, then) - a] + [(min(b, then), 0)]
        if events:
            out[part] = sorted(events, key=lambda e: e[0])
    return out


def _paced(raw: dict, starts, beats: int, home: int | None) -> np.ndarray:
    """The times of the beats of a section (s). A style has one tempo. Only an ending with the last chord of the song gets slower where the song does,
    as 11 of 58 styles of Yamaha do. starts: `under`; home: the beat of this last chord."""
    each = np.full(beats, _beat_s(raw))
    if home and all(b - a == raw["meter"] for a, b in pairwise(starts)):
        last = starts[0] + home
        long = np.diff(np.asarray(raw["beats"])[: last + 1])
        before = long[max(0, last - 24): max(1, last - 8)]
        song = long[-home:] / np.median(before)                  # next to the beats before it: a band can be slower than its Mains all the time
        if len(song) == home and song[-1] >= SLOWS:
            each[:home] *= np.where(song > SLOWS_FROM, np.minimum(song, SLOWEST), 1.0)
    return np.concatenate([[0.0], np.cumsum(each)])


def _in_gaps(first: list[tuple], more: list[tuple]) -> list[tuple]:
    """The notes of the bass, and the notes of a second bass where the first one is silent: a bass plays one note at a time. The short end of
    a note that still sounds, or a note that starts later, is no reason to lose a note: the earlier one of the two stops."""
    out, starts = list(first), np.array([r[0] for r in first])
    for a, b, pitch, velocity in more:
        with_ = np.flatnonzero((starts < b - 0.05) & (np.array([r[1] for r in out[:len(first)]]) > a + 0.05))
        tails = [i for i in with_ if starts[i] < a - 0.25 and first[i][1] - a <= 0.5 * (b - a)]
        later = min((starts[i] for i in with_ if i not in tails), default=b)
        if later - a < min(0.25, b - a):
            continue
        for i in tails:
            out[i] = (out[i][0], a, *out[i][2:])
        out.append((a, min(b, later), pitch, velocity))
    return out


TIME_KEEPERS = (42, 44, 46, 51, 53, 59)
LITTLE = 0.25                                                  # less than this part of what an instrument usually plays in a bar is a few notes only
NEARLY_STOPS = 0.5                                              # a bar with less than this part of the other bars of a Main
ROLL_HITS = 3                                                    # so many hits of the snare and the toms more than the other bars have: a drum fill
STEADY = 0.5                                                    # an instrument plays in this part of the bars of a Main at least
HELD = 0.75                                                     # how strong a struck note is that still rings when a section starts
LAST = 0.01                                                     # beats: the last moment of a fill
CRASH = (60, 85)                                                # the velocity of the crash there (real style files: 71 in the middle)
SLOWS, SLOWS_FROM, SLOWEST = 1.08, 1.03, 2.5                     # the last beat of an ending is so much longer than the others: the song slows down


def _sounding(x: np.ndarray, bars: int, meter: int) -> np.ndarray:
    """How many beats of each bar a part sounds. x: rows (start, end in beats, ...)."""
    edges = np.arange(bars + 1) * meter
    x = np.asarray(x, np.float64).reshape(-1, 4)
    return np.array([np.clip(np.minimum(x[:, 1], b) - np.maximum(x[:, 0], a), 0, None).sum() for a, b in pairwise(edges)])


def _steady(notes: dict[str, np.ndarray], bars: int, meter: int, usual: dict[str, float]) -> dict[str, np.ndarray]:
    """The instruments that belong to a Main: one that plays in a bar or two only would come and go in each round, and one that plays much less than
    in the rest of the song (usual: `_sounding` of its usual bar) is one that leaked into another track, or a few notes that lead somewhere else."""
    share = lambda p, x: np.mean(_sounding(x, bars, meter) >= LITTLE * usual[p])
    return {p: x for p, x in notes.items() if share(p, x) >= STEADY} or notes


def under(starts, lift, meter: int) -> list[tuple[int | None, int]]:
    """For each beat of some bars: (the beat of the song whose chord it has, how many semitones it was moved down). None: the added beat of a short
    bar. starts: the beats of the song where the bars start, and where the last one ends; lift: for each bar."""
    return [(i if i < y else None, up) for (x, y), up in zip(pairwise(starts), lift) for i in range(x, x + meter)]


def held_chords(raw: dict, beats: list[tuple[int | None, int]], shift: int) -> list[tuple[int, bool]]:
    """(root, minor) of the chord of the song on each of these beats (`under`). A beat with no chord has the one before it."""
    now, out = tonic(raw, shift), []
    for i, up in beats:
        v = raw["chords"][i] if i is not None and i < len(raw["chords"]) else None
        if v:
            now = (v[0] + shift - up) % 12, C.minor(v[1])
        out.append(now)
    return out


def _second_half(meter: int) -> float:
    """The beat of a bar where its drum fill starts at the earliest"""
    return (meter / 2 if meter % 2 == 0 else meter - 2) - 0.05


def _rolls(notes: dict[str, np.ndarray], bars: int, meter: int) -> set[int]:
    """The bars of a Main that end with a drum fill: it would come back in each round."""
    x = np.concatenate([notes.get(p, np.zeros((0, 4))) for p in DRUM_PARTS])
    x = x[np.isin(x[:, 2], SNARES + TOMS) & (x[:, 0] % meter >= _second_half(meter))]
    hits = np.bincount((x[:, 0] // meter).astype(int), minlength=bars)[:bars]
    return {b for b in range(bars) if hits[b] >= np.median(np.delete(hits, b)) + ROLL_HITS} if bars > 1 else set()


def _even(notes: dict[str, np.ndarray], bars: int, meter: int, held: list[tuple[int, bool]], rolls: set[int]) -> dict[str, np.ndarray]:
    """A Main in which no instrument nearly stops for a bar: this would come back in each round (owner, 2026-12-27: "it starts quiet and gets busy
    again and again"). Such a bar gets the instrument's own bar from the same Main, moved to the chord of this bar. A single line (Phrase 1 and 2) can
    pause, but not at the start. The drums of a bar with a drum fill (rolls) are another bar too. held: `held_chords`."""
    out = {}
    for part, x in notes.items():
        drums, at = part in DRUM_PARTS, ((x[:, 0] + 0.05) // meter).astype(int)
        plays = np.bincount(at, minlength=bars)[:bars].astype(float) if drums else _sounding(x, bars, meter)
        usual = float(np.median(plays))
        empty = [b for b in range(bars) if (plays[b] < NEARLY_STOPS * usual and (b == 0 or not part.startswith("Phr"))) or (drums and b in rolls)]
        full = [b for b in range(bars) if plays[b] >= 0.8 * usual and plays[b] and b not in empty]
        out[part] = _other_bars(x, drums, empty, full, bars, meter, held)
    return out


def _goes_on(notes: dict[str, np.ndarray], bars: int, meter: int, held: list[tuple[int, bool]]) -> dict[str, np.ndarray]:
    """An intro in which the band does not nearly stop in the last bar: Main A would come in out of silence (Desperado: 9 dB louder). The instruments
    that stop there play their own bar from this intro, moved to the chord of the last one. held: `held_chords`."""
    starts = {p: np.bincount(((x[:, 0] + 0.05) // meter).astype(int), minlength=bars)[:bars] for p, x in notes.items()}
    stops = lambda n: n[-1] < NEARLY_STOPS * np.median(n[:-1])
    if bars < 2 or not notes or not stops(np.sum(list(starts.values()), 0)):
        return notes
    full = {p: [b for b in range(bars - 1) if n[b] >= 0.8 * np.median(n[:-1]) and n[b]] for p, n in starts.items()}
    return {p: _other_bars(x, p in DRUM_PARTS, [bars - 1] if stops(starts[p]) else [], full[p], bars, meter, held) for p, x in notes.items()}


def _comes_in(notes: dict[str, np.ndarray], bars: int, meter: int, grows: float) -> dict[str, np.ndarray]:
    """An intro from bars that are no intro in the song: one instrument starts alone, and in the second half the whole band is there (owner,
    2026-12-28: "intros sound like intros rather than main?"). In the longer intros of Yamaha keyboards too, instruments and drums come in later.
    grows: the part of the intro after which the whole band is there. When it is later than the second half, a second instrument comes in first."""
    half, chords = bars // 2 * meter, [p for p in notes if p not in DRUM_PARTS and p != "Bass"]
    whole = max(half, int(bars * grows) * meter)
    alone = {p: _sounding(notes[p], bars, meter)[: bars // 2] for p in chords}
    able = [p for p in chords if len(alone[p]) and (alone[p] >= meter / 2).all()]
    if not able or len(notes) < 2:
        return notes
    first = max(able, key=lambda p: (p.startswith("Chd"), p == "Pad", float(alone[p].sum())))
    second = next((p for p in (*sorted(chords), "Bass") if p != first and p in notes), None)
    out = {p: x if p == first else x[x[:, 0] >= (half if p == second else whole) - 0.05] for p, x in notes.items()}
    return {p: x for p, x in out.items() if len(x)}


def _drummer_leads(notes: dict[str, np.ndarray], fill: dict[str, np.ndarray], bars: int, meter: int) -> dict[str, np.ndarray]:
    """An intro whose last bar has no drums: the drummer comes in with the last beat of a short fill (variations.fill_in), not suddenly with the
    Main."""
    late = {p: x[x[:, 0] >= meter - 1.05] + [(bars - 1) * meter, (bars - 1) * meter, 0, 0] for p, x in fill.items()}
    return notes | {p: _rows(np.concatenate([notes.get(p, np.zeros((0, 4))), x])) for p, x in late.items() if len(x)}


def _taken_over(notes: dict[str, np.ndarray], last: dict[str, np.ndarray], bars: int, meter: int, over: int) -> dict[str, np.ndarray]:
    """An intro or a break whose last beats (over: how many) are the ones of the Main that comes next (last: its last bar), as when the Main itself
    starts again. The drums stay: they have their fill. Before, the band came in out of silence or with other instruments (owner, 2026-12-29: "make
    the transitions sound as one"). over: `_led`"""
    if not over:
        return notes
    at = bars * meter - over
    out = {p: x if p in DRUM_PARTS else np.minimum(x[x[:, 0] < at - 0.02], [np.inf, at, np.inf, np.inf]) for p, x in notes.items()}
    for p in (p for p in last if p not in DRUM_PARTS):
        x = np.array(_cut(last[p], meter - over, meter, False, True), np.float64).reshape(-1, 4) + [at, at, 0, 0]
        out[p] = _rows(np.concatenate([out.get(p, np.zeros((0, 4))), x]))
    return {p: x for p, x in out.items() if len(x)}


def _other_bars(x: np.ndarray, drums: bool, empty: list[int], full: list[int], bars: int, meter: int, held: list[tuple[int, bool]]) -> np.ndarray:
    """The notes of an instrument with other bars of its own (full) in place of the empty ones, moved to the chords there. held: `held_chords`"""
    if not empty or not full:
        return x
    held = held + held[-1:] * (bars * meter - len(held))         # the last bar of the user can be after the end of the song
    at = ((x[:, 0] + 0.05) // meter).astype(int)
    new = [x[~np.isin(at, empty)]]
    for b in empty:
        other = min(full, key=lambda f, b=b: ((f - b) % 2, abs(f - b)))                     # bar 1 is like bar 3
        rows = x[at == other]
        if not drums:                                            # also what started before this bar and still sounds: a long chord
            here = (x[:, 0] < (other + 1) * meter - 0.05) & (x[:, 1] > other * meter + 0.05)
            rows = np.column_stack([np.maximum(x[here, 0], other * meter), np.minimum(x[here, 1], (other + 1) * meter), x[here, 2:]])
        rows = rows + [(b - other) * meter, (b - other) * meter, 0, 0]
        for row in () if drums else rows:
            beat = min(int(row[0] + 0.05), (b + 1) * meter - 1)
            row[2] = _in_chord(row[2], held[beat + (other - b) * meter], held[beat])
        new.append(rows)
    x = np.concatenate(new)
    x[:, 1] = np.minimum(x[:, 1], bars * meter)
    return _rows(x[x[:, 1] > x[:, 0]])


def _in_chord(pitch: float, was: tuple[int, bool], now: tuple[int, bool]) -> float:
    """A note over another chord, at most 6 semitones away: it keeps its place in the chord."""
    above = int(pitch - was[0]) % 12
    third = (1 if was[1] else -1) if was[1] != now[1] and above in ((3, 10) if was[1] else (4, 11)) else 0
    return pitch + (now[0] - was[0] + 6) % 12 - 6 + third


def _landing(in_order: dict[str, list], own: dict[str, np.ndarray], beats: float, line: float, main: float | None) -> tuple[str, int, float] | None:
    """The crash with which the song goes from a fill (or an intro, or a break) into the next part: (part, key, velocity next to the other drums).
    own: the notes of the fill, `beats` long; line, main: the beats of the song where it ends, and where its Main starts. The Main does not have
    this crash (_no_crash): it is the last moment of the fill, as in 45 of 66 fills of real style files. So it sounds on beat 1 of the Main, one time.
    The note writer often does not hear it between the other drums (in 2 of 4 songs). In their true notes, 21 of 24 fills have it: so a drum kit that
    goes from a fill with a snare or toms to a bass drum on the bar line gets a soft one."""
    kit = [(part, *row) for part in DRUM_PARTS for row in in_order.get(part, ())]
    for at in (line, main):
        hits = [(v, key, part) for part, x, _, key, v in kit if at is not None and key in CRASHES and abs(x - at) < 0.1]
        if hits:
            v, key, part = max(hits)
            return part, key, v / float(np.median([r[4] for r in kit]))
    for part, x in ((p, x) for p, x in own.items() if p in DRUM_PARTS and main is not None):
        late = x[x[:, 0] >= beats - 2, 2]
        if np.isin(late, SNARES + TOMS).sum() >= 3 and np.isin(x[:, 2], KICKS).any() and np.isin(x[:, 2], SNARES + TIME_KEEPERS).any():
            return part, CRASHES[0], 0.0
    return None


def _no_crash(drums: np.ndarray, meter: int) -> np.ndarray:
    """A Main without the crash that opens this part of the song, or one of its lines: it would sound again in each round. A crash on many beats is
    the rhythm itself and stays. The hi-hat or ride plays in its place."""
    crash = np.isin(drums[:, 2], CRASHES)
    opens = crash & (drums[:, 0] % meter < 0.1)
    if not opens.any() or len(np.unique(np.round(drums[crash, 0]))) > 2:
        return drums
    keeps, out = drums[np.isin(drums[:, 2], TIME_KEEPERS)], drums[~opens]
    if len(keeps):
        usual = float(np.bincount(keeps[:, 2].astype(int)).argmax())
        loud = float(np.median(keeps[keeps[:, 2] == usual, 3]))
        lines = [at for at in np.unique(drums[opens, 0] // meter) * meter if not (np.abs(keeps[:, 0] - at) < 0.1).any()]
        out = np.concatenate([out, *([[at, at + 0.05, usual, loud]] for at in lines)])
    return out[np.argsort(out[:, 0], kind="stable")]


def _levelled(raw: dict, c: dict, song: bool = False):
    """-> (sections with the final velocities, sounds, {part: the automatic volume}, {part: the volume in the file}, {part: the kind of its sound}).
    song: see _arrange."""
    sections, sounds, kinds = _arrange(raw, c, song)
    style = [s for s in sections if s["name"]]
    auto = balance.level(sections, kinds, _beat_s(raw))
    mains = []                                                    # how loud each one is, from Main A to D
    for s in style:
        if s["name"].startswith("Main"):
            balance.even(s, auto, kinds, raw["meter"], _beat_s(raw))
            mains.append(float(np.median(balance.bars(s, auto, kinds, raw["meter"], _beat_s(raw)))))
    for s in style if mains else ():
        if s["name"] == "Break":
            balance.beside(s, auto, kinds, raw["meter"], _beat_s(raw), 0, float(np.median(mains)))
        elif s["name"].startswith("Intro"):
            balance.beside(s, auto, kinds, raw["meter"], _beat_s(raw), -1, mains[0])
            balance.gentle(s, auto, kinds, raw["meter"], _beat_s(raw))
    # it belongs to the next section, so it does not count in the loudness of this one. The file for Yamaha's app has its notes on the beats only
    for s in (s for s in style if s["lands"] and not song):
        part, key, loud = s["lands"]
        crash, x = [s["beats"] - LAST, s["beats"] - LAST / 4, key, np.clip(balance.NOMINAL * loud, *CRASH)], s["notes"].get(part, np.zeros((0, 4)))
        same = x[:, 2] == key                                    # the one before it ends there
        x[same, 1] = np.minimum(x[same, 1], crash[0] - LAST)
        s["notes"][part] = np.concatenate([x[x[:, 1] > x[:, 0]], [crash]])
        s["expression"].setdefault(part, 127)
    own = {c["parts"][t["id"]]: c["levels"].get(t["id"], 0.0) for t in reversed(raw["tracks"])}      # two tracks in one part: the slider of the first
    final = {p: int(np.clip(round(v * 10 ** (own.get(p, 0.0) / 40)), 1, 127)) for p, v in auto.items()}
    for p, v in auto.items():                                     # louder than the volume can be: the velocities do the rest
        more = v * 10 ** (own.get(p, 0.0) / 40) / 127
        for x in (s["notes"][p] for s in sections if more > 1 and len(s["notes"].get(p, ()))):
            x[:, 3] = np.minimum(x[:, 3] * more, np.maximum(x[:, 3], balance.VELOCITY[1]))
    return sections, sounds, auto, final, kinds


def levels(raw: dict, choice: dict) -> dict[str, dict]:
    """What the page needs again after each change: "loud", {section: {part: how loud it is there, with its pauses}} in dB, 0 dB is balance.EACH:
    where each part plays, and how loud the style is; "slows", {section: the times of its bar lines (s)} of an ending that gets slower (_paced)."""
    c = check(raw, choice)
    if not c["sections"]:
        return {"loud": {}, "slows": {}}
    sections, _, auto, _, kinds = _levelled(raw, {**c, "levels": {}})                    # the page adds what the user moved
    return {"loud": {s["name"]: {p: round(balance.loudness(kinds[p], x, s["seconds"], _beat_s(raw)) - balance.EACH
                                          + 40 * float(np.log10(auto[p] / 100 * s["expression"][p] / 127)), 1)
                                 for p, x in s["notes"].items() if p in auto and len(x)} for s in sections},
            "slows": {s["name"]: [round(float(t), 4) for t in s["times"][:: raw["meter"]]] for s in sections
                      if s["seconds"] > s["beats"] * _beat_s(raw) + 1e-6}}


def place_of(raw: dict, c: dict) -> dict[str, int]:
    """The place of each part between left (0) and right (127), as its sound: from the first track."""
    return {c["parts"][t["id"]]: int(t.get("pan", 64)) for t in reversed(raw["tracks"]) if t["notes"]}


def midi(raw: dict, choice: dict) -> bytes:
    """The file for MIDI Song to Style."""
    import mido

    c = check(raw, choice)
    if not c["sections"]:
        raise ValueError("no sections")
    # the app does not know the other sounds of the keyboard: the nearest standard sound takes their place
    for t in raw["tracks"]:
        if c["voices"][t["id"]] not in _standard(c["keyboard"]):
            c["voices"][t["id"]] = voices(c["keyboard"], t, standard=True)[0]["id"]
    meter, compound, shift = raw["meter"], raw["compound"], c["shift"]
    beat_ticks = PPQ * 3 // 2 if compound else PPQ
    # the whole song, bar by bar; then a second copy of each section whose bars another section has too (a fill inside a verse)
    pieces, sounds, _, volume, _ = _levelled(raw, c, song=True)
    twice = {s["name"] for s in _layout(c["sections"], len(lines_of(raw, c["beat"])) - 1)[0]}
    sections = sorted(pieces, key=lambda s: (1, NAMES.index(s["name"])) if s["name"] in twice else (0, s["bars"][0]))

    # the place of each piece in the file (ticks). One bar comes before the first marker, as Yamaha asks for a style from a sequencer
    # (Tyros manual, page 123): "GM System On", then "XG System On", then the sounds. A tone generator needs 50 ms after each of the first
    # two (MU128 manual), and it can lose sounds and notes that come sooner. This bar is in no section
    tick = set_up = meter * beat_ticks
    for s in sections:
        s["at"] = tick
        tick += s["beats"] * beat_ticks
    end_tick = tick

    mid = mido.MidiFile(type=1, ticks_per_beat=PPQ, charset="latin-1")
    head = [(0, mido.MetaMessage("track_name", name=_ascii(raw["title"]) or "Song")),
            (0, mido.MetaMessage("sequencer_specific", data=[0x43, 0x7B, 0x00, 0x58, 0x46, 0x30, 0x32, 0x00, 0x02])),
            (0, mido.MetaMessage("time_signature", numerator=meter * 3 if compound else meter,
                                 denominator=8 if compound else 4)),
            (0, mido.MetaMessage("key_signature", key=_key(raw["key"], shift))),
            (0, mido.MetaMessage("set_tempo", tempo=int(round(60e6 / raw["tempo"])))),
            (0, mido.Message("sysex", data=[0x7E, 0x7F, 0x09, 0x01])),                                # GM System On
            (set_up // 3, mido.Message("sysex", data=[0x43, 0x10, 0x4C, 0x00, 0x00, 0x7E, 0x00]))]       # XG System On
    names = spelling(raw, shift)
    for s in sections:
        if s["name"] or s is not sections[0]:                      # a section ends at the next marker: the other bars of the song are in none
            head.append((s["at"], mido.MetaMessage("marker", text=s["name"] or "End of Section")))
        before = None
        for beat, (i, up) in enumerate(s["chords"]):
            last = s["made"] and beat >= s["home"]
            v = [tonic(raw)[0], int(tonic(raw)[1]), -1] if last else raw["chords"][i] if i is not None and i < len(raw["chords"]) else None
            up = 0 if last else up
            if v and [*v, up] != before:
                head.append((s["at"] + beat * beat_ticks,
                             mido.MetaMessage("sequencer_specific", data=C.xf_event(C.Chord(*v), shift - up, names))))
                before = [*v, up]
    if sections[-1]["name"]:
        head.append((end_tick, mido.MetaMessage("marker", text="End of Section")))
    mid.tracks.append(_track(head, end_tick))

    place = place_of(raw, c)
    for part, _, channel in PARTS:
        if part not in volume:                                      # it plays in no section
            continue
        msb, lsb, program = sounds[part]
        at = set_up * 2 // 3
        ev = [(0, mido.MetaMessage("track_name", name=part)),
              (at, mido.Message("control_change", channel=channel, control=0, value=msb)),
              (at, mido.Message("control_change", channel=channel, control=32, value=lsb)),
              (at, mido.Message("program_change", channel=channel, program=program)),
              # one time only: MIDI Song to Style then shows that the volume does not change in the song (manual, page 16)
              (at, mido.Message("control_change", channel=channel, control=7, value=volume.get(part, 100))),
              (at, mido.Message("control_change", channel=channel, control=10, value=place.get(part, 64))),
              (at, mido.Message("control_change", channel=channel, control=11, value=127))]
        for s in sections:
            at = s["at"]
            ev.append((at, mido.Message("control_change", channel=channel, control=11, value=s["expression"].get(part, 127))))
            ev += [(at + int(round(x * beat_ticks)), mido.Message("pitchwheel", channel=channel, pitch=v)) for x, v in s["bends"].get(part, ())]
            for x, y, p, v in s["notes"].get(part, ()):
                stop = at + s["beats"] * beat_ticks
                t0, t1 = min(at + int(round(x * beat_ticks)), stop - 2), at + int(round(y * beat_ticks))
                t1 = min(max(t0 + 20, t1), stop - 1)
                ev.append((t0, mido.Message("note_on", channel=channel, note=int(p), velocity=int(round(v)))))
                ev.append((t1, mido.Message("note_off", channel=channel, note=int(p), velocity=64)))
        mid.tracks.append(_track(ev, end_tick))
    out = io.BytesIO()
    mid.save(file=out)
    return out.getvalue()


def _cut(rows, a: int, b: int, drums: bool, dies: bool = False) -> list[tuple[float, float, int, int]]:
    """The notes of beats a to b, in beats from a. A note that is held into the section is played again at its start. dies: a string or a key that was
    struck before is softer by then, and all of them struck again would be a loud chord that the song does not have (owner, 2026-12-28: "surprise
    loud instruments at the beginning of intros"). So they do not sound again when the instrument itself plays there."""
    out: list = []
    first, last = (None, None) if drums else (_early(rows, a), _early(rows, b))
    plays = dies and (first is not None or any(a - 1e-6 <= x < a + 0.3 for x, *_ in rows))
    late = 0.0 if drums else min((x - a for x, *_ in rows if x >= a - 1e-6), default=0.0)
    late = late if late <= LATE_START else 0.0
    until = lambda y: (b if last is not None and y >= last - 0.15 else y) - a          # the chord before a strike that goes away rings on
    for x, y, p, v in rows:
        if x >= b - 1e-6:
            break
        if x >= a - 1e-6:
            # what is struck for the next bar belongs to beat 1 of what comes next
            if (last is None or x < last - 1e-6) and (drums or x < b - LATELY or y < b + LONG):
                out.append((x - a - (late if x - a < 2 * LATE_START else 0.0), until(y), p, v))
        elif first is not None and x >= first - 1e-6 and y > a + HOLDS:
            out.append((0.0, until(y), p, v))
        elif not drums and not plays and y >= a + 0.5:
            out.append((0.0, y - a, p, max(1, int(v * HELD)) if dies else v))
    return one_by_one(out)


LATELY, LONG = 0.6, 0.9        # beats: a note that starts so late in a section and goes on so long after it is one of the next bar
BEFORE, HOLDS = 0.8, 0.2       # beats: a band often strikes the next chord so long before a bar line at most, and it goes on so long after it
LATE_START = 0.15              # beats: a section starts on its beat 1, not so much later


def _early(rows, line: float) -> float | None:
    """Where an instrument strikes for the bar that starts at this line: before the line, and not again on it. None: it does not. A section starts
    and ends on a bar line. Before, the strike for its own first bar was missing or soft, and its last moment had the strike for another bar of the
    song, cut off (owner, 2026-12-29: "the stitching sounds so bad")."""
    if any(line - 0.12 <= x < line + 0.3 for x, *_ in rows):
        return None
    return min((x for x, y, *_ in rows if line - BEFORE <= x < line - 0.12 and y > line + HOLDS), default=None)


def one_by_one(rows) -> list[tuple[float, float, int, int]]:
    """Notes of one part in which a pitch sounds only one time at each moment."""
    here: dict[int, list] = defaultdict(list)
    for x, y, p, v in rows:
        here[p].append([x, y, v])
    out = []
    for p, list_ in here.items():
        list_.sort()
        kept: list = []
        for x, y, v in list_:
            if kept and x - kept[-1][0] < 0.06:                 # the same note two times at (nearly) one place: one note
                kept[-1][1], kept[-1][2] = max(kept[-1][1], y), max(kept[-1][2], v)
                continue
            if kept:
                kept[-1][1] = min(kept[-1][1], x - 0.01)        # the same note again: the first one stops
            kept.append([x, y, v])
        out += [(x, max(y, x + 0.05), p, v) for x, y, v in kept]
    return sorted(out)


def _rows(notes) -> np.ndarray:
    """`one_by_one` as an array, also when there is no note"""
    return np.array(one_by_one(notes), np.float64).reshape(-1, 4)


def _track(events, end: int):
    """Events with absolute ticks -> a track. At one tick: names and settings, note ends, markers, then new notes."""
    import mido

    def order(e):
        t, m = e
        return (t, 0 if m.type == "note_off" else 2 if m.type == "note_on" else 1)

    track, now = mido.MidiTrack(), 0
    for t, m in sorted(events, key=order):
        track.append(m.copy(time=t - now))
        now = t
    track.append(mido.MetaMessage("end_of_track", time=max(0, end - now)))
    return track


_MAJOR = {0: "C", 1: "G", 2: "D", 3: "A", 4: "E", 5: "B", 6: "F#", -1: "F", -2: "Bb", -3: "Eb", -4: "Ab", -5: "Db", -6: "Gb"}
_MINOR = {0: "Am", 1: "Em", 2: "Bm", 3: "F#m", 4: "C#m", 5: "G#m", 6: "D#m", -1: "Dm", -2: "Gm", -3: "Cm", -4: "Fm", -5: "Bbm", -6: "Ebm"}


def _key(key: dict, shift: int) -> str:
    return (_MAJOR if key["mode"] == "major" else _MINOR)[_fifths(key["fifths"], shift)]


def _pretty(text: str) -> str:
    """A note or a chord with the real signs: "Abmaj7" -> "A♭maj7"."""
    return re.sub(r"([A-G])b", "\\1\u266d", text).replace("#", "\u266f")


def keys(raw: dict) -> list[dict]:
    """The keys to choose from: [{"shift": -5 to 6, "name": "C major"}], the key of the song first."""
    order = sorted(range(-5, 7), key=lambda s: (s != 0, s))
    out = []
    for s in order:
        name = _key(raw["key"], s)
        text = name.rstrip("m") if raw["key"]["mode"] == "minor" else name
        out.append({"shift": s, "name": _pretty(text) + " " + raw["key"]["mode"],
                    "easy": name in ("C", "Am")})
    return out


# ---- for the window --------------------------------------------------------------------------------------------------

def view(raw: dict, choice: dict) -> dict:
    """What the page needs (no notes: it has the pictures of the tracks). phrases, roles, looks: variations.choose."""
    keyboard, why = choice["keyboard"], _why(raw)
    return {
        **{k: raw[k] for k in ("seconds", "beats", "lines", "meter", "compound", "sure", "tempo", "sections", "chords", "phrases", "roles",
                               "looks", "final", "stop")},
        "keys": keys(raw), "chordNames": _chord_names(raw),
        "names": list(NAMES), "oneBar": list(ONE_BAR),
        "parts": [[p, name] for p, name, _ in PARTS], "drumParts": list(DRUM_PARTS),
        "keyboard": keyboard, **levels(raw, choice), "words": library.WORDS,
        "tracks": [{"id": t["id"], "label": label, "pan": int(t.get("pan", 64)), "stem": t["stem"], "drums": t["drums"], "part": t["part"],
                    "notes": len(t["notes"]), "why": why.get(t["id"], ""), "voices": voices(keyboard, t)}
                   for t, label in zip(raw["tracks"], _labels(raw["tracks"]))],
    }


def _why(raw: dict) -> dict[int, str]:
    """{track: why it is off at the start}: the user sees each track of the song, and must not think that SongToMIDI missed one."""
    off = [t for t in raw["tracks"] if not t["part"]]
    never, notes = _no_part(raw) if off else {}, lambda t: np.asarray(t["notes"], np.float64).reshape(-1, 4)
    plays = lambda t: _plays(notes(t), np.asarray(raw["beats"]), raw["lines"], raw["sections"])
    return {t["id"]: never.get(t["id"]) or ("The style has no free part for it" if plays(t) else "Plays only in other bars of the song") for t in off}


def _labels(tracks: list[dict]) -> list[str]:
    """The names of the switches, each one only once: "Guitar · electric guitar", "Guitar · electric guitar 2"."""
    names = [t["name"] for t in tracks]
    return [name if name not in names[:i] else f"{name} {names[:i].count(name) + 1}" for i, name in enumerate(names)]


def _chord_names(raw: dict) -> dict[int, dict[str, str]]:
    """{key (semitones): {"root,kind,bass": the name}} of each chord of the song."""
    used = {tuple(c) for c in raw["chords"] if c}
    return {k["shift"]: {",".join(map(str, c)): _pretty(C.Chord(*c).name(spelling(raw, k["shift"]), k["shift"])) for c in used} for k in keys(raw)}


def time_of(raw: dict) -> str:
    return f"{raw['meter'] * 3}/8" if raw["compound"] else f"{raw['meter']}/4"


def beat_chords(raw: dict, shift: int) -> list[str]:
    """The name of the chord on each beat of the song, `shift` semitones higher. "": no chord."""
    roots = spelling(raw, shift)
    return [_pretty(C.Chord(*v).name(roots, shift)) if v else "" for v in raw["chords"]]


EXAMPLE_S = 8.0                                                 # s: how long an example of a sound plays


def example(raw: dict, track: int, kind: str = "", song: str = "") -> bytes:
    """A part of a track as a WAV file: with a kind of sound of the library, or as it is in the song (song: the file with the sound of its
    instrument). Always the same place: where the track plays the most."""
    import soundfile as sf

    t = next(t for t in raw["tracks"] if t["id"] == track)
    notes = np.asarray(t["notes"], np.float64).reshape(-1, 4)
    lines = [raw["beats"][x] for x in raw["lines"]] or [0.0]
    start = max(lines, key=lambda a: (int(np.sum((notes[:, 0] >= a - 0.05) & (notes[:, 0] < a + EXAMPLE_S))), -a))
    if kind:
        near = notes[(notes[:, 0] >= start - 0.05) & (notes[:, 0] < start + EXAMPLE_S)] - [start, start, 0, 0]
        x, rate = library.play(kind, np.maximum(near, [0, 0, 0, 1]), EXAMPLE_S, live=True), library.RATE
    else:
        with sf.SoundFile(song) as f:
            rate, x = f.samplerate, read_part(f, start, start + EXAMPLE_S).mean(1)
    loud = float(np.sqrt(np.mean(np.square(x)))) if len(x) else 0.0
    x = x * min(0.1 / max(loud, 1e-6), 0.95 / max(float(np.abs(x).max(initial=0)), 1e-6))          # all examples are equally loud
    k = min(int(0.05 * rate), len(x) // 2)
    if k:
        x[:k] *= np.linspace(0, 1, k, dtype=x.dtype)
        x[-k:] *= np.linspace(1, 0, k, dtype=x.dtype)
    out = io.BytesIO()
    sf.write(out, x, rate, format="WAV", subtype="PCM_16")
    return out.getvalue()


PIECE_LOUD = -15.0                                              # dB: a style plays about as loud as a quiet record


def kind_of(vid: str, keyboard: str, track: dict) -> str:
    """The kind of sound (library.py) of a sound of the keyboard. A sound without a kind: the nearest one to the song."""
    kind = _kinds(keyboard).get(vid, "")
    if kind and bool(library.index()[kind].get("kit")) == track["drums"]:
        return kind
    return next((k for k in _kinds_of(track) if k in library.index()), "grand")


@functools.lru_cache(4)
def _kinds(keyboard: str) -> dict[str, str]:
    return {vid: kind for rows in all_sounds(keyboard).values() for _, group in rows for vid, _, kind in group}


RING_S = 2.0                                                    # s: how long the last sounds of a piece ring out
_PAGE_LOCK = threading.Lock()                                   # the page asks for all instruments of a piece at the same moment
_PAGE: list[tuple] = []                                         # the style that the page plays now, and the one before: (raw, choice, _for_page)


def _for_page(raw: dict, c: dict) -> tuple[list[dict], dict[str, int], dict]:
    """(the sections, the volume of each part, {(section, part, kind of sound): its gain}). The page asks for one part after the other, and for
    one sound after the other: the notes are the same for each sound."""
    notes = {k: v for k, v in c.items() if k not in ("voices", "levels", "keyboard")}
    with _PAGE_LOCK:
        for known, choice, out in _PAGE:
            if known is raw and choice == notes:
                return out
        sections, _, auto, _, _ = _levelled(raw, {**c, "voices": dict.fromkeys(c["voices"], ""), "levels": {}})
        _PAGE[1:], out = _PAGE[:1], (sections, auto, {})
        _PAGE.insert(0, (raw, notes, out))
        return out


RIT = 0.35                 # the end of an ending with "rit.": its last beat is 1.7 times as long


def fading(s: dict) -> tuple[float, float]:
    """The beats in which an ending gets softer: the second half of its last chord."""
    return (s["home"] + s["beats"]) / 2, float(s["beats"])


def slower(t, first: float, end: float):
    """The times of a section that gets slower from first to end (s): ENDING/rit. on the keyboard, and slowDown in static/yamaha.js."""
    return t + RIT * np.maximum(0, t - first) ** 2 / (end - first)


def piece(raw: dict, choice: dict, name: str, part: str, line: int | None = None, slow: float | None = None) -> bytes:
    """What one part of the style plays in a section, as a WAV file: the notes, velocities and automatic volume of the file, at the
    tempo of the style, with an example of the sound that the user chose. One channel: the page adds its place between left and right, and the
    user's correction of the volume. After its end, the
    file has RING_S more: a cymbal rings out, and a string stops as on the instrument. line: only what still sounds after this bar line of the
    section, when the player changes to another section there. slow: the section gets slower from this place (s) to its end."""
    import soundfile as sf

    c = check(raw, choice)
    sections, auto, gains = _for_page(raw, c)
    s = next(s for s in sections if s["name"] == name)
    track = next(t for t in raw["tracks"] if c["parts"][t["id"]] == part and t["notes"])      # two tracks in one part: the sound of the first
    kind = kind_of(c["voices"][track["id"]] or voices(c["keyboard"], track)[0]["id"], c["keyboard"], track)
    rate, seconds = library.RATE, lambda x: np.interp(x, np.arange(s["beats"] + 1), s["times"])
    notes, bent = s["notes"].get(part, np.zeros((0, 4))), np.array(s["bends"].get(part, ()), np.float64).reshape(-1, 2)
    near = np.column_stack([seconds(notes[:, :2]), notes[:, 2:]])
    bent = np.column_stack([seconds(bent[:, 0]), bent[:, 1] / bends.FULL * bends.RANGE])

    def play(first: float, end: float, until: float) -> np.ndarray:
        """The notes that start from first to end (s), from first to until. At end, the keyboard stops the notes that are held."""
        rows = near[(near[:, 0] >= first - 1e-9) & (near[:, 0] < end - 1e-6)] - [first, first, 0, 0]
        rows[:, 1] = np.minimum(rows[:, 1], end - first - 0.01)
        return library.play(kind, rows, until - first + 0.01, live=True, bends=bent - [first, 0])[: int(round((until - first) * rate))]

    whole = play(0.0, s["seconds"], s["seconds"] + RING_S) if len(near) and ((name, part, kind) not in gains or line is slow is None) else None
    if whole is not None and (name, part, kind) not in gains:
        want = balance.loudness("kit" if track["drums"] else family(track["program"]), notes, s["seconds"], _beat_s(raw))
        want += 40 * np.log10(auto.get(part, 100) / 100 * s["expression"].get(part, 127) / 127)
        gains[name, part, kind] = 10 ** ((want + PIECE_LOUD - balance.measure(whole[: int(s["seconds"] * rate)], rate)) / 20)
    fade = seconds(np.array(fading(s))) if s["home"] is not None and not track["drums"] else None
    end = s["seconds"] if line is None else float(seconds(max(0, line) * raw["meter"]))
    first = 0.0
    if slow is not None and 0 <= slow < end:
        near[:, :2], bent[:, 0] = slower(near[:, :2], slow, end), slower(bent[:, 0], slow, end)
        fade = None if fade is None else slower(fade, slow, end)
        end = float(slower(end, slow, end))
    if line is not None:                                        # from the first note that still sounds there
        sounds = near[(near[:, 0] < end - 1e-6) & ((near[:, 0] > end - RING_S) if track["drums"] else (near[:, 1] > end - 0.1))]
        first = int((sounds[:, 0].min() if len(sounds) else end) * rate) / rate
    if not len(near):
        x = np.zeros(int(round((RING_S + (0 if line is not None else end)) * rate)), np.float32)
    elif line is slow is None:
        x = whole
    else:
        x = play(first, end, end + RING_S)[int(round((end - first) * rate)) if line is not None else 0:]
    x = x * gains.get((name, part, kind), 1.0)
    if fade is not None:                                        # as the expression of the file: 40 log (value / 127)
        x = x * (np.interp(np.arange(len(x)) / rate + (end if line is not None else 0), fade, (1, FADE / 127)) ** 2).astype(np.float32)
    x = np.where(np.abs(x) > 0.7, np.sign(x) * (0.7 + 0.3 * np.tanh((np.abs(x) - 0.7) / 0.3)), x)      # no hard clipping
    k = min(int(0.3 * rate), len(x))
    x[len(x) - k:] *= np.linspace(1, 0, k)
    out = io.BytesIO()
    sf.write(out, x, rate, format="WAV", subtype="PCM_16")
    return out.getvalue()


@functools.lru_cache(4)
def all_sounds(keyboard: str) -> dict:
    """Every sound of the keyboard for the window: {"notes" and "drums": [[group, [[id, name, kind]]]]}. A sound with no kind has no example."""
    basic = {f"127/0/{pc}": kind for _, pc, kind in _XG_KITS} | {f"0/0/{p + 1}": k for p, k in library.by_program().items()}
    own = {(group, keyboards.sound_id(r)): r for group, rows in keyboards.groups(keyboard) for r in rows}

    def row(group: str, v: dict) -> list:
        r = own.get((group, v["id"]))
        return [v["id"], v["name"], keyboards.kind_of(group, r[0], r[1], r[3]) if r else basic.get(v["id"], "")]

    return {key: [[group, [row(group, v) for v in rows]] for group, rows in groups(keyboard, drums)]
            for key, drums in (("notes", False), ("drums", True))}


@functools.lru_cache(4)
def _standard(keyboard: str) -> set[str]:
    """The sounds that each program knows (keyboards.is_standard), or that it plays with the basic sound of their number (bank 0)."""
    known = keyboards.groups(keyboard)
    if not known:
        return _ids(keyboard, True) | _ids(keyboard, False)
    return {keyboards.sound_id(r) for group, rows in known for r in rows
            if r[1] == 0 or keyboards.is_standard(r, keyboards.kind_of(group, r[0], r[1], r[3]))}


def sound(path: str, start: float, end: float) -> bytes:
    """A part of a sound file as a WAV file, exact to the sample"""
    import soundfile as sf

    with sf.SoundFile(path) as f:
        return wav(_faded(read_part(f, start, end), f.samplerate), f.samplerate)


def _faded(x: np.ndarray, rate: int) -> np.ndarray:
    """2 ms of fade at both ends: no click"""
    k = min(int(0.002 * rate), len(x) // 2)
    if k:
        ramp = np.linspace(0, 1, k, dtype=np.float32)[:, None]
        x[:k] *= ramp
        x[-k:] *= ramp[::-1]
    return x


def wav(x: np.ndarray, rate: int) -> bytes:
    """A sound (samples, channels) as a WAV file"""
    import soundfile as sf

    out = io.BytesIO()
    sf.write(out, np.clip(x, -1, 1), rate, format="WAV", subtype="PCM_16")
    return out.getvalue()
