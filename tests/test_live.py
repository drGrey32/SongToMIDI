"""Results of a step before it is finished (live.py): the sound of the instruments and the first draft of the notes."""
from __future__ import annotations

import time
import types
from itertools import pairwise

import numpy as np
import pytest

from songtomidi import separate as sep
from songtomidi import worker
from songtomidi.live import DRAFT_MAX, LiveNotes, LiveSound
from songtomidi.notes import in_song
from songtomidi.state import RunState, Status, Stem


def _bits(state, kind):
    return [v for k, v in state.bits.items() if k.startswith(kind + ":")]


def test_each_result_is_sent_once():
    state = RunState("Song")
    state.add_bit("live", {"at": 0, "v": {"bass": [0.5]}})
    have: set = set()
    _view, new = worker.view_of(state, have)
    assert list(new) == ["live:0"]
    state.add_bit("draft:bass", np.array([[0.0, 0.5, 40]]))
    _view, new = worker.view_of(state, have)
    assert list(new) == ["draft:bass:1"] and worker._plain(new["draft:bass:1"]) == [0.0, 0.5, 40.0]
    assert worker.view_of(state, have)[1] == {}


def test_the_view_says_what_runs_and_what_was_found():
    state = RunState("Song")
    state.start("split")
    state.step("split").now = {"key": "listen", "at": 0.5, "pass": 1, "passes": 2}
    state.stems["bass"], state.stem_order = Stem("bass", found=12), ["bass"]
    view, _ = worker.view_of(state, set())
    split = next(s for s in view["steps"] if s["key"] == "split")
    assert split["now"]["key"] == "listen" and view["stems"][0]["found"] == 12
    state.finish("split", "Separated 6 tracks")
    split = next(s for s in worker.view_of(state, set())[0]["steps"] if s["key"] == "split")
    assert split["now"] == {}


def test_draft_notes_come_in_a_limited_number_of_pieces():
    state = RunState("Song")
    draft = LiveNotes(state, "vocals", 7200.0)
    for i in range(1800):                                      # two hours, a piece of the note writer every 4 s
        draft.add(np.array([[i * 4.0, i * 4.0 + 1, 60.0]] * 8), i * 4.0, last=i == 1799)
    pieces = _bits(state, "draft:vocals")
    assert len(pieces) <= 151 and DRAFT_MAX <= sum(len(p) for p in pieces) <= DRAFT_MAX + 200


def test_a_time_in_the_compact_audio_goes_back_to_the_song():
    where = [(10.0, 0.0, 5.0), (60.0, 6.0, 4.0)]               # sound at 10-15 s and at 60-64 s, 1 s between them
    assert in_song(2.0, where) == 12.0 and in_song(5.5, where) == 60.0 and in_song(7.0, where) == 61.0
    assert in_song(99.0, where) == 64.0 and in_song(3.0, None) == 3.0


def test_the_measured_progress_of_a_track_and_the_time_left():
    stem = Stem("bass", estimate=1.0, started=0.0, status=Status.ACTIVE)
    stem.progress = 0.4
    assert stem.fraction() == 0.4
    state = RunState("Song")
    state.start("split", 1000)
    state.step("split").left = (90.0, time.monotonic())
    assert 89 < state.step("split").remaining() <= 90


def test_a_broken_picture_never_stops_the_separation():
    state = RunState("Song")
    live = LiveSound(state, np.ones(240), 100.0)
    live.add(0.0, 44100, None, None, ["bass"])
    live.add(0.0, 44100, None, None, ["bass"])
    assert live.broken and not state.bits

    class Model:
        sources, samplerate = ["Bass", "Drums"], 100

        def forward(self, mix):
            return types.SimpleNamespace(ndim=4, shape=(1, 2, 2, 100))

    def fails(*_a):
        raise ValueError("no picture")

    undo: list = []
    original = Model.forward
    sep._pass_on(Model, undo, fails, lambda m: (["bass", "drums"], 100.0), float)
    sep._Hub.item = 50
    assert Model().forward("mix").ndim == 4                    # the result comes back, although the picture failed
    seen = []
    sep._pass_on(Model, undo, lambda *a: seen.append(a[0]), lambda m: (["bass", "drums"], 100.0), float)
    Model().forward("mix")
    assert seen == [0.5]                                       # 50 samples at 100 Hz: the piece starts at 0.5 s
    for owner, name, old in reversed(undo):
        setattr(owner, name, old)
    assert Model.forward is original


