"""The simulated keyboard (usb_keyboard.py) behind real MIDI ports of a Mac, in its own process: `python tests/virtual_keyboard.py`. The Mac shows its
ports as the ones of a keyboard on a USB cable. It ends when its input ends. test_usb_mac.py uses it."""
import sys
import time

import rtmidi
from usb_keyboard import Instrument

NAME = "Digital Keyboard Port 1"


def main():
    k = Instrument({rb"0:\SONG\a.mid": b"a" * 5000})
    to_computer, from_computer = rtmidi.MidiOut(name=NAME), rtmidi.MidiIn(name=NAME)
    from_computer.ignore_types(sysex=False, timing=True, active_sense=True)

    def hear(event, _data):
        answer = k.answer(bytes(event[0]))
        if answer:
            to_computer.send_message(b"\xFE")                # a real keyboard says all the time that it is there
            to_computer.send_message(answer)
    from_computer.set_callback(hear)
    to_computer.open_virtual_port(NAME)
    from_computer.open_virtual_port(NAME)
    second = rtmidi.MidiIn(name=NAME)                      # the second output of the computer, which never answers
    second.open_virtual_port("Digital Keyboard Port 2")
    print("ready", flush=True)
    for line in sys.stdin:                                 # "files": what the keyboard has now
        time.sleep(0.05)
        print({p.decode(): len(c) for p, c in k.files.items() if c is not None} if line.strip() == "files" else "?", flush=True)


if __name__ == "__main__":
    main()
