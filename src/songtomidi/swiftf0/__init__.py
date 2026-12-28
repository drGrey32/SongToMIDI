"""SwiftF0: a very small network (14,386 numbers) that measures the pitch of one voice (Nieradzik 2025, "SwiftF0: Fast and accurate monophonic
pitch detection"). SongToMIDI uses it to find the notes of the singer (singer.py).

swift-f0.onnx is the file of its version 0.3.0 (MIT License, LICENSE.txt). It runs with onnxruntime, which audio-separator brings. An ONNX file
holds numbers and the names of known calculations: it cannot run code.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np

RATE, HOP = 16000, 256
STEP_S = HOP / RATE                    # 16 ms: one answer for each step
LOWEST, HIGHEST = 46.875, 2093.75      # Hz
PIECE, BEFORE, AFTER = 1875, 11, 10    # steps: a piece of 30 s, and how much of the sound around it the network needs
SILENCE = 1e-3                         # the network did not learn silence: it hears any pitch in it


def listen(x: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """x: mono audio with RATE. -> (pitch in Hz, how sure it is that somebody sings, 0 to 1) for each STEP_S."""
    import onnxruntime

    onnxruntime.disable_telemetry_events()
    session = onnxruntime.InferenceSession(str(Path(__file__).with_name("swift-f0.onnx")), providers=["CPUExecutionProvider"])
    x, n = np.asarray(x, np.float32), len(x) // HOP
    pitch, sure = np.zeros(n), np.zeros(n)
    limits = {"fmin": np.array(LOWEST, np.float32), "fmax": np.array(HIGHEST, np.float32)}
    for a in range(0, n, PIECE):
        b, start = min(a + PIECE, n), max(0, a - BEFORE)
        piece = x[start * HOP: (b + AFTER) * HOP]
        hz, voice = session.run(["pitch", "confidence"], {"audio": piece[None], **limits})
        pitch[a:b], sure[a:b] = hz[0][a - start: b - start], voice[0][a - start: b - start]
    sure[np.abs(x[: n * HOP].reshape(n, HOP)).max(1, initial=0.0) < SILENCE] = 0.0
    return pitch, sure
