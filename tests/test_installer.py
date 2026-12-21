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
sys.path.insert(0, str(ROOT / "src"))
import installer  # noqa: E402


@pytest.fixture()
def env(tmp_path, monkeypatch):
    home = tmp_path / "Programs" / "SongToMIDI"
    monkeypatch.setenv("SONGTOMIDI_HOME", str(home))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("HOME", str(tmp_path / "user"))
    calls = {"parts": 0, "launch": 0}

    def fake_parts(h, source, repair, force_gpu=False):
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

    def no_network(h, source, repair, force_gpu=False):
        raise installer.Failed("PyTorch could not be installed.", "Check the internet connection.")

    monkeypatch.setattr(installer, "install_parts", no_network)
    assert run_install(monkeypatch, download(tmp, "0.3.0", "b"), "--update") == 1
    result = installer.read_json(installer.cache_home() / "update-result.json")
    assert result == {"ok": False, "message": "PyTorch could not be installed.", "repair": False}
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


# The PyTorch server's list for Python 3.12 on Windows (December 2026): CUDA build -> newest PyTorch.
WIN_BUILDS = {"cu118": (2, 7, 1), "cu121": (2, 5, 1), "cu124": (2, 6, 0), "cu126": (2, 14, 1), "cu128": (2, 11, 0),
              "cu129": (2, 9, 0), "cu130": (2, 14, 1), "cu132": (2, 16, 0), "cu134": (2, 16, 0), "cu135": (2, 16, 0)}


def card(name="NVIDIA GeForce RTX 3060", driver="566.36", cuda=127, cap=8.6, memory_gb=12.0, problem=""):
    return {"name": name, "driver": driver, "cuda": cuda, "cap": cap, "memory_gb": memory_gb, "problem": problem}


def test_the_pytorch_versions_to_try_for_each_card_and_driver(monkeypatch):
    monkeypatch.setattr(installer, "torch_builds", lambda tag: WIN_BUILDS)

    def plan(**kw):
        return installer.gpu_plan(card(**kw), "3.12")

    # A new driver: the newest PyTorch first, then the build with code for the most card generations.
    assert plan(cuda=135)[0] == ["cu135", "cu126", "cu128"]           # three different PyTorch versions
    # A driver for CUDA 12.4 (the case that gave "no graphics card" before): the CUDA 12.6 build runs on it (minor
    # version compatibility), and a build the driver runs without it comes next.
    assert plan(cuda=124)[0] == ["cu126", "cu118", "cu124"]
    # GTX 1060 (generation 6.1): only the builds that have code for it.
    assert plan(cuda=128, cap=6.1, name="GeForce GTX 1060")[0] == ["cu126", "cu118", "cu124"]
    # RTX 5070 (generation 12.0) with a CUDA 12.8 driver: only the CUDA 12.8 and newer 12.x builds.
    assert plan(cuda=128, cap=12.0, name="RTX 5070")[0] == ["cu128", "cu129"]
    assert plan(cuda=114)[0] == ["cu118"]                                # an old driver for CUDA 11.4
    tags, reason, fix = plan(cuda=102)                                   # a driver for CUDA 10.2
    assert tags == [] and fix == "driver" and "nvidia.com" in reason
    tags, reason, fix = plan(memory_gb=2.0)
    assert tags == [] and fix == "memory" and "2 GB" in reason
    tags, reason, fix = plan(cap=3.5, name="GeForce GT 730")
    assert tags == [] and fix == "card"
    tags, reason, fix = plan(problem="driver")
    assert tags == [] and fix == "driver"
    # The PyTorch server does not answer: the known list, and the test on the card decides.
    monkeypatch.setattr(installer, "torch_builds", lambda tag: {})
    assert plan(cuda=0, cap=0.0)[0][:2] == ["cu135", "cu126"]


