"""installer.py: where it installs, what an update changes, an older installation that is moved, and what happens when
a step fails. The PyTorch and pip steps are replaced here (they download gigabytes); the rest runs for real."""
import json
import os
import re
import shutil
import subprocess
import sys
import types
import venv
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))
import installer  # noqa: E402


REAL_OLD_MAC = installer.old_mac


@pytest.fixture(autouse=True)
def usual_parts():
    """The tests also run on an old Mac: there, the usual parts are not the ones that it gets."""
    with pytest.MonkeyPatch.context() as m:
        m.setattr(installer, "old_mac", lambda: "")
        yield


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
        if a[0] == "install" and a[1].startswith("torch") and installer.PYPI_INDEX in a:
            return 0                       # the parts of PyTorch, from PyPI
        if a[0] == "install" and a[1].startswith("torch") and self.downloads_work:
            self.tag = a[a.index("--index-url") + 1].rsplit("/", 1)[-1]
            self.cuda = "" if self.tag == "cpu" else "12.x"
            return 0
        return 0 if not a[1].startswith("torch") else 1

    def tags(self):
        return [a[a.index("--index-url") + 1].rsplit("/", 1)[-1] for a in self.pips
                if a[1].startswith("torch") and installer.PYPI_INDEX not in a]


def test_a_processor_only_pytorch_is_replaced_when_there_is_a_card(monkeypatch):
    box = TorchBox(monkeypatch, start="", runs_on_card={"cu126"})
    new, setup = installer.install_torch(Path("py"), "3.12", {})
    assert new and setup["result"] == "used" and box.tags() == ["cu126"]
    assert box.pips[0][1] == "torch==2.14.1+cu126"                 # the exact build: never a PyTorch from PyPI
    # the new PyTorch is downloaded before the old one goes: no "uninstall" first
    assert "--force-reinstall" in box.pips[0]
    # One package server per pip command (no dependency confusion).
    for a in box.pips:
        assert "--extra-index-url" not in a and a.count("--index-url") <= 1
    if not installer.WIN:
        # Linux: PyTorch alone from the PyTorch server, then its parts from PyPI only (cupti-python for CUDA 13.5).
        assert "--no-deps" in box.pips[0] and installer.TORCH_INDEX + "cu126" in box.pips[0]
        assert box.pips[1][:2] == ("install", "torch==2.14.1+cu126") and installer.PYPI_INDEX in box.pips[1]
        assert "--force-reinstall" not in box.pips[1]


def test_windows_gets_pytorch_and_its_parts_from_the_pytorch_server(monkeypatch):
    box = TorchBox(monkeypatch, start="", runs_on_card={"cu126"})
    monkeypatch.setattr(installer, "WIN", True)
    installer.install_torch(Path("py"), "3.12", {})
    assert len(box.pips) == 1 and "--no-deps" not in box.pips[0] and installer.PYPI_INDEX not in box.pips[0]


def test_pytorch_without_its_parts_is_a_failed_download(monkeypatch):
    box = TorchBox(monkeypatch, start=None, runs_on_card={"cu126", "cu118"})
    monkeypatch.setattr(installer, "WIN", False)
    real = box.pip

    def no_pypi(py, *a, **kw):
        if installer.PYPI_INDEX in a and "cu126" in a[1]:
            box.pips.append(a)
            return 1
        return real(py, *a, **kw)

    monkeypatch.setattr(installer, "pip", no_pypi)
    new, setup = installer.install_torch(Path("py"), "3.12", {})
    assert new and setup["result"] == "used" and box.tags() == ["cu126", "cu118"]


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
    monkeypatch.setattr(installer, "nvidia_card", card)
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
    monkeypatch.setattr(installer, "run", fake_run("dists=audioread== pyyaml==6.0.2 librosa==0.11.0 torch==2.9.1+cpu\n"))
    assert installer.repair_parts(Path("py"), ["audio_separator.separator: ModuleNotFoundError: No module named 'audioread'",
                                               "yaml: ModuleNotFoundError: No module named 'yaml'",
                                               "librosa: ImportError: cannot import name 'x'"])
    assert ("install", "audioread") in pips
    # pip has these two, but their files are damaged or gone: the same version again
    assert ("install", "--force-reinstall", "--no-deps", "pyyaml==6.0.2", "librosa==0.11.0") in pips
    assert not [a for a in pips if "--ignore-installed" in a]
    assert not installer.repair_parts(Path("py"), [])


