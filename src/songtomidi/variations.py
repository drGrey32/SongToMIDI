"""What each button of the keyboard plays: three intros, Main A to D, a Fill In for each, Break and three endings, from the parts of the song
(sections.py). Each song fills all of them, as 57 of 62 real styles do (owner, 2026-12-26: "I have never seen the app fill in intro II, III, break").

Each button is a piece of the song itself, and it joins the next one as in the recording (owner, 2026-12-26: "I want it to sound like an actual real
song", not like clips that are put together). So:

1. `Band` looks at what the band does in each bar: which instruments play, how loud, and the pattern of the drums.
2. `split` cuts a part of the song where the band changes: a verse where the drums start is two parts. `phrase_starts`: where its phrases start.
3. `groups` puts the parts together that have the same name and the same band: a verse without drums and a verse with drums are two.
4. `pick` takes up to four groups that differ the most, first a verse and a chorus. Each gets a whole phrase of 8 or 4 bars (`window`) in which
   the band stays the same, best one after which the song starts the same phrase again. `cover` moves them so that each instrument of the song is
   in one of them when that is possible. steps.py then chooses the four again, from these and the best places of all other parts of the song: four
   different parts, and one band that grows in small steps.
5. A fill is the bar before the phrase of its Main (`fill`), so the song goes from the fill into the Main. It has all instruments of this bar.
   Only when the note writer has a hole in it (`hole`), the Main goes on with a short fill on the last beat (`fill_in`).
6. An intro goes to the bar where a verse or a chorus starts (`intros`): I is the intro of the song, II its last bars, III a longer one or
   another start.
7. An ending is the last bars of the song, with its own last chord (`final`): I has about 4 bars before this chord, II one bar, III about 8.
   A song that fades out has no last chord: `ending` finds the bars that lead best to the chord of the key, and `last_chord` writes this
   chord for each instrument.
8. The break is a bar of the song where the band or the drums stop, or its clearest drum fill (`pause`). Only when there is none, the band
   plays beat 1 of a bar and stops, and the drums go on with a short fill (`stop`), as in real styles.

It needs only the data that the history keeps (yamaha.prepare), so a song of an older version gets the new buttons too.
"""
from __future__ import annotations

from itertools import pairwise

import numpy as np

from . import chords as C

SLOTS = 4                      # places in a beat
MAINS = ("Main A", "Main B", "Main C", "Main D")
NAMES = ("Intro 1", "Intro 2", "Intro 3", "Main A", "Main B", "Main C", "Main D", "Fill A", "Fill B", "Fill C", "Fill D",
         "Break", "Ending 1", "Ending 2", "Ending 3")
ONE_BAR = ("Fill A", "Fill B", "Fill C", "Fill D", "Break")
ORDER = {"verse": 0, "lift": 1, "chorus": 2, "bridge": 3, "solo": 4, "break": 5}      # "lift": the part between verse and chorus

KICK, SNARE, CYMBAL, TOM = range(4)
KICKS, SNARES, TOMS, CLAP = (35, 36), (37, 38, 39, 40), (41, 43, 45, 47, 48, 50), 39
KINDS = (KICKS, SNARES, (), TOMS)                    # the keys of each kind of drum; all others are cymbals
CRASHES = (49, 52, 55, 57)
HIT = (1.0, 1.2, 0.5, 1.5)     # how much a hit of each kind counts in the picture of a bar

SILENT, FULL = 26.0, 12.0      # dB under the loud bars of the band: an instrument is not there, or plays with full weight
WEIGHT = {"drums": 1.0, "bass": 0.8}      # how much it counts that this instrument plays; the others:
OTHERS = 0.7
PATTERN = 0.4                  # how much the number of hits of each kind of drum counts
LOUDER = 12.0                  # dB: as much of a change as an instrument that starts
APART = 0.55                   # the band changes this much inside a part: two parts
SHORTEST = 4                   # bars of a part
# bars of a Main: how good each length is. In 39 style files of Yamaha keyboards, 52 % of the Mains have 2 bars, 40 % have 4 and 7 % have 8
SIZES = {4: 0.45, 2: 0.0, 8: 0.45}
# s: 4 bars that take longer are 2 bars (9 of 10 Mains of Yamaha keyboards are shorter), and 2 bars that are shorter ...
LONGEST_S, SHORTEST_S = 12.5, 4.5
NOT_SHORTER_S = 3.0            # s: and a loop shorter than this is no Main
TOO_SHORT = 0.6                # ... come back too soon: so much worse are they
FAST_BAR_S = 1.5               # s: only bars that are shorter than this can be 8
EVEN = 0.7                     # what it costs that the band changes inside a Main (even)
STEADY = 0.6                   # the part of the groove in it
CLEAR = 0.5                    # a bar is a clear drum fill (fills) ...
FILL_HITS = 2                  # ... for a Main when it has this many more hits of the snare and the toms than its groove
INSIDE = 0.3                   # what a drum fill inside a Main costs: it would come back in each round
STRANGE = 0.3                  # what it costs that a round goes from its last chord to its first one with a step that the song never makes
LEADS = 1.2                    # how much it counts that a fill, a break or an ending comes after the Mains with a chord step of the song
AS_MAIN = 8.0                  # what it costs that an intro which the song does not have is the music of a Main (as_main) ...
GROWS = 0.5                    # in an intro that the song does not have, the whole band is there after this part of it
COMMON = 0.5                   # ... and so much is the same in two bars of a song that are not the same music
SHORTER = 0.4                  # what each bar costs that an ending is not as long as it should be, for this
LAST = 0.5                     # how much better the last bar of a Main is for its fill than another one
LOOPS = 1.0                    # how much better bars are after which the song goes on with the music of their first bar: then nobody hears the join
LIKE = 1.0                     # how much it counts what these bars play of their part of the song (alike)
SURER = 6.0                    # how much it counts that the note writer is surer of the notes of these bars than in most bars (repeats.surer)
LATER = 0.03                   # what each later place of the same part costs
NEAR = 0.7                     # how far apart two bars are that sound a little alike ...
ALIKE = 0.65                   # ... and this much is as good as the same band
OTHER_ROLE = 0.75              # a verse with the band of the chorus is not the chorus
COUNTS = {"bridge": 0.8, "solo": 0.6, "break": 0.3}      # how much a bar of this part counts, next to a verse or a chorus
NEARLY = 0.3                   # bars that are so much worse than the best ones of their part do not count
GOOD = 0.15                    # how much good bars count next to the part of the song that sounds like them
MOSTLY = 0.7                   # a song has drums nearly all the time when this part of its bars has them
COVER = 0.12                   # how much it counts that all instruments of the song are in one of the Mains
PLACES = 2                     # so many places of each part of the song can also be a Main (steps.ladder)
NEW = 0.30                     # two Mains differ at least this much
FULLER = {"verse": -0.4, "bridge": 0.2, "chorus": 0.3, "solo": 0.5}      # Main A is the smallest band and Main D the fullest, a verse before a chorus
EDGE_BARS = 8                  # Intro I has no more bars than this: the ones next to the song. Intro III has two times as many ...
# ... s: Intro I takes no longer than this, and Intro III and Ending III no longer than that. The player waits for them (owner, 2026-12-28)
INTRO_S, LONG_S = 10.0, 19.0
HOLE = 1.5                     # beats: a longer silence before the next part, and the player loses the beat (lead_in)
RING_S = 2.2                   # s: the last chord of an ending rings at least this long: 1 bar, or 2 bars of a fast song
LEAD_S = 7.0                   # s: 4 bars lead to it in Ending I, or 2 when 4 take longer than this
LATE_START = 0.12              # a bar with less than this part of the usual notes is empty: an intro does not start with it, and a Main has none
SPARSE = 0.08                  # a bar with less than this part of the usual notes has no chord of the band
GUEST = 0.5                    # in a guest intro, an instrument that no other button has plays in this part of the bars (guests)
RINGS = 0.4                    # this part of the instruments still sounds in the last chord
FADED = 10.0                   # dB: a last chord that is so much softer than the song is the end of a fade-out


