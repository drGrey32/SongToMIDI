"""Make src/songtomidi/sounds.npz and near.npz: what instruments sound like (sounds.py). Only needed to change or improve the choice.

    python tools/sound_match.py <folder> [sounds.npz] [separation-models]     measures the sounds, tests the choice, writes the table

It plays parts of real songs with sounds that are known, changes them as a recording does (equalizer, compressor, room, leaks from
other instruments), lets the network ced/ hear them, and finds the numbers that tell the sounds apart. A part of the examples
are bands of five known sounds that went through the separation model: this changes a sound, most of all the drums. Each test uses
only sounds that the training did not have ("correct" below).

The folder holds free recordings: `sf2/*.sf2` (General MIDI sound sets: TimGM6mb, FluidR3 GM, MuseScore General), and from Zenodo
`babyslakh/` (4603870), `egfxset/<effect>/` (7044411: Clean, BluesDriver, TubeScreamer, RAT), `guitarset/` (3371780, microphone),
`kits/<name>/` with a real, 808 or electronic kit in each folder (StemGMD single hits 7882857; Drum and Percussion Kits 3994999).
A folder in `kits/` starts with its kind: "acoustic-", "808-" or "electronic-". It also needs: tinysoundfont, scikit-learn, scipy, pyyaml.
"""
from __future__ import annotations

import concurrent.futures as cf
import functools
import re
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
FOLDER = Path(sys.argv[1]) if len(sys.argv) > 1 else Path()
SR, SECONDS = 44100, 14.5
ROUNDS = 2                     # each example is made this many times, each time with other notes and another room
BANDS, BAND_S = 150, 10        # bands that go through the separation model, and their length in seconds
SEPARATED = {"kit": 10.0}       # how much more an example from the separation model counts (else 3): the app hears nothing else
SMOOTH = 0.003                 # smaller: the table follows single examples less

# model: the parts of BabySlakh that play it, {known sound: General MIDI sound}
FAMILIES = {
    "guitar": (["Guitar"], {"nylon": 24, "steel": 25, "jazz": 26, "clean": 27, "crunch": 29, "dist": 30}),
    "bass": (["Bass"], {"finger": 33, "pick": 34, "fretless": 35, "slap": 36, "slap ": 37}),
    "strings": (["Strings (continued)"], {"ens": 48, "ens ": 49, "ens  ": 44, "pizz": 45}),
    "lead": (["Synth Lead", "Pipe", "Reed", "Brass"], {"square": 80, "saw": 81}),
    "organ": (["Organ", "Piano"], {"jazzorg": 16, "percorg": 17, "rockorg": 18}),
    "piano": (["Piano"], {"grand": 0, "bright": 1, "egrand": 2, "honky": 3}),
    "pad": (["Synth Pad", "Strings (continued)"], {"newage": 88, "warm": 89, "poly": 90, "choirpad": 91, "metal": 93, "sweep": 95,
                                                  "crystal": 98, "atmos": 99, "bright2": 100}),
}
# the guitars of BabySlakh are recordings of real guitars: they train too, and count more
GUITARS = {"elektrik_guitar": "crunch", "harmonic_guitar": "crunch", "solo_guitar": "crunch", "rock_guitar": "crunch",
           "rhythm_rock_guitar": "dist", "jazz_guitar": "clean", "jazz_guitar3": "clean", "jazz_guitar2": "jazz",
           "jazz_guitar4": "jazz", "nylon_guitar": "nylon", "nylon_guitar2": "nylon", "AGML2": "steel"}
REAL = 2.5
KITS = {"808": "808", "elec": "electronic", "dance": "electronic", "brush": "brush", "stand": "acoustic", "room": "acoustic",
        "power": "acoustic", "jazz": "acoustic"}
ROLES = (("open", r"open|ophat|ohh|hihato|hatopen|-ho\d|hho"), ("closed", r"hat|hh|cls"), ("ride", "ride"), ("crash", "crash|cym|china|splash"),
         ("clap", "clap"), ("rim", "rim|stick"), ("tom", "tom"), ("snare", r"snare|sn\d|sd|_sn|snr|-sn"), ("kick", "kick|bdrum|bass|bd|kik"))
