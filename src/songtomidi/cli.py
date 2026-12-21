"""songtomidi: the command. With no arguments it opens the window; --terminal asks the questions in the terminal, and
other arguments answer them ahead of time."""
from __future__ import annotations

import argparse
import logging
import os
import sys
import threading
import warnings


def _quiet_libraries():
    """The models and downloaders print progress bars and warnings of their own; the screen shows progress instead."""
    os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")
    os.environ.setdefault("HF_HUB_VERBOSITY", "error")
    os.environ.setdefault("TRANSFORMERS_VERBOSITY", "error")
    os.environ.setdefault("PYTHONWARNINGS", "ignore")
    warnings.filterwarnings("ignore")
    # No usage data to Hugging Face or other libraries, and no Hugging Face sign-in key of the user with a download
    for name in ("HF_HUB_DISABLE_TELEMETRY", "DISABLE_TELEMETRY", "DO_NOT_TRACK", "HF_HUB_DISABLE_IMPLICIT_TOKEN"):
        os.environ[name] = "1"


def _system_certificates():
    """Use the certificates of the computer, not only Python's own list. On company and school networks that check
    secure connections, the network's certificate is only in the computer's list."""
    try:
        import truststore

        truststore.inject_into_ssl()
    except Exception:  # noqa: BLE001  (not installed or not supported: Python's own list still works at home)
        pass


def _setup_logging(append: bool = False) -> str:
    from .settings import cache_dir
    from .system import catch_crashes, setup_logging

    path = setup_logging(cache_dir() / "songtomidi.log", append=append)
    catch_crashes(cache_dir() / "crash.log")
    return path


def _clear_old_work():
    """Work folders and half-done downloads that a run left behind when it was closed mid-way or crashed."""
    from .settings import cache_dir
    from .system import clear_leftovers

    try:
        clear_leftovers(cache_dir(), cache_dir() / "separation-models")
    except Exception as e:  # noqa: BLE001
        logging.getLogger("songtomidi").info("clean-up skipped: %s", e)


SELF_TEST_MODULES = ("numpy", "soundfile", "torch", "audio_separator.separator", "dettato", "yt_dlp", "ytmusicapi",
                     "pretty_midi", "imageio_ffmpeg", "platformdirs", "rich", "prompt_toolkit", "requests")


def self_test() -> int:
    """Checks that every part SongToMIDI needs can load. The installer runs this; it prints one line of JSON."""
    import importlib
    import json

    from . import __version__

    missing, gpu = [], "none"
    for name in SELF_TEST_MODULES:
        try:
            importlib.import_module(name)
        except Exception as e:  # noqa: BLE001
            missing.append(f"{name}: {type(e).__name__}: {str(e)[:200]}")
    try:
        import torch

        if torch.cuda.is_available():
            gpu = "NVIDIA " + torch.cuda.get_device_name(0)
        elif getattr(torch.backends, "mps", None) is not None and torch.backends.mps.is_available():
            gpu = "Apple chip"
    except Exception:  # noqa: BLE001
        pass
    try:
        import webview  # noqa: F401,F811

        window = "native"
    except Exception:  # noqa: BLE001
        window = "browser"
    print(json.dumps({"ok": not missing, "version": __version__, "missing": missing, "gpu": gpu, "window": window}))
    return 0 if not missing else 1


