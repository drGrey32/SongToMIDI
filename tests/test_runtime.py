"""The conversion when something goes wrong: graphics cards, memory, odd tracks, silence, long names, locked files."""
import os
import sys
import threading
import time
import types
from pathlib import Path

import numpy as np
import pytest

from songtomidi import pipeline
from songtomidi.audio import nice_name, safe_file_name
from songtomidi.hardware import has_code_for
from songtomidi.merge import MergeLine, Part, _fold_strangers
from songtomidi.search import Song
from songtomidi.separate import SplitModel, needs_download, passes
from songtomidi.settings import Settings
from songtomidi.state import RunState, Status, Stem, Stopped


# ---- graphics cards ---------------------------------------------------------------------------------------------------

CU126 = ["sm_50", "sm_60", "sm_70", "sm_75", "sm_80", "sm_86", "sm_90"]
CU128 = ["sm_75", "sm_80", "sm_86", "sm_90", "sm_100", "sm_120"]


def test_a_newer_card_of_the_same_generation_can_run_the_code():
    assert has_code_for(8, 9, CU126) and has_code_for(8, 9, CU128)       # RTX 40 (8.9) runs sm_86 code
    assert has_code_for(12, 0, CU128) and has_code_for(7, 5, CU126)
    assert has_code_for(9, 0, ["sm_90a"])
    assert has_code_for(9, 0, ["sm_80", "compute_80"])                   # PTX for an older card runs on newer ones
    assert not has_code_for(6, 1, CU128)                                  # GTX 10: no code in this build
    assert not has_code_for(8, 0, ["sm_86"])                              # code for a newer minor does not run
    assert has_code_for(7, 5, [])                                         # the build does not say: the test decides


def test_a_card_with_too_little_memory_is_not_used(monkeypatch):
    from songtomidi import hardware

    cuda = types.SimpleNamespace(
        is_available=lambda: True,
        get_device_properties=lambda i: types.SimpleNamespace(name="GeForce MX150", total_memory=2 * 1024**3),
        get_device_capability=lambda i: (6, 1), get_arch_list=list,
        synchronize=lambda: None)
    fake = types.SimpleNamespace(cuda=cuda, backends=types.SimpleNamespace(mps=None), ones=None)
    monkeypatch.setitem(__import__("sys").modules, "torch", fake)
    monkeypatch.setenv("CUDA_VISIBLE_DEVICES", "0")
    hw = hardware.detect()
    assert hw.device == "cpu" and "2 GB" in hw.note


def test_the_old_pytorch_of_an_intel_mac_has_what_the_separation_needs(monkeypatch):
    from songtomidi import separate

    torch = types.ModuleType("torch")
    torch.nn, torch.compiler = types.ModuleType("torch.nn"), types.ModuleType("torch.compiler")
    for name, module in (("torch", torch), ("torch.nn", torch.nn)):
        monkeypatch.setitem(sys.modules, name, module)
    monkeypatch.setitem(sys.modules, "torch.nn.attention", None)
    monkeypatch.setattr(separate.importlib.util, "find_spec", lambda name: None)
    separate._old_torch()
    from torch.nn.attention import SDPBackend, sdpa_kernel

    with sdpa_kernel([SDPBackend.MATH, SDPBackend.CUDNN_ATTENTION]):
        assert not torch.compiler.is_compiling()


# ---- file names --------------------------------------------------------------------------------------------------------

def test_long_names_fit_every_file_system():
    title = "日本語のとても長い曲のタイトル" * 20
    name = nice_name(title)
    assert 110 <= len(name.encode("utf-8")) <= 120 and title.startswith(name)
    full = safe_file_name(title + ".mid")
    assert full.endswith(".mid") and len(full.encode("utf-8")) <= 124
    from songtomidi.saving import file_name
    deep = "C:\\Users\\Maria Magdalena\\OneDrive - Example Company\\Music\\Songs for the band\\"
    assert len(deep + file_name("tracks", nice_name("x" * 300)) + ".12345.part\\Vocals - backing.wav") < 260         # Windows


def test_names_that_windows_keeps_for_itself():
    assert nice_name("Aux") == "Song Aux"
    assert nice_name("con") == "Song con"
    assert safe_file_name("NUL.mid") == "Song NUL.mid"
    assert nice_name("Auxiliary") == "Auxiliary"
    assert nice_name("") == "song" and nice_name("...") == "song"


# ---- settings --------------------------------------------------------------------------------------------------------

def test_a_settings_file_that_is_held_for_a_moment_is_not_thrown_away(tmp_path, monkeypatch):
    path = tmp_path / "settings.json"
    path.write_text('{"theme": "dark", "rates": {"notes-4s:cpu": 2.0}}', encoding="utf-8")
    real = Path.read_text
    monkeypatch.setattr(Path, "read_text", lambda self, *a, **k: (_ for _ in ()).throw(PermissionError("in use"))
                        if self == path else real(self, *a, **k))
    s = Settings(path)
    assert s.data == {} and path.exists() and not path.with_suffix(".damaged.json").exists()
    s.set("x", 1)
    with pytest.raises(OSError):
        s.save()                    # never write over settings that could not be read
    monkeypatch.setattr(Path, "read_text", real)
    assert Settings(path).data["theme"] == "dark"