HITS = {35: "kick", 36: "kick", 37: "rim", 38: "snare", 40: "snare", 39: "clap", 42: "closed", 44: "closed", 46: "open", 49: "crash",
        52: "crash", 55: "crash", 57: "crash", 51: "ride", 53: "ride", 59: "ride", 41: "tom", 43: "tom", 45: "tom", 47: "tom", 48: "tom", 50: "tom"}
INSTEAD = {"rim": "snare", "clap": "snare", "open": "closed", "closed": "open", "crash": "open", "ride": "closed", "tom": "snare"}
LOUD = {"kick": 1, "snare": 0.9, "closed": 0.3, "open": 0.35, "crash": 0.5, "ride": 0.35, "tom": 0.7, "rim": 0.5, "clap": 0.7}


# ---- sounds ------------------------------------------------------------------------------------------------------------

def read(path) -> np.ndarray:
    import soundfile as sf
    from scipy.signal import resample_poly

    x, rate = sf.read(str(path), dtype="float32", always_2d=True)
    g = np.gcd(SR, rate)
    return resample_poly(x.mean(1), SR // g, rate // g).astype(np.float32) if rate != SR else x.mean(1)


@functools.cache
def songs() -> list[tuple[str, str, Path, Path]]:
    """[(kind of instrument, sound, its notes, its recording)] of BabySlakh."""
    import yaml

    out = []
    for f in sorted((FOLDER / "babyslakh").glob("*/metadata.yaml")):
        for k, s in yaml.safe_load(f.read_text())["stems"].items():
            midi, wav = f.parent / "MIDI" / f"{k}.mid", f.parent / "stems" / f"{k}.wav"
            if midi.exists() and wav.exists():
                out.append((s["inst_class"], s["plugin_name"].split("/")[-1].split(".")[0], midi, wav))
    return out


@functools.cache
def material(kinds: tuple[str, ...]) -> list[np.ndarray]:
    """Parts of real songs, 14 s each: notes (start, end, pitch, velocity)."""
    import pretty_midi

    out = []
    for kind, _, midi, _ in songs():
        if kind in kinds:
            x = np.array([(n.start, n.end, n.pitch, n.velocity) for i in pretty_midi.PrettyMIDI(str(midi)).instruments for n in i.notes])
            for a in np.arange(x[:, 0].min(), max(x[:, 0].max() - 14, x[:, 0].min() + 1), 28) if len(x) >= 20 else ():
                here = x[(x[:, 0] >= a) & (x[:, 0] < a + 13)] - [a - 0.1, a - 0.1, 0, 0]
                if len(here) >= 16:
                    out.append(np.minimum(here, [14, 14, 127, 127]))
    return out


@functools.cache
def sound_set(path: Path):
    import tinysoundfont

    s = tinysoundfont.Synth(samplerate=SR, gain=-6)
    return s, s.sfload(str(path))


def play(path: Path, program: int, notes: np.ndarray, drums: bool = False) -> np.ndarray:
    """Notes with a sound of a sound set."""
    s, i = sound_set(path)
    ch = 9 if drums else 0
    s.program_select(ch, i, 128 if drums else 0, program)
    rows = sorted([(int(a * SR), 1, int(p), int(v)) for a, _, p, v in notes] + [(int(b * SR), 0, int(p), 0) for _, b, p, _ in notes])
    out, at, end = [], 0, int(SECONDS * SR)
    for t, on, p, v in rows + [(end, 0, 0, 0)]:
        if t > at:
            out.append(np.frombuffer(bytes(s.generate(t - at)), np.float32).reshape(-1, 2).mean(1))
            at = t
        s.noteon(ch, p, max(v, 1)) if on else s.noteoff(ch, p)
    s.sounds_off(ch)
    s.generate(4096)
    return np.concatenate(out)[:end].copy()


@functools.cache
def strings_of(effect: str) -> dict[int, list[np.ndarray]]:
    """The notes of a real electric guitar with an effect (EGFxSet): {pitch: recordings}."""
    out: dict[int, list] = {}
    for f in sorted((FOLDER / "egfxset" / effect).rglob("*.wav")):
        string, fret = re.findall(r"(\d+)-(\d+)\.wav$", f.name)[0]
        x = read(f)
        out.setdefault((64, 59, 55, 50, 45, 40)[int(string) - 1] + int(fret), []).append(x[np.argmax(np.abs(x) > 0.02 * np.abs(x).max()):])
    return out


def play_real(effect: str, notes: np.ndarray, rng) -> np.ndarray:
    known = strings_of(effect)
    pitches, out = np.array(sorted(known)), np.zeros(int((SECONDS + 4) * SR), np.float32)
    for a, b, p, v in notes:
        q = pitches[np.argmin(np.abs(pitches - p))]
        x = known[q][rng.integers(len(known[q]))]
        at = np.arange(int(min(b - a + 0.05, 3) * SR)) * 2 ** ((p - q) / 12)
        y = np.interp(at[at < len(x) - 1], np.arange(len(x)), x)
        n, i = min(len(y), int(0.04 * SR)), int(a * SR)
        y[len(y) - n:] *= np.linspace(1, 0, n)
        out[i: i + len(y)] += y * (v / 100) ** 1.5
    return out[: int(SECONDS * SR)]


def amplifier(x: np.ndarray, rng, drive: float) -> np.ndarray:
    """A simple guitar amplifier. drive: 0 clean to 1 full distortion."""
    from scipy.signal import butter, resample_poly, sosfilt

    f = lambda n, hz, kind="low": butter(n, hz, kind, fs=SR, output="sos")
    x = x / (np.sqrt(np.mean(x ** 2)) + 1e-9)
    y = resample_poly(x + rng.uniform(0.3, 2) * sosfilt(f(1, rng.uniform(80, 700), "high"), x), 2, 1)
    bias = rng.uniform(0, 0.35)
    y = np.tanh(0.35 * 10 ** ((drive * 42 - 6 + rng.uniform(-3, 3)) / 20) * y + bias) - np.tanh(bias)
    if rng.random() < 0.5 and drive > 0.5:
        y = np.tanh(rng.uniform(1.5, 4) * y)
    return sosfilt(f(2, rng.uniform(3200, 6500)), sosfilt(f(1, rng.uniform(70, 130), "high"), resample_poly(y, 1, 2)[: len(x)]))


def as_recorded(x: np.ndarray, rng, leaky: bool = True) -> np.ndarray:
    """What a mix and the separation do to an instrument: compressor, equalizer, room, leaks from other instruments."""
    from scipy.signal import butter, fftconvolve, sosfilt

    n = len(x)
    x = x / (np.sqrt(np.mean(x ** 2)) + 1e-9) * 0.1
    if rng.random() < 0.6:
        level = np.sqrt(sosfilt(butter(1, 12, fs=SR, output="sos"), x ** 2).clip(1e-8))
        x = x * (level / 0.1 + 0.05) ** (-rng.uniform(0, 0.5))
    hz = np.fft.rfftfreq(n, 1 / SR) + 1
    db = rng.uniform(-2.2, 2.2) * np.log2(np.clip(hz, 60, 12000) / 800)
    for _ in range(rng.integers(0, 4)):
        db = db + rng.uniform(-7, 7) * np.exp(-0.5 * (np.log2(hz / np.exp(rng.uniform(np.log(80), np.log(9000)))) / rng.uniform(0.2, 1)) ** 2)
    if rng.random() < 0.5:
        db = db - 24 * np.clip(np.log2(hz / rng.uniform(7000, 18000)), 0, 3)
    if rng.random() < 0.4:
        db = db - 12 * np.clip(np.log2(rng.uniform(40, 150) / hz), 0, 3)
    x = np.fft.irfft(np.fft.rfft(x) * 10 ** (db / 20), n)
    if rng.random() < 0.7:
        t = np.arange(int(SR * 1.2)) / SR
        room = sosfilt(butter(1, rng.uniform(2000, 9000), fs=SR, output="sos"), rng.normal(size=len(t)) * 10 ** (-3 * t / rng.uniform(0.2, 1.8)))
        room[: int(rng.uniform(0, 0.03) * SR)] = 0
        wet = fftconvolve(x, room)[:n]
        x = x + wet * np.sqrt(np.mean(x ** 2) / (np.mean(wet ** 2) + 1e-12)) * 10 ** (rng.uniform(-26, -7) / 20)
    if leaky and rng.random() < 0.6:
        others = leaks()
        y = others[rng.integers(len(others))]
        y = y[rng.integers(0, len(y) - n):][:n]
        x = x + y / (np.sqrt(np.mean(y ** 2)) + 1e-3) * 0.1 * 10 ** (rng.uniform(-38, -16) / 20)
    return x.astype(np.float32)


@functools.cache
def leaks() -> list[np.ndarray]:
    return [x for x in (read(wav)[: SR * 120] for *_, wav in songs()[::25]) if len(x) > SR * 40]


@functools.cache
def ear():
    import torch

    from songtomidi.sounds import Ear

    torch.set_num_threads(1)
    return Ear()


def heard(x: np.ndarray, rng) -> np.ndarray | None:
    x = as_recorded(x, rng) if np.abs(x).max(initial=0) > 1e-4 else x
    level = float(np.sqrt(np.mean(np.square(x))))
    return ear().describe(x / level * 0.1, SR) if level > 1e-5 else None


# ---- the examples ------------------------------------------------------------------------------------------------------

def role(path: Path) -> str:
    name = re.sub(r"^(choosy-house|real-life|pearlkit|linn|909|808|606|78)-", "-", path.name.lower())
    return next((r for r, pattern in ROLES if re.search(pattern, name)), "")


@functools.cache
def one_hit(path: Path) -> np.ndarray:
    try:
        x = read(path)
    except Exception:  # noqa: BLE001
        return np.zeros(0, np.float32)
    x = x[np.argmax(np.abs(x) > 0.02 * np.abs(x).max(initial=0)):][: 2 * SR] if len(x) else x
    return x / (np.abs(x).max(initial=0) + 1e-9)


def play_kit(folder: Path, notes: np.ndarray, rng) -> np.ndarray:
    files: dict[str, list[Path]] = {}
    for f in sorted(folder.rglob("*.*")):
        files.setdefault(role(f), []).append(f)
    out, chosen, volume = np.zeros(int((SECONDS + 2) * SR), np.float32), {}, {r: 10 ** (rng.uniform(-3, 3) / 20) for r in LOUD}
    for a, _, p, v in notes:
        r = HITS.get(int(p), "")
        r = r if r in files else INSTEAD.get(r, "")
        if not r or r not in files:
            continue
        x = one_hit(chosen.setdefault((r, p), files[r][rng.integers(len(files[r]))]))
        i = int(a * SR)
        x = x[: len(out) - i]
        out[i: i + len(x)] += x * (v / 110) ** 1.5 * LOUD[r] * volume[r]
    return out[: int(SECONDS * SR)]


@functools.cache
def jobs() -> list[tuple]:
    """[(model, known sound, source, how to make it)]"""
    out = []
    sets = sorted((FOLDER / "sf2").glob("*.sf*"))
    for model, (_, known) in FAMILIES.items():
        n = {"guitar": 30, "pad": 8, "bass": 20}.get(model, 20)
        out += [(model, name.strip(), s.stem, ("set", s, program)) for name, program in known.items() for s in sets for _ in range(n)]
    for s in sets:
        out += [("guitar", name, s.stem, ("amplifier", s, drive)) for name, drive in (("crunch", (0.3, 0.55)), ("dist", (0.75, 1)))
                for _ in range(30)]
        for program in range(128):
            name = (sound_set(s)[0].sfpreset_name(sound_set(s)[1], 128, program) or "").lower()
            kind = next((v for k, v in KITS.items() if k in name), "")
            if kind and not re.search(r" [2-9]$", name):
                out += [("kit", kind, s.stem, ("set", s, program))] * {"brush": 24, "808": 36}.get(kind, 8)
    for name, effect, drive in (("clean", "Clean", None), ("crunch", "BluesDriver", None), ("crunch", "TubeScreamer", None), ("dist", "RAT", None),
                                ("crunch", "Clean", (0.3, 0.55)), ("dist", "Clean", (0.75, 1))):
        out += [("guitar", name, "egfxset", ("real", effect, drive))] * (60 if effect in ("Clean", "RAT") and not drive else 30)
    out += [("guitar", "steel", "guitarset", ("recording", f, None)) for f in sorted((FOLDER / "guitarset").glob("*.wav"))]
    out += [("guitar", GUITARS[s], "slakh " + s, ("piece", wav, None)) for k, s, _, wav in songs() if k == "Guitar" and s in GUITARS
            for _ in range(6)]
    for d in sorted(p for p in (FOLDER / "kits").iterdir() if p.is_dir()):
        kind = d.name.split("-")[0]
        if {"kick", "snare"} <= {role(f) for f in d.rglob("*.*")}:
            out += [("kit", kind, d.name, ("kit", d, None))] * {"808": 36, "electronic": 60 if "909" in d.name else 8}.get(kind, 8)
    return out


PLAYED: list[np.ndarray] = []                                   # the notes of the last job


def make(job: tuple, rng) -> np.ndarray:
    """The sound of one job: 14 s, or nothing."""
    model, _, _, (how, what, more) = job
    if how in ("recording", "piece"):
        x = read(what)
        if how == "piece":
            m = SR // 10
            x = x[: len(x) // m * m].reshape(-1, m)
            level = np.sqrt(np.mean(x ** 2, 1))
            x = x[level > 0.05 * np.percentile(level, 95)].ravel()
        x = x[rng.integers(0, max(1, len(x) - 14 * SR)):][: 14 * SR]
        return x if len(x) > 5 * SR else np.zeros(1, np.float32)
    parts = material(("Drums",) if model == "kit" else tuple(FAMILIES[model][0]))
    notes = parts[rng.integers(len(parts))].copy()
    if model != "kit":
        notes[:, 2] = np.clip(notes[:, 2] + rng.integers(-3, 4), 24, 100)
    PLAYED.append(notes)
    if how == "kit":
        return play_kit(what, notes, rng)
    x = play_real(what, notes, rng) if how == "real" else play(what, 27 if how == "amplifier" else more, notes, model == "kit")
    return amplifier(x, rng, rng.uniform(*more)) if how in ("amplifier", "real") and more is not None else x


def example(job):
    k, job = job
    rng = np.random.default_rng(k)
    h = heard(make(job, rng), rng)
    return None if h is None else (*job[:3], h)


def band(k: int):
    """A band of five known sounds: (its sound in stereo, [(track of the separation model, job, its notes)])."""
    rng = np.random.default_rng(10 ** 6 + k)
    all_jobs, mix, who = jobs(), np.zeros((BAND_S * SR, 2)), []
    other = ("strings", "lead", "organ", "pad")[rng.integers(4)]
    for track, model, db in (("drums", "kit", 0), ("bass", "bass", -1), ("guitar", "guitar", -2), ("piano", "piano", -4), ("other", other, -4)):
        mine = [j for j in all_jobs if j[0] == model]
        kinds = sorted({(j[1], j[2]) for j in mine})
        name, source = kinds[rng.integers(len(kinds))]            # each sound of each source is as frequent as the others
        mine = [j for j in mine if j[1] == name and j[2] == source]
        job = mine[rng.integers(len(mine))]
        PLAYED.clear()
        x = make(job, rng)[: BAND_S * SR]
        if len(x) < BAND_S * SR or np.abs(x).max(initial=0) < 1e-4:
            continue
        side = np.pi / 4 * (1 + (rng.uniform(-0.8, 0.8) if track in ("guitar", "other") else 0))
        mix += as_recorded(x, rng, leaky=False)[:, None] * 10 ** ((db + rng.uniform(-4, 4)) / 20) * np.array([np.cos(side), np.sin(side)])
        who.append((track, job, PLAYED[0].copy() if PLAYED else None))
    return (mix / np.abs(mix).max(initial=1e-9) * 0.9).astype(np.float32), who


def separated(models_dir: str) -> tuple[list[tuple], list[tuple]]:
    """The examples from the separation model (Medium quality), 5 minutes of bands at a time, and pairs for sounds.rank: (source, what a
    sound is like after the separation, what it is like when library.render plays it)."""
    import soundfile as sf

    from songtomidi.separate import model, stem_key

    folder, size, members = FOLDER / "bands", 300 // BAND_S, []
    folder.mkdir(exist_ok=True)
    files = [folder / f"bands{n}.wav" for n in range((BANDS + size - 1) // size)]
    with cf.ProcessPoolExecutor(4) as pool:                      # before the model loads: its threads do not like a fork
        for k, (x, who) in enumerate(pool.map(band, range(BANDS))):
            members.append(who)
            if k % size == 0:
                whole = []
            whole.append(x)
            if (k % size == size - 1 or k == BANDS - 1) and not files[k // size].exists():
                sf.write(str(files[k // size]), np.concatenate(whole), SR)
    print(BANDS, "bands", flush=True)
    tracks_of = lambda f: {stem_key(str(t)): t for t in folder.glob(f"{f.stem}_(*)*.wav")}
    if any(len(tracks_of(f)) < 6 for f in files):
        import logging

        from audio_separator.separator import Separator

        sep = Separator(log_level=logging.ERROR, model_file_dir=models_dir, output_dir=str(folder), output_format="WAV", use_soundfile=True,
                        demucs_params={"segment_size": "Default", "shifts": 1, "overlap": 0.25, "segments_enabled": True})
        sep.load_model(model_filename=model("balanced").filename)
        for f in files:
            if len(tracks_of(f)) < 6:
                sep.separate(str(f))
                print("separated", f.name, flush=True)
    out = []
    todo = [(k, {t: str(p) for t, p in tracks_of(files[k // size]).items()}, k % size, members[k]) for k in range(BANDS)]
    with cf.ProcessPoolExecutor(4) as pool:
        for rows in pool.map(after_separation, todo):
            out += rows
    return [r[0] for r in out], [r[1] for r in out if r[1] is not None]


def after_separation(job) -> list[tuple]:
    import soundfile as sf

    from songtomidi import library, sounds

    _, tracks, place, who = job
    out = []
    for track, j, notes in who:
        with sf.SoundFile(tracks[track]) as f:
            f.seek(place * BAND_S * SR)
            x = f.read(BAND_S * SR, dtype="float32", always_2d=True).mean(1)
        level = float(np.sqrt(np.mean(np.square(x)))) if len(x) else 0.0
        if level <= 0.004:
            continue
        pair, (model, _, source, (how, what, program)) = None, j
        if how == "set" and model != "kit":
            pitches = library.index()[library.by_program().get(program) or "clean"]["pitches"]
            hold = np.array([[0.0, library.HOLD, 0, 96]])
            known = [sounds.resample(play(what, program, hold + [[0, 0, p, 0]])[: int((library.HOLD + library.GAP) * SR)], SR, library.RATE)
                     for p in pitches]
            again = library.render(np.stack(known), pitches, notes, BAND_S)
            if np.abs(again).max() > 1e-5:
                pair = (source, ear().profile(x, SR), ear().profile(again, library.RATE))
        out.append(((*j[:3], ear().describe(x / level * 0.1, SR), True), pair))
    return out


# ---- the comparison ----------------------------------------------------------------------------------------------------

def learn(x, y, weight):
    from sklearn.linear_model import LogisticRegression

    middle, spread = x.mean(0), x.std(0) + 1e-6
    m = LogisticRegression(alpha=1 / SMOOTH, max_iter=4000, class_weight="balanced").fit((x - middle) / spread, y, sample_weight=weight)
    w, b = m.coef_.copy(), m.intercept_.copy()
    if len(m.classes_) == 2:
        w, b = np.concatenate([-w / 2, w / 2]), np.concatenate([-b / 2, b / 2])
    return w / spread, b - w / spread @ middle, m.classes_


def keep(path: Path, rows: list[tuple]):
    np.savez(path, model=[r[0] for r in rows], name=[r[1] for r in rows], source=[r[2] for r in rows],
             heard=np.array([r[3] for r in rows]), separated=np.array([r[4] for r in rows]))


def main():
    target = Path(sys.argv[2]) if len(sys.argv) > 2 else ROOT / "src" / "songtomidi" / "sounds.npz"
    kept = FOLDER / "examples.npz"                               # delete this file to make the examples again
    if not kept.exists():
        todo = list(enumerate(jobs() * ROUNDS))
        print(len(todo), "examples", flush=True)
        with cf.ProcessPoolExecutor(4) as pool:
            rows = [(*r, False) for r in pool.map(example, todo, chunksize=8) if r]
        keep(kept, rows)
    after = FOLDER / "separated.npz"
    if not after.exists():
        from songtomidi.settings import cache_dir

        examples, pairs = separated(sys.argv[3] if len(sys.argv) > 3 else str(cache_dir() / "separation-models"))
        keep(after, examples)
        # what the separation does to a sound: a change in these directions says little (sounds.rank)
        change = np.array([a - b for _, a, b in pairs])
        middle, spread = change.mean(0), change.std(0) + 1e-6
        together = 0.6 * np.cov((change - middle).T) / np.outer(spread, spread) + 0.4 * np.eye(len(spread))
        np.savez_compressed(target.with_name("near.npz"), middle=middle.astype(np.float32),
                            matter=(np.linalg.inv(together) / np.outer(spread, spread)).astype(np.float32))
        print(len(pairs), "pairs")
    rows = []
    for path in (kept, after):
        with np.load(path) as f:
            rows += list(zip(f["model"].tolist(), f["name"].tolist(), f["source"].tolist(), f["heard"], f["separated"].tolist()))
    out = {}
    for model in [*FAMILIES, "kit"]:
        mine = [r for r in rows if r[0] == model]
        x, y, source = np.array([r[3] for r in mine]), np.array([r[1] for r in mine]), np.array([r[2] for r in mine])
        from_model = np.array([r[4] for r in mine])
        weight = np.where(np.char.startswith(source, "slakh"), REAL, 1.0) * np.where(from_model, SEPARATED.get(model, 3.0), 1.0)
        # the separation changes drums the most, and all in the same way: compare each side with its own middle. The table is for
        # separated drums
        middle = x[from_model].mean(0) if model == "kit" else np.zeros(x.shape[1])
        x = x - np.where(from_model[:, None], middle, x[~from_model].mean(0) if model == "kit" else 0)
        guess = np.empty(len(y), "U10")
        for s in np.unique(source):                              # each source is tested with what the others taught
            t = source == s
            w, b, names = learn(x[~t], y[~t], weight[~t])
            guess[t] = names[(x[t] @ w.T + b).argmax(1)]
        after = lambda right: f"{np.mean(right[~from_model]):.0%} correct, {np.mean(right[from_model]):.0%} after the separation"  # noqa: B023
        print(f"{model}: {len(y)} examples, {len(np.unique(source))} sources, {after(guess == y)},",
              {str(n): round(float(np.mean(guess[y == n] == n)), 2) for n in np.unique(y)}, flush=True)
        for text, group in (("acoustic or electric", ("nylon", "steel")), ("clean or driven", ("crunch", "dist")),
                            ("machine or drummer", ("808", "electronic"))):
            if set(group) <= set(y):
                use = ~np.isin(y, ("nylon", "steel")) if group[0] == "crunch" else np.ones(len(y), bool)
                right = np.isin(guess, group) == np.isin(y, group)
                print(f"    {text}: {np.mean(right[use & ~from_model]):.0%} correct, {np.mean(right[use & from_model]):.0%} after the separation")
        w, b, names = learn(x, y, weight)
        b = b - w @ middle
        if model in ("guitar", "kit"):                           # the others are better in sounds.rank
            out |= {f"{model}_w": w.astype(np.float32), f"{model}_b": b.astype(np.float32), f"{model}_n": names.astype("U10")}
    np.savez_compressed(target, **out)
    print("written:", target)


if __name__ == "__main__":
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    main()
