"""The keyboard on a USB cable (usb.py), with the simulated keyboard (usb_keyboard.py)."""
import sys
import time
from pathlib import Path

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
    assert w.use(lambda k: k.free(0)) == 1061703680
    with pytest.raises(UsbError, match="not on the keyboard any more"):                               # never an empty list
        w.use(lambda k: k.folder(b"0:\\Nothing\\"))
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
    assert w.model == "PSR-SX720" and k.heard == [usb.WHO, usb.CHECK]                              # no connection: it can go on playing
    w.look()
    assert len(k.heard) == 2                                                                      # it is asked one time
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


def test_an_instrument_without_files_is_not_asked_all_the_time(monkeypatch):
    """A digital piano: on Windows, only one program can have its port open. After 5 tries, each pause is 2 times as long."""
    now = [1000.0]
    monkeypatch.setattr(usb.time, "monotonic", lambda: now[0])
    ports = Ports(Instrument())
    ports.busy = True
    w, pauses = watch(ports), []
    for _ in range(12):
        pauses.append(w.next_try - now[0])
        now[0] = w.next_try
        w.look()
    assert pauses[:5] == [10] * 5 and pauses[5:12] == [20, 40, 80, 160, 320, 640, 640]
    ports.others = ["Launchkey"]                               # another device comes: SongToMIDI looks at once, and often again
    w.look()
    assert w.next_try - now[0] == 10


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
    assert time.monotonic() - start < 5 and w.lock.acquire(blocking=False)


def test_a_refused_list_is_not_an_empty_folder():
    """The owner's keyboard, 2026-12-26: "This keyboard has no folder for this file" for each file."""
    for folder in (STYLES, usb.TEXTS):
        k = Instrument()
        w = watch(Ports(k))
        k.starting = 1                                       # it needs a moment: SongToMIDI tries it again by itself
        assert w.use(lambda x, folder=folder: x.send(folder, "a.txt", b"mine")) == "a.txt" and k.files[folder + b"a.txt"] == b"mine"
    k = Instrument()
    del k.files[usb.TEXTS[:-1]]
    with pytest.raises(UsbError, match="has no folder for this file"):
        watch(Ports(k)).use(lambda x: x.send(usb.TEXTS, "a.txt", b"mine"))
    k = Instrument()
    k.starting, before = 1000, dict(k.files)
    with pytest.raises(UsbError):
        watch(Ports(k)).use(lambda x: x.send(STYLES, "a.sty", b"mine"))
    assert k.files == before, "it writes nothing in a folder that it cannot see"


def test_a_keyboard_that_starts_does_not_get_the_wrong_output(monkeypatch):
    """The owner's PSR-SX720 has two outputs and one input. It keeps the questions that come while it starts, and answers all of them later
    (2026-12-26): such an answer can come while SongToMIDI asks the output that never answers."""
    k = Instrument()
    monkeypatch.setattr(usb, "ANSWER_S", 0.1)
    k.boots, ports = True, Ports(k)
    w = watch(ports)
    assert w.model == "" and ports.late
    asked = ports.open

    def second(source, target):                              # it is ready at the moment when the second output is asked
        if target == "Digital Keyboard Port 2":
            k.boots = False
        return asked(source, target)
    ports.open, w.next_try = second, 0
    w.look()
    assert w.at is None
    w.next_try = 0
    w.look()
    assert w.model == "PSR-SX720" and w.at == ("Digital Keyboard Port 1", "Digital Keyboard Port 1")


def test_a_second_try_only_when_nothing_changed(monkeypatch):
    monkeypatch.setattr(usb, "ANSWER_S", 0.1)
    k, tries = Instrument(), []
    w = watch(Ports(k))
    w.at = ("Digital Keyboard Port 1", "Digital Keyboard Port 2")                 # the wrong output: SongToMIDI finds the correct one again
    assert w.use(lambda x: x.free(0)) == 1061703680 and w.at[1] == "Digital Keyboard Port 1"

    def stops(change):
        def step(x):
            tries.append(change)
            if change:
                x.write(STYLES + b"a.sty", b"a")
            k.silent = True
            x.free(0)
        return step
    for change in (True, False):
        with pytest.raises(UsbError, match="did not answer"):
            w.use(stops(change))
    assert tries == [True, False, False]


