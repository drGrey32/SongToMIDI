"""A Yamaha keyboard that is connected with a USB cable: which one it is, its files, its free space, and a style that goes to it.

The keyboard sends and takes files as MIDI messages. Yamaha does not publish them. The facts here come from a recording of a PSR-SX720 (the owner's
own keyboard, 2026-12-25, with Yamaha's app MIDI Song to Style) and from a public recording of a Genos (EXPERTS, "The keyboard on the USB cable").
SongToMIDI sends only messages that are in these recordings: another number can delete files or format the memory.

While it is connected (`with keyboard`), the keyboard shows "Connected to the computer" and does not play: each step is short, and it is always
free again at the end. SongToMIDI has no connection with Yamaha.
"""
from __future__ import annotations

import ctypes
import logging
import queue
import re
import sys
import threading
import time
from dataclasses import dataclass

log = logging.getLogger("songtomidi")

WHO = bytes.fromhex("F07E7F0601F7")
YAMAHA = bytes.fromhex("F07E7F06024300")           # the start of the answer of a Yamaha instrument
MODELS = {(0x44, 0x42, 0x1F): "PSR-SX720", (0x44, 0x42, 0x1C): "Genos"}       # known without a connection: the keyboard can play on
END_OF_LIST = 0x42
RAW = 210                      # bytes of a file in one packet, as Yamaha's app sends them
ANSWER_S = 2.0
STYLES, TEXTS = b"0:\\STYLE\\", b"0:\\TEXT\\"
# The folders where the user can add files, and the endings of the files that the keyboard shows there. Not the others: SYSTEM has its settings
ADD = {b"SONG": ".mid,.mp3,.wav", b"STYLE": ".sty,.sst,.prs,.bcs,.pst,.pcs,.fps", b"TEXT": ".txt", b"MULTI PAD": ".pad", b"REGIST": ".rgt"}
LARGEST = 20 << 20             # bytes: a larger file takes more than 4 minutes, and the keyboard cannot play in that time
# Ports with no instrument behind them. The question "who are you" is a standard message, so the other ports can get it.
VIRTUAL = re.compile(r"\bIAC\b|loopMIDI|Microsoft GS|Midi Through|virtual|RtMidi", re.I)
LIKE_YAMAHA = re.compile(r"yamaha|digital (keyboard|workstation|piano)|\b(PSR|YPT|DGX|CVP|EZ|Genos|Tyros)\b", re.I)


class UsbError(Exception):
    """A problem in words for the user."""


NOT_THERE = "The keyboard is not connected."
IN_USE = "Another program uses the keyboard. Close it, then try again."
SILENT = "The keyboard did not answer. Stop the style and the song on the keyboard, then try again."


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

    @property
    def title(self) -> str:
        try:
            return self.name.decode("utf-8")
        except UnicodeDecodeError:
            return self.name.decode("latin-1")


def _entry(answer: bytes) -> Entry:
    """After the attributes come 14 characters of date and time. They are not used: the keyboard has no clock that knows the date."""
    size, at = _number(answer, 22)
    return Entry(_string(answer, at), bool(answer[7] & 0x10), size)


# ---- the keyboard ------------------------------------------------------------------------------------------------------

