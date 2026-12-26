"""The keyboard on the USB cable through the real MIDI system of a Mac (CoreMIDI), with a simulated keyboard in another process. GitHub runs it on
its Macs (.github/workflows/computers.yml)."""
import ast
import subprocess
import sys
import time
from pathlib import Path

import pytest

from songtomidi.usb import STYLES, UsbError, Watcher

pytestmark = pytest.mark.skipif(sys.platform != "darwin", reason="it needs the MIDI system of a Mac")


def wait_for(what, seconds=20):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if what():
            return True
        time.sleep(0.1)
    return False


def plug_in():
    script = Path(__file__).with_name("virtual_keyboard.py")
    k = subprocess.Popen([sys.executable, str(script)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    assert k.stdout.readline().strip() == "ready"
    return k


def test_a_keyboard_that_is_connected_while_the_program_runs():
    pytest.importorskip("rtmidi")
    w = Watcher()
    w.start()                                              # as the program does it: in its own thread
    time.sleep(3)
    assert w.model == ""
    for content in (b"first" * 20, bytes(i * 7 % 256 for i in range(60_000))):          # the second time: connected again
        k = plug_in()
        try:
            assert wait_for(lambda: w.model == "PSR-SX720"), "the Mac did not show the keyboard to the program"
            assert [e.title for e in w.use(lambda x: x.folder(b"0:\\"))] == ["Expansion", "MULTI PAD", "SONG", "STYLE", "TEXT"]
            start = time.monotonic()
            assert w.use(lambda x, c=content: x.send(STYLES, "a.sty", c)) == "a.sty"
            print(len(content), "bytes in", round(time.monotonic() - start, 2), "s")
            w.use(lambda x: x.make_folder(STYLES + b"Box"))
            w.use(lambda x: x.rename(STYLES + b"a.sty", STYLES + b"b.sty"))
            w.use(lambda x: x.move(STYLES + b"b.sty", STYLES + b"Box\\b.sty"))
            assert w.use(lambda x, c=content: x.read(STYLES + b"Box\\b.sty", len(c))) == content
            print("files", file=k.stdin, flush=True)
            assert ast.literal_eval(k.stdout.readline())[(STYLES + b"Box\\b.sty").decode()] == len(content)
        finally:
            k.kill()
            k.wait()
        assert wait_for(lambda: w.model == ""), "the program did not see that the keyboard is gone"
        with pytest.raises(UsbError, match="not connected"):
            w.use(lambda x: x.free(0))