def test_the_loudness_of_each_instrument_is_on_the_scale_of_the_song():
    torch = pytest.importorskip("torch")
    state = RunState("Song")
    levels = np.linspace(0.2, 1.0, 10)
    live = LiveSound(state, levels, 10.0)                      # 10 columns of 1 s
    t = torch.arange(300) / 100.0
    tone = torch.sin(2 * torch.pi * 10 * t)
    mix = (3 * tone).expand(1, 2, -1)                          # the model works at a level of its own
    out = torch.stack([0.5 * 3 * tone, 0.25 * 3 * tone]).view(1, 2, 1, -1).expand(1, 2, 2, -1)
    live.add(4.0, 100.0, mix, out, ["bass", "drums"])
    (bit,) = _bits(state, "live")
    assert bit["at"] == 4
    assert np.allclose(bit["v"]["bass"], 0.5 * levels[4:7], atol=0.01)
    assert np.allclose(bit["v"]["drums"], 0.25 * levels[4:7], atol=0.01)


def test_demucs_gives_its_pieces_to_the_window():
    """A stand-in for audio-separator's demucs/apply.py: apply_model() calls itself by its global name for each piece."""
    module = types.ModuleType("apply")
    exec(
        "def apply_model(model, mix, shifts=1, split=True):\n"
        "    if split:\n"
        "        return [apply_model(model, m, shifts=0, split=False) for m in model.pieces(mix)]\n"
        "    return model.out\n", module.__dict__)
    class Model:
        sources, samplerate, out = ["Bass", "Drums"], 100, np.zeros((1, 2, 2, 50))

        def pieces(self, _mix):
            for start in (30, 230):                            # 0.3 s into the 0.5 s of silence before the song
                yield types.SimpleNamespace(tensor=np.zeros((1, 2, 400)), offset=start, length=50)

    seen, undo = [], []
    original = module.apply_model
    sep._pass_on_demucs(module, undo, lambda start, rate, mix, out, names: seen.append((round(start, 3), mix.shape[-1], names)),
                        moved=True)
    assert len(module.apply_model(Model(), "song")) == 2
    assert seen == [(-0.2, 50, ["bass", "drums"]), (1.8, 50, ["bass", "drums"])]
    assert undo == [(module, "apply_model", original)]


