"""songtomidi: the command. With no arguments it opens the window; --terminal asks the questions in the terminal, and
other arguments answer them ahead of time."""
from __future__ import annotations

import argparse
import logging
import os
import shutil
import sys
import threading
import time
import warnings


def _quiet_libraries():
    """The models and downloaders print progress bars and warnings of their own; the screen shows progress instead."""
    os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")
    os.environ.setdefault("HF_HUB_VERBOSITY", "error")
    os.environ.setdefault("TRANSFORMERS_VERBOSITY", "error")
    os.environ.setdefault("PYTHONWARNINGS", "ignore")
    warnings.filterwarnings("ignore")


def _system_certificates():
    """Use the certificates of the computer, not only Python's own list. On company and school networks that check
    secure connections, the network's certificate is only in the computer's list."""
    try:
        import truststore

        truststore.inject_into_ssl()
    except Exception:  # noqa: BLE001  (not installed or not supported: Python's own list still works at home)
        pass


def _setup_logging() -> str:
    from .settings import cache_dir

    path = str(cache_dir() / "songtomidi.log")
    handler = logging.FileHandler(path, mode="w", encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(logging.INFO)
    logging.captureWarnings(True)
    return path


def _clear_old_work():
    """Work folders left behind by a run that was closed mid-way (older than a day)."""
    from .settings import cache_dir

    for p in cache_dir().glob("songtomidi-*"):
        try:
            if time.time() - p.stat().st_mtime > 86400:
                shutil.rmtree(p, ignore_errors=True)
        except OSError:
            pass


def parse(argv):
    from .separate import MODELS

    ap = argparse.ArgumentParser(prog="songtomidi", description="Turn a song into a multi-track MIDI file.")
    ap.add_argument("song", nargs="*", help="song name, YouTube / Spotify link, or audio file (asked if left out)")
    ap.add_argument("-q", "--quality", choices=[m.key for m in MODELS], help="how carefully to separate instruments")
    ap.add_argument("-o", "--out", help="folder to save the MIDI file in")
    ap.add_argument("--keep", choices=["midi", "mp3", "all"], help="extra files to keep next to the MIDI file")
    ap.add_argument("--device", choices=["cuda", "mps", "cpu"], help="force the graphics card or the processor")
    ap.add_argument("--no-clean-up", action="store_true", help="keep the leaked parts the combine step removes")
    ap.add_argument("-y", "--yes", action="store_true",
                    help="don't ask: take the first search result and the defaults for anything not given")
    ap.add_argument("--terminal", action="store_true",
                    help="ask the questions in this terminal instead of opening the SongToMIDI window")
    return ap.parse_args(argv)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if not argv:     # no arguments: open the window
        from .gui.server import main as window

        return window()
    _quiet_libraries()
    _system_certificates()
    if sys.platform == "win32":
        try:
            sys.stdout.reconfigure(encoding="utf-8")
            sys.stderr.reconfigure(encoding="utf-8")
        except Exception:  # noqa: BLE001
            pass
    args = parse(argv)
    log_path = _setup_logging()
    _clear_old_work()

    from . import app
    from .audio import nice_name
    from .pipeline import Options
    from .search import Searcher, looks_like_file, looks_like_missing_file, looks_like_url, song_from_file, song_from_url
    from .settings import Settings

    console = app.console
    settings = Settings()
    searcher = Searcher()

    # Finding out what this computer has takes a few seconds (it loads PyTorch); do it while the user types.
    hw_box: dict = {}

    def detect():
        try:
            from .hardware import detect as d

            hw_box["hw"] = d()
        except Exception as e:  # noqa: BLE001
            logging.getLogger("songtomidi").exception("hardware detection failed")
            hw_box["error"] = e

    hw_thread = threading.Thread(target=detect, daemon=True)
    hw_thread.start()

    try:
        if not args.yes:
            app.welcome()
        while True:
            # 1. song
            query = " ".join(args.song).strip()
            if query:
                with console.status("Finding the song…"):
                    if looks_like_file(query):
                        song = song_from_file(query)
                    elif looks_like_missing_file(query):
                        console.print(f"[red]Can't find the file {query}[/]")
                        return 1
                    elif looks_like_url(query):
                        song = song_from_url(query, searcher)
                    else:
                        found = searcher.search(query, limit=6)
                        if not found:
                            console.print(f"[red]No songs found for “{query}”.[/]")
                            return 1
                        song = found[0]
                if not args.yes:
                    console.print(app.song_card(song))
                    ok = app.menu("Is this the right song?", [("yes", "<b>Yes, that's it</b>"),
                                                               ("no", "No, let me search")])
                    if ok == "no":
                        song = app.ask_song(searcher)
            else:
                song = app.ask_song(searcher)
            console.print(app.song_card(song))

            # 2. settings
            with console.status("Checking what this computer can do…"):
                hw_thread.join()
            if "hw" not in hw_box:
                console.print(f"[red]PyTorch isn't working on this computer: {hw_box.get('error')}[/]\n"
                              "Run the installer again (see README).")
                return 1
            hw = hw_box["hw"]
            if args.device:
                hw.device = args.device
            quality = args.quality or (hw.recommended_quality() if args.yes else app.ask_quality(hw, settings, song.seconds))
            keep = args.keep or ("midi" if args.yes else app.ask_keep())
            name = nice_name(f"{song.artist} - {song.title}" if song.artist else song.title) + ".mid"
            if args.out:
                out_dir = os.path.abspath(os.path.expanduser(args.out))
                os.makedirs(out_dir, exist_ok=True)
            elif args.yes:
                out_dir = str(settings.last_output_dir)
                os.makedirs(out_dir, exist_ok=True)
            else:
                out_dir = str(app.ask_folder(settings, name))

            opts = Options(song=song, quality=quality, out_dir=out_dir, file_name=name, keep=keep,
                           clean_up=not args.no_clean_up, device=hw.device)
            state = app.run_with_screen(opts, settings, log_path)

            if args.yes or args.song:
                return 0 if state.finished else 1
            if state.finished:
                if app.menu("Open the folder with your MIDI file?", [("yes", "<b>Yes, show me</b>"), ("no", "No")]) == "yes":
                    app.open_folder(state.output_path)
            again = app.menu("Convert another song?", [("yes", "<b>Yes</b>"), ("no", "No, I'm done")], default="no")
            if again == "no":
                console.print("[bright_cyan]Thanks for using SongToMIDI. Goodbye![/]")
                return 0 if state.finished else 1
    except (app.Quit, KeyboardInterrupt):
        console.print("\n[bright_cyan]Stopped. Nothing else was changed. Goodbye![/]")
        return 130


if __name__ == "__main__":
    sys.exit(main())
