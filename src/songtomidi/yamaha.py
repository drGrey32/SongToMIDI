"""The MIDI file for Yamaha's MIDI Song to Style app: the sections of the song, one after another, ready to convert.

The app can take the sections and the parts of the style from texts in the file ("Utilize Song Meta Events for assigning
Sections/Parts" in its settings; MIDI Song to Style Owner's Manual, page 32). This file has these texts:
- a Marker at the start of each section ("Intro 1", "Main A", "Fill A", ...) and "End of Section" after the last one;
- a Track Name for each part of the style ("Rhy1", "Rhy2", "Bass", "Chd1", "Chd2", "Pad", "Phr1", "Phr2").

Each section starts exactly on a bar line, at one tempo. The notes go to the exact places of the song's own rhythm (also
a swing), so no note falls out of a section because it started 5 ms before the bar line. A note that is still held when a
section starts is played again at its start: in a loop, it would be missing.

SongToMIDI has no connection with Yamaha. This module writes standard MIDI only.
"""
from __future__ import annotations

import io
import logging
from collections import defaultdict

import numpy as np

from . import balance
from . import chords as C
from .merge import chord_mask
from .sections import NAMES, ONE_BAR

log = logging.getLogger("songtomidi")

PPQ = 480
# part, name in the window, MIDI channel (0 = channel 1): the channels that a style file uses
PARTS = [("Rhy1", "Rhythm 1", 8), ("Rhy2", "Rhythm 2", 9), ("Bass", "Bass", 10), ("Chd1", "Chord 1", 11),
         ("Chd2", "Chord 2", 12), ("Pad", "Pad", 13), ("Phr1", "Phrase 1", 14), ("Phr2", "Phrase 2", 15)]
DRUM_PARTS = ("Rhy1", "Rhy2")
# The models that MIDI Song to Style 1.2.0 lists
KEYBOARDS = ["PSR-SX720", "PSR-SX920", "PSR-SX620", "PSR-SX600", "Genos2", "PSR-A5000", "PSR-A700", "PSR-E583",
             "PSR-E483", "PSR-E383", "PSR-EW320", "PSR-I300", "EZ-310"]
NO_KEYBOARD = "none"
# Drum sounds that are not part of a drum kit: a player can switch them off with Rhythm 1
PERCUSSION = {39, 54, 56, 58} | set(range(60, 82))
TRIM_MAX = 24.0                # dB: the largest correction of a volume that the user can keep for a sound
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

