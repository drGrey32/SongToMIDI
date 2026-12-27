"""Nothing is saved by itself: the conversion keeps its result (pipeline._keep), and the user chooses the files (saving.py, Backend.save)."""
import io
import os

import mido
import numpy as np
import pytest
import soundfile as sf
from test_history import finished, show, style_file
from test_yamaha import backend, grid_of, raw_of, save, song

from songtomidi import pipeline as P
from songtomidi import score as S
from songtomidi import stylefile
from songtomidi.gui.server import ApiError
from songtomidi.search import Song
from songtomidi.state import RunState, Stem

RATE = 44100


def click(path, at=1.0, level=0.9, seconds=3):
    x = np.zeros((RATE * seconds, 2), np.float32)
    x[int(at * RATE):int(at * RATE) + 50] = level
    sf.write(path, x, RATE, subtype="PCM_16")
    return str(path)


def first_sound(path):
    x, rate = sf.read(path, always_2d=True)
    return np.argmax(np.abs(x[:, 0]) > 0.3) / rate


@pytest.fixture(scope="module")
def raw():
    return raw_of()[0]


def with_sounds(state, opts, stems, wav, folder):
    """The part of the work of Combine that writes the sound of the instruments."""
    beside = P.Beside(state, opts, stems, wav, folder)
    beside.folder.mkdir()
    beside.sounds = beside.pool.submit(P._sounds, beside.folder, P._heard_files(state, stems, wav))
    return beside


@pytest.fixture()
def result(tmp_path, monkeypatch, raw):
    """The window shows the result of a conversion: (backend, the folder for the files, the state of the engine)."""
    import pretty_midi

    cache = tmp_path / "cache"
    cache.mkdir()
    monkeypatch.setattr(P, "cache_dir", lambda: cache)
    parts, _, _, heard, _ = song()
    state = RunState("Song")
    state.song_seconds = 3.0
    state.score = S.build(parts, "Song", "", grid_of(parts, heard))
    state.original = click(tmp_path / "download.wav")
    stems = {k: click(tmp_path / f"{k}.wav", level=0.0 if k == "piano" else 0.9) for k in ("vocals", "bass", "piano")}
    for k, p in stems.items():
        state.stems[k] = Stem(k, p, np.zeros(4), 0.5)
    state.stems["vocals"].subs = [("lead", click(tmp_path / "lead.wav")), ("backing", str(tmp_path / "gone.wav"))]
    pm = pretty_midi.PrettyMIDI(initial_tempo=120.0)
    pm.instruments.append(pretty_midi.Instrument(0, name="Bass"))
    pm.instruments[0].notes = [pretty_midi.Note(80, 40, 1.0, 1.5)]
    opts = P.Options(song=Song("Song", "Band", "Album", 3.0, "https://x"), quality="fast", out_dir=None, file_name="Song - Band.mid")
    with with_sounds(state, opts, stems, "", tmp_path) as beside:
        P._save(state, opts, pm, stems, beside)
    b = backend(tmp_path, monkeypatch, raw)
    b.save_prefs({"keyboard": "PSR-SX720"})
    run = finished(tmp_path, raw, score=state.score)
    run.data["kept"] = state.kept
    run.view["final"]["path"] = state.output_path
    show(b, run, opts.song)
    return b, tmp_path / "Music", state


def test_a_conversion_saves_nothing_by_itself(result):
    b, folder, state = result
    assert not folder.exists() and not os.path.exists(state.kept["folder"])             # the result moved into the history
    assert set(state.kept["files"]) == {"vocals", "bass"} and set(state.kept["parts"]) == {"Vocals - lead"}      # nobody plays the piano
    files = b.snapshot([])["final"]["files"]
    assert [f["kind"] for f in files] == ["midi", "style", "lyrics", "app", "score", "mp3", "tracks"]
    assert not any(f["name"] or f["folder"] or f.get("sent") for f in files)
    with pytest.raises(ApiError, match="Save it again"):
        b.open_folder({})


