"""What this computer can do: an NVIDIA graphics card (CUDA), an Apple chip (MPS), or the processor alone."""
from __future__ import annotations

import os
import platform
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


def _cuda_works(torch) -> bool:
    """True when this PyTorch has code for the card and a small calculation on it succeeds."""
    try:
        major, minor = torch.cuda.get_device_capability(0)
        arch = torch.cuda.get_arch_list()
        cap = major * 10 + minor
        if arch and f"sm_{cap}" not in arch and not any(a.startswith("compute_") and int(a[8:]) <= cap for a in arch):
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
        if _cuda_works(torch):
            return Hardware("cuda", props.name, props.total_memory / 1024**3)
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
