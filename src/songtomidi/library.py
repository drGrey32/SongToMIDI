"""A small library of sounds (library/sounds.ogg): about 170 kinds, for example a clean guitar with chorus or slow strings.

SongToMIDI cannot have the sounds of a Yamaha keyboard. But it can play the notes of the song with each kind of sound, and compare the
result with the recording (sounds.rank). And the user can hear an example of each kind with the notes of the song: `play`. keyboards.py
knows the kind of each sound of the keyboard.

The sounds come from two free sound sets, FluidR3 GM and MuseScore General (MIT licence, library/LICENSE.txt); tools/sound_library.py
made the file.
"""
from __future__ import annotations

import functools
import json
from pathlib import Path

import numpy as np

RATE = 32000
FADE_S, STRING_FADE_S = 0.1, 0.3                        # s: a note dies away after its end; the strings of a guitar are never silent at once
HOLD, GAP = 1.2, 0.3                                    # s: each note is held so long, and then ends
KIT_S = 0.7                                             # s: each hit of a drum kit
HITS = (36, 38, 37, 39, 42, 46, 49, 51, 41, 45, 48)
# the hits of a drum track that sound like one of HITS
LIKE = {35: 36, 40: 38, 44: 42, 26: 46, 52: 49, 55: 49, 57: 49, 53: 51, 59: 51, 43: 41, 47: 45, 50: 48, 31: 37, 28: 39, 27: 39, 29: 37, 30: 37, 32: 37, 33: 37, 34: 37,
        82: 70, 83: 54, 84: 81, 85: 75, 86: 64, 87: 64, 78: 62, 79: 63, 71: 76, 72: 76}         # ... or like one of PERCUSSION: a shaker, castanets
PERCUSSION = (54, 56, 58, 60, 61, 62, 63, 64, 65, 66, 67, 68, 69, 70, 73, 74, 75, 76, 77, 80, 81)      # the same in each kit
LATE, SOFT_START = 0.02, 0.012                          # s: a sound that speaks later than this starts in its middle, with so short a fade-in
KIT_FADE_S = 0.25                                       # a cymbal that is longer than KIT_S fades out
CRASH_S = 2.0                                           # s: a crash rings longer than KIT_S (_ring)
CYMBALS = {"kit": {49: 5.0, 51: 7.0}, "808kit": {49: 2.5}}      # the crash and the ride of these kits are 14, 17 and 8 dB softer than those of the others
FOLDER = Path(__file__).with_name("library")


@functools.cache
def index() -> dict[str, dict]:
    """{kind: {"program": General MIDI sound, "pitches" or "kit", "at": where its sounds start (s)}}"""
    return json.loads((FOLDER / "sounds.json").read_text(encoding="utf-8"))


@functools.lru_cache(400)
def notes_of(kind: str, which: int = 0) -> np.ndarray:
    """The recorded notes of a sound: (note, samples)."""
    import soundfile as sf

    row = index()[kind]
    drums = HITS if row.get("kit") else PERCUSSION if kind == "percussion" else None
    n, size = (len(drums), int(KIT_S * RATE)) if drums else (len(row["pitches"]), int((HOLD + GAP) * RATE))
    with sf.SoundFile(str(FOLDER / "sounds.ogg")) as f:
        f.seek(int(round(row["at"][which] * RATE)))
        return f.read(n * size, dtype="float32").reshape(n, size)