def parse(argv):
    from . import __version__
    from .separate import MODELS

    ap = argparse.ArgumentParser(prog="songtomidi", description="Turn a song into a multi-track MIDI file.")
    ap.add_argument("song", nargs="*", help="song name, YouTube / Spotify link, or audio file (asked if left out)")
    ap.add_argument("-q", "--quality", choices=[m.key for m in MODELS], help="how carefully to separate instruments")
    ap.add_argument("-o", "--out", help="folder to save the MIDI file in")
    ap.add_argument("--keep", choices=["midi", "mp3", "all"], help="extra files to keep next to the MIDI file")
    ap.add_argument("--device", choices=["cuda", "mps", "cpu"], help="force the graphics card or the processor")
    ap.add_argument("--no-clean-up", action="store_true", help="keep the leaked parts the combine step removes")
    ap.add_argument("--no-split", action="store_true",
                    help="keep each instrument as one part (no lead/backing vocals, left/right guitar, melody/chords)")
    ap.add_argument("-y", "--yes", action="store_true",
                    help="ask nothing: use the first search result and the defaults for each thing that is not given")
    ap.add_argument("--terminal", action="store_true",
                    help="ask the questions in this terminal instead of opening the SongToMIDI window")
    ap.add_argument("--version", action="version", version=f"SongToMIDI {__version__}")
    ap.add_argument("--self-test", action="store_true", help="check that every part of SongToMIDI can load, then quit")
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
    if argv == ["--self-test"]:          # before anything else: the installer needs a plain answer
        return self_test()
    args = parse(argv)
    if args.self_test:
        return self_test()
    from .settings import cache_dir
    from .system import InstanceLock

    # One SongToMIDI at a time: the window and the terminal version share the log, the work folders and the program
    # files (an update must not change them while a conversion runs).
    instance = InstanceLock(cache_dir() / "instance.lock")
    if not instance.acquire():
        print("SongToMIDI is open in its window. Close the window first, or make the MIDI file there.")
        return 1
    log_path = _setup_logging()
    _clear_old_work()

    from . import app
    from .audio import nice_name
    from .pipeline import Options
    from .search import Searcher, looks_like_file, looks_like_missing_file, looks_like_url, song_from_file, song_from_url
    from .settings import Settings

    console = app.console
    from rich.markup import escape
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
                        console.print(f"[red]SongToMIDI cannot find the file {escape(query)}[/]")
                        return 1
                    elif looks_like_url(query):
                        song = song_from_url(query, searcher)
                    else:
                        found = searcher.search(query, limit=6)
                        if not found:
                            console.print(f"[red]SongToMIDI found no song for “{escape(query)}”. Check the spelling, "
                                          "or paste a link to the song.[/]")
                            return 1
                        song = found[0]
                if not args.yes:
                    console.print(app.song_card(song))
                    ok = app.menu("Is this the right song?", [("yes", "<b>Yes, this is the song</b>"),
                                                               ("no", "No, search again")])
                    if ok == "no":
                        song = app.ask_song(searcher)
            else:
                song = app.ask_song(searcher)
            console.print(app.song_card(song))

            # 2. settings
            with console.status("Checking what this computer can do…"):
                hw_thread.join()
            if "hw" not in hw_box:
                logging.getLogger("songtomidi").info("PyTorch does not work: %s", hw_box.get("error"))
                console.print("[red]A part of SongToMIDI (PyTorch) does not work on this computer.[/]\n"
                              "Open SongToMIDI and click Repair SongToMIDI in Settings, or start the installer "
                              "again.")
                return 1
            hw = hw_box["hw"]
            if args.device:
                hw.device = args.device
            quality = args.quality or (app.auto_quality(hw, settings, song.seconds, split=not args.no_split) if args.yes
                                       else app.ask_quality(hw, settings, song.seconds, split=not args.no_split))
            keep = args.keep or ("midi" if args.yes else app.ask_keep())
            name = nice_name(f"{song.title} - {song.artist}" if song.artist else song.title) + ".mid"
            if args.out:
                out_dir = os.path.abspath(os.path.expanduser(args.out))
                os.makedirs(out_dir, exist_ok=True)
            elif args.yes:
                out_dir = str(settings.last_output_dir)
                os.makedirs(out_dir, exist_ok=True)
            else:
                out_dir = str(app.ask_folder(settings, name))

            opts = Options(song=song, quality=quality, out_dir=out_dir, file_name=name, keep=keep,
                           clean_up=not args.no_clean_up, split=not args.no_split, device=hw.device)
            state = app.run_with_screen(opts, settings, log_path)

            if args.yes or args.song:
                return 0 if state.finished else 1
            if state.finished:
                if app.menu("Open the folder with your MIDI file?", [("yes", "<b>Yes, show me</b>"), ("no", "No")]) == "yes":
                    app.open_folder(state.output_path)
            again = app.menu("Convert another song?", [("yes", "<b>Yes</b>"), ("no", "No, close SongToMIDI")], default="no")
            if again == "no":
                console.print("[bright_cyan]Thank you for using SongToMIDI.[/]")
                return 0 if state.finished else 1
    except (app.Quit, KeyboardInterrupt):
        console.print("\n[bright_cyan]Stopped. SongToMIDI changed nothing else.[/]")
        return 130
    except Exception as e:  # noqa: BLE001
        logging.getLogger("songtomidi").exception("the terminal version stopped")
        console.print(f"\n[red]SongToMIDI had an unexpected problem ({type(e).__name__}).[/]\n"
                      f"Start it again. If the problem stays, ask for help and give this file: {escape(str(log_path))}")
        return 1
    finally:
        instance.release()


if __name__ == "__main__":
    sys.exit(main())