def test_a_list_that_is_not_complete_makes_the_keyboard_silent():
    """The real keyboard does this: so SongToMIDI reads each list to its end."""
    k = Instrument({rb"0:\SONG\a.mid": b"a"})
    w = watch(Ports(k))
    with pytest.raises(UsbError):
        w.use(lambda x: (x._file(4, b"\x3F" + usb._text(b"0:\\*.*")), x.free(0)))
    assert w.use(lambda x: len(x.folder(b"0:\\"))) == 5                       # a new connection helps


def test_the_messages_of_musicsoft_downloader():
    """The bytes that Yamaha's Musicsoft Downloader sent to the simulated keyboard, 2026-12-26."""
    check = "00 23 00 30 3A 5C 53 54 59 4C 00 45 5C 53 6F 6E 67 54 00 6F 4D 49 44 49 20 63 00 68 65 63 6B 2E 73 74 00 79 00"
    new = "00 20 00 30 3A 5C 53 54 59 4C 00 45 5C 53 6F 6E 67 54 00 6F 4D 49 44 49 20 6E 00 65 77 2E 73 74 79 00"
    box = "00 1F 00 30 3A 5C 53 54 59 4C 00 45 5C 53 6F 6E 67 54 00 6F 4D 49 44 49 20 66 00 6F 6C 64 65 72 00"
    path = STYLES + b"SongToMIDI check.sty"
    k = Instrument({path: bytes(range(256)) * 3})
    w = watch(Ports(k))
    w.use(lambda x: x.make_folder(STYLES + b"SongToMIDI folder"))
    assert w.use(lambda x: x.read(path, 768)) == bytes(range(256)) * 3
    w.use(lambda x: x.rename(path, STYLES + b"SongToMIDI new.sty"))
    w.use(lambda x: x.rename(STYLES + b"SongToMIDI new.sty", path))
    w.use(lambda x: x.delete(path))
    w.use(lambda x: x.delete(STYLES + b"SongToMIDI folder"))
    for message in (f"00 05 00 00 01 {box}", f"00 05 01 00 01 {check}", f"00 05 02 00 01 {check} {new}", f"00 05 03 00 01 {box}",
                    f"00 06 00 01 {check}", "00 03 03"):
        assert k.heard.count(hexes(f"F0 43 50 {message} F7")) == 1, message
    assert k.heard.count(hexes("F0 43 50 00 03 00 F7")) == 5                 # one for the start, and one for each of the 4 packets


@pytest.mark.parametrize("n", [0, 1, 210, 211, 30_000])
def test_a_file_comes_to_the_computer(n):
    data, parts = bytes(i * 13 % 256 for i in range(n)), []
    w = watch(Ports(Instrument({STYLES + b"a.sty": data})))
    assert w.use(lambda k: k.read(STYLES + b"a.sty", n, parts.append)) == data
    assert parts == sorted(parts) and (not n or parts[-1] == 1)


def test_a_file_that_does_not_arrive():
    k = Instrument({STYLES + b"a.sty": b"x" * 1000})
    w = watch(Ports(k))
    for size, name in ((999, b"a.sty"), (1001, b"a.sty"), (5, b"none.sty")):
        with pytest.raises(UsbError, match="did not arrive"):
            w.use(lambda x, size=size, name=name: x.read(STYLES + name, size))
        k.reading = None
    k.damage = 2
    with pytest.raises(UsbError, match="did not arrive correctly"):
        w.use(lambda x: x.read(STYLES + b"a.sty", 1000))


def test_what_the_user_cannot_change():
    files = {rb"0:\Expansion\Pack": None, rb"0:\Expansion\Pack\a.sty": b"a", rb"0:\STYLE\Mine": None, rb"0:\STYLE\Mine\Deep": None,
             rb"0:\STYLE\Mine\Deep\b.sty": b"b", rb"0:\STYLE\c.sty": b"c"}
    k = Instrument(files, stick={b"Songs": None, b"Songs\\d.mid": b"d"})
    w, before = watch(Ports(k)), dict(k.files)
    for path in (b"0:\\STYLE", b"0:\\Expansion", b"0:\\Expansion\\Pack", b"0:\\Expansion\\Pack\\a.sty"):
        with pytest.raises(UsbError, match="cannot change it"):
            w.use(lambda x, path=path: x.delete(path))
        with pytest.raises(UsbError, match="cannot change it"):
            w.use(lambda x, path=path: x.rename(path, b"0:\\STYLE\\new"))
    with pytest.raises(UsbError, match="not on the keyboard any more"):
        w.use(lambda x: x.delete(STYLES + b"none.sty"))
    for change in (lambda x: x.rename(STYLES + b"c.sty", b"0:\\Expansion\\c.sty"), lambda x: x.make_folder(b"0:\\New")):
        with pytest.raises(UsbError, match="cannot put anything"):
            w.use(change)
    for change in (lambda x: x.rename(STYLES + b"c.sty", STYLES + b"MINE"), lambda x: x.make_folder(STYLES + b"mine")):
        with pytest.raises(UsbError, match="this name already"):
            w.use(change)
    assert k.files == before
    w.use(lambda x: x.delete(STYLES + b"Mine"))
    w.use(lambda x: x.delete(b"1:\\Songs"))                                    # a folder of the user on a USB flash drive
    assert set(before) - set(k.files) == {rb"0:\STYLE\Mine", rb"0:\STYLE\Mine\Deep", rb"0:\STYLE\Mine\Deep\b.sty", b"1:\\Songs", b"1:\\Songs\\d.mid"}


