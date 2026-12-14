"""Quick dataset check (random 500 files) + 70/15/15 group-wise split -> processed/splits.csv.

Groups: Coswara participant, COUGHVID uuid, ESC-50 source ID. All clips of one
group land in the same split, so the test set contains only unseen people/recordings.
Splitting is done per source so every source appears in train, val and test.
Safe to re-run (fixed seed, only overwrites splits.csv).
"""

from __future__ import annotations

import random
from pathlib import Path

import pandas as pd
import soundfile as sf

from dataset_summary import CLASSES, EXPECTED_FRAMES, PROCESSED, ROOT, SAMPLE_RATE, parse_name

SEED = 42
N_CHECK = 500
FRACTIONS = {"train": 0.70, "val": 0.15, "test": 0.15}
SPLITS_CSV = PROCESSED / "splits.csv"


def main() -> None:
    rows, unparsed = [], []
    for label in CLASSES:
        for path in (PROCESSED / label).glob("*.wav"):
            meta = parse_name(path.stem)
            if meta is None:
                unparsed.append(path.name)
                continue
            rows.append({"path": f"processed/{label}/{path.name}", "label": label,
                         "source": meta["source"], "group": meta["group"],
                         "subtype": meta["subtype"]})
    df = pd.DataFrame(rows)
    print(f"Found {len(df)} clips ({len(unparsed)} with unrecognised names)")

    # ---- quick format check on a random sample ----
    rng = random.Random(SEED)
    sample = rng.sample(list(df["path"]), N_CHECK)
    bad = []
    for rel in sample:
        try:
            info = sf.info(str(ROOT / rel))
            if (info.samplerate, info.channels, info.frames) != (SAMPLE_RATE, 1, EXPECTED_FRAMES):
                bad.append((rel, info.samplerate, info.channels, info.frames))
        except Exception as exc:
            bad.append((rel, "unreadable", str(exc), ""))
    print(f"Format check: {N_CHECK - len(bad)}/{N_CHECK} random files are 16 kHz, mono, exactly 1 s")
    for b in bad[:5]:
        print("   bad:", b)

    # ---- group-wise split, per source ----
    df["split"] = ""
    for source, sub in df.groupby("source"):
        groups = sorted(sub["group"].unique())
        rng.shuffle(groups)
        n = len(groups)
        n_train = int(round(n * FRACTIONS["train"]))
        n_val = int(round(n * FRACTIONS["val"]))
        assign = {g: "train" for g in groups[:n_train]}
        assign.update({g: "val" for g in groups[n_train:n_train + n_val]})
        assign.update({g: "test" for g in groups[n_train + n_val:]})
        df.loc[sub.index, "split"] = sub["group"].map(assign)

    # leakage check: every group must be in exactly one split
    leaks = (df.groupby("group")["split"].nunique() > 1).sum()
    df.to_csv(SPLITS_CSV, index=False)

    print("\nClips per split / source / class:")
    print(df.pivot_table(index=["split", "source"], columns="label", values="path",
                         aggfunc="count", fill_value=0).to_string())
    print("\nGroups per split:", df.groupby("split")["group"].nunique().to_dict())
    print(f"Groups appearing in more than one split (should be 0): {leaks}")
    print(f"Saved {SPLITS_CSV.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