def test_a_repair_installs_only_the_parts_of_songtomidi(monkeypatch):
    """A module name in an error message can be any name: pip installs only the parts that SongToMIDI names."""
    pips = []
    monkeypatch.setattr(installer, "pip", lambda py, *a, **kw: pips.append(a) or 0)
    monkeypatch.setattr(installer, "run", fake_run("dists=evil_package== pillow== Soundfile== evil-dist==1.0 librosa==0.11.0\n"))
    assert installer.repair_parts(Path("py"), ["x: ModuleNotFoundError: No module named 'evil_package'",
                                               "y: ModuleNotFoundError: No module named 'PIL'",
                                               "z: ModuleNotFoundError: No module named 'Soundfile'",
                                               "w: ImportError: cannot import name 'q'"], ROOT)
    flat = [x for a in pips for x in a]
    assert "evil_package" not in flat and "evil-dist" not in flat
    assert ("install", "pillow", "Soundfile") in pips
    assert ("install", "--force-reinstall", "--no-deps", "librosa==0.11.0") in pips
    pips.clear()
    monkeypatch.setattr(installer, "run", fake_run("dists=evil_package==\n"))
    assert not installer.repair_parts(Path("py"), ["No module named 'evil_package'"], ROOT) and pips == []


def test_the_installer_knows_which_parts_pip_has():
    """The question that repair_parts asks the Python of the program."""
    r = subprocess.run([sys.executable, "-c", installer.INSTALLED, "numpy", "no-such-part", "--", "yaml", "nothing", "numpy"],
                       capture_output=True, text=True, check=True)
    got = dict(x.split("==") for x in installer.last_line(r.stdout, "dists=").split())
    assert got["numpy"] and got["no-such-part"] == "" and all(got.values()) is False and "nothing" not in got
    assert {"librosa", "pyyaml", "pywebview", "audio-separator", "opencv-python"} <= installer.own_parts(ROOT)


def test_the_tested_versions_come_first_then_the_newest(env, monkeypatch, tmp_path):
    home, calls, _ = env
    monkeypatch.undo()
    src = download(tmp_path, "0.4.0")
    (src / installer.TESTED).write_text("# tested\nlibrosa==0.11.0\ntorch==2.0\n", encoding="utf-8")
    venv.create(home / ".venv", with_pip=False, symlinks=True)
    seen, calls_of_pip = [], []

    def fake_pip(py, *a, **kw):
        if a[:2] == ("install", "-r"):
            calls_of_pip.append(a)
            seen.append(Path(a[4]).read_text(encoding="utf-8"))
            return 1 if len(seen) == 1 else 0           # the tested versions do not fit this computer
        return 0

    logged = []
    monkeypatch.setattr(installer, "pip", fake_pip)
    monkeypatch.setattr(installer, "log", logged.append)
    monkeypatch.setattr(installer, "self_test", lambda py, src: {"ok": True, "gpu": "none"})
    monkeypatch.setattr(installer, "install_torch", lambda *a, **kw: (False, {}))
    monkeypatch.setattr(installer, "ensure_compiler", lambda py: None)
    monkeypatch.setattr(installer, "wait_for_internet", lambda: None)
    installer.install_parts(home, src, repair=False)
    assert "librosa==0.11.0" in seen[0] and "torch==2.0" not in seen[0]
    assert "librosa" not in seen[1]
    # The second try uses the same package server: no other server is added.
    for a in calls_of_pip:
        assert not {"--index-url", "--extra-index-url", "--find-links", "-f", "-i"} & set(map(str, a))
    assert any("not used now" in line and "librosa==0.11.0" in line for line in logged)     # the log tells it


def on_a_mac(monkeypatch, chip, version):
    monkeypatch.setattr(installer, "MAC", True)
    monkeypatch.setattr(installer.platform, "machine", lambda: chip)
    monkeypatch.setattr(installer.platform, "mac_ver", lambda: (version, ("", "", ""), chip))


