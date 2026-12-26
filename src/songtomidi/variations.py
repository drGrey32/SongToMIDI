"""What each button of the keyboard plays: three intros, Main A to D, a Fill In for each, Break and three endings, from the parts of the song
(sections.py). Each song fills all of them, as 57 of 62 real styles do (owner, 2026-12-26: "I have never seen the app fill in intro II, III, break").

A style is no copy of the song. The player uses its buttons in any order, and holds any chord (owner, 2026-12-26). In 39 styles of Yamaha keyboards,
a Main has 2 to 8 bars, and each next Main has more instruments and more drums; a fill has one bar; an ending goes to its last chord on beat 1 of its
last bar, and this chord rings for the whole bar. So:

1. `Band` looks at what the band does in each bar: which instruments play, how loud, and the pattern of the drums.
2. `split` cuts a part of the song where the band changes: a verse where the drums start is two parts.
3. `groups` puts the parts together that have the same name and the same band: a verse without drums and a verse with drums are two.
4. `pick` takes up to four groups that differ the most, first a verse and a chorus. Each gets the 4 or 8 bars in which the band stays the same,
   and `cover` moves them so that each instrument of the song is in one of them when that is possible.
5. `ending` finds the bars that lead best to the chord of the key. `last_chord` writes this chord for each instrument. Ending I is that; II is the
   last chord at once; III has a way to it that is two times as long.
6. `fill` finds the bar with the clearest drum fill that leads into a Main. `fill_in` keeps it when it fits the Main; else the Main goes on, with
   a short fill on the last beat.
7. Intro I is the intro of the song; II is one bar of drums: the fill of Main A, or `count_in`; III is another start, from a place where the song leads to
   a verse or a chorus (`way_in`).
8. The break is a bar of the song where the drums stop. Only few songs have one (`pause`). Else the band plays beat 1 and stops, and the drums go
   on with a short fill (`stop`), as in real styles.

It needs only the data that the history keeps (yamaha.prepare), so a song of an older version gets the new buttons too.
"""
from __future__ import annotations

from itertools import pairwise

import numpy as np

SLOTS = 4                      # places in a beat
MAINS = ("Main A", "Main B", "Main C", "Main D")
NAMES = ("Intro 1", "Intro 2", "Intro 3", "Main A", "Main B", "Main C", "Main D", "Fill A", "Fill B", "Fill C", "Fill D",
         "Break", "Ending 1", "Ending 2", "Ending 3")
ONE_BAR = ("Fill A", "Fill B", "Fill C", "Fill D", "Break")
ORDER = {"verse": 0, "lift": 1, "chorus": 2, "bridge": 3, "solo": 4, "break": 5}      # "lift": the part between verse and chorus

KICK, SNARE, CYMBAL, TOM = range(4)
KICKS, SNARES, TOMS = (35, 36), (37, 38, 39, 40), (41, 43, 45, 47, 48, 50)
KINDS = (KICKS, SNARES, (), TOMS)                    # the keys of each kind of drum; all others are cymbals
CRASHES = (49, 52, 55, 57)
HIT = (1.0, 1.2, 0.5, 1.5)     # how much a hit of each kind counts in the picture of a bar

SILENT, FULL = 26.0, 12.0      # dB under the loud bars of the band: an instrument is not there, or plays with full weight
WEIGHT = {"drums": 1.0, "bass": 0.8}      # how much it counts that this instrument plays; the others:
OTHERS = 0.7
PATTERN = 0.4                  # how much the number of hits of each kind of drum counts
LOUDER = 12.0                  # dB: as much of a change as an instrument that starts
APART = 0.55                   # the band changes this much inside a part: two parts
SAME = 0.30                    # parts with less than this between them are one group
SHORTEST = 4                   # bars of a part, or of a group that gets a Main
NEW_NAME = 0.3                 # a part with another name counts so much more ...
NEW = 0.20                     # ... and a Main that differs less than this from the others is no Main
STEADY = 0.6                   # how much it costs that the band changes inside a Main
INSIDE = 0.3                   # what a drum fill inside a Main costs: it would come back in each round
LONG = 0.10                    # how much better 8 bars are than 4, when the chords need them
AGREE = 0.15                   # how much the agreement of the notes with the other bars counts
COVER = 0.6                    # how much better bars are for each instrument that no other Main has ...
COVERED = 0.5                  # ... when it plays in this part of them
REPEATS = 3                    # a bar is compared with this many of the bars that are most like it
EDGE_BARS = 8                  # an intro has no more bars than this: the ones next to the song
RING_S = 2.2                   # s: the last chord of an ending rings at least this long: 1 bar, or 2 bars of a fast song
LEAD_S = 12.5                  # s: 4 bars lead to it, or 2 when 4 take longer than this


