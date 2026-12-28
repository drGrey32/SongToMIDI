"""The style file (.sty) of a Yamaha keyboard, in the format SFF. The keyboard opens it from a USB flash drive, with no other app.

The file is a MIDI file of one track, and one more block (CASM) that says how the keyboard changes the notes for the chord that the player
holds. The facts come from the Reference Manual of the PSR-SX720 (pages 20 to 32), and from the structure of 58 style files of Yamaha
keyboards (EXPERTS, "The style file").

The player gives the chords, as in each style: a Main, a fill or a break plays the chord that the player holds. So each bar is written over the
chord C, and the keyboard moves it. When the player plays the chords of the song, the notes of the song come back. When the player holds another
chord, or one chord all the time, each instrument stays about where it is and does not jump an octave from bar to bar (`_high_key`). Each part has
two versions, one for major chords and one for minor chords, as the intros of Yamaha's styles have. An intro and an ending have their own chords: the
player holds one chord, the first chord of the key.

SongToMIDI has no connection with Yamaha.
"""
from __future__ import annotations

import io
import struct

import numpy as np

from .bends import RANGE
from .variations import FADE, NAMES, tonic
from .yamaha import DRUM_PARTS, PARTS, _ascii, _beat_s, _levelled, _track, check, fading, held_chords, one_by_one, place_of

PPQ = 1920
SET_UP = 4 * PPQ               # the bar "SInt" with the sounds: four quarter notes in each real file, also in 3/4
HIGH_KEY = 6                   # a chord from C to F sharp moves the notes up, one from G to B moves them down: for an intro and an ending
AWAY = 0.3                     # how much the usual pitch of an instrument counts next to an even line (_high_key)
BESIDE = 1.0                   # ... and a semitone from one Main to the next one, over the same chord
SHORT = 0.25                   # beats: the rest of a note that sounds less than this after a chord change is not played again
MARKERS = {**{f"{kind} {i + 1}": f"{kind} {x}" for kind in ("Intro", "Ending") for i, x in enumerate("ABC")},
           **{f"Main {x}": f"Main {x}" for x in "ABCD"}, **{f"Fill {x}": f"Fill In {x}{x}" for x in "ABCD"}, "Break": "Fill In BA"}
ORDER = sorted(NAMES, key=lambda n: ("Main", "Fill", "Intro", "Ending", "Break").index(n.split()[0]))      # the order in Yamaha's files
REVERB = {"Rhy1": 24, "Rhy2": 24, "Bass": 6}                    # the reverb of a part; the other parts 40, the usual value of XG
# Which chords a channel plays, one bit for each of the 34 types: all, the major ones (also 7 and sus4), the minor ones (also dim). A drum
# channel has one more bit: it also plays when no chord is held
ALL, MAJOR, MINOR = bytes.fromhex("03ffffffff"), bytes.fromhex("03fff800ff"), bytes.fromhex("000007ff00")
DRUMS = bytes.fromhex("07ffffffff")
TRANSPOSE, FIXED = 0, 1        # "Root Trans" and "Root Fixed"
MAJ, MIN, MAJ7 = 0, 8, 2       # the number of a chord type in the file
BEND_RANGE = ((101, 0), (100, 0), (6, int(RANGE)))              # controllers: a pitch bend moves a part by up to 2 semitones


def file_name(song: str) -> str:
    """The name of the file, from the name of the MIDI file: simple letters only, and short: a name on the keyboard has
    50 characters at most (manual, page 122)."""
    return (_ascii(song)[:46].strip() or "Song") + ".sty"


def _chunk(name: bytes, data: bytes) -> bytes:
    return name + struct.pack(">I", len(data)) + data


def _channel(source: int, name: str, to: int, chords: bytes, kind: int, rule: int, high: int = HIGH_KEY) -> bytes:
    """One channel of a section: all 12 notes sound, "Bypass" (a chord moves the notes and does not change them), notes 0 to 127, and
    a note that sounds while the chord changes goes to its new pitch."""
    rules = bytes([0, kind, rule, 0, high, 0, 127, 1, 0])
    return (_chunk(b"Ctab", bytes([source]) + name.ljust(8).encode("ascii") + bytes([to, 1]) + b"\x0f\xff" + chords + rules)
            + _chunk(b"Cntt", bytes([source, 0])))


