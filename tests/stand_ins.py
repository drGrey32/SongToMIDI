"""Stand-ins for the tests of the window: a conversion in a thread (the app always uses a process), and a search without the
internet."""
import functools
import threading
import time
from pathlib import Path

from songtomidi.search import Found, Song
from songtomidi.settings import Settings
from songtomidi.state import RunState
from songtomidi.worker import _plain, view_of


class ThreadRun:
    """The interface of worker.ProcessRun."""

    def __init__(self, target, opts, settings_path: str, _log_path: str, estimates: dict, label: str):
        self.state = RunState(label)
        for s in self.state.steps:
            s.estimate = estimates.get(s.key)
        self.opts = opts
        self._have: set = set()
        self.data: dict = {}
        self.stop_sent = self.exitcode = None
        self.last_report = time.monotonic()
        self.thread = threading.Thread(target=target, args=(self.state, opts, Settings(Path(settings_path))), daemon=True)
        self.thread.start()

    @property
    def alive(self) -> bool:
        return self.thread.is_alive()

    def read(self) -> tuple[dict, dict]:
        view, new = view_of(self.state, self._have)
        self.data.update({k: _plain(v) for k, v in new.items()})
        self.last_report = time.monotonic()
        return view, dict(self.data)

    def stop(self):
        self.state.stop_requested = True

    def set_score(self, on: bool):
        self.opts.score = bool(on)

    def set_split(self, on: bool):
        self.opts.split = bool(on)

    def end(self):
        self.stop()
        self.thread.join(5)


def in_thread(target):
    """For Backend(make_run=...): target(state, opts, settings) in a thread."""
    return functools.partial(ThreadRun, target)


class FakeSearcher:
    """One song for all words; "offline": no internet."""

    def find(self, q, limit=8):
        if q == "offline":
            raise OSError("no network")
        return Found([Song("Hotel California", "Eagles", "Hotel California", 391.0, "https://music.youtube.com/watch?v=x",
                           thumb="https://lh3.googleusercontent.com/a=w240-h240")][:limit])

    def find_wide(self, q, limit=8, patience=None):
        return self.find(q, limit)

    def search(self, q, limit=8):
        return self.find(q, limit).songs

    def quick(self, _q, _limit=8):
        return Found([])

    def suggestions(self, _q):
        return []

    def warm(self):
        pass
