"""The keyboard on a USB cable (usb.py), with the simulated keyboard (usb_keyboard.py)."""
import sys
import time

import pytest
from test_history import finished, raw, show  # noqa: F401  (raw is a fixture)
from test_yamaha import backend, save
from usb_keyboard import Instrument, Ports

from songtomidi import stylefile, usb
from songtomidi.gui.server import ApiError
from songtomidi.search import Song
from songtomidi.usb import STYLES, UsbError, Watcher


def hexes(text):
    return bytes.fromhex(text)


def watch(ports):
    w = Watcher(ports)
    w.ports = ports()
    w.look()
    return w


def test_the_messages_are_the_ones_of_the_recording():
    """Bytes of the PSR-SX720 and of Yamaha's app, 2026-12-25."""
    assert usb.pack(b"0:\\STYLE\\*.*\0") == hexes("00 30 3A 5C 53 54 59 4C 00 45 5C 2A 2E 2A 00")
    assert usb.number(5462) == hexes("05 00 00 00 2A 56") and usb.number(0) == hexes("05 00 00 00 00 00")
    assert usb._number(hexes("05 03 7A 21 20 00"), 0) == (1061703680, 6)
    assert usb._text(b"0:\\STYLE\\Test one.sty") == hexes("00 1A 00 30 3A 5C 53 54 59 4C 00 45 5C 54 65 73 74 20 00 6F 6E 65 2E 73 74 79 00 00")
    date = "32 30 32 34 20 31 20 31 20 30 20 37 35 36"
    entry = usb._entry(hexes(f"F0 43 50 00 05 05 01 11 {date} 02 20 00 00 0C 00 45 78 70 61 6E 73 69 00 6F 6E 00 00 F7"))
    assert (entry.title, entry.folder, entry.size) == ("Expansion", True, 4096)
    song = usb._entry(hexes(f"F0 43 50 00 05 05 01 00 {date} 02 5C 41 00 06 00 61 2E 6D 69 64 00 00 F7"))
    assert (song.title, song.folder, song.size) == ("a.mid", False, 11841)


@pytest.mark.parametrize("n", [0, 1, 6, 7, 8, 209, 210, 211, 1000])
def test_packing_goes_both_ways(n):
    data = bytes((i * 37 + n) % 256 for i in range(n))
    assert usb.unpack(usb.pack(data)) == data and all(x < 128 for x in usb.pack(data))


def test_a_style_goes_to_the_keyboard():
    k = Instrument()
    w = watch(Ports(k))
    assert w.model == "PSR-SX720"
    content = bytes(i * 7 % 256 for i in range(40_001))                      # more than 128 packets: their number starts again at 0
    assert w.use(lambda x: x.send(STYLES, "Africa - TOTO.sty", content)) == "Africa - TOTO.sty"
    assert k.files[STYLES + b"Africa - TOTO.sty"] == content
    assert w.use(lambda x: x.send(STYLES, "africa - toto.sty", b"new")) == "africa - toto 2.sty"       # it never replaces a file
    assert k.files[STYLES + b"Africa - TOTO.sty"] == content and k.opens == 0 and not k.connected


def test_the_contents_of_the_keyboard():
    files = {rb"0:\STYLE\b.sty": b"x" * 300, rb"0:\STYLE\Mine": None, rb"0:\STYLE\Mine\a.sty": b"y", "0:\\STYLE\\Ärger.sty".encode(): b"z" * 20_000}
    w = watch(Ports(Instrument(files, stick={b"old.mid": b"m" * 12})))
    assert [e.title for e in w.use(lambda k: k.folder(b"0:\\"))] == ["Expansion", "MULTI PAD", "SONG", "STYLE", "TEXT"]
    assert [(e.title, e.folder, e.size) for e in w.use(lambda k: k.folder(STYLES))] == [
        ("Mine", True, 4096), ("b.sty", False, 300), ("Ärger.sty", False, 20_000)]
    assert w.use(lambda k: [e.title for e in k.folder(b"0:\\STYLE\\Mine\\")]) == ["a.sty"]
    assert w.use(lambda k: k.folder(b"0:\\Nothing\\")) == [] and w.use(lambda k: k.free(0)) == 1061703680
    assert w.use(lambda k: ([k.drive(n) for n in range(2)], [e.title for e in k.folder(b"1:\\")])) == (["USER", "USB1"], ["old.mid"])
    assert watch(Ports(Instrument())).use(lambda k: (k.folder(b"0:\\") and k.drive(1), k.free(0))) == ("", 1061703680)