class Band:
    """What the band does in each bar of the song. raw: yamaha.prepare."""

    def __init__(self, raw: dict):
        self.meter, self.lines = raw["meter"], np.asarray(raw["lines"])
        self.n, self.places = len(self.lines) - 1, raw["meter"] * SLOTS
        self.beats = np.asarray(raw["beats"], np.float64)
        self.whole = np.diff(self.lines) == self.meter                                # not a 2/4 bar in a 4/4 song
        self.tracks = [(t, self._at(t)) for t in raw["tracks"] if t["stem"] != "vocals" and t["notes"]]
        self.drums = self._drums()
        self.level = self._levels(raw.get("loud") or {})
        self.lift = np.array([*(raw.get("lift") or []), *[0] * self.n][: self.n])
        self.chords = [[tuple(c) if c else None for c in raw["chords"][a:b]] for a, b in zip(self.lines, self.lines[1:])]
        power = sum(10 ** (np.asarray(v) / 10) for v in self.level.values()) if self.level else np.ones(self.n)
        self.energy = 10 * np.log10(np.maximum(power, 1e-9))
        self.look = self._look()

    def _at(self, t: dict) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """(the bar of each note, its place in the bar in sixteenths, the rows of the notes that are in a bar)"""
        x = np.asarray(t["notes"], np.float64)
        u = np.interp(x[:, 0], self.beats, np.arange(len(self.beats)), left=-1, right=-1)
        bar = np.searchsorted(self.lines, u + 0.06, "right") - 1
        ok = np.flatnonzero((u >= 0) & (bar >= 0) & (bar < self.n))
        place = np.clip(np.round((u[ok] - self.lines[bar[ok]]) * SLOTS).astype(int), 0, self.places - 1)
        return bar[ok], place, ok

    def sounds(self, t: dict) -> np.ndarray:
        """In which bars a track has a note that starts there or goes on"""
        x = np.asarray(t["notes"], np.float64)
        at, end = (np.interp(x[:, i], self.beats, np.arange(len(self.beats))) for i in (0, 1))
        return np.array([np.any((at < b - 0.1) & (end > a + 0.1)) for a, b in pairwise(self.lines)])

    def _drums(self) -> np.ndarray | None:
        """(bars, places, 4): the hits of each kind of drum in each bar; None when the song has no drum notes."""
        out, count = np.zeros((self.n, self.places, 4)), 0
        for t, (bar, place, ok) in self.tracks:
            if t["drums"]:
                key = np.asarray(t["notes"], np.float64)[ok, 2]
                kind = np.select([np.isin(key, k) for k in KINDS], range(4), CYMBAL)
                out[bar, place, kind] = np.asarray(HIT)[kind]
                count += len(ok)
        return out if count >= 32 else None

    def _levels(self, loud: dict) -> dict[str, np.ndarray]:
        """How loud each instrument is in each bar (dB). A song that was not separated: from the number of notes of each track."""
        out = {k: np.asarray(v, np.float64)[: self.n] for k, v in loud.items() if k not in ("vocals", "song")}
        if len(out) > 1:
            return {k: np.pad(v, (0, self.n - len(v)), constant_values=-120.0) for k, v in out.items()}
        out = {}
        for i, (t, (bar, _, _)) in enumerate(self.tracks):
            count = np.bincount(bar, minlength=self.n).astype(float)
            usual = np.median(count[count > 0]) if count.any() else 1.0
            out[f"{t['stem']} {i}"] = 20 * np.log10(np.maximum(count / usual, 1e-3))
        return out

    def _look(self) -> np.ndarray:
        """(bars, features): bars that are alike have the same band with the same groove and the same loudness."""
        top = float(np.percentile(self.energy, 85))
        rows = [WEIGHT.get(k.split()[0], OTHERS) * np.clip((v - top + SILENT) / (SILENT - FULL), 0, 1) for k, v in self.level.items()]
        if self.drums is not None:
            hits = (self.drums > 0).sum(1).astype(float)
            rows += [PATTERN * np.clip(hits[:, k] / max(np.percentile(hits[:, k], 90), 1), 0, 1.5) for k in range(4)]
        rows.append(np.clip((self.energy - top) / LOUDER, -1.5, 0.5))
        return np.array(rows).T

    def apart(self, a, b) -> float:
        """How much the band differs in two lots of bars."""
        return float(np.abs(self.look[a].mean(0) - self.look[b].mean(0)).sum())


# ---- the parts of the song by what the band does -----------------------------------------------------------------------

def split(band: Band, a: int, b: int) -> list[tuple[int, int]]:
    """The part from bar a to b, cut where the band changes."""
    best = (APART, None)
    for c in range(a + SHORTEST, b - SHORTEST + 1):
        change = band.apart(slice(a, c), slice(c, b)) - 0.1 * ((c - a) % 4 > 0) - 0.05 * ((c - a) % 2 > 0)
        if change > best[0]:
            best = (change, c)
    return [(a, b)] if best[1] is None else split(band, a, best[1]) + split(band, best[1], b)


