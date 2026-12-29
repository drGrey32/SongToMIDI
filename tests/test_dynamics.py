from itertools import pairwise

import numpy as np
import pytest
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


def test_a_guitar_is_not_cut_off_before_a_rest():
    """Owner, 2026-12-28: "why do guitars cut off randomly". The strings go on while the recording holds them, and stop where the
    player damps them."""
    notes = np.array([[0, 0.5, 60, 90], [0, 0.5, 64, 90], [2.0, 2.5, 60, 90], [4.0, 4.5, 62, 90], [4.55, 5.0, 64, 90], [6.0, 6.5, 60, 90]], float)
    rings = lambda t, p: 1.0 if t < 1.35 and p == 60 else 0.6 if t < 0.95 else 1.0 if 2.0 <= t < 2.45 or 4.0 <= t < 5.0 or t >= 6.0 else 0.01
    out, n = D.strings_ring(notes, rings)
    assert out[0, 1] == pytest.approx(1.4, abs=0.11) and out[1, 1] == pytest.approx(1.0, abs=0.11) and n == 2
    assert np.array_equal(out[2:], notes[2:])                    # damped, or the next note comes at once, or the end of the part


def test_the_guitars_of_an_older_song_ring_without_a_new_conversion(tmp_path):
    """Owner, 2026-12-29: "why do you keep leaving unresolved problems". The history keeps the sound of the guitar, so its notes can be corrected."""
    import pretty_midi
    import soundfile as sf

    t = np.arange(44100 * 4) / 44100
    tone = 0.4 * np.sin(2 * np.pi * 440.0 * 2 ** (-9 / 12) * t) * (t < 1.6)          # C4 sounds for 1.6 s, and the written note ends at 0.5 s
    sf.write(tmp_path / "guitar.ogg", tone[:, None], 44100, format="OGG", subtype="VORBIS")
    row = {"name": "Guitar", "stem": "guitar", "program": 25, "pan": 64, "notes": [[0.0, 0.5, 60, 90], [3.0, 3.5, 60, 90]]}
    piano = {**row, "name": "Piano", "stem": "piano", "program": 0}
    pm = pretty_midi.PrettyMIDI()
    for name in ("Guitar", "Piano"):
        ins = pretty_midi.Instrument(25, name=name)
        ins.notes = [pretty_midi.Note(90, 60, 1.0, 1.5), pretty_midi.Note(90, 60, 4.0, 4.5)]          # the MIDI file starts 1 s later
        pm.instruments.append(ins)
    out = D.ring_again({"tracks": [row, piano]}, {"": str(tmp_path / "guitar.ogg")}, pm, 1.0)
    assert out["tracks"][0]["notes"][0][1] == pytest.approx(1.6, abs=0.15) and out["tracks"][1] == piano
    assert pm.instruments[0].notes[0].end == pytest.approx(2.6, abs=0.15) and pm.instruments[1].notes[0].end == 1.5
