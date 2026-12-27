"""The questions before the run (song, quality, what to keep, where to save) and the live screen during it."""
from __future__ import annotations

import html
import logging
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

from rich.console import Console
from rich.markup import escape
from rich.panel import Panel
from rich.text import Text

from . import screen
from .hardware import Hardware
from .pipeline import COMBINE_RATE, DRUMS_WORK, HARMONY
from .search import (
    Searcher,
    Song,
    SongError,
    clock,
    is_network_error,
    looks_like_file,
    looks_like_missing_file,
    looks_like_url,
    make_completer,
    song_from_file,
    song_from_url,
)
from .separate import MODELS, first_download_mb, first_use_seconds, model, voices_model
from .settings import Settings, models_folder, notes_rate
from .state import RunState
from .system import FolderError, folder_for_files, keep_awake

log = logging.getLogger("songtomidi")
console = Console(highlight=False)

PT_STYLE = None


def _pt_style():
    global PT_STYLE
    if PT_STYLE is None:
        from prompt_toolkit.styles import Style

        PT_STYLE = Style.from_dict({
            "": "#e0e0e0",
            "question": "bold #5fd7ff",
            "completion-menu.completion": "bg:#1c1c1c #d0d0d0",
            "completion-menu.completion.current": "bg:#00afd7 #000000 bold",
            "completion-menu.meta.completion": "bg:#1c1c1c #8a8a8a",
            "completion-menu.meta.completion.current": "bg:#00afd7 #000000",
            "bottom-toolbar": "bg:#262626 #bcbcbc noreverse",
            "selected-option": "bold #5fd7ff",
            "frame.border": "#5fd7ff",
        })
    return PT_STYLE


class Quit(Exception):
    pass


# ---- menus -----------------------------------------------------------------------------------------------------------

def menu(question: str, options: list[tuple[str, str]], default: str | None = None) -> str:
    """Arrow keys (or the number keys) and Enter. options: [(value, label)]. Labels may hold prompt_toolkit HTML."""
    from prompt_toolkit.formatted_text import HTML
    from prompt_toolkit.shortcuts import choice

    try:
        return choice(message=HTML(f"<question>{question}</question>"),
                      options=[(v, HTML(lab)) for v, lab in options],
                      default=default if default is not None else options[0][0],
                      style=_pt_style(),
                      bottom_toolbar=HTML("  <b>↑ ↓</b> to move · <b>Enter</b> to choose · <b>Ctrl+C</b> to quit"))
    except (KeyboardInterrupt, EOFError):
        raise Quit from None


# ---- 1. which song ---------------------------------------------------------------------------------------------------

def find_songs(text: str, searcher: Searcher) -> list[Song]:
    """The song of a link or of an audio file, or the songs that fit the words. [] and a message for the user: none."""
    try:
        if looks_like_file(text):
            return [song_from_file(text)]
        if looks_like_missing_file(text):
            console.print(f"[yellow]SongToMIDI cannot find the file {escape(text)}. Check the name, or drag the file into this "
                          "window.[/]")
            return []
        if looks_like_url(text):
            with console.status("Reading the link…"):
                return [song_from_url(text, searcher)]
        with console.status(f"Searching for “{escape(text)}”…"):
            found = searcher.search(text, limit=6)
    except SongError as e:
        console.print(f"[yellow]{escape(str(e))}[/]")
        return []
    except Exception as e:  # noqa: BLE001
        log.warning("search failed: %s", e)
        console.print("[yellow]" + ("SongToMIDI cannot reach the internet. Check the internet connection, then try again."
                                    if is_network_error(e) else
                                    "SongToMIDI could not read that link. Type the song name and the artist instead."
                                    if looks_like_url(text) else "YouTube Music did not answer. Try again in a minute.") + "[/]")
        return []
    if not found:
        tips = searcher.suggestions(text)
        console.print(f"[yellow]SongToMIDI found no song for “{escape(text)}”. Check the spelling, or type fewer "
                      "words." + (f" Try: {escape(', '.join(tips))}." if tips else "")
                      + " You can also paste a link to the song, or drag in an audio file.[/]")
    return found


