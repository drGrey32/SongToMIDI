"""The original song without the voice (minus.py)."""
import functools
import io

import numpy as np
import pytest
import soundfile as sf

from songtomidi import balance
from songtomidi import minus as M
from songtomidi.yamaha import PIECE_LOUD

T = np.arange(40 * M.RATE) / M.RATE


def two(x):
    return np.stack([x, x], 1).astype(np.float32)


def reader(x):
    def read(a, b):
        i, j = int(round(a * M.RATE)), int(round(b * M.RATE))
        return np.pad(x[max(i, 0): j], ((max(0, -i), max(0, j - len(x))), (0, 0))), M.RATE
    return read


def heard(data):
    return sf.read(io.BytesIO(data), always_2d=True)[0]


def test_the_pieces_of_a_part():
    assert M.pieces(-2.0, 10.0, 60.0) == [0] and M.pieces(12.0, 27.0, 60.0) == [0, 1, 2]
    assert M.pieces(14.1, 26.0, 60.0) == [1] and M.pieces(14.1, 27.0, 60.0) == [1, 2]
    assert M.pieces(56.0, 70.0, 60.0) == [4] and M.pieces(61.0, 62.0, 60.0) == []
    look = 512 * 800
    assert 2 * look < (M.STEP + 2 * M.EDGE) * M.RATE <= 2.5 * look
    assert pytest.approx(look / 2, rel=0.01) == M.EDGE * M.RATE                              # two looks at each moment


def test_the_pieces_join_without_a_seam(tmp_path):
    song = two(0.3 * np.sin(2 * np.pi * 220 * T))
    for i in range(2, -1, -1):
        M._store(reader(song)(i * M.STEP - M.JOIN, (i + 1) * M.STEP + M.JOIN)[0], M.RATE, str(M.file_of(tmp_path, i)))
    got, _ = M.joined(tmp_path, 11.0, 30.0)
    want, _ = reader(song)(11.0, 30.0)
    assert got.shape == want.shape and np.abs(got - want).max() < 0.02
    assert not M.joined(tmp_path, 42.0, 44.0)[0].any()                    # not there


def test_a_loop_goes_on_into_its_start():
    """The last moment of a loop goes over into the moment before its start."""
    song = two(0.3 * np.sin(2 * np.pi * 331.7 * T))
    x = heard(M.part(reader(song), 2.0, 6.13, True, (2.0, 6.13)))[:, 0]
    lead = int(round(M.LEAD * M.RATE))
    step = np.abs(np.diff(np.concatenate([x[-200:], x[lead: lead + 200]])))
    assert step[199] <= np.abs(np.diff(x[lead: lead + 2000])).max() * 1.1


def test_the_end_of_a_loop_is_on_the_beat():
    """The grid of the beats is 9 ms late there."""
    rng = np.random.default_rng(1)
    hit = rng.normal(size=4000) * np.exp(-np.arange(4000) / 500)
    song = np.zeros(len(T))
    for k in range(60):
        at = int((1 + k * 0.5) * M.RATE)
        song[at: at + 4000] += hit * (0.3 if k % 2 else 0.15 + 0.1 * (k % 4 == 0))
    assert M._even(reader(two(song)), 3.0, 11.009) == pytest.approx(11.0, abs=0.002)
    assert M._even(reader(two(0.2 * np.sin(2 * np.pi * 220 * T))), 3.0, 11.009) == 11.009        # nothing to hear there: it stays


def test_the_song_is_as_loud_as_the_style():
    loud = np.where(T < 20, 0.3, 0.03)
    read = reader(two(loud * np.sin(2 * np.pi * 440 * T)))
    level = lambda x: 10 * np.log10(sum(10 ** (balance.measure(side, M.RATE) / 10) for side in x.T))
    assert level(heard(M.part(read, 4.0, 8.0, False, (4.0, 8.0)))) == pytest.approx(balance.EACH + PIECE_LOUD, abs=0.3)
    assert level(heard(M.part(read, 24.0, 28.0, False, (24.0, 28.0)))) == pytest.approx(balance.EACH + PIECE_LOUD, abs=0.3)
    assert level(heard(M.part(read, 24.0, 26.0, False, (4.0, 8.0)))) == pytest.approx(balance.EACH + PIECE_LOUD - 20, abs=0.3)      # a fill