class Band:
    """What the band does in each bar of the song. raw: yamaha.prepare; silent: bars in which the style had nothing to play (yamaha._silent)."""

    def __init__(self, raw: dict, silent=()):
        self.meter, self.lines = raw["meter"], np.asarray(raw["lines"])
        self.n, self.places = len(self.lines) - 1, raw["meter"] * SLOTS
        self.beats = np.asarray(raw["beats"], np.float64)
        self.whole = np.diff(self.lines) == self.meter                                # not a 2/4 bar in a 4/4 song
        # and not beside one: the short bar can be the next one or the one before
        self.apart_from_short = self.whole & np.append(self.whole[1:], True) & np.append(True, self.whole[:-1])
        self.tracks = [(t, self._at(t)) for t in raw["tracks"] if t["stem"] != "vocals" and t["notes"]]
        self.drums = self._drums()
        # the hits of the snare and the toms in the second half of each bar
        self.late = (self.drums[:, self.places // 2:][:, :, [SNARE, TOM]] > 0).sum((1, 2)).astype(float) if self.drums is not None else None
        self.level = self._levels(raw.get("loud") or {})
        self.lift = np.array([*(raw.get("lift") or []), *[0] * self.n][: self.n])
        self.surer = np.array([*(raw.get("surer") or []), *[0.0] * self.n][: self.n])          # not in the songs of older versions
        self.chords = [[tuple(c) if c else None for c in raw["chords"][a:b]] for a, b in zip(self.lines, self.lines[1:])]
        self.steps = self._steps()
        power = sum(10 ** (np.asarray(v) / 10) for v in self.level.values()) if self.level else np.ones(self.n)
        self.energy = 10 * np.log10(np.maximum(power, 1e-9))
        self.over = self._over()
        self.look = self._look()
        self.bar_s = 60.0 / raw["tempo"] * (1.5 if raw["compound"] else 1.0) * self.meter
        self.plays, self.weight, self.count = self._plays()
        usual = float(np.median(self.count[self.count > 0])) if self.count.any() else 0.0
        self.empty = self.count < LATE_START * usual                                 # no instrument plays there, or one note: maybe the drums
        self.silent = np.isin(np.arange(self.n), list(silent))
        self.empty |= self.silent

    def _at(self, t: dict) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """(the bar of each note, its place in the bar in sixteenths, the rows of the notes that are in a bar)"""
        x = np.asarray(t["notes"], np.float64)
        u = np.interp(x[:, 0], self.beats, np.arange(len(self.beats)), left=-1, right=-1)
        bar = np.searchsorted(self.lines, u + 0.06, "right") - 1
        ok = np.flatnonzero((u >= 0) & (bar >= 0) & (bar < self.n))
        place = np.clip(np.round((u[ok] - self.lines[bar[ok]]) * SLOTS).astype(int), 0, self.places - 1)
        return bar[ok], place, ok

    def _over(self) -> np.ndarray:
        """(bars, beats, 12): each of the 12 notes counted from the root of the chord on this beat. The third and the seventh of a minor chord count
        as the ones of a major chord: the keyboard changes them."""
        out, now = np.zeros((self.n, self.meter, 12), int), (0, False)
        for bar, chords in enumerate(self.chords):
            for beat in range(self.meter):
                c = chords[beat] if beat < len(chords) else None
                now = (c[0], C.minor(c[1])) if c else now
                above = (np.arange(12) - now[0]) % 12
                out[bar, beat] = np.where(np.isin(above, (3, 10)), above + 1, above) if now[1] else above
        return out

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

    def _plays(self) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """((tracks, bars): how much of its usual time in a bar each track sounds, 0 to 1; how much each track counts; the notes in each bar)"""
        rows, weight, count = [], [], np.zeros(self.n)
        top = np.max(list(self.level.values()), 0) if self.level else np.zeros(self.n)
        for t, (bar, _, _) in self.tracks:
            on = np.zeros((self.n, 2 * self.meter))
            x = np.asarray(t["notes"], np.float64)
            a, b = (2 * np.interp(x[:, i], self.beats, np.arange(len(self.beats))) for i in (0, 1))
            for k in range(2 * self.meter):
                half = 2 * self.lines[:-1] + k
                order = np.sort(a), np.sort(b)
                on[:, k] = np.searchsorted(order[0], half + 0.8) - np.searchsorted(order[1], half + 0.2) > 0
            part = on.mean(1)
            usual = float(np.median(part[part > 0])) if part.any() else 1.0
            rows.append(np.clip(part / max(0.6 * usual, 1e-6), 0, 1))
            level = self.level.get(t["stem"])
            here = part > 0
            soft = float(np.mean(10 ** (np.clip(level[here] - top[here], -30, 0) / 40))) if level is not None and here.any() else 0.7
            weight.append(WEIGHT.get(t["stem"], OTHERS) * soft)
            count += np.bincount(bar, minlength=self.n) * (0.0 if t["drums"] else 1.0)
        return np.array(rows).reshape(-1, self.n), np.array(weight), count

    def groove(self, bar: int, bars) -> float:
        """How much the first half of the drums of a bar is the groove of these bars, 0 to 1"""
        if self.drums is None:
            return 0.0
        half = self.drums[:, : self.places // 2].reshape(self.n, -1)
        x, usual = half[bar], half[bars].mean(0)
        return float(x @ usual / max(1e-6, np.linalg.norm(x) * np.linalg.norm(usual)))

    def starts_with(self, bar: int) -> tuple[int, int] | None:
        """(root, type) of the chord on beat 1, in the key of the song"""
        c = self.chords[bar][0] if self.chords[bar] else None
        return ((c[0] - self.lift[bar]) % 12, c[1]) if c else None

    def starts_late(self, bar: int) -> bool:
        """Nobody plays on the first beat and a half of this bar."""
        first = [place[at == bar].min() for _, (at, place, _) in self.tracks if (at == bar).any()]
        return not first or min(first) >= 1.5 * SLOTS

    def leads(self, a: int, b: int) -> bool:
        """The song itself goes from the last chord of bar a to the first chord of bar b somewhere, or it is the same chord."""
        first, last = (next((c for c in chords if c), None) for chords in (self.chords[b], reversed(self.chords[a])))
        if not first or not last:
            return True
        step = tuple(((c[0] - self.lift[bar]) % 12, C.minor(c[1])) for c, bar in ((last, a), (first, b)))
        return step[0] == step[1] or step in self.steps

    def follows(self, bar: int, before) -> float:
        """How well this bar comes after a Main, 0 to 1: the part of its bars from which the song goes to this one (leads). The player can press a
        button in each bar, but most often in the last one. before: [the bars of a Main]"""
        return float(np.mean([(self.leads(w[-1], bar) + np.mean([self.leads(b, bar) for b in w])) / 2 for w in before]))

    def _steps(self) -> set[tuple]:
        """Each change from a chord to the next one in the song, in one key"""
        every = [((c[0] - self.lift[bar]) % 12, C.minor(c[1])) for bar, chords in enumerate(self.chords) for c in chords if c]
        return set(pairwise(every))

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
    more = np.zeros(band.n)
    for a, b, *_ in parts:
        more[a:b] = band.late[a:b] - np.median(band.late[a:b])
    return np.clip((odd - 1.0) / 1.2, 0, 1) * np.clip(more / 3, 0, 1)


def alike(band: Band, exact: bool = False) -> np.ndarray:
    """(bars, bars): how much of a bar comes back when the keyboard plays another bar of the song over the chords of this one, 0 to 1. Each note
    counts from the root of its chord, because the keyboard moves it with the chord that the player holds (stylefile._over_c). The bass counts one
    third, the drums one third, and all other instruments one third. exact: the notes as they are, for two bars that must follow each other."""
    values = []
    for kind in ("bass", "rest", "drums"):
        roll = np.zeros((band.n, band.places, 128), np.float32)
        for t, (bar, place, ok) in band.tracks:
            if kind == ("drums" if t["drums"] else "bass" if t["stem"] == "bass" else "rest"):
                key = np.asarray(t["notes"], np.float64)[ok, 2].astype(int)
                note = key if t["drums"] else (key - band.lift[bar]) % 12 if exact else band.over[bar, place // SLOTS, key % 12]
                roll[bar, place, note] = 1.0
        if not roll.any():
            continue
        flat = roll.reshape(band.n, -1)
        near = np.maximum(roll, np.maximum(np.roll(roll, 1, 1), np.roll(roll, -1, 1))).reshape(band.n, -1)       # one sixteenth beside it is the same
        found = flat @ near.T / np.maximum(flat.sum(1, keepdims=True), 1.0)       # the part of the notes of a bar that another bar has
        silent = flat.sum(1) == 0
        values.append(np.where(silent[:, None] & silent[None, :], 1.0, np.minimum(found, found.T)))
    return np.mean(values, 0) if values else np.zeros((band.n, band.n))


def phrase_starts(parts, bars: int) -> np.ndarray:
    """For each bar: 2 where a phrase of 8 bars starts (counted from the start of its part), 1 for a phrase of 4 bars, else 0."""
    out = np.zeros(bars + 1, int)
    for a, b, *_ in parts:
        out[a:b:4] = 1
        out[a:b:8] = 2
    return out


def even(band: Band, w: np.ndarray) -> float:
    """What it costs that the band changes inside these bars, 0 for a groove that is the same in each bar. The keyboard plays them again and again: an
    instrument that comes in later, or a bar that is softer or has fewer notes, would come back in each round."""
    n, plays = len(w), band.plays[:, w]
    here, first, last = plays.mean(1), plays[:, : max(1, n // 4)].mean(1), plays[:, n // 2:].mean(1)
    cost = float((band.weight * (np.minimum(here, 1 - here) + np.maximum(0, last - first))).sum())
    loud, notes = band.energy[w], band.count[w]
    cost += float(np.clip(np.ptp(loud) - 2, 0, 12)) / 4 + float(np.clip(loud[n // 2:].mean() - loud[: max(1, n // 2)].mean() - 0.5, 0, 6)) / 3
    uneven = lambda x: float(x.std() / max(1.0, x.mean()))
    cost += uneven(notes) + (uneven((band.drums[w] > 0).sum((1, 2))) if band.drums is not None else 0.0)
    return cost + STEADY * float(np.abs(band.look[w] - band.look[w].mean(0)).sum(1).mean())


def windows(band: Band, spans, bad: np.ndarray, odd: np.ndarray, like: np.ndarray, joins: np.ndarray,
            opens: np.ndarray) -> list[tuple[float, int, int]]:
    """The bars that can repeat in some parts of the song: [(how good they are, the first bar, how many)]. opens: `phrase_starts`. like: `alike`,
    joins: the same with the exact notes."""
    out = []
    own = np.concatenate([np.arange(a, b) for a, b in spans])
    for later, (a, b) in enumerate(spans):
        for size, extra in SIZES.items():
            long = size * band.bar_s
            if b - a < size or long < NOT_SHORTER_S or (size > 2 and long > LONGEST_S) or (size == 8 and band.bar_s > FAST_BAR_S):
                continue
            # no 2/4 bar, and no bar with the drums only: a rest of the band
            places = [x for x in range(a, b - size + 1) if band.whole[x: x + size].all() and not band.empty[x: x + size].any()]
            for at in [x for x in places if opens[x] or (size == 2 and (x - a) % 2 == 0)] or places[:1]:
                w, then = np.arange(at, at + size), at + size
                v = extra - TOO_SHORT * (size * band.bar_s < SHORTEST_S) - EVEN * even(band, w)
                v -= INSIDE * float(min(2.0, bad[w].sum())) + 0.05 * float(np.clip(odd[w[-1]], 1, 4) - 1)
                v -= 0.2 * (np.ptp(band.lift[w]) > 0) + 0.05 * (opens[at] == 0) + LATER * later + STRANGE * (not band.leads(w[-1], w[0]))
                # the song goes on with the same music as in the first bar, and what comes before them is as their last bar: nobody hears the join
                v += LOOPS * ((float(joins[then, at]) if then < band.n else 0.0) + (float(joins[at - 1, w[-1]]) if at else 0.0))
                out.append((v + LIKE * float(like[np.ix_(own, w)].max(1).mean()) + SURER * float(band.surer[w].mean()), at, size))
    return out


def pick(band: Band, parts: list[tuple[int, int, str]], bad, odd, like, joins, opens) -> tuple[list[dict], list[dict]]:
    """The grooves for Main A to D: [{"role", "bars", "good"}]. Together they are the band of as much of the song as possible: a verse and a chorus
    first, then what the song has the most of and no other Main has. So a rare moment (a stop, one instrument alone) is no Main. Then the best bars
    of each other part of the song: they can be a step between two Mains (steps.ladder)."""
    found = []
    for n, (a, b, role) in enumerate(parts):                    # "best": the bars that are nearly the best ones of their part
        some = windows(band, [(a, b)], bad, odd, like, joins, opens)
        found += [{"role": role, "part": n, "bars": np.arange(at, at + size), "good": v, "best": v >= max(some)[0] - NEARLY}
                  for v, at, size in some]
    if not found:                                               # a very short song, or only drums
        a, b, role = parts[0]
        found = [{"role": role, "part": 0, "bars": np.arange(a, min(b, a + 4)), "good": 0.0, "best": True}]
    bars = np.concatenate([np.arange(a, b) for a, b, _ in parts])
    roles = np.concatenate([[role] * (b - a) for a, b, role in parts])
    counts = np.array([COUNTS.get(role, 1.0) for role in roles])
    for g in found:                                             # how much each bar of the song sounds like these bars
        far = np.abs(band.look[bars] - band.look[g["bars"]].mean(0)).sum(1)
        g["like"] = np.minimum(1.0, np.exp(-far / NEAR) / ALIKE) * np.where(roles == g["role"], 1.0, OTHER_ROLE)
        g["band"] = band.weight * (band.plays[:, g["bars"]].mean(1) >= 0.9)
    # a break or a solo without drums, in a song that has drums nearly all the time, is a moment of rest: nobody plays a verse with it
    if band.drums is not None:
        beat = (band.drums > 0).any((1, 2))
        if beat[bars].mean() >= MOSTLY:
            found = [g for g in found if beat[g["bars"]].all() or g["role"] in ("verse", "lift", "chorus")] or found
    out, have, heard, every = [], np.zeros(len(bars)), 0.0, max(1e-6, float(band.weight.sum()))
    value = lambda g: (float((counts * np.maximum(have, g["like"])).sum() / counts.sum()) + GOOD * g["good"]
                       + COVER * float(np.maximum(heard, g["band"]).sum()) / every)
    # no button stays empty when the song has other bars for it: the last choices can be nearer to the others
    for role, new in (("verse", NEW), ("chorus", NEW), ("", NEW), ("", NEW), *[("", NEW / 6)] * 3, *[("", 0.0)] * 3):
        rest = [g for g in found if (g["best"] or not new) and (not role or g["role"] == role)
                and all(not len(np.intersect1d(g["bars"], h["bars"])) and band.apart(g["bars"], h["bars"]) >= new for h in out)]
        if rest and len(out) < len(MAINS):
            out.append(max(rest, key=value))
            have, heard = np.maximum(have, out[-1]["like"]), np.maximum(heard, out[-1]["band"])
    out = out or [max(found, key=value)]
    more: list[dict] = []
    for _ in range(PLACES):                                     # the best place of each part, then the second one
        free = [[g for g in found if g["part"] == n and not any(np.intersect1d(g["bars"], h["bars"]).size for h in (*out, *more))]
                for n in range(len(parts))]
        more += sorted((max(x, key=lambda g: g["good"]) for x in free if x), key=lambda g: -g["good"])
    return out, more


def in_song(band: Band, parts, out: list[dict]):
    """Sets "spans" of the Mains: which parts of the song each one is. A verse that always leads to a chorus is a "lift"."""
    for g in out:
        g["spans"] = []
    for a, b, role in parts:                                    # each part of the song belongs to the Main that is most like it
        same = [g for g in out if g["role"] == role] or out
        min(same, key=lambda g: (band.apart(slice(a, b), g["bars"]), len(g.get("rest", ())), -g.get("kit", 0)))["spans"].append((a, b))
    for g in [g for g in out if not g["spans"]]:                 # the same bars as a fuller Main, or nearly
        g["spans"] = min((h for h in out if h["spans"]), key=lambda h: band.apart(h["bars"], g["bars"]), default=g)["spans"]
    lift = [g for g in out if g["role"] == "verse" and g["spans"] and _is_lift(g, parts)]
    if 0 < len(lift) < sum(g["role"] == "verse" for g in out):
        for g in lift:
            g["role"] = "lift"


def _is_lift(g: dict, parts) -> bool:
    """A verse that comes after another verse and goes to the chorus, each time"""
    chorus = {a for a, _, role in parts if role == "chorus"}
    ends = {b for a, b, role in parts if role == "verse" and (a, b) not in g["spans"]}
    return np.mean([b in chorus and a in ends for a, b in g["spans"]]) >= 0.6


def looks(band: Band, chosen: list[dict]) -> dict[str, str]:
    """A word for each of two Mains with the same name: {"Main A": "without drums"}."""
    out, least = {}, float(np.percentile(band.energy, 85)) - SILENT
    plays = lambda g: g.get("kit", 1) > 0 and ("drums" not in band.level or band.level["drums"][g["bars"]].mean() > least)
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

def hole(raw: dict, bar: int, drums: np.ndarray) -> bool:
    """The note writer missed a fill: for two beats it has no hit, and the recording has drums there as loud as in other bars. drums: rows (start, end
    in beats, key, velocity) of this bar."""
    meter, loud = raw["meter"], (raw.get("loud") or {}).get("drums") or []
    if not is_kit(drums):
        return True
    gap = float(np.diff(np.unique(np.concatenate([[0.0], drums[:, 0], [meter]]))).max())
    return gap >= 2 - 0.05 and (bar >= len(loud) or loud[bar] >= np.median([x for x in loud if x > -90] or [0.0]) - 6)


def fill(band: Band, g: dict, sure: np.ndarray, opens: np.ndarray, taken=frozenset()) -> int:
    """The bar of the song with the drum fill that leads into this Main: before its own bars, or before another phrase of its parts of the song, or
    another clear fill of the song. The first half of the fill is the groove of the Main (yamaha._arrange joins the two)."""
    at, last = int(g["bars"][0]), int(g["bars"][-1])
    late = band.late if band.drums is not None else np.zeros(band.n)
    clear = (sure >= CLEAR) & (late >= late[last] + FILL_HITS) & band.apart_from_short
    starts = {a for a, _ in g["spans"]}
    own = {at - 1} | {x - 1 for a, b in g["spans"] for x in range(a, b) if opens[x]}

    def good(f: int) -> float:
        return (2.0 * bool(clear[f]) + float(sure[f]) + 0.6 * (f in own) + 0.3 * (f + 1 == at) + 0.2 * (f + 1 in starts) - 0.7 * (f in taken)
                + band.groove(f, g["bars"]))
    bars = [f for f in own | set(np.flatnonzero(clear).tolist()) if 0 <= f < band.n and band.whole[f]]
    return max(sorted(bars), key=good, default=max(0, at - 1))


def pause(band: Band, spans, taken, before) -> int | None:
    """A break of the song: a bar where the drums stop and start again in the next bar, or where most of the band does. before: the bars of
    each Main"""
    def dip(x: np.ndarray, least: float) -> dict[int, float]:
        """{bar: how little of x it has, next to the bars before and after it}: only less than QUIET, and no quiet part of the song"""
        near = {b: min(x[b - 1], x[b + 1]) for b in inside}
        return {b: x[b] / near[b] for b in inside if near[b] >= least and x[b] <= QUIET * near[b]}

    inside = [b for x, y in spans for b in range(x + 1, min(y, band.n - 1)) if band.whole[b] and not band.silent[b] and b not in taken]
    hits = (band.drums > 0).sum((1, 2)).astype(float) if band.drums is not None else np.zeros(band.n)
    notes = np.sum([np.bincount(bar, minlength=band.n) for _, (bar, _, _) in band.tracks], 0).astype(float) if band.tracks else hits
    for x in (hits, notes):
        found = dip(x, max(4.0, 0.7 * float(np.median(x[x > 0])))) if x.any() else {}
        found = {b: v for b, v in found.items() if notes[b] > 0}
        if found:
            return min(found, key=lambda b: (round(found[b] - LEADS * band.follows(b, before), 2), b))
    return None


def together(band: Band, chosen: list[dict]) -> int:
    """The bar for a break that the song does not have (stop): in the fullest Main, the first bar where the most instruments start on beat 1."""
    full = max(chosen, key=lambda g: float(band.look[g["bars"]].mean(0).sum()))
    count = np.sum([np.isin(full["bars"], bar[place == 0]) for _, (bar, place, _) in band.tracks], axis=0) if band.tracks else np.zeros(1)
    return int(full["bars"][int(np.argmax(count))])


# ---- the intro and the ending ----------------------------------------------------------------------------------------------

def intros(band: Band, parts, home: tuple[int, bool], sure: np.ndarray, known: np.ndarray, main: int) -> dict[str, tuple[int, int]]:
    """{"Intro 1" to "Intro 3": (first bar, bar after the last)}: the bars without a voice that lead to a part with one, as a band plays them on a
    stage. known: how much each bar is the music of a Main (`as_main`). main: the first bar of Main A. An intro that the song does not have is the
    end of a part that leads to the next one (`way_in`)."""
    runs: list[list] = []                                       # the bars where the band plays alone, and what comes after them
    for (a, b, role), (_, _, after) in pairwise([*parts, (band.n, band.n, "")]):
        if role in ("intro", "solo"):
            if runs and runs[-1][1] == a:
                runs[-1][1:] = [b, after]
            else:
                runs.append([a, b, after])
    begin = runs[0] if runs and runs[0][0] == parts[0][0] else None                                    # the song begins with it
    hits = (band.drums > 0).sum((1, 2)) if band.drums is not None else np.zeros(band.n)
    for r in runs:                                              # nothing yet, or one note, or nothing for some beats: a listener hears a late start
        while r[0] < r[1] and ((band.empty[r[0]] and hits[r[0]] < band.meter) or (band.starts_late(r[0]) and r[1] - r[0] > 1)):
            r[0] += 1
    own = lambda r: known[max(r[0], r[1] - EDGE_BARS): r[1]].max(initial=0) >= 1                # bars that a Main has
    runs = sorted((r for r in runs if r[1] > r[0] and r[2] in ("verse", "chorus") and (r[1] - r[0] >= 4 or r[1] == main or r is begin)),
                  key=lambda r: (r is not begin or parts[0][2] != "intro", own(r), r[1] != main, not band.leads(r[1] - 1, main), r[2] != "verse",
                                 r[0]))
    for r in runs:                                              # no bar in which the style is silent: the player would lose the beat
        while r[1] - 1 > r[0] and band.silent[r[1] - 1]:
            r[1] -= 1
        r[0] = max([r[0], *(b + 1 for b in range(r[0], r[1] - 1) if band.silent[b])])
    part = lambda r, most: (max(r[0], r[1] - most), r[1])
    bars = EDGE_BARS if EDGE_BARS * band.bar_s <= INTRO_S else 4 if 4 * band.bar_s <= LONGEST_S else 2
    most = max(EDGE_BARS // 2, int(LONG_S / band.bar_s) // 4 * 4)
    if runs and own(runs[0]):                                   # a Main has these bars: only when the song has nothing better
        runs = [r for r in runs if not own(r)]
    first = part(runs[0], bars) if runs else way_in(band, parts, home, sure, known, main)
    if not first:
        return {}
    out, size = {"Intro 1": first}, first[1] - first[0]
    if runs and runs[0][1] - runs[0][0] > bars and most > bars:
        out["Intro 3"] = part(runs[0], min(most, 2 * EDGE_BARS))
    elif other := part(runs[1], bars) if len(runs) > 1 else way_in(band, parts, home, sure, known, main, first):
        out["Intro 3"] = other
    short = first if size >= 2 else out.get("Intro 3", first)                       # the last bars of the intro, or of the other start
    size = short[1] - short[0]
    if size > 1:
        out["Intro 2"] = (short[1] - (4 if size > 4 else 2 if size > 2 else 1), short[1])
    return out


def in_bars(notes: np.ndarray, beats: np.ndarray, lines) -> np.ndarray:
    """In which bars of the song a track has a note that starts there or goes on"""
    at, end = (np.interp(notes[:, i], beats, np.arange(len(beats))) for i in (0, 1))
    return np.array([np.any((at < b - 0.1) & (end > a + 0.1)) for a, b in pairwise(lines)])


def has(on: np.ndarray, s: dict) -> bool:
    """A section really has notes of a track: enough bars of a Main (as yamaha._steady), or an intro or an ending with it. on: `in_bars`"""
    part = on[s["bar"]: s["bar"] + s["bars"]]
    if s["name"].startswith("Main"):
        return bool(part.mean() >= 0.5)
    return s["name"].startswith(("Intro", "Ending")) and s["bars"] > 1 and bool(part.any())


def guests(band: Band, parts, sections: list[dict], opens: np.ndarray, main: int, hidden):
    """Changes Intro III and then Intro II: when the song has an instrument that no button plays, such as the brass of its interlude, they are the
    bars in which it plays (owner, 2026-12-29: "detected instruments turned off by default"). The player hears each instrument of the song. main: the
    first bar of Main A. hidden: tracks that play too little in the other buttons (yamaha._never)"""
    on = {t["id"]: in_bars(np.asarray(t["notes"], np.float64), band.beats, band.lines) for t, _ in band.tracks}
    size = 4 if 4 * band.bar_s <= LONGEST_S else 2
    first = {a for a, _, role in parts if role != "ending"}
    for name in ("Intro 3", "Intro 2"):
        lost = [(on[t["id"]], w) for (t, _), w in zip(band.tracks, band.weight)
                if not any(has(on[t["id"]], s) for s in sections if s.get("guest") or t["id"] not in {*hidden, *s.get("rest", ())})]
        best = (0.0, None)
        for at in range(band.n - size + 1) if lost else ():
            w = np.arange(at, at + size)
            if not band.whole[w].all() or band.empty[w[0]] or band.starts_late(at) or band.silent[w].any():
                continue
            here = sum(weight * float(x[w].mean()) for x, weight in lost if x[w].mean() >= GUEST)
            v = here * (1 + 0.1 * (opens[at] > 0) + 0.1 * (at + size in first) + 0.1 * band.leads(w[-1], main)) if here else 0.0
            if v > best[0]:
                best = v, at
        if best[1] is not None:
            sections[:] = sorted([*(s for s in sections if s["name"] != name), {"name": name, "bar": best[1], "bars": size, "guest": True}],
                                 key=lambda s: NAMES.index(s["name"]))


def as_main(like: np.ndarray, mains: set[int]) -> np.ndarray:
    """How much each bar is the music of a Main: 1 for the bars of the Mains, 0 for a bar with no more in common than two bars of a song have. like:
    `alike`; mains: the bars of all Mains"""
    out = 0.9 * np.clip((like[:, sorted(mains)].max(1) - COMMON) / (1 - COMMON), 0, 1)
    out[sorted(mains)] = 1.0
    return out


def leads_home(band: Band, at: int, home: tuple[int, bool]) -> float:
    """How well the bar before this one leads to the chord of the key, and this one has it."""
    here = next((c for c in band.chords[at] if c), None) if at < band.n else None
    before = next((c for c in reversed(band.chords[at - 1]) if c), None)
    up = band.lift[min(at, band.n - 1)]
    step = (before[0] - up - home[0]) % 12 if before else 0
    return (2.0 * (here is not None and (here[0] - up) % 12 == home[0]) - 0.7 * (before is not None and step == 0)
            + {7: 1.0, 5: 0.7, 10: 0.7, 2: 0.4}.get(step, 0.0))                          # V, IV, bVII and II lead home


def way_in(band: Band, parts, home: tuple[int, bool], sure: np.ndarray, known: np.ndarray, main: int, other=None) -> tuple[int, int] | None:
    """(first bar, bar after the last) of 4 bars, or 8 when the band plays alone, that lead to a part of the song. A band on a stage starts
    with the end of the chorus in the same way. known: how much each bar is the music of a Main (`as_main`). main: the first bar of Main A.
    other: the bars of the first intro."""
    first = {a: role for a, _, role in parts if role not in ("intro", "ending")}
    over = min((a for a, _, role in parts if role == "ending"), default=band.n)                       # a band does not start with its ending
    alone = lambda w: any(role in ("intro", "solo") and a <= w[0] and w[-1] < b for a, b, role in parts)
    loud, best = band.energy >= np.median(band.energy) - 10, (-99.0, None)
    usual = 4 if 4 * band.bar_s <= LONGEST_S else 2
    for at in range(usual, min(band.n, over + 1)):
        for size in (8, usual) if at >= 8 else (usual,):
            w = np.arange(at - size, at)
            if not band.whole[w].all() or band.empty[w[0]] or band.starts_late(w[0]) or band.silent[w].any() or (
                    size == 8 and (size * band.bar_s > INTRO_S or not alone(w))):
                continue
            v = leads_home(band, at, home) + 2.0 * float(loud[w].mean()) - 1.0 * (np.ptp(band.lift[w]) > 0) + 0.5 * float(sure[at - 1])
            v += {"verse": 2.5, "chorus": 2.0}.get(first[at], 1.5) if at in first else 0.0
            v += 0.7 * alone(w) + 0.3 * (size == 8) - AS_MAIN * float(known[w].mean())            # bars that no Main has
            v += 0.7 * band.leads(w[-1], main)
            v -= 3.0 * float(np.mean([other[0] <= b < other[1] for b in w])) if other else 0.0
            v -= 0.5 * float(np.clip(band.apart(w[: size // 2], w[size // 2:]) - 0.3, 0, 1))
            if v > best[0]:
                best = (v, (at - size, at))
    return best[1]


def ring_bars(bar_s: float) -> int:
    """How many bars the last chord of an ending rings."""
    return 1 if bar_s >= RING_S else 2


def final(band: Band, bar_s: float) -> tuple[int, int] | None:
    """(the bar where the last chord of the song sounds alone, the bar after it rang out). None: the song fades out, or stops with no such chord."""
    on = np.sum([np.bincount(bar, minlength=band.n) for _, (bar, _, _) in band.tracks], 0) if band.tracks else np.zeros(band.n)
    if not on.any():
        return None
    usual, last = float(np.median(on[on > 0])), int(np.flatnonzero(on)[-1])
    # a last note that rings, or a wrong one in the silence after the song
    while last > 1 and on[last] < SPARSE * usual:
        last = int(np.flatnonzero(on[:last])[-1])
    if last < 2 or max(band.energy[last - 1: last + 1]) < np.median(band.energy) - FADED:
        return None
    late = max(int(place[bar == last].max(initial=0)) for _, (bar, place, _) in band.tracks)
    home = last if late < SLOTS else last + 1                                      # on beat 1, or before the bar line
    here = (band.plays >= RINGS).sum(0)
    if home >= band.n or here[home] < RINGS * here[home - 1]:
        return None
    end = min(band.n, home + ring_bars(bar_s))
    while end - 1 > home and (not band.plays[:, end - 1].any() or band.energy[end - 1] < np.median(band.energy) - 40):               # silence
        end -= 1
    return home, end


def real_endings(band: Band, home: int, end: int, opens: np.ndarray, bar_s: float, before) -> dict[str, tuple[int, int]]:
    """{"Ending 1" to "Ending 3": (first bar, how many)}: the last bars of the song, each from the start of a phrase. home, end: `final`. No Ending 2
    when the song gets slower and nearly stops before its last chord: one bar of it is no ending. before: the bars of each Main"""
    near = 4 if 4 * bar_s <= LEAD_S else 2
    out, after = {}, home - 1
    # not too long, and after the last bar in which the style is silent. Ending 1 leaves a bar for Ending 3, which starts before it
    low = max([0, min(end - int(LONG_S / bar_s), home - 3), *(b + 1 for b in range(home) if band.silent[b])])
    if band.count[home - 1] >= QUIET * np.median(band.count[band.count > 0]):
        start = max([home - 1] + [home - 2] * (home - 2 >= low), key=lambda a: LEADS * band.follows(a, before) - SHORTER * (home - 1 - a))
        out["Ending 2"] = (start, end - start)
    for name, lead in (("Ending 1", near), ("Ending 3", 2 * near)):
        starts = range(max(low + (name == "Ending 1"), home - lead - (4 if lead > 2 else 1)), min(after, home - max(1, lead - 2)))
        if starts:
            after = max(starts, key=lambda a: (opens[a] - 0.6 * abs(home - a - lead) + 2 * LEADS * band.follows(a, before), a))
            out[name] = (after, end - after)
    return out


def ending(band: Band, parts, home: tuple[int, bool], bar_s: float, before, times: int = 1) -> tuple[int, int]:
    """The bars of the ending: (first bar, how many). Its last chord is the chord of the key, on beat 1 of the bar where `ring_bars` start, and up
    to 4 bars of the song lead to it: the best way to this chord in the last parts of the song. before: the bars of each
    Main. times: 2 for a way that is two times as long."""
    ring, longest = ring_bars(bar_s), (4 if 4 * bar_s <= LEAD_S else 2) * times
    if band.n <= ring + 1:
        return 0, band.n
    loud = band.energy >= np.median(band.energy) - 10
    first = next((a for a, _, role in parts if role == "ending"), parts[-1][0])
    last = parts[-1][1]
    plays = np.flatnonzero(~band.empty)
    end = min(band.n - ring, int(plays[-1]) + 1 if len(plays) else band.n)
    best = (-99.0, max(0, end - longest), end)
    for at in range(2, band.n - ring + 1):
        if band.empty[at - 1]:                                   # nobody leads to a last chord there
            continue
        most = min(longest, at)
        lead = max(range(max(min(2, most), most - 1), most + 1),
                   key=lambda n, at=at: LEADS * band.follows(at - n, before) - SHORTER * (longest - n))
        w = np.arange(at - lead, at)
        v = leads_home(band, at, home) - SHORTER * (longest - lead)
        v += 2.0 * float(loud[w].mean()) + 0.5 * float(band.whole[w].all()) - 1.0 * (np.ptp(band.lift[w]) > 0)
        v += 1.0 * (at > first) + 0.5 * (at >= last) - 0.04 * abs(last - at) - 0.3 * ((at - first) % 4 > 0)
        v -= 0.3 * float(np.clip(band.apart(w[:1], w) - 0.3, 0, 1)) + 5.0 * float(band.silent[w].any())
        v += LEADS * band.follows(int(w[0]), before)
        if v > best[0]:
            best = (v, at - lead, at)
    return best[1], best[2] - best[1] + ring


# ---- the notes of a fill and of the last chord --------------------------------------------------------------------------------

FAST = 0.4                     # s: a beat of a fast song
FADE = 24                      # the last value of the expression (controller 11) in the last chord: 29 dB softer
LOOSE = 0.03                   # beats between the strings of the last chord of a guitar
PLUCKED = ("nylon", "steel", "clean", "drive")
QUIET = 0.35                   # a bar with less than this part of the notes (or drum hits) of the bars around it is a break


def is_kit(drums: np.ndarray) -> bool:
    """A drum kit, and not only a tambourine, a shaker or hand claps"""
    return bool(np.isin(drums[:, 2], [k for k in KICKS + SNARES + TOMS if k != CLAP]).any())


def _hits(notes: np.ndarray, beats: float) -> np.ndarray:
    """(places, kinds of drum): the hits in this many beats."""
    out = np.zeros((int(beats * SLOTS), 4))
    x = notes[notes[:, 0] < beats - 0.1]
    kind = np.select([np.isin(x[:, 2], k) for k in KINDS], range(4), CYMBAL)
    out[np.clip(np.round(x[:, 0] * SLOTS).astype(int), 0, len(out) - 1), kind] = np.asarray(HIT)[kind]
    return out


def fill_in(main: np.ndarray, meter: int, places, beat_s: float) -> np.ndarray:
    """The drums of a fill that the note writer missed (hole), and of a break (stop): rows (start, end in beats, key, velocity). The Main plays on,
    with a short fill on the last beat. main: the drums of the Main; places: where notes start in a beat (yamaha.rhythm); beat_s: s. A Main without
    drums has a fill without drums."""
    if not len(main):
        return main
    if not is_kit(main):                                         # a tambourine goes on
        last = np.floor(main[-1, 0] / meter) * meter
        return main[main[:, 0] >= last - 1e-6] - [last, last, 0, 0]
    bars = max(1, int(np.ceil(main[:, 0].max() / meter + 1e-6)))
    each = [main[(main[:, 0] >= b * meter - 1e-6) & (main[:, 0] < (b + 1) * meter - 1e-6)] - [b * meter, b * meter, 0, 0] for b in range(bars)]
    grid = np.array([_hits(x, meter) for x in each])
    usual = np.median(grid, 0) if bars > 2 else grid.mean(0)
    typical = each[int(np.argmin(np.abs(grid - usual).sum((1, 2))))]
    if not len(typical):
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


def stop(band: dict[str, np.ndarray], drums: dict[str, np.ndarray], meter: int, beat_s: float, rings=()) -> dict[str, np.ndarray]:
    """A break: the band plays beat 1 (2 beats in a fast song) and stops; the drums (fill_in) go on. In 53 of 57 real
    styles the drums go on, and in 34 the band has at most a tenth of its notes in the second half of the bar. Without drums, the band comes back on
    the last beat. rings: the parts (guitars, pianos) whose last stroke rings through the bar: a sudden silence sounds like a fault."""
    until = 2 if beat_s < FAST and meter > 2 else 1
    out = {}
    for part, x in band.items():
        x = x[(x[:, 0] < until - 0.1) | ((x[:, 0] >= meter - 1.02) & (not drums))]
        x[:, 1] = np.where(x[:, 0] < until - 0.1, meter if part in rings else np.minimum(x[:, 1], until), x[:, 1])
        if len(x):
            out[part] = x
    return {**out, **drums}


def lead_in(notes: dict[str, np.ndarray], drums: dict[str, np.ndarray], beats: int, meter: int, beat_s: float) -> dict[str, np.ndarray]:
    """An intro or a break of the song that stops more than HOLE beats before its end: the drummer leads into the next part with the last beat of a
    short fill, as on a stage. drums: one bar with this fill (fill_in), {} when nobody plays the drums."""
    if not is_kit(np.concatenate([*drums.values(), np.zeros((0, 4))])):
        return notes
    stops, out = max((float(x[:, 1].max()) for x in notes.values() if len(x)), default=0.0), dict(notes)
    if beats - stops <= HOLE:
        return notes
    first = max(meter - (2 if beat_s < FAST and meter > 2 else 1) - 0.05, stops - (beats - meter))
    for part, x in drums.items():
        x = x[x[:, 0] >= first] + [beats - meter, beats - meter, 0, 0]
        if len(x):
            out[part] = np.concatenate([out.get(part, np.zeros((0, 4))), x])
    return out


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

def joined(parts: list[tuple[int, int, str]]) -> list[tuple[int, int, str]]:
    """The parts of the song, and each one that is too short for a Main goes with its neighbour of the same kind. A song that is cut into pieces of
    two bars would else have one Main."""
    out: list[tuple[int, int, str]] = []
    for a, b, role in parts:
        if out and out[-1][1] == a and out[-1][2] == role and min(out[-1][1] - out[-1][0], b - a) < SHORTEST:
            out[-1] = (out[-1][0], b, role)
        else:
            out.append((a, b, role))
    return out


def choose(raw: dict, silent=(), mains: list[dict] | None = None, hidden=()) -> dict:
    """-> {"sections": [{"name", "bar", "bars"}], "phrases": [[first bar, bar after the last, the letter of its Main (or "intro" or "ending"), role,
    its best bars: the first and how many, the bar of its fill]], "roles": {Main: role}, "looks": {Main: a word}, "final": `final`, "stop": the bar of
    a break that the song does not have (else -1), "pieces": the bars that can be a Main [{"role", "part" (which one of the song), "leads" ({the
    first bar of a piece: how well it comes after this one, 0 to 1}), "begins" (it comes after Intro I as in the song), "bar", "bars",
    "good", "usual"}]}. A fill has "plays": the bar of its Main that the band plays in it. silent: bars that no button can use
    (`Band`). mains: these Mains and no others, from the quietest to the fullest: [{"role", "bar", "bars", "rest", "kit"}]
    (steps.ladder). hidden: `guests`."""
    band = Band(raw, silent)
    cut = [(int(p[0]), min(int(p[1]), band.n), p[3]) for p in raw["phrases"] if p[0] < band.n]
    parts = [(a, b, role) for x, y, role in cut for a, b in ([(x, y)] if role in ("intro", "ending") else split(band, x, y))]
    inside = joined([p for p in parts if p[2] not in ("intro", "ending")])
    body = [p for p in inside if p[1] - p[0] >= SHORTEST] or inside or [max(parts, key=lambda p: p[1] - p[0])]
    body = [(a, b, role if role in ORDER else "verse") for a, b, role in body]
    odd, opens = oddness(band, parts), phrase_starts(cut, band.n)
    sure, like, joins = fills(band, odd, parts), alike(band), alike(band, True)
    if mains:
        chosen, others = [{**g, "bars": np.arange(g["bar"], g["bar"] + g["bars"])} for g in mains], []
        in_song(band, body, chosen)
    else:
        chosen, others = pick(band, body, sure, odd, like, joins, opens)
        in_song(band, body, chosen)
        chosen.sort(key=lambda g: float(band.look[g["bars"]].mean(0).sum()) + FULLER.get(g["role"], 0.0))
    out, taken, plays = [], set(), {}
    repeats, before = {int(b) for g in chosen for b in g["bars"]}, [g["bars"] for g in chosen]
    for name, g in zip(MAINS, chosen):
        out.append((name, int(g["bars"][0]), len(g["bars"])))
        f = fill(band, g, sure, opens, taken)
        taken.add(f)
        out.append(("Fill " + name[-1], f, 1))
        plays["Fill " + name[-1]] = max(g["bars"].tolist(), key=lambda b, g=g: (
            2 * band.leads(b, g["bars"][0]) + band.follows(b, before) + LAST * (b == g["bars"][-1])))
    real = pause(band, [(a, b) for a, b, _ in body], taken | repeats, before)
    stops = together(band, chosen) if real is None else -1
    out.append(("Break", stops if real is None else real, 1))
    home, bar_s = tonic(raw), band.bar_s
    out += [(name, a, b - a) for name, (a, b) in intros(band, parts, home, sure, as_main(like, repeats), int(chosen[0]["bars"][0])).items()]
    last = final(band, bar_s)
    end, long = ending(band, parts, home, bar_s, before), ending(band, parts, home, bar_s, before, 2)
    short = min(end[1], min(end[1], ring_bars(bar_s)) + 1)
    ends = {"Ending 1": end, "Ending 2": (end[0] + end[1] - short, short), **({"Ending 3": long} if long[1] > end[1] else {})}
    if last and last[0] >= 1:
        ends |= real_endings(band, *last, opens, bar_s, before)
    out += [(name, *x) for name, x in ends.items()]
    phrases = []
    for a, b, role in parts:
        _, at, size = max(windows(band, [(a, b)], sure, odd, like, joins, opens), default=(0.0, a, min(b - a, 4)))
        if role in ("intro", "ending"):
            tag = role
        else:                                                  # the Main that comes from here, else the one with this name whose band is most alike
            here = [i for i, g in enumerate(chosen) if a <= g["bars"][0] < b]
            same = here or [i for i, g in enumerate(chosen) if g["role"] == role or {g["role"], role} == {"verse", "lift"}] or range(len(chosen))
            tag = MAINS[min(same, key=lambda i: (band.apart(slice(a, b), chosen[i]["bars"]), -i))][-1]
        phrases.append([a, b, tag, role, int(at), int(size), fill(band, {"bars": np.arange(at, at + size), "spans": [(a, b)]}, sure, opens)])
    known = len({p[3] for p in raw["phrases"]} - {"intro", "ending", "verse"}) > 0
    sections = [dict(zip(("name", "bar", "bars"), x)) for x in sorted(out, key=lambda x: NAMES.index(x[0]))]
    for name, g in zip(MAINS, chosen):
        next(s for s in sections if s["name"] == name).update({k: g[k] for k in ("rest", "kit") if k in g})
    guests(band, parts, sections, opens, int(chosen[0]["bars"][0]), hidden)
    first = {b for a, z, role in parts if role == "intro" for b in range(a, z)}
    for s in sections:                                          # these bars are no intro in the song: the band comes in one after the other
        if s["name"].startswith("Intro") and not s.get("guest") and np.mean([b in first for b in range(s["bar"], s["bar"] + s["bars"])]) < 0.5:
            s["grows"] = GROWS
    for name, b in plays.items():
        next(s for s in sections if s["name"] == name)["plays"] = int(b)
    every, intro = (*chosen, *others), next((s for s in sections if s["name"] == "Intro 1"), None)
    begins = lambda g: not intro or band.leads(intro["bar"] + intro["bars"] - 1, g["bars"][0])
    pieces = [{"role": g["role"], "part": g["part"], "leads": {int(h["bars"][0]): band.follows(h["bars"][0], [g["bars"]]) for h in every},
               "begins": begins(g), "bar": int(g["bars"][0]), "bars": len(g["bars"]), "good": float(g["good"]),
               "usual": n < len(chosen)} for n, g in enumerate(every)] if not mains else []
    return {"sections": sections, "pieces": pieces, "phrases": phrases,
            "roles": {name: g["role"] for name, g in zip(MAINS, chosen)} if known else {}, "looks": looks(band, chosen) if known else {},
            "final": list(last) if last else None, "stop": stops}


def tonic(raw: dict, shift: int = 0) -> tuple[int, bool]:
    """(root, minor) of the chord of the key. shift: semitones up from the key of the song."""
    minor = raw["key"]["mode"] == "minor"
    return (7 * raw["key"]["fifths"] + (9 if minor else 0) + shift) % 12, minor