def test_the_note_writer_reports_a_draft_and_measured_progress(tmp_path, monkeypatch):
    """The real NoteWriter with a stand-in for dettato: pieces of 8 s that start every 2 s."""
    import sys

    from songtomidi import notes, pipeline
    from songtomidi.search import Song
    from songtomidi.settings import Settings

    class Tensor(np.ndarray):
        def cpu(self):
            return self

        def numpy(self):
            return np.asarray(self)

    class Transcriber:
        def _layout(self, n, hop_frac):
            return 128000, 400, 0, list(range(0, n + 64000, 32000)), 64000, 200

        def windows(self, audio, hop_frac=0.25, batch=2, taps=()):
            starts = self._layout(len(audio), hop_frac)[3]
            for i in range(0, len(starts), batch):
                part = starts[i:i + batch]
                yield part, {"onset": np.zeros((len(part), 1)).view(Tensor)}, {}

        def notes(self, _maps):                                  # one note each second of the piece
            on = np.arange(8.0) + 0.5
            return {"onset": on, "offset": on + 0.4, "pitch": np.full(8, 60)}

        def run(self, audio):
            return list(self.windows(audio))

    class Dettato:
        def __init__(self):
            self.transcriber = Transcriber()

        def transcribe(self, x, rate):
            seen.append([])
            self.transcriber.run(np.zeros(int(len(x) / rate * 16000)))
            track = types.SimpleNamespace(name="piano", program=0, notes=np.array([[0.5, 1.0, 60, 80]]), is_drum=False)
            return types.SimpleNamespace(tracks=[track])

    seen: list = []
    fake = types.ModuleType("dettato")
    fake.Dettato = types.SimpleNamespace(from_pretrained=lambda _device: Dettato())
    monkeypatch.setitem(sys.modules, "dettato", fake)
    monkeypatch.setattr(notes.NoteWriter, "free", lambda self: None)
    import soundfile as sf

    state = RunState("Song")
    state.song_seconds, state.stem_order = 20.0, ["bass", "piano"]
    for k in state.stem_order:
        sf.write(str(tmp_path / f"{k}.wav"), np.sin(np.arange(20 * 8000) / 5).astype(np.float32) * 0.3, 8000)
        state.stems[k] = Stem(k, str(tmp_path / f"{k}.wav"))
    opts = pipeline.Options(song=Song("Song"), quality="fast", out_dir=tmp_path, file_name="Song.mid")
    step, fractions = state.step("notes"), []
    add = state.add_bit
    monkeypatch.setattr(state, "add_bit", lambda kind, v: (fractions.append((step.fraction(), step.now["at"])), add(kind, v)))
    pipeline._notes(state, opts, {k: state.stems[k].path for k in state.stem_order}, Settings(tmp_path / "s.json"))
    draft = np.concatenate(_bits(state, "draft:bass"))
    assert np.allclose(np.sort(draft[:, 0]), np.arange(20) + 0.5)       # each second one time, at its place in the song
    assert state.stems["bass"].found == 20
    assert [f for f, _ in fractions] == sorted(f for f, _ in fractions) and fractions[-1][1] == 1.0
    assert len(seen) == 2
    # a long track goes to the note writer in pieces, and gives the same picture
    monkeypatch.setattr(notes, "LONG_PIECE_S", 8)
    monkeypatch.setattr(notes, "CUT_S", 0.4)
    stages, shares = [], []
    writer = notes.NoteWriter("cpu", stages.append)
    writer.on_draft = lambda found, share, at: shares.append((share, at, found))
    result = writer.transcribe(state.stems["bass"].path, None, "all")
    draft = np.concatenate([x for _, _, x in shares])
    assert len(result.tracks) == 1 and len(result.tracks[0].notes) == 3 and result.seconds == 20.0
    starts = result.tracks[0].notes[:, 0]
    assert starts[0] == 0.5 and abs(starts[1] - 7.2) < 0.5 and abs(starts[2] - 13.8) < 0.5
    assert [s for s, _, _ in shares] == sorted(s for s, _, _ in shares) and shares[-1][0] == 1.0 and shares[-1][1] == 20.0
    assert 19 <= len(draft) <= 22 and draft[:, 0].max() < 20