def ask_song(searcher: Searcher) -> Song:
    from prompt_toolkit import PromptSession
    from prompt_toolkit.formatted_text import HTML

    chosen: dict[str, Song] = {}
    session = PromptSession(completer=make_completer(searcher, chosen), complete_while_typing=True,
                            style=_pt_style(), reserve_space_for_menu=9)
    toolbar = HTML("  Start typing: suggestions appear below. <b>↑ ↓</b> to pick, <b>Enter</b> to choose.  "
                   "You can also paste a link to the song, or drag in an audio file.")
    while True:
        try:
            text = session.prompt(HTML("<question>🎵 Which song? </question>"), bottom_toolbar=toolbar).strip()
        except (KeyboardInterrupt, EOFError):
            raise Quit from None
        if not text:
            continue
        if text in chosen:
            return chosen[text]
        results = find_songs(text, searcher)
        if not results:
            continue
        if looks_like_url(text) or results[0].path:
            return results[0]
        options = [(str(i), f"<b>{html.escape(s.title)}</b> — {html.escape(s.artist)}  <style fg='#8a8a8a'>{html.escape(s.album)} "
                            f"{s.length}</style>")
                   for i, s in enumerate(results)]
        options.append(("again", "<i>None of these: search again</i>"))
        pick = menu("Which one is it?", options)
        if pick != "again":
            return results[int(pick)]


def song_card(song: Song) -> Panel:
    t = Text()
    t.append(f"{song.title}\n", style="bold bright_white")
    if song.artist:
        t.append(f"{song.artist}\n", style="bright_cyan")
    details = " · ".join(p for p in (song.album, song.length, "file on this computer" if song.path else song.source) if p)
    t.append(details, style="grey62")
    return Panel(t, title="[bold]🎵 Your song[/]", title_align="left", border_style="bright_cyan", padding=(0, 2),
                 expand=False)


# ---- 2. settings -----------------------------------------------------------------------------------------------------

def ask_quality(hw: Hardware, settings: Settings, seconds: float | None, split: bool = True) -> str:
    secs = seconds or 210
    rec = auto_quality(hw, settings, seconds, split)
    from .notes import download_mb

    models_dir, writer_mb = models_folder(), download_mb()
    options = []
    for m in MODELS:
        eta = screen.about(sum(step_estimates(m, hw.device, settings, secs, local=False, split=split).values()))
        stars = "★" * m.stars + "☆" * (5 - m.stars)
        mb = first_download_mb(m, models_dir, split) + writer_mb
        rec_tag = "  <style fg='#00d75f'><b>← recommended</b></style>" if m.key == rec else ""
        first_note = f" First use downloads {mb} MB." if mb else ""
        label = (f"<b>{m.label:<15}</b> <style fg='#ffd700'>{stars}</style>  <style fg='#5fd7ff'>{eta}</style>{rec_tag}\n"
                 f"     <style fg='#a8a8a8'>{html.escape(m.blurb)}{first_note}</style>")
        options.append((m.key, label))
    console.print(Text(f"  Your computer: {hw.friendly}.", style="grey70"))
    if hw.note:
        console.print(Text(f"  Note: {hw.note}", style="yellow"))
    console.print(Text(f"  Times below are for this {clock(secs)} song on this computer, from start to finish.",
                       style="grey50"))
    return menu("How carefully should the instruments be separated?", options, default=rec)


def ask_keep() -> str:
    return menu("Which files do you want to keep?", [
        ("midi", "<b>Just the MIDI file</b>"),
        ("mp3", "<b>The MIDI file and the song's MP3</b>  <style fg='#a8a8a8'>(320 kbps)</style>"),
        ("all", "<b>MIDI, MP3, and each instrument's audio</b>  "
                "<style fg='#a8a8a8'>(a folder of WAV files, one for each instrument and part)</style>"),
    ], default="midi")


def ask_folder(settings: Settings, file_name: str) -> Path:
    from prompt_toolkit import PromptSession
    from prompt_toolkit.completion import PathCompleter
    from prompt_toolkit.formatted_text import HTML

    default = str(settings.last_output_dir)
    session = PromptSession(completer=PathCompleter(only_directories=True, expanduser=True),
                            complete_while_typing=True, style=_pt_style())
    toolbar = HTML(f"  The file will be called <b>{html.escape(file_name)}</b>.  <b>Enter</b> keeps this folder, "
                   "or type another one (<b>Tab</b> fills in folder names). SongToMIDI makes the folder if it is not there.")
    while True:
        try:
            raw = session.prompt(HTML("<question>📁 Save it in: </question>"), default=default,
                                 bottom_toolbar=toolbar).strip()
        except (KeyboardInterrupt, EOFError):
            raise Quit from None
        try:
            return folder_for_files(os.path.abspath(os.path.expandvars(os.path.expanduser(raw.strip("'\"") or default))))
        except FolderError as e:
            console.print(f"[yellow]{escape(f'{e} {e.hint}')}[/]")


# ---- the run ---------------------------------------------------------------------------------------------------------

