"""A Yamaha keyboard that is connected with a USB cable: which one it is, its files, its free space, and a style that goes to it. SongToMIDI
can also copy its files to the computer, and rename, move and delete them.

The keyboard sends and takes files as MIDI messages. Yamaha does not publish them. The facts here come from recordings of a PSR-SX720 (the owner's
own keyboard: with Yamaha's app MIDI Song to Style, 2026-12-25, and the check of all messages, 2026-12-26), from a public recording of a Genos, and
from the messages that Yamaha's Musicsoft Downloader sends (EXPERTS, "The keyboard on the USB cable"). SongToMIDI sends only messages that are in
these recordings: another number can format the memory.

While it is connected (`with keyboard`), the keyboard shows "Connected to the computer" and does not play: each step is short, and it is always
free again at the end. SongToMIDI has no connection with Yamaha.
"""
from __future__ import annotations

import contextlib
import ctypes
import logging
import queue
import re
import sys
import threading
import time
from collections import deque
from dataclasses import dataclass
from itertools import product

log = logging.getLogger("songtomidi")

WHO = bytes.fromhex("F07E7F0601F7")
YAMAHA = bytes.fromhex("F07E7F06024300")           # the start of the answer of a Yamaha instrument
MODELS = {(0x44, 0x42, 0x1F): "PSR-SX720", (0x44, 0x42, 0x1C): "Genos"}       # known without a connection: the keyboard can play on
CHECK = bytes.fromhex("F0435000000001F7")          # a question about the files that needs no connection: only the correct port answers it
END_OF_LIST, NO_SUCH, THERE = 0x42, 0x35, 0x36                 # what the keyboard says in place of an entry, or about a change
RAW = 210                      # bytes of a file in one packet, as Yamaha's app sends them
FUNCTIONS = ("copy", "delete", "rename", "folder", "move")         # what the user can do with the files of a keyboard in PROVEN
# The models on which a real keyboard did all that FUNCTIONS need: the owner's (EXPERTS). Never send a change to a keyboard that is not in this list.
PROVEN = frozenset({"PSR-SX720"})
MAKE, DELETE, RENAME, REMOVE = range(4)       # changes: a new folder, delete a file, rename in its folder, delete an empty folder
BIGGEST = 10_000_000           # bytes: a larger file needs minutes on this cable, and the keyboard cannot play then
ANSWER_S = 2.0
STYLES, TEXTS = b"0:\\STYLE\\", b"0:\\TEXT\\"
# Ports with no instrument behind them. The question "who are you" is a standard message, so the other ports can get it.
VIRTUAL = re.compile(r"\bIAC\b|loopMIDI|Microsoft GS|Midi Through|virtual|RtMidi", re.I)
LIKE_YAMAHA = re.compile(r"yamaha|digital (keyboard|workstation|piano)|\b(PSR|YPT|DGX|CVP|EZ|Genos|Tyros)\b", re.I)


class UsbError(Exception):
    """A problem in words for the user."""


class Silent(UsbError):
    """No answer"""

    def __init__(self):
        super().__init__("The keyboard did not answer. Switch it off and on, then try again.")


class Refused(UsbError):
    """The keyboard answered with an error in place of what SongToMIDI wants."""
    WORDS = {NO_SUCH: "This is not on the keyboard any more.", THERE: "There is a file or a folder with this name already. Use another name."}

    def __init__(self, code: int = 0, words: str = ""):
        super().__init__(words or self.WORDS.get(code, "The keyboard refused this. Switch it off and on, then try again."))
        self.code = code


class Playing(UsbError):
    """Somebody plays the keyboard now: SongToMIDI does not stop the music for a step that can wait."""

    def __init__(self):
        super().__init__("The keyboard plays now.")


NOT_THERE = "The keyboard is not connected."
IN_USE = "Another program uses the keyboard. Close it, then try again."
TOO_LARGE = "This file is too large for the USB cable. Copy it with a USB flash drive on the keyboard."


# ---- the form of the messages ------------------------------------------------------------------------------------------

def pack(data: bytes) -> bytes:
    """MIDI data has 7 bits in a byte: before each 7 bytes comes one byte with their high bits, the first one highest."""
    out = bytearray()
    for i in range(0, len(data), 7):
        run = data[i:i + 7]
        out.append(sum((x >> 7) << (6 - k) for k, x in enumerate(run)))
        out += bytes(x & 0x7F for x in run)
    return bytes(out)