# Sounds of the keyboard itself: (name, bank LSB, program 1 to 128), bank MSB 0. Only sounds that have the same number in
# the Data Lists of four models (PSR-S775 2018, Genos 2019, PSR-SX700 2019, PSR-SX600 2020): they stay from model to model.
# A keyboard that does not have one of them plays the basic sound of the same program.
_OWN = {
    "piano": [("ConcertGrand", 115, 1), ("GrandPiano", 113, 1), ("WarmGrand", 114, 1), ("BrightPiano", 112, 2),
              ("HonkyTonk", 112, 4)],
    "epiano": [("SuitcaseEP", 118, 5), ("ElectricPiano", 119, 5), ("GalaxyEP", 114, 5), ("PhaseEP", 120, 5),
               ("DX Ballad", 124, 6), ("ModernEP", 115, 6)],
    "clavi": [("ClaviBright", 112, 8), ("StereoClavi", 114, 8), ("WahClavi", 113, 8), ("Harpsichord", 112, 7)],
    "bells": [("Vibraphone", 112, 12), ("Marimba", 112, 13), ("Xylophone", 112, 14), ("Glockenspiel", 112, 10),
              ("Celesta", 112, 9), ("MusicBox", 112, 11), ("TubularBells", 112, 15)],
    "organ": [("JazzOrgan1", 112, 17), ("RockOrgan1", 112, 19), ("RotaryOrgan", 117, 19), ("GospelOrgan", 119, 17),
              ("60sOrgan", 116, 18), ("ChapelOrgan1", 113, 20)],
    "accordion": [("Accordion", 116, 22), ("MusetteAccordion", 112, 22), ("Bandoneon", 113, 24), ("Harmonica", 112, 23)],
    "nylon": [("DynamicNylonGtr", 116, 25), ("ClassicalGuitar", 115, 25), ("NylonMute", 119, 25)],
    "steel": [("DynamicSteelGtr", 116, 26), ("SteelGuitar", 117, 26), ("FolkGuitar", 112, 26), ("CampfireGuitar", 115, 26),
              ("12StringGuitar", 113, 26), ("SteelMute", 120, 26)],
    "clean": [("CleanGuitar", 112, 28), ("SolidGuitar", 118, 28), ("ChorusGuitar", 124, 28), ("ElectricGuitar", 114, 29),
              ("JazzGuitar", 115, 27), ("FunkGuitar", 116, 29), ("MutedGuitar", 119, 29), ("TremoloGuitar", 113, 28)],
    "drive": [("OverdriveGuitar", 112, 30), ("RockGuitar", 116, 30), ("BluesGuitar", 117, 30),
              ("DistortionGuitar", 112, 31), ("CrunchGuitar", 113, 31), ("HeavyStack", 114, 31), ("PowerLead", 115, 31)],
    "bass": [("ElectricBass", 114, 34), ("MellowFinger", 112, 34), ("PickBass", 112, 35), ("PickDynoBass", 113, 35),
             ("FretlessBass", 112, 36), ("FunkBass", 112, 38), ("AcousticBass3", 112, 33)],
    "synthbass": [("AnalogBass", 112, 40), ("80sSynthBass", 115, 40), ("ResonanceBass", 112, 39), ("SubBass", 114, 40),
                  ("PunchyBass", 117, 39), ("DrySynthBass", 116, 40)],
    "strings": [("Strings mf", 118, 49), ("OrchStrings", 113, 49), ("ChamberStrings", 112, 50), ("SlowStrings", 113, 50),
                ("Strings Pad", 117, 50), ("DiscoStrings1", 123, 50), ("SynthStrings1", 112, 51),
                ("AnalogStrings", 112, 52), ("PizzicatoStrings", 113, 46), ("Harp", 112, 47)],
    "voice": [("UuhChoir", 115, 53), ("Choir", 112, 53), ("HahChoir", 114, 53), ("GospelVoices", 116, 53),
              ("AirChoir", 112, 55)],
    "brass": [("PopBrass", 117, 63), ("BrassSection", 112, 62), ("BigBandBrass", 113, 62), ("SynthBrass", 112, 63),
              ("80sBrass", 113, 63), ("FrenchHorns", 112, 61), ("Trumpet", 115, 57), ("Trombone", 116, 58)],
    "sax": [("SaxSection", 116, 67), ("TenorSax", 117, 67), ("AltoSax", 114, 66), ("SopranoSax", 113, 65),
            ("BaritoneSax2", 112, 68)],
    "wind": [("ClassicalFlute", 115, 74), ("Clarinet", 112, 72), ("ClassicalOboe", 113, 69), ("PanPipes", 113, 76),
             ("Recorder", 112, 75), ("Bassoon", 112, 71)],
    "lead": [("SawLead", 112, 82), ("SquareLead", 112, 81), ("BigLead", 113, 82), ("MiniLead", 114, 81),
             ("AeroLead", 112, 84)],
    "pad": [("NeoWarmPad", 115, 90), ("AnalogPad", 120, 90), ("PopPad", 112, 91), ("XenonPad", 112, 92),
            ("DarkPad", 118, 96), ("Fantasia", 112, 89), ("GlassPad", 114, 94)],
}
_FAMILY = [("piano", range(0, 4)), ("epiano", (4, 5)), ("clavi", (6, 7)), ("bells", range(8, 16)), ("organ", range(16, 21)),
           ("accordion", (21, 22, 23)), ("nylon", (24,)), ("steel", (25,)), ("clean", (26, 27, 28, 31)), ("drive", (29, 30)),
           ("bass", range(32, 38)), ("synthbass", (38, 39)), ("strings", range(40, 52)), ("voice", range(52, 55)),
           ("brass", range(55, 64)), ("sax", range(64, 68)), ("wind", range(68, 80)), ("lead", range(80, 88)),
           ("pad", range(88, 104)), ("clean", (104, 105, 106, 107)), ("bells", range(108, 120)), ("pad", range(120, 128))]
_KITS = [("StandardKit1", 1), ("StudioKit", 87), ("PowerKit1", 88), ("AcousticKit", 90), ("RealDrumKit", 92), ("RockKit", 91),
         ("RoomKit", 9), ("JazzKit", 33), ("BrushKit", 41), ("ElectroKit", 25), ("AnalogT8Kit", 59), ("DanceKit", 28),
         ("HipHopKit", 57), ("HouseKit", 61)]