def test_a_damaged_settings_file_is_kept_aside(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text("{not json", encoding="utf-8")
    assert Settings(path).data == {}
    assert path.with_suffix(".damaged.json").exists()


def test_odd_values_in_the_settings_do_not_break_anything(tmp_path):
    s = Settings(tmp_path / "s.json")
    s.data.update(rates=["not", "a", "dict"], last_output_dir=42)
    assert s.rate("notes-4s:cpu") == 1.4
    s.learn_rate("notes-4s:cpu", 20, 10)
    assert s.data["rates"]["notes-4s:cpu"] == 2.0
    s.data["rates"] = {"notes-4s:cpu": "fast", "split:fast:cpu": float("nan"), "split:best:cpu": -1}
    assert s.rate("notes-4s:cpu") == 1.4 and s.rate("split:fast:cpu") == 0.8 and s.rate("split:best:cpu") == 3.5
    s.learn_rate("notes-4s:cpu", 20, 10)
    assert s.data["rates"]["notes-4s:cpu"] == 2.0
    assert s.last_output_dir.name == "SongToMIDI"


# ---- separation models --------------------------------------------------------------------------------------------

def test_a_half_downloaded_model_counts_as_missing(tmp_path):
    demucs = SplitModel("fast", "Quick", 3, ("vocals",), "htdemucs.yaml", "", 85)
    roformer = SplitModel("best", "Best", 5, ("vocals",), "BS-Roformer-SW.ckpt", "", 700)
    d = str(tmp_path)
    assert needs_download(demucs, d) and needs_download(roformer, d)
    (tmp_path / "htdemucs.yaml").write_text("models: ['955717e8']\n")
    assert needs_download(demucs, d)                                  # the .th file is not there yet
    (tmp_path / "955717e8-8726e21a.th").write_bytes(b"x")
    assert not needs_download(demucs, d)
    (tmp_path / "BS-Roformer-SW.ckpt").write_bytes(b"x")
    assert needs_download(roformer, d)                                # its .yaml file is not there yet
    (tmp_path / "BS-Roformer-SW.yaml").write_text("x")
    assert not needs_download(roformer, d)
    assert passes(demucs) == 2 and passes(roformer) == 1


# ---- merge -------------------------------------------------------------------------------------------------------------

def test_two_strangers_with_the_same_name_do_not_crash_the_merge():
    notes = np.array([[0.0, 1.0, 60, 90], [1.0, 2.0, 62, 90]])
    a = (Part("piano", 0, notes.copy()), MergeLine("bass", "", 2, True))
    b = (Part("piano", 0, notes.copy()), MergeLine("bass", "", 2, True))
    rows = _fold_strangers("bass", [a, b])
    assert len(rows) == 2 and rows[0][0].program == 33


# ---- the steps of a run ------------------------------------------------------------------------------------------------

def _state_with_stems(keys, paths=None):
    state = RunState("Song")
    state.song_seconds = 10.0
    for k in keys:
        state.stems[k] = Stem(k, (paths or {}).get(k, f"{k}.wav"))
    state.stem_order = list(keys)
    return state


def _opts(tmp_path, device="cpu", split=True):
    return pipeline.Options(song=Song("Song", "Artist", "", 10.0, ""), quality="fast", out_dir=tmp_path,
                            file_name="Artist - Song.mid", device=device, split=split)


class FakeWriter:
    """A note writer: 'bad' tracks raise an error, and on the graphics card 'big' tracks run out of memory."""
    made: list = []
    asked: list = []

    def __init__(self, device, on_stage):
        self.device = device
        FakeWriter.made.append(device)

    def transcribe(self, path, fade=None, want="all"):
        FakeWriter.asked.append((path, want))
        if "bad" in path:
            raise ValueError("an odd track")
        if "big" in path and self.device == "cuda":
            raise RuntimeError("CUDA out of memory. Tried to allocate 2.00 GiB")
        notes = [] if "empty" in path else [[0.0, 0.5, 60, 80]]
        track = types.SimpleNamespace(name="piano", program=0, notes=np.array(notes).reshape(-1, 4), is_drum=False)
        return types.SimpleNamespace(tracks=[track])

    def free(self):
        pass


@pytest.fixture()
def fake_writer(monkeypatch):
    from songtomidi import notes

    FakeWriter.made, FakeWriter.asked = [], []
    monkeypatch.setattr(notes, "NoteWriter", FakeWriter)
    return FakeWriter


def test_one_odd_track_does_not_end_the_run(tmp_path, fake_writer):
    state = _state_with_stems(["vocals", "bass"])
    parts = pipeline._notes(state, _opts(tmp_path), {"vocals": "bad.wav", "bass": "bass.wav"},
                            Settings(tmp_path / "s.json"))
    assert list(parts) == ["bass"] and state.stems["vocals"].skipped_reason
    assert "Vocals" in state.save_note and state.stems["bass"].notes == 1


def test_every_track_failing_is_one_clear_message(tmp_path, fake_writer):
    state = _state_with_stems(["vocals"])
    with pytest.raises(pipeline.FriendlyError, match="could not read"):
        pipeline._notes(state, _opts(tmp_path), {"vocals": "bad.wav"}, Settings(tmp_path / "s.json"))


def test_a_full_graphics_card_moves_the_notes_to_the_processor(tmp_path, fake_writer):
    state = _state_with_stems(["vocals", "bass"])
    parts = pipeline._notes(state, _opts(tmp_path, "cuda"), {"vocals": "big.wav", "bass": "bass.wav"},
                            Settings(tmp_path / "s.json"))
    assert set(parts) == {"vocals", "bass"} and fake_writer.made == ["cuda", "cpu"]
    assert "processor" in state.save_note


def test_the_window_names_only_work_that_counts(tmp_path, fake_writer, monkeypatch):
    """No "drum hits" on the Vocals track, no "notes" on the Drums track: merge.plan drops both, so they do not run."""
    state = _state_with_stems(["vocals", "drums", "bass"])
    shown = []
    real = fake_writer.transcribe
    monkeypatch.setattr(fake_writer, "transcribe", lambda self, *a: (
        shown.append((state.step("notes").now["stems"][0], state.step("notes").now["stage"])), real(self, *a))[1])
    files = {k: f"{k}.wav" for k in ("vocals", "drums", "bass")}
    loading = []
    pipeline._notes(state, _opts(tmp_path), files, Settings(tmp_path / "s.json"),
                    lambda: loading.append(state.step("notes").now["key"]))
    assert [w for _, w in fake_writer.asked] == ["notes", "drums", "notes"]
    assert shown == [("vocals", 0), ("drums", 3), ("bass", 0)]
    assert loading == ["load-writer"]                              # the step has started before the slow preparation
    state = _state_with_stems(["vocals", "drums"])
    opts = _opts(tmp_path)
    opts.clean_up = False                                          # everything goes into the file: everything runs
    fake_writer.asked = []
    pipeline._notes(state, opts, {"vocals": "v.wav", "drums": "d.wav"}, Settings(tmp_path / "s.json"))
    assert [w for _, w in fake_writer.asked] == ["all", "all"]


def test_the_separation_says_what_runs(tmp_path, monkeypatch):
    from songtomidi import separate as sep

    seen = []

    def fake_separate(wav, out_dir, choice, models_dir, progress, device="", on_sound=None):
        step = state.step("split")

        def call(*a):
            progress(*a)
            seen.append((step.now["key"], step.now.get("then"), step.now.get("slow", False)))
        call("download", 5e3, 2e4)                                 # a list, not the model
        call("work", 0, 10)
        if device == "cuda":
            raise RuntimeError("CUDA out of memory")
        call("work", 10, 10)
        call("work", 0, 10)
        call("work", 10, 10)
        raise pipeline.Stopped()

    monkeypatch.setattr(sep, "separate", fake_separate)
    monkeypatch.setattr(sep, "needs_download", lambda m, d: False)
    state = RunState("Song")
    state.song_seconds, state.song_rms = 10.0, 0.1
    state.song_envelope = np.zeros(240)
    with pytest.raises(pipeline.Stopped):
        pipeline._split(state, _opts(tmp_path, "cuda", split=True), "song.wav", tmp_path, Settings(tmp_path / "s.json"))
    assert seen == [("load", None, False), ("listen", "voices", False), ("load", None, True), ("listen", "voices", True),
                    ("listen", "voices", True), ("listen", "voices", True), ("tracks", "voices", True)]


def test_no_instruments_or_no_notes_is_said_plainly(tmp_path, fake_writer):
    state = _state_with_stems(["vocals"])
    state.stems["vocals"].skipped_reason = "almost silent"
    with pytest.raises(pipeline.FriendlyError, match="no instruments"):
        pipeline._notes(state, _opts(tmp_path), {"vocals": "v.wav"}, Settings(tmp_path / "s.json"))
    assert fake_writer.made == []                                  # the note writer is not even loaded
    state = _state_with_stems(["vocals"])
    with pytest.raises(pipeline.FriendlyError, match="no notes"):
        pipeline._notes(state, _opts(tmp_path), {"vocals": "empty.wav"}, Settings(tmp_path / "s.json"))


def test_the_separation_bar_never_goes_back(tmp_path, monkeypatch):
    from songtomidi import separate as sep

    seen = []

    def fake_separate(wav, out_dir, choice, models_dir, progress, device="", on_sound=None):
        for _ in range(2):                                         # Demucs: two passes, each from 0 to the end
            for n in range(11):
                progress("work", n, 10)
                seen.append(state.step("split").progress)
        os.makedirs(out_dir, exist_ok=True)
        out = {}
        for k in ("vocals", "drums", "bass", "other"):
            p = os.path.join(out_dir, f"{k}.wav")
            import soundfile as sf

            sf.write(p, np.zeros(4410, np.float32), 44100)
            out[k] = p
        return out

    monkeypatch.setattr(sep, "separate", fake_separate)
    monkeypatch.setattr(sep, "needs_download", lambda m, d: False)
    state = RunState("Song")
    state.song_seconds, state.song_rms, state.song_env_scale = 0.1, 0.1, 1.0
    state.song_envelope = np.zeros(240)
    pipeline._split(state, _opts(tmp_path, split=False), "song.wav", tmp_path, Settings(tmp_path / "s.json"))
    assert seen == sorted(seen) and seen[-1] == 1.0 and 0.45 < seen[10] < 0.55
    seen.clear()                    # with the voices split to come, the separation fills only its part of the bar
    state = RunState("Song")
    state.song_seconds, state.song_rms, state.song_env_scale = 0.1, 0.1, 1.0
    state.song_envelope = np.zeros(240)
    pipeline._split(state, _opts(tmp_path), "song.wav", tmp_path, Settings(tmp_path / "s.json"))
    assert seen == sorted(seen) and 0.3 < seen[-1] < 0.7


def test_a_full_graphics_card_moves_the_separation_to_the_processor(tmp_path, monkeypatch):
    from songtomidi import separate as sep

    devices = []

    def fake_separate(wav, out_dir, choice, models_dir, progress, device="", on_sound=None):
        devices.append(device)
        if device == "cuda":
            raise RuntimeError("CUDA out of memory. Tried to allocate 1.00 GiB")
        return {}

    monkeypatch.setattr(sep, "separate", fake_separate)
    monkeypatch.setattr(sep, "needs_download", lambda m, d: False)
    state = RunState("Song")
    state.song_seconds, state.song_rms, state.song_env_scale = 10.0, 0.1, 1.0
    state.song_envelope = np.zeros(240)
    pipeline._split(state, _opts(tmp_path, "cuda"), "song.wav", tmp_path, Settings(tmp_path / "s.json"))
    assert devices == ["cuda", "cpu"] and "processor" in state.save_note


def test_a_save_that_fails_everywhere_says_so(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path / "blocked-home"))
    (tmp_path / "blocked-home").write_text("a file, not a folder")
    blocked = tmp_path / "a-file"
    blocked.write_text("x")

    class Midi:
        def write(self, path):
            Path(path).write_bytes(b"MThd")

    opts = pipeline.Options(song=Song("Song", "", "", 10.0, ""), quality="fast", out_dir=blocked / "sub",
                            file_name="Song.mid")
    with pytest.raises(pipeline.FriendlyError, match="could not save"):
        pipeline._save(RunState("Song"), opts, Midi(), {})


