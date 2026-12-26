from itertools import pairwise

import numpy as np
import soundfile as sf

from songtomidi import dynamics as D

RATE = 8000


def _pieces(seconds_and_levels):
    """Piece levels (one per 50 ms) from [(seconds, level), ...]."""
    return np.concatenate([np.full(int(round(s / D.PIECE_S)), lv, np.float64) for s, lv in seconds_and_levels])


def test_a_fade_out_is_found_and_a_quiet_ending_is_not():
    fade = D.find_fade(np.concatenate([_pieces([(60, 0.3)]), 0.3 * np.linspace(1, 0.001, 200), np.zeros(40)]))
    assert fade is not None and 60 <= fade.start <= 63.5 and 69 <= fade.end <= 70.1   # it starts 3 dB down
    assert fade.gain_at(np.array([30.0, fade.start - 1]))[0] == 0 and fade.lift_db.max() == D.FADE_MAX_LIFT_DB
    lift = fade.gain_at(np.array([fade.start + 1, fade.start + 3, fade.start + 6]))
    assert 0 < lift[0] < lift[1] < lift[2]                       # the further into the fade, the more it is turned up
    assert D.find_fade(_pieces([(60, 0.3), (30, 0.02), (2, 0)])) is None     # a quiet last part: not a fade
    assert D.find_fade(_pieces([(60, 0.3), (5, 0.1), (5, 0.03), (2, 0)])) is None    # instruments stop in steps
    assert D.find_fade(_pieces([(60, 0.3), (2, 0)])) is None                 # a hard stop
    assert D.find_fade(_pieces([(5, 0.3)])) is None                          # too short to tell


def _song_with_fade(tmp_path):
    t = np.arange(int(70 * RATE)) / RATE
    gain = np.clip((70 - t) / 10, 0, 1) ** 2                   # the last 10 s fade out
    music = 0.3 * np.sin(2 * np.pi * 220 * t) * gain
    sf.write(tmp_path / "song.wav", music, RATE)
    stopped = 0.3 * np.sin(2 * np.pi * 330 * t) * np.where(t < 58, 1.0, 0.001)   # an instrument that stopped at 58 s
    return music.astype(np.float32), stopped.astype(np.float32), D.find_fade(D.piece_levels(str(tmp_path / "song.wav")))


def test_the_fade_is_turned_up_only_in_tracks_that_play_on(tmp_path):
    music, stopped, fade = _song_with_fade(tmp_path)
    assert fade is not None
    lifted = fade.lift(music, RATE)
    near_end = slice(int(66 * RATE), int(67 * RATE))
    loud = np.sqrt(np.mean(music[: int(50 * RATE)] ** 2))
    assert abs(np.sqrt(np.mean(lifted[near_end] ** 2)) - loud) < 0.1 * loud     # as loud as before the fade again
    assert np.array_equal(lifted[: int(55 * RATE)], music[: int(55 * RATE)])     # nothing changes before the fade
    assert fade.lift(stopped, RATE) is stopped                 # its leak in the fade is not turned up


def test_velocities_follow_the_level_of_the_track(tmp_path):
    music, _stopped, fade = _song_with_fade(tmp_path)
    levels = D.piece_levels(str(tmp_path / "song.wav"))
    notes = np.array([[t, t + 0.4, 57, 120] for t in (10.0, 30.0, 62.0, 66.0, 68.0)], np.float64)
    vel = D.velocities(notes, levels)
    assert vel[0] == vel[1] and 95 <= vel[0] <= 105            # the loud part of the track: about 100
    assert vel[1] > vel[2] > vel[3] > vel[4] >= 1              # the fade-out gets quieter
    drums = np.array([[30.0, 30.1, 36, 100], [68.0, 68.1, 36, 100]], np.float64)
    assert D.drum_velocities(drums, fade)[0] == 100 and D.drum_velocities(drums, fade)[1] < 40
    in_fade = D.velocities(notes, levels, fade)                 # the expression curve makes the fade, not the velocity
    assert in_fade[2] >= 90 and in_fade[3] >= 85 and abs(int(in_fade[1]) - int(vel[1])) <= 1
    curve = D.expression(fade)
    assert curve[0] == (0.0, 127) and all(a[1] > b[1] for a, b in pairwise(curve)) and curve[-1][1] <= 15
    assert list(D.drum_velocities(drums, None)) == [100, 100]


