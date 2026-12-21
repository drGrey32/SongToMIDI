"""What this computer can do: an NVIDIA graphics card (CUDA), an Apple chip (MPS), or the processor alone."""
from __future__ import annotations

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


def _nvidia_present() -> bool:
    import shutil
    import subprocess

    if not shutil.which("nvidia-smi"):
        return False
    try:
        out = subprocess.run(["nvidia-smi", "-L"], capture_output=True, text=True, timeout=5,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return out.returncode == 0 and "GPU" in out.stdout
    except Exception:  # noqa: BLE001
        return False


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
        hw.note = (f"The graphics card ({props.name}) is too old for the installed PyTorch, so SongToMIDI uses the "
                   "processor. This is slower, but it works.")
        return hw
    if getattr(torch.backends, "mps", None) is not None and torch.backends.mps.is_available():
        chip = platform.processor() or "Apple silicon"
        return Hardware("mps", "Apple " + chip if not chip.lower().startswith("apple") else chip, None)
    cores = os.cpu_count() or 1
    hw = Hardware("cpu", f"{cores} processor cores", None)
    if _nvidia_present():
        hw.note = ("An NVIDIA graphics card is installed, but the installed PyTorch cannot use it. "
                   "Run the installer again to set up the graphics-card version; it makes this tool many times faster.")
    return hw
