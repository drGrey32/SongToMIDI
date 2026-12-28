"""Writing down the notes with dettato, and reporting which of its four stages is running.

dettato runs four models in a chain and has no progress callback. Its four models are wrapped on the loaded instance
(not in dettato's code), so the screen can show "listening for notes", "double-checking", "sorting by instrument" and
"finding drum hits" as each one starts. If a future dettato renames one of them, that stage is simply not shown.
"""
from __future__ import annotations

import functools
import logging
import os
from collections.abc import Callable
from dataclasses import dataclass

import numpy as np

from . import card
from .audio import PIECE_S, piece_rms, read_mono
from .state import Stopped

log = logging.getLogger("songtomidi")

STAGES = ["Listening for notes", "Double-checking every note", "Sorting notes by instrument", "Finding drum hits"]
STAGE_ICONS = ["👂", "🔍", "🗂", "🥁"]


# The note writer's four models, each a config.json and a model.safetensors in its own Hugging Face repo
# (dettato.hub.REPOS). About 110 MB in all, downloaded once into the Hugging Face cache.
WEIGHT_FILES = ("config.json", "model.safetensors")
DOWNLOAD_MB = 110
_REPOS = {"transcriber": "kobimusic/dettato", "evidence": "kobimusic/dettato-evidence",
          "grouper": "kobimusic/dettato-grouper", "drums": "kobimusic/dettato-drums"}


# Pinned: one revision of each repo, and the SHA-256 of each file (the same values that Hugging Face shows). A file is
# used only when its hash agrees, so a changed or damaged model file never runs, even when the repo on Hugging Face
# changes. A new dettato version with new models needs new values here.
PINS = {
    "kobimusic/dettato": ("a0d1e354d282c4ed458b83b287065587979b053e", {
        "config.json": "d56621d0485d9372c96a5a49279217bed7848b3a6c0290af44caf9f63facb0ff",
        "model.safetensors": "696d22c5341c6e3df1bdb5670cb7945b65aa36f06811dfa5dfe73dc06cd53be5"}),
    "kobimusic/dettato-evidence": ("5633f28ee330a48bc31bdd3f9f98bb1a71206141", {
        "config.json": "5052292c6442556ffc86a849842b227f8a78a31580caa69b63057b2462c769cd",
        "model.safetensors": "25f06767a6ad72a9d409701b11ae500bd54622b3d7ddde8dd51152a148a3833a"}),
    "kobimusic/dettato-grouper": ("5a94cea2329f53228d7bcf1fd6a9f8d9778cc75b", {
        "config.json": "025e37426753b3b6b648d905d004bad94d4bce49f81511d7125fc37dd468e667",
        "model.safetensors": "4d46f18dc59201d4392b5ee31a3e0640ea89268cf1fa7b8b087dcd910193e07c"}),
    "kobimusic/dettato-drums": ("97801f2328e32e4c87b12586aa81121f62cacacb", {
        "config.json": "99e1e546a015c9527cde1e58d52e0a6f00ba41f375c685604abd54dd4a0b61e2",
        "model.safetensors": "fbdf6243f721dc2e445270671a9361104028d331b6b9d4641ce24102cdef9613"}),
}
_checked: dict[tuple[str, int, float], bool] = {}     # (path, size, time) -> hash agrees (hash each file once)


class UnknownModel(RuntimeError):
    """A model file that is not pinned, or whose hash does not agree."""


def _repos() -> dict[str, str]:
    try:
        from dettato.hub import REPOS

        repos = dict(REPOS)
    except Exception:  # noqa: BLE001
        repos = dict(_REPOS)
    unknown = [r for r in repos.values() if r not in PINS]
    if unknown:
        raise UnknownModel(f"the note writer asks for models that this version does not know: {', '.join(unknown)}")
    return repos


def file_ok(path: str, expected: str) -> bool:
    import hashlib

    st = os.stat(path)
    key = (path, st.st_size, st.st_mtime)
    if key not in _checked:
        h = hashlib.sha256()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        _checked[key] = h.hexdigest() == expected
    return _checked[key]


