"""Conversions for the tests of worker.ProcessRun. They run in a process of their own, so they live in a module that
the new process can import (the real conversion needs PyTorch and the models)."""
import os
import time

import numpy as np

from songtomidi.state import Status, Stem, Stopped


def quick(state, opts, settings):
    state.start("find"); state.finish("find", "found")
    state.start("download", 1)
    state.song_seconds = 60.0
    state.song_envelope = np.linspace(0, 1, 240)
    state.finish("download", "downloaded")
    state.start("split", 1)
    state.stems["bass"] = Stem("bass", "/x.wav", np.linspace(1, 0, 240), 0.4)
    state.stem_order = ["bass"]
    state.finish("split", "separated")
    for key in ("notes", "combine"):
        state.start(key, 1); state.finish(key, key)
    state.start("save", 1)
    path = os.path.join(str(opts.out_dir), opts.file_name)
    with open(path, "wb") as f:
        f.write(b"MThd")
    state.output_path = path
    state.final_tracks = [("Bass", 3, np.zeros(240), "bass")]
    state.final_rolls = [np.array([[0.0, 0.5, 40]])]
    state.finish("save", "saved")
    settings.learn_rate("split:fast:cpu", 30, 60)
    settings.save()
    state.finished = True


def stoppable(state, opts, settings):
    """Waits until it is asked to stop, then stops cleanly."""
    state.start("find"); state.finish("find", "found")
    state.start("download", 100)
    try:
        while True:
            state.check_stop()
            time.sleep(0.02)
    except Stopped:
        for s in state.steps:
            if s.status == Status.ACTIVE:
                s.status = Status.WAITING
        state.stopped = True


def stubborn(state, opts, settings):
    """A model step that never looks at the stop request (as a long PyTorch call)."""
    state.start("split", 100)
    time.sleep(600)


def crash(state, opts, settings):
    """A hard crash, as in a graphics driver or when the system ends the process for lack of memory."""
    state.start("split", 100)
    time.sleep(0.3)
    os._exit(137)


def leave_work(state, opts, settings):
    """Makes a work folder like the real conversion, then hangs."""
    from songtomidi.settings import cache_dir
    from songtomidi.system import WORK_PREFIX

    (cache_dir() / f"{WORK_PREFIX}{os.getpid()}-test").mkdir(parents=True, exist_ok=True)
    state.start("split", 100)
    time.sleep(600)


def score_switch(state, opts, settings):
    """Waits until the window turns on "Show score sheet" (opts.score), then saves, as the real save step reads it."""
    state.start("find"); state.finish("find", "found")
    end = time.monotonic() + 20
    while not opts.score and time.monotonic() < end:
        time.sleep(0.02)
    state.save_note = f"score={opts.score}"
    quick(state, opts, settings)


def slow_last_report(state, opts, settings):
    """The progress thread takes the note data of the finished song, but needs some time to send it (a long song has
    big note arrays). The conversion ends in the meantime: the data must still reach the window."""
    from songtomidi import worker

    plain = worker._plain

    def slow(values):
        time.sleep(0.6)
        return plain(values)

    worker._plain = slow
    quick(state, opts, settings)
    time.sleep(worker.SEND_EVERY + 0.1)      # the progress thread has the final data now, and is busy with it