def test_the_drum_model_says_how_far_it_is(monkeypatch):
    """The line in the window goes through the Drums track as through the others: from the real work of the four networks."""
    import sys

    from songtomidi import notes

    torch = pytest.importorskip("torch")
    infer = types.ModuleType("dettato.drums.infer")
    infer.FPS, infer.KEYS, infer.peaks = 50, [36, 38], lambda prob, limit: (np.array([50, 100]), np.array([0, 1]))
    empty = {name: types.ModuleType(name) for name in ("dettato", "dettato.drums")}
    for name, module in {**empty, "dettato.drums.infer": infer}.items():
        monkeypatch.setitem(sys.modules, name, module)

    class Kit(torch.nn.Module):
        def __init__(self):
            super().__init__()
            self.stem, self.on = torch.nn.Identity(), torch.nn.Identity()

        def hear(self, x):                                       # a long track goes in as two pieces
            for piece in x.chunk(2, 1):
                self.stem(piece[:, None])
            return self.on(x)

        def forward(self, x):
            return self.hear(x), x

    class Expert(torch.nn.Module):
        def __init__(self):
            super().__init__()
            self.base, self.cq, self.rnn, self.ln = Kit(), torch.nn.Identity(), torch.nn.Identity(), torch.nn.Identity()

        def forward(self, x):
            return self.ln(self.rnn(self.cq(self.base.hear(x))))

    drums, got = types.SimpleNamespace(kit=Kit(), experts=[Expert(), Expert(), Expert()], th_kit=0.5), []
    writer = notes.NoteWriter.__new__(notes.NoteWriter)
    writer.device, writer._want, writer._piece = "cpu", "drums", notes.Piece(0, 1, 0.0, 10.0)
    writer.on_draft = lambda found, share, at: got.append((len(found), share, at))
    writer._watch_drums(drums)

    def run():
        for net in (drums.kit, *drums.experts):
            net(torch.zeros(1, 8, 2))
    run()
    places = [at for _, _, at in got]
    assert places == sorted(places) and places[0] < 1 and places[-1] == 10.0 and len(set(places)) > 12
    assert [n for n, _, _ in got if n] == [2] and next(share for n, share, _ in got if n) < 0.2       # the hits come early, one time
    writer._want, before = "all", len(got)                       # a song that is not separated: the other model says where it is
    run()
    assert len(got) == before


def test_the_note_writer_runs_only_the_models_that_count(tmp_path, monkeypatch):
    import sys

    import soundfile as sf

    from songtomidi import notes

    ran = []

    class Dettato:
        def __init__(self):
            self.drums = types.SimpleNamespace(transcribe=lambda x: ran.append("drums") or ["hit"])

        def pitched(self, x):
            ran.append("pitched")
            return None, None, {"transcribed": 1, "dropped": 0, "inserted": 0}, ["note"], {}

        def transcribe(self, x, rate):
            _, _, info, groups, _ = self.pitched(x)
            return types.SimpleNamespace(tracks=[], found=groups + self.drums.transcribe(x), kept=info["transcribed"])

    fake = types.ModuleType("dettato")
    fake.Dettato = types.SimpleNamespace(from_pretrained=lambda _device: Dettato())
    monkeypatch.setitem(sys.modules, "dettato", fake)
    path = str(tmp_path / "x.wav")
    sf.write(path, np.sin(np.arange(8000 * 4) / 5).astype(np.float32) * 0.3, 8000)
    stages: list = []
    writer = notes.NoteWriter("cpu", stages.append)
    assert writer.transcribe(path, None, "notes").found == ["note"] and ran == ["pitched"] and stages == []
    assert writer.transcribe(path, None, "drums").found == ["hit"] and ran == ["pitched", "drums"] and stages == [3]
    assert writer.transcribe(path).found == ["note", "hit"]


def test_the_window_gets_the_parts_of_a_track_and_then_the_tracks_of_the_file():
    """The lanes of the wait open into parts, so the Saved view has no track that the wait did not show."""
    state, have = RunState("Song"), set()
    vocals = Stem("vocals", "v.wav", np.ones(4), status=Status.ACTIVE)
    vocals.parts = [Stem("vocals/lead", "l.wav", np.ones(4), status=Status.DONE, notes=3, roll=np.zeros((3, 3))),
                    Stem("vocals/backing", "b.wav", np.ones(4), found=2)]
    state.stems, state.stem_order = {"vocals": vocals}, ["vocals"]
    view, data = worker.view_of(state, have)
    assert [(p["name"], p["status"], p["notes"], p["found"]) for p in view["stems"][0]["parts"]] \
        == [("lead", "done", 3, 0), ("backing", "waiting", 0, 2)]
    assert {"env:vocals/lead", "env:vocals/backing", "roll:vocals/lead"} <= set(data) and "roll:vocals/backing" not in data
    assert view["tracks"] == [] and view["final"] is None
    state.final_rolls, state.final_tracks = [np.zeros((3, 3))], [("Vocals", 3, np.ones(4), "vocals")]
    view, data = worker.view_of(state, have)                 # the run still finds the beats and saves the file
    assert view["tracks"] == [{"name": "Vocals", "notes": 3, "stem": "vocals"}] and list(data) == ["final:0"]
    assert view["final"] is None