def cached_weights() -> dict[tuple[str, str], str] | None:
    """{(stage, file name): path} when every file of the note writer is on this computer with the pinned hash, else
    None."""
    from huggingface_hub import try_to_load_from_cache

    found = {}
    for stage, repo in _repos().items():
        revision, hashes = PINS[repo]
        for name in WEIGHT_FILES:
            path = try_to_load_from_cache(repo, name, revision=revision)
            if not isinstance(path, str) or not os.path.isfile(path) or not file_ok(path, hashes[name]):
                return None
            found[(stage, name)] = path
    return found


def weights_missing() -> bool:
    if os.environ.get("DETTATO_WEIGHTS"):
        return False
    try:
        return cached_weights() is None
    except Exception:  # noqa: BLE001
        return True


def download_mb() -> int:
    """How much the note writer must download before the first song. For the window: it looks only if the files are there."""
    if os.environ.get("DETTATO_WEIGHTS"):
        return 0
    try:
        from huggingface_hub import try_to_load_from_cache
    except ImportError:                       # a broken installation: the hardware check says so
        return 0
    here = all(isinstance(try_to_load_from_cache(repo, name, revision=PINS[repo][0]), str) for repo in _REPOS.values() for name in WEIGHT_FILES)
    return 0 if here else DOWNLOAD_MB


def prepare_weights(on_file: Callable[[int, int], None]):
    """Make sure that the note writer's files are on this computer, before the long steps start. A file that is
    missing is downloaded now. After this, loading the note writer uses the files on this computer and does not ask
    the internet again (no wait and no failure on a slow or blocked network)."""
    if os.environ.get("DETTATO_WEIGHTS"):
        return
    paths = cached_weights()
    if paths is None:
        from huggingface_hub import hf_hub_download

        items = [(stage, repo, name) for stage, repo in _repos().items() for name in WEIGHT_FILES]
        for i, (_stage, repo, name) in enumerate(items):
            if on_file:
                on_file(i, len(items))
            revision, hashes = PINS[repo]
            path = hf_hub_download(repo, name, revision=revision)
            if not file_ok(path, hashes[name]):               # damaged: get it again once
                path = hf_hub_download(repo, name, revision=revision, force_download=True)
                if not file_ok(path, hashes[name]):
                    raise UnknownModel(f"the file {name} of {repo} does not have the expected SHA-256")
        paths = cached_weights()
        if paths is None:
            raise UnknownModel("the files of the note writer could not be checked")
    if paths:
        _use_local(paths)


def _use_local(paths: dict[tuple[str, str], str]):
    try:
        import dettato.hub as hub
    except Exception:  # noqa: BLE001
        return
    original = getattr(hub.fetch, "songtomidi_original", hub.fetch)

    def fetch(stage, filename, revision=None):
        if os.environ.get("DETTATO_WEIGHTS"):          # the user's own copies (for experts; see dettato.hub)
            return original(stage, filename, revision)
        path = paths.get((stage, filename))
        if path and os.path.isfile(path):
            return path
        # Never a download of a file that is not pinned (dettato would take the newest one on Hugging Face)
        raise UnknownModel(f"the note writer asks for a file that is not checked: {stage}/{filename}")

    fetch.songtomidi_original = original
    hub.fetch = fetch


def out_of_memory(e: BaseException) -> bool:
    text = f"{type(e).__name__}: {e}".lower()
    return isinstance(e, MemoryError) or any(x in text for x in ("out of memory", "outofmemory", "not enough memory", "allocate memory"))


# ---- skipping the silent parts of a track ----------------------------------------------------------------------------
# The note writer takes the same time for silence as for music. A separated track is often silent for a long time (no
# singing in the intro and the solo, no piano in the verses), so only the parts with sound go to the note writer, with
# 1 s of silence between them. The note times are then moved back to their place in the song.

QUIET_DB = 45.0         # a piece this much below the track's loud parts (the 95th percentile of what sounds) counts as silence
PAD_S = 0.5             # sound kept before and after each part with sound (soft starts and long endings)
GAP_S = 3.0             # silence shorter than this stays in, so the note writer keeps its context
JOIN_S = 1.0            # silence put between two parts with sound
MIN_SAVING = 0.15       # skip nothing when this would save less than 15 % of the time