def test_the_driver_version_tells_the_cuda_version(monkeypatch):
    monkeypatch.setattr(installer, "WIN", False)
    assert installer.driver_cuda("560.94") == 126
    assert installer.driver_cuda("580.105.08") == 130
    assert installer.driver_cuda("450.80.02") == 110
    assert installer.driver_cuda("390.12") == 0 and installer.driver_cuda("") == 0
    assert installer.card_generation("NVIDIA GeForce RTX 3060 Laptop GPU") == 8.6
    assert installer.card_generation("NVIDIA GeForce GTX 1050 Ti") == 6.1
    assert installer.card_generation("NVIDIA GeForce RTX 5090") == 12.0
    assert installer.card_generation("NVIDIA GeForce GTX 1660 SUPER") == 7.5
    assert installer.card_generation("NVIDIA GeForce MX450") == 7.5
    assert installer.card_generation("NVIDIA GeForce GT 730") == 3.5
    assert installer.card_generation("Some new card") == 0.0


def test_the_card_is_found_with_nvidia_smi(monkeypatch):
    def fake_run(cmd, quiet=False, **kw):
        if "--query-gpu=name,driver_version,memory.total,compute_cap" in cmd:
            return subprocess.CompletedProcess(cmd, 0, "NVIDIA GeForce RTX 3060, 566.36, 12288, 8.6\n", "")
        return subprocess.CompletedProcess(cmd, 0, "| NVIDIA-SMI 566.36   Driver Version: 566.36   CUDA Version: 12.7 |", "")
    monkeypatch.setattr(installer, "run", fake_run)
    monkeypatch.setattr(installer, "nvidia_smi", lambda: "nvidia-smi")
    monkeypatch.setattr(installer, "MAC", False)
    found = installer._find_nvidia_card()
    assert found == card(cuda=127, memory_gb=12.0)


def test_an_old_driver_without_compute_cap_and_a_card_without_nvidia_smi(monkeypatch):
    def old_driver(cmd, quiet=False, **kw):
        if "compute_cap" in " ".join(cmd):
            return subprocess.CompletedProcess(cmd, 6, "", "Field compute_cap is not a valid field")
        if "--query-gpu=name,driver_version,memory.total" in cmd:
            return subprocess.CompletedProcess(cmd, 0, "GeForce GTX 1050 Ti, 457.30, 4096\n", "")
        return subprocess.CompletedProcess(cmd, 0, "CUDA Version: 11.1", "")
    monkeypatch.setattr(installer, "run", old_driver)
    monkeypatch.setattr(installer, "nvidia_smi", lambda: "nvidia-smi")
    monkeypatch.setattr(installer, "MAC", False)
    found = installer._find_nvidia_card()
    assert found["cuda"] == 111 and found["cap"] == 6.1 and found["memory_gb"] == 4.0

    # Windows with no nvidia-smi: Windows itself gives the card and the driver version.
    def windows(cmd, quiet=False, **kw):
        assert cmd[0] == installer.POWERSHELL
        return subprocess.CompletedProcess(cmd, 0, "Intel(R) UHD Graphics|31.0.101.2111\n"
                                                    "NVIDIA GeForce GTX 1650|32.0.15.6094\n", "")
    monkeypatch.setattr(installer, "run", windows)
    monkeypatch.setattr(installer, "nvidia_smi", lambda: None)
    monkeypatch.setattr(installer, "WIN", True)
    found = installer._find_nvidia_card()
    assert (found["name"], found["driver"], found["cuda"], found["cap"]) == ("NVIDIA GeForce GTX 1650", "560.94", 126, 7.5)
    monkeypatch.setattr(installer, "run", lambda cmd, quiet=False, **kw: subprocess.CompletedProcess(cmd, 0, "Intel|1.2", ""))
    assert installer._find_nvidia_card() is None