_XG_KITS = [("Standard Kit", 1), ("Room Kit", 9), ("Rock Kit", 17), ("Electro Kit", 25), ("Analog Kit", 26), ("Jazz Kit", 33),
            ("Brush Kit", 41), ("Symphony Kit", 49)]
OWN_SOUNDS = ("PSR-SX720", "PSR-SX600")
# the kit for each General MIDI kit that sounds.py hears (electronic, TR-808, brushes): (own sounds, basic sounds)
_KIT_FOR = {24: (28, 25), 25: (59, 26), 40: (41, 41)}


def family(program: int) -> str:
    return next(name for name, programs in _FAMILY if program in programs)


def voices(keyboard: str, program: int, drums: bool) -> list[dict]:
    """The sounds to choose from for a track, the best one first. id: "MSB/LSB/program (1 to 128)"."""
    if drums:
        own = keyboard in OWN_SOUNDS
        first = _KIT_FOR.get(program, (1, 1))[0 if own else 1]
        kits = sorted(_KITS if own else _XG_KITS, key=lambda k: k[1] != first)
        return [{"id": f"127/0/{pc}", "name": name} for name, pc in kits]
    same = {"id": f"0/0/{program + 1}", "name": GM[program]}
    group = family(program)
    if keyboard in OWN_SOUNDS:
        own = [{"id": f"0/{lsb}/{pc}", "name": name} for name, lsb, pc in _OWN[group]]
        own.sort(key=lambda v: int(v["id"].split("/")[2]) != program + 1)          # the same instrument first
        return own + [{**same, "name": same["name"] + " (basic)"}]
    rest = [p for name, programs in _FAMILY if name == group for p in programs if p != program]
    return [same] + [{"id": f"0/0/{p + 1}", "name": GM[p]} for p in rest]


def _voice(vid: str, keyboard: str, program: int, drums: bool) -> tuple[int, int, int]:
    known = voices(keyboard, program, drums)
    use = vid if any(v["id"] == vid for v in known) else known[0]["id"]
    msb, lsb, pc = (int(x) for x in use.split("/"))
    return msb, lsb, pc - 1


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
                        "program": int(p.program), "pan": int(p.pan), "notes": x})
    return out


def assign(tracks: list[dict], beat_s: float) -> dict[int, str]:
    """The part of the style for each track ("" = leave out). No vocals: the player plays the melody."""
    use: dict[int, str] = {t["id"]: "" for t in tracks}
    free = [p for p, _, _ in PARTS]

    def give(t, *wanted) -> bool:
        for part in wanted:
            if part in free:
                free.remove(part)
                use[t["id"]] = part
                return True
        return False

    drums = [t for t in tracks if t["drums"]]
    for t in drums:
        give(t, "Rhy1") if t["name"] == "Percussion" else give(t, "Rhy2", "Rhy1")
    rest = [t for t in tracks if not t["drums"] and t["stem"] != "vocals" and family(t["program"]) != "voice"]
    basses = [t for t in rest if t["stem"] == "bass" or 32 <= t["program"] <= 39]
    if basses:
        best = max(basses, key=lambda t: (t["stem"] == "bass", len(t["notes"])))
        give(best, "Bass")
    rest = [t for t in rest if t not in basses]
    rest.sort(key=lambda t: -len(t["notes"]))
    most = len(rest[0]["notes"]) if rest else 0
    for t in rest:
        n = t["notes"]
        if len(n) < max(8, 0.02 * most):
            continue
        together = float(np.mean(chord_mask(n)))
        length = float(np.median(n[:, 1] - n[:, 0])) / max(beat_s, 0.1)
        if family(t["program"]) in ("strings", "pad", "organ") and length >= 0.9 and give(t, "Pad"):
            continue
        if together >= 0.4 or t["name"].endswith("chords"):
            order = ("Chd1", "Chd2") if t["stem"] == "guitar" else ("Chd2", "Chd1")
            if not give(t, *order):
                give(t, "Pad", "Phr2", "Phr1")
        elif not give(t, "Phr1", "Phr2"):
            give(t, "Chd1", "Chd2", "Pad")
    return use


# ---- the rhythm of the song ------------------------------------------------------------------------------------------