def sound_spans(x: np.ndarray, rate: int) -> list[tuple[int, int]] | None:
    """[(first sample, end sample)] of the parts of x with sound, or None when skipping the rest saves too little."""
    step = max(1, int(PIECE_S * rate))
    level = piece_rms(x, step)
    if len(level) < 4:
        return None
    least = 10 ** (-QUIET_DB / 20)
    heard = level[level > least * level.max()]                  # an instrument that plays some seconds in a long song: the silence says nothing
    if not len(heard):
        return None
    on = np.flatnonzero(level > least * float(np.percentile(heard, 95)))
    pad, gap = int(PAD_S / PIECE_S), int(GAP_S / PIECE_S)
    spans, a, b = [], on[0], on[0]
    for i in on[1:]:
        if i - b > gap:
            spans.append((a, b))
            a = i
        b = i
    spans.append((a, b))
    out = [(max(0, (a - pad) * step), min(len(x), (b + 1 + pad) * step)) for a, b in spans]
    kept = sum(e - s for s, e in out) + JOIN_S * rate * (len(out) - 1)
    return out if kept <= (1 - MIN_SAVING) * len(x) else None


def compact(x: np.ndarray, rate: int, spans: list[tuple[int, int]]) -> tuple[np.ndarray, list[tuple[float, float, float]]]:
    """x with only the spans, JOIN_S of silence between them, and [(start in x s, start in the result s, length s)]."""
    join = np.zeros(int(JOIN_S * rate), x.dtype)
    pieces, where, at = [], [], 0
    for i, (s, e) in enumerate(spans):
        if i:
            pieces.append(join)
            at += len(join)
        pieces.append(x[s:e])
        where.append((s / rate, at / rate, (e - s) / rate))
        at += e - s
    return np.concatenate(pieces), where


def restore(notes: np.ndarray, where: list[tuple[float, float, float]]) -> np.ndarray:
    """Move notes (onset s, offset s, ...) found in the compact audio back to their times in the full track. A note
    that starts in the added silence is dropped; a note that ends after its part is cut at the end of the part."""
    notes = np.asarray(notes, np.float64)
    if not len(notes):
        return notes
    out = notes.copy()
    keep = np.zeros(len(notes), bool)
    for src, dst, length in where:
        inside = (notes[:, 0] >= dst) & (notes[:, 0] < dst + length)
        shift = src - dst
        out[inside, 0] += shift
        out[inside, 1] = np.minimum(notes[inside, 1], dst + length) + shift
        keep |= inside
    return out[keep]


# The note writer listens to pieces of 8 s. A piece starts every 2 s, or every 4 s without a graphics card (_quicker).
DRAFT_FROM_S, DRAFT_TO_S = 2.0, 6.0     # the middle 4 s of a piece are the most exact
STEP = 0.5                              # a new piece after this part of a piece: half the work, the same notes (EXPERTS.md)
# The slow parts of each network of the drum model, and the time of each next to the others (measured with 60 and 240 s of sound)
DRUM_WORK = {"stem": 3, "on": 2, "cq": 1, "rnn": 1, "ln": 1}


# How sure the drum model must be of a hit in a separated Drums track (`drum_hits`). dettato takes 0.5 for all kinds, and misses a third of the snare
# hits and three of four toms. Measured with true notes (EXPERTS): snares, toms and cymbals are right at lower values, the others are not.
DRUM_LIMIT = 0.5
STROKES = {(38, 40): 0.35, (37,): 0.35, (39,): 0.35}                                       # snares, side stick, hand claps: one stroke is one of them
DOUBTFUL = {**STROKES, (41, 43, 45, 47, 48, 50): 0.4, (49, 52, 55, 57): 0.4, (51, 53, 59): 0.4}         # toms, crashes, rides
DRUM_LIMITS = {key: limit for keys, limit in {**DOUBTFUL, (35, 36): 0.55, (54, 69, 70, 82): 0.6}.items() for key in keys}
# Congas and bongos: the drum model hears them, but its values are low. A low value counts where some clear hits are near.
HANDS, HAND_LIMIT, HAND_SURE, HAND_LEAST = (60, 61, 62, 63, 64), 0.12, 0.35, 4
AROUND_S = 10.0         # near: less than this before or after
SURE_SHARE = 0.3        # doubtful hits of one of these kinds count when this part of all its hits is over DRUM_LIMIT: the song has this drum
DRUM_FPS = 50