def test_a_keyboard_comes_and_goes():
    ports = Ports()
    w = watch(ports)
    assert w.model == ""
    with pytest.raises(UsbError, match="not connected"):
        w.use(lambda k: k.model())
    ports.instrument = k = Instrument()
    w.look()
    assert w.model == "PSR-SX720" and not any(m[:3] == b"\xF0\x43\x50" for m in k.heard)          # a known model can go on playing
    w.look()
    assert len(k.heard) == 1                                                                      # it is asked one time
    ports.instrument = None
    w.look()
    assert w.model == "" and w.at is None
    ports.instrument = Instrument(identity="430044123402000001", model="PSR-S999")
    w.look()
    assert w.model == "PSR-S999" and not ports.instrument.connected                              # another model says its name


def test_other_midi_devices_stay_alone():
    ports = Ports(None, others=["Launchkey"])
    w = watch(ports)
    assert w.model == "" and usb.VIRTUAL.search("IAC Driver Bus 1") and not usb.VIRTUAL.search("Digital Keyboard Port 1")
    ports.instrument = Instrument()
    w.look()
    assert w.model == "PSR-SX720" and w.at == ("Digital Keyboard Port 1", "Digital Keyboard Port 1")


def test_a_keyboard_that_another_program_uses(monkeypatch):
    ports = Ports(Instrument())
    ports.busy = True
    w = watch(ports)
    assert w.model == ""
    ports.busy = False
    w.look()
    assert w.model == ""                                       # it does not ask all the time
    w.next_try = 0
    w.look()
    assert w.model == "PSR-SX720"
    ports.busy = True
    with pytest.raises(UsbError, match="Another program"):
        w.use(lambda k: k.model())


def test_problems_of_a_transfer(monkeypatch):
    monkeypatch.setattr(usb, "ANSWER_S", 0.2)
    for change, words in (({"refuse": 3}, "did not take"), ({"lose": True}, "did not keep"), ({"room": 500_000}, "no space")):
        k = Instrument()
        vars(k).update(change)
        w = watch(Ports(k))
        with pytest.raises(UsbError, match=words):
            w.use(lambda x: x.send(STYLES, "a.sty", b"s" * 2000))
        assert STYLES + b"a.sty" not in k.files and not k.connected and k.opens == 0
    ports = Ports(Instrument())
    w = watch(ports)

    def pull(k):
        ports.instrument = None                              # the cable is pulled out
        return k.folder(STYLES)
    start = time.monotonic()
    with pytest.raises(UsbError, match="did not answer"):
        w.use(pull)
    assert time.monotonic() - start < 2 and w.lock.acquire(blocking=False)


def test_a_list_that_is_not_complete_makes_the_keyboard_silent():
    """The real keyboard does this: so SongToMIDI reads each list to its end."""
    k = Instrument({rb"0:\SONG\a.mid": b"a"})
    w = watch(Ports(k))
    with pytest.raises(UsbError):
        w.use(lambda x: (x._file(4, b"\x3F" + usb._text(b"0:\\*.*")), x.free(0)))
    assert w.use(lambda x: len(x.folder(b"0:\\"))) == 5                       # a new connection helps


def test_no_midi_on_this_computer():
    def broken():
        raise ImportError("no rtmidi")
    w = Watcher(broken)
    w._run()
    assert w.model == ""


# ---- the window ----------------------------------------------------------------------------------------------------------

def window(tmp_path, monkeypatch, raw, instrument):  # noqa: F811
    b = backend(tmp_path, monkeypatch, raw)
    b.usb = watch(Ports(instrument))
    show(b, finished(tmp_path, raw), Song("Dreams", "Band", "", 30.0, "https://youtu.be/1"))
    return b


def sent(b):
    return next(f for f in b.snapshot([])["final"]["files"] if f["kind"] == "style")["sent"]