def test_unexpected_errors_keep_the_details_in_the_log():
    msg, hint = pipeline._explain(KeyError("tracks"))
    assert "KeyError" not in msg + hint and "unexpected" in msg


# ---- split instruments into parts ---------------------------------------------------------------------------------

def _wav(path, left, right=None, rate=8000):
    import soundfile as sf

    x = left if right is None else np.stack([left, right], 1)
    sf.write(str(path), np.asarray(x, np.float32), rate, subtype="PCM_16")
    return str(path)


def _split_state(tmp_path, keys):
    state = RunState("Song")
    state.song_seconds = 2.0
    t = np.arange(16000) / 8000
    for k in keys:
        state.stems[k] = Stem(k, _wav(tmp_path / f"{k}.wav", 0.3 * np.sin(2 * np.pi * 220 * t)))
    state.stem_order = list(keys)
    state.start("split", 10)
    return state


def test_the_vocals_split_into_lead_and_backing_only_when_there_are_backing_vocals(tmp_path, monkeypatch):
    from songtomidi import separate as sep

    t = np.arange(16000) / 8000
    loud = {"backing": 0.1}

    def fake_split(vocals, out_dir, choice, models_dir, progress, device="", least=0.0):
        for n in (1, 0, 1, 0, 1):            # two short bars, then the real one
            progress("work", n, 2)
        os.makedirs(out_dir, exist_ok=True)
        return (_wav(os.path.join(out_dir, "lead.wav"), 0.3 * np.sin(2 * np.pi * 220 * t)),
                _wav(os.path.join(out_dir, "backing.wav"), loud["backing"] * np.sin(2 * np.pi * 330 * t)))

    monkeypatch.setattr(sep, "split_voices", fake_split)
    monkeypatch.setattr(sep, "needs_download", lambda m, d: False)
    settings = Settings(tmp_path / "s.json")
    state = _split_state(tmp_path, ["vocals", "bass"])
    done = pipeline._split_parts(state, sep.model("fast"), tmp_path, settings, "cpu", 0.5)
    assert done == ["lead and backing vocals"] and [g for g, _ in state.stems["vocals"].subs] == ["lead", "backing"]
    lead, backing = state.stems["vocals"].parts                  # each part has a lane with its own sound
    assert [lead.key, backing.key] == ["vocals/lead", "vocals/backing"] and lead.envelope.max() > backing.envelope.max() > 0
    assert state.step("split").progress > 0.5 and not state.stems["vocals"].one_singer
    loud["backing"] = 0.02                         # the model's noise, not backing vocals: the Vocals track stays one
    state = _split_state(tmp_path, ["vocals"])
    assert pipeline._split_parts(state, sep.model("fast"), tmp_path, settings, "cpu", 0.5) == []
    assert state.stems["vocals"].subs == [] and state.stems["vocals"].one_singer      # one singer: one note at a time (singer.py)

    def broken(*a, **k):
        raise RuntimeError("a model error")
    monkeypatch.setattr(sep, "split_voices", broken)
    state = _split_state(tmp_path, ["vocals"])
    assert pipeline._split_parts(state, sep.model("fast"), tmp_path, settings, "cpu", 0.5) == []
    assert "so they are one part" in state.save_note       # one part, and the run goes on
    assert not state.stems["vocals"].one_singer            # it can have a second voice