def unpack(packed: bytes) -> bytes:
    out = bytearray()
    for i in range(0, len(packed), 8):
        out += bytes(x | (packed[i] >> (6 - k) & 1) << 7 for k, x in enumerate(packed[i + 1:i + 8]))
    return bytes(out)


def number(value: int) -> bytes:
    """A size: how many bytes, then 7 bits in each byte."""
    return bytes([5, *((value >> shift) & 0x7F for shift in (28, 21, 14, 7, 0))])


def _number(data: bytes, at: int) -> tuple[int, int]:
    """-> the size at this place, and the place after it"""
    value, end = 0, at + 1 + data[at]
    for x in data[at + 1:end]:
        value = value << 7 | x
    return value, end


def _length(n: int) -> bytes:
    return bytes([n >> 7, n & 0x7F])


def _text(raw: bytes) -> bytes:
    """A path or a name, with its length before it and a zero at its end."""
    packed = pack(raw + b"\0")
    return _length(len(packed)) + packed


def _string(data: bytes, at: int) -> bytes:
    n = data[at] << 7 | data[at + 1]
    return unpack(data[at + 2:at + 2 + n]).split(b"\0")[0]


@dataclass
class Entry:
    name: bytes
    folder: bool
    size: int
    locked: bool = False

    @property
    def title(self) -> str:
        try:
            return self.name.decode("utf-8")
        except UnicodeDecodeError:
            return self.name.decode("latin-1")


def _entry(answer: bytes) -> Entry:
    """After the attributes come 14 characters of date and time. They are not used: the keyboard has no clock that knows the date."""
    size, at = _number(answer, 22)
    return Entry(_string(answer, at), bool(answer[7] & 0x10), size, bool(answer[7] & 0x01))


def fixed(path: bytes, entry: Entry) -> bool:
    """The user cannot rename, move or delete this: a folder that the keyboard itself has (STYLE, SONG, ...), the sounds of an Expansion Pack, and
    each thing that the keyboard locks."""
    parts = path.upper().split(b"\\")
    return entry.locked or b"EXPANSION" in parts[1:] or (entry.folder and parts[0] == b"0:" and len(parts) == 2)


# ---- the keyboard ------------------------------------------------------------------------------------------------------