class TorchBox:
    """A fake program Python: which PyTorch is installed, and whether it calculates on the card."""

    def __init__(self, monkeypatch, start="", runs_on_card=(), downloads_work=True):
        self.cuda, self.pips = start, []
        monkeypatch.setattr(installer, "torch_state", lambda py, **kw: (self.cuda is not None, self.cuda or ""))
        monkeypatch.setattr(installer, "pip", self.pip)
        monkeypatch.setattr(installer, "gpu_state", lambda py: {"ok": self.tag in runs_on_card,
                                                                 "error": "" if self.tag in runs_on_card else
                                                                 "CUDA error: no kernel image is available"})
        monkeypatch.setattr(installer, "torch_builds", lambda tag: WIN_BUILDS)
        monkeypatch.setattr(installer, "nvidia_card", lambda: card(cuda=124))
        monkeypatch.setattr(installer, "MAC", False)
        self.tag, self.downloads_work = "", downloads_work

    def pip(self, py, *a, **kw):
        self.pips.append(a)
        if a[0] == "install" and a[1].startswith("torch") and self.downloads_work:
            self.tag = a[a.index("--index-url") + 1].rsplit("/", 1)[-1]
            self.cuda = "" if self.tag == "cpu" else "12.x"
            return 0
        return 0 if not a[1].startswith("torch") else 1

    def tags(self):
        return [a[a.index("--index-url") + 1].rsplit("/", 1)[-1] for a in self.pips if a[1].startswith("torch")]


def test_a_processor_only_pytorch_is_replaced_when_there_is_a_card(monkeypatch):
    box = TorchBox(monkeypatch, start="", runs_on_card={"cu126"})
    new, setup = installer.install_torch(Path("py"), "3.12", {})
    assert new and setup["result"] == "used" and box.tags() == ["cu126"]
    assert box.pips[0][1] == "torch==2.14.1+cu126"                 # the exact build: never a PyTorch from PyPI
    assert ("--extra-index-url" in box.pips[0]) == (not installer.WIN)
    # the new PyTorch is downloaded before the old one goes: no "uninstall" first
    assert "--force-reinstall" in box.pips[0]


def test_the_next_version_is_tried_when_one_does_not_run_on_the_card(monkeypatch):
    box = TorchBox(monkeypatch, start=None, runs_on_card={"cu118"})        # a first install
    new, setup = installer.install_torch(Path("py"), "3.12", {})
    assert new and setup["result"] == "used" and box.tags() == ["cu126", "cu118"]


def test_a_card_that_no_version_runs_on_gets_the_processor_version_and_is_not_tried_again(monkeypatch):
    box = TorchBox(monkeypatch, start="", runs_on_card=())
    new, setup = installer.install_torch(Path("py"), "3.12", {})
    assert box.tags() == ["cu126", "cu118", "cu124", "cpu"] and box.cuda == ""
    assert setup["result"] == "none" and setup["fix"] == "card" and setup["driver"] == "566.36"
    box.pips.clear()
    assert installer.install_torch(Path("py"), "3.12", setup)[1]["result"] == "none" and box.pips == []
    # a new driver, or the user asks ("Use graphics card"): try again
    assert installer.install_torch(Path("py"), "3.12", setup, force_gpu=True) and box.tags()[0] == "cu126"


def test_downloads_that_do_not_work_are_tried_again_next_time(monkeypatch):
    box = TorchBox(monkeypatch, start="", runs_on_card={"cu126"}, downloads_work=False)
    new, setup = installer.install_torch(Path("py"), "3.12", {})
    assert not new and setup["result"] == "retry" and box.cuda == ""            # the processor version stays
    assert box.tags() == ["cu126", "cu118", "cu124"]


