"""Starts SongToMIDI from this folder (the shortcuts and SongToMIDI.bat / SongToMIDI.command run this file).

It runs the files in src/ directly, so the program in this folder is always the one that starts, also after the
folder was moved or updated."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "src"))

from songtomidi.cli import main  # noqa: E402

sys.exit(main())
