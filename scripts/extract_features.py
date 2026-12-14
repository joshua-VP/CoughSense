"""Compute log-mel features for a class-capped random subset of each split.

Train: max 20,000 clips per class. Val/test: max 20,000 * 15/70 (~4,286) per class.
Output: processed/features/{train,val,test}.npz with X (N,49,40 float16),
y (N,), source (N,), path (N,). Safe to re-run (skips splits already done;
pass --force to rebuild).
"""

from __future__ import annotations

import argparse
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd
import soundfile as sf

from features import log_mel_batch

ROOT = Path(__file__).resolve().parents[1]
SPLITS_CSV = ROOT / "processed" / "splits.csv"
OUT_DIR = ROOT / "processed" / "features"
MAX_TRAIN_PER_CLASS = 20_000
CAPS = {"train": MAX_TRAIN_PER_CLASS,
        "val": round(MAX_TRAIN_PER_CLASS * 15 / 70),
        "test": round(MAX_TRAIN_PER_CLASS * 15 / 70)}
SEED = 42
BATCH = 256


def read_clip(rel: str) -> np.ndarray:
    audio, _ = sf.read(str(ROOT / rel), dtype="float32")
    return audio


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    df = pd.read_csv(SPLITS_CSV)
    for split, cap in CAPS.items():
        out = OUT_DIR / f"{split}.npz"
        if out.exists() and not args.force:
            print(f"{split}: {out.name} exists, skipping")
            continue
        parts = []
        for label in ("cough", "not_cough"):
            sub = df[(df["split"] == split) & (df["label"] == label)]
            parts.append(sub.sample(n=min(cap, len(sub)), random_state=SEED))
        sel = pd.concat(parts).sample(frac=1.0, random_state=SEED).reset_index(drop=True)

        t0 = time.time()
        X = np.empty((len(sel), 49, 40), dtype=np.float16)
        paths = sel["path"].tolist()
        with ThreadPoolExecutor(max_workers=16) as pool:
            for start in range(0, len(paths), BATCH):
                batch_paths = paths[start:start + BATCH]
                clips = np.stack(list(pool.map(read_clip, batch_paths)))
                X[start:start + len(batch_paths)] = log_mel_batch(clips)
                if start % 4096 == 0: print(f"  {split}: {start + len(batch_paths)}/{len(paths)} "
                      f"({time.time() - t0:.0f}s)", flush=True)
        y = (sel["label"] == "cough").astype(np.int8).to_numpy()
        np.savez_compressed(out, X=X, y=y, source=sel["source"].to_numpy(),
                            path=sel["path"].to_numpy())
        print(f"{split}: {len(sel)} clips (cough={int(y.sum())}, not_cough={int((1 - y).sum())}) "
              f"-> {out.relative_to(ROOT)} [{out.stat().st_size / 1e6:.0f} MB, {time.time() - t0:.0f}s]")


if __name__ == "__main__":
    main()
