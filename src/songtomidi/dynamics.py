"""How loud the music really is: the fade-out at the end of a song, note velocities from the real level of each track,
and the last notes of a part that ring on after the note writer stopped them.

* A fade-out turns the whole mix down at the end. The note writer misses quiet notes, so a song that fades out lost its
  last bars. `find_fade` finds the fade in the song, and `Fade.lift` turns each track up again by the same amount
  before the note writer listens to it, so the notes of the fade are written like all other notes.
* A velocity sets only the start of a note: a chord held through the fade stayed at full level and then stopped
  suddenly. So the fade goes into the MIDI file as an expression curve (controller 11) on each pitched track
  (`expression`), which also turns down the notes that are held. Drum hits are short: their velocities go down with
  the fade instead (`drum_velocities`).
* The note writer's velocity is how sure it is of a note, not how loud the note is. `velocities` gives each pitched
  note the level of its track just after the note starts, as a MIDI velocity: 100 at the track's loud parts (its 95th
  percentile), 10 at 40 dB less (the common velocity curve: level = (velocity / 127) ** 2). A quiet verse and
  a loud chorus are heard in the MIDI file. In a fade, the level before the fade counts (the expression curve makes
  the fade), so that the fade is not made twice.
* `ring_out` lets the last notes of a part sound as long as the track still holds their pitch (a last chord that
  rings for a few seconds). `strings_ring` does it for a guitar before each rest.
"""
from __future__ import annotations

import functools
import logging
from dataclasses import dataclass

import numpy as np

from .audio import PIECE_S, PitchLevels, piece_rms

log = logging.getLogger("songtomidi")

SILENT_DB = 70.0        # a piece this far below the loud parts (95th percentile) is silence: it is never turned up

FADE_SMOOTH_S = 1.0     # the level curve for the fade is the median over this time
FADE_BEFORE_S = (40.0, 8.0)   # the song's own level: the median from 40 s to 8 s before the end of the sound
FADE_NEAR_DB = 3.0      # the fade starts where the level was last this close to the song's own level
FADE_MIN_DB = 12.0      # a fade-out falls by this much at least...
FADE_MIN_S = 3.0        # ... over this many seconds at least...
FADE_MAX_S = 30.0       # ... and at most
FADE_STEP_DB = 0.3      # ... and by this much in each second (one second may fall less): a fade, not a quiet last part
FADE_SHARE_DB = 12.0    # a track whose share of the mix falls this much in the fade stopped playing: it is not turned up
FADE_MAX_LIFT_DB = 40.0  # a track is turned up by this much at most

VEL_LOUD = 100          # the velocity at a track's loud parts (its 95th percentile); louder notes go up to 127
VEL_RANGE_DB = 40.0     # this many dB less is a velocity 10 times smaller (velocity = 100 * 10 ** (dB / 40))
VEL_ATTACK_S = 0.12     # the level of a note: the loudest piece from its start to this much after it

RING_LAST_S = 0.3       # the last notes of a part: they end this close to the part's last note end
RING_STEP_S = 0.1       # the pitch is measured in this step after the note's end...
RING_DROP_DB = 30.0     # ... while it is less than this much below its level at the start of the note
RING_MAX_S = 10.0       # a note rings on by this much at most
REST_S = 0.12           # a guitar that has no note for so long rests: its strings can still ring (strings_ring) ...
DAMPED_DB = 12.0        # ... until they are so much softer than at the written end of the note ...
REST_MAX_S = 1.5        # ... and for so long at most: another instrument can play the same pitch


@functools.lru_cache(16)                       # the fade-out and the velocities need the same files
def piece_levels(path: str) -> np.ndarray:
    """The RMS level of each PIECE_S piece of the file, all channels together. The file is read in blocks, so a long song
    does not fill the memory."""
    import soundfile as sf

    with sf.SoundFile(path) as f:
        step = max(1, int(round(PIECE_S * f.samplerate)))
        out = [np.zeros(0)]
        for block in f.blocks(blocksize=step * 400, dtype="float32", always_2d=True):
            x = block.mean(axis=1)
            out.append(piece_rms(x, step))
            rest = x[len(out[-1]) * step:]                # the last piece of the file is shorter
            if len(rest):
                out.append(piece_rms(rest, len(rest)))
    return np.concatenate(out)


def _db(x: np.ndarray) -> np.ndarray:
    return 20 * np.log10(np.maximum(np.asarray(x, np.float64), 1e-10))