def rhythm(u: np.ndarray, compound: bool) -> np.ndarray:
    """The places in a beat (0 to 1) that the notes of the song use: 4 sixteenths, a swing with its own ratio, or
    triplets. u: the starts of the notes in beats."""
    if compound:
        return np.arange(6) / 6
    f = np.asarray(u) % 1.0
    choices = [np.arange(4) / 4]
    if len(f) >= 32:
        choices.append(np.arange(3) / 3)
        for s in np.arange(0.54, 0.73, 0.01):
            choices += [np.array([0, s]), np.array([0, s / 2, 0.5, 0.5 + s / 2])]
    best = None
    for c in choices:
        d = np.min(np.abs(f[:, None] - np.append(c, 1.0)[None]), 1)
        cost = float(np.mean(np.minimum(d, 0.1))) + 0.004 * len(c) + (0.004 if c is not choices[0] else 0.0) if len(f) else 0
        if best is None or cost < best[0]:
            best = (cost, c)
    return best[1]


def snap(u: np.ndarray, places: np.ndarray, compound: bool) -> np.ndarray:
    """Each start at its exact place. Beats that fit triplets much better get triplets (a fill in a straight song)."""
    def to(c):
        c = np.append(c, 1.0)
        base = np.floor(u)
        k = np.argmin(np.abs((u - base)[:, None] - c[None]), 1)
        return base + c[k]

    out = to(places)
    if compound:
        return out
    # beats with other places than the rest of the song: a straight fill in a swing song, triplets, a roll of 32nd notes
    others = [(to(np.arange(n) / n), at_least) for n, at_least in ((4, 3), (3, 3), (8, 5)) if n != len(places)
              or not np.allclose(places, np.arange(n) / n)]
    beat = np.floor(u + 0.1).astype(int)
    for b in np.unique(beat):
        sel = beat == b
        own, new = float(np.abs(out[sel] - u[sel]).mean()), None
        if own <= 0.03:
            continue
        for v, at_least in others:
            far = float(np.abs(v[sel] - u[sel]).mean())
            if len(np.unique(v[sel])) >= at_least and far < 0.4 * own:
                own, new = far, v
        if new is not None:
            out[sel] = new[sel]
    # a single note far from each place, but exactly on a sixteenth note or a triplet
    for v, _ in others[:2]:
        sel = (np.abs(out - u) > 0.07) & (np.abs(v - u) < 0.025)
        out[sel] = v[sel]
    return out


# ---- the song as data for the window ----------------------------------------------------------------------------------

def prepare(planned, grid, found: dict, song_chords, key: dict, title: str, artist: str, seconds: float,
            loud: dict | None = None) -> dict:
    """Everything that the section screen and `midi` need, as plain numbers and texts. A shuffle is 4/4 with triplets here,
    as in the styles of the keyboard, also when the score sheet writes it as 12/8. loud: how loud each instrument track is
    in each bar of the recording (balance.heard)."""
    from .sections import edges

    compound = bool(grid.eighths)

    beats = np.asarray(grid.times, np.float64)
    beat_s = float(np.median(np.diff(beats)))
    tracks = tracks_of(planned)
    use = assign(tracks, beat_s)
    onsets = [t["notes"][:, 0] for t in tracks if t["stem"] != "vocals"] or [t["notes"][:, 0] for t in tracks]
    u = np.interp(np.concatenate(onsets), beats, np.arange(len(beats))) if onsets else np.zeros(0)
    return {
        "title": title, "artist": artist, "seconds": float(seconds),
        "beats": [round(float(x), 4) for x in beats], "lines": [int(x) for x in edges(grid)], "meter": int(grid.meter),
        "compound": bool(compound), "sure": round(float(grid.sure), 3), "key": key,
        "tempo": 60.0 / beat_s * (1.5 if compound else 1.0),
        "places": [round(float(x), 4) for x in rhythm(u, compound)],
        "sections": found["sections"], "phrases": found["phrases"],
        "chords": [[c.root, c.kind, c.bass] if c else None for c in song_chords],
        "tracks": [{**t, "part": use[t["id"]], "notes": np.round(t["notes"], 4).tolist()} for t in tracks],
        "loud": loud or {},
    }


def lines_of(raw: dict, beat: int = 0) -> list[int]:
    """The bar lines (beat numbers) when beat 1 is `beat` beats later than SongToMIDI thinks."""
    beat = int(beat) % raw["meter"]
    return [x + beat for x in raw["lines"] if x + beat < len(raw["beats"])]


def flats(raw: dict, shift: int = 0) -> bool:
    return _fifths(raw["key"]["fifths"], shift) < 0


