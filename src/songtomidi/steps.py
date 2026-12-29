"""How the parts of a style follow each other: each Main is another part of the song, the steps between them are small, and there is never a jump from
a quiet part to a busy one (owner, 2026-12-28).

Each button is a piece of the song. But the pieces that are the best ones by themselves can be far apart: in Desperado, three Mains were a soft piano
and the fourth one the full band. 51 styles of Yamaha keyboards show how a band grows from Main A to Main D (EXPERTS, The steps between the parts):
the same groove goes on, instruments only come in, and a step is 1 dB, 1.6 drum hits and 0.8 other notes in each beat. So:

1. `ladder` chooses the four Mains together: four different places of the song, with a verse and a chorus, and not the same music two times (`twins`).
   When two of them are far apart, the fuller one plays with fewer instruments (`rest`) or with a lighter drum kit (`lighter`). All notes stay notes
   of the song at their places: something can rest, nothing is made up.
2. `fit` does the same for an intro, the break and an ending next to the Mains that play before and after them.

It measures what the player hears: the notes of the style with its own volumes (`Heard`), not the recording.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from itertools import combinations, pairwise

import numpy as np

from . import balance
from .variations import CRASHES, KICKS, SLOTS, SNARES, TOMS

FULL_KIT = 3                   # the drums as in the song; 2: only its usual pattern, 1: only the bass drum and the hi-hat or the ride; 0: no drums
OPEN_HAT, SHUT_HAT = 46, 42
KEEPERS = (42, 44, 46, 51, 53, 59)
USUAL = 0.5                    # a hit is part of the usual pattern when this part of the bars has it
MOST_PARTS = 5                 # instruments whose rests are tried
# One step from a Main to the next one: more than the first number is a jump, less than the second one goes the wrong way; then what is as bad as 1
LOUDER, HITS, NOTES = (2.2, 0.0, 1.0), (2.4, -0.3, 1.4), (1.6, -0.3, 0.9)
GOES, COMES = 0.9, 0.5         # what it costs when an instrument goes away on the way up, and when a second one comes in with the first
GROOVE, NEW_GROOVE = 0.7, 4.0  # the bass drum and the snare are at the same places in two Mains, 0 to 1: less costs more
SAME = 0.35                    # a step smaller than this is none (usual steps: `size`) ...
NO_STEP = 0.3                  # ... and costs this
# Each Main is another part of the song (owner, 2026-12-28: "why are all Mains the exact same part of the song"):
AGAIN = 6.0                    # what it costs that two Mains have the same bars: only a song with too few parts has that
TWINS, OTHER = 6.0, 0.60       # ... and that they have the same music at another place of the song (`twins`: more than this counts)
NOTHING_NEW = 4.0              # ... and that such a Main comes after the other one with the same band, just as loud and as busy
ONE_PART = 0.6                 # ... and that they come from the same part of the song (a verse, a chorus)
BEGINS = 1.0                   # what it costs that Main A comes after Intro I with a chord step that the song never makes
STRANGE = 1.0                  # what it costs that a player goes from the last chord of a Main to another Main with a step that the song never makes
JARS, JARS_AGAIN = 0.7, 1.5    # ... and that a join between two Mains, or of a Main with itself, sounds bad (joins.bad)
MADE = 1.0                     # ... and that the drums of a Main are not the ones of the song in these bars
MISSING = 3.0                  # ... and that the song has a verse or a chorus, and no Main is one
DRUMS_STOP, DRUMS_START = 1.0, 0.4                 # the bass drum and the snare go away on the way up; the full drums come in at once
RESTS = 0.35                   # what it costs that an instrument of the song rests in Main A to C, and in Main D
RESTS_LAST = 2.0
LESS = 1.0                     # what it costs that Main D does not have all of its piece
LIGHT = {3: 0.0, 2: 0.10, 1: 0.25, 0: 0.40}        # the same for a lighter kit
BETTER = 1.5                   # how much it counts that the bars are good ones (variations.windows) ...
RARE = 0.3                     # ... and what it costs that they are none of the four that sound like the most of the song (variations.pick)
ENDS = (0.7, 1.5)              # Main A is as quiet, and Main D as full, as the quietest and the fullest usual part of the song
# where a part of the song belongs, Main A to D
PLACE = {"verse": (0.0, 0.0, 0.15, 0.5), "lift": (0.2, 0.0, 0.05, 0.3), "chorus": (0.4, 0.15, 0.0, 0.0), "bridge": (0.3, 0.15, 0.05, 0.15),
         "solo": (0.5, 0.3, 0.15, 0.15), "break": (0.6, 0.4, 0.3, 0.6)}
SUDDEN = (2.5, 2.6, 2.6)       # dB, drum hits, other notes in a beat: next to an intro, the break or an ending, more than this is sudden
LEAVES, TUNE_LEAVES = 0.4, 1.0        # what it costs that an instrument of an intro, the break or an ending rests; one that plays a tune
AFTER_INTRO = 0.6              # how much it counts for Main A that it is no jump from Intro I
OTHER_BAND = 0.5               # what each instrument costs there, after the first one, that comes in ...
STOPS = 0.8                    # ... and each one that is there and stops at the join: a listener hears that it is cut off


def lighter(kit: np.ndarray, level: int, meter: int, places) -> np.ndarray:
    """The drums of some bars, as the drummer plays them when the song is quieter: rows (start, end in beats, key, velocity). places: where notes
    start in a beat (yamaha.rhythm)."""
    if level >= FULL_KIT or not len(kit):
        return kit
    if level <= 0:
        return kit[:0]
    places = np.asarray(places)
    beat = np.floor(kit[:, 0] + 0.06)
    nearest = np.abs((kit[:, 0] - beat)[:, None] - places[None, :]).argmin(1)
    keep = ~np.isin(kit[:, 2], (*CRASHES, *TOMS)) & np.isin(nearest, (0, 2))                      # no sixteenths
    bars = max(1, int(np.ceil(kit[:, 0].max() / meter + 1e-6)))
    kind = np.where(np.isin(kit[:, 2], KICKS), 0, np.where(np.isin(kit[:, 2], SNARES), 1, 2))
    where = ((beat % meter) * len(places) + nearest).astype(int)
    bar = (beat // meter).astype(int)
    for k in (0, 1):                                              # the bass drum and the snare: only what most bars have
        for w in np.unique(where[kind == k]):
            same = (kind == k) & (where == w)
            keep[same] &= len(np.unique(bar[same])) >= USUAL * bars
    key = np.where(kit[:, 2] == OPEN_HAT, SHUT_HAT, kit[:, 2]).astype(int)
    keeps = np.isin(key, KEEPERS)
    if (keep & keeps).any():                                      # one cymbal keeps the time
        keep &= (kind != 2) | (key == np.bincount(key[keep & keeps]).argmax())
    if level == 1:
        keep &= (kind == 0) | keeps
    out = kit[keep].copy()
    out[:, 2] = key[keep]
    return out


@dataclass
class Heard:
    """A piece of the style as the player hears it, on average in these beats"""
    power: dict[str, float] = field(default_factory=dict)        # part: how loud it is (not in dB)
    starts: dict[str, float] = field(default_factory=dict)       # part: in how many places of a beat notes start (drums: how many hits)
    groove: np.ndarray = field(default_factory=lambda: np.zeros(0))        # the places of the bass drum and the snare in a bar

    @property
    def loud(self) -> float:
        return float(10 * np.log10(max(sum(self.power.values()), 1e-9)))

    def count(self, drums: bool) -> float:
        return sum(v for p, v in self.starts.items() if p.startswith("Rhy") == drums)

    @property
    def band(self) -> set[str]:
        return {p for p in self.power if not p.startswith("Rhy")}


def gains(notes: dict[str, np.ndarray], kinds: dict[str, str], beats: float, beat_s: float) -> dict[str, float]:
    """The volume that balance.level gives each part in this piece (dB)"""
    return {p: balance.EACH - balance.playing(kinds[p], [(x, beats)], beat_s) for p, x in notes.items() if len(x)}


def hear(notes: dict[str, np.ndarray], kinds: dict[str, str], gain: dict[str, float], first: float, end: float, meter: int, beat_s: float) -> Heard:
    """What sounds from beat `first` to `end`."""
    out, beats = Heard(groove=np.zeros((2, meter * SLOTS))), max(end - first, 1e-6)
    for p, x in notes.items():
        here = x[(x[:, 0] < end - 0.06) & (x[:, 1] > first + 0.06)]
        begins = here[here[:, 0] >= first - 0.06]
        if kinds[p] == "kit":
            here = begins
        if not len(here):
            continue
        inside = np.minimum(here[:, 1], end) - np.maximum(here[:, 0], first)
        share = np.ones(len(here)) if kinds[p] == "kit" else np.clip(inside / np.maximum(here[:, 1] - here[:, 0], 1e-6), 0, 1)
        loud = balance.energy(kinds[p], here[:, 2], (here[:, 1] - here[:, 0]) * beat_s, here[:, 3]) + gain.get(p, 0.0)
        out.power[p] = float((10 ** (loud / 10) * share).sum() / (beats * beat_s))
        slot = np.round((begins[:, 0] - first) * SLOTS)
        out.starts[p] = len(np.unique(np.column_stack([slot, begins[:, 2]]) if kinds[p] == "kit" else slot, axis=0)) / beats
        if kinds[p] == "kit":
            place = (np.round(begins[:, 0] * SLOTS) % (meter * SLOTS)).astype(int)
            for row, keys in enumerate((KICKS, SNARES)):
                np.add.at(out.groove[row], place[np.isin(begins[:, 2], keys)], meter / beats)
    return out


def _bars(x: np.ndarray, beats: float, meter: int) -> np.ndarray:
    """In which bars these notes sound"""
    edges = np.arange(int(np.ceil(beats / meter)) + 1) * meter
    return np.array([bool(((x[:, 0] < b - 0.05) & (x[:, 1] > a + 0.05)).any()) for a, b in pairwise(edges)])


def alike(a: np.ndarray, b: np.ndarray) -> float:
    """How much of the groove goes on, 0 to 1. A song part without a bass drum and a snare fits to each groove."""
    if not a.any() or not b.any():
        return 1.0
    return float((a * b).sum() / np.sqrt((a * a).sum() * (b * b).sum()))


def twins(pieces: list[tuple[dict[str, np.ndarray], int]], meter: int) -> np.ndarray:
    """(pieces, pieces): how much two pieces are the same music, 0 to 1. pieces: [(notes, beats)]. The notes of the bass count, and those of
    all other instruments together, at the same places of their bars. The drums do not count: a style has one groove."""
    def picture(notes: dict[str, np.ndarray], beats: int, bass: bool) -> np.ndarray:
        bars = int(np.ceil(beats / meter))
        roll = np.zeros((bars, meter * SLOTS, 12), np.float32)
        for x in (x for p, x in notes.items() if not p.startswith("Rhy") and (p == "Bass") == bass):
            at = np.clip(np.round(x[:, 0] * SLOTS).astype(int), 0, bars * meter * SLOTS - 1)
            roll[at // (meter * SLOTS), at % (meter * SLOTS), x[:, 2].astype(int) % 12] = 1.0
        return roll

    def found(a: np.ndarray, b: np.ndarray) -> float:
        """The part of the notes of a that b has in one of its bars. One place earlier or later is the same."""
        near = np.maximum(b, np.maximum(np.roll(b, 1, 1), np.roll(b, -1, 1))).reshape(len(b), -1)
        return float((a.reshape(len(a), -1) @ near.T).max(1).sum() / max(1.0, a.sum()))

    out = np.zeros((2, len(pieces), len(pieces)))
    for k, bass in enumerate((True, False)):
        rolls = [picture(*piece, bass) for piece in pieces]
        for i, a in enumerate(rolls):
            for j, b in enumerate(rolls):
                out[k, i, j] = found(a, b) if a.any() and b.any() else float(not a.any() and not b.any())
    out = np.minimum(out, out.transpose(0, 2, 1))
    return out[0] / 3 + 2 * out[1] / 3


def _over(x, limits: tuple[float, float, float]):
    """What a step costs that is too large, or that goes the wrong way"""
    most, least, unit = limits
    far = np.maximum(0, x - most) / unit + np.maximum(0, least - x) / (0.6 * unit)
    return far + 0.5 * far ** 2


def size(loud, hits, notes):
    """How large a step is, in usual steps of a real style"""
    return (loud / 1.0 + hits / 1.6 + notes / 0.8) / 3


@dataclass
class Piece:
    """Some bars of the song that can be a Main. notes: what a Main of these bars plays (yamaha._arrange)."""
    role: str
    part: int                                                     # which part of the song
    bar: int                                                      # its first bar
    leads: dict[int, float]                                       # {the first bar of a piece: how well it comes after this one} (Band.follows)
    begins: bool                                                  # it comes after Intro I with a chord step of the song
    good: float
    usual: bool                                                   # variations.pick chose it: it sounds like much of the song
    notes: dict[str, np.ndarray]
    beats: int
    joins: dict[int, float] = field(default_factory=dict)         # {the first bar of a piece: how bad it sounds after this one} (joins.bad)
    made: bool = False                                            # the drummer of the song does not play there: SongToMIDI wrote its drums


def _rungs(pieces: list[Piece], kinds: dict[str, str], parts: list[str], meter: int, beat_s: float, places) -> list[dict]:
    """Each piece with each choice of its instruments and of its kit"""
    out = []
    for n, piece in enumerate(pieces):
        gain = gains(piece.notes, kinds, piece.beats, beat_s)
        kit = piece.notes.get("Rhy2")
        kits, before = [], None
        for level in range(FULL_KIT, 0, -1) if kit is not None else (0,):       # the drums never stop between two Mains
            x = lighter(kit, level, meter, places) if kit is not None else None
            if x is not None and len(x) == before:                # nothing less than the fuller kit
                continue
            if level == 1 and not np.isin(x[:, 2], KEEPERS).any():
                continue
            before = len(x) if x is not None else 0
            here = {"Rhy2": x} if before else {}
            kits.append((level, hear(here, kinds, gains(here, kinds, piece.beats, beat_s), 0, piece.beats, meter, beat_s)))
        whole = hear({p: x for p, x in piece.notes.items() if p != "Rhy2"}, kinds, gain, 0, piece.beats, meter, beat_s)
        have = [p for p in parts if p in whole.power]
        small = sorted((p for p in have if p != "Bass"), key=lambda p: whole.power[p])[:MOST_PARTS]
        chords = [p for p in have if p not in ("Bass", "Rhy1")]
        all_ = sum(whole.power.values()) + (kits[0][1].power.get("Rhy2", 0.0))
        bars = {p: _bars(x, piece.beats, meter) for p, x in piece.notes.items()}
        for level, drums in kits:
            for k in range(len(small) + 1):
                for rest in combinations(small, k):
                    left = [p for p in have if p not in rest]
                    if chords and not any(p in left for p in chords):                   # somebody plays the chords
                        continue
                    # the bass can rest only together with the drums
                    for bass in ((), ("Bass",)) if level == 0 and kit is not None and "Bass" in have and len(left) > 1 else ((),):
                        gone = set(rest) | set(bass)
                        plays = {p: whole.power[p] for p in have if p not in gone}
                        if not np.any([bars[p] for p in (*plays, *drums.power)], axis=0).all():       # no bar is silent
                            continue
                        power = sum(plays.values()) + sum(drums.power.values())
                        out.append({"piece": n, "rest": gone, "kit": level, "loud": 10 * np.log10(max(power, 1e-9)),
                                    "hits": drums.count(True) + (whole.starts["Rhy1"] if "Rhy1" in plays else 0.0),
                                    "notes": sum(whole.starts[p] for p in plays if p != "Rhy1"), "groove": drums.groove, "parts": set(plays),
                                    "lost": sum(whole.power[p] for p in gone) / max(all_, 1e-9) + LIGHT[level] * (kit is not None)})
    return out


def ladder(pieces: list[Piece], kinds: dict[str, str], meter: int, beat_s: float, places, count: int = 4,
           intro: Heard | None = None) -> list[tuple[int, set[str], int]]:
    """The Mains from the quietest to the fullest one: [(which piece, the parts that rest, the kit)]. intro: the last bar of Intro I, which goes to
    Main A."""
    parts = sorted({p for piece in pieces for p in piece.notes} - {"Rhy2"})
    rungs = _rungs(pieces, kinds, parts, meter, beat_s, places)
    if not rungs:
        return []
    col = lambda name: np.array([r[name] for r in rungs], np.float64)
    loud, hits, notes, lost, which = col("loud"), col("hits"), col("notes"), col("lost"), col("piece").astype(int)
    full = np.array([not r["rest"] and r["kit"] in (0, FULL_KIT) and not r["lost"] for r in rungs])
    step = lambda x: x[None, :] - x[:, None]                      # from the row to the column
    up = step(loud), step(hits), step(notes)
    plays = np.array([[p in r["parts"] for p in parts if p != "Rhy1"] for r in rungs], np.float64)
    goes, comes = plays @ (1 - plays).T, (1 - plays) @ plays.T
    flat = np.array([r["groove"].ravel() for r in rungs])
    length = np.sqrt((flat * flat).sum(1))
    drums = length > 0
    same = np.where(np.outer(drums, drums), flat @ flat.T / np.maximum(np.outer(length, length), 1e-9), 1.0)
    far = sum(_over(x, limits) for x, limits in zip(up, (LOUDER, HITS, NOTES)))
    away = size(*up)
    start = ~drums[:, None] & drums[None, :] & (col("kit") > 1)[None, :]
    pair = (far + GOES * goes + COMES * np.maximum(0, comes - 1) + DRUMS_STOP * (drums[:, None] & ~drums[None, :]) + DRUMS_START * start
            + NEW_GROOVE * np.maximum(0, GROOVE - same) + NO_STEP * np.maximum(0, 1 - away / SAME))
    twin = np.clip((twins([(p.notes, p.beats) for p in pieces], meter) - OTHER) / (1 - OTHER), 0, 1)     # 0: other music, 1: the same
    pair += NOTHING_NEW * twin[np.ix_(which, which)] * np.maximum(0, 1 - away / SAME)
    best = max(p.good for p in pieces)
    own = np.array([BETTER * (best - pieces[n].good) + RARE * (not pieces[n].usual) + MADE * pieces[n].made
                    + JARS_AGAIN * pieces[n].joins.get(pieces[n].bar, 0.0) for n in which])
    level = size(loud, hits, notes)
    usual = full & np.array([pieces[n].usual for n in which])
    ends = (level[usual].min(), level[usual].max()) if usual.any() else (level.min(), level.max())
    alone = [own + np.array([PLACE.get(pieces[n].role, PLACE["verse"])[min(3, round(k * 3 / max(1, count - 1)))] for n in which])
             + (RESTS_LAST if k == count - 1 else RESTS) * lost for k in range(count)]
    alone[0] = alone[0] + ENDS[0] * np.abs(level - ends[0])
    alone[0] = alone[0] + BEGINS * np.array([not pieces[n].begins for n in which])
    if intro:
        for x, now, most in zip((loud, hits, notes), (intro.loud, intro.count(True), intro.count(False)), SUDDEN):
            alone[0] = alone[0] + AFTER_INTRO * np.maximum(0, np.abs(x - now) - most) / (0.5 * most)
    alone[-1] = alone[-1] + ENDS[1] * np.abs(level - ends[1]) + LESS * ~full
    return [(rungs[i]["piece"], rungs[i]["rest"], rungs[i]["kit"]) for i in _way(pieces, which, alone, pair, twin)]


def _way(pieces: list[Piece], which: np.ndarray, alone: list[np.ndarray], pair: np.ndarray, twin: np.ndarray) -> list[int]:
    """The cheapest way through the rungs, one for each Main. It knows which pieces it had already, so each Main can be another part of the song.
    which: the piece of each rung; alone: what each rung costs as Main A, B ...; pair: what a step costs; twin: how much two pieces are the same
    music."""
    count, rows = len(alone), [np.flatnonzero(which == n) for n in range(len(pieces))]
    enough = sum(len(x) > 0 for x in rows) >= count
    part = np.array([piece.part for piece in pieces])
    again = TWINS * twin + ONE_PART * (part[:, None] == part[None, :])
    strange = np.array([[1 - a.leads.get(b.bar, 1.0) for b in pieces] for a in pieces])
    jars = np.array([[a.joins.get(b.bar, 0.0) for b in pieces] for a in pieces])
    again += STRANGE * (strange + strange.T) + JARS * (jars + jars.T)
    again[np.diag_indices(len(pieces))] = AGAIN
    # (the pieces so far, the last one at the end) -> (what it costs to be on each of its rungs, which rung was before)
    ways = {(n,): (alone[0][rows[n]], None, None) for n in range(len(pieces)) if len(rows[n])}
    every = [ways]
    for k in range(1, count):
        found: dict = {}
        for had, (cost, *_) in ways.items():
            for n in range(len(pieces)):
                if not len(rows[n]) or (n in had and enough):
                    continue
                way = cost[:, None] + pair[np.ix_(rows[had[-1]], rows[n])]
                before = way.argmin(0)
                total = way[before, np.arange(len(rows[n]))] + alone[k][rows[n]] + sum(again[h, n] for h in had)
                key = (*sorted(had), n)                             # the order of the ones before the last one does not count from here on
                least, hads, was = found.get(key, (np.full(len(total), np.inf), [had] * len(total), before))
                better = total < least
                found[key] = np.where(better, total, least), [had if x else h for x, h in zip(better, hads)], np.where(better, before, was)
        ways = found
        every.append(ways)
    have = {piece.role for piece in pieces} & {"verse", "chorus"}
    best, end = np.inf, None
    for had, (cost, *_) in ways.items():
        total = cost + MISSING * len(have - {pieces[n].role for n in had})
        if total.min() < best:
            best, end = float(total.min()), (had, int(total.argmin()))
    if end is None:
        return []
    had, at = end
    path = []
    for ways in reversed(every):
        path.insert(0, int(rows[had[-1]][at]))
        _, hads, before = ways[had]
        if hads is not None:
            had, at = hads[at], int(before[at])
    return path


def sudden(a: Heard, b: Heard, grows: float = 1.0, falls: float = 1.0) -> float:
    """How much of a jump it is from one piece to the next, 0 for none. grows, falls: how much it counts that the next one is fuller, or quieter"""
    out = 0.0
    for x, most in zip((b.loud - a.loud, b.count(True) - a.count(True), b.count(False) - a.count(False)), SUDDEN):
        out += float(np.maximum(0, abs(x) - most) / (0.5 * most)) * (grows if x > 0 else falls)
    return out + falls * STOPS * len(a.band - b.band) + grows * OTHER_BAND * max(0, len(b.band - a.band) - 1)


def fit(notes: dict[str, np.ndarray], kinds: dict[str, str], beats: int, span: tuple[float, float], near: list[Heard], cost_of, meter: int,
        beat_s: float, places, leaves: float = 1.0) -> tuple[float, set[str], int]:
    """What rests in an intro, the break or an ending, so that it is no jump next to these Mains: (what it still costs, the parts, the kit).
    span: its beats next to them. cost_of(this piece, a Main) -> how much of a jump it is. leaves: how
    much it counts that something rests"""
    gain = gains(notes, kinds, beats, beat_s)
    kit, chords = notes.get("Rhy2"), [p for p in notes if not p.startswith("Rhy") and p != "Bass"]
    small = sorted((p for p in notes if p != "Rhy2"), key=lambda p: -gain.get(p, 0.0))[:MOST_PARTS]
    best, bars = (np.inf, set(), FULL_KIT), np.any([_bars(x, beats, meter) for x in notes.values()], axis=0)
    for level in (FULL_KIT, 2, 1, 0) if kit is not None else (FULL_KIT,):
        drums = {"Rhy2": lighter(kit, level, meter, places)} if kit is not None else {}
        gain |= gains(drums, kinds, beats, beat_s)
        for k in range(len(small) + 1):
            for rest in combinations(small, k):
                left = {p: x for p, x in notes.items() if p != "Rhy2" and p not in rest}
                if (chords and not any(p in left for p in chords)) or not (left or any(len(x) for x in drums.values())):
                    continue
                me = hear({**left, **drums}, kinds, gain, *span, meter, beat_s)
                sounds = [_bars(x, beats, meter) for x in (*left.values(), *drums.values()) if len(x)]
                if not me.power or not (np.any(sounds, axis=0) >= bars).all():                      # silence is worse than a jump
                    continue
                cost = leaves * (sum(TUNE_LEAVES if p.startswith("Phr") else LEAVES for p in rest) + 2 * LEAVES * LIGHT[level])
                cost += float(np.mean([cost_of(me, other) for other in near]))
                if cost < best[0] - 1e-9:
                    best = cost, set(rest), level
    return best