def test_the_last_notes_ring_on_while_the_track_holds_their_pitch():
    notes = np.array([[0.0, 0.5, 60, 80], [4.0, 4.5, 64, 80], [9.0, 9.4, 48, 80], [9.0, 9.5, 55, 80]], np.float64)

    def level(t, pitch):                                        # the last chord dies away 3 dB per 0.1 s after 9 s
        return 1.0 * 10 ** (-max(0.0, t - 9.0) * 30 / 20) if t >= 9.0 else 1.0

    rung, n = D.ring_out(notes, level, until=20.0)
    assert n == 2 and list(rung[:2, 1]) == [0.5, 4.5]           # only the last notes change
    assert 9.9 <= rung[2, 1] <= 10.1 and 9.9 <= rung[3, 1] <= 10.1    # until 30 dB under their start
    short, _ = D.ring_out(notes, level, until=9.7)
    assert short[2, 1] <= 9.7 and short[3, 1] <= 9.7           # never past the end of the song
    same, n = D.ring_out(notes, lambda t, p: None, until=20.0)
    assert n == 0 and np.array_equal(same, notes)


def test_the_fade_is_found_in_the_instruments_when_the_singer_stops_first(tmp_path):
    t = np.arange(int(70 * RATE)) / RATE
    band = 0.2 * np.sin(2 * np.pi * 110 * t) * np.clip((70 - t) / 6, 0, 1) ** 2         # the last 6 s fade out
    voice = 0.4 * np.sin(2 * np.pi * 440 * t) * (t < 55)                                 # the singer stops at 55 s
    sf.write(tmp_path / "band.wav", band, RATE)
    sf.write(tmp_path / "voice.wav", voice, RATE)
    sf.write(tmp_path / "song.wav", band + voice, RATE)
    from_band = D.find_fade(D.mix_levels([str(tmp_path / "band.wav")]))
    assert from_band is not None and 64 <= from_band.start <= 66.5
    from_song = D.find_fade(D.piece_levels(str(tmp_path / "song.wav")))
    assert from_song is None or from_song.start < 60                 # the song alone takes the singer's stop as a fade
    held = (0.2 * np.sin(2 * np.pi * 220 * t) * (t > 50)).astype(np.float32)   # a track that does not fade at all
    lifted = from_band.lift(held, RATE)
    assert np.max(np.abs(lifted)) <= 0.2 * 1.01                     # never louder than its own loud parts


# ---- strikes that are not in the recording -----------------------------------------------------------------------------------

def _ringing(tmp_path, strikes, pitch=60, other=()):
    """A decaying tone with 6 harmonics for each (time, level), and other notes at (time, pitch) in the same track."""
    import soundfile as sf

    rate, t = 44100, np.arange(44100 * 4) / 44100
    x = np.zeros(len(t))
    for at, key, level in [(a, pitch, v) for a, v in strikes] + [(a, k, 0.3) for a, k in other]:
        f0 = 440 * 2 ** ((key - 69) / 12)
        on = t >= at
        x += on * level * np.exp(-1.5 * np.maximum(t - at, 0)) * sum(np.sin(2 * np.pi * h * f0 * (t - at)) / h for h in range(1, 7))
    sf.write(tmp_path / "Guitar.wav", (0.3 * x).astype(np.float32), rate)
    return str(tmp_path / "Guitar.wav")


def test_a_pitch_gets_louder_only_where_it_is_played(tmp_path):
    from songtomidi.audio import PitchLevels

    levels = PitchLevels({("guitar", ""): _ringing(tmp_path, [(1.0, 0.5), (3.0, 0.5)], other=[(2.0, 72)])})
    assert levels.rise("guitar", "", 1.0, 60) > 20                                 # from silence
    assert levels.rise("guitar", "", 1.02, 60) > 6 and levels.rise("guitar", "", 0.985, 60) > 6      # the start is not exact
    assert levels.rise("guitar", "", 3.0, 60) > 3                                  # played again while it sounds
    assert levels.rise("guitar", "", 2.0, 60) < 0                                  # only the note one octave higher starts here
    assert levels.rise("guitar", "", 2.0, 72) > 6
    assert levels.rise("piano", "", 2.0, 60) is None
    levels.close()


