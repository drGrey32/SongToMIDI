"""The check of the graphics part of an Apple chip (card.py). No Mac is necessary: the two results are given."""
import sys
import types

import numpy as np
import pytest

from songtomidi import card, hardware, pipeline
from songtomidi.settings import Settings
from songtomidi.state import RunState

CHIP = "Apple M1"


@pytest.fixture
def mac(monkeypatch, tmp_path):
    """-> (version of macOS, which a test can change; the settings; a song that is loud from 20 s to 26 s)."""
    import soundfile as sf

    version = ["26.7.3"]
    monkeypatch.setitem(sys.modules, "torch", types.SimpleNamespace(__version__="2.16.0"))
    monkeypatch.setattr(card.platform, "mac_ver", lambda: (version[0], ("", "", ""), "arm64"))
    x = np.random.default_rng(0).normal(0, 0.01, (30 * 1000, 2))
    x[20000:26000] *= 20
    sf.write(tmp_path / "song.wav", x, 1000)
    return version, Settings(tmp_path / "settings.json"), str(tmp_path / "song.wav")


def _model(name, error, asked, on_mac=None):
    """A model that gives the sound of the piece; on the graphics part with an error of this size."""
    def run(wav, device):
        import soundfile as sf

        asked.append((name, device))
        if device == "mps" and on_mac:
            raise on_mac
        x = sf.read(wav)[0]
        return {"vocals": x * (1 + error * (device == "mps"))}
    return name, run, card.same_sound


def test_a_right_result_is_checked_one_time_for_each_model_and_each_macos(mac, tmp_path):
    version, settings, song = mac
    asked = []

    def works(*models):
        asked.clear()
        return card.works(song, str(tmp_path / "check"), models, settings, CHIP)

    one, two = _model("one", 1e-4, asked), _model("two", 1e-4, asked)
    assert works(one) and asked == [("one", "cpu"), ("one", "mps")]
    assert works(one, two) and asked == [("two", "cpu"), ("two", "mps")]
    settings.save()
    settings = Settings(settings.path)
    assert works(one, two) and not asked and not (tmp_path / "check").exists()
    version[0] = "26.8"                                               # an update of macOS can bring the fault, or correct it
    assert works(one) and len(asked) == 2


def test_a_wrong_result_moves_all_the_work_to_the_processor(mac, tmp_path):
    version, settings, song = mac
    asked = []
    wrong, after = _model("wrong", 0.1, asked), _model("after", 0, asked)
    assert not card.works(song, str(tmp_path / "check"), [wrong, after], settings, CHIP)
    assert asked == [("wrong", "cpu"), ("wrong", "mps")] and card.is_wrong(settings, CHIP) and not card.is_wrong(settings, "Apple M4")
    asked.clear()
    assert not card.works(song, str(tmp_path / "check"), [after], settings, CHIP) and not asked
    version[0] = "26.8"
    assert not card.is_wrong(settings, CHIP)


@pytest.mark.parametrize(("error", "right", "known"), [(RuntimeError("not implemented for MPS"), False, True), (TypeError("no float64"), False, True),
                                                       (RuntimeError("MPS backend out of memory"), True, False)])
def test_an_error_of_the_graphics_part_is_wrong_but_a_full_one_is_not(mac, tmp_path, error, right, known):
    _, settings, song = mac
    assert card.works(song, str(tmp_path / "check"), [_model("one", 0, [], error)], settings, CHIP) is right
    assert card.is_wrong(settings, CHIP) is known and "one" not in (settings.data.get("graphics_part") or {"right": []})["right"]


def test_the_piece_is_the_loudest_part_of_the_song(mac, tmp_path):
    import soundfile as sf

    card.piece(mac[2], str(tmp_path / "piece.wav"))
    x, rate = sf.read(tmp_path / "piece.wav")
    assert len(x) == 6 * rate and np.abs(x).mean() > 0.1
    sf.write(tmp_path / "short.wav", x[:500], rate)                   # a song that is shorter than the piece
    card.piece(str(tmp_path / "short.wav"), str(tmp_path / "piece.wav"))
    assert len(sf.read(tmp_path / "piece.wav")[0]) == 500


def test_the_same_notes():
    a = np.array([[i * 0.5, i * 0.5 + 0.4, 60 + i % 5, 80] for i in range(20)], float)
    later, other = a + [0.02, 0.02, 0, 0], a + [0, 0, 1, 0]
    assert card.same_notes(a, later) and not card.same_notes(a, other)
    assert not card.same_notes(a, np.concatenate([a, other])) and not card.same_notes(a, a[:0])
    assert card.same_notes(a[:3], other[:3]) is None                  # too few notes
    sound = {"bass": np.ones(9)}
    assert not card.same_sound(sound, {"bass": np.full(9, np.nan)}) and not card.same_sound(sound, {"bass": np.ones(8)})


@pytest.mark.parametrize("right", [True, False])
def test_a_song_uses_the_part_of_the_computer_that_is_right(monkeypatch, tmp_path, right):
    """The answer decides for all steps. A check that fails (no internet, for example) uses the processor and remembers nothing."""
    monkeypatch.setattr(card, "works", lambda *a: right)
    monkeypatch.setattr(hardware, "apple_chip", lambda: CHIP)
    state, settings = RunState("Song"), Settings(tmp_path / "s.json")
    opts = pipeline.Options(song=None, quality="fast", out_dir=None, file_name="Song.mid", device="mps")
    pipeline._check_card(state, opts, "song.wav", tmp_path, settings, [])
    assert opts.device == ("mps" if right else "cpu") and state.save_note == ("" if right else card.WRONG)

    def no_internet(*_):
        raise OSError("no internet")

    monkeypatch.setattr(card, "works", no_internet)
    opts.device, state.save_note = "mps", ""
    pipeline._check_card(state, opts, "song.wav", tmp_path, settings, [])
    assert opts.device == "cpu" and not state.save_note and "graphics_part" not in settings.data


@pytest.mark.parametrize(("macos", "wrong", "device"), [("13.6.1", False, "cpu"), ("14.0", False, "mps"), ("26.7.3", False, "mps"),
                                                        ("26.7.3", True, "cpu")])
def test_the_graphics_part_needs_macos_14_and_right_results(monkeypatch, macos, wrong, device):
    on, off = types.SimpleNamespace(is_available=lambda: True), types.SimpleNamespace(is_available=lambda: False)
    monkeypatch.setitem(sys.modules, "torch", types.SimpleNamespace(cuda=off, backends=types.SimpleNamespace(mps=on)))
    monkeypatch.setattr(hardware.platform, "mac_ver", lambda: (macos, ("", "", ""), "arm64"))
    monkeypatch.setattr(hardware, "_nvidia_present", lambda: False)
    monkeypatch.setattr(hardware, "_gpu_setup", dict)
    monkeypatch.setattr(card, "is_wrong", lambda settings, name: wrong)
    hw = hardware.detect()
    assert (hw.device, hw.note) == (device, card.WRONG if wrong else "")