def test_the_pieces_of_a_long_track_are_cut_where_it_is_quiet():
    from songtomidi import notes

    rate = 1000
    x = np.ones(20 * 60 * rate, np.float32)
    x[int(405.2 * rate): int(405.6 * rate)] = 0                       # quiet places near 1/3 and 2/3
    x[int(794.0 * rate): int(794.3 * rate)] = 0
    pieces = notes.long_pieces(x, rate)
    assert len(pieces) == 3 and pieces[0][0] == 0 and pieces[-1][1] == len(x)
    assert 405.2 * rate <= pieces[0][1] <= 405.6 * rate and 794.0 * rate <= pieces[1][1] <= 794.3 * rate
    assert all(b == c for (_, b), (c, _) in pairwise(pieces))
    assert notes.long_pieces(x[: 8 * 60 * rate], rate) == [(0, 8 * 60 * rate)]


def test_the_last_report_is_in_the_view_when_the_run_ends():
    """The process can end while its last, large report is on the way: the run is not over before it is read."""
    import threading

    run = worker.ProcessRun.__new__(worker.ProcessRun)
    ends, sent = threading.Event(), [({"finished": False}, {}), ({"finished": True}, {"final:0": [1]})]

    class Conn:
        def recv(self):
            if len(sent) == 1:
                ends.wait(5)                                              # it reads the last report now
            if not sent:
                raise EOFError
            return sent.pop(0)

    run.conn, run._lock, run._all_read, run.view, run.data, run.pid = Conn(), threading.Lock(), threading.Event(), None, {}, 0
    run.proc = types.SimpleNamespace(is_alive=lambda: False, join=lambda *a: None, exitcode=0)
    run._clean_up = lambda: None
    reader = threading.Thread(target=run._receive)
    reader.start()
    assert run.alive                                                       # the process has ended, its report is not here
    ends.set()
    reader.join()
    assert not run.alive and run.read() == ({"finished": True}, {"final:0": [1]})


def test_without_a_graphics_card_the_note_writer_does_half_the_work(monkeypatch):
    """dettato asks for the mean of all pieces (every 2 s) and of every second one: on a processor, both are the pieces every 4 s."""
    from songtomidi import notes

    calls, moved = [], []

    def run(audio, hop_frac=0.25, batch=2, taps=(), sub_hop_frac=None, sub_taps=()):
        calls.append((hop_frac, taps, sub_hop_frac))
        out = f"maps {hop_frac}", {k: f"{k} {hop_frac}" for k in taps}
        return out if sub_hop_frac is None else (*out, ("other maps", {k: k for k in sub_taps}))

    model = types.SimpleNamespace(to=lambda **kw: moved.append(kw))
    transcriber = types.SimpleNamespace(run=run, model=model)
    notes._quicker(transcriber)
    maps, heard, (maps2, heard2) = transcriber.run([0.0], hop_frac=0.25, batch=2, taps=("hidden",), sub_hop_frac=0.5, sub_taps=("hidden", "stem"))
    assert calls == [(0.5, ("hidden", "stem"), None)] and maps == maps2 == "maps 0.5"
    assert heard == {"hidden": "hidden 0.5"} and heard2 == {"hidden": "hidden 0.5", "stem": "stem 0.5"}
    assert heard.pop("hidden") and "hidden" in heard2                       # dettato takes it out of the first one
    assert transcriber.run([0.0]) == ("maps 0.25", {})                      # another use of it stays as it is
    notes._quicker(types.SimpleNamespace(run=run))                          # another dettato: no error