def test_the_window_sends_the_style(tmp_path, monkeypatch, raw):  # noqa: F811
    k = Instrument()
    b = window(tmp_path, monkeypatch, raw, k)
    assert not sent(b) and b.history_list()["songs"][0]["unsaved"]
    r = b.keyboard_send({"choice": {"shift": 2, "keyboard": "PSR-SX720"}})
    path = STYLES + r["name"].encode()
    assert k.files[path] == stylefile.style(raw, {"shift": 2}) and r["name"].endswith(".sty")
    style = next(f for f in r["files"] if f["kind"] == "style")
    assert style["sent"] and style["name"] == "" and not list(tmp_path.rglob("*.sty"))                 # it needs no file on the computer
    assert not b.history_list()["songs"][0]["unsaved"] and b._unsaved() is None
    assert not b.yamaha_choice_keep({"shift": 3})["sent"] and not sent(b)                              # the user changed it after that
    assert b.yamaha_choice_keep({"shift": 2})["sent"] and b.yamaha()["sent"]
    assert b.keyboard_send({})["name"] != r["name"] and len([p for p in k.files if p.endswith(b".sty")]) == 2
    entry = b.entry
    show(b, finished(tmp_path, raw, "Other"), Song("Other", "", "", 3.0, "https://y"))
    assert not sent(b)
    b.history_open(entry)
    assert sent(b)


def test_the_window_knows_the_keyboard(tmp_path, monkeypatch, raw):  # noqa: F811
    b = window(tmp_path, monkeypatch, raw, Instrument({b"0:\\STYLE\\Mine": None, b"0:\\STYLE\\Mine\\a.sty": b"abc"}))
    assert b.ping()["keyboard"] == b.hello()["keyboard"] == {"model": "PSR-SX720", "keyboard": "PSR-SX720"}
    (drive,) = b.keyboard_files("")["drives"]
    assert drive["name"] == "USER" and drive["free"] == 1061703680
    style = next(r for r in drive["rows"] if r["name"] == "STYLE")
    (mine,) = b.keyboard_files(style["folder"])["rows"]
    assert b.keyboard_files(mine["folder"])["rows"] == [{"name": "a.sty", "folder": "", "bytes": 3, "add": ""}]
    for bad in ("zz", b"STYLE".hex(), b"0:\\STYLE".hex(), b"0:\\\\".hex(), b"0:\\A\nB\\".hex()):
        with pytest.raises(ApiError, match="no such folder"):
            b.keyboard_files(bad)
    for model, value in (("PSR-SX720+", "PSR-SX720"), ("PSR-S999", "other"), ("Genos2", "Genos2")):
        b.usb.model = model
        assert b.ping()["keyboard"] == {"model": model, "keyboard": value}


def test_the_user_adds_files_to_the_folders_of_the_keyboard(tmp_path, monkeypatch, raw):  # noqa: F811
    k = Instrument({b"0:\\STYLE\\Mine": None, b"0:\\STYLE\\Mine\\a.sty": b"abc", b"0:\\SYSTEM": None}, stick={b"SONG": None})
    b = window(tmp_path, monkeypatch, raw, k)
    user, stick = b.keyboard_files("")["drives"]
    folders = {r["name"]: r for r in user["rows"]}
    assert {n for n, r in folders.items() if r["add"]} == {"SONG", "STYLE", "TEXT", "MULTI PAD"} and folders["SONG"]["add"].startswith(".mid,")
    (mine,) = b.keyboard_files(folders["STYLE"]["folder"])["rows"]

    def add(folder, name, content=b"x" * 500, size=None):
        return b.keyboard_add(folder, name, lambda n: content[:n], len(content) if size is None else size)
    got = add(mine["folder"], "C:\\Me\\Früh am Morgen.STY")
    assert got["name"] == "Fruh am Morgen.sty" and [r["name"] for r in got["rows"]] == ["a.sty", "Fruh am Morgen.sty"]
    assert k.files[b"0:\\STYLE\\Mine\\Fruh am Morgen.sty"] == b"x" * 500
    assert add(mine["folder"], "A.sty")["name"] == "A 2.sty" and k.files[b"0:\\STYLE\\Mine\\a.sty"] == b"abc"          # it never replaces a file
    assert add(stick["rows"][0]["folder"], "waltz.mid")["name"] == "waltz.mid" and b"1:\\SONG\\waltz.mid" in k.files
    before = dict(k.files)
    for folder, name, more, words in (
            (folders["SYSTEM"]["folder"], "a.sty", {}, "does not add"), (b"0:\\".hex(), "a.sty", {}, "does not add"),
            (folders["STYLE"]["folder"], "a.exe", {}, "that end with .sty or .sst or .prs"), (folders["STYLE"]["folder"], "sty", {}, "that end with"),
            (folders["SONG"]["folder"], "a.mid", {"content": b""}, "empty"), (folders["SONG"]["folder"], "a.mid", {"size": 30 << 20}, "20 MB"),
            (folders["SONG"]["folder"], "a.mid", {"size": 900}, "completely"),
            (b"0:\\STYLE\\Gone\\".hex(), "a.sty", {}, "no folder"), ("zz", "a.sty", {}, "no such")):
        with pytest.raises(ApiError, match=words):
            add(folder, name, **more)
    assert k.files == before and not k.connected and not b.save_lock.locked()