def test_an_old_mac_gets_its_own_list_of_parts(env, monkeypatch, tmp_path):
    home, _, _ = env
    monkeypatch.undo()
    monkeypatch.setattr(installer, "old_mac", REAL_OLD_MAC)
    monkeypatch.setattr(installer, "MAC", False)
    assert installer.old_mac() == ""
    for chip, version, name in (("x86_64", "12.7.6", "old-mac-intel.txt"), ("x86_64", "15.1", "old-mac-intel.txt"),
                                ("arm64", "13.6", "old-mac-apple.txt"), ("arm64", "14.0", ""), ("arm64", "26.1", "")):
        on_a_mac(monkeypatch, chip, version)
        assert installer.old_mac() == name
    lists = {}
    for chip in ("x86_64", "arm64"):
        on_a_mac(monkeypatch, chip, "12.7")
        lists[chip] = installer.tested_versions(installer.SOURCE)
    assert {"torch==2.2.2", "numpy==1.26.4"} <= set(lists["x86_64"]) and any(x.startswith("torch==2.") for x in lists["arm64"])
    named = {installer.part_name(re.match(r"[\w.-]+", x)[0]) for x in installer.dependencies(installer.SOURCE)}
    for lines in lists.values():                                       # each part that SongToMIDI names is in the list: pip looks for no other ones
        assert named <= {installer.part_name(x.split("==")[0]) for x in lines}

    src = download(tmp_path, "0.4.0")
    on_a_mac(monkeypatch, "x86_64", "12.7.6")
    (src / "old-mac-intel.txt").write_text("torch==2.2.2\nscipy==1.17.1\n", encoding="utf-8")
    venv.create(home / ".venv", with_pip=False, symlinks=True)
    (home / "install.json").write_text('{"mac": "old-mac-apple.txt"}', encoding="utf-8")
    pips, made = [], []
    monkeypatch.setattr(installer, "log", lambda text: None)
    monkeypatch.setattr(installer, "pip", lambda py, *a, **kw: pips.append(a) or 0)
    monkeypatch.setattr(installer, "self_test", lambda py, src: {"ok": True, "gpu": "none"})
    monkeypatch.setattr(installer, "ensure_compiler", lambda py: None)
    monkeypatch.setattr(installer, "wait_for_internet", lambda: None)
    monkeypatch.setattr(installer, "free_gb", lambda path: 99)
    remove = installer.remove
    monkeypatch.setattr(installer, "remove", lambda path: made.append(path.name) or remove(path))
    record = installer.install_parts(home, src, repair=False)
    assert made == [".venv"] and record["mac"] == "old-mac-intel.txt"               # the parts of another macOS are not used
    assert ("install", "--no-deps", "-r", src / "old-mac-intel.txt") in pips
    assert not any(a[0] == "install" and "torch" in a for a in pips)                # PyTorch comes from the list only
    monkeypatch.setattr(installer, "run", lambda *a, **kw: types.SimpleNamespace(returncode=0, stderr="", stdout="dists=scipy=="))
    pips.clear()
    installer.repair_parts(Path("py"), ["scipy: ModuleNotFoundError: No module named 'scipy'"], src)
    assert pips == [("install", "--no-deps", "scipy==1.17.1")]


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
    monkeypatch.setattr(installer, "nvidia_card", card)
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
    monkeypatch.setattr(hardware, "_gpu_setup", dict)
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
    monkeypatch.setattr(hardware, "_gpu_setup", dict)
    hw = hardware._card_note(hardware.Hardware("cpu", "16 processor cores", None), "Click “Use graphics card” now.")
    assert hw.action == "" and hw.note == "Start the SongToMIDI installer again now."   # no button: no "Click"


# ---- safety --------------------------------------------------------------------------------------------------------