def _block(section: str, parts: list, second: dict[str, int], fixed: bool, high: dict[str, int], minor: bool) -> bytes:
    """The rules of one section. Yamaha's files also have up to 15 of these blocks, with other values for each Main. fixed: an intro or an ending"""
    channels = []
    for part, _, to in parts:
        if part not in second:
            channels.append(_channel(to, part, to, DRUMS, MAJ7, FIXED))
        elif fixed:
            channels.append(_channel(to, part, to, ALL, MIN if minor else MAJ, TRANSPOSE))
        else:
            key = high.get(part, HIGH_KEY)
            channels += [_channel(to, part, to, MAJOR, MAJ, TRANSPOSE, key), _channel(second[part], part, to, MINOR, MIN, TRANSPOSE, key)]
    return _chunk(b"CSEG", _chunk(b"Sdec", section.encode("ascii")) + b"".join(channels))


def _up(root, high: int = HIGH_KEY):
    """How far the keyboard moves the notes for a chord with this root (or for each of these roots): up to the "High Key" up, for the others down."""
    return root - 12 * (root > high)


def _high_key(notes: np.ndarray, held: list[tuple[int, bool]], meter: int, then: float | None = None, near=()) -> tuple[int, float]:
    """(the "High Key" of an instrument in a section, the pitch in the middle of its first bar over the chord C). The notes of the song come back with
    each value, but over one chord a bar in F can sound an octave under the bar in G before it. This is the value with the smallest steps from bar to
    bar, into what comes next (then; else the section itself, again), and from the other Mains (near: where this instrument starts in them). The
    keyboard also plays other chords near the usual pitch of the instrument."""
    at = (notes[:, 0] + 1e-6).astype(int)
    root, bar = np.array([r for r, _ in held])[np.minimum(at, len(held) - 1)], at // meter
    every, usual, best = np.arange(12), np.median(notes[:, 2]), (np.inf, 0, HIGH_KEY, 0.0)
    for high in range(12):
        over = notes[:, 2] - _up(root, high)
        line = [float(np.median(over[bar == b])) for b in np.unique(bar)]
        steps = np.abs(np.diff([*line, line[0] if then is None else then])).mean()
        cost = float(steps + AWAY * np.abs(np.median(over) + _up(every, high) - usual).mean())
        cost += BESIDE * float(np.mean([abs(line[0] - x) for x in near])) if near else 0.0
        best = min(best, (round(cost, 6), abs(high - HIGH_KEY), high, line[0]))
    return best[2:]


def _over_c(notes: np.ndarray, held: list[tuple[int, bool]], minor: bool, high: int) -> np.ndarray:
    """The notes of a section written over the chord C or C minor. A note that sounds longer than its chord is played again with the next."""
    out = []
    for a, b, pitch, velocity in notes:
        while True:
            i = min(int(a + 1e-6), len(held) - 1)
            end = next((k for k in range(i + 1, len(held)) if held[k] != held[i]), len(held))
            root, was = held[i]
            p, above = pitch - _up(root, high), int(pitch - root) % 12
            if was != minor and above in ((4, 11) if minor else (3, 10)):       # the third and the seventh make a chord major or minor
                p += -1 if minor else 1
            if 0 <= p <= 127:
                out.append((a, min(b, end), p, velocity))
            if b <= end + SHORT or end >= len(held):
                break
            a = float(end)
    return np.array(one_by_one(out), np.float64).reshape(-1, 4)