class Keyboard:
    """The keyboard behind a port (Port, or the simulated keyboard of the tests)."""

    def __init__(self, port):
        self.port = port

    def __enter__(self):
        try:
            if self._ask(b"\0\0\1\0\1", b"\0\0\1\2")[-2] != 1:
                raise UsbError(SILENT)
        except BaseException:
            self.port.close()
            raise
        return self

    def __exit__(self, *_error):
        try:
            self._ask(b"\0\0\1\0\0", b"\0\0\1\2", wait=1)
        except UsbError as e:
            log.info("the keyboard did not say goodbye: %s", e)
        finally:
            self.port.close()

    def _ask(self, message: bytes, *answers: bytes, wait: float = 0) -> bytes:
        """Send a message, and wait for the answer that starts with one of `answers`. The two bytes after "Yamaha" are always F0 43 50."""
        self.port.send(b"\xF0\x43\x50" + message + b"\xF7")
        end = time.monotonic() + (wait or ANSWER_S)
        while (left := end - time.monotonic()) > 0:
            answer = self.port.read(left)
            if answer is not None and answer[:3] == b"\xF0\x43\x50" and answer[3:].startswith(answers):
                return answer
        raise UsbError(SILENT)

    def model(self) -> str:
        answer = self._ask(b"\0\0\7\1", b"\0\0\7\2")
        return unpack(answer[8:8 + answer[7]]).split(b"\0")[0].decode("latin-1")

    def _file(self, operation: int, message: bytes = b"", wait: float = 0) -> bytes | None:
        """An operation of the file system. None: the keyboard says that there is no such thing, or that the list is at its end."""
        answer = self._ask(bytes([0, 5, operation, 0]) + message, bytes([0, 5, operation, 1]), b"\0\5\x7F", wait=wait)
        if answer[5] != 0x7F:
            return answer
        if answer[9] != END_OF_LIST:
            log.info("the keyboard answered %s", answer.hex(" "))
        return None

    def drive(self, n: int) -> str:
        """The name of a drive: 0 is the memory of the keyboard ("USER"), the next ones are its USB flash drives. "": there is none."""
        try:
            answer = self._file(0x0B, bytes([n]), wait=0.7)
        except UsbError:                         # no USB flash drive: not every keyboard answers
            return ""
        return _string(answer, 9).decode("latin-1") if answer else ""

    def free(self, drive: int) -> int:
        answer = self._file(0x06, bytes([drive]))
        return _number(answer, 7)[0] if answer else 0

    def folder(self, path: bytes) -> list[Entry]:
        """The contents of a folder (its path ends with a backslash): the folders first, then the names in order. Always to the end of the list:
        when a list is left before its end, the keyboard gives no other answer until it is connected again."""
        out = []
        answer = self._file(0x04, b"\x3F" + _text(path + b"*.*"))
        while answer:
            out.append(_entry(answer))
            answer = self._file(0x05)
        return sorted((e for e in out if e.name.strip(b".")), key=lambda e: (not e.folder, e.title.casefold()))

    def write(self, path: bytes, content: bytes):
        """Put a new file on the keyboard. It answers each packet, so nothing is sent faster than it can write."""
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

    def send(self, folder: bytes, name: str, content: bytes) -> str:
        """Put a file in a folder that the keyboard has, under a name that is free there. -> the name. The keyboard has it for sure: its size is in
        the folder afterwards."""
        above, inside = folder[:-1].rsplit(b"\\", 1)
        if not any(e.folder and e.name.upper() == inside.upper() for e in self.folder(above + b"\\")):
            raise UsbError("This keyboard has no folder for this file. Save the file, and copy it to a USB flash drive for the keyboard.")
        if self.free(int(folder[:1])) < len(content) + (1 << 20):
            raise UsbError("The keyboard has no space for this file. Delete files on the keyboard, then send it again.")
        there = {e.title.casefold() for e in self.folder(folder)}
        (stem, end), k, free = name.rsplit(".", 1), 1, name
        while free.casefold() in there:
            k += 1
            free = f"{stem} {k}.{end}"
        self.write(folder + free.encode("ascii"), content)
        if not any(e.title == free and e.size == len(content) for e in self.folder(folder)):
            raise UsbError(f"The keyboard did not keep the file. Delete “{free}” on the keyboard if it is there, then send it again.")
        return free


# ---- the ports of the computer -----------------------------------------------------------------------------------------

class Port:
    """The two MIDI ports of a keyboard, open for one step."""

    def __init__(self, source: str, target: str):
        import rtmidi

        self.answers: queue.Queue[bytes] = queue.Queue()
        self.error = rtmidi.RtMidiError
        self.input, self.output = rtmidi.MidiIn(), rtmidi.MidiOut()
        try:
            self.input.ignore_types(sysex=False, timing=True, active_sense=True)
            self.input.set_callback(lambda event, _data: self.answers.put(bytes(event[0])))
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
    AGAIN_S = 10.0                 # a port that looks like a keyboard but did not answer: it can still be starting, or another program has it

    def __init__(self, ports=Ports):
        self.make_ports = ports
        self.ports = None
        self.lock = threading.Lock()               # one step at a time
        self.model = ""
        self.at: tuple[str, str] | None = None     # the names of its ports
        self.seen: tuple = ()
        self.next_try = 0.0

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
        first, self.seen, self.next_try = now != self.seen, now, time.monotonic() + self.AGAIN_S
        with self.lock:
            found = self._find(inputs, outputs, first)
        if found:
            self.at, self.model = found
            log.info("%s is connected: %s", self.model, self.at)

    def _find(self, inputs: list[str], outputs: list[str], first: bool) -> tuple[tuple[str, str], str] | None:
        """Ask each pair of ports who is there, the ones with a name of Yamaha first."""
        pairs = sorted(((a, b) for a in inputs for b in outputs), key=lambda x: -sum(bool(LIKE_YAMAHA.search(name)) for name in x))
        for pair in pairs[:12]:
            try:
                answer = self._who(pair)
                if answer:
                    return pair, MODELS.get(tuple(answer[7:10])) or self._name(pair)
            except UsbError as e:                      # a port that is in use, or an instrument of Yamaha with no file system
                if first:                              # else the log has it already
                    log.info("no keyboard for SongToMIDI at %s: %s", pair, e.__cause__ or e)
        return None

    def _who(self, pair: tuple[str, str]) -> bytes:
        """The answer of a Yamaha instrument to "who are you". b"": there is none."""
        port = self.ports.open(*pair)
        try:
            port.send(WHO)
            end = time.monotonic() + 0.6
            while (left := end - time.monotonic()) > 0:
                answer = port.read(left) or b""
                if answer.startswith(YAMAHA):
                    log.info("a Yamaha instrument: %s", answer.hex(" "))
                    return answer
            return b""
        finally:
            port.close()

    def _name(self, pair: tuple[str, str]) -> str:
        with Keyboard(self.ports.open(*pair)) as k:
            return k.model()

    def use(self, step):
        """Connect, do one step, and let the keyboard go again. step: a function of the Keyboard."""
        with self.lock:
            at = self.at
            if at is None:
                raise UsbError(NOT_THERE)
            with Keyboard(self.ports.open(*at)) as k:
                return step(k)