def groups(band: Band, parts: list[tuple[int, int, str]]) -> list[dict]:
    """Parts with the same name and the same band: [{"role", "spans"}]."""
    out = [{"role": role, "spans": [(a, b)]} for a, b, role in parts]
    bars = lambda g: np.concatenate([np.arange(a, b) for a, b in g["spans"]])
    while True:
        pairs = [(band.apart(bars(g), bars(h)), i, k) for i, g in enumerate(out) for k, h in enumerate(out[:i]) if g["role"] == h["role"]]
        if not pairs or min(pairs)[0] >= SAME:
            return out
        _, i, k = min(pairs)
        out[k]["spans"] = sorted(out[k]["spans"] + out.pop(i)["spans"])


# ---- the bars of a Main ------------------------------------------------------------------------------------------------

def oddness(band: Band, parts) -> np.ndarray:
    """How much the drums (or the band) of each bar differ from the usual bar of its part, 1 = as much as most bars do."""
    x = band.drums.reshape(band.n, -1) if band.drums is not None else band.look
    out = np.zeros(band.n)
    for a, b, *_ in parts:
        usual = np.median(x[a:b], 0)
        d = np.linalg.norm(x[a:b] - usual, axis=1)
        out[a:b] = d / max(float(np.median(d)), 0.15 * float(np.linalg.norm(usual)), 1e-6)
    return out