def test_songtomidi_home_must_be_a_safe_folder(env, monkeypatch, tmp_path):
    home, calls, _ = env
    src = download(tmp_path, "0.4.0")

    def refused(value) -> bool:
        monkeypatch.setenv("SONGTOMIDI_HOME", str(value))
        calls["parts"] = 0
        return run_install(monkeypatch, src) == 1 and calls["parts"] == 0

    assert refused("relative/folder")
    assert refused(Path.home()) and refused(Path(Path.home().anchor))
    user_files = tmp_path / "Documents"
    (user_files / "src").mkdir(parents=True)
    (user_files / "README.md").write_text("the user's own file")
    assert refused(user_files)
    assert (user_files / "README.md").read_text() == "the user's own file" and (user_files / "src").is_dir()
    a_file = tmp_path / "a-file"
    a_file.write_text("x")
    assert refused(a_file)
    # A new folder, an empty folder, a folder with only the private Python, and a program folder: these are good.
    for good in (tmp_path / "new", tmp_path / "empty", tmp_path / "tools-only"):
        if good.name != "new":
            good.mkdir()
        if good.name == "tools-only":
            (good / ".tools").mkdir()
        monkeypatch.setenv("SONGTOMIDI_HOME", str(good))
        assert run_install(monkeypatch, src) == 0 and (good / installer.HOME_MARK).is_file()
    assert run_install(monkeypatch, src, "--repair") == 0           # the same folder again (install.json is there)


def test_the_program_folder_is_private(env, monkeypatch, tmp_path):
    if installer.WIN:
        pytest.skip("Windows: the folder permissions come from %LOCALAPPDATA%")
    home, calls, _ = env
    before = os.umask(0o022)
    try:
        assert run_install(monkeypatch, download(tmp_path, "0.4.0")) == 0
        assert os.umask(0o022) == 0o022                              # SongToMIDI starts with the umask from before
    finally:
        os.umask(before)
    assert home.stat().st_mode & 0o077 == 0 and installer.cache_home().stat().st_mode & 0o077 == 0
    assert (home / "install.json").stat().st_mode & 0o077 == 0
    assert (home / "start.pyw").stat().st_mode & 0o022 == 0


def test_an_update_never_installs_an_older_version(env, monkeypatch, tmp_path):
    home, calls, _ = env
    assert run_install(monkeypatch, download(tmp_path, "0.5.0", "new")) == 0
    assert run_install(monkeypatch, download(tmp_path, "0.4.9", "old"), "--update") == 1
    assert run_install(monkeypatch, download(tmp_path, "0.4.9", "old2"), "--update", "--repair") == 1
    assert installer.version_of(home) == "0.5.0"
    result = installer.read_json(installer.cache_home() / "update-result.json")
    assert result["ok"] is False and "older" in result["message"]
    assert run_install(monkeypatch, download(tmp_path, "0.5.0", "same"), "--update", "--repair") == 0
    assert run_install(monkeypatch, download(tmp_path, "0.5.1", "newer"), "--update") == 0
    assert installer.version_of(home) == "0.5.1"


def test_pip_is_updated_to_one_exact_checked_version(monkeypatch):
    seen = []

    def fake_pip(py, *a, **kw):
        seen.append(a)
        req = Path(a[a.index("-r") + 1])
        seen.append(req.read_text(encoding="utf-8"))
        return 0

    monkeypatch.setattr(installer, "pip", fake_pip)
    monkeypatch.setattr(installer, "run", fake_run("pip 24.0 from /x (python 3.12)\n"))
    installer.update_pip(Path("py"))
    assert "--require-hashes" in seen[0] and "--only-binary" in seen[0] and "--upgrade" not in seen[0]
    assert seen[1].strip() == f"pip=={installer.PIP_VERSION} --hash=sha256:{installer.PIP_SHA256}"
    assert len(installer.PIP_SHA256) == 64
    seen.clear()
    monkeypatch.setattr(installer, "run", fake_run(f"pip {installer.PIP_VERSION} from /x (python 3.12)\n"))
    installer.update_pip(Path("py"))
    assert seen == []                                               # the same or a newer pip: nothing to do