def _hands(p: np.ndarray, lanes: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(frame, lane) of the hits of congas and bongos, one at a time. p: how sure the drum model is of each lane in each frame"""
    best = p[:, lanes].max(1, initial=0.0)
    before, after = np.pad(best, 1)[:-2], np.pad(best, 1)[2:]
    at = np.flatnonzero((best >= HAND_LIMIT) & (best > before) & (best >= after))
    clear, far = at[best[at] >= HAND_SURE], AROUND_S * DRUM_FPS
    at = at[np.searchsorted(clear, at + far, "right") - np.searchsorted(clear, at - far) >= HAND_LEAST]
    return at, lanes[p[np.ix_(at, lanes)].argmax(1)] if len(at) else at


def drum_hits(kit: np.ndarray, more: np.ndarray, loud: np.ndarray, keys: list[int], peaks) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(start in s, key, velocity 0 to 1) of the hits in a Drums track. kit: how sure the drum model is of each key in each frame; more: the same from
    its networks for the drums of an orchestra, which run anyway: the mean of both finds more. peaks: dettato.drums.infer.peaks"""
    n = min(len(kit), len(more))
    p, keys = (kit[:n] + more[:n]) / 2, np.asarray(keys)
    if n:                                          # one stroke is a snare, a side stick or hand claps: the others must be sure too
        strokes = np.stack([p[:, np.isin(keys, kind)].max(1, initial=0.0) for kind in STROKES])
        near = np.maximum(strokes, np.maximum(np.pad(strokes, ((0, 0), (0, 1)))[:, 1:], np.pad(strokes, ((0, 0), (1, 0)))[:, :-1]))
        for i, kind in enumerate(STROKES):
            other, lanes = np.delete(near, i, 0).max(0)[:, None], np.isin(keys, kind)
            p[:, lanes] = np.where((p[:, lanes] >= other) | (p[:, lanes] >= DRUM_LIMIT), p[:, lanes], 0.0)
    at, lane = peaks(p, np.array([DRUM_LIMITS.get(int(k), DRUM_LIMIT) for k in keys]))
    sure, stays = p[at, lane] >= DRUM_LIMIT, np.ones(len(at), bool)
    for kind in DOUBTFUL:                                           # a song without a sure snare has none: the doubtful ones are another drum
        mine = np.isin(keys[lane], kind)
        if mine.any() and sure[mine].mean() < SURE_SHARE:
            stays[mine & ~sure] = False
    stays &= ~np.isin(keys[lane], HANDS)
    hands = _hands(p, np.flatnonzero(np.isin(keys, HANDS)))
    at, lane = np.concatenate([at[stays], hands[0]]), np.concatenate([lane[stays], hands[1]])
    order = np.argsort(at, kind="stable")
    at, lane = at[order], lane[order]
    before, here, after = p[np.maximum(at - 1, 0), lane], p[at, lane], p[np.minimum(at + 1, n - 1), lane]
    top = 2 * (here - np.minimum(before, after))                          # between two frames of 20 ms: 3 ms from the true time, not 5.5
    move = np.clip((after - before) / np.where(top > 1e-6, top, np.inf), -0.5, 0.5)
    return np.maximum(at + move, 0) / DRUM_FPS, keys[lane], loud[at, lane]


def _quicker(transcriber):
    """On a processor, the network that hears the notes takes most of the time of a conversion. Two changes make it about two times
    quicker: fewer pieces that overlap, and the numbers in the order that a processor reads best (the results stay the same)."""
    run, model = getattr(transcriber, "run", None), getattr(transcriber, "model", None)
    if run is None or model is None:
        log.info("dettato has no transcriber.run; it takes its usual time")
        return
    try:
        import torch

        model.to(memory_format=torch.channels_last)
    except Exception:
        log.info("the note writer keeps its order of numbers", exc_info=True)

    @functools.wraps(run)
    def once(audio, hop_frac=0.25, taps=(), sub_hop_frac=None, sub_taps=(), **kwargs):
        if sub_hop_frac != STEP or hop_frac > STEP:
            return run(audio, hop_frac=hop_frac, taps=taps, sub_hop_frac=sub_hop_frac, sub_taps=sub_taps, **kwargs)
        # dettato asks for the mean of all pieces, and for the mean of every second one: here, both are the same pieces
        maps, heard = run(audio, hop_frac=STEP, taps=tuple(dict.fromkeys((*taps, *sub_taps))), **kwargs)
        return maps, {k: heard[k] for k in taps}, (maps, {k: heard[k] for k in sub_taps})
    transcriber.run = once


def in_song(at: float, where) -> float:
    """A time in the compact audio -> the time in the full track (see compact)."""
    if where is None:
        return at
    for src, dst, length in where:
        if at < dst + length:
            return src + max(0.0, at - dst)
    return where[-1][0] + where[-1][2] if where else at


# The note writer keeps about 10 MB for each second of a track: 5 GB for 8 minutes, and 35 GB for an hour. So a longer track
# goes to it in pieces, cut where it is quiet.
LONG_PIECE_S = 8 * 60
CUT_S = 10.0            # the cut is at the quietest place this close to the middle between two pieces


def long_pieces(x: np.ndarray, rate: int) -> list[tuple[int, int]]:
    """[(first sample, end sample)] of the pieces of x: one for a track of LONG_PIECE_S or less."""
    n = int(np.ceil(len(x) / (LONG_PIECE_S * rate)))
    cuts = [0]
    for i in range(1, n):
        near, step = int(CUT_S * rate), max(1, int(PIECE_S * rate))
        a = len(x) * i // n - near
        cuts.append(a + step * int(np.argmin(piece_rms(x[a: a + 2 * near], step))) + step // 2)
    return list(zip(cuts, [*cuts[1:], len(x)]))


@dataclass
class Piece:
    """What the note writer listens to now: piece i of n of the (compact) track, from start on, length seconds long."""
    i: int = 0
    n: int = 1
    start: float = 0.0
    length: float = 0.0
    where: list | None = None        # the places in the full track (compact); None: nothing is skipped

    def in_song(self, notes: np.ndarray) -> np.ndarray:
        """Notes (onset s, offset s, ...) of the piece, at their times in the full track."""
        notes = np.array(notes, np.float64)
        if len(notes):
            notes[:, :2] += self.start
        return notes if self.where is None else restore(notes, self.where)


def _join_pieces(tracks: dict, heard: dict[tuple, set[int]]):
    """A long song goes to the note writer in pieces, and one guitar can be "acoustic guitar" in the first piece and "electric guitar" in the next.
    Two instruments of one family that are never in the same piece are one instrument, with the name that has the most notes. heard: the pieces of
    each track. Changes both."""
    from .merge import FAMILIES

    family = lambda key: next((name for name, (programs, _) in FAMILIES.items() if key[1] in programs), key[1] // 8)
    for key in sorted(tracks, key=lambda k: len(tracks[k].notes)):
        others = [k for k in tracks if k != key and not key[2] and not k[2] and family(k) == family(key) and not heard[k] & heard[key]]
        if others:
            host = max(others, key=lambda k: len(tracks[k].notes))
            tracks[host].notes = np.concatenate([tracks[host].notes, tracks.pop(key).notes])
            heard[host] |= heard.pop(key)


class NoteWriter:
    on_draft = None        # optional (notes (N, 3), how far 0..1, where in the track s): the first draft, piece by piece

    def __init__(self, device: str, on_stage: Callable[[int], None]):
        from dettato import Dettato

        self.model, self.device = Dettato.from_pretrained(device), device
        self.on_stage = on_stage
        for idx, (part, method) in enumerate([("transcriber", "run"), ("repairer", "from_run"), ("grouper", "group"),
                                              ("drums", "transcribe")]):
            obj = getattr(self.model, part, None)
            fn = getattr(obj, method, None) if obj is not None else None
            if fn is None:
                log.info("dettato has no %s.%s; that stage will not be shown", part, method)
                continue
            setattr(obj, method, self._announce(idx, fn))
        self._piece = Piece()
        self._want = "all"
        self._only_what_counts()
        if not str(device).startswith("cuda"):
            _quicker(getattr(self.model, "transcriber", None))
        self._watch(getattr(self.model, "transcriber", None))
        self._watch_drums(getattr(self.model, "drums", None))
        self._more_drums(getattr(self.model, "drums", None))

    def _announce(self, idx: int, fn):
        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            # A long track goes through all stages piece by piece: "listening" goes on until the last piece
            if idx and self._piece.i < self._piece.n - 1:
                return fn(*args, **kwargs)
            try:
                if idx or not self._piece.i:
                    self.on_stage(idx)
            except Stopped:
                raise
            except Exception:  # noqa: BLE001
                pass
            return fn(*args, **kwargs)
        return wrapper

    def _only_what_counts(self):
        """dettato runs all its models on each track. transcribe(want=...) leaves out the ones whose result SongToMIDI
        does not use: the drum model on a track with no drums, the other three on the Drums track."""
        drums, pitched = getattr(self.model, "drums", None), getattr(self.model, "pitched", None)
        hits = getattr(drums, "transcribe", None)
        if hits is not None:
            drums.transcribe = lambda *a, **k: [] if self._want == "notes" else hits(*a, **k)
        if pitched is not None and hits is not None:
            none = {"transcribed": 0, "dropped": 0, "inserted": 0}
            self.model.pitched = lambda *a, **k: (None, None, none, [], {}) if self._want == "drums" else pitched(*a, **k)

    def _more_drums(self, drums):
        """The hits of a separated Drums track with `drum_hits`. A song that is not separated, and an orchestra, keep the way of dettato."""
        original = getattr(drums, "decode", None)
        try:
            from dettato.drums.infer import KEYS, peaks
        except ImportError:
            original = None
        if original is None:
            log.info("dettato has another drum model; its own limits decide about the hits")
            return

        def decode(p: dict):
            if self._want != "drums" or p["router"] >= drums.th_router:
                return original(p)
            return *drum_hits(p["kit"], p["drum"], p["kit_vel"], KEYS, peaks), "drum-kit"
        drums.decode = decode

    def _watch(self, transcriber):
        """Reads the notes of the pieces as the transcriber gives them. The pieces are 8 s long, so the middle 4 s of a piece every 4 s
        cover the whole track. The final notes come from all the pieces together; the draft is close to them and is for the
        window only."""
        original = getattr(transcriber, "windows", None)
        if original is None or not hasattr(transcriber, "notes") or not hasattr(transcriber, "_layout"):
            log.info("dettato has no transcriber.windows; the first draft of the notes will not be shown")
            return

        @functools.wraps(original)
        def windows(audio, hop_frac=0.25, *args, **kwargs):
            starts, pad = [], 0
            try:
                _w, _fw, _t, starts, pad, _g = transcriber._layout(len(audio), hop_frac)
            except Exception:
                log.info("no draft of the notes", exc_info=True)
            rate, each = 16000.0, max(1, round(STEP / hop_frac))
            piece = self._piece
            stretch = piece.length * rate / len(audio) if piece.length and len(audio) else 1.0     # its tuning
            count = 0
            for ss, probs, taps in original(audio, hop_frac, *args, **kwargs):
                yield ss, probs, taps
                count += len(ss)
                if not starts or self.on_draft is None:
                    continue
                try:
                    found = [self._draft(transcriber, probs, k, (s0 - pad) / rate, stretch, len(audio) / rate)
                             for k, s0 in enumerate(ss) if starts.index(s0) % each == 0]
                    notes = piece.in_song(np.concatenate(found) if found else np.zeros((0, 3)))
                    at = min(piece.length or 1e9, max(0.0, ((ss[-1] - pad) / rate + DRAFT_TO_S) * stretch))
                    self.on_draft(notes, (piece.i + min(1.0, count / len(starts))) / piece.n, in_song(piece.start + at, piece.where))
                except Stopped:
                    raise
                except Exception:  # the draft is for the window only
                    starts = []
                    log.info("no draft of the notes", exc_info=True)
        transcriber.windows = windows

    def _watch_drums(self, drums):
        """The drum model has no pieces: four networks read the whole track, one after the other. The first one finds the hits of a drum kit. The
        other three look for the drums of an orchestra, and their hits count only when it is one. So the place in the track is the part of this work
        that is done, and the draft is the hits of the first network."""
        try:
            import torch
            from dettato.drums.infer import FPS, KEYS, peaks

            nets, limit = [drums.kit, *drums.experts], drums.th_kit
            children = [(*getattr(net, "base", net).named_children(), *net.named_children()) for net in nets]
            parts = [{name: part for name, part in some if name in DRUM_WORK} for some in children]
        except Exception:
            log.info("dettato has another drum model; the place in the Drums track will not be shown", exc_info=True)
            return
        total = sum(DRUM_WORK[name] for net in parts for name in net)
        frames, heard = 1, 0                                    # of the sound: how many there are, and how many went into this network

        def report(done: float, hits=lambda: np.zeros((0, 3))):
            if self._want != "drums" or self.on_draft is None:
                return
            try:
                if self.device != "cpu":                        # a graphics card says "done" when the work is only planned
                    getattr(torch, self.device).synchronize()
                piece, x = self._piece, done / total
                self.on_draft(piece.in_song(hits()), (piece.i + x) / piece.n, in_song(piece.start + x * piece.length, piece.where))
            except Stopped:
                raise
            except Exception:  # the picture must never stop a conversion
                log.info("no place in the Drums track", exc_info=True)

        def begins(_net, args):
            nonlocal frames, heard
            frames, heard = args[0].shape[1], 0

        def watch(name: str, part, before: float):
            def ends(_part, args, _out):
                nonlocal heard
                heard += args[0].shape[-2]
                # a long track goes into "stem" in pieces of 80 s
                report(before + DRUM_WORK[name] * (min(1.0, heard / frames) if name == "stem" else 1.0))
            part.register_forward_hook(ends)

        def draft(_net, _args, out):
            def hits():
                at, key = peaks(torch.sigmoid(out[0][0].float()).cpu().numpy(), limit)
                return np.stack([at / FPS, at / FPS + 0.1, np.array(KEYS)[key]], 1)
            report(sum(DRUM_WORK[name] for name in parts[0]), hits)

        before = 0.0
        for net, own in zip(nets, parts):
            net.register_forward_pre_hook(begins)
            for name, part in own.items():
                watch(name, part, before)
                before += DRUM_WORK[name]
        nets[0].register_forward_hook(draft)

    @staticmethod
    def _draft(transcriber, probs, k: int, start: float, stretch: float, end: float) -> np.ndarray:
        r = transcriber.notes({name: p[k].cpu().numpy() for name, p in probs.items()})
        on = r["onset"]
        keep = (on >= DRAFT_FROM_S) & (on < DRAFT_TO_S) & (on + start >= 0) & (on + start < end)
        return np.stack([(on[keep] + start) * stretch, (r["offset"][keep] + start) * stretch,
                         r["pitch"][keep].astype(np.float64)], 1)

    def transcribe(self, path: str, fade=None, want: str = "all"):
        """-> dettato.Transcription (tracks with notes as (N, 4) arrays: onset s, offset s, pitch, velocity). The
        silent parts of the track are not sent to the note writer (sound_spans), and a long track is sent in pieces
        (long_pieces). fade: the song's fade-out (dynamics.Fade), turned up again so that the note writer hears its notes.
        want: "notes" (no drum hits), "drums" (only drum hits) or "all"."""
        self._want, self._piece = want, Piece()
        try:
            x, rate = read_mono(path)
            if fade is not None:
                x = fade.lift(x, rate)
        except Exception:  # noqa: BLE001  (a file that soundfile cannot read: the note writer reads it itself)
            return self.model.transcribe(path)
        seconds = len(x) / rate
        spans, where = sound_spans(x, rate), None
        if spans is not None:
            x, where = compact(x, rate, spans)
            log.info("note writer: %s has sound in %.0f of %.0f s; the rest is skipped", os.path.basename(path), len(x) / rate, seconds)
        result, tracks, heard = None, {}, {}
        pieces = long_pieces(x, rate)
        for i, (a, b) in enumerate(pieces):
            self._piece = Piece(i, len(pieces), a / rate, (b - a) / rate, where)
            result = self.model.transcribe(x[a:b], rate)
            card.must_work(self.device)
            for t in result.tracks:
                t.notes = self._piece.in_song(t.notes)
                key = (t.name, t.program, t.is_drum)
                heard.setdefault(key, set()).add(i)
                if key in tracks:
                    tracks[key].notes = np.concatenate([tracks[key].notes, t.notes])
                else:
                    tracks[key] = t
        _join_pieces(tracks, heard)
        result.tracks, result.seconds = list(tracks.values()), seconds
        return result

    def free(self):
        import gc

        import torch

        self.model = None
        gc.collect()
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
        if self.device == "mps":
            torch.mps.empty_cache()
