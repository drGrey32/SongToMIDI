"""One conversion in a process of its own.

Why a separate process:
- Stop works at once: the process can be ended in the middle of a model step, which a thread cannot.
- A hard crash in PyTorch, a graphics driver or the operating system's memory guard ends only the conversion; the
  window stays open and says what happened.
- The window process never loads PyTorch, so it starts fast and takes no graphics memory from the models.

The conversion process sends what it does to the window process several times a second ("view": small numbers and
words; "data": the larger arrays, each once). If the window process ends, the conversion process ends too.
"""
from __future__ import annotations

import importlib
import logging
import multiprocessing as mp
import os
import shutil
import sys
import threading
import time
from pathlib import Path

log = logging.getLogger("songtomidi")

SEND_EVERY = 0.25          # seconds between two reports of the conversion process
STOP_GRACE = 4.0           # seconds a stop may take before the process is ended by force
SILENT_AFTER = 60.0        # seconds with no report: the window says that the conversion does not answer
DEFAULT_TARGET = "songtomidi.pipeline:run"


# ---- what the window shows, from a RunState ------------------------------------------------------------------------

def view_of(state, opts_score: bool, have: set) -> tuple[dict, dict]:
    """(view, new data) of a RunState. `have` holds the data keys sent already; new keys are added to it.

    final["score"] tells that a score sheet exists. The data always holds it ("score"), so that "Show score sheet" can
    show it at once also after the run, and the score itself ("score_raw", never sent to the page): the window process
    writes the MusicXML file from it, with the parts that the user chose."""
    from .merge import stem_title
    from .state import Status

    data: dict = {}

    def add(key, values):
        if values is not None and key not in have and len(values):
            data[key] = values
            have.add(key)

    with state.lock:
        steps, remaining, after = [], None, 0.0
        for s in state.steps:
            steps.append({"key": s.key, "title": s.title, "doing": s.doing, "explain": s.explain,
                          "status": s.status.value, "summary": s.summary, "phase": s.phase, "detail": s.detail,
                          "fraction": round(s.fraction(), 4), "elapsed": round(s.elapsed, 1),
                          "estimate": s.estimate, "now": s.now, "fact": s.fact})
            if s.status == Status.ACTIVE:
                remaining = s.remaining()
            elif s.status == Status.WAITING:
                after += s.estimate or 0
        if remaining is not None:
            remaining += after
        add("env:song", state.song_envelope)
        for k, v in state.bits.items():
            add(k, v)
        stems = []
        for k in list(state.stem_order):
            stem = state.stems.get(k)
            if stem is None:
                continue
            add(f"env:{k}", stem.envelope)
            if stem.status == Status.DONE:
                add(f"roll:{k}", stem.roll)
            for part in stem.parts:
                add(f"env:{part.key}", part.envelope)
                if part.status == Status.DONE:
                    add(f"roll:{part.key}", part.roll)
            stems.append({"key": k, "title": stem_title(k), "status": stem.status.value, "notes": stem.notes,
                          "presence": stem.presence, "skipped_reason": stem.skipped_reason,
                          "fraction": round(stem.fraction(), 4), "found": stem.found,
                          "parts": [{"name": p.key.partition("/")[2], "status": p.status.value, "notes": p.notes,
                                     "found": p.found} for p in stem.parts]})
        tracks = [{"name": t[0], "notes": t[1], "stem": t[3]} for t in state.final_tracks]
        for i, roll in enumerate(state.final_rolls if tracks else []):
            add(f"final:{i}", roll)
        final = None
        if state.finished and state.output_path:
            lines = state.merge_lines
            final = {"file": os.path.basename(state.output_path), "folder": os.path.dirname(state.output_path),
                     "path": state.output_path,
                     "notes": sum(t[1] for t in state.final_tracks),
                     "tracks": tracks,
                     "removed": [{"name": ln.name, "notes": ln.notes,
                                  "reason": (f"Added to the {ln.into} track: " if ln.into else "") + ln.reason}
                                 for ln in lines if not ln.kept and ln.notes],
                     "extras": [{"name": os.path.basename(x), "kind": "folder" if os.path.isdir(x) else "file"}
                                for x in state.extras],
                     "note": state.save_note,
                     "music": _music(state),
                     "score": state.score is not None,
                     "yamaha": state.yamaha is not None,
                     "musicxml": state.musicxml_path}
            if final["score"] and "score" not in have:
                try:
                    from .score import to_view

                    data["score"] = to_view(state.score)
                    have.add("score")
                except Exception:  # noqa: BLE001  (the MIDI file is saved; only the sheet is missing)
                    log.exception("could not prepare the score sheet for the window")
                    final["score"] = False
            if final["score"] and "score_raw" not in have:
                data["score_raw"] = state.score         # for the window process: the MusicXML file of the parts chosen
                have.add("score_raw")
            if final["yamaha"] and "yamaha_raw" not in have:
                data["yamaha_raw"] = state.yamaha       # for the window process: the Yamaha screen and its file
                have.add("yamaha_raw")
        save = state.step("save")
        end = save.ended if state.finished else None
        view = {"steps": steps, "remaining": remaining, "stems": stems, "tracks": tracks, "song_seconds": state.song_seconds,
                "elapsed": round((end or time.monotonic()) - state.started, 1), "final": final,
                "finished": state.finished, "stopped": state.stopped, "stop_requested": state.stop_requested,
                "error": state.error, "error_hint": state.error_hint}
    return view, data