def test_when_the_installer_checks_the_card_again(monkeypatch):
    monkeypatch.setattr(installer, "MAC", False)
    monkeypatch.setattr(installer, "nvidia_card", lambda: card())
    same = {"card": "NVIDIA GeForce RTX 3060", "driver": "566.36", "result": "none", "fix": "driver"}
    assert not installer.gpu_check_needed({"gpu": "NVIDIA GeForce RTX 3060"}, {})        # the card is used
    assert installer.gpu_check_needed({"gpu": "none"}, {})                  # an install of an older version
    assert not installer.gpu_check_needed({"gpu": "none"}, same)            # tried with this driver already
    assert installer.gpu_check_needed({"gpu": "none"}, {**same, "driver": "580.88"})     # a new driver
    assert installer.gpu_check_needed({"gpu": "none"}, same, force=True)
    assert installer.gpu_check_needed({"gpu": "none"}, {"result": "retry"})
    monkeypatch.setattr(installer, "nvidia_card", lambda: None)
    assert not installer.gpu_check_needed({"gpu": "none"}, {"result": "no card"})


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
    monkeypatch.setattr(installer, "pip", lambda py, *a, **kw: pips.append(a) or 0)
    monkeypatch.setattr(installer, "self_test", lambda py, src: {"ok": True, "gpu": "none"})
    monkeypatch.setattr(installer, "torch_state", lambda py, **kw: (True, ""))
    monkeypatch.setattr(installer, "nvidia_card", lambda: None)
    monkeypatch.setattr(installer, "ensure_compiler", lambda py: None)
    tag = installer.run([installer.venv_python(home), "-c", "import sys; print('py=%d.%d' % sys.version_info[:2])"],
                        quiet=True).stdout.strip()[3:]
    installer.write_json(home / "install.json", {"version": "0.1.9", "deps": installer.deps_stamp(ROOT, tag)})
    installer.install_parts(home, ROOT, repair=False)
    assert pips == []                                          # same parts list, and they work: nothing to download
    installer.write_json(home / "install.json", {"version": "0.1.9", "deps": "other"})
    installer.install_parts(home, ROOT, repair=False)
    joined = [" ".join(map(str, a)) for a in pips]
    assert any(j.startswith("install -r") and " -c " in j for j in joined)     # the parts, with PyTorch kept as it is
    assert not any(j.startswith("install torch") for j in joined)              # PyTorch works: no 3 GB download


def fake_run(stdout="", code=0, stderr=""):
    return lambda cmd, quiet=False, **kw: subprocess.CompletedProcess(cmd, code, stdout, stderr)


def test_a_processor_only_pytorch_gives_an_empty_cuda_line(monkeypatch):
    """The error a user saw: PyTorch for the processor prints an empty CUDA version (IndexError before)."""
    monkeypatch.setattr(installer, "run", fake_run("cuda=\n"))
    assert installer.torch_state(Path("py")) == (True, "")
    monkeypatch.setattr(installer, "run", fake_run("\n"))
    assert installer.torch_state(Path("py")) == (True, "")
    monkeypatch.setattr(installer, "run", fake_run(""))
    assert installer.torch_state(Path("py")) == (True, "")
    monkeypatch.setattr(installer, "run", fake_run("UserWarning: no numpy\ncuda=12.8\n"))
    assert installer.torch_state(Path("py")) == (True, "12.8")
    monkeypatch.setattr(installer, "run", fake_run(None, 1, "ImportError"))
    assert installer.torch_state(Path("py")) == (False, "")


def test_last_line():
    assert installer.last_line(None) == ""
    assert installer.last_line("") == ""
    assert installer.last_line("\n\n") == ""
    assert installer.last_line("a\nb\n\n") == "b"
    assert installer.last_line("x=1\nwarning\n", "x=") == "1"
    assert installer.last_line("warning only\n", "x=") == ""


def test_run_never_raises(tmp_path):
    r = installer.run([tmp_path / "no-such-program"], quiet=True)
    assert r.returncode != 0 and "could not start" in r.stderr
    r = installer.run([sys.executable, "-c", "import time; time.sleep(5)"], quiet=True, timeout=0.5)
    assert r.returncode != 0 and "did not answer" in r.stderr