def test_each_kind_of_file(result, raw):
    b, folder, state = result
    got = save(b, folder, "midi", "style", "app", "score", "mp3", "tracks")
    assert not got.pop("lyrics")                                          # test_lyrics.py
    assert got == {"midi": "Song - Band.mid", "style": "Song - Band.sty", "app": "Song - Band (Yamaha).mid", "score": "Song - Band.musicxml",
                   "mp3": "Song - Band.mp3", "tracks": "Song - Band - instrument sounds"}
    assert sorted(p.name for p in folder.iterdir()) == sorted(got.values())
    note = next(m for m in mido.MidiFile(folder / got["midi"]).tracks[-1] if m.type == "note_on")
    assert note.note == 40 and (folder / got["style"]).read_bytes() == stylefile.style(raw, {"keyboard": "PSR-SX720"})
    assert (folder / got["score"]).read_text(encoding="utf-8").count("<part id=") == len(state.score["parts"])
    assert sorted(p.name for p in (folder / got["tracks"]).iterdir()) == ["Bass.wav", "Vocals - lead.wav", "Vocals.wav"]
    # the sounds move by the same time as the notes
    shift = state.audio_shift
    assert abs(shift) > 0.01
    for path in (folder / got["mp3"], *(folder / got["tracks"]).iterdir()):
        assert first_sound(path) == pytest.approx(1.0 + shift, abs=0.005), path


def test_a_file_is_saved_one_time_in_each_folder(result, tmp_path):
    b, folder, _ = result
    folder.mkdir()
    (folder / "Song - Band.mid").write_bytes(b"another file with this name")
    assert save(b, folder, "midi")["midi"] == "Song - Band (2).mid" == save(b, folder, "midi")["midi"]
    assert len(list(folder.iterdir())) == 2 and (folder / "Song - Band.mid").read_bytes() == b"another file with this name"
    (folder / "Song - Band (2).mid").unlink()                                           # the user deleted it: the row is free again
    assert {f["kind"]: f["name"] for f in b.snapshot([])["final"]["files"]}["midi"] == ""
    assert save(b, folder, "midi")["midi"] == "Song - Band (2).mid"
    assert save(b, tmp_path / "Other", "midi")["midi"] == "Song - Band.mid" and b.output_dir() == str(tmp_path / "Other")


def test_a_file_is_old_after_a_change(result):
    b, folder, _ = result
    b.save_prefs({"score": "on"})
    names = lambda: {f["kind"]: bool(f["name"]) for f in b.snapshot([])["final"]["files"] if f["kind"] in ("midi", "style", "app", "score")}
    everything = dict.fromkeys(("midi", "style", "app", "score"), True)
    save(b, folder, *everything)
    assert names() == everything
    b.save_prefs({"scoreHide": ["Bass"]})
    assert names() == {**everything, "score": False}
    b.save_prefs({"score": "off"})                                                      # no sheet on the screen: the file has all parts
    assert names() == everything
    b.yamaha_choice_keep({"shift": 3})
    assert names() == {**everything, "style": False, "app": False}
    b.yamaha_choice_keep({"shift": 0})
    assert names() == everything                                                       # the change is taken back
    b.save_prefs({"keyboard": "none"})
    assert set(names()) == {"midi", "score"}                                           # no Yamaha keyboard: no files for it
    b.save_prefs({"keyboard": "Genos2"})
    assert names()["style"] is False


def test_problems_with_a_file(result, monkeypatch):
    b, folder, _ = result
    from songtomidi import saving

    write = saving.write

    def full(kind, path, what):
        if kind == "score":
            raise OSError(28, "No space left on device")
        write(kind, path, what)
    monkeypatch.setattr(saving, "write", full)
    r = b.save({"kinds": ["midi", "score", "mp3"], "folder": str(folder)})
    assert r["problem"] == "SongToMIDI could not save “Song - Band.musicxml”. The disk is full. Make space on it, then save again."
    assert [f["kind"] for f in r["files"] if f["name"]] == ["midi"]                     # what was saved before it stays
    monkeypatch.setattr(saving, "write", write)
    monkeypatch.setattr("songtomidi.audio.to_mp3", lambda *a: (_ for _ in ()).throw(RuntimeError("ffmpeg")))
    assert b.save({"kinds": ["mp3"], "folder": str(folder)})["problem"].endswith("Try again.")
    monkeypatch.setattr(saving, "free_bytes", lambda _path: 1000)
    assert "The disk is full" in b.save({"kinds": ["mp3"], "folder": str(folder)})["problem"]
    monkeypatch.setattr(saving, "_to_wav", lambda *a: (_ for _ in ()).throw(RuntimeError("the sound file")))
    assert "The disk is full" in b.save({"kinds": ["tracks"], "folder": str(folder)})["problem"]
    (b.history.sound(b.entry) / "song.wav").unlink()                                    # the recording is gone: no MP3 file
    assert "mp3" not in {f["kind"] for f in b.snapshot([])["final"]["files"]}
    for bad in ("relative", str(folder / "Song - Band.mid")):
        with pytest.raises(ApiError):
            b.save({"kinds": ["midi"], "folder": bad})
    assert not [p for p in folder.rglob("*") if p.suffix in (".part", ".tmp")]


