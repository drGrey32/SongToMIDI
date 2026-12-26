"""The original song without the voice (remix.py): a mix of the separated instruments."""
import numpy as np
import pytest

from songtomidi import remix as M

RATE = 44100
T = np.arange(8 * RATE) / RATE


def two(x):
    return np.stack([x, x], 1)


def reader(sounds):
    def read(stem, a, b):
        i, j = int(round(a * RATE)), int(round(b * RATE))
        x = sounds[stem][max(i, 0): j]
        return np.pad(x, ((max(0, -i), 0), (0, 0))), RATE
    return read


def track(stem, *notes, drums=False):
    return {"stem": stem, "drums": drums, "notes": [[a, b, 60, 90] for a, b in notes]}


def level(x, a, b):
    return 10 * np.log10(np.mean(x[int(a * RATE): int(b * RATE)] ** 2) + 1e-12)


def test_the_voice_is_not_in_the_mix_and_a_pause_is_silent():
    bass, rest = 0.2 * np.sin(2 * np.pi * 100 * T) * (T < 4), 0.02 * np.sin(2 * np.pi * 700 * T)       # rest: a soft rest of the voice in the bass track
    sounds = {"bass": two(bass + rest), "vocals": two(0.5 * np.sin(2 * np.pi * 700 * T))}
    x, rate = M.mix(reader(sounds), list(sounds), [track("bass", (0, 4)), track("vocals", (0, 8))], 1.0, 7.0)
    assert rate == RATE and x.shape == (6 * RATE, 2)
    assert level(x[:, 0], 0.5, 2.5) == pytest.approx(level(bass, 1.5, 3.5), abs=1)
    assert level(x[:, 0], 4.5, 5.5) < level(rest, 5, 6) - 15


def test_the_instruments_are_about_equally_loud():
    sounds = {"bass": two(0.2 * np.sin(2 * np.pi * 220 * T)), "guitar": two(0.08 * np.sin(2 * np.pi * 440 * T))}
    x, _ = M.mix(reader(sounds), list(sounds), [track("bass", (0, 8)), track("guitar", (0, 8))], 1.0, 5.0)
    f = np.abs(np.fft.rfft(x[:, 0]))
    assert abs(20 * np.log10(f[880] / f[1760])) < 3                                       # 8 dB in the recording


def test_the_echo_of_the_drums_gets_softer():
    rng = np.random.default_rng(1)
    hit, echo = (0.3 * rng.normal(size=len(T)) * np.exp(-(T % 2) * k) * (T % 2 > d) for k, d in ((40, 0), (3.5, 0.02)))
    x = two(hit + 0.3 * echo)
    got = M.clean(x, RATE, "drums", [track("drums", (0, 0.1), (2, 2.1), (4, 4.1), (6, 6.1), drums=True)], 0.0)[:, 0]
    fall = lambda y: level(y, 4.3, 4.5) - level(y, 4.0, 4.05)
    assert fall(got) < fall(x[:, 0]) - 6


def test_an_instrument_that_does_not_play_there():
    sounds = {"bass": two(0.2 * np.sin(2 * np.pi * 220 * T)), "other": two(0.01 * np.sin(2 * np.pi * 440 * T))}
    x, _ = M.mix(reader(sounds), list(sounds), [track("bass", (0, 8)), track("other", (0, 0.1))], 4.0, 6.0)
    f = np.abs(np.fft.rfft(x[:, 0]))
    assert f[880] < 1e-3 * f[440]