@functools.lru_cache(400)
def speaks(kind: str) -> tuple[int, ...]:
    """How many samples after its start each recorded note is there: strings get loud so slowly that a listener hears them 0.1 s after the beat. A
    player of the strings starts before the beat; here the sound starts in its middle."""
    out, step = [], int(0.004 * RATE)
    for x in notes_of(kind):
        x = x[: int(0.4 * RATE)]
        loud = np.sqrt(np.square(x[: len(x) // step * step]).reshape(-1, step).mean(1))
        at = int(np.argmax(loud >= 0.5 * loud.max())) * step
        out.append(min(at, int(0.25 * RATE)) if at > LATE * RATE else 0)
    return tuple(out)


def play(kind: str, notes, seconds: float, which: int = 0, live: bool = False, bends=()) -> np.ndarray:
    """The notes (start s, end s, pitch, velocity) with a sound of the library, mono at RATE. live: for the user, each sound is there on the beat
    (`speaks`), and a kit has its cymbals as loud as the other kits (CYMBALS). The comparison with a recording (sounds.rank) was made without this.
    bends: `render`"""
    row = index()[kind]
    if not row.get("kit"):
        return render(notes_of(kind, which), row["pitches"], notes, seconds, skip=speaks(kind) if live else (), bends=bends,
                      fade_s=STRING_FADE_S if live and 24 <= row["program"] < 29 else FADE_S)
    louder = CYMBALS.get(kind, {}) if live else {}
    return render(notes_of(kind, which), None, notes, seconds, louder=louder) + render(notes_of("percussion"), None, notes, seconds, PERCUSSION)


def _ring(x: np.ndarray) -> np.ndarray:
    """A crash that rings out for CRASH_S. The library has its first KIT_S: the rest is short pieces of its last part, at random places, which die
    away as fast as the recorded part does."""
    n, size, first = int(CRASH_S * RATE), int(0.08 * RATE), int(0.25 * RATE)
    loud = lambda at: float(np.sqrt(np.mean(np.square(x[at: at + size])))) + 1e-9
    start, last = int((KIT_S - KIT_FADE_S) * RATE) - size, len(x) - 2 * size
    fall = min(-2.5, np.log(loud(last) / loud(first)) / ((last - first) / RATE))        # of 1 s
    window, rng = np.hanning(size + 1)[:size].astype(np.float32), np.random.default_rng(0)
    out = np.zeros(n + size, np.float32)
    out[: start + size] = x[: start + size]
    out[start + size // 2: start + size] *= window[size // 2:]
    level = loud(start)
    for at in range(start + size // 2, n, size // 2):
        k = int(rng.integers(first, last))
        out[at: at + size] += x[k: k + size] * window * (level * np.exp(fall * (at - start) / RATE) / loud(k))
    return out[:n]


def render(sound: np.ndarray, pitches, notes, seconds: float, hits=HITS, louder=None, skip=(), bends=(), fade_s=FADE_S) -> np.ndarray:
    """The same with recorded notes (note, samples at RATE) of these pitches. pitches None: the hits of a drum kit. skip: `speaks`. bends: rows (s,
    semitones), the pitch bends of all notes from this moment on. fade_s: how fast a note dies away after its end."""
    out = np.zeros(int((seconds + 2) * RATE), np.float32)
    rows = np.asarray(notes, np.float64).reshape(-1, 4)
    if pitches is None:
        end = np.ones(sound.shape[1], np.float32)
        end[-int(KIT_FADE_S * RATE):] = np.linspace(1, 0, int(KIT_FADE_S * RATE)) ** 2
        crash = _ring(sound[hits.index(49)]) if 49 in hits and any(LIKE.get(int(r[2]), int(r[2])) == 49 for r in rows) else None
        for a, _, p, v in rows:
            p = LIKE.get(int(p), int(p))
            if p in hits and 0 <= a < seconds:
                i = int(a * RATE)
                x = (crash if p == 49 else sound[hits.index(p)] * end)[: len(out) - i]
                out[i: i + len(x)] += x * (v / 100) ** 1.5 * (louder or {}).get(p, 1.0)
        return out[: int(seconds * RATE)]
    pitches, fade = np.asarray(pitches), int(fade_s * RATE)
    keep, turn = int(0.45 * RATE), int((HOLD - 0.05) * RATE)     # a longer note repeats the last part of the recorded one ...
    ramp = np.linspace(1, 0, fade, dtype=np.float32)
    rows = rows[(rows[:, 0] >= 0) & (rows[:, 0] < seconds)]
    sizes = np.maximum((np.minimum(rows[:, 1] - rows[:, 0], seconds - rows[:, 0] + 1.5) * RATE).astype(int), 1)
    away = np.zeros(len(out) + 1)                                # how far the string is from its key at each moment (semitones)
    for t, value in bends:
        away[max(0, int(t * RATE)):] = value

    def tone(p: float, size: int, bent=0.0) -> np.ndarray:
        """The first samples of a note, as loud as it was recorded. bent: how far it is from its key at each sample"""
        j = int(np.argmin(np.abs(pitches - p)))
        x, step = sound[j], np.broadcast_to(2 ** ((p + bent - pitches[j]) / 12), size)
        at = np.arange(size) * step[0] if np.isscalar(bent) else np.cumsum(step) - step[0]
        at = at + (skip[j] if skip else 0)
        where = np.where(at < turn, at, keep + (at - turn) % (turn - keep))
        k = where.astype(np.int64)
        y = x[k] + (x[np.minimum(k + 1, len(x) - 1)] - x[k]) * (where - k)
        if at[-1] > turn:                                        # ... and dies away as before
            loud = [np.sqrt(np.mean(np.square(x[s: s + 3200]))) + 1e-9 for s in (keep, turn - 3200)]
            y = y * np.exp(min(0.0, float(np.log(loud[1] / loud[0]))) / (turn - 3200 - keep) * np.maximum(0, at - turn))
        y = y.astype(np.float32)
        if skip and skip[j]:
            soft = min(len(y), int(SOFT_START * RATE))
            y[:soft] *= np.linspace(0, 1, soft, dtype=np.float32)
        return y

    for p in np.unique(rows[:, 2]):                              # the longest note of a pitch; the shorter ones are its start
        mine = np.flatnonzero(rows[:, 2] == p)
        plain = tone(p, int(sizes[mine].max()) + fade)
        for (a, _, _, v), n in zip(rows[mine], sizes[mine]):
            i, gain = int(a * RATE), np.float32((v / 100) ** 1.5)
            bent = np.append(away[i: i + n], np.full(max(0, n + fade - len(away[i: i + n])), away[min(i + n, len(away)) - 1]))
            y = tone(p, n + fade, bent) if bent.any() else plain
            for start, note in ((i, y[:n] * gain), (i + n, y[n: n + fade] * ramp * gain)):
                note = note[: max(0, len(out) - start)]
                out[start: start + len(note)] += note
    return out[: int(seconds * RATE)]


# What each kind is, for the user: "SeventiesChorus" is a "clean guitar with chorus". A kind whose name says it needs no words.
WORDS = {
    "grand": "grand piano", "brightpiano": "bright piano", "mellowpiano": "soft piano", "upright": "upright piano", "ambientpiano": "piano in a large room",
    "egrand": "electric grand piano", "honky": "old, detuned piano", "pianostrings": "piano with strings", "rhodes": "electric piano",
    "rhodeschorus": "electric piano with chorus", "rhodestremolo": "electric piano with tremolo", "rhodesphaser": "electric piano with phaser",
    "rhodesdrive": "distorted electric piano", "wurli": "electric piano with reeds", "dx": "digital electric piano", "dxchorus": "soft digital electric piano",
    "dxbright": "bright digital electric piano", "claviwah": "clavi with wah", "jazzorgan": "jazz organ", "rotaryorgan": "organ with a turning speaker",
    "softorgan": "soft organ", "percorgan": "organ with a click", "comboorgan": "organ of the 60s", "rockorgan": "distorted organ", "pipeorgan": "church organ",
    "theatreorgan": "theatre organ", "reedorgan": "harmonium", "musette": "French accordion", "bandoneon": "tango accordion",
    "nylon": "nylon strings", "steel": "steel strings", "steel12": "12 strings", "steelmute": "steel strings, damped",
    "nylonmute": "nylon strings, damped", "jazzguitar": "jazz guitar", "pedalsteel": "steel guitar with slides", "clean": "clean guitar", "cleanwarm": "warm, clean guitar",
    "cleanchorus": "clean guitar with chorus", "cleantremolo": "clean guitar with tremolo", "cleanphaser": "clean guitar with phaser", "cleandelay": "clean guitar with echo",
    "cleanwah": "clean guitar with wah", "mutedguitar": "guitar, damped", "funkguitar": "short funk guitar", "crunch": "guitar, a little distorted",
    "overdrive": "overdriven lead guitar", "blueslead": "blues guitar", "distortion": "distorted guitar", "heavy": "heavy distorted guitar", "distortionwah": "distorted guitar with wah",
    "uprightbass": "acoustic bass", "fingerbass": "electric bass, fingers", "mutedbass": "electric bass, damped", "pickbass": "electric bass, pick", "fretless": "fretless bass",
    "slapbass": "slap bass", "synthbass1": "synthesizer bass", "synthbass2": "synthesizer bass", "resobass": "synthesizer bass with a filter", "sawbass": "bright synthesizer bass",
    "squarebass": "hollow synthesizer bass", "subbass": "very low synthesizer bass", "fmbass": "digital bass", "tremolostrings": "trembling strings", "pizzicato": "plucked strings",
    "strings": "strings", "slowstrings": "slow strings", "warmstrings": "warm strings", "violins": "violins", "cellos": "low strings", "spiccato": "short strings",
    "synthstrings1": "synthesizer strings", "synthstrings2": "synthesizer strings", "synthstrings3": "synthesizer strings", "choiraah": "choir, “aah”", "choirooh": "choir, “ooh”",
    "synthvoice": "synthesizer voices", "mutedtrumpet": "trumpet with a mute", "horn": "French horn", "brass": "brass section", "brassoctave": "brass section in octaves",
    "orchestrabrass": "orchestra brass", "synthbrass1": "synthesizer brass", "synthbrass2": "soft synthesizer brass", "synthbrass3": "synthesizer brass",
    "synthbrass4": "synthesizer brass", "saxsection": "saxophone section", "squarelead": "hollow synthesizer", "sinelead": "soft synthesizer", "sawlead": "bright synthesizer",
    "supersaw": "wide dance synthesizer", "synthpluck": "short synthesizer", "fifths": "synthesizer in fifths", "fantasia": "bell pad", "warmpad": "warm pad", "polysynth": "synthesizer chords",
    "voicepad": "pad with voices", "bowedpad": "glass pad", "metalpad": "metallic pad", "halopad": "heavenly pad", "sweeppad": "pad that opens slowly", "crystal": "bells",
    "atmosphere": "pad with a plucked start", "brightness": "bright pad", "goblin": "dark pad", "echoes": "pad with echoes",
    "kit": "for all music", "roomkit": "with a room", "rockkit": "loud, for rock", "jazzkit": "for jazz", "brushkit": "with brushes", "808kit": "808 drum machine",
    "dancekit": "dance drum machine", "electrokit": "electronic drums of the 80s",
}


# ---- which kinds an instrument can be ----------------------------------------------------------------------------------

ACOUSTIC = ("nylon", "ukulele", "steel", "steel12", "mandolin", "steelmute", "nylonmute")
ELECTRIC = ("jazzguitar", "pedalsteel", "clean", "cleanwarm", "cleanchorus", "cleantremolo", "cleanphaser", "cleandelay", "cleanwah", "mutedguitar",
            "funkguitar", "crunch", "overdrive", "blueslead", "distortion", "heavy", "distortionwah")
PADS = ("fantasia", "warmpad", "polysynth", "voicepad", "bowedpad", "metalpad", "halopad", "sweeppad", "rain", "soundtrack", "crystal", "atmosphere",
        "brightness", "goblin", "echoes", "startheme", "synthstrings1", "synthstrings2", "synthstrings3")
# General MIDI sounds that the note writer gives: the kinds to compare
CHOICES = {
    range(4): ("grand", "brightpiano", "mellowpiano", "upright", "ambientpiano", "egrand", "honky", "pianostrings"),
    range(4, 6): ("rhodes", "rhodeschorus", "rhodestremolo", "rhodesphaser", "rhodesdrive", "wurli", "dx", "dxchorus", "dxbright"),
    range(6, 7): ("harpsichord",), range(7, 8): ("clavi", "claviwah"), range(14, 15): ("tubular",),
    range(16, 19): ("jazzorgan", "rotaryorgan", "softorgan", "percorgan", "comboorgan", "rockorgan", "theatreorgan"),
    range(21, 22): ("accordion", "musette"), range(23, 24): ("bandoneon", "accordion", "musette"),
    range(24, 32): ACOUSTIC + ELECTRIC,
    range(32, 33): ("uprightbass", "fretless"), range(43, 44): ("contrabass", "uprightbass"),
    range(33, 38): ("fingerbass", "mutedbass", "pickbass", "fretless", "slapbass"),
    range(38, 40): ("synthbass1", "synthbass2", "resobass", "sawbass", "squarebass", "subbass", "fmbass"),
    range(40, 41): ("violin", "fiddle"), range(110, 111): ("fiddle", "violin"),
    range(44, 46): ("strings", "slowstrings", "warmstrings", "violins", "cellos", "tremolostrings", "pizzicato", "spiccato"),
    range(48, 50): ("strings", "slowstrings", "warmstrings", "violins", "cellos", "tremolostrings", "pizzicato", "spiccato"),
    range(50, 52): ("synthstrings1", "synthstrings2", "synthstrings3", "strings", "slowstrings"),
    range(52, 55): ("choiraah", "choirooh", "synthvoice", "voicepad"),
    range(56, 57): ("trumpet", "mutedtrumpet"), range(59, 60): ("mutedtrumpet", "trumpet"),
    range(61, 62): ("brass", "brassoctave", "orchestrabrass", "synthbrass1", "synthbrass2", "synthbrass3"),
    range(62, 64): ("synthbrass1", "synthbrass2", "synthbrass3", "synthbrass4", "brass"),
    range(66, 67): ("tenorsax", "saxsection"),
    range(80, 88): ("squarelead", "sinelead", "sawlead", "supersaw", "synthpluck", "calliope", "chifflead", "charang", "voxlead", "fifths", "basslead"),
    range(88, 104): PADS,
}


@functools.cache
def by_program() -> dict[int, str]:
    """{General MIDI sound: the usual kind for it}"""
    out: dict[int, str] = {}
    for kind, row in index().items():
        if not row.get("kit"):
            out.setdefault(row["program"], kind)
    return out


# the kind that is by far the most frequent for an instrument, and kinds that are rare in songs, or that are for one style of music only (sounds.rank)
USUAL = frozenset(("grand", "rhodes", "jazzorgan", "steel", "clean", "fingerbass", "strings", "sawlead", "warmpad", "synthbass1", "brass", "synthbrass1", "choiraah"))
ALSO_USUAL = frozenset(("nylon", "overdrive", "distortion"))     # guitars: each of these groups has its own usual sound
RARE = frozenset(("funkguitar", "mutedguitar", "ukulele", "mandolin", "pedalsteel", "cleantremolo", "cleanphaser", "cleanwah", "distortionwah", "nylonmute", "steelmute", "steel12", "honky",
                  "ambientpiano", "pianostrings", "egrand", "theatreorgan", "violins", "cellos", "spiccato", "calliope", "chifflead", "charang", "voxlead", "fifths",
                  "basslead", "goblin", "echoes", "startheme", "rain", "mutedbass", "slapbass", "fretless", "fiddle", "musette"))


def choices(program: int) -> tuple[str, ...]:
    return next((kinds for programs, kinds in CHOICES.items() if program in programs), ()) or tuple(filter(None, [by_program().get(program)]))


def usual(program: int, name: str = "") -> list[str]:
    """The kinds for an instrument that could not be heard: the most frequent one first. name: what the note writer calls it."""
    electric = name == "electric guitar"
    return sorted(choices(program), key=lambda k: (electric and k in ACOUSTIC, k not in USUAL, k in RARE))
