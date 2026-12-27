"""Make src/songtomidi/heard.npz: which instruments are in a piece of music (instruments.py). Only needed to change or improve the check.

    python tools/instrument_table.py openmic-2018-v1.0.0.tgz [every]

OpenMIC-2018 (Humphrey, Durand and McFee 2018, https://zenodo.org/records/1432913, 2.6 GB, CC BY 4.0) has 20,000 pieces of 10 s of real music from
the Free Music Archive, in which people said for 20 instruments if they are there. The network ced/ hears each piece (every: only each second piece,
and so on), and one logistic regression for each instrument finds the numbers that tell. The test uses one fifth of the artists, which the training
did not have.
"""
from __future__ import annotations

import io
import json
import sys
import tarfile
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
SMOOTH = 3e-3                  # smaller: the table follows single pieces less strictly


def read(path: str, every: int):
    """(what the network hears in each piece, the names of the pieces, the labels, the names of the instruments)"""
    import soundfile as sf

    from songtomidi.sounds import Ear

    ear, heard, keys, waiting, n, extra = Ear(), [], [], [], 0, {}
    with tarfile.open(path, "r|gz") as tar:
        for m in tar:
            if m.name.endswith(("openmic-2018.npz", "class-map.json")):
                extra[Path(m.name).suffix] = tar.extractfile(m).read()
            if not m.name.endswith(".ogg"):
                continue
            n += 1
            if n % every:
                continue
            x, rate = sf.read(io.BytesIO(tar.extractfile(m).read()), dtype="float32", always_2d=True)
            size = 10 * rate
            piece = np.pad(x.mean(1)[:size], (0, max(0, size - len(x))))
            if np.sqrt(np.mean(piece ** 2)) < 1e-4:
                continue
            heard.append(ear.hear([piece], rate)[0])
            keys.append(Path(m.name).stem)
            waiting.append(1)
            if len(waiting) % 1000 == 0:
                print(len(waiting), "pieces", flush=True)
    names = sorted(json.loads(extra[".json"]), key=json.loads(extra[".json"]).get)
    return np.array(heard, np.float64), np.array(keys), np.load(io.BytesIO(extra[".npz"]), allow_pickle=True), names


def fit(x: np.ndarray, y: np.ndarray) -> tuple[np.ndarray, float]:
    import torch

    x, y = torch.tensor(x, dtype=torch.float32), torch.tensor(y, dtype=torch.float32)
    w, b = torch.zeros(x.shape[1], requires_grad=True), torch.zeros(1, requires_grad=True)
    best = torch.optim.LBFGS([w, b], max_iter=200, line_search_fn="strong_wolfe")

    def cost():
        best.zero_grad()
        loss = torch.nn.functional.binary_cross_entropy_with_logits(x @ w + b, y) + SMOOTH * (w ** 2).sum()
        loss.backward()
        return loss
    best.step(cost)
    return w.detach().numpy().astype(np.float64), float(b.detach()[0])


def main():
    x, keys, labels, names = read(sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 1)
    at = {k: i for i, k in enumerate(labels["sample_key"])}
    rows = np.array([at[k] for k in keys])
    known, there = labels["Y_mask"][rows], labels["Y_true"][rows] >= 0.5
    middle, spread = x.mean(0), x.std(0) + 1e-6
    z, test = (x - middle) / spread, np.array([int(k.split("_")[0]) % 5 == 0 for k in keys])
    w, b = np.zeros((len(names), x.shape[1])), np.zeros(len(names))
    for i, name in enumerate(names):
        train, new = known[:, i] & ~test, known[:, i] & test
        a, c = fit(z[train], there[train, i])
        print(f"{name:20s} {train.sum():5d} pieces, {new.sum():4d} new ones: correct {np.mean((z[new] @ a + c > 0) == there[new, i]):.2f}")
        a, c = fit(z[known[:, i]], there[known[:, i], i])
        w[i], b[i] = a / spread, c - (a / spread) @ middle
    np.savez(ROOT / "src/songtomidi/heard.npz", w=w.astype(np.float32), b=b.astype(np.float32), names=np.array(names))


if __name__ == "__main__":
    main()
