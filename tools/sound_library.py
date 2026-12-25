"""Make src/songtomidi/library/: short notes of about 170 kinds of sound, from two free General MIDI sound sets (MIT licence).

    python tools/sound_library.py <folder with FluidR3_GM.sf2 as "fluid.sf2" and MuseScore_General as "muse.sf3">

SongToMIDI plays the notes of a song with these sounds, compares each one with the recording (library.py), and lets the user hear an
example. KINDS says what each kind is. An effect (chorus, wah, an amplifier) makes the kinds that the sound sets do not have.
It needs tinysoundfont and scipy.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from songtomidi.library import GAP, HITS, HOLD, KIT_S, PERCUSSION, RATE  # noqa: E402

SR = 44100
LOW, MIDDLE, HIGH = (28, 38, 48), (43, 57, 71), (60, 72, 84)

# kind: (General MIDI sound 0 to 127, the notes, [sound set : bank : sound, with effects]). The first one is the example to hear.
KINDS = {
    "grand": (0, MIDDLE, ["m0:0", "f0:0"]), "brightpiano": (1, MIDDLE, ["m0:1", "f0:1"]), "mellowpiano": (0, MIDDLE, ["m8:0", "f0:0+dark"]),
    "upright": (0, MIDDLE, ["m8:0+boxy", "f0:0+boxy"]), "ambientpiano": (0, MIDDLE, ["m0:0+hall"]), "egrand": (2, MIDDLE, ["m0:2", "f0:2"]),
    "honky": (3, MIDDLE, ["m0:3", "f0:3"]), "pianostrings": (0, MIDDLE, ["m0:0&m0:49"]),
    "rhodes": (4, MIDDLE, ["m0:4", "f0:4"]), "rhodeschorus": (4, MIDDLE, ["m8:4", "f8:4"]), "rhodestremolo": (4, MIDDLE, ["m0:4+tremolo"]),
    "rhodesphaser": (4, MIDDLE, ["m0:4+phaser"]), "rhodesdrive": (4, MIDDLE, ["m0:4+drive2", "f0:4+drive2"]),
    "wurli": (4, MIDDLE, ["f0:4+drive1+thin", "m0:4+drive1+thin"]), "dx": (5, MIDDLE, ["m0:5", "f0:5"]), "dxchorus": (5, MIDDLE, ["m8:5", "f8:5"]),
    "dxbright": (5, MIDDLE, ["m0:5+bright"]), "harpsichord": (6, MIDDLE, ["m0:6", "f0:6", "f8:6"]), "clavi": (7, MIDDLE, ["m0:7", "f0:7"]),
    "claviwah": (7, MIDDLE, ["m0:7+wah"]),
    "celesta": (8, HIGH, ["m0:8"]), "glocken": (9, HIGH, ["m0:9"]), "musicbox": (10, HIGH, ["m0:10"]), "vibes": (11, HIGH, ["m0:11", "f0:11"]),
    "marimba": (12, HIGH, ["m0:12"]), "xylophone": (13, HIGH, ["m0:13"]), "tubular": (14, HIGH, ["m0:14", "m8:14"]), "dulcimer": (15, MIDDLE, ["m0:15"]),
    "jazzorgan": (16, MIDDLE, ["m0:16", "f0:16"]), "rotaryorgan": (16, MIDDLE, ["m0:16+rotary", "f0:16+rotary"]), "softorgan": (16, MIDDLE, ["m8:16", "f0:16+dark"]),
    "percorgan": (17, MIDDLE, ["m0:17", "f0:17"]), "comboorgan": (17, MIDDLE, ["m8:17", "organ60"]), "rockorgan": (18, MIDDLE, ["m0:18", "f0:18", "m0:16+drive3"]),
    "pipeorgan": (19, MIDDLE, ["m0:19", "f0:19", "m8:19"]), "theatreorgan": (16, MIDDLE, ["m8:80+tremulant"]), "reedorgan": (20, MIDDLE, ["m0:20", "f0:20"]),
    "accordion": (21, MIDDLE, ["m0:21", "f0:21"]), "musette": (21, MIDDLE, ["m8:21", "f8:21"]), "harmonica": (22, HIGH, ["m0:22", "f0:22"]),
    "bandoneon": (23, MIDDLE, ["m0:23", "f0:23"]),
    "nylon": (24, MIDDLE, ["m0:24", "f0:24"]), "ukulele": (24, MIDDLE, ["m8:24"]), "steel": (25, MIDDLE, ["m0:25", "f0:25"]),
    "steel12": (25, MIDDLE, ["m8:25", "f8:25"]), "mandolin": (25, HIGH, ["m16:25"]), "steelmute": (25, MIDDLE, ["m0:25+short"]), "nylonmute": (24, MIDDLE, ["m0:24+short"]),
    "jazzguitar": (26, MIDDLE, ["m0:26", "f0:26"]), "pedalsteel": (26, MIDDLE, ["m8:26", "f8:26"]), "clean": (27, MIDDLE, ["m0:27", "f0:27"]),
    "cleanwarm": (27, MIDDLE, ["m0:27+dark"]), "cleanchorus": (27, MIDDLE, ["m0:27+chorus", "f0:27+chorus"]), "cleantremolo": (27, MIDDLE, ["m0:27+tremolo"]),
    "cleanphaser": (27, MIDDLE, ["m0:27+phaser"]), "cleandelay": (27, MIDDLE, ["m0:27+delay"]), "cleanwah": (27, MIDDLE, ["m0:27+wah", "f8:28+wah"]),
    "mutedguitar": (28, MIDDLE, ["m0:28", "f0:28"]), "funkguitar": (28, MIDDLE, ["m8:28", "f8:28"]),
    "crunch": (29, MIDDLE, ["m0:27+drive3", "f0:27+drive4"]), "overdrive": (29, MIDDLE, ["m0:29", "f0:29"]), "blueslead": (29, MIDDLE, ["m0:26+drive4"]),
    "distortion": (30, MIDDLE, ["m0:30", "f0:30"]), "heavy": (30, MIDDLE, ["m0:27+drive8", "f0:29+drive8"]), "distortionwah": (30, MIDDLE, ["m0:29+wah"]),
    "uprightbass": (32, LOW, ["m0:32", "f0:32"]), "fingerbass": (33, LOW, ["m0:33", "f0:33"]), "mutedbass": (33, LOW, ["m0:33+short"]),
    "pickbass": (34, LOW, ["m0:34", "f0:34"]), "fretless": (35, LOW, ["m0:35", "f0:35"]), "slapbass": (36, LOW, ["m0:36", "f0:36", "m0:37", "f0:37"]),
    "synthbass1": (38, LOW, ["m0:38", "f0:38"]), "synthbass2": (39, LOW, ["m0:39", "f0:39"]), "resobass": (38, LOW, ["m8:38", "resobass"]),
    "sawbass": (39, LOW, ["sawbass", "m8:39"]), "squarebass": (38, LOW, ["squarebass"]), "subbass": (38, LOW, ["subbass"]), "fmbass": (39, LOW, ["fmbass"]),
    "violin": (40, HIGH, ["m0:40", "f0:40"]), "fiddle": (110, HIGH, ["m0:110"]), "viola": (41, MIDDLE, ["m0:41"]), "cello": (42, MIDDLE, ["m0:42", "f0:42"]),
    "contrabass": (43, LOW, ["m0:43"]), "tremolostrings": (44, MIDDLE, ["m0:44", "f0:44"]), "pizzicato": (45, MIDDLE, ["m0:45", "f0:45"]), "harp": (46, MIDDLE, ["m0:46"]),
    "timpani": (47, LOW, ["m0:47"]), "strings": (48, MIDDLE, ["m0:48", "f0:48"]), "slowstrings": (49, MIDDLE, ["m0:49", "f0:49"]),
    "warmstrings": (49, MIDDLE, ["m0:49+dark"]), "violins": (48, HIGH, ["m20:48"]), "cellos": (48, MIDDLE, ["m40:48"]), "spiccato": (48, MIDDLE, ["m0:48+short"]),
    "synthstrings1": (50, MIDDLE, ["m0:50", "f0:50"]), "synthstrings2": (51, MIDDLE, ["m0:51", "f0:51"]), "synthstrings3": (50, MIDDLE, ["m8:50"]),
    "choiraah": (52, MIDDLE, ["m0:52", "f0:52"]), "choirooh": (53, MIDDLE, ["m0:53", "f0:53"]), "synthvoice": (54, MIDDLE, ["m0:54", "f0:54"]),
    "orchestrahit": (55, MIDDLE, ["m0:55"]), "trumpet": (56, HIGH, ["m0:56", "f0:56"]), "trombone": (57, MIDDLE, ["m0:57", "f0:57"]), "tuba": (58, LOW, ["m0:58"]),
    "mutedtrumpet": (59, HIGH, ["m0:59"]), "horn": (60, MIDDLE, ["m0:60", "f0:60"]), "brass": (61, MIDDLE, ["m0:61", "f0:61"]), "brassoctave": (61, MIDDLE, ["m8:61", "f8:61"]),
    "orchestrabrass": (61, MIDDLE, ["m0:60&m0:57"]), "synthbrass1": (62, MIDDLE, ["m0:62", "f0:62"]), "synthbrass2": (63, MIDDLE, ["m0:63", "f0:63"]),
    "synthbrass3": (62, MIDDLE, ["m8:62", "f8:62"]), "synthbrass4": (63, MIDDLE, ["m8:63"]),
    "sopranosax": (64, HIGH, ["m0:64"]), "altosax": (65, MIDDLE, ["m0:65", "f0:65"]), "tenorsax": (66, MIDDLE, ["m0:66", "f0:66"]), "baritonesax": (67, LOW, ["m0:67"]),
    "saxsection": (66, MIDDLE, ["m0:66&f0:65"]), "oboe": (68, HIGH, ["m0:68"]), "englishhorn": (69, MIDDLE, ["m0:69"]), "bassoon": (70, MIDDLE, ["m0:70"]),
    "clarinet": (71, HIGH, ["m0:71"]), "piccolo": (72, HIGH, ["m0:72"]), "flute": (73, HIGH, ["m0:73"]), "recorder": (74, HIGH, ["m0:74"]),
    "panflute": (75, HIGH, ["m0:75"]), "bottle": (76, HIGH, ["m0:76"]), "shakuhachi": (77, HIGH, ["m0:77"]), "whistle": (78, HIGH, ["m0:78"]), "ocarina": (79, HIGH, ["m0:79"]),
    "squarelead": (80, MIDDLE, ["m0:80", "f0:80"]), "sinelead": (80, MIDDLE, ["m8:80"]), "sawlead": (81, MIDDLE, ["m0:81", "f0:81", "m20:81"]),
    "supersaw": (81, MIDDLE, ["supersaw"]), "synthpluck": (81, MIDDLE, ["pluck"]), "calliope": (82, MIDDLE, ["m0:82"]), "chifflead": (83, MIDDLE, ["m0:83"]),
    "charang": (84, MIDDLE, ["m0:84"]), "voxlead": (85, MIDDLE, ["m0:85"]), "fifths": (86, MIDDLE, ["m0:86"]), "basslead": (87, MIDDLE, ["m0:87"]),
    "fantasia": (88, MIDDLE, ["m0:88", "f0:88"]), "warmpad": (89, MIDDLE, ["m0:89", "f0:89"]), "polysynth": (90, MIDDLE, ["m0:90", "f0:90"]),
    "voicepad": (91, MIDDLE, ["m0:91", "f0:91"]), "bowedpad": (92, MIDDLE, ["m0:92"]), "metalpad": (93, MIDDLE, ["m0:93", "f0:93"]), "halopad": (94, MIDDLE, ["m0:94"]),
    "sweeppad": (95, MIDDLE, ["m0:95", "f0:95"]), "rain": (96, MIDDLE, ["m0:96"]), "soundtrack": (97, MIDDLE, ["m0:97"]), "crystal": (98, MIDDLE, ["m0:98", "f0:98"]),
    "atmosphere": (99, MIDDLE, ["m0:99", "f0:99"]), "brightness": (100, MIDDLE, ["m0:100", "f0:100"]), "goblin": (101, MIDDLE, ["m0:101"]), "echoes": (102, MIDDLE, ["m0:102"]),
    "startheme": (103, MIDDLE, ["m0:103"]), "sitar": (104, MIDDLE, ["m0:104"]), "banjo": (105, MIDDLE, ["m0:105"]), "shamisen": (106, MIDDLE, ["m0:106"]),
    "koto": (107, MIDDLE, ["m0:107"]), "kalimba": (108, HIGH, ["m0:108"]), "bagpipe": (109, HIGH, ["m0:109"]), "shanai": (111, HIGH, ["m0:111"]),
    "tinklebell": (112, HIGH, ["m0:112"]), "agogo": (113, HIGH, ["m0:113"]), "steeldrums": (114, HIGH, ["m0:114"]), "woodblock": (115, HIGH, ["m0:115"]),
    "taiko": (116, LOW, ["m0:116"]), "tom": (117, LOW, ["m0:117"]), "synthdrum": (118, LOW, ["m0:118"]), "reversecymbal": (119, MIDDLE, ["m0:119"]),
}
# kind of drum kit: (its number in the MIDI file, the sound set : kit)
KITS = {"kit": (0, "m0"), "roomkit": (8, "m8"), "rockkit": (16, "m16"), "electrokit": (24, "m24"), "808kit": (25, "m25"), "jazzkit": (32, "m32"),
        "brushkit": (40, "m40"), "dancekit": (24, "909")}


def filtered(x, kind, hz, order=2):
    from scipy.signal import butter, sosfilt

    return sosfilt(butter(order, hz, kind, fs=SR, output="sos"), x)


def moved(x, delay):
    """x, each sample `delay` (an array, in seconds) later."""
    at = np.arange(len(x)) - delay * SR
    return np.interp(at, np.arange(len(x)), x, left=0.0)


def effect(x: np.ndarray, name: str) -> np.ndarray:
    from scipy.signal import fftconvolve, resample_poly

    t = np.arange(len(x)) / SR
    level = np.abs(x).max(initial=1e-9)
    lfo = lambda hz, shift=0.0: np.sin(2 * np.pi * (hz * t + shift))  # noqa: E731
    if name.startswith("drive"):                                 # an amplifier: 1 a little warm, 3 crunch, 8 heavy
        gain = 10 ** ((float(name[5:]) * 5.2 - 4) / 20)
        y = resample_poly(np.tanh(resample_poly(x / level + 0.8 * filtered(x / level, "high", 400, 1), 2, 1) * gain + 0.12) - np.tanh(0.12), 1, 2)[: len(x)]
        y = filtered(y, "low", 7500 if gain < 1.2 else 4800)
        return filtered(y, "high", 80, 1)
    if name in ("dark", "bright", "thin", "boxy"):
        kind, hz = {"dark": ("low", 1300), "bright": ("high", 1800), "thin": ("high", 500), "boxy": ("bandpass", (180, 2600))}[name]
        side = filtered(x, kind, hz, 1)
        return {"dark": 0.25 * x + side, "bright": 0.5 * x + 1.5 * side, "thin": 0.35 * x + side, "boxy": 0.4 * x + side}[name]
    if name == "chorus":
        return 0.6 * x + 0.5 * moved(x, 0.012 + 0.0022 * lfo(0.9)) + 0.5 * moved(x, 0.017 + 0.0022 * lfo(1.1, 0.4))
    if name == "tremolo":
        return x * (0.62 + 0.38 * lfo(5.6))
    if name == "rotary":
        return moved(x * (0.75 + 0.25 * lfo(6.4)), 0.002 + 0.00035 * lfo(6.4, 0.25)) + 0.3 * moved(x, 0.006 + 0.0002 * lfo(5.6))
    if name == "tremulant":
        return moved(x * (0.8 + 0.2 * lfo(6.6)), 0.002 + 0.0006 * lfo(6.6, 0.25))
    if name == "phaser":                                         # moving notches
        n, hop = 1024, 256
        y = np.zeros(len(x) + n)
        hz, w = np.fft.rfftfreq(n, 1 / SR), np.hanning(n + 1)[:n]
        for a in range(0, len(x) - n, hop):
            centre = 700 * 2 ** (1.4 * np.sin(2 * np.pi * 0.7 * a / SR))
            mix = 0.5 * (1 + ((1j * hz / centre - 1) / (1j * hz / centre + 1)) ** 4)
            y[a: a + n] += np.fft.irfft(np.fft.rfft(x[a: a + n] * w) * mix, n) * w * hop / n * 8 / 3
        return y[: len(x)]
    if name == "wah":                                            # a band that opens with the loudness
        from scipy.signal import lfilter

        env = lfilter([0.0015], [1, -0.9985], np.abs(x) / level)
        env = env / max(env.max(), 1e-9)
        low = band = 0.0
        out = np.empty(len(x))
        for i, (v, e) in enumerate(zip(x, env)):
            f = 2 * np.sin(np.pi * (350 + 1700 * e) / SR)
            low += f * band
            band += f * (v - low - 0.22 * band)
            out[i] = band
        return out + 0.15 * x
    if name == "delay":
        out = x.copy()
        for k in (1, 2):
            d = int(0.31 * SR * k)
            out[d:] += 0.4 ** k * x[: len(x) - d]
        return out
    if name == "hall":
        rng = np.random.default_rng(1)
        room = filtered(rng.normal(size=int(1.6 * SR)) * 10 ** (-3 * np.arange(int(1.6 * SR)) / SR / 1.6), "low", 5000, 1)
        wet = fftconvolve(x, room)[: len(x)]
        return x + 0.5 * wet / (np.abs(wet).max() + 1e-9) * level
    if name == "short":                                          # damped with the hand
        return x * np.exp(-t / 0.09)
    raise ValueError(name)


def made(name: str, pitch: int) -> np.ndarray:
    """The sounds that no sound set has: simple synthesizers."""
    n = int((HOLD + GAP) * SR)
    t, f = np.arange(n) / SR, 440 * 2 ** ((pitch - 69) / 12)
    saw = lambda hz, shift=0.0: sum(np.sin(2 * np.pi * k * (hz * t + shift)) / k for k in range(1, max(2, int(9000 / hz)))) * 0.55  # noqa: E731
    square = lambda hz: sum(np.sin(2 * np.pi * k * hz * t) / k for k in range(1, max(2, int(9000 / hz)), 2)) * 0.9  # noqa: E731
    gate = np.where(t < HOLD, 1.0, np.exp(-(t - HOLD) / 0.03)) * np.minimum(1, t / 0.003)
    if name == "sawbass":
        x = filtered(saw(f), "low", 900)
    elif name == "squarebass":
        x = filtered(square(f), "low", 1100)
    elif name == "subbass":
        x = np.sin(2 * np.pi * f * t) + 0.08 * np.sin(4 * np.pi * f * t)
    elif name == "fmbass":
        x = np.sin(2 * np.pi * f * t + 2.6 * np.exp(-t / 0.12) * np.sin(2 * np.pi * f * t)) * np.exp(-t / 1.1)
    elif name == "resobass":
        cut = 200 + 2600 * np.exp(-t / 0.12)
        phase, x = np.cumsum(cut) / SR, saw(f)
        x = 0.6 * filtered(x, "low", 500) + 0.5 * np.sin(2 * np.pi * phase) * np.abs(filtered(x, "low", 300)) * np.exp(-t / 0.2)
    elif name == "supersaw":
        x = sum(saw(f * 2 ** (c / 1200), s) for c, s in ((-17, 0.1), (-11, 0.63), (-5, 0.35), (0, 0.8), (6, 0.22), (11, 0.5), (17, 0.9))) / 4
    elif name == "pluck":
        x = filtered(saw(f) + saw(f * 1.004, 0.3), "low", 3200) * np.exp(-t / 0.16)
    elif name == "organ60":                                      # a transistor organ: bright, with vibrato
        g = f * (1 + 0.006 * np.sin(2 * np.pi * 6.5 * t))
        x = sum(a * np.sign(np.sin(2 * np.pi * np.cumsum(g * k) / SR)) for k, a in ((1, 0.5), (2, 0.4), (4, 0.25)))
        x = filtered(filtered(x, "low", 5200), "high", 150, 1)
    return x * gate


def drum909(pitch: int) -> np.ndarray:
    """A dance kit: the circuits of a drum machine of 1983, in short."""
    t = np.arange(int(KIT_S * SR)) / SR
    rng = np.random.default_rng(pitch)
    noise = rng.normal(size=len(t))
    if pitch == 36:
        return np.sin(2 * np.pi * (52 * t + 230 * 0.028 * (1 - np.exp(-t / 0.028)))) * np.exp(-t / 0.16) + 0.25 * noise * np.exp(-t / 0.002)
    if pitch in (38, 37):
        tone = np.sin(2 * np.pi * (185 * t + 1.2 * (1 - np.exp(-t / 0.02)))) + 0.6 * np.sin(2 * np.pi * 330 * t)
        return tone * np.exp(-t / 0.05) * 0.8 + filtered(noise, "high", 1200) * np.exp(-t / (0.09 if pitch == 38 else 0.015)) * 0.6
    if pitch == 39:
        return filtered(noise, "bandpass", (800, 2600)) * (sum(np.where(t >= d, np.exp(-(t - d) / 0.006), 0) for d in (0, 0.011, 0.022)) + np.where(t > 0.03, np.exp(-(t - 0.03) / 0.09), 0))
    if pitch in (42, 46, 49, 51):
        ring = sum(np.sign(np.sin(2 * np.pi * h * t)) for h in (3203, 4417, 5341, 6127, 7411, 8233)) / 6
        return filtered(0.5 * ring + noise * 0.6, "high", 7000 if pitch != 51 else 5000) * np.exp(-t / {42: 0.028, 46: 0.2, 49: 0.4, 51: 0.3}[pitch])
    f = {41: 78, 45: 105, 48: 140}[pitch]
    return np.sin(2 * np.pi * (f * t + f * 0.02 * (1 - np.exp(-t / 0.03)))) * np.exp(-t / 0.18)


def main(folder: Path):
    import soundfile as sf
    import tinysoundfont

    from songtomidi.sounds import resample

    synth = {}
    for key, name in (("f", "fluid.sf2"), ("m", "muse.sf3")):
        s = tinysoundfont.Synth(samplerate=SR, gain=-6)
        synth[key] = (s, s.sfload(str(folder / name)))

    def play(which: str, bank: int, program: int, pitch: int, hold: float, rest: float, drums=False) -> np.ndarray:
        s, i = synth[which]
        channel = 9 if drums else 0
        assert s.sfpreset_name(i, bank, program), (which, bank, program)
        s.program_select(channel, i, bank, program)
        out = []
        for on, seconds in ((True, hold), (False, rest)):
            s.noteon(channel, pitch, 96) if on else s.noteoff(channel, pitch)
            out.append(np.frombuffer(bytes(s.generate(int(seconds * SR))), np.float32).reshape(-1, 2).mean(1).astype(np.float64))
        s.sounds_off(channel)
        s.generate(2048)
        return np.concatenate(out)

    def note(recipe: str, pitch: int) -> np.ndarray:
        first, *effects = recipe.split("+")
        if ":" not in first:
            x = made(first, pitch)
        else:
            x = 0.0
            for layer in first.split("&"):
                bank, program = (int(v) for v in layer[1:].split(":"))
                x = x + play(layer[0], bank, program, pitch, HOLD, GAP)
        for name in effects:
            x = effect(x, name)
        return x

    def exact(x: np.ndarray, seconds: float) -> np.ndarray:
        """At RATE, and exactly this long."""
        n, x = int(seconds * RATE), resample(x, SR, RATE)
        return np.pad(x, (0, max(0, n - len(x))))[:n]

    index: dict[str, dict] = {}
    sound, at = [], 0
    for kind, (program, pitches, recipes) in KINDS.items():
        rows = []
        for recipe in recipes:
            notes = [exact(note(recipe, p), HOLD + GAP) for p in pitches]
            loud = np.median([np.sqrt(np.mean(np.square(x[: int(0.4 * RATE)]))) for x in notes])
            x = np.concatenate([v * min(0.12 / max(loud, 1e-6), 0.9 / max(np.abs(v).max(), 1e-6)) for v in notes])
            assert loud > 1e-5, recipe
            rows.append(round(at / RATE, 5))
            sound.append(x)
            at += len(x)
        index[kind] = {"program": program, "pitches": list(pitches), "at": rows}
    for kind, (program, source) in {**KITS, "percussion": (0, "m0")}.items():
        hits = []
        for p in PERCUSSION if kind == "percussion" else HITS:
            x = drum909(p) if source == "909" else play(source[0], 128, int(source[1:]), p, 0.1, KIT_S - 0.1, True)
            hits.append(exact(x, KIT_S))
        x = np.concatenate(hits)
        x = x / np.abs(x).max() * 0.9
        index[kind] = {"program": program, **({} if kind == "percussion" else {"kit": True}), "at": [round(at / RATE, 5)]}
        sound.append(x)
        at += len(x)
    target = ROOT / "src" / "songtomidi" / "library"
    target.mkdir(exist_ok=True)
    x = np.concatenate(sound).astype(np.float32)
    with sf.SoundFile(str(target / "sounds.ogg"), "w", RATE, 1, "VORBIS", format="OGG", compression_level=0.85) as f:
        for a in range(0, len(x), 1 << 16):
            f.write(x[a: a + (1 << 16)])
    (target / "sounds.json").write_text(json.dumps(index, separators=(",", ":")), encoding="utf-8")
    print(f"{len(index)} kinds, {sum(len(v['at']) for v in index.values())} sounds, {at / RATE / 60:.0f} min, {(target / 'sounds.ogg').stat().st_size / 1e6:.1f} MB")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    main(Path(sys.argv[1]))