def test_a_song_without_lyrics_has_no_lyrics_to_save(result, monkeypatch):
    """The other files are saved, and the row of the lyrics goes away: else "Save file" stays for ever. No internet is another thing."""
    from songtomidi import lyrics

    b, folder, _ = result
    kinds = lambda r: {f["kind"]: bool(f["name"]) for f in r["files"] if f["kind"] in ("midi", "lyrics")}
    for why, left in ((lyrics.NO_ANSWER, {"midi": True, "lyrics": False}), (lyrics.NONE, {"midi": True})):
        monkeypatch.setattr(lyrics, "find", lambda *a, why=why: (_ for _ in ()).throw(lyrics.LyricsError(why)))
        r = b.save({"kinds": ["midi", "lyrics"], "folder": str(folder)})
        assert r["problem"] == why and kinds(r) == left
    b.history_open(b.entry)                                                              # LRCLIB can have them later
    assert "lyrics" in {f["kind"] for f in b.snapshot([])["final"]["files"]}


def test_a_file_that_comes_from_the_keyboard_does_not_stop_a_save(result):
    b, folder, _ = result
    with b.keyboard_lock:
        assert b.writes and not b.save({"kinds": ["midi"], "folder": str(folder)})["problem"]
    assert not b.writes


def test_the_record_of_a_conversion_ends_with_it(tmp_path, monkeypatch, raw):
    """No page is open when the conversion is done: the next start must not say that SongToMIDI closed before it was finished."""
    b = backend(tmp_path, monkeypatch, raw)
    b.journal = tmp_path / "run.json"
    song = Song("Song", "Band", "", 3.0, "https://x")
    b._write_journal(song)
    b.run, b.song, b.job = finished(tmp_path, raw), song, {"quality": "fast"}
    b._remember()
    assert b.entry and not b.journal.exists()


def test_a_save_that_waits_belongs_to_its_own_song(result, raw, monkeypatch):
    """The user opens another song while files of the first one are still written: the style and the choices do not go to the other song."""
    import threading

    b, folder, _ = result
    first, other = b.entry, finished(folder.parent, raw, "Other")
    b.save_lock.acquire()
    waits = threading.Thread(target=lambda: answers.append(b.save({"kinds": ["style"], "folder": str(folder), "choice": {"shift": 4}})))
    answers = []
    waits.start()
    for _ in range(200):
        if b.style:
            break
        threading.Event().wait(0.01)
    show(b, other, Song("Other", "", "", 3.0, "https://y"))
    b.save_lock.release()
    waits.join(10)
    assert answers[0]["files"] == [] and [p.name for p in folder.iterdir()] == ["Song - Band.sty"]
    assert b.saved == {} and b.style is None and not b.history.info(b.entry)["saved"]
    b.history_open(first)
    assert b.yamaha()["choice"]["shift"] == 4 and style_file(b) == "Song - Band.sty"


def keep(state, opts, path, folder):
    """What the pipeline does at the end (_save): the result of a recording that was not separated."""
    import pretty_midi

    with with_sounds(state, opts, {}, path, folder) as beside:
        return P._keep(state, opts, pretty_midi.PrettyMIDI(), beside)


def test_a_dropped_file_is_kept_with_the_result(tmp_path, monkeypatch):
    """The copy of a file that the user dropped into the window is deleted after a day."""
    monkeypatch.setattr(P, "cache_dir", lambda: tmp_path / "cache")
    (tmp_path / "cache" / "dropped" / "ab").mkdir(parents=True)
    path = click(tmp_path / "cache" / "dropped" / "ab" / "mine.wav")
    state = RunState("Song")
    state.song_seconds, state.original = 3.0, path
    opts = P.Options(song=Song("mine", path=path), quality="none", out_dir=None, file_name="mine.mid")
    kept = keep(state, opts, path, tmp_path)
    assert kept["song"] == "song.wav" and os.path.exists(path) and os.path.isfile(os.path.join(kept["folder"], "song.wav"))


