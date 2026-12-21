"""What this computer can do: an NVIDIA graphics card (CUDA), an Apple chip (MPS), or the processor alone."""
from __future__ import annotations

import json
import os
import platform
import re
from dataclasses import dataclass


@dataclass
class Hardware:
    device: str               # "cuda", "mps" or "cpu"
    name: str                 # "NVIDIA GeForce RTX 3070 Laptop GPU", "Apple M2", "12 processor cores"
    memory_gb: float | None   # graphics memory, when known
    note: str = ""            # a hint when the computer could do better (e.g. a card PyTorch cannot use)
    action: str = ""          # "gpu": the window offers “Use graphics card” (the installer sets up the card)

    @property
    def speed_word(self) -> str:
        return {"cuda": "fast", "mps": "fairly fast"}.get(self.device, "slow")

    @property
    def friendly(self) -> str:
        if self.device == "cuda":
            mem = f" ({self.memory_gb:.0f} GB)" if self.memory_gb else ""
            return f"{self.name}{mem}: graphics card found, so this will be fast"
        if self.device == "mps":
            return f"{self.name}: Apple chip found, so this will be fairly fast"
        return f"{self.name}: no usable graphics card, so this will be slower"

    def recommended_quality(self) -> str:
        if self.device == "cuda" and (self.memory_gb or 0) >= 5.5:
            return "best"
        if self.device in ("cuda", "mps"):
            return "balanced"
        return "fast"


MIN_CARD_GB = 3.5          # less graphics memory than this: the models run out of memory on most songs


def _nvidia_smi() -> str | None:
    """nvidia-smi is not always on the PATH: the driver also puts it in System32 or in Program Files."""
    import shutil
    from pathlib import Path

    found = shutil.which("nvidia-smi")
    if found:
        return found
    if os.name == "nt":
        root = Path(os.environ.get("SystemRoot", r"C:\Windows"))
        program_files = Path(os.environ.get("ProgramW6432") or os.environ.get("ProgramFiles") or r"C:\Program Files")
        places = [root / "System32" / "nvidia-smi.exe", program_files / "NVIDIA Corporation" / "NVSMI" / "nvidia-smi.exe"]
    else:
        places = [Path("/usr/bin/nvidia-smi"), Path("/usr/lib/wsl/lib/nvidia-smi")]
    for p in places:
        try:
            if p.is_file():
                return str(p)
        except OSError:
            continue
    return None


def _nvidia_present() -> bool:
    import subprocess

    smi = _nvidia_smi()
    if not smi:
        return False
    try:
        out = subprocess.run([smi, "-L"], capture_output=True, text=True, timeout=15, encoding="utf-8",
                             errors="replace", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return out.returncode == 0 and "GPU" in out.stdout
    except Exception:  # noqa: BLE001
        return False


def _gpu_setup() -> dict:
    """What the installer found out about the graphics card (install.json in the program folder)."""
    from .system import APP_ROOT

    try:
        data = json.loads((APP_ROOT / "install.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    setup = data.get("gpu_setup") if isinstance(data, dict) else None
    return setup if isinstance(setup, dict) else {}


def _card_note(hw: Hardware, fallback: str) -> Hardware:
    """The note for a computer with an NVIDIA card that SongToMIDI does not use, and the action that can fix it."""
    from .system import installed_copy

    setup = _gpu_setup()
    if setup.get("result") == "none" and setup.get("reason"):
        hw.note = str(setup["reason"]).replace(" in SongToMIDI.", ".")
        hw.action = "gpu" if setup.get("fix") == "driver" else ""
    else:
        hw.note, hw.action = fallback, "gpu"
    if hw.action and not installed_copy():
        hw.note = hw.note.replace("click “Use graphics card”", "start the SongToMIDI installer again")
        hw.action = ""
    return hw


def has_code_for(major: int, minor: int, arch: list[str]) -> bool:
    """True when a PyTorch build with these architectures ("sm_86", "sm_90a", "compute_90", ...) can run on a card
    with this compute capability. Code for sm_XY runs on every card of the same major version with a minor version of
    Y or more (sm_86 code runs on an RTX 40 card, which is 8.9). Code for compute_XY (PTX) runs on XY and newer."""
    if not arch:
        return True                       # the build does not say: the test calculation decides
    cap = major * 10 + minor
    for a in arch:
        m = re.fullmatch(r"(sm|compute)_(\d+)[a-z]?", a.strip())
        if not m:
            continue
        n = int(m.group(2))
        if m.group(1) == "sm" and n // 10 == major and n % 10 <= minor:
            return True
        if m.group(1) == "compute" and n <= cap:
            return True
    return False


def _cuda_works(torch) -> bool:
    """True when this PyTorch has code for the card and a small calculation on it succeeds."""
    try:
        major, minor = torch.cuda.get_device_capability(0)
        if not has_code_for(major, minor, list(torch.cuda.get_arch_list() or [])):
            return False
        x = torch.ones(8, device="cuda")
        ok = float((x * 2).sum().item()) == 16.0
        torch.cuda.synchronize()
        return ok
    except Exception:  # noqa: BLE001
        return False


def detect() -> Hardware:
    import torch

    if torch.cuda.is_available():
        props = torch.cuda.get_device_properties(0)
        memory = props.total_memory / 1024**3
        if _cuda_works(torch) and memory >= MIN_CARD_GB:
            return Hardware("cuda", props.name, memory)
        if memory < MIN_CARD_GB:
            # The models need more graphics memory than this card has: every song would run out of memory on it.
            os.environ["CUDA_VISIBLE_DEVICES"] = ""
            torch.cuda.is_available = lambda: False
            hw = Hardware("cpu", f"{os.cpu_count() or 1} processor cores", None)
            hw.note = (f"The graphics card ({props.name}) has only {memory:.0f} GB of memory, so SongToMIDI uses the "
                       "processor. This is slower, but it works.")
            return hw
        # An older card (for example a GTX 900 or 1000 series) that this PyTorch build has no code for. Every model
        # would fail on its first step, so SongToMIDI and the libraries it uses must not see the card at all.
        os.environ["CUDA_VISIBLE_DEVICES"] = ""
        torch.cuda.is_available = lambda: False
        hw = Hardware("cpu", f"{os.cpu_count() or 1} processor cores", None)
        return _card_note(hw, f"The installed PyTorch does not run on the graphics card ({props.name}), so SongToMIDI "
                              "uses the processor. Click “Use graphics card”: SongToMIDI finds a PyTorch version that "
                              "runs on the card (a download of 2 to 4 GB), then opens again.")
    if getattr(torch.backends, "mps", None) is not None and torch.backends.mps.is_available():
        chip = platform.processor() or "Apple silicon"
        return Hardware("mps", "Apple " + chip if not chip.lower().startswith("apple") else chip, None)
    cores = os.cpu_count() or 1
    hw = Hardware("cpu", f"{cores} processor cores", None)
    if _nvidia_present():
        return _card_note(hw, "An NVIDIA graphics card is installed, but SongToMIDI does not use it yet. Click “Use "
                              "graphics card”: SongToMIDI downloads the graphics-card version of PyTorch (2 to 4 GB), "
                              "then opens again. Then SongToMIDI is many times faster.")
    return hw