def test_the_separated_instruments_are_not_changed(tmp_path):
    for k, f in (("bass", 110), ("drums", 330), ("vocals", 550)):
        sf.write(tmp_path / f"{k}.wav", two(0.1 * np.sin(2 * np.pi * f * T)), M.RATE)
    x, _ = M.together({k: str(tmp_path / f"{k}.wav") for k in ("bass", "drums", "vocals")}, 1.0, 3.0)
    assert np.abs(x - two(0.1 * np.sin(2 * np.pi * 110 * T) + 0.1 * np.sin(2 * np.pi * 330 * T))[M.RATE: 3 * M.RATE]).max() < 1e-3


def test_a_track_that_the_library_turned_down_gets_its_level_back(tmp_path):
    """The voice has a peak of 1.25 in the song: its file has 1."""
    voice, bass = 1.25 * np.sin(2 * np.pi * 550 * T[: 5 * M.RATE]), 0.3 * np.sin(2 * np.pi * 110 * T[: 5 * M.RATE])
    for name, x in (("song", voice + bass), ("vocals", voice / 1.25), ("bass", bass)):
        sf.write(tmp_path / f"{name}.wav", two(x), M.RATE, subtype="FLOAT")
    with M.Mix(str(tmp_path / "song.wav"), {k: str(tmp_path / f"{k}.wav") for k in ("bass", "vocals")}) as mix:
        assert mix.gains.tolist() == [pytest.approx(1.25, abs=0.001), 1.0]
        mix.write(tmp_path, 0)
    x, _ = M.joined(tmp_path, 1.0, 4.0)
    assert np.abs(x[:, 0] - bass[M.RATE: 4 * M.RATE]).max() < 0.02


class Run:
    """A process that makes nothing by itself."""
    alive, view = True, {"steps": [{"key": "split", "now": {"key": "get", "at": 0.5}}]}

    def __init__(self, job):
        self.job, self.told, self.ended = job, [], False

    def read(self):
        return self.view, {}

    def tell(self, name, value):
        self.told.append((name, value))

    def end(self):
        self.ended = True


def test_the_page_gets_what_it_needs_first(tmp_path):
    runs = []
    maker = M.Maker(lambda job: runs.append(Run(job)) or runs[-1])
    want = functools.partial(maker.want, "song.webm", str(tmp_path), device=lambda: "cpu")
    want([2, 3])
    assert runs[0].job.wanted == [2, 3]
    assert want([2, 3])["getting"] == 0.5 and runs[0].told == []
    want([5, 2, 3])
    assert runs[0].told == [("wanted", [5, 2, 3])] and len(runs) == 1
    M.file_of(tmp_path, 5).write_bytes(b"x")
    want([5])
    assert len(runs) == 1 and runs[0].told[1:] == []                      # it is there
    maker.want("other.webm", str(tmp_path / "b"), [0], lambda: "cpu")
    assert runs[0].ended and len(runs) == 2                               # another song
    runs[1].alive = False                                                 # it stopped with no word
    assert maker.want("other.webm", str(tmp_path / "b"), [0], lambda: "cpu")["failed"] and len(runs) == 2
    maker.end()


def test_a_piece_is_made_one_time(tmp_path, monkeypatch):
    """The process: the pieces that the page wants, the first one first, and none that is there already."""
    import contextlib

    from songtomidi import separate, state

    monkeypatch.setattr(M, "WAIT", 0.01)                                  # it ends when nobody wants a piece
    looks = []

    @contextlib.contextmanager
    def loaded(_model, out, *_, **__):
        def split(path):
            x, rate = sf.read(path)
            looks.append(round(len(x) / rate, 2))
            for name in ("vocals", "bass"):                    # half of the sound is the voice
                sf.write(tmp_path / f"{name}.wav", x / 2, rate)
            return {name: str(tmp_path / f"{name}.wav") for name in ("vocals", "bass")}
        yield split

    monkeypatch.setattr(separate, "loaded", loaded)
    sf.write(tmp_path / "song.wav", two(0.4 * np.sin(2 * np.pi * 220 * T)), M.RATE)
    M.file_of(tmp_path, 0).write_bytes(b"x")
    job = M.Job("", str(tmp_path), [2, 0, 1], "cpu")
    with sf.SoundFile(tmp_path / "song.wav") as song:
        M._work(state.RunState("x"), job, song, tmp_path, "", lambda *_: None, "cpu")
    assert looks == [pytest.approx(23.18)] * 2 and all(M.file_of(tmp_path, i).exists() for i in (1, 2))
    x, _ = M.joined(tmp_path, 15.0, 30.0)
    assert np.abs(x).max() == pytest.approx(0.2, abs=0.01)