def test_the_voices_bar_and_time_left_follow_the_real_work(tmp_path, monkeypatch):
    """The voices model of "Medium" and "Quick" shows two short bars before the bar of the real work."""
    from songtomidi import separate as sep

    seen = []

    def fake_split(vocals, out_dir, choice, models_dir, progress, device="", least=0.0):
        step = state.step("split")
        for n, total in [(i, 4) for i in range(5)] + [(i, 9) for i in range(10)] + [(i, 4) for i in range(5)]:
            progress("work", n, total)
            seen.append((step.now["at"], step.fraction(), step.remaining()))
        raise RuntimeError("enough")

    monkeypatch.setattr(sep, "split_voices", fake_split)
    monkeypatch.setattr(sep, "needs_download", lambda m, d: False)
    state = _split_state(tmp_path, ["vocals"])
    state.song_seconds = 200.0
    pipeline._split_parts(state, sep.model("fast"), tmp_path, Settings(tmp_path / "s.json"), "cpu", 0.5)
    short, real = seen[:15], seen[15:]
    assert all(at is None and left > 5 for at, _, left in short)
    assert [at for at, _, _ in real] == [0, 0.25, 0.5, 0.75, 1] and real[0][1] <= 0.51 and real[-1][1] > 0.9


def test_two_guitars_panned_apart_are_split_into_left_and_right(tmp_path, monkeypatch):
    from songtomidi import separate as sep

    monkeypatch.setattr(sep, "split_voices", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no vocals")))
    t = np.arange(16000) / 8000
    a, b = np.sin(2 * np.pi * 196 * t), np.sign(np.sin(2 * np.pi * 247 * t)) * 0.5
    state = _split_state(tmp_path, ["guitar"])
    state.stems["guitar"].path = _wav(tmp_path / "g2.wav", 0.4 * a, 0.4 * b)
    assert pipeline._split_parts(state, sep.model("best"), tmp_path, Settings(tmp_path / "s.json"), "cpu", 1.0) \
        == ["the left and right guitar"]
    left, right = (p for _, p in state.stems["guitar"].subs)
    import soundfile as sf
    assert np.allclose(sf.read(left)[0], 0.4 * a, atol=1e-3) and np.allclose(sf.read(right)[0], 0.4 * b, atol=1e-3)
    state = _split_state(tmp_path, ["guitar"])                 # one guitar in the middle (a little reverb apart)
    state.stems["guitar"].path = _wav(tmp_path / "g1.wav", 0.4 * a, 0.38 * a + 0.02 * b)
    assert pipeline._split_parts(state, sep.model("best"), tmp_path, Settings(tmp_path / "s.json"), "cpu", 1.0) == []


def test_each_part_of_a_split_track_gets_its_own_notes(tmp_path, fake_writer):
    state = _state_with_stems(["vocals", "bass"])
    state.stems["vocals"].subs = [("lead", "lead.wav"), ("backing", "backing.wav")]
    parts = pipeline._notes(state, _opts(tmp_path), {"vocals": "vocals.wav", "bass": "bass.wav"},
                            Settings(tmp_path / "s.json"))
    assert [p.group for p in parts["vocals"]] == ["lead", "backing"] and [p.group for p in parts["bass"]] == [""]
    assert state.stems["vocals"].notes == 2 and [t[0] for t in state.stems["vocals"].tracks] == \
        ["lead · piano", "backing · piano"]


def _tones(path, *channels):
    """A stereo file: for each channel, [(MIDI number, start s, end s, loudness)]"""
    import soundfile as sf

    t, out = np.arange(8 * 44100) / 44100, []
    for notes in channels:
        x = np.zeros(len(t))
        for midi, a, b, loud in notes:
            f = 440 * 2 ** ((midi - 69) / 12)
            x += loud * ((t >= a) & (t < b)) * sum(np.sin(2 * np.pi * f * k * t) / k for k in (1, 2, 3))
        out.append(x)
    sf.write(path, np.stack(out, 1).astype(np.float32), 44100)
    return str(path)


class BandWriter(FakeWriter):
    """Hears a piano, a guitar, a flute and a low string, and says so."""
    def transcribe(self, path, fade=None, want="all"):
        FakeWriter.asked.append((os.path.basename(path), want))
        rows = {"piano": (0, [[0.5, 1, 60, 80]]), "acoustic guitar": (24, [[2, 3, 52, 80], [4, 5, 64, 80]]), "flute": (73, [[1, 2, 76, 80]]),
                "electric bass": (33, [[6, 7, 40, 80]])}
        return types.SimpleNamespace(tracks=[types.SimpleNamespace(name=name, program=program, notes=np.array(x, float), is_drum=False)
                                             for name, (program, x) in rows.items()])


def test_two_guitars_are_one_pass_and_each_note_goes_to_its_side(tmp_path, monkeypatch):
    from songtomidi import notes

    FakeWriter.made, FakeWriter.asked = [], []
    monkeypatch.setattr(notes, "NoteWriter", BandWriter)
    left, right = [(52, 2, 3, 0.2), (60, 0.5, 1, 0.2)], [(64, 4, 5, 0.2), (60, 0.5, 1, 0.15)]
    state = _state_with_stems(["guitar"], {"guitar": _tones(tmp_path / "guitar.wav", left, right)})
    subs = [("left", _tones(tmp_path / "left.wav", left)), ("right", _tones(tmp_path / "right.wav", right))]
    pipeline._open_parts(state, state.stems["guitar"], subs)
    parts = pipeline._notes(state, _opts(tmp_path), {"guitar": state.stems["guitar"].path}, Settings(tmp_path / "s.json"))
    assert FakeWriter.asked == [("guitar.wav", "notes")]                            # one time, not one time for each side
    keys = {g: sorted(int(n) for p in parts["guitar"] if p.group == g for n in p.notes[:, 2]) for g in ("left", "right")}
    assert {52, 60} <= set(keys["left"]) and {64, 60} <= set(keys["right"]) and 64 not in keys["left"] and 52 not in keys["right"]


def test_medium_hears_guitar_piano_and_the_others_together(tmp_path, monkeypatch):
    """The 6-track model of Medium puts one instrument into two or three tracks: the names of the note writer say who plays."""
    from songtomidi import notes

    FakeWriter.made, FakeWriter.asked = [], []
    monkeypatch.setattr(notes, "NoteWriter", BandWriter)
    files = {k: _tones(tmp_path / f"{k}.wav", [(p, 0.5, 6, 0.1)]) for k, p in (("bass", 40), ("guitar", 52), ("piano", 60), ("other", 76))}
    state, opts = _state_with_stems(list(files), files), _opts(tmp_path)
    opts.quality = "balanced"
    parts = pipeline._notes(state, opts, files, Settings(tmp_path / "s.json"))
    assert [f for f, _ in FakeWriter.asked] == ["bass.wav", "band.wav"]
    assert {k: sorted(p.name for p in ps) for k, ps in parts.items() if k != "bass"} == {
        "guitar": ["acoustic guitar", "electric bass"], "piano": ["piano"], "other": ["flute"]}
    assert pipeline._audio_files(state)[("piano", "")].endswith("band.wav") and pipeline._audio_files(state)[("bass", "")] == files["bass"]
    assert all(state.stems[k].status == Status.DONE for k in files)


def test_a_song_with_one_singer_needs_no_long_voices_split(tmp_path, monkeypatch):
    """The voices model hears the loudest pieces of the Vocals track first."""
    import contextlib

    import soundfile as sf

    from songtomidi import separate as sep

    rate, heard, second = 8000, [], [0.02]
    t = np.arange(130 * rate) / rate
    voice = (0.3 * np.sin(2 * np.pi * 220 * t) * (np.sin(t / 5) > 0)).astype(np.float32)
    sf.write(tmp_path / "vocals.wav", voice, rate)

    @contextlib.contextmanager
    def loaded(filename, out_dir, models_dir, on_progress, device, on_sound=None):
        def split(wav):
            x, r = sf.read(wav, dtype="float32")
            heard.append(len(x) / r)
            for name, y in (("lead", x), ("rest", x * second[0])):
                sf.write(os.path.join(out_dir, name + ".wav"), y, r)
            return {"vocals": os.path.join(out_dir, "lead.wav"), "instrumental": os.path.join(out_dir, "rest.wav")}
        yield split

    monkeypatch.setattr(sep, "loaded", loaded)
    split = lambda: sep.split_voices(str(tmp_path / "vocals.wav"), str(tmp_path / "v"), sep.model("best"), "", lambda *a: None, "cpu", 0.18)
    assert split() is None and heard and set(np.round(heard, 1)) == {sep.LOOK_S} and len(heard) <= sep.LOOKS
    second[0], heard[:] = 0.4, []
    assert split() is not None and len(heard) < sep.LOOKS and heard[-1] == pytest.approx(130)


def test_pitch_levels_hear_a_note_in_each_track(tmp_path):
    from songtomidi.audio import PitchLevels

    rate = 44100
    t = np.arange(rate * 2) / rate

    def tone(midi, amp):
        f = 440 * 2 ** ((midi - 69) / 12)
        return sum(amp / h * np.sin(2 * np.pi * h * f * t) for h in range(1, 5))

    _wav(tmp_path / "v.wav", tone(69, 0.5), rate=rate)
    _wav(tmp_path / "g.wav", tone(69, 0.05) + tone(52, 0.4), rate=rate)   # the voice 20 dB quieter, and its own E3
    lv = PitchLevels({("vocals", ""): str(tmp_path / "v.wav"), ("guitar", ""): str(tmp_path / "g.wav")})
    try:
        here, there = lv("guitar", "", 0.5, 69), lv("vocals", "", 0.5, 69)
        assert here < 0.25 * there and 0.05 < here / there < 0.2
        assert lv("guitar", "left", 0.5, 52) > 10 * lv("vocals", "", 0.5, 52)     # group without a file: the stem's
        assert lv("piano", "", 0.5, 69) is None and lv("vocals", "", 5.0, 69) is None
    finally:
        lv.close()


# ---- the automatic quality and the silence skip ----------------------------------------------------------------------

def test_the_automatic_quality_follows_the_speed_of_this_computer(tmp_path, monkeypatch):
    from songtomidi import app
    from songtomidi.hardware import Hardware

    monkeypatch.setattr(app, "models_folder", lambda: str(tmp_path))
    s = Settings(tmp_path / "settings.json")
    assert app.auto_quality(Hardware("cuda", "card", 8.0), s, 240) == "best"
    assert app.auto_quality(Hardware("cuda", "small card", 4.0), s, 240) == "balanced"    # Best runs out of memory
    assert app.auto_quality(Hardware("mps", "Apple M2", None), s, 240) == "best"
    # with the built-in guesses no model is quick enough on a processor: Good, because Quick has no guitar and no piano
    assert app.auto_quality(Hardware("cpu", "8 cores", None), s, 240) == "balanced"
    s.data["rates"] = {"notes-4s:cpu": 4.0}                                              # a very slow computer: the quickest one
    assert app.auto_quality(Hardware("cpu", "2 cores", None), s, 240) == "fast"
    # this processor measured a quicker note writer: Best now finishes a 4-minute song in 20 minutes
    s.data["rates"] = {"notes-4s:cpu": 0.4, "split:best:cpu": 1.0, "voices:best:cpu": 1.0}
    assert app.auto_quality(Hardware("cpu", "8 cores", None), s, 240) == "best"


def test_the_note_writer_skips_silence_and_puts_the_notes_back_in_place():
    from songtomidi.notes import compact, restore, sound_spans

    rate = 1000
    x = np.zeros(60 * rate, np.float32)
    x[10 * rate:20 * rate] = 0.5          # sound from 10 to 20 s and from 40 to 41 s
    x[40 * rate:41 * rate] = 0.5
    x[30 * rate:30 * rate + 50] = 0.5 * 10 ** (-50 / 20)       # too quiet to count
    spans = sound_spans(x, rate)
    assert [(s / rate, e / rate) for s, e in spans] == [(9.5, 20.5), (39.5, 41.5)]
    y, where = compact(x, rate, spans)
    assert len(y) == (11 + 1 + 2) * rate
    # a note at 12 s in the song is at 2.5 s in the compact audio; one at 40.2 s is at 11 + 1 + 0.7 = 12.7 s
    found = np.array([[2.5, 3.0, 60, 80], [12.7, 20.0, 62, 80], [11.5, 11.8, 64, 80]])
    back = restore(found, where)
    assert back[:, :3].tolist() == [[12.0, 12.5, 60], [40.2, 41.5, 62]]   # cut at the end of its part; the note in
    # the added silence is dropped
    # a track with sound nearly all the time is sent whole
    assert sound_spans(np.full(60 * rate, 0.5, np.float32), rate) is None


def test_keep_all_saves_the_audio_of_each_part(tmp_path):
    import pretty_midi
    import soundfile as sf

    x = np.zeros((4410, 2), np.float32)
    for name in ("vocals", "lead", "backing", "guitar", "left", "right", "bass"):
        sf.write(tmp_path / f"{name}.wav", x, 44100, subtype="PCM_16")
    state = _state_with_stems(["vocals", "guitar", "bass"])
    state.stems["vocals"].subs = [("lead", str(tmp_path / "lead.wav")), ("backing", str(tmp_path / "backing.wav"))]
    state.stems["guitar"].subs = [("left", str(tmp_path / "left.wav")), ("right", str(tmp_path / "right.wav"))]
    opts = pipeline.Options(song=Song("Song", "Band", "", 1.0, ""), quality="best", out_dir=tmp_path / "out",
                            file_name="Band - Song.mid", keep="all")
    stems = {k: str(tmp_path / f"{k}.wav") for k in ("vocals", "guitar", "bass")}
    pipeline._save(state, opts, pretty_midi.PrettyMIDI(), stems)
    folder = tmp_path / "out" / "Band - Song - instrument tracks"
    assert sorted(p.name for p in folder.iterdir()) == [
        "Bass.wav", "Guitar - left.wav", "Guitar - right.wav", "Guitar.wav",
        "Vocals - backing.wav", "Vocals - lead.wav", "Vocals.wav"]


def test_a_song_plays_while_it_still_downloads(tmp_path, monkeypatch):
    """Owner, 2026-12-28: "the loading time when listening on the suggestions are way too slow". The website is asked before the click, and the player
    gets the first bytes at once. When the quick way fails, the complete way follows, then the other copies of the song."""
    from songtomidi import preview
    from songtomidi.download import Downloaded

    song = Song("Yellow", "Coldplay", url="https://music.youtube.com/watch?v=x")
    other = Song("Yellow", "Coldplay", url="https://soundcloud.com/a/yellow")
    asked, problems, more = [], [], threading.Event()

    def ask(url, how=None):
        asked.append((url, "quick" if how is None else "complete"))
        return {"ext": "m4a", "protocol": "https"}

    def download(url, folder, on_progress, name, how, known):
        assert known["ext"] == "m4a" and how["nopart"] and how["fixup"] == "never"            # the file keeps its name and its bytes
        if problems:
            raise OSError(problems.pop(0))
        path = Path(folder) / f"{name}.m4a"
        path.write_bytes(b"abcd")
        on_progress(4, 10, None)
        assert more.wait(5)
        with path.open("ab") as f:
            f.write(b"efghij")
        return Downloaded(str(path), "mp4a", 128, 10, 266)

    monkeypatch.setattr(preview, "download", download)
    monkeypatch.setattr(preview, "look_up", ask)
    monkeypatch.setattr(preview, "other_copies", lambda s: [other] if s is song else [])
    p = preview.Previewer(tmp_path / "preview", ask=ask)
    assert p.look(song).result(5)["ext"] == "m4a" and asked == [(song.url, "quick")]          # the pointer is on the song: only a question
    name = p.prepare(song)
    status, headers, chunks, close = p.open(name, "bytes=0-")                                 # what the player of the window asks first
    assert status == 206 and next(chunks) == b"abcd" and not more.is_set()                    # it plays before the download ends
    assert headers == {"Content-Type": "audio/mp4", "Accept-Ranges": "bytes", "Content-Length": "10", "Content-Range": "bytes 0-9/10"}
    more.set()
    assert b"".join(chunks) == b"efghij"
    close()
    assert p.prepare(song) == name and len(asked) == 1                                        # one question and one download for each song
    (tmp_path / "preview" / f"{name}.m4a").unlink()                                           # the user emptied the cache
    with pytest.raises(preview.PreviewError):
        p.open(name)
    problems[:] = ["HTTP Error 403: Forbidden", "HTTP Error 403: Forbidden"]
    assert p.prepare(song) != name and asked[1:] == [(song.url, "complete"), (other.url, "complete")]
    p.clear()
    assert not (tmp_path / "preview").exists()                                                # the window closed: nothing stays on the disk
    with pytest.raises(preview.PreviewError):
        p.prepare(Song("A file", url="file:///etc/passwd"))


def test_a_sound_that_breaks_off_is_no_complete_sound(tmp_path):
    """The internet stops in the middle of a song: the player must not wait for the rest for ever, and the next click starts again."""
    from songtomidi.preview import Previewer, PreviewError

    song, times = Song("Yellow", "Coldplay", url="https://music.youtube.com/watch?v=x"), []

    def fetch(_song, _known, folder, sound, _go_on):
        times.append(1)
        folder.mkdir(exist_ok=True)
        path = folder / f"{sound.name}.m4a"
        path.write_bytes(b"abcd")
        sound.path, sound.size = str(path), 10
        sound.ready.set()
        raise ConnectionError("the internet stopped")

    p = Previewer(tmp_path / "preview", fetch=fetch, ask=lambda _url: {})
    for n in (1, 2):
        try:
            name = p.prepare(song)
        except ConnectionError:                               # the internet stopped before the answer
            continue
        *_, chunks, close = p.open(name)
        with pytest.raises(PreviewError, match="the internet stopped"):
            list(chunks)
        close()
        assert len(times) == n


def test_youtube_is_asked_the_quick_way_first(monkeypatch):
    """The quick way needs no JavaScript program. yt-dlp itself says which services answer so: when it changes them, this follows."""
    from yt_dlp.extractor.youtube import YoutubeIE

    from songtomidi import preview

    asked = []

    def look_up(url, how):
        asked.append(how)
        if "extractor_args" in how:
            raise ValueError("Sign in to confirm your age")
        return {"ext": "m4a"}

    monkeypatch.setattr(preview, "look_up", look_up)
    monkeypatch.setattr(preview, "cookies_file", lambda: None)
    assert preview.ask("https://music.youtube.com/watch?v=x") == {"ext": "m4a"}
    assert asked[0]["extractor_args"]["youtube"]["player_client"] == list(YoutubeIE._DEFAULT_JSLESS_CLIENTS) and asked[0]["js_runtimes"] == {}
    assert asked[1:] == [preview.HOW]
    asked.clear()
    preview.ask("https://soundcloud.com/a/b")
    monkeypatch.setattr(preview, "cookies_file", lambda: "cookies.txt")                       # the quick services do not know the user
    preview.ask("https://music.youtube.com/watch?v=x")
    assert asked == [preview.HOW, preview.HOW]


def test_the_parts_that_a_player_asks_for():
    from songtomidi.preview import parse_range

    assert parse_range("bytes=5-", 10) == (5, 9) and parse_range("bytes=-3", 10) == (7, 9)
    assert parse_range("bytes=20-", 10) is None and parse_range("items=1-2", 10) is None
    assert parse_range("bytes=2-100", 10) == (2, 9)


def test_the_combine_step_gives_real_velocities_and_lets_the_last_chord_ring(tmp_path):
    import soundfile as sf

    from songtomidi.audio import PitchLevels

    rate = 8000
    t = np.arange(10 * rate) / rate
    piano = (0.3 * np.where(t < 5, 0.1, 1.0) * np.sin(2 * np.pi * 220 * t) * np.where(t < 8, 1, np.exp(-(t - 8) * 1.5)))
    sf.write(tmp_path / "piano.wav", piano, rate)
    state = _state_with_stems(["piano", "drums"], {"piano": str(tmp_path / "piano.wav"), "drums": ""})
    notes = np.array([[1.0, 1.4, 57, 120], [6.0, 6.4, 57, 30], [8.0, 8.3, 57, 64]], np.float64)
    hits = np.array([[1.0, 1.1, 36, 90]], np.float64)
    planned = [("piano", Part("piano", 0, notes), MergeLine("piano", "Piano", 3, True)),
               ("drums", Part("Drums", 0, hits, is_drum=True), MergeLine("drums", "Drums", 1, True))]
    files = pipeline._audio_files(state)
    assert files == {("piano", ""): str(tmp_path / "piano.wav")}
    levels = PitchLevels(files)
    try:
        out = pipeline._dynamics(state, planned, None, levels, files)
    finally:
        levels.close()
    piano_notes = out[0][1].notes
    assert piano_notes[0, 3] < 40 < piano_notes[1, 3]          # quiet first half, loud second half: not the confidence
    assert piano_notes[2, 1] > 9.0                             # the last note rings while the track holds its pitch
    assert out[1][1].notes[0, 3] == 90                          # drums keep their velocity (no fade-out here)


def test_a_card_that_is_full_before_the_first_track(tmp_path, monkeypatch):
    """The note writer itself does not fit on the graphics card: the processor writes the notes."""
    from songtomidi import notes

    class Writer(FakeWriter):
        def __init__(self, device, on_stage):
            super().__init__(device, on_stage)
            if device == "cuda":
                raise RuntimeError("CUDA out of memory. Tried to allocate 1.00 GiB")

    FakeWriter.made, FakeWriter.asked = [], []
    monkeypatch.setattr(notes, "NoteWriter", Writer)
    state = _state_with_stems(["vocals", "bass"])
    parts = pipeline._notes(state, _opts(tmp_path, "cuda"), {"vocals": "v.wav", "bass": "b.wav"}, Settings(tmp_path / "s.json"))
    assert list(parts) == ["vocals", "bass"] and FakeWriter.made == ["cuda", "cpu"] and "processor" in state.save_note


def _short_clip(monkeypatch, **_kw):
    monkeypatch.setattr(pipeline.sounds, "choose", lambda planned, *a: planned)
    monkeypatch.setattr(pipeline, "_beats", lambda *a: (None, None))


def test_a_short_clip_keeps_its_few_notes(tmp_path, monkeypatch):
    """Each part has fewer notes than a "real" part: the MIDI file must not be empty."""
    _short_clip(monkeypatch)
    state = _state_with_stems(["piano", "bass"])
    few = lambda n, pitch: [Part("piano", 0, np.array([[i, i + 0.4, pitch, 80.0] for i in range(n)]))]
    opts, stems = _opts(tmp_path), {"piano": "p.wav", "bass": "b.wav"}
    with pipeline.Beside(state, opts, stems, "song.wav", tmp_path) as beside:
        pm = pipeline._combine(state, opts, {"piano": few(7, 60), "bass": few(4, 40)}, Settings(tmp_path / "s.json"), None, stems, beside)
    assert sum(len(i.notes) for i in pm.instruments) == 11 and len(state.final_tracks) == 2


def test_the_combine_bar_never_goes_back(tmp_path):
    state = _state_with_stems(["bass"])
    state.start("combine", 0.001)
    time.sleep(0.05)                                                # the clock of Windows moves in steps of 16 ms
    step = state.step("combine")
    assert step.fraction() == 0.95                                  # the time estimate is over already
    seen, beside = [], pipeline.Beside(state, _opts(tmp_path), {}, "song.wav", tmp_path)
    for a, b in ((0.6, 0.92), (0.92, 0.97)):
        on_piece = beside._pieces(a, b)
        for i in range(5):
            on_piece(i, 4)
            seen.append(step.progress)
    assert seen == sorted(seen) and seen[0] == 0.95 and seen[-1] == 0.97
    with beside:
        pass
    with pytest.raises(Stopped):                                    # the song is done: what still runs ends
        on_piece(0, 4)


def test_a_full_disk_is_not_a_bad_file(tmp_path, monkeypatch):
    def full(*a, **kw):
        raise RuntimeError("ffmpeg: av_interleaved_write_frame(): No space left on device")

    monkeypatch.setattr(pipeline.A, "to_wav", full)
    monkeypatch.setattr(pipeline.A, "ensure_ffmpeg_on_path", lambda: None)
    state = RunState("Song")
    opts = _opts(tmp_path)
    opts.song = Song("Song", path=str(tmp_path / "x.wav"))
    pipeline.run(state, opts, Settings(tmp_path / "s.json"))
    assert state.error == "The disk is full." and "different file" not in state.error_hint


def test_the_folder_that_the_user_chooses_during_a_run_stays(tmp_path, monkeypatch):
    window = Settings(tmp_path / "s.json")

    def user_chooses(state, opts):
        window.reload()
        window.last_output_dir = tmp_path / "New folder"
        window.save()
        raise pipeline.FriendlyError("stop here")

    monkeypatch.setattr(pipeline, "_find", user_chooses)
    pipeline.run(RunState("Song"), _opts(tmp_path), Settings(tmp_path / "s.json"))
    assert Settings(tmp_path / "s.json").last_output_dir == tmp_path / "New folder"


def test_a_damaged_list_of_models_goes_away(tmp_path):
    """A page of a company network in place of the list, or half a file after a power cut: each conversion would stop until the user deletes it."""
    from songtomidi.separate import _drop_damaged_lists

    bad, half, good = (tmp_path / n for n in ("download_checks.json", "vr_model_data.json", "mdx_model_data.json"))
    bad.write_text("<html>Access denied</html>")
    half.write_text('{"a": ')
    good.write_text('{"a": 1}')
    _drop_damaged_lists(str(tmp_path))
    assert not bad.exists() and not half.exists() and good.read_text() == '{"a": 1}'
    _drop_damaged_lists(str(tmp_path / "not there"))


def test_the_memory_of_the_processor_is_full():
    from songtomidi.notes import out_of_memory

    assert out_of_memory(RuntimeError("[enforce fail] DefaultCPUAllocator: can't allocate memory: you tried to allocate 9 bytes"))
    assert out_of_memory(MemoryError()) and out_of_memory(RuntimeError("CUDA out of memory")) and not out_of_memory(ValueError("no memory of it"))


def test_an_error_of_the_driver_goes_to_the_processor():
    from songtomidi import card

    for text in ("cuDNN error: CUDNN_STATUS_INTERNAL_ERROR", "unable to find an engine to execute this convolution", "CUDA error: launch failure"):
        assert card.gave_up(RuntimeError(text), "cuda") and not card.gave_up(RuntimeError(text), "cpu")
    assert not card.gave_up(ValueError("a wrong file"), "cuda") and not card.gave_up(Stopped(), "cuda")


def test_a_recording_with_one_channel_upside_down_is_turned(tmp_path):
    """Both channels together would be silent."""
    import soundfile as sf

    from songtomidi import audio

    x = 0.3 * np.sin(np.arange(44100) / 20)
    turned, usual = str(tmp_path / "a.wav"), str(tmp_path / "b.wav")
    sf.write(turned, np.stack([x, -x], 1), 44100)
    sf.write(usual, np.stack([x, 0.2 * x], 1), 44100)
    assert audio.upside_down(turned) and not audio.upside_down(usual)
    audio.turn_right_side(turned)
    assert not audio.upside_down(turned) and audio.rms(audio.read_mono(turned)[0]) == pytest.approx(audio.rms(x), rel=0.01)
    assert audio.rms(audio.read_mono(usual)[0]) == pytest.approx(0.6 * audio.rms(x), rel=0.01)                  # the middle


def test_the_two_sides_of_a_guitar_track(tmp_path):
    import soundfile as sf

    from songtomidi import audio

    a, b = (0.3 * np.sin(np.arange(600_000) / k) for k in (20, 31))
    left, right, seen = str(tmp_path / "l.wav"), str(tmp_path / "r.wav"), []
    for name, sides, spread in (("two", (a, b), 1.0), ("middle", (a, a), 0.0)):
        sf.write(tmp_path / f"{name}.wav", np.stack(sides, 1), 44100)
        assert audio.split_sides(str(tmp_path / f"{name}.wav"), left, right, seen.append) == pytest.approx(spread, abs=0.02)
    sf.write(tmp_path / "two.wav", np.stack([a, b], 1), 44100)
    audio.split_sides(str(tmp_path / "two.wav"), left, right)
    assert np.allclose(sf.read(left)[0], a, atol=1e-4) and np.allclose(sf.read(right)[0], b, atol=1e-4) and seen[-1] == 1.0


def test_an_instrument_that_plays_only_the_intro_is_in_the_song():
    """8 s of piano alone in a song of 4 minutes is less than 3 % of its loudness."""
    piano, band, noise = np.zeros(240), np.full(240, 0.2), np.full(240, 0.002)
    piano[:8], band[:8] = 0.03, 0.0
    mix = float(np.sqrt(np.mean(piano ** 2 + band ** 2)))
    assert np.sqrt(np.mean(piano ** 2)) / mix < pipeline.QUIET_STEM
    assert pipeline._alone([piano, band, noise], mix) == [True, True, False]
