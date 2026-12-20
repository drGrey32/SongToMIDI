"""installer.py: where it installs, what an update changes, an older installation that is moved, and what happens when
a step fails. The PyTorch and pip steps are replaced here (they download gigabytes); the rest runs for real."""
import json
import os
import shutil
import subprocess
import sys
import venv
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import installer  # noqa: E402


@pytest.fixture()
def env(tmp_path, monkeypatch):
    home = tmp_path / "Programs" / "SongToMIDI"
    monkeypatch.setenv("SONGTOMIDI_HOME", str(home))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("HOME", str(tmp_path / "user"))
    calls = {"parts": 0, "launch": 0}

    def fake_parts(h, source, repair):
        calls["parts"] += 1
        (h / ".venv" / "bin").mkdir(parents=True, exist_ok=True)
        py = installer.venv_python(h)
        if not py.exists():
            py.symlink_to(sys.executable)
        return {"deps": "stamp", "python": "3.12", "gpu": "none"}

    monkeypatch.setattr(installer, "install_parts", fake_parts)
    monkeypatch.setattr(installer, "launch", lambda h: calls.__setitem__("launch", calls["launch"] + 1))
    monkeypatch.setattr(installer, "legacy_folders", lambda source: [])
    return home, calls, tmp_path


def download(tmp_path: Path, version: str, name: str = "download") -> Path:
    """A downloaded and extracted SongToMIDI of this version."""
    src = tmp_path / name / "SongToMIDI-main"
    for item in ("src", "start.pyw", "pyproject.toml", "README.md", "install.sh", "install.ps1", "SongToMIDI.bat",
                 "SongToMIDI.command", "uninstall.ps1", "uninstall.sh"):
        p = ROOT / item
        (shutil.copytree if p.is_dir() else shutil.copy2)(p, src / item)
    shutil.copy2(ROOT / "installer.py", src / "installer.py")
    init = src / "src" / "songtomidi" / "__init__.py"
    init.write_text(f'__version__ = "{version}"\n', encoding="utf-8")
    return src


def run_install(monkeypatch, src: Path, *args) -> int:
    monkeypatch.setattr(installer, "SOURCE", src.resolve())
    return installer.main(["install", *args])


def test_where_everything_goes(env):
    home, _, tmp = env
    assert installer.app_home() == home
    from songtomidi.settings import cache_dir

    assert installer.cache_home() == Path(os.path.realpath(cache_dir()))       # the program and the installer agree


def test_a_first_install(env, monkeypatch):
    home, calls, tmp = env
    src = download(tmp, "0.2.0")
    assert run_install(monkeypatch, src) == 0
    assert installer.read_json(home / "install.json")["version"] == "0.2.0"
    assert (home / "start.pyw").is_file() and (home / "src" / "songtomidi" / "gui" / "static" / "app.js").is_file()
    assert not list(home.glob(".new-*")) and not list(home.glob(".old-*"))
    assert not list((home / "src").rglob("__pycache__"))
    assert calls == {"parts": 1, "launch": 1}
    desktop = (tmp / "data" / "applications" / "songtomidi.desktop").read_text()
    assert str(home / "start.pyw") in desktop


def test_an_update_replaces_the_program_files_only(env, monkeypatch):
    home, calls, tmp = env
    run_install(monkeypatch, download(tmp, "0.2.0", "a"))
    (home / ".venv" / "keep.txt").write_text("PyTorch and the other parts")
    (home / "src" / "songtomidi" / "removed_in_0_3.py").write_text("old")
    assert run_install(monkeypatch, download(tmp, "0.3.0", "b")) == 0
    assert installer.read_json(home / "install.json")["version"] == "0.3.0"
    assert (home / ".venv" / "keep.txt").read_text() == "PyTorch and the other parts"
    assert not (home / "src" / "songtomidi" / "removed_in_0_3.py").exists()       # src is replaced as a whole
    assert installer.version_of(home) == "0.3.0"


def test_an_older_download_does_not_replace_a_newer_installation(env, monkeypatch):
    home, calls, tmp = env
    run_install(monkeypatch, download(tmp, "0.5.0", "new"))
    assert run_install(monkeypatch, download(tmp, "0.4.0", "old")) == 0
    assert installer.version_of(home) == "0.5.0"
    assert calls["parts"] == 1 and calls["launch"] == 2


def test_a_failed_copy_leaves_the_old_program(env, monkeypatch):
    home, calls, tmp = env
    run_install(monkeypatch, download(tmp, "0.2.0", "a"))
    real = os.replace

    def broken(a, b):
        if str(b).endswith("start.pyw") and ".new-" in str(a):
            raise PermissionError(13, "in use")
        return real(a, b)

    monkeypatch.setattr(installer.os, "replace", broken)
    monkeypatch.setattr(installer.time, "sleep", lambda s: None)
    src = download(tmp, "0.3.0", "b")
    with pytest.raises(PermissionError):
        monkeypatch.setattr(installer, "SOURCE", src.resolve())
        installer.copy_code(src, home)
    monkeypatch.setattr(installer.os, "replace", real)
    assert installer.version_of(home) == "0.2.0" and (home / "start.pyw").is_file()
    assert not list(home.glob(".new-*")) and not list(home.glob(".old-*"))


