"""A Yamaha keyboard for the tests: it reads a style file and says which notes sound for the chord that the player holds.

Written from the Reference Manual of the PSR-SX720 (SFF Edit, pages 29 to 32) and tested with style files of Yamaha keyboards. It uses nothing
from the program."""
import io
import struct

import mido

MINOR_TYPES = range(8, 19)      # Cm to Cdim7 in the list of 34 chord types


def chunks(data):
    at, out = 0, []
    while at < len(data):
        name, size = data[at:at + 4], struct.unpack(">I", data[at + 4:at + 8])[0]
        assert at + 8 + size <= len(data), "a block is longer than the file"
        out.append((name, data[at + 8:at + 8 + size]))
        at += 8 + size
    return out


class Channel:
    def __init__(self, x):
        assert x[1:9].isascii()
        self.source, self.name, self.to = x[0], x[1:9].decode().strip(), x[9]
        self.notes, self.chords = int.from_bytes(x[11:13], "big"), int.from_bytes(x[13:18], "big")
        self.root, self.kind, self.rule, self.table, self.high, self.low_note, self.high_note, self.again = x[18:26]
        self.special = x[26]
        assert self.source < 16 and 8 <= self.to < 16 and self.root < 12 and self.kind < 35 and self.rule < 2 and self.table < 6
        assert len(x) == (31 if self.special else 27)

    def plays(self, kind):
        return bool(self.chords >> kind & 1)

    def pitch(self, p, root):
        """The pitch that sounds for a chord with this root. "Bypass" only: the other tables also change notes."""
        if not (self.notes >> (p - self.root) % 12 & 1):
            return None
        if self.rule == 0:                                         # "Root Trans": up to the highest key, then an octave down
            p += root - self.root - (12 if root > self.high else 0)
        return p if self.low_note <= p <= self.high_note else None


class Keyboard:
    def __init__(self, data, strict=True):
        """strict: also the rules that Yamaha's own files do not always keep (two notes of one pitch at a time, a note that goes on)."""
        blocks = chunks(data)
        assert [n for n, _ in blocks[:3]] == [b"MThd", b"MTrk", b"CASM"]
        self.song = mido.MidiFile(file=io.BytesIO(data[:22 + len(blocks[1][1])]), charset="latin-1")
        assert self.song.type == 0 and len(self.song.tracks) == 1
        self.rules, self.sections, self.setup, self.events = {}, {}, {}, []
        for name, part in chunks(blocks[2][1]):
            assert name == b"CSEG"
            rows = chunks(part)
            assert rows[0][0] == b"Sdec"
            here = [Channel(x) for n, x in rows if n == b"Ctab"]
            assert len({c.source for c in here}) == len(here) and {n for n, _ in rows[1:]} <= {b"Ctab", b"Cntt"}
            for section in rows[0][1].decode().split(","):
                assert section not in self.rules, "a section has two blocks"
                self.rules[section] = here
        now, section, sounding = 0, None, {}
        for m in self.song.tracks[0]:
            now += m.time
            if section and section in self.sections:
                self.sections[section]["end"] = now
            if m.type == "marker" and m.text not in ("SFF1", "SInt"):
                assert not (strict and sounding), "a note goes on into the next section"
                section = m.text
                self.sections[section] = {"start": now, "end": now, "notes": []}
            elif m.type == "note_on" and m.velocity:
                assert not strict or (section in self.rules and m.channel in {c.source for c in self.rules[section]})
                assert not strict or (m.channel, m.note) not in sounding
                sounding[m.channel, m.note] = (now, m.velocity)
            elif m.type in ("note_off", "note_on"):
                if not strict and (m.channel, m.note) not in sounding:
                    continue
                a, velocity = sounding.pop((m.channel, m.note))
                assert now > a or not strict
                self.sections[section]["notes"].append((m.channel, a, now, m.note, velocity))
            elif section is None and m.type in ("control_change", "program_change"):
                self.setup.setdefault(m.channel, {})["program" if m.type == "program_change" else m.control] = (
                    m.program if m.type == "program_change" else m.value)
            self.events.append((now, m))
        assert not (strict and sounding)

    def play(self, section, chord):
        """[(channel, start, end, pitch, velocity)] in beats (quarter notes). chord: beat -> (root, number of the chord type)."""
        s, q, out = self.sections[section], self.song.ticks_per_beat, []
        for source, a, b, p, velocity in s["notes"]:
            c = next(x for x in self.rules[section] if x.source == source)
            start = (a - s["start"]) / q
            root, kind = chord(start)
            pitch = c.pitch(p, root) if c.plays(kind) else None
            if pitch is not None:
                out.append((c.to, start, (b - s["start"]) / q, pitch, velocity))
        return sorted(out)