def test_a_second_strike_that_is_not_in_the_recording_goes_into_the_note_before_it():
    from songtomidi.merge import Part, plan

    real = [[k, k + 0.5, 60, 90] for k in range(10)]
    # the first one is false; no earlier note of the second one sounds; the writer was sure of the third one
    false = [[2.5, 2.9, 60, 50], [4.5, 5.0, 67, 50], [7.5, 7.9, 60, 85]]
    parts = {"guitar": [Part("acoustic guitar", 25, np.array(real + false, float))],
             "vocals": [Part("voice", 52, np.array(real + false, float))]}
    rise = lambda stem, group, on, pitch: -3.0 if on % 1 else 12.0
    rows = plan(parts, rise=rise)
    kept = {stem: p.notes for stem, p, line in rows if line.kept}
    assert len(kept["guitar"]) == 12 and len(kept["vocals"]) == 13                 # a singer has no strikes
    assert kept["guitar"][2].tolist() == [2, 2.9, 60, 90]                          # the note goes on
    out = [line for _, _, line in rows if not line.kept]
    assert len(out) == 1 and out[0].notes == 1 and "Second strikes" in out[0].reason
    assert len(plan(parts, clean_up=False, rise=rise)[0][1].notes) == 13
    assert len(plan(parts, rise=lambda *a: None)[0][1].notes) == 13                # not measured: nothing is removed


def test_a_guitar_that_leaked_into_the_bass_track_is_not_a_bass():
    from songtomidi.merge import Part, plan

    bass = np.array([[k, k + 0.9, 36 + k % 5, 110] for k in range(40) if not 20 <= k < 24], float)
    guitar = np.array([[k + d, k + d + 0.4, p, 70] for k in range(10) for d in (0, 0.5) for p in (60, 64, 67)], float)
    real = np.array([[k, k + 0.9, 38, 100] for k in range(20, 24)], float)                # the writer gave these another name
    high = np.array([[k + 0.1, k + 0.5, 64, 70] for k in range(20, 24)], float)
    parts = {"bass": [Part("electric bass", 33, bass), Part("electric guitar", 27, np.concatenate([guitar, real, high]))]}
    rows = plan(parts)
    kept = [p.notes for _, p, line in rows if line.kept]
    assert len(kept) == 1 and len(kept[0]) == 40 and kept[0][:, 2].max() <= 40
    assert "4 notes added" in rows[1][2].reason and "64 left out" in rows[1][2].reason


def test_a_fade_never_gets_louder_again():
    """The expression curve goes down to the end of the song, for a fade of each length and place."""
    rng = np.random.default_rng(5)
    for _ in range(60):
        n = int(rng.integers(90, 400))
        levels = np.concatenate([_pieces([(50 + rng.random() * 20, 0.3)]), 0.3 * np.linspace(1, 0.001, n), np.zeros(int(rng.integers(0, 60)))])
        fade = D.find_fade(levels)
        assert fade is not None
        values = [v for _, v in D.expression(fade)]
        assert values == sorted(values, reverse=True) and values[-1] < 40


def test_a_last_chord_that_rings_out_is_no_fade_out():
    """The Boxer: the MIDI file got quiet under the last chord."""
    none = np.zeros(4)
    fade = D.Fade(300.0, 308.0, none, none, none, (280.0, 300.0), none)
    band = np.array([[298.0, 308.0, 60, 80], [299.9, 308.0, 64, 80]])
    assert D.played(fade, [band, np.zeros((0, 4))]) is None and D.played(None, [band]) is None
    assert D.played(fade, [np.concatenate([band, [[304.0, 305.0, 62, 80]]])]) is fade