def told(k):
    """What the keyboard was asked, without the question "who are you" and the packets of a file"""
    return [m[3:7] if m[4:5] != b"\3" else m[3:6] for m in k.heard if m[:3] == b"\xF0\x43\x50" and m[3] != 1 and m != usb.CHECK]


def test_a_file_goes_in_the_order_that_a_real_keyboard_accepted():
    """The owner's PSR-SX720 took a style in this order (test page 3, 2026-12-25)."""
    k = Instrument()
    w = watch(Ports(k))
    w.use(lambda x: x.send(STYLES, "a.sty", b"x" * 500))
    link, free, first, following, new, end = (hexes(x) for x in (
        "00 00 01 00", "00 05 06 00", "00 05 04 00", "00 05 05 00", "00 06 01 00", "00 03 02"))
    assert told(k) == [link, free, first, following, following, new, end, first, following, following, following, link]


def test_a_keyboard_of_another_model_gets_no_changes(tmp_path, monkeypatch, raw):  # noqa: F811
    """Only the owner's PSR-SX720 showed that it does them. The simulated keyboard refuses each message that is not in the recordings."""
    k = Instrument({b"0:\\STYLE\\Mine": None, STYLES + b"a.sty": b"a"}, identity="430044123402000001", model="PSR-S999")
    b = window(tmp_path, monkeypatch, raw, k)
    files = dict(k.files)
    assert b.keyboard_files("")["can"] == []
    for do in usb.FUNCTIONS:
        with pytest.raises(ApiError, match="cannot do this"):
            b.keyboard_do({"do": do, "path": (STYLES + b"a.sty").hex(), "name": "b", "to": (b"0:\\STYLE\\Mine").hex()})
    assert k.files == files


def test_a_move_is_a_copy_and_then_a_delete(monkeypatch):
    """The real keyboard refuses a rename into another folder."""
    songs, box = b"0:\\SONG\\", STYLES + b"Box"
    files = {box: None, box + b"\\Deep": None, box + b"\\Deep\\a.sty": bytes(range(256)) * 3, box + b"\\b.sty": b"b"}
    k = Instrument(files)
    w = watch(Ports(k))
    w.use(lambda x: x.move(box, songs + b"Box"))
    assert {p: c for p, c in k.files.items() if b"Box" in p} == {songs + p[len(STYLES):]: c for p, c in files.items()}
    before = dict(k.files)
    for change in ({"damage": 2}, {"lose": True}, {"refuse": 1}):               # a problem in the middle: all is in the old place
        vars(k).update({"damage": None, "lose": False, "refuse": None, **change})
        with pytest.raises(UsbError):
            w.use(lambda x: x.move(songs + b"Box", box))
        assert {p: c for p, c in k.files.items() if p.startswith(songs)} == {p: c for p, c in before.items() if p.startswith(songs)}
    vars(k).update({"damage": None, "lose": False, "refuse": None})
    monkeypatch.setattr(usb, "BIGGEST", 100)
    with pytest.raises(UsbError, match="too large"):
        w.use(lambda x: x.move(songs + b"Box\\Deep\\a.sty", STYLES + b"a.sty"))
    assert STYLES + b"a.sty" not in k.files and songs + b"Box\\Deep\\a.sty" in k.files


