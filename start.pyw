"""Starts SongToMIDI from this folder (the shortcuts and SongToMIDI.bat / SongToMIDI.command run this file).

It runs the files in src/ directly, so the program in this folder is always the one that starts, also after an
update."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "src"))

if __name__ == "__main__":       # a conversion process reads this file again: it must not start a second window
    from songtomidi.cli import main

    sys.exit(main())