def test_a_missing_part_is_installed_and_a_broken_part_installed_again(monkeypatch):
    pips = []
    monkeypatch.setattr(installer, "pip", lambda py, *a, **kw: pips.append(a) or 0)
    monkeypatch.setattr(installer, "run", fake_run("dists=librosa\n"))
    assert installer.repair_parts(Path("py"), ["audio_separator.separator: ModuleNotFoundError: No module named 'audioread'",
                                               "yaml: ModuleNotFoundError: No module named 'yaml'",
                                               "librosa: ImportError: cannot import name 'x'"])
    assert ("install", "audioread", "pyyaml") in pips
    assert ("install", "--force-reinstall", "--no-deps", "librosa") in pips
    assert not installer.repair_parts(Path("py"), [])


def test_the_tested_versions_come_first_then_the_newest(env, monkeypatch, tmp_path):
    home, calls, _ = env
    monkeypatch.undo()
    src = download(tmp_path, "0.4.0")
    (src / installer.TESTED).write_text("# tested\nlibrosa==0.11.0\ntorch==2.0\n", encoding="utf-8")
    venv.create(home / ".venv", with_pip=False, symlinks=True)
    seen = []

    def fake_pip(py, *a, **kw):
        if a[:2] == ("install", "-r"):
            seen.append(Path(a[4]).read_text(encoding="utf-8"))
            return 1 if len(seen) == 1 else 0           # the tested versions do not fit this computer
        return 0

    monkeypatch.setattr(installer, "pip", fake_pip)
    monkeypatch.setattr(installer, "self_test", lambda py, src: {"ok": True, "gpu": "none"})
    monkeypatch.setattr(installer, "install_torch", lambda *a, **kw: (False, {}))
    monkeypatch.setattr(installer, "ensure_compiler", lambda py: None)
    monkeypatch.setattr(installer, "wait_for_internet", lambda: None)
    installer.install_parts(home, src, repair=False)
    assert "librosa==0.11.0" in seen[0] and "torch==2.0" not in seen[0]
    assert "librosa" not in seen[1]


def test_the_downloaded_folder_starts_the_installed_copy_at_once(env, monkeypatch, tmp_path):
    home, calls, _ = env
    src = download(tmp_path, "0.4.0")
    assert run_install(monkeypatch, src) == 0
    assert calls["parts"] == 1 and calls["launch"] == 1
    monkeypatch.setattr(installer, "_venv_works", lambda h: True)
    monkeypatch.setattr(installer, "deps_stamp", lambda source, tag: "stamp")
    assert run_install(monkeypatch, src) == 0          # the same download again: no check, no copy, start at once
    assert calls["parts"] == 1 and calls["launch"] == 2
    assert run_install(monkeypatch, src) == 0          # again within minutes: SongToMIDI did not open, so repair
    assert calls["parts"] == 2 and calls["launch"] == 3
    assert run_install(monkeypatch, src) == 0          # after the repair, the next start is quick again
    assert calls["parts"] == 2 and calls["launch"] == 4
    assert run_install(monkeypatch, src, "--repair") == 0
    assert calls["parts"] == 3


def test_an_unexpected_problem_is_tried_again_once(env, monkeypatch, tmp_path):
    home, calls, _ = env
    src = download(tmp_path, "0.4.0")
    tries = []

    def flaky(h, source, repair, force_gpu=False):
        tries.append(1)
        if len(tries) == 1:
            raise IndexError("list index out of range")
        return {"deps": "stamp", "python": "3.12", "gpu": "none"}

    monkeypatch.setattr(installer, "install_parts", flaky)
    monkeypatch.setattr(installer.time, "sleep", lambda s: None)
    assert run_install(monkeypatch, src) == 0 and len(tries) == 2
    log = (installer.cache_home() / "logs" / "install.log").read_text(encoding="utf-8")
    assert "IndexError" in log and "Traceback" in log