def _music(state) -> str:
    """ "100 BPM, 4/4 time, F major": what a music program needs, as the MIDI file has it. BPM counts quarter notes,
    as in every music program (a 6/8 song at 70 dotted quarter notes a minute is 105 BPM)."""
    sc = state.score
    if not sc:
        return ""
    words = []
    if state.midi_tempo:
        bpm, changes = state.midi_tempo
        words.append(f"{bpm:.0f} BPM" + (" at the start (the tempo changes in the song)" if changes else ""))
    words.append(f"{sc['time'][0]}/{sc['time'][1]} time")
    words.append(sc["key"]["name"])
    return ", ".join(words)


def _plain(values):
    """numpy arrays -> rounded lists that JSON can carry (JSON has no NaN)."""
    import numpy as np

    if isinstance(values, (dict, list, str)) or values is None:
        return values
    v = np.nan_to_num(np.asarray(values, np.float64).ravel(), nan=0.0, posinf=0.0, neginf=0.0)
    return np.round(v, 3).tolist()


def _import(target: str):
    mod, _, fn = target.partition(":")
    return getattr(importlib.import_module(mod), fn)


# ---- a conversion in a thread (the terminal, and the tests) ---------------------------------------------------------

class ThreadRun:
    """The same interface as ProcessRun, for a conversion in a thread of this process."""

    def __init__(self, opts, settings, estimates: dict, label: str, target=None):
        from .state import RunState

        self.state = RunState(label)
        for s in self.state.steps:
            s.estimate = estimates.get(s.key)
        self.opts = opts
        self._have: set = set()
        self.data: dict = {}
        self.last_report = time.monotonic()
        self.exitcode = None
        fn = target if callable(target) else _import(target or DEFAULT_TARGET)
        self.thread = threading.Thread(target=fn, args=(self.state, opts, settings), daemon=True, name="conversion")
        self.thread.start()

    @property
    def alive(self) -> bool:
        return self.thread.is_alive()

    def read(self) -> tuple[dict, dict]:
        view, new = view_of(self.state, self.opts.score, self._have)
        self.data.update({k: _plain(v) for k, v in new.items()})
        self.last_report = time.monotonic()
        return view, self.data

    def stop(self):
        self.state.stop_requested = True

    def set_score(self, on: bool):
        self.opts.score = bool(on)

    def set_split(self, on: bool):
        self.opts.split = bool(on)

    def end(self, wait: float = 0):
        self.state.stop_requested = True
        self.thread.join(wait)


# ---- a conversion in a process of its own --------------------------------------------------------------------------