def _fifths(fifths: int, shift: int) -> int:
    f = (fifths + 7 * shift) % 12
    return f - 12 if f > 6 or (f == 6 and fifths < 0) else f


# ---- the file --------------------------------------------------------------------------------------------------------

def check(raw: dict, choice: dict) -> dict:
    """The user's choice with only values that fit the song. An unknown value is left out, never an error."""
    lines = lines_of(raw, choice.get("beat") or 0)
    bars = len(lines) - 1
    sections = {}
    for s in choice.get("sections") or raw["sections"]:
        name, bar, n = str(s.get("name")), int(s.get("bar", 0)), int(s.get("bars", 1))
        if name in NAMES and 0 <= bar < bars:
            n = 1 if name in ONE_BAR else max(1, min(n, bars - bar, 32))
            sections[name] = {"name": name, "bar": bar, "bars": n}
    known = {p for p, _, _ in PARTS}
    parts, sounds = {}, {}
    for t in raw["tracks"]:
        part = str((choice.get("parts") or {}).get(str(t["id"]), t["part"]))
        parts[t["id"]] = part if part in known and (part in DRUM_PARTS) == t["drums"] else ""
        sounds[t["id"]] = str((choice.get("voices") or {}).get(str(t["id"]), ""))
    shift = int(choice.get("shift") or 0)
    trims = {str(k): float(np.clip(v, -TRIM_MAX, TRIM_MAX)) for k, v in (choice.get("trims") or {}).items()}
    return {"sections": [sections[n] for n in NAMES if n in sections], "parts": parts, "voices": sounds, "trims": trims,
            "shift": max(-6, min(6, shift)), "beat": int(choice.get("beat") or 0) % raw["meter"],
            "keyboard": str(choice.get("keyboard") or "")}


def _ascii(text: str, most: int = 60) -> str:
    import unicodedata

    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().strip()[:most]


def _beat_s(raw: dict) -> float:
    return 60.0 / raw["tempo"] * (1.5 if raw["compound"] else 1.0)


def _arrange(raw: dict, c: dict) -> tuple[list[dict], dict[str, tuple[int, int, int]], dict[str, str]]:
    """The style as sections with notes. -> (sections, the sound of each part, the kind of sound of each part). A section:
    {"name", "a", "b" (its beats in the song), "seconds", "notes": {part: array of (start, end in beats, pitch, velocity)}}."""
    beats = np.asarray(raw["beats"], np.float64)
    lines, compound = lines_of(raw, c["beat"]), raw["compound"]
    places = np.asarray(raw["places"], np.float64)
    index = np.arange(len(beats), dtype=np.float64)

    # each part: the notes of its tracks in beats, at their exact places
    notes: dict[str, list] = defaultdict(list)
    sounds: dict[str, tuple[int, int, int]] = {}
    kinds: dict[str, str] = {}
    for t in raw["tracks"]:
        part = c["parts"][t["id"]]
        if not part or not t["notes"]:
            continue
        x = np.asarray(t["notes"], np.float64)
        u = np.interp(x[:, 0], beats, index)
        end = np.interp(x[:, 1], beats, index)
        on = snap(u, places, compound)
        length = np.maximum(end - u, 0.06)
        pitch = x[:, 2].astype(int) + (0 if t["drums"] else c["shift"])
        for a, n, p, v in zip(on, length, pitch, x[:, 3]):
            if 0 <= p <= 127:
                notes[part].append((float(a), float(a + n), int(p), int(max(1, min(127, round(v))))))
        if part not in sounds:                                   # two tracks in one part: the sound of the first
            sounds[part] = _voice(c["voices"][t["id"]], c["keyboard"], t["program"], t["drums"])
            kinds[part] = "kit" if t["drums"] else family(t["program"])
    sections = []
    for s in c["sections"]:
        a, b = lines[s["bar"]], lines[s["bar"] + s["bars"]]
        here = {part: _cut(sorted(rows), a, b, drums=part in DRUM_PARTS) for part, rows in notes.items()}
        sections.append({"name": s["name"], "a": a, "b": b, "bars": (s["bar"], s["bar"] + s["bars"]),
                         "seconds": (b - a) * _beat_s(raw),
                         "notes": {part: np.array(rows, np.float64) for part, rows in here.items() if rows}})
    return sections, {p: v for p, v in sounds.items() if p in notes}, {p: k for p, k in kinds.items() if p in notes}