def test_a_certificate_problem_is_not_a_lost_connection(monkeypatch):
    import ssl
    import urllib.error

    def cert_error(*a, **kw):
        raise urllib.error.URLError(ssl.SSLCertVerificationError("certificate verify failed"))

    monkeypatch.setattr(installer.urllib.request, "urlopen", cert_error)
    assert installer.online(timeout=1)

    def offline(*a, **kw):
        raise urllib.error.URLError(OSError("Network is unreachable"))

    monkeypatch.setattr(installer.urllib.request, "urlopen", offline)
    assert not installer.online(timeout=1)


def test_a_graphics_card_setup_to_try_again_stops_the_quick_start(env, monkeypatch, tmp_path):
    home, calls, _ = env
    src = download(tmp_path, "0.4.0")
    assert run_install(monkeypatch, src) == 0
    record = {**installer.read_json(home / "install.json"), "deps": installer.deps_stamp(src, "3.12")}
    monkeypatch.setattr(installer, "_venv_works", lambda h: True)
    assert installer.quick_start_ok(home, src, record, "0.4.0")
    assert not installer.quick_start_ok(home, src, {**record, "gpu_setup": {"result": "retry"}}, "0.4.0")
    tried = {"card": "NVIDIA GeForce RTX 3060", "driver": "566.36", "result": "none", "fix": "driver"}
    monkeypatch.setattr(installer, "nvidia_card", lambda: card())
    assert installer.quick_start_ok(home, src, {**record, "gpu_setup": tried}, "0.4.0")
    monkeypatch.setattr(installer, "nvidia_card", lambda: card(driver="580.88"))      # the user updated the driver
    assert not installer.quick_start_ok(home, src, {**record, "gpu_setup": tried}, "0.4.0")


def test_use_graphics_card_starts_the_installer_with_gpu():
    from songtomidi import update

    cmd, _ = update.installer_command(ROOT, 123, repair=True, gpu=True)
    assert "--repair" in " ".join(cmd) and "--gpu" in " ".join(cmd)
    cmd, _ = update.installer_command(ROOT, 123, repair=True)
    assert "--gpu" not in " ".join(cmd)


def test_the_window_note_for_a_card_that_is_not_used(monkeypatch):
    from songtomidi import hardware, system

    monkeypatch.setattr(system, "installed_copy", lambda: True)
    monkeypatch.setattr(hardware, "_gpu_setup", lambda: {})
    hw = hardware._card_note(hardware.Hardware("cpu", "16 processor cores", None), "Click “Use graphics card”.")
    assert hw.action == "gpu"
    reason = "The graphics card (GT 730) is too old for PyTorch, so SongToMIDI uses the processor."
    monkeypatch.setattr(hardware, "_gpu_setup", lambda: {"result": "none", "reason": reason, "fix": "card"})
    hw = hardware._card_note(hardware.Hardware("cpu", "16 processor cores", None), "x")
    assert hw.note == reason and hw.action == ""                    # no button that cannot help
    monkeypatch.setattr(hardware, "_gpu_setup", lambda: {"result": "none", "fix": "driver",
                                                           "reason": "Old driver. " + installer.DRIVER_HINT})
    hw = hardware._card_note(hardware.Hardware("cpu", "16 processor cores", None), "x")
    assert hw.action == "gpu" and hw.note.endswith("“Use graphics card”.")
    monkeypatch.setattr(system, "installed_copy", lambda: False)    # a developer folder: no installer to start
    hw = hardware._card_note(hardware.Hardware("cpu", "16 processor cores", None), "x")
    assert hw.action == "" and "start the SongToMIDI installer again" in hw.note
    hw = hardware._card_note(hardware.Hardware("cpu", "16 processor cores", None), "Click “Use graphics card” now.")
    monkeypatch.setattr(hardware, "_gpu_setup", lambda: {})
    hw = hardware._card_note(hardware.Hardware("cpu", "16 processor cores", None), "Click “Use graphics card” now.")
    assert hw.action == "" and hw.note == "Start the SongToMIDI installer again now."   # no button: no "Click"