def test_the_log_has_the_messages_before_a_problem(caplog, monkeypatch):
    monkeypatch.setattr(usb, "ANSWER_S", 0.1)
    k = Instrument({STYLES + b"my secret song.sty": b"a"})
    w = watch(Ports(k))

    def stop(x):
        x.free(0)
        k.silent = x.changed = True
        x.folder(STYLES)
    with pytest.raises(UsbError, match="did not answer. Switch it off and on"):
        w.use(stop)
    assert "> 00 05 06 00 00 | < 00 05 06 01" in caplog.text and "> 00 05 04 00 3f" in caplog.text and "secret" not in caplog.text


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
    b.yamaha_choice_keep({"shift": 3})
    assert not sent(b)                                                                                 # the user changed it after that
    b.yamaha_choice_keep({"shift": 2})
    assert sent(b)
    assert b.keyboard_send({})["name"] != r["name"] and len([p for p in k.files if p.endswith(b".sty")]) == 2
    entry = b.entry
    show(b, finished(tmp_path, raw, "Other"), Song("Other", "", "", 3.0, "https://y"))
    assert not sent(b)
    b.history_open(entry)
    assert sent(b)


def test_the_window_knows_the_keyboard(tmp_path, monkeypatch, raw):  # noqa: F811
    b = window(tmp_path, monkeypatch, raw, Instrument({b"0:\\STYLE\\Mine": None, b"0:\\STYLE\\Mine\\a.sty": b"abc"}))
    here = {"model": "PSR-SX720", "keyboard": "PSR-SX720", "copied": None}
    assert b.ping()["keyboard"] == b.hello()["keyboard"] == here
    r = b.keyboard_files("")
    assert r["can"] == list(usb.FUNCTIONS)
    (drive,) = r["drives"]
    assert drive["name"] == "USER" and drive["free"] == 1061703680
    style = next(r for r in drive["folders"] if r["name"] == "STYLE")
    assert style["folder"] and style["fixed"]
    (mine,) = b.keyboard_files(style["path"])["folders"][0]["rows"]
    assert b.keyboard_files(mine["path"]) == {"files": [], "folders": [{"path": mine["path"], "free": 1061703680, "rows": [
        {"name": "a.sty", "path": b"0:\\STYLE\\Mine\\a.sty".hex(), "folder": False, "bytes": 3, "fixed": False, "takes": False}]}]}
    assert style["takes"] and mine["takes"] and not next(r for r in drive["folders"] if r["name"] == "Expansion")["takes"]
    for bad in ("zz", b"STYLE".hex(), b"0:\\STYLE\\".hex(), b"0:\\".hex(), b"0:\\A\nB".hex(), b"0:\\STYLE\\*.*".hex(), b"0:\\STYLE\\..\\SONG".hex()):
        with pytest.raises(ApiError, match="no such file or folder"):
            b.keyboard_files(bad)
        with pytest.raises(ApiError, match="no such file or folder"):
            b.keyboard_do({"do": "delete", "path": bad})
    for model, value in (("PSR-SX720+", "PSR-SX720"), ("PSR-S999", "other"), ("Genos2", "Genos2")):
        b.usb.model = model
        assert b.ping()["keyboard"] == {"model": model, "keyboard": value, "copied": None}


def test_the_window_changes_the_files_of_the_keyboard(tmp_path, monkeypatch, raw):  # noqa: F811
    mine = b"0:\\STYLE\\Mine"
    k = Instrument({mine: None, mine + b"\\a.sty": b"abc", STYLES + b"b.sty": bytes(range(256)) * 9})
    b = window(tmp_path, monkeypatch, raw, k)
    b.settings.last_output_dir = tmp_path / "Music"

    def do(what, path, **more):
        return b.keyboard_do({"do": what, "path": path.hex(), **more})

    def names(folder):
        return [r["name"] for r in folder["rows"]]

    assert b.keyboard_files("")["can"] == list(usb.FUNCTIONS)
    r = do("copy", STYLES + b"b.sty")
    again = do("copy", STYLES + b"b.sty")["name"]
    assert (r["name"], again) == ("b.sty", "b (2).sty")
    assert all((Path(r["folder"]) / x).read_bytes() == k.files[STYLES + b"b.sty"] for x in (r["name"], again)) and b.copied is None
    shown = []
    monkeypatch.setattr("songtomidi.app.open_folder", shown.append)
    b.open_folder({"kind": "keyboard"})
    assert shown == [str(Path(r["folder"]) / again)]
    r = do("rename", STYLES + b"b.sty", name="Für / Elise ")
    (style,) = r["folders"]
    assert bytes.fromhex(r["path"]) == STYLES + b"Fur   Elise.sty"
    assert style["path"] == b"0:\\STYLE".hex() and names(style) == ["Mine", "Fur   Elise.sty"]
    (style,) = do("rename", STYLES + b"Fur   Elise.sty", name="x" * 80)["folders"]
    long = "x" * 46 + ".sty"
    assert names(style) == ["Mine", long]
    folders = {bytes.fromhex(f["path"]): names(f) for f in do("move", STYLES + long.encode(), to=mine.hex())["folders"]}
    assert folders == {b"0:\\STYLE": ["Mine"], mine: ["a.sty", long]}
    (inside,) = do("folder", mine, name="Waltz")["folders"]
    assert names(inside) == ["Waltz", "a.sty", long]
    for to in (mine, mine + b"\\Waltz"):
        with pytest.raises(ApiError, match="into itself"):
            do("move", mine, to=to.hex())
    with pytest.raises(ApiError, match="Type a name"):
        do("rename", mine, name=" ?* ")
    with pytest.raises(ApiError, match="cannot change it"):
        do("delete", b"0:\\STYLE")
    assert names(do("delete", mine)["folders"][0]) == [] and not [p for p in k.files if p.startswith(mine)]
    with pytest.raises(ApiError, match="not on the keyboard any more"):
        do("copy", mine)
    k.files[STYLES + b"large.wav"] = b"x" * 3
    monkeypatch.setattr(usb, "BIGGEST", 2)
    with pytest.raises(ApiError, match="too large"):
        do("copy", STYLES + b"large.wav")
    b.usb.at, b.usb.model = None, ""
    with pytest.raises(ApiError, match="not connected"):
        do("copy", STYLES + b"large.wav")