def test_the_time_left_never_goes_away_and_grows_when_a_step_is_late():
    """"Less than 1 min left" must not stay for minutes, and the time must not go away after the separation (owner, 2026-12-26)."""
    state = RunState("Song")
    for s in state.steps:
        s.estimate = 5
    for key in [s.key for s in state.steps]:
        state.start(key, 5)
        step = state.step(key)
        after = sum(s.estimate for s in state.steps if s.status == Status.WAITING)
        assert 0 < step.remaining() <= 5
        for late, left in ((0.0, 0), (100, 50), (300, 150)):                   # with the estimate, and with a measured time
            step.left, step.started = None, time.monotonic() - 5 - late
            assert step.remaining() == pytest.approx(left, abs=0.1)
            step.left = (3.0, time.monotonic() - 3 - late)
            assert step.remaining() == pytest.approx(left, abs=0.1)
            assert worker.view_of(state, set())[0]["remaining"] == pytest.approx(left + after, abs=0.2)
        state.finish(key, "")


def local_tops(p, limit):
    """As dettato.drums.infer.peaks: (frame, lane) of each local maximum over the limit of its lane"""
    before, after = np.vstack([p[:1], p[:-1]]), np.vstack([p[1:], p[-1:]])
    return np.nonzero((p >= limit) & (p >= before) & (p >= after))


def test_the_hits_of_a_drums_track():
    """Up to 0.39, 43 % of the snare hits and 75 % of the toms were missing: the drum model was 0.25 to 0.5 sure of them."""
    from songtomidi import notes as N

    keys = [36, 37, 38, 39, 42, 45, 54]
    kit = np.zeros((100, len(keys)))
    kit[10, 0], kit[20, 2], kit[30, 5], kit[40, 4], kit[50, 6] = 0.9, 0.4, 0.45, 0.45, 0.55    # bass drum, soft snare, tom; no hi-hat, no tambourine
    kit[60, 1], kit[61, 2] = 0.55, 0.4                                                        # one stroke of a side stick
    kit[70, 2], kit[70, 3] = 0.9, 0.8                                                         # a snare and claps together
    kit[80, 0], kit[81, 0] = 0.9, 0.6                                                         # between two frames
    at, key, loud = N.drum_hits(kit, kit, np.full_like(kit, 0.7), keys, local_tops)
    hits = [(round(float(t), 3), int(k)) for t, k in zip(at, key)]
    assert hits[:2] == [(0.2, 36), (0.4, 38)] and hits[2:5] == [(1.2, 37), (1.4, 38), (1.4, 39)]
    assert hits[5][1] == 36 and 1.6 < hits[5][0] < 1.61 and len(hits) == 6 and (loud == 0.7).all()     # no sure tom: none
    kit[90, 5] = 0.8
    assert [int(k) for k in N.drum_hits(kit, kit, kit, keys, local_tops)[1]].count(45) == 2
    assert [len(x) for x in N.drum_hits(kit[:0], kit[:0], kit[:0], keys, local_tops)] == [0, 0, 0]


def test_the_congas():
    """Up to 0.40, 2 % of the hits of congas and bongos were found: the drum model hears them, but it was only 0.1 to 0.4 sure of most of them."""
    from songtomidi import notes as N

    keys, found = [36, 38, 42, 62, 63], lambda kit: [int(k) for k in N.drum_hits(kit, kit, kit, keys, local_tops)[1]]
    kit = np.zeros((3000, len(keys)))                                    # a minute
    kit[::20, 2] = 0.9                                                   # a hi-hat each 0.4 s
    hands = kit.copy()
    hands[5:1005:20, 3], hands[5:1005:60, 4] = 0.15, 0.2                 # soft hits: nobody knows
    assert not {62, 63} & set(found(hands))
    hands[25:225:60, 4] = 0.5                                            # four clear hits at the start
    got = found(hands)
    assert got.count(63) > 4 and got.count(62) > 10 and got.count(42) == 150
    late = N.drum_hits(hands, hands, hands, keys, local_tops)
    assert max(t for t, k in zip(late[0], late[1]) if k in (62, 63)) < 15    # 10 s around the clear ones, not in the rest of the song
