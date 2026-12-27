"""The files that the user can save from a result, in the window. SongToMIDI keeps the result (pipeline._keep, history.py) and saves nothing by
itself: the user chooses the kinds of file and the folder.

- midi: all tracks, for a music program.
- style: the style file for a Yamaha keyboard (stylefile.py).
- lyrics: the lyrics with the chords above the words, as a text file (lyrics.py).
- app: the MIDI file for Yamaha's app MIDI Song to Style (yamaha.midi).
- score: the score sheet as MusicXML (score.to_musicxml).
- mp3: the recording, moved so that it plays in time with the MIDI file.
- tracks: a folder with the sound of each instrument, one WAV file each, moved in the same way.
"""
from __future__ import annotations

import errno
import os
import shutil
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

from .system import free_bytes, replace_file, write_whole

KINDS = ("midi", "style", "lyrics", "app", "score", "mp3", "tracks")
CHANGE = ("style", "lyrics", "app", "score")          # the user can change these after a save: then the file on the disk is old
BLOCK = 1 << 16
FULL_BYTES = 20_000_000                               # less free space than this: a file that could not be made did not fit


@dataclass
class Result:
    """What a finished conversion has for the files."""
    midi: Callable[[], bytes]
    folder: Path                                  # where the sounds are
    kept: dict = field(default_factory=dict)      # pipeline._keep
    yamaha: dict | None = None
    choice: dict = field(default_factory=dict)    # the choices on the keyboard style page
    score: dict | None = None                     # with the parts that the user chose
    lyrics: Callable[[], str] | None = None       # None: the song has no chords
    tags: dict = field(default_factory=dict)      # title, artist and album for the MP3 file

    def recording(self) -> str:
        """The audio file of the song: kept here, or the user's own file. "": it is not there any more."""
        name = self.kept.get("song") or ""
        path = name if os.path.isabs(name) else str(self.folder / name)
        return path if name and os.path.isfile(path) else ""

    def sounds(self) -> dict[str, Path]:
        """{the name of the instrument track: its sound}"""
        from .merge import stem_title

        names = {**{stem_title(k): f for k, f in (self.kept.get("files") or {}).items() if k != "song"}, **(self.kept.get("parts") or {})}
        return {name: self.folder / f for name, f in names.items() if (self.folder / f).is_file()}

    def kinds(self) -> list[str]:
        """The kinds of file that this result can give."""
        have = {"midi": True, "style": bool(self.yamaha), "lyrics": bool(self.lyrics), "app": bool(self.yamaha), "score": bool(self.score),
                "mp3": bool(self.recording()), "tracks": bool(self.sounds()) and "shift" in self.kept}
        return [k for k in KINDS if have[k]]


def file_name(kind: str, song: str) -> str:
    """song: the name of the MIDI file without ".mid"."""
    from . import stylefile

    ends = {"midi": ".mid", "lyrics": " - lyrics and chords.txt", "app": " (Yamaha).mid", "score": ".musicxml", "mp3": ".mp3",
            "tracks": " - instrument sounds"}
    return stylefile.file_name(song) if kind == "style" else song + ends[kind]


def write(kind: str, path: str, result: Result):
    """Save one kind of file. An OSError when the file cannot be written, a ValueError when the choices do not give a style."""
    if kind == "tracks":
        _tracks(Path(path), result)
        return
    if kind == "mp3":
        from .audio import to_mp3

        write_whole(path, lambda tmp: _made(tmp, lambda: to_mp3(result.recording(), tmp, result.tags, result.kept.get("shift") or 0.0)))
        return
    if kind == "midi":
        content = result.midi()
    elif kind == "style":
        from .stylefile import style

        content = style(result.yamaha, result.choice)
    elif kind == "app":
        from .yamaha import midi

        content = midi(result.yamaha, result.choice)
    elif kind == "lyrics":
        content = result.lyrics().encode("utf-8")
    else:
        from .score import to_musicxml

        content = to_musicxml(result.score)
    write_whole(path, content)


def _made(path, make):
    """make(). A program that writes a sound file does not say that the disk is full, and the space is free again when the part of the file is
    deleted: so SongToMIDI looks before that."""
    try:
        make()
    except Exception as e:
        left = free_bytes(Path(path).parent)
        if left is not None and left < FULL_BYTES:
            raise OSError(errno.ENOSPC, "The disk is full") from e
        raise


def _tracks(folder: Path, result: Result):
    """All the files or none: they are written next to the folder, which then gets its name."""
    partial = Path(f"{folder}.{os.getpid()}.part")
    shift = result.kept.get("shift") or 0.0
    try:
        partial.mkdir(parents=True, exist_ok=True)
        with ThreadPoolExecutor(3) as pool:
            _made(partial, lambda: list(pool.map(lambda x: _to_wav(x[1], partial / f"{x[0]}.wav", shift), result.sounds().items())))
        replace_file(partial, folder)
    except BaseException:
        shutil.rmtree(partial, ignore_errors=True)
        raise


def _to_wav(src: Path, dst: Path, shift: float):
    """The sound as a WAV file that starts `shift` seconds later (silence before it), or earlier (the start is cut)."""
    import numpy as np
    import soundfile as sf

    with sf.SoundFile(str(src)) as f, sf.SoundFile(str(dst), "w", f.samplerate, f.channels, "PCM_16") as out:
        move = round(shift * f.samplerate)
        if move > 0:
            out.write(np.zeros((move, f.channels), np.float32))
        else:
            f.seek(min(-move, f.frames))
        for block in f.blocks(BLOCK, dtype="float32", always_2d=True):
            out.write(block)