def _shares(raw: dict, c: dict, sections: list[dict]) -> dict[str, float | None]:
    """How loud each part is in the recording (dB), in the Main sections where it plays. None: not measured."""
    loud, lines = raw.get("loud") or {}, np.asarray([raw["beats"][x] for x in raw["lines"]])
    main = [s for s in sections if s["name"].startswith("Main")] or sections
    bars = sorted({b for s in main for b in range(*s["bars"])})
    power: dict[int, np.ndarray] = {}                            # track: the energy of its notes in each of these bars
    for t in raw["tracks"]:
        x = np.asarray(t["notes"], np.float64).reshape(-1, 4)
        e = 10 ** (balance.energy("kit" if t["drums"] else family(t["program"]), x[:, 2], x[:, 1] - x[:, 0], x[:, 3]) / 10)
        at = np.searchsorted(lines, x[:, 0] + 0.03) - 1
        power[t["id"]] = np.array([e[at == b].sum() for b in bars])
    out: dict[str, float | None] = {}
    for part in {p for p in c["parts"].values() if p}:
        whole, count, known = 0.0, np.zeros(len(bars), bool), True
        for t in raw["tracks"]:
            if c["parts"][t["id"]] != part:
                continue
            rows = loud.get(t["stem"])
            if not rows:
                known = False
                continue
            same = sum(power[q["id"]] for q in raw["tracks"] if q["stem"] == t["stem"])       # its part of the instrument track
            own = np.where(same > 0, power[t["id"]] / np.maximum(same, 1e-12), 0.0)
            level = np.array([10 ** (rows[b] / 10) if b < len(rows) else 0.0 for b in bars])
            whole += float((own * level).sum())
            count |= power[t["id"]] > 0
        out[part] = float(10 * np.log10(whole / count.sum())) if known and whole > 0 and count.any() else None
    return out


def sound_key(part: str, sound: tuple[int, int, int]) -> str:
    """The name under which SongToMIDI keeps the volume of a sound that the user corrected. The percussion in Rhythm 1 has the
    kit of Rhythm 2, but its own volume."""
    msb, lsb, program = sound
    return ("Rhy1 " if part == "Rhy1" else "") + f"{msb}/{lsb}/{program + 1}"


def _levelled(raw: dict, c: dict):
    """-> (sections with the final velocities, sounds, {part: the automatic volume}, {part: the volume in the file})."""
    sections, sounds, kinds = _arrange(raw, c)
    auto = balance.level(sections, kinds, _shares(raw, c, sections), _beat_s(raw))
    louder = {p: c["trims"].get(sound_key(p, sounds[p]), 0.0) for p in auto}
    final = {p: int(np.clip(round(v * 10 ** (louder[p] / 40)), 1, 127)) for p, v in auto.items()}
    return sections, sounds, auto, final


def volumes(raw: dict, choice: dict) -> dict[str, dict]:
    """{part: {"auto": the volume that SongToMIDI calculates, "now": the volume in the file, "key": sound_key}}."""
    c = check(raw, choice)
    if not c["sections"]:
        return {}
    _, sounds, auto, final = _levelled(raw, c)
    return {p: {"auto": auto[p], "now": final[p], "key": sound_key(p, sounds[p])} for p in auto}


def trim(auto: int, wanted: int) -> float:
    """The correction (dB) that makes the automatic volume the wanted one."""
    return float(np.clip(40 * np.log10(max(1, wanted) / max(1, auto)), -TRIM_MAX, TRIM_MAX))