def test_a_style_that_left_its_place_can_be_sent_again(tmp_path, monkeypatch, raw):  # noqa: F811
    k = Instrument({b"0:\\STYLE\\Mine": None})
    b = window(tmp_path, monkeypatch, raw, k)
    path = STYLES + b.keyboard_send({})["name"].encode()
    entry = b.entry
    assert sent(b) and b.keyboard_do({"do": "delete", "path": (STYLES + b"Mine").hex()})["files"] == [] and sent(b)
    r = b.keyboard_do({"do": "delete", "path": path.hex()})
    assert not sent(b) and not next(f for f in r["files"] if f["kind"] == "style")["sent"] and b.history_list()["songs"][0]["unsaved"]
    b.keyboard_send({})
    show(b, finished(tmp_path, raw, "Other"), Song("Other", "", "", 3.0, "https://y"))
    assert b.keyboard_do({"do": "rename", "path": path.hex(), "name": "New"})["files"] == []        # it is of another song
    b.history_open(entry)
    assert not sent(b)


def test_a_change_on_the_keyboard_itself_shows_but_never_stops_the_music(tmp_path, monkeypatch, raw):  # noqa: F811
    k = Instrument()
    b = window(tmp_path, monkeypatch, raw, k)
    path, style = STYLES + b.keyboard_send({})["name"].encode(), b"0:\\STYLE".hex()
    assert b.keyboard_files(style, calm=True)["files"] == [] and sent(b)
    del k.files[path]
    k.files[STYLES + b"Mine"] = None
    k.plays, heard = True, len(k.heard)
    with pytest.raises(ApiError) as e:
        b.keyboard_files(style, calm=True)
    assert e.value.code == "playing" and len(k.heard) == heard and k.opens == 0 and sent(b)          # no message went to the keyboard
    k.plays = False
    r = b.keyboard_files(style, calm=True)
    assert [x["name"] for x in r["folders"][0]["rows"]] == ["Mine"]
    assert not next(f for f in r["files"] if f["kind"] == "style")["sent"] and not sent(b)            # the user deleted it: it can be sent again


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


def test_messages_in_pieces(monkeypatch):
    """Some drivers of Windows give a long message in pieces, or two together, and a time message (F8 to FF) can be in the middle."""
    monkeypatch.setitem(sys.modules, "rtmidi", Library(Instrument()))
    port = usb.Port("Digital Keyboard Port 1", "Digital Keyboard Port 1")
    for piece in ("F0 43", "50 FE 00", "00 F7 F0 43 73", "FE", "01 F7", "90 3C 40", "F0 11", "B0 07 40", "05 F7", "F0 7E F7 F0 7D F7"):
        port._hear(list(hexes(piece)))
    got = []
    while not port.answers.empty():
        got.append(port.read(0))
    assert got == [hexes(x) for x in ("F0 43 50 00 00 F7", "F0 43 73 01 F7", "F0 7E F7", "F0 7D F7")]