def test_a_dropped_file_can_be_converted_again_from_the_history(result, tmp_path, monkeypatch):
    """The dropped copy is deleted after a day. The history has the recording: a new conversion uses it, and keeps its own copy."""
    b, _, state = result
    kept = b._result().recording()
    b.history.update(b.entry, song={"title": "Song", "artist": "Band", "album": "", "seconds": 3.0, "url": "", "path": str(tmp_path / "gone.mp3")})
    b.history_open(b.entry)
    assert kept and b.song.path == kept
    cache = tmp_path / "cache"
    inside = cache / "history" / "1"
    inside.mkdir(parents=True, exist_ok=True)
    again = click(inside / "song.wav")
    opts = P.Options(song=Song("Song", "", path=again, seconds=3.0), quality="fast", out_dir=None, file_name="Song.mid")
    monkeypatch.setattr(P, "cache_dir", lambda: cache)
    work = tmp_path / "work"
    work.mkdir()
    assert keep(RunState("Song"), opts, again, work)["song"] == "song.wav" and os.path.isfile(again)
    b.history.sound(b.entry).joinpath(os.path.basename(kept)).unlink()                  # nothing is left: the words say what to do
    b.history_open(b.entry)
    with pytest.raises(ApiError) as e:
        b.start({"song": b.sid, "quality": "fast"})
    assert str(e.value) == "The audio file is not in its folder any more."


def test_a_file_of_the_user_is_not_moved(tmp_path, monkeypatch):
    """The user opened an audio file: it stays where it is, and SongToMIDI only remembers its place."""
    monkeypatch.setattr(P, "cache_dir", lambda: tmp_path / "cache")
    path = click(tmp_path / "mine.wav")
    state = RunState("Song")
    state.song_seconds, state.original = 3.0, path
    opts = P.Options(song=Song("mine", path=path), quality="none", out_dir=None, file_name="mine.mid")
    kept = keep(state, opts, path, tmp_path)
    assert os.path.exists(path) and kept["song"] == path and set(kept["files"]) == {"song"} and kept["parts"] == {}


def test_the_sound_of_each_instrument(tmp_path):
    rng, use = np.random.default_rng(0), {}
    for k, level in (("drums", 0.3), ("bass", 0.2), ("piano", 0.0)):
        x = level * np.sin(np.arange(RATE * 3) / 20)[:, None].repeat(2, 1) + level * rng.normal(0, 0.05, (RATE * 3, 2))
        sf.write(tmp_path / f"{k}.wav", x, RATE)
        use[k, ""] = str(tmp_path / f"{k}.wav")
    assert P._sounds(tmp_path, use) == {("drums", ""): "drums.ogg", ("bass", ""): "bass.ogg"} and not (tmp_path / "piano.ogg").exists()
    x, rate = sf.read(io.BytesIO((tmp_path / "bass.ogg").read_bytes()), always_2d=True)
    y, _ = sf.read(use["bass", ""], always_2d=True)
    assert rate == RATE and x.shape == y.shape and np.corrcoef(x[:, 0], y[:, 0])[0, 1] > 0.99       # exact in time
    assert P._sounds(tmp_path, {("drums", ""): str(tmp_path / "gone.wav")}) == {}


def test_a_keyboard_that_is_not_in_the_list(tmp_path, monkeypatch, raw):
    b = backend(tmp_path, monkeypatch, raw)
    b.save_prefs({"keyboard": "other"})
    assert b.prefs()["keyboard"] == "other" and b.prefs()["save"] == ["midi", "style"]             # the user chose it: SongToMIDI does not ask again
    assert b.yamaha()["keyboard"] == "" and b.yamaha_sounds()["notes"]                             # the sounds that all models have


def test_the_choice_of_the_files_stays(tmp_path, monkeypatch, raw):
    b = backend(tmp_path, monkeypatch, raw)
    assert b.prefs()["save"] == ["midi"]
    b.save_prefs({"keyboard": "PSR-SX720"})
    assert b.prefs()["save"] == ["midi", "style"]                                       # the first time, for the owner of a keyboard
    b.save_prefs({"save": ["mp3", "style", "nonsense", 3]})
    again = backend(tmp_path, monkeypatch, raw)
    assert again.prefs()["save"] == ["style", "mp3"]
    again.save_prefs({"save": []})
    assert again.prefs()["save"] == []