def test_the_installer_waits_for_another_installer(env, monkeypatch):
    home, calls, tmp = env
    lock = installer.FileLock(installer.cache_home() / "install.lock")
    code = (f"import sys; sys.path.insert(0, {str(ROOT)!r}); import installer, time\n"
            f"l = installer.FileLock(installer.Path({str(installer.cache_home() / 'install.lock')!r}))\n"
            "assert l.acquire(); print('held', flush=True); time.sleep(30)\n")
    p = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True, env=os.environ)
    try:
        assert p.stdout.readline().strip() == "held"
        assert run_install(monkeypatch, download(tmp, "0.2.0")) == 1
        assert not (home / "install.json").exists()
    finally:
        p.kill()
        p.wait()
    assert lock.acquire()
    lock.release()


def test_a_failed_update_is_reported_to_the_app(env, monkeypatch):
    home, calls, tmp = env
    run_install(monkeypatch, download(tmp, "0.2.0", "a"))

    def no_network(h, source, repair):
        raise installer.Failed("PyTorch could not be installed.", "Check the internet connection.")

    monkeypatch.setattr(installer, "install_parts", no_network)
    assert run_install(monkeypatch, download(tmp, "0.3.0", "b"), "--update") == 1
    result = installer.read_json(installer.cache_home() / "update-result.json")
    assert result == {"ok": False, "message": "PyTorch could not be installed."}
    assert installer.version_of(home) == "0.2.0"          # the program files did not change
    assert calls["launch"] == 2                             # the old version started again


def test_the_app_waits_while_it_is_open(env, monkeypatch):
    lock = installer.FileLock(installer.cache_home() / "instance.lock")
    assert lock.acquire()
    assert installer.app_is_open()
    lock.release()
    assert not installer.app_is_open()


def test_an_older_installation_is_moved_not_downloaded_again(env, monkeypatch, tmp_path):
    home, calls, tmp = env
    old = tmp_path / "Downloads" / "SongToMIDI-main"
    old.mkdir(parents=True)
    venv.create(old / ".venv", with_pip=False, symlinks=True)
    (old / ".venv" / "installed.ok").write_text("")
    (old / ".venv" / "torch-was-here").write_text("3 GB")
    assert installer.migrate(old, home)
    assert (home / ".venv" / "torch-was-here").exists() and not (old / ".venv").exists()
    assert not (home / ".venv" / "installed.ok").exists()
    out = subprocess.run([str(installer.venv_python(home)), "-c", "import sys; print(sys.prefix)"],
                         capture_output=True, text=True)
    assert Path(out.stdout.strip()).resolve() == (home / ".venv").resolve()


def test_a_private_python_moves_with_the_old_installation(env, monkeypatch, tmp_path):
    home, calls, tmp = env
    old = tmp_path / "Downloads" / "SongToMIDI-main"
    base = Path(sys.base_prefix)
    tools_python = old / ".tools" / "python" / "cpython"
    shutil.copytree(base, tools_python, symlinks=True,
                    ignore=shutil.ignore_patterns("site-packages", "__pycache__", "test", "tests", "idlelib", "tkinter",
                                                  "ensurepip", "turtledemo", "include", "share"))
    exe = tools_python / "bin" / Path(sys.executable).name
    if not exe.exists():
        pytest.skip("this Python cannot be copied")
    r = subprocess.run([str(exe), "-m", "venv", "--without-pip", str(old / ".venv")], capture_output=True, text=True)
    if r.returncode:
        pytest.skip("this Python cannot make a .venv from a copy: " + r.stderr[-200:])
    (old / ".venv" / "installed.ok").write_text("")
    assert installer.migrate(old, home)
    homeline = next(ln for ln in (home / ".venv" / "pyvenv.cfg").read_text().splitlines() if ln.startswith("home"))
    assert str((home / ".tools").resolve()) in homeline and str(old) not in homeline
    assert installer._venv_works(home) or sys.version_info[:2] > (3, 13)
    assert not old.joinpath(".tools").exists()