class Keyboard:
    """The keyboard behind a port (Port, or the simulated keyboard of the tests)."""

    def __init__(self, port):
        self.port = port
        self.listed: dict[bytes, list[Entry]] = {}           # the folders that were read since the last change
        self.changed = False                                 # something was written or changed: the step cannot start again from its beginning
        self.said: deque[str] = deque(maxlen=12)             # the last messages, for the log when something goes wrong

    def __enter__(self):
        """The answer has the same last byte as the question. A late answer to an earlier goodbye has another one."""
        try:
            self._ask(b"\0\0\1\0\1", b"\0\0\1\2\1")
        except BaseException:
            self.port.close()
            raise
        return self

    def __exit__(self, *_error):
        try:
            self._ask(b"\0\0\1\0\0", b"\0\0\1\2\0", wait=1)
        except UsbError as e:
            log.info("the keyboard did not say goodbye: %s", e)
        finally:
            self.port.close()

    def _ask(self, message: bytes, *answers: bytes, wait: float = 0) -> bytes:
        """Send a message, and wait for the answer that starts with one of `answers`. The two bytes after "Yamaha" are always F0 43 50."""
        self.port.send(b"\xF0\x43\x50" + message + b"\xF7")
        self.said.append("> " + message[:8].hex(" "))        # without the names of the user's files
        end = time.monotonic() + (wait or ANSWER_S)
        while (left := end - time.monotonic()) > 0:
            answer = self.port.read(left)
            if answer is not None and answer[:3] == b"\xF0\x43\x50":
                self.said.append("< " + answer[3:12].hex(" "))
                if answer[3:].startswith(answers):
                    return answer
        log.warning("the keyboard did not answer. The last messages: %s", " | ".join(self.said))
        raise Silent

    def model(self) -> str:
        answer = self._ask(b"\0\0\7\1", b"\0\0\7\2")
        return unpack(answer[8:8 + answer[7]]).split(b"\0")[0].decode("latin-1")

    def _file(self, operation: int, message: bytes = b"", wait: float = 0) -> bytes | None:
        """An operation of the file system. None: the list is at its end."""
        answer = self._ask(bytes([0, 5, operation, 0]) + message, bytes([0, 5, operation, 1]), b"\0\5\x7F", wait=wait)
        if answer[5] != 0x7F or not answer[7]:                # 7F, then 0: a change is done
            return answer
        if answer[9] == END_OF_LIST:
            return None
        log.warning("the keyboard refused this. The last messages: %s", " | ".join(self.said))
        raise Refused(answer[9])

    def drive(self, n: int) -> str:
        """The name of a drive: 0 is the memory of the keyboard ("USER"), the next ones are its USB flash drives. "": there is none."""
        try:
            answer = self._file(0x0B, bytes([n]), wait=0.7)
        except UsbError:                         # no USB flash drive: not every keyboard answers
            return ""
        return _string(answer, 9).decode("latin-1") if answer else ""

    def free(self, drive: int) -> int:
        """The free space of a drive in bytes. 0: not known"""
        try:
            answer = self._file(0x06, bytes([drive]))
        except Refused:
            return 0
        return _number(answer, 7)[0] if answer else 0

    def folder(self, path: bytes) -> list[Entry]:
        """The contents of a folder (its path ends with a backslash): the folders first, then the names in order. Always to the end of the list:
        when a list is left before its end, the keyboard gives no other answer until it is connected again."""
        if path in self.listed:
            return self.listed[path]
        out = []
        answer = self._file(0x04, b"\x3F" + _text(path + b"*.*"))
        while answer:
            out.append(_entry(answer))
            answer = self._file(0x05)
        if not out and (len(path) > 3 or path[:1] == b"0"):
            log.warning("the keyboard gave an empty list of a folder")
            raise Refused()                      # a folder has at least itself (".") in its list. Only an empty USB flash drive has nothing
        self.listed[path] = sorted((e for e in out if e.name.strip(b".")), key=lambda e: (not e.folder, e.title.casefold()))
        return self.listed[path]

    def write(self, path: bytes, content: bytes):
        """Put a new file on the keyboard. It answers each packet, so nothing is sent faster than it can write."""
        self.listed.clear()
        self.changed = True
        self._put(b"\0\6\1\0" + number(len(content)) + number(0) + _text(path) + b"\0")
        for i in range(0, len(content), RAW):
            packet = bytes([2, 2, i // RAW & 0x7F]) + pack(content[i:i + RAW])
            self._put(b"\1" + _length(len(packet)) + packet + bytes([-sum(packet) & 0x7F]))
        self._put(b"\0\3\2", answer=3, wait=20)

    def _put(self, message: bytes, answer: int = 0, wait: float = 0):
        """One message of a file that goes to the keyboard. 0: the keyboard wants the next one. 3: the file is complete."""
        said = self._ask(message, b"\0\3", wait=wait)
        if said[5] != answer:
            log.warning("the keyboard refused a packet: %s", said.hex(" "))
            raise UsbError("The keyboard did not take the file. Try again.")

    def entry(self, path: bytes) -> Entry | None:
        """What is at this path. The keyboard makes no difference between large and small letters."""
        folder, _, name = path.rpartition(b"\\")
        return next((e for e in self.folder(folder + b"\\") if e.name.lower() == name.lower()), None)

    def read(self, path: bytes, size: int, told=None) -> bytes:
        """The content of a file. The keyboard sends it as it takes one: what comes, the packets, and the end. SongToMIDI answers each message.
        told: a function that gets the part (0 to 1) that is here."""
        said = self._ask(b"\0\6\0\1" + _text(path), b"\0\6\1", b"\0\5\x7F", wait=5)
        content, n = bytearray(), 0
        while said[4] != 5:                                 # 5: a problem
            said = self._ask(b"\0\3\0", b"\1", b"\0\3\2", b"\0\5\x7F", wait=5)
            if said[3] != 1:
                break
            piece = unpack(said[9:-2])
            if sum(said[6:-1]) & 0x7F or said[6:9] != bytes([2, 2, n & 0x7F]) or not 0 < len(piece) <= size - len(content):
                raise UsbError("The file did not arrive correctly. Try again.")
            content += piece
            n += 1
            if told:
                told(len(content) / size)
        if said[3:6] != b"\0\3\2" or len(content) != size:
            log.warning("a file of %d bytes: %d arrived, then %s", size, len(content), said.hex(" "))
            raise UsbError("The file did not arrive complete. Try again.")
        self._ask(b"\0\3\3", b"\0\5\x7F")
        return bytes(content)

    def _change(self, operation: int, *paths: bytes):
        """MAKE, DELETE, RENAME or REMOVE. The keyboard says if it did it."""
        self.listed.clear()
        self.changed = True
        self._file(operation, b"\1" + b"".join(map(_text, paths)), wait=5)

    def make_folder(self, path: bytes):
        self._free(path)
        self._change(MAKE, path)

    def rename(self, path: bytes, new: bytes):
        """Another name in the same folder"""
        if new.lower() != path.lower():
            self._free(new)
        self._own(path)
        self._change(RENAME, path, new)

    def move(self, path: bytes, new: bytes):
        """Into another folder. The keyboard refuses a new name that is in another folder (EXPERTS): so the file goes there as a copy, and the
        old one is deleted when the copy is complete. After a problem, the user has all files in the old place."""
        self._free(new)
        entry = self._own(path)
        inside = [x for x, _ in self._inside(path)] if entry.folder else []
        try:
            for old in reversed([*inside, path]):            # a folder comes before its contents
                self._copy(old, new + old[len(path):])
        except UsbError:
            with contextlib.suppress(UsbError):              # it can be silent now
                self.delete(new)
            raise
        self.delete(path)

    def _copy(self, path: bytes, new: bytes):
        entry = self._own(path)
        if entry.folder:
            self._change(MAKE, new)
            return
        if entry.size > BIGGEST:
            raise UsbError(TOO_LARGE)
        self.write(new, self.read(path, entry.size))
        there = self.entry(new)
        if not there or there.size != entry.size:
            raise UsbError("The keyboard did not move the file. It is in its old place.")

    def delete(self, path: bytes):
        """Delete a file, or a folder with all that is in it"""
        entry = self._own(path)
        for x, folder in self._inside(path) if entry.folder else ():
            self._change(REMOVE if folder else DELETE, x)
        self._change(REMOVE if entry.folder else DELETE, path)

    def _own(self, path: bytes) -> Entry:
        """The entry, when the user can change it"""
        entry = self.entry(path)
        if not entry:
            raise Refused(NO_SUCH)
        if fixed(path, entry):
            raise UsbError("The keyboard needs this. You cannot change it.")
        return entry

    def _free(self, path: bytes):
        """Something new can have this name"""
        if fixed(path, Entry(b"", True, 0)):
            raise UsbError("The keyboard needs this folder. You cannot put anything in it.")
        if self.entry(path):
            raise Refused(THERE)

    def _inside(self, path: bytes) -> list[tuple[bytes, bool]]:
        """All that is in a folder, the deepest first: [(path, is it a folder)]"""
        out = []
        for e in self.folder(path + b"\\"):
            inner = path + b"\\" + e.name
            if fixed(inner, e):
                raise UsbError("The keyboard needs a file in this folder. You cannot delete it.")
            out += [*(self._inside(inner) if e.folder else ()), (inner, e.folder)]
        return out

    def send(self, folder: bytes, name: str, content: bytes) -> str:
        """Put a file in a folder that the keyboard has (STYLES, TEXTS), under a name that is free there. -> the name. The keyboard has it for sure:
        its size is in the folder afterwards."""
        if 0 < self.free(0) < len(content) + (1 << 20):
            raise UsbError("The keyboard has no space for this file. Delete files on the keyboard, then send it again.")
        try:
            there = {e.title.casefold() for e in self.folder(folder)}
        except Refused as e:
            if e.code != NO_SUCH:
                raise
            raise Refused(NO_SUCH, "This keyboard has no folder for this file. Save the file, and copy it to a USB flash drive for "
                          "the keyboard.") from e
        (stem, end), k, free = name.rsplit(".", 1), 1, name
        while free.casefold() in there:
            k += 1
            free = f"{stem} {k}.{end}"
        lost = f"The keyboard did not keep the file. Delete “{free}” on the keyboard if it is there, then send it again."
        try:
            self.write(folder + free.encode("ascii"), content)
        except Silent as e:
            if self.changed:                                     # it stopped in the middle of the file
                raise UsbError(lost) from e
            raise
        if not any(e.title == free and e.size == len(content) for e in self.folder(folder)):
            raise UsbError(lost)
        return free


# ---- the ports of the computer -----------------------------------------------------------------------------------------

class Port:
    """The two MIDI ports of a keyboard, open for one step."""
    LISTEN_S = 0.4

    def __init__(self, source: str, target: str):
        import rtmidi

        self.answers: queue.Queue[bytes] = queue.Queue()
        self.piece = bytearray()                  # a message that is not complete yet
        self.played = False                       # a note or another message of a channel arrived
        self.error = rtmidi.RtMidiError
        self.input, self.output = rtmidi.MidiIn(), rtmidi.MidiOut()
        try:
            self.input.ignore_types(sysex=False, timing=True, active_sense=True)
            self.input.set_callback(lambda event, _data: self._hear(event[0]))
            for side, name in ((self.input, source), (self.output, target)):
                names = side.get_ports()
                if name not in names:
                    raise UsbError(NOT_THERE)
                side.open_port(names.index(name))
        except self.error as e:
            self.close()
            raise UsbError(IN_USE) from e
        except UsbError:
            self.close()
            raise

    def _hear(self, data):
        """Complete messages from F0 to F7 only. Some drivers of Windows give one in pieces, or some together, and the time messages (F8 to FF) can
        come in the middle of one."""
        for x in data:
            if x >= 0xF8:
                continue
            if x >= 0x80 and x != 0xF7:
                self.piece.clear()
                self.played |= x < 0xF0
            if x == 0xF0 or self.piece:
                self.piece.append(x)
            if x == 0xF7 and self.piece:
                self.answers.put(bytes(self.piece))
                self.piece.clear()

    def send(self, message: bytes):
        try:
            self.output.send_message(message)
        except self.error as e:                   # the cable was pulled out
            raise UsbError(NOT_THERE) from e

    def read(self, wait: float) -> bytes | None:
        try:
            return self.answers.get(timeout=wait)
        except queue.Empty:
            return None

    def plays(self) -> bool:
        """Does somebody play the keyboard now, or does its style play? It sends each note to the computer."""
        time.sleep(self.LISTEN_S)
        return self.played

    def close(self):
        for side in (self.input, self.output):
            side.close_port()
            side.delete()


class Ports:
    """The names of the MIDI ports of this computer. Used by one thread only."""

    def __init__(self):
        import rtmidi

        self.sides = rtmidi.MidiIn(), rtmidi.MidiOut()

    def names(self) -> tuple[list[str], list[str]]:
        """-> (the inputs, the outputs) that can have an instrument"""
        if sys.platform == "darwin":
            _let_the_mac_look()
        return tuple([x for x in side.get_ports() if not VIRTUAL.search(x)] for side in self.sides)

    open = staticmethod(Port)


def _let_the_mac_look():
    """macOS tells a program about a new device only while the event loop runs of the thread that used MIDI first."""
    core = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
    core.CFRunLoopRunInMode.argtypes = [ctypes.c_void_p, ctypes.c_double, ctypes.c_bool]
    core.CFRunLoopRunInMode(ctypes.c_void_p.in_dll(core, "kCFRunLoopDefaultMode"), 0.05, False)


class Watcher:
    """Looks for a keyboard as long as SongToMIDI is open: it can be connected at any time."""
    EVERY_S = 2.0
    AGAIN_S = 10.0                 # a port that looks like a keyboard but did not answer: it can still be starting, or another program has it.
    OFTEN = 5                      # After so many tries each pause is 2 times as long: it is another instrument, and other programs need its port

    def __init__(self, ports=Ports):
        self.make_ports = ports
        self.ports = None
        self.lock = threading.Lock()               # one step at a time
        self.model = ""
        self.at: tuple[str, str] | None = None     # the names of its ports
        self.seen: tuple = ()
        self.next_try, self.tries = 0.0, 0

    def start(self):
        threading.Thread(target=self._run, daemon=True, name="keyboard on USB").start()

    def _run(self):
        try:
            self.ports = self.make_ports()
        except Exception as e:  # noqa: BLE001  (no MIDI on this computer, or Python 3.13, for which rtmidi has no file)
            log.info("no MIDI on this computer: %s", e)
            return
        while True:
            try:
                self.look()
            except Exception:
                log.exception("looking for a keyboard failed")
            time.sleep(self.EVERY_S)

    def look(self):
        """One look at the ports: is a keyboard there, or is it gone?"""
        inputs, outputs = self.ports.names()
        if self.at and (self.at[0] not in inputs or self.at[1] not in outputs):
            log.info("%s is not connected any more", self.model)
            self.model, self.at = "", None
        now = (tuple(inputs), tuple(outputs))
        again = time.monotonic() >= self.next_try and any(LIKE_YAMAHA.search(x) for x in inputs)
        if self.at or (now == self.seen and not again):
            return
        first, self.seen = now != self.seen, now
        self.tries = 1 if first else self.tries + 1
        self.next_try = time.monotonic() + self.AGAIN_S * 2 ** min(max(0, self.tries - self.OFTEN), 6)
        with self.lock:
            found = self._find(inputs, outputs, first)
        if found:
            self.at, self.model = found
            log.info("%s is connected: %s", self.model, self.at)

    def _find(self, inputs: list[str], outputs: list[str], first: bool) -> tuple[tuple[str, str], str] | None:
        """Ask each pair of ports who is there, the ones with a name of Yamaha first. A keyboard that starts answers late: its answer can come while
        another output is asked. So the pair must also answer the question about the files, or say its name after a connection. first: these ports are
        new; after that, only the ports with a name of Yamaha get the question again."""
        like = lambda pair: sum(bool(LIKE_YAMAHA.search(name)) for name in pair)
        pairs = sorted((pair for pair in product(inputs, outputs) if first or like(pair) == 2), key=lambda pair: -like(pair))
        for pair in pairs[:12]:
            try:
                answer, sure = self._who(pair)
                if answer:
                    return pair, (sure and MODELS.get(tuple(answer[7:10]))) or self._name(pair)
            except UsbError as e:                      # a port that is in use, or an instrument of Yamaha with no file system
                if first:                              # else the log has it already
                    log.info("no keyboard for SongToMIDI at %s: %s", pair, e.__cause__ or e)
        return None

    def _who(self, pair: tuple[str, str]) -> tuple[bytes, bool]:
        """-> the answer of a Yamaha instrument to "who are you" (b"": there is none), and if it also answers the question about the files"""
        port = self.ports.open(*pair)
        try:
            answer = self._hears(port, WHO, YAMAHA)
            if answer:
                log.info("a Yamaha instrument at %s: %s", pair, answer.hex(" "))
            return answer, bool(answer and self._hears(port, CHECK, CHECK[:6] + b"\2"))
        finally:
            port.close()

    @staticmethod
    def _hears(port, question: bytes, start: bytes) -> bytes:
        """The answer that starts so, or b"" """
        port.send(question)
        end = time.monotonic() + 0.6
        while (left := end - time.monotonic()) > 0:
            answer = port.read(left) or b""
            if answer.startswith(start):
                return answer
        return b""

    def _name(self, pair: tuple[str, str]) -> str:
        with Keyboard(self.ports.open(*pair)) as k:
            return k.model()

    def use(self, step, calm: bool = False):
        """Connect, do one step, and let the keyboard go again. step: a function of the Keyboard. When the keyboard does not answer correctly,
        SongToMIDI looks for its ports again and does the step a second time, but only when the step did not write or change anything.
        calm: not while somebody plays the keyboard (Playing), because a connection stops the music."""
        with self.lock:
            return self._try(step, calm, again=True)

    def _try(self, step, calm: bool, again: bool):
        if self.at is None:
            raise UsbError(NOT_THERE)
        port = self.ports.open(*self.at)
        if calm and port.plays():
            port.close()
            raise Playing
        k = Keyboard(port)
        try:
            with k:
                return step(k)
        except (Silent, Refused) as e:
            if not again or k.changed:
                raise
            found = self._find(*self.seen, True)
            log.warning("%s Now a second try at %s, before it was %s", e, found, self.at)
            self.at, self.model = found or (self.at, self.model)
        return self._try(step, calm, again=False)