def _child(conn, target: str, opts, settings_path: str, log_path: str, estimates: dict, label: str):
    """The conversion process."""
    for name in ("stdout", "stderr"):            # pythonw: no console, and some libraries write to it
        if getattr(sys, name) is None:
            setattr(sys, name, open(os.devnull, "w", encoding="utf-8"))  # noqa: SIM115
    if hasattr(os, "setpgid"):
        try:
            os.setpgid(0, 0)       # a group of its own: a forced stop also ends the programs it started (ffmpeg)
        except OSError:
            pass
    if opts.device == "cpu":
        os.environ["CUDA_VISIBLE_DEVICES"] = ""   # a graphics card this PyTorch cannot use must stay unseen
    from .cli import _quiet_libraries, _system_certificates
    from .settings import Settings, cache_dir
    from .state import RunState
    from .system import catch_crashes, keep_awake, setup_logging

    if log_path:
        setup_logging(Path(log_path), append=True)
    catch_crashes(cache_dir() / "crash.log")
    _quiet_libraries()
    _system_certificates()
    log.info("conversion process %s started", os.getpid())

    state = RunState(label)
    for s in state.steps:
        s.estimate = estimates.get(s.key)
    send_lock = threading.Lock()
    have: set = set()
    done = threading.Event()

    def send(kind, payload):
        with send_lock:
            conn.send((kind, payload))

    def report():
        # One report at a time, from the read to the end of the send. Else the progress thread can take the data of
        # the finished song (view_of marks it as sent), and the process ends before that thread sends it: the Done
        # view then has no note blocks.
        with send_lock:
            view, new = view_of(state, opts.score, have)
            conn.send(("view", (view, {k: _plain(v) for k, v in new.items()})))

    def listen():
        while True:
            try:
                msg = conn.recv()
            except (EOFError, OSError):      # the window process has ended: nobody waits for this work any more
                log.info("the window process has ended; the conversion stops")
                os._exit(3)
            if msg == "stop":
                state.stop_requested = True
            elif isinstance(msg, tuple) and msg[:1] == ("score",):
                opts.score = bool(msg[1])     # "Show score sheet" changed in the run: the save step reads it
            elif isinstance(msg, tuple) and msg[:1] == ("split",):
                opts.split = bool(msg[1])     # "Split instruments into parts": the steps not yet started read it

    def reporter():
        while not done.wait(SEND_EVERY):
            try:
                report()
            except (EOFError, OSError, BrokenPipeError):
                os._exit(3)
            except Exception:  # noqa: BLE001
                log.exception("could not report the progress")

    threading.Thread(target=listen, daemon=True, name="listen").start()
    threading.Thread(target=reporter, daemon=True, name="report").start()
    code = 0
    try:
        with keep_awake():
            _import(target)(state, opts, Settings(Path(settings_path)))
    except BaseException as e:  # noqa: BLE001
        log.exception("the conversion process failed")
        code = 1
        if not state.error and not state.stopped and not isinstance(e, (KeyboardInterrupt, SystemExit)):
            try:                    # the window shows these words, not a guess from the exit code
                from .pipeline import _explain

                state.fail(*_explain(e))
            except Exception:  # noqa: BLE001
                state.fail("SongToMIDI had an unexpected problem.",
                           "Try again. If the problem stays, open the log file and give it to the person who helps "
                           "you.")
    done.set()
    try:
        report()
        send("end", None)
    except Exception:  # noqa: BLE001
        code = code or 2
    for h in logging.getLogger().handlers:
        try:
            h.flush()
        except Exception:  # noqa: BLE001
            pass
    # A quick exit: the shutdown of PyTorch and of the graphics driver can take long or hang, and nothing is left to do.
    os._exit(code)


def crash_words(exitcode: int | None) -> tuple[str, str]:
    """What to tell the user when the conversion process ended without a report."""
    memory = "This can happen when the computer runs out of memory. Close other programs, then try again, or " \
             "choose “Quick”."
    if exitcode in (-9, 137, 3221225477, -1073741819, 3221226505, -1073740791):
        return "The conversion stopped unexpectedly.", memory
    return "The conversion stopped unexpectedly.", memory + " The log file has the details."