def _loud(levels: np.ndarray) -> float:
    """The level of the loud parts: the 95th percentile of the pieces with sound (silence does not count)."""
    if not len(levels) or levels.max() <= 0:
        return 0.0
    sound = levels[levels > levels.max() * 10 ** (-60 / 20)]
    return float(np.percentile(sound, 95))


# ---- the fade-out ----------------------------------------------------------------------------------------------------

@dataclass
class Fade:
    start: float            # s: the fade starts...
    end: float              # ... and the sound ends
    times: np.ndarray       # s: the middle of each piece of the fade
    lift_db: np.ndarray     # dB: how much each piece is turned up for the note writer (FADE_MAX_LIFT_DB at most)
    fall_db: np.ndarray     # dB: how far each piece is under the song's own level (the fade itself)
    before: tuple[float, float]   # s: the part of the song before the fade that shows how loud it is
    song_db: np.ndarray     # dB: the song's level (next to its loud parts) in each piece from before[0] to the end

    def gain_at(self, t: np.ndarray) -> np.ndarray:
        """-> the lift (dB) at the times t; 0 outside the fade."""
        return self._at(t, self.lift_db)

    def fall_at(self, t: np.ndarray) -> np.ndarray:
        """-> how far the fade has turned the song down (dB) at the times t: 0 before the fade, its last value after."""
        t = np.asarray(t, np.float64)
        return np.where(t > self.end, self.fall_db[-1], self._at(t, self.fall_db))

    def _at(self, t, values) -> np.ndarray:
        t = np.asarray(t, np.float64)
        return np.where((t < self.start) | (t > self.end + PIECE_S), 0.0, np.interp(t, self.times, values))

    def plays_on(self, x: np.ndarray, rate: int) -> bool:
        """True when this track (x, one track of the song) still has its usual share of the mix in the fade: it fades
        with the song. A track whose instrument stopped before the end holds only what leaked in: it is not turned
        up, or the note writer would hear notes in that leak."""
        step = max(1, int(round(PIECE_S * rate)))
        a = int(round(self.before[0] / PIECE_S))
        n = len(self.song_db)
        track = _db(piece_rms(x[a * step: (a + n) * step], step))
        m = len(track)
        if m < 2:
            return False
        share = track - self.song_db[:m]
        song = self.song_db[:m] > -SILENT_DB
        k0 = int(round((self.before[1] - self.before[0]) / PIECE_S))
        k1 = int(round((self.start - self.before[0]) / PIECE_S))
        k2 = k1 + max(1, int(0.7 * len(self.times)))
        usual = share[:k0][song[:k0]]
        fading = share[k1:k2][song[k1:k2]]
        if not len(usual) or not len(fading):
            return False
        return float(np.median(fading)) >= float(np.median(usual)) - FADE_SHARE_DB

    def lift(self, x: np.ndarray, rate: int) -> np.ndarray:
        """x (one track of this song) with the fade turned up again; x itself when this track does not play on. No
        piece gets louder than the track's own loud parts (a track that did not fade must not be turned up into
        clipping)."""
        a, b = int(self.start * rate), min(len(x), int((self.end + PIECE_S) * rate) + 1)
        if b <= a or not self.plays_on(x, rate):
            return x
        step = max(1, int(round(PIECE_S * rate)))
        pieces = piece_rms(x, step)
        room = _db(_loud(pieces)) - _db(pieces)                 # dB up to the track's loud parts, per piece
        t = np.arange(a, b) / rate
        gain = np.minimum(self.gain_at(t), np.maximum(0.0, room[np.minimum(np.arange(a, b) // step, len(room) - 1)]))
        y = np.array(x, dtype=np.float32, copy=True)
        y[a:b] *= (10 ** (gain / 20)).astype(np.float32)
        return y


def mix_levels(paths: list[str]) -> np.ndarray:
    """The piece levels of several tracks played together (their powers added). The instruments without the voice
    show a fade-out better than the song: when the singer stops before the end, the song gets quieter, but that is not
    the fade."""
    total = None
    for path in paths:
        lv = piece_levels(path) ** 2
        if total is None:
            total = lv
        else:
            n = max(len(total), len(lv))
            total = np.pad(total, (0, n - len(total))) + np.pad(lv, (0, n - len(lv)))
    return np.sqrt(total) if total is not None else np.zeros(0)


def find_fade(levels: np.ndarray) -> Fade | None:
    """A fade-out at the end of the song, from the piece levels (piece_levels, mix_levels) of the song or of its
    instruments, or None. A fade goes down
    steadily: by 12 dB or more, over 3 to 30 s, and by FADE_STEP_DB or more in each second. An ending where the
    instruments stop one by one, or a quiet last part, is not a fade: its level stays the same for a time."""
    levels = np.asarray(levels, np.float64)
    loud = _loud(levels)
    if loud <= 0:
        return None
    db = _db(levels) - _db(loud)
    sound = np.flatnonzero(db > -SILENT_DB)
    if not len(sound):
        return None
    end = int(sound[-1])
    lo, hi = (end - int(round(s / PIECE_S)) for s in FADE_BEFORE_S)
    if lo < 0 or hi <= lo:
        return None
    w = max(1, int(round(FADE_SMOOTH_S / PIECE_S)))
    smooth = np.array([np.median(db[max(0, i - w // 2): i + w // 2 + 1]) for i in range(lo, end + 1)])
    own = float(np.median(smooth[: hi - lo]))
    near = np.flatnonzero(smooth >= own - FADE_NEAR_DB)
    if not len(near):
        return None
    start = lo + int(near[-1])
    length = (end - start) * PIECE_S
    drop = own - float(smooth[-1])
    if not (FADE_MIN_S <= length <= FADE_MAX_S) or drop < FADE_MIN_DB:
        return None
    second = int(round(1.0 / PIECE_S))
    steps = -np.diff(smooth[start - lo:: second])
    if not len(steps) or int(np.sum(steps < FADE_STEP_DB)) > 1:
        return None
    fall = np.maximum(own - smooth[start - lo:], 0.0)
    fall = np.maximum.accumulate(fall)                 # a fade only goes down: a loud note in it is not a fade-in
    lift = np.minimum(fall, FADE_MAX_LIFT_DB)
    times = (np.arange(start, end + 1) + 0.5) * PIECE_S
    log.info("fade-out from %.1f s to %.1f s: %.0f dB down", start * PIECE_S, (end + 1) * PIECE_S, drop)
    return Fade(start * PIECE_S, (end + 1) * PIECE_S, times, lift, fall, (lo * PIECE_S, hi * PIECE_S),
                db[lo: end + 1].copy())


def played(fade: Fade | None, parts) -> Fade | None:
    """The fade, when the band plays in it. No note starts in it: it is the last chord that rings out, and not a fade-out (The Boxer).
    parts: arrays of notes."""
    if fade is None or any(((n[:, 0] > fade.start + FADE_SMOOTH_S / 2) & (n[:, 0] < fade.end)).any() for n in parts if len(n)):
        return fade
    log.info("no fade-out: no note starts in it")
    return None


# ---- velocities ------------------------------------------------------------------------------------------------------

def velocities(notes: np.ndarray, levels: np.ndarray, fade: Fade | None = None) -> np.ndarray:
    """-> a MIDI velocity (1–127) for each note (onset s, offset s, pitch, ...): the level of the track (its piece
    levels) just after the note starts, next to the track's loud parts. In a fade, the fade is taken out again: the
    expression curve makes it."""
    notes = np.asarray(notes, np.float64).reshape(-1, 4)
    levels = np.asarray(levels, np.float64)
    loud = _loud(levels)
    if not len(notes) or loud <= 0:
        return notes[:, 3].copy()
    first = np.clip((notes[:, 0] / PIECE_S).astype(int), 0, len(levels) - 1)
    span = max(1, int(round(VEL_ATTACK_S / PIECE_S)))
    at = np.array([levels[i: i + span + 1].max() for i in first])
    db = _db(at) - _db(loud)
    if fade is not None:
        db = db + fade.fall_at(notes[:, 0])
    return np.clip(np.round(VEL_LOUD * 10 ** (db / VEL_RANGE_DB)), 1, 127)


def drum_velocities(notes: np.ndarray, fade: Fade | None) -> np.ndarray:
    """Drum hits keep the drum writer's velocity (it measures how hard a drum is hit), but in a fade-out the drums were
    turned up for the note writer: the velocity goes down by the same amount again."""
    notes = np.asarray(notes, np.float64).reshape(-1, 4)
    if fade is None or not len(notes):
        return notes[:, 3].copy()
    return np.clip(np.round(notes[:, 3] * 10 ** (-fade.fall_at(notes[:, 0]) / VEL_RANGE_DB)), 1, 127)


def expression(fade: Fade | None) -> list[tuple[float, int]]:
    """-> [(time s, controller 11 value)]: the fade-out as an expression curve (full at the start of the file, then the
    fade, value = 127 * 10 ** (-dB / 40), the curve of the velocities). [] without a fade."""
    if fade is None:
        return []
    out = [(0.0, 127)]
    for t in np.arange(fade.start, fade.end + 0.1, 0.1):
        value = int(np.clip(round(127 * 10 ** (-float(fade.fall_at(t)) / VEL_RANGE_DB)), 0, 127))
        if value != out[-1][1]:
            out.append((round(float(t), 3), value))
    return out


# ---- the last notes ring on ------------------------------------------------------------------------------------------

def ring_out(notes: np.ndarray, level, until: float) -> tuple[np.ndarray, int]:
    """The last notes of a part (they end within RING_LAST_S of its last note end) go on while the track still holds
    their pitch: until it is RING_DROP_DB under its level at the note's start, RING_MAX_S at most, and never past
    `until` (the end of the song). level(time, pitch) -> how loud the pitch is just after that time, or None.
    -> (notes, how many notes are longer now)."""
    notes = np.asarray(notes, np.float64).reshape(-1, 4).copy()
    if not len(notes):
        return notes, 0
    longer = 0
    for i in np.flatnonzero(notes[:, 1] >= notes[:, 1].max() - RING_LAST_S):
        on, off, pitch = notes[i, 0], notes[i, 1], int(notes[i, 2])
        start = level(on, pitch)
        later = notes[(notes[:, 2] == pitch) & (notes[:, 0] > on), 0]
        end = _holds(level, off, pitch, start * 10 ** (-RING_DROP_DB / 20), min(until, off + RING_MAX_S, *later)) if start else off
        longer += end > off
        notes[i, 1] = end
    return notes, longer


def _holds(level, off: float, pitch: int, floor: float, stop: float) -> float:
    """Until when a track holds a pitch after `off`: it is louder than `floor`, and `stop` is not there yet"""
    t = off
    while t + RING_STEP_S <= stop:
        now = level(t, pitch)
        if now is None or now < floor:
            break
        t += RING_STEP_S
    return t


def strings_ring(notes: np.ndarray, level) -> tuple[np.ndarray, int]:
    """The strings of a guitar before a rest: they go on while the recording holds their pitch, until the guitar plays again. The note writer
    often stops them too soon, and the guitar was cut off in the middle of its sound (owner, 2026-12-28: "why do guitars cut off randomly"). A
    player who damps the strings has a real rest: the pitch falls at once there. level: as in ring_out. -> (notes, how many are longer now)"""
    notes = np.asarray(notes, np.float64).reshape(-1, 4).copy()
    starts, ends = np.sort(notes[:, 0]), notes[:, 1].copy()
    longer = 0
    for i, (on, off, pitch, _) in enumerate(notes):
        after = starts[np.searchsorted(starts, off - RING_STEP_S / 2):]
        rest = (after[0] if len(after) else off) - off
        if rest < REST_S or ((notes[:, 0] < off) & (ends > off + REST_S)).any():      # it plays on by itself
            continue
        now = level(max(on, off - RING_STEP_S), int(pitch))
        end = _holds(level, off, int(pitch), now * 10 ** (-DAMPED_DB / 20), min(after[0], off + REST_MAX_S)) if now else off
        longer += end > off
        notes[i, 1] = end
    return notes, longer


def ring_again(raw: dict, sounds: dict[str, str], midi, shift: float) -> dict:
    """A song of an older version: its guitars ring as strings_ring does it now, with the sound that the history keeps, so the user does not have to
    convert the song again. raw: yamaha.prepare; sounds: {"" or "left" or "right": the file with this guitar}; midi: its MIDI file (a
    pretty_midi.PrettyMIDI, which is changed), whose notes are `shift` seconds later. -> raw with the new notes"""
    side = lambda t: "" if t["pan"] == 64 else "left" if t["pan"] < 64 else "right"
    guitars = {t["name"]: side(t) for t in raw["tracks"] if t["stem"] == "guitar" and 24 <= t["program"] < 32 and t["notes"]}
    levels = PitchLevels({("guitar", k): path for k, path in sounds.items()})
    try:
        level = lambda name, late: lambda at, pitch: levels("guitar", guitars[name], at - late, pitch)
        for ins in (i for i in midi.instruments if i.name in guitars):
            rows = strings_ring(np.array([(n.start, n.end, n.pitch, n.velocity) for n in ins.notes]), level(ins.name, shift))[0]
            for note, end in zip(ins.notes, rows[:, 1]):
                note.end = float(end)
        return {**raw, "tracks": [{**t, "notes": np.round(strings_ring(t["notes"], level(t["name"], 0.0))[0], 4).tolist()} if t["name"] in guitars
                                  else t for t in raw["tracks"]]}
    finally:
        levels.close()