def test_no_keyboard_and_no_style(tmp_path, monkeypatch, raw):  # noqa: F811
    b = window(tmp_path, monkeypatch, raw, None)
    assert b.ping()["keyboard"] is None
    for step in (lambda: b.keyboard_send({}), lambda: b.keyboard_files("")):
        with pytest.raises(ApiError, match="not connected") as e:
            step()
        assert e.value.code == "keyboard" and not b.save_lock.locked()
    with pytest.raises(ApiError, match="no buttons"):
        b.keyboard_send({"choice": {"sections": [{"name": "Nothing", "bar": 0}]}})
    b.save_prefs({"keyboard": "none"})
    with pytest.raises(ApiError, match="no keyboard style"):
        b.keyboard_send({})
    b.usb = None                                               # no MIDI on this computer
    assert b.ping()["keyboard"] is None
    save(b, tmp_path / "Music", "midi")


# ---- the MIDI library ------------------------------------------------------------------------------------------------------

class Library:
    """A stand-in for the module rtmidi: two ports of a keyboard, and what the program does with them."""

    class RtMidiError(Exception):
        pass

    def __init__(self, instrument):
        library = self
        self.open, self.busy, self.broken, self.names = [], False, False, ["Digital Keyboard Port 1"]
        self.callback = None

        class Side:
            def __init__(self):
                self.port = None

            def get_ports(self):
                return ["IAC Driver Bus 1", *library.names]

            def open_port(self, n):
                if library.busy:
                    raise library.RtMidiError("in use")
                self.port = self.get_ports()[n]
                library.open.append(self)

            def close_port(self):
                if self in library.open:
                    library.open.remove(self)

            def delete(self):
                assert self not in library.open

        class MidiIn(Side):
            def ignore_types(self, sysex=True, timing=True, active_sense=True):
                assert not sysex and timing and active_sense

            def set_callback(self, func, data=None):
                library.callback = lambda message: func((list(message), 0.0), data)

        class MidiOut(Side):
            def send_message(self, message):
                assert self.port == "Digital Keyboard Port 1"
                if library.broken:
                    raise library.RtMidiError("no device")
                answer = instrument.answer(bytes(message))
                if answer:
                    library.callback(answer)
        self.MidiIn, self.MidiOut = MidiIn, MidiOut


def test_the_midi_library(monkeypatch):
    k = Instrument()
    library = Library(k)
    monkeypatch.setitem(sys.modules, "rtmidi", library)
    monkeypatch.setattr(usb, "_let_the_mac_look", lambda: None)
    w = Watcher()
    w.ports = w.make_ports()
    assert w.ports.names() == (["Digital Keyboard Port 1"], ["Digital Keyboard Port 1"])
    w.look()
    assert w.model == "PSR-SX720" and not library.open
    assert w.use(lambda x: x.send(STYLES, "a.sty", b"abc" * 500)) == "a.sty" and not library.open
    library.busy = True
    with pytest.raises(UsbError, match="Another program"):
        w.use(lambda x: x.free(0))
    library.busy, library.broken = False, True
    with pytest.raises(UsbError, match="not connected"):
        w.use(lambda x: x.free(0))
    library.broken, library.names = False, []
    with pytest.raises(UsbError, match="not connected"):       # pulled out a moment ago
        w.use(lambda x: x.free(0))
    w.look()
    assert w.model == "" and not library.open