def test_old_icons_lead_to_the_old_installation(env, monkeypatch, tmp_path):
    home, calls, tmp = env
    monkeypatch.undo()
    monkeypatch.setenv("HOME", str(tmp_path / "user"))
    monkeypatch.setattr(installer, "WIN", False)
    monkeypatch.setattr(installer, "MAC", False)
    old = tmp_path / "Old Folder" / "SongToMIDI-main"
    (old / ".venv").mkdir(parents=True)
    (old / ".venv" / "installed.ok").write_text("")
    apps = Path(os.environ["HOME"]) / ".local" / "share" / "applications"
    apps.mkdir(parents=True)
    (apps / "songtomidi.desktop").write_text(
        f'[Desktop Entry]\nExec="{old}/.venv/bin/python" "{old}/start.pyw"\n')
    assert installer.legacy_folders(tmp_path / "elsewhere") == [old.resolve()]


def test_the_parts_fingerprint():
    a = installer.deps_stamp(ROOT, "3.12")
    assert a == installer.deps_stamp(ROOT, "3.12") and a != installer.deps_stamp(ROOT, "3.13")
    assert "torch" not in " ".join(installer.dependencies(ROOT)).split("[")[0]


def test_torch_choices_for_each_card(monkeypatch):
    def smi(head, cap):
        def fake_run(cmd, quiet=False, **kw):
            text = cap if "--query-gpu=compute_cap" in cmd else "GeForce" if "--query-gpu=name" in cmd else head
            return subprocess.CompletedProcess(cmd, 0, text, "")
        monkeypatch.setattr(installer, "run", fake_run)
        monkeypatch.setattr(installer.shutil, "which", lambda n: "/usr/bin/nvidia-smi" if n == "nvidia-smi" else None)
        monkeypatch.setattr(installer, "MAC", False)
        return [name for name, _ in installer.torch_choices()]

    assert smi("CUDA Version: 13.0", "8.6") == ["cu130", "cu128", "cu126", "cpu"]
    assert smi("CUDA Version: 12.4", "8.6") == ["cpu"]                 # driver too old
    assert smi("CUDA Version: 12.8", "6.1") == ["cu126", "cpu"]        # GTX 1060
    monkeypatch.setattr(installer.shutil, "which", lambda n: None)
    assert [n for n, _ in installer.torch_choices()] == ["cpu"]


def test_the_scripts_are_valid():
    assert subprocess.run(["bash", "-n", str(ROOT / "install.sh")]).returncode == 0
    assert subprocess.run(["bash", "-n", str(ROOT / "uninstall.sh")]).returncode == 0
    assert subprocess.run(["bash", "-n", str(ROOT / "SongToMIDI.command")]).returncode == 0
    for name in ("installer.py", "uninstall.ps1", "SongToMIDI.bat"):
        assert name in json.dumps(installer.CODE_ITEMS)


def test_parts_are_installed_only_when_the_new_version_needs_them(env, monkeypatch):
    home, calls, tmp = env
    monkeypatch.undo()
    monkeypatch.setenv("SONGTOMIDI_HOME", str(home))
    venv.create(home / ".venv", with_pip=False, symlinks=True)
    pips = []
    monkeypatch.setattr(installer, "pip", lambda py, *a, quiet=False: pips.append(a) or 0)
    monkeypatch.setattr(installer, "self_test", lambda py, src: {"ok": True, "gpu": "none"})
    monkeypatch.setattr(installer, "torch_state", lambda py: (True, ""))
    monkeypatch.setattr(installer, "torch_choices", lambda: [("cpu", "x")])
    monkeypatch.setattr(installer, "ensure_compiler", lambda py: None)
    tag = installer.run([installer.venv_python(home), "-c", "import sys; print('%d.%d' % sys.version_info[:2])"],
                        quiet=True).stdout.strip()
    installer.write_json(home / "install.json", {"version": "0.1.9", "deps": installer.deps_stamp(ROOT, tag)})
    installer.install_parts(home, ROOT, repair=False)
    assert pips == []                                          # same parts list, and they work: nothing to download
    installer.write_json(home / "install.json", {"version": "0.1.9", "deps": "other"})
    installer.install_parts(home, ROOT, repair=False)
    joined = [" ".join(map(str, a)) for a in pips]
    assert any(j.startswith("install -r") and " -c " in j for j in joined)     # the parts, with PyTorch kept as it is
    assert not any(j.startswith("install torch") for j in joined)              # PyTorch works: no 3 GB download


def test_a_processor_only_pytorch_is_replaced_when_there_is_a_card(env, monkeypatch):
    pips = []
    monkeypatch.setattr(installer, "pip", lambda py, *a, quiet=False: pips.append(a) or 0)
    states = iter([(True, ""), (True, "12.8")])
    monkeypatch.setattr(installer, "torch_state", lambda py: next(states))
    monkeypatch.setattr(installer, "torch_choices", lambda: [("cu128", "https://i/cu128"), ("cpu", "https://i/cpu")])
    assert installer.install_torch(Path("py"), repair=False)
    assert pips[0][:2] == ("uninstall", "-y") and pips[1] == ("install", "torch", "--index-url", "https://i/cu128")