def step_estimates(m, device: str, settings: Settings, secs: float, local: bool,
                   split: bool = True, downloads: bool = True) -> dict[str, float]:
    """Expected seconds for each step with separation model m on this device (one-time downloads included unless
    downloads is False). split: "Split instruments into parts" (the Vocals track is separated again and gets notes
    twice)."""
    sep, runs = 0.0, sum(DRUMS_WORK if k == "drums" else 1 for k in m.stems) or 1
    if m.key == "balanced":
        runs -= len(HARMONY) - 1                  # the note writer hears them together (pipeline._passes)

    def first(x) -> float:
        return first_use_seconds(x, models_folder()) if downloads else 0.0

    if m.filename:
        sep = settings.estimate("split", f"split:{m.key}:{device}", secs) + first(m)
        voices = voices_model(m) if split else None
        if voices:
            sep += settings.estimate("split", f"voices:{m.key}:{device}", secs) + first(voices)
            runs += 1
    return {"find": 1, "download": 5 if local else 15, "split": sep,
            "notes": settings.estimate("notes", notes_rate(device), secs, runs), "combine": settings.estimate("combine", COMBINE_RATE,
                                                                                                             secs), "save": 1}


# The automatic quality: the best separation that finishes a song in at most this many times its length on this
# computer (a 4-minute song in about 20 minutes). The owner chose 20 minutes for a 4-minute song.
TIME_BUDGET = 5.0
# When no quality is quick enough: Medium, up to this many times the length. Its notes are as exact as the ones of Quick, but guitar and piano have
# their own sound: so SongToMIDI knows better who plays in each bar, and the style has more different Mains (EXPERTS, How exact is the result).
SLOW_BUDGET = 15.0
AUTO_ORDER = ("best", "balanced", "fast")      # from the cleanest separation to the quickest


def auto_quality(hw: Hardware, settings: Settings, secs: float | None, split: bool = True) -> str:
    """The quality that SongToMIDI chooses by itself: the first of AUTO_ORDER whose expected time for this song, with
    the speeds that this computer measured, is at most TIME_BUDGET times the song's length. One-time downloads do not
    count. When no model is quick enough, Medium (SLOW_BUDGET), or the quickest one on a very slow computer. Best needs 5.5 GB on a
    graphics card (less runs out of memory on most songs)."""
    secs = secs or 210
    times = {}
    for key in AUTO_ORDER:
        if key == "best" and hw.device == "cuda" and (hw.memory_gb or 0) < 5.5:
            continue
        times[key] = sum(step_estimates(model(key), hw.device, settings, secs, local=True, split=split,
                                        downloads=False).values())
        if times[key] <= TIME_BUDGET * secs:
            return key
    return "balanced" if times["balanced"] <= SLOW_BUDGET * secs else min(times, key=times.get)


def run_with_screen(opts, settings: Settings, log_path: str) -> RunState:
    from rich.live import Live

    from . import pipeline

    state = RunState(opts.song.label)
    estimates = step_estimates(model(opts.quality), opts.device, settings, opts.song.seconds or 210,
                               local=bool(opts.song.path), split=opts.split)
    for s in state.steps:
        s.estimate = estimates.get(s.key)

    worker = threading.Thread(target=pipeline.run, args=(state, opts, settings), daemon=True)
    try:
        with keep_awake(), Live(screen.render(state, console.width), console=console, refresh_per_second=10, transient=True,
                                redirect_stdout=True, redirect_stderr=True) as live:
            worker.start()
            while worker.is_alive():
                live.update(screen.render(state, console.width))
                time.sleep(0.1)
    except KeyboardInterrupt:
        console.print("Stopping…")
        state.stop_requested = True
        worker.join(15)                      # it removes its work folder
        raise
    if state.finished:
        console.print(screen.final_panel(state, min(console.width, 130)))
    else:
        console.print(screen.error_panel(state, log_path))
    return state


def open_folder(path: str):
    try:
        if sys.platform == "win32":
            subprocess.run(["explorer", "/select,", os.path.normpath(path)])
        elif sys.platform == "darwin":
            subprocess.run(["open", "-R", path])
        else:
            subprocess.run(["xdg-open", os.path.dirname(path)])
    except Exception as e:  # noqa: BLE001
        log.info("could not open folder: %s", e)


def welcome():
    t = Text()
    t.append("Turn any song into a MIDI file, one track per instrument.\n\n", style="bold bright_white")
    for i, (icon, what) in enumerate([("🔎", "Find the song"), ("⬇ ", "Download it"), ("✂ ", "Separate the instruments"),
                                      ("🎼", "Write down the notes"), ("🧩", "Combine"), ("💾", "Save")]):
        t.append(f" {icon} {what} ", style="bold")
        if i < 5:
            t.append("→", style="bright_cyan")
    t.append("\n\nYou answer four quick questions, then watch it work. Press Ctrl+C at any time to quit.",
             style="grey70")
    console.print(Panel(t, title="[bold black on bright_cyan] ♪ SongToMIDI [/]", title_align="left",
                        border_style="bright_cyan", padding=(1, 2)))