def kill_tree(proc):
    """End a conversion process by force, with the programs that it started (ffmpeg): they would keep files in its
    work folder open, and the folder could not be removed."""
    pid = proc.pid
    if not pid:
        return
    try:
        if sys.platform == "win32":
            import subprocess

            subprocess.run(["taskkill", "/T", "/F", "/PID", str(pid)], capture_output=True, timeout=15,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        elif hasattr(os, "killpg") and os.getpgid(pid) == pid and pid != os.getpgid(0):
            import signal

            os.killpg(pid, signal.SIGKILL)
    except Exception:  # noqa: BLE001  (the process has ended already, or taskkill is not there)
        pass
    if proc.is_alive():
        proc.kill()


class ProcessRun:
    def __init__(self, opts, settings_path: str, log_path: str, estimates: dict, label: str, target: str | None = None):
        ctx = mp.get_context("spawn")
        self.opts = opts
        self.conn, child_conn = ctx.Pipe()
        self.proc = ctx.Process(target=_child, name="SongToMIDI conversion", daemon=True,
                                args=(child_conn, target or DEFAULT_TARGET, opts, settings_path, log_path, estimates,
                                      label))
        self._lock = threading.Lock()
        self.view: dict | None = None
        self.data: dict = {}
        self.ended_cleanly = False
        self.started = self.last_report = time.monotonic()
        self.stop_sent: float | None = None
        self.proc.start()
        child_conn.close()
        self.pid = self.proc.pid
        threading.Thread(target=self._receive, daemon=True, name="conversion reports").start()

    def _receive(self):
        while True:
            try:
                kind, payload = self.conn.recv()
            except (EOFError, OSError):
                break
            except Exception:  # noqa: BLE001
                log.exception("a report from the conversion process could not be read")
                continue
            with self._lock:
                self.last_report = time.monotonic()
                if kind == "view":
                    self.view, new = payload
                    self.data.update(new)
                elif kind == "end":
                    self.ended_cleanly = True
        self.proc.join(10)
        if self.proc.is_alive():
            kill_tree(self.proc)
            self.proc.join(5)
        log.info("conversion process %s ended (exit code %s)", self.pid, self.proc.exitcode)
        self._clean_up()

    def _clean_up(self):
        """A process that was ended by force could not remove its work folder."""
        from .settings import cache_dir
        from .system import WORK_PREFIX

        for p in cache_dir().glob(f"{WORK_PREFIX}{self.pid}-*"):
            shutil.rmtree(p, ignore_errors=True)

    @property
    def alive(self) -> bool:
        return self.proc.is_alive()

    @property
    def exitcode(self):
        return self.proc.exitcode

    def read(self) -> tuple[dict | None, dict]:
        with self._lock:
            return self.view, self.data

    def set_score(self, on: bool):
        """ "Show score sheet" changed in the run: the save step of the conversion saves the MusicXML file or not."""
        if not self.alive:
            return
        try:
            self.conn.send(("score", bool(on)))
        except Exception:  # noqa: BLE001  (the window process saves the file after the run when it is needed)
            pass

    def set_split(self, on: bool):
        """ "Split instruments into parts" changed in the run: the steps that did not start yet follow it."""
        if not self.alive:
            return
        try:
            self.conn.send(("split", bool(on)))
        except Exception:  # noqa: BLE001
            pass

    def stop(self):
        """Ask the conversion to stop; end the process by force when it does not stop in a few seconds."""
        if self.stop_sent is not None or not self.alive:
            return
        self.stop_sent = time.monotonic()
        try:
            self.conn.send("stop")
        except Exception:  # noqa: BLE001
            pass

        def force():
            self.proc.join(STOP_GRACE)
            if self.proc.is_alive():
                log.info("the conversion did not stop in %s s; ending its process", STOP_GRACE)
                kill_tree(self.proc)       # with the programs it started; a plain terminate leaves them running
                self.proc.join(3)
        threading.Thread(target=force, daemon=True, name="stop").start()

    def end(self, wait: float = 3.0):
        """End the conversion now (SongToMIDI closes)."""
        if self.alive:
            kill_tree(self.proc)
            self.proc.join(wait)
        self._clean_up()


# ---- what this computer can do, found in a process of its own -------------------------------------------------------

def _detect_child(conn):
    for name in ("stdout", "stderr"):
        if getattr(sys, name) is None:
            setattr(sys, name, open(os.devnull, "w", encoding="utf-8"))  # noqa: SIM115
    try:
        from .hardware import detect

        conn.send(("ok", detect()))
    except BaseException as e:  # noqa: BLE001
        conn.send(("error", f"{type(e).__name__}: {e}"))
    conn.close()
    os._exit(0)


def detect_hardware(timeout: float = 300.0):
    """hardware.detect() in a separate process, so the window never loads PyTorch or takes graphics memory."""
    ctx = mp.get_context("spawn")
    parent, child = ctx.Pipe(duplex=False)
    proc = ctx.Process(target=_detect_child, args=(child,), name="SongToMIDI hardware check", daemon=True)
    proc.start()
    child.close()
    try:
        if not parent.poll(timeout):
            raise RuntimeError("the hardware check did not answer")
        kind, value = parent.recv()
    except EOFError as e:
        raise RuntimeError(f"the hardware check stopped (exit code {proc.exitcode})") from e
    finally:
        proc.join(5)
        if proc.is_alive():
            proc.kill()
    if kind != "ok":
        raise RuntimeError(value)
    return value