def test_the_visual_c_runtime_starts_only_with_a_microsoft_signature(monkeypatch):
    started, checks, folders, answers = [], [], [], []

    def fake_download(url, dest):
        assert url.startswith("https://") and dest.parent.name.startswith("SongToMIDI-vc-")
        folders.append(dest.parent)
        dest.write_bytes(b"MZ")

    def fake_run(cmd, quiet=False, **kw):
        if str(cmd[0]) == installer.POWERSHELL:
            checks.append((cmd, kw.get("env", {}).get("S_FILE")))
            return subprocess.CompletedProcess(cmd, 0, answers[-1], "")
        started.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(installer, "download_file", fake_download)
    monkeypatch.setattr(installer, "run", fake_run)
    microsoft = "status=Valid\nsubject=CN=Microsoft Corporation, O=Microsoft Corporation, L=Redmond, S=Washington, C=US\n"
    for answer, runs in (("status=NotSigned\nsubject=\n", False), ("status=HashMismatch\n" + microsoft[13:], False),
                         ("status=Valid\nsubject=CN=Evil, O=Evil Corporation Microsoft Corporation\n", False), (microsoft, True)):
        answers.append(answer)
        installer._VC_DONE.clear()
        started.clear()
        installer.vc_runtime()
        assert bool(started) == runs
        cmd, path = checks[-1]
        assert path and path not in " ".join(map(str, cmd))           # the path is not in the command text
        assert not folders[-1].exists()                              # the download is removed
    installer._VC_DONE.clear()


def test_a_folder_name_cannot_change_the_desktop_entry():
    assert installer.desktop_arg("/home/a/app/start.pyw") == '"/home/a/app/start.pyw"'
    odd = '/home/a/x" ; rm -rf ~ ; "$HOME`id`%f\n'
    arg = installer.desktop_arg(odd)
    assert "\n" not in arg and arg.startswith('"') and arg.endswith('"')
    assert '\\\\"' in arg and "\\\\$" in arg and "\\\\`" in arg and "%%f" in arg


UV_ASSETS = ("uv-aarch64-apple-darwin.tar.gz", "uv-x86_64-apple-darwin.tar.gz", "uv-x86_64-unknown-linux-gnu.tar.gz",
             "uv-aarch64-unknown-linux-gnu.tar.gz", "uv-x86_64-pc-windows-msvc.zip")


def test_the_scripts_get_one_uv_version_and_check_it():
    import re

    sh, ps = (ROOT / "install.sh").read_text(encoding="utf-8"), (ROOT / "install.ps1").read_text(encoding="utf-8")
    for text in (sh, ps):
        assert "releases/latest" not in text
        assert re.search(r"(?i)uv_?version\s*=\s*\"\d+\.\d+\.\d+\"", text)
    for asset in UV_ASSETS:
        script = ps if asset.endswith(".zip") else sh
        triple = asset.split("uv-")[1].split(".")[0]
        assert triple in script and re.search(r"[0-9a-fA-F]{64}", script)
    assert len(set(re.findall(r"\b[0-9a-f]{64}\b", sh))) == 4
    assert "sha256sum" in sh and "shasum -a 256" in sh and "Get-FileHash" in ps
    assert "--proto '=https'" in sh


