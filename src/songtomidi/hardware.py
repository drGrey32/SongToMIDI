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
        out = subprocess.run(["nvidia-smi", "-L"], capture_output=True, text=True, timeout=5)
        return out.returncode == 0 and "GPU" in out.stdout
    except Exception:  # noqa: BLE001
        return False


def detect() -> Hardware:
    import torch

    if torch.cuda.is_available():
        props = torch.cuda.get_device_properties(0)
        return Hardware("cuda", props.name, props.total_memory / 1024**3)
    if getattr(torch.backends, "mps", None) is not None and torch.backends.mps.is_available():
        chip = platform.processor() or "Apple silicon"
        return Hardware("mps", "Apple " + chip if not chip.lower().startswith("apple") else chip, None)
    cores = os.cpu_count() or 1
    hw = Hardware("cpu", f"{cores} processor cores", None)
    if _nvidia_present():
        hw.note = ("An NVIDIA graphics card is installed, but the installed PyTorch cannot use it. "
                   "Run the installer again to set up the graphics-card version; it makes this tool many times faster.")
    return hw
