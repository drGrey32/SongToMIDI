"""Fixes from the code review: the file is never lost at the end, errors in plain words, safe settings, old cards."""
import threading
import types
from pathlib import Path

import numpy as np

from songtomidi import pipeline
from songtomidi.search import Song
from songtomidi.settings import Settings
from songtomidi.state import RunState


class FakeMidi:
    def write(self, path):
        Path(path).write_bytes(b"MThd")


def test_a_folder_that_cannot_be_written_does_not_lose_the_file(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path / "home"))
    blocked = tmp_path / "a-file"
    blocked.write_text("not a folder")
    song = Song("Song", "Artist", "", 100.0, "")
    opts = pipeline.Options(song=song, quality="fast", out_dir=blocked / "sub", file_name="Artist - Song.mid")
    state = RunState("Song")
    pipeline._save(state, opts, FakeMidi(), "", {}, tmp_path)
    saved = Path(state.output_path)
    assert saved.exists() and saved.parent == tmp_path / "home" / "SongToMIDI files"
    assert "could not save in" in state.save_note


def test_errors_in_plain_words():
    assert pipeline._explain(MemoryError())[0] == "The computer ran out of memory."
    assert pipeline._explain(RuntimeError("CUDA out of memory. Tried to allocate"))[0] == "The graphics card ran out of memory."
    assert pipeline._explain(RuntimeError("DefaultCPUAllocator: not enough memory"))[0] == "The computer ran out of memory."
    assert "certificate" in pipeline._explain(OSError("[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed"))[0]


def test_settings_can_be_saved_from_two_threads(tmp_path):
    s = Settings(tmp_path / "settings.json")
    errors = []

    def work(n):
        try:
            for i in range(50):
                s.data[f"k{n}"] = i
                s.save()
        except Exception as e:  # noqa: BLE001
            errors.append(e)

    threads = [threading.Thread(target=work, args=(n,)) for n in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors and Settings(tmp_path / "settings.json").data["k3"] == 49
    assert not list(tmp_path.glob("*.tmp"))


def test_the_window_never_sends_nan():
    from songtomidi.worker import _plain

    assert _plain(np.array([np.nan, 0.5, np.inf])) == [0.0, 0.5, 0.0]


def test_a_card_too_old_for_pytorch_falls_back_to_the_processor(monkeypatch):
    from songtomidi import hardware

    cuda = types.SimpleNamespace(
        is_available=lambda: True,
        get_device_properties=lambda i: types.SimpleNamespace(name="GeForce GTX 1060", total_memory=6 * 1024**3),
        get_device_capability=lambda i: (6, 1),
        get_arch_list=lambda: ["sm_75", "sm_80", "sm_86", "sm_90", "compute_90"],
    )
    fake = types.SimpleNamespace(cuda=cuda, backends=types.SimpleNamespace(mps=None))
    monkeypatch.setitem(__import__("sys").modules, "torch", fake)
    monkeypatch.setenv("CUDA_VISIBLE_DEVICES", "0")
    hw = hardware.detect()
    assert hw.device == "cpu" and "does not run on the graphics card" in hw.note and cuda.is_available() is False
