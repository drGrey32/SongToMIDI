"""A Yamaha keyboard on a USB cable for the tests: it answers as the owner's PSR-SX720 did in the recordings of 2026-12-25 and 2026-12-26 (EXPERTS,
"The keyboard on the USB cable"). It uses nothing from the program, and it refuses each message that is not in the recordings."""
import queue

CLOCK = b"2024 1 1 0 022"


def high(data):
    """7 bits in a byte, with one byte of high bits before each 7 bytes"""
    out = b""
    for i in range(0, len(data), 7):
        run = data[i:i + 7]
        out += bytes([int("".join(str(x >> 7) for x in run).ljust(7, "0"), 2), *(x % 128 for x in run)])
    return out


def low(data):
    out = []
    for i in range(0, len(data), 8):
        bits = format(data[i], "07b")
        out += [x + 128 * int(bits[k]) for k, x in enumerate(data[i + 1:i + 8])]
    return bytes(out)


def size(n):
    digits = []
    while n or not digits:
        n, x = divmod(n, 128)
        digits.insert(0, x)
    return bytes([len(digits), *digits])


class Instrument:
    """files: {path: content, or None for a folder}. stick: a USB flash drive is in the keyboard."""

    def __init__(self, files=None, identity="4300 44421F 02000001", model="PSR-SX720", stick=None, room=1061703680):
        self.files = {rb"0:\SONG": None, rb"0:\STYLE": None, rb"0:\TEXT": None, rb"0:\MULTI PAD": None, rb"0:\Expansion": None, **(files or {})}
        self.identity, self.model, self.stick, self.room = bytes.fromhex(identity), model, stick, room
        self.files.update({b"1:\\" + k: v for k, v in (stick or {}).items()})
        self.connected = self.silent = False
        self.starting = 0                              # how many lists it refuses first
        self.list = self.file = None
        self.heard, self.opens, self.refuse, self.lose = [], 0, None, False
        self.plays = False                             # somebody plays it now
        self.boots = False                             # it was switched on a moment ago: it keeps the questions, and answers all of them later
        self.reading, self.damage = None, None         # damage: the number of the packet that arrives with an error

    def answer(self, m):
        """-> the answer, or None"""
        self.heard.append(m)
        assert m[0] == 0xF0 and m[-1] == 0xF7 and all(x < 128 for x in m[1:-1]), "not a MIDI message"
        if m == bytes.fromhex("F07E7F0601F7"):
            return bytes.fromhex("F07E7F0602") + self.identity + b"\xF7"
        assert m[:3] == b"\xF0\x43\x50", m.hex(" ")
        if m == bytes.fromhex("F0435000000001F7"):
            return bytes.fromhex("F043500000000201") + bytes([self.connected]) + b"\xF7"
        body = m[3:-1]
        if body[:4] == b"\0\0\1\0":
            self.connected, self.silent, self.list, self.reading = bool(body[4]), False, None, None
            return b"\xF0\x43\x50\0\0\1\2" + body[4:5] + b"\xF7"
        assert self.connected, "the keyboard is not connected"
        if self.silent:
            return None
        if body == b"\0\0\7\1":
            name = high(self.model.encode() + b"\0")
            return b"\xF0\x43\x50\0\0\7\2" + bytes([len(name)]) + name + b"\xF7"
        if body[:4] == b"\0\6\0\1":
            return self._read(body[4:])
        if body[:2] == b"\0\3" and self.reading:
            return self._more(body[2])
        if body[0] == 1 or body[1] in (3, 6):
            return self._write(body)
        assert body[1] == 5 and body[3] == 0, "an unknown message: " + m.hex(" ")
        return self._files(body[2], body[4:])

    def _files(self, operation, data):
        if operation != 5 and self.list is not None:                # the list before was not read to its end
            self.silent = True
            return None
        say = lambda x: b"\xF0\x43\x50\0\5" + bytes([operation, 1]) + x + b"\xF7"
        no = lambda code: b"\xF0\x43\x50\0\5\x7F\1\1\1" + bytes([code]) + b"\0\0\xF7"
        if operation < 4:
            assert data[0] == 1
            code = self._change(operation, *paths(data[1:]))
            return no(code) if code else b"\xF0\x43\x50\0\5\x7F\1\0\1\0\0\0\xF7"
        if operation == 4 and self.starting:
            self.starting -= 1
            return no(0x35)
        if operation == 0x0B:
            names = ["USER"] + ["USB1"] * (self.stick is not None)
            return say(b"\x42\0" + text(names[data[0]].encode(), end=b"")) if data[0] < len(names) else None
        if operation == 6:
            return say(size(self.room))
        if operation == 4:
            assert data[0] == 0x3F and data[1] * 128 + data[2] == len(data) - 3
            path = low(data[3:]).rstrip(b"\0")
            assert path.endswith(b"\\*.*") and low(data[3:])[len(path)] == 0
            folder = path[:-4]
            if folder not in self.files and folder not in (b"0:", b"1:"):
                return no(0x35)
            inside = [k for k in self.files if k.rpartition(b"\\")[0] == folder]
            self.list = [(b".", None), *([(b"..", None)] if len(folder) > 2 else []), *((k.rpartition(b"\\")[2], self.files[k]) for k in inside)]
        else:
            assert operation == 5 and not data, "an unknown operation"
        if not self.list:
            self.list = None
            return no(0x42)
        name, content = self.list.pop(0)
        entry = bytes([0x10 if content is None else 0]) + CLOCK + size(4096 if content is None else len(content)) + text(name)
        return say(entry + (b"" if name == b"." else b"\0"))

    def _change(self, operation, path, new=None):
        """0: a new folder, 1: delete a file, 2: rename, 3: delete a folder. -> 0, or the number of the error"""
        if operation == 0:
            if path in self.files:
                return 0x36
            assert path.rpartition(b"\\")[0] in self.files
            self.files[path] = None
            return 0
        if path not in self.files:
            return 0x35
        inside = [k for k in self.files if k.startswith(path + b"\\")]
        assert operation == 2 or (self.files[path] is None) == (operation == 3)
        if operation == 2:
            if new.rpartition(b"\\")[0] != path.rpartition(b"\\")[0]:
                return 0x35                                          # it does not move. It also said 20
            if new in self.files:
                return 0x36
            for k in (path, *inside):
                self.files[new + k[len(path):]] = self.files.pop(k)
            return 0
        assert not inside, "a folder with files: what the real keyboard does then is not known"
        del self.files[path]
        return 0

    def _read(self, data):
        """A file for the computer, with the same messages as in the other direction. The computer answers each one."""
        (path,) = paths(data)
        content = self.files.get(path)
        if content is None:
            return b"\xF0\x43\x50\0\5\x7F\1\1\1\x35\0\0\xF7"
        self.reading = [high(content[i:i + 210]) for i in range(0, len(content), 210)], 0
        return b"\xF0\x43\x50\0\6\1\0" + b"\5" + size(len(content))[1:].rjust(5, b"\0") + b"\5\0\0\0\0\0" + text(path) + b"\0\xF7"

    def _more(self, said):
        packets, n = self.reading
        if said == 3:                                                # the computer has all of it
            assert n > len(packets)
            self.reading = None
            return b"\xF0\x43\x50\0\5\x7F\1\0\1\0\0\0\xF7"
        assert said == 0
        self.reading = packets, n + 1
        if n == len(packets):
            return b"\xF0\x43\x50\0\3\2\xF7"
        body = bytes([2, 2, n % 128]) + packets[n]
        check = (-sum(body) + (n == self.damage)) % 128
        return b"\xF0\x43\x50\1" + bytes([len(body) // 128, len(body) % 128]) + body + bytes([check, 0xF7])

    def _write(self, body):
        say = lambda x: b"\xF0\x43\x50\0\3" + bytes([x]) + b"\xF7"
        if body[:4] == b"\0\6\1\0":
            assert body[4] == 5 and body[10:16] == b"\5\0\0\0\0\0" and body[-1] == 0
            n = body[16] * 128 + body[17]
            path = low(body[18:18 + n])
            assert len(body) == 19 + n and path.endswith(b"\0") and path.count(b"\0") == 1
            total = 0
            for x in body[5:10]:
                total = total * 128 + x
            self.file = {"path": path[:-1], "size": total, "data": b"", "next": 0}
            return say(0)
        assert self.file is not None, "no file is open"
        if body[0] == 1:
            assert body[1] * 128 + body[2] == len(body) - 4 and sum(body[3:]) % 128 == 0 and body[3:5] == b"\2\2"
            assert body[5] == self.file["next"] % 128 and len(body) <= 247
            if self.refuse == self.file["next"]:
                return say(1)
            self.file["next"] += 1
            self.file["data"] += low(body[6:-1])
            return say(0)
        assert body == b"\0\3\2" and len(self.file["data"]) == self.file["size"] and self.file["path"] not in self.files
        if not self.lose:
            self.files[self.file["path"]] = self.file["data"]
        self.file = None
        return say(3)


def paths(data):
    """The texts in a message, one after the other"""
    out = []
    while data:
        n = data[0] * 128 + data[1]
        assert len(data) >= 2 + n
        out.append(low(data[2:2 + n]))
        data = data[2 + n:]
    assert all(x.endswith(b"\0") and x.count(b"\0") == 1 for x in out)
    return [x[:-1] for x in out]


def text(raw, end=b"\0"):
    packed = high(raw + end)
    return bytes([len(packed) // 128, len(packed) % 128]) + packed


class Ports:
    """The MIDI ports of a computer, in place of usb.Ports. instrument: what is on the cable, None: nothing. The keyboard hears its first output only;
    all that it says comes to its one input, also the late answer to a question of before."""

    def __init__(self, instrument=None, others=()):
        self.instrument, self.others, self.busy = instrument, list(others), False
        self.late: list[bytes] = []                    # answers that nobody took yet

    def __call__(self):
        return self

    def names(self):
        mine = ["Digital Keyboard Port 1"] if self.instrument else []
        return self.others + mine, self.others + mine + (["Digital Keyboard Port 2"] if self.instrument else [])

    def open(self, source, target):
        from songtomidi import usb

        if self.busy:
            raise usb.UsbError(usb.IN_USE)
        return _Port(self, source, target)


class _Port:
    def __init__(self, ports, source, target):
        self.ports, self.answers = ports, queue.Queue()
        self.here = source == target == "Digital Keyboard Port 1"
        if self.here and ports.instrument:
            ports.instrument.opens += 1
        if source == "Digital Keyboard Port 1" and ports.instrument and not ports.instrument.boots:
            for x in ports.late:
                self.answers.put(x)
            ports.late.clear()

    def send(self, message):
        if self.here and self.ports.instrument:
            self.answers.put(b"\xF0\x43\x73\x01\xF7")                   # the keyboard also says other things
            answer = self.ports.instrument.answer(message)
            if answer and self.ports.instrument.boots:
                self.ports.late.append(answer)
            elif answer:
                self.answers.put(answer)

    def read(self, wait):
        k = self.ports.instrument
        try:
            return self.answers.get(timeout=wait if self.here and k and not k.silent else min(wait, 0.05))
        except queue.Empty:
            return None

    def plays(self):
        return self.here and self.ports.instrument.plays

    def close(self):
        if self.here and self.ports.instrument:
            self.ports.instrument.opens -= 1
