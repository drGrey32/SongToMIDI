"""Privacy and trust: the log has no user name and no private parts of links, the libraries send no usage data, and
every model file that SongToMIDI downloads has a SHA-256 that it checks."""
import json
import logging
import os
from importlib import resources

import pytest

from songtomidi import notes, separate, system


def test_the_log_has_no_user_name_and_no_private_link_parts(tmp_path):
    home = os.path.expanduser("~")
    line = system.private(f"work folder {home}/x, {home}2/y, https://music.youtube.com/watch?v=abc&si=SECRET "
                          "https://rr1.googlevideo.com/videoplayback?ip=203.0.113.9&expire=1 "
                          "https://user:pw@host.example:8080/a?b=1")
    assert "~/x" in line and f"{home}2/y" in line               # only the home folder itself, not a longer name
    assert "watch?v=abc" in line and "SECRET" not in line
    assert "203.0.113.9" not in line and "user:pw" not in line
    path = system.setup_logging(tmp_path / "songtomidi.log")
    logging.getLogger("songtomidi").info("song %s from %s", f"{home}/Music/a.mp3", "https://spotify.link/x?si=me")
    for h in logging.getLogger().handlers:
        h.flush()
    text = open(path, encoding="utf-8").read()
    assert "~/Music/a.mp3" in text and "si=me" not in text and (home not in text or len(home) <= 3)


def test_the_libraries_send_no_usage_data(monkeypatch):
    from songtomidi.cli import _quiet_libraries

    for name in ("HF_HUB_DISABLE_TELEMETRY", "DO_NOT_TRACK", "HF_HUB_DISABLE_IMPLICIT_TOKEN"):
        monkeypatch.setenv(name, "0")
    _quiet_libraries()
    assert all(os.environ[n] == "1" for n in ("HF_HUB_DISABLE_TELEMETRY", "DO_NOT_TRACK",
                                              "HF_HUB_DISABLE_IMPLICIT_TOKEN"))


def test_every_separation_model_file_has_a_published_checksum():
    """audio-separator checks a file only when its checksum is listed: all files of our models must be in the list."""
    try:
        sums = json.loads(resources.files("audio_separator").joinpath("model-checksums.json").read_text())["sha256"]
    except (ModuleNotFoundError, FileNotFoundError):
        pytest.skip("audio-separator is not installed")
    need = {"BS-Roformer-SW.ckpt", "BS-Roformer-SW.yaml", "mel_band_roformer_karaoke_aufr33_viperx_sdr_10.1956.ckpt",
            "mel_band_roformer_karaoke_aufr33_viperx_sdr_10.1956_config.yaml", "htdemucs.yaml", "htdemucs_6s.yaml"}
    need |= {m.filename for m in separate.MODELS if m.filename} | {m.voices for m in separate.MODELS if m.voices}
    assert not need - set(sums)

    class Sep:
        def get_model_checksums(self):
            return {"known.ckpt": "x"}

    separate.require_checksum(Sep(), "known.ckpt")
    with pytest.raises(RuntimeError, match="no published SHA-256"):
        separate.require_checksum(Sep(), "other.ckpt")


def test_the_note_writer_uses_pinned_files_only(tmp_path, monkeypatch):
    assert set(notes._repos().values()) <= set(notes.PINS)
    assert all(len(rev) == 40 and len(h) == 2 for rev, h in notes.PINS.values())
    f = tmp_path / "config.json"
    f.write_bytes(b"{}")
    import hashlib

    assert notes.file_ok(str(f), hashlib.sha256(b"{}").hexdigest())
    g = tmp_path / "model.safetensors"
    g.write_bytes(b"changed")
    assert not notes.file_ok(str(g), hashlib.sha256(b"{}").hexdigest())
    try:
        import dettato.hub as hub
    except Exception:  # noqa: BLE001
        pytest.skip("dettato is not installed")
    original = hub.fetch
    monkeypatch.delenv("DETTATO_WEIGHTS", raising=False)
    try:
        notes._use_local({("transcriber", "config.json"): str(f)})
        assert hub.fetch("transcriber", "config.json") == str(f)
        with pytest.raises(notes.UnknownModel):                   # never a download of a file that is not pinned
            hub.fetch("grouper", "model.safetensors")
    finally:
        hub.fetch = original


def test_a_file_name_has_no_hidden_characters_and_no_reserved_windows_name():
    from songtomidi.audio import nice_name

    assert nice_name("abc\u202edim.exe") == "abcdim.exe"              # no right-to-left trick
    assert nice_name("COM\u00b9") == "Song COM\u00b9" and nice_name("CONOUT$") == "Song CONOUT$"
    assert nice_name("A\x7fB") == "A_B"