def midi(raw: dict, choice: dict) -> bytes:
    """The file for MIDI Song to Style."""
    import mido

    c = check(raw, choice)
    if not c["sections"]:
        raise ValueError("no sections")
    meter, compound, shift = raw["meter"], raw["compound"], c["shift"]
    beat_ticks = PPQ * 3 // 2 if compound else PPQ
    sections, sounds, _, volume = _levelled(raw, c)

    # the place of each section in the file (ticks)
    tick = 0
    for s in sections:
        s["at"] = tick
        tick += -(-(s["b"] - s["a"]) // meter) * meter * beat_ticks      # a short bar (2/4 in 4/4) is filled up with silence
    end_tick = tick

    mid = mido.MidiFile(type=1, ticks_per_beat=PPQ, charset="latin-1")
    head = [(0, mido.MetaMessage("track_name", name=_ascii(raw["title"]) or "Song")),
            (0, mido.MetaMessage("sequencer_specific", data=[0x43, 0x7B, 0x00, 0x58, 0x46, 0x30, 0x32, 0x00, 0x02])),
            (0, mido.MetaMessage("time_signature", numerator=meter * 3 if compound else meter,
                                 denominator=8 if compound else 4)),
            (0, mido.MetaMessage("key_signature", key=_key(raw["key"], shift))),
            (0, mido.MetaMessage("set_tempo", tempo=int(round(60e6 / raw["tempo"])))),
            (0, mido.Message("sysex", data=[0x43, 0x10, 0x4C, 0x00, 0x00, 0x7E, 0x00]))]            # XG System On
    flat = flats(raw, shift)
    for s in sections:
        head.append((s["at"], mido.MetaMessage("marker", text=s["name"])))
        before = None
        for i in range(s["a"], s["b"]):
            v = raw["chords"][i] if i < len(raw["chords"]) else None
            if v and v != before:
                head.append((s["at"] + (i - s["a"]) * beat_ticks,
                             mido.MetaMessage("sequencer_specific", data=C.xf_event(C.Chord(*v), shift, flat))))
                before = v
    head.append((end_tick, mido.MetaMessage("marker", text="End of Section")))
    mid.tracks.append(_track(head, end_tick))

    place = {c["parts"][t["id"]]: int(t.get("pan", 64)) for t in reversed(raw["tracks"]) if t["notes"]}      # as its sound: the first track
    for part, _, channel in PARTS:
        if part not in sounds:
            continue
        msb, lsb, program = sounds[part]
        ev = [(0, mido.MetaMessage("track_name", name=part)),
              (0, mido.Message("control_change", channel=channel, control=0, value=msb)),
              (0, mido.Message("control_change", channel=channel, control=32, value=lsb)),
              (0, mido.Message("program_change", channel=channel, program=program)),
              # one time only: MIDI Song to Style then shows that the volume does not change in the song (manual, page 16)
              (0, mido.Message("control_change", channel=channel, control=7, value=volume.get(part, 100))),
              (0, mido.Message("control_change", channel=channel, control=10, value=place.get(part, 64))),
              (0, mido.Message("control_change", channel=channel, control=11, value=127))]
        for s in sections:
            at = s["at"]
            for x, y, p, v in s["notes"].get(part, ()):
                t0, t1 = at + int(round(x * beat_ticks)), at + int(round(y * beat_ticks))
                t1 = max(t0 + 20, min(t1, at + (s["b"] - s["a"]) * beat_ticks - 4))
                ev.append((t0, mido.Message("note_on", channel=channel, note=int(p), velocity=int(round(v)))))
                ev.append((t1, mido.Message("note_off", channel=channel, note=int(p), velocity=64)))
        mid.tracks.append(_track(ev, end_tick))
    out = io.BytesIO()
    mid.save(file=out)
    return out.getvalue()


def _cut(rows, a: int, b: int, drums: bool) -> list[tuple[float, float, int, int]]:
    """The notes of beats a to b, in beats from a. A note that is held into the section is played again at its start."""
    here: dict[int, list] = defaultdict(list)
    for x, y, p, v in rows:
        if x >= b - 1e-6:
            break
        if x >= a - 1e-6:
            here[p].append([x - a, y - a, v])
        elif not drums and y >= a + 0.75:
            here[p].append([0.0, y - a, v])
    out = []
    for p, list_ in here.items():
        list_.sort()
        kept: list = []
        for x, y, v in list_:
            if kept and x - kept[-1][0] < 0.02:                 # the same note two times at one place: one note
                kept[-1][1], kept[-1][2] = max(kept[-1][1], y), max(kept[-1][2], v)
                continue
            if kept:
                kept[-1][1] = min(kept[-1][1], x - 0.01)        # the same note again: the first one stops
            kept.append([x, y, v])
        out += [(x, max(y, x + 0.05), p, v) for x, y, v in kept]
    return sorted(out)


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


_MAJOR = {0: "C", 1: "G", 2: "D", 3: "A", 4: "E", 5: "B", 6: "F#", 7: "C#", -1: "F", -2: "Bb", -3: "Eb", -4: "Ab", -5: "Db",
          -6: "Gb", -7: "Cb"}
_MINOR = {0: "Am", 1: "Em", 2: "Bm", 3: "F#m", 4: "C#m", 5: "G#m", 6: "D#m", 7: "A#m", -1: "Dm", -2: "Gm", -3: "Cm", -4: "Fm",
          -5: "Bbm", -6: "Ebm", -7: "Abm"}


def _key(key: dict, shift: int) -> str:
    return (_MAJOR if key["mode"] == "major" else _MINOR)[_fifths(key["fifths"], shift)]


def keys(raw: dict) -> list[dict]:
    """The keys to choose from: [{"shift": -5 to 6, "name": "C major"}], the key of the song first."""
    order = sorted(range(-5, 7), key=lambda s: (s != 0, s))
    out = []
    for s in order:
        name = _key(raw["key"], s)
        text = name.rstrip("m") if raw["key"]["mode"] == "minor" else name
        out.append({"shift": s, "name": text.replace("#", "\u266f").replace("b", "\u266d") + " " + raw["key"]["mode"],
                    "easy": name in ("C", "Am")})
    return out


# ---- for the window --------------------------------------------------------------------------------------------------

def view(raw: dict, keyboard: str = "", trims: dict | None = None) -> dict:
    """What the page needs (no notes: it has the pictures of the tracks)."""
    return {
        **{k: raw[k] for k in ("title", "artist", "seconds", "beats", "lines", "meter", "compound", "sure", "tempo",
                               "sections", "phrases", "chords")},
        "time": _time(raw), "keys": [{**k, "flats": flats(raw, k["shift"])} for k in keys(raw)],
        "chordTypes": [t[0] for t in C.TYPES], "names": list(NAMES), "oneBar": list(ONE_BAR),
        "parts": [[p, name] for p, name, _ in PARTS], "drumParts": list(DRUM_PARTS), "keyboards": KEYBOARDS,
        "keyboard": keyboard, "volumes": volumes(raw, {"keyboard": keyboard, "trims": trims}),
        "tracks": [{"id": t["id"], "name": t["name"], "stem": t["stem"], "drums": t["drums"], "part": t["part"],
                    "notes": len(t["notes"]), "voices": voices(keyboard, t["program"], t["drums"])} for t in raw["tracks"]],
    }


def _time(raw: dict) -> str:
    return f"{raw['meter'] * 3}/8" if raw["compound"] else f"{raw['meter']}/4"


def chord_sheet(raw: dict, choice: dict) -> dict:
    """The whole song as bars with chords, and which section to play for each phrase."""
    c = check(raw, choice)
    lines = lines_of(raw, c["beat"])
    flat, shift = flats(raw, c["shift"]), c["shift"]
    has = {s["name"] for s in c["sections"]}
    names = {"intro": "Intro 1", "ending": "Ending 1", **{x: "Main " + x for x in "ABCD"}}
    phrases_ = []
    for a, b, tag in raw["phrases"]:
        bars = []
        for x, y in zip(lines[a:b], lines[a + 1:b + 1]):
            cells, before = [], None
            for i in range(x, y):
                v = raw["chords"][i] if i < len(raw["chords"]) else None
                name = C.Chord(*v).name(flat, shift) if v else ""
                cells.append(name if name != before else "")
                before = name
            bars.append(cells)
        name = names.get(tag, "")
        if bars:
            phrases_.append({"section": name if name in has else "", "bar": a + 1, "bars": bars})
    key = next(k["name"] for k in keys(raw) if k["shift"] == shift) if -5 <= shift <= 6 else raw["key"]["name"]
    return {"title": raw["title"], "artist": raw["artist"], "key": key, "time": _time(raw), "tempo": round(raw["tempo"]),
            "meter": raw["meter"], "phrases": phrases_}


def sound(path: str, start: float, end: float) -> bytes:
    """A part of the song as a WAV file, exact to the sample. 2 ms of fade at both ends: a loop has no click."""
    import soundfile as sf

    with sf.SoundFile(path) as f:
        a = max(0, int(round(start * f.samplerate)))
        n = max(0, int(round(end * f.samplerate)) - a)
        f.seek(min(a, f.frames))
        x = f.read(n, dtype="float32", always_2d=True)
        if len(x) < n:
            x = np.concatenate([x, np.zeros((n - len(x), f.channels), np.float32)])
        k = min(int(0.002 * f.samplerate), n // 2)
        if k:
            ramp = np.linspace(0, 1, k, dtype=np.float32)[:, None]
            x[:k] *= ramp
            x[-k:] *= ramp[::-1]
        out = io.BytesIO()
        sf.write(out, x, f.samplerate, format="WAV", subtype="PCM_16")
    return out.getvalue()