def fills(band: Band, odd: np.ndarray, parts) -> np.ndarray:
    """How sure each bar is a drum fill, 0 to 1: its drums differ from the usual bar of its part, and its second half has more toms and snare."""
    if band.drums is None:
        return np.clip((odd - 1.6) / 1.4, 0, 1)
    late = (band.drums[:, band.places // 2:][:, :, [SNARE, TOM]] > 0).sum((1, 2)).astype(float)
    more = np.zeros(band.n)
    for a, b, *_ in parts:
        more[a:b] = late[a:b] - np.median(late[a:b])
    return np.clip((odd - 1.0) / 1.2, 0, 1) * np.clip(more / 3, 0, 1)


def agreement(band: Band) -> np.ndarray:
    """How well the notes of each bar agree with the other bars of the song that play the same, 0 to 1. A note that the note writer
    heard wrong is usually wrong in one bar only, so bars that agree have fewer wrong notes. The bass counts half, all other instruments
    without the drums the other half."""
    values = []
    for low in (True, False):
        roll = np.zeros((band.n, band.places, 128), np.float32)
        for t, (bar, place, ok) in band.tracks:
            if not t["drums"] and (t["stem"] == "bass") == low:
                roll[bar, place, np.asarray(t["notes"], np.float64)[ok, 2].astype(int)] = 1.0
        if not roll.any():
            continue
        flat = roll.reshape(band.n, -1)
        near = np.maximum(roll, np.maximum(np.roll(roll, 1, 1), np.roll(roll, -1, 1))).reshape(band.n, -1)       # one sixteenth beside it is the same
        found = flat @ near.T / np.maximum(flat.sum(1, keepdims=True), 1.0)       # the part of the notes of a bar that another bar has
        both = np.minimum(found, found.T)
        np.fill_diagonal(both, 0.0)
        values.append(np.where(flat.sum(1) > 0, np.sort(both, 1)[:, -REPEATS:].mean(1), 0.0))
    return np.mean(values, 0) if values else np.zeros(band.n)


def window(band: Band, spans, usual, bad: np.ndarray, odd: np.ndarray, agree: np.ndarray, more=lambda w: 0.0) -> tuple[float, int, int]:
    """The best bars to repeat in some parts: (how good they are, the first bar, how many: 8 or 4). usual: the bars that show what the band does in
    this group. more: what else is good about some bars (cover)."""
    a, b = max(spans, key=lambda s: s[1] - s[0])
    best = (-9.0, a, min(b - a, 8))                                                 # a short part: all of it
    for a, b in spans:
        for size in (8, 4):
            for at in range(a, b - size + 1, 2):
                w = np.arange(at, at + size)
                if not band.whole[w].all():
                    continue
                v = -STEADY * float(np.abs(band.look[w] - band.look[w].mean(0)).sum(1).mean()) - 0.3 * band.apart(w, usual)
                v -= INSIDE * float(min(2.0, bad[w].sum())) + 0.05 * float(np.clip(odd[w[-1]], 1, 4) - 1) + 0.2 * (np.ptp(band.lift[w]) > 0)
                v += AGREE * float(agree[w].mean()) - 0.05 * ((at - a) % 4 > 0) - 0.01 * (at > a)
                # 8 bars, unless the second half has the same chords as the first
                v += more(w) + LONG * (size == 8) * (1 if band.chords[at: at + size // 2] != band.chords[at + size // 2: at + size] else -1)
                if v > best[0]:
                    best = (v, at, size)
    return best


def pick(band: Band, found: list[dict]) -> list[dict]:
    """Up to four groups for Main A to D, in their order: the verse first, then the chorus; the one with fewer instruments first."""
    size = lambda g: sum(b - a for a, b in g["spans"])
    big = [g for g in found if size(g) >= SHORTEST] or [max(found, key=size)]
    out = []
    for role in ("verse", "chorus"):
        mine = [g for g in big if g["role"] == role]
        if mine:
            out.append(max(mine, key=lambda g: (size(g), g["good"])))
    out = out or [max(big, key=size)]
    while len(out) < len(MAINS):
        rest = [g for g in big if not any(g is h for h in out)]
        # what the band does there and in no other Main, and how much of the song it is
        value = lambda g: (min(min(1.0, band.apart(g["bars"], h["bars"])) + NEW_NAME * (h["role"] != g["role"]) for h in out)
                           * (0.6 + 0.4 * min(1.0, size(g) / 16)) + 0.5 * g["good"])
        best = max(rest, key=value, default=None)
        if best is None or value(best) < NEW:
            break
        out.append(best)
    # a verse that comes after another verse and goes to the chorus, each time: the lift
    verses, chorus = [g for g in out if g["role"] == "verse"], {a for g in found if g["role"] == "chorus" for a, _ in g["spans"]}
    ends = lambda g: {b for h in found if h["role"] == "verse" and h is not g for _, b in h["spans"]}
    lift = [g for g in verses if np.mean([b in chorus and a in ends(g) for a, b in g["spans"]]) >= 0.6]
    if 0 < len(lift) < len(verses):
        for g in lift:
            g["role"] = "lift"
    return sorted(out, key=lambda g: (ORDER[g["role"]], float(band.look[g["bars"]].mean(0).sum())))


def cover(band: Band, chosen: list[dict], found: list[dict], bad: np.ndarray, odd: np.ndarray, agree: np.ndarray):
    """Moves each Main, inside the parts of the song that are most like it, to the bars where instruments play that no other Main has: a harmonica
    that plays in one verse only, or strings that come at the end. The user hears each instrument of the song in the style (owner, 2026-12-26)."""
    share = {id(t): on for t, on in ((t, band.sounds(t)) for t, _ in band.tracks if len(t["notes"]) >= 8)}
    wide = [list(g["spans"]) for g in chosen]
    for h in (h for h in found if not any(h is g for g in chosen)):            # a part that got no button belongs to the Main that is most like it
        same = [i for i, g in enumerate(chosen) if g["role"] == h["role"] or {g["role"], h["role"]} == {"verse", "lift"}]
        if same:
            wide[min(same, key=lambda i, h=h: band.apart(h["usual"], chosen[i]["usual"]))] += h["spans"]
    in_bars = lambda w: {k for k, on in share.items() if on[w].mean() >= COVERED}
    for _ in range(2):                                         # what one Main has changes what the next one needs
        for g, spans in zip(chosen, wide):
            have = set().union(*(in_bars(h["bars"]) for h in chosen if h is not g))
            _, at, size = window(band, spans, g["usual"], bad, odd, agree, lambda w, have=have: COVER * len(in_bars(w) - have))
            g["bars"] = np.arange(at, at + size)


def looks(band: Band, chosen: list[dict]) -> dict[str, str]:
    """A word for each of two Mains with the same name: {"Main A": "without drums"}."""
    out, least = {}, float(np.percentile(band.energy, 85)) - SILENT
    plays = lambda g: "drums" not in band.level or band.level["drums"][g["bars"]].mean() > least
    for role in dict.fromkeys(g["role"] for g in chosen):
        same = [i for i, g in enumerate(chosen) if g["role"] == role]
        if len(same) < 2:
            continue
        drums = [bool(plays(chosen[i])) for i in same]
        for k, i in enumerate(same):
            if len(same) == 2 and len(set(drums)) == 2:
                out[MAINS[i]] = "with drums" if drums[k] else "without drums"
            else:                                                # they are in order: the one with fewer instruments first
                out[MAINS[i]] = "full" if k == len(same) - 1 else ("soft", "medium", "medium")[k]
    return out


# ---- fills and the break -------------------------------------------------------------------------------------------------

def fill(band: Band, spans, sure: np.ndarray, odd: np.ndarray, taken=frozenset()) -> int:
    """The bar with the clearest drum fill that leads into these parts, or goes on in them. taken: the bars of the other fills."""
    best = (-9.0, max(0, spans[0][0] - 1))
    for a, b in spans:
        # the bar before the part starts, and the last bar of each 4 inside it
        for f, first in [(a - 1, True)] + [(k - 1, False) for k in range(a + 4, b + 1, 4)]:
            if f < 0 or not band.whole[f]:
                continue
            v = 3.0 * float(sure[f]) + 0.3 * min(float(odd[f]), 4.0) - 2.0 * (f in taken)
            v += 0.8 if first else 0.3 if (f + 1 - a) % 8 == 0 else 0.0
            v -= 1.0 * min(1.0, band.apart([f], slice(a, b)))                          # the same band as in the part that follows
            if v > best[0]:
                best = (v, f)
    return best[1]


def pause(band: Band, spans, taken) -> int | None:
    """A break of the song: a bar where the drums stop, and start again in the next bar."""
    if band.drums is None:
        return None
    hits = (band.drums > 0).sum((1, 2)).astype(float)
    usual = float(np.median(hits[hits > 0])) if hits.any() else 0.0
    inside = [b for x, y in spans for b in range(x + 1, min(y, band.n - 1))]
    found = [b for b in inside if usual >= 4 and band.whole[b] and b not in taken and hits[b] <= QUIET * usual
             and min(hits[b - 1], hits[b + 1]) >= 0.7 * usual]
    return min(found, key=lambda b: hits[b]) if found else None


def together(band: Band, chosen: list[dict]) -> int:
    """The bar for a break (stop): in the fullest Main, the first bar where the most instruments start on beat 1."""
    full = max(chosen, key=lambda g: float(band.look[g["bars"]].mean(0).sum()))
    count = np.sum([np.isin(full["bars"], bar[place == 0]) for _, (bar, place, _) in band.tracks], axis=0) if band.tracks else np.zeros(1)
    return int(full["bars"][int(np.argmax(count))])


# ---- the intro and the ending ----------------------------------------------------------------------------------------------

def intro(parts, repeats: set[int]) -> tuple[int, int] | None:
    """The bars of the intro: (first bar, bar after the last). A song that starts with the singer: the bars without a voice that
    lead to a part with one, as a band plays it on a stage. None: there are no such bars."""
    before = [p for p in parts if p[2] == "intro"]
    if before:
        a, b = before[0][0], before[-1][1]
        return max(a, b - EDGE_BARS), b
    found = [(a, b, after) for (a, b, role), (_, _, after) in pairwise(parts) if role == "solo" and after in ("verse", "chorus") and b - a >= 4]
    if not found:
        return None
    own = lambda c: any(b in repeats for b in range(max(c[0], c[1] - EDGE_BARS), c[1]))
    a, b, _ = min(found, key=lambda c: (own(c), c[2] != "verse", c[0]))        # bars that no Main has, and before a verse
    return max(a, b - EDGE_BARS), b


def leads_home(band: Band, at: int, home: tuple[int, bool]) -> float:
    """How well the bar before this one leads to the chord of the key, and this one has it."""
    here = next((c for c in band.chords[at] if c), None) if at < band.n else None
    before = next((c for c in reversed(band.chords[at - 1]) if c), None)
    up = band.lift[min(at, band.n - 1)]
    step = (before[0] - up - home[0]) % 12 if before else 0
    return (2.0 * (here is not None and (here[0] - up) % 12 == home[0]) - 0.7 * (before is not None and step == 0)
            + {7: 1.0, 5: 0.7, 10: 0.7, 2: 0.4}.get(step, 0.0))                          # V, IV, bVII and II lead home


def way_in(band: Band, parts, home: tuple[int, bool], sure: np.ndarray, repeats: set[int], other=None) -> tuple[int, int] | None:
    """Another start: (first bar, bar after the last) of 4 bars, or 8 when the band plays alone, that lead to a part of the song. A band on a stage starts
    with the end of the chorus in the same way. other: the bars of the first intro."""
    first = {a: role for a, _, role in parts if role not in ("intro", "ending")}
    alone = lambda w: any(role in ("intro", "solo") and a <= w[0] and w[-1] < b for a, b, role in parts)
    loud, best = band.energy >= np.median(band.energy) - 10, (-99.0, None)
    for at in range(4, band.n):
        for size in (8, 4) if at >= 8 else (4,):
            w = np.arange(at - size, at)
            if not band.whole[w].all() or (size == 8 and not alone(w)):
                continue
            v = leads_home(band, at, home) + 2.0 * float(loud[w].mean()) - 1.0 * (np.ptp(band.lift[w]) > 0) + 0.5 * float(sure[at - 1])
            v += {"verse": 2.5, "chorus": 2.0}.get(first[at], 1.5) if at in first else 0.0
            v += 0.7 * alone(w) + 0.3 * (size == 8) - 0.6 * float(np.mean([b in repeats for b in w]))          # bars that no Main has
            v -= 3.0 * float(np.mean([other[0] <= b < other[1] for b in w])) if other else 0.0
            v -= 0.5 * float(np.clip(band.apart(w[: size // 2], w[size // 2:]) - 0.3, 0, 1))
            if v > best[0]:
                best = (v, (at - size, at))
    return best[1]


def ring_bars(bar_s: float) -> int:
    """How many bars the last chord of an ending rings."""
    return 1 if bar_s >= RING_S else 2


def ending(band: Band, parts, home: tuple[int, bool], bar_s: float, times: int = 1) -> tuple[int, int]:
    """The bars of the ending: (first bar, how many). Its last chord is the chord of the key, on beat 1 of the bar where `ring_bars` start, and up
    to 4 bars of the song lead to it: the best way to this chord in the last parts of the song. times: 2 for a way that is two times as long."""
    ring, longest = ring_bars(bar_s), (4 if 4 * bar_s <= LEAD_S else 2) * times
    if band.n <= ring + 1:
        return 0, band.n
    loud = band.energy >= np.median(band.energy) - 10
    first = next((a for a, _, role in parts if role == "ending"), parts[-1][0])
    last = parts[-1][1]
    best = (-99.0, max(0, band.n - ring - longest))
    for at in range(2, band.n - ring + 1):
        lead = min(longest, at)
        w = np.arange(at - lead, at)
        v = leads_home(band, at, home) - 0.5 * (longest - lead)
        v += 2.0 * float(loud[w].mean()) + 0.5 * float(band.whole[w].all()) - 1.0 * (np.ptp(band.lift[w]) > 0)
        v += 1.0 * (at > first) + 0.5 * (at >= last) - 0.04 * abs(last - at) - 0.3 * ((at - first) % 4 > 0)
        v -= 0.3 * float(np.clip(band.apart(w[:1], w) - 0.3, 0, 1))
        if v > best[0]:
            best = (v, at - lead)
    return best[1], min(longest, band.n - best[1] - ring) + ring


# ---- the notes of a fill and of the last chord --------------------------------------------------------------------------------

GROOVE = 0.45                  # a real fill starts with the groove of its Main: so much alike at least, 0 to 1
MORE = 3                       # and it has this many more hits of snare and toms in its second half than the Main
FAST = 0.4                     # s: a beat of a fast song
FADE = 24                      # the last value of the expression (controller 11) in the last chord: 29 dB softer
LOOSE = 0.03                   # beats between the strings of the last chord of a guitar
PLUCKED = ("nylon", "steel", "clean", "drive")
STICK = 37                     # the side stick: it counts in when the next part has no drums
QUIET = 0.35                   # a bar with less than this part of the usual drum hits is a break already


def is_kit(drums: np.ndarray) -> bool:
    """A drum kit, and not only a tambourine or a shaker"""
    return bool(np.isin(drums[:, 2], KICKS + SNARES + TOMS).any())


def _hits(notes: np.ndarray, beats: float) -> np.ndarray:
    """(places, kinds of drum): the hits in this many beats."""
    out = np.zeros((int(beats * SLOTS), 4))
    x = notes[notes[:, 0] < beats - 0.1]
    kind = np.select([np.isin(x[:, 2], k) for k in KINDS], range(4), CYMBAL)
    out[np.clip(np.round(x[:, 0] * SLOTS).astype(int), 0, len(out) - 1), kind] = np.asarray(HIT)[kind]
    return out


def fill_in(own: np.ndarray, main: np.ndarray, meter: int, places, beat_s: float) -> np.ndarray:
    """The drums of a fill: rows (start, end in beats, key, velocity). own: the drums of the bar of the song; main: the drums of its Main;
    places: where notes start in a beat (yamaha.rhythm); beat_s: s. A real fill of the song stays when it starts with the groove of the Main and
    gets busier: then it leads smoothly from this Main to itself, and from another one. Else the Main plays on, with a short fill on the last
    beat. A Main without drums has a fill without drums."""
    if not len(main):
        return main
    if not is_kit(main):                                         # a tambourine goes on
        last = np.floor(main[-1, 0] / meter) * meter
        return main[main[:, 0] >= last - 1e-6] - [last, last, 0, 0]
    bars = max(1, int(np.ceil(main[:, 0].max() / meter + 1e-6)))
    each = [main[(main[:, 0] >= b * meter - 1e-6) & (main[:, 0] < (b + 1) * meter - 1e-6)] - [b * meter, b * meter, 0, 0] for b in range(bars)]
    grid = np.array([_hits(x, meter) for x in each])
    usual, half = np.median(grid, 0) if bars > 2 else grid.mean(0), grid.shape[1] // 2
    typical = each[int(np.argmin(np.abs(grid - usual).sum((1, 2))))]
    mine = _hits(own, meter)
    cos = float((mine[:half] * usual[:half]).sum() / max(np.linalg.norm(mine[:half]) * np.linalg.norm(usual[:half]), 1e-6))
    late = lambda g: int((g[half:][:, [SNARE, TOM]] > 0).sum())
    if cos >= GROOVE and late(mine) >= late(usual) + MORE and (mine > 0).sum() <= 2.5 * max((usual > 0).sum(), 4):
        return own
    if not (mine > 0).any() or not len(typical):
        typical = max(each, key=len)
    snares, loud = main[np.isin(main[:, 2], SNARES), 2].astype(int), float(np.median(main[:, 3]))
    snare = int(np.bincount(snares).argmax()) if len(snares) else 0
    # four sixteenths, or triplets in a song that swings; in a fast song four eighths on the last two beats
    steps = np.asarray(places) if len(places) == 4 else np.arange(3) / 3
    last = meter - 1
    if beat_s < FAST and meter > 2:
        steps, last = np.append(steps[::2], 1 + steps[::2]), meter - 2
    drums = [snare or 45] * (len(steps) - len(steps) // 2) + [45, 43, 41][: len(steps) // 2]
    roll = [[last + t, last + t + 0.1, k, loud * v] for t, k, v in zip(steps, drums, np.linspace(0.85, 1.1, len(steps)))]
    # the hands play the fill: only the feet go on under it
    rest = typical[(typical[:, 0] < last - 1e-6) | np.isin(typical[:, 2], KICKS)]
    rows = np.concatenate([rest, np.array(roll)])
    return rows[np.argsort(rows[:, 0], kind="stable")]


def count_in(meter: int) -> np.ndarray:
    """The drums of an intro with one bar when the Main after it has no drums: the side stick on each beat."""
    return np.array([[k, k + 0.1, STICK, 90] for k in range(meter)], np.float64)


def stop(band: dict[str, np.ndarray], drums: dict[str, np.ndarray], meter: int, beat_s: float) -> dict[str, np.ndarray]:
    """A break: the band plays beat 1 (2 beats in a fast song) and stops; the drums (fill_in) go on. In 53 of 57 real
    styles the drums go on, and in 34 the band has at most a tenth of its notes in the second half of the bar. Without drums, the band comes back on
    the last beat."""
    until = 2 if beat_s < FAST and meter > 2 else 1
    out = {}
    for part, x in band.items():
        x = x[(x[:, 0] < until - 0.1) | ((x[:, 0] >= meter - 1.02) & (not drums))]
        x[:, 1] = np.where(x[:, 0] < until - 0.1, np.minimum(x[:, 1], until), x[:, 1])
        if len(x):
            out[part] = x
    return {**out, **drums}


def last_chord(lead: np.ndarray, part: str, kind: str, home: tuple[int, bool], at: float, end: float) -> np.ndarray:
    """The last chord of an ending for one instrument, from beat `at` to `end`: rows (start, end, key, velocity). lead: its notes in the bars that
    lead to it; kind: "kit", or the family of its sound; home: `tonic`. The hands stay where they are: the chord has the notes that
    are near."""
    near = lead[(lead[:, 0] >= at - 4.1) | (lead[:, 1] > at - 1)]
    if not len(near):
        return np.zeros((0, 4))
    loud = float(np.median(near[:, 3]))
    if kind == "kit" and not is_kit(near):                        # a tambourine: one more hit
        return np.array([[at, at + 0.2, np.bincount(near[:, 2].astype(int)).argmax(), loud]])
    if kind == "kit":
        kick = near[np.isin(near[:, 2], KICKS)]
        out = [[at, at + 0.2, kick[0, 2] if len(kick) else 36, loud]]
        if np.isin(near[:, 2], (*SNARES, 42, 44, 46, 51, 53, 59, *CRASHES)).any():
            out.append([at, end, CRASHES[0], float(np.clip(loud * 0.95, 55, 100))])
        return np.array(out)
    root, minor = home
    chord = [root, (root + (3 if minor else 4)) % 12, (root + 7) % 12]
    to = lambda p, tones: min(range(int(p) - 6, int(p) + 7), key=lambda q: (q % 12 not in tones, abs(q - p), q))
    if part == "Bass":
        keys = [to(np.median(near[:, 2]), [root])]
    else:
        together = max(len(np.unique(near[np.abs(near[:, 0] - t) < 0.1, 2])) for t in near[:, 0])
        sounds = np.unique(near[near[:, 0] >= at - 2.1, 2]) if (near[:, 0] >= at - 2.1).any() else np.unique(near[:, 2])
        if together == 1 and kind not in PLUCKED:               # a line of single notes ends on one note
            keys = [to(near[-1, 2], [root])]
        else:
            low = max(p for p in range(int(sounds[0]) + 5) if p % 12 == root)      # the root is the lowest note
            all_ = [p for p in range(low, max(int(sounds[-1]) + 4, low + 8)) if p % 12 in chord]
            count = min(6 if kind in PLUCKED else 5, max(3, len(sounds)))
            keys = {all_[i] for i in np.linspace(0, len(all_) - 1, count).round().astype(int)}
            keys |= {next(p for p in all_ if p % 12 == t) for t in chord if t not in {k % 12 for k in keys}}       # no tone is missing
            keys = sorted(keys)
    loose = LOOSE if kind in PLUCKED else 0.0
    return np.array([[at + i * loose, end, k, loud] for i, k in enumerate(keys)], np.float64)


# ---- the choice of all buttons ------------------------------------------------------------------------------------------------

def choose(raw: dict) -> dict:
    """-> {"sections": [{"name", "bar", "bars"}], "phrases": [[first bar, bar after the last, the letter of its Main (or "intro" or "ending"), role,
    its best bars: the first and how many, the bar of its fill]], "roles": {Main: role}, "looks": {Main: a word}}."""
    band = Band(raw)
    cut = [(int(p[0]), min(int(p[1]), band.n), p[3]) for p in raw["phrases"] if p[0] < band.n]
    parts = [(a, b, role) for x, y, role in cut for a, b in ([(x, y)] if role in ("intro", "ending") else split(band, x, y))]
    inside = [p for p in parts if p[2] not in ("intro", "ending")]
    body = [p for p in inside if p[1] - p[0] >= SHORTEST] or inside or [max(parts, key=lambda p: p[1] - p[0])]
    body = [(a, b, role if role in ORDER else "verse") for a, b, role in body]
    odd = oddness(band, parts)
    sure, agree = fills(band, odd, parts), agreement(band)
    found = groups(band, body)
    for g in found:
        g["usual"] = np.concatenate([np.arange(a, b) for a, b in g["spans"]])
        g["good"], at, size = window(band, g["spans"], g["usual"], sure, odd, agree)
        g["bars"] = np.arange(at, at + size)
    chosen = pick(band, found)
    cover(band, chosen, found, sure, odd, agree)
    out, taken = [], set()
    repeats = {int(b) for g in chosen for b in g["bars"]}
    for name, g in zip(MAINS, chosen):
        out.append((name, int(g["bars"][0]), len(g["bars"])))
        f = fill(band, g["spans"], sure, odd, taken)
        taken.add(f)
        out.append(("Fill " + name[-1], f, 1))
    bar = pause(band, [s for g in chosen for s in g["spans"]], taken | repeats)
    out.append(("Break", together(band, chosen) if bar is None else bar, 1))
    home, bar_s = tonic(raw), 60.0 / raw["tempo"] * (1.5 if raw["compound"] else 1.0) * band.meter
    start = intro(parts, repeats) or way_in(band, parts, home, sure, repeats)
    other = way_in(band, parts, home, sure, repeats, start)
    for name, x in (("Intro 1", start), ("Intro 3", other)):
        if x and (name == "Intro 1" or x != start):
            out.append((name, x[0], x[1] - x[0]))
    if band.drums is not None:                                   # the drums of the fill that leads into Main A, or the side stick
        out.append(("Intro 2", next(f for name, f, _ in out if name == "Fill A"), 1))
    elif start and start[1] - start[0] > 2:
        out.append(("Intro 2", start[1] - 2, 2))
    end = ending(band, parts, home, bar_s)
    ring = min(end[1], ring_bars(bar_s))
    out += [("Ending 1", *end), ("Ending 2", end[0] + end[1] - ring, ring)]
    long = ending(band, parts, home, bar_s, 2)
    if long[1] > end[1]:
        out.append(("Ending 3", *long))
    phrases = []
    for a, b, role in parts:
        _, at, size = window(band, [(a, b)], np.arange(a, b), sure, odd, agree)
        if role in ("intro", "ending"):
            tag = role
        else:                                                  # the Main with this name whose band is most alike
            same = [i for i, g in enumerate(chosen) if g["role"] == role or {g["role"], role} == {"verse", "lift"}] or range(len(chosen))
            tag = MAINS[min(same, key=lambda i: band.apart(slice(a, b), chosen[i]["usual"]))][-1]
        phrases.append([a, b, tag, role, int(at), int(size), int(fill(band, [(a, b)], sure, odd))])
    known = len({p[3] for p in raw["phrases"]} - {"intro", "ending", "verse"}) > 0
    return {"sections": [dict(zip(("name", "bar", "bars"), x)) for x in sorted(out, key=lambda x: NAMES.index(x[0]))], "phrases": phrases,
            "roles": {name: g["role"] for name, g in zip(MAINS, chosen)} if known else {}, "looks": looks(band, chosen) if known else {}}


def tonic(raw: dict, shift: int = 0) -> tuple[int, bool]:
    """(root, minor) of the chord of the key. shift: semitones up from the key of the song."""
    minor = raw["key"]["mode"] == "minor"
    return (7 * raw["key"]["fifths"] + (9 if minor else 0) + shift) % 12, minor