@pytest.mark.skipif(sys.platform == "win32", reason="bash")
def test_install_sh_refuses_a_uv_download_with_another_sha256(tmp_path):
    """install.sh with a fake curl that gives a changed file: uv is not unpacked and not started."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "curl").write_text("#!/bin/sh\nwhile [ $# -gt 0 ]; do [ \"$1\" = -o ] && { echo bad > \"$2\"; shift; }; shift; done\n")
    (bin_dir / "curl").chmod(0o755)
    for name in ("python3", "python3.11", "python3.12", "python3.13"):
        (bin_dir / name).write_text("#!/bin/sh\nexit 1\n")
        (bin_dir / name).chmod(0o755)
    home = tmp_path / "app"
    path = f"{bin_dir}:/usr/bin:/bin"
    r = subprocess.run(["bash", str(ROOT / "install.sh")], capture_output=True, text=True, timeout=60,
                       env={"PATH": path, "HOME": str(tmp_path), "SONGTOMIDI_HOME": str(home), "TMPDIR": str(tmp_path)}, stdin=subprocess.DEVNULL)
    if "This installer is for macOS and Linux" in r.stdout or "Intel processor" in r.stdout:
        pytest.skip("not a computer for install.sh")
    assert r.returncode == 1 and "SHA-256" in r.stderr + r.stdout
    assert not list((home / ".tools").glob("uv*")) if (home / ".tools").exists() else True


# ---- the icons: the user is told which ones were made, and where ----------------------------------------------------

def test_a_first_install_tells_where_the_icon_is_and_an_update_does_not(env, monkeypatch, capsys):
    home, calls, tmp = env
    entry = tmp / "data" / "applications" / "songtomidi.desktop"
    result = installer.cache_home() / "update-result.json"
    assert run_install(monkeypatch, download(tmp, "0.2.0", "a")) == 0
    out = capsys.readouterr().out
    assert "also makes a SongToMIDI icon in the menu of your apps" in out and str(entry) in out
    assert installer.read_json(result) == {"ok": True, "first": True, "version": "0.2.0", "icons": ["menu"]}
    result.unlink()
    assert run_install(monkeypatch, download(tmp, "0.3.0", "b")) == 0
    assert "icon" not in capsys.readouterr().out and not result.exists()


def test_the_windows_icons(tmp_path, monkeypatch, capsys):
    updates = []

    def fake_run(cmd, **kw):
        updates.append(kw["env"]["S_UPDATE"])
        desktop = "" if updates[-1] == "1" else "icon-Desktop=C:\\Users\\é\\Desktop\\SongToMIDI.lnk\n"
        return subprocess.CompletedProcess(cmd, 0, desktop + "icon-Programs=C:\\Menu\\SongToMIDI.lnk\n", "")

    monkeypatch.setattr(installer, "WIN", True)
    monkeypatch.setattr(installer, "OUR_PLACES", ("desktop", "start"))
    monkeypatch.setattr(installer, "run", fake_run)
    monkeypatch.setattr(installer, "register_windows", lambda home, version: None)
    made = installer.shortcuts(tmp_path, "1.0.0")
    installer.say_icons(made, tmp_path, update=False)
    out = capsys.readouterr().out
    assert "icon on your desktop: C:\\Users\\é\\Desktop\\SongToMIDI.lnk" in out and "in the Start menu: C:\\Menu" in out
    made = installer.shortcuts(tmp_path, "1.0.1", update=True)             # the user deleted the desktop icon
    installer.say_icons(made, tmp_path, update=True)
    assert updates == ["0", "1"] and list(made) == ["start"] and capsys.readouterr().out == ""
    installer.say_icons({"start": "x"}, tmp_path, update=False)            # Windows did not allow the desktop icon
    assert "icon on your desktop could not be made. Use the icon in the Start menu." in capsys.readouterr().out


def test_an_old_download_that_starts_two_times_repairs_the_installed_version(env, monkeypatch, tmp_path):
    """An old download that the user starts two times: the second start repairs the installed version."""
    home, calls, _ = env
    assert run_install(monkeypatch, download(tmp_path, "0.4.0", "new")) == 0
    old = download(tmp_path, "0.2.0", "old")
    monkeypatch.setattr(installer, "quick_start_ok", lambda *a: False)               # for example: a broken .venv
    assert run_install(monkeypatch, old) == 0
    assert installer.version_of(home) == "0.4.0" and installer.read_json(home / "install.json")["version"] == "0.4.0"
    assert calls["parts"] == 2 and calls["launch"] == 2


def test_a_failed_copy_puts_every_file_back(tmp_path, monkeypatch):
    src, home = download(tmp_path, "0.4.0"), tmp_path / "home"
    installer.copy_code(src, home)
    real, failed = os.replace, []

    def replace(a, b):
        if ".new-" in str(a) and str(a).endswith("installer.py"):
            raise OSError("the disk is full")
        if ".old-" in str(a) and str(a).endswith("src") and len(failed) < 3:
            failed.append(a)
            raise PermissionError("a virus scanner reads it")
        real(a, b)

    monkeypatch.setattr(installer.os, "replace", replace)
    monkeypatch.setattr(installer.time, "sleep", lambda s: None)
    with pytest.raises(OSError, match="full"):
        installer.copy_code(download(tmp_path, "0.5.0", "next"), home)
    assert len(failed) == 3 and installer.version_of(home) == "0.4.0"
    assert not [*home.glob(".old-*"), *home.glob(".new-*")]


def test_the_only_good_copy_stays_when_it_cannot_go_back(tmp_path, monkeypatch):
    home = tmp_path / "home"
    installer.copy_code(download(tmp_path, "0.4.0"), home)
    real = os.replace

    def replace(a, b):
        if (".new-" in str(a) and str(a).endswith("installer.py")) or (".old-" in str(a) and str(a).endswith("src")):
            raise OSError("no")
        real(a, b)

    monkeypatch.setattr(installer.os, "replace", replace)
    with pytest.raises(OSError, match="no"):
        installer.copy_code(download(tmp_path, "0.5.0", "next"), home)
    kept = next(home.glob(".old-*"))
    assert installer.version_of(kept) == "0.4.0"
    monkeypatch.undo()
    installer.copy_code(download(tmp_path, "0.6.0", "third"), home)                   # the next installation cleans up
    assert installer.version_of(home) == "0.6.0" and not list(home.glob(".old-*"))


def test_a_file_that_is_in_use_is_deleted_when_it_is_free(tmp_path, monkeypatch):
    (tmp_path / "x").mkdir()
    (tmp_path / "x" / "a").write_text("a")
    real, tries = os.unlink, []

    def unlink(p, *a, **kw):
        tries.append(p)
        if len(tries) < 5:
            raise PermissionError("in use")
        real(p, *a, **kw)

    monkeypatch.setattr(installer.os, "unlink", unlink)
    monkeypatch.setattr(installer.time, "sleep", lambda s: None)
    installer.remove(tmp_path / "x")
    assert not (tmp_path / "x").exists() and len(tries) >= 5


def test_the_log_does_not_have_the_name_of_the_user(env, monkeypatch, tmp_path):
    user = Path(os.environ["HOME"])
    path = installer.open_log()
    installer.log(f"{user}/Downloads and {user / 'x'!r} but not {user}name")
    text = path.read_text()
    assert f"{user}/" not in text and "~/Downloads" in text and f"{user}name" in text
    monkeypatch.setattr(installer.Path, "home", staticmethod(lambda: "C:\\Users\\Anna"))
    assert installer.private(r"C:\Users\Anna\x ['C:\\Users\\Anna\\y'] C:/Users/Anna/z") == r"~\x ['~\\y'] ~/z"
    lock = installer.FileLock(installer.cache_home() / "install.lock")
    assert lock.acquire()                                                              # another installer runs
    installer.open_log()
    lock.release()
    assert "~/Downloads" in path.read_text()                                          # its log stays


@pytest.mark.parametrize(("name", "cap"), [("NVIDIA GeForce RTX 5070", 12.0), ("Quadro RTX 5000", 7.5), ("NVIDIA RTX 5000 Ada Generation", 8.9),
                                           ("Quadro RTX 4000", 7.5), ("NVIDIA GeForce RTX 4060 Ti", 8.9), ("NVIDIA RTX 4000 SFF Ada Generation", 8.9),
                                           ("NVIDIA A30", 8.0), ("NVIDIA A40", 8.6), ("NVIDIA GeForce MX130", 5.2), ("NVIDIA GeForce MX150", 6.1),
                                           ("NVIDIA RTX PRO 4000 Blackwell", 12.0), ("NVIDIA GeForce GTX 1060", 6.1), ("Tesla P100-PCIE-16GB", 6.1)])
def test_the_generation_of_a_card(name, cap):
    assert installer.card_generation(name) == cap


def test_the_wait_for_the_tools_of_apple_ends(monkeypatch):
    now = [0.0]
    monkeypatch.setattr(installer, "WIN", False)
    monkeypatch.setattr(installer, "MAC", True)
    monkeypatch.setattr(installer, "run", lambda *a, **kw: subprocess.CompletedProcess(a, 1, "", ""))
    monkeypatch.setattr(installer.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(installer.time, "sleep", lambda s: now.__setitem__(0, now[0] + s))
    with pytest.raises(installer.Failed, match="Command Line Tools"):
        installer.ensure_compiler(Path("py"))