def style(raw: dict, choice: dict) -> bytes:
    """The style file."""
    import mido

    c = check(raw, choice)
    if not c["sections"]:
        raise ValueError("no sections")
    meter, compound = raw["meter"], raw["compound"]
    beat_ticks = PPQ * 3 // 2 if compound else PPQ
    sections, sounds, _, volume, _ = _levelled(raw, c)
    sections.sort(key=lambda s: ORDER.index(s["name"]))
    root, minor = tonic(raw, c["shift"])
    parts = [p for p in PARTS if p[0] in sounds]
    band = [p for p in parts if p[0] not in DRUM_PARTS]
    second = {part: i for i, (part, _, _) in enumerate(band)}       # the channel of the version for minor chords

    events = [(0, mido.MetaMessage("time_signature", numerator=meter * 3 if compound else meter, denominator=8 if compound else 4)),
              (0, mido.MetaMessage("set_tempo", tempo=int(round(60e6 / raw["tempo"])))),
              (0, mido.MetaMessage("marker", text="SFF1")),
              (0, mido.MetaMessage("track_name", name=(_ascii(raw["title"]) or "Song")[:31].ljust(32, "\0"))),
              (0, mido.Message("sysex", data=[0x43, 0x73, 0x39, 0x11, 0x00, 0x46, 0x00])),                  # Yamaha's files have it here
              (0, mido.MetaMessage("marker", text="SInt")),
              (0, mido.Message("sysex", data=[0x7E, 0x7F, 0x09, 0x01])),                                    # GM System On
              (0, mido.Message("sysex", data=[0x43, 0x10, 0x4C, 0x08, 0x08, 0x07, 0x03])),                  # channels 9 and 10 are drums
              (0, mido.Message("sysex", data=[0x43, 0x10, 0x4C, 0x08, 0x09, 0x07, 0x02]))]
    pan, bent = place_of(raw, c), {part for s in sections for part in s["bends"]}
    for part, _, to in parts:
        msb, lsb, program = sounds[part]
        for channel in (to, *([second[part]] if part in second else [])):
            events += [(0, mido.Message("control_change", channel=channel, control=control, value=value)) for control, value in (
                (7, volume.get(part, 100)), (10, pan.get(part, 64)), (91, REVERB.get(part, 40)), (0, msb), (32, lsb),
                *(BEND_RANGE if part in bent else ()))]
            events.append((0, mido.Message("program_change", channel=channel, program=program)))
    at, blocks, opens = SET_UP, [], {}                           # opens: where each instrument starts in Main A to D
    for s in sections:
        name, end = MARKERS[s["name"]], at + s["beats"] * beat_ticks
        events += [(at, mido.MetaMessage("marker", text=name)), (at, mido.MetaMessage("text", text=f"fn:{name}\0"))]
        fixed = s["name"].startswith(("Intro", "Ending"))        # it has its own chords
        held, high = held_chords(raw, s["chords"], s["lift"], c["shift"]), {}
        # a bar with no event stops some keyboards: each bar sets the expression of its channels again
        events += [(at + bar, mido.Message("control_change", channel=channel, control=11, value=s["expression"].get(part, 127)))
                   for bar in range(0, end - at, meter * beat_ticks) for part, _, to in parts
                   for channel in (to, *([second[part]] if part in second and not fixed else []))]
        usual, now = 60e6 / raw["tempo"], 0.0
        for k, longer in enumerate(np.diff(s["times"]) / _beat_s(raw) - 1):              # an ending that gets slower
            if abs(longer - now) > 1e-6:
                events.append((at + k * beat_ticks, mido.MetaMessage("set_tempo", tempo=int(round(usual * (1 + longer))))))
                now = longer
        for part, _, to in (p for p in band if p[0] in bent):    # each section starts with a string that is not bent
            events += [(at + int(round(x * beat_ticks)), mido.Message("pitchwheel", channel=channel, pitch=value))
                       for x, value in [(0.0, 0), *s["bends"].get(part, ())] for channel in (to, *([] if fixed else [second[part]]))]
        if s["home"] is not None:                                # the last chord of an ending dies away: the keyboard stops after it
            first, last = (at + int(x * beat_ticks) for x in fading(s))
            steps = np.linspace(127, FADE, 24)
            events += [(first + int((last - 1 - first) * k / (len(steps) - 1)), mido.Message("control_change", channel=to, control=11,
                                               value=max(1, int(v * s["expression"].get(part, 127) / 127))))
                       for part, _, to in band for k, v in enumerate(steps) if k]
        for part, _, to in parts:
            x = s["notes"].get(part)
            if x is None:
                continue
            versions = [(to, x)]
            if part in second and fixed:
                versions = [(to, x - [0, 0, _up(root), 0])]
            elif part in second:                                 # a Main is before its fill in ORDER
                key = s["name"][-1], part
                near = [at_ for (_, p), at_ in opens.items() if p == part] if s["name"].startswith("Main") else ()
                high[part], start = _high_key(x, held, meter, opens.get(key), near)
                opens.setdefault(key, start)
                versions = [(to, _over_c(x, held, False, high[part])), (second[part], _over_c(x, held, True, high[part]))]
            for channel, notes in versions:
                for a, b, p, v in notes:
                    if not 0 <= p <= 127:
                        continue
                    t0, t1 = min(at + int(round(a * beat_ticks)), end - 2), at + int(round(b * beat_ticks))
                    t1 = min(max(t0 + 80, min(t1, end - 16)), end - 1)
                    events += [(t0, mido.Message("note_on", channel=channel, note=int(p), velocity=int(round(v)))),
                               (t1, mido.Message("note_off", channel=channel, note=int(p), velocity=64))]
        blocks.append(_block(name, parts, second, fixed, high, minor))
        at = end
    mid = mido.MidiFile(type=0, ticks_per_beat=PPQ, charset="latin-1")
    mid.tracks.append(_track(events, at))
    out = io.BytesIO()
    mid.save(file=out)

    return out.getvalue() + _chunk(b"CASM", b"".join(blocks))
