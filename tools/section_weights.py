"""Makes src/songtomidi/allin1/harmonix.safetensors from 4 of the 8 weight files of https://huggingface.co/taejunkim/allinone (MIT License).

    python tools/section_weights.py FOLDER      (the folder with the files harmonix-fold*.pth)
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import torch
from safetensors.torch import save_file

FOLDS = (1, 3, 5, 7)           # 4 of the 8 networks: as good as all 8 on songs with known parts, in half the time
NAMES = [(r"^embeddings\.conv(\d)\.", r"conv\1."), (r"^embeddings\.norm\.", "norm0."), (r"^section_classifier\.classifier\.", "section."),
         (r"^function_classifier\.classifier\.", "label."), (r"^encoder\.layers\.(\d+)\.", r"blocks.\1."),
         (r"timelayer\.layernorm_before\.", "norm1."), (r"timelayer\.layernorm_after\.", "norm2."),
         (r"instlayer\.layernorm_before\.", "norm3."), (r"instlayer\.layernorm_after\.", "norm4."),
         (r"timelayer\.intermediate\.dense\.", "fc1."), (r"timelayer\.output\.dense\.", "fc2."),
         (r"instlayer\.intermediate\.dense\.", "fc3."), (r"instlayer\.output\.dense\.", "fc4."),
         (r"timelayer\.attention\.", "near."), (r"timelayer\.attention2\.", "far."), (r"instlayer\.attention\.", "between."),
         (r"self\.query\.", "q."), (r"self\.key\.", "k."), (r"self\.value\.", "v."), (r"self\.rpb$", "place"),
         (r"(near|far|between)\.output\.dense\.", r"\1.out.")]


def main(folder: str):
    out = {}
    for i, fold in enumerate(FOLDS):
        path = next(Path(folder).glob(f"harmonix-fold{fold}-*.pth"))
        for key, value in torch.load(path, map_location="cpu", weights_only=True)["state_dict"].items():
            if "beat_classifier" in key:
                continue                     # beats.py finds the beats
            for a, b in NAMES:
                key = re.sub(a, b, key)
            out[f"{i}.{key}"] = value.half().contiguous()
    to = Path(__file__).parents[1] / "src/songtomidi/allin1/harmonix.safetensors"
    save_file(out, str(to))
    print(len(out), "tensors,", round(to.stat().st_size / 1e6, 1), "MB")


if __name__ == "__main__":
    main(sys.argv[1])
