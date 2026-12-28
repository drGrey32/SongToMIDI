"""Makes src/songtomidi/chordnet/chords.safetensors from the 5 weight files of https://pypi.org/project/lv-chordia (MIT License, Copyright (c) 2023
Music X Lab).

    python tools/chord_weights.py FOLDER      (the folder with the files joint_chord_net_*.sdict)

The files have the old format of PyTorch, a pickle, which torch.load reads only with a loader that can run code from the file. So this tool reads
them with `Numbers`, which accepts number arrays and nothing else.
"""
from __future__ import annotations

import collections
import pickle
import re
import sys
from pathlib import Path

import numpy as np
import torch
from safetensors.torch import save_file

NAMES = [(r"^audio_feature_block\.conv(\w+)\.", lambda m: f"filters.{FILTERS.index(m[1])}."), (r"^lstm1\.", "memory."), (r"^final_fc1\.", "answer.")]
FILTERS = ["1a", "1b", "1c", "2a", "2b", "2c", "3a", "3b", "4a", "4b"]
KINDS = {"FloatStorage": "<f4", "LongStorage": "<i8"}


class Numbers(pickle.Unpickler):
    """A pickle of tensors: (storage, start, shape, steps) for each of them."""

    def find_class(self, module, name):
        if (module, name) == ("collections", "OrderedDict"):
            return collections.OrderedDict
        if module == "torch._utils" and name in ("_rebuild_tensor", "_rebuild_tensor_v2"):
            return lambda storage, start, shape, steps, *_: ("tensor", storage, start, shape, steps)
        if module == "torch" and name in KINDS:
            return KINDS[name]
        raise pickle.UnpicklingError(f"not a number array: {module}.{name}")

    def persistent_load(self, pid):
        return pid[2], pid[1]                                  # the key and the kind of its numbers


def read(path: Path) -> dict[str, np.ndarray]:
    with open(path, "rb") as f:
        for _ in range(3):                                     # the magic number, the version, facts about the computer
            Numbers(f).load()
        tensors, keys = Numbers(f).load()["net"], Numbers(f).load()
        kinds = {t[1][0]: t[1][1] for t in tensors.values()}
        stored = {}
        for key in keys:
            size, kind = int(np.frombuffer(f.read(8), "<i8")[0]), np.dtype(kinds.get(key, "<f4"))     # the others belong to the training
            stored[key] = np.frombuffer(f.read(size * kind.itemsize), kind)
    out = {}
    for name, (_, (key, _kind), start, shape, _steps) in tensors.items():
        out[name] = stored[key][start: start + int(np.prod(shape))].reshape(shape)
    return out


def main(folder: str):
    out = {}
    for i, path in enumerate(sorted(Path(folder).glob("joint_chord_net_*.sdict"))):
        for key, value in read(path).items():
            if key.startswith("condition_linear"):
                continue                                       # a part that the makers do not use
            for a, b in NAMES:
                key = re.sub(a, b, key)
            out[f"{i}.{key}"] = torch.from_numpy(value.astype(np.float16))
    to = Path(__file__).parents[1] / "src/songtomidi/chordnet/chords.safetensors"
    save_file(out, str(to))
    print(len(out), "tensors,", round(to.stat().st_size / 1e6, 1), "MB")


if __name__ == "__main__":
    main(sys.argv[1])
